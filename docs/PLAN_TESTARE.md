# Plan de testare

## Automat: `pytest -q -n 6`

| Zonă | Ce se verifică |
|---|---|
| Randare | tiles identice cu pagina întreagă la 0/90/180/270°; proces omorât → repornire; fișierul se eliberează la salvare |
| Fișiere corupte | trunchiat, fără `startxref`, cu octeți străini: deschidere, editare, salvare curată; pagină defectă între pagini bune |
| Parole | parolă greșită/corectă; protecția rămâne după salvare; nimic în cache-ul de pe disc |
| OCR 300 DPI | scanări cu praf, umbră, înclinare 3° și −2,2°; diacritice; textul cade exact peste cerneală; pixelii paginii neschimbați |
| Rotații mixte | `/Rotate` 0/90/180/270 + CropBox decalat; scanări culcate sau răsturnate fără marcaj |
| Ștampile | poziție și orientare la orice rotație; transparență; unghi liber; 200 de pagini numerotate; strat separat |
| Fără pierderi | JPEG-ul original rămâne identic bit cu bit; octeții inițiali păstrați la salvarea cu ștampile |
| Redactare | textul lipsește din toate fluxurile decomprimate, cu martor înainte; pixelii scanării sunt șterși |
| Editare text | linia de bază neschimbată, rândurile vecine intacte, pe pagini rotite și pe scanări |
| Previzualizare la print | tăierea și scara arătate, comparate cu un PDF tipărit prin driverul real; margini, pagini mixte, driver care nu răspunde |
| Editare pe scanări fără text | pagini drepte, înclinate, rotite, decupate; 1 bit, PNG, fâșii, transparență; tabel și antet alb pe albastru; textul nou se recitește cu OCR de pe foaie; ștergere, rând lung, undo; imagine folosită pe două pagini |
| Conversii | merge/split/extract, TIFF multipagină, EXIF, compresie care nu mărește niciodată fișierul |
| AI | fără îmbinări vizibile între bucăți, transparență păstrată |
| Printare | driver real „Microsoft Print to PDF”: orientare per pagină, poziție, A3, carte de vizită, refuzul dimensiunilor neacceptate; blocare simulată → oprire |
| Unelte noi | fiecare la 0/90/180/270°; posterul se reasamblează identic; broșura are ordinea corectă; compararea marchează doar diferența |
| Protecție | nicio unealtă nu scrie o copie neprotejată a unui document protejat |
| Confidențialitate | datele șterse lipsesc din toate fluxurile decomprimate; restul rândului rămâne |
| Aranjare pe rolă | 60 de seturi aleatoare: fără suprapuneri, fără depășirea rolei, scară 1:1 |
| Interfață | 100 de file care încap mereu, comutare rapidă, mutare/redimensionare/rotire ștampilă, undo/redo, salvare |
| Linie de comandă | foldere, numerotare continuă, fișier defect în lot, watch folder |

Aceleași teste CLI pe aplicația împachetată:

```powershell
$env:LEETPDF_CLI="$PWD\dist\LeetPDF\leetpdf-cli.exe"; .venv\Scripts\python.exe -m pytest tests\test_cli.py -q; Remove-Item Env:LEETPDF_CLI
```

## Viteză: `python scripts\bench.py`

Rezultate pe Intel i9-14900HX, 64 GB RAM, 26.12.2026:

| Măsurătoare | 500 scanări, 829 MB | 5000 pagini text |
|---|---|---|
| Prima pagină clară | 108 ms | 193 ms |
| Salt la o pagină nouă | 133–151 ms | 30–39 ms |

Ștampilă pe 500 de pagini plus salvare: 1,6 s. OCR la 300 DPI: 8,2 pagini/s cu 12 procese, pe scanări generate cu 20 de rânduri.
Prag de regresie propus: peste dublul acestor valori pe același calculator.

## Manual, înainte de distribuire

1. **Imprimantă și plotter fizic:** formatele din dialog comparate cu cele din driver; Fit, Actual size (se măsoară cu rigla), față-verso pe ambele laturi, A3 pe A4, imprimantă oprită în timpul lucrării.
2. **Documente reale:** 20–30 de scanări proprii, cu tabele, scris mărunt, ștampile peste text. Testele automate folosesc pagini generate.
3. **Fișierele rezultate** deschise în Adobe Acrobat, Edge și Chrome: căutare în textul OCR, ștampile, salvare fără mesaje de reparare.
4. **Calculator curat,** cu 8 GB RAM, fără Python; Windows 10 (iconițe) și ecran la 100%, 150%, 200%.
5. **AI:** comparație cifră cu cifră pe un act cu scris mic.
