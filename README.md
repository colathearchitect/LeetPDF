Sup cuh? Tired of those junky, moving-ahh PDF apps stuttering like a microwave? Download Leet for free — does more than those bish-ahh paywalled clowns ever will cuh. Compress, merge, view, OCR, stamp, edit, whatever. Free, open source, zero cloud bullshit cuh. Stay leet, cuh.

<p align="center"><img src="docs/images/logo.png" width="112" alt="LeetPDF logo"></p>
<h1 align="center">LeetPDF</h1>
<p align="center"><b>A free PDF viewer, editor and toolbox for Windows.</b><br>
Everything runs on your computer: no cloud, no account, no telemetry, no ads.</p>
<p align="center"><a href="../../releases/latest"><b>⬇ Download for Windows</b></a></p>

![LeetPDF home screen](docs/images/home.jpg)

## What it does

- **Edit text, even on scans.** Click a line, change it. On scanned pages, LeetPDF looks for the matching font among those installed on your PC and imitates its size, weight, slant, color and the paper.
- **OCR.** Makes scans searchable and copyable, in English, Romanian, Bulgarian, French, German, Italian and Spanish. Also reads text on photos, posters, dark screenshots and large drawing sheets, even when the page mixes real text with pictures. Printed text only, not handwriting.
- **Enhance with AI.** Cleans up scans and sharpens images with a model that runs locally.
- **Print preview that tells the truth.** Real sheet, real margins, and exactly what would be cut off.
- **Page size always visible**, in A-format and millimeters.
- **Tabs**, light and dark theme, full screen.

| Edit a scanned page | Search inside a scan |
|---|---|
| ![Editing text on a scan](docs/images/edit.jpg) | ![OCR search results](docs/images/ocr.jpg) |

| Print preview | AI enhancement, before and after |
|---|---|
| ![Print preview showing what is cut off](docs/images/print.jpg) | ![Blurry image and enhanced image](docs/images/ai.jpg) |

<details>
<summary><b>All 47 tools</b></summary>

**Edit**

- Text Box: drag a rectangle and type
- Edit Text: click a line to change it
- Highlight: drag over text to mark it
- Comment: click-drag a spot and write a note
- Stamp: signature image, or text with date and number
- QR Code: turn a text or link into a QR code on the page
- Fill Form: type into the fields of a PDF form
- Page Numbers, Header: page numbers, header and footer
- Watermark: transparent text across the pages
- Redact: permanently removes the content of an area, not just covers it
- Delete Image: click an image to remove it
- Recognize Text (OCR): make scans searchable and copyable

**Pages**

- Rotate: the pages selected on the left, or the current one
- Delete Pages: the pages selected on the left, or the current one
- Extract Pages: save the selected pages as a new PDF
- Remove Blank Pages: finds blank pages, scanned ones too
- Crop: trim margins, automatically or in mm
- Change Page Size: bring all pages to A4, A3 and so on
- Halve Double Pages: scanned books: one page from each side
- Merge PDFs: combine PDFs and images into one file
- Split PDF: every N pages or by ranges

**Print layout**

- Pages per Sheet: 2, 4, 6, 9 or 16 pages on a sheet
- Booklet: print two-sided, fold, done
- Poster: enlarge a page over several sheets
- Letterhead / Overlay: put another PDF behind or on top
- Change Colors: grayscale, CMYK or inverted

**Convert**

- Convert to PDF: Word, Excel, PowerPoint, text, web page, EPUB and images
- Images to PDF: JPG, PNG or TIFF into one PDF
- PDF to Word: an editable .docx document
- Tables to Excel: every table on its own sheet
- PDF to Images: each page as PNG, JPG or TIFF
- Extract Images: save the pictures inside the document
- PDF to Text: plain text, Markdown or web page

**Document**

- Compress PDF: a smaller file, easy to email
- Enhance with AI: cleaner scans and sharper images
- Protect with Password: AES-256 password and permissions
- Flatten: make forms and comments permanent
- Bookmarks: edit the table of contents
- Properties: title, author and file details
- Compare Versions: two versions side by side, with differences framed
- Search in Folder: find a text in all PDFs of a folder

**Leet tools**

- Fit on Plotter Roll: arranges drawings of any size to use the least paper
- Print Cost: formats, m², ink coverage and price before you print
- Check Before Sending: finds ID numbers, IBANs, hidden text and data, and removes them
- Split a Scanned Stack: separates invoices and contracts, and names each file
- Traceable Copies: a coded copy for each person, to find the source of a leak
- Whose Copy Is This?: reads the code of a traceable copy

</details>

## Install

1. Download `LeetPDF.exe` from [Releases](../../releases/latest). It is one file with everything in it.
2. Double-click it. The first time it takes a few seconds, puts a shortcut on the desktop and in the Start menu, then opens.

It needs no administrator rights. The program is kept in `%LOCALAPPDATA%\Programs\LeetPDF`, together with its source code.

Needs 64-bit Windows 10 or 11. Converting Word, Excel and PowerPoint files to PDF also needs Microsoft Office or LibreOffice.

**"Windows protected your PC"?** LeetPDF is new and not digitally signed yet, so Windows does not recognize it. You can compare
the file with the SHA-256 written on the release page:

```powershell
Get-FileHash .\LeetPDF.exe
```

If it matches and you trust this page, choose **More info**, then **Run anyway**.

**Uninstall:** home screen, **About**, **Uninstall…**, then delete the folder.

## Privacy

LeetPDF does not send your files or any usage data anywhere. Links such as the donation page open in your browser, only when you
click them. Settings, stamps, the recent files list and saved page images stay in `%LOCALAPPDATA%\LeetPDF`; **Clear history** on the
home screen deletes the recent list and the page images.

LeetPDF does not remove passwords or restrictions from protected documents.

## Command line

```text
leetpdf-cli ocr       scans\ results\ --lang eng
leetpdf-cli merge     all.pdf a.pdf b.pdf photo.jpg
leetpdf-cli split     big.pdf parts\ --every 10
leetpdf-cli compress  big.pdf small.pdf --level medium
leetpdf-cli enhance   scan.pdf clean.pdf --mode document
leetpdf-cli compare   old.pdf new.pdf differences.pdf
```

Full list: `leetpdf-cli --help`

## Build from source

Needs [uv](https://docs.astral.sh/uv/). `setup.ps1` is the only step that uses the internet: it installs the libraries and downloads
the OCR and AI models, checking their SHA-256.

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
```

```powershell
.venv\Scripts\leetpdf-gui.exe
```

Run the tests, then build the package:

```powershell
.venv\Scripts\python.exe -m pytest -q -n 6
```

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build.ps1
```

The developer notes in `docs` and the code comments are in Romanian.

## License

Copyright (C) 2026 colathearchitect. Free software under the [GNU AGPL v3 or later](LICENSE), with no warranty. LeetPDF is built on
[PyMuPDF](https://github.com/pymupdf/PyMuPDF), which is offered under the AGPL. Other components: [THIRD-PARTY.md](THIRD-PARTY.md).

## Support

[Donate if you want, or don’t, idc.](https://ko-fi.com/colathearchitect)
