# SPDX-FileCopyrightText: 2026 colathearchitect
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Asocierea cu fișierele .pdf, numai pentru utilizatorul curent (HKCU), fără drepturi de administrator.

Windows nu permite niciunui program să se pună singur implicit: noi apărem în „Open with” și în
Settings > Default apps, iar alegerea finală o face utilizatorul acolo.
"""
from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path

NAME = "LeetPDF"
PROGID = "LeetPDF.Document"
CLASSES = r"Software\Classes"
CAPS = rf"Software\{NAME}\Capabilities"
ROOT = ""  # prefix folosit numai de teste, ca să nu atingă asocierile reale
CHOICE = r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.pdf"


def gui_exe() -> str | None:
    """Aplicația cu interfață; și când suntem apelați din leetpdf-cli.exe. Din surse: None."""
    if not getattr(sys, "frozen", False):
        return None
    f = Path(sys.executable).with_name("LeetPDF.exe")
    return str(f) if f.exists() else None


def entries(exe: str) -> list[tuple[str, str, str]]:
    """(cheie, nume, valoare); numele gol = valoarea implicită a cheii."""
    cmd, app = f'"{exe}" "%1"', rf"{CLASSES}\Applications\{Path(exe).name}"
    return [
        (rf"{CLASSES}\{PROGID}", "", "PDF Document"),
        (rf"{CLASSES}\{PROGID}", "FriendlyTypeName", "PDF Document"),
        (rf"{CLASSES}\{PROGID}\DefaultIcon", "", f'"{exe}",0'),
        (rf"{CLASSES}\{PROGID}\Application", "ApplicationName", NAME),
        (rf"{CLASSES}\{PROGID}\shell\open", "FriendlyAppName", NAME),
        (rf"{CLASSES}\{PROGID}\shell\open\command", "", cmd),
        (app, "FriendlyAppName", NAME),
        (rf"{app}\SupportedTypes", ".pdf", ""),
        (rf"{app}\shell\open\command", "", cmd),
        (rf"{CLASSES}\.pdf\OpenWithProgids", PROGID, ""),
        (CAPS, "ApplicationName", NAME),
        (CAPS, "ApplicationDescription", "Fast, private PDF reader and editor. Everything stays on your computer."),
        (CAPS, "ApplicationIcon", f'"{exe}",0'),
        (rf"{CAPS}\FileAssociations", ".pdf", PROGID),
        (r"Software\RegisteredApplications", NAME, CAPS),
    ]


def _read(key, name=""):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, ROOT + key) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def _notify():
    ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)  # SHCNE_ASSOCCHANGED


def register(exe: str) -> bool:
    """Scrie doar ce lipsește sau s-a schimbat (de exemplu după mutarea folderului). True dacă a scris ceva."""
    import winreg
    todo = [e for e in entries(exe) if _read(e[0], e[1]) != e[2]]
    for key, name, value in todo:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, ROOT + key) as k:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)
    if todo:
        _notify()
    return bool(todo)


def _drop(key):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, ROOT + key) as k:
            subs = [winreg.EnumKey(k, i) for i in range(winreg.QueryInfoKey(k)[0])]
        for s in subs:
            _drop(rf"{key}\{s}")
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, ROOT + key)
    except FileNotFoundError:
        pass


def remove_shortcuts(folder) -> None:
    """Scurtăturile create de LeetPDF.exe (fișierul unic) sunt trecute în installed.txt, după amprentă și versiune."""
    try:
        made = (Path(folder) / "installed.txt").read_text("utf-8-sig").splitlines()[2:]
    except OSError:
        return
    for f in map(Path, made):
        if f.name == f"{NAME}.lnk":
            try:
                f.unlink(missing_ok=True)
            except OSError:
                pass


def unregister() -> None:
    """Șterge numai cheile noastre și scurtăturile; asocierile altor programe rămân neatinse."""
    import winreg
    if exe := gui_exe():
        remove_shortcuts(Path(exe).parent)
    for key in (rf"{CLASSES}\{PROGID}", rf"{CLASSES}\Applications\{NAME}.exe", rf"Software\{NAME}"):
        _drop(key)
    for key, name in ((rf"{CLASSES}\.pdf\OpenWithProgids", PROGID), (r"Software\RegisteredApplications", NAME)):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, ROOT + key, 0, winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, name)
        except FileNotFoundError:
            pass
    _notify()


def is_default() -> bool:
    ours = {PROGID.lower(), rf"applications\{NAME}.exe".lower()}
    # Windows 11 recent ține alegerea în UserChoiceLatest; dacă există, ea contează
    now = _read(rf"{CHOICE}\UserChoiceLatest\ProgId", "ProgId") or _read(rf"{CHOICE}\UserChoice", "ProgId")
    return bool(now) and now.lower() in ours


def open_settings() -> None:
    """Pagina LeetPDF din Settings > Apps > Default apps."""
    os.startfile(f"ms-settings:defaultapps?registeredAppUser={NAME}")
