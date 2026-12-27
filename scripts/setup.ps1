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
Get-Verified "$t/bul.traineddata" "$root\tessdata\bul.traineddata" 'AEBC9B0FCC8CFAF8A9F38A02BB7B85052BD850744696A2C11CF0081820E5B21E'
Get-Verified "$t/deu.traineddata" "$root\tessdata\deu.traineddata" '19D219BBB6672C869D20A9636C6816A81EB9A71796CB93EBE0CB1530E2CDB22D'
Get-Verified "$t/fra.traineddata" "$root\tessdata\fra.traineddata" 'CED037562E8C80C13122DECE28DD477D399AF80911A28791A66A63AC1E3445CA'
Get-Verified "$t/spa.traineddata" "$root\tessdata\spa.traineddata" '6F2E04D02774A18F01BED44B1111F2CD7F3BA7AC9DC4373CD3F898A40EA6B464'
Get-Verified "$t/ita.traineddata" "$root\tessdata\ita.traineddata" 'B8F89E1E785118DAC4D51AE042C029A64EDB5C3EE42EF73027A6D412748D8827'
$m = 'https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0'
Get-Verified "$m/realesr-general-x4v3.pth" "$root\models\realesr-general-x4v3.pth" '8DC7EDB9AC80CCDC30C3A5DCA6616509367F05FBC184AD95B731F05BECE96292'
Get-Verified "$m/realesr-general-wdn-x4v3.pth" "$root\models\realesr-general-wdn-x4v3.pth" '1641F8C4464B9F097C9FDDA5589273713F67CF59F3D909E0BD688F0CEE269DCA'
if (-not (Test-Path "$root\models\enhance.onnx")) { & "$root\.venv\Scripts\python.exe" scripts\convert_model.py }
Write-Host 'Gata. Porneste cu: .venv\Scripts\leetpdf-gui.exe'
