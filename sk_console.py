"""Animated cabinets share playback state, key legends, queue paging and disc landings."""
from functools import lru_cache
import math

from PySide6.QtCore import QPointF, QRectF as Box, Qt
from PySide6.QtGui import (QColor, QConicalGradient, QFontMetricsF, QPainter,
                           QPainterPath, QPen, QPixmap, QRadialGradient)

from sk_display import LEFT, MID, RIGHT, clock_text, font
from sk_flipbook import gradient, label, panel, title_offset, waiting

_AA = QPainter.RenderHint.Antialiasing
_SMOOTH = QPainter.RenderHint.SmoothPixmapTransform
_CYAN = '#46f3ff'
_VIOLET = '#bd8bff'
_MINT = '#63e8d2'
_GOLD = '#ffd585'
_SILVER = ((0, '#344048'), (.12, '#edfafa'), (.37, '#8aa0a9'), (.49, '#f7fffb'),
           (.53, '#26323b'), (.84, '#acb4b3'), (.92, '#f8e4c7'), (1, '#423b37'))


def artwork(theme):
    if theme == 'starlight':
        import sk_starlight
        return sk_starlight
    import sk_orbit
    return sk_orbit


def launch_box(view, index):
    # An accepted selection immediately reveals the grid underneath the disc.
    module = artwork(view.display_theme)
    bottom = round(view.logical_height - 182)
    if view.mode in ('grid', 'full') and index in view.visible:
        return module.cover_box(view, bottom, view.visible.index(index))
    return Box()


def page(view, bottom, extension):
    if view.mode == 'queue':
        view.p.fillRect(Box(0, 0, 1280, bottom), QColor(view.skin.background))
        view.list_screen(bottom - 3)
    else:
        artwork(view.display_theme).paint(view, bottom, extension)


def refresh_lights(view, scale, left, top):
    # Invalidate only the lamp strip or orbital glow, at most 11 times per second.
    step = view.audio.position // 96
    if not view.albums or step == view.motion.lights_at:
        return
    view.motion.lights_at = step
    areas = artwork(view.display_theme).ambient_area(round(view.logical_height - 182))
    for area in (areas,) if isinstance(areas, Box) else areas:
        view.update(Box(left + area.x()*scale, top + area.y()*scale,
                        area.width()*scale, area.height()*scale).toAlignedRect())


def _lit_grid(view, bottom, motion, module):
    # Cache one static spread at display resolution so the Pi can animate just
    # the lamps without continuously rescaling four album covers.
    scale = min(1.5, view.transform_values()[0])
    key = view.display_theme, bottom, scale, tuple(view.visible), view.width_album
    if not motion.grid_cache or motion.grid_cache[0] != key:
        image = QPixmap(math.ceil(1280*scale), math.ceil(bottom*scale))
        image.setDevicePixelRatio(scale)
        image.fill(QColor(view.skin.background))
        owner, regions = view.p, view.regions
        view.p, view.regions = QPainter(image), []
        try:
            view.p.setRenderHints(owner.renderHints())
            module.paint(view, bottom, 1.)
            motion.grid_cache = key, image, view.regions
        finally:
            view.p.end()
            view.p, view.regions = owner, regions
    _, image, hits = motion.grid_cache
    view.regions.extend(hits)
    view.p.drawPixmap(0, 0, image)
    module.ambient(view, bottom, view.audio.position / 1000.)


def display(view, bottom, motion):
    p = view.p
    p.save()
    try:
        p.setRenderHint(_AA)
        p.setRenderHint(_SMOOTH)
        module = artwork(view.display_theme)
        if motion and motion.old is not None:
            module.transition(p, motion.old, motion.new, motion.progress, motion.direction)
        elif view.mode == 'grid' and motion and view.current:
            _lit_grid(view, bottom, motion, module)
        else:
            page(view, bottom, motion.extension if motion else 1.)
    finally:
        p.restore()


def _ring(p, x, y, radius, color, width=1.):
    p.setPen(QPen(QColor(color), width))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QPointF(x, y), radius, radius)


@lru_cache(maxsize=1)
def _glass():
    """Dark reflective glass with a stationary prism reflection."""
    image = QPixmap(440, 440)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    try:
        p.setRenderHint(_AA)
        p.translate(220, 220)
        g = QConicalGradient(QPointF(), 14)
        for angle, ink in ((0, '#182458'), (28, '#2968ac'), (49, '#9beeff'),
                           (55, '#7671ed'), (78, '#251c59'), (105, '#08162b'),
                           (154, '#1c3268'), (180, '#182458')):
            for add in (0, 180):
                g.setColorAt((angle + add)/360, QColor(ink))
        p.setBrush(g)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(), 215, 215)
        for r, color, w in ((214, '#a5ebff', 3), (205, '#20265a', 8),
                            (198, '#a5ebff', 2), (175, '#485ee1ff', 2),
                            (145, '#6764defe', 2), (128, '#101027', 8),
                            (124, '#ffffff', 2)):
            _ring(p, 0, 0, r, color, w)
        for i in range(96):
            p.fillRect(Box(-2, -195, 4, 13 if i%4 == 0 else 6), QColor('#abc3feff'))
            p.rotate(3.75)
    finally:
        p.end()
    return image


def platter(p, theme, box, cover, angle):
    if theme == 'starlight':
        from sk_starlight import draw_record
        draw_record(p, box, cover, angle)
        return
    p.save()
    p.setRenderHint(_AA)
    p.drawPixmap(box, _glass(), Box(0, 0, 440, 440))
    p.translate(box.center())
    p.scale(box.width()/440, box.height()/440)
    p.rotate(angle)
    if cover:
        p.save()
        mask = QPainterPath()
        mask.addEllipse(QPointF(), 122, 122)
        p.setClipPath(mask, Qt.ClipOperation.IntersectClip)
        p.drawPixmap(Box(-122, -122, 244, 244), cover, Box(cover.rect()))
        p.restore()
    for start, color, span in ((30, _CYAN, 112), (177, '#f3ebff', 21), (224, _VIOLET, 72)):
        p.setPen(QPen(QColor(color), 12, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        p.drawArc(Box(-159, -159, 318, 318), start*16, span*16)
    p.setPen(QPen(QColor('#c6fbff'), 4))
    p.setBrush(QColor('#081124'))
    p.drawEllipse(QPointF(), 34, 34)
    _ring(p, 0, 0, 19, _CYAN, 5)
    p.restore()


def _dial_point(x, degrees, radius):
    t = math.radians(degrees)
    return QPointF(x + radius*math.sin(t), 104 - radius*math.cos(t))


def _dial(p, x, name):
    rect = Box(x-57, 23, 114, 94)
    panel(p, rect.adjusted(-4, -4, 4, 4), gradient(0, 19, 0, 121, *_SILVER), 10)
    panel(p, rect.adjusted(-2, -2, 2, 2), '#090d11', 8)
    glow = QRadialGradient(x, 65, 78)
    for stop, color in ((0, '#fffadb'), (.57, '#ffe49e'), (.89, '#bd7436'), (1, '#642f18')):
        glow.setColorAt(stop, QColor(color))
    panel(p, rect, glow, 7)
    for i in range(21):
        angle = -39 + 3.9*i
        ink = '#ac2020' if i >= 16 else '#38261a'
        p.setPen(QPen(QColor(ink), 1.9 if i%4 == 0 else 1.1))
        p.drawLine(_dial_point(x, angle, 64), _dial_point(x, angle, 55 if i%4 == 0 else 59))
        if i%4 == 0:
            center = _dial_point(x, angle, 48)
            label(p, Box(center.x()-10, center.y()-6, 20, 12), str(i//2), 10, ink, align=MID)
    label(p, Box(x-45, 69, 90, 22), name, 12, '#583926', align=MID, spacing=1.8)
    panel(p, Box(x-47, 28, 94, 4), '#75ffffe0', 2)


def _needles(p, levels):
    # The decoder supplies 32 frequency bands, not separate stereo channels.
    for x, bands in ((755, levels[:16]), (887, levels[16:])):
        energy = math.sqrt(sum(v*v for v in bands)/max(1, len(bands)))
        point = _dial_point(x, -39 + 78*min(1., 1.35*energy), 67)
        p.setPen(QPen(QColor('#6548301a'), 3))
        p.drawLine(QPointF(x+2, 106), point+QPointF(2, 2))
        p.setPen(QPen(QColor('#9a171b'), 2.1))
        p.drawLine(QPointF(x, 104), point)
        panel(p, Box(x-22, 99, 44, 18), '#291e1b', 8)
        panel(p, Box(x-19, 101, 38, 2), '#856950', 1)


def _spectrum(p, levels):
    # Mirror each of the 32 frequency bands across the centre line.
    colors = gradient(715, 0, 943, 0, (0, _CYAN), (.45, '#6bbdff'),
                      (.75, '#aa80ff'), (1, '#efa0ff'))
    for n, level in enumerate(levels):
        x = 718 + n * 7
        r = 2 + 49 * min(1., max(0., level))
        if r > 4:
            panel(p, Box(x-2, 68-r, 9, 2*r+4), '#28509fff', 4)
        panel(p, Box(x, 70-r, 4.5, r*2), colors, 2)
    for x in range(719, 946, 14):
        p.fillRect(Box(x, 15, 1, 4), QColor('#516699'))
        p.fillRect(Box(x, 121, 1, 4), QColor('#516699'))


@lru_cache(maxsize=4)
def _fascia(vintage, instruments):
    image = QPixmap(2560, 364)
    image.setDevicePixelRatio(2.)
    p = QPainter(image)
    try:
        p.setRenderHint(_AA)
        if vintage:
            p.fillRect(Box(0, 0, 1280, 182), gradient(0, 0, 0, 182, (0, '#67121a'),
                       (.08, '#c62634'), (.6, '#710814'), (.8, '#3e080f'), (1, '#190b12')))
            panel(p, Box(12, 4, 1256, 134), gradient(0, 4, 0, 138, *_SILVER), 22)
            panel(p, Box(16, 8, 1248, 126), gradient(0, 8, 0, 134, (0, '#090f11'),
                  (.5, '#152a2a'), (1, '#102021')), 18, '#05060a')
            p.fillRect(Box(0, 140, 1280, 5), gradient(0, 140, 0, 145, *_SILVER))
            if instruments:
                _dial(p, 755, 'BASS')
                _dial(p, 887, 'TREBLE')
            for rad, color, width in ((59, '#92acaa', 2), (55, '#000507', 8)):
                _ring(p, 90, 73, rad, color, width)
        else:
            p.fillRect(Box(0, 0, 1280, 182), gradient(0, 0, 0, 182, (0, '#132345'),
                       (.12, '#0e182f'), (.73, '#070c20'), (1, '#09112a')))
            edge = gradient(0, 0, 1280, 0, (0, _CYAN), (.55, '#597beb'), (1, _VIOLET))
            p.fillRect(Box(0, 0, 1280, 2), edge)
            for x in (692, 964):
                p.fillRect(Box(x, 17, 1, 107), QColor('#334269'))
                p.fillRect(Box(x, 17, 2, 16), QColor(_CYAN if x < 700 else _VIOLET))
            for radius, ink, width in ((60, '#2f457c', 1), (57, '#1a2d53', 3)):
                _ring(p, 90, 73, radius, ink, width)
            p.fillRect(Box(24, 142, 1232, 1), QColor('#35456a'))
    finally:
        p.end()
    return image


def _song(p, area, title, position, color):
    face = font(29, True, False)
    overflow = QFontMetricsF(face).horizontalAdvance(title) - area.width()
    shift = title_offset(position / 1000, overflow) if overflow > 0 else 0
    p.save()
    p.setClipRect(area, Qt.ClipOperation.IntersectClip)
    p.setFont(face)
    p.setPen(QColor(color))
    p.drawText(Box(area.x()-shift, area.y(), area.width()+max(0, overflow)+2,
                   area.height()), LEFT, title)
    p.restore()


def console_deck(view, h, status, motion):
    p, skin = view.p, view.skin
    vintage = view.display_theme == 'starlight'
    light = _MINT if vintage else _CYAN
    heading = _GOLD if vintage else _VIOLET
    y = h - 182
    p.save()
    p.setRenderHint(_AA)
    p.translate(0, y)
    p.drawPixmap(0, 0, _fascia(vintage, not status))
    current = view.current
    if not motion or motion.flight is None:
        art = view.cover(view.albums[current[0]].cover) if current else None
        platter(p, view.display_theme, Box(35, 18, 110, 110), art,
                view.audio.position*.105 if current else 0)
    if current:
        i, j = current
        album = view.albums[i]
        paused = view.audio.paused
        panel(p, Box(171, 23, 9, 9), heading if paused else light, 5)
        label(p, Box(189, 13, 324, 29), 'PAUSED' if paused else 'NOW PLAYING', 16,
              heading if paused else light, spacing=1.7)
        label(p, Box(518, 13, 151, 29), view.code(current), 17, skin.muted, align=RIGHT, mono=True)
        _song(p, Box(170, 38, 498, 34), album.tracks[j].title, view.audio.position, skin.text)
        details = album.artist + '   /   ' + album.title if album.has_artist else album.title
        label(p, Box(171, 72, 498, 27), details, 18, skin.muted, False)
        label(p, Box(171, 98, 70, 28), clock_text(view.audio.position), 17, skin.text, mono=True)
        label(p, Box(595, 98, 74, 28), clock_text(view.audio.duration), 17,
              skin.muted, align=RIGHT, mono=True)
        bar = Box(238, 109, 363, 5)
        ratio = min(1, max(0, view.audio.position/max(1, view.audio.duration)))
        panel(p, bar, '#41505c', 2)
        length = bar.width()*ratio
        panel(p, Box(bar.x(), 109, length, 5), light, 2)
        panel(p, Box(bar.x()+length-5, 106, 11, 11), skin.text, 6)
        view.hit(Box(20, y+10, 659, 120), 'Pause')
        view.hit(bar.translated(0, y).adjusted(0, -9, 0, 9), lambda pos: view.audio.seek(
            int(view.audio.duration*(pos.x()-bar.x())/bar.width())))
    else:
        label(p, Box(171, 15, 490, 28), 'READY', 16, light, spacing=2)
        view.text(Box(170, 43, 500, 40), view.ready_prompt(), 28, True)
        label(p, Box(171, 86, 500, 30), f'{view.album_count}    /    {view.track_count}',
              19, skin.muted, False)
        view.hit(Box(20, y+86, 659, 40), 'Options')
    if not view.show_notice(Box(695, 15, 252, 111), status):
        (_needles if vintage else _spectrum)(p, view.audio.levels)
    p.restore()
    p.save()
    p.setRenderHint(_AA)
    view.hit(Box(692, y+16, 269, 110), 'Pause')
    waiting(view, y, motion, light, skin.text, skin.muted, heading)
    view.album_controls(Box(60, y+145, 1160, 36))
    p.restore()
