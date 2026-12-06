#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""常驻启动识图服务（127.0.0.1:8080），引擎由 engine.py 自动探测。"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import engine as _engine  # noqa: E402
from one_click_chat import start_server  # noqa: E402

if __name__ == "__main__":
    print(_engine.describe(), flush=True)
    print("正在启动识图服务（端口 8080）……", flush=True)
    try:
        start_server("vision")
        print("识图服务已就绪，按 Ctrl+C 停止。", flush=True)
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        print("\n已停止。")
