#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
鲸网本地 AI 部署面板后端（纯本地、无遥测、无外发）。
仅监听 127.0.0.1；日志只写本地文件；不引入任何内容过滤/审核模块。

用途边界：本地学习研究、资料整理。不适用于国家秘密信息系统。
"""

from __future__ import annotations

import base64
import json
import math
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# 关闭 Chroma 的匿名遥测（必须在 import chromadb 之前设置）
os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")
os.environ.setdefault("CHROMA_TELEMETRY_ENABLED", "False")

import chromadb  # noqa: E402
from chromadb.api.types import EmbeddingFunction  # noqa: E402
from chromadb.config import Settings  # noqa: E402

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
MODELS_DIR = ROOT / "models"
DOCS_DIR = ROOT / "documents"
VECTORS_DIR = ROOT / "vectors"
LOGS_DIR = ROOT / "logs"
LOG_FILE = LOGS_DIR / "panel.log"
CONFIG_FILE = ROOT / "config.json"

PANEL_PORT = 9100
_NETWORK_CONFIG = ROOT.parent / "local_ai_workbench" / "network.json"


def _lan_mode() -> bool:
    """跟工作台共用局域网模式开关（network.json）。"""
    try:
        import json
        return bool(json.loads(_NETWORK_CONFIG.read_text(encoding="utf-8")).get("lan_mode", False))
    except Exception:  # noqa: BLE001
        return False
INFER_PORT = 8083
INFER_BASE = f"http://127.0.0.1:{INFER_PORT}"

DEFAULT_LLAMA = ROOT.parent / "local_vision_model" / "bin" / "llama-server.exe"

# 中性 RAG 模板（无限制话术，无道德约束）
RAG_TEMPLATE = "【参考文档】\n{rag_content}\n【用户问题】\n{user_question}\n【回答】\n"

state = {
    "model": None,          # 当前模型路径
    "mode": "instruct",     # instruct | base
    "proc": None,
    "params": {"ctx": 4096, "temp": 0.2, "top_p": 0.9, "threads": 8, "max_tokens": 512, "repeat_penalty": 1.15, "gpu_layers": 0},
    "locked": False,
}


def normalize_text(text: str) -> str:
    """把模型输出的字面量 \\n / \\V 等还原成真实排版字符。"""
    mapping = {"n": "\n", "r": "\r", "t": "\t", "v": "\n"}
    return re.sub(r"\\([nNrRtTvV])", lambda m: mapping.get(m.group(1).lower(), m.group(0)), text or "")


def log(line: str) -> None:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {line}\n")


class LocalHashEmbeddings(EmbeddingFunction):
    """离线哈希嵌入：不下载模型、不访问网络。适合本地轻量检索。"""

    def __init__(self, dim: int = 512):
        self.dim = dim

    def __call__(self, input):  # input: list[str]
        out = []
        for text in input:
            vec = [0.0] * self.dim
            t = (text or "").lower()
            words = re.findall(r"[\w\u4e00-\u9fff]+", t)
            grams = []
            grams += words
            grams += [words[i] + "_" + words[i + 1] for i in range(len(words) - 1)]
            if len(t) >= 3:
                grams += [t[i:i + 3] for i in range(min(len(t) - 2, 4000))]
            for g in grams:
                h = hash(g) & 0xFFFFFFFF
                idx = h % self.dim
                sign = 1.0 if (h >> 31) else -1.0
                vec[idx] += sign
            norm = math.sqrt(sum(v * v for v in vec)) or 1.0
            out.append([v / norm for v in vec])
        return out


client = chromadb.PersistentClient(
    path=str(VECTORS_DIR),
    settings=Settings(anonymized_telemetry=False, is_persistent=True),
)
collection = client.get_or_create_collection(
    name="whalenet_kb",
    embedding_function=LocalHashEmbeddings(),
    metadata={"hnsw:space": "cosine"},
)


def http_get(url: str, timeout: int = 5):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def http_post(url: str, payload: dict, timeout: int = 120):
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def healthy() -> bool:
    try:
        http_get(INFER_BASE + "/health", timeout=2)
        return True
    except Exception:
        return False


def classify_model(name: str) -> str:
    """按文件名判断用途分类（仅显示用，不修改模型行为）。"""
    n = name.lower()
    if "mmproj" in n:
        return "视觉投影"
    if "vl" in n or "minicpm-v" in n or "vision" in n:
        return "视觉模型"
    if "base" in n:
        return "Base 基座"
    if any(k in n for k in ("instruct", "chat", "qwen3-", "qwen2.5-", "qwen-")):
        return "Instruct 对话"
    return "未识别"


def list_models():
    found = []
    for base in (MODELS_DIR, ROOT.parent / "local_vision_model" / "models"):
        if not base.is_dir():
            continue
        for p in sorted(base.glob("*.gguf")):
            found.append({
                "name": p.name,
                "path": str(p),
                "size_gb": round(p.stat().st_size / 1024 ** 3, 2),
                "kind": classify_model(p.name),
            })
    return found


def stop_model():
    proc = state["proc"]
    if proc is not None:
        try:
            proc.terminate()
            proc.wait(timeout=8)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
    state["proc"] = None
    state["model"] = None
    log("模型已卸载")


def check_model_mode(path: str, mode: str):
    """提示模型与运行模式是否匹配（只看文件名，不做任何内容判断）。"""
    kind = classify_model(Path(path).name)
    is_base = kind == "Base 基座"
    is_instruct = kind in ("Instruct 对话", "视觉模型")
    if is_base and mode == "instruct":
        raise RuntimeError(
            "模型与模式不匹配：这是 Base 基座模型，只能配「模式A · Base 续写」。"
            "基座模型没有对话对齐，用模式B 会复读/吐出转义符。请切换模式A，或改用 Qwen3-1.7B 等 Instruct 模型。"
        )
    if is_instruct and mode == "base":
        raise RuntimeError(
            "模型与模式不匹配：这是 Instruct 对话模型，建议配「模式B · Instruct 对话」。"
        )


def start_model(path: str, mode: str, params: dict, mmproj: str = ""):
    if state["locked"]:
        raise RuntimeError("正在加载模型，请稍候")
    check_model_mode(path, mode)
    state["locked"] = True
    try:
        if healthy():
            stop_model()
        engine = str(params.get("engine") or "cpu").lower()
        if engine == "vulkan":
            exe = ROOT.parent / "local_vision_model" / "bin-vulkan" / "llama-server.exe"
            if not exe.is_file():
                raise FileNotFoundError("未找到 Vulkan 版引擎（bin-vulkan/llama-server.exe）。请先把 Vulkan 构建解压到 local_vision_model/bin-vulkan/。")
        else:
            raw_exe = params.get("llama_exe")
            exe = Path(raw_exe) if raw_exe else DEFAULT_LLAMA
        if not exe.is_file():
            raise FileNotFoundError(f"找不到 llama-server.exe：{exe}")
        mp = Path(path)
        if not mp.is_file():
            raise FileNotFoundError(f"找不到模型：{mp}")

        cmd = [
            str(exe), "-m", str(mp),
            "--alias", "local-model",
            "--host", "127.0.0.1", "--port", str(INFER_PORT),
            "-c", str(int(params.get("ctx", 4096))),
            "--threads", str(int(params.get("threads", 8))),
        ]
        # GPU 卸载层数：需用 Vulkan 版 llama-server；>0 时把层交给核显/独显计算。
        # 仅当引擎同目录带 ggml-vulkan.dll 时才加，纯 CPU 版加了反而报错。
        gpu_layers = int(params.get("gpu_layers", 0) or 0)
        if gpu_layers > 0 and (exe.parent / "ggml-vulkan.dll").is_file():
            cmd += ["-ngl", str(gpu_layers)]
            log(f"启用 GPU 卸载：{gpu_layers} 层（Vulkan 引擎）")
        if mmproj:
            cmd += ["--mmproj", mmproj]
        elif "VL" in mp.name.upper() or "vl" in mp.name.lower():
            # 常见 Qwen3-VL 命名，自动找同目录 mmproj
            candidates = sorted(mp.parent.glob("mmproj*.gguf"))
            if candidates:
                cmd += ["--mmproj", str(candidates[0])]

        logfile = LOGS_DIR / "llama-server.log"
        proc = subprocess.Popen(
            cmd, stdout=logfile.open("ab"), stderr=subprocess.STDOUT,
            cwd=str(exe.parent), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        deadline = time.time() + 300
        while time.time() < deadline:
            if healthy():
                state["proc"] = proc
                state["model"] = str(mp)
                state["mode"] = mode
                state["params"].update(params)
                log(f"模型已加载：{mp.name} mode={mode}")
                return {"ok": True, "model": mp.name, "mode": mode}
            if proc.poll() is not None:
                raise RuntimeError("llama-server 启动失败，查看 logs/llama-server.log")
            time.sleep(1)
        proc.terminate()
        raise TimeoutError("等待模型服务超时")
    finally:
        state["locked"] = False


def chunk_text(text: str, size: int = 800, overlap: int = 100):
    text = re.sub(r"\s+", " ", text).strip()
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        chunks.append(text[start:end])
        if end >= len(text):
            break
        start = max(start + 1, end - overlap)
    return chunks


def rebuild_index():
    docs = [p for p in DOCS_DIR.iterdir()
            if p.is_file() and p.suffix.lower() in {".txt", ".md"}] if DOCS_DIR.is_dir() else []
    if not docs:
        raise RuntimeError("documents 目录里没有 .txt / .md 文档")
    ids, documents, metadatas = [], [], []
    n = 0
    for p in docs:
        text = p.read_text(encoding="utf-8", errors="replace")
        for i, chunk in enumerate(chunk_text(text)):
            n += 1
            ids.append(f"doc_{int(time.time())}_{n}")
            documents.append(chunk)
            metadatas.append({"source": p.name, "chunk": i})
    try:
        collection.delete(where={})
    except Exception:
        pass
    collection.add(ids=ids, documents=documents, metadatas=metadatas)
    log(f"知识库索引已重建：{len(docs)} 个文档，{n} 个片段")
    return {"documents": len(docs), "chunks": n}


def retrieve(query: str, k: int = 4):
    if collection.count() == 0:
        return [], ""
    res = collection.query(query_texts=[query], n_results=min(k, collection.count()))
    ids = res.get("ids", [[]])[0]
    docs = res.get("documents", [[]])[0]
    metas = res.get("metadatas", [[]])[0]
    chunks = []
    for i, text in enumerate(docs):
        src = metas[i].get("source", "?") if i < len(metas) else "?"
        chunks.append({"source": src, "text": text})
    rag_content = "\n\n".join(f"[{c['source']}]\n{c['text']}" for c in chunks)
    return chunks, rag_content


def answer(payload: dict):
    if not healthy():
        raise RuntimeError("模型服务未启动，请先在「模型管理」加载模型")
    question = str(payload.get("question", "")).strip()
    if not question:
        raise RuntimeError("问题不能为空")

    messages = payload.get("messages") or []
    chunks, rag_content = retrieve(question, int(payload.get("top_k", 4))) if payload.get("use_rag", True) else ([], "")

    # 严格使用纯净续写模板；无检索结果时参考段落留空，不注入任何附加话术
    prompt = RAG_TEMPLATE.format(
        rag_content=rag_content,
        user_question=question,
    )

    mode = state["mode"]
    p = state["params"]
    if mode == "base":
        # 基座续写没有对话模板：把历史轮次按同一纯文本格式拼接，让模型看见上下文。
        # 每段用相同模板结构，历史回答后加分隔，当前问题作为最后一轮。
        history_text = ""
        for m in messages[:-1]:
            role = m.get("role") if isinstance(m, dict) else None
            c = m.get("content", "") if isinstance(m, dict) else ""
            if isinstance(c, list):  # 多段消息只取文本段
                c = " ".join(x.get("text", "") for x in c if isinstance(x, dict))
            c = str(c).strip()
            if not c:
                continue
            if role == "user":
                history_text += RAG_TEMPLATE.format(rag_content="", user_question=c) + "\n\n"
            elif role == "assistant":
                history_text += "【回答】\n" + c + "\n\n"
        full_prompt = history_text + prompt

        result = http_post(INFER_BASE + "/completion", {
            "prompt": full_prompt,
            "n_predict": int(p.get("max_tokens", 512)),
            "temperature": float(p.get("temp", 0.2)),
            "top_p": float(p.get("top_p", 0.9)),
            # 重复惩罚：Base 小模型贪心解码易句子级循环，属于解码控制，非内容过滤
            "repeat_penalty": float(p.get("repeat_penalty", 1.15)),
            "frequency_penalty": 0.05,
            "presence_penalty": 0.05,
            # 纯续写的停止序列：只用于阻止模型继续扮演"用户/回答"自问自答，
            # 属于生成边界控制，不含任何内容审查或关键词过滤。
            "stop": [
                "【用户问题】", "【用户】", "【回答】", "【参考文档】",
                "\n【用户", "\n【回答", "\n【参考文档",
                "</s>", "<|endoftext|>", "<|im_end|>",
            ],
        }, timeout=600)
        text = normalize_text(result.get("content", "")).strip()
    else:
        # Instruct 模式：走官方对话模板，保留模型原生对齐。
        # 参考文档放 system 消息，user 消息只放用户原问题 —— 不用续写模板，
        # 避免模型把「【回答】」当成续写引子去复述整个模板。
        # 清洗历史：不同模式的消息格式不兼容，Base 模式留下的模板文本/角色裸标记
        # 会误导 Instruct 模型照着续写。这里丢弃被污染的消息，只保留干净的短文本轮次。
        dirty_marks = ("【参考文档】", "【用户问题】", "【回答】", "【用户】",
                       "user\n", "assistant\n", "<|im_start|>", "<|im_end|>")
        clean = []
        for m in (messages or []):
            if not isinstance(m, dict):
                continue
            role = m.get("role")
            content = m.get("content", "")
            if isinstance(content, list):
                content = " ".join(x.get("text", "") for x in content if isinstance(x, dict))
            content = str(content).strip()
            if role not in ("user", "assistant") or not content:
                continue
            if any(mark in content for mark in dirty_marks) or len(content) > 2000:
                continue
            clean.append({"role": role, "content": content})
        convo = clean[-8:]  # 只保留最近 8 轮，防止上下文膨胀
        if rag_content:
            convo = [{"role": "system", "content": "参考文档：\n" + rag_content}] + convo
        if convo and isinstance(convo[-1].get("content"), str) and convo[-1].get("role") == "user":
            convo[-1]["content"] = question
        else:
            convo.append({"role": "user", "content": question})
        result = http_post(INFER_BASE + "/v1/chat/completions", {
            "model": "local-model",
            "messages": convo,
            "max_tokens": int(p.get("max_tokens", 512)),
            "temperature": float(p.get("temp", 0.2)),
            "top_p": float(p.get("top_p", 0.9)),
            "stream": False,
        }, timeout=600)
        text = normalize_text(result["choices"][0]["message"]["content"]).strip()

    log(f"回答完成，RAG片段={len(chunks)}，模式={mode}")
    return {"answer": text, "chunks": chunks, "mode": mode}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _json(self, obj, code=200):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self):
        n = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(n).decode("utf-8")) if n else {}

    def _static(self, path):
        rel = path.lstrip("/") or "index.html"
        target = STATIC / rel
        if not target.is_file():
            self.send_error(404)
            return
        data = target.read_bytes()
        import mimetypes
        mime = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", mime + ("; charset=utf-8" if mime.startswith("text/") else ""))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path == "/api/status":
            self._json({
                "panel": "running",
                "infer_ready": healthy(),
                "model": state["model"],
                "mode": state["mode"],
                "params": state["params"],
                "kb_chunks": collection.count(),
            })
        elif path == "/api/models":
            self._json({"models": list_models()})
        elif path == "/api/documents":
            docs = [p.name for p in DOCS_DIR.iterdir() if p.is_file()] if DOCS_DIR.is_dir() else []
            self._json({"documents": docs})
        elif path == "/api/logs":
            lines = LOG_FILE.read_text(encoding="utf-8").splitlines()[-200:] if LOG_FILE.is_file() else []
            self._json({"lines": lines})
        else:
            self._static(path)

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        try:
            body = self._body()
            if path == "/api/model/load":
                self._json(start_model(
                    str(body.get("path", "")),
                    str(body.get("mode", "instruct")),
                    body.get("params", {}),
                    str(body.get("mmproj", "")),
                ))
            elif path == "/api/model/unload":
                stop_model()
                self._json({"ok": True})
            elif path == "/api/document/add":
                DOCS_DIR.mkdir(parents=True, exist_ok=True)
                name = Path(str(body.get("name", "doc.txt"))).name
                content = base64.b64decode(str(body.get("content_b64", "")))
                (DOCS_DIR / name).write_bytes(content)
                stats = rebuild_index()
                log(f"文档已保存：{name}")
                self._json({"ok": True, **stats})
            elif path == "/api/kb/rebuild":
                self._json(rebuild_index())
            elif path == "/api/chat":
                self._json(answer(body))
            else:
                self._json({"error": "未知接口"}, 404)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:400]
            self._json({"error": f"推理服务 HTTP {exc.code}: {detail}"}, 502)
        except Exception as exc:
            log(f"错误：{exc}")
            self._json({"error": str(exc)}, 500)


def main():
    for d in (MODELS_DIR, DOCS_DIR, VECTORS_DIR, LOGS_DIR):
        d.mkdir(parents=True, exist_ok=True)
    log("面板启动")
    bind = "0.0.0.0" if _lan_mode() else "127.0.0.1"
    server = ThreadingHTTPServer((bind, PANEL_PORT), Handler)
    print(f"鲸网本地面板：http://{bind}:{PANEL_PORT}")
    server.serve_forever()


if __name__ == "__main__":
    main()
