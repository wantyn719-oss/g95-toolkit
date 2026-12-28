#!/usr/bin/env python3
"""G95 NOVA v9.7 — Complete Front/Rear Dial Isolation (Bank 1 0xFF) + 60-Frame ColorChecker Cooldown.

Builds on hardware-verified v9.6 (fbce6d89 — Cinema 4K 4096x2160 in-camera playback PASS,
Touchscreen mute PASS, Playback overlay auto-hide PASS, Stock-color preset display PASS):
  1. Complete Front/Rear Command Dial Mute (key_stub_v97):
     - Disassembly of 0x0426FFA0..0x04270034 proved G95 ALSO maps all 4 rotary dials to
       virtual button bits 0x000000FF in Button Bank 1 (KEY_STATE +0x10, +0x14, +0x18, +0x1C)!
     - Clears bits 0xFF across KEY_STATE +0x10..+0x1C AND zeroes raw dial deltas at
       KEY_STATE +0x3d/+0x3f/+0x40/+0x41/+0x42 inside do_mt:, eliminating all dial leaks
       into Stock MENU and Live View AF box while NOVA menu is open.
  2. One-Click ColorChecker 60-Frame Cooldown (lut_stub_v97):
     - Hardware 26-shot test on v9.6 (15-frame cooldown) revealed G95 fires a 2nd still_hook
       burst ~0.3s after capture during RAW+JPG development, advancing +2 per shot (13 shots).
     - Increases cooldown from 15 -> 60 live-view frames (~1.0s) so both RAW+JPG bursts are
       absorbed cleanly and 25 shutter presses map 1-to-1 to Stock + all 24 Film LUTs.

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

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v9_7_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
PLUGIN_LOAD = V96.PLUGIN_LOAD
HOLD_SCANS, SW30_MASK, MUTE_MASK = V96.HOLD_SCANS, V96.SW30_MASK, V96.MUTE_MASK
TOUCH_SITE, TOUCH_ORIG, TOUCH_TARGET = V96.TOUCH_SITE, V96.TOUCH_ORIG, V96.TOUCH_TARGET
C4K_TBL1_VA, C4K_TBL2_VA = V96.C4K_TBL1_VA, V96.C4K_TBL2_VA
CAM_MODE_VA, REC_STATE_VA = V96.CAM_MODE_VA, V96.REC_STATE_VA
DCACHE_CLEAN_INV = V96.DCACHE_CLEAN_INV
CAP_ASP_SITE, CAP_ASP_ORIG, CAP_ASP_OG43 = V96.CAP_ASP_SITE, V96.CAP_ASP_ORIG, V96.CAP_ASP_OG43
CAP_WIN_SITE, CAP_WIN_STOCK, CAP_WIN_OG43, CAP_WIN_C4K = (
    V96.CAP_WIN_SITE, V96.CAP_WIN_STOCK, V96.CAP_WIN_OG43, V96.CAP_WIN_C4K)
ENC_RES_SITE, ENC_RES_STOCK, ENC_RES_OG43, ENC_RES_C4K = (
    V96.ENC_RES_SITE, V96.ENC_RES_STOCK, V96.ENC_RES_OG43, V96.ENC_RES_C4K)
MENU_ON_VA = V96.MENU_ON_VA
Q23_ROW_VA, Q23_TAG_U32 = V96.Q23_ROW_VA, V96.Q23_TAG_U32
Q23_CLS_STOCK, Q23_ENG_STOCK = V96.Q23_CLS_STOCK, V96.Q23_ENG_STOCK
Q23_CLS_OG43, Q23_ENG_OG43 = V96.Q23_CLS_OG43, V96.Q23_ENG_OG43
Q23_CLS_C4K, Q23_ENG_C4K = V96.Q23_CLS_C4K, V96.Q23_ENG_C4K
AE_SELF_PTR, COL_REC_RED = V96.AE_SELF_PTR, V96.COL_REC_RED
CAMINFO_NVRAM_VA, SHUTTER_BUF_VA = V96.CAMINFO_NVRAM_VA, V96.SHUTTER_BUF_VA
ACRE_TSK, DLY_TSK, CARD_PRESENT_FN = V96.ACRE_TSK, V96.DLY_TSK, V96.CARD_PRESENT_FN
TASK_PTR_ARR, THRD_MAGIC = V96.TASK_PTR_ARR, V96.THRD_MAGIC
MTX_STATE_VA, MTX_TABLE_A_VA, MTX_TABLE_B_VA = V96.MTX_STATE_VA, V96.MTX_TABLE_A_VA, V96.MTX_TABLE_B_VA
NIGHT_ORIG_VA, NIGHT_SAVED_VA = V96.NIGHT_ORIG_VA, V96.NIGHT_SAVED_VA
AE_ENTRY_VA, AE_FLASH1_VA, AE_FLASH2_VA = V96.AE_ENTRY_VA, V96.AE_FLASH1_VA, V96.AE_FLASH2_VA
PRESETS_VA, PRE_CAP_VA, PRE_SCROLL_VA, PRE_SEL_VA = (
    V96.PRESETS_VA, V96.PRE_CAP_VA, V96.PRE_SCROLL_VA, V96.PRE_SEL_VA)
MAX_PRESETS, CFG_BYTES, CFG_VER = V96.MAX_PRESETS, V96.CFG_BYTES, V96.CFG_VER
BG_CTSK_VA, BG_TASK_ID_VA, BG_SAVES_VA, BG_LAST_KEY_VA = (
    V96.BG_CTSK_VA, V96.BG_TASK_ID_VA, V96.BG_SAVES_VA, V96.BG_LAST_KEY_VA)
BG_CFG_GEN_VA, BG_SAVED_GEN_VA, BG_UI_REQ_GEN_VA, BG_UI_SEEN_GEN_VA = (
    V96.BG_CFG_GEN_VA, V96.BG_SAVED_GEN_VA, V96.BG_UI_REQ_GEN_VA, V96.BG_UI_SEEN_GEN_VA)
BG_SESSION_DIRTY_VA = V96.BG_SESSION_DIRTY_VA
BG_STACK_VA, BG_STACK_SIZE = V96.BG_STACK_VA, V96.BG_STACK_SIZE
WORK_LUT_VA, LUT2_TMP_VA, STOCK_BUF_VA = V96.WORK_LUT_VA, V96.LUT2_TMP_VA, V96.STOCK_BUF_VA
S_BG_TID, S_BG_TICKS, S_BG_SAVES = V96.S_BG_TID, V96.S_BG_TICKS, V96.S_BG_SAVES
KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = V96.KEY_SITE, V96.KEY_ORIG, V96.KEY_TARGET, V96.KEY_STATE
FUNNEL_SITE, FUNNEL_ORIG, FUNNEL_CONT, SCREEN_CTX, EGL_WAIT_CLIENT = (
    V96.FUNNEL_SITE, V96.FUNNEL_ORIG, V96.FUNNEL_CONT, V96.SCREEN_CTX, V96.EGL_WAIT_CLIENT)
LIVE_HOOK, LIVE_ORIG, LIVE_STALE = V96.LIVE_HOOK, V96.LIVE_ORIG, V96.LIVE_STALE
STILL_HOOK, STILL_ORIG, STILL_STALE, LUT_ORIG_RT = (
    V96.STILL_HOOK, V96.STILL_ORIG, V96.STILL_STALE, V96.LUT_ORIG_RT)
VIS_SITE, VIS_ORIG, VIS_APPLY, VIS_REAPPLY, LOCK13_ACQ, LOCK13_REL = (
    V96.VIS_SITE, V96.VIS_ORIG, V96.VIS_APPLY, V96.VIS_REAPPLY, V96.LOCK13_ACQ, V96.LOCK13_REL)
REC_LIMIT_SITE, REC_LIMIT_ORIG, REC_LIMIT_PATCH = (
    V96.REC_LIMIT_SITE, V96.REC_LIMIT_ORIG, V96.REC_LIMIT_PATCH)
FS_PARSE, FS_OPEN, FS_READ, FS_WRITE, FS_CLOSE, FS_FLUSH, DCACHE_CLEAN = (
    V96.FS_PARSE, V96.FS_OPEN, V96.FS_READ, V96.FS_WRITE, V96.FS_CLOSE, V96.FS_FLUSH, V96.DCACHE_CLEAN)
LOWBUF, GUARD_VA, STATE_VA = V96.LOWBUF, V96.GUARD_VA, V96.STATE_VA
STATE_MAGIC = 0x4E563937                                          # 'NV97'
CFG_MAGIC, CFG_XOR, STATE_BYTES, PATH_LUTS = V96.CFG_MAGIC, V96.CFG_XOR, V96.STATE_BYTES, V96.PATH_LUTS
S_TRIG, S_HOLD, S_REPLAY, S_REPLAY_KEY, S_PREV_RAW, S_VIS_HITS, S_HOME_ROW = (
    V96.S_TRIG, V96.S_HOLD, V96.S_REPLAY, V96.S_REPLAY_KEY, V96.S_PREV_RAW,
    V96.S_VIS_HITS, V96.S_HOME_ROW)
S_PRE_RET_B, S_TEST_STEP_B, S_TEST_TAKEN_B, S_EXT_LUTS_B = (
    V96.S_PRE_RET_B, V96.S_TEST_STEP_B, V96.S_TEST_TAKEN_B, V96.S_EXT_LUTS_B)
S_LUT2_FILM_B, S_LUT2_STR_B, S_PICK_TGT_B, S_OVL_GUIDE_B, S_OVL_SAFE_B = (
    V96.S_LUT2_FILM_B, V96.S_LUT2_STR_B, V96.S_PICK_TGT_B, V96.S_OVL_GUIDE_B, V96.S_OVL_SAFE_B)
S_NIGHT_LVL_B, S_AE_MINSS_B, S_AE_ISO_B, S_OVL_REC_B, S_VID_MODE_B = (
    V96.S_NIGHT_LVL_B, V96.S_AE_MINSS_B, V96.S_AE_ISO_B, V96.S_OVL_REC_B, V96.S_VID_MODE_B)

INST_OFF, INST_MAX = V96.INST_OFF, V96.INST_MAX
FS_WRITE_OFF, FS_WRITE_MAX = V96.FS_WRITE_OFF, V96.FS_WRITE_MAX
CFG_READ_OFF, CFG_READ_MAX = V96.CFG_READ_OFF, V96.CFG_READ_MAX
SYNC_OFF, SYNC_MAX = V96.SYNC_OFF, V96.SYNC_MAX
HELPER_OFF, HELPER_MAX = V96.HELPER_OFF, V96.HELPER_MAX
PATHS_OFF, PATHS_MAX = V96.PATHS_OFF, V96.PATHS_MAX
TRAMP_OFF, TRAMP_MAX = V96.TRAMP_OFF, V96.TRAMP_MAX
SWAP_OFF, SWAP_MAX = V96.SWAP_OFF, V96.SWAP_MAX
TEXT_OFF, TEXT_MAX = V96.TEXT_OFF, V96.TEXT_MAX
TOGGLE_OFF, TOGGLE_MAX = V96.TOGGLE_OFF, V96.TOGGLE_MAX
FMT_U32_OFF, FMT_U32_MAX = V96.FMT_U32_OFF, V96.FMT_U32_MAX
DRAW_OFF, DRAW_MAX = V96.DRAW_OFF, V96.DRAW_MAX
BG_TASK_OFF, BG_TASK_MAX = V96.BG_TASK_OFF, V96.BG_TASK_MAX
REDRAW_OFF, REDRAW_MAX = V96.REDRAW_OFF, V96.REDRAW_MAX
ERASE_OFF, ERASE_MAX = V96.ERASE_OFF, V96.ERASE_MAX
VID_APPLY_OFF, VID_APPLY_MAX = V96.VID_APPLY_OFF, V96.VID_APPLY_MAX
TOUCH_HOOK_OFF, TOUCH_HOOK_MAX = V96.TOUCH_HOOK_OFF, V96.TOUCH_HOOK_MAX
AE_NIGHT_OFF, AE_NIGHT_MAX = V96.AE_NIGHT_OFF, V96.AE_NIGHT_MAX
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = V96.LIVE_TRAMP_OFF, V96.LIVE_TRAMP_MAX
STILL_TRAMP_OFF, STILL_TRAMP_MAX = V96.STILL_TRAMP_OFF, V96.STILL_TRAMP_MAX
LUT_STUB_OFF, LUT_STUB_MAX = V96.LUT_STUB_OFF, V96.LUT_STUB_MAX
KEY_STUB_OFF, KEY_STUB_MAX = V96.KEY_STUB_OFF, V96.KEY_STUB_MAX
VIS_HOOK_OFF, VIS_HOOK_MAX = V96.VIS_HOOK_OFF, V96.VIS_HOOK_MAX
VIS_REAP_OFF, VIS_REAP_MAX = V96.VIS_REAP_OFF, V96.VIS_REAP_MAX
LUT_READ_OFF, LUT_READ_MAX = V96.LUT_READ_OFF, V96.LUT_READ_MAX
WIDTH_OFF, WIDTH_MAX = V96.WIDTH_OFF, V96.WIDTH_MAX
DATA_OFF, DATA_MAX = V96.DATA_OFF, V96.DATA_MAX
FONT_OFF, FONT_MAX = V96.FONT_OFF, V96.FONT_MAX
ID_LUT_OFF = V96.ID_LUT_OFF
TABLE_BYTES, FILM_COUNT, FILMS_OFF, PLUGIN_SIZE, SECTION_BYTES = (
    V96.TABLE_BYTES, V96.FILM_COUNT, V96.FILMS_OFF, V96.PLUGIN_SIZE, V96.SECTION_BYTES)

INST_VA, FS_WRITE_VA, CFG_READ_VA, SYNC_VA = V96.INST_VA, V96.FS_WRITE_VA, V96.CFG_READ_VA, V96.SYNC_VA
HELPER_VA, PATH_LOG_VA, PATH_CFG_VA, PATH_LUTS_VA = (
    V96.HELPER_VA, V96.PATH_LOG_VA, V96.PATH_CFG_VA, V96.PATH_LUTS_VA)
TRAMP_VA, SWAP_VA, TEXT_VA, TOGGLE_VA, FMT_U32_VA = (
    V96.TRAMP_VA, V96.SWAP_VA, V96.TEXT_VA, V96.TOGGLE_VA, V96.FMT_U32_VA)
DRAW_VA, BG_TASK_VA, REDRAW_VA, ERASE_VA = V96.DRAW_VA, V96.BG_TASK_VA, V96.REDRAW_VA, V96.ERASE_VA
VID_APPLY_VA, TOUCH_HOOK_VA, AE_NIGHT_VA = V96.VID_APPLY_VA, V96.TOUCH_HOOK_VA, V96.AE_NIGHT_VA
LIVE_TRAMP_VA, STILL_TRAMP_VA, LUT_STUB_VA, KEY_STUB_VA = (
    V96.LIVE_TRAMP_VA, V96.STILL_TRAMP_VA, V96.LUT_STUB_VA, V96.KEY_STUB_VA)
VIS_HOOK_VA, VIS_REAP_VA, LUT_READ_VA = V96.VIS_HOOK_VA, V96.VIS_REAP_VA, V96.LUT_READ_VA
WIDTH_VA, DATA_VA, FONT_VA, ID_LUT_VA, FILMS_VA = (
    V96.WIDTH_VA, V96.DATA_VA, V96.FONT_VA, V96.ID_LUT_VA, V96.FILMS_VA)
VIEW_W, VIEW_H, PANEL_STRIDE, ERASE_BYTES, FTR_TXT_Y = (
    V96.VIEW_W, V96.VIEW_H, V96.PANEL_STRIDE, V96.ERASE_BYTES, V96.FTR_TXT_Y)


def build_lut_stub_v97(sym: dict[str, int]) -> bytes:
    """v9.7 Shared LUT stub: 60-frame (~1.0s) live-view cooldown absorbs both RAW+JPG bursts cleanly."""
    src_text = inspect.getsource(V96.build_lut_stub_v96)
    old = '"movs r3, #15"'
    new = '"movs r3, #60"'
    assert old in src_text
    src_text = src_text.replace(old, new, 1)
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_lut_stub_v96"](sym)


def build_key_stub_v97() -> bytes:
    """v9.7 Key Handler: clears Bank-1 virtual dial bits (0xFF on KEY_STATE+0x10..+0x1C) + raw dial deltas (+0x3d..+0x42)."""
    src_text = inspect.getsource(V82.build_key_stub_v82)
    # 1. Half-shutter (0x100) + AF/AE (0x400) close
    src_text = src_text.replace(
        '"io_run:",\n        "tst r5, #0x1f", "beq do_mt",',
        '"io_run:",\n        "tst r5, #0x500", "bne do_close",\n        "tst r5, #0x1f", "beq do_mt",'
    )
    # 2. Open Gate 4:3 & Cinema 4K toggles + reset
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
    # 3. Clear S_LUT2_STR_B = 0 when starting ColorChecker test
    old_kt = '"movs r2, #0", "strb r2, [r3, #%d]" % S_TEST_TAKEN_B,'
    new_kt = '"movs r2, #0", "strb r2, [r3, #%d]" % S_TEST_TAKEN_B, "strb r2, [r3, #%d]" % S_LUT2_STR_B,'
    assert old_kt in src_text
    src_text = src_text.replace(old_kt, new_kt)

    # 4. Swallow ALL dials: Bank-1 virtual dial bits 0xFF (KEY_STATE+0x10..+0x1C) + raw deltas (+0x3d..+0x42)!
    # After mt_lp, r4 == KEY_STATE + 0x10; keep r4 intact for keep-alive at [r4, #0x14]!
    old_mt = '"mt_lp:", "ldr r2, [r4]", "bic r2, r2, r6", "str r2, [r4], #4", "subs r1, #1", "bne mt_lp",'
    new_mt = (
        '"mt_lp:", "ldr r2, [r4]", "bic r2, r2, r6", "str r2, [r4], #4", "subs r1, #1", "bne mt_lp",\n'
        '        "movs r1, #0",\n'
        '        "mt_d:", "ldr r2, [r4, r1]", "bic r2, r2, #0xff", "str r2, [r4, r1]", "adds r1, #4", "cmp r1, #16", "bne mt_d",\n'
        '        "movs r2, #0", "strb.w r2, [r4, #0x2d]", "strh.w r2, [r4, #0x2e]", "strh.w r2, [r4, #0x30]", "strb.w r2, [r4, #0x32]",'
    )
    assert old_mt in src_text
    src_text = src_text.replace(old_mt, new_mt)

    # 5. Compact 24 bytes in key_stub (0x400 + compact bump_cfg_gen -> 4-byte offset from BG_CFG_GEN_VA!)
    # BG_SESSION_DIRTY_VA == BG_CFG_GEN_VA + 0x10 -> single base load saves 8 bytes x 11 = 88 bytes!!
    assert BG_SESSION_DIRTY_VA == BG_CFG_GEN_VA + 0x10, (hex(BG_CFG_GEN_VA), hex(BG_SESSION_DIRTY_VA))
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


def build_v97_strings_and_font() -> tuple[bytes, bytes, bytes, dict[str, int], int]:
    str_src = inspect.getsource(V96.build_v96_strings_and_font)
    str_src = str_src.replace('"NOVA V9.6"', '"NOVA V9.7"')
    ns = dict(globals())
    exec(str_src, ns)
    return ns["build_v96_strings_and_font"]()


def _sync_vas() -> None:
    V96._sync_vas()
    for name in ("INST_VA", "FS_WRITE_VA", "CFG_READ_VA", "SYNC_VA", "HELPER_VA",
                 "PATH_LOG_VA", "PATH_CFG_VA", "PATH_LUTS_VA", "TRAMP_VA", "SWAP_VA", "TEXT_VA",
                 "TOGGLE_VA", "FMT_U32_VA", "DRAW_VA", "BG_TASK_VA", "REDRAW_VA", "ERASE_VA",
                 "VID_APPLY_VA", "TOUCH_HOOK_VA", "AE_NIGHT_VA", "LIVE_TRAMP_VA", "STILL_TRAMP_VA",
                 "LUT_STUB_VA", "KEY_STUB_VA", "VIS_HOOK_VA", "VIS_REAP_VA", "LUT_READ_VA",
                 "WIDTH_VA", "DATA_VA", "FONT_VA", "ID_LUT_VA", "FILMS_VA", "WORK_LUT_VA",
                 "STOCK_BUF_VA", "PLUGIN_SIZE", "STATE_MAGIC", "STATE_BYTES", "CFG_MAGIC",
                 "SW30_MASK", "DATA_MAX", "FONT_MAX", "S_OVL_REC_B", "S_VID_MODE_B",
                 "BG_SESSION_DIRTY_VA", "REC_STATE_VA", "CAM_MODE_VA"):
        for mod in (V2, V3, V31, V34, V35, V40, V41, V42, V50, V60, V61, V70, V73, V80, V81, V82, V83, V84, V85, V86, V87, V88, V89, V90, V91, V92, V93, V94, V95, V96):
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

    widths, font_bytes, data_sec, sym, n_glyphs = build_v97_strings_and_font()

    parts = [
        ("installer_v96", V96.build_installer_v96(new_key, new_fb, new_live, new_still, new_vis, new_touch), INST_OFF, INST_MAX),
        ("fs_write", V2.build_fs_write(), FS_WRITE_OFF, FS_WRITE_MAX),
        ("cfg_read_v97", V73.build_cfg_read_v73(), CFG_READ_OFF, CFG_READ_MAX),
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
        ("live_tramp", V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt97"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st97"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub_v97", build_lut_stub_v97(sym), LUT_STUB_OFF, LUT_STUB_MAX),
        ("key_stub_v97", build_key_stub_v97(), KEY_STUB_OFF, KEY_STUB_MAX),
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
        "version": "v9.7-zh", "path": OUT, "size": len(img), "sha256": sha,
        "plugin_load": hex(PLUGIN_LOAD), "state_va": hex(STATE_VA),
        "state_magic": hex(STATE_MAGIC), "glyphs": n_glyphs,
        "budget": budget,
    }
    with open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8") as fp:
        json.dump(meta, fp, indent=2, ensure_ascii=False)
    print(f"BUILT NOVA v9.7 ZH (Bank-1 Dial Mute + 60f ColorChecker): {OUT} ({len(img)} B) glyphs={n_glyphs} sha256={sha}")
    for k in ("lut_stub_v97", "key_stub_v97"):
        b = budget[k]
        print(f"  {k:16s}: {b['len']:5d}/{b['max']:5d} (free {b['free']:5d})")


if __name__ == "__main__":
    main()
