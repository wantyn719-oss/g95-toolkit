#!/usr/bin/env python3
"""G95 NOVA v3.3 — Non-Destructive Long-Press Trigger + Native Panasonic Controls (864x480).

Direct port of NOVA's open_combo architecture (third_party/repos/nova/developer/src/fw.c:195-241):
  * Zero stock button sacrificed!
      - Hold trigger key (~0.50 s = 50 scans at 100 Hz) -> opens G95 NOVA cleanly,
        stock firmware NEVER sees the press.
      - Short press (< 0.50 s) -> automatically replays a clean press/hold/release
        sequence to stock firmware so MENU / DISP. / AF-AE LOCK keep 100% factory behavior!
      - User-selectable trigger key in Tools (工具与系统 -> 呼出快捷键):
          0: 长按 MENU   (default, same as NOVA!)
          1: 长按 DISP.
          2: 长按 AF/AE
  * 100% Native Panasonic camera controls:
      - Up / Down           : Move selection
      - Right or MENU/SET   : Enter submenu / toggle switch / cycle value
      - Left                : ALWAYS returns to parent page from ANY row (HOME -> close)
  * Calibrated 864x480 2:1 modern Lumix Dark-Glass Chinese UI, 24px AA Microsoft YaHei,
    6-row layout with zero clipping, 480-line fast redraw/erase, and all NOVA v2/v3 features.

New file (AGENTS rule 13: never overwrite previous builders/snapshots).
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import sys
import zlib

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_addr as A                                              # noqa: E402
import g95_lut_compose as COMP                                    # noqa: E402
import g95_lut_select as LSEL                                     # noqa: E402
import g95_lut_selector_build as S                                # noqa: E402
import g95_nova_v1_build as V1                                    # noqa: E402
import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v2_zh_build as ZH                                 # noqa: E402
import g95_nova_v3_zh_build as V3                                 # noqa: E402
import g95_nova_v3_1_zh_build as V31                              # noqa: E402

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v3_3_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "nova_v3_3_zh_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT

# ---- Verified firmware addresses ----
KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = (
    V2.KEY_SITE, V2.KEY_ORIG, V2.KEY_TARGET, V2.KEY_STATE)
MUTE_MASK = 0x45F                              # d-pad 0x0F + MENU/SET 0x10 + DISP 0x40 + AF/AE 0x400
HOLD_SCANS = 50                                # ~0.50 s at G95 100 Hz key-scan rate
FUNNEL_SITE, FUNNEL_ORIG, FUNNEL_CONT, SCREEN_CTX, EGL_WAIT_CLIENT = (
    V2.FUNNEL_SITE, V2.FUNNEL_ORIG, V2.FUNNEL_CONT, V2.SCREEN_CTX, V2.EGL_WAIT_CLIENT)
LIVE_HOOK, LIVE_ORIG, LIVE_STALE = V2.LIVE_HOOK, V2.LIVE_ORIG, V2.LIVE_STALE
STILL_HOOK, STILL_ORIG, STILL_STALE, LUT_ORIG_RT = (
    V2.STILL_HOOK, V2.STILL_ORIG, V2.STILL_STALE, V2.LUT_ORIG_RT)
UI_HOOK, UI_ORIG, UI_STALE = V2.UI_HOOK, V2.UI_ORIG, V2.UI_STALE
EVENT_HOOK, EVENT_ORIG, EVENT_STALE = V2.EVENT_HOOK, V2.EVENT_ORIG, V2.EVENT_STALE
ENC_4K_LINKS, ENC_4K_RTS = V2.ENC_4K_LINKS, V2.ENC_4K_RTS
REC_LIMIT_SITE, REC_LIMIT_ORIG, REC_LIMIT_PATCH = (
    V2.REC_LIMIT_SITE, V2.REC_LIMIT_ORIG, V2.REC_LIMIT_PATCH)
FS_PARSE, FS_OPEN, FS_READ, FS_WRITE, FS_CLOSE, FS_FLUSH, DCACHE_CLEAN = (
    V2.FS_PARSE, V2.FS_OPEN, V2.FS_READ, V2.FS_WRITE, V2.FS_CLOSE, V2.FS_FLUSH, V2.DCACHE_CLEAN)
LOWBUF, GUARD_VA, STATE_VA = V2.LOWBUF, V2.GUARD_VA, V2.STATE_VA
STATE_MAGIC = 0x4E4F5637                       # 'NOV7' (clean init for v3.3)
CFG_MAGIC, CFG_XOR = V2.CFG_MAGIC, V2.CFG_XOR
STATE_BYTES = 0xC0                             # 0x847C0D00..0x847C0DC0 < GUARD_VA (0x847C0E00)

# New v3.3 state fields (zero-initialized by installer because STATE_BYTES=0xC0)
S_TRIG = 0xB0                                  # 0=MENU(0x10), 1=DISP(0x40), 2=AF/AE(0x400)
S_HOLD = 0xB4                                  # consecutive hold scan counter
S_REPLAY = 0xB8                                # short-press replay countdown (6..0)
S_REPLAY_KEY = 0xBC                            # key bitmask being replayed

# ---- Reuse exact v3.1 binary layout & calibrated 864x480 viewport ----
INST_OFF, INST_MAX = V31.INST_OFF, V31.INST_MAX
FS_WRITE_OFF, FS_WRITE_MAX = V31.FS_WRITE_OFF, V31.FS_WRITE_MAX
CFG_READ_OFF, CFG_READ_MAX = V31.CFG_READ_OFF, V31.CFG_READ_MAX
SYNC_OFF, SYNC_MAX = V31.SYNC_OFF, V31.SYNC_MAX
HELPER_OFF, HELPER_MAX = V31.HELPER_OFF, V31.HELPER_MAX
PATHS_OFF, PATHS_MAX = V31.PATHS_OFF, V31.PATHS_MAX
TRAMP_OFF, TRAMP_MAX = V31.TRAMP_OFF, V31.TRAMP_MAX
SWAP_OFF, SWAP_MAX = V31.SWAP_OFF, V31.SWAP_MAX
TEXT_OFF, TEXT_MAX = V31.TEXT_OFF, V31.TEXT_MAX
TOGGLE_OFF, TOGGLE_MAX = V31.TOGGLE_OFF, V31.TOGGLE_MAX
DRAW_OFF, DRAW_MAX = V31.DRAW_OFF, V31.DRAW_MAX
REDRAW_OFF, REDRAW_MAX = V31.REDRAW_OFF, V31.REDRAW_MAX
ERASE_OFF, ERASE_MAX = V31.ERASE_OFF, V31.ERASE_MAX
VID_APPLY_OFF, VID_APPLY_MAX = V31.VID_APPLY_OFF, V31.VID_APPLY_MAX
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = V31.LIVE_TRAMP_OFF, V31.LIVE_TRAMP_MAX
STILL_TRAMP_OFF, STILL_TRAMP_MAX = V31.STILL_TRAMP_OFF, V31.STILL_TRAMP_MAX
LUT_STUB_OFF, LUT_STUB_MAX = V31.LUT_STUB_OFF, V31.LUT_STUB_MAX
KEY_STUB_OFF, KEY_STUB_MAX = V31.KEY_STUB_OFF, V31.KEY_STUB_MAX
WIDTH_OFF, WIDTH_MAX = V31.WIDTH_OFF, V31.WIDTH_MAX
DATA_OFF, DATA_MAX = V31.DATA_OFF, V31.DATA_MAX
FONT_OFF, FONT_MAX = V31.FONT_OFF, V31.FONT_MAX
ID_LUT_OFF, TABLE_BYTES, FILM_COUNT, FILMS_OFF, PLUGIN_SIZE = (
    V31.ID_LUT_OFF, V31.TABLE_BYTES, V31.FILM_COUNT, V31.FILMS_OFF, V31.PLUGIN_SIZE)
WORK_LUT_VA, STOCK_BUF_VA, SECTION_BYTES = V31.WORK_LUT_VA, V31.STOCK_BUF_VA, V31.SECTION_BYTES

INST_VA, FS_WRITE_VA, CFG_READ_VA, SYNC_VA = V31.INST_VA, V31.FS_WRITE_VA, V31.CFG_READ_VA, V31.SYNC_VA
HELPER_VA, PATH_LOG_VA, PATH_CFG_VA = V31.HELPER_VA, V31.PATH_LOG_VA, V31.PATH_CFG_VA
TRAMP_VA, SWAP_VA, TEXT_VA, TOGGLE_VA = V31.TRAMP_VA, V31.SWAP_VA, V31.TEXT_VA, V31.TOGGLE_VA
DRAW_VA, REDRAW_VA, ERASE_VA, VID_APPLY_VA = V31.DRAW_VA, V31.REDRAW_VA, V31.ERASE_VA, V31.VID_APPLY_VA
LIVE_TRAMP_VA, STILL_TRAMP_VA, LUT_STUB_VA, KEY_STUB_VA = (
    V31.LIVE_TRAMP_VA, V31.STILL_TRAMP_VA, V31.LUT_STUB_VA, V31.KEY_STUB_VA)
WIDTH_VA, DATA_VA, FONT_VA, ID_LUT_VA, FILMS_VA = (
    V31.WIDTH_VA, V31.DATA_VA, V31.FONT_VA, V31.ID_LUT_VA, V31.FILMS_VA)

VIEW_W, VIEW_H, PANEL_STRIDE, ERASE_BYTES = V31.VIEW_W, V31.VIEW_H, V31.PANEL_STRIDE, V31.ERASE_BYTES
FTR_TXT_Y = V31.FTR_TXT_Y


def build_v33_strings_and_font() -> tuple[bytes, bytes, bytes, dict[str, int], int]:
    raw_strings = {
        "hdr0": "G95 NOVA 主菜单",
        "hdr1": "胶片与色彩",
        "hdr2": "视频性能解锁",
        "hdr3": "构图与叠加层",
        "hdr4": "曝光与对焦",
        "hdr5": "工具与系统",
        "hdr6": "选择胶片",
        "ftr_home": "上下 选择   右/SET 进入   左 关闭菜单",
        "ftr_sub":  "上下 选行   右/SET 调节   左 返回上级",
        "ftr_pick": "上下 切换   右/SET +6页   左 返回上级",
        "h0": "胶片与色彩",
        "h1": "视频性能解锁",
        "h2": "构图与叠加层",
        "h3": "曝光与对焦",
        "h4": "工具与系统",
        "h5": "关闭菜单",
        "f0": "胶片开关",
        "f1": "选择胶片",
        "f2": "胶片强度",
        "f3": "对比度",
        "f4": "色彩模式",
        "f5": "< 返回主菜单",
        "v0": "4K 码率",
        "v1": "无限录制时长",
        "v2": "Open Gate 4:3",
        "v3": "隐藏画质",
        "v4": "同步扫描",
        "v5": "< 返回主菜单",
        "o0": "画幅参考线",
        "o1": "安全框",
        "o2": "录制红框",
        "o3": "夜间红屏",
        "o4": "< 返回主菜单",
        "e0": "M档曝光补偿",
        "e1": "最低快门限制",
        "e2": "ISO 上下限",
        "e3": "对焦点放大",
        "e4": "< 返回主菜单",
        # Page 5: Tools (6 rows — includes user-selectable long-press trigger key!)
        "t0": "呼出快捷键",
        "t1": "自动记忆配置",
        "t2": "恢复原厂默认",
        "t3": "快门次数",
        "t4": "关于本机",
        "t5": "< 返回主菜单",
        "tr0": "长按 MENU",
        "tr1": "长按 DISP.",
        "tr2": "长按 AF/AE",
        "st_hdr": "实时状态",
        "st_lut": "胶片模拟",
        "st_str": "强度 / 对比",
        "st_4k":  "4K 码率",
        "st_lim": "录制时限",
        "st_on":  "已开启",
        "st_off": "已关闭",
        "soon":   "待开发",
        "auto_ok": "已开启",
        "rst_go": "按右/SET重置",
        "about_v": "G95 V1.2",
        "chev": ">",
        "m0": "自动", "m1": "全通道", "m2": "仅色度",
        "c0": "-2", "c1": "-1", "c2": "0", "c3": "+1", "c4": "+2",
        "r0": "原厂 100M", "r1": "125 Mbps", "r2": "150 Mbps", "r3": "200 Mbps",
        "lim0": "原厂 29:59", "lim1": "无限制",
    }
    for k in range(11):
        raw_strings[f"str_{k}"] = f"{k * 10}%"
    for i, (name, _, _) in enumerate(ZH.FILMS_ZH):
        raw_strings[f"film_{i}"] = name
    for i in range(6):
        raw_strings[f"cnt6_{i}"] = f"{i + 1} / 6"
    for i in range(5):
        raw_strings[f"cnt5_{i}"] = f"{i + 1} / 5"
    for i in range(24):
        raw_strings[f"cnt24_{i}"] = f"{i + 1:02d} / 24"

    seen: dict[str, int] = {}
    chars: list[str] = []
    for text in raw_strings.values():
        for ch in text:
            if ch not in seen:
                seen[ch] = len(chars) + 1
                chars.append(ch)

    widths, font_bytes = V3.render_yahei_24_aa(chars)

    buf = bytearray()
    sym: dict[str, int] = {}
    for k, text in raw_strings.items():
        sym[k] = DATA_VA + len(buf)
        buf.extend(bytes(seen[ch] for ch in text) + b"\x00")
    while len(buf) & 3:
        buf.append(0)

    for pname, bg, fg in (
        ("pal_white_bg",  V3.COL_BG,   V3.COL_WHITE),
        ("pal_white_sel", V3.COL_SEL,  V3.COL_WHITE),
        ("pal_white_crd", V3.COL_CARD, V3.COL_WHITE),
        ("pal_amber_bg",  V3.COL_BG,   V3.COL_AMBER),
        ("pal_amber_sel", V3.COL_SEL,  V3.COL_AMBER),
        ("pal_amber_crd", V3.COL_CARD, V3.COL_AMBER),
        ("pal_gray_bg",   V3.COL_BG,   0x8E8E96FF),
        ("pal_gray_sel",  V3.COL_SEL,  0xB0B0BAFF),
        ("pal_gray_crd",  V3.COL_CARD, 0x8E8E96FF),
    ):
        sym[pname] = DATA_VA + len(buf)
        buf.extend(V3._make_pal(bg, fg))

    def add_ptrs(name: str, keys: list[str]) -> None:
        sym[name] = DATA_VA + len(buf)
        for k in keys:
            buf.extend(struct.pack("<I", sym[k]))

    add_ptrs("hdr_ptrs", [f"hdr{i}" for i in range(7)])
    add_ptrs("home_ptrs", [f"h{i}" for i in range(6)])
    add_ptrs("film_row_ptrs", [f"f{i}" for i in range(6)])
    add_ptrs("vid_row_ptrs", [f"v{i}" for i in range(6)])
    add_ptrs("ovl_row_ptrs", [f"o{i}" for i in range(5)])
    add_ptrs("exp_row_ptrs", [f"e{i}" for i in range(5)])
    add_ptrs("tls_row_ptrs", [f"t{i}" for i in range(6)])
    add_ptrs("trig_ptrs", ["tr0", "tr1", "tr2"])
    add_ptrs("mode_ptrs", ["m0", "m1", "m2"])
    add_ptrs("con_ptrs", [f"c{i}" for i in range(5)])
    add_ptrs("rate_ptrs", [f"r{i}" for i in range(4)])
    add_ptrs("str_ptrs", [f"str_{k}" for k in range(11)])
    add_ptrs("film_ptrs", [f"film_{i}" for i in range(FILM_COUNT)])
    add_ptrs("cnt6_ptrs", [f"cnt6_{i}" for i in range(6)])
    add_ptrs("cnt5_ptrs", [f"cnt5_{i}" for i in range(5)])
    add_ptrs("cnt24_ptrs", [f"cnt24_{i}" for i in range(24)])

    sym["enc_4k_addrs"] = DATA_VA + len(buf)
    for rt in ENC_4K_RTS:
        buf.extend(struct.pack("<I", rt))

    sym["rate_vals"] = DATA_VA + len(buf)
    for tgt, mx in ((100_000_000, 96_000_000),
                    (125_000_000, 120_000_000),
                    (150_000_000, 144_000_000),
                    (200_000_000, 192_000_000)):
        buf.extend(struct.pack("<II", tgt, mx))

    sym["film_flags"] = DATA_VA + len(buf)
    for _, _, fl in ZH.FILMS_ZH:
        buf.append(fl)
    while len(buf) & 3:
        buf.append(0)

    assert len(buf) <= DATA_MAX, (len(buf), DATA_MAX)
    return widths, font_bytes, bytes(buf), sym, len(chars)


def build_draw_v33(sym: dict[str, int]) -> bytes:
    """864x480 modern Lumix Dark-Glass UI renderer (with 6-row Tools page showing 呼出快捷键)."""
    n = [0]

    def rect(x: int, y: int, w: int, h: int, col: int) -> list[str]:
        n[0] += 1
        k = n[0]
        return [
            *S.mm("r0", y), "mul r0, r10", *S.mm("r1", x * 4),
            "add r0, r0, r1", "add r5, r9, r0",
            *S.mm("r4", col), *S.mm("r7", h),
            f"rr{k}:", *S.mm("r6", w), "mov r0, r5",
            f"rc{k}:", "str r4, [r0], #4", "subs r6, #1", f"bne rc{k}",
            "add r5, r5, r10", "subs r7, #1", f"bne rr{k}",
        ]

    def band(lbl: str, w: int) -> list[str]:
        return [
            f"{lbl}:", *S.mm("r6", w), "mov r0, r5",
            f"{lbl}c:", "str r4, [r0], #4", "subs r6, #1", f"bne {lbl}c",
            "add r5, r5, r10", "subs r7, #1", f"bne {lbl}",
        ]

    def draw_str_at(x: int, y: int, str_sym: str, pal_sym: str) -> list[str]:
        return [
            *S.mm("r0", y), "mul r0, r10", *S.mm("r1", x * 4),
            "add r0, r0, r1", "add r0, r9, r0",
            "mov r1, r10", *S.mm("r2", sym[str_sym]), *S.mm("r3", sym[pal_sym]),
            f"bl #{TEXT_VA:#x}",
        ]

    src = ["push {r4-r11, lr}", "mov r9, r0", "mov r10, r1", *S.mm("r11", STATE_VA)]

    src += rect(0, 0, VIEW_W, VIEW_H, V3.COL_BG)
    src += rect(V31.HDR_ACC_X, V31.HDR_ACC_Y, V31.HDR_ACC_W, V31.HDR_ACC_H, V3.COL_AMBER)
    src += rect(24, V31.HDR_LINE_Y, 816, 1, V3.COL_LINE)
    src += rect(24, V31.FTR_LINE_Y, 816, 1, V3.COL_LINE)
    src += rect(V31.CNT_BOX_X, V31.CNT_BOX_Y, V31.CNT_BOX_W, V31.CNT_BOX_H, V3.COL_SEL)
    src += rect(V31.CARD_X, V31.CARD_Y, V31.CARD_W, V31.CARD_H, V3.COL_CARD)
    src += rect(V31.CARD_X, V31.CARD_Y, V31.CARD_W, 3, V3.COL_AMBER)
    src += rect(V31.SB_X, V31.SB_Y, V31.SB_W, V31.SB_H, V3.COL_SB_TRACK)

    # Scrollbar thumb (6-row pages: 0/1/2/5; 5-row pages: 3/4; 24-film picker: 6)
    src += [
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #6", "beq sb6",
        "cmp r0, #3", "beq sb_5r", "cmp r0, #4", "beq sb_5r",
        "ldr r0, [r11, #%d]" % V2.S_ROW, "movs r1, #57", "mul r0, r1", "movs r7, #62", "b sb_g",
        "sb_5r:", "ldr r0, [r11, #%d]" % V2.S_ROW, "movs r1, #69", "mul r0, r1", "movs r7, #71", "b sb_g",
        "sb6:", "ldr r0, [r11, #%d]" % V2.S_FILM, "movs r1, #12", "mul r0, r1", "movs r7, #71",
        "sb_g:",
        "adds r0, #%d" % V31.SB_Y, "mul r0, r10", *S.mm("r1", V31.SB_X * 4),
        "add r0, r0, r1", "add r5, r9, r0", *S.mm("r4", V3.COL_SB_THUMB),
    ]
    src += band("dr_sb", V31.SB_W)

    bl_count = [0]

    def call_text() -> str:
        bl_count[0] += 1
        return f"bl #{TEXT_VA:#x}"

    src += [
        "ldr r0, [r11, #%d]" % V2.S_PAGE, *S.mm("r2", sym["hdr_ptrs"]),
        "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        *S.mm("r0", V31.HDR_TXT_Y), "mul r0, r10", *S.mm("r1", V31.HDR_TXT_X * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_white_bg"]),
        call_text(),
        # Counter
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #6", "beq c24",
        "cmp r0, #3", "beq c5", "cmp r0, #4", "beq c5",
        "ldr r0, [r11, #%d]" % V2.S_ROW, *S.mm("r2", sym["cnt6_ptrs"]), "b cg",
        "c5:", "ldr r0, [r11, #%d]" % V2.S_ROW, *S.mm("r2", sym["cnt5_ptrs"]), "b cg",
        "c24:", "ldr r0, [r11, #%d]" % V2.S_FILM, *S.mm("r2", sym["cnt24_ptrs"]),
        "cg:", "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        *S.mm("r0", V31.CNT_TXT_Y), "mul r0, r10", *S.mm("r1", V31.CNT_TXT_X * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_amber_sel"]),
        call_text(),
        # Footer
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #0", "beq ft0", "cmp r0, #6", "beq ft6",
        *S.mm("r2", sym["ftr_sub"]), "b ftg",
        "ft0:", *S.mm("r2", sym["ftr_home"]), "b ftg",
        "ft6:", *S.mm("r2", sym["ftr_pick"]),
        "ftg:",
        *S.mm("r0", V31.FTR_TXT_Y), "mul r0, r10", *S.mm("r1", V31.FTR_TXT_X * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_gray_bg"]),
        call_text(),
    ]

    # Right Live-Status Panel
    for y, s_k, p_k in ((78,  "st_hdr", "pal_amber_crd"),
                        (116, "st_lut", "pal_gray_crd"),
                        (194, "st_str", "pal_gray_crd"),
                        (270, "st_4k",  "pal_gray_crd"),
                        (344, "st_lim", "pal_gray_crd")):
        bl_count[0] += 1
        src += draw_str_at(V31.CARD_TX, y, s_k, p_k)

    src += [
        "ldr r0, [r11, #%d]" % V2.S_LUT_ON, "cmp r0, #0", "bne rs_on",
        *S.mm("r2", sym["st_off"]), *S.mm("r3", sym["pal_gray_crd"]), "b rs_lgo",
        "rs_on:", *S.mm("r2", sym["st_on"]), *S.mm("r3", sym["pal_amber_crd"]),
        "rs_lgo:",
        *S.mm("r0", 116), "mul r0, r10", *S.mm("r1", (V31.CARD_TX + 126) * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", call_text(),
        "ldr r0, [r11, #%d]" % V2.S_FILM, *S.mm("r2", sym["film_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        *S.mm("r0", 150), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4), "add r0, r0, r1", "add r0, r9, r0",
        "mov r1, r10", *S.mm("r3", sym["pal_white_crd"]), call_text(),
        "ldr r0, [r11, #%d]" % V2.S_STRENGTH, *S.mm("r2", sym["str_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        *S.mm("r0", 226), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4), "add r0, r0, r1", "add r0, r9, r0",
        "mov r1, r10", *S.mm("r3", sym["pal_white_crd"]), call_text(),
        "ldr r0, [r11, #%d]" % V2.S_CONTRAST, *S.mm("r2", sym["con_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        *S.mm("r0", 226), "mul r0, r10", *S.mm("r1", (V31.CARD_TX + 106) * 4), "add r0, r0, r1", "add r0, r9, r0",
        "mov r1, r10", *S.mm("r3", sym["pal_white_crd"]), call_text(),
        "ldr r0, [r11, #%d]" % V2.S_VID_RATE, *S.mm("r2", sym["rate_ptrs"]), "lsls r1, r0, #2", "ldr r2, [r2, r1]",
        "cmp r0, #0", "bne rs_4k_hi",
        *S.mm("r3", sym["pal_white_crd"]), "b rs_4k_go",
        "rs_4k_hi:", *S.mm("r3", sym["pal_amber_crd"]),
        "rs_4k_go:",
        *S.mm("r0", 302), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4), "add r0, r0, r1", "add r0, r9, r0",
        "mov r1, r10", call_text(),
        "ldr r0, [r11, #%d]" % V2.S_VID_UNLIM, "cmp r0, #0", "bne rs_lu",
        *S.mm("r2", sym["lim0"]), *S.mm("r3", sym["pal_white_crd"]), "b rs_lugo",
        "rs_lu:", *S.mm("r2", sym["lim1"]), *S.mm("r3", sym["pal_amber_crd"]),
        "rs_lugo:",
        *S.mm("r0", 374), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4), "add r0, r0, r1", "add r0, r9, r0",
        "mov r1, r10", call_text(),
    ]

    # Left Main List Rows
    src += [
        "movs r8, #0",
        "rlp:",
        "ldr r0, [r11, #%d]" % V2.S_PAGE, "cmp r0, #6", "beq sp6",
        "ldr r1, [r11, #%d]" % V2.S_ROW, "cmp r8, r1", "b spc",
        "sp6:", "ldr r0, [r11, #%d]" % V2.S_SCROLL, "add r0, r0, r8",
        "ldr r1, [r11, #%d]" % V2.S_FILM, "cmp r0, r1",
        "spc:",
        "bne row_un",
        "mov r0, r8", "movs r1, #%d" % V31.ROW_DY, "mul r0, r1", "adds r0, #%d" % V31.LIST_Y0, "mul r0, r10",
        *S.mm("r1", V31.LIST_X * 4), "add r0, r0, r1", "add r5, r9, r0",
        *S.mm("r4", V3.COL_SEL), *S.mm("r7", V31.ROW_H),
    ]
    src += band("d_sel", V31.LIST_W)
    src += [
        "mov r0, r8", "movs r1, #%d" % V31.ROW_DY, "mul r0, r1", "adds r0, #%d" % V31.LIST_Y0, "mul r0, r10",
        *S.mm("r1", V31.LIST_X * 4), "add r0, r0, r1", "add r5, r9, r0",
        *S.mm("r4", V3.COL_AMBER), *S.mm("r7", V31.ROW_H),
    ]
    src += band("d_acc", V31.ACC_W)
    src += [
        "b row_tx",
        "row_un:",
        "mov r0, r8", "movs r1, #%d" % V31.ROW_DY, "mul r0, r1", "adds r0, #%d" % (V31.LIST_Y0 + V31.ROW_H), "mul r0, r10",
        *S.mm("r1", V31.LIST_X * 4), "add r0, r0, r1", "add r5, r9, r0",
        *S.mm("r4", V3.COL_LINE), "movs r7, #1",
    ]
    src += band("d_hl", V31.LIST_W)

    src += [
        "row_tx:",
        "mov r0, r8", "movs r1, #%d" % V31.ROW_DY, "mul r0, r1",
        "adds r0, #%d" % (V31.LIST_Y0 + 14), "mul r0, r10", "mov r6, r0",
        "ldr r0, [r11, #%d]" % V2.S_PAGE, "cmp r0, #6", "beq tp6",
        "ldr r1, [r11, #%d]" % V2.S_ROW, "cmp r8, r1", "b tpc",
        "tp6:", "ldr r0, [r11, #%d]" % V2.S_SCROLL, "add r0, r0, r8",
        "ldr r1, [r11, #%d]" % V2.S_FILM, "cmp r0, r1",
        "tpc:", "bne p_bg",
        *S.mm("r3", sym["pal_white_sel"]), "b p_ok",
        "p_bg:", *S.mm("r3", sym["pal_white_bg"]),
        "p_ok:",
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #0", "beq s0", "cmp r0, #1", "beq s1",
        "cmp r0, #2", "beq s2", "cmp r0, #3", "beq s3",
        "cmp r0, #4", "beq s4", "cmp r0, #5", "beq s5",
        "ldr r0, [r11, #%d]" % V2.S_SCROLL, "add r0, r0, r8",
        *S.mm("r2", sym["film_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_lbl",
        "s0:", *S.mm("r2", sym["home_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]", "b dr_lbl",
        "s1:", *S.mm("r2", sym["film_row_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]", "b dr_lbl",
        "s2:", *S.mm("r2", sym["vid_row_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]", "b dr_lbl",
        "s3:", *S.mm("r2", sym["ovl_row_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]", "b dr_lbl",
        "s4:", *S.mm("r2", sym["exp_row_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]", "b dr_lbl",
        "s5:", *S.mm("r2", sym["tls_row_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]",
        "dr_lbl:",
        *S.mm("r1", V31.TXT_X * 4), "add r0, r6, r1", "add r0, r9, r0",
        "mov r1, r10", call_text(),
        # Right-side widgets
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #0", "beq w_home",
        "cmp r0, #1", "beq w_film",
        "cmp r0, #2", "beq w_vid",
        "cmp r0, #5", "beq w_tls",
        "cmp r0, #6", "beq nr",
        "cmp r8, #4", "beq nr",
        *S.mm("r2", sym["soon"]), "b dr_val_gray",
        "w_home:",
        "cmp r8, #5", "beq nr",
        *S.mm("r2", sym["chev"]),
        *S.mm("r1", V31.CHEV_X * 4), "add r0, r6, r1", "add r0, r9, r0",
        "mov r1, r10", *S.mm("r3", sym["pal_gray_bg"]), call_text(), "b nr",
        "w_film:",
        "cmp r8, #0", "beq wf_tog", "cmp r8, #1", "beq wf_f",
        "cmp r8, #2", "beq wf_s", "cmp r8, #3", "beq wf_c", "cmp r8, #5", "beq nr",
        "ldr r0, [r11, #%d]" % V2.S_FMODE, *S.mm("r2", sym["mode_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "wf_tog:", "ldr r2, [r11, #%d]" % V2.S_LUT_ON, "b dr_tog",
        "wf_f:", "ldr r0, [r11, #%d]" % V2.S_FILM, *S.mm("r2", sym["film_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "wf_s:", "ldr r0, [r11, #%d]" % V2.S_STRENGTH, *S.mm("r2", sym["str_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "wf_c:", "ldr r0, [r11, #%d]" % V2.S_CONTRAST, *S.mm("r2", sym["con_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "w_vid:",
        "cmp r8, #0", "beq wv_r", "cmp r8, #1", "beq wv_tog", "cmp r8, #5", "beq nr",
        *S.mm("r2", sym["soon"]), "b dr_val_gray",
        "wv_r:", "ldr r0, [r11, #%d]" % V2.S_VID_RATE, *S.mm("r2", sym["rate_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "wv_tog:", "ldr r2, [r11, #%d]" % V2.S_VID_UNLIM, "b dr_tog",
        # PAGE 5: Tools (6 rows: 0=呼出快捷键, 1=自动记忆, 2=重置, 3=快门次数, 4=关于, 5=返回)
        "w_tls:",
        "cmp r8, #0", "beq wt0", "cmp r8, #1", "beq wt1", "cmp r8, #2", "beq wt2",
        "cmp r8, #4", "beq wt4", "cmp r8, #5", "beq nr",
        *S.mm("r2", sym["soon"]), "b dr_val_gray",
        "wt0:", "ldr r0, [r11, #%d]" % S_TRIG, *S.mm("r2", sym["trig_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "wt1:", *S.mm("r2", sym["auto_ok"]), "b dr_val_amb",
        "wt2:", *S.mm("r2", sym["rst_go"]), "b dr_val_amb",
        "wt4:", *S.mm("r2", sym["about_v"]), "b dr_val_gray",
        "dr_tog:",
        "mov r0, r8", "movs r1, #%d" % V31.ROW_DY, "mul r0, r1",
        "adds r0, #%d" % (V31.LIST_Y0 + V31.TOG_Y_OFF), "mul r0, r10",
        *S.mm("r1", V31.TOG_X * 4), "add r0, r0, r1", "add r0, r9, r0",
        "mov r1, r10", f"bl #{TOGGLE_VA:#x}", "b nr",
        "dr_val_amb:",
        "ldr r1, [r11, #%d]" % V2.S_ROW, "cmp r8, r1", "bne dva_bg",
        *S.mm("r3", sym["pal_amber_sel"]), "b dva_go",
        "dva_bg:", *S.mm("r3", sym["pal_amber_bg"]),
        "dva_go:",
        *S.mm("r1", V31.VAL_X * 4), "add r0, r6, r1", "add r0, r9, r0",
        "mov r1, r10", call_text(), "b nr",
        "dr_val_gray:",
        "ldr r1, [r11, #%d]" % V2.S_ROW, "cmp r8, r1", "bne dvg_bg",
        *S.mm("r3", sym["pal_gray_sel"]), "b dvg_go",
        "dvg_bg:", *S.mm("r3", sym["pal_gray_bg"]),
        "dvg_go:",
        *S.mm("r1", V31.VAL_X * 4), "add r0, r6, r1", "add r0, r9, r0",
        "mov r1, r10", call_text(),
        "nr:",
        "adds r8, #1",
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #3", "beq lim5", "cmp r0, #4", "beq lim5",
        "cmp r8, #6", "blt rlp", "b dr_done",
        "lim5:", "cmp r8, #5", "blt rlp",
        "dr_done:", "pop {r4-r11, pc}",
    ]
    targets = [TEXT_VA] * (bl_count[0] - 2) + [TOGGLE_VA, TEXT_VA, TEXT_VA]
    return S.fix_external_bls(S.assemble(src, DRAW_VA, "draw_v33"), DRAW_VA, targets)


def build_key_stub_v33() -> bytes:
    """NOVA-style non-destructive Long-Press Trigger + Native Panasonic Controls.
       - Closed: Hold trigger key (MENU / DISP / AF-AE) >= 50 scans (~0.50s) -> open NOVA!
                 Short press (< 50 scans) -> replay clean press/hold/release to stock!
       - Open:   Up/Down select; Right or MENU/SET enter/toggle/cycle; Left ALWAYS back.
    """
    src = [
        "push {r0-r7, lr}",
        f"bl #{KEY_TARGET:#x}",
        *S.mm("r3", STATE_VA),
        "ldr r0, [r3, #%d]" % V2.S_MAGIC, *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "bne ks_done",
        "ldr r0, [r3, #%d]" % V2.S_SCANS, "adds r0, #1", "str r0, [r3, #%d]" % V2.S_SCANS,
        *S.mm("r4", KEY_STATE),
        "ldr r0, [r4, #0x00]", "ldr r5, [r4, #0x04]",
        "ldr r1, [r3, #%d]" % V2.S_FLAGS,
        # Hardware switch / power-off monitor ([ks+0x30])
        "tst r1, #1", "beq chk_pb_close",
        "ldr r2, [r4, #0x30]", "ldr r6, [r3, #%d]" % V2.S_SW30, "cmp r2, r6", "beq chk_pb_close",
        "bic r1, r1, #5", "str r1, [r3, #%d]" % V2.S_FLAGS,
        *S.mm("r6", GUARD_VA), "movs r2, #0", "str r2, [r6]",
        f"bl #{ERASE_VA:#x}", "b ks_done",
        # Playback closes menu if currently open
        "chk_pb_close:",
        "tst r5, #0x200", "beq chk_open",
        "tst r1, #1", "beq chk_open",
        "bic r1, r1, #5", "str r1, [r3, #%d]" % V2.S_FLAGS,
        *S.mm("r6", GUARD_VA), "movs r2, #0", "str r2, [r6]",
        f"bl #{ERASE_VA:#x}", "b ks_done",
        # ---- OPEN vs CLOSED ----
        "chk_open:",
        "tst r1, #1", "bne is_open",
        # ==== CLOSED: wait_release guard first ====
        "tst r1, #4", "beq cl_trig",
        *S.mm("r2", MUTE_MASK), "tst r0, r2", "bne do_mt",
        "bic r1, r1, #4", "str r1, [r3, #%d]" % V2.S_FLAGS,
        # ==== CLOSED: Resolve current trigger key ck into r7 ====
        "cl_trig:",
        "ldr r2, [r3, #%d]" % S_TRIG,
        "cmp r2, #1", "beq tr_disp", "cmp r2, #2", "beq tr_afae",
        "movs r7, #0x10", "b tr_ok",                   # 0: MENU (0x10)
        "tr_disp:", "movs r7, #0x40", "b tr_ok",       # 1: DISP. (0x40)
        "tr_afae:", *S.mm("r7", 0x400),                # 2: AF/AE (0x400)
        "tr_ok:",
        "tst r0, r7", "beq tr_rel",
        # Trigger key is currently HELD: hide ck from stock while measuring hold!
        "mrs r6, cpsr", "cpsid i",
        "ldr r2, [r4, #0x00]", "bic r2, r2, r7", "str r2, [r4, #0x00]",
        "ldr r2, [r4, #0x04]", "bic r2, r2, r7", "str r2, [r4, #0x04]",
        "ldr r2, [r4, #0x08]", "bic r2, r2, r7", "str r2, [r4, #0x08]",
        "ldr r2, [r4, #0x0c]", "bic r2, r2, r7", "str r2, [r4, #0x0c]",
        "msr cpsr_c, r6",
        "tst r1, #0x10", "bne cl_replay",              # combo_fired already -> wait for release
        "ldr r2, [r3, #%d]" % S_HOLD, "adds r2, #1", "str r2, [r3, #%d]" % S_HOLD,
        "cmp r2, #%d" % HOLD_SCANS, "blt cl_replay",
        # Hold reached 0.50 s -> OPEN NOVA cleanly!
        "movs r2, #0", "str r2, [r3, #%d]" % S_HOLD,
        "str r2, [r3, #%d]" % S_REPLAY,
        "orr r1, r1, #0x11", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "ldr r2, [r4, #0x30]", "str r2, [r3, #%d]" % V2.S_SW30,
        "ldr r2, [r3, #%d]" % V2.S_OPEN, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_OPEN,
        f"bl #{REDRAW_VA:#x}", "b do_mt",
        # Trigger key is RELEASED
        "tr_rel:",
        "tst r1, #0x10", "beq tr_chk_short",
        # Clear combo_fired and eat orphan release edge
        "bic r1, r1, #0x10", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "movs r2, #0", "str r2, [r3, #%d]" % S_HOLD,
        "mrs r6, cpsr", "cpsid i",
        "ldr r2, [r4, #0x0c]", "bic r2, r2, r7", "str r2, [r4, #0x0c]",
        "msr cpsr_c, r6",
        "b cl_replay",
        "tr_chk_short:",
        "ldr r2, [r3, #%d]" % S_HOLD, "cmp r2, #0", "beq cl_replay",
        # SHORT PRESS! Start 6-scan clean press/hold/release replay to stock!
        "movs r2, #0", "str r2, [r3, #%d]" % S_HOLD,
        "movs r2, #6", "str r2, [r3, #%d]" % S_REPLAY,
        "str r7, [r3, #%d]" % S_REPLAY_KEY,
        "mrs r6, cpsr", "cpsid i",
        "ldr r2, [r4, #0x0c]", "bic r2, r2, r7", "str r2, [r4, #0x0c]",
        "msr cpsr_c, r6",
        # Short-press replay injector (runs on scans 6 -> 1)
        "cl_replay:",
        "ldr r2, [r3, #%d]" % S_REPLAY, "cmp r2, #0", "beq ks_done",
        "ldr r7, [r3, #%d]" % S_REPLAY_KEY,
        "subs r6, r2, #1", "str r6, [r3, #%d]" % S_REPLAY,
        "mrs r6, cpsr", "cpsid i",
        "cmp r2, #6", "beq rep_press",
        "cmp r2, #1", "beq rep_rel",
        # Scans 5..2: held
        "ldr r1, [r4, #0x00]", "orr r1, r1, r7", "str r1, [r4, #0x00]",
        "b rep_end",
        "rep_press:",
        "ldr r1, [r4, #0x00]", "orr r1, r1, r7", "str r1, [r4, #0x00]",
        "ldr r1, [r4, #0x04]", "orr r1, r1, r7", "str r1, [r4, #0x04]",
        "b rep_end",
        "rep_rel:",
        "ldr r1, [r4, #0x0c]", "orr r1, r1, r7", "str r1, [r4, #0x0c]",
        "rep_end:",
        "msr cpsr_c, r6", "b ks_done",

        # ==== OPEN: Native Panasonic Controls ====
        "is_open:",
        "movs r2, #0", "str r2, [r3, #%d]" % S_HOLD, "str r2, [r3, #%d]" % S_REPLAY,
        "ldr r1, [r3, #%d]" % V2.S_PAGE,
        "cmp r1, #0", "beq k_home",
        "cmp r1, #1", "beq k_film",
        "cmp r1, #2", "beq k_vid",
        "cmp r1, #5", "beq k_tls",
        "cmp r1, #6", "beq k_pick",
        # Pages 3 & 4 (5 rows): Left ALWAYS -> HOME; Right/SET on row 4 -> HOME
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x12", "beq move_5",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "cmp r2, #4", "beq go_home", "b do_mt",
        # ---- HOME (6 rows): Left closes, Right/SET enters ----
        "k_home:",
        "tst r5, #0xc", "bne move_6",
        "tst r5, #0x1", "bne do_close",
        "tst r5, #0x12", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "cmp r2, #5", "beq do_close",
        "adds r2, #1", "str r2, [r3, #%d]" % V2.S_PAGE,
        "movs r2, #0", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        # ---- Shared 6-row & 5-row Up/Down movers ----
        "move_6:",
        "tst r5, #0x4", "beq m6_dn",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "subs r2, #1", "bge m6_ok", "movs r2, #5",
        "m6_ok:", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "m6_dn:",
        "tst r5, #0x8", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "adds r2, #1", "cmp r2, #6", "blo m6_ok", "movs r2, #0", "b m6_ok",
        "move_5:",
        "tst r5, #0x4", "beq m5_dn",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "subs r2, #1", "bge m5_ok", "movs r2, #4",
        "m5_ok:", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "m5_dn:",
        "tst r5, #0x8", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "adds r2, #1", "cmp r2, #5", "blo m5_ok", "movs r2, #0", "b m5_ok",
        # ---- PAGE 1: FILM (6 rows) ----
        "k_film:",
        "tst r5, #0xc", "bne move_6",
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x12", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #0", "beq f_lut", "cmp r2, #1", "beq f_film",
        "cmp r2, #2", "beq f_str", "cmp r2, #3", "beq f_con",
        "cmp r2, #5", "beq go_home",
        "ldr r2, [r3, #%d]" % V2.S_FMODE,
        "adds r2, #1", "cmp r2, #3", "blo fm_ok", "movs r2, #0",
        "fm_ok:", "str r2, [r3, #%d]" % V2.S_FMODE, "b dirty_lut",
        "f_lut:",
        "ldr r2, [r3, #%d]" % V2.S_LUT_ON, "eor r2, r2, #1", "str r2, [r3, #%d]" % V2.S_LUT_ON, "b dirty_lut",
        "f_film:",
        "movs r2, #6", "str r2, [r3, #%d]" % V2.S_PAGE, "b sync_sc",
        "f_str:",
        "ldr r2, [r3, #%d]" % V2.S_STRENGTH,
        "subs r2, #1", "cmp r2, #1", "bge fs_ok", "movs r2, #10",
        "fs_ok:", "str r2, [r3, #%d]" % V2.S_STRENGTH, "b dirty_lut",
        "f_con:",
        "ldr r2, [r3, #%d]" % V2.S_CONTRAST,
        "adds r2, #1", "cmp r2, #5", "blo fc_ok", "movs r2, #0",
        "fc_ok:", "str r2, [r3, #%d]" % V2.S_CONTRAST, "b dirty_lut",
        # ---- PAGE 2: VIDEO (6 rows) ----
        "k_vid:",
        "tst r5, #0xc", "bne move_6",
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x12", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #0", "beq v_rate", "cmp r2, #1", "beq v_lim",
        "cmp r2, #5", "beq go_home", "b do_mt",
        "v_rate:",
        "ldr r2, [r3, #%d]" % V2.S_VID_RATE,
        "adds r2, #1", "cmp r2, #4", "blo vr_ok2", "movs r2, #0",
        "vr_ok2:", "str r2, [r3, #%d]" % V2.S_VID_RATE, "b apply_vid",
        "v_lim:",
        "ldr r2, [r3, #%d]" % V2.S_VID_UNLIM, "eor r2, r2, #1", "str r2, [r3, #%d]" % V2.S_VID_UNLIM,
        "apply_vid:",
        f"bl #{VID_APPLY_VA:#x}",
        "ldr r1, [r3, #%d]" % V2.S_FLAGS, "orr r1, r1, #8", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "b do_rd",
        # ---- PAGE 5: TOOLS (6 rows: 0=呼出快捷键, 2=重置, 5=返回) ----
        "k_tls:",
        "tst r5, #0xc", "bne move_6",
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x12", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #0", "beq t_trig",
        "cmp r2, #5", "beq go_home",
        "cmp r2, #2", "bne do_mt",
        "movs r2, #0",
        "str r2, [r3, #%d]" % V2.S_LUT_ON, "str r2, [r3, #%d]" % V2.S_FILM,
        "str r2, [r3, #%d]" % V2.S_FMODE, "str r2, [r3, #%d]" % V2.S_VID_RATE,
        "str r2, [r3, #%d]" % V2.S_VID_UNLIM, "str r2, [r3, #%d]" % S_TRIG,
        "movs r2, #10", "str r2, [r3, #%d]" % V2.S_STRENGTH,
        "movs r2, #2", "str r2, [r3, #%d]" % V2.S_CONTRAST,
        f"bl #{VID_APPLY_VA:#x}", "b dirty_lut",
        "t_trig:",
        "ldr r2, [r3, #%d]" % S_TRIG, "adds r2, #1", "cmp r2, #3", "blo tt_ok", "movs r2, #0",
        "tt_ok:", "str r2, [r3, #%d]" % S_TRIG, "b do_rd",
        # ---- PAGE 6: 24-FILM PICKER ----
        "k_pick:",
        "tst r5, #0x1", "beq kp_up",
        "movs r2, #1", "str r2, [r3, #%d]" % V2.S_PAGE,
        "str r2, [r3, #%d]" % V2.S_ROW,
        "b do_rd",
        "kp_up:",
        "tst r5, #0x4", "beq kp_dn",
        "ldr r2, [r3, #%d]" % V2.S_FILM, "subs r2, #1", "bge kp_set", "movs r2, #23", "b kp_set",
        "kp_dn:",
        "tst r5, #0x8", "beq kp_pg",
        "ldr r2, [r3, #%d]" % V2.S_FILM, "adds r2, #1", "cmp r2, #24", "blo kp_set", "movs r2, #0", "b kp_set",
        "kp_pg:",
        "tst r5, #0x12", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_FILM, "adds r2, #6", "cmp r2, #24", "blo kp_set", "subs r2, #24",
        "kp_set:",
        "str r2, [r3, #%d]" % V2.S_FILM,
        "movs r2, #1", "str r2, [r3, #%d]" % V2.S_LUT_ON,
        "sync_sc:",
        "ldr r2, [r3, #%d]" % V2.S_FILM, "ldr r1, [r3, #%d]" % V2.S_SCROLL,
        "cmp r2, r1", "bge sc_h", "mov r1, r2", "b sc_s",
        "sc_h:", "adds r5, r1, #5", "cmp r2, r5", "ble sc_s", "subs r1, r2, #5",
        "sc_s:", "str r1, [r3, #%d]" % V2.S_SCROLL,
        "dirty_lut:",
        "ldr r2, [r3, #%d]" % V2.S_LUT_VER, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_LUT_VER,
        "ldr r1, [r3, #%d]" % V2.S_FLAGS, "orr r1, r1, #8", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "do_rd:", f"bl #{REDRAW_VA:#x}", "b do_mt",
        "go_home:",
        "movs r2, #0", "str r2, [r3, #%d]" % V2.S_PAGE, "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "do_close:",
        "ldr r1, [r3, #%d]" % V2.S_FLAGS, "bic r1, r1, #1", "orr r1, r1, #4", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "ldr r2, [r3, #%d]" % V2.S_CLOSE, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_CLOSE,
        *S.mm("r5", GUARD_VA), "movs r2, #0", "str r2, [r5]",
        f"bl #{ERASE_VA:#x}",
        # ---- MUTEKEY=2: IRQ-locked clear of 0x45F ----
        "do_mt:",
        "mrs r5, cpsr", "cpsid i", "movs r1, #4", *S.mm("r6", MUTE_MASK),
        "mt_lp:", "ldr r2, [r4]", "bic r2, r2, r6", "str r2, [r4], #4",
        "subs r1, #1", "bne mt_lp", "msr cpsr_c, r5",
        "ldr r2, [r3, #%d]" % V2.S_MUTED, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_MUTED,
        "ks_done:", "pop {r0-r7, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, KEY_STUB_VA, "nova v3.3 key stub"),
        KEY_STUB_VA,
        [KEY_TARGET, ERASE_VA, ERASE_VA, REDRAW_VA, VID_APPLY_VA, VID_APPLY_VA, REDRAW_VA, ERASE_VA])


def _sync_vas() -> None:
    V31._sync_vas()
    V2.STATE_MAGIC = STATE_MAGIC
    V2.STATE_BYTES = STATE_BYTES
    V31.STATE_MAGIC = STATE_MAGIC


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    _sync_vas()
    assert PLUGIN_LOAD + PLUGIN_SIZE <= WORK_LUT_VA
    assert WORK_LUT_VA + TABLE_BYTES <= STOCK_BUF_VA
    assert STOCK_BUF_VA + 2 * SECTION_BYTES <= 0x847F0000
    assert STATE_VA + STATE_BYTES <= GUARD_VA

    new_key = struct.unpack("<I", S.assemble([f"bl #{KEY_STUB_VA:#x}"], KEY_SITE, "k"))[0]
    new_fb = struct.unpack("<I", S.assemble([f"b.w #{TRAMP_VA:#x}"], FUNNEL_SITE, "f"))[0]
    new_live = struct.unpack("<I", S.assemble([f"bl #{LIVE_TRAMP_VA:#x}"], LIVE_HOOK, "l"))[0]
    new_still = struct.unpack("<I", S.assemble([f"b.w #{STILL_TRAMP_VA:#x}"], STILL_HOOK, "s"))[0]

    widths, font_bytes, data_sec, sym, n_glyphs = build_v33_strings_and_font()
    parts = [
        ("installer", V2.build_installer(new_key, new_fb, new_live, new_still), INST_OFF, INST_MAX),
        ("fs_write", V2.build_fs_write(), FS_WRITE_OFF, FS_WRITE_MAX),
        ("cfg_read", V2.build_cfg_read(), CFG_READ_OFF, CFG_READ_MAX),
        ("sync", V2.build_sync(), SYNC_OFF, SYNC_MAX),
        ("helper", V2.build_helper(), HELPER_OFF, HELPER_MAX),
        ("tramp", V2.build_tramp(), TRAMP_OFF, TRAMP_MAX),
        ("swap", V2.build_swap(), SWAP_OFF, SWAP_MAX),
        ("text_aa", V3.build_text_aa(), TEXT_OFF, TEXT_MAX),
        ("toggle", V31.build_toggle_pill_30(), TOGGLE_OFF, TOGGLE_MAX),
        ("draw_v33", build_draw_v33(sym), DRAW_OFF, DRAW_MAX),
        ("redraw", V31.build_redraw_v31(), REDRAW_OFF, REDRAW_MAX),
        ("erase", V31.build_erase_v31(), ERASE_OFF, ERASE_MAX),
        ("vid_apply", V2.build_vid_apply(sym), VID_APPLY_OFF, VID_APPLY_MAX),
        ("live_tramp", V2.build_lut_tramp(LIVE_TRAMP_VA, "lt"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V2.build_lut_tramp(STILL_TRAMP_VA, "st"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub", V2.build_lut_stub(sym), LUT_STUB_OFF, LUT_STUB_MAX),
        ("key_stub", build_key_stub_v33(), KEY_STUB_OFF, KEY_STUB_MAX),
        ("widths", widths, WIDTH_OFF, WIDTH_MAX),
        ("data", data_sec, DATA_OFF, DATA_MAX),
        ("font_aa", font_bytes, FONT_OFF, FONT_MAX),
    ]
    budget = {}
    blob = bytearray(PLUGIN_SIZE)
    for name, code, off, maxn in parts:
        assert len(code) <= maxn, (name, len(code), maxn)
        blob[off:off + len(code)] = code
        budget[name] = {"off": hex(off), "len": len(code), "max": maxn, "free": maxn - len(code)}

    blob[PATHS_OFF:PATHS_OFF + len(V1.PATH_LOG)] = V1.PATH_LOG
    blob[PATHS_OFF + 0x18:PATHS_OFF + 0x18 + len(V1.PATH_CFG)] = V1.PATH_CFG

    blob[ID_LUT_OFF:ID_LUT_OFF + TABLE_BYTES] = LSEL.pack_logical(COMP.identity())
    recs = LSEL.load_pack(V1.NOVALUTS)
    for i, (_, idx, _) in enumerate(ZH.FILMS_ZH):
        off = FILMS_OFF + i * TABLE_BYTES
        blob[off:off + TABLE_BYTES] = LSEL.pack_logical(recs[idx][2])

    struct.pack_into("<4sIIIIIII", blob, 0,
                     b"G95P", 0x00200001, PLUGIN_SIZE, 0x20, PLUGIN_LOAD, 0, 1, 1)
    crc = zlib.crc32(blob) & 0xFFFFFFFF
    struct.pack_into("<I", blob, 0x14, crc)

    with open(OUT, "wb") as f:
        f.write(blob)
    sha = hashlib.sha256(blob).hexdigest()

    rep = {
        "plugin": OUT, "size": PLUGIN_SIZE, "sha256": sha, "crc32": f"{crc:08x}",
        "viewport": [VIEW_W, VIEW_H], "mute_mask": hex(MUTE_MASK),
        "hold_scans": HOLD_SCANS, "glyph_count": n_glyphs,
        "hooks": {
            "key": {"site": hex(KEY_SITE), "orig": hex(KEY_ORIG), "new": hex(new_key), "stub": hex(KEY_STUB_VA)},
            "funnel": {"site": hex(FUNNEL_SITE), "orig": hex(FUNNEL_ORIG), "new": hex(new_fb), "tramp": hex(TRAMP_VA)},
            "live": {"site": hex(LIVE_HOOK), "orig": hex(LIVE_ORIG), "new": hex(new_live), "tramp": hex(LIVE_TRAMP_VA)},
            "still": {"site": hex(STILL_HOOK), "orig": hex(STILL_ORIG), "new": hex(new_still), "tramp": hex(STILL_TRAMP_VA)},
        },
        "budget": budget,
    }
    with open(REPORT, "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=2)
    print(f"BUILT NOVA v3.3 ZH (Long-Press + Native Controls): {OUT} ({PLUGIN_SIZE} B) glyphs={n_glyphs} sha256={sha}")


if __name__ == "__main__":
    main()
