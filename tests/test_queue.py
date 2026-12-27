"""Local track requests with generated silent audio."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
import wave
from unittest.mock import patch

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from sk_cabinet import DEFAULTS
from sk_config import defaults, load, save
from sk_jukebox import Jukebox


K = Qt.Key
CLEAR = K.Key_X


class QueueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["queue-tests", "-platform", "offscreen"])

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        for i in range(1, 11):
            folder = root / "Artist" / f"Album {i:02}"
            folder.mkdir(parents=True)
            for j in range(1, 4):
                with wave.open(str(folder / f"{j:02} - Song.wav"), "wb") as wav:
                    wav.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
                    wav.writeframes(bytes(8 * 8000 * 2))
        config, _ = defaults()
        config.update(roots=[str(root)], demo=False, usb=False, auto=False, fullscreen=False,
                      cabinet=DEFAULTS | {"Clear": int(CLEAR)})
        self.state = root / "settings.json"
        save(self.state, config)
        self.open_player()

    def open_player(self):
        self.box = Jukebox(state=self.state, silent=True)
        self.addCleanup(self.close, self.box)
        self.box.show()
        self.wait(lambda: self.box.worker is None)
        self.assertEqual(len(self.box.songs), 30)
        return self.box

    def close(self, box):
        if box.isVisible():
            box.close()
        box.deleteLater()
        QTest.qWait(8)

    def wait(self, condition):
        deadline = time.monotonic() + 4
        while not condition():
            if time.monotonic() > deadline:
                self.fail(f"Timed out with {self.box.current=}, {self.box.queue=}, {self.box.message=}")
            QTest.qWait(10)

    def request(self, *codes):
        for code in codes:
            if self.box.mode == "full":
                QTest.keyClick(self.box, CLEAR)
            QTest.keyClicks(self.box, code)
            QTest.keyClick(self.box, K.Key_Return)

    def assert_settings_only(self):
        text = self.state.read_text()
        saved = json.loads(text)
        self.assertNotIn("pending", saved)
        self.assertNotIn("restore", saved)
        self.assertNotIn("queue", saved)
        self.assertNotIn(".wav", text)

    def test_fourth_waiting_request_is_refused_until_a_place_opens(self):
        b = self.box
        self.request("00101", "00201", "00302", "00403")
        waiting = [(1, 0), (2, 1), (3, 2)]
        self.assertEqual((b.current, b.queue), ((0, 0), waiting))
        self.request("00502")
        self.assertEqual((b.current, b.queue), ((0, 0), waiting))
        self.assertIn("full", b.message.lower())
        QTest.keyClick(b, K.Key_N)
        self.assertEqual((b.current, b.queue), (waiting[0], waiting[1:]))
        self.request("00502")
        self.assertEqual((b.current, b.queue), (waiting[0], waiting[1:] + [(4, 1)]))

    def test_batch_from_idle_has_one_playing_and_three_waiting(self):
        b = self.box
        b.add(b.songs[:6])
        self.assertEqual(b.current, b.songs[0])
        self.assertEqual(b.queue, b.songs[1:4])

    def test_flipbook_animates_only_accepted_requests_while_first_disc_is_moving(self):
        b = self.box
        b.configure(dict(b.config, theme="flipbook", queue_limit=3))
        first, second, third, fourth = b.songs[::3][:4]
        self.request("00101")
        self.assertEqual((b.current, b.motion.flight), (first, first[0]))
        self.assertFalse(b.motion.drops)
        self.request("00201")
        self.assertEqual([(d.slot, d.song) for d in b.motion.drops], [(0, second)])
        self.request("00201", "00101")
        self.assertEqual([(d.slot, d.song) for d in b.motion.drops], [(0, second)])
        self.request("00301", "00401", "00501")
        self.assertIn("full", b.message.lower())
        self.assertEqual((b.current, b.motion.flight), (first, first[0]))
        self.assertEqual(b.queue, [second, third, fourth])
        self.assertEqual([(d.slot, d.song) for d in b.motion.drops], list(enumerate(b.queue)))
        b.motion.frame(b, time.monotonic() + 5)
        self.assertIsNone(b.motion.flight)
        self.assertFalse(b.motion.drops)
        self.assertFalse(b.motion.timer.isActive())
        self.assertEqual(b.queue, [second, third, fourth])

    def test_flipbook_retargets_moving_discs_after_removal_and_advance(self):
        b = self.box
        b.configure(dict(b.config, theme="flipbook", queue_limit=3))
        first, second, third, fourth = b.songs[::3][:4]
        self.request("00101", "00201", "00301", "00401")
        QTest.keyClick(b, K.Key_L)
        QTest.keyClick(b, K.Key_Down)
        QTest.keyClick(b, K.Key_Return)
        b.motion.frame(b, time.monotonic())
        self.assertEqual(b.queue, [second, fourth])
        self.assertEqual([(d.slot, d.song) for d in b.motion.drops], [(0, second), (1, fourth)])
        b.audio.finished.emit()
        b.motion.frame(b, time.monotonic())
        self.assertEqual((b.current, b.motion.flight), (second, second[0]))
        self.assertEqual([(d.slot, d.song) for d in b.motion.drops], [(0, fourth)])
        b.configure(dict(b.config, theme="classic"))
        self.assertIsNone(b.motion.flight)
        self.assertFalse(b.motion.drops)
        self.assertFalse(b.motion.timer.isActive())
        self.assertEqual((b.current, b.queue), (second, [fourth]))

    def test_player_tab_saves_limit_and_cancel_keeps_it(self):
        from sk_options import Options

        b = self.box

        def player_tab():
            dialog = Options(b.config, b.defaults, b)
            self.addCleanup(self.close, dialog)
            dialog.tabs.setCurrentIndex(1)
            self.assertEqual(dialog.tabs.tabText(1), "Player")
            return dialog

        dialog = player_tab()
        self.assertNotIn("restore", dialog.checks)
        self.assertNotIn("whole", dialog.checks)
        combo = dialog.queue_limit
        self.assertEqual([combo.itemData(i) for i in range(combo.count())], list(range(1, 11)))
        self.assertEqual(combo.currentData(), 3)
        combo.setCurrentIndex(9)
        dialog.accept()
        b.configure(dialog.config)
        self.assertEqual(load(self.state)[0]["queue_limit"], 10)

        reopened = player_tab()
        self.assertEqual(reopened.queue_limit.currentData(), 10)
        reopened.queue_limit.setCurrentIndex(0)
        reopened.reject()
        self.assertEqual(b.config["queue_limit"], 10)
        self.assertEqual(load(self.state)[0]["queue_limit"], 10)

    def test_limit_defaults_to_three_and_validates_saved_values(self):
        state = self.state.with_name("old-settings.json")
        state.write_text("{}")
        self.assertEqual(load(state)[0]["queue_limit"], 3)
        for value, expected in ((0, 1), (7, 7), (99, 10), ("5", 3), (True, 3)):
            with self.subTest(value=value):
                save(state, dict(self.box.config, queue_limit=value))
                self.assertEqual(load(state)[0]["queue_limit"], expected)

    def test_one_to_ten_waiting_excludes_current_and_only_settings_survive_restart(self):
        b = self.box
        b.configure(dict(b.config, queue_limit=1))
        self.request("00101", "00102", "00201")
        self.assertEqual((b.current, b.queue), ((0, 0), [(0, 1)]))
        self.assertIn("full", b.message.lower())
        b.configure(dict(b.config, queue_limit=10))
        b.add(b.songs[2:14])
        self.assertEqual((b.current, b.queue), (b.songs[0], b.songs[1:11]))
        self.assert_settings_only()
        b.configure(dict(b.config, volume=37))
        self.assert_settings_only()
        b.close()
        self.assert_settings_only()
        with patch("sk_jukebox.Audio.play") as play:
            b = self.open_player()
            self.assertEqual((b.config["queue_limit"], b.config["volume"]), (10, 37))
            self.assertEqual((b.current, b.queue), (None, []))
            for _ in range(2):
                QTest.keyClick(b, K.Key_Return)
                self.assertEqual((b.mode, b.digits, b.message), ("grid", "", b.ALBUM_HINT))
                self.assertEqual((b.current, b.queue), (None, []))
            QTest.keyClick(b, K.Key_P)
            play.assert_not_called()

    def test_old_saved_queue_is_ignored_and_dropped_on_save(self):
        b = self.box
        paths = [b.path(song) for song in b.songs[:4]]
        b.close()
        legacy = json.loads(self.state.read_text())
        legacy.update(restore=True, pending=paths, volume=39)
        self.state.write_text(json.dumps(legacy))
        config, _ = load(self.state)
        self.assertNotIn("restore", config)
        self.assertNotIn("pending", config)
        with patch("sk_jukebox.Audio.play") as play:
            b = self.open_player()
            self.assertEqual(b.config["volume"], 39)
            self.assertEqual((b.current, b.queue), (None, []))
            self.assertNotIn("restored", b.message.lower())
            QTest.keyClick(b, K.Key_P)
            play.assert_not_called()
        b.close()
        self.assert_settings_only()

    def test_lowering_limit_preserves_requests_until_below_limit(self):
        b = self.box
        b.configure(dict(b.config, queue_limit=5))
        b.add(b.songs[:6])
        b.configure(dict(b.config, queue_limit=2))
        self.assertEqual((b.current, b.queue), (b.songs[0], b.songs[1:6]))
        b.refresh()
        self.wait(lambda: b.worker is None)
        self.assertEqual((b.current, b.queue), (b.songs[0], b.songs[1:6]))
        self.assertEqual(load(self.state)[0]["queue_limit"], 2)
        self.assert_settings_only()
        for i in range(4):
            b.add([b.songs[6]])
            self.assertIn("full", b.message.lower())
            self.assertEqual((b.current, b.queue), (b.songs[i], b.songs[i+1:6]))
            QTest.keyClick(b, K.Key_N)
        b.add([b.songs[6]])
        self.assertEqual((b.current, b.queue), (b.songs[4], b.songs[5:7]))

    def test_batch_fills_only_free_places_and_skips_duplicates(self):
        b = self.box
        self.request("00101", "00201")
        b.add([(1, 0), (1, 1), (1, 2)])
        self.assertEqual((b.current, b.queue), ((0, 0), [(1, 0), (1, 1), (1, 2)]))
        QTest.keyClick(b, K.Key_N)
        b.add([(2, 0), (2, 1), (2, 2)])
        self.assertEqual((b.current, b.queue), ((1, 0), [(1, 1), (1, 2), (2, 0)]))
        self.assertIn('full', b.message.lower())

    def test_random_shortcut_is_gone_and_single_song_stops(self):
        b = self.box
        self.assertNotIn("Random", b.keys)
        QTest.keyClick(b, K.Key_R)
        self.assertIsNone(b.current)
        self.request("00101")
        QTest.keyClick(b, K.Key_R)
        self.assertEqual((b.current, b.queue), ((0, 0), []))
        b.audio.finished.emit()
        self.assertEqual((b.current, b.queue), (None, []))
        self.assert_settings_only()

    def test_zero_track_never_interrupts_playback_or_animates_a_disc(self):
        b = self.box
        b.configure(dict(b.config, queue_limit=1, theme="flipbook"))
        self.request("00102")
        b.motion.frame(b, time.monotonic() + 5)
        for code in ("00400", "0040"):
            with self.subTest(code=code):
                self.request(code)
                self.assertEqual((b.current, b.queue), ((0, 1), []))
                self.assertIsNone(b.motion.flight)
                self.assertFalse(b.motion.drops)
        b.audio.finished.emit()
        self.assertEqual((b.current, b.queue), (None, []))

    def test_last_song_stops_even_if_two_consecutive_tracks_were_requested(self):
        b = self.box
        for code, song in (("00702", (6, 1)), ("00402", (3, 1))):
            with self.subTest(code=code):
                self.request("00401", code)
                self.assertEqual((b.current, b.queue), ((3, 0), [song]))
                b.audio.finished.emit()
                self.assertEqual((b.current, b.queue), (song, []))
                b.audio.finished.emit()
                self.assertEqual((b.current, b.queue), (None, []))

    def test_zero_track_does_not_bypass_the_queue_limit_or_reorder_requests(self):
        b = self.box
        self.request("00102", "00201", "00302", "00403")
        waiting = [(1, 0), (2, 1), (3, 2)]
        self.assertEqual(b.queue, waiting)
        self.assertEqual(len(b.queue), b.config["queue_limit"])
        self.request("00500")
        self.assertEqual((b.current, b.queue), ((0, 1), waiting))
        self.assertEqual(b.message, "Invalid Song")
        self.assert_settings_only()
        for index, song in enumerate(waiting):
            b.audio.finished.emit()
            self.assertEqual((b.current, b.queue), (song, waiting[index + 1:]))

    def check_request_priority(self, advance):
        b = self.box
        self.request("00101", "00401")
        QTest.keyClick(b, CLEAR)
        QTest.keyClicks(b, "007")  # Browse a different album during playback.
        self.assertEqual(b.focus, 6)
        for expected in ((3, 0), None):
            advance()
            self.assertEqual(b.current, expected)
            self.assertFalse(b.queue)
        self.assert_settings_only()

    def test_finish_plays_waiting_requests_then_stops(self):
        self.check_request_priority(self.box.audio.finished.emit)

    def test_manual_next_plays_waiting_requests_then_stops(self):
        self.check_request_priority(lambda: QTest.keyClick(self.box, K.Key_N))

    def test_hold_cancel_plays_waiting_requests_then_stops(self):
        b = self.box

        def hold():
            QTest.keyPress(b, CLEAR)
            self.assertTrue(b.hold_clear.isActive())
            b.hold_clear.stop()
            b.hold_clear.timeout.emit()
            QTest.keyRelease(b, CLEAR)

        self.check_request_priority(hold)

    def test_decoder_advances_once_then_stops_before_album_end(self):
        b = self.box
        self.request("00601", "00602")
        for song, following in (((5, 0), (5, 1)), ((5, 1), None)):
            self.wait(lambda: b.current == song and b.audio.duration > 1000 and b.audio.position > 75)
            b.audio.seek(b.audio.duration - 300)
            self.wait(lambda: b.current == following)
            self.assertNotIn("Could not play", b.message)
        self.assertFalse(b.queue)

    def test_learned_clear_never_deletes_waiting_songs(self):
        b = self.box
        self.request("00101", "00302", "00403")
        QTest.keyClick(b, CLEAR)
        QTest.keyClicks(b, "002")
        self.assertEqual(b.digits, "002")
        QTest.keyClick(b, CLEAR)
        self.assertEqual((b.mode, b.digits), ("grid", ""))
        self.assertEqual((b.current, b.queue), ((0, 0), [(2, 1), (3, 2)]))
        QTest.keyClick(b, K.Key_L)
        QTest.keyClick(b, CLEAR)
        self.assertEqual((b.mode, b.current, b.queue), ("grid", (0, 0), [(2, 1), (3, 2)]))
        b.audio.finished.emit()
        self.assertEqual((b.current, b.queue), ((2, 1), [(3, 2)]))

    def test_two_second_hold_skips_once_without_editing_track_number(self):
        b = self.box
        self.request("00101", "00201", "00301", "00401")
        QTest.keyClicks(b, "02")
        self.assertEqual(b.hold_clear.interval(), 2000)
        self.assertTrue(b.hold_clear.isSingleShot())
        QTest.keyPress(b, K.Key_C)
        QTest.qWait(1500)
        self.assertEqual((b.current, b.digits), ((0, 0), "00402"))
        self.wait(lambda: b.current == (1, 0))
        self.assertFalse(b.hold_clear.isActive())
        for kind in (QEvent.Type.KeyRelease, QEvent.Type.KeyPress):
            event = QKeyEvent(kind, int(K.Key_C), Qt.KeyboardModifier.NoModifier, "", True, 1)
            self.app.sendEvent(b, event)
        self.assertFalse(b.hold_clear.isActive())
        QTest.keyRelease(b, K.Key_C)
        self.assertEqual((b.mode, b.digits), ("full", "00402"))
        self.assertEqual((b.current, b.queue), ((1, 0), [(2, 0), (3, 0)]))
        QTest.keyClick(b, K.Key_C)
        self.assertEqual(b.digits, "0040")

    def test_learned_hold_skips_only_the_track_present_at_press(self):
        b = self.box
        b.hold_clear.setInterval(50)
        self.request("00101", "00201", "00301", "00401")
        QTest.keyPress(b, CLEAR)
        b.audio.finished.emit()
        self.wait(lambda: not b.hold_clear.isActive())
        QTest.keyRelease(b, CLEAR)
        self.assertEqual((b.current, b.queue), ((1, 0), [(2, 0), (3, 0)]))
        QTest.keyPress(b, CLEAR)
        self.wait(lambda: not b.hold_clear.isActive())
        QTest.keyRelease(b, CLEAR)
        self.assertEqual((b.current, b.queue), ((2, 0), [(3, 0)]))
        self.assertEqual((b.mode, b.digits), ("full", "004"))

    def test_hold_without_a_current_track_leaves_idle_player_and_digits_untouched(self):
        b = self.box
        b.hold_clear.setInterval(50)
        QTest.keyClicks(b, "0020")
        QTest.keyPress(b, CLEAR)
        self.wait(lambda: not b.hold_clear.isActive())
        QTest.keyRelease(b, CLEAR)
        self.assertEqual((b.mode, b.digits), ("full", "0020"))
        self.assertEqual((b.current, b.queue), (None, []))
        QTest.keyClick(b, CLEAR)
        self.assertEqual(b.digits, "002")

    def test_waiting_requests_leave_footer_clear_in_all_themes(self):
        import sk_flipbook
        from sk_config import THEMES

        b = self.box
        self.request("00101", "00201", "00302")
        QTest.keyClick(b, CLEAR)
        for theme in THEMES:
            with self.subTest(theme=theme):
                b.config["theme"] = theme
                with patch.object(b, "text", wraps=b.text) as draw, \
                        patch.object(sk_flipbook, "label", wraps=sk_flipbook.label) as label:
                    b.grab()
                captions = [c.args[1] for c in draw.call_args_list]
                captions.extend(c.args[2] for c in label.call_args_list)
                self.assertFalse(any("Added to queue" in str(v) for v in captions))
                self.assertEqual(captions.count("Albums"), 1)
                self.assertIn("Select", captions)
                self.assertEqual(b.queue, [(1, 0), (2, 1)])
        b.audio.finished.emit()
        self.assertEqual((b.current, b.queue), ((1, 0), [(2, 1)]))
        QTest.keyClick(b, K.Key_L)
        QTest.keyClick(b, K.Key_Return)
        self.assertFalse(b.queue)
