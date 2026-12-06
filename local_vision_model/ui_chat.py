#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地对话助手 GUI（美化版）：左侧识图预览，右侧对话，双模型自动切换。仅访问 127.0.0.1。"""

from __future__ import annotations

import os
import sys
import threading
import time
import traceback
from pathlib import Path

if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")

import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter import scrolledtext

from PIL import Image, ImageEnhance, ImageFilter, ImageOps, ImageTk

from one_click_chat import ask, healthy, image_part, start_server

# ---- Design tokens (dark glass over plant background, green accent) ----
BG = "#050806"
CARD = "#0C1512"
INK = "#E8F1EC"
MUTED = "#94A3A0"
ACCENT = "#34D399"
ACCENT_DARK = "#10B981"
ACCENT_SOFT = "#0B3B2E"
LINE = "#1C2A24"
GREEN = "#34D399"
ORANGE = "#FBBF24"
RED = "#F87171"
GRAY = "#4B5B54"
CLOUD = "#0A110E"
BACKGROUND = Path(__file__).with_name("background.jpg")

FONT = "Microsoft YaHei UI"


def round_rect(canvas, x1, y1, x2, y2, r=14, **kw):
    pts = [
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y1 + r,
    ]
    return canvas.create_polygon(*pts, smooth=True, **kw)


class Card(tk.Canvas):
    """圆角白卡片 + 轻阴影，内部用 self.inner 放控件。"""

    def __init__(self, master, pad=14, radius=18, shadow=True, **kw):
        super().__init__(master, highlightthickness=0, bg=BG, **kw)
        self._pad = pad
        self._radius = radius
        self._shadow = shadow
        self.inner = ttk.Frame(self, style="Card.TFrame")
        self._win = self.create_window(0, 0, window=self.inner, anchor="nw")
        self.bind("<Configure>", self._on_configure)

    def _on_configure(self, event):
        w, h = event.width, event.height
        self.delete("card")
        if self._shadow:
            round_rect(self, 0, 4, w - 2, h - 1, self._radius, fill="#000000", tags="card")
        round_rect(self, 0, 0, w - 2, h - 4, self._radius, fill=CARD, outline=LINE, width=1, tags="card")
        self.itemconfig(self._win, width=max(1, w - 2 * self._pad), height=max(1, h - 2 * self._pad))
        self.coords(self._win, self._pad, self._pad)


class RoundButton(tk.Canvas):
    def __init__(self, master, text, command, width=96, height=38,
                 fill=ACCENT, fg="white", bg=CARD, bold=True, font_size=10, **kw):
        super().__init__(master, width=width, height=height, bg=bg, highlightthickness=0, **kw)
        self._btn_w, self._btn_h = width, height
        self._fill = fill
        self._hover = ACCENT_DARK if fill == ACCENT else fill
        self._fg = fg
        self._command = command
        self._enabled = True
        self._rect = round_rect(self, 1, 1, width - 2, height - 2, 11, fill=fill, outline="")
        self._text = self.create_text(width / 2, height / 2, text=text, fill=fg,
                                      font=(FONT, font_size, "bold" if bold else "normal"))
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<Button-1>", self._click)

    def _enter(self, _):
        if self._enabled:
            self.itemconfig(self._rect, fill=self._hover)
            self.config(cursor="hand2")

    def _leave(self, _):
        if self._enabled:
            self.itemconfig(self._rect, fill=self._fill)
            self.config(cursor="")

    def _click(self, _):
        if self._enabled:
            self._command()

    def set_state(self, enabled: bool):
        self._enabled = enabled
        self.itemconfig(self._rect, fill=self._fill if enabled else GRAY)
        self.itemconfig(self._text, fill=self._fg if enabled else "#FFFFFF")
        self.config(cursor="hand2" if enabled else "")


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("本地对话助手 · Qwen3-4B / MiniCPM-V")
        self.geometry("1080x680")
        self.minsize(900, 580)
        self.configure(bg=BG)
        self._bg_label = None
        self._bg_photo = None
        self._bg_last_size = (0, 0)
        self._resize_after = None
        self._setup_background()

        self.image_path: Path | None = None
        self.messages: list[dict] = []
        self.photo_ref = None
        self.server_procs: list = []
        self.busy = False
        self.ready = False
        self.vision_session = False
        self._placeholder = "输入消息，回车发送…"

        self._style()
        self._build()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        if len(sys.argv) > 1:
            candidate = Path(sys.argv[1]).expanduser()
            if candidate.is_file():
                self.image_path = candidate
                self.filename.config(text=candidate.name)
                self._show_preview(candidate)

        threading.Thread(target=self._boot_worker, daemon=True).start()

    # ---------- background ----------
    def _setup_background(self):
        self._bg_label = tk.Label(self, bd=0, highlightthickness=0)
        self._bg_label.place(x=0, y=0, relwidth=1, relheight=1)
        self.bind("<Configure>", self._on_root_resize)

    def _on_root_resize(self, _=None):
        # 防抖：连续 Configure 事件只在停止 250ms 后重绘一次
        if self._resize_after is not None:
            self.after_cancel(self._resize_after)
        self._resize_after = self.after(250, self._update_bg)

    def _update_bg(self):
        w, h = max(self.winfo_width(), 1), max(self.winfo_height(), 1)
        if (w, h) == self._bg_last_size:
            return
        self._bg_last_size = (w, h)
        if not BACKGROUND.is_file():
            self.configure(bg=BG)
            return
        try:
            with Image.open(BACKGROUND) as raw:
                # 放大后从左侧取景，让植物落在窗口右侧留白区，不被卡片挡住
                big = ImageOps.fit(raw.convert("RGB"), (int(w * 1.6), int(h * 1.6)),
                                   method=Image.Resampling.LANCZOS)
                x0 = int((big.width - w) * 0.03)
                y0 = int((big.height - h) * 0.40)
                im = big.crop((x0, y0, x0 + w, y0 + h))
            im = ImageEnhance.Brightness(im).enhance(0.85)
            im = im.filter(ImageFilter.GaussianBlur(0.4))
            self._bg_photo = ImageTk.PhotoImage(im)
            self._bg_label.config(image=self._bg_photo)
            self._bg_label.lower()
        except Exception as exc:  # noqa: BLE001
            print(f"背景加载失败：{exc}", file=sys.stderr)

    # ---------- style & layout ----------
    def _style(self):
        st = ttk.Style(self)
        st.theme_use("clam")
        st.configure("TFrame", background=CARD)
        st.configure("Card.TFrame", background=CARD)
        st.configure("TLabel", background=CARD, foreground=INK, font=(FONT, 10))
        st.configure("Muted.TLabel", background=CARD, foreground=MUTED, font=(FONT, 9))
        st.configure("Title.TLabel", background=CARD, foreground=INK, font=(FONT, 15, "bold"))
        st.configure("TEntry", font=(FONT, 11), padding=10, foreground=INK,
                     fieldbackground=CLOUD, bordercolor="#334155", relief="flat")
        st.map("TEntry", fieldbackground=[("focus", "#0D1B16")])
        st.configure("TCombobox", font=(FONT, 10), padding=5, fieldbackground=CLOUD,
                     foreground=INK, bordercolor="#334155", arrowcolor=MUTED)

    def _build(self):
        # Header（直接放在 root 上，让背景图透出来）
        header = Card(self, height=72, pad=12)
        header.place(relx=0.025, rely=0.035, relwidth=0.74, height=72)
        h = header.inner
        logo = tk.Canvas(h, width=46, height=46, bg=CARD, highlightthickness=0)
        logo.pack(side="left", padx=(2, 12))
        round_rect(logo, 1, 1, 44, 44, 14, fill=ACCENT_SOFT, outline="")
        logo.create_text(23, 23, text="🐳", font=("Segoe UI Emoji", 20))

        titles = ttk.Frame(h, style="Card.TFrame")
        titles.pack(side="left")
        ttk.Label(titles, text="本地对话助手", style="Title.TLabel").pack(anchor="w")
        ttk.Label(titles, text="Qwen3-4B 对话 · MiniCPM-V 识图 · 全部在本机运行",
                  style="Muted.TLabel").pack(anchor="w", pady=(2, 0))

        right = ttk.Frame(h, style="Card.TFrame")
        right.pack(side="right")
        ttk.Label(right, text="模式", style="Muted.TLabel").pack(side="left", padx=(0, 6))
        self.mode = ttk.Combobox(right, values=["自动", "纯对话", "识图"], state="readonly", width=7)
        self.mode.set("自动")
        self.mode.pack(side="left")
        self.dot = tk.Canvas(right, width=12, height=12, bg=CARD, highlightthickness=0)
        self.dot.pack(side="left", padx=(16, 5))
        self.dot_id = self.dot.create_oval(2, 2, 10, 10, fill=GRAY, outline="")
        self.status = ttk.Label(right, text="服务启动中…", style="Muted.TLabel")
        self.status.pack(side="left")

        # Left card
        left = Card(self, pad=16)
        left.place(relx=0.025, rely=0.155, relwidth=0.20, relheight=0.80)
        inner_l = left.inner
        ttk.Label(inner_l, text="识图图片", style="Title.TLabel").pack(anchor="w", pady=(0, 12))

        self.preview = tk.Canvas(inner_l, width=180, height=180, bg=CLOUD, highlightthickness=0)
        self.preview.pack(pady=(0, 12))
        self._draw_preview_placeholder()

        RoundButton(inner_l, "选择图片…", self._choose_image, width=180, height=38,
                    fill=ACCENT, fg="white").pack(pady=(0, 10))
        self.filename = ttk.Label(inner_l, text="未选择文件", style="Muted.TLabel",
                                  wraplength=170, justify="center")
        self.filename.pack(fill="x")
        ttk.Label(inner_l, text="图片只在本地处理，不会上传。", style="Muted.TLabel",
                  justify="center").pack(side="bottom", pady=(18, 0))

        # Right card
        right_card = Card(self, pad=16)
        right_card.place(relx=0.245, rely=0.155, relwidth=0.515, relheight=0.80)
        inner_r = right_card.inner
        ttk.Label(inner_r, text="对话", style="Title.TLabel").pack(anchor="w", pady=(0, 10))

        self.chat = scrolledtext.ScrolledText(
            inner_r, wrap="word", font=(FONT, 11), bg=CLOUD, fg=INK,
            relief="flat", bd=0, highlightthickness=0, padx=14, pady=12, state="disabled",
        )
        self.chat.tag_config("user", background=ACCENT_SOFT, foreground="#D1FAE5",
                             lmargin1=12, lmargin2=12, rmargin=12, spacing1=8, spacing3=8)
        self.chat.tag_config("model", background="#111C17", foreground=INK,
                             lmargin1=12, lmargin2=12, rmargin=12, spacing1=8, spacing3=8)
        self.chat.tag_config("sys", foreground=MUTED, spacing1=4, spacing3=4)
        self.chat.pack(fill="both", expand=True)

        bottom = ttk.Frame(inner_r, style="Card.TFrame")
        bottom.pack(fill="x", pady=(12, 0))
        self.entry = ttk.Entry(bottom)
        self.entry.pack(side="left", fill="x", expand=True, padx=(0, 10), ipady=6)
        self.entry.insert(0, self._placeholder)
        self.entry.config(foreground=MUTED)
        self.entry.bind("<FocusIn>", self._entry_in)
        self.entry.bind("<FocusOut>", self._entry_out)
        self.entry.bind("<Return>", lambda _: self._send())
        self.send_btn = RoundButton(bottom, "发送", self._send, width=88, height=40)
        self.send_btn.pack(side="left", padx=(0, 8))
        RoundButton(bottom, "清空", self._clear, width=72, height=40,
                    fill="#1A2A23", fg=MUTED, bold=False).pack(side="left")

        self._append_sys("正在加载对话模型，请稍候…")

    def _draw_preview_placeholder(self):
        self.preview.delete("all")
        round_rect(self.preview, 1, 1, 178, 178, 16, fill=CLOUD, outline=LINE, width=1)
        self.preview.create_text(90, 78, text="🐳", font=("Segoe UI Emoji", 26), fill="#4B6B5D")
        self.preview.create_text(90, 120, text="选一张图片开始识图", fill=MUTED, font=(FONT, 9))

    def _entry_in(self, _):
        if self.entry.get() == self._placeholder:
            self.entry.delete(0, "end")
            self.entry.config(foreground=INK)

    def _entry_out(self, _):
        if not self.entry.get().strip():
            self.entry.insert(0, self._placeholder)
            self.entry.config(foreground=MUTED)

    # ---------- service ----------
    def _set_status(self, text, color=GRAY):
        self.dot.itemconfig(self.dot_id, fill=color)
        self.status.config(text=text)

    def _boot_worker(self):
        try:
            proc = start_server("text")
            self.after(0, lambda: self._on_ready(proc))
        except Exception as exc:  # noqa: BLE001
            msg = str(exc)
            self.after(0, lambda: self._on_boot_error(msg))

    def _on_ready(self, proc):
        if proc is not None:
            self.server_procs.append(proc)
        self.ready = True
        self._set_status("对话模型已就绪", GREEN)
        self._append_sys("对话模型已就绪，直接输入就能聊。")
        self.entry.focus_set()

    def _add_proc(self, proc):
        if proc is not None:
            self.server_procs.append(proc)

    def _on_boot_error(self, msg):
        self._set_status("启动失败", RED)
        self._append_sys(f"启动失败：{msg}")
        messagebox.showerror("启动失败", msg)

    # ---------- image ----------
    def _choose_image(self):
        path = filedialog.askopenfilename(
            title="选择图片",
            filetypes=[("图片文件", "*.png *.jpg *.jpeg *.bmp *.gif *.webp"), ("所有文件", "*.*")],
        )
        if not path:
            return
        if self.messages:
            self._clear()
            self._append_sys("已选择新图片，对话已清空。")
        self.image_path = Path(path)
        self.vision_session = False
        self.filename.config(text=self.image_path.name)
        self._show_preview(self.image_path)

    def _show_preview(self, path: Path):
        try:
            with Image.open(path) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                im.thumbnail((162, 162), Image.Resampling.LANCZOS)
                if im.width < 150 or im.height < 150:
                    scale = min(162 / im.width, 162 / im.height)
                    im = im.resize((int(im.width * scale), int(im.height * scale)), Image.Resampling.LANCZOS)
                self.photo_ref = ImageTk.PhotoImage(im)
            self.preview.delete("all")
            round_rect(self.preview, 1, 1, 178, 178, 16, fill=CLOUD, outline=LINE, width=1)
            self.preview.create_image(90, 90, image=self.photo_ref)
        except Exception as exc:  # noqa: BLE001
            self.preview.delete("all")
            round_rect(self.preview, 1, 1, 178, 178, 16, fill=CLOUD, outline=RED, width=1)
            self.preview.create_text(90, 90, text=f"预览失败\n{exc}", fill=RED, font=(FONT, 9))

    # ---------- chat ----------
    def _append(self, who: str, text: str, tag: str):
        self.chat.config(state="normal")
        self.chat.insert("end", f"{who}：{text}\n\n", tag)
        self.chat.see("end")
        self.chat.config(state="disabled")

    def _append_sys(self, text: str):
        self._append("系统", text, "sys")

    def _append_elapsed(self, elapsed: float):
        label = f"思考 {elapsed * 1000:.0f} 毫秒" if elapsed < 1 else f"思考 {elapsed:.1f} 秒"
        self.chat.config(state="normal")
        self.chat.insert("end", f"    {label}\n", "sys")
        self.chat.see("end")
        self.chat.config(state="disabled")

    def _send(self):
        if self.busy:
            return
        text = self.entry.get().strip()
        if not text or text == self._placeholder:
            return
        if not self.ready:
            messagebox.showinfo("请稍等", "模型还在加载，等状态变成绿色再问。")
            return

        mode = self.mode.get()
        use_vision = (
            mode == "识图"
            or (mode == "自动" and (self.vision_session or (self.image_path is not None and not self.messages)))
        )
        if use_vision:
            self.vision_session = True

        if not self.messages and use_vision and self.image_path:
            content = [image_part(self.image_path), {"type": "text", "text": text}]
        else:
            content = text
        self.messages.append({"role": "user", "content": content})

        self._append("你", text, "user")
        self.entry.delete(0, "end")
        self.entry.config(foreground=INK)
        self.busy = True
        self.send_btn.set_state(False)
        self._set_status("识图模型准备中…" if use_vision and not healthy("vision") else "模型回答中…", ORANGE)

        history = list(self.messages)
        threading.Thread(target=self._ask_worker, args=(history, use_vision), daemon=True).start()

    def _ask_worker(self, history, use_vision):
        t0 = time.monotonic()
        try:
            if use_vision and not healthy("vision"):
                proc = start_server("vision")
                self.after(0, lambda: self._add_proc(proc))
            answer = ask(history, use_vision=use_vision)
            elapsed = time.monotonic() - t0
            self.after(0, lambda: self._on_answer(answer, None, elapsed))
        except Exception as exc:  # noqa: BLE001
            msg = f"{exc}\n{traceback.format_exc(limit=1)}"
            self.after(0, lambda: self._on_answer(None, msg, time.monotonic() - t0))

    def _on_answer(self, answer, error, elapsed=0):
        self.busy = False
        self.send_btn.set_state(True)
        if error:
            self._set_status("请求出错", RED)
            self._append_sys(f"出错了：{error}")
            if self.messages and self.messages[-1]["role"] == "user":
                self.messages.pop()
            return
        self._set_status("识图模型已就绪" if self.vision_session else "对话模型已就绪", GREEN)
        self.messages.append({"role": "assistant", "content": answer})
        self._append("模型", answer, "model")
        if elapsed > 0:
            self._append_elapsed(elapsed)

    def _clear(self):
        self.messages.clear()
        self.chat.config(state="normal")
        self.chat.delete("1.0", "end")
        self.chat.config(state="disabled")
        self._append_sys("对话已清空。")

    def _on_close(self):
        for proc in self.server_procs:
            try:
                proc.terminate()
                proc.wait(timeout=8)
            except Exception:  # noqa: BLE001
                proc.kill()
        self.destroy()


def main():
    App().mainloop()


if __name__ == "__main__":
    main()
