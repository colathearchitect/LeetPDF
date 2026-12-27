# SPDX-FileCopyrightText: 2026 colathearchitect
# SPDX-License-Identifier: AGPL-3.0-or-later
"""OCR local (Tesseract inclus în MuPDF) + strat de text invizibil.

Preprocesarea se aplică doar copiei trimise la OCR. Imaginea din PDF nu este atinsă:
peste ea se adaugă un flux separat cu text în modul de randare 3 (invizibil).
"""
from __future__ import annotations

import re
from concurrent.futures import FIRST_COMPLETED, wait

import cv2
import numpy as np
import pymupdf

from . import leftover, paths
from .docs import atomic, editing, make_work, open_doc, unrotated
from .jobs import Cancelled

MARK = b"/LeetPDFOCR BMC"
OLD_MARK = b"/PdfRapidOCR BMC"  # documente procesate înainte de schimbarea numelui
# modelul amestecă sedila cu virgula; forma corectă în română este cu virgulă
CEDILLA = str.maketrans("şţŞŢ", "șțȘȚ")
LANGS = {"ron+eng": "Romanian + English", "eng": "English", "ron": "Romanian", "bul+eng": "Bulgarian + English", "fra": "French",
         "deu": "German", "ita": "Italian", "spa": "Spanish"}
_RO_EN = ("de la în si și cu pe din care pentru este sau nu al ale un prin nr data "
          "the of and to in is for on that with by as are or not from this")
# cuvinte de legătură: după ele se vede dacă pagina a fost citită în poziția corectă. Fără litere singure: apar și în text citit invers
A4 = 595 * 842
COMMON = {"ron": _RO_EN, "eng": _RO_EN,
          "bul": "на за от по да се не са при или до като че това който която към със във ще",
          "deu": "der die das und in zu den von mit ist des im für auf nicht ein eine dem als auch oder bei nach wird",
          "fra": "de la le les et des en un une du que est pour dans par sur au aux ou avec pas ne ce qui sont",
          "ita": "di il la che in un una per del della con non le da al si dei sono alla nel",
          "spa": "de la el que en los las un una por con para del se no es al su como más lo son"}


def deskew_angle(ink: np.ndarray, limit=8.0) -> float:
    """Unghiul la care rândurile dau cel mai contrastant profil orizontal."""
    k = 900 / max(ink.shape)
    small = cv2.resize(ink, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) if k < 1 else ink
    h, w = small.shape

    def score(a):
        m = cv2.getRotationMatrix2D((w / 2, h / 2), a, 1)
        p = cv2.warpAffine(small, m, (w, h)).sum(axis=1, dtype=np.float64)
        return float(((p[1:] - p[:-1]) ** 2).sum())
    best = 0.0
    for span, step in ((limit, 0.5), (0.5, 0.1)):
        best = max(np.arange(best - span, best + span + step / 2, step), key=score)
    return 0.0 if abs(best) < 0.08 or score(best) < score(0) * 1.02 else float(best)


def preprocess(gray: np.ndarray, deskew=True, despeckle=True, contrast=True, scale=None):
    """Întoarce (imagine, matrice 3x3 original -> prelucrat)."""
    img = gray
    if contrast:  # elimină umbre și fundal îngălbenit, apoi întinde contrastul
        small = cv2.resize(img, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
        bg = cv2.medianBlur(cv2.dilate(small, np.ones((9, 9), np.uint8)), 21)
        bg = cv2.resize(bg, (img.shape[1], img.shape[0]))
        img = cv2.divide(img, np.maximum(bg, 60), scale=255)
        lo = float(np.percentile(img, 0.5))
        img = np.clip((img.astype(np.float32) - lo) * 255 / max(255 - lo, 40), 0, 255).astype(np.uint8)
    thr, _ = cv2.threshold(img, 0, 255, cv2.THRESH_OTSU)
    ink = (img <= thr).astype(np.uint8) * 255
    scale = scale or max(gray.shape) / 3500      # 1 = 300 dpi
    img, ink = _light_text(img, ink, scale)
    if despeckle:  # doar puncte izolate, mai mici decât virgula de la ș/ț
        n, lab, st, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
        limit = max(3, int(6 * scale ** 2))
        tiny = st[:, cv2.CC_STAT_AREA] <= limit
        tiny[0] = False
        if tiny.any():
            m = tiny[lab]
            img = img.copy()
            img[m] = 255
            ink[m] = 0
    t = np.eye(3)
    if deskew:
        a = deskew_angle(ink)
        if a:
            h, w = img.shape
            t[:2] = cv2.getRotationMatrix2D((w / 2, h / 2), a, 1)
            img = cv2.warpAffine(img, t[:2], (w, h), flags=cv2.INTER_CUBIC, borderValue=255)
    return _no_rules(img, scale), t


def _light_text(img, ink, scale):
    """Textul deschis de pe benzi închise (antete de tabel) se inversează: Tesseract îl sare."""
    k = max(3, int(17 * scale))
    solid = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
    solid = cv2.morphologyEx(solid, cv2.MORPH_OPEN, np.ones((int(54 * scale) + 1, int(120 * scale) + 1), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(solid)
    if n < 2:
        return img, ink
    dark = np.bincount(lab.ravel(), (ink > 0).ravel(), n) / np.maximum(st[:, cv2.CC_STAT_AREA], 1)
    pick = dark > .68
    pick[0] = False
    m = pick[lab]
    if not m.any():
        return img, ink
    img, ink = img.copy(), ink.copy()
    img[m] = 255 - img[m]
    ink[m] = 255 - ink[m]
    edge = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_GRADIENT, np.ones((max(3, int(7 * scale)),) * 2, np.uint8)) > 0
    img[edge], ink[edge] = 255, 0
    return img, ink


def _no_rules(img, scale):
    """Liniile de tabel se scot: altfel se lipesc de cuvinte sau ascund celule întregi."""
    ink = (img < 150).astype(np.uint8)
    out = img
    for shape in ((1, int(130 * scale)), (int(130 * scale), 1)):
        if max(shape) < 10:
            continue
        n, lab, st, _ = cv2.connectedComponentsWithStats(cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones(shape, np.uint8)))
        long = st[:, 2:4].max(axis=1)
        thin = st[:, cv2.CC_STAT_AREA] / np.maximum(long, 1) < 14 * scale + 1
        thin[0] = False
        m = thin[lab]
        if m.any():
            out = out.copy() if out is img else out
            grow = np.ones((5, 1) if shape[0] == 1 else (1, 5), np.uint8)
            out[cv2.dilate(m.astype(np.uint8), grow) > 0] = 255
    return out


def languages() -> dict:
    """Limbile ale căror modele chiar există pe calculator."""
    have = paths.ocr_languages()
    return {k: v for k, v in LANGS.items() if all(p in have for p in k.split("+"))}


def language() -> str:
    """Ultima limbă aleasă; cu ea se citesc și paginile scanate la editare."""
    have, last = languages(), paths.load_json("setari.json", {}).get("limba_ocr")
    return last if last in have else next(iter(have), "ron+eng")


def remember(lang: str) -> None:
    paths.save_json("setari.json", {**paths.load_json("setari.json", {}), "limba_ocr": lang})


def _recognize(img: np.ndarray, lang: str):
    h, w = img.shape
    # pdfocr nu recunoaște nimic pe pixmap-uri gri, doar RGB
    pix = pymupdf.Pixmap(pymupdf.csRGB, w, h, cv2.cvtColor(img, cv2.COLOR_GRAY2RGB).tobytes(), False)
    pix.set_dpi(300, 300)
    d = pymupdf.open("pdf", pix.pdfocr_tobytes(compress=False, language=lang, tessdata=str(paths.tessdata())))
    pg = d[0]
    kx, ky = w / pg.rect.width, h / pg.rect.height
    words = [(x0 * kx, y0 * ky, x1 * kx, y1 * ky, t) for x0, y0, x1, y1, t, *_ in pg.get_text("words")
             if t.strip() and x1 > x0 and y1 > y0]
    d.close()
    if "ron" in lang:
        words = [(*w[:4], w[4].translate(CEDILLA)) for w in words]
    return words


def _common(words, lang):
    known = {w for x in lang.split("+") for w in COMMON.get(x, _RO_EN).split()}
    return sum(re.sub(r"\W", "", w[4]).lower() in known for w in words)


def needs_ocr(page) -> bool:
    return kind(page) != "text"


def kind(page) -> str:
    """„scan”: aproape totul e imagine. „mixed”: text adevărat, dar și poze sau contururi în care poate fi scris. „text”: gata."""
    text = page.get_text().strip()
    if len(text) < 10:
        return "scan"
    area = abs(page.rect)
    few = len(text) < 100 * max(1, area / A4)              # pe o planșă mare încap mai multe rânduri digitale
    # un scaner poate tăia pagina în fâșii, deci contează cât acoperă imaginile împreună
    seen = np.zeros((60, 60), bool)
    for i in page.get_image_info():
        r = pymupdf.Rect(i["bbox"]) * page.rotation_matrix & page.rect
        if r.width > 30 and r.height > 8:
            x, y = 60 / page.rect.width, 60 / page.rect.height
            seen[int(r.y0 * y):int(np.ceil(r.y1 * y)), int(r.x0 * x):int(np.ceil(r.x1 * x))] = True
    if few and seen.mean() > .6:
        return "scan"
    if any(t["type"] == 3 for t in page.get_texttrace()):  # a trecut deja prin OCR, aici sau în alt program
        return "text"
    drawn = few and sum(len(page.parent.xref_stream(c) or b"") for c in page.get_contents()) > 30000    # text făcut contururi
    return "mixed" if seen.mean() > .02 or drawn else "text"


def _own_text(page) -> list:
    return [t["bbox"] for t in page.get_texttrace() if t["type"] != 3 and any(chr(c[0]).strip() for c in t["chars"])]


def _tiles(gray, s, lang, despeckle, contrast, share=(0, 1)):
    """O planșă mare, deja îndreptată, se citește pe bucăți care se suprapun; altfel scrisul mic se pierde.
    share = (k, n): doar bucățile k, k + n, k + 2n..."""
    step, extra = int(3000 * s), int(400 * s)
    H, W = gray.shape
    spots = [(x, y) for y in range(0, max(1, H - extra), step) for x in range(0, max(1, W - extra), step)]
    out = []
    for x, y in spots[share[0]::share[1]]:
        part = np.ascontiguousarray(gray[y:y + step + extra, x:x + step + extra])
        if part.std() < 2:
            continue
        h, w = part.shape
        img = leftover.drop_dots(preprocess(part, False, despeckle, contrast, s)[0], s)
        half = _recognize(cv2.resize(img, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA), lang)     # încă o șansă pe planuri
        words = leftover.complete(part, _recognize(img, lang), s, lambda im: _recognize(im, lang), leftover.printed)
        for a, b, c, d, text in leftover.unite(words, [(*(v * 2 for v in q[:4]), q[4]) for q in half], part):
            cut = a < 4 and x or b < 4 and y or c > w - 4 and x + w < W or d > h - 4 and y + h < H
            if not cut:                                    # cuvântul tăiat de margine e întreg în bucata vecină
                out.append((a + x, b + y, c + x, d + y, text))
    return out


def _gray(page, zoom):
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csGRAY, alpha=False, annots=False)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width].copy()


def _first_look(gray, s, lang, deskew, despeckle, contrast):
    """(cuvinte, îndreptare, întoarcere, câte sferturi de tură)."""
    img, t = preprocess(gray, deskew, despeckle, contrast, s)
    img = leftover.drop_dots(img, s)
    words, turn, side = _recognize(img, lang), np.eye(3), 0
    # text normal: 20-40% cuvinte de legătură. Aproape deloc = posibil culcată sau cu susul în jos
    low = 0.04 if set(lang.split("+")) <= {"ron", "eng"} else 0.12
    if _common(words, lang) <= low * len(words):
        H, W = img.shape
        turns = {2: [[-1, 0, W], [0, -1, H], [0, 0, 1]],
                 1: [[0, 1, 0], [-1, 0, W], [0, 0, 1]],
                 3: [[0, -1, H], [1, 0, 0], [0, 0, 1]]}
        best = _common(words, lang) + 1
        for k, m in turns.items():
            alt = _recognize(np.ascontiguousarray(np.rot90(img, k)), lang)
            if _common(alt, lang) > max(best, .1 * len(alt)):      # câteva potriviri apar și din întâmplare
                best, words, turn, side = _common(alt, lang), alt, np.array(m, float), k
    return words, t, turn, side


def _turn_sheet(look, full, s, more, lang):
    """Planșă cu scris mic și titluri puține: poziția se află din bucata cu cele mai multe litere, citită de aproape."""
    words, t, turn, _ = look
    full = _straight(full, t, 0, more)
    step = int(1700 * s)
    best, part = 0, None
    for y in range(0, full.shape[0] - step // 4, step):
        for x in range(0, full.shape[1] - step // 4, step):
            c = full[y:y + step, x:x + step]
            n, _, st, _ = cv2.connectedComponentsWithStats(cv2.adaptiveThreshold(c, 1, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV,
                                                                                 int(41 * s) | 1, 18))
            size = st[1:, 2:4].max(axis=1)
            k = int(((size > 12 * s) & (size < 60 * s) & (st[1:, 2:4].min(axis=1) > 3 * s)).sum())
            if k > best:
                best, part = k, c
    if best < 20:
        return look
    seen = []
    for k in range(4):
        im = np.ascontiguousarray(np.rot90(part, k))
        got = _recognize(preprocess(im, False, True, True, s)[0], lang)
        sure = [w for w in got if len(w[4]) > 2 and leftover.printed(w, im)]
        seen.append(3 * _common(sure, lang) + sum(len(w[4]) for w in sure) / 6)
    side = int(np.argmax(seen))
    if not side or seen[side] < 1.6 * seen[0] + 3:
        return look
    H, W = (round(v / more) for v in full.shape)
    m = {2: [[-1, 0, W], [0, -1, H], [0, 0, 1]], 1: [[0, 1, 0], [-1, 0, W], [0, 0, 1]], 3: [[0, -1, H], [1, 0, 0], [0, 0, 1]]}[side]
    return [], t, np.array(m, float), side


def _straight(gray, t, side, k=1.0):
    """Tonurile originale, cu îndreptarea găsită la prima citire: acolo se văd și textele de pe poze. k: de câte ori e mai mare."""
    if not np.array_equal(t, np.eye(3)):
        m = np.diag([k, k, 1]) @ t @ np.diag([1 / k, 1 / k, 1])
        gray = cv2.warpAffine(gray, m[:2], gray.shape[::-1], flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return np.ascontiguousarray(np.rot90(gray, side))


def ocr_page(path, pno, password=None, lang="ron+eng", force=False, dpi=300,
             deskew=True, despeckle=True, contrast=True, stage=None) -> dict:
    """Rulează în proces propriu. Cuvintele vin în spațiul PDF nativ: (text, matrice, mărime, lățime).

    O planșă mare se poate împărți între procese (vezi `recognize`): stage="look" întoarce {"look": ...} după prima
    citire, ("part", look, k, n) citește o parte din bucăți, iar ("join", look, cuvinte) leagă totul."""
    if paths.tessdata() is None:
        raise FileNotFoundError("Missing OCR models. Run scripts\\setup.ps1")
    doc = open_doc(path, password)
    try:
        page = doc[pno]
        sort = kind(page)
        if not force and sort == "text":
            return {"page": pno, "words": None}
        long = max(page.rect.width, page.rect.height)
        # din planșa văzută întreagă se iau doar titlurile și înclinarea, deci ajunge o imagine mai mică
        zoom = dpi / 72 if dpi / 72 * long < 7500 else 4200 / long
        more = min(dpi / 72, 20000 / long) / zoom
        s = zoom * 72 / 300
        step, look, *rest = stage if isinstance(stage, tuple) else (stage, None)
        if look is None:
            gray = _gray(page, zoom)
            if gray.std() < 2 and more <= 1.15:
                return {"page": pno, "words": []}
            look = _first_look(gray, s, lang, deskew, despeckle, contrast)
            if more > 1.15 and not look[3] and _common(look[0], lang) < 5:
                look = _turn_sheet(look, _gray(page, zoom * more), s * more, more, lang)
            if more > 1.15:                    # titlurile uriașe: aceeași a doua citire, dar la scara lor
                look = (leftover.complete(_straight(gray, look[1], look[3]), look[0], 3 * s, lambda im: _recognize(im, lang), leftover.printed),
                        *look[1:])
        words, t, turn, side = look
        if more <= 1.15:
            words = leftover.complete(_straight(gray, t, side), words, s, lambda im: _recognize(im, lang))
        elif step == "look":
            return {"page": pno, "look": look}
        else:
            full = _straight(_gray(page, zoom * more), t, side, more)
            if step == "part":
                return {"page": pno, "part": _tiles(full, s * more, lang, despeckle, contrast, rest)}
            fine = rest[0] if step == "join" else _tiles(full, s * more, lang, despeckle, contrast)
            words = leftover.blend([(*(v * more for v in w[:4]), w[4]) for w in words], fine, full, s * more)
            words = [(*(v / more for v in w[:4]), w[4]) for w in words]
        if more <= 1.15 and sort == "mixed":
            words = leftover.beside(words, _straight(gray, t, side))
        inv = np.linalg.inv(turn @ t)
        derot = page.derotation_matrix
        with unrotated(page):
            to_pdf = derot * ~page.transformation_matrix
            # textul adevărat al paginii (nu stratul invizibil al altui OCR) nu se scrie a doua oară
            own = [(pymupdf.Rect(c) * ~page.transformation_matrix).normalize() for c in _own_text(page)]

        def pt(x, y):
            u = inv @ (x, y, 1)
            return pymupdf.Point(u[0] / zoom, u[1] / zoom) * to_pdf
        out = []
        for x0, y0, x1, y1, text in words:
            size = (y1 - y0) / zoom
            base = y1 - 0.2 * (y1 - y0)
            p, q, r = pt(x0, base), pt(x1, base), pt(x0, y0)
            width = abs(q - p)
            up = abs(r - p)
            if width < 0.1 or up < 0.1:
                continue
            m = ((q.x - p.x) / width, (q.y - p.y) / width, (r.x - p.x) / up, (r.y - p.y) / up, p.x, p.y)
            if not any(o.contains(p + (q - p) / 2 + (r - p) * .35) for o in own):
                out.append((text, m, size, width))
        return {"page": pno, "words": out}
    finally:
        doc.close()


def _glyphless_font(doc) -> int:
    """Font Type0 fără contururi: orice caracter Unicode BMP, ~1 KB în fișier."""
    for x in range(1, doc.xref_length()):  # refolosit la o a doua rulare
        try:
            if "true" in (doc.xref_get_key(x, "LeetPDFOCR")[1], doc.xref_get_key(x, "PdfRapidOCR")[1]):
                return x
        except Exception:
            continue
    cmap = (b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
            b"/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
            b"/CMapName /Adobe-Identity-UCS def /CMapType 2 def\n"
            b"1 begincodespacerange <0000> <FFFF> endcodespacerange\n"
            b"1 beginbfrange <0000> <FFFF> <0000> endbfrange\n"
            b"endcmap CMapName currentdict /CMap defineresource pop end end")
    uni, desc, cid, font = (doc.get_new_xref() for _ in range(4))
    doc.update_object(uni, "<<>>")
    doc.update_stream(uni, cmap)
    doc.update_object(desc, "<</Type/FontDescriptor/FontName/GlyphLessFont/Flags 5/FontBBox[0 -200 500 800]"
                            "/ItalicAngle 0/Ascent 800/Descent -200/CapHeight 800/StemV 80>>")
    doc.update_object(cid, "<</Type/Font/Subtype/CIDFontType2/BaseFont/GlyphLessFont/CIDToGIDMap/Identity"
                           "/CIDSystemInfo<</Registry(Adobe)/Ordering(Identity)/Supplement 0>>"
                           f"/DW 500/FontDescriptor {desc} 0 R>>")
    doc.update_object(font, "<</Type/Font/Subtype/Type0/BaseFont/GlyphLessFont/Encoding/Identity-H"
                            f"/DescendantFonts[{cid} 0 R]/ToUnicode {uni} 0 R/LeetPDFOCR true>>")
    return font


def _add_font(doc, page_xref: int, font: int) -> None:
    """Adaugă /FPrOcr în resursele paginii, fie ele directe, indirecte sau moștenite."""
    holder, seen = page_xref, set()
    while doc.xref_get_key(holder, "Resources")[0] == "null" and holder not in seen:
        seen.add(holder)
        kind, val = doc.xref_get_key(holder, "Parent")
        if kind != "xref":
            holder = page_xref
            doc.xref_set_key(holder, "Resources", "<<>>")
            break
        holder = int(val.split()[0])
    xref, prefix = holder, "Resources/"
    kind, val = doc.xref_get_key(holder, "Resources")
    if kind == "xref":
        xref, prefix = int(val.split()[0]), ""
    kind, val = doc.xref_get_key(xref, prefix + "Font")
    if kind == "xref":
        doc.xref_set_key(int(val.split()[0]), "FPrOcr", f"{font} 0 R")
    else:
        if kind == "null":
            doc.xref_set_key(xref, prefix + "Font", "<<>>")
        doc.xref_set_key(xref, prefix + "Font/FPrOcr", f"{font} 0 R")


_WORD = re.compile(rb"/FPrOcr (\S+) Tf (\S+) Tz (\S+) (\S+) (\S+) (\S+) (\S+) (\S+) Tm <([0-9A-F]+)> Tj")


def read_layer(doc, page) -> list:
    """Cuvintele din stratul scris de LeetPDF, în forma dată de ocr_page."""
    out = []
    for c in page.get_contents():
        s = doc.xref_stream(c) or b""
        if any(m in s[:64] for m in (MARK, OLD_MARK)):
            for size, tz, *m, text in _WORD.findall(s):
                codes = [int(text[i:i + 4], 16) for i in range(0, len(text) - 4, 4)]
                size = float(size)
                out.append(("".join(map(chr, codes)), tuple(map(float, m)), size, float(tz) / 100 * .5 * size * len(codes)))
    return out


def write_layer(doc, results) -> int:
    results = [r for r in results if r["words"] or r.get("clear")]
    if not results:
        return 0
    font = _glyphless_font(doc)
    for r in results:
        page = doc[r["page"]]
        page.wrap_contents()
        body = [MARK, b"q BT 3 Tr"]
        for text, m, size, width in r["words"]:
            codes = [ord(c) if ord(c) < 0x10000 else 0xFFFD for c in text]
            tz = 100 * width / (0.5 * size * len(codes))
            body.append(("/FPrOcr %.2f Tf %.2f Tz %.5f %.5f %.5f %.5f %.2f %.2f Tm <%s0020> Tj" % (
                size, tz, *m, "".join("%04X" % c for c in codes))).encode())
        body.append(b"ET Q EMC")
        x = doc.get_new_xref()
        doc.update_object(x, "<<>>")
        doc.update_stream(x, b"\n".join(body))
        keep = [c for c in page.get_contents()
                if not any(m in (doc.xref_stream(c) or b"")[:64] for m in (MARK, OLD_MARK))]
        doc.xref_set_key(page.xref, "Contents", "[" + " ".join(f"{c} 0 R" for c in [*keep, x]) + "]")
        _add_font(doc, page.xref, font)
    return len(results)


def write_layer_to(path, results, password=None) -> int:
    with editing(path, password) as doc:
        return write_layer(doc, results)


def recognize(jobs, path, pages, password=None, progress=None, **opts):
    """Pagini în paralel; o planșă mare se împarte și ea. O pagină care eșuează nu oprește documentul. -> (rezultate, erori)"""
    pool = jobs.pool
    res, errors, big = [], {}, {}
    wait_for = {pool.submit(ocr_page, path, p, password, stage="look", **opts): p for p in pages}
    done, total = 0, len(wait_for)
    while wait_for:
        ready, _ = wait(wait_for, timeout=.3, return_when=FIRST_COMPLETED)
        if jobs.cancel.is_set():
            for g in wait_for:
                g.cancel()
            raise Cancelled("OCR cancelled")
        for f in ready:
            p = wait_for.pop(f)
            done += 1
            try:
                r = f.result()
                if p in errors:
                    continue
                if "look" in r:
                    n = min(12, max(2, jobs.workers))
                    big[p] = [r["look"], n, []]
                    todo = [("part", r["look"], k, n) for k in range(n)]
                    total += n + 1
                elif "part" in r:
                    big[p][1] -= 1
                    big[p][2] += r["part"]
                    todo = [("join", big[p][0], big[p][2])] if not big[p][1] else []
                else:
                    big.pop(p, None)
                    res.append(r)
                    todo = []
                for stage in todo:
                    wait_for[pool.submit(ocr_page, path, p, password, stage=stage, **opts)] = p
            except Exception as e:
                errors[p] = str(e)
            if progress:
                progress(done, max(total, done), "OCR")
    if errors and not res:
        raise RuntimeError(next(iter(errors.values())))
    return sorted(res, key=lambda r: r["page"]), errors


def ocr_file(jobs, src, dst, pages=None, password=None, progress=None, **opts):
    """Varianta fișier -> fișier (CLI, lot, watch folder)."""
    doc = open_doc(src, password)
    n = doc.page_count
    doc.close()
    res, errors = recognize(jobs, str(src), pages or list(range(n)), password, progress, **opts)
    with atomic(dst) as tmp:
        make_work(src, tmp, password)
        count = write_layer_to(tmp, res, password)
    return count, errors
