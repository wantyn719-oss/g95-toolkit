#!/usr/bin/env python3
"""G95 工具箱 安装程序（Windows 安装向导）。

Build:  python g95-wizard/build_setup.py
Run:    python g95-wizard/installer_app.py
Test:   python g95-wizard/installer_app.py --selftest
"""
from __future__ import annotations

import argparse
import hashlib
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import customtkinter as ctk
from tkinter import filedialog, messagebox

try:
    import install_common as IC
except Exception as e:  # pragma: no cover
    print("install_common import failed:", e)
    raise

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
VERSION = "1.0"


def payload_dir() -> str:
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
        return os.path.join(base, "payload", "G95Wizard")
    return os.path.join(HERE, "payload", "G95Wizard")


def payload_path() -> str:
    return os.path.join(payload_dir(), IC.APP_EXE)


def running_app_pids() -> list[int]:
    """Return PIDs of a running G95Wizard.exe (old install or portable)."""
    try:
        out = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq G95Wizard.exe", "/FO", "CSV", "/NH"],
            capture_output=True, text=True, timeout=10,
            creationflags=0x08000000).stdout
    except Exception:
        return []
    pids = []
    for line in out.splitlines():
        parts = [x.strip().strip('"') for x in line.split(",")]
        if parts and parts[0].lower() == "g95wizard.exe":
            try:
                pids.append(int(parts[1]))
            except (IndexError, ValueError):
                pass
    return pids


def close_running_app() -> None:
    try:
        subprocess.run(["taskkill", "/F", "/IM", "G95Wizard.exe"],
                       capture_output=True, timeout=15,
                       creationflags=0x08000000)
    except Exception:
        pass
    time.sleep(1)


def valid_install_dir(path: str) -> bool:
    """Reject relative paths and obvious full-width-punctuation typos."""
    path = (path or "").strip().strip('"')
    if not re.match(r"^[A-Za-z]:[\\/]", path):
        return False
    # Full-width colon/comma are common when a Chinese IME is active.
    if re.search(r"[\uFF1A\u3001\uFF0C]", path):
        return False
    return True


class Installer(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("G95 工具箱 安装程序")
        self.geometry("820x560")
        self.resizable(False, False)
        self.configure(fg_color=BG)
        self.page = 0
        self.install_target = ""
        self.log_lines = []
        self.q = queue.Queue()
        self._build()
        self.show(0)
        self.after(50, self._poll)

    def _build(self):
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        side = ctk.CTkFrame(self, width=250, corner_radius=0, fg_color="#0b0e12")
        side.grid(row=0, column=0, sticky="nsw")
        side.grid_propagate(False)
        ctk.CTkLabel(side, text="G95", text_color=TEXT,
                     font=ctk.CTkFont(FONT, 34, "bold")).pack(anchor="w", padx=24, pady=(28, 0))
        ctk.CTkLabel(side, text="工具箱 安装程序", text_color=MUTED,
                     font=ctk.CTkFont(FONT, 13)).pack(anchor="w", padx=24, pady=(0, 30))
        self.step_rows = []
        for i, (t, s) in enumerate((("欢迎", "选择安装位置"),
                                    ("安装", "复制文件与快捷方式"),
                                    ("完成", "启动或关闭"))):
            row = ctk.CTkFrame(side, fg_color="transparent")
            row.pack(fill="x", padx=18, pady=8)
            dot = ctk.CTkLabel(row, text=str(i + 1), width=28, height=28, corner_radius=14,
                               fg_color=CARD2, text_color=MUTED,
                               font=ctk.CTkFont(FONT, 12, "bold"))
            dot.pack(side="left", padx=(0, 10))
            box = ctk.CTkFrame(row, fg_color="transparent")
            box.pack(side="left")
            ctk.CTkLabel(box, text=t, text_color=TEXT, anchor="w",
                         font=ctk.CTkFont(FONT, 13, "bold")).pack(anchor="w")
            ctk.CTkLabel(box, text=s, text_color=MUTED, anchor="w",
                         font=ctk.CTkFont(FONT, 10)).pack(anchor="w")
            self.step_rows.append(dot)

        self.main = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
        self.main.grid(row=0, column=1, sticky="nsew")
        self.main.grid_columnconfigure(0, weight=1)
        self.main.grid_rowconfigure(1, weight=1)
        head = ctk.CTkFrame(self.main, fg_color="transparent")
        head.grid(row=0, column=0, sticky="we", padx=28, pady=(24, 8))
        self.title_lbl = ctk.CTkLabel(head, text="", text_color=TEXT,
                                      font=ctk.CTkFont(FONT, 22, "bold"))
        self.title_lbl.pack(anchor="w")
        self.sub_lbl = ctk.CTkLabel(head, text="", text_color=MUTED,
                                    font=ctk.CTkFont(FONT, 12))
        self.sub_lbl.pack(anchor="w", pady=(2, 0))
        self.body = ctk.CTkFrame(self.main, fg_color="transparent")
        self.body.grid(row=1, column=0, sticky="nsew", padx=28, pady=8)

    def _clear(self):
        for w in self.body.winfo_children():
            w.destroy()

    def show(self, idx):
        self.page = idx
        for i, dot in enumerate(self.step_rows):
            dot.configure(fg_color=ACCENT if i == idx else CARD2,
                          text_color="#ffffff" if i == idx else MUTED)
        self._clear()
        if idx == 0:
            self._page_welcome()
        elif idx == 1:
            self._page_progress()
        else:
            self._page_done()

    def _page_welcome(self):
        self.title_lbl.configure(text="欢迎安装 G95 工具箱")
        self.sub_lbl.configure(text="给 Panasonic DC-G95 的桌面工具：首次安装向导 + 24 槽 LUT 管理")
        f = self.body
        ctk.CTkLabel(f, text="安装位置", text_color=TEXT,
                     font=ctk.CTkFont(FONT, 12, "bold")).pack(anchor="w", pady=(4, 4))
        row = ctk.CTkFrame(f, fg_color="transparent")
        row.pack(fill="x")
        self.path_entry = ctk.CTkEntry(row, height=36, font=ctk.CTkFont(FONT, 12))
        self.path_entry.insert(0, IC.default_install_dir())
        self.path_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(row, text="浏览", width=80, height=36, fg_color=CARD2,
                      hover_color="#2a3440", command=self.browse).pack(side="left")
        self.desktop_var = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(f, text="在桌面创建快捷方式", variable=self.desktop_var,
                        font=ctk.CTkFont(FONT, 12)).pack(anchor="w", pady=12)
        ctk.CTkLabel(f, text="安装后会创建开始菜单/桌面快捷方式，并出现在“应用和功能”里，可正常卸载。",
                     text_color=MUTED, font=ctk.CTkFont(FONT, 11)).pack(anchor="w", pady=(0, 8))
        ctk.CTkLabel(f, text="安装包不包含松下官方固件；首次使用时工具会带你打开官方下载页。",
                     text_color=WARN, font=ctk.CTkFont(FONT, 11), wraplength=520,
                     justify="left").pack(anchor="w", pady=(0, 12))
        self.install_btn = ctk.CTkButton(f, text="安装", height=44, width=180,
                                         command=self.start_install)
        self.install_btn.pack(anchor="e", pady=10)

    def browse(self):
        p = filedialog.askdirectory(title="选择安装位置")
        if p:
            self.path_entry.delete(0, "end")
            self.path_entry.insert(0, p)

    def _page_progress(self):
        self.title_lbl.configure(text="正在安装")
        self.sub_lbl.configure(text="请稍候，正在复制文件并创建快捷方式")
        f = self.body
        self.progress = ctk.CTkProgressBar(f, height=12)
        self.progress.pack(fill="x", pady=(8, 12))
        self.progress.set(0)
        self.progress_lbl = ctk.CTkLabel(f, text="准备中…", text_color=MUTED,
                                         font=ctk.CTkFont(FONT, 12))
        self.progress_lbl.pack(anchor="w")
        self.log_box = ctk.CTkTextbox(f, height=200, fg_color=CARD, text_color=TEXT,
                                      font=ctk.CTkFont("Consolas", 11), wrap="word")
        self.log_box.pack(fill="both", expand=True, pady=10)
        self.log_box.configure(state="disabled")

    def log(self, msg):
        self.q.put(("log", str(msg)))

    def _poll(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "log":
                    self.log_box.configure(state="normal")
                    self.log_box.insert("end", val + "\n")
                    self.log_box.see("end")
                    self.log_box.configure(state="disabled")
                    self.progress_lbl.configure(text=val[:80])
                elif kind == "progress":
                    self.progress.set(val)
                elif kind == "done":
                    self.show(2)
                elif kind == "error":
                    messagebox.showerror("安装失败", val)
                    self.show(0)
        except queue.Empty:
            pass
        except Exception:
            pass
        try:
            if self.winfo_exists():
                self.after(50, self._poll)
        except Exception:
            pass

    def start_install(self):
        target_dir = self.path_entry.get().strip().strip('"')
        if not valid_install_dir(target_dir):
            messagebox.showerror(
                "安装位置",
                "请填写完整的 Windows 路径，例如：\n"
                "C:\\Users\\你的名字\\Programs\\G95Wizard\n\n"
                "注意：用英文冒号和英文反斜杠；不要用中文输入法的全角标点。")
            return
        if os.path.abspath(target_dir).lower().startswith(
                (os.environ.get("WINDIR", "C:\\Windows")).lower(),):
            messagebox.showerror("安装位置", "不能安装到 Windows 系统目录")
            return
        if running_app_pids():
            if not messagebox.askyesno(
                    "关闭旧版",
                    "安装前需要关闭正在运行的 G95 工具箱。\n\n"
                    "安装程序会先关闭它，再继续安装。现在关闭并继续？"):
                return
            close_running_app()
        self.install_btn.configure(state="disabled")
        self.install_target = target_dir
        desktop = bool(self.desktop_var.get())
        self.show(1)

        def work():
            try:
                if not valid_install_dir(target_dir):
                    raise RuntimeError("安装位置不是完整的 Windows 路径")
                src_dir = payload_dir()
                src = payload_path()
                if not os.path.isfile(src):
                    raise RuntimeError("安装包内缺少 G95Wizard/G95Wizard.exe")
                self.q.put(("progress", 0.1))
                os.makedirs(target_dir, exist_ok=True)
                shutil.copytree(src_dir, target_dir, dirs_exist_ok=True)
                dst = os.path.join(target_dir, IC.APP_EXE)
                self.log(f"已复制程序文件夹：{target_dir}")
                self.q.put(("progress", 0.55))
                if hashlib.sha256(open(src, "rb").read()).hexdigest() != \
                        hashlib.sha256(open(dst, "rb").read()).hexdigest():
                    raise RuntimeError("复制后 SHA 不一致")
                self.log("文件校验通过")
                self.q.put(("progress", 0.7))
                made = IC.create_shortcuts(dst, desktop=desktop)
                for p in made:
                    self.log("已创建快捷方式：" + p)
                IC.write_uninstall_registry(VERSION, dst)
                self.log("已写入卸载信息（应用和功能）")
                self.q.put(("progress", 1.0))
                self.q.put(("done", None))
            except PermissionError:
                msg = ("有文件被占用，安装没有完成。\n"
                       "请关闭 G95 工具箱（或杀毒软件）后重新安装。")
                self.log("安装失败：" + msg)
                self.q.put(("error", msg))
            except Exception as e:
                short = str(e).splitlines()[0][:200]
                self.log("安装失败：" + short)
                traceback.print_exc()
                self.q.put(("error", str(e)))
        threading.Thread(target=work, daemon=True).start()

    def _page_done(self):
        self.title_lbl.configure(text="安装完成")
        self.sub_lbl.configure(text="G95 工具箱已安装到本机")
        f = self.body
        ctk.CTkLabel(f, text="✓", text_color=OK,
                     font=ctk.CTkFont(FONT, 42, "bold")).pack(anchor="w", pady=(0, 6))
        ctk.CTkLabel(f, text="以后可以从开始菜单或桌面快捷方式打开；\n"
                             "卸载：Windows「应用和功能」→ G95 工具箱 → 卸载。",
                     text_color=TEXT, justify="left",
                     font=ctk.CTkFont(FONT, 12)).pack(anchor="w", pady=4)
        row = ctk.CTkFrame(f, fg_color="transparent")
        row.pack(fill="x", pady=18)
        ctk.CTkButton(row, text="启动 G95 工具箱", height=42, width=180,
                      command=self.launch).pack(side="left", padx=(0, 8))
        ctk.CTkButton(row, text="打开安装目录", height=42, width=130, fg_color=CARD2,
                      hover_color="#2a3440", command=self.open_dir).pack(side="left", padx=(0, 8))
        ctk.CTkButton(row, text="关闭", height=42, width=90, fg_color=CARD2,
                      hover_color="#2a3440", command=self.destroy).pack(side="right")

    def launch(self):
        import subprocess
        target = self.install_target or IC.default_install_dir()
        exe = os.path.join(target, IC.APP_EXE)
        if not os.path.isfile(exe):
            messagebox.showerror("启动失败", "找不到已安装的程序：\\n" + exe)
            return
        try:
            subprocess.Popen([exe], cwd=os.path.dirname(exe))
            self.destroy()
        except Exception as e:
            messagebox.showerror("启动失败", str(e))

    def open_dir(self):
        target = self.install_target or IC.default_install_dir()
        if not os.path.isdir(target):
            messagebox.showerror("打开失败", "安装目录不存在：\\n" + target)
            return
        try:
            os.startfile(target)
        except Exception:
            import subprocess
            subprocess.Popen(["explorer", target])


def uninstall() -> int:
    if not messagebox.askyesno("卸载 G95 工具箱",
                               "确定要卸载 G95 工具箱吗？\n"
                               "已写到 SD 卡上的插件/LUT 不会被删除。"):
        return 1
    IC.remove_shortcuts()
    IC.remove_uninstall_registry()
    IC.schedule_self_delete(IC.registered_install_dir())
    messagebox.showinfo("已卸载", "G95 工具箱已卸载。")
    return 0


def selftest() -> int:
    p = payload_path()
    assert os.path.isfile(p), p
    with open(p, "rb") as f:
        assert f.read(2) == b"MZ"
    assert IC.default_install_dir()
    print("INSTALLER SELFTEST PASS", p, os.path.getsize(p))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--uninstall", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.uninstall:
        return uninstall()
    Installer().mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
