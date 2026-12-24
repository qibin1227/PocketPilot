@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
cd /d "%~dp0"

echo ============================================================
echo   PocketPilot - 1-Click Windows Installer
echo ============================================================
echo.

where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python 3.10+ not found!
    echo Please install Python from https://www.python.org/downloads/
    echo ^(Make sure to check "Add Python to PATH" during installation.^)
    pause
    exit /b 1
)

python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)"
if errorlevel 1 (
    echo [ERROR] Python 3.10 or newer is required.
    python --version
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/4] Creating isolated virtual environment ^(.venv^)...
    python -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Failed to create virtual environment.
        pause
        exit /b 1
    )
) else (
    echo [1/4] Virtual environment already exists.
)

echo [2/4] Installing dependencies ^(this may take 1-2 minutes on first run^)...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\pip.exe" install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Dependency installation failed. Check your internet connection and retry.
    pause
    exit /b 1
)

echo [3/4] Creating Desktop shortcut ^(PocketPilot^)...
set "PYW=%~dp0.venv\Scripts\pythonw.exe"
set "SCRIPT=%~dp0run_pocketpilot.py"
set "ICO=%~dp0static\pocketpilot.ico"
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$s = (New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop') + '\PocketPilot.lnk'); ^
   $s.TargetPath = '%PYW%'; ^
   $s.Arguments = '\"%SCRIPT%\"'; ^
   $s.WorkingDirectory = '%~dp0'; ^
   if (Test-Path '%ICO%') { $s.IconLocation = '%ICO%' }; ^
   $s.Save()"

echo.
set /p AUTOSTART="Start PocketPilot automatically with Windows? (Y/N, default Y): "
if /i "%AUTOSTART%"=="" set "AUTOSTART=Y"
if /i "%AUTOSTART%"=="Y" (
    powershell -NoProfile -ExecutionPolicy Bypass -Command ^
      "$s = (New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Startup') + '\PocketPilot.lnk'); ^
       $s.TargetPath = '%PYW%'; ^
       $s.Arguments = '\"%SCRIPT%\" --no-browser'; ^
       $s.WorkingDirectory = '%~dp0'; ^
       if (Test-Path '%ICO%') { $s.IconLocation = '%ICO%' }; ^
       $s.Save()"
    echo [OK] Added to Windows Startup.
)

echo.
echo [4/4] Launching PocketPilot...
start "" "%PYW%" "%SCRIPT%"

echo.
echo ============================================================
echo   Done! PocketPilot is running in your system tray.
echo   A QR Code pairing page will open in your browser shortly.
echo ============================================================
pause
