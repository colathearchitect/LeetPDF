# Construieste programul in build\nou, apoi fisierul unic LeetPDF.exe in radacina proiectului
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
Set-Location $root
$py = "$root\.venv\Scripts\python.exe"
if (-not (Test-Path scripts\app.ico)) { & $py scripts\make_icon.py }
& $py -m PyInstaller scripts\leetpdf.spec --noconfirm --distpath build\nou --workpath build --log-level WARN
if ($LASTEXITCODE) { throw 'PyInstaller a esuat' }
& $py scripts\release.py
if ($LASTEXITCODE) { throw 'Impachetarea a esuat' }
