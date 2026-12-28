#!/usr/bin/env python3
"""G95 NOVA v5.0 — External SD-Card LUT Pack (A:\\G95LUTS.BIN) + One-Click 25-Shot ColorChecker Auto-Step Test.

Architecture & Features (Rule 14 + Rule 15 SSOT):
  1. External LUT Pack Loader (A:\\G95LUTS.BIN):
     - On cold boot, installer calls lut_pack_read_v50() to load A:\\G95LUTS.BIN (64 B "G95L" v1 header
       + 24 * 2,916 B tables + 24 flags bytes) directly into FILMS_VA & sym["film_flags"].
     - 100% fail-safe: if A:\\G95LUTS.BIN is absent or invalid, retains the 24 built-in default Fuji looks.
     - Users can now convert ANY community/official .cube LUT via g95_lut_pack.py and update SD card anytime!
  2. One-Click 25-Shot ColorChecker Auto-Step Test (工具与系统 -> 一键色卡测试):
     - Arming sets S_TEST_STEP_B = 1 (Shot 1 = LUT OFF baseline), resets Strength=100%/Contrast=0/Auto,
       and immediately closes NOVA to Live View.
     - Race-free 17-still-call state machine:
         * still_tramp (r1=1): applies current shot's LUT unchanged across all 17 still calls & sets S_TEST_TAKEN_B=1.
         * live_tramp  (r1=0): once camera returns to Live View, sees S_TEST_TAKEN_B==1, clears it, and
           advances S_TEST_STEP_B (1->2..25 -> Film 0..23 -> 26=done/OFF) + bumps S_LUT_VER!
  3. Retains 100% of v4.5: Native Economy/Sleep Timer Keepalive (0x0426FAB8 -> 0x0430076E),
     Save-from-LUT/Video Presets, Half-Press Shutter (0x100) exit, Zero Row-5 residue,
     Dual-buffer instant redraw, 0x0000FFFF Power-Switch fix, V3.WIDTH_VA SSOT sync.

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
import g95_nova_v3_4_zh_build as V34                              # noqa: E402
import g95_nova_v3_5_zh_build as V35                              # noqa: E402
import g95_nova_v4_0_zh_build as V40                              # noqa: E402
import g95_nova_v4_1_zh_build as V41                              # noqa: E402
import g95_nova_v4_2_zh_build as V42                              # noqa: E402
import g95_nova_v4_3_zh_build as V43                              # noqa: E402
import g95_nova_v4_4_zh_build as V44                              # noqa: E402

OUT_DIR = os.path.join(BASE, "archive/old-builds/nova_v5_0_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "nova_v5_0_zh_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT

KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = (
    V44.KEY_SITE, V44.KEY_ORIG, V44.KEY_TARGET, V44.KEY_STATE)
MUTE_MASK, HOLD_SCANS, SW30_MASK, K_HALF, KA_BIT = (
    V44.MUTE_MASK, V44.HOLD_SCANS, V44.SW30_MASK, V44.K_HALF, V44.KA_BIT)
FUNNEL_SITE, FUNNEL_ORIG, FUNNEL_CONT, SCREEN_CTX, EGL_WAIT_CLIENT = (
    V44.FUNNEL_SITE, V44.FUNNEL_ORIG, V44.FUNNEL_CONT, V44.SCREEN_CTX, V44.EGL_WAIT_CLIENT)
LIVE_HOOK, LIVE_ORIG, LIVE_STALE = V44.LIVE_HOOK, V44.LIVE_ORIG, V44.LIVE_STALE
STILL_HOOK, STILL_ORIG, STILL_STALE, LUT_ORIG_RT = (
    V44.STILL_HOOK, V44.STILL_ORIG, V44.STILL_STALE, V44.LUT_ORIG_RT)
UI_HOOK, UI_ORIG, UI_STALE = V44.UI_HOOK, V44.UI_ORIG, V44.UI_STALE
EVENT_HOOK, EVENT_ORIG, EVENT_STALE = V44.EVENT_HOOK, V44.EVENT_ORIG, V44.EVENT_STALE
VIS_SITE, VIS_ORIG, VIS_APPLY, VIS_REAPPLY, LOCK13_ACQ, LOCK13_REL = (
    V44.VIS_SITE, V44.VIS_ORIG, V44.VIS_APPLY, V44.VIS_REAPPLY, V44.LOCK13_ACQ, V44.LOCK13_REL)
ENC_4K_LINKS, ENC_4K_RTS = V44.ENC_4K_LINKS, V44.ENC_4K_RTS
REC_LIMIT_SITE, REC_LIMIT_ORIG, REC_LIMIT_PATCH = (
    V44.REC_LIMIT_SITE, V44.REC_LIMIT_ORIG, V44.REC_LIMIT_PATCH)
FS_PARSE, FS_OPEN, FS_READ, FS_WRITE, FS_CLOSE, FS_FLUSH, DCACHE_CLEAN = (
    V44.FS_PARSE, V44.FS_OPEN, V44.FS_READ, V44.FS_WRITE, V44.FS_CLOSE, V44.FS_FLUSH, V44.DCACHE_CLEAN)
LOWBUF, GUARD_VA, STATE_VA = V44.LOWBUF, V44.GUARD_VA, V44.STATE_VA
STATE_MAGIC = 0x4E563530                       # 'NV50'
CFG_MAGIC, CFG_XOR, CFG_BYTES = V44.CFG_MAGIC, V44.CFG_XOR, V44.CFG_BYTES
LUT_PACK_MAGIC = 0x4C353947                    # 'G95L'
LUT_PACK_HDR_BYTES = 64
LUT_PACK_PAYLOAD_BYTES = 24 * 2916             # 69,984 B
STATE_BYTES = 0x100
PATH_LUTS = b"A:\\G95LUTS.BIN\x00"

S_TRIG, S_HOLD, S_REPLAY, S_REPLAY_KEY, S_PREV_RAW, S_VIS_HITS, S_HOME_ROW, S_PRESETS = (
    V44.S_TRIG, V44.S_HOLD, V44.S_REPLAY, V44.S_REPLAY_KEY, V44.S_PREV_RAW,
    V44.S_VIS_HITS, V44.S_HOME_ROW, V44.S_PRESETS)
# Byte-packed sub-fields at 0xFC..0xFF (stays strictly inside STATE_BYTES = 0x100!)
S_PRE_RET_B = 0xFC                             # u8: 0=Load, 1=Save from Film, 2=Save from Video
S_TEST_STEP_B = 0xFD                           # u8: 0=off, 1=Shot 1 (OFF baseline), 2..25=Shots 2..25 (Film 0..23)
S_TEST_TAKEN_B = 0xFE                          # u8: 1=still photo captured, advance on next live view!
S_EXT_LUTS_B = 0xFF                            # u8: 1=A:\G95LUTS.BIN loaded, 0=built-in fallback

# SSOT Layout (115,396 B total <= 128 KiB)
INST_OFF, INST_MAX = 0x0020, 0x03E0
FS_WRITE_OFF, FS_WRITE_MAX = 0x0400, 0x00C0
CFG_READ_OFF, CFG_READ_MAX = 0x04C0, 0x00E0
SYNC_OFF, SYNC_MAX = 0x05A0, 0x0120
HELPER_OFF, HELPER_MAX = 0x06C0, 0x0020
PATHS_OFF, PATHS_MAX = 0x06E0, 0x0040          # +0x00 log (14B), +0x18 cfg (14B), +0x30 luts (15B)
TRAMP_OFF, TRAMP_MAX = 0x0720, 0x0040
SWAP_OFF, SWAP_MAX = 0x0760, 0x0120
TEXT_OFF, TEXT_MAX = 0x0880, 0x0160
TOGGLE_OFF, TOGGLE_MAX = 0x09E0, 0x00C0
DRAW_OFF, DRAW_MAX = 0x0AA0, 0x0D00            # 3328 B
REDRAW_OFF, REDRAW_MAX = 0x17A0, 0x00D0        # 208 B
ERASE_OFF, ERASE_MAX = 0x1870, 0x00E0          # 224 B
VID_APPLY_OFF, VID_APPLY_MAX = 0x1950, 0x0150  # 336 B
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = 0x1AA0, 0x0030
STILL_TRAMP_OFF, STILL_TRAMP_MAX = 0x1AD0, 0x0030
LUT_STUB_OFF, LUT_STUB_MAX = 0x1B00, 0x0300    # 768 B (includes 25-shot auto-step!)
KEY_STUB_OFF, KEY_STUB_MAX = 0x1E00, 0x0640    # 1600 B
VIS_HOOK_OFF, VIS_HOOK_MAX = 0x2440, 0x0050
VIS_REAP_OFF, VIS_REAP_MAX = 0x2490, 0x0050
LUT_READ_OFF, LUT_READ_MAX = 0x24E0, 0x0120    # 288 B (A:\G95LUTS.BIN external pack loader!)
WIDTH_OFF, WIDTH_MAX = 0x2600, 0x0100
DATA_OFF, DATA_MAX = 0x2700, 0x0D00            # 3328 B (len ~1984, >1300 B free!)
FONT_OFF, FONT_MAX = 0x3400, 0x7200
ID_LUT_OFF, TABLE_BYTES, FILM_COUNT, FILMS_OFF, PLUGIN_SIZE = (
    V44.ID_LUT_OFF, V44.TABLE_BYTES, V44.FILM_COUNT, V44.FILMS_OFF, V44.PLUGIN_SIZE)
WORK_LUT_VA, STOCK_BUF_VA, SECTION_BYTES = V44.WORK_LUT_VA, V44.STOCK_BUF_VA, V44.SECTION_BYTES

INST_VA = PLUGIN_LOAD + INST_OFF
FS_WRITE_VA = PLUGIN_LOAD + FS_WRITE_OFF
CFG_READ_VA = PLUGIN_LOAD + CFG_READ_OFF
SYNC_VA = PLUGIN_LOAD + SYNC_OFF
HELPER_VA = PLUGIN_LOAD + HELPER_OFF
PATH_LOG_VA = PLUGIN_LOAD + PATHS_OFF
PATH_CFG_VA = PLUGIN_LOAD + PATHS_OFF + 0x18
PATH_LUTS_VA = PLUGIN_LOAD + PATHS_OFF + 0x30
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
VIS_HOOK_VA = PLUGIN_LOAD + VIS_HOOK_OFF
VIS_REAP_VA = PLUGIN_LOAD + VIS_REAP_OFF
LUT_READ_VA = PLUGIN_LOAD + LUT_READ_OFF
WIDTH_VA = PLUGIN_LOAD + WIDTH_OFF
DATA_VA = PLUGIN_LOAD + DATA_OFF
FONT_VA = PLUGIN_LOAD + FONT_OFF
ID_LUT_VA = PLUGIN_LOAD + ID_LUT_OFF
FILMS_VA = PLUGIN_LOAD + FILMS_OFF
VIEW_W, VIEW_H, PANEL_STRIDE, ERASE_BYTES, FTR_TXT_Y = (
    V44.VIEW_W, V44.VIEW_H, V44.PANEL_STRIDE, V44.ERASE_BYTES, V44.FTR_TXT_Y)


def build_v50_strings_and_font() -> tuple[bytes, bytes, bytes, dict[str, int], int]:
    raw_strings = {
        "hdr0": "G95 NOVA 主菜单",
        "hdr1": "胶片与色彩",
        "hdr2": "视频性能解锁",
        "hdr3": "构图与叠加层",
        "hdr4": "曝光与对焦",
        "hdr5": "工具与系统",
        "hdr6": "选择胶片",
        "hdr7": "我的预设",
        "hdr7_save": "保存预设",
        "ftr_home": "上下 选择   右/SET 进入   左/快门 关闭",
        "ftr_sub":  "上下 选行   右/SET 调节   左 返回   快门 关闭",
        "ftr_pick": "上下 切换   右/SET +6页   左 返回   快门 关闭",
        "ftr_pre":  "上下 选择   右/SET 开启预设   左 返回",
        "ftr_pres": "上下 选择   右/SET 保存预设   左 返回",
        "h0": "我的预设", "h1": "胶片与色彩", "h2": "视频性能解锁",
        "h3": "构图与叠加层", "h4": "曝光与对焦", "h5": "工具与系统",
        "p0": "预设 1", "p1": "预设 2", "p2": "预设 3",
        "p3": "预设 4", "p4": "预设 5", "p5": "预设 6",
        "empty_slot": "未保存",
        "f0": "胶片开关", "f1": "选择胶片", "f2": "胶片强度", "f3": "对比度", "f4": "色彩模式", "f5": "保存预设",
        "v0": "4K 码率", "v1": "无限录制时长", "v2": "Open Gate 4:3", "v3": "隐藏画质", "v4": "同步扫描", "v5": "保存预设",
        "o0": "画幅参考线", "o1": "安全框", "o2": "录制红框", "o3": "夜间红屏", "o4": "< 返回主菜单",
        "e0": "M档曝光补偿", "e1": "最低快门限制", "e2": "ISO 上下限", "e3": "对焦点放大", "e4": "< 返回主菜单",
        "t0": "呼出快捷键", "t1": "一键色卡测试", "t2": "恢复原厂默认", "t3": "快门次数", "t4": "关于本机", "t5": "< 返回主菜单",
        "tr0": "长按 MENU", "tr1": "长按 DISP.", "tr2": "长按 AF/AE",
        "st_hdr": "实时状态", "st_lut": "胶片模拟", "st_str": "强度 / 对比", "st_4k": "4K 码率", "st_lim": "录制时限",
        "st_on": "已开启", "st_off": "已关闭", "soon": "待开发",
        "rst_go": "按右/SET重置", "about_v": "G95 V5.0", "chev": ">",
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
    assert len(chars) <= 201, f"Glyph budget exceeded: {len(chars)} > 201"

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

    add_ptrs("hdr_ptrs", [f"hdr{i}" for i in range(8)])
    add_ptrs("home_ptrs", [f"h{i}" for i in range(6)])
    add_ptrs("pre_row_ptrs", [f"p{i}" for i in range(6)])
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


def build_lut_pack_read_v50(sym: dict[str, int]) -> bytes:
    """Load external A:\\G95LUTS.BIN (64 B 'G95L' v1 header + 69,984 B 24*2916 tables) into FILMS_VA.
    Returns r0=1 if loaded, r0=0 if absent/invalid (retaining built-in 24 default LUTs safely!)."""
    src = [
        "push {r4-r7, lr}", "sub sp, #0x40",
        *S.mm("r0", PATH_LUTS_VA), "add r1, sp, #0x20", "add r2, sp, #0x24",
        f"bl #{FS_PARSE:#x}", "cmp r0, #0", "bne lr_fail",
        "movs r0, #2", "str r0, [sp]", "movs r0, #0", "str r0, [sp, #4]",
        "ldr r0, [sp, #0x20]", "add r1, sp, #0x08", "ldr r2, [sp, #0x24]", "movs r3, #2",
        f"bl #{FS_OPEN:#x}", "cmp r0, #0", "bne lr_fail",
        # Read 64 B header into LOWBUF
        "movs r0, #0", "str r0, [sp]", "str r0, [sp, #4]",
        "ldr r0, [sp, #0x08]", *S.mm("r1", LOWBUF), "movs r2, #%d" % LUT_PACK_HDR_BYTES, "add r3, sp, #0x0c",
        f"bl #{FS_READ:#x}", "cmp r0, #0", "bne lr_close_fail",
        "ldr r0, [sp, #0x0c]", "cmp r0, #%d" % LUT_PACK_HDR_BYTES, "bne lr_close_fail",
        *S.mm("r4", LOWBUF),
        "ldr r0, [r4, #0]", *S.mm("r1", LUT_PACK_MAGIC), "cmp r0, r1", "bne lr_close_fail",
        "ldr r0, [r4, #4]", "cmp r0, #1", "bne lr_close_fail",
        "ldr r0, [r4, #8]", "cmp r0, #24", "bne lr_close_fail",
        # Read 69,984 B (24 * 2,916 B) directly into FILMS_VA!
        "movs r0, #0", "str r0, [sp]", "str r0, [sp, #4]",
        "ldr r0, [sp, #0x08]", *S.mm("r1", FILMS_VA), *S.mm("r2", LUT_PACK_PAYLOAD_BYTES), "add r3, sp, #0x0c",
        f"bl #{FS_READ:#x}", "mov r5, r0",
        "ldr r0, [sp, #0x08]", "movs r1, #0", f"bl #{FS_CLOSE:#x}",
        "cmp r5, #0", "bne lr_fail",
        "ldr r0, [sp, #0x0c]", *S.mm("r1", LUT_PACK_PAYLOAD_BYTES), "cmp r0, r1", "bne lr_fail",
        # Copy 24 flags bytes from LOWBUF+0x10 into sym["film_flags"]
        "add r6, r4, #0x10", *S.mm("r7", sym["film_flags"]), "movs r0, #24",
        "lr_fl:", "ldrb r1, [r6], #1", "strb r1, [r7], #1", "subs r0, #1", "bne lr_fl",
        *S.mm("r5", STATE_VA), "movs r0, #1", "strb r0, [r5, #%d]" % S_EXT_LUTS_B,
        "b lr_done",
        "lr_close_fail:",
        "ldr r0, [sp, #0x08]", "movs r1, #0", f"bl #{FS_CLOSE:#x}",
        "lr_fail:", "movs r0, #0",
        "lr_done:", "add sp, #0x40", "pop {r4-r7, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, LUT_READ_VA, "lut_pack_read_v50"),
        LUT_READ_VA, [FS_PARSE, FS_OPEN, FS_READ, FS_READ, FS_CLOSE, FS_CLOSE])


def build_installer_v50(new_key: int, new_fb: int, new_live: int, new_still: int, new_vis: int) -> bytes:
    """5-hook fail-closed installer: loads A:\\G95CFG.BIN + external A:\\G95LUTS.BIN on cold boot."""
    src = [
        "push {r4-r11, lr}", "sub sp, #0x20",
        *S.mm("r4", LIVE_HOOK), "ldr r0, [r4]", *S.mm("r1", LIVE_STALE), "cmp r0, r1", "bne rs1",
        *S.mm("r1", LIVE_ORIG), "str r1, [r4]",
        "rs1:", *S.mm("r4", STILL_HOOK), "ldr r0, [r4]", *S.mm("r1", STILL_STALE), "cmp r0, r1", "bne rs2",
        *S.mm("r1", STILL_ORIG), "str r1, [r4]",
        "rs2:", *S.mm("r4", UI_HOOK), "ldr r0, [r4]",
        *S.mm("r1", UI_STALE[0]), "cmp r0, r1", "beq rs2h", *S.mm("r1", UI_STALE[1]), "cmp r0, r1", "bne rs3",
        "rs2h:", *S.mm("r1", UI_ORIG), "str r1, [r4]",
        "rs3:", *S.mm("r4", EVENT_HOOK), "ldr r0, [r4]",
        *S.mm("r1", EVENT_STALE[0]), "cmp r0, r1", "beq rs3h", *S.mm("r1", EVENT_STALE[1]), "cmp r0, r1", "bne stc",
        "rs3h:", *S.mm("r1", EVENT_ORIG), "str r1, [r4]",
        "stc:", *S.mm("r5", STATE_VA),
        "ldr r0, [r5, #%d]" % V2.S_MAGIC, *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "beq st_rel",
        "str r1, [r5]", "add r4, r5, #4", "movs r0, #0", "movs r1, #%d" % (STATE_BYTES // 4 - 1),
        "zl:", "str r0, [r4], #4", "subs r1, #1", "bne zl",
        "movs r0, #2", "str r0, [r5, #%d]" % V2.S_FLAGS,
        "movs r0, #10", "str r0, [r5, #%d]" % V2.S_STRENGTH,
        "movs r0, #2", "str r0, [r5, #%d]" % V2.S_CONTRAST,
        "movs r0, #1", "str r0, [r5, #%d]" % V2.S_LUT_VER,
        # Load external A:\G95LUTS.BIN first (if present & valid; else keeps built-in 24 default looks!)
        f"bl #{LUT_READ_VA:#x}",
        f"bl #{CFG_READ_VA:#x}", "cmp r0, #0", "beq st_go",
        *S.mm("r4", LOWBUF), "ldr r0, [r4, #4]",
        "and r1, r0, #1", "str r1, [r5, #%d]" % V2.S_LUT_ON,
        "ubfx r1, r0, #8, #8", "cmp r1, #24", "bhs cf1", "str r1, [r5, #%d]" % V2.S_FILM,
        "cf1:", "ubfx r1, r0, #16, #8", "cmp r1, #1", "blo cf2", "cmp r1, #10", "bhi cf2",
        "str r1, [r5, #%d]" % V2.S_STRENGTH,
        "cf2:", "ubfx r1, r0, #24, #8", "cmp r1, #3", "bhs cf3", "str r1, [r5, #%d]" % V2.S_FMODE,
        "cf3:", "ldr r0, [r4, #8]",
        "and r1, r0, #0xff", "cmp r1, #5", "bhs cf4", "str r1, [r5, #%d]" % V2.S_CONTRAST,
        "cf4:", "ubfx r1, r0, #8, #8", "cmp r1, #4", "bhs cf5", "str r1, [r5, #%d]" % V2.S_VID_RATE,
        "cf5:", "ubfx r1, r0, #16, #8", "and r1, r1, #1", "str r1, [r5, #%d]" % V2.S_VID_UNLIM,
        "ubfx r1, r0, #24, #8", "cmp r1, #3", "bhs cf6", "str r1, [r5, #%d]" % S_TRIG,
        "cf6:",
        "add r6, r4, #20", "add r7, r5, #%d" % S_PRESETS, "movs r0, #12",
        "cp_pr:", "ldr r1, [r6], #4", "str r1, [r7], #4", "subs r0, #1", "bne cp_pr",
        "movs r1, #1", "str r1, [r5, #%d]" % V2.S_CFG_LOADED,
        f"bl #{VID_APPLY_VA:#x}",
        "b st_go",
        "st_rel:",
        "ldr r1, [r5, #%d]" % V2.S_FLAGS, "tst r1, #8", "beq st_go",
        "bic r1, r1, #8", "str r1, [r5, #%d]" % V2.S_FLAGS,
        "ldr r0, [r5, #%d]" % V2.S_LUT_ON,
        "ldr r1, [r5, #%d]" % V2.S_FILM, "orr r0, r0, r1, lsl #8",
        "ldr r1, [r5, #%d]" % V2.S_STRENGTH, "orr r0, r0, r1, lsl #16",
        "ldr r1, [r5, #%d]" % V2.S_FMODE, "orr r0, r0, r1, lsl #24",
        "ldr r2, [r5, #%d]" % V2.S_CONTRAST,
        "ldr r1, [r5, #%d]" % V2.S_VID_RATE, "orr r2, r2, r1, lsl #8",
        "ldr r1, [r5, #%d]" % V2.S_VID_UNLIM, "orr r2, r2, r1, lsl #16",
        "ldr r1, [r5, #%d]" % S_TRIG, "orr r2, r2, r1, lsl #24",
        *S.mm("r4", LOWBUF),
        *S.mm("r1", CFG_MAGIC), "str r1, [r4, #0]",
        "str r0, [r4, #4]", "str r2, [r4, #8]",
        "eor r0, r0, r2", *S.mm("r1", CFG_XOR), "eor r0, r0, r1", "str r0, [r4, #12]",
        "movs r0, #3", "str r0, [r4, #16]",
        "add r6, r5, #%d" % S_PRESETS, "add r7, r4, #20", "movs r0, #12",
        "sv_pr:", "ldr r1, [r6], #4", "str r1, [r7], #4", "subs r0, #1", "bne sv_pr",
        "mov r0, r4", "movs r1, #%d" % CFG_BYTES, *S.mm("r2", PATH_CFG_VA),
        f"bl #{FS_WRITE_VA:#x}",
        "ldr r0, [r5, #%d]" % V2.S_CFG_SAVED, "adds r0, #1", "str r0, [r5, #%d]" % V2.S_CFG_SAVED,
        "st_go:",
        "ldr r0, [r5, #%d]" % V2.S_SERIAL, "adds r0, #1", "str r0, [r5, #%d]" % V2.S_SERIAL,
        *S.mm("r4", KEY_SITE), "ldr r8, [r4]", "str r8, [r5, #%d]" % V2.S_KEY_SITE, "movs r7, #0",
        *S.mm("r1", KEY_ORIG), "cmp r8, r1", "bne h1", *S.mm("r1", new_key), "str r1, [r4]", "movs r7, #1",
        "h1:", "str r7, [r5, #%d]" % V2.S_KEY_INST,
        *S.mm("r4", FUNNEL_SITE), "ldr r8, [r4]", "str r8, [r5, #%d]" % V2.S_FB_SITE, "movs r7, #0",
        *S.mm("r1", FUNNEL_ORIG), "cmp r8, r1", "bne h2", *S.mm("r1", new_fb), "str r1, [r4]", "movs r7, #1",
        "h2:", "str r7, [r5, #%d]" % V2.S_FB_INST,
        *S.mm("r4", LIVE_HOOK), "ldr r8, [r4]", "str r8, [r5, #%d]" % V2.S_LIVE_SITE, "movs r7, #0",
        *S.mm("r1", LIVE_ORIG), "cmp r8, r1", "bne h3", *S.mm("r1", new_live), "str r1, [r4]", "movs r7, #1",
        "h3:", "str r7, [r5, #%d]" % V2.S_LIVE_INST,
        *S.mm("r4", STILL_HOOK), "ldr r8, [r4]", "str r8, [r5, #%d]" % V2.S_STILL_SITE, "movs r7, #0",
        *S.mm("r1", STILL_ORIG), "cmp r8, r1", "bne h4", *S.mm("r1", new_still), "str r1, [r4]", "movs r7, #1",
        "h4:", "str r7, [r5, #%d]" % V2.S_STILL_INST,
        *S.mm("r4", VIS_SITE), "ldr r8, [r4]",
        *S.mm("r1", VIS_ORIG), "cmp r8, r1", "bne h5", *S.mm("r1", new_vis), "str r1, [r4]",
        "h5:",
        *S.mm("r4", LOWBUF), "mov r6, r5", "mov r7, r4", "movs r0, #%d" % (STATE_BYTES // 4),
        "cl:", "ldr r1, [r6], #4", "str r1, [r7], #4", "subs r0, #1", "bne cl",
        "mov r0, r4", "movs r1, #%d" % STATE_BYTES, *S.mm("r2", PATH_LOG_VA),
        f"bl #{FS_WRITE_VA:#x}", f"bl #{SYNC_VA:#x}",
        "add sp, #0x20", "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, INST_VA, "nova v5.0 installer"),
        INST_VA, [LUT_READ_VA, CFG_READ_VA, VID_APPLY_VA, FS_WRITE_VA, FS_WRITE_VA, SYNC_VA])


def build_lut_tramp_v50(va: int, is_still: int, name: str) -> bytes:
    return S.assemble([
        "push {r0-r3, lr}", f"movs r1, #{is_still}",
        *S.mm("r12", LUT_STUB_VA + 1), "blx r12",
        "pop {r0-r3, lr}", f"b.w #{LUT_ORIG_RT:#x}",
    ], va, name)


def build_lut_stub_v50(sym: dict[str, int]) -> bytes:
    """Shared live/still LUT stub with race-free 25-Shot ColorChecker Auto-Step Test."""
    src = [
        "push {r0-r11, lr}", "mov r4, r0", *S.mm("r5", STATE_VA),
        "ldr r0, [r5, #%d]" % V2.S_MAGIC, *S.mm("r2", STATE_MAGIC), "cmp r0, r2", "bne l_done",
        # ---- Race-free 25-Shot ColorChecker Auto-Step (r1: 0=live, 1=still) ----
        "ldrb r2, [r5, #%d]" % S_TEST_STEP_B, "cmp r2, #0", "beq t_ok",
        "cmp r1, #0", "beq t_live",
        # Still path (may run 17x per photo): mark taken, DO NOT step mid-shot!
        "movs r3, #1", "strb r3, [r5, #%d]" % S_TEST_TAKEN_B, "b t_ok",
        "t_live:",
        # Live path: if a still shot just finished, advance to next LUT cleanly!
        "ldrb r3, [r5, #%d]" % S_TEST_TAKEN_B, "cmp r3, #0", "beq t_ok",
        "movs r3, #0", "strb r3, [r5, #%d]" % S_TEST_TAKEN_B,
        "adds r2, #1", "cmp r2, #26", "blo t_adv",
        # All 25 shots complete -> disarm test mode & restore stock
        "movs r2, #0", "strb r2, [r5, #%d]" % S_TEST_STEP_B,
        "str r2, [r5, #%d]" % V2.S_LUT_ON, "b t_bump",
        "t_adv:",
        "strb r2, [r5, #%d]" % S_TEST_STEP_B,
        "movs r3, #1", "str r3, [r5, #%d]" % V2.S_LUT_ON,
        "subs r2, #2", "str r2, [r5, #%d]" % V2.S_FILM,
        "t_bump:",
        "ldr r3, [r5, #%d]" % V2.S_LUT_VER, "adds r3, #1", "str r3, [r5, #%d]" % V2.S_LUT_VER,
        "t_ok:",
        # ---- Standard LUT commit logic ----
        "ldr r6, [r4]", "cmp r6, #2", "bhs l_done",
        *S.mm("r0", V2.S_LAST_UNIT), "str r6, [r5, r0]",
        "movs r7, #1", "lsls r7, r7, r6",
        "ldr r0, [r5, #%d]" % V2.S_STOCKED, "tst r0, r7", "bne st_ok",
        "orr r0, r0, r7", "str r0, [r5, #%d]" % V2.S_STOCKED,
        *S.mm("r1", SECTION_BYTES), "mul r1, r6", *S.mm("r2", STOCK_BUF_VA), "add r2, r2, r1",
        "mov r0, r4", "movw r3, #%d" % V2.SECTION_WORDS,
        "cp_st:", "ldr r1, [r0], #4", "str r1, [r2], #4", "subs r3, #1", "bne cp_st",
        "st_ok:",
        "ldr r0, [r5, #%d]" % V2.S_LUT_ON, "cmp r0, #0", "beq l_off",
        "ldr r0, [r5, #%d]" % V2.S_LUT_VER, "ldr r1, [r5, #%d]" % V2.S_APPLIED_VER,
        "cmp r0, r1", "beq wk_ok",
        "str r0, [r5, #%d]" % V2.S_APPLIED_VER,
        "ldr r0, [r5, #%d]" % V2.S_SERIAL, "adds r0, #1", "str r0, [r5, #%d]" % V2.S_SERIAL,
        "movs r0, #3", "str r0, [r5, #%d]" % V2.S_DIRTY,
        "ldr r0, [r5, #%d]" % V2.S_FILM, "movw r1, #%d" % TABLE_BYTES, "mul r0, r1",
        *S.mm("r8", FILMS_VA), "add r8, r8, r0",
        *S.mm("r9", WORK_LUT_VA),
        "ldr r10, [r5, #%d]" % V2.S_STRENGTH,
        *S.mm("r11", ID_LUT_VA),
        "movs r12, #10", "sub r12, r12, r10",
        "movw r3, #729",
        "bl_lp:",
        "ldr r0, [r11], #4", "ldr r1, [r8], #4",
        "and r2, r0, #0x3f", "mul r2, r12",
        "and r14, r1, #0x3f", "mla r2, r14, r10, r2",
        "adds r2, #5", "movw r14, #0xcccd", "mul r2, r14", "lsrs r2, r2, #19",
        "push {r0, r1}",
        "ldr r0, [r5, #%d]" % V2.S_CONTRAST, "subs r0, #2", "beq con_ok",
        "subs r1, r2, #32", "mul r1, r0", "asrs r1, r1, #3", "adds r2, r2, r1",
        "cmp r2, #0", "bge con_hi", "movs r2, #0", "b con_ok",
        "con_hi:", "cmp r2, #63", "ble con_ok", "movs r2, #63",
        "con_ok:",
        "pop {r0, r1}",
        "push {r2}",
        "ubfx r2, r0, #16, #6", "mul r2, r12",
        "ubfx r14, r1, #16, #6", "mla r2, r14, r10, r2",
        "adds r2, #5", "movw r14, #0xcccd", "mul r2, r14", "lsrs r2, r2, #19",
        "lsls r2, r2, #16", "pop {r14}", "orr r2, r2, r14", "push {r2}",
        "ubfx r2, r0, #22, #6", "mul r2, r12",
        "ubfx r14, r1, #22, #6", "mla r2, r14, r10, r2",
        "adds r2, #5", "movw r14, #0xcccd", "mul r2, r14", "lsrs r2, r2, #19",
        "lsls r2, r2, #22", "pop {r14}", "orr r2, r2, r14",
        "str r2, [r9], #4",
        "subs r3, #1", "bne bl_lp",
        "wk_ok:",
        "ldr r0, [r5, #%d]" % V2.S_FMODE,
        "cmp r0, #1", "beq fl7", "cmp r0, #2", "beq fl5",
        "ldr r1, [r5, #%d]" % V2.S_FILM, *S.mm("r2", sym["film_flags"]), "ldrb r0, [r2, r1]", "b flok",
        "fl7:", "movs r0, #7", "b flok",
        "fl5:", "movs r0, #5",
        "flok:",
        *S.mm("r1", V2.S_LAST_FLAGS), "str r0, [r5, r1]",
        "strh r0, [r4, #4]", "movs r0, #0", "strh r0, [r4, #6]", "movs r0, #7", "str r0, [r4, #8]",
        *S.mm("r1", WORK_LUT_VA), "add r0, r4, #0xc", "movw r2, #729",
        "ap_lp:", "ldr r3, [r1], #4", "str r3, [r0], #4", "subs r2, #1", "bne ap_lp",
        "ldr r0, [r5, #%d]" % V2.S_SERIAL,
        *S.mm("r1", 0x00FFFFFF), "and r2, r0, r1", *S.mm("r1", 0x4C000000), "orr r2, r2, r1",
        "str r2, [r4, #0xb70]",
        "lsrs r2, r0, #24", *S.mm("r1", 0x4C335800), "orr r2, r2, r1",
        "str r2, [r4, #0xb74]",
        "ldr r0, [r5, #%d]" % V2.S_DIRTY, "orr r0, r0, r7", "str r0, [r5, #%d]" % V2.S_DIRTY,
        "b l_done",
        "l_off:",
        "ldr r0, [r5, #%d]" % V2.S_DIRTY, "tst r0, r7", "beq l_done",
        "bic r0, r0, r7", "str r0, [r5, #%d]" % V2.S_DIRTY,
        *S.mm("r1", SECTION_BYTES), "mul r1, r6", *S.mm("r2", STOCK_BUF_VA), "add r2, r2, r1",
        "mov r0, r4", "movw r3, #%d" % V2.SECTION_WORDS,
        "rs_lp:", "ldr r1, [r2], #4", "str r1, [r0], #4", "subs r3, #1", "bne rs_lp",
        "l_done:", "pop {r0-r11, pc}",
    ]
    return S.assemble(src, LUT_STUB_VA, "nova v5.0 lut stub")


def build_draw_v50(sym: dict[str, int]) -> bytes:
    """v5.0 Renderer: byte-reads S_PRE_RET_B (0xFC) & S_TEST_STEP_B (0xFD) for Page 5 Row 1 status."""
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

    src = ["push {r4-r11, lr}", "mov r9, r0", "mov r10, r1", "mov r8, r2", *S.mm("r11", STATE_VA)]
    src += ["cmp r8, #0", "beq skip_bg"]
    src += rect(0, 0, VIEW_W, VIEW_H, V3.COL_BG)
    src += ["skip_bg:"]
    src += rect(0, 0, VIEW_W, V31.HDR_LINE_Y, V3.COL_BG)
    src += rect(V31.HDR_ACC_X, V31.HDR_ACC_Y, V31.HDR_ACC_W, V31.HDR_ACC_H, V3.COL_AMBER)
    src += rect(24, V31.HDR_LINE_Y, 816, 1, V3.COL_LINE)
    src += rect(V31.CNT_BOX_X, V31.CNT_BOX_Y, V31.CNT_BOX_W, V31.CNT_BOX_H, V3.COL_SEL)
    src += rect(0, V31.FTR_LINE_Y, VIEW_W, VIEW_H - V31.FTR_LINE_Y, V3.COL_BG)
    src += rect(24, V31.FTR_LINE_Y, 816, 1, V3.COL_LINE)
    src += rect(V31.CARD_X, V31.CARD_Y, V31.CARD_W, V31.CARD_H, V3.COL_CARD)
    src += rect(V31.CARD_X, V31.CARD_Y, V31.CARD_W, 3, V3.COL_AMBER)
    src += rect(V31.SB_X, V31.SB_Y, V31.SB_W, V31.SB_H, V3.COL_SB_TRACK)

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
        *band("sb_t", V31.SB_W),
    ]

    bl_count = [0]

    def call_text() -> str:
        bl_count[0] += 1
        return f"bl #{TEXT_VA:#x}"

    # Header title
    src += [
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #7", "bne hdr_std",
        "ldrb r1, [r11, #%d]" % S_PRE_RET_B, "cmp r1, #0", "beq hdr_std",
        *S.mm("r2", sym["hdr7_save"]), "b hdr_go",
        "hdr_std:",
        *S.mm("r1", sym["hdr_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r1, r0]",
        "hdr_go:",
        *S.mm("r0", V31.HDR_TXT_Y), "mul r0, r10", *S.mm("r1", V31.HDR_TXT_X * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_white_bg"]),
        call_text(),
    ]
    # Counter badge
    src += [
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #6", "beq cn6",
        "cmp r0, #3", "beq cn5", "cmp r0, #4", "beq cn5",
        "ldr r0, [r11, #%d]" % V2.S_ROW, *S.mm("r1", sym["cnt6_ptrs"]), "b cng",
        "cn5:", "ldr r0, [r11, #%d]" % V2.S_ROW, *S.mm("r1", sym["cnt5_ptrs"]), "b cng",
        "cn6:", "ldr r0, [r11, #%d]" % V2.S_FILM, *S.mm("r1", sym["cnt24_ptrs"]),
        "cng:", "lsls r0, r0, #2", "ldr r2, [r1, r0]",
        *S.mm("r0", V31.CNT_TXT_Y), "mul r0, r10", *S.mm("r1", V31.CNT_TXT_X * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_amber_sel"]),
        call_text(),
    ]
    # Footer
    src += [
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #0", "beq ftr_h",
        "cmp r0, #6", "beq ftr_p",
        "cmp r0, #7", "beq ftr_pr",
        *S.mm("r2", sym["ftr_sub"]), "b ftr_g",
        "ftr_h:", *S.mm("r2", sym["ftr_home"]), "b ftr_g",
        "ftr_p:", *S.mm("r2", sym["ftr_pick"]), "b ftr_g",
        "ftr_pr:",
        "ldrb r0, [r11, #%d]" % S_PRE_RET_B, "cmp r0, #0", "bne ftr_prs",
        *S.mm("r2", sym["ftr_pre"]), "b ftr_g",
        "ftr_prs:", *S.mm("r2", sym["ftr_pres"]),
        "ftr_g:",
        *S.mm("r0", V31.FTR_TXT_Y), "mul r0, r10", *S.mm("r1", V31.FTR_TXT_X * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_gray_bg"]),
        call_text(),
    ]

    # Right Live-Status Card
    def card_str(y: int, str_sym: str, pal_sym: str) -> None:
        bl_count[0] += 1
        src.extend(draw_str_at(V31.CARD_TX, y, str_sym, pal_sym))

    card_str(V31.CARD_Y + 14, "st_hdr", "pal_amber_crd")
    card_str(V31.CARD_Y + 52, "st_lut", "pal_gray_crd")
    src += [
        "ldr r0, [r11, #%d]" % V2.S_LUT_ON, "cmp r0, #0", "beq cst_off",
        *S.mm("r2", sym["st_on"]), *S.mm("r3", sym["pal_amber_crd"]), "b cst_go",
        "cst_off:", *S.mm("r2", sym["st_off"]), *S.mm("r3", sym["pal_gray_crd"]),
        "cst_go:",
        *S.mm("r0", V31.CARD_Y + 52), "mul r0, r10", *S.mm("r1", (V31.CARD_TX + 128) * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", call_text(),
        "ldr r0, [r11, #%d]" % V2.S_FILM, *S.mm("r1", sym["film_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r1, r0]",
        *S.mm("r0", V31.CARD_Y + 82), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_white_crd"]), call_text(),
    ]
    card_str(V31.CARD_Y + 128, "st_str", "pal_gray_crd")
    src += [
        "ldr r0, [r11, #%d]" % V2.S_STRENGTH, *S.mm("r1", sym["str_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r1, r0]",
        *S.mm("r0", V31.CARD_Y + 158), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_white_crd"]), call_text(),
        "ldr r0, [r11, #%d]" % V2.S_CONTRAST, *S.mm("r1", sym["con_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r1, r0]",
        *S.mm("r0", V31.CARD_Y + 158), "mul r0, r10", *S.mm("r1", (V31.CARD_TX + 106) * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_white_crd"]), call_text(),
    ]
    card_str(V31.CARD_Y + 204, "st_4k", "pal_gray_crd")
    src += [
        "ldr r0, [r11, #%d]" % V2.S_VID_RATE, *S.mm("r1", sym["rate_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r1, r0]",
        *S.mm("r0", V31.CARD_Y + 234), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_white_crd"]), call_text(),
    ]
    card_str(V31.CARD_Y + 278, "st_lim", "pal_gray_crd")
    src += [
        "ldr r0, [r11, #%d]" % V2.S_VID_UNLIM, "cmp r0, #0", "beq clm_0",
        *S.mm("r2", sym["lim1"]), *S.mm("r3", sym["pal_amber_crd"]), "b clm_g",
        "clm_0:", *S.mm("r2", sym["lim0"]), *S.mm("r3", sym["pal_white_crd"]),
        "clm_g:",
        *S.mm("r0", V31.CARD_Y + 308), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", call_text(),
    ]

    # Left list rows
    src += [
        "movs r8, #0",
        "rlp:",
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #6", "beq cs6",
        "ldr r1, [r11, #%d]" % V2.S_ROW, "cmp r8, r1", "beq rs_sel", "b rs_bg",
        "cs6:",
        "ldr r1, [r11, #%d]" % V2.S_SCROLL, "add r1, r1, r8",
        "ldr r2, [r11, #%d]" % V2.S_FILM, "cmp r1, r2", "beq rs_sel",
        "rs_bg:", *S.mm("r4", V3.COL_BG), "b rbg_go",
        "rs_sel:", *S.mm("r4", V3.COL_SEL),
        "rbg_go:",
        "mov r0, r8", "movs r1, #%d" % V31.ROW_DY, "mul r0, r1", "adds r0, #%d" % V31.LIST_Y0,
        "mul r0, r10", *S.mm("r1", V31.LIST_X * 4), "add r0, r0, r1", "add r5, r9, r0",
        "movs r7, #%d" % V31.ROW_H,
        *band("rb", V31.LIST_W),
        *S.mm("r4", V3.COL_LINE), "movs r7, #1",
        *band("rl", V31.LIST_W),
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #6", "beq ac6",
        "ldr r1, [r11, #%d]" % V2.S_ROW, "cmp r8, r1", "bne no_acc", "b do_acc",
        "ac6:",
        "ldr r1, [r11, #%d]" % V2.S_SCROLL, "add r1, r1, r8",
        "ldr r2, [r11, #%d]" % V2.S_FILM, "cmp r1, r2", "bne no_acc",
        "do_acc:",
        "mov r0, r8", "movs r1, #%d" % V31.ROW_DY, "mul r0, r1", "adds r0, #%d" % V31.LIST_Y0,
        "mul r0, r10", *S.mm("r1", V31.LIST_X * 4), "add r0, r0, r1", "add r5, r9, r0",
        *S.mm("r4", V3.COL_AMBER), "movs r7, #%d" % V31.ROW_H,
        *band("ra", V31.ACC_W),
        *S.mm("r3", sym["pal_white_sel"]), "b lbl_go",
        "no_acc:",
        *S.mm("r3", sym["pal_white_bg"]),
        "lbl_go:",
        "mov r0, r8", "movs r1, #%d" % V31.ROW_DY, "mul r0, r1", "adds r0, #%d" % (V31.LIST_Y0 + 16),
        "mul r6, r0, r10",
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #0", "beq s0", "cmp r0, #1", "beq s1", "cmp r0, #2", "beq s2",
        "cmp r0, #3", "beq s3", "cmp r0, #4", "beq s4", "cmp r0, #5", "beq s5",
        "cmp r0, #7", "beq s7",
        "ldr r1, [r11, #%d]" % V2.S_SCROLL, "add r1, r1, r8",
        *S.mm("r2", sym["film_ptrs"]), "lsls r1, r1, #2", "ldr r2, [r2, r1]", "b dr_lbl",
        "s0:", *S.mm("r2", sym["home_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]", "b dr_lbl",
        "s1:", *S.mm("r2", sym["film_row_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]", "b dr_lbl",
        "s2:", *S.mm("r2", sym["vid_row_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]", "b dr_lbl",
        "s3:", *S.mm("r2", sym["ovl_row_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]", "b dr_lbl",
        "s4:", *S.mm("r2", sym["exp_row_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]", "b dr_lbl",
        "s5:", *S.mm("r2", sym["tls_row_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]", "b dr_lbl",
        "s7:", *S.mm("r2", sym["pre_row_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]",
        "dr_lbl:",
        *S.mm("r1", V31.TXT_X * 4), "add r0, r6, r1", "add r0, r9, r0",
        "mov r1, r10", call_text(),
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #0", "beq w_chev",
        "cmp r0, #1", "beq w_film",
        "cmp r0, #2", "beq w_vid",
        "cmp r0, #5", "beq w_tls",
        "cmp r0, #6", "beq nr",
        "cmp r0, #7", "beq w_pre",
        "cmp r8, #4", "beq nr",
        *S.mm("r2", sym["soon"]), "b dr_val_gray",
        "w_chev:",
        *S.mm("r2", sym["chev"]),
        *S.mm("r1", V31.CHEV_X * 4), "add r0, r6, r1", "add r0, r9, r0",
        "mov r1, r10", *S.mm("r3", sym["pal_gray_bg"]), call_text(), "b nr",
        "w_pre:",
        "lsls r0, r8, #3", "adds r0, #%d" % S_PRESETS, "add r1, r11, r0",
        "ldr r0, [r1, #4]", "tst r0, #0x01000000", "bne wp_occ",
        *S.mm("r2", sym["empty_slot"]), "b dr_val_gray",
        "wp_occ:",
        "ldr r2, [r1, #0]", "tst r2, #1", "beq wp_vid",
        "ubfx r0, r2, #8, #8", *S.mm("r2", sym["film_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "wp_vid:",
        "ubfx r0, r0, #8, #8", *S.mm("r2", sym["rate_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "w_film:",
        "cmp r8, #0", "beq wf_tog", "cmp r8, #1", "beq wf_f",
        "cmp r8, #2", "beq wf_s", "cmp r8, #3", "beq wf_c", "cmp r8, #5", "beq w_chev",
        "ldr r0, [r11, #%d]" % V2.S_FMODE, *S.mm("r2", sym["mode_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "wf_tog:", "ldr r2, [r11, #%d]" % V2.S_LUT_ON, "b dr_tog",
        "wf_f:", "ldr r0, [r11, #%d]" % V2.S_FILM, *S.mm("r2", sym["film_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "wf_s:", "ldr r0, [r11, #%d]" % V2.S_STRENGTH, *S.mm("r2", sym["str_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "wf_c:", "ldr r0, [r11, #%d]" % V2.S_CONTRAST, *S.mm("r2", sym["con_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "w_vid:",
        "cmp r8, #0", "beq wv_r", "cmp r8, #1", "beq wv_tog", "cmp r8, #5", "beq w_chev",
        *S.mm("r2", sym["soon"]), "b dr_val_gray",
        "wv_r:", "ldr r0, [r11, #%d]" % V2.S_VID_RATE, *S.mm("r2", sym["rate_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "wv_tog:", "ldr r2, [r11, #%d]" % V2.S_VID_UNLIM, "b dr_tog",
        "w_tls:",
        "cmp r8, #0", "beq wt0", "cmp r8, #1", "beq wt1", "cmp r8, #2", "beq wt2",
        "cmp r8, #4", "beq wt4", "cmp r8, #5", "beq nr",
        *S.mm("r2", sym["soon"]), "b dr_val_gray",
        "wt0:", "ldr r0, [r11, #%d]" % S_TRIG, *S.mm("r2", sym["trig_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "wt1:",
        "ldrb r0, [r11, #%d]" % S_TEST_STEP_B, "cmp r0, #0", "beq wt1_off",
        *S.mm("r2", sym["st_on"]), "b dr_val_amb",
        "wt1_off:", *S.mm("r2", sym["st_off"]), "b dr_val_gray",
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
    ]
    src += rect(V31.LIST_X, V31.LIST_Y0 + 5 * V31.ROW_DY, V31.LIST_W, V31.ROW_H + 2, V3.COL_BG)
    src += ["dr_done:", "pop {r4-r11, pc}"]
    targets = [TEXT_VA] * (bl_count[0] - 2) + [TOGGLE_VA, TEXT_VA, TEXT_VA]
    return S.fix_external_bls(S.assemble(src, DRAW_VA, "draw_v50"), DRAW_VA, targets)


def build_key_stub_v50() -> bytes:
    """v5.0 Key Handler: adds Page 5 Row 1 One-Click 25-Shot ColorChecker Auto-Step Test + byte-packed 0xFC..0xFF."""
    src = [
        "push {r0-r7, lr}",
        f"bl #{KEY_TARGET:#x}",
        *S.mm("r3", STATE_VA),
        "ldr r0, [r3, #%d]" % V2.S_MAGIC, *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "bne ks_done",
        "ldr r0, [r3, #%d]" % V2.S_SCANS, "adds r0, #1", "str r0, [r3, #%d]" % V2.S_SCANS,
        *S.mm("r4", KEY_STATE),
        "ldr r0, [r4, #0x00]",
        "ldr r2, [r3, #%d]" % S_PREV_RAW,
        "bic r5, r0, r2",
        "str r0, [r3, #%d]" % S_PREV_RAW,
        "ldr r1, [r3, #%d]" % V2.S_FLAGS,
        # Power-Switch (0x0000FFFF: bit 0 = Power Switch)
        "tst r1, #1", "beq chk_pb_close",
        "ldr r2, [r4, #0x30]", *S.mm("r6", SW30_MASK), "and r2, r2, r6",
        "ldr r6, [r3, #%d]" % V2.S_SW30, "cmp r2, r6", "beq chk_pb_close",
        "bic r1, r1, #0x65", "str r1, [r3, #%d]" % V2.S_FLAGS,
        *S.mm("r6", GUARD_VA), "movs r2, #0", "str r2, [r6]",
        f"bl #{ERASE_VA:#x}", "b ks_done",
        "chk_pb_close:",
        "tst r5, #0x200", "beq chk_open",
        "tst r1, #1", "beq chk_open",
        "bic r1, r1, #0x65", "str r1, [r3, #%d]" % V2.S_FLAGS,
        *S.mm("r6", GUARD_VA), "movs r2, #0", "str r2, [r6]",
        f"bl #{ERASE_VA:#x}",
        f"bl #{VIS_REAP_VA:#x}", "b ks_done",
        "chk_open:",
        "tst r1, #1", "bne is_open",
        "tst r1, #4", "beq cl_trig",
        *S.mm("r2", MUTE_MASK), "tst r0, r2", "bne do_mt",
        "bic r1, r1, #4", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "cl_trig:",
        "ldr r2, [r3, #%d]" % S_TRIG,
        "cmp r2, #1", "beq tr_disp", "cmp r2, #2", "beq tr_afae",
        "movs r7, #0x10", "b tr_ok",
        "tr_disp:", "movs r7, #0x40", "b tr_ok",
        "tr_afae:", *S.mm("r7", 0x400),
        "tr_ok:",
        "tst r0, r7", "beq tr_rel",
        "mrs r6, cpsr", "cpsid i",
        "ldr r2, [r4, #0x00]", "bic r2, r2, r7", "str r2, [r4, #0x00]",
        "ldr r2, [r4, #0x04]", "bic r2, r2, r7", "str r2, [r4, #0x04]",
        "ldr r2, [r4, #0x08]", "bic r2, r2, r7", "str r2, [r4, #0x08]",
        "ldr r2, [r4, #0x0c]", "bic r2, r2, r7", "str r2, [r4, #0x0c]",
        "msr cpsr_c, r6",
        "tst r1, #0x10", "bne cl_replay",
        "ldr r2, [r3, #%d]" % S_HOLD, "adds r2, #1", "str r2, [r3, #%d]" % S_HOLD,
        "cmp r2, #%d" % HOLD_SCANS, "blt cl_replay",
        "movs r2, #0", "str r2, [r3, #%d]" % S_HOLD,
        "str r2, [r3, #%d]" % S_REPLAY,
        "orr r1, r1, #0x51", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "ldr r2, [r4, #0x30]", *S.mm("r6", SW30_MASK), "and r2, r2, r6",
        "str r2, [r3, #%d]" % V2.S_SW30,
        "ldr r2, [r3, #%d]" % V2.S_OPEN, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_OPEN,
        f"bl #{VIS_REAP_VA:#x}",
        "movs r0, #1", f"bl #{REDRAW_VA:#x}", "b do_mt",
        "tr_rel:",
        "tst r1, #0x10", "beq tr_chk_short",
        "bic r1, r1, #0x10", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "movs r2, #0", "str r2, [r3, #%d]" % S_HOLD,
        "mrs r6, cpsr", "cpsid i",
        "ldr r2, [r4, #0x0c]", "bic r2, r2, r7", "str r2, [r4, #0x0c]",
        "msr cpsr_c, r6",
        "b cl_replay",
        "tr_chk_short:",
        "ldr r2, [r3, #%d]" % S_HOLD, "cmp r2, #0", "beq cl_replay",
        "movs r2, #0", "str r2, [r3, #%d]" % S_HOLD,
        "movs r2, #6", "str r2, [r3, #%d]" % S_REPLAY,
        "str r7, [r3, #%d]" % S_REPLAY_KEY,
        "mrs r6, cpsr", "cpsid i",
        "ldr r2, [r4, #0x0c]", "bic r2, r2, r7", "str r2, [r4, #0x0c]",
        "msr cpsr_c, r6",
        "cl_replay:",
        "ldr r2, [r3, #%d]" % S_REPLAY, "cmp r2, #0", "beq ks_done",
        "ldr r7, [r3, #%d]" % S_REPLAY_KEY,
        "subs r6, r2, #1", "str r6, [r3, #%d]" % S_REPLAY,
        "mrs r6, cpsr", "cpsid i",
        "cmp r2, #6", "beq rep_press",
        "cmp r2, #1", "beq rep_rel",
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

        # ==== OPEN ====
        "is_open:",
        "movs r2, #0", "str r2, [r3, #%d]" % S_HOLD, "str r2, [r3, #%d]" % S_REPLAY,
        *S.mm("r2", 0x500), "tst r5, r2", "bne do_close",
        "cmp r5, #0", "beq io_no_ka",
        "ldr r2, [r3, #%d]" % V2.S_FLAGS, "orr r2, r2, #0x40", "str r2, [r3, #%d]" % V2.S_FLAGS,
        "io_no_ka:",
        "ldr r1, [r3, #%d]" % V2.S_PAGE,
        "cmp r1, #0", "beq k_home",
        "cmp r1, #1", "beq k_film",
        "cmp r1, #2", "beq k_vid",
        "cmp r1, #5", "beq k_tls",
        "cmp r1, #6", "beq k_pick",
        "cmp r1, #7", "beq k_pre",
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x12", "beq move_5",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "cmp r2, #4", "beq go_home", "b do_mt",
        "k_home:",
        "tst r5, #0xc", "bne move_6",
        "tst r5, #0x1", "bne do_close",
        "tst r5, #0x12", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "str r2, [r3, #%d]" % S_HOME_ROW,
        "cmp r2, #0", "bne kh_sub",
        "movs r2, #0", "strb r2, [r3, #%d]" % S_PRE_RET_B,
        "movs r2, #7",
        "kh_sub:",
        "str r2, [r3, #%d]" % V2.S_PAGE,
        "movs r2, #0", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "k_pre:",
        "tst r5, #0xc", "bne move_6",
        "tst r5, #0x1", "bne pre_back",
        "tst r5, #0x12", "beq do_mt",
        "ldrb r1, [r3, #%d]" % S_PRE_RET_B, "cmp r1, #0", "bne pre_save",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "lsls r2, r2, #3", "adds r2, #%d" % S_PRESETS, "add r6, r3, r2",
        "ldr r7, [r6, #4]", "tst r7, #0x01000000", "beq do_mt",
        "ldr r0, [r6, #0]",
        "and r1, r0, #1", "str r1, [r3, #%d]" % V2.S_LUT_ON,
        "ubfx r1, r0, #8, #8", "str r1, [r3, #%d]" % V2.S_FILM,
        "ubfx r1, r0, #16, #8", "str r1, [r3, #%d]" % V2.S_STRENGTH,
        "ubfx r1, r0, #24, #8", "str r1, [r3, #%d]" % V2.S_FMODE,
        "and r1, r7, #0xff", "str r1, [r3, #%d]" % V2.S_CONTRAST,
        "ubfx r1, r7, #8, #8", "str r1, [r3, #%d]" % V2.S_VID_RATE,
        "ubfx r1, r7, #16, #8", "and r1, r1, #1", "str r1, [r3, #%d]" % V2.S_VID_UNLIM,
        f"bl #{VID_APPLY_VA:#x}", "b dirty_lut",
        "pre_save:",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "lsls r2, r2, #3", "adds r2, #%d" % S_PRESETS, "add r6, r3, r2",
        "ldr r0, [r3, #%d]" % V2.S_LUT_ON,
        "ldr r1, [r3, #%d]" % V2.S_FILM, "orr r0, r0, r1, lsl #8",
        "ldr r1, [r3, #%d]" % V2.S_STRENGTH, "orr r0, r0, r1, lsl #16",
        "ldr r1, [r3, #%d]" % V2.S_FMODE, "orr r0, r0, r1, lsl #24",
        "ldr r7, [r3, #%d]" % V2.S_CONTRAST,
        "ldr r1, [r3, #%d]" % V2.S_VID_RATE, "orr r7, r7, r1, lsl #8",
        "ldr r1, [r3, #%d]" % V2.S_VID_UNLIM, "orr r7, r7, r1, lsl #16",
        "orr r7, r7, #0x01000000",
        "str r0, [r6, #0]", "str r7, [r6, #4]",
        "ldr r1, [r3, #%d]" % V2.S_FLAGS, "orr r1, r1, #8", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "pre_back:",
        "ldrb r2, [r3, #%d]" % S_PRE_RET_B, "cmp r2, #0", "beq go_home",
        "str r2, [r3, #%d]" % V2.S_PAGE,
        "movs r2, #5", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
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
        "k_film:",
        "tst r5, #0xc", "bne move_6",
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x12", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #0", "beq f_lut", "cmp r2, #1", "beq f_film",
        "cmp r2, #2", "beq f_str", "cmp r2, #3", "beq f_con",
        "cmp r2, #5", "beq f_save",
        "ldr r2, [r3, #%d]" % V2.S_FMODE,
        "adds r2, #1", "cmp r2, #3", "blo fm_ok", "movs r2, #0",
        "fm_ok:", "str r2, [r3, #%d]" % V2.S_FMODE, "b dirty_lut",
        "f_save:",
        "movs r2, #1", "strb r2, [r3, #%d]" % S_PRE_RET_B,
        "movs r2, #7", "str r2, [r3, #%d]" % V2.S_PAGE,
        "movs r2, #0", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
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
        "k_vid:",
        "tst r5, #0xc", "bne move_6",
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x12", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #0", "beq v_rate", "cmp r2, #1", "beq v_lim",
        "cmp r2, #5", "beq v_save", "b do_mt",
        "v_save:",
        "movs r2, #2", "strb r2, [r3, #%d]" % S_PRE_RET_B,
        "movs r2, #7", "str r2, [r3, #%d]" % V2.S_PAGE,
        "movs r2, #0", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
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
        "k_tls:",
        "tst r5, #0xc", "bne move_6",
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x12", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #0", "beq t_trig",
        "cmp r2, #1", "beq t_test",
        "cmp r2, #5", "beq go_home",
        "cmp r2, #2", "bne do_mt",
        "movs r2, #0",
        "str r2, [r3, #%d]" % V2.S_LUT_ON, "str r2, [r3, #%d]" % V2.S_FILM,
        "str r2, [r3, #%d]" % V2.S_FMODE, "str r2, [r3, #%d]" % V2.S_VID_RATE,
        "str r2, [r3, #%d]" % V2.S_VID_UNLIM, "str r2, [r3, #%d]" % S_TRIG,
        "strb r2, [r3, #%d]" % S_TEST_STEP_B, "strb r2, [r3, #%d]" % S_TEST_TAKEN_B,
        "movs r2, #10", "str r2, [r3, #%d]" % V2.S_STRENGTH,
        "movs r2, #2", "str r2, [r3, #%d]" % V2.S_CONTRAST,
        f"bl #{VID_APPLY_VA:#x}", "b dirty_lut",
        # Row 1: One-Click 25-Shot ColorChecker Auto-Step Test!
        "t_test:",
        "ldrb r2, [r3, #%d]" % S_TEST_STEP_B, "cmp r2, #0", "beq tt_arm",
        "movs r2, #0", "strb r2, [r3, #%d]" % S_TEST_STEP_B, "strb r2, [r3, #%d]" % S_TEST_TAKEN_B,
        "b do_rd",
        "tt_arm:",
        "movs r2, #1", "strb r2, [r3, #%d]" % S_TEST_STEP_B,
        "movs r2, #0", "strb r2, [r3, #%d]" % S_TEST_TAKEN_B,
        "str r2, [r3, #%d]" % V2.S_LUT_ON, "str r2, [r3, #%d]" % V2.S_FILM,
        "str r2, [r3, #%d]" % V2.S_FMODE,
        "movs r2, #10", "str r2, [r3, #%d]" % V2.S_STRENGTH,
        "movs r2, #2", "str r2, [r3, #%d]" % V2.S_CONTRAST,
        "ldr r2, [r3, #%d]" % V2.S_LUT_VER, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_LUT_VER,
        "b do_close",
        "t_trig:",
        "ldr r2, [r3, #%d]" % S_TRIG, "adds r2, #1", "cmp r2, #3", "blo tt_ok", "movs r2, #0",
        "tt_ok:", "str r2, [r3, #%d]" % S_TRIG,
        "ldr r1, [r3, #%d]" % V2.S_FLAGS, "orr r1, r1, #8", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "b do_rd",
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
        "do_rd:", "movs r0, #0", f"bl #{REDRAW_VA:#x}", "b do_mt",
        "go_home:",
        "movs r2, #0", "str r2, [r3, #%d]" % V2.S_PAGE,
        "ldr r2, [r3, #%d]" % S_HOME_ROW, "str r2, [r3, #%d]" % V2.S_ROW,
        "b do_rd",
        "do_close:",
        "ldr r1, [r3, #%d]" % V2.S_FLAGS, "bic r1, r1, #0x41", "orr r1, r1, #4", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "ldr r2, [r3, #%d]" % V2.S_CLOSE, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_CLOSE,
        *S.mm("r5", GUARD_VA), "movs r2, #0", "str r2, [r5]",
        f"bl #{ERASE_VA:#x}",
        f"bl #{VIS_REAP_VA:#x}",
        "do_mt:",
        "mrs r5, cpsr", "cpsid i", "movs r1, #4", *S.mm("r6", MUTE_MASK),
        "mt_lp:", "ldr r2, [r4]", "bic r2, r2, r6", "str r2, [r4], #4",
        "subs r1, #1", "bne mt_lp",
        "ldr r1, [r3, #%d]" % V2.S_FLAGS,
        "mov.w r6, #0x80000000",
        "tst r1, #0x40", "beq ka_chk_rel",
        "bic r1, r1, #0x40", "orr r1, r1, #0x20", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "ldr r2, [r4, #0x10]", "orr r2, r2, r6", "str r2, [r4, #0x10]",
        "ldr r2, [r4, #0x14]", "orr r2, r2, r6", "str r2, [r4, #0x14]",
        "b ka_end",
        "ka_chk_rel:",
        "tst r1, #0x20", "beq ka_end",
        "bic r1, r1, #0x20", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "ldr r2, [r4, #0x10]", "bic r2, r2, r6", "str r2, [r4, #0x10]",
        "ldr r2, [r4, #0x1c]", "orr r2, r2, r6", "str r2, [r4, #0x1c]",
        "ka_end:",
        "msr cpsr_c, r5",
        "ldr r2, [r3, #%d]" % V2.S_MUTED, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_MUTED,
        "ks_done:", "pop {r0-r7, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, KEY_STUB_VA, "nova v5.0 key stub"),
        KEY_STUB_VA,
        [KEY_TARGET, ERASE_VA, ERASE_VA, VIS_REAP_VA, VIS_REAP_VA, REDRAW_VA,
         VID_APPLY_VA, VID_APPLY_VA, VID_APPLY_VA, REDRAW_VA, ERASE_VA, VIS_REAP_VA])


def _sync_vas() -> None:
    """Rule 15.1 SSOT: sync ALL layout/state VAs across EVERY imported module."""
    V44._sync_vas()
    for name in ("INST_VA", "FS_WRITE_VA", "CFG_READ_VA", "SYNC_VA", "HELPER_VA",
                 "PATH_LOG_VA", "PATH_CFG_VA", "TRAMP_VA", "SWAP_VA", "TEXT_VA",
                 "TOGGLE_VA", "DRAW_VA", "REDRAW_VA", "ERASE_VA", "VID_APPLY_VA",
                 "LIVE_TRAMP_VA", "STILL_TRAMP_VA", "LUT_STUB_VA", "KEY_STUB_VA",
                 "VIS_HOOK_VA", "VIS_REAP_VA", "WIDTH_VA", "DATA_VA", "FONT_VA",
                 "ID_LUT_VA", "FILMS_VA", "WORK_LUT_VA", "STOCK_BUF_VA", "PLUGIN_SIZE",
                 "STATE_MAGIC", "STATE_BYTES", "CFG_MAGIC", "SW30_MASK", "DATA_MAX"):
        for mod in (V2, V3, V31, V34, V35, V40, V41, V42, V43, V44):
            if hasattr(mod, name):
                setattr(mod, name, globals()[name])


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    _sync_vas()
    assert V3.WIDTH_VA == WIDTH_VA and V3.FONT_VA == FONT_VA
    assert PLUGIN_LOAD + PLUGIN_SIZE <= WORK_LUT_VA
    assert WORK_LUT_VA + TABLE_BYTES <= STOCK_BUF_VA
    assert STOCK_BUF_VA + 2 * SECTION_BYTES <= 0x847F0000
    assert STATE_VA + STATE_BYTES <= GUARD_VA

    new_key = struct.unpack("<I", S.assemble([f"bl #{KEY_STUB_VA:#x}"], KEY_SITE, "k"))[0]
    new_fb = struct.unpack("<I", S.assemble([f"b.w #{TRAMP_VA:#x}"], FUNNEL_SITE, "f"))[0]
    new_live = struct.unpack("<I", S.assemble([f"bl #{LIVE_TRAMP_VA:#x}"], LIVE_HOOK, "l"))[0]
    new_still = struct.unpack("<I", S.assemble([f"b.w #{STILL_TRAMP_VA:#x}"], STILL_HOOK, "s"))[0]
    new_vis = struct.unpack("<I", S.assemble([f"bl #{VIS_HOOK_VA:#x}"], VIS_SITE, "v"))[0]

    widths, font_bytes, data_sec, sym, n_glyphs = build_v50_strings_and_font()
    parts = [
        ("installer", build_installer_v50(new_key, new_fb, new_live, new_still, new_vis), INST_OFF, INST_MAX),
        ("fs_write", V2.build_fs_write(), FS_WRITE_OFF, FS_WRITE_MAX),
        ("cfg_read", V41.build_cfg_read_v41(), CFG_READ_OFF, CFG_READ_MAX),
        ("sync_v40", V40.build_sync_v40(), SYNC_OFF, SYNC_MAX),
        ("helper", V2.build_helper(), HELPER_OFF, HELPER_MAX),
        ("tramp", V2.build_tramp(), TRAMP_OFF, TRAMP_MAX),
        ("swap_v41", V41.build_swap_v41(), SWAP_OFF, SWAP_MAX),
        ("text_aa", V3.build_text_aa(), TEXT_OFF, TEXT_MAX),
        ("toggle", V31.build_toggle_pill_30(), TOGGLE_OFF, TOGGLE_MAX),
        ("draw_v50", build_draw_v50(sym), DRAW_OFF, DRAW_MAX),
        ("redraw_v42", V42.build_redraw_v42(), REDRAW_OFF, REDRAW_MAX),
        ("erase", V31.build_erase_v31(), ERASE_OFF, ERASE_MAX),
        ("vid_apply", V2.build_vid_apply(sym), VID_APPLY_OFF, VID_APPLY_MAX),
        ("live_tramp", build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt50"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st50"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub", build_lut_stub_v50(sym), LUT_STUB_OFF, LUT_STUB_MAX),
        ("key_stub", build_key_stub_v50(), KEY_STUB_OFF, KEY_STUB_MAX),
        ("vis_hook", V35.build_vis_hook_v35(), VIS_HOOK_OFF, VIS_HOOK_MAX),
        ("vis_reap", V41.build_vis_reapply_v41(), VIS_REAP_OFF, VIS_REAP_MAX),
        ("lut_read", build_lut_pack_read_v50(sym), LUT_READ_OFF, LUT_READ_MAX),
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
    blob[PATHS_OFF + 0x30:PATHS_OFF + 0x30 + len(PATH_LUTS)] = PATH_LUTS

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
        "sw30_mask": hex(SW30_MASK), "k_half": hex(K_HALF), "ka_bit": hex(KA_BIT),
        "width_va": hex(WIDTH_VA), "font_va": hex(FONT_VA),
        "films_va": hex(FILMS_VA), "film_flags_va": hex(sym["film_flags"]),
        "hold_scans": HOLD_SCANS, "glyph_count": n_glyphs,
        "hooks": {
            "key": {"site": hex(KEY_SITE), "orig": hex(KEY_ORIG), "new": hex(new_key), "stub": hex(KEY_STUB_VA)},
            "funnel": {"site": hex(FUNNEL_SITE), "orig": hex(FUNNEL_ORIG), "new": hex(new_fb), "tramp": hex(TRAMP_VA)},
            "live": {"site": hex(LIVE_HOOK), "orig": hex(LIVE_ORIG), "new": hex(new_live), "tramp": hex(LIVE_TRAMP_VA)},
            "still": {"site": hex(STILL_HOOK), "orig": hex(STILL_ORIG), "new": hex(new_still), "tramp": hex(STILL_TRAMP_VA)},
            "vis": {"site": hex(VIS_SITE), "orig": hex(VIS_ORIG), "new": hex(new_vis), "stub": hex(VIS_HOOK_VA)},
        },
        "budget": budget,
    }
    with open(REPORT, "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=2)
    print(f"BUILT NOVA v5.0 ZH (External G95LUTS.BIN + 25-Shot Auto-Step): {OUT} ({PLUGIN_SIZE} B) glyphs={n_glyphs} sha256={sha}")


if __name__ == "__main__":
    main()
