@echo off
rem Double-click to start Clipmill on Windows.
cd /d "%~dp0"
where python >nul 2>nul || (echo Python is missing. Install Python 3.10+ from https://www.python.org/downloads/ and tick "Add python.exe to PATH". & pause & exit /b 1)
where ffmpeg >nul 2>nul || (echo ffmpeg is missing. In PowerShell run: winget install Gyan.FFmpeg   then open this again. & pause & exit /b 1)
if not exist .venv\Scripts\python.exe (python -m venv .venv || (echo Could not create a Python environment. & pause & exit /b 1))
if not exist .venv\.installed (
  echo Installing Clipmill, the first run takes a few minutes...
  .venv\Scripts\python.exe -m pip install --upgrade pip -q
  .venv\Scripts\python.exe -m pip install -r requirements.txt -q || (echo Install failed. & pause & exit /b 1)
  echo ok> .venv\.installed
)
.venv\Scripts\python.exe run.py
pause
