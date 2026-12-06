@echo off
chcp 65001 >nul
set "ELECTRON_RUN_AS_NODE="
start "" "%~dp0desktop\dist\WhaleNest-win32-x64\WhaleNest.exe"
