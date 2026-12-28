#!/usr/bin/env python3
"""G95 NOVA v2 中文版 — 完整 6 大分区全中文菜单 (16x16 点阵中文字库 + 8x16 半角字符)
+ 24 款富士胶片 + 机内实时 Strength (10-100%) & 对比度 (-2..+2)
+ 4K 125/150/200 Mbps 硬件解锁 + 29:59 录制时限解除 + A:\\G95CFG.BIN 自动记忆。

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

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v2_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "nova_v2_zh_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT

# ---- Reuse all verified firmware addresses & state layout from V2 ----
KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE, MUTE_MASK = (
    V2.KEY_SITE, V2.KEY_ORIG, V2.KEY_TARGET, V2.KEY_STATE, V2.MUTE_MASK)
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
STATE_MAGIC, CFG_MAGIC, CFG_XOR, STATE_BYTES = (
    V2.STATE_MAGIC, V2.CFG_MAGIC, V2.CFG_XOR, V2.STATE_BYTES)

# ---- Plugin binary layout (with 7 KiB 16x16 CJK font bank) ----
INST_OFF, INST_MAX = 0x0020, 0x03E0
FS_WRITE_OFF, FS_WRITE_MAX = 0x0400, 0x00C0
CFG_READ_OFF, CFG_READ_MAX = 0x04C0, 0x00E0
SYNC_OFF, SYNC_MAX = 0x05A0, 0x0120
HELPER_OFF, HELPER_MAX = 0x06C0, 0x0020
PATHS_OFF, PATHS_MAX = 0x06E0, 0x0040
TRAMP_OFF, TRAMP_MAX = 0x0720, 0x0040
SWAP_OFF, SWAP_MAX = 0x0760, 0x0120
TEXT_OFF, TEXT_MAX = 0x0880, 0x0160
DRAW_OFF, DRAW_MAX = 0x09E0, 0x0620
REDRAW_OFF, REDRAW_MAX = 0x1000, 0x0120
ERASE_OFF, ERASE_MAX = 0x1120, 0x0120
VID_APPLY_OFF, VID_APPLY_MAX = 0x1240, 0x0180
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = 0x13C0, 0x0030
STILL_TRAMP_OFF, STILL_TRAMP_MAX = 0x13F0, 0x0030
LUT_STUB_OFF, LUT_STUB_MAX = 0x1420, 0x0320
KEY_STUB_OFF, KEY_STUB_MAX = 0x1740, 0x0600
WIDTH_OFF, WIDTH_MAX = 0x1D40, 0x0100          # 256 B glyph width table (8 or 16)
FONT_OFF, FONT_MAX = 0x1E40, 0x2000            # up to 256 glyphs * 32 B = 8192 B
DATA_OFF, DATA_MAX = 0x3E40, 0x0BC0            # strings + pointer tables
ID_LUT_OFF = 0x4A00
TABLE_BYTES = 2916
FILM_COUNT = 24
FILMS_OFF = ID_LUT_OFF + TABLE_BYTES           # 0x5564
PLUGIN_SIZE = FILMS_OFF + FILM_COUNT * TABLE_BYTES  # 0x166C4 (91,844 B)

WORK_LUT_VA = PLUGIN_LOAD + 0x17000            # 0x847E7000 (2916 B)
STOCK_BUF_VA = PLUGIN_LOAD + 0x18000           # 0x847E8000 (2 * 0xB78 = 5872 B)
SECTION_BYTES = 0xB78
SECTION_WORDS = SECTION_BYTES // 4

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
DRAW_VA = PLUGIN_LOAD + DRAW_OFF
REDRAW_VA = PLUGIN_LOAD + REDRAW_OFF
ERASE_VA = PLUGIN_LOAD + ERASE_OFF
VID_APPLY_VA = PLUGIN_LOAD + VID_APPLY_OFF
LIVE_TRAMP_VA = PLUGIN_LOAD + LIVE_TRAMP_OFF
STILL_TRAMP_VA = PLUGIN_LOAD + STILL_TRAMP_OFF
LUT_STUB_VA = PLUGIN_LOAD + LUT_STUB_OFF
KEY_STUB_VA = PLUGIN_LOAD + KEY_STUB_OFF
WIDTH_VA = PLUGIN_LOAD + WIDTH_OFF
FONT_VA = PLUGIN_LOAD + FONT_OFF
DATA_VA = PLUGIN_LOAD + DATA_OFF
ID_LUT_VA = PLUGIN_LOAD + ID_LUT_OFF
FILMS_VA = PLUGIN_LOAD + FILMS_OFF

# Screen geometry (640x480 box centered on 1024x768)
PANEL_W, PANEL_H, PANEL_STRIDE = 1024, 768, 4096
BOX_X, BOX_Y, BOX_W, BOX_H = 192, 144, 640, 480
BORDER = 4
HDR_Y, HDR_H = 148, 48
ROW_X, ROW_Y0, ROW_W, ROW_H, ROW_DY = 216, 206, 592, 50, 58
MARK_X, MARK_W = 216, 6
TEXT_X, VAL_X = 236, 440
FOOTER_X, FOOTER_Y = 216, 592
BOX_BYTE_OFF = BOX_Y * PANEL_STRIDE
BOX_BYTE_LEN = BOX_H * PANEL_STRIDE

COL_BG = 0x101420FF
COL_HDR = 0x1A2B4CFF
COL_WHITE = 0xFFFFFFFF
COL_BAR = 0x202430FF
COL_BAR_SEL = 0x385888FF

# ---- 24 Curated Fuji Films (Chinese labels + proper film names) ----
FILMS_ZH = [
    ("富士 Velvia 50",      122, 7),
    ("富士 Provia 100F",    116, 7),
    ("经典正片 Cl.Chrome",   276, 7),
    ("经典负片 Cl.Neg",      313, 7),
    ("黑白 Acros 100",       289, 5),
    ("电影 Eterna",          318, 7),
    ("柔和 Astia 100F",      113, 7),
    ("富士 Pro 400H",         32, 7),
    ("富士 Pro 160C",         28, 7),
    ("富士 Pro 800Z",         36, 7),
    ("富士 Reala 100",        19, 7),
    ("Superia 100",          71, 7),
    ("Superia 200",          17, 7),
    ("Superia 400",          79, 7),
    ("Superia 800",          83, 7),
    ("Superia 1600",         18, 7),
    ("X-TRA 800",            20, 7),
    ("富士 Velvia 100",      324, 7),
    ("Provia 400F",         117, 7),
    ("Provia 400X",         118, 7),
    ("Sensia 100",          119, 7),
    ("黑白 Neopan 1600",     288, 5),
    ("电影 Fuji 3513",       141, 7),
    ("负冲 X-Pro 200S",      120, 7),
]
assert len(FILMS_ZH) == FILM_COUNT


class _GLYPHMETRICS(ctypes.Structure):
    _fields_ = [("gmBlackBoxX", wintypes.UINT), ("gmBlackBoxY", wintypes.UINT),
                ("gmptGlyphOriginX", wintypes.LONG), ("gmptGlyphOriginY", wintypes.LONG),
                ("gmCellIncX", ctypes.c_short), ("gmCellIncY", ctypes.c_short)]


class _MAT2(ctypes.Structure):
    _fields_ = [("eM11", ctypes.c_int32), ("eM12", ctypes.c_int32),
                ("eM21", ctypes.c_int32), ("eM22", ctypes.c_int32)]


def render_simsun_16(chars: list[str]) -> tuple[bytes, bytes]:
    """Extract pixel-perfect 16x16 (Chinese) & 8x16 (ASCII) 1-bit bitmaps via Windows GDI SimSun."""
    gdi32 = ctypes.windll.gdi32
    hdc = gdi32.CreateCompatibleDC(0)
    hfont = gdi32.CreateFontW(-16, 0, 0, 0, 400, 0, 0, 0, 134, 0, 0, 3, 0, "SimSun")
    gdi32.SelectObject(hdc, hfont)
    mat = _MAT2(0x10000, 0, 0, 0x10000)

    widths = bytearray(256)
    font_buf = bytearray(256 * 32)
    assert len(chars) <= 254, f"Too many unique glyphs ({len(chars)} > 254)"

    for idx, ch in enumerate(chars, start=1):
        is_wide = ord(ch) > 0x7F
        w = 16 if is_wide else 8
        widths[idx] = w
        if ch == " ":
            continue
        gm = _GLYPHMETRICS()
        sz = gdi32.GetGlyphOutlineW(hdc, ord(ch), 1, ctypes.byref(gm), 0, None, ctypes.byref(mat))
        rows = [0] * 16
        if 0 < sz < 1024:
            buf = (ctypes.c_ubyte * sz)()
            gdi32.GetGlyphOutlineW(hdc, ord(ch), 1, ctypes.byref(gm), sz, buf, ctypes.byref(mat))
            stride = ((gm.gmBlackBoxX + 31) // 32) * 4
            y0 = 14 - gm.gmptGlyphOriginY
            x0 = gm.gmptGlyphOriginX
            for r in range(gm.gmBlackBoxY):
                yy = y0 + r
                if 0 <= yy < 16:
                    val = 0
                    for c in range(gm.gmBlackBoxX):
                        xx = x0 + c
                        if 0 <= xx < w:
                            if buf[r * stride + (c >> 3)] & (0x80 >> (c & 7)):
                                val |= (0x8000 >> xx)
                    rows[yy] = val
        base = idx * 32
        for r, val in enumerate(rows):
            struct.pack_into("<H", font_buf, base + r * 2, val)

    gdi32.DeleteObject(hfont)
    gdi32.DeleteDC(hdc)
    return bytes(widths), bytes(font_buf)


def build_zh_strings_and_font() -> tuple[bytes, bytes, bytes, dict[str, int], int]:
    """Collect all Chinese/ASCII strings, build unified 1-byte glyph table, and pack DATA_VA."""
    raw_strings = {
        # Page titles
        "hdr0": "G95 NOVA 主菜单",
        "hdr1": "1. 胶片与色彩",
        "hdr2": "2. 视频性能解锁",
        "hdr3": "3. 构图与叠加层",
        "hdr4": "4. 曝光与对焦",
        "hdr5": "5. 工具与系统",
        "hdr6": "选择胶片 (共24款)",
        # Footers (scale=1 -> 16px tall, fits cleanly)
        "ftr_home": "上下:选择  右:进入  左/AF-AE:退出",
        "ftr_sub":  "上下:选行  左右:调节  左:返回  AF-AE:退出",
        "ftr_pick": "上下:切换  右:+5翻页  左:返回  AF-AE:退出",
        # Home rows (6)
        "h0": "1. 胶片与色彩        >",
        "h1": "2. 视频性能解锁      >",
        "h2": "3. 构图与叠加层      >",
        "h3": "4. 曝光与对焦        >",
        "h4": "5. 工具与系统        >",
        "h5": "6. 退出菜单",
        # Page 1: Film & Color
        "f0": "胶片开关 :",
        "f1": "选择胶片 :",
        "f2": "胶片强度 :",
        "f3": "对比度   :",
        "f4": "色彩模式 :",
        # Page 2: Video Unlock
        "v0": "4K 码率  :",
        "v1": "录制时长 :",
        "v2": "Open Gate: 待开发 (3328x2496)",
        "v3": "隐藏画质 : 待开发 (FHD 200M)",
        "v4": "同步扫描 : 待开发 (0.1Hz)",
        # Page 3: Overlays
        "o0": "画幅参考 : 待开发 (2.39/16:9)",
        "o1": "安全框   : 待开发 (90%/80%)",
        "o2": "录制红框 : 待开发",
        "o3": "夜间红屏 : 待开发",
        "o4": "返回主菜单 <",
        # Page 4: Expo & Focus
        "e0": "M档曝补  : 待开发",
        "e1": "最低快门 : 待开发",
        "e2": "ISO 限制 : 待开发",
        "e3": "对焦点放大: 待开发",
        "e4": "自定义Fn : 待开发",
        # Page 5: Tools & Sys
        "t0": "自动记忆 : 已开启 (G95CFG)",
        "t1": "恢复默认 : 按右键重置全部",
        "t2": "快门次数 : 待开发",
        "t3": "USB摄像头: 待开发 (1080p)",
        "t4": "关于本机 : G95 V1.2 / NOVA2",
        # Values
        "off": "关",
        "on": "开",
        "m0": "自动",
        "m1": "全通道",
        "m2": "仅色度",
        "c0": "-2", "c1": "-1", "c2": "0", "c3": "+1", "c4": "+2",
        "r0": "原厂 100M", "r1": "125 Mbps", "r2": "150 Mbps", "r3": "200 Mbps",
        "lim0": "原厂 29:59",
        "lim1": "无限制",
    }
    for k in range(11):
        raw_strings[f"str_{k}"] = f"{k * 10}%"
    for i, (name, _, _) in enumerate(FILMS_ZH):
        raw_strings[f"film_{i}"] = name

    # Build deterministic unique glyph list
    seen: dict[str, int] = {}
    chars: list[str] = []
    for text in raw_strings.values():
        for ch in text:
            if ch not in seen:
                seen[ch] = len(chars) + 1
                chars.append(ch)

    widths, font_bytes = render_simsun_16(chars)

    buf = bytearray()
    sym: dict[str, int] = {}
    for k, text in raw_strings.items():
        sym[k] = DATA_VA + len(buf)
        buf.extend(bytes(seen[ch] for ch in text) + b"\x00")

    while len(buf) & 3:
        buf.append(0)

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
    for _, _, fl in FILMS_ZH:
        buf.append(fl)
    while len(buf) & 3:
        buf.append(0)

    assert len(buf) <= DATA_MAX, (len(buf), DATA_MAX)
    return widths, font_bytes, bytes(buf), sym, len(chars)


def build_text_zh() -> bytes:
    """Unified 16x16 Chinese + 8x16 ASCII renderer:
       r0=dst, r1=stride, r2=glyph_id_str, r3=scale (1 or 2)."""
    src = [
        "push {r4-r11, lr}",
        "mov r5, r0",                      # cell dst
        "mov r6, r1",                      # stride
        "mov r4, r2",                      # str ptr
        "mov r8, r3",                      # scale (1 or 2)
        *S.mm("r9", FONT_VA),
        "movs r10, #0", "subs r10, #1",    # 0xFFFFFFFF white
        "tz_char:",
        "ldrb r0, [r4], #1",
        "cmp r0, #0", "beq tz_done",
        # Load glyph width (8 or 16) from WIDTH_VA[r0]
        *S.mm("r1", WIDTH_VA),
        "ldrb r1, [r1, r0]",               # r1 = width (8 or 16)
        "push {r1}",                       # [sp] = glyph width
        # Glyph bitmap ptr = FONT_VA + r0 * 32
        "lsls r0, r0, #5",
        "add r7, r9, r0",
        "mov r11, r5",                     # scanline ptr
        "movs r14, #16",                   # 16 rows
        "tz_row:",
        "ldrh r12, [r7], #2",              # 16-bit row bitmap (bit15 = leftmost)
        "mov r1, r8",                      # dy = scale
        "tz_dy:",
        "lsls r2, r12, #16",               # bit31 = leftmost pixel
        "mov r3, r11",
        "ldr r0, [sp]",                    # cols = width (8 or 16)
        "tz_dx:",
        "lsls r2, r2, #1",
        "bcc tz_skip",
        "cmp r8, #1", "beq tz_px1",
        "str r10, [r3], #4",
        "tz_px1:",
        "str r10, [r3], #4",
        "b tz_nc",
        "tz_skip:",
        "add r3, r3, r8, lsl #2",
        "tz_nc:",
        "subs r0, #1", "bne tz_dx",
        "add r11, r11, r6",
        "subs r1, #1", "bne tz_dy",
        "subs r14, #1", "bne tz_row",
        # Advance cell X by width * scale * 4 bytes
        "pop {r0}",
        "mul r0, r8",
        "add r5, r5, r0, lsl #2",
        "b tz_char",
        "tz_done:",
        "pop {r4-r11, pc}",
    ]
    return S.assemble(src, TEXT_VA, "text_zh")


def build_draw_zh(sym: dict[str, int]) -> bytes:
    """7-page Chinese NOVA v2 renderer: headers/rows at scale=2 (32px), footer at scale=1 (16px)."""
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

    src = ["push {r4-r11, lr}", "mov r9, r0", "mov r10, r1", *S.mm("r11", STATE_VA)]
    src += rect(BOX_X, BOX_Y, BOX_W, BOX_H, COL_BG)
    src += rect(BOX_X + BORDER, HDR_Y, BOX_W - 2 * BORDER, HDR_H, COL_HDR)
    src += rect(BOX_X, BOX_Y, BOX_W, BORDER, COL_WHITE)
    src += rect(BOX_X, BOX_Y + BOX_H - BORDER, BOX_W, BORDER, COL_WHITE)
    src += rect(BOX_X, BOX_Y, BORDER, BOX_H, COL_WHITE)
    src += rect(BOX_X + BOX_W - BORDER, BOX_Y, BORDER, BOX_H, COL_WHITE)

    src += [
        # Header at scale=2 (32px tall, centered in 48px bar -> +8px)
        "ldr r0, [r11, #%d]" % V2.S_PAGE, *S.mm("r2", sym["hdr_ptrs"]),
        "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        *S.mm("r0", HDR_Y + 8), "mul r0, r10",
        *S.mm("r1", TEXT_X * 4), "add r0, r0, r1", "add r0, r9, r0",
        "mov r1, r10", "movs r3, #2", f"bl #{TEXT_VA:#x}",
        # Footer at scale=1 (16px tall)
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #0", "beq ft_0", "cmp r0, #6", "beq ft_6",
        *S.mm("r2", sym["ftr_sub"]), "b ft_go",
        "ft_0:", *S.mm("r2", sym["ftr_home"]), "b ft_go",
        "ft_6:", *S.mm("r2", sym["ftr_pick"]),
        "ft_go:",
        *S.mm("r0", FOOTER_Y), "mul r0, r10",
        *S.mm("r1", FOOTER_X * 4), "add r0, r0, r1", "add r0, r9, r0",
        "mov r1, r10", "movs r3, #1", f"bl #{TEXT_VA:#x}",
        # Row loop
        "movs r8, #0",
        "rlp:",
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #6", "beq sel_p6",
        "ldr r1, [r11, #%d]" % V2.S_ROW, "cmp r8, r1", "b sel_c",
        "sel_p6:",
        "ldr r0, [r11, #%d]" % V2.S_SCROLL, "add r0, r0, r8",
        "ldr r1, [r11, #%d]" % V2.S_FILM, "cmp r0, r1",
        "sel_c:",
        "bne bu", *S.mm("r4", COL_BAR_SEL), "b bd",
        "bu:", *S.mm("r4", COL_BAR),
        "bd:",
        "mov r0, r8", "movs r1, #%d" % ROW_DY, "mul r0, r1",
        "adds r0, #%d" % ROW_Y0, "mul r0, r10",
        *S.mm("r1", ROW_X * 4), "add r0, r0, r1", "add r5, r9, r0",
        *S.mm("r7", ROW_H),
    ]
    src += band("db", ROW_W)
    src += [
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #6", "beq mk6",
        "ldr r1, [r11, #%d]" % V2.S_ROW, "cmp r8, r1", "bne rtxt", "b mkg",
        "mk6:",
        "ldr r0, [r11, #%d]" % V2.S_SCROLL, "add r0, r0, r8",
        "ldr r1, [r11, #%d]" % V2.S_FILM, "cmp r0, r1", "bne rtxt",
        "mkg:",
        "mov r0, r8", "movs r1, #%d" % ROW_DY, "mul r0, r1",
        "adds r0, #%d" % ROW_Y0, "mul r0, r10",
        *S.mm("r1", MARK_X * 4), "add r0, r0, r1", "add r5, r9, r0",
        *S.mm("r4", COL_WHITE), *S.mm("r7", ROW_H),
    ]
    src += band("dm", MARK_W)
    src += [
        "rtxt:",
        # 32px text centered in 50px row bar -> +9px
        "mov r0, r8", "movs r1, #%d" % ROW_DY, "mul r0, r1",
        "adds r0, #%d" % (ROW_Y0 + 9), "mul r0, r10", "mov r6, r0",
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #0", "beq lp0",
        "cmp r0, #1", "beq lp1",
        "cmp r0, #2", "beq lp2",
        "cmp r0, #3", "beq lp3",
        "cmp r0, #4", "beq lp4",
        "cmp r0, #5", "beq lp5",
        # Page 6: 24-film picker
        "ldr r0, [r11, #%d]" % V2.S_SCROLL, "add r0, r0, r8",
        *S.mm("r2", sym["film_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        "b draw_lbl_only",
        "lp0:", *S.mm("r2", sym["home_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]", "b draw_lbl_only",
        "lp3:", *S.mm("r2", sym["ovl_row_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]", "b draw_lbl_only",
        "lp4:", *S.mm("r2", sym["exp_row_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]", "b draw_lbl_only",
        "lp5:", *S.mm("r2", sym["tls_row_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]", "b draw_lbl_only",
        # Page 1: Film & Color
        "lp1:",
        *S.mm("r2", sym["film_row_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]",
        *S.mm("r1", TEXT_X * 4), "add r0, r6, r1", "add r0, r9, r0",
        "mov r1, r10", "movs r3, #2", f"bl #{TEXT_VA:#x}",
        "cmp r8, #0", "beq v1_0", "cmp r8, #1", "beq v1_1",
        "cmp r8, #2", "beq v1_2", "cmp r8, #3", "beq v1_3",
        "ldr r0, [r11, #%d]" % V2.S_FMODE, *S.mm("r2", sym["mode_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b draw_val",
        "v1_0:", "ldr r0, [r11, #%d]" % V2.S_LUT_ON, "cmp r0, #0", "bne v1_on",
        *S.mm("r2", sym["off"]), "b draw_val",
        "v1_on:", *S.mm("r2", sym["on"]), "b draw_val",
        "v1_1:", "ldr r0, [r11, #%d]" % V2.S_FILM, *S.mm("r2", sym["film_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b draw_val",
        "v1_2:", "ldr r0, [r11, #%d]" % V2.S_STRENGTH, *S.mm("r2", sym["str_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b draw_val",
        "v1_3:", "ldr r0, [r11, #%d]" % V2.S_CONTRAST, *S.mm("r2", sym["con_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b draw_val",
        # Page 2: Video Unlock
        "lp2:",
        *S.mm("r2", sym["vid_row_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]",
        *S.mm("r1", TEXT_X * 4), "add r0, r6, r1", "add r0, r9, r0",
        "mov r1, r10", "movs r3, #2", f"bl #{TEXT_VA:#x}",
        "cmp r8, #0", "beq v2_0", "cmp r8, #1", "beq v2_1", "b nr",
        "v2_0:", "ldr r0, [r11, #%d]" % V2.S_VID_RATE, *S.mm("r2", sym["rate_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b draw_val",
        "v2_1:", "ldr r0, [r11, #%d]" % V2.S_VID_UNLIM, "cmp r0, #0", "bne v2_un",
        *S.mm("r2", sym["lim0"]), "b draw_val",
        "v2_un:", *S.mm("r2", sym["lim1"]), "b draw_val",
        "draw_lbl_only:",
        *S.mm("r1", TEXT_X * 4), "add r0, r6, r1", "add r0, r9, r0",
        "mov r1, r10", "movs r3, #2", f"bl #{TEXT_VA:#x}", "b nr",
        "draw_val:",
        *S.mm("r1", VAL_X * 4), "add r0, r6, r1", "add r0, r9, r0",
        "mov r1, r10", "movs r3, #2", f"bl #{TEXT_VA:#x}",
        "nr:",
        "adds r8, #1",
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #0", "bne lim5",
        "cmp r8, #6", "blt rlp", "b dr_done",
        "lim5:", "cmp r8, #5", "blt rlp",
        "dr_done:", "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, DRAW_VA, "draw_v2_zh"),
        DRAW_VA, [TEXT_VA] * 6)


def _sync_v2_vas() -> None:
    """Point V2 module VA constants to our ZH layout before reusing V2 builders."""
    for name in ("INST_VA", "FS_WRITE_VA", "CFG_READ_VA", "SYNC_VA", "HELPER_VA",
                 "PATH_LOG_VA", "PATH_CFG_VA", "TRAMP_VA", "SWAP_VA", "TEXT_VA",
                 "DRAW_VA", "REDRAW_VA", "ERASE_VA", "VID_APPLY_VA",
                 "LIVE_TRAMP_VA", "STILL_TRAMP_VA", "LUT_STUB_VA", "KEY_STUB_VA",
                 "FONT_VA", "DATA_VA", "ID_LUT_VA", "FILMS_VA",
                 "WORK_LUT_VA", "STOCK_BUF_VA", "PLUGIN_SIZE"):
        setattr(V2, name, globals()[name])


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    _sync_v2_vas()
    assert PLUGIN_LOAD + PLUGIN_SIZE <= WORK_LUT_VA
    assert WORK_LUT_VA + TABLE_BYTES <= STOCK_BUF_VA
    assert STOCK_BUF_VA + 2 * SECTION_BYTES <= 0x847F0000
    assert STATE_VA + STATE_BYTES <= GUARD_VA

    new_key = struct.unpack("<I", S.assemble([f"bl #{KEY_STUB_VA:#x}"], KEY_SITE, "k"))[0]
    new_fb = struct.unpack("<I", S.assemble([f"b.w #{TRAMP_VA:#x}"], FUNNEL_SITE, "f"))[0]
    new_live = struct.unpack("<I", S.assemble([f"bl #{LIVE_TRAMP_VA:#x}"], LIVE_HOOK, "l"))[0]
    new_still = struct.unpack("<I", S.assemble([f"b.w #{STILL_TRAMP_VA:#x}"], STILL_HOOK, "s"))[0]

    widths, font_bytes, data_sec, sym, n_glyphs = build_zh_strings_and_font()
    parts = [
        ("installer", V2.build_installer(new_key, new_fb, new_live, new_still), INST_OFF, INST_MAX),
        ("fs_write", V2.build_fs_write(), FS_WRITE_OFF, FS_WRITE_MAX),
        ("cfg_read", V2.build_cfg_read(), CFG_READ_OFF, CFG_READ_MAX),
        ("sync", V2.build_sync(), SYNC_OFF, SYNC_MAX),
        ("helper", V2.build_helper(), HELPER_OFF, HELPER_MAX),
        ("tramp", V2.build_tramp(), TRAMP_OFF, TRAMP_MAX),
        ("swap", V2.build_swap(), SWAP_OFF, SWAP_MAX),
        ("text_zh", build_text_zh(), TEXT_OFF, TEXT_MAX),
        ("draw_zh", build_draw_zh(sym), DRAW_OFF, DRAW_MAX),
        ("redraw", V2.build_redraw_now(), REDRAW_OFF, REDRAW_MAX),
        ("erase", V2.build_erase_now(), ERASE_OFF, ERASE_MAX),
        ("vid_apply", V2.build_vid_apply(sym), VID_APPLY_OFF, VID_APPLY_MAX),
        ("live_tramp", V2.build_lut_tramp(LIVE_TRAMP_VA, "lt"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V2.build_lut_tramp(STILL_TRAMP_VA, "st"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub", V2.build_lut_stub(sym), LUT_STUB_OFF, LUT_STUB_MAX),
        ("key_stub", V2.build_key_stub(), KEY_STUB_OFF, KEY_STUB_MAX),
        ("widths", widths, WIDTH_OFF, WIDTH_MAX),
        ("font_zh", font_bytes, FONT_OFF, FONT_MAX),
        ("data", data_sec, DATA_OFF, DATA_MAX),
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
    for i, (_, idx, _) in enumerate(FILMS_ZH):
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
        "video_unlock": {
            "enc_4k_entries": [hex(x) for x in ENC_4K_RTS],
            "rec_limit_site": hex(REC_LIMIT_SITE),
        },
        "budget": budget,
    }
    with open(REPORT, "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=2)
    print(f"BUILT NOVA v2 ZH: {OUT} ({PLUGIN_SIZE} B) glyphs={n_glyphs} sha256={sha}")
    for k, v in budget.items():
        print(f"  {k:<12}: {v['len']:4d} / {v['max']:4d} B (free {v['free']})")


if __name__ == "__main__":
    main()
