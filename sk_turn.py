"""Project a two-sided, bending sheet about the spine of a CD catalogue."""
from math import cos, sin, pi

from PySide6.QtCore import QRectF as Box, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QTransform


def _profile(progress, half, height):
    # Integrate the tangent along the sheet instead of shrinking the artwork.
    # The outer edge leads the fold. A point above the binding grows slightly
    # towards the viewer as the paper rises off the desk.
    x = z = 0.
    n = 80
    arc = pi * progress
    lift = sin(arc)
    yield 0., 0., 0., float(height)
    for k in range(n):
        u = (k + .5) / n
        a = arc + lift * (1.95 * u - .79)
        x += half / n * cos(a)
        z += half / n * sin(a)
        scale = 1 / (1 - z / 7100)
        rise = z * .012
        yield half * (k+1) / n, x * scale, height * (1-scale) / 2 - rise, height * scale


def _wash(p, x, end, y, height, shades):
    if abs(end-x) < .1:
        return
    g = QLinearGradient(x, 0, end, 0)
    for stop, alpha in shades:
        g.setColorAt(stop, QColor(22, 16, 11, alpha))
    p.fillRect(Box(min(x, end), y, abs(end-x), height), g)


def turn_sheet(p, old, new, t, direction, top):
    """Fixed left/right leaves and the moving leaf. The reverse uses the next print."""
    w, h = old.width() / 2, old.height()
    p.save()
    p.translate(640, top)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    left, right = (old, new) if direction > 0 else (new, old)
    p.drawPixmap(Box(-w, 0, w, h), left, Box(0, 0, w, h))
    p.drawPixmap(Box(0, 0, w, h), right, Box(w, 0, w, h))
    progress = .5 - .5 * cos(pi * t)
    profile = list(_profile(progress, w, h))
    light = sin(progress * pi)
    edge = profile[-1][1] * direction
    shadow = light * (38 + w * .08)
    for side in (-1, 1):
        reach = min(w, max(0, edge * side) + shadow)
        _wash(p, 0, side * reach, 0, h, [(0, round(96 * light)), (.72, round(60 * light)), (1, 0)])

    # Draw strips from the spine out. Back-facing strips run in the opposite
    # direction on the incoming page. Adjacent strips share their projected
    # edges and a fractional overlap keeps seams closed on scaled displays.
    device = p.deviceTransform()
    transform = p.worldTransform()
    for (u0, a, y0, h0), (u1, b, y1, h1) in zip(profile, profile[1:]):
        front = b >= a
        sign = direction if front else -direction
        source = old if front else new
        x0, x1 = direction*a, direction*b
        if x1 < x0:
            x0, x1, y0, y1 = x1, x0, y1, y0
        dx = x1-x0
        if dx < .06:
            continue
        sx = w+u0 if sign > 0 else w-u1
        height = (h0+h1) * .5
        col = Box(0, 0, dx + .52/device.m11(), height)
        p.setWorldTransform(QTransform(1, (y1-y0)/dx, 0, 1, x0, y0) * transform)
        p.drawPixmap(col, source, Box(sx, 0, u1-u0, h))
        # Raking light catches the convex side and falls off at grazing angles.
        incidence = min(1., dx/(u1-u0))
        shade = light * (1-incidence)
        if front == (direction > 0):
            p.fillRect(col, QColor(255, 246, 209, round(95*shade)))
        else:
            p.fillRect(col, QColor(34, 24, 17, round(92*shade)))
    p.setWorldTransform(transform)
    if .03 < progress < .97:
        _, _, y, height = profile[-1]
        p.fillRect(Box(edge-1, y, 2, height), QColor(255, 248, 220, 205))
    p.restore()
