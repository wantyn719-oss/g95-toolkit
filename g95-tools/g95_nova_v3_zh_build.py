#!/usr/bin/env python3
"""G95 NOVA v3 — Modern Lumix Dark-Glass Full-Screen Chinese UI.

Inspired directly by third_party/repos/nova (video.png / interface.png / s9-nova.png):
  * Full-screen pure matte dark canvas (1024x768, #0B0B0EFF) — no retro box or thick border!
  * Native 24px proportional anti-aliased Microsoft YaHei (2-bit 4-level alpha, zero blocky 2x scaling!)
  * Lumix Amber (#F5A623FF) accent bar on selected row + sleek pill toggle switches (OFF/ON)
  * 3-zone modern layout: Left setting list + 4px slim scrollbar + Right live-status panel
  * Top-right counter pill (01/24, 1/6, 1/5) + clean bottom key hints
  * Keeps 100% of verified v2.1 engine: reliable AF/AE toggle (mutes 0x40F), instant redraw/erase,
    power-switch auto-close, 24 Fuji LUTs, real-time Strength & Contrast, 4K 125/150/200M unlock,
    29:59 unlock, and A:\\G95CFG.BIN persistence.

New file (AGENTS rule 13: never overwrite previous builders/snapshots).
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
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
import g95_nova_v2_1_zh_build as V21                              # noqa: E402

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v3_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "nova_v3_zh_report.json")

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
STATE_MAGIC = 0x4E4F5634                       # 'NOV4'
CFG_MAGIC, CFG_XOR, STATE_BYTES = V2.CFG_MAGIC, V2.CFG_XOR, V2.STATE_BYTES

# ---- Plugin binary layout (total file 0x1B8C4 = 112,836 B <= 128 KiB) ----
INST_OFF, INST_MAX = 0x0020, 0x03E0
FS_WRITE_OFF, FS_WRITE_MAX = 0x0400, 0x00C0
CFG_READ_OFF, CFG_READ_MAX = 0x04C0, 0x00E0
SYNC_OFF, SYNC_MAX = 0x05A0, 0x0120
HELPER_OFF, HELPER_MAX = 0x06C0, 0x0020
PATHS_OFF, PATHS_MAX = 0x06E0, 0x0040
TRAMP_OFF, TRAMP_MAX = 0x0720, 0x0040
SWAP_OFF, SWAP_MAX = 0x0760, 0x0120
TEXT_OFF, TEXT_MAX = 0x0880, 0x0160
TOGGLE_OFF, TOGGLE_MAX = 0x09E0, 0x00C0        # modern pill toggle switch helper!
DRAW_OFF, DRAW_MAX = 0x0AA0, 0x0C60            # full-screen 3-zone modern UI renderer
REDRAW_OFF, REDRAW_MAX = 0x1700, 0x0120
ERASE_OFF, ERASE_MAX = 0x1820, 0x0100
VID_APPLY_OFF, VID_APPLY_MAX = 0x1920, 0x0180
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = 0x1AA0, 0x0030
STILL_TRAMP_OFF, STILL_TRAMP_MAX = 0x1AD0, 0x0030
LUT_STUB_OFF, LUT_STUB_MAX = 0x1B00, 0x0320
KEY_STUB_OFF, KEY_STUB_MAX = 0x1E20, 0x05E0
WIDTH_OFF, WIDTH_MAX = 0x2400, 0x0100          # 256 B proportional advance widths
DATA_OFF, DATA_MAX = 0x2500, 0x0F00            # strings + palettes + pointer tables
FONT_OFF, FONT_MAX = 0x3400, 0x7200            # up to 202 glyphs * 144 B (24x24 2-bit AA)
ID_LUT_OFF = 0xA600
TABLE_BYTES = 2916
FILM_COUNT = 24
FILMS_OFF = ID_LUT_OFF + TABLE_BYTES           # 0xB164
PLUGIN_SIZE = FILMS_OFF + FILM_COUNT * TABLE_BYTES  # 0x1C2C4 (115,396 B)

WORK_LUT_VA = PLUGIN_LOAD + 0x1C400            # 0x847EC400 (2916 B -> 0x847ECF64)
STOCK_BUF_VA = PLUGIN_LOAD + 0x1D000           # 0x847ED000 (5872 B -> 0x847EE6F0 < 0x847F0000!)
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

# ---- Full-screen 1024x768 Modern Lumix Dark-Glass Geometry ----
PANEL_W, PANEL_H, PANEL_STRIDE = 1024, 768, 4096
FULL_BYTES = PANEL_H * PANEL_STRIDE            # 0x300000 (3 MiB full overlay)

# Top bar: Y = 0..84
HDR_ACC_X, HDR_ACC_Y, HDR_ACC_W, HDR_ACC_H = 44, 28, 6, 28
HDR_TXT_X, HDR_TXT_Y = 64, 30
CNT_BOX_X, CNT_BOX_Y, CNT_BOX_W, CNT_BOX_H = 876, 24, 104, 36
CNT_TXT_X, CNT_TXT_Y = 894, 30

# Main list: X = 44..664, Y = 104..660
LIST_X, LIST_Y0, LIST_W = 44, 104, 620
ROW_H, ROW_DY = 76, 92                         # 6 rows = 552px (Y=104..656)
ACC_W = 4                                      # 4px Lumix Amber left accent on selected row
TXT_X, VAL_X = 72, 420
TOG_X, TOG_Y_OFF = 576, 21                     # 66x34 modern pill toggle switch

# Slim modern scrollbar: X = 680, Y = 104..648, W = 4px
SB_X, SB_Y, SB_W, SB_H = 680, 104, 4, 544

# Right live-status panel: X = 708..980, Y = 104..648 (272 x 544)
CARD_X, CARD_Y, CARD_W, CARD_H = 708, 104, 272, 544
CARD_TX = 732

# Footer bar: Y = 686..768
FTR_LINE_Y = 686
FTR_TXT_X, FTR_TXT_Y = 48, 712

# ---- Modern Lumix / NOVA Color Palette (0xRRGGBBAA) ----
COL_BG = 0x0B0B0EFF            # Pure matte OLED-like dark background
COL_CARD = 0x141419FF          # Right status panel card
COL_SEL = 0x1E1E24FF           # Selected row elevated card
COL_LINE = 0x222229FF          # 1px hairline separator
COL_AMBER = 0xF5A623FF         # Iconic Lumix / NOVA Amber accent!
COL_TOG_OFF = 0x34343EFF       # Toggle switch OFF track
COL_WHITE = 0xF2F2F7FF         # Crisp modern off-white
COL_SB_TRACK = 0x222229FF
COL_SB_THUMB = 0xB8B8C4FF


def _blend_rgba(bg: int, fg: int, num: int, den: int) -> int:
    br, bg_, bb = (bg >> 24) & 0xFF, (bg >> 16) & 0xFF, (bg >> 8) & 0xFF
    fr, fg_, fb = (fg >> 24) & 0xFF, (fg >> 16) & 0xFF, (fg >> 8) & 0xFF
    r = (br * (den - num) + fr * num + den // 2) // den
    g = (bg_ * (den - num) + fg_ * num + den // 2) // den
    b = (bb * (den - num) + fb * num + den // 2) // den
    return (r << 24) | (g << 16) | (b << 8) | 0xFF


def _make_pal(bg: int, fg: int) -> bytes:
    """4-entry 2-bit AA mini-palette: [0=skip, 33%, 66%, 100%]."""
    return struct.pack("<IIII", 0, _blend_rgba(bg, fg, 1, 3), _blend_rgba(bg, fg, 2, 3), fg)


class _GLYPHMETRICS(ctypes.Structure):
    _fields_ = [("gmBlackBoxX", wintypes.UINT), ("gmBlackBoxY", wintypes.UINT),
                ("gmptGlyphOriginX", wintypes.LONG), ("gmptGlyphOriginY", wintypes.LONG),
                ("gmCellIncX", ctypes.c_short), ("gmCellIncY", ctypes.c_short)]


class _MAT2(ctypes.Structure):
    _fields_ = [("eM11", ctypes.c_int32), ("eM12", ctypes.c_int32),
                ("eM21", ctypes.c_int32), ("eM22", ctypes.c_int32)]


def render_yahei_24_aa(chars: list[str]) -> tuple[bytes, bytes]:
    """Extract native 24x24 2-bit anti-aliased proportional Microsoft YaHei glyphs."""
    gdi32 = ctypes.windll.gdi32
    hdc = gdi32.CreateCompatibleDC(0)
    hfont = gdi32.CreateFontW(-24, 0, 0, 0, 500, 0, 0, 0, 134, 0, 0, 4, 0, "Microsoft YaHei")
    gdi32.SelectObject(hdc, hfont)
    mat = _MAT2(0x10000, 0, 0, 0x10000)

    max_glyphs = FONT_MAX // 144
    assert len(chars) < max_glyphs, f"Too many unique glyphs ({len(chars)} >= {max_glyphs})"
    widths = bytearray(256)
    font_buf = bytearray(FONT_MAX)

    for idx, ch in enumerate(chars, start=1):
        gm = _GLYPHMETRICS()
        # GGO_GRAY4_BITMAP = 5 (returns 0..16 grayscale)
        sz = gdi32.GetGlyphOutlineW(hdc, ord(ch), 5, ctypes.byref(gm), 0, None, ctypes.byref(mat))
        adv = max(6, min(24, gm.gmCellIncX)) if gm.gmCellIncX > 0 else (24 if ord(ch) > 0x7F else 10)
        widths[idx] = adv
        if ch == " " or sz <= 0 or sz > 2048:
            continue
        buf = (ctypes.c_ubyte * sz)()
        gdi32.GetGlyphOutlineW(hdc, ord(ch), 5, ctypes.byref(gm), sz, buf, ctypes.byref(mat))
        stride = (gm.gmBlackBoxX + 3) & ~3
        y0 = 20 - gm.gmptGlyphOriginY
        x0 = gm.gmptGlyphOriginX
        base = idx * 144
        for r in range(gm.gmBlackBoxY):
            yy = y0 + r
            if 0 <= yy < 24:
                row_off = base + yy * 6
                for c in range(gm.gmBlackBoxX):
                    xx = x0 + c
                    if 0 <= xx < 24:
                        g = buf[r * stride + c]  # 0..16
                        lvl = 0 if g <= 2 else (1 if g <= 7 else (2 if g <= 12 else 3))
                        if lvl:
                            byte_i = xx >> 2
                            shift = (3 - (xx & 3)) * 2
                            font_buf[row_off + byte_i] |= (lvl << shift)

    gdi32.DeleteObject(hfont)
    gdi32.DeleteDC(hdc)
    return bytes(widths), bytes(font_buf)


def build_v3_strings_and_font() -> tuple[bytes, bytes, bytes, dict[str, int], int]:
    raw_strings = {
        "hdr0": "G95 NOVA 主菜单",
        "hdr1": "胶片与色彩",
        "hdr2": "视频性能解锁",
        "hdr3": "构图与叠加层",
        "hdr4": "曝光与对焦",
        "hdr5": "工具与系统",
        "hdr6": "选择胶片",
        "ftr_home": "上下 选择    右 进入    左 / AF-AE 退出",
        "ftr_sub":  "上下 选行    左右 调节    左 返回    AF-AE 退出",
        "ftr_pick": "上下 切换    右 +5翻页    左 返回    AF-AE 退出",
        # Home rows (6)
        "h0": "胶片与色彩",
        "h1": "视频性能解锁",
        "h2": "构图与叠加层",
        "h3": "曝光与对焦",
        "h4": "工具与系统",
        "h5": "退出菜单",
        # Page 1: Film & Color
        "f0": "胶片开关",
        "f1": "选择胶片",
        "f2": "胶片强度",
        "f3": "对比度",
        "f4": "色彩模式",
        # Page 2: Video Unlock
        "v0": "4K 码率",
        "v1": "无限录制时长",
        "v2": "Open Gate 4:3",
        "v3": "隐藏画质",
        "v4": "同步扫描",
        # Page 3: Overlays
        "o0": "画幅参考线",
        "o1": "安全框",
        "o2": "录制红框",
        "o3": "夜间红屏",
        "o4": "返回主菜单",
        # Page 4: Expo & Focus
        "e0": "M档曝光补偿",
        "e1": "最低快门限制",
        "e2": "ISO 上下限",
        "e3": "对焦点放大",
        "e4": "自定义 Fn",
        # Page 5: Tools & Sys
        "t0": "自动记忆配置",
        "t1": "恢复原厂默认",
        "t2": "快门次数",
        "t3": "USB 摄像头",
        "t4": "关于本机",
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

    widths, font_bytes = render_yahei_24_aa(chars)

    buf = bytearray()
    sym: dict[str, int] = {}
    for k, text in raw_strings.items():
        sym[k] = DATA_VA + len(buf)
        buf.extend(bytes(seen[ch] for ch in text) + b"\x00")
    while len(buf) & 3:
        buf.append(0)

    # 5 precomputed 2-bit AA color palettes (16 B each)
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
        buf.extend(_make_pal(bg, fg))

    def add_ptrs(name: str, keys: list[str]) -> None:
        sym[name] = DATA_VA + len(buf)
        for k in keys:
            buf.extend(struct.pack("<I", sym[k]))

    add_ptrs("hdr_ptrs", [f"hdr{i}" for i in range(7)])
    add_ptrs("home_ptrs", [f"h{i}" for i in range(6)])
    add_ptrs("film_row_ptrs", [f"f{i}" for i in range(5)])
    add_ptrs("vid_row_ptrs", [f"v{i}" for i in range(5)])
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


def build_text_aa() -> bytes:
    """Native 24x24 2-bit anti-aliased proportional renderer:
       r0=dst, r1=stride, r2=glyph_id_str, r3=pal_ptr (4 u32 colors)."""
    src = [
        "push {r4-r11, lr}",
        "mov r5, r0",                      # cell dst
        "mov r6, r1",                      # stride
        "mov r4, r2",                      # str ptr
        "mov r8, r3",                      # 4-color AA palette ptr
        *S.mm("r9", FONT_VA),
        "ta_ch:",
        "ldrb r0, [r4], #1",
        "cmp r0, #0", "beq ta_done",
        *S.mm("r1", WIDTH_VA), "ldrb r1, [r1, r0]",  # proportional advance
        "push {r1}",
        "movs r1, #144", "mul r0, r1", "add r7, r9, r0",  # glyph 144 B
        "mov r11, r5",                     # scanline dst
        "movs r14, #24",                   # 24 rows
        "ta_row:",
        "mov r3, r11",
        "movs r1, #6",                     # 6 bytes = 24 pixels (4 px/byte)
        "ta_b:",
        "ldrb r2, [r7], #1",
        "cmp r2, #0", "bne ta_px",
        "adds r3, #16", "b ta_nb",         # fast skip 4 empty pixels!
        "ta_px:",
        "movs r0, #4",
        "ta_p:",
        "lsrs r12, r2, #6", "and r12, r12, #3",
        "cmp r12, #0", "beq ta_sk",
        "ldr r10, [r8, r12, lsl #2]",
        "str r10, [r3]",
        "ta_sk:",
        "adds r3, #4", "lsls r2, r2, #2",
        "subs r0, #1", "bne ta_p",
        "ta_nb:",
        "subs r1, #1", "bne ta_b",
        "add r11, r11, r6",
        "subs r14, #1", "bne ta_row",
        "pop {r0}", "add r5, r5, r0, lsl #2",
        "b ta_ch",
        "ta_done:",
        "pop {r4-r11, pc}",
    ]
    return S.assemble(src, TEXT_VA, "text_aa24")


def build_toggle_pill() -> bytes:
    """Draw modern 66x34 pill toggle switch: r0=dst (top-left), r1=stride, r2=on(0/1)."""
    src = [
        "push {r4-r8, lr}",
        "mov r5, r0", "mov r6, r1", "mov r8, r2",
        # Track color: Amber if ON, dark gray if OFF
        "cmp r8, #0", "bne tg_on",
        *S.mm("r4", COL_TOG_OFF), "b tg_tr",
        "tg_on:", *S.mm("r4", COL_AMBER),
        "tg_tr:",
        "mov r3, r5", "movs r7, #34",
        "tg_r:",
        "movs r2, #66", "mov r0, r3",
        "tg_c:", "str r4, [r0], #4", "subs r2, #1", "bne tg_c",
        "add r3, r3, r6", "subs r7, #1", "bne tg_r",
        # White 26x26 knob: left (x+4) if OFF, right (x+36) if ON
        "mov r3, r5", "lsls r0, r6, #2", "add r3, r3, r0",  # y + 4
        "cmp r8, #0", "bne kn_r",
        "adds r3, #16", "b kn_go",         # x + 4 px
        "kn_r:", "adds r3, #144",          # x + 36 px
        "kn_go:",
        *S.mm("r4", COL_WHITE), "movs r7, #26",
        "kn_row:", "movs r2, #26", "mov r0, r3",
        "kn_col:", "str r4, [r0], #4", "subs r2, #1", "bne kn_col",
        "add r3, r3, r6", "subs r7, #1", "bne kn_row",
        "pop {r4-r8, pc}",
    ]
    return S.assemble(src, TOGGLE_VA, "toggle_pill")


def build_draw_v3(sym: dict[str, int]) -> bytes:
    """Full-screen 3-zone modern Lumix Dark-Glass UI renderer."""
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

    # 1. Full-screen pure matte dark background (1024x768)
    src += rect(0, 0, PANEL_W, PANEL_H, COL_BG)
    # Top amber accent pill, top divider, bottom divider, counter pill
    src += rect(HDR_ACC_X, HDR_ACC_Y, HDR_ACC_W, HDR_ACC_H, COL_AMBER)
    src += rect(44, 84, 936, 1, COL_LINE)
    src += rect(44, FTR_LINE_Y, 936, 1, COL_LINE)
    src += rect(CNT_BOX_X, CNT_BOX_Y, CNT_BOX_W, CNT_BOX_H, COL_SEL)
    # Right live-status panel card + top amber accent strip
    src += rect(CARD_X, CARD_Y, CARD_W, CARD_H, COL_CARD)
    src += rect(CARD_X, CARD_Y, CARD_W, 3, COL_AMBER)
    # Ultra-slim 4px scrollbar track
    src += rect(SB_X, SB_Y, SB_W, SB_H, COL_SB_TRACK)

    # 2. Scrollbar thumb
    src += [
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #0", "beq sb0", "cmp r0, #6", "beq sb6",
        "ldr r0, [r11, #%d]" % V2.S_ROW, "movs r1, #108", "mul r0, r1", "movs r7, #108", "b sb_g",
        "sb0:", "ldr r0, [r11, #%d]" % V2.S_ROW, "movs r1, #90", "mul r0, r1", "movs r7, #90", "b sb_g",
        "sb6:", "ldr r0, [r11, #%d]" % V2.S_FILM, "movs r1, #20", "mul r0, r1", "movs r7, #84",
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
        # Counter
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #0", "beq c6", "cmp r0, #6", "beq c24",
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

    # 4. Right Live-Status Panel Content (instant camera state overview!)
    for y, s_k, p_k in ((128, "st_hdr", "pal_amber_crd"),
                        (182, "st_lut", "pal_gray_crd"),
                        (296, "st_str", "pal_gray_crd"),
                        (410, "st_4k",  "pal_gray_crd"),
                        (524, "st_lim", "pal_gray_crd")):
        bl_count[0] += 1
        src += draw_str_at(CARD_TX, y, s_k, p_k)

    # Dynamic values on Right Card:
    # Film status & name (Y=216, Y=250)
    src += [
        "ldr r0, [r11, #%d]" % V2.S_LUT_ON, "cmp r0, #0", "bne rs_on",
        *S.mm("r2", sym["st_off"]), *S.mm("r3", sym["pal_gray_crd"]), "b rs_lgo",
        "rs_on:", *S.mm("r2", sym["st_on"]), *S.mm("r3", sym["pal_amber_crd"]),
        "rs_lgo:",
        *S.mm("r0", 216), "mul r0, r10", *S.mm("r1", CARD_TX * 4), "add r0, r0, r1", "add r0, r9, r0",
        "mov r1, r10", call_text(),
        # Active film name (Y=250)
        "ldr r0, [r11, #%d]" % V2.S_FILM, *S.mm("r2", sym["film_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        *S.mm("r0", 250), "mul r0, r10", *S.mm("r1", CARD_TX * 4), "add r0, r0, r1", "add r0, r9, r0",
        "mov r1, r10", *S.mm("r3", sym["pal_white_crd"]), call_text(),
        # Strength (Y=330) & Contrast (X+96, Y=330)
        "ldr r0, [r11, #%d]" % V2.S_STRENGTH, *S.mm("r2", sym["str_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        *S.mm("r0", 330), "mul r0, r10", *S.mm("r1", CARD_TX * 4), "add r0, r0, r1", "add r0, r9, r0",
        "mov r1, r10", *S.mm("r3", sym["pal_white_crd"]), call_text(),
        "ldr r0, [r11, #%d]" % V2.S_CONTRAST, *S.mm("r2", sym["con_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        *S.mm("r0", 330), "mul r0, r10", *S.mm("r1", (CARD_TX + 110) * 4), "add r0, r0, r1", "add r0, r9, r0",
        "mov r1, r10", *S.mm("r3", sym["pal_white_crd"]), call_text(),
        # 4K Bitrate (Y=444)
        "ldr r0, [r11, #%d]" % V2.S_VID_RATE, *S.mm("r2", sym["rate_ptrs"]), "lsls r1, r0, #2", "ldr r2, [r2, r1]",
        "cmp r0, #0", "bne rs_4k_hi",
        *S.mm("r3", sym["pal_white_crd"]), "b rs_4k_go",
        "rs_4k_hi:", *S.mm("r3", sym["pal_amber_crd"]),
        "rs_4k_go:",
        *S.mm("r0", 444), "mul r0, r10", *S.mm("r1", CARD_TX * 4), "add r0, r0, r1", "add r0, r9, r0",
        "mov r1, r10", call_text(),
        # 29:59 Limit (Y=558)
        "ldr r0, [r11, #%d]" % V2.S_VID_UNLIM, "cmp r0, #0", "bne rs_lu",
        *S.mm("r2", sym["lim0"]), *S.mm("r3", sym["pal_white_crd"]), "b rs_lugo",
        "rs_lu:", *S.mm("r2", sym["lim1"]), *S.mm("r3", sym["pal_amber_crd"]),
        "rs_lugo:",
        *S.mm("r0", 558), "mul r0, r10", *S.mm("r1", CARD_TX * 4), "add r0, r0, r1", "add r0, r9, r0",
        "mov r1, r10", call_text(),
    ]

    # 5. Left Main List Rows (6 on HOME, 5 on subpages/picker)
    src += [
        "movs r8, #0",
        "rlp:",
        # Check if row r8 is selected -> r4 = 1 if selected else 0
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
        # Unselected row: subtle 1px bottom hairline divider
        "row_un:",
        "mov r0, r8", "movs r1, #%d" % ROW_DY, "mul r0, r1", "adds r0, #%d" % (LIST_Y0 + ROW_H), "mul r0, r10",
        *S.mm("r1", LIST_X * 4), "add r0, r0, r1", "add r5, r9, r0",
        *S.mm("r4", COL_LINE), "movs r7, #1",
    ]
    src += band("d_hl", LIST_W)

    # Row text & widgets (Y = LIST_Y0 + r8*ROW_DY + 26)
    src += [
        "row_tx:",
        "mov r0, r8", "movs r1, #%d" % ROW_DY, "mul r0, r1",
        "adds r0, #%d" % (LIST_Y0 + 26), "mul r0, r10", "mov r6, r0",
        # Choose label palette: pal_white_sel if selected else pal_white_bg
        "ldr r0, [r11, #%d]" % V2.S_PAGE, "cmp r0, #6", "beq tp6",
        "ldr r1, [r11, #%d]" % V2.S_ROW, "cmp r8, r1", "b tpc",
        "tp6:", "ldr r0, [r11, #%d]" % V2.S_SCROLL, "add r0, r0, r8",
        "ldr r1, [r11, #%d]" % V2.S_FILM, "cmp r0, r1",
        "tpc:", "bne p_bg",
        *S.mm("r3", sym["pal_white_sel"]), "b p_ok",
        "p_bg:", *S.mm("r3", sym["pal_white_bg"]),
        "p_ok:",
        # Pick label string ptr into r2 based on S_PAGE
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
        # Pages 3 & 4: show "待开发" in subtle gray on rows 0..3
        "cmp r8, #4", "beq nr",
        *S.mm("r2", sym["soon"]), "b dr_val_gray",
        # HOME: ">" chevron on rows 0..4
        "w_home:",
        "cmp r8, #5", "beq nr",
        *S.mm("r2", sym["chev"]),
        *S.mm("r1", 620 * 4), "add r0, r6, r1", "add r0, r9, r0",
        "mov r1, r10", *S.mm("r3", sym["pal_gray_bg"]), call_text(), "b nr",
        # PAGE 1: Film & Color
        "w_film:",
        "cmp r8, #0", "beq wf_tog",
        "cmp r8, #1", "beq wf_f",
        "cmp r8, #2", "beq wf_s",
        "cmp r8, #3", "beq wf_c",
        "ldr r0, [r11, #%d]" % V2.S_FMODE, *S.mm("r2", sym["mode_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "wf_tog:", "ldr r2, [r11, #%d]" % V2.S_LUT_ON, "b dr_tog",
        "wf_f:", "ldr r0, [r11, #%d]" % V2.S_FILM, *S.mm("r2", sym["film_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "wf_s:", "ldr r0, [r11, #%d]" % V2.S_STRENGTH, *S.mm("r2", sym["str_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "wf_c:", "ldr r0, [r11, #%d]" % V2.S_CONTRAST, *S.mm("r2", sym["con_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        # PAGE 2: Video Unlock
        "w_vid:",
        "cmp r8, #0", "beq wv_r", "cmp r8, #1", "beq wv_tog",
        *S.mm("r2", sym["soon"]), "b dr_val_gray",
        "wv_r:", "ldr r0, [r11, #%d]" % V2.S_VID_RATE, *S.mm("r2", sym["rate_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "wv_tog:", "ldr r2, [r11, #%d]" % V2.S_VID_UNLIM, "b dr_tog",
        # PAGE 5: Tools
        "w_tls:",
        "cmp r8, #0", "beq wt0", "cmp r8, #1", "beq wt1", "cmp r8, #4", "beq wt4",
        *S.mm("r2", sym["soon"]), "b dr_val_gray",
        "wt0:", *S.mm("r2", sym["auto_ok"]), "b dr_val_amb",
        "wt1:", *S.mm("r2", sym["rst_go"]), "b dr_val_amb",
        "wt4:", *S.mm("r2", sym["about_v"]), "b dr_val_gray",
        # Draw modern pill toggle switch (r2 = 0/1)
        "dr_tog:",
        "mov r0, r8", "movs r1, #%d" % ROW_DY, "mul r0, r1",
        "adds r0, #%d" % (LIST_Y0 + TOG_Y_OFF), "mul r0, r10",
        *S.mm("r1", TOG_X * 4), "add r0, r0, r1", "add r0, r9, r0",
        "mov r1, r10", f"bl #{TOGGLE_VA:#x}", "b nr",
        # Draw value text (Amber if selected else gray/white)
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
        "ldr r0, [r11, #%d]" % V2.S_PAGE, "cmp r0, #0", "bne lim5",
        "cmp r8, #6", "blt rlp", "b dr_done",
        "lim5:", "cmp r8, #5", "blt rlp",
        "dr_done:", "pop {r4-r11, pc}",
    ]
    # Build exact external BL target list (all TEXT_VA except the one TOGGLE_VA!)
    targets = [TEXT_VA] * (bl_count[0] - 2) + [TOGGLE_VA, TEXT_VA, TEXT_VA]
    return S.fix_external_bls(S.assemble(src, DRAW_VA, "draw_v3"), DRAW_VA, targets)


def build_redraw_v3() -> bytes:
    """Full-screen redraw of bufA & bufB + DCACHE_CLEAN."""
    src = [
        "push {r0-r11, lr}", *V2._val_surf("rd_done"), *S.mm("r6", STATE_VA),
        "mov r0, r10", "mov r1, r9", f"bl #{DRAW_VA:#x}",
        "mov r0, r10", *S.mm("r1", FULL_BYTES), *S.mm("r12", DCACHE_CLEAN), "blx r12",
        "mov r0, r11", "mov r1, r9", f"bl #{DRAW_VA:#x}",
        "mov r0, r11", *S.mm("r1", FULL_BYTES), *S.mm("r12", DCACHE_CLEAN), "blx r12",
        "ldr r0, [r6, #%d]" % V2.S_DRAWS, "adds r0, #1", "str r0, [r6, #%d]" % V2.S_DRAWS,
        "rd_done:", "pop {r0-r11, pc}",
    ]
    return S.fix_external_bls(S.assemble(src, REDRAW_VA, "redraw_v3"),
                              REDRAW_VA, [DRAW_VA, DRAW_VA])


def build_erase_v3() -> bytes:
    """Full-screen transparent erase (0x00000000) of bufA & bufB + DCACHE_CLEAN."""
    def clr(reg: str, tag: str) -> list[str]:
        return [
            f"mov r0, {reg}", "movs r4, #0", *S.mm("r6", FULL_BYTES // 16),
            "movs r1, #0", "movs r2, #0", "movs r3, #0",
            f"ec_{tag}:",
            "stmia r0!, {r1, r2, r3, r4}", "subs r6, #1", f"bne ec_{tag}",
            f"mov r0, {reg}", *S.mm("r1", FULL_BYTES), *S.mm("r12", DCACHE_CLEAN), "blx r12",
        ]
    src = ["push {r0-r11, lr}", *V2._val_surf("er_done"), *clr("r10", "a"), *clr("r11", "b"),
           "er_done:", "pop {r0-r11, pc}"]
    return S.assemble(src, ERASE_VA, "erase_v3")


def _sync_vas() -> None:
    for name in ("INST_VA", "FS_WRITE_VA", "CFG_READ_VA", "SYNC_VA", "HELPER_VA",
                 "PATH_LOG_VA", "PATH_CFG_VA", "TRAMP_VA", "SWAP_VA", "TEXT_VA",
                 "DRAW_VA", "REDRAW_VA", "ERASE_VA", "VID_APPLY_VA",
                 "LIVE_TRAMP_VA", "STILL_TRAMP_VA", "LUT_STUB_VA", "KEY_STUB_VA",
                 "FONT_VA", "DATA_VA", "ID_LUT_VA", "FILMS_VA",
                 "WORK_LUT_VA", "STOCK_BUF_VA", "PLUGIN_SIZE", "STATE_MAGIC"):
        setattr(V2, name, globals()[name])
    for name in ("KEY_STUB_VA", "REDRAW_VA", "ERASE_VA", "VID_APPLY_VA", "STATE_MAGIC"):
        setattr(V21, name, globals()[name])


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

    widths, font_bytes, data_sec, sym, n_glyphs = build_v3_strings_and_font()
    parts = [
        ("installer", V2.build_installer(new_key, new_fb, new_live, new_still), INST_OFF, INST_MAX),
        ("fs_write", V2.build_fs_write(), FS_WRITE_OFF, FS_WRITE_MAX),
        ("cfg_read", V2.build_cfg_read(), CFG_READ_OFF, CFG_READ_MAX),
        ("sync", V2.build_sync(), SYNC_OFF, SYNC_MAX),
        ("helper", V2.build_helper(), HELPER_OFF, HELPER_MAX),
        ("tramp", V2.build_tramp(), TRAMP_OFF, TRAMP_MAX),
        ("swap", V2.build_swap(), SWAP_OFF, SWAP_MAX),
        ("text_aa", build_text_aa(), TEXT_OFF, TEXT_MAX),
        ("toggle", build_toggle_pill(), TOGGLE_OFF, TOGGLE_MAX),
        ("draw_v3", build_draw_v3(sym), DRAW_OFF, DRAW_MAX),
        ("redraw", build_redraw_v3(), REDRAW_OFF, REDRAW_MAX),
        ("erase", build_erase_v3(), ERASE_OFF, ERASE_MAX),
        ("vid_apply", V2.build_vid_apply(sym), VID_APPLY_OFF, VID_APPLY_MAX),
        ("live_tramp", V2.build_lut_tramp(LIVE_TRAMP_VA, "lt"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V2.build_lut_tramp(STILL_TRAMP_VA, "st"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub", V2.build_lut_stub(sym), LUT_STUB_OFF, LUT_STUB_MAX),
        ("key_stub", V21.build_key_stub_v21(), KEY_STUB_OFF, KEY_STUB_MAX),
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
        "glyph_count": n_glyphs,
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
    print(f"BUILT NOVA v3 ZH: {OUT} ({PLUGIN_SIZE} B) glyphs={n_glyphs} sha256={sha}")
    for k, v in budget.items():
        print(f"  {k:<12}: {v['len']:5d} / {v['max']:5d} B (free {v['free']})")


if __name__ == "__main__":
    main()
