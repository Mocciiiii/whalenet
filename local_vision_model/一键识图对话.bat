@echo off
chcp 65001 >nul
cd /d "%~dp0"
py -3.12 "%~dp0engine.py" --brief
echo.
python "%~dp0one_click_chat.py"
echo.
pause
