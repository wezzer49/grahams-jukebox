"""Exercise the actual Qt key handlers, indexer and muted player offscreen."""

from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
import time
import unittest

from PySide6.QtCore import QEventLoop, QTimer, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from sk_brand import APP_NAME
from sk_config import defaults, load, save
from sk_jukebox import Jukebox


K = Qt.Key
PAD = Qt.KeyboardModifier.KeypadModifier


class JukeboxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["ui-tests", "-platform", "offscreen"])

    def setUp(self):
        area = TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.music = Path(area.name) / "Music"
        self.music.mkdir()
        self.state = Path(area.name) / "settings.json"
        config, _ = defaults()
        config.update(roots=[str(self.music)], demo=True, usb=False, fullscreen=False)
        save(self.state, config)
        self.open_player()

    def open_player(self):
        self.box = box = Jukebox(state=self.state, silent=True)
        self.addCleanup(self.dispose, box)
        box.show()
        self.wait_for(lambda: box.worker is None)
        self.assertTrue(box.demo, box.message)
        self.assertEqual((len(box.albums), len(box.songs)), (10, 30))

    def dispose(self, box):
        self.wait_for(lambda: box.worker is None)
        if box.isVisible():
            box.close()
        box.deleteLater()
        QTest.qWait(5)

    def wait_for(self, condition):
        deadline = time.monotonic() + 5
        while not condition():
            if time.monotonic() >= deadline:
                self.fail(f"Timed out in {self.box.mode} with message {self.box.message!r}")
            # Let the Python indexer run while the Qt 6.8 event loop waits.
            # Repeated qWait calls can starve the initial tag-reader import.
            loop = QEventLoop()
            QTimer.singleShot(10, loop.quit)
            loop.exec()

    def press(self, *keys):
        for key in keys:
            if isinstance(key, str):
                for digit in key:
                    QTest.keyClick(self.box, K(ord(digit)), PAD)
            else:
                QTest.keyClick(self.box, key)
        self.app.processEvents()

    def test_window_keeps_its_title_and_flipbook_has_no_header(self):
        from unittest.mock import patch
        import sk_flipbook
        box = self.box
        self.assertEqual(box.windowTitle(), APP_NAME)
        box.preview_theme("flipbook")
        for album_open in (False, True):
            if album_open:
                box.full(0)
            with patch.object(sk_flipbook, 'label', wraps=sk_flipbook.label) as draw:
                box.grab()
            titles = [str(c.args[2]) for c in draw.call_args_list]
            self.assertNotIn(APP_NAME.upper(), titles)
            self.assertFalse(any(t.startswith("PAGE  ") for t in titles))
            self.assertNotIn('‹  Back to albums', titles)

    def test_keypad_enter_and_real_mp3_playback(self):
        box = self.box
        self.press("0")
        self.assertEqual((box.mode, box.digits), ("grid", "0"))
        self.press("0")
        self.assertEqual((box.mode, box.digits), ("grid", "00"))
        self.press("1")
        self.assertEqual((box.mode, box.focus), ("full", 0))
        self.press("03", K.Key_Backspace, "2")
        self.assertEqual((box.digits, box.row), ("00102", 1))
        self.assertIsNone(box.current)
        QTest.keyClick(box, K.Key_Enter, PAD)
        self.assertEqual((box.mode, box.digits, box.current), ("full", "001", (0, 1)))
        self.wait_for(lambda: box.audio.position > 100)
        self.press(K.Key_P)
        self.assertTrue(box.audio.paused)
        self.press(K.Key_P)
        self.assertFalse(box.audio.paused)
        self.press(K.Key_C, "00201", K.Key_Return)
        self.assertEqual(box.queue, [(1, 0)])
        box.audio.seek(box.audio.duration - 350)
        self.wait_for(lambda: box.current == (1, 0))
        self.assertFalse(box.queue)
        self.assertNotIn("Could not play", box.message)

    def test_incomplete_and_invalid_codes_leave_album_open_for_correction(self):
        box = self.box
        for code in ("000", "011"):
            self.press(code)
            self.assertEqual((box.mode, box.digits, box.message), ("grid", "", "Invalid Album"))
        self.press("01", K.Key_Return)
        self.assertIn("album number", box.message)
        self.press("0", "0", K.Key_Return)
        self.assertIn("track number", box.message)
        self.press("9")
        self.assertEqual((box.digits, box.message), ("010", "Invalid Song"))
        self.assertIsNone(box.current)
        self.press("00", K.Key_Return)
        self.assertEqual((box.digits, box.message), ("010", "Invalid Song"))
        self.assertIsNone(box.current)
        self.press("0", K.Key_Return)
        self.assertEqual((box.digits, box.current), ("0100", None))
        self.assertIn("track number", box.message)
        self.press("1", K.Key_Return)
        self.assertEqual((box.current, box.queue), ((9, 0), []))
        self.press(K.Key_N)
        self.assertEqual((box.current, box.queue), (None, []))

    def test_enter_after_invalid_selection_and_repeated_digit(self):
        box = self.box
        self.press("012", K.Key_Enter)
        self.assertEqual(box.mode, "grid")
        self.press("00199", K.Key_Enter)
        self.assertIsNone(box.current)
        self.assertEqual(box.message, "Invalid Song")
        self.press("022")
        self.assertEqual(box.digits, "00102")
        self.press(K.Key_Enter)
        self.assertEqual(box.current, (0, 1))

    def test_pages_full_view_and_shortcuts_wrap(self):
        box = self.box
        self.assertEqual(box.visible, [0, 1, 2, 3])
        self.press(K.Key_Left)
        self.assertEqual(box.visible, [8, 9])
        self.press(K.Key_Right, K.Key_Right)
        self.assertEqual(box.visible, [4, 5, 6, 7])
        self.press(K.Key_F3)
        self.assertEqual((box.mode, box.focus, box.digits), ("full", 6, "007"))
        self.press(K.Key_Escape, "010", K.Key_Right)
        self.assertEqual((box.mode, box.focus, box.digits), ("full", 0, "001"))
        self.press(K.Key_Left, K.Key_Escape)
        self.assertEqual(box.visible, [8, 9])
        self.press(K.Key_Return)
        self.assertEqual((box.mode, box.focus, box.page), ("grid", 9, 8))
        self.assertIn("number keys", box.message)
        self.press("0")
        self.assertFalse(box.message)
        self.press("10", K.Key_Down, K.Key_Return)
        self.assertEqual((box.mode, box.digits, box.current), ("full", "010", None))
        self.assertIn("track number", box.message)
        self.press("0", K.Key_Up, "2", K.Key_Down, K.Key_Return)
        self.assertEqual((box.mode, box.current), ("full", (9, 1)))
        self.press(K.Key_Up, K.Key_Enter)
        self.assertIn("track number", box.message)
        self.assertEqual((box.current, box.queue), ((9, 1), []))

    def test_three_digit_album_with_track_width_based_on_track_count(self):
        box = self.box
        source = Path(box.path((0, 0)))
        for n in range(1, 101):
            folder = self.music / "Band" / f"Album {n}"
            folder.mkdir(parents=True)
            (folder / "01 - First.mp3").touch()
        for n in range(2, 100):
            (folder / f"{n} - Track.mp3").touch()
        copyfile(source, folder / "100 - Last.mp3")
        self.press(K.Key_F5)
        self.wait_for(lambda: box.worker is None)
        self.assertFalse(box.demo)
        self.assertEqual((box.code((0, 0)), box.code((99, 99))), ("00101", "100100"))
        box.config["auto"] = True
        self.press("10010")
        self.assertIsNone(box.current)
        self.press("0")
        self.assertEqual((box.current, box.mode, box.digits), ((99, 99), "full", "100"))
        self.wait_for(lambda: box.audio.position > 0)

    def test_queue_edit_skip_priority_and_clear(self):
        box = self.box
        self.press("00101", K.Key_Return, "02", K.Key_Return, "03", K.Key_Return,
                   K.Key_L, K.Key_Down, K.Key_Backspace)
        self.assertEqual((box.mode, box.row, box.queue), ("queue", 0, [(0, 1)]))
        self.press(K.Key_Escape, K.Key_N)
        self.assertEqual(box.current, (0, 1))
        self.assertFalse(box.queue)
        playing = box.current
        self.press("00201", K.Key_Return, "02", K.Key_Return, "03", K.Key_Return)
        self.assertTrue(box.queue)
        self.press(K.Key_C)
        self.assertEqual(len(box.queue), 3)
        self.press(K.Key_L, K.Key_Return, K.Key_Return, K.Key_Return, K.Key_C)
        self.assertFalse(box.queue)
        self.assertEqual(box.current, playing)
        self.press(K.Key_N)
        self.assertIsNone(box.current)

    def test_last_requested_song_ends_without_starting_another_track(self):
        box = self.box
        self.press("00102", K.Key_Return)
        self.wait_for(lambda: box.audio.duration > 1000 and box.audio.position > 50)
        box.audio.seek(box.audio.duration - 350)
        self.wait_for(lambda: box.current is None)
        self.assertFalse(box.queue)
        self.assertNotIn("Could not play", box.message)
        self.assertEqual(box.ready_prompt(), "Select album and track")

    def test_fresh_start_keeps_cabinet_mapping_and_never_replays_the_old_queue(self):
        from sk_cabinet import DEFAULTS
        box = self.box
        box.config['cabinet'] = DEFAULTS.copy()
        box.add(box.songs[:4])
        self.assertEqual(len(box.queue), 3)
        self.press(K.Key_Q)
        self.open_player()
        box = self.box
        self.assertEqual(box.config['cabinet'], DEFAULTS)
        self.assertEqual((box.current, box.queue), (None, []))
        self.press(K.Key_Enter, K.Key_Enter)
        self.assertEqual(box.message, box.ALBUM_HINT)
        self.assertEqual((box.mode, box.current, box.queue), ('grid', None, []))
        self.press("00202", K.Key_Enter)
        self.wait_for(lambda: box.audio.position > 50)
        self.assertEqual((box.current, box.queue), ((1, 1), []))

    def test_nine_still_enters_numbers_and_does_not_intercept_a_later_digit(self):
        box = self.box
        self.press('009')
        self.assertEqual((box.mode, box.focus), ('full', 8))
        self.press(K.Key_C)
        QTest.keyPress(box, K.Key_9, PAD)
        self.assertEqual(box.digits, '9')
        QTest.keyRelease(box, K.Key_9, PAD)
        self.assertEqual(box.digits, '9')
        self.press(K.Key_C, "0")
        QTest.keyPress(box, K.Key_0)
        QTest.keyPress(box, K.Key_9)
        QTest.keyRelease(box, K.Key_0)
        QTest.keyRelease(box, K.Key_9)
        self.assertEqual((box.mode, box.focus), ('full', 8))

    def test_restart_remembers_volume_and_bindings_only(self):
        box = self.box
        box.config["bindings"] = {"Pause": int(K.Key_X), "Singles": int(K.Key_Y)}
        self.press(K.Key_PageDown, "00101", K.Key_Return, "02", K.Key_Return, "03", K.Key_Return, K.Key_Q)
        self.assertFalse(box.isVisible())
        self.open_player()
        box = self.box
        self.assertEqual(box.config["bindings"], {"Pause": int(K.Key_X)})
        self.assertEqual(box.config["volume"], 40)
        self.assertIsNone(box.current)
        self.assertFalse(box.queue)
        self.press(K.Key_P, K.Key_X)
        self.assertIsNone(box.current)
        self.press("00101", K.Key_Return)
        self.wait_for(lambda: box.audio.position > 50)
        self.press(K.Key_X)
        self.assertTrue(box.audio.paused)
        self.press(K.Key_X)
        self.assertFalse(box.audio.paused)

    def test_cabinet_display_and_mouse_controls(self):
        from PySide6.QtCore import QPoint
        box = self.box
        box.resize(1280, 1024)
        self.app.processEvents()
        self.assertEqual(box.grab().size(), box.size())
        QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=QPoint(840, 180))
        self.assertEqual((box.mode, box.focus), ("full", 2))
        self.app.processEvents()
        QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=QPoint(745, 119))
        self.assertEqual((box.digits, box.current), ("003", None))
        self.press("02", K.Key_Return)
        self.assertEqual(box.current, (2, 1))
        self.wait_for(lambda: box.audio.position > 150)
        self.assertEqual((box.mode, box.digits), ("full", "003"))
        self.press(K.Key_C)
        QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=QPoint(180, 180))
        self.assertEqual((box.mode, box.focus, box.queue), ("full", 0, []))
        self.app.processEvents()
        QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=QPoint(850, 89))
        self.assertFalse(box.queue)
        self.press("01", K.Key_Return)
        self.assertEqual(box.queue, [(0, 0)])
        self.press(K.Key_S)
        self.assertEqual(box.mode, "saver")
        self.press(K.Key_Return)
        self.assertEqual(box.mode, "grid")
        self.press(K.Key_E)
        exported = (self.state.parent / "Lists" / "SongList.txt").read_text().splitlines()
        self.assertEqual(len(exported), 30)
        self.assertTrue(exported[0].startswith(f"00101\t{box.albums[0].artist}"))

    def test_track_search_and_artist_jump(self):
        from PySide6.QtCore import QTimer
        def search(text):
            dialog = self.app.activeModalWidget()
            dialog.query.setText(text)
            dialog.accept()
            if dialog.isVisible():
                dialog.reject()
        QTimer.singleShot(30, lambda: search(self.box.albums[0].tracks[1].title.casefold()))
        self.press(K.Key_F)
        self.assertEqual(self.box.current, (0, 1))
        QTimer.singleShot(30, lambda: search(self.box.albums[7].artist.casefold()))
        self.press(K.Key_J)
        self.assertEqual(self.box.focus, 7)
        self.assertIn(7, self.box.visible)

    def test_cabinet_options_scan_and_remove_external_albums(self):
        from unittest.mock import patch
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QPushButton
        box = self.box
        drive = self.state.parent / "USB"
        folder = drive / "Band" / "Live"
        folder.mkdir(parents=True)
        song = folder / "01 - First.mp3"
        copyfile(box.path((0, 0)), song)
        buttons = []

        def enable_usb():
            dialog = self.app.activeModalWidget()
            buttons.extend(b.text() for b in dialog.findChildren(QPushButton))
            dialog.checks['usb'].click()
            dialog.findChild(QPushButton, "save").click()

        with patch("sk_jukebox.mounted_media", return_value=[drive]) as mounts:
            QTimer.singleShot(40, enable_usb)
            QTest.mouseClick(box.settings_button, Qt.MouseButton.LeftButton)
            self.wait_for(lambda: box.worker is None)
            self.assertNotIn("Phone settings", buttons)
            self.assertTrue(load(self.state)[0]["usb"])
            self.assertEqual([box.path(s) for s in box.songs], [str(song)])
            mounts.return_value = []
            box.media_changed()
            self.wait_for(lambda: box.worker is None)
            self.assertTrue(box.demo)
            self.assertTrue(song.is_file())

    def test_mouse_settings_in_every_theme_after_resize(self):
        from unittest.mock import patch
        box = self.box
        for theme in ("classic", "midnight", "vinyl", "flipbook"):
            box.configure(dict(box.config, theme=theme))
            for size in ((640, 440), (1280, 1024)):
                with self.subTest(theme=theme, size=size):
                    box.resize(*size)
                    self.app.processEvents()
                    button = box.settings_button
                    self.assertTrue(box.rect().contains(button.geometry()))
                    self.assertIs(box.childAt(button.geometry().center()), button)
                    self.assertEqual(button.focusPolicy(), Qt.FocusPolicy.NoFocus)
                    with patch("sk_jukebox.Options.exec", return_value=0) as options:
                        QTest.mouseClick(button, Qt.MouseButton.LeftButton, pos=button.rect().center())
                        options.assert_called_once()

    def test_saved_options_rescan_and_missing_artwork(self):
        from PySide6.QtCore import QTimer
        def edit():
            dialog = self.app.activeModalWidget()
            dialog.checks['demo'].setChecked(False)
            dialog.checks['tags'].setChecked(True)
            dialog.accept()
        QTimer.singleShot(30, edit)
        self.press(K.Key_F12)
        box = self.box
        self.wait_for(lambda: box.worker is None)
        self.assertEqual(box.albums, [])
        self.assertFalse(load(self.state)[0]['demo'])
        source = next((Path(__file__).parent.parent / "Demo Music").rglob("*.mp3"))
        copyfile(source, self.music / "Unknown.mp3")
        self.press(K.Key_F5)
        self.wait_for(lambda: box.worker is None)
        self.assertEqual(len(box.albums), 1)
        self.assertIsNone(box.albums[0].cover)
        self.assertFalse(box.grab().isNull())
        self.press("00101", K.Key_Enter)
        self.assertEqual(box.current, (0, 0))
