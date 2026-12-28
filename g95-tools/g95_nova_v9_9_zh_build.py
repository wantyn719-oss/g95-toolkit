#!/usr/bin/env python3
"""G95 NOVA v9.9 — Complete Right-Hand Help Card Polish (All 6 Main Tabs + All 28 Sub-Items + 24th Film).

Keeps 100% of locked hardware-verified v9.8 (5d1ff0e4) runtime code untouched, and performs
a full, idiomatic Chinese rewrite of EVERY right-hand help card across:
  - Page 0: 主菜单 (6大选项卡)
  - Page 1: 胶片与色彩 (6个子项)
  - Page 2: 视频性能解锁 (6个子项, including in-camera playable Open Gate 4:3 & Cinema 4K)
  - Page 3: 构图与叠加层 (5个子项, including auto-hide in Menu & Playback, Rec Tally, Night Red Screen)
  - Page 4: 曝光与对焦 (5个子项)
  - Page 5: 工具与系统 (6个子项, including 1.5s 25-shot ColorChecker tip & pull-battery stock restore)
  - Film #24 (负冲 X-Pro 200S) description corrected to match its high-contrast cyan cross-processed look.

Strictly enforces <= 254 glyphs and <= 240px max line width on every single right-hand card line.
New file (AGENTS rule 13: never overwrite previous builders/snapshots).
"""
from __future__ import annotations

import hashlib
import inspect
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
import g95_nova_v8_0_zh_build as V80                              # noqa: E402
import g95_nova_v8_1_zh_build as V81                              # noqa: E402
import g95_nova_v8_2_zh_build as V82                              # noqa: E402
import g95_nova_v8_3_zh_build as V83                              # noqa: E402
import g95_nova_v8_4_zh_build as V84                              # noqa: E402
import g95_nova_v8_5_zh_build as V85                              # noqa: E402
import g95_nova_v8_6_zh_build as V86                              # noqa: E402
import g95_nova_v8_7_zh_build as V87                              # noqa: E402
import g95_nova_v8_8_zh_build as V88                              # noqa: E402
import g95_nova_v8_9_zh_build as V89                              # noqa: E402
import g95_nova_v9_0_zh_build as V90                              # noqa: E402
import g95_nova_v9_1_zh_build as V91                              # noqa: E402
import g95_nova_v9_2_zh_build as V92                              # noqa: E402
import g95_nova_v9_3_zh_build as V93                              # noqa: E402
import g95_nova_v9_4_zh_build as V94                              # noqa: E402
import g95_nova_v9_5_zh_build as V95                              # noqa: E402
import g95_nova_v9_6_zh_build as V96                              # noqa: E402
import g95_nova_v9_7_zh_build as V97                              # noqa: E402
import g95_nova_v9_8_zh_build as V98                              # noqa: E402

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v9_9_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
PLUGIN_LOAD = V98.PLUGIN_LOAD
HOLD_SCANS, SW30_MASK, MUTE_MASK = V98.HOLD_SCANS, V98.SW30_MASK, V98.MUTE_MASK
TOUCH_SITE, TOUCH_ORIG, TOUCH_TARGET = V98.TOUCH_SITE, V98.TOUCH_ORIG, V98.TOUCH_TARGET
C4K_TBL1_VA, C4K_TBL2_VA = V98.C4K_TBL1_VA, V98.C4K_TBL2_VA
CAM_MODE_VA, REC_STATE_VA = V98.CAM_MODE_VA, V98.REC_STATE_VA
DCACHE_CLEAN_INV = V98.DCACHE_CLEAN_INV
CAP_ASP_SITE, CAP_ASP_ORIG, CAP_ASP_OG43 = V98.CAP_ASP_SITE, V98.CAP_ASP_ORIG, V98.CAP_ASP_OG43
CAP_WIN_SITE, CAP_WIN_STOCK, CAP_WIN_OG43, CAP_WIN_C4K = (
    V98.CAP_WIN_SITE, V98.CAP_WIN_STOCK, V98.CAP_WIN_OG43, V98.CAP_WIN_C4K)
ENC_RES_SITE, ENC_RES_STOCK, ENC_RES_OG43, ENC_RES_C4K = (
    V98.ENC_RES_SITE, V98.ENC_RES_STOCK, V98.ENC_RES_OG43, V98.ENC_RES_C4K)
MENU_ON_VA = V98.MENU_ON_VA
Q23_ROW_VA, Q23_TAG_U32 = V98.Q23_ROW_VA, V98.Q23_TAG_U32
Q23_CLS_STOCK, Q23_ENG_STOCK = V98.Q23_CLS_STOCK, V98.Q23_ENG_STOCK
Q23_CLS_OG43, Q23_ENG_OG43 = V98.Q23_CLS_OG43, V98.Q23_ENG_OG43
Q23_CLS_C4K, Q23_ENG_C4K = V98.Q23_CLS_C4K, V98.Q23_ENG_C4K
AE_SELF_PTR, COL_REC_RED = V98.AE_SELF_PTR, V98.COL_REC_RED
CAMINFO_NVRAM_VA, SHUTTER_BUF_VA = V98.CAMINFO_NVRAM_VA, V98.SHUTTER_BUF_VA
ACRE_TSK, DLY_TSK, CARD_PRESENT_FN = V98.ACRE_TSK, V98.DLY_TSK, V98.CARD_PRESENT_FN
TASK_PTR_ARR, THRD_MAGIC = V98.TASK_PTR_ARR, V98.THRD_MAGIC
MTX_STATE_VA, MTX_TABLE_A_VA, MTX_TABLE_B_VA = V98.MTX_STATE_VA, V98.MTX_TABLE_A_VA, V98.MTX_TABLE_B_VA
NIGHT_ORIG_VA, NIGHT_SAVED_VA = V98.NIGHT_ORIG_VA, V98.NIGHT_SAVED_VA
AE_ENTRY_VA, AE_FLASH1_VA, AE_FLASH2_VA = V98.AE_ENTRY_VA, V98.AE_FLASH1_VA, V98.AE_FLASH2_VA
PRESETS_VA, PRE_CAP_VA, PRE_SCROLL_VA, PRE_SEL_VA = (
    V98.PRESETS_VA, V98.PRE_CAP_VA, V98.PRE_SCROLL_VA, V98.PRE_SEL_VA)
MAX_PRESETS, CFG_BYTES, CFG_VER = V98.MAX_PRESETS, V98.CFG_BYTES, V98.CFG_VER
BG_CTSK_VA, BG_TASK_ID_VA, BG_SAVES_VA, BG_LAST_KEY_VA = (
    V98.BG_CTSK_VA, V98.BG_TASK_ID_VA, V98.BG_SAVES_VA, V98.BG_LAST_KEY_VA)
BG_CFG_GEN_VA, BG_SAVED_GEN_VA, BG_UI_REQ_GEN_VA, BG_UI_SEEN_GEN_VA = (
    V98.BG_CFG_GEN_VA, V98.BG_SAVED_GEN_VA, V98.BG_UI_REQ_GEN_VA, V98.BG_UI_SEEN_GEN_VA)
BG_SESSION_DIRTY_VA = V98.BG_SESSION_DIRTY_VA
BG_STACK_VA, BG_STACK_SIZE = V98.BG_STACK_VA, V98.BG_STACK_SIZE
WORK_LUT_VA, LUT2_TMP_VA, STOCK_BUF_VA = V98.WORK_LUT_VA, V98.LUT2_TMP_VA, V98.STOCK_BUF_VA
S_BG_TID, S_BG_TICKS, S_BG_SAVES = V98.S_BG_TID, V98.S_BG_TICKS, V98.S_BG_SAVES
KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = V98.KEY_SITE, V98.KEY_ORIG, V98.KEY_TARGET, V98.KEY_STATE
FUNNEL_SITE, FUNNEL_ORIG, FUNNEL_CONT, SCREEN_CTX, EGL_WAIT_CLIENT = (
    V98.FUNNEL_SITE, V98.FUNNEL_ORIG, V98.FUNNEL_CONT, V98.SCREEN_CTX, V98.EGL_WAIT_CLIENT)
LIVE_HOOK, LIVE_ORIG, LIVE_STALE = V98.LIVE_HOOK, V98.LIVE_ORIG, V98.LIVE_STALE
STILL_HOOK, STILL_ORIG, STILL_STALE, LUT_ORIG_RT = (
    V98.STILL_HOOK, V98.STILL_ORIG, V98.STILL_STALE, V98.LUT_ORIG_RT)
VIS_SITE, VIS_ORIG, VIS_APPLY, VIS_REAPPLY, LOCK13_ACQ, LOCK13_REL = (
    V98.VIS_SITE, V98.VIS_ORIG, V98.VIS_APPLY, V98.VIS_REAPPLY, V98.LOCK13_ACQ, V98.LOCK13_REL)
REC_LIMIT_SITE, REC_LIMIT_ORIG, REC_LIMIT_PATCH = (
    V98.REC_LIMIT_SITE, V98.REC_LIMIT_ORIG, V98.REC_LIMIT_PATCH)
FS_PARSE, FS_OPEN, FS_READ, FS_WRITE, FS_CLOSE, FS_FLUSH, DCACHE_CLEAN = (
    V98.FS_PARSE, V98.FS_OPEN, V98.FS_READ, V98.FS_WRITE, V98.FS_CLOSE, V98.FS_FLUSH, V98.DCACHE_CLEAN)
LOWBUF, GUARD_VA, STATE_VA = V98.LOWBUF, V98.GUARD_VA, V98.STATE_VA
STATE_MAGIC = 0x4E563939                                          # 'NV99'
CFG_MAGIC, CFG_XOR, STATE_BYTES, PATH_LUTS = V98.CFG_MAGIC, V98.CFG_XOR, V98.STATE_BYTES, V98.PATH_LUTS
S_TRIG, S_HOLD, S_REPLAY, S_REPLAY_KEY, S_PREV_RAW, S_VIS_HITS, S_HOME_ROW = (
    V98.S_TRIG, V98.S_HOLD, V98.S_REPLAY, V98.S_REPLAY_KEY, V98.S_PREV_RAW,
    V98.S_VIS_HITS, V98.S_HOME_ROW)
S_PRE_RET_B, S_TEST_STEP_B, S_TEST_TAKEN_B, S_EXT_LUTS_B = (
    V98.S_PRE_RET_B, V98.S_TEST_STEP_B, V98.S_TEST_TAKEN_B, V98.S_EXT_LUTS_B)
S_LUT2_FILM_B, S_LUT2_STR_B, S_PICK_TGT_B, S_OVL_GUIDE_B, S_OVL_SAFE_B = (
    V98.S_LUT2_FILM_B, V98.S_LUT2_STR_B, V98.S_PICK_TGT_B, V98.S_OVL_GUIDE_B, V98.S_OVL_SAFE_B)
S_NIGHT_LVL_B, S_AE_MINSS_B, S_AE_ISO_B, S_OVL_REC_B, S_VID_MODE_B = (
    V98.S_NIGHT_LVL_B, V98.S_AE_MINSS_B, V98.S_AE_ISO_B, V98.S_OVL_REC_B, V98.S_VID_MODE_B)

INST_OFF, INST_MAX = V98.INST_OFF, V98.INST_MAX
FS_WRITE_OFF, FS_WRITE_MAX = V98.FS_WRITE_OFF, V98.FS_WRITE_MAX
CFG_READ_OFF, CFG_READ_MAX = V98.CFG_READ_OFF, V98.CFG_READ_MAX
SYNC_OFF, SYNC_MAX = V98.SYNC_OFF, V98.SYNC_MAX
HELPER_OFF, HELPER_MAX = V98.HELPER_OFF, V98.HELPER_MAX
PATHS_OFF, PATHS_MAX = V98.PATHS_OFF, V98.PATHS_MAX
TRAMP_OFF, TRAMP_MAX = V98.TRAMP_OFF, V98.TRAMP_MAX
SWAP_OFF, SWAP_MAX = V98.SWAP_OFF, V98.SWAP_MAX
TEXT_OFF, TEXT_MAX = V98.TEXT_OFF, V98.TEXT_MAX
TOGGLE_OFF, TOGGLE_MAX = V98.TOGGLE_OFF, V98.TOGGLE_MAX
FMT_U32_OFF, FMT_U32_MAX = V98.FMT_U32_OFF, V98.FMT_U32_MAX
DRAW_OFF, DRAW_MAX = V98.DRAW_OFF, V98.DRAW_MAX
BG_TASK_OFF, BG_TASK_MAX = V98.BG_TASK_OFF, V98.BG_TASK_MAX
REDRAW_OFF, REDRAW_MAX = V98.REDRAW_OFF, V98.REDRAW_MAX
ERASE_OFF, ERASE_MAX = V98.ERASE_OFF, V98.ERASE_MAX
VID_APPLY_OFF, VID_APPLY_MAX = V98.VID_APPLY_OFF, V98.VID_APPLY_MAX
TOUCH_HOOK_OFF, TOUCH_HOOK_MAX = V98.TOUCH_HOOK_OFF, V98.TOUCH_HOOK_MAX
AE_NIGHT_OFF, AE_NIGHT_MAX = V98.AE_NIGHT_OFF, V98.AE_NIGHT_MAX
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = V98.LIVE_TRAMP_OFF, V98.LIVE_TRAMP_MAX
STILL_TRAMP_OFF, STILL_TRAMP_MAX = V98.STILL_TRAMP_OFF, V98.STILL_TRAMP_MAX
LUT_STUB_OFF, LUT_STUB_MAX = V98.LUT_STUB_OFF, V98.LUT_STUB_MAX
KEY_STUB_OFF, KEY_STUB_MAX = V98.KEY_STUB_OFF, V98.KEY_STUB_MAX
VIS_HOOK_OFF, VIS_HOOK_MAX = V98.VIS_HOOK_OFF, V98.VIS_HOOK_MAX
VIS_REAP_OFF, VIS_REAP_MAX = V98.VIS_REAP_OFF, V98.VIS_REAP_MAX
LUT_READ_OFF, LUT_READ_MAX = V98.LUT_READ_OFF, V98.LUT_READ_MAX
WIDTH_OFF, WIDTH_MAX = V98.WIDTH_OFF, V98.WIDTH_MAX
DATA_OFF, DATA_MAX = V98.DATA_OFF, V98.DATA_MAX
FONT_OFF, FONT_MAX = V98.FONT_OFF, V98.FONT_MAX
ID_LUT_OFF = V98.ID_LUT_OFF
TABLE_BYTES, FILM_COUNT, FILMS_OFF, PLUGIN_SIZE, SECTION_BYTES = (
    V98.TABLE_BYTES, V98.FILM_COUNT, V98.FILMS_OFF, V98.PLUGIN_SIZE, V98.SECTION_BYTES)

INST_VA, FS_WRITE_VA, CFG_READ_VA, SYNC_VA = V98.INST_VA, V98.FS_WRITE_VA, V98.CFG_READ_VA, V98.SYNC_VA
HELPER_VA, PATH_LOG_VA, PATH_CFG_VA, PATH_LUTS_VA = (
    V98.HELPER_VA, V98.PATH_LOG_VA, V98.PATH_CFG_VA, V98.PATH_LUTS_VA)
TRAMP_VA, SWAP_VA, TEXT_VA, TOGGLE_VA, FMT_U32_VA = (
    V98.TRAMP_VA, V98.SWAP_VA, V98.TEXT_VA, V98.TOGGLE_VA, V98.FMT_U32_VA)
DRAW_VA, BG_TASK_VA, REDRAW_VA, ERASE_VA = V98.DRAW_VA, V98.BG_TASK_VA, V98.REDRAW_VA, V98.ERASE_VA
VID_APPLY_VA, TOUCH_HOOK_VA, AE_NIGHT_VA = V98.VID_APPLY_VA, V98.TOUCH_HOOK_VA, V98.AE_NIGHT_VA
LIVE_TRAMP_VA, STILL_TRAMP_VA, LUT_STUB_VA, KEY_STUB_VA = (
    V98.LIVE_TRAMP_VA, V98.STILL_TRAMP_VA, V98.LUT_STUB_VA, V98.KEY_STUB_VA)
VIS_HOOK_VA, VIS_REAP_VA, LUT_READ_VA = V98.VIS_HOOK_VA, V98.VIS_REAP_VA, V98.LUT_READ_VA
WIDTH_VA, DATA_VA, FONT_VA, ID_LUT_VA, FILMS_VA = (
    V98.WIDTH_VA, V98.DATA_VA, V98.FONT_VA, V98.ID_LUT_VA, V98.FILMS_VA)
VIEW_W, VIEW_H, PANEL_STRIDE, ERASE_BYTES, FTR_TXT_Y = (
    V98.VIEW_W, V98.VIEW_H, V98.PANEL_STRIDE, V98.ERASE_BYTES, V98.FTR_TXT_Y)

POLISHED_HELP: dict[str, str] = {
    "about_v": "NOVA V9.9",
    "st_stock": "原厂色彩",
    # Page 0: 主菜单 (6大选项卡)
    "hh0_0": "一键切换常用预设", "hh0_1": "上限 12 预设槽位", "hh0_2": "进入查看预设内容",
    "hh1_0": "内置 24 款胶片",   "hh1_1": "可叠 2 层 3D LUT", "hh1_2": "照片视频同步开启",
    "hh2_0": "4:3 Open Gate",     "hh2_1": "C4K 与无限时长",   "hh2_2": "用 4K 24p MP4",
    "hh3_0": "画幅线与安全框",    "hh3_1": "录制红框与红屏",   "hh3_2": "菜单回放自动隐藏",
    "hh4_0": "最低快门与 ISO",    "hh4_1": "P/A 档自动开启",   "hh4_2": "防暗光低快门",
    "hh5_0": "呼出键与一键色卡",  "hh5_1": "查快门与开机次数", "hh5_2": "恢复默认与本机",
    # Page 1: 胶片与色彩 (6子项)
    "hf0_0": "照片视频同步开启",  "hf0_1": "开启用已选胶片",   "hf0_2": "关闭回原厂色彩",
    "hf1_0": "第 1 层主胶片",     "hf1_1": "主色彩与反差",     "hf1_2": "可用卡上外置 LUT",
    "hf2_0": "调节主胶片强度",    "hf2_1": "100% 全部风格",    "hf2_2": "50%-80% 自然柔和",
    "hf3_0": "第 2 层 3D 叠加",   "hf3_1": "可选关闭或叠胶片", "hf3_2": "主色柔和+风格层",
    "hf4_0": "调节第 2 层强度",   "hf4_1": "20%-50% 微调风格", "hf4_2": "0% 关闭第 2 层",
    "hf5_0": "保存进我的预设",    "hf5_1": "存胶片叠加与时限", "hf5_2": "自动存卡保存",
    # Page 2: 视频性能解锁 (6子项)
    "hv0_0": "原厂安全 100M",     "hv0_1": "安全录制不卡停",   "hv0_2": "高码率待开发",
    "hv1_0": "解 29:59 时限",     "hv1_1": "长视频录制不断",   "hv1_2": "适合长时间视频",
    "hv2_0": "3328X2496 4:3",     "hv2_1": "选 4K 24p MP4 录", "hv2_2": "机内可播防切幅",
    "hv3_0": "C4K 4096X2160",     "hv3_1": "选 4K 24p MP4 录", "hv3_2": "机内可播/不同开",
    "hv4_0": "微调快门同步扫描",  "hv4_1": "功能待开发",       "hv4_2": "本机未开启",
    "hv5_0": "保存已选视频与",    "hv5_1": "胶片叠加设置",     "hv5_2": "自动存卡保存",
    # Page 3: 构图与叠加层 (5子项)
    "ho0_0": "2.39:1/4:5/三分线", "ho0_1": "取景参考不入片",   "ho0_2": "菜单回放自动隐藏",
    "ho1_0": "显示 90% 安全框",   "ho1_1": "安全构图参考线",   "ho1_2": "菜单回放自动隐藏",
    "ho2_0": "录制时显示红框",    "ho2_1": "防未按录制键",     "ho2_2": "停录自动关闭",
    "ho3_0": "1-5 档夜景红屏",    "ho3_1": "暗光夜拍取景用",   "ho3_2": "照片视频保原色",
    "ho4_0": "返回主菜单",        "ho4_1": "按左键返回上页",   "ho4_2": "按快门回取景",
    # Page 4: 曝光与对焦 (5子项)
    "he0_0": "M档自动ISO补偿",    "he0_1": "功能待开发",       "he0_2": "本机未开启",
    "he1_0": "P/A 自动 ISO 下",   "he1_1": "限制最低快门",     "he1_2": "防暗光低快门",
    "he2_0": "P/A 自动 ISO 下",   "he2_1": "限制高感上下限",   "he2_2": "调节高感与画质",
    "he3_0": "对焦放大参考用",    "he3_1": "功能待开发",       "he3_2": "本机未开启",
    "he4_0": "返回主菜单",        "he4_1": "按左键返回上页",   "he4_2": "按快门回取景",
    # Page 5: 工具与系统 (6子项)
    "ht0_0": "切换长按呼出键",    "ht0_1": "长按 0.5s 开菜单", "ht0_2": "点按用原厂功能",
    "ht1_0": "开启回取景自动切",  "ht1_1": "停 1.5s 拍 25 张", "ht1_2": "原厂+24 款胶片",
    "ht2_0": "一键重置全部设置",  "ht2_1": "恢复胶片视频默认", "ht2_2": "自动存卡保存",
    "ht3_0": "本机原厂次数",      "ht3_1": " ",                "ht3_2": " ",
    "ht4_0": "NOVA V9.9",         "ht4_1": "拔卡断电回原厂",   "ht4_2": "安全无感卡加载",
    "ht5_0": "返回主菜单",        "ht5_1": "按左键返回上页",   "ht5_2": "按快门回取景",
}


def build_v99_strings_and_font() -> tuple[bytes, bytes, bytes, dict[str, int], int]:
    """Build v9.9 strings & 24px AA font with all 34 polished help cards + fixed film #24."""
    str_src = inspect.getsource(V81.build_v81_strings_and_font)
    # Inject POLISHED_HELP update + film24_help[23] fix right before glyph collection!
    anchor = '    film24_help = ['
    end_anchor = '    for i, (l0, l1, l2) in enumerate(film24_help):'
    assert anchor in str_src and end_anchor in str_src
    inject = (
        '    raw_strings.update(POLISHED_HELP)\n'
        '    film24_help[23] = ("高反差冷青负冲", "冷调复古风格感", "适合风光与街拍")\n'
        '    for i, (l0, l1, l2) in enumerate(film24_help):'
    )
    str_src = str_src.replace(end_anchor, inject, 1)
    ns = dict(globals())
    exec(str_src, ns)
    widths, font_bytes, data_sec, sym, n_glyphs = ns["build_v81_strings_and_font"]()
    assert n_glyphs <= 254, f"Glyph budget exceeded: {n_glyphs} > 254"
    return widths, font_bytes, data_sec, sym, n_glyphs


def _sync_vas() -> None:
    V98._sync_vas()
    for name in ("INST_VA", "FS_WRITE_VA", "CFG_READ_VA", "SYNC_VA", "HELPER_VA",
                 "PATH_LOG_VA", "PATH_CFG_VA", "PATH_LUTS_VA", "TRAMP_VA", "SWAP_VA", "TEXT_VA",
                 "TOGGLE_VA", "FMT_U32_VA", "DRAW_VA", "BG_TASK_VA", "REDRAW_VA", "ERASE_VA",
                 "VID_APPLY_VA", "TOUCH_HOOK_VA", "AE_NIGHT_VA", "LIVE_TRAMP_VA", "STILL_TRAMP_VA",
                 "LUT_STUB_VA", "KEY_STUB_VA", "VIS_HOOK_VA", "VIS_REAP_VA", "LUT_READ_VA",
                 "WIDTH_VA", "DATA_VA", "FONT_VA", "ID_LUT_VA", "FILMS_VA", "WORK_LUT_VA",
                 "STOCK_BUF_VA", "PLUGIN_SIZE", "STATE_MAGIC", "STATE_BYTES", "CFG_MAGIC",
                 "SW30_MASK", "DATA_MAX", "FONT_MAX", "S_OVL_REC_B", "S_VID_MODE_B",
                 "BG_SESSION_DIRTY_VA", "REC_STATE_VA", "CAM_MODE_VA"):
        for mod in (V2, V3, V31, V34, V35, V40, V41, V42, V50, V60, V61, V70, V73, V80, V81, V82, V83, V84, V85, V86, V87, V88, V89, V90, V91, V92, V93, V94, V95, V96, V97, V98):
            if hasattr(mod, name):
                setattr(mod, name, globals()[name])


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    _sync_vas()
    assert PLUGIN_LOAD + PLUGIN_SIZE <= 0x847F0000

    new_key = struct.unpack("<I", S.assemble([f"bl #{KEY_STUB_VA:#x}"], KEY_SITE, "k"))[0]
    new_fb = struct.unpack("<I", S.assemble([f"b.w #{TRAMP_VA:#x}"], FUNNEL_SITE, "f"))[0]
    new_live = struct.unpack("<I", S.assemble([f"bl #{LIVE_TRAMP_VA:#x}"], LIVE_HOOK, "l"))[0]
    new_still = struct.unpack("<I", S.assemble([f"b.w #{STILL_TRAMP_VA:#x}"], STILL_HOOK, "s"))[0]
    new_vis = struct.unpack("<I", S.assemble([f"bl #{VIS_HOOK_VA:#x}"], VIS_SITE, "v"))[0]
    new_touch = struct.unpack("<I", S.assemble([f"bl #{TOUCH_HOOK_VA:#x}"], TOUCH_SITE, "t"))[0]

    widths, font_bytes, data_sec, sym, n_glyphs = build_v99_strings_and_font()

    parts = [
        ("installer_v96", V96.build_installer_v96(new_key, new_fb, new_live, new_still, new_vis, new_touch), INST_OFF, INST_MAX),
        ("fs_write", V2.build_fs_write(), FS_WRITE_OFF, FS_WRITE_MAX),
        ("cfg_read_v99", V73.build_cfg_read_v73(), CFG_READ_OFF, CFG_READ_MAX),
        ("sync_v96", V96.build_sync_v96(), SYNC_OFF, SYNC_MAX),
        ("helper", V2.build_helper(), HELPER_OFF, HELPER_MAX),
        ("tramp", V2.build_tramp(), TRAMP_OFF, TRAMP_MAX),
        ("swap_v96", V96.build_swap_v96(), SWAP_OFF, SWAP_MAX),
        ("text_aa_v73", V73.build_text_aa_v73(), TEXT_OFF, TEXT_MAX),
        ("toggle", V31.build_toggle_pill_30(), TOGGLE_OFF, TOGGLE_MAX),
        ("fmt_u32_v81", V81.build_fmt_u32_v81(sym), FMT_U32_OFF, FMT_U32_MAX),
        ("draw_v96", V96.build_draw_v96(sym), DRAW_OFF, DRAW_MAX),
        ("bg_task_v94", V94.build_bg_task_v94(), BG_TASK_OFF, BG_TASK_MAX),
        ("redraw_v42", V42.build_redraw_v42(), REDRAW_OFF, REDRAW_MAX),
        ("erase", V31.build_erase_v31(), ERASE_OFF, ERASE_MAX),
        ("vid_apply_v96", V96.build_vid_apply_v96(), VID_APPLY_OFF, VID_APPLY_MAX),
        ("touch_hook_v96", V96.build_touch_hook_v96(), TOUCH_HOOK_OFF, TOUCH_HOOK_MAX),
        ("ae_night_v84", V84.build_ae_night_apply_v84(sym), AE_NIGHT_OFF, AE_NIGHT_MAX),
        ("live_tramp", V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt99"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st99"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub_v97", V97.build_lut_stub_v97(sym), LUT_STUB_OFF, LUT_STUB_MAX),
        ("key_stub_v98", V98.build_key_stub_v98(), KEY_STUB_OFF, KEY_STUB_MAX),
        ("vis_hook", V35.build_vis_hook_v35(), VIS_HOOK_OFF, VIS_HOOK_MAX),
        ("vis_reap", V41.build_vis_reapply_v41(), VIS_REAP_OFF, VIS_REAP_MAX),
        ("lut_read", V50.build_lut_pack_read_v50(sym), LUT_READ_OFF, LUT_READ_MAX),
        ("widths", widths, WIDTH_OFF, WIDTH_MAX),
        ("data", data_sec, DATA_OFF, DATA_MAX),
        ("font", font_bytes, FONT_OFF, FONT_MAX),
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
    with open(OUT, "wb") as fp:
        fp.write(img)

    sha = hashlib.sha256(img).hexdigest()
    meta = {
        "version": "v9.9-zh", "path": OUT, "size": len(img), "sha256": sha,
        "plugin_load": hex(PLUGIN_LOAD), "state_va": hex(STATE_VA),
        "state_magic": hex(STATE_MAGIC), "glyphs": n_glyphs,
        "budget": budget,
    }
    with open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8") as fp:
        json.dump(meta, fp, indent=2, ensure_ascii=False)
    print(f"BUILT NOVA v9.9 ZH (Full 34-Card Help Polish): {OUT} ({len(img)} B) glyphs={n_glyphs}/254 sha256={sha}")
    for k in ("data", "font"):
        b = budget[k]
        print(f"  {k:16s}: {b['len']:5d}/{b['max']:5d} (free {b['free']:5d})")


if __name__ == "__main__":
    main()
