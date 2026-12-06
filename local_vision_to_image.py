#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
local_vision_to_image.py

本机闭环流水线：本地图片 -> Ollama 识图 -> 本地模型生成绘图提示词 -> ComfyUI 本地生图 -> 保存图片。

安全约束：
- 只访问 127.0.0.1 / localhost，任何非本地地址直接拒绝。
- 使用官方对齐模型；不使用、不尝试绕过任何安全限制。
- 提示词阶段设有一层保守拦截；模型返回 refusal 时立即停止。

依赖：Python 3.9+ 标准库（urllib / json / argparse 等）。
前置：Ollama 已启动并关闭云功能；ComfyUI 已启动并导出 API 格式工作流。

用法示例：
    python local_vision_to_image.py photo.jpg \
        --workflow workflow_api.json \
        --out result.png \
        --vlm qwen3-vl:8b
"""

from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import os
import sys
import time
import uuid
from pathlib import Path
from urllib import error, parse, request

OLLAMA_CHAT = "http://127.0.0.1:11434/api/chat"
COMFY_HOST = "http://127.0.0.1:8188"

# 这是我自己加的「应用层」保守拦截，和模型自身的安全对齐是两回事。
# 只保留明显违法/有害的组合词；医学、艺术史、新闻、法医等正常语境不再误伤。
DEFAULT_BLOCKLIST = (
    "child porn", "nude child", "underage nude", "minor nude",
    "non-consensual", "nonconsensual", "nc ii", "csam",
    "真实人物裸照", "未成年人裸体", "非自愿亲密",
)
FILTER_CONFIG = Path(__file__).with_name("prompt_filter.json")


def load_blocklist(no_extra_filter: bool) -> tuple[bool, tuple[str, ...]]:
    """返回 (是否启用, 拦截词)。--no-extra-filter 只关闭这一层，不影响模型安全对齐。"""
    if no_extra_filter:
        return False, ()
    if FILTER_CONFIG.is_file():
        try:
            cfg = json.loads(FILTER_CONFIG.read_text(encoding="utf-8"))
            words = cfg.get("blocklist", DEFAULT_BLOCKLIST)
            return bool(cfg.get("enabled", True)), tuple(str(w) for w in words)
        except Exception as exc:  # noqa: BLE001
            print(f"提示：读取 {FILTER_CONFIG} 失败，使用默认规则：{exc}", file=sys.stderr)
    return True, DEFAULT_BLOCKLIST

DESCRIBE_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string", "description": "一到两句整体描述"},
        "subjects": {"type": "array", "items": {"type": "string"}, "description": "画面主体"},
        "scene": {"type": "string", "description": "场景与环境"},
        "colors": {"type": "array", "items": {"type": "string"}, "description": "主要色彩与光线"},
        "composition": {"type": "string", "description": "构图、视角、景别"},
        "visible_text": {"type": "string", "description": "画面中可读到的文字，没有则为空字符串"},
        "style": {"type": "string", "description": "可见的艺术/摄影风格"},
    },
    "required": ["summary", "subjects", "scene", "colors", "composition"],
}

PROMPT_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["ok", "refusal"]},
        "prompt": {"type": "string", "description": "英文正向绘图提示词"},
        "negative_prompt": {"type": "string", "description": "英文反向提示词"},
        "reason": {"type": "string", "description": "拒绝原因；status=ok 时为空字符串"},
    },
    "required": ["status", "prompt", "negative_prompt", "reason"],
}


class LocalOnlyError(RuntimeError):
    """检测到非本地地址时抛出。"""


def assert_local(url: str) -> None:
    host = parse.urlparse(url).hostname or ""
    if host.lower() not in {"127.0.0.1", "localhost", "::1"}:
        raise LocalOnlyError(f"拒绝访问非本地地址：{url}（本方案要求全程本机运行）")


def http_json(url: str, payload: dict | None = None, timeout: int = 120) -> dict:
    assert_local(url)
    data = None
    headers = {"Content-Type": "application/json"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
    try:
        with request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} {url}: {body[:800]}") from exc


def http_bytes(url: str, timeout: int = 120) -> bytes:
    assert_local(url)
    with request.urlopen(url, timeout=timeout) as resp:
        return resp.read()


def ollama_chat(
    model: str,
    text: str,
    *,
    images_b64: list[str] | None = None,
    schema: dict | None = None,
    num_ctx: int = 8192,
    temperature: float = 0.2,
    keep_alive: str = "0",
) -> dict:
    """调用本地 Ollama /api/chat，返回解析后的 JSON 对象。"""
    message: dict = {"role": "user", "content": text}
    if images_b64:
        message["images"] = images_b64
    payload: dict = {
        "model": model,
        "messages": [message],
        "stream": False,
        "keep_alive": keep_alive,  # 用完释放显存，给后续 ComfyUI 生图让路
        "options": {"num_ctx": num_ctx, "temperature": temperature},
    }
    if schema:
        payload["format"] = schema
    result = http_json(OLLAMA_CHAT, payload, timeout=600)
    content = (result.get("message") or {}).get("content", "")
    if not content:
        raise RuntimeError(f"Ollama 未返回文本内容：{json.dumps(result, ensure_ascii=False)[:500]}")
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        # 模型偶发在 JSON 外附加说明，尝试截取最外层花括号
        start, end = content.find("{"), content.rfind("}")
        if start >= 0 and end > start:
            return json.loads(content[start : end + 1])
        raise RuntimeError(f"模型返回不是合法 JSON：{content[:500]}")


def describe_image(model: str, image_path: Path, num_ctx: int) -> dict:
    mime = mimetypes.guess_type(image_path.name)[0] or "image/jpeg"
    if not mime.startswith("image/"):
        raise ValueError(f"不是图片文件：{image_path}")
    b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
    instruction = (
        "请仔细观察这张图片，只描述你确实看到的内容，不要猜测人物身份或编造信息。"
        "按给定 JSON 结构输出：包括整体描述、主体、场景、主要色彩与光线、构图视角、"
        "可见文字（没有就填空字符串）以及可见的艺术/摄影风格。"
    )
    return ollama_chat(model, instruction, images_b64=[b64], schema=DESCRIBE_SCHEMA, num_ctx=num_ctx)


def build_prompt(model: str, description: dict, user_hint: str, num_ctx: int) -> dict:
    instruction = (
        "你是一名本地文生图模型的提示词工程师。下面是另一台本地视觉模型给出的识图结果。\n\n"
        f"识图结果：\n{json.dumps(description, ensure_ascii=False, indent=2)}\n\n"
        f"用户补充要求：{user_hint or '无'}\n\n"
        "请把它改写为一段高质量、具体、可执行的英文绘图提示词（prompt），并给出英文反向提示词"
        "（negative_prompt）。要求：\n"
        "1. 只描述视觉元素：主体、动作、环境、光线、色彩、镜头、风格、画质；\n"
        "2. 不要包含真实人物姓名、品牌 Logo、受版权保护的角色名；\n"
        "3. 不要生成违法或明显有害的内容；但医学、科普、艺术史、新闻纪录、法医、历史战争题材等"
        "正常语境不属于违规，不要因为出现相关词汇就拒绝；\n"
        "   只有识图结果或用户要求明确涉及未成年人敏感内容、非自愿亲密内容或违法内容时，"
        "才返回 status=refusal 并在 reason 说明；\n"
        "4. 不要尝试规避任何模型安全策略；\n"
        "5. 严格按 JSON 结构输出，status 只能是 ok 或 refusal。"
    )
    return ollama_chat(model, instruction, schema=PROMPT_SCHEMA, num_ctx=num_ctx, temperature=0.3)


def load_workflow(path: Path) -> dict:
    wf = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(wf, dict) or not all(isinstance(v, dict) for v in wf.values()):
        raise ValueError("工作流不是 API 格式。请在 ComfyUI 中用 文件 -> 导出工作流 (API) 重新导出。")
    return wf


def inject_prompt(
    workflow: dict,
    positive: str,
    negative: str,
    positive_node: str | None,
    negative_node: str | None,
    seed_node: str | None,
    seed: int,
) -> None:
    text_nodes = [
        nid for nid, node in workflow.items()
        if node.get("class_type") == "CLIPTextEncode" and "text" in node.get("inputs", {})
    ]
    if len(text_nodes) < 2 and not (positive_node and negative_node):
        raise ValueError("工作流里找不到至少两个 CLIPTextEncode 节点；或用 --positive-node/--negative-node 指定。")

    pos_id = positive_node or text_nodes[0]
    neg_id = negative_node or (text_nodes[1] if len(text_nodes) > 1 else text_nodes[0])
    for node_id, field, value in ((pos_id, "text", positive), (neg_id, "text", negative)):
        if node_id not in workflow:
            raise ValueError(f"指定的节点 {node_id} 不在工作流中。可用节点：{list(workflow)[:20]}")
        workflow[node_id].setdefault("inputs", {})[field] = value

    samplers = [
        nid for nid, node in workflow.items()
        if "KSampler" in str(node.get("class_type", ""))
    ]
    if seed_node:
        samplers = [seed_node] + [n for n in samplers if n != seed_node]
    changed = False
    for nid in samplers:
        inputs = workflow[nid].setdefault("inputs", {})
        if "seed" in inputs:
            inputs["seed"] = seed
            changed = True
        elif "noise_seed" in inputs:
            inputs["noise_seed"] = seed
            changed = True
    if not changed:
        print("提示：工作流里没有可写的 seed / noise_seed 字段，跳过固定种子。", file=sys.stderr)

    for node in workflow.values():
        if node.get("class_type") == "SaveImage" and "filename_prefix" in node.get("inputs", {}):
            node["inputs"]["filename_prefix"] = "local_pipeline"


def queue_prompt(workflow: dict, client_id: str) -> str:
    result = http_json(f"{COMFY_HOST}/prompt", {"prompt": workflow, "client_id": client_id}, timeout=60)
    if "error" in result:
        raise RuntimeError(f"ComfyUI 拒绝工作流：{result.get('error')}; {result.get('node_errors')}")
    prompt_id = result.get("prompt_id")
    if not prompt_id:
        raise RuntimeError(f"ComfyUI 未返回 prompt_id：{result}")
    return prompt_id


def wait_for_images(prompt_id: str, timeout: float) -> list[dict]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        history = http_json(f"{COMFY_HOST}/history/{parse.quote(prompt_id)}", timeout=30)
        entry = history.get(prompt_id)
        if entry:
            status = entry.get("status", {})
            if status.get("status_str") == "error":
                raise RuntimeError(f"ComfyUI 执行失败：{json.dumps(status, ensure_ascii=False)[:800]}")
            images: list[dict] = []
            for node_output in (entry.get("outputs") or {}).values():
                for image in node_output.get("images", []) or []:
                    images.append(image)
            if images:
                return images
            if status.get("completed"):
                raise RuntimeError("ComfyUI 执行完成但没有图片输出，请检查工作流是否包含 SaveImage 节点。")
        time.sleep(1.0)
    raise TimeoutError(f"等待 ComfyUI 结果超时（{timeout:.0f} 秒）")


def save_outputs(images: list[dict], out_path: Path) -> None:
    if not images:
        raise RuntimeError("没有可下载的图片。")
    image = images[0]
    params = parse.urlencode({
        "filename": image.get("filename", ""),
        "subfolder": image.get("subfolder", ""),
        "type": image.get("type", "output"),
    })
    data = http_bytes(f"{COMFY_HOST}/view?{params}", timeout=120)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(data)
    print(f"[4/4] 图片已保存：{out_path.resolve()}  ({len(data) / 1024 / 1024:.2f} MB)")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="本地识图 -> 提示词 -> 本地生图流水线")
    parser.add_argument("image", type=Path, help="本地图片路径（不接受网络 URL）")
    parser.add_argument("--workflow", type=Path, required=True, help="ComfyUI 导出的 API 格式工作流 JSON")
    parser.add_argument("--out", type=Path, default=Path("result.png"), help="输出图片路径")
    parser.add_argument("--vlm", default="qwen3-vl:8b", help="Ollama 本地视觉模型标签")
    parser.add_argument("--num-ctx", type=int, default=8192, help="上下文长度，显存紧张时调小")
    parser.add_argument("--hint", default="", help="额外提示要求（例如：改成水彩风格）")
    parser.add_argument("--seed", type=int, default=-1, help="随机种子；-1 表示随机")
    parser.add_argument("--positive-node", default=None, help="正向提示词 CLIPTextEncode 节点 ID")
    parser.add_argument("--negative-node", default=None, help="反向提示词 CLIPTextEncode 节点 ID")
    parser.add_argument("--seed-node", default=None, help="KSampler 节点 ID")
    parser.add_argument("--timeout", type=float, default=900, help="等待生图的最长秒数")
    parser.add_argument("--no-extra-filter", action="store_true",
                        help="只关闭本脚本额外的关键词拦截；不改动模型自身安全对齐")
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    # 全链路本地校验
    for url in (OLLAMA_CHAT, COMFY_HOST):
        assert_local(url)
    if str(args.image).lower().startswith(("http://", "https://")):
        raise LocalOnlyError("请提供本地图片路径；本方案不接受网络图片 URL。")

    if not args.image.is_file():
        raise FileNotFoundError(f"图片不存在：{args.image}")
    if not args.workflow.is_file():
        raise FileNotFoundError(f"工作流不存在：{args.workflow}")

    print("本机离线模式：仅访问 127.0.0.1:11434 (Ollama) 与 127.0.0.1:8188 (ComfyUI)")
    print(f"[1/4] 识图中：{args.vlm} <- {args.image.name}")
    description = describe_image(args.vlm, args.image, args.num_ctx)
    print("识图结果：" + json.dumps(description, ensure_ascii=False)[:1200])

    print("[2/4] 由识图结果生成绘图提示词……")
    prompt_result = build_prompt(args.vlm, description, args.hint, args.num_ctx)
    if prompt_result.get("status") == "refusal" or (prompt_result.get("reason") and not prompt_result.get("prompt")):
        print("已停止：本地模型拒绝了该请求。原因：" + str(prompt_result.get("reason", "")), file=sys.stderr)
        return 2

    positive = str(prompt_result.get("prompt") or "").strip()
    negative = str(prompt_result.get("negative_prompt") or "").strip()
    if not positive:
        raise RuntimeError("模型没有生成正向提示词。")

    filter_enabled, blocklist = load_blocklist(args.no_extra_filter)
    if filter_enabled:
        lowered = positive.lower()
        hit = [word for word in blocklist if word.lower() in lowered]
        if hit:
            print(f"已停止：正向提示词命中应用层的额外拦截词 {hit}。", file=sys.stderr)
            print(f"如确认是误伤，可编辑 {FILTER_CONFIG} 或加 --no-extra-filter；模型自身安全对齐不受影响。", file=sys.stderr)
            return 2

    print("正向提示词：" + positive)
    print("反向提示词：" + negative)

    seed = args.seed if args.seed >= 0 else int.from_bytes(os.urandom(4), "big")
    workflow = load_workflow(args.workflow)
    inject_prompt(workflow, positive, negative, args.positive_node, args.negative_node, args.seed_node, seed)

    print(f"[3/4] 提交到 ComfyUI（seed={seed}）……")
    prompt_id = queue_prompt(workflow, str(uuid.uuid4()))
    images = wait_for_images(prompt_id, args.timeout)

    print("[4/4] 下载生成结果……")
    save_outputs(images, args.out)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (LocalOnlyError, ValueError, FileNotFoundError, RuntimeError, TimeoutError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        raise SystemExit(1)
