# SPDX-FileCopyrightText: 2026 colathearchitect
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fereastra principală: file, bară de unelte, miniaturi, document, panou de unelte, ecran de start."""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

from PySide6.QtCore import QUrl, QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QDesktopServices, QAction, QColor, QGuiApplication, QIcon, QImage, QKeySequence, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
                               QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu,
                               QMessageBox, QProgressBar, QPushButton, QScrollArea, QStackedWidget, QToolButton,
                               QVBoxLayout, QWidget)

from .. import DONATE, __version__
from ..core import docs, paths, printing, stamps, tools, winassoc
from ..core.docs import IMAGE_EXT, NeedPassword, parse_pages
from ..core.jobs import Cancelled, Jobs
from ..core.session import Session
from . import dialogs, glass
from .about import About
from .extra import Extra
from .tabs import TabStrip
from .theme import theme
from .viewer import FULL, Viewer

LOGO = str(Path(__file__).with_name("logo.png"))
SIDE_L, SIDE_R, BAR_H, M = 184, 250, 54, 6    # lățimile panourilor, înălțimea barei, spațiul din jur


def _find_tools(text):
    """Uneltele care conțin toate cuvintele scrise; întâi cele care le au chiar în nume."""
    q = text.lower().split()
    hits = [t for t in TOOLS if all(w in f"{t[1]} {t[3]} {t[5]}".lower() for w in q)]
    return [t[0] for t in sorted(hits, key=lambda t: not all(w in t[1].lower() for w in q))]



class Stage(QWidget):
    """Documentul pe toată suprafața, cu bara și panourile de sticlă plutind deasupra."""

    def build(self, view, bar, left, right):
        self.view, self.bar, self.left, self.right = view, bar, left, right
        view.lower()
        self.setMinimumWidth(bar.minimumSizeHint().width() + 2 * M)

    def resizeEvent(self, _):
        self.place()

    def place(self):
        w, h, e = self.width(), self.height(), glass.EDGE
        self.view.setGeometry(0, 0, w, h)
        if self.view.solo:
            return
        self.bar.setGeometry(M, 0, w - 2 * M, BAR_H + 2 * e)
        top, room = BAR_H + e, h - BAR_H - e - M
        self.left.setGeometry(M, top, SIDE_L + 2 * e, room)
        need = self.right.need() + 2 * e
        self.right.setGeometry(w - SIDE_R - 2 * e - M - 8, top, SIDE_R + 2 * e, min(room, need))
        side = 2 * M + e
        self.view.set_insets(0 if self.left.isHidden() else SIDE_L + side, BAR_H + e,
                             0 if self.right.isHidden() else SIDE_R + side + 8, 0)


class FullBar(QFrame):
    """Butoanele de pe ecranul complet; se ascund singure când mouse-ul stă."""

    def __init__(self, view, leave):
        super().__init__(view, objectName="fullbar")
        self.view = view
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 5, 8, 5)

        def btn(code, tip, fn, text=""):
            b = QToolButton(toolTip=tip, text=text, focusPolicy=Qt.FocusPolicy.NoFocus)
            ic = QIcon(theme.pixmap(code, "#ffffff"))
            ic.addPixmap(theme.pixmap(code, "#6d6885"), QIcon.Mode.Disabled)
            b.setIcon(ic)
            b.setIconSize(QSize(20, 20))
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon if text else Qt.ToolButtonStyle.ToolButtonIconOnly)
            b.clicked.connect(lambda *_: fn())
            return b
        self.prev = btn(0xE76B, "Previous page (Left)", lambda: view.go_to(view.page - 1))
        self.label = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.label.setMinimumWidth(80)
        self.next = btn(0xE76C, "Next page (Right, Space or click)", lambda: view.go_to(view.page + 1))
        self.leave = btn(0xE73F, "Exit full screen (Esc)", leave)
        for w in (self.prev, self.label, self.next, self.leave):
            lay.addWidget(w)
        self.timer = QTimer(self, singleShot=True, interval=2500)
        self.timer.timeout.connect(self.rest)
        view.soloMoved.connect(self.wake)
        view.pageChanged.connect(self.refresh)
        self.hide()

    def refresh(self, *_):
        if self.view.solo:
            i, n = self.view.page, len(self.view.sizes)
            self.label.setText(f"{i + 1} / {n}")
            self.prev.setEnabled(i > 0)
            self.next.setEnabled(i < n - 1)
            self.place()

    def place(self):
        self.adjustSize()
        self.move((self.view.width() - self.width()) // 2, self.view.height() - self.height() - 24)

    def wake(self):
        if self.view.solo:
            self.view.viewport().setCursor(Qt.CursorShape.ArrowCursor)
            self.place()
            self.show()
            self.raise_()
            self.timer.start()

    def rest(self):
        if self.underMouse():
            self.timer.start()
        elif self.view.solo:
            self.hide()
            self.view.viewport().setCursor(Qt.CursorShape.BlankCursor)


class Thumbs(QListWidget):
    reordered = Signal(list)
    visibleChanged = Signal(list)

    def __init__(self):
        super().__init__(objectName="thumbs", viewMode=QListWidget.ViewMode.IconMode,
                         movement=QListWidget.Movement.Snap, resizeMode=QListWidget.ResizeMode.Adjust,
                         uniformItemSizes=True, flow=QListWidget.Flow.LeftToRight,
                         selectionMode=QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setIconSize(QSize(118, 158))
        self.setGridSize(QSize(148, 196))
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.timer = QTimer(self, singleShot=True, interval=30)
        self.timer.timeout.connect(self.emit_visible)
        self.verticalScrollBar().valueChanged.connect(lambda: self.timer.start())

    def fill(self, n):
        self.clear()
        blank = QPixmap(118, 158)
        blank.fill(QColor(theme.c["thumb"]))
        ic = QIcon(blank)
        for i in range(n):
            self.addItem(QListWidgetItem(ic, str(i + 1)))
        self.timer.start()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.timer.start()

    def emit_visible(self):
        if not self.count():
            return
        per = max(1, self.viewport().width() // self.gridSize().width())
        top = self.verticalScrollBar().value() // self.gridSize().height() * per
        rows = self.viewport().height() // self.gridSize().height() + 3
        self.visibleChanged.emit(list(range(max(0, top - per), min(self.count(), top + rows * per))))

    def selected(self):
        return sorted(self.row(i) for i in self.selectedItems())

    def dropEvent(self, e):
        moved, pos = self.selected(), e.position().toPoint()
        it, target = self.itemAt(pos), self.count()
        if it:
            r = self.visualItemRect(it)
            single = self.viewport().width() < 2 * self.gridSize().width()
            target = self.row(it) + (pos.y() > r.center().y() if single else pos.x() > r.center().x())
        e.setDropAction(Qt.DropAction.IgnoreAction)
        e.accept()
        rest = [i for i in range(self.count()) if i not in set(moved)]
        cut = sum(1 for i in rest if i < target)
        order = rest[:cut] + moved + rest[cut:]
        if order != list(range(self.count())):
            self.reordered.emit(order)


class Toast(QFrame):
    """Mesaje și progres, plutind peste document."""

    def __init__(self, parent, stop):
        super().__init__(parent, objectName="toast")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 10, 12, 10)
        lay.setSpacing(12)
        self.label = QLabel()
        self.bar = QProgressBar(textVisible=False)
        self.bar.setFixedWidth(180)
        self.stop = QPushButton("Stop")
        self.stop.clicked.connect(stop)
        for w in (self.label, self.bar, self.stop):
            lay.addWidget(w)
        self.timer = QTimer(self, singleShot=True, interval=5500)
        self.timer.timeout.connect(self.hide)
        self.hide()

    def say(self, text, busy=False):
        self.label.setText(text)
        self.bar.setVisible(busy)
        self.stop.setVisible(busy)
        self.timer.stop()
        if text:
            if not busy:
                self.timer.start()
            self.show()
            self.raise_()
        else:
            self.hide()
        self.place()

    def place(self):
        self.adjustSize()
        p = self.parentWidget()
        self.move((p.width() - self.width()) // 2, p.height() - self.height() - 26)


TOOLS = [  # cheie, text, pictogramă, descriere, are nevoie de document, grup
    ("text", "Text Box", 0xE8E9, "Drag a rectangle and type", True, "EDIT"),
    ("edit", "Edit Text", 0xE70F, "Click a line to change it", True, "EDIT"),
    ("highlight", "Highlight", 0xE7E6, "Drag over text to mark it", True, "EDIT"),
    ("note", "Comment", 0xE90A, "Click-drag a spot and write a note", True, "EDIT"),
    ("stamp", "Stamp", 0xEE56, "Signature image, or text with date and number", True, "EDIT"),
    ("qr", "QR Code", 0xED14, "Turn a text or link into a QR code on the page", True, "EDIT"),
    ("form", "Fill Form", 0xE9D5, "Type into the fields of a PDF form", True, "EDIT"),
    ("headfoot", "Page Numbers, Header", 0xE8EC, "Page numbers, header and footer", True, "EDIT"),
    ("watermark", "Watermark", 0xEB42, "Transparent text across the pages", True, "EDIT"),
    ("redact", "Redact", 0xED60, "Permanently removes the content of an area, not just covers it", True, "EDIT"),
    ("delimg", "Delete Image", 0xE75C, "Click an image to remove it", True, "EDIT"),
    ("ocr", "Recognize Text (OCR)", 0xE8D2, "Make scans searchable and copyable", True, "EDIT"),
    ("rotate", "Rotate", 0xE7AD, "The pages selected on the left, or the current one", True, "PAGES"),
    ("delete", "Delete Pages", 0xE74D, "The pages selected on the left, or the current one", True, "PAGES"),
    ("extract", "Extract Pages", 0xE8C8, "Save the selected pages as a new PDF", True, "PAGES"),
    ("blank", "Remove Blank Pages", 0xE7C3, "Finds blank pages, scanned ones too", True, "PAGES"),
    ("crop", "Crop", 0xE7A8, "Trim margins, automatically or in mm", True, "PAGES"),
    ("resize", "Change Page Size", 0xE740, "Bring all pages to A4, A3 and so on", True, "PAGES"),
    ("halve", "Halve Double Pages", 0xE89A, "Scanned books: one page from each side", True, "PAGES"),
    ("merge", "Merge PDFs", 0xE8A9, "Combine PDFs and images into one file", False, "PAGES"),
    ("split", "Split PDF", 0xE8C6, "Every N pages or by ranges", True, "PAGES"),
    ("nup", "Pages per Sheet", 0xF0E2, "2, 4, 6, 9 or 16 pages on a sheet", True, "PRINT LAYOUT"),
    ("booklet", "Booklet", 0xE82D, "Print two-sided, fold, done", True, "PRINT LAYOUT"),
    ("poster", "Poster", 0xE9A6, "Enlarge a page over several sheets", True, "PRINT LAYOUT"),
    ("overlay", "Letterhead / Overlay", 0xE81E, "Put another PDF behind or on top", True, "PRINT LAYOUT"),
    ("recolor", "Change Colors", 0xE790, "Grayscale, CMYK or inverted", True, "PRINT LAYOUT"),
    ("convert", "Convert to PDF", 0xE8AB, "Word, Excel, PowerPoint, text, web page, EPUB and images", False, "CONVERT"),
    ("i2p", "Images to PDF", 0xEB9F, "JPG, PNG or TIFF into one PDF", False, "CONVERT"),
    ("word", "PDF to Word", 0xE8A5, "An editable .docx document", True, "CONVERT"),
    ("excel", "Tables to Excel", 0xE80A, "Every table on its own sheet", True, "CONVERT"),
    ("p2i", "PDF to Images", 0xE8B9, "Each page as PNG, JPG or TIFF", True, "CONVERT"),
    ("images", "Extract Images", 0xE91B, "Save the pictures inside the document", True, "CONVERT"),
    ("text_out", "PDF to Text", 0xE8E4, "Plain text, Markdown or web page", True, "CONVERT"),
    ("compress", "Compress PDF", 0xE73F, "A smaller file, easy to email", True, "DOCUMENT"),
    ("enhance", "Enhance with AI", 0xE945, "Cleaner scans and sharper images", False, "DOCUMENT"),
    ("protect", "Protect with Password", 0xE72E, "AES-256 password and permissions", True, "DOCUMENT"),
    ("flatten", "Flatten", 0xE8FD, "Make forms and comments permanent", True, "DOCUMENT"),
    ("bookmarks", "Bookmarks", 0xE8A4, "Edit the table of contents", True, "DOCUMENT"),
    ("props", "Properties", 0xE946, "Title, author and file details", True, "DOCUMENT"),
    ("compare", "Compare Versions", 0xE8F4, "Two versions side by side, with differences framed", True, "DOCUMENT"),
    ("find_all", "Search in Folder", 0xE721, "Find a text in all PDFs of a folder", False, "DOCUMENT"),
    ("nest", "Fit on Plotter Roll", 0xECA5, "Arranges drawings of any size to use the least paper", False, "LEET TOOLS"),
    ("estimate", "Print Cost", 0xE8EF, "Formats, m\u00b2, ink coverage and price before you print", True, "LEET TOOLS"),
    ("privacy", "Check Before Sending", 0xEA18, "Finds ID numbers, IBANs, hidden text and data, and removes them", True, "LEET TOOLS"),
    ("smart", "Split a Scanned Stack", 0xE99A, "Separates invoices and contracts, and names each file", True, "LEET TOOLS"),
    ("traceable", "Traceable Copies", 0xE928, "A coded copy for each person, to find the source of a leak", True, "LEET TOOLS"),
    ("identify", "Whose Copy Is This?", 0xE77B, "Reads the code of a traceable copy", False, "LEET TOOLS"),
]
MODES = ("text", "edit", "highlight", "note", "redact", "delimg")
HOME_TOOLS = ("ocr", "stamp", "merge", "split", "compress", "convert", "p2i", "enhance", "nest", "privacy", "smart", "traceable")


class Window(Extra, QMainWindow):
    progress = Signal(int, int, str)
    finished = Signal(object, object, object, bool)

    def __init__(self):
        super().__init__()
        self.remove_on_exit = False
        self.setWindowTitle("LeetPDF")
        self.setWindowIcon(QIcon(LOGO))
        self.resize(1400, 900)
        self.setMinimumSize(860, 560)
        self.setAcceptDrops(True)
        self.tabs: list[Session] = []
        self.s: Session | None = None
        self.busy = False
        self.after_load = None
        self.previews: dict = {}
        self.lines_wanted: set = set()
        self.jobs = Jobs(lambda *a: self.progress.emit(*a))
        self.progress.connect(self._progress)
        self.finished.connect(self._finished)
        self.jobs.submit(os.getpid)       # procesele pornesc din timp: prima deschidere e rapidă
        self.jobs.pool.submit(os.getpid)

        self.work = Stage()
        self.view = Viewer(self.work)
        self.view.stamp_pixmap = self._stamp_pixmap
        self.view.pageChanged.connect(self._page_changed)
        self.view.zoomChanged.connect(lambda z: self.zoom_btn.setText(f"{z / FULL * 100:.0f}%"))
        self.view.previewReady.connect(self._thumb)
        self.view.areaSelected.connect(self._area)
        self.view.pointClicked.connect(self._point)
        self.view.lineClicked.connect(self._edit_line)
        self.view.needLines.connect(self._load_lines)
        self.view.stampsEdited.connect(self._commit_stamps)
        self.view.stampMenu.connect(self._stamp_menu)
        self.view.stampOpened.connect(self.stamp_properties)
        self.actions_by_key = {
            "ocr": self.ocr, "stamp": self.add_stamp, "rotate": lambda: self.rotate(90), "delete": self.delete_pages,
            "extract": self.extract, "merge": self.merge, "split": self.split, "compress": self.compress,
            "i2p": self.images_to_pdf, "p2i": self.pdf_to_images, "enhance": self.enhance,
            **self.extra_actions(),
            **{m: (lambda m=m: self.set_mode("select" if self.view.mode == m else m)) for m in MODES}}

        self.strip = TabStrip()
        self.strip.activated.connect(lambda i: self.activate(self.tabs[i] if i >= 0 else None))
        self.strip.closed.connect(lambda i: self.close_tab(self.tabs[i]))
        self.strip.moved.connect(self._move_tab)
        self.strip.newTab.connect(self.open_dialog)
        root = glass.Wall(objectName="root")
        lay = QVBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.strip)
        self.stack = QStackedWidget()
        self._build_work()
        self.home = QWidget(objectName="home")
        self._build_home()
        self.stack.addWidget(self.home)
        self.stack.addWidget(self.work)
        lay.addWidget(self.stack, 1)
        self.setCentralWidget(root)
        self.toast = Toast(root, self.jobs.cancel.set)
        root.installEventFilter(self)
        self._shortcuts()
        self._update()
        QGuiApplication.styleHints().colorSchemeChanged.connect(lambda _: theme.choice == "auto" and self._retheme())
        threading.Thread(target=paths.prune_cache, daemon=True).start()

    def eventFilter(self, obj, e):
        if e.type() == QEvent.Type.Resize:
            self.toast.place()
        return super().eventFilter(obj, e)

    def say(self, text):
        if not self.busy:
            self.toast.say(text)

    # ---------- construcția interfeței ----------

    def _build_work(self):
        bar = glass.Glass(self.work, self.view, "bar")
        t = QHBoxLayout(bar)
        t.setContentsMargins(12, 4, 12, 4)
        t.setSpacing(3)

        def btn(text, code, fn, keys=(), label=False, check=False):
            a = QAction(text, self, checkable=check)
            theme.bind(a, code)
            a.triggered.connect(lambda *_: fn())
            if keys:
                a.setShortcuts([QKeySequence(k) for k in keys])
                a.setToolTip(f"{text} ({keys[0]})")
            self.addAction(a)
            b = QToolButton()
            b.setDefaultAction(a)
            b.setIconSize(QSize(19, 19))
            if label:
                b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
                a.setIconText(" " + text)
            t.addWidget(b)
            return a

        def sep():
            f = QFrame(objectName="sep")
            f.setFixedSize(1, 24)
            t.addSpacing(5)
            t.addWidget(f)
            t.addSpacing(5)
        self.a_left = btn("Page Thumbnails", 0xE8A4, lambda: self._toggle(self.leftp), ("F4",), check=True)
        sep()
        self.a_save = btn("Save", 0xE74E, self.save, ("Ctrl+S",), True)
        self.a_saveas = btn("Save As", 0xE792, self.save_as, ("Ctrl+Shift+S",))
        self.a_print = btn("Print", 0xE749, self.print_, ("Ctrl+P",), True)
        sep()
        self.a_undo = btn("Undo", 0xE7A7, lambda: self.history(-1), ("Ctrl+Z",))
        self.a_redo = btn("Redo", 0xE7A6, lambda: self.history(1), ("Ctrl+Y", "Ctrl+Shift+Z"))
        sep()
        self.a_select = btn("Select", 0xE8B0, lambda: self.set_mode("select"), ("V",), check=True)
        self.a_hand = btn("Hand: move the page", 0xE7C2, lambda: self.set_mode("hand"), ("H",), check=True)
        t.addStretch()
        self.a_prev = btn("Previous page", 0xE70E, lambda: self.view.go_to(self.view.page - 1), ("Ctrl+PgUp",))
        self.page_edit = QLineEdit(objectName="field", alignment=Qt.AlignmentFlag.AlignCenter)
        self.page_edit.setFixedWidth(56)
        self.page_edit.returnPressed.connect(self._jump)
        t.addWidget(self.page_edit)
        self.page_total = QLabel()
        t.addWidget(self.page_total)
        self.page_size = QLabel(objectName="muted", toolTip="Size of the current page")
        self.page_size.setMinimumWidth(150)
        self.page_size.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.a_next = btn("Next page", 0xE70D, lambda: self.view.go_to(self.view.page + 1), ("Ctrl+PgDown",))
        t.addWidget(self.page_size)
        sep()
        self.a_out = btn("Zoom out", 0xE738, lambda: self.view.set_zoom(self.view.zoom / 1.2), ("Ctrl+-",))
        self.zoom_btn = QToolButton(text="100%", popupMode=QToolButton.ToolButtonPopupMode.InstantPopup)
        self.zoom_btn.setMinimumWidth(58)
        m = QMenu(self)
        for text, z, fit, key in (("Fit width", 1, "width", "Ctrl+2"), ("Fit page", 1, "page", "Ctrl+0"),
                                  ("Actual size, 100%", 1, None, "Ctrl+1"), ("50%", .5, None, None),
                                  ("150%", 1.5, None, None), ("200%", 2, None, None), ("400%", 4, None, None)):
            a = m.addAction(text)
            a.triggered.connect(lambda *_, z=z, f=fit: self.view.set_zoom(z * FULL, f))
            if key:
                a.setShortcut(key)
                self.addAction(a)
        self.zoom_btn.setMenu(m)
        t.addWidget(self.zoom_btn)
        self.a_in = btn("Zoom in", 0xE710, lambda: self.view.set_zoom(self.view.zoom * 1.2), ("Ctrl+=", "Ctrl++"))
        t.addStretch()
        self.find = QLineEdit(objectName="field", placeholderText="Find in document", clearButtonEnabled=True)
        self.find.setFixedWidth(220)
        self.find.returnPressed.connect(self.search)
        t.addWidget(self.find)
        self.find_info = QLabel()
        t.addWidget(self.find_info)
        self.a_fprev = btn("Previous result", 0xE70E, lambda: self._next_hit(-1), ("Shift+F3",))
        self.a_fnext = btn("Next result", 0xE70D, lambda: self._next_hit(1), ("F3",))
        sep()
        self.a_full = btn("Full screen", 0xE740, self.full_screen, ("F11",))
        self.a_theme = btn("Light / dark theme", 0xE793, self._toggle_theme)
        self.a_right = btn("Tools", 0xE90D, lambda: self._toggle(self.rightp), ("Shift+F4",), check=True)

        self.thumbs = Thumbs()
        self.thumbs.itemClicked.connect(lambda it: self.view.go_to(self.thumbs.row(it)))
        self.thumbs.visibleChanged.connect(self.view.want_thumbs)
        self.thumbs.reordered.connect(self._reorder)
        self.thumbs.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.thumbs.customContextMenuRequested.connect(self._thumb_menu)
        self.leftp = glass.Glass(self.work, self.view, "leftPanel")
        ll = QVBoxLayout(self.leftp)
        ll.setContentsMargins(12, 0, 3, 10)
        ll.setSpacing(0)
        ll.addWidget(QLabel("PAGES", objectName="group"))
        ll.addWidget(self.thumbs)

        panel = QWidget(objectName="panel")
        pl = QVBoxLayout(panel)
        pl.setContentsMargins(8, 0, 8, 8)
        pl.setSpacing(1)
        self.tool, last, heads = {}, None, {}
        find = QLineEdit(objectName="field", placeholderText="Find a tool", clearButtonEnabled=True)
        find.textChanged.connect(self._filter_tools)
        self.tool_find, self.tool_heads = find, heads
        for key, text, code, tip, _, group in TOOLS:
            if group != last:
                heads[group] = QLabel(group, objectName="group")
                pl.addWidget(heads[group])
                last = group
            b = QPushButton("  " + text, objectName="tool", checkable=key in MODES, toolTip=tip)
            theme.bind(b, code, "accent")
            b.setIconSize(QSize(18, 18))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda *_, k=key: self.actions_by_key[k]())
            pl.addWidget(b)
            self.tool[key] = b
        pl.addStretch()
        area = QScrollArea(widgetResizable=True, objectName="panelArea",
                           horizontalScrollBarPolicy=Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(panel)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.viewport().setAutoFillBackground(False)
        self.rightp = glass.Glass(self.work, self.view, "rightPanel")
        self.rightp.need = lambda: panel.sizeHint().height() + 60 + 46
        rl = QVBoxLayout(self.rightp)
        rl.setContentsMargins(3, 10, 3, 4)
        fr = QHBoxLayout()
        fr.setContentsMargins(9, 0, 9, 0)
        fr.addWidget(find)
        rl.addLayout(fr)
        rl.addWidget(area)
        brand = QHBoxLayout()  # sub unelte, mereu vizibil, fără să ia loc filelor
        brand.setContentsMargins(0, 7, 0, 7)
        brand.setSpacing(9)
        dpr = self.devicePixelRatioF()
        pm = QPixmap(LOGO).scaled(round(26 * dpr), round(26 * dpr), Qt.AspectRatioMode.KeepAspectRatio,
                                  Qt.TransformationMode.SmoothTransformation)
        pm.setDevicePixelRatio(dpr)
        self.brand = QLabel("LeetPDF", objectName="brand")
        mark = QLabel()
        mark.setPixmap(pm)
        brand.addStretch()
        brand.addWidget(mark)
        brand.addWidget(self.brand)
        brand.addStretch()
        corner = QGridLayout()      # versiunea stă în colț, fără să mute numele din mijloc
        corner.setContentsMargins(0, 0, 11, 0)
        corner.addLayout(brand, 0, 0)
        self.version = QLabel(f"v{__version__}", objectName="version")
        corner.addWidget(self.version, 0, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        rl.addLayout(corner)
        self.work.build(self.view, bar, self.leftp, self.rightp)
        self.fullbar = FullBar(self.view, self.leave_full)
        self.view.soloLeft.connect(self.leave_full)

    def _filter_tools(self, text):
        hits, seen = set(_find_tools(text)), set()
        for key, _, _, _, _, group in TOOLS:
            hit = key in hits
            self.tool[key].setVisible(hit)
            if hit:
                seen.add(group)
        for g, label in self.tool_heads.items():
            label.setVisible(g in seen)
        QTimer.singleShot(0, self.work.place)

    def _build_home(self):
        outer = QVBoxLayout(self.home)
        outer.setContentsMargins(0, 0, 0, 0)
        area = QScrollArea(widgetResizable=True, objectName="homeArea", frameShape=QFrame.Shape.NoFrame)
        outer.addWidget(area)
        self.donate = QPushButton("Donate if you want, or don\u2019t, idc.", objectName="ghost", toolTip=DONATE)
        theme.bind(self.donate, 0xEB51, "accent")
        self.donate.setCursor(Qt.CursorShape.PointingHandCursor)
        self.donate.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(DONATE)))  # numai la click, în browser
        self.about = QPushButton("About", objectName="ghost", toolTip="Version, license, uninstall")
        self.about.setCursor(Qt.CursorShape.PointingHandCursor)
        self.about.clicked.connect(lambda: About(self).exec())
        foot = QHBoxLayout()
        foot.addStretch()
        foot.addWidget(self.donate)
        foot.addWidget(self.about)
        foot.addStretch()
        outer.addLayout(foot)
        self.author = QLabel("Made by colathearchitect", objectName="cardText")
        last = QGridLayout()
        last.setContentsMargins(14, 0, 14, 0)
        last.addWidget(self.author, 0, 0, Qt.AlignmentFlag.AlignHCenter)
        self.home_version = QLabel(f"v{__version__}", objectName="version")
        last.addWidget(self.home_version, 0, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom)
        outer.addLayout(last)
        outer.addSpacing(8)
        page = QWidget(objectName="home")
        area.setWidget(page)
        area.viewport().setAutoFillBackground(False)
        page.setAutoFillBackground(False)
        row = QHBoxLayout(page)
        col = QWidget(maximumWidth=980)
        row.addStretch(1)
        row.addWidget(col, 20)
        row.addStretch(1)
        lay = QVBoxLayout(col)
        lay.setContentsMargins(28, 44, 28, 36)
        lay.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(16)
        logo = QLabel()
        pm = QPixmap(LOGO).scaled(128, 128, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        pm.setDevicePixelRatio(2)
        logo.setPixmap(pm)
        head.addWidget(logo)
        texts = QVBoxLayout()
        texts.addWidget(QLabel("LeetPDF", objectName="h1"))
        texts.addWidget(QLabel("Drop files here to open them. Everything stays on your computer.", objectName="muted"))
        head.addLayout(texts)
        head.addStretch()
        th = QToolButton(toolTip="Light / dark theme", autoRaise=True)
        theme.bind(th, 0xE793)
        th.setIconSize(QSize(19, 19))
        th.clicked.connect(self._toggle_theme)
        head.addWidget(th)
        b = QPushButton("Open PDF", objectName="primary")
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(self.open_dialog)
        head.addWidget(b)
        lay.addLayout(head)
        lay.addSpacing(18)
        lay.addWidget(self._default_banner())
        top = QHBoxLayout()
        top.addWidget(QLabel("Tools", objectName="h2"))
        top.addStretch()
        self.home_find = QLineEdit(objectName="field", placeholderText="Find a tool", clearButtonEnabled=True)
        self.home_find.setMinimumWidth(300)
        self.home_find.setMinimumHeight(32)
        top.addWidget(self.home_find)
        lay.addLayout(top)
        cards, rows = {}, {}
        grid = QGridLayout()
        grid.setSpacing(12)
        info = {t[0]: t for t in TOOLS}
        for n, key in enumerate(HOME_TOOLS):
            _, text, code, tip, need, _ = info[key]
            c = QPushButton(objectName="card")
            c.setCursor(Qt.CursorShape.PointingHandCursor)
            c.setMinimumHeight(118)
            cl = QVBoxLayout(c)
            cl.setContentsMargins(16, 14, 14, 12)
            ic = QToolButton()
            ic.setStyleSheet("border:0;background:transparent;padding:0")
            ic.setIconSize(QSize(24, 24))
            theme.bind(ic, code, "accent")
            title = QLabel(text, objectName="cardTitle", wordWrap=True)
            desc = QLabel(tip, objectName="cardText", wordWrap=True)
            for w in (ic, title, desc):
                w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                cl.addWidget(w)
            cl.addStretch()
            c.clicked.connect(lambda *_, k=key, need=need: self._from_home(k, need))
            grid.addWidget(c, n // 4, n % 4)
            cards[key] = c
        for k in range(4):
            grid.setColumnStretch(k, 1)
        lay.addLayout(grid)
        more = QPushButton(f"Show all {len(TOOLS)} tools", objectName="ghost")
        more.setCursor(Qt.CursorShape.PointingHandCursor)
        lay.addWidget(more, 0, Qt.AlignmentFlag.AlignHCenter)
        rest = QWidget()
        rg = QGridLayout(rest)
        rg.setContentsMargins(0, 0, 0, 0)
        rg.setHorizontalSpacing(12)
        rg.setVerticalSpacing(1)
        for n, t in enumerate(t for t in TOOLS if t[0] not in HOME_TOOLS):
            b = QPushButton("  " + t[1], objectName="recent", toolTip=t[3])
            theme.bind(b, t[2], "accent2")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda *_, k=t[0], need=t[4]: self._from_home(k, need))
            rg.addWidget(b, n // 4, n % 4)
            rows[t[0]] = b
        for k in range(4):
            rg.setColumnStretch(k, 1)
        rest.hide()
        none = QLabel("No tool found. Try another word.", objectName="muted")
        none.hide()

        def toggle():
            rest.setVisible(rest.isHidden())
            more.setText(f"Show all {len(TOOLS)} tools" if rest.isHidden() else "Show fewer tools")
        more.clicked.connect(toggle)
        self.more_tools = more
        lay.addWidget(rest)
        lay.addWidget(none)
        self.home_tools = {**cards, **rows}

        def search(text):
            """Cât timp e scris ceva se văd numai uneltele potrivite, din toate; golit, ecranul revine cum era."""
            hits = _find_tools(text)
            for box, layout in ((cards, grid), (rows, rg)):
                for b in box.values():
                    layout.removeWidget(b)
                    b.setVisible(False)
                for n, key in enumerate(k for k in (hits if text.strip() else box) if k in box):
                    layout.addWidget(box[key], n // 4, n % 4)
                    box[key].setVisible(True)
            on = bool(text.strip())
            more.setVisible(not on)
            rest.setVisible(any(k in rows for k in hits) if on else "fewer" in more.text())
            none.setVisible(on and not hits)
        self.home_find.textChanged.connect(search)

        def first():
            hits = _find_tools(self.home_find.text())
            if self.home_find.text().strip() and hits:
                self.home_tools[hits[0]].click()
        self.home_find.returnPressed.connect(first)
        lay.addSpacing(14)
        self.recent_title = QLabel("Recent", objectName="h2")
        self.forget = QPushButton("Clear history", objectName="ghost",
                                  toolTip="Clears the recent list and deletes the saved page images.\n"
                                          "Your PDF files, stamps and settings are kept.")
        self.forget.setCursor(Qt.CursorShape.PointingHandCursor)
        self.forget.clicked.connect(self.clear_history)
        row = QHBoxLayout()
        row.addWidget(self.recent_title)
        row.addStretch()
        row.addWidget(self.forget)
        lay.addLayout(row)
        self.recent_box = QVBoxLayout()
        self.recent_box.setSpacing(1)
        lay.addLayout(self.recent_box)
        lay.addStretch()
        self._fill_recent()

    def _default_banner(self):
        """Invitația de a face LeetPDF aplicația implicită; dispare când este deja sau când e refuzată."""
        self.banner = QFrame(objectName="banner")
        r = QHBoxLayout(self.banner)
        r.setContentsMargins(18, 12, 12, 12)
        texts = QVBoxLayout()
        texts.setSpacing(1)
        texts.addWidget(QLabel("Open every PDF with LeetPDF", objectName="cardTitle"))
        texts.addWidget(QLabel("In the Windows page that opens, click \"Set default\" or choose LeetPDF next to .pdf",
                               objectName="cardText"))
        r.addLayout(texts, 1)
        no = QPushButton("Not now", objectName="ghost")
        no.clicked.connect(self._banner_off)
        yes = QPushButton("Set as Default", objectName="primary")
        yes.clicked.connect(self.make_default)
        for b in (no, yes):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            r.addWidget(b)
        self._check_default()
        return self.banner

    def _banner_off(self):
        paths.save_json("setari.json", {**paths.load_json("setari.json", {}), "fara_implicit": True})
        self.banner.hide()

    def _check_default(self):
        self.banner.setVisible(winassoc.gui_exe() is not None and not winassoc.is_default()
                               and not paths.load_json("setari.json", {}).get("fara_implicit"))

    def make_default(self):
        """Windows cere ca alegerea finală să fie făcută de utilizator, în Settings."""
        exe = winassoc.gui_exe()
        if not exe:
            QMessageBox.information(self, "LeetPDF", "Available only in the packaged application.")
            return
        winassoc.register(exe)
        winassoc.open_settings()

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.Type.ActivationChange and self.isActiveWindow() and hasattr(self, "banner"):
            self._check_default()

    def showEvent(self, e):
        super().showEvent(e)
        glass.tint_title_bar(self)

    def _fill_recent(self):
        while self.recent_box.count():
            w = self.recent_box.takeAt(0).widget()
            w.hide()
            w.deleteLater()
        theme.bound = [b for b in theme.bound if b[0].objectName() != "recent" or b[2] == "accent2"]
        rec = [f for f in paths.load_json("recente.json", []) if os.path.exists(f)][:8]
        self.recent_title.setVisible(bool(rec))
        self.forget.setVisible(paths.has_history())
        for f in rec:
            b = QPushButton(f"   {Path(f).name}      {Path(f).parent}", objectName="recent", toolTip=f)
            theme.bind(b, 0xEA90, "accent")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda *_, f=f: self.open(f))
            self.recent_box.addWidget(b)

    def clear_history(self):
        try:
            done = paths.clear_history()
        except OSError:
            done = False
        self._fill_recent()
        self.say("History cleared" if done else "Some files are in use. Close other LeetPDF windows and try again.")

    def uninstall(self):
        """Închide aplicația; ștergerea o face __main__, după ce ferestrele și procesele de randare s-au oprit."""
        self.remove_on_exit = True
        if not self.close():
            self.remove_on_exit = False  # documente nesalvate sau o operație în curs

    def _from_home(self, key, need):
        """O unealtă pornită de pe ecranul de start cere întâi documentul, apoi continuă singură."""
        if self.busy:
            return
        if not need:
            self.actions_by_key[key]()
            return
        f, _ = QFileDialog.getOpenFileName(self, "Choose a PDF", "", "PDF (*.pdf)")
        if f:
            self.after_load = self.actions_by_key[key]
            self.open(f)

    def _shortcuts(self):
        def key(k, fn):
            a = QAction(self)
            a.setShortcut(QKeySequence(k))
            a.triggered.connect(lambda *_: fn())
            self.addAction(a)
        key("Ctrl+O", self.open_dialog)
        key("Ctrl+T", self.open_dialog)
        key("Ctrl+W", lambda: self.s and self.close_tab(self.s))
        key("Ctrl+Tab", lambda: self._cycle(1))
        key("Ctrl+Shift+Tab", lambda: self._cycle(-1))
        key("Ctrl+F", lambda: (self.leave_full(), self.find.setFocus(), self.find.selectAll()) if self.s
            else (self.home_find.setFocus(), self.home_find.selectAll()))

    def full_screen(self):
        """Numai foaia, pe tot ecranul. F11 sau Esc pentru ieșire."""
        if self.view.solo:
            self.leave_full()
            return
        if not self.s or not self.s.info:
            return
        self.set_mode("select")
        self.full_state = self.windowState(), [w for w in (self.strip, self.work.bar, self.leftp, self.rightp) if not w.isHidden()]
        self.view.set_solo(True)
        for w in self.full_state[1]:
            w.hide()
        self.setWindowState(self.windowState() | Qt.WindowState.WindowFullScreen)
        self.work.place()
        self.view.setFocus()
        self.fullbar.refresh()
        self.fullbar.wake()

    def leave_full(self):
        if not self.view.solo:
            return
        state, shown = self.full_state
        self.fullbar.hide()
        self.setWindowState(state)
        for w in shown:
            w.show()
        self.view.set_solo(False)
        self.work.place()
        self.view.set_mode(self.view.mode)
        self.view.setFocus()
        self._update()

    def _toggle(self, panel):
        if self.view.solo:
            return
        panel.setVisible(panel.isHidden())
        self.work.place()
        self._update()

    def _toggle_theme(self):
        theme.toggle(QApplication.instance())
        self._retheme(False)

    def _retheme(self, apply=True):
        if apply:
            theme.apply(QApplication.instance())
        glass.tint_title_bar(self)
        self.view.viewport().update()
        self.centralWidget().update()

    # ---------- execuție în fundal ----------

    def _start(self, label):
        self.busy, self.label = True, label
        self.jobs.cancel.clear()
        self.toast.bar.setRange(0, 0)
        QTimer.singleShot(250, lambda: self.busy and self.toast.say(self.label, True))
        self._update()

    def _end(self):
        self.busy = False
        self.jobs.cancel.clear()
        self.toast.say("")

    def run(self, label, then, fn, *args, **kw):
        """Funcție de nucleu în procesul de editare; `then(rezultat)` în firul interfeței."""
        self._start(label)
        self.jobs.submit(fn, *args, **kw).add_done_callback(
            lambda f: self.finished.emit(then, None if f.exception() else f.result(), f.exception(), True))

    def run_thread(self, label, then, fn):
        self._start(label)

        def go():
            try:
                self.finished.emit(then, fn(), None, True)
            except Exception as e:
                self.finished.emit(then, None, e, True)
        threading.Thread(target=go, daemon=True).start()

    def quiet(self, then, fn, *args):
        """Citiri în paralel, fără să blocheze interfața. then(rezultat, eroare)."""
        self.jobs.pool.submit(fn, *args).add_done_callback(
            lambda f: self.finished.emit(then, None if f.exception() else f.result(), f.exception(), False))

    def _finished(self, then, result, error, exclusive):
        if not exclusive:
            then(result, error)
            return
        self._end()
        if error is None:
            if then:
                then(result)
        else:
            for s in self.tabs:
                s.saving = False
            if self.s and self.s.info and self.view.pool.spec is None:
                self.view.show_doc(self.s.current, self.s.password, self.s.info["sizes"], keep=True)
            printing_failed, self.printing = getattr(self, "printing", False), False
            if isinstance(error, (Cancelled, InterruptedError)):
                self.say("Cancelled")
            elif printing_failed:
                self._print_failed(error)
            else:
                QMessageBox.warning(self, "LeetPDF", _human(error))
        self._update()

    def _progress(self, n, total, text):
        if self.busy:
            self.label = f"{text}: {n} of {total}" if total > 1 else text
            self.toast.bar.setRange(0, total)
            self.toast.bar.setValue(n)
            if self.toast.isVisible():
                self.toast.say(self.label, True)

    def _update(self):
        free, s = not self.busy, self.s
        doc = s is not None and s.info is not None
        # un buton dezactivat dă focusul mai departe, iar panoul ar derula până la cel care îl primește
        if not free and self.focusWidget() in self.tool.values():
            self.view.setFocus()
        for key, *_, need, _g in TOOLS:
            self.tool[key].setEnabled(free and (doc or not need))
        for a in (self.a_print, self.a_saveas):
            a.setEnabled(doc and free)
        self.a_save.setEnabled(doc and free and s.dirty)
        self.a_undo.setEnabled(doc and free and s.can(-1))
        self.a_redo.setEnabled(doc and free and s.can(1))
        for a in (self.a_full, self.a_prev, self.a_next, self.a_in, self.a_out, self.a_select, self.a_hand):
            a.setEnabled(doc)
        for w in (self.page_edit, self.zoom_btn, self.find):
            w.setEnabled(doc)
        for a in (self.a_fprev, self.a_fnext):
            a.setVisible(bool(self.view.hits))
        self.thumbs.setDragEnabled(doc and free)
        m = self.view.mode
        self.a_select.setChecked(m == "select")
        self.a_hand.setChecked(m == "hand")
        self.a_left.setChecked(not self.leftp.isHidden())
        self.a_right.setChecked(not self.rightp.isHidden())
        for k in MODES:
            self.tool[k].setChecked(m == k)
        self.strip.set_items([(Path(x.path).name, x.path, x.dirty) for x in self.tabs],
                             self.tabs.index(s) if s else -1)
        self.setWindowTitle(f"{'● ' if s.dirty else ''}{Path(s.path).name} - LeetPDF" if s else "LeetPDF")

    def set_mode(self, mode):
        if self.view.solo:
            return
        self.view.set_mode(mode)
        self.say({"text": "Drag a rectangle where you want the text", "edit": "Click the line you want to change",
                  "redact": "Drag over the area to remove permanently", "highlight": "Drag over the text to highlight",
                  "note": "Drag a small rectangle where the comment should sit", "delimg": "Click the image to delete"}.get(mode, ""))
        self._update()

    # ---------- file ----------

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        files = [u.toLocalFile() for u in e.mimeData().urls()]
        imgs = [f for f in files if f.lower().endswith(IMAGE_EXT)]
        self.open_many([f for f in files if f.lower().endswith(".pdf")])
        if imgs and not self.busy:
            self.images_to_pdf(imgs)

    def open_dialog(self):
        self.open_many(QFileDialog.getOpenFileNames(self, "Open PDF", "", "PDF (*.pdf)")[0])

    def open_many(self, files):
        """Filele apar imediat; un document se citește abia când îi activezi fila."""
        for f in files:
            f = os.path.abspath(f)
            if not self._tab_for(f):
                self.tabs.append(Session(f))
        if files:
            self._remember(files)
            self.activate(self._tab_for(os.path.abspath(files[0])))
            self._update()

    def open(self, path):
        self.open_many([path])

    def _tab_for(self, path):
        k = os.path.normcase(os.path.abspath(path))
        return next((t for t in self.tabs if os.path.normcase(t.path) == k), None)

    def _remember(self, files):
        files = [os.path.abspath(f) for f in files]
        old = [f for f in paths.load_json("recente.json", []) if f not in files]
        paths.save_json("recente.json", (files + old)[:12])
        self._fill_recent()

    def _move_tab(self, i, j):
        self.tabs.insert(j, self.tabs.pop(i))
        self._update()

    def _cycle(self, step):
        if self.tabs:
            i = self.tabs.index(self.s) if self.s else -1 if step > 0 else 0
            self.activate(self.tabs[(i + step) % len(self.tabs)])

    def activate(self, s):
        if s is self.s and s is not None and s.info:
            return
        if s and s.saving:
            self.toast.say("The document is being saved…", self.busy)
            return
        self.leave_full()
        self._store_view()
        self.s = s
        if s is None:
            self.view.clear_doc()
            self.view.sizes = []
            self.view.cache.clear()
            self.view.bytes = 0
            self.stack.setCurrentWidget(self.home)
            self._update()
            return
        self.stack.setCurrentWidget(self.work)
        self.view.stamps, self.view.selected = s.stamps, None
        if s.info:
            self._show(s)
        else:
            self.view.clear_doc()
            self.view.sizes = []
            self.view.viewport().update()
            self.thumbs.clear()
            self._load(s)
        self._update()

    def _store_view(self):
        s, v = self.s, self.view
        if s and s.info and v.sizes:
            s.view = (v.zoom, v.fit, v.verticalScrollBar().value(), v.horizontalScrollBar().value())

    def _load(self, s, then=None, keep=False):
        """Citește structura documentului și îl afișează, dacă fila mai este cea activă."""
        def got(info, error):
            if s not in self.tabs:
                return
            if keep:
                self._end()
            if error is not None:
                self._load_failed(s, error)
                return
            first = s.first
            s.first = False
            if not first:
                info["signed"], info["repaired"] = s.flags
            s.flags = (info["signed"], info["repaired"])
            same = keep and s.info is not None and info["sizes"] == s.info["sizes"]
            s.info = info
            if s is self.s:
                self._show(s, keep, same)
                if first:
                    self._notes(info)
                if then:
                    then()
                if self.after_load:
                    fn, self.after_load = self.after_load, None
                    QTimer.singleShot(0, fn)
            self._update()
        if keep:
            self._start("Updating…")
        self.quiet(got, docs.info, s.current, s.password)

    def _load_failed(self, s, error):
        self.after_load = self.after_load if isinstance(error, NeedPassword) else None
        if isinstance(error, NeedPassword) and s is self.s:
            pw, ok = QInputDialog.getText(self, "Protected Document", f"{Path(s.path).name}\n\nDocument password:",
                                          QLineEdit.EchoMode.Password)
            if ok:
                s.password = pw
                self._load(s)
                return
            self.after_load = None
        elif not isinstance(error, NeedPassword):
            QMessageBox.warning(self, Path(s.path).name, _human(error))
        self._remove(s)

    def _show(self, s, keep=False, same=False):
        self.view.stamps = s.stamps
        self.view.show_doc(s.current, s.password, s.info["sizes"], keep)
        n = len(s.info["sizes"])
        if same:
            self.thumbs.timer.start()
        else:
            self.thumbs.fill(n)
        self.page_total.setText(f"of {n}")
        if not keep:
            self.view.set_mode("select")
            if s.view:
                z, fit, v, h = s.view
                self.view.set_zoom(z, fit)
                self.view.verticalScrollBar().setValue(v)
                self.view.horizontalScrollBar().setValue(h)
            self.find_info.setText("")
            self.view.setFocus()
        elif self.view.mode == "edit":
            self._load_lines(self.view.page)
        self._page_changed(self.view.page)

    def _notes(self, info):
        notes = []
        if info["repaired"]:
            notes.append("damaged file, repaired on open")
        if info["bad"]:
            notes.append(f"{len(info['bad'])} page(s) cannot be read")
        if info["signed"]:
            notes.append("digitally signed document: any change invalidates the signature")
        if notes:
            text = "; ".join(notes)
            self.say(text[0].upper() + text[1:])

    def close_tab(self, s):
        if s.saving or (self.busy and s is self.s):
            self.toast.say("Wait for the current operation to finish", self.busy)
            return
        if s.dirty:
            a = self._ask_save(f"Save changes to \"{Path(s.path).name}\"?")
            if a == "save" and not self.busy:
                self._save_to(s, s.path, lambda: self._remove(s))
            if a != "discard":
                return
        self._remove(s)

    def _remove(self, s):
        i = self.tabs.index(s)
        if s is self.s:
            self.view.clear_doc()
            self.s = None
        self.tabs.remove(s)
        s.close()
        if self.s is None:
            self.activate(self.tabs[min(i, len(self.tabs) - 1)] if self.tabs else None)
        self._update()

    def _ask_save(self, text):
        b = QMessageBox(QMessageBox.Icon.Question, "LeetPDF", text, parent=self)
        yes = b.addButton("Save", QMessageBox.ButtonRole.AcceptRole)
        no = b.addButton("Don't Save", QMessageBox.ButtonRole.DestructiveRole)
        b.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        b.exec()
        return "save" if b.clickedButton() is yes else "discard" if b.clickedButton() is no else "cancel"

    def closeEvent(self, e):
        dirty = [s for s in self.tabs if s.dirty]
        if self.busy:
            self.toast.say("Wait for the current operation to finish, or stop it", True)
            e.ignore()
            return
        if dirty:
            a = self._ask_save(f"You have unsaved changes in {len(dirty)} documents. Save them?" if len(dirty) > 1
                               else f"Save changes to \"{Path(dirty[0].path).name}\"?")
            if a != "discard":
                e.ignore()
                if a == "save":
                    self._save_all(dirty)
                return
        self.view.pool.stop()
        self.jobs.stop()
        for s in self.tabs:
            s.close()
        e.accept()

    def _save_all(self, rest):
        if rest:
            self._save_to(rest[0], rest[0].path, lambda: self._save_all(rest[1:]))
        else:
            self.close()

    def _thumb(self, i):
        it, pm = self.thumbs.item(i), self.view.previews.get(i)
        if it is None:
            return
        if pm is None:
            it.setText(f"{i + 1} (damaged)")
            return
        out = QPixmap(pm.width() + 2, pm.height() + 2)
        out.fill(QColor(theme.c["line"]))
        p = QPainter(out)
        p.drawPixmap(1, 1, pm)
        p.end()
        it.setIcon(QIcon(out))

    def _page_changed(self, i):
        self.page_edit.setText(str(i + 1))
        self.page_size.setText(printing.page_format(*self.view.sizes[i]) if i < len(self.view.sizes) else "")
        it = self.thumbs.item(i)
        if it and len(self.thumbs.selectedItems()) <= 1:
            self.thumbs.setCurrentItem(it)
            self.thumbs.scrollToItem(it)

    def _jump(self):
        if self.page_edit.text().isdigit():
            self.view.go_to(min(max(int(self.page_edit.text()), 1), len(self.view.sizes)) - 1)
            self.view.setFocus()

    # ---------- modificări ----------

    def _change(self, label, fn, *args, rewrite=False, then=None, order=None, fix=None):
        """fn(copie_de_lucru, *args, password=...) -> pas nou în istoric și reafișare."""
        s = self.s

        def edit(_=None):
            self.run(label, done, fn, s.work, *args, password=s.password)

        def done(result):
            if result is False:
                self.say("Nothing to change here")
                return
            if order is not None:
                s.remap(order)
            if fix is not None:
                fix(result)
            s.commit(rewrite)
            if s is self.s:
                self._load(s, lambda: then and then(result), keep=True)
            else:
                s.info = None  # fila nu mai e activă: se recitește la revenire
        if s.work is None:
            def made(_):
                s.set_work(target)
                edit()
            target = s.work_target()
            self.run(label, made, docs.make_work, s.path, target, s.password)
        else:
            edit()

    def _commit_stamps(self):
        self.s.stamps = self.view.stamps
        self.s.commit()
        self._update()

    def history(self, step):
        s = self.s
        if not s or not s.can(step):
            return
        changed = s.file_changes(step)
        if changed:
            self.view.clear_doc()
        s.move(step)
        self.view.stamps, self.view.selected = s.stamps, None
        self.view.viewport().update()
        if changed:
            self._load(s, keep=True)
        self._update()

    def _load_lines(self, page):
        from ..core import edit, ocr
        key = (self.view.gen, page)
        if not self.s or page in self.view.lines or key in self.lines_wanted:
            return
        self.lines_wanted.add(key)
        path, pw = self.s.current, self.s.password

        def got(r, error):
            lines, scan = r or ([], False)
            if key[0] == self.view.gen and scan and self.view.mode == "edit" and page in self.view._visible():
                lang = ocr.language()
                if lines:                      # textul adevărat se poate edita imediat; cel din imagini vine după
                    self.view.lines[page] = lines
                    self.view.viewport().update()
                self.say(f"Reading the images on this page in {ocr.LANGS[lang]}. Recognize Text (OCR) changes the language." if lines else
                         f"Reading this scanned page in {ocr.LANGS[lang]}. Recognize Text (OCR) changes the language.")

                def go():                       # o planșă mare se împarte între procese
                    try:
                        words = ocr.recognize(self.jobs, path, [page], pw, lang=lang)[0][0]["words"] or []
                        self.finished.emit(read, self.jobs.pool.submit(edit.scan_lines, path, page, pw, lang, words).result(), None, False)
                    except Exception as e:
                        self.finished.emit(read, None, e, False)
                threading.Thread(target=go, daemon=True).start()
                return
            self.lines_wanted.discard(key)
            if key[0] == self.view.gen and error is None and not scan:
                self.view.lines[page] = lines

        def read(lines, error):
            self.lines_wanted.discard(key)
            if key[0] == self.view.gen:
                self.view.lines[page] = lines or self.view.lines.get(page, [])
                if self.view.mode == "edit":
                    self.say(_human(error) if error else "Click the line you want to change" if lines
                             else "No readable text was found on this page")
        self.quiet(got, edit.page_lines, path, page, pw)

    def _edit_line(self, page, line):
        from ..core import edit
        if self.busy:
            return
        text, ok = QInputDialog.getText(self, "Edit Line", "Text (empty = delete the line):", text=line["text"])
        if not ok or text == line["text"]:
            return

        def then(font):
            if font == "scan?" and text.strip():
                self.say("The writing on this page has no close match; the most similar font was used")
            elif font not in ("original", "scan", "scan?") and text.strip():
                self.say("The original font lacks some letters; a similar one was used")
        self._change("Replacing text…", edit.replace_line, page, line, text, rewrite=True, then=then)

    def _area(self, page, rect):
        from ..core import edit
        if self.busy:
            return
        m = self.view.mode
        if m == "redact":
            if QMessageBox.question(self, "Redact", "The content in this area will be removed from the document, not just "
                                    "covered. After saving it cannot be recovered. Continue?") \
                    == QMessageBox.StandardButton.Yes:
                self._change("Redacting…", edit.redact, page, [rect], rewrite=True)
        elif m == "text":
            v = dialogs.Form(self, "Text Box", [("text", "Text", "multi", ""), ("size", "Size", "float", 11.0, (4, 200))],
                             "Add").run()
            if v and v["text"].strip():
                self._change("Adding text…", _add_text, page, rect, v["text"], v["size"])
                self.set_mode("select")
        elif m == "highlight":
            self._change("Highlighting…", tools.highlight, page, rect)
        elif m == "note":
            t, ok = QInputDialog.getMultiLineText(self, "Comment", "Text:")
            if ok and t.strip():
                self._change("Adding comment…", tools.note, page, rect, t.strip())
                self.set_mode("select")
        elif m in ("select", "hand"):
            def copied(t, error):
                if t:
                    QGuiApplication.clipboard().setText(t)
                    self.say(f"Text copied ({len(t)} characters)")
                else:
                    self.say("No text in this area. For scans, run OCR first.")
            self.quiet(copied, edit.text_in, self.s.current, page, rect, self.s.password)

    def _point(self, page, x, y):
        from ..core import edit
        if not self.busy:
            self._change("Deleting image…", edit.delete_image_at, page, x, y, rewrite=True)

    # ---------- pagini ----------

    def _pages(self):
        sel = self.thumbs.selected()
        return sel if len(sel) > 1 else [self.view.page]

    def _reorder(self, order):
        self._change("Reordering…", docs.select_pages, order, order=order)

    def rotate(self, delta):
        self._change("Rotating…", docs.rotate_pages, self._pages(), delta)

    def delete_pages(self):
        p = set(self._pages())
        order = [i for i in range(len(self.view.sizes)) if i not in p]
        if not order:
            QMessageBox.information(self, "Pages", "The document must keep at least one page.")
            return
        self._change("Deleting pages…", docs.select_pages, order, order=order, rewrite=True)

    def _thumb_menu(self, pos):
        if not self.s or self.busy:
            return
        m = QMenu(self)
        m.addAction("Rotate right", lambda: self.rotate(90))
        m.addAction("Rotate left", lambda: self.rotate(270))
        m.addAction("Extract…", self.extract)
        m.addAction("Delete", self.delete_pages)
        m.exec(self.thumbs.mapToGlobal(pos))

    # ---------- ștampile ----------

    def _stamp_pixmap(self, s):
        scale = min(6.0, max(1.0, round(self.view.zoom * self.devicePixelRatioF() + 0.5)))
        key = (s.image, s.text, round(s.w), round(s.h), s.color, s.border, (s.page, self.s.path) if "{" in s.text else 0, s.number, scale)
        if len(self.previews) > 400:
            self.previews.clear()
        if key in self.previews:
            return self.previews[key]
        self.previews[key] = getattr(s, "_last", None)

        def got(r, error):
            if error is not None:
                return
            w, h, data = r
            self.previews[key] = s._last = QPixmap.fromImage(
                QImage(data, w, h, w * 4, QImage.Format.Format_RGBA8888_Premultiplied))
            self.view.viewport().update()
        self.quiet(got, stamps.preview, s.to_dict(), len(self.view.sizes), Path(self.s.path).stem, scale)
        return self.previews[key]

    def add_stamp(self):
        d = dialogs.StampDialog(self)
        if not d.exec():
            return
        v, page = d.values(), self.view.page
        base = d.apply_to(stamps.Stamp(page=page))
        W, H = self.view.sizes[page]
        base.x, base.y = getattr(d, "loaded", (W - base.w - 42, H - base.h - 60))
        base.x, base.y = max(0, min(base.x, W - base.w)), max(0, min(base.y, H - base.h))
        spec = v["pages"].strip().lower()
        try:
            pages = [page] if not spec else parse_pages("" if spec == "all" else spec, len(self.view.sizes))
        except ValueError as e:
            QMessageBox.warning(self, "Stamp", str(e))
            return
        new = stamps.spread(base, pages, v["start"])
        self.view.stamps.extend(new)
        self.set_mode("select")
        self.view.selected = next((s for s in new if s.page == page), None)
        self._commit_stamps()
        self.view.viewport().update()
        self.say("Drag to move; the corner resizes, the circle rotates. Hold Ctrl to turn off snapping.")

    def stamp_properties(self, s):
        d = dialogs.StampDialog(self, s, new=False)
        if d.exec():
            d.apply_to(s)
            self._commit_stamps()
            self.view.viewport().update()

    def _stamp_menu(self, s, pos):
        if self.busy:
            return
        m = QMenu(self)
        m.addAction("Properties…", lambda: self.stamp_properties(s))

        def lock():
            s.locked = not s.locked
            self._commit_stamps()
        m.addAction("Unlock" if s.locked else "Lock", lock)

        def everywhere():
            pages = [i for i in range(len(self.view.sizes)) if i != s.page]
            self.view.stamps.extend(stamps.spread(s, pages, s.number + 1))
            self._commit_stamps()
            self.say(f"The stamp is now on all {len(self.view.sizes)} pages")
        m.addAction("Apply to all pages", everywhere)

        def preset():
            name, ok = QInputDialog.getText(self, "Save Stamp", "Name:")
            if ok and name.strip():
                stamps.save_preset(name.strip(), s)
        m.addAction("Save as preset…", preset)

        def delete():
            self.view.stamps.remove(s)
            self.view.selected = None
            self._commit_stamps()
        m.addSeparator()
        m.addAction("Delete", delete)
        m.exec(pos)
        self.view.viewport().update()

    # ---------- OCR și căutare ----------

    def ocr(self):
        from ..core.ocr import recognize, remember, write_layer_to
        v = dialogs.ocr(self)
        if not v:
            return
        try:
            pages = parse_pages(v.pop("pages"), len(self.view.sizes))
        except ValueError as e:
            QMessageBox.warning(self, "OCR", str(e))
            return
        remember(v["lang"])
        s = self.s

        def done(r):
            res, errors = r
            words = [x for x in res if x["words"]]
            skipped = sum(x["words"] is None for x in res)
            note = f"Text recognized on {len(words)} pages"
            if skipped:
                note += f"; {skipped} already had text"
            if errors:
                note += f"; {len(errors)} could not be read"
            if words:
                self._change("Writing text…", write_layer_to, res, then=lambda _: self.say(note))
            else:
                self.say(note)
        self.run_thread("OCR…", done, lambda: recognize(
            self.jobs, s.current, pages, s.password, lambda *a: self.progress.emit(*a), **v))

    def search(self):
        from ..core import edit
        q = self.find.text().strip()
        if not q or self.busy:
            return
        if self.view.hits and q == getattr(self, "query", None):
            self._next_hit(1)
            return
        self.query = q

        def got(hits):
            self.view.hits, self.view.hit = hits, -1
            if hits:
                first = next((k for k, h in enumerate(hits) if h[0] >= self.view.page), 0)
                self.view.hit = first - 1
                self._next_hit(1)
            else:
                self.find_info.setText(" 0 ")
                self.say("Nothing found. If the document is scanned, run OCR first.")
            self.view.viewport().update()
        self.run("Searching…", got, edit.search, self.s.current, q, self.s.password)

    def _next_hit(self, step):
        v = self.view
        if v.hits:
            v.hit = (v.hit + step) % len(v.hits)
            page, r = v.hits[v.hit]
            v.go_to(page, max(0, r[1] - v.viewport().height() / v.zoom / 3))
            self.find_info.setText(f" {v.hit + 1}/{len(v.hits)} ")
            v.viewport().update()

    # ---------- salvare ----------

    def save(self):
        if self.s and self.s.dirty and not self.busy:
            self._save_to(self.s, self.s.path)

    def save_as(self):
        f, _ = QFileDialog.getSaveFileName(self, "Save As", self._suggest(""), "PDF (*.pdf)")
        if f and (self._tab_for(f) in (None, self.s) or not self._same(f)):
            self._save_to(self.s, f)

    def _suggest(self, suffix, ext=".pdf"):
        p = Path(self.s.path)
        return str(p.with_name(p.stem + suffix + ext))

    def _save_to(self, s, dst, after=None):
        if s.info and s.info["signed"] and s.dirty and QMessageBox.question(
                self, "Signed Document", "Your changes will invalidate the digital signature. Save anyway?") \
                != QMessageBox.StandardButton.Yes:
            return
        if s is self.s:
            self._store_view()
            self.view.clear_doc()  # eliberează fișierul: altfel Windows nu permite înlocuirea lui
        s.saving = True

        def done(_):
            s.saved_as(os.path.abspath(dst))
            self._remember([dst])
            if after:
                after()
                return
            if s is self.s:
                self.view.stamps = s.stamps
                self._load(s, lambda: self.say(f"Saved: {Path(dst).name}"), keep=True)
            else:
                s.info = None
        self.run("Saving…", done, docs.save_pdf, s.current, dst, s.password,
                 [x.to_dict() for x in s.stamps], s.rewrite)

    def _snapshot(self, then):
        """Documentul așa cum se vede acum, cu ștampile, pentru printare și unelte."""
        s = self.s
        if not s.dirty:
            then(s.path)
            return
        dst = str(s.dir / "export" / Path(s.path).name)
        self.run("Preparing…", lambda _: then(dst), docs.save_pdf, s.current, dst, s.password,
                 [x.to_dict() for x in s.stamps], s.rewrite)

    # ---------- printare ----------

    def print_(self):
        if not self.s or self.busy:
            return

        def look():
            names, default = printing.list_printers()
            first = default if default in names else names[0] if names else ""
            return names, first, printing.printer_forms(first) if first else None
        # întâi copia de tipărit, cu ștampile: previzualizarea arată chiar fișierul trimis la imprimantă
        self._snapshot(lambda path: self.run_thread("Looking for printers…", lambda r: self._print_dialog(path, r), look))

    def _print_dialog(self, path, r):
        names, default, forms = r
        if not names:
            QMessageBox.warning(self, "Printing", "Windows reports no available printers.")
            return
        d = dialogs.PrintDialog(self, self.view.sizes, self.view.page, names, default, forms, path, self.s.password, self.jobs.pool)
        if not d.exec():
            return
        job = d.job(path, self.s.password)
        self.printing, self.last_job = True, job

        def done(_):
            self.printing = False
            self.say(f"Sent to {job.printer}")
        self.run_thread("Printing…", done, lambda: printing.print_pdf(
            job, lambda *a: self.progress.emit(*a), self.jobs.cancel.is_set))

    def _print_failed(self, error):
        self.printing = False
        b = QMessageBox(QMessageBox.Icon.Warning, "Printing", f"{_human(error)}\n\nYou can save a simplified PDF, with pages "
                        "as images, which almost any printer accepts.", parent=self)
        yes = b.addButton("Save Simplified PDF…", QMessageBox.ButtonRole.AcceptRole)
        b.addButton("Close", QMessageBox.ButtonRole.RejectRole)
        b.exec()
        if b.clickedButton() is yes:
            f, _ = QFileDialog.getSaveFileName(self, "Save", self._suggest("_print"), "PDF (*.pdf)")
            if f and not self._same(f):
                j = self.last_job
                self.run("Rasterizing…", lambda _: self.say(f"Saved: {Path(f).name}"),
                         docs.rasterize, j.path, f, 200, j.pages, j.password)

    def _same(self, f) -> bool:
        if self._tab_for(f):
            QMessageBox.information(self, "LeetPDF", "Choose another name: this file is open.")
            return True
        return False

    # ---------- unelte ----------

    def _tool_save(self, suffix):
        f, _ = QFileDialog.getSaveFileName(self, "Save As", self._suggest(suffix), "PDF (*.pdf)")
        return f if f and not self._same(f) else None

    def _offer_open(self, f, text):
        self.say(text)
        b = QMessageBox(QMessageBox.Icon.Information, "LeetPDF", text, parent=self)
        o = b.addButton("Open", QMessageBox.ButtonRole.AcceptRole)
        b.addButton("Close", QMessageBox.ButtonRole.RejectRole)
        b.exec()
        if b.clickedButton() is o:
            self.open(f)

    def extract(self):
        pages = self._pages()
        f = self._tool_save("_extract")
        if f:
            self._snapshot(lambda src: self.run("Extracting pages…", lambda _: self._offer_open(
                f, f"{len(pages)} page(s) extracted to {Path(f).name}"), docs.extract, src, f, pages, self.s.password))

    def merge(self, files=()):
        d = dialogs.FileList(self, "Merge PDFs", "PDF and images (*.pdf " + " ".join("*" + e for e in IMAGE_EXT) + ")",
                             files or ([self.s.path] if self.s else []))
        if d.exec() and d.files():
            start = str(Path(d.files()[0]).with_name("Merged.pdf"))
            f, _ = QFileDialog.getSaveFileName(self, "Save As", start, "PDF (*.pdf)")
            if f and not self._same(f):
                self.run("Merging files…", lambda n: self._offer_open(f, f"{n} page(s) in {Path(f).name}"),
                         docs.merge, d.files(), f)

    def split(self):
        v = dialogs.split(self)
        out = v and QFileDialog.getExistingDirectory(self, "Folder for the files", str(Path(self.s.path).parent))
        if out:
            self._snapshot(lambda src: self.run("Splitting…", lambda r: self._done(f"{len(r)} file(s) created in {out}"),
                                                docs.split, src, out, v["every"], v["ranges"], self.s.password))

    def _done(self, text):
        QMessageBox.information(self, "LeetPDF", text)
        self.say(text)

    def compress(self):
        v = dialogs.compress(self)
        f = v and self._tool_save("_compressed")
        if f:
            def done(r):
                a, b = r
                self._offer_open(f, f"{_mb(a)} → {_mb(b)} ({100 - b * 100 / a:.0f}% smaller)" if b < a else
                                 "The file was already as small as this level can make it.")
            self._snapshot(lambda src: self.run("Compressing…", done, docs.compress, src, f, v["level"], self.s.password))

    def images_to_pdf(self, files=()):
        d = dialogs.FileList(self, "Images to PDF", dialogs.IMG_FILTER, files, size_choice=True)
        if d.exec() and d.files():
            start = str(Path(d.files()[0]).with_suffix(".pdf"))
            f, _ = QFileDialog.getSaveFileName(self, "Save As", start, "PDF (*.pdf)")
            if f and not self._same(f):
                self.run("Creating PDF…", lambda n: self._offer_open(f, f"{n} page(s) in {Path(f).name}"),
                         docs.images_to_pdf, d.files(), f, d.size.currentData())

    def pdf_to_images(self):
        v = dialogs.to_images(self)
        out = v and QFileDialog.getExistingDirectory(self, "Folder for the images", str(Path(self.s.path).parent))
        if not out:
            return
        try:
            pages = parse_pages(v["pages"], len(self.view.sizes))
        except ValueError as e:
            QMessageBox.warning(self, "PDF to Images", str(e))
            return
        self._snapshot(lambda src: self.run("Exporting images…", lambda r: self._done(f"{len(r)} image(s) created in {out}"),
                                            docs.pdf_to_images, src, out, v["fmt"], v["dpi"], pages, self.s.password))

    def enhance(self):
        from ..core import enhance
        if self.s and self.s.info and QMessageBox.question(self, "Enhance Images", "Enhance the scans in the open document?\n"
                                           "Choose \"No\" to pick an image from disk.") == QMessageBox.StandardButton.Yes:
            v = dialogs.enhance(self, True)
            f = v and self._tool_save("_enhanced")
            if not f:
                return
            try:
                pages = parse_pages(v.pop("pages"), len(self.view.sizes))
            except ValueError as e:
                QMessageBox.warning(self, "Enhance", str(e))
                return
            self._snapshot(lambda src: self.run(
                "Enhancing…", lambda n: self._offer_open(f, f"{n} image(s) enhanced in {Path(f).name}"),
                enhance.enhance_pdf, src, f, v["mode"], pages, v["scale"], v["denoise"], self.s.password))
            return
        src, _ = QFileDialog.getOpenFileName(self, "Choose an image", "", dialogs.IMG_FILTER)
        v = src and dialogs.enhance(self, False)
        if v:
            p = Path(src)
            f, _ = QFileDialog.getSaveFileName(self, "Save As", str(p.with_name(p.stem + "_enhanced.png")),
                                               "PNG (*.png);;JPEG (*.jpg);;TIFF (*.tif)")
            if f and os.path.normcase(os.path.abspath(f)) != os.path.normcase(os.path.abspath(src)):
                self.run("Enhancing…", lambda r: self._done(f"Image of {r[0]}×{r[1]} saved: {Path(f).name}"),
                         enhance.enhance_image, src, f, v["mode"], v["scale"], v["denoise"])


def _add_text(path, page, rect, text, size, password=None):
    from ..core import edit
    edit.add_text(path, page, rect, text, size, password=password)


def _mb(n):
    return f"{n / 1048576:.1f} MB" if n >= 1048576 else f"{n / 1024:.0f} KB"


def _human(e) -> str:
    if isinstance(e, PermissionError):
        return "The file is in use by another program, or the folder is write-protected."
    if isinstance(e, FileNotFoundError) and not str(e).startswith("Missing"):
        return "File not found."
    if type(e).__name__ in ("FileDataError", "EmptyFileError"):
        return "The file is too damaged, or it is not a PDF."
    return str(e) or type(e).__name__
