@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" gui.py --laser65
if errorlevel 1 pause
