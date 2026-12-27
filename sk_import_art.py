"""Find a usable local front cover before offering a USB album for import."""

from base64 import b64decode
from contextlib import contextmanager
from dataclasses import dataclass
from fnmatch import fnmatchcase
import os
from pathlib import Path
import stat

from PySide6.QtCore import QBuffer, QIODevice, QSize, Qt
from PySide6.QtGui import QImageReader

from sk_library import Album, _COVERS, _MAX_COVER, _tag_reader


@dataclass(frozen=True, slots=True)
class Art:
    data: bytes
    filename: str


@contextmanager
def open_directory(path: Path):
    """Open each directory relative to its parent without traversing links."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
    fd = os.open(path.anchor or '.', flags)
    try:
        for part in path.relative_to(path.anchor or '.').parts:
            if part == '..':
                raise ValueError('Unsafe album folder')
            new = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = new
        yield fd
    finally:
        os.close(fd)


@contextmanager
def open_file(path: Path):
    """Yield an ordinary binary stream without following links or blocking on FIFOs."""
    with open_directory(path.parent) as directory:
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    with os.fdopen(fd, 'rb') as stream:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError('Expected a regular file')
        yield stream


def _decode(data: bytes) -> Art | None:
    if not data or len(data) > _MAX_COVER:
        return None
    # Only ask Qt to decode raster formats. Never interpret references in documents.
    if data.startswith(b'\xff\xd8\xff'):
        fmt = 'jpeg'
    elif data.startswith(b'\x89PNG\r\n\x1a\n'):
        fmt = 'png'
    elif data.startswith(b'BM'):
        fmt = 'bmp'
    elif data.startswith(b'RIFF') and data[8:12] == b'WEBP':
        fmt = 'webp'
    elif data.startswith((b'GIF87a', b'GIF89a')):
        fmt = 'gif'
    else:
        return None

    source = QBuffer()
    source.setData(data)
    source.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(source, fmt.encode())
    reader.setAutoDetectImageFormat(False)
    reader.setAutoTransform(True)
    size = reader.size()
    edge = max(size.width(), size.height())
    if size.isEmpty() or edge > 8192 or size.width() * size.height() > 16_777_216:
        return None
    if edge > 800:
        reader.setScaledSize(size.scaled(QSize(800, 800), Qt.AspectRatioMode.KeepAspectRatio))
    image = reader.read()
    if image.isNull():
        return None
    # The player draws at most 800px. Keep the in-memory review list compact.
    if fmt != 'gif' and edge <= 800 and len(data) <= 192 * 1024:
        return Art(bytes(data), 'cover.jpg' if fmt == 'jpeg' else f'cover.{fmt}')
    output = QBuffer()
    output.open(QIODevice.OpenModeFlag.WriteOnly)
    if image.save(output, 'JPEG', 85):
        return Art(bytes(output.data()), 'cover.jpg')
    return None


def _sidecars(album):
    if album.cover:
        yield album.cover
    # The preferred image may be damaged or unavailable. Check the remaining
    # images in the track folder and, for a disc, the inherited cover folder.
    folders = [album.tracks[0].path.parent] if album.tracks else []
    if album.cover and album.cover.parent not in folders:
        folders.append(album.cover.parent)
    for folder in folders:
        try:
            with open_directory(folder) as fd:
                names = os.listdir(fd)
        except (OSError, ValueError):
            continue
        choices = []
        for name in names:
            if name.startswith('.') or folder / name == album.cover:
                continue
            for rank, pattern in enumerate(_COVERS):
                if fnmatchcase(name.casefold(), pattern):
                    choices.append((rank, name))
                    break
        for _, name in sorted(choices):
            yield folder / name


def _pictures(audio):
    """Yield embedded front or unclassified covers, skipping icons and back art."""
    tags = getattr(audio, 'tags', None) or {}
    pictures = list(getattr(audio, 'pictures', ()))
    if hasattr(tags, 'getall'):
        pictures.extend(tags.getall('APIC'))
    for value in tags.get('metadata_block_picture', ()):
        if len(value) <= 2 * _MAX_COVER:
            try:
                from mutagen.flac import Picture
                pictures.append(Picture(b64decode(value)))
            except Exception:
                continue
    for kind in (3, 0):
        for picture in pictures:
            if picture.type == kind:
                yield kind == 3, picture.data
    for data in tags.get('covr', ()):
        yield True, data
    for value in tags.get('coverart', ()):
        if len(value) <= 2 * _MAX_COVER:
            try:
                yield True, b64decode(value)
            except ValueError:
                continue


def find_art(album: Album) -> Art | None:
    """Resolve local images first, then search tags across all album tracks."""
    for path in _sidecars(album):
        try:
            with open_file(path) as stream:
                if os.fstat(stream.fileno()).st_size <= _MAX_COVER:
                    art = _decode(stream.read(_MAX_COVER + 1))
                    if art:
                        return art
        except (OSError, ValueError):
            continue
    read = _tag_reader()
    if not read:
        return None
    fallback = None
    for track in album.tracks:
        try:
            with open_file(track.path) as stream:
                for front, data in _pictures(read(stream)):
                    if front or not fallback:
                        art = _decode(data)
                        if art and front:
                            return art
                        if art:
                            fallback = art
        except Exception:
            # A broken tag on one track must not hide the next track's image.
            continue
    return fallback
