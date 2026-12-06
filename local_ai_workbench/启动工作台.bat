@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PYW=%LOCALAPPDATA%\Programs\Python\Python312\pythonw.exe"
if exist "%PYW%" (
    start "" "%PYW%" "%~dp0server.py"
) else (
    start "" py -3.12 "%~dp0server.py"
)
timeout /t 2 >nul
start "" http://127.0.0.1:8765
