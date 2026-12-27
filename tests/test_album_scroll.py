"""Exercise moving track rows with an offscreen player and a simulated clock."""
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PySide6.QtCore import QEventLoop, QPoint, QPointF, Qt, QTimer
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from sk_config import THEMES, defaults, save
from sk_flipbook import TOP, label, slot_height, title_offset
from sk_jukebox import Jukebox
import sk_pub
from sk_scroll import TrackScroll

K = Qt.Key


class TrackScrollTests(unittest.TestCase):
    def test_up_next_lingers_at_both_ends_and_returns(self):
        self.assertEqual([title_offset(t, 64) for t in range(10)],
                         [0, 0, 0, 32, 64, 64, 64, 32, 0, 0])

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
        config.update(roots=[str(root)], demo=False, usb=False, auto=False, fullscreen=False)
        state = root / 'settings.json'
        save(state, config)
        self.box = b = Jukebox(state, silent=True)
        self.addCleanup(b.deleteLater)
        self.addCleanup(b.close)
        b.resize(1280, 720)
        b.show()
        # Let the background indexer import the optional tag reader on slower boards.
        deadline = time.monotonic() + 5
        while b.worker and time.monotonic() < deadline:
            loop = QEventLoop()
            QTimer.singleShot(10, loop.quit)
            loop.exec()
        self.assertIsNone(b.worker)
        self.assertEqual([len(a.tracks) for a in b.albums], [40, 4])
        b.clock.stop()
        self.now = 100.
        self.enterContext(patch('sk_scroll.monotonic', lambda: self.now))
        self.enterContext(patch('sk_jukebox.time', SimpleNamespace(monotonic=lambda: self.now)))
        self.enterContext(patch('sk_flipbook.time', SimpleNamespace(monotonic=lambda: self.now)))
        self.enterContext(patch('sk_display.time', SimpleNamespace(monotonic=lambda: self.now)))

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

    def test_tick_sends_the_disc_to_the_motor_or_receiving_queue_row(self):
        from sk_flipbook import draw_disc
        b = self.box
        self.open_album('flipbook')
        b.config['queue_limit'] = 10
        self.enterContext(patch.object(b.audio, 'play'))

        def location(at):
            self.now = at
            centres = []

            def record(painter, rect, *args):
                centres.append(painter.worldTransform().map(rect.center()))
                draw_disc(painter, rect, *args)

            with patch('sk_flipbook.draw_disc', side_effect=record):
                b.grab()
            return centres[-1]

        def pick(digits):
            QTest.keyClicks(b, digits)
            QTest.keyClick(b, K.Key_Return)

        pick('01')
        start = location(100.24)
        halfway = location(100.54)
        end = location(100.839)
        self.assertLess(end.x(), halfway.x())
        self.assertLess(halfway.x(), start.x())
        self.assertLess(start.y(), halfway.y())
        self.assertAlmostEqual(end.x(), 90, delta=1)
        self.assertAlmostEqual(end.y(), 611, delta=1)
        self.now = 102.
        b.grab()
        for index in range(10):
            at = self.now
            pick(f'{index+2:02}')
            halfway = location(at+.54)
            end = location(at+.839)
            self.assertEqual(b.motion.queue_first, index//3*3)
            self.assertGreater(end.x(), halfway.x())
            self.assertAlmostEqual(end.x(), 996, delta=1)
            self.assertAlmostEqual(end.y(), 596 + 27*(index%3), delta=1)
            self.assertEqual(b.current, (0, 0))
            self.assertEqual(b.queue[-1], (0, index+1))
            self.now = at + 1.2
            b.grab()
            self.assertFalse(b.motion.drops)
        self.now += 5
        b.grab()
        self.assertEqual(b.motion.queue_first, 0)

    def test_up_next_rotates_three_positions_every_five_seconds_and_resets_on_edit(self):
        b = self.box
        b.config.update(theme='flipbook', queue_limit=10)
        b.queue = b.songs[:10]

        def rows(*positions):
            with patch('sk_flipbook.label', wraps=label) as draw:
                b.grab()
            visible = [c.args[2] for c in draw.call_args_list
                       if c.args[1].x() >= 986 and 583 <= c.args[1].y() <= 637]
            expected = []
            for position in positions:
                i, j = b.queue[position-1]
                expected.extend([f'{position}.', b.albums[i].tracks[j].title])
            self.assertEqual(visible, expected)

        rows(1, 2, 3)
        for group in [(4, 5, 6), (7, 8, 9), (10,), (1, 2, 3), (4, 5, 6)]:
            self.now += 4.95
            self.assertFalse(b.motion.queue_due())
            self.now += .05
            self.assertTrue(b.motion.queue_due())
            with patch.object(b, 'update') as update:
                b.tick()  # No active decoder or long titles to trigger a repaint.
                update.assert_called_once()
            rows(*group)
            self.assertEqual(b.queue, b.songs[:10])
        b.queue.pop(0)
        rows(1, 2, 3)
        b.queue = b.queue[:3]
        rows(1, 2, 3)
        self.now += 10
        self.assertFalse(b.motion.queue_due())
        rows(1, 2, 3)

    def test_rotating_titles_pause_at_the_start_and_reach_the_end_on_each_page(self):
        b = self.box
        b.config.update(theme='flipbook', queue_limit=6)
        b.queue = b.songs[:6]
        for n in range(6):
            b.albums[0].tracks[n].title = f'Start {n} ' + 'Long title ' * (6 + n) + f'End {n}'

        def rows(at):
            self.now = at
            image = b.grab().toImage()
            return [image.copy(1024, 583 + n*27, 231, 26) for n in range(3)]

        for page in (100., 105.):
            start = rows(page)
            self.assertEqual(b.motion.title_start, page)
            self.assertEqual(start, rows(page + 1.95))
            moving = rows(page + 3.)
            end = rows(page + 4.5)
            self.assertEqual(end, rows(page + 4.95))
            for a, b_mid, c in zip(start, moving, end):
                self.assertNotEqual(a, b_mid)
                self.assertNotEqual(b_mid, c)

    def test_up_next_scrolls_only_overflowing_titles_and_keeps_positions_still(self):
        b = self.box
        b.config['theme'] = 'flipbook'
        b.albums[0].tracks[0].title = 'Long title ' * 8
        b.albums[0].tracks[2].title = 'Another long title ' * 6
        b.queue = [(0, 0), (0, 1), (0, 2)]
        start = b.grab().toImage()
        self.assertEqual(len(b.motion.title_group), 2)
        self.now += 1.9
        self.assertEqual(start.copy(986, 582, 269, 82), b.grab().toImage().copy(986, 582, 269, 82))
        self.now += 2
        with patch.object(b, 'update') as update:
            b.tick()  # A paused queue also scrolls.
            update.assert_called_once()
        later = b.grab().toImage()
        for x, y, w, h, same in [(986, 582, 38, 82, True), (1024, 583, 231, 26, False),
                                (1024, 610, 231, 26, True), (1024, 637, 231, 26, False)]:
            self.assertEqual(start.copy(x, y, w, h) == later.copy(x, y, w, h), same)
        b.queue.pop(0)
        b.grab()
        self.assertEqual(b.motion.title_start, self.now)
        b.queue.clear()
        b.grab()
        self.assertFalse(b.motion.title_group)

    def test_three_different_lengths_share_one_turnaround(self):
        b = self.box
        b.config['theme'] = 'flipbook'
        for n in range(3):
            b.albums[0].tracks[n].title = 'A long title ' * (4 + n * 2)
            b.queue.append((0, n))
            b.grab()
            self.assertEqual(b.motion.title_start, self.now)
            self.now += 3
        with patch('sk_flipbook.title_offset', wraps=title_offset) as offset:
            b.grab()
            offset.assert_called_once()
            elapsed, longest = offset.call_args.args
            self.assertEqual(elapsed, 3)
        # Every row pauses at its own end at exactly the same instant.
        def rows(at):
            self.now = b.motion.title_start + at
            image = b.grab().toImage()
            return [image.copy(1024, 583 + n*27, 231, 26) for n in range(3)]
        end = 2 + longest / 32
        self.assertEqual(rows(end), rows(end + 1.9))
        self.assertEqual(rows(end - 1), rows(end + 3))
        for before, after in zip(rows(end), rows(end + 3)):
            self.assertNotEqual(before, after)

    def test_following_album_track_only_appears_if_queued(self):
        b = self.box
        b.config['theme'] = 'flipbook'
        b.current = (0, 0)
        b.albums[0].tracks[1].title = 'Long following track ' * 5
        b.grab()
        self.assertFalse(b.motion.title_group)
        b.queue = [(0, 1)]
        b.grab()
        self.assertEqual(len(b.motion.title_group), 1)
        b.queue = [(1, 0)]
        b.grab()
        self.assertFalse(b.motion.title_group)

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
                self.assertEqual((b.focus, b.row, b.digits, b.current, b.queue), (0, 0, '001', None, []))
                offset = scroll.offset
                with patch.object(b, 'add') as add:
                    QTest.keyClick(b, K.Key_Return)
                    add.assert_not_called()
                self.assertIn('track number', b.message)
                b.grab()
                self.assertEqual(scroll.offset, offset)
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

    def test_clicks_on_scrolling_tracks_cannot_pick_a_song(self):
        b = self.box
        for theme in THEMES:
            with self.subTest(theme=theme):
                scroll = self.open_album(theme)
                count, capacity, line = scroll.layout
                top = TOP + 72 if theme == 'flipbook' else 76

                def click_track(number, y):
                    if theme == 'pub':
                        # Click the printed title on the angled left-hand card.
                        with patch.object(sk_pub, 'label', wraps=sk_pub.label) as draw:
                            b.grab()
                        row, = [c.args[1] for c in draw.call_args_list if c.args[2] == f'Item {number}']
                        pos = sk_pub.plane(slot_height(b.logical_height), 0).map(row.center()).toPoint()
                    else:
                        b.grab()
                        pos = QPoint(820, y)
                    QTest.mouseClick(b, Qt.MouseButton.LeftButton, pos=pos)

                with patch.object(b, 'add', return_value=True) as add:
                    scroll.offset = 1.5 * line
                    click_track(5, top+2*line)
                    scroll.offset = scroll.limit
                    click_track(count, top+capacity*line-5)
                    add.assert_not_called()
                    self.assertEqual((b.mode, b.row, b.digits), ('full', 0, '001'))
                    QTest.keyClicks(b, str(count))
                    QTest.keyClick(b, K.Key_Return)
                    add.assert_called_once_with([(0, count-1)])
                b.grab()
                if theme == 'pub':
                    self.assertEqual((b.mode, b.row, b.digits), ('grid', 0, ''))
                    self.assertEqual(b._body_hits, 4)  # Both sleeves and both cards.
                elif theme in ('orbit', 'starlight'):
                    self.assertEqual((b.mode, b.row, b.digits), ('grid', 0, ''))
                    self.assertEqual(b._body_hits, 2)
                else:
                    self.assertEqual((b.mode, b.row, b.digits), ('full', count-1, '001'))
                    self.assertEqual(b._body_hits, 1)

    def test_arrows_and_wheel_cannot_select_or_change_a_typed_track(self):
        b = self.box
        self.open_album('flipbook')
        pos = QPointF(830, 180)
        for digit, digits in (('', '001'), ('1', '0011'), ('4', '00114')):
            QTest.keyClicks(b, digit)
            for key, delta in ((K.Key_Down, -120), (K.Key_Up, 120)):
                QTest.keyClick(b, key)
                self.assertEqual(b.digits, digits)
                event = QWheelEvent(pos, b.mapToGlobal(pos), QPoint(), QPoint(0, delta),
                                    Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                                    Qt.ScrollPhase.NoScrollPhase, False)
                self.app.sendEvent(b, event)
                self.assertEqual(b.digits, digits)
                self.assertEqual(b.track_entry(), digits[3:])
        with patch.object(b, 'add') as add:
            QTest.keyClick(b, K.Key_Return)
            add.assert_called_once_with([(0, 13)])
            QTest.keyClick(b, K.Key_Return)
            self.assertIn('track number', b.message)
            add.assert_called_once_with([(0, 13)])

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
        offset = scroll.offset
        QTest.keyClick(b, K.Key_Down)
        b.grab()
        self.advance(10)
        self.assertGreater(scroll.offset, offset)
        self.assertEqual((b.row, b.digits), (0, '001'))
        offset = scroll.offset
        QTest.keyClicks(b, '4')
        self.advance(10)
        self.assertEqual((scroll.offset, b.digits), (offset, '0014'))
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
        self.assertEqual((b.row, b.digits), (39, '001'))
        QTest.keyClick(b, K.Key_C)
        self.assertEqual(b.mode, 'grid')
