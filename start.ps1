$ErrorActionPreference = "Stop"
$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $RootDir

Write-Host "==================================================" -ForegroundColor Cyan
Write-Host "  JARVIS Foundation - Windows PowerShell Startup" -ForegroundColor Cyan
Write-Host "==================================================" -ForegroundColor Cyan

if (-not (Test-Path ".env")) {
    Write-Host "[Setup] Creating .env from .env.example..." -ForegroundColor Yellow
    Copy-Item ".env.example" ".env"
}

$PythonExe = Join-Path $RootDir ".venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
    Write-Host "[Setup] Creating Python virtual environment..." -ForegroundColor Yellow
    python -m venv .venv
    Write-Host "[Setup] Installing Python dependencies..." -ForegroundColor Yellow
    & $PythonExe -m pip install -r requirements.txt
}

if (-not (Test-Path "node_modules")) {
    Write-Host "[Setup] Installing Node.js dependencies..." -ForegroundColor Yellow
    & npm.cmd install
}

Write-Host "[Start] Starting FastAPI backend on http://127.0.0.1:8000 ..." -ForegroundColor Green
$BackendProc = Start-Process -FilePath $PythonExe -ArgumentList (Join-Path $RootDir "backend\run.py") -WorkingDirectory $RootDir -PassThru -NoNewWindow

try {
    Write-Host "[Start] Starting Vite frontend on http://127.0.0.1:5173 ..." -ForegroundColor Green
    Write-Host "Press Ctrl+C to stop both services." -ForegroundColor DarkGray
    & npm.cmd --workspace=frontend run dev
}
finally {
    if ($BackendProc -and -not $BackendProc.HasExited) {
        Write-Host "`n[Stop] Stopping JARVIS backend (PID $($BackendProc.Id))..." -ForegroundColor Yellow
        Stop-Process -Id $BackendProc.Id -Force -ErrorAction SilentlyContinue
    }
}
