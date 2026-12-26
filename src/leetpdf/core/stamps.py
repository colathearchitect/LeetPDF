# SPDX-FileCopyrightText: 2026 colathearchitect
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Ștampile: imagine transparentă și/sau text dinamic, plasate în coordonatele paginii afișate."""
from __future__ import annotations

import hashlib
import math
import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np

from . import paths


@dataclass
class Stamp:
    page: int = 0
    x: float = 50      # colțul stânga-sus, puncte (1/72"), pagina așa cum se vede
    y: float = 50
    w: float = 150
    h: float = 60
    angle: float = 0   # grade, sens orar, în jurul centrului
    image: str | None = None
    text: str = ""     # {date} {date:%d/%m/%y} {time} {n:04} {page} {pages} {code} {file}
    color: tuple = (0.75, 0.05, 0.05)
    border: bool = False
    locked: bool = False
    number: int = 1
    id: str = field(default_factory=lambda: uuid.uuid4().hex)

    def to_dict(self):
        return asdict(self)

    @staticmethod
    def from_dict(d):
        keys = Stamp.__dataclass_fields__
        s = Stamp(**{k: v for k, v in d.items() if k in keys})
        s.color = tuple(s.color)
        return s


def clean_image(src, white_to_alpha=True, crop=True, threshold=200) -> str:
    """Pregătește PNG/TIFF/JPG: albul devine transparent (cu margini fine), se taie marginile goale.
    Rezultatul stă local, denumit după conținut."""
    from PIL import Image, ImageOps
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im)
        a = np.asarray(im.convert("RGBA")).astype(np.float32)
    rgb, alpha = a[..., :3], a[..., 3]
    if white_to_alpha and alpha.min() > 250:  # imaginea nu are deja transparență
        # opacitate 1 sub prag, 0 la alb; culoarea se corectează ca să nu rămână halou
        op = np.clip((250 - rgb.min(axis=2)) / (250 - threshold), 0, 1)
        safe = np.maximum(op, 1e-3)[..., None]
        rgb = np.clip((rgb - 255 * (1 - op[..., None])) / safe, 0, 255)
        alpha = op * 255
    out = np.dstack([rgb, alpha]).astype(np.uint8)
    if crop:
        ys, xs = np.where(out[..., 3] > 12)
        if len(xs) == 0:
            raise ValueError("The image is completely white or transparent")
        out = out[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    img = Image.fromarray(out)
    img.thumbnail((2400, 2400))
    f = paths.sub("stamps") / (hashlib.sha1(img.tobytes()).hexdigest()[:16] + ".png")
    if not f.exists():
        img.save(f)
    return str(f)


def expand(text: str, page=0, pages=1, number=1, filename="", now=None) -> str:
    now = now or datetime.now()
    code = hashlib.sha1(f"{filename}|{page}|{number}|{now:%Y%m%d}".encode()).hexdigest()[:8].upper()
    values = {"date": now, "time": now, "n": number, "page": page + 1, "pages": pages,
              "code": code, "file": filename}
    default = {"date": "%d.%m.%Y", "time": "%H:%M"}

    def rep(m):
        name, spec = m.group(1), m.group(2) or default.get(m.group(1), "")
        return format(values[name], spec) if name in values else m.group(0)
    try:
        return re.sub(r"\{(\w+)(?::([^{}]+))?\}", rep, text)
    except ValueError as e:
        raise ValueError(f"Invalid format in stamp text: {e}") from None


def write_words(tw, x, y, text, font, size) -> None:
    """Cuvânt cu cuvânt: în Arial & co. spațiul scris ca glif se extrage ca NBSP și strică căutarea."""
    for w in re.finditer(r"\S+", text):
        tw.append((x + font.text_length(text[:w.start()], size), y), w.group(), font=font, fontsize=size)


def draw(out, s: Stamp, text: str):
    """Desenează ștampila ca pagină PDF de w x h (text vectorial, imagine cu alfa)."""
    import pymupdf
    pg = out.new_page(width=s.w, height=s.h)
    if s.image:
        pg.insert_image(pg.rect, filename=s.image, keep_proportion=True)
    if s.border:
        lw = max(1.0, min(s.w, s.h) * 0.03)
        pg.draw_rect(pg.rect + (lw, lw, -lw, -lw), color=s.color, width=lw)
    if text:
        font = pymupdf.Font("hebo")
        lines = text.split("\n")
        widest = max(font.text_length(ln, 1) for ln in lines) or 1
        pad = 0.9 if s.border else 1.0
        size = min(s.w * 0.92 * pad / widest, s.h * 0.92 * pad / (1.2 * len(lines)))
        tw = pymupdf.TextWriter(pg.rect)
        y = (s.h - 1.2 * size * len(lines)) / 2 + size * 0.95
        for ln in lines:
            write_words(tw, (s.w - font.text_length(ln, size)) / 2, y, ln, font, size)
            y += 1.2 * size
        tw.write_text(pg, color=s.color)
    return pg


def place(page, src, pno: int, x, y, w, h, angle=0.0, oc=0) -> None:
    """Pune pagina `pno` din `src` la coordonate afișate, indiferent de /Rotate și CropBox."""
    import pymupdf
    from .docs import unrotated
    a = math.radians(angle)
    bw = abs(w * math.cos(a)) + abs(h * math.sin(a))
    bh = abs(w * math.sin(a)) + abs(h * math.cos(a))
    cx, cy = x + w / 2, y + h / 2
    box = pymupdf.Rect(cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2) * page.derotation_matrix
    rot = page.rotation
    with unrotated(page):
        page.show_pdf_page(box.normalize(), src, pno, rotate=(rot - angle) % 360, oc=oc)


def apply_stamps(doc, stamps, flatten=True, filename="") -> None:
    import pymupdf
    from .jobs import report
    stamps = [s if isinstance(s, Stamp) else Stamp.from_dict(s) for s in stamps]
    src = pymupdf.open()
    index: dict = {}
    oc = 0 if flatten else doc.add_ocg("Stamps", on=True)
    for k, s in enumerate(stamps):
        report(k, len(stamps), "Applying stamps")
        text = expand(s.text, s.page, doc.page_count, s.number, filename)
        key = (s.image, text, s.w, s.h, s.color, s.border)
        if key not in index:
            draw(src, s, text)
            index[key] = src.page_count - 1
        s._pno = index[key]
    if not stamps:
        return
    src.subset_fonts()
    src = pymupdf.open("pdf", src.tobytes(garbage=3, deflate=True))  # un singur font, imagini comune
    for s in stamps:
        place(doc[s.page], src, s._pno, s.x, s.y, s.w, s.h, s.angle, oc)


def preview(stamp: dict, pages: int, filename: str, scale: float):
    """(w, h, RGBA) pentru UI: exact ce va ajunge în fișier."""
    import pymupdf
    s = Stamp.from_dict(stamp)
    d = pymupdf.open()
    pix = draw(d, s, expand(s.text, s.page, pages, s.number, filename)).get_pixmap(
        matrix=pymupdf.Matrix(scale, scale), alpha=True)
    return pix.width, pix.height, bytes(pix.samples)


def spread(base: Stamp, pages, start=1) -> list[Stamp]:
    """Aceeași ștampilă pe mai multe pagini, cu numerotare."""
    out = []
    for i, p in enumerate(pages):
        d = base.to_dict()
        d.update(page=p, number=start + i, id=uuid.uuid4().hex)
        out.append(Stamp.from_dict(d))
    return out


def load_presets() -> dict[str, dict]:
    return paths.load_json("stampile.json", {})


def save_preset(name: str, stamp: Stamp) -> None:
    p = load_presets()
    p[name] = {k: v for k, v in stamp.to_dict().items() if k not in ("id", "page", "number", "locked")}
    paths.save_json("stampile.json", p)


def delete_preset(name: str) -> None:
    p = load_presets()
    p.pop(name, None)
    paths.save_json("stampile.json", p)
