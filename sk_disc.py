"""A rotating compact disc. The lamp and its reflections stay fixed."""
from functools import lru_cache
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QConicalGradient, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QPixmapCache, QRadialGradient,
                           QTransform)


_D = 840
_CENTRE = QPointF()
_AA = QPainter.RenderHint.Antialiasing
_SMOOTH = QPainter.RenderHint.SmoothPixmapTransform
_INK = "#172729"
_ORANGE = "#f34f20"


def _circle(p, radius, colour, width):
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(colour), width))
    p.drawEllipse(_CENTRE, radius, radius)


def _silver():
    # Two opposed diffraction fans in a broad, cool reflection.
    light = QConicalGradient(_CENTRE, 0)
    for angle, colour in (
        (0, "#ccd5dc"), (9, "#f7f9fa"), (14, "#ffffff"), (18, "#e1def1"),
        (22, "#b2afe3"), (26, "#98c8ee"), (31, "#a2eeee"), (36, "#bcf0d9"),
        (40, "#fff5b9"), (44, "#ffd2a9"), (49, "#e7b6ba"), (56, "#b6b8c5"),
        (69, "#8993a0"), (73, "#abb4c0"), (90, "#dedfe3"), (105, "#f5f2eb"),
        (117, "#fdfdfd"), (120, "#ebeef0"), (125, "#ccdae7"), (131, "#bbc5d2"),
        (137, "#acadb8"), (151, "#84909e"), (156, "#aab7bf"), (176, "#e5e9ec"),
        (188, "#fffdf7"), (195, "#f5f4fd"), (201, "#c2b9e8"), (206, "#a2c2ec"),
        (211, "#9feae9"), (216, "#bef3cf"), (220, "#fff7bb"), (224, "#ffcea7"),
        (230, "#dcb2bb"), (236, "#b5b7c1"), (249, "#8c97a2"), (255, "#adb9c4"),
        (277, "#edf2f2"), (289, "#ffffff"), (295, "#fffff9"), (299, "#e8dfe0"),
        (308, "#c4bccc"), (314, "#a9bacc"), (322, "#a4c3ce"), (334, "#83929f"),
        (340, "#9aa7b0"), (360, "#ccd5dc"),
    ):
        light.setColorAt(angle / 360, QColor(colour))
    return light


@lru_cache(maxsize=3)
def _surface(size):
    # Three fixed resolutions keep the fine engraving smooth on small sleeves.
    if size != _D:
        return _surface(_D).scaled(size, size, Qt.AspectRatioMode.IgnoreAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
    surface = QPixmap(size, size)
    surface.fill(Qt.GlobalColor.transparent)
    p = QPainter(surface)
    try:
        p.translate(420, 420)
        p.setRenderHint(_AA)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_silver())
        p.drawEllipse(_CENTRE, 419, 419)

        # A pressed edge, the lead-out band, and the moulded polycarbonate hub.
        relief = QRadialGradient(_CENTRE, 420)
        for r, colour in (
            (0, "#2a343a"), (53, "#26363c"), (55, "#f8fbfc"), (57, "#708185"),
            (59, "#d9e3e5"), (61, "#98a4af"), (64, "#74ffffff"), (72, "#6affffff"),
            (75, "#94536068"), (76, "#e5edf1"), (79, "#61707c"), (81, "#f5f6fa"),
            (83, "#222e34"), (197, "#202e33"), (199, "#fdfcf8"), (201, "#697985"),
            (203, "#b0ffffff"), (214, "#48ffffff"), (215, "#85607077"),
            (217, "#17ffffff"), (260, "#00ffffff"), (385, "#00ffffff"),
            (393, "#30354354"), (394, "#95ffffff"), (396, "#105a7180"),
            (402, "#10ffffff"), (403, "#8072848a"), (405, "#bcffffff"),
            (406, "#74505c6a"), (409, "#ddffffff"), (412, "#8bffffff"),
            (414, "#939ea4"), (416, "#f7f9fb"), (418, "#39494f"), (420, "#212a30"),
        ):
            relief.setColorAt(r / 420, QColor(colour))
        p.setBrush(relief)
        p.drawEllipse(_CENTRE, 419, 419)
        for i in range(218, 393, 2):
            _circle(p, i, "#13ffffff" if i % 6 else "#0a34465c", .85)
        for i in (232, 274, 313, 367, 390):
            _circle(p, i, "#38526377", .9)
            _circle(p, i + 1, "#7affffff", 1.1)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
        p.setBrush(Qt.GlobalColor.black)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(_CENTRE, 51, 51)
    finally:
        p.end()
    return surface


def _label_ink(cover, pixels):
    # Prefilter fine artwork before rotating. Qt's bounded cache owns only
    # square thumbnails, never a full-size cover or a frame per angle.
    size = 64 if pixels <= 150 else 112 if pixels <= 250 else 200 if pixels <= 450 else 400
    key = f"sk-disc/{cover.cacheKey()}/{size}"
    thumb = QPixmap()
    if not QPixmapCache.find(key, thumb):
        # Leave the sleeve's title band off the round label.
        side = min(cover.width(), cover.height())
        crop_size = max(1, round(side * .78))
        x = (cover.width() - crop_size) // 2
        y = (cover.height() - side) // 2 + round(side * .18)
        crop = cover.copy(x, min(y, cover.height() - crop_size), crop_size, crop_size)
        thumb = crop.scaled(size, size, Qt.AspectRatioMode.IgnoreAspectRatio,
                            Qt.TransformationMode.SmoothTransformation)
        thumb.setDevicePixelRatio(1)
        QPixmapCache.insert(key, thumb)
    ink = QBrush(thumb)
    ink.setTransform(QTransform().translate(-195, -195).scale(390/size, 390/size))
    return ink


def _label(p, cover, pixels, angle):
    label = QPainterPath()
    label.addEllipse(_CENTRE, 195, 195)
    label.addEllipse(_CENTRE, 83, 83)
    if cover is not None and not cover.isNull():
        p.save()
        p.rotate(angle)
        p.fillPath(label, _label_ink(cover, pixels))
        p.restore()
    else:
        p.fillPath(label, QColor(_INK))
        _circle(p, 181, "#f9eed1", 3)
        _circle(p, 103, _ORANGE, 9)
        _circle(p, 115, "#f9eed1", 2)
    gloss = QLinearGradient(-115, -162, 115, 162)
    gloss.setColorAt(0, QColor("#22ffffff"))
    gloss.setColorAt(.38, QColor("#00ffffff"))
    gloss.setColorAt(1, QColor("#26031722"))
    p.fillPath(label, gloss)
    _circle(p, 191, "#9bfffff3", 2)
    _circle(p, 86, "#c5fffff4", 3)


def _mark(p, r, angle, length, colour, width):
    pen = QPen(QColor(colour), width)
    pen.setCapStyle(Qt.PenCapStyle.FlatCap)
    p.setPen(pen)
    p.drawArc(QRectF(-r, -r, 2*r, 2*r), -angle * 16, -length * 16)


def draw_disc(p, box, cover=None, angle=0.0):
    """Draw inside a square QRectF. Angles are clockwise degrees."""
    if box.isEmpty():
        return
    p.save()
    try:
        transform = p.deviceTransform()
        pixels = box.width() * math.hypot(transform.m11(), transform.m12())
        surface = _surface(210 if pixels <= 210 else 420 if pixels <= 420 else 840)
        p.setRenderHint(_AA)
        p.setRenderHint(_SMOOTH)
        p.drawPixmap(box, surface, QRectF(surface.rect()))
        p.translate(box.center())
        p.scale(box.width() / _D, box.height() / _D)
        _label(p, cover, pixels, angle)
        p.rotate(angle)
        # Unequal registration marks stay visible beyond the sleeve as it spins.
        for start, length in ((-8, 17), (119, 8), (230, 12)):
            _mark(p, 373, start - 22, 38, "#b6172729", 3)
            _mark(p, 366, start + 5, 23, "#dcfffdf1", 3)
            _mark(p, 354, start, length, _ORANGE, 12)
            _mark(p, 354, start + length + 1, 2, _INK, 12)
    finally:
        p.restore()
