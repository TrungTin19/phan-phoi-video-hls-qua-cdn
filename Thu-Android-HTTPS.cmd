@echo off
setlocal
pushd "%~dp0" || exit /b 1
ipconfig
set /p "LAB_IP=Nhap dia chi IPv4 cua Wi-Fi hoac Ethernet dang dung cung mang voi Android: "
python -B -u scripts\android_https_lab.py "%LAB_IP%"
if errorlevel 1 pause
popd
