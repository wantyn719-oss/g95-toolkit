#!/usr/bin/env python3
"""G95 NOVA v8.8 — Full-Height 4:3 Sensor Readout (Mode 4, 5280x3044 -> 4204x2984 @ 23.98p) + Zero-Flicker Overlays.

Upgrades over v8.7:
  1. True Full-Height 4:3 Sensor Readout for Open Gate 4:3 (3328x2496) — eliminates the bottom 336-row
     magenta/green bar AND reduces 4K crop!
     - Direct G95 port of GX80 NOVA expo.c (c24_fw_raw + build_newrec):
       * LVM_MODE_12_VA  (0x846C545C, link 0x0484545C): 0x0B (4K 16:9 2366 rows) <-> 0x04 (4K-Photo 4:3 2984 rows!)
       * LVM_DRVID_12_VA (0x846C5804, link 0x04845804): 0x4000000C <-> 0x40000024 (4:3 sensor drive ID!)
       * TIMING_ROW_B23  (0x846CAFE0, link 0x0484AFE0): (0x0B, 2398, 0x046CAEFC) <-> (0x04, 2398, 0x047C3800 NEWREC!)
       * NEWREC (0x847C3800, 0x3C B) built from REC_4_2997 (0x846C95F4) + H=826, L=861, VD=4090 + NEWSUB (0x047C3840).
       * NEWSUB (0x847C3840, 0x154 B) built from SUB_4_2997 (0x846C934C) + exact 12 RATE_OFFS from SUB_B_2398 (0x846CAD30).
       * Combined with Q23_ROW_VA (0x8446E730 -> 0x06/0x33) & CAP_WIN_SITE (0x84035A64 -> 0xD1DD).
       * 100% RAM-only, fail-closed, recording-guarded, zero-write skip on cold boot, byte-exact restore on OFF!
  2. Restored Zero-Flicker Live Overlays (Guides & 90% Safe Frame) in swap_v88:
     - Removed unverified [UI_SCREEN_VA 0x063931F8] == 0x1001 check that hid Safe Frame in Live View.
     - Keeps verified [MENU_ON_VA 0x05EC3B10] == 0 (auto-hides in stock MENU) + EGL_WAIT_CLIENT (zero flicker!).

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

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v8_8_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
PLUGIN_LOAD = V87.PLUGIN_LOAD
HOLD_SCANS, SW30_MASK, MUTE_MASK = V87.HOLD_SCANS, V87.SW30_MASK, V87.MUTE_MASK

# Verified G95 LVM[12] & Sensor Timing Tables (03_program.bin, 12/12 RATE_OFFS match GX80 expo.c!)
LVM_MODE_12_VA   = A.program_link_to_runtime(0x0484545C)          # 0x846C545C: 0x0B <-> 0x04
LVM_DRVID_12_VA  = A.program_link_to_runtime(0x04845804)          # 0x846C5804: 0x4000000C <-> 0x40000024
TIMING_ROW_B23   = A.program_link_to_runtime(0x0484AFE0)          # 0x846CAFE0: {0x0B, 2398, 0x046CAEFC}
REC_4_2997_VA    = A.program_link_to_runtime(0x048495F4)          # 0x846C95F4 (0x3C B)
SUB_4_2997_VA    = A.program_link_to_runtime(0x0484934C)          # 0x846C934C (0x154 B, 4204x2984 4:3!)
SUB_B_2398_VA    = A.program_link_to_runtime(0x0484AD30)          # 0x846CAD30 (0x154 B, 23.98p rate fields!)
REC_B_2398_CM    = A.runtime_to_program_common(A.program_link_to_runtime(0x0484AEFC))  # 0x046CAEFC
NEWREC_VA        = 0x847C3800                                     # Free bridge RAM (0x3C B, zero collision!)
NEWSUB_VA        = 0x847C3840                                     # Free bridge RAM (0x154 B, ends 0x847C3994!)
NEWREC_CM        = A.runtime_to_postboot_common(NEWREC_VA)        # 0x047C3800
NEWSUB_CM        = A.runtime_to_postboot_common(NEWSUB_VA)        # 0x047C3840
RATE_OFFS        = (0x10, 0x1A, 0x1C, 0x1E, 0x2A, 0x34, 0x46, 0x4A, 0xEA, 0xF4, 0x100, 0x108)

CAP_WIN_SITE, CAP_WIN_STOCK, CAP_WIN_OG43, CAP_WIN_C4K = (
    V87.CAP_WIN_SITE, V87.CAP_WIN_STOCK, V87.CAP_WIN_OG43, V87.CAP_WIN_C4K)
MENU_ON_VA = V87.MENU_ON_VA
Q23_ROW_VA, Q23_TAG_U32 = V87.Q23_ROW_VA, V87.Q23_TAG_U32
Q23_CLS_STOCK, Q23_ENG_STOCK = V87.Q23_CLS_STOCK, V87.Q23_ENG_STOCK
Q23_CLS_OG43, Q23_ENG_OG43 = V87.Q23_CLS_OG43, V87.Q23_ENG_OG43
Q23_CLS_C4K, Q23_ENG_C4K = V87.Q23_CLS_C4K, V87.Q23_ENG_C4K
AE_SELF_PTR, REC_STATE_VA, COL_REC_RED = V87.AE_SELF_PTR, V87.REC_STATE_VA, V87.COL_REC_RED
CAMINFO_NVRAM_VA, SHUTTER_BUF_VA = V87.CAMINFO_NVRAM_VA, V87.SHUTTER_BUF_VA
ACRE_TSK, DLY_TSK, CARD_PRESENT_FN = V87.ACRE_TSK, V87.DLY_TSK, V87.CARD_PRESENT_FN
TASK_PTR_ARR, THRD_MAGIC = V87.TASK_PTR_ARR, V87.THRD_MAGIC
MTX_STATE_VA, MTX_TABLE_A_VA, MTX_TABLE_B_VA = V87.MTX_STATE_VA, V87.MTX_TABLE_A_VA, V87.MTX_TABLE_B_VA
NIGHT_ORIG_VA, NIGHT_SAVED_VA = V87.NIGHT_ORIG_VA, V87.NIGHT_SAVED_VA
AE_ENTRY_VA, AE_FLASH1_VA, AE_FLASH2_VA = V87.AE_ENTRY_VA, V87.AE_FLASH1_VA, V87.AE_FLASH2_VA
PRESETS_VA, PRE_CAP_VA, PRE_SCROLL_VA, PRE_SEL_VA = (
    V87.PRESETS_VA, V87.PRE_CAP_VA, V87.PRE_SCROLL_VA, V87.PRE_SEL_VA)
MAX_PRESETS, CFG_BYTES, CFG_VER = V87.MAX_PRESETS, V87.CFG_BYTES, V87.CFG_VER
BG_CTSK_VA, BG_TASK_ID_VA, BG_SAVES_VA, BG_LAST_KEY_VA = (
    V87.BG_CTSK_VA, V87.BG_TASK_ID_VA, V87.BG_SAVES_VA, V87.BG_LAST_KEY_VA)
BG_CFG_GEN_VA, BG_SAVED_GEN_VA, BG_UI_REQ_GEN_VA, BG_UI_SEEN_GEN_VA = (
    V87.BG_CFG_GEN_VA, V87.BG_SAVED_GEN_VA, V87.BG_UI_REQ_GEN_VA, V87.BG_UI_SEEN_GEN_VA)
BG_SESSION_DIRTY_VA = 0x847C3F40                                  # Non-overlapping! (was 0x847C3F30 = BG_CFG_GEN_VA!)
BG_STACK_VA, BG_STACK_SIZE = V87.BG_STACK_VA, V87.BG_STACK_SIZE
WORK_LUT_VA, LUT2_TMP_VA, STOCK_BUF_VA = V87.WORK_LUT_VA, V87.LUT2_TMP_VA, V87.STOCK_BUF_VA
S_BG_TID, S_BG_TICKS, S_BG_SAVES = V87.S_BG_TID, V87.S_BG_TICKS, V87.S_BG_SAVES
KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = V87.KEY_SITE, V87.KEY_ORIG, V87.KEY_TARGET, V87.KEY_STATE
FUNNEL_SITE, FUNNEL_ORIG, FUNNEL_CONT, SCREEN_CTX, EGL_WAIT_CLIENT = (
    V87.FUNNEL_SITE, V87.FUNNEL_ORIG, V87.FUNNEL_CONT, V87.SCREEN_CTX, V87.EGL_WAIT_CLIENT)
LIVE_HOOK, LIVE_ORIG, LIVE_STALE = V87.LIVE_HOOK, V87.LIVE_ORIG, V87.LIVE_STALE
STILL_HOOK, STILL_ORIG, STILL_STALE, LUT_ORIG_RT = (
    V87.STILL_HOOK, V87.STILL_ORIG, V87.STILL_STALE, V87.LUT_ORIG_RT)
VIS_SITE, VIS_ORIG, VIS_APPLY, VIS_REAPPLY, LOCK13_ACQ, LOCK13_REL = (
    V87.VIS_SITE, V87.VIS_ORIG, V87.VIS_APPLY, V87.VIS_REAPPLY, V87.LOCK13_ACQ, V87.LOCK13_REL)
REC_LIMIT_SITE, REC_LIMIT_ORIG, REC_LIMIT_PATCH = (
    V87.REC_LIMIT_SITE, V87.REC_LIMIT_ORIG, V87.REC_LIMIT_PATCH)
FS_PARSE, FS_OPEN, FS_READ, FS_WRITE, FS_CLOSE, FS_FLUSH, DCACHE_CLEAN = (
    V87.FS_PARSE, V87.FS_OPEN, V87.FS_READ, V87.FS_WRITE, V87.FS_CLOSE, V87.FS_FLUSH, V87.DCACHE_CLEAN)
LOWBUF, GUARD_VA, STATE_VA = V87.LOWBUF, V87.GUARD_VA, V87.STATE_VA
STATE_MAGIC = 0x4E563838                                          # 'NV88'
CFG_MAGIC, CFG_XOR, STATE_BYTES, PATH_LUTS = V87.CFG_MAGIC, V87.CFG_XOR, V87.STATE_BYTES, V87.PATH_LUTS
S_TRIG, S_HOLD, S_REPLAY, S_REPLAY_KEY, S_PREV_RAW, S_VIS_HITS, S_HOME_ROW = (
    V87.S_TRIG, V87.S_HOLD, V87.S_REPLAY, V87.S_REPLAY_KEY, V87.S_PREV_RAW,
    V87.S_VIS_HITS, V87.S_HOME_ROW)
S_PRE_RET_B, S_TEST_STEP_B, S_TEST_TAKEN_B, S_EXT_LUTS_B = (
    V87.S_PRE_RET_B, V87.S_TEST_STEP_B, V87.S_TEST_TAKEN_B, V87.S_EXT_LUTS_B)
S_LUT2_FILM_B, S_LUT2_STR_B, S_PICK_TGT_B, S_OVL_GUIDE_B, S_OVL_SAFE_B = (
    V87.S_LUT2_FILM_B, V87.S_LUT2_STR_B, V87.S_PICK_TGT_B, V87.S_OVL_GUIDE_B, V87.S_OVL_SAFE_B)
S_NIGHT_LVL_B, S_AE_MINSS_B, S_AE_ISO_B, S_OVL_REC_B, S_VID_MODE_B = (
    V87.S_NIGHT_LVL_B, V87.S_AE_MINSS_B, V87.S_AE_ISO_B, V87.S_OVL_REC_B, V87.S_VID_MODE_B)

# ---- v8.8 Section Layout (borrow 0xE0 B from LUT_STUB's 228 B slack for full-height sensor readout in vid_apply!) ----
INST_OFF, INST_MAX = V87.INST_OFF, V87.INST_MAX
FS_WRITE_OFF, FS_WRITE_MAX = V87.FS_WRITE_OFF, V87.FS_WRITE_MAX
CFG_READ_OFF, CFG_READ_MAX = V87.CFG_READ_OFF, V87.CFG_READ_MAX
SYNC_OFF, SYNC_MAX = V87.SYNC_OFF, V87.SYNC_MAX
HELPER_OFF, HELPER_MAX = V87.HELPER_OFF, V87.HELPER_MAX
PATHS_OFF, PATHS_MAX = V87.PATHS_OFF, V87.PATHS_MAX
TRAMP_OFF, TRAMP_MAX = V87.TRAMP_OFF, V87.TRAMP_MAX
SWAP_OFF, SWAP_MAX = V87.SWAP_OFF, 0x04D8                         # 1,240 B (actual ~1,216 B, ends 0x0B38)
TEXT_OFF, TEXT_MAX = 0x0B38, 0x0088                               # 136 B (actual 130 B, ends 0x0BC0)
TOGGLE_OFF, TOGGLE_MAX = 0x0BC0, 0x0070                           # 112 B (actual 106 B, ends 0x0C30)
FMT_U32_OFF, FMT_U32_MAX = 0x0C30, 0x0060                         # 96 B (actual 88 B, ends 0x0C90)
DRAW_OFF, DRAW_MAX = 0x0C90, 0x14A8                               # 5,288 B (exact, ends 0x2138)
BG_TASK_OFF, BG_TASK_MAX = 0x2138, 0x0180                         # 384 B (actual 376 B, ends 0x22B8)
REDRAW_OFF, REDRAW_MAX = 0x22B8, 0x00D0                           # 208 B (actual 200 B, ends 0x2388)
ERASE_OFF, ERASE_MAX = 0x2388, 0x00D8                             # 216 B (actual 212 B, ends 0x2460)
VID_APPLY_OFF, VID_APPLY_MAX = 0x2460, 0x0298                     # 664 B (actual 632 B, ends 0x26F8!)
AE_NIGHT_OFF, AE_NIGHT_MAX = 0x26F8, 0x01AC                       # 428 B (actual 420 B, ends 0x28A4)
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = 0x28A4, 0x001C                   # 28 B
STILL_TRAMP_OFF, STILL_TRAMP_MAX = 0x28C0, 0x0020                 # 32 B (ends 0x28E0)
LUT_STUB_OFF, LUT_STUB_MAX = 0x28E0, 0x0460                       # 1,120 B (actual 1,116 B, ends 0x2D40!)
KEY_STUB_OFF, KEY_STUB_MAX = V87.KEY_STUB_OFF, V87.KEY_STUB_MAX
VIS_HOOK_OFF, VIS_HOOK_MAX = V87.VIS_HOOK_OFF, V87.VIS_HOOK_MAX
VIS_REAP_OFF, VIS_REAP_MAX = V87.VIS_REAP_OFF, V87.VIS_REAP_MAX
LUT_READ_OFF, LUT_READ_MAX = V87.LUT_READ_OFF, V87.LUT_READ_MAX
WIDTH_OFF, WIDTH_MAX = V87.WIDTH_OFF, V87.WIDTH_MAX
DATA_OFF, DATA_MAX = V87.DATA_OFF, V87.DATA_MAX
FONT_OFF, FONT_MAX = V87.FONT_OFF, V87.FONT_MAX
ID_LUT_OFF = V87.ID_LUT_OFF
TABLE_BYTES, FILM_COUNT, FILMS_OFF, PLUGIN_SIZE, SECTION_BYTES = (
    V87.TABLE_BYTES, V87.FILM_COUNT, V87.FILMS_OFF, V87.PLUGIN_SIZE, V87.SECTION_BYTES)

INST_VA, FS_WRITE_VA, CFG_READ_VA, SYNC_VA = V87.INST_VA, V87.FS_WRITE_VA, V87.CFG_READ_VA, V87.SYNC_VA
HELPER_VA, PATH_LOG_VA, PATH_CFG_VA, PATH_LUTS_VA = (
    V87.HELPER_VA, V87.PATH_LOG_VA, V87.PATH_CFG_VA, V87.PATH_LUTS_VA)
TRAMP_VA, SWAP_VA = V87.TRAMP_VA, PLUGIN_LOAD + SWAP_OFF
TEXT_VA, TOGGLE_VA, FMT_U32_VA = PLUGIN_LOAD + TEXT_OFF, PLUGIN_LOAD + TOGGLE_OFF, PLUGIN_LOAD + FMT_U32_OFF
DRAW_VA, BG_TASK_VA, REDRAW_VA, ERASE_VA = (
    PLUGIN_LOAD + DRAW_OFF, PLUGIN_LOAD + BG_TASK_OFF, PLUGIN_LOAD + REDRAW_OFF, PLUGIN_LOAD + ERASE_OFF)
VID_APPLY_VA, AE_NIGHT_VA = PLUGIN_LOAD + VID_APPLY_OFF, PLUGIN_LOAD + AE_NIGHT_OFF
LIVE_TRAMP_VA, STILL_TRAMP_VA = PLUGIN_LOAD + LIVE_TRAMP_OFF, PLUGIN_LOAD + STILL_TRAMP_OFF
LUT_STUB_VA, KEY_STUB_VA = PLUGIN_LOAD + LUT_STUB_OFF, V87.KEY_STUB_VA
VIS_HOOK_VA, VIS_REAP_VA, LUT_READ_VA = V87.VIS_HOOK_VA, V87.VIS_REAP_VA, V87.LUT_READ_VA
WIDTH_VA, DATA_VA, FONT_VA, ID_LUT_VA, FILMS_VA = (
    V87.WIDTH_VA, V87.DATA_VA, V87.FONT_VA, V87.ID_LUT_VA, V87.FILMS_VA)
VIEW_W, VIEW_H, PANEL_STRIDE, ERASE_BYTES, FTR_TXT_Y = (
    V87.VIEW_W, V87.VIEW_H, V87.PANEL_STRIDE, V87.ERASE_BYTES, V87.FTR_TXT_Y)


def build_swap_v88() -> bytes:
    """v8.8 Swap Hook:
    - Menu OPEN: 100% identical to hardware-verified v7.3/v8.5/v8.6!
    - Menu CLOSED overlays:
      1. Auto-hides in stock menu ([MENU_ON_VA 0x05EC3B10] != 0) — NO broken UI_SCREEN_VA check!
      2. Calls EGL_WAIT_CLIENT before CPU drawing onto the back buffer -> zero flicker!
    """
    src_text = inspect.getsource(V85.build_swap_v85)
    src_text = src_text.replace(
        '"ldrh r2, [r7, #0x0e]", "cmp r2, #0", "beq sw_b0", "mov r8, r11", "b sw_b1",',
        '*S.mm("r0", MENU_ON_VA), "ldr r0, [r0]", "cmp r0, #0", "bne sw_no",\n'
        '        f"bl #{EGL_WAIT_CLIENT:#x}",\n'
        '        "ldrh r2, [r7, #0x0e]", "cmp r2, #0", "bne sw_b0", "mov r8, r11", "b sw_b1",'
    ).replace(
        'return S.fix_external_bls(S.assemble(src, SWAP_VA, "swap_v85"), SWAP_VA, [EGL_WAIT_CLIENT])',
        'return S.fix_external_bls(S.assemble(src, SWAP_VA, "swap_v88"), SWAP_VA, [EGL_WAIT_CLIENT, EGL_WAIT_CLIENT])'
    )
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_swap_v85"]()


def build_vid_apply_v88() -> bytes:
    """v8.8 Fail-Closed Video Apply (compact, r6=DCACHE_CLEAN):
    1. 29:59 recording timer (0x84C35A8C: 0xD301 <-> 0xE001).
    2. Q23 RAM Row (0x8446E730): +0x20/+0x2C/+0x30 -> 3328x2496 (0x33) or 4096x2160 (0x1C) or stock (0x31).
    3. 4K Capture-Window Branch (CAP_WIN_SITE 0x84035A64): 0xD1DD (4:3) / 0xD1F5 (C4K) / 0xD1E9 (stock).
    4. Full-Height 4:3 Sensor Readout (LVM[12] mode 0x0B -> 0x04, drive_id 0x4000000C -> 0x40000024,
       TIMING_ROW_B23 -> NEWREC/NEWSUB 4204x2984 @ 23.98p H=826/L=861/VD=4090)!
    """
    src = [
        "push {r3-r7, lr}",
        *S.mm("r5", STATE_VA),
        *S.mm("r6", DCACHE_CLEAN),                                # ARM callee-saved pointer!
        # ---- 1. 29:59 recording limit ----
        *S.mm("r4", REC_LIMIT_SITE),
        "ldrh r0, [r4]",
        *S.mm("r1", REC_LIMIT_ORIG), "cmp r0, r1", "beq lim_ok",
        *S.mm("r2", REC_LIMIT_PATCH), "cmp r0, r2", "bne lim_skip",
        "lim_ok:",
        "ldr r3, [r5, #%d]" % V2.S_VID_UNLIM, "cmp r3, #0", "beq lim_orig",
        *S.mm("r2", REC_LIMIT_PATCH), "b lim_chk",
        "lim_orig:",
        *S.mm("r2", REC_LIMIT_ORIG),
        "lim_chk:",
        "cmp r0, r2", "beq lim_skip",
        "strh r2, [r4]", "mov r0, r4", "movs r1, #0x40", "blx r6",
        "lim_skip:",

        # ---- Recording guard for Q23 + CAP_WIN + Sensor Readout ----
        *S.mm("r0", REC_STATE_VA), "ldr r0, [r0]",
        "cmp r0, #5", "beq sen_skip", "cmp r0, #6", "beq sen_skip",

        # ---- 2. Q23 RAM row (0x8446E730) ----
        "ldrb r3, [r5, #%d]" % S_VID_MODE_B,
        *S.mm("r4", Q23_ROW_VA),
        "ldr r0, [r4, #0x34]", *S.mm("r1", Q23_TAG_U32), "cmp r0, r1", "bne q23_skip",
        "cmp r3, #1", "beq q23_og",
        "cmp r3, #2", "beq q23_c4k",
        "movs r1, #%d" % Q23_CLS_STOCK, "movs r2, #%d" % Q23_ENG_STOCK, "b q23_chk",
        "q23_og:",
        "movs r1, #%d" % Q23_CLS_OG43,  "movs r2, #%d" % Q23_ENG_OG43,  "b q23_chk",
        "q23_c4k:",
        "movs r1, #%d" % Q23_CLS_C4K,   "movs r2, #%d" % Q23_ENG_C4K,
        "q23_chk:",
        "ldr r0, [r4, #0x2c]", "cmp r0, r2", "bne q23_wr",
        "ldr r0, [r4, #0x20]", "cmp r0, r1", "beq q23_skip",
        "q23_wr:",
        "str r1, [r4, #0x20]", "str r2, [r4, #0x2c]", "str r2, [r4, #0x30]",
        "mov r0, r4", "movs r1, #0x40", "blx r6",
        "q23_skip:",

        # ---- 3. 4K Capture-Window Branch (CAP_WIN_SITE 0x84035A64) ----
        *S.mm("r4", CAP_WIN_SITE),
        "ldrh r0, [r4]",
        *S.mm("r1", CAP_WIN_STOCK), "cmp r0, r1", "beq cap_ok",
        *S.mm("r1", CAP_WIN_OG43),  "cmp r0, r1", "beq cap_ok",
        *S.mm("r1", CAP_WIN_C4K),   "cmp r0, r1", "bne cap_skip",
        "cap_ok:",
        "ldrb r3, [r5, #%d]" % S_VID_MODE_B,
        "cmp r3, #1", "beq cap_og",
        "cmp r3, #2", "beq cap_c4k",
        *S.mm("r2", CAP_WIN_STOCK), "b cap_chk",
        "cap_og:",  *S.mm("r2", CAP_WIN_OG43), "b cap_chk",
        "cap_c4k:", *S.mm("r2", CAP_WIN_C4K),
        "cap_chk:",
        "cmp r0, r2", "beq cap_skip",
        "strh r2, [r4]", "mov r0, r4", "movs r1, #0x40", "blx r6",
        f"bl #{SYNC_VA:#x}",
        "cap_skip:",

        # ---- 4. Full-Height 4:3 Sensor Readout (LVM[12] mode 0x0B <-> 0x04 + NEWREC/NEWSUB) ----
        *S.mm("r4", LVM_MODE_12_VA),
        "ldr r0, [r4]",
        "cmp r0, #0x0b", "beq sen_valid",
        "cmp r0, #0x04", "bne sen_skip",
        "sen_valid:",
        "ldrb r3, [r5, #%d]" % S_VID_MODE_B,
        "cmp r3, #1", "beq sen_on",
        "cmp r0, #0x0b", "beq sen_skip",
        "movs r1, #0x0b", "str r1, [r4]",
        *S.mm("r2", LVM_DRVID_12_VA), *S.mm("r1", 0x4000000C), "str r1, [r2]",
        *S.mm("r2", TIMING_ROW_B23), "movs r1, #0x0b", "str r1, [r2, #0]",
        *S.mm("r1", REC_B_2398_CM), "str r1, [r2, #8]",
        "b sen_fl",

        "sen_on:",
        "cmp r0, #0x04", "beq sen_skip",
        *S.mm("r0", REC_4_2997_VA), *S.mm("r1", NEWREC_VA), "movs r2, #15",
        "cp_nr:", "ldr r3, [r0], #4", "str r3, [r1], #4", "subs r2, #1", "bne cp_nr",
        *S.mm("r1", NEWREC_VA),
        *S.mm("r2", 826),  "strh r2, [r1, #0x08]",
        *S.mm("r2", 861),  "strh r2, [r1, #0x0a]",
        *S.mm("r2", 4090), "strh r2, [r1, #0x0c]",
        *S.mm("r2", NEWSUB_CM), "str r2, [r1, #0x1c]",
        *S.mm("r0", SUB_4_2997_VA), *S.mm("r1", NEWSUB_VA), "movs r2, #85",
        "cp_ns:", "ldr r3, [r0], #4", "str r3, [r1], #4", "subs r2, #1", "bne cp_ns",
        # Copy 12 exact RATE_OFFS from SUB_B_2398 -> NEWSUB via compact table loop!
        *S.mm("r0", SUB_B_2398_VA), *S.mm("r1", NEWSUB_VA),
        "adr r2, rate_tab", "movs r3, #12",
        "cp_rt:", "ldrh r7, [r2], #2", "ldrh r12, [r0, r7]", "strh r12, [r1, r7]", "subs r3, #1", "bne cp_rt",
        *S.mm("r0", NEWREC_VA), *S.mm("r1", 0x1C0), "blx r6",
        "movs r1, #0x04", "str r1, [r4]",
        *S.mm("r2", LVM_DRVID_12_VA), *S.mm("r1", 0x40000024), "str r1, [r2]",
        *S.mm("r2", TIMING_ROW_B23), "movs r1, #0x04", "str r1, [r2, #0]",
        *S.mm("r1", NEWREC_CM), "str r1, [r2, #8]",

        "sen_fl:",
        "mov r0, r4", "movs r1, #0x40", "blx r6",
        *S.mm("r0", LVM_DRVID_12_VA), "movs r1, #0x40", "blx r6",
        *S.mm("r0", TIMING_ROW_B23), "movs r1, #0x40", "blx r6",
        "sen_skip:",
        "pop {r3-r7, pc}",
        ".balign 4",
        "rate_tab:",
        ".hword " + ", ".join(str(x) for x in RATE_OFFS),
    ]
    return S.fix_external_bls(S.assemble(src, VID_APPLY_VA, "vid_apply_v88"), VID_APPLY_VA, [SYNC_VA])


def _sync_vas() -> None:
    V87._sync_vas()
    for name in ("INST_VA", "FS_WRITE_VA", "CFG_READ_VA", "SYNC_VA", "HELPER_VA",
                 "PATH_LOG_VA", "PATH_CFG_VA", "PATH_LUTS_VA", "TRAMP_VA", "SWAP_VA", "TEXT_VA",
                 "TOGGLE_VA", "FMT_U32_VA", "DRAW_VA", "BG_TASK_VA", "REDRAW_VA", "ERASE_VA",
                 "VID_APPLY_VA", "AE_NIGHT_VA", "LIVE_TRAMP_VA", "STILL_TRAMP_VA", "LUT_STUB_VA",
                 "KEY_STUB_VA", "VIS_HOOK_VA", "VIS_REAP_VA", "LUT_READ_VA", "WIDTH_VA", "DATA_VA",
                 "FONT_VA", "ID_LUT_VA", "FILMS_VA", "WORK_LUT_VA", "STOCK_BUF_VA", "PLUGIN_SIZE",
                 "STATE_MAGIC", "STATE_BYTES", "CFG_MAGIC", "SW30_MASK", "DATA_MAX", "FONT_MAX",
                 "S_OVL_REC_B", "S_VID_MODE_B", "BG_SESSION_DIRTY_VA"):
        for mod in (V2, V3, V31, V34, V35, V40, V41, V42, V50, V60, V61, V70, V73, V80, V81, V82, V83, V84, V85, V86, V87):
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

    str_src = inspect.getsource(V81.build_v81_strings_and_font)
    str_src = str_src.replace('"about_v": "NOVA V8.1"', '"about_v": "NOVA V8.8"')
    str_src = str_src.replace('"ht4_0": "NOVA V8.1"', '"ht4_0": "NOVA V8.8"')
    str_src = str_src.replace('"ho2_2": "待开发后续开启"', '"ho2_2": "取景参考显示"')
    str_src = str_src.replace('"hv2_0": "4:3 全画幅录制", "hv2_1": "无 4K 画幅限制", "hv2_2": "待开发后续开启"',
                              '"hv2_0": "4:3 3328 24p 录制", "hv2_1": "选 4K 24p MP4 开启", "hv2_2": "与隐藏画质二选一"')
    str_src = str_src.replace('"hv3_0": "解锁隐藏高画质", "hv3_1": "隐藏画质设置", "hv3_2": "待开发后续开启"',
                              '"hv3_0": "C4K 4096 24p 100M", "hv3_1": "选 4K 24p MP4 开启", "hv3_2": "与 4:3 画幅二选一"')
    str_ns = dict(globals())
    exec(str_src, str_ns)
    widths, font_bytes, data_sec, sym, n_glyphs = str_ns["build_v81_strings_and_font"]()

    parts = [
        ("installer_v82", V82.build_installer_v82(new_key, new_fb, new_live, new_still, new_vis), INST_OFF, INST_MAX),
        ("fs_write", V2.build_fs_write(), FS_WRITE_OFF, FS_WRITE_MAX),
        ("cfg_read_v88", V73.build_cfg_read_v73(), CFG_READ_OFF, CFG_READ_MAX),
        ("sync_v40", V40.build_sync_v40(), SYNC_OFF, SYNC_MAX),
        ("helper", V2.build_helper(), HELPER_OFF, HELPER_MAX),
        ("tramp", V2.build_tramp(), TRAMP_OFF, TRAMP_MAX),
        ("swap_v88", build_swap_v88(), SWAP_OFF, SWAP_MAX),
        ("text_aa_v73", V73.build_text_aa_v73(), TEXT_OFF, TEXT_MAX),
        ("toggle", V31.build_toggle_pill_30(), TOGGLE_OFF, TOGGLE_MAX),
        ("fmt_u32_v81", V81.build_fmt_u32_v81(sym), FMT_U32_OFF, FMT_U32_MAX),
        ("draw_v83", V83.build_draw_v83(sym), DRAW_OFF, DRAW_MAX),
        ("bg_task_v82", V82.build_bg_task_v82(), BG_TASK_OFF, BG_TASK_MAX),
        ("redraw_v42", V42.build_redraw_v42(), REDRAW_OFF, REDRAW_MAX),
        ("erase", V31.build_erase_v31(), ERASE_OFF, ERASE_MAX),
        ("vid_apply_v88", build_vid_apply_v88(), VID_APPLY_OFF, VID_APPLY_MAX),
        ("ae_night_v84", V84.build_ae_night_apply_v84(sym), AE_NIGHT_OFF, AE_NIGHT_MAX),
        ("live_tramp", V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt88"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st88"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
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
    with open(OUT, "wb") as f:
        f.write(img)

    sha = hashlib.sha256(img).hexdigest()
    meta = {
        "version": "v8.8-zh", "path": OUT, "size": len(img), "sha256": sha, "glyphs": n_glyphs,
        "lvm_mode_12": hex(LVM_MODE_12_VA), "lvm_drvid_12": hex(LVM_DRVID_12_VA),
        "timing_row_b23": hex(TIMING_ROW_B23), "newrec_va": hex(NEWREC_VA), "newsub_va": hex(NEWSUB_VA),
        "budget": budget,
    }
    with open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2, ensure_ascii=False)
    print(f"BUILT NOVA v8.8 ZH (Full-Height 4:3 Sensor Readout Mode-4 + Zero-Flicker Overlays): "
          f"{OUT} ({len(img)} B) glyphs={n_glyphs} sha256={sha}")
    for n, c, _, mx in parts:
        print(f"  {n:14s}: {len(c):5d} / {mx:5d} B")


if __name__ == "__main__":
    main()
