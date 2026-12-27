"""Original Pub's four paper title strips and cabinet controls."""

from pathlib import Path
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from sk_config import THEMES, defaults, load, save
from sk_flipbook import slot_height
from sk_jukebox import Jukebox
from sk_library import Track
import sk_pub

K = Qt.Key


class OriginalPubTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(['pub', '-platform', 'offscreen'])

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        for i in range(1, 6):
            folder = root / f'Artist {i}' / f'Album {i}'
            folder.mkdir(parents=True)
            for track in (1, 2):
                (folder / f'{track:02} - Item {i}.{track}.wav').touch()
            image = QImage(64, 64, QImage.Format.Format_RGB32)
            image.fill(0x305070 + 0x100800 * i)
            self.assertTrue(image.save(str(folder / 'folder.png')))
        config, _ = defaults()
        config.update(roots=[str(root)], theme='pub', page_size=2, tags=False, demo=False,
                      fullscreen=False, usb=False, auto=False)
        state = root / 'settings.json'
        save(state, config)
        self.box = box = Jukebox(state, silent=True)
        self.addCleanup(box.deleteLater)
        self.addCleanup(box.close)
        box.resize(1280, 1024)
        box.show()
        end = time.monotonic() + 5
        while box.worker and time.monotonic() < end:
            QTest.qWait(10)
        self.assertEqual(len(box.albums), 5)

    def labels(self):
        with patch.object(sk_pub, 'label', wraps=sk_pub.label) as draw:
            self.box.grab()
        return [(str(c.args[2]), c.args[1]) for c in draw.call_args_list]

    def test_four_numbered_columns_and_matching_sleeves(self):
        b = self.box
        for height in (720, 1024):
            with self.subTest(height=height):
                b.resize(1280, height)
                with patch.object(b, 'cover', wraps=b.cover) as cover:
                    labels = self.labels()
                paths = {call.args[0] for call in cover.call_args_list}
                self.assertTrue({album.cover for album in b.albums[:4]} <= paths)
                self.assertNotIn(b.albums[4].cover, paths)
                text = [value for value, _ in labels]
                self.assertEqual(text.count('01'), 4)
                self.assertEqual(text.count('02'), 4)
                self.assertNotIn('005', text)
                rects = dict(labels)
                last = 0
                for i in range(1, 5):
                    self.assertIn(f'{i:03}', text)
                    first, second = rects[f'Item {i}.1'], rects[f'Item {i}.2']
                    self.assertGreaterEqual(first.left(), last)
                    self.assertLess(first.center().y(), second.center().y())
                    last = first.right()

    def test_both_leaves_angle_inwards_to_a_fixed_pivot(self):
        for height in (496, 800):
            left, right = (sk_pub.plane(height, side) for side in (0, 1))
            for y in (0., float(height)):
                a, b = left.map(sk_pub.SPINE, y), right.map(sk_pub.SPINE, y)
                self.assertAlmostEqual(a[0], b[0])
                self.assertAlmostEqual(a[1], b[1])
                for side, matrix in enumerate((left, right)):
                    outer = matrix.map(2*side*sk_pub.SPINE, y)
                    self.assertGreater(abs(outer[1]-a[1]), 20)
                    moving = sk_pub.plane(height, side, 1.3)
                    self.assertAlmostEqual(moving.map(sk_pub.SPINE, y)[1], a[1])

    def test_long_card_reveals_remaining_tracks_inside_the_rack(self):
        b = self.box
        b.albums[0].tracks = [Track(Path('sample'), f'Title {n}') for n in range(1, 33)]
        labels = dict(self.labels())
        self.assertIn('Title 19', labels)
        self.assertIn('+ 13 more tracks', labels)
        self.assertNotIn('Title 20', labels)
        QTest.keyClicks(b, '001')
        labels = dict(self.labels())
        self.assertIn('Title 20', labels)
        self.assertNotIn('+ 13 more tracks', labels)
        self.assertGreater(b.track_scroll.limit, 0)
        QTest.keyClicks(b, '32')
        self.assertEqual((b.mode, b.focus, b.row), ('full', 0, 31))
        labels = dict(self.labels())
        self.assertIn('Title 32', labels)
        self.assertIn('Item 4.2', labels)
        self.assertNotIn('Title 1', labels)

    def test_play_and_queue_clear_the_highlight_for_another_album(self):
        b = self.box
        with patch('sk_flipbook.spread', side_effect=AssertionError('Separate track page')), \
                patch.object(b.audio, 'play') as play:
            initial = dict(self.labels())
            slots = {s: initial[s] for s in ('001', '002', '003', '004', 'Item 2.2')}
            QTest.keyClicks(b, '002')
            for entry in ('', '0', '1'):
                QTest.keyClicks(b, entry)
                labels = dict(self.labels())
                self.assertEqual({s: labels[s] for s in slots}, slots)
            play.assert_not_called()
            QTest.keyClick(b, K.Key_Return)
            self.assertEqual(b.current, (1, 0))
            self.assertEqual(b.motion.playing.source, sk_pub.cover_position(slot_height(b.logical_height), 1))
            self.assertEqual((b.mode, b.digits, b.row), ('grid', '', 0))
            self.assertIsNone(b.entered_track())
            QTest.keyClicks(b, '00301c2')
            self.assertEqual(b.entered_track(), 1)
            QTest.keyClick(b, K.Key_Return)
            self.assertEqual(b.queue, [(2, 1)])
            self.assertEqual((b.mode, b.digits, b.row), ('grid', '', 0))
            self.assertIn('Item 4.2', dict(self.labels()))
            self.assertEqual(b.visible, [0, 1, 2, 3])
            play.assert_called_once()

    def test_auto_confirm_also_resets_but_rejections_allow_a_retry(self):
        b = self.box
        b.config.update(auto=True, duplicates=False, queue_limit=1)
        with patch.object(b.audio, 'play'):
            QTest.keyClicks(b, '00201')
            self.assertEqual((b.current, b.mode, b.digits), ((1, 0), 'grid', ''))
            QTest.keyClicks(b, '00201')
            self.assertEqual((b.mode, b.digits), ('full', '002'))
            self.assertIn('Already playing', b.message)
            QTest.keyClicks(b, '02')
            self.assertEqual((b.queue, b.mode, b.digits), ([(1, 1)], 'grid', ''))
            QTest.keyClicks(b, '00501')
            self.assertEqual((b.mode, b.digits), ('full', '005'))
            self.assertIn('Queue full', b.message)

    def test_direct_entry_finds_the_right_spread_and_arrows_still_flip(self):
        b = self.box
        QTest.keyClicks(b, '0050')
        self.assertEqual(b.visible, [4])
        labels = dict(self.labels())
        self.assertIn('Item 5.1', labels)
        self.assertNotIn('Item 1.1', labels)
        QTest.keyClick(b, K.Key_Left)
        self.assertIsNotNone(b.motion.old)
        self.assertEqual((b.visible, b.digits), ([0, 1, 2, 3], ''))
        QTest.keyClicks(b, '00402')
        self.assertIn('Item 4.2', dict(self.labels()))
        self.assertEqual(b.entered_track(), 1)
        self.assertIsNone(b.current)

    def test_turn_both_ways_and_leave_unused_slots_blank(self):
        b = self.box
        for key, direction, visible in [(K.Key_Right, 1, [4]), (K.Key_Left, -1, [0, 1, 2, 3])]:
            with self.subTest(direction=direction):
                before = b.grab().toImage()
                QTest.keyClick(b, key)
                self.assertEqual(b.visible, visible)
                self.assertEqual(b.motion.direction, direction)
                self.assertIsNotNone(b.motion.old)
                self.assertIsNotNone(b.motion.new)
                mid = b.motion.start + .4 * b.motion.duration
                with patch('sk_display.time', SimpleNamespace(monotonic=lambda: mid)):
                    moving = b.grab().toImage()
                b.motion.frame(b, b.motion.start + b.motion.duration + 1)
                self.assertIsNone(b.motion.old)
                self.assertNotEqual(moving, before)
                self.assertNotEqual(moving, b.grab().toImage())
                labels = dict(self.labels())
                for i in range(5):
                    self.assertEqual(f'{i+1:03}' in labels, i in visible)
                    self.assertEqual(f'Item {i+1}.1' in labels, i in visible)

    def test_keypad_during_turn_and_return_to_same_page(self):
        b = self.box
        with patch.object(b.audio, 'play') as play:
            QTest.keyClick(b, K.Key_Right)
            QTest.keyClicks(b, '00502')
            self.assertEqual((b.mode, b.focus, b.row), ('full', 4, 1))
            play.assert_not_called()
            QTest.keyClick(b, K.Key_Return)
            self.assertEqual(b.current, (4, 1))
            self.assertEqual((b.mode, b.digits, b.visible), ('grid', '', [4]))
            QTest.keyClicks(b, '00101')
            QTest.keyClick(b, K.Key_Return)
            self.assertEqual(b.queue, [(0, 0)])
            play.assert_called_once()

    def test_four_slots_do_not_overwrite_other_themes_page_size(self):
        b = self.box
        self.assertEqual(THEMES['pub'], 'Original Pub')
        self.assertEqual(b.visible, [0, 1, 2, 3])
        b.configure(dict(b.config, theme='flipbook'))
        self.assertEqual(b.visible, [0, 1])
        QTest.keyClick(b, K.Key_Right)
        self.assertEqual(b.visible, [2, 3])
        b.preview_theme('pub')
        self.assertEqual(b.visible, [0, 1, 2, 3])
        b.preview_theme(None)
        self.assertEqual(b.visible, [2, 3])
        self.assertEqual(load(b.state)[0]['page_size'], 2)
