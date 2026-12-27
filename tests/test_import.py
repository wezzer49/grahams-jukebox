"""Preview and import from synthetic USB folders, without touching a live library."""
from dataclasses import replace
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PySide6.QtGui import QImage

from sk_import import Result, discover, import_albums
from sk_library import scan


class ImportTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.drive = self.root / 'drive'
        self.drive.mkdir()
        self.dest = self.root / 'local' / 'Albums'

    def write(self, name, content, folder=None):
        file = (folder or self.drive) / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(content)
        return file

    def preview(self, **kw):
        return discover([self.drive], self.dest, **kw)

    def test_flac_same_samples_after_tag_changes(self):
        # Synthetic STREAMINFO headers with an explicit nonzero audio identifier.
        header = b'fLaC' + bytes([0, 0, 0, 34]) + bytes(18) + bytes(range(16))
        self.write('Album/01.flac', header + b'new tags')
        self.write('Existing/track.flac', header + b'old', self.dest)
        self.assertEqual(self.preview().skipped, 1)
        self.write('Album/01.flac', header[:-1] + b'Xnew tags')
        self.assertEqual(self.preview().skipped, 0)

    def test_preview_is_read_only_then_copy_selected_with_cover(self):
        first = self.write('Artist/Record/01.flac', b'one')
        second = self.write('Artist/Record/10.FLAC', b'two')
        self.write('Artist/Record/ignore.exe', b'ignored')
        self.write('Artist/Other/3.ogg', b'c')
        self.write('Artist/Record/.hidden.wav', b'ignored')
        cover = first.parent / 'folder.png'
        image = QImage(8, 8, QImage.Format.Format_RGB32)
        image.fill(0xff8844)
        self.assertTrue(image.save(str(cover)))
        messages = []
        plan = self.preview(progress=messages.append)
        self.assertTrue(messages)
        self.assertFalse(self.dest.parent.exists())
        self.assertEqual(plan.skipped, 0)
        other, record = plan.albums
        self.assertIsNone(other.cover)
        self.assertEqual(record.title, 'Record')
        self.assertEqual(record.artist, 'Artist')
        self.assertEqual(record.tracks, (first, second))
        self.assertEqual(record.cover.data, cover.read_bytes())
        self.assertEqual(plan.size, 7 + cover.stat().st_size)

        chosen = replace(plan, albums=(record,))
        self.assertEqual(chosen.size, plan.size - 1)
        self.assertEqual(import_albums(chosen), Result(added=1))
        self.assertEqual(list(self.dest.iterdir()), [self.dest / 'Record'])
        album, = scan([self.dest])
        self.assertEqual([track.path.read_bytes() for track in album.tracks], [b'one', b'two'])
        self.assertEqual(album.cover.read_bytes(), cover.read_bytes())
        self.assertEqual(len(list((self.dest / 'Record').iterdir())), 3)
        self.assertEqual(first.read_bytes(), b'one')
        shutil.rmtree(self.drive)
        self.assertEqual(album.tracks[1].path.read_bytes(), b'two')

    def test_duplicates_with_different_filenames_and_artwork(self):
        other = self.root / 'second'
        self.write('New/1.flac', b'one')
        self.write('New/2.flac', b'two')
        self.write('Duplicate/two.wav', b'two', other)
        self.write('Duplicate/one.wav', b'one', other)
        self.write('Duplicate/cover.jpg', b'bad cover', other)
        self.write('Already here/old.mp3', b'old', self.dest)
        self.write('Renamed/track.aac', b'old')
        plan = discover([self.drive, other], self.dest)
        self.assertEqual((len(plan.albums), plan.skipped), (1, 2))
        self.assertEqual(import_albums(plan), Result(added=1))
        self.assertEqual(import_albums(plan), Result(skipped=1))
        again = discover([self.drive, other], self.dest)
        self.assertEqual((len(again.albums), again.skipped), (0, 3))

    def test_later_duplicate_can_supply_missing_cover(self):
        self.write('First/1.flac', b'same')
        copy = self.write('Second/1.flac', b'same')
        cover = copy.with_name('cover.png')
        image = QImage(8, 8, QImage.Format.Format_RGB32)
        image.fill(0x445566)
        self.assertTrue(image.save(str(cover)))
        plan = self.preview()
        album, = plan.albums
        self.assertEqual(plan.skipped, 1)
        self.assertEqual(album.title, 'First')
        self.assertEqual(album.cover.data, cover.read_bytes())

    def test_same_title_different_audio_even_at_same_size(self):
        self.write('A/Live/song.mp3', b'aaa')
        second = self.root / 'second'
        self.write('B/Live/song.mp3', b'bbb', second)
        old = self.write('Live/song.mp3', b'ccc', self.dest)
        plan = discover([self.drive, second], self.dest)
        self.assertEqual(import_albums(plan), Result(added=2))
        self.assertEqual(old.read_bytes(), b'ccc')
        self.assertEqual((self.dest / 'Live (2)/song.mp3').read_bytes(), b'aaa')
        self.assertEqual((self.dest / 'Live (3)/song.mp3').read_bytes(), b'bbb')

    def test_loose_files_form_one_album_without_art(self):
        for i in range(8):
            self.write(f'{i}.wav', bytes([i]))
        plan = self.preview()
        album, = plan.albums
        self.assertEqual((album.title, len(album.tracks)), ('Loose tracks', 8))
        self.assertIsNone(album.cover)
        self.assertEqual(import_albums(plan), Result(added=1))
        self.assertEqual(len(list((self.dest / 'Loose tracks').iterdir())), 8)

    def test_rechecks_library_before_copy_and_space_check(self):
        self.write('Album/1.opus', b'hello')
        plan = self.preview()
        with patch('sk_import.shutil.disk_usage', return_value=SimpleNamespace(free=4)):
            with self.assertRaisesRegex(RuntimeError, 'free space'):
                import_albums(plan)
            self.assertFalse(self.dest.exists())
            self.write('Different title/1.opus', b'hello', self.dest)
            self.assertEqual(import_albums(plan), Result(skipped=1))

    def test_progress_counts_written_blocks_and_cover_bytes_and_skips_duplicates(self):
        self.write('Keep/song.wav', bytes(2 * 1024**2 + 101))
        self.write('Skip/song.wav', b'already copied')
        picture = QImage(48, 48, QImage.Format.Format_RGB32)
        picture.fill(0xff0099)
        self.assertTrue(picture.save(str(self.drive / 'Keep/cover.png')))
        plan = self.preview()
        self.write('Old/music.wav', b'already copied', self.dest)
        events = []
        result = import_albums(plan, transferred=lambda done, total: events.append((done, total)))
        self.assertEqual(result, Result(added=1, skipped=1))
        size = sum(p.stat().st_size for p in (self.dest / 'Keep').iterdir())
        self.assertEqual(events[0], (0, size))
        self.assertEqual(events[1], (1024**2, size))
        self.assertEqual(events[-1], (size, size))
        self.assertEqual(events, sorted(events))

    def test_cancel_during_scan_or_copy(self):
        self.write('Alpha/song.flac', b'first')
        self.write('Beta/song.flac', b'content')
        with self.assertRaises(InterruptedError):
            self.preview(cancelled=lambda: True)
        self.assertFalse(self.dest.exists())
        plan = self.preview()
        during = []

        def cancel_partial():
            if (self.dest / 'Alpha').exists() and list(self.dest.glob('.import-*/*')):
                during.extend(scan([self.dest]))
                return True
            return False

        result = import_albums(plan, cancelled=cancel_partial)
        self.assertEqual(result, Result(added=1, cancelled=True))
        self.assertEqual([a.title for a in during], ['Alpha'])
        self.assertEqual(list(self.dest.iterdir()), [self.dest / 'Alpha'])
        retry = self.preview()
        self.assertEqual((retry.skipped, len(retry.albums)), (1, 1))
        self.assertEqual(import_albums(retry), Result(added=1))

    def test_unplug_or_contents_changed_after_review(self):
        self.write('Missing/track.wav', b'not here')
        changed = self.write('Changed/track.wav', b'wrong')
        self.write('Good/track.wav', b'ok')
        plan = self.preview()
        shutil.rmtree(self.drive / 'Missing')
        changed.write_bytes(b'different')
        result = import_albums(plan)
        self.assertEqual((result.added, len(result.errors)), (1, 2))
        self.assertEqual(list(self.dest.iterdir()), [self.dest / 'Good'])
        shutil.rmtree(self.drive)
        with self.assertRaisesRegex(RuntimeError, 'Reconnect'):
            self.preview()

    def test_output_failure_never_exposes_incomplete_album(self):
        self.write('Album/track.mp3', b'payload')
        with patch('sk_import.os.fsync', side_effect=OSError('disk full')):
            result = import_albums(self.preview())
        self.assertEqual(result.added, 0)
        self.assertIn('disk full', result.errors[0])
        self.assertFalse(list(self.dest.iterdir()))

    def test_unsafe_names_and_links_never_escape_import_folder(self):
        outside = self.write('unsafe.mp3', b'outside', self.root)
        (self.drive / 'link.mp3').symlink_to(outside)
        self.write('Artist - ../song.ogg', b'legitimate')
        self.dest.mkdir(parents=True)
        (self.dest / 'Untitled').symlink_to(self.root)
        plan = self.preview()
        self.assertEqual(len(plan.albums), 1)
        self.assertEqual(import_albums(plan), Result(added=1))
        self.assertFalse((self.root / 'song.ogg').exists())
        self.assertEqual((self.dest / 'Untitled (2)/song.ogg').read_bytes(), b'legitimate')
        self.assertTrue((self.dest / 'Untitled').is_symlink())

    def test_changed_source_and_destination_links(self):
        song = self.write('Record/song.wav', b'original')
        plan = self.preview()
        outside = self.write('unsafe.wav', b'outside', self.root)
        song.unlink()
        song.symlink_to(outside)
        self.assertEqual(len(import_albums(plan).errors), 1)
        self.assertFalse(list(self.dest.iterdir()))
        self.dest.rmdir()
        self.dest.symlink_to(self.root)
        with self.assertRaisesRegex(RuntimeError, 'symbolic'):
            import_albums(plan)

    def test_cannot_scan_into_the_same_library_or_symbolic_alias(self):
        alias = self.root / 'alias'
        alias.symlink_to(self.drive)
        for path in (self.drive, self.drive / 'target', self.root, alias):
            with self.subTest(path=path), self.assertRaises(RuntimeError):
                discover([self.drive], path)
        with self.assertRaises(RuntimeError):
            discover([alias], self.dest)
        self.assertFalse(self.dest.exists())
