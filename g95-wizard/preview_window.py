"""LUT preview window: fixed built-in image on the left, selected LUT on the right."""
from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont

import customtkinter as ctk
from tkinter import ttk
from PIL import Image, ImageTk

import luts
import preview

BG = "#0b0e12"
CARD = "#151a21"
CARD2 = "#222a33"
TEXT = "#e8edf3"
MUTED = "#8b98a8"
FONT = "Microsoft YaHei UI"
ACCENT = "#2563eb"


class PreviewWindow(ctk.CTkToplevel):
    def __init__(self, master, entries: list[dict], start: int = 0):
        super().__init__(master)
        self.title("LUT 预览 — 左原图 / 右效果")
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        scale = ctk.ScalingTracker.get_window_scaling(self) or 1.0
        avail_w, avail_h = int(sw / scale), int(sh / scale)
        win_w = min(1180, max(900, avail_w - 40))
        win_h = min(820, max(600, avail_h - 70))
        self.geometry(f"{win_w}x{win_h}")
        self.minsize(min(960, win_w), min(620, win_h))
        self.configure(fg_color=BG)
        self.entries = [e for e in entries if e]
        self.idx = max(0, min(start, len(self.entries) - 1)) if self.entries else 0
        self._cell_w = 84
        self._strip_width = 0
        self._strip_geom: list[tuple[float, float]] = []
        self._strip_items: list[tuple[int, int, int]] = []
        self._strip_selected: int | None = None
        self._strip_total = 0.0
        self.image_key = preview.IMAGES[0][0]
        self._source = preview.load_source(self.image_key, 760)
        self._token = 0
        self._left_key = None
        self._left_tk = None
        self._right_tk = None
        self._build()
        self.bind("<Left>", lambda _e: self.step(-1))
        self.bind("<Right>", lambda _e: self.step(1))
        self.after(80, lambda: self.focus_force())
        self._show()

    def _build(self):
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=18, pady=(14, 6))
        ctk.CTkLabel(top, text="LUT 预览", text_color=TEXT,
                     font=ctk.CTkFont(FONT, 22, "bold")).pack(side="left")
        self.tabs = ctk.CTkSegmentedButton(
            top, values=[label for _k, label, _f in preview.IMAGES],
            command=self._pick_image, height=32)
        self.tabs.set(preview.IMAGES[0][1])
        self.tabs.pack(side="right")

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=18, pady=6)
        body.grid_columnconfigure(0, weight=1)
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(1, weight=1)
        for col, title in ((0, "原图"), (1, "当前 LUT")):
            ctk.CTkLabel(body, text=title, text_color=MUTED,
                         font=ctk.CTkFont(FONT, 12)).grid(row=0, column=col, sticky="w",
                                                          padx=6, pady=(0, 4))
        self.left = ctk.CTkLabel(body, text="", fg_color="#000000", corner_radius=8)
        self.left.grid(row=1, column=0, sticky="nsew", padx=(0, 6))
        self.right = ctk.CTkLabel(body, text="计算中…", fg_color="#000000", corner_radius=8,
                                  text_color=MUTED, font=ctk.CTkFont(FONT, 14))
        self.right.grid(row=1, column=1, sticky="nsew", padx=(6, 0))

        info = ctk.CTkFrame(self, fg_color=CARD, corner_radius=10)
        info.pack(fill="x", padx=18, pady=(6, 4))
        self.name = ctk.CTkLabel(info, text="", text_color=TEXT,
                                 font=ctk.CTkFont(FONT, 16, "bold"))
        self.name.pack(anchor="w", padx=12, pady=(8, 0))
        self.meta = ctk.CTkLabel(info, text="", text_color=MUTED,
                                 font=ctk.CTkFont(FONT, 11), justify="left")
        self.meta.pack(anchor="w", padx=12, pady=(2, 8))

        pick = ctk.CTkFrame(self, fg_color="transparent")
        pick.pack(fill="x", padx=18, pady=(2, 0))
        ctk.CTkLabel(pick, text="当前 LUT（点选，自动居中，横向滚动）", text_color=MUTED,
                     font=ctk.CTkFont(FONT, 11)).pack(anchor="w")
        self._strip_font = tkfont.Font(family=FONT, size=9)
        self._strip_num_font = tkfont.Font(family=FONT, size=8, weight="bold")
        self.strip = tk.Canvas(pick, height=62, bg=CARD, highlightthickness=0,
                               bd=0, xscrollincrement=8)
        self.strip.pack(fill="x", expand=True)
        self.strip_scroll = ttk.Scrollbar(pick, orient="horizontal",
                                          command=self.strip.xview)
        self.strip_scroll.pack(fill="x", pady=(2, 0))
        self.strip.configure(xscrollcommand=self.strip_scroll.set)
        self.strip.bind("<Configure>", self._on_strip_resize)
        self.strip.bind("<Button-1>", self._on_strip_click)
        self.strip.bind("<MouseWheel>", self._on_strip_wheel)

        bar = ctk.CTkFrame(self, fg_color="transparent")
        bar.pack(fill="x", padx=18, pady=(2, 12))
        ctk.CTkButton(bar, text="← 上一个", width=110, height=34,
                      command=lambda: self.step(-1)).pack(side="left")
        ctk.CTkButton(bar, text="下一个 →", width=110, height=34,
                      command=lambda: self.step(1)).pack(side="left", padx=6)
        self.counter = ctk.CTkLabel(bar, text="", text_color=MUTED,
                                    font=ctk.CTkFont(FONT, 11))
        self.counter.pack(side="left", padx=10)
        ctk.CTkLabel(bar, text="← / → 切换；也可直接点上面横向列表", text_color=MUTED,
                     font=ctk.CTkFont(FONT, 11)).pack(side="left", padx=8)
        ctk.CTkButton(bar, text="关闭", width=80, height=34, fg_color=CARD2,
                      hover_color="#2a3440", command=self.destroy).pack(side="right")

    def _pick_image(self, label: str):
        for key, lab, _f in preview.IMAGES:
            if lab == label:
                if key != self.image_key:
                    self.image_key = key
                    self._source = preview.load_source(key, 760)
                    self._show()
                return

    def _on_strip_resize(self, _event=None):
        width = max(1, self.strip.winfo_width())
        # Aim for roughly 15 cards in the visible strip; names are shortened
        # in the card, while the full name stays in the info panel above.
        cell = max(74, min(112, int((width - 12) / 15)))
        if width != self._strip_width or cell != self._cell_w:
            self._strip_width = width
            self._cell_w = cell
            self._draw_strip()
        self._center_strip(self.idx)

    def _fit_strip_text(self, text: str, max_px: int) -> str:
        text = text or "—"
        if self._strip_font.measure(text) <= max_px:
            return text
        ell = "…"
        while text and self._strip_font.measure(text + ell) > max_px:
            text = text[:-1]
        return text + ell if text else ell

    def _draw_strip(self):
        self.strip.delete("all")
        self._strip_geom = []
        self._strip_items = []
        self._strip_selected = None
        if not self.entries:
            self._strip_total = 1.0
            self.strip.configure(scrollregion=(0, 0, 1, 1))
            return
        cell = self._cell_w
        gap = 6
        # Half a viewport of padding on each side lets the first and last LUT
        # also sit in the exact centre, not just the middle ones.
        pad = max(4, self._strip_width // 2)
        height = max(48, int(self.strip.winfo_height()))
        self._strip_total = pad * 2 + len(self.entries) * cell + (len(self.entries) - 1) * gap
        for i, entry in enumerate(self.entries):
            x0 = pad + i * (cell + gap)
            x1 = x0 + cell
            mid = (x0 + x1) / 2
            rect = self.strip.create_rectangle(
                x0, 3, x1, height - 5, fill=CARD2, outline="#2a3440", width=1)
            num = self.strip.create_text(
                mid, 8, text=f"{i + 1:03d}", anchor="n",
                font=self._strip_num_font, fill=MUTED)
            name = self._fit_strip_text(entry.get("name", ""), cell - 10)
            label = self.strip.create_text(
                mid, 25, text=name, anchor="n", justify="center",
                font=self._strip_font, fill=TEXT)
            self._strip_geom.append((x0, x1))
            self._strip_items.append((rect, num, label))
        self.strip.configure(scrollregion=(0, 0, self._strip_total, height))
        self._update_strip_selection(self.idx)

    def _update_strip_selection(self, idx: int):
        if not self._strip_items:
            return
        prev = self._strip_selected
        if prev is not None and 0 <= prev < len(self._strip_items):
            rect, num, label = self._strip_items[prev]
            self.strip.itemconfigure(rect, fill=CARD2, outline="#2a3440")
            self.strip.itemconfigure(num, fill=MUTED)
            self.strip.itemconfigure(label, fill=TEXT)
        if 0 <= idx < len(self._strip_items):
            rect, num, label = self._strip_items[idx]
            self.strip.itemconfigure(rect, fill=ACCENT, outline="#4f8cff")
            self.strip.itemconfigure(num, fill="#dbeafe")
            self.strip.itemconfigure(label, fill="#ffffff")
            self._strip_selected = idx

    def _center_strip(self, idx: int):
        if not self._strip_geom or not (0 <= idx < len(self._strip_geom)):
            return
        width = self.strip.winfo_width()
        if width <= 1:
            self.after(30, lambda: self._center_strip(idx))
            return
        x0, x1 = self._strip_geom[idx]
        left = (x0 + x1) / 2 - width / 2
        left = max(0.0, min(max(0.0, self._strip_total - width), left))
        self.strip.xview_moveto(left / self._strip_total)

    def _on_strip_click(self, event):
        if not self._strip_geom:
            return
        x = self.strip.canvasx(event.x)
        for i, (x0, x1) in enumerate(self._strip_geom):
            if x0 <= x <= x1:
                self._select_index(i)
                self.after(20, self.focus_force)
                return "break"

    def _on_strip_wheel(self, event):
        if not self._strip_geom:
            return "break"
        step = -3 if event.delta > 0 else 3
        self.strip.xview_scroll(step, "units")
        return "break"

    def _select_index(self, idx: int):
        if not self.entries or not (0 <= idx < len(self.entries)):
            return
        if idx != self.idx:
            self.idx = idx
            self._show()
        else:
            self._center_strip(idx)

    def step(self, delta: int):
        if not self.entries:
            return
        self.idx = (self.idx + delta) % len(self.entries)
        self._show()

    def _entry(self) -> dict | None:
        return self.entries[self.idx] if self.entries else None

    def _set_left(self, im: Image.Image):
        tk = ImageTk.PhotoImage(im)
        self.left.configure(image=tk, text="")
        self._left_tk = tk

    def _show(self):
        if self._left_key != self.image_key:
            self._set_left(self._source)
            self._left_key = self.image_key
        if not self._strip_items and self.entries:
            self._draw_strip()
        e = self._entry()
        if not e:
            self.name.configure(text="没有可预览的 LUT")
            self.meta.configure(text="")
            self.counter.configure(text="0 / 0")
            return
        name = e.get("name", "")
        self.name.configure(text=name)
        self.meta.configure(
            text=f"来源项目：{luts.source_project(e)}    "
                 f"分类：{luts.CATEGORY_LABELS.get(e.get('category','uncategorized'), '未分类')}    "
                 f"风格：{luts.STYLE_LABELS.get(e.get('style','neutral'), '自然')}\n"
                 f"家族：{e.get('family','') or '—'}    变体：{e.get('variant','base')}")
        self.counter.configure(text=f"{self.idx + 1} / {len(self.entries)}")
        self._update_strip_selection(self.idx)
        self._center_strip(self.idx)
        self.right.configure(image=None, text="计算中…")
        self._token += 1
        token = self._token
        try:
            # A preview switch is ~10 ms with Pillow's native 3D LUT path;
            # rendering in the UI thread avoids the old Tk worker-thread race
            # that could leave this label stuck on "计算中…".
            out = preview.render(e, self.image_key, self._source)
        except Exception as exc:
            self._render_failed(token, str(exc))
            return
        self._render_done(token, out)

    def _render_done(self, token: int, out: Image.Image):
        if token != self._token:
            return
        # Keep the old PhotoImage alive until the label no longer references
        # it; assigning self._right_tk first would let Python free the Tcl
        # image while the label still points at it.
        tk = ImageTk.PhotoImage(out)
        self.right.configure(image=tk, text="")
        self._right_tk = tk

    def _render_failed(self, token: int, msg: str):
        if token != self._token:
            return
        self.right.configure(image=None, text="预览失败：" + msg[:80])
