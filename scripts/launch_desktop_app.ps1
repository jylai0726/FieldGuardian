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

$appArgs = @('desktop')
if ($Check) { $appArgs += '--check' }
if ($Port -gt 0) { $appArgs += @('--port', "$Port") }
if ($NoPhoneGateway) { $appArgs += '--no-phone-gateway' }
if ($DebugMode) { $appArgs += '--debug' }
if ($Maximized) { $appArgs += '--maximized' }

$venvPy = Join-Path $projectDirectory '.venv\Scripts\python.exe'
$venvPyw = Join-Path $projectDirectory '.venv\Scripts\pythonw.exe'

if ($Check) {
    if (Test-Path -LiteralPath $venvPy) {
        & $venvPy -m fieldguardian @appArgs
    } else {
        uv run fg @appArgs
    }
    exit $LASTEXITCODE
}

if (-not $Console -and -not $DebugMode -and (Test-Path -LiteralPath $venvPyw)) {
    $quotedArgs = @('-m', 'fieldguardian') + $appArgs
    Start-Process -FilePath $venvPyw -ArgumentList $quotedArgs -WorkingDirectory $projectDirectory
    exit 0
}

if (Test-Path -LiteralPath $venvPy) {
    & $venvPy -m fieldguardian @appArgs
    exit $LASTEXITCODE
}

uv run fg @appArgs
exit $LASTEXITCODE
