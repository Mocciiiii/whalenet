#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""交互式引擎设置：点菜单选 CPU / Vulkan / NPU，写入 engine.json，对所有外层入口生效。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import engine  # noqa: E402

CONFIG = ROOT / "engine.json"

OPTIONS = [
    ("auto", "自动择优（推荐）—— 有显卡走 Vulkan，没有就 CPU"),
    ("gpu", "Vulkan 显卡模式 —— 强制用核显/独显加速"),
    ("cpu", "纯 CPU 模式 —— 兼容所有机器"),
    ("npu", "请求 NPU —— 不支持的机型会自动回退 CPU"),
]


def read_cfg() -> dict:
    cfg = {"prefer": "auto", "gpu_layers": 40, "threads": 4, "ctx": 2048}
    if CONFIG.is_file():
        try:
            cfg.update(json.loads(CONFIG.read_text(encoding="utf-8")))
        except Exception:
            pass
    return cfg


def write_cfg(cfg: dict) -> None:
    out = {k: cfg[k] for k in ("prefer", "gpu_layers", "threads", "ctx") if k in cfg}
    out["_说明"] = "prefer: auto=自动择优 / gpu=强制核显独显 / cpu=强制CPU / npu=请求NPU(不支持则回退CPU)。gpu_layers: 卸载到GPU的层数，0=不用GPU。改完重启脚本生效。"
    CONFIG.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    info = engine.detect()
    print("=" * 56)
    print("  鲸网 · 推理引擎设置")
    print("=" * 56)
    print(engine.describe())
    print("-" * 56)
    print("硬件探测：")
    print(f"  CPU   {info['cpu']}  ({info['threads']} 线程)")
    print(f"  GPU   {'; '.join(info['gpus']) if info['gpus'] else '未发现 Vulkan 设备'}")
    print(f"  NPU   {info['npu']['name'] or '无'} —— {info['npu']['reason']}")
    print("-" * 56)

    cfg = read_cfg()
    while True:
        print("\n请选择推理模式：")
        for i, (key, label) in enumerate(OPTIONS, 1):
            mark = " <== 当前" if key == cfg.get("prefer") else ""
            print(f"  {i}. {label.split(chr(10))[0]}{mark}")
        print("  5. GPU 卸载层数（当前 {})".format(cfg.get("gpu_layers", 40)))
        print("  0. 退出")
        try:
            choice = input("\n输入选项 [0-5]：").strip()
        except EOFError:
            return 0
        if choice == "0":
            return 0
        if choice in ("1", "2", "3", "4"):
            key = OPTIONS[int(choice) - 1][0]
            cfg["prefer"] = key
            write_cfg(cfg)
            print(f"\n已切换为：{key.upper()}（下次启动脚本生效）")
            continue
        if choice == "5":
            raw = input(f"  卸载层数 0-80（0=不用GPU，当前 {cfg.get('gpu_layers', 40)}）：").strip()
            try:
                n = int(raw)
                if 0 <= n <= 80:
                    cfg["gpu_layers"] = n
                    write_cfg(cfg)
                    print(f"\n已设为：{n} 层")
                else:
                    print("  请输入 0-80 之间的数字")
            except ValueError:
                print("  请输入数字")
            continue
        print("  无效选项，请重输")


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\n已退出")
