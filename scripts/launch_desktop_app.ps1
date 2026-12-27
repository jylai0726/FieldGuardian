param(
    [switch]$Check,
    [switch]$DebugMode,
    [switch]$Console,
    [switch]$NoPhoneGateway,
    [switch]$Maximized,
    [int]$Port = 0
)
$ErrorActionPreference = 'Stop'
$projectDirectory = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectDirectory

$candidates = @()
$venvPython = Join-Path $projectDirectory '.venv\Scripts\python.exe'
if (Test-Path -LiteralPath $venvPython) {
    $candidates += @{ File = $venvPython; Prefix = @() }
}
$pyCommand = Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
if ($pyCommand) {
    $candidates += @{ File = $pyCommand.Source; Prefix = @('-3.12') }
}
foreach ($pythonCommand in @(Get-Command python.exe -CommandType Application -ErrorAction SilentlyContinue)) {
    if ($pythonCommand.Source -notlike '*\WindowsApps\*') {
        $candidates += @{ File = $pythonCommand.Source; Prefix = @() }
    }
}
if ($pyCommand) {
    $candidates += @{ File = $pyCommand.Source; Prefix = @('-3') }
}

$desktopEntry = Join-Path $projectDirectory 'desktop_app.py'
$lastFailure = ''

foreach ($candidate in $candidates) {
    $executable = $candidate.File
    $prefixArguments = $candidate.Prefix
    try {
        & $executable @prefixArguments -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>$null
        if ($LASTEXITCODE -ne 0) { continue }
        $preflightText = & $executable @prefixArguments $desktopEntry --check 2>&1
        if ($LASTEXITCODE -ne 0) {
            $lastFailure = ($preflightText | Out-String).Trim()
            continue
        }
    } catch { continue }

    if ($Check) {
        Write-Host ($preflightText | Out-String)
        exit 0
    }

    $appArgs = @($desktopEntry)
    if ($Port -gt 0) { $appArgs += @('--port', "$Port") }
    if ($NoPhoneGateway) { $appArgs += '--no-phone-gateway' }
    if ($DebugMode) { $appArgs += '--debug' }
    if ($Maximized) { $appArgs += '--maximized' }

    # Prefer windowless pythonw.exe for clean native launch unless debug/console mode requested
    $pythonw = Join-Path (Split-Path -Parent $executable) 'pythonw.exe'
    if (-not $Console -and -not $DebugMode -and ($prefixArguments.Count -eq 0) -and (Test-Path -LiteralPath $pythonw)) {
        $quotedArgs = ($appArgs | ForEach-Object { '"' + ($_ -replace '"', '\"') + '"' }) -join ' '
        Start-Process -FilePath $pythonw -ArgumentList $quotedArgs -WorkingDirectory $projectDirectory
        exit 0
    }

    & $executable @prefixArguments @appArgs
    exit $LASTEXITCODE
}

Write-Host '未找到满足桌面端依赖的 Python 3.10+ 环境。' -ForegroundColor Red
Write-Host '请先在项目目录执行：pip install -r requirements-desktop.txt' -ForegroundColor Yellow
if ($lastFailure) {
    Write-Host ''
    Write-Host '自检详情：'
    Write-Host $lastFailure
}
exit 1
