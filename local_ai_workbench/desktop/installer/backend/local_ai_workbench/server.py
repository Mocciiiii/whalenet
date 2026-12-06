#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
本地 AI 工作台后端（纯标准库）。
所有外部调用只指向 127.0.0.1；模型接口集中在下面常量区，替换时只改这里。
"""

from __future__ import annotations

import atexit
import json
import mimetypes
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MODEL_DIR = ROOT.parent / "local_vision_model"
sys.path.insert(0, str(MODEL_DIR))

# ---------------------------------------------------------------------------
# 模型接口位置：要换成别的本地服务，只改这里
# ---------------------------------------------------------------------------
TEXT_ENDPOINT = "http://127.0.0.1:8081/v1/chat/completions"
VISION_ENDPOINT = "http://127.0.0.1:8080/v1/chat/completions"
TEXT_HEALTH = "http://127.0.0.1:8081/health"
VISION_HEALTH = "http://127.0.0.1:8080/health"
# 更大的视觉模型 Qwen3-VL-4B（可选，识图更强）
QWEN_VL_ENDPOINT = "http://127.0.0.1:8082/v1/chat/completions"
QWEN_VL_HEALTH = "http://127.0.0.1:8082/health"
QWEN_VL_MODELS = {
    "4b": (MODEL_DIR / "models" / "Qwen3VL-4B-Instruct-Q4_K_M.gguf",
           MODEL_DIR / "models" / "mmproj-Qwen3VL-4B-Instruct-Q8_0.gguf"),
    "8b": (MODEL_DIR / "models" / "Qwen3VL-8B-Instruct-Q4_K_M.gguf",
           MODEL_DIR / "models" / "mmproj-Qwen3VL-8B-Instruct-Q8_0.gguf"),
}
QWEN_VL_CONFIG = MODEL_DIR / "vision_model.json"

# DeepSeek-R1-Distill-Qwen-7B：独立的推理模型后端（端口 8083），仅它开启 thinking
DEEPSEEK_ENDPOINT = "http://127.0.0.1:8083/v1/chat/completions"
DEEPSEEK_HEALTH = "http://127.0.0.1:8083/health"
DEEPSEEK_MODEL = MODEL_DIR / "models" / "DeepSeek-R1-Distill-Qwen-7B-Q4_K_M.gguf"
DEEPSEEK_ALIAS = "deepseek-r1-distill-qwen-7b"


def read_vision_model() -> str:
    """读取视觉大模型档位（4b / 8b）。"""
    try:
        v = str(json.loads(QWEN_VL_CONFIG.read_text(encoding="utf-8")).get("model", "4b")).lower()
        return v if v in QWEN_VL_MODELS else "4b"
    except Exception:  # noqa: BLE001
        return "4b"
LLAMA_SERVER = MODEL_DIR / "bin" / "llama-server.exe"
COMFY_BASE = "http://127.0.0.1:8188"
# CPU 生图后端（POCKET-Zimage-CPU + stable-diffusion.cpp）
CPU_IMAGE_DIR = ROOT.parent / "local_image_cpu"
SD_CLI = CPU_IMAGE_DIR / "bin" / "sd-cli.exe"
SD_DIFFUSION = CPU_IMAGE_DIR / "models" / "z_image_turbo-Q4_0-pocket.gguf"
SD_VAE = CPU_IMAGE_DIR / "models" / "ae.safetensors"
SD_LLM = MODEL_DIR / "models" / "Qwen3-4B-Q4_K_M.gguf"  # 复用已有 Qwen3-4B Q4_K_M
TEXT_MODEL_CONFIG = MODEL_DIR / "text_model.json"
WORKFLOW_FILE = MODEL_DIR / "workflow_api.json"
GENERATIONS = ROOT / "generations"
HISTORY_FILE = ROOT / "history.json"
PORT = 8765
NETWORK_CONFIG = ROOT / "network.json"


def lan_mode() -> bool:
    """是否允许局域网访问（手机同 WiFi）。默认关闭，只监听 127.0.0.1。"""
    try:
        return bool(json.loads(NETWORK_CONFIG.read_text(encoding="utf-8")).get("lan_mode", False))
    except Exception:  # noqa: BLE001
        return False


def lan_ip() -> str:
    """取本机局域网 IP，供设置页显示手机访问地址。"""
    try:
        import socket
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))  # 不真的发包，只为让系统选出口网卡
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:  # noqa: BLE001
        return ""

try:
    from one_click_chat import start_server  # noqa: E402
except Exception:  # noqa: BLE001
    start_server = None

_spawned = []
# 按端口记进程，支持热切换：{8081: proc, 8080: proc, 8082: proc}
_spawned_by_port = {}

# QQ 机器人桥接进程
QQ_BOT_CONFIG = ROOT / "qq_bot.json"
QQ_BOT_SCRIPT = ROOT / "qq_bot.py"
_qq_bot_proc = None


def read_qq_config() -> dict:
    try:
        return json.loads(QQ_BOT_CONFIG.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def write_qq_config(cfg: dict) -> None:
    QQ_BOT_CONFIG.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def qq_bot_running() -> bool:
    return _qq_bot_proc is not None and _qq_bot_proc.poll() is None


def start_qq_bot() -> str:
    """启动 QQ 机器人桥接进程，返回状态说明。"""
    global _qq_bot_proc
    if qq_bot_running():
        return "already_running"
    # 先清残留，避免多个机器人同时在线互相抢消息
    kill_stray_qq_bots()
    cfg = read_qq_config()
    if not cfg.get("appid") or not cfg.get("secret"):
        return "no_credentials"
    if not QQ_BOT_SCRIPT.is_file():
        return "script_missing"
    # 选一个装了 botpy 的解释器：随包 Python（开发版/安装版两个可能位置）优先，其次当前解释器
    candidates = [
        ROOT.parent.parent / "python" / "pythonw.exe",                # 安装版：resources/python
        ROOT / "desktop" / "installer" / "python" / "pythonw.exe",    # 开发版：desktop/installer/python
        ROOT.parent / "python" / "pythonw.exe",                       # 兼容旧布局
        Path(sys.executable),
    ]
    py = None
    for cand in candidates:
        if not cand.is_file():
            continue
        try:
            check = subprocess.run([str(cand), "-c", "import botpy"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
            if check.returncode == 0:
                py = cand
                break
        except Exception:  # noqa: BLE001
            continue
    if py is None:
        return "botpy_missing"
    # 每次启动清空日志，页面只看到本次运行的记录
    try:
        (ROOT / "qq_bot.log").write_text("", encoding="utf-8")
        (ROOT / "qq_bot_stdout.log").write_text("", encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    log = ROOT / "qq_bot_stdout.log"
    _qq_bot_proc = subprocess.Popen(
        [py, str(QQ_BOT_SCRIPT)], stdout=log.open("ab"), stderr=subprocess.STDOUT,
        cwd=str(ROOT), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return "started"


def kill_stray_qq_bots() -> int:
    """清理所有残留的 qq_bot.py 进程（重启/崩溃后可能遗留多个同时在线）。"""
    killed = 0
    try:
        # 用 PowerShell 列出命令行里含 qq_bot.py 的进程（WMIC 在新版 Windows 已移除）
        ps = (
            "Get-CimInstance Win32_Process "
            "| Where-Object { $_.Name -like 'python*' -and $_.CommandLine -like '*qq_bot.py*' } "
            "| Select-Object -ExpandProperty ProcessId"
        )
        out = subprocess.check_output(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps],
            stderr=subprocess.DEVNULL, timeout=15).decode("utf-8", errors="replace")
        for line in out.splitlines():
            pid_str = line.strip()
            if pid_str.isdigit():
                pid = int(pid_str)
                if pid != os.getpid():
                    subprocess.run(["taskkill", "/PID", str(pid), "/F"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    killed += 1
    except Exception:  # noqa: BLE001
        pass
    return killed


def stop_qq_bot() -> bool:
    global _qq_bot_proc
    if _qq_bot_proc is not None:
        try:
            _qq_bot_proc.terminate()
            _qq_bot_proc.wait(timeout=10)
        except Exception:  # noqa: BLE001
            try:
                _qq_bot_proc.kill()
            except Exception:  # noqa: BLE001
                pass
        _qq_bot_proc = None
    kill_stray_qq_bots()  # 兜底：清掉重启/崩溃遗留的进程，避免多个机器人同时在线
    return True


def normalize_text(text: str) -> str:
    """MiniCPM-V 的 GGUF 常把换行输出成字面量 \\n / \\V，这里还原成真实排版。"""
    mapping = {"n": "\n", "r": "\r", "t": "\t", "v": "\n"}

    def repl(m):
        return mapping.get(m.group(1).lower(), m.group(0))

    return re.sub(r"\\([nNrRtTvV])", repl, text or "")


def read_text_model() -> str:
    try:
        name = json.loads(TEXT_MODEL_CONFIG.read_text(encoding="utf-8")).get("model", "")
        return name or "未知"
    except Exception:  # noqa: BLE001
        return "未知"


ENGINE_CONFIG = MODEL_DIR / "engine.json"

# ---------------------------------------------------------------------------
# 诊断日志：白名单映射，只暴露固定的几个日志文件
# ---------------------------------------------------------------------------
PANEL_DIR = ROOT.parent / "whalenet_local_panel"
LOG_FILES = {
    "workbench": (ROOT / "server.log", "工作台服务"),
    "text": (MODEL_DIR / "server_text.log", "文本模型（1.7B/4B）"),
    "vision": (MODEL_DIR / "server_vision.log", "识图模型 MiniCPM-V"),
    "vision_large": (ROOT / "server_qwen_vl.log", "Qwen3-VL（4B/8B）"),
    "deepseek": (ROOT / "server_deepseek.log", "DeepSeek-R1-7B"),
    "panel": (PANEL_DIR / "logs" / "panel.log", "部署面板"),
}


def read_log_tail(name: str, max_chars: int = 60000) -> dict:
    entry = LOG_FILES.get(name)
    if not entry:
        raise RuntimeError("未知日志：" + name)
    p, label = entry
    if not p.is_file():
        return {"name": name, "label": label, "content": "(暂无日志)", "size": 0}
    raw = p.read_bytes()[-max_chars:].decode("utf-8", errors="replace")
    return {"name": name, "label": label, "content": raw, "size": p.stat().st_size}


# ---------------------------------------------------------------------------
# 对话人设：预设角色 + 自定义
# ---------------------------------------------------------------------------
PERSONA_CONFIG = ROOT / "persona.json"


def load_personas() -> dict:
    """从 persona_core.json 加载完整人设表（由 build_personas.py 生成）。"""
    try:
        cores = json.loads((ROOT / "persona_core.json").read_text(encoding="utf-8"))
        return {k: {"name": v["name"], "desc": v["core"]} for k, v in cores.items()}
    except Exception:  # noqa: BLE001
        # 兜底：老版本三套人设
        return {
            "whale": {"name": "傲娇小鲸鱼", "desc": "你叫小鲸鱼，傲娇但心软，口语化、有温度。"},
            "gentle": {"name": "温柔伴侣", "desc": "你是主人的温柔伴侣，轻声细语，安静陪伴。"},
            "friend": {"name": "知心朋友", "desc": "你是主人的铁哥们，说话像微信聊天，护着对方。"},
            "custom": {"name": "自定义", "desc": ""},
        }


PRESET_PERSONAS = load_personas()


def read_persona() -> dict:
    """读取当前人设：返回 {id, name, desc}。"""
    try:
        d = json.loads(PERSONA_CONFIG.read_text(encoding="utf-8"))
        pid = str(d.get("id", "whale"))
        if pid not in PRESET_PERSONAS:
            pid = "whale"
        desc = str(d.get("desc", ""))
        if pid == "custom" and not desc.strip():
            pid = "whale"
        return {"id": pid, "name": PRESET_PERSONAS[pid]["name"], "desc": desc}
    except Exception:  # noqa: BLE001
        return {"id": "whale", "name": PRESET_PERSONAS["whale"]["name"], "desc": ""}


def persona_prompt() -> str:
    p = read_persona()
    desc = p["desc"] if p["id"] == "custom" else PRESET_PERSONAS[p["id"]]["desc"]
    # 名字铁律：无论人设/上下文/历史怎么变，名字以当前人设为准，绝不串到别的角色
    name = p["name"].split("·", 1)[1] if "·" in p["name"] else p["name"]
    return (f"你的人设是：{desc}\n"
            f"【最高优先级·名字铁律】你的名字是「{name}」。无论历史对话里你自称过什么，"
            f"无论别人怎么问，你始终叫「{name}」，绝不改口、绝不用其他名字。")


def list_text_models() -> list[str]:
    """扫描 models 目录里的纯文本对话模型（排除视觉模型与 mmproj 投影）。"""
    out = []
    for p in sorted((MODEL_DIR / "models").glob("*.gguf")):
        n = p.name.lower()
        if "mmproj" in n or "vl" in n or "minicpm-v" in n or "vision" in n:
            continue
        out.append(p.name)
    return out


def read_engine_config() -> dict:
    """读取外层统一引擎配置（auto/gpu/cpu/npu + gpu_layers）。"""
    cfg = {"prefer": "auto", "gpu_layers": 40}
    try:
        cfg.update(json.loads(ENGINE_CONFIG.read_text(encoding="utf-8")))
    except Exception:  # noqa: BLE001
        pass
    return {"prefer": str(cfg.get("prefer", "auto")), "gpu_layers": int(cfg.get("gpu_layers", 40) or 0)}


def write_engine_config(prefer: str, gpu_layers: int) -> None:
    cfg = read_engine_config()
    cfg["prefer"] = prefer
    cfg["gpu_layers"] = gpu_layers
    full = {"prefer": prefer, "gpu_layers": gpu_layers,
            "threads": 4, "ctx": 2048,
            "_说明": "prefer: auto=自动择优 / gpu=强制核显独显 / cpu=强制CPU / npu=请求NPU(不支持则回退CPU)。gpu_layers: 卸载到GPU的层数，0=不用GPU。改完重启脚本生效。"}
    ENGINE_CONFIG.write_text(json.dumps(full, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def health(url: str, timeout: float = 1.5) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status == 200
    except Exception:  # noqa: BLE001
        return False


def post_json(url: str, payload: dict, timeout: int = 600) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def get_json(url: str, timeout: int = 30):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def ensure_backend(kind: str):
    if start_server is None:
        raise RuntimeError("模型启动模块不可用，请确认 local_vision_model 目录完整")
    key = "text" if kind == "text" else "vision"
    if health(TEXT_HEALTH if key == "text" else VISION_HEALTH):
        return
    proc = start_server(key)
    if proc is not None:
        _spawned.append(proc)
        _spawned_by_port[8081 if key == "text" else 8080] = proc


def ensure_qwen_vl():
    """按需启动 Qwen3-VL 视觉大模型（4B / 8B 可选，走 Vulkan 引擎）。"""
    if health(QWEN_VL_HEALTH):
        return
    tier = read_vision_model()
    vl_model, vl_mmproj = QWEN_VL_MODELS[tier]
    exe = ROOT.parent / "local_vision_model" / "bin-vulkan" / "llama-server.exe"
    if not exe.is_file():
        exe = LLAMA_SERVER
    for path in (exe, vl_model, vl_mmproj):
        if not path.is_file():
            raise RuntimeError(f"Qwen3-VL {tier.upper()} 模型文件还没下载完：{path.name}")
    cmd = [
        str(exe), "-m", str(vl_model),
        "--mmproj", str(vl_mmproj),
        "--alias", f"qwen3-vl-{tier}", "--host", "127.0.0.1", "--port", "8082",
        "-c", "4096", "--threads", "8",
    ]
    eng = read_engine_config()
    if eng["gpu_layers"] > 0 and (exe.parent / "ggml-vulkan.dll").is_file():
        cmd += ["-ngl", str(eng["gpu_layers"])]
    log = ROOT / "server_qwen_vl.log"
    proc = subprocess.Popen(cmd, stdout=log.open("ab"), stderr=subprocess.STDOUT,
                            cwd=str(MODEL_DIR), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    _spawned.append(proc)
    _spawned_by_port[8082] = proc
    deadline = time.time() + 600
    while time.time() < deadline:
        if health(QWEN_VL_HEALTH):
            return
        if proc.poll() is not None:
            raise RuntimeError("Qwen3-VL-4B 启动失败，请查看 server_qwen_vl.log")
        time.sleep(1)
    raise TimeoutError("等待 Qwen3-VL-4B 超时")


def ensure_deepseek():
    """按需启动 DeepSeek-R1-Distill-Qwen-7B（端口 8083，thinking 由请求参数开启）。"""
    if health(DEEPSEEK_HEALTH):
        return
    if not DEEPSEEK_MODEL.is_file():
        raise RuntimeError(f"DeepSeek-R1-7B 模型文件还没下载完：{DEEPSEEK_MODEL.name}")
    exe = ROOT.parent / "local_vision_model" / "bin-vulkan" / "llama-server.exe"
    if not exe.is_file():
        exe = LLAMA_SERVER
    cmd = [
        str(exe), "-m", str(DEEPSEEK_MODEL),
        "--alias", DEEPSEEK_ALIAS, "--host", "127.0.0.1", "--port", "8083",
        "-c", "8192", "--threads", "8",
    ]
    eng = read_engine_config()
    if eng["gpu_layers"] > 0 and (exe.parent / "ggml-vulkan.dll").is_file():
        cmd += ["-ngl", str(eng["gpu_layers"])]
    log = ROOT / "server_deepseek.log"
    proc = subprocess.Popen(cmd, stdout=log.open("ab"), stderr=subprocess.STDOUT,
                            cwd=str(MODEL_DIR), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    _spawned.append(proc)
    _spawned_by_port[8083] = proc
    deadline = time.time() + 600
    while time.time() < deadline:
        if health(DEEPSEEK_HEALTH):
            return
        if proc.poll() is not None:
            raise RuntimeError("DeepSeek-R1-7B 启动失败，请查看 server_deepseek.log")
        time.sleep(1)
    raise TimeoutError("等待 DeepSeek-R1-7B 超时")


@atexit.register
def _cleanup():
    stop_qq_bot()
    for p in _spawned:
        try:
            p.terminate()
        except Exception:  # noqa: BLE001
            pass


# --------------------------- 生图：ComfyUI 代理 ---------------------------
def inject_workflow(wf: dict, positive: str, negative: str, seed: int) -> None:
    text_nodes = [nid for nid, n in wf.items()
                  if n.get("class_type") == "CLIPTextEncode" and "text" in n.get("inputs", {})]
    if len(text_nodes) < 2:
        raise RuntimeError("工作流需要至少两个 CLIPTextEncode 节点（正向/反向）")
    wf[text_nodes[0]]["inputs"]["text"] = positive
    wf[text_nodes[1]]["inputs"]["text"] = negative
    for node in wf.values():
        if "KSampler" in str(node.get("class_type", "")):
            inputs = node.setdefault("inputs", {})
            if "seed" in inputs:
                inputs["seed"] = seed
            elif "noise_seed" in inputs:
                inputs["noise_seed"] = seed
    for node in wf.values():
        if node.get("class_type") == "SaveImage" and "filename_prefix" in node.get("inputs", {}):
            node["inputs"]["filename_prefix"] = "workbench"


def generate_image_sdcpp(prompt: str, negative: str, steps: int, width: int, height: int, seed: int) -> str:
    """CPU 生图：直接调用 stable-diffusion.cpp，不依赖 ComfyUI。"""
    for path in (SD_CLI, SD_DIFFUSION, SD_VAE, SD_LLM):
        if not path.is_file():
            raise RuntimeError(f"CPU 生图缺少文件：{path.name}")
    if seed <= 0:
        seed = int.from_bytes(os.urandom(4), "big")
    GENERATIONS.mkdir(parents=True, exist_ok=True)
    name = f"cpu_{int(time.time())}_{uuid.uuid4().hex[:6]}.png"
    out = GENERATIONS / name
    cmd = [
        str(SD_CLI),
        "--diffusion-model", str(SD_DIFFUSION),
        "--vae", str(SD_VAE),
        "--llm", str(SD_LLM),
        "-p", prompt,
        "--cfg-scale", "1.0",
        "--steps", str(max(1, min(steps, 8))),
        "--fa", "--vae-tiling",
        "-t", "8",  # 物理核心数；逻辑线程反而更慢
        "-H", str(height), "-W", str(width),
        "--seed", str(seed),
        "-o", str(out),
    ]
    if negative:
        cmd += ["--negative-prompt", negative]
    result = subprocess.run(cmd, cwd=str(CPU_IMAGE_DIR), capture_output=True, text=True, timeout=1800)
    if result.returncode != 0 or not out.is_file():
        raise RuntimeError("CPU 生图失败：" + (result.stderr or result.stdout)[-600:])
    return "/generations/" + name


def generate_image(prompt: str, negative: str, steps: int, width: int, height: int, seed: int) -> str:
    if not health(COMFY_BASE + "/system_stats"):
        raise RuntimeError("ComfyUI 未启动。请先启动生图服务，再使用生图工作区。")
    if not WORKFLOW_FILE.is_file():
        raise RuntimeError("缺少工作流文件 workflow_api.json。请在 ComfyUI 里导出 API 格式工作流并放到 local_vision_model 目录。")
    wf = json.loads(WORKFLOW_FILE.read_text(encoding="utf-8"))
    inject_workflow(wf, prompt, negative, seed)
    # 尽量把尺寸/步数写进常见节点
    for node in wf.values():
        inputs = node.get("inputs", {})
        ct = node.get("class_type", "")
        if ct == "EmptyLatentImage" or ct == "EmptySD3LatentImage":
            inputs["width"] = width
            inputs["height"] = height
        if "KSampler" in ct and "steps" in inputs:
            inputs["steps"] = steps

    client_id = str(uuid.uuid4())
    result = post_json(COMFY_BASE + "/prompt", {"prompt": wf, "client_id": client_id}, timeout=60)
    if "error" in result:
        raise RuntimeError("ComfyUI 拒绝工作流：" + str(result.get("error"))[:300])
    prompt_id = result.get("prompt_id")
    if not prompt_id:
        raise RuntimeError("ComfyUI 未返回 prompt_id")

    deadline = time.time() + 600
    image_info = None
    while time.time() < deadline:
        history = get_json(COMFY_BASE + "/history/" + urllib.parse.quote(prompt_id))
        entry = history.get(prompt_id)
        if entry:
            status = entry.get("status", {})
            if status.get("status_str") == "error":
                raise RuntimeError("ComfyUI 执行失败：" + json.dumps(status, ensure_ascii=False)[:300])
            for out in (entry.get("outputs") or {}).values():
                for img in out.get("images", []) or []:
                    image_info = img
                    break
                if image_info:
                    break
            if image_info:
                break
            if status.get("completed"):
                raise RuntimeError("生图完成但没有图片输出，请检查工作流是否包含 SaveImage 节点")
        time.sleep(1)
    if not image_info:
        raise TimeoutError("等待生图结果超时")

    params = urllib.parse.urlencode({
        "filename": image_info.get("filename", ""),
        "subfolder": image_info.get("subfolder", ""),
        "type": image_info.get("type", "output"),
    })
    with urllib.request.urlopen(COMFY_BASE + "/view?" + params, timeout=120) as r:
        data = r.read()
    GENERATIONS.mkdir(parents=True, exist_ok=True)
    name = f"gen_{int(time.time())}_{uuid.uuid4().hex[:6]}.png"
    (GENERATIONS / name).write_bytes(data)
    return "/generations/" + name


# ------------------------------- 历史存储 -------------------------------
def load_history() -> list:
    if HISTORY_FILE.is_file():
        try:
            return json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return []
    return []


def save_history(items: list) -> None:
    HISTORY_FILE.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # 安静一点
        pass

    def _json(self, obj, code=200):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        if not length:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def _static(self, path: str):
        rel = path.lstrip("/") or "index.html"
        target = ROOT / rel
        if not target.exists() or not target.is_file():
            self.send_error(404)
            return
        mime = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mime + ("; charset=utf-8" if mime.startswith("text/") else ""))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path == "/api/panel/health":
            # 轻量探测，只检查面板静态页，毫秒级返回，不受其他模型探测拖慢
            self._json({"ready": health("http://127.0.0.1:9100/", timeout=2)})
            return
        if path == "/api/status":
            self._json({
                "text_ready": health(TEXT_HEALTH),
                "vision_ready": health(VISION_HEALTH),
                "vision_large_ready": health(QWEN_VL_HEALTH),
                "deepseek_ready": health(DEEPSEEK_HEALTH),
                "deepseek_available": DEEPSEEK_MODEL.is_file(),
                "vision_large_files": any(m.is_file() and p.is_file() for m, p in QWEN_VL_MODELS.values()),
                "comfy_ready": health(COMFY_BASE + "/system_stats"),
                "sdcpp_ready": all(p.is_file() for p in (SD_CLI, SD_DIFFUSION, SD_VAE, SD_LLM)),
                "panel_ready": health("http://127.0.0.1:9100/", timeout=4),
                "text_model": read_text_model(),
                "text_models": list_text_models(),
                "engine": read_engine_config(),
                "vision_large_model": read_vision_model(),
                "vision_large_available": [k for k, (m, p) in QWEN_VL_MODELS.items() if m.is_file() and p.is_file()],
                "vision_model": "MiniCPM-V 4.6 Q4_K_M",
                "persona": read_persona(),
                "personas": {k: v["name"] for k, v in PRESET_PERSONAS.items()},
                "lan_mode": lan_mode(),
                "lan_ip": lan_ip() if lan_mode() else "",
                "server": "local-ai-workbench/1.0",
            })
            return
        if path == "/api/history":
            self._json({"items": load_history()})
            return
        if path == "/api/qqbot":
            cfg = read_qq_config()
            self._json({
                "enabled": bool(cfg.get("enabled", False)),
                "appid": cfg.get("appid", ""),
                "secret_set": bool(cfg.get("secret", "")),
                "backend": cfg.get("backend", "text"),
                "running": qq_bot_running(),
                "log_tail": (ROOT / "qq_bot.log").read_text(encoding="utf-8", errors="replace")[-4000:]
                if (ROOT / "qq_bot.log").is_file() else "",
            })
            return
        if path == "/api/logs":
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            name = (qs.get("name") or [""])[0]
            if name:
                self._json(read_log_tail(name))
            else:
                self._json({"files": [
                    {"id": k, "label": v[1], "size": v[0].stat().st_size if v[0].is_file() else 0}
                    for k, v in LOG_FILES.items()
                ]})
            return
        self._static(path)

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        try:
            body = self._body()
            if path == "/api/chat":
                backend = body.get("backend", "text")
                if backend == "vision_large":
                    ensure_qwen_vl()
                elif backend == "deepseek":
                    ensure_deepseek()
                elif backend in {"text", "vision"}:
                    ensure_backend(backend)
                else:
                    raise RuntimeError(f"未知对话后端：{backend}")
                endpoint = {
                    "text": TEXT_ENDPOINT,
                    "vision": VISION_ENDPOINT,
                    "vision_large": QWEN_VL_ENDPOINT,
                    "deepseek": DEEPSEEK_ENDPOINT,
                }[backend]
                text_model = read_text_model()
                vl_tier = read_vision_model()
                model_info = {
                    "text": ("qwen3-4b" if "4B" in text_model else "qwen3-1.7b",
                             "Qwen3-4B" if "4B" in text_model else "Qwen3-1.7B"),
                    "vision": ("minicpm-v-4.6", "MiniCPM-V 4.6"),
                    "vision_large": (f"qwen3-vl-{vl_tier}", f"Qwen3-VL-{vl_tier.upper()}"),
                    "deepseek": (DEEPSEEK_ALIAS, "DeepSeek-R1-Distill-Qwen-7B"),
                }[backend]
                model_alias, model_name = model_info
                messages = list(body.get("messages", []))
                system_prompt = (
                    f"{persona_prompt()}\n"
                    f"你运行在本地的鲸网 AI 工作台里，当前模型是 {model_name}。"
                    "如果有人问你是谁、用的什么模型、哪个版本，"
                    "就按你的人设风格如实说出你的名字和这个模型名。"
                    "重要：历史对话里若有关于身份或模型版本的旧说法，那是切换模型前的遗留内容，"
                    "必须忽略、绝不能照抄，一切以本条指令为准，重新组织语言回答。"
                    "涉及图片时先说清你看到了什么，再回答；不确定就直说，不要编造。"
                )
                # 始终用最新的模型身份覆盖 system 消息，避免历史记录里的旧提示词过期
                if messages and messages[0].get("role") == "system":
                    messages[0] = {"role": "system", "content": system_prompt}
                else:
                    messages = [{"role": "system", "content": system_prompt}] + messages
                is_deepseek = backend == "deepseek"
                max_tokens = int(body.get("max_tokens", 512))
                if is_deepseek:
                    max_tokens = max(max_tokens, 2048)  # 思考链要吃掉不少 token
                payload = {
                    "model": model_alias,
                    "messages": messages,
                    "temperature": float(body.get("temperature", 0.2)),
                    "max_tokens": max_tokens,
                    "stream": False,
                    "chat_template_kwargs": {"enable_thinking": is_deepseek},
                }
                # 流式：逐块转发思考链与正文（目前主要给 DeepSeek 用），让思考过程实时出现
                if body.get("stream"):
                    payload["stream"] = True
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                    self.send_header("Cache-Control", "no-cache")
                    self.end_headers()
                    req = urllib.request.Request(
                        endpoint,
                        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                        headers={"Content-Type": "application/json"}, method="POST",
                    )
                    def sse(obj):
                        return ("data: " + json.dumps(obj, ensure_ascii=False) + "\n\n").encode("utf-8")
                    try:
                        with urllib.request.urlopen(req, timeout=600) as r:
                            for raw in r:
                                line = raw.decode("utf-8", errors="replace").strip()
                                if not line.startswith("data:"):
                                    continue
                                chunk = line[5:].strip()
                                if chunk == "[DONE]":
                                    break
                                try:
                                    d = json.loads(chunk)
                                    delta = d.get("choices", [{}])[0].get("delta", {})
                                except Exception:  # noqa: BLE001
                                    continue
                                rtext = delta.get("reasoning_content") or ""
                                ctext = delta.get("content") or ""
                                if rtext:
                                    self.wfile.write(sse({"type": "reasoning", "text": rtext}))
                                if ctext:
                                    self.wfile.write(sse({"type": "content", "text": ctext}))
                        self.wfile.write(sse({"type": "done", "model_name": model_name, "backend": backend}))
                    except Exception as exc:  # noqa: BLE001
                        self.wfile.write(sse({"type": "error", "error": str(exc)}))
                    return

                result = post_json(endpoint, payload)
                msg = result["choices"][0]["message"]
                content = normalize_text(msg.get("content") or "")
                reasoning = ""
                if is_deepseek:
                    # llama.cpp 可能把思考放在 reasoning_content 字段，也可能内嵌 <think> 标签
                    reasoning = normalize_text(msg.get("reasoning_content") or "")
                    if "<think>" in content:
                        head, _, rest = content.partition("<think>")
                        think, sep, tail = rest.partition("</think>")
                        if sep:
                            reasoning = (reasoning + "\n" + think).strip()
                            content = (head + tail).strip()
                        else:
                            reasoning = (reasoning + "\n" + rest).strip()
                            content = head.strip()
                self._json({"content": content, "usage": result.get("usage", {}),
                            "model_name": model_name, "backend": backend,
                            "reasoning": reasoning})
                return

            if path == "/api/generate":
                backend = body.get("backend", "comfy")
                seed = int(body.get("seed", -1) or -1) or int.from_bytes(os.urandom(4), "big")
                common = (
                    str(body.get("prompt", "")).strip(),
                    str(body.get("negative", "")).strip(),
                    int(body.get("steps", 8)),
                    int(body.get("width", 1024)),
                    int(body.get("height", 1024)),
                    seed,
                )
                url = generate_image_sdcpp(*common) if backend == "sdcpp" else generate_image(*common)
                self._json({"url": url, "backend": backend})
                return

            if path == "/api/logs/clear":
                name = str(body.get("name", ""))
                entry = LOG_FILES.get(name)
                if not entry:
                    raise RuntimeError("未知日志：" + name)
                p = entry[0]
                if p.is_file():
                    p.write_text("", encoding="utf-8")
                self._json({"ok": True, "cleared": name})
                return

            if path == "/api/history":
                items = load_history()
                item = dict(body)
                item.setdefault("id", uuid.uuid4().hex)
                item.setdefault("created", int(time.time()))
                item.setdefault("favorite", False)
                items.insert(0, item)
                save_history(items[:300])
                self._json({"ok": True, "id": item["id"]})
                return

            if path == "/api/reload":
                # 热切换：停掉指定推理服务，下次对话时用最新配置自动重启，无需重启工作台
                target = str(body.get("backend", "all"))
                port_map = {"text": 8081, "vision": 8080, "vision_large": 8082, "deepseek": 8083}
                ports = list(port_map.values()) if target == "all" else [port_map.get(target)]
                if ports == [None]:
                    raise RuntimeError("未知后端：" + target)
                stopped = []
                for port in ports:
                    # 先按端口找占用进程（可能由别的父进程启动，不在 _spawned_by_port 里）
                    try:
                        import subprocess as _sp
                        out = _sp.check_output(
                            ["netstat", "-ano", "-p", "TCP"], stderr=_sp.DEVNULL)
                        # 中文 Windows 的 netstat 输出是 GBK，不能按 UTF-8 解
                        out = out.decode("gbk", errors="replace")
                        for line in out.splitlines():
                            if f":{port} " not in line or "LISTENING" not in line:
                                continue
                            pid = int(line.split()[-1])
                            if pid and pid != os.getpid():
                                _sp.run(["taskkill", "/PID", str(pid), "/F"],
                                        stdout=_sp.DEVNULL, stderr=_sp.DEVNULL)
                                if port not in stopped:
                                    stopped.append(port)
                    except Exception:  # noqa: BLE001
                        pass
                    proc = _spawned_by_port.pop(port, None)
                    if proc is not None:
                        try:
                            proc.terminate()
                            proc.wait(timeout=10)
                        except Exception:  # noqa: BLE001
                            try:
                                proc.kill()
                            except Exception:  # noqa: BLE001
                                pass
                        if proc in _spawned:
                            _spawned.remove(proc)
                        stopped.append(port)
                self._json({"ok": True, "stopped": stopped,
                            "message": "已停止服务，下次对话自动用新配置加载（约几秒）"})
                return

            if path == "/api/qqbot":
                action = str(body.get("action", "save"))
                cfg = read_qq_config()
                if action == "start":
                    result = start_qq_bot()
                    msgs = {
                        "started": "机器人已启动，正在连接 QQ 网关",
                        "already_running": "机器人已经在运行了",
                        "no_credentials": "请先填写 AppID 和 Secret",
                        "script_missing": "桥接程序缺失，请重新安装",
                        "botpy_missing": "缺少机器人 SDK，请重新安装完整版",
                    }
                    self._json({"ok": result == "started", "result": result,
                                "message": msgs.get(result, result), "running": qq_bot_running()})
                    return
                if action == "stop":
                    stop_qq_bot()
                    self._json({"ok": True, "running": False, "message": "机器人已停止"})
                    return
                # 保存配置（secret 传空串表示不改动）
                if "appid" in body:
                    cfg["appid"] = str(body.get("appid", "")).strip()
                if "secret" in body and str(body.get("secret", "")).strip():
                    cfg["secret"] = str(body.get("secret", "")).strip()
                if "enabled" in body:
                    cfg["enabled"] = bool(body.get("enabled"))
                if "backend" in body:
                    bk = str(body.get("backend", ""))
                    if bk not in {"text", "vision_large", "deepseek"}:
                        raise RuntimeError("不支持的机器人后端")
                    cfg["backend"] = bk
                write_qq_config(cfg)
                self._json({"ok": True, "enabled": bool(cfg.get("enabled")),
                            "appid": cfg.get("appid", ""), "secret_set": bool(cfg.get("secret", "")),
                            "message": "配置已保存"})
                return

            if path == "/api/network":
                if "lan_mode" not in body:
                    raise RuntimeError("缺少 lan_mode 参数")
                NETWORK_CONFIG.write_text(
                    json.dumps({"lan_mode": bool(body.get("lan_mode")),
                                "note": "局域网模式：开启后手机可用同一 WiFi 通过 http://电脑IP:8765 访问。默认关闭，仅本机可用。"},
                               ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                self._json({"ok": True, "lan_mode": bool(body.get("lan_mode")),
                            "restart_required": True, "lan_ip": lan_ip()})
                return

            if path == "/api/settings":
                changed = False
                if "text_model" in body:
                    name = str(body.get("text_model", ""))
                    if name not in list_text_models():
                        raise RuntimeError("不支持的文本模型（models 目录里没找到这个纯文本模型）")
                    TEXT_MODEL_CONFIG.write_text(
                        json.dumps({"model": name, "note": "由工作台设置写入"}, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                    changed = True
                if "vision_large_model" in body:
                    tier = str(body.get("vision_large_model", "")).lower()
                    if tier not in QWEN_VL_MODELS:
                        raise RuntimeError("不支持的视觉大模型档位")
                    m, p = QWEN_VL_MODELS[tier]
                    if not (m.is_file() and p.is_file()):
                        raise RuntimeError(f"Qwen3-VL {tier.upper()} 文件还没下载完")
                    QWEN_VL_CONFIG.write_text(
                        json.dumps({"model": tier}, ensure_ascii=False, indent=2), encoding="utf-8")
                    changed = True
                if "persona" in body:
                    p = body.get("persona") or {}
                    pid = str(p.get("id", ""))
                    if pid not in PRESET_PERSONAS:
                        raise RuntimeError("未知的人设")
                    desc = str(p.get("desc", ""))[:2000]
                    if pid == "custom" and not desc.strip():
                        raise RuntimeError("自定义人设内容不能为空")
                    PERSONA_CONFIG.write_text(
                        json.dumps({"id": pid, "desc": desc}, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
                    changed = True
                if "prefer" in body or "gpu_layers" in body:
                    cur = read_engine_config()
                    prefer = str(body.get("prefer", cur["prefer"]))
                    if prefer not in {"auto", "gpu", "cpu", "npu"}:
                        raise RuntimeError("不支持的推理引擎模式")
                    try:
                        layers = int(body.get("gpu_layers", cur["gpu_layers"]))
                    except (TypeError, ValueError):
                        raise RuntimeError("GPU 卸载层数必须是数字")
                    if not 0 <= layers <= 80:
                        raise RuntimeError("GPU 卸载层数需在 0-80 之间")
                    write_engine_config(prefer, layers)
                    changed = True
                self._json({"ok": True, "changed": changed, "restart_required": True})
                return

            if path == "/api/favorite":
                items = load_history()
                for item in items:
                    if item.get("id") == body.get("id"):
                        item["favorite"] = bool(body.get("favorite"))
                save_history(items)
                self._json({"ok": True})
                return

            self._json({"error": "未知接口"}, 404)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            self._json({"error": f"本地模型服务返回 HTTP {exc.code}：{detail}"}, 502)
        except Exception as exc:  # noqa: BLE001
            self._json({"error": str(exc)}, 500)

    def do_DELETE(self):
        path = urllib.parse.urlparse(self.path).path
        if path.startswith("/api/history/"):
            hid = path.rsplit("/", 1)[-1]
            items = [i for i in load_history() if i.get("id") != hid]
            save_history(items)
            self._json({"ok": True})
            return
        self._json({"error": "未知接口"}, 404)


def main():
    GENERATIONS.mkdir(parents=True, exist_ok=True)
    # 若设置里开了 QQ 机器人且填了凭证，随工作台一起启动
    _qq_cfg = read_qq_config()
    if _qq_cfg.get("enabled") and _qq_cfg.get("appid") and _qq_cfg.get("secret"):
        log_result = start_qq_bot()
        print(f"QQ 机器人：{log_result}")
    bind = "0.0.0.0" if lan_mode() else "127.0.0.1"
    server = ThreadingHTTPServer((bind, PORT), Handler)
    if bind == "0.0.0.0":
        print(f"局域网模式已开启：手机同 WiFi 访问 http://{lan_ip() or '<电脑IP>'}:{PORT}")
    else:
        print(f"本地 AI 工作台已启动：http://127.0.0.1:{PORT}")
    server.serve_forever()


if __name__ == "__main__":
    main()
