"""Full-screen Spotify transport for the cabinet's 5:4 monitor."""
from PySide6.QtCore import QPointF, QRectF as Box, Qt
from PySide6.QtGui import (QColor, QConicalGradient, QFontMetricsF, QLinearGradient,
                           QPainter, QPen, QPolygonF)

from sk_brand import APP_NAME
from sk_display import LEFT, MID, RIGHT, clock_text, font

GREEN = '#48e58b'
WHITE = '#f6fbf8'
MUTED = '#adc2bb'
RULE = '#36524b'
DARK = '#081613'


def disc(p, rect):
    """Draw a record when the player supplies no cover."""
    p.save()
    p.translate(rect.center())
    p.scale(rect.width()/500, rect.height()/500)
    gradient = QConicalGradient(0, 0, 30)
    for stop, color in [(0, '#101916'), (.12, '#32413f'), (.23, '#0b1111'),
                        (.5, '#141d1a'), (.62, '#475854'), (.73, '#090e0d'), (1, '#101916')]:
        gradient.setColorAt(stop, QColor(color))
    p.setBrush(gradient)
    p.setPen(QPen(QColor('#51645d'), 2))
    p.drawEllipse(QPointF(), 244, 244)
    p.setBrush(Qt.BrushStyle.NoBrush)
    for radius in range(90, 237, 4):
        p.setPen(QPen(QColor(160, 200, 190, 60 if radius % 32 == 2 else 20), 1.4))
        p.drawEllipse(QPointF(), radius, radius)
    p.setPen(Qt.PenStyle.NoPen)
    for radius, color in [(81, GREEN), (65, DARK), (63, GREEN), (11, DARK)]:
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(), radius, radius)
    p.restore()


def transport(view, y, playing, enabled, scale=1):
    p = view.p
    for direction, label, action in [(-1, 'Previous', 'Previous page'),
                                     (0, 'Pause' if playing else 'Play', 'Pause'),
                                     (1, 'Next', 'Next page')]:
        x = 925 + direction * 165
        p.save()
        p.translate(x, y)
        p.scale(scale, scale)
        if direction == -1:
            p.scale(-1, 1)
        p.setPen(Qt.PenStyle.NoPen)
        if not direction:
            p.setBrush(QColor(GREEN if enabled else RULE))
            p.drawEllipse(QPointF(), 44, 44)
        ink = QColor((WHITE if enabled else RULE) if direction else DARK)
        p.setBrush(ink)
        if direction:
            p.drawPolygon(QPolygonF([QPointF(-15, -16), QPointF(-15, 16), QPointF(9, 0)]))
            p.drawRoundedRect(Box(9, -16, 6, 32), 2, 2)
        elif playing:
            for offset in (-13, 4):
                p.drawRoundedRect(Box(offset, -16, 9, 32), 2, 2)
        else:
            p.drawPolygon(QPolygonF([QPointF(-10, -18), QPointF(-10, 18), QPointF(18, 0)]))
        p.restore()
        view.text(Box(x-80, y+51*scale, 160, 33*scale), label, max(18, 22*scale), True, MID, MUTED)
        if enabled:
            view.hit(Box(x-73, y-45*scale, 146, 132*scale), action)


def jam_code(view, rect):
    p, qr = view.p, view.spotify.jam_qr
    p.save()
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    p.fillRect(rect, QColor('#ffffff'))
    # Align to physical pixels to keep even the smallest squares crisp.
    transform = p.deviceTransform()
    origin = transform.map(rect.center())
    pixels = qr.width() * max(1, int(rect.width() * transform.m11() / qr.width()))
    dest = Box(round(origin.x() - pixels / 2), round(origin.y() - pixels / 2), pixels, pixels)
    p.drawPixmap(transform.inverted()[0].mapRect(dest), qr, Box(qr.rect()))
    p.restore()
    view.hit(rect, 'Jam size')


def jam_footer(view, top, height):
    margin = 12 if height < 900 else 20
    side = height - top - 2*margin
    code = Box(1218-side, top+margin, side, side)
    jam_code(view, code)
    center = code.center().y()
    width = code.left() - 90
    view.text(Box(62, center-87, width, 34), 'SPOTIFY JAM', 22, True, LEFT, GREEN, True)
    view.text(Box(60, center-50, width, 60), 'Scan to add a song', 46, True, LEFT, WHITE)
    view.text(Box(62, center+13, width, 38), 'Join in person in Spotify and add your picks to the queue.',
              24, False, LEFT, WHITE)
    key = 'Red key' if view.cabinet else view.shortcut('Select')
    hint = view.message or f'0   Enlarge QR      ←  →   Change track      {key}   Play / pause      Ctrl+V   Replace QR'
    view.text(Box(62, center+61, width, 32), hint, 21, False, LEFT, MUTED)


def draw(view, height):
    p, mode = view.p, view.spotify
    info = mode.track
    ready = mode.jam_ready
    playing = info.get('state') == 'Playing'
    title = info.get('title')
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    gradient = QLinearGradient(0, 0, 340, height)
    gradient.setColorAt(0, QColor('#184939'))
    gradient.setColorAt(.65, QColor('#0b1d1a'))
    gradient.setColorAt(1, QColor('#080f10'))
    p.fillRect(Box(0, 0, 1280, height), gradient)
    # Source bar
    for index, bar in enumerate((16, 34, 24, 42, 18)):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(GREEN))
        p.drawRoundedRect(Box(62 + index * 10, 61 - bar / 2, 6, bar), 3, 3)
    view.text(Box(128, 31, 338, 60), 'Spotify Connect', 38, True, LEFT, WHITE)
    view.line(445, 43, 445, 79, '#537569', 2)
    view.text(Box(468, 39, 214, 44), APP_NAME.upper(), 20, True, LEFT, MUTED, True)
    jam = ready and mode.jam_qr is not None
    large = jam and mode.jam_large
    if ready:
        button = Box(694, 30, 230, 62)
        view.text(button, 'Hide Jam QR' if jam else 'Add Jam QR', 23, True, MID, GREEN)
        view.hit(button, 'Hide Jam' if jam else 'Jam setup')
    p.setPen(QPen(QColor('#59736a'), 1.5))
    p.setBrush(Qt.BrushStyle.NoBrush)
    back = Box(948, 30, 270, 62)
    p.drawRoundedRect(back, 31, 31)
    view.text(Box(968, 34, 46, 54), 'C', 25, True, MID, GREEN, True)
    view.text(Box(1020, 34, 180, 54), 'Back to albums', 23, True, LEFT, WHITE)
    view.hit(back, 'Back')
    view.line(62, 120, 1218, 120, RULE)

    compact = jam and not large
    bottom = height - (min(326, height*.326) if compact else 138)
    mid = (120 + bottom)/2
    factor = min(1., (bottom - 145) / 445) if compact else 1.
    side = min(544 if large else 514, bottom-164)
    rect = Box(321-side/2, mid-side/2, side, side)
    if large:
        jam_code(view, rect)
    elif mode.cover:
        p.fillRect(rect.translated(0, 10), QColor(0, 0, 0, 42))
        p.drawPixmap(rect, mode.cover, Box(mode.cover.rect()))
    else:
        disc(p, rect)
    y = mid - (221*factor if compact else 207)
    state = ('RETURNING' if mode.stopping.is_set() else 'STARTING' if not info else
             'NOW PLAYING' if playing else 'PAUSED' if title else 'READY TO CONNECT')
    name = title or ('Choose a song' if info else 'Opening Spotify…')
    artist = info.get('artist') if title else 'Open Spotify'
    album = info.get('album') if title else 'Select this computer under Devices.'
    if large:
        state = 'SPOTIFY JAM'
        name = 'Scan to join'
        artist = 'Open the code with your camera.'
        album = 'Join in person and add songs to the queue.'
    view.text(Box(644, y, 560, 36*factor), state, max(19, 23*factor), True, LEFT, GREEN, True)
    size = round(65*factor)
    while size > 35 and QFontMetricsF(font(size, True, False)).horizontalAdvance(name) > 562:
        size -= 2
    view.text(Box(641, y + 38*factor, 572, 85*factor), name, size, True, LEFT, WHITE)
    view.text(Box(644, y + 126*factor, 570, 46*factor), artist,
              (34 if title and not large else 30)*factor, True, LEFT, WHITE)
    view.text(Box(644, y + 176*factor, 570, 44*factor), album, max(20, 26*factor), False, LEFT, MUTED)
    duration = info.get('duration', 0)
    if duration:
        now = min(info['position'], duration)
        progress = now / duration
        p.fillRect(Box(645, y+247*factor, 565, 6), QColor(RULE))
        p.fillRect(Box(645, y+247*factor, progress*565, 6), QColor(GREEN))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(WHITE))
        p.drawEllipse(QPointF(645 + progress*565, y+247*factor+3), 7, 7)
        view.text(Box(645, y+261*factor, 200, 32*factor), clock_text(now), 21, False, LEFT, MUTED, True)
        view.text(Box(1010, y+261*factor, 200, 32*factor), clock_text(duration), 21, False, RIGHT, MUTED, True)
    transport(view, y + (337 if height < 780 and not compact else 355)*factor, playing, ready, factor)

    view.line(62, bottom, 1218, bottom, RULE)
    if compact:
        jam_footer(view, bottom, height)
        return
    hint = mode.hint
    if ready and not title:
        hint = 'Sign in to Spotify on this computer and choose a song.'
    elif ready and playing:
        hint = 'Choose songs and adjust volume in the Spotify app.'
    if large:
        hint = '   •   '.join(s for s in (title, info.get('artist')) if s) or 'Spotify Connect'
    hint = view.message or hint
    view.text(Box(62, height-124, 1156, 49), hint, 25, True, LEFT, GREEN if view.message else WHITE)
    key = 'Red key' if view.cabinet else view.shortcut('Select')
    extra = '0   Shrink QR    Ctrl+V   Replace QR' if large else 'Ctrl+V   Paste Jam link'
    note = f'←  →   Change track        {key}   Play / pause        {extra}'
    view.text(Box(62, height-75, 812, 42), note, 21, False, LEFT, MUTED)
    count = len(view.queue)
    label = f'{count} waiting locally' if count else 'Local track paused' if view.current else ''
    view.text(Box(882, height-75, 336, 42), label, 21, True, RIGHT, MUTED)
