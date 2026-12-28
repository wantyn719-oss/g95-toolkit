#!/usr/bin/env python3
"""G95 NOVA v9.8 — Clean 1-Press/0-Repeat/1-Release Short-Press MENU Replay + All v9.7 Fixes.

Fixes the legacy short-press MENU multi-trigger bug in cl_replay:
  - Disassembly of G95's button-bank builder 0x0426FB02 proved KEY_STATE bank-0 layout:
      +0x00 = raw (held), +0x04 = PRESS edge, +0x08 = REPEAT pulse, +0x0C = RELEASE edge.
  - Legacy cl_replay set ALL FOUR words (raw + press + repeat + release) for 5 consecutive
    scans (S_REPLAY = 6..2), injecting 5 press edges + 5 repeat pulses + 5 release edges
    from a single short tap of MENU!
  - v9.8 replaces cl_replay with an exact 3-scan hardware waveform (S_REPLAY = 3..1):
      Scan 1 (r2==3): raw=1, PRESS=1, repeat=0, release=0  (EXACTLY 1 press!)
      Scan 2 (r2==2): raw=1, press=0, repeat=0, release=0  (clean hold)
      Scan 3 (r2==1): raw=0, press=0, repeat=0, RELEASE=1  (EXACTLY 1 release!)
  - Retains 100% of v9.7 fixes: Bank-1 virtual dial mute (0xFF on +0x10..+0x1C) + raw dial
    deltas (+0x3d..+0x42), 60-frame RAW+JPG ColorChecker cooldown, Touchscreen mute,
    Cinema 4K 23.976p in-camera playback, Playback overlay auto-hide, Stock-color preset label.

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

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v9_8_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
PLUGIN_LOAD = V97.PLUGIN_LOAD
HOLD_SCANS, SW30_MASK, MUTE_MASK = V97.HOLD_SCANS, V97.SW30_MASK, V97.MUTE_MASK
TOUCH_SITE, TOUCH_ORIG, TOUCH_TARGET = V97.TOUCH_SITE, V97.TOUCH_ORIG, V97.TOUCH_TARGET
C4K_TBL1_VA, C4K_TBL2_VA = V97.C4K_TBL1_VA, V97.C4K_TBL2_VA
CAM_MODE_VA, REC_STATE_VA = V97.CAM_MODE_VA, V97.REC_STATE_VA
DCACHE_CLEAN_INV = V97.DCACHE_CLEAN_INV
CAP_ASP_SITE, CAP_ASP_ORIG, CAP_ASP_OG43 = V97.CAP_ASP_SITE, V97.CAP_ASP_ORIG, V97.CAP_ASP_OG43
CAP_WIN_SITE, CAP_WIN_STOCK, CAP_WIN_OG43, CAP_WIN_C4K = (
    V97.CAP_WIN_SITE, V97.CAP_WIN_STOCK, V97.CAP_WIN_OG43, V97.CAP_WIN_C4K)
ENC_RES_SITE, ENC_RES_STOCK, ENC_RES_OG43, ENC_RES_C4K = (
    V97.ENC_RES_SITE, V97.ENC_RES_STOCK, V97.ENC_RES_OG43, V97.ENC_RES_C4K)
MENU_ON_VA = V97.MENU_ON_VA
Q23_ROW_VA, Q23_TAG_U32 = V97.Q23_ROW_VA, V97.Q23_TAG_U32
Q23_CLS_STOCK, Q23_ENG_STOCK = V97.Q23_CLS_STOCK, V97.Q23_ENG_STOCK
Q23_CLS_OG43, Q23_ENG_OG43 = V97.Q23_CLS_OG43, V97.Q23_ENG_OG43
Q23_CLS_C4K, Q23_ENG_C4K = V97.Q23_CLS_C4K, V97.Q23_ENG_C4K
AE_SELF_PTR, COL_REC_RED = V97.AE_SELF_PTR, V97.COL_REC_RED
CAMINFO_NVRAM_VA, SHUTTER_BUF_VA = V97.CAMINFO_NVRAM_VA, V97.SHUTTER_BUF_VA
ACRE_TSK, DLY_TSK, CARD_PRESENT_FN = V97.ACRE_TSK, V97.DLY_TSK, V97.CARD_PRESENT_FN
TASK_PTR_ARR, THRD_MAGIC = V97.TASK_PTR_ARR, V97.THRD_MAGIC
MTX_STATE_VA, MTX_TABLE_A_VA, MTX_TABLE_B_VA = V97.MTX_STATE_VA, V97.MTX_TABLE_A_VA, V97.MTX_TABLE_B_VA
NIGHT_ORIG_VA, NIGHT_SAVED_VA = V97.NIGHT_ORIG_VA, V97.NIGHT_SAVED_VA
AE_ENTRY_VA, AE_FLASH1_VA, AE_FLASH2_VA = V97.AE_ENTRY_VA, V97.AE_FLASH1_VA, V97.AE_FLASH2_VA
PRESETS_VA, PRE_CAP_VA, PRE_SCROLL_VA, PRE_SEL_VA = (
    V97.PRESETS_VA, V97.PRE_CAP_VA, V97.PRE_SCROLL_VA, V97.PRE_SEL_VA)
MAX_PRESETS, CFG_BYTES, CFG_VER = V97.MAX_PRESETS, V97.CFG_BYTES, V97.CFG_VER
BG_CTSK_VA, BG_TASK_ID_VA, BG_SAVES_VA, BG_LAST_KEY_VA = (
    V97.BG_CTSK_VA, V97.BG_TASK_ID_VA, V97.BG_SAVES_VA, V97.BG_LAST_KEY_VA)
BG_CFG_GEN_VA, BG_SAVED_GEN_VA, BG_UI_REQ_GEN_VA, BG_UI_SEEN_GEN_VA = (
    V97.BG_CFG_GEN_VA, V97.BG_SAVED_GEN_VA, V97.BG_UI_REQ_GEN_VA, V97.BG_UI_SEEN_GEN_VA)
BG_SESSION_DIRTY_VA = V97.BG_SESSION_DIRTY_VA
BG_STACK_VA, BG_STACK_SIZE = V97.BG_STACK_VA, V97.BG_STACK_SIZE
WORK_LUT_VA, LUT2_TMP_VA, STOCK_BUF_VA = V97.WORK_LUT_VA, V97.LUT2_TMP_VA, V97.STOCK_BUF_VA
S_BG_TID, S_BG_TICKS, S_BG_SAVES = V97.S_BG_TID, V97.S_BG_TICKS, V97.S_BG_SAVES
KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = V97.KEY_SITE, V97.KEY_ORIG, V97.KEY_TARGET, V97.KEY_STATE
FUNNEL_SITE, FUNNEL_ORIG, FUNNEL_CONT, SCREEN_CTX, EGL_WAIT_CLIENT = (
    V97.FUNNEL_SITE, V97.FUNNEL_ORIG, V97.FUNNEL_CONT, V97.SCREEN_CTX, V97.EGL_WAIT_CLIENT)
LIVE_HOOK, LIVE_ORIG, LIVE_STALE = V97.LIVE_HOOK, V97.LIVE_ORIG, V97.LIVE_STALE
STILL_HOOK, STILL_ORIG, STILL_STALE, LUT_ORIG_RT = (
    V97.STILL_HOOK, V97.STILL_ORIG, V97.STILL_STALE, V97.LUT_ORIG_RT)
VIS_SITE, VIS_ORIG, VIS_APPLY, VIS_REAPPLY, LOCK13_ACQ, LOCK13_REL = (
    V97.VIS_SITE, V97.VIS_ORIG, V97.VIS_APPLY, V97.VIS_REAPPLY, V97.LOCK13_ACQ, V97.LOCK13_REL)
REC_LIMIT_SITE, REC_LIMIT_ORIG, REC_LIMIT_PATCH = (
    V97.REC_LIMIT_SITE, V97.REC_LIMIT_ORIG, V97.REC_LIMIT_PATCH)
FS_PARSE, FS_OPEN, FS_READ, FS_WRITE, FS_CLOSE, FS_FLUSH, DCACHE_CLEAN = (
    V97.FS_PARSE, V97.FS_OPEN, V97.FS_READ, V97.FS_WRITE, V97.FS_CLOSE, V97.FS_FLUSH, V97.DCACHE_CLEAN)
LOWBUF, GUARD_VA, STATE_VA = V97.LOWBUF, V97.GUARD_VA, V97.STATE_VA
STATE_MAGIC = 0x4E563938                                          # 'NV98'
CFG_MAGIC, CFG_XOR, STATE_BYTES, PATH_LUTS = V97.CFG_MAGIC, V97.CFG_XOR, V97.STATE_BYTES, V97.PATH_LUTS
S_TRIG, S_HOLD, S_REPLAY, S_REPLAY_KEY, S_PREV_RAW, S_VIS_HITS, S_HOME_ROW = (
    V97.S_TRIG, V97.S_HOLD, V97.S_REPLAY, V97.S_REPLAY_KEY, V97.S_PREV_RAW,
    V97.S_VIS_HITS, V97.S_HOME_ROW)
S_PRE_RET_B, S_TEST_STEP_B, S_TEST_TAKEN_B, S_EXT_LUTS_B = (
    V97.S_PRE_RET_B, V97.S_TEST_STEP_B, V97.S_TEST_TAKEN_B, V97.S_EXT_LUTS_B)
S_LUT2_FILM_B, S_LUT2_STR_B, S_PICK_TGT_B, S_OVL_GUIDE_B, S_OVL_SAFE_B = (
    V97.S_LUT2_FILM_B, V97.S_LUT2_STR_B, V97.S_PICK_TGT_B, V97.S_OVL_GUIDE_B, V97.S_OVL_SAFE_B)
S_NIGHT_LVL_B, S_AE_MINSS_B, S_AE_ISO_B, S_OVL_REC_B, S_VID_MODE_B = (
    V97.S_NIGHT_LVL_B, V97.S_AE_MINSS_B, V97.S_AE_ISO_B, V97.S_OVL_REC_B, V97.S_VID_MODE_B)

INST_OFF, INST_MAX = V97.INST_OFF, V97.INST_MAX
FS_WRITE_OFF, FS_WRITE_MAX = V97.FS_WRITE_OFF, V97.FS_WRITE_MAX
CFG_READ_OFF, CFG_READ_MAX = V97.CFG_READ_OFF, V97.CFG_READ_MAX
SYNC_OFF, SYNC_MAX = V97.SYNC_OFF, V97.SYNC_MAX
HELPER_OFF, HELPER_MAX = V97.HELPER_OFF, V97.HELPER_MAX
PATHS_OFF, PATHS_MAX = V97.PATHS_OFF, V97.PATHS_MAX
TRAMP_OFF, TRAMP_MAX = V97.TRAMP_OFF, V97.TRAMP_MAX
SWAP_OFF, SWAP_MAX = V97.SWAP_OFF, V97.SWAP_MAX
TEXT_OFF, TEXT_MAX = V97.TEXT_OFF, V97.TEXT_MAX
TOGGLE_OFF, TOGGLE_MAX = V97.TOGGLE_OFF, V97.TOGGLE_MAX
FMT_U32_OFF, FMT_U32_MAX = V97.FMT_U32_OFF, V97.FMT_U32_MAX
DRAW_OFF, DRAW_MAX = V97.DRAW_OFF, V97.DRAW_MAX
BG_TASK_OFF, BG_TASK_MAX = V97.BG_TASK_OFF, V97.BG_TASK_MAX
REDRAW_OFF, REDRAW_MAX = V97.REDRAW_OFF, V97.REDRAW_MAX
ERASE_OFF, ERASE_MAX = V97.ERASE_OFF, V97.ERASE_MAX
VID_APPLY_OFF, VID_APPLY_MAX = V97.VID_APPLY_OFF, V97.VID_APPLY_MAX
TOUCH_HOOK_OFF, TOUCH_HOOK_MAX = V97.TOUCH_HOOK_OFF, V97.TOUCH_HOOK_MAX
AE_NIGHT_OFF, AE_NIGHT_MAX = V97.AE_NIGHT_OFF, V97.AE_NIGHT_MAX
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = V97.LIVE_TRAMP_OFF, V97.LIVE_TRAMP_MAX
STILL_TRAMP_OFF, STILL_TRAMP_MAX = V97.STILL_TRAMP_OFF, V97.STILL_TRAMP_MAX
LUT_STUB_OFF, LUT_STUB_MAX = V97.LUT_STUB_OFF, V97.LUT_STUB_MAX
KEY_STUB_OFF, KEY_STUB_MAX = V97.KEY_STUB_OFF, V97.KEY_STUB_MAX
VIS_HOOK_OFF, VIS_HOOK_MAX = V97.VIS_HOOK_OFF, V97.VIS_HOOK_MAX
VIS_REAP_OFF, VIS_REAP_MAX = V97.VIS_REAP_OFF, V97.VIS_REAP_MAX
LUT_READ_OFF, LUT_READ_MAX = V97.LUT_READ_OFF, V97.LUT_READ_MAX
WIDTH_OFF, WIDTH_MAX = V97.WIDTH_OFF, V97.WIDTH_MAX
DATA_OFF, DATA_MAX = V97.DATA_OFF, V97.DATA_MAX
FONT_OFF, FONT_MAX = V97.FONT_OFF, V97.FONT_MAX
ID_LUT_OFF = V97.ID_LUT_OFF
TABLE_BYTES, FILM_COUNT, FILMS_OFF, PLUGIN_SIZE, SECTION_BYTES = (
    V97.TABLE_BYTES, V97.FILM_COUNT, V97.FILMS_OFF, V97.PLUGIN_SIZE, V97.SECTION_BYTES)

INST_VA, FS_WRITE_VA, CFG_READ_VA, SYNC_VA = V97.INST_VA, V97.FS_WRITE_VA, V97.CFG_READ_VA, V97.SYNC_VA
HELPER_VA, PATH_LOG_VA, PATH_CFG_VA, PATH_LUTS_VA = (
    V97.HELPER_VA, V97.PATH_LOG_VA, V97.PATH_CFG_VA, V97.PATH_LUTS_VA)
TRAMP_VA, SWAP_VA, TEXT_VA, TOGGLE_VA, FMT_U32_VA = (
    V97.TRAMP_VA, V97.SWAP_VA, V97.TEXT_VA, V97.TOGGLE_VA, V97.FMT_U32_VA)
DRAW_VA, BG_TASK_VA, REDRAW_VA, ERASE_VA = V97.DRAW_VA, V97.BG_TASK_VA, V97.REDRAW_VA, V97.ERASE_VA
VID_APPLY_VA, TOUCH_HOOK_VA, AE_NIGHT_VA = V97.VID_APPLY_VA, V97.TOUCH_HOOK_VA, V97.AE_NIGHT_VA
LIVE_TRAMP_VA, STILL_TRAMP_VA, LUT_STUB_VA, KEY_STUB_VA = (
    V97.LIVE_TRAMP_VA, V97.STILL_TRAMP_VA, V97.LUT_STUB_VA, V97.KEY_STUB_VA)
VIS_HOOK_VA, VIS_REAP_VA, LUT_READ_VA = V97.VIS_HOOK_VA, V97.VIS_REAP_VA, V97.LUT_READ_VA
WIDTH_VA, DATA_VA, FONT_VA, ID_LUT_VA, FILMS_VA = (
    V97.WIDTH_VA, V97.DATA_VA, V97.FONT_VA, V97.ID_LUT_VA, V97.FILMS_VA)
VIEW_W, VIEW_H, PANEL_STRIDE, ERASE_BYTES, FTR_TXT_Y = (
    V97.VIEW_W, V97.VIEW_H, V97.PANEL_STRIDE, V97.ERASE_BYTES, V97.FTR_TXT_Y)


def build_key_stub_v98() -> bytes:
    """v9.8 Key Handler: clean 3-scan hardware short-press replay (1 PRESS, 0 REPEAT, 1 RELEASE) + all v9.7 fixes."""
    src_text = inspect.getsource(V82.build_key_stub_v82)

    # 1. Fix short-press replay: S_REPLAY = 3 (Scan 1: raw=1,PRESS=1; Scan 2: raw=1; Scan 3: raw=0,RELEASE=1!)
    old_replay = (
        '        "movs r2, #6", "str r2, [r3, #%d]" % S_REPLAY, "str r7, [r3, #%d]" % S_REPLAY_KEY,\n'
        '        "mrs r6, cpsr", "cpsid i",\n'
        '        "ldr r2, [r4, #0x0c]", "bic r2, r2, r7", "str r2, [r4, #0x0c]",\n'
        '        "msr cpsr_c, r6",\n'
        '        "cl_replay:",\n'
        '        "ldr r2, [r3, #%d]" % S_REPLAY, "cmp r2, #0", "beq ks_done",\n'
        '        "ldr r7, [r3, #%d]" % S_REPLAY_KEY,\n'
        '        "subs r6, r2, #1", "str r6, [r3, #%d]" % S_REPLAY,\n'
        '        "mrs r6, cpsr", "cpsid i",\n'
        '        "cmp r2, #1", "beq cr_end",\n'
        '        "ldr r2, [r4, #0x00]", "orr r2, r2, r7", "str r2, [r4, #0x00]",\n'
        '        "ldr r2, [r4, #0x04]", "orr r2, r2, r7", "str r2, [r4, #0x04]",\n'
        '        "ldr r2, [r4, #0x08]", "orr r2, r2, r7", "str r2, [r4, #0x08]",\n'
        '        "ldr r2, [r4, #0x0c]", "orr r2, r2, r7", "str r2, [r4, #0x0c]", "b cr_done",\n'
        '        "cr_end:",\n'
        '        "ldr r2, [r4, #0x00]", "bic r2, r2, r7", "str r2, [r4, #0x00]",\n'
        '        "ldr r2, [r4, #0x04]", "bic r2, r2, r7", "str r2, [r4, #0x04]",\n'
        '        "ldr r2, [r4, #0x08]", "bic r2, r2, r7", "str r2, [r4, #0x08]",\n'
        '        "ldr r2, [r4, #0x0c]", "bic r2, r2, r7", "str r2, [r4, #0x0c]",\n'
        '        "cr_done:", "msr cpsr_c, r6", "b ks_done",'
    )
    new_replay = (
        '        "movs r2, #3", "str r2, [r3, #%d]" % S_REPLAY, "str r7, [r3, #%d]" % S_REPLAY_KEY,\n'
        '        "mrs r6, cpsr", "cpsid i",\n'
        '        "ldr r2, [r4, #0x0c]", "bic r2, r2, r7", "str r2, [r4, #0x0c]",\n'
        '        "msr cpsr_c, r6",\n'
        '        "cl_replay:",\n'
        '        "ldr r5, [r3, #%d]" % S_REPLAY, "cmp r5, #0", "beq ks_done",\n'
        '        "ldr r7, [r3, #%d]" % S_REPLAY_KEY,\n'
        '        "subs r6, r5, #1", "str r6, [r3, #%d]" % S_REPLAY,\n'
        '        "mrs r6, cpsr", "cpsid i",\n'
        '        "ldr r2, [r4, #0x00]", "bic r2, r2, r7", "str r2, [r4, #0x00]",\n'
        '        "ldr r2, [r4, #0x04]", "bic r2, r2, r7", "str r2, [r4, #0x04]",\n'
        '        "ldr r2, [r4, #0x08]", "bic r2, r2, r7", "str r2, [r4, #0x08]",\n'
        '        "ldr r2, [r4, #0x0c]", "bic r2, r2, r7", "str r2, [r4, #0x0c]",\n'
        '        "cmp r5, #1", "beq cr_rel",\n'
        '        "ldr r2, [r4, #0x00]", "orr r2, r2, r7", "str r2, [r4, #0x00]",\n'
        '        "cmp r5, #3", "bne cr_done",\n'
        '        "ldr r2, [r4, #0x04]", "orr r2, r2, r7", "str r2, [r4, #0x04]", "b cr_done",\n'
        '        "cr_rel:",\n'
        '        "ldr r2, [r4, #0x0c]", "orr r2, r2, r7", "str r2, [r4, #0x0c]",\n'
        '        "cr_done:", "msr cpsr_c, r6", "b ks_done",'
    )
    assert old_replay in src_text, "old_replay anchor missing in V82!"
    src_text = src_text.replace(old_replay, new_replay)

    # 2. Half-shutter (0x100) + AF/AE (0x400) close
    src_text = src_text.replace(
        '"io_run:",\n        "tst r5, #0x1f", "beq do_mt",',
        '"io_run:",\n        "tst r5, #0x500", "bne do_close",\n        "tst r5, #0x1f", "beq do_mt",'
    )
    # 3. Open Gate 4:3 & Cinema 4K toggles + reset
    src_text = src_text.replace(
        '"k_vid:",\n        "tst r5, #0x1", "bne go_home", "tst r5, #0x12", "beq move_6",\n'
        '        "ldr r2, [r3, #%d]" % V2.S_ROW,\n'
        '        "cmp r2, #1", "beq kv_l", "cmp r2, #5", "beq kv_sav", "b do_mt",',
        '"k_vid:",\n        "tst r5, #0x1", "bne go_home", "tst r5, #0x12", "beq move_6",\n'
        '        "ldr r2, [r3, #%d]" % V2.S_ROW,\n'
        '        "cmp r2, #1", "beq kv_l", "cmp r2, #2", "beq kv_og", "cmp r2, #3", "beq kv_c4k", "cmp r2, #5", "beq kv_sav", "b do_mt",\n'
        '        "kv_og:",\n'
        '        "ldrb r2, [r3, #%d]" % S_VID_MODE_B, "cmp r2, #1", "beq kv_m0", "movs r2, #1", "b kv_ms",\n'
        '        "kv_c4k:",\n'
        '        "ldrb r2, [r3, #%d]" % S_VID_MODE_B, "cmp r2, #2", "beq kv_m0", "movs r2, #2", "b kv_ms",\n'
        '        "kv_m0:", "movs r2, #0",\n'
        '        "kv_ms:", "strb r2, [r3, #%d]" % S_VID_MODE_B, f"bl #{VID_APPLY_VA:#x}", "b do_rd",'
    ).replace(
        '"strb r2, [r3, #%d]" % S_OVL_REC_B,',
        '"strb r2, [r3, #%d]" % S_OVL_REC_B, "strb r2, [r3, #%d]" % S_VID_MODE_B,'
    ).replace(
        '[KEY_TARGET, ERASE_VA, ERASE_VA, VIS_REAP_VA, VIS_REAP_VA, REDRAW_VA, REDRAW_VA,\n'
        '         AE_NIGHT_VA, AE_NIGHT_VA, AE_NIGHT_VA, VID_APPLY_VA, VID_APPLY_VA, VID_APPLY_VA,\n'
        '         AE_NIGHT_VA, REDRAW_VA, ERASE_VA, VIS_REAP_VA]',
        '[KEY_TARGET, ERASE_VA, ERASE_VA, VIS_REAP_VA, VIS_REAP_VA, REDRAW_VA, REDRAW_VA,\n'
        '         AE_NIGHT_VA, AE_NIGHT_VA, AE_NIGHT_VA, VID_APPLY_VA, VID_APPLY_VA, VID_APPLY_VA, VID_APPLY_VA,\n'
        '         AE_NIGHT_VA, REDRAW_VA, ERASE_VA, VIS_REAP_VA]'
    )
    # 4. Clear S_LUT2_STR_B = 0 when starting ColorChecker test
    old_kt = '"movs r2, #0", "strb r2, [r3, #%d]" % S_TEST_TAKEN_B,'
    new_kt = '"movs r2, #0", "strb r2, [r3, #%d]" % S_TEST_TAKEN_B, "strb r2, [r3, #%d]" % S_LUT2_STR_B,'
    assert old_kt in src_text
    src_text = src_text.replace(old_kt, new_kt)

    # 5. Swallow ALL dials: Bank-1 virtual dial bits 0xFF (KEY_STATE+0x10..+0x1C) + raw deltas (+0x3d..+0x42)
    old_mt = '"mt_lp:", "ldr r2, [r4]", "bic r2, r2, r6", "str r2, [r4], #4", "subs r1, #1", "bne mt_lp",'
    new_mt = (
        '"mt_lp:", "ldr r2, [r4]", "bic r2, r2, r6", "str r2, [r4], #4", "subs r1, #1", "bne mt_lp",\n'
        '        "movs r1, #0",\n'
        '        "mt_d:", "ldr r2, [r4, r1]", "bic r2, r2, #0xff", "str r2, [r4, r1]", "adds r1, #4", "cmp r1, #16", "bne mt_d",\n'
        '        "movs r2, #0", "strb.w r2, [r4, #0x2d]", "strh.w r2, [r4, #0x2e]", "strh.w r2, [r4, #0x30]", "strb.w r2, [r4, #0x32]",'
    )
    assert old_mt in src_text
    src_text = src_text.replace(old_mt, new_mt)

    # 6. Compact bump_cfg_gen + 0x400
    assert BG_SESSION_DIRTY_VA == BG_CFG_GEN_VA + 0x10
    old_bump = (
        '*S.mm("r6", BG_CFG_GEN_VA), "ldr r7, [r6]", "adds r7, #1", "str r7, [r6]",\n'
        '            *S.mm("r6", BG_SESSION_DIRTY_VA), "movs r7, #1", "str r7, [r6]",'
    )
    new_bump = (
        '*S.mm("r6", BG_CFG_GEN_VA), "ldr r7, [r6]", "adds r7, #1", "str r7, [r6]",\n'
        '            "movs r7, #1", "str r7, [r6, #0x10]",'
    )
    assert old_bump in src_text
    src_text = src_text.replace(old_bump, new_bump)
    src_text = src_text.replace('*S.mm("r7", 0x400)', '"mov.w r7, #0x400"')

    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_key_stub_v82"]()


def build_v98_strings_and_font() -> tuple[bytes, bytes, bytes, dict[str, int], int]:
    str_src = inspect.getsource(V96.build_v96_strings_and_font)
    str_src = str_src.replace('"NOVA V9.6"', '"NOVA V9.8"')
    ns = dict(globals())
    exec(str_src, ns)
    return ns["build_v96_strings_and_font"]()


def _sync_vas() -> None:
    V97._sync_vas()
    for name in ("INST_VA", "FS_WRITE_VA", "CFG_READ_VA", "SYNC_VA", "HELPER_VA",
                 "PATH_LOG_VA", "PATH_CFG_VA", "PATH_LUTS_VA", "TRAMP_VA", "SWAP_VA", "TEXT_VA",
                 "TOGGLE_VA", "FMT_U32_VA", "DRAW_VA", "BG_TASK_VA", "REDRAW_VA", "ERASE_VA",
                 "VID_APPLY_VA", "TOUCH_HOOK_VA", "AE_NIGHT_VA", "LIVE_TRAMP_VA", "STILL_TRAMP_VA",
                 "LUT_STUB_VA", "KEY_STUB_VA", "VIS_HOOK_VA", "VIS_REAP_VA", "LUT_READ_VA",
                 "WIDTH_VA", "DATA_VA", "FONT_VA", "ID_LUT_VA", "FILMS_VA", "WORK_LUT_VA",
                 "STOCK_BUF_VA", "PLUGIN_SIZE", "STATE_MAGIC", "STATE_BYTES", "CFG_MAGIC",
                 "SW30_MASK", "DATA_MAX", "FONT_MAX", "S_OVL_REC_B", "S_VID_MODE_B",
                 "BG_SESSION_DIRTY_VA", "REC_STATE_VA", "CAM_MODE_VA"):
        for mod in (V2, V3, V31, V34, V35, V40, V41, V42, V50, V60, V61, V70, V73, V80, V81, V82, V83, V84, V85, V86, V87, V88, V89, V90, V91, V92, V93, V94, V95, V96, V97):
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

    widths, font_bytes, data_sec, sym, n_glyphs = build_v98_strings_and_font()

    parts = [
        ("installer_v96", V96.build_installer_v96(new_key, new_fb, new_live, new_still, new_vis, new_touch), INST_OFF, INST_MAX),
        ("fs_write", V2.build_fs_write(), FS_WRITE_OFF, FS_WRITE_MAX),
        ("cfg_read_v98", V73.build_cfg_read_v73(), CFG_READ_OFF, CFG_READ_MAX),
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
        ("live_tramp", V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt98"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st98"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub_v97", V97.build_lut_stub_v97(sym), LUT_STUB_OFF, LUT_STUB_MAX),
        ("key_stub_v98", build_key_stub_v98(), KEY_STUB_OFF, KEY_STUB_MAX),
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
        "version": "v9.8-zh", "path": OUT, "size": len(img), "sha256": sha,
        "plugin_load": hex(PLUGIN_LOAD), "state_va": hex(STATE_VA),
        "state_magic": hex(STATE_MAGIC), "glyphs": n_glyphs,
        "budget": budget,
    }
    with open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8") as fp:
        json.dump(meta, fp, indent=2, ensure_ascii=False)
    print(f"BUILT NOVA v9.8 ZH (Clean 1-Press MENU Replay + All v9.7 Fixes): {OUT} ({len(img)} B) glyphs={n_glyphs} sha256={sha}")
    b = budget["key_stub_v98"]
    print(f"  key_stub_v98    : {b['len']:5d}/{b['max']:5d} (free {b['free']:5d})")


if __name__ == "__main__":
    main()
