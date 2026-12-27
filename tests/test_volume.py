"""Local volume keys, Sound drafts and restart behaviour without audio devices."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from sk_audio import Audio
from sk_config import defaults, load, save
from sk_jukebox import Jukebox
from sk_sound import SoundPanel
from sk_wifi import WifiPanel


K = Qt.Key
LEFT = Qt.MouseButton.LeftButton


class VolumeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["volume-tests", "-platform", "offscreen"])

    def setUp(self):
        self.enterContext(patch.dict(os.environ, SK_JUKEBOX_SILENT="1"))
        self.enterContext(patch.object(WifiPanel, "start"))
        self.enterContext(patch("sk_sound.QMediaDevices"))
        self.enterContext(patch.object(SoundPanel, "refresh_outputs"))
        self.enterContext(patch.object(SoundPanel, "_start"))
        self.applied = self.enterContext(patch.object(
            Audio, "set_volume", autospec=True, side_effect=Audio.set_volume))
        root = Path(self.enterContext(TemporaryDirectory()))
        self.state = root / "settings.json"
        config, _ = defaults()
        config.update(roots=[str(root)], demo=False, usb=False, volume=45, fullscreen=False)
        save(self.state, config, [])
        self.open(45)

    def open(self, expected):
        self.box = box = Jukebox(self.state, silent=True)
        self.addCleanup(self.dispose, box)
        box.show()
        deadline = time.monotonic() + 5
        while box.worker is not None and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertIsNone(box.worker)
        self.assertFalse(box.audio.has_output)
        self.assert_level(expected)

    @staticmethod
    def dispose(box):
        if box.isVisible():
            box.close()
        box.deleteLater()
        QTest.qWait(5)

    def assert_level(self, expected):
        self.assertEqual(self.box.config["volume"], expected)
        self.applied.assert_called_with(self.box.audio, expected)

    def restart(self, expected):
        QTest.keyClick(self.box, K.Key_Q)
        self.assertFalse(self.box.isVisible())
        self.assertEqual(load(self.state)[0]["volume"], expected)
        self.open(expected)

    def test_page_keys_step_by_five_and_preserve_both_limits_after_quit(self):
        for key, levels in ((K.Key_PageDown, [*range(40, -1, -5), 0]),
                            (K.Key_PageUp, [*range(5, 101, 5), 100])):
            for level in levels:
                QTest.keyClick(self.box, key)
                self.assert_level(level)
                self.assertIn(f"{level}%", self.box.message)
            self.restart(levels[-1])
        QTest.keyClick(self.box, K.Key_PageDown)
        self.assert_level(95)

    def edit_sound(self, action, original, target):
        seen = []

        def click():
            dialog = self.app.activeModalWidget()
            try:
                bar = dialog.tabs.tabBar()
                QTest.mouseClick(bar, LEFT, pos=bar.tabRect(dialog.sound_tab).center())
                slider = dialog.sound.volume
                seen.append((slider.isVisible(), slider.minimum(), slider.maximum(), slider.value()))
                for key in ((K.Key_Home, K.Key_Left) if target == 0 else (K.Key_End, K.Key_Right)):
                    QTest.keyClick(slider, key)
                seen.append((slider.value(), dialog.sound.level.text(), self.box.config["volume"],
                             load(self.state)[0]["volume"]))
                button = next(b for b in dialog.findChildren(QPushButton)
                              if b.isVisible() and b.text() == action)
                QTest.mouseClick(button, LEFT)
                seen.append(dialog.isVisible())
            finally:
                if dialog and dialog.isVisible():
                    dialog.reject()

        QTimer.singleShot(30, self.box, click)
        QTest.keyClick(self.box, K.Key_O)
        self.assertEqual(seen, [(True, 0, 100, original),
                                (target, f"{target}%", original, original), False])
        expected = target if action == "Save" else original
        self.assert_level(expected)
        self.assertEqual(load(self.state)[0]["volume"], expected)

    def test_sound_slider_cancel_save_and_reopen_at_zero(self):
        self.edit_sound("Cancel", 45, 100)
        self.edit_sound("Save", 45, 0)
        self.restart(0)
        self.edit_sound("Save", 0, 100)
