# SPDX-FileCopyrightText: 2026 colathearchitect
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Unelte suplimentare. Cele cu `path` lucrează pe copia de lucru (cu undo); cele cu `src, dst` scriu un fișier nou."""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import numpy as np
import pymupdf

from .docs import atomic, editing, full_save, open_copy, open_doc, open_free, parse_pages, unrotated
from .jobs import report
from .printing import MM, PAPERS
from .stamps import expand, place, write_words


def _new(out, dst, compact=True) -> int:
    n = out.page_count
    if not n:
        raise ValueError("There are no pages to write")
    with atomic(dst) as tmp:
        out.save(tmp, garbage=3, deflate=True, use_objstms=int(compact))
    return n


def _upright(src, password=None):
    """Document cu paginile îndreptate în conținut (fără /Rotate), gata de așezat pe alte pagini."""
    doc = open_free(src, password)
    for i in range(doc.page_count):
        if doc[i].rotation:
            doc[i].remove_rotation()
    return doc


def _paper(name, w, h):
    """Foaia în puncte, culcată dacă pagina este culcată."""
    a, b = (v * MM for v in PAPERS[name])
    return (b, a) if w > h else (a, b)


def _fit(page, src, i, rect, clip=None):
    if src[i].get_contents():  # pagina goală nu are ce desena
        page.show_pdf_page(rect, src, i, clip=clip)


# ---------- editare, cu undo ----------

def header_footer(path, header="", footer="{page} / {pages}", align="center", size=10.0, margin=10.0, start=1, pages="",
                  name="", password=None) -> None:
    with editing(path, password) as doc:
        font, box, jobs = pymupdf.Font("helv"), pymupdf.open(), []
        n = doc.page_count
        for i in parse_pages(pages, n):
            W, H = doc[i].rect.width, doc[i].rect.height
            for text, top in ((header, True), (footer, False)):
                if not text.strip():
                    continue
                t = expand(text, i + start - 1, n + start - 1, i + 1, name)
                f = font if all(font.has_glyph(ord(c)) for c in t) else _unicode_font()
                w = f.text_length(t, size) + 2
                pg = box.new_page(width=w, height=size * 1.4)
                tw = pymupdf.TextWriter(pg.rect)
                write_words(tw, 1, size * 1.05, t, f, size)
                tw.write_text(pg)
                x = {"left": margin * MM, "center": (W - w) / 2, "right": W - w - margin * MM}[align]
                jobs.append((i, box.page_count - 1, x, margin * MM if top else H - margin * MM - size * 1.4, w, size * 1.4))
        if not jobs:
            raise ValueError("Type a header or a footer")
        _place_all(doc, box, jobs)


def _unicode_font():
    f = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "arial.ttf"
    return pymupdf.Font(fontfile=str(f)) if f.exists() else pymupdf.Font("notos")


def _place_all(doc, box, jobs):
    box.subset_fonts()
    box = pymupdf.open("pdf", box.tobytes(garbage=3, deflate=True))
    for k, (i, b, x, y, w, h, *angle) in enumerate(jobs):
        if k % 20 == 0:
            report(k, len(jobs), "Writing pages")
        place(doc[i], box, b, x, y, w, h, *angle)


def watermark(path, text, opacity=20.0, angle=45.0, color=(.5, .5, .5), pages="", name="", password=None) -> None:
    if not text.strip():
        raise ValueError("Type the watermark text")
    with editing(path, password) as doc:
        f, box, jobs, seen = _unicode_font(), pymupdf.open(), [], {}
        for i in parse_pages(pages, doc.page_count):
            t = expand(text, i, doc.page_count, i + 1, name)
            W, H = doc[i].rect.width, doc[i].rect.height
            size = 0.62 * (W * W + H * H) ** .5 / f.text_length(t, 1) if angle % 180 else 0.8 * W / f.text_length(t, 1)
            size = min(size, H / 5)
            w, h = f.text_length(t, size), size * 1.3
            key = (t, round(size, 1))
            if key not in seen:
                pg = box.new_page(width=w, height=h)
                tw = pymupdf.TextWriter(pg.rect, opacity=opacity / 100)
                write_words(tw, 0, size, t, f, size)
                tw.write_text(pg, color=color)
                seen[key] = box.page_count - 1
            jobs.append((i, seen[key], (W - w) / 2, (H - h) / 2, w, h, -angle))
        _place_all(doc, box, jobs)


def crop(path, auto=False, left=0.0, top=0.0, right=0.0, bottom=0.0, pages="", password=None):
    """Taie marginile (mm); auto = până la conținut, cu 5 mm spațiu. Conținutul ascuns rămâne în fișier.
    Întoarce {pagină: deplasarea colțului stânga-sus}, sau False dacă nu era nimic de tăiat."""
    moved = {}
    with editing(path, password) as doc:
        for i in parse_pages(pages, doc.page_count):
            p = doc[i]
            r = pymupdf.Rect(p.rect)
            if auto:
                pix = p.get_pixmap(dpi=50, colorspace=pymupdf.csGRAY, alpha=False)
                a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width]
                ys, xs = np.where(a < 235)
                if not len(xs):
                    continue
                k, g = 72 / 50, 5 * MM
                r &= pymupdf.Rect(xs.min() * k - g, ys.min() * k - g, (xs.max() + 1) * k + g, (ys.max() + 1) * k + g)
            else:
                r = pymupdf.Rect(left * MM, top * MM, r.x1 - right * MM, r.y1 - bottom * MM)
            if r.width < 10 or r.height < 10:
                raise ValueError(f"Nothing would remain of page {i + 1}")
            if abs(r.width - p.rect.width) + abs(r.height - p.rect.height) < (4 if auto else 1):
                continue
            box = (r * p.derotation_matrix).normalize()
            old = p.cropbox
            p.set_cropbox((box + (old.x0, old.y0, old.x0, old.y0)) & p.mediabox)
            moved[i] = (r.x0, r.y0)
    return moved or False


def flatten(path, password=None) -> None:
    with editing(path, password) as doc:
        doc.bake()


def highlight(path, pno, rect, color=(1, .85, .1), password=None) -> bool:
    """Evidențiază cuvintele din zonă; pe o zonă fără text, un dreptunghi translucid."""
    with editing(path, password) as doc:
        p = doc[pno]
        r = (pymupdf.Rect(rect) * p.derotation_matrix).normalize()
        words = [w for w in p.get_text("words") if r.contains(pymupdf.Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2))]
        if words:
            a = p.add_highlight_annot([pymupdf.Rect(w[:4]) for w in words])
            a.set_colors(stroke=color)
            a.update()
        else:
            a = p.add_rect_annot(r)
            a.set_colors(stroke=color, fill=color)
            a.set_border(width=0)
            a.update(opacity=.4)
        return True


def note(path, pno, rect, text, password=None) -> None:
    with editing(path, password) as doc:
        p = doc[pno]
        r = (pymupdf.Rect(rect) * p.derotation_matrix).normalize()
        p.add_text_annot(r.tl, text, icon="Comment")


def get_fields(path, password=None) -> list[dict]:
    doc = open_doc(path, password)
    try:
        out, seen = [], set()
        for i in range(doc.page_count):
            for w in doc[i].widgets() or ():
                kind = {pymupdf.PDF_WIDGET_TYPE_TEXT: "text", pymupdf.PDF_WIDGET_TYPE_CHECKBOX: "bool",
                        pymupdf.PDF_WIDGET_TYPE_COMBOBOX: "choice", pymupdf.PDF_WIDGET_TYPE_LISTBOX: "choice"}.get(w.field_type)
                if kind and w.field_name not in seen and not (w.field_flags or 0) & 1:
                    seen.add(w.field_name)
                    val = w.field_value
                    if kind == "bool":
                        val = val not in (None, False, "Off", "")
                    opts = [o if isinstance(o, str) else o[-1] for o in (w.choice_values or ())]
                    out.append({"name": w.field_name, "label": w.field_label or w.field_name, "kind": kind,
                                "value": val if val is not None else "", "options": opts, "page": i})
        return out
    finally:
        doc.close()


def fill_fields(path, values: dict, password=None) -> None:
    with editing(path, password) as doc:
        for i in range(doc.page_count):
            for w in doc[i].widgets() or ():
                if w.field_name in values:
                    w.field_value = values[w.field_name]
                    w.update()


def set_info(path, title="", author="", subject="", keywords="", password=None) -> None:
    with editing(path, password) as doc:
        doc.set_metadata({**doc.metadata, "title": title, "author": author, "subject": subject, "keywords": keywords})


def get_info(path, password=None) -> dict:
    doc = open_doc(path, password)
    try:
        return {k: doc.metadata.get(k) or "" for k in ("title", "author", "subject", "keywords", "creator", "producer", "format")}
    finally:
        doc.close()


def get_bookmarks(path, password=None) -> str:
    doc = open_doc(path, password)
    try:
        return "\n".join("  " * (lvl - 1) + f"{title} | {p}" for lvl, title, p in doc.get_toc())
    finally:
        doc.close()


def set_bookmarks(path, text, password=None) -> None:
    """Un semn de carte pe rând: „Titlu | pagină”; două spații în față = subcapitol."""
    toc = []
    with editing(path, password) as doc:
        for row in text.splitlines():
            if not row.strip():
                continue
            m = re.fullmatch(r"(\s*)(.+?)\s*\|\s*(\d+)\s*", row)
            if not m or not 1 <= int(m[3]) <= doc.page_count:
                raise ValueError(f"Expected \"Title | page\" with a page from 1 to {doc.page_count}: {row.strip()}")
            toc.append([min(len(m[1].expandtabs(2)) // 2 + 1, (toc[-1][0] if toc else 0) + 1), m[2], int(m[3])])
        doc.set_toc(toc)


def blank_pages(path, password=None) -> list[int]:
    """Paginile goale, și cele scanate: praful și umbra uniformă nu contează."""
    import cv2
    doc, out = open_doc(path, password), []
    try:
        for i in range(doc.page_count):
            if i % 20 == 0:
                report(i, doc.page_count, "Looking for blank pages")
            p = doc[i]
            if p.get_text().strip():
                continue
            a = _gray(p, 100 / 72)
            m = max(3, a.shape[0] // 40)
            a = a[m:-m, m:-m]
            if a.size:
                ink = (cv2.blur(a, (61, 61)).astype(int) - a > 35).astype(np.uint8)
                st = cv2.connectedComponentsWithStats(ink)[2][1:]
            if not a.size or not (st[:, cv2.CC_STAT_AREA] >= 12).any():  # o literă are zeci de pixeli, praful câțiva
                out.append(i)
        return out
    finally:
        doc.close()


# ---------- așezare pe foi ----------

def nup(src, dst, n=2, paper="A4", gap=4.0, frame=False, password=None) -> int:
    doc, out = _upright(src, password), pymupdf.open()
    try:
        first = doc[0].rect
        cols, rows = {2: (1, 2), 4: (2, 2), 6: (2, 3), 9: (3, 3), 16: (4, 4)}[n]
        a, b = (v * MM for v in PAPERS[paper])
        wide = first.width > first.height
        if n in (2, 6):  # două pagini portrait stau pe o foaie culcată
            W, H = (a, b) if wide else (b, a)
            cols, rows = (cols, rows) if wide else (rows, cols)
        else:
            W, H = (b, a) if wide else (a, b)
        g = gap * MM
        cw, ch = (W - g * (cols + 1)) / cols, (H - g * (rows + 1)) / rows
        for i in range(doc.page_count):
            report(i, doc.page_count, "Arranging pages")
            if i % n == 0:
                page = out.new_page(width=W, height=H)
            c, r = i % n % cols, i % n // cols
            cell = pymupdf.Rect(g + c * (cw + g), g + r * (ch + g), (c + 1) * (cw + g), (r + 1) * (ch + g))
            _fit(page, doc, i, cell)
            if frame:
                page.draw_rect(cell, color=(.6, .6, .6), width=.5)
        return _new(out, dst)
    finally:
        out.close()
        doc.close()


def booklet(src, dst, paper="A4", password=None) -> int:
    """Broșură: se printează față-verso pe latura scurtă, se îndoaie la mijloc."""
    doc, out = _upright(src, password), pymupdf.open()
    try:
        n = -(-doc.page_count // 4) * 4
        a, b = (v * MM for v in PAPERS[paper])
        for k in range(n // 2):
            report(k, n // 2, "Building the booklet")
            pair = (n - 1 - k, k) if k % 2 == 0 else (k, n - 1 - k)
            page = out.new_page(width=b, height=a)
            for i, rect in zip(pair, (pymupdf.Rect(0, 0, b / 2, a), pymupdf.Rect(b / 2, 0, b, a))):
                if i < doc.page_count:
                    _fit(page, doc, i, rect + (8, 8, -8, -8))
        return _new(out, dst)
    finally:
        out.close()
        doc.close()


def poster(src, dst, paper="A4", scale=200.0, overlap=10.0, password=None) -> int:
    """Mărește și împarte pe foi, cu suprapunere și semne de tăiere."""
    doc, out = _upright(src, password), pymupdf.open()
    try:
        k, m, lap = scale / 100, 8 * MM, overlap * MM
        for i in range(doc.page_count):
            report(i, doc.page_count, "Splitting into sheets")
            r = doc[i].rect
            best = None
            for W, H in (tuple(v * MM for v in PAPERS[paper]), tuple(v * MM for v in PAPERS[paper][::-1])):
                w, h = W - 2 * m, H - 2 * m
                if min(w, h) <= lap:
                    raise ValueError("The overlap is too large for this paper")
                nx = max(1, int(np.ceil((r.width * k - lap) / (w - lap) - 1e-6)))
                ny = max(1, int(np.ceil((r.height * k - lap) / (h - lap) - 1e-6)))
                if best is None or nx * ny < best[0]:
                    best = (nx * ny, nx, ny, W, H, w, h)
            total, nx, ny, W, H, w, h = best
            if total > 400:
                raise ValueError(f"That would need {total} sheets for one page. Choose a smaller scale or larger paper.")
            for y in range(ny):
                for x in range(nx):
                    clip = pymupdf.Rect(x * (w - lap) / k, y * (h - lap) / k, (x * (w - lap) + w) / k, (y * (h - lap) + h) / k)
                    clip &= pymupdf.Rect(0, 0, r.width, r.height)
                    page = out.new_page(width=W, height=H)
                    area = pymupdf.Rect(m, m, m + clip.width * k, m + clip.height * k)
                    _fit(page, doc, i, area, clip + (r.x0, r.y0, r.x0, r.y0))
                    for px, dx in ((area.x0, -1), (area.x1, 1)):
                        for py, dy in ((area.y0, -1), (area.y1, 1)):
                            page.draw_line((px + dx * 3, py), (px + dx * 14, py), width=.4)
                            page.draw_line((px, py + dy * 3), (px, py + dy * 14), width=.4)
                    page.insert_text((m + 20, H - 6), f"page {i + 1}, row {y + 1} of {ny}, column {x + 1} of {nx}", fontsize=6)
        return _new(out, dst)
    finally:
        out.close()
        doc.close()


def halve(src, dst, password=None) -> int:
    """Pagini duble (cărți scanate) → câte două pagini; paginile portrait rămân întregi."""
    doc, out = _upright(src, password), pymupdf.open()
    try:
        for i in range(doc.page_count):
            r = doc[i].rect
            parts = [r] if r.height >= r.width else [pymupdf.Rect(r.x0, r.y0, r.x0 + r.width / 2, r.y1),
                                                     pymupdf.Rect(r.x0 + r.width / 2, r.y0, r.x1, r.y1)]
            for c in parts:
                page = out.new_page(width=c.width, height=c.height)
                _fit(page, doc, i, page.rect, c)
        return _new(out, dst)
    finally:
        out.close()
        doc.close()


def resize(src, dst, paper="A4", password=None) -> int:
    """Toate paginile pe același format, micșorate sau mărite proporțional."""
    doc, out = _upright(src, password), pymupdf.open()
    try:
        for i in range(doc.page_count):
            W, H = _paper(paper, doc[i].rect.width, doc[i].rect.height)
            page = out.new_page(width=W, height=H)
            _fit(page, doc, i, page.rect)
        out.set_toc(doc.get_toc())
        return _new(out, dst)
    finally:
        out.close()
        doc.close()


def overlay(src, dst, other, under=True, repeat=True, password=None) -> int:
    """Antet de firmă sub document sau pagină deasupra. repeat: ultima pagină a antetului se repetă."""
    doc, top = open_doc(src, password), _upright(other)
    try:
        for i in range(doc.page_count):
            k = i if i < top.page_count else top.page_count - 1 if repeat else None
            if k is None or not top[k].get_contents():
                continue
            p = doc[i]
            rot, box = p.rotation, pymupdf.Rect(p.rect) * p.derotation_matrix
            with unrotated(p):
                p.show_pdf_page(box.normalize(), top, k, rotate=rot, overlay=not under)
        with atomic(dst) as tmp:
            full_save(doc, tmp, compact=True)
        return doc.page_count
    finally:
        doc.close()
        top.close()


# ---------- culori ----------

def recolor(src, dst, mode="gray", password=None) -> int:
    """gray | cmyk | invert. Textul și liniile rămân vectoriale."""
    doc = open_doc(src, password)
    try:
        if mode == "invert":
            for i in range(doc.page_count):
                p = doc[i]
                p.wrap_contents()
                r = p.mediabox
                gs = doc.get_new_xref()
                doc.update_object(gs, "<</Type/ExtGState/BM/Difference/ca 1/CA 1>>")
                _add_resource(doc, p.xref, "ExtGState", "LeetInv", gs)
                rect = f"{r.x0} {r.y0} {r.width} {r.height} re f"
                pre, post = doc.get_new_xref(), doc.get_new_xref()
                for x, code in ((pre, f"q 1 1 1 rg {rect} Q\n"), (post, f"\nq /LeetInv gs 1 1 1 rg {rect} Q\n")):
                    doc.update_object(x, "<<>>")
                    doc.update_stream(x, code.encode())
                doc.xref_set_key(p.xref, "Contents", "[" + " ".join(f"{c} 0 R" for c in [pre, *p.get_contents(), post]) + "]")
        else:
            doc.recolor(1 if mode == "gray" else 4)
        with atomic(dst) as tmp:
            full_save(doc, tmp, compact=True)
        return doc.page_count
    finally:
        doc.close()


def _add_resource(doc, page_xref, kind, name, xref):
    """Adaugă o resursă fără să atingă dicționarele comune cu alte pagini."""
    own = page_xref
    t, v = doc.xref_get_key(own, "Resources")
    if t in ("null", "xref"):
        while t == "null":
            pt, pv = doc.xref_get_key(own, "Parent")
            if pt != "xref":
                break
            own = int(pv.split()[0])
            t, v = doc.xref_get_key(own, "Resources")
        body = doc.xref_object(int(v.split()[0]), compressed=True) if t == "xref" else v if t == "dict" else "<<>>"
        doc.xref_set_key(page_xref, "Resources", body)
    t, v = doc.xref_get_key(page_xref, f"Resources/{kind}")
    if t == "xref":
        doc.xref_set_key(page_xref, f"Resources/{kind}", doc.xref_object(int(v.split()[0]), compressed=True))
    doc.xref_set_key(page_xref, f"Resources/{kind}/{name}", f"{xref} 0 R")


# ---------- protecție ----------

def protect(src, dst, user, printing=True, copying=True, editing_=False, password=None) -> None:
    """AES-256. Restricțiile sunt respectate de cititoarele corecte; parola de deschidere este cea care protejează."""
    if not user:
        raise ValueError("Type a password")
    import secrets
    doc = open_free(src, password)
    perm = pymupdf.PDF_PERM_ACCESSIBILITY
    if printing:
        perm |= pymupdf.PDF_PERM_PRINT | pymupdf.PDF_PERM_PRINT_HQ
    if copying:
        perm |= pymupdf.PDF_PERM_COPY
    if editing_:
        perm |= pymupdf.PDF_PERM_MODIFY | pymupdf.PDF_PERM_ANNOTATE | pymupdf.PDF_PERM_FORM | pymupdf.PDF_PERM_ASSEMBLE
    try:
        with atomic(dst) as tmp:
            doc.save(tmp, garbage=3, deflate=True, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw=user,
                     owner_pw=user if printing and copying and editing_ else secrets.token_urlsafe(24), permissions=perm)
    finally:
        doc.close()


# ---------- extragere și conversii ----------

def extract_images(src, out_dir, password=None) -> list[str]:
    doc, seen, out = open_copy(src, password), set(), []
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    try:
        for i in range(doc.page_count):
            report(i, doc.page_count, "Extracting images")
            for im in doc[i].get_images(full=True):
                if im[0] in seen:
                    continue
                seen.add(im[0])
                try:
                    if im[1]:  # masca de transparență se lipește la loc
                        pix = pymupdf.Pixmap(doc, im[0])
                        if pix.colorspace and pix.colorspace.n > 3:
                            pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
                        data, ext = pymupdf.Pixmap(pix, pymupdf.Pixmap(doc, im[1])).tobytes("png"), "png"
                    else:
                        d = doc.extract_image(im[0])
                        data, ext = d["image"], d["ext"]
                except Exception:
                    continue
                f = Path(out_dir) / f"{Path(src).stem}_p{i + 1}_{len(out) + 1}.{ext}"
                f.write_bytes(data)
                out.append(str(f))
        return out
    finally:
        doc.close()


def export_text(src, dst, password=None) -> int:
    """După extensie: .txt, .html, .md."""
    doc, ext, parts = open_copy(src, password), Path(dst).suffix.lower(), []
    try:
        for i in range(doc.page_count):
            report(i, doc.page_count, "Exporting text")
            p = doc[i]
            if ext == ".html":
                parts.append(p.get_text("xhtml"))
            elif ext == ".md":
                parts.append(_markdown(p))
            else:
                parts.append(p.get_text(sort=True))
        if ext != ".html" and not any(p.strip() for p in parts):
            raise ValueError("The document has no text. If it is scanned, run OCR first.")
        text = ("<!DOCTYPE html><meta charset=\"utf-8\"><title></title>\n" if ext == ".html" else "") + "\n\n".join(parts)
        with atomic(dst) as tmp:
            Path(tmp).write_text(text, "utf-8")
        return doc.page_count
    finally:
        doc.close()


def _markdown(page) -> str:
    blocks = [b for b in page.get_text("dict", sort=True)["blocks"] if b.get("lines")]
    sizes = [s["size"] for b in blocks for ln in b["lines"] for s in ln["spans"] for _ in s["text"]]
    body, out = float(np.median(sizes)) if sizes else 11, []
    for b in blocks:
        big = max(s["size"] for ln in b["lines"] for s in ln["spans"])
        rows = ["".join(s["text"] for s in ln["spans"]).strip() for ln in b["lines"]]
        text = " ".join(r for r in rows if r)
        if text:
            level = "# " if big > body * 1.6 else "## " if big > body * 1.25 else ""
            out.append(level + re.sub(r"^[•▪●]\s*", "- ", text))
    return "\n\n".join(out)


def tables_to_excel(src, dst, password=None) -> int:
    import openpyxl
    doc, wb, n = open_copy(src, password), openpyxl.Workbook(), 0
    wb.remove(wb.active)
    try:
        for i in range(doc.page_count):
            report(i, doc.page_count, "Looking for tables")
            for t in doc[i].find_tables().tables:
                n += 1
                ws = wb.create_sheet(f"p{i + 1} table {n}"[:31])
                for row in t.extract():
                    ws.append([_cell(c) for c in row])
                    for c in ws[ws.max_row]:
                        if isinstance(c.value, str):
                            c.data_type = "s"  # un text care începe cu = nu devine formulă
        if not n:
            raise ValueError("No tables with visible lines were found. If the document is scanned, run OCR first.")
        with atomic(dst) as tmp:
            wb.save(tmp)
        return n
    finally:
        doc.close()


def _cell(v):
    """Numerele rămân numere (și 1.234,50), codurile cu zero în față rămân text."""
    v = (v or "").strip()
    if re.fullmatch(r"-?(0|[1-9]\d*)", v) and len(v) < 16:
        return int(v)
    if re.fullmatch(r"-?(0|[1-9]\d{0,2}(\.\d{3})*|[1-9]\d*),\d+", v):
        return float(v.replace(".", "").replace(",", "."))
    if re.fullmatch(r"-?(0|[1-9]\d{0,2}(,\d{3})*|[1-9]\d*)\.\d+", v):
        return float(v.replace(",", ""))
    return v


OFFICE = {".doc": "w", ".docx": "w", ".rtf": "w", ".odt": "w", ".xls": "x", ".xlsx": "x", ".ods": "x", ".ppt": "p", ".pptx": "p",
          ".odp": "p"}
LIGHT = (".txt", ".md", ".html", ".htm", ".xps", ".oxps", ".epub", ".svg", ".fb2", ".mobi")
CONVERT_EXT = (*OFFICE, *LIGHT)

_PS = {
    "w": "$a=New-Object -ComObject Word.Application;$a.Visible=$false;$a.DisplayAlerts=0;$a.AutomationSecurity=3;"
         "try{$d=$a.Documents.Open($env:LEET_IN,$false,$true,$false,'-');$d.SaveAs2($env:LEET_OUT,17);$d.Close($false)}finally{$a.Quit()}",
    "x": "$a=New-Object -ComObject Excel.Application;$a.Visible=$false;$a.DisplayAlerts=$false;$a.AutomationSecurity=3;"
         "try{$d=$a.Workbooks.Open($env:LEET_IN,0,$true,[Type]::Missing,'-');$d.ExportAsFixedFormat(0,$env:LEET_OUT);$d.Close($false)}finally{$a.Quit()}",
    "p": "$a=New-Object -ComObject PowerPoint.Application;$a.AutomationSecurity=3;"
         "try{$d=$a.Presentations.Open($env:LEET_IN,-1,0,0);$d.SaveAs($env:LEET_OUT,32);$d.Close()}"
         "finally{if($a.Presentations.Count -eq 0){$a.Quit()}}",
}


def _office(kind, src, dst):
    """Conversie cu Office-ul instalat, macrocomenzile fiind dezactivate. Fără Office: LibreOffice, dacă există."""
    app = {"w": "Word", "x": "Excel", "p": "PowerPoint"}[kind]
    quiet = subprocess.CREATE_NO_WINDOW
    import winreg
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, app + ".Application"))
        r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", "$ErrorActionPreference='Stop';" + _PS[kind]],
                           env={**os.environ, "LEET_IN": os.path.abspath(src), "LEET_OUT": os.path.abspath(dst)},
                           capture_output=True, text=True, errors="replace", timeout=180, creationflags=quiet)
        if r.returncode or not os.path.exists(dst):
            raise ValueError(f"{app} could not convert {Path(src).name}")
        return
    except FileNotFoundError:
        pass
    except subprocess.TimeoutExpired:
        raise ValueError(f"{app} did not answer while converting {Path(src).name}. Open the file in {app} and save it as PDF.") from None
    soffice = next((f for f in (Path(os.environ.get(v, "C:\\")) / "LibreOffice/program/soffice.exe"
                                for v in ("ProgramFiles", "ProgramFiles(x86)")) if f.exists()), None)
    if soffice is None:
        raise ValueError(f"This conversion needs Microsoft {app} or LibreOffice on this computer.")
    out = Path(dst).parent
    subprocess.run([str(soffice), "--headless", "--convert-to", "pdf", "--outdir", str(out), os.path.abspath(src)],
                   capture_output=True, timeout=300, creationflags=quiet)
    made = out / (Path(src).stem + ".pdf")
    if not made.exists():
        raise ValueError(f"LibreOffice could not convert {Path(src).name}")
    os.replace(made, dst)


def to_pdf(files, dst) -> int:
    """Office, text, Markdown, HTML, XPS, EPUB, SVG, imagini și PDF → un singur PDF."""
    import tempfile
    from .docs import IMAGE_EXT, merge
    with tempfile.TemporaryDirectory(prefix="leetpdf_") as d:
        parts = []
        for k, f in enumerate(files):
            report(k, len(files), f"Converting: {Path(f).name}")
            ext = Path(f).suffix.lower()
            if ext == ".pdf" or ext in IMAGE_EXT:
                parts.append(str(f))
                continue
            sub = Path(d) / str(k)
            sub.mkdir()
            out = sub / (Path(f).stem + ".pdf")
            if ext in OFFICE:
                _office(OFFICE[ext], f, out)
            elif ext in (".txt", ".md", ".html", ".htm"):
                _story(f, out)
            elif ext in LIGHT:
                with pymupdf.open(f) as s:
                    out.write_bytes(s.convert_to_pdf())
            else:
                raise ValueError(f"Unsupported file type: {Path(f).name}")
            parts.append(str(out))
        return merge(parts, dst)


def _read_text(f) -> str:
    raw = Path(f).read_bytes()
    for enc in ("utf-8-sig", "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8", "cp1250"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def _story(f, out):
    import html
    text, ext = _read_text(f), Path(f).suffix.lower()
    if ext == ".txt":
        text = "".join(f"<p>{html.escape(r) or '&#160;'}</p>" for r in text.splitlines())
    elif ext == ".md":
        rows, in_list = [], False
        for r in text.splitlines():
            r = html.escape(r)
            r = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", r)
            r = re.sub(r"(?<!\*)\*([^*]+)\*", r"<i>\1</i>", r)
            r = re.sub(r"`([^`]+)`", r"<code>\1</code>", r)
            m, li = re.match(r"(#{1,6})\s+(.*)", r), re.match(r"\s*[-*+]\s+(.*)", r)
            if li and not in_list:
                rows.append("<ul>")
            if not li and in_list:
                rows.append("</ul>")
            in_list = bool(li)
            rows.append(f"<h{len(m[1])}>{m[2]}</h{len(m[1])}>" if m else f"<li>{li[1]}</li>" if li else f"<p>{r}</p>" if r.strip() else "")
        text = "\n".join(rows) + ("</ul>" if in_list else "")
    else:  # paginile web nu încarcă nimic din afară
        text = re.sub(r"(?is)<(script|style|iframe)\b.*?</\1>|<img\b[^>]*>|<link\b[^>]*>", "", text)
    story = pymupdf.Story(text or "<p>&#160;</p>", user_css="body{font-family:sans-serif;font-size:11pt} p{margin:0 0 5pt 0}")
    w = pymupdf.DocumentWriter(str(out))
    page = pymupdf.paper_rect("a4")
    more = 1
    while more:
        dev = w.begin_page(page)
        more, _ = story.place(page + (56, 56, -56, -56))
        story.draw(dev)
        w.end_page()
    w.close()


def to_word(src, dst, password=None) -> int:
    """PDF -> .docx cu biblioteca pdf2docx: nu are nevoie de Word instalat."""
    import logging
    import tempfile
    import warnings
    with open_free(src, password) as doc, tempfile.TemporaryDirectory(prefix="leetpdf_") as d:
        n = doc.page_count
        if not any(p.get_text().strip() for p in doc):
            raise ValueError("The document has no text. If it is scanned, run OCR first.")
        plain = Path(d) / "in.pdf"
        doc.save(plain)
        report(0, 1, "Converting to Word")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            from pdf2docx import Converter
        logging.getLogger().setLevel(logging.ERROR)
        c = Converter(str(plain))
        try:
            with atomic(dst) as tmp:
                made = Path(d) / "out.docx"
                c.convert(str(made))
                Path(tmp).write_bytes(made.read_bytes())
        finally:
            c.close()
        return n


def qr_stamp(text) -> str:
    """Cod QR ca imagine de ștampilă, creat local."""
    import cv2
    import hashlib
    from PIL import Image
    from . import paths
    if not text.strip():
        raise ValueError("Type the text or link for the QR code")
    prm = cv2.QRCodeEncoder_Params()
    prm.mode, prm.correction_level = cv2.QRCodeEncoder_MODE_BYTE, cv2.QRCodeEncoder_CORRECT_LEVEL_M
    q = cv2.QRCodeEncoder_create(prm).encode(text)
    if q is None or not q.size:
        raise ValueError("The text is too long for a QR code")
    q = np.pad(q, 2, constant_values=255)
    f = paths.sub("stamps") / f"qr_{hashlib.sha1(text.encode()).hexdigest()[:16]}.png"
    Image.fromarray(np.kron(q, np.ones((12, 12), np.uint8))).save(f)
    return str(f)


# ---------- verificare ----------

def search_folder(folder, query, limit=500) -> list:
    """[(fișier, pagină, fragment)] din toate PDF-urile folderului și subfolderelor."""
    from .ocr import CEDILLA
    q = query.strip().translate(CEDILLA).lower()
    if not q:
        raise ValueError("Type the text to look for")
    files, out = sorted(Path(folder).rglob("*.pdf")), []
    for k, f in enumerate(files):
        report(k, len(files), f"Searching: {f.name}")
        try:
            with pymupdf.open(f) as doc:
                if doc.needs_pass:
                    continue
                for i in range(doc.page_count):
                    t = " ".join(doc[i].get_text().split()).translate(CEDILLA)
                    at = t.lower().find(q)
                    if at >= 0:
                        out.append((str(f), i, t[max(0, at - 45):at + len(q) + 45]))
                        if len(out) >= limit:
                            return out
        except Exception:
            continue
    return out


def compare(a, b, dst, password=None) -> dict:
    """Două versiuni, pagină lângă pagină, cu diferențele încercuite. Paginile inserate sau scoase sunt recunoscute."""
    import cv2
    da, db, out = _upright(a, password), _upright(b), pymupdf.open()
    try:
        def sign(doc, i):
            words = doc[i].get_text().split()
            if words:
                return frozenset(words)
            pix = doc[i].get_pixmap(matrix=pymupdf.Matrix(16 / doc[i].rect.width, 16 / doc[i].rect.height), colorspace=pymupdf.csGRAY)
            v = np.frombuffer(pix.samples, np.uint8)
            return frozenset(np.where(v < v.mean() - 6)[0].tolist())

        def alike(x, y):
            return len(x & y) / len(x | y) if x | y else 1.0
        A, B = [sign(da, i) for i in range(da.page_count)], [sign(db, i) for i in range(db.page_count)]
        # aliniere: cele mai asemănătoare perechi, în ordine
        n, m = len(A), len(B)
        if n * m > 4_000_000:
            raise ValueError("The documents are too long to compare (over 2000 pages each)")
        S = np.zeros((n + 1, m + 1))
        for i in range(n - 1, -1, -1):
            for j in range(m - 1, -1, -1):
                S[i, j] = max(S[i + 1, j], S[i, j + 1], S[i + 1, j + 1] + alike(A[i], B[j]) - 0.15)
        pairs, i, j = [], 0, 0
        while i < n or j < m:
            if i < n and j < m and S[i, j] == S[i + 1, j + 1] + alike(A[i], B[j]) - 0.15:
                pairs.append((i, j))
                i, j = i + 1, j + 1
            elif i < n and (j == m or S[i, j] == S[i + 1, j]):
                pairs.append((i, None))
                i += 1
            else:
                pairs.append((None, j))
                j += 1
        res = {"changed": [], "added": [], "removed": [], "same": 0}
        for k, (i, j) in enumerate(pairs):
            report(k, len(pairs), "Comparing pages")
            if i is None or j is None:
                res["added" if i is None else "removed"].append((j if i is None else i) + 1)
                boxes = None
            else:
                z = 100 / 72
                pa = _gray(da[i], z)
                pb = _gray(db[j], z)
                h, w = max(pa.shape[0], pb.shape[0]), max(pa.shape[1], pb.shape[1])
                pa, pb = (np.pad(p, ((0, h - p.shape[0]), (0, w - p.shape[1])), constant_values=255) for p in (pa, pb))
                # toleranță de un pixel: rotunjirile de randare nu sunt diferențe
                ker = np.ones((3, 3), np.uint8)
                d = np.zeros(pa.shape, bool)
                for x, y in ((pa, pb), (pb, pa)):
                    x = x.astype(int)
                    d |= (x < cv2.erode(y, ker).astype(int) - 40) | (x > cv2.dilate(y, ker).astype(int) + 40)
                d = cv2.dilate(d.astype(np.uint8), np.ones((9, 17), np.uint8))
                cnt, _, st, _ = cv2.connectedComponentsWithStats(d)
                boxes = [pymupdf.Rect(x / z, y / z, (x + bw) / z, (y + bh) / z) for x, y, bw, bh, _ in st[1:cnt]][:400]
                if not boxes:
                    res["same"] += 1
                    continue
                res["changed"].append((i + 1, j + 1))
            sizes = [doc[x].rect if x is not None else None for doc, x in ((da, i), (db, j))]
            full = next(s for s in sizes if s)
            wa, wb = (s.width if s else full.width for s in sizes)
            H = max(s.height for s in sizes if s)
            page = out.new_page(width=wa + wb + 36, height=H + 40)
            for x0, doc, x, r, label in ((12, da, i, sizes[0], "Before"), (24 + wa, db, j, sizes[1], "After")):
                page.insert_text((x0, 18), f"{label}: page {x + 1}" if x is not None else f"{label}: no matching page", fontsize=11)
                if x is None:
                    continue
                area = pymupdf.Rect(x0, 28, x0 + r.width, 28 + r.height)
                page.draw_rect(area, color=(.8, .8, .8), width=.5)
                _fit(page, doc, x, area)
                for q in boxes or ():
                    page.draw_rect(q + (x0, 28, x0, 28), color=(.94, .27, .56), width=1.2)
        if out.page_count:
            _new(out, dst)
        return res
    finally:
        out.close()
        da.close()
        db.close()


def _gray(page, z):
    pix = page.get_pixmap(matrix=pymupdf.Matrix(z, z), colorspace=pymupdf.csGRAY, alpha=False)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width]

