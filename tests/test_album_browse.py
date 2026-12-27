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
        return [c.args[1] for c in text.call_args_list] + [c.args[2] for c in label.call_args_list]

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
                    # Exclude the navigation bar above the book and the deck below.
                    cells = [rect for rect, _ in box.regions[:box._body_hits] if rect.y() >= 80
                             or theme != 'flipbook']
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

    def test_keypad_opens_album_and_singles_still_shows_tracks(self):
        box = self.box
        for theme in THEMES:
            with self.subTest(theme=theme):
                box.config['theme'] = theme
                box.grid()
                QTest.keyClick(box, Qt.Key.Key_3, Qt.KeyboardModifier.KeypadModifier)
                self.assertEqual((box.mode, box.focus), ('full', 2))
                self.assertIn('Hidden song', self.paint())
                QTest.keyClick(box, Qt.Key.Key_C)
                self.assertNotIn('Hidden song', self.paint())
                QTest.keyClick(box, Qt.Key.Key_Slash)
                self.assertEqual(box.mode, 'singles')
                self.assertTrue(any('Hidden song' in str(value) for value in self.paint()))
