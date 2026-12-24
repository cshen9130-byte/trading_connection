@echo off
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0服务器一键配置远程桌面.ps1"
echo.
pause