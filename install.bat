@echo off
REM ===================================================
REM   First-time setup of Cheat Clip PRO (Windows)
REM   Checks the tools, creates venv\, installs Python and Node packages.
REM   System tools (Python, Node, ffmpeg) are only checked, never installed.
REM ===================================================
setlocal EnableDelayedExpansion
cd /d "%~dp0"

echo ===================================================
echo   Installing Cheat Clip PRO
echo ===================================================

set MISSING=0
set PY=

REM Python 3.10-3.12 (PyTorch / OpenCV / Whisper do not support 3.13+ yet)
for %%V in (3.11 3.12 3.10) do (
    if not defined PY (
        py -%%V -c "import sys" >nul 2>&1 && set "PY=py -%%V"
    )
)
if not defined PY (
    for /f "tokens=2" %%A in ('python --version 2^>nul') do (
        echo %%A | findstr /r "^3\.1[012]\." >nul && set "PY=python"
    )
)
if not defined PY if not exist "venv\Scripts\python.exe" (
    echo [MISSING] Python 3.10, 3.11 or 3.12 - https://www.python.org/downloads/release/python-3119/
    set MISSING=1
)

where node >nul 2>&1 || (echo [MISSING] Node.js 18+ - https://nodejs.org/ & set MISSING=1)
where npm >nul 2>&1 || (echo [MISSING] npm - comes with Node.js & set MISSING=1)
where ffmpeg >nul 2>&1 || (echo [MISSING] ffmpeg - winget install Gyan.FFmpeg & set MISSING=1)

if "%MISSING%"=="1" (
    echo.
    echo Install the missing tools above, reopen this window, then run install.bat again.
    pause
    exit /b 1
)

if not exist "venv\Scripts\python.exe" (
    echo.
    echo [1/3] Creating venv\ with %PY%...
    %PY% -m venv venv || goto :fail
) else (
    echo.
    echo [1/3] venv\ already exists, reusing it.
)

set REQ=backend\requirements.txt
if not exist "%REQ%" set REQ=requirements.txt
echo.
echo [2/3] Installing Python packages (this can take a while the first time)...
venv\Scripts\python.exe -m pip install --upgrade pip || goto :fail
venv\Scripts\python.exe -m pip install -r "%REQ%" || goto :fail

echo.
echo [3/3] Installing Node packages...
call npm install || goto :fail

echo.
echo ===================================================
echo   Done. Start the app with start.bat
echo   (frontend http://localhost:27888, backend :27889)
echo ===================================================
pause
exit /b 0

:fail
echo.
echo [ERROR] Installation failed. See the messages above.
pause
exit /b 1
