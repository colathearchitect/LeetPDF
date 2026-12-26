# SPDX-FileCopyrightText: 2026 colathearchitect
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Printare direct prin driverul Windows (GDI): foaia folosită este cea confirmată de driver, nu cea presupusă."""
from __future__ import annotations

import ctypes as C
from ctypes import wintypes as W

MM = 25.4
USER = 256                      # DMPAPER_USER
ORIENT, SIZE, LENGTH, WIDTH, COPIES, COLOR, DUPLEX, COLLATE, FORM = 1, 2, 4, 8, 0x100, 0x800, 0x1000, 0x8000, 0x10000


class DEVMODE(C.Structure):
    _fields_ = [("name", W.WCHAR * 32), ("spec", W.WORD), ("driver", W.WORD), ("size", W.WORD), ("extra", W.WORD),
                ("fields", W.DWORD), ("orientation", C.c_short), ("paper", C.c_short), ("length", C.c_short),
                ("width", C.c_short), ("scale", C.c_short), ("copies", C.c_short), ("source", C.c_short),
                ("quality", C.c_short), ("color", C.c_short), ("duplex", C.c_short), ("yres", C.c_short),
                ("tt", C.c_short), ("collate", C.c_short), ("form", W.WCHAR * 32)]


class DOCINFO(C.Structure):
    _fields_ = [("size", C.c_int), ("name", W.LPCWSTR), ("output", W.LPCWSTR), ("datatype", W.LPCWSTR), ("type", W.DWORD)]


class BITMAPINFO(C.Structure):
    _fields_ = [("size", W.DWORD), ("w", W.LONG), ("h", W.LONG), ("planes", W.WORD), ("bits", W.WORD),
                ("compression", W.DWORD), ("image", W.DWORD), ("xppm", W.LONG), ("yppm", W.LONG), ("used", W.DWORD),
                ("important", W.DWORD), ("palette", W.DWORD)]


_spool = C.WinDLL("winspool.drv", use_last_error=True)
_gdi = C.WinDLL("gdi32", use_last_error=True)
_spool.OpenPrinterW.argtypes = [W.LPCWSTR, C.POINTER(W.HANDLE), C.c_void_p]
_spool.ClosePrinter.argtypes = [W.HANDLE]
_spool.DocumentPropertiesW.argtypes = [W.HWND, W.HANDLE, W.LPCWSTR, C.c_void_p, C.c_void_p, W.DWORD]
_spool.DocumentPropertiesW.restype = W.LONG
_spool.DeviceCapabilitiesW.argtypes = [W.LPCWSTR, W.LPCWSTR, W.WORD, C.c_void_p, C.c_void_p]
for _f in (_gdi.CreateDCW, _gdi.CreateICW):
    _f.argtypes, _f.restype = [W.LPCWSTR, W.LPCWSTR, W.LPCWSTR, C.c_void_p], W.HDC
_gdi.ResetDCW.argtypes, _gdi.ResetDCW.restype = [W.HDC, C.c_void_p], W.HDC
_gdi.GetDeviceCaps.argtypes = [W.HDC, C.c_int]
_gdi.StartDocW.argtypes = [W.HDC, C.POINTER(DOCINFO)]
for _n in ("StartPage", "EndPage", "EndDoc", "AbortDoc", "DeleteDC"):
    getattr(_gdi, _n).argtypes = [W.HDC]
_gdi.SetStretchBltMode.argtypes = [W.HDC, C.c_int]
_gdi.StretchDIBits.argtypes = [W.HDC, *[C.c_int] * 8, C.c_void_p, C.POINTER(BITMAPINFO), W.UINT, W.DWORD]


def default_printer() -> str:
    n = W.DWORD(260)
    b = C.create_unicode_buffer(n.value)
    return b.value if _spool.GetDefaultPrinterW(b, C.byref(n)) else ""


class Printer:
    def __init__(self, name: str):
        self.name, self.dc, self.seen = name, None, None
        self.h = W.HANDLE()
        if not _spool.OpenPrinterW(name, C.byref(self.h), None):
            raise OSError(f"Printer not available: {name}")
        n = _spool.DocumentPropertiesW(None, self.h, name, None, None, 0)
        if n < C.sizeof(DEVMODE):
            raise OSError(f"The printer driver does not respond: {name}")
        self.buf = C.create_string_buffer(n + 64)
        if _spool.DocumentPropertiesW(None, self.h, name, self.buf, None, 2) < 0:
            raise OSError(f"The printer driver does not respond: {name}")
        self.dm = DEVMODE.from_buffer(self.buf)

    def cap(self, what: int) -> int:
        return _spool.DeviceCapabilitiesW(self.name, None, what, None, None)

    def forms(self) -> list[tuple[str, float, float, int]]:
        """(nume, lățime mm, înălțime mm, id) pentru toate formatele înregistrate, și cele adăugate de utilizator."""
        n = self.cap(2)
        if n <= 0:
            return []
        ids, names, sizes = (W.WORD * n)(), C.create_unicode_buffer(64 * n), (W.POINT * n)()
        for what, buf in ((2, ids), (16, names), (3, sizes)):
            if _spool.DeviceCapabilitiesW(self.name, None, what, buf, None) != n:
                return []
        out = [(names[64 * i:64 * (i + 1)].split("\0")[0].strip(), sizes[i].x / 10, sizes[i].y / 10, ids[i])
               for i in range(n)]
        return [f for f in out if f[0] and f[1] > 0 and f[2] > 0]

    def largest(self):
        v = self.cap(5)
        return ((v & 0xFFFF) / 10, (v >> 16 & 0xFFFF) / 10) if v > 0 else None

    def _merge(self):
        """Driverul își validează singur setările și le corectează pe cele imposibile."""
        out = C.create_string_buffer(len(self.buf))
        if _spool.DocumentPropertiesW(None, self.h, self.name, out, self.buf, 2 | 8) >= 0:
            self.buf = out
            self.dm = DEVMODE.from_buffer(out)

    def options(self, copies=1, gray=False, duplex="none") -> int:
        """Întoarce câte exemplare trebuie trimise separat (driverele simple nu știu să multiplice)."""
        d, native = self.dm, max(1, self.cap(18)) >= copies
        d.copies, d.collate = copies if native else 1, 1
        d.color = 1 if gray else 2
        d.duplex = {"none": 1, "long": 2, "short": 3}[duplex]
        d.fields |= COPIES | COLLATE | COLOR | DUPLEX
        return 1 if native else copies

    def sheet(self, w_mm: float, h_mm: float, landscape: bool, form_id: int | None) -> bool:
        """Alege foaia (dată portrait) și verifică la driver ce s-a ales de fapt. False dacă a refuzat-o."""
        d = self.dm
        d.orientation = 2 if landscape else 1
        d.fields = (d.fields | ORIENT) & ~(SIZE | LENGTH | WIDTH | FORM)
        d.form = ""
        if form_id:
            d.paper, d.fields = form_id, d.fields | SIZE
        else:
            if max(w_mm, h_mm) > 3276:
                return False  # limita structurii Windows
            d.paper, d.width, d.length = USER, round(w_mm * 10), round(h_mm * 10)
            d.fields |= SIZE | LENGTH | WIDTH
        self._merge()
        dc = self.dc
        if dc is None:
            dc = _gdi.CreateICW(None, self.name, None, self.buf)
            if not dc:
                raise OSError("The printer driver rejected the paper settings")
        elif not _gdi.ResetDCW(dc, self.buf):
            raise OSError("The printer driver rejected the paper settings")
        w, h = self._mm(dc)
        self.seen = self.metrics(dc)
        if self.dc is None:
            _gdi.DeleteDC(dc)
        want, got = sorted((w_mm, h_mm)), sorted((w, h))
        return all(abs(a - b) <= 2.5 for a, b in zip(want, got))

    @staticmethod
    def _mm(dc):
        c = lambda i: _gdi.GetDeviceCaps(dc, i)  # noqa: E731
        return c(110) / max(1, c(88)) * MM, c(111) / max(1, c(90)) * MM

    def start(self, title: str, output: str | None):
        self.dc = _gdi.CreateDCW(None, self.name, None, self.buf)
        if not self.dc:
            raise OSError("The printer driver rejected the document")
        info = DOCINFO(C.sizeof(DOCINFO), title[:200], output, None, 0)
        if _gdi.StartDocW(self.dc, C.byref(info)) <= 0:
            raise OSError("The printer driver rejected the document")

    def metrics(self, dc=None):
        """(foaie, zona tipăribilă) în puncte, plus rezoluția; exact cum le vede driverul acum."""
        dc = dc or self.dc
        c = lambda i: _gdi.GetDeviceCaps(dc, i)  # noqa: E731
        rx, ry = c(88), c(90)
        kx, ky = 72 / rx, 72 / ry
        return (c(110) * kx, c(111) * ky), (c(112) * kx, c(113) * ky, c(8) * kx, c(10) * ky), (rx, ry)

    def page(self):
        if _gdi.StartPage(self.dc) <= 0:
            raise OSError("The printer driver rejected a page")
        _gdi.SetStretchBltMode(self.dc, 4)

    def strip(self, rows, x0, y0, x1, y1):
        """O fâșie de imagine (h × w × 3, BGR), în pixelii foii întregi."""
        import numpy as np
        h, w = rows.shape[:2]
        pad = -(w * 3) % 4
        data = np.zeros((h, w * 3 + pad), np.uint8)
        data[:, :w * 3] = rows.reshape(h, w * 3)
        ox, oy = _gdi.GetDeviceCaps(self.dc, 112), _gdi.GetDeviceCaps(self.dc, 113)
        info = BITMAPINFO(40, w, -h, 1, 24, 0, data.size, 0, 0, 0, 0, 0)
        if _gdi.StretchDIBits(self.dc, x0 - ox, y0 - oy, x1 - x0, y1 - y0, 0, 0, w, h, data.ctypes.data, C.byref(info),
                              0, 0x00CC0020) == 0:
            raise OSError("The printer driver rejected the image")

    def end_page(self):
        if _gdi.EndPage(self.dc) <= 0:
            raise OSError("The printer driver rejected a page")

    def finish(self):
        if _gdi.EndDoc(self.dc) <= 0:
            raise OSError("The printer driver did not accept the document")
        _gdi.DeleteDC(self.dc)
        self.dc = None

    def close(self):
        if self.dc:
            _gdi.AbortDoc(self.dc)
            _gdi.DeleteDC(self.dc)
            self.dc = None
        if self.h:
            _spool.ClosePrinter(self.h)
            self.h = None
