"""Starlight, a lacquered 1950s record selector with a rolling title drum."""
from functools import lru_cache
import math

from PySide6.QtCore import QPointF, QRectF as Box, Qt
from PySide6.QtGui import (QColor, QConicalGradient, QFontMetricsF, QPainter,
                           QPainterPath, QPen, QPixmap, QRadialGradient)

from sk_display import LEFT, MID, font
from sk_flipbook import gradient, panel

_METAL = ((0, '#36474d'), (.10, '#9babb3'), (.32, '#f3ffff'), (.44, '#97adba'),
          (.48, '#d2e4ed'), (.51, '#222b35'), (.66, '#576068'), (.85, '#e9dcca'),
          (1, '#594e48'))
_INK = '#162e30'
_CREAM = '#fff6d8'
_RED = '#9f1822'
_AA = QPainter.RenderHint.Antialiasing


def _edge(p, rect, width=6, vertical=False):
    x, y = rect.x(), rect.y()
    # Thin return on the underside of the folded metal.
    end = (x + width, y) if vertical else (x, y + width)
    p.fillRect(rect, gradient(x, y, *end, *_METAL))


def _disc(p, center, radius, fill, outline=None, width=1):
    p.setPen(QPen(QColor(outline), width) if outline else Qt.PenStyle.NoPen)
    p.setBrush(QColor(fill) if isinstance(fill, str) else fill)
    p.drawEllipse(center, radius, radius)


def _star(p, x, y, r, color):
    path = QPainterPath()
    path.moveTo(x, y-r)
    for u, v in ((.20, -.2), (.78, 0), (.2, .2), (0, 1), (-.2, .2), (-.78, 0), (-.2, -.2)):
        path.lineTo(x+r*u, y+r*v)
    path.closeSubpath()
    p.fillPath(path, QColor(color))


@lru_cache(maxsize=1)
def _platter():
    """Groove spacing, reflected ceiling lights and the run-out at the centre."""
    image = QPixmap(640, 640)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    try:
        p.setRenderHint(_AA)
        c = QPointF(320, 320)
        _disc(p, c, 319, '#0a090c', '#52565e')
        light = QConicalGradient(c, 12)
        for phase in (0., .5):
            for pos, color in ((0, '#080708'), (.07, '#1d1a1c'), (.12, '#4d5057'),
                               (.16, '#101215'), (.22, '#030405'), (.31, '#181921'),
                               (.342, '#3b3c45'), (.37, '#242531'), (.43, '#060609')):
                light.setColorAt(pos+phase, QColor(color))
        _disc(p, c, 310, light, '#626266', 1.5)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for radius in range(129, 310, 2):
            p.setPen(QPen(QColor(0, 0, 0, 126 if radius % 26 < 6 else 65), 1.2))
            p.drawEllipse(c, radius, radius)
        _disc(p, c, 125, '#0a0a0c', '#414348')
        _disc(p, c, 114, '#151419', '#373636')
    finally:
        p.end()
    return image


def draw_record(p, box, cover=None, angle=0.):
    """Keep the record's specular highlights fixed while its label spins."""
    p.save()
    p.setRenderHint(_AA)
    plate = _platter()
    p.drawPixmap(box, plate, Box(plate.rect()))
    p.translate(box.center())
    p.rotate(angle)
    p.scale(box.width()/640, box.height()/640)
    c = QPointF()
    _disc(p, c, 106, '#ad1922', '#d79343', 2)
    if cover and not cover.isNull():
        p.save()
        path = QPainterPath()
        path.addEllipse(c, 94, 94)
        p.setClipPath(path, Qt.ClipOperation.IntersectClip)
        side = min(cover.width(), cover.height())
        src = Box((cover.width()-side)/2, (cover.height()-side)/2, side, side)
        p.drawPixmap(Box(-94, -94, 188, 188), cover, src)
        p.restore()
    else:
        _disc(p, c, 95, '#8e1121', '#ffe7a3', 3)
        for dx, dy, r in ((-6, -54, 30), (-42, -44, 13), (33, -55, 17)):
            _star(p, dx, dy, r, _CREAM)
        _disc(p, QPointF(0, 54), 9, _CREAM)
    _disc(p, c, 13, '#040608', '#ffe3a4', 3)
    p.setPen(QPen(QColor('#fff0b5'), 4))
    p.drawArc(Box(-101, -101, 202, 202), 20*16, 64*16)
    p.restore()


def _lamp(p, x, y, hot=False):
    c = QPointF(x, y)
    _disc(p, c, 6.5, '#371108', '#ff9864')
    halo = QRadialGradient(c, 22)
    halo.setColorAt(0, QColor('#fff260'))
    halo.setColorAt(.34, QColor('#ffffb446' if hot else '#79ff7b16'))
    halo.setColorAt(1, QColor('#00ff6100'))
    _disc(p, c, 22, halo)
    _disc(p, c, 5.8 if hot else 4.2, '#ffffec' if hot else '#ffe39b', '#ffcd6c')


def _ornament(p, y):
    """A cast wing flanking an enamel medallion."""
    p.save()
    p.translate(640, y)
    for direction in (1, -1):
        p.scale(direction, 1)
        for i, reach in enumerate((190, 146, 98)):
            top = -11 + 9*i
            path = QPainterPath(QPointF(20, top))
            path.lineTo(reach, top)
            path.lineTo(reach-24, top+5)
            path.lineTo(20, top+8)
            path.closeSubpath()
            p.fillPath(path, gradient(0, top, 0, top+8, *_METAL))
    _disc(p, QPointF(), 27, gradient(0, -27, 0, 27, *_METAL), '#431011', 1)
    _disc(p, QPointF(), 22, '#114744', '#38201c')
    _disc(p, QPointF(), 20, gradient(0, -20, 0, 20, (0, '#36c3ae'), (.52, '#105756'),
                                     (1, '#082c36')), '#65efd5')
    _star(p, 0, 0, 19, '#fff7ce')
    p.restore()


@lru_cache(maxsize=3)
def _cabinet(bottom):
    """Cache fixed metalwork, grille cloth, pinstriping and lamps separately from titles."""
    height = bottom - 92
    image = QPixmap(1280, bottom)
    p = QPainter(image)
    try:
        p.setRenderHint(_AA)
        p.fillRect(image.rect(), gradient(0, 0, 0, bottom,
                   (0, '#30030a'), (.008, '#d75346'), (.02, '#9a0a18'), (.05, '#c21c21'),
                   (.12, '#5e0713'), (.53, '#ae151d'), (.85, '#7b0714'), (.94, '#f24532'),
                   (.97, '#af0f1d'), (1, '#320510')))
        for side in (1, -1):
            p.save()
            if side < 0:
                p.translate(1280, 0)
                p.scale(-1, 1)
            for x, y, w in ((0, 0, 8), (15, 76, 4), (22, 76, 2)):
                _edge(p, Box(x, y, w, bottom-2*y), w, True)
            for x in range(62, 451, 25):
                _lamp(p, x, 28)
            for y in (13, 41):
                panel(p, Box(40, y, 428, 1.3), '#ec9d64')
            p.restore()
        inner = Box(44, 57, 1192, height)
        panel(p, inner.adjusted(-14, -9, 14, 13), '#35030b', 26)
        panel(p, inner.adjusted(-11, -7, 11, 10), gradient(0, 46, 0, bottom-31, *_METAL), 22)
        panel(p, inner.adjusted(-6, -4, 6, 4), '#062a2d', 18, '#6dfdde')
        panel(p, inner.adjusted(-4, -2, 4, 2), '#205e54', 16, '#77fce0')
        # Curved glass and a woven rayon grille behind the sleeves.
        p.save()
        aperture = QPainterPath()
        aperture.addRoundedRect(inner, 14, 14)
        p.setClipPath(aperture)
        p.fillRect(inner, gradient(0, 57, 0, bottom-35, (0, '#031213'), (.14, '#163e3c'),
                   (.55, '#0d2425'), (.91, '#061514'), (1, '#103735')))
        for sign in (1, -1):
            p.setPen(QPen(QColor('#1220d7bb'), 1))
            for x in range(-710, 1920, 12):
                p.drawLine(QPointF(x, 56), QPointF(x+height*.52*sign, bottom-35))
        p.restore()
        _ornament(p, 28)
        for width in (1080, 980, 880):
            y = bottom-19 + (1120-width)/22
            _edge(p, Box(640-width/2, y, width, 3.5), 3.5)
        for x in (77, 1203):
            _star(p, x, bottom-14, 10, '#fff5db')
    finally:
        p.end()
    return image


def ambient_area(bottom):
    return Box(38, 6, 1204, 43)


def ambient(view, bottom, phase):
    """Two waves of light travel outwards from the enamel badge."""
    p = view.p
    p.save()
    p.setRenderHint(_AA)
    for k in range(16):
        intensity = .5+.5*math.cos(math.tau*(phase*.48-k/8))
        if intensity > .25:
            p.setOpacity(intensity**2)
            for x in (437-25*k, 843+25*k):
                _lamp(p, x, 28, True)
    p.restore()


def _layout(view, bottom, slot):
    """Scale the jacket, title card and number plate together for the cabinet CRT."""
    full = slot is None
    count = len(view.visible)
    width = 552 if full else min(520, 1176/count)
    cx = 340 if full else 640 + (slot+.5-count/2)*width
    h = bottom-92
    caption = min(120, .19*h)
    dial = min(82, .135*h)
    pocket = h-caption-dial-36
    size = min(width-40, pocket-(14 if full else 46), 405 if full else 448)
    rise = min(size*.8, pocket-size-14)
    if full:
        # Pull the record out sideways as the sleeve opens.
        rise = 0.
    y = 57 + (pocket-size+rise)*.5 + 13
    offset = min(size*.22, (width-size)*.46) if full else 0.
    jacket = Box(cx-size/2-offset, y, size, size)
    title = Box(cx-width/2+10, bottom-47-dial-caption, width-20, caption)
    number = Box(cx-78, bottom-44-dial, 156, dial)
    return jacket, title, number, rise


def cover_box(view, bottom, slot=None):
    return _layout(view, bottom, slot)[0]


def _fit(view, box, value, size, color, align=MID, *, bold=True, mono=False):
    """Keep long names together on one line when the lettering can be condensed."""
    def advance(pixels):
        return max(1., QFontMetricsF(font(pixels, bold, mono)).horizontalAdvance(value))

    available = box.width()-2
    width = advance(size)
    if width*.76 > available and size > 18:
        size = max(18, int(size*available/(width*.76)))
        width = advance(size)
    stretch = min(1., max(.67, available/width))
    view.p.save()
    view.p.translate(box.left(), 0)
    view.p.scale(stretch, 1)
    view.p.translate(-box.left(), 0)
    view.text(Box(box.x(), box.y(), box.width()/stretch, box.height()), value,
              size, bold, align, color, mono)
    view.p.restore()


def _title_card(view, album, rect):
    p = view.p
    x, y, w, h = rect.getRect()
    panel(p, rect, gradient(0, y, 0, y+h, *_METAL), 7, '#000000')
    sheet = rect.adjusted(4, 4, -4, -4)
    panel(p, sheet, gradient(x, y, x, y+h, (0, '#a5864c'), (.12, '#f4dab0'),
          (.33, '#fff5d2'), (.67, '#fff9dd'), (.93, '#ebc791'), (1, '#b88050')), 5, '#332622')
    name, detail = album.caption
    top = Box(x+12, y+6, w-24, h*.5-6 if detail else h-12)
    _fit(view, top, name, min(32, round(h*.34)), _RED)
    if detail:
        p.fillRect(Box(x+13, y+h*.5, w-26, 1), QColor('#c7a46e'))
        sub = Box(x+12, top.bottom()+1, w-24, h*.5-7)
        _fit(view, sub, detail, min(26, round(h*.285)), _INK)


def _plate(view, code, rect):
    p = view.p
    x, y, w, h = rect.getRect()
    for side in (-1, 1):
        cx = rect.center().x()+side*(w/2+21)
        _star(p, cx, y+h/2, h*.23, '#ffdf99')
        for offset in (-6, 0, 6):
            reach = 24 if offset == 0 else 15
            p.fillRect(Box(cx+14 if side>0 else cx-14-reach, y+h/2+offset, reach, 1.5),
                       QColor('#a1c7af'))
    panel(p, rect.adjusted(1, 4, -1, -4), gradient(0, y+4, 0, y+h-4, *_METAL), h*.31, '#081210')
    panel(p, rect.adjusted(5, 8, -5, -8), gradient(0, y+8, 0, y+h-8,
          (0, '#0a0f0e'), (.34, '#36211a'), (1, '#170e10')), h*.25, '#36271a')
    glow = QRadialGradient(rect.center(), 76)
    glow.setColorAt(0, QColor('#88bc4914'))
    glow.setColorAt(1, QColor('#00c27820'))
    panel(p, rect.adjusted(6, 9, -6, -9), glow, h*.23)
    _fit(view, rect.adjusted(16, 0, -16, 0), code, round(h*.69), '#ffe7a2', mono=True)


def _blank_sleeve(p, art, index):
    """A two-colour paper sleeve for records with no supplied artwork."""
    inks = ('#982538', '#0c6563', '#234165', '#ae4420')
    color = inks[index % len(inks)]
    p.save()
    p.setClipRect(art, Qt.ClipOperation.IntersectClip)
    p.fillRect(art, QColor('#f7e3b9'))
    p.translate(art.center())
    p.scale(art.width() / 256, art.height() / 256)
    p.rotate(28 if index % 2 else -28)
    p.fillRect(Box(-196, -47, 392, 94), QColor(color))
    for sign in (1, -1):
        for line in range(4):
            p.fillRect(Box(-196, sign*(56+7*line)-1, 392, 3), QColor(color))
        _star(p, 108*sign, 0, 29, _CREAM)
        _star(p, -81*sign, 110*sign, 21, color)
        _star(p, -55*sign, 96*sign, 8, color)
    _disc(p, QPointF(), 84, color, _CREAM, 5)
    _disc(p, QPointF(), 68, _CREAM, _CREAM)
    p.restore()
    inset = art.width()*.255
    draw_record(p, art.adjusted(inset, inset, -inset, -inset))


def _pocket(view, bottom, slot, extension):
    p = view.p
    full = slot is None
    index = view.focus if full else view.visible[slot]
    album = view.albums[index]
    art, title, plate, rise = _layout(view, bottom, slot)
    if full or rise > 7:
        record = art.adjusted(3, 3, -3, -3)
        if full:
            record.translate((title.center().x()-art.center().x())*2*extension, 0)
        else:
            record.translate(0, -rise*extension)
        draw_record(p, record, angle=70*(extension-1))
    panel(p, art.adjusted(-6, -6, 6, 8).translated(0, 4), '#8a000000')
    panel(p, art.adjusted(-4, -4, 4, 4), '#242429', 2, '#74756e')
    cover = view.cover(album.cover)
    if cover:
        p.drawPixmap(art, cover, Box(cover.rect()))
    else:
        _blank_sleeve(p, art, index)
    p.fillRect(art, gradient(art.left(), art.top(), art.right(), art.bottom(),
               (0, '#36fff7df'), (.34, '#0dfffef1'), (.35, '#01ffffff'), (1, '#19120408')))
    for side in (art.left(), art.right()):
        cap = Box(side-5, art.bottom()-34, 10, 36)
        panel(p, cap, gradient(side-5, 0, side+5, 0, *_METAL), 2, '#081714')
    shelf = Box(title.left()+4, art.bottom()+5, title.width()-8, 8)
    panel(p, shelf, gradient(0, shelf.top(), 0, shelf.bottom(), *_METAL), 2, '#141517')
    space = title.top()-shelf.bottom()
    if space > 24:
        x = title.center().x()
        y = shelf.bottom()+space*.5
        _star(p, x, y, min(21, space*.36), '#ffda8b')
        for d in (1, -1):
            for inset in (0, 1, 2):
                limit = (title.width()*.42-18)*(1.-inset*.23)
                x0 = x+18 if d>0 else x-18-limit
                _edge(p, Box(x0, y-6+inset*5, limit, 3), 3)
    _title_card(view, album, title)
    _plate(view, view.number(index), plate)
    if full:
        view.hit(art, 'Back')
    else:
        view.hit(Box(title.x(), 64, title.width(), bottom-108), lambda _, i=index: view.full(i))


def _strips(view, bottom):
    p = view.p
    index = view.focus
    tracks = view.albums[index].tracks
    x, y, w = 645, 94, 569
    panel(p, Box(x-6, 63, w+12, bottom-105), '#30151b', 7, '#946f4e')
    panel(p, Box(x-4, 65, w+8, 27), gradient(0, 65, 0, 92, (0, '#b03121'),
          (.4, '#891220'), (1, '#4d0f1c')), 5)
    view.text(Box(x+9, 62, 320, 32), 'Track listing', 22, True, LEFT, _CREAM)
    view.selection_display(Box(x+w-110, 62, 104, 32), 24, '#ffdb80')
    height = bottom-y-51
    rows = max(1, round(height / 34))
    step = height / rows
    start, end, shift = view.track_scroll.rows(len(tracks), rows, step, view.row)
    selected = view.entered_track()
    margin = max(58, view.width_track(index)*16+10)
    p.save()
    p.setClipRect(Box(x, y, w, height), Qt.ClipOperation.IntersectClip)
    for j in range(start, start+rows+bool(shift)):
        top = y+(j-start)*step-shift
        rect = Box(x, top, w, step-2.5)
        active = j == selected
        fill = '#65f2d7' if active else gradient(x, top, x, top+step, (0, '#b69a69'),
                (.13, '#ffeec6'), (.55, '#fff9dc'), (.91, '#f9e2bb'), (1, '#b39565'))
        panel(p, rect, fill, 3)
        p.fillRect(Box(x+margin, top+2, 1, step-6), QColor('#b59970'))
        if j >= end:
            continue
        view.text(Box(x, top, margin, step-2), str(j+1).zfill(view.width_track(index)),
                  22, True, MID, _RED, mono=True)
        _fit(view, Box(x+margin+12, top, w-margin-22, step-2), tracks[j].title,
             21, _RED if view.current == (index, j) else _INK, LEFT)
    p.restore()


def paint(view, bottom, extension):
    p = view.p
    p.save()
    p.setRenderHint(_AA)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.drawPixmap(0, 0, _cabinet(round(bottom)))
    if view.mode == 'full':
        _pocket(view, bottom, None, extension)
        _strips(view, bottom)
    else:
        for slot in range(len(view.visible)):
            _pocket(view, bottom, slot, extension)
    p.restore()


def transition(p, old, new, progress, direction):
    """Roll adjoining banks of sleeves over a horizontal shaft behind the glass."""
    bottom = old.height()
    p.drawPixmap(0, 0, old if progress < .5 else new)
    if not 0 < progress < 1:
        return
    p.save()
    aperture = QPainterPath()
    aperture.addRoundedRect(Box(44, 57, 1192, bottom-92), 14, 14)
    p.setClipPath(aperture, Qt.ClipOperation.IntersectClip)
    h = bottom-92
    t = (.5-.5*math.cos(math.pi*progress))*direction
    # On a half-hidden cylinder, equal lengths of film occupy fewer pixels
    # near the top and bottom of the window than they do at its centre.
    def surface(u):
        return (math.asin(1.8*u-.9)/math.asin(.9)+1)*.5

    def screen(angle):
        return 57 + h*(.5+math.sin((angle-.5)*2*math.asin(.9))/1.8)

    bands = 36
    for picture, offset in ((old, -t), (new, direction-t)):
        for k in range(bands):
            a = screen(surface(k/bands) + offset)
            b = screen(surface((k+1)/bands) + offset)
            if b <= a or b < 57 or a > bottom-35:
                continue
            src = Box(44, 57+h*k/bands, 1192, h/bands)
            p.drawPixmap(Box(44, a-.4, 1192, b-a+.8), picture, src)
    p.setOpacity(math.sin(math.pi*progress))
    p.fillRect(Box(44, 57, 1192, h), gradient(0, 57, 0, bottom-35, (0, '#d9000000'),
               (.26, '#11000000'), (.39, '#35fff5cf'), (.57, '#00ffffff'), (1, '#d2000000')))
    axis = screen(1-t if direction == 1 else -t)
    _edge(p, Box(44, axis-5, 1192, 10), 10)
    p.restore()
