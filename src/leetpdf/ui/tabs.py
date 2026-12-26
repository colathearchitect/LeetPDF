# SPDX-FileCopyrightText: 2026 colathearchitect
# SPDX-License-Identifier: AGPL-3.0-or-later
"""File ca în Chrome: se îngustează pe măsură ce sunt mai multe, nu derulează niciodată."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QToolTip, QWidget

from . import glass
from .theme import theme

HOME, PLUS, WIDE, ACTIVE_MIN, H = 50, 40, 230, 120, 46


class TabStrip(QWidget):
    activated = Signal(int)     # -1 = ecranul de start
    closed = Signal(int)
    moved = Signal(int, int)
    newTab = Signal()

    def __init__(self):
        super().__init__()
        self.setFixedHeight(H)
        self.setMouseTracking(True)
        self.items: list = []   # (titlu, cale, modificat)
        self.current = -1
        self.hover = None       # indice, "home", "plus"
        self.on_close = False
        self.press = None

    def set_items(self, items, current):
        self.items, self.current = items, current
        self.update()

    def rects(self) -> list[QRectF]:
        """Toate filele încap mereu; cea activă rămâne lizibilă."""
        n = len(self.items)
        if not n:
            return []
        room = max(1.0, self.width() - HOME - PLUS)
        w = min(WIDE, room / n)
        act = w
        if self.current >= 0 and n > 1 and w < ACTIVE_MIN:
            act = min(ACTIVE_MIN, room / 2)
            w = (room - act) / (n - 1)
        out, x = [], float(HOME)
        for i in range(n):
            k = act if i == self.current else w
            out.append(QRectF(x, 5, k, H - 5))
            x += k
        return out

    def _plus(self):
        r = self.rects()
        return QRectF((r[-1].right() if r else HOME) + 4, 9, 28, 28)

    def _has_close(self, i, r):
        return r.width() >= 64 or (i == self.current and r.width() >= 40)

    def _close_rect(self, r):
        return QRectF(r.right() - 30, r.center().y() - 10.5, 18, 18)

    def _at(self, pos):
        if pos.x() < HOME:
            return "home"
        for i, r in enumerate(self.rects()):
            if r.left() <= pos.x() < r.right():
                return i
        return "plus" if self._plus().contains(pos) else None

    def paintEvent(self, _):
        p, c = QPainter(self), theme.c
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        def pill(r, tint):
            """Sticlă subțire sub cursor."""
            glass.pane(p, r, min(12, r.height() / 2, r.width() / 2), tint)

        def glyph(code, r, color, size):
            p.drawPixmap(QPointF(r.center().x() - size / 2, r.center().y() - size / 2),
                         theme.pixmap(code, color, size, self.devicePixelRatioF()))
        home = QRectF(9, 8, 34, 32)
        if self.current < 0:
            pill(home, c["glass"])
        elif self.hover == "home":
            pill(home, 60)
        glyph(0xE80F, home, c["accent"] if self.current < 0 else c["text"], 17)

        for i, r in enumerate(self.rects()):
            title, _, dirty = self.items[i]
            active = i == self.current
            if active:
                q = r.adjusted(2, 3, -2, -6) if r.width() > 12 else r
                k = min(15, q.width() / 2, q.height() / 2)
                glass.shadow(p, q, k, 5)
                glass.pane(p, q, k, min(255, c["glass"] + 40))
            else:
                if i == self.hover:
                    pill(r.adjusted(2, 3, -2, -6) if r.width() > 6 else r, 60)
                elif i + 1 != self.current:
                    line = QColor(c["muted"])
                    line.setAlpha(60)
                    p.setPen(QPen(line, 1))
                    p.drawLine(QPointF(r.right(), 17), QPointF(r.right(), H - 15))
            x, right = r.left() + 14, r.right() - 10
            if r.width() >= 100 or 16 <= r.width() < 44:
                box = QRectF(x if r.width() >= 100 else r.center().x() - 7, r.center().y() - 9.5, 14, 16)
                glyph(0xEA90, box, "#f0468f", min(15, int(r.width()) - 2))
                x += 22
            if self._has_close(i, r):
                k = self._close_rect(r)
                right = k.left() - 3
                if i == self.hover and self.on_close:
                    pill(k, 120)
                if dirty and not (i == self.hover and self.on_close):
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QColor(c["accent"]))
                    p.drawEllipse(k.center(), 4, 4)
                elif active or i == self.hover:
                    glyph(0xE8BB, k, c["muted"], 10)
            if r.width() < 16 and not active:  # foarte multe file: o pagină minusculă pentru fiecare
                k = min(7.0, r.width() - 3)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(c["accent"] if dirty or i == self.hover else c["off"]))
                p.drawRoundedRect(QRectF(r.center().x() - k / 2, r.center().y() - 5, k, 10), 1.5, 1.5)
            elif dirty and not self._has_close(i, r):
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(c["accent"]))
                p.drawEllipse(QPointF(r.center().x(), H - 8), 2, 2)
            if r.width() >= 44:
                p.setPen(QColor(c["text"] if active else c["muted"]))
                box = QRectF(x, r.top() - 1.5, right - x, r.height())
                p.drawText(box, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                           p.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, int(box.width())))
        plus = self._plus()
        if self.hover == "plus":
            pill(plus, 60)
        glyph(0xE710, plus, c["text"], 13)

    def mouseMoveEvent(self, e):
        pos = e.position()
        if self.press is not None and e.buttons() & Qt.MouseButton.LeftButton:
            i, x0 = self.press
            j = self._at(pos)
            if isinstance(j, int) and j != i and abs(pos.x() - x0) > 12:
                self.moved.emit(i, j)
                self.press = (j, pos.x())
            return
        h = self._at(pos)
        rs = self.rects()
        close = isinstance(h, int) and self._has_close(h, rs[h]) and self._close_rect(rs[h]).contains(pos)
        if h != self.hover or close != self.on_close:
            if h != self.hover:
                tip = {"home": "Home", "plus": "Open PDF (Ctrl+O)"}.get(h) if not isinstance(h, int) \
                    else f"{self.items[h][0]}\n{self.items[h][1]}"
                QToolTip.showText(e.globalPosition().toPoint(), tip or "", self)
            self.hover, self.on_close = h, close
            self.update()

    def leaveEvent(self, _):
        self.hover, self.on_close = None, False
        self.update()

    def mousePressEvent(self, e):
        h = self._at(e.position())
        if e.button() == Qt.MouseButton.LeftButton:
            if h == "home":
                self.activated.emit(-1)
            elif h == "plus":
                self.newTab.emit()
            elif isinstance(h, int):
                r = self.rects()[h]
                if self._has_close(h, r) and self._close_rect(r).contains(e.position()):
                    self.closed.emit(h)
                else:
                    self.activated.emit(h)
                    self.press = (h, e.position().x())

    def mouseReleaseEvent(self, e):
        self.press = None
        if e.button() == Qt.MouseButton.MiddleButton:
            h = self._at(e.position())
            if isinstance(h, int):
                self.closed.emit(h)
