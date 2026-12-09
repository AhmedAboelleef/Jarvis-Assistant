@echo off
setlocal EnableExtensions
cd /d "%~dp0"

echo ==================================================
echo   JARVIS Foundation - Windows Startup
echo ==================================================

if not exist ".env" (
    echo [Setup] Creating .env from .env.example...
    copy /Y ".env.example" ".env" >nul
)

if not exist ".venv\Scripts\python.exe" (
    echo [Setup] Creating Python virtual environment...
    python -m venv .venv
    if errorlevel 1 (
        echo [Error] Failed to create Python virtual environment. Ensure Python is installed and on PATH.
        exit /b 1
    )
    echo [Setup] Installing Python dependencies...
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [Error] Failed to install Python dependencies.
        exit /b 1
    )
)

if not exist "node_modules" (
    echo [Setup] Installing Node.js dependencies...
    call npm.cmd install
    if errorlevel 1 (
        echo [Error] Failed to install Node.js dependencies.
        exit /b 1
    )
)

echo [Start] Launching JARVIS Backend (FastAPI)...
start "JARVIS Backend" cmd /k ""%~dp0.venv\Scripts\python.exe" "%~dp0backend\run.py""

echo [Start] Launching JARVIS Frontend (Vite)...
start "JARVIS Frontend" cmd /k "cd /d "%~dp0" && npm.cmd --workspace=frontend run dev"

echo.
echo Services launched in separate windows:
echo   Backend API : http://127.0.0.1:8000
echo   Health Check: http://127.0.0.1:8000/api/v1/health
echo   Frontend UI : http://127.0.0.1:5173
echo.
endlocal
