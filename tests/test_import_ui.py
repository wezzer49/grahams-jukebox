"""Exercise the real manual import dialog with a disposable simulated drive."""
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PySide6.QtCore import QEventLoop, QTimer, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest

from sk_import_ui import AlbumImport
from sk_library import scan


class ImportDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(['import', '-platform', 'offscreen'])

    def setUp(self):
        self.temp = self.enterContext(TemporaryDirectory())
        self.drive = Path(self.temp) / 'USB'
        self.drive.mkdir()
        self.dest = Path(self.temp) / 'Music'
        self.mount = self.enterContext(patch('sk_import_ui.mounted_media', return_value=[self.drive]))

    def album(self, title, tracks, art=True):
        folder = self.drive / title
        folder.mkdir()
        for i in range(tracks):
            (folder / f'{i+1:02} Sample.mp3').write_bytes(f'{title}-{i}'.encode())
        if art:
            image = QImage(50, 50, QImage.Format.Format_RGB32)
            image.fill(0x126699)
            self.assertTrue(image.save(str(folder / 'front.png')))
        return folder

    def open(self, **kwargs):
        self.dialog = AlbumImport(self.dest, **kwargs)
        self.addCleanup(self.dialog.deleteLater)
        self.addCleanup(self.dialog.close)
        self.dialog.show()
        self.wait()
        return self.dialog

    def wait(self):
        deadline = time.monotonic() + 10
        while self.dialog.worker:
            self.assertLess(time.monotonic(), deadline)
            loop = QEventLoop()
            QTimer.singleShot(12, loop.quit)
            loop.exec()
        self.app.processEvents()

    def test_progress_and_release_only_selected_usb_after_success(self):
        folder = self.album('Example', 3)
        (folder / '01 Sample.mp3').write_bytes(bytes(3 * 1024**2))
        device = SimpleNamespace(root=self.drive, label='Sample drive')
        unrelated = SimpleNamespace(root=self.drive.parent / 'elsewhere', label='Other')
        with patch('sk_import_ui.prepare', return_value=(device, unrelated)), \
                patch('sk_import_ui.eject') as eject:
            d = self.open()
            values = []
            d.progress.valueChanged.connect(values.append)
            eject.assert_not_called()
            d.add.click()
            self.wait()
            self.assertIn(0, values)
            self.assertIn(99, values)
            self.assertEqual(values[-1], 100)
            self.assertEqual(d.percent.text(), '100%')
            self.assertTrue(d.progress.isVisible())
            self.assertIn('Safe to remove USB', d.detail.text())
            eject.assert_called_once_with(device)

    def test_busy_device_retry_without_copying_twice(self):
        self.album('Example', 3)
        device = SimpleNamespace(root=self.drive, label='Test')
        with patch('sk_import_ui.prepare', return_value=(device,)), \
                patch('sk_import_ui.eject', side_effect=[RuntimeError('Busy'), None]) as eject:
            d = self.open()
            d.add.click()
            self.wait()
            self.assertNotIn('Safe to remove', d.detail.text())
            self.assertIn('Busy', d.warning.text())
            self.assertIs(d.focusWidget(), d.release)
            QTest.keyClick(d.release, Qt.Key.Key_Return)
            self.wait()
            self.assertEqual(eject.call_count, 2)
            self.assertIn('Safe to remove USB', d.detail.text())
            self.assertEqual(len(scan([self.dest])), 1)

    def test_eject_never_runs_on_failure_cancel_or_local_folder(self):
        self.album('Example', 3)
        device = SimpleNamespace(root=self.drive, label='Test')
        with patch('sk_import_ui.prepare', return_value=(device,)), \
                patch('sk_import_ui.eject') as eject:
            d = self.open()
            d.cancel.click()
            eject.assert_not_called()
            with patch('sk_import.os.fsync', side_effect=OSError('Write failed')):
                d = self.open()
                d.add.click()
                self.wait()
                self.assertNotIn('Safe to remove', d.detail.text())
                self.assertNotEqual(d.percent.text(), '100%')
                eject.assert_not_called()
                d.close()
            with patch('sk_import_ui.prepare', return_value=()):
                d = self.open()
                d.add.click()
                self.wait()
                self.assertNotIn('Safe to remove', d.detail.text())
                eject.assert_not_called()

    def test_already_added_requires_manual_eject(self):
        self.album('Example', 3)
        self.dest.mkdir()
        (self.dest / 'Example').mkdir()
        for f in (self.drive / 'Example').glob('*.mp3'):
            (self.dest / 'Example' / f.name).write_bytes(f.read_bytes())
        device = SimpleNamespace(root=self.drive, label='Test')
        with patch('sk_import_ui.prepare', return_value=(device,)), \
                patch('sk_import_ui.eject') as eject:
            d = self.open()
            self.assertTrue(d.release.isVisible())
            eject.assert_not_called()
            d.release.click()
            self.wait()
            self.assertIn('Safe to remove USB', d.detail.text())
            eject.assert_called_once_with(device)

    def test_keyboard_enter_and_keypad_enter_only_confirm_focused_action(self):
        self.album('Example', 3)
        d = self.open()
        self.assertIs(d.focusWidget(), d.add)
        self.assertFalse(self.dest.exists())
        QTest.keyClick(d.add, Qt.Key.Key_Return)
        self.wait()
        self.assertEqual(d.headline.text(), '1 album added')
        self.assertIs(d.focusWidget(), d.cancel)
        self.album('Next', 2)
        d.retry.setFocus()
        QTest.keyClick(d.retry, Qt.Key.Key_Enter, Qt.KeyboardModifier.KeypadModifier)
        self.wait()
        self.assertEqual(d.headline.text(), '2 albums found')
        self.assertEqual(d.plan.skipped, 1)
        self.assertIs(d.focusWidget(), d.add)
        QTest.keyClick(d.add, Qt.Key.Key_Enter, Qt.KeyboardModifier.KeypadModifier)
        self.wait()
        self.assertEqual(len(scan([self.dest])), 2)
        QTest.keyClick(d.cancel, Qt.Key.Key_Return)
        self.assertFalse(d.isVisible())

    def test_space_selects_missing_cover_without_copying(self):
        self.album('No cover', 8, False)
        d = self.open()
        self.assertIs(d.focusWidget(), d.listing)
        QTest.keyClick(d.listing, Qt.Key.Key_Space)
        self.assertTrue(d.add.isEnabled())
        QTest.keyClick(d.listing, Qt.Key.Key_Return)
        self.assertIs(d.focusWidget(), d.add)
        self.assertFalse(self.dest.exists())
        QTest.keyClick(d.add, Qt.Key.Key_Escape)
        self.assertFalse(self.dest.exists())

    def test_drive_disconnected_choose_folder_then_decline(self):
        self.album('Album', 3)
        self.mount.return_value = []
        d = self.open()
        self.assertIn('No USB', d.headline.text())
        with patch('sk_import_ui.QFileDialog.getExistingDirectory', return_value=str(self.drive)):
            d.choose.click()
            self.wait()
        self.assertEqual(d.headline.text(), '1 album found')
        d.cancel.click()
        self.assertFalse(self.dest.exists())

    def test_missing_art_is_opt_in_with_same_record_cover_on_disk(self):
        self.album('No cover', 8, False)
        d = self.open()
        self.assertIn('Missing artwork', d.warning.text())
        self.assertIn('8 tracks', d.listing.item(0).text())
        self.assertFalse(d.add.isEnabled())
        self.assertFalse(d.listing.item(0).icon().isNull())
        d.listing.item(0).setCheckState(Qt.CheckState.Checked)
        self.assertTrue(d.add.isEnabled())
        replacement = d.covers[0].data
        self.assertFalse(self.dest.exists())
        d.add.click()
        self.wait()
        album, = scan([self.dest])
        self.assertEqual(len(album.tracks), 8)
        self.assertEqual(album.cover.read_bytes(), replacement)
        self.assertFalse(QImage(str(album.cover)).isNull())
        self.assertEqual(len(list((self.drive / 'No cover').iterdir())), 8)

    def test_only_confirmed_albums_and_repeat_scan(self):
        folder = self.album('First', 3)
        self.album('Second', 2, False)
        d = self.open()
        paths = []
        d.imported.connect(paths.append)
        self.assertEqual(d.headline.text(), '2 albums found')
        self.assertEqual(d.add.text(), 'Add 1 album')
        self.assertFalse(self.dest.exists())
        d.add.click()
        self.wait()
        self.assertEqual(paths, [str(self.dest)])
        copied, = scan([self.dest])
        self.assertEqual(copied.cover.read_bytes(), (folder / 'front.png').read_bytes())
        d.retry.click()
        self.wait()
        self.assertEqual(d.plan.skipped, 1)
        self.assertEqual(d.listing.count(), 1)
        self.assertFalse(d.add.isEnabled())

    def test_other_local_library_and_new_edition(self):
        folder = self.album('Album', 2)
        library = Path(self.temp) / 'existing'
        other = library / 'Album'
        other.mkdir(parents=True)
        for source in folder.glob('*.mp3'):
            (other / source.name).write_bytes(source.read_bytes())
        d = self.open(libraries=(library,))
        self.assertEqual(d.plan.skipped, 1)
        self.assertFalse(d.add.isVisible())
        (folder / '01 Sample.mp3').write_bytes(b'different')
        d.retry.click()
        self.wait()
        self.assertIn('Matching titles', d.warning.text())
        self.assertFalse(d.add.isEnabled())
