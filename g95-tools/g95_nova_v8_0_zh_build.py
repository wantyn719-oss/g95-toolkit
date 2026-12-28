#!/usr/bin/env python3
"""G95 NOVA v8.0 — Hardware Night Red Screen + Min Shutter Speed + Auto-ISO Limits + Silent Auto-Save Footer.

Upgrades over v7.3 (AGENTS Rules 0, 13, 14, 15):
  1. Hardware Night Red Screen (Page 3 Row 3: 构图与叠加层 -> 夜间红屏, 5 levels):
     - Direct G95 Venus display matrix hardware port of GX80 g9_night.c:
       HW_MTX = 0x7C05646C, MTX_STATE = 0x05EC4ED4, MTX_TABLE_A = 0x05EC4EDC, MTX_TABLE_B = 0x05EC4FE4.
     - Zero code hooks, zero FPS cost, covers both LCD (out=0) and EVF (out=1), IRQ-safe commit,
       saves original tables to NIGHT_ORIG_VA (0x847C3B00) before first activation and restores byte-exact on OFF.
  2. Min Shutter Speed for Auto-ISO (Page 4 Row 1: 曝光与对焦 -> 最低快门限制):
     - Directly updates G95 native P/A Auto-ISO table T_ENTRY (0x84394868), T_FLASH1 (0x84394878), T_FLASH2 (0x843948CC).
     - Options: 原厂自动 / 1/15s / 1/30s / 1/60s / 1/125s / 1/250s / 1/500s / 1/1000s.
  3. Auto-ISO Lower & Upper Limits (Page 4 Row 2: 曝光与对焦 -> ISO 上下限):
     - Directly updates Sv_lo (0x8439486A) & Sv_hi (0x8439486C) in G95 native AE table.
     - Options: 原厂 200-3200 / 100-1600 / 100-3200 / 100-6400 / 200-6400 / 200-12800 / 400-6400.
  4. Silent Footer Auto-Save UX Polish:
     - Bottom-right stays blank when opening the menu without changes (BG_SESSION_DIRTY_VA == 0).
     - Displays amber '自动保存中' only when settings are modified, then gray '已自动保存' once flushed.
     - Background RTOS task silently finishes pending saves even if user closes the menu within 350 ms!
  5. Full Persistence of Night Red Screen + Min Shutter + Auto-ISO Limits in 120 B v5 A:\\G95CFG.BIN.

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
import g95_nova_v5_0_zh_build as V50                              # noqa: E402
import g95_nova_v6_0_zh_build as V60                              # noqa: E402
import g95_nova_v6_1_zh_build as V61                              # noqa: E402
import g95_nova_v7_0_zh_build as V70                              # noqa: E402
import g95_nova_v7_3_zh_build as V73                              # noqa: E402

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v8_0_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
PLUGIN_LOAD = V73.PLUGIN_LOAD
HOLD_SCANS = V73.HOLD_SCANS
SW30_MASK = V73.SW30_MASK
MUTE_MASK = V73.MUTE_MASK

# ---- Verified G95 Hardware & Firmware Addresses (via g95_addr.py!) ----
ACRE_TSK = V73.ACRE_TSK
DLY_TSK = V73.DLY_TSK
CARD_PRESENT_FN = V73.CARD_PRESENT_FN
TASK_PTR_ARR = V73.TASK_PTR_ARR
THRD_MAGIC = V73.THRD_MAGIC

# Night Red Screen (G95 Venus Display MTX — verified from 0x0437BEF0!)
MTX_STATE_VA = 0x05EC4ED4                                         # 0=LCD commit, 1=EVF commit, 2=idle
MTX_TABLE_A_VA = 0x05EC4EDC                                       # 33 * 8 B = 264 B (alt table)
MTX_TABLE_B_VA = 0x05EC4FE4                                       # 33 * 8 B = 264 B (primary table)
MTX_WORDS = 33
NIGHT_ORIG_VA = 0x847C3B00                                        # 528 B backup of original MTX_TABLE_A + B
NIGHT_SAVED_VA = 0x847C3D10                                       # u32: 1 once original tables saved

# AE Min Shutter & Auto-ISO Limits (G95 native 6 B table — verified from 0x04514868!)
AE_ENTRY_VA = A.program_link_to_runtime(0x04514868)               # 0x84394868: {u16 Tv_thr, Sv_lo, Sv_hi}
AE_FLASH1_VA = A.program_link_to_runtime(0x04514878)              # 0x84394878
AE_FLASH2_VA = A.program_link_to_runtime(0x045148CC)              # 0x843948CC

# Free Postboot1 RAM
PRESETS_VA, PRE_CAP_VA, PRE_SCROLL_VA, PRE_SEL_VA = (
    V73.PRESETS_VA, V73.PRE_CAP_VA, V73.PRE_SCROLL_VA, V73.PRE_SEL_VA)
MAX_PRESETS, CFG_BYTES, CFG_VER = V73.MAX_PRESETS, V73.CFG_BYTES, V73.CFG_VER

BG_CTSK_VA, BG_TASK_ID_VA, BG_SAVES_VA, BG_LAST_KEY_VA = (
    V73.BG_CTSK_VA, V73.BG_TASK_ID_VA, V73.BG_SAVES_VA, V73.BG_LAST_KEY_VA)
BG_CFG_GEN_VA, BG_SAVED_GEN_VA, BG_UI_REQ_GEN_VA, BG_UI_SEEN_GEN_VA = (
    V73.BG_CFG_GEN_VA, V73.BG_SAVED_GEN_VA, V73.BG_UI_REQ_GEN_VA, V73.BG_UI_SEEN_GEN_VA)
BG_SESSION_DIRTY_VA = 0x847C3F30                                  # u32: 0=clean on open, 1=modified this session
BG_STACK_VA, BG_STACK_SIZE = V73.BG_STACK_VA, V73.BG_STACK_SIZE
WORK_LUT_VA, LUT2_TMP_VA, STOCK_BUF_VA = V73.WORK_LUT_VA, V73.LUT2_TMP_VA, V73.STOCK_BUF_VA

S_BG_TID, S_BG_TICKS, S_BG_SAVES = V73.S_BG_TID, V73.S_BG_TICKS, V73.S_BG_SAVES
KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = V73.KEY_SITE, V73.KEY_ORIG, V73.KEY_TARGET, V73.KEY_STATE
FUNNEL_SITE, FUNNEL_ORIG, FUNNEL_CONT, SCREEN_CTX, EGL_WAIT_CLIENT = (
    V73.FUNNEL_SITE, V73.FUNNEL_ORIG, V73.FUNNEL_CONT, V73.SCREEN_CTX, V73.EGL_WAIT_CLIENT)
LIVE_HOOK, LIVE_ORIG, LIVE_STALE = V73.LIVE_HOOK, V73.LIVE_ORIG, V73.LIVE_STALE
STILL_HOOK, STILL_ORIG, STILL_STALE, LUT_ORIG_RT = (
    V73.STILL_HOOK, V73.STILL_ORIG, V73.STILL_STALE, V73.LUT_ORIG_RT)
VIS_SITE, VIS_ORIG, VIS_APPLY, VIS_REAPPLY, LOCK13_ACQ, LOCK13_REL = (
    V73.VIS_SITE, V73.VIS_ORIG, V73.VIS_APPLY, V73.VIS_REAPPLY, V73.LOCK13_ACQ, V73.LOCK13_REL)
REC_LIMIT_SITE, REC_LIMIT_ORIG, REC_LIMIT_PATCH = (
    V73.REC_LIMIT_SITE, V73.REC_LIMIT_ORIG, V73.REC_LIMIT_PATCH)
FS_PARSE, FS_OPEN, FS_READ, FS_WRITE, FS_CLOSE, FS_FLUSH, DCACHE_CLEAN = (
    V73.FS_PARSE, V73.FS_OPEN, V73.FS_READ, V73.FS_WRITE, V73.FS_CLOSE, V73.FS_FLUSH, V73.DCACHE_CLEAN)
LOWBUF, GUARD_VA, STATE_VA = V73.LOWBUF, V73.GUARD_VA, V73.STATE_VA
STATE_MAGIC = 0x4E563830                                          # 'NV80'
CFG_MAGIC, CFG_XOR, STATE_BYTES, PATH_LUTS = V73.CFG_MAGIC, V73.CFG_XOR, V73.STATE_BYTES, V73.PATH_LUTS

S_TRIG, S_HOLD, S_REPLAY, S_REPLAY_KEY, S_PREV_RAW, S_VIS_HITS, S_HOME_ROW = (
    V73.S_TRIG, V73.S_HOLD, V73.S_REPLAY, V73.S_REPLAY_KEY, V73.S_PREV_RAW,
    V73.S_VIS_HITS, V73.S_HOME_ROW)
S_PRE_RET_B, S_TEST_STEP_B, S_TEST_TAKEN_B, S_EXT_LUTS_B = (
    V73.S_PRE_RET_B, V73.S_TEST_STEP_B, V73.S_TEST_TAKEN_B, V73.S_EXT_LUTS_B)
S_LUT2_FILM_B, S_LUT2_STR_B, S_PICK_TGT_B, S_OVL_GUIDE_B, S_OVL_SAFE_B = (
    V73.S_LUT2_FILM_B, V73.S_LUT2_STR_B, V73.S_PICK_TGT_B, V73.S_OVL_GUIDE_B, V73.S_OVL_SAFE_B)
# New v8.0 state bytes (0xED..0xEF, strictly below S_BG_TID = 0xF0!)
S_NIGHT_LVL_B = 0xED                                              # 0=off, 1..5=red brightness
S_AE_MINSS_B = 0xEE                                               # 0=stock, 1..7 = 1/15s..1/1000s
S_AE_ISO_B = 0xEF                                                 # 0=stock, 1..6 = ISO min/max presets

# ---- v8.0 Section Layout (within 128 KiB: 0x847D0000..0x847EFFFF!) ----
INST_OFF, INST_MAX = 0x0020, 0x0400
FS_WRITE_OFF, FS_WRITE_MAX = 0x0420, 0x00C0
CFG_READ_OFF, CFG_READ_MAX = 0x04E0, 0x00E0
SYNC_OFF, SYNC_MAX = 0x05C0, 0x0120
HELPER_OFF, HELPER_MAX = 0x06E0, 0x0020
PATHS_OFF, PATHS_MAX = 0x0700, 0x0040
TRAMP_OFF, TRAMP_MAX = 0x0740, 0x0040
SWAP_OFF, SWAP_MAX = 0x0780, 0x0420
TEXT_OFF, TEXT_MAX = 0x0BA0, 0x0160
TOGGLE_OFF, TOGGLE_MAX = 0x0D00, 0x00C0
DRAW_OFF, DRAW_MAX = 0x0DC0, 0x1420                               # 5,152 B (+Night/MinSS/ISO dynamic values & silent footer!)
BG_TASK_OFF, BG_TASK_MAX = 0x21E0, 0x0180
REDRAW_OFF, REDRAW_MAX = 0x2360, 0x00E0
ERASE_OFF, ERASE_MAX = 0x2440, 0x00E0
VID_APPLY_OFF, VID_APPLY_MAX = 0x2520, 0x00B0
AE_NIGHT_OFF, AE_NIGHT_MAX = 0x25D0, 0x01C0                       # 448 B (Hardware Night Red MTX + AE Table apply!)
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = 0x2790, 0x0030
STILL_TRAMP_OFF, STILL_TRAMP_MAX = 0x27C0, 0x0030
LUT_STUB_OFF, LUT_STUB_MAX = 0x27F0, 0x0580
KEY_STUB_OFF, KEY_STUB_MAX = 0x2D70, 0x0960                       # 2,400 B
VIS_HOOK_OFF, VIS_HOOK_MAX = 0x36D0, 0x0050
VIS_REAP_OFF, VIS_REAP_MAX = 0x3720, 0x0050
LUT_READ_OFF, LUT_READ_MAX = 0x3770, 0x0120
WIDTH_OFF, WIDTH_MAX = 0x3890, 0x0100
DATA_OFF, DATA_MAX = 0x3990, 0x19F0                               # 6,640 B
FONT_OFF, FONT_MAX = 0x5380, 0x8F80                               # up to 254 glyphs -> ends at 0xE300
ID_LUT_OFF = 0xE300
TABLE_BYTES, FILM_COUNT = V2.TABLE_BYTES, V2.FILM_COUNT
FILMS_OFF = ID_LUT_OFF + TABLE_BYTES
PLUGIN_SIZE = FILMS_OFF + FILM_COUNT * TABLE_BYTES                # 131,012 B <= 131,072 B!
SECTION_BYTES = V2.SECTION_BYTES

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
BG_TASK_VA = PLUGIN_LOAD + BG_TASK_OFF
REDRAW_VA = PLUGIN_LOAD + REDRAW_OFF
ERASE_VA = PLUGIN_LOAD + ERASE_OFF
VID_APPLY_VA = PLUGIN_LOAD + VID_APPLY_OFF
AE_NIGHT_VA = PLUGIN_LOAD + AE_NIGHT_OFF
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
    V73.VIEW_W, V73.VIEW_H, V73.PANEL_STRIDE, V73.ERASE_BYTES, V73.FTR_TXT_Y)

# APEX*256 tables for Min Shutter & Auto-ISO Limits (verified against GX80 g9_ae.c & G95 0x04514868!)
MINSS_TV_TAB = [0x0600, 0x0400, 0x0500, 0x0600, 0x0700, 0x0800, 0x0900, 0x0A00]
ISO_PAIR_TAB = [
    (0x0100, 0x0500),  # 0: 原厂 200-3200
    (0x0000, 0x0400),  # 1: 100-1600
    (0x0000, 0x0500),  # 2: 100-3200
    (0x0000, 0x0600),  # 3: 100-6400
    (0x0100, 0x0600),  # 4: 200-6400
    (0x0100, 0x0700),  # 5: 200-12800
    (0x0200, 0x0600),  # 6: 400-6400
]
NIGHT_INC_TAB = [0, 3, 6, 10, 13, 16]                             # g9_night.c level_inc(1..5)


def build_v80_strings_and_font() -> tuple[bytes, bytes, bytes, dict[str, int], int]:
    """v8.0 Strings: adds Night Red 1..5, Min Shutter 8 presets, ISO Limits 7 presets (0 new glyphs!)."""
    raw_strings = {
        "hdr0": "NOVA", "hdr1": "胶片与色彩", "hdr2": "视频性能解锁",
        "hdr3": "构图与叠加层", "hdr4": "曝光与对焦", "hdr5": "工具与系统",
        "hdr6": "选择胶片", "hdr7": "我的预设", "hdr7_save": "保存预设", "hdr6_stk": "选择叠加 LUT",
        "ftr_home": "上下 选行  右/SET 进入  左/快门 关闭",
        "ftr_sub":  "上下 选行  右/SET 调节  左 返回  快门 关",
        "ftr_pick": "上下 切换  右/SET +6页  左 返回  快门 关",
        "ftr_pre":  "上下 查看  右/SET 启用  左 返回",
        "ftr_pres": "上下 选槽  右/SET 覆盖  左 返回",
        "h0": "我的预设", "h1": "胶片与色彩", "h2": "视频性能解锁",
        "h3": "构图与叠加层", "h4": "曝光与对焦", "h5": "工具与系统",
        "empty_slot": "未保存", "add_slot": "+ 新增预设槽", "stk_none": "关闭叠加",
        "f0": "胶片开关", "f1": "主胶片", "f2": "主强度", "f3": "叠加 LUT", "f4": "叠加强度", "f5": "保存预设",
        "v0": "4K 码率", "v1": "无限录制时长", "v2": "Open Gate 4:3", "v3": "隐藏画质", "v4": "同步扫描", "v5": "保存预设",
        "o0": "画幅参考线", "o1": "安全框", "o2": "录制红框", "o3": "夜间红屏", "o4": "< 返回主菜单",
        "e0": "M档曝光补偿", "e1": "最低快门限制", "e2": "ISO 上下限", "e3": "对焦点放大", "e4": "< 返回主菜单",
        "t0": "呼出快捷键", "t1": "一键色卡测试", "t2": "恢复原厂默认", "t3": "快门次数", "t4": "关于本机", "t5": "< 返回主菜单",
        "tr0": "长按 MENU", "tr1": "长按 DISP.", "tr2": "长按 AF/AE",
        "top_off": "原厂色彩", "top_plus": " + ",
        "top_dirty": "自动保存中", "top_saved": "已自动保存",
        "hlp_hdr": "功能说明", "pre_hdr": "预设内容", "flm_hdr": "胶片风格",
        "pi_empty": "空槽位", "pi_e_l2": "在胶片或视频页", "pi_e_l3": "选保存预设保存",
        "pi_s_l2": "右/SET 保存此槽", "pi_s_l3": "自动存卡保存",
        "pi_add1": "新增 1 预设槽", "pi_add2": "上限 12 预设槽", "pi_add3": "右/SET 新增槽位",
        "pi_off": "胶片: 已关闭", "pi_mstr": "主强度:", "pi_l2off": "叠加: 已关闭",
        "pi_sstr": "叠加强度:", "pi_vu1": "录制: 无限制", "pi_vu0": "录制: 原厂 29:59",
        "pi_go_l": "右/SET 一键启用", "pi_go_s": "右/SET 覆盖此槽位",
        "stkn_0": "关闭第 2 层叠加", "stkn_1": "用第 1 层主胶片", "stkn_2": "下选胶片开启",
        "ab_ext": "外置 LUT 已加载", "ab_int": "内置 24 款胶片",
        "st_on": "已开启", "st_off": "已关闭", "soon": "待开发",
        "rst_go": "按右/SET重置", "about_v": "NOVA V8.0", "chev": ">",
        "g0": "已关闭", "g1": "2.39:1 电影", "g2": "4:5 画幅", "g3": "三分线",
        "sf0": "已关闭", "sf1": "90% 安全框",
        "ng0": "已关闭", "ng1": "红屏 1档", "ng2": "红屏 2档", "ng3": "红屏 3档", "ng4": "红屏 4档", "ng5": "红屏 5档",
        "ms0": "原厂自动", "ms1": "1/15s", "ms2": "1/30s", "ms3": "1/60s",
        "ms4": "1/125s", "ms5": "1/250s", "ms6": "1/500s", "ms7": "1/1000s",
        "is0": "原厂 200-3200", "is1": "100-1600", "is2": "100-3200", "is3": "100-6400",
        "is4": "200-6400", "is5": "200-12800", "is6": "400-6400",
        "r0": "安全 100M", "r1": "安全 100M", "r2": "安全 100M", "r3": "安全 100M",
        "lim0": "原厂 29:59", "lim1": "无限制",
        # Help strings
        "hh0_0": "查看与一键启用", "hh0_1": "上限 12 预设槽", "hh0_2": "进入查预设内容",
        "hh1_0": "胶片与 3D 叠加", "hh1_1": "2 层 LUT 叠加", "hh1_2": "取景与视频开启",
        "hh2_0": "安全 100M 4K 与", "hh2_1": "解 29:59 录制时限", "hh2_2": "安全录制防卡",
        "hh3_0": "取景画幅线安全框", "hh3_1": "与夜间红屏显示", "hh3_2": "取景参考显示",
        "hh4_0": "最低快门限制与", "hh4_1": "自动 ISO 上下限", "hh4_2": "P/A 档自动启用",
        "hh5_0": "呼出快捷键/色卡", "hh5_1": "一键测试与重置", "hh5_2": "查看外置 LUT",
        "hf0_0": "取景与 4K 视频", "hf0_1": "开启用当前胶片", "hf0_2": "关闭回原厂色彩",
        "hf1_0": "第 1 层主胶片", "hf1_1": "主色彩与反差", "hf1_2": "用卡上外置 LUT",
        "hf2_0": "调节主胶片强度", "hf2_1": "100% 全部风格", "hf2_2": "50%-80% 自然柔和",
        "hf3_0": "第 2 层 3D 叠加", "hf3_1": "选关闭或叠 LUT", "hf3_2": "柔和主色+风格层",
        "hf4_0": "调节第 2 层强度", "hf4_1": "20%-50% 微调风格", "hf4_2": "0% 关闭第 2 层",
        "hf5_0": "保存预设槽", "hf5_1": "存主胶片/叠加与", "hf5_2": "录制时限自动存卡",
        "hv0_0": "原厂安全 100M 4K", "hv0_1": "防高码率录制卡", "hv0_2": "高码率待开发",
        "hv1_0": "解 29:59 录制时限", "hv1_1": "无 29:59 限制", "hv1_2": "适合长视频录制",
        "hv2_0": "4:3 全画幅录制", "hv2_1": "无 4K 画幅限制", "hv2_2": "待开发后续开启",
        "hv3_0": "解锁隐藏高画质", "hv3_1": "隐藏画质设置", "hv3_2": "待开发后续开启",
        "hv4_0": "微调快门同步扫描", "hv4_1": "暗光微调快门", "hv4_2": "待开发后续开启",
        "hv5_0": "保存当前视频与", "hv5_1": "胶片叠加预设", "hv5_2": "自动存卡保存",
        "ho0_0": "取景显示电影画幅", "ho0_1": "2.39:1/4:5/三分线", "ho0_2": "取景参考显示",
        "ho1_0": "取景显示 90% 框", "ho1_1": "安全构图参考线", "ho1_2": "取景参考显示",
        "ho2_0": "录制时显示红框", "ho2_1": "防未按录制键", "ho2_2": "待开发后续开启",
        "ho3_0": "暗光红屏取景用", "ho3_1": "1-5 档夜景红屏", "ho3_2": "原色照片与视频",
        "ho4_0": "返回主菜单", "ho4_1": "按左键返回上级", "ho4_2": "按快门回取景",
        "he0_0": "M档自动 ISO 时", "he0_1": "调节曝光补偿", "he0_2": "待开发后续开启",
        "he1_0": "P/A 自动 ISO 下", "he1_1": "限制最低快门", "he1_2": "防暗光低快门",
        "he2_0": "P/A 自动 ISO 下", "he2_1": "限制上下限 ISO", "he2_2": "调节高感与暗光",
        "he3_0": "对焦放大参考", "he3_1": "对焦放大参考", "he3_2": "待开发后续开启",
        "he4_0": "返回主菜单", "he4_1": "按左键返回上级", "he4_2": "按快门回取景",
        "ht0_0": "切换长按呼出键", "ht0_1": "长按 0.5s 开菜单", "ht0_2": "点按原厂功能",
        "ht1_0": "开启后自动回取景", "ht1_1": "M档拍 25 次色卡", "ht1_2": "自动切 24 款 LUT",
        "ht2_0": "重置胶片/叠加/", "ht2_1": "红屏/快门/ISO", "ht2_2": "恢复原厂默认",
        "ht3_0": "查看快门次数", "ht3_1": "查本机快门次数", "ht3_2": "待开发后续开启",
        "ht4_0": "NOVA V8.0", "ht4_1": "红屏/快门/ISO", "ht4_2": "无卡回原厂",
        "ht5_0": "返回主菜单", "ht5_1": "按左键返回上级", "ht5_2": "按快门回取景",
    }

    film24_help = [
        ("高饱和色彩",     "高反差风光感",   "适合风光与自然"),
        ("自然原色风格",   "色彩自然柔和",   "适合日常与主色"),
        ("低反差冷调感",   "柔和复古风格",   "适合街拍与日常"),
        ("复古青绿胶片感", "高反差复古风格", "适合街拍与微调"),
        ("经典黑白风格",   "暗部层次自然",   "适合黑白街拍"),
        ("低饱和电影感",   "柔和低反差好调", "适合视频与主色"),
        ("柔和人像低反差", "色彩柔和自然",   "适合人像与主色"),
        ("柔和负片色彩",   "暗部柔和人像好", "适合人像与日常"),
        ("日系柔和负片",   "低反差自然风格", "适合日系人像"),
        ("偏青绿日系胶片", "自然偏冷调感",   "适合日常与街拍"),
        ("暖调日系胶片",   "复古自然日常风", "适合风光与街拍"),
        ("高反差冷暖感",   "暗部偏青色彩",   "适合夜景与街拍"),
        ("高反差正片感",   "高饱和高反差",   "适合风光与日常"),
        ("复古暖调胶片感", "偏暖柔和自然",   "适合人像与日常"),
        ("自然暖调负片",   "柔和自然层次好", "适合人像与日常"),
        ("经典暖调人像色", "柔和自然好调",   "适合人像与日常"),
        ("暗光高饱和暖调", "暖调电影风格感", "适合夜景与暗光"),
        ("高饱和暖红风光", "高饱和高反差",   "适合风光与日常"),
        ("冷调高反差电影", "暗部偏青夜景好", "适合夜景与街拍"),
        ("柔和暗调胶片",   "低饱和复古风格", "适合街拍与视频"),
        ("冷调青绿电影感", "低饱和冷调风格", "适合视频与微调"),
        ("复古低反差暗调", "复古柔和胶片风", "适合街拍与日常"),
        ("高反差黑白风",   "高反差层次好",   "适合风光与街拍"),
        ("柔和复古暖调",   "低反差复古电影", "适合人像与日常"),
    ]
    for i, (l0, l1, l2) in enumerate(film24_help):
        raw_strings[f"f24_{i}_0"] = l0
        raw_strings[f"f24_{i}_1"] = l1
        raw_strings[f"f24_{i}_2"] = l2

    for i in range(MAX_PRESETS):
        raw_strings[f"p{i}"] = f"预设 {i + 1}"
    for k in range(11):
        raw_strings[f"str_{k}"] = f"{k * 10}%"
    for i, (name, _, _) in enumerate(ZH.FILMS_ZH):
        raw_strings[f"film_{i}"] = name
    for i in range(6):
        raw_strings[f"cnt6_{i}"] = f"{i + 1} / 6"
    for i in range(5):
        raw_strings[f"cnt5_{i}"] = f"{i + 1} / 5"
    for i in range(12):
        raw_strings[f"cnt12_{i}"] = f"{i + 1:02d} / 12"
    for i in range(25):
        raw_strings[f"cnt25_{i}"] = f"{i + 1:02d} / 25"
    for i in range(24):
        raw_strings[f"cnt24_{i}"] = f"{i + 1:02d} / 24"

    # Trim any single-use words if needed so len(chars) <= 254
    seen: dict[str, int] = {}
    chars: list[str] = []
    for text in raw_strings.values():
        for ch in text:
            if ch not in seen:
                seen[ch] = len(chars) + 1
                chars.append(ch)
    max_glyphs = FONT_MAX // 144 - 1
    assert len(chars) <= max_glyphs, f"Glyph budget exceeded: {len(chars)} > {max_glyphs}"

    V3.FONT_MAX = FONT_MAX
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
    add_ptrs("pre_row_ptrs", [f"p{i}" for i in range(MAX_PRESETS)])
    add_ptrs("film_row_ptrs", [f"f{i}" for i in range(6)])
    add_ptrs("vid_row_ptrs", [f"v{i}" for i in range(6)])
    add_ptrs("ovl_row_ptrs", [f"o{i}" for i in range(5)])
    add_ptrs("exp_row_ptrs", [f"e{i}" for i in range(5)])
    add_ptrs("tls_row_ptrs", [f"t{i}" for i in range(6)])
    add_ptrs("trig_ptrs", ["tr0", "tr1", "tr2"])
    add_ptrs("guide_ptrs", ["g0", "g1", "g2", "g3"])
    add_ptrs("safe_ptrs", ["sf0", "sf1"])
    add_ptrs("night_ptrs", [f"ng{i}" for i in range(6)])
    add_ptrs("minss_ptrs", [f"ms{i}" for i in range(8)])
    add_ptrs("iso_ptrs", [f"is{i}" for i in range(7)])
    add_ptrs("rate_ptrs", [f"r{i}" for i in range(4)])
    add_ptrs("lim_ptrs", ["lim0", "lim1"])
    add_ptrs("str_ptrs", [f"str_{k}" for k in range(11)])
    add_ptrs("film_ptrs", [f"film_{i}" for i in range(FILM_COUNT)])
    add_ptrs("cnt6_ptrs", [f"cnt6_{i}" for i in range(6)])
    add_ptrs("cnt5_ptrs", [f"cnt5_{i}" for i in range(5)])
    add_ptrs("cnt12_ptrs", [f"cnt12_{i}" for i in range(12)])
    add_ptrs("cnt25_ptrs", [f"cnt25_{i}" for i in range(25)])
    add_ptrs("cnt24_ptrs", [f"cnt24_{i}" for i in range(24)])

    for pfx, cnt in (("hh", 6), ("hf", 6), ("hv", 6), ("ho", 5), ("he", 5), ("ht", 6)):
        for lidx in range(3):
            add_ptrs(f"{pfx}_l{lidx}", [f"{pfx}{r}_{lidx}" for r in range(cnt)])
    for lidx in range(3):
        add_ptrs(f"f24_l{lidx}", [f"f24_{i}_{lidx}" for i in range(24)])

    # Compact binary tables for AE_NIGHT_VA!
    sym["minss_tv_tab"] = DATA_VA + len(buf)
    for tv in MINSS_TV_TAB:
        buf.extend(struct.pack("<H", tv))
    sym["iso_pair_tab"] = DATA_VA + len(buf)
    for lo, hi in ISO_PAIR_TAB:
        buf.extend(struct.pack("<HH", lo, hi))
    sym["night_inc_tab"] = DATA_VA + len(buf)
    buf.extend(bytes(NIGHT_INC_TAB))
    while len(buf) & 3:
        buf.append(0)

    sym["film_flags"] = DATA_VA + len(buf)
    for _, _, fl in ZH.FILMS_ZH:
        buf.append(fl)
    while len(buf) & 3:
        buf.append(0)

    sym["last_cell_f"] = DATA_VA + len(buf)
    for dv in range(8):
        buf.extend(struct.pack("<H", (dv * 256 + 3) // 7))
    sym["grid_to_hw"] = DATA_VA + len(buf)
    for hw_idx in V70.build_grid_to_hw_table():
        buf.extend(struct.pack("<H", hw_idx))
    while len(buf) & 3:
        buf.append(0)

    assert len(buf) <= DATA_MAX, (len(buf), DATA_MAX)
    return widths, font_bytes, bytes(buf), sym, len(chars)


def build_ae_night_apply_v80(sym: dict[str, int]) -> bytes:
    """Apply G95 AE Min Shutter + Auto-ISO Limits (0x84394868) AND Hardware Night Red Screen (0x05EC4ED4/EDC/FE4)."""
    src = [
        "push {r3-r9, lr}",
        *S.mm("r5", STATE_VA),
        # ---- 1. Apply AE Min Shutter + Auto-ISO Limits to 0x84394868 / 0x84394878 / 0x843948CC ----
        "ldrb r0, [r5, #%d]" % S_AE_MINSS_B,
        "cmp r0, #8", "blo ae_m_ok", "movs r0, #0",
        "ae_m_ok:",
        *S.mm("r1", sym["minss_tv_tab"]), "lsls r0, r0, #1", "ldrh r4, [r1, r0]",
        "ldrb r0, [r5, #%d]" % S_AE_ISO_B,
        "cmp r0, #7", "blo ae_i_ok", "movs r0, #0",
        "ae_i_ok:",
        *S.mm("r1", sym["iso_pair_tab"]), "lsls r0, r0, #2", "add r1, r1, r0",
        "ldrh r6, [r1, #0]",                                      # Sv_lo
        "ldrh r7, [r1, #2]",                                      # Sv_hi
        *S.mm("r2", AE_ENTRY_VA),
        "strh r4, [r2, #0]", "strh r6, [r2, #2]", "strh r7, [r2, #4]",
        *S.mm("r2", AE_FLASH1_VA), "strh r4, [r2, #0]",
        *S.mm("r2", AE_FLASH2_VA), "strh r4, [r2, #0]",
        *S.mm("r0", AE_ENTRY_VA), "movs r1, #0x80", f"bl #{DCACHE_CLEAN:#x}",

        # ---- 2. Apply Hardware Night Red Screen (G95 MTX_TABLE_A/B + MTX_STATE) ----
        "ldrb r4, [r5, #%d]" % S_NIGHT_LVL_B,
        "cmp r4, #6", "blo ng_ok", "movs r4, #0",
        "ng_ok:",
        *S.mm("r8", NIGHT_SAVED_VA), "ldr r0, [r8]",
        "cmp r4, #0", "beq ng_off",
        # Turning ON (level 1..5): capture original MTX_TABLE_A + B once (132 words = 528 B)
        "cmp r0, #0", "bne ng_have_orig",
        *S.mm("r0", MTX_TABLE_A_VA), *S.mm("r1", NIGHT_ORIG_VA), "movs r2, #132",
        "ng_sv:", "ldr r3, [r0], #4", "str r3, [r1], #4", "subs r2, #1", "bne ng_sv",
        "movs r0, #1", "str r0, [r8]",
        "ng_have_orig:",
        *S.mm("r0", sym["night_inc_tab"]), "ldrb r6, [r0, r4]",
        "orr r6, r6, r6, lsl #16",                                # pair = inc | (inc << 16)
        *S.mm("r7", 0x44444444),
        # Write red curve to BOTH MTX_TABLE_A (0x05EC4EDC) and MTX_TABLE_B (0x05EC4FE4), BOTH out=0 & out=1!
        "mrs r9, cpsr", "cpsid i",
        *S.mm("r0", MTX_TABLE_A_VA), "movs r4, #2",               # 2 tables (A then B, contiguous: 0x05EC4EDC + 0x108 = 0x05EC4FE4!)
        "ng_tbl:",
        # Channel 0 (R): word 0 = 1, words 1..2 = 0x44444444, words 3..10 = pair (each written twice: LCD & EVF!)
        "movs r1, #1", "str r1, [r0], #4", "str r1, [r0], #4",
        "str r7, [r0], #4", "str r7, [r0], #4",
        "str r7, [r0], #4", "str r7, [r0], #4",
        "movs r2, #8",
        "ng_r:", "str r6, [r0], #4", "str r6, [r0], #4", "subs r2, #1", "bne ng_r",
        # Channel 1 (G) & Channel 2 (B): word 0 = 1, words 1..2 = 0x44444444, words 3..10 = 0
        "movs r3, #2",
        "ng_gb:",
        "movs r1, #1", "str r1, [r0], #4", "str r1, [r0], #4",
        "str r7, [r0], #4", "str r7, [r0], #4",
        "str r7, [r0], #4", "str r7, [r0], #4",
        "movs r1, #0", "movs r2, #8",
        "ng_z:", "str r1, [r0], #4", "str r1, [r0], #4", "subs r2, #1", "bne ng_z",
        "subs r3, #1", "bne ng_gb",
        "subs r4, #1", "bne ng_tbl",
        # Trigger per-frame commit on LCD (0); EVF auto-commits when switched!
        *S.mm("r0", MTX_STATE_VA), "movs r1, #0", "str r1, [r0]",
        "msr cpsr_c, r9", "b ng_done",

        "ng_off:",
        "cmp r0, #0", "beq ng_done",                              # never activated -> leave stock untouched!
        "mrs r9, cpsr", "cpsid i",
        *S.mm("r0", NIGHT_ORIG_VA), *S.mm("r1", MTX_TABLE_A_VA), "movs r2, #132",
        "ng_rs:", "ldr r3, [r0], #4", "str r3, [r1], #4", "subs r2, #1", "bne ng_rs",
        *S.mm("r0", MTX_STATE_VA), "movs r1, #0", "str r1, [r0]",
        "msr cpsr_c, r9",

        "ng_done:",
        "pop {r3-r9, pc}",
    ]
    return S.fix_external_bls(S.assemble(src, AE_NIGHT_VA, "ae_night_apply_v80"), AE_NIGHT_VA, [DCACHE_CLEAN])


def build_draw_v80(sym: dict[str, int]) -> bytes:
    """v8.0 Renderer:
    - Same clean 'NOVA' header + Full Dual-LUT top bar + 6..12 Presets + Nullable Stack LUT as v7.3.
    - Silent Auto-Save Footer: blank when BG_SESSION_DIRTY_VA == 0 & clean; amber '自动保存中' when dirty; gray '已自动保存' when saved!
    - Page 3 Row 3 ('夜间红屏'): shows dynamic 红屏 1..5档 / 已关闭.
    - Page 4 Row 1 ('最低快门限制') & Row 2 ('ISO 上下限'): show live Min Shutter & Auto-ISO presets!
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

    def band(tag: str, w: int) -> list[str]:
        return [
            f"{tag}_r:", *S.mm("r6", w), "mov r0, r5",
            f"{tag}_c:", "str r4, [r0], #4", "subs r6, #1", f"bne {tag}_c",
            "add r5, r5, r10", "subs r7, #1", f"bne {tag}_r",
        ]

    bl_targets: list[int] = []

    def call_text() -> str:
        bl_targets.append(TEXT_VA)
        return f"bl #{TEXT_VA:#x}"

    src = [
        "push {r4-r11, lr}",
        "mov r9, r0", "mov r10, r1",
        *S.mm("r11", STATE_VA),
        "cmp r2, #0", "beq dr_partial",
    ]
    src += rect(0, 0, VIEW_W, VIEW_H, V3.COL_BG)
    src += ["dr_partial:"]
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
        "cmp r0, #6", "beq sb6", "cmp r0, #7", "beq sb7",
        "cmp r0, #3", "beq sb_5r", "cmp r0, #4", "beq sb_5r",
        "ldr r0, [r11, #%d]" % V2.S_ROW, "movs r1, #57", "mul r0, r1", "movs r7, #62", "b sb_g",
        "sb_5r:", "ldr r0, [r11, #%d]" % V2.S_ROW, "movs r1, #69", "mul r0, r1", "movs r7, #71", "b sb_g",
        "sb7:", *S.mm("r0", PRE_SEL_VA), "ldr r0, [r0]", "movs r1, #26", "mul r0, r1", "movs r7, #48", "b sb_g",
        "sb6:",
        "ldrb r1, [r11, #%d]" % S_PICK_TGT_B, "cmp r1, #0", "bne sb6_l2",
        "ldr r0, [r11, #%d]" % V2.S_FILM, "b sb6_go",
        "sb6_l2:",
        "ldrb r0, [r11, #%d]" % S_LUT2_STR_B, "cmp r0, #0", "beq sb6_go",
        "ldrb r0, [r11, #%d]" % S_LUT2_FILM_B, "adds r0, #1",
        "sb6_go:", "movs r1, #12", "mul r0, r1", "movs r7, #48",
        "sb_g:",
        "adds r0, #%d" % V31.SB_Y, "mul r0, r10", *S.mm("r1", V31.SB_X * 4),
        "add r0, r0, r1", "add r5, r9, r0", *S.mm("r4", V3.COL_SB_THUMB),
        *band("sbt", V31.SB_W),
    ]

    # 1. Header title ('NOVA' on Home)
    src += [
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #7", "beq hdr_p7", "cmp r0, #6", "beq hdr_p6",
        *S.mm("r2", sym["hdr_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b hdr_go",
        "hdr_p6:",
        "ldrb r1, [r11, #%d]" % S_PICK_TGT_B, "cmp r1, #0", "beq hdr_p6n",
        *S.mm("r2", sym["hdr6_stk"]), "b hdr_go",
        "hdr_p6n:", *S.mm("r2", sym["hdr6"]), "b hdr_go",
        "hdr_p7:",
        "ldrb r1, [r11, #%d]" % S_PRE_RET_B, "cmp r1, #0", "beq hdr_p7n",
        *S.mm("r2", sym["hdr7_save"]), "b hdr_go",
        "hdr_p7n:", *S.mm("r2", sym["hdr7"]),
        "hdr_go:",
        *S.mm("r0", V31.HDR_TXT_Y), "mul r0, r10", *S.mm("r1", V31.HDR_TXT_X * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_white_bg"]),
        call_text(),
    ]

    # 2. Top-Bar Center: Full Active Color Recipe (<主胶片> + <叠加LUT>)
    src += [
        *S.mm("r0", V31.HDR_TXT_Y), "mul r0, r10", *S.mm("r1", 216 * 4),
        "add r0, r0, r1", "add r5, r9, r0",
        "ldr r0, [r11, #%d]" % V2.S_LUT_ON, "cmp r0, #0", "beq tb_off",
        "ldr r0, [r11, #%d]" % V2.S_FILM, *S.mm("r2", sym["film_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        "mov r0, r5", "mov r1, r10", *S.mm("r3", sym["pal_amber_bg"]), call_text(),
        "mov r5, r0",
        "ldrb r0, [r11, #%d]" % S_LUT2_STR_B, "cmp r0, #0", "beq tb_done",
        "mov r0, r5", "mov r1, r10", *S.mm("r2", sym["top_plus"]), *S.mm("r3", sym["pal_gray_bg"]), call_text(),
        "mov r5, r0",
        "ldrb r0, [r11, #%d]" % S_LUT2_FILM_B, *S.mm("r2", sym["film_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        "mov r0, r5", "mov r1, r10", *S.mm("r3", sym["pal_amber_bg"]), call_text(),
        "b tb_done",
        "tb_off:",
        "mov r0, r5", "mov r1, r10", *S.mm("r2", sym["top_off"]), *S.mm("r3", sym["pal_gray_bg"]), call_text(),
        "tb_done:",
    ]

    # 3. Counter pill
    src += [
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #6", "beq cnt_p6", "cmp r0, #7", "beq cnt_p7",
        "cmp r0, #3", "beq cnt_5", "cmp r0, #4", "beq cnt_5",
        "ldr r0, [r11, #%d]" % V2.S_ROW, *S.mm("r2", sym["cnt6_ptrs"]), "b cnt_ld",
        "cnt_5:", "ldr r0, [r11, #%d]" % V2.S_ROW, *S.mm("r2", sym["cnt5_ptrs"]), "b cnt_ld",
        "cnt_p7:",
        *S.mm("r0", PRE_SEL_VA), "ldr r0, [r0]",
        *S.mm("r1", PRE_CAP_VA), "ldr r1, [r1]",
        "cmp r1, #6", "bhi cnt7_12", "cmp r0, #6", "bhs cnt7_12",
        *S.mm("r2", sym["cnt6_ptrs"]), "b cnt_ld",
        "cnt7_12:", "cmp r0, #12", "blo cnt7_ok", "movs r0, #11",
        "cnt7_ok:", *S.mm("r2", sym["cnt12_ptrs"]), "b cnt_ld",
        "cnt_p6:",
        "ldrb r1, [r11, #%d]" % S_PICK_TGT_B, "cmp r1, #0", "bne cnt_25",
        "ldr r0, [r11, #%d]" % V2.S_FILM, *S.mm("r2", sym["cnt24_ptrs"]), "b cnt_ld",
        "cnt_25:",
        "ldrb r0, [r11, #%d]" % S_LUT2_STR_B, "cmp r0, #0", "beq cnt_25z",
        "ldrb r0, [r11, #%d]" % S_LUT2_FILM_B, "adds r0, #1",
        "cnt_25z:", *S.mm("r2", sym["cnt25_ptrs"]),
        "cnt_ld:", "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        *S.mm("r0", V31.HDR_TXT_Y), "mul r0, r10", *S.mm("r1", V31.CNT_TXT_X * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_amber_sel"]),
        call_text(),
    ]

    # 4. Footer Left (Key Hints) + Silent Footer Right Auto-Save Status!
    src += [
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #0", "beq ftr_h", "cmp r0, #6", "beq ftr_p", "cmp r0, #7", "beq ftr_pr",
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
        # Silent Auto-Save Footer at X=716:
        #   if BG_CFG_GEN != BG_SAVED_GEN -> amber '自动保存中'
        #   else if BG_SESSION_DIRTY_VA != 0 -> gray '已自动保存'
        #   else -> BLANK (clean!)
        *S.mm("r0", BG_CFG_GEN_VA), "ldr r0, [r0]",
        *S.mm("r1", BG_SAVED_GEN_VA), "ldr r1, [r1]",
        "cmp r0, r1", "bne ftr_is_dirty",
        *S.mm("r0", BG_SESSION_DIRTY_VA), "ldr r0, [r0]",
        "cmp r0, #0", "beq ftr_s_skip",
        *S.mm("r2", sym["top_saved"]), *S.mm("r3", sym["pal_gray_bg"]), "b ftr_s_dr",
        "ftr_is_dirty:",
        *S.mm("r2", sym["top_dirty"]), *S.mm("r3", sym["pal_amber_bg"]),
        "ftr_s_dr:",
        *S.mm("r0", V31.FTR_TXT_Y), "mul r0, r10", *S.mm("r1", 716 * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", call_text(),
        "ftr_s_skip:",
    ]

    # 5. Right Card: Dynamic Contextual Panel (Preset Inspector / 24-Film Style Cards / Page Help)
    src += [
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #7", "beq rc_preset", "cmp r0, #6", "beq rc_film24",
        *S.mm("r0", 80), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10",
        *S.mm("r2", sym["hlp_hdr"]), *S.mm("r3", sym["pal_amber_crd"]), call_text(),
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #0", "beq h_p0", "cmp r0, #1", "beq h_p1", "cmp r0, #2", "beq h_p2",
        "cmp r0, #3", "beq h_p3", "cmp r0, #4", "beq h_p4", "b h_p5",
        "h_p0:", *S.mm("r4", sym["hh_l0"]), *S.mm("r5", sym["hh_l1"]), *S.mm("r6", sym["hh_l2"]), "b h_dr",
        "h_p1:", *S.mm("r4", sym["hf_l0"]), *S.mm("r5", sym["hf_l1"]), *S.mm("r6", sym["hf_l2"]), "b h_dr",
        "h_p2:", *S.mm("r4", sym["hv_l0"]), *S.mm("r5", sym["hv_l1"]), *S.mm("r6", sym["hv_l2"]), "b h_dr",
        "h_p3:", *S.mm("r4", sym["ho_l0"]), *S.mm("r5", sym["ho_l1"]), *S.mm("r6", sym["ho_l2"]), "b h_dr",
        "h_p4:", *S.mm("r4", sym["he_l0"]), *S.mm("r5", sym["he_l1"]), *S.mm("r6", sym["he_l2"]), "b h_dr",
        "h_p5:", *S.mm("r4", sym["ht_l0"]), *S.mm("r5", sym["ht_l1"]), *S.mm("r6", sym["ht_l2"]),
        "h_dr:",
        "ldr r7, [r11, #%d]" % V2.S_ROW, "lsls r7, r7, #2",
        *S.mm("r0", 132), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10",
        "ldr r2, [r4, r7]", *S.mm("r3", sym["pal_white_crd"]), call_text(),
        *S.mm("r0", 174), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10",
        "ldr r2, [r5, r7]", *S.mm("r3", sym["pal_white_crd"]), call_text(),
        *S.mm("r0", 216), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10",
        "ldr r2, [r6, r7]", *S.mm("r3", sym["pal_gray_crd"]), call_text(),
        "ldr r0, [r11, #%d]" % V2.S_PAGE, "cmp r0, #5", "bne rc_done",
        "ldr r0, [r11, #%d]" % V2.S_ROW, "cmp r0, #4", "bne rc_done",
        "ldrb r0, [r11, #%d]" % S_EXT_LUTS_B, "cmp r0, #0", "beq ab_in",
        *S.mm("r2", sym["ab_ext"]), *S.mm("r3", sym["pal_amber_crd"]), "b ab_dr",
        "ab_in:", *S.mm("r2", sym["ab_int"]), *S.mm("r3", sym["pal_gray_crd"]),
        "ab_dr:",
        *S.mm("r0", 268), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", call_text(),
        "b rc_done",

        # Page 6 Right Card
        "rc_film24:",
        *S.mm("r0", 80), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10",
        *S.mm("r2", sym["flm_hdr"]), *S.mm("r3", sym["pal_amber_crd"]), call_text(),
        "ldrb r0, [r11, #%d]" % S_PICK_TGT_B, "cmp r0, #0", "bne rcf_l2",
        "ldr r7, [r11, #%d]" % V2.S_FILM, "b rcf_go",
        "rcf_l2:",
        "ldrb r0, [r11, #%d]" % S_LUT2_STR_B, "cmp r0, #0", "beq rcf_none",
        "ldrb r7, [r11, #%d]" % S_LUT2_FILM_B,
        "rcf_go:",
        "lsls r7, r7, #2",
        *S.mm("r4", sym["f24_l0"]), *S.mm("r5", sym["f24_l1"]), *S.mm("r6", sym["f24_l2"]),
        *S.mm("r0", 132), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10",
        "ldr r2, [r4, r7]", *S.mm("r3", sym["pal_white_crd"]), call_text(),
        *S.mm("r0", 174), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10",
        "ldr r2, [r5, r7]", *S.mm("r3", sym["pal_white_crd"]), call_text(),
        *S.mm("r0", 216), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10",
        "ldr r2, [r6, r7]", *S.mm("r3", sym["pal_gray_crd"]), call_text(),
        "b rc_done",
        "rcf_none:",
        *S.mm("r0", 132), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10",
        *S.mm("r2", sym["stkn_0"]), *S.mm("r3", sym["pal_white_crd"]), call_text(),
        *S.mm("r0", 174), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10",
        *S.mm("r2", sym["stkn_1"]), *S.mm("r3", sym["pal_white_crd"]), call_text(),
        *S.mm("r0", 216), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10",
        *S.mm("r2", sym["stkn_2"]), *S.mm("r3", sym["pal_gray_crd"]), call_text(),
        "b rc_done",

        # Page 7 Right Card: Preset Inspector
        "rc_preset:",
        *S.mm("r0", 80), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10",
        *S.mm("r2", sym["pre_hdr"]), *S.mm("r3", sym["pal_amber_crd"]), call_text(),
        *S.mm("r0", PRE_SEL_VA), "ldr r0, [r0]",
        *S.mm("r1", PRE_CAP_VA), "ldr r1, [r1]",
        "cmp r0, r1", "bhs rcp_add",
        "lsls r0, r0, #3", *S.mm("r1", PRESETS_VA), "add r4, r1, r0",
        "ldr r5, [r4, #0]", "ldr r6, [r4, #4]",
        "tst r6, #0x01000000", "beq rcp_empty",
        "tst r5, #1", "beq rcp_off",
        "ubfx r0, r5, #8, #8", "cmp r0, #24", "blo rcp_f1", "movs r0, #0",
        "rcp_f1:", *S.mm("r2", sym["film_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        *S.mm("r0", 124), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_amber_crd"]), call_text(),
        *S.mm("r0", 156), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10",
        *S.mm("r2", sym["pi_mstr"]), *S.mm("r3", sym["pal_gray_crd"]), call_text(),
        "ubfx r0, r5, #16, #8", "cmp r0, #11", "blo rcp_s1", "movs r0, #10",
        "rcp_s1:", *S.mm("r2", sym["str_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        *S.mm("r0", 156), "mul r0, r10", *S.mm("r1", (V31.CARD_TX + 96) * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_white_crd"]), call_text(),
        "b rcp_l2",
        "rcp_off:",
        *S.mm("r0", 124), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10",
        *S.mm("r2", sym["pi_off"]), *S.mm("r3", sym["pal_gray_crd"]), call_text(),
        "rcp_l2:",
        "ubfx r7, r6, #0, #8", "cmp r7, #0", "beq rcp_l2_off",
        "cmp r7, #11", "blo rcp_l2_ok", "movs r7, #5",
        "rcp_l2_ok:",
        "ubfx r0, r5, #24, #8", "cmp r0, #24", "blo rcp_f2", "movs r0, #0",
        "rcp_f2:", *S.mm("r2", sym["film_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        *S.mm("r0", 204), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_amber_crd"]), call_text(),
        *S.mm("r0", 236), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10",
        *S.mm("r2", sym["pi_sstr"]), *S.mm("r3", sym["pal_gray_crd"]), call_text(),
        "mov r0, r7", *S.mm("r2", sym["str_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        *S.mm("r0", 236), "mul r0, r10", *S.mm("r1", (V31.CARD_TX + 120) * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_white_crd"]), call_text(),
        "b rcp_vid",
        "rcp_l2_off:",
        *S.mm("r0", 204), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10",
        *S.mm("r2", sym["pi_l2off"]), *S.mm("r3", sym["pal_gray_crd"]), call_text(),
        "rcp_vid:",
        "ubfx r0, r6, #16, #8", "cmp r0, #0", "beq rcp_v0",
        *S.mm("r2", sym["pi_vu1"]), "b rcp_vd",
        "rcp_v0:", *S.mm("r2", sym["pi_vu0"]),
        "rcp_vd:",
        *S.mm("r0", 288), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_white_crd"]), call_text(),
        "ldrb r0, [r11, #%d]" % S_PRE_RET_B, "cmp r0, #0", "bne rcp_gs",
        *S.mm("r2", sym["pi_go_l"]), "b rcp_gd",
        "rcp_gs:", *S.mm("r2", sym["pi_go_s"]),
        "rcp_gd:",
        *S.mm("r0", 336), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_amber_crd"]), call_text(),
        "b rc_done",
        "rcp_add:",
        *S.mm("r0", 132), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10",
        *S.mm("r2", sym["pi_add1"]), *S.mm("r3", sym["pal_white_crd"]), call_text(),
        *S.mm("r0", 174), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10",
        *S.mm("r2", sym["pi_add2"]), *S.mm("r3", sym["pal_gray_crd"]), call_text(),
        *S.mm("r0", 216), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10",
        *S.mm("r2", sym["pi_add3"]), *S.mm("r3", sym["pal_amber_crd"]), call_text(),
        "b rc_done",
        "rcp_empty:",
        *S.mm("r0", 132), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10",
        *S.mm("r2", sym["pi_empty"]), *S.mm("r3", sym["pal_gray_crd"]), call_text(),
        "ldrb r0, [r11, #%d]" % S_PRE_RET_B, "cmp r0, #0", "bne rcpe_s",
        *S.mm("r4", sym["pi_e_l2"]), *S.mm("r5", sym["pi_e_l3"]), "b rcpe_d",
        "rcpe_s:", *S.mm("r4", sym["pi_s_l2"]), *S.mm("r5", sym["pi_s_l3"]),
        "rcpe_d:",
        *S.mm("r0", 174), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10",
        "mov r2, r4", *S.mm("r3", sym["pal_white_crd"]), call_text(),
        *S.mm("r0", 216), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10",
        "mov r2, r5", *S.mm("r3", sym["pal_gray_crd"]), call_text(),
        "rc_done:",
    ]

    # 6. Rows loop
    src += [
        "movs r8, #0",
        "rlp:",
        "movs r0, #%d" % V31.ROW_DY, "mul r0, r8", "adds r0, #%d" % V31.LIST_Y0,
        "mul r0, r10", *S.mm("r1", V31.LIST_X * 4), "add r0, r0, r1", "add r5, r9, r0",
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #6", "beq cs6", "cmp r0, #7", "beq cs7",
        "ldr r1, [r11, #%d]" % V2.S_ROW, "cmp r8, r1", "beq rs", "b ru",
        "cs7:",
        *S.mm("r0", PRE_SCROLL_VA), "ldr r0, [r0]", "add r0, r0, r8",
        *S.mm("r1", PRE_SEL_VA), "ldr r1, [r1]", "cmp r0, r1", "beq rs", "b ru",
        "cs6:",
        "ldr r0, [r11, #%d]" % V2.S_SCROLL, "add r0, r0, r8",
        "ldrb r1, [r11, #%d]" % S_PICK_TGT_B, "cmp r1, #0", "bne cs6_l2",
        "ldr r1, [r11, #%d]" % V2.S_FILM, "cmp r0, r1", "beq rs", "b ru",
        "cs6_l2:",
        "ldrb r1, [r11, #%d]" % S_LUT2_STR_B, "cmp r1, #0", "beq cs6_z",
        "ldrb r1, [r11, #%d]" % S_LUT2_FILM_B, "adds r1, #1",
        "cs6_z:", "cmp r0, r1", "beq rs",
        "ru:", *S.mm("r4", V3.COL_BG), "b rf",
        "rs:", *S.mm("r4", V3.COL_SEL),
        "rf:", "movs r7, #%d" % V31.ROW_H, *band("rbg", V31.LIST_W),
        *S.mm("r4", V3.COL_LINE), "movs r7, #1", *band("rln", V31.LIST_W),
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #6", "beq ac6", "cmp r0, #7", "beq ac7",
        "ldr r1, [r11, #%d]" % V2.S_ROW, "cmp r8, r1", "bne noac", "b doac",
        "ac7:",
        *S.mm("r0", PRE_SCROLL_VA), "ldr r0, [r0]", "add r0, r0, r8",
        *S.mm("r1", PRE_SEL_VA), "ldr r1, [r1]", "cmp r0, r1", "bne noac", "b doac",
        "ac6:",
        "ldr r0, [r11, #%d]" % V2.S_SCROLL, "add r0, r0, r8",
        "ldrb r1, [r11, #%d]" % S_PICK_TGT_B, "cmp r1, #0", "bne ac6_l2",
        "ldr r1, [r11, #%d]" % V2.S_FILM, "cmp r0, r1", "bne noac", "b doac",
        "ac6_l2:",
        "ldrb r1, [r11, #%d]" % S_LUT2_STR_B, "cmp r1, #0", "beq ac6_z",
        "ldrb r1, [r11, #%d]" % S_LUT2_FILM_B, "adds r1, #1",
        "ac6_z:", "cmp r0, r1", "bne noac",
        "doac:",
        "movs r0, #%d" % V31.ROW_DY, "mul r0, r8", "adds r0, #%d" % V31.LIST_Y0,
        "mul r0, r10", *S.mm("r1", V31.LIST_X * 4), "add r0, r0, r1", "add r5, r9, r0",
        *S.mm("r4", V3.COL_AMBER), "movs r7, #%d" % V31.ROW_H, *band("acc", V31.ACC_W),
        "noac:",
        "movs r0, #%d" % V31.ROW_DY, "mul r0, r8", "adds r0, #%d" % (V31.LIST_Y0 + 16),
        "mul r6, r0, r10",
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #0", "beq lbl_h", "cmp r0, #1", "beq lbl_f", "cmp r0, #2", "beq lbl_v",
        "cmp r0, #3", "beq lbl_o", "cmp r0, #4", "beq lbl_e", "cmp r0, #5", "beq lbl_t",
        "cmp r0, #7", "beq lbl_p7",
        # Page 6 label
        "ldr r0, [r11, #%d]" % V2.S_SCROLL, "add r0, r0, r8",
        "ldrb r1, [r11, #%d]" % S_PICK_TGT_B, "cmp r1, #0", "beq lbl_6m",
        "cmp r0, #0", "bne lbl_6s",
        *S.mm("r2", sym["stk_none"]), "b lbl_pal",
        "lbl_6s:", "subs r0, #1",
        "lbl_6m:", *S.mm("r2", sym["film_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b lbl_pal",
        "lbl_p7:",
        *S.mm("r0", PRE_SCROLL_VA), "ldr r0, [r0]", "add r0, r0, r8",
        *S.mm("r1", PRE_CAP_VA), "ldr r1, [r1]",
        "cmp r0, r1", "blo lbl_p7s",
        *S.mm("r2", sym["add_slot"]),
        *S.mm("r1", PRE_SEL_VA), "ldr r1, [r1]", "cmp r0, r1", "bne lp7_abg",
        *S.mm("r3", sym["pal_amber_sel"]), "b lbl_dr",
        "lp7_abg:", *S.mm("r3", sym["pal_amber_bg"]), "b lbl_dr",
        "lbl_p7s:", *S.mm("r2", sym["pre_row_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b lbl_pal",
        "lbl_h:", *S.mm("r2", sym["home_ptrs"]), "lsls r0, r8, #2", "ldr r2, [r2, r0]", "b lbl_pal",
        "lbl_f:", *S.mm("r2", sym["film_row_ptrs"]), "lsls r0, r8, #2", "ldr r2, [r2, r0]", "b lbl_pal",
        "lbl_v:", *S.mm("r2", sym["vid_row_ptrs"]), "lsls r0, r8, #2", "ldr r2, [r2, r0]", "b lbl_pal",
        "lbl_o:", *S.mm("r2", sym["ovl_row_ptrs"]), "lsls r0, r8, #2", "ldr r2, [r2, r0]", "b lbl_pal",
        "lbl_e:", *S.mm("r2", sym["exp_row_ptrs"]), "lsls r0, r8, #2", "ldr r2, [r2, r0]", "b lbl_pal",
        "lbl_t:", *S.mm("r2", sym["tls_row_ptrs"]), "lsls r0, r8, #2", "ldr r2, [r2, r0]",
        "lbl_pal:",
        "ldr r0, [r11, #%d]" % V2.S_PAGE, "cmp r0, #6", "beq lp6", "cmp r0, #7", "beq lp7",
        "ldr r1, [r11, #%d]" % V2.S_ROW, "cmp r8, r1", "beq lp_s", "b lp_u",
        "lp7:",
        *S.mm("r0", PRE_SCROLL_VA), "ldr r0, [r0]", "add r0, r0, r8",
        *S.mm("r1", PRE_SEL_VA), "ldr r1, [r1]", "cmp r0, r1", "beq lp_s", "b lp_u",
        "lp6:",
        "ldr r0, [r11, #%d]" % V2.S_SCROLL, "add r0, r0, r8",
        "ldrb r1, [r11, #%d]" % S_PICK_TGT_B, "cmp r1, #0", "bne lp6_l2",
        "ldr r1, [r11, #%d]" % V2.S_FILM, "cmp r0, r1", "beq lp_s", "b lp_u",
        "lp6_l2:",
        "ldrb r1, [r11, #%d]" % S_LUT2_STR_B, "cmp r1, #0", "beq lp6_z",
        "ldrb r1, [r11, #%d]" % S_LUT2_FILM_B, "adds r1, #1",
        "lp6_z:", "cmp r0, r1", "beq lp_s",
        "lp_u:", *S.mm("r3", sym["pal_white_bg"]), "b lbl_dr",
        "lp_s:", *S.mm("r3", sym["pal_white_sel"]),
        "lbl_dr:",
        *S.mm("r1", V31.TXT_X * 4), "add r0, r6, r1", "add r0, r9, r0", "mov r1, r10", call_text(),

        # Row right-side value
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #0", "beq val_h", "cmp r0, #1", "beq val_f", "cmp r0, #2", "beq val_v",
        "cmp r0, #3", "beq val_o", "cmp r0, #4", "beq val_e", "cmp r0, #5", "beq val_t",
        "cmp r0, #7", "beq val_p7", "b nr",
        "val_h:", "b dr_chev",
        "val_p7:",
        *S.mm("r0", PRE_SCROLL_VA), "ldr r0, [r0]", "add r0, r0, r8",
        *S.mm("r1", PRE_CAP_VA), "ldr r1, [r1]",
        "cmp r0, r1", "bhs nr",
        "lsls r0, r0, #3", *S.mm("r1", PRESETS_VA), "add r1, r1, r0",
        "ldr r2, [r1, #4]", "tst r2, #0x01000000", "beq vp7_emp",
        "ldr r0, [r1, #0]", "tst r0, #1", "beq vp7_off",
        "ubfx r0, r0, #8, #8", "cmp r0, #24", "blo vp7_ok", "movs r0, #0",
        "vp7_ok:", *S.mm("r2", sym["film_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "vp7_off:", *S.mm("r2", sym["st_off"]), "b dr_val_gray",
        "vp7_emp:", *S.mm("r2", sym["empty_slot"]), "b dr_val_gray",
        "val_f:",
        "cmp r8, #0", "beq vf_tog", "cmp r8, #1", "beq vf_f1", "cmp r8, #2", "beq vf_s1",
        "cmp r8, #3", "beq vf_f2", "cmp r8, #4", "beq vf_s2", "b dr_chev",
        "vf_tog:", "ldr r2, [r11, #%d]" % V2.S_LUT_ON, "b dr_tog",
        "vf_f1:", "ldr r0, [r11, #%d]" % V2.S_FILM, *S.mm("r2", sym["film_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "vf_s1:", "ldr r0, [r11, #%d]" % V2.S_STRENGTH, *S.mm("r2", sym["str_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "vf_f2:",
        "ldrb r0, [r11, #%d]" % S_LUT2_STR_B, "cmp r0, #0", "beq vf_f2_off",
        "ldrb r0, [r11, #%d]" % S_LUT2_FILM_B, *S.mm("r2", sym["film_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "vf_f2_off:", *S.mm("r2", sym["st_off"]), "b dr_val_gray",
        "vf_s2:",
        "ldrb r0, [r11, #%d]" % S_LUT2_STR_B, "cmp r0, #0", "beq vf_s2_z",
        *S.mm("r2", sym["str_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "vf_s2_z:", *S.mm("r2", sym["str_0"]), "b dr_val_gray",
        "val_v:",
        "cmp r8, #0", "beq vv_r", "cmp r8, #1", "beq vv_l", "cmp r8, #5", "beq dr_chev", "b dr_soon",
        "vv_r:", "ldr r0, [r11, #%d]" % V2.S_VID_RATE, *S.mm("r2", sym["rate_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "vv_l:", "ldr r2, [r11, #%d]" % V2.S_VID_UNLIM, "b dr_tog",
        # Page 3: Overlays (o0=Guide, o1=Safe, o2=RecFrame(soon), o3=Night Red 1..5!, o4=Back)
        "val_o:",
        "cmp r8, #0", "beq vo_g", "cmp r8, #1", "beq vo_s", "cmp r8, #3", "beq vo_ng", "cmp r8, #4", "beq nr", "b dr_soon",
        "vo_g:",
        "ldrb r0, [r11, #%d]" % S_OVL_GUIDE_B, *S.mm("r2", sym["guide_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        "ldrb r0, [r11, #%d]" % S_OVL_GUIDE_B, "cmp r0, #0", "bne dr_val_amb", "b dr_val_gray",
        "vo_s:", "ldrb r2, [r11, #%d]" % S_OVL_SAFE_B, "b dr_tog",
        "vo_ng:",
        "ldrb r0, [r11, #%d]" % S_NIGHT_LVL_B, *S.mm("r2", sym["night_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        "ldrb r0, [r11, #%d]" % S_NIGHT_LVL_B, "cmp r0, #0", "bne dr_val_amb", "b dr_val_gray",
        # Page 4: Exposure (e0=M-EC(soon), e1=Min Shutter!, e2=ISO Limits!, e3=AF Scope(soon), e4=Back)
        "val_e:",
        "cmp r8, #1", "beq ve_ms", "cmp r8, #2", "beq ve_is", "cmp r8, #4", "beq nr", "b dr_soon",
        "ve_ms:",
        "ldrb r0, [r11, #%d]" % S_AE_MINSS_B, *S.mm("r2", sym["minss_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        "ldrb r0, [r11, #%d]" % S_AE_MINSS_B, "cmp r0, #0", "bne dr_val_amb", "b dr_val_gray",
        "ve_is:",
        "ldrb r0, [r11, #%d]" % S_AE_ISO_B, *S.mm("r2", sym["iso_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        "ldrb r0, [r11, #%d]" % S_AE_ISO_B, "cmp r0, #0", "bne dr_val_amb", "b dr_val_gray",
        # Page 5: Tools
        "val_t:",
        "cmp r8, #0", "beq vt_tr", "cmp r8, #1", "beq vt_ts", "cmp r8, #2", "beq vt_rs",
        "cmp r8, #4", "beq vt_ab", "cmp r8, #5", "beq nr", "b dr_soon",
        "vt_tr:", "ldr r0, [r11, #%d]" % S_TRIG, *S.mm("r2", sym["trig_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "vt_ts:", "ldrb r2, [r11, #%d]" % S_TEST_STEP_B, "cmp r2, #0", "beq dr_tog", "movs r2, #1", "b dr_tog",
        "vt_rs:", *S.mm("r2", sym["rst_go"]), "b dr_val_amb",
        "vt_ab:", *S.mm("r2", sym["about_v"]), "b dr_val_gray",
        "dr_soon:", *S.mm("r2", sym["soon"]), "b dr_val_gray",
        "dr_chev:",
        "ldr r1, [r11, #%d]" % V2.S_ROW, "cmp r8, r1", "bne dch_bg",
        *S.mm("r3", sym["pal_gray_sel"]), "b dch_go",
        "dch_bg:", *S.mm("r3", sym["pal_gray_bg"]),
        "dch_go:",
        *S.mm("r1", V31.CHEV_X * 4), "add r0, r6, r1", "add r0, r9, r0",
        "mov r1, r10", *S.mm("r2", sym["chev"]), call_text(), "b nr",
        "dr_tog:",
        "ldr r1, [r11, #%d]" % V2.S_ROW, "cmp r8, r1", "bne dtg_bg",
        *S.mm("r3", V3.COL_SEL), "b dtg_go",
        "dtg_bg:", *S.mm("r3", V3.COL_BG),
        "dtg_go:",
        "movs r0, #%d" % V31.ROW_DY, "mul r0, r8",
        "adds r0, #%d" % (V31.LIST_Y0 + V31.TOG_Y_OFF), "mul r0, r10",
        *S.mm("r1", V31.TOG_X * 4), "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10",
    ]
    bl_targets.append(TOGGLE_VA)
    src += [
        f"bl #{TOGGLE_VA:#x}", "b nr",
        "dr_val_amb:",
        "ldr r0, [r11, #%d]" % V2.S_PAGE, "cmp r0, #7", "beq dva_p7",
        "ldr r1, [r11, #%d]" % V2.S_ROW, "cmp r8, r1", "bne dva_bg", "b dva_sel",
        "dva_p7:",
        *S.mm("r0", PRE_SCROLL_VA), "ldr r0, [r0]", "add r0, r0, r8",
        *S.mm("r1", PRE_SEL_VA), "ldr r1, [r1]", "cmp r0, r1", "bne dva_bg",
        "dva_sel:", *S.mm("r3", sym["pal_amber_sel"]), "b dva_go",
        "dva_bg:", *S.mm("r3", sym["pal_amber_bg"]),
        "dva_go:",
        *S.mm("r1", V31.VAL_X * 4), "add r0, r6, r1", "add r0, r9, r0", "mov r1, r10", call_text(), "b nr",
        "dr_val_gray:",
        "ldr r0, [r11, #%d]" % V2.S_PAGE, "cmp r0, #7", "beq dvg_p7",
        "ldr r1, [r11, #%d]" % V2.S_ROW, "cmp r8, r1", "bne dvg_bg", "b dvg_sel",
        "dvg_p7:",
        *S.mm("r0", PRE_SCROLL_VA), "ldr r0, [r0]", "add r0, r0, r8",
        *S.mm("r1", PRE_SEL_VA), "ldr r1, [r1]", "cmp r0, r1", "bne dvg_bg",
        "dvg_sel:", *S.mm("r3", sym["pal_gray_sel"]), "b dvg_go",
        "dvg_bg:", *S.mm("r3", sym["pal_gray_bg"]),
        "dvg_go:",
        *S.mm("r1", V31.VAL_X * 4), "add r0, r6, r1", "add r0, r9, r0", "mov r1, r10", call_text(),
        "nr:",
        "adds r8, #1",
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #3", "beq lim5", "cmp r0, #4", "beq lim5",
        "cmp r8, #6", "blt rlp", "b dr_done",
        "lim5:", "cmp r8, #5", "blt rlp",
    ]
    src += rect(V31.LIST_X, V31.LIST_Y0 + 5 * V31.ROW_DY, V31.LIST_W, V31.ROW_H + 2, V3.COL_BG)
    src += ["dr_done:", "pop {r4-r11, pc}"]
    return S.fix_external_bls(S.assemble(src, DRAW_VA, "draw_v80"), DRAW_VA, bl_targets)


def build_installer_v80(new_key: int, new_fb: int, new_live: int, new_still: int, new_vis: int) -> bytes:
    """v8.0 Installer: initializes Night/AE state + restores 120 B v5 G95CFG.BIN + applies VID & AE/Night."""
    src = [
        "push {r4-r11, lr}", "sub sp, #0x20",
        *S.mm("r5", STATE_VA),
        "ldr r0, [r5, #%d]" % V2.S_MAGIC, *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "beq warm",
        "mov r0, r5", "movs r1, #0", *S.mm("r2", STATE_BYTES),
        "zlp:", "str r1, [r0], #4", "subs r2, #4", "bne zlp",
        *S.mm("r0", PRESETS_VA), "movs r1, #0", "movs r2, #96",
        "zpr:", "str r1, [r0], #4", "subs r2, #4", "bne zpr",
        *S.mm("r0", PRE_CAP_VA), "movs r1, #6", "str r1, [r0]",
        "movs r1, #0",
        *S.mm("r0", PRE_SCROLL_VA), "str r1, [r0]",
        *S.mm("r0", PRE_SEL_VA), "str r1, [r0]",
        *S.mm("r0", NIGHT_SAVED_VA), "str r1, [r0]",
        *S.mm("r0", STATE_MAGIC), "str r0, [r5, #%d]" % V2.S_MAGIC,
        "movs r0, #10", "str r0, [r5, #%d]" % V2.S_STRENGTH,
        "movs r0, #1", "str r0, [r5, #%d]" % V2.S_LUT_VER,
        "movs r0, #0", "str r0, [r5, #%d]" % S_TRIG, "str r0, [r5, #%d]" % V2.S_VID_RATE,
        "strb r0, [r5, #%d]" % S_LUT2_FILM_B, "strb r0, [r5, #%d]" % S_LUT2_STR_B,
        "strb r0, [r5, #%d]" % S_OVL_GUIDE_B, "strb r0, [r5, #%d]" % S_OVL_SAFE_B,
        "strb r0, [r5, #%d]" % S_NIGHT_LVL_B, "strb r0, [r5, #%d]" % S_AE_MINSS_B,
        "strb r0, [r5, #%d]" % S_AE_ISO_B,
        *S.mm("r1", BG_LAST_KEY_VA), "str r0, [r1]",
        *S.mm("r1", BG_CFG_GEN_VA), "str r0, [r1]",
        *S.mm("r1", BG_SAVED_GEN_VA), "str r0, [r1]",
        *S.mm("r1", BG_UI_REQ_GEN_VA), "str r0, [r1]",
        *S.mm("r1", BG_UI_SEEN_GEN_VA), "str r0, [r1]",
        *S.mm("r1", BG_SESSION_DIRTY_VA), "str r0, [r1]",
        f"bl #{LUT_READ_VA:#x}",
        f"bl #{CFG_READ_VA:#x}",
        "cmp r0, #0", "beq st_ap",
        *S.mm("r4", LOWBUF),
        "ldr r0, [r4, #0]", *S.mm("r1", CFG_MAGIC), "cmp r0, r1", "bne st_ap",
        "ldr r0, [r4, #4]", "ldr r2, [r4, #8]",
        "eor r1, r0, r2", *S.mm("r3", CFG_XOR), "eor r1, r1, r3",
        "ldr r3, [r4, #12]", "cmp r1, r3", "bne st_ap",
        "and r1, r0, #1", "str r1, [r5, #%d]" % V2.S_LUT_ON,
        "ubfx r1, r0, #8, #8", "cmp r1, #24", "bhs cf1", "str r1, [r5, #%d]" % V2.S_FILM,
        "cf1:",
        "ubfx r1, r0, #16, #8", "cmp r1, #1", "blo cf2", "cmp r1, #10", "bhi cf2",
        "str r1, [r5, #%d]" % V2.S_STRENGTH,
        "cf2:",
        "ubfx r1, r0, #24, #8", "cmp r1, #24", "bhs cf3", "strb r1, [r5, #%d]" % S_LUT2_FILM_B,
        "cf3:",
        "ubfx r1, r2, #0, #8", "cmp r1, #10", "bhi cf4", "strb r1, [r5, #%d]" % S_LUT2_STR_B,
        "cf4:",
        "ubfx r1, r2, #8, #4", "cmp r1, #4", "bhs cf4b", "strb r1, [r5, #%d]" % S_OVL_GUIDE_B,
        "cf4b:",
        "ubfx r1, r2, #12, #1", "strb r1, [r5, #%d]" % S_OVL_SAFE_B,
        "ubfx r1, r2, #13, #3", "cmp r1, #6", "bhs cf4c", "strb r1, [r5, #%d]" % S_NIGHT_LVL_B,
        "cf4c:",
        "movs r1, #0", "str r1, [r5, #%d]" % V2.S_VID_RATE,
        "ubfx r1, r2, #16, #1", "str r1, [r5, #%d]" % V2.S_VID_UNLIM,
        "ubfx r1, r2, #17, #3", "cmp r1, #8", "bhs cf4d", "strb r1, [r5, #%d]" % S_AE_MINSS_B,
        "cf4d:",
        "ubfx r1, r2, #20, #3", "cmp r1, #7", "bhs cf4e", "strb r1, [r5, #%d]" % S_AE_ISO_B,
        "cf4e:",
        "ubfx r1, r2, #24, #8", "cmp r1, #3", "bhs cf5", "str r1, [r5, #%d]" % S_TRIG,
        "cf5:",
        "ldr r1, [r4, #16]", "cmp r1, #%d" % CFG_VER, "bne st_ap",
        "ldr r1, [r4, #20]", "cmp r1, #6", "blo cf6", "cmp r1, #12", "bhi cf6",
        *S.mm("r0", PRE_CAP_VA), "str r1, [r0]",
        "cf6:",
        "add r6, r4, #24", *S.mm("r7", PRESETS_VA), "movs r0, #24",
        "ld_pr:", "ldr r1, [r6], #4", "str r1, [r7], #4", "subs r0, #1", "bne ld_pr",
        "st_ap:",
        f"bl #{VID_APPLY_VA:#x}",
        f"bl #{AE_NIGHT_VA:#x}",
        "b st_go",
        "warm:",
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
        f"bl #{SYNC_VA:#x}",
        *S.mm("r6", BG_TASK_ID_VA),
        "ldr r0, [r6]", "cmp r0, #1", "blt bg_spawn",
        *S.mm("r1", 512), "cmp r0, r1", "bgt bg_spawn",
        "subs r0, #1", *S.mm("r1", TASK_PTR_ARR), "ldr.w r1, [r1, r0, lsl #2]",
        "cmp r1, #0", "beq bg_spawn",
        "ldr r2, [r1, #0]", *S.mm("r3", THRD_MAGIC), "cmp r2, r3", "bne bg_spawn",
        "ldr.w r2, [r1, #0xd8]", *S.mm("r3", BG_TASK_VA | 1), "cmp r2, r3", "beq bg_keep",
        "bg_spawn:",
        *S.mm("r0", BG_CTSK_VA),
        "movs r1, #2", "str r1, [r0, #0]",
        "movs r1, #0", "str r1, [r0, #4]",
        *S.mm("r1", BG_TASK_VA | 1), "str r1, [r0, #8]",
        "movs r1, #150", "str r1, [r0, #12]",
        *S.mm("r1", BG_STACK_SIZE), "str r1, [r0, #16]",
        *S.mm("r1", BG_STACK_VA), "str r1, [r0, #20]",
        *S.mm("r12", ACRE_TSK), "blx r12", "str r0, [r6]",
        "bg_keep:",
        "ldr r0, [r6]", "str r0, [r5, #%d]" % S_BG_TID,
        *S.mm("r4", LOWBUF), "mov r6, r5", "mov r7, r4", "movs r0, #%d" % (STATE_BYTES // 4),
        "cl:", "ldr r1, [r6], #4", "str r1, [r7], #4", "subs r0, #1", "bne cl",
        "mov r0, r4", "movs r1, #%d" % STATE_BYTES, *S.mm("r2", PATH_LOG_VA),
        f"bl #{FS_WRITE_VA:#x}",
        "add sp, #0x20", "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, INST_VA, "installer_v80"), INST_VA,
        [LUT_READ_VA, CFG_READ_VA, VID_APPLY_VA, AE_NIGHT_VA, SYNC_VA, FS_WRITE_VA])


def build_bg_task_v80() -> bytes:
    """Lock-Free Background Auto-Save Task (v8.0):
    - Finishes pending saves silently even if user closed the menu within 350 ms!
    - Persists Night Red Screen + Min Shutter + Auto-ISO Limits inside cfg_word2.
    """
    src = [
        "push {r4-r8, lr}",                                       # 6 regs = 24 B (8-byte EABI aligned!)
        *S.mm("r5", STATE_VA),
        "bg_loop:",
        "movs r0, #50", *S.mm("r12", DLY_TSK), "blx r12",
        "ldr r0, [r5, #%d]" % S_BG_TICKS, "adds r0, #1", "str r0, [r5, #%d]" % S_BG_TICKS,
        "ldr r0, [r5, #%d]" % V2.S_MAGIC, *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "bne bg_loop",
        *S.mm("r0", BG_CFG_GEN_VA), "ldr r8, [r0]",
        *S.mm("r1", BG_SAVED_GEN_VA), "ldr r1, [r1]",
        "cmp r8, r1", "beq bg_loop",
        "ldr r0, [r5, #%d]" % V2.S_SCANS,
        *S.mm("r1", BG_LAST_KEY_VA), "ldr r1, [r1]",
        "subs r0, r0, r1", "cmp r0, #18", "blo bg_loop",
        "movs r0, #0", *S.mm("r12", CARD_PRESENT_FN), "blx r12",
        "cmp r0, #1", "bne bg_loop",
        # Pack cfg_word1 + cfg_word2 (now includes Night Red + AE MinSS + AE ISO!)
        "ldr r0, [r5, #%d]" % V2.S_LUT_ON,
        "ldr r1, [r5, #%d]" % V2.S_FILM, "lsls r1, r1, #8", "orr r0, r0, r1",
        "ldr r1, [r5, #%d]" % V2.S_STRENGTH, "lsls r1, r1, #16", "orr r0, r0, r1",
        "ldrb r1, [r5, #%d]" % S_LUT2_FILM_B, "lsls r1, r1, #24", "orr r0, r0, r1",
        "ldrb r2, [r5, #%d]" % S_LUT2_STR_B,
        "ldrb r1, [r5, #%d]" % S_OVL_GUIDE_B, "orr r2, r2, r1, lsl #8",
        "ldrb r1, [r5, #%d]" % S_OVL_SAFE_B, "orr r2, r2, r1, lsl #12",
        "ldrb r1, [r5, #%d]" % S_NIGHT_LVL_B, "orr r2, r2, r1, lsl #13",
        "ldr r1, [r5, #%d]" % V2.S_VID_UNLIM, "orr r2, r2, r1, lsl #16",
        "ldrb r1, [r5, #%d]" % S_AE_MINSS_B, "orr r2, r2, r1, lsl #17",
        "ldrb r1, [r5, #%d]" % S_AE_ISO_B, "orr r2, r2, r1, lsl #20",
        "ldr r1, [r5, #%d]" % S_TRIG, "orr r2, r2, r1, lsl #24",
        *S.mm("r4", LOWBUF),
        *S.mm("r1", CFG_MAGIC), "str r1, [r4, #0]",
        "str r0, [r4, #4]", "str r2, [r4, #8]",
        "eor r0, r0, r2", *S.mm("r1", CFG_XOR), "eor r0, r0, r1", "str r0, [r4, #12]",
        "movs r0, #%d" % CFG_VER, "str r0, [r4, #16]",
        *S.mm("r0", PRE_CAP_VA), "ldr r0, [r0]", "str r0, [r4, #20]",
        *S.mm("r6", PRESETS_VA), "add r7, r4, #24", "movs r0, #24",
        "bg_cp:", "ldr r1, [r6], #4", "str r1, [r7], #4", "subs r0, #1", "bne bg_cp",
        "mov r0, r4", "movs r1, #%d" % CFG_BYTES, *S.mm("r2", PATH_CFG_VA),
        f"bl #{FS_WRITE_VA:#x}",
        *S.mm("r0", BG_SAVED_GEN_VA), "str r8, [r0]",
        "ldr r0, [r5, #%d]" % V2.S_CFG_SAVED, "adds r0, #1", "str r0, [r5, #%d]" % V2.S_CFG_SAVED,
        "ldr r0, [r5, #%d]" % S_BG_SAVES, "adds r0, #1", "str r0, [r5, #%d]" % S_BG_SAVES,
        *S.mm("r0", BG_SAVES_VA), "ldr r1, [r0]", "adds r1, #1", "str r1, [r0]",
        *S.mm("r0", BG_UI_REQ_GEN_VA), "ldr r1, [r0]", "adds r1, #1", "str r1, [r0]",
        "b bg_loop",
    ]
    return S.fix_external_bls(S.assemble(src, BG_TASK_VA, "bg_task_v80"), BG_TASK_VA, [FS_WRITE_VA])


def build_key_stub_v80() -> bytes:
    """v8.0 Key Handler:
    - Clears BG_SESSION_DIRTY_VA on menu open (silent footer when no edits made!).
    - Sets BG_SESSION_DIRTY_VA = 1 inside bump_cfg_gen().
    - Page 3 Row 3: cycles Night Red Screen 0..5 -> calls AE_NIGHT_VA!
    - Page 4 Row 1: cycles Min Shutter 0..7 -> calls AE_NIGHT_VA!
    - Page 4 Row 2: cycles Auto-ISO Limits 0..6 -> calls AE_NIGHT_VA!
    - Page 5 Row 2 (Reset): resets Night Red + Min Shutter + ISO Limits too!
    """
    def bump_cfg_gen() -> list[str]:
        return [
            *S.mm("r6", BG_CFG_GEN_VA), "ldr r7, [r6]", "adds r7, #1", "str r7, [r6]",
            *S.mm("r6", BG_SESSION_DIRTY_VA), "movs r7, #1", "str r7, [r6]",
        ]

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
        f"bl #{ERASE_VA:#x}", f"bl #{VIS_REAP_VA:#x}", "b ks_done",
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
        "movs r2, #0", "str r2, [r3, #%d]" % S_HOLD, "str r2, [r3, #%d]" % S_REPLAY,
        *S.mm("r6", BG_SESSION_DIRTY_VA), "str r2, [r6]",         # Fresh silent footer on open!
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
        "cmp r2, #1", "beq cr_end",
        "ldr r2, [r4, #0x00]", "orr r2, r2, r7", "str r2, [r4, #0x00]",
        "ldr r2, [r4, #0x04]", "orr r2, r2, r7", "str r2, [r4, #0x04]",
        "ldr r2, [r4, #0x08]", "orr r2, r2, r7", "str r2, [r4, #0x08]",
        "ldr r2, [r4, #0x0c]", "orr r2, r2, r7", "str r2, [r4, #0x0c]",
        "b cr_done",
        "cr_end:",
        "ldr r2, [r4, #0x00]", "bic r2, r2, r7", "str r2, [r4, #0x00]",
        "ldr r2, [r4, #0x04]", "bic r2, r2, r7", "str r2, [r4, #0x04]",
        "ldr r2, [r4, #0x08]", "bic r2, r2, r7", "str r2, [r4, #0x08]",
        "ldr r2, [r4, #0x0c]", "bic r2, r2, r7", "str r2, [r4, #0x0c]",
        "cr_done:", "msr cpsr_c, r6", "b ks_done",

        "is_open:",
        "tst r1, #0x10", "beq io_bg",
        "ldr r2, [r3, #%d]" % S_TRIG,
        "cmp r2, #1", "beq mr_d", "cmp r2, #2", "beq mr_a",
        "movs r7, #0x10", "b mr_c",
        "mr_d:", "movs r7, #0x40", "b mr_c",
        "mr_a:", *S.mm("r7", 0x400),
        "mr_c:",
        "tst r0, r7", "bne do_mt",
        "bic r1, r1, #0x10", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "io_bg:",
        *S.mm("r6", BG_UI_REQ_GEN_VA), "ldr r2, [r6]",
        *S.mm("r7", BG_UI_SEEN_GEN_VA), "ldr r6, [r7]",
        "cmp r2, r6", "beq io_run",
        "str r2, [r7]",
        "movs r0, #0", f"bl #{REDRAW_VA:#x}", "b do_mt",
        "io_run:",
        "tst r5, #0x1f", "beq do_mt",
        "ldr r6, [r3, #%d]" % V2.S_SCANS, *S.mm("r7", BG_LAST_KEY_VA), "str r6, [r7]",
        "ldr r2, [r3, #%d]" % V2.S_PAGE,
        "cmp r2, #0", "beq k_home", "cmp r2, #1", "beq k_film", "cmp r2, #2", "beq k_vid",
        "cmp r2, #3", "beq k_ovl", "cmp r2, #4", "beq k_exp", "cmp r2, #5", "beq k_tls",
        "cmp r2, #7", "beq k_pre", "b k_pick",

        # Page 4: Exposure (e1=Min Shutter 0..7, e2=ISO Limits 0..6, e4=Back)
        "k_exp:",
        "tst r5, #0xc", "bne move_5",
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x12", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #1", "beq ke_ms", "cmp r2, #2", "beq ke_is", "cmp r2, #4", "beq go_home", "b do_mt",
        "ke_ms:",
        "ldrb r2, [r3, #%d]" % S_AE_MINSS_B, "adds r2, #1", "cmp r2, #8", "blo kems_ok", "movs r2, #0",
        "kems_ok:", "strb r2, [r3, #%d]" % S_AE_MINSS_B,
        *bump_cfg_gen(), f"bl #{AE_NIGHT_VA:#x}", "b do_rd",
        "ke_is:",
        "ldrb r2, [r3, #%d]" % S_AE_ISO_B, "adds r2, #1", "cmp r2, #7", "blo keis_ok", "movs r2, #0",
        "keis_ok:", "strb r2, [r3, #%d]" % S_AE_ISO_B,
        *bump_cfg_gen(), f"bl #{AE_NIGHT_VA:#x}", "b do_rd",

        # Page 3: Overlays (o0=Guide, o1=Safe, o3=Night Red 0..5, o4=Back)
        "k_ovl:",
        "tst r5, #0xc", "bne move_5",
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x12", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #0", "beq ov_g", "cmp r2, #1", "beq ov_s",
        "cmp r2, #3", "beq ov_ng", "cmp r2, #4", "beq go_home", "b do_mt",
        "ov_g:",
        "ldrb r2, [r3, #%d]" % S_OVL_GUIDE_B, "adds r2, #1", "cmp r2, #4", "blo ovg_ok", "movs r2, #0",
        "ovg_ok:", "strb r2, [r3, #%d]" % S_OVL_GUIDE_B, *bump_cfg_gen(), "b do_rd",
        "ov_s:",
        "ldrb r2, [r3, #%d]" % S_OVL_SAFE_B, "eor r2, r2, #1", "strb r2, [r3, #%d]" % S_OVL_SAFE_B,
        *bump_cfg_gen(), "b do_rd",
        "ov_ng:",
        "ldrb r2, [r3, #%d]" % S_NIGHT_LVL_B, "adds r2, #1", "cmp r2, #6", "blo ovng_ok", "movs r2, #0",
        "ovng_ok:", "strb r2, [r3, #%d]" % S_NIGHT_LVL_B,
        *bump_cfg_gen(), f"bl #{AE_NIGHT_VA:#x}", "b do_rd",

        "move_5:",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "tst r5, #0x4", "beq m5_dn", "subs r2, #1", "bge m5_st", "movs r2, #4", "b m5_st",
        "m5_dn:", "tst r5, #0x8", "beq do_mt", "adds r2, #1", "cmp r2, #5", "blo m5_st", "movs r2, #0",
        "m5_st:", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",

        "k_home:",
        "tst r5, #0x1", "bne do_close",
        "tst r5, #0x12", "beq move_6",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "str r2, [r3, #%d]" % S_HOME_ROW,
        "cmp r2, #0", "beq ent_pre",
        "str r2, [r3, #%d]" % V2.S_PAGE, "movs r2, #0", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "ent_pre:",
        "movs r2, #0", "strb r2, [r3, #%d]" % S_PRE_RET_B,
        "movs r2, #7", "str r2, [r3, #%d]" % V2.S_PAGE,
        "movs r2, #0", *S.mm("r6", PRE_SEL_VA), "str r2, [r6]",
        *S.mm("r6", PRE_SCROLL_VA), "str r2, [r6]", "b do_rd",

        "k_pre:",
        "tst r5, #0xc", "bne kp_mv",
        "tst r5, #0x1", "beq kp_act",
        "ldrb r2, [r3, #%d]" % S_PRE_RET_B, "cmp r2, #0", "beq go_home",
        "str r2, [r3, #%d]" % V2.S_PAGE, "movs r2, #5", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "kp_mv:",
        *S.mm("r6", PRE_CAP_VA), "ldr r1, [r6]", "cmp r1, #12", "bhs kpm_n", "adds r1, #1",
        "kpm_n:",
        *S.mm("r6", PRE_SEL_VA), "ldr r2, [r6]",
        "tst r5, #0x4", "beq kpm_dn",
        "subs r2, #1", "bge kpm_st", "subs r2, r1, #1", "b kpm_st",
        "kpm_dn:", "adds r2, #1", "cmp r2, r1", "blo kpm_st", "movs r2, #0",
        "kpm_st:", "str r2, [r6]",
        *S.mm("r6", PRE_SCROLL_VA), "ldr r1, [r6]",
        "cmp r2, r1", "bge kps_h", "mov r1, r2", "b kps_s",
        "kps_h:", "adds r0, r1, #5", "cmp r2, r0", "ble kps_s", "subs r1, r2, #5",
        "kps_s:", "str r1, [r6]", "b do_rd",
        "kp_act:",
        "tst r5, #0x12", "beq do_mt",
        *S.mm("r6", PRE_SEL_VA), "ldr r2, [r6]",
        *S.mm("r7", PRE_CAP_VA), "ldr r1, [r7]",
        "cmp r2, r1", "blo kp_slot",
        "cmp r1, #12", "bhs do_mt",
        "adds r1, #1", "str r1, [r7]", *bump_cfg_gen(), "b do_rd",
        "kp_slot:",
        "lsls r2, r2, #3", *S.mm("r6", PRESETS_VA), "add r6, r6, r2",
        "ldrb r2, [r3, #%d]" % S_PRE_RET_B, "cmp r2, #0", "bne kp_save",
        "ldr r1, [r6, #4]", "tst r1, #0x01000000", "beq do_mt",
        "ldr r0, [r6, #0]",
        "and r2, r0, #1", "str r2, [r3, #%d]" % V2.S_LUT_ON,
        "ubfx r2, r0, #8, #8", "str r2, [r3, #%d]" % V2.S_FILM,
        "ubfx r2, r0, #16, #8", "str r2, [r3, #%d]" % V2.S_STRENGTH,
        "ubfx r2, r0, #24, #8", "strb r2, [r3, #%d]" % S_LUT2_FILM_B,
        "ubfx r2, r1, #0, #8", "strb r2, [r3, #%d]" % S_LUT2_STR_B,
        "movs r2, #0", "str r2, [r3, #%d]" % V2.S_VID_RATE,
        "ubfx r2, r1, #16, #8", "str r2, [r3, #%d]" % V2.S_VID_UNLIM,
        f"bl #{VID_APPLY_VA:#x}", "b dirty_lut",
        "kp_save:",
        "ldr r0, [r3, #%d]" % V2.S_LUT_ON,
        "ldr r1, [r3, #%d]" % V2.S_FILM, "lsls r1, r1, #8", "orr r0, r0, r1",
        "ldr r1, [r3, #%d]" % V2.S_STRENGTH, "lsls r1, r1, #16", "orr r0, r0, r1",
        "ldrb r1, [r3, #%d]" % S_LUT2_FILM_B, "lsls r1, r1, #24", "orr r0, r0, r1",
        "str r0, [r6, #0]",
        "ldrb r0, [r3, #%d]" % S_LUT2_STR_B,
        "ldr r1, [r3, #%d]" % V2.S_VID_UNLIM, "lsls r1, r1, #16", "orr r0, r0, r1",
        "orr r0, r0, #0x01000000", "str r0, [r6, #4]",
        *bump_cfg_gen(),
        "ldrb r2, [r3, #%d]" % S_PRE_RET_B, "str r2, [r3, #%d]" % V2.S_PAGE,
        "movs r2, #5", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",

        "k_film:",
        "tst r5, #0x1", "bne go_home", "tst r5, #0x12", "beq move_6",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #0", "beq kf_tog", "cmp r2, #1", "beq kf_p1",
        "cmp r2, #2", "beq kf_str", "cmp r2, #3", "beq kf_p2", "cmp r2, #5", "beq kf_sav",
        "ldrb r2, [r3, #%d]" % S_LUT2_STR_B, "adds r2, #1", "cmp r2, #11", "blo kf2s", "movs r2, #0",
        "kf2s:", "strb r2, [r3, #%d]" % S_LUT2_STR_B, "b dirty_lut",
        "kf_sav:",
        "movs r2, #1", "strb r2, [r3, #%d]" % S_PRE_RET_B,
        "movs r2, #7", "str r2, [r3, #%d]" % V2.S_PAGE,
        "movs r2, #0", *S.mm("r6", PRE_SEL_VA), "str r2, [r6]",
        *S.mm("r6", PRE_SCROLL_VA), "str r2, [r6]", "b do_rd",
        "kf_tog:",
        "ldr r2, [r3, #%d]" % V2.S_LUT_ON, "eor r2, r2, #1", "str r2, [r3, #%d]" % V2.S_LUT_ON, "b dirty_lut",
        "kf_p1:",
        "movs r2, #0", "strb r2, [r3, #%d]" % S_PICK_TGT_B,
        "movs r2, #6", "str r2, [r3, #%d]" % V2.S_PAGE,
        "ldr r2, [r3, #%d]" % V2.S_FILM, "cmp r2, #18", "bls psc", "movs r2, #18", "b psc",
        "kf_p2:",
        "movs r2, #1", "strb r2, [r3, #%d]" % S_PICK_TGT_B,
        "movs r2, #6", "str r2, [r3, #%d]" % V2.S_PAGE,
        "ldrb r2, [r3, #%d]" % S_LUT2_STR_B, "cmp r2, #0", "beq psc",
        "ldrb r2, [r3, #%d]" % S_LUT2_FILM_B, "adds r2, #1",
        "cmp r2, #19", "bls psc", "movs r2, #19",
        "psc:", "str r2, [r3, #%d]" % V2.S_SCROLL, "b do_rd",
        "kf_str:",
        "ldr r2, [r3, #%d]" % V2.S_STRENGTH, "adds r2, #1", "cmp r2, #11", "blo kfs", "movs r2, #1",
        "kfs:", "str r2, [r3, #%d]" % V2.S_STRENGTH, "b dirty_lut",

        "k_vid:",
        "tst r5, #0x1", "bne go_home", "tst r5, #0x12", "beq move_6",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #1", "beq kv_l", "cmp r2, #5", "beq kv_sav", "b do_mt",
        "kv_sav:",
        "movs r2, #2", "strb r2, [r3, #%d]" % S_PRE_RET_B,
        "movs r2, #7", "str r2, [r3, #%d]" % V2.S_PAGE,
        "movs r2, #0", *S.mm("r6", PRE_SEL_VA), "str r2, [r6]",
        *S.mm("r6", PRE_SCROLL_VA), "str r2, [r6]", "b do_rd",
        "kv_l:",
        "ldr r2, [r3, #%d]" % V2.S_VID_UNLIM, "eor r2, r2, #1", "str r2, [r3, #%d]" % V2.S_VID_UNLIM,
        *bump_cfg_gen(), f"bl #{VID_APPLY_VA:#x}", "b do_rd",

        "k_tls:",
        "tst r5, #0x1", "bne go_home", "tst r5, #0x12", "beq move_6",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #0", "beq kt_tr", "cmp r2, #1", "beq kt_ts",
        "cmp r2, #2", "beq kt_rst", "cmp r2, #5", "beq go_home", "b do_mt",
        "kt_tr:",
        "ldr r2, [r3, #%d]" % S_TRIG, "adds r2, #1", "cmp r2, #3", "blo kt_tr_ok", "movs r2, #0",
        "kt_tr_ok:", "str r2, [r3, #%d]" % S_TRIG, *bump_cfg_gen(), "b do_rd",
        "kt_ts:",
        "ldrb r2, [r3, #%d]" % S_TEST_STEP_B, "cmp r2, #0", "bne kt_ts_off",
        "movs r2, #1", "strb r2, [r3, #%d]" % S_TEST_STEP_B,
        "movs r2, #0", "strb r2, [r3, #%d]" % S_TEST_TAKEN_B,
        "str r2, [r3, #%d]" % V2.S_LUT_ON, "movs r2, #10", "str r2, [r3, #%d]" % V2.S_STRENGTH,
        "ldr r2, [r3, #%d]" % V2.S_LUT_VER, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_LUT_VER,
        "b do_close",
        "kt_ts_off:",
        "movs r2, #0", "strb r2, [r3, #%d]" % S_TEST_STEP_B,
        "strb r2, [r3, #%d]" % S_TEST_TAKEN_B, "b do_rd",
        "kt_rst:",
        "movs r2, #0", "str r2, [r3, #%d]" % V2.S_LUT_ON, "str r2, [r3, #%d]" % V2.S_FILM,
        "movs r6, #10", "str r6, [r3, #%d]" % V2.S_STRENGTH,
        "strb r2, [r3, #%d]" % S_LUT2_FILM_B, "strb r2, [r3, #%d]" % S_LUT2_STR_B,
        "strb r2, [r3, #%d]" % S_OVL_GUIDE_B, "strb r2, [r3, #%d]" % S_OVL_SAFE_B,
        "strb r2, [r3, #%d]" % S_NIGHT_LVL_B, "strb r2, [r3, #%d]" % S_AE_MINSS_B,
        "strb r2, [r3, #%d]" % S_AE_ISO_B,
        "str r2, [r3, #%d]" % V2.S_VID_RATE, "str r2, [r3, #%d]" % V2.S_VID_UNLIM,
        "str r2, [r3, #%d]" % S_TRIG, "strb r2, [r3, #%d]" % S_TEST_STEP_B,
        f"bl #{VID_APPLY_VA:#x}",
        f"bl #{AE_NIGHT_VA:#x}",
        "b dirty_lut",

        "move_6:",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "tst r5, #0x4", "beq m6_dn", "subs r2, #1", "bge m6_st", "movs r2, #5", "b m6_st",
        "m6_dn:", "tst r5, #0x8", "beq do_mt", "adds r2, #1", "cmp r2, #6", "blo m6_st", "movs r2, #0",
        "m6_st:", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",

        "k_pick:",
        "tst r5, #0x1", "beq kp_k",
        "movs r2, #1", "str r2, [r3, #%d]" % V2.S_PAGE,
        "ldrb r2, [r3, #%d]" % S_PICK_TGT_B, "cmp r2, #0", "bne kpr_2",
        "movs r2, #1", "b kpr_s",
        "kpr_2:", "movs r2, #3",
        "kpr_s:", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "kp_k:",
        "ldrb r6, [r3, #%d]" % S_PICK_TGT_B, "cmp r6, #0", "bne kp_l2",
        "ldr r2, [r3, #%d]" % V2.S_FILM,
        "tst r5, #0x4", "beq kp_d1", "subs r2, #1", "bge kp_s1", "movs r2, #23", "b kp_s1",
        "kp_d1:", "tst r5, #0x8", "beq kp_p1", "adds r2, #1", "cmp r2, #24", "blo kp_s1", "movs r2, #0", "b kp_s1",
        "kp_p1:", "tst r5, #0x12", "beq do_mt", "adds r2, #6", "cmp r2, #24", "blo kp_s1", "subs r2, #24",
        "kp_s1:", "str r2, [r3, #%d]" % V2.S_FILM,
        "movs r1, #1", "str r1, [r3, #%d]" % V2.S_LUT_ON, "b sync_sc",
        "kp_l2:",
        "ldrb r1, [r3, #%d]" % S_LUT2_STR_B, "cmp r1, #0", "beq kpl2_z",
        "ldrb r2, [r3, #%d]" % S_LUT2_FILM_B, "adds r2, #1", "b kpl2_m",
        "kpl2_z:", "movs r2, #0",
        "kpl2_m:",
        "tst r5, #0x4", "beq kp_d2", "subs r2, #1", "bge kp_s2", "movs r2, #24", "b kp_s2",
        "kp_d2:", "tst r5, #0x8", "beq kp_p2", "adds r2, #1", "cmp r2, #25", "blo kp_s2", "movs r2, #0", "b kp_s2",
        "kp_p2:", "tst r5, #0x12", "beq do_mt", "adds r2, #6", "cmp r2, #25", "blo kp_s2", "subs r2, #25",
        "kp_s2:",
        "cmp r2, #0", "bne kpl2_on",
        "movs r1, #0", "strb r1, [r3, #%d]" % S_LUT2_STR_B, "b sync_sc",
        "kpl2_on:",
        "subs r1, r2, #1", "strb r1, [r3, #%d]" % S_LUT2_FILM_B,
        "ldrb r1, [r3, #%d]" % S_LUT2_STR_B, "cmp r1, #0", "bne sync_sc",
        "movs r1, #5", "strb r1, [r3, #%d]" % S_LUT2_STR_B,
        "movs r1, #1", "str r1, [r3, #%d]" % V2.S_LUT_ON,
        "sync_sc:",
        "ldr r1, [r3, #%d]" % V2.S_SCROLL,
        "cmp r2, r1", "bge sc_h", "mov r1, r2", "b sc_s",
        "sc_h:", "adds r5, r1, #5", "cmp r2, r5", "ble sc_s", "subs r1, r2, #5",
        "sc_s:", "str r1, [r3, #%d]" % V2.S_SCROLL,
        "dirty_lut:",
        "ldr r2, [r3, #%d]" % V2.S_LUT_VER, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_LUT_VER,
        *bump_cfg_gen(),
        "do_rd:", "movs r0, #0", f"bl #{REDRAW_VA:#x}", "b do_mt",
        "go_home:",
        "movs r2, #0", "str r2, [r3, #%d]" % V2.S_PAGE,
        "ldr r2, [r3, #%d]" % S_HOME_ROW, "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "do_close:",
        "ldr r1, [r3, #%d]" % V2.S_FLAGS, "bic r1, r1, #0x41", "orr r1, r1, #4", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "ldr r2, [r3, #%d]" % V2.S_CLOSE, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_CLOSE,
        *S.mm("r5", GUARD_VA), "movs r2, #0", "str r2, [r5]",
        f"bl #{ERASE_VA:#x}", f"bl #{VIS_REAP_VA:#x}",
        "do_mt:",
        *S.mm("r3", STATE_VA),
        "mrs r5, cpsr", "cpsid i", "movs r1, #4", *S.mm("r6", MUTE_MASK),
        "mt_lp:", "ldr r2, [r4]", "bic r2, r2, r6", "str r2, [r4], #4",
        "subs r1, #1", "bne mt_lp",
        "ldr r1, [r3, #%d]" % V2.S_FLAGS,
        "mov.w r6, #0x80000000",
        "tst r1, #0x40", "beq ka_chk_rel",
        "bic r1, r1, #0x40", "orr r1, r1, #0x20", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "ldr r2, [r4, #0x14]", "orr r2, r2, r6", "str r2, [r4, #0x14]", "b mt_done",
        "ka_chk_rel:",
        "tst r1, #0x20", "beq ka_chk_trig",
        "bic r1, r1, #0x20", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "ldr r2, [r4, #0x14]", "bic r2, r2, r6", "str r2, [r4, #0x14]", "b mt_done",
        "ka_chk_trig:",
        "tst r1, #1", "beq mt_done",
        "ldr r2, [r3, #%d]" % V2.S_SCANS,
        "movs r7, #255", "ands r2, r2, r7", "cmp r2, #0", "bne mt_done",
        "orr r1, r1, #0x40", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "mt_done:", "msr cpsr_c, r5",
        "ks_done:", "pop {r0-r7, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, KEY_STUB_VA, "key_stub_v80"), KEY_STUB_VA,
        [KEY_TARGET, ERASE_VA, ERASE_VA, VIS_REAP_VA, VIS_REAP_VA, REDRAW_VA, REDRAW_VA,
         AE_NIGHT_VA, AE_NIGHT_VA, AE_NIGHT_VA, VID_APPLY_VA, VID_APPLY_VA, VID_APPLY_VA,
         AE_NIGHT_VA, REDRAW_VA, ERASE_VA, VIS_REAP_VA])


def _sync_vas() -> None:
    V73._sync_vas()
    for name in ("INST_VA", "FS_WRITE_VA", "CFG_READ_VA", "SYNC_VA", "HELPER_VA",
                 "PATH_LOG_VA", "PATH_CFG_VA", "PATH_LUTS_VA", "TRAMP_VA", "SWAP_VA", "TEXT_VA",
                 "TOGGLE_VA", "DRAW_VA", "REDRAW_VA", "ERASE_VA", "VID_APPLY_VA",
                 "LIVE_TRAMP_VA", "STILL_TRAMP_VA", "LUT_STUB_VA", "KEY_STUB_VA",
                 "VIS_HOOK_VA", "VIS_REAP_VA", "LUT_READ_VA", "WIDTH_VA", "DATA_VA", "FONT_VA",
                 "ID_LUT_VA", "FILMS_VA", "WORK_LUT_VA", "STOCK_BUF_VA", "PLUGIN_SIZE",
                 "STATE_MAGIC", "STATE_BYTES", "CFG_MAGIC", "SW30_MASK", "DATA_MAX", "FONT_MAX"):
        for mod in (V2, V3, V31, V34, V35, V40, V41, V42, V50, V60, V61, V70, V73):
            if hasattr(mod, name):
                setattr(mod, name, globals()[name])


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    _sync_vas()
    assert V3.WIDTH_VA == WIDTH_VA and V3.FONT_VA == FONT_VA
    assert PLUGIN_LOAD + PLUGIN_SIZE <= 0x847F0000

    new_key = struct.unpack("<I", S.assemble([f"bl #{KEY_STUB_VA:#x}"], KEY_SITE, "k"))[0]
    new_fb = struct.unpack("<I", S.assemble([f"b.w #{TRAMP_VA:#x}"], FUNNEL_SITE, "f"))[0]
    new_live = struct.unpack("<I", S.assemble([f"bl #{LIVE_TRAMP_VA:#x}"], LIVE_HOOK, "l"))[0]
    new_still = struct.unpack("<I", S.assemble([f"b.w #{STILL_TRAMP_VA:#x}"], STILL_HOOK, "s"))[0]
    new_vis = struct.unpack("<I", S.assemble([f"bl #{VIS_HOOK_VA:#x}"], VIS_SITE, "v"))[0]

    widths, font_bytes, data_sec, sym, n_glyphs = build_v80_strings_and_font()
    parts = [
        ("installer_v80", build_installer_v80(new_key, new_fb, new_live, new_still, new_vis), INST_OFF, INST_MAX),
        ("fs_write", V2.build_fs_write(), FS_WRITE_OFF, FS_WRITE_MAX),
        ("cfg_read_v80", V73.build_cfg_read_v73(), CFG_READ_OFF, CFG_READ_MAX),
        ("sync_v40", V40.build_sync_v40(), SYNC_OFF, SYNC_MAX),
        ("helper", V2.build_helper(), HELPER_OFF, HELPER_MAX),
        ("tramp", V2.build_tramp(), TRAMP_OFF, TRAMP_MAX),
        ("swap_v60", V60.build_swap_v60(), SWAP_OFF, SWAP_MAX),
        ("text_aa_v73", V73.build_text_aa_v73(), TEXT_OFF, TEXT_MAX),
        ("toggle", V31.build_toggle_pill_30(), TOGGLE_OFF, TOGGLE_MAX),
        ("draw_v80", build_draw_v80(sym), DRAW_OFF, DRAW_MAX),
        ("bg_task_v80", build_bg_task_v80(), BG_TASK_OFF, BG_TASK_MAX),
        ("redraw_v42", V42.build_redraw_v42(), REDRAW_OFF, REDRAW_MAX),
        ("erase", V31.build_erase_v31(), ERASE_OFF, ERASE_MAX),
        ("vid_apply", V61.build_vid_apply_v61(), VID_APPLY_OFF, VID_APPLY_MAX),
        ("ae_night_v80", build_ae_night_apply_v80(sym), AE_NIGHT_OFF, AE_NIGHT_MAX),
        ("live_tramp", V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt80"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st80"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub_v70", V70.build_lut_stub_v70(sym), LUT_STUB_OFF, LUT_STUB_MAX),
        ("key_stub_v80", build_key_stub_v80(), KEY_STUB_OFF, KEY_STUB_MAX),
        ("vis_hook", V35.build_vis_hook_v35(), VIS_HOOK_OFF, VIS_HOOK_MAX),
        ("vis_reap", V41.build_vis_reapply_v41(), VIS_REAP_OFF, VIS_REAP_MAX),
        ("lut_read", V50.build_lut_pack_read_v50(sym), LUT_READ_OFF, LUT_READ_MAX),
        ("widths", widths, WIDTH_OFF, WIDTH_MAX),
        ("data", data_sec, DATA_OFF, DATA_MAX),
        ("font_aa", font_bytes, FONT_OFF, FONT_MAX),
    ]
    img = bytearray(PLUGIN_SIZE)
    budget = {}
    for name, code, off, maxn in parts:
        assert len(code) <= maxn, (name, len(code), maxn)
        img[off:off + len(code)] = code
        budget[name] = {"off": hex(off), "len": len(code), "max": maxn, "free": maxn - len(code)}

    img[PATHS_OFF:PATHS_OFF + len(V1.PATH_LOG)] = V1.PATH_LOG
    img[PATHS_OFF + 0x18:PATHS_OFF + 0x18 + len(V1.PATH_CFG)] = V1.PATH_CFG
    img[PATHS_OFF + 0x30:PATHS_OFF + 0x30 + len(PATH_LUTS)] = PATH_LUTS
    img[ID_LUT_OFF:ID_LUT_OFF + TABLE_BYTES] = LSEL.pack_logical(COMP.identity())
    recs = LSEL.load_pack(V1.NOVALUTS)
    for i, (_, idx, _) in enumerate(ZH.FILMS_ZH):
        off = FILMS_OFF + i * TABLE_BYTES
        img[off:off + TABLE_BYTES] = LSEL.pack_logical(recs[idx][2])

    struct.pack_into("<4sIIIIIII", img, 0, b"G95P", 0x00200001, PLUGIN_SIZE, 0x20, PLUGIN_LOAD, 0, 1, 1)
    struct.pack_into("<I", img, 0x14, zlib.crc32(img) & 0xFFFFFFFF)
    with open(OUT, "wb") as f:
        f.write(img)

    sha = hashlib.sha256(img).hexdigest()
    meta = {
        "version": "v8.0-zh", "path": OUT, "size": len(img), "sha256": sha, "glyphs": n_glyphs,
        "ae_entry_va": hex(AE_ENTRY_VA), "mtx_state_va": hex(MTX_STATE_VA), "budget": budget,
    }
    with open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2, ensure_ascii=False)
    print(f"BUILT NOVA v8.0 ZH (Night Red Screen + Min Shutter + Auto-ISO Limits + Silent Footer): "
          f"{OUT} ({len(img)} B) glyphs={n_glyphs} sha256={sha}")


if __name__ == "__main__":
    main()
