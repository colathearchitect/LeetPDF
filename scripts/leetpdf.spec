# SPDX-FileCopyrightText: 2026 colathearchitect
# SPDX-License-Identifier: AGPL-3.0-or-later
# PyInstaller: un folder cu LeetPDF.exe (interfață) și leetpdf-cli.exe (linie de comandă)
import os
from PyInstaller.utils.hooks import collect_submodules
ROOT = os.path.dirname(SPECPATH)
datas = [(os.path.join(ROOT, "tessdata"), "tessdata"),
         (os.path.join(ROOT, "models", "enhance.onnx"), "models"),
         (os.path.join(ROOT, "src", "leetpdf", "ui", "logo.png"), "leetpdf/ui"),
         ]
exclude = ["tkinter", "matplotlib", "pytest", "onnx", "networkx", "pymupdf4llm", "pymupdf.layout", "scipy", "pandas",
           "IPython", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtDesigner", "PySide6.QtOpenGL",
           "psutil", "yaml"]


def analyse(script):
    return Analysis([os.path.join(ROOT, "src", "leetpdf", script)], pathex=[os.path.join(ROOT, "src")], datas=datas,
                    hiddenimports=collect_submodules("leetpdf"), excludes=exclude, noarchive=False)


def slim(a):
    """Fără componente nefolosite: video (FFmpeg), OpenGL software, modelele pymupdf-layout, fișiere pentru programatori."""
    drop = ("opencv_videoio", "opengl32sw", "layout_rf", "pymupdf/layout", "pymupdf4llm", "_avif", "Qt6Pdf", "Qt6Qml", "Qt6Quick",
            "translations/", "mupdf-devel", ".dist-info/", "_multiarray_tests")
    for kind in ("binaries", "datas"):
        setattr(a, kind, [e for e in getattr(a, kind) if not any(d in e[0].replace("\\", "/") for d in drop)])
    return a


gui, cli = slim(analyse("__main__.py")), slim(analyse("cli.py"))
icon = os.path.join(ROOT, "scripts", "app.ico")


def version(description, exe):
    """Ce arată Windows în Properties > Details."""
    from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo,
                                                     VarStruct, VSVersionInfo)
    parts = open(os.path.join(ROOT, "src", "leetpdf", "__init__.py"), encoding="utf-8").read().split('"')
    v, copyright_ = parts[1], parts[3]
    n = tuple(int(x) for x in (v + ".0.0.0").split(".")[:4])
    info = {"CompanyName": "LeetPDF", "FileDescription": description, "FileVersion": v, "ProductName": "LeetPDF", "ProductVersion": v,
            "OriginalFilename": exe, "InternalName": exe[:-4], "PrivateBuild": "636f6c61-7468-6561-7263-686974656374", "LegalCopyright": copyright_ + ". Free software, GNU AGPL v3 or later"}
    return VSVersionInfo(ffi=FixedFileInfo(filevers=n, prodvers=n), kids=[
        StringFileInfo([StringTable("040904B0", [StringStruct(k, x) for k, x in info.items()])]),
        VarFileInfo([VarStruct("Translation", [0x0409, 1200])])])


e1 = EXE(PYZ(gui.pure), gui.scripts, exclude_binaries=True, name="LeetPDF", console=False, icon=icon, version=version("LeetPDF", "LeetPDF.exe"), upx=False)
e2 = EXE(PYZ(cli.pure), cli.scripts, exclude_binaries=True, name="leetpdf-cli", console=True, icon=icon,
         version=version("LeetPDF command line", "leetpdf-cli.exe"), upx=False)
COLLECT(e1, gui.binaries, gui.datas, e2, cli.binaries, cli.datas, name="LeetPDF", upx=False)
