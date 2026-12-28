<#
.SYNOPSIS
    Build a lightweight ONNX-only standalone desktop bundle + portable ZIP + optional Inno Setup installer.
.DESCRIPTION
    Creates an isolated virtual environment WITHOUT PyTorch/Ultralytics/Matplotlib/Playwright,
    packages desktop_app.py via PyInstaller --onedir with all ONNX weights, flight ML v3.0,
    YOLOv8n-det ONNX plugin, and seed demo database, then produces a portable .zip and Inno Setup .exe.
#>
[CmdletBinding()]
param(
    [string]$PythonExe = "python",
    [switch]$CompileInstaller,
    [switch]$SkipVenvInstall
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $Root

$BuildVenv = Join-Path $Root "build\venv-lite"
$DistDir = Join-Path $Root "dist\FieldGuardian"
$PortableZip = Join-Path $Root "dist\FieldGuardian-Desktop-Lite-v4.4.0-win64-portable.zip"

Write-Host "[1/6] Verifying ONNX models and flight ML artifacts..." -ForegroundColor Cyan
foreach ($req in @(
    "models\onnx\manifest.onnx.json",
    "models\release\manifest.json",
    "models\flight\flight_suitability.joblib"
)) {
    if (-not (Test-Path (Join-Path $Root $req))) {
        throw "Required artifact missing: $req"
    }
}

Write-Host "[2/6] Preparing clean ONNX-only virtual environment ($BuildVenv)..." -ForegroundColor Cyan
if (-not (Test-Path (Join-Path $BuildVenv "Scripts\python.exe"))) {
    & $PythonExe -m venv $BuildVenv
}
$VenvPy = Join-Path $BuildVenv "Scripts\python.exe"
if (-not $SkipVenvInstall) {
    & $VenvPy -m pip install --upgrade pip --quiet
    & $VenvPy -m pip install --quiet `
        click pyyaml flask waitress pywebview pystray pillow opencv-python-headless `
        numpy scipy scikit-learn joblib onnxruntime reportlab qrcode pyinstaller
    & $VenvPy -m pip install --quiet --no-deps -e $Root
}

Write-Host "[3/6] Generating Windows .ico brand icon..." -ForegroundColor Cyan
$IconPath = Join-Path $Root "build\fieldguardian.ico"
New-Item -ItemType Directory -Force -Path (Join-Path $Root "build") | Out-Null
& $VenvPy -c "from fieldguardian.app.desktop_tray import build_brand_tray_icon; img=build_brand_tray_icon(256); img.save(r'$IconPath', format='ICO', sizes=[(256,256),(128,128),(64,64),(48,48),(32,32),(16,16)])"

Write-Host "[4/6] Running PyInstaller --onedir (zero PyTorch/Ultralytics/Matplotlib/Playwright)..." -ForegroundColor Cyan
$PyiArgs = @(
    "-m", "PyInstaller",
    "--noconfirm", "--clean", "--onedir", "--windowed",
    "--name", "FieldGuardian",
    "--icon", $IconPath,
    "--distpath", (Join-Path $Root "dist"),
    "--workpath", (Join-Path $Root "build\pyi-lite"),
    "--specpath", (Join-Path $Root "build"),
    "--collect-all", "webview",
    "--collect-all", "clr_loader",
    "--collect-all", "pythonnet",
    "--collect-all", "onnxruntime",
    "--collect-submodules", "fieldguardian",
    "--collect-submodules", "pystray",
    "--collect-submodules", "reportlab",
    "--hidden-import", "sklearn.ensemble._hist_gradient_boosting.gradient_boosting",
    "--hidden-import", "sklearn.ensemble._voting",
    "--hidden-import", "sklearn.neural_network._multilayer_perceptron",
    "--hidden-import", "sklearn.preprocessing._data",
    "--hidden-import", "sklearn.pipeline",
    "--hidden-import", "scipy.ndimage",
    "--hidden-import", "scipy.special.cython_special",
    "--exclude-module", "torch",
    "--exclude-module", "torchvision",
    "--exclude-module", "ultralytics",
    "--exclude-module", "matplotlib",
    "--exclude-module", "playwright",
    "--exclude-module", "pytest",
    "--exclude-module", "tkinter",
    "--exclude-module", "IPython",
    "--exclude-module", "jupyter",
    "--exclude-module", "pandas",
    "--exclude-module", "sympy",
    "--add-data", "$Root\fg-workspace.yaml;.",
    "--add-data", "$Root\configs;configs",
    "--add-data", "$Root\templates;templates",
    "--add-data", "$Root\static;static",
    "--add-data", "$Root\models\onnx;models\onnx",
    "--add-data", "$Root\models\release\manifest.json;models\release",
    "--add-data", "$Root\models\release\pipeline.json;models\release",
    "--add-data", "$Root\models\flight\flight_suitability.joblib;models\flight",
    "--add-data", "$Root\models\flight\report.json;models\flight",
    "--add-data", "$Root\models\registry\wheat_lesion_det_v1;models\registry\wheat_lesion_det_v1",
    "--add-data", "$Root\datasets\original;datasets\original",
    "--add-data", "$Root\datasets\metadata\catalog.sqlite3;datasets\metadata",
    "--add-data", "$Root\training\demo;training\demo",
    "--add-data", "$Root\docs\benchmarks\calibration_report.json;docs\benchmarks",
    "--add-data", "$Root\docs\benchmarks\flight_ablation_report.json;docs\benchmarks",
    "--add-data", "$Root\data\farmguard.sqlite3;seed_data",
    "--add-data", "$Root\data\uploads;seed_data\uploads",
    (Join-Path $Root "scripts\pyi_desktop_entry.py")
)
& $VenvPy @PyiArgs
if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed with exit code $LASTEXITCODE" }

Write-Host "[5/6] Measuring bundle size and building portable ZIP..." -ForegroundColor Cyan
$SizeMB = [math]::Round(((Get-ChildItem -LiteralPath $DistDir -Recurse -File | Measure-Object Length -Sum).Sum / 1MB), 1)
Write-Host "Built ONNX-Lite bundle: $DistDir ($SizeMB MB unpacked)" -ForegroundColor Green

if (Test-Path $PortableZip) { Remove-Item -Force $PortableZip }
& $VenvPy -c "import zipfile; from pathlib import Path; src=Path(r'$DistDir'); dst=Path(r'$PortableZip'); zf=zipfile.ZipFile(dst,'w',zipfile.ZIP_DEFLATED,compresslevel=6); [zf.write(f, f.relative_to(src.parent)) for f in sorted(src.rglob('*')) if f.is_file()]; zf.close()"
$ZipMB = [math]::Round(((Get-Item $PortableZip).Length / 1MB), 1)
Write-Host "Built portable ZIP: $PortableZip ($ZipMB MB)" -ForegroundColor Green

if ($CompileInstaller) {
    Write-Host "[6/6] Compiling Inno Setup 6 installer..." -ForegroundColor Cyan
    $IsccPath = $null
    $cmd = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if ($cmd) { $IsccPath = $cmd.Source }
    if (-not $IsccPath) {
        foreach ($cand in @(
            "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
            "C:\Program Files\Inno Setup 6\ISCC.exe",
            "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
        )) {
            if (Test-Path $cand) { $IsccPath = $cand; break }
        }
    }
    if (-not $IsccPath) {
        Write-Warning "ISCC.exe (Inno Setup 6) not found. Skipping Setup .exe compilation."
    } else {
        & $IsccPath (Join-Path $Root "installer\FieldGuardian.iss")
        if ($LASTEXITCODE -ne 0) { throw "Inno Setup compilation failed with exit code $LASTEXITCODE" }
        $SetupExe = Join-Path $Root "dist\installer\FieldGuardian-Desktop-Setup-4.3.1.exe"
        if (Test-Path $SetupExe) {
            $SetupMB = [math]::Round(((Get-Item $SetupExe).Length / 1MB), 1)
            Write-Host "Built Inno Setup installer: $SetupExe ($SetupMB MB)" -ForegroundColor Green
        }
    }
}
