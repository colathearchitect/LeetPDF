"""Fereastra reală, neafișată pe ecran: clicuri și taste, apoi verificarea fișierelor rezultate."""
import os
import time

import pymupdf
import pytest
from conftest import scan_image, scan_pdf, text_pdf
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox

SHOTS = os.environ.get("LEETPDF_SHOTS")


@pytest.fixture(scope="module")
def app(_home):
    from leetpdf.ui.theme import theme
    a = QApplication.instance() or QApplication([])
    a.setStyle("windows11")
    theme.choice = "light"
    theme.apply(a)
    return a


@pytest.fixture
def win(app, monkeypatch):
    from leetpdf.ui.window import Window
    boxes = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: boxes.append(a[2]))
    monkeypatch.setattr(QMessageBox, "information", lambda *a: boxes.append(a[2]))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    w = Window()
    w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    w.resize(1400, 900)
    w.boxes = boxes
    monkeypatch.setattr(w, "_offer_open", lambda f, text: boxes.append(text))
    w.show()
    yield w
    for s in w.tabs:
        s.saved = s.pos
    wait(lambda: not w.busy)
    w.close()


def wait(cond, timeout=40):
    t = time.time()
    while not cond():
        QApplication.processEvents()
        time.sleep(0.005)
        assert time.time() - t < timeout, "timp depășit"
    QApplication.processEvents()


def ready(w):
    wait(lambda: w.s is not None and w.s.info is not None and not w.busy and w.view.sizes)


def rendered(w):
    v = w.view

    def done():
        s = v._scale()
        return all(t in v.cache for i in v._visible() if i not in v.errors for t in v._tiles(i, s, v._clip(i)))
    wait(done)


def shot(w, name):
    if SHOTS:
        for _ in range(30):
            QApplication.processEvents()
            time.sleep(0.01)
        w.grab().save(os.path.join(SHOTS, name + ".png"))


def mouse(v, kind, pos, button=Qt.MouseButton.LeftButton, mods=Qt.KeyboardModifier.NoModifier):
    t = {"down": QEvent.Type.MouseButtonPress, "move": QEvent.Type.MouseMove, "up": QEvent.Type.MouseButtonRelease}[kind]
    b = Qt.MouseButton.NoButton if kind == "move" else button
    e = QMouseEvent(t, QPointF(pos), QPointF(pos), b, button, mods)
    {"down": v.mousePressEvent, "move": v.mouseMoveEvent, "up": v.mouseReleaseEvent}[kind](e)


def drag(v, a, b, mods=Qt.KeyboardModifier.NoModifier):
    mouse(v, "down", a, mods=mods)
    mouse(v, "move", (a + b) / 2, mods=mods)
    mouse(v, "move", b, mods=mods)
    mouse(v, "up", b, mods=mods)


def at(v, page, x, y):
    r = v.page_rect(page)
    return QPointF(r.x() + x * v.zoom, r.y() + y * v.zoom)


def test_home_and_themes(win, app):
    from leetpdf.ui.theme import theme
    shot(win, "start_deschis")
    win._toggle_theme()
    assert theme.dark
    shot(win, "start_intunecat")
    win._toggle_theme()
    assert not theme.dark


def test_open_scroll_zoom(win, tmp_path):
    f = text_pdf(tmp_path / "Contract.pdf", 40, (0, 90, 180, 270))
    win.open(f)
    ready(win)
    rendered(win)
    win.view.go_to(25)
    assert win.view.page == 25 and win.page_edit.text() == "26"
    assert win.page_size.text() == "A4 landscape · 297 × 210 mm"
    win.view.set_zoom(3.0)
    assert win.view.page == 25
    rendered(win)
    wait(lambda: 25 in win.view.previews)
    shot(win, "sticla")


def test_hundred_tabs_always_fit(win, tmp_path):
    files = [text_pdf(tmp_path / f"Document {i:03}.pdf", 1) for i in range(100)]
    win.open_many(files[:3])
    ready(win)
    rendered(win)
    shot(win, "file_3")
    t = time.time()
    win.open_many(files)
    assert time.time() - t < 1.5
    assert len(win.tabs) == 100
    for width in (860, 1400):
        win.resize(width, 900)
        QApplication.processEvents()
        rs = win.strip.rects()
        assert len(rs) == 100 and rs[-1].right() <= win.strip.width() - 30 and min(r.width() for r in rs) > 5
        assert rs[win.strip.current].width() >= 100
    mid = win.strip.rects()[70].center()
    mouse(win.strip, "down", mid)
    mouse(win.strip, "up", mid)
    ready(win)
    assert win.s.path.endswith("Document 070.pdf")
    rendered(win)
    shot(win, "file_100")
    mouse(win.strip, "up", win.strip.rects()[10].center(), Qt.MouseButton.MiddleButton)
    assert len(win.tabs) == 99 and win.s.path.endswith("070.pdf")


def test_fast_tab_switching_ignores_late_tiles(win, tmp_path, capfd):
    fs = [text_pdf(tmp_path / f"{i}.pdf", 30) for i in range(4)]
    win.open_many(fs)
    ready(win)
    for k in range(12):
        win.activate(win.tabs[k % 4])
        for _ in range(k % 5):
            QApplication.processEvents()
            time.sleep(0.01)
    win.activate(None)
    for _ in range(40):
        QApplication.processEvents()
        time.sleep(0.01)
    assert "Error" not in capfd.readouterr().err
    win.activate(win.tabs[2])
    ready(win)
    rendered(win)


def test_tab_keeps_position_and_edits(win, tmp_path):
    from leetpdf.core.stamps import Stamp
    a, b = text_pdf(tmp_path / "a.pdf", 20), text_pdf(tmp_path / "b.pdf", 5)
    win.open_many([a, b])
    ready(win)
    win.view.set_zoom(2.0)
    win.view.go_to(12)
    win.view.stamps.append(Stamp(page=12, text="X"))
    win._commit_stamps()
    pos = win.view.verticalScrollBar().value()
    win.activate(win.tabs[1])
    ready(win)
    assert not win.view.stamps and not win.s.dirty
    win.activate(win.tabs[0])
    ready(win)
    assert (win.view.verticalScrollBar().value(), win.view.zoom) == (pos, 2.0)
    assert len(win.view.stamps) == 1 and win.s.dirty


def test_stamp_drag_resize_rotate_undo_save(win, tmp_path):
    from leetpdf.core.stamps import Stamp
    f = text_pdf(tmp_path / "a.pdf", 2)
    win.open(f)
    ready(win)
    v = win.view
    s = Stamp(page=0, x=200, y=300, w=120, h=50, text="APROBAT\n{date}", border=True)
    v.stamps.append(s)
    v.selected = s
    win._commit_stamps()
    drag(v, at(v, 0, 260, 325), at(v, 0, 330, 425), Qt.KeyboardModifier.ControlModifier)
    assert abs(s.x - 270) < 1.5 and abs(s.y - 400) < 1.5
    drag(v, at(v, 0, s.x + s.w, s.y + s.h), at(v, 0, s.x + s.w + 60, s.y + s.h + 20), Qt.KeyboardModifier.ControlModifier)
    assert abs(s.w - 180) < 2 and abs(s.h - 70) < 2
    c = (s.x + s.w / 2, s.y + s.h / 2)
    drag(v, at(v, 0, c[0], s.y) - QPointF(0, 22), at(v, 0, c[0] + 100, c[1]))
    assert abs(s.angle - 90) < 1
    rendered(win)
    shot(win, "stampila")
    for _ in range(3):
        win.history(-1)
    assert (win.view.stamps[0].x, win.view.stamps[0].angle) == (200, 0)
    for _ in range(3):
        win.history(1)
    assert abs(win.view.stamps[0].angle - 90) < 1
    win.save()
    ready(win)
    wait(lambda: not win.s.dirty)
    assert "APROBAT" in pymupdf.open(f)[0].get_text() and not win.boxes


@pytest.mark.parametrize("key", ["rotate", "blank"])
def test_tools_panel_stays_put(win, tmp_path, key):
    """Butoanele se dezactivează cât lucrează programul; panoul nu are voie să deruleze după focus."""
    win.open(text_pdf(tmp_path / "a.pdf", 3))
    ready(win)
    win.activateWindow()
    b = win.tool[key]
    area = b.parentWidget().parentWidget().parentWidget()
    bar = area.verticalScrollBar()
    assert bar.maximum() > 100
    for start in (0, 150):
        for _ in range(2):
            bar.setValue(start)
            b.setFocus(Qt.FocusReason.MouseFocusReason)
            b.click()
            ready(win)
            assert bar.value() == start
    assert win.focusWidget() is win.view


def test_edit_scanned_page(win, tmp_path, monkeypatch):
    f = scan_pdf(tmp_path / "s.pdf", [scan_image(1)])
    win.open(f)
    ready(win)
    win.set_mode("edit")
    wait(lambda: win.view.lines.get(0))
    assert not win.s.dirty
    ln = next(x for x in win.view.lines[0] if "Beneficiarul" in x["text"])
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: (ln["text"].replace("suma", "datoria"), True))
    p = at(win.view, 0, (ln["rect"][0] + ln["rect"][2]) / 2, (ln["rect"][1] + ln["rect"][3]) / 2)
    mouse(win.view, "move", p)
    shot(win, "scan_editare")
    mouse(win.view, "down", p)
    ready(win)
    wait(lambda: win.view.lines.get(0))
    rendered(win)
    shot(win, "scan_editat")
    assert "datoria" in pymupdf.open(win.s.current)[0].get_text()
    win.history(-1)
    ready(win)
    assert "datoria" not in pymupdf.open(win.s.current)[0].get_text()
    win.history(1)
    ready(win)
    win.save()
    ready(win)
    assert "achită datoria" in pymupdf.open(f)[0].get_text() and not win.boxes, win.boxes


def test_edit_pages_undo_redo_save(win, tmp_path, monkeypatch):
    f = text_pdf(tmp_path / "a.pdf", 4)
    win.open(f)
    ready(win)
    win.set_mode("edit")
    wait(lambda: win.view.lines.get(0))
    ln = next(x for x in win.view.lines[0] if "Valoare" in x["text"])
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Valoare totală: 99 lei", True))
    p = at(win.view, 0, (ln["rect"][0] + ln["rect"][2]) / 2, (ln["rect"][1] + ln["rect"][3]) / 2)
    mouse(win.view, "move", p)
    shot(win, "editare")
    mouse(win.view, "down", p)
    ready(win)
    win._reorder([3, 0, 1, 2])
    ready(win)
    win.set_mode("redact")
    drag(win.view, at(win.view, 0, 60, 80), at(win.view, 0, 300, 105))   # „Pagina numarul 4”
    ready(win)
    assert win.s.pos == 3
    win.history(-1)
    ready(win)
    assert "numarul 4" in pymupdf.open(win.s.current)[0].get_text()
    win.history(1)
    ready(win)
    assert "numarul 4" not in pymupdf.open(win.s.current)[0].get_text()
    win.save()
    ready(win)
    d = pymupdf.open(f)
    assert "numarul 4" not in d[0].get_text() and "99 lei" in d[1].get_text() and d.page_count == 4
    assert not win.boxes, win.boxes


def test_ocr_dialog_languages(win, monkeypatch):
    from leetpdf.core import ocr, paths
    from leetpdf.ui import dialogs
    if len(ocr.languages()) < len(ocr.LANGS):
        pytest.skip("lipsesc modelele")
    monkeypatch.setattr(ocr, "language", lambda: "bul+eng")
    seen = {}

    def run(form):
        x = form.w["lang"]
        seen.update(all=[x.itemText(i) for i in range(x.count())], now=x.currentData())
    monkeypatch.setattr(dialogs.Form, "run", run)
    dialogs.ocr(win)
    assert seen["now"] == "bul+eng" and seen["all"] == list(ocr.LANGS.values())


def test_ocr_then_search(win, tmp_path, monkeypatch):
    from leetpdf.core import paths
    from leetpdf.ui import dialogs
    if paths.tessdata() is None:
        pytest.skip("lipsesc modelele")
    f = scan_pdf(tmp_path / "scan.pdf", [scan_image(2.0)])
    win.open(f)
    ready(win)
    monkeypatch.setattr(dialogs, "ocr", lambda p: {"lang": "ron+eng", "pages": "", "deskew": True, "despeckle": True,
                                                   "contrast": True, "force": False})
    win.ocr()
    ready(win)
    wait(lambda: win.s.dirty)
    win.find.setText("ștampila")
    win.search()
    wait(lambda: win.view.hits)
    rendered(win)
    shot(win, "ocr_cautare")
    assert len(win.view.hits) >= 3 and not win.boxes


def test_tools_from_window(win, tmp_path, monkeypatch):
    from leetpdf.ui import dialogs
    f = scan_pdf(tmp_path / "scan.pdf", [scan_image(), scan_image()])
    win.open(f)
    ready(win)
    out = str(tmp_path / "mic.pdf")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (out, ""))
    monkeypatch.setattr(dialogs, "compress", lambda p: {"level": "strong"})
    win.compress()
    ready(win)
    assert os.path.getsize(out) < os.path.getsize(f) and "smaller" in win.boxes[-1]
    d = tmp_path / "img"
    d.mkdir()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(d))
    monkeypatch.setattr(dialogs, "to_images", lambda p: {"fmt": "jpg", "dpi": 72, "pages": ""})
    win.pdf_to_images()
    ready(win)
    assert len(list(d.iterdir())) == 2


def test_password_and_garbage(win, tmp_path, monkeypatch):
    d = pymupdf.open(text_pdf(tmp_path / "a.pdf", 1))
    e = str(tmp_path / "e.pdf")
    d.save(e, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="abc", owner_pw="x")
    tries = iter([("gresit", True), ("abc", True)])
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: next(tries))
    win.open(e)
    ready(win)
    rendered(win)
    (tmp_path / "rau.pdf").write_bytes(b"nu sunt pdf" * 50)
    win.open(tmp_path / "rau.pdf")
    wait(lambda: win.boxes)
    wait(lambda: len(win.tabs) == 1)
    assert win.s.path == e


FORMS = {"forms": [("A4", 210.0, 297.0), ("A3", 297.0, 420.0), ("Rola 914", 914.0, 3000.0)], "default": "A3",
         "custom": True, "max": (914, 15000)}


def test_print_dialog_follows_the_printer(win, monkeypatch):
    """Formatele vin din driver pentru fiecare imprimantă, fără să blocheze dialogul."""
    from leetpdf.core import printing
    from leetpdf.ui import dialogs

    def slow(name, timeout=20):
        time.sleep(0.4)
        return {"forms": [("Eticheta", 60.0, 40.0)], "default": "Eticheta", "custom": False, "max": None}
    monkeypatch.setattr(printing, "printer_forms", slow)
    d = dialogs.PrintDialog(win, [(595, 842)], 0, ["Plotter", "Etichete"], "Plotter", FORMS)
    t = time.time()
    d.w["printer"].setCurrentIndex(1)
    assert time.time() - t < 0.3 and not d.ok.isEnabled()
    wait(lambda: d.ok.isEnabled())
    assert d.job("x").paper == "Eticheta" and d.w["paper"].findData("custom") < 0
    d.w["printer"].setCurrentIndex(0)
    assert d.job("x").paper == "A4"
    d.close()


def test_print_preview(win, tmp_path, monkeypatch):
    """Foaia, marginile și tăierea se văd înainte de tipărire, pentru fiecare pagină aleasă."""
    from leetpdf.core import printing
    from leetpdf.ui import dialogs
    MM, asked = printing.MM, []

    class Probe:                             # un plotter cu margini de 5 mm
        def __init__(self, answer):
            self.answer = answer

        def ask(self, q):
            asked.append(q)
            (w, h), _ = printing.nominal_sheet(q[1], FORMS["forms"], q[5], q[2])
            self.answer(q, ((w, h), (5 * MM, 5 * MM, w - 10 * MM, h - 10 * MM)), "")

        def stop(self):
            asked.append("stop")
    monkeypatch.setattr(printing, "SheetProbe", Probe)
    doc = pymupdf.open()
    for w, h in ((210, 297), (594, 420), (210, 297)):
        pg = doc.new_page(width=w * MM, height=h * MM)
        for k in range(12):
            pg.insert_text((w * MM * .12, h * MM * (.12 + k * .065)), "Plan parter, cota 0.00", fontsize=w / 14)
        pg.draw_rect(pg.rect + (60, 60, -60, -60), color=(0, .2, .6), width=2)
    f = str(tmp_path / "plan.pdf")
    doc.save(f)
    d = dialogs.PrintDialog(win, [(p.rect.width, p.rect.height) for p in doc], 0, ["Plotter"], "Plotter", FORMS, f, None, win.jobs.pool)
    d.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    d.show()
    wait(lambda: d.images.get((0, False)))
    d.w["scale_mode"].setCurrentIndex(1)                       # 100%: marginile de 5 mm sunt goale
    wait(lambda: "only blank margins" in d.facts.text())
    shot(d, "print_a4")
    d.next.click()
    wait(lambda: d.images.get((1, False)) and "Content will be cut off" in d.facts.text())
    assert d.which.text() == "Page 2  ·  2 of 3" and "A2 landscape" in d.facts.text() and "A4 landscape" in d.facts.text()
    shot(d, "print_taiat")
    # în afara zonei tipăribile totul e hașurat cu roșu, înăuntru nimic
    im = d.preview.grab().toImage()
    k, o = d.preview.layout_()
    dpr = im.width() / d.preview.width()

    def reds(x0, x1):
        y = o.y() + d.sheet[0][1] * k / 2
        px = [im.pixelColor(int((o.x() + x * k) * dpr), int((y + j) * dpr)) for x in range(int(x0), int(x1), 6) for j in range(9)]
        return sum(c.red() - c.green() > 25 for c in px) / len(px)
    W = d.sheet[0][0]
    assert reds(W + 10, W + 200) > .9 and reds(20 * MM, W - 20 * MM) < .02
    d.w["scale_mode"].setCurrentIndex(0)
    wait(lambda: "whole page is printed" in d.facts.text())
    shot(d, "print_incadrat")
    d.w["pages"].setText("3")
    wait(lambda: d.which.text() == "Page 3  ·  1 of 1")
    d.w["paper"].setCurrentIndex(d.w["paper"].findData("Rola 914"))
    wait(lambda: asked[-1][1] == "Rola 914" and "914" in d.facts.text())
    d.reject()
    assert asked[-1] == "stop"


def test_print_uses_the_previewed_file(win, tmp_path, monkeypatch):
    from leetpdf.core import printing
    from leetpdf.ui import dialogs
    win.open(text_pdf(tmp_path / "a.pdf", 2))
    ready(win)
    sent = []
    monkeypatch.setattr(printing, "list_printers", lambda *a: (["Plotter"], "Plotter"))
    monkeypatch.setattr(printing, "printer_forms", lambda *a, **k: FORMS)
    monkeypatch.setattr(printing, "print_pdf", lambda job, *a: sent.append(job))
    monkeypatch.setattr(dialogs.PrintDialog, "exec", lambda self: sent.append(self.path) or 1)
    win.print_()
    wait(lambda: len(sent) == 2 and not win.busy)
    assert sent[1].path == sent[0] and sent[1].printer == "Plotter" and not win.boxes


def test_every_document_opens_at_100(win, tmp_path):
    from leetpdf.ui.viewer import FULL
    big = pymupdf.open()
    big.new_page(width=2384, height=3370)   # A0
    big.save(tmp_path / "a0.pdf")
    win.open(text_pdf(tmp_path / "a.pdf", 3))
    ready(win)
    assert win.zoom_btn.text() == "100%" and abs(win.view.page_rect(0).width() - 595 * 96 / 72) < 2
    win.view.set_zoom(3 * FULL)
    assert win.zoom_btn.text() == "300%"
    win.open(tmp_path / "a0.pdf")
    ready(win)
    assert win.zoom_btn.text() == "100%"
    win.activate(win.tabs[0])               # fila deja deschisă își păstrează mărirea
    ready(win)
    assert win.zoom_btn.text() == "300%"
    win.view.set_zoom(FULL)
    win.view.go_to(0)                       # pagina stă între panouri, nu sub ele
    r = win.view.page_rect(0)
    assert r.left() >= win.leftp.geometry().right() - 10 and r.right() <= win.rightp.geometry().left() + 10
    assert r.top() >= win.rightp.geometry().top()


def test_dialogs_build(win, tmp_path, app):
    from leetpdf.core.stamps import Stamp
    from leetpdf.ui import dialogs
    ds = {"stampila": dialogs.StampDialog(win, Stamp(text="Intrare nr. {n:04}\n{date}")),
          "printare": dialogs.PrintDialog(win, [(595, 842), (842, 1191)], 0, ["Plotter"], "Plotter", FORMS),
          "unire": dialogs.FileList(win, "Unește", "PDF (*.pdf)", ["a.pdf", "b.pdf"])}
    ds["printare"].w["scale_mode"].setCurrentIndex(1)
    d = ds["printare"]
    names = [d.w["paper"].itemText(i) for i in range(d.w["paper"].count())]
    assert any(n.startswith("Rola 914") and "914 × 3000 mm" in n for n in names)
    assert d.job("x").paper == "A4"                       # egal cu pagina curentă
    assert "exceed" in d.w["warn"].text()                 # pagina 2 este A3
    d.w["paper"].setCurrentIndex(d.w["paper"].findData("Rola 914"))
    assert "exceed" not in d.w["warn"].text()
    d.w["paper"].setCurrentIndex(d.w["paper"].findData("custom"))
    d.w["pw"].setValue(620)
    d.w["ph"].setValue(1500)
    assert d.job("x").paper == "620x1500"
    for k, d in ds.items():
        d.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        d.show()
        shot(d, "dialog_" + k)
        d.close()


@pytest.fixture
def forms(win, monkeypatch, tmp_path):
    """Dialogurile răspund singure: valorile implicite plus cele cerute de test."""
    from leetpdf.ui import dialogs
    want, seen = {}, []

    def run(self):
        seen.append(self.windowTitle())
        self.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.show()
        if SHOTS:
            shot(self, "unealta_" + "".join(c for c in self.windowTitle() if c.isalnum()))
        self.close()
        return self.table.currentRow() if isinstance(self, dialogs.Table) else {**self.values(), **want}
    monkeypatch.setattr(dialogs.Form, "run", run)
    monkeypatch.setattr(dialogs.Table, "run", run)
    n = iter(range(1000))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda p, t, name, filt="": (
        str(tmp_path / f"out{next(n)}{os.path.splitext(name)[1]}"), ""))
    d = tmp_path / "folder"
    d.mkdir()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(d))
    return want, seen


def saved(tmp_path):
    return max(tmp_path.glob("out*"), key=lambda f: int("".join(c for c in f.stem if c.isdigit())))


def saved_count(tmp_path):
    return len(list(tmp_path.glob("out*")))


def test_edit_tools_with_undo(win, tmp_path, forms, monkeypatch):
    from leetpdf.core import tools
    want, _ = forms
    f = text_pdf(tmp_path / "a.pdf", 3)
    d = pymupdf.open(f)
    d.new_page()
    d.saveIncr()
    win.open(f)
    ready(win)
    steps = 0

    def act(key, **values):
        nonlocal steps
        want.clear()
        want.update(values)
        win.actions_by_key[key]()
        steps += 1
        wait(lambda: win.s.pos == steps and not win.busy, 40)
        ready(win)
        return pymupdf.open(win.s.current)
    assert "2 / 4" in act("headfoot")[1].get_text()
    assert "SECRET" in act("watermark", text="SECRET")[0].get_text()
    assert act("bookmarks", toc="Unu | 1\nDoi | 2").get_toc()[1] == [1, "Doi", 2]
    assert act("props", title="Titlu").metadata["title"] == "Titlu"
    from leetpdf.core.stamps import Stamp
    act("qr", text="salut")
    assert win.view.stamps[0].image
    win.view.stamps[0].x, win.view.stamps[0].y = 200, 300
    win._commit_stamps()
    steps += 1
    act("crop", auto=False, left=10.0, top=20.0)
    s = win.view.stamps[0]                     # ștampila rămâne în același loc pe hârtie
    assert abs(s.x - (200 - 28.35)) < .1 and abs(s.y - (300 - 56.7)) < .1
    win.set_mode("highlight")
    drag(win.view, at(win.view, 0, 30, 20), at(win.view, 0, 300, 60))
    steps += 1
    wait(lambda: win.s.pos == steps and not win.busy)
    ready(win)
    monkeypatch.setattr(QInputDialog, "getMultiLineText", lambda *a, **k: ("de verificat", True))
    win.set_mode("note")
    drag(win.view, at(win.view, 0, 200, 200), at(win.view, 0, 230, 230))
    steps += 1
    wait(lambda: win.s.pos == steps and not win.busy)
    ready(win)
    assert len(list(pymupdf.open(win.s.current)[0].annots())) == 2
    assert not list(act("flatten")[0].annots())
    for _ in range(steps):
        win.history(-1)
        ready(win)
    d = pymupdf.open(win.s.current)
    assert "SECRET" not in d[0].get_text() and not win.view.stamps and round(d[0].rect.width) == 595
    steps = 0
    d = act("blank")
    assert d.page_count == 4 - 1
    assert not win.boxes, win.boxes


def test_every_tool_that_writes_a_file(win, tmp_path, forms, monkeypatch):
    from leetpdf.ui import dialogs
    from leetpdf.ui.window import TOOLS
    want, seen = forms
    f = text_pdf(tmp_path / "a.pdf", 4)
    d = pymupdf.open(f)
    for y in range(3):
        d[0].draw_line((60, 400 + y * 30), (300, 400 + y * 30))
    for x in range(3):
        d[0].draw_line((60 + x * 120, 400), (60 + x * 120, 460))
    for k, t in enumerate(("ion@exemplu.ro", "12", "ana", "7")):
        d[0].insert_text((70 + k % 2 * 120, 420 + k // 2 * 30), t)
    d[0].insert_image((300, 500, 400, 600), stream=pixmap_png())
    d.set_metadata({"author": "Ion"})
    d.save(tmp_path / "doc.pdf")
    other = text_pdf(tmp_path / "b.pdf", 5)
    win.open(tmp_path / "doc.pdf")
    ready(win)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (other, ""))
    monkeypatch.setattr(dialogs.FileList, "exec", lambda self: self.add([other]) or True)
    n = 0
    values = {"protect": {"a": "x", "b": "x"}, "traceable": {"names": "Ion\nAna"}, "find_all": {"q": "numarul 2"}}
    pdfs = ("nup", "booklet", "poster", "halve", "resize", "overlay", "recolor", "protect", "convert", "word", "excel", "text_out", "compare",
            "nest", "estimate", "privacy")
    for key in (*pdfs, "images", "traceable"):
        want.clear()
        want.update(values.get(key, {}))
        win.toast.label.setText("")
        before = saved_count(tmp_path), len(win.boxes)
        win.actions_by_key[key]()
        wait(lambda: not win.busy and (len(win.boxes) > before[1] or saved_count(tmp_path) != before[0]))
        assert key == "estimate" or len(win.boxes) == before[1] + 1, (key, win.boxes[before[1]:])
        if key in pdfs:
            assert saved_count(tmp_path) > before[0], (key, win.boxes[-1])
            assert saved(tmp_path).stat().st_size > 50
            n += 1
    assert "0." in next(b for b in win.boxes if "of roll" in b)
    copy = next((tmp_path / "folder").glob("*Ana*"))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(copy), ""))
    win.actions_by_key["identify"]()
    wait(lambda: "made for Ana" in win.boxes[-1])
    # căutarea în folder deschide fișierul la pagina găsită
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(tmp_path / "folder"))
    want.clear()
    want["q"] = "numarul 3"
    win.actions_by_key["find_all"]()
    wait(lambda: len(win.tabs) == 2)
    ready(win)
    wait(lambda: win.view.page == 2)
    # toate uneltele din listă au o acțiune și o pictogramă reală
    assert {t[0] for t in TOOLS} == set(win.actions_by_key)
    assert len(seen) >= 14 and not any("damaged" in b for b in win.boxes)


def pixmap_png():
    p = pymupdf.Pixmap(pymupdf.csRGB, (0, 0, 40, 40))
    p.clear_with(90)
    return p.tobytes("png")


def test_fill_form(win, tmp_path, forms):
    from test_tools import form_pdf
    want, _ = forms
    f = form_pdf(tmp_path / "f.pdf")
    win.open(f)
    ready(win)
    want.update(nume="Ana", acord=True)
    win.fill_form()
    wait(lambda: win.s.pos == 1)
    ready(win)
    win.save()
    ready(win)
    wait(lambda: not win.s.dirty)
    assert {w.field_name: w.field_value for w in pymupdf.open(f)[0].widgets()}["nume"] == "Ana"


def test_find_a_tool(win, tmp_path):
    win.open(text_pdf(tmp_path / "a.pdf"))
    ready(win)
    shot(win, "unelte")
    win.tool_find.setText("plotter")
    QApplication.processEvents()
    assert [k for k, b in win.tool.items() if not b.isHidden()] == ["nest"]
    shot(win, "cauta_unealta")
    win.tool_find.clear()
    assert not any(b.isHidden() for b in win.tool.values())


def test_all_tools_on_home(win):
    win.more_tools.click()
    shot(win, "start_toate")
    assert "fewer" in win.more_tools.text()


def free_center(w):
    left, _, right, _ = w.view.insets
    return left + (w.view.viewport().width() - left - right) / 2


def pan(w, dx):
    w.set_mode("hand")
    drag(w.view, QPointF(600, 400), QPointF(600 + dx, 400))
    w.set_mode("select")


@pytest.mark.parametrize("width", (900, 1100, 1280, 1400, 1900))
def test_page_stays_centered_unless_wider_than_the_window(win, tmp_path, width):
    from leetpdf.ui.viewer import FULL
    win.resize(width, 900)
    d = pymupdf.open(text_pdf(tmp_path / "a.pdf", 3))
    d.new_page(width=2384, height=1684)           # o planșă lată în același document
    d.save(tmp_path / "m.pdf")
    win.open(tmp_path / "m.pdf")
    ready(win)
    v, h = win.view, win.view.horizontalScrollBar()

    def off(i=0):
        return v.page_rect(i).center().x() - free_center(win)
    assert abs(off()) <= 1
    for dx in (300, -300):
        pan(win, dx)
        assert abs(off()) <= 1 and h.maximum() == 0
    v.set_zoom(.5 * FULL)
    pan(win, 200)
    assert abs(off()) <= 1
    v.set_zoom(4 * FULL)                          # mărită: se poate deplasa, până la margine
    assert abs(off()) <= 1
    pan(win, 150)
    assert abs(off() - 150) <= 1
    for _ in range(12):
        pan(win, 500)
    assert abs(v.page_rect(0).left() - v.insets[0] - 14) <= 2
    v.set_zoom(FULL)
    assert abs(off()) <= 1
    v.go_to(3)                                    # planșa e mai lată decât fereastra
    assert abs(off(3)) <= 1 and h.maximum() > 0
    pan(win, 150)
    assert abs(off(3) - 150) <= 1
    v.go_to(0)
    assert abs(off()) <= 1
    p = QPointF(free_center(win) + 60, 400)       # mărirea cu rotița ține pe loc punctul de sub cursor
    v.set_zoom(5 * FULL)
    a = v._locate(p)
    v.set_zoom(6 * FULL, at=p)
    b = v._locate(p)
    assert abs(a[1] - b[1]) < 1 and abs(a[2] - b[2]) < 1


def test_brand_sits_under_the_tools(win, tmp_path):
    win.open(text_pdf(tmp_path / "a.pdf", 1))
    ready(win)
    for h in (900, 640):
        win.resize(1400, h)
        QApplication.processEvents()
        at = win.brand.mapTo(win.rightp, win.brand.rect().bottomRight())
        assert win.brand.isVisible() and win.rightp.rect().contains(at) and at.y() > win.rightp.height() - 60
    win.resize(1400, 900)
    rendered(win)
    shot(win, "sigla")
    win._toggle_theme()
    shot(win, "sigla_dark")
    win._toggle_theme()


def test_full_screen_shows_only_the_page(win, tmp_path):
    from PySide6.QtTest import QTest
    d = pymupdf.open(text_pdf(tmp_path / "a.pdf", 4))
    d.new_page(width=2384, height=1684)
    d.save(tmp_path / "m.pdf")
    win.open(tmp_path / "m.pdf")
    ready(win)
    v = win.view
    v.set_zoom(2.0)
    v.go_to(1)
    win._toggle(win.leftp)                       # un panou ascuns de utilizator rămâne ascuns la ieșire
    win.a_full.trigger()
    QApplication.processEvents()
    assert win.isFullScreen() and v.solo and v.page == 1
    assert win.strip.isHidden() and win.work.bar.isHidden() and win.rightp.isHidden() and not win.fullbar.isHidden()

    def fills():
        r, W, H = v.page_rect(v.page), v.viewport().width(), v.viewport().height()
        return v._visible() == [v.page] and abs(r.center().x() - W / 2) <= 1 and abs(r.center().y() - H / 2) <= 1 \
            and min(abs(r.width() - W), abs(r.height() - H)) <= 1 and r.width() <= W + 1 and r.height() <= H + 1
    assert fills() and v.width() == win.width() and v.height() == win.height()
    rendered(win)
    shot(win, "ecran_complet")
    win.fullbar.next.click()
    assert v.page == 2 and win.fullbar.label.text() == "3 / 5"
    QTest.keyClick(v, Qt.Key.Key_Space)
    mouse(v, "down", QPointF(400, 400))
    assert v.page == 4 and fills() and not win.fullbar.next.isEnabled()     # planșa lată, întreagă
    QTest.keyClick(v, Qt.Key.Key_Right)
    assert v.page == 4
    rendered(win)
    shot(win, "ecran_complet_lat")
    win.fullbar.prev.click()
    assert v.page == 3
    win.fullbar.rest()
    assert win.fullbar.isHidden()
    mouse(v, "move", QPointF(500, 500))
    assert not win.fullbar.isHidden()
    QTest.keyClick(v, Qt.Key.Key_Escape)
    QApplication.processEvents()
    assert not win.isFullScreen() and not v.solo and v.page == 3 and v.zoom == 2.0
    assert not win.strip.isHidden() and not win.work.bar.isHidden() and not win.rightp.isHidden() and win.leftp.isHidden()
    win.full_screen()
    win.activate(None)                           # ecranul de start nu rămâne fără bară
    assert not win.isFullScreen() and not win.strip.isHidden()


def test_clear_history(win, tmp_path):
    from leetpdf.core import paths
    f = text_pdf(tmp_path / "secret.pdf", 2)
    win.open(f)
    ready(win)
    rendered(win)
    folder = paths.sub("cache") / "document"        # imagini rămase de la o pagină deschisă mai demult
    folder.mkdir()
    (folder / "0.z").write_bytes(b"x")
    paths.save_json("setari.json", {"tema": "light"})
    stamp = paths.sub("stamps") / "a.png"
    stamp.write_bytes(b"x")
    win.activate(None)
    assert not win.forget.isHidden() and win.recent_box.count() >= 1
    shot(win, "acasa_istoric")
    win.forget.click()
    assert win.recent_box.count() == 0 and win.recent_title.isHidden() and win.forget.isHidden()
    assert paths.load_json("recente.json", []) == [] and not folder.exists() and not paths.has_history()
    assert os.path.exists(f) and stamp.exists() and paths.load_json("setari.json", {}) == {"tema": "light"}
    win.activate(win.tabs[0])                       # documentul rămas deschis merge mai departe
    ready(win)
    win.view.set_zoom(2.5)
    rendered(win)
    assert not win.view.errors


def test_donate_link_opens_only_on_click(win, monkeypatch):
    from leetpdf.ui import window
    seen = []
    monkeypatch.setattr(window.QDesktopServices, "openUrl", lambda u: seen.append(u.toString()))
    win.activate(None)
    assert win.donate.isVisible() and win.donate.text() == "Donate if you want, or don\u2019t, idc." and not seen
    shot(win, "acasa_donatie")
    assert win.author.isVisible() and win.author.text() == "Made by colathearchitect"
    assert win.author.y() > win.donate.y()
    win.donate.click()
    assert seen == ["https://ko-fi.com/colathearchitect"]


def test_find_a_tool_on_home(win, monkeypatch):
    ran = []
    monkeypatch.setattr(win, "_from_home", lambda k, need: ran.append(k))
    win.activate(None)
    from leetpdf.ui.window import HOME_TOOLS
    shown = lambda: {k for k, b in win.home_tools.items() if b.isVisible()}
    assert win.home_find.isVisible() and shown() == set(HOME_TOOLS)
    win.home_find.setText("rotate")               # nu e printre cele 12 de sus
    assert "rotate" in shown() and len(shown()) < 8 and not win.more_tools.isVisible()
    shot(win, "cauta_rotate")
    win.home_find.returnPressed.emit()
    assert ran == ["rotate"]
    win.home_find.setText("merge PDF")
    win.home_find.returnPressed.emit()
    assert ran[1:] == ["merge"]
    win.home_find.setText("pdf")
    shot(win, "cauta_pdf")
    win.home_find.setText("zzzz")
    win.home_find.returnPressed.emit()
    assert not shown() and len(ran) == 2
    win.home_find.clear()
    assert shown() == set(HOME_TOOLS) and win.more_tools.isVisible()
    win.more_tools.click()
    win.home_find.setText("stamp")
    win.home_find.clear()
    assert shown() == set(win.home_tools)         # lista întreagă rămâne deschisă dacă era
    win.more_tools.click()


def test_version_in_the_corner(win, tmp_path):
    from leetpdf import __version__
    win.activate(None)
    v = win.home_version
    assert v.isVisible() and v.text() == f"v{__version__}"
    at = v.mapTo(win, v.rect().bottomRight())
    assert win.width() - at.x() < 40 and win.height() - at.y() < 40
    shot(win, "versiune_acasa")
    win.open(text_pdf(tmp_path / "a.pdf", 1))
    ready(win)
    wait(win.version.isVisible)
    assert win.version.text() == v.text()
    assert not win.version.geometry().intersects(win.brand.geometry())
    shot(win, "versiune")


def test_about_shows_license_and_uninstalls_only_after_confirmation(win, monkeypatch):
    from leetpdf import COPYRIGHT
    from leetpdf.ui import about
    from PySide6.QtWidgets import QLabel
    opened = []
    monkeypatch.setattr(about.os, "startfile", lambda p: opened.append(str(p)), raising=False)
    d = about.About(win)
    text = " ".join(x.text() for x in d.findChildren(QLabel))
    assert COPYRIGHT in text and "Affero" in text and "NO WARRANTY" in text and "ontact" not in text and "ko-fi" not in text
    d.license.click()
    d.parts.click()
    assert [os.path.exists(p) for p in opened] == [True, True]
    monkeypatch.setattr(QMessageBox, "exec", lambda self: 0)
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda self: None)
    d.uninstall()
    assert not win.remove_on_exit and win.isVisible()
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda self: next(b for b in self.buttons() if b.text() == "Uninstall"))
    monkeypatch.setattr(win, "busy", True)
    d.uninstall()                                   # o operație în curs oprește și dezinstalarea
    assert not win.remove_on_exit and win.isVisible()
    monkeypatch.undo()


def press(win, key):
    """Apasă butonul adevărat din panoul de unelte."""
    ready(win)
    assert win.tool[key].isEnabled(), key
    win.tool[key].click()


def test_page_tools_by_their_buttons(win, tmp_path, forms, monkeypatch):
    """Stamp, Text Box, Delete Image, Redact, Delete Pages: buton, clic pe pagină, salvare, apoi se verifică fișierul."""
    from leetpdf.ui import dialogs
    want, _ = forms
    f = str(tmp_path / "doc.pdf")
    d = pymupdf.open(text_pdf(tmp_path / "a.pdf", 4))
    d[0].insert_image((300, 500, 400, 600), stream=pixmap_png())
    d.save(f)
    win.open(f)
    ready(win)

    def changed(pos):
        wait(lambda: win.s.pos == pos and not win.busy)
        ready(win)
        return pymupdf.open(win.s.current)
    press(win, "text")
    want["text"] = "Text nou"
    drag(win.view, at(win.view, 0, 60, 300), at(win.view, 0, 300, 360))
    assert "Text nou" in changed(1)[0].get_text()
    press(win, "delimg")
    mouse(win.view, "down", at(win.view, 0, 350, 550))
    mouse(win.view, "up", at(win.view, 0, 350, 550))
    assert not changed(2)[0].get_image_info()
    press(win, "redact")
    drag(win.view, at(win.view, 0, 60, 118), at(win.view, 0, 300, 133))
    t = changed(3)[0].get_text()
    assert "1500" not in t and "Randul de dedesubt" in t
    win.set_mode("select")

    def fill(self):
        self.w["text"].setPlainText("APROBAT {n:03}")
        self.w["pages"].setText("all")
        self.accept()
        return self.result()
    monkeypatch.setattr(dialogs.StampDialog, "exec", fill)
    press(win, "stamp")
    wait(lambda: len(win.view.stamps) == 4)
    press(win, "delete")
    wait(lambda: len(win.view.sizes) == 3 and not win.busy)
    ready(win)
    win.save()
    ready(win)
    wait(lambda: not win.s.dirty)
    d = pymupdf.open(f)
    assert d.page_count == 3 and [f"APROBAT 00{i + 2}" in p.get_text() for i, p in enumerate(d)] == [True] * 3
    assert "numarul 2" in d[0].get_text() and not win.boxes, win.boxes


def test_file_tools_by_their_buttons(win, tmp_path, forms, monkeypatch):
    """Extract, Merge, Split, Images to PDF, PDF to Images, Enhance, Split a Scanned Stack."""
    from leetpdf.ui import dialogs
    want, _ = forms
    folder = tmp_path / "folder"
    f = text_pdf(tmp_path / "a.pdf", 4)
    other = text_pdf(tmp_path / "b.pdf", 5)
    win.open(f)

    def act(key, **values):
        want.clear()
        want.update(values)
        for x in folder.iterdir():
            x.unlink()
        n = len(win.boxes)
        press(win, key)
        wait(lambda: len(win.boxes) > n and not win.busy, 90)
        return sorted(folder.iterdir())
    act("extract")
    d = pymupdf.open(saved(tmp_path))
    assert d.page_count == 1 and "numarul 1" in d[0].get_text()
    assert len(act("split", every=2)) == 2
    assert [pymupdf.open(x).page_count for x in act("split", ranges="1; 2-4")] == [1, 3]
    pictures = act("p2i", dpi=72)
    assert len(pictures) == 4 and pymupdf.Pixmap(str(pictures[0])).width == 595
    keep = [str(tmp_path / x.name) for x in pictures]
    for a, b in zip(pictures, keep):
        os.replace(a, b)
    monkeypatch.setattr(dialogs.FileList, "exec", lambda self: self.add([other] if "Merge" in self.windowTitle() else keep) or True)
    act("merge")
    assert pymupdf.open(saved(tmp_path)).page_count == 9
    act("i2p")
    assert pymupdf.open(saved(tmp_path)).page_count == 4
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (keep[0], ""))
    act("enhance", mode="ai", scale=2.0)
    assert pymupdf.Pixmap(str(saved(tmp_path))).width == 1190
    d = pymupdf.open()
    for t in ("INVOICE\nInvoice No. 77\nTotal: 10", "continued", "CONTRACT\nContract No. 5", "page two"):
        d.new_page().insert_text((72, 100), t, fontsize=16)
    d.save(tmp_path / "stack.pdf")
    win.open(tmp_path / "stack.pdf")
    r = act("smart")
    assert len(r) == 2 and [pymupdf.open(x).page_count for x in r] == [2, 2], r
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    win.open(scan_pdf(tmp_path / "scan.pdf", [scan_image(dpi=72)], dpi=72))
    for mode in ("document", "ai"):
        act("enhance", mode=mode)
        d = pymupdf.open(saved(tmp_path))
        assert d.page_count == 1 and d[0].get_images() and pixels_dark(d[0]), mode
    assert not any("damaged" in b or "Error" in b for b in win.boxes), win.boxes


def pixels_dark(page):
    """Textul e încă pe pagină: nici goală, nici neagră."""
    from conftest import pixels
    return 0.005 < (pixels(page) < 128).mean() < 0.4


def test_every_tool_has_a_button_that_works(win):
    from leetpdf.ui.window import TOOLS
    assert len(TOOLS) == 47 and {t[0] for t in TOOLS} == set(win.tool) and set(win.tool) <= set(win.actions_by_key)


def test_uninstall_removes_only_our_shortcuts(tmp_path):
    from leetpdf.core import winassoc
    ours, other = tmp_path / "LeetPDF.lnk", tmp_path / "Other.lnk"
    for f in (ours, other):
        f.write_text("x")
    winassoc.remove_shortcuts(tmp_path)          # fără installed.txt nu se atinge nimic
    assert ours.exists()
    (tmp_path / "installed.txt").write_text(f"id\n0.1.0.0\n{ours}\n{other}\n", "utf-8")
    winassoc.remove_shortcuts(tmp_path)
    assert not ours.exists() and other.exists()
