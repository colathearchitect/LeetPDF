# SPDX-FileCopyrightText: 2026 colathearchitect
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Starea unui document deschis: original neatins, copie de lucru, undo/redo.

Editările se adaugă incremental la copia de lucru, deci undo = trunchiere la mărimea anterioară,
iar redo = reatașarea octeților tăiați. Merge instant și pe fișiere de sute de MB.
"""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

from .stamps import Stamp


class Session:
    def __init__(self, path: str, password: str | None = None, info: dict | None = None):
        self.path, self.password, self.info = path, password, info
        self.first, self.flags = True, (False, False)   # semnat, reparat: starea fișierului inițial
        self.view = None                                # zoom și poziție, când fila nu e activă
        self.saving = False
        self._dir = None
        self.work: str | None = None
        self.stamps: list[Stamp] = []
        self.states = [self._state(None, False)]
        self.pos = self.saved = 0

    @property
    def dir(self) -> Path:
        if self._dir is None:
            self._dir = Path(tempfile.mkdtemp(prefix="leetpdf_"))
        return self._dir

    def saved_as(self, path: str) -> None:
        """Fișierul salvat devine noul original; istoricul pornește de la zero."""
        self.close()
        self.__init__(path, self.password, self.info)

    def _state(self, size, rewrite):
        return {"size": size, "stamps": [s.to_dict() for s in self.stamps], "tail": b"", "rewrite": rewrite}

    @property
    def current(self) -> str:
        """Fișierul de afișat."""
        return self.work or self.path

    @property
    def dirty(self) -> bool:
        return self.pos != self.saved

    @property
    def rewrite(self) -> bool:
        return self.states[self.pos]["rewrite"]

    def work_target(self) -> str:
        return str(self.dir / "lucru.pdf")

    def set_work(self, path: str) -> None:
        self.work = path
        size = os.path.getsize(path)
        for s in self.states:
            s["size"] = size

    def commit(self, rewrite=False) -> None:
        """După orice modificare (fișier sau ștampile)."""
        size = os.path.getsize(self.work) if self.work else None
        del self.states[self.pos + 1:]
        if self.saved > self.pos:
            self.saved = -1
        self.states.append(self._state(size, rewrite or self.rewrite))
        self.pos += 1

    def can(self, step: int) -> bool:
        return 0 <= self.pos + step < len(self.states)

    def file_changes(self, step: int) -> bool:
        return self.states[self.pos]["size"] != self.states[self.pos + step]["size"]

    def move(self, step: int) -> None:
        """step = -1 undo, +1 redo. Fișierul nu trebuie să fie în curs de citire."""
        cur, new = self.states[self.pos], self.states[self.pos + step]
        if cur["size"] != new["size"]:
            with open(self.work, "r+b") as f:
                if step < 0:
                    f.seek(new["size"])
                    cur["tail"] = f.read()
                    f.truncate(new["size"])
                else:
                    f.seek(0, 2)
                    f.write(new["tail"])
        self.pos += step
        self.stamps = [Stamp.from_dict(d) for d in new["stamps"]]

    def remap(self, order: list[int]) -> None:
        """Ștampilele urmează paginile la reordonare/ștergere."""
        where = {old: new for new, old in enumerate(order)}
        self.stamps = [s for s in self.stamps if s.page in where]
        for s in self.stamps:
            s.page = where[s.page]

    def close(self) -> None:
        if self._dir:
            shutil.rmtree(self._dir, ignore_errors=True)
            self._dir = None
