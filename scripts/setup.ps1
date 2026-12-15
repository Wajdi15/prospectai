#Requires -Version 5.1
# ProspectAI setup for Windows: Python venv, dependencies, UI build, private data folders.
# Usage: .\scripts\setup.ps1 [-Dev]
param([switch]$Dev)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Backend = Join-Path $Root "backend"
$Frontend = Join-Path $Root "frontend"
$Venv = Join-Path $Backend ".venv"

function Step($message) { Write-Host "`n==> $message" -ForegroundColor Cyan }
function Fail($message) { Write-Host "ERROR: $message" -ForegroundColor Red; exit 1 }

Step "Checking Python 3.11+"
$Python = $null
foreach ($candidate in @(@("py", "-3"), @("python"))) {
    $exe = $candidate[0]
    if (Get-Command $exe -ErrorAction SilentlyContinue) {
        $extra = @($candidate | Select-Object -Skip 1)
        & $exe @extra -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" 2>$null
        if ($LASTEXITCODE -eq 0) { $Python = $candidate; break }
    }
}
if (-not $Python) { Fail "Python 3.11 or newer is required: https://www.python.org/downloads/" }

Step "Checking Node.js 20+"
if (-not (Get-Command node -ErrorAction SilentlyContinue)) { Fail "Node.js 20+ is required: https://nodejs.org/" }
$nodeMajor = [int]((node --version).TrimStart("v").Split(".")[0])
if ($nodeMajor -lt 20) { Fail "Node.js 20+ is required (found $(node --version))." }

Step "Creating the Python virtual environment (backend\.venv)"
if (-not (Test-Path (Join-Path $Venv "Scripts\python.exe"))) {
    $extra = @($Python | Select-Object -Skip 1)
    & $Python[0] @extra -m venv $Venv
    if ($LASTEXITCODE -ne 0) { Fail "Could not create the virtual environment." }
}
$VenvPython = Join-Path $Venv "Scripts\python.exe"

Step "Installing backend dependencies"
& $VenvPython -m pip install --quiet --upgrade pip
$target = if ($Dev) { "$Backend[dev]" } else { $Backend }
& $VenvPython -m pip install --quiet -e $target
if ($LASTEXITCODE -ne 0) { Fail "pip install failed." }

Step "Installing frontend dependencies and building the UI"
Push-Location $Frontend
try {
    npm ci --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { Fail "npm ci failed." }
    npm run build
    if ($LASTEXITCODE -ne 0) { Fail "Frontend build failed." }
} finally { Pop-Location }

Step "Creating private data folders (outside this repository)"
$Cli = Join-Path $Venv "Scripts\prospectai.exe"
& $Cli init
if ($LASTEXITCODE -ne 0) { Fail "Initialization failed." }
& $Cli paths

Write-Host "`nSetup complete. Start ProspectAI with: .\scripts\start.ps1" -ForegroundColor Green
