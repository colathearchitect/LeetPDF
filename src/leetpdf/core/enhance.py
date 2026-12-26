# SPDX-FileCopyrightText: 2026 colathearchitect
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Îmbunătățirea imaginilor, local: AI (Real-ESRGAN prin ONNX Runtime) sau clasic (OpenCV).

AI-ul „ghicește” detalii: poate deforma litere și cifre foarte mici. De aceea rezultatul se scrie
mereu într-un fișier nou, iar metoda „document” (clasică) e cea implicită pentru acte.
"""
from __future__ import annotations

import io
import os
import sys
from pathlib import Path

import cv2
import numpy as np

from . import paths
from .docs import atomic, full_save, open_doc
from .jobs import report

MODES = ("document", "ai")
_session = None


def model_path() -> Path | None:
    cands = [os.environ.get("LEETPDF_MODELS"), paths.home() / "models"]
    if getattr(sys, "frozen", False):
        cands += [Path(sys.executable).parent / "models", Path(sys._MEIPASS) / "models"]
    cands.append(Path(__file__).resolve().parents[3] / "models")
    return next((Path(c) / "enhance.onnx" for c in cands if c and (Path(c) / "enhance.onnx").exists()), None)


def _net():
    global _session
    if _session is None:
        m = model_path()
        if m is None:
            raise FileNotFoundError("Missing AI model. Run scripts\\setup.ps1")
        import onnxruntime as ort
        o = ort.SessionOptions()
        o.intra_op_num_threads = max(1, (os.cpu_count() or 4) // 2)
        _session = ort.InferenceSession(str(m), o, providers=["CPUExecutionProvider"])
    return _session


def enhance_ai(rgb: np.ndarray, scale=2.0, denoise=0.5, tile=256, pad=12, tick=lambda: None) -> np.ndarray:
    """Pe bucăți cu margine comună, ca să nu se vadă îmbinările și memoria să rămână mică."""
    net, (H, W) = _net(), rgb.shape[:2]
    out = np.empty((round(H * scale), round(W * scale), 3), np.uint8)
    src = cv2.copyMakeBorder(rgb, pad, pad, pad, pad, cv2.BORDER_REFLECT_101 if min(H, W) > pad else cv2.BORDER_REPLICATE)
    dn = np.array(denoise, np.float32)
    for y in range(0, H, tile):
        for x in range(0, W, tile):
            h, w = min(tile, H - y), min(tile, W - x)
            t = src[y:y + h + 2 * pad, x:x + w + 2 * pad]
            r = net.run(None, {"x": t.transpose(2, 0, 1)[None].astype(np.float32) / 255, "dn": dn})[0][0]
            r = r[:, pad * 4:(pad + h) * 4, pad * 4:(pad + w) * 4].transpose(1, 2, 0)
            r = (np.clip(r, 0, 1) * 255 + 0.5).astype(np.uint8)
            y0, y1, x0, x1 = round(y * scale), round((y + h) * scale), round(x * scale), round((x + w) * scale)
            out[y0:y1, x0:x1] = cv2.resize(r, (x1 - x0, y1 - y0), interpolation=cv2.INTER_AREA)
            tick()
    return out


def enhance_document(rgb: np.ndarray) -> np.ndarray:
    """Hârtie albă, scris clar: elimină umbrele, reduce zgomotul, accentuează. Nu inventează forme."""
    small = cv2.resize(rgb, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
    k = max(3, int(max(small.shape[:2]) / 60) | 1)
    bg = cv2.medianBlur(cv2.dilate(small, np.ones((k, k), np.uint8)), min(2 * k + 1, 255))
    bg = cv2.resize(bg, (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_LINEAR)
    a = cv2.divide(rgb, np.maximum(bg, 60), scale=255)
    a = cv2.bilateralFilter(a, 5, 30, 3)
    a = cv2.addWeighted(a, 1.7, cv2.GaussianBlur(a, (0, 0), 1.4), -0.7, 0)
    return np.clip((a.astype(np.float32) - 12) * 255 / 228, 0, 255).astype(np.uint8)


def _run(rgb, mode, scale, denoise, label):
    if mode == "document":
        report(0, 1, label)
        out = enhance_document(rgb)
        return out if scale == 1 else cv2.resize(out, None, fx=scale, fy=scale, interpolation=cv2.INTER_LANCZOS4)
    total = -(-rgb.shape[0] // 256) * -(-rgb.shape[1] // 256)
    n = 0

    def tick():
        nonlocal n
        n += 1
        report(n, total, label)
    return enhance_ai(rgb, scale, denoise, tick=tick)


def enhance_image(src, dst, mode="ai", scale=2.0, denoise=0.5) -> tuple[int, int]:
    from PIL import Image, ImageOps
    with Image.open(src) as im:
        dpi = im.info.get("dpi")
        im = ImageOps.exif_transpose(im)
        alpha = im.convert("RGBA").getchannel("A") if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info else None
        rgb = np.asarray(im.convert("RGB"))
    if rgb.shape[0] * rgb.shape[1] * scale * scale > 400e6:
        raise ValueError("The resulting image would be too large. Choose a smaller scale.")
    out = Image.fromarray(_run(rgb, mode, scale, denoise, f"Enhancing: {Path(src).name}"))
    if alpha is not None:
        out.putalpha(alpha.resize(out.size, Image.LANCZOS))
    ext = Path(dst).suffix.lower()
    fmt = {".jpg": "JPEG", ".jpeg": "JPEG", ".tif": "TIFF", ".tiff": "TIFF"}.get(ext, "PNG")
    kw = {"dpi": tuple(float(d) * scale for d in dpi)} if dpi else {}
    if fmt == "JPEG":
        out = out.convert("RGB")
        kw["quality"] = 93
    with atomic(dst) as tmp:
        out.save(tmp, fmt, **kw)
    return out.size


def enhance_pdf(src, dst, mode="document", pages=None, scale=1.0, denoise=0.5, password=None) -> int:
    """Înlocuiește imaginile mari (scanările). Textul, inclusiv stratul OCR, rămâne pe loc."""
    import pymupdf
    from PIL import Image
    doc = open_doc(src, password)
    done = set()
    try:
        pages = list(range(doc.page_count)) if pages is None else pages
        for n, i in enumerate(pages):
            for im in doc[i].get_image_info(xrefs=True):
                x = im["xref"]
                cover = abs(pymupdf.Rect(im["bbox"]) & doc[i].rect) / abs(doc[i].rect)
                if not x or x in done or cover < 0.25 or im["width"] < 200:
                    continue
                if doc.xref_get_key(x, "SMask")[0] == "xref" or doc.xref_get_key(x, "ImageMask")[1] == "true":
                    continue
                pix = pymupdf.Pixmap(doc, x)
                if pix.alpha or pix.colorspace is None:
                    continue
                pix = pix if pix.n == 3 else pymupdf.Pixmap(pymupdf.csRGB, pix)
                rgb = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 3)
                out = _run(rgb, mode, scale, denoise, f"Enhancing: page {i + 1} ({n + 1} of {len(pages)})")
                spread = out.max(axis=2).astype(int) - out.min(axis=2)
                pil = Image.fromarray(out)
                gray = float((spread > 40).mean()) < 0.0005
                if gray:
                    pil = pil.convert("L")
                buf = io.BytesIO()
                pil.save(buf, "JPEG", quality=85, optimize=True)
                doc.update_stream(x, buf.getvalue(), compress=False)
                for key, val in (("Filter", "/DCTDecode"), ("DecodeParms", "null"), ("Decode", "null"),
                                 ("Mask", "null"), ("Width", str(pil.width)), ("Height", str(pil.height)),
                                 ("BitsPerComponent", "8"), ("ColorSpace", "/DeviceGray" if gray else "/DeviceRGB")):
                    doc.xref_set_key(x, key, val)
                done.add(x)
        with atomic(dst) as tmp:
            full_save(doc, tmp)
        return len(done)
    finally:
        doc.close()
