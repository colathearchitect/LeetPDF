# SPDX-FileCopyrightText: 2026 colathearchitect
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Desenează logo-ul LeetPDF: un L din două foi, pe o placă de sticlă colorată. Creează app.ico și ui/logo.png."""
import io
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from PySide6.QtCore import QBuffer, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath, QPen

ROOT = Path(__file__).resolve().parent


def rounded(r, k):
    p = QPainterPath()
    p.addRoundedRect(r, k, k)
    return p


def sheet(r, k, fold):
    """Foaie cu colțul din dreapta-sus îndoit."""
    p = rounded(r, k)
    cut = QPainterPath()
    cut.addPolygon([QPointF(r.right() - fold, r.top() - 1), QPointF(r.right() + 1, r.top() - 1),
                    QPointF(r.right() + 1, r.top() + fold)])
    cut.closeSubpath()
    return p.subtracted(cut)


def rgb(h):
    return np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)], np.float32) / 255


def glass_tile(n, small):
    """Placă groasă de sticlă colorată: refractă culorile la margini, are muchii luminoase și e puțin transparentă."""
    im = QImage(n, n, QImage.Format.Format_ARGB32)
    im.fill(0)
    p = QPainter(im)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(n / 512, n / 512)
    m = 4 if small else 20
    p.fillPath(rounded(QRectF(m, m, 512 - 2 * m, 512 - 2 * m), 118), QColor("white"))
    p.end()
    mask = np.frombuffer(im.constBits(), np.uint8).reshape(n, n, 4)[..., 3].astype(np.float32) / 255
    k = n / 512
    y, x = np.mgrid[0:n, 0:n].astype(np.float32) / k

    def mix(img, c, a):
        return img * (1 - a[..., None]) + rgb(c) * a[..., None]

    def spot(cx, cy, r, a):
        return a * np.exp(-((x - cx) ** 2 + (y - cy) ** 2) / (2 * r * r))
    def relief(shape, bevel):
        """Distanța până la margine și înclinarea suprafeței: marginea e un sfert de cerc."""
        d = cv2.distanceTransform((shape > .5).astype(np.uint8), cv2.DIST_L2, 5) / k
        e = np.clip(d / bevel, 0, 1)
        h = cv2.GaussianBlur((np.sqrt(1 - (1 - e) ** 2) * bevel * k).astype(np.float32), (0, 0), 2.5 * k)
        gy, gx = np.gradient(h)
        norm = np.sqrt(1 + gx * gx + gy * gy)
        return d, gx / norm, gy / norm

    def bend(img, nx, ny, power):
        """Refracție; roșul și albastrul se îndoaie diferit, ca într-o lentilă groasă."""
        out = [cv2.remap(img[..., c].astype(np.float32), ((x + nx * power * q) * k).astype(np.float32),
                         ((y + ny * power * q) * k).astype(np.float32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
               for c, q in enumerate((.8, 1, 1.22))]
        return np.dstack(out)
    # culorile curg: degradeul e ondulat înainte de a fi privit prin sticlă
    u = x + 46 * np.sin(y / 88 + .6) + 18 * np.sin((x + y) / 60)
    v = y + 46 * np.sin(x / 96 + 2.2) + 18 * np.sin((x - y) / 66)
    t = np.clip((u + v - 60) / 904, 0, 1)
    stops = ("#ffa56b", "#ff6a6f", "#f5358c", "#a637e0", "#4a2df5")
    img = np.dstack([np.interp(t, (0, .22, .45, .7, 1), [rgb(c)[i] for c in stops]) for i in range(3)])
    img = mix(img, "#ffd9b0", spot(105, 95, 70, .8))
    img = mix(img, "#7a5cff", spot(440, 130, 70, .6))
    img = mix(img, "#ff4fa0", spot(100, 430, 70, .6))
    bevel = 44 if small else 92
    d, nx, ny = relief(mask, bevel)
    img = bend(img, nx, ny, 260)
    lit = .6 * nx + .8 * ny                                   # lumina vine din stânga-sus
    edge = np.clip(1 - d / bevel, 0, 1)
    img *= (1 - .5 * np.clip(-lit, 0, 1) ** 1.5 * (1 - np.exp(-(d / 12) ** 2)))[..., None]          # umbra din grosime
    img = mix(img, "#ff9ad0", spot(405, 415, 60, .55) * (1 - edge * .5))                            # lumina adunată în colțul opus

    def step(a, lo, hi):
        q = np.clip((a - lo) / (hi - lo), 0, 1)
        return q * q * (3 - 2 * q)
    band = np.exp(-((d - 25) / 9) ** 2)                       # reflexii tăiate, care urmăresc colțurile
    shine = band * step(lit, .42, .62) * .95
    shine += np.exp(-((d - 20) / 5) ** 2) * step(-lit, .5, .72) * .8
    shine += np.exp(-((d - 4) / 3) ** 2) * (.35 + .65 * step(np.abs(lit), .2, .7))
    shine += np.clip(lit, 0, 1) ** 2 * .3
    img = mix(img, "#ffffff", np.clip(shine * (.55 if small else 1), 0, 1))
    if not small:  # talpa literei e o lentilă: îndoaie și ea ce se vede prin ea; toată litera lasă o umbră colorată
        def shape(path):
            a = QImage(n, n, QImage.Format.Format_ARGB32)
            a.fill(0)
            q = QPainter(a)
            q.scale(k, k)
            q.fillPath(path, QColor("white"))
            q.end()
            return np.frombuffer(a.constBits(), np.uint8).reshape(n, n, 4)[..., 3].astype(np.float32) / 255
        foot, stem = shape(rounded(QRectF(142, 292, 246, 112), 26)), shape(sheet(QRectF(142, 104, 128, 300), 26, 50))
        both = np.maximum(foot, stem)
        sh = cv2.GaussianBlur(np.roll(both, (round(16 * k), round(6 * k)), (0, 1)), (0, 0), 15 * k) * (1 - both)
        img = mix(img, "#4a0a6e", sh * .5)
        _, fx, fy = relief(foot, 34)
        img = img * (1 - foot[..., None]) + bend(img, fx, fy, 95) * foot[..., None]
    alpha = mask * (1 if small else np.clip(.9 + .1 * np.hypot(nx, ny), 0, 1))
    data = (np.dstack([np.clip(img, 0, 1), alpha]) * 255 + .5).astype(np.uint8)
    return QImage(data.tobytes(), n, n, n * 4, QImage.Format.Format_RGBA8888).copy()


def draw(size, small=False):
    im = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    im.fill(0)
    p = QPainter(im)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 512, size / 512)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.drawImage(QRectF(0, 0, 512, 512), glass_tile(max(size, 512), small))
    # foaia orizontală (talpa literei), apoi cea verticală peste ea
    foot, stem = QRectF(142, 292, 246, 112), QRectF(142, 104, 128, 300)
    for r, a, b, fold in ((foot, 175, 105, 0), (stem, 250, 215, 50)):
        path = sheet(r, 26, fold) if fold else rounded(r, 26)
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, QColor(255, 255, 255, 255 if small else a))
        g.setColorAt(1, QColor(255, 255, 255, 235 if small and fold else 190 if small else b))
        p.fillPath(path, g)
        if not small:
            p.setPen(QPen(QColor(255, 255, 255, 235), 4))
            p.drawPath(path)
    flap = QPainterPath()
    flap.addPolygon([QPointF(220, 104), QPointF(270, 154), QPointF(220, 154)])
    flap.closeSubpath()
    p.fillPath(flap, QColor(232, 70, 140, 150))
    if not small:  # rânduri de text, abia vizibile prin sticlă
        p.setPen(QPen(QColor(190, 50, 150, 95), 11, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for y, x in ((196, 240), (232, 240), (268, 215)):
            p.drawLine(QPointF(172, y), QPointF(x, y))
    p.end()
    b = QBuffer()
    b.open(QBuffer.OpenModeFlag.WriteOnly)
    im.save(b, "PNG")
    return Image.open(io.BytesIO(bytes(b.data()))).convert("RGBA")


if __name__ == "__main__":
    app = QGuiApplication([])
    big = draw(1024)
    big.resize((512, 512), Image.LANCZOS).save(ROOT.parent / "src" / "leetpdf" / "ui" / "logo.png")
    ims = [draw(s * 4, s <= 32).resize((s, s), Image.LANCZOS) for s in (16, 20, 24, 32, 48, 64, 128, 256)]
    ims[-1].save(ROOT / "app.ico", sizes=[i.size for i in ims], append_images=ims[:-1])
