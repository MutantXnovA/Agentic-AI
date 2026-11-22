@echo off
title ReconX - Financial Reconciliation Platform
echo ======================================================================
echo           ReconX - Enterprise Financial Reconciliation Platform
echo ======================================================================
echo.

:: Check if Python is installed
where python >nul 2>&1
if %ERRORLEVEL% neq 0 (
    echo [ERROR] Python was not found in your system PATH.
    echo Please install Python 3.10+ and ensure "Add Python to PATH" is checked.
    echo.
    pause
    exit /b 1
)

:: Move to backend directory
cd /d "%~dp0backend"

:: Check if ReconX backend server is already running on port 5000
echo [*] Checking ReconX Backend status...
netstat -ano | findstr 127.0.0.1:5000 >nul 2>&1
if %ERRORLEVEL% neq 0 (
    echo [*] Starting ReconX backend server on http://127.0.0.1:5000 ...
    start "ReconX Backend Service" cmd /k "python app.py"
    timeout /t 3 /nobreak >nul
) else (
    echo [*] ReconX server is already running on http://127.0.0.1:5000.
)

:: Launch browser directly to ReconX
echo [*] Opening ReconX in your default web browser...
start http://127.0.0.1:5000

echo.
echo ======================================================================
echo ReconX is active!
echo Platform URL: http://127.0.0.1:5000
echo Role: Super Administrator (Alex Morgan)
echo.
echo Note: Keep the backend console window open while using the platform.
echo ======================================================================
echo.
timeout /t 5 >nul
