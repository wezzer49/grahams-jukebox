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
from sk_config import THEMES, defaults, load, save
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
        box = self.box
        self.assertEqual(box.digits[:box.width_album].ljust(box.width_album, "_"), album)
        expected = "Album " + album if "_" in album else (track.rstrip("_") or "Choose track")
        self.assertEqual(box.selection_text(), expected)
        with patch.object(box, "text", wraps=box.text) as draw:
            box.grab()
        values = [str(call.args[1]) for call in draw.call_args_list]
        if box.mode == "full":
            self.assertIn(expected, values)
            self.assertFalse(any(t.startswith(("Album [", "Track [")) for t in values))
        else:
            self.assertIn(expected, " ".join(values))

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
        QTest.keyClick(box, K.Key_C)
        self.digits("202")
        self.select()
        QTest.keyClick(box, K.Key_C)
        self.digits("30")
        self.fields("3", "0_")
        QTest.keyClick(box, K.Key_C)
        self.assertEqual((box.mode, box.focus), ("full", 2))
        self.fields("3", "__")
        self.assertEqual((box.current, box.queue), ((0, 6), [(1, 1)]))
        QTest.keyClick(box, K.Key_C)
        self.assertEqual((box.mode, box.digits), ("grid", ""))
        self.assertNotIn("Choose track", self.painted_text())
        self.assertEqual((box.current, box.queue), ((0, 6), [(1, 1)]))
        QTest.keyClick(box, K.Key_N)
        self.assertEqual((box.current, box.queue), ((1, 1), []))

    def test_tap_clear_replaces_track_entry_then_returns_to_same_page(self):
        box = self.open_player([2, 2, 2, 2, 16])
        QTest.keyClick(box, K.Key_Right)
        self.digits("50")
        self.fields("5", "0_")
        QTest.keyClick(box, K.Key_C)
        self.assertEqual((box.mode, box.focus), ("full", 4))
        self.fields("5", "__")
        self.digits("15")
        self.select()
        self.assertEqual(box.current, (4, 14))
        for code in ("14", "00"):
            with self.subTest(code=code):
                self.digits(code)
                self.fields("5", code)
                QTest.keyClick(box, K.Key_C)
                self.fields("5", code[0] + "_")
                self.assertFalse(box.status_line())
                QTest.keyClick(box, K.Key_C)
                self.assertEqual((box.mode, box.focus, box.digits), ("full", 4, "5"))
                self.fields("5", "__")
                self.assertEqual((box.current, box.queue), ((4, 14), []))
        QTest.keyClick(box, K.Key_C)
        self.assertEqual((box.mode, box.visible, box.focus), ("grid", [4], 4))

    def test_mouse_open_album_and_choose_track(self):
        box = self.open_player()
        box.repaint()
        QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=QPoint(1050, 280))
        self.assertEqual((box.mode, box.focus), ("full", 2))
        self.fields("3", "__")
        QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=QPoint(745, 119))
        self.assertEqual((box.mode, box.digits, box.row, box.current), ("full", "3", 1, (2, 1)))
        self.fields("3", "__")
        self.digits("03")
        self.select()
        self.assertEqual(box.queue, [(2, 2)])

    def test_old_back_button_area_does_not_discard_typed_digits_in_any_theme(self):
        box = self.open_player()
        for theme in ("classic", "midnight", "vinyl", "flipbook"):
            with self.subTest(theme=theme):
                box.preview_theme(theme)
                self.digits("107")
                self.fields("1", "07")
                x = 130 if theme == "flipbook" else 723
                QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=QPoint(x, 40))
                self.assertEqual((box.mode, box.digits), ("full", "107"))
                for digits in ("10", "1", ""):
                    QTest.keyClick(box, K.Key_C)
                    self.assertEqual(box.digits, digits)
                self.assertEqual((box.mode, box.focus), ("grid", 0))
                self.assertIsNone(box.current)
                self.assertFalse(box.queue)

    def test_album_longer_than_the_queue_plays_all_sixteen_tracks(self):
        box = self.open_player([16, 2])
        box.configure(dict(box.config, queue_limit=10))
        self.digits("100")
        self.select()
        for track in range(16):
            self.assertEqual((box.current, box.queue), ((0, track), []))
            box.audio.finished.emit()
        self.assertIsNone(box.current)
        self.assertFalse(box.queue)

    def test_zero_zero_starts_whole_album(self):
        box = self.open_player()
        self.digits("300")
        self.fields("3", "00")
        self.assertEqual(box.row, -1)
        self.select()
        self.assertEqual((box.current, box.queue), ((2, 0), []))

    def test_select_more_tracks_and_recover_from_duplicate_or_full_queue(self):
        box = self.open_player()
        self.digits("102")
        self.select()
        self.assertEqual((box.current, box.mode, box.row), ((0, 1), "full", 1))
        self.fields("1", "__")
        self.digits("02")
        self.select()
        self.assertIn("Already", box.message)
        self.fields("1", "__")
        for track in ("03", "04", "05"):
            self.digits(track)
            self.select()
            self.fields("1", "__")
        self.digits("06")
        self.select()
        self.assertIn("Queue full", box.message)
        self.assertEqual((box.mode, box.row), ("full", 5))
        self.assertEqual(box.queue, [(0, 2), (0, 3), (0, 4)])
        self.fields("1", "__")
        QTest.keyClick(box, K.Key_P)
        self.digits("0")
        QTest.keyPress(box, K.Key_C)
        QTest.qWait(80)  # Releasing before the hold threshold only edits the entry.
        QTest.keyRelease(box, K.Key_C)
        self.assertEqual((box.current, box.queue), ((0, 1), [(0, 2), (0, 3), (0, 4)]))
        self.assertEqual(box.mode, "full")
        self.fields("1", "__")
        QTest.keyClick(box, K.Key_N)
        self.digits("07")
        self.select()
        QTest.keyClick(box, K.Key_C)
        self.assertEqual((box.mode, box.digits, box.queue), ("grid", "", [(0, 3), (0, 4), (0, 6)]))

    def test_auto_confirm_and_row_selection_clear_only_the_track_field(self):
        box = self.open_player()
        box.config["auto"] = True
        self.digits("103")
        self.fields("1", "__")
        self.digits("05")
        self.assertEqual((box.current, box.queue, box.row), ((0, 2), [(0, 4)], 4))
        self.fields("1", "__")
        QTest.keyClick(box, K.Key_Down)
        self.fields("1", "06")
        self.select()
        self.assertEqual((box.row, box.queue), (5, [(0, 4), (0, 5)]))
        self.fields("1", "__")

    def test_five_albums_fill_two_distinct_pages_in_every_theme(self):
        box = self.open_player([2] * 5)
        for theme in THEMES:
            with self.subTest(theme=theme):
                box.configure(dict(box.config, theme=theme))
                self.assertEqual(box.visible, [0, 1, 2, 3])
                QTest.keyClick(box, K.Key_Right)
                self.assertEqual((box.visible, box.focus), ([4], 4))
                if theme == 'flipbook':
                    import sk_flipbook
                    with patch.object(sk_flipbook, 'label', wraps=sk_flipbook.label) as label:
                        box.grab()
                    from sk_brand import APP_NAME
                    headings = [str(call.args[2]) for call in label.call_args_list]
                    self.assertFalse(any(t.startswith('PAGE  ') for t in headings))
                    self.assertNotIn(APP_NAME.upper(), headings)
                    self.assertNotIn('Albums', headings)
                QTest.keyClick(box, K.Key_F2)
                self.assertEqual(box.mode, "grid")
                self.digits("5")
                self.assertEqual((box.mode, box.focus), ("full", 4))
                QTest.keyClick(box, K.Key_C)
                self.assertEqual((box.visible, box.focus), ([4], 4))
                QTest.keyClick(box, K.Key_Right)
                self.assertEqual(box.visible, [0, 1, 2, 3])
                QTest.keyClick(box, K.Key_Left)
                self.assertEqual(box.visible, [4])

    def test_old_overlap_setting_defaults_to_four_and_new_page_size_persists(self):
        state = Path(self.enterContext(TemporaryDirectory())) / 'settings.json'
        state.write_text('{"step": 2, "volume": 35}')
        config, _, _ = load(state)
        self.assertEqual((config["page_size"], config["volume"]), (4, 35))
        self.assertNotIn("step", config)
        save(state, dict(config, page_size=2), [])
        self.assertEqual(load(state)[0]["page_size"], 2)
        save(state, dict(config, page_size=0), [])
        self.assertEqual(load(state)[0]["page_size"], 4)

    def test_clear_returns_to_page_19_with_either_page_size(self):
        box = self.open_player([2] * 80)
        for size in (2, 4):
            with self.subTest(size=size):
                box.config["page_size"] = size
                box.page = box.focus = 0
                box.grid()
                for _ in range(18):
                    QTest.keyClick(box, K.Key_Right)
                page = 18 * size
                self.assertEqual(box.page, page)
                self.assertEqual(box.visible, list(range(page, page + size)))
                album = box.visible[-1]
                self.digits(box.number(album) + "02")
                self.select()
                self.assertEqual((box.mode, box.focus, box.row), ("full", album, 1))
                QTest.keyClick(box, K.Key_C)
                self.assertEqual((box.mode, box.page, box.focus), ("grid", page, album))
                self.digits("0901")
                self.select()
                QTest.keyClick(box, K.Key_C)
                self.assertEqual(box.focus, 8)
                self.assertIn(box.focus, box.visible)

    def test_arrow_highlight_and_typed_digits_stay_separate(self):
        box = self.open_player()
        self.digits("1")
        self.assertFalse(box.status_line())
        QTest.keyClick(box, K.Key_Down)
        self.fields("1", "02")
        self.assertEqual(box.digits, "1")
        QTest.keyClick(box, K.Key_C)
        self.assertEqual((box.mode, box.digits), ("grid", ""))
        self.digits("1")
        QTest.keyClick(box, K.Key_Down)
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
        self.fields("10", "___")
        self.digits("002")
        self.select()
        self.assertEqual(box.queue, [(9, 1)])
        QTest.keyClick(box, K.Key_C)
        self.digits("1")
        self.fields("1_", "__")
