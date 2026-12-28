#!/usr/bin/env python3
"""G95 NOVA v2.1 中文版 — 修复菜单触发不稳定 + 新增右侧滚动条与页头精确序号 (01/24)。

New file (AGENTS rule 13: never overwrite previous builders/snapshots).

Fixes vs v2.0 ZH (fd5dfb40):
  1. 彻底移除易失步的伪 `in_playback` 翻转标志：
     此前半按快门退出回放时，软件标志仍停在 1，导致下次进回放反而被翻转成 0 而弹不出菜单。
     现在 **AF/AE 键随时 100% 稳定开关菜单**（无论拍摄还是回放界面），并在开关瞬间同步屏蔽
     `0x400`（AF/AE 位），不触发原厂曝光锁。
  2. 页头右上角新增**精确序号指示**：主页显示 `1/6..6/6`，子页显示 `1/5..5/5`，
     24 款胶片页显示 `01/24..24/24`。
  3. 列表右侧新增**可视化滚动条**（轨道 + 高亮滑块），一眼看出当前位置及是否到达底部。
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

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v2_1_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "nova_v2_1_zh_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT

# ---- Verified firmware addresses ----
KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = (
    V2.KEY_SITE, V2.KEY_ORIG, V2.KEY_TARGET, V2.KEY_STATE)
MUTE_MASK = 0x40F                              # Left|Right|Up|Down (0x0F) + AF/AE (0x400)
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
STATE_MAGIC = 0x4E4F5633                       # 'NOV3' (clean init for v2.1)
CFG_MAGIC, CFG_XOR, STATE_BYTES = V2.CFG_MAGIC, V2.CFG_XOR, V2.STATE_BYTES

# ---- Plugin binary layout ----
INST_OFF, INST_MAX = 0x0020, 0x03E0
FS_WRITE_OFF, FS_WRITE_MAX = 0x0400, 0x00C0
CFG_READ_OFF, CFG_READ_MAX = 0x04C0, 0x00E0
SYNC_OFF, SYNC_MAX = 0x05A0, 0x0120
HELPER_OFF, HELPER_MAX = 0x06C0, 0x0020
PATHS_OFF, PATHS_MAX = 0x06E0, 0x0040
TRAMP_OFF, TRAMP_MAX = 0x0720, 0x0040
SWAP_OFF, SWAP_MAX = 0x0760, 0x0120
TEXT_OFF, TEXT_MAX = 0x0880, 0x0160
DRAW_OFF, DRAW_MAX = 0x09E0, 0x0820            # extra room for counter + scrollbar
REDRAW_OFF, REDRAW_MAX = 0x1200, 0x0120
ERASE_OFF, ERASE_MAX = 0x1320, 0x0120
VID_APPLY_OFF, VID_APPLY_MAX = 0x1440, 0x0180
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = 0x15C0, 0x0030
STILL_TRAMP_OFF, STILL_TRAMP_MAX = 0x15F0, 0x0030
LUT_STUB_OFF, LUT_STUB_MAX = 0x1620, 0x0320
KEY_STUB_OFF, KEY_STUB_MAX = 0x1940, 0x0600
WIDTH_OFF, WIDTH_MAX = 0x1F40, 0x0100
FONT_OFF, FONT_MAX = 0x2040, 0x2000
DATA_OFF, DATA_MAX = 0x4040, 0x0DC0            # extra room for 01/24..24/24 strings
ID_LUT_OFF = 0x4E00
TABLE_BYTES = 2916
FILM_COUNT = 24
FILMS_OFF = ID_LUT_OFF + TABLE_BYTES           # 0x5964
PLUGIN_SIZE = FILMS_OFF + FILM_COUNT * TABLE_BYTES  # 0x16AC4 (92,868 B)

WORK_LUT_VA = PLUGIN_LOAD + 0x17000
STOCK_BUF_VA = PLUGIN_LOAD + 0x18000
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

# Screen geometry (640x480 box centered on 1024x768, with right scrollbar!)
PANEL_W, PANEL_H, PANEL_STRIDE = 1024, 768, 4096
BOX_X, BOX_Y, BOX_W, BOX_H = 192, 144, 640, 480
BORDER = 4
HDR_Y, HDR_H = 148, 48
ROW_X, ROW_Y0, ROW_W, ROW_H, ROW_DY = 216, 206, 568, 50, 58  # 568px leaves 24px for scrollbar
MARK_X, MARK_W = 216, 6
TEXT_X, VAL_X = 236, 432
CNT_X = 720                                    # top-right counter "01/24" / "1/6"
SB_X, SB_Y, SB_W, SB_H = 796, 206, 12, 282     # right-side scrollbar track
FOOTER_X, FOOTER_Y = 216, 592
BOX_BYTE_OFF = BOX_Y * PANEL_STRIDE
BOX_BYTE_LEN = BOX_H * PANEL_STRIDE

COL_BG = 0x101420FF
COL_HDR = 0x1A2B4CFF
COL_WHITE = 0xFFFFFFFF
COL_BAR = 0x202430FF
COL_BAR_SEL = 0x385888FF
COL_SB_TRACK = 0x283248FF
COL_SB_THUMB = 0x80C8FFFF


def build_v21_strings_and_font() -> tuple[bytes, bytes, bytes, dict[str, int], int]:
    raw_strings = {
        "hdr0": "G95 NOVA 主菜单",
        "hdr1": "1. 胶片与色彩",
        "hdr2": "2. 视频性能解锁",
        "hdr3": "3. 构图与叠加层",
        "hdr4": "4. 曝光与对焦",
        "hdr5": "5. 工具与系统",
        "hdr6": "选择胶片",
        "ftr_home": "上下:选择  右:进入  左/AF-AE:退出",
        "ftr_sub":  "上下:选行  左右:调节  左:返回  AF-AE:退出",
        "ftr_pick": "上下:切换  右:+5翻页  左:返回  AF-AE:退出",
        "h0": "1. 胶片与色彩      >",
        "h1": "2. 视频性能解锁    >",
        "h2": "3. 构图与叠加层    >",
        "h3": "4. 曝光与对焦      >",
        "h4": "5. 工具与系统      >",
        "h5": "6. 退出菜单",
        "f0": "胶片开关 :",
        "f1": "选择胶片 :",
        "f2": "胶片强度 :",
        "f3": "对比度   :",
        "f4": "色彩模式 :",
        "v0": "4K 码率  :",
        "v1": "录制时长 :",
        "v2": "Open Gate: 待开发 (3328x2496)",
        "v3": "隐藏画质 : 待开发 (FHD 200M)",
        "v4": "同步扫描 : 待开发 (0.1Hz)",
        "o0": "画幅参考 : 待开发 (2.39/16:9)",
        "o1": "安全框   : 待开发 (90%/80%)",
        "o2": "录制红框 : 待开发",
        "o3": "夜间红屏 : 待开发",
        "o4": "返回主菜单 <",
        "e0": "M档曝补  : 待开发",
        "e1": "最低快门 : 待开发",
        "e2": "ISO 限制 : 待开发",
        "e3": "对焦点放大: 待开发",
        "e4": "自定义Fn : 待开发",
        "t0": "自动记忆 : 已开启 (G95CFG)",
        "t1": "恢复默认 : 按右键重置全部",
        "t2": "快门次数 : 待开发",
        "t3": "USB摄像头: 待开发 (1080p)",
        "t4": "关于本机 : G95 V1.2 / NOVA",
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
    for i, (name, _, _) in enumerate(ZH.FILMS_ZH):
        raw_strings[f"film_{i}"] = name
    # Exact top-right page counters: 1/6..6/6, 1/5..5/5, 01/24..24/24
    for i in range(6):
        raw_strings[f"cnt6_{i}"] = f" {i + 1}/6 "
    for i in range(5):
        raw_strings[f"cnt5_{i}"] = f" {i + 1}/5 "
    for i in range(24):
        raw_strings[f"cnt24_{i}"] = f"{i + 1:02d}/24"

    seen: dict[str, int] = {}
    chars: list[str] = []
    for text in raw_strings.values():
        for ch in text:
            if ch not in seen:
                seen[ch] = len(chars) + 1
                chars.append(ch)

    widths, font_bytes = ZH.render_simsun_16(chars)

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


def build_draw_v21(sym: dict[str, int]) -> bytes:
    """Chinese NOVA v2.1 renderer with top-right counter (01/24, 1/6, 1/5) + right scrollbar!"""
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
    # Right-side scrollbar track
    src += rect(SB_X, SB_Y, SB_W, SB_H, COL_SB_TRACK)

    # Scrollbar thumb:
    #   Page 0 (6 items): thumb_h = 47, thumb_y = SB_Y + S_ROW * 47
    #   Page 6 (24 items): thumb_h = 52, thumb_y = SB_Y + S_FILM * 10
    #   Pages 1..5 (5 items): thumb_h = 56, thumb_y = SB_Y + S_ROW * 56
    src += [
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #0", "beq sb_p0",
        "cmp r0, #6", "beq sb_p6",
        "ldr r0, [r11, #%d]" % V2.S_ROW, "movs r1, #56", "mul r0, r1",
        "movs r7, #56", "b sb_go",
        "sb_p0:",
        "ldr r0, [r11, #%d]" % V2.S_ROW, "movs r1, #47", "mul r0, r1",
        "movs r7, #47", "b sb_go",
        "sb_p6:",
        "ldr r0, [r11, #%d]" % V2.S_FILM, "movs r1, #10", "mul r0, r1",
        "movs r7, #52",
        "sb_go:",
        "adds r0, #%d" % SB_Y, "mul r0, r10",
        *S.mm("r1", SB_X * 4), "add r0, r0, r1", "add r5, r9, r0",
        *S.mm("r4", COL_SB_THUMB),
    ]
    src += band("dr_sb", SB_W)

    # Header title (left) + Exact item counter (top-right)
    src += [
        "ldr r0, [r11, #%d]" % V2.S_PAGE, *S.mm("r2", sym["hdr_ptrs"]),
        "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        *S.mm("r0", HDR_Y + 8), "mul r0, r10",
        *S.mm("r1", TEXT_X * 4), "add r0, r0, r1", "add r0, r9, r0",
        "mov r1, r10", "movs r3, #2", f"bl #{TEXT_VA:#x}",
        # Counter string
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #0", "beq cn_6",
        "cmp r0, #6", "beq cn_24",
        "ldr r0, [r11, #%d]" % V2.S_ROW, *S.mm("r2", sym["cnt5_ptrs"]), "b cn_go",
        "cn_6:", "ldr r0, [r11, #%d]" % V2.S_ROW, *S.mm("r2", sym["cnt6_ptrs"]), "b cn_go",
        "cn_24:", "ldr r0, [r11, #%d]" % V2.S_FILM, *S.mm("r2", sym["cnt24_ptrs"]),
        "cn_go:",
        "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        *S.mm("r0", HDR_Y + 8), "mul r0, r10",
        *S.mm("r1", CNT_X * 4), "add r0, r0, r1", "add r0, r9, r0",
        "mov r1, r10", "movs r3, #2", f"bl #{TEXT_VA:#x}",
        # Footer hint
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #0", "beq ft_0", "cmp r0, #6", "beq ft_6",
        *S.mm("r2", sym["ftr_sub"]), "b ft_go",
        "ft_0:", *S.mm("r2", sym["ftr_home"]), "b ft_go",
        "ft_6:", *S.mm("r2", sym["ftr_pick"]),
        "ft_go:",
        *S.mm("r0", FOOTER_Y), "mul r0, r10",
        *S.mm("r1", FOOTER_X * 4), "add r0, r0, r1", "add r0, r9, r0",
        "mov r1, r10", "movs r3, #1", f"bl #{TEXT_VA:#x}",
        # Rows loop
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
        "mov r0, r8", "movs r1, #%d" % ROW_DY, "mul r0, r1",
        "adds r0, #%d" % (ROW_Y0 + 9), "mul r0, r10", "mov r6, r0",
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #0", "beq lp0", "cmp r0, #1", "beq lp1",
        "cmp r0, #2", "beq lp2", "cmp r0, #3", "beq lp3",
        "cmp r0, #4", "beq lp4", "cmp r0, #5", "beq lp5",
        "ldr r0, [r11, #%d]" % V2.S_SCROLL, "add r0, r0, r8",
        *S.mm("r2", sym["film_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        "b draw_lbl_only",
        "lp0:", *S.mm("r2", sym["home_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]", "b draw_lbl_only",
        "lp3:", *S.mm("r2", sym["ovl_row_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]", "b draw_lbl_only",
        "lp4:", *S.mm("r2", sym["exp_row_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]", "b draw_lbl_only",
        "lp5:", *S.mm("r2", sym["tls_row_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]", "b draw_lbl_only",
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
        S.assemble(src, DRAW_VA, "draw_v21"),
        DRAW_VA, [TEXT_VA] * 7)


def build_key_stub_v21() -> bytes:
    """100% deterministic AF/AE toggle (NO fragile in_playback flag!) + mutes 0x40F (d-pad + AF/AE)."""
    src = [
        "push {r0-r6, lr}",
        f"bl #{KEY_TARGET:#x}",
        *S.mm("r3", STATE_VA),
        "ldr r0, [r3, #%d]" % V2.S_MAGIC, *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "bne ks_done",
        "ldr r0, [r3, #%d]" % V2.S_SCANS, "adds r0, #1", "str r0, [r3, #%d]" % V2.S_SCANS,
        *S.mm("r4", KEY_STATE),
        "ldr r0, [r4]", "ldr r6, [r3, #%d]" % V2.S_PREV_KEY, "str r0, [r3, #%d]" % V2.S_PREV_KEY,
        "ldr r2, [r4, #0xc]", "ldr r5, [r3, #%d]" % V2.S_PREV_PLAY, "str r2, [r3, #%d]" % V2.S_PREV_PLAY,
        # Playback button while menu is open -> simply close menu cleanly (never toggle fake flag!)
        "tst r2, #0x20", "beq p_ok", "tst r5, #0x20", "bne p_ok",
        "ldr r1, [r3, #%d]" % V2.S_FLAGS, "tst r1, #1", "beq p_ok",
        "bic r1, r1, #1", "orr r1, r1, #4", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "ldr r5, [r3, #%d]" % V2.S_CLOSE, "adds r5, #1", "str r5, [r3, #%d]" % V2.S_CLOSE,
        *S.mm("r5", GUARD_VA), "movs r2, #0", "str r2, [r5]",
        f"bl #{ERASE_VA:#x}",
        "p_ok:",
        # Power switch / mode dial safety while open
        "ldr r1, [r3, #%d]" % V2.S_FLAGS, "tst r1, #1", "beq sw_ok",
        "ldr r2, [r4, #0x30]", "ldr r5, [r3, #%d]" % V2.S_SW30, "cmp r2, r5", "beq sw_ok",
        "bic r1, r1, #5", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "ldr r2, [r3, #%d]" % V2.S_CLOSE, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_CLOSE,
        *S.mm("r5", GUARD_VA), "movs r2, #0", "str r2, [r5]",
        f"bl #{ERASE_VA:#x}", "b ks_done",
        "sw_ok:",
        "bic r5, r0, r6",                  # rising edges
        "ldr r1, [r3, #%d]" % V2.S_FLAGS, "tst r1, #1", "bne is_open",
        # Closed: AF/AE (0x400) ALWAYS opens menu reliably from ANY mode!
        "tst r5, #0x400", "beq chk_mute",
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
        "tst r5, #0x1", "bne go_home", "b move_5",
        # ---- HOME (6 rows) ----
        "k_home:",
        "tst r5, #0x4", "beq kh_dn",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "subs r2, #1", "bge kh_rok", "movs r2, #5",
        "kh_rok:", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "kh_dn:",
        "tst r5, #0x8", "beq kh_lr",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "adds r2, #1", "cmp r2, #6", "blo kh_rok", "movs r2, #0", "b kh_rok",
        "kh_lr:",
        "tst r5, #0x1", "bne do_close",
        "tst r5, #0x2", "beq chk_mute",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "cmp r2, #5", "beq do_close",
        "adds r2, #1", "str r2, [r3, #%d]" % V2.S_PAGE,
        "movs r2, #0", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "move_5:",
        "tst r5, #0x4", "beq m5_dn",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "subs r2, #1", "bge m5_ok", "movs r2, #4",
        "m5_ok:", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "m5_dn:",
        "tst r5, #0x8", "beq chk_mute",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "adds r2, #1", "cmp r2, #5", "blo m5_ok", "movs r2, #0", "b m5_ok",
        # ---- PAGE 1: FILM ----
        "k_film:",
        "tst r5, #0xc", "bne move_5", "tst r5, #0x3", "beq chk_mute",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #0", "beq f_lut", "cmp r2, #1", "beq f_film",
        "cmp r2, #2", "beq f_str", "cmp r2, #3", "beq f_con",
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
        # ---- PAGE 2: VIDEO ----
        "k_vid:",
        "tst r5, #0xc", "bne move_5", "tst r5, #0x3", "beq chk_mute",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #0", "beq v_rate", "cmp r2, #1", "beq v_lim",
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
        # ---- PAGE 5: TOOLS ----
        "k_tls:",
        "tst r5, #0xc", "bne move_5", "tst r5, #0x1", "bne go_home",
        "tst r5, #0x2", "beq chk_mute",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "cmp r2, #1", "bne chk_mute",
        "movs r2, #0",
        "str r2, [r3, #%d]" % V2.S_LUT_ON, "str r2, [r3, #%d]" % V2.S_FILM,
        "str r2, [r3, #%d]" % V2.S_FMODE, "str r2, [r3, #%d]" % V2.S_VID_RATE,
        "str r2, [r3, #%d]" % V2.S_VID_UNLIM,
        "movs r2, #10", "str r2, [r3, #%d]" % V2.S_STRENGTH,
        "movs r2, #2", "str r2, [r3, #%d]" % V2.S_CONTRAST,
        f"bl #{VID_APPLY_VA:#x}", "b dirty_lut",
        # ---- PAGE 6: 24-FILM PICKER ----
        "k_pick:",
        "tst r5, #0x1", "beq kp_up",
        "movs r2, #1", "str r2, [r3, #%d]" % V2.S_PAGE, "b do_rd",
        "kp_up:",
        "tst r5, #0x4", "beq kp_dn",
        "ldr r2, [r3, #%d]" % V2.S_FILM, "subs r2, #1", "bge kp_set", "movs r2, #23", "b kp_set",
        "kp_dn:",
        "tst r5, #0x8", "beq kp_pg",
        "ldr r2, [r3, #%d]" % V2.S_FILM, "adds r2, #1", "cmp r2, #24", "blo kp_set", "movs r2, #0", "b kp_set",
        "kp_pg:",
        "tst r5, #0x2", "beq chk_mute",
        "ldr r2, [r3, #%d]" % V2.S_FILM, "adds r2, #5", "cmp r2, #24", "blo kp_set", "subs r2, #24",
        "kp_set:",
        "str r2, [r3, #%d]" % V2.S_FILM,
        "movs r2, #1", "str r2, [r3, #%d]" % V2.S_LUT_ON,
        "sync_sc:",
        "ldr r2, [r3, #%d]" % V2.S_FILM, "ldr r1, [r3, #%d]" % V2.S_SCROLL,
        "cmp r2, r1", "bge sc_h", "mov r1, r2", "b sc_s",
        "sc_h:", "adds r5, r1, #4", "cmp r2, r5", "ble sc_s", "subs r1, r2, #4",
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
        # ---- MUTEKEY=2: IRQ-locked clear of 0x40F (d-pad + AF/AE) ----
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
        S.assemble(src, KEY_STUB_VA, "nova v2.1 key stub"),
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
    ZH.TEXT_VA = TEXT_VA
    ZH.FONT_VA = FONT_VA
    ZH.WIDTH_VA = WIDTH_VA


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

    widths, font_bytes, data_sec, sym, n_glyphs = build_v21_strings_and_font()
    parts = [
        ("installer", V2.build_installer(new_key, new_fb, new_live, new_still), INST_OFF, INST_MAX),
        ("fs_write", V2.build_fs_write(), FS_WRITE_OFF, FS_WRITE_MAX),
        ("cfg_read", V2.build_cfg_read(), CFG_READ_OFF, CFG_READ_MAX),
        ("sync", V2.build_sync(), SYNC_OFF, SYNC_MAX),
        ("helper", V2.build_helper(), HELPER_OFF, HELPER_MAX),
        ("tramp", V2.build_tramp(), TRAMP_OFF, TRAMP_MAX),
        ("swap", V2.build_swap(), SWAP_OFF, SWAP_MAX),
        ("text_zh", ZH.build_text_zh(), TEXT_OFF, TEXT_MAX),
        ("draw_v21", build_draw_v21(sym), DRAW_OFF, DRAW_MAX),
        ("redraw", V2.build_redraw_now(), REDRAW_OFF, REDRAW_MAX),
        ("erase", V2.build_erase_now(), ERASE_OFF, ERASE_MAX),
        ("vid_apply", V2.build_vid_apply(sym), VID_APPLY_OFF, VID_APPLY_MAX),
        ("live_tramp", V2.build_lut_tramp(LIVE_TRAMP_VA, "lt"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V2.build_lut_tramp(STILL_TRAMP_VA, "st"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub", V2.build_lut_stub(sym), LUT_STUB_OFF, LUT_STUB_MAX),
        ("key_stub", build_key_stub_v21(), KEY_STUB_OFF, KEY_STUB_MAX),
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
    print(f"BUILT NOVA v2.1 ZH: {OUT} ({PLUGIN_SIZE} B) glyphs={n_glyphs} sha256={sha}")
    for k, v in budget.items():
        print(f"  {k:<12}: {v['len']:4d} / {v['max']:4d} B (free {v['free']})")


if __name__ == "__main__":
    main()
