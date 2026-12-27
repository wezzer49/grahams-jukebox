"""Flipbook, a paper CD catalogue and a brushed metal player."""
import math
import time
from dataclasses import dataclass
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF as Box, Qt, QTimer
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath,
                           QPen, QPixmap)

from sk_disc import draw_disc
from sk_display import CONSOLE_THEMES, LEFT, MID, PAGE_THEMES, RIGHT, clock_text
from sk_turn import turn_sheet

PAPER = '#f5efdd'
INK = '#182729'
FAINT = '#596460'
FIRE = '#f55222'
LAMP = '#ff7845'
WHITE = '#fff9e9'
GREY = '#abbdb9'
MINT = '#71e2cb'
TOP, LEFT_EDGE, WIDTH = 20, 28, 1224
SPINE = WIDTH / 2
UP_NEXT_ROWS = 3
UP_NEXT_SECONDS = 5.
DISC_LAND = .84
QUEUE_GLOW = .26


def gradient(x, y, x1, y1, *stops):
    g = QLinearGradient(x, y, x1, y1)
    for position, color in stops:
        g.setColorAt(position, QColor(color))
    return g


def panel(p, box, fill, r=4, outline=None):
    p.setBrush(QColor(fill) if isinstance(fill, str) else fill)
    p.setPen(QPen(QColor(outline), 1.) if outline else Qt.PenStyle.NoPen)
    p.drawRoundedRect(box, r, r)


@lru_cache(maxsize=80)
def _font(size, bold, mono, italic, spacing):
    f = QFont('Liberation Mono' if mono else 'Liberation Sans')
    f.setPixelSize(size)
    f.setBold(bold)
    f.setItalic(italic)
    f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    return f


def label(p, box, text, size, color, bold=True, align=LEFT, *, mono=False, italic=False, spacing=0):
    f = _font(size, bold, mono, italic, spacing)
    p.setFont(f)
    p.setPen(QColor(color))
    text = QFontMetricsF(f).elidedText(str(text), Qt.TextElideMode.ElideRight, box.width())
    p.drawText(box, align, text)


def slot_height(h):
    return round(h - TOP - 204)


def page_height(theme, h):
    return round(h - 182) if theme in CONSOLE_THEMES else slot_height(h)


def slot_box(view, height, slot):
    count = len(view.visible)
    if count == 1:
        return Box(0, 0, WIDTH, height)
    column, row = divmod(slot, 2)
    if count == 2 or (count == 3 and slot == 2):
        return Box(SPINE if slot else 0, 0, SPINE, height)
    return Box(column*SPINE, row*height/2, SPINE, height/2)


def art_box(view, height, slot=None):
    """Shared coordinates for the printed case and the moving CD."""
    if slot is None:
        # Centre the open sleeve and caption together on the left page.
        size = min(404, height-142)
        return Box(48 + (404-size)*.66, (height-size-96)/2, size, size)
    if view.display_theme == 'pub':
        from sk_pub import cover_position
        return cover_position(height, slot).translated(-LEFT_EDGE, -TOP)
    cell = slot_box(view, height, slot)
    if cell.width() == WIDTH:
        size = min(404, height-56)
        return Box((SPINE-size*1.33)/2, (height-size)/2, size, size)
    left = cell.left() + (43 if cell.left() else 26)
    if cell.height() == height:
        size = min(395, height-184)
        return Box(left+(SPINE-70-size*1.33)/2, (height-size-144)/2, size, size)
    side = min(252, cell.height()-42)
    return Box(left, cell.center().y()-side/2, side, side)


def shadow(p, rect, radius, circle=False):
    p.setPen(Qt.PenStyle.NoPen)
    for d, a in [(radius, 10), (radius*.68, 16), (radius*.34, 29), (1, 49)]:
        p.setBrush(QColor(21, 15, 11, a))
        b = rect.adjusted(-d, -d, d, d).translated(2, 4)
        if circle:
            p.drawEllipse(b)
        else:
            p.drawRoundedRect(b, d, d)


def case(view, i, box, extension, angle):
    """A clear jewel case with a ribbed hinge and an independently moving CD."""
    p = view.p
    s = box.width()
    cover = view.cover(view.albums[i].cover)
    motion = getattr(view, 'motion', None)
    if motion and (motion.flight == i or any(d.song[0] == i and motion.now-d.started < DISC_LAND for d in motion.drops)):
        extension = 0
    if extension > .01:
        d = s*.96
        disc = Box(box.x() + s*(.015+.34*extension), box.y() + s*.02, d, d)
        shadow(p, disc, 4, True)
        draw_disc(p, disc, cover, angle)
    shadow(p, box, 7)
    p.save()
    p.translate(box.topLeft())
    p.scale(s/210, s/210)
    panel(p, Box(-2, -2, 214, 214), '#263336', 2, '#14191b')
    area = Box(5, 1, 203, 208)
    if cover:
        p.drawPixmap(area, cover, Box(cover.rect()))
    else:
        panel(p, area, '#2c4b50', 0)
        for k in range(7):
            p.setPen(QPen(QColor('#76afb0'), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(107, 89), 24+7*k, 24+7*k)
        label(p, Box(14, 155, 186, 44), view.albums[i].title, 16, WHITE, align=MID)
    p.fillRect(Box(-2, -1, 10, 211), QColor('#142021'))
    for i in range(3, 210, 3):
        p.fillRect(Box(-1, i, 8, 1), QColor('#536063'))
    # A thin specular glare on the transparent lid, with clear plastic catches.
    p.fillRect(Box(7, 0, 202, 209), gradient(0, 0, 200, 190, (0, '#30ffffff'), (.54, '#00ffffff'),
                                           (.55, '#12ffffff'), (.82, '#00ffffff'), (1, '#18ffffff')))
    for x, color, w in [(7, '#c2d7dd', 1.4), (9, '#540a171b', 1), (208, '#b8d2d7', 1.2)]:
        p.fillRect(Box(x, 0, w, 209), QColor(color))
    for y in (0, 208):
        p.fillRect(Box(0, y, 210, 1.4), QColor('#a5dce6e6'))
        for x in (29, 166):
            p.fillRect(Box(x, 0 if y == 0 else 205, 18, 5), QColor('#65ffffff'))
    p.restore()


def paper(p, height):
    p.fillRect(Box(0, 0, WIDTH, height), gradient(0, 0, WIDTH, height,
               (0, '#faf6e9'), (.45, PAPER), (.82, '#f9f4e7'), (1, '#e9e2cc')))
    for side in (-1, 1):
        p.fillRect(Box(SPINE-53 if side == -1 else SPINE, 0, 53, height),
                   gradient(SPINE, 0, SPINE+53*side, 0, (0, '#8c2f2418'), (.09, '#522f2418'),
                            (.28, '#1e2f2418'), (.68, '#06ffffff'), (1, '#00ffffff')))
    p.fillRect(Box(SPINE-1, 0, 2, height), QColor('#564638'))


def binding(p, height):
    for fraction in (.12, .195, .462, .538, .805, .88):
        y = TOP + fraction*height
        for x in (620, 660):
            panel(p, Box(x-6, y-6, 12, 14), '#252628', 6, '#958774')
        panel(p, Box(617, y+1, 46, 9), QColor(30, 20, 10, 82), 4)
        steel = gradient(0, y-6, 0, y+5, (0, '#434c51'), (.28, '#d7e1df'), (.46, '#ffffff'),
                         (.53, '#becaca'), (.79, '#647074'), (1, '#1b292e'))
        panel(p, Box(617, y-6, 46, 11), steel, 5, '#394449')
        for x in (620, 658):
            p.fillRect(Box(x, y-4, 2, 8), QColor(32, 29, 19, 83))


def album_id(view, i, x, y):
    code = view.number(i)
    w = max(61, len(code)*20+12)
    panel(view.p, Box(x, y, w, 53), INK, 4)
    label(view.p, Box(x, y, w, 53), code, 33, WHITE, align=MID, mono=True, spacing=-1)
    return x+w+14


def print_slot(view, i, n, height, extension):
    p = view.p
    box = art_box(view, height, n)
    cell = slot_box(view, height, n)
    view.hit(cell.translated(LEFT_EDGE, TOP), lambda _, j=i: view.full(j))
    case(view, i, box, .68*extension, 44*n + (extension-1)*110)
    if cell.width() == WIDTH:
        area = Box(SPINE+54, height/2-130, SPINE-108, 260)
    elif cell.height() == height:
        area = Box(cell.x()+(43 if cell.x() else 26), box.bottom()+21, SPINE-70, 123)
    else:
        left = box.x()+box.width()*1.34+13
        end = cell.right()-(26 if cell.x() else 43)
        area = Box(left, cell.center().y()-86, end-left, 172)
    code = view.number(i)
    width = max(61, len(code)*20+12)
    center = area.center().x()
    album_id(view, i, center-width/2, area.y())
    for start, end in [(area.x(), center-width/2-10), (center+width/2+10, area.right())]:
        if end > start:
            p.fillRect(Box(start, area.y()+26, end-start, 1.5), QColor('#aca996'))
    size = 40 if cell.width() == WIDTH else 26
    view.album_caption(view.albums[i], area.adjusted(0, 56, 0, 0), size, INK, FAINT)


def spread(view, height, extension):
    p = view.p
    i = view.focus
    album = view.albums[i]
    box = art_box(view, height)
    case(view, i, box, extension, -115*(1-extension))
    y = box.bottom()+26
    tx = album_id(view, i, 42, y+6)
    heading, detail = album.caption
    label(p, Box(tx, y, 566-tx, 35), heading, 31, INK, spacing=-.6)
    label(p, Box(tx, y+35, 566-tx, 30), detail, 24, FAINT, False)
    view.hit(box.translated(LEFT_EDGE, TOP), 'Back')
    count = len(album.tracks)
    x, w = SPINE+51, SPINE-87
    label(p, Box(x, 17, 188, 38), 'Track listing', 29, INK, spacing=-.7)
    view.selection_display(Box(x+190, 17, 108, 38), 26, '#b43814')
    available = height-78-13
    line = min(47, max(27, math.floor(available / count)))
    cap = min(count, int(available / line))
    start, end, shift = view.track_scroll.rows(count, cap, line, view.row)
    viewport = Box(x, 72, w, cap*line)
    subtitle = f'{start+1}–{end} OF {count}' if count > cap else f'{count} TRACK' + ('S' if count != 1 else '')
    label(p, Box(x+300, 17, w-300, 38), subtitle, 16, FAINT, align=RIGHT, mono=True, spacing=.7)
    p.fillRect(Box(x, 63, w, 2), QColor(INK))

    entered = view.entered_track()

    def row(j, title, y, size):
        selected, active = entered == j, view.current == (i, j)
        color = WHITE if selected else '#b43814' if active else INK
        rect = Box(x, y, w, size)
        if selected:
            panel(p, rect, INK, 3)
            p.fillRect(Box(x, y+1, 6, size-2), QColor(FIRE))
        else:
            p.fillRect(Box(x, y+size-1, w, 1), QColor('#d4cebc'))
        num = str(j+1).zfill(view.width_track(i))
        label(p, Box(x+15, y, 72, size), num, 18, LAMP if selected else FAINT, mono=True)
        label(p, Box(x+76, y, w-81, size), title, min(23, size-5), color, selected or active)

    p.save()
    p.setClipRect(viewport)
    for j in range(start, end):
        row(j, album.tracks[j].title, 72 + (j-start)*line - shift, line)
    p.restore()


def queue_pages(view, height):
    p = view.p
    items = view.queue
    if not items:
        label(p, Box(32, height/2-28, 550, 56), 'Queue empty', 33, INK, align=MID)
        return
    cap = view.list_rows
    start = view.row//cap*cap
    rows = math.ceil(cap/2)
    line = (height-68)/rows
    for column, x in enumerate((26, SPINE+43)):
        w = SPINE-70
        begin = start + column * rows
        end = min(begin+rows, start+cap, len(items))
        if begin >= end:
            if column:
                # Leave the facing page as a large sleeve for a short queue.
                album = view.albums[items[view.row][0]]
                s = min(320, height-129)
                case(view, items[view.row][0], Box(x+(w-s*1.3)/2, (height-s-90)/2, s, s), 1., 0)
                heading, detail = album.caption
                label(p, Box(x, (height+s)/2-20, w, 38), heading, 26, INK, align=MID)
                label(p, Box(x, (height+s)/2+18, w, 30), detail, 20, FAINT, False, MID)
            break
        label(p, Box(x, 12, 152, 40), 'Play queue', 26, INK)
        label(p, Box(x+160, 12, w-160, 40), f'{begin+1}–{end} OF {len(items)}', 16, FAINT, align=RIGHT, mono=True)
        p.fillRect(Box(x, 54, w, 2), QColor(INK))
        for n in range(begin, end):
            i, j = items[n]
            track = view.albums[i].tracks[j]
            y = 60+(n-begin)*line
            active = n == view.row
            rect = Box(x, y, w, line)
            if active:
                panel(p, rect, INK, 4)
                p.fillRect(Box(x, y+1, 5, line-2), QColor(FIRE))
            else:
                p.fillRect(Box(x, y+line-1, w, 1), QColor('#d4cebc'))
            d = min(50, line-9)
            view.sleeve(i, Box(x+12, y+4, d, d))
            left = x+d+24
            code = view.code((i, j))
            space = max(80, 14+12*len(code))
            label(p, Box(left, y+1, x+w-left-space, line*.55), track.title, min(22, round(line*.37)),
                  WHITE if active else INK)
            label(p, Box(left, y+line*.49, x+w-left-space, line*.45),
                  view.albums[i].artist, min(18, round(line*.31)), GREY if active else FAINT, False)
            label(p, Box(x+w-space, y, space-9, line), code, 18, LAMP if active else FAINT, align=RIGHT, mono=True)
            view.hit(rect.translated(LEFT_EDGE, TOP), lambda _, r=n: view.highlight(r))


def print_pages(view, height, extension):
    if view.pub_rack:
        from sk_pub import print_rack
        print_rack(view, height)
        return
    p = view.p
    paper(p, height)
    if view.mode == 'queue':
        queue_pages(view, height)
    elif view.mode == 'full':
        spread(view, height, extension)
    else:
        for n in range(0, len(view.visible), 2):
            cell = slot_box(view, height, n)
            if cell.height() < height:
                p.fillRect(Box(cell.left()+(43 if n else 26), height/2, SPINE-70, 2), QColor('#827f70'))
        for slot, i in enumerate(view.visible):
            print_slot(view, i, slot, height, extension)


def snapshot(view, height, extension):
    console = view.display_theme in CONSOLE_THEMES
    result = QPixmap(1280 if console else WIDTH, height)
    previous = getattr(view, 'p', None)
    view.p = QPainter(result)
    regions, view.regions = view.regions, []
    try:
        view.p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        view.p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if console:
            from sk_console import page
            page(view, height, extension)
        else:
            print_pages(view, height, extension)
    finally:
        view.p.end()
        view.p = previous
        view.regions = regions
    return result


def body(view, h, motion=None):
    if view.display_theme in CONSOLE_THEMES:
        from sk_console import display
        display(view, round(h - 182), motion)
        return
    p = view.p
    height = slot_height(h)
    if view.pub_rack:
        from sk_pub import cabinet
        cabinet(view, height, motion)
        return
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    if view.display_theme == 'pub':
        from sk_pub import surround
        p.drawPixmap(0, 0, surround(height))
    else:
        p.fillRect(Box(0, 0, 1280, h-182), gradient(0, 0, 0, h-182, (0, '#243438'),
                   (.12, '#18292c'), (.9, '#182528'), (1, '#0f1a1d')))
    book = Box(LEFT_EDGE, TOP, WIDTH, height)
    shadow(p, book.adjusted(-4, 0, 4, 8), 11)
    for n in range(4, 0, -1):
        panel(p, book.adjusted(-1.5*n, n, 1.5*n, 2.4*n), '#cbc6b4', 3, '#898674')
    turning = motion and motion.old is not None
    if turning:
        turn_sheet(p, motion.old, motion.new, motion.progress, motion.direction, TOP)
    else:
        p.save()
        p.translate(LEFT_EDGE, TOP)
        print_pages(view, height, motion.extension if motion else 1.)
        p.restore()
    binding(p, height)
    p.restore()


@lru_cache(maxsize=1)
def meter_strips():
    """Prepaint the 18 possible columns once, including the unlit segments."""
    bitmap = QPixmap(18*7, 76)
    bitmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(bitmap)
    try:
        for count in range(18):
            for j in range(17):
                color = '#2c3c3b' if j >= count else MINT if j < 11 else '#ffca68' if j < 14 else LAMP
                painter.fillRect(Box(count*7, 72-j*4.5, 5, 3.2), QColor(color))
    finally:
        painter.end()
    return bitmap


def meter(p, levels, x, y):
    strips = meter_strips()
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    for k, level in enumerate(levels):
        v = round(max(0, min(1, level))*17)
        p.drawPixmap(Box(x+7*k, y-72, 7, 76), strips, Box(v*7, 0, 7, 76))
    p.restore()


def title_offset(elapsed, overflow):
    """Read the start and end for two seconds each, then glide back."""
    speed, rest = 32., 2.
    half = rest + overflow / speed
    phase = elapsed % (2 * half)
    if phase <= half:
        return max(0., (phase-rest) * speed)
    return min(overflow, (2 * half-phase) * speed)


def deck(view, h, status, motion=None):
    if view.display_theme in CONSOLE_THEMES:
        from sk_console import console_deck
        console_deck(view, h, status, motion)
        return
    p = view.p
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    y = h-182
    light = view.skin.accent if view.display_theme == 'pub' else MINT
    if view.display_theme == 'pub':
        finish = gradient(0, y, 0, h, (0, '#987244'), (.018, '#3d3025'), (.06, '#211d19'),
                          (.85, '#110f0d'), (1, '#2e221b'))
    else:
        finish = gradient(0, y, 0, h, (0, '#3d5051'), (.018, '#263639'),
                          (.06, '#19292b'), (.85, '#0c1619'), (1, '#172729'))
    p.fillRect(Box(0, y, 1280, 182), finish)
    for x in (696, 959):
        p.fillRect(Box(x, y+21, 1, 103), QColor('#455456'))
    # Motor well and the spindle. Spin follows the real playback position,
    # including pause and seek, without an always-running animation loop.
    for r, color in [(62, '#475659'), (61, '#081215'), (57, '#28363a'), (55, '#172325'), (10, '#768080'), (6, '#101b1e')]:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(90, y+73), r, r)
    if view.current:
        i, j = view.current
        a = view.albums[i]
        if motion is None or motion.flight is None:
            draw_disc(p, Box(35, y+18, 110, 110), view.cover(a.cover), view.audio.position*.105)
        paused = view.audio.paused
        accent = LAMP if paused else light
        panel(p, Box(173, y+22, 10, 10), accent, 5)
        label(p, Box(192, y+12, 309, 30), 'PAUSED' if paused else 'NOW PLAYING', 15, accent, spacing=1.5)
        label(p, Box(515, y+11, 156, 30), view.code(view.current), 17, GREY, align=RIGHT, mono=True)
        label(p, Box(171, y+37, 500, 36), a.tracks[j].title, 30, WHITE, spacing=-.55)
        credit = a.artist + '   /   ' + a.title if a.has_artist else a.title
        label(p, Box(172, y+73, 499, 27), credit, 19, GREY, False)
        label(p, Box(172, y+100, 79, 28), clock_text(view.audio.position), 17, WHITE, mono=True)
        label(p, Box(590, y+100, 81, 28), clock_text(view.audio.duration), 17, GREY, align=RIGHT, mono=True)
        bar = Box(238, y+111, 367, 6)
        ratio = min(1, max(0, view.audio.position/max(1, view.audio.duration)))
        panel(p, bar, '#485456', 3)
        panel(p, Box(bar.x(), bar.y(), bar.width()*ratio, 6), FIRE, 3)
        panel(p, Box(bar.x()+bar.width()*ratio-5, y+108, 12, 12), WHITE, 6)
        view.hit(Box(20, y+10, 669, 120), 'Pause')
        view.hit(bar.adjusted(0, -9, 0, 9), lambda pos: view.audio.seek(
            int(view.audio.duration*(pos.x()-bar.x())/bar.width())))
    else:
        draw_disc(p, Box(35, y+18, 110, 110))
        label(p, Box(172, y+14, 499, 28), 'READY', 16, light, spacing=2)
        label(p, Box(171, y+44, 500, 39), view.ready_prompt(), 27, WHITE, spacing=-.4)
        label(p, Box(172, y+86, 502, 32), f'{view.album_count}    /    {view.track_count}', 19, GREY, False)
        if not view.queue:
            view.hit(Box(20, y+86, 669, 40), 'Options')
    if not view.show_notice(Box(708, y+16, 240, 112), status):
        meter(p, view.audio.levels, 718, y+111)
    view.hit(Box(696, y+16, 261, 110), 'Pause')
    waiting(view, y, motion, light)
    p.fillRect(Box(26, y+144, 1228, 1), QColor('#3b4747'))
    view.album_controls(Box(60, y+145, 1160, 36))
    p.restore()


def waiting(view, y, motion, light, ink=WHITE, muted=GREY, heading=LAMP):
    """Three rows per page, with one clock for all overflowing titles."""
    p = view.p
    first = motion.queue_start(view.queue) if motion else 0
    count, limit = len(view.queue), view.config['queue_limit']
    end = min(first + UP_NEXT_ROWS, count)
    capacity = f'{count}/{limit}' if count <= limit else f'{count} waiting'
    label(p, Box(986, y+12, 152, 30), 'UP NEXT', 16, heading, spacing=1.7)
    label(p, Box(1143, y+12, 109, 30), capacity, 18, ink, align=RIGHT, mono=True)
    view.hit(Box(960, y+12, 310, 120), 'Track list')
    moving = []
    group = []

    def up_next(box, i, j, size, bold):
        title = view.albums[i].tracks[j].title
        face = _font(size, bold, False, False, 0)
        overflow = QFontMetricsF(face).horizontalAdvance(title) - box.width()
        if motion is None or overflow <= 0:
            label(p, box, title, size, ink, bold)
        else:
            moving.append((box, face, title, overflow))
            group.append((i, j, box.x(), box.y(), title))

    if not view.queue:
        label(p, Box(986, y+49, 268, 38), 'Queue empty', 21, muted, False)
    for n, (i, j) in enumerate(view.queue[first:end]):
        label(p, Box(986, y+45+n*27, 38, 26), f'{first+n+1}.', 16, light, mono=True)
        up_next(Box(1024, y+45+n*27, 231, 26), i, j, 18, False)
    if motion is not None:
        progress = motion.title_progress(tuple(group), max((row[3] for row in moving), default=0))
        for box, face, title, overflow in moving:
            p.save()
            p.setClipRect(box, Qt.ClipOperation.IntersectClip)
            p.setFont(face)
            p.setPen(QColor(ink))
            p.drawText(Box(box.x()-progress*overflow, box.y(), box.width()+overflow+2,
                           box.height()), LEFT, title)
            p.restore()


@dataclass
class DiscDrop:
    song: tuple[int, int]
    slot: int | None  # None lands on the motor, otherwise a waiting position.
    source: Box
    started: float

    @classmethod
    def from_album(cls, view, song, slot=None):
        # Fix the take-off point before the user can turn another page.
        i = song[0]
        if view.display_theme in CONSOLE_THEMES:
            from sk_console import launch_box
            return cls(song, slot, launch_box(view, i), time.monotonic())
        height = slot_height(view.logical_height)
        src = Box()
        if (view.mode == 'grid' or view.pub_rack) and i in view.visible:
            src = art_box(view, height, view.visible.index(i))
        elif view.mode == 'full' and view.focus == i:
            src = art_box(view, height)
        return cls(song, slot, src.translated(LEFT_EDGE, TOP), time.monotonic())

    def landing(self, h, first):
        if self.slot is None:
            return QPointF(90, h-109), 110
        row = self.slot - first
        if 0 <= row < UP_NEXT_ROWS:
            return QPointF(996, h-124 + row*27), 23
        # Another quick pick may have turned the queue to a different group.
        return QPointF(1122, h-155), 23

    def paint(self, view, h, first, now):
        age = max(0., now - self.started)
        p = view.p
        end, diameter = self.landing(h, first)
        queued = self.slot is not None
        # A brief ring settles on the destination. Fade out over the queue
        # number so the song stays readable. The playing disc keeps spinning.
        if age >= DISC_LAND:
            if queued:
                fade = min(1., (age-DISC_LAND)/QUEUE_GLOW)
                p.setBrush(Qt.BrushStyle.NoBrush)
                color = QColor(view.skin.accent if view.display_theme in CONSOLE_THEMES else MINT)
                color.setAlpha(round(230*(1-fade)))
                p.setPen(QPen(color, 2))
                radius = 10 + 9*fade
                p.drawEllipse(end, radius, radius)
            return
        src = self.source
        p.save()
        try:
            if src.isEmpty():
                start = QPointF(-82, h-109)
                size = 118
                u = age/DISC_LAND
            elif view.display_theme in CONSOLE_THEMES:
                # Lift the disc towards the glass, even at the outermost sleeve.
                # Delay its descent until the hub has cleared the centre label.
                rise = 1 - (1 - min(1., age/.21))**3
                size = src.width() * (.38 + .55*rise)
                start = src.center() - QPointF(0, min(16., src.top()*.35)*rise)
                u = max(0., (age-.21)/(DISC_LAND-.21))
            else:
                # Slide out from under the clear lid before dropping to the deck.
                size = src.width()*.96
                out = min(1., age/.24)
                reach = min(size*1.04, 1270-src.center().x()-size/2)
                offset = reach - (reach-size*.34)*(1-out)**2
                start = src.center() + QPointF(offset, 0)
                if out < 1:
                    clip = QPainterPath()
                    clip.addRect(Box(0, 0, 1280, h))
                    clip.addRect(src.adjusted(-2, -2, 2, 2))
                    p.setClipPath(clip)
                u = max(0., (age-.24)/(DISC_LAND-.24))
            t = u*u*(3-2*u)
            lift = math.sin(math.pi*t)
            # The label turns with the CD, the specular highlight stays fixed.
            point = start*(1-t) + end*t + QPointF(48 if queued else 86, -70)*lift
            size = size*(1-t) + diameter*t
            rect = Box(-size/2, -size/2, size, size)
            p.translate(point)
            shadow(p, rect.translated(0, 6*lift), 5 + 7*lift, True)
            p.rotate((-18 if queued else 18)*lift)
            p.scale(1., 1.-.24*lift)
            angle = (t-1)*360 + (0 if queued else view.audio.position*.105)
            artwork = view.cover(view.albums[self.song[0]].cover)
            if view.display_theme in CONSOLE_THEMES:
                from sk_console import platter
                platter(p, view.display_theme, rect, artwork, angle)
            else:
                draw_disc(p, rect, artwork, angle)
        finally:
            p.restore()


class Motion:
    """One page turn, one playing disc and at most one drop per queue slot. Input never waits on paint."""
    def __init__(self, view):
        self.audio = view.audio
        self.timer = QTimer(view)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.setInterval(16)
        self.timer.timeout.connect(view.update)
        self.reset()

    def reset(self):
        self.timer.stop()
        self.audio.stop_page_turn()
        self.grid_cache = None
        self.lights_at = 0.
        self.title_group = ()
        self.title_start = 0.
        self.queue_items = ()
        self.queue_first = 0
        self.queue_change = None
        self.old = self.new = self.playing = None
        self.drops = []
        self.progress = self.extension = 1.
        self.start = self.slide_at = self.now = 0.
        self.target = None

    def queue_due(self):
        return self.queue_change is not None and time.monotonic() >= self.queue_change

    def queue_start(self, queue):
        """Show consecutive groups without moving the user's selection or queue."""
        items = tuple(queue)
        if items != self.queue_items or self.queue_due():
            if items != self.queue_items and self.drops:
                # Show the receiving row for a full five seconds before rotating.
                self.queue_first = self.drops[-1].slot // UP_NEXT_ROWS * UP_NEXT_ROWS
            elif items != self.queue_items or self.queue_first + UP_NEXT_ROWS >= len(items):
                self.queue_first = 0
            else:
                self.queue_first += UP_NEXT_ROWS
            self.queue_items = items
            self.queue_change = time.monotonic() + UP_NEXT_SECONDS if len(items) > UP_NEXT_ROWS else None
            self.title_group = ()
        return self.queue_first

    def title_progress(self, group, longest):
        """All moving rows reach both ends together at the longest row's pace."""
        if not longest:
            self.title_group = ()
            return 0.
        now = time.monotonic()
        if group != self.title_group:
            self.title_group = group
            self.title_start = now
        elapsed = now - self.title_start
        if self.queue_change is not None:
            # Show the beginning for two seconds, then reach the end before
            # the next group replaces these rows. No sideways rewind needed.
            return min(1., max(0., (elapsed - 2.) / min(longest / 32., UP_NEXT_SECONDS - 2.75)))
        return title_offset(elapsed, longest) / longest

    @staticmethod
    def key(view):
        return view.display_theme, view.mode, view.page, view.focus, view.row, page_height(view.display_theme, view.logical_height)

    def before(self, view):
        if view.display_theme not in PAGE_THEMES or view.mode not in ('grid', 'full', 'queue'):
            return None
        if view.mode == 'queue' and len(view.queue) <= view.list_rows:
            return None
        height = page_height(view.display_theme, view.logical_height)
        if self.new and self.target == self.key(view):
            return self.new
        return snapshot(view, height, self.extension)

    def turn(self, view, old, direction, busy):
        if old is None:
            return
        # A held key can repeat faster than the paper can move. Replace the
        # destination without restarting the whole fold on every repeat.
        continuing = busy and direction == self.direction and self.progress < .45 and self.old is not None
        self.new = snapshot(view, old.height(), 1. if view.display_theme in CONSOLE_THEMES else .12)
        if not continuing:
            self.old = old
            self.duration = .34 if busy else .66
            self.start = time.monotonic()
            self.progress = 0.
            if view.config['page_sound'] and view.display_theme not in CONSOLE_THEMES:
                self.audio.page_turn()
        self.direction = direction
        self.target = self.key(view)
        self.slide_at = 0. if view.display_theme in CONSOLE_THEMES else self.start+self.duration
        self.timer.start()

    def slide(self, view):
        if view.display_theme in PAGE_THEMES and view.albums:
            self.old = self.new = None
            self.slide_at = time.monotonic()
            self.timer.start()

    @property
    def flight(self):
        return self.playing.song[0] if self.playing else None

    def load(self, view):
        self.playing = None
        if view.display_theme in PAGE_THEMES and view.current:
            self.playing = DiscDrop.from_album(view, view.current)
            self.timer.start()

    def enqueue(self, view, slot):
        if view.display_theme in PAGE_THEMES:
            self.drops.append(DiscDrop.from_album(view, view.queue[slot], slot))
            self.timer.start()

    def dequeue(self, slot):
        # Track positions explicitly, including repeated requests for one song.
        self.drops = [d for d in self.drops if d.slot != slot]
        for drop in self.drops:
            if drop.slot > slot:
                drop.slot -= 1

    def frame(self, view, now):
        if self.old is not None:
            self.progress = max(0., min(1., (now-self.start)/self.duration))
            if self.target != self.key(view) or self.progress >= 1:
                if self.target != self.key(view):
                    self.slide_at = 0.
                self.old = self.new = None
        self.now = now
        if self.playing and (now-self.playing.started >= DISC_LAND or view.current != self.playing.song):
            self.playing = None
        if self.drops:
            self.drops = [d for d in self.drops if now-d.started < DISC_LAND + QUEUE_GLOW
                          and d.slot < len(view.queue) and view.queue[d.slot] == d.song]
        u = min(1., max(0., (now-self.slide_at)/.41))
        self.extension = .12+.88*(1 + 2.3*(u-1)**3 + 1.3*(u-1)**2)
        if u == 1 and not self.playing and not self.drops and self.old is None:
            self.timer.stop()

    def travel(self, view, h, now):
        if not self.playing and not self.drops:
            return
        view.p.save()
        try:
            view.p.setRenderHint(QPainter.RenderHint.Antialiasing)
            if self.playing:
                self.playing.paint(view, h, self.queue_first, now)
            for drop in self.drops:
                drop.paint(view, h, self.queue_first, now)
        finally:
            view.p.restore()
