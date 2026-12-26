# SPDX-FileCopyrightText: 2026 colathearchitect
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Deschidere, copie de lucru, salvare atomică, operații pe pagini și conversii.

Toate funcțiile primesc căi de fișiere, deci rulează identic din UI, CLI și teste.
"""
from __future__ import annotations

import io
import os
import shutil
from contextlib import contextmanager
from pathlib import Path

import pymupdf

from .jobs import report


class NeedPassword(Exception):
    pass


def open_doc(path, password: str | None = None) -> pymupdf.Document:
    doc = pymupdf.open(path)
    if doc.needs_pass and not doc.authenticate(password or ""):
        doc.close()
        raise NeedPassword(str(path))
    if not doc.is_pdf:
        doc.close()
        raise ValueError(f"Not a PDF file: {path}")
    return doc


def open_free(path, password: str | None = None) -> pymupdf.Document:
    """Pentru unelte care scriu un PDF nou, fără protecție: nu trebuie să devină o deblocare pe ocolite."""
    doc = open_doc(path, password)
    if doc.metadata.get("encryption"):
        doc.close()
        raise ValueError(f"{Path(path).name} is protected. LeetPDF does not create unprotected copies of protected documents.")
    return doc


def open_copy(path, password: str | None = None) -> pymupdf.Document:
    """Pentru exportul conținutului: respectă interdicția de copiere pusă de autor."""
    doc = open_doc(path, password)
    if doc.metadata.get("encryption") and not doc.permissions & pymupdf.PDF_PERM_COPY \
            and not doc.authenticate(password or "") & 4:  # 4 = parola autorului
        doc.close()
        raise ValueError(f"The author of {Path(path).name} does not allow copying its content.")
    return doc


@contextmanager
def atomic(dst):
    """Scrie lângă destinație și înlocuiește la final: o eroare nu strică fișierul existent."""
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(f".{dst.name}.{os.getpid()}.tmp")
    try:
        yield str(tmp)
        os.replace(tmp, dst)
    finally:
        tmp.unlink(missing_ok=True)


@contextmanager
def editing(path, password=None):
    """Editare incrementală pe copia de lucru. Undo = trunchierea fișierului."""
    doc = open_doc(path, password)
    try:
        yield doc
        doc.saveIncr()
    finally:
        doc.close()


@contextmanager
def unrotated(page):
    """PyMuPDF plasează greșit conținutul când pagina are și /Rotate, și CropBox decalat.
    Pe durata operației rotația e 0; coordonatele nerotite rămân aceleași."""
    rot = page.rotation
    if rot:
        page.set_rotation(0)
    try:
        yield page
    finally:
        if rot:
            page.set_rotation(rot)


def info(path, password=None) -> dict:
    doc = open_doc(path, password)
    try:
        sizes, bad = [], []
        for i in range(doc.page_count):
            try:
                r = doc[i].rect
                if r.width < 1 or r.height < 1:
                    raise ValueError("zero size")
                sizes.append((r.width, r.height))
            except Exception:
                sizes.append((595.0, 842.0))
                bad.append(i)
        return {"pages": doc.page_count, "sizes": sizes, "bad": bad,
                "repaired": bool(doc.is_repaired), "encrypted": bool(doc.needs_pass or doc.metadata.get("encryption")),
                "signed": doc.get_sigflags() > 0, "title": doc.metadata.get("title") or ""}
    finally:
        doc.close()


def make_work(src, dst, password=None) -> int:
    """Copie de lucru pe care se poate salva incremental. Repară fișierele stricate."""
    doc = open_doc(src, password)
    try:
        if doc.can_save_incrementally():
            shutil.copyfile(src, dst)
        else:
            doc.save(dst, garbage=1, encryption=pymupdf.PDF_ENCRYPT_KEEP)
    finally:
        doc.close()
    return os.path.getsize(dst)


def full_save(doc, dst, compact=False) -> None:
    """Rescriere completă: obiectele șterse (redactate, înlocuite) dispar fizic din fișier.
    Fluxurile de imagine rămân identice bit cu bit."""
    doc.save(dst, garbage=3, deflate=True, use_objstms=1 if compact else 0,
             encryption=pymupdf.PDF_ENCRYPT_KEEP)


def save_pdf(src, dst, password=None, stamps=(), rewrite=False, flatten=True, bake=False) -> None:
    """rewrite=False păstrează octeții originali și adaugă doar ce s-a schimbat."""
    from .stamps import apply_stamps
    with atomic(dst) as tmp:
        doc = open_doc(src, password)
        try:
            if bake:
                doc.bake()
                rewrite = True
            incremental = not rewrite and doc.can_save_incrementally()
            if incremental:
                doc.close()
                shutil.copyfile(src, tmp)
                if not stamps:
                    return
                doc = open_doc(tmp, password)
            if stamps:
                apply_stamps(doc, stamps, flatten=flatten, filename=Path(dst).stem)
            if incremental:
                doc.saveIncr()
            else:
                full_save(doc, tmp)
        finally:
            if not doc.is_closed:
                doc.close()


# ---------- pagini ----------

def parse_pages(spec: str | None, count: int) -> list[int]:
    """'1-3,7,10-' -> indici de la 0, în ordinea cerută."""
    if not spec or not spec.strip():
        return list(range(count))
    out = []
    for part in spec.replace(" ", "").split(","):
        if not part:
            continue
        a, dash, b = part.partition("-")
        try:
            lo = int(a) if a else 1
            hi = (int(b) if b else count) if dash else lo
        except ValueError:
            raise ValueError(f"Invalid page range: {part}") from None
        if not (1 <= lo <= count and 1 <= hi <= count):
            raise ValueError(f"Pages outside the document (1-{count}): {part}")
        out += range(lo - 1, hi) if lo <= hi else range(lo - 1, hi - 2, -1)
    return out


def select_pages(path, order, password=None) -> None:
    with editing(path, password) as doc:
        doc.select(list(order))


def rotate_pages(path, pages, delta, password=None) -> None:
    with editing(path, password) as doc:
        for i in pages:
            doc[i].set_rotation((doc[i].rotation + delta) % 360)


def extract(src, dst, pages, password=None) -> None:
    doc = open_free(src, password)
    out = pymupdf.open()
    try:
        for n, i in enumerate(pages):
            out.insert_pdf(doc, from_page=i, to_page=i, final=n == len(pages) - 1)
        with atomic(dst) as tmp:
            out.save(tmp, garbage=3, deflate=True)
    finally:
        out.close()
        doc.close()


def merge(sources, dst) -> int:
    """Unește PDF-uri și imagini, în ordine, păstrând cuprinsul."""
    out, toc = pymupdf.open(), []
    try:
        for n, s in enumerate(sources):
            report(n, len(sources), f"Merging: {Path(s).name}")
            start = out.page_count
            if Path(s).suffix.lower() == ".pdf":
                d = open_free(s)
                sub = d.get_toc()
                out.insert_pdf(d)
                d.close()
            else:
                sub = []
                _add_image_pages(out, s, "a4")
            toc.append([1, Path(s).stem, start + 1])
            toc += [[lvl + 1, title, p + start if p > 0 else start + 1] for lvl, title, p, *_ in sub]
        out.set_toc(toc)
        with atomic(dst) as tmp:
            out.save(tmp, garbage=3, deflate=True)
        return out.page_count
    finally:
        out.close()


def split(src, out_dir, every=1, ranges=None, password=None) -> list[str]:
    """La fiecare N pagini sau pe intervale explicite ('1-3;4-10')."""
    doc = open_doc(src, password)
    n = doc.page_count
    doc.close()
    if ranges:
        parts = [parse_pages(r, n) for r in ranges.split(";") if r.strip()]
    else:
        if every < 1:
            raise ValueError("Pages per file must be at least 1")
        parts = [list(range(i, min(i + every, n))) for i in range(0, n, every)]
    out = []
    for k, p in enumerate(parts, 1):
        report(k - 1, len(parts), "Splitting")
        f = Path(out_dir) / f"{Path(src).stem}_{k:0{len(str(len(parts)))}}.pdf"
        extract(src, f, p, password)
        out.append(str(f))
    return out


# ---------- imagini ----------

IMAGE_EXT = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp")
_EXIF = {3: 180, 6: 270, 8: 90}  # rotație în sens trigonometric cerută de insert_image


def _add_image_pages(out, path, size: str) -> None:
    from PIL import Image, ImageSequence
    with Image.open(path) as im:
        frames = getattr(im, "n_frames", 1)
        for frame in ImageSequence.Iterator(im) if frames > 1 else [im]:
            w, h = frame.size
            dpi = frame.info.get("dpi", (0, 0))
            dx, dy = (float(d) if d and 50 <= float(d) <= 2400 else 150.0 for d in dpi[:2])
            rot = _EXIF.get(frame.getexif().get(274, 1), 0)
            pw, ph = w * 72 / dx, h * 72 / dy
            if rot in (90, 270):
                pw, ph = ph, pw
            if size == "a4":
                a, b = 595.276, 841.89
                page = out.new_page(width=a if pw <= ph else b, height=b if pw <= ph else a)
                rect = page.rect + (18, 18, -18, -18)
            else:
                page = out.new_page(width=pw, height=ph)
                rect = page.rect
            if frames == 1 and frame.format in ("JPEG", "PNG"):
                page.insert_image(rect, filename=str(path), rotate=rot)  # JPEG intră fără recompresie
            else:
                buf = io.BytesIO()
                f = frame if frame.mode in ("1", "L", "RGB", "RGBA") else frame.convert("RGB")
                f.save(buf, "PNG")
                page.insert_image(rect, stream=buf.getvalue(), rotate=rot)


def images_to_pdf(images, dst, size="a4") -> int:
    out = pymupdf.open()
    try:
        for i, p in enumerate(images):
            report(i, len(images), f"Image: {Path(p).name}")
            _add_image_pages(out, p, size)
        with atomic(dst) as tmp:
            out.save(tmp, garbage=3, deflate=True)
        return out.page_count
    finally:
        out.close()


def pdf_to_images(src, out_dir, fmt="png", dpi=200, pages=None, password=None, quality=90) -> list[str]:
    doc = open_copy(src, password)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    res = []
    try:
        pages = list(range(doc.page_count)) if pages is None else pages
        for k, i in enumerate(pages):
            report(k, len(pages), "Exporting images")
            pix = doc[i].get_pixmap(dpi=dpi)
            f = out_dir / f"{Path(src).stem}_{i + 1:0{len(str(doc.page_count))}}.{fmt}"
            if fmt == "png":
                pix.save(f)
            else:
                from PIL import Image
                im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                kw = {"compression": "tiff_lzw"} if fmt in ("tif", "tiff") else {"quality": quality}
                im.save(f, dpi=(dpi, dpi), **kw)
            res.append(str(f))
        return res
    finally:
        doc.close()


# nume: (dpi țintă, calitate JPEG); None = fără pierderi
LEVELS = {"lossless": None, "medium": (150, 75), "strong": (100, 50)}


def _shrink_images(doc, target: int, quality: int) -> None:
    """Micșorează imaginile la `target` DPI (după dimensiunea reală de pe pagină) și le trece în JPEG.
    doc.rewrite_images() reduce doar cu factori întregi și sare exact peste scanările de 300 DPI."""
    import cv2
    import numpy as np
    dpi: dict[int, float] = {}
    for i in range(doc.page_count):
        try:
            for im in doc[i].get_image_info(xrefs=True):
                (a, b, c, d, _, _), x = im["transform"], im["xref"]
                w, h = (a * a + b * b) ** 0.5, (c * c + d * d) ** 0.5
                if x and w > 1 and h > 1:
                    cur = min(im["width"] / w, im["height"] / h) * 72
                    dpi[x] = min(dpi.get(x, 1e9), cur)  # contează folosirea cea mai mare de pe pagini
        except Exception:
            continue
    for n, (x, cur) in enumerate(dpi.items()):
        report(n, len(dpi), "Compressing images")
        try:
            # alb-negru (CCITT/JBIG2): deja mic, iar JPEG l-ar strica. Mască de culoare: s-ar strica.
            if doc.xref_get_key(x, "BitsPerComponent")[1] == "1" or doc.xref_get_key(x, "Mask")[0] == "array" \
                    or doc.xref_get_key(x, "ImageMask")[1] == "true":
                continue
            pix = pymupdf.Pixmap(doc, x)
            if pix.alpha or pix.colorspace is None:
                continue
            if pix.n > 3:
                pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
            a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width * pix.n]
            a = a.reshape(pix.height, pix.width, pix.n)
            if cur > target * 1.2:
                k = target / cur
                a = cv2.resize(a, (max(1, round(pix.width * k)), max(1, round(pix.height * k))),
                               interpolation=cv2.INTER_AREA)
            gray = a.ndim == 2 or a.shape[2] == 1
            _, jpg = cv2.imencode(".jpg", a if gray else a[..., ::-1],
                                  [cv2.IMWRITE_JPEG_QUALITY, quality, cv2.IMWRITE_JPEG_OPTIMIZE, 1])
            if len(jpg) >= len(doc.xref_stream_raw(x)) * 0.95:
                continue
            doc.update_stream(x, jpg.tobytes(), compress=False)
            for key, val in (("Filter", "/DCTDecode"), ("DecodeParms", "null"), ("Decode", "null"),
                             ("Width", str(a.shape[1])), ("Height", str(a.shape[0])), ("BitsPerComponent", "8"),
                             ("ColorSpace", "/DeviceGray" if gray else "/DeviceRGB")):
                doc.xref_set_key(x, key, val)
        except Exception as e:
            if type(e).__name__ == "Cancelled":
                raise
            continue  # imagine nedecodabilă: rămâne cum era


def compress(src, dst, level="medium", password=None) -> tuple[int, int]:
    """Întoarce (octeți înainte, după). Nu produce niciodată un fișier mai mare."""
    before = os.path.getsize(src)
    with atomic(dst) as tmp:
        doc = open_doc(src, password)
        try:
            report(0, 3, "Compressing images")
            if LEVELS[level]:
                dpi, q = LEVELS[level]
                _shrink_images(doc, dpi, q)
            report(1, 3, "Compressing fonts")
            try:
                doc.subset_fonts()
            except Exception:
                pass  # font atipic: rămâne integral
            report(2, 3, "Writing")
            full_save(doc, tmp, compact=True)
        finally:
            doc.close()
        if os.path.getsize(tmp) >= before:
            shutil.copyfile(src, tmp)
        after = os.path.getsize(tmp)
    return before, after


def rasterize(src, dst, dpi=200, pages=None, password=None) -> None:
    """Rezervă pentru drivere care se blochează: fiecare pagină devine o imagine."""
    doc = open_free(src, password)
    out = pymupdf.open()
    try:
        pages = list(range(doc.page_count)) if pages is None else pages
        for k, i in enumerate(pages):
            report(k, len(pages), "Rasterizing")
            pg = doc[i]
            pix = pg.get_pixmap(dpi=dpi)
            new = out.new_page(width=pg.rect.width, height=pg.rect.height)
            new.insert_image(new.rect, stream=pix.tobytes("jpeg", jpg_quality=88))
        with atomic(dst) as tmp:
            out.save(tmp, garbage=3)
    finally:
        out.close()
        doc.close()
