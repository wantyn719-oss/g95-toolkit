#!/usr/bin/env python3
"""G95 NOVA v7.0 — Background Auto-Save RTOS Task + True 3D LUT Composition (lut9_compose) + Tear-Free Double-Buffered Redraw.

Upgrades over v6.1 (AGENTS Rules 0, 13, 14, 15):
  1. Safe Background Auto-Save RTOS Task (BG_TASK_VA, priority 150, 24 KiB stack at 0x847C4000):
     - Uses verified G95 uITRON APIs: acre_tsk (0x04145898 -> 0x83FC5898) and dly_tsk (0x04328C88 -> 0x841A8C88),
       with exact G85 NOVA task_alive() guard against G95 task pointer table 0x0624F710 ('THRD' + entry PC).
     - Debounces 350 ms after the last keypress, verifies SD card A: mount state == 2 (0x0614EDC4, from fs_mount
       0x042E98BA), and flushes 68 B A:\\G95CFG.BIN automatically in the background!
     - Zero file I/O when cfg_dirty == 0 (never touches SD card during shooting/video recording).
     - Zero need to press Playback before powering off; top bar automatically transitions "自动保存中" -> "已自动保存".
  2. True 3D LUT Composition (F2(F1(x)), exact G85 NOVA lutc.c lut9_compose trilinear math):
     - Pass 1: WORK_LUT = lerp(Identity, Film1, S_STRENGTH)
     - Pass 2 (when S_LUT2_STR_B > 0): LUT2_TMP = lerp(Identity, Film2, S_LUT2_STR_B), then trilinearly samples
       LUT2_TMP at every output (Y, Cb, Cr) of WORK_LUT via GRID_TO_HW[729] + 8-corner weighted sum!
     - Preserves independent 主强度 (10..100%) and 叠加强度 (0..100%) without washing out Film 1.
  3. Tear-Free Double-Buffered Redraw (redraw_v70):
     - Draws the complete menu into the hidden offscreen back buffer first, then fast-blits 32 B/iter (ldmia/stmia)
       into the live front buffer so the visible display is NEVER wiped to black mid-frame -> zero occasional flicker!
  4. Retains v6.1 safe 4K 100M lock (4K_CLAMP_UNTOUCHED) + 29:59 unlimited recording + all v6.0 features.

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
import g95_nova_v6_0_zh_build as V60                              # noqa: E402
import g95_nova_v6_1_zh_build as V61                              # noqa: E402

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v7_0_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "nova_v7_0_zh_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT

# ---- Verified G95 RTOS & Hardware Status Addresses (all program code via g95_addr!) ----
ACRE_TSK = A.program_link_to_runtime(0x04145898) | 1              # uITRON acre_tsk(const T_CTSK *pk) -> task id
DLY_TSK = A.program_link_to_runtime(0x04328C88) | 1               # uITRON dly_tsk(u32 ms)
TASK_PTR_ARR = 0x0624F710                                         # kernel TCB pointer array: tptr[id - 1]
THRD_MAGIC = 0x54485244                                           # 'THRD' ThreadX TCB magic at tcb[0]
CARD_MOUNT_STATE = 0x0614EDC4                                     # u8 A: mount state (2 = mounted, from fs_mount 0x042E98BA)

# ---- Free RAM allocation in verified 0x847C3F00..0x847CFFFF postboot1 gap ----
BG_CTSK_VA = 0x847C3F00                                           # 24 B T_CTSK struct
BG_TASK_ID_VA = 0x847C3F20                                        # u32 persistent task id across warm reloads
BG_SAVES_VA = 0x847C3F24                                          # u32 background auto-save count (telemetry)
BG_LAST_KEY_VA = 0x847C3F28                                       # u32 S_SCANS timestamp of last cfg change (debounce)
BG_STACK_VA = 0x847C4000                                          # 24 KiB (0x6000) stack for background auto-save task
BG_STACK_SIZE = 0x6000
WORK_LUT_VA = 0x847CA000                                          # 2,916 B active composed LUT (hardware order)
LUT2_TMP_VA = 0x847CAC00                                          # 2,916 B Layer-2 LUT at S_LUT2_STR_B (hardware order)
STOCK_BUF_VA = 0x847CB800                                         # 2 x 2,944 B stock LUT backup buffers

# ---- Inherited verified addresses ----
KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = (
    V61.KEY_SITE, V61.KEY_ORIG, V61.KEY_TARGET, V61.KEY_STATE)
MUTE_MASK, HOLD_SCANS, SW30_MASK, K_HALF, KA_BIT = (
    V61.MUTE_MASK, V61.HOLD_SCANS, V61.SW30_MASK, V61.K_HALF, V61.KA_BIT)
FUNNEL_SITE, FUNNEL_ORIG, FUNNEL_CONT, SCREEN_CTX, EGL_WAIT_CLIENT = (
    V61.FUNNEL_SITE, V61.FUNNEL_ORIG, V61.FUNNEL_CONT, V61.SCREEN_CTX, V61.EGL_WAIT_CLIENT)
LIVE_HOOK, LIVE_ORIG, LIVE_STALE = V61.LIVE_HOOK, V61.LIVE_ORIG, V61.LIVE_STALE
STILL_HOOK, STILL_ORIG, STILL_STALE, LUT_ORIG_RT = (
    V61.STILL_HOOK, V61.STILL_ORIG, V61.STILL_STALE, V61.LUT_ORIG_RT)
UI_HOOK, UI_ORIG, UI_STALE = V61.UI_HOOK, V61.UI_ORIG, V61.UI_STALE
EVENT_HOOK, EVENT_ORIG, EVENT_STALE = V61.EVENT_HOOK, V61.EVENT_ORIG, V61.EVENT_STALE
VIS_SITE, VIS_ORIG, VIS_APPLY, VIS_REAPPLY, LOCK13_ACQ, LOCK13_REL = (
    V61.VIS_SITE, V61.VIS_ORIG, V61.VIS_APPLY, V61.VIS_REAPPLY, V61.LOCK13_ACQ, V61.LOCK13_REL)
REC_LIMIT_SITE, REC_LIMIT_ORIG, REC_LIMIT_PATCH = (
    V61.REC_LIMIT_SITE, V61.REC_LIMIT_ORIG, V61.REC_LIMIT_PATCH)
FS_PARSE, FS_OPEN, FS_READ, FS_WRITE, FS_CLOSE, FS_FLUSH, DCACHE_CLEAN = (
    V61.FS_PARSE, V61.FS_OPEN, V61.FS_READ, V61.FS_WRITE, V61.FS_CLOSE, V61.FS_FLUSH, V61.DCACHE_CLEAN)
LOWBUF, GUARD_VA, STATE_VA = V61.LOWBUF, V61.GUARD_VA, V61.STATE_VA
STATE_MAGIC = 0x4E563730                                          # 'NV70'
CFG_MAGIC, CFG_XOR, CFG_BYTES = V61.CFG_MAGIC, V61.CFG_XOR, V61.CFG_BYTES
LUT_PACK_MAGIC, LUT_PACK_HDR_BYTES, LUT_PACK_PAYLOAD_BYTES = (
    V61.LUT_PACK_MAGIC, V61.LUT_PACK_HDR_BYTES, V61.LUT_PACK_PAYLOAD_BYTES)
STATE_BYTES = V61.STATE_BYTES
PATH_LUTS = V61.PATH_LUTS

S_TRIG, S_HOLD, S_REPLAY, S_REPLAY_KEY, S_PREV_RAW, S_VIS_HITS, S_HOME_ROW, S_PRESETS = (
    V61.S_TRIG, V61.S_HOLD, V61.S_REPLAY, V61.S_REPLAY_KEY, V61.S_PREV_RAW,
    V61.S_VIS_HITS, V61.S_HOME_ROW, V61.S_PRESETS)
S_PRE_RET_B, S_TEST_STEP_B, S_TEST_TAKEN_B, S_EXT_LUTS_B = (
    V61.S_PRE_RET_B, V61.S_TEST_STEP_B, V61.S_TEST_TAKEN_B, V61.S_EXT_LUTS_B)
S_LUT2_FILM_B, S_LUT2_STR_B, S_PICK_TGT_B, S_OVL_GUIDE_B, S_OVL_SAFE_B = (
    V61.S_LUT2_FILM_B, V61.S_LUT2_STR_B, V61.S_PICK_TGT_B, V61.S_OVL_GUIDE_B, V61.S_OVL_SAFE_B)

# ---- v7.0 Section Layout (all within 128 KiB 0x847D0000..0x847EFFFF!) ----
INST_OFF, INST_MAX = 0x0020, 0x03E0
FS_WRITE_OFF, FS_WRITE_MAX = 0x0400, 0x00C0
CFG_READ_OFF, CFG_READ_MAX = 0x04C0, 0x00E0
SYNC_OFF, SYNC_MAX = 0x05A0, 0x0120
HELPER_OFF, HELPER_MAX = 0x06C0, 0x0020
PATHS_OFF, PATHS_MAX = 0x06E0, 0x0040
TRAMP_OFF, TRAMP_MAX = 0x0720, 0x0040
SWAP_OFF, SWAP_MAX = 0x0760, 0x0420
TEXT_OFF, TEXT_MAX = 0x0B80, 0x0160
TOGGLE_OFF, TOGGLE_MAX = 0x0CE0, 0x00C0
DRAW_OFF, DRAW_MAX = 0x0DA0, 0x0E40                               # 3,648 B (draw ~2,880 B)
BG_TASK_OFF, BG_TASK_MAX = 0x1BE0, 0x0150                         # 336 B background auto-save task!
REDRAW_OFF, REDRAW_MAX = 0x1D30, 0x0140                           # 320 B tear-free back->front blit redraw!
ERASE_OFF, ERASE_MAX = 0x1E70, 0x00E0
VID_APPLY_OFF, VID_APPLY_MAX = 0x1F50, 0x0120                     # 288 B safe 29:59-only apply
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = 0x2070, 0x0030
STILL_TRAMP_OFF, STILL_TRAMP_MAX = 0x20A0, 0x0030
LUT_STUB_OFF, LUT_STUB_MAX = 0x20D0, 0x0580                       # 1,408 B for true 3D LUT lut9_compose!
KEY_STUB_OFF, KEY_STUB_MAX = 0x2650, 0x0760                       # 1,888 B key handler
VIS_HOOK_OFF, VIS_HOOK_MAX = 0x2DB0, 0x0050
VIS_REAP_OFF, VIS_REAP_MAX = 0x2E00, 0x0050
LUT_READ_OFF, LUT_READ_MAX = 0x2E50, 0x0120
WIDTH_OFF, WIDTH_MAX = 0x2F70, 0x0100
DATA_OFF, DATA_MAX = 0x3070, 0x1990                               # 6,544 B (includes 1,458 B GRID_TO_HW + strings!)
FONT_OFF, FONT_MAX = 0x4A00, 0x8F80                               # up to 254 glyphs x 144 B -> ends at 0xD980
ID_LUT_OFF = 0xD980
TABLE_BYTES = V2.TABLE_BYTES
FILM_COUNT = V2.FILM_COUNT
FILMS_OFF = ID_LUT_OFF + TABLE_BYTES
PLUGIN_SIZE = FILMS_OFF + FILM_COUNT * TABLE_BYTES                # 124,356 B (< 128 KiB!)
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
    V61.VIEW_W, V61.VIEW_H, V61.PANEL_STRIDE, V61.ERASE_BYTES, V61.FTR_TXT_Y)


def build_grid_to_hw_table() -> list[int]:
    """Exact inverse of lut3d_pack: maps logical (iy*81 + icb*9 + icr) -> hardware packed index 0..728."""
    grp_order = (0, 4, 1, 2, 5, 6, 3, 7)
    grid_to_hw = [-1] * 729
    n = 0
    for d in range(8):
        pb = d & 1
        pc = (d >> 1) & 1
        pa = (d >> 2) & 1
        for want in grp_order:
            for i in range(pa, 9, 2):          # Y
                for k in range(pc, 9, 2):      # Cb
                    for j in range(pb, 9, 2):  # Cr
                        m = ((i == 8) << 2) | ((j == 8) << 1) | (k == 8)
                        if m != want:
                            continue
                        grid_to_hw[(i * 9 + k) * 9 + j] = n
                        n += 1
    assert n == 729 and all(0 <= x < 729 for x in grid_to_hw)
    return grid_to_hw


def build_v70_strings_and_font() -> tuple[bytes, bytes, bytes, dict[str, int], int]:
    """v7.0 Chinese strings: automatic background save status + true 3D LUT compose help + GRID_TO_HW table."""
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
        "f0": "胶片开关", "f1": "主胶片", "f2": "主强度", "f3": "叠加 LUT", "f4": "叠加强度", "f5": "保存预设",
        "v0": "4K 码率", "v1": "无限录制时长", "v2": "Open Gate 4:3", "v3": "隐藏画质", "v4": "同步扫描", "v5": "保存预设",
        "o0": "画幅参考线", "o1": "安全框", "o2": "录制红框", "o3": "夜间红屏", "o4": "< 返回主菜单",
        "e0": "M档曝光补偿", "e1": "最低快门限制", "e2": "ISO 上下限", "e3": "对焦点放大", "e4": "< 返回主菜单",
        "t0": "呼出快捷键", "t1": "一键色卡测试", "t2": "恢复原厂默认", "t3": "快门次数", "t4": "关于本机", "t5": "< 返回主菜单",
        "tr0": "长按 MENU", "tr1": "长按 DISP.", "tr2": "长按 AF/AE",
        # Top-bar automatic save status (no Playback needed!)
        "top_off": "胶片关", "top_sep": "|",
        "top_dirty": "自动保存中", "top_saved": "已自动保存",
        "hlp_hdr": "功能说明",
        "st_on": "已开启", "st_off": "已关闭", "soon": "待开发",
        "rst_go": "按右/SET重置", "about_v": "G95 V7.0", "chev": ">",
        "g0": "已关闭", "g1": "2.39:1 电影", "g2": "4:5 画幅", "g3": "三分线",
        "sf0": "已关闭", "sf1": "90% 安全框",
        "r0": "安全 100M", "r1": "安全 100M", "r2": "安全 100M", "r3": "安全 100M",
        "lim0": "原厂 29:59", "lim1": "无限制",
        # Contextual Help Lines
        "hh0_0": "一键开启已保存预设", "hh0_1": "胶片与视频设置", "hh0_2": "后台自动存卡不丢",
        "hh1_0": "开启胶片模拟与", "hh1_1": "真 3D 级联叠加", "hh1_2": "取景与视频同生效",
        "hh2_0": "安全 100M 防卡死", "hh2_1": "支持解 29:59 时限", "hh2_2": "高码率待开发",
        "hh3_0": "取景实时显示", "hh3_1": "电影画幅参考线", "hh3_2": "与 90% 安全框",
        "hh4_0": "曝光与对焦功能", "hh4_1": "待开发", "hh4_2": "后续开启",
        "hh5_0": "切换呼出快捷键", "hh5_1": "一键色卡测试", "hh5_2": "与恢复原厂默认",
        # Page 1: Film & Color
        "hf0_0": "开关: 实时生效", "hf0_1": "取景与 4K 视频", "hf0_2": "关闭回原厂色彩",
        "hf1_0": "选择主胶片与卡上", "hf1_1": "G95LUTS.BIN", "hf1_2": "24 款自定义 LUT",
        "hf2_0": "调节主胶片强度", "hf2_1": "100% 全部效果", "hf2_2": "50%-70% 柔和",
        "hf3_0": "真 3D 级联叠加", "hf3_1": "主胶片后再套 2 层", "hf3_2": "不冲淡主胶片色彩",
        "hf4_0": "调节叠加 LUT 强度", "hf4_1": "0% 关闭叠加", "hf4_2": "与主强度独立控制",
        "hf5_0": "保存当前胶片叠加", "hf5_1": "与视频预设", "hf5_2": "后台自动存卡",
        # Page 2: Video
        "hv0_0": "原厂安全 100M", "hv0_1": "超 96M 卡录制", "hv0_2": "高码率待开发",
        "hv1_0": "解 29:59 时限", "hv1_1": "开启后录制时长", "hv1_2": "无自动限制",
        "hv2_0": "4:3 无裁切视频", "hv2_1": "待开发", "hv2_2": "后续开启",
        "hv3_0": "隐藏高画质模式", "hv3_1": "待开发", "hv3_2": "后续开启",
        "hv4_0": "同步扫描快门调节", "hv4_1": "待开发", "hv4_2": "后续开启",
        "hv5_0": "保存当前视频与", "hv5_1": "胶片叠加预设", "hv5_2": "后台自动存卡",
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
        "ht2_0": "重置胶片/叠加与", "ht2_1": "录制时限/快捷键", "ht2_2": "恢复原厂默认",
        "ht3_0": "显示快门次数", "ht3_1": "待开发", "ht3_2": "后续开启",
        "ht4_0": "G95 NOVA V7.0", "ht4_1": "后台自动存卡", "ht4_2": "真 3D LUT 叠加",
        "ht5_0": "返回 G95 NOVA 主页", "ht5_1": "按左键返回", "ht5_2": "按快门回取景",
        # Page 6 & 7
        "hp6_0": "上下实时切换胶片", "hp6_1": "右/SET 快速切 6 页", "hp6_2": "左返回  快门回取景",
        "hp7l_0": "选择已保存预设", "hp7l_1": "右/SET 一键开启", "hp7l_2": "胶片/叠加与视频",
        "hp7s_0": "选择保存预设", "hp7s_1": "右/SET 保存", "hp7s_2": "后台自动存卡",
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

    sym["film_flags"] = DATA_VA + len(buf)
    for _, _, fl in ZH.FILMS_ZH:
        buf.append(fl)
    while len(buf) & 3:
        buf.append(0)

    # ---- True 3D LUT Composition Lookup Tables ----
    # 1. LAST_CELL_F[8]: exact Q8 fraction (0..256) for v = 56..63 across last lattice cell (width 7)
    sym["last_cell_f"] = DATA_VA + len(buf)
    for dv in range(8):
        buf.extend(struct.pack("<H", (dv * 256 + 3) // 7))
    # 2. GRID_TO_HW[729]: u16 mapping logical (iy*81 + icb*9 + icr) -> hardware packed slot 0..728
    sym["grid_to_hw"] = DATA_VA + len(buf)
    for hw_idx in build_grid_to_hw_table():
        buf.extend(struct.pack("<H", hw_idx))
    while len(buf) & 3:
        buf.append(0)

    assert len(buf) <= DATA_MAX, (len(buf), DATA_MAX)
    return widths, font_bytes, bytes(buf), sym, len(chars)


def build_installer_v70(new_key: int, new_fb: int, new_live: int, new_still: int, new_vis: int) -> bytes:
    """v7.0 Installer: exact V61 G95CFG.BIN format + SYNC_VA + idempotent BG Auto-Save task spawn."""
    src = [
        "push {r4-r11, lr}", "sub sp, #0x20",
        *S.mm("r5", STATE_VA),
        "ldr r0, [r5, #%d]" % V2.S_MAGIC, *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "beq warm",
        # Cold boot: zero state, set defaults, load external G95LUTS.BIN + G95CFG.BIN
        "mov r0, r5", "movs r1, #0", *S.mm("r2", STATE_BYTES),
        "zlp:", "str r1, [r0], #4", "subs r2, #4", "bne zlp",
        *S.mm("r0", STATE_MAGIC), "str r0, [r5, #%d]" % V2.S_MAGIC,
        "movs r0, #10", "str r0, [r5, #%d]" % V2.S_STRENGTH,
        "movs r0, #1", "str r0, [r5, #%d]" % V2.S_LUT_VER,
        "movs r0, #0", "str r0, [r5, #%d]" % S_TRIG, "str r0, [r5, #%d]" % V2.S_VID_RATE,
        "strb r0, [r5, #%d]" % S_LUT2_FILM_B, "strb r0, [r5, #%d]" % S_LUT2_STR_B,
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
        "movs r1, #0", "str r1, [r5, #%d]" % V2.S_VID_RATE,
        "ubfx r1, r2, #16, #8", "and r1, r1, #1", "str r1, [r5, #%d]" % V2.S_VID_UNLIM,
        "ubfx r1, r2, #24, #8", "cmp r1, #3", "bhs cf5", "str r1, [r5, #%d]" % S_TRIG,
        "cf5:",
        "ldr r1, [r4, #16]", "cmp r1, #4", "bne st_ap",
        "add r6, r4, #20", "add r7, r5, #%d" % S_PRESETS, "movs r0, #12",
        "ld_pr:", "ldr r1, [r6], #4", "str r1, [r7], #4", "subs r0, #1", "bne ld_pr",
        "st_ap:",
        f"bl #{VID_APPLY_VA:#x}", "b st_go",
        # Warm boot: flush cfg if somehow still dirty
        "warm:",
        "ldr r0, [r5, #%d]" % V2.S_FLAGS, "tst r0, #8", "beq st_go",
        "bic r0, r0, #8", "str r0, [r5, #%d]" % V2.S_FLAGS,
        "ldr r0, [r5, #%d]" % V2.S_LUT_ON,
        "ldr r1, [r5, #%d]" % V2.S_FILM, "orr r0, r0, r1, lsl #8",
        "ldr r1, [r5, #%d]" % V2.S_STRENGTH, "orr r0, r0, r1, lsl #16",
        "ldrb r1, [r5, #%d]" % S_LUT2_FILM_B, "orr r0, r0, r1, lsl #24",
        "ldrb r2, [r5, #%d]" % S_LUT2_STR_B,
        "ldr r1, [r5, #%d]" % V2.S_VID_UNLIM, "orr r2, r2, r1, lsl #16",
        "ldr r1, [r5, #%d]" % S_TRIG, "orr r2, r2, r1, lsl #24",
        *S.mm("r4", LOWBUF),
        *S.mm("r1", CFG_MAGIC), "str r1, [r4, #0]",
        "str r0, [r4, #4]", "str r2, [r4, #8]",
        "eor r0, r0, r2", *S.mm("r1", CFG_XOR), "eor r0, r0, r1", "str r0, [r4, #12]",
        "movs r0, #4", "str r0, [r4, #16]",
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
        # Flush caches BEFORE spawning background task so BG_TASK_VA is clean in RAM!
        f"bl #{SYNC_VA:#x}",
        # ---- Spawn Background Auto-Save RTOS Task (idempotent via task_alive check!) ----
        *S.mm("r6", BG_TASK_ID_VA),
        "ldr r0, [r6]",
        "cmp r0, #1", "blt bg_spawn",
        *S.mm("r1", 512), "cmp r0, r1", "bgt bg_spawn",
        "subs r0, #1",
        *S.mm("r1", TASK_PTR_ARR),
        "ldr.w r1, [r1, r0, lsl #2]",
        "cmp r1, #0", "beq bg_spawn",
        "ldr r2, [r1, #0]", *S.mm("r3", THRD_MAGIC), "cmp r2, r3", "bne bg_spawn",
        "ldr.w r2, [r1, #0xd8]", *S.mm("r3", BG_TASK_VA | 1), "cmp r2, r3", "beq bg_ok",
        "bg_spawn:",
        *S.mm("r0", BG_CTSK_VA),
        "movs r1, #2", "str r1, [r0, #0]",                        # TA_ACT (start immediately)
        "movs r1, #0", "str r1, [r0, #4]",                        # exinf = 0
        *S.mm("r1", BG_TASK_VA | 1), "str r1, [r0, #8]",          # Thumb task entry
        "movs r1, #150", "str r1, [r0, #12]",                     # low background priority
        *S.mm("r1", BG_STACK_SIZE), "str r1, [r0, #16]",          # 24 KiB stack
        *S.mm("r1", BG_STACK_VA), "str r1, [r0, #20]",            # verified free postboot1 RAM stack
        *S.mm("r12", ACRE_TSK), "blx r12",
        "str r0, [r6]",                                           # save returned task id
        "bg_ok:",
        *S.mm("r4", LOWBUF), "mov r6, r5", "mov r7, r4", "movs r0, #%d" % (STATE_BYTES // 4),
        "cl:", "ldr r1, [r6], #4", "str r1, [r7], #4", "subs r0, #1", "bne cl",
        "mov r0, r4", "movs r1, #%d" % STATE_BYTES, *S.mm("r2", PATH_LOG_VA),
        f"bl #{FS_WRITE_VA:#x}",
        "add sp, #0x20", "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, INST_VA, "installer_v70"), INST_VA,
        [LUT_READ_VA, CFG_READ_VA, VID_APPLY_VA, FS_WRITE_VA, SYNC_VA, FS_WRITE_VA])


def build_bg_task_v70() -> bytes:
    """Safe Background Auto-Save RTOS Task (priority 150, 24 KiB stack).
    Loops every 250 ms via dly_tsk(250). When cfg_dirty (S_FLAGS & 8) is set:
      1. Waits >= 350 ms (35 key-scans) after last keypress (debounce).
      2. Verifies SD card A: is mounted & healthy (*(u8*)0x0614EDC4 == 2).
      3. Packs exact 68 B A:\\G95CFG.BIN into LOWBUF and calls FS_WRITE_VA(LOWBUF, 68, PATH_CFG_VA).
      4. Clears S_FLAGS & 8, increments BG_SAVES_VA & S_CFG_SAVED, and if menu is open refreshes top bar to '已自动保存'!
    When cfg_dirty == 0 (all normal shooting & video recording), performs ZERO file I/O.
    """
    src = [
        "push {r4-r7, lr}",
        *S.mm("r5", STATE_VA),
        "bg_loop:",
        "movs r0, #250",
        *S.mm("r12", DLY_TSK), "blx r12",
        "ldr r0, [r5, #%d]" % V2.S_MAGIC, *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "bne bg_loop",
        "ldr r0, [r5, #%d]" % V2.S_FLAGS, "tst r0, #8", "beq bg_loop",
        "ldr r1, [r5, #%d]" % V2.S_SCANS,
        *S.mm("r2", BG_LAST_KEY_VA), "ldr r2, [r2]",
        "subs r1, r1, r2", "cmp r1, #35", "blo bg_loop",
        *S.mm("r1", CARD_MOUNT_STATE), "ldrb r1, [r1]", "cmp r1, #2", "bne bg_loop",
        "bic r0, r0, #8", "str r0, [r5, #%d]" % V2.S_FLAGS,
        # Pack exact V61/V70 68 B G95CFG.BIN into LOWBUF
        "ldr r0, [r5, #%d]" % V2.S_LUT_ON,
        "ldr r1, [r5, #%d]" % V2.S_FILM, "orr r0, r0, r1, lsl #8",
        "ldr r1, [r5, #%d]" % V2.S_STRENGTH, "orr r0, r0, r1, lsl #16",
        "ldrb r1, [r5, #%d]" % S_LUT2_FILM_B, "orr r0, r0, r1, lsl #24",
        "ldrb r2, [r5, #%d]" % S_LUT2_STR_B,
        "ldr r1, [r5, #%d]" % V2.S_VID_UNLIM, "orr r2, r2, r1, lsl #16",
        "ldr r1, [r5, #%d]" % S_TRIG, "orr r2, r2, r1, lsl #24",
        *S.mm("r4", LOWBUF),
        *S.mm("r1", CFG_MAGIC), "str r1, [r4, #0]",
        "str r0, [r4, #4]", "str r2, [r4, #8]",
        "eor r0, r0, r2", *S.mm("r1", CFG_XOR), "eor r0, r0, r1", "str r0, [r4, #12]",
        "movs r0, #4", "str r0, [r4, #16]",
        "add r6, r5, #%d" % S_PRESETS, "add r7, r4, #20", "movs r0, #12",
        "bg_cp:", "ldr r1, [r6], #4", "str r1, [r7], #4", "subs r0, #1", "bne bg_cp",
        "mov r0, r4", "movs r1, #%d" % CFG_BYTES, *S.mm("r2", PATH_CFG_VA),
        f"bl #{FS_WRITE_VA:#x}",
        "ldr r0, [r5, #%d]" % V2.S_CFG_SAVED, "adds r0, #1", "str r0, [r5, #%d]" % V2.S_CFG_SAVED,
        *S.mm("r0", BG_SAVES_VA), "ldr r1, [r0]", "adds r1, #1", "str r1, [r0]",
        "ldr r0, [r5, #%d]" % V2.S_FLAGS, "tst r0, #1", "beq bg_loop",
        "movs r0, #0", f"bl #{REDRAW_VA:#x}",
        "b bg_loop",
    ]
    return S.fix_external_bls(S.assemble(src, BG_TASK_VA, "bg_task_v70"), BG_TASK_VA, [FS_WRITE_VA, REDRAW_VA])


def build_redraw_v70() -> bytes:
    """Tear-Free Double-Buffered Redraw:
    1. Draws the entire frame into the HIDDEN offscreen back buffer (buf_back = (idx==0) ? bufA : bufB).
    2. Fast 32-byte burst copy (ldmia/stmia, 108 x 32 B = 3456 B/row x 480 rows) directly from buf_back -> buf_front!
       Live front buffer is NEVER wiped to black mid-frame -> zero occasional flicker!
    3. Cleans D-cache for both front and back buffers.
    """
    src = [
        "push {r0-r11, lr}",
        "mov r4, r0",                                             # r4 = full_bg flag (0 or 1)
        *V2._val_surf("rd7_done"),                                # r7=S, r9=stride, r10=bufA, r11=bufB
        *S.mm("r6", STATE_VA),
        *S.mm("r0", V2.S_S), "str r7, [r6, r0]",
        *S.mm("r0", V2.S_BUFB), "str r11, [r6, r0]",
        # Choose hidden back buffer (r5) and live front buffer (r8) using [S + 0x0e]
        "ldrh r0, [r7, #0x0e]", "cmp r0, #0", "bne rd7_i1",
        "mov r5, r10", "mov r8, r11", "b rd7_draw",               # idx==0: back=bufA, front=bufB
        "rd7_i1:",
        "mov r5, r11", "mov r8, r10",                             # idx==1: back=bufB, front=bufA
        "rd7_draw:",
        # Always draw complete UI into hidden back buffer (r2=1 so back buffer is 100% self-contained!)
        "mov r0, r5", "mov r1, r9", "movs r2, #1",
        f"bl #{DRAW_VA:#x}",
        # Fast 32-byte burst copy: buf_back (r5) -> buf_front (r8), 480 rows x 108 bursts (3456 B/row)
        "push {r5, r8, r9}",
        "mov r0, r5", "mov r1, r8",                               # r0=src_row, r1=dst_row
        *S.mm("r2", VIEW_H),                                      # 480 rows
        "sub.w r3, r9, #%d" % (VIEW_W * 4),                       # stride - 3456 (row advance)
        "blt_row:",
        "push {r2, r3}",
        "movs r12, #%d" % (VIEW_W * 4 // 32),                     # 108 bursts of 32 bytes = 3456 B
        "blt_col:",
        "ldmia r0!, {r4-r11}",
        "stmia r1!, {r4-r11}",
        "subs r12, #1", "bne blt_col",
        "pop {r2, r3}",
        "add r0, r0, r3",
        "add r1, r1, r3",
        "subs r2, #1", "bne blt_row",
        "pop {r5, r8, r9}",
        # Clean D-cache for front buffer first, then back buffer
        "mov r0, r8", *S.mm("r1", ERASE_BYTES), *S.mm("r12", DCACHE_CLEAN), "blx r12",
        "mov r0, r5", *S.mm("r1", ERASE_BYTES), *S.mm("r12", DCACHE_CLEAN), "blx r12",
        "rd7_done:", "pop {r0-r11, pc}",
    ]
    return S.fix_external_bls(S.assemble(src, REDRAW_VA, "redraw_v70"), REDRAW_VA, [DRAW_VA])


def build_lut_stub_v70(sym: dict[str, int]) -> bytes:
    """v7.0 Shared live/still LUT stub:
    - Pass 1: Blend Identity -> Film1 by S_STRENGTH (1..10) into WORK_LUT_VA.
    - Pass 2 (when S_LUT2_STR_B > 0):
        a) Blend Identity -> Film2 by S_LUT2_STR_B (1..10) into LUT2_TMP_VA.
        b) True 3D LUT Composition (exact G85 NOVA lutc.c lut9_compose trilinear math!):
           For each of the 729 nodes in WORK_LUT_VA, trilinearly sample LUT2_TMP_VA at (Y1, Cb1, Cr1)
           using GRID_TO_HW[729] and LAST_CELL_F[8], and write composed (Y, Cr, Cb) back to WORK_LUT_VA!
    - Retains race-free 25-Shot ColorChecker Auto-Step + stock capture/restore.
    """
    def blend_loop(lbl: str, src_reg: str, dst_va: int) -> list[str]:
        return [
            *S.mm("r9", dst_va),
            *S.mm("r11", ID_LUT_VA),
            "movs r12, #10", "sub r12, r12, r10",
            "movw r3, #729",
            f"{lbl}:",
            "ldr r0, [r11], #4", f"ldr r1, [{src_reg}], #4",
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
            "subs r3, #1", f"bne {lbl}",
        ]

    # Stack frame during Pass 2 trilinear compose (32 bytes on stack):
    #   [sp + 0]:  base_idx = ky*81 + kb*9 + kr
    #   [sp + 4]:  fy (0..256)
    #   [sp + 8]:  fb (0..256)
    #   [sp + 12]: fr (0..256)
    #   [sp + 16]: acc_y
    #   [sp + 20]: acc_cr
    #   [sp + 24]: acc_cb
    #   [sp + 28]: loop counter i (729 down to 1)
    def axis_kf(val_reg: str, k_reg: str, f_reg: str, lbl: str) -> list[str]:
        return [
            f"cmp {val_reg}, #56", f"bhs {lbl}_hi",
            f"lsrs {k_reg}, {val_reg}, #3",
            f"and {f_reg}, {val_reg}, #7", f"lsls {f_reg}, {f_reg}, #5",
            f"b {lbl}_ok",
            f"{lbl}_hi:",
            f"movs {k_reg}, #7",
            f"subs {f_reg}, {val_reg}, #56",
            *S.mm("r14", sym["last_cell_f"]),
            f"ldrh.w {f_reg}, [r14, {f_reg}, lsl #1]",
            f"{lbl}_ok:",
        ]

    src = [
        "push {r0-r11, lr}", "mov r4, r0", *S.mm("r5", STATE_VA),
        "ldr r0, [r5, #%d]" % V2.S_MAGIC, *S.mm("r2", STATE_MAGIC), "cmp r0, r2", "bne l_done",
        # ---- Race-free 25-Shot ColorChecker Auto-Step ----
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
        # ---- Pass 1: WORK_LUT_VA = lerp(ID_LUT_VA, Film1, S_STRENGTH) ----
        "ldr r0, [r5, #%d]" % V2.S_FILM, "movw r1, #%d" % TABLE_BYTES, "mul r0, r1",
        *S.mm("r8", FILMS_VA), "add r8, r8, r0",
        "ldr r10, [r5, #%d]" % V2.S_STRENGTH,
        *blend_loop("bl1_lp", "r8", WORK_LUT_VA),
        # ---- Pass 2 (True 3D LUT Composition): if S_LUT2_STR_B > 0 ----
        "ldrb r10, [r5, #%d]" % S_LUT2_STR_B, "cmp r10, #0", "beq wk_ok",
        "ldrb r0, [r5, #%d]" % S_LUT2_FILM_B, "movw r1, #%d" % TABLE_BYTES, "mul r0, r1",
        *S.mm("r8", FILMS_VA), "add r8, r8, r0",
        *blend_loop("bl2_lp", "r8", LUT2_TMP_VA),
        # Trilinearly compose WORK_LUT_VA[i] = sample(LUT2_TMP_VA, WORK_LUT_VA[i])
        "push {r4-r7}",
        "sub sp, #32",
        *S.mm("r9", WORK_LUT_VA),
        *S.mm("r10", LUT2_TMP_VA),
        *S.mm("r11", sym["grid_to_hw"]),
        "movw r0, #729", "str r0, [sp, #28]",
        "c3d_node:",
        "ldr r3, [r9]",                                           # r3 = WORK_LUT_VA[i]
        # Extract y, cb, cr -> (ky, fy), (kb, fb), (kr, fr)
        "and r0, r3, #0x3f",
        *axis_kf("r0", "r1", "r2", "ay"),
        "str r2, [sp, #4]",                                       # fy
        "movs r2, #81", "mul r1, r1, r2", "mov r4, r1",           # r4 = ky * 81
        "ubfx r0, r3, #22, #6",
        *axis_kf("r0", "r1", "r2", "ab"),
        "str r2, [sp, #8]",                                       # fb
        "movs r2, #9", "mla r4, r1, r2, r4",                      # r4 = ky*81 + kb*9
        "ubfx r0, r3, #16, #6",
        *axis_kf("r0", "r1", "r2", "ar"),
        "str r2, [sp, #12]",                                      # fr
        "add r4, r4, r1", "str r4, [sp, #0]",                     # base_idx = ky*81 + kb*9 + kr
        "movs r0, #0", "str r0, [sp, #16]", "str r0, [sp, #20]", "str r0, [sp, #24]",
        # Loop over 8 cube corners c = 0..7 (bit2=a(Y), bit1=b(Cb), bit0=d(Cr))
        "movs r8, #0",
        "c3d_corner:",
        "ldr r4, [sp, #0]",                                       # r4 = idx
        # wy
        "ldr r1, [sp, #4]", "tst r8, #4", "bne c_wy1",
        "rsb r1, r1, #256", "b c_wy_ok",
        "c_wy1:", "adds r4, #81",
        "c_wy_ok:",
        # wb
        "ldr r2, [sp, #8]", "tst r8, #2", "bne c_wb1",
        "rsb r2, r2, #256", "b c_wb_ok",
        "c_wb1:", "adds r4, #9",
        "c_wb_ok:",
        "mul r1, r1, r2",                                         # r1 = wy * wb
        # wr
        "ldr r2, [sp, #12]", "tst r8, #1", "bne c_wr1",
        "rsb r2, r2, #256", "b c_wr_ok",
        "c_wr1:", "adds r4, #1",
        "c_wr_ok:",
        "mul r1, r1, r2",                                         # r1 = w = wy * wb * wr (0..2^24)
        "cmp r1, #0", "beq c3d_next_c",
        # Lookup hardware index via GRID_TO_HW[idx] and load corner word from LUT2_TMP_VA
        "ldrh.w r4, [r11, r4, lsl #1]",
        "ldr.w r0, [r10, r4, lsl #2]",
        # Accumulate Y, Cr, Cb
        "and r2, r0, #0x3f", "ldr r3, [sp, #16]", "mla r3, r2, r1, r3", "str r3, [sp, #16]",
        "ubfx r2, r0, #16, #6", "ldr r3, [sp, #20]", "mla r3, r2, r1, r3", "str r3, [sp, #20]",
        "ubfx r2, r0, #22, #6", "ldr r3, [sp, #24]", "mla r3, r2, r1, r3", "str r3, [sp, #24]",
        "c3d_next_c:",
        "adds r8, #1", "cmp r8, #8", "blo c3d_corner",
        # Round (acc + 0x800000) >> 24, clamp 0..63, pack into WORK_LUT_VA[i]
        *S.mm("r12", 0x800000),
        "ldr r0, [sp, #16]", "add r0, r0, r12", "lsrs r0, r0, #24",
        "cmp r0, #63", "ble c_yc", "movs r0, #63",
        "c_yc:",
        "ldr r1, [sp, #20]", "add r1, r1, r12", "lsrs r1, r1, #24",
        "cmp r1, #63", "ble c_rc", "movs r1, #63",
        "c_rc:", "orr.w r0, r0, r1, lsl #16",
        "ldr r1, [sp, #24]", "add r1, r1, r12", "lsrs r1, r1, #24",
        "cmp r1, #63", "ble c_bc", "movs r1, #63",
        "c_bc:", "orr.w r0, r0, r1, lsl #22",
        "str r0, [r9], #4",
        "ldr r0, [sp, #28]", "subs r0, #1", "str r0, [sp, #28]", "bne c3d_node",
        "add sp, #32",
        "pop {r4-r7}",
        "wk_ok:",
        "ldr r1, [r5, #%d]" % V2.S_FILM, *S.mm("r2", sym["film_flags"]), "ldrb r0, [r2, r1]",
        "ldrb r2, [r5, #%d]" % S_LUT2_STR_B, "cmp r2, #0", "beq flok",
        "movs r0, #7",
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
    return S.assemble(src, LUT_STUB_VA, "lut_stub_v70")


def build_key_stub_v70() -> bytes:
    """v7.0 Key Handler: identical to v6.1 + records BG_LAST_KEY_VA = S_SCANS on every keypress for 350 ms auto-save debounce."""
    # Patch key_stub_v61 cleanly by reusing V61's logic and updating BG_LAST_KEY_VA on every key press (r5 != 0)!
    # Because V61's key_stub already has io_no_ka:, we simply emit the same key_stub with BG_LAST_KEY_VA store right next to S_FLAGS |= 0x40.
    src_lines = []
    # Reuse V61's key stub assembly by constructing directly with v7.0 VAs:
    # Let's check: V61.build_key_stub_v61() uses module globals, so we write our clean wrapper with BG_LAST_KEY_VA update!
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
        # Record last keypress scan timestamp for 350 ms background auto-save debounce!
        "ldr r2, [r3, #%d]" % V2.S_SCANS, *S.mm("r6", BG_LAST_KEY_VA), "str r2, [r6]",
        "io_no_ka:",
        "ldr r1, [r3, #%d]" % V2.S_PAGE,
        "cmp r1, #0", "beq k_home",
        "cmp r1, #1", "beq k_film",
        "cmp r1, #2", "beq k_vid",
        "cmp r1, #3", "beq k_ovl",
        "cmp r1, #5", "beq k_tls",
        "cmp r1, #6", "beq k_pick",
        "cmp r1, #7", "beq k_pre",
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x12", "beq move_5",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "cmp r2, #4", "beq go_home", "b do_mt",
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
        "str r2, [r3, #%d]" % V2.S_PAGE,
        "movs r2, #0", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "ent_pre:",
        "movs r2, #0", "strb r2, [r3, #%d]" % S_PRE_RET_B,
        "movs r2, #7", "str r2, [r3, #%d]" % V2.S_PAGE,
        "movs r2, #0", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "k_pre:",
        "tst r5, #0xc", "bne move_6",
        "tst r5, #0x1", "beq kp_act",
        "ldrb r2, [r3, #%d]" % S_PRE_RET_B, "cmp r2, #0", "beq go_home",
        "str r2, [r3, #%d]" % V2.S_PAGE, "movs r2, #5", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "kp_act:",
        "tst r5, #0x12", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "lsls r2, r2, #3", "adds r2, #%d" % S_PRESETS, "add r6, r3, r2",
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
        "orr r0, r0, #0x01000000",
        "str r0, [r6, #4]",
        "ldr r1, [r3, #%d]" % V2.S_FLAGS, "orr r1, r1, #8", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "ldrb r2, [r3, #%d]" % S_PRE_RET_B, "str r2, [r3, #%d]" % V2.S_PAGE,
        "movs r2, #5", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "k_film:",
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x12", "beq move_6",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #0", "beq kf_tog", "cmp r2, #1", "beq kf_p1",
        "cmp r2, #2", "beq kf_str", "cmp r2, #3", "beq kf_p2", "cmp r2, #5", "beq kf_sav",
        "ldrb r2, [r3, #%d]" % S_LUT2_STR_B, "adds r2, #1", "cmp r2, #11", "blo kf2s", "movs r2, #0",
        "kf2s:", "strb r2, [r3, #%d]" % S_LUT2_STR_B, "b dirty_lut",
        "kf_sav:",
        "movs r2, #1", "strb r2, [r3, #%d]" % S_PRE_RET_B,
        "movs r2, #7", "str r2, [r3, #%d]" % V2.S_PAGE, "movs r2, #0", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "kf_tog:",
        "ldr r2, [r3, #%d]" % V2.S_LUT_ON, "eor r2, r2, #1", "str r2, [r3, #%d]" % V2.S_LUT_ON, "b dirty_lut",
        "kf_p1:",
        "movs r2, #0", "strb r2, [r3, #%d]" % S_PICK_TGT_B,
        "movs r2, #6", "str r2, [r3, #%d]" % V2.S_PAGE,
        "ldr r2, [r3, #%d]" % V2.S_FILM, "b kf_pgo",
        "kf_p2:",
        "movs r2, #1", "strb r2, [r3, #%d]" % S_PICK_TGT_B,
        "movs r2, #6", "str r2, [r3, #%d]" % V2.S_PAGE,
        "ldrb r2, [r3, #%d]" % S_LUT2_FILM_B,
        "kf_pgo:",
        "cmp r2, #18", "bls psc", "movs r2, #18",
        "psc:", "str r2, [r3, #%d]" % V2.S_SCROLL, "b do_rd",
        "kf_str:",
        "ldr r2, [r3, #%d]" % V2.S_STRENGTH, "adds r2, #1", "cmp r2, #11", "blo kfs", "movs r2, #1",
        "kfs:", "str r2, [r3, #%d]" % V2.S_STRENGTH, "b dirty_lut",
        "k_vid:",
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x12", "beq move_6",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #1", "beq kv_lim", "cmp r2, #5", "beq kv_sav", "b do_mt",
        "kv_sav:",
        "movs r2, #2", "strb r2, [r3, #%d]" % S_PRE_RET_B,
        "movs r2, #7", "str r2, [r3, #%d]" % V2.S_PAGE, "movs r2, #0", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "kv_lim:",
        "ldr r2, [r3, #%d]" % V2.S_VID_UNLIM, "eor r2, r2, #1", "str r2, [r3, #%d]" % V2.S_VID_UNLIM,
        "kv_ap:",
        "ldr r1, [r3, #%d]" % V2.S_FLAGS, "orr r1, r1, #8", "str r1, [r3, #%d]" % V2.S_FLAGS,
        f"bl #{VID_APPLY_VA:#x}", "b do_rd",
        "k_tls:",
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x12", "beq move_6",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #0", "beq kt_trig", "cmp r2, #1", "beq kt_test", "cmp r2, #2", "beq kt_rst",
        "cmp r2, #5", "beq go_home", "b do_mt",
        "kt_trig:",
        "ldr r2, [r3, #%d]" % S_TRIG, "adds r2, #1", "cmp r2, #3", "blo kt_tr_ok", "movs r2, #0",
        "kt_tr_ok:", "str r2, [r3, #%d]" % S_TRIG,
        "ldr r1, [r3, #%d]" % V2.S_FLAGS, "orr r1, r1, #8", "str r1, [r3, #%d]" % V2.S_FLAGS, "b do_rd",
        "kt_test:",
        "ldrb r2, [r3, #%d]" % S_TEST_STEP_B, "cmp r2, #0", "bne kt_toff",
        "movs r2, #1", "strb r2, [r3, #%d]" % S_TEST_STEP_B,
        "movs r2, #0", "strb r2, [r3, #%d]" % S_TEST_TAKEN_B,
        "strb r2, [r3, #%d]" % S_LUT2_STR_B,
        "str r2, [r3, #%d]" % V2.S_LUT_ON, "str r2, [r3, #%d]" % V2.S_FILM,
        "movs r2, #10", "str r2, [r3, #%d]" % V2.S_STRENGTH,
        "ldr r2, [r3, #%d]" % V2.S_LUT_VER, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_LUT_VER,
        "b do_close",
        "kt_toff:",
        "movs r2, #0", "strb r2, [r3, #%d]" % S_TEST_STEP_B, "strb r2, [r3, #%d]" % S_TEST_TAKEN_B,
        "b do_rd",
        "kt_rst:",
        "movs r2, #0", "str r2, [r3, #%d]" % V2.S_LUT_ON, "str r2, [r3, #%d]" % V2.S_FILM,
        "strb r2, [r3, #%d]" % S_LUT2_FILM_B, "strb r2, [r3, #%d]" % S_LUT2_STR_B,
        "strb r2, [r3, #%d]" % S_OVL_GUIDE_B, "strb r2, [r3, #%d]" % S_OVL_SAFE_B,
        "str r2, [r3, #%d]" % V2.S_VID_RATE, "str r2, [r3, #%d]" % V2.S_VID_UNLIM,
        "str r2, [r3, #%d]" % S_TRIG, "strb r2, [r3, #%d]" % S_TEST_STEP_B,
        "movs r2, #10", "str r2, [r3, #%d]" % V2.S_STRENGTH,
        f"bl #{VID_APPLY_VA:#x}", "b dirty_lut",
        "move_6:",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "tst r5, #0x4", "beq m6_dn", "subs r2, #1", "bge m6_st", "movs r2, #5", "b m6_st",
        "m6_dn:", "tst r5, #0x8", "beq do_mt", "adds r2, #1", "cmp r2, #6", "blo m6_st", "movs r2, #0",
        "m6_st:", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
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
        "movs r1, #5", "strb r1, [r3, #%d]" % S_LUT2_STR_B,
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
        S.assemble(src, KEY_STUB_VA, "key_stub_v70"), KEY_STUB_VA,
        [KEY_TARGET, ERASE_VA, ERASE_VA, VIS_REAP_VA, VIS_REAP_VA, REDRAW_VA,
         VID_APPLY_VA, VID_APPLY_VA, VID_APPLY_VA, REDRAW_VA, ERASE_VA, VIS_REAP_VA])


def _sync_vas() -> None:
    """Rule 15.1 SSOT: sync ALL layout/state VAs across EVERY imported module."""
    V61._sync_vas()
    for name in ("INST_VA", "FS_WRITE_VA", "CFG_READ_VA", "SYNC_VA", "HELPER_VA",
                 "PATH_LOG_VA", "PATH_CFG_VA", "PATH_LUTS_VA", "TRAMP_VA", "SWAP_VA", "TEXT_VA",
                 "TOGGLE_VA", "DRAW_VA", "REDRAW_VA", "ERASE_VA", "VID_APPLY_VA",
                 "LIVE_TRAMP_VA", "STILL_TRAMP_VA", "LUT_STUB_VA", "KEY_STUB_VA",
                 "VIS_HOOK_VA", "VIS_REAP_VA", "LUT_READ_VA", "WIDTH_VA", "DATA_VA", "FONT_VA",
                 "ID_LUT_VA", "FILMS_VA", "WORK_LUT_VA", "STOCK_BUF_VA", "PLUGIN_SIZE",
                 "STATE_MAGIC", "STATE_BYTES", "CFG_MAGIC", "SW30_MASK", "DATA_MAX", "FONT_MAX"):
        for mod in (V2, V3, V31, V34, V35, V40, V41, V42, V43, V44, V50, V60, V61):
            if hasattr(mod, name):
                setattr(mod, name, globals()[name])


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    _sync_vas()
    assert V3.WIDTH_VA == WIDTH_VA and V3.FONT_VA == FONT_VA
    assert PLUGIN_LOAD + PLUGIN_SIZE <= 0x847F0000
    assert BG_STACK_VA + BG_STACK_SIZE <= WORK_LUT_VA
    assert WORK_LUT_VA + TABLE_BYTES <= LUT2_TMP_VA
    assert LUT2_TMP_VA + TABLE_BYTES <= STOCK_BUF_VA
    assert STOCK_BUF_VA + 2 * SECTION_BYTES <= 0x847D0000
    assert STATE_VA + STATE_BYTES <= GUARD_VA

    new_key = struct.unpack("<I", S.assemble([f"bl #{KEY_STUB_VA:#x}"], KEY_SITE, "k"))[0]
    new_fb = struct.unpack("<I", S.assemble([f"b.w #{TRAMP_VA:#x}"], FUNNEL_SITE, "f"))[0]
    new_live = struct.unpack("<I", S.assemble([f"bl #{LIVE_TRAMP_VA:#x}"], LIVE_HOOK, "l"))[0]
    new_still = struct.unpack("<I", S.assemble([f"b.w #{STILL_TRAMP_VA:#x}"], STILL_HOOK, "s"))[0]
    new_vis = struct.unpack("<I", S.assemble([f"bl #{VIS_HOOK_VA:#x}"], VIS_SITE, "v"))[0]

    widths, font_bytes, data_sec, sym, n_glyphs = build_v70_strings_and_font()
    parts = [
        ("installer", build_installer_v70(new_key, new_fb, new_live, new_still, new_vis), INST_OFF, INST_MAX),
        ("fs_write", V2.build_fs_write(), FS_WRITE_OFF, FS_WRITE_MAX),
        ("cfg_read", V41.build_cfg_read_v41(), CFG_READ_OFF, CFG_READ_MAX),
        ("sync_v40", V40.build_sync_v40(), SYNC_OFF, SYNC_MAX),
        ("helper", V2.build_helper(), HELPER_OFF, HELPER_MAX),
        ("tramp", V2.build_tramp(), TRAMP_OFF, TRAMP_MAX),
        ("swap_v60", V60.build_swap_v60(), SWAP_OFF, SWAP_MAX),
        ("text_aa", V3.build_text_aa(), TEXT_OFF, TEXT_MAX),
        ("toggle", V31.build_toggle_pill_30(), TOGGLE_OFF, TOGGLE_MAX),
        ("draw_v70", V61.build_draw_v61(sym), DRAW_OFF, DRAW_MAX),
        ("bg_task_v70", build_bg_task_v70(), BG_TASK_OFF, BG_TASK_MAX),
        ("redraw_v70", build_redraw_v70(), REDRAW_OFF, REDRAW_MAX),
        ("erase", V31.build_erase_v31(), ERASE_OFF, ERASE_MAX),
        ("vid_apply", V61.build_vid_apply_v61(), VID_APPLY_OFF, VID_APPLY_MAX),
        ("live_tramp", V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt70"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st70"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub", build_lut_stub_v70(sym), LUT_STUB_OFF, LUT_STUB_MAX),
        ("key_stub", build_key_stub_v70(), KEY_STUB_OFF, KEY_STUB_MAX),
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
        "acre_tsk": hex(ACRE_TSK), "dly_tsk": hex(DLY_TSK),
        "task_ptr_arr": hex(TASK_PTR_ARR), "card_mount_state": hex(CARD_MOUNT_STATE),
        "bg_task_va": hex(BG_TASK_VA), "bg_stack_va": hex(BG_STACK_VA), "bg_stack_size": BG_STACK_SIZE,
        "work_lut_va": hex(WORK_LUT_VA), "lut2_tmp_va": hex(LUT2_TMP_VA), "stock_buf_va": hex(STOCK_BUF_VA),
        "grid_to_hw_va": hex(sym["grid_to_hw"]), "last_cell_f_va": hex(sym["last_cell_f"]),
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
    print(f"BUILT NOVA v7.0 ZH (BG Auto-Save + True 3D LUT Compose + Tear-Free Double-Buffer): {OUT} ({PLUGIN_SIZE} B) glyphs={n_glyphs} sha256={sha}")


if __name__ == "__main__":
    main()
