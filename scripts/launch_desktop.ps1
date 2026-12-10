param([switch]$Check, [switch]$NoBrowser)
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
$lastFailure = ''
foreach ($candidate in $candidates) {
    $executable = $candidate.File
    $prefixArguments = $candidate.Prefix
    try {
        & $executable @prefixArguments -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>$null
        if ($LASTEXITCODE -ne 0) { continue }
        $preflightText = & $executable @prefixArguments (Join-Path $PSScriptRoot 'desktop_launcher.py') --check
        if ($LASTEXITCODE -ne 0) {
            $lastFailure = $preflightText -join [Environment]::NewLine
            continue
        }
    } catch { continue }
    try {
        $launcherArguments = @((Join-Path $PSScriptRoot 'desktop_launcher.py'))
        if ($Check) { $launcherArguments += '--check' }
        if ($NoBrowser) { $launcherArguments += '--no-browser' }
        & $executable @prefixArguments @launcherArguments
        exit $LASTEXITCODE
    } catch {
        Write-Host $_.Exception.Message
        exit 1
    }
}
Write-Host 'Python was not found. Install Python 3.12, then follow README.md to install dependencies.'
if ($lastFailure) {
    Write-Host 'Python was found, but project dependencies or model files are missing:'
    Write-Host $lastFailure
}
Write-Host 'See docs/local-run.md for the setup steps.'
exit 1
