@echo off
cd /d "%~dp0"

rem ---- find a working Python (prefer one with packages already installed)
set "PY="
set "CODEX_PY=%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
if exist "%CODEX_PY%" (
  "%CODEX_PY%" -c "import yt_dlp, faster_whisper, numpy" >nul 2>nul && set "PY=%CODEX_PY%"
)
if "%PY%"=="" (
  for /f "delims=" %%I in ('python -c "import sys; print(sys.executable)" 2^>nul') do set "PY=%%I"
)
if "%PY%"=="" (
  for /f "delims=" %%I in ('py -3 -c "import sys; print(sys.executable)" 2^>nul') do set "PY=%%I"
)
if "%PY%"=="" (
  echo Python was not found. Install it from https://www.python.org/downloads/
  echo and tick "Add python.exe to PATH" on the first screen. Then run this file again.
  pause
  exit /b 1
)

where ffmpeg >nul 2>nul
if errorlevel 1 (
  echo ffmpeg is not installed. Run this once in Command Prompt:  winget install Gyan.FFmpeg
  echo Then close everything and double-click run.bat again.
  pause
  exit /b 1
)

"%PY%" -c "import yt_dlp, faster_whisper, numpy" >nul 2>nul || "%PY%" -m pip install -r requirements.txt
"%PY%" app.py
pause
