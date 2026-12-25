@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
cd /d "%~dp0"

echo ============================================================
echo   PocketPilot v2.1 - Modular Windows Installer
echo ============================================================
echo.

where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python 3.10+ not found!
    echo Please install Python from https://www.python.org/downloads/
    echo ^(Remember to check "Add Python to PATH" during installation.^)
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

echo Choose which modules you want to install ^(you can toggle or add more anytime in PC Hub^):
echo.
echo   [1] Lite     - Clipboard + Auto SMS/Email OTP + Send to PC ^(AirDrop/Handoff^) ONLY ^(~35 MB, fast^)
echo   [2] Standard - Lite + Phone Remote, Trackpad, Live Screen ^& Files/PDF ^(~70 MB^)
echo   [3] Full     - Everything + Local AI ^(Ollama^), Offline Voice ^& Telegram ^(~320 MB^)
echo   [4] Custom   - Pick each module one by one ^(Y/N^)
echo.
set "PRESET="
set /p PRESET="Select [1-4] (default 2): "
if "%PRESET%"=="" set "PRESET=2"

set "MOD_CLIP=1"
set "MOD_OTP=1"
set "MOD_AIRDROP=1"
set "MOD_REMOTE=0"
set "MOD_FILES=0"
set "MOD_AI=0"

if "%PRESET%"=="1" (
    echo -^> Selected: Lite ^(Clipboard + Auto OTP + Send to PC^)
) else if "%PRESET%"=="2" (
    set "MOD_REMOTE=1"
    set "MOD_FILES=1"
    echo -^> Selected: Standard ^(Lite + Remote + Files/PDF^)
) else if "%PRESET%"=="3" (
    set "MOD_REMOTE=1"
    set "MOD_FILES=1"
    set "MOD_AI=1"
    echo -^> Selected: Full ^(All modules^)
) else (
    echo.
    set /p C1="Enable Universal Clipboard (Copy From PC / Paste To PC)? [Y/n]: "
    if /i "!C1!"=="n" set "MOD_CLIP=0"
    set /p C2="Enable Auto SMS/Email OTP to PC Ctrl+V? [Y/n]: "
    if /i "!C2!"=="n" set "MOD_OTP=0"
    set /p C3="Enable Send to PC (AirDrop + Open Link on PC)? [Y/n]: "
    if /i "!C3!"=="n" set "MOD_AIRDROP=0"
    set /p C4="Install Phone Remote, Trackpad & Live Screen (+15 MB)? [Y/n]: "
    if /i not "!C4!"=="n" set "MOD_REMOTE=1"
    set /p C5="Install PC File Search & Offline PDF Tools (+20 MB)? [Y/n]: "
    if /i not "!C5!"=="n" set "MOD_FILES=1"
    set /p C6="Install Local AI, Telegram Bot & Offline Whisper Voice (+250 MB)? [y/N]: "
    if /i "!C6!"=="y" set "MOD_AI=1"
)

echo.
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

echo [2/4] Installing selected module dependencies...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\pip.exe" install -r requirements\core.txt
if errorlevel 1 (
    echo [ERROR] Failed to install core dependencies. Check your internet connection and retry.
    pause
    exit /b 1
)

if "!MOD_REMOTE!"=="1" (
    echo     + Installing Remote ^& Screen module...
    ".venv\Scripts\pip.exe" install -r requirements\remote.txt
    if errorlevel 1 echo [WARN] Remote module install had an error. You can retry later in PC Hub.
)
if "!MOD_FILES!"=="1" (
    echo     + Installing Files ^& PDF module...
    ".venv\Scripts\pip.exe" install -r requirements\files.txt
    if errorlevel 1 echo [WARN] Files module install had an error. You can retry later in PC Hub.
)
if "!MOD_AI!"=="1" (
    echo     + Installing AI, Voice ^& Telegram module...
    ".venv\Scripts\pip.exe" install -r requirements\ai.txt
    if errorlevel 1 echo [WARN] AI module install had an error. You can retry later in PC Hub.
)

rem Persist chosen module switches cleanly (preserving any existing PIN/tokens/settings)
".venv\Scripts\python.exe" -c "from app.config import load_config, save_config; cfg = load_config(); cfg['modules'] = {'clipboard': bool(!MOD_CLIP!), 'otp': bool(!MOD_OTP!), 'airdrop': bool(!MOD_AIRDROP!), 'remote': bool(!MOD_REMOTE!), 'files': bool(!MOD_FILES!), 'ai': bool(!MOD_AI!)}; save_config(cfg); print('[OK] Saved module settings:', cfg['modules'])"
if errorlevel 1 (
    echo [ERROR] Failed to initialize PocketPilot config.
    pause
    exit /b 1
)

echo [3/4] Creating Desktop shortcut ^(PocketPilot^)...
set "PP_DIR=%~dp0"
set "PP_PYW=%~dp0.venv\Scripts\pythonw.exe"
set "PP_SCRIPT=%~dp0run_pocketpilot.py"
set "PP_ICO=%~dp0static\pocketpilot.ico"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws = New-Object -ComObject WScript.Shell; $s = $ws.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'PocketPilot.lnk')); $s.TargetPath = $env:PP_PYW; $s.Arguments = [char]34 + $env:PP_SCRIPT + [char]34; $s.WorkingDirectory = $env:PP_DIR; if (Test-Path -LiteralPath $env:PP_ICO) { $s.IconLocation = $env:PP_ICO }; $s.Save()"
if errorlevel 1 (
    echo [WARN] Could not create Desktop shortcut. You can still run .venv\Scripts\pythonw.exe run_pocketpilot.py.
)

echo.
set "AUTOSTART="
set /p AUTOSTART="Start PocketPilot automatically with Windows? (Y/N, default Y): "
if /i "%AUTOSTART%"=="" set "AUTOSTART=Y"
if /i "%AUTOSTART%"=="Y" (
    powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws = New-Object -ComObject WScript.Shell; $s = $ws.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Startup')) 'PocketPilot.lnk')); $s.TargetPath = $env:PP_PYW; $s.Arguments = [char]34 + $env:PP_SCRIPT + [char]34 + ' --no-browser'; $s.WorkingDirectory = $env:PP_DIR; if (Test-Path -LiteralPath $env:PP_ICO) { $s.IconLocation = $env:PP_ICO }; $s.Save()"
    if errorlevel 1 (
        echo [WARN] Could not add to Windows Startup.
    ) else (
        echo [OK] Added to Windows Startup.
    )
)

echo.
echo [4/4] Launching PocketPilot...
start "" "%PP_PYW%" "%PP_SCRIPT%"

echo.
echo ============================================================
echo   Done. PocketPilot is running in your system tray.
echo   Manage or install extra modules anytime in the PC Hub.
echo ============================================================
pause
