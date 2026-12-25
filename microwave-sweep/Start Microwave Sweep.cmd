@echo off
setlocal
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=..\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=..\..\.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo Please follow the Python setup steps in README.md first.
  pause
  exit /b 1
)
"%PY%" sweep_gui.py
if errorlevel 1 pause
