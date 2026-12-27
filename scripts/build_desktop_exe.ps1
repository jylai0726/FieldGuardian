<#
.SYNOPSIS
    PyInstaller portable packaging script for FieldGuardian Desktop (Scheme A).
    Builds a self-contained portable folder under dist\农田卫士桌面端\ and a clean zip archive.
#>
$ErrorActionPreference = 'Stop'
$projectDirectory = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectDirectory

$python = Join-Path $projectDirectory '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    $python = (Get-Command python.exe -CommandType Application | Where-Object { $_.Source -notlike '*\WindowsApps\*' } | Select-Object -First 1).Source
}
if (-not $python) {
    throw '未找到可用 Python 解释器'
}

$hasPyInstaller = & $python -c "import importlib.util; print('1' if importlib.util.find_spec('PyInstaller') else '0')"
if ($hasPyInstaller.Trim() -ne '1') {
    Write-Host '正在安装 PyInstaller...'
    & $python -m pip install -q pyinstaller
}

$distAppDir = Join-Path $projectDirectory 'dist\农田卫士桌面端'
if (Test-Path -LiteralPath $distAppDir) {
    Remove-Item -Recurse -Force -LiteralPath $distAppDir
}

Write-Host '开始构建农田卫士独立桌面端目录包...'
& $python -m PyInstaller `
    --noconfirm `
    --windowed `
    --onedir `
    --name "农田卫士桌面端" `
    --collect-all "webview" `
    --collect-all "clr_loader" `
    --collect-all "pythonnet" `
    --add-data "templates;templates" `
    --add-data "static;static" `
    --add-data "models;models" `
    --add-data "datasets;datasets" `
    --add-data ".vendor;.vendor" `
    --hidden-import "webview.platforms.edgechromium" `
    --hidden-import "farmguard.frame_source.sources.camera" `
    --hidden-import "farmguard.frame_source.sources.video" `
    --hidden-import "farmguard.frame_source.sources.image" `
    --hidden-import "sklearn.ensemble._forest" `
    --hidden-import "sklearn.tree._tree" `
    desktop_app.py

if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller 构建失败（退出码 $LASTEXITCODE）"
}

Write-Host '写入干净的便携版数据快照 (data/uploads + sqlite3)...'
& $python -c "
import pathlib, shutil, sqlite3
root = pathlib.Path(r'$projectDirectory')
out = root / 'dist' / '农田卫士桌面端'
(out / 'data' / 'uploads').mkdir(parents=True, exist_ok=True)
(out / 'data' / 'drone_return').mkdir(parents=True, exist_ok=True)
(out / 'models' / 'registry').mkdir(parents=True, exist_ok=True)
(out / 'runtime').mkdir(parents=True, exist_ok=True)
for f in (root / 'data' / 'uploads').glob('*'):
    if f.is_file():
        shutil.copy2(f, out / 'data' / 'uploads' / f.name)
src_db = sqlite3.connect((root / 'data' / 'farmguard.sqlite3').as_uri() + '?mode=ro', uri=True)
dst_db = sqlite3.connect(str(out / 'data' / 'farmguard.sqlite3'))
try:
    src_db.backup(dst_db)
finally:
    dst_db.close()
    src_db.close()
shutil.copy2(root / 'README_DESKTOP.md', out / 'README_DESKTOP.md')
"

Write-Host '构建完成：dist\农田卫士桌面端\农田卫士桌面端.exe' -ForegroundColor Green
