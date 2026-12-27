#!/usr/bin/env python3
"""A local Linux implementation of the SK 4.x jukebox player."""
import csv
from datetime import datetime
import fcntl
import math
import os
from pathlib import Path
import sys
import time

from PySide6.QtCore import Qt, QThread, QTimer, QSize
from PySide6.QtGui import QIcon, QKeySequence
from PySide6.QtWidgets import QApplication, QMenu, QWidget

from sk_audio import Audio
from sk_brand import APP_NAME
from sk_cabinet import normal
from sk_config import BASE, STATE, load, save
from sk_display import Display, SettingsButton
from sk_flipbook import Motion
from sk_greeting import StartupGreeting
from sk_library import fill_missing_artists, next_on_album, scan
from sk_options import Options
from sk_import_ui import mounted_media
from sk_routing import AudioRoute
from sk_scroll import TrackScroll

K = Qt.Key


class Indexer(QThread):
    def __init__(self, config, media, parent):
        super().__init__(parent)
        self.roots = [Path(p) for p in config['roots']] + media
        self.use_tags = config['tags']
        self.fallback = config['demo']
        self.albums = []
        self.demo = False
        self.error = ''

    def run(self):
        try:
            self.albums = scan(self.roots, use_tags=self.use_tags)
            if not self.use_tags:
                fill_missing_artists(self.albums)
            if not self.albums and self.fallback:
                self.albums = scan([BASE / 'Demo Music'])
                self.demo = bool(self.albums)
        except Exception as exc:
            self.error = str(exc)


class Jukebox(Display, QWidget):
    def __init__(self, state=STATE, *, silent=False):
        super().__init__()
        self.state = state
        self.silent = silent
        self.config, self.defaults = load(state)
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(str(BASE / 'sk-jukebox.svg')))
        self.setMinimumSize(640, 440)
        area = self.screen().availableGeometry().size() - QSize(48, 92)
        self.resize(QSize(1280, 920).boundedTo(area))
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setMouseTracking(True)
        self.audio = Audio(self, silent=silent)
        self.audio.set_volume(self.config['volume'])
        self.audio.finished.connect(self.advance)
        self.audio.failed.connect(self.failed)
        self.albums, self.songs, self.queue = [], [], []
        self.bad = set()
        self.current = None
        self.album_playback = False
        self.mode = 'grid'
        self.page = self.focus = self.row = 0
        self.browsing_track = False
        self.digits = self.message = ''
        self.deadline = 0
        self.demo = False
        self.worker = None
        self.again = False
        self.closing = False
        self.media = []
        self.regions = []
        self.invalid = ''
        self.route = AudioRoute(self.audio)
        self.greeting = StartupGreeting(self)
        self.route.warning.connect(self.notice)
        self.route.configure(self.config)
        self.motion = Motion(self)
        self.track_scroll = TrackScroll()
        self.theme_preview = None
        self.settings_button = SettingsButton(self)
        self.hold_clear = QTimer(self)
        self.hold_clear.setSingleShot(True)
        self.hold_clear.setTimerType(Qt.TimerType.PreciseTimer)
        self.hold_clear.setInterval(2000)
        self.hold_clear.timeout.connect(self.skip_current)
        self.clear_key = None
        self.skip_target = None
        self.keyboard()
        self.clock = QTimer(self)
        self.clock.timeout.connect(self.tick)
        self.clock.start(48)
        self.poll = QTimer(self)
        self.poll.timeout.connect(self.media_changed)
        self.poll.start(5000)
        self.refresh()

    def keyboard(self):
        self.keys = self.defaults | self.config['bindings']
        self.actions = {k: a for a, k in self.keys.items()}
        self.cabinet = {k: a for a, k in self.config.get('cabinet', {}).items()}

    def shortcut(self, action):
        key = self.keys[action]
        return 'Enter' if key in (K.Key_Return, K.Key_Enter) else QKeySequence(key).toString()

    def media_changed(self):
        if self.config['usb'] and mounted_media() != self.media:
            self.refresh()

    def refresh(self):
        if self.worker:
            self.again = True
            return
        self.media = mounted_media() if self.config['usb'] else []
        self.worker = Indexer(self.config, self.media, self)
        self.worker.finished.connect(self.indexed)
        self.worker.start()
        self.update()

    def indexed(self):
        job, self.worker = self.worker, None
        job.deleteLater()
        if self.closing:
            self.close()
            return
        if self.again:
            self.again = False
            self.refresh()
            return
        if job.error:
            self.notice('Could not read the music library. ' + job.error)
            return
        now = self.path(self.current) if self.current else None
        # Remap the live queue by file path when a rescan renumbers albums.
        waiting = [self.path(song) for song in self.queue]
        self.demo = job.demo
        self.motion.reset()
        self.albums = job.albums
        self.songs = [(i, j) for i, a in enumerate(self.albums) for j in range(len(a.tracks))]
        index = {self.path(song): song for song in self.songs}
        self.queue = [index[p] for p in waiting if p in index]
        self.current = index.get(now)
        if self.current is None:
            self.album_playback = False
        if now and self.current is None:
            self.audio.stop()
        self.bad.clear()
        self.page = self.focus = 0
        self.grid()
        self.cover.cache_clear()
        if now and self.current is None and self.queue:
            self.advance()
        print(f'Ready · {self.album_count} · {self.track_count}' + (' · demo' if self.demo else ''), flush=True)

    @property
    def album_count(self):
        return '1 album' if len(self.albums) == 1 else f'{len(self.albums)} albums'

    @property
    def track_count(self):
        return '1 track' if len(self.songs) == 1 else f'{len(self.songs)} tracks'

    def path(self, song):
        i, j = song
        return str(self.albums[i].tracks[j].path)

    def persist(self):
        try:
            save(self.state, self.config)
            return True
        except OSError as exc:
            self.notice('Unable to save settings. ' + str(exc))
            return False

    def closeEvent(self, event):
        self.greeting.cancel()
        self.motion.reset()
        self.hold_clear.stop()
        if self.worker:
            self.closing = True
            event.ignore()
            self.notice('Finishing the music scan…')
            return
        self.persist()
        self.route.close()
        self.audio.stop()
        event.accept()

    def hideEvent(self, event):
        self.hold_clear.stop()
        self.motion.reset()
        super().hideEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.settings_button.place()

    def tick(self):
        if self.message and time.monotonic() > self.deadline:
            self.message = ''
            self.update()
        if self.mode == 'full' and self.track_scroll.limit:
            if (self.browsing_track or len(self.digits) > self.width_album or
                    not self.isVisible() or self.isMinimized() or QApplication.mouseButtons() or
                    QApplication.activeModalWidget() or QApplication.activePopupWidget()):
                self.track_scroll.pause()
            # Let the opening animation use part of the initial two seconds.
            elif not self.motion.timer.isActive() and self.track_scroll.step(time.monotonic()):
                scale, left, top = self.transform_values()
                x = int(left + 630 * scale)
                self.update(x, 0, self.width() - x, int(top + (self.logical_height - 182) * scale))
        if self.mode == 'saver':
            self.update()
        elif self.current and not self.audio.paused and not self.motion.timer.isActive():
            scale, _, top = self.transform_values()
            y = int(top + (self.logical_height - 177) * scale)
            self.update(0, y, self.width(), self.height() - y)
        elif (self.motion.title_group or self.motion.queue_due()) and not self.motion.timer.isActive():
            # Paused queues still need title and page updates.
            scale, left, top = self.transform_values()
            x = int(left + 980 * scale)
            y = int(top + (self.logical_height - 140) * scale)
            self.update(x, y, self.width() - x, self.height() - y)

    def notice(self, text, duration=3):
        self.message = text
        self.deadline = time.monotonic() + duration
        self.update()

    @property
    def visible(self):
        end = min(self.page + self.config['page_size'], len(self.albums))
        return list(range(self.page, end))

    def grid(self):
        self.invalid = ''
        self.mode, self.digits, self.row = 'grid', '', 0
        size = self.config['page_size']
        self.page = self.focus // size * size
        self.update()

    def full(self, i):
        self.track_scroll = TrackScroll()
        self.invalid = ''
        self.browsing_track = False
        self.mode, self.focus, self.digits, self.row = 'full', i, self.number(i), 0
        self.message = ''
        self.motion.slide(self)
        self.update()

    def overlay(self, mode):
        self.invalid = ''
        if self.mode == mode:
            self.grid()
            return
        if self.message == self.ALBUM_HINT:
            self.message = ''
        self.mode, self.row, self.digits = mode, 0, ''
        self.update()

    def turn(self, direction):
        if not self.albums:
            return
        old = self.motion.before(self)
        busy = self.motion.old is not None
        self.message = ''
        if self.mode == 'full':
            self.full((self.focus + direction) % len(self.albums))
        elif self.mode == 'queue':
            self.move(direction * self.list_rows)
        else:
            size = self.config['page_size']
            pages = math.ceil(len(self.albums) / size)
            self.focus = ((self.page // size + direction) % pages) * size
            self.grid()
        self.motion.turn(self, old, direction, busy)

    def move(self, delta):
        if not self.albums:
            return
        if self.invalid:
            self.invalid = self.message = ''
        if self.mode == 'grid':
            self.digits = ''
            slots = self.visible
            self.focus = slots[(slots.index(self.focus) + delta) % len(slots)]
            self.motion.slide(self)
        else:
            if self.mode == 'full':
                self.digits = self.number(self.focus)
                self.browsing_track = True
                self.track_scroll.pause(anchor=True)
                size = len(self.albums[self.focus].tracks)
            elif self.mode == 'queue':
                size = len(self.queue)
            else:
                return
            self.row = max(0, min(self.row + delta, size - 1))
        self.update()

    def digit(self, value):
        if not self.albums:
            self.notice('No albums loaded')
            return
        if self.mode not in ('grid', 'full'):
            self.grid()
        self.message = self.invalid = ''
        w = self.width_album
        if len(self.digits) >= w + self.width_track(self.focus):
            return
        self.browsing_track = False
        self.digits += value
        if len(self.digits) == w:
            i = int(self.digits) - 1
            if not 0 <= i < len(self.albums):
                self.grid()
                self.invalid = 'Invalid Album'
                self.notice(self.invalid)
                return
            self.full(i)
        elif len(self.digits) > w:
            suffix = self.digits[w:]
            if len(suffix) == self.width_track(self.focus):
                track = int(suffix)
                if track > len(self.albums[self.focus].tracks) or (not track and not self.config['whole']):
                    self.digits = self.number(self.focus)
                    self.invalid = 'Invalid Song'
                    self.notice(self.invalid)
                    return
                self.row = track - 1
                self.track_scroll.pause(anchor=True)
                if self.config['auto']:
                    self.select()
        self.update()

    def backspace(self):
        self.invalid = self.message = ''
        if self.mode == 'queue':
            self.remove()
        elif self.digits:
            remain = self.digits[:-1]
            if len(remain) < self.width_album:
                self.grid()
            self.digits = remain
            self.row = 0
            self.track_scroll.pause(anchor=True)
        else:
            self.grid()
        self.update()

    def select(self):
        if self.mode == 'grid' and not self.digits and self.songs:
            self.invalid = ''
            self.notice(self.ALBUM_HINT)
        elif self.invalid:
            self.notice(self.invalid)
        elif self.mode == 'queue':
            self.remove()
        elif self.mode in ('about', 'saver'):
            self.grid()
        elif not self.songs and self.worker:
            self.notice('Reading music…', 1)
        elif not self.songs:
            self.options()
        elif self.mode == 'grid':
            self.notice('Enter the complete album number')
        elif self.mode == 'full':
            i = self.focus
            suffix = self.digits[self.width_album:]
            # Confirm the original 00 shortcut only with the tick. While
            # typing, both zeroes may still be the beginning of 001–009.
            shortcut = suffix == '00' and self.config['whole']
            if suffix and len(suffix) < self.width_track(i) and not shortcut:
                self.notice('Finish entering the track number')
                return
            if self.row == -1 or shortcut:
                self.grid()
                self.advance(start_album=i)
            else:
                self.choose((i, self.row))

    def choose(self, song):
        """Keep the album and highlight while accepting a fresh track number."""
        i, j = song
        if self.mode != 'full' or self.focus != i:
            return
        self.invalid = ''
        self.row = j
        self.track_scroll.pause(anchor=True)
        self.digits = self.number(i)
        self.browsing_track = False
        self.add([song])

    def add(self, songs):
        if not songs:
            return
        limit = self.config['queue_limit']
        if len(self.queue) >= limit:
            self.notice(f'Queue full · {len(self.queue)} waiting.')
            return
        # On an idle player the first selection starts immediately.
        space = limit - len(self.queue) + (1 if self.current is None else 0)
        occupied = set(self.queue) | {self.current}
        accepted = []
        for song in songs:
            if not self.config['duplicates'] and song in occupied:
                continue
            accepted.append(song)
            occupied.add(song)
            if len(accepted) > space:
                break
        if not accepted:
            self.notice('Already playing or queued')
            return
        added = accepted[:space]
        if len(accepted) > space:
            self.notice(f'Added {space} · Queue full ({limit} waiting)')
        elif len(added) > 1:
            self.notice(f'{len(added)} tracks selected')
        else:
            self.message = ''
        # Animate only accepted requests. A batch has one destination.
        # An idle player takes the first item out of the queue immediately.
        slot = len(self.queue) - int(self.current is None)
        self.queue.extend(added)
        if not self.current:
            self.advance()
        if slot >= 0:
            self.motion.enqueue(self, slot)
        self.update()

    def describe(self, song):
        i, j = song
        album = self.albums[i]
        return f'{self.code(song)}    {album.artist}  –  {album.tracks[j].title}'

    def remove(self):
        if self.queue:
            self.motion.dequeue(self.row)
            self.notice('Removed  ' + self.describe(self.queue.pop(self.row)))
            self.row = max(0, min(self.row, len(self.queue) - 1))

    def failed(self, reason):
        if self.current:
            self.bad.add(self.current)
            self.notice(f'Could not play {self.code(self.current)}. {reason}', 5)
            self.advance()

    @property
    def following_track(self):
        """Only an explicit Start album selection can continue without a request."""
        if self.album_playback and not self.queue:
            return next_on_album(self.albums, self.current, self.bad)
        return None

    def advance(self, *, start_album=None):
        self.skip_target = None  # A held button must never skip the new track as well.
        self.greeting.cancel()
        if start_album is not None:
            # Start album begins playback without consuming a request or reserving places.
            self.album_playback = True
            self.message = ''
            self.current = (start_album, 0)
        elif self.queue:
            # Once a request takes over, stop after the final requested song.
            self.album_playback = False
            self.motion.dequeue(0)
            self.current = self.queue.pop(0)
        else:
            self.current = self.following_track
            if self.current is None:
                self.album_playback = False
        if self.mode == 'queue':
            self.row = max(0, min(self.row, len(self.queue) - 1))
        self.motion.load(self)
        if self.current:
            self.audio.play(Path(self.path(self.current)))
        else:
            self.audio.stop()
        self.update()

    def preview_theme(self, theme):
        # Keep previews separate from saved preferences until accepted.
        self.theme_preview = theme
        self.settings_button.place()
        self.motion.reset()
        self._body_size = None
        self.update()

    def albums_added(self, path):
        if path not in self.config['roots']:
            self.config['roots'] = [*self.config['roots'], path]
            self.persist()
        self.refresh()

    def options(self):
        self.greeting.cancel()
        self.route.reconnect.stop()
        dialog = Options(self.config, self.defaults, self)
        dialog.albums_added.connect(self.albums_added)
        dialog.theme_previewed.connect(self.preview_theme)
        dialog.page_turned.connect(self.audio.page_turn)
        dialog.stop_page_sound.connect(self.audio.stop_page_turn)
        accepted = dialog.exec()
        if self.theme_preview is not None:
            self.preview_theme(None)
        if accepted:
            self.configure(dialog.config)
            if dialog.setup_requested:
                self.setup()
        dialog.deleteLater()

    def configure(self, new):
        self.motion.reset()
        refresh = any(new[k] != self.config[k] for k in ('roots', 'demo', 'tags', 'usb'))
        self.config = new
        self.settings_button.place()
        self.audio.set_volume(new['volume'])
        self.route.configure(new)
        self.keyboard()
        self.page = self.focus = 0
        self.grid()
        self.apply_screen()
        self.persist()
        if refresh:
            self.refresh()

    def setup(self, *, first=False, start=0, wifi_only=False):
        self.greeting.cancel()
        self.route.reconnect.stop()
        from sk_setup import Setup
        playing = self.current if self.current and not self.audio.paused else None
        if playing:
            self.audio.pause_toggle()
        dialog = Setup(self.config, self.defaults, self, first=first, silent=self.silent,
                       start=start, wifi_only=wifi_only)
        if dialog.exec():
            self.configure(dialog.config)
        dialog.deleteLater()
        if playing and playing == self.current and self.audio.paused:
            self.audio.pause_toggle()

    def startup(self, *, nuc=False, setup=False):
        first = nuc and not self.config['setup_done']
        if first:
            self.showFullScreen()
        else:
            self.apply_screen()
        if first or setup:
            QTimer.singleShot(0, self, lambda: self.setup(first=first))
        else:
            self.greeting.start_once()

    def apply_screen(self):
        if self.config['fullscreen']:
            self.showFullScreen()
        else:
            self.showNormal()

    def find(self, jump):
        from sk_find import Find
        if not self.albums:
            return
        original = self.albums
        dialog = Find(original, parent=self, jump=jump)
        if dialog.exec() and self.albums is original:
            i, j = dialog.selection
            if jump:
                self.focus = i
                self.grid()
            elif j is None:
                self.full(i)
            else:
                self.add([(i, j)])
        dialog.deleteLater()

    def export(self):
        folder = self.state.parent / 'Lists'
        try:
            folder.mkdir(parents=True, exist_ok=True)
            with (folder / 'AlbumList.txt').open('w', encoding='utf-8', newline='') as af, \
                 (folder / 'SongList.txt').open('w', encoding='utf-8', newline='') as sf:
                albums = csv.writer(af, delimiter='\t')
                songs = csv.writer(sf, delimiter='\t')
                for i, album in enumerate(self.albums):
                    albums.writerow((self.number(i), album.artist, album.title))
                    for j, track in enumerate(album.tracks):
                        songs.writerow((self.code((i, j)), album.artist, album.title, track.title))
            self.notice(f'Lists saved to {folder}', 7)
        except OSError as exc:
            self.notice('Export failed. ' + str(exc))

    def run_action(self, action):
        self.greeting.cancel()
        if action in ('Previous page', 'Next page'):
            self.turn(1 if action == 'Next page' else -1)
        elif action in ('Up', 'Down'):
            self.move(1 if action == 'Down' else -1)
        elif action == 'Select':
            self.select()
        elif action == 'Backspace':
            self.backspace()
        elif action == 'Back':
            if self.mode == 'grid' and not self.digits:
                self.showMinimized()
            else:
                if self.mode == 'queue':
                    self.message = ''
                self.grid()
        elif action == 'Pause':
            if self.message == self.ALBUM_HINT:
                self.message = ''
            if self.current:
                self.audio.pause_toggle()
        elif action == 'Next track':
            self.advance()
        elif action == 'Clear':
            # Only erase digits typed here. Never delete a queue row or the
            # album prefix when returning from an open track list.
            if ((self.mode == 'full' and len(self.digits) > self.width_album)
                    or (self.mode == 'grid' and self.digits)):
                self.backspace()
            else:
                self.message = ''
                self.grid()
        elif action in ('Find', 'Jump to artist'):
            self.find(action == 'Jump to artist')
        elif action in ('Track list', 'Queue shortcut'):
            self.overlay('queue')
        elif action in ('About', 'Screen saver'):
            self.overlay('saver' if action == 'Screen saver' else action.lower())
        elif action in ('Volume up', 'Volume down'):
            v = max(0, min(100, self.config['volume'] + (5 if action == 'Volume up' else -5)))
            self.audio.set_volume(v)
            self.config['volume'] = v
            self.notice(f'Volume  {v}%')
        elif action in ('Back 5 seconds', 'Forward 5 seconds'):
            self.audio.seek(self.audio.position + (5000 if action.startswith('Forward') else -5000))
        elif action == 'Quit':
            self.close()
        elif action == 'Refresh':
            self.refresh()
        elif action == 'Export lists':
            self.export()
        elif action == 'Clock':
            self.notice(datetime.now().strftime('%A, %d %B %Y    %H:%M'))
        elif action == 'Options':
            self.options()
        elif action == 'Copy playing song' and self.current:
            QApplication.clipboard().setText(self.describe(self.current))
            self.notice('Song copied')
        elif action == 'Full screen':
            self.config['fullscreen'] = not self.isFullScreen()
            self.apply_screen()
            self.persist()
        elif action and action.startswith('Album '):
            slot = int(action[-1]) - 1
            if slot < len(self.visible):
                self.full(self.visible[slot])
        self.update()

    def panel_action(self, key):
        target = self.cabinet.get(normal(key))
        if target:
            return target
        if K.Key_0 <= key <= K.Key_9:
            return chr(key)
        return None

    def skip_current(self):
        if self.current != self.skip_target or self.current is None:
            return
        self.advance()
        self.notice('Song skipped', 2)

    def keyPressEvent(self, event):
        self.track_scroll.pause()
        self.greeting.cancel()
        key = event.key()
        if self.mode == 'saver':
            self.grid()
            return
        if event.modifiers() & (Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.ControlModifier
                                | Qt.KeyboardModifier.MetaModifier):
            return super().keyPressEvent(event)
        target = self.panel_action(key)
        if self.hold_clear.isActive():
            if event.isAutoRepeat() or normal(key) == self.clear_key:
                return
            # Finish a quick correction before accepting the next digit.
            self.hold_clear.stop()
            self.run_action('Clear')
        if (target or self.actions.get(normal(key))) == 'Clear':
            if not event.isAutoRepeat():
                self.clear_key = normal(key)
                self.skip_target = self.current
                self.hold_clear.start()
            return
        if target:
            if event.isAutoRepeat() and target not in ('Previous page', 'Next page'):
                return
            if target.isdigit():
                self.digit(target)
            else:
                self.run_action(target)
            return
        if key == K.Key_Enter and key not in self.actions:
            key = K.Key_Return
        action = 'Options' if key == K.Key_F12 else self.actions.get(key)
        if event.isAutoRepeat() and action not in ('Previous page', 'Next page', 'Up', 'Down',
                                                  'Volume up', 'Volume down', 'Backspace'):
            return
        self.run_action(action)

    def keyReleaseEvent(self, event):
        if event.isAutoRepeat():
            return
        if normal(event.key()) == self.clear_key:
            self.clear_key = None
            if self.hold_clear.isActive():
                self.hold_clear.stop()
                self.run_action('Clear')
            return
        super().keyReleaseEvent(event)

    def focusOutEvent(self, event):
        self.hold_clear.stop()
        super().focusOutEvent(event)

    def mousePressEvent(self, event):
        self.hold_clear.stop()
        self.track_scroll.pause()
        self.greeting.cancel()
        if self.mode == 'saver':
            self.grid()
            return
        if event.button() == Qt.MouseButton.RightButton:
            menu = QMenu(self)
            names = (
                'Previous page', 'Next page', 'Track list', 'Pause', 'Next track',
                'Find', 'Refresh', 'Full screen', 'Options', 'Quit')
            for name in names:
                menu.addAction(f'{name}\t{self.shortcut(name)}', lambda checked=False, a=name: self.run_action(a))
            menu.exec(event.globalPosition().toPoint())
            menu.deleteLater()
        elif event.button() == Qt.MouseButton.LeftButton:
            point = self.map_point(event.position())
            for rect, callback in reversed(self.regions):
                if rect.contains(point):
                    callback(point)
                    self.update()
                    break

    def mouseMoveEvent(self, event):
        self.track_scroll.pause()
        point = self.map_point(event.position())
        hand = any(r.contains(point) for r, _ in self.regions)
        self.setCursor(Qt.CursorShape.PointingHandCursor if hand else Qt.CursorShape.ArrowCursor)

    def wheelEvent(self, event):
        self.greeting.cancel()
        delta = 1 if event.angleDelta().y() < 0 else -1
        if self.mode == 'grid':
            self.turn(delta)
        else:
            self.move(3 * delta)


def run_player():
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setDesktopFileName('sk-jukebox')
    player = Jukebox()
    player.startup(nuc='--nuc' in sys.argv, setup='--setup' in sys.argv)
    return app.exec()


def main():
    if '--nuc' not in sys.argv:
        return run_player()
    # Login and the menu can race. Hold the lock for the whole Qt session.
    # A previous crash leaves a harmless file, never a stale locked player.
    try:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        lock = (STATE.parent / 'player.lock').open('a')
    except OSError as exc:
        print(f'Could not open the jukebox settings folder. {exc}', file=sys.stderr)
        return 1
    with lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print(f'{APP_NAME} is already running.')
            return 0
        os.environ.setdefault('SK_JUKEBOX_WAIT_FOR_SPEAKER', '1')
        os.environ['SK_JUKEBOX_VIDEO_ONLY'] = '1'
        return run_player()


if __name__ == '__main__':
    sys.exit(main())
