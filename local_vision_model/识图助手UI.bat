@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem 图形界面无控制台，引擎配置走「引擎设置.bat」；当前模式见 local_vision_model\engine.json
set "PYW=%LOCALAPPDATA%\Programs\Python\Python312\pythonw.exe"
if exist "%PYW%" (
    start "" "%PYW%" "%~dp0ui_chat.py"
) else (
    start "" py -3.12 "%~dp0ui_chat.py"
)
