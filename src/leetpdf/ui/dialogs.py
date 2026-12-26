# SPDX-FileCopyrightText: 2026 colathearchitect
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Dialoguri. Majoritatea se descriu ca listă de câmpuri, ca să rămână scurte și uniforme."""
from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QInputDialog, QLabel,
                               QLineEdit, QListWidget, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSlider,
                               QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..core import paths, printing, stamps
from ..core.docs import IMAGE_EXT, LEVELS

IMG_FILTER = "Images (" + " ".join("*" + e for e in IMAGE_EXT) + ")"


class Form(QDialog):
    """fields: (cheie, etichetă, tip, implicit[, opțiuni]). Tipuri: text, password, multi, int, float, bool, choice, slider, note."""

    def __init__(self, parent, title, fields, ok="Continue"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(420)
        self.form = QFormLayout()
        self.form.setVerticalSpacing(10)
        self.w = {}
        for key, label, kind, default, *opt in fields:
            if kind == "note":
                n = QLabel(default, wordWrap=True)
                n.setObjectName("note")
                self.form.addRow(n)
                self.w[key] = n
                continue
            if kind == "bool":
                x = QCheckBox(label)
                x.setChecked(default)
                self.form.addRow("", x)
            else:
                if kind == "choice":
                    x = QComboBox()
                    for value, text in opt[0]:
                        x.addItem(text, value)
                    x.setCurrentIndex(max(0, x.findData(default)))
                elif kind == "int":
                    x = QSpinBox(minimum=opt[0][0], maximum=opt[0][1], value=default)
                elif kind == "float":
                    x = QDoubleSpinBox(minimum=opt[0][0], maximum=opt[0][1], decimals=1, value=default)
                elif kind == "slider":
                    x = QSlider(Qt.Orientation.Horizontal, minimum=0, maximum=100, value=default)
                elif kind == "multi":
                    x = QPlainTextEdit(default)
                    x.setFixedHeight(opt[0] if opt else 78)
                else:
                    x = QLineEdit(default)
                    if opt:
                        x.setPlaceholderText(opt[0])
                    if kind == "password":
                        x.setEchoMode(QLineEdit.EchoMode.Password)
                self.form.addRow(label, x)
            self.w[key] = x
        self.box = QVBoxLayout(self)
        if len(fields) > 14:  # formulare lungi: derulare, ca butoanele să rămână pe ecran
            inner = QWidget(objectName="panel")
            inner.setLayout(self.form)
            area = QScrollArea(widgetResizable=True, objectName="panelArea")
            area.setWidget(inner)
            area.viewport().setAutoFillBackground(False)
            self.box.addWidget(area)
            self.resize(560, 640)
        else:
            self.body = QHBoxLayout()
            self.body.addLayout(self.form)
            self.box.addLayout(self.body)
        b = QDialogButtonBox()
        self.ok = b.addButton(ok, QDialogButtonBox.ButtonRole.AcceptRole)
        self.ok.setObjectName("primary")
        b.addButton("Cancel", QDialogButtonBox.ButtonRole.RejectRole)
        b.accepted.connect(self.accept)
        b.rejected.connect(self.reject)
        self.box.addWidget(b)

    def values(self) -> dict:
        out = {}
        for k, x in self.w.items():
            if isinstance(x, QCheckBox):
                out[k] = x.isChecked()
            elif isinstance(x, QComboBox):
                out[k] = x.currentData()
            elif isinstance(x, (QSpinBox, QDoubleSpinBox, QSlider)):
                out[k] = x.value()
            elif isinstance(x, QPlainTextEdit):
                out[k] = x.toPlainText()
            elif isinstance(x, QLineEdit):
                out[k] = x.text()
        return out

    def run(self):
        return self.values() if self.exec() else None


PAGES = ("pages", "Pages", "text", "", "all, or e.g. 1-3, 7, 10-")


def ocr(parent):
    have = paths.ocr_languages()
    langs = [(v, t) for v, t in (("ron+eng", "Romanian + English"), ("ron", "Romanian"), ("eng", "English"))
             if all(p in have for p in v.split("+"))]
    if not langs:
        QMessageBox.warning(parent, "OCR", "Missing language models. Run scripts\\setup.ps1.")
        return None
    return Form(parent, "Recognize Text (OCR)", [
        ("lang", "Language", "choice", langs[0][0], langs), PAGES,
        ("deskew", "Straighten skewed pages", "bool", True),
        ("despeckle", "Remove dust and speckles", "bool", True),
        ("contrast", "Correct shadows and contrast", "bool", True),
        ("force", "Redo pages that already have text", "bool", False),
        ("n", "", "note", "Corrections apply only to the copy read by OCR. The page itself looks the same."),
    ], "Recognize Text").run()


def split(parent):
    return Form(parent, "Split PDF", [
        ("every", "Pages per file", "int", 1, (1, 9999)),
        ("ranges", "Or ranges", "text", "", "e.g. 1-3; 4-10; 11-"),
    ], "Choose Folder…").run()


def compress(parent):
    names = {"lossless": "Lossless (images stay identical)", "medium": "Medium: 150 DPI, recommended",
             "strong": "Strong: 100 DPI, for email"}
    return Form(parent, "Compress PDF", [("level", "Level", "choice", "medium", [(k, names[k]) for k in LEVELS])],
                "Save As…").run()


def to_images(parent):
    return Form(parent, "PDF to Images", [
        ("fmt", "Format", "choice", "png", [("png", "PNG"), ("jpg", "JPG"), ("tiff", "TIFF")]),
        ("dpi", "Resolution (DPI)", "int", 200, (36, 600)), PAGES], "Choose Folder…").run()


def enhance(parent, pdf: bool):
    f = [("mode", "Method", "choice", "document" if pdf else "ai",
          [("document", "Document: clean white, crisp text"), ("ai", "AI: restores detail (slower)")]),
         ("scale", "Scale", "choice", 1.0 if pdf else 2.0, [(1.0, "Same size"), (2.0, "2×"), (4.0, "4×")]),
         ("denoise", "Noise removal (AI)", "slider", 50)]
    if pdf:
        f.append(PAGES)
    f.append(("n", "", "note", "AI can distort very small letters or digits. For paperwork, use \"Document\". "
              "The result is saved to a new file."))
    d = Form(parent, "Enhance Images", f, "Save As…").run()
    if d:
        d["denoise"] /= 100
    return d


class Table(QDialog):
    """Rezultate pe rânduri; run() întoarce rândul ales, sau None la Close."""

    def __init__(self, parent, title, head, rows, ok):
        super().__init__(parent)
        self.setWindowTitle(title)
        lay = QVBoxLayout(self)
        t = self.table = QTableWidget(len(rows), len(head), editTriggers=QAbstractItemView.EditTrigger.NoEditTriggers,
                                      selectionBehavior=QAbstractItemView.SelectionBehavior.SelectRows, showGrid=False)
        t.setHorizontalHeaderLabels(head)
        t.verticalHeader().hide()
        for r, row in enumerate(rows):
            for c, v in enumerate(row):
                t.setItem(r, c, QTableWidgetItem(str(v)))
        t.horizontalHeader().setStretchLastSection(True)
        t.selectRow(0)
        t.doubleClicked.connect(lambda _: self.accept())
        lay.addWidget(t)
        b = QDialogButtonBox()
        b.addButton(ok, QDialogButtonBox.ButtonRole.AcceptRole).setObjectName("primary")
        b.addButton("Close", QDialogButtonBox.ButtonRole.RejectRole)
        b.accepted.connect(self.accept)
        b.rejected.connect(self.reject)
        lay.addWidget(b)
        self.resize(760, 420)

    def showEvent(self, e):
        super().showEvent(e)
        for c in range(self.table.columnCount() - 1):  # abia acum se știe fontul din stil
            self.table.setColumnWidth(c, min(300, max(self.table.sizeHintForColumn(c),
                                                      self.table.horizontalHeader().sectionSizeHint(c)) + 28))

    def run(self):
        return self.table.currentRow() if self.exec() else None


class FileList(QDialog):
    """Fișiere în ordinea dorită, pentru unire și Imagini → PDF."""

    def __init__(self, parent, title, filt, files=(), size_choice=False):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(560, 420)
        self.filt = filt
        self.setAcceptDrops(True)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Drop files here and drag them into the order you want."))
        self.list = QListWidget(selectionMode=QAbstractItemView.SelectionMode.ExtendedSelection,
                                dragDropMode=QAbstractItemView.DragDropMode.InternalMove)
        lay.addWidget(self.list)
        row = QHBoxLayout()
        for text, fn in (("Add…", self.pick), ("Remove", self.drop_selected)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        self.size = QComboBox()
        self.size.addItem("A4 pages", "a4")
        self.size.addItem("Image size", "native")
        self.size.setVisible(size_choice)
        row.addWidget(self.size)
        row.addStretch()
        ok = QPushButton("Save As…", objectName="primary")
        ok.clicked.connect(self.accept)
        row.addWidget(ok)
        lay.addLayout(row)
        self.add(files)

    def add(self, files):
        for f in files:
            self.list.addItem(str(f))

    def pick(self):
        self.add(QFileDialog.getOpenFileNames(self, "Add files", "", self.filt)[0])

    def drop_selected(self):
        for it in self.list.selectedItems():
            self.list.takeItem(self.list.row(it))

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        ok = tuple(x.strip("*)") for x in self.filt.split("(")[1].split())
        self.add(u.toLocalFile() for u in e.mimeData().urls() if u.toLocalFile().lower().endswith(ok))

    def files(self):
        return [self.list.item(i).text() for i in range(self.list.count())]


class StampDialog(Form):
    def __init__(self, parent, stamp=None, new=True):
        s = stamp or stamps.Stamp(w=170, h=70)
        super().__init__(parent, "Stamp" if new else "Stamp Properties", [
            ("text", "Text", "multi", s.text),
            ("n", "", "note", "Fields: {date} {time} {n:04} {page} {pages} {code} {file}"),
            ("w", "Width (mm)", "float", s.w / printing.MM, (3, 1000)),
            ("h", "Height (mm)", "float", s.h / printing.MM, (3, 1000)),
            ("angle", "Rotation (°)", "float", s.angle if s.angle <= 180 else s.angle - 360, (-180, 180)),
            ("border", "Border", "bool", s.border),
            ("locked", "Lock position", "bool", s.locked),
            *([("pages", "Apply to pages", "text", "", "current page, or e.g. 1-20, or all"),
               ("start", "Start number", "int", 1, (0, 9_999_999))] if new else []),
        ], "Place on Page" if new else "Apply")
        self.image, self.color = s.image, tuple(s.color)
        row = QHBoxLayout()
        self.img = QLabel(Path(s.image).name if s.image else "no image")
        b, x = QPushButton("Choose Image…"), QPushButton("None")
        b.clicked.connect(self.pick)
        x.clicked.connect(lambda: self.set_image(None))
        for i in (b, x, self.img):
            row.addWidget(i)
        row.addStretch()
        self.form.insertRow(0, "Image", self._wrap(row))
        self.clean = QCheckBox("Make white background transparent and trim edges")
        self.clean.setChecked(True)
        self.form.insertRow(1, "", self.clean)
        self.col = QPushButton("Text Color")
        self.col.clicked.connect(self.pick_color)
        self.form.insertRow(4, "", self.col)
        self._paint()
        row = QHBoxLayout()
        self.preset = QComboBox()
        self.preset.setMinimumWidth(160)
        load, save, rm = QPushButton("Use"), QPushButton("Save…"), QPushButton("Delete")
        load.clicked.connect(self.load)
        save.clicked.connect(self.store)
        rm.clicked.connect(self.remove)
        for i in (self.preset, load, save, rm):
            row.addWidget(i)
        self.form.insertRow(0, "Saved stamps", self._wrap(row))
        self.refresh()

    @staticmethod
    def _wrap(row):
        w = QWidget()
        row.setContentsMargins(0, 0, 0, 0)
        w.setLayout(row)
        return w

    def refresh(self):
        self.preset.clear()
        self.preset.addItems(sorted(stamps.load_presets()))

    def _paint(self):
        c = QColor.fromRgbF(*self.color)
        self.col.setStyleSheet(f"color:{c.name()};font-weight:bold")

    def pick_color(self):
        c = QColorDialog.getColor(QColor.fromRgbF(*self.color), self)
        if c.isValid():
            self.color = (c.redF(), c.greenF(), c.blueF())
            self._paint()

    def pick(self):
        f, _ = QFileDialog.getOpenFileName(self, "Stamp image", "", IMG_FILTER)
        if f:
            try:
                self.set_image(stamps.clean_image(f, self.clean.isChecked(), self.clean.isChecked()), Path(f).name)
            except Exception as e:
                QMessageBox.warning(self, "Image", str(e))

    def set_image(self, path, name=""):
        self.image = path
        self.img.setText(name or "no image")
        if path:
            from PySide6.QtGui import QImageReader
            sz = QImageReader(path).size()
            self.w["h"].setValue(self.w["w"].value() * sz.height() / max(1, sz.width()))

    def load(self):
        d = stamps.load_presets().get(self.preset.currentText())
        if not d:
            return
        s = stamps.Stamp.from_dict(d)
        self.image, self.color = s.image, s.color
        self.img.setText(Path(s.image).name if s.image else "no image")
        self.w["text"].setPlainText(s.text)
        self.w["w"].setValue(s.w / printing.MM)
        self.w["h"].setValue(s.h / printing.MM)
        self.w["angle"].setValue(s.angle if s.angle <= 180 else s.angle - 360)
        self.w["border"].setChecked(s.border)
        self.loaded = (s.x, s.y)
        self._paint()

    def store(self):
        name, ok = QInputDialog.getText(self, "Save Stamp", "Name:")
        if ok and name.strip():
            stamps.save_preset(name.strip(), self.apply_to(stamps.Stamp()))
            self.refresh()
            self.preset.setCurrentText(name.strip())

    def remove(self):
        if self.preset.currentText():
            stamps.delete_preset(self.preset.currentText())
            self.refresh()

    def apply_to(self, s):
        v = self.values()
        s.text, s.image, s.color = v["text"].strip("\n"), self.image, self.color
        s.w, s.h = v["w"] * printing.MM, v["h"] * printing.MM
        s.angle, s.border, s.locked = v["angle"] % 360, v["border"], v["locked"]
        return s

    def accept(self):
        v = self.values()
        if not self.image and not v["text"].strip():
            QMessageBox.information(self, "Stamp", "Choose an image or type some text.")
            return
        try:
            stamps.expand(v["text"])
        except ValueError as e:
            QMessageBox.warning(self, "Stamp", str(e))
            return
        super().accept()


class SheetPreview(QWidget):
    """Foaia la scară, ca în AutoCAD: cotele, marginile neimprimabile, pagina PDF și ce se pierde din ea."""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(380, 360)
        self.data = None

    def show_page(self, *data):
        self.data = data
        self.update()

    def layout_(self):
        """(scara ecranului, originea foii); încap și foaia, și partea de pagină care iese din ea."""
        sheet, _, (x, y, w, h), _ = self.data
        x0, y0, x1, y1 = min(0, x), min(0, y), max(sheet[0], x + w), max(sheet[1], y + h)
        room = QRectF(self.rect()).adjusted(34, 34, -14, -14)
        k = min(room.width() / (x1 - x0), room.height() / (y1 - y0))
        return k, room.center() - QPointF((x0 + x1) / 2 * k, (y0 + y1) / 2 * k)

    def paintEvent(self, _):
        if not self.data:
            return
        sheet, area, rect, image = self.data
        k, o = self.layout_()

        def box(x, y, w, h):
            return QRectF(o.x() + x * k, o.y() + y * k, w * k, h * k)
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        paper, inner, page = box(0, 0, *sheet), box(*area), box(*rect)
        p.fillRect(paper.translated(3, 4), QColor(0, 0, 0, 50))
        p.fillRect(paper, QColor("white"))
        lost, red = QPainterPath(), QColor(222, 40, 60)
        lost.addRect(page)
        keep = QPainterPath()
        keep.addRect(inner)
        lost = lost.subtracted(keep)

        def draw():
            if image is None:
                p.fillRect(page, QColor(236, 238, 246))
            else:
                p.drawImage(page, image)
        if any(printing.outside(rect, area)):       # ce nu se tipărește: șters și hașurat
            p.save()
            p.setClipPath(lost)
            p.fillRect(page, QColor("white"))
            p.setOpacity(.4)
            draw()
            p.setOpacity(1)
            p.fillRect(page, QColor(red.red(), red.green(), red.blue(), 38))
            p.fillRect(page, QBrush(QColor(red.red(), red.green(), red.blue(), 150), Qt.BrushStyle.BDiagPattern))
            p.restore()
        p.save()
        p.setClipRect(inner)
        draw()
        p.restore()
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(90, 80, 220), 1))
        p.drawRect(page)
        if max(abs(a - b) for a, b in zip((*area[:2], area[0] + area[2], area[1] + area[3]), (0, 0, *sheet))) > .3 * printing.MM:
            p.setPen(QPen(QColor(90, 90, 100), 1, Qt.PenStyle.DashLine))
            p.drawRect(inner)
        p.setPen(QPen(QColor(40, 40, 50), 1.4))
        p.drawRect(paper)
        # cotele foii
        ink = self.palette().windowText().color()
        p.setPen(QPen(ink, 1))
        top, left = min(paper.top(), page.top()) - 12, min(paper.left(), page.left()) - 12
        for a, b, text, turn in ((QPointF(paper.left(), top), QPointF(paper.right(), top), sheet[0], 0),
                                 (QPointF(left, paper.bottom()), QPointF(left, paper.top()), sheet[1], -90)):
            p.drawLine(a, b)
            for e in (a, b):
                p.drawLine(e + QPointF(-3, 3), e + QPointF(3, -3))
            p.save()
            p.translate((a + b) / 2)
            p.rotate(turn)
            p.drawText(QRectF(-80, -20, 160, 17), Qt.AlignmentFlag.AlignCenter, f"{text / printing.MM:.0f} mm")
            p.restore()


class PrintDialog(Form):
    """Formatele de hârtie vin din driverul imprimantei alese: standard, plotter și cele adăugate în Windows."""
    got = Signal(str, dict)
    sheet_got = Signal(object, object, str)
    image_got = Signal(object, object)

    def __init__(self, parent, sizes, page, printers, default, forms=None, path=None, password=None, pool=None):
        super().__init__(parent, "Print", [
            ("printer", "Printer", "choice", default, [(p, p) for p in printers]),
            ("pages", "Pages", "text", "", f"all {len(sizes)}, or e.g. 1-3, 7"),
            ("current", f"Current page only ({page + 1})", "bool", False),
            ("copies", "Copies", "int", 1, (1, 999)),
            ("scale_mode", "Size", "choice", "fit", [("fit", "Fit to paper"), ("actual", "Actual size (100%)"),
                                                       ("custom", "Custom scale")]),
            ("scale", "Percent", "float", 100.0, (5, 800)),
            ("paper", "Paper", "choice", "auto", [("auto", "Same as PDF page")]),
            ("pw", "Custom width (mm)", "float", 210.0, (10, 20000)),
            ("ph", "Custom height (mm)", "float", 297.0, (10, 20000)),
            ("orientation", "Orientation", "choice", "auto", [("auto", "Automatic, per page"),
                                                          ("portrait", "Portrait"), ("landscape", "Landscape")]),
            ("duplex", "Two-sided", "choice", "none", [("none", "No"), ("long", "Flip on long edge"),
                                                        ("short", "Flip on short edge")]),
            ("gray", "Black and white", "bool", False),
            ("dpi", "Quality (DPI)", "choice", 300, [(150, "150, draft"), (300, "300, normal"), (600, "600, fine")]),
            ("warn", "", "note", ""),
        ], "Print")
        self.sizes, self.page = sizes, page
        self.known = {default: forms} if forms else {}
        self.wish = None           # formatul cerut de un profil sau ales de utilizator
        self.w["paper"].setMaxVisibleItems(18)
        self.w["paper"].activated.connect(lambda _: setattr(self, "wish", self.w["paper"].currentData()))
        self.got.connect(self._got_forms)
        row = QHBoxLayout()
        self.prof = QComboBox()
        self.prof.addItems(["(no profile)", *sorted(printing.load_profiles())])
        self.prof.currentTextChanged.connect(self.load)
        b = QPushButton("Save Profile…")
        b.clicked.connect(self.store)
        row.addWidget(self.prof, 1)
        row.addWidget(b)
        self.form.insertRow(0, "Profile", StampDialog._wrap(row))
        self._build_preview(path, password, pool)
        for x in self.w.values():
            for sig in ("currentIndexChanged", "valueChanged", "textChanged", "toggled"):
                if hasattr(x, sig):
                    getattr(x, sig).connect(self.check)
                    break
        self.w["printer"].currentIndexChanged.connect(self.fill_papers)
        self.fill_papers()

    # ---------- previzualizare ----------

    def _build_preview(self, path, password, pool):
        self.path, self.password, self.pool = path, password, pool
        self.shown, self.images, self.asked = self.page, {}, None
        self.preview = SheetPreview()
        self.prev, self.next = QPushButton("‹", toolTip="Previous page"), QPushButton("›", toolTip="Next page")
        self.which = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.facts = QLabel(wordWrap=True, objectName="note")
        self.facts.setMinimumHeight(self.facts.fontMetrics().height() * 4)
        self.facts.setAlignment(Qt.AlignmentFlag.AlignTop)
        nav = QHBoxLayout()
        for b, step in ((self.prev, -1), (self.next, 1)):
            b.setAutoDefault(False)
            b.setFixedWidth(44)
            b.clicked.connect(lambda _=False, k=step: self.turn(k))
        nav.addWidget(self.prev)
        nav.addWidget(self.which, 1)
        nav.addWidget(self.next)
        side = QVBoxLayout()
        side.addWidget(self.preview, 1)
        side.addLayout(nav)
        side.addWidget(self.facts)
        self.body.setSpacing(24)
        self.body.addLayout(side, 1)
        self.probe = printing.SheetProbe(self.sheet_got.emit)
        self.sheet_got.connect(self._got_sheet)
        self.image_got.connect(self._got_image)
        self.finished.connect(lambda _: self.probe.stop())
        self.later = QTimer(self, singleShot=True, interval=120, timeout=self.refresh)
        room = self.screen().availableGeometry()
        self.resize(min(1060, room.width() - 60), min(700, room.height() - 80))

    def turn(self, step):
        try:
            pages = self.page_list()
        except ValueError:
            return
        at = pages.index(self.shown) if self.shown in pages else 0
        self.shown = pages[min(max(at + step, 0), len(pages) - 1)]
        self.refresh()

    def refresh(self):
        v = self.values()
        try:
            pages = self.page_list()
        except ValueError:
            return
        if not pages or not self.w["paper"].isEnabled():
            return
        if self.shown not in pages:
            self.shown = pages[0]
        at = pages.index(self.shown)
        self.prev.setEnabled(at > 0)
        self.next.setEnabled(at < len(pages) - 1)
        self.which.setText(f"Page {self.shown + 1}  ·  {at + 1} of {len(pages)}")
        q = (v["printer"], self.paper(), v["orientation"], v["gray"], v["duplex"], tuple(self.sizes[self.shown]))
        if q != self.asked:
            self.asked, self.sheet, self.trouble = q, None, ""
            self.probe.ask(q)
        key = self.shown, v["gray"]
        if self.pool and self.path and key not in self.images:
            self.images[key] = None

            def done(f):
                try:
                    self.image_got.emit(key, None if f.cancelled() or f.exception() else f.result())
                except RuntimeError:
                    pass  # dialogul s-a închis între timp
            self.pool.submit(printing.page_image, self.path, key[0], self.password, key[1]).add_done_callback(done)
        self._show_sheet()

    def _got_sheet(self, question, sheet, error):
        if question == self.asked:
            self.trouble = "" if sheet else error
            self.sheet = sheet or printing.nominal_sheet(question[1], self.forms(), question[5], question[2])
            self._show_sheet()

    def _got_image(self, key, r):
        if r:
            w, h, data, box = r
            self.images[key] = QImage(data, w, h, w * 3, QImage.Format.Format_RGB888).copy(), box
            while len(self.images) > 12:
                self.images.pop(next(iter(self.images)))
        self._show_sheet()

    def _show_sheet(self):
        """Aceeași așezare ca la tipărire: printing.placement cu foaia și marginile date de driver."""
        if self.sheet is None:
            self.facts.setText("Asking the printer about this sheet…")
            return
        v = self.values()
        (sheet, area), (pw, ph) = self.sheet, self.sizes[self.shown]
        rect, s = printing.placement(pw, ph, sheet, area, v["scale_mode"], v["scale"])
        image, box = self.images.get((self.shown, v["gray"])) or (None, None)
        self.preview.show_page(sheet, area, rect, image)

        def sides(cut):
            return ", ".join(f"{n} {c / printing.MM:.0f} mm" if c >= printing.MM else f"{n} under 1 mm"
                             for n, c in zip(("left", "top", "right", "bottom"), cut) if c)
        cut = printing.outside(rect, area)
        if not any(cut):
            verdict = "✓ The whole page is printed."
        elif image is None:
            verdict = "⚠ Outside the printable area: " + sides(cut)
        else:
            x, y, w, h = rect
            ink = printing.outside((x + box[0] * w, y + box[1] * h, (box[2] - box[0]) * w, (box[3] - box[1]) * h), area) \
                if box else (0, 0, 0, 0)
            verdict = "⚠ Content will be cut off: " + sides(ink) if any(ink) else \
                "✓ Nothing is lost: only blank margins fall outside (" + sides(cut) + ")."
        left, top = area[0], area[1]
        edge = [m / printing.MM for m in (left, top, sheet[0] - left - area[2], sheet[1] - top - area[3])]
        margins = f"The printer did not confirm this sheet: {self.trouble}" if self.trouble else \
            "Prints edge to edge" if max(edge) < .3 else \
            "Printer margins: left {:.1f}, top {:.1f}, right {:.1f}, bottom {:.1f} mm".format(*(max(0, e) for e in edge))
        self.facts.setText(f"{verdict}\nSheet: {printing.page_format(*sheet)}\n"
                           f"PDF page: {printing.page_format(pw, ph)}, printed at {s * 100:.4g}% = "
                           f"{rect[2] / printing.MM:.0f} × {rect[3] / printing.MM:.0f} mm\n{margins}")

    def fill_papers(self, *_):
        """Un driver lent (rețea, plotter) nu ține dialogul pe loc: formatele apar când răspunde."""
        name = self.w["printer"].currentData()
        if name in self.known:
            self._show_forms(self.known[name])
            return
        self._show_forms(None)
        if name:
            def ask():
                r = printing.printer_forms(name)
                try:
                    self.got.emit(name, r)
                except RuntimeError:
                    pass  # dialogul s-a închis între timp
            threading.Thread(target=ask, daemon=True).start()

    def _got_forms(self, name, forms):
        self.known[name] = forms
        if name == self.w["printer"].currentData():
            self._show_forms(forms)

    def forms(self):
        f = self.known.get(self.w["printer"].currentData())
        return f["forms"] if f else []

    def _show_forms(self, info):
        x = self.w["paper"]
        x.blockSignals(True)
        x.clear()
        if info is None:
            x.addItem("Reading formats from the printer…", "auto")
        else:
            x.addItem("Same as PDF page", "auto")
            forms = info["forms"] or [(n, *s) for n, s in printing.PAPERS.items()]
            for n, w, h in forms:
                x.addItem(f"{n}  ·  {w:g} × {h:g} mm", n)
            if info["custom"]:
                big = info["max"]
                x.addItem("Custom size…" + (f"  (up to {big[0]} × {big[1]} mm)" if big else ""), "custom")
            page = self.sizes[self.page]
            first = printing.best_form(page, forms, info["default"] or "A4")
            for want in (self.wish, first):
                if want is not None and x.findData(want) >= 0:
                    x.setCurrentIndex(x.findData(want))
                    break
        x.setEnabled(info is not None)
        x.blockSignals(False)
        self.check()

    def paper(self):
        v = self.values()
        return f"{v['pw']:g}x{v['ph']:g}" if v["paper"] == "custom" else v["paper"]

    def page_list(self):
        from ..core.docs import parse_pages
        v = self.values()
        return [self.page] if v["current"] else parse_pages(v["pages"], len(self.sizes))

    def check(self, *_):
        v = self.values()
        self.w["scale"].setEnabled(v["scale_mode"] == "custom")
        self.w["pages"].setEnabled(not v["current"])
        for k in ("pw", "ph"):
            self.form.setRowVisible(self.w[k], v["paper"] == "custom")
        ready = self.w["paper"].isEnabled()
        try:
            msgs = printing.preflight(self.sizes, self.page_list(), self.paper(), v["scale_mode"], v["scale"],
                                      self.forms())
            self.ok.setEnabled(bool(v["printer"]) and ready)
        except ValueError as e:
            msgs = [str(e)]
            self.ok.setEnabled(False)
        self.w["warn"].setText("\n".join("⚠ " + m for m in msgs))
        self.later.start()

    def load(self, name):
        for k, val in printing.load_profiles().get(name, {}).items():
            x = self.w.get(k)
            if k == "paper":
                size = printing.paper_mm(val) if val not in printing.PAPERS else None
                self.wish = "custom" if size and "x" in val else val
                if self.wish == "custom":
                    self.w["pw"].setValue(size[0])
                    self.w["ph"].setValue(size[1])
                self.fill_papers()
                continue
            if isinstance(x, QComboBox) and x.findData(val) >= 0:
                x.setCurrentIndex(x.findData(val))
            elif isinstance(x, (QSpinBox, QDoubleSpinBox)):
                x.setValue(val)
            elif isinstance(x, QCheckBox):
                x.setChecked(val)

    def job(self, path, password=None):
        v = self.values()
        return printing.PrintJob(path=path, password=password, pages=self.page_list(), paper=self.paper(), **{
            k: v[k] for k in ("printer", "copies", "scale_mode", "scale", "orientation", "duplex", "gray", "dpi")})

    def store(self):
        name, ok = QInputDialog.getText(self, "Print Profile", "Name:")
        if ok and name.strip():
            try:
                printing.save_profile(name.strip(), self.job(""))
            except ValueError as e:
                QMessageBox.warning(self, "Profile", str(e))
                return
            if self.prof.findText(name.strip()) < 0:
                self.prof.addItem(name.strip())
