"""Exercise moving track rows with an offscreen player and a simulated clock."""
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from sk_config import THEMES, defaults, save
from sk_jukebox import Jukebox
from sk_scroll import TrackScroll

K = Qt.Key


class TrackScrollTests(unittest.TestCase):
    def test_scroll_pauses_and_reverses_at_complete_rows(self):
        scroll = TrackScroll()
        self.assertEqual(scroll.rows(17, 15, 33, 0), (0, 15, 0))
        for direction, expected in [(1, (2, 17, 0)), (-1, (0, 15, 0))]:
            now = scroll.ready
            self.assertFalse(scroll.step(now - 1))
            for tick in range(1, 150):
                old = scroll.offset
                scroll.step(now + tick * .05)
                self.assertLessEqual(abs(scroll.offset - old), 1)
                if direction != scroll.direction:
                    break
            self.assertEqual(scroll.direction, -direction)
            self.assertEqual(scroll.rows(17, 15, 33, 0), expected)
            self.assertFalse(scroll.step(now + tick * .05 + 1))


class AlbumScrollTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(['scroll', '-platform', 'offscreen'])

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        for folder, count in [('Long', 40), ('Short', 4)]:
            (root / folder).mkdir()
            for n in range(count):
                (root / folder / f'{n+1:02} - Item {n+1}.wav').touch()
        config, _ = defaults()
        config.update(roots=[str(root)], demo=False, usb=False, auto=False, whole=True, fullscreen=False)
        state = root / 'settings.json'
        save(state, config, [])
        self.box = b = Jukebox(state, silent=True)
        self.addCleanup(b.deleteLater)
        self.addCleanup(b.close)
        b.resize(1280, 720)
        b.show()
        deadline = time.monotonic() + 5
        while b.worker and time.monotonic() < deadline:
            QTest.qWait(10)
        self.assertEqual([len(a.tracks) for a in b.albums], [40, 4])
        b.clock.stop()
        self.now = 100.
        self.enterContext(patch('sk_scroll.monotonic', lambda: self.now))
        self.enterContext(patch('sk_jukebox.time', SimpleNamespace(monotonic=lambda: self.now)))

    def open_album(self, theme, index=0):
        b = self.box
        b.config['theme'] = theme
        b.full(index)
        b.motion.reset()
        b.grab()
        return b.track_scroll

    def advance(self, seconds):
        for _ in range(round(seconds * 20)):
            self.now += .05
            self.box.tick()

    def test_long_albums_scroll_without_changing_selection_and_short_albums_stay_still(self):
        b = self.box
        for theme in THEMES:
            with self.subTest(theme=theme):
                scroll = self.open_album(theme)
                self.advance(1.95)
                self.assertEqual(scroll.offset, 0)
                self.advance(.15)
                self.assertGreater(scroll.offset, 0)
                self.advance(5)
                self.assertGreater(scroll.offset, 33)
                self.assertEqual((b.focus, b.row, b.digits, b.current, b.queue), (0, 0, '1', None, []))
                with patch.object(b, 'add') as add:
                    QTest.keyClick(b, K.Key_Return)
                    add.assert_called_once_with([(0, 0)])
                b.grab()
                self.assertEqual(scroll.offset, 0)
                scroll = self.open_album(theme, 1)
                self.advance(15)
                self.assertEqual((scroll.limit, scroll.offset), (0, 0))

    def test_flipbook_disc_slide_does_not_reset_start_timer(self):
        b = self.box
        scroll = self.open_album('flipbook')
        opened = self.now
        b.motion.timer.start()
        self.advance(.45)
        b.motion.timer.stop()
        self.assertEqual(scroll.ready, opened + 2.)
        self.now = opened + 2.
        b.tick()
        self.assertEqual(scroll.offset, 0.)
        self.advance(.05)
        self.assertGreater(scroll.offset, 0.)

    def test_moving_rows_match_clicks_and_whole_album_stays_fixed(self):
        b = self.box
        for theme in THEMES:
            with self.subTest(theme=theme):
                scroll = self.open_album(theme)
                count, capacity, line = scroll.layout
                top = 158 if theme == 'flipbook' else 76
                scroll.offset = 1.5 * line
                b.grab()
                with patch.object(b, 'add') as add:
                    QTest.mouseClick(b, Qt.MouseButton.LeftButton, pos=QPoint(820, top+2*line))
                    add.assert_called_once_with([(0, 3)])
                self.assertEqual((b.mode, b.row, b.digits), ('full', 3, '1'))
                b.grab()  # Apply the click before resuming the scroll.
                scroll.offset = scroll.limit
                b.grab()
                with patch.object(b, 'add') as add:
                    QTest.mouseClick(b, Qt.MouseButton.LeftButton, pos=QPoint(820, top+capacity*line-5))
                    add.assert_called_once_with([(0, count-1)])
                b.grab()
                with patch.object(b, 'all_tracks') as whole:
                    QTest.mouseClick(b, Qt.MouseButton.LeftButton, pos=QPoint(820, 485 if theme == 'flipbook' else 510))
                    whole.assert_called_once_with()

    def test_pointer_pauses_and_manual_input_anchors_the_list(self):
        b = self.box
        scroll = self.open_album('classic')
        self.advance(10)
        before = scroll.offset
        self.assertGreater(before, 0)
        QTest.mouseMove(b, QPoint(850, 170))
        self.advance(3)
        self.assertEqual(scroll.offset, before)
        self.advance(5)
        self.assertGreater(scroll.offset, before)
        QTest.keyClick(b, K.Key_Down)
        b.grab()
        self.advance(10)
        self.assertEqual((scroll.offset, b.row), (0, 1))
        QTest.keyClick(b, K.Key_4)
        self.advance(10)
        self.assertEqual((scroll.offset, b.digits), (0, '14'))
        QTest.keyClick(b, K.Key_0)
        b.grab()
        self.advance(10)
        self.assertEqual((scroll.offset, b.row), (scroll.limit, 39))
        with patch.object(b, 'add') as add:
            QTest.keyClick(b, K.Key_Enter)
            add.assert_called_once_with([(0, 39)])
        b.grab()
        self.advance(9)
        self.assertLess(scroll.offset, scroll.limit)
        self.assertEqual((b.row, b.digits), (39, '1'))
        QTest.keyClick(b, K.Key_C)
        self.assertEqual(b.mode, 'grid')
