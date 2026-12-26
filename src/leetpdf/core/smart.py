# SPDX-FileCopyrightText: 2026 colathearchitect
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Funcțiile proprii LeetPDF: aranjare pe rolă, deviz de printare, verificare de confidențialitate,
împărțire inteligentă a scanărilor și copii urmăribile. Totul local."""
from __future__ import annotations

import csv
import hashlib
import re
import secrets
from datetime import datetime
from pathlib import Path

import numpy as np
import pymupdf

from . import paths
from .docs import atomic, extract, full_save, open_doc
from .edit import _redact
from .jobs import report
from .printing import MM, page_format
from .tools import _new, _upright

# ---------- 1. aranjare pe rola plotterului ----------


def pack(sizes, width, gap):
    """Rafturi pe lățimea rolei: [(indice, x, y, rotit)] și lungimea totală, în aceleași unități.
    Se încearcă mai multe strategii și rămâne cea mai scurtă."""
    for i, (w, h) in enumerate(sizes):
        if min(w, h) > width:
            raise ValueError(f"Page {i + 1} is {min(w, h) / MM:.0f} mm wide at its narrowest and does not fit on this roll")
    best = None
    for turn in ("flat", "tall", "short_run"):
        items = []
        for i, (w, h) in enumerate(sizes):
            opts = [(a, b, r) for a, b, r in ((w, h, False), (h, w, True)) if a <= width]
            if turn == "flat":
                o = min(opts, key=lambda o: o[1])
            elif turn == "tall":
                o = max(opts, key=lambda o: o[1])
            else:  # câte încap pe lățime contează: lungime de rolă pe bucată
                o = min(opts, key=lambda o: o[1] / int((width + gap) // (o[0] + gap)))
            items.append((i, *o))
        for key in (lambda t: (-t[2], -t[1]), lambda t: (-t[1], -t[2])):
            shelves, out = [], []   # raft: [y, înălțime, x folosit]
            length = 0.0
            for i, w, h, rot in sorted(items, key=key):
                fit = [s for s in shelves if s[2] + w <= width + 1e-6 and h <= s[1] + 1e-6]
                if fit:
                    s = min(fit, key=lambda s: s[1] - h)
                elif shelves and shelves[-1][2] + w <= width + 1e-6 and shelves[-1][0] + shelves[-1][1] == length:
                    s = shelves[-1]
                    length += h - s[1]
                    s[1] = h
                else:
                    s = [length + (gap if shelves else 0), h, 0.0]
                    shelves.append(s)
                    length = s[0] + h
                out.append((i, s[2], s[0], rot))
                s[2] += w + gap
            if best is None or length < best[1] - 1e-6:
                best = (out, length)
    return best


def nest(files, dst, roll=914.0, gap=5.0, marks=True, passwords=None) -> dict:
    """Toate paginile, la scara 1:1, pe o singură „foaie” cât rola. Întoarce economia față de plotarea una câte una."""
    docs = [_upright(f, (passwords or {}).get(str(f))) for f in files]
    out = pymupdf.open()
    try:
        items = [(d, i) for d in docs for i in range(d.page_count)]
        sizes = [(d[i].rect.width, d[i].rect.height) for d, i in items]
        spots, length = pack(sizes, roll * MM, gap * MM)
        if length > 14400:
            raise ValueError(f"The result would be {length / MM / 1000:.1f} m long; a PDF page can have at most 5 m. "
                             "Arrange fewer drawings at once.")
        page = out.new_page(width=roll * MM, height=length)
        for k, (n, x, y, rot) in enumerate(spots):
            report(k, len(spots), "Arranging on the roll")
            d, i = items[n]
            w, h = sizes[n][::-1] if rot else sizes[n]
            r = pymupdf.Rect(x, y, x + w, y + h)
            if d[i].get_contents():
                page.show_pdf_page(r, d, i, rotate=90 if rot else 0)
            if marks:
                page.draw_rect(r, color=(.6, .6, .6), width=.3, dashes="[4 4] 0")
        _new(out, dst)
        # una câte una, pe aceeași rolă: fiecare rotită cum e mai scurt
        alone = sum(min(b for a, b in ((w, h), (h, w)) if a <= roll * MM) for w, h in sizes)
        used = sum(w * h for w, h in sizes) / (roll * MM * length)
        return {"pages": len(items), "length": length / MM / 1000, "alone": alone / MM / 1000, "used": used}
    finally:
        out.close()
        for d in docs:
            d.close()


# ---------- 2. devizul de printare ----------

PRICES = {"m2_bw": 0.0, "m2_color": 0.0, "currency": "RON"}


def estimate(src, m2_bw=0.0, m2_color=0.0, password=None) -> dict:
    """Pe formate: pagini, m², alb-negru sau color, acoperire cu cerneală, cost."""
    doc, groups = open_doc(src, password), {}
    try:
        for i in range(doc.page_count):
            report(i, doc.page_count, "Measuring pages")
            p = doc[i]
            z = min(1.0, 700 / max(p.rect.width, p.rect.height))
            pix = p.get_pixmap(matrix=pymupdf.Matrix(z, z), alpha=False)
            a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width * 3].reshape(pix.height, pix.width, 3)
            color = bool(((a.max(axis=2).astype(int) - a.min(axis=2)) > 30).mean() > 0.0002)
            ink = float((255 - a.astype(float)).mean() / 255)
            s, l = sorted((p.rect.width, p.rect.height))
            g = groups.setdefault((page_format(s, l), color), {"pages": 0, "m2": 0.0, "ink": 0.0})
            m2 = p.rect.width * p.rect.height / MM / MM / 1e6
            g["pages"] += 1
            g["m2"] += m2
            g["ink"] += ink * m2
        rows = [{"format": f, "color": c, "pages": g["pages"], "m2": g["m2"], "ink": g["ink"] / g["m2"],
                 "cost": g["m2"] * (m2_color if c else m2_bw)} for (f, c), g in groups.items()]
        rows.sort(key=lambda r: (-r["m2"] / r["pages"], r["color"]))
        return {"rows": rows, "pages": sum(r["pages"] for r in rows), "m2": sum(r["m2"] for r in rows),
                "cost": sum(r["cost"] for r in rows)}
    finally:
        doc.close()


def estimate_csv(result, dst) -> None:
    with atomic(dst) as tmp, open(tmp, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["Format", "Colour", "Pages", "m2", "Ink coverage %", "Cost"])
        for r in result["rows"]:
            w.writerow([r["format"], "colour" if r["color"] else "black", r["pages"], f"{r['m2']:.3f}", f"{r['ink'] * 100:.1f}",
                        f"{r['cost']:.2f}"])


# ---------- 3. verificare înainte de trimitere ----------

def valid_cnp(s: str) -> bool:
    if not re.fullmatch(r"[1-9]\d{12}", s) or not (1 <= int(s[3:5]) <= 12 and 1 <= int(s[5:7]) <= 31):
        return False
    c = sum(int(a) * b for a, b in zip(s, (2, 7, 9, 1, 4, 6, 3, 5, 8, 2, 7, 9))) % 11
    return int(s[12]) == (1 if c == 10 else c)


def valid_iban(s: str) -> bool:
    s = s.replace(" ", "").upper()
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", s):
        return False
    return int("".join(str(int(c, 36)) for c in s[4:] + s[:4])) % 97 == 1


def valid_card(s: str) -> bool:
    d = [int(c) for c in re.sub(r"\D", "", s)]
    if not 13 <= len(d) <= 19 or len(set(d)) < 2:
        return False
    return sum(x if i % 2 == 0 else (x * 2 - 9 if x > 4 else x * 2) for i, x in enumerate(reversed(d))) % 10 == 0


PATTERNS = {
    "Personal ID (CNP)": (re.compile(r"(?<!\d)[1-9]\d{12}(?!\d)"), valid_cnp),
    "IBAN": (re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]){11,30}\b"), valid_iban),
    "Card number": (re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)"), valid_card),
    "E-mail": (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), None),
    "Phone": (re.compile(r"(?<![\d.,])(?:\+4|004)?0[237]\d{2}[ .-]?\d{3}[ .-]?\d{3}(?!\d)"), None),
}


def _personal(page):
    """[(tip, text, dreptunghiuri)] pe pagina nerotită; caută și peste cuvinte despărțite prin spații."""
    rows: dict = {}
    for w in page.get_text("words"):
        rows.setdefault((w[5], w[6]), []).append(w)
    out = []
    for ws in rows.values():
        text, spans = "", []
        for w in ws:
            text += " " if text else ""
            spans.append((len(text), len(text) + len(w[4]), pymupdf.Rect(w[:4])))
            text += w[4]
        taken = []
        for kind, (rx, check) in PATTERNS.items():
            for m in rx.finditer(text):
                a, b = m.span()
                s = m.group()
                if check and not check(s) and kind == "IBAN":
                    # expresia poate înghiți și cuvântul următor: se scurtează până când cifra de control se potrivește
                    while " " in s and not check(s):
                        s = s.rsplit(" ", 1)[0]
                    b = a + len(s)
                if check and not check(s) or any(a < y and x < b for x, y in taken):
                    continue
                taken.append((a, b))
                out.append((kind, s, [r for x, y, r in spans if x < b and a < y]))
    return out


def _covered(page):
    """Text aflat sub dreptunghiuri opace desenate după el: „redactări” false, care se pot copia."""
    marks = [(d["seqno"], pymupdf.Rect(d["rect"])) for d in page.get_drawings()
             if d.get("fill") and (d.get("fill_opacity") or 0) > .95 and d["rect"].width > 8 and d["rect"].height > 5
             and any(i[0] == "re" for i in d["items"])]
    out = []
    if marks:
        for t in page.get_texttrace():
            if t.get("type") == 3:
                continue
            chars = [(chr(c[0]), pymupdf.Rect(c[3])) for c in t["chars"]]
            hid = [(c, r) for c, r in chars if any(q > t["seqno"] and m.contains(pymupdf.Point((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2))
                                                    for q, m in marks)]
            if "".join(c for c, _ in hid).strip():
                box = pymupdf.Rect(hid[0][1])
                for _, r in hid:
                    box |= r
                out.append(("".join(c for c, _ in hid).strip(), box))
    return out


def privacy(src, password=None) -> list[dict]:
    """Ce ar vedea un destinatar curios. Fiecare rezultat: kind, page (sau None), text."""
    doc, out = open_doc(src, password), []
    try:
        md = doc.metadata
        for k, name in (("author", "Author"), ("creator", "Created with"), ("title", "Title"), ("keywords", "Keywords")):
            if (md.get(k) or "").strip():
                out.append({"kind": "Document info", "page": None, "text": f"{name}: {md[k]}"})
        for n in doc.embfile_names():
            out.append({"kind": "Attached file", "page": None, "text": n})
        for x in range(1, doc.xref_length()):
            try:
                if doc.xref_get_key(x, "S")[1] == "/JavaScript":
                    out.append({"kind": "Script", "page": None, "text": "The document contains JavaScript"})
                    break
            except Exception:
                continue
        raw = Path(src).read_bytes()
        if raw.count(b"%%EOF") > (2 if b"/Linearized" in raw[:2048] else 1) and doc.can_save_incrementally():
            out.append({"kind": "Earlier versions", "page": None, "text": "Content from before the last edits may still be in the file"})
        for i in range(doc.page_count):
            report(i, doc.page_count, "Checking pages")
            p = doc[i]
            for text, _ in _covered(p):
                out.append({"kind": "Text under a box", "page": i, "text": text})
            for kind, text, _ in _personal(p):
                out.append({"kind": kind, "page": i, "text": text})
            for a in p.annots() or ():
                t = (a.info.get("content") or "").strip()
                if t:
                    out.append({"kind": "Comment", "page": i, "text": t[:120]})
        return out
    finally:
        doc.close()


def clean_copy(src, dst, kinds, password=None) -> int:
    """Copie nouă fără elementele alese: datele se șterg efectiv, nu se acoperă."""
    doc, n = open_doc(src, password), 0
    kinds = set(kinds)
    try:
        for i in range(doc.page_count):
            report(i, doc.page_count, "Cleaning pages")
            p = doc[i]
            boxes = [r for k, _, rs in _personal(p) if k in kinds for r in rs]
            if "Text under a box" in kinds:
                boxes += [r for _, r in _covered(p)]
            if "Comment" in kinds:
                for a in list(p.annots() or ()):
                    if (a.info.get("content") or "").strip():
                        p.delete_annot(a)
                        n += 1
            if boxes:
                rot = p.rotation
                # dreptunghiurile sunt deja pe pagina nerotită
                if rot:
                    p.set_rotation(0)
                _redact(p, [r + (-.5, .8, .5, -.8) for r in boxes], (0, 0, 0))
                if rot:
                    p.set_rotation(rot)
                n += len(boxes)
        if kinds & {"Document info", "Attached file", "Script"}:
            info = "Document info" in kinds
            doc.scrub(attached_files="Attached file" in kinds, embedded_files="Attached file" in kinds, clean_pages=False,
                      hidden_text=False, javascript="Script" in kinds, metadata=info, xml_metadata=info, redactions=False,
                      remove_links=False, reset_fields=False, reset_responses=False, thumbnails=info)
            if info:
                doc.set_metadata({})
        with atomic(dst) as tmp:
            full_save(doc, tmp, compact=True)
        return n
    finally:
        doc.close()


# ---------- 4. împărțirea inteligentă a unui teanc scanat ----------

_KIND = {"factur": "Factura", "invoice": "Invoice", "contract": "Contract", "proces verbal": "Proces verbal", "proces-verbal": "Proces verbal",
         "chitan": "Chitanta", "aviz": "Aviz", "cerere": "Cerere", "adeverin": "Adeverinta", "deciz": "Decizie", "ofert": "Oferta",
         "bon fiscal": "Bon fiscal", "certificat": "Certificat", "autoriza": "Autorizatie", "receipt": "Receipt", "offer": "Offer"}


def _plain(s):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", s) if not unicodedata.combining(c))


def describe(text: str) -> str | None:
    """Nume de fișier din conținut: tip, număr, dată. None dacă începutul paginii nu arată a act nou."""
    head = _plain(" ".join(text.split())[:500])
    low = head.lower()
    hits = [(low.find(k), v) for k, v in _KIND.items() if 0 <= low.find(k) < 220]
    if not hits:
        return None
    at, kind = min(hits)
    num = re.search(r"(?:\bseria?\s+([A-Z]{1,6})\b[\s,]*)?\b(?:nr|no|numar|seria?|number)\b\.?\s*:?\s*([A-Z]{0,5}[ -]?\d[\w/-]*)",
                    head[at:at + 160], re.I)
    if not num:
        return None
    day = re.search(r"\b(\d{1,2})[./-](\d{1,2})[./-](20\d\d)\b", head)
    name = f"{kind} {num[1] + ' ' if num[1] else ''}{num[2].strip()}" + (f" {day[3]}-{int(day[2]):02}-{int(day[1]):02}" if day else "")
    return re.sub(r'[\\/:*?"<>|]+', "-", name).strip(" .-")


def smart_split(src, out_dir, by="auto", password=None) -> list[str]:
    """by: auto (act nou sau pagină goală), blank (numai pagini goale). Fișierele sunt numite după conținut."""
    from .tools import blank_pages
    blanks = set(blank_pages(src, password))
    doc = open_doc(src, password)
    try:
        titles = [None if i in blanks else describe(doc[i].get_text()) for i in range(doc.page_count)]
        groups, cur, last = [], [], None
        for i in range(doc.page_count):
            if i in blanks:
                if cur:
                    groups.append(cur)
                cur, last = [], None
                continue
            if by == "auto" and titles[i] and cur and titles[i] != last:
                groups.append(cur)
                cur = []
            cur.append(i)
            last = titles[i] or last
        if cur:
            groups.append(cur)
    finally:
        doc.close()
    if len(groups) < 2:
        raise ValueError("Only one document was recognized. If the file is scanned, run OCR first, or place blank pages between documents.")
    out, used = [], set()
    for k, g in enumerate(groups):
        report(k, len(groups), "Saving documents")
        base = next((titles[i] for i in g if titles[i]), None) or f"{Path(src).stem} part {k + 1:0{len(str(len(groups)))}}"
        name, n = base, 2
        while name.lower() in used or (Path(out_dir) / f"{name}.pdf").exists():
            name, n = f"{base} ({n})", n + 1
        used.add(name.lower())
        f = Path(out_dir) / f"{name}.pdf"
        extract(src, f, g, password)
        out.append(str(f))
    return out


# ---------- 5. copii urmăribile ----------

LOG = "copii.json"


def traceable(src, out_dir, names, visible=True, password=None) -> list[str]:
    """Câte o copie pentru fiecare destinatar, cu un cod propriu ascuns pe fiecare pagină. Evidența rămâne local."""
    names = [n.strip() for n in names if n.strip()]
    if not names:
        raise ValueError("Type at least one recipient")
    log, out = paths.load_json(LOG, {}), []
    for k, who in enumerate(names):
        report(k, len(names), f"Copy for {who}")
        code = secrets.token_hex(8).upper()
        doc = open_doc(src, password)
        try:
            for i in range(doc.page_count):
                doc.xref_set_key(doc[i].xref, "LeetCopy", f"({code})")
            doc.xref_set_key(doc.pdf_catalog(), "LeetCopy", f"({code})")
            f = Path(out_dir) / (re.sub(r'[\\/:*?"<>|]+', "-", f"{Path(src).stem} - {who}")[:150] + ".pdf")
            if f.exists():
                raise ValueError(f"The file already exists: {f.name}")
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix(".tmp")
            full_save(doc, str(tmp))
        finally:
            doc.close()
        try:
            if visible:
                from .tools import header_footer
                header_footer(str(tmp), footer=f"Copy for {who} · {code[:8]}".replace("{", "(").replace("}", ")"), align="right",
                              size=7, margin=6, password=password)
            tmp.replace(f)
        finally:
            tmp.unlink(missing_ok=True)
        log[code] = {"who": who, "file": Path(src).name, "date": f"{datetime.now():%Y-%m-%d %H:%M}",
                     "sha256": hashlib.sha256(f.read_bytes()).hexdigest()}
        paths.save_json(LOG, log)
        out.append(str(f))
    return out


def identify(src, password=None) -> dict | None:
    """Al cui este exemplarul; „intact” spune dacă fișierul a fost modificat după trimitere."""
    log, codes = paths.load_json(LOG, {}), set()
    doc = open_doc(src, password)
    try:
        for x in (doc.pdf_catalog(), *(doc[i].xref for i in range(doc.page_count))):
            t, v = doc.xref_get_key(x, "LeetCopy")
            if t == "string":
                codes.add(v)
        text = " ".join(doc[i].get_text() for i in range(min(5, doc.page_count)))
    finally:
        doc.close()
    for code, d in log.items():
        if code in codes or f"· {code[:8]}" in text:
            return {**d, "code": code, "intact": hashlib.sha256(Path(src).read_bytes()).hexdigest() == d["sha256"]}
    return None

