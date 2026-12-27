# Third-party components

LeetPDF itself is free software under the **GNU AGPL v3 or later** (see `LICENSE`). It is built on the components below.
Their full license texts are in the `licenses` folder of the Windows package. The exact versions, and where to get the
source code of each one, are in `licenses/SOURCES.txt`.

| Component | Used for | License |
|---|---|---|
| PyMuPDF / MuPDF (Artifex Software) | PDF engine, includes the Tesseract OCR engine | AGPL v3 |
| Tesseract `tessdata_fast` 4.1.0 (`eng`, `ron`, `bul`, `fra`, `deu`, `ita`, `spa`) | text recognition models | Apache 2.0 |
| Qt / PySide6 (The Qt Company) | interface, printing | LGPL v3 |
| Real-ESRGAN `realesr-general-x4v3` (Xintao Wang) | AI image enhancement model | BSD 3-Clause |
| ONNX Runtime (Microsoft) | runs the AI model | MIT |
| OpenCV | image processing | Apache 2.0 |
| NumPy | numeric computing | BSD 3-Clause |
| Pillow | reading and writing images | MIT-CMU |
| pdf2docx, python-docx | PDF to Word | MIT |
| fontTools, openpyxl, Fire | fonts, Excel files, dependency of pdf2docx | MIT, MIT, Apache 2.0 |
| lxml | dependency of python-docx | BSD 3-Clause |
| Python | language runtime | PSF |
| PyInstaller | builds the `.exe` files | GPL v2 with an exception for the built apps |

Why AGPL: PyMuPDF / MuPDF is offered under the AGPL v3 (or a paid commercial license), so an app distributed with it
must be shared under the same terms, even if it never uses a network.

Changes: `enhance.onnx` was converted by `scripts/convert_model.py` from the two official Real-ESRGAN `.pth` files, which
it blends in one model. The Tesseract models are not modified.

The Qt libraries are separate DLL files in `_internal/PySide6` and can be replaced with your own compatible build.

Icons are drawn with the Segoe Fluent Icons font already present in Windows; the font is not distributed.
