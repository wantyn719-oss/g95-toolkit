#!/usr/bin/env python3
"""G95 NOVA v9.2 — Clean Zero-Flicker Open Gate 4:3 (Stock Mode-0B + CAP_ASP_SITE 0x840359E2 + CAP_WIN_SITE 0x84035A64 + Q23).

Direct port of GX80 opengate.c clean internal 4:3 path (og24_allow=5, without unstable Mode-4 sensor overwrite):
  1. Reverts unstable Mode-4 sensor overwrite (eliminating live-view recording flicker & white bars).
  2. Combines BOTH verified capture/resizer 4:3 patches simultaneously for the first time:
     - CAP_ASP_SITE (0x840359E2, link 0x041B59E2): 0x2002 (16:9) <-> 0x2000 (4:3 capture window index, GX80 0x000fa7fa).
     - CAP_WIN_SITE (0x84035A64, link 0x041B5A64): 0xD1E9 (3840x2160) <-> 0xD1DD (3328x2496 4:3!) / 0xD1F5 (4096x2160 C4K!).
     - Q23_ROW_VA   (0x8446E730): +0x20=0x06, +0x2C=+0x30=0x33 (3328x2496 4:3 MP4+AAC+playable Q23 tag).
  3. All code patches fail-closed, recording-guarded, zero-write skip on cold boot, ARM blx DCACHE_CLEAN + HELPER_VA synced.
  4. Preserves 100% of hardware-verified v9.0 swap_v90 (zero-flicker + 3-point alpha menu auto-hide) & key_stub_v86.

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

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v9_2_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
PLUGIN_LOAD = V91.PLUGIN_LOAD
HOLD_SCANS, SW30_MASK, MUTE_MASK = V91.HOLD_SCANS, V91.SW30_MASK, V91.MUTE_MASK

DCACHE_CLEAN_INV = V91.DCACHE_CLEAN_INV
CAP_ASP_SITE, CAP_ASP_ORIG, CAP_ASP_OG43 = V91.CAP_ASP_SITE, V91.CAP_ASP_ORIG, V91.CAP_ASP_OG43
CAP_WIN_SITE = A.program_link_to_runtime(0x041B5A64)              # 0x84035A64 (bne #0x41b5a3a -> #0x41b5a22)
CAP_WIN_STOCK = 0xD1E9                                            # bne #0x41b5a3a (3840x2160)
CAP_WIN_OG43  = 0xD1DD                                            # bne #0x41b5a22 (3328x2496 4:3!)
CAP_WIN_C4K   = 0xD1F5                                            # bne #0x41b5a52 (4096x2160 C4K!)

MENU_ON_VA = V91.MENU_ON_VA
Q23_ROW_VA, Q23_TAG_U32 = V91.Q23_ROW_VA, V91.Q23_TAG_U32
Q23_CLS_STOCK, Q23_ENG_STOCK = V91.Q23_CLS_STOCK, V91.Q23_ENG_STOCK
Q23_CLS_OG43, Q23_ENG_OG43 = V91.Q23_CLS_OG43, V91.Q23_ENG_OG43
Q23_CLS_C4K, Q23_ENG_C4K = V91.Q23_CLS_C4K, V91.Q23_ENG_C4K
AE_SELF_PTR, REC_STATE_VA, COL_REC_RED = V91.AE_SELF_PTR, V91.REC_STATE_VA, V91.COL_REC_RED
CAMINFO_NVRAM_VA, SHUTTER_BUF_VA = V91.CAMINFO_NVRAM_VA, V91.SHUTTER_BUF_VA
ACRE_TSK, DLY_TSK, CARD_PRESENT_FN = V91.ACRE_TSK, V91.DLY_TSK, V91.CARD_PRESENT_FN
TASK_PTR_ARR, THRD_MAGIC = V91.TASK_PTR_ARR, V91.THRD_MAGIC
MTX_STATE_VA, MTX_TABLE_A_VA, MTX_TABLE_B_VA = V91.MTX_STATE_VA, V91.MTX_TABLE_A_VA, V91.MTX_TABLE_B_VA
NIGHT_ORIG_VA, NIGHT_SAVED_VA = V91.NIGHT_ORIG_VA, V91.NIGHT_SAVED_VA
AE_ENTRY_VA, AE_FLASH1_VA, AE_FLASH2_VA = V91.AE_ENTRY_VA, V91.AE_FLASH1_VA, V91.AE_FLASH2_VA
PRESETS_VA, PRE_CAP_VA, PRE_SCROLL_VA, PRE_SEL_VA = (
    V91.PRESETS_VA, V91.PRE_CAP_VA, V91.PRE_SCROLL_VA, V91.PRE_SEL_VA)
MAX_PRESETS, CFG_BYTES, CFG_VER = V91.MAX_PRESETS, V91.CFG_BYTES, V91.CFG_VER
BG_CTSK_VA, BG_TASK_ID_VA, BG_SAVES_VA, BG_LAST_KEY_VA = (
    V91.BG_CTSK_VA, V91.BG_TASK_ID_VA, V91.BG_SAVES_VA, V91.BG_LAST_KEY_VA)
BG_CFG_GEN_VA, BG_SAVED_GEN_VA, BG_UI_REQ_GEN_VA, BG_UI_SEEN_GEN_VA = (
    V91.BG_CFG_GEN_VA, V91.BG_SAVED_GEN_VA, V91.BG_UI_REQ_GEN_VA, V91.BG_UI_SEEN_GEN_VA)
BG_SESSION_DIRTY_VA = V91.BG_SESSION_DIRTY_VA
BG_STACK_VA, BG_STACK_SIZE = V91.BG_STACK_VA, V91.BG_STACK_SIZE
WORK_LUT_VA, LUT2_TMP_VA, STOCK_BUF_VA = V91.WORK_LUT_VA, V91.LUT2_TMP_VA, V91.STOCK_BUF_VA
S_BG_TID, S_BG_TICKS, S_BG_SAVES = V91.S_BG_TID, V91.S_BG_TICKS, V91.S_BG_SAVES
KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = V91.KEY_SITE, V91.KEY_ORIG, V91.KEY_TARGET, V91.KEY_STATE
FUNNEL_SITE, FUNNEL_ORIG, FUNNEL_CONT, SCREEN_CTX, EGL_WAIT_CLIENT = (
    V91.FUNNEL_SITE, V91.FUNNEL_ORIG, V91.FUNNEL_CONT, V91.SCREEN_CTX, V91.EGL_WAIT_CLIENT)
LIVE_HOOK, LIVE_ORIG, LIVE_STALE = V91.LIVE_HOOK, V91.LIVE_ORIG, V91.LIVE_STALE
STILL_HOOK, STILL_ORIG, STILL_STALE, LUT_ORIG_RT = (
    V91.STILL_HOOK, V91.STILL_ORIG, V91.STILL_STALE, V91.LUT_ORIG_RT)
VIS_SITE, VIS_ORIG, VIS_APPLY, VIS_REAPPLY, LOCK13_ACQ, LOCK13_REL = (
    V91.VIS_SITE, V91.VIS_ORIG, V91.VIS_APPLY, V91.VIS_REAPPLY, V91.LOCK13_ACQ, V91.LOCK13_REL)
REC_LIMIT_SITE, REC_LIMIT_ORIG, REC_LIMIT_PATCH = (
    V91.REC_LIMIT_SITE, V91.REC_LIMIT_ORIG, V91.REC_LIMIT_PATCH)
FS_PARSE, FS_OPEN, FS_READ, FS_WRITE, FS_CLOSE, FS_FLUSH, DCACHE_CLEAN = (
    V91.FS_PARSE, V91.FS_OPEN, V91.FS_READ, V91.FS_WRITE, V91.FS_CLOSE, V91.FS_FLUSH, V91.DCACHE_CLEAN)
LOWBUF, GUARD_VA, STATE_VA = V91.LOWBUF, V91.GUARD_VA, V91.STATE_VA
STATE_MAGIC = 0x4E563932                                          # 'NV92'
CFG_MAGIC, CFG_XOR, STATE_BYTES, PATH_LUTS = V91.CFG_MAGIC, V91.CFG_XOR, V91.STATE_BYTES, V91.PATH_LUTS
S_TRIG, S_HOLD, S_REPLAY, S_REPLAY_KEY, S_PREV_RAW, S_VIS_HITS, S_HOME_ROW = (
    V91.S_TRIG, V91.S_HOLD, V91.S_REPLAY, V91.S_REPLAY_KEY, V91.S_PREV_RAW,
    V91.S_VIS_HITS, V91.S_HOME_ROW)
S_PRE_RET_B, S_TEST_STEP_B, S_TEST_TAKEN_B, S_EXT_LUTS_B = (
    V91.S_PRE_RET_B, V91.S_TEST_STEP_B, V91.S_TEST_TAKEN_B, V91.S_EXT_LUTS_B)
S_LUT2_FILM_B, S_LUT2_STR_B, S_PICK_TGT_B, S_OVL_GUIDE_B, S_OVL_SAFE_B = (
    V91.S_LUT2_FILM_B, V91.S_LUT2_STR_B, V91.S_PICK_TGT_B, V91.S_OVL_GUIDE_B, V91.S_OVL_SAFE_B)
S_NIGHT_LVL_B, S_AE_MINSS_B, S_AE_ISO_B, S_OVL_REC_B, S_VID_MODE_B = (
    V91.S_NIGHT_LVL_B, V91.S_AE_MINSS_B, V91.S_AE_ISO_B, V91.S_OVL_REC_B, V91.S_VID_MODE_B)

INST_OFF, INST_MAX = V91.INST_OFF, V91.INST_MAX
FS_WRITE_OFF, FS_WRITE_MAX = V91.FS_WRITE_OFF, V91.FS_WRITE_MAX
CFG_READ_OFF, CFG_READ_MAX = V91.CFG_READ_OFF, V91.CFG_READ_MAX
SYNC_OFF, SYNC_MAX = V91.SYNC_OFF, V91.SYNC_MAX
HELPER_OFF, HELPER_MAX = V91.HELPER_OFF, V91.HELPER_MAX
PATHS_OFF, PATHS_MAX = V91.PATHS_OFF, V91.PATHS_MAX
TRAMP_OFF, TRAMP_MAX = V91.TRAMP_OFF, V91.TRAMP_MAX
SWAP_OFF, SWAP_MAX = V91.SWAP_OFF, V91.SWAP_MAX
TEXT_OFF, TEXT_MAX = V91.TEXT_OFF, V91.TEXT_MAX
TOGGLE_OFF, TOGGLE_MAX = V91.TOGGLE_OFF, V91.TOGGLE_MAX
FMT_U32_OFF, FMT_U32_MAX = V91.FMT_U32_OFF, V91.FMT_U32_MAX
DRAW_OFF, DRAW_MAX = V91.DRAW_OFF, V91.DRAW_MAX
BG_TASK_OFF, BG_TASK_MAX = V91.BG_TASK_OFF, V91.BG_TASK_MAX
REDRAW_OFF, REDRAW_MAX = V91.REDRAW_OFF, V91.REDRAW_MAX
ERASE_OFF, ERASE_MAX = V91.ERASE_OFF, V91.ERASE_MAX
VID_APPLY_OFF, VID_APPLY_MAX = V91.VID_APPLY_OFF, V91.VID_APPLY_MAX
AE_NIGHT_OFF, AE_NIGHT_MAX = V91.AE_NIGHT_OFF, V91.AE_NIGHT_MAX
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = V91.LIVE_TRAMP_OFF, V91.LIVE_TRAMP_MAX
STILL_TRAMP_OFF, STILL_TRAMP_MAX = V91.STILL_TRAMP_OFF, V91.STILL_TRAMP_MAX
LUT_STUB_OFF, LUT_STUB_MAX = V91.LUT_STUB_OFF, V91.LUT_STUB_MAX
KEY_STUB_OFF, KEY_STUB_MAX = V91.KEY_STUB_OFF, V91.KEY_STUB_MAX
VIS_HOOK_OFF, VIS_HOOK_MAX = V91.VIS_HOOK_OFF, V91.VIS_HOOK_MAX
VIS_REAP_OFF, VIS_REAP_MAX = V91.VIS_REAP_OFF, V91.VIS_REAP_MAX
LUT_READ_OFF, LUT_READ_MAX = V91.LUT_READ_OFF, V91.LUT_READ_MAX
WIDTH_OFF, WIDTH_MAX = V91.WIDTH_OFF, V91.WIDTH_MAX
DATA_OFF, DATA_MAX = V91.DATA_OFF, V91.DATA_MAX
FONT_OFF, FONT_MAX = V91.FONT_OFF, V91.FONT_MAX
ID_LUT_OFF = V91.ID_LUT_OFF
TABLE_BYTES, FILM_COUNT, FILMS_OFF, PLUGIN_SIZE, SECTION_BYTES = (
    V91.TABLE_BYTES, V91.FILM_COUNT, V91.FILMS_OFF, V91.PLUGIN_SIZE, V91.SECTION_BYTES)

INST_VA, FS_WRITE_VA, CFG_READ_VA, SYNC_VA = V91.INST_VA, V91.FS_WRITE_VA, V91.CFG_READ_VA, V91.SYNC_VA
HELPER_VA, PATH_LOG_VA, PATH_CFG_VA, PATH_LUTS_VA = (
    V91.HELPER_VA, V91.PATH_LOG_VA, V91.PATH_CFG_VA, V91.PATH_LUTS_VA)
TRAMP_VA, SWAP_VA, TEXT_VA, TOGGLE_VA, FMT_U32_VA = (
    V91.TRAMP_VA, V91.SWAP_VA, V91.TEXT_VA, V91.TOGGLE_VA, V91.FMT_U32_VA)
DRAW_VA, BG_TASK_VA, REDRAW_VA, ERASE_VA = V91.DRAW_VA, V91.BG_TASK_VA, V91.REDRAW_VA, V91.ERASE_VA
VID_APPLY_VA, AE_NIGHT_VA = V91.VID_APPLY_VA, V91.AE_NIGHT_VA
LIVE_TRAMP_VA, STILL_TRAMP_VA, LUT_STUB_VA, KEY_STUB_VA = (
    V91.LIVE_TRAMP_VA, V91.STILL_TRAMP_VA, V91.LUT_STUB_VA, V91.KEY_STUB_VA)
VIS_HOOK_VA, VIS_REAP_VA, LUT_READ_VA = V91.VIS_HOOK_VA, V91.VIS_REAP_VA, V91.LUT_READ_VA
WIDTH_VA, DATA_VA, FONT_VA, ID_LUT_VA, FILMS_VA = (
    V91.WIDTH_VA, V91.DATA_VA, V91.FONT_VA, V91.ID_LUT_VA, V91.FILMS_VA)
VIEW_W, VIEW_H, PANEL_STRIDE, ERASE_BYTES, FTR_TXT_Y = (
    V91.VIEW_W, V91.VIEW_H, V91.PANEL_STRIDE, V91.ERASE_BYTES, V91.FTR_TXT_Y)


def build_vid_apply_v92() -> bytes:
    """v9.2 Clean Zero-Flicker Open Gate 4:3 & Cinema 4K:
    1. 29:59 recording timer (0x84C35A8C: 0xD301 <-> 0xE001).
    2. Q23 RAM row (0x8446E730): Stock (0x08/0x31), Open Gate 4:3 (0x06/0x33), C4K (0x04/0x1C).
    3. CAP_ASP_SITE (0x840359E2: 0x2002 <-> 0x2000): 16:9 -> 4:3 capture window index (GX80 0x000fa7fa).
    4. CAP_WIN_SITE (0x84035A64: 0xD1E9 <-> 0xD1DD OG43 / 0xD1F5 C4K): resizer output 3328x2496 / 4096x2160!
    NO Mode-4 sensor overwrite -> zero recording flicker!
    """
    src = [
        "push {r3-r6, lr}",
        *S.mm("r5", STATE_VA),
        *S.mm("r6", DCACHE_CLEAN),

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
        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",
        *S.mm("r12", HELPER_VA), "blx r12",
        "lim_skip:",

        # ---- Recording guard ----
        *S.mm("r0", REC_STATE_VA), "ldr r0, [r0]",
        "cmp r0, #5", "beq vid_done", "cmp r0, #6", "beq vid_done",

        # ---- 2. Q23 RAM row (0x8446E730) ----
        *S.mm("r4", Q23_ROW_VA),
        "ldr r0, [r4, #0x34]", *S.mm("r1", Q23_TAG_U32), "cmp r0, r1", "bne q23_skip",
        "ldrb r3, [r5, #%d]" % S_VID_MODE_B,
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
        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",
        "q23_skip:",

        # ---- 3. CAP_ASP_SITE (0x840359E2: 0x2002 <-> 0x2000) ----
        *S.mm("r4", CAP_ASP_SITE),
        "ldrh r0, [r4]",
        *S.mm("r1", CAP_ASP_ORIG), "cmp r0, r1", "beq asp_ok",
        *S.mm("r2", CAP_ASP_OG43), "cmp r0, r2", "bne asp_skip",
        "asp_ok:",
        "ldrb r3, [r5, #%d]" % S_VID_MODE_B,
        "cmp r3, #1", "beq asp_og",
        *S.mm("r2", CAP_ASP_ORIG), "b asp_chk",
        "asp_og:",
        *S.mm("r2", CAP_ASP_OG43),
        "asp_chk:",
        "cmp r0, r2", "beq asp_skip",
        "strh r2, [r4]",
        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",
        *S.mm("r12", HELPER_VA), "blx r12",
        "asp_skip:",

        # ---- 4. CAP_WIN_SITE (0x84035A64: 0xD1E9 <-> 0xD1DD 3328x2496 / 0xD1F5 4096x2160) ----
        *S.mm("r4", CAP_WIN_SITE),
        "ldrh r0, [r4]",
        *S.mm("r1", CAP_WIN_STOCK), "cmp r0, r1", "beq win_ok",
        *S.mm("r1", CAP_WIN_OG43),  "cmp r0, r1", "beq win_ok",
        *S.mm("r1", CAP_WIN_C4K),   "cmp r0, r1", "bne vid_done",
        "win_ok:",
        "ldrb r3, [r5, #%d]" % S_VID_MODE_B,
        "cmp r3, #1", "beq win_og",
        "cmp r3, #2", "beq win_c4k",
        *S.mm("r2", CAP_WIN_STOCK), "b win_chk",
        "win_og:",
        *S.mm("r2", CAP_WIN_OG43), "b win_chk",
        "win_c4k:",
        *S.mm("r2", CAP_WIN_C4K),
        "win_chk:",
        "cmp r0, r2", "beq vid_done",
        "strh r2, [r4]",
        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",
        *S.mm("r12", HELPER_VA), "blx r12",

        "vid_done:",
        "pop {r3-r6, pc}",
    ]
    return S.assemble(src, VID_APPLY_VA, "vid_apply_v92")


def _sync_vas() -> None:
    V91._sync_vas()
    for name in ("INST_VA", "FS_WRITE_VA", "CFG_READ_VA", "SYNC_VA", "HELPER_VA",
                 "PATH_LOG_VA", "PATH_CFG_VA", "PATH_LUTS_VA", "TRAMP_VA", "SWAP_VA", "TEXT_VA",
                 "TOGGLE_VA", "FMT_U32_VA", "DRAW_VA", "BG_TASK_VA", "REDRAW_VA", "ERASE_VA",
                 "VID_APPLY_VA", "AE_NIGHT_VA", "LIVE_TRAMP_VA", "STILL_TRAMP_VA", "LUT_STUB_VA",
                 "KEY_STUB_VA", "VIS_HOOK_VA", "VIS_REAP_VA", "LUT_READ_VA", "WIDTH_VA", "DATA_VA",
                 "FONT_VA", "ID_LUT_VA", "FILMS_VA", "WORK_LUT_VA", "STOCK_BUF_VA", "PLUGIN_SIZE",
                 "STATE_MAGIC", "STATE_BYTES", "CFG_MAGIC", "SW30_MASK", "DATA_MAX", "FONT_MAX",
                 "S_OVL_REC_B", "S_VID_MODE_B", "BG_SESSION_DIRTY_VA"):
        for mod in (V2, V3, V31, V34, V35, V40, V41, V42, V50, V60, V61, V70, V73, V80, V81, V82, V83, V84, V85, V86, V87, V88, V89, V90, V91):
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
    str_src = str_src.replace('"about_v": "NOVA V8.1"', '"about_v": "NOVA V9.2"')
    str_src = str_src.replace('"ht4_0": "NOVA V8.1"', '"ht4_0": "NOVA V9.2"')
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
        ("cfg_read_v92", V73.build_cfg_read_v73(), CFG_READ_OFF, CFG_READ_MAX),
        ("sync_v40", V40.build_sync_v40(), SYNC_OFF, SYNC_MAX),
        ("helper", V2.build_helper(), HELPER_OFF, HELPER_MAX),
        ("tramp", V2.build_tramp(), TRAMP_OFF, TRAMP_MAX),
        ("swap_v90", V90.build_swap_v90(), SWAP_OFF, SWAP_MAX),
        ("text_aa_v73", V73.build_text_aa_v73(), TEXT_OFF, TEXT_MAX),
        ("toggle", V31.build_toggle_pill_30(), TOGGLE_OFF, TOGGLE_MAX),
        ("fmt_u32_v81", V81.build_fmt_u32_v81(sym), FMT_U32_OFF, FMT_U32_MAX),
        ("draw_v83", V83.build_draw_v83(sym), DRAW_OFF, DRAW_MAX),
        ("bg_task_v82", V82.build_bg_task_v82(), BG_TASK_OFF, BG_TASK_MAX),
        ("redraw_v42", V42.build_redraw_v42(), REDRAW_OFF, REDRAW_MAX),
        ("erase", V31.build_erase_v31(), ERASE_OFF, ERASE_MAX),
        ("vid_apply_v92", build_vid_apply_v92(), VID_APPLY_OFF, VID_APPLY_MAX),
        ("ae_night_v84", V84.build_ae_night_apply_v84(sym), AE_NIGHT_OFF, AE_NIGHT_MAX),
        ("live_tramp", V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt92"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st92"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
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
        "version": "v9.2-zh", "path": OUT, "size": len(img), "sha256": sha,
        "plugin_load": hex(PLUGIN_LOAD), "state_va": hex(STATE_VA),
        "state_magic": hex(STATE_MAGIC), "glyphs": n_glyphs,
        "dcache_clean_inv": hex(DCACHE_CLEAN_INV),
        "cap_asp_site": hex(CAP_ASP_SITE),
        "cap_win_site": hex(CAP_WIN_SITE),
        "q23_row_va": hex(Q23_ROW_VA),
        "budget": budget,
    }
    with open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8") as fp:
        json.dump(meta, fp, indent=2, ensure_ascii=False)
    print(f"BUILT NOVA v9.2 ZH (Zero-Flicker Clean Open Gate 4:3 CAP_ASP + CAP_WIN + Q23): "
          f"{OUT} ({len(img)} B) glyphs={n_glyphs} sha256={sha}")
    for k in ("swap_v90", "vid_apply_v92", "key_stub_v86"):
        b = budget[k]
        print(f"  {k:16s}: {b['len']:4d}/{b['max']:4d} (free {b['free']:4d})")


if __name__ == "__main__":
    main()
