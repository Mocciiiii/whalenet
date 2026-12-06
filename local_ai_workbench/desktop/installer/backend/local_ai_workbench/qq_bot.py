#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""鲸网 QQ 机器人桥接：官方 botpy SDK（WebSocket）↔ 本地鲸网 /api/chat。"""

from __future__ import annotations

import asyncio
import json
import random
import re
import sys
import time
import urllib.request
from collections import defaultdict, deque
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import botpy  # noqa: E402
from botpy.message import C2CMessage, GroupMessage  # noqa: E402
import games  # noqa: E402  游戏状态机（状态在代码里，不交给 LLM）

CONFIG_FILE = ROOT / "qq_bot.json"
LOG_FILE = ROOT / "qq_bot.log"
WORKBENCH_CHAT = "http://127.0.0.1:8765/api/chat"
WORKBENCH_STATUS = "http://127.0.0.1:8765/api/status"
MAX_TURNS = 12
MAX_REPLY = 1400
MAX_INPUT = 2000

# ---------------------------------------------------------------------------
# 常用语快回：命中后直接回复，不走模型，秒回。每种多个说法，随机挑不重复。
# ---------------------------------------------------------------------------
PHRASES: dict[str, list[str]] = {
    "你好": ["嗨～我在呢！", "你好呀，今天想聊点什么？", "哈喽！小鲸鱼待命 🐳", "哟，来啦～"],
    "在吗": ["在的在的，说吧。", "在呢，随时待命。", "嗯？我在，你讲。", "一直都在，不用喊。"],
    "hi": ["嗨！", "Hi～有什么事吗？", "哈喽，我在。", "嗨嗨，说吧～"],
    "早上好": ["早呀，今天也慢慢来～", "早上好！精神点没？", "早安，今天想聊什么？", "早上好呀，醒得挺早嘛。"],
    "晚安": ["晚安，好好睡～", "去睡吧，明天见。", "晚安呀，做个好梦。", "那就到这儿，早点休息。"],
    "谢谢": ["不客气呀～", "跟我还用谢？", "小事儿，别客气。", "嘿嘿，能帮上就好。"],
    "你是谁": ["我是鲸鲸，住在你电脑里的小鲸鱼～", "你电脑里的 AI 伙伴，鲸鲸是也。", "我呀，黑鲸i，一只本地的小鲸鱼。"],
    "你叫什么": ["我叫鲸鲸呀。", "黑鲸i，你也可以叫我鲸鲸。", "鲸鲸，记住啦。"],
    "吃了吗": ["还没呢，我不用吃饭～你呢？", "我不饿，你先吃别饿着。", "我不用吃，倒是你吃饭了吗？"],
    "我饿了": ["那快去吃点东西呀，别饿着。", "饿了就去吃，想吃什么？", "民以食为天，快去填肚子～"],
    "好累": ["累了吧，先歇会儿。", "辛苦了，坐下来缓缓。", "今天是累着了，要不要聊会儿放松下？"],
    "烦死了": ["哎呀，什么事这么烦？说说。", "来，吐槽给我听。", "啧，谁惹你了？"],
    "哈哈": ["笑什么这么开心～", "看你乐的，分享分享？", "嘿嘿，开心就好。"],
    "再见": ["拜拜，下次再聊～", "回头见呀。", "那我先待着，你忙去吧。"],
    "晚点聊": ["好，随时找我。", "行，我在这儿等你。", "没问题，想聊了喊我。"],
    "帮我": ["说说看，什么事？", "没问题，你讲需求。", "来吧，我听着呢。"],
    "讲个笑话": ["问你个事：鲸鱼为什么爱宅着？因为它怕被网（Web）住。🐳", "小鲸鱼今天没准备笑话，但可以先陪你尬聊。", "笑话还在加载中…要不你先讲一个？"],
    "你真笨": ["哼，我这是战略性板载。", "才不笨呢，只是偶尔慢半拍。", "你这么说，我可要傲娇了啊。"],
    "加油": ["一起加油！", "嗯，打起精神来～", "有我陪着你呢。"],
}

# 常用语归一化：去空白和常见标点，方便匹配
_PUNCT = re.compile(r"[\s，。！？、,.!?~～…]+")


def normalize(text: str) -> str:
    return _PUNCT.sub("", text).strip()


# 每种常用语的轮换指针（保证连续多次不重复）
_phrase_cursor: dict[str, int] = defaultdict(int)


HELP_TEXT = (
    "🐳 黑鲸i 功能一览\n"
    "━━━━━━━━━━━━━\n"
    "💬 直接聊天：多轮对话，记得你说过的话\n"
    "🎭 换人设：设置页选 12 种人设（猫娘/鲸鲸/温柔伴侣等）\n"
    "⚡ 常用语：你好/你是谁/晚安/讲笑话…秒回\n"
    "\n🎮 小游戏\n"
    "  猜数字 — 发「猜数字」，然后「猜 50」\n"
    "  海龟汤 — 发「海龟汤」，用是/否提问\n"
    "  结束游戏 — 发「结束游戏」退出\n"
    "\n⌨️ 指令\n"
    "  /help  帮助菜单\n"
    "  /clear 清空对话记忆\n"
    "  /model 查看当前模型\n"
    "━━━━━━━━━━━━━\n"
    "提示：电脑需开机且鲸网在运行哦～"
)


def match_phrase(text: str) -> str | None:
    """命中常用语返回一个随机 replies，否则 None。

    名字类问题（你是谁/你叫什么）动态读当前人设，绝不硬编码，避免和人设自称冲突。
    """
    norm = normalize(text)
    if not norm:
        return None
    if norm in ("你是谁", "你叫什么", "你叫什么名字", "叫什么"):
        name = current_persona_name()
        variants = [
            f"我叫{name}呀。",
            f"我是{name}，你记得我吧？",
            f"{name}呀，说了多少遍啦～",
            f"我嘛，{name}。",
        ]
        idx = _phrase_cursor["__name__"] % len(variants)
        _phrase_cursor["__name__"] += 1
        return variants[idx]
    # 同一语义的多种说法映射到同一组回复
    ALIASES = {"讲笑话": "讲个笑话", "说个笑话": "讲个笑话", "笑话": "讲个笑话"}
    norm = ALIASES.get(norm, norm)
    for key, replies in PHRASES.items():
        if norm == normalize(key):
            idx = _phrase_cursor[key] % len(replies)
            _phrase_cursor[key] += 1
            return replies[idx]
    return None


def log(msg: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    try:
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:  # noqa: BLE001
        pass
    try:
        print(line, flush=True)
    except Exception:  # noqa: BLE001
        pass


def read_config() -> dict:
    try:
        return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _sse_producer(payload: dict, loop, queue) -> None:
    """后台线程：逐块读工作台 SSE，用线程安全方式把事件丢给事件循环。"""
    try:
        stream_payload = dict(payload)
        stream_payload["stream"] = True   # 必须开 SSE，否则后端走非流式一次性返回
        req = urllib.request.Request(
            WORKBENCH_CHAT,
            data=json.dumps(stream_payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST",
        )
        with urllib.request.urlopen(req, timeout=300) as r:
            for raw in r:
                line = raw.decode("utf-8", errors="replace").strip()
                if not line.startswith("data:"):
                    continue
                chunk = line[5:].strip()
                if chunk == "[DONE]":
                    break
                try:
                    ev = json.loads(chunk)
                except Exception:  # noqa: BLE001
                    continue
                typ = ev.get("type", "")
                if typ in ("reasoning", "content"):
                    loop.call_soon_threadsafe(queue.put_nowait, (typ, ev.get("text", "")))
                elif typ == "done":
                    loop.call_soon_threadsafe(queue.put_nowait, ("done", ev.get("model_name", "")))
                elif typ == "error":
                    loop.call_soon_threadsafe(queue.put_nowait, ("error", ev.get("error", "")))
    except Exception as exc:  # noqa: BLE001
        loop.call_soon_threadsafe(queue.put_nowait, ("error", str(exc)))
    loop.call_soon_threadsafe(queue.put_nowait, ("__end__", ""))


async def stream_chat(payload: dict, api, user_id: str, msg_id: str,
                      group_openid: str = "") -> tuple[str, str, int]:
    """流式对话：边收思考链边发 QQ，把进展实时展示给用户。

    QQ 同一 msg_id 最多被动回复 4 次，所以：思考中(1) + 思考片段(2,3) + 正文(4)。
    """
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()
    task = asyncio.create_task(asyncio.to_thread(_sse_producer, payload, loop, queue))

    # seq=1：立刻给用户反馈（DeepSeek 较慢，说明清楚）
    deep = str(payload.get("backend", "")) == "deepseek"
    tip = "思考中…（深度思考模型较慢，约十几秒，会边想边说）" if deep else "思考中…"
    await reply_text(api, user_id, msg_id, tip, group_openid, seq=1)

    reasoning = ""
    content = ""
    shown = 0          # 已发的思考片段数
    model = ""
    CHUNK = 200        # 每累积 200 字发一条思考片段
    try:
        while True:
            typ, text = await queue.get()
            if typ == "__end__":
                break
            if typ == "error":
                raise RuntimeError(text)
            if typ == "done":
                model = text
                continue
            if typ == "reasoning":
                reasoning += text
                if len(reasoning) >= CHUNK and shown < 2:
                    piece = reasoning.strip()
                    await reply_text(api, user_id, msg_id,
                                     f"思考中：{piece}…", group_openid, seq=2 + shown)
                    shown += 1
                    reasoning = ""
            elif typ == "content":
                content += text
        await task
    finally:
        if not task.done():
            task.cancel()
    if not content.strip():
        content = "(没有生成内容)"
    return content.strip(), model, 2 + shown  # 下一条可用序号


def call_workbench(messages: list[dict]) -> tuple[str, str]:
    """调本地工作台，返回 (正文, 实际模型名)。"""
    cfg = read_config()
    backend = str(cfg.get("backend", "text") or "text")
    payload = {
        "backend": backend,
        "messages": messages,
        "temperature": 0.5,
        "max_tokens": 768,
    }
    req = urllib.request.Request(
        WORKBENCH_CHAT,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=300) as r:
        data = json.loads(r.read().decode("utf-8"))
    if data.get("error"):
        raise RuntimeError(data["error"])
    return data.get("content", "") or "(没有生成内容)", data.get("model_name", "")


def workbench_status() -> dict:
    # status 会顺带探测各模型服务端口，可能慢，给足超时；失败时缓存上一次结果，
    # 避免瞬时超时把人设名字打回默认的「鲸鲸」，造成快回和人设自称冲突。
    global _status_cache
    try:
        with urllib.request.urlopen(WORKBENCH_STATUS, timeout=15) as r:
            _status_cache = json.loads(r.read().decode("utf-8"))
    except Exception:  # noqa: BLE001
        pass
    return _status_cache


_status_cache: dict = {}


def current_backend() -> str:
    return workbench_status().get("text_model", "")


def current_persona_name() -> str:
    """从工作台读当前人设名字，快回用它，避免和人设自称冲突。

    persona.name 形如「温柔伴侣·小柔」——前半是类别，后半才是自称的名字。
    """
    p = workbench_status().get("persona") or {}
    name = p.get("name", "") or "鲸鲸"
    if "·" in name:
        return name.split("·", 1)[1]
    return name


SESSIONS: dict[str, deque] = defaultdict(lambda: deque(maxlen=MAX_TURNS * 2))

# QQ 官方会对同一 msg_id 重推多次（网络重试），必须去重，否则一条消息被回复多次，
# 后续回复因 msg_id+msg_seq 重复被服务端丢弃（"消息被去重"）。
SEEN_MSG: dict[str, float] = {}


def is_new_message(msg_id: str) -> bool:
    """同一 msg_id 只处理一次；5 分钟内的重复视为重推。"""
    now = time.time()
    # 清理过期记录，避免无限增长
    if len(SEEN_MSG) > 500:
        for k in [k for k, t in SEEN_MSG.items() if now - t > 300]:
            SEEN_MSG.pop(k, None)
    if msg_id in SEEN_MSG:
        return False
    SEEN_MSG[msg_id] = now
    return True


def get_history(key: str) -> list[dict]:
    return list(SESSIONS[key])


def append_turn(key: str, user_text: str, answer: str) -> None:
    SESSIONS[key].append({"role": "user", "content": user_text})
    SESSIONS[key].append({"role": "assistant", "content": answer})


def split_text(text: str, size: int = MAX_REPLY) -> list[str]:
    out = []
    while len(text) > size:
        cut = text.rfind("\n", 0, size)
        if cut < size // 2:
            cut = size
        out.append(text[:cut])
        text = text[cut:]
    if text:
        out.append(text)
    return out or ["(空)"]


async def reply_text(api, openid: str, msg_id: str, text: str,
                     group_openid: str = "", seq: int = 1) -> None:
    """统一回复：私聊或群聊。同一 msg_id 多次回复需递增 msg_seq。"""
    # 模型（尤其 DeepSeek）常在开头输出换行，QQ 里显示成空行，去掉
    import re
    text = re.sub(r"\n{3,}", "\n\n", text.strip())
    parts = split_text(text)
    content = parts[0]
    if len(parts) > 1:
        content = content[:MAX_REPLY - 60] + "\n…（内容较长，已截断）"
    if group_openid:
        await api.post_group_message(
            group_openid=group_openid, msg_type=0, msg_id=msg_id,
            msg_seq=seq, content=content)
    else:
        await api.post_c2c_message(
            openid=openid, msg_type=0, msg_id=msg_id,
            msg_seq=seq, content=content)


class WhaleBot(botpy.Client):
    async def on_ready(self):
        log(f"机器人已上线：{self.robot.name}（模型：{current_backend() or '未检测'}）")

    async def on_c2c_message_create(self, message: C2CMessage):
        await self._handle(message, is_group=False)

    async def on_group_at_message_create(self, message: GroupMessage):
        await self._handle(message, is_group=True)

    async def _handle(self, message, is_group: bool):
        user_text = (getattr(message, "content", "") or "").strip()
        if not user_text:
            return
        author = getattr(message, "author", None)
        user_id = getattr(author, "user_openid", "") or getattr(author, "id", "") or "unknown"
        group_openid = getattr(message, "group_openid", "") if is_group else ""
        session_key = (group_openid + ":" + user_id) if is_group else user_id
        msg_id = getattr(message, "id", "")
        # QQ 会重推同一 msg_id，去重，否则一条消息被回复多次、后续全被服务端丢弃
        if msg_id and not is_new_message(msg_id):
            log(f"忽略重推消息 {msg_id[:12]}…")
            return
        where = "群" if is_group else "私"
        log(f"收到[{where}] {user_id}：{user_text}")

        # 去掉 @机器人 的提示串
        for attr in ("member_joined_channel", "mentions"):
            try:
                mentions = getattr(message, attr, None) or []
                for m in mentions:
                    bot_id = getattr(m, "bot_id", None) or getattr(m, "id", "")
                    if bot_id:
                        user_text = user_text.replace(f"<@!{bot_id}>", "").strip()
            except Exception:  # noqa: BLE001
                pass

        api = getattr(message, "_api", None) or self.api
        if len(user_text) > MAX_INPUT:
            await reply_text(api, user_id, msg_id, "消息太长了， shorten 一点再发给我吧～", group_openid)
            return

        if user_text in ("/clear", "/清空", "/重置"):
            SESSIONS.pop(session_key, None)
            await reply_text(api, user_id, msg_id, "已清空我们这边的聊天记录 🐳", group_openid)
            return
        if user_text in ("/help", "/帮助", "帮助", "功能"):
            # 先试 markdown 图片式菜单，失败退回纯文字（两种都发保证可见）
            sent_md = False
            try:
                md = {"content": HELP_TEXT}
                if group_openid:
                    await api.post_group_message(group_openid=group_openid, msg_type=2,
                                                 msg_id=msg_id, msg_seq=1, markdown=md)
                else:
                    await api.post_c2c_message(openid=user_id, msg_type=2,
                                               msg_id=msg_id, msg_seq=1, markdown=md)
                sent_md = True
            except Exception:  # noqa: BLE001
                pass
            if not sent_md:
                await reply_text(api, user_id, msg_id, HELP_TEXT, group_openid)
            log(f"菜单[{where}] {user_id}：{'markdown' if sent_md else '文字'}")
            return
        if user_text in ("/model", "/模型"):
            await reply_text(api, user_id, msg_id,
                             f"当前模型：{current_backend() or '未检测'}；人设：{current_persona_name()}",
                             group_openid)
            return

        # 游戏指令：状态在代码里，LLM 不参与记忆
        game_cmd = user_text.strip().lower()
        playing = games.is_playing(session_key)
        is_game_trigger = game_cmd in ("猜数字", "玩猜数字", "/guess", "海龟汤", "玩海龟汤",
                                       "/turtle", "结束游戏", "退出游戏", "不玩了", "/quit")
        is_guess_input = playing and games.GAMES.get(session_key, None) and \
            games.GAMES[session_key].kind == "guess" and \
            (user_text.strip().isdigit() or user_text.strip().startswith("猜"))
        # 猜数字进行中：只有数字/猜X 才当游戏输入，其他话（如"你好"）照常聊天
        # 海龟汤进行中：所有话都当提问（除非是退出指令）
        is_turtle_input = playing and games.GAMES.get(session_key, None) and \
            games.GAMES[session_key].kind == "turtle"
        if is_game_trigger or is_guess_input or is_turtle_input:
            handled, reply = games.handle_game(session_key, user_text)
            if handled:
                await reply_text(api, user_id, msg_id, reply, group_openid)
                log(f"游戏[{where}] {user_id}：{reply[:80]}")
                return

        # 常用语快回：秒回、不走模型
        quick = match_phrase(user_text)
        if quick:
            await reply_text(api, user_id, msg_id, quick, group_openid)
            log(f"快回[{where}] {user_id}：{quick}")
            return

        history = get_history(session_key)
        cfg = read_config()
        backend = str(cfg.get("backend", "text") or "text")
        deep = backend == "deepseek"
        t0 = time.time()
        payload = {
            "backend": backend,
            "messages": history + [{"role": "user", "content": user_text}],
            "temperature": 0.5, "max_tokens": 768,
        }
        seq = 2  # 非流式：思考中占了 1，正文用 2
        try:
            if deep:
                # 流式：思考链边生成边发，用户不用干等
                answer, model, seq = await stream_chat(payload, api, user_id, msg_id, group_openid)
            else:
                await reply_text(api, user_id, msg_id, "思考中…", group_openid, seq=1)
                # 关键：丢到线程里跑，避免同步 HTTP 阻塞 bot 的事件循环
                answer, model = await asyncio.to_thread(call_workbench, payload["messages"])
            append_turn(session_key, user_text, answer)
            cost = time.time() - t0
            log(f"回复[{where}] {user_id}（耗时{cost:.1f}s，模型={model}）：{answer}")
            await reply_text(api, user_id, msg_id, answer, group_openid, seq=seq)
        except Exception as exc:  # noqa: BLE001
            cost = time.time() - t0
            log(f"回复失败（耗时{cost:.1f}s）：{exc}")
            await reply_text(api, user_id, msg_id,
                             f"抱歉，我这边出错了：{exc}\n请确认电脑上鲸网软件正在运行。",
                             group_openid, seq=seq)


def main() -> None:
    cfg = read_config()
    appid = str(cfg.get("appid", "")).strip()
    secret = str(cfg.get("secret", "")).strip()
    if not appid or not secret:
        log("未配置 AppID/Secret，退出。请在设置页填写。")
        return
    intents = botpy.Intents(public_messages=True)
    client = WhaleBot(intents=intents)
    log("正在连接 QQ 官方网关…")
    client.run(appid=appid, secret=secret)


if __name__ == "__main__":
    main()
