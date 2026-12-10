$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$taskRuntime = Join-Path $PSScriptRoot 'runtime'
if (-not (Test-Path -LiteralPath (Join-Path $taskRuntime 'processes.json'))) {
    Write-Host 'No FarmGuard launcher record. Stop the original terminal with Ctrl+C.'
    exit
}
# The owning supervisor receives this request and closes only its child processes.
New-Item -ItemType File -Path (Join-Path $taskRuntime 'stop.request') -Force | Out-Null
Write-Host 'Stop requested. The FarmGuard supervisor will close its own services.'
