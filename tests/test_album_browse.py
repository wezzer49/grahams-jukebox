"""The album grid is a catalogue. Songs are selectable only after opening an album."""

from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontMetricsF
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from sk_config import THEMES, defaults, save
from sk_display import font
import sk_flipbook
from sk_jukebox import Jukebox
import sk_pub
import sk_orbit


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
        save(state, config)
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
                patch.object(sk_orbit, 'number', wraps=sk_orbit.number) as orbit, \
                patch.object(sk_pub, 'label', wraps=sk_pub.label) as card, \
                patch.object(sk_flipbook, 'label', wraps=sk_flipbook.label) as label:
            box.grab()
        # The grid caption takes precedence over a title printed on a blank sleeve.
        return ({c.args[2]: c.args[1] for c in label.call_args_list}
                | {c.args[2]: c.args[1] for c in orbit.call_args_list}
                | {c.args[2]: c.args[1] for c in card.call_args_list}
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
                    self.assertEqual('Hidden song' in labels, theme == 'pub')
                    cells = [rect for rect, _ in box.regions[:box._body_hits]]
                    if theme == 'flipbook':
                        self.assertLess(min(r.top() for r in cells), 30)
                    if theme != 'pub':
                        self.assertEqual(len(cells), count)
                    opened = set()
                    for i, rect in enumerate(cells):
                        # A pub sleeve and its paper track list may both lead to the same album.
                        index = None if theme == 'pub' else i
                        for dx in (.15, .85):
                            pos = rect.center().toPoint()
                            pos.setX(round(rect.left() + dx * rect.width()))
                            QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=pos)
                            if index is None:
                                index = box.focus
                            self.assertEqual((box.mode, box.focus), ('full', index))
                            self.assertIn(f'{index+1:03}', labels)
                            opened.add(index)
                            self.assertIsNone(box.current)
                            self.assertFalse(box.queue)
                            self.assertIn('Hidden song', self.paint())
                            QTest.keyClick(box, Qt.Key.Key_C)
                            self.assertEqual(box.mode, 'grid')
                            box.grab()
                    self.assertEqual(opened, set(range(count)))

    def test_album_numbers_and_sleeves_do_not_highlight_the_last_focus(self):
        box = self.box
        for theme in THEMES:
            with self.subTest(theme=theme):
                box.configure(dict(box.config, theme=theme))
                first = box.grab().toImage()
                box.focus = 2
                box.grid()
                self.assertEqual(first, box.grab().toImage())

    def test_album_800_track_800_and_larger_collections(self):
        from sk_library import Album, Track
        b = self.box
        album = self.albums[0]
        b.albums = [album] * 799 + [Album('Band', 'Last', [
            Track(Path(f'{i}.wav'), f'Song {i}') for i in range(1, 801)])]
        with patch.object(b.audio, 'play') as play:
            QTest.keyClicks(b, '800800')
            self.assertEqual((b.mode, b.focus, b.row), ('full', 799, 799))
            QTest.keyClick(b, Qt.Key.Key_Return)
            self.assertEqual(b.current, (799, 799))
            play.assert_called_once_with(Path('800.wav'))
            QTest.keyClick(b, Qt.Key.Key_C)
            self.assertEqual(b.visible, [796, 797, 798, 799])
            self.assertIn('800', self.paint())
            b.albums.extend([album] * 200)
            b.albums[-1] = Album('Band', 'Extra', album.tracks * 1000)
            self.assertEqual(b.code((999, 999)), '10001000')
            self.assertEqual(b.code((0, 0)), '000101')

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
                for _ in range(2):
                    QTest.keyClick(box, Qt.Key.Key_0, Qt.KeyboardModifier.KeypadModifier)
                self.assertEqual((box.mode, box.digits), ('grid', '00'))
                QTest.keyClick(box, Qt.Key.Key_3, Qt.KeyboardModifier.KeypadModifier)
                self.assertEqual((box.mode, box.focus, box.digits), ('full', 2, '003'))
                labels = self.paint()
                self.assertIn('Hidden song', labels)
                self.assertIn('01', labels)
                self.assertNotIn('00', labels)
                self.assertNotIn('Start album', labels)
                # Original Pub keeps only the other sleeves and cards clickable.
                # The separate album views have one target on the cover.
                self.assertEqual(box._body_hits, 2 * (len(box.visible) - 1) if theme == 'pub' else 1)
                QTest.keyClick(box, Qt.Key.Key_C)
                QTest.keyClick(box, Qt.Key.Key_Slash)
                QTest.keyClick(box, Qt.Key.Key_H)
                self.assertEqual((box.mode, box.focus), ('grid', 2))
                labels = self.paint()
                self.assertEqual('Hidden song' in labels, theme == 'pub')
                self.assertNotIn('Singles', ' '.join(map(str, labels)))
                self.assertNotIn('Queue', labels)
                self.assertNotIn('Find', labels)
                QTest.keyClick(box, Qt.Key.Key_Asterisk)
                self.assertEqual(box.mode, 'queue')
                self.assertIn('Queue empty' if theme in ('flipbook', 'pub') else 'No songs waiting', self.paint())
                QTest.keyClick(box, Qt.Key.Key_C)
                self.assertEqual((box.mode, box.focus), ('grid', 2))

    def test_track_highlight_requires_a_complete_number(self):
        b = self.box
        b.albums[0].tracks[0].title = 'First track'
        for theme in THEMES:
            with self.subTest(theme=theme):
                b.config['theme'] = theme
                b.full(0)
                b.motion.reset()
                if theme == 'pub':
                    height = sk_flipbook.slot_height(b.logical_height)
                    row = sk_pub.plane(height, 0).mapRect(self.paint()['First track']).toAlignedRect()

                def first_row():
                    # Stay inside the track row, clear of the entry and footer.
                    if theme == 'pub':
                        return b.grab().toImage().copy(row)
                    return b.grab().toImage().copy(720, 95, 460, 12)

                blank = first_row()
                QTest.keyClick(b, Qt.Key.Key_Down)
                self.assertEqual(first_row(), blank)
                QTest.keyClick(b, Qt.Key.Key_0)
                self.assertEqual(first_row(), blank)
                QTest.keyClick(b, Qt.Key.Key_1)
                self.assertNotEqual(first_row(), blank)
                QTest.keyClick(b, Qt.Key.Key_C)
                self.assertEqual(first_row(), blank)

    def test_footer_tick_shows_album_hint_and_cannot_remove_a_request(self):
        box = self.box
        for theme in THEMES:
            with self.subTest(theme=theme):
                box.config['theme'] = theme
                box.focus = 1
                box.grid()
                with patch.object(box, 'keycap', wraps=box.keycap) as caps, \
                        patch.object(box, 'hit', wraps=box.hit) as hits:
                    labels = self.paint()
                self.assertEqual([c.args[1] for c in caps.call_args_list], ['0', '9', '✓', 'C', 'C'])
                self.assertIn('C', labels)
                zero, nine, tick, cancel, skip = [c.args[0] for c in caps.call_args_list]
                for key in (zero, nine, tick, cancel, skip):
                    self.assertEqual(key.width(), key.height())
                row = [labels['Albums'], zero, labels['–'], nine, labels['Choose album'],
                       tick, labels['Select'], cancel, labels['Cancel / Return'],
                       labels['Hold'], skip, labels['to skip']]
                for left, right in zip(row, row[1:]):
                    self.assertLessEqual(left.right(), right.left())
                # Hit regions are in the actual, scaled footer coordinates.
                targets = {c.args[1]: c.args[0] for c in hits.call_args_list if isinstance(c.args[1], str)}
                self.assertLessEqual(targets['Clear'].right(), 1280)
                pos = targets['Select'].center().toPoint()
                QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=pos)
                self.assertEqual((box.mode, box.focus, box.current), ('grid', 1, None))
                hint = self.paint()['Enter an album number using the number keys']
                self.assertLess(hint.bottom(), labels['Albums'].top())
                QTest.keyClick(box, Qt.Key.Key_0)
                self.assertEqual((box.mode, box.digits, box.message), ('grid', '0', ''))
                QTest.keyClicks(box, '02')
                self.assertEqual((box.mode, box.focus, box.message), ('full', 1, ''))
                box.grab()
                QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=pos)
                self.assertIn('track number', box.message)
                self.assertEqual((box.mode, box.digits, box.current, box.queue), ('full', '002', None, []))
                box.queue = [(2, 0)]
                QTest.keyClick(box, Qt.Key.Key_L)
                box.grab()
                QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=pos)
                self.assertEqual((box.mode, box.queue), ('queue', [(2, 0)]))
                box.queue.clear()

    def test_track_popup_ends_with_the_tick_only_when_confirmation_is_needed(self):
        box = self.box
        for theme in THEMES:
            for auto in (False, True):
                with self.subTest(theme=theme, auto=auto):
                    box.config.update(theme=theme, auto=auto)
                    box.full(0)
                    QTest.keyClick(box, Qt.Key.Key_Return)
                    with patch.object(box, 'keycap', wraps=box.keycap) as caps:
                        labels = self.paint()
                    text = 'Enter a track number using 0–9' + ('' if auto else ', then press')
                    line = labels[text]
                    self.assertGreaterEqual(line.width(), QFontMetricsF(font(26, True, False)).horizontalAdvance(text))
                    ticks = [c.args[0] for c in caps.call_args_list if c.args[1] == '✓'
                             and c.args[0].center().y() == line.center().y()]
                    if auto:
                        self.assertFalse(ticks)
                    else:
                        tick, = ticks
                        self.assertGreater(tick.left(), line.right())
                        self.assertLess(tick.right(), 1000)  # Right edge of the hint card.
                    self.assertIsNone(box.current)
                    self.assertFalse(box.queue)

    def test_tick_hint_times_out_and_does_not_change_playback_or_focus(self):
        from sk_cabinet import DEFAULTS
        box = self.box
        panel = dict(DEFAULTS, Select=int(Qt.Key.Key_X))
        box.configure(dict(box.config, cabinet=panel))
        box.current, box.queue = (0, 0), [(1, 0)]
        for key in (Qt.Key.Key_X, Qt.Key.Key_Enter, Qt.Key.Key_Return):
            with self.subTest(key=key):
                before = time.monotonic()
                QTest.keyClick(box, key)
                self.assertIn(box.ALBUM_HINT, self.paint())
                self.assertGreaterEqual(box.deadline, before + 3)
                self.assertLessEqual(box.deadline, time.monotonic() + 3)
                self.assertEqual((box.mode, box.digits, box.current, box.queue),
                                 ('grid', '', (0, 0), [(1, 0)]))
                box.deadline = time.monotonic() - 1
                box.tick()
                self.assertNotIn(box.ALBUM_HINT, self.paint())
                self.assertFalse(box.message)

    def test_options_key_still_opens_settings_without_a_footer_label(self):
        box = self.box
        for theme in THEMES:
            with self.subTest(theme=theme):
                box.configure(dict(box.config, theme=theme))
                for screen in (box.grid, lambda: box.full(0)):
                    screen()
                    self.assertFalse(any(str(t).startswith('O  ') for t in self.paint()))
                    with patch.object(box, 'options') as options:
                        QTest.keyClick(box, Qt.Key.Key_O)
                        options.assert_called_once_with()

    def test_footer_uses_remapped_cancel_key_for_both_hints(self):
        box = self.box
        box.configure(dict(box.config, bindings={'Clear': int(Qt.Key.Key_X)}))
        with patch.object(box, 'keycap', wraps=box.keycap) as caps:
            self.paint()
        self.assertEqual([c.args[1] for c in caps.call_args_list], ['0', '9', '✓', 'X', 'X'])

    def test_same_footer_in_albums_track_entry_and_queue_even_with_a_notice(self):
        b = self.box
        for theme in THEMES:
            with self.subTest(theme=theme):
                b.configure(dict(b.config, theme=theme))
                b.message = ''
                names = ('Albums', 'Select', 'Cancel / Return', 'Hold', 'to skip')
                initial = self.paint()
                self.assertIn('Select album and track', initial)
                QTest.keyClicks(b, '00')
                for code in (Qt.Key.Key_1, Qt.Key.Key_0, Qt.Key.Key_1, Qt.Key.Key_L):
                    QTest.keyClick(b, code)
                    for warning in ('', 'Queue full · 10 waiting.'):
                        b.message = warning
                        with patch.object(b, 'selection_display', wraps=b.selection_display) as entry:
                            labels = self.paint()
                        for name in names:
                            self.assertEqual(labels[name], initial[name])
                        for hint in ('Press Enter to select', 'Back to albums', 'Return to albums'):
                            self.assertFalse(any(hint in str(v) for v in labels))
                        prompt = 'Choose track' if b.mode == 'full' else 'Choose album'
                        self.assertEqual(labels[prompt], initial['Choose album'])
                        if b.mode == 'full':
                            ready = 'Hidden song' if b.track_entry() == '01' else 'Select album and track'
                            self.assertIn(ready, labels)
                            if theme == 'pub':
                                self.assertNotIn('Track listing', labels)
                                self.assertTrue({'001', '002', '003', '004'} <= labels.keys())
                            else:
                                self.assertIn('Track listing', labels)
                                self.assertGreaterEqual(entry.call_args.args[0].left(), labels['Track listing'].right())
