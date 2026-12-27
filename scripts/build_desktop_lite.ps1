<#
.SYNOPSIS
    Build a lightweight ONNX-only portable desktop package (~180-250MB, zero PyTorch bloat).
.DESCRIPTION
    Creates an isolated virtual environment without torch/ultralytics/matplotlib/playwright,
    packages desktop_app.py with PyInstaller --onedir, copies ONNX models & static assets,
    and optionally compiles an Inno Setup installer if ISCC.exe is installed.
#>
[CmdletBinding()]
param(
    [string]$PythonExe = "python",
    [switch]$CompileInstaller
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $Root

$BuildVenv = Join-Path $Root "build\venv-lite"
$DistDir = Join-Path $Root "dist\FieldGuardianLite"

Write-Host "[1/5] Verifying ONNX models exist..." -ForegroundColor Cyan
if (-not (Test-Path (Join-Path $Root "models\onnx\manifest.onnx.json"))) {
    throw "models\onnx\manifest.onnx.json not found. Run 'python scripts/export_models_onnx.py' first."
}

Write-Host "[2/5] Preparing clean ONNX-only virtual environment ($BuildVenv)..." -ForegroundColor Cyan
if (-not (Test-Path $BuildVenv)) {
    & $PythonExe -m venv $BuildVenv
}
$VenvPy = Join-Path $BuildVenv "Scripts\python.exe"
& $VenvPy -m pip install --upgrade pip --quiet
& $VenvPy -m pip install --quiet `
    flask waitress pywebview pystray pillow opencv-python-headless `
    numpy scipy scikit-learn joblib onnxruntime reportlab pyinstaller

Write-Host "[3/5] Running PyInstaller --onedir (excluding torch/ultralytics/matplotlib/playwright)..." -ForegroundColor Cyan
& $VenvPy -m PyInstaller `
    --noconfirm --clean --onedir --windowed `
    --name FieldGuardian `
    --distpath (Join-Path $Root "dist") `
    --workpath (Join-Path $Root "build\pyi-lite") `
    --exclude-module torch `
    --exclude-module torchvision `
    --exclude-module ultralytics `
    --exclude-module matplotlib `
    --exclude-module playwright `
    --exclude-module pytest `
    --exclude-module tkinter `
    --add-data "templates;templates" `
    --add-data "static;static" `
    --add-data "models\onnx;models\onnx" `
    --add-data "models\release\manifest.json;models\release" `
    --add-data "models\flight\flight_suitability.joblib;models\flight" `
    --add-data "models\flight\report.json;models\flight" `
    --add-data "datasets\metadata\catalog.sqlite3;datasets\metadata" `
    (Join-Path $Root "desktop_app.py")

Write-Host "[4/5] Copying portable defaults & verifying bundle size..." -ForegroundColor Cyan
$OutDir = Join-Path $Root "dist\FieldGuardian"
$SizeMB = [math]::Round(((Get-ChildItem -LiteralPath $OutDir -Recurse -File | Measure-Object Length -Sum).Sum / 1MB), 1)
Write-Host "Built ONNX-lite desktop bundle at: $OutDir ($SizeMB MB)" -ForegroundColor Green

if ($CompileInstaller) {
    Write-Host "[5/5] Compiling Inno Setup installer..." -ForegroundColor Cyan
    $Iscc = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if (-not $Iscc) {
        Write-Warning "ISCC.exe (Inno Setup 6) not found on PATH. Open installer\FieldGuardian.iss manually in Inno Setup."
    } else {
        & $Iscc.Source (Join-Path $Root "installer\FieldGuardian.iss")
    }
}
