# SPDX-FileCopyrightText: 2026 colathearchitect
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Linia de comandă: fișiere sau foldere întregi, plus watch folder. `leetpdf --help`"""
from __future__ import annotations

import argparse
import multiprocessing
import os
import sys
import time
from pathlib import Path


def _parser():
    p = argparse.ArgumentParser(prog="leetpdf", description="Fast PDF tools, 100%% local")
    s = p.add_subparsers(dest="cmd", required=True)

    def add(name, help, *args):
        c = s.add_parser(name, help=help)
        for flags, kw in args:
            c.add_argument(*flags, **kw)
        return c

    def a(*flags, **kw):
        return flags, kw
    src, dst = a("src", help="PDF or folder"), a("dst", help="output PDF or folder")
    pages, pw = a("--pages", help="e.g. 1-3,7,10-"), a("--password")
    ocr = [a("--lang", default="ron+eng", help="ron, eng, bul, fra, deu, ita, spa, or several joined with +"), a("--force", action="store_true"),
           a("--no-deskew", action="store_true"), a("--no-despeckle", action="store_true"), a("--no-contrast", action="store_true")]
    stamp = [a("--preset", help="stamp saved in the app"), a("--image"), a("--text", default=""),
             a("--x", type=float, help="mm from the left"), a("--y", type=float, help="mm from the top"),
             a("--w", type=float, help="width in mm"), a("--h", type=float, help="height in mm"),
             a("--angle", type=float), a("--border", action="store_true"), a("--start", type=int, default=1),
             a("--layer", action="store_true", help="keep as a separate layer, not flattened")]
    add("info", "document details", src, pw)
    add("ocr", "make a searchable PDF", src, dst, pages, pw, *ocr)
    add("stamp", "stamp at fixed coordinates", src, dst, pages, pw, *stamp)
    add("merge", "merge", a("dst"), a("files", nargs="+"))
    add("split", "split", src, a("dir"), a("--every", type=int, default=1), a("--ranges", help='ex. "1-3;4-"'), pw)
    add("extract", "extract or reorder pages", src, dst, a("--pages", required=True), pw)
    add("compress", "compress", src, dst, a("--level", choices=["lossless", "medium", "strong"], default="medium"), pw)
    add("img2pdf", "images to PDF", a("dst"), a("files", nargs="+"), a("--size", choices=["a4", "native"], default="a4"))
    add("pdf2img", "PDF to Images", src, a("dir"), a("--format", choices=["png", "jpg", "tiff"], default="png"),
        a("--dpi", type=int, default=200), pages, pw)
    add("enhance", "enhance images or scans", src, dst, a("--mode", choices=["document", "ai"]),
        a("--scale", type=float), a("--denoise", type=float, default=0.5), pages, pw)
    add("print", "print", src, a("--printer", default=""), a("--profile"), pages, pw,
        a("--scale", help="fit, actual or a percentage"), a("--paper"), a("--duplex", choices=["none", "long", "short"]),
        a("--copies", type=int), a("--output", help=argparse.SUPPRESS))
    add("printers", "list printers, or the paper formats of one", a("--formats", metavar="PRINTER"))
    add("register", "show LeetPDF in \"Open with\" and in Default apps for PDF files")
    add("unregister", "remove LeetPDF from \"Open with\" and Default apps",
        a("--delete-data", action="store_true", help="also delete settings, stamps and history"))
    paper = a("--paper", default="A4", help="A0-A6, Letter, Legal, Tabloid")
    files = a("files", nargs="+")
    add("header", "header, footer, page numbers", src, dst, a("--header", default=""), a("--footer", default="{page} / {pages}"),
        a("--align", choices=["left", "center", "right"], default="center"), a("--start", type=int, default=1), pages, pw)
    add("watermark", "text across the pages", src, dst, a("text"), a("--opacity", type=float, default=20), pages, pw)
    add("crop", "trim to the content, or by --margins", src, dst, a("--margins", help="left,top,right,bottom in mm"), pages, pw)
    add("noblank", "remove blank pages", src, dst, pw)
    add("flatten", "make forms and comments permanent", src, dst, pw)
    add("nup", "several pages per sheet", src, dst, a("-n", type=int, choices=[2, 4, 6, 9, 16], default=2), paper, pw)
    add("booklet", "booklet, to print two-sided and fold", src, dst, paper, pw)
    add("poster", "a page over several sheets", src, dst, paper, a("--scale", type=float, default=200), a("--overlap", type=float, default=10), pw)
    add("halve", "split double pages", src, dst, pw)
    add("resize", "bring all pages to one size", src, dst, paper, pw)
    add("overlay", "letterhead behind, or --top", src, a("other"), dst, a("--top", action="store_true"), pw)
    add("recolor", "grayscale, cmyk or inverted", src, dst, a("--mode", choices=["gray", "cmyk", "invert"], default="gray"), pw)
    add("protect", "add a password (AES-256)", src, dst, a("--new-password", required=True), a("--no-print", action="store_true"),
        a("--no-copy", action="store_true"), pw)
    add("images", "extract the images", src, a("dir"), pw)
    add("text", "text to .txt, .md or .html", src, dst, pw)
    add("tables", "tables to Excel", src, dst, pw)
    add("word", "PDF to Word", src, dst, pw)
    add("convert", "Office, text, web, EPUB, images to PDF", a("dst"), files)
    add("compare", "differences between two versions", src, a("other"), dst, pw)
    add("search", "find a text in all PDFs of a folder", a("dir"), a("query"))
    add("nest", "arrange drawings on a plotter roll", a("dst"), files, a("--roll", type=float, default=914, help="mm"), a("--gap", type=float, default=5))
    add("cost", "formats, m2, ink coverage and price", src, a("--bw", type=float, default=0), a("--color", type=float, default=0), a("--csv"), pw)
    add("privacy", "what a recipient could find in the file; --clean removes it", src, a("--clean", metavar="OUTPUT"), pw)
    add("smartsplit", "separate a scanned stack into named documents", src, a("dir"), a("--blank-only", action="store_true"), pw)
    add("copies", "a traceable copy for each person", src, a("dir"), a("names", nargs="+"), a("--hidden-only", action="store_true"), pw)
    add("whose", "who received this traceable copy", src, pw)
    add("watch", "automatically process PDFs that appear in a folder", src, dst, *ocr, *stamp,
        a("--ocr", action="store_true"), a("--interval", type=float, default=2), a("--once", action="store_true"))
    return p


def _pairs(src, dst, exts=(".pdf",)):
    src, dst = Path(src), Path(dst)
    if src.is_dir():
        if dst.resolve() == src.resolve():
            raise ValueError("The output folder must be different from the source folder")
        out = dst.resolve()
        return [(f, dst / f.relative_to(src)) for f in sorted(src.rglob("*"))
                if f.suffix.lower() in exts and out not in f.resolve().parents]
    if not src.exists():
        raise FileNotFoundError(f"Not found: {src}")
    return [(src, dst / src.name if dst.is_dir() else dst)]


def _stamp(a):
    from leetpdf.core import stamps
    from leetpdf.core.printing import MM
    if a.preset:
        d = stamps.load_presets().get(a.preset)
        if d is None:
            raise ValueError(f"There is no stamp named \"{a.preset}\". Saved: {', '.join(stamps.load_presets()) or 'none'}")
        s = stamps.Stamp.from_dict(d)
    else:
        s = stamps.Stamp()
    if a.image:
        s.image = stamps.clean_image(a.image)
        from PIL import Image
        with Image.open(s.image) as im:
            if a.w and not a.h:
                a.h = a.w * im.height / im.width
    if a.text:
        s.text = a.text.replace("\\n", "\n")
    if not s.image and not s.text:
        raise ValueError("Provide --image, --text or --preset")
    for k in "xywh":
        if getattr(a, k) is not None:
            setattr(s, k, getattr(a, k) * MM)
    if a.angle is not None:
        s.angle = a.angle
    s.border = s.border or a.border
    return s


def _ocr_opts(a):
    return {"lang": a.lang, "force": a.force, "deskew": not a.no_deskew,
            "despeckle": not a.no_despeckle, "contrast": not a.no_contrast}


def _progress(n, total, text):
    if sys.stderr.isatty():
        print(f"\r{text}: {n}/{total} ", end="\n" if n == total else "", file=sys.stderr, flush=True)


def _apply_stamp(a, src, dst, number, password=None):
    from leetpdf.core import docs, stamps
    n = docs.info(src, password)["pages"]
    pages = docs.parse_pages(getattr(a, "pages", None), n)
    docs.save_pdf(src, dst, password, stamps.spread(_stamp(a), pages, number), flatten=not a.layer)
    return number + len(pages)


def run(a) -> int:
    from leetpdf.core import docs
    if a.cmd == "info":
        i = docs.info(a.src, a.password)
        print(f"Pages: {i['pages']}\nRepaired on open: {'yes' if i['repaired'] else 'no'}\n"
              f"Unreadable pages: {', '.join(str(b + 1) for b in i['bad']) or 'none'}\n"
              f"Digitally signed: {'yes' if i['signed'] else 'no'}")
        from leetpdf.core.printing import page_format
        formats = {}
        for w, h in i["sizes"]:
            k = page_format(w, h)
            formats[k] = formats.get(k, 0) + 1
        print("Formats:", ", ".join(f"{k} ({v})" for k, v in formats.items()))
    elif a.cmd == "ocr":
        from leetpdf.core.jobs import Jobs
        from leetpdf.core.ocr import ocr_file
        jobs, bad = Jobs(), 0
        try:
            for s, d in _pairs(a.src, a.dst):
                try:
                    n = docs.info(s, a.password)["pages"]
                    c, err = ocr_file(jobs, s, d, docs.parse_pages(a.pages, n), a.password, _progress, **_ocr_opts(a))
                    print(f"{s.name}: text on {c} of {n} pages" + (f", {len(err)} failed" if err else ""))
                    bad += bool(err)
                except Exception as e:
                    bad += 1
                    print(f"{s.name}: ERROR {e}", file=sys.stderr)
        finally:
            jobs.stop()
        return 1 if bad else 0
    elif a.cmd in ("stamp", "compress"):
        number, bad = getattr(a, "start", 1), 0
        for s, d in _pairs(a.src, a.dst):
            try:
                if a.cmd == "stamp":
                    number = _apply_stamp(a, s, d, number, a.password)
                    print(f"{s.name}: stamped")
                else:
                    x, y = docs.compress(s, d, a.level, a.password)
                    print(f"{s.name}: {x / 1024:.0f} KB -> {y / 1024:.0f} KB")
            except Exception as e:
                bad += 1
                print(f"{s.name}: ERROR {e}", file=sys.stderr)
        return 1 if bad else 0
    elif a.cmd == "merge":
        print(f"{docs.merge(a.files, a.dst)} pages")
    elif a.cmd == "split":
        for s, _ in _pairs(a.src, a.dir):
            print("\n".join(docs.split(s, a.dir, a.every, a.ranges, a.password)))
    elif a.cmd == "extract":
        docs.extract(a.src, a.dst, docs.parse_pages(a.pages, docs.info(a.src, a.password)["pages"]), a.password)
    elif a.cmd == "img2pdf":
        print(f"{docs.images_to_pdf(a.files, a.dst, a.size)} pages")
    elif a.cmd == "pdf2img":
        for s, _ in _pairs(a.src, a.dir):
            n = docs.info(s, a.password)["pages"]
            print("\n".join(docs.pdf_to_images(s, a.dir, a.format, a.dpi, docs.parse_pages(a.pages, n), a.password)))
    elif a.cmd == "enhance":
        from leetpdf.core import enhance
        for s, d in _pairs(a.src, a.dst, (".pdf", *docs.IMAGE_EXT)):
            if s.suffix.lower() == ".pdf":
                n = docs.info(s, a.password)["pages"]
                c = enhance.enhance_pdf(s, d, a.mode or "document", docs.parse_pages(a.pages, n), a.scale or 1.0,
                                        a.denoise, a.password)
                print(f"{s.name}: {c} images")
            else:
                print(f"{s.name}: %d×%d" % enhance.enhance_image(s, d, a.mode or "ai", a.scale or 2.0, a.denoise))
    elif a.cmd == "printers":
        from leetpdf.core.printing import list_printers, printer_forms
        names, default = list_printers()
        if a.formats:
            if a.formats not in names:
                raise ValueError(f"Printer not found: {a.formats}")
            f = printer_forms(a.formats)
            print("\n".join(f"{'*' if n == f['default'] else ' '} {n}  {w:g} x {h:g} mm" for n, w, h in f["forms"]))
            return 0
        print("\n".join(f"{'*' if n == default else ' '} {n}" for n in names))
    elif a.cmd in ("register", "unregister"):
        from leetpdf.core import winassoc
        if a.cmd == "unregister":
            winassoc.unregister()
            if a.delete_data:
                from leetpdf.core import paths
                paths.remove_data()
            print("Removed")
            return 0
        exe = winassoc.gui_exe()
        if not exe:
            raise ValueError("Available only in the packaged application")
        winassoc.register(exe)
        print(f"Registered: {exe}")
    elif a.cmd == "print":
        from leetpdf.core import printing
        d = {"path": a.src, "password": a.password}
        if a.profile:
            prof = printing.load_profiles().get(a.profile)
            if prof is None:
                raise ValueError(f"There is no profile named \"{a.profile}\"")
            d.update(prof)
        d.update({k: v for k, v in (("printer", a.printer), ("paper", a.paper), ("duplex", a.duplex),
                                    ("copies", a.copies), ("output", a.output)) if v})
        if a.scale in ("fit", "actual"):
            d["scale_mode"] = a.scale
        elif a.scale:
            d.update(scale_mode="custom", scale=float(a.scale.rstrip("%")))
        i = docs.info(a.src, a.password)
        d["pages"] = docs.parse_pages(a.pages, i["pages"])
        job = printing.PrintJob(**d)
        for m in printing.preflight(i["sizes"], job.pages, job.paper, job.scale_mode, job.scale):
            print("Warning:", m, file=sys.stderr)
        printing.print_pdf(job, _progress)
        print("Sent to printer")
    elif a.cmd == "watch":
        return watch(a)
    else:
        return extra(a)
    return 0


def extra(a) -> int:
    from leetpdf.core import docs, smart, tools
    c, pw = a.cmd, getattr(a, "password", None)

    def edited(fn, *args):
        """Unealtă cu editare pe loc: lucrează pe o copie, apoi scrie fișierul complet."""
        with docs.atomic(a.dst) as tmp:
            docs.make_work(a.src, tmp, pw)
            r = fn(tmp, *args, password=pw)
        print(f"Saved: {a.dst}")
        return r
    if c == "header":
        edited(tools.header_footer, a.header, a.footer, a.align, 10.0, 10.0, a.start, a.pages or "", Path(a.src).stem)
    elif c == "watermark":
        edited(tools.watermark, a.text, a.opacity, 45.0, (.5, .5, .5), a.pages or "", Path(a.src).stem)
    elif c == "crop":
        m = [float(x) for x in a.margins.split(",")] if a.margins else [0.0] * 4
        if len(m) != 4:
            raise ValueError("--margins needs four numbers: left,top,right,bottom")
        edited(tools.crop, not a.margins, *m, a.pages or "")
    elif c == "noblank":
        blank = set(tools.blank_pages(a.src, pw))
        keep = [i for i in range(docs.info(a.src, pw)["pages"]) if i not in blank]
        if not keep:
            raise ValueError("All pages are blank")
        edited(docs.select_pages, keep)
        print(f"{len(blank)} blank pages removed")
    elif c == "flatten":
        edited(tools.flatten)
    elif c in ("nup", "booklet", "poster", "halve", "resize", "recolor"):
        args = {"nup": lambda: (a.n, a.paper), "booklet": lambda: (a.paper,), "poster": lambda: (a.paper, a.scale, a.overlap), "halve": lambda: (),
                "resize": lambda: (a.paper,), "recolor": lambda: (a.mode,)}[c]()
        if getattr(a, "paper", "A4") not in tools.PAPERS:
            raise ValueError(f"Unknown paper: {a.paper}. Available: {', '.join(tools.PAPERS)}")
        print(f"{getattr(tools, c)(a.src, a.dst, *args, password=pw)} pages")
    elif c == "overlay":
        print(f"{tools.overlay(a.src, a.dst, a.other, not a.top, password=pw)} pages")
    elif c == "protect":
        tools.protect(a.src, a.dst, a.new_password, not a.no_print, not a.no_copy, password=pw)
        print(f"Saved: {a.dst}")
    elif c == "images":
        print("\n".join(tools.extract_images(a.src, a.dir, pw)) or "No images")
    elif c in ("text", "tables", "word"):
        r = {"text": tools.export_text, "tables": tools.tables_to_excel, "word": tools.to_word}[c](a.src, a.dst, pw)
        print({"text": f"{r} pages", "tables": f"{r} tables", "word": f"Saved: {a.dst}"}[c])
    elif c == "convert":
        print(f"{tools.to_pdf(a.files, a.dst)} pages")
    elif c == "compare":
        r = tools.compare(a.src, a.other, a.dst, pw)
        print("\n".join([f"Changed: page {x} -> {y}" for x, y in r["changed"]] + [f"Added: page {x}" for x in r["added"]]
                        + [f"Removed: page {x}" for x in r["removed"]] + [f"Identical: {r['same']} pages"]))
    elif c == "search":
        for f, p, t in tools.search_folder(a.dir, a.query):
            print(f"{f}, page {p + 1}: {t}")
    elif c == "nest":
        r = smart.nest(a.files, a.dst, a.roll, a.gap)
        print(f"{r['pages']} drawings on {r['length']:.2f} m of roll; one by one: {r['alone']:.2f} m")
    elif c == "cost":
        r = smart.estimate(a.src, a.bw, a.color, pw)
        for x in r["rows"]:
            print(f"{x['format']}, {'color' if x['color'] else 'black'}: {x['pages']} pages, {x['m2']:.3f} m2, ink {x['ink'] * 100:.0f}%, {x['cost']:.2f}")
        print(f"Total: {r['pages']} pages, {r['m2']:.3f} m2, {r['cost']:.2f}")
        if a.csv:
            smart.estimate_csv(r, a.csv)
    elif c == "privacy":
        r = smart.privacy(a.src, pw)
        for x in r:
            print(f"{x['kind']}{'' if x['page'] is None else ', page ' + str(x['page'] + 1)}: {x['text']}")
        print(f"{len(r)} found")
        if a.clean:
            smart.clean_copy(a.src, a.clean, {x["kind"] for x in r}, pw)
            print(f"Saved: {a.clean}")
    elif c == "smartsplit":
        print("\n".join(smart.smart_split(a.src, a.dir, "blank" if a.blank_only else "auto", pw)))
    elif c == "copies":
        print("\n".join(smart.traceable(a.src, a.dir, a.names, not a.hidden_only, pw)))
    elif c == "whose":
        r = smart.identify(a.src, pw)
        if not r:
            print("No code from a traceable copy made on this computer")
            return 1
        print(f"{r['who']}, {r['date']}, {r['file']}{'' if r['intact'] else ' (changed since)'}")
    return 0


def watch(a) -> int:
    """Un fișier intră în lucru abia când mărimea lui nu s-a schimbat între două verificări."""
    from leetpdf.core import docs, paths
    from leetpdf.core.jobs import Jobs
    from leetpdf.core.ocr import ocr_file
    src, dst = Path(a.src).resolve(), Path(a.dst).resolve()
    if not src.is_dir() or src == dst:
        raise ValueError("The source must be an existing folder, different from the output")
    do_stamp = bool(a.preset or a.image or a.text)
    if not (a.ocr or do_stamp):
        raise ValueError("Choose what to do: --ocr and/or a stamp")
    if do_stamp:
        _stamp(a)  # verifică din start parametrii
    state = paths.load_json("watch.json", {})
    number = max(a.start, state.get(f"nr|{dst}", 0))
    jobs, last = Jobs() if a.ocr else None, {}
    print(f"Watching {src} (Ctrl+C to stop)", flush=True)
    try:
        while True:
            for s, d in _pairs(src, dst):
                try:
                    st = s.stat()
                except OSError:
                    continue
                sig, key = f"{st.st_size}|{st.st_mtime_ns}", f"{s}|{dst}"
                if state.get(key) == sig:
                    continue
                if last.get(key) != sig:
                    last[key] = sig
                    continue
                mid = d.with_name(f".{d.name}.ocr.tmp")
                try:
                    cur = s
                    if a.ocr:
                        _, err = ocr_file(jobs, s, mid if do_stamp else d, **_ocr_opts(a))
                        cur = mid
                        if err:
                            print(f"{s.name}: {len(err)} pages without OCR", file=sys.stderr)
                    if do_stamp:
                        n = docs.info(cur)["pages"]
                        from leetpdf.core import stamps
                        docs.save_pdf(cur, d, stamps=stamps.spread(_stamp(a), range(n), number), flatten=not a.layer)
                        number += n
                    print(f"{time.strftime('%H:%M:%S')} {s.name} done", flush=True)
                except Exception as e:
                    print(f"{s.name}: ERROR {type(e).__name__} {e}", file=sys.stderr, flush=True)
                finally:
                    mid.unlink(missing_ok=True)
                state[key] = sig  # și la eroare: nu reîncercăm la nesfârșit același fișier
                state[f"nr|{dst}"] = number
                paths.save_json("watch.json", state)
            if a.once and all(state.get(f"{s}|{dst}") for s, _ in _pairs(src, dst)):
                return 0
            time.sleep(a.interval)
    except KeyboardInterrupt:
        return 0
    finally:
        if jobs:
            jobs.stop()


def main():
    multiprocessing.freeze_support()
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")
    a = _parser().parse_args()
    try:
        code = run(a)
    except KeyboardInterrupt:
        code = 130
    except Exception as e:
        from leetpdf.core.docs import NeedPassword
        print("The document is password protected: use --password" if isinstance(e, NeedPassword) else f"Error: {e}", file=sys.stderr)
        code = 1
    sys.stdout.flush()
    os._exit(code)  # nu așteaptă procesele auxiliare


if __name__ == "__main__":
    main()
