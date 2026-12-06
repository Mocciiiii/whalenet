#!/usr/bin/env python3
"""在桌面创建「鲸巢」快捷方式（带图标）。"""
import os
from pathlib import Path

import win32com.client

HERE = Path(__file__).resolve().parent
EXE = HERE / "dist" / "鲸网-win32-x64" / "鲸网.exe"
ICON = HERE / "icon.ico"
DESKTOP = Path(os.environ.get("USERPROFILE", "")) / "Desktop"
LNK = DESKTOP / "鲸网.lnk"

if not EXE.is_file():
    raise SystemExit(f"找不到程序：{EXE}")
if not ICON.is_file():
    raise SystemExit(f"找不到图标：{ICON}")

shell = win32com.client.Dispatch("WScript.Shell")
shortcut = shell.CreateShortCut(str(LNK))
shortcut.TargetPath = str(EXE)
shortcut.WorkingDirectory = str(EXE.parent)
shortcut.IconLocation = str(ICON) + ",0"
shortcut.Description = "鲸网 · 本地 AI 工作台"
shortcut.save()
print("created", LNK)
