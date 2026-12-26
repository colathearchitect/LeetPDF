# SPDX-FileCopyrightText: 2026 colathearchitect
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Locații locale: setări, cache, modele OCR. Nimic nu părăsește calculatorul."""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path


def home() -> Path:
    own = os.environ.get("LEETPDF_HOME")
    local = Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
    p = Path(own) if own else local / "LeetPDF"
    if not p.exists():
        p.mkdir(parents=True, exist_ok=True)
        if not own:
            adopt(local / "PdfRapid", p)
    return p


def adopt(old: Path, new: Path) -> None:
    """Copiază setările, profilurile și ștampilele de pe vremea când programul se numea PdfRapid."""
    try:
        if (old / "stamps").is_dir():
            shutil.copytree(old / "stamps", new / "stamps", dirs_exist_ok=True)
        for f in old.glob("*.json"):
            a, b = (json.dumps(str(x))[1:-1] for x in (old, new))
            (new / f.name).write_text(f.read_text("utf-8").replace(a, b), "utf-8")
    except OSError:
        pass


def sub(name: str) -> Path:
    p = home() / name
    p.mkdir(parents=True, exist_ok=True)
    return p


def tessdata() -> Path | None:
    """Primul folder care conține modele .traineddata."""
    cands = [os.environ.get("LEETPDF_TESSDATA"), home() / "tessdata"]
    if getattr(sys, "frozen", False):
        cands += [Path(sys.executable).parent / "tessdata", Path(sys._MEIPASS) / "tessdata"]
    cands.append(Path(__file__).resolve().parents[3] / "tessdata")
    for c in cands:
        if c and any(Path(c).glob("*.traineddata")):
            return Path(c)
    return None


def ocr_languages() -> list[str]:
    t = tessdata()
    return sorted(f.name.removesuffix(".traineddata") for f in t.glob("*.traineddata")) if t else []


def load_json(name: str, default):
    try:
        return json.loads((home() / name).read_text("utf-8"))
    except (OSError, ValueError):
        return default


def save_json(name: str, data) -> None:
    p = home() / name
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
    os.replace(tmp, p)


def has_history() -> bool:
    return bool(load_json("recente.json", [])) or any(sub("cache").iterdir())


def clear_history() -> bool:
    """Uită documentele recente și șterge imaginile paginilor. PDF-urile, ștampilele și setările rămân."""
    (home() / "recente.json").unlink(missing_ok=True)
    for d in sub("cache").iterdir():
        shutil.rmtree(d, ignore_errors=True) if d.is_dir() else d.unlink(missing_ok=True)
    return not has_history()


def remove_data() -> bool:
    """La dezinstalare: șterge setările, istoricul, ștampilele și imaginile salvate. Alte fișiere din folder rămân."""
    h = home()
    for d in ("cache", "stamps"):
        shutil.rmtree(h / d, ignore_errors=True)
    for f in [*h.glob("*.json"), *h.glob("*.tmp")]:
        f.unlink(missing_ok=True)
    try:
        h.rmdir()
    except OSError:
        pass  # a rămas ceva pus de utilizator (de exemplu modele OCR) sau un fișier încă folosit
    return not h.exists()


def prune_cache(limit_bytes: int = 1 << 30) -> None:
    """Șterge cele mai vechi documente din cache până sub limită."""
    dirs = []
    for d in sub("cache").iterdir():
        try:
            if d.is_dir():
                size = 0
                for f in d.iterdir():
                    try:
                        size += f.stat().st_size
                    except OSError:
                        pass  # randarea tocmai a redenumit fisierul temporar
                dirs.append((d.stat().st_mtime, size, d))
        except OSError:
            pass
    total = sum(s for _, s, _ in dirs)
    for _, size, d in sorted(dirs):
        if total <= limit_bytes:
            break
        shutil.rmtree(d, ignore_errors=True)
        total -= size
