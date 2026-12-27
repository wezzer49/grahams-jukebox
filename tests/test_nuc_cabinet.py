"""First login and a remapped USB keypad on an offline 1280 × 1024 cabinet."""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sk_config import defaults, load, save
from sk_jukebox import Jukebox, main
from sk_setup import Setup


K = Qt.Key
SIZE = QSize(1280, 1024)
SELECT, PREV, NEXT, CLEAR = K.Key_X, K.Key_A, K.Key_D, K.Key_Backspace
# An encoder wired as three rows of letters and a separate zero button.
DIGITS = dict(zip("1234567890", map(ord, "UIOJKLBNMH")))
PANEL = {"Select": int(SELECT), "Previous page": int(PREV), "Next page": int(NEXT),
         "Clear": int(CLEAR), **DIGITS}


class CabinetStartupTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, SK_JUKEBOX_SILENT="1", QT_SCALE_FACTOR="1"))
        screen = root / "screen.json"
        screen.write_text('{"screens":[{"name":"cabinet","width":1280,"height":1024,"dpr":1}]}')
        self.app = QApplication.instance() or QApplication(
            ["cabinet-test", "-platform", f"offscreen:configfile={screen}"])
        self.network = self.enterContext(patch("sk_wifi.Network")).return_value
        self.network.current.return_value = ""
        self.detect = self.enterContext(patch("sk_spotify_setup.detect",
                                              return_value=("error", "Offline test")))
        self.install = self.enterContext(patch("sk_spotify_setup.SpotifySetup.install"))
        self.launch = self.enterContext(patch("sk_spotify_setup.open_client"))
        self.state = root / "settings.json"
        config, _ = defaults()
        config.update(roots=[str(root / "Music")], demo=True, usb=False, setup_done=False,
                      fullscreen=False, spotify_enabled=False, theme="classic", page_size=2, auto=False)
        save(self.state, config, [])

    def wait(self, ready):
        deadline = time.monotonic() + 10
        while not ready():
            if time.monotonic() > deadline:
                self.fail(f"Timed out with focus on {self.app.focusWidget()!r}")
            QTest.qWait(20)

    def test_login_and_menu_share_one_player_and_release_lock_on_exit(self):
        os.environ.pop('SK_JUKEBOX_WAIT_FOR_SPEAKER', None)
        with patch('sk_jukebox.STATE', self.state), patch.object(sys, 'argv', ['player', '--nuc']), \
                patch('sk_jukebox.run_player') as run:
            def running():
                self.assertEqual(os.environ['SK_JUKEBOX_WAIT_FOR_SPEAKER'], '1')
                self.assertEqual(os.environ['SK_JUKEBOX_VIDEO_ONLY'], '1')
                self.assertEqual(main(), 0)
                return 0
            run.side_effect = running
            self.assertEqual(main(), 0)
            run.assert_called_once_with()
            os.environ['SK_JUKEBOX_WAIT_FOR_SPEAKER'] = '0'
            run.side_effect = None
            run.return_value = 0
            self.assertEqual(main(), 0)
            self.assertEqual(run.call_count, 2)
            self.assertEqual(os.environ['SK_JUKEBOX_WAIT_FOR_SPEAKER'], '0')

    def press(self, *keys):
        for key in keys:
            target = self.app.focusWidget() or self.app.activeWindow()
            self.assertIsNotNone(target)
            QTest.keyClick(target, K(key))
            self.app.processEvents()

    def wizard(self, w):
        def page(index):
            self.assertEqual(w.stack.currentIndex(), index)
            self.assertTrue(w.go.isVisible())
            self.assertTrue(w.go.visibleRegion().contains(w.go.rect().center()))
            self.assertLessEqual(w.frameGeometry().width(), SIZE.width())
            self.assertLessEqual(w.frameGeometry().height(), SIZE.height())

        self.assertTrue(w.first)
        self.wait(lambda: not w.wifi.busy)
        page(0)
        self.assertFalse(w.wifi.ssid)
        for _ in range(8):
            if w.go.hasFocus():
                break
            self.press(K.Key_Right)
        self.assertTrue(w.go.hasFocus())
        self.press(K.Key_Return)
        page(1)
        self.assertTrue(w.capturing)
        self.press(SELECT, PREV, NEXT, CLEAR, *DIGITS.values())
        self.assertFalse(w.capturing)
        self.assertEqual(w.assigned, PANEL)
        self.press(SELECT)
        page(2)
        self.press(PREV)
        self.assertEqual(w.theme, "flipbook")
        self.press(SELECT)
        page(3)
        self.assertTrue(w.fullscreen.isChecked())
        self.press(NEXT, NEXT, SELECT, PREV, SELECT)
        self.assertEqual(w.volume.value(), 40)
        self.press(PREV, PREV, SELECT)
        page(4)
        self.wait(lambda: w.spotify.stage != "busy")
        self.assertTrue(w.go.hasFocus())
        self.assertEqual(w.go.text(), "Skip Spotify")
        self.press(SELECT)
        self.assertFalse(w.isVisible())

    def open_player(self, first):
        box = Jukebox(state=self.state, silent=True)
        self.addCleanup(self.close, box)
        dialogs, failures = [], []
        watcher = QTimer()

        def drive_modal():
            dialog = self.app.activeModalWidget()
            if dialog is None:
                return
            watcher.stop()
            dialogs.append(type(dialog))
            try:
                self.assertTrue(first, "The setup wizard reopened after saving")
                self.assertIsInstance(dialog, Setup)
                self.wizard(dialog)
            except Exception as exc:
                failures.append(exc)
            finally:
                if dialog.isVisible():
                    dialog.reject()

        watcher.timeout.connect(drive_modal)
        watcher.start(30)
        try:
            box.startup(nuc=True)
            self.wait(lambda: box.worker is None and (not first or dialogs))
            QTest.qWait(75)
        finally:
            watcher.stop()
        if failures:
            raise failures[0]
        self.assertEqual(dialogs, [Setup] if first else [])
        self.assertTrue(box.isFullScreen())
        # A larger suite may already own a differently sized offscreen screen.
        if self.app.primaryScreen().size() != SIZE:
            box.resize(SIZE)
        self.assertEqual(box.grab().size(), SIZE)
        self.assertTrue(box.demo)
        self.assertEqual(len(box.albums), 10)
        self.assertEqual(box.config["cabinet"], PANEL)
        self.assertEqual(box.config["theme"], "flipbook")
        self.assertEqual(box.config["volume"], 40)
        self.assertTrue(box.config["setup_done"])
        self.assertFalse(box.config["spotify_enabled"])
        self.assertFalse(box.audio.has_output)
        return box

    def close(self, box):
        self.wait(lambda: box.worker is None)
        if box.isVisible():
            box.close()
        box.deleteLater()
        QTest.qWait(5)

    def test_learn_controls_skip_spotify_and_play_after_restart(self):
        box = self.open_player(first=True)
        self.assertEqual(load(self.state)[0]["cabinet"], PANEL)
        self.press(K.Key_Q)
        self.assertFalse(box.isVisible())
        box = self.open_player(first=False)
        self.press(NEXT)
        self.assertEqual(box.page, 2)
        self.assertEqual(box.visible, [2, 3])
        self.press(PREV)
        self.assertEqual(box.page, 0)
        self.press(DIGITS["0"], DIGITS["1"])
        self.assertEqual((box.mode, box.focus), ("full", 0))
        self.press(CLEAR)
        self.assertEqual((box.mode, box.digits), ("grid", ""))
        self.press(*(DIGITS[d] for d in "0102"), SELECT)
        self.wait(lambda: box.audio.position > 0)
        self.assertEqual(box.current, (0, 1))
        self.assertEqual((box.mode, box.digits), ("full", "01"))
        self.press(DIGITS["0"], DIGITS["3"], SELECT)
        self.assertEqual(box.queue, [(0, 2)])
        # The learned Clear key removes one track digit per tap.
        for entry in ("0", "01"):
            with self.subTest(entry=entry):
                self.press(*(DIGITS[d] for d in entry))
                self.assertEqual(box.digits, "01" + entry)
                for remaining in range(len(entry)-1, -1, -1):
                    self.press(CLEAR)
                    self.assertEqual((box.mode, box.focus, box.digits), ("full", 0, "01" + entry[:remaining]))
                self.assertEqual((box.current, box.queue), ((0, 1), [(0, 2)]))
        self.press(CLEAR, *(DIGITS[d] for d in "0203"), SELECT)
        self.assertEqual(box.queue, [(0, 2), (1, 2)])
        self.network.current.assert_called_once_with()
        self.network.scan.assert_not_called()
        self.network.join.assert_not_called()
        self.detect.assert_called_once_with()
        self.install.assert_not_called()
        self.launch.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
