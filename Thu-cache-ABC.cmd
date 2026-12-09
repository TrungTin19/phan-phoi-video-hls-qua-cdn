@echo off
pushd "%~dp0" || exit /b 1
python -u scripts\local_cache_lab.py
if errorlevel 1 pause
popd
