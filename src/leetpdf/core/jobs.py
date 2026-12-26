# SPDX-FileCopyrightText: 2026 colathearchitect
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Execuția operațiilor grele în procese separate, cu progres și anulare."""
from __future__ import annotations

import multiprocessing as mp
import os
import threading
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool

_queue = None
_cancel = None


class Cancelled(Exception):
    pass


def _init(queue, cancel):
    global _queue, _cancel
    _queue, _cancel = queue, cancel

    def follow_parent():  # dacă aplicația se închide sau cade, procesul auxiliar nu rămâne orfan
        mp.parent_process().join()
        os._exit(0)
    threading.Thread(target=follow_parent, daemon=True).start()
    import pymupdf
    pymupdf.TOOLS.mupdf_display_errors(False)


def report(done: int, total: int, text: str = "") -> None:
    """Apelat din operații. Fără executor (CLI, teste) nu face nimic."""
    if _cancel is not None and _cancel.is_set():
        raise Cancelled("Cancelled")
    if _queue is not None:
        _queue.put((done, total, text))


class Jobs:
    """`edit` rulează strict în ordine (un proces); `pool` rulează paginile în paralel."""

    def __init__(self, on_progress=None, workers: int | None = None):
        self.ctx = mp.get_context("spawn")
        self.queue = self.ctx.Queue()
        self.cancel = self.ctx.Event()
        self.workers = workers or max(1, min(12, (os.cpu_count() or 4) // 2))
        self._edit = self._pool = None
        self.lock = threading.Lock()
        if on_progress:
            threading.Thread(target=self._listen, args=(on_progress,), daemon=True).start()

    def _listen(self, cb):
        while True:
            item = self.queue.get()
            if item is None:
                return
            cb(*item)

    def _make(self, n):
        return ProcessPoolExecutor(n, self.ctx, _init, (self.queue, self.cancel))

    def submit(self, fn, *args, **kw):
        with self.lock:
            for _ in range(2):
                if self._edit is None:
                    self._edit = self._make(1)
                try:
                    return self._edit.submit(fn, *args, **kw)
                except BrokenProcessPool:
                    self._edit = None
        raise RuntimeError("The editing process does not start")

    @property
    def pool(self) -> ProcessPoolExecutor:
        with self.lock:
            if self._pool is None or getattr(self._pool, "_broken", False):
                self._pool = self._make(self.workers)
            return self._pool

    def stop(self):
        self.cancel.set()
        self.queue.put(None)
        for p in (self._edit, self._pool):
            if p:
                procs = list((p._processes or {}).values())
                p.shutdown(wait=False, cancel_futures=True)
                for proc in procs:
                    proc.kill()
