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
        config.update(roots=[str(music)], demo=False, usb=False, tags=False,
                      cabinet=DEFAULTS, auto=False, fullscreen=False, theme="classic")
        state = root / "settings.json"
        save(state, config)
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
        if box.mode == "full":
            self.assertEqual(box.width_track(box.focus), len(track))
        expected = "Album " + album if "_" in album else track.rstrip("_")
        self.assertEqual(box.selection_text(), expected)
        with patch.object(box, "text", wraps=box.text) as draw:
            box.grab()
        values = [str(call.args[1]) for call in draw.call_args_list]
        footer_top = box.logical_height - 62
        footer = [str(c.args[1]) for c in draw.call_args_list if c.args[0].top() >= footer_top]
        hint = "Choose track" if box.mode == "full" else "Choose album"
        self.assertEqual(values.count(hint), 1)
        self.assertIn(hint, footer)
        if box.mode == "full":
            if expected:
                # A zero on a footer key must not pass as an entered digit.
                # Original Pub displays the digits on the number plate above the track card.
                limit = box.logical_height / 2 if box.display_theme == "pub" else 70
                header = [str(c.args[1]) for c in draw.call_args_list if c.args[0].top() < limit]
                self.assertIn(expected, header)
            self.assertFalse(any(t.startswith(("Album [", "Track [")) for t in values))
        else:
            self.assertIn(expected, " ".join(values))

    def test_partial_track_correction_and_clear_preserve_requests(self):
        box = self.open_player()
        self.digits("001")
        self.assertEqual((box.mode, box.focus), ("full", 0))
        self.fields("001", "__")
        self.digits("0")
        self.fields("001", "0_")
        self.select()
        self.assertIsNone(box.current)
        self.digits("6")
        self.fields("001", "06")
        QTest.keyClick(box, K.Key_Backspace)
        self.fields("001", "0_")
        self.digits("7")
        self.fields("001", "07")
        self.select()
        self.assertEqual(box.current, (0, 6))
        QTest.keyClick(box, K.Key_C)
        self.digits("00202")
        self.select()
        QTest.keyClick(box, K.Key_C)
        self.digits("0030")
        self.fields("003", "0_")
        QTest.keyClick(box, K.Key_C)
        self.assertEqual((box.mode, box.focus), ("full", 2))
        self.fields("003", "__")
        self.assertEqual((box.current, box.queue), ((0, 6), [(1, 1)]))
        QTest.keyClick(box, K.Key_C)
        self.assertEqual((box.mode, box.digits), ("grid", ""))
        self.assertIn("Choose album", self.painted_text())
        self.assertEqual((box.current, box.queue), ((0, 6), [(1, 1)]))
        QTest.keyClick(box, K.Key_N)
        self.assertEqual((box.current, box.queue), ((1, 1), []))

    def test_tap_clear_replaces_track_entry_then_returns_to_same_page(self):
        box = self.open_player([2, 2, 2, 2, 16])
        QTest.keyClick(box, K.Key_Right)
        self.digits("0050")
        self.fields("005", "0_")
        QTest.keyClick(box, K.Key_C)
        self.assertEqual((box.mode, box.focus), ("full", 4))
        self.fields("005", "__")
        self.digits("15")
        self.select()
        self.assertEqual(box.current, (4, 14))
        for code in ("14", "01"):
            with self.subTest(code=code):
                self.digits(code)
                self.fields("005", code)
                QTest.keyClick(box, K.Key_C)
                self.fields("005", code[0] + "_")
                self.assertFalse(box.status_line())
                QTest.keyClick(box, K.Key_C)
                self.assertEqual((box.mode, box.focus, box.digits), ("full", 4, "005"))
                self.fields("005", "__")
                self.assertEqual((box.current, box.queue), ((4, 14), []))
        QTest.keyClick(box, K.Key_C)
        self.assertEqual((box.mode, box.visible, box.focus), ("grid", [4], 4))

    def test_mouse_can_open_an_album_but_tracks_require_numbers(self):
        box = self.open_player()
        box.repaint()
        QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=QPoint(1050, 280))
        self.assertEqual((box.mode, box.focus), ("full", 2))
        self.fields("003", "__")
        QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=QPoint(745, 119))
        self.assertIsNone(box.current)
        self.digits("02")
        self.select()
        self.assertEqual((box.mode, box.digits, box.row, box.current), ("full", "003", 1, (2, 1)))
        self.fields("003", "__")
        self.digits("03")
        self.select()
        self.assertEqual(box.queue, [(2, 2)])

    def test_old_back_button_area_does_not_discard_typed_digits_in_any_theme(self):
        box = self.open_player()
        for theme in THEMES:
            with self.subTest(theme=theme):
                box.preview_theme(theme)
                self.digits("00107")
                self.fields("001", "07")
                x = 130 if theme in ("flipbook", "pub") else 723
                QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=QPoint(x, 40))
                self.assertEqual((box.mode, box.digits), ("full", "00107"))
                for digits in ("0010", "001", ""):
                    QTest.keyClick(box, K.Key_C)
                    self.assertEqual(box.digits, digits)
                self.assertEqual((box.mode, box.focus), ("grid", 0))
                self.assertIsNone(box.current)
                self.assertFalse(box.queue)

    def test_long_album_only_plays_selected_tracks(self):
        box = self.open_player([16, 2])
        box.configure(dict(box.config, queue_limit=10))
        self.digits("00101")
        self.select()
        self.digits("15")
        self.select()
        self.assertEqual((box.current, box.queue), ((0, 0), [(0, 14)]))
        box.audio.finished.emit()
        self.assertEqual((box.current, box.queue), ((0, 14), []))
        box.audio.finished.emit()
        self.assertEqual((box.current, box.queue), (None, []))

    def test_two_zeros_are_invalid_even_with_auto_confirm(self):
        box = self.open_player()
        self.digits("003")
        for auto in (False, True):
            with self.subTest(auto=auto):
                box.config["auto"] = auto
                self.digits("00")
                self.fields("003", "__")
                self.assertEqual(box.row, 0)
                self.select()
                self.assertEqual(box.message, "Invalid Song")
                self.assertEqual((box.current, box.queue), (None, []))
        self.digits("02")
        self.assertEqual((box.current, box.queue), ((2, 1), []))

    def test_one_zero_is_a_partial_track_number(self):
        box = self.open_player()
        self.digits("0010")
        self.select()
        self.fields("001", "0_")
        self.assertIn("track number", box.message)
        self.assertEqual((box.current, box.queue), (None, []))
        self.digits("1")
        self.fields("001", "01")
        self.select()
        self.assertEqual((box.current, box.queue), ((0, 0), []))
        box.audio.finished.emit()
        self.assertIsNone(box.current)

    def test_legacy_album_playback_option_is_ignored(self):
        state = Path(self.enterContext(TemporaryDirectory())) / 'settings.json'
        state.write_text('{"whole": true, "queue_limit": 8}')
        config, _ = load(state)
        self.assertNotIn("whole", config)
        self.assertEqual(config["queue_limit"], 8)

    def test_select_more_tracks_and_recover_from_duplicate_or_full_queue(self):
        box = self.open_player()
        self.digits("00102")
        self.select()
        self.assertEqual((box.current, box.mode, box.row), ((0, 1), "full", 1))
        self.fields("001", "__")
        self.digits("02")
        self.select()
        self.assertIn("Already", box.message)
        self.fields("001", "__")
        for track in ("03", "04", "05"):
            self.digits(track)
            self.select()
            self.fields("001", "__")
        self.digits("06")
        self.select()
        self.assertIn("Queue full", box.message)
        self.assertEqual((box.mode, box.row), ("full", 5))
        self.assertEqual(box.queue, [(0, 2), (0, 3), (0, 4)])
        self.fields("001", "__")
        QTest.keyClick(box, K.Key_P)
        self.digits("0")
        QTest.keyPress(box, K.Key_C)
        QTest.qWait(80)  # Releasing before the hold threshold only edits the entry.
        QTest.keyRelease(box, K.Key_C)
        self.assertEqual((box.current, box.queue), ((0, 1), [(0, 2), (0, 3), (0, 4)]))
        self.assertEqual(box.mode, "full")
        self.fields("001", "__")
        QTest.keyClick(box, K.Key_N)
        self.digits("07")
        self.select()
        QTest.keyClick(box, K.Key_C)
        self.assertEqual((box.mode, box.digits, box.queue), ("grid", "", [(0, 3), (0, 4), (0, 6)]))

    def test_auto_confirm_accepts_only_fresh_numbers(self):
        box = self.open_player()
        box.config["auto"] = True
        self.digits("00103")
        self.fields("001", "__")
        self.digits("05")
        self.assertEqual((box.current, box.queue, box.row), ((0, 2), [(0, 4)], 4))
        self.fields("001", "__")
        QTest.keyClick(box, K.Key_Down)
        self.fields("001", "__")
        self.select()
        self.assertEqual((box.row, box.queue), (4, [(0, 4)]))
        self.assertIn("track number", box.message)
        self.digits("06")
        self.assertEqual((box.row, box.queue), (5, [(0, 4), (0, 5)]))
        self.fields("001", "__")

    def test_five_albums_fill_two_distinct_pages_in_every_theme(self):
        box = self.open_player([2] * 5)
        for theme in THEMES:
            with self.subTest(theme=theme):
                box.configure(dict(box.config, theme=theme))
                self.assertEqual(box.visible, [0, 1, 2, 3])
                QTest.keyClick(box, K.Key_Right)
                self.assertEqual((box.visible, box.focus), ([4], 4))
                if theme in ('flipbook', 'pub'):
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
                self.digits("005")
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
        config, _ = load(state)
        self.assertEqual((config["page_size"], config["volume"]), (4, 35))
        self.assertNotIn("step", config)
        save(state, dict(config, page_size=2))
        self.assertEqual(load(state)[0]["page_size"], 2)
        save(state, dict(config, page_size=0))
        self.assertEqual(load(state)[0]["page_size"], 4)

    def test_clear_returns_to_page_19_with_either_page_size(self):
        box = self.open_player([2] * 80)
        for size, code in ((2, "03802"), (4, "07602")):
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
                self.digits(code)
                self.select()
                self.assertEqual((box.mode, box.focus, box.row), ("full", album, 1))
                QTest.keyClick(box, K.Key_C)
                self.assertEqual((box.mode, box.page, box.focus), ("grid", page, album))
                self.digits("00901")
                self.select()
                QTest.keyClick(box, K.Key_C)
                self.assertEqual(box.focus, 8)
                self.assertIn(box.focus, box.visible)

    def test_number_hint_and_only_entered_track_can_play(self):
        box = self.open_player()
        self.digits("001")
        self.assertFalse(box.status_line())
        QTest.keyClick(box, K.Key_Down)
        self.fields("001", "__")
        self.select()
        self.assertIn(box.TRACK_HINT, self.painted_text())
        self.assertIsNone(box.current)
        box.deadline = time.monotonic() - 1
        box.tick()
        self.assertNotIn(box.TRACK_HINT, self.painted_text())
        self.select()
        self.digits("0")
        self.assertFalse(box.message)
        QTest.keyClick(box, K.Key_Down)
        self.fields("001", "0_")
        self.digits("7")
        QTest.keyClick(box, K.Key_Up)
        self.fields("001", "07")
        self.select()
        self.assertEqual(box.current, (0, 6))
        box.config["duplicates"] = True
        self.select()
        self.assertFalse(box.queue)
        self.assertIn("track number", box.message)
        QTest.keyClick(box, K.Key_C)
        self.assertEqual((box.mode, box.digits, box.message), ("grid", "", ""))

    def test_learned_number_keys_take_priority_over_keyboard_arrows(self):
        box = self.open_player()
        mapping = dict(DEFAULTS, **{"0": int(K.Key_Up), "7": int(K.Key_Down)})
        box.configure(dict(box.config, cabinet=mapping))
        self.digits("001")
        QTest.keyClick(box, K.Key_Up)
        QTest.keyClick(box, K.Key_Down)
        self.fields("001", "07")
        self.select()
        self.assertEqual(box.current, (0, 6))

    def test_two_digit_tracks_expand_only_for_albums_with_at_least_100_tracks(self):
        box = self.open_player([1] * 7 + [99, 100, 101])
        self.assertEqual(box.code((0, 0)), "00101")
        self.assertEqual(box.code((7, 98)), "00899")
        self.assertEqual(box.code((8, 0)), "009001")
        self.assertEqual(box.code((8, 99)), "009100")
        self.assertEqual(box.code((9, 100)), "010101")
        self.digits("0")
        self.fields("0__", "__")
        self.assertEqual(box.mode, "grid")
        self.digits("0")
        self.fields("00_", "__")
        self.digits("1")
        self.fields("001", "__")
        QTest.keyClick(box, K.Key_Left)
        self.fields("010", "___")
        self.digits("000")
        self.select()
        self.assertEqual((box.message, box.current, box.queue), ("Invalid Song", None, []))
        self.digits("10")
        self.fields("010", "10_")
        self.digits("1")
        self.fields("010", "101")
        self.select()
        self.assertEqual(box.current, (9, 100))
        self.fields("010", "___")
        self.digits("002")
        self.select()
        self.assertEqual(box.queue, [(9, 1)])
        QTest.keyClick(box, K.Key_C)
        self.digits("1")
        self.fields("1__", "___")
