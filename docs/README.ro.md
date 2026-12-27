# LeetPDF

Vizualizator și editor PDF gratuit pentru Windows, care lucrează numai pe calculatorul tău: fără cloud, cont sau telemetrie.
Interfața este în engleză. Licență: AGPL v3 (`LICENSE`); componentele folosite sunt în `THIRD-PARTY.md`, iar drepturile de autor în `NOTICE`.

## Pornire din surse

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
```

```powershell
.venv\Scripts\leetpdf-gui.exe
```

`setup.ps1` este singurul pas care folosește internetul: instalează bibliotecile și descarcă modelele OCR și AI, cu verificare SHA-256.

## Construirea aplicației

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build.ps1
```

Rezultă un singur fișier, `LeetPDF.exe`, în rădăcina proiectului: are în el programul, licențele și codul sursă. La prima pornire se așază în `%LOCALAPPDATA%\Programs\LeetPDF` și pune scurtături pe desktop și în Start.

## Linia de comandă

```text
leetpdf-cli ocr     scanari\ rezultat\ --lang ron+eng
leetpdf-cli stamp   intrari\ iesiri\ --image stampila.png --x 140 --y 250 --w 45 --text "Nr. {n:04}" --start 120
leetpdf-cli watch   intrari\ iesiri\ --ocr --preset "Registratura"
leetpdf-cli merge   unit.pdf a.pdf b.pdf poza.jpg
leetpdf-cli split   mare.pdf bucati\ --every 10
leetpdf-cli compress mare.pdf mic.pdf --level medium
leetpdf-cli img2pdf album.pdf 1.jpg 2.png
leetpdf-cli pdf2img doc.pdf imagini\ --dpi 300 --format jpg
leetpdf-cli enhance scan.pdf curat.pdf --mode document
leetpdf-cli print   doc.pdf --printer "HP" --scale actual --duplex long
```

Limbi pentru `--lang`: `ron`, `eng`, `bul`, `fra`, `deu`, `ita`, `spa`; mai multe deodată se leagă cu `+`.

Unelte de așezare, conversie și verificare:

```text
leetpdf-cli nup     doc.pdf foi.pdf -n 4 --paper A3
leetpdf-cli poster  plan.pdf foi.pdf --scale 100 --paper A4
leetpdf-cli convert tot.pdf oferta.docx tabel.xlsx note.md poza.jpg
leetpdf-cli compare vechi.pdf nou.pdf diferente.pdf
leetpdf-cli nest    rola.pdf plan1.pdf plan2.pdf --roll 914
leetpdf-cli cost    planuri.pdf --bw 8 --color 25 --csv deviz.csv
leetpdf-cli privacy act.pdf --clean act_curat.pdf
leetpdf-cli smartsplit teanc.pdf documente\
leetpdf-cli copies  oferta.pdf copii\ "Ion Pop" "Firma SRL"
leetpdf-cli whose   copie_gasita.pdf
leetpdf-cli printers --formats "HP DesignJet"
```

Lista completă: `leetpdf-cli --help`. Conversia din Word, Excel și PowerPoint folosește Microsoft Office sau LibreOffice de pe calculator.

## Aplicație implicită pentru PDF

La prima pornire, `LeetPDF.exe` apare în „Open with”. Pentru deschidere automată: butonul „Set as Default” de pe ecranul de start, apoi
confirmarea în Windows; Windows nu permite niciunui program să facă singur acest pas. `leetpdf-cli unregister` elimină înregistrarea.

## Protecția documentelor

LeetPDF nu elimină parole și restricții. Un document protejat se deschide cu parola lui și rămâne protejat la salvare; uneltele care ar crea o
copie neprotejată îl refuză.

Coordonatele ștampilelor sunt în milimetri, din colțul stânga-sus al paginii așa cum se vede. Din surse, comanda este `.venv\Scripts\leetpdf.exe`.

## Teste

```powershell
.venv\Scripts\python.exe -m pytest -q -n 6
```

Vezi `docs\ARHITECTURA.md` și `docs\PLAN_TESTARE.md`.
