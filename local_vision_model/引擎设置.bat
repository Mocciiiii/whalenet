@echo off
chcp 65001 >nul
cd /d "%~dp0"
py -3.12 "%~dp0engine_setup.py"
echo.
pause
