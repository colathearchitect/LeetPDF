# SPDX-FileCopyrightText: 2026 colathearchitect
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Printare într-un proces separat: un driver blocat este oprit, aplicația continuă."""
from __future__ import annotations

import multiprocessing as mp
import re
import threading
import time
from dataclasses import asdict, dataclass
from types import SimpleNamespace

from . import paths

STALL_S = 90
MM = 72 / 25.4


class PrintStalled(Exception):
    pass


@dataclass
class PrintJob:
    path: str
    printer: str = ""
    pages: list | None = None
    password: str | None = None
    scale_mode: str = "fit"      # fit | actual | custom
    scale: float = 100.0
    orientation: str = "auto"    # auto | portrait | landscape
    paper: str = "A4"            # numele unui format al imprimantei | A0..A6, Letter | 594x1500 (mm) | auto (cât pagina PDF)
    duplex: str = "none"         # none | long | short
    copies: int = 1
    gray: bool = False
    dpi: int = 300
    output: str | None = None    # doar pentru imprimante virtuale


def placement(pw, ph, sheet, printable, mode, scale):
    """Dreptunghiul paginii pe coală (puncte) și scara folosită. Mereu centrat."""
    if mode == "fit":
        s = min(printable[2] / pw, printable[3] / ph)
        cx, cy = printable[0] + printable[2] / 2, printable[1] + printable[3] / 2
    else:
        s = 1.0 if mode == "actual" else scale / 100
        cx, cy = sheet[0] / 2, sheet[1] / 2
    return (cx - pw * s / 2, cy - ph * s / 2, pw * s, ph * s), s


_ISO = {"A0": (841, 1189), "A1": (594, 841), "A2": (420, 594), "A3": (297, 420), "A4": (210, 297), "A5": (148, 210),
        "A6": (105, 148), "B4": (250, 353), "B5": (176, 250), "Letter": (216, 279), "Legal": (216, 356)}


def page_format(w: float, h: float) -> str:
    """„A4 · 210 × 297 mm”, „A3 peisaj · 420 × 297 mm”; nestandard: doar dimensiunile. Toleranță 2 mm."""
    a, b = w / MM, h / MM
    short, long = sorted((a, b))
    name = next((n for n, (s, l) in _ISO.items() if abs(short - s) <= 2 and abs(long - l) <= 2), "")
    if name:
        name += " landscape · " if a > b else " · "
    return f"{name}{a:.0f} × {b:.0f} mm"


PAPERS = {"A0": (841, 1189), "A1": (594, 841), "A2": (420, 594), "A3": (297, 420), "A4": (210, 297), "A5": (148, 210),
          "A6": (105, 148), "Letter": (215.9, 279.4), "Legal": (215.9, 355.6), "Tabloid": (279.4, 431.8)}


def paper_mm(paper: str, forms=()):
    """Dimensiunea în mm: întâi formatele imprimantei, apoi cele standard, apoi „594x1500”. None dacă nu e cunoscut."""
    low = paper.strip().lower()
    for name, w, h in forms:
        if name.lower() == low:
            return w, h
    for name, size in PAPERS.items():
        if name.lower() == low:
            return size
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*[x×]\s*(\d+(?:\.\d+)?)(?:\s*mm)?", low)
    if m and min(float(m[1]), float(m[2])) >= 10:
        return float(m[1]), float(m[2])
    return None


def sort_forms(forms):
    """Formatele A0..A6 primele, restul în ordinea driverului."""
    def rank(f):
        s, l = sorted(f[1:3])
        iso = [n for n, v in PAPERS.items() if n[0] == "A" and abs(v[0] - s) < 1 and abs(v[1] - l) < 1]
        return iso[0] if iso else "Z"
    return sorted(forms, key=rank)


def best_form(size, forms, default=""):
    """Formatul imprimantei egal cu pagina PDF (în puncte); altfel cel implicit al imprimantei."""
    a, b = sorted(v / MM for v in size)
    for name, w, h in forms:
        s, l = sorted((w, h))
        if abs(s - a) <= 2 and abs(l - b) <= 2:
            return name
    return default


def preflight(sizes, pages, paper="A4", mode="fit", scale=100.0, forms=()) -> list[str]:
    """Avertismente înainte de a trimite ceva la imprimantă."""
    groups: dict = {}
    for i in pages:
        w, h = sizes[i]
        groups.setdefault((round(w / MM), round(h / MM)), []).append(i + 1)
    msgs = []
    if len({tuple(sorted(k)) for k in groups}) > 1:
        msgs.append(f"Document with {len(groups)} different page sizes.")
    known = paper_mm(paper, forms) if paper != "auto" else None
    if known and mode != "fit":
        a, b = sorted(known)
        k = 1.0 if mode == "actual" else scale / 100
        for (w, h), nums in groups.items():
            s, l = sorted((w * k, h * k))
            if s > a + 1 or l > b + 1:
                msgs.append(f"{len(nums)} page(s) of {w}×{h} mm exceed the {paper} sheet and will be cut off "
                            f"(first: {nums[0]}). Choose \"Fit to paper\".")
    return msgs


def _app():
    import sys
    from PySide6.QtGui import QGuiApplication
    return QGuiApplication.instance() or QGuiApplication(sys.argv[:1])


def _list(conn):
    _app()
    from PySide6.QtPrintSupport import QPrinterInfo
    conn.send((QPrinterInfo.availablePrinterNames(), QPrinterInfo.defaultPrinterName()))


def _forms(conn, printer):
    from .gdi import Printer
    p = Printer(printer)
    forms, big = p.forms(), p.largest()
    if big and min(big) < 10:
        big = None
    default = next((f[0] for f in forms if f[3] == p.dm.paper), "")
    # unele drivere pretind că acceptă orice dimensiune, dar trec pe ascuns la Letter: întrebăm cu una neobișnuită
    custom = p.sheet(min(123, big[0] if big else 123), min(187, big[1] if big else 187), False, None)
    p.close()
    conn.send({"forms": sort_forms([f[:3] for f in forms]), "default": default, "custom": custom,
               "max": (round(big[0]), round(big[1])) if big else None})


def _ask(fn, args, empty, timeout):
    """Întrebările către drivere pot bloca (imprimante de rețea oprite), deci rulează separat, cu limită de timp."""
    ctx = mp.get_context("spawn")
    a, b = ctx.Pipe(False)
    p = ctx.Process(target=fn, args=(b, *args), daemon=True)
    p.start()
    b.close()
    try:
        return a.recv() if a.poll(timeout) else empty
    except EOFError:
        return empty
    finally:
        p.kill()


def list_printers(timeout=10):
    return _ask(_list, (), ([], ""), timeout)


def printer_forms(printer, timeout=20) -> dict:
    """Formatele înregistrate în driver: standard, plotter și cele adăugate de utilizator în Windows."""
    return _ask(_forms, (printer,), {"forms": [], "default": "", "custom": True, "max": None}, timeout)


def outside(rect, area):
    """Cât iese un dreptunghi din zona tipăribilă: (stânga, sus, dreapta, jos), în puncte pe foaie."""
    x, y, w, h = rect
    ax, ay, aw, ah = area
    return tuple(v if v > .1 * MM else 0.0 for v in (ax - x, ay - y, x + w - ax - aw, y + h - ay - ah))


def nominal_sheet(paper, forms, size, orientation):
    """Foaia presupusă, când driverul nu răspunde: dimensiunea standard, fără margini cunoscute."""
    mm = (paper_mm(paper, forms) if paper != "auto" else None) or [v / MM for v in size]
    land = orientation == "landscape" or (orientation == "auto" and size[0] > size[1])
    s, l = (v * MM for v in sorted(mm))
    w, h = (l, s) if land else (s, l)
    return (w, h), (0.0, 0.0, w, h)


def page_image(path, pno, password=None, gray=False, side=1400):
    """Pagina pentru previzualizare: (lățime, înălțime, octeți RGB, conținutul ca fracții din pagină sau None)."""
    import numpy as np
    import pymupdf
    from .docs import open_doc
    doc = open_doc(path, password)
    try:
        page = doc[pno]
        z = side / max(page.rect.width, page.rect.height)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(z, z), colorspace=pymupdf.csGRAY if gray else pymupdf.csRGB, alpha=False)
        a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width * pix.n]
        a = a.reshape(pix.height, pix.width, pix.n)
        ink = np.abs(a.astype(np.int16) - np.median(a[::4, ::4], axis=(0, 1))).max(axis=2) > 18
        rows, cols = np.flatnonzero(ink.any(axis=1)), np.flatnonzero(ink.any(axis=0))
        box = (cols[0] / pix.width, rows[0] / pix.height, (cols[-1] + 1) / pix.width, (rows[-1] + 1) / pix.height) if len(rows) else None
        return pix.width, pix.height, (np.repeat(a, 3, axis=2) if gray else a).tobytes(), box and tuple(map(float, box))
    finally:
        doc.close()


def _probe(conn):
    p = forms = None
    while True:
        try:
            printer, paper, orientation, gray, duplex, size = conn.recv()
        except (EOFError, OSError):
            return
        try:
            if p is None or p.name != printer:
                from .gdi import Printer
                if p:
                    p.close()
                p = None
                p = Printer(printer)
                forms = p.forms()
            p.options(1, gray, duplex)
            _choose_sheet(p, forms, SimpleNamespace(width=size[0], height=size[1]),
                          PrintJob("", paper=paper, orientation=orientation))
            conn.send((p.seen[:2], ""))
        except Exception as e:
            conn.send((None, str(e)))


class SheetProbe:
    """Întreabă driverul ce foaie și ce margini va folosi, prin aceeași alegere ca la tipărire.
    Rulează separat: un driver blocat nu ține dialogul. Contează numai ultima întrebare."""

    def __init__(self, on_answer, timeout=20):
        self.on_answer, self.timeout = on_answer, timeout
        self.cond, self.want, self.over, self.proc = threading.Condition(), None, False, None
        threading.Thread(target=self._loop, daemon=True).start()

    def ask(self, question):
        with self.cond:
            self.want = question
            self.cond.notify()

    def stop(self):
        with self.cond:
            self.over = True
            self.cond.notify()
        if self.proc:
            self.proc.kill()

    def _loop(self):
        pipe = None
        while True:
            with self.cond:
                self.cond.wait_for(lambda: self.over or self.want)
                if self.over:
                    return
                q, self.want = self.want, None
                if self.proc is None:
                    pipe, far = mp.get_context("spawn").Pipe()
                    self.proc = mp.get_context("spawn").Process(target=_probe, args=(far,), daemon=True)
                    self.proc.start()
                    far.close()
            answer = None, "The printer did not answer"
            try:
                pipe.send(q)
                if pipe.poll(self.timeout):
                    answer = pipe.recv()
                else:
                    raise TimeoutError
            except (OSError, EOFError):
                self.proc.kill()
                self.proc = None
            if not self.over:
                try:
                    self.on_answer(q, *answer)
                except RuntimeError:
                    return  # dialogul nu mai există


def _run(conn, job: dict):
    try:
        _print(conn, PrintJob(**job))
        conn.send(("done",))
    except Exception as e:
        conn.send(("error", f"{type(e).__name__}: {e}"))


def _choose_sheet(p, forms, rect, job: PrintJob) -> None:
    """Setează foaia pentru o pagină; aruncă eroare dacă driverul a refuzat formatul cerut explicit."""
    land = job.orientation == "landscape" or (job.orientation == "auto" and rect.width > rect.height)

    def use(form):  # formatele definite culcat (Ledger) se rotesc invers
        return p.sheet(form[1], form[2], land != (form[1] > form[2]), form[3])
    if job.paper != "auto":
        low = job.paper.strip().lower()
        form = next((f for f in forms if f[0].lower() == low), None)
        if form is None:
            mm = paper_mm(job.paper)
            if mm is None:
                raise ValueError(f"The printer has no paper format named \"{job.paper}\"")
            s, l = sorted(mm)
            form = next((f for f in forms if abs(min(f[1:3]) - s) <= 1 and abs(max(f[1:3]) - l) <= 1), None)
            if form is None:
                if not p.sheet(s, l, land, None):
                    raise ValueError(f"The printer does not accept a custom size of {s:g} × {l:g} mm")
                return
        if not use(form):
            raise ValueError(f"The printer refused the format \"{form[0]}\"")
        return
    s, l = sorted((rect.width / MM, rect.height / MM))
    same = next((f for f in forms if abs(min(f[1:3]) - s) <= 2 and abs(max(f[1:3]) - l) <= 2), None)
    if same and use(same) or p.sheet(s, l, land, None):
        return
    # nici format identic, nici dimensiune liberă: cea mai mică foaie care cuprinde pagina, altfel cea mai mare
    fits = [f for f in forms if min(f[1:3]) >= s - 1 and max(f[1:3]) >= l - 1]
    area = lambda f: f[1] * f[2]  # noqa: E731
    if forms:
        use(min(fits, key=area) if fits else max(forms, key=area))


def _print(conn, job: PrintJob):
    import numpy as np
    import pymupdf
    from .docs import open_doc
    from .gdi import Printer, default_printer

    pymupdf.TOOLS.mupdf_display_errors(False)
    doc = open_doc(job.path, job.password)
    pages = job.pages if job.pages is not None else list(range(doc.page_count))
    if not pages:
        raise ValueError("No pages to print")
    p = Printer(job.printer or default_printer())
    try:
        forms = p.forms()
        repeat = p.options(job.copies, job.gray, job.duplex)
        _choose_sheet(p, forms, doc[pages[0]].rect, job)
        p.start(job.path.replace("\\", "/").rsplit("/", 1)[-1], job.output)
        todo = pages * repeat
        for n, i in enumerate(todo):
            conn.send(("page", n, len(todo)))
            page = doc[i]
            if n:
                _choose_sheet(p, forms, page.rect, job)
            p.page()
            _draw(conn, p, page, job, np, pymupdf)
            p.end_page()
        p.finish()
    finally:
        p.close()
        doc.close()


STRIP = 1024


def _draw(conn, p, page, job, np, pymupdf):
    """Pagina trece în fâșii, deci un A0 la 600 DPI nu cere mai multă memorie decât un A4."""
    sheet, area, (rx, ry) = p.metrics()
    W, H = page.rect.width, page.rect.height
    (x, y, w, h), s = placement(W, H, sheet, area, job.scale_mode, job.scale)
    z = min(job.dpi, max(rx, ry)) / 72 * s           # pixeli de imagine pe punct de pagină
    kx, ky = w * rx / 72 / (W * z), h * ry / 72 / (H * z)
    # doar partea care cade pe foaie
    left, right = max(0.0, -x / s), min(W, (sheet[0] - x) / s)
    top, bottom = max(0.0, -y / s), min(H, (sheet[1] - y) / s)
    if right <= left or bottom <= top:
        return
    dl, m = page.get_displaylist(), pymupdf.Matrix(z, z)
    row, last = int(top * z), int(np.ceil(bottom * z))
    while row < last:
        end = min(last, row + STRIP)
        pix = dl.get_pixmap(matrix=m, colorspace=pymupdf.csGRAY if job.gray else pymupdf.csRGB, alpha=0,
                            clip=pymupdf.Rect(left, row / z, right, end / z))
        if pix.width and pix.height:
            a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, -1)
            a = np.repeat(a, 3, axis=2) if job.gray else a[:, :, ::-1]
            X, Y = x * rx / 72, y * ry / 72
            p.strip(a, round(X + pix.x * kx), round(Y + pix.y * ky),
                    round(X + (pix.x + pix.width) * kx), round(Y + (pix.y + pix.height) * ky))
        conn.send(("alive",))
        row = end


def print_pdf(job: PrintJob, progress=None, cancelled=lambda: False, stall=STALL_S) -> None:
    ctx = mp.get_context("spawn")
    a, b = ctx.Pipe(False)
    p = ctx.Process(target=_run, args=(b, asdict(job)), daemon=True)
    p.start()
    b.close()
    last = time.monotonic()
    try:
        while True:
            if cancelled():
                raise InterruptedError("Printing cancelled")
            if a.poll(0.2):
                try:
                    msg = a.recv()
                except EOFError:
                    raise RuntimeError("The printer driver closed unexpectedly") from None
                last = time.monotonic()
                if msg[0] == "done":
                    return
                if msg[0] == "error":
                    raise RuntimeError(msg[1])
                if progress and msg[0] == "page":
                    progress(msg[1], msg[2], "Printing")
            elif time.monotonic() - last > stall:
                raise PrintStalled(f"The printer did not respond for {stall:.0f} seconds")
    finally:
        if p.is_alive():
            p.join(1)
            p.kill()


def load_profiles() -> dict:
    return paths.load_json("imprimante.json", {})


def save_profile(name: str, job: PrintJob) -> None:
    d = load_profiles()
    d[name] = {k: v for k, v in asdict(job).items() if k not in ("path", "pages", "password", "output")}
    paths.save_json("imprimante.json", d)
