@echo off
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0本地一键配置远程桌面.ps1"
echo.
pause