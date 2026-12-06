#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一键本地对话：默认纯文本对话（Qwen3-4B），需要识图时自动切换 MiniCPM-V。仅访问 127.0.0.1。"""

from __future__ import annotations

import base64
import json
import mimetypes
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from urllib import error, parse

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import engine as _engine  # noqa: E402  统一推理引擎选择（CPU/GPU/NPU 自动探测）

EXE = ROOT / "bin" / "llama-server.exe"

TEXT_MODEL_4B = ROOT / "models" / "Qwen3-4B-Q4_K_M.gguf"
TEXT_MODEL_LITE = ROOT / "models" / "Qwen3-1.7B-Q8_0.gguf"
TEXT_MODEL_CONFIG = ROOT / "text_model.json"
TEXT_PORT = 8081
TEXT_ALIAS = "qwen3-4b"


def get_text_model() -> Path:
    """默认用轻量 1.7B；可在 text_model.json 里改回 4B。"""
    if TEXT_MODEL_CONFIG.is_file():
        try:
            name = json.loads(TEXT_MODEL_CONFIG.read_text(encoding="utf-8")).get("model")
            if name:
                candidate = ROOT / "models" / name
                if candidate.is_file():
                    return candidate
        except Exception:  # noqa: BLE001
            pass
    return TEXT_MODEL_LITE if TEXT_MODEL_LITE.is_file() else TEXT_MODEL_4B

VISION_MODEL = ROOT / "models" / "MiniCPM-V-4_6-Q4_K_M.gguf"
VISION_MMPROJ = ROOT / "models" / "mmproj-model-f16.gguf"
VISION_PORT = 8080
VISION_ALIAS = "minicpm-v-4.6"

# 资源占用调优：线程少一点、上下文短一点，加载和运行都更顺
SERVER_THREADS = 4
CTX_SIZE = 2048

CONFIG = {
    "text": {
        "model": get_text_model(), "port": TEXT_PORT, "alias": TEXT_ALIAS,
        "extra": [], "log": ROOT / "server_text.log", "label": "对话模型",
    },
    "vision": {
        "model": VISION_MODEL, "port": VISION_PORT, "alias": VISION_ALIAS,
        "extra": ["--mmproj", str(VISION_MMPROJ)], "log": ROOT / "server_vision.log",
        "label": "识图模型",
    },
}


def local_only(url: str) -> None:
    host = parse.urlparse(url).hostname or ""
    if host.lower() not in {"127.0.0.1", "localhost", "::1"}:
        raise RuntimeError(f"拒绝非本地地址：{url}")


def base_url(kind: str) -> str:
    return f"http://127.0.0.1:{CONFIG[kind]['port']}"


def healthy(kind: str) -> bool:
    url = base_url(kind) + "/health"
    try:
        local_only(url)
        with urllib.request.urlopen(url, timeout=2) as r:
            return r.status == 200
    except Exception:  # noqa: BLE001
        return False


def start_server(kind: str = "text"):
    """按需启动某个模型；已在运行则复用。返回自己启动的进程，否则返回 None。"""
    cfg = CONFIG[kind]
    # 每次启动都重读配置：设置页改了 text_model.json 后无需重启工作台
    if kind == "text":
        cfg["model"] = get_text_model()
    if healthy(kind):
        return None
    for path in (cfg["model"],):
        if not path.exists():
            raise FileNotFoundError(f"缺少文件：{path}")
    sel = _engine.pick()
    exe = sel["exe"]
    if not exe or not Path(exe).is_file():
        raise FileNotFoundError(f"缺少推理引擎：{exe}")
    cmd = [
        str(exe), "-m", str(cfg["model"]), *cfg["extra"],
        "--alias", cfg["alias"], "--host", "127.0.0.1", "--port", str(cfg["port"]),
        "-c", str(CTX_SIZE), "--threads", str(SERVER_THREADS),
    ]
    if sel["gpu_layers"] > 0:
        cmd += ["-ngl", str(sel["gpu_layers"])]
    if kind == "text":
        print(_engine.describe(), flush=True)
    log = cfg["log"].open("ab")
    proc = subprocess.Popen(
        cmd, stdout=log, stderr=subprocess.STDOUT, cwd=str(Path(exe).parent),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    print(f"正在启动{cfg['label']}（首次加载约几十秒）……", flush=True)
    deadline = time.time() + 600
    while time.time() < deadline:
        if healthy(kind):
            print(f"{cfg['label']}已就绪。\n", flush=True)
            return proc
        if proc.poll() is not None:
            raise RuntimeError(f"{cfg['label']}启动失败，请查看 {cfg['log'].name}")
        time.sleep(1)
    proc.terminate()
    raise TimeoutError(f"等待{cfg['label']}超时，请查看 {cfg['log'].name}")


def image_part(raw: str) -> dict:
    path = Path(raw.strip().strip('"').strip("'")).expanduser()
    if not path.is_file():
        raise FileNotFoundError(f"找不到图片：{path}")
    mime = mimetypes.guess_type(path.name)[0] or "image/jpeg"
    b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}


def ask(messages: list[dict], use_vision: bool = False) -> str:
    kind = "vision" if use_vision else "text"
    url = base_url(kind) + "/v1/chat/completions"
    local_only(url)
    payload = {
        "model": CONFIG[kind]["alias"],
        "messages": messages,
        "max_tokens": 512,
        "temperature": 0.2,
        "stream": False,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=900) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except error.HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code}: {exc.read().decode('utf-8', errors='replace')[:600]}") from exc
    try:
        return data["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError) as exc:
        raise RuntimeError(f"响应异常：{json.dumps(data, ensure_ascii=False)[:600]}") from exc


def ask_timed(messages: list[dict], use_vision: bool = False) -> str:
    """带耗时显示的 ask：回答后打印灰色小字思考时间。"""
    t0 = time.monotonic()
    answer = ask(messages, use_vision=use_vision)
    elapsed = time.monotonic() - t0
    label = f"思考 {elapsed * 1000:.0f} 毫秒" if elapsed < 1 else f"思考 {elapsed:.1f} 秒"
    print(f"\n模型：{answer}\n    {label}\n")
    return answer


def _shutdown(procs):
    for proc in procs:
        if proc is None:
            continue
        try:
            proc.terminate()
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


def main() -> int:
    procs = []
    try:
        # 命令行传参模式：python one_click_chat.py [图片路径] "问题"
        cli_image = sys.argv[1] if len(sys.argv) >= 2 and Path(sys.argv[1]).is_file() else None
        if cli_image:
            question = " ".join(sys.argv[2:]) or "请描述这张图片。"
            procs.append(start_server("vision"))
            messages = [{"role": "user", "content": [image_part(cli_image), {"type": "text", "text": question}]}]
            ask_timed(messages, use_vision=True)
            return 0

        # 交互模式：默认纯文本对话模型
        procs.append(start_server("text"))
        if cli_image is None and len(sys.argv) >= 2:
            question = " ".join(sys.argv[2:])
        else:
            question = ""

        print("图片路径可直接拖进来；不想传图就直接回车。")
        try:
            image_raw = input("图片（回车跳过）> ").strip()
        except EOFError:
            image_raw = ""
        if not question:
            try:
                question = input("你想问什么？> ").strip() or "你好，请介绍一下你自己。"
            except EOFError:
                question = "你好，请介绍一下你自己。"

        use_vision = bool(image_raw)
        if use_vision:
            procs.append(start_server("vision"))
            messages = [{"role": "user", "content": [image_part(image_raw), {"type": "text", "text": question}]}]
        else:
            messages = [{"role": "user", "content": question}]

        ask_timed(messages, use_vision=use_vision)
        while True:
            try:
                follow = input("继续问（直接回车退出）> ").strip()
            except EOFError:
                break
            if not follow:
                break
            messages.append({"role": "user", "content": follow})
            ask_timed(messages, use_vision=use_vision)
        return 0
    finally:
        if any(p is not None for p in procs):
            print("已关闭本地服务。")
            _shutdown(procs)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (RuntimeError, FileNotFoundError, TimeoutError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        raise SystemExit(1)
