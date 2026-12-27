"""Orbit • four illuminated record bays suspended above a ringed planet."""
from functools import lru_cache
import math
import random

from PySide6.QtCore import QPointF as Point, QRectF as Box, Qt
from PySide6.QtGui import (QColor, QFontMetricsF, QPainter, QPainterPath, QPen,
                           QPixmap, QRadialGradient)

from sk_display import LEFT, MID, RIGHT, font
from sk_flipbook import gradient

CYAN, VIOLET = '#46f3ff', '#cf91ff'
WHITE, PALE = '#f5fbff', '#bfd4f5'
AA = QPainter.RenderHint.Antialiasing


def _glow(p, x, y, radius, color):
    c = QColor(color)
    light = QRadialGradient(x, y, radius)
    for t, power in ((0, 1), (.24, .53), (.56, .15), (1, 0)):
        alpha = QColor(c)
        alpha.setAlphaF(c.alphaF() * power)
        light.setColorAt(t, alpha)
    p.fillRect(Box(x-radius, y-radius, 2*radius, 2*radius), light)


def _flare(p, x, y, radius):
    _glow(p, x, y, radius, '#d178caff')
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor('#eeffffff'))
    p.drawEllipse(Point(x, y), radius*.12, radius*.12)
    for width, height in ((radius*1.9, radius*.046), (radius*.036, radius*.75)):
        p.drawEllipse(Point(x, y), width, height)


def _planet(p):
    """Draw the atmosphere, back and front halves of the rings in depth order."""
    _glow(p, 0, 0, 230, '#f07e5cfe')
    rim = QRadialGradient(0, 0, 165)
    for t, c in ((0, '#090934'), (.573, '#171950'), (.598, '#7779fc'),
                 (.61, '#ffffff'), (.623, '#89c9ff'), (.68, '#9b365fed'), (1, '#002111ae')):
        rim.setColorAt(t, QColor(c))
    p.fillRect(Box(-165, -165, 330, 330), rim)
    p.rotate(-20)
    rings = gradient(-195, 0, 195, 0, (0, '#a556a9ff'), (.19, '#edabfaff'),
                     (.46, '#a79494ff'), (.81, '#ffefc9ff'), (1, '#9eae6cff'))
    for front in (False, True):
        if front:
            p.setPen(Qt.PenStyle.NoPen)
            ball = QRadialGradient(-14, 16, 126)
            for t, c in ((0, '#02041a'), (.52, '#080920'), (.76, '#0c1446'),
                         (.86, '#283e91'), (.94, '#588ce3'), (1, '#99b8ff')):
                ball.setColorAt(t, QColor(c))
            p.setBrush(ball)
            p.drawEllipse(Point(), 100, 100)
            # Latitude bands on the day side, with a softer falloff into night.
            p.save()
            surface = QPainterPath()
            surface.addEllipse(Point(), 99, 99)
            p.setClipPath(surface, Qt.ClipOperation.IntersectClip)
            haze = gradient(0, -100, 0, 38, (0, '#4252cbff'), (.4, '#2084a1fc'), (1, '#00ac95ff'))
            rng = random.Random(51)
            for i in range(-94, 45, 3):
                p.setPen(QPen(haze, rng.uniform(.25, 2)))
                p.drawArc(Box(-126, i-28, 252, 56), 0, -180*16)
            p.restore()
        p.setBrush(Qt.BrushStyle.NoBrush)
        for radius, weight in ((123, .7), (134, 1), (142, 2), (150, 5),
                               (160, 1), (169, .7), (185, 1)):
            p.setPen(QPen(rings, weight))
            p.drawArc(Box(-radius, -.175*radius, 2*radius, .35*radius),
                      0, (-1 if front else 1)*180*16)
    p.rotate(20)
    _flare(p, -41, -92, 26)
    # Fine range markings suspended outside the atmosphere.
    p.setPen(QPen(QColor('#75b6dfff'), 1.2))
    for i in range(-9, 10):
        p.save()
        p.rotate(i*3)
        for sign in (-1, 1):
            p.drawLine(Point(0, 130*sign), Point(0, (137 if i % 5 == 0 else 133)*sign))
        p.restore()


def _scale(h):
    return min(1.22, h/617)


@lru_cache(maxsize=2)
def _sky(h, opened):
    """Cache the starfield at the player's logical resolution, independent of albums."""
    image = QPixmap(1280, h)
    image.fill(QColor('#040617'))
    p = QPainter(image)
    try:
        p.setRenderHint(AA)
        x, y = (310, h*.42) if opened else (640, h/2)
        _glow(p, x-310, y*1.4, 590, '#dc0447a4')
        _glow(p, x+320, y*.65, 590, '#d25720a2')
        rng = random.Random(41)
        # Soft banks of dust and stars follow the planet's orbital plane.
        for _ in range(175):
            dx = rng.uniform(-690, 690)
            dy = rng.gauss(-.36*dx, 62)
            _glow(p, x+dx, y+dy, rng.uniform(22, 104), rng.choice(
                ('#174ea7ff', '#18030023', '#27320c92', '#2d04081f', '#19ca6eff')))
        for _ in range(1150):
            dx = rng.uniform(-790, 1050) if opened else rng.uniform(-645, 645)
            dy = rng.uniform(-h, h) if rng.random() < .64 else rng.gauss(-.36*dx, 40)
            r = rng.uniform(.6, 1.8)
            p.fillRect(Box(x+dx, y+dy, r, r), QColor(210, 225, 255, rng.randint(40, 205)))
        for _ in range(23):
            _flare(p, rng.uniform(0, 1280), rng.uniform(0, h), rng.uniform(2.5, 9))
        p.translate(x, y)
        scale = _scale(h) if not opened else min(2.92, h/235)
        p.scale(scale, scale)
        _planet(p)
    finally:
        p.end()
    return image


def _shape(rect, cut):
    x, y, w, h = rect.getRect()
    path = QPainterPath()
    path.moveTo(x+cut, y)
    for u, v in ((w, 0), (w, h-cut), (w-cut, h), (0, h), (0, cut)):
        path.lineTo(x+u, y+v)
    path.closeSubpath()
    return path


# A set of single-stroke numerals with a shared 20 × 30 drawing grid.
_DIGITS = (
    '5,0 15,0 20,5 20,25 15,30 5,30 0,25 0,5 5,0 10,0',
    '2,8 11,0 11,30',
    '0,3 3,0 16,0 20,4 20,10 16,14 4,16 0,20 0,30 20,30',
    '0,0 16,0 20,4 20,11 16,15 6,15 16,15 20,19 20,26 16,30 0,30',
    '16,30 16,0 12,0 0,14 0,20 21,20',
    '20,0 0,0 0,14 16,14 20,18 20,26 16,30 0,30',
    '18,0 6,0 0,6 0,26 4,30 16,30 20,26 20,18 16,14 0,14',
    '0,0 20,0 20,5 6,30',
    '4,15 0,11 0,4 4,0 16,0 20,4 20,11 16,15 4,15 0,19 0,26 4,30 16,30 20,26 20,19 16,15',
    '1,30 14,30 20,24 20,4 16,0 4,0 0,4 0,12 4,16 20,16',
)


@lru_cache(maxsize=32)
def _code_path(text):
    path = QPainterPath()
    for pos, digit in enumerate(text):
        for j, pair in enumerate(_DIGITS[int(digit)].split()):
            x, y = map(int, pair.split(','))
            (path.lineTo if j else path.moveTo)(pos*31+x, y)
    return path


def number(p, box, text, color):
    code = _code_path(text)
    scale = min(box.height()/35, box.width()/(31*len(text)-6))
    p.save()
    p.translate(box.center())
    p.scale(scale, scale)
    p.translate(-code.boundingRect().center())
    for thickness, tint in ((13, '#13'+color[1:]), (8, '#35'+color[1:]), (4.25, color)):
        p.strokePath(code, QPen(QColor(tint), thickness))
    p.restore()


def _bay(bottom, count, slot):
    # Read down one column, then the next. The last unpaired sleeve centres vertically.
    if count == 1:
        return Box(20, 12, 1240, bottom-24), False
    right = slot >= (count+1)//2
    paired = count == 4 or (count == 3 and not right)
    h = (bottom-24)/2 if paired else bottom-24
    y = 12 + h * (slot % 2 if paired else 0)
    return Box(740 if right else 20, y, 520, h), right


def cover_box(view, bottom, slot=None):
    if slot is None:
        side = min(400, bottom-188)
        return Box(310-side/2, (bottom-116-side)/2, side, side)
    bay, right = _bay(bottom, len(view.visible), slot)
    if len(view.visible) == 1:
        side = min(bottom-130, 428)
        return Box(267-side/2, (bottom-side)/2, side, side)
    if bay.height() > bottom/2:
        side = min(bay.height()-221, 340)
        return Box(bay.center().x()-side/2, bay.center().y()-(side+140)/2, side, side)
    side = min(252, bay.height()-56)
    return Box(bay.right()-side-20 if right else bay.x()+20, bay.center().y()-side/2, side, side)


def _sleeve(view, index, box, color):
    p = view.p
    frame = box.adjusted(-9, -9, 9, 9)
    border = _shape(frame, 7)
    p.fillPath(border, gradient(frame.x(), frame.y(), frame.right(), frame.bottom(),
                               (0, '#394b76'), (.4, '#0d172b'), (.74, '#040619'), (1, '#2a3356')))
    p.strokePath(border, QPen(QColor('#a87daade'), 1.3))
    p.fillRect(box.adjusted(-2, -2, 2, 2), QColor('#01030b'))
    p.save()
    view.sleeve(index, box)
    p.restore()
    for sign in (-1, 1):
        p.setPen(QPen(QColor('#9c8cb3df'), 1))
        x = frame.center().x()+sign*(frame.width()/2-4)
        for i in range(-5, 6):
            y = frame.center().y() + 4*i
            p.drawLine(Point(x, y), Point(x+sign*(2 if i%5 else 4), y))
    for corner in (frame.topLeft(), frame.bottomRight()):
        p.save()
        p.translate(corner)
        if corner == frame.bottomRight():
            p.rotate(180)
        trim = QPainterPath(Point(0, 31))
        trim.lineTo(0, 7)
        trim.lineTo(7, 0)
        trim.lineTo(31, 0)
        for width, tint in ((7, '#3d'+color[1:]), (2.2, color)):
            p.strokePath(trim, QPen(QColor(tint), width))
        p.restore()


def _plaque(p, rect):
    glass = _shape(rect, 18)
    p.fillPath(glass, gradient(rect.x(), rect.y(), rect.right(), rect.bottom(), (0, '#ee111c39'),
                               (.6, '#e8091026'), (1, '#ea160d30')))
    p.strokePath(glass, QPen(QColor('#865477a9'), 1.2))


def _wrap(value, face, width):
    """Break near the centre without leaving a lone word on a long line."""
    words = value.split()
    best, lines = float('inf'), ('', value)
    for n in range(1, len(words)):
        left, right = ' '.join(words[:n]), ' '.join(words[n:])
        length = face.horizontalAdvance(left)
        if length > width:
            break
        difference = abs(length-face.horizontalAdvance(right))
        if difference <= best:
            best, lines = difference, (left, right)
    return lines


def _caption(view, index, rect, align, size):
    primary, secondary = view.albums[index].caption
    y = rect.y()
    for value, bold in ((primary, True), (secondary, False)):
        if not value:
            continue
        # Keep the second line subordinate to the artist even for long names.
        minimum = 21 if bold else 18
        for px in range(size, minimum-1, -1):
            face = QFontMetricsF(font(px, bold, False))
            if face.horizontalAdvance(value) <= rect.width():
                break
        size = max(18, px-5)
        height = math.ceil(face.height()) + 2
        if (face.horizontalAdvance(value) > rect.width()
                and y + 2*height + (26 if bold and secondary else 0) <= rect.bottom()):
            first, value = _wrap(value, face, rect.width())
            if first:
                view.text(Box(rect.x(), y, rect.width(), height), first, px, bold, align, WHITE if bold else PALE)
                y += height
        view.text(Box(rect.x(), y, rect.width(), height), value, px, bold, align, WHITE if bold else PALE)
        y += height+2


def _grid(view, bottom):
    p = view.p
    for slot, index in enumerate(view.visible):
        bay, right = _bay(bottom, len(view.visible), slot)
        box = cover_box(view, bottom, slot)
        x, y = bay.center().toTuple()
        color = VIOLET if right else CYAN
        if len(view.visible) == 1:
            _plaque(p, Box(819, y-140, 425, 280))
            code = Box(932, y-95, 200, 60)
            caption = Box(845, y, 372, 106)
            align = MID
        elif bay.height() > bottom/2:
            y = box.bottom()+34
            _plaque(p, Box(bay.x(), y-14, bay.width(), min(150, bottom-y)))
            code = Box(x-65, y, 130, 38)
            caption = Box(bay.x()+16, code.bottom()+9, bay.width()-32, min(bottom-y-50, 86))
            align = MID
        else:
            start, end = (bay.x(), box.x()-36) if right else (box.right()+36, bay.right())
            align = RIGHT if right else LEFT
            width = 116
            code = Box(end-width if right else start, y-76, width, 44)
            caption = Box(start, y-7, end-start, 99)
            p.save()
            if right:
                p.translate(1280, 0)
                p.scale(-1, 1)
            rail = Box(20, y-102, 534, 204)
            glass = _shape(rail, 30)
            p.fillPath(glass, gradient(0, y-102, 0, y+102, (0, '#d7203053'), (.09, '#dd101831'),
                                       (.67, '#eb060c24'), (1, '#d40a1a39')))
            p.strokePath(glass, QPen(QColor('#74778ec5'), 1))
            p.fillRect(Box(220, y-19, 311, 1), QColor('#4e90a2d8'))
            p.fillRect(Box(550, y-66, 4, 63), QColor(color))
            _glow(p, 550, y-34, 50, '#5a'+color[1:])
            for i in range(6):
                p.fillRect(Box(491+7*i, y-52, 3, 8), QColor(color if i == 5 else '#60648baa'))
            p.restore()
        _sleeve(view, index, box, color)
        number(p, code, view.number(index), color)
        _caption(view, index, caption, align, 32)
        view.hit(bay, lambda _, i=index: view.full(i))


def _open(view, bottom, extension):
    p = view.p
    index = view.focus
    box = cover_box(view, bottom)
    p.save()
    p.translate(box.center())
    p.scale(.74+.26*extension, .74+.26*extension)
    p.rotate(10*(1-extension))
    p.translate(-box.center())
    _sleeve(view, index, box, CYAN)
    p.restore()
    view.hit(box, 'Back')
    _plaque(p, Box(18, box.bottom()+19, 589, 106))
    number(p, Box(40, box.bottom()+48, 116, 42), view.number(index), CYAN)
    _caption(view, index, Box(188, box.bottom()+31, 392, 90), LEFT, 30)

    album = view.albums[index]
    _plaque(p, Box(634, 14, 625, bottom-28))
    p.fillRect(Box(659, 65, 575, 2), gradient(659, 0, 1234, 0, (0, CYAN), (1, VIOLET)))
    view.text(Box(660, 22, 369, 40), 'Track listing', 25, True, LEFT, WHITE)
    view.selection_display(Box(1094, 22, 140, 40), 27, CYAN)
    count = len(album.tracks)
    capacity = (bottom - 101)//33
    line = (bottom-101)//capacity
    start, end, offset = view.track_scroll.rows(count, capacity, line, view.row)
    selected = view.entered_track()
    p.save()
    p.setClipRect(Box(649, 76, 590, line*capacity), Qt.ClipOperation.IntersectClip)
    for j in range(start, end):
        row = Box(649, 76+line*(j-start)-offset, 590, line)
        active, chosen = view.current == (index, j), selected == j
        if chosen:
            p.fillRect(row, gradient(649, 0, 1239, 0, (0, CYAN), (1, VIOLET)))
        elif j%2 == 0:
            p.fillRect(row, QColor('#0e96afff'))
        ink = '#060b17' if chosen else CYAN if active else WHITE
        view.text(row.adjusted(7, 0, -531, 0), str(j+1).zfill(view.width_track(index)),
                  20, True, MID, ink if chosen else CYAN, True)
        view.text(row.adjusted(65, 0, -8, 0), album.tracks[j].title, 22, chosen, LEFT, ink)
    p.restore()
    if count > capacity:
        p.fillRect(Box(1245, 76+line*capacity*start/count, 3, line*capacity*capacity/count), QColor(VIOLET))


def paint(view, bottom, extension):
    opened = view.mode == 'full'
    p = view.p
    p.save()
    p.setRenderHint(AA)
    p.drawPixmap(0, 0, _sky(bottom, opened))
    if opened:
        _open(view, bottom, extension)
    else:
        _grid(view, bottom)
    p.restore()


def ambient_area(bottom):
    return Box(554, bottom/2-180, 172, 360)


def ambient(view, bottom, phase):
    p = view.p
    p.save()
    p.setRenderHint(AA)
    p.setClipRect(ambient_area(bottom), Qt.ClipOperation.IntersectClip)
    p.translate(640, bottom/2)
    scale = _scale(bottom)
    p.scale(scale, scale)
    # Two tracking lights follow the scales above and below the planet.
    p.save()
    p.rotate(math.sin(phase*1.5)*24)
    for sign in (-1, 1):
        _flare(p, 0, 133*sign, 6)
    p.restore()
    # Travelling light on the front rim. Draw the trail first, then the head.
    p.rotate(-20)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor('#baf5ff'))
    for i in reversed(range(18)):
        t = ((phase/3-i*.012) % 1)
        x = 110*t-62
        y = 26.25 * math.sqrt(1-(x/150)**2)
        p.setOpacity(math.sin(t*math.pi)*(1-i/18))
        if i:
            p.drawEllipse(Point(x, y), 1.7, 1.2)
        else:
            _flare(p, x, y, 9)
    p.restore()


def transition(p, old, new, progress, direction):
    """A pair of scanners rewrite the screen in staggered horizontal bands."""
    p.save()
    height = old.height()
    p.setRenderHint(AA, False)
    p.drawPixmap(0, 0, old)
    p.setClipRect(Box(0, 0, 1280, height), Qt.ClipOperation.IntersectClip)
    if progress >= 1:
        p.drawPixmap(0, 0, new)
        p.restore()
        return
    count = 42
    for i in range(count):
        lane = min(i, count-1-i)
        t = min(1., max(0., 1.22*progress - .22*lane/(count/2-1)))
        width = round(1280*t*t*(3-2*t))
        top, end = round(height*i/count), round(height*(i+1)/count)
        right = direction > 0
        piece = Box(0 if right else 1280-width, top, width, end-top)
        if width:
            p.drawPixmap(piece, new, piece)
        if 0 < width < 1280:
            x = width if right else 1280-width
            a = 1 if right else -1
            color = '42dbff' if i < count/2 else 'c376ff'
            p.fillRect(Box(x-165, top, 330, end-top),
                       gradient(x-165*a, 0, x+165*a, 0, (0, '#00'+color), (.5, '#ca'+color),
                                (.52, '#65'+color), (.68, '#00'+color)))
            p.fillRect(Box(x-1, top, 3, end-top), QColor(WHITE))
            tail = x-a*(48+((lane*61)%103))
            p.fillRect(Box(tail, top, 29, 1), QColor('#b2'+color))
    p.restore()
