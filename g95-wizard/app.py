#!/usr/bin/env python3
"""G95 工具箱 — 首次安装向导 + 24 槽 LUT 管理（customtkinter）。

Run:  python g95-wizard/app.py
Test: python g95-wizard/app.py --selftest
"""
from __future__ import annotations

import os
import queue
import sys
import tempfile
import threading
import traceback
import webbrowser

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "g95-tools"))

# PyInstaller --windowed sets sys.stdout/sys.stderr to None; print() would fail.
if sys.stdout is None or sys.stderr is None:
    _log = open(os.path.join(tempfile.gettempdir(), "G95Wizard_stdout.log"),
                "a", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = _log
    if sys.stderr is None:
        sys.stderr = _log

if "--uninstall" in sys.argv:
    # Handle uninstall before importing customtkinter: CTk registers custom
    # font files from the install folder, and Windows may keep them locked
    # even after exit, which would stop the self-delete from removing them.
    import install_common as _IC
    from tkinter import messagebox as _mb
    if not _mb.askyesno("卸载 G95 工具箱",
                        "确定要卸载 G95 工具箱吗？\n"
                        "已写到 SD 卡上的插件/LUT 不会被删除。"):
        sys.exit(1)
    _IC.remove_shortcuts()
    _IC.remove_uninstall_registry()
    _target = (os.path.dirname(sys.executable)
               if getattr(sys, "frozen", False) else _IC.default_install_dir())
    _IC.schedule_self_delete(_target)
    _mb.showinfo("已卸载", "G95 工具箱已卸载。")
    sys.exit(0)

try:
    import customtkinter as ctk
    from tkinter import BooleanVar, filedialog, messagebox, ttk
except Exception as e:  # pragma: no cover
    print("需要 customtkinter：pip install customtkinter")
    raise

import core
import luts

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

BG = "#0f1216"
CARD = "#171c22"
CARD2 = "#1e252d"
TEXT = "#e6edf3"
MUTED = "#8b949e"
ACCENT = "#3b82f6"
OK = "#22c55e"
WARN = "#f59e0b"
ERR = "#ef4444"
FONT = "Microsoft YaHei UI"

# 只放“下载入口”，不把别人的 LUT 文件打进安装包。
# 只收录许可证明确允许再分发的项目；没有 LICENSE 的一律不收录。
LUT_SOURCES = [
    {
        "name": "YahiaAngelo / Film-Luts",
        "license": "MIT",
        "tag": "胶片模拟",
        "url": "https://github.com/YahiaAngelo/Film-Luts",
        "desc": "社区做的胶片模拟 LUT 合集（柯达 2383、Ektachrome、富士、黑白等）。",
        "note": "已实测 Kodak 2383 13³ 转换；这是社区模拟版，不是柯达官方 LUT。",
    },
    {
        "name": "frxncyyy / NOVA (G85)",
        "license": "MIT",
        "tag": "内置 326 LUT",
        "url": "https://github.com/frxncyyy/nova",
        "desc": "G85 / GX80 的 NOVA 固件项目，内含 326 条 LUT；软件已经带上，不用下载。",
        "note": "MIT + Commons Clause：免费使用/发布可以，不能售卖；不是松下官方。",
    },
]


# ---------------------------------------------------------------- 界面小部件
# 规则（2026-12-28 用户要求）：关键提示常显，不关键的说明才收起来。
#   · 会做错 / 有风险 / 是下一步前提的话 → 直接写在页面上（压到 1–2 行）。
#   · 某个按钮的补充解释 → 放到按钮旁的 ⓘ（InfoTip）。
#   · 成段的教程、对照、许可证 → 放到「帮助 / 说明」页，页面底部只留一行跳转。


class InfoTip:
    """按钮里的 ⓘ：鼠标移上去或点一下才出现的说明。

    放“不关键”的解释：查找范围、文件名说明、会覆盖哪些文件、名词等。
    默认贴在**上一个按钮的右端内部**（像按钮自带的一个小标记），不再单独占一个圆钮；
    前面不是按钮时（标题旁）才退化成独立小圆钮。同一时间只开一个气泡；换页时自动关闭。
    """

    _open = None
    SIZE = 20

    def __init__(self, master, text: str, width: int = 360, warn: bool = False,
                 inline=None):
        self.text = text
        self.width = width
        self.warn = warn
        self.win = None
        self._timer = None
        self.host = None
        if inline is not False:
            for get in (master.pack_slaves, master.grid_slaves):
                try:
                    slaves = [w for w in get()]
                except Exception:
                    slaves = []
                if slaves:
                    btns = [w for w in slaves if isinstance(w, ctk.CTkButton)
                            and not hasattr(w, "_inline_tip")]
                    if btns:
                        self.host = btns[-1]
                    break
        self.inline = self.host is not None
        # 用 Label 而不是 Button：按钮会按文字把宽度撑到 35px，压住按钮自己的字。
        self.btn = ctk.CTkLabel(
            master if self.host is None else self.host,
            text="ⓘ", width=self.SIZE, height=self.SIZE,
            fg_color="transparent" if self.host is None else CARD2,
            text_color=MUTED, font=ctk.CTkFont(FONT, 13))
        self.btn._tip = self
        self.btn.bind("<Button-1>", lambda _e: self.toggle(), add="+")
        self.btn.bind("<Enter>", self._enter, add="+")
        self.btn.bind("<Leave>", self._leave, add="+")
        if self.inline:
            self.host._inline_tip = self
            self._bg_normal, self._bg_hover = self._host_colors()
            try:
                enabled = "disabled" not in str(self.host.cget("state"))
            except Exception:
                enabled = True
            self._icon_colors(enabled=enabled)
            self.btn.place(relx=1.0, rely=0.5, x=-6, anchor="e")
            # 指针进出宿主按钮时，把图标底色一起换掉，看不出拼贴。
            self.host._canvas.bind("<Enter>", lambda _e: self._hover_host(True), add="+")
            self.host._canvas.bind("<Leave>", lambda _e: self._hover_host(False), add="+")
            self.host.after_idle(lambda: self._widen(self.host))

    # -- placement -------------------------------------------------------
    def pack(self, **kw):
        if not self.inline:
            self.btn.pack(**kw)
        return self

    def grid(self, **kw):
        if not self.inline:
            self.btn.grid(**kw)
        return self

    def _host_colors(self):
        """宿主的正常/悬停底色（和按钮本身一致，图标才不会出现一块异色）。"""
        host = self.host

        def color(name, fallback):
            try:
                value = host.cget(name)
            except Exception:
                return fallback
            try:                       # CTk 的 fg_color 可能是 (浅色, 深色) 两个值
                value = host._apply_appearance_mode(value)
            except Exception:
                pass
            if isinstance(value, (list, tuple)):
                value = value[-1]
            return value if isinstance(value, str) and value not in ("", "transparent")                 else fallback

        normal = color("fg_color", CARD2)
        hover = color("hover_color", normal)
        return normal, hover

    def _icon_colors(self, enabled: bool = True):
        if self.host is None:
            return
        if not enabled:
            fg, text = "#242b33", "#6b7480"
        else:
            fg = self._bg_normal
            text = "#ffffff" if getattr(self.host, "_primary", False) or                 getattr(self.host, "_danger", False) else "#aeb9c5"
        try:
            self.btn.configure(fg_color=fg, text_color=text)
        except Exception:
            pass

    def _hover_host(self, on: bool):
        if self.host is None:
            return
        try:
            disabled = "disabled" in str(self.host.cget("state"))
        except Exception:
            disabled = False
        bg = "#242b33" if disabled else (self._bg_hover if on else self._bg_normal)
        try:
            self.btn.configure(fg_color=bg)
        except Exception:
            pass

    def set_host_enabled(self, enabled: bool):
        if not self.inline:
            return
        if enabled:
            self._bg_normal, self._bg_hover = self._host_colors()
        self._icon_colors(enabled)
        self.host.after_idle(lambda: self._widen(self.host))

    def _widen(self, host):
        """给按钮留出图标的位置：文字居中，右侧要空出 2×(图标+边距) 才不会压字。"""
        try:
            host.update_idletasks()
            scale = ctk.ScalingTracker.get_window_scaling(host) or 1.0
            tw = host._text_label.winfo_reqwidth() / scale
            need = int(tw + 2 * (self.SIZE + 11))
            if int(getattr(host, "_desired_width", 0)) < need:
                host.configure(width=need)
        except Exception:
            pass

    # -- hover / toggle --------------------------------------------------
    def _cancel(self):
        if self._timer is not None:
            try:
                self.btn.after_cancel(self._timer)
            except Exception:
                pass
            self._timer = None

    def _enter(self, _e=None):
        self._cancel()
        self._timer = self.btn.after(350, self.show)

    def _leave(self, _e=None):
        self._cancel()
        self._timer = self.btn.after(250, self.hide)

    def toggle(self):
        if self.win is not None and self.win.winfo_exists():
            self.hide()
        else:
            self.show()

    def show(self):
        InfoTip.close_all()
        self._cancel()
        try:
            bx, by = self.btn.winfo_rootx(), self.btn.winfo_rooty()
            bh = self.btn.winfo_height()
        except Exception:
            return
        win = ctk.CTkToplevel(self.btn)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(fg_color="#0b0f13")
        scale = ctk.ScalingTracker.get_window_scaling(win) or 1.0
        box = ctk.CTkFrame(win, fg_color="#0b0f13", corner_radius=8,
                           border_width=1, border_color="#3a4550")
        box.pack(fill="both", expand=True)
        lbl = ctk.CTkLabel(box, text=self.text, wraplength=int((self.width - 30) / scale),
                           justify="left", anchor="w",
                           text_color=WARN if self.warn else TEXT,
                           font=ctk.CTkFont(FONT, 12))
        lbl.pack(anchor="w", padx=14, pady=10)
        for w in (win, box, lbl):
            w.bind("<Leave>", lambda _e: self._leave(), add="+")
            w.bind("<Button-1>", lambda _e: self.hide(), add="+")
        win.update_idletasks()
        h = win.winfo_reqheight()

        # 气泡限制在软件窗口里：不再盖住底部按钮栏，也不会跑出屏幕。
        top = self.btn.winfo_toplevel()
        try:
            wx, wy = top.winfo_rootx(), top.winfo_rooty()
            ww, wh = top.winfo_width(), top.winfo_height()
        except Exception:
            wx = wy = 0
            ww, wh = win.winfo_screenwidth(), win.winfo_screenheight()
        if self.inline and self.host is not None:
            ax, ay = self.host.winfo_rootx(), self.host.winfo_rooty()
            aw, ah = self.host.winfo_width(), self.host.winfo_height()
            x = ax + aw - self.width          # 气泡右边缘和按钮右边缘对齐
        else:
            ax, ay, aw, ah = bx, by, 0, bh
            x = bx - 10
        x = max(wx + 8, min(x, wx + ww - self.width - 8))
        y = ay + ah + 6
        if y + h > wy + wh - 8:
            y = ay - h - 6                    # 下面放不下就放到按钮上方
        y = max(wy + 8, y)
        win.geometry(f"{self.width}x{h}+{x}+{y}")
        self.win = win
        InfoTip._open = self

    def hide(self):
        self._cancel()
        win, self.win = self.win, None
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass
        if InfoTip._open is self:
            InfoTip._open = None

    @classmethod
    def close_all(cls):
        if cls._open is not None:
            cls._open.hide()


class Fold:
    """折叠区：标题行常显，内容默认收起，点标题展开 / 收起。"""

    def __init__(self, master, title: str, open_: bool = False, fg_color: str = CARD,
                 size: int = 13, pad: int = 4):
        self._title = title
        self._pad = pad
        self.is_open = None
        self.box = ctk.CTkFrame(master, fg_color=fg_color, corner_radius=12)
        self.box._fold = self      # lets audits / tests find folds by their box
        self.head = ctk.CTkButton(
            self.box, text=title, anchor="w", height=38,
            fg_color="transparent", hover_color="#222a33", text_color=TEXT,
            font=ctk.CTkFont(FONT, size, "bold"), command=self.toggle)
        self.head.pack(fill="x", padx=pad, pady=(2, 0))
        self.body = ctk.CTkFrame(self.box, fg_color="transparent")
        self.set_open(open_)

    def set_open(self, on: bool):
        on = bool(on)
        if on == self.is_open:
            return
        self.is_open = on
        self.head.configure(text=("▾ " if on else "▸ ") + self._title)
        if on:
            self.body.pack(fill="x", padx=self._pad + 4, pady=(0, 6))
        else:
            self.body.pack_forget()

    def toggle(self):
        self.set_open(not self.is_open)


def link_btn(master, text: str, command, color: str = MUTED, size: int = 11):
    """一行小字的跳转按钮（“详细说明 ›”）。"""
    return ctk.CTkButton(
        master, text=text, anchor="w", height=28, fg_color="transparent",
        hover_color=CARD2, text_color=color, font=ctk.CTkFont(FONT, size),
        command=command)


def key_line(master, text: str, color: str = TEXT, size: int = 13,
             pady=(0, 6), padx: int = 18, bold: bool = True):
    """关键提示：一句话说清“现在做什么”，常显。"""
    lbl = ctk.CTkLabel(master, text=text, text_color=color, justify="left",
                       anchor="w", wraplength=660,
                       font=ctk.CTkFont(FONT, size, "bold" if bold else "normal"))
    lbl.pack(fill="x", padx=padx, pady=pady)
    return lbl


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("G95 工具箱 — 首次安装 / LUT 管理")
        # 适配高 DPI/小屏：窗口不要超出可用屏幕，否则底部按钮会被任务栏盖住。
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        scale = ctk.ScalingTracker.get_window_scaling(self) or 1.0
        avail_w, avail_h = int(sw / scale), int(sh / scale)
        win_w = min(1200, max(960, avail_w - 20))
        win_h = min(1000, max(600, avail_h - 40))
        self.geometry(f"{win_w}x{win_h}")
        self.minsize(min(1000, win_w), min(640, win_h))
        self.configure(fg_color=BG)

        self.cards = []
        self.card_root = ""
        self.official = ""
        self.official_found = {"path": "", "scanned": [], "candidates": []}
        self.camera_version = ""
        self.camera = None
        self.slots = [luts.unused_slot(i) for i in range(luts.SLOTS)]
        self.card_slots = []
        self.draft_active = False
        self.just_written = False
        self.pack_source = "default"
        self.step = 0
        self.install_done: set[int] = set()
        self.log_open = False
        self.builtin_autoload_tried = False
        self.rescue_path = ""
        self.rescue_mode = ""
        self.rescue_done = False
        self.base_card_root = ""
        self.arm_written = False
        self.card_in_camera_var = BooleanVar(master=self, value=False)
        self.install_busy = False
        self._official_q: queue.Queue = queue.Queue()
        self._official_scanning = False
        self._active_workers = 0
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self._style()
        self._build()
        self.show_page("home")
        # Do not block the first paint; card scan runs after the window appears.
        self.after(50, self.refresh_cards)
        self.after(100, self._poll_official_q)

    # ------------------------------------------------------------------ UI
    def _style(self):
        ctk.set_appearance_mode("dark")

    def show_log(self, on: bool):
        self.log_open = bool(on)
        if self.log_open:
            self.log_frame.grid()
        else:
            self.log_frame.grid_remove()

    def set_hint(self, text: str, color: str = MUTED):
        try:
            self.hint.configure(text=text, text_color=color)
        except Exception:
            pass

    def style_action_btn(self, btn, primary: bool = False, danger: bool = False):
        btn._primary = primary
        btn._danger = danger
        btn._on_fg = ERR if danger else (ACCENT if primary else CARD2)
        btn._on_hover = "#dc2626" if danger else ("#2563eb" if primary else "#2a3440")
        btn._on_text = "#ffffff" if (primary or danger) else TEXT

    def set_action_btn(self, btn, enabled: bool):
        if enabled:
            btn.configure(state="normal", fg_color=getattr(btn, "_on_fg", ACCENT),
                          hover_color=getattr(btn, "_on_hover", "#2563eb"),
                          text_color=getattr(btn, "_on_text", "#ffffff"))
        else:
            btn.configure(state="disabled", fg_color="#242b33",
                          hover_color="#242b33", text_color_disabled="#5f6a76")
        tip = getattr(btn, "_inline_tip", None)
        if tip is not None:
            tip.set_host_enabled(enabled)

    def refresh_status(self):
        """Update the always-visible firmware / SD card / camera chips."""
        btns = getattr(self, "status_btns", {})
        if not btns:
            return
        off = bool(self.official or self.official_found.get("path"))
        btns["official"].configure(
            text="● 固件：已就绪" if off else "● 固件：未找到",
            text_color=OK if off else MUTED)
        if self.card_root:
            root = self.card_root.rstrip("\\/")
            btns["card"].configure(text=f"● SD 卡：{root}", text_color=OK)
        else:
            btns["card"].configure(text="● SD 卡：未插入", text_color=MUTED)
        btns["cam"].configure(
            text="● 相机：在线" if self.camera else "● 相机：未连接",
            text_color=OK if self.camera else MUTED)

    def _build(self):
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        side = ctk.CTkFrame(self, width=230, corner_radius=0, fg_color="#0b0e12")
        side.grid(row=0, column=0, sticky="nsw")
        side.grid_propagate(False)
        ctk.CTkLabel(side, text="G95", text_color=TEXT,
                     font=ctk.CTkFont(FONT, 30, "bold")).pack(anchor="w", padx=22, pady=(24, 0))
        ctk.CTkLabel(side, text="工具箱", text_color=MUTED,
                     font=ctk.CTkFont(FONT, 13)).pack(anchor="w", padx=22, pady=(0, 24))
        self.nav = {}
        for key, label in (("home", "开始"), ("install", "首次安装"),
                           ("luts", "LUT 管理"), ("camera", "相机怎么用"),
                           ("resources", "LUT 来源"),
                           ("plugin", "插件更新"),
                           ("rescue", "救砖 / 恢复原厂"),
                           ("help", "帮助 / 说明")):
            b = ctk.CTkButton(side, text=label, anchor="w", height=38,
                              fg_color="transparent", hover_color=CARD2,
                              text_color=MUTED, font=ctk.CTkFont(FONT, 14),
                              command=lambda k=key: self.show_page(k))
            b.pack(fill="x", padx=12, pady=3)
            self.nav[key] = b

        right = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        right.grid(row=0, column=1, sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(1, weight=1)

        top = ctk.CTkFrame(right, fg_color="transparent")
        top.grid(row=0, column=0, sticky="we", padx=24, pady=(16, 4))
        head = ctk.CTkFrame(top, fg_color="transparent")
        head.pack(side="left", fill="x", expand=True)
        self.page_title = ctk.CTkLabel(head, text="", text_color=TEXT,
                                       font=ctk.CTkFont(FONT, 22, "bold"))
        self.page_title.pack(anchor="w")
        self.page_sub = ctk.CTkLabel(head, text="", text_color=MUTED,
                                     font=ctk.CTkFont(FONT, 12))
        self.page_sub.pack(anchor="w", pady=(2, 0))

        # 常驻状态栏：不管在哪个页面，都能看到固件/SD 卡/相机是否就绪。
        status = ctk.CTkFrame(top, fg_color="transparent")
        status.pack(side="right", anchor="n")
        self.status_btns: dict[str, ctk.CTkButton] = {}
        for key, cmd in (("official", self.auto_find_official),
                         ("card", self.refresh_cards),
                         ("cam", lambda: (self.show_page("install"),
                                          self.show_step(2)))):
            b = ctk.CTkButton(status, text="● 检查中", width=132, height=30,
                              fg_color=CARD, hover_color=CARD2,
                              text_color=MUTED, font=ctk.CTkFont(FONT, 11),
                              command=cmd)
            b.pack(side="left", padx=(0, 6))
            self.status_btns[key] = b
        ctk.CTkButton(status, text="刷新", width=52, height=30, fg_color=CARD2,
                      hover_color="#2a3440", font=ctk.CTkFont(FONT, 11),
                      command=self.refresh_status).pack(side="left")

        self.body = ctk.CTkFrame(right, fg_color="transparent")
        self.body.grid(row=1, column=0, sticky="nsew", padx=24, pady=10)
        self.body.grid_columnconfigure(0, weight=1)
        self.body.grid_rowconfigure(0, weight=1)

        # 运行日志默认收起：新手不需要一直看地址/CRC 之类的技术输出。
        self.log_frame = ctk.CTkFrame(right, fg_color=CARD, corner_radius=10)
        self.log_frame.grid(row=2, column=0, sticky="we", padx=24, pady=(0, 10))
        loghead = ctk.CTkFrame(self.log_frame, fg_color="transparent")
        loghead.pack(fill="x", padx=12, pady=(6, 0))
        ctk.CTkLabel(loghead, text="运行日志（排查问题时看这里）", text_color=MUTED,
                     font=ctk.CTkFont(FONT, 11)).pack(side="left")
        ctk.CTkButton(loghead, text="收起", width=52, height=20, fg_color="transparent",
                      hover_color=CARD2, text_color=MUTED,
                      font=ctk.CTkFont(FONT, 10),
                      command=lambda: self.show_log(False)).pack(side="right")
        self.log_box = ctk.CTkTextbox(self.log_frame, height=80, fg_color=CARD, text_color=TEXT,
                                      font=ctk.CTkFont("Consolas", 11), wrap="word")
        self.log_box.pack(fill="x", padx=8, pady=(2, 8))
        self.log_box.configure(state="disabled")
        self.log_frame.grid_remove()

        bottom = ctk.CTkFrame(right, fg_color="transparent")
        bottom.grid(row=3, column=0, sticky="we", padx=24, pady=(0, 14))
        self.hint = ctk.CTkLabel(bottom, text="", text_color=MUTED,
                                 font=ctk.CTkFont(FONT, 11))
        self.hint.pack(side="left")
        ctk.CTkButton(bottom, text="驱动帮助", width=90, fg_color=CARD2,
                      hover_color="#2a3440", command=self.help_driver).pack(side="right")
        ctk.CTkButton(bottom, text="运行日志", width=80, fg_color=CARD2,
                      hover_color="#2a3440",
                      command=lambda: self.show_log(not self.log_open)).pack(
                          side="right", padx=(0, 6))

        self.pages = {}
        self._page_builders = {
            "home": self._page_home,
            "install": self._page_install,
            "luts": self._page_luts,
            "camera": self._page_camera_help,
            "resources": self._page_resources,
            "plugin": self._page_plugin,
            "rescue": self._page_rescue,
            "help": self._page_help,
        }

    def _new_page(self, key):
        f = ctk.CTkFrame(self.body, fg_color="transparent")
        f.grid(row=0, column=0, sticky="nsew")
        f.grid_columnconfigure(0, weight=1)
        self.pages[key] = f
        return f

    # ------------------------------------------------------------ navigation
    def show_page(self, key):
        titles = {
            "home": ("开始", "先选一件要做的事"),
            "install": ("首次安装", "按 1 → 6 走；当前步骤没完成时，下一步是灰色的"),
            "luts": ("LUT 管理", "选 24 个 → 写入 SD 卡 → 拔电池 10 秒"),
            "camera": ("相机怎么用", "写卡之后怎么让插件加载、怎么进菜单"),
            "resources": ("LUT 来源", "软件已内置 374 条 LUT；这里只是来源与许可证"),
            "plugin": ("插件更新", "插件坏了、升级或回退时才用；平时换 LUT 去「LUT 管理」"),
            "rescue": ("救砖 / 恢复原厂", "相机黑屏、开不了机，或想回官方 1.2"),
            "help": ("帮助 / 说明", "常见问题、名词解释、安全须知、官方固件说明"),
        }
        # 底部提示条只放页面上没有的话；它也是出错时的提示位置。
        hints = {
            "rescue": "相机正常、只想刷底座 → 回「首次安装」，不用在这里做卡。",
            "help": "排查问题：点右下角「运行日志」看详细信息。",
        }
        InfoTip.close_all()
        if key not in self.pages:
            builder = getattr(self, "_page_builders", {}).get(key)
            if builder is None:
                return
            builder()
        self.page_title.configure(text=titles[key][0])
        self.page_sub.configure(text=titles[key][1])
        for k, f in self.pages.items():
            f.grid_remove()
        self.pages[key].grid()
        for k, b in self.nav.items():
            b.configure(fg_color=CARD2 if k == key else "transparent",
                        text_color=TEXT if k == key else MUTED)
        self.set_hint(hints.get(key, ""), MUTED)
        if key in ("install", "luts", "plugin", "rescue") and not self.card_root:
            self.refresh_cards()
        self.refresh_status()
        if key == "home":
            self._refresh_home_chips()
        if key == "luts":
            if not self.card_slots:
                self.reload_pack()
            self._maybe_autoload_library()
        if key == "install" and not self.official and not self._official_scanning:
            self.auto_find_official()
        if key == "plugin":
            self.refresh_plugin_info()

    def show_help(self, section: str = ""):
        """跳到「帮助 / 说明」页的某一节（自动展开并滚到那一节）。"""
        self.show_page("help")
        if not section:
            return

        def go():
            target = getattr(self, "help_sections", {}).get(section)
            scroll = getattr(self, "help_scroll", None)
            if target is None or scroll is None:
                return
            if isinstance(target, Fold):
                target.set_open(True)
            w = target.box if isinstance(target, Fold) else target
            self.update_idletasks()
            cv = scroll._parent_canvas
            total = cv.bbox("all")[3]
            # scroll（内层 frame）自己的原点就是滚动内容的 0 点：
            # 目标相对它的距离 / 内容总高 = yview_moveto 要的比例（2026-12-28 实测）。
            y = w.winfo_rooty() - scroll.winfo_rooty()
            cv.yview_moveto(max(0.0, min(1.0, (y - 8) / max(total, 1))))
        self.after(150, go)

    def log(self, msg):
        def _add():
            self.log_box.configure(state="normal")
            self.log_box.insert("end", str(msg) + "\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
        try:
            self.after(0, _add)
        except Exception:
            pass

    def _run(self, fn):
        def wrap():
            try:
                fn()
            except Exception as e:
                msg = str(e)
                self.log("错误：" + msg)
                traceback.print_exc()
                try:
                    self.after(0, lambda m=msg: self.set_hint(
                        "出错了：" + m[:58], ERR))
                    self.after(0, lambda: self.show_log(True))
                    self.after(0, lambda m=msg: messagebox.showerror("错误", m))
                except Exception:
                    pass
            finally:
                self._active_workers = max(0, self._active_workers - 1)
        self._active_workers += 1
        threading.Thread(target=wrap, daemon=True).start()

    def _on_close(self):
        """Close instantly, but never while a background job may be writing."""
        if getattr(self, "_active_workers", 0) > 0 or getattr(self, "install_busy", False):
            messagebox.showinfo("正在处理", "还有任务在运行（可能在写卡），请等它完成后再关闭。")
            return
        try:
            sys.stdout.flush()
            sys.stderr.flush()
        except Exception:
            pass
        # CustomTkinter destroys every widget one by one (~1 s); skip that and
        # let the process exit, which closes the window immediately.
        try:
            self.tk.call("destroy", self._w)
        except Exception:
            pass
        os._exit(0)

    # ------------------------------------------------------------ cards
    def refresh_cards(self):
        try:
            self.cards = core.find_cards()
        except Exception as e:
            self.cards = []
            self.log("扫描 SD 卡失败：" + str(e))
        roots = [c["root"] for c in self.cards]
        self.card_menus = [m for m in getattr(self, "card_menus", [])
                           if m.winfo_exists()]
        for w in self.card_menus:
            w.configure(values=roots or ["(未检测到 SD 卡)"])
            if roots:
                if self.card_root not in roots:
                    self.card_root = roots[0]
                w.set(self.card_root)
            else:
                self.card_root = ""
                w.set("(未检测到 SD 卡)")
        self._card_info()
        self._update_rescue_card_note()
        self._refresh_home_chips()
        self.refresh_status()
        if hasattr(self, "plugin_info"):
            self.refresh_plugin_info()
        self._sync_lut_buttons()
        if hasattr(self, "rescue_btn"):
            self._sync_rescue_btn()
        self.after(0, self._refresh_install_view)

    def pick_card(self, root):
        if root and root != "(未检测到 SD 卡)":
            self.card_root = root
            self._card_info()
            self._update_rescue_card_note()
            for m in getattr(self, "card_menus", []):
                try:
                    if m.winfo_exists():
                        m.set(root)
                except Exception:
                    pass
            self._refresh_home_chips()
            self.refresh_status()
            if hasattr(self, "plugin_info"):
                self.refresh_plugin_info()
            self._sync_lut_buttons()
            if hasattr(self, "rescue_btn"):
                self._sync_rescue_btn()
            self.after(0, self._refresh_install_view)

    def _refresh_install_view(self):
        """Re-render steps 2/6 after an SD card is inserted/refreshed."""
        if getattr(self, "install_busy", False):
            return
        if getattr(self, "step", None) not in (1, 5):
            return
        page = self.pages.get("install")
        try:
            if page is not None and page.winfo_ismapped():
                self.show_step(self.step)
        except Exception:
            pass

    def _make_step_strip(self, parent, steps):
        row = ctk.CTkFrame(parent, fg_color="transparent")
        labels = []
        for i, text in enumerate(steps):
            b = ctk.CTkLabel(row, text=text, height=28, corner_radius=6,
                             fg_color=CARD2, text_color=MUTED,
                             font=ctk.CTkFont(FONT, 11, "bold"))
            b.pack(side="left")
            labels.append(b)
            if i < len(steps) - 1:
                ctk.CTkLabel(row, text="→", text_color=MUTED,
                             font=ctk.CTkFont(FONT, 11)).pack(
                                 side="left", padx=4)
        return row, labels

    def _paint_step_strip(self, labels, texts, current):
        if not labels:
            return
        for i, b in enumerate(labels):
            done = i < current
            cur = i == current
            b.configure(
                text=("✓ " if done else "") + texts[i],
                fg_color="#16351f" if done else (ACCENT if cur else CARD2),
                text_color=OK if done else ("#ffffff" if cur else MUTED))

    @staticmethod
    def _packed(w):
        """The widget itself if it exists and is packed, else None."""
        if w is None:
            return None
        try:
            return w if (w.winfo_exists() and w.winfo_manager()) else None
        except Exception:
            return None

    def _card_info(self):
        lbl = getattr(self, "card_info", None)
        if lbl is None or not lbl.winfo_exists():
            return
        if not self.card_root:
            # 下拉框已经写着“未检测到 SD 卡”，这里不再重复，也不占一行高度。
            lbl.configure(text="")
            if lbl.winfo_manager():
                lbl.pack_forget()
            return
        if not lbl.winfo_manager():
            # 插回创建时安排的位置：默认在下一个控件之前；那个控件自己也没显示时，
            # 退到再下一个常显的控件之前（Tk 的 before= 要求目标已 pack）。
            before = (self._packed(getattr(self, "_card_info_before", None))
                        or self._packed(getattr(self, "_card_info_fallback", None)))
            lbl.pack(anchor="w", padx=18, before=before)
        info = core.volume_info(self.card_root)
        files = core.root_firmware_files(self.card_root)
        bad = [f for f in files if f.lower() in {x.lower() for x in core.FORBIDDEN_ALWAYS}]
        text = (f"{self.card_root}  {info['fs'] or '?'}  剩余 {info['free']/1e9:.1f} GB  "
                f"卡根目录文件：{', '.join(files) if files else '无'}")
        if bad:
            text += "  ⚠ 有 MC381e.upd：会永久抹机身校准，写卡会被拒绝"
            lbl.configure(text=text, text_color=ERR)
        else:
            lbl.configure(text=text, text_color=MUTED)
        self._update_rescue_card_note()

    def _update_rescue_card_note(self):
        lbl = getattr(self, "rescue_card_note", None)
        if lbl is None or not lbl.winfo_exists():
            return
        if not self.card_root:
            lbl.configure(text="")
            return
        files = core.root_firmware_files(self.card_root)
        bad = [f for f in files if f.lower() in {x.lower() for x in core.FORBIDDEN_ALWAYS}]
        if bad:
            lbl.configure(
                text="⚠ 这张卡根有 MC381e.upd：它会永久抹机身校准。做卡时软件会自动清除它。",
                text_color=ERR)
        elif core.BASE_NAME in files:
            lbl.configure(
                text="⚠ 这张是底座卡（卡根有 G95__V13.bin）：做恢复卡会删除卡上的底座文件。",
                text_color=WARN)
        else:
            lbl.configure(
                text="做卡会清掉卡根其他 .bin/.upd，只留要写的那一个；照片不动。",
                text_color=MUTED)

    def _card_selector(self, parent):
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", pady=(0, 8))
        ctk.CTkLabel(row, text="SD 卡：", text_color=MUTED,
                     font=ctk.CTkFont(FONT, 12)).pack(side="left")
        menu = ctk.CTkOptionMenu(row, values=["(未检测到 SD 卡)"], width=150, height=32,
                                 command=self.pick_card)
        menu.pack(side="left", padx=(4, 8))
        ctk.CTkButton(row, text="刷新", width=64, height=32, fg_color=CARD2,
                      hover_color="#2a3440", command=self.refresh_cards).pack(side="left")
        if not hasattr(self, "card_menus"):
            self.card_menus = []
        self.card_menus = [m for m in self.card_menus if m.winfo_exists()]
        self.card_menus.append(menu)
        roots = [c["root"] for c in self.cards]
        if roots:
            if self.card_root not in roots:
                self.card_root = roots[0]
            menu.configure(values=roots)
            menu.set(self.card_root)
        elif self.card_root:
            # A previously selected card is still valid even if a background
            # rescan has not repopulated self.cards yet.
            menu.configure(values=[self.card_root])
            menu.set(self.card_root)
        return row

    def _sync_lut_buttons(self):
        """Enable LUT-page actions only when their prerequisites exist."""
        has_card = bool(self.card_root)
        draft = bool(getattr(self, "draft_active", False))
        if hasattr(self, "write_btn"):
            self.set_action_btn(self.write_btn, has_card and draft)
            if not has_card:
                self.write_btn.configure(text="请先插入 SD 卡")
            elif not draft:
                self.write_btn.configure(text="先准备 24 槽")
            else:
                self.write_btn.configure(text="写入 SD 卡（生效）")
        for attr in ("backup_btn", "restore_btn", "load_card_btn"):
            b = getattr(self, attr, None)
            if b is not None:
                self.set_action_btn(b, has_card)
        if hasattr(self, "replace_btn"):
            self.set_action_btn(self.replace_btn, draft)
        self._update_slot_btns()
        if hasattr(self, "draft_state"):
            if not draft:
                text, color = "还没有准备 24 槽", MUTED
            else:
                active = sum(1 for s in self.slots
                             if s.get("name") != "未启用" and int(s.get("flags", 7)) != 0)
                if getattr(self, "just_written", False):
                    text, color = f"已写入卡：{active} 个（没有改动）", OK
                else:
                    text = f"已准备 {active} 个（还没写卡）"
                    color = WARN
            self.draft_state.configure(text=text, text_color=color)
        self._sync_lut_plugin_warn()

    def _sync_lut_plugin_warn(self):
        warn = getattr(self, "lut_plugin_warn", None)
        if warn is None:
            return
        need = False
        if self.card_root:
            ldr = os.path.join(self.card_root.rstrip("\\/") + "\\", "G95LDR.BIN")
            need = not os.path.isfile(ldr)
        if need:
            try:
                warn.pack(fill="x", padx=4, pady=(0, 4), before=getattr(self, "quick_card", None))
            except Exception:
                warn.pack(fill="x", padx=4, pady=(0, 4))
        else:
            warn.pack_forget()

    # ------------------------------------------------------------ install wizard
    # ------------------------------------------------------------ home
    def _chip(self, parent, title, value, color=MUTED):
        box = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=10)
        box.pack(side="left", padx=(0, 8))
        ctk.CTkLabel(box, text=title, text_color=MUTED,
                     font=ctk.CTkFont(FONT, 10)).pack(anchor="w", padx=12, pady=(8, 0))
        lbl = ctk.CTkLabel(box, text=value, text_color=color,
                           font=ctk.CTkFont(FONT, 12, "bold"))
        lbl.pack(anchor="w", padx=12, pady=(0, 8))
        return lbl

    def _task_card(self, parent, col, tag, tag_color, title, body, buttons, tip=None):
        parent.grid_columnconfigure(col, weight=1, uniform="home_tasks")
        box = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=14)
        box.grid(row=0, column=col, sticky="nsew", padx=(0, 8))
        ctk.CTkLabel(box, text=tag, text_color=tag_color,
                     font=ctk.CTkFont(FONT, 11, "bold")).pack(anchor="w", padx=18, pady=(14, 0))
        ctk.CTkLabel(box, text=title, text_color=TEXT,
                     font=ctk.CTkFont(FONT, 16, "bold")).pack(anchor="w", padx=18, pady=(2, 0))
        ctk.CTkLabel(box, text=body, text_color=MUTED, justify="left",
                     wraplength=200, font=ctk.CTkFont(FONT, 11)).pack(
                         anchor="w", padx=18, pady=(6, 10))
        brow = ctk.CTkFrame(box, fg_color="transparent")
        brow.pack(fill="x", padx=18, pady=(0, 14))
        for label, cmd, primary in buttons:
            b = ctk.CTkButton(brow, text=label, height=36,
                              fg_color=ACCENT if primary else CARD2,
                              hover_color="#2563eb" if primary else "#2a3440",
                              command=cmd)
            self.style_action_btn(b, primary=primary)
            self.set_action_btn(b, True)
            b.pack(side="left", fill="x", expand=True)
            if primary:
                if not hasattr(self, "home_task_primary_btns"):
                    self.home_task_primary_btns = []
                self.home_task_primary_btns.append(b)
        if tip:
            InfoTip(brow, tip, width=380).pack(side="left", padx=(8, 0))

    def _page_home(self):
        f = self._new_page("home")
        scroll = ctk.CTkScrollableFrame(f, fg_color="transparent")
        scroll.pack(fill="both", expand=True)

        hero = ctk.CTkFrame(scroll, fg_color=CARD, corner_radius=14)
        hero.pack(fill="x", pady=(0, 10))
        ctk.CTkLabel(hero, text="G95 工具箱", text_color=TEXT,
                     font=ctk.CTkFont(FONT, 24, "bold")).pack(anchor="w", padx=20, pady=(14, 0))
        ctk.CTkLabel(hero, text="先选一件要做的事。", text_color=TEXT,
                     font=ctk.CTkFont(FONT, 14)).pack(anchor="w", padx=20, pady=(2, 0))
        ctk.CTkLabel(
            hero, text="⚠ 只有「第一次安装」会改相机固件，有变砖风险：满电、按步骤走、刷写中不断电。",
            text_color=WARN, font=ctk.CTkFont(FONT, 11)).pack(anchor="w", padx=20, pady=(4, 14))

        tasks = ctk.CTkFrame(scroll, fg_color="transparent")
        tasks.pack(fill="x", pady=(0, 6))
        self._task_card(
            tasks, 0, "相机版本 1.2 · 第一次用", "#60a5fa",
            "① 第一次安装",
            "给相机装底座和插件，约 15–25 分钟。",
            [("开始首次安装", self.start_install, True)],
            tip="要准备：Windows 电脑、相机 + 满电电池、一张 SD 卡、USB 数据线，\n"
                "以及官方 V1.2 固件（软件会带你去官网下载）。\n\n"
                "6 步：选官方固件 → 制作底座卡 → 相机进服务模式 → 解锁并刷入 →\n"
                "验证底座 → 写插件 + LUT。全程不能断电、不能拔卡。")
        self._task_card(
            tasks, 1, "版本显示 1.0 · 已经装过", OK,
            "② 换 LUT / 换胶片",
            "不用再刷机：选好 24 个，写入 SD 卡，拔电池 10 秒再开机。",
            [("去 LUT 管理", lambda: self.show_page("luts"), True)])
        self._task_card(
            tasks, 2, "相机黑屏 / 想回原厂", "#f87171",
            "③ 救砖 / 恢复原厂",
            "按情况选一种，软件带你做好恢复卡。",
            [("去救砖 / 恢复原厂", lambda: self.show_page("rescue"), True)],
            tip="相机正常时不用提前做救砖卡：只有一张 SD 卡也够，刷坏后再回来做。")

        # 版本分不清的人才需要这一块；第一次打开不摆出来。
        ver = Fold(scroll, "不知道相机版本是多少？点这里", fg_color=CARD)
        ver.box.pack(fill="x", pady=6)
        self.version_fold = ver
        vbody = ver.body
        ctk.CTkLabel(vbody, text="相机开机 → MENU → 设置（扳手图标）→ 版本显示 → 看 Ver.x.x，然后点对应的一个：",
                     text_color=MUTED, font=ctk.CTkFont(FONT, 11)).pack(
                         anchor="w", padx=10, pady=(4, 8))
        row = ctk.CTkFrame(vbody, fg_color="transparent")
        row.pack(fill="x", padx=6)
        self.version_btns = {}
        for i, (key, label, desc) in enumerate((
                ("1.2", "1.2 · 官方最新", "第一次安装选这个"),
                ("1.0", "1.0 · 我装过本项目", "不用再刷机，直接换 LUT"),
                ("other", "1.0 · 原厂 / 不确定", "先去升级官方 1.2"))):
            row.grid_columnconfigure(i, weight=1, uniform="ver")
            cell = ctk.CTkFrame(row, fg_color="transparent")
            cell.grid(row=0, column=i, sticky="nsew", padx=(0, 8))
            b = ctk.CTkButton(cell, text=label, height=40, fg_color=CARD2,
                              hover_color="#2a3440", text_color=TEXT,
                              command=lambda k=key: self.set_version(k))
            b.pack(fill="x")
            ctk.CTkLabel(cell, text=desc, text_color=MUTED,
                         font=ctk.CTkFont(FONT, 10)).pack(anchor="w", pady=(3, 0))
            self.version_btns[key] = b
        self.home_result = ctk.CTkFrame(vbody, fg_color="transparent", height=1)
        self.home_result.pack(fill="x", padx=10, pady=(10, 4))

        foot = ctk.CTkFrame(scroll, fg_color="transparent")
        foot.pack(fill="x", pady=(4, 12))
        link_btn(foot, "安装流程和要准备什么 ›", lambda: self.show_help("install")).pack(side="left")
        link_btn(foot, "名词解释 ›", lambda: self.show_help("terms")).pack(side="left", padx=(18, 0))

    def _home_clear(self):
        for w in self.home_result.winfo_children():
            w.destroy()

    def _home_btn(self, parent, text, cmd, primary=False):
        b = ctk.CTkButton(parent, text=text, height=36,
                          fg_color=ACCENT if primary else CARD2,
                          hover_color="#2a3440" if not primary else "#2563eb",
                          command=cmd)
        b.pack(side="left", padx=(0, 8))
        return b

    def set_version(self, v):
        self.camera_version = v
        for k, b in getattr(self, "version_btns", {}).items():
            selected = (k == v)
            b.configure(fg_color=ACCENT if selected else CARD2,
                        hover_color="#2563eb" if selected else "#2a3440",
                        text_color="#ffffff" if selected else TEXT)
        self._home_clear()
        r = self.home_result
        if v == "1.2":
            found = self.official or self.official_found.get("path", "")
            if found:
                ctk.CTkLabel(r, text="✓ 官方 V1.2 已找到并校验，可以直接开始。",
                             text_color=OK, font=ctk.CTkFont(FONT, 13, "bold")).pack(anchor="w", pady=(0, 4))
                ctk.CTkLabel(r, text="文件：" + found, text_color=MUTED,
                             font=ctk.CTkFont(FONT, 11)).pack(anchor="w", pady=(0, 6))
                self._home_btn(r, "开始首次安装", self.start_install, True)
            else:
                ctk.CTkLabel(r, text="还没找到官方 V1.2。工具不能随包分发松下固件。\n"
                                     "点下面下载，或让朋友发你文件；工具只认官方 SHA（官网在境外，可能慢）。",
                             text_color=WARN, justify="left",
                             font=ctk.CTkFont(FONT, 12)).pack(anchor="w", pady=(0, 6))
                self._home_btn(r, "打开 G95 官方下载页（含许可）", self.open_official_page, True)
                self._home_btn(r, "我下载好了，自动查找", self.auto_find_official)
                self._home_btn(r, "手动选择文件", self.manual_pick_official)
        elif v == "1.0":
            ctk.CTkLabel(r, text="✓ 已装过本项目底座（版本显示 1.0）。\n"
                                 "不需要再刷机，直接换 LUT 或看相机用法。\n"
                                 "如果你其实是原厂 1.0、从没装过本项目，请点下面的“我其实是原厂”。",
                         text_color=OK, justify="left",
                         font=ctk.CTkFont(FONT, 13, "bold")).pack(anchor="w", pady=(0, 6))
            self._home_btn(r, "去 LUT 管理", lambda: self.show_page("luts"), True)
            self._home_btn(r, "去相机怎么用", lambda: self.show_page("camera"))
            self._home_btn(r, "我其实是原厂 1.0（没装过）",
                           lambda: self.set_version("other"))
        else:
            ctk.CTkLabel(r, text="请先把相机升级到官方 V1.2，再回来做首次安装。\n"
                                 "官方升级不是本工具做的：下载 G95__V12.zip → 解压出 G95__V12.bin → "
                                 "放到 SD 卡根目录 → 相机里按回放，按屏幕提示升级。\n"
                                 "升级完成后再回到本工具选 1.2。",
                         text_color=WARN, justify="left",
                         font=ctk.CTkFont(FONT, 12)).pack(anchor="w", pady=(0, 6))
            self._home_btn(r, "打开 G95 官方下载页（含许可）", self.open_official_page, True)
            self._home_btn(r, "我升级好了，重新检查", self.auto_find_official)

    def start_install(self):
        self.show_page("install")
        self.show_step(0)

    def open_official_page(self):
        core.open_official_page()
        self.log("已打开 G95 官方下载页（含松下许可协议）；接受并下载后，点「我下载好了，自动查找」。")

    def manual_pick_official(self):
        self.show_page("install")
        self.show_step(0)
        self.pick_official()

    def auto_find_official(self):
        if self._official_scanning:
            return
        self._official_scanning = True
        self.log("正在「下载文件夹 / 桌面 / 文档 / 工具目录」里查找官方 V1.2（含 zip 和子文件夹）…")

        def work():
            try:
                self._official_q.put(core.find_official_file())
            except Exception as exc:
                self._official_q.put({"path": "", "error": str(exc)})
        threading.Thread(target=work, daemon=True).start()

    def _poll_official_q(self):
        try:
            while True:
                r = self._official_q.get_nowait()
                self._official_scanning = False
                self.official_found = r
                if r.get("path"):
                    self.official = r["path"]
                    self.log("✓ 找到官方 V1.2：" + r["path"])
                    self.refresh_status()
                    self._refresh_official_step_ui()
                    self.set_hint("官方 V1.2 已找到并校验通过。", OK)
                    if self.camera_version == "1.2":
                        self.set_version("1.2")
                else:
                    self.log("没找到官方 V1.2（已检查下载文件夹、桌面、文档及一层子文件夹）。")
                    self.refresh_status()
                    self.set_hint("没找到官方 V1.2：点「选择 ZIP / 固件」或打开官方下载页。", WARN)
        except queue.Empty:
            pass
        self.after(150, self._poll_official_q)

    def _refresh_home_chips(self):
        self.refresh_status()
        if not hasattr(self, "home_card_chip"):
            return
        if self.card_root:
            self.home_card_chip.configure(text="已检测 " + self.card_root, text_color=OK)
        else:
            self.home_card_chip.configure(text="未检测", text_color=MUTED)
        self.home_cam_chip.configure(
            text="服务模式在线" if self.camera else "未连接",
            text_color=OK if self.camera else MUTED)

    def _page_install(self):
        f = self._new_page("install")
        self.install_top = ctk.CTkFrame(f, fg_color="transparent")
        self.install_top.pack(fill="x")
        self.install_steps = [("固件", "选择官方 V1.2"),
                              ("底座卡", "制作并写卡"),
                              ("服务模式", "相机连电脑"),
                              ("刷入", "解锁并升级"),
                              ("验证", "确认底座生效"),
                              ("插件", "写插件 + LUT")]
        self.step_buttons = []
        for i, (name, _desc) in enumerate(self.install_steps):
            b = ctk.CTkButton(self.install_top, text=f"{i + 1} {name}", width=108, height=36,
                              fg_color=CARD2, hover_color="#2a3440",
                              font=ctk.CTkFont(FONT, 11, "bold"),
                              command=lambda i=i: self.show_step(i))
            b.pack(side="left", padx=2)
            self.step_buttons.append(b)
        # 步骤按钮本身就是进度（蓝 = 当前、绿 ✓ = 已完成）；不再另起两行解释颜色。
        self.step_title = ctk.CTkLabel(f, text="", text_color=TEXT,
                                       font=ctk.CTkFont(FONT, 17, "bold"))
        self.step_title.pack(anchor="w", pady=(8, 4))
        self.step_body = ctk.CTkScrollableFrame(f, fg_color=CARD, corner_radius=12)
        self.step_body.pack(fill="both", expand=True, pady=6)

        self.step_frames = [
            self._step_official, self._step_build_card, self._step_camera,
            self._step_arm, self._step_verify, self._step_plugin_install,
        ]

        self.show_step(0)

    def _clear_step(self):
        for w in self.step_body.winfo_children():
            w.destroy()
        self.card_info = None
        # Tk 会复用已销毁控件的路径名：这些“位置锚点”必须随步骤一起清掉。
        self._card_info_before = self._card_info_fallback = self._plugin_state_before = None

    def _mark_done(self, idx: int):
        self.install_done.add(idx)
        self._update_step_bar()

    def _update_step_bar(self):
        if not hasattr(self, "step_buttons"):
            return
        for i, b in enumerate(self.step_buttons):
            name = self.install_steps[i][0]
            done = i in self.install_done
            if i == self.step:
                b.configure(text=(f"✓ {i + 1} {name}" if done else f"{i + 1} {name}"),
                            fg_color=ACCENT, text_color="#ffffff", hover_color="#2563eb")
            elif done:
                b.configure(text=f"✓ {i + 1} {name}", fg_color="#16351f",
                            text_color=OK, hover_color="#1b4026")
            else:
                b.configure(text=f"{i + 1} {name}", fg_color=CARD2,
                            text_color=MUTED, hover_color="#2a3440")
        if hasattr(self, "install_progress"):
            n = len(self.install_done)
            self.install_progress.configure(
                text=f"第 {self.step + 1} 步 / 共 6 步 · 已完成 {n} 步")

    def show_step(self, idx):
        self.step = min(max(idx, 0), 5)
        titles = [
            "第 1 步 · 选择官方 V1.2",
            "第 2 步 · 制作底座卡",
            "第 3 步 · 相机进服务模式",
            "第 4 步 · 解锁并刷入（有风险）",
            "第 5 步 · 验证底座",
            "第 6 步 · 安装插件 + LUT",
        ]
        self.step_title.configure(text=titles[self.step])
        self._update_step_bar()
        self._clear_step()
        self.step_frames[self.step]()

    def _step_official(self):
        f = self.step_body
        key_line(f, "现在做：找到官方 V1.2 固件文件。软件不能自带松下固件，需要你下载一次。",
                 pady=(14, 8))
        self.official_guide = ctk.CTkFrame(f, fg_color=CARD2, corner_radius=10)
        self.official_guide.pack(fill="x", padx=18, pady=(0, 12))
        ctk.CTkLabel(
            self.official_guide,
            text="①  点「打开官网下载」，在松下页面点「同意 / 接受许可」\n"
                 "②  下载 G95__V12.zip（不用解压）\n"
                 "③  回来点「选择 ZIP / 固件」，选中刚下载的 zip",
            text_color=TEXT, justify="left",
            font=ctk.CTkFont(FONT, 12)).pack(anchor="w", padx=14, pady=(10, 2))
        ctk.CTkLabel(
            self.official_guide,
            text="软件会自己解压、校验；看到绿色的「✓ 已验证」就能下一步。",
            text_color=MUTED, font=ctk.CTkFont(FONT, 11)).pack(
                anchor="w", padx=14, pady=(0, 10))
        row = ctk.CTkFrame(f, fg_color="transparent")
        row.pack(fill="x", padx=18)
        self.official_row = row
        self.official_entry = ctk.CTkEntry(
            row, height=38, placeholder_text="官方固件文件（zip / bin / upd 都可以）",
            font=ctk.CTkFont(FONT, 11))
        self.official_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(row, text="选择 ZIP / 固件", width=118, height=38,
                      command=self.pick_official).pack(side="left", padx=(0, 2))
        InfoTip(row, "zip、bin、upd 都行：G95__V12.zip、G95__V12.bin、MC381.upd 是同一个官方文件，"
                     "名字不同、内容一样。软件只认官方指纹（SHA），不认文件名。").pack(
                         side="left", padx=(0, 8))
        ctk.CTkButton(row, text="自动查找", width=96, height=38, fg_color=CARD2,
                      hover_color="#2a3440", command=self.auto_find_official).pack(
                          side="left", padx=(0, 2))
        InfoTip(row, "只查「下载 / 桌面 / 文档 / 软件目录」和它们下一层子文件夹，不扫整个硬盘。\n"
                     "找不到就点「选择 ZIP / 固件」手动选。").pack(side="left", padx=(0, 8))
        ctk.CTkButton(row, text="打开官网下载", width=112, height=38, fg_color=CARD2,
                      hover_color="#2a3440", command=self.open_official_page).pack(
                          side="left", padx=(0, 2))
        InfoTip(row, "官网在境外，可能很慢或需要代理。没有代理：让朋友发你 G95__V12.zip 或\n"
                     "MC381.upd，放到「下载」文件夹，再点「自动查找」。V12 就是 V1.2。").pack(side="left")

        self.official_state = ctk.CTkLabel(
            f, text="", text_color=MUTED, font=ctk.CTkFont(FONT, 12, "bold"),
            wraplength=680, justify="left", anchor="w")
        self.official_state.pack(fill="x", padx=18, pady=(14, 6))

        nav = ctk.CTkFrame(f, fg_color="transparent")
        nav.pack(fill="x", padx=18, pady=(6, 14))
        link_btn(nav, "我已经刷过底座，直接去 LUT 管理 ›",
                 lambda: self.show_page("luts")).pack(side="left")
        self.official_next_btn = ctk.CTkButton(
            nav, text="下一步：制作底座卡 →", height=38, width=190,
            command=lambda: self.show_step(1))
        self.style_action_btn(self.official_next_btn, primary=True)
        self.official_next_btn.pack(side="right")
        self._refresh_official_step_ui()

    def _refresh_official_step_ui(self):
        if self.step != 0:
            return
        if not hasattr(self, "official_state"):
            return
        guide = getattr(self, "official_guide", None)
        if self.official:
            # 已验证：下载教程收起，只留结果和下一步。
            if guide is not None:
                guide.pack_forget()
            self.official_state.configure(
                text="✓ 已验证官方 V1.2：" + os.path.basename(self.official),
                text_color=OK)
            if hasattr(self, "official_entry"):
                self.official_entry.delete(0, "end")
                self.official_entry.insert(0, self.official)
            if hasattr(self, "official_next_btn"):
                self.set_action_btn(self.official_next_btn, True)
            self._mark_done(0)
        else:
            if guide is not None:
                guide.pack(fill="x", padx=18, pady=(0, 12), before=self.official_row)
            self.official_state.configure(
                text="还没有官方固件：按上面 3 步下载，再选择文件。", text_color=WARN)
            if hasattr(self, "official_next_btn"):
                self.set_action_btn(self.official_next_btn, False)

    def pick_official(self):
        p = filedialog.askopenfilename(
            title="选择下载的 ZIP 或官方固件",
            filetypes=[("官网 ZIP / 固件", "*.zip *.ZIP *.bin *.BIN *.upd *.UPD"),
                       ("All", "*.*")])
        if not p:
            return
        self.official_entry.delete(0, "end")
        self.official_entry.insert(0, p)
        self.official_state.configure(text="校验中…（zip 会自动解压）", text_color=WARN)

        def work():
            try:
                cached = core.resolve_official_file(p)
            except Exception as e:
                msg = str(e)
                self.official = ""
                self.official_found = {"path": "", "scanned": [p], "candidates": [p]}
                self.after(0, lambda m=msg: self.official_state.configure(
                    text="✗ " + m, text_color=ERR))
                self.after(0, self.refresh_status)
                self.after(0, lambda m=msg: self.set_hint(
                    "文件不对：" + m.split("\n", 1)[0], ERR))
                return
            self.official = cached
            self.official_found = {"path": cached, "scanned": [p], "candidates": [p]}
            self.after(0, self.refresh_status)
            self.after(0, self._refresh_official_step_ui)
            self.after(0, lambda: self.set_hint(
                "✓ 官方 V1.2 已验证，可以进入下一步。", OK))
            if self.camera_version == "1.2":
                self.after(0, lambda: self.set_version("1.2"))
        self._run(work)

    def _step_build_card(self):
        f = self.step_body
        key_line(f, "现在做：把做好的底座写进 SD 卡（约 1 分钟）。", pady=(14, 8))
        card_row = self._card_selector(f)
        InfoTip(card_row, "没检测到卡：插好卡再点「刷新」。\n"
                          "全新格式化的卡先在相机里插一次（让它建好目录），再回来刷新。",
                inline=False).pack(
                              side="left", padx=(4, 0))
        self.card_info = ctk.CTkLabel(f, text="", text_color=MUTED,
                                      font=ctk.CTkFont(FONT, 11), wraplength=680, justify="left")
        check = ctk.CTkFrame(f, fg_color=CARD2, corner_radius=10)
        check.pack(fill="x", padx=18, pady=(12, 6))
        self._card_info_before = check
        self._card_info()
        ctk.CTkLabel(
            check,
            text=("✓ " if self.official else "✗ ") + "官方 V1.2："
            + ("已验证" if self.official else "还没有（先回第 1 步）") + "\n"
            + ("✓ " if self.card_root else "✗ ") + "SD 卡："
            + (self.card_root if self.card_root else "没有检测到（插卡后点刷新）"),
            text_color=TEXT, justify="left",
            font=ctk.CTkFont(FONT, 12)).pack(anchor="w", padx=14, pady=(10, 10))

        self.build_state = ctk.CTkLabel(
            f, text="", text_color=MUTED, font=ctk.CTkFont(FONT, 12, "bold"),
            wraplength=680, justify="left", anchor="w")
        self.build_state.pack(fill="x", padx=18, pady=(6, 4))
        if 1 in self.install_done:
            self.build_state.configure(text="✓ 底座卡已经写好；可以直接下一步。", text_color=OK)

        nav = ctk.CTkFrame(f, fg_color="transparent")
        nav.pack(fill="x", padx=18, pady=(8, 14))
        ctk.CTkButton(nav, text="← 上一步", height=38, fg_color=CARD2,
                      hover_color="#2a3440",
                      command=lambda: self.show_step(0)).pack(side="left")
        self.build_next_btn = ctk.CTkButton(
            nav, text="下一步：相机进服务模式 →", height=38, width=220,
            command=lambda: self.show_step(2))
        self.style_action_btn(self.build_next_btn, primary=True)
        self.build_next_btn.pack(side="right")
        self.build_btn = ctk.CTkButton(
            nav, text="构建底座并写入 SD 卡", height=38, width=200,
            command=self.do_build)
        self.style_action_btn(self.build_btn, primary=True)
        self.build_btn.pack(side="right", padx=(0, 8))
        InfoTip(nav, "写卡会清掉卡根的其他 .bin/.upd（旧插件、救砖包），"
                     "只留 G95__V13.bin；照片不动。").pack(side="right", padx=(0, 2))
        self.set_action_btn(self.build_next_btn, 1 in self.install_done)
        self.set_action_btn(self.build_btn, bool(self.official and self.card_root))

    def do_build(self):
        if not self.official:
            messagebox.showwarning("缺少固件", "请先在第 1 步选择官方 V1.2")
            return
        if not self.card_root:
            messagebox.showwarning("缺少 SD 卡", "请插入 SD 卡并点刷新")
            return
        pf = core.preflight_base_card(self.card_root)
        if pf["problems"]:
            messagebox.showerror("不能写卡", "\n".join(pf["problems"]))
            return
        if pf["warnings"] and not messagebox.askyesno(
                "确认写卡", "\n".join(pf["warnings"]) + "\n\n继续？"):
            return
        self.install_busy = True
        self.install_done.discard(1)
        self._update_step_bar()
        self.set_action_btn(self.build_next_btn, False)
        self.set_action_btn(self.build_btn, False)
        self.build_state.configure(text="构建中（约 1 分钟）… 请不要关软件。", text_color=WARN)
        self.set_hint("正在构建底座（约 1 分钟）…", WARN)
        card_root = self.card_root

        def work():
            try:
                out = os.path.join(core.user_data_dir(), "G95__V13.bin")
                rep = core.build_base_image(self.official, out, self.log)
                res = core.write_base_card(card_root, out, self.log)
            except Exception:
                self.install_busy = False
                self.after(0, lambda: self.set_action_btn(self.build_btn, True))
                raise
            self.install_busy = False

            def done():
                self.base_card_root = card_root
                self.arm_written = False
                self.card_in_camera_var.set(False)
                # A freshly built base card invalidates any earlier flash /
                # verify / plugin steps.  Keep step 3 (camera connection) if
                # the camera is still in service mode.
                for i in (3, 4, 5):
                    self.install_done.discard(i)
                self.build_state.configure(
                    text=f"✓ 底座卡完成（{res['sha256'][:16]}…）；先把卡从电脑拔出、插进相机，再让相机进服务模式。",
                    text_color=OK)
                self.set_hint("✓ 底座卡完成：拔卡→插进相机→再进服务模式。", OK)
                self._mark_done(1)
                self.show_step(2)
            self.after(0, done)
        self._run(work)

    def _step_camera(self):
        f = self.step_body
        key_line(f, "现在做：让相机进入「服务模式」，电脑才能和它通信。", pady=(14, 8))
        ctk.CTkLabel(
            f, text="⚠ 底座卡必须先插进相机（从电脑读卡器拔出）；卡还在电脑里时相机读不到。",
            text_color=WARN, justify="left", wraplength=680,
            font=ctk.CTkFont(FONT, 12, "bold")).pack(anchor="w", padx=18, pady=(0, 8))
        ctk.CTkLabel(
            f, text="1  把底座卡插进相机（关机状态）\n"
                    "2  拨盘拨到单张拍摄（□）\n"
                    "3  按住 DISP + AF/AE LOCK 不放，开机，直到出现正常画面\n"
                    "4  插 USB，相机上选「PC」",
            text_color=TEXT, justify="left",
            font=ctk.CTkFont(FONT, 12)).pack(anchor="w", padx=18, pady=4)
        self.cam_state = ctk.CTkLabel(f, text="● 等待检测", text_color=WARN,
                                      font=ctk.CTkFont(FONT, 13, "bold"))
        self.cam_state.pack(anchor="w", padx=18, pady=(12, 4))
        row = ctk.CTkFrame(f, fg_color="transparent")
        row.pack(fill="x", padx=18)
        self.detect_btn = ctk.CTkButton(row, text="检测相机", height=38, width=140,
                                        command=self.do_detect)
        self.style_action_btn(self.detect_btn, primary=True)
        self.detect_btn.pack(side="left", padx=(0, 2))
        InfoTip(row, "第一次用这台电脑：需要装一次 WinUSB 驱动，"
                     "点右边的「驱动帮助」看 3 步做法。").pack(side="left", padx=(0, 10))
        ctk.CTkButton(row, text="检测不到？驱动帮助", height=38, width=160,
                      fg_color=CARD2, hover_color="#2a3440",
                      command=self.help_driver).pack(side="left")
        self.cam_help = ctk.CTkLabel(
            f, text="", text_color=MUTED, justify="left", anchor="w", wraplength=680,
            font=ctk.CTkFont(FONT, 12))
        self.cam_help.pack(fill="x", padx=18, pady=(8, 4))

        nav = ctk.CTkFrame(f, fg_color="transparent")
        nav.pack(fill="x", padx=18, pady=(8, 14))
        ctk.CTkButton(nav, text="← 上一步", height=38, fg_color=CARD2,
                      hover_color="#2a3440",
                      command=lambda: self.show_step(1)).pack(side="left")
        self.cam_next_btn = ctk.CTkButton(
            nav, text="下一步：解锁并刷入 →", height=38, width=200,
            command=lambda: self.show_step(3))
        self.style_action_btn(self.cam_next_btn, primary=True)
        self.cam_next_btn.pack(side="right")
        self.set_action_btn(self.cam_next_btn, (2 in self.install_done) or self.camera is not None)
        if self.camera is not None:
            self.cam_state.configure(text="● 相机在线（服务模式）", text_color=OK)
            self.cam_help.configure(text="✓ 相机已连接。可以进入下一步。", text_color=OK)

    def do_detect(self):
        # A fresh service-mode session means any earlier unlock mark is not
        # valid for this camera session; require the user to arm again.
        self.arm_written = False
        self.card_in_camera_var.set(False)
        for i in (2, 3, 4, 5):
            self.install_done.discard(i)
        self._update_step_bar()
        self.set_action_btn(self.cam_next_btn, False)
        self.set_action_btn(self.detect_btn, False)
        self.cam_state.configure(text="● 检测中…", text_color=WARN)
        self.set_hint("正在检测相机…", WARN)

        def work():
            try:
                n = core.find_camera(self.log)
            except Exception as e:
                msg = str(e)
                self.after(0, lambda: self.set_action_btn(self.detect_btn, True))
                self.after(0, lambda m=msg: self.cam_state.configure(text=f"● 检测失败：{m}", text_color=ERR))
                self.after(0, lambda: self.cam_help.configure(
                    text="按顺序检查：① 相机屏幕是否已出现正常画面；② USB 是否在相机上选了「PC」；"
                         "③ Windows 设备管理器里是否有带感叹号的 DC-G95（有就点「驱动帮助」装 WinUSB）；"
                         "④ 换一根数据线/换一个 USB 口再试。",
                    text_color=WARN))
                self.after(0, lambda: self.set_hint("检测不到相机：按上面的 4 条检查。", ERR))
                return
            self.camera = n
            self.after(0, lambda: self.cam_state.configure(
                text="● 相机在线（服务模式）", text_color=OK))
            self.after(0, lambda: self.cam_help.configure(
                text="✓ 相机已连接。可以进入下一步。", text_color=OK))
            self.after(0, lambda: self.set_hint("✓ 相机已连接（服务模式）。", OK))
            self.after(0, lambda: self._mark_done(2))
            self.after(0, lambda: self.set_action_btn(self.cam_next_btn, True))
            self.after(0, lambda: self.set_action_btn(self.detect_btn, True))
            self.after(0, lambda: self.detect_btn.configure(text="重新检测"))
            self.after(0, self.refresh_status)
        self._run(work)

    def _step_arm(self):
        f = self.step_body
        danger = ctk.CTkFrame(f, fg_color="#241417", corner_radius=10,
                              border_color="#7f1d1d", border_width=1)
        danger.pack(fill="x", padx=18, pady=(14, 8))
        ctk.CTkLabel(danger, text="⚠ 高风险：这一步会真正刷入底座", text_color="#fca5a5",
                     font=ctk.CTkFont(FONT, 13, "bold")).pack(anchor="w", padx=14, pady=(10, 2))
        ctk.CTkLabel(
            danger,
            text="开始前确认：电池满电 · 底座卡已插进相机 · 相机在服务模式并连着 USB。\n"
                 "点下面的按钮后，还要在相机上确认升级；全程不能断电、不能拔卡。",
            text_color=TEXT, justify="left", wraplength=660,
            font=ctk.CTkFont(FONT, 12)).pack(anchor="w", padx=14, pady=(0, 10))

        base_ready = 1 in self.install_done
        if self.camera is None:
            cam_text, cam_color = "● 还没有检测到相机：先回第 3 步点「检测相机」", WARN
        elif not base_ready:
            cam_text, cam_color = "● 相机已连接，但底座卡还没制作：先回第 2 步", WARN
        else:
            cam_text, cam_color = "● 相机已连接、底座卡已就绪，可以开始", OK
        self.arm_cam_state = ctk.CTkLabel(
            f, text=cam_text, text_color=cam_color,
            font=ctk.CTkFont(FONT, 12, "bold"))
        self.arm_cam_state.pack(anchor="w", padx=18, pady=(2, 4))

        crow = ctk.CTkFrame(f, fg_color="transparent")
        crow.pack(fill="x", padx=18, pady=(2, 2))
        self.card_in_camera_cb = ctk.CTkCheckBox(
            crow, text="底座卡已从电脑取出，插进相机",
            variable=self.card_in_camera_var, command=self._sync_arm_button,
            text_color=TEXT, font=ctk.CTkFont(FONT, 12),
            checkbox_width=20, checkbox_height=20)
        self.card_in_camera_cb.pack(side="left")
        InfoTip(crow, "拔卡前先关机。这张卡的卡根此时只应有 G95__V13.bin；"
                      "卡还插在电脑读卡器里时，相机读不到底座。").pack(side="left", padx=(6, 0))

        rrow = ctk.CTkFrame(f, fg_color="transparent")
        rrow.pack(fill="x", padx=18, pady=(6, 4))
        if self.official:
            rtext, rcolor = "✓ 官方救砖文件已校验", OK
            rbtn_text, rbtn_cmd = "查看救砖说明（可选）", lambda: self.show_page("rescue")
        else:
            rtext, rcolor = "⚠ 还没校验官方固件：回第 1 步选择", WARN
            rbtn_text, rbtn_cmd = "回第 1 步校验", lambda: self.show_step(0)
        self.arm_rescue_state = ctk.CTkLabel(
            rrow, text=rtext, text_color=rcolor,
            font=ctk.CTkFont(FONT, 12), justify="left")
        self.arm_rescue_state.pack(side="left")
        ctk.CTkButton(rrow, text=rbtn_text, width=150, height=30,
                      fg_color=CARD2, hover_color="#2a3440",
                      command=rbtn_cmd).pack(side="right")
        InfoTip(rrow, "刷坏了怎么办：把同一张卡插回电脑 →「救砖 / 恢复原厂」选② → 制作 MC381.upd "
                      "→ 相机走通道 4。\n只需要这一张卡，不需要第二张。", width=380).pack(
                          side="right", padx=(0, 8))

        self.arm_state = ctk.CTkLabel(f, text="", text_color=MUTED,
                                      font=ctk.CTkFont(FONT, 12, "bold"), wraplength=680,
                                      justify="left", anchor="w")
        self.arm_state.pack(fill="x", padx=18, pady=(2, 2))
        already_armed = 3 in self.install_done
        if already_armed:
            self.arm_state.configure(text="✓ 这一步已完成；下一步是验证底座。", text_color=OK)
        elif self.arm_written:
            self.arm_state.configure(
                text="✓ 临时解锁标记已写入。现在按下面 4 步，在相机上完成升级。",
                text_color=OK)

        self.arm_panel = ctk.CTkFrame(f, fg_color=CARD2, corner_radius=10)
        ctk.CTkLabel(self.arm_panel, text="现在去相机上操作（按顺序）：", text_color=TEXT,
                     font=ctk.CTkFont(FONT, 13, "bold")).pack(anchor="w", padx=14, pady=(10, 2))
        ctk.CTkLabel(
            self.arm_panel,
            text="1  拔掉 USB 线（不要关机、不要拔卡）\n"
                 "2  按一下相机的「回放」键\n"
                 "3  屏幕出现 1.2 → 1.3 的提示 → 确认 → 等进度条走完\n"
                 "4  相机自动重启后，版本显示 1.0（正常，这是我们的底座）",
            text_color=TEXT, justify="left",
            font=ctk.CTkFont(FONT, 12)).pack(anchor="w", padx=14, pady=(0, 6))
        link_btn(self.arm_panel, "按回放没反应？卡可能还在电脑里 › 重新开始第 4 步",
                 self._reset_arm_attempt, color="#fca5a5", size=12).pack(
                     anchor="w", padx=12, pady=(0, 10))
        if self.arm_written:
            self.arm_panel.pack(fill="x", padx=18, pady=(8, 4))
        else:
            self.arm_panel.pack_forget()

        # 确认按钮放在相机操作说明之后，不和「写入解锁标记」按钮同一行。
        already_done = 3 in self.install_done
        show_done = already_done or self.arm_written
        self.arm_done_row = ctk.CTkFrame(f, fg_color="transparent")
        self.arm_done = ctk.CTkButton(
            self.arm_done_row,
            text=("下一步：验证底座 →" if already_done
                  else "我已完成更新，相机已重启 →"),
            height=38, width=260, command=self._finish_arm)
        self.style_action_btn(self.arm_done, primary=True)
        self.arm_done.pack(side="right")
        self.set_action_btn(self.arm_done, show_done)
        if show_done:
            self.arm_done_row.pack(fill="x", padx=18, pady=(8, 0))
        else:
            self.arm_done_row.pack_forget()

        nav = ctk.CTkFrame(f, fg_color="transparent")
        nav.pack(fill="x", padx=18, pady=(8, 14))
        ctk.CTkButton(nav, text="← 上一步", height=38, fg_color=CARD2,
                      hover_color="#2a3440",
                      command=lambda: self.show_step(2)).pack(side="left")
        self.arm_btn = ctk.CTkButton(
            nav, text="解锁相机并开始", height=38, width=220,
            command=self.do_arm)
        self.style_action_btn(self.arm_btn, danger=True)
        if self.arm_written or already_done:
            self.arm_btn.pack_forget()
        else:
            self.arm_btn.pack(side="right")
        self._sync_arm_button()

    def _sync_arm_button(self):
        if not hasattr(self, "arm_btn"):
            return
        base_ready = 1 in self.install_done
        enabled = (self.camera is not None and base_ready
                   and not self.arm_written and 3 not in self.install_done
                   and self.card_in_camera_var.get())
        self.set_action_btn(self.arm_btn, enabled)

    def _reset_arm_attempt(self):
        """Recover when the user armed the camera while the card was in the PC."""
        self.arm_written = False
        self.card_in_camera_var.set(False)
        for i in (2, 3, 4, 5):
            self.install_done.discard(i)
        self._update_step_bar()
        self.show_step(2)
        messagebox.showinfo(
            "重新开始第 4 步",
            "请先关机，把底座卡从电脑读卡器拔出、插进相机，再按第 3 步重新进服务模式。\n\n"
            "进服务模式后：第 3 步点「检测相机」→ 回第 4 步勾选「底座卡已从电脑取出，插进相机」"
            "→ 再点「解锁相机并开始」。\n\n"
            "刚才的临时标记会失效，重写一次即可；不会损坏相机。")

    def do_arm(self):
        if self.camera is None:
            messagebox.showwarning("未连接", "请先在第 3 步检测相机")
            return
        if 1 not in self.install_done:
            messagebox.showwarning("底座卡还没做", "请先在第 2 步制作并写入底座卡")
            return
        if not self.official:
            messagebox.showwarning(
                "缺少官方救砖文件",
                "请先在第 1 步选择并校验官方 V1.2。\n\n"
                "它只用于刷坏后救砖，不需要先写进 SD 卡；同一张卡就够。")
            return
        if not self.card_in_camera_var.get():
            messagebox.showwarning(
                "底座卡不在相机里",
                "请先关机，把底座卡从电脑读卡器拔出、插进相机，再让相机进服务模式。\n\n"
                "卡还在电脑里时，相机读不到底座，按回放不会升级。\n"
                "插好卡、重新进服务模式后，回第 3 步重新检测，"
                "并在第 4 步勾选「底座卡已从电脑取出，插进相机」。")
            return
        if not messagebox.askyesno(
                "最后确认（高风险）",
                "确认：电池满电、底座卡已从电脑取出并插进相机、相机在服务模式、"
                "USB 已连接、官方救砖文件已校验？\n\n"
                "刷写中途断电可能变砖。继续？"):
            return
        self.install_done.discard(3)
        self._update_step_bar()
        self.set_action_btn(self.arm_done, False)
        self.set_action_btn(self.arm_btn, False)
        self.arm_state.configure(text="正在写入临时解锁标记…", text_color=WARN)
        self.set_hint("正在写入临时解锁标记…", WARN)

        def work():
            try:
                core.arm_camera(self.camera, self.log)
            except Exception:
                self.after(0, lambda: self.set_action_btn(self.arm_btn, True))
                self.after(0, lambda: self.arm_state.configure(
                    text="写入失败。请不要继续；先拔电池 5–10 秒，再重新检测。\n"
                         "如果相机黑屏/开不了机：把卡插回电脑 → 救砖页选② → "
                         "制作 MC381.upd → 通道 4。",
                    text_color=ERR))
                raise
            core.close_camera(self.camera)
            self.camera = None
            self.arm_written = True
            self.after(0, self.refresh_status)
            self.after(0, lambda: self.arm_state.configure(
                text="✓ 临时解锁标记已写入。现在按下面 4 步，在相机上完成升级。", text_color=OK))
            self.after(0, lambda: self.arm_panel.pack(fill="x", padx=18, pady=(8, 4)))
            self.after(0, lambda: self.arm_done_row.pack(
                fill="x", padx=18, pady=(8, 0)))
            self.after(0, lambda: self.arm_btn.pack_forget())
            self.after(0, lambda: self.set_action_btn(self.arm_done, True))
            self.after(0, lambda: self.arm_cam_state.configure(
                text="● 解锁标记已写入（相机可以拔 USB 了）", text_color=OK))
            self.after(0, lambda: self.set_hint(
                "现在去相机：拔 USB → 按回放 → 确认 1.2→1.3 → 等进度条。", WARN))
        self._run(work)

    def _finish_arm(self):
        self.arm_written = False
        self._mark_done(3)
        self.show_step(4)

    def _step_verify(self):
        f = self.step_body
        key_line(f, "现在做：确认底座已经生效。", pady=(14, 8))
        ctk.CTkLabel(
            f, text="1  相机重启后，菜单里的版本应显示 1.0（正常，这是底座）\n"
                    "2  重新进服务模式：关机 → 按住 DISP+AF/AE 开机到画面出现 → USB 选 PC",
            text_color=TEXT, justify="left",
            font=ctk.CTkFont(FONT, 12)).pack(anchor="w", padx=18, pady=4)
        self.verify_state = ctk.CTkLabel(f, text="", text_color=MUTED,
                                         font=ctk.CTkFont(FONT, 12, "bold"), wraplength=680,
                                         justify="left", anchor="w")
        self.verify_state.pack(fill="x", padx=18, pady=(12, 4))
        row = ctk.CTkFrame(f, fg_color="transparent")
        row.pack(fill="x", padx=18)
        self.verify_btn = ctk.CTkButton(row, text="检测并验证底座", height=38, width=170,
                                        command=self.do_verify)
        self.style_action_btn(self.verify_btn, primary=True)
        self.verify_btn.pack(side="left", padx=(0, 2))
        InfoTip(row, "验证前先做：① 拔掉 USB 线；② 相机应已自动重启（没重启就拔电池 10 秒再开机）；\n"
                     "③ 确认版本显示 1.0；④ 重新进服务模式（关机 → DISP+AF/AE 开机 → USB 选 PC）；\n"
                     "⑤ 回来点「检测并验证底座」。", width=400).pack(side="left", padx=(0, 10))
        ctk.CTkButton(row, text="黑屏 / 开不了机？去救砖页", height=38,
                      fg_color="#3a1a1d", hover_color="#4a2024", text_color="#fca5a5",
                      command=self._open_rescue_brick).pack(side="left")

        nav = ctk.CTkFrame(f, fg_color="transparent")
        nav.pack(fill="x", padx=18, pady=(14, 14))
        ctk.CTkButton(nav, text="← 上一步", height=38, fg_color=CARD2,
                      hover_color="#2a3440",
                      command=lambda: self.show_step(3)).pack(side="left")
        self.verify_next_btn = ctk.CTkButton(
            nav, text="下一步：安装插件 + LUT →", height=38, width=220,
            command=lambda: self.show_step(5))
        self.style_action_btn(self.verify_next_btn, primary=True)
        self.verify_next_btn.pack(side="right")
        self.set_action_btn(self.verify_next_btn, 4 in self.install_done)
        if 4 in self.install_done:
            self.verify_state.configure(text="✓ 底座入口已验证；可以进入下一步。", text_color=OK)

    def do_verify(self):
        self.install_done.discard(4)
        self._update_step_bar()
        self.set_action_btn(self.verify_next_btn, False)
        self.set_action_btn(self.verify_btn, False)
        self.verify_state.configure(text="正在检测相机并读取底座入口…", text_color=WARN)

        def work():
            try:
                n = core.find_camera(self.log)
            except Exception as e:
                self.after(0, lambda: self.set_action_btn(self.verify_btn, True))
                self.after(0, lambda: self.verify_state.configure(
                    text=f"检测不到相机：{e}\n请确认相机在服务模式、USB 选了 PC、驱动已装。",
                    text_color=ERR))
                return
            try:
                try:
                    r = core.verify_camera(n, self.log)
                finally:
                    core.close_camera(n)
            except Exception:
                self.after(0, lambda: self.set_action_btn(self.verify_btn, True))
                raise
            if r.get("hook_ok"):
                self.after(0, lambda: self.verify_state.configure(
                    text="✓ 底座入口正确，底座已生效。", text_color=OK))
                self.after(0, lambda: self.set_hint("✓ 底座已验证通过。", OK))
                self.after(0, lambda: self._mark_done(4))
                self.after(0, lambda: self.set_action_btn(self.verify_next_btn, True))
                self.after(0, lambda: self.set_action_btn(self.verify_btn, True))
                self.after(0, lambda: self.verify_btn.configure(text="重新验证"))
            else:
                self.after(0, lambda: self.verify_state.configure(
                    text="没有读到正确的底座入口。先确认相机版本显示 1.0；"
                         "如果版本是 1.2，说明刷入没有完成，不要继续装插件。\n"
                         "如果相机黑屏/开不了机，点下面的「黑屏 / 开不了机？去救砖页」。",
                    text_color=WARN))
                self.after(0, lambda: self.set_hint(
                    "底座入口未确认：先解决这一步，不要继续。", WARN))
                self.after(0, lambda: self.set_action_btn(self.verify_btn, True))
        self._run(work)

    def _step_plugin_install(self):
        f = self.step_body
        key_line(f, "现在做：把插件写进 SD 卡（就是刚才刷底座用的那张卡）。", pady=(14, 8))
        how = ctk.CTkFrame(f, fg_color=CARD2, corner_radius=10)
        how.pack(fill="x", padx=18, pady=(0, 10))
        ctk.CTkLabel(
            how,
            text="怎么让电脑读到卡：\n"
                 "①  相机正常开机（不要进服务模式）\n"
                 "②  插 USB，电脑会多出一个盘符\n"
                 "③  回来点「刷新」，在上面选这个盘",
            text_color=TEXT, justify="left",
            font=ctk.CTkFont(FONT, 12)).pack(anchor="w", padx=14, pady=(10, 2))
        hr = ctk.CTkFrame(how, fg_color="transparent")
        hr.pack(fill="x", padx=10, pady=(0, 8))
        ctk.CTkLabel(hr, text="还是读不到：把卡从相机拔出，插到电脑读卡器，再点「刷新」。",
                     text_color=MUTED, font=ctk.CTkFont(FONT, 11)).pack(side="left", padx=(4, 0))

        card_row = self._card_selector(f)
        InfoTip(card_row, "刷底座用的就是这张卡；中途换过卡的话，这里选回你要写插件的那张。",
                inline=False).pack(
            side="left", padx=(4, 0))
        self.card_info = ctk.CTkLabel(f, text="", text_color=MUTED,
                                      font=ctk.CTkFont(FONT, 11), wraplength=680, justify="left")

        self.plugin_install_state = ctk.CTkLabel(
            f, text="", text_color=MUTED, font=ctk.CTkFont(FONT, 12, "bold"),
            wraplength=680, justify="left", anchor="w")
        self._card_info_before = self.plugin_install_state
        self._card_info()

        nav = ctk.CTkFrame(f, fg_color="transparent")
        # 操作按钮在“写完之后”说明之前：1000×700 下不用滚动就能点到。
        nav.pack(fill="x", padx=18, pady=(8, 12))
        self._plugin_state_before = nav
        self._card_info_fallback = nav
        ctk.CTkButton(nav, text="← 上一步", height=38, fg_color=CARD2,
                      hover_color="#2a3440",
                      command=lambda: self.show_step(4)).pack(side="left")
        self.finish_btn = ctk.CTkButton(
            nav, text="完成：去看相机怎么用 →", height=38, width=210,
            command=self._finish_plugin_install)
        self.style_action_btn(self.finish_btn, primary=True)
        self.finish_btn.pack(side="right")
        self.install_plugin_btn = ctk.CTkButton(
            nav, text="写入插件 + LUT", height=38, width=180,
            command=self.do_install_plugin)
        self.style_action_btn(self.install_plugin_btn, primary=True)
        self.install_plugin_btn.pack(side="right", padx=(0, 8))
        InfoTip(nav, "写入 4 个文件：插件程序、字库、推荐 24 个 LUT、名字表，"
                     "并自动删除卡上的底座固件 G95__V13.bin。\n"
                     "以后换 LUT 去「LUT 管理」，不用再走这里。", width=380).pack(
                         side="right", padx=(0, 2))
        self.set_action_btn(self.finish_btn, 5 in self.install_done)
        self.set_action_btn(self.install_plugin_btn,
                            bool(self.card_root) and 4 in self.install_done)
        if 4 not in self.install_done:
            self.install_plugin_btn.configure(text="先完成第 5 步验证底座")

        post = ctk.CTkFrame(f, fg_color=CARD2, corner_radius=10)
        post.pack(fill="x", padx=18, pady=(0, 14))
        ctk.CTkLabel(post, text="写完之后（相机第一次加载插件）：", text_color=TEXT,
                     font=ctk.CTkFont(FONT, 13, "bold")).pack(anchor="w", padx=14, pady=(10, 2))
        ctk.CTkLabel(
            post,
            text="1  拔电池 10 秒，再装回开机\n"
                 "2  按一次「回放」键，等 1–2 秒\n"
                 "3  长按 MENU 约 1 秒，打开插件菜单 → 胶片与色彩 → 打开胶片开关",
            text_color=TEXT, justify="left",
            font=ctk.CTkFont(FONT, 12)).pack(anchor="w", padx=14, pady=(0, 10))
        if 5 in self.install_done:
            self._set_plugin_install_state(
                "✓ 插件已经写好；拔电池 10 秒后开机，然后去「相机怎么用」看菜单。", OK)

    def _set_plugin_install_state(self, text: str, color: str):
        """第 6 步的状态行：有内容才占位置（空行会把按钮往下挤）。"""
        lbl = getattr(self, "plugin_install_state", None)
        if lbl is None or not lbl.winfo_exists():
            return
        lbl.configure(text=text, text_color=color)
        if not text:
            if lbl.winfo_manager():
                lbl.pack_forget()
            return
        if not lbl.winfo_manager():
            lbl.pack(fill="x", padx=18, pady=(10, 4),
                     before=self._packed(getattr(self, "_plugin_state_before", None)))

    def do_install_plugin(self):
        if 4 not in self.install_done:
            messagebox.showwarning(
                "还没验证底座",
                "请先完成第 5 步「验证底座」，再写插件。\n\n"
                "如果你只是给已经装好底座的相机换插件，请去「插件更新」页，不要走首次安装。")
            return
        if not self.card_root:
            messagebox.showwarning("缺少 SD 卡", "请插入 SD 卡并刷新")
            return
        self.install_busy = True
        self.install_done.discard(5)
        self._update_step_bar()
        self.set_action_btn(self.finish_btn, False)
        self.set_action_btn(self.install_plugin_btn, False)
        self._set_plugin_install_state("正在写入插件、字体、LUT、名字表…", WARN)

        def work():
            try:
                slots = luts.recommended_slots()
                pack_tmp = os.path.join(core.user_data_dir(), "G95LUTS_RECOMMENDED.NEW.bin")
                names_tmp = os.path.join(core.user_data_dir(), "G95NAMES_RECOMMENDED.NEW.bin")
                luts.write_pack(pack_tmp, slots)
                luts.write_names(names_tmp, slots)
                res = core.write_plugin_card(
                    self.card_root, self.log,
                    ldr=core.asset("G95LDR_NAMES.BIN"),
                    font=core.asset("G95FONT_NAMES.BIN"),
                    lut_pack=pack_tmp,
                    names=names_tmp,
                    remove_firmware=True)
            except Exception:
                self.install_busy = False
                self.after(0, lambda: self.set_action_btn(self.install_plugin_btn, True))
                raise
            self.install_busy = False
            self.after(0, lambda: self._set_plugin_install_state(
                "✓ 插件、字体、LUT、名字表已写入；已删除卡上的 G95__V13.bin，"
                "按回放不会再提示更新。现在拔电池 10 秒，再装回开机。", OK))
            self.after(0, lambda: self.set_hint(
                "✓ 插件已写入，底座固件已清理：拔电池 10 秒 → 开机 → 按一次回放 → 长按 MENU。", OK))
            self.after(0, lambda: self._mark_done(5))
            self.after(0, lambda: self.set_action_btn(self.finish_btn, True))
            self.log("插件写入完成：" + ", ".join(f"{k}={v[:12]}…" for k, v in res.items()))
        self._run(work)

    def _finish_plugin_install(self):
        self._mark_done(5)
        self.show_page("camera")

    # ------------------------------------------------------------ LUT page
    def _page_luts(self):
        f = self._new_page("luts")
        self._card_selector(f)

        # 卡上没插件时，只写 LUT 不会生效——先提醒，避免白忙。
        self.lut_plugin_warn = ctk.CTkFrame(
            f, fg_color="#2a1e12", corner_radius=8,
            border_color="#7c4a12", border_width=1)
        ctk.CTkLabel(
            self.lut_plugin_warn,
            text="⚠ 这张卡上还没有插件：只写 LUT 不会生效。先到「插件更新」写入通用版。",
            text_color=WARN, font=ctk.CTkFont(FONT, 11)).pack(side="left", padx=10, pady=6)
        ctk.CTkButton(self.lut_plugin_warn, text="去插件更新", width=100, height=26,
                      fg_color=CARD2, hover_color="#2a3440",
                      command=lambda: self.show_page("plugin")).pack(side="right", padx=8, pady=4)
        self.lut_plugin_warn.pack_forget()

        # 一行搞定：左边一键填入推荐 24，右边写入。
        self.quick_card = quick = ctk.CTkFrame(f, fg_color=CARD, corner_radius=12)
        quick.pack(fill="x", padx=2, pady=(0, 6))
        qleft = ctk.CTkFrame(quick, fg_color="transparent")
        qleft.pack(side="left", fill="x", expand=True, padx=(14, 8), pady=10)
        qrow = ctk.CTkFrame(qleft, fg_color="transparent")
        qrow.pack(fill="x")
        self.quick_fill_btn = ctk.CTkButton(
            qrow, text="常见24个LUT懒人省心", height=40, width=220,
            command=self.apply_recommended)
        self.style_action_btn(self.quick_fill_btn, primary=True)
        self.quick_fill_btn.pack(side="left")
        InfoTip(qrow, "一键把「推荐 24 个」填进右边的 24 槽：12 个富士 + 12 个胶片模拟，"
                      "覆盖日常、人像、风光、街拍、电影、黑白、低光、复古。\n"
                      "只是填好草稿，不会立刻写卡；满意再点右边的「写入 SD 卡（生效）」。",
                width=380).pack(side="left", padx=(8, 0))
        ctk.CTkLabel(qleft, text="不想挑就点它；想自己挑，在左边选 LUT 后点「用选中的 LUT」。",
                     text_color=MUTED, justify="left", wraplength=520,
                     font=ctk.CTkFont(FONT, 11)).pack(anchor="w", pady=(4, 0))
        qright = ctk.CTkFrame(quick, fg_color="transparent")
        qright.pack(side="right", padx=(8, 14), pady=10)
        self.draft_state = ctk.CTkLabel(qright, text="草稿：空", text_color=MUTED,
                                        font=ctk.CTkFont(FONT, 11), justify="right")
        self.draft_state.pack(anchor="e", pady=(0, 6))
        wrow = ctk.CTkFrame(qright, fg_color="transparent")
        wrow.pack(anchor="e")
        self.write_btn = ctk.CTkButton(
            wrow, text="写入 SD 卡（生效）", height=42, width=200,
            command=self.write_pack)
        self.style_action_btn(self.write_btn, primary=True)
        self.write_btn.pack(side="left")
        InfoTip(wrow, "把右边准备好的 24 槽写进卡。写完：拔电池 10 秒 → 开机 → 按一次「回放」"
                      "→ 长按 MENU 打开菜单。").pack(side="left", padx=(6, 0))

        self.lut_step_texts = ["① 准备 24 槽", "② 写入 SD 卡", "③ 拔电池 10 秒再开机"]
        lrow, self.lut_step_labels = self._make_step_strip(f, self.lut_step_texts)
        lrow.pack(anchor="w", padx=4, pady=(0, 4))
        self._refresh_lut_steps()


        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("Wizard.Treeview", background=CARD, fieldbackground=CARD,
                        foreground=TEXT, rowheight=26, borderwidth=0,
                        font=(FONT, 11))
        style.configure("Wizard.Treeview.Heading", background=CARD2,
                        foreground=MUTED, font=(FONT, 11, "bold"))

        # 底部工具栏先占好位置，再把主区域撑满，避免按钮被挤出窗口。
        brow = ctk.CTkFrame(f, fg_color="transparent")
        brow.pack(side="bottom", fill="x", pady=(6, 2))
        self.backup_btn = ctk.CTkButton(
            brow, text="备份卡上 24 槽", width=120, height=34,
            command=self.backup_pack)
        self.style_action_btn(self.backup_btn)
        self.backup_btn.pack(side="left", padx=(0, 2))
        InfoTip(brow, "把卡上现有的 24 槽和名字存到电脑的用户数据文件夹；"
                      "以后可以用「恢复备份」原样写回。").pack(side="left", padx=(0, 10))
        self.restore_btn = ctk.CTkButton(
            brow, text="恢复备份", width=100, height=34,
            command=self.restore_pack)
        self.style_action_btn(self.restore_btn)
        self.restore_btn.pack(side="left", padx=(0, 2))
        InfoTip(brow, "选一个以前的备份，把当时的 24 槽和名字写回卡。").pack(side="left")

        main = ctk.CTkFrame(f, fg_color="transparent")
        main.grid_columnconfigure(0, weight=1, uniform="lutcols")
        main.grid_columnconfigure(1, weight=1, uniform="lutcols")
        main.grid_rowconfigure(0, weight=1)

        left = ctk.CTkFrame(main, fg_color=CARD, corner_radius=12)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        left.grid_rowconfigure(2, weight=1)
        left.grid_columnconfigure(0, weight=1)
        lhead = ctk.CTkFrame(left, fg_color="transparent")
        lhead.grid(row=0, column=0, sticky="we", padx=12, pady=(10, 2))
        lhead.grid_columnconfigure(0, weight=1)
        ltitle = ctk.CTkFrame(lhead, fg_color="transparent")
        ltitle.grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(ltitle, text="我的 LUT 库", text_color=TEXT,
                     font=ctk.CTkFont(FONT, 14, "bold")).pack(side="left")
        InfoTip(ltitle, "右边下拉框筛选：「全部」= 库里全部（推荐 24 个排在最前）；"
                        "「当前 24 槽」= 这张卡上现有的 24 个槽；其余按来源 / 分类。").pack(
                            side="left", padx=(6, 0))
        self.lib_count = ctk.CTkLabel(lhead, text="", text_color=MUTED,
                                      font=ctk.CTkFont(FONT, 10))
        self.lib_count.grid(row=0, column=1, sticky="e", padx=(0, 8))
        self.lut_filter = ctk.CTkOptionMenu(
            lhead, values=["全部", "当前 24 槽", "Nova / G85", "Film-Luts"] + [label for _, label in luts.CATEGORIES],
            width=150, height=28, command=lambda _v: self._refresh_lut_trees())
        self.lut_filter.set("全部")
        self.lut_filter.grid(row=0, column=2, sticky="e")
        ctk.CTkLabel(left, text="", height=6).grid(row=1, column=0)
        lt = ctk.CTkFrame(left, fg_color="transparent")
        lt.grid(row=2, column=0, sticky="nsew", padx=8)
        self.lib_tree_box = lt
        # 第一次用：库里是空的，直接告诉他该点哪个按钮。
        self.lib_empty = ctk.CTkLabel(
            left, text="LUT 库是空的。\n点下面的「载入内置 LUT 库」，一次导入 374 个（只需一次）。",
            text_color=MUTED, fg_color=CARD2, corner_radius=12,
            justify="center", wraplength=320, font=ctk.CTkFont(FONT, 12))
        self.lib_empty.grid(row=2, column=0, sticky="nsew", padx=8, pady=8)
        self.lib_empty.grid_remove()
        self.library_tree = ttk.Treeview(lt, columns=("slot", "name", "category", "style", "source"),
                                         show="headings", height=12, style="Wizard.Treeview",
                                         selectmode="extended")
        self.library_tree.heading("slot", text="槽")
        self.library_tree.heading("name", text="LUT 名称")
        self.library_tree.heading("category", text="分类")
        self.library_tree.heading("style", text="风格")
        self.library_tree.heading("source", text="来源")
        self.library_tree.column("#0", width=0, stretch=False)
        self.library_tree.column("slot", width=28, anchor="center")
        self.library_tree.column("name", width=118, anchor="w")
        self.library_tree.column("category", width=60, anchor="w")
        self.library_tree.column("style", width=38, anchor="w")
        self.library_tree.column("source", width=76, anchor="w")
        lsb = ttk.Scrollbar(lt, orient="vertical", command=self.library_tree.yview)
        self.library_tree.configure(yscrollcommand=lsb.set)
        self.library_tree.pack(side="left", fill="both", expand=True)
        lsb.pack(side="right", fill="y")
        self.library_tree.bind(
            "<Control-a>",
            lambda _e: (self.library_tree.selection_set(self.library_tree.get_children()), "break")[1])
        self.library_tree.bind("<<TreeviewSelect>>", self._on_lib_select)
        self.library_tree.bind("<Double-1>", lambda _e: self.open_preview("library"))
        # 底部按钮分两行：最窄窗口（1000 宽）下左栏只有约 380 像素，一行放不下。
        lfoot = ctk.CTkFrame(left, fg_color="transparent")
        lfoot.grid(row=3, column=0, sticky="we", padx=8, pady=(6, 8))
        lrow = ctk.CTkFrame(lfoot, fg_color="transparent")
        lrow.pack(fill="x")
        self.load_builtin_btn = ctk.CTkButton(
            lrow, text="载入内置 LUT 库", height=34, width=150,
            command=self.load_builtin_library)
        self.style_action_btn(self.load_builtin_btn)
        self.load_builtin_btn.pack(side="left", padx=(0, 2))
        InfoTip(lrow, "一次导入 Nova 326 + Film-Luts 24；加上自带的富士 24 个，一共 374 个。"
                      "之后自动保存，不用再点。").pack(side="left")
        lrow2 = ctk.CTkFrame(lfoot, fg_color="transparent")
        lrow2.pack(fill="x", pady=(6, 0))
        ctk.CTkButton(lrow2, text="导入 .cube", height=34, width=100, fg_color=CARD2,
                      hover_color="#2a3440",
                      command=self.import_library).pack(side="left", padx=(0, 2))
        InfoTip(lrow2, "导入你自己的 .cube 文件（可多选）。不要用 Log 专用 LUT："
                       "G95 没有 Log，套上会偏灰偏色。").pack(side="left", padx=(0, 10))
        ctk.CTkButton(lrow2, text="删除", width=60, height=34, fg_color=CARD2,
                      hover_color="#2a3440", command=self.remove_library).pack(
                          side="left", padx=(0, 2))
        InfoTip(lrow2, "从「我的 LUT 库」删除选中的 LUT；不影响卡上内容。").pack(side="left")

        right = ctk.CTkFrame(main, fg_color=CARD, corner_radius=12)
        right.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        right.grid_rowconfigure(2, weight=1)
        right.grid_columnconfigure(0, weight=1)
        rhead = ctk.CTkFrame(right, fg_color="transparent")
        rhead.grid(row=0, column=0, columnspan=2, sticky="we", padx=12, pady=(10, 2))
        rhead.grid_columnconfigure(0, weight=1)
        self.slot_header = ctk.CTkLabel(rhead, text="待写入相机 24 槽（空）", text_color=TEXT,
                                        height=28,
                                        font=ctk.CTkFont(FONT, 14, "bold"))
        self.slot_header.grid(row=0, column=0, sticky="w")
        self.load_card_btn = ctk.CTkButton(
            rhead, text="读取卡上 LUT", width=110, height=28,
            command=self.load_card_draft)
        self.style_action_btn(self.load_card_btn, primary=True)
        self.load_card_btn.grid(row=0, column=1, sticky="e", padx=(0, 4))
        InfoTip(rhead, "把卡上现有的 24 槽读进右边；改完再点「写入 SD 卡（生效）」写回。").grid(
            row=0, column=2, sticky="e")
        ctk.CTkLabel(right, text="", height=6).grid(row=1, column=0, columnspan=2)
        self.slot_container = ctk.CTkFrame(right, fg_color="transparent")
        self.slot_container.grid(row=2, column=0, sticky="nsew", padx=8)
        self.slot_empty = ctk.CTkLabel(
            right,
            text="这里是准备写进相机的 24 个。\n"
                 "最省事：点上面的「常见24个LUT懒人省心」。\n"
                 "也可以在左边选 LUT，再点「用选中的 LUT」。",
            text_color=MUTED, fg_color=CARD2, corner_radius=12,
            justify="center", wraplength=320,
            font=ctk.CTkFont(FONT, 12))
        self.slot_empty.grid(row=2, column=0, sticky="nsew", padx=8, pady=8)
        self.slot_empty.grid_remove()
        rt = self.slot_container
        self.slot_tree = ttk.Treeview(rt, columns=("slot", "cam", "src", "category", "style"),
                                      show="headings", height=12, style="Wizard.Treeview",
                                      selectmode="extended")
        self.slot_tree.heading("slot", text="槽")
        self.slot_tree.heading("cam", text="相机菜单名")
        self.slot_tree.heading("src", text="来源")
        self.slot_tree.heading("category", text="分类")
        self.slot_tree.heading("style", text="风格")
        self.slot_tree.column("#0", width=0, stretch=False)
        self.slot_tree.column("slot", width=26, anchor="w")
        self.slot_tree.column("cam", width=108, anchor="w")
        self.slot_tree.column("src", width=82, anchor="w")
        self.slot_tree.column("category", width=60, anchor="w")
        self.slot_tree.column("style", width=38, anchor="w")
        rsb = ttk.Scrollbar(rt, orient="vertical", command=self.slot_tree.yview)
        self.slot_tree.configure(yscrollcommand=rsb.set)
        self.slot_tree.pack(side="left", fill="both", expand=True)
        rsb.pack(side="right", fill="y")
        self.slot_tree.bind(
            "<Control-a>",
            lambda _e: (self.slot_tree.selection_set(self.slot_tree.get_children()), "break")[1])
        self.slot_tree.bind("<Double-1>", lambda _e: self.open_preview("slot"))
        self.slot_tree.bind("<<TreeviewSelect>>",
                            lambda _e: self._update_slot_btns())
        bfoot = ctk.CTkFrame(right, fg_color="transparent")
        bfoot.grid(row=3, column=0, sticky="we", padx=8, pady=(6, 8))
        batch = ctk.CTkFrame(bfoot, fg_color="transparent")
        batch.pack(fill="x")
        self.fill_btn = ctk.CTkButton(
            batch, text="用选中的 LUT", width=140, height=34,
            command=self.batch_rebuild, state="disabled")
        self.style_action_btn(self.fill_btn)
        self.fill_btn.pack(side="left", padx=(0, 2))
        InfoTip(batch, "在左边选 1–24 个（按住 Ctrl / Shift 可以多选），按顺序填进 1–24 槽。").pack(
            side="left")
        batch2 = ctk.CTkFrame(bfoot, fg_color="transparent")
        batch2.pack(fill="x", pady=(6, 0))
        self.replace_btn = ctk.CTkButton(
            batch2, text="替换槽位", width=96, height=34, command=self.batch_replace)
        self.style_action_btn(self.replace_btn)
        self.replace_btn.pack(side="left", padx=(0, 2))
        InfoTip(batch2, "左边选几个 LUT、右边选几个槽，按顺序一一替换。").pack(
            side="left", padx=(0, 10))
        ctk.CTkButton(batch2, text="清空", width=70, height=34,
                      fg_color=CARD2, hover_color="#2a3440",
                      command=self.clear_draft).pack(side="left", padx=(0, 2))
        InfoTip(batch2, "清掉右边准备好的 24 槽，不影响卡上的内容。").pack(side="left", padx=(0, 10))
        ctk.CTkButton(batch2, text="预览", width=70, height=34,
                      fg_color=CARD2, hover_color="#2a3440",
                      command=lambda: self.open_preview()).pack(side="left", padx=(0, 2))
        InfoTip(batch2, "在任意一边选中一行再点；双击一行也可以预览。").pack(side="left")

        main.pack(fill="both", expand=True, pady=(4, 2))
        self._sync_lut_buttons()

    def _on_lib_select(self, _event=None):
        self._update_fill_btn()
        self._update_slot_btns()

    def _update_slot_btns(self):
        if not hasattr(self, "slot_tree"):
            return
        draft = getattr(self, "draft_active", False)
        n_slots = len(self.slot_tree.selection())
        n_lib = len(self.library_tree.selection())
        if hasattr(self, "replace_btn"):
            self.set_action_btn(self.replace_btn, bool(draft and n_slots and n_lib))


    def _maybe_autoload_library(self):
        """First run: remind the user to load once; never auto-import."""
        if self.builtin_autoload_tried:
            return
        self.builtin_autoload_tried = True
        lib = getattr(self, "library", [])
        if any(e.get("kind") == "nova" for e in lib):
            return
        if len(lib) > luts.SLOTS:
            return
        self.log("第一次使用：请点「载入内置 LUT 库」，载入一次以后会自动保存。")
        self.set_hint("第一次用：先点左边的「载入内置 LUT 库」。", WARN)

    def reload_pack(self):
        try:
            pack, source = luts.read_card_pack(self.card_root) if self.card_root else (
                luts.read_pack(luts.default_pack()), "default")
            self.card_slots = [dict(s) for s in pack["slots"]]
            self.slots = [luts.unused_slot(i) for i in range(luts.SLOTS)]
            self.draft_active = False
            self.just_written = False
            self.pack_source = source
            self.library = luts.load_library()
            label = "卡上" if source == "card" else "内置"
            self.library = luts.sync_card_library(
                self.card_root or "", pack, self.library, source_label=label)
            if hasattr(self, "lut_filter"):
                self.lut_filter.set("全部")
            self.log(f"LUT 包来源：{'SD 卡' if source == 'card' else '内置默认'}  CRC {pack['crc32']}")
            self._refresh_lut_trees()
        except Exception as e:
            self.log("读取 LUT 包失败：" + str(e))

    def load_card_draft(self):
        if not self.card_root:
            messagebox.showwarning("没有 SD 卡", "请插入 SD 卡并刷新")
            return
        if getattr(self, "draft_active", False) and not messagebox.askyesno(
                "读取卡上 LUT",
                "右侧草稿会被卡上现有的 24 槽 LUT 替换（不会立刻写卡）。继续？"):
            return
        self.reload_pack()
        if not self.card_slots:
            return
        self.slots = [dict(s) for s in self.card_slots]
        self.draft_active = True
        self.just_written = False
        self._refresh_lut_trees()
        self.log("已把卡上现有 LUT 载入到右侧草稿")
        self.set_hint("已读取卡上 LUT；改完后点「写入 SD 卡（生效）」。", OK)

    def _refresh_lut_steps(self):
        if not hasattr(self, "lut_step_labels"):
            return
        if getattr(self, "just_written", False):
            current = 2
        elif getattr(self, "draft_active", False):
            current = 1
        else:
            current = 0
        self._paint_step_strip(self.lut_step_labels,
                               self.lut_step_texts, current)

    def _refresh_lut_trees(self):
        if not hasattr(self, "library_tree"):
            return
        lib = getattr(self, "library", [])
        base_values = ["全部", "当前 24 槽", "Nova / G85", "Film-Luts"]
        counts: dict[str, int] = {}
        for e in lib:
            if e.get("kind") == "card":
                continue
            cat = e.get("category") or "uncategorized"
            counts[cat] = counts.get(cat, 0) + 1
        values = base_values + [label for cat, label in luts.CATEGORIES if counts.get(cat)]
        if list(self.lut_filter.cget("values")) != values:
            self.lut_filter.configure(values=values)
        flt = self.lut_filter.get()
        if flt not in values:
            flt = "全部"
            self.lut_filter.set(flt)
        show_slot = (flt == "当前 24 槽")
        recs = luts.recommended_entries(lib)
        rec_ids = {e.get("id") for e in recs}
        if flt == "全部":
            order = {e.get("id"): i for i, e in enumerate(recs)}
            items = sorted(lib, key=lambda e: ((0, order[e["id"]]) if e.get("id") in order
                                               else (1, 0)))
        else:
            items = lib
        self.library_tree.configure(displaycolumns=(
            ("slot", "name", "category", "style", "source") if show_slot
            else ("name", "category", "style", "source")))
        self.library_tree.delete(*self.library_tree.get_children())
        shown = 0
        for e in items:
            cat = e.get("category") or "uncategorized"
            label = luts.CATEGORY_LABELS.get(cat, "未分类")
            is_card = e.get("kind") == "card"
            if flt == "当前 24 槽":
                if not is_card:
                    continue
            elif flt == "Nova / G85":
                if e.get("kind") != "nova":
                    continue
            elif flt == "Film-Luts":
                if e.get("kind") != "cube" or luts.source_project(e) != "Film-Luts":
                    continue
            elif flt == "全部":
                if is_card:
                    continue
            elif label != flt:
                continue
            slot_txt = str(int(e.get("slot", 0)) + 1) if show_slot and is_card and "slot" in e else ""
            source_txt = luts.source_project(e)
            style = luts.STYLE_LABELS.get(e.get("style", "neutral"), "自然")
            star = "★ " if e.get("id") in rec_ids else ""
            self.library_tree.insert("", "end", iid=e["id"],
                                     values=(slot_txt, star + e["name"], label, style, source_txt))
            shown += 1
        if hasattr(self, "lib_count"):
            self.lib_count.configure(text=f"{shown} 个")
        # 库是空的 → 显示“点这里载入”，并把载入按钮变成蓝色主按钮。
        lib_empty = not any(e.get("kind") != "card" for e in lib)
        if hasattr(self, "lib_empty"):
            if lib_empty:
                self.lib_tree_box.grid_remove()
                self.lib_empty.grid()
            else:
                self.lib_empty.grid_remove()
                self.lib_tree_box.grid()
        if hasattr(self, "load_builtin_btn"):
            self.style_action_btn(self.load_builtin_btn, primary=lib_empty)
            self.set_action_btn(self.load_builtin_btn, True)
        self._update_fill_btn()
        self.slot_tree.delete(*self.slot_tree.get_children())
        if not getattr(self, "draft_active", False):
            if hasattr(self, "slot_container"):
                self.slot_container.grid_remove()
            if hasattr(self, "slot_empty"):
                self.slot_empty.grid()
            if hasattr(self, "slot_header"):
                self.slot_header.configure(text="待写入相机 24 槽（空）")
            self._sync_lut_buttons()
            self._update_slot_btns()
            self._refresh_lut_steps()
            return
        if hasattr(self, "slot_empty"):
            self.slot_empty.grid_remove()
        if hasattr(self, "slot_container"):
            self.slot_container.grid()
        for s in self.slots:
            cat = s.get("category") or "uncategorized"
            style = luts.STYLE_LABELS.get(s.get("style", "neutral"), "自然")
            self.slot_tree.insert("", "end", iid=str(s["slot"]),
                                  values=(s["slot"] + 1, s["name"], s.get("source", ""),
                                          luts.CATEGORY_LABELS.get(cat, "未分类"), style))
        if hasattr(self, "slot_header"):
            active = sum(1 for s in self.slots
                         if s.get("name") != "未启用" and int(s.get("flags", 7)) != 0)
            self.slot_header.configure(
                text=f"待写入相机 24 槽（已用 {active}，未启用 {luts.SLOTS - active}）")
        self._sync_lut_buttons()
        self._update_slot_btns()
        self._refresh_lut_steps()

    def import_library(self):
        paths = filedialog.askopenfilenames(
            title="选择 .cube LUT（可多选）",
            filetypes=[("3D LUT", "*.cube"), ("All", "*.*")])
        if not paths:
            return

        def work():
            before = {e["id"] for e in self.library}
            entries, errors = luts.import_cubes(list(paths))
            new_ids = [e["id"] for e in entries if e["id"] not in before]
            self.library = entries
            def done():
                self.lut_filter.set("全部")
                self._refresh_lut_trees()
                kids = set(self.library_tree.get_children())
                if 0 < len(new_ids) <= 24:
                    self.library_tree.selection_set([i for i in new_ids if i in kids])
            self.after(0, done)
            self.log(f"已导入 {len(paths) - len(errors)} 个 LUT 到本地库")
            if len(new_ids) > 24:
                self.log("导入超过 24 个：请先在左边挑 24 个，再点「用选中 N 个 LUT」。")
            for e in errors:
                self.log("导入失败：" + e)
            self.log("导入完成：选中想用的 LUT，再点「用选中 N 个 LUT」。")
        self._run(work)

    def load_builtin_library(self):
        def work():
            entries, nova, film, errors = luts.import_builtin_library()
            self.library = entries

            def done():
                self.lut_filter.set("全部")
                self._refresh_lut_trees()
            self.after(0, done)
            self.log(f"内置 LUT 库已就绪：Nova {nova} 条 + Film-Luts {film} 条")
            for e in errors:
                self.log("内置 Film-Luts 导入失败：" + e)
            self.log("最省事：直接点「常见24个LUT懒人省心」；也可以自己挑，再点「用选中 N 个 LUT」。")
            self.set_hint("内置 LUT 库已载入；想省事就点「常见24个LUT懒人省心」。", OK)
        self._run(work)

    def remove_library(self):
        sel = self.library_tree.selection()
        if not sel:
            messagebox.showwarning("先选库项", "请在左边选中要删除的 LUT")
            return
        for eid in sel:
            self.library = luts.remove_library_item(self.library, eid)
        self._refresh_lut_trees()
        self.log("已从本地库删除选中 LUT（相机槽位未变）")

    def _ordered_selection(self, tree) -> list[str]:
        sel = set(tree.selection())
        return [iid for iid in tree.get_children() if iid in sel]

    def _update_fill_btn(self, _event=None):
        if not hasattr(self, "fill_btn"):
            return
        n = len(self._ordered_selection(self.library_tree))
        if n == 0:
            self.fill_btn.configure(text="用选中的 LUT")
            self.set_action_btn(self.fill_btn, False)
        elif n > luts.SLOTS:
            self.fill_btn.configure(text=f"最多选 {luts.SLOTS} 个")
            self.set_action_btn(self.fill_btn, False)
        else:
            self.fill_btn.configure(text=f"用选中 {n} 个 LUT")
            self.set_action_btn(self.fill_btn, True)

    def _sync_current_library(self):
        """Refresh the 'current 24 slots' group from the pending slot list."""
        try:
            self.library = luts.sync_card_library(
                self.card_root or "", {"slots": self.slots},
                self.library, source_label="当前")
        except Exception as exc:
            self.log("同步当前 24 槽失败：" + str(exc))
        self._refresh_lut_trees()

    def _validate_entry_names(self, entries: list[dict]) -> bool:
        for e in entries:
            name = luts.camera_name(e)
            try:
                luts.encode_name(name)
            except Exception as exc:
                messagebox.showerror(
                    "这个名字不能用",
                    f"{name}\n\n{exc}\n\n"
                    "请先把文件改成相机字库认识的英文名，再导入。")
                return False
        return True

    def apply_recommended(self):
        """Fill all 24 slots with the curated 'most people' set."""
        recs = luts.recommended_entries(getattr(self, "library", []))
        if len(recs) < luts.SLOTS:
            messagebox.showwarning(
                "推荐库不完整",
                f"只找到 {len(recs)} / {luts.SLOTS} 个推荐 LUT。\n\n"
                "请先点「载入内置 LUT 库」，把 Nova 326 + Film-Luts 24 导入，再试。")
            return
        if not self._validate_entry_names(recs):
            return
        preview = "、".join(e.get("name", "") for e in recs[:4])
        if not messagebox.askyesno(
                "常见24个LUT懒人省心",
                "用「适合大部分人」的推荐 24 个覆盖右侧草稿？\n\n"
                f"{preview} …\n\n"
                "这只会修改草稿，不会立刻写卡；\n"
                "确认后还要点「写入 SD 卡（生效）」。"):
            return
        self.log("正在生成推荐 24 个 LUT（约 2–3 秒）…")

        def work():
            luts.batch_rebuild(self.slots, recs)
            self.draft_active = True
            self.just_written = False
            self.after(0, self._sync_current_library)
            self.after(0, lambda: self.set_hint(
                "推荐 24 个已填好；确认右侧列表后点「写入 SD 卡（生效）」。", WARN))
            self.log("已生成推荐 24 个 LUT 草稿（日常/人像/风光/街拍/电影/黑白/低光/复古）；还没写卡")
        self._run(work)

    def batch_rebuild(self):
        ids = self._ordered_selection(self.library_tree)
        if not ids:
            messagebox.showwarning("先选 LUT", "请在左边选中要用的 LUT（可 Ctrl/Shift 多选）")
            return
        by_id = {e["id"]: e for e in self.library}
        entries = [by_id[i] for i in ids if i in by_id]
        if len(entries) > luts.SLOTS:
            messagebox.showerror("太多了", f"最多只能选 {luts.SLOTS} 个 LUT")
            return
        if not self._validate_entry_names(entries):
            return
        rest = luts.SLOTS - len(entries)
        if not messagebox.askyesno(
                "用选中的 LUT 填槽",
                f"用选中的 {len(entries)} 个 LUT 依次填入相机槽 1–{len(entries)}；\n"
                f"其余 {rest} 个槽设为「未启用」（不改变画面）。\n\n继续？"):
            return

        def work():
            luts.batch_rebuild(self.slots, entries)
            self.draft_active = True
            self.just_written = False
            self.after(0, self._sync_current_library)
            self.log(f"已准备右侧草稿：{len(entries)} 个选中 LUT，其余 {rest} 个空着（还没写卡）")
        self._run(work)

    def batch_replace(self):
        if not getattr(self, "draft_active", False):
            messagebox.showwarning(
                "还没有待写入的 24 槽",
                "请先点上面的「常见24个LUT懒人省心」，或选中左边 LUT 后点「用选中的 N 个 LUT」，"
                "也可以点右上角「读取卡上 LUT」。")
            return
        ids = self._ordered_selection(self.library_tree)
        slots = [int(i) for i in self._ordered_selection(self.slot_tree)]
        if not ids:
            messagebox.showwarning("先选 LUT", "请在左边选中要用的 LUT（可 Ctrl/Shift 多选）")
            return
        if not slots:
            messagebox.showwarning("先选槽位", "请在右边选中要替换的槽（可 Ctrl/Shift 多选）")
            return
        if len(ids) != len(slots):
            messagebox.showerror(
                "数量不一致",
                f"左边选了 {len(ids)} 个 LUT，右边选了 {len(slots)} 个槽。\n"
                "两边数量必须相同，按顺序一一对应。")
            return
        by_id = {e["id"]: e for e in self.library}
        entries = [by_id[i] for i in ids if i in by_id]
        if not self._validate_entry_names(entries):
            return
        if not messagebox.askyesno(
                "替换选中槽",
                f"用选中的 {len(entries)} 个 LUT 按顺序替换相机槽 "
                f"{', '.join(str(s + 1) for s in slots)}？\n\n继续？"):
            return

        def work():
            luts.batch_replace(self.slots, entries, slots)
            self.just_written = False
            self.after(0, self._sync_current_library)
            self.log(f"已替换相机槽 {[s + 1 for s in slots]}（还没写卡）")
        self._run(work)

    def clear_draft(self):
        if not getattr(self, "draft_active", False):
            self.log("右侧草稿已经是空的")
            return
        if not messagebox.askyesno(
                "清空草稿",
                "清空右侧“待写入 24 槽”草稿？\n\n"
                "不会修改 SD 卡，也不会删除左侧 LUT 库。"):
            return
        self.slots = [luts.unused_slot(i) for i in range(luts.SLOTS)]
        self.draft_active = False
        self.just_written = False
        self._refresh_lut_trees()
        self.log("已清空右侧草稿（左侧库未变；还没写卡）")


    def _visible_library_entries(self) -> list[dict]:
        by_id = {e["id"]: e for e in getattr(self, "library", [])}
        if not hasattr(self, "library_tree"):
            return []
        return [by_id[i] for i in self.library_tree.get_children() if i in by_id]

    def open_preview(self, source: str | None = None):
        if source == "slot" or (
                source is None and not self.library_tree.selection()
                and self.slot_tree.selection()):
            entries = list(self.slots)
            sel = self._ordered_selection(self.slot_tree)
            start = int(sel[0]) if sel else 0
        else:
            # Preview the whole visible list (not just the selected rows) so
            # ←/→ can walk every LUT in the current filter.
            entries = self._visible_library_entries()
            if not entries:
                entries = list(getattr(self, "library", []))
            start = 0
            sel = self._ordered_selection(self.library_tree)
            if sel:
                start = next(
                    (i for i, e in enumerate(entries) if e.get("id") == sel[0]), 0)
        if not entries:
            messagebox.showwarning("没有 LUT", "当前没有可预览的 LUT")
            return
        from preview_window import PreviewWindow
        win = PreviewWindow(self, entries, start)
        self.preview_windows = getattr(self, "preview_windows", [])
        self.preview_windows.append(win)

    def show_lut_detail(self):
        entry = None
        if self.library_tree.selection():
            eid = self.library_tree.selection()[0]
            entry = next((e for e in self.library if e["id"] == eid), None)
        elif self.slot_tree.selection():
            slot = int(self.slot_tree.selection()[0])
            entry = self.slots[slot]
        if not entry:
            messagebox.showwarning("先选一个", "请先选中本地库或相机槽位里的 LUT")
            return
        m = luts.meta_for_entry(entry)
        desc = " / ".join(m.get("desc") or [])
        text = (f"名称：{entry.get('name','')}\n"
                f"分类：{luts.CATEGORY_LABELS.get(m['category'], '未分类')}\n"
                f"风格：{luts.STYLE_LABELS.get(m['style'], '自然')}\n"
                f"家族：{m.get('family','')}  ({m.get('variant','base')})\n"
                f"说明：{desc}\n"
                f"来源：{entry.get('source','')}")
        messagebox.showinfo("LUT 详情", text)

    def backup_pack(self):
        if not self.card_root:
            messagebox.showwarning("没有 SD 卡", "请插入 SD 卡并刷新")
            return

        def work():
            r = luts.backup_pack(self.card_root)
            self.log(f"已备份 LUT 包：{r['path']}  {r['sha256'][:16]}…")
            if r.get("names_path"):
                self.log(f"已备份名字表：{r['names_path']}  {r['names_sha256'][:16]}…")
            self.after(0, lambda: self.set_hint("✓ 已备份卡上 LUT 和名字表。", OK))
            self.after(0, lambda: messagebox.showinfo(
                "备份完成",
                f"已备份到：\n{r['path']}" +
                (f"\n{r['names_path']}" if r.get("names_path") else "")))
        self._run(work)

    def restore_pack(self):
        if not self.card_root:
            messagebox.showwarning("没有 SD 卡", "请插入 SD 卡并刷新")
            return
        if not luts.list_backups():
            messagebox.showwarning(
                "还没有备份",
                "先点一次「备份卡上 LUT」，以后就能在这里选备份恢复。")
            return
        p = filedialog.askopenfilename(
            title="选择要恢复的 LUT 备份",
            initialdir=luts.backup_dir(),
            filetypes=[("LUT 备份", "G95LUTS_*.bin"), ("All", "*.*")])
        if not p:
            return
        base = os.path.basename(p)
        names = None
        if base.startswith("G95LUTS_") and base.endswith(".bin"):
            ts = base[len("G95LUTS_"):-4]
            np = os.path.join(os.path.dirname(p), f"G95NAMES_{ts}.bin")
            if os.path.isfile(np):
                names = np
        msg = (f"把备份\n{base}\n写回卡？\n\n"
               "会覆盖卡上的 G95LUTS.BIN 和 G95NAMES.BIN；照片不受影响。")
        if not names:
            msg += "\n\n这个备份里没有名字表，恢复时会按 LUT 名字自动生成。"
        if not messagebox.askyesno("恢复备份", msg):
            return
        self.set_action_btn(self.restore_btn, False)
        self.set_hint("正在恢复备份…", WARN)

        def work():
            try:
                r = luts.restore_backup(self.card_root, p, names, self.log)
            except Exception:
                self.after(0, lambda: self.set_action_btn(self.restore_btn, True))
                raise
            self.after(0, lambda: self.set_action_btn(self.restore_btn, True))
            self.after(0, self.reload_pack)
            self.after(0, lambda: self.set_hint("✓ 已恢复备份；拔电池 10 秒再开机。", OK))
            self.after(0, lambda: messagebox.showinfo(
                "恢复完成",
                f"已恢复：{base}\nCRC {r['crc32']}\n\n"
                "现在拔电池 10 秒，再装回开机。"))
        self._run(work)

    def write_pack(self):
        if not self.card_root:
            messagebox.showwarning("缺少 SD 卡", "请插入 SD 卡并刷新")
            return
        if not getattr(self, "draft_active", False):
            messagebox.showwarning(
                "还没有待写入的 24 槽",
                "请先点上面的「常见24个LUT懒人省心」，或选中左边 LUT 后点「用选中的 N 个 LUT」。")
            return
        active = sum(1 for s in self.slots
                     if s.get("name") != "未启用" and int(s.get("flags", 7)) != 0)
        if not messagebox.askyesno(
                "写入 SD 卡",
                f"写入 {self.card_root}？\n\n"
                f"会覆盖卡上的 G95LUTS.BIN 和 G95NAMES.BIN（已用 {active} 个槽）。\n"
                "不会删除照片，也不会改插件。继续？"):
            return

        self.set_action_btn(self.write_btn, False)
        self.set_hint("正在写入 SD 卡…", WARN)

        def work():
            try:
                r = luts.write_card_pack(self.card_root, self.slots, self.log)
            except Exception:
                self.after(0, lambda: self.set_action_btn(self.write_btn, True))
                raise
            self.log(f"写卡完成：CRC {r['crc32']}")

            def done():
                self.reload_pack()
                self.slots = [dict(s) for s in self.card_slots]
                self.draft_active = True
                self.just_written = True
                self._refresh_lut_trees()
                self.set_hint("✓ 已写入 SD 卡：拔电池 10 秒 → 开机 → 按回放 → 长按 MENU。", OK)
                messagebox.showinfo(
                    "写卡完成",
                    "已写入 SD 卡：\n"
                    f"G95LUTS.BIN  {r['size']} B\n"
                    f"G95NAMES.BIN {r['names_size']} B\n"
                    f"CRC {r['crc32']}\n\n"
                    "现在把卡插回相机，拔电池 10 秒再开机。\n"
                    "开机后按一次「回放」键，再长按 MENU 打开菜单。\n"
                    "不会操作的话，点左侧「相机怎么用」。")
            self.after(0, done)
        self._run(work)

    # ------------------------------------------------------------ camera help
    def _page_camera_help(self):
        f = self._new_page("camera")
        scroll = ctk.CTkScrollableFrame(f, fg_color="transparent")
        scroll.pack(fill="both", expand=True)

        hero = ctk.CTkFrame(scroll, fg_color=CARD, corner_radius=12)
        hero.pack(fill="x", pady=(0, 8))
        ctk.CTkLabel(hero, text="写卡之后，相机怎么用", text_color=TEXT,
                     font=ctk.CTkFont(FONT, 20, "bold")).pack(anchor="w", padx=16, pady=(14, 2))
        ctk.CTkLabel(
            hero,
            text="设置会保存，不用每次重配；只有重新开机后，要按一次回放让插件加载。",
            text_color=MUTED, justify="left", wraplength=680,
            font=ctk.CTkFont(FONT, 12)).pack(anchor="w", padx=16, pady=(0, 10))

        # 最常用的一条线：换卡后 → 开机后 → 进菜单。常显。
        quick = ctk.CTkFrame(hero, fg_color="transparent")
        quick.pack(fill="x", padx=16, pady=(0, 14))
        for i, (num, title, body) in enumerate((
                ("1", "换卡 / 换 LUT 后", "拔电池 10 秒再开机；普通关机不算。"),
                ("2", "每次开机后", "按一次回放，等 1–2 秒加载插件。"),
                ("3", "打开插件菜单", "长按 MENU 约 1 秒；短按是原厂菜单。"))):
            quick.grid_columnconfigure(i, weight=1, uniform="camquick")
            cell = ctk.CTkFrame(quick, fg_color=CARD2, corner_radius=10)
            cell.grid(row=0, column=i, sticky="nsew", padx=(0, 8))
            ctk.CTkLabel(cell, text=num, text_color="#ffffff", fg_color=ACCENT,
                         width=26, height=26, corner_radius=13,
                         font=ctk.CTkFont(FONT, 12, "bold")).pack(anchor="w", padx=12, pady=(10, 2))
            ctk.CTkLabel(cell, text=title, text_color=TEXT,
                         font=ctk.CTkFont(FONT, 13, "bold")).pack(anchor="w", padx=12)
            ctk.CTkLabel(cell, text=body, text_color=MUTED, justify="left",
                         wraplength=230, font=ctk.CTkFont(FONT, 11)).pack(
                             anchor="w", padx=12, pady=(2, 10))

        # 打开菜单后马上要用：常显，压到两行。
        menu = ctk.CTkFrame(scroll, fg_color=CARD, corner_radius=10)
        menu.pack(fill="x", pady=(8, 4))
        mhead = ctk.CTkFrame(menu, fg_color="transparent")
        mhead.pack(fill="x", padx=14, pady=(10, 2))
        ctk.CTkLabel(mhead, text="菜单里怎么选", text_color=TEXT,
                     font=ctk.CTkFont(FONT, 14, "bold")).pack(side="left")
        InfoTip(mhead, "每个页面底部都有按键提示，按屏幕提示操作即可。").pack(
            side="left", padx=(8, 0))
        ctk.CTkLabel(
            menu,
            text="上 / 下 选行     SET 进入 / 确认     左键 返回上一级     半按快门 回取景\n"
                 "选胶片：进「胶片与色彩」→ 打开「胶片开关」→ 选主胶片",
            text_color=TEXT, justify="left", wraplength=680,
            font=ctk.CTkFont(FONT, 12)).pack(anchor="w", padx=14, pady=(2, 12))

        # 插件开着时颜色归插件管：这是最容易被误会成“相机坏了”的一条，常显两行。
        style_note = ctk.CTkFrame(scroll, fg_color="#2a1e12", corner_radius=10,
                                  border_color="#7c4a12", border_width=1)
        style_note.pack(fill="x", pady=(6, 4))
        nhead = ctk.CTkFrame(style_note, fg_color="transparent")
        nhead.pack(fill="x", padx=14, pady=(10, 2))
        ctk.CTkLabel(nhead, text="⚠ 插件开着时，颜色由插件决定", text_color=WARN,
                     font=ctk.CTkFont(FONT, 13, "bold")).pack(side="left")
        InfoTip(nhead, "相机自己的照片风格（标准、鲜艳、单色 Mono / D1 等）只决定原厂显影；"
                       "插件一开，它就接管颜色这一层，所以原厂单色也会被插件的胶片盖住。\n"
                       "RAW 一直不受影响（RAW 保存的是彩色原始数据）。").pack(
                           side="left", padx=(8, 0))
        ctk.CTkLabel(
            style_note,
            text="相机自己的照片风格（标准 / 鲜艳 / 单色 Mono…）不再决定颜色。\n"
                 "想用原厂单色：长按 MENU →「胶片与色彩」→ 关掉「胶片开关」（总开关）。",
            text_color=TEXT, justify="left", wraplength=660,
            font=ctk.CTkFont(FONT, 12)).pack(anchor="w", padx=14, pady=(0, 10))

        # 进阶用法：默认收起。
        pv = Fold(scroll, "取景时快速预览 LUT（菜单里按 DISP）")
        pv.box.pack(fill="x", pady=(8, 4))
        ctk.CTkLabel(
            pv.body,
            text="• 先长按 MENU 打开插件菜单；在菜单界面按 DISP → 进入 LUT 实时预览（单栏 / 双栏）。\n"
                 "• 预览中：左方向键或 DISP 返回菜单；MENU 切单栏 / 双栏；"
                 "上 / 下方向键换胶片；右方向键或 SET 调强度。\n"
                 "• 普通拍摄画面（没开插件菜单）按 DISP 只是原厂显示切换，不会进 LUT 预览。\n"
                 "• 只是临时预览：退出、半按快门、关机都会恢复原设置；不会存进照片，也不会改卡。\n"
                 "• 按 DISP 没反应：先确认插件已加载（按过回放后，长按 MENU 能看到 NOVA 菜单）。",
            text_color=TEXT, justify="left", wraplength=660,
            font=ctk.CTkFont(FONT, 12)).pack(anchor="w", padx=10, pady=(0, 4))

        # 常见问题：只列问题，点开看答案。
        ctk.CTkLabel(scroll, text="遇到问题（点问题看答案）", text_color=TEXT,
                     font=ctk.CTkFont(FONT, 15, "bold")).pack(anchor="w", pady=(10, 4))
        faqs = (
            ("长按 MENU 还是原厂菜单？",
             "插件没加载。拔电池 10 秒 → 开机 → 按一次回放 → 再长按 MENU。\n"
             "还不行：把卡插回电脑，看「插件更新」页有没有「卡上插件」；没有就重新写入。"),
            ("按回放先提示「是否更新固件」？",
             "卡根还留着底座文件 G95__V13.bin。把卡插回电脑，在「插件更新」页点"
             "「写入通用版插件 + 当前 24 槽」，会自动删掉它；也可以自己删，"
             "只保留 G95LDR.BIN / G95FONT.BIN / G95LUTS.BIN / G95NAMES.BIN。"),
            ("菜单里找不到「胶片开关」？",
             "进「胶片与色彩」，第一行就是；用 SET 打开，再用上 / 下选主胶片。"),
            ("黑屏 / 按键没反应？",
             "拔电池 5–10 秒再装回。拔掉 SD 卡再开机，相机会恢复原厂状态；卡上的照片不会丢。"),
        )
        for q, a in faqs:
            fd = Fold(scroll, "Q  " + q, fg_color=CARD2, size=12)
            fd.box.pack(fill="x", pady=3)
            ctk.CTkLabel(fd.body, text=a, text_color=TEXT, justify="left", wraplength=660,
                         font=ctk.CTkFont(FONT, 12)).pack(anchor="w", padx=10, pady=(0, 8))

        row = ctk.CTkFrame(scroll, fg_color="transparent")
        row.pack(fill="x", pady=(10, 12))
        ctk.CTkButton(row, text="去 LUT 管理换胶片", height=34,
                      command=lambda: self.show_page("luts")).pack(side="left", padx=(0, 8))
        link_btn(row, "更多问题 › 帮助 / 说明", lambda: self.show_help("faq")).pack(
            side="left", padx=(14, 0))

    # ------------------------------------------------------------ LUT resources
    def open_url(self, url):
        try:
            webbrowser.open_new_tab(url)
            self.log("已打开：" + url)
        except Exception as e:
            messagebox.showerror("打开失败", f"{url}\n\n{e}")

    def _page_resources(self):
        f = self._new_page("resources")
        scroll = ctk.CTkScrollableFrame(f, fg_color="transparent")
        scroll.pack(fill="both", expand=True)
        self.resources_scroll = scroll

        key_line(scroll, "软件已内置 374 个 LUT，日常不用来这里；想更新来源或看许可证，往下看。",
                 size=13, pady=(4, 8), padx=4)

        # 来源卡片：只留名字、许可证和一句话；细节放进 ⓘ。
        for src in LUT_SOURCES:
            card = ctk.CTkFrame(scroll, fg_color=CARD, corner_radius=10)
            card.pack(fill="x", pady=5, padx=2)
            head = ctk.CTkFrame(card, fg_color="transparent")
            head.pack(fill="x", padx=12, pady=(10, 0))
            ctk.CTkLabel(head, text=src["name"], text_color=TEXT,
                         font=ctk.CTkFont(FONT, 15, "bold")).pack(side="left")
            ctk.CTkLabel(head, text=src["license"], text_color="#ffffff",
                         fg_color="#16a34a" if src["license"] == "CC0" else "#2563eb",
                         corner_radius=6, width=44, height=20,
                         font=ctk.CTkFont(FONT, 10, "bold")).pack(side="left", padx=(8, 4))
            ctk.CTkLabel(head, text=src["tag"], text_color=MUTED,
                         font=ctk.CTkFont(FONT, 11)).pack(side="left")
            ctk.CTkLabel(card, text=src["desc"], text_color=TEXT, justify="left",
                         wraplength=680,
                         font=ctk.CTkFont(FONT, 12)).pack(anchor="w", padx=12, pady=(4, 0))
            row = ctk.CTkFrame(card, fg_color="transparent")
            row.pack(fill="x", padx=12, pady=(6, 10))
            ctk.CTkButton(row, text="打开项目页", width=110, height=30,
                          command=lambda u=src["url"]: self.open_url(u)).pack(side="left")
            InfoTip(row, src["note"], width=380).pack(side="left", padx=(8, 0))

        # 用不到的说明默认收起。
        misc = Fold(scroll, "厂商官方 LUT 能不能用？许可证要注意什么？")
        misc.box.pack(fill="x", pady=(4, 6), padx=2)
        ctk.CTkLabel(
            misc.body,
            text="厂商官方 LUT（松下 / 索尼 / 佳能 / 尼康 / 富士 / Blackmagic / DJI）\n"
                 "免费，但不是开源，不能打包进本软件；许可一般只允许配合自家相机使用。"
                 "而且绝大多数是 Log 专用（V-Log / S-Log3 / Canon Log / N-Log / F-Log / D-Log），"
                 "G95 没有 Log，直接套会偏灰偏色。\n"
                 "想用：去品牌官网搜「V-Log L」「S-Log3 LUT」等，下载后在「LUT 管理」点「导入 .cube」。"
                 "达芬奇内置的柯达 2383 是授权内置，不能复制分发。\n\n"
                 "许可证\n"
                 "公开分发本软件时必须保留 MIT / Commons Clause / CC0 许可说明；"
                 "NOVA 的 Commons Clause 不允许售卖。",
            text_color=TEXT, justify="left", wraplength=660,
            font=ctk.CTkFont(FONT, 12)).pack(anchor="w", padx=10, pady=(0, 8))

    # ------------------------------------------------------------ plugin page
    def _page_plugin(self):
        page = self._new_page("plugin")
        f = ctk.CTkScrollableFrame(page, fg_color="transparent")
        f.pack(fill="both", expand=True)
        self.plugin_scroll = f
        self._card_selector(f)
        self.plugin_info = ctk.CTkLabel(f, text="", text_color=MUTED,
                                        font=ctk.CTkFont(FONT, 11), wraplength=680, justify="left")
        self.plugin_info.pack(anchor="w", padx=4, pady=(0, 8))

        # 推荐做法：一个主按钮 + 一句关键说明；文件清单等放进 ⓘ。
        rec = ctk.CTkFrame(f, fg_color=CARD, corner_radius=12,
                           border_color="#14532d", border_width=1)
        rec.pack(fill="x", pady=(0, 8))
        ctk.CTkLabel(rec, text="通用版 v13.17", text_color=OK,
                     font=ctk.CTkFont(FONT, 15, "bold")
                     ).pack(anchor="w", padx=14, pady=(12, 2))
        key_line(rec, "重写卡上的插件：24 槽用卡上现有的，没有才用推荐 24 个。",
                 size=12, pady=(0, 10), padx=14)
        grow = ctk.CTkFrame(rec, fg_color="transparent")
        grow.pack(anchor="w", padx=14, pady=(0, 12))
        self.plugin_general_btn = ctk.CTkButton(
            grow, text="写入通用版插件 + 当前 24 槽", height=40, width=280,
            command=self.do_plugin_general)
        self.style_action_btn(self.plugin_general_btn, primary=True)
        self.plugin_general_btn.pack(side="left", padx=(0, 2))
        InfoTip(grow, "会重写卡上的 4 个文件：G95LDR.BIN、G95FONT.BIN、G95LUTS.BIN、G95NAMES.BIN，"
                      "并删除卡上的底座固件。\n"
                      "相机菜单里每个槽自动显示这个 LUT 的名字，24 槽可以任意混搭。\n"
                      "写完拔电池 10 秒再开机。", width=380).pack(side="left")

        # 不常用的三个操作默认收起。
        adv = Fold(f, "高级选项（只写插件 / 换回推荐 24 / 回退旧版）", fg_color=CARD)
        adv.box.pack(fill="x", pady=(2, 4))
        self.plugin_adv_fold = adv
        self.plugin_adv = adv.body
        self.plugin_adv_open = False
        arow = ctk.CTkFrame(self.plugin_adv, fg_color="transparent")
        arow.pack(fill="x", padx=8, pady=(6, 2))
        self.plugin_only_btn = ctk.CTkButton(
            arow, text="只写插件 + 字体", height=36, width=170,
            command=lambda: self.do_plugin_write(False))
        self.style_action_btn(self.plugin_only_btn)
        self.plugin_only_btn.pack(side="left", padx=(0, 2))
        InfoTip(arow, "只重写插件程序和字库，不动 24 槽和名字；会删除卡上的底座固件。"
                      "插件或字库坏了用它。").pack(side="left", padx=(0, 14))
        self.plugin_default_btn = ctk.CTkButton(
            arow, text="写插件 + 字体 + 推荐 24 槽", height=36, width=230,
            command=lambda: self.do_plugin_write(True))
        self.style_action_btn(self.plugin_default_btn)
        self.plugin_default_btn.pack(side="left", padx=(0, 2))
        InfoTip(arow, "会把卡上的 24 槽换成推荐 24（和首次安装同一份："
                      "含 Kodak 2383、Agfa，不含 2393）。").pack(side="left")
        arow2 = ctk.CTkFrame(self.plugin_adv, fg_color="transparent")
        arow2.pack(fill="x", padx=8, pady=(8, 10))
        self.plugin_rollback_btn = ctk.CTkButton(
            arow2, text="回退旧版 v13.11", height=34, width=160,
            command=lambda: self.do_plugin_profile("stable"))
        self.style_action_btn(self.plugin_rollback_btn, danger=True)
        self.plugin_rollback_btn.pack(side="left", padx=(0, 2))
        InfoTip(arow2, "旧版不读取名字表：相机菜单名会变回固定名字，24 槽也会换成旧的富士 24。"
                       "先备份卡再回退。", warn=True).pack(side="left")

        self.plugin_state = ctk.CTkLabel(f, text="", text_color=MUTED,
                                         font=ctk.CTkFont(FONT, 12, "bold"),
                                         wraplength=680, justify="left", anchor="w")
        self.plugin_state.pack(fill="x", padx=4, pady=8)
        self._sync_plugin_buttons()

    def _toggle_plugin_adv(self):
        self.plugin_adv_fold.toggle()
        self.plugin_adv_open = self.plugin_adv_fold.is_open

    def _sync_plugin_buttons(self):
        has = bool(self.card_root)
        for attr in ("plugin_general_btn", "plugin_only_btn",
                     "plugin_default_btn", "plugin_rollback_btn"):
            b = getattr(self, attr, None)
            if b is not None:
                self.set_action_btn(b, has)

    def do_plugin_general(self):
        if not self.card_root:
            messagebox.showwarning("缺少 SD 卡", "请插入 SD 卡并刷新")
            return
        if not getattr(self, "draft_active", False):
            # 卡上有 24 槽就沿用卡上的；卡上没有可用的，才用推荐 24 槽
            # （和首次安装同一份）。不能退回内置表库：那是 24 个富士内置表，
            # 不是软件的默认清单（2026-12-28 用户反馈两处默认不一致）。
            self.slots = None
            if os.path.isfile(os.path.join(self.card_root.rstrip("\\/") + "\\", "G95LUTS.BIN")):
                try:
                    pack, _ = luts.read_card_pack(self.card_root)
                    self.slots = [dict(s) for s in pack["slots"]]
                except Exception:
                    self.slots = None
            if self.slots is None:
                self.slots = luts.recommended_slots()
        pack_tmp = os.path.join(core.user_data_dir(), "G95LUTS_GENERAL.NEW.bin")
        names_tmp = os.path.join(core.user_data_dir(), "G95NAMES_GENERAL.NEW.bin")
        try:
            luts.write_pack(pack_tmp, self.slots)
            luts.write_names(names_tmp, self.slots)
        except Exception as e:
            messagebox.showerror("名字/槽位有问题", str(e))
            return
        if not messagebox.askyesno(
                "写入通用版",
                "会覆盖 SD 卡上的：\nG95LDR.BIN\nG95FONT.BIN\nG95LUTS.BIN\nG95NAMES.BIN\n\n"
                "相机菜单将显示你为 24 个槽设置的名字。继续？"):
            return
        self.set_action_btn(self.plugin_general_btn, False)
        self.plugin_state.configure(text="正在写入通用版插件…", text_color=WARN)

        def work():
            try:
                res = core.write_plugin_card(
                    self.card_root, self.log,
                    ldr=core.asset("G95LDR_NAMES.BIN"),
                    font=core.asset("G95FONT_NAMES.BIN"),
                    lut_pack=pack_tmp, names=names_tmp,
                    remove_firmware=True)
            except Exception:
                self.after(0, lambda: self.set_action_btn(self.plugin_general_btn, True))
                raise
            self.after(0, lambda: self.plugin_state.configure(
                text="✓ 通用版已写入；卡上固件文件已清理；拔电池 10 秒后开机。", text_color=OK))
            self.after(0, lambda: self.set_hint(
                "✓ 通用版插件已写入：拔电池 10 秒 → 开机 → 按回放 → 长按 MENU。", OK))
            self.after(0, self.refresh_plugin_info)
            self.log("通用版写入完成：" + ", ".join(
                f"{k}={v[:12]}…" for k, v in res.items()))
        self._run(work)

    def refresh_plugin_info(self):
        if not hasattr(self, "plugin_info"):
            return
        self._sync_plugin_buttons()
        if not self.card_root:
            self.plugin_info.configure(text="")
            return
        files = core.root_firmware_files(self.card_root)
        prof = ""
        ldr = os.path.join(self.card_root.rstrip("\\/") + "\\", "G95LDR.BIN")
        if os.path.isfile(ldr):
            try:
                h = core.sha256_file(ldr)
                if h == core.LDR_SHA:
                    prof = "旧版 v13.11"
                elif h == core.LDR_NAMES_SHA:
                    prof = "通用名字版（24 槽可混搭）"
                elif h == core.LDR_FILMLUTS_SHA:
                    prof = "Film-Luts 24 固定样例"
                else:
                    prof = "未知插件"
            except Exception:
                pass
        text = ("卡上插件：" + prof) if prof else "卡上还没有插件"
        if core.BASE_NAME in files:
            text += "   ·   卡根还有底座固件（写入插件时会自动删除）"
        self.plugin_info.configure(text=text)
        self.log("卡上文件：" + (", ".join(files) if files else "无"))

    def do_plugin_profile(self, profile: str):
        if not self.card_root:
            messagebox.showwarning("缺少 SD 卡", "请插入 SD 卡并刷新")
            return
        label = "旧版 v13.11（无名字）"
        ldr = core.asset("G95LDR.BIN")
        font = core.asset("G95FONT.BIN")
        pack = core.asset("G95LUTS.BIN")
        msg = chr(10).join([
            "会覆盖 SD 卡上的：", "G95LDR.BIN", "G95FONT.BIN", "G95LUTS.BIN", "",
            "这是旧版回退，不读取 G95NAMES.BIN；先备份当前卡再继续。",
        ])
        if not messagebox.askyesno(f"切换到 {label}", msg):
            return
        self.set_action_btn(self.plugin_rollback_btn, False)
        self.plugin_state.configure(text=f"正在写入 {label}…", text_color=WARN)

        def work():
            try:
                res = core.write_plugin_card(
                    self.card_root, self.log, ldr=ldr, font=font, lut_pack=pack,
                    remove_firmware=True)
            except Exception:
                self.after(0, lambda: self.set_action_btn(self.plugin_rollback_btn, True))
                raise
            self.after(0, lambda: self.plugin_state.configure(
                text=f"✓ 已写入 {label}；卡上固件文件已清理；拔电池 10 秒后开机。", text_color=OK))
            self.after(0, lambda: self.set_hint(
                f"✓ 已回退到 {label}；拔电池 10 秒后开机。", OK))
            self.after(0, self.refresh_plugin_info)
            self.log(f"{label} 写入完成：" + ", ".join(
                f"{k}={v[:12]}…" for k, v in res.items()))
        self._run(work)

    def do_plugin_write(self, with_lut):
        if not self.card_root:
            messagebox.showwarning("缺少 SD 卡", "请插入 SD 卡并刷新")
            return
        if with_lut:
            msg = chr(10).join([
                "会同时写入推荐 24 槽 LUT（和首次安装同一份）和 G95NAMES.BIN，",
                "卡上当前选好的 24 个 LUT/名字会被替换。", "", "继续？",
            ])
            if not messagebox.askyesno("会覆盖 LUT 和名字", msg):
                return
        self.set_action_btn(self.plugin_only_btn, False)
        self.set_action_btn(self.plugin_default_btn, False)
        self.plugin_state.configure(text="正在写入插件…", text_color=WARN)

        def work():
            names_tmp = pack_tmp = None
            try:
                if with_lut:
                    # 推荐 24 槽：和首次安装完全同一份（含 Kodak 2383、Agfa，不含 2393）。
                    slots = luts.recommended_slots()
                    pack_tmp = os.path.join(core.user_data_dir(), "G95LUTS_DEFAULT.NEW.bin")
                    names_tmp = os.path.join(core.user_data_dir(), "G95NAMES_DEFAULT.NEW.bin")
                    luts.write_pack(pack_tmp, slots)
                    luts.write_names(names_tmp, slots)
                res = core.write_plugin_card(
                    self.card_root, self.log,
                    ldr=core.asset("G95LDR_NAMES.BIN"),
                    font=core.asset("G95FONT_NAMES.BIN"),
                    lut_pack=pack_tmp,
                    names=names_tmp, remove_firmware=True)
            except Exception:
                self.after(0, lambda: self.set_action_btn(self.plugin_only_btn, True))
                self.after(0, lambda: self.set_action_btn(self.plugin_default_btn, True))
                raise
            self.after(0, lambda: self.plugin_state.configure(
                text="✓ 写入完成；卡上固件文件已清理；拔电池 10 秒后开机。", text_color=OK))
            self.after(0, lambda: self.set_hint(
                "✓ 插件已写入：拔电池 10 秒后开机。", OK))
            self.after(0, self.refresh_plugin_info)
            self.log("插件写入完成：" + ", ".join(f"{k}={v[:12]}…" for k, v in res.items()))
        self._run(work)

    # ------------------------------------------------------------ rescue page
    def _page_rescue(self):
        page = self._new_page("rescue")
        # 主按钮固定在底部；上面的内容单独滚动。
        action_bar = ctk.CTkFrame(page, fg_color=BG)
        action_bar.pack(side="bottom", fill="x")
        f = ctk.CTkScrollableFrame(page, fg_color="transparent")
        f.pack(fill="both", expand=True)
        self._card_selector(f)
        self.rescue_ok = False
        self.rescue_card_note = ctk.CTkLabel(
            f, text="", text_color=WARN, justify="left", anchor="w", wraplength=680,
            font=ctk.CTkFont(FONT, 12, "bold"))
        self.rescue_card_note.pack(fill="x", padx=4, pady=(0, 4))
        self._update_rescue_card_note()
        ctk.CTkLabel(
            f, text="⚠ 卡根绝对不能放 MC381e.upd（会永久抹掉工厂校准）",
            text_color="#fca5a5", font=ctk.CTkFont(FONT, 11, "bold")).pack(
                anchor="w", padx=4, pady=(0, 8))

        self.rescue_step_texts = ["① 选情况", "② 选官方固件", "③ 制作卡"]
        srow, self.rescue_step_labels = self._make_step_strip(
            f, self.rescue_step_texts)
        srow.pack(anchor="w", padx=4, pady=(0, 6))
        self._refresh_rescue_steps()

        # ① 选情况：两个大按钮；两者的区别放进标题旁的 ⓘ。
        mode = ctk.CTkFrame(f, fg_color=CARD, corner_radius=12)
        mode.pack(fill="x", pady=(0, 8))
        mhead = ctk.CTkFrame(mode, fg_color="transparent")
        mhead.pack(fill="x", padx=14, pady=(12, 4))
        ctk.CTkLabel(mhead, text="你现在是哪种情况？点一个", text_color=TEXT,
                     font=ctk.CTkFont(FONT, 16, "bold")).pack(side="left")
        InfoTip(mhead, "• ① 相机能开机、想回官方 1.2：\n"
                       "     写 G95__V12.bin，相机上按「回放」升级。\n"
                       "• ② 相机黑屏 / 开不了机：\n"
                       "     写 MC381.upd，相机走通道 4 强制升级。\n"
                       "• 相机正常、只想提前做备用救砖卡：\n"
                       "     选②；只有一张卡就别提前做，刷坏后再回来。\n"
                       "• 相机正常、不想回原厂：\n"
                       "     不用这一页，换 LUT 去「LUT 管理」。",
                width=440).pack(side="left", padx=(8, 0))
        mrow = ctk.CTkFrame(mode, fg_color="transparent")
        mrow.pack(fill="x", padx=12, pady=(0, 6))
        self.rescue_mode_btns = {}
        for i, (key, label, desc) in enumerate((
                ("restore", "① 相机能开机", "恢复原厂 1.2（回放升级）"),
                ("brick", "② 相机开不了机/黑屏", "救砖（通道 4）；备用卡可选"))):
            mrow.grid_columnconfigure(i, weight=1, uniform="resmodes")
            cell = ctk.CTkFrame(mrow, fg_color=CARD2, corner_radius=10)
            cell.grid(row=0, column=i, sticky="nsew", padx=(0, 6 if i < 1 else 0))
            b = ctk.CTkButton(cell, text=label, height=42, fg_color=CARD2,
                              hover_color="#2a3440", text_color=TEXT,
                              font=ctk.CTkFont(FONT, 13, "bold"),
                              command=lambda k=key: self._set_rescue_mode(k))
            b._base_text = label
            b.pack(fill="x", padx=8, pady=(8, 2))
            ctk.CTkLabel(cell, text=desc, text_color=MUTED, justify="left",
                         wraplength=250, font=ctk.CTkFont(FONT, 11)).pack(
                             anchor="w", padx=10, pady=(0, 8))
            self.rescue_mode_btns[key] = b
        self.rescue_mode_hint = ctk.CTkLabel(
            mode, text="", text_color=WARN, justify="left", anchor="w", wraplength=680,
            font=ctk.CTkFont(FONT, 12, "bold"))
        self.rescue_mode_hint.pack(fill="x", padx=14, pady=(0, 12))

        # ② 选官方固件
        key_line(f, "选官方固件（和首次安装第 1 步是同一个文件）", size=13, pady=(0, 6), padx=4)
        row = ctk.CTkFrame(f, fg_color="transparent")
        row.pack(fill="x", pady=(0, 4))
        self.rescue_entry = ctk.CTkEntry(
            row, height=38, placeholder_text="官方固件文件（zip / bin / upd 都可以）",
            font=ctk.CTkFont(FONT, 11))
        self.rescue_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(row, text="选择 ZIP / 固件", width=118, height=38,
                      command=self.pick_rescue).pack(side="left", padx=(0, 2))
        InfoTip(row, "zip、bin、upd 都行：G95__V12.zip、G95__V12.bin、MC381.upd 是同一个官方文件。"
                     "软件只认官方指纹（SHA）。").pack(side="left", padx=(0, 8))
        ctk.CTkButton(row, text="自动查找", width=96, height=38, fg_color=CARD2,
                      hover_color="#2a3440", command=self.auto_find_rescue).pack(
                          side="left", padx=(0, 2))
        InfoTip(row, "只查「下载 / 桌面 / 文档 / 软件目录」和它们下一层子文件夹，不扫整个硬盘。").pack(
            side="left", padx=(0, 8))
        ctk.CTkButton(row, text="打开官网下载", width=112, height=38, fg_color=CARD2,
                      hover_color="#2a3440", command=self.open_official_page).pack(
                          side="left", padx=(0, 2))
        InfoTip(row, "官网在境外，可能很慢或需要代理。没有代理：让朋友发你 G95__V12.zip 或\n"
                     "MC381.upd，放到「下载」文件夹，再点「自动查找」。").pack(side="left")
        self.rescue_state = ctk.CTkLabel(
            f, text="", text_color=MUTED, font=ctk.CTkFont(FONT, 12, "bold"),
            wraplength=680, justify="left", anchor="w")
        self.rescue_state.pack(fill="x", padx=4, pady=(8, 4))

        # ③ 做好卡之后怎么操作：选了情况才出现。
        how = ctk.CTkFrame(f, fg_color=CARD2, corner_radius=10)
        self.rescue_how_box = how
        self.rescue_how_title = ctk.CTkLabel(
            how, text="", text_color=TEXT, font=ctk.CTkFont(FONT, 13, "bold"))
        self.rescue_how_title.pack(anchor="w", padx=14, pady=(10, 2))
        self.rescue_how_warn = ctk.CTkLabel(
            how, text="", text_color=WARN, font=ctk.CTkFont(FONT, 12, "bold"),
            justify="left", anchor="w", wraplength=660)
        self.rescue_how_warn.pack(fill="x", padx=14, pady=(0, 4))
        self.rescue_how_text = ctk.CTkLabel(
            how, text="", text_color=TEXT, justify="left", anchor="w", wraplength=660,
            font=ctk.CTkFont(FONT, 12))
        self.rescue_how_text.pack(fill="x", padx=14, pady=(0, 10))

        # 底部：一句“会做什么” + 返回 + 主按钮
        self.rescue_danger_detail = ctk.CTkLabel(
            action_bar, text="", text_color=MUTED, justify="left", anchor="w",
            font=ctk.CTkFont(FONT, 11))
        self.rescue_danger_detail.pack(anchor="w", padx=4)
        nav = ctk.CTkFrame(action_bar, fg_color="transparent")
        nav.pack(fill="x", padx=4, pady=(4, 0))
        ctk.CTkButton(nav, text="← 回开始", height=38, fg_color=CARD2,
                      hover_color="#2a3440",
                      command=lambda: self.show_page("home")).pack(side="left")
        self.rescue_btn = ctk.CTkButton(nav, text="下一步：先选情况", height=40, width=260,
                                        command=self._rescue_primary_action)
        self.style_action_btn(self.rescue_btn, danger=True)
        self.rescue_btn.pack(side="right")
        self._sync_rescue_btn()

        self._set_rescue_mode(self.rescue_mode or "")

    def _set_rescue_mode(self, mode: str):
        self.rescue_mode = mode
        self.rescue_done = False
        for k, b in getattr(self, "rescue_mode_btns", {}).items():
            selected = (k == mode)
            b._selected = selected
            base = getattr(b, "_base_text", b.cget("text"))
            b.configure(text=("✓ " if selected else "") + base,
                        fg_color=ACCENT if selected else CARD2,
                        hover_color="#2563eb" if selected else "#2a3440",
                        text_color="#ffffff" if selected else TEXT)
        self._apply_rescue_mode_ui()
        self._refresh_rescue_steps()
        self._sync_rescue_btn()

    def _apply_rescue_mode_ui(self):
        if not hasattr(self, "rescue_mode_hint"):
            return
        mode = getattr(self, "rescue_mode", "")
        if mode == "restore":
            hint = "恢复原厂：做好卡后，相机上按「回放」升级。"
            danger = "会清掉卡根其他 .bin/.upd，写入官方 G95__V12.bin。"
            title = "做好恢复原厂卡之后"
            warn = "⚠ 更新前必须满电；更新中不能关机、拔卡、拔电池或断电。"
            steps = ("1  确认电池满电；把卡插回相机，关机\n"
                     "2  按一下「回放」键 → 屏幕出现更新提示 → 选「是 / 确认」\n"
                     "3  等进度条走完；中途不能关机、拔卡、拔电池、断电\n"
                     "4  完成后相机会重启，版本回到 1.2；底座和插件被清掉，照片不受影响\n"
                     "5  按回放没反应：回本页改选「② 相机开不了机/黑屏」，用通道 4\n"
                     "6  还不行：换一张卡、格式化为 exFAT 再试；仍不行就送修")
            btn = "制作恢复原厂卡（G95__V12.bin）"
            state = "还没有选官方固件。"
        elif mode == "brick":
            hint = "救砖：做好卡后，相机走通道 4。"
            danger = "会清掉卡根其他 .bin/.upd，写入官方 MC381.upd。"
            title = "做好救砖卡之后（通道 4）"
            warn = "⚠ 更新前必须满电；过程中不能关机、拔卡、拔电池或断电。"
            steps = ("1  确认电池满电；把卡插回相机，关机\n"
                     "2  拨盘拨到「自拍计时」\n"
                     "3  按住 DISP + AF/AE LOCK 不放\n"
                     "4  开机，继续按住几秒，直到屏幕出现升级提示 / 进度条\n"
                     "5  等 30–60 秒；中途不能关机、拔卡、拔电池、断电\n"
                     "6  完成后版本回到 1.2；仍无反应就换卡 / 格式化 / 送修\n"
                     "7  相机还能开机、只是做备用卡：做好后放一边，不要插相机升级；"
                     "直接回「首次安装」第 4 步刷")
            btn = "制作救砖卡（MC381.upd）"
            state = "还没有选官方固件。"
        else:
            hint = ""
            danger = ""
            title = ""
            warn = ""
            steps = ""
            btn = "先选一种情况"
            state = "还没有选官方固件。"
        self.rescue_mode_hint.configure(text=hint)
        self.rescue_danger_detail.configure(text=danger)
        self.rescue_how_title.configure(text=title)
        self.rescue_how_warn.configure(text=warn)
        self.rescue_how_text.configure(text=steps)
        self.rescue_action_text = btn
        # 没选情况时不摆“做好卡之后”的占位文字。
        if hasattr(self, "rescue_how_box"):
            if mode:
                self.rescue_how_box.pack(fill="x", pady=(8, 8))
            else:
                self.rescue_how_box.pack_forget()
        self._refresh_rescue_primary()
        if not getattr(self, "rescue_ok", False) and hasattr(self, "rescue_state"):
            self.rescue_state.configure(text=state, text_color=MUTED)

    def _refresh_rescue_steps(self):
        if not hasattr(self, "rescue_step_labels"):
            return
        if self.rescue_done:
            current = len(self.rescue_step_texts)
        elif not self.rescue_mode:
            current = 0
        elif not self.rescue_ok:
            current = 1
        else:
            current = 2
        self._paint_step_strip(self.rescue_step_labels,
                               self.rescue_step_texts, current)

    def _open_rescue_brick(self):
        self.show_page("rescue")
        self._set_rescue_mode("brick")

    def _sync_rescue_btn(self):
        self._refresh_rescue_primary()

    def _refresh_rescue_primary(self):
        if not hasattr(self, "rescue_btn"):
            return
        if getattr(self, "rescue_done", False):
            text, enabled = "✓ 已完成", False
        elif not getattr(self, "rescue_mode", ""):
            text, enabled = "下一步：先选情况", True
        elif not getattr(self, "rescue_ok", False):
            text, enabled = "下一步：选择官方固件", True
        elif not getattr(self, "card_root", ""):
            text, enabled = "请先插入 SD 卡", False
        else:
            text = getattr(self, "rescue_action_text", "制作卡")
            enabled = True
        self.rescue_btn.configure(text=text)
        # Blue = navigation; red = actually writing the card.
        making = bool(self.rescue_mode and self.rescue_ok and self.card_root)
        self.style_action_btn(self.rescue_btn, primary=not making, danger=making)
        self.set_action_btn(self.rescue_btn, enabled)

    def auto_find_rescue(self):
        self.set_hint("正在查找官方固件…", MUTED)

        def work():
            r = core.find_official_file()
            p = r.get("path", "")
            if not p:
                self.after(0, lambda: self.rescue_state.configure(
                    text="没找到官方固件：点「选择 ZIP / 固件」手动选，或先点「打开官网下载」。",
                    text_color=WARN))
                return
            self.after(0, lambda: self._set_rescue_file(p))
        self._run(work)

    def _set_rescue_file(self, p: str):
        self.rescue_entry.delete(0, "end")
        self.rescue_entry.insert(0, p)
        try:
            resolved = core.resolve_official_file(p)
            core.rescue_preflight(resolved)
            self.rescue_entry.delete(0, "end")
            self.rescue_entry.insert(0, resolved)
            self.rescue_ok = True
            self.rescue_done = False
            what = ("恢复原厂卡" if self.rescue_mode == "restore" else "救砖卡")
            self.rescue_state.configure(
                text=f"✓ 官方固件已验证，可以制作{what}。",
                text_color=OK)
            self.set_hint("✓ 官方固件已验证。", OK)
        except Exception as e:
            self.rescue_ok = False
            self.rescue_done = False
            self.rescue_state.configure(text=str(e), text_color=ERR)
        self._refresh_rescue_steps()
        self._sync_rescue_btn()

    def pick_rescue(self):
        p = filedialog.askopenfilename(
            title="选择官方固件 ZIP / BIN / MC381.upd",
            filetypes=[("官网 ZIP / 固件", "*.zip *.ZIP *.upd *.UPD *.bin *.BIN"),
                       ("All", "*.*")])
        if p:
            self._set_rescue_file(p)

    def _rescue_primary_action(self):
        if getattr(self, "rescue_done", False):
            return
        if not getattr(self, "rescue_mode", ""):
            messagebox.showwarning(
                "先选情况",
                chr(10).join([
                    "请先点选一种情况：",
                    "① 相机能开机 → 恢复原厂",
                    "② 相机开不了机/黑屏 → 救砖",
                    "（相机正常、只想提前做一张备用卡：也选②）",
                ]))
            return
        if not getattr(self, "rescue_ok", False):
            self.pick_rescue()
            return
        if not getattr(self, "card_root", ""):
            messagebox.showwarning("缺少 SD 卡", "请插入 SD 卡并刷新")
            return
        self.do_rescue()

    def do_rescue(self):
        if not self.rescue_mode:
            messagebox.showwarning(
                "先选情况",
                chr(10).join([
                    "请先点选一种情况：",
                    "① 相机能开机 → 恢复原厂",
                    "② 相机开不了机/黑屏 → 救砖",
                    "（相机正常、只想提前做一张备用卡：也选②）",
                ]))
            return
        p = self.rescue_entry.get().strip()
        if not p:
            messagebox.showwarning("缺少文件", "请选择官方固件（ZIP / BIN / MC381.upd）")
            return
        if not self.card_root:
            messagebox.showwarning("缺少 SD 卡", "请插入 SD 卡并刷新")
            return
        mode = self.rescue_mode
        restore = mode == "restore"
        target_name = core.OFFICIAL_BIN_NAME if restore else core.RESCUE_NAME
        what = "恢复原厂卡（G95__V12.bin）" if restore else "救砖卡（MC381.upd）"
        files = core.root_firmware_files(self.card_root)
        has_base = core.BASE_NAME in files
        msg = chr(10).join([
            f"{what}会删除卡根所有 .bin/.upd，只保留 {target_name}。",
            "卡上的照片不受影响。",
            "",
        ])
        if has_base:
            msg = chr(10).join([
                "⚠ 这张是底座卡：卡根有 G95__V13.bin。",
                f"做{what}会删除底座文件。",
                "只有一张卡、并且你现在就是要恢复原厂/救砖：确认后转换；",
                "转换后要回「首次安装」第 2 步重新做底座卡。",
                "如果你只是准备刷底座：不要在这里做卡，直接回第 4 步刷；",
                "刷坏后再回来把同一张卡改回 MC381.upd。",
                "",
            ]) + msg
        msg += chr(10).join([
            "制作过程只写 SD 卡，不会直接改相机；",
            "之后相机更新时请确保满电，中途不能断电。继续？",
        ])
        if not messagebox.askyesno(
                f"确认制作{what}" + ("（单卡：底座卡转换）" if has_base else ""),
                msg):
            return
        self.set_action_btn(self.rescue_btn, False)
        self.rescue_state.configure(text=f"正在制作{what}…", text_color=WARN)
        card_root = self.card_root

        def work():
            try:
                r = core.write_rescue_card(card_root, p, target_name, self.log)
            except Exception:
                self.after(0, lambda: self._sync_rescue_btn())
                raise

            def done():
                self.rescue_done = True
                self._refresh_rescue_steps()
                self._update_rescue_card_note()
                if has_base:
                    for i in (1, 2, 3, 4, 5):
                        self.install_done.discard(i)
                    self.base_card_root = ""
                    self.arm_written = False
                    self.card_in_camera_var.set(False)
                    self._update_step_bar()
                self.rescue_state.configure(
                    text=f"✓ {what}完成：{r['sha256'][:16]}…", text_color=OK)
                if restore:
                    hint = "✓ 恢复原厂卡完成：插相机→关机→按回放→确认更新。"
                else:
                    hint = "✓ 救砖卡完成：相机黑屏时走通道 4；相机正常时放一边，直接去刷。"
                self.set_hint(hint, OK)
                extra = ""
                if has_base:
                    extra = chr(10).join([
                        "这张卡原来的 G95__V13.bin 已删除。",
                        "要刷机请回「首次安装」第 2 步重新做底座卡。",
                        "",
                    ])
                if restore:
                    body = chr(10).join([
                        "把卡插回相机 → 关机 → 按一下「回放」→ 屏幕上选「是 / 确认」→ 等进度条。",
                        "",
                        "如果按回放没有反应：回本页选「② 相机开不了机/黑屏 → 救砖」，"
                        "用通道 4（同一张卡改写成 MC381.upd）。",
                        "",
                    ])
                else:
                    body = chr(10).join([
                        "如果相机现在黑屏/开不了机：把卡插回相机 → 关机 → 拨盘拨到「自拍计时」→ "
                        "按住 DISP+AF/AE 开机 → 继续按住几秒 → 等 30–60 秒。",
                        "",
                        "如果相机还能开机、你只是提前做备用卡：把这张卡放一边，不要插相机升级；"
                        "直接回「首次安装」第 4 步刷底座。只有一张卡时不要提前做，直接刷。",
                        "",
                    ])
                messagebox.showinfo(
                    f"{what}完成",
                    body
                    + "⚠ 更新前必须满电；过程中不能关机、拔卡、拔电池或断电。"
                    + chr(10) * 2
                    + "完成后相机会重启，版本回到 1.2；底座和插件会被清掉，照片不受影响。"
                    + chr(10) * 2
                    + extra
                    + "如果屏幕不亮：检查卡根是否只有对应固件；换卡/格式化后再试，仍不行就送修。")
                self._sync_rescue_btn()
            self.after(0, done)
        self._run(work)

    # ------------------------------------------------------------ help
    def _page_help(self):
        f = self._new_page("help")
        scroll = ctk.CTkScrollableFrame(f, fg_color="transparent")
        scroll.pack(fill="both", expand=True)
        self.help_scroll = scroll
        self.help_sections = {}

        # 三个最常遇到的问题：点卡片直接去处理。
        quick = ctk.CTkFrame(scroll, fg_color="transparent")
        quick.pack(fill="x", pady=(0, 10))
        guides = (("检测不到相机", "电脑要装一次 USB 驱动", "装驱动", self.help_driver),
                  ("长按 MENU 没反应", "插件没加载：去「相机怎么用」", "去排查",
                   lambda: self.show_page("camera")),
                  ("想回官方 1.2", "去「救砖 / 恢复原厂」", "去救砖页",
                   lambda: self.show_page("rescue")))
        for i, (title, sub, btn_text, cmd) in enumerate(guides):
            quick.grid_columnconfigure(i, weight=1, uniform="helpquick")
            cell = ctk.CTkFrame(quick, fg_color=CARD, corner_radius=10)
            cell.grid(row=0, column=i, sticky="nsew", padx=(0, 8))
            ctk.CTkLabel(cell, text=title, text_color=TEXT,
                         font=ctk.CTkFont(FONT, 13, "bold")).pack(anchor="w", padx=12, pady=(10, 0))
            ctk.CTkLabel(cell, text=sub, text_color=MUTED, wraplength=230, justify="left",
                         font=ctk.CTkFont(FONT, 11)).pack(anchor="w", padx=12, pady=(0, 6))
            ctk.CTkButton(cell, text=btn_text, height=30, width=90, fg_color=CARD2,
                          hover_color="#2a3440", command=cmd).pack(anchor="w", padx=12, pady=(0, 10))

        # 整段说明都放在这一页：每一节是一个折叠区；别的页面的「›」会跳过来并展开对应的一节。
        inst = Fold(scroll, "安装流程和要准备什么", open_=True)
        inst.box.pack(fill="x", pady=(0, 6))
        self.help_sections["install"] = inst
        prep = ctk.CTkFrame(inst.body, fg_color=CARD2, corner_radius=10)
        prep.pack(fill="x", pady=(0, 6))
        ctk.CTkLabel(prep, text="要准备", text_color=TEXT,
                     font=ctk.CTkFont(FONT, 13, "bold")).pack(anchor="w", padx=14, pady=(10, 2))
        ctk.CTkLabel(
            prep,
            text="• 一张 SD 卡（刷底座前先格式化成 exFAT；照片先备份）\n"
                 "• 官方固件 G95__V12.zip：第 1 步点「打开官网下载」，或让朋友发你\n"
                 "• 满电电池、能传数据的 USB 线、一台电脑\n"
                 "• 以后换 LUT 只要读卡器，不用再连相机",
            text_color=TEXT, justify="left", wraplength=660,
            font=ctk.CTkFont(FONT, 12)).pack(anchor="w", padx=14, pady=(0, 10))
        ctk.CTkLabel(inst.body, text="6 步一览", text_color=TEXT,
                     font=ctk.CTkFont(FONT, 13, "bold")).pack(anchor="w", padx=4, pady=(4, 2))
        ctk.CTkLabel(
            inst.body,
            text="1  选官方固件：软件检查是不是官方文件\n"
                 "2  制作底座卡：软件生成 G95__V13.bin 并写进 SD 卡；卡根只放这一个文件\n"
                 "3  相机进服务模式：底座卡插进相机 → 拨盘拨到单张 → 按住 DISP + AF/AE LOCK 开机到出画面\n"
                 "     → 插 USB、相机上选「PC」→ 电脑点「检测相机」\n"
                 "4  解锁并刷入：勾「底座卡已从电脑取出，插进相机」→ 点「解锁相机并开始」→ 拔 USB → 相机上按「回放」\n"
                 "     → 确认 → 等进度条走完（全程不能断电）\n"
                 "5  验证底座：相机重启后版本显示 1.0 → 重新进服务模式连电脑 → 点「检测并验证底座」\n"
                 "6  安装插件 + LUT：相机正常开机 → 连电脑（会多出一个盘符）→ 点「写入插件 + LUT」\n"
                 "     → 拔电池 10 秒再开机",
            text_color=TEXT, justify="left", wraplength=660,
            font=ctk.CTkFont(FONT, 12)).pack(anchor="w", padx=4, pady=(0, 2))
        link_btn(inst.body, "去首次安装 ›", lambda: self.show_page("install")).pack(
            anchor="e", padx=4, pady=(0, 4))

        # 常见问题：只列问题，点开看答案。
        ctk.CTkLabel(scroll, text="常见问题（点问题看答案）", text_color=TEXT,
                     font=ctk.CTkFont(FONT, 15, "bold")).pack(anchor="w", pady=(8, 4))
        faqs = (
            ("检测不到相机？",
             "按顺序检查：① 相机是否在服务模式（单张 + 按住 DISP+AF/AE 开机到画面出现）；"
             "② USB 是否在相机上选了「PC」；③ Windows 设备管理器里是否有带感叹号的 DC-G95"
             "（有就点「驱动帮助」装一次 WinUSB）；④ 换数据线 / 换 USB 口。"),
            ("相机显示 2372 而不是 2370？",
             "说明没有进服务模式。关机后重新「单张 + 按住 DISP+AF/AE 开机到画面出现」再插 USB。"),
            ("刷完版本显示 1.0，是不是失败了？",
             "不是。底座故意把版本降到 1.0，方便以后用官方 V1.2 刷回原厂。"
             "只要第 5 步「验证底座」通过，就是正常的。"),
            ("插件「关于」显示 V13.16？",
             "正常。v13.17 和 v13.16 共用同一个程序文件（只换了字库），所以「关于」的字样停在 V13.16；"
             "软件写入的字库是 v13.17 的。"),
            ("默认写进相机的 24 个 LUT 是哪些？",
             "所有默认入口（首次安装第 6 步、插件更新页）写的都是同一份推荐 24 槽："
             "含 Kodak 2383、Agfa，不含 2393。想换别的，去「LUT 管理」调整后再写卡。"),
            ("我的相机原来是 1.0，怎么区分原厂还是装过本项目？",
             "插卡开机后长按 MENU：能看到插件菜单 = 装过本项目；只有原厂菜单 = 原厂 1.0。"
             "不确定就按首页第三张卡片，先去升级官方 1.2。"),
            ("插件开着，相机原来的单色（Mono D1）怎么不生效？",
             "插件在颜色这一层接管了画面：相机自己的照片风格（标准 / 鲜艳 / 单色 Mono…）"
             "只决定原厂显影，插件一开就按插件的胶片出图。想用原厂单色：长按 MENU →「胶片与色彩」"
             "→ 关掉「胶片开关」。RAW 一直不受影响。"),
            ("LUT 在相机菜单里的名字能改吗？",
             "不需要手动改：每个槽会自动显示这个 LUT 的名字。"),
            ("写完 LUT 卡，相机里没变化？",
             "换卡 / 换 LUT 后必须拔电池 10 秒再开机；开机后按一次「回放」等 1–2 秒，"
             "再长按 MENU。普通关机不会重新加载。"),
        )
        faq_box = ctk.CTkFrame(scroll, fg_color="transparent")
        faq_box.pack(fill="x")
        self.help_sections["faq"] = faq_box
        for q, a in faqs:
            fd = Fold(faq_box, "Q  " + q, fg_color=CARD, size=12)
            fd.box.pack(fill="x", pady=3)
            ctk.CTkLabel(fd.body, text=a, text_color=TEXT, justify="left", wraplength=660,
                         font=ctk.CTkFont(FONT, 12)).pack(anchor="w", padx=10, pady=(0, 8))

        # 名词解释：整页都会用到这些词，默认展开。
        terms_fold = Fold(scroll, "名词解释", open_=True)
        terms_fold.box.pack(fill="x", pady=(8, 6))
        self.help_sections["terms"] = terms_fold
        terms = (
            ("底座", "给相机装的一次性改装固件。装好后版本显示 1.0，属于正常。"),
            ("插件", "放在 SD 卡上的程序（G95LDR.BIN + G95FONT.BIN 等）。日常换 LUT 只改卡。"),
            ("LUT", "色彩滤镜（类似胶片）。相机菜单一次最多放 24 个。"),
            ("槽", "相机菜单里 24 个 LUT 位置中的一个；每个槽放一个 LUT。"),
            ("服务模式", "相机的一种特殊开机方式，电脑才能读写它。单张 + 按住 DISP+AF/AE 开机。"),
            ("冷启动", "拔电池 10 秒再装回开机。换卡 / 换插件 / 换 LUT 后必须做。"),
            ("救砖", "相机黑屏、开不了机时，用官方固件把它救回来。"),
            ("救砖卡", "卡根只放官方 MC381.upd 的恢复卡。"),
            ("官方固件", "松下原厂的 G95__V12.bin，和 MC381.upd 是同一个文件。"),
        )
        grid = ctk.CTkFrame(terms_fold.body, fg_color="transparent")
        grid.pack(fill="x")
        for i, (name, desc) in enumerate(terms):
            grid.grid_columnconfigure(i % 3, weight=1, uniform="terms")
            cell = ctk.CTkFrame(grid, fg_color=CARD2, corner_radius=8)
            cell.grid(row=i // 3, column=i % 3, sticky="nsew", padx=(0, 6), pady=3)
            ctk.CTkLabel(cell, text=name, text_color=TEXT,
                         font=ctk.CTkFont(FONT, 12, "bold")).pack(anchor="w", padx=10, pady=(8, 0))
            ctk.CTkLabel(cell, text=desc, text_color=MUTED, justify="left", wraplength=250,
                         font=ctk.CTkFont(FONT, 11)).pack(anchor="w", padx=10, pady=(0, 8))

        off = Fold(scroll, "官方固件从哪里来")
        off.box.pack(fill="x", pady=(0, 6))
        self.help_sections["firmware"] = off
        ctk.CTkLabel(
            off.body,
            text="G95__V12.bin 和 MC381.upd 是同一个官方文件（MC381 是 G95 机型代码），SHA 完全相同。\n"
                 "国内没有松下中国的固件下载页；官方只在全球站（境外，可能慢 / 需要代理）。\n"
                 "没有代理：让朋友发你 G95__V12.zip 或 MC381.upd，放到「下载」文件夹，点「自动查找」；"
                 "软件只认官方 SHA。",
            text_color=TEXT, justify="left", wraplength=660,
            font=ctk.CTkFont(FONT, 12)).pack(anchor="w", padx=10, pady=(0, 4))
        ctk.CTkButton(off.body, text="打开 G95 官方下载页（含许可）", height=32,
                      fg_color=CARD2, hover_color="#2a3440",
                      command=self.open_official_page).pack(anchor="w", padx=10, pady=(2, 8))

        # 安全红线不折叠。
        safety = ctk.CTkFrame(scroll, fg_color="#241417", corner_radius=10,
                              border_color="#7f1d1d", border_width=1)
        safety.pack(fill="x", pady=(6, 12))
        self.help_sections["safety"] = safety
        ctk.CTkLabel(safety, text="安全红线（每一条都必须遵守）", text_color="#fca5a5",
                     font=ctk.CTkFont(FONT, 13, "bold")).pack(anchor="w", padx=12, pady=(10, 2))
        ctk.CTkLabel(
            safety,
            text="• 刷底座有变砖风险：满电、电脑上备好官方固件、刷写中不能断电。\n"
                 "• 一张 SD 卡就够：不需要为了刷机先做救砖卡；刷坏后再把同一张卡改回 MC381.upd。\n"
                 "• 底座卡的卡根只能有 G95__V13.bin，不能放插件 / 字体 / LUT / 救砖包。\n"
                 "• 卡根绝对不能放 MC381e.upd（会永久抹掉工厂校准）。\n"
                 "• 插件由 LDR + FONT 两个文件组成，必须一起写；写完拔电池 10 秒。\n"
                 "• 相机没有可读电量，软件只能要求你确认满电。",
            text_color=TEXT, justify="left", wraplength=680,
            font=ctk.CTkFont(FONT, 12)).pack(anchor="w", padx=12, pady=(0, 10))

    def help_driver(self):
        """WinUSB 驱动帮助：把下载地址做成可点的按钮，不让用户自己找。"""
        win = ctk.CTkToplevel(self)
        win.title("驱动帮助（只需一次）")
        win.configure(fg_color=BG)
        win.transient(self)
        try:
            win.grab_set()
        except Exception:
            pass
        win.geometry("640x330")
        win.resizable(False, False)
        win.protocol("WM_DELETE_WINDOW", win.destroy)

        ctk.CTkLabel(win, text="检测不到相机？先装一次 WinUSB 驱动",
                     text_color=TEXT, font=ctk.CTkFont(FONT, 17, "bold")
                     ).pack(anchor="w", padx=20, pady=(18, 4))
        ctk.CTkLabel(
            win,
            text="1  相机进入服务模式（单张 + 按住 DISP + AF/AE LOCK 开机到画面出现），USB 选「PC」\n"
                 "2  下载免费工具 Zadig（地址在下面；也可以直接点「打开下载页」）\n"
                 "3  Zadig 里：Options → List All Devices → 选 DC-G95 (04DA:2370)\n"
                 "     → 右边驱动选 WinUSB → 点 Install Driver / Replace Driver\n"
                 "4  装好后设备管理器里不再有黄色感叹号；Windows 会记住，以后不用再装",
            text_color=TEXT, justify="left", wraplength=590,
            font=ctk.CTkFont(FONT, 12)).pack(anchor="w", padx=20, pady=(0, 10))
        ctk.CTkLabel(
            win, text="Zadig 是第三方免费工具；我们没有把它捆进安装包，只提供官方下载页。\n"
                      "这一步只影响电脑识别相机，不会修改相机。",
            text_color=MUTED, justify="left", wraplength=590,
            font=ctk.CTkFont(FONT, 11)).pack(anchor="w", padx=20, pady=(0, 8))

        addr = ctk.CTkEntry(win, width=560, height=34, font=ctk.CTkFont(FONT, 12))
        addr.insert(0, "https://zadig.akeo.ie/")
        addr.configure(state="readonly")
        addr.pack(anchor="w", padx=20, pady=(0, 10))

        row = ctk.CTkFrame(win, fg_color="transparent")
        row.pack(fill="x", padx=20, pady=(0, 14))
        open_btn = ctk.CTkButton(row, text="打开 Zadig 下载页", height=36, width=170,
                                 command=lambda: self.open_url("https://zadig.akeo.ie/"))
        self.style_action_btn(open_btn, primary=True)
        open_btn.pack(side="left")

        def copy_addr():
            try:
                self.clipboard_clear()
                self.clipboard_append("https://zadig.akeo.ie/")
                self.log("已复制 Zadig 下载地址：https://zadig.akeo.ie/")
            except Exception:
                pass

        ctk.CTkButton(row, text="复制地址", height=36, width=100, fg_color=CARD2,
                      hover_color="#2a3440", command=copy_addr).pack(side="left", padx=(8, 0))
        ctk.CTkButton(row, text="关闭", height=36, width=90, fg_color=CARD2,
                      hover_color="#2a3440", command=win.destroy).pack(side="right")
        win.after(80, win.lift)


def selftest() -> None:
    import tempfile
    import time

    log_path = os.path.join(tempfile.gettempdir(), "g95_wizard_selftest.log")
    logf = open(log_path, "w", encoding="utf-8", buffering=1)
    t0 = time.time()

    def mark(tag):
        try:
            logf.write(f"{time.time() - t0:7.3f} {tag}\n")
        except Exception:
            pass

    mark("start")
    assert LUT_SOURCES
    assert all(s["url"].startswith("https://") and s["license"] in ("MIT", "CC0")
               for s in LUT_SOURCES)
    luts.selftest()
    mark("luts.selftest done")
    a = App()
    mark("App created")
    # Pump the event loop directly instead of calling mainloop(): in windowed
    # PyInstaller builds CustomTkinter runs update() before the real loop, which
    # can fire scheduled callbacks early and leave a destroyed root behind.
    a.update_idletasks()
    a.update()
    # 首页三个主路径必须一致高亮：不能只亮两个。
    assert len(getattr(a, "home_task_primary_btns", [])) == 3
    assert all(b._primary for b in a.home_task_primary_btns)
    mark("home primary buttons ok")
    # 第 4 步只要求相机在线 + 底座卡就绪；救砖卡不再是刷机门票。
    a.official = "selftest-official.bin"
    a.install_done = {0, 1}
    a.camera = object()
    a.show_page("install")
    a.show_step(3)
    a.update_idletasks()
    a.update()
    # The card-in-camera confirmation is now a hard prerequisite; without it
    # the flash button stays gray.
    assert a.arm_btn.cget("state") == "disabled"
    assert not a.arm_done_row.winfo_ismapped()
    a.card_in_camera_var.set(True)
    a._sync_arm_button()
    assert a.arm_btn.cget("state") == "normal"
    assert not hasattr(a, "rescue_card_ready")
    # After the unlock mark is written, navigating away/back must not lose
    # the "go on to verify" button.
    a.arm_written = True
    a.camera = None
    a.show_step(3)
    a.update_idletasks()
    a.update()
    assert a.arm_done.cget("state") == "normal"
    assert a.arm_done_row.winfo_ismapped()
    assert a.arm_btn.cget("state") == "disabled"
    a.arm_written = False
    mark("step4 flash gate ok")
    # 救砖页只保留两个真实情况；初始都灰，选中一个才蓝。
    a.show_page("rescue")
    a.update_idletasks()
    a.update()
    assert len(a.rescue_mode_btns) == 2
    assert all(not b._selected for b in a.rescue_mode_btns.values())
    a._set_rescue_mode("restore")
    assert a.rescue_mode_btns["restore"]._selected
    assert not a.rescue_mode_btns["brick"]._selected
    mark("rescue modes ok")
    a.show_page("resources")
    a.update_idletasks()
    a.update()
    mark("resources shown")
    a.destroy()
    mark("destroyed")
    print("G95 Wizard GUI selftest PASS")
    mark("PASS printed")
    logf.close()


def selftest_core(official: str = "", out: str = "") -> None:
    """Headless check used after PyInstaller packaging."""
    assert core.sha256_file(core.asset("G95LDR.BIN")) == core.LDR_SHA
    assert core.sha256_file(core.asset("G95FONT.BIN")) == core.FONT_SHA
    assert core.sha256_file(core.asset("G95LUTS.BIN")) == core.LUT_PACK_SHA
    assert core.sha256_file(core.asset("G95LDR_FILMLUTS.BIN")) == core.LDR_FILMLUTS_SHA
    assert core.sha256_file(core.asset("G95FONT_FILMLUTS.BIN")) == core.FONT_FILMLUTS_SHA
    assert core.sha256_file(core.asset("G95LUTS_FILMLUTS.BIN")) == core.LUT_PACK_FILMLUTS_SHA
    assert core.sha256_file(core.asset("G95LDR_NAMES.BIN")) == core.LDR_NAMES_SHA
    assert core.sha256_file(core.asset("G95FONT_NAMES.BIN")) == core.FONT_NAMES_SHA
    assert os.path.isfile(core.asset("GLYPH_MAP.json"))
    for n in ("bridge.bin", "payload.bin", "postboot1_hook.bin"):
        assert os.path.isfile(os.path.join(core.PATCHES, n)), n
    luts.selftest()
    import preview as PV
    assert PV._HAS_COLOR3D
    im = PV.load_source("portrait_beach", 120)
    out = PV.apply_entry({"id": "selftest", "name": "内置", "kind": "builtin", "slot": 0}, im)
    assert out.size == im.size
    import base_build as BB
    assert BB.OFFICIAL_SHA == core.OFFICIAL_SHA
    assert BB.BASE_SHA == core.BASE_SHA
    if official:
        rep = core.build_base_image(official, out or os.path.join(core.user_data_dir(), "G95__V13.bin"))
        assert rep["output"]["sha256"] == core.BASE_SHA
        print("BASE BUILD PASS", rep["output"]["sha256"])
    print("CORE SELFTEST PASS")


def main() -> int:
    if "--selftest-core" in sys.argv:
        off = ""
        out = ""
        if "--official" in sys.argv:
            off = sys.argv[sys.argv.index("--official") + 1]
        if "--out" in sys.argv:
            out = sys.argv[sys.argv.index("--out") + 1]
        selftest_core(off, out)
        return 0
    if "--selftest" in sys.argv:
        selftest()
        return 0
    App().mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
