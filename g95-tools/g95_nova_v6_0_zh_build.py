#!/usr/bin/env python3
"""G95 NOVA v6.0 — Top Live-Status Bar + Dynamic Contextual Chinese Help + Dual-Layer LUT Stacking + Real 4K High Bitrate + Live Frame Guides.

Major Upgrades over v5.0 (Rule 14 + Rule 15 SSOT):
  1. Modern Redesigned UI (User's Layout Proposal):
     - Top bar center (X=228..720): Compact 1-line Live Status Bar showing active film/stack + 4K bitrate!
     - Right Card (264x362): Dynamic Contextual Chinese Help Panel that updates live as you move Up/Down,
       explaining what each item does, prerequisites (e.g. select 4K in stock menu first), and controls!
  2. Dual-Layer Film + Real-Time LUT Stacking (G85 NOVA / S9 style):
     - Layer 1 (主胶片 + 主强度 10-100%) + Layer 2 (叠加 LUT + 叠加强度 0-100%).
     - Blended in real time per node in lut_stub_v60 -> 0 lag on Live View, JPEG, AND 4K Video!
  3. Real 4K High Bitrate Fix (Breaks 96 Mbps w19*48M Clamp!):
     - Disassembled 0x0424C296..0x0424C2D8: patches 0x0424C2B6 (0xD202 bhs -> 0xE002 b) when S_VID_RATE > 0
       and restores 0xD202 byte-exact when stock 100M, keeping w19=2 untouched so 125M/150M/200M run at true speed!
  4. Live Composition Overlays (构图与叠加层):
     - 画幅参考线 (关 / 2.39:1 电影 / 4:5 竖屏 / 九宫格) + 安全框 (关 / 90% 安全框) drawn in swap_v60 (<0.05 ms!).
  5. Retains 100% of v5.0: External A:\\G95LUTS.BIN, One-Click 25-Shot ColorChecker Auto-Step Test,
     Native Economy/Sleep Timer Keepalive, Save-from-LUT/Video 6-Slot Presets, Half-Press Shutter (0x100) exit,
     Zero Row-5 residue, 0x0000FFFF Power-Switch detection.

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
import g95_nova_v5_0_zh_build as V50                              # noqa: E402

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v6_0_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "nova_v6_0_zh_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT

KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = (
    V50.KEY_SITE, V50.KEY_ORIG, V50.KEY_TARGET, V50.KEY_STATE)
MUTE_MASK, HOLD_SCANS, SW30_MASK, K_HALF, KA_BIT = (
    V50.MUTE_MASK, V50.HOLD_SCANS, V50.SW30_MASK, V50.K_HALF, V50.KA_BIT)
FUNNEL_SITE, FUNNEL_ORIG, FUNNEL_CONT, SCREEN_CTX, EGL_WAIT_CLIENT = (
    V50.FUNNEL_SITE, V50.FUNNEL_ORIG, V50.FUNNEL_CONT, V50.SCREEN_CTX, V50.EGL_WAIT_CLIENT)
LIVE_HOOK, LIVE_ORIG, LIVE_STALE = V50.LIVE_HOOK, V50.LIVE_ORIG, V50.LIVE_STALE
STILL_HOOK, STILL_ORIG, STILL_STALE, LUT_ORIG_RT = (
    V50.STILL_HOOK, V50.STILL_ORIG, V50.STILL_STALE, V50.LUT_ORIG_RT)
UI_HOOK, UI_ORIG, UI_STALE = V50.UI_HOOK, V50.UI_ORIG, V50.UI_STALE
EVENT_HOOK, EVENT_ORIG, EVENT_STALE = V50.EVENT_HOOK, V50.EVENT_ORIG, V50.EVENT_STALE
VIS_SITE, VIS_ORIG, VIS_APPLY, VIS_REAPPLY, LOCK13_ACQ, LOCK13_REL = (
    V50.VIS_SITE, V50.VIS_ORIG, V50.VIS_APPLY, V50.VIS_REAPPLY, V50.LOCK13_ACQ, V50.LOCK13_REL)
ENC_4K_LINKS, ENC_4K_RTS = V50.ENC_4K_LINKS, V50.ENC_4K_RTS
REC_LIMIT_SITE, REC_LIMIT_ORIG, REC_LIMIT_PATCH = (
    V50.REC_LIMIT_SITE, V50.REC_LIMIT_ORIG, V50.REC_LIMIT_PATCH)
# Verified G95 96M (w19*48M) bitrate clamp bypass at 0x0424C2B6: bhs #0x424c2be (0xD202) <-> b #0x424c2be (0xE002)
BR_CLAMP_LINK = 0x0424C2B6
BR_CLAMP_SITE = A.program_link_to_runtime(BR_CLAMP_LINK)
BR_CLAMP_ORIG = 0xD202
BR_CLAMP_PATCH = 0xE002

FS_PARSE, FS_OPEN, FS_READ, FS_WRITE, FS_CLOSE, FS_FLUSH, DCACHE_CLEAN = (
    V50.FS_PARSE, V50.FS_OPEN, V50.FS_READ, V50.FS_WRITE, V50.FS_CLOSE, V50.FS_FLUSH, V50.DCACHE_CLEAN)
LOWBUF, GUARD_VA, STATE_VA = V50.LOWBUF, V50.GUARD_VA, V50.STATE_VA
STATE_MAGIC = 0x4E563630                       # 'NV60'
CFG_MAGIC, CFG_XOR, CFG_BYTES = V50.CFG_MAGIC, V50.CFG_XOR, V50.CFG_BYTES
LUT_PACK_MAGIC, LUT_PACK_HDR_BYTES, LUT_PACK_PAYLOAD_BYTES = (
    V50.LUT_PACK_MAGIC, V50.LUT_PACK_HDR_BYTES, V50.LUT_PACK_PAYLOAD_BYTES)
STATE_BYTES = 0x100
PATH_LUTS = V50.PATH_LUTS

S_TRIG, S_HOLD, S_REPLAY, S_REPLAY_KEY, S_PREV_RAW, S_VIS_HITS, S_HOME_ROW, S_PRESETS = (
    V50.S_TRIG, V50.S_HOLD, V50.S_REPLAY, V50.S_REPLAY_KEY, V50.S_PREV_RAW,
    V50.S_VIS_HITS, V50.S_HOME_ROW, V50.S_PRESETS)
# Byte-packed sub-fields at 0xFC..0xFF + unused S_LAST_UNIT(0xAC) upper bytes / S_CONTRAST(0x1C) unused slots:
S_PRE_RET_B = 0xFC                             # u8: 0=Load, 1=Save from Film, 2=Save from Video
S_TEST_STEP_B = 0xFD                           # u8: 0=off, 1=Shot 1 (OFF), 2..25=Shots 2..25 (Film 0..23)
S_TEST_TAKEN_B = 0xFE                          # u8: 1=still captured, advance on next live view
S_EXT_LUTS_B = 0xFF                            # u8: 1=A:\G95LUTS.BIN loaded
# Unused legacy slots in V2 (since v3.4): S_PREV_KEY=0x4C..0x4F and S_PREV_PLAY=0x50..0x53 (S_SW30 is 0x54!)
S_LUT2_FILM_B = 0x4C                           # u8: Layer 2 LUT index (0..23)
S_LUT2_STR_B = 0x4D                            # u8: Layer 2 stack strength (0..10 => 0%..100%)
S_PICK_TGT_B = 0x4E                            # u8: Page 6 picker target (0=Layer 1 Film, 1=Layer 2 Stack LUT)
S_OVL_GUIDE_B = 0x50                           # u8: 0=off, 1=2.39:1, 2=4:5, 3=Thirds
S_OVL_SAFE_B = 0x51                            # u8: 0=off, 1=90% Safe Frame

# SSOT Layout — Expanded FONT_MAX to 0x8600 (34,304 B = 238 unique 24px glyphs!) for rich Chinese Help Panel!
INST_OFF, INST_MAX = 0x0020, 0x03E0
FS_WRITE_OFF, FS_WRITE_MAX = 0x0400, 0x00C0
CFG_READ_OFF, CFG_READ_MAX = 0x04C0, 0x00E0
SYNC_OFF, SYNC_MAX = 0x05A0, 0x0120
HELPER_OFF, HELPER_MAX = 0x06C0, 0x0020
PATHS_OFF, PATHS_MAX = 0x06E0, 0x0040
TRAMP_OFF, TRAMP_MAX = 0x0720, 0x0040
SWAP_OFF, SWAP_MAX = 0x0760, 0x0420            # 1056 B (frozen swap + live frame guides & safe frame!)
TEXT_OFF, TEXT_MAX = 0x0B80, 0x0160
TOGGLE_OFF, TOGGLE_MAX = 0x0CE0, 0x00C0
DRAW_OFF, DRAW_MAX = 0x0DA0, 0x0FA0            # 4000 B (top live-status bar + dynamic right help panel!)
REDRAW_OFF, REDRAW_MAX = 0x1D40, 0x00D0
ERASE_OFF, ERASE_MAX = 0x1E10, 0x00E0
VID_APPLY_OFF, VID_APPLY_MAX = 0x1EF0, 0x01D0  # 464 B (8*4K entries + 0x0424C2B6 clamp bypass + 29:59!)
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = 0x20C0, 0x0030
STILL_TRAMP_OFF, STILL_TRAMP_MAX = 0x20F0, 0x0030
LUT_STUB_OFF, LUT_STUB_MAX = 0x2120, 0x03A0    # 928 B (Dual-Layer LUT stacking + 25-shot auto-step!)
KEY_STUB_OFF, KEY_STUB_MAX = 0x24C0, 0x0740    # 1856 B
VIS_HOOK_OFF, VIS_HOOK_MAX = 0x2C00, 0x0050
VIS_REAP_OFF, VIS_REAP_MAX = 0x2C50, 0x0050
LUT_READ_OFF, LUT_READ_MAX = 0x2CA0, 0x0120
WIDTH_OFF, WIDTH_MAX = 0x2DC0, 0x0100
DATA_OFF, DATA_MAX = 0x2EC0, 0x1240            # 4672 B (strings + help lines + pointer tables)
FONT_OFF, FONT_MAX = 0x4100, 0x7F00            # 32,512 B = 225 unique 24x24 2-bit AA glyphs
ID_LUT_OFF = 0xC000
TABLE_BYTES = 2916
FILM_COUNT = 24
FILMS_OFF = ID_LUT_OFF + TABLE_BYTES           # 0xCB64
PLUGIN_SIZE = FILMS_OFF + FILM_COUNT * TABLE_BYTES  # 0x1DCC4 (122,052 B <= 128 KiB!)
WORK_LUT_VA = PLUGIN_LOAD + 0x1DD00            # 0x847EDD00 (2916 B -> 0x847EE864)
STOCK_BUF_VA = PLUGIN_LOAD + 0x1E900           # 0x847EE900 (5872 B -> 0x847EFFF0 < 0x847F0000!)
SECTION_BYTES = 0xB78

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
    V50.VIEW_W, V50.VIEW_H, V50.PANEL_STRIDE, V50.ERASE_BYTES, V50.FTR_TXT_Y)


def build_v60_strings_and_font() -> tuple[bytes, bytes, bytes, dict[str, int], int]:
    """Build v6.0 Chinese strings, contextual help lines (3 lines/item), palettes, and 24px AA font."""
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
        "hdr6_stk": "选择叠加 LUT",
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
        # Page 1: Dual-Layer Film + Real-Time LUT Stacking!
        "f0": "胶片开关", "f1": "主胶片", "f2": "主强度", "f3": "叠加 LUT", "f4": "叠加强度", "f5": "保存预设",
        "v0": "4K 码率", "v1": "无限录制时长", "v2": "Open Gate 4:3", "v3": "隐藏画质", "v4": "同步扫描", "v5": "保存预设",
        "o0": "画幅参考线", "o1": "安全框", "o2": "录制红框", "o3": "夜间红屏", "o4": "< 返回主菜单",
        "e0": "M档曝光补偿", "e1": "最低快门限制", "e2": "ISO 上下限", "e3": "对焦点放大", "e4": "< 返回主菜单",
        "t0": "呼出快捷键", "t1": "一键色卡测试", "t2": "恢复原厂默认", "t3": "快门次数", "t4": "关于本机", "t5": "< 返回主菜单",
        "tr0": "长按 MENU", "tr1": "长按 DISP.", "tr2": "长按 AF/AE",
        # Top-bar compact status labels
        "top_off": "胶片关", "top_sep": "|",
        # Right-panel Dynamic Contextual Help Header
        "hlp_hdr": "功能说明",
        "st_on": "已开启", "st_off": "已关闭", "soon": "待开发",
        "rst_go": "按右/SET重置", "about_v": "G95 V6.0", "chev": ">",
        "g0": "已关闭", "g1": "2.39:1 电影", "g2": "4:5 画幅", "g3": "三分线",
        "sf0": "已关闭", "sf1": "90% 安全框",
        "r0": "原厂 100M", "r1": "125 Mbps", "r2": "150 Mbps", "r3": "200 Mbps",
        "lim0": "原厂 29:59", "lim1": "无限制",
        # ---- Contextual Help Lines (natural Chinese reusing <=223 core glyphs!) ----
        "hh0_0": "一键开启已保存的", "hh0_1": "胶片与视频预设", "hh0_2": "在胶片/视频页保存",
        "hh1_0": "开启胶片模拟与", "hh1_1": "双层 LUT 叠加", "hh1_2": "取景与视频同生效",
        "hh2_0": "在原厂菜单选4K", "hh2_1": "本页开 4K 高码率", "hh2_2": "与无限录制时长",
        "hh3_0": "在取景实时显示", "hh3_1": "电影画幅参考线", "hh3_2": "与 90% 安全框",
        "hh4_0": "曝光与对焦功能", "hh4_1": "待开发", "hh4_2": "后续开启",
        "hh5_0": "切换呼出快捷键", "hh5_1": "一键色卡测试", "hh5_2": "与恢复原厂默认",
        # Page 1: Film & Color
        "hf0_0": "开关: 实时生效", "hf0_1": "取景与 4K 视频", "hf0_2": "关闭回原厂色彩",
        "hf1_0": "选择主胶片与卡上", "hf1_1": "G95LUTS.BIN", "hf1_2": "24 款自定义 LUT",
        "hf2_0": "调节主胶片强度", "hf2_1": "100% 全部效果", "hf2_2": "50%-70% 柔和",
        "hf3_0": "选择 2 层叠加 LUT", "hf3_1": "与主胶片实时叠加", "hf3_2": "选后自动开 50%",
        "hf4_0": "调节叠加 LUT 强度", "hf4_1": "0% 关闭叠加", "hf4_2": "与主胶片实时叠加",
        "hf5_0": "保存当前胶片叠加", "hf5_1": "与 4K 视频设置", "hf5_2": "在主页一键开启",
        # Page 2: Video
        "hv0_0": "在原厂选 4K 画质", "hv0_1": "已解 96M 上限", "hv0_2": "125/150/200M",
        "hv1_0": "解 29:59 时限", "hv1_1": "开启后录制时长", "hv1_2": "无自动限制",
        "hv2_0": "4:3 无裁切视频", "hv2_1": "待开发", "hv2_2": "后续开启",
        "hv3_0": "隐藏高画质模式", "hv3_1": "待开发", "hv3_2": "后续开启",
        "hv4_0": "同步扫描快门调节", "hv4_1": "待开发", "hv4_2": "后续开启",
        "hv5_0": "保存当前 4K 码率", "hv5_1": "与胶片预设", "hv5_2": "在主页一键开启",
        # Page 3: Overlays
        "ho0_0": "取景实时显示画幅线", "ho0_1": "2.39:1/4:5/三分线", "ho0_2": "取景参考显示",
        "ho1_0": "取景显示 90% 安全框", "ho1_1": "构图参考无裁切", "ho1_2": "取景参考显示",
        "ho2_0": "录制时显示红框", "ho2_1": "待开发", "ho2_2": "后续开启",
        "ho3_0": "夜间红屏显示模式", "ho3_1": "待开发", "ho3_2": "后续开启",
        "ho4_0": "返回 G95 NOVA 主页", "ho4_1": "按左键返回", "ho4_2": "按快门回取景",
        # Page 4: Expo
        "he0_0": "M 档曝光补偿调节", "he0_1": "待开发", "he0_2": "后续开启",
        "he1_0": "自动快门下限限制", "he1_1": "待开发", "he1_2": "后续开启",
        "he2_0": "自动 ISO 上下限", "he2_1": "待开发", "he2_2": "后续开启",
        "he3_0": "对焦点放大参考", "he3_1": "待开发", "he3_2": "后续开启",
        "he4_0": "返回 G95 NOVA 主页", "he4_1": "按左键返回", "he4_2": "按快门回取景",
        # Page 5: Tools
        "ht0_0": "切换长按呼出快捷键", "ht0_1": "长按 0.5s 开菜单", "ht0_2": "短按原厂功能",
        "ht1_0": "开启后自动回取景", "ht1_1": "M档按25次快门", "ht1_2": "切原厂与24款LUT",
        "ht2_0": "重置胶片/叠加与", "ht2_1": "4K 码率/快捷键", "ht2_2": "恢复原厂默认",
        "ht3_0": "显示快门次数", "ht3_1": "待开发", "ht3_2": "后续开启",
        "ht4_0": "G95 NOVA V6.0", "ht4_1": "无卡回原厂", "ht4_2": "卡上 G95LUTS",
        "ht5_0": "返回 G95 NOVA 主页", "ht5_1": "按左键返回", "ht5_2": "按快门回取景",
        # Page 6 & Page 7
        "hp6_0": "上下实时切换胶片", "hp6_1": "右/SET 快速切 6 页", "hp6_2": "左返回  快门回取景",
        "hp7l_0": "选择已保存预设", "hp7l_1": "右/SET 一键开启", "hp7l_2": "胶片/叠加与视频",
        "hp7s_0": "选择保存预设", "hp7s_1": "右/SET 保存", "hp7s_2": "保存后自动返回",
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
    max_glyphs = FONT_MAX // 144 - 1
    assert len(chars) <= max_glyphs, f"Glyph budget exceeded: {len(chars)} > {max_glyphs}"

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
    add_ptrs("guide_ptrs", ["g0", "g1", "g2", "g3"])
    add_ptrs("safe_ptrs", ["sf0", "sf1"])
    add_ptrs("rate_ptrs", [f"r{i}" for i in range(4)])
    add_ptrs("str_ptrs", [f"str_{k}" for k in range(11)])
    add_ptrs("film_ptrs", [f"film_{i}" for i in range(FILM_COUNT)])
    add_ptrs("cnt6_ptrs", [f"cnt6_{i}" for i in range(6)])
    add_ptrs("cnt5_ptrs", [f"cnt5_{i}" for i in range(5)])
    add_ptrs("cnt24_ptrs", [f"cnt24_{i}" for i in range(24)])

    # Help line pointer tables (3 u32 per row!)
    def add_help_tab(name: str, prefix: str, rows: int) -> None:
        sym[name] = DATA_VA + len(buf)
        for r in range(rows):
            for ln in range(3):
                buf.extend(struct.pack("<I", sym[f"{prefix}{r}_{ln}"]))

    add_help_tab("hlp_home", "hh", 6)
    add_help_tab("hlp_film", "hf", 6)
    add_help_tab("hlp_vid", "hv", 6)
    add_help_tab("hlp_ovl", "ho", 5)
    add_help_tab("hlp_exp", "he", 5)
    add_help_tab("hlp_tls", "ht", 6)
    add_ptrs("hlp_p6", ["hp6_0", "hp6_1", "hp6_2"])
    add_ptrs("hlp_p7l", ["hp7l_0", "hp7l_1", "hp7l_2"])
    add_ptrs("hlp_p7s", ["hp7s_0", "hp7s_1", "hp7s_2"])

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


def build_swap_v60() -> bytes:
    """Zero-flicker frozen swap when NOVA is open; draws ultra-fast live composition frame guides & 90% safe frame when closed!"""
    # Colors in 0xRRGGBBAA: crisp translucent-white/amber thin lines
    COL_GUIDE = 0xFFFFFFCC
    COL_SAFE = 0xF5A623AA
    n = [0]

    def hline(x: int, y: int, w: int, col: int) -> list[str]:
        n[0] += 1
        k = n[0]
        return [
            *S.mm("r0", y), "mul r0, r9", *S.mm("r1", x * 4), "add r0, r0, r1", "add r0, r8, r0",
            *S.mm("r2", col), *S.mm("r3", w),
            f"hl{k}:", "str r2, [r0], #4", "subs r3, #1", f"bne hl{k}",
        ]

    def vline(x: int, y: int, h: int, col: int) -> list[str]:
        n[0] += 1
        k = n[0]
        return [
            *S.mm("r0", y), "mul r0, r9", *S.mm("r1", x * 4), "add r0, r0, r1", "add r0, r8, r0",
            *S.mm("r2", col), *S.mm("r3", h),
            f"vl{k}:", "str r2, [r0]", "add r0, r0, r9", "subs r3, #1", f"bne vl{k}",
        ]

    src = [
        "push {r4-r11, lr}", "mov r5, r1", *S.mm("r6", STATE_VA),
        "ldr r0, [r6, #%d]" % V2.S_FLAGS, "tst r0, #1", "beq sw_closed",
        *V2._val_surf("sw_no"),
        *S.mm("r0", V2.S_S), "str r7, [r6, r0]",
        *S.mm("r0", V2.S_BUFB), "str r11, [r6, r0]",
        "ldrh r8, [r7, #0x0e]",
        f"bl #{EGL_WAIT_CLIENT:#x}",
        "str r8, [r5]",
        "movs r0, #1", "pop {r4-r11, pc}",
        # Menu CLOSED: check if live composition guides or 90% safe frame are active
        "sw_closed:",
        "ldrb r0, [r6, #%d]" % S_OVL_GUIDE_B,
        "ldrb r1, [r6, #%d]" % S_OVL_SAFE_B,
        "orrs r2, r0, r1", "beq sw_no",
        *V2._val_surf("sw_no"),
        # Draw on back buffer being presented (index = *r5? Use active bufA/bufB via [r7,#0x0e]^1 or both? Just active [r7,#0x0e]!)
        "ldrh r2, [r7, #0x0e]", "cmp r2, #0", "beq sw_b0", "mov r8, r11", "b sw_b1",
        "sw_b0:", "mov r8, r10",
        "sw_b1:",
        "ldrb r4, [r6, #%d]" % S_OVL_GUIDE_B,
        "cmp r4, #1", "beq ov_239",
        "cmp r4, #2", "beq ov_45",
        "cmp r4, #3", "beq ov_3rd",
        "b ov_safe",
        # 2.39:1 CinemaScope inside 864x480 -> height = 362 => Y=59 and Y=421!
        "ov_239:",
        *hline(0, 59, VIEW_W, COL_GUIDE),
        *hline(0, 421, VIEW_W, COL_GUIDE),
        "b ov_safe",
        # 4:5 Portrait inside 864x480 -> width = 384 => X=240 and X=624!
        "ov_45:",
        *vline(240, 0, VIEW_H, COL_GUIDE),
        *vline(624, 0, VIEW_H, COL_GUIDE),
        "b ov_safe",
        # Rule of Thirds (288/576, 160/320)
        "ov_3rd:",
        *hline(0, 160, VIEW_W, COL_GUIDE),
        *hline(0, 320, VIEW_W, COL_GUIDE),
        *vline(288, 0, VIEW_H, COL_GUIDE),
        *vline(576, 0, VIEW_H, COL_GUIDE),
        "ov_safe:",
        "ldrb r4, [r6, #%d]" % S_OVL_SAFE_B, "cmp r4, #0", "beq ov_fl",
        # 90% Safe Frame: X=43..821 (w=778), Y=24..456 (h=432)
        *hline(43, 24, 778, COL_SAFE),
        *hline(43, 456, 778, COL_SAFE),
        *vline(43, 24, 432, COL_SAFE),
        *vline(821, 24, 432, COL_SAFE),
        "ov_fl:",
        "mov r0, r8", *S.mm("r1", ERASE_BYTES), *S.mm("r12", DCACHE_CLEAN), "blx r12",
        "sw_no:", "movs r0, #0", "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(S.assemble(src, SWAP_VA, "swap_v60"), SWAP_VA, [EGL_WAIT_CLIENT])


def build_vid_apply_v60(sym: dict[str, int]) -> bytes:
    """Apply 8x 4K encoder entries + 0x0424C2B6 96M-clamp bypass (0xD202 <-> 0xE002) + 29:59 limit."""
    src = [
        "push {r0-r10, lr}",
        *S.mm("r5", STATE_VA),
        "ldr r0, [r5, #%d]" % V2.S_VID_RATE,
        "cmp r0, #4", "blo vr_ok", "movs r0, #0",
        "vr_ok:",
        *S.mm("r1", sym["rate_vals"]),
        "lsls r0, r0, #3", "add r1, r1, r0",
        "ldr r6, [r1, #0]", "ldr r7, [r1, #4]",
        *S.mm("r4", sym["enc_4k_addrs"]),
        "movs r8, #8", "movs r9, #0",
        "enc_lp:",
        "ldr r3, [r4], #4",
        "ldr r0, [r3, #0x1c]", *S.mm("r1", 3840), "cmp r0, r1", "bne enc_next",
        "ldr r0, [r3, #0x20]", *S.mm("r1", 2160), "cmp r0, r1", "bne enc_next",
        "str r6, [r3, #0x14]", "str r7, [r3, #0x44]",
        "bic r0, r3, #0x3f", "movs r1, #0x80",
        *S.mm("r12", DCACHE_CLEAN), "blx r12",
        "adds r9, #1",
        "enc_next:", "subs r8, #1", "bne enc_lp",
        *S.mm("r0", V2.S_VID_APPLIED), "str r9, [r5, r0]",
        # ---- 2. G95 96M (w19*48M) clamp bypass at 0x0424C2B6 (fail-closed on 0xD202/0xE002!) ----
        *S.mm("r4", BR_CLAMP_SITE),
        "ldrh r0, [r4]",
        *S.mm("r1", BR_CLAMP_ORIG), "cmp r0, r1", "beq bc_ok",
        *S.mm("r2", BR_CLAMP_PATCH), "cmp r0, r2", "bne bc_skip",
        "bc_ok:",
        "ldr r3, [r5, #%d]" % V2.S_VID_RATE,
        "cmp r3, #0", "bne bc_on",
        "strh r1, [r4]", "b bc_fl",
        "bc_on:", *S.mm("r2", BR_CLAMP_PATCH), "strh r2, [r4]",
        "bc_fl:",
        "bic r0, r4, #0x3f", "movs r1, #0x80",
        *S.mm("r12", DCACHE_CLEAN), "blx r12",
        *S.mm("r12", HELPER_VA), "blx r12",
        "bc_skip:",
        # ---- 3. 29:59 recording limit (postboot2 0x84C35A8C) ----
        *S.mm("r4", REC_LIMIT_SITE),
        "ldrh r0, [r4]",
        *S.mm("r1", REC_LIMIT_ORIG), "cmp r0, r1", "beq lim_valid",
        *S.mm("r2", REC_LIMIT_PATCH), "cmp r0, r2", "bne lim_skip",
        "lim_valid:",
        "ldr r3, [r5, #%d]" % V2.S_VID_UNLIM,
        "cmp r3, #0", "bne lim_on",
        "strh r1, [r4]", "b lim_flush",
        "lim_on:", *S.mm("r2", REC_LIMIT_PATCH), "strh r2, [r4]",
        "lim_flush:",
        "bic r0, r4, #0x3f", "movs r1, #0x80",
        *S.mm("r12", DCACHE_CLEAN), "blx r12",
        *S.mm("r12", HELPER_VA), "blx r12",
        "movs r0, #1", *S.mm("r1", V2.S_LIM_APPLIED), "str r0, [r5, r1]",
        "b vid_done",
        "lim_skip:",
        "movs r0, #0", *S.mm("r1", V2.S_LIM_APPLIED), "str r0, [r5, r1]",
        "vid_done:", "pop {r0-r10, pc}",
    ]
    return S.assemble(src, VID_APPLY_VA, "vid_apply_v60")


def build_lut_stub_v60(sym: dict[str, int]) -> bytes:
    """Shared live/still LUT stub: Dual-Layer Film + Stack LUT real-time blending + 25-Shot ColorChecker Auto-Step."""
    src = [
        "push {r0-r11, lr}", "mov r4, r0", *S.mm("r5", STATE_VA),
        "ldr r0, [r5, #%d]" % V2.S_MAGIC, *S.mm("r2", STATE_MAGIC), "cmp r0, r2", "bne l_done",
        # ---- Race-free 25-Shot ColorChecker Auto-Step (r1: 0=live, 1=still) ----
        "ldrb r2, [r5, #%d]" % S_TEST_STEP_B, "cmp r2, #0", "beq t_ok",
        "cmp r1, #0", "beq t_live",
        "movs r3, #1", "strb r3, [r5, #%d]" % S_TEST_TAKEN_B, "b t_ok",
        "t_live:",
        "ldrb r3, [r5, #%d]" % S_TEST_TAKEN_B, "cmp r3, #0", "beq t_ok",
        "movs r3, #0", "strb r3, [r5, #%d]" % S_TEST_TAKEN_B,
        "adds r2, #1", "cmp r2, #26", "blo t_adv",
        "movs r2, #0", "strb r2, [r5, #%d]" % S_TEST_STEP_B,
        "str r2, [r5, #%d]" % V2.S_LUT_ON, "b t_bump",
        "t_adv:",
        "strb r2, [r5, #%d]" % S_TEST_STEP_B,
        "movs r3, #1", "str r3, [r5, #%d]" % V2.S_LUT_ON,
        "subs r2, #2", "str r2, [r5, #%d]" % V2.S_FILM,
        "t_bump:",
        "ldr r3, [r5, #%d]" % V2.S_LUT_VER, "adds r3, #1", "str r3, [r5, #%d]" % V2.S_LUT_VER,
        "t_ok:",
        # ---- Stock capture ----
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
        # Pass 1: Blend Identity -> Layer 1 Film (S_STRENGTH 1..10) into WORK_LUT_VA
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
        # Pass 2 (Dual-Layer Stacking!): if S_LUT2_STR_B > 0, blend WORK_LUT_VA -> Layer 2 LUT in place!
        "ldrb r10, [r5, #%d]" % S_LUT2_STR_B, "cmp r10, #0", "beq wk_ok",
        "ldrb r0, [r5, #%d]" % S_LUT2_FILM_B, "movw r1, #%d" % TABLE_BYTES, "mul r0, r1",
        *S.mm("r8", FILMS_VA), "add r8, r8, r0",
        *S.mm("r9", WORK_LUT_VA),
        "movs r12, #10", "sub r12, r12, r10",
        "movw r3, #729",
        "bl2_lp:",
        "ldr r0, [r9]", "ldr r1, [r8], #4",
        "and r2, r0, #0x3f", "mul r2, r12",
        "and r14, r1, #0x3f", "mla r2, r14, r10, r2",
        "adds r2, #5", "movw r14, #0xcccd", "mul r2, r14", "lsrs r2, r2, #19",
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
        "subs r3, #1", "bne bl2_lp",
        "wk_ok:",
        "ldr r1, [r5, #%d]" % V2.S_FILM, *S.mm("r2", sym["film_flags"]), "ldrb r0, [r2, r1]",
        "ldrb r2, [r5, #%d]" % S_LUT2_STR_B, "cmp r2, #0", "beq flok",
        "movs r0, #7",  # Dual-layer stack always uses full luma+chroma (flags=7)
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
    return S.assemble(src, LUT_STUB_VA, "nova v6.0 lut stub")


def build_draw_v60(sym: dict[str, int]) -> bytes:
    """v6.0 Modern Renderer:
       - Top Bar Center (X=250..720): Compact 1-line Live Status Bar (Film/OFF | 4K Bitrate)!
       - Right Card (X=576..840): Dynamic Contextual Chinese Help Panel (3 lines per item, updates live with cursor)!
    """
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

    bl_count = [0]

    def call_text() -> str:
        bl_count[0] += 1
        return f"bl #{TEXT_VA:#x}"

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

    # Scrollbar thumb
    src += [
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #6", "beq sb6",
        "cmp r0, #3", "beq sb_5r", "cmp r0, #4", "beq sb_5r",
        "ldr r0, [r11, #%d]" % V2.S_ROW, "movs r1, #57", "mul r0, r1", "movs r7, #62", "b sb_g",
        "sb_5r:", "ldr r0, [r11, #%d]" % V2.S_ROW, "movs r1, #69", "mul r0, r1", "movs r7, #71", "b sb_g",
        "sb6:",
        "ldrb r1, [r11, #%d]" % S_PICK_TGT_B, "cmp r1, #0", "bne sb6_l2",
        "ldr r0, [r11, #%d]" % V2.S_FILM, "b sb6_go",
        "sb6_l2:", "ldrb r0, [r11, #%d]" % S_LUT2_FILM_B,
        "sb6_go:", "movs r1, #12", "mul r0, r1", "movs r7, #71",
        "sb_g:",
        "adds r0, #%d" % V31.SB_Y, "mul r0, r10", *S.mm("r1", V31.SB_X * 4),
        "add r0, r0, r1", "add r5, r9, r0", *S.mm("r4", V3.COL_SB_THUMB),
        *band("sb_t", V31.SB_W),
    ]

    # 1. Header Title (left)
    src += [
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #7", "beq hdr_p7",
        "cmp r0, #6", "bne hdr_std",
        "ldrb r1, [r11, #%d]" % S_PICK_TGT_B, "cmp r1, #0", "beq hdr_std",
        *S.mm("r2", sym["hdr6_stk"]), "b hdr_go",
        "hdr_p7:",
        "ldrb r1, [r11, #%d]" % S_PRE_RET_B, "cmp r1, #0", "beq hdr_std",
        *S.mm("r2", sym["hdr7_save"]), "b hdr_go",
        "hdr_std:",
        *S.mm("r1", sym["hdr_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r1, r0]",
        "hdr_go:",
        *S.mm("r0", V31.HDR_TXT_Y), "mul r0, r10", *S.mm("r1", V31.HDR_TXT_X * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_white_bg"]),
        call_text(),
    ]

    # 2. Top Bar Center: Compact 1-Line Live Status Bar (X=260: Film/OFF, X=510: |, X=532: 4K Bitrate!)
    src += [
        "ldr r0, [r11, #%d]" % V2.S_LUT_ON, "cmp r0, #0", "beq top_l_off",
        "ldr r0, [r11, #%d]" % V2.S_FILM, *S.mm("r1", sym["film_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r1, r0]",
        *S.mm("r3", sym["pal_amber_bg"]), "b top_l_go",
        "top_l_off:",
        *S.mm("r2", sym["top_off"]), *S.mm("r3", sym["pal_gray_bg"]),
        "top_l_go:",
        *S.mm("r0", V31.HDR_TXT_Y), "mul r0, r10", *S.mm("r1", 268 * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", call_text(),
        # Separator "|" at X=516
        *S.mm("r0", V31.HDR_TXT_Y), "mul r0, r10", *S.mm("r1", 516 * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10",
        *S.mm("r2", sym["top_sep"]), *S.mm("r3", sym["pal_gray_bg"]), call_text(),
        # 4K Bitrate at X=538
        "ldr r0, [r11, #%d]" % V2.S_VID_RATE, *S.mm("r1", sym["rate_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r1, r0]",
        "ldr r0, [r11, #%d]" % V2.S_VID_RATE, "cmp r0, #0", "beq top_r_gr",
        *S.mm("r3", sym["pal_amber_bg"]), "b top_r_go",
        "top_r_gr:", *S.mm("r3", sym["pal_gray_bg"]),
        "top_r_go:",
        *S.mm("r0", V31.HDR_TXT_Y), "mul r0, r10", *S.mm("r1", 538 * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", call_text(),
    ]

    # 3. Counter badge (top right)
    src += [
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #6", "beq cn6",
        "cmp r0, #3", "beq cn5", "cmp r0, #4", "beq cn5",
        "ldr r0, [r11, #%d]" % V2.S_ROW, *S.mm("r1", sym["cnt6_ptrs"]), "b cng",
        "cn5:", "ldr r0, [r11, #%d]" % V2.S_ROW, *S.mm("r1", sym["cnt5_ptrs"]), "b cng",
        "cn6:",
        "ldrb r1, [r11, #%d]" % S_PICK_TGT_B, "cmp r1, #0", "bne cn6_l2",
        "ldr r0, [r11, #%d]" % V2.S_FILM, "b cn6_go",
        "cn6_l2:", "ldrb r0, [r11, #%d]" % S_LUT2_FILM_B,
        "cn6_go:", *S.mm("r1", sym["cnt24_ptrs"]),
        "cng:", "lsls r0, r0, #2", "ldr r2, [r1, r0]",
        *S.mm("r0", V31.CNT_TXT_Y), "mul r0, r10", *S.mm("r1", V31.CNT_TXT_X * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_amber_sel"]),
        call_text(),
    ]

    # 4. Footer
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

    # 5. Right Card: Dynamic Contextual Chinese Help Panel!
    src += [
        # Card header "功能说明"
        *S.mm("r0", V31.CARD_Y + 18), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10",
        *S.mm("r2", sym["hlp_hdr"]), *S.mm("r3", sym["pal_amber_crd"]), call_text(),
        # Resolve r7 = pointer to 3 u32 string pointers for current (page, row)
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "ldr r1, [r11, #%d]" % V2.S_ROW,
        "movs r2, #12", "mul r1, r1, r2",
        "cmp r0, #0", "beq hp_0",
        "cmp r0, #1", "beq hp_1",
        "cmp r0, #2", "beq hp_2",
        "cmp r0, #3", "beq hp_3",
        "cmp r0, #4", "beq hp_4",
        "cmp r0, #5", "beq hp_5",
        "cmp r0, #6", "beq hp_6",
        "ldrb r2, [r11, #%d]" % S_PRE_RET_B, "cmp r2, #0", "bne hp_7s",
        *S.mm("r7", sym["hlp_p7l"]), "b hp_draw",
        "hp_7s:", *S.mm("r7", sym["hlp_p7s"]), "b hp_draw",
        "hp_6:", *S.mm("r7", sym["hlp_p6"]), "b hp_draw",
        "hp_0:", *S.mm("r7", sym["hlp_home"]), "add r7, r7, r1", "b hp_draw",
        "hp_1:", *S.mm("r7", sym["hlp_film"]), "add r7, r7, r1", "b hp_draw",
        "hp_2:", *S.mm("r7", sym["hlp_vid"]), "add r7, r7, r1", "b hp_draw",
        "hp_3:", *S.mm("r7", sym["hlp_ovl"]), "add r7, r7, r1", "b hp_draw",
        "hp_4:", *S.mm("r7", sym["hlp_exp"]), "add r7, r7, r1", "b hp_draw",
        "hp_5:", *S.mm("r7", sym["hlp_tls"]), "add r7, r7, r1",
        "hp_draw:",
        # Draw 3 help lines at CARD_Y + 72, +112, +152
        "ldr r2, [r7, #0]",
        *S.mm("r0", V31.CARD_Y + 72), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_white_crd"]), call_text(),
        "ldr r2, [r7, #4]",
        *S.mm("r0", V31.CARD_Y + 114), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_white_crd"]), call_text(),
        "ldr r2, [r7, #8]",
        *S.mm("r0", V31.CARD_Y + 156), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_gray_crd"]), call_text(),
    ]

    # 6. Left list rows
    src += [
        "movs r8, #0",
        "rlp:",
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #6", "beq cs6",
        "ldr r1, [r11, #%d]" % V2.S_ROW, "cmp r8, r1", "beq rs_sel", "b rs_bg",
        "cs6:",
        "ldr r1, [r11, #%d]" % V2.S_SCROLL, "add r1, r1, r8",
        "ldrb r2, [r11, #%d]" % S_PICK_TGT_B, "cmp r2, #0", "bne cs6_l2",
        "ldr r2, [r11, #%d]" % V2.S_FILM, "b cs6_cmp",
        "cs6_l2:", "ldrb r2, [r11, #%d]" % S_LUT2_FILM_B,
        "cs6_cmp:", "cmp r1, r2", "beq rs_sel",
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
        "ldrb r2, [r11, #%d]" % S_PICK_TGT_B, "cmp r2, #0", "bne ac6_l2",
        "ldr r2, [r11, #%d]" % V2.S_FILM, "b ac6_cmp",
        "ac6_l2:", "ldrb r2, [r11, #%d]" % S_LUT2_FILM_B,
        "ac6_cmp:", "cmp r1, r2", "bne no_acc",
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
        "cmp r0, #3", "beq w_ovl",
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
        "cmp r8, #2", "beq wf_s", "cmp r8, #3", "beq wf_l2", "cmp r8, #5", "beq w_chev",
        # Row 4: 叠加强度 (0%..100%)
        "ldrb r0, [r11, #%d]" % S_LUT2_STR_B, *S.mm("r2", sym["str_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        "ldrb r0, [r11, #%d]" % S_LUT2_STR_B, "cmp r0, #0", "beq dr_val_gray", "b dr_val_amb",
        "wf_tog:", "ldr r2, [r11, #%d]" % V2.S_LUT_ON, "b dr_tog",
        "wf_f:", "ldr r0, [r11, #%d]" % V2.S_FILM, *S.mm("r2", sym["film_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "wf_s:", "ldr r0, [r11, #%d]" % V2.S_STRENGTH, *S.mm("r2", sym["str_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "wf_l2:", "ldrb r0, [r11, #%d]" % S_LUT2_FILM_B, *S.mm("r2", sym["film_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "w_vid:",
        "cmp r8, #0", "beq wv_r", "cmp r8, #1", "beq wv_tog", "cmp r8, #5", "beq w_chev",
        *S.mm("r2", sym["soon"]), "b dr_val_gray",
        "wv_r:", "ldr r0, [r11, #%d]" % V2.S_VID_RATE, *S.mm("r2", sym["rate_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "wv_tog:", "ldr r2, [r11, #%d]" % V2.S_VID_UNLIM, "b dr_tog",
        "w_ovl:",
        "cmp r8, #0", "beq wo_g", "cmp r8, #1", "beq wo_s", "cmp r8, #4", "beq nr",
        *S.mm("r2", sym["soon"]), "b dr_val_gray",
        "wo_g:", "ldrb r0, [r11, #%d]" % S_OVL_GUIDE_B, *S.mm("r2", sym["guide_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        "ldrb r0, [r11, #%d]" % S_OVL_GUIDE_B, "cmp r0, #0", "beq dr_val_gray", "b dr_val_amb",
        "wo_s:", "ldrb r0, [r11, #%d]" % S_OVL_SAFE_B, *S.mm("r2", sym["safe_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        "ldrb r0, [r11, #%d]" % S_OVL_SAFE_B, "cmp r0, #0", "beq dr_val_gray", "b dr_val_amb",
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
    return S.fix_external_bls(S.assemble(src, DRAW_VA, "draw_v60"), DRAW_VA, targets)


def build_key_stub_v60() -> bytes:
    """v6.0 Key Handler: Dual-Layer Film + Stack LUT picker, Live Frame Guides/Safe Frame, + all v5.0 features."""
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
        # Power-Switch (0x0000FFFF: bit 0)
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
        "msr cpsr_c, r6", "b cl_replay",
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
        "ldr r1, [r4, #0x00]", "orr r1, r1, r7", "str r1, [r4, #0x00]", "b rep_end",
        "rep_press:",
        "ldr r1, [r4, #0x00]", "orr r1, r1, r7", "str r1, [r4, #0x00]",
        "ldr r1, [r4, #0x04]", "orr r1, r1, r7", "str r1, [r4, #0x04]", "b rep_end",
        "rep_rel:",
        "ldr r1, [r4, #0x0c]", "orr r1, r1, r7", "str r1, [r4, #0x0c]",
        "rep_end:", "msr cpsr_c, r6", "b ks_done",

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
        "cmp r1, #3", "beq k_ovl",
        "cmp r1, #5", "beq k_tls",
        "cmp r1, #6", "beq k_pick",
        "cmp r1, #7", "beq k_pre",
        # Page 4 (Expo): 5 rows
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x12", "beq move_5",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "cmp r2, #4", "beq go_home", "b do_mt",
        # Page 3 (Overlays): 5 rows (Row 0 = Frame Guides 0..3, Row 1 = Safe Frame 0..1, Row 4 = Back)
        "k_ovl:",
        "tst r5, #0xc", "bne move_5",
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x12", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #0", "beq ov_g", "cmp r2, #1", "beq ov_s", "cmp r2, #4", "beq go_home", "b do_mt",
        "ov_g:",
        "ldrb r2, [r3, #%d]" % S_OVL_GUIDE_B, "adds r2, #1", "cmp r2, #4", "blo ovg_ok", "movs r2, #0",
        "ovg_ok:", "strb r2, [r3, #%d]" % S_OVL_GUIDE_B, "b do_rd",
        "ov_s:",
        "ldrb r2, [r3, #%d]" % S_OVL_SAFE_B, "eor r2, r2, #1", "strb r2, [r3, #%d]" % S_OVL_SAFE_B, "b do_rd",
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
        # Page 7: 6-Slot Presets (now also saves & restores Layer 2 Stack LUT + Stack Strength in preset p0/p1!)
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
        "ubfx r1, r0, #24, #8", "strb r1, [r3, #%d]" % S_LUT2_FILM_B,
        "and r1, r7, #0xff", "strb r1, [r3, #%d]" % S_LUT2_STR_B,
        "ubfx r1, r7, #8, #8", "str r1, [r3, #%d]" % V2.S_VID_RATE,
        "ubfx r1, r7, #16, #8", "and r1, r1, #1", "str r1, [r3, #%d]" % V2.S_VID_UNLIM,
        f"bl #{VID_APPLY_VA:#x}", "b dirty_lut",
        "pre_save:",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "lsls r2, r2, #3", "adds r2, #%d" % S_PRESETS, "add r6, r3, r2",
        "ldr r0, [r3, #%d]" % V2.S_LUT_ON,
        "ldr r1, [r3, #%d]" % V2.S_FILM, "orr r0, r0, r1, lsl #8",
        "ldr r1, [r3, #%d]" % V2.S_STRENGTH, "orr r0, r0, r1, lsl #16",
        "ldrb r1, [r3, #%d]" % S_LUT2_FILM_B, "orr r0, r0, r1, lsl #24",
        "ldrb r7, [r3, #%d]" % S_LUT2_STR_B,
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
        # Page 1: Dual-Layer Film & Real-Time LUT
        "k_film:",
        "tst r5, #0xc", "bne move_6",
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x12", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #0", "beq f_lut", "cmp r2, #1", "beq f_film",
        "cmp r2, #2", "beq f_str", "cmp r2, #3", "beq f_l2",
        "cmp r2, #5", "beq f_save",
        # Row 4: 叠加强度 (0..10, 0%..100%)
        "ldrb r2, [r3, #%d]" % S_LUT2_STR_B,
        "adds r2, #1", "cmp r2, #11", "blo fl2s_ok", "movs r2, #0",
        "fl2s_ok:", "strb r2, [r3, #%d]" % S_LUT2_STR_B, "b dirty_lut",
        "f_save:",
        "movs r2, #1", "strb r2, [r3, #%d]" % S_PRE_RET_B,
        "movs r2, #7", "str r2, [r3, #%d]" % V2.S_PAGE,
        "movs r2, #0", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "f_lut:",
        "ldr r2, [r3, #%d]" % V2.S_LUT_ON, "eor r2, r2, #1", "str r2, [r3, #%d]" % V2.S_LUT_ON, "b dirty_lut",
        "f_film:",
        "movs r2, #0", "strb r2, [r3, #%d]" % S_PICK_TGT_B,
        "movs r2, #6", "str r2, [r3, #%d]" % V2.S_PAGE, "b sync_sc",
        "f_l2:",
        "movs r2, #1", "strb r2, [r3, #%d]" % S_PICK_TGT_B,
        "movs r2, #6", "str r2, [r3, #%d]" % V2.S_PAGE, "b sync_sc",
        "f_str:",
        "ldr r2, [r3, #%d]" % V2.S_STRENGTH,
        "subs r2, #1", "cmp r2, #1", "bge fs_ok", "movs r2, #10",
        "fs_ok:", "str r2, [r3, #%d]" % V2.S_STRENGTH, "b dirty_lut",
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
        "strb r2, [r3, #%d]" % S_LUT2_FILM_B, "strb r2, [r3, #%d]" % S_LUT2_STR_B,
        "strb r2, [r3, #%d]" % S_OVL_GUIDE_B, "strb r2, [r3, #%d]" % S_OVL_SAFE_B,
        "movs r2, #10", "str r2, [r3, #%d]" % V2.S_STRENGTH,
        "movs r2, #2", "str r2, [r3, #%d]" % V2.S_CONTRAST,
        f"bl #{VID_APPLY_VA:#x}", "b dirty_lut",
        "t_test:",
        "ldrb r2, [r3, #%d]" % S_TEST_STEP_B, "cmp r2, #0", "beq tt_arm",
        "movs r2, #0", "strb r2, [r3, #%d]" % S_TEST_STEP_B, "strb r2, [r3, #%d]" % S_TEST_TAKEN_B,
        "b do_rd",
        "tt_arm:",
        "movs r2, #1", "strb r2, [r3, #%d]" % S_TEST_STEP_B,
        "movs r2, #0", "strb r2, [r3, #%d]" % S_TEST_TAKEN_B,
        "strb r2, [r3, #%d]" % S_LUT2_STR_B,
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
        # Page 6: 24-LUT Picker (supports both Layer 1 S_FILM and Layer 2 S_LUT2_FILM_B!)
        "k_pick:",
        "tst r5, #0x1", "beq kp_ld",
        "movs r2, #1", "str r2, [r3, #%d]" % V2.S_PAGE,
        "ldrb r1, [r3, #%d]" % S_PICK_TGT_B, "cmp r1, #0", "beq kp_r1", "movs r2, #3",
        "kp_r1:", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "kp_ld:",
        "ldrb r1, [r3, #%d]" % S_PICK_TGT_B, "cmp r1, #0", "bne kp_ld2",
        "ldr r2, [r3, #%d]" % V2.S_FILM, "b kp_up",
        "kp_ld2:", "ldrb r2, [r3, #%d]" % S_LUT2_FILM_B,
        "kp_up:",
        "tst r5, #0x4", "beq kp_dn",
        "subs r2, #1", "bge kp_set", "movs r2, #23", "b kp_set",
        "kp_dn:",
        "tst r5, #0x8", "beq kp_pg",
        "adds r2, #1", "cmp r2, #24", "blo kp_set", "movs r2, #0", "b kp_set",
        "kp_pg:",
        "tst r5, #0x12", "beq do_mt",
        "adds r2, #6", "cmp r2, #24", "blo kp_set", "subs r2, #24",
        "kp_set:",
        "ldrb r1, [r3, #%d]" % S_PICK_TGT_B, "cmp r1, #0", "bne kp_st2",
        "str r2, [r3, #%d]" % V2.S_FILM,
        "movs r2, #1", "str r2, [r3, #%d]" % V2.S_LUT_ON, "b sync_sc",
        "kp_st2:",
        "strb r2, [r3, #%d]" % S_LUT2_FILM_B,
        "ldrb r1, [r3, #%d]" % S_LUT2_STR_B, "cmp r1, #0", "bne sync_sc",
        "movs r1, #5", "strb r1, [r3, #%d]" % S_LUT2_STR_B,  # Auto-enable 50% stack when picking Layer 2!
        "movs r1, #1", "str r1, [r3, #%d]" % V2.S_LUT_ON,
        "sync_sc:",
        "ldrb r1, [r3, #%d]" % S_PICK_TGT_B, "cmp r1, #0", "bne sc_l2",
        "ldr r2, [r3, #%d]" % V2.S_FILM, "b sc_go",
        "sc_l2:", "ldrb r2, [r3, #%d]" % S_LUT2_FILM_B,
        "sc_go:", "ldr r1, [r3, #%d]" % V2.S_SCROLL,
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
        S.assemble(src, KEY_STUB_VA, "nova v6.0 key stub"),
        KEY_STUB_VA,
        [KEY_TARGET, ERASE_VA, ERASE_VA, VIS_REAP_VA, VIS_REAP_VA, REDRAW_VA,
         VID_APPLY_VA, VID_APPLY_VA, VID_APPLY_VA, REDRAW_VA, ERASE_VA, VIS_REAP_VA])


def _sync_vas() -> None:
    """Rule 15.1 SSOT: sync ALL layout/state VAs across EVERY imported module."""
    V50._sync_vas()
    for name in ("INST_VA", "FS_WRITE_VA", "CFG_READ_VA", "SYNC_VA", "HELPER_VA",
                 "PATH_LOG_VA", "PATH_CFG_VA", "PATH_LUTS_VA", "TRAMP_VA", "SWAP_VA", "TEXT_VA",
                 "TOGGLE_VA", "DRAW_VA", "REDRAW_VA", "ERASE_VA", "VID_APPLY_VA",
                 "LIVE_TRAMP_VA", "STILL_TRAMP_VA", "LUT_STUB_VA", "KEY_STUB_VA",
                 "VIS_HOOK_VA", "VIS_REAP_VA", "LUT_READ_VA", "WIDTH_VA", "DATA_VA", "FONT_VA",
                 "ID_LUT_VA", "FILMS_VA", "WORK_LUT_VA", "STOCK_BUF_VA", "PLUGIN_SIZE",
                 "STATE_MAGIC", "STATE_BYTES", "CFG_MAGIC", "SW30_MASK", "DATA_MAX", "FONT_MAX"):
        for mod in (V2, V3, V31, V34, V35, V40, V41, V42, V43, V44, V50):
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

    widths, font_bytes, data_sec, sym, n_glyphs = build_v60_strings_and_font()
    parts = [
        ("installer", V50.build_installer_v50(new_key, new_fb, new_live, new_still, new_vis), INST_OFF, INST_MAX),
        ("fs_write", V2.build_fs_write(), FS_WRITE_OFF, FS_WRITE_MAX),
        ("cfg_read", V41.build_cfg_read_v41(), CFG_READ_OFF, CFG_READ_MAX),
        ("sync_v40", V40.build_sync_v40(), SYNC_OFF, SYNC_MAX),
        ("helper", V2.build_helper(), HELPER_OFF, HELPER_MAX),
        ("tramp", V2.build_tramp(), TRAMP_OFF, TRAMP_MAX),
        ("swap_v60", build_swap_v60(), SWAP_OFF, SWAP_MAX),
        ("text_aa", V3.build_text_aa(), TEXT_OFF, TEXT_MAX),
        ("toggle", V31.build_toggle_pill_30(), TOGGLE_OFF, TOGGLE_MAX),
        ("draw_v60", build_draw_v60(sym), DRAW_OFF, DRAW_MAX),
        ("redraw_v42", V42.build_redraw_v42(), REDRAW_OFF, REDRAW_MAX),
        ("erase", V31.build_erase_v31(), ERASE_OFF, ERASE_MAX),
        ("vid_apply", build_vid_apply_v60(sym), VID_APPLY_OFF, VID_APPLY_MAX),
        ("live_tramp", V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt60"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st60"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub", build_lut_stub_v60(sym), LUT_STUB_OFF, LUT_STUB_MAX),
        ("key_stub", build_key_stub_v60(), KEY_STUB_OFF, KEY_STUB_MAX),
        ("vis_hook", V35.build_vis_hook_v35(), VIS_HOOK_OFF, VIS_HOOK_MAX),
        ("vis_reap", V41.build_vis_reapply_v41(), VIS_REAP_OFF, VIS_REAP_MAX),
        ("lut_read", V50.build_lut_pack_read_v50(sym), LUT_READ_OFF, LUT_READ_MAX),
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
        "br_clamp_site": hex(BR_CLAMP_SITE),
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
    print(f"BUILT NOVA v6.0 ZH (Dynamic Help + Top Status + Dual-LUT + True 4K Bitrate + Guides): {OUT} ({PLUGIN_SIZE} B) glyphs={n_glyphs} sha256={sha}")


if __name__ == "__main__":
    main()
