"""Paint album sleeves, opened albums and the player controls."""
from datetime import datetime
from dataclasses import dataclass
from functools import lru_cache
import math
import time

from PySide6.QtCore import QPointF, QRectF as Box, QSize, Qt
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QImageReader, QPainter,
                           QPainterPath, QPen, QPixmap, QTextOption)
from PySide6.QtWidgets import QToolButton
from sk_brand import APP_NAME

@dataclass(frozen=True)
class _Skin:
    background: str = '#000000'
    panel: str = '#000000'
    text: str = '#ffffff'
    muted: str = '#b7b7ba'
    rule: str = '#909094'
    accent: str = '#ff3438'
    meter: str = '#0be62a'
    high: str = '#8cf124'
    idle: str = '#09561a'
    rail: str = '#5c080a'
    progress: str = '#ef0611'
    selected: str = '#f6f6f6'
    title_font: str = 'Liberation Sans'


_CLASSIC = _Skin()
_MIDNIGHT = _Skin(
    background='#061329', panel='#112947', text='#f0f8ff',
    muted='#a5c4e7', rule='#4e749a', accent='#54eaf4', meter='#439dff',
    high='#52eccc', idle='#235782', rail='#2c527c', progress='#53deee',
    selected='#70ebf9', title_font='DejaVu Sans')
_VINYL = _Skin(
    background='#231019', panel='#421c26', text='#fff3d8',
    muted='#e9c2a1', rule='#99664c', accent='#ffca6c', meter='#ec764c',
    high='#ffae52', idle='#773b32', rail='#793834', progress='#f2ad4d',
    selected='#f9c46b', title_font='Liberation Serif')
_FLIPBOOK = _Skin(
    background='#101b1e', panel='#213135', text='#fff8e6',
    muted='#afbfbc', rule='#54615d', accent='#ff7846', meter='#5ae3c4',
    high='#ffb65c', idle='#324743', rail='#42514e', progress='#ff6732',
    selected='#ff965c')
_PUB = _Skin(background='#180e0a', panel='#271e17', text='#fff8de', muted='#dbc59c',
             rule='#776144', accent='#f6c880', selected='#f5d391')
_STARLIGHT = _Skin(background='#191114', panel='#152527', text='#fff3d3', muted='#efd2a7',
                   rule='#876950', accent='#ffd585', selected='#3ad8c4', progress='#e43440')
_ORBIT = _Skin(background='#04081a', panel='#101c37', text='#fffaff', muted='#bed4f5',
              rule='#384e76', accent='#46f3ff', selected='#9ceaff', progress='#bd8bff')
CONSOLE_THEMES = ('starlight', 'orbit')
PAGE_THEMES = ('flipbook', 'pub', *CONSOLE_THEMES)
SKINS = {'classic': _CLASSIC, 'midnight': _MIDNIGHT, 'vinyl': _VINYL,
         'flipbook': _FLIPBOOK, 'pub': _PUB, 'starlight': _STARLIGHT, 'orbit': _ORBIT}

A = Qt.AlignmentFlag
LEFT = A.AlignLeft | A.AlignVCenter
RIGHT = A.AlignRight | A.AlignVCenter
MID = A.AlignCenter


@lru_cache(maxsize=96)
def font(pixels, bold, mono, family='Liberation Sans'):
    f = QFont('Liberation Mono' if mono else family)
    f.setBold(bold)
    f.setPixelSize(pixels)
    return f


def clock_text(ms):
    minutes, seconds = divmod(max(0, ms) // 1000, 60)
    return f'{minutes:02}:{seconds:02}'


class SettingsButton(QToolButton):
    """Keep the cog small but give the mouse a comfortable target."""

    def __init__(self, player):
        super().__init__(player)
        self.setObjectName('settings')
        self.setAccessibleName('Settings')
        self.setToolTip('Settings')
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAutoRaise(True)
        self.clicked.connect(player.options)
        self.cog = QPainterPath()
        for tooth in range(8):
            for angle, radius in ((-15, 7.6), (-10, 10), (10, 10), (15, 7.6)):
                a = math.radians(45 * tooth + angle)
                point = QPointF(radius * math.cos(a), radius * math.sin(a))
                if self.cog.elementCount() == 0:
                    self.cog.moveTo(point)
                else:
                    self.cog.lineTo(point)
        self.cog.closeSubpath()
        self.cog.addEllipse(QPointF(), 3.8, 3.8)

    def place(self):
        player = self.parentWidget()
        scale, left, top = player.transform_values()
        theme = player.theme_preview or player.config['theme']
        offset = 19 if theme in PAGE_THEMES else 30
        x = left + 1248 * scale
        y = top + scale * (player.logical_height - offset)
        side = max(26, min(38, round(36 * scale)))
        self.setGeometry(round(x - side / 2), min(player.height() - side, round(y - side / 2)), side, side)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(self.width() / 2, self.height() / 2)
        hover = self.underMouse() or self.isDown()
        if hover:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 45 if self.isDown() else 24))
            r = self.width() * .42
            p.drawEllipse(QPointF(), r, r)
        size = min(17, self.width() * .5)
        p.scale(size / 20, size / 20)
        p.fillPath(self.cog, QColor('#ffffff' if hover else '#acb9be'))
        p.end()


class Display:
    ALBUM_HINT = 'Enter an album number using the number keys'
    TRACK_HINT = 'Enter a track number using 0–9'

    @property
    def display_theme(self):
        return getattr(self, 'theme_preview', None) or self.config['theme']

    @property
    def pub_rack(self):
        # "full" means the keypad is accepting a track within a chosen album.
        # Original Pub keeps the paper spread visible during both input stages.
        return self.display_theme == 'pub' and self.mode in ('grid', 'full')

    @property
    def width_album(self):
        return max(3, len(str(len(self.albums))))

    def width_track(self, i):
        return max(2, len(str(len(self.albums[i].tracks))))

    def number(self, i):
        return str(i + 1).zfill(self.width_album)

    def code(self, song):
        i, j = song
        return self.number(i) + str(j + 1).zfill(self.width_track(i))

    @staticmethod
    @lru_cache(maxsize=28)
    def cover(path):
        if not path:
            return None
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        size = reader.size()
        if size.isEmpty():
            return None
        if max(size.width(), size.height()) > 800:
            reader.setScaledSize(size.scaled(QSize(800, 800), Qt.AspectRatioMode.KeepAspectRatio))
        img = reader.read()
        return None if img.isNull() else QPixmap.fromImage(img)

    @property
    def logical_height(self):
        return min(1160, max(720, self.height() * 1280 / self.width()))

    @property
    def list_rows(self):
        return max(4, int((self.logical_height - 308) / 35))

    def transform_values(self):
        scale = min(self.width() / 1280, self.height() / self.logical_height)
        return scale, (self.width() - 1280 * scale) / 2, (self.height() - self.logical_height * scale) / 2

    def map_point(self, pos):
        scale, x, y = self.transform_values()
        return QPointF((pos.x() - x) / scale, (pos.y() - y) / scale)

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            self.skin = SKINS.get(self.display_theme, _CLASSIC)
            p.fillRect(self.rect(), QColor(self.skin.background))
            scale, x, y = self.transform_values()
            p.translate(x, y)
            p.scale(scale, scale)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
            self.p = p
            h = self.logical_height
            flip = self.display_theme in PAGE_THEMES and self.mode != 'saver'
            if flip:
                from sk_flipbook import body
                now = time.monotonic()
                self.motion.frame(self, now)
            elif self.motion.timer.isActive():
                self.motion.reset()
            top = h - 182
            # The cabinet's low-power PC need only redraw the moving meter
            # and timeline during playback. Preserve the artwork hit areas.
            if (self.mode != 'saver' and event.rect().top() >= y + top * scale
                    and getattr(self, '_body_size', None) == self.size()
                    and not self.motion.timer.isActive()):
                self.regions = self.regions[:self._body_hits]
                self.footer(top + 10)
                return
            self.regions = []
            if self.mode == 'saver':
                self.saver(h)
                return
            if flip and self.mode == 'queue':
                body(self, h, self.motion)
            elif self.mode in ('about', 'queue'):
                self.list_screen(top)
            elif not self.albums:
                self.text(Box(10, top / 2 - 60, 1260, 54),
                          'Reading music…' if self.worker else 'No music found', 38, True, MID)
                if not self.worker:
                    self.text(Box(10, top / 2, 1260, 50), 'Press F12 to choose your music folder', 26, False, MID)
                    self.hit(Box(10, 10, 1260, top), 'Options')
            elif flip:
                body(self, h, self.motion)
            elif self.mode == 'full':
                self.full_album(top)
            else:
                self.album_grid(top)
            self._body_size = self.size()
            self._body_hits = len(self.regions)
            self.footer(top + 10)
            if flip:
                self.motion.travel(self, h, now)
            if self.message in (self.ALBUM_HINT, self.TRACK_HINT):
                self.number_hint(top)
        finally:
            p.end()
            self.p = None

    def text(self, rect, value, size=20, bold=False, align=LEFT, color=None, mono=False, title=False):
        f = font(round(size), bold, mono, self.skin.title_font if title else 'Liberation Sans')
        self.p.setFont(f)
        self.p.setPen(QColor(color or self.skin.text))
        text = QFontMetricsF(f).elidedText(str(value), Qt.TextElideMode.ElideRight, rect.width())
        self.p.drawText(rect, align, text)

    def line(self, x, y, x2, y2, color=None, width=1.6):
        self.p.setPen(QPen(QColor(color or self.skin.rule), width))
        self.p.drawLine(QPointF(x, y), QPointF(x2, y2))

    def border(self, rect, color=None, width=1.6):
        self.p.setPen(QPen(QColor(color or self.skin.rule), width))
        self.p.setBrush(Qt.BrushStyle.NoBrush)
        self.p.drawRect(rect)

    def hit(self, rect, action):
        self.regions.append((rect, (lambda _: self.run_action(action)) if isinstance(action, str) else action))

    def sleeve(self, i, rect):
        cover = self.cover(self.albums[i].cover) if i is not None else None
        if cover:
            size = cover.size().scaled(rect.size().toSize(), Qt.AspectRatioMode.KeepAspectRatio)
            dest = Box(0, 0, size.width(), size.height())
            dest.moveCenter(rect.center())
            self.p.drawPixmap(dest, cover, Box(cover.rect()))
            return
        self.p.fillRect(rect, QColor('#131313'))
        self.p.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.p.setBrush(QColor('#080808'))
        for radius in (0.44, 0.41, 0.38, 0.34, 0.31, 0.29, 0.25, 0.21):
            self.p.setPen(QPen(QColor('#303030'), 1.4))
            r = rect.width() * radius
            self.p.drawEllipse(rect.center(), r, r)
        label = '#bd191f' if self.skin is _CLASSIC else self.skin.accent
        for radius, color in ((0.145, label), (0.021, '#141414')):
            self.p.setBrush(QColor(color))
            self.p.setPen(Qt.PenStyle.NoPen)
            r = rect.width() * radius
            self.p.drawEllipse(rect.center(), r, r)
        self.p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        self.p.setBrush(Qt.BrushStyle.NoBrush)

    def album_number(self, rect, code):
        if self.skin is _CLASSIC:
            self.text(rect, code, 36, True, MID, mono=True)
            return
        center = rect.center()
        if self.skin is _VINYL:
            # A record label with a pair of run-out grooves.
            self.p.save()
            self.p.setRenderHint(QPainter.RenderHint.Antialiasing)
            radius = max(19, 7 * len(code) + 5)
            for r, color in ((25, '#1d0d13'), (22, '#25121a'), (19, self.skin.accent)):
                self.p.setPen(QPen(QColor(self.skin.rule), 1.0))
                self.p.setBrush(QColor(color))
                self.p.drawEllipse(center, radius * r / 19, r)
            self.p.restore()
            self.text(rect, code, 23, True, MID, self.skin.background)
        else:
            self.text(rect, code, 36, True, MID, self.skin.accent, True)
        gap = max(40, 12 * len(code) + 9)
        color = self.skin.rule
        self.line(rect.left() + 8, center.y(), center.x() - gap, center.y(), color)
        self.line(center.x() + gap, center.y(), rect.right() - 8, center.y(), color)

    def album_caption(self, album, rect, size, ink, muted):
        """Centre artist over title, or series over edition, as one block."""
        primary, secondary = album.caption
        small = max(19, round(size * .82))
        gap = 5 if secondary else 0
        # Reserve a line for each part before allowing either to wrap.
        lines = []
        wrap = int(MID) | int(Qt.TextFlag.TextWordWrap)
        for value, maximum, bold in [(primary, size, True), (secondary, small, False)]:
            if not value:
                continue
            family = self.skin.title_font if bold else 'Liberation Sans'
            for pixels in range(maximum, 17, -1):
                face = font(pixels, bold, False, family)
                metrics = QFontMetricsF(face)
                if metrics.horizontalAdvance(value) <= rect.width():
                    break
            lines.append((value, pixels, bold, face, metrics))
        height = sum(m.height() for _, _, _, _, m in lines) + gap
        layout = []
        for value, pixels, bold, face, metrics in lines:
            h = metrics.height()
            if metrics.horizontalAdvance(value) > rect.width():
                bounds = metrics.boundingRect(rect, wrap, value)
                if bounds.width() <= rect.width() and height + bounds.height() - h <= rect.height():
                    height += bounds.height() - h
                    h = bounds.height()
            layout.append((value, pixels, bold, face, h, h > metrics.height()))
        y = rect.center().y() - height/2
        for value, pixels, bold, face, h, wrapped in layout:
            color = ink if bold else muted
            area = Box(rect.x(), y, rect.width(), h)
            if wrapped:
                self.p.setFont(face)
                self.p.setPen(QColor(color))
                self.p.drawText(area, wrap, value)
            else:
                self.text(area, value, pixels, bold, MID, color, title=bold)
            y += h + gap

    def album_grid(self, bottom):
        # Give short libraries a full-height row. Larger pages retain the
        # cabinet's top-to-bottom numbering in two columns of two albums.
        slots = self.visible
        if not slots:
            return
        columns = 2 if len(slots) == 4 else len(slots)
        rows = 2 if len(slots) == 4 else 1
        w, h = 1260 / columns, (bottom - 10) / rows
        skin = self.skin
        for slot, i in enumerate(slots):
            col, row = divmod(slot, rows)
            cell = Box(10 + col*w, 10 + row*h, w, h)
            self.p.fillRect(cell, QColor(skin.panel))
            self.border(cell)
            if w > h * 1.2:
                side = min(h - 36, w * .61)
                art = Box(cell.x()+18, cell.center().y()-side/2, side, side)
                labels = Box(art.right()+12, cell.center().y()-94, cell.right()-art.right()-24, 188)
            else:
                side = min(w - 40, h - 166)
                art = Box(cell.center().x()-side/2, cell.center().y()-(side+132)/2, side, side)
                labels = Box(cell.x()+18, art.bottom()+10, w-36, 132)
            self.sleeve(i, art)
            self.album_number(Box(labels.x(), labels.y(), labels.width(), 49), self.number(i))
            self.album_caption(self.albums[i], labels.adjusted(0, 52, 0, 0),
                               31 if labels.height() > 150 else 25, skin.text, skin.muted)
            self.hit(cell, lambda _, n=i: self.full(n))

    def full_album(self, bottom):
        i = self.focus
        album = self.albums[i]
        if self.skin is not _CLASSIC:
            self.p.fillRect(Box(10, 10, 610, bottom - 10), QColor(self.skin.panel))
        self.border(Box(10, 10, 1260, bottom - 10))
        self.line(620, 10, 620, bottom)
        size = min(570, bottom - 110)
        y = (bottom - size - 74) / 2
        self.sleeve(i, Box(315 - size / 2, y, size, size))
        heading, detail = album.caption
        self.text(Box(20, y + size + 8, 590, 34), heading, 29, True, MID,
                  self.skin.text if self.skin is _CLASSIC else self.skin.accent, title=True)
        self.text(Box(20, y + size + 42, 590, 32), detail, 25, False, MID)
        self.hit(Box(10, 10, 610, bottom - 10), 'Back')
        self.text(Box(638, 18, 400, 43), 'Track listing', 25, True)
        self.selection_display(Box(1044, 18, 208, 43), 25)
        self.line(638, 68, 1252, 68)
        selected = self.entered_track()
        capacity = int((bottom - 126) / 33)
        start, end, shift = self.track_scroll.rows(len(album.tracks), capacity, 33, self.row)
        viewport = Box(638, 76, 614, capacity * 33)
        self.p.save()
        self.p.setClipRect(viewport)
        for j in range(start, end):
            track = album.tracks[j]
            rect = Box(638, 76 + 33 * (j - start) - shift, 614, 33)
            self.track_line(rect, str(j + 1).zfill(self.width_track(i)), track.title,
                            selected == j, self.current == (i, j), 65)
        self.p.restore()
        if len(album.tracks) > capacity:
            self.text(Box(1092, bottom - 44, 153, 34), f'{start + 1}–{end} of {len(album.tracks)}',
                      17, False, RIGHT, self.skin.muted)

    def track_line(self, rect, number, name, selected, active, width):
        if selected:
            self.p.fillRect(rect, QColor(self.skin.selected))
        color = self.skin.background if selected else self.skin.accent if active else self.skin.text
        self.text(rect.adjusted(8, 0, width - rect.width() - 4, 0), number, 21, True, LEFT, color, True)
        self.text(rect.adjusted(width, 0, -8, 0), name, 23, selected, LEFT, color)

    def list_screen(self, bottom):
        if self.skin is not _CLASSIC:
            self.p.fillRect(Box(10, 10, 1260, 72), QColor(self.skin.panel))
        self.border(Box(10, 10, 1260, bottom - 10))
        title = APP_NAME if self.mode == 'about' else 'Track List'
        self.text(Box(42, 21, 790, 48), title, 36, True, title=True)
        self.line(36, 82, 1244, 82)
        if self.mode == 'about':
            lines = [APP_NAME + ' for Linux', 'Based on SalmonKing’s SK Jukebox 4.01',
                     'Independent native implementation with Qt and Python',
                     f'{self.album_count}     {self.track_count}',
                     'See Options → Keys for controls']
            for i, line in enumerate(lines):
                self.text(Box(36, bottom / 2 - 100 + 50 * i, 1208, 49), line, 30 if not i else 24, i == 0, MID)
            return
        items = self.queue
        if not items:
            self.text(Box(40, bottom / 2 - 35, 1200, 70), 'No songs waiting', 28, False, MID)
            return
        start = min(max(0, self.row - self.list_rows // 2), max(0, len(items) - self.list_rows))
        for n, item in enumerate(items[start:start + self.list_rows]):
            j = start + n
            rect = Box(38, 95 + 35 * n, 1204, 35)
            a, t = item
            album = self.albums[a]
            name = f'{album.artist}    –    {album.tracks[t].title}      ({album.title})'
            self.track_line(rect, self.code(item), name, j == self.row, item == self.current, 145)
            self.hit(rect, lambda _, r=j: self.highlight(r))
        self.text(Box(42, bottom - 39, 1196, 32),
                  f'{self.row + 1} / {len(items)}      ↑  ↓   Browse       {self.shortcut("Select")}   remove selected song',
                  20, False, LEFT, self.skin.muted)

    def highlight(self, row):
        self.row = row

    def saver(self, h):
        x = 640 + math.sin(time.monotonic() / 12) * 280
        y = (h - 335) / 2 + math.sin(time.monotonic() / 15) * h * 0.20
        self.sleeve(None, Box(x - 76, y, 152, 152))
        self.text(Box(x - 320, y + 154, 640, 46), APP_NAME, 36, True, MID, title=True)
        self.text(Box(x - 320, y + 200, 640, 78), datetime.now().strftime('%H:%M'), 64, True, MID, self.skin.accent, True)
        if self.current:
            self.text(Box(x - 340, y + 280, 680, 50), self.describe(self.current), 28, False, MID)

    def spectrum(self, x, y):
        p = self.p
        levels = self.audio.levels
        idle, meter, high, peak = map(QColor, (self.skin.idle, self.skin.meter,
                                               self.skin.high, self.skin.accent))
        for i, level in enumerate(levels):
            height = round(level * 35)
            bx = x + 8 + 4.9 * i
            for j in range(max(1, height)):
                color = idle if not height else meter if j < 26 else high
                p.fillRect(Box(bx, y + 153 - j * 4.2, 3.8, 3.2), color)
            if height > 0:
                p.fillRect(Box(bx, y + 149 - height * 4.2, 3.8, 2.8), peak)

    def track_entry(self):
        return self.digits[self.width_album:]

    def entered_track(self):
        """Return the zero-based track only for a complete, valid keypad entry."""
        entry = self.track_entry()
        if self.mode != 'full' or len(entry) != self.width_track(self.focus):
            return None
        index = int(entry) - 1
        return index if 0 <= index < len(self.albums[self.focus].tracks) else None

    def selection_text(self):
        if self.mode == 'full':
            return self.track_entry()
        return 'Album ' + self.digits.ljust(self.width_album, '_')

    def selection_display(self, rect, size, color=None):
        entry = self.track_entry()
        if entry:
            self.text(rect, entry, size, True, MID, color or self.skin.accent, mono=True)

    def ready_prompt(self):
        if not self.albums:
            return 'Choose a music folder in Options'
        track = self.entered_track()
        if track is None:
            return 'Select album and track'
        return self.albums[self.focus].tracks[track].title

    def footer(self, y):
        skin = self.skin
        if self.display_theme in PAGE_THEMES:
            from sk_flipbook import deck
            deck(self, y+172, self.status_line(), getattr(self, 'motion', None))
            return
        if skin is not _CLASSIC:
            self.p.fillRect(Box(10, y, 280, 55), QColor(skin.panel))
            self.p.fillRect(Box(483, y, 787, 122), QColor(skin.panel))
        self.border(Box(10, y, 280, 162))
        self.line(10, y + 55, 290, y + 55)
        title = 'TRACK LIST' if skin is _MIDNIGHT else 'Track List'
        self.text(Box(13, y, 274, 55), title, 34 if skin is _MIDNIGHT else 42,
                  skin is not _CLASSIC, MID, skin.accent, skin is _CLASSIC, title=True)
        self.hit(Box(10, y, 280, 162), 'Track list')
        codes = [self.code(song) for song in self.queue]
        rows = 4
        width = max(map(len, codes), default=4) + 1
        cols = max(21 // width, math.ceil(len(codes) / rows), 1)
        size = min(19, 410 // (cols * width - 1))
        for r in range(rows):
            chunk = codes[r * cols:(r + 1) * cols]
            self.text(Box(21, y + 61 + r * 23, 258, 22), ' '.join(chunk), size, False, LEFT, skin.accent, True)
        self.border(Box(310, y, 960, 162))
        self.line(483, y, 483, y + 162)
        self.line(483, y + 122, 1270, y + 122)
        if not self.show_notice(Box(318, y+6, 156, 150), self.status_line()):
            self.spectrum(310, y)
        self.hit(Box(310, y, 173, 162), 'Pause')
        if self.current:
            i, j = self.current
            album = self.albums[i]
            state = 'PAUSED   ' if self.audio.paused else ''
            heading, detail = album.caption
            details = [state + heading, detail,
                       f'{album.tracks[j].title}  ({self.code(self.current)})']
            for n, line in enumerate(details):
                self.text(Box(493, y + 2 + n * 31, 767, 31), line, 28, True, LEFT,
                          skin.accent if n == 0 and skin is not _CLASSIC else skin.text, title=n == 0)
            self.hit(Box(483, y, 786, 95), 'Pause')
            timer = f'{clock_text(self.audio.position)}  [{clock_text(self.audio.duration)}]'
            self.text(Box(493, y + 96, 165, 25), timer, 18)
            bar = Box(665, y + 104, 575, 10)
            self.p.fillRect(bar, QColor(skin.rail))
            progress = min(1, self.audio.position / max(1, self.audio.duration))
            self.p.fillRect(Box(bar.x(), bar.y(), progress * bar.width(), 10), QColor(skin.progress))
            self.p.fillRect(Box(bar.x() + progress * (bar.width() - 7), bar.y(), 7, 10), QColor(skin.text))
            self.hit(bar.adjusted(0, -7, 0, 7), lambda pos: self.audio.seek(
                int(self.audio.duration * (pos.x() - bar.x()) / bar.width())))
        else:
            title = APP_NAME.upper() + ('     •     DEMO' if self.demo else '')
            self.text(Box(494, y + 6, 765, 34), title, 29, True, LEFT,
                      skin.text if skin is _CLASSIC else skin.accent, title=True)
            self.text(Box(494, y + 44, 765, 33), self.ready_prompt(), 27, True)
            self.text(Box(494, y + 82, 765, 30), f'{self.album_count}    •    {self.track_count}',
                      21, False, LEFT, skin.muted)
        self.album_controls(Box(494, y + 125, 728, 34))

    def number_hint(self, bottom):
        # Paint in the player so the keypad keeps focus and the next digit
        # goes straight to the number field. Leave the deck and keys visible.
        p = self.p
        height = 76
        # Clear the lower album numbers on the shortest two-row layout.
        offset = -22 if len(self.visible) >= 3 else 8
        card = Box(280, (bottom-height)/2 + offset, 720, height)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 64))
        p.drawRoundedRect(card.adjusted(-4, -1, 4, 5), 16, 16)
        p.setBrush(QColor('#152426'))
        p.setPen(QPen(QColor('#678280'), 2))
        p.drawRoundedRect(card, 12, 12)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor('#78e7cf'))
        for n in range(10):
            col, row = (n % 3, n // 3) if n < 9 else (1, 3)
            p.drawRoundedRect(Box(card.x()+28+col*13, card.center().y()-22+row*12, 9, 8), 1.5, 1.5)
        line = card.adjusted(89, 0, -18, 0)
        text = self.message
        if text == self.TRACK_HINT and not self.config['auto']:
            text += ', then press'
            width = QFontMetricsF(font(26, True, False)).horizontalAdvance(text)
            line.setWidth(min(width + 3, line.width() - 46))
            self.keycap(Box(line.right()+9, line.center().y()-17, 34, 34), '✓')
        self.text(line, text, 26, True, LEFT, '#fffaf0')
        p.restore()

    def show_notice(self, rect, message):
        """Keep warnings and partially entered album numbers above the controls."""
        if not message:
            return False
        if len(message) < 12:
            self.text(rect, message, 18, True, MID, self.skin.accent)
        else:
            self.p.save()
            self.p.setPen(QColor(self.skin.text))
            self.p.setFont(font(16, True, False))
            wrap = QTextOption(MID)
            wrap.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
            self.p.drawText(rect, message, wrap)
            self.p.restore()
        return True

    def keycap(self, rect, key):
        """Draw a square cabinet key without relying on a tick font."""
        tick = key == '✓'
        p = self.p
        p.setPen(QPen(QColor('#ff8a80' if tick else '#94a0a5'), 1))
        p.setBrush(QColor('#be252b' if tick else '#151c22'))
        p.drawRoundedRect(rect, 3, 3)
        if tick:
            x, y = rect.center().x(), rect.center().y()
            path = QPainterPath(QPointF(x-6.5, y))
            path.lineTo(x-2, y+4.5)
            path.lineTo(x+7, y-5)
            p.setPen(QPen(QColor('#ffffff'), 3, Qt.PenStyle.SolidLine,
                          Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPath(path)
        else:
            self.text(rect, key, 17, True, MID, '#ffffff')

    def album_controls(self, rect):
        """Match the round paging buttons and square keys on the cabinet."""
        p = self.p
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cancel = 'C' if self.cabinet else self.shortcut('Clear')
        # Reserve the same width for both hints so the keys stay put.
        digits = ('0', '9')
        choice = 'Choose track' if self.mode == 'full' else 'Choose album'
        # Prefix, key face, caption, optional click action.
        groups = [
            ('', digits, choice, None),
            ('', '✓', 'Select', 'Select'),
            ('', cancel, 'Cancel / Return', 'Clear'),
            ('Hold', cancel, 'to skip', None),
        ]
        metrics = QFontMetricsF(font(18, True, False))
        parts = []
        for prefix, key, label, action in groups:
            before = metrics.horizontalAdvance(prefix) + 10 if prefix else 0
            if key == digits:
                key_width = 26 + 18 + 26
                after = max(metrics.horizontalAdvance(t) for t in ('Choose album', 'Choose track')) + 4
            else:
                key_width = 26 if len(key) == 1 else metrics.horizontalAdvance(key) + 8
                after = metrics.horizontalAdvance(label) + 4
            parts.append((before, key_width, after))
        content = 140 + sum(a+b+c+7 for a, b, c in parts)
        gap = min(42, max(14, (rect.width()-content) / len(groups)))
        width = content + len(groups)*gap
        # Longer remapped key names still have to fit beside the settings cog.
        scale = min(1., rect.width()/width)
        centre = rect.center()
        p.translate(centre)
        p.scale(scale, scale)
        p.translate(-centre)

        def target(left, right, action):
            start = centre.x() + (left - centre.x()) * scale
            self.hit(Box(start, centre.y()-16, (right-left)*scale, 32), action)

        y = centre.y()
        x = centre.x() - width/2
        for cx, side, action in [(x+14, -1, 'Previous page'), (x+126, 1, 'Next page')]:
            p.setPen(QPen(QColor('#ff8378'), 1))
            p.setBrush(QColor('#bb2929'))
            p.drawEllipse(QPointF(cx, y), 12, 12)
            p.setPen(QPen(QColor('#fff9ee'), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            for dx in (-3, 3):
                for dy in (-4, 4):
                    p.drawLine(QPointF(cx+dx-2*side, y+dy), QPointF(cx+dx+2*side, y))
            target(cx-17, cx+17, action)
        self.text(Box(x+31, y-15, 78, 30), 'Albums', 18, True, MID)
        x += 140
        for (prefix, key, label, action), (before, key_width, after) in zip(groups, parts):
            p.fillRect(Box(x+gap/2, y-9, 1, 18), QColor(self.skin.rule))
            x += gap
            start = x
            if prefix:
                self.text(Box(x, y-15, before-6, 30), prefix, 18, True, MID)
                x += before
            if key == digits:
                self.keycap(Box(x, y-13, 26, 26), digits[0])
                self.text(Box(x+26, y-15, 18, 30), '–', 18, True, MID)
                self.keycap(Box(x+44, y-13, 26, 26), digits[1])
            else:
                self.keycap(Box(x, y-13, key_width, 26), key)
            x += key_width+7
            self.text(Box(x, y-15, after, 30), label, 18, True, MID)
            x += after
            if action and (action != 'Select' or (self.mode in ('grid', 'full') and self.albums)):
                target(start, x, action)
        p.restore()

    def status_line(self):
        if self.message:
            return '' if self.message in (self.ALBUM_HINT, self.TRACK_HINT) else self.message
        if self.worker:
            return 'Reading music…'
        if self.mode == 'grid' and self.digits:
            return self.selection_text()
        return ''
