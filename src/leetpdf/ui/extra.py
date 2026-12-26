# SPDX-FileCopyrightText: 2026 colathearchitect
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Uneltele din grupurile Edit, Layout, Convert și Smart: dialogul fiecăreia și apelul funcției din nucleu."""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QMessageBox

from ..core import docs, paths, printing, smart, stamps, tools
from ..core.docs import IMAGE_EXT
from . import dialogs
from .dialogs import PAGES, Form

PAPER = [(p, f"{p}  ·  {w:g} × {h:g} mm") for p, (w, h) in printing.PAPERS.items()]
ANY = "Documents (*.pdf " + " ".join("*" + e for e in (*IMAGE_EXT, *tools.CONVERT_EXT)) + ")"


class Extra:
    """Se combină cu Window: folosește run, _change, _snapshot, _tool_save și _offer_open."""

    def extra_actions(self) -> dict:
        return {"headfoot": self.header_footer, "watermark": self.watermark, "crop": self.crop, "flatten": self.flatten,
                "form": self.fill_form, "props": self.properties, "bookmarks": self.bookmarks, "blank": self.remove_blank,
                "nup": self.nup, "booklet": self.booklet, "poster": self.poster, "halve": self.halve, "resize": self.resize_pages,
                "overlay": self.overlay, "recolor": self.recolor, "protect": self.protect, "convert": self.convert,
                "word": self.to_word, "excel": self.to_excel, "text_out": self.export_text, "images": self.extract_images,
                "qr": self.qr, "find_all": self.search_folder, "compare": self.compare, "nest": self.nest,
                "estimate": self.estimate, "privacy": self.privacy, "smart": self.smart_split, "traceable": self.traceable,
                "identify": self.identify}

    def _make(self, label, suffix, fn, *args, text=None):
        """Unealtă care scrie un PDF nou din documentul deschis."""
        f = self._tool_save(suffix)
        if f:
            self._snapshot(lambda src: self.run(
                label, lambda r: self._offer_open(f, text(r) if text else f"Saved: {Path(f).name}"),
                fn, src, f, *args, password=self.s.password))

    def _folder(self, title):
        return QFileDialog.getExistingDirectory(self, title, str(Path(self.s.path).parent) if self.s else "")

    # ---------- editare ----------

    def header_footer(self):
        v = Form(self, "Header, Footer and Page Numbers", [
            ("header", "Header", "text", ""), ("footer", "Footer", "text", "{page} / {pages}"),
            ("n", "", "note", "Fields: {page} {pages} {date} {time} {file}"),
            ("align", "Position", "choice", "center", [("left", "Left"), ("center", "Center"), ("right", "Right")]),
            ("size", "Text size", "float", 10.0, (4, 72)), ("margin", "Distance from edge (mm)", "float", 10.0, (0, 100)),
            ("start", "First page number", "int", 1, (1, 99999)), PAGES], "Add").run()
        if v:
            self._change("Writing header and footer…", tools.header_footer, *(v[k] for k in (
                "header", "footer", "align", "size", "margin", "start", "pages")), Path(self.s.path).stem)

    def watermark(self):
        v = Form(self, "Watermark", [
            ("text", "Text", "text", "CONFIDENTIAL"), ("opacity", "Opacity (%)", "slider", 20),
            ("angle", "Angle (°)", "float", 45.0, (-90, 90)),
            ("color", "Color", "choice", (.5, .5, .5), [((.5, .5, .5), "Gray"), ((.8, .1, .1), "Red"), ((.1, .2, .8), "Blue")]),
            PAGES], "Add").run()
        if v:
            self._change("Adding watermark…", tools.watermark, v["text"], max(3, v["opacity"]), v["angle"], tuple(v["color"]), v["pages"],
                         Path(self.s.path).stem)

    def crop(self):
        v = Form(self, "Crop Pages", [
            ("auto", "Automatically, up to the content", "bool", True),
            ("n", "", "note", "Or cut this much from each side:"),
            *[(k, f"{k.capitalize()} (mm)", "float", 0.0, (0, 5000)) for k in ("left", "top", "right", "bottom")], PAGES,
            ("m", "", "note", "The cut area is hidden, not deleted. To remove information for good, use Redact.")], "Crop").run()
        if v:
            self._change("Cropping…", tools.crop, *(v[k] for k in ("auto", "left", "top", "right", "bottom", "pages")),
                         fix=self._shift_stamps)

    def _shift_stamps(self, moved):
        for s in self.s.stamps:
            dx, dy = moved.get(s.page, (0, 0))
            s.x, s.y = s.x - dx, s.y - dy

    def flatten(self):
        self._change("Flattening…", tools.flatten, rewrite=True, then=lambda _: self.say("Forms and comments are now part of the page"))

    def fill_form(self):
        def got(fields):
            if not fields:
                QMessageBox.information(self, "Fill Form", "This document has no fields to fill in. You can write on it with Text Box.")
                return
            kinds = {"text": "text", "bool": "bool", "choice": "choice"}
            v = Form(self, "Fill Form", [
                (f["name"], f["label"][:60], kinds[f["kind"]], f["value"],
                 *([[(o, o) for o in dict.fromkeys(["", *f["options"]])]] if f["kind"] == "choice" else [])) for f in fields], "Fill").run()
            new = v and {f["name"]: v[f["name"]] for f in fields if v[f["name"]] != f["value"]}
            if new:
                self._change("Filling the form…", tools.fill_fields, new)
        self.run("Reading the form…", got, tools.get_fields, self.s.current, self.s.password)

    def properties(self):
        def got(i):
            v = Form(self, "Document Properties", [
                *[(k, k.capitalize(), "text", i[k]) for k in ("title", "author", "subject", "keywords")],
                ("n", "", "note", f"{i['format']}  ·  {len(self.view.sizes)} pages  ·  {os.path.getsize(self.s.path) / 1048576:.2f} MB\n"
                 f"Created with: {i['creator'] or 'unknown'}  ·  {i['producer'] or 'unknown'}")], "Apply").run()
            if v and any(v[k] != i[k] for k in v):
                self._change("Writing properties…", tools.set_info, v["title"], v["author"], v["subject"], v["keywords"], rewrite=True)
        self.run("Reading properties…", got, tools.get_info, self.s.current, self.s.password)

    def bookmarks(self):
        def got(text):
            v = Form(self, "Bookmarks", [
                ("n", "", "note", "One bookmark per line: Title | page. Start a line with two spaces for a sub-item."),
                ("toc", "", "multi", text, 300)], "Apply").run()
            if v and v["toc"] != text:
                self._change("Writing bookmarks…", tools.set_bookmarks, v["toc"])
        self.run("Reading bookmarks…", got, tools.get_bookmarks, self.s.current, self.s.password)

    def remove_blank(self):
        def got(pages):
            order = [i for i in range(len(self.view.sizes)) if i not in set(pages)]
            if not pages:
                self.say("No blank pages found")
            elif not order:
                self.say("All pages are blank; nothing was deleted")
            elif QMessageBox.question(self, "Blank Pages", f"Delete {len(pages)} blank page(s): "
                                      f"{', '.join(str(p + 1) for p in pages[:40])}{'…' if len(pages) > 40 else ''}?") \
                    == QMessageBox.StandardButton.Yes:
                self._change("Deleting pages…", docs.select_pages, order, order=order, rewrite=True)
        self.run("Looking for blank pages…", got, tools.blank_pages, self.s.current, self.s.password)

    def qr(self):
        v = Form(self, "QR Code", [("text", "Text or link", "text", ""), ("size", "Size (mm)", "float", 30.0, (8, 300))], "Place on Page").run()
        if v:
            def got(image):
                page = self.view.page
                side = v["size"] * printing.MM
                W, H = self.view.sizes[page]
                s = stamps.Stamp(page=page, x=max(0, W - side - 42), y=max(0, H - side - 60), w=side, h=side, image=image)
                self.view.stamps.append(s)
                self.set_mode("select")
                self.view.selected = s
                self._commit_stamps()
                self.view.viewport().update()
            self.run("Creating QR code…", got, tools.qr_stamp, v["text"])

    def protect(self):
        v = Form(self, "Protect with Password", [
            ("a", "Password", "password", ""), ("b", "Repeat password", "password", ""),
            ("printing", "Allow printing", "bool", True), ("copying", "Allow copying text and images", "bool", True),
            ("editing", "Allow changes", "bool", False),
            ("n", "", "note", "AES-256. Without the password the file cannot be opened and nobody can recover it. LeetPDF does not remove passwords.")],
            "Save As…").run()
        if not v:
            return
        if not v["a"] or v["a"] != v["b"]:
            QMessageBox.warning(self, "Protect", "Type the same password twice.")
            return
        self._make("Protecting…", "_protected", tools.protect, v["a"], v["printing"], v["copying"], v["editing"])

    # ---------- așezare ----------

    def nup(self):
        v = Form(self, "Pages per Sheet", [
            ("n", "Pages on a sheet", "choice", 2, [(k, str(k)) for k in (2, 4, 6, 9, 16)]), ("paper", "Paper", "choice", "A4", PAPER),
            ("gap", "Space between (mm)", "float", 4.0, (0, 50)), ("frame", "Draw a frame around pages", "bool", False)], "Save As…").run()
        if v:
            self._make("Arranging…", "_sheets", tools.nup, v["n"], v["paper"], v["gap"], v["frame"], text=lambda n: f"{n} sheet(s) created")

    def booklet(self):
        v = Form(self, "Booklet", [("paper", "Paper", "choice", "A4", PAPER), (
            "n", "", "note", "Print two-sided, flip on short edge, then fold the stack in the middle.")], "Save As…").run()
        if v:
            self._make("Building the booklet…", "_booklet", tools.booklet, v["paper"], text=lambda n: f"{n} sides to print, two-sided")

    def poster(self):
        v = Form(self, "Poster", [
            ("paper", "Print on", "choice", "A4", PAPER), ("scale", "Enlarge to (%)", "float", 200.0, (10, 2000)),
            ("lap", "Overlap for gluing (mm)", "float", 10.0, (0, 50)),
            ("n", "", "note", "Keep 100% to print a large drawing in real size on small sheets.")], "Save As…").run()
        if v:
            self._make("Splitting into sheets…", "_poster", tools.poster, v["paper"], v["scale"], v["lap"],
                       text=lambda n: f"{n} sheet(s), with cut marks and row and column numbers")

    def halve(self):
        self._make("Splitting pages…", "_halved", tools.halve, text=lambda n: f"{n} pages created")

    def resize_pages(self):
        v = Form(self, "Change Page Size", [("paper", "New size", "choice", "A4", PAPER)], "Save As…").run()
        if v:
            self._make("Resizing…", f"_{v['paper']}", tools.resize, v["paper"])

    def overlay(self):
        other, _ = QFileDialog.getOpenFileName(self, "Choose the letterhead or overlay", "", "PDF (*.pdf)")
        v = other and Form(self, "Letterhead / Overlay", [
            ("under", "Place", "choice", True, [(True, "Behind the document (letterhead)"), (False, "On top of the document")]),
            ("repeat", "Repeat its last page to the end", "bool", True)], "Save As…").run()
        if v:
            self._make("Combining…", "_letterhead", tools.overlay, other, v["under"], v["repeat"])

    def recolor(self):
        v = Form(self, "Change Colors", [("mode", "Convert to", "choice", "gray", [
            ("gray", "Grayscale"), ("cmyk", "CMYK, for print shops"), ("invert", "Inverted, for reading at night")])], "Save As…").run()
        if v:
            self._make("Converting colors…", f"_{v['mode']}", tools.recolor, v["mode"])

    # ---------- conversii ----------

    def convert(self):
        d = dialogs.FileList(self, "Convert to PDF", ANY)
        if d.exec() and d.files():
            f, _ = QFileDialog.getSaveFileName(self, "Save As", str(Path(d.files()[0]).with_suffix(".pdf")), "PDF (*.pdf)")
            if f and not self._same(f):
                self.run("Converting…", lambda n: self._offer_open(f, f"{n} page(s) in {Path(f).name}"), tools.to_pdf, d.files(), f)

    def _export(self, label, filt, ext, fn, text):
        f, _ = QFileDialog.getSaveFileName(self, "Save As", self._suggest("", ext), filt)
        if f:
            self._snapshot(lambda src: self.run(label, lambda r: self._done(f"{text(r)}\n{f}"), fn, src, f, self.s.password))

    def to_word(self):
        self._export("Converting to Word…", "Word (*.docx)", ".docx", tools.to_word, lambda _: "Converted. Complex layouts may need small fixes.")

    def to_excel(self):
        self._export("Looking for tables…", "Excel (*.xlsx)", ".xlsx", tools.tables_to_excel, lambda n: f"{n} table(s), each on its own sheet")

    def export_text(self):
        self._export("Exporting text…", "Text (*.txt);;Markdown (*.md);;Web page (*.html)", ".txt", tools.export_text, lambda n: f"Text from {n} page(s)")

    def extract_images(self):
        out = self._folder("Folder for the images")
        if out:
            self._snapshot(lambda src: self.run("Extracting images…", lambda r: self._done(f"{len(r)} image(s) saved in {out}"),
                                                tools.extract_images, src, out, self.s.password))

    # ---------- căutare și comparare ----------

    def _open_at(self, f, page):
        self.after_load = lambda: self.view.go_to(page)
        self.open(f)
        if self.s and self.s.info:
            self.after_load = None
            self.view.go_to(page)

    def search_folder(self):
        folder = self._folder("Folder to search")
        v = folder and Form(self, "Search in Folder", [("q", "Text", "text", ""), ("n", "", "note", folder)], "Search").run()
        if not v:
            return

        def got(r):
            if not r:
                self._done("Nothing found. Scanned files need OCR first.")
                return
            k = dialogs.Table(self, f"{len(r)} page(s) with \"{v['q']}\"", ("File", "Page", "Text"),
                              [(Path(f).name, p + 1, t) for f, p, t in r], "Open").run()
            if k is not None:
                self._open_at(*r[k][:2])
        self.run("Searching…", got, tools.search_folder, folder, v["q"])

    def compare(self):
        other, _ = QFileDialog.getOpenFileName(self, "Choose the new version", "", "PDF (*.pdf)")
        f = other and self._tool_save("_differences")
        if not f:
            return

        def got(r):
            if not (r["changed"] or r["added"] or r["removed"]):
                self._done("The two documents look the same.")
                return
            parts = [f"{len(r[k])} page(s) {k}" for k in ("changed", "added", "removed") if r[k]]
            self._offer_open(f, ", ".join(parts) + f", {r['same']} identical. Differences are framed, side by side.")
        self._snapshot(lambda src: self.run("Comparing…", got, tools.compare, src, other, f, self.s.password))

    # ---------- funcții proprii ----------

    def nest(self):
        d = dialogs.FileList(self, "Fit on Plotter Roll", "PDF (*.pdf)", [self.s.path] if self.s else [])
        if not d.exec() or not d.files():
            return
        v = Form(self, "Fit on Plotter Roll", [
            ("roll", "Roll width", "choice", 914.0, [(w, f"{w:g} mm ({t})") for w, t in (
                (297.0, "A3"), (420.0, "A2"), (594.0, "A1"), (610.0, "24 in"), (841.0, "A0"), (914.0, "36 in"), (1067.0, "42 in"), (1118.0, "44 in"),
                (1524.0, "60 in"))] + [(0, "Other…")]),
            ("other", "Other width (mm)", "float", 914.0, (50, 5000)), ("gap", "Space between drawings (mm)", "float", 5.0, (0, 100)),
            ("marks", "Draw cut lines", "bool", True),
            ("n", "", "note", "All pages keep their real size. Pages are rotated when that saves paper.")], "Save As…").run()
        if not v:
            return
        f, _ = QFileDialog.getSaveFileName(self, "Save As", str(Path(d.files()[0]).with_name("Roll.pdf")), "PDF (*.pdf)")
        if f and not self._same(f):
            def got(r):
                saved = r["alone"] - r["length"]
                self._offer_open(f, f"{r['pages']} drawings on {r['length']:.2f} m of roll, {r['used'] * 100:.0f}% of the paper used." + (
                    f"\nPlotted one by one they need {r['alone']:.2f} m: you save {saved:.2f} m." if saved > .01 else ""))
            self.run("Arranging on the roll…", got, smart.nest, d.files(), f, v["roll"] or v["other"], v["gap"], v["marks"])

    def estimate(self):
        cfg = paths.load_json("setari.json", {})
        old = {**smart.PRICES, **cfg.get("preturi", {})}
        v = Form(self, "Print Cost", [
            ("m2_bw", "Price per m², black", "float", old["m2_bw"], (0, 100000)), ("m2_color", "Price per m², color", "float", old["m2_color"], (0, 100000)),
            ("currency", "Currency", "text", old["currency"])], "Calculate").run()
        if not v:
            return
        paths.save_json("setari.json", {**paths.load_json("setari.json", {}), "preturi": v})

        def got(r):
            cur = v["currency"]
            rows = [(x["format"], "Color" if x["color"] else "Black", x["pages"], f"{x['m2']:.2f}", f"{x['ink'] * 100:.0f}%", f"{x['cost']:.2f} {cur}")
                    for x in r["rows"]] + [("Total", "", r["pages"], f"{r['m2']:.2f}", "", f"{r['cost']:.2f} {cur}")]
            if dialogs.Table(self, "Print Cost", ("Format", "Ink", "Pages", "m²", "Coverage", "Cost"), rows, "Save for Excel…").run() is not None:
                f, _ = QFileDialog.getSaveFileName(self, "Save As", self._suggest("_cost", ".csv"), "CSV (*.csv)")
                if f:
                    self.run("Saving…", lambda _: self.say(f"Saved: {Path(f).name}"), smart.estimate_csv, r, f)
        self._snapshot(lambda src: self.run("Measuring pages…", got, smart.estimate, src, v["m2_bw"], v["m2_color"], self.s.password))

    def privacy(self):
        def check(src):
            def got(found):
                if not found:
                    self._done("Nothing was found: no document info, comments, attachments, text under boxes, ID numbers, IBANs, cards, "
                               "e-mails or phone numbers. Text inside scans is checked only after OCR.")
                    return
                kinds: dict = {}
                for x in found:
                    kinds.setdefault(x["kind"], []).append(x)

                def line(k, xs):
                    some = "; ".join((f"p. {x['page'] + 1}: " if x["page"] is not None else "") + x["text"] for x in xs[:3])
                    return f"{k} ({len(xs)}): {some}"[:110].replace("&", "&&") + ("…" if len(xs) > 3 else "")
                v = Form(self, "Check Before Sending", [
                    ("n", "", "note", "Someone who receives this file could find the items below. The selected ones are removed for good "
                     "from a new copy; your document stays unchanged."),
                    *[(k, line(k, xs), "bool", k not in ("E-mail", "Phone")) for k, xs in kinds.items()]], "Save Clean Copy…").run()
                chosen = v and [k for k in kinds if v[k]]
                f = chosen and self._tool_save("_clean")
                if f:
                    self.run("Cleaning…", lambda _: self._offer_open(f, f"Clean copy saved: {Path(f).name}"), smart.clean_copy, src, f, chosen,
                             self.s.password)
            self.run("Checking…", got, smart.privacy, src, self.s.password)
        self._snapshot(check)

    def smart_split(self):
        v = Form(self, "Split a Scanned Stack", [
            ("by", "New document", "choice", "auto", [("auto", "When a page starts a new document, or after a blank page"),
                                                        ("blank", "Only after a blank page")]),
            ("n", "", "note", "Invoices, contracts, receipts and similar papers are recognized by title and number, and each file is named "
             "after them. Run OCR first on scans.")], "Choose Folder…").run()
        out = v and self._folder("Folder for the documents")
        if out:
            self._snapshot(lambda src: self.run("Splitting…", lambda r: self._done(
                f"{len(r)} documents:\n" + "\n".join(Path(x).name for x in r[:15]) + ("\n…" if len(r) > 15 else "")),
                smart.smart_split, src, out, v["by"], self.s.password))

    def traceable(self):
        v = Form(self, "Traceable Copies", [
            ("names", "Recipients, one per line", "multi", "", 140), ("visible", "Also write the name at the bottom of each page", "bool", True),
            ("n", "", "note", "Each person gets a copy with its own hidden code. If a copy turns up somewhere, \"Whose Copy Is This?\" tells you who "
             "received it. The list stays on this computer. A determined person can remove the code; a printed or photographed page keeps only "
             "the visible line.")], "Choose Folder…").run()
        out = v and self._folder("Folder for the copies")
        if out:
            self._snapshot(lambda src: self.run("Creating copies…", lambda r: self._done(f"{len(r)} copies saved in {out}"),
                                                smart.traceable, src, out, v["names"].splitlines(), v["visible"], self.s.password))

    def identify(self):
        f, _ = QFileDialog.getOpenFileName(self, "Choose the copy you found", "", "PDF (*.pdf)")
        if f:
            def got(r):
                self._done(f"This copy of \"{r['file']}\" was made for {r['who']} on {r['date']}.\n" + (
                    "The file is exactly as you sent it." if r["intact"] else "The file was changed or saved again after you sent it.")
                    if r else "This file has no code from a traceable copy made on this computer.")
            self.run("Checking…", got, smart.identify, f)
