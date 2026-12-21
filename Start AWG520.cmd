@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Please follow the Python setup instructions in README.md
  pause
  exit /b 1
)
".venv\Scripts\python.exe" gui.py
if errorlevel 1 pause
