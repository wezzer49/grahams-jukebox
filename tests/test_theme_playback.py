"""Keep music playing across theme changes and restart with only the theme saved."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from sk_config import defaults, load, save
from sk_display import SKINS
from sk_jukebox import Jukebox
from sk_wifi import WifiPanel


LEFT = Qt.MouseButton.LeftButton
REQUESTS = [(0, 0), (1, 0), (2, 0), (3, 0)]


class ThemePlaybackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["theme-playback", "-platform", "offscreen"])

    def setUp(self):
        self.enterContext(patch.dict(os.environ, SK_JUKEBOX_SILENT="1"))
        self.enterContext(patch.object(WifiPanel, "start"))
        root = Path(self.enterContext(TemporaryDirectory()))
        self.state = root / "settings.json"
        config, _ = defaults()
        config.update(roots=[str(root)], demo=True, usb=False, fullscreen=False,
                      theme="classic", setup_done=True)
        save(self.state, config)
        self.box = None
        self.addCleanup(self.close)

    def wait(self, ready):
        deadline = time.monotonic() + 5
        while not ready():
            if time.monotonic() > deadline:
                self.fail(f"Timed out at {self.box.audio.position} ms, {self.box.message!r}")
            QTest.qWait(15)

    def open(self):
        self.box = Jukebox(self.state, silent=True)
        self.box.resize(1280, 1024)
        self.box.startup(nuc=True)
        self.wait(lambda: self.box.worker is None)
        self.assertTrue(self.box.demo)

    def close(self):
        if self.box is not None:
            self.wait(lambda: self.box.worker is None)
            self.box.close()
            self.box.deleteLater()
            self.box = None
            QTest.qWait(8)

    def check_theme(self, theme):
        box = self.box
        self.assertIsNone(box.theme_preview)
        self.assertEqual(load(self.state)[0]["theme"], theme)
        self.assertEqual(box.config["theme"], theme)
        self.assertFalse(box.grab().isNull())
        self.assertIs(box.skin, SKINS[theme])

    def choose(self, theme, action):
        box = self.box
        previous = box.config["theme"]
        seen = []

        def click():
            dialog = self.app.activeModalWidget()
            try:
                bar = dialog.tabs.tabBar()
                QTest.mouseClick(bar, LEFT, pos=bar.tabRect(dialog.themes_tab).center())
                QTest.mouseClick(dialog.theme_buttons[theme], LEFT)
                box.grab()
                preview = box.skin, box.theme_preview, load(self.state)[0]["theme"]
                button = next(b for b in dialog.findChildren(QPushButton)
                              if b.isVisible() and b.text() == action)
                QTest.mouseClick(button, LEFT)
                seen.append((*preview, dialog.isVisible()))
            finally:
                if dialog and dialog.isVisible():
                    dialog.reject()

        QTimer.singleShot(30, box, click)
        QTest.keyClick(box, Qt.Key.Key_O)
        self.assertEqual(seen, [(SKINS[theme], theme, previous, False)])
        self.check_theme(theme if action == "Save" else previous)
        self.assertEqual([box.current, *box.queue], REQUESTS)
        self.assertFalse(box.audio.paused)
        after = box.audio.position
        self.wait(lambda: box.audio.position > after)

    def test_preview_cancel_save_and_start_fresh_in_all_themes(self):
        self.open()
        for theme in ("midnight", "vinyl", "flipbook", "pub", "starlight", "orbit", "classic"):
            with self.subTest(theme=theme):
                self.box.add(REQUESTS)
                self.wait(lambda: self.box.audio.position > 0)
                self.choose(theme, "Cancel")
                self.choose(theme, "Save")
                self.close()
                self.open()
                self.check_theme(theme)
                self.assertIsNone(self.box.current)
                self.assertFalse(self.box.queue)
                QTest.keyClick(self.box, Qt.Key.Key_P)
                self.assertIsNone(self.box.current)
                self.assertEqual(self.box.audio.position, 0)
