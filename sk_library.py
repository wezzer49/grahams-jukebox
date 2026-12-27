"""Local, folder-based music index for SK Jukebox Linux."""

from dataclasses import dataclass
from fnmatch import fnmatchcase
import os
from pathlib import Path
import re


@dataclass(slots=True)
class Track:
    path: Path
    title: str


@dataclass(slots=True)
class Album:
    artist: str
    title: str
    tracks: list[Track]
    cover: Path | None = None

    @property
    def has_artist(self):
        return self.artist.strip().casefold() not in {"", "various", "various artists", "unknown artist"}

    @property
    def caption(self) -> tuple[str, str]:
        """Keep the catalogue title intact for search, sorting and export."""
        if self.has_artist:
            return self.artist, self.title
        match = _EDITION.fullmatch(self.title.strip())
        return match.groups() if match else (self.title, "")


def next_on_album(albums, current, bad):
    """Find the next playable track without crossing the album boundary."""
    if current is None:
        return None
    album, track = current
    for n in range(track + 1, len(albums[album].tracks)):
        if (album, n) not in bad:
            return album, n
    return None


AUDIO = {".mp3", ".flac", ".ogg", ".oga", ".opus", ".wav", ".m4a", ".aac",
         ".wma", ".aif", ".aiff", ".weba"}
_SKIP = {"$recycle.bin", "system volume information", "lost+found"}
# The first ten patterns follow SK Jukebox's documented priority exactly.
_COVERS = ("folder.jpg", "folder.bmp", "*front*.jpg", "*front*.bmp",
           "* f.jpg", "* f.bmp", "cover.jpg", "cover.bmp", "*.jpg", "*.bmp",
           "folder.jpeg", "folder.png", "folder.webp", "cover.jpeg", "cover.png",
           "cover.webp", "*.jpeg", "*.png", "*.webp")
_MAX_COVER = 16 * 1024 * 1024
_PREFIX = re.compile(r"^[0-9]{1,3}(?:\s*[-._–—]\s*|\s+)(?=\S)")
_DISC = re.compile(r"(?:cd|disc|disk)[ _-]*[0-9]+", re.I)
_EDITION = re.compile(
    r"(.+?)\s+((?:(?:vol(?:ume)?\.?|no\.?)\s*)?[0-9]{1,3}(?:\s+"
    r"(?:cd|disc|disk)\s*[0-9]+)?|(?:cd|disc|disk)\s*[0-9]+)", re.I)


def _natural(name: str):
    return tuple(int(part) if i % 2 else part.casefold()
                 for i, part in enumerate(re.split(r"([0-9]+)", name)))


def _tag_reader():
    """Load Mutagen only when tag reading is requested."""
    try:
        from mutagen import File
    except (ImportError, OSError):
        return None
    return File


def _tags(reader, path: Path) -> dict[str, str]:
    try:
        audio = reader(path, easy=True)
        if audio is None or not audio.tags:
            return {}
        result = {}
        for field in ("artist", "albumartist", "album", "title", "tracknumber", "discnumber"):
            values = audio.tags.get(field)
            if values:
                result[field] = str(values[0]).strip()[:300]
        return result
    except Exception:
        # A corrupt tag or a drive removed mid-scan shouldn't hide other tracks.
        return {}


def fill_missing_artists(albums: list[Album]) -> None:
    """Enrich folder labels after sorting, without changing any selection codes."""
    reader = None
    for album in albums:
        if album.has_artist or not album.tracks:
            continue
        if reader is None:
            reader = _tag_reader()
            if reader is None:
                return
        info = [_tags(reader, track.path) for track in album.tracks]
        # A shared album artist takes precedence over individual collaborators.
        # Without one, require an artist on every track and unanimous agreement.
        field = "albumartist" if any(t.get("albumartist") for t in info) else "artist"
        artist = info[0].get(field, "")
        if not artist or any(t.get(field, "").casefold() != artist.casefold() for t in info):
            continue
        # Some compilation tags repeat the folder name with a release year.
        name = re.sub(r"^\d{4}\s*[-–—]\s*", "", artist)
        if name.casefold() != album.title.strip().casefold():
            album.artist = artist


def _number(value: str) -> int:
    match = re.match(r"[0-9]+", value)
    return int(match[0]) if match else 0


def _names(root: Path, folder: Path) -> tuple[str, str]:
    parts = folder.relative_to(root).parts
    if not parts:
        return "Various", "Singles"
    if len(parts) == 1:
        artist, separator, album = folder.name.partition(" - ")
        if separator and artist and album:
            return artist, album
        return "Various", folder.name
    if len(parts) >= 3 and _DISC.fullmatch(folder.name):
        return parts[-3], f"{parts[-2]} - {folder.name}"
    return parts[-2], parts[-1]


def _album(root: Path, folder: Path, files: list[Path], cover: Path | None, reader) -> Album:
    artist, title = _names(root, folder)
    files.sort(key=lambda p: (_natural(p.name), p.name))
    tags = {}
    if reader:
        tags = {p: _tags(reader, p) for p in files}

        def unique(field):
            return {t[field] for t in tags.values() if t.get(field)}

        # Keep a folder of unrelated singles together even when their tags differ.
        albums = unique("album")
        if len(albums) == 1:
            title = next(iter(albums))
        artists = unique("albumartist") or unique("artist")
        if artists:
            artist = next(iter(artists)) if len(artists) == 1 else "Various"
        if len(albums) <= 1:
            files.sort(key=lambda p: (_number(tags[p].get("discnumber", "")),
                                      _number(tags[p].get("tracknumber") or p.name)))

    tracks = []
    for path in files:
        info = tags.get(path, {})
        name = info.get("title") or _PREFIX.sub("", path.stem) or path.stem
        if artist.casefold() in {"various", "various artists"} and info.get("artist"):
            name = f"{name} ({info['artist']})"
        tracks.append(Track(path, name))
    return Album(artist, title, tracks, cover)


def _contents(folder: Path) -> tuple[list[Path], list[Path], Path | None]:
    """Find tracks, subdirectories and the best local artwork in one pass."""
    files, children = [], []
    best = None
    with os.scandir(folder) as entries:
        for entry in entries:
            if entry.name.startswith("."):
                continue
            name = entry.name.casefold()
            try:
                if entry.is_dir(follow_symlinks=False):
                    if name not in _SKIP:
                        children.append(Path(entry.path))
                    continue
                if not entry.is_file(follow_symlinks=False):
                    continue
                if os.path.splitext(name)[1] in AUDIO:
                    files.append(Path(entry.path))
                elif name.endswith((".jpg", ".bmp", ".jpeg", ".png", ".webp")):
                    rank = next(i for i, pattern in enumerate(_COVERS) if fnmatchcase(name, pattern))
                    candidate = (rank, _natural(name), entry.name)
                    if best is None or candidate < best:
                        if entry.stat(follow_symlinks=False).st_size <= _MAX_COVER:
                            best = candidate
            except OSError:
                continue
    return files, children, folder / best[2] if best else None


def scan(roots: list[Path], *, use_tags=False, checkpoint=None) -> list[Album]:
    """Return one album per audio folder. All returned paths are absolute.

    Never follow links within a library or read image contents while indexing.
    A missing or unreadable root, folder or file can be skipped independently.
    """
    reader = _tag_reader() if use_tags else None
    locations = set()
    for root in roots:
        try:
            locations.add(Path(root).expanduser().resolve(strict=True))
        except (OSError, RuntimeError):
            continue

    albums = []
    visited = set()
    for root in sorted(locations, key=lambda p: (len(p.parts), p)):
        pending = [(root, None)]
        while pending:
            if checkpoint is not None:
                checkpoint()
            folder, inherited = pending.pop()
            if folder in visited:
                continue
            try:
                files, children, local_cover = _contents(folder)
            except OSError:
                continue
            visited.add(folder)
            cover = local_cover or inherited
            if files:
                albums.append(_album(root, folder, files, cover, reader))
            # SK searches parents up to the artist, excluding the library root.
            pending.extend((child, cover if folder != root else None) for child in children)

    albums.sort(key=lambda a: (_natural(a.artist), _natural(a.title), a.tracks[0].path))
    return albums
