"""Preview a drive without writing, then copy the confirmed albums into local storage."""
from dataclasses import dataclass, replace
import hashlib
import os
from pathlib import Path
import shutil
import stat
from tempfile import TemporaryDirectory

from sk_import_art import Art, find_art, open_directory, open_file
from sk_library import scan


@dataclass(frozen=True)
class _File:
    path: Path
    size: int
    identity: tuple

    @classmethod
    def snapshot(cls, path, info):
        if not stat.S_ISREG(info.st_mode):
            raise OSError(f'{path.name} is no longer a regular file.')
        return cls(path, info.st_size,
                   (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns))

    def read(self, write, checkpoint):
        """Read only the file seen during the scan, even if a drive was swapped."""
        checkpoint()
        with open_file(self.path) as stream:
            def verify():
                if self.snapshot(self.path, os.fstat(stream.fileno())) != self:
                    raise OSError(f'{self.path.name} changed. Scan again.')

            verify()
            total = 0
            while block := stream.read(1024 * 1024):
                checkpoint()
                write(block)
                total += len(block)
            verify()
            if total != self.size:
                raise OSError(f'Incomplete read of {self.path.name}.')


@dataclass(frozen=True)
class Album:
    artist: str
    title: str
    tracks: tuple[Path, ...]
    cover: Art | None
    _files: tuple[_File, ...]

    @property
    def size(self):
        return sum(f.size for f in self._files) + (len(self.cover.data) if self.cover else 0)


@dataclass(frozen=True)
class Plan:
    destination: Path
    albums: tuple[Album, ...]
    skipped: int = 0
    libraries: tuple[Path, ...] = ()
    titles: frozenset[str] = frozenset()

    @property
    def size(self):
        return sum(a.size for a in self.albums)


@dataclass(frozen=True)
class Result:
    added: int = 0
    skipped: int = 0
    errors: tuple[str, ...] = ()
    cancelled: bool = False


def _check(cancelled):
    if cancelled():
        raise InterruptedError('Album scan cancelled.')


def _directory(path):
    path = Path(os.path.abspath(Path(path).expanduser()))
    if path.resolve() != path or path.is_symlink():
        raise RuntimeError(f'Choose a folder without symbolic links ({path.name}).')
    if path.exists() and not path.is_dir():
        raise RuntimeError(f'{path.name} is not a folder.')
    return path


def _snapshot(album, checkpoint):
    files = []
    for track in album.tracks:
        checkpoint()
        path = track.path
        if path.resolve(strict=True) != path:
            raise OSError('A music folder was replaced by a symbolic link. Scan again.')
        files.append(_File.snapshot(path, path.lstat()))
    return tuple(files)


class _Index:
    """Compare audio bytes only for albums with matching track counts and sizes."""

    def __init__(self, destination, checkpoint, libraries=()):
        self.checkpoint = checkpoint
        self.sizes = {}
        self.digests = {}
        self.flacs = {}
        self.signatures = {}
        self.titles = set()
        for album in scan([destination, *libraries], checkpoint=checkpoint):
            self.titles.add(album.title.strip().casefold())
            self.add(_snapshot(album, checkpoint))

    @staticmethod
    def _key(files):
        return tuple(sorted(f.size for f in files))

    def _digest(self, files):
        if files not in self.digests:
            hashes = []
            for file in files:
                digest = hashlib.sha256()
                file.read(digest.update, self.checkpoint)
                hashes.append(digest.digest())
            self.digests[files] = sorted(hashes)
        return self.digests[files]

    def _flac_album(self, files):
        # FLAC STREAMINFO describes the decoded samples, so retagging a track
        # or adding artwork does not turn an existing album into a new one.
        if not all(f.path.suffix.casefold() == '.flac' for f in files):
            return None
        if files not in self.signatures:
            audio = []
            for f in files:
                self.checkpoint()
                with open_file(f.path) as stream:
                    header = stream.read(42)
                if (len(header) != 42 or header[:4] != b'fLaC' or (header[4] & 127)
                        or int.from_bytes(header[5:8], 'big') != 34 or not any(header[26:42])):
                    self.signatures[files] = None
                    return None
                audio.append(header[18:42])  # stream format, sample count and stored PCM checksum
            self.signatures[files] = tuple(sorted(audio))
        return self.signatures[files]

    def match(self, files):
        signature = self._flac_album(files)
        if signature and signature in self.flacs:
            return self.flacs[signature]
        for other in self.sizes.get(self._key(files), ()):
            if self._digest(files) == self._digest(other):
                return other
        return None

    def add(self, files):
        signature = self._flac_album(files)
        if signature:
            self.flacs.setdefault(signature, files)
        self.sizes.setdefault(self._key(files), []).append(files)


def _folder_name(title):
    # A folder named "Artist - .." can produce the album title "..".
    name = ''.join(c if c.isprintable() and c not in '/\\' else '_' for c in title)
    name = name.strip(' .') or 'Untitled'
    return os.fsencode(name)[:235].decode('utf-8', 'ignore') or 'Untitled'


def discover(sources, destination, *, libraries=(), cancelled=lambda: False, progress=lambda text: None):
    """Return a read-only preview. The caller can filter Plan.albums before copying."""
    def checkpoint():
        _check(cancelled)

    checkpoint()
    try:
        destination = _directory(destination)
        drives = []
        for source in sources:
            drive = _directory(source)
            if not drive.is_dir():
                raise RuntimeError(f'Cannot find {drive.name}. Reconnect the drive and scan again.')
            if destination.is_relative_to(drive) or drive.is_relative_to(destination):
                raise RuntimeError('Choose a drive separate from the jukebox music folder.')
            drives.append(drive)
        progress('Checking the jukebox library…')
        other = tuple(root for root in map(Path, libraries)
                      if root != destination and root.is_dir()
                      and not any(root.is_relative_to(d) or d.is_relative_to(root) for d in drives))
        index = _Index(destination, checkpoint, other)
        progress('Looking for albums…')
        albums = []
        positions = {}
        skipped = 0
        for item in scan(drives, checkpoint=checkpoint):
            checkpoint()
            progress(f'Checking {item.title}…')
            files = _snapshot(item, checkpoint)
            duplicate = index.match(files)
            if duplicate is not None:
                # Another drive may have artwork that the first copy lacked.
                position = positions.get(duplicate)
                if position is not None and albums[position].cover is None:
                    albums[position] = replace(albums[position], cover=find_art(item))
                skipped += 1
                continue
            cover = find_art(item)
            positions[files] = len(albums)
            albums.append(Album(item.artist, _folder_name(item.title),
                                tuple(f.path for f in files), cover, files))
            index.add(files)
        checkpoint()
        if any(not drive.is_dir() for drive in drives):
            raise RuntimeError('Drive disconnected. Reconnect it and scan again.')
        return Plan(destination, tuple(albums), skipped, other, frozenset(index.titles))
    except InterruptedError:
        raise
    except (OSError, ValueError) as exc:
        raise RuntimeError(f'Cannot read music. Check the drive and scan again. {exc}') from exc


def _copy(album, directory, checkpoint, written):
    def write(block):
        n = stream.write(block)
        if n != len(block):
            raise OSError('Incomplete write to the jukebox.')
        written(n)

    # Anchor all writes to the verified Linux directory even if its path is swapped.
    destination = Path('/proc/self/fd') / str(directory)
    # Keep incomplete copies hidden from the player. Each finished folder appears at once.
    with TemporaryDirectory(prefix='.import-', dir=destination) as temporary:
        staging = Path(temporary)
        for file in album._files:
            with (staging / file.path.name).open('xb') as stream:
                file.read(write, checkpoint)
                stream.flush()
                os.fsync(stream.fileno())
        if album.cover:
            if album.cover.filename not in ('cover.jpg', 'cover.png', 'cover.bmp', 'cover.webp'):
                raise OSError('Invalid cover filename.')
            with (staging / album.cover.filename).open('xb') as stream:
                write(album.cover.data)
                stream.flush()
                os.fsync(stream.fileno())
        checkpoint()
        name = _folder_name(album.title)
        target = destination / name
        number = 2
        while os.path.lexists(target):
            target = destination / f'{name} ({number})'
            number += 1
        staging.rename(target)


def import_albums(plan, *, cancelled=lambda: False, progress=lambda text: None,
                  transferred=lambda done, total: None):
    """Import confirmed albums. Cancelling keeps only complete albums."""
    def checkpoint():
        _check(cancelled)

    added = skipped = 0
    errors = []
    try:
        checkpoint()
        destination = _directory(plan.destination)
        progress('Checking for existing albums…')
        index = _Index(destination, checkpoint, plan.libraries)
        pending = []
        for album in plan.albums:
            checkpoint()
            try:
                if index.match(album._files) is not None:
                    skipped += 1
                else:
                    pending.append(album)
            except InterruptedError:
                raise
            except (OSError, ValueError) as exc:
                errors.append(f'{album.title} — {exc}')
        total = sum(a.size for a in pending)
        done = 0

        def written(amount):
            nonlocal done
            done += amount
            transferred(done, total)

        if pending:
            checkpoint()
            transferred(0, total)
            anchor = next(p for p in (destination, *destination.parents) if p.exists())
            if total > shutil.disk_usage(anchor).free:
                raise RuntimeError('Not enough free space on the jukebox. Choose fewer albums.')
            destination.mkdir(parents=True, exist_ok=True)
        for i, album in enumerate(pending, 1):
            progress(f'Copying album {i} of {len(pending)} · {album.title}')
            checkpoint()
            try:
                with open_directory(destination) as directory:
                    _copy(album, directory, checkpoint, written)
                added += 1
            except InterruptedError:
                raise
            except (OSError, ValueError) as exc:
                errors.append(f'{album.title} — {exc}')
    except InterruptedError:
        return Result(added, skipped, tuple(errors), True)
    except (OSError, ValueError) as exc:
        raise RuntimeError(f'Cannot access the jukebox music folder. {exc}') from exc
    return Result(added, skipped, tuple(errors))
