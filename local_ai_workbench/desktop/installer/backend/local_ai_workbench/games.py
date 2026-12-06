#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""QQ 机器人文字小游戏：状态机完全在代码里，LLM 只负责润色文本。

游戏状态（答案、回合、血量、选项）绝不交给大模型记忆；
本模块只产出「给玩家的事实」和「给 LLM 的润色指令」。
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

STATE_FILE = Path(__file__).resolve().parent / "games_state.json"

# ---------------------------------------------------------------------------
# 海龟汤题库：full=汤底（真相），surface=汤面（题目），qa=判定规则
# 判定用关键词匹配，返回 是/否/无关
# ---------------------------------------------------------------------------
TURTLE_CASES = [
    {
        "surface": "一个男人走进一家餐厅，点了一碗海龟汤。他喝了一口，然后走出餐厅开枪自杀了。为什么？",
        "truth": "他曾在海难中遇难，同伴给他喝的「海龟汤」其实是人肉汤。他获救后喝了真正的海龟汤，发现味道不同，意识到当年喝的是同伴的肉，愧疚自杀。",
        "rules": [
            (["男人", "他", "人"], "是，一个男人。"),
            (["餐厅", "饭店", "店"], "是，在餐厅。"),
            (["海龟", "汤", "味道", "好喝"], "是，他点了海龟汤。"),
            (["自杀", "死", "开枪"], "是，他自杀了。"),
            (["以前", "过去", "之前", "曾经", "往事"], "是，和过去的事有关。"),
            (["朋友", "同伴", "家人", "老婆", "妻子", "孩子"], "是，和同伴有关。"),
            (["遇难", "海难", "船", "沉船", "荒岛", "漂流"], "是，和一次海难有关。"),
            (["人肉", "吃人", "同类", "尸体"], "是，你想到关键了。"),
            (["警察", "复仇", "欠债", "失恋", "疾病", "癌症"], "否，不是这个原因。"),
            (["外星", "魔法", "鬼", "超自然"], "无关，别往那边想。"),
        ],
    },
    {
        "surface": "一个女人看到一则广告后，笑着拨打了上面的电话，然后哭了。为什么？",
        "truth": "广告是寻人启事，她打过去发现是失散多年的孩子。",
        "rules": [
            (["广告", "启事", "报纸"], "是，和广告有关。"),
            (["电话", "拨打", "打"], "是，她打了电话。"),
            (["笑", "开心", "高兴"], "是，一开始是开心的。"),
            (["哭", "伤心", "难过"], "是，后来哭了，但是喜悦的泪。"),
            (["孩子", "儿子", "女儿", "亲人", "家人", "母亲"], "是，和失散的亲人有关。"),
            (["失散", "走丢", "拐", "找不到"], "是，他们曾经失散。"),
            (["骗子", "诈骗", "推销", "骚扰"], "否，不是坏事。"),
            (["死", "去世", "葬礼"], "否，没有人去世。"),
        ],
    },
    {
        "surface": "一个男人站在镜子前笑了笑，然后把镜子砸了。为什么？",
        "truth": "他做了整容手术，镜子里是陌生的自己，他不适应；或者他看到镜中的自己更像敌人。常见版本：他是通缉犯，整容后看到镜子里的新面孔，砸镜子是为了销毁自己过去的影像。（简化判定）",
        "rules": [
            (["镜子", "照", "反射"], "是，和镜子有关。"),
            (["笑", "开心"], "是，他先笑了。"),
            (["砸", "碎", "打坏"], "是，他砸了镜子。"),
            (["整容", "手术", "变脸", "外貌"], "是，和整容有关。"),
            (["陌生", "不认识", "不像自己"], "是，他不认识镜子里的人。"),
            (["通缉", "逃犯", "警察", "犯罪"], "是/否，取决于版本，先当作有关。"),
            (["丑", "难看", "自卑"], "否，不是因为丑。"),
            (["鬼", "吸血鬼", "魔法"], "无关，别想超自然。"),
        ],
    },
]


@dataclass
class GameState:
    kind: str = ""          # "guess" / "turtle"
    data: dict[str, Any] = field(default_factory=dict)


# 每个用户一个游戏状态（持久化到磁盘，重启机器人不丢）
GAMES: dict[str, GameState] = {}


def save_state() -> None:
    """游戏状态写盘（rules 里的 tuple 转 list，读回时兼容）。"""
    try:
        data = {k: {"kind": g.kind, "data": g.data} for k, g in GAMES.items()}
        STATE_FILE.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def load_state() -> None:
    """从磁盘恢复游戏状态。"""
    global GAMES
    try:
        raw = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        GAMES = {k: GameState(kind=v.get("kind", ""), data=v.get("data", {}))
                 for k, v in raw.items()}
    except Exception:  # noqa: BLE001
        GAMES = {}


load_state()


# ---------------------------------------------------------------------------
# 猜数字
# ---------------------------------------------------------------------------
def guess_start(key: str) -> str:
    secret = random.randint(1, 100)
    GAMES[key] = GameState(kind="guess", data={"secret": secret, "tries": 0, "history": []})
    save_state()
    return f"游戏开始！我心里想了一个 1~100 的数字。用「猜 N」告诉我你的猜测～"


def guess_guess(key: str, text: str) -> str:
    g = GAMES.get(key)
    if not g or g.kind != "guess":
        return "你还没开始猜数字哦，发「猜数字」开始。"
    import re
    m = re.search(r"(-?\d+)", text)
    if not m:
        return "请告诉我一个数字，比如「猜 50」。"
    n = int(m.group(1))
    if n < 1 or n > 100:
        return "数字要在 1~100 之间哦。"
    g.data["tries"] += 1
    g.data["history"].append(n)
    save_state()
    secret = g.data["secret"]
    tries = g.data["tries"]
    if n == secret:
        result = f"猜中了！答案就是 {secret}，你用了 {tries} 次。"
        GAMES.pop(key, None)
        save_state()
        return result + " 游戏结束～"
    hint = "大了" if n > secret else "小了"
    return f"{n} {hint}。你已经猜了 {tries} 次，再来？"


# ---------------------------------------------------------------------------
# 海龟汤
# ---------------------------------------------------------------------------
def turtle_start(key: str) -> str:
    case = random.choice(TURTLE_CASES)
    GAMES[key] = GameState(kind="turtle", data={
        "surface": case["surface"], "truth": case["truth"],
        "rules": case["rules"], "asked": 0,
    })
    save_state()
    return f"海龟汤开始！汤面：\n{case['surface']}\n\n你可以问我问题，我只会回答「是」「否」或「无关」。问「结局」揭晓答案。"


def turtle_ask(key: str, question: str) -> str:
    g = GAMES.get(key)
    if not g or g.kind != "turtle":
        return "你还没开始海龟汤哦，发「海龟汤」开始。"
    g.data["asked"] += 1
    save_state()
    q = question.strip()
    if q in ("结局", "答案", "揭晓", "结束", "不玩了"):
        truth = g.data["truth"]
        asked = g.data["asked"]
        GAMES.pop(key, None)
        save_state()
        return f"汤底揭晓：\n{truth}\n\n你一共问了 {asked} 个问题。"
    for keywords, answer in g.data["rules"]:
        if any(k in q for k in keywords):
            return answer
    return "无关，这个问题和真相没关系。"


# ---------------------------------------------------------------------------
# 统一入口
# ---------------------------------------------------------------------------
def handle_game(key: str, text: str) -> tuple[bool, str]:
    """返回 (是否处理了, 给玩家的回复)。"""
    norm = text.strip()
    low = norm.lower()

    if low in ("猜数字", "玩猜数字", "/guess"):
        return True, guess_start(key)
    if low in ("海龟汤", "玩海龟汤", "/turtle"):
        return True, turtle_start(key)
    if low in ("结束游戏", "退出游戏", "不玩了", "/quit") and key in GAMES:
        GAMES.pop(key, None)
        save_state()
        return True, "游戏已结束～"

    # 游戏中：猜数字
    if key in GAMES and GAMES[key].kind == "guess":
        if norm.startswith("猜") or norm.isdigit():
            return True, guess_guess(key, norm)
        # 游戏进行中的其他话，提示在玩游戏
        return True, "我们在玩猜数字哦～用「猜 N」猜，或「结束游戏」退出。"

    # 游戏中：海龟汤
    if key in GAMES and GAMES[key].kind == "turtle":
        return True, turtle_ask(key, norm)

    return False, ""


def is_playing(key: str) -> bool:
    return key in GAMES
