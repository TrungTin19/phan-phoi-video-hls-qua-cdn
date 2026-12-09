@echo off
pushd "%~dp0" || exit /b 1
python -B -u scripts\local_cache_lab.py --study
if errorlevel 1 pause
popd
