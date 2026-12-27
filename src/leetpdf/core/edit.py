# SPDX-FileCopyrightText: 2026 colathearchitect
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Editare controlată: înlocuire text pe rând, casete text, redactare reală, căutare.

Coordonatele de la/către UI sunt cele ale paginii afișate. MuPDF lucrează pe pagina
nerotită, deci conversia se face o singură dată, aici.
"""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pymupdf

from . import ocr, scanedit
from .ocr import CEDILLA
from .docs import editing, open_doc, unrotated
from .stamps import place, write_words

_FONTS = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
# familie: (normal, bold, italic, bold-italic)
_FAMILIES = {
    "arial": ("arial", "arialbd", "ariali", "arialbi"),
    "helvetica": ("arial", "arialbd", "ariali", "arialbi"),
    "times": ("times", "timesbd", "timesi", "timesbi"),
    "courier": ("cour", "courbd", "couri", "courbi"),
    "calibri": ("calibri", "calibrib", "calibrii", "calibriz"),
    "cambria": ("cambria.ttc", "cambriab", "cambriai", "cambriaz"),
    "verdana": ("verdana", "verdanab", "verdanai", "verdanaz"),
    "georgia": ("georgia", "georgiab", "georgiai", "georgiaz"),
    "segoe": ("segoeui", "segoeuib", "segoeuii", "segoeuiz"),
    "tahoma": ("tahoma", "tahomabd", "tahoma", "tahomabd"),
}


def _has_all(font, text) -> bool:
    return all(c == " " or font.has_glyph(ord(c)) for c in text)


def pick_font(doc, page, name: str, flags: int, text: str):
    """1. fontul original, dacă are toate literele; 2. familia din Windows; 3. generic."""
    clean = name.split("+")[-1]
    for xref, _ext, _type, base, *_ in page.get_fonts():
        if base.split("+")[-1] == clean:
            try:
                buf = doc.extract_font(xref)[3]
                if buf:
                    f = pymupdf.Font(fontbuffer=buf)
                    if _has_all(f, text):
                        return f, "original"
            except Exception:
                pass
    low = clean.lower()
    bold = bool(flags & 16) or "bold" in low
    ital = bool(flags & 2) or "italic" in low or "oblique" in low
    fam = next((k for k in _FAMILIES if k in low), None) or (
        "courier" if flags & 8 else "times" if flags & 4 else "arial")
    f = _FAMILIES[fam][bold + 2 * ital]
    path = _FONTS / (f if "." in f else f + ".ttf")
    if path.exists():
        font = pymupdf.Font(fontfile=str(path))
        if _has_all(font, text):
            return font, fam
    return pymupdf.Font("hebo" if bold else "helv"), "generic"


def _hidden(page) -> list:
    """Zonele cu text invizibil pus peste o scanare de alte programe."""
    if not any(abs(pymupdf.Rect(i["bbox"])) > .3 * abs(page.rect) for i in page.get_image_info()):
        return []
    return [pymupdf.Rect(t["bbox"]) for t in page.get_texttrace() if t["type"] == 3]


def _lines(page) -> list[dict]:
    hidden, out = _hidden(page), []
    for b in page.get_text("rawdict")["blocks"]:
        for ln in b.get("lines", ()):
            for s in ln["spans"]:
                s["text"] = "".join(c["c"] for c in s["chars"])
            spans = [s for s in ln["spans"] if s["text"].strip()]
            if not spans:
                continue
            s = max(spans, key=lambda s: len(s["text"]))
            raw = pymupdf.Rect(ln["bbox"])
            d = {"rect": tuple(raw * page.rotation_matrix), "raw": tuple(raw), "text": "".join(x["text"] for x in ln["spans"]).strip(),
                 "font": s["font"], "size": s["size"], "flags": s["flags"], "color": s["color"],
                 "dir": tuple(ln["dir"]), "origin": tuple(s["origin"]), "scan": "glyphless" in s["font"].lower()}
            mid = (raw.tl + raw.br) / 2
            if d["scan"] or any(h.contains(mid) for h in hidden):
                d["scan"] = True
                _measure(d, spans)
            out.append(d)
    return out


def _measure(d, spans):
    """Cuvintele unui rând scanat: [(text, început, sfârșit)], în puncte de-a lungul rândului."""
    chars = [c for s in spans for c in s["chars"]]
    while not chars[0]["c"].strip():
        chars.pop(0)
    ux, uy = d["dir"]
    x0, y0 = chars[0]["origin"]
    words, new = [], True
    for c in chars:
        if not c["c"].strip():
            new = True
            continue
        a = (c["origin"][0] - x0) * ux + (c["origin"][1] - y0) * uy
        w, h = c["bbox"][2] - c["bbox"][0], c["bbox"][3] - c["bbox"][1]
        flat = ux * ux - uy * uy
        wide = max((w * abs(ux) - h * abs(uy)) / flat if abs(flat) > .2 else min(w, h), 0)
        if new:
            words.append([c["c"], a, a + wide])
        else:
            words[-1][0] += c["c"]
            words[-1][2] = max(words[-1][2], a + wide)
        new = False
    d.update(words=[tuple(w) for w in words], origin=(x0, y0), text=" ".join(w[0] for w in words),
             size=float(np.median([s["size"] for s in spans])))


def lines(path, pno, password=None) -> list[dict]:
    """Rândurile de text, cu dreptunghi în coordonate afișate."""
    doc = open_doc(path, password)
    try:
        return _lines(doc[pno])
    finally:
        doc.close()


def page_lines(path, pno, password=None) -> tuple[list[dict], bool]:
    """(rândurile, dacă pagina e scanată și mai trebuie citită cu scan_lines)."""
    doc = open_doc(path, password)
    try:
        got = _lines(doc[pno])
        return got, not any(x["scan"] for x in got) and ocr.needs_ocr(doc[pno])
    finally:
        doc.close()


def scan_lines(path, pno, password=None, lang="ron+eng", words=None) -> list[dict]:
    """Citește o pagină scanată fără să schimbe documentul; textul recunoscut se scrie abia la prima modificare."""
    words = (ocr.ocr_page(path, pno, password, lang)["words"] if words is None else words) or []
    doc = open_doc(path, password)
    try:
        page = doc[pno]
        with unrotated(page):
            own = [pymupdf.Rect(x["raw"]) for x in _lines(page)]
            to = page.transformation_matrix
            words = [w for w in words if w[0].strip("|[]{}_~") and not any(r.contains(pymupdf.Point(w[1][4], w[1][5]) * to) for r in own)]
        if words:
            ocr.write_layer(doc, [{"page": pno, "words": words}])
        out = _lines(doc[pno])
        for x in out:
            if x["scan"]:
                x["layer"] = words
        return out
    finally:
        doc.close()


def text_in(path, pno, rect, password=None) -> str:
    doc = open_doc(path, password)
    try:
        page = doc[pno]
        r = (pymupdf.Rect(rect) * page.derotation_matrix).normalize()
        words = [w for w in page.get_text("words")
                 if r.contains(pymupdf.Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2))]
        rows: dict = {}
        for w in words:
            rows.setdefault((w[5], w[6]), []).append(w[4])
        return "\n".join(" ".join(v) for v in rows.values())
    finally:
        doc.close()


def replace_line(path, pno, line: dict, new: str, password=None) -> str:
    """Înlocuiește un rând. Întoarce fontul folosit. Rândurile înclinate sunt refuzate."""
    if line["scan"]:
        with editing(path, password) as doc, unrotated(doc[pno]) as page:
            return scanedit.replace(doc, page, line, new)
    dx, dy = line["dir"]
    angle = {(1, 0): 0, (0, -1): 270, (-1, 0): 180, (0, 1): 90}.get((round(dx), round(dy)))
    if angle is None or abs(abs(dx) + abs(dy) - 1) > 0.02:
        raise ValueError("This line is slanted and cannot be replaced cleanly. "
                         "Use Redact and Text Box instead.")
    with editing(path, password) as doc, unrotated(doc[pno]) as page:
        r = pymupdf.Rect(line["raw"])
        along, across = (r.width, r.height) if angle % 180 == 0 else (r.height, r.width)
        t = across * 0.2  # fâșie îngustă: rândurile vecine nu sunt atinse
        slim = r + ((0, t, 0, -t) if angle % 180 == 0 else (t, 0, -t, 0))
        page.add_redact_annot(slim, fill=False, cross_out=False)
        c = line["color"]
        color = ((c >> 16 & 255) / 255, (c >> 8 & 255) / 255, (c & 255) / 255)
        size, name, flags = line["size"], line["font"], line["flags"]
        font, used = pick_font(doc, page, name, flags, new)
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE)
        if new.strip():
            length = font.text_length(new, size)
            # se poate lungi cu 15%; peste atât se micșorează, dar nu sub 60%
            size *= max(0.6, min(1.0, along * 1.15 / length)) if length else 1
            length = max(font.text_length(new, size), 1)
            asc = font.ascender * size
            box = pymupdf.open()
            hgt = max((font.ascender - font.descender) * size, 1)
            pg = box.new_page(width=length + 1, height=hgt)
            tw = pymupdf.TextWriter(pg.rect)
            write_words(tw, 0, asc, new, font, size)
            tw.write_text(pg, color=color)
            box.subset_fonts()
            # linia de bază rămâne unde era
            if angle == 0:
                base = line["origin"][1]
                x, y = r.x0, base - asc
                rect = pymupdf.Rect(x, y, x + length + 1, y + hgt)
            elif angle == 180:
                rect = pymupdf.Rect(r.x1 - length - 1, line["origin"][1] + asc - hgt, r.x1,
                                    line["origin"][1] + asc)
            elif angle == 90:
                x1 = line["origin"][0] + asc
                rect = pymupdf.Rect(x1 - hgt, r.y0, x1, r.y0 + length + 1)
            else:
                x0 = line["origin"][0] - asc
                rect = pymupdf.Rect(x0, r.y1 - length - 1, x0 + hgt, r.y1)
            page.show_pdf_page(rect, box, 0, rotate=-angle % 360)
        return used


def add_text(path, pno, rect, text, size=11, color=(0, 0, 0), password=None) -> None:
    """Casetă de text cu rupere automată pe rânduri."""
    with editing(path, password) as doc:
        page = doc[pno]
        r = pymupdf.Rect(rect)
        font, _ = pick_font(doc, page, "Arial", 0, text)
        rows = []
        for para in text.split("\n"):
            cur = ""
            for word in para.split(" "):
                t = f"{cur} {word}" if cur else word
                if cur and font.text_length(t, size) > r.width:
                    rows.append(cur)
                    cur = word
                else:
                    cur = t
            rows.append(cur)
        w = max(r.width, max(font.text_length(x, size) for x in rows) + 1)
        h = max(r.height, len(rows) * size * 1.25 + size * 0.3)
        box = pymupdf.open()
        pg = box.new_page(width=w, height=h)
        tw = pymupdf.TextWriter(pg.rect)
        for i, row in enumerate(rows):
            if row:
                write_words(tw, 0, size * (1 + 1.25 * i), row, font, size)
        tw.write_text(pg, color=color)
        box.subset_fonts()
        place(page, box, 0, r.x0, r.y0, w, h)


def redact(path, pno, rects, password=None, fill=(0, 0, 0)) -> None:
    """Șterge efectiv text, pixeli, desene și adnotări. Octeții vechi dispar la salvarea completă."""
    with editing(path, password) as doc:
        page = doc[pno]
        raw = [(pymupdf.Rect(r) * page.derotation_matrix).normalize() for r in rects]
        _redact(page, raw, fill)


def _redact(page, raw, fill) -> None:
    with unrotated(page):
        for a in list(page.annots() or ()):
            if any(a.rect.intersects(r) for r in raw):
                page.delete_annot(a)
        for w in list(page.widgets() or ()):
            if any(w.rect.intersects(r) for r in raw):
                page.delete_widget(w)
        for r in raw:
            page.add_redact_annot(r, fill=fill, cross_out=False)
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS,
                              graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED,
                              text=pymupdf.PDF_REDACT_TEXT_REMOVE)


def delete_image_at(path, pno, x, y, password=None) -> bool:
    """Șterge cea mai mică imagine de sub punct; textul rămâne."""
    with editing(path, password) as doc:
        page = doc[pno]
        p = pymupdf.Point(x, y) * page.derotation_matrix
        hits = [pymupdf.Rect(i["bbox"]) for i in page.get_image_info() if pymupdf.Rect(i["bbox"]).contains(p)]
        if not hits:
            return False
        with unrotated(page):
            page.add_redact_annot(min(hits, key=abs), fill=False, cross_out=False)
            page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_REMOVE,
                                  graphics=pymupdf.PDF_REDACT_LINE_ART_NONE, text=pymupdf.PDF_REDACT_TEXT_NONE)
        return True


def search(path, query, password=None, limit=2000) -> list:
    """[(pagină, dreptunghi afișat)]; fără diferență între majuscule și minuscule."""
    from .jobs import report
    comma = query.translate(CEDILLA)  # documentele vechi folosesc ş/ţ cu sedilă
    variants = {comma, comma.translate(str.maketrans("șțȘȚ", "şţŞŢ"))}
    doc = open_doc(path, password)
    out = []
    try:
        for i in range(doc.page_count):
            if i % 50 == 0:
                report(i, doc.page_count, "Searching")
            try:
                page = doc[i]
                out += [(i, tuple(r * page.rotation_matrix)) for q in variants for r in page.search_for(q)]
            except Exception:
                continue  # pagină coruptă
            if len(out) >= limit:
                break
        return out
    finally:
        doc.close()
