#!/usr/bin/env python3
"""G95 NOVA v9.4 — True MP4 Rec Tally (0x05ECAD00 != 0) + Recording-Safe Auto-Save + Polished Right-Hand Help Texts.

Built directly on hardware-verified locked milestone v9.3 (a9bc5534...):
  1. True G95 MP4 Recording Active Flag (REC_STATE_VA = 0x05ECAD00):
     - Firmware-proven in 03_program.bin:
         * 0x04308858 (rec_start): increments [0x05ECACEC + 0x14] (0x05ECAD00) 0 -> 1.
         * 0x0430C6D2 (rec_stop):  decrements [0x05ECACEC + 0x14] (0x05ECAD00) 1 -> 0.
         * 0x04309300 (78 callers across G95): return *(u32*)0x05ECAD00 != 0.
     - Wired into swap_v94 (4px bright red Rec Tally border when [0x05ECAD00] != 0),
       bg_task_v94 (never flush SD card while recording), and vid_apply_v94 (never patch video tables while recording).
  2. Complete Polish of All Menu & Submenu Right-Hand Descriptions:
     - Every page (Home, Film/Color, Video, Overlays, Exposure/AF, Tools/System) now has clear, accurate,
       user-friendly Chinese explanations matching actual hardware-verified behavior.
  3. Preserves 100% of locked v9.3 hardware-verified features (4-stage clean Open Gate 4:3 3328x2496,
     DCI C4K 4096x2160, 29:59 unlimited, zero-flicker + 3-point alpha menu auto-hide, half-shutter close,
     Night Red Screen, Shutter/Power Count, Auto-ISO, Dual-LUT, 6->12 Presets, Lock-free Auto-Save).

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

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v9_4_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
PLUGIN_LOAD = V93.PLUGIN_LOAD
HOLD_SCANS, SW30_MASK, MUTE_MASK = V93.HOLD_SCANS, V93.SW30_MASK, V93.MUTE_MASK

# Verified G95 True MP4 Recording Active Counter (03_program.bin: 0x04308858++, 0x0430C6D2--, 0x04309300 != 0)
REC_STATE_VA = 0x05ECAD00

DCACHE_CLEAN_INV = V93.DCACHE_CLEAN_INV
CAP_ASP_SITE, CAP_ASP_ORIG, CAP_ASP_OG43 = V93.CAP_ASP_SITE, V93.CAP_ASP_ORIG, V93.CAP_ASP_OG43
CAP_WIN_SITE, CAP_WIN_STOCK, CAP_WIN_OG43, CAP_WIN_C4K = (
    V93.CAP_WIN_SITE, V93.CAP_WIN_STOCK, V93.CAP_WIN_OG43, V93.CAP_WIN_C4K)
ENC_RES_SITE, ENC_RES_STOCK, ENC_RES_OG43, ENC_RES_C4K = (
    V93.ENC_RES_SITE, V93.ENC_RES_STOCK, V93.ENC_RES_OG43, V93.ENC_RES_C4K)

MENU_ON_VA = V93.MENU_ON_VA
Q23_ROW_VA, Q23_TAG_U32 = V93.Q23_ROW_VA, V93.Q23_TAG_U32
Q23_CLS_STOCK, Q23_ENG_STOCK = V93.Q23_CLS_STOCK, V93.Q23_ENG_STOCK
Q23_CLS_OG43, Q23_ENG_OG43 = V93.Q23_CLS_OG43, V93.Q23_ENG_OG43
Q23_CLS_C4K, Q23_ENG_C4K = V93.Q23_CLS_C4K, V93.Q23_ENG_C4K
AE_SELF_PTR, COL_REC_RED = V93.AE_SELF_PTR, V93.COL_REC_RED
CAMINFO_NVRAM_VA, SHUTTER_BUF_VA = V93.CAMINFO_NVRAM_VA, V93.SHUTTER_BUF_VA
ACRE_TSK, DLY_TSK, CARD_PRESENT_FN = V93.ACRE_TSK, V93.DLY_TSK, V93.CARD_PRESENT_FN
TASK_PTR_ARR, THRD_MAGIC = V93.TASK_PTR_ARR, V93.THRD_MAGIC
MTX_STATE_VA, MTX_TABLE_A_VA, MTX_TABLE_B_VA = V93.MTX_STATE_VA, V93.MTX_TABLE_A_VA, V93.MTX_TABLE_B_VA
NIGHT_ORIG_VA, NIGHT_SAVED_VA = V93.NIGHT_ORIG_VA, V93.NIGHT_SAVED_VA
AE_ENTRY_VA, AE_FLASH1_VA, AE_FLASH2_VA = V93.AE_ENTRY_VA, V93.AE_FLASH1_VA, V93.AE_FLASH2_VA
PRESETS_VA, PRE_CAP_VA, PRE_SCROLL_VA, PRE_SEL_VA = (
    V93.PRESETS_VA, V93.PRE_CAP_VA, V93.PRE_SCROLL_VA, V93.PRE_SEL_VA)
MAX_PRESETS, CFG_BYTES, CFG_VER = V93.MAX_PRESETS, V93.CFG_BYTES, V93.CFG_VER
BG_CTSK_VA, BG_TASK_ID_VA, BG_SAVES_VA, BG_LAST_KEY_VA = (
    V93.BG_CTSK_VA, V93.BG_TASK_ID_VA, V93.BG_SAVES_VA, V93.BG_LAST_KEY_VA)
BG_CFG_GEN_VA, BG_SAVED_GEN_VA, BG_UI_REQ_GEN_VA, BG_UI_SEEN_GEN_VA = (
    V93.BG_CFG_GEN_VA, V93.BG_SAVED_GEN_VA, V93.BG_UI_REQ_GEN_VA, V93.BG_UI_SEEN_GEN_VA)
BG_SESSION_DIRTY_VA = V93.BG_SESSION_DIRTY_VA
BG_STACK_VA, BG_STACK_SIZE = V93.BG_STACK_VA, V93.BG_STACK_SIZE
WORK_LUT_VA, LUT2_TMP_VA, STOCK_BUF_VA = V93.WORK_LUT_VA, V93.LUT2_TMP_VA, V93.STOCK_BUF_VA
S_BG_TID, S_BG_TICKS, S_BG_SAVES = V93.S_BG_TID, V93.S_BG_TICKS, V93.S_BG_SAVES
KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = V93.KEY_SITE, V93.KEY_ORIG, V93.KEY_TARGET, V93.KEY_STATE
FUNNEL_SITE, FUNNEL_ORIG, FUNNEL_CONT, SCREEN_CTX, EGL_WAIT_CLIENT = (
    V93.FUNNEL_SITE, V93.FUNNEL_ORIG, V93.FUNNEL_CONT, V93.SCREEN_CTX, V93.EGL_WAIT_CLIENT)
LIVE_HOOK, LIVE_ORIG, LIVE_STALE = V93.LIVE_HOOK, V93.LIVE_ORIG, V93.LIVE_STALE
STILL_HOOK, STILL_ORIG, STILL_STALE, LUT_ORIG_RT = (
    V93.STILL_HOOK, V93.STILL_ORIG, V93.STILL_STALE, V93.LUT_ORIG_RT)
VIS_SITE, VIS_ORIG, VIS_APPLY, VIS_REAPPLY, LOCK13_ACQ, LOCK13_REL = (
    V93.VIS_SITE, V93.VIS_ORIG, V93.VIS_APPLY, V93.VIS_REAPPLY, V93.LOCK13_ACQ, V93.LOCK13_REL)
REC_LIMIT_SITE, REC_LIMIT_ORIG, REC_LIMIT_PATCH = (
    V93.REC_LIMIT_SITE, V93.REC_LIMIT_ORIG, V93.REC_LIMIT_PATCH)
FS_PARSE, FS_OPEN, FS_READ, FS_WRITE, FS_CLOSE, FS_FLUSH, DCACHE_CLEAN = (
    V93.FS_PARSE, V93.FS_OPEN, V93.FS_READ, V93.FS_WRITE, V93.FS_CLOSE, V93.FS_FLUSH, V93.DCACHE_CLEAN)
LOWBUF, GUARD_VA, STATE_VA = V93.LOWBUF, V93.GUARD_VA, V93.STATE_VA
STATE_MAGIC = 0x4E563934                                          # 'NV94'
CFG_MAGIC, CFG_XOR, STATE_BYTES, PATH_LUTS = V93.CFG_MAGIC, V93.CFG_XOR, V93.STATE_BYTES, V93.PATH_LUTS
S_TRIG, S_HOLD, S_REPLAY, S_REPLAY_KEY, S_PREV_RAW, S_VIS_HITS, S_HOME_ROW = (
    V93.S_TRIG, V93.S_HOLD, V93.S_REPLAY, V93.S_REPLAY_KEY, V93.S_PREV_RAW,
    V93.S_VIS_HITS, V93.S_HOME_ROW)
S_PRE_RET_B, S_TEST_STEP_B, S_TEST_TAKEN_B, S_EXT_LUTS_B = (
    V93.S_PRE_RET_B, V93.S_TEST_STEP_B, V93.S_TEST_TAKEN_B, V93.S_EXT_LUTS_B)
S_LUT2_FILM_B, S_LUT2_STR_B, S_PICK_TGT_B, S_OVL_GUIDE_B, S_OVL_SAFE_B = (
    V93.S_LUT2_FILM_B, V93.S_LUT2_STR_B, V93.S_PICK_TGT_B, V93.S_OVL_GUIDE_B, V93.S_OVL_SAFE_B)
S_NIGHT_LVL_B, S_AE_MINSS_B, S_AE_ISO_B, S_OVL_REC_B, S_VID_MODE_B = (
    V93.S_NIGHT_LVL_B, V93.S_AE_MINSS_B, V93.S_AE_ISO_B, V93.S_OVL_REC_B, V93.S_VID_MODE_B)

INST_OFF, INST_MAX = V93.INST_OFF, V93.INST_MAX
FS_WRITE_OFF, FS_WRITE_MAX = V93.FS_WRITE_OFF, V93.FS_WRITE_MAX
CFG_READ_OFF, CFG_READ_MAX = V93.CFG_READ_OFF, V93.CFG_READ_MAX
SYNC_OFF, SYNC_MAX = V93.SYNC_OFF, V93.SYNC_MAX
HELPER_OFF, HELPER_MAX = V93.HELPER_OFF, V93.HELPER_MAX
PATHS_OFF, PATHS_MAX = V93.PATHS_OFF, V93.PATHS_MAX
TRAMP_OFF, TRAMP_MAX = V93.TRAMP_OFF, V93.TRAMP_MAX
SWAP_OFF, SWAP_MAX = V93.SWAP_OFF, V93.SWAP_MAX
TEXT_OFF, TEXT_MAX = V93.TEXT_OFF, V93.TEXT_MAX
TOGGLE_OFF, TOGGLE_MAX = V93.TOGGLE_OFF, V93.TOGGLE_MAX
FMT_U32_OFF, FMT_U32_MAX = V93.FMT_U32_OFF, V93.FMT_U32_MAX
DRAW_OFF, DRAW_MAX = V93.DRAW_OFF, V93.DRAW_MAX
BG_TASK_OFF, BG_TASK_MAX = V93.BG_TASK_OFF, V93.BG_TASK_MAX
REDRAW_OFF, REDRAW_MAX = V93.REDRAW_OFF, V93.REDRAW_MAX
ERASE_OFF, ERASE_MAX = V93.ERASE_OFF, V93.ERASE_MAX
VID_APPLY_OFF, VID_APPLY_MAX = V93.VID_APPLY_OFF, V93.VID_APPLY_MAX
AE_NIGHT_OFF, AE_NIGHT_MAX = V93.AE_NIGHT_OFF, V93.AE_NIGHT_MAX
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = V93.LIVE_TRAMP_OFF, V93.LIVE_TRAMP_MAX
STILL_TRAMP_OFF, STILL_TRAMP_MAX = V93.STILL_TRAMP_OFF, V93.STILL_TRAMP_MAX
LUT_STUB_OFF, LUT_STUB_MAX = V93.LUT_STUB_OFF, V93.LUT_STUB_MAX
KEY_STUB_OFF, KEY_STUB_MAX = V93.KEY_STUB_OFF, V93.KEY_STUB_MAX
VIS_HOOK_OFF, VIS_HOOK_MAX = V93.VIS_HOOK_OFF, V93.VIS_HOOK_MAX
VIS_REAP_OFF, VIS_REAP_MAX = V93.VIS_REAP_OFF, V93.VIS_REAP_MAX
LUT_READ_OFF, LUT_READ_MAX = V93.LUT_READ_OFF, V93.LUT_READ_MAX
WIDTH_OFF, WIDTH_MAX = V93.WIDTH_OFF, V93.WIDTH_MAX
DATA_OFF, DATA_MAX = V93.DATA_OFF, V93.DATA_MAX
FONT_OFF, FONT_MAX = V93.FONT_OFF, V93.FONT_MAX
ID_LUT_OFF = V93.ID_LUT_OFF
TABLE_BYTES, FILM_COUNT, FILMS_OFF, PLUGIN_SIZE, SECTION_BYTES = (
    V93.TABLE_BYTES, V93.FILM_COUNT, V93.FILMS_OFF, V93.PLUGIN_SIZE, V93.SECTION_BYTES)

INST_VA, FS_WRITE_VA, CFG_READ_VA, SYNC_VA = V93.INST_VA, V93.FS_WRITE_VA, V93.CFG_READ_VA, V93.SYNC_VA
HELPER_VA, PATH_LOG_VA, PATH_CFG_VA, PATH_LUTS_VA = (
    V93.HELPER_VA, V93.PATH_LOG_VA, V93.PATH_CFG_VA, V93.PATH_LUTS_VA)
TRAMP_VA, SWAP_VA, TEXT_VA, TOGGLE_VA, FMT_U32_VA = (
    V93.TRAMP_VA, V93.SWAP_VA, V93.TEXT_VA, V93.TOGGLE_VA, V93.FMT_U32_VA)
DRAW_VA, BG_TASK_VA, REDRAW_VA, ERASE_VA = V93.DRAW_VA, V93.BG_TASK_VA, V93.REDRAW_VA, V93.ERASE_VA
VID_APPLY_VA, AE_NIGHT_VA = V93.VID_APPLY_VA, V93.AE_NIGHT_VA
LIVE_TRAMP_VA, STILL_TRAMP_VA, LUT_STUB_VA, KEY_STUB_VA = (
    V93.LIVE_TRAMP_VA, V93.STILL_TRAMP_VA, V93.LUT_STUB_VA, V93.KEY_STUB_VA)
VIS_HOOK_VA, VIS_REAP_VA, LUT_READ_VA = V93.VIS_HOOK_VA, V93.VIS_REAP_VA, V93.LUT_READ_VA
WIDTH_VA, DATA_VA, FONT_VA, ID_LUT_VA, FILMS_VA = (
    V93.WIDTH_VA, V93.DATA_VA, V93.FONT_VA, V93.ID_LUT_VA, V93.FILMS_VA)
VIEW_W, VIEW_H, PANEL_STRIDE, ERASE_BYTES, FTR_TXT_Y = (
    V93.VIEW_W, V93.VIEW_H, V93.PANEL_STRIDE, V93.ERASE_BYTES, V93.FTR_TXT_Y)


def build_swap_v94() -> bytes:
    """v9.4 Swap Hook: identical to hardware-verified v9.0, using true MP4 rec flag [0x05ECAD00] != 0 for Rec Tally!"""
    src_text = inspect.getsource(V90.build_swap_v90)
    src_text = src_text.replace(
        '"cmp r0, #5", "beq ov_rec_dr", "cmp r0, #6", "bne ov_fl",',
        '"cmp r0, #0", "beq ov_fl",'
    )
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_swap_v90"]()


def build_bg_task_v94() -> bytes:
    """v9.4 Background Auto-Save Task: uses true MP4 rec flag [0x05ECAD00] != 0 as recording-safe SD guard!"""
    src_text = inspect.getsource(V82.build_bg_task_v82)
    src_text = src_text.replace(
        '"cmp r0, #5", "beq bg_lp", "cmp r0, #6", "beq bg_lp",',
        '"cmp r0, #0", "bne bg_lp",'
    )
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_bg_task_v82"]()


def build_vid_apply_v94() -> bytes:
    """v9.4 All-4-Stage Open Gate 4:3 + C4K: identical to locked v9.3, guarded by true MP4 rec flag [0x05ECAD00] != 0!"""
    src_text = inspect.getsource(V93.build_vid_apply_v93)
    src_text = src_text.replace(
        '"cmp r0, #5", "beq vid_done", "cmp r0, #6", "beq vid_done",',
        '"cmp r0, #0", "bne vid_done",'
    )
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_vid_apply_v93"]()


def build_v94_strings_and_font() -> tuple[bytes, bytes, bytes, dict[str, int], int]:
    """v9.4 Polished Right-Hand Help Descriptions across ALL menus and submenus (strict <= 254 glyph budget!)."""
    str_src = inspect.getsource(V81.build_v81_strings_and_font)
    replacements = [
        ('"about_v": "NOVA V8.1"', '"about_v": "NOVA V9.4"'),
        # Home page (Page 0)
        ('"hh0_0": "查看与一键启用", "hh0_1": "上限 12 预设槽", "hh0_2": "进入查预设内容"',
         '"hh0_0": "一键切换常用预设", "hh0_1": "上限 12 预设槽", "hh0_2": "进入查看预设内容"'),
        ('"hh1_0": "胶片与 3D 叠加", "hh1_1": "2 层 LUT 叠加", "hh1_2": "取景与视频开启"',
         '"hh1_0": "24款胶片与外置卡", "hh1_1": "2 层 3D LUT 叠加", "hh1_2": "照片与视频同开启"'),
        ('"hh2_0": "安全 100M 4K 与", "hh2_1": "解 29:59 录制时限", "hh2_2": "安全录制防卡"',
         '"hh2_0": "4:3 Open Gate", "hh2_1": "C4K 与无限时长", "hh2_2": "选 4K 24p MP4"'),
        ('"hh3_0": "取景画幅线安全框", "hh3_1": "与夜间红屏显示", "hh3_2": "取景参考显示"',
         '"hh3_0": "画幅线与安全框", "hh3_1": "录制红框与红屏", "hh3_2": "进菜单自动隐藏"'),
        ('"hh4_0": "最低快门限制与", "hh4_1": "自动 ISO 上下限", "hh4_2": "P/A 档自动启用"',
         '"hh4_0": "最低快门与 ISO", "hh4_1": "自动限制曝光参数", "hh4_2": "P/A 档自动启用"'),
        ('"hh5_0": "快捷键/色卡/快门", "hh5_1": "本机次数与重置", "hh5_2": "查看外置 LUT"',
         '"hh5_0": "呼出键与一键色卡", "hh5_1": "查快门与开机次数", "hh5_2": "恢复默认与本机"'),
        # Video page (Page 2)
        ('"hv0_0": "原厂安全 100M 4K", "hv0_1": "防高码率录制卡", "hv0_2": "高码率待开发"',
         '"hv0_0": "原厂安全 100M 4K", "hv0_1": "防高码率录制卡", "hv0_2": "安全录制防卡"'),
        ('"hv1_0": "解 29:59 录制时限", "hv1_1": "无 29:59 限制", "hv1_2": "适合长视频录制"',
         '"hv1_0": "解 29:59 录制时限", "hv1_1": "无 29:59 限制", "hv1_2": "适合长时间视频"'),
        ('"hv2_0": "4:3 全画幅录制", "hv2_1": "无 4K 画幅限制", "hv2_2": "待开发后续开启"',
         '"hv2_0": "4:3 3328 24p 录制", "hv2_1": "选 4K 24p MP4", "hv2_2": "机内回放无画幅切"'),
        ('"hv3_0": "解锁隐藏高画质", "hv3_1": "隐藏画质设置", "hv3_2": "待开发后续开启"',
         '"hv3_0": "C4K 4096 24p 100M", "hv3_1": "选 4K 24p MP4", "hv3_2": "与 4:3 画幅切一"'),
        ('"hv4_0": "微调快门同步扫描", "hv4_1": "暗光微调快门", "hv4_2": "待开发后续开启"',
         '"hv4_0": "待开发后续开启", "hv4_1": "微调快门同步扫描", "hv4_2": "当前未开启"'),
        # Overlays page (Page 3)
        ('"ho0_0": "取景显示电影画幅", "ho0_1": "2.39:1/4:5/三分线", "ho0_2": "取景参考显示"',
         '"ho0_0": "2.39:1/4:5/三分线", "ho0_1": "取景显示无入片", "ho0_2": "进菜单自动隐藏"'),
        ('"ho1_0": "取景显示 90% 框", "ho1_1": "安全构图参考线", "ho1_2": "取景参考显示"',
         '"ho1_0": "显示 90% 安全框", "ho1_1": "安全构图参考线", "ho1_2": "进菜单自动隐藏"'),
        ('"ho2_0": "录制时显示红框", "ho2_1": "防未按录制键", "ho2_2": "待开发后续开启"',
         '"ho2_0": "录制时显示红框", "ho2_1": "防未按录制键", "ho2_2": "录制后自动关闭"'),
        ('"ho3_0": "暗光红屏取景用", "ho3_1": "1-5 档夜景红屏", "ho3_2": "原色照片与视频"',
         '"ho3_0": "1-5 档暗光红屏", "ho3_1": "暗光夜景取景用", "ho3_2": "照片视频用原厂色"'),
        # Exposure page (Page 4)
        ('"he0_0": "M档自动 ISO 时", "he0_1": "调节曝光补偿", "he0_2": "待开发后续开启"',
         '"he0_0": "待开发后续开启", "he0_1": "M档自动ISO补偿", "he0_2": "当前未开启"'),
        ('"he1_0": "P/A 自动 ISO 下", "he1_1": "限制最低快门", "he1_2": "防暗光低快门"',
         '"he1_0": "P/A 自动 ISO 下", "he1_1": "限制最低快门", "he1_2": "防暗光低快门"'),
        ('"he2_0": "P/A 自动 ISO 下", "he2_1": "限制上下限 ISO", "he2_2": "调节高感与暗光"',
         '"he2_0": "P/A 自动 ISO 下", "he2_1": "限制高感上下限", "he2_2": "调节高感与画质"'),
        ('"he3_0": "对焦放大参考", "he3_1": "对焦放大参考", "he3_2": "待开发后续开启"',
         '"he3_0": "待开发后续开启", "he3_1": "对焦放大参考用", "he3_2": "当前未开启"'),
        # Tools page (Page 5)
        ('"ht0_0": "切换长按呼出键", "ht0_1": "长按 0.5s 开菜单", "ht0_2": "点按原厂功能"',
         '"ht0_0": "切换长按呼出键", "ht0_1": "长按 0.5s 进菜单", "ht0_2": "点按用原厂功能"'),
        ('"ht1_0": "开启后自动回取景", "ht1_1": "M档拍 25 次色卡", "ht1_2": "自动切 24 款 LUT"',
         '"ht1_0": "开启后自动回取景", "ht1_1": "M档拍 25 次色卡", "ht1_2": "自动切 24 款胶片"'),
        ('"ht2_0": "重置胶片/叠加/", "ht2_1": "红屏/快门/ISO", "ht2_2": "恢复原厂默认"',
         '"ht2_0": "一键重置全部设置", "ht2_1": "恢复胶片视频默认", "ht2_2": "回原厂默认设置"'),
        ('"ht4_0": "NOVA V8.1", "ht4_1": "红屏/快门/ISO", "ht4_2": "无卡回原厂"',
         '"ht4_0": "NOVA V9.4", "ht4_1": "无卡回原厂系统", "ht4_2": "红屏/快门/ISO"'),
    ]
    for old, new in replacements:
        assert old in str_src, f"Missing replacement anchor: {old}"
        str_src = str_src.replace(old, new)
    ns = dict(globals())
    exec(str_src, ns)
    return ns["build_v81_strings_and_font"]()


def _sync_vas() -> None:
    V93._sync_vas()
    for name in ("INST_VA", "FS_WRITE_VA", "CFG_READ_VA", "SYNC_VA", "HELPER_VA",
                 "PATH_LOG_VA", "PATH_CFG_VA", "PATH_LUTS_VA", "TRAMP_VA", "SWAP_VA", "TEXT_VA",
                 "TOGGLE_VA", "FMT_U32_VA", "DRAW_VA", "BG_TASK_VA", "REDRAW_VA", "ERASE_VA",
                 "VID_APPLY_VA", "AE_NIGHT_VA", "LIVE_TRAMP_VA", "STILL_TRAMP_VA", "LUT_STUB_VA",
                 "KEY_STUB_VA", "VIS_HOOK_VA", "VIS_REAP_VA", "LUT_READ_VA", "WIDTH_VA", "DATA_VA",
                 "FONT_VA", "ID_LUT_VA", "FILMS_VA", "WORK_LUT_VA", "STOCK_BUF_VA", "PLUGIN_SIZE",
                 "STATE_MAGIC", "STATE_BYTES", "CFG_MAGIC", "SW30_MASK", "DATA_MAX", "FONT_MAX",
                 "S_OVL_REC_B", "S_VID_MODE_B", "BG_SESSION_DIRTY_VA", "REC_STATE_VA"):
        for mod in (V2, V3, V31, V34, V35, V40, V41, V42, V50, V60, V61, V70, V73, V80, V81, V82, V83, V84, V85, V86, V87, V88, V89, V90, V91, V92, V93):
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

    widths, font_bytes, data_sec, sym, n_glyphs = build_v94_strings_and_font()

    parts = [
        ("installer_v82", V82.build_installer_v82(new_key, new_fb, new_live, new_still, new_vis), INST_OFF, INST_MAX),
        ("fs_write", V2.build_fs_write(), FS_WRITE_OFF, FS_WRITE_MAX),
        ("cfg_read_v94", V73.build_cfg_read_v73(), CFG_READ_OFF, CFG_READ_MAX),
        ("sync_v40", V40.build_sync_v40(), SYNC_OFF, SYNC_MAX),
        ("helper", V2.build_helper(), HELPER_OFF, HELPER_MAX),
        ("tramp", V2.build_tramp(), TRAMP_OFF, TRAMP_MAX),
        ("swap_v94", build_swap_v94(), SWAP_OFF, SWAP_MAX),
        ("text_aa_v73", V73.build_text_aa_v73(), TEXT_OFF, TEXT_MAX),
        ("toggle", V31.build_toggle_pill_30(), TOGGLE_OFF, TOGGLE_MAX),
        ("fmt_u32_v81", V81.build_fmt_u32_v81(sym), FMT_U32_OFF, FMT_U32_MAX),
        ("draw_v83", V83.build_draw_v83(sym), DRAW_OFF, DRAW_MAX),
        ("bg_task_v94", build_bg_task_v94(), BG_TASK_OFF, BG_TASK_MAX),
        ("redraw_v42", V42.build_redraw_v42(), REDRAW_OFF, REDRAW_MAX),
        ("erase", V31.build_erase_v31(), ERASE_OFF, ERASE_MAX),
        ("vid_apply_v94", build_vid_apply_v94(), VID_APPLY_OFF, VID_APPLY_MAX),
        ("ae_night_v84", V84.build_ae_night_apply_v84(sym), AE_NIGHT_OFF, AE_NIGHT_MAX),
        ("live_tramp", V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt94"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st94"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub_v70", V70.build_lut_stub_v70(sym), LUT_STUB_OFF, LUT_STUB_MAX),
        ("key_stub_v86", V86.build_key_stub_v86(), KEY_STUB_OFF, KEY_STUB_MAX),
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
        "version": "v9.4-zh", "path": OUT, "size": len(img), "sha256": sha,
        "plugin_load": hex(PLUGIN_LOAD), "state_va": hex(STATE_VA),
        "state_magic": hex(STATE_MAGIC), "glyphs": n_glyphs,
        "rec_state_va": hex(REC_STATE_VA),
        "dcache_clean_inv": hex(DCACHE_CLEAN_INV),
        "cap_asp_site": hex(CAP_ASP_SITE),
        "cap_win_site": hex(CAP_WIN_SITE),
        "enc_res_site": hex(ENC_RES_SITE),
        "q23_row_va": hex(Q23_ROW_VA),
        "budget": budget,
    }
    with open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8") as fp:
        json.dump(meta, fp, indent=2, ensure_ascii=False)
    print(f"BUILT NOVA v9.4 ZH (True MP4 Rec Tally 0x05ECAD00 + Polished Help Texts): "
          f"{OUT} ({len(img)} B) glyphs={n_glyphs} sha256={sha}")
    for k in ("swap_v94", "bg_task_v94", "vid_apply_v94", "data", "font"):
        b = budget[k]
        print(f"  {k:16s}: {b['len']:5d}/{b['max']:5d} (free {b['free']:5d})")


if __name__ == "__main__":
    main()
