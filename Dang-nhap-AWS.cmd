@echo off
setlocal
set "AWS_DEFAULT_REGION=ap-southeast-2"
set "HLS_CLI_PY=%LOCALAPPDATA%\Nhom9-HLS\cli312\Scripts\python.exe"
if exist "%HLS_CLI_PY%" (
    "%HLS_CLI_PY%" -m awscli login --region ap-southeast-2
) else (
    aws login --region ap-southeast-2
)
if errorlevel 1 pause
