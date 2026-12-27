"""The album grid is a catalogue. Songs are selectable only after opening an album."""

from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from sk_config import THEMES, defaults, save
import sk_flipbook
from sk_jukebox import Jukebox


class AlbumBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(['browse', '-platform', 'offscreen'])

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        for i in range(4):
            folder = root / f'Artist {i}' / f'Album {i}'
            folder.mkdir(parents=True)
            (folder / '01 - Hidden song.wav').touch()
        state = root / 'settings.json'
        config, _ = defaults()
        config.update(roots=[str(root)], tags=False, demo=False, fullscreen=False, usb=False)
        save(state, config, [])
        self.box = box = Jukebox(state=state, silent=True)
        self.addCleanup(box.deleteLater)
        self.addCleanup(box.close)
        box.resize(1280, 1024)
        box.show()
        end = time.monotonic() + 4
        while box.worker and time.monotonic() < end:
            QTest.qWait(10)
        self.assertEqual(len(box.albums), 4)
        self.albums = box.albums

    def paint(self):
        box = self.box
        with patch.object(box, 'text', wraps=box.text) as text, \
                patch.object(sk_flipbook, 'label', wraps=sk_flipbook.label) as label:
            box.grab()
        # The grid caption takes precedence over a title printed on a blank sleeve.
        return ({c.args[2]: c.args[1] for c in label.call_args_list}
                | {c.args[1]: c.args[0] for c in text.call_args_list})

    def test_grid_and_open_album_show_artist_or_series_above_detail(self):
        box = self.box
        self.albums[1].artist = 'Various Artists'
        self.albums[1].title = 'Sampler 23 CD 2'
        for theme in THEMES:
            box.config['theme'] = theme
            for i, (heading, detail) in enumerate([('Artist 0', 'Album 0'), ('Sampler', '23 CD 2')]):
                with self.subTest(theme=theme, heading=heading):
                    box.grid()
                    grid = self.paint()
                    box.full(i)
                    for labels in (grid, self.paint()):
                        self.assertLessEqual(labels[heading].bottom(), labels[detail].top())
                        self.assertNotIn('Various Artists', labels)

    def test_only_album_targets_for_one_to_four_albums(self):
        box = self.box
        for theme in THEMES:
            box.config['theme'] = theme
            for count in range(1, 5):
                with self.subTest(theme=theme, count=count):
                    box.albums = self.albums[:count]
                    box.focus = 0
                    box.grid()
                    labels = self.paint()
                    self.assertNotIn('Hidden song', labels)
                    cells = [rect for rect, _ in box.regions[:box._body_hits]]
                    if theme == 'flipbook':
                        self.assertLess(min(r.top() for r in cells), 30)
                    self.assertEqual(len(cells), count)
                    for i, rect in enumerate(cells):
                        self.assertIn(box.number(i), labels)
                        for dx in (.15, .85):
                            pos = rect.center().toPoint()
                            pos.setX(round(rect.left() + dx * rect.width()))
                            QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=pos)
                            self.assertEqual((box.mode, box.focus), ('full', i))
                            self.assertIsNone(box.current)
                            self.assertFalse(box.queue)
                            self.assertIn('Hidden song', self.paint())
                            QTest.keyClick(box, Qt.Key.Key_C)
                            self.assertEqual(box.mode, 'grid')
                            box.grab()

    def test_flat_album_folder_does_not_display_placeholder_artist(self):
        self.albums[0].artist = 'Various'
        self.albums[1].artist = 'Various Artists'
        for theme in THEMES:
            self.box.config['theme'] = theme
            self.box.grid()
            labels = self.paint()
            self.assertNotIn('Various', labels)
            self.assertNotIn('Various Artists', labels)
            self.assertIn('Artist 2', labels)

    def test_keypad_opens_album_and_slash_leaves_grid_unchanged(self):
        box = self.box
        self.assertNotIn('Singles', box.keys)
        self.assertNotIn('Help', box.keys)
        for theme in THEMES:
            with self.subTest(theme=theme):
                box.config['theme'] = theme
                box.grid()
                QTest.keyClick(box, Qt.Key.Key_3, Qt.KeyboardModifier.KeypadModifier)
                self.assertEqual((box.mode, box.focus), ('full', 2))
                self.assertIn('Hidden song', self.paint())
                QTest.keyClick(box, Qt.Key.Key_C)
                QTest.keyClick(box, Qt.Key.Key_Slash)
                QTest.keyClick(box, Qt.Key.Key_H)
                self.assertEqual((box.mode, box.focus), ('grid', 2))
                labels = self.paint()
                self.assertNotIn('Hidden song', labels)
                self.assertNotIn('Singles', ' '.join(map(str, labels)))
                self.assertNotIn('Queue', labels)
                self.assertNotIn('Find', labels)
                QTest.keyClick(box, Qt.Key.Key_Asterisk)
                self.assertEqual(box.mode, 'queue')
                self.assertIn('Queue empty' if theme == 'flipbook' else 'No songs waiting', self.paint())
                QTest.keyClick(box, Qt.Key.Key_C)
                self.assertEqual((box.mode, box.focus), ('grid', 2))

    def test_cabinet_footer_tick_opens_album_and_cannot_remove_a_request(self):
        box = self.box
        for theme in THEMES:
            with self.subTest(theme=theme):
                box.config['theme'] = theme
                box.focus = 1
                box.grid()
                with patch.object(box, 'keycap', wraps=box.keycap) as caps:
                    labels = self.paint()
                self.assertEqual([c.args[1] for c in caps.call_args_list], ['✓', 'C', 'C'])
                self.assertIn('C', labels)
                tick, cancel, skip = [c.args[0] for c in caps.call_args_list]
                for key in (tick, cancel, skip):
                    self.assertEqual(key.width(), key.height())
                row = [labels['Albums'], tick, labels['Select'], cancel, labels['Cancel'],
                       labels['Hold'], skip, labels['to skip'], labels['O  Options']]
                for left, right in zip(row, row[1:]):
                    self.assertLessEqual(left.right(), right.left())
                self.assertLessEqual(row[-1].right(), 1280)
                pos = tick.center().toPoint()
                QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=pos)
                self.assertEqual((box.mode, box.focus, box.current), ('full', 1, None))
                box.queue = [(2, 0)]
                QTest.keyClick(box, Qt.Key.Key_L)
                box.grab()
                QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=pos)
                self.assertEqual((box.mode, box.queue), ('queue', [(2, 0)]))
                box.queue.clear()

    def test_footer_uses_remapped_cancel_key_for_both_hints(self):
        box = self.box
        box.configure(dict(box.config, bindings={'Clear': int(Qt.Key.Key_X)}))
        with patch.object(box, 'keycap', wraps=box.keycap) as caps:
            self.paint()
        self.assertEqual([c.args[1] for c in caps.call_args_list], ['✓', 'X', 'X'])

    def test_same_footer_in_albums_track_entry_and_queue_even_with_a_notice(self):
        b = self.box
        for theme in THEMES:
            with self.subTest(theme=theme):
                b.configure(dict(b.config, theme=theme))
                b.message = ''
                names = ('Albums', 'Select', 'Cancel', 'Hold', 'to skip', 'O  Options')
                initial = self.paint()
                for code in (Qt.Key.Key_1, Qt.Key.Key_0, Qt.Key.Key_L):
                    QTest.keyClick(b, code)
                    for warning in ('', 'Queue full · 10 waiting.'):
                        b.message = warning
                        labels = self.paint()
                        for name in names:
                            self.assertEqual(labels[name], initial[name])
                        for hint in ('Press Enter to select', 'Back to albums', 'Return to albums'):
                            self.assertFalse(any(hint in str(v) for v in labels))
                        if b.mode == 'full' and not b.track_entry():
                            self.assertIn('Choose track', labels)
