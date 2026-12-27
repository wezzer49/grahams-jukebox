"""Jam code validation and lifetime on a muted player. No Spotify or network access."""
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import QEventLoop, QTimer, Qt, QPoint, qVersion
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QPushButton

from sk_cabinet import DEFAULTS
from sk_config import defaults, save, load
from sk_jam import invite
from sk_jukebox import Jukebox
import sk_spotify

K = Qt.Key
A = 'https://spotify.link/abcdefghijk'
B = ('https://open.spotify.com/socialsession/abcdefghijklmnopqrstuv?si=mock_test-01'
     '&utm_source=share-options-sheet&utm_medium=share-link&sci=spotify%3Acard-config%3Aabcdefghijklmnopqrstuv')


class JamValidationTests(unittest.TestCase):
    def test_mobile_and_desktop_examples(self):
        for link in (A, B, 'https://open.spotify.com/jam/abcdefghi',
                     'https://open.spotify.com/intl-en/socialsession/ABCDEFGHIJKLMN12345678/'):
            self.assertTrue(invite(link))

    def test_other_urls_and_malformed_links_rejected(self):
        for link in (None, 42, [A], '', 'spotify:track:example', 'http://spotify.link/abcdef',
                     'https://spotify.link.example.org/abcdef', 'https://open.spotify.com/track/abcdefgh',
                     'https://example.test@spotify.link/abcdefgh', 'https://spotify.link@bad.test/abcdefgh',
                     'https://spotify.link:80/abcdefg', 'https://spotify.link/../abcdefg',
                     A + '?broken=%', A + '/extra', A + '#id', A + '\n', A + '?x=' + 'x'*512):
            self.assertFalse(invite(link))


class JamPlayerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(['jam-tests', '-platform', 'offscreen'])

    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.state = root / 'settings.json'
        cfg, _ = defaults()
        cfg.update(roots=[str(root)], demo=True, spotify_enabled=True, restore=True, fullscreen=False,
                   cabinet=DEFAULTS | {'0': int(K.Key_Z), 'Clear': int(K.Key_Backspace)})
        save(self.state, cfg, [])
        self.bus = self.enterContext(patch.object(sk_spotify, 'SpotifyBus')).return_value
        self.bus.read.return_value = dict(owner=':42.1', title='Song', state='Paused', artist='Example',
                                          album='', art='', duration=180000, position=10000)
        self.enterContext(patch.object(sk_spotify, 'launch', side_effect=AssertionError))
        self.enterContext(patch.object(sk_spotify, 'QNetworkAccessManager', side_effect=AssertionError))
        self.box = box = Jukebox(self.state, silent=True)
        self.addCleanup(self.close)
        box.resize(1280, 1024)
        box.show()
        self.wait(lambda: box.worker is None)

    def close(self):
        self.box.close()
        self.wait(lambda: self.box.spotify is None and self.box.worker is None)
        self.box.deleteLater()
        QTest.qWait(8)

    def wait(self, test):
        end = time.monotonic() + 4
        while not test():
            if time.monotonic() > end:
                self.fail('Timed out waiting for Spotify')
            loop = QEventLoop()
            QTimer.singleShot(15, loop.quit)
            loop.exec()

    def enter(self):
        QTest.keyClick(self.box, K.Key_F8)
        self.wait(lambda: self.box.spotify and self.box.spotify.jam_ready)
        self.assertIsNone(self.box.spotify.jam_qr)
        self.assertFalse(self.box.spotify.jam_large)

    def paste(self, text):
        with patch('sk_jukebox.QApplication') as qt:
            qt.clipboard.return_value.text.return_value = text
            QTest.keyClick(self.box, K.Key_V, Qt.KeyboardModifier.ControlModifier)
            qt.clipboard.assert_called_once()

    def click_header(self):
        self.box.grab()
        QTest.mouseClick(self.box, Qt.MouseButton.LeftButton, pos=QPoint(770, 63))

    def menu_action(self, name):
        def choose():
            menu = self.app.activePopupWidget()
            try:
                item = next(a for a in menu.actions() if a.text().startswith(name))
                # The Qt 6.8 offscreen plugin cannot grab the pointer in a
                # popup. Exercise the keyboard path there and clicks elsewhere.
                if self.app.platformName() == 'offscreen' and qVersion().startswith('6.8.'):
                    menu.setActiveAction(item)
                    QTest.keyClick(menu, K.Key_Return)
                else:
                    QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(item).center())
            finally:
                menu.close()
        QTimer.singleShot(20, self.box, choose)
        QTest.mouseClick(self.box, Qt.MouseButton.RightButton)

    def test_local_input_dialog_validation_cancel_and_menu(self):
        self.enter()
        mode = self.box.spotify
        states = []

        def fill():
            dialog = self.app.activeModalWidget()
            try:
                entry = dialog.findChild(QLineEdit)
                show = dialog.findChild(QPushButton, 'show')
                states.append((entry.text(), show.isEnabled()))
                entry.setText('https://example.test/invalid')
                states.append(show.isEnabled())
                entry.clear()
                QTest.keyClicks(entry, A)
                states.append(show.isEnabled())
                QTest.mouseClick(show, Qt.MouseButton.LeftButton)
            finally:
                if dialog.isVisible():
                    dialog.reject()

        with patch('sk_jukebox.QApplication') as qt:
            QTimer.singleShot(25, self.box, fill)
            self.click_header()
            qt.clipboard.assert_not_called()
        self.assertEqual(states, [('', False), False, True])
        original = mode.jam_qr
        self.assertIsNotNone(original)

        def cancel():
            dialog = self.app.activeModalWidget()
            dialog.findChild(QLineEdit).setText(B)
            QTest.keyClick(dialog, K.Key_Escape)

        QTimer.singleShot(70, self.box, cancel)
        self.menu_action('Replace Jam')
        self.assertIs(mode.jam_qr, original)
        self.menu_action('Remove Jam')
        self.assertIsNone(mode.jam_qr)
        QTimer.singleShot(70, self.box, fill)
        self.menu_action('Add Jam')
        self.assertIsNotNone(mode.jam_qr)
        self.assertNotIn(A, self.state.read_text())
        self.assertNotIn(B, self.state.read_text())

    def test_repeated_exit_paths_preserve_queue_and_refuse_stale_updates(self):
        b = self.box
        b.add([(0, 0), (0, 1), (0, 2)])
        self.wait(lambda: b.audio.position > 75)
        for key in (K.Key_Backspace, K.Key_F8, K.Key_Escape, None):
            self.enter()
            mode = b.spotify
            self.assertTrue(b.audio.paused)
            self.assertFalse(mode.jam_action('large'))
            self.paste(A)
            self.assertIsNotNone(mode.jam_qr)
            QTest.keyClick(b, K.Key_Z)
            self.assertTrue(mode.jam_large)
            if key is None:
                b.grab()
                QTest.mouseClick(b, Qt.MouseButton.LeftButton, pos=QPoint(1100, 60))
            else:
                QTest.keyClick(b, key)
            self.assertFalse(mode.jam_ready)
            self.assertIsNone(mode.jam_qr)
            self.assertFalse(mode.jam_large)
            self.assertFalse(mode.show_jam(B))
            self.wait(lambda: not b.spotify)
            self.assertEqual(b.current, (0, 0))
            self.assertEqual(b.queue, [(0, 1), (0, 2)])
            self.assertFalse(b.audio.paused)
        self.assertNotIn(A, self.state.read_text())

    def test_clipboard_only_on_paste_and_click_targets(self):
        b = self.box
        with patch('sk_jukebox.QApplication') as qt:
            qt.clipboard.return_value.text.return_value = B
            QTest.keyClick(b, K.Key_V, Qt.KeyboardModifier.ControlModifier)
            self.enter()
            qt.clipboard.assert_not_called()
            QTest.keyClick(b, K.Key_V, Qt.KeyboardModifier.ControlModifier)
            self.assertIsNotNone(b.spotify.jam_qr)
            old = b.spotify.jam_qr
            qt.clipboard.return_value.text.return_value = 'private text'
            QTest.keyClick(b, K.Key_V, Qt.KeyboardModifier.ControlModifier)
            self.assertIs(b.spotify.jam_qr, old)
            self.assertNotIn('private text', b.message)
        for x, y, large in ((1070, 830, True), (320, 500, False)):
            b.grab()
            QTest.mouseClick(b, Qt.MouseButton.LeftButton, pos=QPoint(x, y))
            self.assertEqual(b.spotify.jam_large, large)
        self.click_header()
        self.assertIsNone(b.spotify.jam_qr)

    def test_track_changes_and_replacement_without_persistence(self):
        self.enter()
        self.paste(A)
        mode = self.box.spotify
        old = mode.jam_qr
        self.bus.read.return_value = dict(self.bus.read.return_value, title='New song', state='Playing')
        mode.send('Next')
        self.wait(lambda: mode.track['title'] == 'New song')
        self.assertIs(mode.jam_qr, old)
        self.paste('https://example.test/invalid')
        self.assertIs(mode.jam_qr, old)
        self.paste(B)
        self.assertIsNot(mode.jam_qr, old)
        QTest.keyClick(self.box, K.Key_0)
        self.assertTrue(mode.jam_large)
        self.click_header()
        self.assertIsNone(mode.jam_qr)
        self.assertFalse(mode.jam_large)
        self.paste(A)
        self.bus.read.side_effect = RuntimeError('No Spotify')
        self.wait(lambda: not self.box.spotify)
        self.assertIsNone(mode.jam_qr)
        self.assertFalse(mode.jam_ready)
        self.assertFalse(mode.show_jam(B))
        self.assertFalse(any('jam' in k for k in load(self.state)[0]))

    def test_close_clears_invite_and_never_saves_it(self):
        self.enter()
        self.paste(B)
        mode = self.box.spotify
        self.assertIsNotNone(mode.jam_qr)
        self.box.close()
        self.wait(lambda: not self.box.isVisible())
        self.assertIsNone(mode.jam_qr)
        self.assertFalse(mode.jam_ready)
        self.assertNotIn('socialsession', self.state.read_text())

    def test_disconnect_closes_unsubmitted_invite_dialog(self):
        self.enter()
        mode = self.box.spotify
        timed_out = []

        def disconnect():
            dialog = self.app.activeModalWidget()
            dialog.findChild(QLineEdit).setText(A)
            self.bus.read.return_value = None
            mode.send('Next')

            def timeout():
                timed_out.append(True)
                dialog.reject()
            QTimer.singleShot(2000, dialog, timeout)

        QTimer.singleShot(25, self.box, disconnect)
        self.click_header()
        self.assertFalse(timed_out)
        self.assertIsNone(self.box.spotify)
        self.assertIsNone(mode.jam_qr)
        self.assertFalse(mode.show_jam(A))
        self.assertNotIn(A, self.state.read_text())
