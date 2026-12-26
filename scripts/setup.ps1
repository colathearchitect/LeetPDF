# Pregateste proiectul: Python + biblioteci (uv), modele OCR si model AI. Internetul e folosit doar aici.
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
Set-Location $root
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw "Lipseste uv. Instaleaza-l cu: winget install astral-sh.uv"
}
uv sync --python 3.12 --python-preference managed
if ($LASTEXITCODE) { throw 'Instalarea bibliotecilor a esuat' }

function Get-Verified($url, $dst, $sha) {
    if ((Test-Path $dst) -and (Get-FileHash $dst).Hash -eq $sha) { return }
    New-Item -ItemType Directory -Force (Split-Path $dst) | Out-Null
    curl.exe -sSfL -o "$dst.part" $url
    if ($LASTEXITCODE) { throw "Descarcare esuata: $url" }
    if ((Get-FileHash "$dst.part").Hash -ne $sha) { Remove-Item "$dst.part"; throw "Hash gresit: $url" }
    Move-Item "$dst.part" $dst -Force
    Write-Host "OK $(Split-Path $dst -Leaf)"
}
$t = 'https://github.com/tesseract-ocr/tessdata_fast/raw/4.1.0'
Get-Verified "$t/ron.traineddata" "$root\tessdata\ron.traineddata" '9ADFDE6B51BA4B97EFD10EA37C3070FD3FC2BAD7815E81F5C3C198CD96216CC9'
Get-Verified "$t/eng.traineddata" "$root\tessdata\eng.traineddata" '7D4322BD2A7749724879683FC3912CB542F19906C83BCC1A52132556427170B2'
$m = 'https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0'
Get-Verified "$m/realesr-general-x4v3.pth" "$root\models\realesr-general-x4v3.pth" '8DC7EDB9AC80CCDC30C3A5DCA6616509367F05FBC184AD95B731F05BECE96292'
Get-Verified "$m/realesr-general-wdn-x4v3.pth" "$root\models\realesr-general-wdn-x4v3.pth" '1641F8C4464B9F097C9FDDA5589273713F67CF59F3D909E0BD688F0CEE269DCA'
if (-not (Test-Path "$root\models\enhance.onnx")) { & "$root\.venv\Scripts\python.exe" scripts\convert_model.py }
Write-Host 'Gata. Porneste cu: .venv\Scripts\leetpdf-gui.exe'
