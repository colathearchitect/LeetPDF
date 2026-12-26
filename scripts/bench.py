# SPDX-FileCopyrightText: 2026 colathearchitect
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Măsurători de viteză pe documente generate. python scripts/bench.py"""
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]


def main():
    tmp = Path(tempfile.mkdtemp(prefix="bench_"))
    os.environ["LEETPDF_HOME"] = str(tmp / "home")
    import pymupdf
    from conftest import scan_image, scan_pdf, text_pdf
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from leetpdf.core import docs, ocr
    from leetpdf.core.stamps import Stamp
    app = QApplication([])
    ims = [scan_image(k) for k in (0, 1.5, -1)]
    # 500 de scanări distincte ca obiecte: 300 DPI, ~400 MB
    base = scan_pdf(tmp / "base.pdf", ims)
    big = pymupdf.open()
    b = pymupdf.open(base)
    raws = [b.extract_image(p.get_images()[0][0])["image"] for p in b]
    for i in range(500):
        pg = big.new_page()
        pg.insert_image(pg.rect, stream=raws[i % 3] + bytes(str(i), "ascii"))  # flux unic, altfel se deduplică
    big.save(tmp / "scan500.pdf")
    text_pdf(tmp / "text5000.pdf", 5000)
    from leetpdf.ui.window import Window
    w = Window()
    w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    w.resize(1600, 1000)
    w.show()

    def until(c):
        t = time.perf_counter()
        while not c():
            app.processEvents()
            time.sleep(0.001)
        return (time.perf_counter() - t) * 1000

    def sharp():
        v, s = w.view, w.view._scale()
        return bool(v.sizes) and all(t in v.cache for i in v._visible() for t in v._tiles(i, s, v._clip(i)))
    t = time.time()
    while time.time() - t < 2.5:  # procesele auxiliare pornesc
        app.processEvents()
    for name in ("scan500.pdf", "text5000.pdf"):
        f = tmp / name
        print(f"\n{name}: {f.stat().st_size / 1e6:.0f} MB")
        w.open(str(f))
        a = until(lambda: w.s.info and w.view.sizes and 0 in w.view.previews)
        c = until(sharp)
        print(f"  prima pagină schiță {a:.0f} ms, clară {a + c:.0f} ms")
        n, lat = len(w.view.sizes), []
        for p in (n // 2, n // 3, n - 2, 17, n // 2 + 40):
            w.view.go_to(p)
            lat.append(until(sharp))
        print("  salt la o pagină nouă:", " ".join(f"{x:.0f}" for x in lat), "ms")
        w.view.go_to(n // 2)
        app.processEvents()
        print(f"  revenire (cache): {until(sharp):.0f} ms")
    t = time.perf_counter()
    docs.save_pdf(str(tmp / "scan500.pdf"), str(tmp / "o.pdf"),
                  stamps=[Stamp(page=i, text="APROBAT {n}", number=i) for i in range(500)])
    print(f"\nștampilă pe 500 de pagini + salvare: {time.perf_counter() - t:.1f} s")
    pages = list(range(36))
    ocr.recognize(w.jobs, str(tmp / "scan500.pdf"), pages[:w.jobs.workers])
    t = time.perf_counter()
    res, err = ocr.recognize(w.jobs, str(tmp / "scan500.pdf"), pages)
    d = time.perf_counter() - t
    print(f"OCR 300 DPI: {len(res) / d:.1f} pagini/s ({w.jobs.workers} procese), erori {len(err)}")
    w.close()
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
