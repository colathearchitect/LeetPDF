# SPDX-FileCopyrightText: 2026 colathearchitect
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Face LeetPDF.exe din rădăcina proiectului: un singur fișier, cu programul, licențele și codul sursă în el."""
import hashlib
import re
import os
import shutil
import subprocess
import sys
import zipfile
from importlib.metadata import distributions
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP, OUT = ROOT / "build" / "nou" / "LeetPDF", ROOT / "build" / "pachet"
VERSION = re.search(r'"(.+?)"', (ROOT / "src/leetpdf/__init__.py").read_text("utf-8")).group(1)
META = re.findall(r'^(?:COPYRIGHT|HOMEPAGE) = "(.*?)"', (ROOT / "src/leetpdf/__init__.py").read_text("utf-8"), re.M)
NAME, SOURCE = f"LeetPDF-{VERSION}-windows-x64.zip", f"LeetPDF-{VERSION}-source.zip"
ONLY_FOR_BUILDING = {"altgraph", "colorama", "execnet", "iniconfig", "leetpdf", "ml_dtypes", "networkx", "onnx", "packaging", "pefile",
                     "pluggy", "psutil", "pygments", "pymupdf4llm", "pymupdf_layout", "pytest", "pytest_xdist", "pywin32_ctypes",
                     "pyyaml", "setuptools", "tabulate", "pyinstaller_hooks_contrib"}
SOURCES = ("src", "scripts", "tests", "docs", "LICENSE", "NOTICE", "THIRD-PARTY.md", "README.md", "pyproject.toml", "uv.lock", ".gitignore")


def licenses(to: Path):
    """Textele licențelor, câte un folder pentru fiecare componentă livrată."""
    shutil.rmtree(to, ignore_errors=True)
    for d in distributions():
        name = d.metadata["Name"].replace("-", "_").lower()
        if name in ONLY_FOR_BUILDING:
            continue
        for f in d.files or ():
            if re.match(r"(LICEN|COPYING|NOTICE|ThirdParty|GNU_)", f.name, re.I) and "Commercial" not in f.name \
                    and f.suffix.lower() not in (".py", ".pyc", ".pyi"):
                dst = to / name / "_".join(p for p in f.parts if not p.endswith(".dist-info") and p != "licenses")
                dst.parent.mkdir(parents=True, exist_ok=True)
                if any(x.read_bytes() == d.locate_file(f).read_bytes() for x in dst.parent.iterdir()):
                    continue  # același text, livrat de două ori de componentă
                shutil.copyfile(d.locate_file(f), dst)
    shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", to / "python.txt")
    shutil.copytree(ROOT / "scripts" / "licenses", to, dirs_exist_ok=True)   # Qt, modelele Tesseract, Real-ESRGAN
    shutil.copyfile(ROOT / "THIRD-PARTY.md", to / "THIRD-PARTY.md")
    sources(to / "SOURCES.txt")


def shipped():
    return {d.metadata["Name"].replace("-", "_").lower(): d for d in distributions()
            if d.metadata["Name"].replace("-", "_").lower() not in ONLY_FOR_BUILDING}


def sources(to: Path):
    """Versiunile exacte livrate și locul de unde se ia codul lor sursă (AGPL secțiunea 6, LGPL secțiunea 4)."""
    rows = [f"{d.metadata['Name']} {d.version}\n    https://pypi.org/project/{d.metadata['Name']}/{d.version}/#files"
            for _, d in sorted(shipped().items())]
    qt = shipped()["pyside6_essentials"].version
    rows += [f"MuPDF and its bundled Tesseract and Leptonica (inside PyMuPDF {shipped()['pymupdf'].version})\n"
             "    https://github.com/pymupdf/PyMuPDF and https://mupdf.com/releases",
             f"Qt {qt} (used by PySide6)\n    https://download.qt.io/official_releases/qt/",
             f"Python {sys.version.split()[0]}\n    https://www.python.org/downloads/source/",
             "Tesseract tessdata_fast 4.1.0\n    https://github.com/tesseract-ocr/tessdata_fast/tree/4.1.0",
             "Real-ESRGAN v0.2.5.0 models\n    https://github.com/xinntao/Real-ESRGAN/releases/tag/v0.2.5.0"]
    to.write_text(f"Source code of the components in LeetPDF {VERSION}\n\nLeetPDF itself: {SOURCE}, in the LeetPDF folder.\n\n"
                  + "\n".join(rows) + "\n", "utf-8", newline="\r\n")


def check():
    """Nu se publică nimic dacă lipsește o licență, o sursă sau un text cerut."""
    with zipfile.ZipFile(OUT / NAME) as z, zipfile.ZipFile(OUT / SOURCE) as s:
        n, m = z.namelist(), s.namelist()
        lic = {x.split("/")[2] for x in n if x.startswith("LeetPDF/licenses/") and x.count("/") > 2}
        need = {k for k in shipped() if not k.startswith(("pyside6", "shiboken6"))} | {"qt_pyside6", "tesseract", "real_esrgan"}
        missing = sorted(need - lic)
        top = SOURCE[:-4] + "/"
        missing += [f for f in ("LICENSE.txt", "NOTICE.txt", "README.txt", "licenses/SOURCES.txt", "licenses/THIRD-PARTY.md", "licenses/python.txt")
                    if "LeetPDF/" + f not in n]
        want = [f.relative_to(ROOT).as_posix() for d in ("src", "scripts") for f in (ROOT / d).rglob("*") if f.is_file() and "__pycache__" not in f.parts]
        missing += [f for f in [*want, "LICENSE", "NOTICE", "THIRD-PARTY.md", "pyproject.toml", "uv.lock"] if top + f not in m]
        same = z.read("LeetPDF/LICENSE.txt") == s.read(top + "LICENSE") == z.read("LeetPDF/licenses/pymupdf/GNU_AFFERO_GPL_3.0.txt")
    if missing or not same:
        sys.exit(f"Pachet incomplet: {missing or 'LICENSE modificat'}")
    print(f"licente: {len(lic)} componente, nimic lipsa")


def pack(path: Path, files):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f, name in files:
            z.write(f, name)


def digest(f: Path) -> str:
    with open(f, "rb") as h:
        return hashlib.file_digest(h, "sha256").hexdigest()


def single():
    """Compilatorul C# vine cu Windows; arhiva intră în exe ca resursă."""
    (OUT / "id.txt").write_text(digest(OUT / NAME), "ascii")
    info = {"Title": "LeetPDF", "Product": "LeetPDF", "Company": "LeetPDF", "Description": "LeetPDF", "Copyright": META[0] + ". Free software, GNU AGPL v3 or later"}
    (OUT / "info.cs").write_text("using System.Reflection;\n" + "".join(f'[assembly: Assembly{k}("{v}")]\n' for k, v in info.items())
                                 + f'[assembly: AssemblyVersion("{VERSION}.0")]\n[assembly: AssemblyInformationalVersion("{VERSION}")]\n'
                                 + '[assembly: System.Runtime.InteropServices.Guid("636f6c61-7468-6561-7263-686974656374")]\n', "utf-8")
    csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    s = ROOT / "scripts"
    subprocess.run([csc, "/nologo", "/target:winexe", "/platform:anycpu", "/optimize", f"/out:{OUT / 'LeetPDF.exe'}", f"/win32icon:{s / 'app.ico'}",
                    f"/win32manifest:{s / 'single.manifest'}", f"/resource:{OUT / NAME},app", f"/resource:{OUT / 'id.txt'},id",
                    "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll", "/r:System.IO.Compression.dll", s / "single.cs", OUT / "info.cs"], check=True)
    os.replace(OUT / "LeetPDF.exe", ROOT / "LeetPDF.exe")
    print(f"LeetPDF.exe: {(ROOT / 'LeetPDF.exe').stat().st_size / 1048576:.0f} MB, SHA-256 {digest(ROOT / 'LeetPDF.exe')}")


def main():
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True)
    licenses(APP / "licenses")
    shutil.copyfile(ROOT / "LICENSE", APP / "LICENSE.txt")
    shutil.copyfile(ROOT / "NOTICE", APP / "NOTICE.txt")
    text = (ROOT / "scripts" / "README-package.txt").read_text("ascii").format(version=VERSION, source=SOURCE, copyright=META[0],
                                                                                          homepage=f"Official page: {META[1]}\n" if META[1] else "")
    (APP / "README.txt").write_text(text, "ascii", newline="\r\n")
    src = [f for s in SOURCES for f in ([ROOT / s] if (ROOT / s).is_file() else sorted((ROOT / s).rglob("*")))
           if f.is_file() and "__pycache__" not in f.parts]
    pack(OUT / SOURCE, [(f, Path(SOURCE[:-4]) / f.relative_to(ROOT)) for f in src])
    pack(OUT / NAME, [(OUT / SOURCE, f"LeetPDF/{SOURCE}")] + [(f, Path("LeetPDF") / f.relative_to(APP)) for f in sorted(APP.rglob("*")) if f.is_file()])
    check()
    single()


main()
