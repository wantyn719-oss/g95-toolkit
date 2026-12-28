#!/usr/bin/env python3
"""G95 NOVA v3.1 — Pixel-Perfect 864x480 Modern Lumix Dark-Glass Chinese UI.

Hardware-calibrated from real G95 LCD photos & prior-art (gx9-nova-menu hookdraw.c):
  * The G95 LCD displays the 864x480 active viewport inside the 1024x768 (stride=4096) surface!
  * Balanced 2:1 3-zone layout inside 864x480 (24px margins, active X=24..840, Y=0..480):
      - Top header bar (Y=0..54) with visible top-right counter pill (01 / 24, 1 / 6, 1 / 5)
      - Left main list (X=24..544, W=520px, 6 rows * 59px = Y=64..411) — zero bottom clipping!
      - Slim 4px scrollbar (X=556, Y=64..411)
      - Right live-status card (X=576..840, W=264px, Y=64..411) — zero right-edge clipping!
      - Bottom key-hint footer (Y=426..480) — 100% visible on the G95 LCD!
  * Navigation fix:
      - Page 1 (胶片与色彩) & Page 2 (视频性能解锁) add explicit 6th row "< 返回主菜单"
        (Left or Right returns to HOME immediately).
      - Page 6 (选择胶片) displays 6 rows cleanly (scroll 0..18, Right = +6 page jump,
        Left = return to Page 1 with row=1 so a second Left goes straight to HOME).
      - Faster erase/redraw: only 480 scanlines (1.92 MiB instead of 3.0 MiB).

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

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v3_1_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "nova_v3_1_zh_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT

# ---- Verified firmware addresses ----
KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = (
    V2.KEY_SITE, V2.KEY_ORIG, V2.KEY_TARGET, V2.KEY_STATE)
MUTE_MASK = 0x40F                              # d-pad 0x0F + AF/AE 0x400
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
STATE_MAGIC = 0x4E4F5635                       # 'NOV5' (clean init for v3.1)
CFG_MAGIC, CFG_XOR, STATE_BYTES = V2.CFG_MAGIC, V2.CFG_XOR, V2.STATE_BYTES

# ---- Plugin binary layout (identical 115,396 B envelope <= 128 KiB) ----
INST_OFF, INST_MAX = 0x0020, 0x03E0
FS_WRITE_OFF, FS_WRITE_MAX = 0x0400, 0x00C0
CFG_READ_OFF, CFG_READ_MAX = 0x04C0, 0x00E0
SYNC_OFF, SYNC_MAX = 0x05A0, 0x0120
HELPER_OFF, HELPER_MAX = 0x06C0, 0x0020
PATHS_OFF, PATHS_MAX = 0x06E0, 0x0040
TRAMP_OFF, TRAMP_MAX = 0x0720, 0x0040
SWAP_OFF, SWAP_MAX = 0x0760, 0x0120
TEXT_OFF, TEXT_MAX = 0x0880, 0x0160
TOGGLE_OFF, TOGGLE_MAX = 0x09E0, 0x00C0
DRAW_OFF, DRAW_MAX = 0x0AA0, 0x0C60
REDRAW_OFF, REDRAW_MAX = 0x1700, 0x0120
ERASE_OFF, ERASE_MAX = 0x1820, 0x0100
VID_APPLY_OFF, VID_APPLY_MAX = 0x1920, 0x0180
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = 0x1AA0, 0x0030
STILL_TRAMP_OFF, STILL_TRAMP_MAX = 0x1AD0, 0x0030
LUT_STUB_OFF, LUT_STUB_MAX = 0x1B00, 0x0320
KEY_STUB_OFF, KEY_STUB_MAX = 0x1E20, 0x05E0
WIDTH_OFF, WIDTH_MAX = 0x2400, 0x0100
DATA_OFF, DATA_MAX = 0x2500, 0x0F00
FONT_OFF, FONT_MAX = 0x3400, 0x7200
ID_LUT_OFF = 0xA600
TABLE_BYTES = 2916
FILM_COUNT = 24
FILMS_OFF = ID_LUT_OFF + TABLE_BYTES
PLUGIN_SIZE = FILMS_OFF + FILM_COUNT * TABLE_BYTES  # 0x1C2C4 (115,396 B)

WORK_LUT_VA = PLUGIN_LOAD + 0x1C400
STOCK_BUF_VA = PLUGIN_LOAD + 0x1D000
SECTION_BYTES = 0xB78

# VAs
INST_VA = PLUGIN_LOAD + INST_OFF
FS_WRITE_VA = PLUGIN_LOAD + FS_WRITE_OFF
CFG_READ_VA = PLUGIN_LOAD + CFG_READ_OFF
SYNC_VA = PLUGIN_LOAD + SYNC_OFF
HELPER_VA = PLUGIN_LOAD + HELPER_OFF
PATH_LOG_VA = PLUGIN_LOAD + PATHS_OFF
PATH_CFG_VA = PLUGIN_LOAD + PATHS_OFF + 0x18
TRAMP_VA = PLUGIN_LOAD + TRAMP_OFF
SWAP_VA = PLUGIN_LOAD + SWAP_OFF
TEXT_VA = PLUGIN_LOAD + TEXT_OFF
TOGGLE_VA = PLUGIN_LOAD + TOGGLE_OFF
DRAW_VA = PLUGIN_LOAD + DRAW_OFF
REDRAW_VA = PLUGIN_LOAD + REDRAW_OFF
ERASE_VA = PLUGIN_LOAD + ERASE_OFF
VID_APPLY_VA = PLUGIN_LOAD + VID_APPLY_OFF
LIVE_TRAMP_VA = PLUGIN_LOAD + LIVE_TRAMP_OFF
STILL_TRAMP_VA = PLUGIN_LOAD + STILL_TRAMP_OFF
LUT_STUB_VA = PLUGIN_LOAD + LUT_STUB_OFF
KEY_STUB_VA = PLUGIN_LOAD + KEY_STUB_OFF
WIDTH_VA = PLUGIN_LOAD + WIDTH_OFF
DATA_VA = PLUGIN_LOAD + DATA_OFF
FONT_VA = PLUGIN_LOAD + FONT_OFF
ID_LUT_VA = PLUGIN_LOAD + ID_LUT_OFF
FILMS_VA = PLUGIN_LOAD + FILMS_OFF

# ---- Calibrated 864x480 G95 LCD Viewport (inside 1024x768, stride=4096) ----
VIEW_W, VIEW_H, PANEL_STRIDE = 864, 480, 4096
ERASE_BYTES = VIEW_H * PANEL_STRIDE            # 0x1E0000 (1.92 MiB — 1.6x faster!)

# Top header bar: Y = 0..54
HDR_ACC_X, HDR_ACC_Y, HDR_ACC_W, HDR_ACC_H = 24, 14, 5, 24
HDR_TXT_X, HDR_TXT_Y = 38, 14
CNT_BOX_X, CNT_BOX_Y, CNT_BOX_W, CNT_BOX_H = 736, 10, 104, 34
CNT_TXT_X, CNT_TXT_Y = 754, 15
HDR_LINE_Y = 54

# Left main list: X = 24..544 (W=520), Y = 64..411 (6 rows!)
LIST_X, LIST_Y0, LIST_W = 24, 64, 520
ROW_H, ROW_DY = 52, 59                         # 6 rows: Y = 64..411 (fits 480p cleanly!)
ACC_W = 4
TXT_X, VAL_X, CHEV_X = 44, 324, 514
TOG_X, TOG_Y_OFF = 468, 11                     # 60x30 modern pill toggle switch

# Slim 4px scrollbar: X = 556, Y = 64..411 (H=347)
SB_X, SB_Y, SB_W, SB_H = 556, 64, 4, 347

# Right live-status panel: X = 576..840 (W=264), Y = 64..411 (H=347)
CARD_X, CARD_Y, CARD_W, CARD_H = 576, 64, 264, 347
CARD_TX = 594

# Bottom footer bar: Y = 426..480 (100% visible!)
FTR_LINE_Y = 426
FTR_TXT_X, FTR_TXT_Y = 28, 442

# ---- Modern Lumix / NOVA Color Palette ----
COL_BG = V3.COL_BG
COL_CARD = V3.COL_CARD
COL_SEL = V3.COL_SEL
COL_LINE = V3.COL_LINE
COL_AMBER = V3.COL_AMBER
COL_TOG_OFF = V3.COL_TOG_OFF
COL_WHITE = V3.COL_WHITE
COL_SB_TRACK = V3.COL_SB_TRACK
COL_SB_THUMB = V3.COL_SB_THUMB


def build_v31_strings_and_font() -> tuple[bytes, bytes, bytes, dict[str, int], int]:
    raw_strings = {
        "hdr0": "G95 NOVA 主菜单",
        "hdr1": "胶片与色彩",
        "hdr2": "视频性能解锁",
        "hdr3": "构图与叠加层",
        "hdr4": "曝光与对焦",
        "hdr5": "工具与系统",
        "hdr6": "选择胶片",
        "ftr_home": "上下 选择   右 进入   左 / AF-AE 关闭",
        "ftr_sub":  "上下 选行   左右 调节   底行 返回   AF-AE 关闭",
        "ftr_pick": "上下 切换   右 +6翻页   左 返回上级   AF-AE 关闭",
        # Home rows (6)
        "h0": "胶片与色彩",
        "h1": "视频性能解锁",
        "h2": "构图与叠加层",
        "h3": "曝光与对焦",
        "h4": "工具与系统",
        "h5": "关闭菜单",
        # Page 1: Film & Color (6 rows — explicit Back!)
        "f0": "胶片开关",
        "f1": "选择胶片",
        "f2": "胶片强度",
        "f3": "对比度",
        "f4": "色彩模式",
        "f5": "< 返回主菜单",
        # Page 2: Video Unlock (6 rows — explicit Back!)
        "v0": "4K 码率",
        "v1": "无限录制时长",
        "v2": "Open Gate 4:3",
        "v3": "隐藏画质",
        "v4": "同步扫描",
        "v5": "< 返回主菜单",
        # Page 3: Overlays (5 rows)
        "o0": "画幅参考线",
        "o1": "安全框",
        "o2": "录制红框",
        "o3": "夜间红屏",
        "o4": "< 返回主菜单",
        # Page 4: Expo & Focus (5 rows)
        "e0": "M档曝光补偿",
        "e1": "最低快门限制",
        "e2": "ISO 上下限",
        "e3": "对焦点放大",
        "e4": "< 返回主菜单",
        # Page 5: Tools & Sys (5 rows)
        "t0": "自动记忆配置",
        "t1": "恢复原厂默认",
        "t2": "快门次数",
        "t3": "关于本机",
        "t4": "< 返回主菜单",
        # Right live-status panel labels
        "st_hdr": "实时状态",
        "st_lut": "胶片模拟",
        "st_str": "强度 / 对比",
        "st_4k":  "4K 码率",
        "st_lim": "录制时限",
        "st_on":  "已开启",
        "st_off": "已关闭",
        "soon":   "待开发",
        "auto_ok": "已开启",
        "rst_go": "按右键重置",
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
        ("pal_white_bg",  COL_BG,   COL_WHITE),
        ("pal_white_sel", COL_SEL,  COL_WHITE),
        ("pal_white_crd", COL_CARD, COL_WHITE),
        ("pal_amber_bg",  COL_BG,   COL_AMBER),
        ("pal_amber_sel", COL_SEL,  COL_AMBER),
        ("pal_amber_crd", COL_CARD, COL_AMBER),
        ("pal_gray_bg",   COL_BG,   0x8E8E96FF),
        ("pal_gray_sel",  COL_SEL,  0xB0B0BAFF),
        ("pal_gray_crd",  COL_CARD, 0x8E8E96FF),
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
    add_ptrs("tls_row_ptrs", [f"t{i}" for i in range(5)])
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


def build_toggle_pill_30() -> bytes:
    """Draw sleek 60x30 pill toggle switch: r0=dst (top-left), r1=stride, r2=on(0/1)."""
    src = [
        "push {r4-r8, lr}",
        "mov r5, r0", "mov r6, r1", "mov r8, r2",
        "cmp r8, #0", "bne tg_on",
        *S.mm("r4", COL_TOG_OFF), "b tg_tr",
        "tg_on:", *S.mm("r4", COL_AMBER),
        "tg_tr:",
        "mov r3, r5", "movs r7, #30",
        "tg_r:",
        "movs r2, #60", "mov r0, r3",
        "tg_c:", "str r4, [r0], #4", "subs r2, #1", "bne tg_c",
        "add r3, r3, r6", "subs r7, #1", "bne tg_r",
        # White 22x22 knob: left (x+4) if OFF, right (x+34) if ON
        "mov r3, r5", "lsls r0, r6, #2", "add r3, r3, r0",  # y + 4
        "cmp r8, #0", "bne kn_r",
        "adds r3, #16", "b kn_go",         # x + 4 px
        "kn_r:", "adds r3, #136",          # x + 34 px
        "kn_go:",
        *S.mm("r4", COL_WHITE), "movs r7, #22",
        "kn_row:", "movs r2, #22", "mov r0, r3",
        "kn_col:", "str r4, [r0], #4", "subs r2, #1", "bne kn_col",
        "add r3, r3, r6", "subs r7, #1", "bne kn_row",
        "pop {r4-r8, pc}",
    ]
    return S.assemble(src, TOGGLE_VA, "toggle_pill30")


def build_draw_v31(sym: dict[str, int]) -> bytes:
    """Pixel-perfect 864x480 3-zone modern Lumix Dark-Glass UI renderer."""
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

    # 1. Calibrated 864x480 matte dark background
    src += rect(0, 0, VIEW_W, VIEW_H, COL_BG)
    # Top amber accent pill, top & bottom 1px dividers, top-right counter pill
    src += rect(HDR_ACC_X, HDR_ACC_Y, HDR_ACC_W, HDR_ACC_H, COL_AMBER)
    src += rect(24, HDR_LINE_Y, 816, 1, COL_LINE)
    src += rect(24, FTR_LINE_Y, 816, 1, COL_LINE)
    src += rect(CNT_BOX_X, CNT_BOX_Y, CNT_BOX_W, CNT_BOX_H, COL_SEL)
    # Right live-status panel card + top amber accent strip
    src += rect(CARD_X, CARD_Y, CARD_W, CARD_H, COL_CARD)
    src += rect(CARD_X, CARD_Y, CARD_W, 3, COL_AMBER)
    # Slim 4px scrollbar track
    src += rect(SB_X, SB_Y, SB_W, SB_H, COL_SB_TRACK)

    # 2. Scrollbar thumb (6-row pages: 0/1/2; 5-row pages: 3/4/5; 24-film picker: 6)
    src += [
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #6", "beq sb6",
        "cmp r0, #2", "ble sb_6r",
        "ldr r0, [r11, #%d]" % V2.S_ROW, "movs r1, #69", "mul r0, r1", "movs r7, #71", "b sb_g",
        "sb_6r:", "ldr r0, [r11, #%d]" % V2.S_ROW, "movs r1, #57", "mul r0, r1", "movs r7, #62", "b sb_g",
        "sb6:", "ldr r0, [r11, #%d]" % V2.S_FILM, "movs r1, #12", "mul r0, r1", "movs r7, #71",
        "sb_g:",
        "adds r0, #%d" % SB_Y, "mul r0, r10", *S.mm("r1", SB_X * 4),
        "add r0, r0, r1", "add r5, r9, r0", *S.mm("r4", COL_SB_THUMB),
    ]
    src += band("dr_sb", SB_W)

    # 3. Header title + Top-right counter + Footer hints
    bl_count = [0]

    def call_text() -> str:
        bl_count[0] += 1
        return f"bl #{TEXT_VA:#x}"

    src += [
        "ldr r0, [r11, #%d]" % V2.S_PAGE, *S.mm("r2", sym["hdr_ptrs"]),
        "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        *S.mm("r0", HDR_TXT_Y), "mul r0, r10", *S.mm("r1", HDR_TXT_X * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_white_bg"]),
        call_text(),
        # Counter (6-row: pages 0/1/2; 24-row: page 6; 5-row: pages 3/4/5)
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #6", "beq c24",
        "cmp r0, #2", "ble c6",
        "ldr r0, [r11, #%d]" % V2.S_ROW, *S.mm("r2", sym["cnt5_ptrs"]), "b cg",
        "c6:", "ldr r0, [r11, #%d]" % V2.S_ROW, *S.mm("r2", sym["cnt6_ptrs"]), "b cg",
        "c24:", "ldr r0, [r11, #%d]" % V2.S_FILM, *S.mm("r2", sym["cnt24_ptrs"]),
        "cg:", "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        *S.mm("r0", CNT_TXT_Y), "mul r0, r10", *S.mm("r1", CNT_TXT_X * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_amber_sel"]),
        call_text(),
        # Footer
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #0", "beq ft0", "cmp r0, #6", "beq ft6",
        *S.mm("r2", sym["ftr_sub"]), "b ftg",
        "ft0:", *S.mm("r2", sym["ftr_home"]), "b ftg",
        "ft6:", *S.mm("r2", sym["ftr_pick"]),
        "ftg:",
        *S.mm("r0", FTR_TXT_Y), "mul r0, r10", *S.mm("r1", FTR_TXT_X * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_gray_bg"]),
        call_text(),
    ]

    # 4. Right Live-Status Panel (calibrated to X=576..840, Y=64..411 — zero clipping!)
    for y, s_k, p_k in ((78,  "st_hdr", "pal_amber_crd"),
                        (116, "st_lut", "pal_gray_crd"),
                        (194, "st_str", "pal_gray_crd"),
                        (270, "st_4k",  "pal_gray_crd"),
                        (344, "st_lim", "pal_gray_crd")):
        bl_count[0] += 1
        src += draw_str_at(CARD_TX, y, s_k, p_k)

    src += [
        # Film ON/OFF status badge next to "胶片模拟" (X=720, Y=116)
        "ldr r0, [r11, #%d]" % V2.S_LUT_ON, "cmp r0, #0", "bne rs_on",
        *S.mm("r2", sym["st_off"]), *S.mm("r3", sym["pal_gray_crd"]), "b rs_lgo",
        "rs_on:", *S.mm("r2", sym["st_on"]), *S.mm("r3", sym["pal_amber_crd"]),
        "rs_lgo:",
        *S.mm("r0", 116), "mul r0, r10", *S.mm("r1", (CARD_TX + 126) * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", call_text(),
        # Active film name (Y=150)
        "ldr r0, [r11, #%d]" % V2.S_FILM, *S.mm("r2", sym["film_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        *S.mm("r0", 150), "mul r0, r10", *S.mm("r1", CARD_TX * 4), "add r0, r0, r1", "add r0, r9, r0",
        "mov r1, r10", *S.mm("r3", sym["pal_white_crd"]), call_text(),
        # Strength (Y=226) & Contrast (X+106, Y=226)
        "ldr r0, [r11, #%d]" % V2.S_STRENGTH, *S.mm("r2", sym["str_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        *S.mm("r0", 226), "mul r0, r10", *S.mm("r1", CARD_TX * 4), "add r0, r0, r1", "add r0, r9, r0",
        "mov r1, r10", *S.mm("r3", sym["pal_white_crd"]), call_text(),
        "ldr r0, [r11, #%d]" % V2.S_CONTRAST, *S.mm("r2", sym["con_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        *S.mm("r0", 226), "mul r0, r10", *S.mm("r1", (CARD_TX + 106) * 4), "add r0, r0, r1", "add r0, r9, r0",
        "mov r1, r10", *S.mm("r3", sym["pal_white_crd"]), call_text(),
        # 4K Bitrate (Y=302)
        "ldr r0, [r11, #%d]" % V2.S_VID_RATE, *S.mm("r2", sym["rate_ptrs"]), "lsls r1, r0, #2", "ldr r2, [r2, r1]",
        "cmp r0, #0", "bne rs_4k_hi",
        *S.mm("r3", sym["pal_white_crd"]), "b rs_4k_go",
        "rs_4k_hi:", *S.mm("r3", sym["pal_amber_crd"]),
        "rs_4k_go:",
        *S.mm("r0", 302), "mul r0, r10", *S.mm("r1", CARD_TX * 4), "add r0, r0, r1", "add r0, r9, r0",
        "mov r1, r10", call_text(),
        # 29:59 Limit (Y=374)
        "ldr r0, [r11, #%d]" % V2.S_VID_UNLIM, "cmp r0, #0", "bne rs_lu",
        *S.mm("r2", sym["lim0"]), *S.mm("r3", sym["pal_white_crd"]), "b rs_lugo",
        "rs_lu:", *S.mm("r2", sym["lim1"]), *S.mm("r3", sym["pal_amber_crd"]),
        "rs_lugo:",
        *S.mm("r0", 374), "mul r0, r10", *S.mm("r1", CARD_TX * 4), "add r0, r0, r1", "add r0, r9, r0",
        "mov r1, r10", call_text(),
    ]

    # 5. Left Main List Rows (6 on pages 0/1/2/6; 5 on pages 3/4/5)
    src += [
        "movs r8, #0",
        "rlp:",
        "ldr r0, [r11, #%d]" % V2.S_PAGE, "cmp r0, #6", "beq sp6",
        "ldr r1, [r11, #%d]" % V2.S_ROW, "cmp r8, r1", "b spc",
        "sp6:", "ldr r0, [r11, #%d]" % V2.S_SCROLL, "add r0, r0, r8",
        "ldr r1, [r11, #%d]" % V2.S_FILM, "cmp r0, r1",
        "spc:",
        "bne row_un",
        # Selected row: elevated dark card + 4px Lumix Amber left bar
        "mov r0, r8", "movs r1, #%d" % ROW_DY, "mul r0, r1", "adds r0, #%d" % LIST_Y0, "mul r0, r10",
        *S.mm("r1", LIST_X * 4), "add r0, r0, r1", "add r5, r9, r0",
        *S.mm("r4", COL_SEL), *S.mm("r7", ROW_H),
    ]
    src += band("d_sel", LIST_W)
    src += [
        "mov r0, r8", "movs r1, #%d" % ROW_DY, "mul r0, r1", "adds r0, #%d" % LIST_Y0, "mul r0, r10",
        *S.mm("r1", LIST_X * 4), "add r0, r0, r1", "add r5, r9, r0",
        *S.mm("r4", COL_AMBER), *S.mm("r7", ROW_H),
    ]
    src += band("d_acc", ACC_W)
    src += [
        "b row_tx",
        # Unselected row: subtle 1px hairline divider
        "row_un:",
        "mov r0, r8", "movs r1, #%d" % ROW_DY, "mul r0, r1", "adds r0, #%d" % (LIST_Y0 + ROW_H), "mul r0, r10",
        *S.mm("r1", LIST_X * 4), "add r0, r0, r1", "add r5, r9, r0",
        *S.mm("r4", COL_LINE), "movs r7, #1",
    ]
    src += band("d_hl", LIST_W)

    # Row text & widgets (Y = LIST_Y0 + r8*ROW_DY + 14)
    src += [
        "row_tx:",
        "mov r0, r8", "movs r1, #%d" % ROW_DY, "mul r0, r1",
        "adds r0, #%d" % (LIST_Y0 + 14), "mul r0, r10", "mov r6, r0",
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
        *S.mm("r1", TXT_X * 4), "add r0, r6, r1", "add r0, r9, r0",
        "mov r1, r10", call_text(),
        # ---- Right-side widgets/values per page ----
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #0", "beq w_home",
        "cmp r0, #1", "beq w_film",
        "cmp r0, #2", "beq w_vid",
        "cmp r0, #5", "beq w_tls",
        "cmp r0, #6", "beq nr",
        # Pages 3 & 4: rows 0..3 = "待开发", row 4 = "< 返回主菜单"
        "cmp r8, #4", "beq nr",
        *S.mm("r2", sym["soon"]), "b dr_val_gray",
        # HOME: ">" chevron on rows 0..4
        "w_home:",
        "cmp r8, #5", "beq nr",
        *S.mm("r2", sym["chev"]),
        *S.mm("r1", CHEV_X * 4), "add r0, r6, r1", "add r0, r9, r0",
        "mov r1, r10", *S.mm("r3", sym["pal_gray_bg"]), call_text(), "b nr",
        # PAGE 1: Film & Color (rows 0..4 + row 5 "< 返回主菜单")
        "w_film:",
        "cmp r8, #0", "beq wf_tog",
        "cmp r8, #1", "beq wf_f",
        "cmp r8, #2", "beq wf_s",
        "cmp r8, #3", "beq wf_c",
        "cmp r8, #5", "beq nr",
        "ldr r0, [r11, #%d]" % V2.S_FMODE, *S.mm("r2", sym["mode_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "wf_tog:", "ldr r2, [r11, #%d]" % V2.S_LUT_ON, "b dr_tog",
        "wf_f:", "ldr r0, [r11, #%d]" % V2.S_FILM, *S.mm("r2", sym["film_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "wf_s:", "ldr r0, [r11, #%d]" % V2.S_STRENGTH, *S.mm("r2", sym["str_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "wf_c:", "ldr r0, [r11, #%d]" % V2.S_CONTRAST, *S.mm("r2", sym["con_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        # PAGE 2: Video Unlock (rows 0..4 + row 5 "< 返回主菜单")
        "w_vid:",
        "cmp r8, #0", "beq wv_r", "cmp r8, #1", "beq wv_tog",
        "cmp r8, #5", "beq nr",
        *S.mm("r2", sym["soon"]), "b dr_val_gray",
        "wv_r:", "ldr r0, [r11, #%d]" % V2.S_VID_RATE, *S.mm("r2", sym["rate_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "wv_tog:", "ldr r2, [r11, #%d]" % V2.S_VID_UNLIM, "b dr_tog",
        # PAGE 5: Tools (rows 0..3 + row 4 "< 返回主菜单")
        "w_tls:",
        "cmp r8, #0", "beq wt0", "cmp r8, #1", "beq wt1", "cmp r8, #3", "beq wt3", "cmp r8, #4", "beq nr",
        *S.mm("r2", sym["soon"]), "b dr_val_gray",
        "wt0:", *S.mm("r2", sym["auto_ok"]), "b dr_val_amb",
        "wt1:", *S.mm("r2", sym["rst_go"]), "b dr_val_amb",
        "wt3:", *S.mm("r2", sym["about_v"]), "b dr_val_gray",
        # Draw 60x30 pill toggle switch
        "dr_tog:",
        "mov r0, r8", "movs r1, #%d" % ROW_DY, "mul r0, r1",
        "adds r0, #%d" % (LIST_Y0 + TOG_Y_OFF), "mul r0, r10",
        *S.mm("r1", TOG_X * 4), "add r0, r0, r1", "add r0, r9, r0",
        "mov r1, r10", f"bl #{TOGGLE_VA:#x}", "b nr",
        # Draw value text
        "dr_val_amb:",
        "ldr r1, [r11, #%d]" % V2.S_ROW, "cmp r8, r1", "bne dva_bg",
        *S.mm("r3", sym["pal_amber_sel"]), "b dva_go",
        "dva_bg:", *S.mm("r3", sym["pal_amber_bg"]),
        "dva_go:",
        *S.mm("r1", VAL_X * 4), "add r0, r6, r1", "add r0, r9, r0",
        "mov r1, r10", call_text(), "b nr",
        "dr_val_gray:",
        "ldr r1, [r11, #%d]" % V2.S_ROW, "cmp r8, r1", "bne dvg_bg",
        *S.mm("r3", sym["pal_gray_sel"]), "b dvg_go",
        "dvg_bg:", *S.mm("r3", sym["pal_gray_bg"]),
        "dvg_go:",
        *S.mm("r1", VAL_X * 4), "add r0, r6, r1", "add r0, r9, r0",
        "mov r1, r10", call_text(),
        "nr:",
        "adds r8, #1",
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #6", "beq lim6",
        "cmp r0, #2", "ble lim6",
        "cmp r8, #5", "blt rlp", "b dr_done",
        "lim6:", "cmp r8, #6", "blt rlp",
        "dr_done:", "pop {r4-r11, pc}",
    ]
    targets = [TEXT_VA] * (bl_count[0] - 2) + [TOGGLE_VA, TEXT_VA, TEXT_VA]
    return S.fix_external_bls(S.assemble(src, DRAW_VA, "draw_v31"), DRAW_VA, targets)


def build_redraw_v31() -> bytes:
    """Fast 864x480 redraw of bufA & bufB + DCACHE_CLEAN (480 lines)."""
    src = [
        "push {r0-r11, lr}", *V2._val_surf("rd_done"), *S.mm("r6", STATE_VA),
        "mov r0, r10", "mov r1, r9", f"bl #{DRAW_VA:#x}",
        "mov r0, r10", *S.mm("r1", ERASE_BYTES), *S.mm("r12", DCACHE_CLEAN), "blx r12",
        "mov r0, r11", "mov r1, r9", f"bl #{DRAW_VA:#x}",
        "mov r0, r11", *S.mm("r1", ERASE_BYTES), *S.mm("r12", DCACHE_CLEAN), "blx r12",
        "ldr r0, [r6, #%d]" % V2.S_DRAWS, "adds r0, #1", "str r0, [r6, #%d]" % V2.S_DRAWS,
        "rd_done:", "pop {r0-r11, pc}",
    ]
    return S.fix_external_bls(S.assemble(src, REDRAW_VA, "redraw_v31"),
                              REDRAW_VA, [DRAW_VA, DRAW_VA])


def build_erase_v31() -> bytes:
    """Fast 480-line transparent erase (0x00000000) of bufA & bufB + DCACHE_CLEAN."""
    def clr(reg: str, tag: str) -> list[str]:
        return [
            f"mov r0, {reg}", "movs r4, #0", *S.mm("r6", ERASE_BYTES // 16),
            "movs r1, #0", "movs r2, #0", "movs r3, #0",
            f"ec_{tag}:",
            "stmia r0!, {r1, r2, r3, r4}", "subs r6, #1", f"bne ec_{tag}",
            f"mov r0, {reg}", *S.mm("r1", ERASE_BYTES), *S.mm("r12", DCACHE_CLEAN), "blx r12",
        ]
    src = ["push {r0-r11, lr}", *V2._val_surf("er_done"), *clr("r10", "a"), *clr("r11", "b"),
           "er_done:", "pop {r0-r11, pc}"]
    return S.assemble(src, ERASE_VA, "erase_v31")


def build_key_stub_v31() -> bytes:
    """Key handler for v3.1:
       - Reliable AF/AE toggle from any mode (mutes 0x40F = d-pad | AF/AE)
       - 6-row navigation on HOME (0), Film (1), Video (2), Picker (6)
       - Explicit '< 返回主菜单' row (row 5 on Pages 1/2; row 4 on Pages 3/4/5)
         plus Left on Page 6 returns to Page 1 (with row=1 so a second Left goes HOME).
    """
    src = [
        "push {r0-r6, lr}",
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
        # Playback button closes menu if currently open
        "chk_pb_close:",
        "tst r5, #0x200", "beq chk_open",
        "tst r1, #1", "beq chk_open",
        "bic r1, r1, #5", "str r1, [r3, #%d]" % V2.S_FLAGS,
        *S.mm("r6", GUARD_VA), "movs r2, #0", "str r2, [r6]",
        f"bl #{ERASE_VA:#x}", "b ks_done",
        # Menu open/close check
        "chk_open:",
        "tst r1, #1", "bne is_open",
        # Closed: AF/AE LOCK (0x400) reliably opens menu from any mode
        *S.mm("r2", 0x400), "tst r5, r2", "beq chk_mute",
        "orr r1, r1, #1", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "ldr r2, [r4, #0x30]", "str r2, [r3, #%d]" % V2.S_SW30,
        "ldr r2, [r3, #%d]" % V2.S_OPEN, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_OPEN,
        f"bl #{REDRAW_VA:#x}", "b chk_mute",
        # Open: AF/AE or MENU closes from any page
        "is_open:",
        *S.mm("r2", 0x410), "tst r5, r2", "bne do_close",
        "ldr r1, [r3, #%d]" % V2.S_PAGE,
        "cmp r1, #0", "beq k_home",
        "cmp r1, #1", "beq k_film",
        "cmp r1, #2", "beq k_vid",
        "cmp r1, #5", "beq k_tls",
        "cmp r1, #6", "beq k_pick",
        # Pages 3 & 4 (5 rows): Left anywhere OR Right on row 4 -> HOME
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x2", "beq move_5",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "cmp r2, #4", "beq go_home", "b chk_mute",
        # ---- HOME (6 rows) ----
        "k_home:",
        "tst r5, #0xc", "bne move_6",
        "tst r5, #0x1", "bne do_close",
        "tst r5, #0x2", "beq chk_mute",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "cmp r2, #5", "beq do_close",
        "adds r2, #1", "str r2, [r3, #%d]" % V2.S_PAGE,
        "movs r2, #0", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        # ---- Shared 6-row & 5-row Up/Down movers ----
        "move_6:",
        "tst r5, #0x4", "beq m6_dn",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "subs r2, #1", "bge m6_ok", "movs r2, #5",
        "m6_ok:", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "m6_dn:",
        "tst r5, #0x8", "beq chk_mute",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "adds r2, #1", "cmp r2, #6", "blo m6_ok", "movs r2, #0", "b m6_ok",
        "move_5:",
        "tst r5, #0x4", "beq m5_dn",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "subs r2, #1", "bge m5_ok", "movs r2, #4",
        "m5_ok:", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "m5_dn:",
        "tst r5, #0x8", "beq chk_mute",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "adds r2, #1", "cmp r2, #5", "blo m5_ok", "movs r2, #0", "b m5_ok",
        # ---- PAGE 1: FILM (6 rows; row 5 = < 返回主菜单) ----
        "k_film:",
        "tst r5, #0xc", "bne move_6", "tst r5, #0x3", "beq chk_mute",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #0", "beq f_lut", "cmp r2, #1", "beq f_film",
        "cmp r2, #2", "beq f_str", "cmp r2, #3", "beq f_con",
        "cmp r2, #5", "beq go_home",
        "ldr r2, [r3, #%d]" % V2.S_FMODE,
        "tst r5, #0x2", "bne fm_i", "subs r2, #1", "bge fm_ok", "movs r2, #2", "b fm_ok",
        "fm_i:", "adds r2, #1", "cmp r2, #3", "blo fm_ok", "movs r2, #0",
        "fm_ok:", "str r2, [r3, #%d]" % V2.S_FMODE, "b dirty_lut",
        "f_lut:",
        "ldr r2, [r3, #%d]" % V2.S_LUT_ON, "eor r2, r2, #1", "str r2, [r3, #%d]" % V2.S_LUT_ON, "b dirty_lut",
        "f_film:",
        "tst r5, #0x1", "bne go_home",
        "movs r2, #6", "str r2, [r3, #%d]" % V2.S_PAGE, "b sync_sc",
        "f_str:",
        "ldr r2, [r3, #%d]" % V2.S_STRENGTH,
        "tst r5, #0x2", "bne fs_i", "subs r2, #1", "cmp r2, #1", "bge fs_ok", "movs r2, #10", "b fs_ok",
        "fs_i:", "adds r2, #1", "cmp r2, #10", "ble fs_ok", "movs r2, #1",
        "fs_ok:", "str r2, [r3, #%d]" % V2.S_STRENGTH, "b dirty_lut",
        "f_con:",
        "ldr r2, [r3, #%d]" % V2.S_CONTRAST,
        "tst r5, #0x2", "bne fc_i", "subs r2, #1", "bge fc_ok", "movs r2, #4", "b fc_ok",
        "fc_i:", "adds r2, #1", "cmp r2, #5", "blo fc_ok", "movs r2, #0",
        "fc_ok:", "str r2, [r3, #%d]" % V2.S_CONTRAST, "b dirty_lut",
        # ---- PAGE 2: VIDEO (6 rows; row 5 = < 返回主菜单) ----
        "k_vid:",
        "tst r5, #0xc", "bne move_6", "tst r5, #0x3", "beq chk_mute",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #0", "beq v_rate", "cmp r2, #1", "beq v_lim",
        "cmp r2, #5", "beq go_home",
        "tst r5, #0x1", "bne go_home", "b chk_mute",
        "v_rate:",
        "ldr r2, [r3, #%d]" % V2.S_VID_RATE,
        "tst r5, #0x2", "bne vr_i", "subs r2, #1", "bge vr_ok2", "movs r2, #3", "b vr_ok2",
        "vr_i:", "adds r2, #1", "cmp r2, #4", "blo vr_ok2", "movs r2, #0",
        "vr_ok2:", "str r2, [r3, #%d]" % V2.S_VID_RATE, "b apply_vid",
        "v_lim:",
        "ldr r2, [r3, #%d]" % V2.S_VID_UNLIM, "eor r2, r2, #1", "str r2, [r3, #%d]" % V2.S_VID_UNLIM,
        "apply_vid:",
        f"bl #{VID_APPLY_VA:#x}",
        "ldr r1, [r3, #%d]" % V2.S_FLAGS, "orr r1, r1, #8", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "b do_rd",
        # ---- PAGE 5: TOOLS (5 rows; row 4 = < 返回主菜单) ----
        "k_tls:",
        "tst r5, #0xc", "bne move_5", "tst r5, #0x1", "bne go_home",
        "tst r5, #0x2", "beq chk_mute",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #4", "beq go_home",
        "cmp r2, #1", "bne chk_mute",
        "movs r2, #0",
        "str r2, [r3, #%d]" % V2.S_LUT_ON, "str r2, [r3, #%d]" % V2.S_FILM,
        "str r2, [r3, #%d]" % V2.S_FMODE, "str r2, [r3, #%d]" % V2.S_VID_RATE,
        "str r2, [r3, #%d]" % V2.S_VID_UNLIM,
        "movs r2, #10", "str r2, [r3, #%d]" % V2.S_STRENGTH,
        "movs r2, #2", "str r2, [r3, #%d]" % V2.S_CONTRAST,
        f"bl #{VID_APPLY_VA:#x}", "b dirty_lut",
        # ---- PAGE 6: 24-FILM PICKER (6 visible rows, scroll 0..18) ----
        "k_pick:",
        "tst r5, #0x1", "beq kp_up",
        "movs r2, #1", "str r2, [r3, #%d]" % V2.S_PAGE,
        "str r2, [r3, #%d]" % V2.S_ROW,           # land on row 1 (选择胶片) so next Left -> HOME!
        "b do_rd",
        "kp_up:",
        "tst r5, #0x4", "beq kp_dn",
        "ldr r2, [r3, #%d]" % V2.S_FILM, "subs r2, #1", "bge kp_set", "movs r2, #23", "b kp_set",
        "kp_dn:",
        "tst r5, #0x8", "beq kp_pg",
        "ldr r2, [r3, #%d]" % V2.S_FILM, "adds r2, #1", "cmp r2, #24", "blo kp_set", "movs r2, #0", "b kp_set",
        "kp_pg:",
        "tst r5, #0x2", "beq chk_mute",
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
        "do_rd:", f"bl #{REDRAW_VA:#x}", "b chk_mute",
        "go_home:",
        "movs r2, #0", "str r2, [r3, #%d]" % V2.S_PAGE, "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "do_close:",
        "ldr r1, [r3, #%d]" % V2.S_FLAGS, "bic r1, r1, #1", "orr r1, r1, #4", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "ldr r2, [r3, #%d]" % V2.S_CLOSE, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_CLOSE,
        *S.mm("r5", GUARD_VA), "movs r2, #0", "str r2, [r5]",
        f"bl #{ERASE_VA:#x}",
        # ---- MUTEKEY=2: IRQ-locked clear of 0x40F ----
        "chk_mute:",
        "ldr r1, [r3, #%d]" % V2.S_FLAGS, "tst r1, #5", "beq ks_done",
        "tst r1, #1", "bne do_mt",
        *S.mm("r2", MUTE_MASK), "tst r0, r2", "bne do_mt",
        "bic r1, r1, #4", "str r1, [r3, #%d]" % V2.S_FLAGS, "b ks_done",
        "do_mt:",
        "mrs r5, cpsr", "cpsid i", "movs r1, #4", *S.mm("r6", MUTE_MASK),
        "mt_lp:", "ldr r2, [r4]", "bic r2, r2, r6", "str r2, [r4], #4",
        "subs r1, #1", "bne mt_lp", "msr cpsr_c, r5",
        "ldr r2, [r3, #%d]" % V2.S_MUTED, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_MUTED,
        "ks_done:", "pop {r0-r6, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, KEY_STUB_VA, "nova v3.1 key stub"),
        KEY_STUB_VA,
        [KEY_TARGET, ERASE_VA, ERASE_VA, REDRAW_VA, VID_APPLY_VA, VID_APPLY_VA, REDRAW_VA, ERASE_VA])


def _sync_vas() -> None:
    for name in ("INST_VA", "FS_WRITE_VA", "CFG_READ_VA", "SYNC_VA", "HELPER_VA",
                 "PATH_LOG_VA", "PATH_CFG_VA", "TRAMP_VA", "SWAP_VA", "TEXT_VA",
                 "DRAW_VA", "REDRAW_VA", "ERASE_VA", "VID_APPLY_VA",
                 "LIVE_TRAMP_VA", "STILL_TRAMP_VA", "LUT_STUB_VA", "KEY_STUB_VA",
                 "FONT_VA", "DATA_VA", "ID_LUT_VA", "FILMS_VA",
                 "WORK_LUT_VA", "STOCK_BUF_VA", "PLUGIN_SIZE", "STATE_MAGIC"):
        setattr(V2, name, globals()[name])
    V3.TEXT_VA = TEXT_VA
    V3.FONT_VA = FONT_VA
    V3.WIDTH_VA = WIDTH_VA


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

    widths, font_bytes, data_sec, sym, n_glyphs = build_v31_strings_and_font()
    parts = [
        ("installer", V2.build_installer(new_key, new_fb, new_live, new_still), INST_OFF, INST_MAX),
        ("fs_write", V2.build_fs_write(), FS_WRITE_OFF, FS_WRITE_MAX),
        ("cfg_read", V2.build_cfg_read(), CFG_READ_OFF, CFG_READ_MAX),
        ("sync", V2.build_sync(), SYNC_OFF, SYNC_MAX),
        ("helper", V2.build_helper(), HELPER_OFF, HELPER_MAX),
        ("tramp", V2.build_tramp(), TRAMP_OFF, TRAMP_MAX),
        ("swap", V2.build_swap(), SWAP_OFF, SWAP_MAX),
        ("text_aa", V3.build_text_aa(), TEXT_OFF, TEXT_MAX),
        ("toggle", build_toggle_pill_30(), TOGGLE_OFF, TOGGLE_MAX),
        ("draw_v31", build_draw_v31(sym), DRAW_OFF, DRAW_MAX),
        ("redraw", build_redraw_v31(), REDRAW_OFF, REDRAW_MAX),
        ("erase", build_erase_v31(), ERASE_OFF, ERASE_MAX),
        ("vid_apply", V2.build_vid_apply(sym), VID_APPLY_OFF, VID_APPLY_MAX),
        ("live_tramp", V2.build_lut_tramp(LIVE_TRAMP_VA, "lt"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V2.build_lut_tramp(STILL_TRAMP_VA, "st"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub", V2.build_lut_stub(sym), LUT_STUB_OFF, LUT_STUB_MAX),
        ("key_stub", build_key_stub_v31(), KEY_STUB_OFF, KEY_STUB_MAX),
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
        "viewport": [VIEW_W, VIEW_H], "glyph_count": n_glyphs,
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
    print(f"BUILT NOVA v3.1 ZH (864x480): {OUT} ({PLUGIN_SIZE} B) glyphs={n_glyphs} sha256={sha}")
    for k, v in budget.items():
        print(f"  {k:<12}: {v['len']:5d} / {v['max']:5d} B (free {v['free']})")


if __name__ == "__main__":
    main()
