@echo off
chcp 65001 >nul
set "ELECTRON_RUN_AS_NODE="
start "" "%~dp0desktop\dist\鲸网-win32-x64\鲸网.exe"
