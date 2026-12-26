import os
import subprocess
import sys
import time

import pymupdf
import pytest
from conftest import scan_image, scan_pdf, text_pdf
from PIL import Image

from leetpdf.core import paths

EXE = os.environ.get("LEETPDF_CLI")


def cli(*args, ok=True):
    cmd = [EXE] if EXE else [sys.executable, "-m", "leetpdf.cli"]
    r = subprocess.run([*cmd, *map(str, args)], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert (r.returncode == 0) == ok, r.stdout + r.stderr
    return r.stdout + r.stderr


def test_folder_stamp_numbers_continue(tmp_path):
    src, out = tmp_path / "in", tmp_path / "out"
    (src / "sub").mkdir(parents=True)
    text_pdf(src / "a.pdf", 2)
    text_pdf(src / "sub" / "b.pdf", 1)
    Image.new("RGB", (100, 50), "red").save(tmp_path / "s.png")
    cli("stamp", src, out, "--image", tmp_path / "s.png", "--text", "Nr {n:03}", "--x", 100, "--y", 200, "--w", 40, "--h", 20, "--start", 5)
    assert "Nr 006" in pymupdf.open(out / "a.pdf")[1].get_text()
    pg = pymupdf.open(out / "sub" / "b.pdf")[0]
    r = pg.search_for("Nr 007")[0]
    assert 100 < r.x0 / 72 * 25.4 < 140 and 200 < r.y0 / 72 * 25.4 < 220


def test_batch_continues_after_bad_file(tmp_path):
    src, out = tmp_path / "in", tmp_path / "out"
    src.mkdir()
    (src / "a_rau.pdf").write_bytes(b"xx")
    text_pdf(src / "b.pdf", 1)
    msg = cli("compress", src, out, ok=False)
    assert "a_rau.pdf: ERROR" in msg and (out / "b.pdf").exists() and not (out / "a_rau.pdf").exists()


@pytest.mark.skipif(paths.tessdata() is None, reason="lipsesc modelele OCR")
def test_watch_ocr_and_stamp(tmp_path):
    src, out = tmp_path / "in", tmp_path / "out"
    src.mkdir()
    t0 = time.time()
    scan_pdf(src / "scan.pdf", [scan_image()])
    cli("watch", src, out, "--ocr", "--text", "Intrat {n}", "--interval", 0.3, "--once")
    t = pymupdf.open(out / "scan.pdf")[0].get_text()
    assert time.time() - t0 < 60  # niciun proces auxiliar rămas nu ține ocupată ieșirea
    assert "Contract" in t and "Intrat 1" in t and len(list(out.iterdir())) == 1


def test_misc(tmp_path):
    f = text_pdf(tmp_path / "a.pdf", 3)
    assert "Pages: 3" in cli("info", f)
    cli("extract", f, tmp_path / "e.pdf", "--pages", "3,1")
    assert pymupdf.open(tmp_path / "e.pdf")[0].get_text().startswith("Pagina numarul 3")
    cli("merge", tmp_path / "m.pdf", f, tmp_path / "e.pdf")
    assert "5" in cli("info", tmp_path / "m.pdf")
    cli("pdf2img", f, tmp_path / "i", "--dpi", 72)
    cli("img2pdf", tmp_path / "x.pdf", *sorted((tmp_path / "i").iterdir()))
    assert "Error" in cli("extract", f, tmp_path / "z.pdf", "--pages", "9", ok=False)


@pytest.mark.parametrize("cmd,extra,pages", [
    ("nup", ["-n", 4], 1), ("booklet", [], 2), ("poster", ["--scale", 100, "--paper", "A5"], None), ("halve", [], 4),
    ("resize", ["--paper", "A3"], 4), ("recolor", [], 4), ("header", [], 4), ("watermark", ["PROBA"], 4), ("crop", [], 4), ("flatten", [], 4),
    ("noblank", [], 4), ("overlay", [], 4)])
def test_layout_and_edit_commands(tmp_path, cmd, extra, pages):
    f, o = text_pdf(tmp_path / "a.pdf", 4), tmp_path / "o.pdf"
    cli(cmd, f, *([f] if cmd == "overlay" else []), o, *extra)
    assert pages in (None, pymupdf.open(o).page_count)


def test_protect_command(tmp_path):
    f, o = text_pdf(tmp_path / "a.pdf", 4), tmp_path / "o.pdf"
    assert "Unknown paper" in cli("resize", f, o, "--paper", "Z9", ok=False)
    cli("protect", f, o, "--new-password", "x")
    assert pymupdf.open(o).needs_pass
    assert "does not create unprotected" in cli("halve", o, tmp_path / "u.pdf", "--password", "x", ok=False)


def test_convert_and_smart_commands(tmp_path):
    f = text_pdf(tmp_path / "a.pdf", 2)
    (tmp_path / "t.txt").write_text("salut", "utf-8")
    cli("convert", tmp_path / "c.pdf", tmp_path / "t.txt", f)
    assert pymupdf.open(tmp_path / "c.pdf").page_count == 3
    cli("text", f, tmp_path / "a.md")
    cli("word", f, tmp_path / "a.docx")
    assert (tmp_path / "a.docx").stat().st_size > 5000
    assert "Identical: 2" in cli("compare", f, f, tmp_path / "d.pdf")
    assert "page 2" in cli("search", tmp_path, "numarul 2")
    assert "of roll" in cli("nest", tmp_path / "n.pdf", f, "--roll", 610)
    assert "Total: 2 pages" in cli("cost", f, "--bw", 5, "--csv", tmp_path / "c.csv")
    assert "0 found" in cli("privacy", f, "--clean", tmp_path / "curat.pdf")
    cli("copies", f, tmp_path / "copii", "Test CLI")
    assert "Test CLI" in cli("whose", tmp_path / "copii" / "a - Test CLI.pdf")
