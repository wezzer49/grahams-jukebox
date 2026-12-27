"""Album and track fields on the cabinet, using generated silent audio only."""
from io import BytesIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch
import wave

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from sk_cabinet import DEFAULTS
from sk_config import defaults, save
from sk_jukebox import Jukebox


K = Qt.Key
PAD = Qt.KeyboardModifier.KeypadModifier


class SelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(patch.dict(os.environ, SK_JUKEBOX_SILENT="1"))
        cls.app = QApplication.instance() or QApplication(["selection-tests", "-platform", "offscreen"])
        stream = BytesIO()
        with wave.open(stream, "wb") as wav:
            wav.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            wav.writeframes(bytes(3 * 8000 * 2))
        cls.silence = stream.getvalue()

    def open_player(self, counts=(7, 2, 3)):
        root = Path(self.enterContext(TemporaryDirectory()))
        music = root / "Music"
        for album, count in enumerate(counts, 1):
            folder = music / "Artist" / f"Album {album}"
            folder.mkdir(parents=True)
            for track in range(1, count + 1):
                (folder / f"{track:02} - Song.wav").write_bytes(self.silence)
        config, _ = defaults()
        config.update(roots=[str(music)], demo=False, usb=False, tags=False, whole=True,
                      cabinet=DEFAULTS, auto=False, fullscreen=False, theme="classic")
        state = root / "settings.json"
        save(state, config, [])
        self.box = box = Jukebox(state=state, silent=True)
        self.addCleanup(self.close)
        box.resize(1280, 1024)
        box.show()
        deadline = time.monotonic() + 5
        while box.worker is not None and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertIsNone(box.worker)
        self.assertEqual([len(a.tracks) for a in box.albums], list(counts))
        return box

    def close(self):
        self.box.close()
        self.box.deleteLater()
        QTest.qWait(5)

    def digits(self, code):
        for digit in code:
            QTest.keyClick(self.box, K(ord(digit)), PAD)

    def select(self):
        QTest.keyClick(self.box, K.Key_Enter, PAD)

    def painted_text(self):
        # Inspect text sent to the actual offscreen painter without comparing pixels.
        with patch.object(self.box, "text", wraps=self.box.text) as draw:
            self.box.grab()
        return " ".join(str(call.args[1]) for call in draw.call_args_list)

    def fields(self, album, track):
        pattern = rf"Album \[{album}\]\s*Track \[{track}\]"
        self.assertRegex(self.box.selection_text(), rf"^{pattern}$")
        self.assertRegex(self.painted_text(), pattern)

    def test_partial_track_correction_and_clear_preserve_requests(self):
        box = self.open_player()
        self.digits("1")
        self.assertEqual((box.mode, box.focus), ("full", 0))
        self.fields("1", "__")
        self.digits("0")
        self.fields("1", "0_")
        self.select()
        self.assertIsNone(box.current)
        self.digits("6")
        QTest.keyClick(box, K.Key_Backspace)
        self.fields("1", "0_")
        self.digits("7")
        self.fields("1", "07")
        self.select()
        self.assertEqual(box.current, (0, 6))
        self.digits("202")
        self.select()
        self.digits("30")
        self.fields("3", "0_")
        QTest.keyClick(box, K.Key_C)
        self.assertEqual((box.mode, box.digits), ("grid", ""))
        self.assertNotIn("Track [0_", self.painted_text())
        self.assertEqual((box.current, box.queue), ((0, 6), [(1, 1)]))
        QTest.keyClick(box, K.Key_N)
        self.assertEqual((box.current, box.queue), ((1, 1), []))

    def test_mouse_open_album_and_choose_track(self):
        box = self.open_player()
        box.repaint()
        QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=QPoint(1050, 280))
        self.assertEqual((box.mode, box.focus), ("full", 2))
        self.fields("3", "__")
        QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=QPoint(745, 119))
        self.assertEqual((box.mode, box.digits, box.current), ("grid", "", (2, 1)))

    def test_back_to_albums_cancels_the_visible_request_in_every_theme(self):
        box = self.open_player()
        for theme in ("classic", "midnight", "vinyl", "flipbook"):
            with self.subTest(theme=theme):
                box.preview_theme(theme)
                self.digits("107")
                self.fields("1", "07")
                x = 460 if theme == "flipbook" else 723
                QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=QPoint(x, 40))
                self.assertEqual((box.mode, box.digits), ("grid", ""))
                self.assertIsNone(box.current)
                self.assertFalse(box.queue)

    def test_zero_zero_starts_whole_album(self):
        box = self.open_player()
        self.digits("300")
        self.fields("3", "00")
        self.assertEqual(box.row, -1)
        self.select()
        self.assertEqual((box.current, box.queue), ((2, 0), [(2, 1), (2, 2)]))

    def test_arrow_highlight_and_typed_digits_stay_separate(self):
        box = self.open_player()
        self.digits("1")
        self.assertIn("Tap C", box.status_line())
        QTest.keyClick(box, K.Key_Down)
        self.fields("1", "02")
        self.assertEqual(box.digits, "1")
        self.digits("0")
        self.fields("1", "0_")
        self.digits("7")
        self.fields("1", "07")
        QTest.keyClick(box, K.Key_Escape)
        self.assertEqual((box.mode, box.digits), ("grid", ""))
        self.assertFalse(box.queue)

    def test_album_and_track_widths_change_independently(self):
        box = self.open_player([1] * 9 + [101])
        self.digits("0")
        self.fields("0_", "__")
        self.assertEqual(box.mode, "grid")
        self.digits("1")
        self.fields("01", "__")
        QTest.keyClick(box, K.Key_Left)
        self.fields("10", "___")
        self.digits("10")
        self.fields("10", "10_")
        self.digits("1")
        self.fields("10", "101")
        self.select()
        self.assertEqual(box.current, (9, 100))
        self.digits("1")
        self.fields("1_", "__")
