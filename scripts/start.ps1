#Requires -Version 5.1
# Start ProspectAI on http://127.0.0.1:8765 (extra arguments go to `prospectai serve`).
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Cli = Join-Path $Root "backend\.venv\Scripts\prospectai.exe"
if (-not (Test-Path $Cli)) {
    Write-Host "ProspectAI is not set up yet. Run .\scripts\setup.ps1 first." -ForegroundColor Red
    exit 1
}
if (-not (Test-Path (Join-Path $Root "frontend\dist\index.html"))) {
    Write-Host "The UI is not built. Run .\scripts\setup.ps1 again." -ForegroundColor Yellow
}
& $Cli serve @args
