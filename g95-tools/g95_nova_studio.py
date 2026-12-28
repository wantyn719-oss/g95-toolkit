#!/usr/bin/env python3
"""G95 NOVA Studio — Open-Source Desktop Manager for Panasonic Lumix DC-G95 (MC381).

Zero external dependencies (pure Python 3 + built-in tkinter/ttk):
  - Tab 1: External LUT Pack Manager (import any .cube 17^3/33^3/65^3 -> A:\\G95LUTS.BIN)
  - Tab 2: SD-Card Plugin Installer & Stock Revert (auto-detects Panasonic SD cards)
  - Tab 3: Objective ColorChecker 24-LUT Verifier & MP4 Video Bitrate Analyzer

Usage:
  python g95-tools/g95_nova_studio.py            # Launch GUI
  python g95-tools/g95_nova_studio.py --selftest # Headless smoke test (CI / Rule 14)
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import string
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_lut_pack as PACK                                       # noqa: E402
import g95_verify_lut as VLUT                                     # noqa: E402
import g95_verify_video as VVID                                   # noqa: E402

LATEST_PLUGIN = os.path.join(BASE, "artifacts/plugins/nova_v9_5_zh/G95LDR.BIN")
DEFAULT_PACK = os.path.join(BASE, "archive/old-builds/nova_v5_0_zh/G95LUTS.BIN")


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def find_lumix_sd_cards() -> list[str]:
    cards = []
    for letter in string.ascii_uppercase:
        root = f"{letter}:\\"
        if os.path.isdir(os.path.join(root, "DCIM")) and os.path.isdir(os.path.join(root, "PRIVATE")):
            cards.append(root)
    return cards


class NovaStudioApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("G95 NOVA Studio — 松下 G95 开源固件与实时 LUT 工具")
        self.geometry("940x620")
        self.configure(bg="#111216")

        self.slots = PACK.default_slots()
        if os.path.exists(DEFAULT_PACK):
            try:
                info = PACK.read_pack(DEFAULT_PACK)
                for i, m in enumerate(info["manifest"][:24]):
                    self.slots[i]["name"] = m["name"]
                    self.slots[i]["flags"] = m["flags"]
                    self.slots[i]["source"] = m["source"]
            except Exception:
                pass

        self._style_ui()
        self._build_ui()
        self.refresh_sd_cards()
        self.refresh_lut_table()

    def _style_ui(self) -> None:
        st = ttk.Style(self)
        try:
            st.theme_use("clam")
        except Exception:
            pass
        st.configure(".", background="#111216", foreground="#F2F2F7", font=("Microsoft YaHei UI", 10))
        st.configure("TNotebook", background="#111216", borderwidth=0)
        st.configure("TNotebook.Tab", background="#1C1D24", foreground="#B0B0BA", padding=(16, 8))
        st.map("TNotebook.Tab", background=[("selected", "#2A2C36")], foreground=[("selected", "#F5A623")])
        st.configure("TFrame", background="#111216")
        st.configure("TLabelframe", background="#16171E", foreground="#F5A623")
        st.configure("TLabelframe.Label", background="#16171E", foreground="#F5A623", font=("Microsoft YaHei UI", 10, "bold"))
        st.configure("TButton", background="#2A2C36", foreground="#F2F2F7", padding=(12, 6))
        st.map("TButton", background=[("active", "#3A3D4B")])
        st.configure("Accent.TButton", background="#F5A623", foreground="#111216", font=("Microsoft YaHei UI", 10, "bold"))
        st.map("Accent.TButton", background=[("active", "#FFB73B")])
        st.configure("Treeview", background="#181920", fieldbackground="#181920", foreground="#F2F2F7", rowheight=26)
        st.configure("Treeview.Heading", background="#232530", foreground="#F5A623", font=("Microsoft YaHei UI", 10, "bold"))

    def _build_ui(self) -> None:
        hdr = tk.Frame(self, bg="#16171E", height=54)
        hdr.pack(fill="x")
        tk.Label(hdr, text="▌ G95 NOVA Studio", bg="#16171E", fg="#F5A623",
                 font=("Microsoft YaHei UI", 14, "bold")).pack(side="left", padx=16, pady=12)
        tk.Label(hdr, text="松下 Lumix DC-G95 实时 .cube LUT 打包 · SD 卡管理 · 自动色卡与码率体检",
                 bg="#16171E", fg="#9A9AA6", font=("Microsoft YaHei UI", 9)).pack(side="left", padx=4)

        # Global SD-card selector bar
        bar = tk.Frame(self, bg="#111216")
        bar.pack(fill="x", padx=14, pady=(10, 4))
        tk.Label(bar, text="目标 SD 卡:", bg="#111216", fg="#F2F2F7").pack(side="left")
        self.sd_var = tk.StringVar(value="未检测到松下 SD 卡")
        self.sd_combo = ttk.Combobox(bar, textvariable=self.sd_var, state="readonly", width=26)
        self.sd_combo.pack(side="left", padx=8)
        ttk.Button(bar, text="刷新读卡器", command=self.refresh_sd_cards).pack(side="left")
        self.status_lbl = tk.Label(bar, text="就绪", bg="#111216", fg="#9A9AA6")
        self.status_lbl.pack(side="right")

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=14, pady=10)

        self.tab_lut = ttk.Frame(nb)
        self.tab_sd = ttk.Frame(nb)
        self.tab_ver = ttk.Frame(nb)
        nb.add(self.tab_lut, text="  1. 外置 LUT 管理 (.cube → G95LUTS.BIN)  ")
        nb.add(self.tab_sd, text="  2. SD 卡插件安装与恢复原厂  ")
        nb.add(self.tab_ver, text="  3. 色卡验色 & 4K 视频码率体检  ")

        self._build_lut_tab()
        self._build_sd_tab()
        self._build_verify_tab()

    def _build_lut_tab(self) -> None:
        cols = ("slot", "name", "flags", "source")
        self.lut_tree = ttk.Treeview(self.tab_lut, columns=cols, show="headings", height=15)
        for cid, txt, w in (("slot", "槽位", 60), ("name", "显示名称", 240),
                            ("flags", "通道模式", 130), ("source", "来源文件", 320)):
            self.lut_tree.heading(cid, text=txt)
            self.lut_tree.column(cid, width=w, anchor="w")
        self.lut_tree.pack(fill="both", expand=True, padx=8, pady=8)

        ctl = tk.Frame(self.tab_lut, bg="#111216")
        ctl.pack(fill="x", padx=8, pady=(0, 8))
        self.vlog_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(ctl, text="V-Log L 曲线提升 (仅真实 V-Log .cube 勾选)", variable=self.vlog_var).pack(side="left", padx=4)
        ttk.Button(ctl, text="导入 .cube 替换选中槽位", command=self.import_cube).pack(side="left", padx=8)
        ttk.Button(ctl, text="恢复默认 24 款胶片", command=self.reset_default_luts).pack(side="left", padx=4)
        ttk.Button(ctl, text="一键写入 SD 卡 G95LUTS.BIN", style="Accent.TButton",
                   command=self.write_luts_to_sd).pack(side="right", padx=4)

    def _build_sd_tab(self) -> None:
        box = ttk.LabelFrame(self.tab_sd, text="当前 SD 卡插件状态（纯 SD 卡内存加载，拔卡即回原厂）")
        box.pack(fill="x", padx=10, pady=10)
        self.sd_info = tk.Text(box, height=10, bg="#181920", fg="#F2F2F7", relief="flat", font=("Consolas", 10))
        self.sd_info.pack(fill="x", padx=10, pady=10)

        btns = tk.Frame(self.tab_sd, bg="#111216")
        btns.pack(fill="x", padx=10, pady=6)
        ttk.Button(btns, text="一键安装 / 更新最新 G95 NOVA (v6.0 + G95LUTS.BIN)",
                   style="Accent.TButton", command=self.install_plugin_to_sd).pack(side="left", padx=4)
        ttk.Button(btns, text="一键卸载插件（恢复纯原厂）", command=self.revert_sd_to_stock).pack(side="left", padx=12)

    def _build_verify_tab(self) -> None:
        bar = tk.Frame(self.tab_ver, bg="#111216")
        bar.pack(fill="x", padx=10, pady=8)
        ttk.Button(bar, text="一键体检 SD 卡 MP4 视频码率", style="Accent.TButton",
                   command=self.run_video_check).pack(side="left", padx=4)
        ttk.Button(bar, text="选择 25 张色卡照片目录并验色", command=self.run_lut_check).pack(side="left", padx=10)
        self.ver_log = tk.Text(self.tab_ver, bg="#181920", fg="#F2F2F7", relief="flat", font=("Consolas", 10))
        self.ver_log.pack(fill="both", expand=True, padx=10, pady=(0, 10))

    def refresh_sd_cards(self) -> None:
        cards = find_lumix_sd_cards()
        self.sd_combo["values"] = cards
        if cards:
            self.sd_var.set(cards[0])
            self._update_sd_info(cards[0])
        else:
            self.sd_var.set("未检测到松下 SD 卡")
            self._update_sd_info(None)

    def _update_sd_info(self, root: str | None) -> None:
        self.sd_info.delete("1.0", "end")
        if not root:
            self.sd_info.insert("end", "请插入松下相机 SD 卡（含 DCIM 与 PRIVATE 目录）后点击「刷新读卡器」。\n")
            return
        self.sd_info.insert("end", f"检测到松下 SD 卡: {root}\n")
        for fn in ("G95LDR.BIN", "G95LUTS.BIN", "G95CFG.BIN"):
            p = os.path.join(root, fn)
            if os.path.exists(p):
                self.sd_info.insert("end", f"  [已安装] {fn:14s}  {os.path.getsize(p):7d} B  SHA256={sha256_file(p)[:16]}...\n")
            else:
                self.sd_info.insert("end", f"  [未安装] {fn}\n")
        if os.path.exists(LATEST_PLUGIN):
            self.sd_info.insert("end", f"\n本地最新插件: {os.path.basename(LATEST_PLUGIN)} (v6.0)  SHA256={sha256_file(LATEST_PLUGIN)[:16]}...\n")

    def refresh_lut_table(self) -> None:
        for item in self.lut_tree.get_children():
            self.lut_tree.delete(item)
        for s in self.slots:
            fl_txt = "全通道 (7)" if s["flags"] == 7 else "仅色度 (5)"
            self.lut_tree.insert("", "end", iid=str(s["slot"]),
                                 values=(f"{s['slot']:02d}", s["name"], fl_txt, s["source"]))

    def import_cube(self) -> None:
        sel = self.lut_tree.selection()
        if not sel:
            messagebox.showinfo("提示", "请先在列表里点选要替换的 LUT 槽位 (00..23)。")
            return
        slot_i = int(sel[0])
        path = filedialog.askopenfilename(title="选择 Adobe .cube 3D LUT 文件",
                                          filetypes=[("Cube 3D LUT", "*.cube"), ("All Files", "*.*")])
        if not path:
            return
        try:
            title, sz, dmin, dmax, data = PACK.parse_cube(path)
            logical = PACK.cube_to_logical(sz, dmin, dmax, data, vlog_lift=self.vlog_var.get())
            self.slots[slot_i] = {
                "slot": slot_i, "name": title[:20], "flags": 7,
                "source": f"{os.path.basename(path)} ({sz}^3)", "logical": logical,
            }
            self.refresh_lut_table()
            self.status_lbl.config(text=f"已转换 {os.path.basename(path)} ({sz}³) → 槽位 {slot_i:02d}")
        except Exception as e:
            messagebox.showerror("导入失败", str(e))

    def reset_default_luts(self) -> None:
        self.slots = PACK.default_slots()
        self.refresh_lut_table()
        self.status_lbl.config(text="已恢复默认 24 款胶片 LUT")

    def write_luts_to_sd(self) -> None:
        root = self.sd_var.get()
        if not os.path.isdir(root):
            messagebox.showwarning("未检测到 SD 卡", "请先插入松下 SD 卡并点击「刷新读卡器」。")
            return
        out = os.path.join(root, "G95LUTS.BIN")
        res = PACK.write_pack(out, self.slots)
        self._update_sd_info(root)
        self.status_lbl.config(text=f"已写入 {out} (CRC32={res['crc32']})")
        messagebox.showinfo("写入成功", f"已将 24 款 LUT 写入 {out}\nCRC32: {res['crc32']}\n拔卡插回相机即可生效，无需重刷！")

    def install_plugin_to_sd(self) -> None:
        root = self.sd_var.get()
        if not os.path.isdir(root):
            messagebox.showwarning("未检测到 SD 卡", "请先插入松下 SD 卡并点击「刷新读卡器」。")
            return
        if not os.path.exists(LATEST_PLUGIN):
            messagebox.showerror("缺少插件文件", f"未找到 {LATEST_PLUGIN}")
            return
        dst_ldr = os.path.join(root, "G95LDR.BIN")
        shutil.copy2(LATEST_PLUGIN, dst_ldr)
        assert sha256_file(dst_ldr) == sha256_file(LATEST_PLUGIN)
        PACK.write_pack(os.path.join(root, "G95LUTS.BIN"), self.slots)
        self._update_sd_info(root)
        messagebox.showinfo("安装完成", "已安装 G95 NOVA v6.0 与外置 LUT 包，SHA-256 核对一致！")

    def revert_sd_to_stock(self) -> None:
        root = self.sd_var.get()
        if not os.path.isdir(root):
            return
        for fn in ("G95LDR.BIN", "G95LUTS.BIN", "G95CFG.BIN", "G95MENU.BIN"):
            p = os.path.join(root, fn)
            if os.path.exists(p):
                os.remove(p)
        self._update_sd_info(root)
        messagebox.showinfo("已恢复原厂", "已清除卡上所有 G95 NOVA 文件，相机开机将完全保持原厂状态。")

    def run_video_check(self) -> None:
        root = self.sd_var.get()
        target = os.path.join(root, "DCIM") if os.path.isdir(root) else filedialog.askdirectory(title="选择包含 MP4 的文件夹")
        if not target or not os.path.isdir(target):
            return
        self.ver_log.delete("1.0", "end")
        self.ver_log.insert("end", f"正在扫描 {target} 中的 MP4/MOV 视频...\n")

        def worker() -> None:
            mp4s = []
            for dp, _, fns in os.walk(target):
                for fn in fns:
                    if fn.lower().endswith((".mp4", ".mov")):
                        mp4s.append(os.path.join(dp, fn))
            mp4s.sort()
            lines = [f"共找到 {len(mp4s)} 个视频文件:\n"]
            for p in mp4s[-12:]:
                r = VVID.analyze_mp4(p)
                if "error" in r:
                    lines.append(f"[ERR] {r['file']}: {r['error']}\n")
                else:
                    lines.append(
                        f"[OK]  {r['file']:16s} {r['resolution']:10s} {r['fps']:6.2f}fps  "
                        f"{r['duration_s']:6.2f}s  平均={r['avg_mbps']:6.2f} Mbps  峰值1s={r['peak_1s_mbps']:6.2f} Mbps  {r['codec']} L{r['avc_level']}\n"
                    )
            self.after(0, lambda: self.ver_log.insert("end", "".join(lines)))

        threading.Thread(target=worker, daemon=True).start()

    def run_lut_check(self) -> None:
        d = filedialog.askdirectory(title="选择包含 25 张色卡连拍 JPG 的文件夹")
        if not d:
            return
        self.ver_log.delete("1.0", "end")
        self.ver_log.insert("end", f"正在对 {d} 运行 24-LUT A/B 客观验色，请稍候约 20 秒...\n")

        def worker() -> None:
            jpegs = sorted({os.path.normcase(os.path.join(d, f)): os.path.join(d, f)
                            for f in os.listdir(d) if f.lower().endswith(".jpg")}.values())
            if len(jpegs) < 2:
                self.after(0, lambda: self.ver_log.insert("end", "需要至少 2 张 JPG 照片。\n"))
                return
            base_rgb = VLUT.decode_jpeg_rgb(jpegs[0])
            self.after(0, lambda: self.ver_log.insert("end", f"[BASE] Shot 00: {os.path.basename(jpegs[0])}\n"))
            for i, jpg in enumerate(jpegs[1:25]):
                s = self.slots[i]
                cam_rgb = VLUT.decode_jpeg_rgb(jpg)
                ref_rgb = VLUT.simulate_lut_on_pixels(base_rgb, s["logical"], s["flags"])
                m = VLUT.compare_rgb(cam_rgb, ref_rgb, base_rgb)
                st = "PASS" if m["pass"] else "WARN"
                line = (f"[{st}] Shot {i+1:02d} ({s['name']:16s}): 误差={m['mean_rgb_err_vs_math']:5.2f}  "
                        f"亮度={m['luma_cam']:5.1f}/{m['luma_math']:5.1f}  饱和={m['sat_cam']:5.1f}/{m['sat_math']:5.1f}\n")
                self.after(0, lambda ln=line: self.ver_log.insert("end", ln))

        threading.Thread(target=worker, daemon=True).start()


def selftest() -> None:
    slots = PACK.default_slots()
    assert len(slots) == 24
    assert os.path.exists(LATEST_PLUGIN), f"Missing {LATEST_PLUGIN}"
    # Verify tkinter can instantiate & destroy cleanly
    root = tk.Tk()
    root.withdraw()
    root.destroy()
    print(f"G95 NOVA Studio selftest PASS (24 slots ready, latest plugin={os.path.basename(LATEST_PLUGIN)}, tkinter OK)")


def main() -> None:
    ap = argparse.ArgumentParser(description="G95 NOVA Studio Desktop App")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        selftest()
        return
    NovaStudioApp().mainloop()


if __name__ == "__main__":
    main()
