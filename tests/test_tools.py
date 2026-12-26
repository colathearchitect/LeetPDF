"""Uneltele adăugate după comparația cu PDF24 și funcțiile proprii LeetPDF."""
import winreg
import zipfile
from pathlib import Path

import numpy as np
import pymupdf
import pytest

from conftest import RO, pixels, raw_streams, scan_image, scan_pdf, text_pdf
from leetpdf.core import docs, smart, tools
from leetpdf.core.printing import MM

ROT = (0, 90, 180, 270)


def words(path, i=0):
    d = pymupdf.open(path)
    return " ".join(d[i].get_text().split())


def dark(page, z=1.0):
    """Dreptunghiul (în fracțiuni) care cuprinde tot ce e închis la culoare."""
    a = pixels(page, z).min(axis=2)
    ys, xs = np.where(a < 140)
    return xs.min() / a.shape[1], ys.min() / a.shape[0], xs.max() / a.shape[1], ys.max() / a.shape[0]


# ---------- cu undo ----------

def test_header_footer_on_all_rotations(tmp_path):
    f = text_pdf(tmp_path / "a.pdf", 4, ROT)
    tools.header_footer(f, "Țeavă", "{page} / {pages}", "right", start=5)
    d = pymupdf.open(f)
    for i, p in enumerate(d):
        for text, top in (("Țeavă", True), (f"{i + 5} / 8", False)):
            r = p.search_for(text)[0] * p.rotation_matrix
            assert r.x1 > p.rect.width * .8 and (r.y1 < 60 if top else r.y0 > p.rect.height - 60), (i, text, r)
    with pytest.raises(ValueError):
        tools.header_footer(f, "", " ")


def test_watermark(tmp_path):
    f = text_pdf(tmp_path / "a.pdf", 4, ROT)
    before = [pixels(p) for p in pymupdf.open(f)]
    tools.watermark(f, "CONFIDENȚIAL", 30)
    for p, b in zip(pymupdf.open(f), before):
        diff = np.abs(pixels(p) - b).max(axis=2) > 20
        ys, xs = np.where(diff)
        h, w = diff.shape
        assert abs(xs.mean() / w - .5) < .05 and abs(ys.mean() / h - .5) < .05
        # urcă spre dreapta, oricum ar fi rotită pagina
        assert np.corrcoef(xs, ys)[0, 1] < -.7
        assert pixels(p)[diff].min() > 100 or b[diff].min() < 100   # translucid


@pytest.mark.parametrize("rot", ROT)
def test_crop(tmp_path, rot):
    f = text_pdf(tmp_path / "a.pdf", 1, (rot,))
    p = pymupdf.open(f)[0]
    w, h, full = p.rect.width, p.rect.height, pixels(p, 2)
    tools.crop(f, False, 10, 20, 0, 5)
    p = pymupdf.open(f)[0]
    assert abs(p.rect.width - (w - 10 * MM)) < 1 and abs(p.rect.height - (h - 25 * MM)) < 1
    a = pixels(p, 2)
    x, y = round(20 * MM), round(40 * MM)
    b = full[y:y + a.shape[0], x:x + a.shape[1]]
    n, m = min(a.shape[0], b.shape[0]), min(a.shape[1], b.shape[1])
    assert np.abs(a[:n, :m] - b[:n, :m]).mean() < 1.5
    # automat: rămâne tot textul, cu margine mică; a doua oară nu mai e nimic de tăiat
    assert tools.crop(f, True)
    p = pymupdf.open(f)[0]
    assert "Pagina numarul 1" in p.get_text() and p.rect.width * p.rect.height < w * h / 4
    assert not tools.crop(f, True)
    with pytest.raises(ValueError):
        tools.crop(f, False, 500)


@pytest.mark.parametrize("rot", ROT)
def test_highlight_and_note(tmp_path, rot):
    f = text_pdf(tmp_path / "a.pdf", 1, (rot,))
    p = pymupdf.open(f)[0]
    area = tuple(p.search_for("Valoare totala")[0] * p.rotation_matrix)
    tools.highlight(f, 0, area)
    tools.note(f, 0, (300, 300, 320, 320), "verifică suma")
    p = pymupdf.open(f)[0]
    a = pixels(p, 2, pymupdf.Rect(area))
    assert ((a[..., 0] > 200) & (a[..., 2] < 120)).mean() > .3
    kinds = {x.type[1]: x for x in p.annots()}
    assert kinds["Text"].info["content"] == "verifică suma" and "Highlight" in kinds
    tools.flatten(f)
    p = pymupdf.open(f)[0]
    assert not list(p.annots())
    a = pixels(p, 2, pymupdf.Rect(area))
    assert ((a[..., 0] > 200) & (a[..., 2] < 120)).mean() > .3


def form_pdf(path):
    d = pymupdf.open()
    p = d.new_page()
    for name, kind, y in (("nume", pymupdf.PDF_WIDGET_TYPE_TEXT, 60), ("acord", pymupdf.PDF_WIDGET_TYPE_CHECKBOX, 100),
                          ("oras", pymupdf.PDF_WIDGET_TYPE_COMBOBOX, 140)):
        w = pymupdf.Widget()
        w.field_name, w.field_type, w.rect = name, kind, pymupdf.Rect(60, y, 80 if name == "acord" else 260, y + 20)
        if name == "oras":
            w.choice_values = ["Cluj", "Iasi"]
        p.add_widget(w)
    d.save(path)
    return str(path)


def test_form_fields(tmp_path):
    f = form_pdf(tmp_path / "f.pdf")
    got = {x["name"]: x for x in tools.get_fields(f)}
    assert got["nume"]["kind"] == "text" and got["acord"]["value"] is False and got["oras"]["options"] == ["Cluj", "Iasi"]
    tools.fill_fields(f, {"nume": "Ion Pop", "acord": True, "oras": "Iasi"})
    got = {x["name"]: x["value"] for x in tools.get_fields(f)}
    assert got == {"nume": "Ion Pop", "acord": True, "oras": "Iasi"}
    tools.flatten(f)
    assert not tools.get_fields(f) and "Ion Pop" in words(f)


def test_info_and_bookmarks(tmp_path):
    f = text_pdf(tmp_path / "a.pdf", 4)
    tools.set_info(f, "Titlu ș", "Autor")
    assert tools.get_info(f)["title"] == "Titlu ș"
    text = "Capitol 1 | 1\n  Partea a | b | 2\nCapitol 2 | 4"
    tools.set_bookmarks(f, text)
    assert tools.get_bookmarks(f) == text
    assert pymupdf.open(f).get_toc() == [[1, "Capitol 1", 1], [2, "Partea a | b", 2], [1, "Capitol 2", 4]]
    for bad in ("fara pagina", "x | 9"):
        with pytest.raises(ValueError):
            tools.set_bookmarks(f, bad)
    assert tools.get_bookmarks(f) == text


def test_blank_pages(tmp_path):
    from PIL import Image
    white = Image.fromarray(np.full((3507, 2480), 255, np.uint8))
    a = np.full((3507, 2480), 245.) * np.linspace(.8, 1, 2480)[None]
    rng = np.random.default_rng(2)
    a += rng.normal(0, 4, a.shape)
    a[rng.integers(0, 3507, 800), rng.integers(0, 2480, 800)] = 0
    dusty = Image.fromarray(a.clip(0, 255).astype(np.uint8))
    few = white.copy()
    from PIL import ImageDraw, ImageFont
    ImageDraw.Draw(few).text((1000, 1500), "Da.", font=ImageFont.truetype("times.ttf", 50), fill=30)
    f = scan_pdf(tmp_path / "s.pdf", [scan_image(), white, dusty, few])
    assert tools.blank_pages(f) == [1, 2]


# ---------- așezare ----------

@pytest.mark.parametrize("n", [2, 4, 9])
def test_nup(tmp_path, n):
    f = text_pdf(tmp_path / "a.pdf", 10, ROT)
    assert tools.nup(f, tmp_path / "n.pdf", n) == -(-10 // n)
    d = pymupdf.open(tmp_path / "n.pdf")
    t = " ".join(" ".join(p.get_text().split()) for p in d)
    assert all(f"numarul {i}" in t for i in range(1, 11))
    assert sorted((round(d[0].rect.width), round(d[0].rect.height))) == [595, 842]
    a, b = (d[0].search_for(f"numarul {i}")[0] for i in (1, 2))
    assert b.x0 > a.x0 + 50 or b.y0 > a.y0 + 50


def test_booklet(tmp_path):
    f = text_pdf(tmp_path / "a.pdf", 6)
    assert tools.booklet(f, tmp_path / "b.pdf") == 4
    d = pymupdf.open(tmp_path / "b.pdf")
    got = []
    for p in d:
        half = p.rect.width / 2
        side = [None, None]
        for i in range(1, 7):
            for r in p.search_for(f"numarul {i}"):
                side[r.x0 > half] = i
        got.append(side)
    assert got == [[None, 1], [2, None], [6, 3], [4, 5]]


@pytest.mark.parametrize("rot", (0, 90))
def test_poster_reassembles(tmp_path, rot):
    f = text_pdf(tmp_path / "a.pdf", 1, (rot,))
    n = tools.poster(f, tmp_path / "p.pdf", "A4", 200, 10)
    src, d = pymupdf.open(f)[0], pymupdf.open(tmp_path / "p.pdf")
    assert n == d.page_count and 4 <= n <= 9
    full = pixels(src, 2)
    out = np.full(full.shape, 255)
    m, lap = 8 * MM, 10 * MM
    W, H = d[0].rect.width - 2 * m, d[0].rect.height - 2 * m
    cols = max(int(p.get_text().split("column")[1].split()[2]) for p in d)
    for k, p in enumerate(d):
        x, y = round(k % cols * (W - lap)), round(k // cols * (H - lap))
        a = pixels(p, 1, pymupdf.Rect(m, m, m + W, m + H))
        h, w = min(a.shape[0], out.shape[0] - y), min(a.shape[1], out.shape[1] - x)
        out[y:y + h, x:x + w] = np.minimum(out[y:y + h, x:x + w], a[:h, :w])
    import cv2
    blur = [cv2.blur(v.astype(np.uint8), (9, 9)).astype(int) for v in (full, out)]
    assert np.abs(blur[0] - blur[1]).max() < 60
    with pytest.raises(ValueError):
        tools.poster(f, tmp_path / "q.pdf", "A6", 2000)


def test_halve_and_resize(tmp_path):
    f = text_pdf(tmp_path / "a.pdf", 2, (0, 90), (842, 595))
    assert tools.halve(f, tmp_path / "h.pdf") == 3
    d = pymupdf.open(tmp_path / "h.pdf")
    assert [round(p.rect.width) for p in d] == [421, 421, 595]
    assert "numarul 1" in d[0].get_text() and "numarul 2" in d[2].get_text()
    tools.resize(f, tmp_path / "r.pdf", "A3")
    assert [(round(p.rect.width), round(p.rect.height)) for p in pymupdf.open(tmp_path / "r.pdf")] == [(1191, 842), (842, 1191)]


@pytest.mark.parametrize("under", (True, False))
def test_overlay(tmp_path, under):
    f, a = text_pdf(tmp_path / "a.pdf", 4, ROT), pymupdf.open()
    for color in ((1, 0, 0), (0, 0, 1)):
        p = a.new_page()
        p.draw_rect((0, 0, 595, 60), fill=color, color=None)
    a.save(tmp_path / "antet.pdf")
    tools.overlay(f, tmp_path / "o.pdf", tmp_path / "antet.pdf", under)
    for i, p in enumerate(pymupdf.open(tmp_path / "o.pdf")):
        px = pixels(p)
        want = [255, 0, 0] if i == 0 else [0, 0, 255]
        assert px[10, px.shape[1] // 2].tolist() == want and (px[-10:] > 250).all(), i
        assert f"numarul {i + 1}" in p.get_text()


# ---------- culori și protecție ----------

def test_recolor(tmp_path):
    d = pymupdf.open()
    for rot in (0, 90):
        p = d.new_page()
        p.draw_rect((100, 100, 200, 200), fill=(1, 0, 0), color=None)
        p.insert_text((100, 300), "text", fontsize=40)
        p.set_rotation(rot)
    d.save(tmp_path / "c.pdf")
    src = [pixels(p) for p in d]
    tools.recolor(tmp_path / "c.pdf", tmp_path / "g.pdf", "gray")
    tools.recolor(tmp_path / "c.pdf", tmp_path / "i.pdf", "invert")
    tools.recolor(tmp_path / "c.pdf", tmp_path / "k.pdf", "cmyk")
    for i in range(2):
        g = pixels(pymupdf.open(tmp_path / "g.pdf")[i])
        assert (g.max(axis=2) - g.min(axis=2)).max() <= 2 and g.min() < 60
        assert np.abs(pixels(pymupdf.open(tmp_path / "i.pdf")[i]) - (255 - src[i])).mean() < 2
        assert "text" in words(tmp_path / "i.pdf", i)
    assert b" k" in pymupdf.open(tmp_path / "k.pdf")[0].read_contents()


def test_protect(tmp_path):
    f, p = text_pdf(tmp_path / "a.pdf", 2), tmp_path / "p.pdf"
    tools.protect(f, p, "secret", copying=False)
    with pytest.raises(docs.NeedPassword):
        docs.open_doc(p)
    d = docs.open_doc(p, "secret")
    assert "AES" in d.metadata["encryption"] and not d.permissions & pymupdf.PDF_PERM_COPY and d.permissions & pymupdf.PDF_PERM_PRINT


def test_no_tool_removes_protection(tmp_path):
    """LeetPDF nu deblochează PDF-uri, nici indirect."""
    f, p, o = text_pdf(tmp_path / "a.pdf", 2), tmp_path / "p.pdf", tmp_path / "o.pdf"
    open_all = tmp_path / "limited.pdf"      # se deschide fără parolă, dar autorul a pus restricții
    pymupdf.open(f).save(open_all, encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="autor", permissions=pymupdf.PDF_PERM_PRINT)
    tools.protect(f, p, "secret", copying=False)
    for src, pw in ((p, "secret"), (open_all, None)):
        for fn, *a in ((docs.extract, [0, 1]), (docs.rasterize,), (tools.nup,), (tools.booklet,), (tools.poster,), (tools.halve,),
                       (tools.resize,), (tools.to_word,), (tools.protect, "alta")):
            with pytest.raises(ValueError):
                fn(src, o, *a, password=pw)
        for fn in (tools.export_text, tools.tables_to_excel, docs.pdf_to_images, tools.extract_images):
            with pytest.raises(ValueError):
                fn(src, tmp_path / "x.txt", password=pw)
        for fn, *a in ((docs.compress,), (tools.recolor,), (smart.clean_copy, ["Comment"]), (docs.save_pdf,)):
            fn(src, o, *a, password=pw)
            assert docs.open_doc(o, pw).metadata["encryption"], fn
        for c in smart.traceable(src, tmp_path / Path(src).stem, ["Ion"], password=pw):
            assert docs.open_doc(c, pw).metadata["encryption"]
    with pytest.raises(ValueError):
        docs.merge([open_all], o)
    with pytest.raises(ValueError):
        smart.nest([open_all], o)
    # cu dreptul de copiere, exportul merge
    tools.protect(f, p, "secret")
    tools.export_text(p, tmp_path / "ok.txt", "secret")


# ---------- extragere și conversii ----------

def test_extract_images_and_text(tmp_path):
    f = scan_pdf(tmp_path / "s.pdf", [scan_image(), scan_image(1)])
    out = tools.extract_images(f, tmp_path / "img")
    assert len(out) == 2 and all(x.endswith(".jpeg") for x in out)
    with pytest.raises(ValueError):
        tools.export_text(f, tmp_path / "s.txt")
    t = text_pdf(tmp_path / "a.pdf", 2)
    for ext in ("txt", "html", "md"):
        tools.export_text(t, tmp_path / f"a.{ext}")
        assert "Pagina numarul 2" in (tmp_path / f"a.{ext}").read_text("utf-8")


def test_tables_to_excel(tmp_path):
    import openpyxl
    d = pymupdf.open()
    p = d.new_page()
    rows = [["Produs", "Cant", "Pret"], ["Hartie", "12", "1.234,50"], ["=1+1", "0071", "3.5"]]
    for r in range(4):
        p.draw_line((60, 60 + r * 25), (360, 60 + r * 25))
    for c in range(4):
        p.draw_line((60 + c * 100, 60), (60 + c * 100, 135))
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            p.insert_text((66 + c * 100, 77 + r * 25), v)
    d.save(tmp_path / "t.pdf")
    assert tools.tables_to_excel(tmp_path / "t.pdf", tmp_path / "t.xlsx") == 1
    ws = openpyxl.load_workbook(tmp_path / "t.xlsx").worksheets[0]
    assert [[c.value for c in r] for r in ws.rows] == [["Produs", "Cant", "Pret"], ["Hartie", 12, 1234.5], ["=1+1", "0071", 3.5]]
    assert ws["A3"].data_type == "s"


def test_light_formats_to_pdf(tmp_path):
    (tmp_path / "a.txt").write_text("Prima linie ș ț ă\n\nA doua < 5\n" + "rand\n" * 120, "cp1250", errors="replace")
    (tmp_path / "b.md").write_text("# Titlu mare\n\n- unu\n- doi\n\nUn **cuvant** aici", "utf-8")
    (tmp_path / "c.html").write_text("<h1>Salut</h1><script>x</script><p>Corp <img src='http://x.invalid/a.png'></p>", "utf-8")
    n = tools.to_pdf([tmp_path / x for x in ("a.txt", "b.md", "c.html")], tmp_path / "o.pdf")
    d = pymupdf.open(tmp_path / "o.pdf")
    t = " ".join(" ".join(p.get_text().split()) for p in d)
    assert n == d.page_count >= 4 and "A doua < 5" in t and "Titlu mare" in t and "Un cuvant aici" in t and "Corp" in t
    with pytest.raises(ValueError):
        tools.to_pdf([tmp_path / "x.zip"], tmp_path / "z.pdf")


def _has(app):
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, app + ".Application"))
        return True
    except OSError:
        return False


def test_to_word(tmp_path):
    import docx
    tools.to_word(text_pdf(tmp_path / "a.pdf", 2), tmp_path / "a.docx")
    t = " ".join(p.text for p in docx.Document(tmp_path / "a.docx").paragraphs)
    assert "Pagina numarul 2" in t and "Valoare totala: 1500 lei" in t
    with pytest.raises(ValueError):
        tools.to_word(scan_pdf(tmp_path / "s.pdf", [scan_image()]), tmp_path / "s.docx")


@pytest.mark.skipif(not _has("Word"), reason="Word nu este instalat")
def test_word_to_pdf(tmp_path):
    f = text_pdf(tmp_path / "a.pdf", 1)
    tools.to_word(f, tmp_path / "a.docx")
    xml = zipfile.ZipFile(tmp_path / "a.docx").read("word/document.xml").decode("utf-8")
    assert "Valoare" in xml
    tools.to_pdf([tmp_path / "a.docx"], tmp_path / "b.pdf")
    assert "Valoare totala" in words(tmp_path / "b.pdf")


@pytest.mark.skipif(not _has("Excel"), reason="Excel nu este instalat")
def test_excel_to_pdf(tmp_path):
    import openpyxl
    wb = openpyxl.Workbook()
    wb.active["A1"] = "Total general"
    wb.save(tmp_path / "a.xlsx")
    tools.to_pdf([tmp_path / "a.xlsx"], tmp_path / "a.pdf")
    assert "Total general" in words(tmp_path / "a.pdf")


def test_qr(tmp_path):
    import cv2
    im = cv2.imread(tools.qr_stamp("https://exemplu.ro/ș?a=1"), 0)
    assert cv2.QRCodeDetector().detectAndDecode(im)[0] == "https://exemplu.ro/ș?a=1"


def test_search_folder(tmp_path):
    (tmp_path / "sub").mkdir()
    text_pdf(tmp_path / "sub" / "a.pdf", 3)
    (tmp_path / "rupt.pdf").write_bytes(b"%PDF-1.4 nimic")
    r = tools.search_folder(tmp_path, "NUMARUL 2")
    assert len(r) == 1 and r[0][1] == 1 and "Pagina numarul 2" in r[0][2]


def test_compare(tmp_path):
    a = text_pdf(tmp_path / "a.pdf", 4)
    d = pymupdf.open(a)
    d[1].insert_text((72, 400), "clauza noua", fontsize=12)
    d.new_page(2).insert_text((72, 100), "Anexa complet diferita, introdusa ulterior", fontsize=14)
    d.save(tmp_path / "b.pdf")
    r = tools.compare(a, tmp_path / "b.pdf", tmp_path / "c.pdf")
    assert r == {"changed": [(2, 2)], "added": [3], "removed": [], "same": 3}
    out = pymupdf.open(tmp_path / "c.pdf")
    assert out.page_count == 2
    # chenarul este în jurul clauzei, nu pe tot textul
    boxes = [x["rect"] for x in out[0].get_drawings() if x["color"] and x["color"][0] > .9]
    assert boxes and all(380 < b.y0 - 28 < 410 for b in boxes)
    same = tools.compare(a, a, tmp_path / "none.pdf")
    assert same["same"] == 4 and not (tmp_path / "none.pdf").exists()


# ---------- funcții proprii ----------

def test_pack_never_overlaps():
    rng = np.random.default_rng(3)
    for _ in range(60):
        sizes = [tuple(rng.uniform(100, 900, 2)) for _ in range(rng.integers(1, 25))]
        spots, length = smart.pack(sizes, 914, 5)
        rects = []
        for i, x, y, rot in spots:
            w, h = sizes[i][::-1] if rot else sizes[i]
            assert x >= 0 and x + w <= 914.001 and y >= 0 and y + h <= length + .001
            rects.append(pymupdf.Rect(x, y, x + w, y + h))
        assert sorted(s[0] for s in spots) == list(range(len(sizes)))
        for a in range(len(rects)):
            for b in range(a):
                assert (rects[a] & rects[b]).is_empty or abs(rects[a] & rects[b]) < 1e-3


def test_nest(tmp_path):
    a3 = text_pdf(tmp_path / "a3.pdf", 4, ROT, (297 * MM, 420 * MM))
    a1 = text_pdf(tmp_path / "a1.pdf", 1, size=(594 * MM, 841 * MM))
    r = smart.nest([a3, a1], tmp_path / "n.pdf", 914, 5)
    p = pymupdf.open(tmp_path / "n.pdf")[0]
    assert r["pages"] == 5 and r["length"] < r["alone"] and abs(p.rect.width / MM - 914) < .5
    assert abs(p.rect.height / MM / 1000 - r["length"]) < .001
    assert len(p.search_for("Pagina numarul")) == 5
    # scara rămâne 1:1
    size = {round(s["size"], 1) for b in p.get_text("dict")["blocks"] for ln in b.get("lines", ()) for s in ln["spans"]}
    assert size == {14.0, 11.0}
    with pytest.raises(ValueError):
        smart.nest([a1], tmp_path / "x.pdf", 420)


def test_estimate(tmp_path):
    d = pymupdf.open(text_pdf(tmp_path / "a.pdf", 3, (0, 90)))
    d[2].draw_rect((0, 0, 595, 421), fill=(1, 0, 0), color=None)
    d.save(tmp_path / "b.pdf")
    r = smart.estimate(tmp_path / "b.pdf", 10, 40)
    assert [(x["format"].split()[0], x["color"], x["pages"]) for x in r["rows"]] == [("A4", False, 2), ("A4", True, 1)]
    assert abs(r["m2"] - 3 * .0624) < .001 and abs(r["cost"] - (.1248 * 10 + .0624 * 40)) < .03
    assert .3 < r["rows"][1]["ink"] < .36
    smart.estimate_csv(r, tmp_path / "e.csv")
    assert "A4" in (tmp_path / "e.csv").read_text("utf-8-sig")


def test_checksums():
    assert smart.valid_iban("RO49 AAAA 1B31 0075 9384 0000") and not smart.valid_iban("RO48AAAA1B31007593840000")
    assert smart.valid_card("4111 1111 1111 1111") and not smart.valid_card("4111 1111 1111 1112")
    good = [s for s in ("186010112345" + str(k) for k in range(10)) if smart.valid_cnp(s)]
    assert len(good) == 1


@pytest.mark.parametrize("rot", ROT)
def test_privacy_and_clean_copy(tmp_path, rot):
    cnp = next(s for s in ("186010112345" + str(k) for k in range(10)) if smart.valid_cnp(s))
    d = pymupdf.open()
    p = d.new_page()
    p.insert_text((72, 100), f"Subsemnatul Ion, CNP {cnp}, domiciliat")
    p.insert_text((72, 130), "IBAN RO49 AAAA 1B31 0075 9384 0000 BANCA")
    p.insert_text((72, 160), "Nr. comanda 1234567890123 ramane")
    p.insert_text((72, 190), "Pret secret")
    p.draw_rect((70, 178, 200, 195), fill=(0, 0, 0), color=None)
    p.draw_rect((70, 240, 200, 260), fill=(.9, .9, .9), color=None)
    p.insert_text((72, 255), "peste fundal")
    p.add_text_annot((300, 300), "nota interna")
    d.embfile_add("anexa.txt", b"continut ascuns")
    d.set_metadata({"author": "Ion Autorul"})
    p.set_rotation(rot)
    f, out = tmp_path / "a.pdf", tmp_path / "c.pdf"
    d.save(f)
    got = {(x["kind"], x["text"]) for x in smart.privacy(f)}
    assert {("Personal ID (CNP)", cnp), ("IBAN", "RO49 AAAA 1B31 0075 9384 0000"), ("Text under a box", "Pret secret"),
            ("Comment", "nota interna"), ("Attached file", "anexa.txt"), ("Document info", "Author: Ion Autorul")} == got
    smart.clean_copy(f, out, {k for k, _ in got})
    assert smart.privacy(out) == []
    raw = raw_streams(out)
    for s in (cnp, "0075", "secret", "nota interna", "continut ascuns", "Autorul"):
        assert s.encode() not in raw, s
    t = words(out)
    for s in ("Subsemnatul Ion, CNP", "domiciliat", "BANCA", "1234567890123 ramane", "peste fundal"):
        assert s in t, s


def test_smart_split(tmp_path):
    d = pymupdf.open()
    for t in (["Factura fiscală", "Seria AB nr. 1024 din 05.03.2026"], ["continuare produse"], ["CONTRACT de prestări", "nr. 77/2026 din 1.2.2026"],
              ["Anexa la contract"], [], ["altceva fara titlu"]):
        p = d.new_page()
        for k, line in enumerate(t):
            p.insert_text((72, 80 + 20 * k), line, fontname="f0", fontfile=r"C:\Windows\Fonts\arial.ttf")
    d.save(tmp_path / "teanc.pdf")
    out = [Path(x) for x in smart.smart_split(tmp_path / "teanc.pdf", tmp_path / "out")]
    assert [pymupdf.open(x).page_count for x in out] == [2, 2, 1]
    assert out[0].stem == "Factura AB 1024 2026-03-05", [x.name for x in out]
    assert out[1].stem == "Contract 77-2026 2026-02-01" and "part" in out[2].stem
    with pytest.raises(ValueError):
        smart.smart_split(text_pdf(tmp_path / "a.pdf"), tmp_path / "x")


def test_traceable(tmp_path):
    f = text_pdf(tmp_path / "a.pdf", 2)
    a, b = smart.traceable(f, tmp_path / "copii", ["Ion Pop", " ", "Firmă {X}"])
    assert smart.identify(a)["who"] == "Ion Pop" and smart.identify(b)["who"] == "Firmă {X}" and smart.identify(b)["intact"]
    assert smart.identify(f) is None
    # după rescriere în alt program codul rămâne, dar se vede că fișierul nu mai e cel trimis
    d = pymupdf.open(a)
    d.save(tmp_path / "r.pdf", garbage=4, clean=True)
    r = smart.identify(tmp_path / "r.pdf")
    assert r["who"] == "Ion Pop" and not r["intact"]
    # doar o pagină extrasă
    docs.extract(b, tmp_path / "e.pdf", [1])
    assert smart.identify(tmp_path / "e.pdf")["who"] == "Firmă {X}"
    with pytest.raises(ValueError):
        smart.traceable(f, tmp_path / "copii", ["Ion Pop"])


def test_ro_constant():
    assert smart.describe(RO[0]) == "Contract 1234 2024-03-15"
