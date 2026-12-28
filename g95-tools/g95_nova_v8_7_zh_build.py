#!/usr/bin/env python3
"""G95 NOVA v8.7 — Open Gate 4:3 Capture-Window Fix (Zero Bottom Bar) + Zero-Flicker Auto-Hide Overlays.

Upgrades over hardware-verified v8.6:
  1. Open Gate 4:3 Capture-Window Patch (CAP_WIN_SITE = 0x84035A64, link 0x041B5A64) in vid_apply_v87:
     - Fixes the bottom 336-row magenta/green bar in 3328x2496 Open Gate 4:3 by redirecting the 4K
       movie capture-window branch at 0x041B5A64:
         * Stock (0):         0xD1E9 (bne #0x41b5a3a -> 3840x2160)
         * Open Gate 4:3 (1): 0xD1DD (bne #0x41b5a22 -> 3328x2496 4:3!)
         * Cinema 4K (2):     0xD1F5 (bne #0x41b5a52 -> 4096x2160)
     - Fail-closed byte check, recording-guarded, zero-write skip on cold boot, ARM blx r12 DCACHE_CLEAN + SYNC_VA.
  2. Zero-Flicker + Auto-Hide Live Overlays (Guides / 90% Safe Frame / Rec Tally) in swap_v87:
     - Auto-hides whenever camera leaves plain Live View ([0x063931F8] != 0x1001) or opens stock menu
       ([0x05EC3B10] != 0).
     - Calls EGL_WAIT_CLIENT (0x8490F872) before drawing onto the back buffer to eliminate CPU/GPU race flicker.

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

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v8_7_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
PLUGIN_LOAD = V86.PLUGIN_LOAD
HOLD_SCANS, SW30_MASK, MUTE_MASK = V86.HOLD_SCANS, V86.SW30_MASK, V86.MUTE_MASK

# Verified G95 Capture-Window 4K Aspect Branch (link 0x041B5A64 -> runtime 0x84035A64!)
CAP_WIN_SITE = A.program_link_to_runtime(0x041B5A64)              # 0x84035A64
CAP_WIN_STOCK = 0xD1E9                                            # bne #0x41b5a3a (3840x2160)
CAP_WIN_OG43  = 0xD1DD                                            # bne #0x41b5a22 (3328x2496 4:3!)
CAP_WIN_C4K   = 0xD1F5                                            # bne #0x41b5a52 (4096x2160 C4K!)

# Verified G95 Plain Live View & Stock Menu State (from 0x04211A10 & 0x041C0C54!)
UI_SCREEN_VA = 0x063931F8                                         # u16 == 0x1001 in plain Live View!
MENU_ON_VA   = 0x05EC3B10                                         # u32 == 1 when stock menu open!

Q23_ROW_VA, Q23_TAG_U32 = V86.Q23_ROW_VA, V86.Q23_TAG_U32
Q23_CLS_STOCK, Q23_ENG_STOCK = V86.Q23_CLS_STOCK, V86.Q23_ENG_STOCK
Q23_CLS_OG43, Q23_ENG_OG43 = V86.Q23_CLS_OG43, V86.Q23_ENG_OG43
Q23_CLS_C4K, Q23_ENG_C4K = V86.Q23_CLS_C4K, V86.Q23_ENG_C4K
AE_SELF_PTR, REC_STATE_VA, COL_REC_RED = V86.AE_SELF_PTR, V86.REC_STATE_VA, V86.COL_REC_RED
CAMINFO_NVRAM_VA, SHUTTER_BUF_VA = V86.CAMINFO_NVRAM_VA, V86.SHUTTER_BUF_VA
ACRE_TSK, DLY_TSK, CARD_PRESENT_FN = V86.ACRE_TSK, V86.DLY_TSK, V86.CARD_PRESENT_FN
TASK_PTR_ARR, THRD_MAGIC = V86.TASK_PTR_ARR, V86.THRD_MAGIC
MTX_STATE_VA, MTX_TABLE_A_VA, MTX_TABLE_B_VA = V86.MTX_STATE_VA, V86.MTX_TABLE_A_VA, V86.MTX_TABLE_B_VA
NIGHT_ORIG_VA, NIGHT_SAVED_VA = V86.NIGHT_ORIG_VA, V86.NIGHT_SAVED_VA
AE_ENTRY_VA, AE_FLASH1_VA, AE_FLASH2_VA = V86.AE_ENTRY_VA, V86.AE_FLASH1_VA, V86.AE_FLASH2_VA
PRESETS_VA, PRE_CAP_VA, PRE_SCROLL_VA, PRE_SEL_VA = (
    V86.PRESETS_VA, V86.PRE_CAP_VA, V86.PRE_SCROLL_VA, V86.PRE_SEL_VA)
MAX_PRESETS, CFG_BYTES, CFG_VER = V86.MAX_PRESETS, V86.CFG_BYTES, V86.CFG_VER
BG_CTSK_VA, BG_TASK_ID_VA, BG_SAVES_VA, BG_LAST_KEY_VA = (
    V86.BG_CTSK_VA, V86.BG_TASK_ID_VA, V86.BG_SAVES_VA, V86.BG_LAST_KEY_VA)
BG_CFG_GEN_VA, BG_SAVED_GEN_VA, BG_UI_REQ_GEN_VA, BG_UI_SEEN_GEN_VA = (
    V86.BG_CFG_GEN_VA, V86.BG_SAVED_GEN_VA, V86.BG_UI_REQ_GEN_VA, V86.BG_UI_SEEN_GEN_VA)
BG_SESSION_DIRTY_VA = V86.BG_SESSION_DIRTY_VA
BG_STACK_VA, BG_STACK_SIZE = V86.BG_STACK_VA, V86.BG_STACK_SIZE
WORK_LUT_VA, LUT2_TMP_VA, STOCK_BUF_VA = V86.WORK_LUT_VA, V86.LUT2_TMP_VA, V86.STOCK_BUF_VA
S_BG_TID, S_BG_TICKS, S_BG_SAVES = V86.S_BG_TID, V86.S_BG_TICKS, V86.S_BG_SAVES
KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = V86.KEY_SITE, V86.KEY_ORIG, V86.KEY_TARGET, V86.KEY_STATE
FUNNEL_SITE, FUNNEL_ORIG, FUNNEL_CONT, SCREEN_CTX, EGL_WAIT_CLIENT = (
    V86.FUNNEL_SITE, V86.FUNNEL_ORIG, V86.FUNNEL_CONT, V86.SCREEN_CTX, V86.EGL_WAIT_CLIENT)
LIVE_HOOK, LIVE_ORIG, LIVE_STALE = V86.LIVE_HOOK, V86.LIVE_ORIG, V86.LIVE_STALE
STILL_HOOK, STILL_ORIG, STILL_STALE, LUT_ORIG_RT = (
    V86.STILL_HOOK, V86.STILL_ORIG, V86.STILL_STALE, V86.LUT_ORIG_RT)
VIS_SITE, VIS_ORIG, VIS_APPLY, VIS_REAPPLY, LOCK13_ACQ, LOCK13_REL = (
    V86.VIS_SITE, V86.VIS_ORIG, V86.VIS_APPLY, V86.VIS_REAPPLY, V86.LOCK13_ACQ, V86.LOCK13_REL)
REC_LIMIT_SITE, REC_LIMIT_ORIG, REC_LIMIT_PATCH = (
    V86.REC_LIMIT_SITE, V86.REC_LIMIT_ORIG, V86.REC_LIMIT_PATCH)
FS_PARSE, FS_OPEN, FS_READ, FS_WRITE, FS_CLOSE, FS_FLUSH, DCACHE_CLEAN = (
    V86.FS_PARSE, V86.FS_OPEN, V86.FS_READ, V86.FS_WRITE, V86.FS_CLOSE, V86.FS_FLUSH, V86.DCACHE_CLEAN)
LOWBUF, GUARD_VA, STATE_VA = V86.LOWBUF, V86.GUARD_VA, V86.STATE_VA
STATE_MAGIC = 0x4E563837                                          # 'NV87'
CFG_MAGIC, CFG_XOR, STATE_BYTES, PATH_LUTS = V86.CFG_MAGIC, V86.CFG_XOR, V86.STATE_BYTES, V86.PATH_LUTS
S_TRIG, S_HOLD, S_REPLAY, S_REPLAY_KEY, S_PREV_RAW, S_VIS_HITS, S_HOME_ROW = (
    V86.S_TRIG, V86.S_HOLD, V86.S_REPLAY, V86.S_REPLAY_KEY, V86.S_PREV_RAW,
    V86.S_VIS_HITS, V86.S_HOME_ROW)
S_PRE_RET_B, S_TEST_STEP_B, S_TEST_TAKEN_B, S_EXT_LUTS_B = (
    V86.S_PRE_RET_B, V86.S_TEST_STEP_B, V86.S_TEST_TAKEN_B, V86.S_EXT_LUTS_B)
S_LUT2_FILM_B, S_LUT2_STR_B, S_PICK_TGT_B, S_OVL_GUIDE_B, S_OVL_SAFE_B = (
    V86.S_LUT2_FILM_B, V86.S_LUT2_STR_B, V86.S_PICK_TGT_B, V86.S_OVL_GUIDE_B, V86.S_OVL_SAFE_B)
S_NIGHT_LVL_B, S_AE_MINSS_B, S_AE_ISO_B, S_OVL_REC_B, S_VID_MODE_B = (
    V86.S_NIGHT_LVL_B, V86.S_AE_MINSS_B, V86.S_AE_ISO_B, V86.S_OVL_REC_B, V86.S_VID_MODE_B)

# ---- v8.7 Section Layout (give swap_v87 +0x20 B from text_aa_v73's 30 B slack -> 0x4F0 B!) ----
INST_OFF, INST_MAX = V86.INST_OFF, V86.INST_MAX
FS_WRITE_OFF, FS_WRITE_MAX = V86.FS_WRITE_OFF, V86.FS_WRITE_MAX
CFG_READ_OFF, CFG_READ_MAX = V86.CFG_READ_OFF, V86.CFG_READ_MAX
SYNC_OFF, SYNC_MAX = V86.SYNC_OFF, V86.SYNC_MAX
HELPER_OFF, HELPER_MAX = V86.HELPER_OFF, V86.HELPER_MAX
PATHS_OFF, PATHS_MAX = V86.PATHS_OFF, V86.PATHS_MAX
TRAMP_OFF, TRAMP_MAX = V86.TRAMP_OFF, V86.TRAMP_MAX
SWAP_OFF, SWAP_MAX = V86.SWAP_OFF, 0x04F0                         # 1,264 B (+32 B for auto-hide + EGL sync)
TEXT_OFF, TEXT_MAX = 0x0B50, 0x0090                               # 144 B (actual 130 B)
TOGGLE_OFF, TOGGLE_MAX = 0x0BE0, 0x0070                           # 112 B (actual 106 B)
FMT_U32_OFF, FMT_U32_MAX = V86.FMT_U32_OFF, V86.FMT_U32_MAX
DRAW_OFF, DRAW_MAX = V86.DRAW_OFF, V86.DRAW_MAX
BG_TASK_OFF, BG_TASK_MAX = V86.BG_TASK_OFF, V86.BG_TASK_MAX
REDRAW_OFF, REDRAW_MAX = V86.REDRAW_OFF, V86.REDRAW_MAX
ERASE_OFF, ERASE_MAX = V86.ERASE_OFF, V86.ERASE_MAX
VID_APPLY_OFF, VID_APPLY_MAX = V86.VID_APPLY_OFF, 0x0138          # 312 B (actual 300 B)
AE_NIGHT_OFF, AE_NIGHT_MAX = 0x2618, 0x01AC                       # 428 B (actual 420 B, ends 0x27C4)
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = 0x27C4, 0x001C                   # 28 B (actual 22 B)
STILL_TRAMP_OFF, STILL_TRAMP_MAX = 0x27E0, 0x0020                 # 32 B (actual 22 B, ends 0x2800!)
LUT_STUB_OFF, LUT_STUB_MAX = V86.LUT_STUB_OFF, V86.LUT_STUB_MAX
KEY_STUB_OFF, KEY_STUB_MAX = V86.KEY_STUB_OFF, V86.KEY_STUB_MAX
VIS_HOOK_OFF, VIS_HOOK_MAX = V86.VIS_HOOK_OFF, V86.VIS_HOOK_MAX
VIS_REAP_OFF, VIS_REAP_MAX = V86.VIS_REAP_OFF, V86.VIS_REAP_MAX
LUT_READ_OFF, LUT_READ_MAX = V86.LUT_READ_OFF, V86.LUT_READ_MAX
WIDTH_OFF, WIDTH_MAX = V86.WIDTH_OFF, V86.WIDTH_MAX
DATA_OFF, DATA_MAX = V86.DATA_OFF, V86.DATA_MAX
FONT_OFF, FONT_MAX = V86.FONT_OFF, V86.FONT_MAX
ID_LUT_OFF = V86.ID_LUT_OFF
TABLE_BYTES, FILM_COUNT, FILMS_OFF, PLUGIN_SIZE, SECTION_BYTES = (
    V86.TABLE_BYTES, V86.FILM_COUNT, V86.FILMS_OFF, V86.PLUGIN_SIZE, V86.SECTION_BYTES)

INST_VA, FS_WRITE_VA, CFG_READ_VA, SYNC_VA = V86.INST_VA, V86.FS_WRITE_VA, V86.CFG_READ_VA, V86.SYNC_VA
HELPER_VA, PATH_LOG_VA, PATH_CFG_VA, PATH_LUTS_VA = (
    V86.HELPER_VA, V86.PATH_LOG_VA, V86.PATH_CFG_VA, V86.PATH_LUTS_VA)
TRAMP_VA, SWAP_VA = V86.TRAMP_VA, PLUGIN_LOAD + SWAP_OFF
TEXT_VA, TOGGLE_VA, FMT_U32_VA = PLUGIN_LOAD + TEXT_OFF, PLUGIN_LOAD + TOGGLE_OFF, V86.FMT_U32_VA
DRAW_VA, BG_TASK_VA, REDRAW_VA, ERASE_VA = V86.DRAW_VA, V86.BG_TASK_VA, V86.REDRAW_VA, V86.ERASE_VA
VID_APPLY_VA, AE_NIGHT_VA = PLUGIN_LOAD + VID_APPLY_OFF, PLUGIN_LOAD + AE_NIGHT_OFF
LIVE_TRAMP_VA, STILL_TRAMP_VA = PLUGIN_LOAD + LIVE_TRAMP_OFF, PLUGIN_LOAD + STILL_TRAMP_OFF
LUT_STUB_VA, KEY_STUB_VA = V86.LUT_STUB_VA, V86.KEY_STUB_VA
VIS_HOOK_VA, VIS_REAP_VA, LUT_READ_VA = V86.VIS_HOOK_VA, V86.VIS_REAP_VA, V86.LUT_READ_VA
WIDTH_VA, DATA_VA, FONT_VA, ID_LUT_VA, FILMS_VA = (
    V86.WIDTH_VA, V86.DATA_VA, V86.FONT_VA, V86.ID_LUT_VA, V86.FILMS_VA)
VIEW_W, VIEW_H, PANEL_STRIDE, ERASE_BYTES, FTR_TXT_Y = (
    V86.VIEW_W, V86.VIEW_H, V86.PANEL_STRIDE, V86.ERASE_BYTES, V86.FTR_TXT_Y)


def build_swap_v87() -> bytes:
    """v8.7 Swap Hook:
    - Menu OPEN: 100% identical to hardware-verified v7.3/v8.5/v8.6!
    - Menu CLOSED overlays:
      1. Auto-hides in stock menu ([MENU_ON_VA] != 0) or non-Live-View screens ([UI_SCREEN_VA] != 0x1001).
      2. Calls EGL_WAIT_CLIENT before CPU drawing onto the back buffer -> zero flicker!
    """
    src_text = inspect.getsource(V85.build_swap_v85)
    src_text = src_text.replace(
        '"ldrh r2, [r7, #0x0e]", "cmp r2, #0", "beq sw_b0", "mov r8, r11", "b sw_b1",',
        # Auto-hide outside plain Live View & synchronize GPU before drawing!
        '*S.mm("r0", UI_SCREEN_VA), "ldrh r0, [r0]", *S.mm("r1", 0x1001), "cmp r0, r1", "bne sw_no",\n'
        '        *S.mm("r0", MENU_ON_VA), "ldr r0, [r0]", "cmp r0, #0", "bne sw_no",\n'
        '        f"bl #{EGL_WAIT_CLIENT:#x}",\n'
        '        "ldrh r2, [r7, #0x0e]", "cmp r2, #0", "bne sw_b0", "mov r8, r11", "b sw_b1",'
    ).replace(
        'return S.fix_external_bls(S.assemble(src, SWAP_VA, "swap_v85"), SWAP_VA, [EGL_WAIT_CLIENT])',
        'return S.fix_external_bls(S.assemble(src, SWAP_VA, "swap_v87"), SWAP_VA, [EGL_WAIT_CLIENT, EGL_WAIT_CLIENT])'
    )
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_swap_v85"]()


def build_vid_apply_v87() -> bytes:
    """v8.7 Fail-Closed Video Apply:
    1. 29:59 recording timer (0x84C35A8C: 0xD301 <-> 0xE001).
    2. Q23 RAM Row (0x8446E730): +0x20/+0x2C/+0x30 -> 3328x2496 (0x33) or 4096x2160 (0x1C) or stock (0x31).
    3. 4K Capture-Window Branch (CAP_WIN_SITE 0x84035A64):
       - Stock (0): 0xD1E9 (3840x2160)
       - Open Gate 4:3 (1): 0xD1DD (3328x2496 4:3 -> eliminates bottom 336-row magenta bar!)
       - Cinema 4K (2): 0xD1F5 (4096x2160)
       Zero-write skip, recording-guarded, fail-closed, ARM blx r12 DCACHE_CLEAN + SYNC_VA!
    """
    src = [
        "push {r3-r6, lr}",
        *S.mm("r5", STATE_VA),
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
        "strh r2, [r4]",
        "mov r0, r4", "movs r1, #0x40", *S.mm("r12", DCACHE_CLEAN), "blx r12",
        "lim_skip:",

        # ---- Recording guard for Q23 + CAP_WIN_SITE ----
        *S.mm("r0", REC_STATE_VA), "ldr r0, [r0]",
        "cmp r0, #5", "beq cap_skip", "cmp r0, #6", "beq cap_skip",
        "ldrb r3, [r5, #%d]" % S_VID_MODE_B,

        # ---- 2. Q23 RAM row (0x8446E730) ----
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
        "mov r0, r4", "movs r1, #0x40", *S.mm("r12", DCACHE_CLEAN), "blx r12",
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
        "cmp r0, r2", "beq cap_skip",                             # Zero-write skip on cold boot!
        "strh r2, [r4]",
        "mov r0, r4", "movs r1, #0x40", *S.mm("r12", DCACHE_CLEAN), "blx r12",
        f"bl #{SYNC_VA:#x}",
        "cap_skip:",
        "pop {r3-r6, pc}",
    ]
    return S.fix_external_bls(S.assemble(src, VID_APPLY_VA, "vid_apply_v87"), VID_APPLY_VA, [SYNC_VA])


def _sync_vas() -> None:
    V86._sync_vas()
    for name in ("INST_VA", "FS_WRITE_VA", "CFG_READ_VA", "SYNC_VA", "HELPER_VA",
                 "PATH_LOG_VA", "PATH_CFG_VA", "PATH_LUTS_VA", "TRAMP_VA", "SWAP_VA", "TEXT_VA",
                 "TOGGLE_VA", "FMT_U32_VA", "DRAW_VA", "BG_TASK_VA", "REDRAW_VA", "ERASE_VA",
                 "VID_APPLY_VA", "AE_NIGHT_VA", "LIVE_TRAMP_VA", "STILL_TRAMP_VA", "LUT_STUB_VA",
                 "KEY_STUB_VA", "VIS_HOOK_VA", "VIS_REAP_VA", "LUT_READ_VA", "WIDTH_VA", "DATA_VA",
                 "FONT_VA", "ID_LUT_VA", "FILMS_VA", "WORK_LUT_VA", "STOCK_BUF_VA", "PLUGIN_SIZE",
                 "STATE_MAGIC", "STATE_BYTES", "CFG_MAGIC", "SW30_MASK", "DATA_MAX", "FONT_MAX",
                 "S_OVL_REC_B", "S_VID_MODE_B"):
        for mod in (V2, V3, V31, V34, V35, V40, V41, V42, V50, V60, V61, V70, V73, V80, V81, V82, V83, V84, V85, V86):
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
    str_src = str_src.replace('"about_v": "NOVA V8.1"', '"about_v": "NOVA V8.7"')
    str_src = str_src.replace('"ht4_0": "NOVA V8.1"', '"ht4_0": "NOVA V8.7"')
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
        ("cfg_read_v87", V73.build_cfg_read_v73(), CFG_READ_OFF, CFG_READ_MAX),
        ("sync_v40", V40.build_sync_v40(), SYNC_OFF, SYNC_MAX),
        ("helper", V2.build_helper(), HELPER_OFF, HELPER_MAX),
        ("tramp", V2.build_tramp(), TRAMP_OFF, TRAMP_MAX),
        ("swap_v87", build_swap_v87(), SWAP_OFF, SWAP_MAX),
        ("text_aa_v73", V73.build_text_aa_v73(), TEXT_OFF, TEXT_MAX),
        ("toggle", V31.build_toggle_pill_30(), TOGGLE_OFF, TOGGLE_MAX),
        ("fmt_u32_v81", V81.build_fmt_u32_v81(sym), FMT_U32_OFF, FMT_U32_MAX),
        ("draw_v83", V83.build_draw_v83(sym), DRAW_OFF, DRAW_MAX),
        ("bg_task_v82", V82.build_bg_task_v82(), BG_TASK_OFF, BG_TASK_MAX),
        ("redraw_v42", V42.build_redraw_v42(), REDRAW_OFF, REDRAW_MAX),
        ("erase", V31.build_erase_v31(), ERASE_OFF, ERASE_MAX),
        ("vid_apply_v87", build_vid_apply_v87(), VID_APPLY_OFF, VID_APPLY_MAX),
        ("ae_night_v84", V84.build_ae_night_apply_v84(sym), AE_NIGHT_OFF, AE_NIGHT_MAX),
        ("live_tramp", V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt87"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st87"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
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
        "version": "v8.7-zh", "path": OUT, "size": len(img), "sha256": sha, "glyphs": n_glyphs,
        "cap_win_site": hex(CAP_WIN_SITE), "ui_screen_va": hex(UI_SCREEN_VA), "menu_on_va": hex(MENU_ON_VA),
        "budget": budget,
    }
    with open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2, ensure_ascii=False)
    print(f"BUILT NOVA v8.7 ZH (OpenGate 4:3 CapWin Fix + Zero-Flicker Auto-Hide Overlays): "
          f"{OUT} ({len(img)} B) glyphs={n_glyphs} sha256={sha}")
    for n, c, _, mx in parts:
        print(f"  {n:14s}: {len(c):5d} / {mx:5d} B")


if __name__ == "__main__":
    main()
