# SPDX-FileCopyrightText: 2026 colathearchitect
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Aspectul Liquid Glass: fundal colorat difuz și panouri plutitoare care estompează și refractă ce e sub ele."""
from __future__ import annotations

import math

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QFrame, QWidget

from .theme import theme

EDGE = 10      # spațiul din jurul panoului, pentru umbră
RADIUS = 20
_wall: dict = {}


def wallpaper(size: QSize) -> QPixmap:
    """Pete mari de culoare; desenate mic și mărite, deci ieftine și perfect line."""
    key = (size.width(), size.height(), theme.dark)
    if key not in _wall:
        _wall.clear()
        w, h = max(1, size.width() // 3), max(1, size.height() // 3)
        im = QImage(w, h, QImage.Format.Format_RGB32)
        im.fill(QColor(theme.c["bg"]))
        p = QPainter(im)
        for x, y, r, color in theme.c["blobs"]:
            g = QRadialGradient(QPointF(x * w, y * h), r * w)
            c = QColor(color)
            for k in range(9):  # stingere lină (cosinus), fără margine vizibilă
                c.setAlphaF((1 + math.cos(math.pi * k / 8)) / 2)
                g.setColorAt(k / 8, c)
            p.fillRect(im.rect(), g)
        p.end()
        _wall[key] = QPixmap.fromImage(im.scaled(size, Qt.AspectRatioMode.IgnoreAspectRatio,
                                                 Qt.TransformationMode.SmoothTransformation))
    return _wall[key]


def paint_wallpaper(widget: QWidget, p: QPainter, clip: QRect | None = None):
    """Porțiunea din fundalul ferestrei aflată sub `widget`, ca toate zonele să se continue una pe alta."""
    win = widget.window()
    off = widget.mapTo(win, QPoint(0, 0)) if widget is not win else QPoint(0, 0)
    r = clip or widget.rect()
    p.drawPixmap(r.topLeft(), wallpaper(win.size()), r.translated(off))


def rounded(r: QRectF, k: float) -> QPainterPath:
    path = QPainterPath()
    path.addRoundedRect(r, k, k)
    return path


def rim(p: QPainter, r: QRectF, k: float, strength=1.0):
    """Muchia lucioasă: lumină sus-stânga și jos-dreapta, aproape stinsă între ele."""
    a = theme.c["rim"]
    g = QLinearGradient(r.topLeft(), r.bottomRight())
    for at, m in ((0, 1.0), (.35, .35), (.65, .25), (1, .8)):
        g.setColorAt(at, QColor(255, 255, 255, int(a * m * strength)))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(g, 1.4))
    p.drawRoundedRect(r.adjusted(.8, .8, -.8, -.8), k, k)


def shadow(p: QPainter, r: QRectF, k: float, depth=EDGE):
    """Umbră doar în afara formei, ca să nu murdărească sticla."""
    out = QPainterPath()
    out.addRect(r.adjusted(-depth, -depth, depth, depth))
    p.save()
    p.setClipPath(out.subtracted(rounded(r, k)))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(20, 16, 60, theme.c["shadow"]))
    for i in range(depth - 2, 0, -1):
        p.drawRoundedRect(r.adjusted(-i, -i + 2, i, i + 2), k + i, k + i)
    p.restore()


def pane(p: QPainter, r: QRectF, k: float, tint=None):
    """Sticlă peste un fundal deja difuz (carduri, file): nuanță, reflexie și muchie."""
    path = rounded(r, k)
    c = QColor(theme.c["surface"])
    c.setAlpha(theme.c["glass"] if tint is None else tint)
    p.fillPath(path, c)
    g = QLinearGradient(r.topLeft(), r.bottomLeft())
    g.setColorAt(0, QColor(255, 255, 255, theme.c["sheen"]))
    g.setColorAt(.5, QColor(255, 255, 255, 0))
    p.fillPath(path, g)
    rim(p, r, k)


class Glass(QFrame):
    """Panou așezat peste vizualizator. `source` oferă imaginea documentului, micșorată de 4 ori."""

    def __init__(self, parent, source, name=""):
        super().__init__(parent, objectName=name)
        self.source = source
        self.setContentsMargins(EDGE, EDGE, EDGE, EDGE)
        self.setCursor(Qt.CursorShape.ArrowCursor)

    def body(self) -> QRectF:
        return QRectF(self.rect()).adjusted(EDGE, EDGE, -EDGE, -EDGE)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        r = self.body()
        k = min(RADIUS, r.height() / 2)
        shadow(p, r, k)
        sharp, soft = self.source.backdrop()
        off = QPointF(self.mapTo(self.window(), QPoint(0, 0)) - self.source.mapTo(self.window(), QPoint(0, 0)))

        def under(img, scale, area):
            """Zona `area` (coordonate de panou), luată din documentul de dedesubt."""
            s = img.width() / max(1, self.source.width())
            c = area.center() + off
            w, h = area.width() / scale, area.height() / scale
            p.drawImage(area, img, QRectF((c.x() - w / 2) * s, (c.y() - h / 2) * s, w * s, h * s))
        path = rounded(r, k)
        p.save()
        p.setClipPath(path)
        under(soft, 1.0, r)
        # marginea groasă a sticlei îndoaie lumina: imaginea mai clară, trasă spre interior
        p.setClipPath(path.subtracted(rounded(r.adjusted(7, 7, -7, -7), max(2, k - 7))), Qt.ClipOperation.IntersectClip)
        p.setOpacity(.75)
        under(sharp, .93, r)
        p.restore()
        pane(p, r, k)

    # clicurile și rotița pe sticlă nu trebuie să ajungă la document
    def mousePressEvent(self, e):
        e.accept()

    def wheelEvent(self, e):
        e.accept()


class Wall(QWidget):
    """Fundalul ferestrei."""

    def paintEvent(self, _):
        paint_wallpaper(self, QPainter(self))


def tint_title_bar(win):
    """Bara de titlu Windows 11 în culoarea fundalului (pe Windows 10 apelul nu are efect)."""
    import ctypes
    try:
        c = QColor(theme.c["title"])
        for attr, value in ((20, int(theme.dark)), (35, c.red() | c.green() << 8 | c.blue() << 16)):
            v = ctypes.c_int(value)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(int(win.winId())), attr, ctypes.byref(v), 4)
    except (AttributeError, OSError):
        pass
