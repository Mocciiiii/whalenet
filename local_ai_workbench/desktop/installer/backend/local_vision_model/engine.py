#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""统一推理引擎选择层：CPU / GPU(Vulkan) / NPU 一次探测，自动择优。

外层脚本（one_click_chat.py、ui_chat.py、vision_chat.py、各 bat）共用这里。
只访问本机硬件信息，不联网、不外发。
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CPU_EXE = ROOT / "bin" / "llama-server.exe"
VULKAN_EXE = ROOT / "bin-vulkan" / "llama-server.exe"

# 用户可在环境变量覆盖；也可在 engine.json 里写 {"prefer": "gpu", "gpu_layers": 40}
CONFIG_FILE = ROOT / "engine.json"

# Ryzen AI NPU 跑 LLM 的硬件门槛（AMD 官方：仅 Ryzen AI 300 / Strix / Krackan 支持
# NPU-only 与 Hybrid；7000/8000 系 Phoenix/Hawk Point 不支持）
NPU_CAPABLE = ("ryzen ai 300", "ryzen ai 9 hx 370", "ryzen ai 9 365", "strix", "krackan")


def _run(exe: Path, args: list[str], timeout: int = 15) -> str:
    try:
        r = subprocess.run(
            [str(exe), *args], capture_output=True, text=True, timeout=timeout,
            cwd=str(exe.parent), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return (r.stdout or "") + (r.stderr or "")
    except Exception:
        return ""


def _cpu_name() -> str:
    if sys.platform == "win32":
        try:
            import ctypes
            key = ctypes.windll.kernel32
            # 通过注册表读 CPU 名（不依赖第三方库）
            import winreg
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
            ) as k:
                return str(winreg.QueryValueEx(k, "ProcessorNameString")[0]).strip()
        except Exception:
            pass
    return os.environ.get("PROCESSOR_IDENTIFIER", "未知 CPU")


def _npu_info() -> dict:
    """探测 NPU 设备；给出是否能用于 LLM 的判定。"""
    cpu = _cpu_name()
    low = cpu.lower()
    capable = any(k in low for k in NPU_CAPABLE)
    present = False
    name = ""
    if sys.platform == "win32":
        try:
            import winreg
            # 枚举 PCI 设备实例 ID；AMD XDNA NPU 是 VEN_1022&DEV_1502。
            # 比猜设备类 GUID 可靠，且纯标准库、不依赖 WMI。
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"SYSTEM\CurrentControlSet\Enum\PCI",
            ) as k:
                i = 0
                while True:
                    try:
                        vendor_dev = winreg.EnumKey(k, i)
                        i += 1
                    except OSError:
                        break
                    is_xdna = "DEV_1502" in vendor_dev.upper() or "VEN_1022&DEV_1502" in vendor_dev.upper()
                    if not is_xdna:
                        # 也看设备描述
                        try:
                            with winreg.OpenKey(k, vendor_dev) as dk:
                                j = 0
                                while True:
                                    try:
                                        inst = winreg.EnumKey(dk, j)
                                        j += 1
                                    except OSError:
                                        break
                                    try:
                                        with winreg.OpenKey(dk, inst) as sk:
                                            try:
                                                nm = str(winreg.QueryValueEx(sk, "DeviceDesc")[0])
                                            except OSError:
                                                nm = ""
                                        if "npu" in nm.lower() or "ai engine" in nm.lower():
                                            present = True
                                            name = nm.split(";")[-1] if ";" in nm else nm
                                            break
                                    except OSError:
                                        pass
                                if present:
                                    break
                        except OSError:
                            pass
                    else:
                        present = True
                        name = "AMD XDNA NPU (PCI VEN_1022&DEV_1502)"
                        break
        except Exception:
            pass
    if not present:
        # 回退：从系统信息里找 Ryzen AI 字样
        present = "ryzen ai" in low
        name = cpu if present else ""
    if not present:
        return {"present": False, "name": "", "llm_ok": False,
                "reason": "未检测到 NPU 设备"}
    if not capable:
        return {"present": True, "name": name or "NPU", "llm_ok": False,
                "reason": "该代 NPU 不支持 LLM（AMD 仅 Ryzen AI 300 系支持 NPU/Hybrid；7000/8000 系仅 GPU+CPU）"}
    return {"present": True, "name": name or "NPU", "llm_ok": True,
            "reason": "支持 NPU/Hybrid，需 ONNX Runtime GenAI + AMD 专用 ONNX 模型"}


def detect() -> dict:
    """返回硬件与可用后端清单。"""
    cpu = _cpu_name()
    npu = _npu_info()
    gpus: list[str] = []
    if VULKAN_EXE.is_file():
        out = _run(VULKAN_EXE, ["--list-devices"])
        for line in out.splitlines():
            m = re.match(r"\s*(Vulkan\d+):\s*(.+?)\s*\(\s*([\d.]+)\s*MiB", line.strip())
            if m:
                gpus.append(f"{m.group(1)}: {m.group(2)} ({m.group(3)} MiB)")
    return {
        "cpu": cpu,
        "threads": os.cpu_count() or 4,
        "vulkan_exe": VULKAN_EXE.is_file(),
        "cpu_exe": CPU_EXE.is_file(),
        "gpus": gpus,
        "npu": npu,
    }


def load_config() -> dict:
    cfg = {"prefer": "auto", "gpu_layers": 40, "threads": 4, "ctx": 2048}
    if CONFIG_FILE.is_file():
        try:
            import json
            cfg.update(json.loads(CONFIG_FILE.read_text(encoding="utf-8")))
        except Exception:
            pass
    if os.environ.get("WHALENET_ENGINE"):
        cfg["prefer"] = os.environ["WHALENET_ENGINE"]
    return cfg


def pick(prefer: str | None = None) -> dict:
    """按偏好选引擎，返回 {engine, exe, gpu_layers, reason}。"""
    info = detect()
    cfg = load_config()
    prefer = (prefer or cfg.get("prefer") or "auto").lower()
    gpu_layers = int(cfg.get("gpu_layers", 40) or 0)

    if prefer in ("npu", "hybrid"):
        if info["npu"]["llm_ok"]:
            return {"engine": "npu", "exe": None, "gpu_layers": 0,
                    "reason": f"NPU 可用：{info['npu']['name']}（需 OGA 模型，当前 GGUF 不走此路）"}
        return {"engine": "cpu", "exe": CPU_EXE, "gpu_layers": 0,
                "reason": f"NPU 不可用于 LLM（{info['npu']['reason']}），已回退 CPU"}

    if prefer == "cpu":
        return {"engine": "cpu", "exe": CPU_EXE, "gpu_layers": 0,
                "reason": "手动指定 CPU"}

    if prefer in ("gpu", "vulkan", "auto"):
        if info["vulkan_exe"] and info["gpus"]:
            # NPU-only 机型优先 hybrid，但当前代不支持，直接用 Vulkan 核显/独显
            note = f"GPU 可用：{info['gpus'][0]}"
            if prefer == "auto" and info["npu"]["present"] and not info["npu"]["llm_ok"]:
                note += f"；{info['npu']['name']} 不支持 LLM，已交由核显"
            return {"engine": "gpu", "exe": VULKAN_EXE, "gpu_layers": gpu_layers,
                    "reason": note}
        if prefer in ("gpu", "vulkan"):
            return {"engine": "cpu", "exe": CPU_EXE, "gpu_layers": 0,
                    "reason": "未找到 Vulkan 设备或引擎，已回退 CPU"}
        return {"engine": "cpu", "exe": CPU_EXE, "gpu_layers": 0,
                "reason": "无 GPU，使用 CPU"}

    return {"engine": "cpu", "exe": CPU_EXE, "gpu_layers": 0,
            "reason": f"未知偏好 {prefer}，使用 CPU"}


def describe() -> str:
    """人类可读的硬件报告，供脚本启动时打印。"""
    info = detect()
    sel = pick()
    lines = [
        f"CPU：{info['cpu']}（{info['threads']} 线程）",
        f"GPU：{'; '.join(info['gpus']) if info['gpus'] else '无 Vulkan 设备'}",
        f"NPU：{info['npu']['name'] or '无'} —— {info['npu']['reason']}",
        f"本次选用：{sel['engine'].upper()}（{sel['reason']}）",
    ]
    if sel["gpu_layers"]:
        lines.append(f"GPU 卸载层数：{sel['gpu_layers']}")
    return "\n".join(lines)


if __name__ == "__main__":
    if "--brief" in sys.argv:
        sel = pick()
        print(f"当前引擎：{sel['engine'].upper()}｜{sel['reason']}"
              + (f"｜-ngl {sel['gpu_layers']}" if sel["gpu_layers"] else ""))
    elif "--json" in sys.argv:
        import json
        print(json.dumps({"selection": pick(), "hardware": detect()}, ensure_ascii=False, default=str))
    else:
        print(describe())
