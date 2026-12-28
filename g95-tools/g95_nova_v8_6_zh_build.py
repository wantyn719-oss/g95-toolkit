#!/usr/bin/env python3
"""G95 NOVA v8.6 — Half-Shutter Close + In-Camera Playable Cinema 4K & Open Gate 4:3 (Q23 Row Patch) + Back-Buffer Rec Tally.

Upgrades over hardware-verified v8.5:
  1. Restored Half-Shutter (0x100) & AF/AE (0x400) Instant Menu Close in key_stub_v86
     ('*S.mm("r2", 0x500), "tst r5, r2", "bne do_close"' from hardware-verified v7.3!).
  2. In-Camera Playable Open Gate 4:3 (3328x2496) & Cinema 4K (4096x2160) via Q23 RAM Row Patch:
     - Instead of switching 0x841F0D8A to 4K-Photo key 0x7E or unplayable 24.00p key 0x80 ('424'),
       keeps qid 0x79 ('Q23': MP4 consumer container + AAC audio + playable 23.976p PANA rate 0x12
       + playable 'Q23' maker tag!) and fail-closed patches Q23_ROW_VA (0x8446E730, verified via
       [+0x34] == 0x00333251 'Q23\\0'):
         * Stock (0):         +0x20=0x08, +0x2C=+0x30=0x31 (3840x2160 23.976p 100M MP4)
         * Open Gate 4:3 (1): +0x20=0x06, +0x2C=+0x30=0x33 (3328x2496 4:3 23.976p 100M MP4, AAC, playable!)
         * Cinema 4K (2):     +0x20=0x04, +0x2C=+0x30=0x1C (4096x2160 Cinema 4K 100M MP4, AAC, playable!)
     - Zero-write skip on cold boot; recording-guarded ([0x08030738] != 5/6); ARM blx r12 DCACHE_CLEAN.
  3. Back-Buffer Fix for Live Overlays (Guides / 90% Safe Frame / 4px Red Rec Tally) in swap_v86:
     - Draws onto the incoming back buffer ([r7, #0x0e] ^ 1) instead of the outgoing front buffer.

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

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v8_6_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
PLUGIN_LOAD = V85.PLUGIN_LOAD
HOLD_SCANS, SW30_MASK, MUTE_MASK = V85.HOLD_SCANS, V85.SW30_MASK, V85.MUTE_MASK

# Verified G95 Master Video Quality Table Q23 (0x79) Row in writable RAM!
Q23_ROW_VA = A.program_link_to_runtime(0x045EE730)                # 0x8446E730
Q23_TAG_U32 = 0x00333251                                          # "Q23\0" at +0x34 (fail-closed guard!)
Q23_CLS_STOCK, Q23_ENG_STOCK = 0x08, 0x31                         # 3840x2160 23.976p 100M MP4
Q23_CLS_OG43,  Q23_ENG_OG43  = 0x06, 0x33                         # 3328x2496 4:3 Open Gate 23.976p 100M MP4 (FC engine!)
Q23_CLS_C4K,   Q23_ENG_C4K   = 0x04, 0x1C                         # 4096x2160 Cinema 4K 100M MP4 (424 engine!)

VID_QID_SITE, VID_QID_ORIG = V85.VID_QID_SITE, V85.VID_QID_ORIG
AE_SELF_PTR = V85.AE_SELF_PTR
REC_STATE_VA, COL_REC_RED = V85.REC_STATE_VA, V85.COL_REC_RED
CAMINFO_NVRAM_VA, SHUTTER_BUF_VA = V85.CAMINFO_NVRAM_VA, V85.SHUTTER_BUF_VA
ACRE_TSK, DLY_TSK, CARD_PRESENT_FN = V85.ACRE_TSK, V85.DLY_TSK, V85.CARD_PRESENT_FN
TASK_PTR_ARR, THRD_MAGIC = V85.TASK_PTR_ARR, V85.THRD_MAGIC
MTX_STATE_VA, MTX_TABLE_A_VA, MTX_TABLE_B_VA = V85.MTX_STATE_VA, V85.MTX_TABLE_A_VA, V85.MTX_TABLE_B_VA
NIGHT_ORIG_VA, NIGHT_SAVED_VA = V85.NIGHT_ORIG_VA, V85.NIGHT_SAVED_VA
AE_ENTRY_VA, AE_FLASH1_VA, AE_FLASH2_VA = V85.AE_ENTRY_VA, V85.AE_FLASH1_VA, V85.AE_FLASH2_VA
PRESETS_VA, PRE_CAP_VA, PRE_SCROLL_VA, PRE_SEL_VA = (
    V85.PRESETS_VA, V85.PRE_CAP_VA, V85.PRE_SCROLL_VA, V85.PRE_SEL_VA)
MAX_PRESETS, CFG_BYTES, CFG_VER = V85.MAX_PRESETS, V85.CFG_BYTES, V85.CFG_VER
BG_CTSK_VA, BG_TASK_ID_VA, BG_SAVES_VA, BG_LAST_KEY_VA = (
    V85.BG_CTSK_VA, V85.BG_TASK_ID_VA, V85.BG_SAVES_VA, V85.BG_LAST_KEY_VA)
BG_CFG_GEN_VA, BG_SAVED_GEN_VA, BG_UI_REQ_GEN_VA, BG_UI_SEEN_GEN_VA = (
    V85.BG_CFG_GEN_VA, V85.BG_SAVED_GEN_VA, V85.BG_UI_REQ_GEN_VA, V85.BG_UI_SEEN_GEN_VA)
BG_SESSION_DIRTY_VA = V85.BG_SESSION_DIRTY_VA
BG_STACK_VA, BG_STACK_SIZE = V85.BG_STACK_VA, V85.BG_STACK_SIZE
WORK_LUT_VA, LUT2_TMP_VA, STOCK_BUF_VA = V85.WORK_LUT_VA, V85.LUT2_TMP_VA, V85.STOCK_BUF_VA
S_BG_TID, S_BG_TICKS, S_BG_SAVES = V85.S_BG_TID, V85.S_BG_TICKS, V85.S_BG_SAVES
KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = V85.KEY_SITE, V85.KEY_ORIG, V85.KEY_TARGET, V85.KEY_STATE
FUNNEL_SITE, FUNNEL_ORIG, FUNNEL_CONT, SCREEN_CTX, EGL_WAIT_CLIENT = (
    V85.FUNNEL_SITE, V85.FUNNEL_ORIG, V85.FUNNEL_CONT, V85.SCREEN_CTX, V85.EGL_WAIT_CLIENT)
LIVE_HOOK, LIVE_ORIG, LIVE_STALE = V85.LIVE_HOOK, V85.LIVE_ORIG, V85.LIVE_STALE
STILL_HOOK, STILL_ORIG, STILL_STALE, LUT_ORIG_RT = (
    V85.STILL_HOOK, V85.STILL_ORIG, V85.STILL_STALE, V85.LUT_ORIG_RT)
VIS_SITE, VIS_ORIG, VIS_APPLY, VIS_REAPPLY, LOCK13_ACQ, LOCK13_REL = (
    V85.VIS_SITE, V85.VIS_ORIG, V85.VIS_APPLY, V85.VIS_REAPPLY, V85.LOCK13_ACQ, V85.LOCK13_REL)
REC_LIMIT_SITE, REC_LIMIT_ORIG, REC_LIMIT_PATCH = (
    V85.REC_LIMIT_SITE, V85.REC_LIMIT_ORIG, V85.REC_LIMIT_PATCH)
FS_PARSE, FS_OPEN, FS_READ, FS_WRITE, FS_CLOSE, FS_FLUSH, DCACHE_CLEAN = (
    V85.FS_PARSE, V85.FS_OPEN, V85.FS_READ, V85.FS_WRITE, V85.FS_CLOSE, V85.FS_FLUSH, V85.DCACHE_CLEAN)
LOWBUF, GUARD_VA, STATE_VA = V85.LOWBUF, V85.GUARD_VA, V85.STATE_VA
STATE_MAGIC = 0x4E563836                                          # 'NV86'
CFG_MAGIC, CFG_XOR, STATE_BYTES, PATH_LUTS = V85.CFG_MAGIC, V85.CFG_XOR, V85.STATE_BYTES, V85.PATH_LUTS
S_TRIG, S_HOLD, S_REPLAY, S_REPLAY_KEY, S_PREV_RAW, S_VIS_HITS, S_HOME_ROW = (
    V85.S_TRIG, V85.S_HOLD, V85.S_REPLAY, V85.S_REPLAY_KEY, V85.S_PREV_RAW,
    V85.S_VIS_HITS, V85.S_HOME_ROW)
S_PRE_RET_B, S_TEST_STEP_B, S_TEST_TAKEN_B, S_EXT_LUTS_B = (
    V85.S_PRE_RET_B, V85.S_TEST_STEP_B, V85.S_TEST_TAKEN_B, V85.S_EXT_LUTS_B)
S_LUT2_FILM_B, S_LUT2_STR_B, S_PICK_TGT_B, S_OVL_GUIDE_B, S_OVL_SAFE_B = (
    V85.S_LUT2_FILM_B, V85.S_LUT2_STR_B, V85.S_PICK_TGT_B, V85.S_OVL_GUIDE_B, V85.S_OVL_SAFE_B)
S_NIGHT_LVL_B, S_AE_MINSS_B, S_AE_ISO_B, S_OVL_REC_B, S_VID_MODE_B = (
    V85.S_NIGHT_LVL_B, V85.S_AE_MINSS_B, V85.S_AE_ISO_B, V85.S_OVL_REC_B, V85.S_VID_MODE_B)

# ---- v8.6 Section Layout (within 128 KiB: 0x847D0000..0x847EFFFF) ----
INST_OFF, INST_MAX = V85.INST_OFF, V85.INST_MAX
FS_WRITE_OFF, FS_WRITE_MAX = V85.FS_WRITE_OFF, V85.FS_WRITE_MAX
CFG_READ_OFF, CFG_READ_MAX = V85.CFG_READ_OFF, V85.CFG_READ_MAX
SYNC_OFF, SYNC_MAX = V85.SYNC_OFF, V85.SYNC_MAX
HELPER_OFF, HELPER_MAX = V85.HELPER_OFF, V85.HELPER_MAX
PATHS_OFF, PATHS_MAX = V85.PATHS_OFF, V85.PATHS_MAX
TRAMP_OFF, TRAMP_MAX = V85.TRAMP_OFF, V85.TRAMP_MAX
SWAP_OFF, SWAP_MAX = V85.SWAP_OFF, V85.SWAP_MAX
TEXT_OFF, TEXT_MAX = V85.TEXT_OFF, V85.TEXT_MAX
TOGGLE_OFF, TOGGLE_MAX = V85.TOGGLE_OFF, V85.TOGGLE_MAX
FMT_U32_OFF, FMT_U32_MAX = V85.FMT_U32_OFF, V85.FMT_U32_MAX
DRAW_OFF, DRAW_MAX = V85.DRAW_OFF, V85.DRAW_MAX
BG_TASK_OFF, BG_TASK_MAX = V85.BG_TASK_OFF, V85.BG_TASK_MAX
REDRAW_OFF, REDRAW_MAX = V85.REDRAW_OFF, V85.REDRAW_MAX
ERASE_OFF, ERASE_MAX = V85.ERASE_OFF, V85.ERASE_MAX
VID_APPLY_OFF, VID_APPLY_MAX = V85.VID_APPLY_OFF, V85.VID_APPLY_MAX
AE_NIGHT_OFF, AE_NIGHT_MAX = V85.AE_NIGHT_OFF, V85.AE_NIGHT_MAX
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = V85.LIVE_TRAMP_OFF, V85.LIVE_TRAMP_MAX
STILL_TRAMP_OFF, STILL_TRAMP_MAX = V85.STILL_TRAMP_OFF, V85.STILL_TRAMP_MAX
LUT_STUB_OFF, LUT_STUB_MAX = V85.LUT_STUB_OFF, V85.LUT_STUB_MAX
KEY_STUB_OFF, KEY_STUB_MAX = V85.KEY_STUB_OFF, V85.KEY_STUB_MAX
VIS_HOOK_OFF, VIS_HOOK_MAX = V85.VIS_HOOK_OFF, V85.VIS_HOOK_MAX
VIS_REAP_OFF, VIS_REAP_MAX = V85.VIS_REAP_OFF, V85.VIS_REAP_MAX
LUT_READ_OFF, LUT_READ_MAX = V85.LUT_READ_OFF, V85.LUT_READ_MAX
WIDTH_OFF, WIDTH_MAX = V85.WIDTH_OFF, V85.WIDTH_MAX
DATA_OFF, DATA_MAX = V85.DATA_OFF, V85.DATA_MAX
FONT_OFF, FONT_MAX = V85.FONT_OFF, V85.FONT_MAX
ID_LUT_OFF = V85.ID_LUT_OFF
TABLE_BYTES, FILM_COUNT, FILMS_OFF, PLUGIN_SIZE, SECTION_BYTES = (
    V85.TABLE_BYTES, V85.FILM_COUNT, V85.FILMS_OFF, V85.PLUGIN_SIZE, V85.SECTION_BYTES)

INST_VA, FS_WRITE_VA, CFG_READ_VA, SYNC_VA = V85.INST_VA, V85.FS_WRITE_VA, V85.CFG_READ_VA, V85.SYNC_VA
HELPER_VA, PATH_LOG_VA, PATH_CFG_VA, PATH_LUTS_VA = (
    V85.HELPER_VA, V85.PATH_LOG_VA, V85.PATH_CFG_VA, V85.PATH_LUTS_VA)
TRAMP_VA, SWAP_VA, TEXT_VA, TOGGLE_VA, FMT_U32_VA = (
    V85.TRAMP_VA, V85.SWAP_VA, V85.TEXT_VA, V85.TOGGLE_VA, V85.FMT_U32_VA)
DRAW_VA, BG_TASK_VA, REDRAW_VA, ERASE_VA = V85.DRAW_VA, V85.BG_TASK_VA, V85.REDRAW_VA, V85.ERASE_VA
VID_APPLY_VA, AE_NIGHT_VA = V85.VID_APPLY_VA, V85.AE_NIGHT_VA
LIVE_TRAMP_VA, STILL_TRAMP_VA, LUT_STUB_VA, KEY_STUB_VA = (
    V85.LIVE_TRAMP_VA, V85.STILL_TRAMP_VA, V85.LUT_STUB_VA, V85.KEY_STUB_VA)
VIS_HOOK_VA, VIS_REAP_VA, LUT_READ_VA = V85.VIS_HOOK_VA, V85.VIS_REAP_VA, V85.LUT_READ_VA
WIDTH_VA, DATA_VA, FONT_VA, ID_LUT_VA, FILMS_VA = (
    V85.WIDTH_VA, V85.DATA_VA, V85.FONT_VA, V85.ID_LUT_VA, V85.FILMS_VA)
VIEW_W, VIEW_H, PANEL_STRIDE, ERASE_BYTES, FTR_TXT_Y = (
    V85.VIEW_W, V85.VIEW_H, V85.PANEL_STRIDE, V85.ERASE_BYTES, V85.FTR_TXT_Y)


def build_swap_v86() -> bytes:
    """v8.6 Swap Hook: identical to hardware-verified v8.5, but draws live overlays onto the INCOMING back buffer!"""
    src_text = inspect.getsource(V85.build_swap_v85)
    # Flip [r7, #0x0e] == 0 -> draw on r11 (back buffer being presented!), == 1 -> draw on r10!
    src_text = src_text.replace(
        '"ldrh r2, [r7, #0x0e]", "cmp r2, #0", "beq sw_b0", "mov r8, r11", "b sw_b1",',
        '"ldrh r2, [r7, #0x0e]", "cmp r2, #0", "bne sw_b0", "mov r8, r11", "b sw_b1",'
    )
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_swap_v85"]()


def build_vid_apply_v86() -> bytes:
    """v8.6 Fail-Closed Video Apply:
    1. 29:59 recording timer (0x84C35A8C: 0xD301 <-> 0xE001), zero-write skip.
    2. In-Camera Playable Open Gate 4:3 (3328x2496, eng=0x33) & Cinema 4K (4096x2160, eng=0x1C):
       Patches Q23 row (0x8446E730) +0x20/+0x2C/+0x30 while keeping MP4 container (+0x04=1),
       playable 23.976p rate class (+0x08=0), and playable 'Q23' PANA tag (+0x34='Q23\\0')!
       Recording-guarded ([0x08030738] != 5/6), fail-closed tag check, zero-write skip!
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

        # ---- 2. Open Gate 4:3 (eng=0x33) & Cinema 4K (eng=0x1C) via Q23 RAM row (0x8446E730) ----
        *S.mm("r0", REC_STATE_VA), "ldr r0, [r0]",
        "cmp r0, #5", "beq q23_skip", "cmp r0, #6", "beq q23_skip",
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
        "ldr r0, [r4, #0x20]", "cmp r0, r1", "beq q23_skip",      # Zero-write skip if already matching!
        "q23_wr:",
        "str r1, [r4, #0x20]",
        "str r2, [r4, #0x2c]",
        "str r2, [r4, #0x30]",
        "mov r0, r4", "movs r1, #0x40", *S.mm("r12", DCACHE_CLEAN), "blx r12",
        "q23_skip:",
        "pop {r3-r6, pc}",
    ]
    return S.assemble(src, VID_APPLY_VA, "vid_apply_v86")


def build_key_stub_v86() -> bytes:
    """v8.6 Key Handler: restores half-shutter (0x100) + AF/AE (0x400) instant close ('tst r5, #0x500 -> do_close')!"""
    src_text = inspect.getsource(V82.build_key_stub_v82)
    # 1. Restore half-shutter (0x100) + AF/AE (0x400) instant close right at io_run: (exact v7.3 line!)
    src_text = src_text.replace(
        '"io_run:",\n        "tst r5, #0x1f", "beq do_mt",',
        '"io_run:",\n        *S.mm("r2", 0x500), "tst r5, r2", "bne do_close",\n        "tst r5, #0x1f", "beq do_mt",'
    )
    # 2. Apply v8.3 Open Gate 4:3 & Cinema 4K toggles + reset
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
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_key_stub_v82"]()


def _sync_vas() -> None:
    V85._sync_vas()
    for name in ("INST_VA", "FS_WRITE_VA", "CFG_READ_VA", "SYNC_VA", "HELPER_VA",
                 "PATH_LOG_VA", "PATH_CFG_VA", "PATH_LUTS_VA", "TRAMP_VA", "SWAP_VA", "TEXT_VA",
                 "TOGGLE_VA", "FMT_U32_VA", "DRAW_VA", "BG_TASK_VA", "REDRAW_VA", "ERASE_VA",
                 "VID_APPLY_VA", "AE_NIGHT_VA", "LIVE_TRAMP_VA", "STILL_TRAMP_VA", "LUT_STUB_VA",
                 "KEY_STUB_VA", "VIS_HOOK_VA", "VIS_REAP_VA", "LUT_READ_VA", "WIDTH_VA", "DATA_VA",
                 "FONT_VA", "ID_LUT_VA", "FILMS_VA", "WORK_LUT_VA", "STOCK_BUF_VA", "PLUGIN_SIZE",
                 "STATE_MAGIC", "STATE_BYTES", "CFG_MAGIC", "SW30_MASK", "DATA_MAX", "FONT_MAX",
                 "S_OVL_REC_B", "S_VID_MODE_B"):
        for mod in (V2, V3, V31, V34, V35, V40, V41, V42, V50, V60, V61, V70, V73, V80, V81, V82, V83, V84, V85):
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
    str_src = str_src.replace('"about_v": "NOVA V8.1"', '"about_v": "NOVA V8.6"')
    str_src = str_src.replace('"ht4_0": "NOVA V8.1"', '"ht4_0": "NOVA V8.6"')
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
        ("cfg_read_v86", V73.build_cfg_read_v73(), CFG_READ_OFF, CFG_READ_MAX),
        ("sync_v40", V40.build_sync_v40(), SYNC_OFF, SYNC_MAX),
        ("helper", V2.build_helper(), HELPER_OFF, HELPER_MAX),
        ("tramp", V2.build_tramp(), TRAMP_OFF, TRAMP_MAX),
        ("swap_v86", build_swap_v86(), SWAP_OFF, SWAP_MAX),
        ("text_aa_v73", V73.build_text_aa_v73(), TEXT_OFF, TEXT_MAX),
        ("toggle", V31.build_toggle_pill_30(), TOGGLE_OFF, TOGGLE_MAX),
        ("fmt_u32_v81", V81.build_fmt_u32_v81(sym), FMT_U32_OFF, FMT_U32_MAX),
        ("draw_v83", V83.build_draw_v83(sym), DRAW_OFF, DRAW_MAX),
        ("bg_task_v82", V82.build_bg_task_v82(), BG_TASK_OFF, BG_TASK_MAX),
        ("redraw_v42", V42.build_redraw_v42(), REDRAW_OFF, REDRAW_MAX),
        ("erase", V31.build_erase_v31(), ERASE_OFF, ERASE_MAX),
        ("vid_apply_v86", build_vid_apply_v86(), VID_APPLY_OFF, VID_APPLY_MAX),
        ("ae_night_v84", V84.build_ae_night_apply_v84(sym), AE_NIGHT_OFF, AE_NIGHT_MAX),
        ("live_tramp", V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt86"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st86"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub_v70", V70.build_lut_stub_v70(sym), LUT_STUB_OFF, LUT_STUB_MAX),
        ("key_stub_v86", build_key_stub_v86(), KEY_STUB_OFF, KEY_STUB_MAX),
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
        "version": "v8.6-zh", "path": OUT, "size": len(img), "sha256": sha, "glyphs": n_glyphs,
        "q23_row_va": hex(Q23_ROW_VA), "half_shutter_close": True, "backbuf_overlays": True,
        "budget": budget,
    }
    with open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2, ensure_ascii=False)
    print(f"BUILT NOVA v8.6 ZH (Half-Shutter Close + Playable Q23 OpenGate/C4K + BackBuf Tally): "
          f"{OUT} ({len(img)} B) glyphs={n_glyphs} sha256={sha}")
    for n, c, _, mx in parts:
        print(f"  {n:14s}: {len(c):5d} / {mx:5d} B")


if __name__ == "__main__":
    main()
