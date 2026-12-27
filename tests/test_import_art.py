"""USB cover discovery with generated images, fake tags and a silent WAV."""

from base64 import b64encode
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QImage

from sk_import_art import Art, find_art
from sk_library import _MAX_COVER, _tag_reader, scan


def square(size=32, fmt='PNG', colour=0x305070):
    image = QImage(size, size, QImage.Format.Format_RGB32)
    image.fill(colour)
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buf, fmt):
        raise RuntimeError('Image encoding failed')
    return bytes(buf.data())


class ArtworkTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / 'Record'
        self.folder.mkdir()
        self.file = self.folder / '01.wav'
        self.file.touch()
        self.png = square()

    def album(self):
        album, = scan([self.root])
        return album

    def test_broken_primary_oversized_alternate_and_valid_fallback(self):
        (self.folder / 'folder.jpg').write_bytes(self.png[:40])
        with (self.folder / 'front.jpg').open('wb') as out:
            out.truncate(_MAX_COVER + 1)
        (self.folder / 'Cover.PNG').write_bytes(self.png)
        with patch('sk_import_art._tag_reader', side_effect=AssertionError):
            self.assertEqual(find_art(self.album()), Art(self.png, 'cover.png'))

    def test_inherited_art_keeps_small_image_bytes_and_real_format(self):
        disc = self.folder / 'Disc 1'
        disc.mkdir()
        self.file.rename(disc / self.file.name)
        for fmt, name in [('JPEG', 'cover.jpg'), ('BMP', 'cover.bmp'), ('PNG', 'cover.png')]:
            data = square(fmt=fmt)
            (self.folder / 'folder.jpg').write_bytes(data)
            self.assertEqual(find_art(self.album()), Art(data, name))

    def test_large_images_fit_the_player(self):
        (self.folder / 'cover.png').write_bytes(square(1200))
        art = find_art(self.album())
        self.assertEqual(art.filename, 'cover.jpg')
        self.assertEqual(QImage.fromData(art.data).width(), 800)

    def test_excessive_dimensions_are_rejected_even_if_the_file_is_small(self):
        image = QImage(8193, 1, QImage.Format.Format_RGB32)
        image.fill(0x303030)
        self.assertTrue(image.save(str(self.folder / 'cover.png')))
        with patch('sk_import_art._tag_reader', return_value=None):
            self.assertIsNone(find_art(self.album()))

    def test_links_in_cover_track_or_folder_are_not_followed(self):
        original = self.root / 'other.png'
        original.write_bytes(self.png)
        album = self.album()
        album.cover = self.folder / 'cover.png'
        album.cover.symlink_to(original)
        self.file.unlink()
        self.file.symlink_to(original)
        with patch('sk_import_art._tag_reader') as reader:
            self.assertIsNone(find_art(album))
            other = self.root / 'elsewhere'
            other.mkdir()
            (other / 'cover.png').write_bytes(self.png)
            (other / '01.wav').touch()
            self.folder.rename(self.root / 'old')
            self.folder.symlink_to(other, target_is_directory=True)
            self.assertIsNone(find_art(album))
            reader.return_value.assert_not_called()

    def test_embedded_front_beats_an_earlier_unclassified_image(self):
        (self.folder / '02.wav').touch()
        (self.folder / '03.wav').touch()
        first = SimpleNamespace(pictures=[SimpleNamespace(data=square(colour=0xff00), type=0)])
        last = SimpleNamespace(pictures=[SimpleNamespace(data=square(colour=0xff), type=4),
                                         SimpleNamespace(data=self.png, type=3)])
        with patch('sk_import_art._tag_reader') as reader:
            reader.return_value.side_effect = [first, ValueError('Unreadable tags'), last]
            self.assertEqual(find_art(self.album()), Art(self.png, 'cover.png'))

    def test_mp4_and_vorbis_cover_tags(self):
        for tags in ({'covr': [b'invalid', self.png]}, {'coverart': [b64encode(self.png)]}):
            with patch('sk_import_art._tag_reader') as reader:
                reader.return_value.return_value = SimpleNamespace(tags=tags)
                self.assertEqual(find_art(self.album()), Art(self.png, 'cover.png'))

    def test_no_art_and_no_tag_reader(self):
        with patch('sk_import_art._tag_reader', return_value=None):
            self.assertIsNone(find_art(self.album()))

    def test_real_id3_picture_in_silent_wav(self):
        if not _tag_reader():
            self.skipTest('Mutagen is optional for sidecar images')
        from mutagen.id3 import APIC
        from mutagen.wave import WAVE
        with wave.open(str(self.file), 'wb') as wav:
            wav.setparams((1, 2, 16000, 0, 'NONE', 'uncompressed'))
            wav.writeframes(bytes(1600))
        track = WAVE(self.file)
        track.add_tags()
        track.tags.add(APIC(mime='image/png', type=3, data=self.png))
        track.save()
        self.assertEqual(find_art(self.album()), Art(self.png, 'cover.png'))
