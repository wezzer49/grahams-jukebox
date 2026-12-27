"""Exercise the real manual import dialog with a disposable simulated drive."""
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import QEventLoop, QTimer, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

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
