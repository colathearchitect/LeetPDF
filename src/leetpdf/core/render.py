# SPDX-FileCopyrightText: 2026 colathearchitect
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Randare pe tiles în procese separate.

- UI-ul nu încarcă MuPDF: un PDF care îl dărâmă omoară doar un worker, care e repornit.
- Fiecare worker primește un singur tile odată; coada rămâne în procesul principal,
  deci cererile devenite inutile la scroll dispar fără să fie calculate.
- Tiles din aceeași pagină merg la același worker (imaginea scanată se decodează o dată).
"""
from __future__ import annotations

import hashlib
import multiprocessing as mp
import os
import threading
import time
import zlib
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

from . import paths

SLOW_MS = 20      # doar tiles mai scumpe de atât merită ținute pe disc
HANG_S = 45
TILE = 512

CACHE_KEY = "22374181e88141b0f1c9b6e580f508b976623918e1f65f58bf8555cc282721c7"


@dataclass(frozen=True)
class Tile:
    page: int
    scale: float
    x: int
    y: int
    w: int
    h: int


def doc_key(path: str) -> str:
    st = os.stat(path)
    return hashlib.sha1(f"{CACHE_KEY}|{os.path.abspath(path)}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()


def _worker(conn, cache_root: str) -> None:
    import pymupdf
    pymupdf.TOOLS.mupdf_display_errors(False)
    spec = doc = folder = None
    lists: OrderedDict = OrderedDict()

    def render(t: Tile):
        nonlocal doc
        f = folder / f"{t.page}_{round(t.scale * 10000)}_{t.x}_{t.y}.z" if folder else None
        if f and f.exists():
            try:
                raw = f.read_bytes()
                w, h = int.from_bytes(raw[:4], "little"), int.from_bytes(raw[4:8], "little")
                return w, h, zlib.decompress(raw[8:])
            except (OSError, zlib.error):
                pass  # sters intre timp sau stricat: randam din nou
        t0 = time.perf_counter()
        if doc is None:
            doc = pymupdf.open(spec[0])
            if doc.needs_pass and not doc.authenticate(spec[1] or ""):
                raise PermissionError("password")
        dl = lists.get(t.page)
        if dl is None:
            dl = doc[t.page].get_displaylist()
            lists[t.page] = dl
            if len(lists) > 6:
                lists.popitem(last=False)
        else:
            lists.move_to_end(t.page)
        s = t.scale
        clip = pymupdf.Rect(t.x / s, t.y / s, (t.x + t.w) / s, (t.y + t.h) / s)
        pix = dl.get_pixmap(matrix=pymupdf.Matrix(s, s), colorspace=pymupdf.csRGB, alpha=0, clip=clip)
        data = bytes(pix.samples)
        if f and (time.perf_counter() - t0) * 1000 > SLOW_MS:
            try:
                tmp = f.with_suffix(f".{os.getpid()}")
                tmp.write_bytes(pix.width.to_bytes(4, "little") + pix.height.to_bytes(4, "little")
                                + zlib.compress(data, 1))
                os.replace(tmp, f)
            except OSError:
                pass  # disc plin sau tile scris simultan: cache-ul e opțional
        return pix.width, pix.height, data

    while True:
        try:
            msg = conn.recv()
        except (EOFError, OSError):
            return
        if msg[0] == "doc":
            lists.clear()
            if doc is not None:
                doc.close()
                doc = None
            spec, folder = msg[1], None
            if spec and not spec[1]:  # documentele cu parolă nu lasă urme pe disc
                try:
                    folder = Path(cache_root) / doc_key(spec[0])
                    folder.mkdir(parents=True, exist_ok=True)
                except OSError:
                    folder = None
            conn.send(("ack",))
        else:
            _, gen, t = msg
            try:
                w, h, data = render(t)
                conn.send(("tile", gen, t, w, h, None))
                conn.send_bytes(data)
            except Exception as e:  # pagină coruptă: raportăm, workerul continuă
                conn.send(("tile", gen, t, 0, 0, f"{type(e).__name__}: {e}"))


class _Slot:
    def __init__(self):
        self.proc = self.conn = self.busy = None
        self.since = 0.0
        self.closed = threading.Event()


class RenderPool:
    """on_tile(gen, tile, w, h, data|None, eroare|None) este apelat dintr-un fir de citire."""

    def __init__(self, on_tile, workers: int | None = None):
        self.on_tile = on_tile
        self.lock = threading.RLock()
        self.pending: list[Tile] = []
        self.crashes: dict[int, int] = {}
        self.gen = 0
        self.spec = None
        self.stopped = False
        self.ctx = mp.get_context("spawn")
        self.cache_root = str(paths.sub("cache"))
        self.slots = [_Slot() for _ in range(workers or max(2, min(6, (os.cpu_count() or 4) // 3)))]
        for s in self.slots:
            self._spawn(s)

    def _spawn(self, slot: _Slot) -> None:
        parent, child = self.ctx.Pipe()
        slot.proc = self.ctx.Process(target=_worker, args=(child, self.cache_root), daemon=True)
        slot.proc.start()
        child.close()
        slot.conn, slot.busy = parent, None
        if self.spec:
            parent.send(("doc", self.spec))
        threading.Thread(target=self._reader, args=(slot, parent), daemon=True).start()

    def _reader(self, slot: _Slot, conn) -> None:
        while True:
            try:
                # un proces omorât chiar la pornire poate să nu închidă canalul, deci verificăm și procesul
                while not conn.poll(1):
                    if not slot.proc.is_alive():
                        raise EOFError
                msg = conn.recv()
                data = conn.recv_bytes() if msg[0] == "tile" and msg[5] is None else None
            except (EOFError, OSError, TypeError):  # TypeError: canalul închis chiar în timpul citirii
                break
            if msg[0] == "ack":
                slot.closed.set()
                continue
            _, gen, t, w, h, err = msg
            with self.lock:
                slot.busy = None
                current = gen == self.gen
                self._pump()
            if current:
                self.on_tile(gen, t, w, h, data, err)
        with self.lock:
            if self.stopped or slot.conn is not conn:
                return
            lost = slot.busy
            self._spawn(slot)
            dead = False
            if lost and lost[0] == self.gen:
                n = self.crashes[lost[1].page] = self.crashes.get(lost[1].page, 0) + 1
                dead = n >= 2
                if not dead:
                    self.pending.insert(0, lost[1])
            self._pump()
        if dead:
            self.on_tile(lost[0], lost[1], 0, 0, None, "The page crashed the rendering engine")

    def set_doc(self, path: str | None, password: str | None = None) -> int:
        """Schimbă documentul. Cu None, așteaptă ca toate procesele să elibereze fișierul."""
        with self.lock:
            self.gen += 1
            self.pending.clear()
            self.crashes.clear()
            self.spec = (path, password) if path else None
            for s in self.slots:
                s.closed.clear()
                try:
                    s.conn.send(("doc", self.spec))
                except OSError:
                    pass
        if path is None:
            for s in self.slots:
                if not s.closed.wait(3):
                    s.proc.kill()
                    s.proc.join(3)
        return self.gen

    def request(self, tiles: list[Tile]) -> None:
        """Înlocuiește toată coada, în ordinea priorității."""
        with self.lock:
            busy = {s.busy[1] for s in self.slots if s.busy and s.busy[0] == self.gen}
            self.pending = [t for t in tiles if t not in busy and self.crashes.get(t.page, 0) < 2]
            self._pump()

    def _pump(self) -> None:
        n = len(self.slots)
        for i, s in enumerate(self.slots):
            if s.busy or not self.pending:
                continue
            idx = next((k for k, t in enumerate(self.pending) if t.page % n == i), 0)
            t = self.pending.pop(idx)
            s.busy, s.since = (self.gen, t), time.monotonic()
            try:
                s.conn.send(("tile", self.gen, t))
            except OSError:
                pass  # firul de citire observă procesul mort și îl repornește

    def kill_hung(self) -> None:
        with self.lock:
            for s in self.slots:
                if s.busy and time.monotonic() - s.since > HANG_S:
                    s.proc.kill()

    def stop(self) -> None:
        with self.lock:
            self.stopped = True
            for s in self.slots:
                s.conn.close()
                s.proc.terminate()
