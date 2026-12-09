@echo off
cd /d "%~dp0"
setlocal
set "HLS_PY=python"
if exist "%LOCALAPPDATA%\Nhom9-HLS\dashboard-venv\Scripts\python.exe" set "HLS_PY=%LOCALAPPDATA%\Nhom9-HLS\dashboard-venv\Scripts\python.exe"
"%HLS_PY%" -B scripts\dashboard.py
if errorlevel 1 pause
