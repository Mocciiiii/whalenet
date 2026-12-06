@echo off
chcp 65001 >nul
title 鲸网 · 下载核心对话模型
echo.
echo   ============================================
echo      鲸网 WhaleNet - 核心对话模型下载
echo   ============================================
echo.
echo   下载 Qwen3-1.7B-Q8_0.gguf（约 1.8 GB），用于「对话」功能。
echo   识图/生图模型请另行下载（见官网文档）。
echo.
echo   来源：hf-mirror 镜像（Qwen 官方，Apache-2.0）
echo   中断后重新运行本脚本可续传。
echo.

set "DEST=%~dp0local_vision_model\models"
if not exist "%DEST%" mkdir "%DEST%"
set "OUT=%DEST%\Qwen3-1.7B-Q8_0.gguf"
set "URL=https://hf-mirror.com/Qwen/Qwen3-1.7B-GGUF/resolve/main/Qwen3-1.7B-Q8_0.gguf"

where curl >nul 2>&1
if errorlevel 1 (
  echo   [错误] 找不到 curl.exe。请用浏览器手动下载：
  echo   %URL%
  echo   放到：%OUT%
  pause
  exit /b 1
)

echo   保存到：%OUT%
echo.
echo   开始下载（可能要几分钟，请保持网络畅通）...
echo.

curl.exe -L --fail --retry 5 --retry-delay 2 -C - -o "%OUT%" "%URL%"

echo.
if exist "%OUT%" (
  for %%F in ("%OUT%") do echo   [OK] 模型已就位，大小 %%~zF 字节。
) else (
  echo   [失败] 下载未完成，请检查网络后重试。
)
echo.
echo   也可以手动下载上面的网址，把文件放到 models 目录。
echo.
pause
