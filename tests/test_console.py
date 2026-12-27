"""The animated cabinets share keypad behaviour but have different moving parts."""
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from sk_config import defaults, save
from sk_console import artwork
from sk_display import CONSOLE_THEMES
from sk_jukebox import Jukebox

K = Qt.Key


class CabinetAnimationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(['cabinet', '-platform', 'offscreen'])

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        for album in range(1, 6):
            folder = root / 'Band' / f'Record {album}'
            folder.mkdir(parents=True)
            for i in range(1, 19):
                (folder / f'{i:02} - Track {i}.wav').touch()
        state = root / 'settings.json'
        config, _ = defaults()
        save(state, dict(config, roots=[str(root)], demo=False, tags=False, usb=False,
                         auto=False, fullscreen=False, queue_limit=10, page_size=4))
        self.box = b = Jukebox(state, silent=True)
        self.addCleanup(b.deleteLater)
        self.addCleanup(b.close)
        b.resize(1280, 720)
        b.show()
        deadline = time.monotonic()+5
        while b.worker and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertIsNone(b.worker)
        b.clock.stop()
        self.enterContext(patch.object(b.audio, 'play'))
        self.enterContext(patch.object(b.audio, 'page_turn'))

    def choose(self, theme):
        b = self.box
        b.current, b.focus, b.queue = None, 0, []
        b.configure(dict(b.config, theme=theme))
        b.grab()
        return b

    def test_pick_starts_from_the_right_sleeve_then_accepts_a_new_album(self):
        for theme in CONSOLE_THEMES:
            with self.subTest(theme=theme):
                b = self.choose(theme)
                QTest.keyClicks(b, '00512')
                self.assertEqual(b.entered_track(), 11)
                QTest.keyClick(b, K.Key_Return)
                self.assertEqual((b.mode, b.visible, b.current, b.digits), ('grid', [4], (4, 11), ''))
                self.assertEqual(b.motion.playing.source, artwork(theme).cover_box(b, 538, 0))
                QTest.keyClicks(b, '00402')
                QTest.keyClick(b, K.Key_Return)
                b.grab()
                self.assertEqual((b.mode, b.queue, b.digits), ('grid', [(3, 1)], ''))
                drop, = b.motion.drops
                self.assertEqual(drop.source, artwork(theme).cover_box(b, 538, 3))
                self.assertEqual(drop.slot, 0)
                QTest.keyClicks(b, '00402')
                QTest.keyClick(b, K.Key_Return)
                self.assertEqual(b.mode, 'full')
                self.assertEqual(b.motion.drops, [drop])

    def test_transitions_use_both_pages_and_leave_the_deck_in_place(self):
        for theme in CONSOLE_THEMES:
            with self.subTest(theme=theme):
                b = self.choose(theme)
                for direction in (1, -1):
                    b.turn(direction)
                    self.assertEqual(b.motion.old.height(), 538)
                    self.assertNotEqual(b.motion.old.toImage(), b.motion.new.toImage())
                    b.motion.start = time.monotonic() - .33
                    with patch.object(artwork(theme), 'transition', wraps=artwork(theme).transition) as paint:
                        moving = b.grab().toImage()
                    self.assertEqual(paint.call_args.args[-1], direction)
                    b.motion.start -= 1
                    final = b.grab().toImage()
                    self.assertNotEqual(moving.copy(0, 0, 1280, 538), final.copy(0, 0, 1280, 538))
                    self.assertEqual(moving.copy(0, 538, 1280, 182), final.copy(0, 538, 1280, 182))
                    self.assertIsNone(b.motion.old)
                    b.audio.page_turn.assert_not_called()

    def test_active_meters_follow_levels_without_moving_the_keys(self):
        for theme in CONSOLE_THEMES:
            with self.subTest(theme=theme):
                b = self.choose(theme)
                b.current = (1, 0)
                b.audio.levels = [0.] * 32
                idle = b.grab().toImage()
                b.audio.levels = [1.] * 32
                peak = b.grab().toImage()
                self.assertNotEqual(idle.copy(696, 551, 258, 112), peak.copy(696, 551, 258, 112))
                self.assertEqual(idle.copy(0, 684, 1280, 36), peak.copy(0, 684, 1280, 36))

    def test_playback_lights_keep_the_grid_clickable_across_resize(self):
        for theme in CONSOLE_THEMES:
            with self.subTest(theme=theme):
                b = self.choose(theme)
                b.current = (0, 0)
                for height in (720, 1024):
                    b.resize(1280, height)
                    with patch.object(type(b.audio), 'position', 0):
                        first = b.grab().toImage()
                    cache = b.motion.grid_cache
                    with patch.object(type(b.audio), 'position', 730):
                        second = b.grab().toImage()
                    self.assertIs(cache, b.motion.grid_cache)
                    self.assertNotEqual(first.copy(0, 0, 1280, height-182),
                                        second.copy(0, 0, 1280, height-182))
                    self.assertEqual(b._body_hits, 4)
                    self.assertTrue(all(rect.bottom() <= height-182 for rect, _ in b.regions[:4]))
                QTest.mouseClick(b, Qt.MouseButton.LeftButton, pos=b.regions[3][0].center().toPoint())
                self.assertEqual((b.mode, b.focus), ('full', 3))
                b.resize(1280, 720)

    def test_typing_during_a_transition_interrupts_it_without_dropping_digits(self):
        for theme in CONSOLE_THEMES:
            with self.subTest(theme=theme):
                b = self.choose(theme)
                b.turn(1)
                b.turn(-1)
                b.turn(1)
                QTest.keyClicks(b, '0030')
                b.grab()
                self.assertIsNone(b.motion.old)
                self.assertEqual((b.mode, b.focus, b.digits), ('full', 2, '0030'))
                QTest.keyClick(b, K.Key_C)
                QTest.keyClick(b, K.Key_C)
                self.assertEqual((b.mode, b.page, b.digits), ('grid', 0, ''))
