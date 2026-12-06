#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
本机识图对话客户端（纯 CPU / 纯本地）。

前提：先双击同目录下的「启动识图对话.bat」，看到服务起来后再运行本脚本。

用法：
    python vision_chat.py --image 你的图片.jpg "这张图里有什么？"
    python vision_chat.py --image 你的图片.jpg        # 进入多轮对话
    python vision_chat.py "你好"                      # 纯文本对话

只访问 http://127.0.0.1:8080。
"""

from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import sys
import time
from pathlib import Path
from urllib import error, parse, request

BASE = "http://127.0.0.1:8080"
CHAT_URL = f"{BASE}/v1/chat/completions"
MODEL_ALIAS = "minicpm-v-4.6"


def local_only(url: str) -> None:
    host = parse.urlparse(url).hostname or ""
    if host.lower() not in {"127.0.0.1", "localhost", "::1"}:
        raise RuntimeError(f"拒绝非本地地址：{url}")


def wait_health(timeout: float = 600) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            local_only(f"{BASE}/health")
            with request.urlopen(f"{BASE}/health", timeout=5) as resp:
                if resp.status == 200:
                    return
        except Exception:  # noqa: BLE001
            time.sleep(2)
    raise TimeoutError("llama-server 未就绪，请确认启动脚本窗口没有报错。")


def image_part(path: Path) -> dict:
    if not path.is_file():
        raise FileNotFoundError(f"图片不存在：{path}")
    mime = mimetypes.guess_type(path.name)[0] or "image/jpeg"
    b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    return {
        "type": "image_url",
        "image_url": {"url": f"data:{mime};base64,{b64}"},
    }


def ask(messages: list[dict], max_tokens: int = 512) -> str:
    local_only(CHAT_URL)
    payload = {
        "model": MODEL_ALIAS,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": 0.2,
        "stream": False,
        # MiniCPM-V 4.6 默认会输出较长的 thinking；本地小模型关闭思考模式，回复更快更稳。
        "chat_template_kwargs": {"enable_thinking": False},
    }
    req = request.Request(
        CHAT_URL,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with request.urlopen(req, timeout=900) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except error.HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code}: {exc.read().decode('utf-8', errors='replace')[:800]}") from exc
    try:
        return data["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError) as exc:
        raise RuntimeError(f"响应格式异常：{json.dumps(data, ensure_ascii=False)[:800]}") from exc


def main() -> int:
    p = argparse.ArgumentParser(description="本机识图对话（MiniCPM-V 4.6 Q4 / llama.cpp）")
    p.add_argument("--image", type=Path, help="本地图片路径；不带则纯文本对话")
    p.add_argument("--max-tokens", type=int, default=512)
    p.add_argument("--no-wait", action="store_true", help="不等待 /health，直接请求")
    p.add_argument("question", nargs="*", help="问题；不填则进入交互模式")
    a = p.parse_args()

    if not a.no_wait:
        print("等待本地服务就绪……", file=sys.stderr)
        wait_health()

    messages: list[dict] = []
    if a.image:
        # 第一轮把图片和问题一起发，后续轮次只发文本，模型保留图片上下文
        question = " ".join(a.question) if a.question else "请详细描述这张图片：画面里有什么？"
        messages.append({"role": "user", "content": [image_part(a.image), {"type": "text", "text": question}]})
    elif a.question:
        messages.append({"role": "user", "content": " ".join(a.question)})
    else:
        print("输入问题，回车发送；输入 exit 退出。", file=sys.stderr)

    def turn(user_text: str, with_image: bool = False) -> None:
        if with_image:
            content = [image_part(a.image), {"type": "text", "text": user_text}]
        else:
            content = user_text
        messages.append({"role": "user", "content": content})
        answer = ask(messages, a.max_tokens)
        messages.append({"role": "assistant", "content": answer})
        print("\n" + answer + "\n")

    if messages:
        # 已经在上面追加了第一条 user 消息，直接取它的文本发出
        answer = ask(messages, a.max_tokens)
        messages.append({"role": "assistant", "content": answer})
        print("\n" + answer + "\n")

    while not a.question:
        try:
            text = input("你> ").strip()
        except EOFError:
            break
        if not text:
            continue
        if text.lower() in {"exit", "quit", "q"}:
            break
        turn(text)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (RuntimeError, FileNotFoundError, TimeoutError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        raise SystemExit(1)
