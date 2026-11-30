@echo off
cd /d "%~dp0"
title snap-answer-pilot Quick Start
echo ================================================
echo  snap-answer-pilot - Quick Start
echo ================================================

rem --- 1. virtual environment ---
if not exist ".venv\Scripts\python.exe" (
  echo [1/3] Creating virtual environment...
  py -3.11 -m venv .venv >nul 2>nul
  if not exist ".venv\Scripts\python.exe" python -m venv .venv
  if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Cannot create virtual environment. Please install Python 3.11 first.
    pause
    exit /b 1
  )
) else (
  echo [1/3] Virtual environment found.
)

rem --- 2. dependencies ---
echo [2/3] Installing dependencies ^(first run may take a few minutes^)...
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
  echo [ERROR] pip install failed. Check your network or Python version.
  pause
  exit /b 1
)

rem --- 3. debug Chrome + config page ---
echo [3/3] Starting services...
set "CHROME="
if exist "%ProgramFiles%\Google\Chrome\Application\chrome.exe" set "CHROME=%ProgramFiles%\Google\Chrome\Application\chrome.exe"
if not defined CHROME if exist "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" set "CHROME=%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"
if not defined CHROME if exist "%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe" set "CHROME=%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"
if defined CHROME (
  if not exist "chrome-profile" mkdir "chrome-profile"
  start "" "%CHROME%" --remote-debugging-port=9222 --user-data-dir="%~dp0chrome-profile" --no-first-run --no-default-browser-check about:blank
  echo       Debug Chrome started ^(CDP port 9222^).
) else (
  echo       Chrome not found. You can still open it from the config page.
)

start "snap-answer-pilot server" ".venv\Scripts\python.exe" app.py
timeout /t 2 >nul
start "" http://127.0.0.1:5000

echo.
echo Done. Config page: http://127.0.0.1:5000
echo Next: log in to your AI site in the debug Chrome, select regions, then click Start.
echo Close the "snap-answer-pilot server" window to stop.
pause >nul
