import io
import os
from pathlib import Path

import numpy as np
import pymupdf
import pytest
from PIL import Image, ImageDraw, ImageFont

RO = ["Contract de prestări servicii nr. 1234 din data de 15.03.2024",
      "Părțile au convenit asupra următoarelor condiții și obligații.",
      "Beneficiarul achită suma în termen de treizeci de zile.",
      "The supplier shall deliver the goods within ten working days.",
      "Semnătura și ștampila sunt necesare pentru validarea actului."]


@pytest.fixture(autouse=True, scope="session")
def _home(tmp_path_factory):
    os.environ["LEETPDF_HOME"] = str(tmp_path_factory.mktemp("home"))


@pytest.fixture(scope="session")
def jobs(_home):
    from leetpdf.core.jobs import Jobs
    j = Jobs(workers=4)
    yield j
    j.stop()


def scan_image(skew=0.0, noise=True, turn=0, dpi=300) -> Image.Image:
    """Pagină A4 „scanată”: hârtie gălbuie, umbră, praf, înclinare."""
    w, h = int(8.27 * dpi), int(11.69 * dpi)
    im = Image.new("L", (w, h), 255)
    d = ImageDraw.Draw(im)
    font = ImageFont.truetype(r"C:\Windows\Fonts\times.ttf", int(dpi * 12 / 72))
    for i in range(20):
        d.text((dpi * 0.9, dpi * (1 + i * 0.35)), RO[i % 5], font=font, fill=20)
    im = im.rotate(skew, resample=Image.BICUBIC, fillcolor=255)
    a = np.asarray(im).astype(np.float32)
    if noise:
        rng = np.random.default_rng(1)
        a = a * np.linspace(0.75, 0.97, w)[None, :] + rng.normal(0, 5, a.shape)
        a[rng.integers(0, h, 3000), rng.integers(0, w, 3000)] = 0
    im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    return im.rotate(turn, expand=True) if turn else im


def scan_pdf(path, images, rotations=None, crop=False, dpi=300):
    doc = pymupdf.open()
    for k, im in enumerate(images):
        w, h = im.width * 72 / dpi, im.height * 72 / dpi
        pg = doc.new_page(width=w, height=h)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=85)
        pg.insert_image(pg.rect, stream=buf.getvalue())
        if crop:
            pg.set_cropbox(pymupdf.Rect(20, 30, w - 10, h - 15))
        if rotations:
            pg.set_rotation(rotations[k])
    doc.save(path)
    doc.close()
    return str(path)


def text_pdf(path, pages=3, rotations=(0,), size=(595, 842)):
    doc = pymupdf.open()
    for i in range(pages):
        pg = doc.new_page(width=size[0], height=size[1])
        pg.insert_text((72, 100), f"Pagina numarul {i + 1}", fontsize=14)
        pg.insert_text((72, 130), "Valoare totala: 1500 lei", fontsize=11)
        pg.insert_text((72, 145), "Randul de dedesubt ramane", fontsize=11)
        pg.set_rotation(rotations[i % len(rotations)])
    doc.save(path)
    doc.close()
    return str(path)


def pixels(page, scale=1.0, clip=None):
    p = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False, clip=clip)
    return np.frombuffer(p.samples, np.uint8).reshape(p.height, p.width, 3).astype(int)


def raw_streams(path) -> bytes:
    """Toți octeții utili ai fișierului, decomprimați."""
    d = pymupdf.open(path)
    out = Path(path).read_bytes()
    for x in range(1, d.xref_length()):
        try:
            out += d.xref_object(x).encode("utf-8", "replace")
            if d.xref_is_stream(x):
                out += d.xref_stream(x) or b""
        except Exception:
            pass
    d.close()
    return out
