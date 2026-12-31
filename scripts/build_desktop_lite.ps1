<#
.SYNOPSIS
    Build a lightweight ONNX-only standalone desktop bundle + portable ZIP + optional Inno Setup installer.
.DESCRIPTION
    Uses uv + uv.lock (`uv sync --locked --no-dev --group build`) to construct a reproducible,
    ONNX-only isolated build environment WITHOUT PyTorch/Ultralytics/Matplotlib/Playwright/Pytest,
    verifies scikit-learn version matches models/flight/report.json, packages desktop entry via
    PyInstaller --onedir using curated seed_data/ (never live workspace data/), and syncs all
    artifact/installer versions from fieldguardian.__version__.
#>
[CmdletBinding()]
param(
    [switch]$CompileInstaller,
    [switch]$SkipVenvInstall,
    [switch]$RefreshSeedData
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $Root

$BuildVenv = Join-Path $Root "build\venv-lite"
$DistDir = Join-Path $Root "dist\FieldGuardian"
$VenvPy = Join-Path $BuildVenv "Scripts\python.exe"

Write-Host "[1/6] Verifying uv lockfile, ONNX models, flight ML artifacts, and curated seed_data..." -ForegroundColor Cyan
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw "uv CLI not found on PATH. Please install uv (https://docs.astral.sh/uv/) before packaging."
}
& uv lock --check --offline
if ($LASTEXITCODE -ne 0) {
    throw "uv.lock is out of sync with pyproject.toml. Run 'uv lock' first."
}

foreach ($req in @(
    "models\onnx\manifest.onnx.json",
    "models\release\manifest.json",
    "models\flight\flight_suitability.joblib",
    "models\flight\report.json"
)) {
    if (-not (Test-Path (Join-Path $Root $req))) {
        throw "Required artifact missing: $req"
    }
}

if ($RefreshSeedData) {
    Write-Host "  Refreshing sanitized seed_data/ snapshot via scripts\prepare_seed_data.py..." -ForegroundColor Yellow
    & uv run python (Join-Path $Root "scripts\prepare_seed_data.py")
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to prepare seed_data snapshot."
    }
}

foreach ($seedReq in @(
    "seed_data\farmguard.sqlite3",
    "seed_data\uploads",
    "seed_data\manifest.json"
)) {
    if (-not (Test-Path (Join-Path $Root $seedReq))) {
        throw "Curated seed data missing: $seedReq. Live data/ is intentionally NOT packaged directly. Run 'uv run python scripts/prepare_seed_data.py' (or pass -RefreshSeedData) to build and inspect seed_data/ first."
    }
}

Write-Host "[2/6] Syncing locked ONNX-only build environment via uv.lock ($BuildVenv)..." -ForegroundColor Cyan
if (-not $SkipVenvInstall -or -not (Test-Path $VenvPy)) {
    $PrevUvEnv = $env:UV_PROJECT_ENVIRONMENT
    try {
        $env:UV_PROJECT_ENVIRONMENT = $BuildVenv
        & uv sync --locked --no-dev --group build
        if ($LASTEXITCODE -ne 0) {
            throw "uv sync --locked --no-dev --group build failed with exit code $LASTEXITCODE"
        }
    } finally {
        if ($null -eq $PrevUvEnv) {
            Remove-Item Env:UV_PROJECT_ENVIRONMENT -ErrorAction SilentlyContinue
        } else {
            $env:UV_PROJECT_ENVIRONMENT = $PrevUvEnv
        }
    }
}

Write-Host "  Checking version metadata, sklearn compatibility, lean ONNX-only boundary, and seed_data release integrity..." -ForegroundColor Cyan
$VerifyPy = @'
import contextlib, hashlib, importlib.util, json, os, sqlite3, tomllib, sklearn, fieldguardian
from pathlib import Path
from fieldguardian.app.auth import DEFAULT_PASSWORD_HASH, DEFAULT_USERNAME
root = Path(os.environ['FG_BUILD_ROOT'])
pyproj_ver = tomllib.loads((root / 'pyproject.toml').read_text(encoding='utf-8'))['project']['version']
pkg_ver = fieldguardian.__version__
if pyproj_ver != pkg_ver:
    raise SystemExit(f'Version mismatch: pyproject.toml={pyproj_ver} != fieldguardian.__version__={pkg_ver}')
report = json.loads((root / 'models/flight/report.json').read_text(encoding='utf-8'))
expected_sk = report.get('sklearn_version')
if expected_sk and sklearn.__version__ != expected_sk:
    raise SystemExit(f'scikit-learn version mismatch: build env={sklearn.__version__}, flight model expects={expected_sk}')
forbidden = [m for m in ('torch', 'ultralytics', 'pytest', 'playwright', 'fitz') if importlib.util.find_spec(m) is not None]
if forbidden:
    raise SystemExit(f'Unexpected heavy/dev dependencies in build env: {forbidden}')
seed_dir = root / 'seed_data'
manifest = json.loads((seed_dir / 'manifest.json').read_text(encoding='utf-8'))
if manifest.get('include_non_demo'):
    raise SystemExit('Release check blocked: seed_data manifest has include_non_demo=true')
if manifest.get('upload_files_missing'):
    raise SystemExit(f"Release check blocked: missing demo uploads {manifest['upload_files_missing']}")
seed_db = seed_dir / 'farmguard.sqlite3'
actual_sha = hashlib.sha256(seed_db.read_bytes()).hexdigest()
if actual_sha != manifest.get('db_sha256'):
    raise SystemExit(f"Release check blocked: seed_data db_sha256 mismatch ({actual_sha} != {manifest.get('db_sha256')})")
with contextlib.closing(sqlite3.connect(seed_db.as_uri() + '?mode=ro', uri=True)) as db:
    if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
        raise SystemExit('Release check blocked: seed_data integrity_check failed')
    fk = db.execute('PRAGMA foreign_key_check').fetchall()
    if fk:
        raise SystemExit(f'Release check blocked: seed_data foreign_key_check failed ({len(fk)} rows)')
    for tbl in ('auth_sessions', 'agent_messages', 'audit_logs', 'phone_pairings'):
        cnt = db.execute(f'SELECT COUNT(*) FROM {tbl}').fetchone()[0]
        if cnt != 0:
            raise SystemExit(f'Release check blocked: seed_data table {tbl} has {cnt} non-zero rows')
    users = db.execute('SELECT username, password_hash FROM users').fetchall()
    if users != [(DEFAULT_USERNAME, DEFAULT_PASSWORD_HASH)]:
        raise SystemExit('Release check blocked: seed_data users table does not match independent demo factory account')
    refs = [r[0] for r in db.execute("SELECT DISTINCT storage_key FROM photos WHERE storage_key IS NOT NULL AND storage_key != ''")]
    missing_disk = [k for k in refs if not (seed_dir / 'uploads' / k).is_file()]
    if missing_disk:
        raise SystemExit(f'Release check blocked: {len(missing_disk)} referenced photos missing in seed_data/uploads')
print(pkg_ver)
'@
$env:FG_BUILD_ROOT = $Root
$AppVersion = ($VerifyPy | & $VenvPy -).Trim()
if ($LASTEXITCODE -ne 0 -or -not $AppVersion) {
    throw "Pre-pack environment or seed_data release verification failed."
}

$PortableZip = Join-Path $Root "dist\FieldGuardian-Desktop-Lite-v$AppVersion-win64-portable.zip"
Write-Host "  Verified FieldGuardian v$AppVersion (locked uv.lock, sklearn matches flight model, ONNX-only, seed_data SHA256/FK/demo account OK)." -ForegroundColor Green
Write-Host "  [Reminder] Automated read-only checks cannot replace manual sign-off on demo image content and distribution licensing." -ForegroundColor Yellow

Write-Host "[3/6] Generating Windows .ico brand icon..." -ForegroundColor Cyan
$IconPath = Join-Path $Root "build\fieldguardian.ico"
New-Item -ItemType Directory -Force -Path (Join-Path $Root "build") | Out-Null
& $VenvPy -c "from fieldguardian.app.desktop_tray import build_brand_tray_icon; img=build_brand_tray_icon(256); img.save(r'$IconPath', format='ICO', sizes=[(256,256),(128,128),(64,64),(48,48),(32,32),(16,16)])"
if ($LASTEXITCODE -ne 0) { throw "Icon generation failed." }

Write-Host "[4/6] Running PyInstaller --onedir (locked ONNX-only bundle + curated seed_data/)..." -ForegroundColor Cyan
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
    "--add-data", "$Root\seed_data\farmguard.sqlite3;seed_data",
    "--add-data", "$Root\seed_data\uploads;seed_data\uploads",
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
    Write-Host "[6/6] Compiling Inno Setup 6 installer (v$AppVersion)..." -ForegroundColor Cyan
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
        & $IsccPath "/DMyAppVersion=$AppVersion" (Join-Path $Root "installer\FieldGuardian.iss")
        if ($LASTEXITCODE -ne 0) { throw "Inno Setup compilation failed with exit code $LASTEXITCODE" }
        $SetupExe = Join-Path $Root "dist\installer\FieldGuardian-Desktop-Setup-$AppVersion.exe"
        if (-not (Test-Path $SetupExe)) {
            throw "Expected Inno Setup artifact not found: $SetupExe"
        }
        $SetupMB = [math]::Round(((Get-Item $SetupExe).Length / 1MB), 1)
        Write-Host "Built Inno Setup installer: $SetupExe ($SetupMB MB)" -ForegroundColor Green
    }
}
