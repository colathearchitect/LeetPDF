import io
import os
import queue
import shutil
import time
from pathlib import Path

import cv2
import numpy as np
import pymupdf
import pytest
from PIL import Image, ImageDraw, ImageFont
from conftest import RO, pixels, raw_streams, scan_image, scan_pdf, text_pdf

from leetpdf.core import docs, edit, enhance, ocr, paths, printing, scanedit, stamps
from leetpdf.core.render import RenderPool, Tile

ROT = (0, 90, 180, 270)


def leaked(path):
    """„1500 lei” ca text simplu sau hexazecimal, oriunde în fișier."""
    b = raw_streams(path)
    return b"1500 lei" in b or b"1500 lei".hex().encode() in b.lower()


# ---------- randare ----------

@pytest.fixture
def pool():
    q = queue.Queue()
    p = RenderPool(lambda *a: q.put(a), workers=2)
    yield p, q
    p.stop()


def test_tiles_equal_full_page(tmp_path, pool):
    f = text_pdf(tmp_path / "a.pdf", 4, ROT, (500, 700))
    p, q = pool
    p.set_doc(f)
    d = pymupdf.open(f)
    for i in range(4):
        full = pixels(d[i], 1.5)
        H, W = full.shape[:2]
        tiles = [Tile(i, 1.5, x, y, min(256, W - x), min(256, H - y))
                 for y in range(0, H, 256) for x in range(0, W, 256)]
        p.request(tiles)
        got = np.zeros_like(full)
        for _ in tiles:
            _, t, w, h, data, err = q.get(timeout=20)
            assert err is None and (w, h) == (t.w, t.h)
            got[t.y:t.y + h, t.x:t.x + w] = np.frombuffer(data, np.uint8).reshape(h, w, 3)
        assert np.abs(got - full).mean() < 0.5


def test_worker_crash_recovers(tmp_path, pool):
    f = text_pdf(tmp_path / "a.pdf", 2)
    p, q = pool
    p.set_doc(f)
    p.slots[0].proc.kill()
    p.slots[0].proc.join()
    p.request([Tile(0, 1, 0, 0, 100, 100), Tile(1, 1, 0, 0, 100, 100)])
    assert all(q.get(timeout=20)[5] is None for _ in range(2))


def test_release_allows_overwrite(tmp_path, pool):
    f = text_pdf(tmp_path / "a.pdf", 2)
    g = text_pdf(tmp_path / "b.pdf", 1)
    p, q = pool
    p.set_doc(f)
    p.request([Tile(0, 1, 0, 0, 100, 100)])
    q.get(timeout=20)
    p.set_doc(None)
    os.replace(g, f)


def test_encrypted_leaves_no_cache(tmp_path, pool):
    f = text_pdf(tmp_path / "a.pdf", 1)
    d = pymupdf.open(f)
    e = str(tmp_path / "enc.pdf")
    d.save(e, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="abc", owner_pw="xyz")
    with pytest.raises(docs.NeedPassword):
        docs.info(e)
    assert docs.info(e, "abc")["pages"] == 1
    before = set(paths.sub("cache").iterdir())
    p, q = pool
    p.set_doc(e, "abc")
    p.request([Tile(0, 4, 0, 0, 512, 512)])
    assert q.get(timeout=20)[5] is None
    assert set(paths.sub("cache").iterdir()) == before
    w = str(tmp_path / "w.pdf")
    docs.make_work(e, w, "abc")
    edit.add_text(w, 0, (50, 300, 300, 330), "adăugat", password="abc")
    out = str(tmp_path / "o.pdf")
    docs.save_pdf(w, out, "abc", rewrite=True)
    with pytest.raises(docs.NeedPassword):
        docs.info(out)
    assert "adăugat" in docs.open_doc(out, "abc")[0].get_text()


# ---------- fișiere corupte ----------

@pytest.mark.parametrize("damage", ["trunchiat", "xref", "gunoi"])
def test_corrupt_files_open_edit_save(tmp_path, damage):
    f = Path(text_pdf(tmp_path / "a.pdf", 5))
    b = f.read_bytes()
    if damage == "trunchiat":
        b = b[:int(len(b) * 0.8)]
    elif damage == "xref":
        b = b.replace(b"startxref", b"startxxxx")
    else:
        b = b"\x00garbage\n" * 20 + b[:-200]
    f.write_bytes(b)
    i = docs.info(f)
    assert i["pages"] >= 1
    w, out = str(tmp_path / "w.pdf"), str(tmp_path / "o.pdf")
    docs.make_work(f, w)
    edit.add_text(w, 0, (50, 300, 300, 330), "test")
    docs.save_pdf(w, out, rewrite=True)
    assert docs.info(out)["pages"] == i["pages"]
    assert not docs.info(out)["repaired"]


def test_bad_page_does_not_block_others(tmp_path, pool):
    f = text_pdf(tmp_path / "a.pdf", 3)
    d = pymupdf.open(f)
    d.xref_set_key(-1, "Info", "null")
    d.update_object(d[1].xref, "<</Type/Page/MediaBox[0 0 0 0]/Contents 9999 0 R>>")
    g = str(tmp_path / "b.pdf")
    d.save(g)
    d.close()
    assert docs.info(g)["pages"] == 3
    p, q = pool
    p.set_doc(g)
    p.request([Tile(i, 1, 0, 0, 100, 100) for i in range(3)])
    res = {t.page: err for _, t, _, _, _, err in (q.get(timeout=20) for _ in range(3))}
    assert res[0] is None and res[2] is None


# ---------- ștampile ----------

def logo(tmp_path):
    im = Image.new("RGB", (400, 300), "white")
    im.paste((200, 0, 0), (100, 100, 300, 150))   # bară roșie sus
    im.paste((0, 0, 200), (100, 150, 300, 200))   # bară albastră jos
    f = tmp_path / "logo.png"
    im.save(f)
    return stamps.clean_image(f)


def test_clean_image(tmp_path):
    im = Image.open(logo(tmp_path))
    assert im.size == (200, 100) and im.mode == "RGBA"
    a = Image.new("RGB", (100, 100), "white")
    a.paste((230, 230, 230), (20, 20, 60, 60))
    a.paste((0, 0, 0), (30, 30, 40, 40))
    a.save(tmp_path / "g.tif")
    out = np.asarray(Image.open(stamps.clean_image(tmp_path / "g.tif", crop=False)))
    assert out[0, 0, 3] == 0 and out[35, 35, 3] == 255 and 0 < out[50, 50, 3] < 255


@pytest.mark.parametrize("crop", [False, True])
@pytest.mark.parametrize("rot", ROT)
def test_stamp_position_every_rotation(tmp_path, rot, crop):
    f = text_pdf(tmp_path / "a.pdf", 1, (rot,))
    if crop:
        d = pymupdf.open(f)
        d[0].set_cropbox(pymupdf.Rect(20, 40, 560, 800))
        d.saveIncr()
        d.close()
    s = stamps.Stamp(page=0, x=200, y=300, w=100, h=50, image=logo(tmp_path))
    out = str(tmp_path / "o.pdf")
    docs.save_pdf(f, out, stamps=[s.to_dict()])
    a = pixels(pymupdf.open(out)[0])
    assert a[312, 250, 0] > 180 and a[312, 250, 2] < 40   # roșu în jumătatea de sus, cum se vede
    assert a[338, 250, 2] > 180 and a[338, 250, 0] < 40
    assert a[295, 250].min() > 240 and a[325, 195].min() > 240 and a[325, 305].min() > 240


@pytest.mark.parametrize("rot", (0, 90))
def test_stamp_free_angle_clockwise(tmp_path, rot):
    f = text_pdf(tmp_path / "a.pdf", 1, (rot,))
    s = stamps.Stamp(page=0, x=200, y=300, w=100, h=50, image=logo(tmp_path), angle=30)
    out = str(tmp_path / "o.pdf")
    docs.save_pdf(f, out, stamps=[s])
    a = pixels(pymupdf.open(out)[0])
    dark = np.argwhere(a[230:420, 150:350].min(axis=2) < 100) + (230, 150)
    left, right = dark[dark[:, 1] < 215][:, 0].mean(), dark[dark[:, 1] > 285][:, 0].mean()
    assert right > left + 20                               # orar: partea dreaptă coboară
    assert abs(dark[:, 1].mean() - 250) < 2 and abs(dark[:, 0].mean() - 325) < 2


def test_stamp_on_scan_is_transparent_and_lossless(tmp_path):
    f = scan_pdf(tmp_path / "s.pdf", [scan_image()])
    d = pymupdf.open(f)
    before = d.extract_image(d[0].get_images()[0][0])["image"]
    d.close()
    out = str(tmp_path / "o.pdf")
    docs.save_pdf(f, out, stamps=[stamps.Stamp(image=logo(tmp_path), x=100, y=700, w=100, h=100)])
    assert Path(out).read_bytes().startswith(Path(f).read_bytes())  # original intact, doar adăugat
    d2 = pymupdf.open(out)
    assert before in [d2.extract_image(i[0])["image"] for i in d2[0].get_images(full=True)]
    docs.save_pdf(out, tmp_path / "o2.pdf", rewrite=True)
    d3 = pymupdf.open(tmp_path / "o2.pdf")
    assert before in [d3.extract_image(i[0])["image"] for i in d3[0].get_images(full=True)]


def test_dynamic_text_batch_stays_small(tmp_path):
    f = text_pdf(tmp_path / "a.pdf", 200)
    base = stamps.Stamp(x=300, y=700, w=180, h=40, text="Intrare nr. {n:04}\nȘtampilă {page}/{pages}", border=True)
    out = str(tmp_path / "o.pdf")
    docs.save_pdf(f, out, stamps=stamps.spread(base, range(200), 7), rewrite=True)
    d = pymupdf.open(out)
    assert "Intrare nr. 0007" in d[0].get_text() and "Ștampilă 200/200" in d[199].get_text()
    assert os.path.getsize(out) - os.path.getsize(f) < 400_000
    with pytest.raises(ValueError):
        stamps.expand("{n:zz}")


def test_layer_when_not_flattened(tmp_path):
    f = text_pdf(tmp_path / "a.pdf", 1)
    docs.save_pdf(f, tmp_path / "o.pdf", stamps=[stamps.Stamp(text="X")], flatten=False)
    assert len(pymupdf.open(tmp_path / "o.pdf").get_ocgs()) == 1


# ---------- OCR ----------

needs_models = pytest.mark.skipif(paths.tessdata() is None, reason="lipsesc modelele OCR")


def _found(page):
    t = page.get_text()
    return [w for w in ("Contract", "prestări", "Părțile", "condiții", "supplier", "ștampila") if w in t]


@needs_models
@pytest.mark.parametrize("skew", [0, 3.0, -2.2])
def test_ocr_text_aligned_and_look_unchanged(tmp_path, jobs, skew):
    f = scan_pdf(tmp_path / "s.pdf", [scan_image(skew)])
    out = str(tmp_path / "o.pdf")
    n, err = ocr.ocr_file(jobs, f, out)
    assert (n, err) == (1, {})
    a, b = pymupdf.open(f)[0], pymupdf.open(out)[0]
    assert len(_found(b)) >= 5, b.get_text()[:400]
    assert np.array_equal(pixels(a, 2), pixels(b, 2))
    # în jurul cuvântului găsit trebuie să fie chiar cerneala lui
    hit = b.search_for("Contract")[0]
    ink = pixels(b, 3, hit).min(axis=2) < 110
    assert 0.05 < ink.mean() < 0.6


@needs_models
def test_ocr_mixed_rotation_and_cropbox(tmp_path, jobs):
    # imagine culcată + /Rotate care o îndreaptă: exact cum livrează multe scanere
    ims = [scan_image(turn=t) for t in (0, 90, 180, 270)]
    f = scan_pdf(tmp_path / "s.pdf", ims, rotations=(0, 90, 180, 270), crop=True)
    out = str(tmp_path / "o.pdf")
    n, err = ocr.ocr_file(jobs, f, out)
    assert (n, err) == (4, {})
    d = pymupdf.open(out)
    for pg in d:
        assert len(_found(pg)) >= 5, (pg.number, pg.get_text()[:300])
        hit = (pg.search_for("Contract")[0] * pg.rotation_matrix).normalize()
        assert hit.width > hit.height
        assert 0.05 < (pixels(pg, 3, hit).min(axis=2) < 110).mean() < 0.6


@needs_models
def test_ocr_upside_down_without_rotate_flag(tmp_path, jobs):
    f = scan_pdf(tmp_path / "s.pdf", [scan_image(turn=180), scan_image(turn=90), scan_image(turn=270)])
    out = str(tmp_path / "o.pdf")
    ocr.ocr_file(jobs, f, out)
    for pg in pymupdf.open(out):
        assert len(_found(pg)) >= 5, pg.number
        assert 0.05 < (pixels(pg, 3, pg.search_for("Contract")[0]).min(axis=2) < 110).mean() < 0.6


@needs_models
def test_ocr_skips_digital_and_reruns_cleanly(tmp_path, jobs):
    t = text_pdf(tmp_path / "t.pdf", 1)
    assert ocr.ocr_page(t, 0)["words"] is None
    f = scan_pdf(tmp_path / "s.pdf", [scan_image()])
    a, b = str(tmp_path / "a.pdf"), str(tmp_path / "b.pdf")
    ocr.ocr_file(jobs, f, a)
    ocr.ocr_file(jobs, a, b, force=True)
    assert pymupdf.open(b)[0].get_text().count("Contract") == pymupdf.open(a)[0].get_text().count("Contract")


LANG_ROWS = {
    "bul+eng": ["Договорът е сключен на 15.03.2024 г. между страните.", "Плащането се извършва по банков път до тридесет дни.",
                "Съдържанието на PDF файла на Microsoft Windows."],
    "deu": ["Der Vertrag wurde am 15.03.2024 in München geschlossen.", "Die Lieferung erfolgt für größere Mengen in zehn Tagen."],
    "fra": ["Le contrat a été signé à Besançon le 15 mars 2024.", "Le fournisseur livre les pièces dans un délai de dix jours."],
    "ita": ["Il contratto è stato firmato a Milano il 15 marzo 2024.", "La qualità è più importante della quantità."],
    "spa": ["El contrato fue firmado en España el 15 de marzo de 2024.", "El camión pequeño es del año de fabricación."]}


def lang_scan(path, lang, turn=0):
    im = Image.new("L", (2480, 3508), 240)
    d, font = ImageDraw.Draw(im), ImageFont.truetype(r"C:\Windows\Fonts\times.ttf", 50)
    rows = LANG_ROWS[lang]
    for i in range(12):
        d.text((270, 300 + 105 * i), rows[i % len(rows)], font=font, fill=25)
    return scan_pdf(path, [im.rotate(turn, expand=True)])


@needs_models
@pytest.mark.parametrize("turn", [0, 180])
@pytest.mark.parametrize("lang", LANG_ROWS)
def test_ocr_other_languages(tmp_path, lang, turn):
    got = {w[0] for w in ocr.ocr_page(lang_scan(tmp_path / "s.pdf", lang, turn), 0, None, lang)["words"]}
    want = {w for r in LANG_ROWS[lang] for w in r.split()}
    assert len(want & got) >= .9 * len(want), want - got


@needs_models
@pytest.mark.parametrize("lang,old,new", [("deu", "zehn", "zwölf"), ("fra", "dix", "douze"), ("ita", "quantità", "velocità"), ("spa", "pequeño", "español")])
def test_edit_scan_in_other_languages(tmp_path, jobs, lang, old, new):
    f, o = lang_scan(tmp_path / "s.pdf", lang), str(tmp_path / "o.pdf")
    ocr.ocr_file(jobs, f, o, lang=lang)
    ln = next(x for x in edit.lines(o, 0) if old in x["text"])
    assert edit.replace_line(o, 0, ln, ln["text"].replace(old, new)) == "scan"
    d = pymupdf.open(o)
    assert new in d[0].get_text()
    ocr.write_layer(d, [{"page": 0, "words": [], "clear": True}])
    d.save(tmp_path / "gol.pdf")
    assert any(new in x["text"] for x in edit.scan_lines(str(tmp_path / "gol.pdf"), 0, None, lang))


@needs_models
def test_bulgarian_search_and_edit(tmp_path, jobs):
    f, o = lang_scan(tmp_path / "s.pdf", "bul+eng"), str(tmp_path / "o.pdf")
    ocr.ocr_file(jobs, f, o, lang="bul+eng")
    assert len(edit.search(o, "банков")) == 4
    ln = next(x for x in edit.lines(o, 0) if "Плащането" in x["text"])
    assert edit.replace_line(o, 0, ln, ln["text"].replace("тридесет", "четиридесет")) == "scan"
    d = pymupdf.open(o)
    assert "четиридесет" in d[0].get_text()
    ocr.write_layer(d, [{"page": 0, "words": [], "clear": True}])      # se citește de pe foaie, nu din stratul ascuns
    d.save(tmp_path / "gol.pdf")
    assert any("четиридесет" in x["text"] for x in edit.scan_lines(str(tmp_path / "gol.pdf"), 0, None, "bul+eng"))


def test_ocr_language_is_remembered(tmp_path, monkeypatch):
    monkeypatch.setenv("LEETPDF_HOME", str(tmp_path))
    paths.save_json("setari.json", {"tema": "dark"})
    monkeypatch.setattr(paths, "ocr_languages", lambda: ["bul", "eng", "ron"])
    assert ocr.language() == "ron+eng" and "fra" not in ocr.languages()
    ocr.remember("bul+eng")
    assert ocr.language() == "bul+eng" and paths.load_json("setari.json", {})["tema"] == "dark"
    ocr.remember("fra")                                                 # model lipsă
    assert ocr.language() == "ron+eng"


def _photo(path, im):
    b = io.BytesIO()
    im.save(b, "JPEG", quality=75)
    d = pymupdf.open()
    p = d.new_page(width=595, height=595 * im.height / im.width)
    p.insert_image(p.rect, stream=b.getvalue())
    d.save(path)
    return str(path)


def _font(name, size):
    return ImageFont.truetype(rf"C:\Windows\Fonts\{name}.ttf", size)


def _read(f, lang="ron+eng"):
    return " ".join(w[0] for w in ocr.ocr_page(f, 0, None, lang)["words"])


@needs_models
def test_ocr_photo_with_text_on_picture(tmp_path):
    """Un afiș JPEG pus în PDF: titlu mare și rânduri mici, albe, peste o poză întunecată."""
    soft = np.random.default_rng(3).uniform(20, 110, (24, 18, 3)).astype(np.float32)
    im = Image.fromarray(np.clip(cv2.resize(soft, (1500, 2100), interpolation=cv2.INTER_CUBIC), 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(im)
    for y, t, font in ((120, "CONCERT IN PARC", _font("arialbd", 120)), (480, "Duminica 12 iulie, ora 20:30", _font("segoeui", 56)),
                       (1800, "Telefon: 0269 555 123", _font("arial", 36)), (1900, "Organizator: Teatrul Mare", _font("arial", 32))):
        d.text((110, y), t, font=font, fill="white")
    text = _read(_photo(tmp_path / "p.pdf", im))
    missing = [w for w in ("CONCERT", "iulie", "20:30", "0269", "555", "123", "Teatrul") if w not in text]
    assert not missing, text


SHEET = ["Parterul are o suprafata de 1250 mp", "Depozitare echipamente tehnice", "The ground floor hosts a library",
         "Acoperis verde cu panouri solare", "Rezistenta la foc este de 90 minute"]


def _sheet(path, tilt=0.0, rotate=0):
    """Planșă de 84 x 119 cm: o imagine la 150 dpi cu titlu, scris de 7 puncte și hașuri, plus un rând digital lung."""
    im = Image.new("RGB", (4967, 7016), "white")
    d = ImageDraw.Draw(im)
    d.text((300, 250), "PLAN PARTER", font=_font("arialbd", 220), fill=(20, 20, 20))
    for i, t in enumerate(SHEET):
        for x, y in ((300, 1200), (3300, 6000)):
            d.text((x, y + 26 * i), t, font=_font("arial", 15), fill=(40, 40, 40))
    for k in range(0, 1500, 22):
        d.line((1500 + k, 3000, 1200 + k, 3900), fill=(90, 90, 90), width=2)
    im = im.rotate(tilt, resample=Image.BICUBIC, fillcolor="white")
    b = io.BytesIO()
    im.save(b, "JPEG", quality=88)
    doc = pymupdf.open()
    p = doc.new_page(width=2384, height=3368)
    p.insert_image(p.rect, stream=b.getvalue())
    p.insert_text((1200, 60), "Faculty project, sheet number four, drawn by the design team for the public library competition, spring edition, final",
                  fontsize=16)
    p.set_rotation(rotate)
    doc.save(path)
    return str(path)


@needs_models
@pytest.mark.parametrize("tilt,rotate", [(0, 0), (1.5, 0), (0, 90)])
def test_ocr_large_sheet(tmp_path, jobs, tilt, rotate):
    f, o = _sheet(tmp_path / "p.pdf", tilt, rotate), str(tmp_path / "o.pdf")
    assert ocr.ocr_file(jobs, f, o) == (1, {})
    text = pymupdf.open(o)[0].get_text()
    flat = " ".join(text.split())
    assert "PLAN PARTER" in flat and text.count("competition") == 1
    want = [w for t in SHEET for w in t.split()]
    got = flat.split()
    assert sum(min(2, got.count(w)) / want.count(w) for w in want) >= .9 * 2 * len(set(want)), flat     # fiecare rând e de două ori
    assert len(flat) < 750, flat                              # hașurile nu devin litere


@needs_models
def test_ocr_scan_in_strips(tmp_path):
    im = scan_image().convert("L")
    doc = pymupdf.open()
    p = doc.new_page(width=595, height=842)
    for k in range(8):
        b = io.BytesIO()
        im.crop((0, im.height * k // 8, im.width, im.height * (k + 1) // 8)).save(b, "PNG")
        p.insert_image(pymupdf.Rect(0, 842 * k / 8, 595, 842 * (k + 1) / 8), stream=b.getvalue(), keep_proportion=False)
    p.insert_text((400, 20), "Registratura 1234 / 2025", fontsize=9)
    doc.save(tmp_path / "f.pdf")
    assert "Beneficiarul" in _read(str(tmp_path / "f.pdf"))


@needs_models
def test_ocr_text_page_with_picture_and_outlines(tmp_path):
    body = "This page has plenty of real text that any program can already select, search and copy. " * 3
    im = Image.new("RGB", (900, 400), (225, 232, 240))
    d = ImageDraw.Draw(im)
    d.text((60, 80), "Opening hours", font=_font("arialbd", 54), fill=(20, 40, 90))
    d.text((60, 200), "Monday to Friday from 09:00 to 17:30", font=_font("arial", 36), fill=(30, 30, 30))
    b = io.BytesIO()
    im.save(b, "JPEG", quality=85)
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_textbox((50, 50, 545, 200), body, fontsize=11)
    doc.save(tmp_path / "t.pdf")
    assert ocr.ocr_page(str(tmp_path / "t.pdf"), 0)["words"] is None      # fără imagini nu e nimic de citit
    p.insert_image((100, 300, 500, 478), stream=b.getvalue())
    doc.save(tmp_path / "m.pdf")
    text = _read(str(tmp_path / "m.pdf"))
    assert "Opening" in text and "Monday" in text and "17:30" in text and "plenty" not in text, text
    lines, more = edit.page_lines(str(tmp_path / "m.pdf"), 0)
    assert lines and more
    # text transformat în contururi: se vede, dar nu există ca text
    doc = pymupdf.open()
    p = doc.new_page()
    for i in range(20):
        p.insert_text((60, 80 + 30 * i), RO[i % 5], fontsize=13, fontfile=r"C:\\Windows\\Fonts\\times.ttf", fontname="T")
    svg = pymupdf.open("svg", p.get_svg_image(text_as_path=True).encode())
    out = pymupdf.open("pdf", svg.convert_to_pdf())
    out[0].insert_text((60, 30), "Document 15 / 2025", fontsize=9)
    out.save(tmp_path / "c.pdf")
    assert "Beneficiarul" in _read(str(tmp_path / "c.pdf"))


@needs_models
def test_ocr_dark_screen_and_header(tmp_path):
    im = Image.new("RGB", (1400, 900), (24, 26, 34))
    d, rows = ImageDraw.Draw(im), ["Settings", "Dark theme enabled", "Notifications are turned off", "Last backup: 14 March 2025"]
    for i, t in enumerate(rows):
        d.text((90, 80 + i * 150), t, font=_font("segoeui", 44), fill=(235, 235, 240) if i % 2 == 0 else (130, 135, 150))
    text = _read(_photo(tmp_path / "d.pdf", im), "eng")
    assert all(w in text for r in rows for w in r.split()), text
    # antet: rânduri mici lângă o siglă, cum au hârtiile oficiale
    im = Image.new("RGB", (1654, 2339), "white")
    d = ImageDraw.Draw(im)
    for k in range(4):
        d.ellipse((220 + 40 * k, 240, 320 + 40 * k, 340), outline=(90, 90, 90), width=3)
    head = ["INSTITUTUL", "FACULTATEA DE", "DESEN TEHNIC"]
    for i, t in enumerate(head):
        d.text((520, 240 + 32 * i), t, font=_font("arial", 23), fill=(90, 90, 90))
    for i, t in enumerate(("Tel: 0040213000112, Fax: 0040213000109", "Tel. decanat: 0040213000104")):
        d.text((960, 240 + 24 * i), t, font=_font("arial", 18), fill=(90, 90, 90))
    for i in range(14):
        d.text((220, 500 + 60 * i), "Solicit echivalarea probei promovate în sesiunea din iulie.", font=_font("times", 36), fill=(40, 40, 40))
    d.text((220, 1400), "Nume " + "." * 120, font=_font("times", 36), fill=(40, 40, 40))
    text = _read(_photo(tmp_path / "h.pdf", im))
    assert all(w in text for t in (*head, "0040213000112 0040213000109 0040213000104") for w in t.split()), text
    assert text.count("echivalarea") == 14 and "ooo" not in text and "eee" not in text


def test_words_from_pictures_are_checked():
    from leetpdf.core.leftover import plausible
    assert all(map(plausible, ("Contract", "PowerPoint,", "LeetPDF", "IBANs", "IT-65E),", "0269", "Договорът", "s'engage", "că", "I.")))
    assert not any(map(plausible, ("ooooooocsoes", "(fw(4“dAU", "—", "CONCERTIDE:VARA", "ISâmbaătă", "|", "xkrtw")))


# ---------- editare ----------

@pytest.mark.parametrize("rot", ROT)
def test_replace_line(tmp_path, rot):
    f = text_pdf(tmp_path / "a.pdf", 1, (rot,))
    ln = next(x for x in edit.lines(f, 0) if "Valoare" in x["text"])
    edit.replace_line(f, 0, ln, "Valoare totală: 2750 lei și ștampilă")
    out = str(tmp_path / "o.pdf")
    docs.save_pdf(f, out, rewrite=True)
    pg = pymupdf.open(out)[0]
    t = pg.get_text()
    assert "Valoare totală: 2750 lei și ștampilă" in t and "1500" not in t
    assert "Randul de dedesubt" in t and "Pagina numarul 1" in t
    new = next(x for x in edit.lines(out, 0) if "2750" in x["text"])
    assert abs(new["origin"][1] - ln["origin"][1]) < 1 and abs(new["origin"][0] - ln["origin"][0]) < 1
    assert not leaked(out)


@needs_models
def test_replace_on_scan(tmp_path, jobs):
    f = scan_pdf(tmp_path / "s.pdf", [scan_image()])
    o = str(tmp_path / "o.pdf")
    ocr.ocr_file(jobs, f, o)
    ln = next(x for x in edit.lines(o, 0) if "Contract" in x["text"])
    assert ln["scan"]
    edit.replace_line(o, 0, ln, "Text nou pus peste scan")
    pg = pymupdf.open(o)[0]
    assert "Text nou pus peste scan" in pg.get_text()
    assert not pg.search_for("1234", clip=pymupdf.Rect(ln["raw"]))
    a = pixels(pg, 2, pymupdf.Rect(ln["rect"]))
    assert np.median(a) > 150  # fundalul hârtiei, nu o pată


def _scan_line(f, what="Beneficiarul"):
    return next(x for x in edit.scan_lines(f, 0) if what in x["text"])


@needs_models
@pytest.mark.parametrize("crop", [False, True])
@pytest.mark.parametrize("rot,skew", [(0, 0), (90, 1.5), (180, -1.5), (270, 0)])
def test_edit_scan_without_ocr(tmp_path, rot, skew, crop):
    # imaginea stă întoarsă în fișier, iar /Rotate o îndreaptă la afișare
    f = scan_pdf(tmp_path / "s.pdf", [scan_image(skew, turn=rot)], rotations=[rot], crop=crop)
    got, scan = edit.page_lines(f, 0)
    assert scan and not got
    size = os.path.getsize(f)
    ln = _scan_line(f)
    assert os.path.getsize(f) == size                      # citirea nu schimbă documentul
    z = 2
    before = pixels(pymupdf.open(f)[0], z)
    assert edit.replace_line(f, 0, ln, ln["text"].replace("treizeci", "patruzeci")) == "scan"
    d = pymupdf.open(f)
    after = pixels(d[0], z)
    r = [int(v * z) for v in ln["rect"]]
    diff = np.abs(after - before).max(axis=2) > 40
    assert diff[r[1]:r[3], r[0]:r[2]].sum() > 50
    diff[r[1] - 6:r[3] + 6] = False
    assert diff.sum() < 20                                 # rândurile vecine neatinse
    text = d[0].get_text()
    assert "patruzeci de zile" in text and "within" in text and len(edit.page_lines(f, 0)[0]) >= 19
    # textul nou chiar se citește de pe foaie, nu doar din stratul ascuns
    o = str(tmp_path / "gol.pdf")
    ocr.write_layer(d, [{"page": 0, "words": [], "clear": True}])
    d.save(o)
    assert any("patruzeci" in x["text"] for x in edit.scan_lines(o, 0))


@needs_models
def test_edit_scan_twice_delete_and_long(tmp_path):
    f = scan_pdf(tmp_path / "s.pdf", [scan_image(.7)])
    edit.replace_line(f, 0, _scan_line(f), "Beneficiarul plătește suma")
    ln = next(x for x in edit.lines(f, 0) if "plătește" in x["text"])
    edit.replace_line(f, 0, ln, "Beneficiarul plătește suma integrală de 12.500 lei în termen de cel mult nouăzeci de zile lucrătoare")
    ln = next(x for x in edit.lines(f, 0) if "integrală" in x["text"])
    assert ln["rect"][2] < pymupdf.open(f)[0].rect.width
    edit.replace_line(f, 0, ln, "")
    pg = pymupdf.open(f)[0]
    assert "integrală" not in pg.get_text()
    r = pymupdf.Rect(ln["rect"])
    assert pixels(pg, 2, r + (0, 3, 0, -3)).mean(axis=2).min() > 90    # a rămas numai hârtia
    out = str(tmp_path / "o.pdf")
    docs.save_pdf(f, out, rewrite=True)
    assert sum(len(p.get_images()) for p in pymupdf.open(out)) == 1


@needs_models
@pytest.mark.parametrize("kind", ["1bit", "png", "strips", "alpha"])
def test_edit_scan_image_kinds(tmp_path, kind):
    im = scan_image(noise=False)
    d = pymupdf.open()
    pg = d.new_page(width=595, height=842)
    parts = [im.crop((0, y, im.width, y + 200)) for y in range(0, im.height, 200)] if kind == "strips" else [im]
    y = 0
    for part in parts:
        if kind == "1bit":
            part = part.convert("1", dither=0)
        elif kind == "png":
            part = part.convert("RGB")
        elif kind == "alpha":
            part = part.convert("RGBA")
            part.putpixel((0, 0), (255, 255, 255, 0))
        b = io.BytesIO()
        part.save(b, "PNG")
        h = part.height * 842 / im.height
        pg.insert_image((0, y, 595, y + h), stream=b.getvalue(), keep_proportion=False)
        y += h
    f = str(tmp_path / "k.pdf")
    d.save(f)
    ln = _scan_line(f)
    edit.replace_line(f, 0, ln, ln["text"].replace("suma", "datoria"))
    d = pymupdf.open(f)
    assert "achită datoria" in d[0].get_text()
    a = pixels(d[0], 3, pymupdf.Rect(ln["rect"]) + (0, 0, 40, 0))
    assert a.min() < 90 and np.median(a) > 240
    if kind in ("1bit", "png"):
        assert len(d[0].get_images()) == 1 and (kind != "1bit" or d[0].get_images()[0][4] == 1)


@needs_models
def test_edit_keeps_bold_on_mixed_line(tmp_path):
    """Pe un rând cu text normal și aldin, cuvântul nou are grosimea celui înlocuit."""
    im = Image.new("L", (2480, 1200), 248)
    d = ImageDraw.Draw(im)
    for i in range(6):
        x = 250
        for t, name in (("Solicit înscrierea probei promovate în ", "times"), ("sesiunea 2025 ", "timesbd"), ("conform cererii", "times")):
            d.text((x, 150 + 130 * i), t, font=_font(name, 50), fill=30)
            x += d.textlength(t, font=_font(name, 50))
    f = scan_pdf(tmp_path / "m.pdf", [im])
    ln = _scan_line(f, "2025")
    a, b = next((a, b) for t, a, b in ln["words"] if t == "2025")
    r = pymupdf.Rect(ln["rect"][0] + a - 1, ln["rect"][1], ln["rect"][0] + b + 1, ln["rect"][3])

    def ink():
        return (255 - pixels(pymupdf.open(f)[0], 4, r).mean(axis=2)).sum()
    before = ink()
    assert edit.replace_line(f, 0, ln, ln["text"].replace("2025", "2052")) == "scan"
    assert .93 < ink() / before < 1.07


@needs_models
def test_edit_two_places_keeps_the_middle(tmp_path):
    """Două cuvinte schimbate pe același rând: textul dintre ele rămâne cu pixelii lui."""
    im = Image.new("L", (2480, 900), 245)
    d = ImageDraw.Draw(im)
    for i in range(4):
        d.text((250, 150 + 150 * i), "Livrarea include 1234 produse verificate si 5678 ambalaje", font=_font("times", 52), fill=30)
    f = scan_pdf(tmp_path / "d.pdf", [im])
    ln = _scan_line(f, "1234")
    at = {t: (a, b) for t, a, b in ln["words"]}
    r = pymupdf.Rect(ln["rect"][0] + at["produse"][0] - 1, ln["rect"][1] + 1, ln["rect"][0] + at["verificate"][1] + 1, ln["rect"][3] - 1)
    old = pixels(pymupdf.open(f)[0], 4, r)
    edit.replace_line(f, 0, ln, ln["text"].replace("1234", "4321").replace("5678", "8765"))
    now = pixels(pymupdf.open(f)[0], 4, r + (-3, -1, 3, 1))
    assert cv2.matchTemplate(now.astype(np.uint8), old.astype(np.uint8), cv2.TM_CCOEFF_NORMED).max() > .97       # se poate muta puțin, dar literele sunt aceleași
    text = " ".join(x["text"] for x in edit.lines(f, 0))
    assert "4321 produse verificate" in text and "8765 ambalaje" in text


def test_edit_font_missing_letter_elsewhere():
    """„ș” din restul rândului nu scoate din calcul fontul potrivit; ț se compune când lipsește."""
    if (scanedit.FONTS / "GOTHICB.TTF").exists():
        assert scanedit._has("GOTHICB.TTF", "modern") and scanedit._has("GOTHICB.TTF", "ședință")
    plain, dotted = (scanedit._draw(("times.ttf", 1.0, 0), 40, t, 5)[0] for t in ("sat", "saț"))
    assert dotted.sum() > plain.sum()


@needs_models
@pytest.mark.parametrize("angle", [.21, .33])
def test_edit_slanted_text(tmp_path, angle):
    """Cursiv făcut din fontul drept, cum scriu programele de desen: și cuvântul nou iese la fel de înclinat."""
    a = np.full((900, 2480), 246, np.uint8)
    for i in range(4):
        im = Image.new("L", (2480, 900), 0)
        ImageDraw.Draw(im).text((250, 200 + 150 * i), "Ground floor library with modern windows", font=_font("verdana", 46), fill=255, anchor="ls")
        m = cv2.warpAffine(np.asarray(im), np.array([[1, -angle, angle * (200 + 150 * i)], [0, 1, 0]], float), (2480, 900))
        a = np.minimum(a, 246 - (m * .85).astype(np.uint8))
    f = scan_pdf(tmp_path / "i.pdf", [Image.fromarray(a)])
    ln = _scan_line(f, "modern")
    seen, keep = [], scanedit._match
    try:
        scanedit._match = lambda *x, **k: seen.append(keep(*x, **k)) or seen[-1]
        assert edit.replace_line(f, 0, ln, ln["text"].replace("modern", "narrow")) == "scan"
    finally:
        scanedit._match = keep
    file, _, slant = seen[-1][0]
    assert file.startswith("verdana") and (slant and abs(slant - angle) < .05 or file == "verdanai.ttf" and angle < .3), seen[-1]


@needs_models
def test_edit_scan_table(tmp_path):
    """Celule între linii și antet alb pe albastru: toate se citesc, iar cuvântul vechi nu lasă urme."""
    im = Image.new("RGB", (1819, 1144), (247, 244, 236))
    d = ImageDraw.Draw(im)

    def font(n, s):
        return ImageFont.truetype(rf"C:\\Windows\\Fonts\\{n}", int(s * 220 / 72))
    d.rectangle((176, 100, 1476, 170), fill=(40, 60, 90))
    d.text((191, 112), "Produs vandut in magazin", font=font("arialbd.ttf", 12), fill=(245, 245, 245))
    for k, (a, b) in enumerate((("Hartie pentru imprimanta", "350 lei"), ("Cerneala neagra", "125 lei"))):
        d.rectangle((176, 170 + k * 65, 1476, 235 + k * 65), outline=(60, 60, 60), width=3)
        d.text((191, 183 + k * 65), a, font=font("arial.ttf", 11), fill=(40, 40, 40))
        d.text((896, 183 + k * 65), b, font=font("arial.ttf", 11), fill=(40, 40, 40))
    d.line((876, 170, 876, 300), fill=(60, 60, 60), width=3)
    f = scan_pdf(tmp_path / "t.pdf", [im], dpi=220)
    text = " ".join(x["text"] for x in edit.scan_lines(f, 0))
    assert all(w in text for w in ("magazin", "imprimanta", "350", "neagra", "125")), text
    ln = _scan_line(f, "imprimanta")
    edit.replace_line(f, 0, ln, ln["text"].replace("imprimanta", "A4"))
    ln = _scan_line(f, "Produs") if not edit.lines(f, 0) else next(x for x in edit.lines(f, 0) if "Produs" in x["text"])
    edit.replace_line(f, 0, ln, ln["text"].replace("magazin", "depozit"))
    a = pixels(pymupdf.open(f)[0], 220 / 72)
    assert a[185:225, 450:860].min() > 215                     # după „A4” e hârtie curată
    assert (a[110:160, 490:620].max(axis=2) > 200).sum() > 100   # text deschis pe antet


def _full_line(tmp_path, wide, room):
    """Rând într-o celulă de tabel, cu litere îngustate și `room` pixeli liberi până la linia din dreapta."""
    im = Image.new("L", (1654, 500), 255)
    d = ImageDraw.Draw(im)
    f = ImageFont.truetype(r"C:\Windows\Fonts\arial.ttf", 144)
    text = "Imobilul se afla in proprietatea persoanelor fizice cu numerele"
    g = Image.new("L", (int(f.getlength(text)) + 40, 220), 255)
    ImageDraw.Draw(g).text((0, 20), text, font=f, fill=50)
    g = g.resize((int(g.width / 4 * wide), 55), Image.LANCZOS)
    im.paste(g, (120, 100))
    end = 120 + int(f.getlength(text) / 4 * wide)
    d.rectangle((100, 80, end + room, 175), outline=90, width=2)
    d.text((end + room + 25, 105), "Alta", font=ImageFont.truetype(r"C:\Windows\Fonts\arial.ttf", 36), fill=50)
    return scan_pdf(tmp_path / "c.pdf", [im], dpi=200), (end + room) * .36


@needs_models
@pytest.mark.parametrize("wide", [1.0, .85])
@pytest.mark.parametrize("room", [12, 400])
def test_edit_scan_keeps_the_size_of_the_line(tmp_path, wide, room):
    """Un cuvânt adăugat pe un rând plin nu are voie să iasă mai mic decât vecinii lui."""
    f, border = _full_line(tmp_path, wide, room)
    ln = _scan_line(f, "proprietatea")
    before = pixels(pymupdf.open(f)[0], 200 / 72)
    edit.replace_line(f, 0, ln, ln["text"].replace("in proprietatea", "in proprietatea si proprietatea"))
    ln = next(x for x in edit.lines(f, 0) if "si proprietatea" in x["text"])
    a = pixels(pymupdf.open(f)[0], 200 / 72).max(axis=2)
    boxes = []
    for text, x0, x1 in ln["words"]:
        if text == "proprietatea":
            x0, x1 = ((ln["origin"][0] + v) * 200 / 72 for v in (x0, x1))
            ys, xs = np.where(a[95:165, int(x0) - 1:int(x1) + 2] < 140)
            boxes.append((np.ptp(ys), np.ptp(xs)))
    (h1, w1), (h2, w2) = boxes
    assert abs(h1 - h2) <= 2 and abs(w1 - w2) <= .05 * w1, boxes
    assert ln["origin"][0] + ln["words"][-1][2] < border                       # rămâne în celulă
    x = round(border * 200 / 72)
    assert np.abs(a[60:200, x - 1:] - before.max(axis=2)[60:200, x - 1:]).max() < 40    # linia și celula vecină neatinse
    with pytest.raises(ValueError, match="too long"):
        edit.replace_line(f, 0, ln, ln["text"] + " si inca un text care nu are cum sa incapa niciodata in aceasta celula de tabel" * 2)


@needs_models
def test_edit_scan_shared_image_changes_one_page(tmp_path):
    f = scan_pdf(tmp_path / "s.pdf", [scan_image()])
    d = pymupdf.open(f)
    d.fullcopy_page(0)
    d[1].insert_text((10, 10), " ")
    d.saveIncr()
    d.close()
    before = pixels(pymupdf.open(f)[1])
    edit.replace_line(f, 0, _scan_line(f), "Beneficiarul nu mai achită")
    assert np.abs(pixels(pymupdf.open(f)[1]) - before).max() < 3


@pytest.mark.parametrize("crop", [False, True])
@pytest.mark.parametrize("rot", ROT)
def test_redaction_removes_bytes(tmp_path, rot, crop):
    f = text_pdf(tmp_path / "a.pdf", 1, (rot,))
    if crop:
        d = pymupdf.open(f)
        d[0].set_cropbox(pymupdf.Rect(20, 40, 560, 800))
        d.saveIncr()
        d.close()
    ln = next(x for x in edit.lines(f, 0) if "Valoare" in x["text"])
    assert leaked(f)  # martor: detectorul chiar vede textul înainte de redactare
    edit.redact(f, 0, [ln["rect"]])
    out = str(tmp_path / "o.pdf")
    docs.save_pdf(f, out, rewrite=True)
    assert not leaked(out)
    pg = pymupdf.open(out)[0]
    x0, y0, x1, y1 = map(int, ln["rect"])
    assert pixels(pg)[(y0 + y1) // 2, (x0 + x1) // 2].max() < 10
    assert "Pagina numarul 1" in pg.get_text()


def test_redaction_blanks_scan_pixels(tmp_path):
    f = scan_pdf(tmp_path / "s.pdf", [scan_image(noise=False)])
    edit.redact(f, 0, [(60, 60, 400, 90)])
    out = str(tmp_path / "o.pdf")
    docs.save_pdf(f, out, rewrite=True)
    d = pymupdf.open(out)
    pix = pymupdf.Pixmap(d, d[0].get_images()[0][0])
    a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)
    z = a[int(65 * 300 / 72):int(85 * 300 / 72), int(70 * 300 / 72) * pix.n:int(390 * 300 / 72) * pix.n]
    assert z.std() < 3  # în imaginea însăși nu mai există literele


@pytest.mark.parametrize("rot", (0, 270))
def test_textbox(tmp_path, rot):
    f = text_pdf(tmp_path / "a.pdf", 1, (rot,))
    edit.add_text(f, 0, (100, 300, 250, 340), "Aprobat și înregistrat la data ședinței", 12)
    r = [x["rect"] for x in edit.lines(f, 0) if "Aprobat" in x["text"]][0]
    assert abs(r[0] - 100) < 3 and 295 < r[1] < 306 and r[2] <= 255


def test_undo_by_truncation(tmp_path):
    f = text_pdf(tmp_path / "a.pdf", 1)
    n = os.path.getsize(f)
    edit.add_text(f, 0, (50, 300, 300, 330), "temporar")
    with open(f, "r+b") as h:
        h.truncate(n)
    assert "temporar" not in pymupdf.open(f)[0].get_text() and not docs.info(f)["repaired"]


# ---------- pagini, conversii, compresie ----------

def test_page_ops(tmp_path):
    f = text_pdf(tmp_path / "a.pdf", 6)
    assert docs.parse_pages("1-3,6,5-4", 6) == [0, 1, 2, 5, 4, 3]
    for bad in ("0", "9", "x"):
        with pytest.raises(ValueError):
            docs.parse_pages(bad, 6)
    parts = docs.split(f, tmp_path / "p", every=4)
    assert [docs.info(p)["pages"] for p in parts] == [4, 2]
    assert docs.merge(parts, tmp_path / "m.pdf") == 6
    d = pymupdf.open(tmp_path / "m.pdf")
    assert [p.get_text().split("\n")[0] for p in d] == [f"Pagina numarul {i}" for i in range(1, 7)]
    assert len(d.get_toc()) == 2
    docs.select_pages(f, [5, 0, 2])
    assert pymupdf.open(f)[0].get_text().startswith("Pagina numarul 6") and docs.info(f)["pages"] == 3


def test_images_roundtrip(tmp_path):
    scan_image(noise=False, dpi=100).save(tmp_path / "a.jpg", dpi=(100, 100))
    ex = Image.new("RGB", (300, 200), "white")
    ex.paste((255, 0, 0), (0, 0, 300, 40))
    e = ex.getexif()
    e[274] = 6
    ex.save(tmp_path / "exif.jpg", exif=e, quality=95)
    fr = [Image.new("1", (200, 300), 1) for _ in range(3)]
    fr[0].save(tmp_path / "m.tif", save_all=True, append_images=fr[1:], dpi=(100, 100))
    src = [str(tmp_path / n) for n in ("a.jpg", "exif.jpg", "m.tif")]
    assert docs.images_to_pdf(src, tmp_path / "i.pdf", "native") == 5
    d = pymupdf.open(tmp_path / "i.pdf")
    assert d.extract_image(d[0].get_images()[0][0])["ext"] == "jpeg"
    r = d[1].rect
    assert r.height > r.width                       # EXIF 6 = rotit 90° orar
    a = pixels(d[1])
    assert a[a.shape[0] // 2, -5, 1] < 60 and a[a.shape[0] // 2, 5, 1] > 200
    for fmt in ("png", "jpg", "tiff"):
        out = docs.pdf_to_images(tmp_path / "i.pdf", tmp_path / fmt, fmt, 100)
        assert len(out) == 5
        with Image.open(out[0]) as im:
            assert abs(im.width - 827) < 3


def test_compress(tmp_path):
    f = scan_pdf(tmp_path / "s.pdf", [scan_image().convert("RGB")] * 2)
    a, b = docs.compress(f, tmp_path / "c.pdf", "medium")
    assert b < a * 0.6 and docs.info(tmp_path / "c.pdf")["pages"] == 2
    small = text_pdf(tmp_path / "t.pdf", 1)
    for lv in docs.LEVELS:
        a, b = docs.compress(small, tmp_path / "t2.pdf", lv)
        assert b <= a


def test_failed_save_keeps_original(tmp_path):
    f = text_pdf(tmp_path / "a.pdf", 1)
    b = Path(f).read_bytes()
    with pytest.raises(Exception):
        docs.save_pdf(f, f, stamps=[stamps.Stamp(page=99, text="x")])
    assert Path(f).read_bytes() == b and len(list(tmp_path.iterdir())) == 1


# ---------- îmbunătățire imagini ----------

def test_enhance_document_whitens_and_keeps_ocr(tmp_path, jobs):
    f = scan_pdf(tmp_path / "s.pdf", [scan_image()])
    o, e = str(tmp_path / "o.pdf"), str(tmp_path / "e.pdf")
    ocr.ocr_file(jobs, f, o)
    assert enhance.enhance_pdf(o, e) == 1
    a, b = pymupdf.open(o)[0], pymupdf.open(e)[0]
    assert a.get_text() == b.get_text()
    assert np.median(pixels(a)) < 235 and np.median(pixels(b)) > 250


@pytest.mark.skipif(enhance.model_path() is None, reason="lipsește modelul AI")
def test_enhance_ai_tiles_have_no_seams_and_alpha_survives(tmp_path):
    a = np.asarray(scan_image(noise=False, dpi=60).convert("RGB"))[40:340, 40:400]
    whole = enhance.enhance_ai(a, 2, tile=512).astype(int)
    tiled = enhance.enhance_ai(a, 2, tile=128, pad=12).astype(int)
    assert whole.shape == (600, 720, 3) and np.abs(whole - tiled).mean() < 1.0
    assert np.abs(whole[254:258] - tiled[254:258]).max() < 60
    im = Image.fromarray(a).convert("RGBA")
    im.putalpha(128)
    im.save(tmp_path / "a.png")
    assert enhance.enhance_image(tmp_path / "a.png", tmp_path / "b.png", "ai", 2) == (720, 600)
    assert Image.open(tmp_path / "b.png").getpixel((5, 5))[3] == 128


# ---------- printare ----------

def test_page_format():
    f = printing.page_format
    assert f(595.28, 841.89) == "A4 · 210 × 297 mm" and f(1190.55, 841.89) == "A3 landscape · 420 × 297 mm"
    assert f(300, 500) == "106 × 176 mm" and f(612, 792) == "Letter · 216 × 279 mm"


def test_placement_and_preflight():
    r, s = printing.placement(842, 1191, (595, 842), (10, 10, 575, 822), "fit", 100)
    assert r[2] <= 575.01 and r[3] <= 822.01 and r[0] >= 9.99
    r, s = printing.placement(200, 100, (595, 842), (0, 0, 595, 842), "actual", 100)
    assert (r[2], r[3], s) == (200, 100, 1)
    m = printing.preflight([(595, 842), (842, 1191)], [0, 1], "A4", "actual")
    assert len(m) == 2
    assert printing.preflight([(595, 842)], [0], "A4", "fit") == []


PDFPRN = "Microsoft Print to PDF"


@pytest.mark.parametrize("mode", ["fit", "actual"])
def test_print_real_driver(tmp_path, mode):
    if PDFPRN not in printing.list_printers()[0]:
        pytest.skip("fără imprimantă virtuală")
    f = text_pdf(tmp_path / "a.pdf", 2, (0, 90))
    out = str(tmp_path / "print.pdf")
    seen = []
    printing.print_pdf(printing.PrintJob(f, PDFPRN, output=out, scale_mode=mode),
                       lambda *a: seen.append(a[0]))
    import time
    for _ in range(50):
        if os.path.exists(out) and os.path.getsize(out) > 1000:
            break
        time.sleep(0.2)
    d = pymupdf.open(shutil.copy(out, tmp_path / "copy.pdf"))
    assert seen == [0, 1] and d.page_count == 2
    assert d[0].rect.width < d[0].rect.height and d[1].rect.width > d[1].rect.height
    a, b = pixels(pymupdf.open(f)[0]), pixels(d[0])
    ya, yb = np.argwhere(a.min(axis=2) < 128).mean(axis=0), np.argwhere(b.min(axis=2) < 128).mean(axis=0)
    assert np.abs(ya - yb).max() < 4


def _probe(*q):
    got = queue.Queue()
    p = printing.SheetProbe(lambda *a: got.put(a))
    p.ask(q)
    try:
        return got.get(timeout=30)
    finally:
        p.stop()


@pytest.mark.parametrize("mode,scale", [("actual", 100), ("custom", 130), ("fit", 100)])
def test_preview_matches_the_real_print(tmp_path, mode, scale):
    """Previzualizarea și tipărirea reală trebuie să arate aceeași tăiere, la aceeași scară."""
    if PDFPRN not in printing.list_printers()[0]:
        pytest.skip("fără imprimantă virtuală")
    w, h = 420 * printing.MM, 594 * printing.MM
    d = pymupdf.open()
    d.new_page(width=w, height=h).draw_rect((300, 200, 1000, 1300), color=None, fill=(0, 0, 0))
    f, out = str(tmp_path / "a.pdf"), str(tmp_path / "print.pdf")
    d.save(f)
    q, sheet, err = _probe(PDFPRN, "A4", "auto", False, "none", (w, h))
    assert sheet and not err
    sheet, area = sheet
    (x, y, pw, ph), s = printing.placement(w, h, sheet, area, mode, scale)
    *_, box = printing.page_image(f, 0)
    ink = (x + box[0] * pw, y + box[1] * ph, x + box[2] * pw, y + box[3] * ph)
    want = max(ink[0], area[0]), max(ink[1], area[1]), min(ink[2], area[0] + area[2]), min(ink[3], area[1] + area[3])
    cut = printing.outside((ink[0], ink[1], ink[2] - ink[0], ink[3] - ink[1]), area)
    assert any(cut) == (mode != "fit")
    printing.print_pdf(printing.PrintJob(f, PDFPRN, output=out, paper="A4", scale_mode=mode, scale=scale))
    for _ in range(100):
        try:
            pg = pymupdf.open(out)[0]
            break
        except Exception:
            time.sleep(0.1)
    assert abs(pg.rect.width - sheet[0]) < 1.5 and abs(pg.rect.height - sheet[1]) < 1.5
    ys, xs = np.where(pixels(pg, 2).max(axis=2) < 128)
    real = xs.min() / 2, ys.min() / 2, xs.max() / 2 + .5, ys.max() / 2 + .5
    assert max(abs(a - b) for a, b in zip(real, want)) < 2, (real, want)


def test_sheet_probe_errors_and_fallback():
    q, sheet, err = _probe("Imprimanta care nu exista", "A4", "auto", False, "none", (595, 842))
    assert sheet is None and err
    s, a = printing.nominal_sheet("A3", (), (842, 595), "auto")
    assert round(s[0] / printing.MM) == 420 and a == (0, 0, *s)
    assert printing.outside((-10, 5, 100, 100), (0, 0, 80, 200)) == (10, 0, 10, 0)


@pytest.mark.parametrize("paper,mm", [("A3", (297, 420)), ("Business Card 55x 85mm", (55, 85)), ("500x700", (500, 700)),
                                      ("auto", (420, 594))])
def test_print_uses_printer_formats(tmp_path, paper, mm):
    names, _ = printing.list_printers()
    if PDFPRN not in names:
        pytest.skip("lipsește imprimanta PDF")
    if " " in paper and paper not in [f[0] for f in printing.printer_forms(PDFPRN)["forms"]]:
        pytest.skip("driverul nu are formatul")
    d = pymupdf.open()
    d.new_page(width=420 * printing.MM, height=594 * printing.MM).insert_text((900, 1500), "COLT", fontsize=90)
    d.save(tmp_path / "a.pdf")
    out = str(tmp_path / "print.pdf")
    if "x" in paper and " " not in paper:   # driverul acesta nu știe dimensiuni libere: eroare clară, nu Letter pe ascuns
        assert not printing.printer_forms(PDFPRN)["custom"]
        with pytest.raises(RuntimeError, match="custom size"):
            printing.print_pdf(printing.PrintJob(str(tmp_path / "a.pdf"), PDFPRN, output=out, paper=paper))
        return
    printing.print_pdf(printing.PrintJob(str(tmp_path / "a.pdf"), PDFPRN, output=out, paper=paper))
    for _ in range(100):
        try:
            r = pymupdf.open(out)[0].rect
            break
        except Exception:
            time.sleep(0.1)
    assert abs(r.width / printing.MM - mm[0]) < 2 and abs(r.height / printing.MM - mm[1]) < 2, (r, mm)
    # imaginea ocupă aceeași poziție ca în original, nu e decupată sau deplasată
    if paper in ("A3", "auto"):
        a, b = (pymupdf.open(f)[0].get_pixmap(matrix=pymupdf.Matrix(300 / q.width, 300 / q.width), colorspace=pymupdf.csGRAY)
                for f, q in ((tmp_path / "a.pdf", pymupdf.Rect(0, 0, 420 * printing.MM, 1)), (out, r)))
        boxes = []
        for px in (a, b):
            m = np.frombuffer(px.samples, np.uint8).reshape(px.height, px.width) < 128
            ys, xs = np.where(m)
            boxes.append((xs.min(), ys.min(), xs.max(), ys.max()))
        assert max(abs(int(i) - int(j)) for i, j in zip(*boxes)) <= 8, boxes


def test_paper_names_and_custom_sizes():
    forms = [("Rola 914", 914.0, 3000.0), ("ISOA1", 594.0, 841.0)]
    p = printing.paper_mm
    assert p("rola 914", forms) == (914.0, 3000.0) and p("A2") == (420, 594) and p("620 x 1500 mm") == (620, 1500)
    assert p("nimic") is None and p("2x3") is None
    assert printing.best_form((841 * printing.MM, 594 * printing.MM), forms, "x") == "ISOA1"
    assert printing.best_form((100, 100), forms, "x") == "x"


def test_pdf_association_registry():
    import winreg
    from leetpdf.core import winassoc as w
    w_root, w.ROOT = w.ROOT, "Software\\LeetPDF-test\\"
    try:
        other = w.ROOT + r"Software\Classes\.pdf\OpenWithProgids"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, other) as k:
            winreg.SetValueEx(k, "Alt.Program", 0, winreg.REG_SZ, "")
        assert w.register(r"C:\A b\LeetPDF.exe") and not w.register(r"C:\A b\LeetPDF.exe")
        assert w._read(r"Software\Classes\LeetPDF.Document\shell\open\command") == '"C:\\A b\\LeetPDF.exe" "%1"'
        caps = w._read(r"Software\RegisteredApplications", "LeetPDF")
        assert w._read(caps + r"\FileAssociations", ".pdf") == "LeetPDF.Document"
        assert w.register(r"D:\Mutat\LeetPDF.exe") and not w.is_default()
        for sub in ("UserChoice", r"UserChoiceLatest\ProgId"):
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, w.ROOT + w.CHOICE + "\\" + sub) as k:
                winreg.SetValueEx(k, "ProgId", 0, winreg.REG_SZ, "LeetPDF.Document")
            assert w.is_default()
        w.unregister()
        assert w._read(r"Software\Classes\.pdf\OpenWithProgids", "Alt.Program") == ""
        assert w._read(r"Software\Classes\.pdf\OpenWithProgids", "LeetPDF.Document") is None
        assert w._read(r"Software\Classes\LeetPDF.Document") is None
    finally:
        w.ROOT = ""
        w._drop(r"Software\LeetPDF-test")
        w.ROOT = w_root


def test_settings_from_the_old_name_are_kept(tmp_path, monkeypatch):
    monkeypatch.delenv("LEETPDF_HOME", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    old = tmp_path / "PdfRapid"
    (old / "stamps").mkdir(parents=True)
    (old / "stamps" / "a.png").write_bytes(b"x")
    import json
    (old / "stampile.json").write_text(json.dumps({"S": {"image": str(old / "stamps" / "a.png")}}), "utf-8")
    assert Path(paths.load_json("stampile.json", {})["S"]["image"]) == tmp_path / "LeetPDF" / "stamps" / "a.png"
    assert (tmp_path / "LeetPDF" / "stamps" / "a.png").exists()


def test_print_stall_is_killed(tmp_path):
    f = text_pdf(tmp_path / "a.pdf", 1)
    with pytest.raises(printing.PrintStalled):
        printing.print_pdf(printing.PrintJob(f, PDFPRN), stall=0.0)


def test_raster_fallback(tmp_path):
    f = text_pdf(tmp_path / "a.pdf", 2, (0, 90))
    docs.rasterize(f, tmp_path / "r.pdf", 100)
    d = pymupdf.open(tmp_path / "r.pdf")
    assert d.page_count == 2 and d[1].rect.width > d[1].rect.height and not d[0].get_text().strip()


def test_prune_cache_survives_vanishing_files(tmp_path, monkeypatch):
    from pathlib import Path
    from leetpdf.core import paths
    monkeypatch.setenv("LEETPDF_HOME", str(tmp_path))
    for name in ("a", "b"):
        d = paths.sub("cache") / name
        d.mkdir()
        (d / "1.z").write_bytes(b"x" * 100)
        (d / "gone.tmp").write_bytes(b"x")
    real = Path.stat

    def stat(self, **kw):
        if self.name == "gone.tmp":
            raise FileNotFoundError(self)
        return real(self, **kw)
    monkeypatch.setattr(Path, "stat", stat)
    paths.prune_cache(150)
    assert len(list((tmp_path / "cache").iterdir())) == 1


def test_damaged_cache_tile_is_rendered_again(tmp_path, pool):
    from leetpdf.core.render import doc_key
    from leetpdf.core import paths
    doc = pymupdf.open()
    doc.new_page(width=100, height=100)
    f = tmp_path / "c.pdf"
    doc.save(f)
    folder = paths.sub("cache") / doc_key(str(f))
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "0_10000_0_0.z").write_bytes(b"\x01\0\0\0\x01\0\0\0stricat")
    p, q = pool
    p.set_doc(str(f))
    p.request([Tile(0, 1.0, 0, 0, 100, 100)])
    _, _, w, h, data, err = q.get(timeout=20)
    assert err is None and (w, h, len(data)) == (100, 100, 30000)

def test_remove_data_keeps_files_that_are_not_ours(tmp_path, monkeypatch):
    from leetpdf.core import paths
    monkeypatch.setenv("LEETPDF_HOME", str(tmp_path / "h"))
    paths.save_json("setari.json", {"tema": "dark"})
    (paths.sub("cache") / "x").mkdir()
    (paths.sub("stamps") / "a.png").write_bytes(b"x")
    mine = tmp_path / "h" / "al_meu.txt"
    mine.write_text("x")
    assert not paths.remove_data() and [p.name for p in (tmp_path / "h").iterdir()] == ["al_meu.txt"]
    mine.unlink()
    assert paths.remove_data() and not (tmp_path / "h").exists()
