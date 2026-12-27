"""Flipbook input and animation lifetime on the muted, offscreen jukebox."""

from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import QEvent, QEventLoop, QSize, Qt, QTimer
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from sk_cabinet import DEFAULTS
from sk_config import defaults, load, save
from sk_jukebox import Jukebox
from sk_themes import preview


K = Qt.Key
PAD = Qt.KeyboardModifier.KeypadModifier
PREVIOUS, NEXT = K.Key_X, K.Key_Z


class FlipbookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["flipbook-tests", "-platform", "offscreen"])

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.music = root / "Music"
        self.music.mkdir()
        self.state = root / "settings.json"
        config, _ = defaults()
        config.update(roots=[str(self.music)], theme="flipbook", demo=True, page_size=2, auto=False,
                      usb=False, fullscreen=False,
                      cabinet=DEFAULTS | {"Previous page": int(PREVIOUS), "Next page": int(NEXT)})
        save(self.state, config)
        self.box = box = Jukebox(self.state, silent=True)
        self.addCleanup(self.close)
        box.resize(1280, 1024)
        box.show()
        self.wait(lambda: box.worker is None)
        self.assertEqual(box.config["theme"], "flipbook")
        self.assertTrue(box.demo)
        self.assertEqual(len(box.albums), 10)
        self.app.processEvents()

    def close(self):
        self.box.close()
        self.wait(lambda: self.box.worker is None)
        self.box.deleteLater()
        QTest.qWait(8)

    def wait(self, condition, timeout=4):
        deadline = time.monotonic() + timeout
        while not condition():
            if time.monotonic() >= deadline:
                self.fail(f"Timed out on {self.box.mode} page {self.box.page}: {self.box.message!r}")
            loop = QEventLoop()
            QTimer.singleShot(12, loop.quit)
            loop.exec()

    def settled(self):
        motion = self.box.motion
        self.wait(lambda: not motion.timer.isActive(), timeout=2)
        self.assertIsNone(motion.old)
        self.assertIsNone(motion.flight)

    def turn(self, key):
        QTest.keyClick(self.box, key)
        self.assertTrue(self.box.motion.timer.isActive())
        self.assertIsNotNone(self.box.motion.old)

    def repeat(self, key):
        event = QKeyEvent(QEvent.Type.KeyPress, int(key), Qt.KeyboardModifier.NoModifier, "", True, 1)
        self.app.sendEvent(self.box, event)

    def digits(self, code):
        for digit in code:
            QTest.keyClick(self.box, K(ord(digit)), PAD)

    def test_learned_arrows_repeat_and_wrap_before_animation_finishes(self):
        box = self.box
        for size in (2, 4):
            with self.subTest(size=size):
                box.configure(dict(box.config, page_size=size))
                self.turn(PREVIOUS)
                self.assertEqual((box.page, box.visible), (8, [8, 9]))
                self.repeat(PREVIOUS)
                self.assertEqual(box.page, 8 - size)
                QTest.keyClick(box, NEXT)
                self.assertEqual(box.page, 8)
                self.repeat(NEXT)
                self.assertEqual(box.page, 0)
                self.repeat(NEXT)
                self.assertEqual((box.page, box.focus), (size, size))
                self.settled()
                self.assertEqual(box.visible, list(range(size, size * 2)))

    def test_number_entry_during_turn_and_queue_during_disc_flight(self):
        box = self.box
        self.turn(NEXT)
        self.digits("00502")
        self.assertEqual((box.mode, box.focus, box.row, box.digits), ("full", 4, 1, "00502"))
        QTest.keyClick(box, K.Key_Enter, PAD)
        self.assertEqual((box.mode, box.current, box.digits), ("full", (4, 1), "005"))
        self.assertEqual(box.motion.flight, 4)
        self.assertTrue(box.motion.timer.isActive())
        # A full-album turn advances one album and updates the entered code.
        QTest.keyClick(box, K.Key_C)
        self.digits("010")
        self.turn(NEXT)
        self.assertEqual((box.focus, box.digits), (0, "001"))
        self.repeat(PREVIOUS)
        self.assertEqual((box.focus, box.digits), (9, "010"))
        self.digits("03")
        QTest.keyClick(box, K.Key_Enter, PAD)
        self.assertEqual((box.current, box.queue), ((4, 1), [(9, 2)]))
        self.wait(lambda: box.audio.position > 75)
        QTest.keyClick(box, K.Key_P)
        self.assertTrue(box.audio.paused)
        self.settled()
        self.assertEqual((box.current, box.queue), ((4, 1), [(9, 2)]))
        QTest.keyClick(box, K.Key_P)
        self.assertFalse(box.audio.paused)
        QTest.keyClick(box, K.Key_N)
        self.assertEqual((box.current, box.queue), ((9, 2), []))
        self.settled()

    def test_resize_and_theme_change_mid_turn(self):
        box = self.box
        self.turn(NEXT)
        box.resize(854, 480)
        self.app.processEvents()
        self.assertEqual(box.grab().size(), box.size())
        self.settled()
        self.assertEqual(box.visible, [2, 3])
        self.turn(PREVIOUS)
        box.configure(dict(box.config, theme="classic"))
        self.settled()
        QTest.keyClick(box, NEXT)
        self.assertEqual(box.page, 2)
        self.assertFalse(box.motion.timer.isActive())
        self.assertEqual(load(self.state)[0]["theme"], "classic")
        box.configure(dict(box.config, theme="flipbook"))
        self.turn(NEXT)
        self.settled()
        self.assertEqual(load(self.state)[0]["theme"], "flipbook")

    def test_single_album_turns_both_ways_without_changing_selection(self):
        box = self.box
        copyfile(box.path((0, 0)), self.music / "01 - Only track.mp3")
        self.turn(NEXT)
        QTest.keyClick(box, K.Key_F5)
        self.wait(lambda: box.worker is None)
        self.settled()
        self.assertFalse(box.demo)
        self.assertEqual(box.visible, [0])
        for key in (PREVIOUS, NEXT):
            self.turn(key)
            self.settled()
            self.assertEqual((box.page, box.focus), (0, 0))
            self.assertEqual(box.visible, [0])
            self.assertIsNone(box.current)
        self.assertFalse(box.grab().isNull())
        self.digits("00101")
        QTest.keyClick(box, K.Key_Enter, PAD)
        self.assertEqual(box.current, (0, 0))
        self.settled()

    def test_f8_during_turn_leaves_music_and_queue_alone(self):
        box = self.box
        box.add([(0, 0), (1, 0)])
        self.wait(lambda: box.audio.position > 75)
        self.turn(NEXT)
        QTest.keyClick(box, K.Key_F8)
        self.settled()
        self.assertEqual((box.current, box.queue), ((0, 0), [(1, 0)]))
        self.assertFalse(box.audio.paused)
        self.turn(PREVIOUS)
        self.settled()

    def test_chooser_preview_is_independent_of_active_turn(self):
        self.turn(NEXT)
        size = QSize(320, 256)
        sample = preview("flipbook", size)
        self.assertEqual(sample.size(), size)
        self.assertFalse(sample.isNull())
        self.settled()
        self.assertEqual(self.box.page, 2)

    def test_clicks_on_and_below_short_track_list_do_not_start_playback(self):
        box = self.box
        for n in range(3):
            copyfile(box.path((0, n)), self.music / f"{n+1:02} - Song {n}.mp3")
        box.refresh()
        self.wait(lambda: box.worker is None)
        box.grab()
        self.assertEqual(len(box.albums), 1)
        self.click(869, 790)
        self.assertEqual(box.mode, "full")
        self.assertIsNone(box.current)
        self.click(869, 790)
        self.assertIsNone(box.current)
        self.assertFalse(box.queue)
        self.assertEqual(box.mode, "full")
        self.click(900, 110)
        self.assertIsNone(box.current)
        self.assertEqual(box.digits, "001")
        self.digits("01")
        QTest.keyClick(box, K.Key_Enter, PAD)
        self.assertEqual(box.current, (0, 0))
        self.assertFalse(box.queue)
        self.assertEqual(box.mode, "full")

    def click(self, x, y):
        from PySide6.QtCore import QPoint
        QTest.mouseClick(self.box, Qt.MouseButton.LeftButton, pos=QPoint(x, y))
        self.app.processEvents()

    def test_numbered_track_up_next_and_return(self):
        b = self.box
        self.click(143, 175)
        self.assertEqual((b.mode, b.focus), ("full", 0))
        self.digits("01")
        QTest.keyClick(b, K.Key_Enter, PAD)
        self.assertEqual(b.current, (0, 0))
        b.add([(0, 1), (0, 2)])
        self.click(145, 42)  # The old prompt area has no hidden Back button.
        self.assertEqual(b.mode, "full")
        QTest.keyClick(b, K.Key_C)
        self.app.processEvents()
        self.assertEqual(b.mode, "grid")
        self.click(1110, 922)  # Up Next
        self.assertEqual(b.mode, "queue")
        self.click(160, 187)
        self.assertEqual(b.row, 1)
        QTest.keyClick(b, K.Key_Return)
        self.assertEqual(b.queue, [(0, 1)])
        self.app.processEvents()
        self.click(298, 52)
        self.assertEqual(b.mode, "queue")
        QTest.keyClick(b, K.Key_C)
        self.app.processEvents()
        self.assertEqual(b.mode, "grid")
        # The only mouse arrows are now in the footer.
        arrows = [rect for rect, _ in b.regions[b._body_hits:]
                  if rect.width() == 34 and rect.height() == 32]
        self.assertEqual(len(arrows), 2)
        self.click(round(arrows[1].center().x()), round(arrows[1].center().y()))
        self.assertIsNotNone(b.motion.old)

    def test_enable_then_change_during_turn(self):
        b = self.box
        b.configure(dict(b.config, theme="classic"))
        b.configure(dict(b.config, theme="flipbook"))
        self.assertEqual(load(self.state)[0]['theme'], 'flipbook')
        self.turn(NEXT)
        b.configure(dict(b.config, theme="midnight"))
        self.settled()
        self.assertEqual(load(self.state)[0]['theme'], 'midnight')

    def test_projected_sheet_moves_then_releases_both_page_images(self):
        b = self.box
        for width, height in [(1280, 1024), (1280, 720), (640, 440)]:
            with self.subTest(width=width, height=height):
                b.resize(width, height)
                self.app.processEvents()
                self.turn(NEXT)
                m = b.motion
                def sample(fraction):
                    now = m.start + m.duration*fraction
                    with patch("sk_display.time", SimpleNamespace(monotonic=lambda: now)):
                        return b.grab().toImage().copy(0, height//5, width, height//2)
                start = sample(0)
                moving = sample(.37)
                reverse = sample(.65)
                final = sample(2)
                self.assertNotEqual(start, moving)
                self.assertNotEqual(moving, reverse)
                self.assertNotEqual(reverse, final)
                self.assertIsNone(m.new)
                self.assertIsNone(m.old)
                self.assertFalse(m.timer.isActive())

    def test_sound_follows_turns_and_does_not_change_playback(self):
        b = self.box
        b.add([(0, 0), (1, 0)])
        self.wait(lambda: b.audio.position > 70)
        pos = b.audio.position
        with patch.object(b.audio, "page_turn") as sound:
            self.turn(NEXT)
            self.repeat(NEXT)
            sound.assert_called_once()
            self.settled()
            self.turn(PREVIOUS)
            self.assertEqual(sound.call_count, 2)
            QTest.keyClick(b, K.Key_Return)
            self.turn(NEXT)
            self.assertEqual(sound.call_count, 3)
            b.configure(dict(b.config, page_sound=False))
            self.assertFalse(load(self.state)[0]['page_sound'])
            self.turn(PREVIOUS)
            self.assertEqual(sound.call_count, 3)
            b.configure(dict(b.config, page_sound=True, theme='classic'))
            QTest.keyClick(b, PREVIOUS)
            self.assertEqual(sound.call_count, 3)
            b.configure(dict(b.config, theme='flipbook'))
            b.overlay('queue')
            QTest.keyClick(b, NEXT)
            self.assertEqual(sound.call_count, 3)  # Only one row, no page turn.
        self.assertGreater(b.audio.position, pos)
        self.assertEqual((b.current, b.queue), ((0, 0), [(1, 0)]))
