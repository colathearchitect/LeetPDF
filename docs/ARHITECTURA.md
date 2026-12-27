# Arhitectura LeetPDF

## Stack

Python 3.12, PySide6 (Qt 6), PyMuPDF, OpenCV, ONNX Runtime.

De ce nu Tauri sau Electron: timpul se consumă în MuPDF, Tesseract și driverul de printare, toate native oricum. Qt oferă printare nativă
Windows și desenare directă a bitmap-urilor, fără trecerea lor printr-un browser. PyMuPDF aduce într-un singur pachet randarea, redactarea
reală și Tesseract. Prețul este licența AGPL, potrivită pentru o aplicație gratuită cu sursa publică.

## Procese

```text
Interfața (Qt)  ── nu încarcă MuPDF, deci un PDF defect nu o poate dărâma
 ├─ RenderPool   2-6 procese   tiles de 512 px
 ├─ Jobs.edit    1 proces      modificări, salvare, compresie (strict în ordine)
 ├─ Jobs.pool    max. 12       OCR pe pagini, structura documentului, previzualizări
 └─ Printare     1 per lucrare oprit dacă driverul nu răspunde 90 s
```

Procesele auxiliare urmăresc procesul principal și se închid odată cu el, chiar dacă acesta cade.

## Module

| Fișier | Rol |
|---|---|
| `core/render.py` | tiles, cache pe disc, repornirea proceselor căzute |
| `core/docs.py` | deschidere, reparare, salvare atomică, pagini, conversii, compresie |
| `core/session.py` | copia de lucru, undo/redo |
| `core/ocr.py` | preprocesare, recunoaștere, strat invizibil |
| `core/leftover.py` | a doua citire: text sărit lângă sigle, pe benzi colorate și pe poze |
| `core/stamps.py` | ștampile, câmpuri dinamice, preset-uri |
| `core/edit.py` | text, redactare, căutare |
| `core/enhance.py` | îmbunătățire clasică și AI |
| `core/printing.py` | formate de hârtie, verificare, profiluri, procesul de printare |
| `core/gdi.py` | legătura directă cu driverul imprimantei (GDI), formatele înregistrate în el |
| `core/tools.py` | antet, watermark, crop, formulare, așezare pe foi, culori, parolă, conversii, comparare |
| `core/smart.py` | aranjare pe rolă, deviz, verificare înainte de trimitere, împărțirea teancurilor, copii urmăribile |
| `core/winassoc.py` | „Open with” și Default apps |
| `ui/` | fereastră, file, vizualizator, dialoguri, teme |
| `cli.py` | lot și watch folder, peste aceleași funcții |

Toate funcțiile din `core` primesc căi de fișiere, deci interfața, linia de comandă și testele rulează același cod.

## Randare și cache

1. Vizualizatorul trimite lista completă de tiles necesare, în ordinea priorității: schița paginii, tiles vizibile, paginile vecine, miniaturi.
   Lista nouă o înlocuiește pe cea veche, deci cererile depășite la scroll nu se mai calculează.
2. Tiles din aceeași pagină merg de preferință la același proces, ca scanarea să fie decodată o singură dată.
3. Memorie: 400 MB de tiles, numai pentru fila activă. Disc: `%LOCALAPPDATA%\LeetPDF\cache`, limită 1 GB, doar tiles care costă peste 20 ms.
   Documentele cu parolă nu ajung în cache-ul de pe disc.
4. O pagină care oprește motorul de două ori este marcată ca deteriorată; restul documentului rămâne utilizabil.

## Interfața „Liquid Glass”

Documentul ocupă toată fereastra, iar bara și panourile plutesc deasupra. Sticla este o copie micșorată la 1/4 a ceea ce se vede în spate,
estompată o singură dată pe cadru din previzualizările deja calculate, deci nu încetinește derularea (circa 10 ms pe cadru, maxim 15 ms).

## Printare

Paginile se trimit prin GDI, direct la driver, în benzi de 1024 de rânduri. Motorul de printare din Qt a fost abandonat: când fișierul de ieșire se
termina în `.pdf`, ocolea fără avertisment driverul, iar cu driverul real pierdea orientarea și dimensiunile personalizate. Dacă driverul nu acceptă
o dimensiune, lucrarea se oprește cu mesaj; nu se printează pe alt format.

## Undo și salvare

Prima modificare creează o copie de lucru; fiecare modificare se adaugă la sfârșitul ei. Undo taie fișierul la mărimea anterioară, redo pune
octeții la loc. Ștampilele rămân obiecte mobile până la salvare.

- **Doar ștampile, OCR, casete text, rotiri:** octeții originali rămân neschimbați, iar modificările se adaugă la final.
- **Redactare, înlocuire de text, ștergeri:** fișierul se rescrie complet, ca datele șterse să dispară fizic. Fluxurile de imagine neatinse
  nu se recomprimă.

Salvarea scrie un fișier temporar și îl înlocuiește pe cel vechi abia la final.

## Editarea textului: strategia de rezervă

1. Fontul original din PDF, dacă are toate literele noului text.
2. Aceeași familie din Windows (Arial, Times, Calibri…), cu aldine/cursive.
3. Font generic, după tip: serif, monospațiat sau obișnuit.
4. Text mai lung: rândul se poate extinde cu 15%, apoi literele se micșorează până la 60%.
5. Pe scanări: pixelii vechi se înlocuiesc cu culoarea hârtiei din jur, apoi se scrie textul nou.
6. Rânduri înclinate: refuzate, cu recomandarea de a folosi Redact + Text Box.

Nu există reașezarea paragrafelor: unitatea de editare este rândul.

## Defecte de bibliotecă ocolite

- PyMuPDF plasează greșit conținutul pe pagini cu `/Rotate` și `CropBox` decalat → `docs.unrotated()`.
- `rewrite_images()` nu micșorează imaginile de la 300 la 150 DPI → `docs._shrink_images()`.
- `pdfocr_tobytes()` nu recunoaște nimic pe imagini gri → conversie la RGB.
- Modelul românesc amestecă ş/ţ cu ș/ț → normalizare la OCR; căutarea acceptă ambele forme.

## Ce nu este făcut încă

| Funcție | Observații |
|---|---|
| Import/export adnotări XFDF/JSON | |
| PDF/A | necesită validator separat (veraPDF) |
| Compresie MRC | acum: micșorare + JPEG |
| Validarea semnăturilor digitale | acum: detectare și avertisment |
| Actualizare automată | ar trebui să fie opțională, pentru a păstra aplicația offline |
| Semnarea digitală a `.exe`-ului | fără certificat, Windows SmartScreen poate avertiza la prima rulare |

Limite cunoscute: textul se copiază prin selectarea unei zone, nu cuvânt cu cuvânt; cât rulează o operație, celelalte file pot fi citite,
dar uneltele așteaptă; interdicția de copiere se
respectă la export (imagini, text, Excel), dar nu și la selectarea unei zone; cea de printare nu este impusă.

Eliminarea parolelor și a restricțiilor este exclusă intenționat. `docs.open_free()` oprește și uneltele care ar scrie o copie neprotejată.

## Limitele funcțiilor proprii

- **Fit on Plotter Roll:** așază dreptunghiuri, nu contururi; rezultatul este bun, nu garantat optim. Lungime maximă 5 m pe fișier.
- **Check Before Sending:** verifică CNP, IBAN și carduri după cifra de control; numele și adresele nu sunt recunoscute, iar scanările numai după OCR.
- **Split a Scanned Stack:** recunoaște titlul și numărul de la începutul paginii; un act fără ele se separă numai prin pagină goală.
- **Traceable Copies:** codul poate fi scos intenționat; printarea sau fotografierea păstrează doar rândul vizibil.
