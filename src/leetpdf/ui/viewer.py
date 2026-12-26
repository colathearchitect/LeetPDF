# SPDX-FileCopyrightText: 2026 colathearchitect
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Vizualizator continuu pe tiles + ștampile mutabile, selecții, evidențieri."""
from __future__ import annotations

import bisect
import math
from collections import OrderedDict

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap, QTransform
from PySide6.QtWidgets import QAbstractScrollArea

from ..core.render import TILE, RenderPool, Tile
from . import glass
from .theme import theme

GAP = 14
FULL = 96 / 72            # 100%: un centimetru din pagină = un centimetru pe ecran, ca în Acrobat și Chrome
PREVIEW = 180           # lățimea previzualizării (folosită și ca miniatură)
MEM = 400 * 1024 * 1024
SNAP = 7                # pixeli
ACCENT = QColor(90, 61, 245)


class Viewer(QAbstractScrollArea):
    tileReady = Signal(int, object, int, int, object, object)
    pageChanged = Signal(int)
    zoomChanged = Signal(float)
    previewReady = Signal(int)
    areaSelected = Signal(int, tuple)
    pointClicked = Signal(int, float, float)
    lineClicked = Signal(int, dict)
    needLines = Signal(int)
    stampsEdited = Signal()
    stampMenu = Signal(object, object)
    stampOpened = Signal(object)
    soloMoved = Signal()          # mouse mișcat pe ecran complet
    soloLeft = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pool = RenderPool(lambda *a: self.tileReady.emit(*a))
        self.tileReady.connect(self._on_tile)
        self.sizes: list = []
        self.offsets: list = []
        self.zoom, self.fit = FULL, None
        self.insets = (0, 0, 0, 0)   # stânga, sus, dreapta, jos: zona acoperită de panourile de sticlă
        self.solo = False            # ecran complet: o singură pagină, cât ecranul
        self.wheel = 0
        self._back = None
        self.gen = 0
        self.cache: OrderedDict = OrderedDict()
        self.bytes = 0
        self.previews: dict[int, QPixmap] = {}
        self.old_scale = None
        self.errors: dict[int, str] = {}
        self.thumbs_wanted: list[int] = []
        self.mode = "select"
        self.stamps: list = []
        self.stamp_pixmap = lambda s: None
        self.selected = None
        self.hits: list = []
        self.hit = -1
        self.lines: dict = {}
        self.hover = None
        self.drag = None
        self.guides: list = []
        self.area = None
        self._page = -1
        self.timer = QTimer(self, singleShot=True, interval=0)
        self.timer.timeout.connect(self._request)
        self.hang = QTimer(self, interval=5000)
        self.hang.timeout.connect(self.pool.kill_hung)
        self.hang.start()
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.verticalScrollBar().setSingleStep(60)
        self.setFrameShape(self.Shape.NoFrame)

    # ---------- document ----------

    def show_doc(self, path, password, sizes, keep=False):
        self.gen = self.pool.set_doc(path, password)
        self.sizes = sizes
        self.cache.clear()
        self.bytes = 0
        self.errors.clear()
        self.lines.clear()
        self.hover = self.area = self.drag = None
        self.hits, self.hit = [], -1
        self.previews.clear()
        if not keep:
            self.selected = None
            self._page = -1
        if not keep:  # un document deschis începe mereu la 100%
            self.zoom, self.fit, self.old_scale = FULL, None, None
        self._layout()
        if not keep:
            self.verticalScrollBar().setValue(0)
        self._moved()
        if not keep:
            self.horizontalScrollBar().setValue(0)  # 0 = pagina centrată

    def clear_doc(self):
        self.gen = self.pool.set_doc(None)  # tile-urile întârziate ale documentului vechi sunt ignorate

    def _layout(self):
        if not self.sizes:
            self.offsets = [0]
            self.verticalScrollBar().setRange(0, 0)
            self.horizontalScrollBar().setRange(0, 0)
            return
        if self.solo:
            self._page = i = max(0, min(self._page, len(self.sizes) - 1))
            (w, h), W, H = self.sizes[i], self.viewport().width(), self.viewport().height()
            self.zoom = max(0.01, min(8, W / w, H / h))
            self.offsets = [(H - h * self.zoom) / 2] * len(self.sizes)
            self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            for b in (self.verticalScrollBar(), self.horizontalScrollBar()):
                b.setRange(0, 0)
            return
        left, top, right, bottom = self.insets
        vw = max(50, self.viewport().width() - left - right - 2 * GAP)
        vh = max(50, self.viewport().height() - top - bottom - 2 * GAP)
        w, h = self.sizes[max(0, min(self._page, len(self.sizes) - 1))]
        if self.fit == "width":
            self.zoom = max(0.05, min(8, vw / max(s[0] for s in self.sizes[:200])))
        elif self.fit == "page":
            self.zoom = max(0.05, min(8, vw / w, vh / h))
        y, self.offsets = top + GAP, []
        for _, ph in self.sizes:
            self.offsets.append(y)
            y += ph * self.zoom + GAP
        v, h, view = self.verticalScrollBar(), self.horizontalScrollBar(), self.viewport()
        v.setPageStep(view.height())
        v.setRange(0, max(0, int(y + bottom - view.height())))
        # bara orizontală ține de tot documentul, ca să nu apară și să dispară la derulare
        wide = self._spill(max(s[0] for s in self.sizes)) > 0
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn if wide else Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        h.setPageStep(max(1, self._room()))
        h.setSingleStep(40)
        self.zoomChanged.emit(self.zoom)

    def set_solo(self, on):
        """Pornește sau oprește ecranul complet; la ieșire revin mărirea de dinainte și pagina la care s-a ajuns."""
        if on == self.solo or not self.sizes:
            return
        page = self.page
        if on:
            self.before = self.zoom, self.fit
            self.selected = self.area = self.drag = self.old_scale = None
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        else:
            self.zoom, self.fit = self.before
            self.old_scale = None
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.solo, self._page = on, page
        self._layout()
        if not on:
            self.go_to(page)
            self.horizontalScrollBar().setValue(0)
        self._moved()

    def _room(self):
        """Lățimea liberă dintre panouri."""
        return self.viewport().width() - (0 if self.solo else self.insets[0] + self.insets[2])

    def _spill(self, w) -> int:
        """Cât se poate deplasa lateral, față de centru, o pagină de lățimea w. Nemărită și încăpând în fereastră: deloc."""
        if self.zoom <= FULL + 1e-6 and w * self.zoom <= self.viewport().width():
            return 0
        extra = w * self.zoom - self._room()
        return math.ceil(extra / 2) + GAP if extra > 0 else 0

    def _centered(self, i):
        return (0 if self.solo else self.insets[0]) + (self._room() - self.sizes[i][0] * self.zoom) / 2

    def resizeEvent(self, e):
        top = self._anchor()
        self._layout()
        self._restore(top)
        self._moved()

    def set_insets(self, *insets):
        if insets != self.insets:
            top = self._anchor(self.insets[1])
            self.insets = insets
            if self.sizes:
                self._layout()
                self._restore(top and (top[0], top[1], insets[1]))
                self._moved()

    def _anchor(self, y=0):
        if not self.sizes or not self.offsets or self.solo:
            return None
        Y = self.verticalScrollBar().value() + y
        i = max(0, bisect.bisect_right(self.offsets, Y) - 1)
        return i, (Y - self.offsets[i]) / self.zoom, y

    def _restore(self, a):
        if a and a[0] < len(self.offsets):
            self.verticalScrollBar().setValue(int(self.offsets[a[0]] + a[1] * self.zoom - a[2]))

    def set_zoom(self, z, fit=None, at=None):
        if not self.sizes or self.solo:
            return
        a = self._anchor(at.y() if at else self.insets[1])
        h, i = self.horizontalScrollBar(), a[0]
        hx = at.x() if at else self.insets[0] + self._room() / 2
        rel = (hx - self._centered(i) + self._shift(i)) / self.zoom  # punctul din pagină care rămâne pe loc
        self.old_scale, self.fit = self._scale(), fit
        self.zoom = max(0.05, min(8.0, z))
        self._layout()
        self._restore(a)
        self._moved()
        h.setValue(round(self._centered(i) + rel * self.zoom - hx))

    def _shift(self, i):
        """Deplasarea laterală a paginii: o pagină care încape stă mereu în centru."""
        m = self._spill(self.sizes[i][0])
        return max(-m, min(m, self.horizontalScrollBar().value()))

    def go_to(self, page, y=0.0):
        if self.solo:
            if 0 <= page < len(self.sizes) and page != self._page:
                self._page, self.old_scale = page, None
                self._layout()
                self.pageChanged.emit(page)
                self._moved()
            return
        if 0 <= page < len(self.offsets):
            self.verticalScrollBar().setValue(int(self.offsets[page] - self.insets[1] - GAP + y * self.zoom))

    @property
    def page(self):
        return max(0, self._page)

    def scrollContentsBy(self, dx, dy):
        self._moved()

    def _moved(self):
        if self.sizes and not self.solo:
            mid = self.verticalScrollBar().value() + self.viewport().height() * 0.4
            p = max(0, bisect.bisect_right(self.offsets, mid) - 1)
            if self.verticalScrollBar().value() == 0:
                p = 0
            if p != self._page:
                self._page = p
                self.pageChanged.emit(p)
                if self.mode == "edit":
                    self.needLines.emit(p)
            m = max((self._spill(self.sizes[i][0]) for i in self._visible()), default=0)
            if m != self.horizontalScrollBar().maximum():
                self.horizontalScrollBar().setRange(-m, m)
        self.timer.start()
        self.viewport().update()

    # ---------- tiles ----------

    def _scale(self):
        return round(self.zoom * self.devicePixelRatioF(), 4)

    def _visible(self):
        if not self.sizes:
            return []
        if self.solo:
            return [self.page]
        top = self.verticalScrollBar().value()
        a = max(0, bisect.bisect_right(self.offsets, top) - 1)
        b = bisect.bisect_left(self.offsets, top + self.viewport().height())
        return list(range(a, min(b, len(self.sizes))))

    def page_rect(self, i) -> QRectF:
        w, h = self.sizes[i][0] * self.zoom, self.sizes[i][1] * self.zoom
        x = self._centered(i) - self._shift(i)
        return QRectF(round(x), round(self.offsets[i] - self.verticalScrollBar().value()), w, h)

    def _tiles(self, i, scale, clip=None):
        W, H = math.ceil(self.sizes[i][0] * scale - 1e-3), math.ceil(self.sizes[i][1] * scale - 1e-3)
        x0 = y0 = 0
        x1, y1 = W, H
        if clip is not None:
            x0, y0 = max(0, int(clip.left())), max(0, int(clip.top()))
            x1, y1 = min(W, int(clip.right()) + 1), min(H, int(clip.bottom()) + 1)
        for y in range(y0 // TILE * TILE, y1, TILE):
            for x in range(x0 // TILE * TILE, x1, TILE):
                yield Tile(i, scale, x, y, min(TILE, W - x), min(TILE, H - y))

    def _preview_tile(self, i):
        w, h = self.sizes[i]
        s = round(min(PREVIEW / w, PREVIEW * 2 / h), 4)
        return Tile(i, s, 0, 0, math.ceil(w * s), math.ceil(h * s))

    def _clip(self, i):
        dpr = self.devicePixelRatioF()
        r = self.page_rect(i)
        v = QRectF(self.viewport().rect()).intersected(r).translated(-r.topLeft())
        return QRectF(v.x() * dpr, v.y() * dpr, v.width() * dpr, v.height() * dpr)

    def _request(self):
        if not self.sizes:
            return
        vis, scale, want = self._visible(), self._scale(), []
        for i in vis:
            want += [t for t in self._tiles(i, scale, self._clip(i)) if t not in self.cache]
        # întâi o schiță rapidă dacă pagina abia a apărut, apoi detaliile
        want[:0] = [self._preview_tile(i) for i in vis if i not in self.previews]
        if vis:
            for i in (vis[-1] + 1, vis[0] - 1):  # preîncarcă paginile vecine
                if 0 <= i < len(self.sizes) and self.sizes[i][0] * scale < 4000:
                    want += [t for t in self._tiles(i, scale) if t not in self.cache]
        want += [self._preview_tile(i) for i in self.thumbs_wanted if i < len(self.sizes) and i not in self.previews]
        self.pool.request([t for t in dict.fromkeys(want) if t.page not in self.errors])

    def want_thumbs(self, pages):
        self.thumbs_wanted = pages
        self.timer.start()

    def _on_tile(self, gen, t, w, h, data, err):
        if gen != self.gen:
            return
        if err:
            self.errors[t.page] = err
            self.previewReady.emit(t.page)
        else:
            pm = QPixmap.fromImage(QImage(data, w, h, w * 3, QImage.Format.Format_RGB888))
            if t.x == t.y == 0 and t == self._preview_tile(t.page):
                self.previews[t.page] = pm
                if len(self.previews) > 1500:
                    self.previews.pop(next(iter(self.previews)))
                self.previewReady.emit(t.page)
            else:
                self.cache[t] = pm
                self.bytes += w * h * 4
                while self.bytes > MEM:
                    k, _ = self.cache.popitem(last=False)
                    self.bytes -= k.w * k.h * 4
        self.viewport().update()

    # ---------- desenare ----------

    def paintEvent(self, _):
        p = QPainter(self.viewport())
        self._back = None
        if self.solo:
            p.fillRect(self.viewport().rect(), QColor("#0b0a12"))
        else:
            glass.paint_wallpaper(self.viewport(), p)
        if not self.sizes:
            return
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        scale, dpr = self._scale(), self.devicePixelRatioF()
        for i in self._visible():
            r = self.page_rect(i)
            for k in (3, 2, 1):  # umbră fină
                p.fillRect(r.adjusted(-k, -k + 1, k, k + 1), QColor(0, 0, 0, 14))
            p.fillRect(r, Qt.GlobalColor.white)
            if i in self.errors:
                p.setPen(QColor(150, 40, 40))
                p.drawText(r, Qt.AlignmentFlag.AlignCenter, f"Page {i + 1} is damaged and cannot be displayed")
                continue
            tiles = list(self._tiles(i, scale, self._clip(i)))
            if any(t not in self.cache for t in tiles):
                if i in self.previews:
                    p.drawPixmap(r, self.previews[i], QRectF(self.previews[i].rect()))
                if self.old_scale:
                    self._paint_tiles(p, r, self._tiles(i, self.old_scale, self._rescaled(i)), self.zoom / self.old_scale)
            self._paint_tiles(p, r, tiles, 1 / dpr)
            self._overlay(p, i, r)
        p.setPen(QPen(QColor(230, 40, 140), 1, Qt.PenStyle.DashLine))
        for a, b in self.guides:
            p.drawLine(a, b)
        if self.solo:
            return
        for y in range(10):  # pagina se topeste sub marginea de sus, fara taietura dreapta
            p.setOpacity(1 - y / 10)
            glass.paint_wallpaper(self.viewport(), p, QRect(0, y, self.viewport().width(), 1))

    def backdrop(self):
        """Ce se vede sub panouri: (micșorat de 4 ori, estompat). Refăcut o dată pe cadru, din miniaturi."""
        if self._back is None:
            w, h = max(1, self.width() // 4), max(1, self.height() // 4)
            im = QImage(w, h, QImage.Format.Format_RGB32)
            p = QPainter(im)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.scale(w / max(1, self.width()), h / max(1, self.height()))
            glass.paint_wallpaper(self.viewport(), p)
            for i in self._visible():
                r = self.page_rect(i)
                p.fillRect(r.adjusted(-2, -1, 2, 3), QColor(0, 0, 0, 40))
                p.fillRect(r, Qt.GlobalColor.white)
                if i in self.previews:
                    p.drawPixmap(r, self.previews[i], QRectF(self.previews[i].rect()))
            p.end()
            smooth = Qt.TransformationMode.SmoothTransformation
            keep = Qt.AspectRatioMode.IgnoreAspectRatio
            soft = im.scaled(max(1, w // 5), max(1, h // 5), keep, smooth).scaled(max(1, w // 2), max(1, h // 2), keep, smooth)
            self._back = im, soft
        return self._back

    def _rescaled(self, i):
        k = self.old_scale / self._scale()
        c = self._clip(i)
        return QRectF(c.x() * k, c.y() * k, c.width() * k, c.height() * k)

    def _paint_tiles(self, p, r, tiles, k):
        for t in tiles:
            pm = self.cache.get(t)
            if pm is not None:
                self.cache.move_to_end(t)
                p.drawPixmap(QRectF(r.x() + t.x * k, r.y() + t.y * k, t.w * k, t.h * k), pm, QRectF(pm.rect()))

    def to_view(self, i, rect) -> QRectF:
        r, z = self.page_rect(i), self.zoom
        return QRectF(r.x() + rect[0] * z, r.y() + rect[1] * z, (rect[2] - rect[0]) * z, (rect[3] - rect[1]) * z)

    def _overlay(self, p, i, r):
        for k, (pg, rect) in enumerate(self.hits):
            if pg == i:
                p.fillRect(self.to_view(i, rect), QColor(255, 140, 0, 130) if k == self.hit else QColor(255, 230, 0, 90))
        if self.mode == "edit" and self.hover and self.hover[0] == i:
            p.setPen(QPen(ACCENT, 1))
            p.drawRect(self.to_view(i, self.hover[1]["rect"]).adjusted(-2, -1, 2, 1))
        for s in self.stamps:
            if s.page != i:
                continue
            p.save()
            c = QPointF(r.x() + (s.x + s.w / 2) * self.zoom, r.y() + (s.y + s.h / 2) * self.zoom)
            w, h = s.w * self.zoom, s.h * self.zoom
            p.translate(c)
            p.rotate(s.angle)
            box = QRectF(-w / 2, -h / 2, w, h)
            pm = self.stamp_pixmap(s)
            if pm is not None:
                p.drawPixmap(box, pm, QRectF(pm.rect()))
            if s is self.selected:
                p.setPen(QPen(ACCENT if not s.locked else QColor(130, 130, 130), 1.5, Qt.PenStyle.DashLine))
                p.drawRect(box)
                if not s.locked:
                    p.setPen(QPen(ACCENT, 1.5))
                    p.setBrush(Qt.GlobalColor.white)
                    p.drawLine(QPointF(0, -h / 2), QPointF(0, -h / 2 - 22))
                    p.drawEllipse(QPointF(0, -h / 2 - 22), 5, 5)
                    p.drawRect(QRectF(w / 2 - 5, h / 2 - 5, 10, 10))
            p.restore()
        if self.area and self.area[0] == i:
            q = QRectF(self.area[1], self.area[2]).normalized()
            col = QColor(0, 0, 0, 150) if self.mode == "redact" else QColor(20, 115, 230, 50)
            p.fillRect(q, col)
            p.setPen(QPen(ACCENT, 1))
            p.drawRect(q)

    # ---------- interacțiune ----------

    def set_mode(self, mode):
        self.mode = mode
        self.hover = self.area = None
        if mode == "edit":
            self.needLines.emit(self.page)
        self.viewport().setCursor({"hand": Qt.CursorShape.OpenHandCursor, "edit": Qt.CursorShape.IBeamCursor,
                                   "select": Qt.CursorShape.ArrowCursor}.get(mode, Qt.CursorShape.CrossCursor))
        self.viewport().update()

    def _locate(self, pos):
        for i in self._visible():
            r = self.page_rect(i)
            if r.contains(pos):
                return i, (pos.x() - r.x()) / self.zoom, (pos.y() - r.y()) / self.zoom
        return None

    def _local(self, s, pos):
        """Punctul în sistemul ștampilei (centru, nerotit), în pixeli."""
        r = self.page_rect(s.page)
        c = QPointF(r.x() + (s.x + s.w / 2) * self.zoom, r.y() + (s.y + s.h / 2) * self.zoom)
        return QTransform().rotate(-s.angle).map(QPointF(pos) - c), c

    def _hit_stamp(self, pos):
        order = ([self.selected] if self.selected in self.stamps else []) + self.stamps[::-1]
        for s in order:
            if s.page >= len(self.sizes):
                continue
            q, _ = self._local(s, pos)
            w, h = s.w * self.zoom / 2, s.h * self.zoom / 2
            if s is self.selected and not s.locked:
                if abs(q.x() - w) < 9 and abs(q.y() - h) < 9:
                    return s, "size"
                if math.hypot(q.x(), q.y() + h + 22) < 10:
                    return s, "turn"
            if abs(q.x()) <= w and abs(q.y()) <= h:
                return s, "move"
        return None, None

    def mousePressEvent(self, e):
        pos = e.position()
        if self.solo:
            if e.button() == Qt.MouseButton.LeftButton:
                self.go_to(self.page + 1)
            return
        if e.button() == Qt.MouseButton.MiddleButton or (self.mode == "hand" and e.button() == Qt.MouseButton.LeftButton):
            self.drag = ("pan", pos, self.horizontalScrollBar().value(), self.verticalScrollBar().value())
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        s, what = self._hit_stamp(pos) if self.mode in ("select", "hand") else (None, None)
        if e.button() == Qt.MouseButton.RightButton:
            if s:
                self.selected = s
                self.viewport().update()
                self.stampMenu.emit(s, e.globalPosition().toPoint())
            return
        self.selected = s
        self.viewport().update()
        if s:
            if not s.locked:
                self.drag = (what, pos, s.to_dict(), False)
            return
        at = self._locate(pos)
        if not at:
            return
        if self.mode == "edit":
            if self.hover:
                self.lineClicked.emit(*self.hover)
        elif self.mode == "delimg":
            self.pointClicked.emit(*at)
        else:
            self.area = (at[0], pos, pos)

    def mouseDoubleClickEvent(self, e):
        if self.solo:
            self.mousePressEvent(e)
            return
        s, _ = self._hit_stamp(e.position())
        if s and self.mode in ("select", "hand"):
            self.drag = None
            self.stampOpened.emit(s)

    def mouseMoveEvent(self, e):
        pos = e.position()
        if self.solo:
            self.soloMoved.emit()
            return
        if self.drag and self.drag[0] == "pan":
            d = pos - self.drag[1]
            self.horizontalScrollBar().setValue(int(self.drag[2] - d.x()))
            self.verticalScrollBar().setValue(int(self.drag[3] - d.y()))
        elif self.drag:
            self._drag_stamp(pos, e.modifiers())
        elif self.area:
            r = self.page_rect(self.area[0])
            q = QPointF(min(max(pos.x(), r.left()), r.right()), min(max(pos.y(), r.top()), r.bottom()))
            self.area = (self.area[0], self.area[1], q)
        elif self.mode == "edit":
            at = self._locate(pos)
            new = None
            if at:
                if at[0] not in self.lines:
                    self.needLines.emit(at[0])
                for ln in self.lines.get(at[0]) or ():
                    a, b, c, d = ln["rect"]
                    if a - 2 <= at[1] <= c + 2 and b - 1 <= at[2] <= d + 1:
                        new = (at[0], ln)
                        break
            if new == self.hover:
                return
            self.hover = new
        else:
            if self.mode == "select":
                s, what = self._hit_stamp(pos)
                self.viewport().setCursor({"size": Qt.CursorShape.SizeFDiagCursor, "turn": Qt.CursorShape.PointingHandCursor,
                                           "move": Qt.CursorShape.SizeAllCursor}.get(what, Qt.CursorShape.ArrowCursor))
            return
        self.viewport().update()

    def _drag_stamp(self, pos, mods):
        what, start, d0, _ = self.drag
        s, z = self.selected, self.zoom
        free = bool(mods & Qt.KeyboardModifier.ControlModifier)
        self.guides = []
        if what == "move":
            x, y = d0["x"] + (pos.x() - start.x()) / z, d0["y"] + (pos.y() - start.y()) / z
            if not free:
                x, y = self._snap(s, x, y)
            s.x, s.y = x, y
        elif what == "turn":
            _, c = self._local(s, pos)
            a = math.degrees(math.atan2(pos.x() - c.x(), -(pos.y() - c.y())))
            near = round(a / 15) * 15
            s.angle = (near if not free and abs(a - near) < 4 else a) % 360
        else:  # colțul opus rămâne fix, și pe ștampile rotite
            q0 = QTransform().rotate(-d0["angle"]).map(pos - start)
            w, h = max(8, d0["w"] + q0.x() / z), max(8, d0["h"] + q0.y() / z)
            if s.image and not mods & Qt.KeyboardModifier.ShiftModifier:
                k = max(w / d0["w"], h / d0["h"])
                w, h = d0["w"] * k, d0["h"] * k
            t = QTransform().rotate(d0["angle"])
            c0 = QPointF(d0["x"] + d0["w"] / 2, d0["y"] + d0["h"] / 2)
            c = c0 + t.map(QPointF((w - d0["w"]) / 2, (h - d0["h"]) / 2))
            s.w, s.h, s.x, s.y = w, h, c.x() - w / 2, c.y() - h / 2
        self.drag = (what, start, d0, True)

    def _snap(self, s, x, y):
        W, H = self.sizes[s.page]
        r = self.page_rect(s.page)
        m = 28.35  # margine 10 mm
        others = [o for o in self.stamps if o.page == s.page and o is not s]
        out = []
        for v, size, full, axis in ((x, s.w, W, 0), (y, s.h, H, 1)):
            lines = [0, m, full / 2, full - m, full]
            for o in others:
                a, b = ((o.x, o.w), (o.y, o.h))[axis]
                lines += [a, a + b / 2, a + b]
            best = min(((abs(v + off - ln), ln - off, ln) for ln in lines for off in (0, size / 2, size)))
            if best[0] * self.zoom < SNAP:
                v = best[1]
                g = best[2] * self.zoom
                self.guides.append((QPointF(r.x() + g, r.top()), QPointF(r.x() + g, r.bottom())) if axis == 0
                                   else (QPointF(r.left(), r.y() + g), QPointF(r.right(), r.y() + g)))
            out.append(v)
        return out

    def mouseReleaseEvent(self, e):
        d, self.drag, self.guides = self.drag, None, []
        if d and d[0] == "pan":
            self.set_mode(self.mode)
        elif d and d[3]:
            self.stampsEdited.emit()
        elif self.area:
            i, a, b = self.area
            self.area = None
            q, r = QRectF(a, b).normalized(), self.page_rect(i)
            if q.width() > 4 and q.height() > 4:
                z = self.zoom
                self.areaSelected.emit(i, ((q.left() - r.x()) / z, (q.top() - r.y()) / z,
                                           (q.right() - r.x()) / z, (q.bottom() - r.y()) / z))
        self.viewport().update()

    def wheelEvent(self, e):
        if self.solo:
            self.wheel += e.angleDelta().y()
            if abs(self.wheel) >= 120:  # un pas de rotiță = o pagină; touchpad-ul adună pași mici
                self.go_to(self.page + (1 if self.wheel < 0 else -1))
                self.wheel = 0
            return
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.set_zoom(self.zoom * 1.0015 ** e.angleDelta().y(), at=e.position())
        else:
            super().wheelEvent(e)

    def keyPressEvent(self, e):
        s, k = self.selected, e.key()
        if self.solo:
            K = Qt.Key
            step = {K.Key_Right: 1, K.Key_Down: 1, K.Key_PageDown: 1, K.Key_Space: 1, K.Key_Return: 1,
                    K.Key_Left: -1, K.Key_Up: -1, K.Key_PageUp: -1, K.Key_Backspace: -1}.get(k)
            if step:
                self.go_to(self.page + step)
            elif k in (K.Key_Home, K.Key_End):
                self.go_to(0 if k == K.Key_Home else len(self.sizes) - 1)
            elif k == K.Key_Escape:
                self.soloLeft.emit()
            return
        step = 10 if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
        moves = {Qt.Key.Key_Left: (-step, 0), Qt.Key.Key_Right: (step, 0), Qt.Key.Key_Up: (0, -step), Qt.Key.Key_Down: (0, step)}
        if s and s in self.stamps and not s.locked and k in moves:
            s.x += moves[k][0]
            s.y += moves[k][1]
            self.stampsEdited.emit()
            self.viewport().update()
        elif s and s in self.stamps and not s.locked and k == Qt.Key.Key_Delete:
            self.stamps.remove(s)
            self.selected = None
            self.stampsEdited.emit()
            self.viewport().update()
        elif k == Qt.Key.Key_Escape:
            self.selected = None
            self.set_mode("select")
        elif k == Qt.Key.Key_Home:
            self.go_to(0)
        elif k == Qt.Key.Key_End:
            self.go_to(len(self.sizes) - 1)
        else:
            super().keyPressEvent(e)
