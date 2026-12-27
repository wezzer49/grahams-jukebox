"""Original Pub. A pair of rigid title holders pivoting behind the glass."""
import math
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF as Box, Qt
from PySide6.QtGui import (QColor, QFontMetricsF, QPainter, QPainterPath, QPen,
                           QPixmap, QPolygonF, QTransform)

from sk_display import LEFT, MID
from sk_flipbook import SPINE, TOP, _font, gradient, label as print_text, panel

CENTRE, REACH = 640, 495
TILT = math.radians(29)
BRASS = ((0, '#352517'), (.21, '#ab7e42'), (.41, '#ffe9aa'),
         (.56, '#dfb975'), (.84, '#795126'), (1, '#25190d'))


def plane(height, side, angle=TILT):
    """Project the flat printed leaf. Its inside edge never leaves the spindle."""
    inset = height * .065
    depth = math.sin(angle) / math.sin(TILT)
    edge = CENTRE + (1 if side else -1) * REACH * math.cos(angle) / math.cos(TILT)
    rise = inset * (1 - depth)
    outer = (edge, rise)
    inner = (CENTRE, inset)
    (left, a), (right, b) = (inner, outer) if side else (outer, inner)
    quad = QPolygonF([QPointF(left, TOP+a), QPointF(right, TOP+b),
                      QPointF(right, TOP+height-b), QPointF(left, TOP+height-a)])
    source = Box(side*SPINE, 0, SPINE, height)
    matrix = QTransform()
    QTransform.quadToQuad(QPolygonF([source.topLeft(), source.topRight(),
                                     source.bottomRight(), source.bottomLeft()]), quad, matrix)
    return matrix


def jacket(height, slot):
    size = .228 * height - 10
    x = (slot//2 + .5) * SPINE
    y = height*.114 if slot % 2 == 0 else height*.886
    return Box(x-size*.57, y-size/2, size*1.14, size)


def cover_position(height, slot):
    return plane(height, slot//2).mapRect(jacket(height, slot))


def label(p, box, text, size, color, bold=True, align=LEFT, *, mono=False):
    """Condense long names within the printed column before resorting to ellipsis."""
    width = QFontMetricsF(_font(size, bold, mono, False, 0)).horizontalAdvance(str(text))
    scale = max(.67, min(1., box.width() / (width+2)))
    p.save()
    p.translate(box.topLeft())
    p.scale(scale, 1.)
    print_text(p, Box(0, 0, box.width()/scale, box.height()), text, size, color,
               bold, align, mono=mono)
    p.restore()


def card(view, index, box, active):
    p = view.p
    album = view.albums[index]
    x, y, w, h = box.getRect()
    p.fillRect(box, gradient(x, y, x+w*.4, y+h, (0, '#e5d6b7'), (.08, '#fffbed'),
                             (.55, '#fff6de'), (.95, '#f8efd4'), (1, '#ddceac')))
    head = h*.14
    name, detail = album.caption
    first = Box(x+9, y+1, w-18, head*.48 if detail else head-4)
    label(p, first, name, round(head*.41), '#7c271e', align=MID)
    if detail:
        label(p, Box(x+9, first.bottom(), w-18, head*.52-4), detail, round(head*.37),
              '#27221a', align=MID)
    y += head
    p.fillRect(Box(x+5, y-2, w-10, 1.6), QColor('#8e4734'))
    count = len(album.tracks)
    rows = min(20, max(16, count))
    step = (h-head-5)/rows
    size = round(step*.9)
    margin = max(27, size*1.83)
    start, end, shift = 0, rows, 0.
    chosen = None
    if active:
        start, _, shift = view.track_scroll.rows(count, rows, step, view.row)
        end = start + rows + bool(shift)
        chosen = view.entered_track()
    p.save()
    p.setClipRect(Box(x+4, y, w-8, rows*step+1), Qt.ClipOperation.IntersectClip)
    p.fillRect(Box(x+margin, y, .9, rows*step), QColor('#ac8768'))
    for j in range(start, end):
        line = y + (j-start)*step - shift
        if j == chosen:
            p.fillRect(Box(x+5, line, w-10, step), QColor('#ffcf61'))
        p.fillRect(Box(x+5, line+step, w-10, .8), QColor('#bfae91'))
        if j >= count:
            continue
        if not active and j == rows-1 and count > rows:
            label(p, Box(x+margin+6, line, w-margin-14, step),
                  f'+ {count-j} more tracks', size, '#7c271e')
            break
        number = str(j+1).zfill(view.width_track(index))
        label(p, Box(x+4, line, margin-5, step), number, size, '#8d3320', align=MID, mono=True)
        label(p, Box(x+margin+6, line, w-margin-14, step), album.tracks[j].title,
              size, '#1b1b16')
    p.restore()
    for edge in (x-2, x+w-5):
        for k in (.16, .83):
            panel(p, Box(edge, box.top()+k*h, 7, h*.058), '#181a17', 1, '#5a584e')


def sleeve(view, index, box):
    p = view.p
    panel(p, box.adjusted(-4, -4, 4, 4), '#080905', 1, '#797967')
    p.save()
    cover = view.cover(view.albums[index].cover)
    if cover:
        p.drawPixmap(box, cover, Box(cover.rect()))
    else:
        view.sleeve(index, box)
    p.restore()
    p.fillRect(box, gradient(box.left(), box.top(), box.right(), box.bottom(),
                             (0, '#47fffceb'), (.40, '#0affffff'), (.41, '#00000000'),
                             (.97, '#15000000'), (1, '#37efede5')))
    for edge in (box.left()-3, box.right()-2):
        panel(p, Box(edge, box.center().y()-11, 5, 22), '#272923', 1, '#63635b')


def leaf(view, height, side, matrix=None):
    p = view.p
    x = side * SPINE
    top = .23*height
    rail = .055*height
    bottom = height-top
    p.save()
    if matrix is not None:
        p.setWorldTransform(matrix, True)
    area = Box(x, 0, SPINE, height)
    p.fillRect(area, gradient(x, 0, x+SPINE, height, (0, '#373b34'), (.35, '#202622'),
                              (.7, '#101411'), (1, '#252a27')))
    panel(p, area.adjusted(3, 2, -3, -2), '#00111111', 2, '#68695c')
    for n in range(14):
        for edge in (x+12+n*11, x+SPINE-16-n*11):
            for start in (7, bottom+5):
                p.fillRect(Box(edge, start, 5, top-12), gradient(edge, 0, edge+5, 0,
                           (0, '#66000000'), (.7, '#77000000'), (1, '#55d9d6bd')))
    p.fillRect(Box(x+5, top, SPINE-10, bottom-top), gradient(0, top, 0, top+rail,
               (0, '#54554b'), (.07, '#292a26'), (.6, '#151613'), (1, '#080a09')))
    visible = view.visible
    for column in range(2):
        slot = side*2 + column
        left = x + (14 if not column else SPINE/2+3)
        strip = Box(left, top+rail, SPINE/2-17, bottom-top-rail-5)
        panel(p, strip.adjusted(-2, -2, 2, 2), '#151915', 1, '#414337')
        if slot >= len(visible):
            continue
        i = visible[slot]
        box = jacket(height, slot)
        sleeve(view, i, box)
        active = view.mode == 'full' and view.focus == i
        if active:
            # Light the existing number plate and keep the track digits beside it.
            plate = Box(left, top+1, strip.width(), rail-2)
            panel(p, plate, gradient(0, top, 0, top+rail, (0, '#ffe4a3'),
                  (.48, '#ffc657'), (1, '#d98d24')), 2, '#ffdc8c')
            panel(p, strip.adjusted(-1, -1, 1, 1), '#00000000', 1, '#ffcb59')
            if view.track_entry():
                entry = Box(plate.right()-74, top+3, 70, rail-6)
                panel(p, entry, '#2e190f', 2)
                view.selection_display(entry, round(rail*.65), '#ffde89')
        label(p, Box(left, top, strip.width(), rail), view.number(i),
              round(rail*.85), '#281407' if active else '#fffdeb', align=MID, mono=True)
        card(view, i, strip, active)
        if matrix is not None and not active:
            for region in (box, strip.adjusted(0, -rail, 0, 0)):
                view.hit(matrix.mapRect(region), lambda _, k=i: view.full(k))
    p.fillRect(area, gradient(SPINE, 0, x+side*SPINE, 0,
               (0, '#c9000000'), (.055, '#38080400'), (.39, '#06000000'),
               (.91, '#0bfffffa'), (1, '#30000000')))
    p.restore()


def print_rack(view, height):
    """Flat faces for the front and back of a moving page."""
    for side in (0, 1):
        leaf(view, height, side)


@lru_cache(maxsize=4)
def surround(height):
    """Walnut fascia, gold lining on the glass and the parked page edges."""
    end = height+42
    result = QPixmap(1280, end)
    p = QPainter(result)
    try:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(result.rect(), gradient(0, 0, 0, end, (0, '#32180e'), (.24, '#6b3820'),
                   (.56, '#351b11'), (.94, '#542615'), (1, '#190e0b')))
        for n in range(0, end, 3):
            p.fillRect(Box(0, n, 1280, 1), QColor(220, 137, 75, int(12+11*math.sin(n*.73))))
        panel(p, Box(12, 7, 1256, end-14), '#090b0a', 10, '#150e09')
        for d, ink in ((0, '#ae7342'), (4, '#e1ba77')):
            panel(p, Box(19+d, 11+d, 1242-d*2, end-22-d*2), '#00000000', 6, ink)
        for side in (0, 1):
            p.save()
            if side:
                p.translate(1280, 0)
                p.scale(-1, 1)
            for n in range(9):
                x = 35+n*12.5
                offset = 8-n
                p.fillRect(Box(x, TOP+offset, 12, height-2*offset), gradient(x, 0, x+12, 0,
                           (0, '#070909'), (.22, '#53574e'), (.51, '#353a34'), (1, '#0e100f')))
                start = TOP+height*.285+offset*.4
                p.fillRect(Box(x+3, start, 7, height*.485-5-offset), gradient(x+3, 0, x+10, 0,
                           (0, '#5e5d50'), (.36, '#e3dbbf'), (1, '#827e6b')))
                for k in (.16, .83):
                    p.fillRect(Box(x+1, start+k*height*.485, 5, .025*height), QColor('#151813'))
            for sign, base in ((1, 0), (-1, end)):
                p.save()
                p.translate(23, base+16*sign)
                p.scale(1, sign)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor('#ddba78'), 1.4))
                path = QPainterPath(QPointF(3, 61))
                path.cubicTo(-7, 6, 11, -5, 83, 2)
                path.cubicTo(50, 2, 45, -13, 33, 1)
                path.cubicTo(29, 7, 44, 8, 38, 0)
                p.drawPath(path)
                for j in range(5):
                    p.drawLine(QPointF(49+j*6, 0), QPointF(55+j*6, -5))
                p.restore()
            p.restore()
    finally:
        p.end()
    return result


def swing(p, height, motion):
    """Rotate one rigid holder across the fixed leaves, changing face edge-on."""
    start = int(motion.direction > 0)
    for side in (0, 1):
        p.save()
        p.setWorldTransform(plane(height, side), True)
        rect = Box(side*SPINE, 0, SPINE, height)
        p.drawPixmap(rect, motion.new if side == start else motion.old, rect)
        p.restore()
    phase = .5 - .5 * math.cos(math.pi*motion.progress)
    angle = TILT + (math.pi-2*TILT)*min(phase, 1-phase)
    side = start if phase < .5 else 1-start
    span = REACH * math.cos(angle) / math.cos(TILT)
    edge = CENTRE + (1 if side else -1)*span
    p.save()
    p.setClipRect(Box(30, TOP-2, 1220, height+4))
    shade = (1 if side else -1) * 62 * math.sin(phase*math.pi)
    if abs(shade) > 1:
        p.fillRect(Box(min(edge, edge+shade), TOP, abs(shade), height),
                   gradient(edge, 0, edge+shade, 0, (0, '#89000000'), (1, '#00000000')))
    if span > 1:
        p.save()
        p.setWorldTransform(plane(height, side, angle), True)
        rect = Box(side*SPINE, 0, SPINE, height)
        p.drawPixmap(rect, motion.old if phase < .5 else motion.new, rect)
        p.fillRect(rect, QColor(0, 0, 0, round(105*math.sin(phase*math.pi))))
        p.restore()
    p.fillRect(Box(edge-2, TOP-2, 5, height+4), gradient(edge-2, 0, edge+3, 0,
               (0, '#151715'), (.45, '#9a9b8c'), (1, '#292e29')))
    p.restore()


def cabinet(view, height, motion):
    p = view.p
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.drawPixmap(0, 0, surround(height))
    moving = motion and motion.old is not None
    if moving:
        swing(p, height, motion)
    else:
        for side in (0, 1):
            leaf(view, height, side, plane(height, side))
    inset = TOP + height*.065
    if not moving:
        p.fillRect(Box(CENTRE-8, inset, 16, height*.87),
                   gradient(CENTRE-8, 0, CENTRE+8, 0, (0, '#020403'), (.37, '#343630'),
                            (.6, '#1a1b19'), (1, '#040605')))
    for y in (inset-7, TOP+height*.935-5):
        panel(p, Box(CENTRE-14, y, 28, 12), gradient(CENTRE-14, 0, CENTRE+14, 0, *BRASS),
              2, '#16120c')
    p.restore()
