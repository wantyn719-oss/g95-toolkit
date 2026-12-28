#!/usr/bin/env python3
"""G95 NOVA v7.1 — Fixes v7.0 GPU Blit Race & Auto-Save Card-Detect Gate (Rule 10 + Rule 13 + Rule 14 + Rule 15).

Fixes over v7.0 (incident_2026-12-15_v70_blit_gpu_race.json):
  1. Eliminates half-screen cutoff & leftover menu on close:
     - Replaces redraw_v70 (which copied GPU-active buf_back -> buf_front) with proven V42.build_redraw_v42().
     - Enforces single-threaded framebuffer ownership: bg_task_v71 NEVER calls REDRAW_VA directly; it sets
       S_FLAGS |= 0x80 after saving, and key_stub_v71 refreshes the top bar safely on the next scan.
  2. Fixes Background Auto-Save card gate & adds telemetry:
     - Uses verified G95 hardware SD card-detect function CARD_PRESENT_FN (0x0426612C -> runtime via g95_addr,
       r0=0 -> returns 1 when SD card is physically inserted, 0 when removed).
     - Records S_BG_TID (0xF0), S_BG_TICKS (0xF4), S_BG_SAVES (0xF8) directly inside STATE_VA (G95MENU.BIN).
  3. Retains True 3D LUT Composition (lut9_compose, 0 LSB error) + Safe 4K 100M Lock + 29:59 Unlimited Recording.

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
import g95_nova_v7_0_zh_build as V70                              # noqa: E402

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v7_1_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "nova_v7_1_zh_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT

# ---- Verified G95 RTOS & Hardware Status Addresses (all program code via g95_addr!) ----
ACRE_TSK = V70.ACRE_TSK
DLY_TSK = V70.DLY_TSK
CARD_PRESENT_FN = A.program_link_to_runtime(0x0426612C) | 1       # r0=0 -> returns 1 if SD card present, 0 if removed
TASK_PTR_ARR = V70.TASK_PTR_ARR
THRD_MAGIC = V70.THRD_MAGIC

BG_CTSK_VA = V70.BG_CTSK_VA
BG_TASK_ID_VA = V70.BG_TASK_ID_VA
BG_SAVES_VA = V70.BG_SAVES_VA
BG_LAST_KEY_VA = V70.BG_LAST_KEY_VA
BG_STACK_VA = V70.BG_STACK_VA
BG_STACK_SIZE = V70.BG_STACK_SIZE
WORK_LUT_VA = V70.WORK_LUT_VA
LUT2_TMP_VA = V70.LUT2_TMP_VA
STOCK_BUF_VA = V70.STOCK_BUF_VA

# New telemetry slots inside STATE_VA (0xF0..0xFB, right between S_PRESETS 0xC0..0xEF and S_PRE_RET_B 0xFC!)
S_BG_TID = 0xF0
S_BG_TICKS = 0xF4
S_BG_SAVES = 0xF8

KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = (
    V70.KEY_SITE, V70.KEY_ORIG, V70.KEY_TARGET, V70.KEY_STATE)
MUTE_MASK, HOLD_SCANS, SW30_MASK, K_HALF, KA_BIT = (
    V70.MUTE_MASK, V70.HOLD_SCANS, V70.SW30_MASK, V70.K_HALF, V70.KA_BIT)
FUNNEL_SITE, FUNNEL_ORIG, FUNNEL_CONT, SCREEN_CTX, EGL_WAIT_CLIENT = (
    V70.FUNNEL_SITE, V70.FUNNEL_ORIG, V70.FUNNEL_CONT, V70.SCREEN_CTX, V70.EGL_WAIT_CLIENT)
LIVE_HOOK, LIVE_ORIG, LIVE_STALE = V70.LIVE_HOOK, V70.LIVE_ORIG, V70.LIVE_STALE
STILL_HOOK, STILL_ORIG, STILL_STALE, LUT_ORIG_RT = (
    V70.STILL_HOOK, V70.STILL_ORIG, V70.STILL_STALE, V70.LUT_ORIG_RT)
VIS_SITE, VIS_ORIG, VIS_APPLY, VIS_REAPPLY, LOCK13_ACQ, LOCK13_REL = (
    V70.VIS_SITE, V70.VIS_ORIG, V70.VIS_APPLY, V70.VIS_REAPPLY, V70.LOCK13_ACQ, V70.LOCK13_REL)
REC_LIMIT_SITE, REC_LIMIT_ORIG, REC_LIMIT_PATCH = (
    V70.REC_LIMIT_SITE, V70.REC_LIMIT_ORIG, V70.REC_LIMIT_PATCH)
FS_PARSE, FS_OPEN, FS_READ, FS_WRITE, FS_CLOSE, FS_FLUSH, DCACHE_CLEAN = (
    V70.FS_PARSE, V70.FS_OPEN, V70.FS_READ, V70.FS_WRITE, V70.FS_CLOSE, V70.FS_FLUSH, V70.DCACHE_CLEAN)
LOWBUF, GUARD_VA, STATE_VA = V70.LOWBUF, V70.GUARD_VA, V70.STATE_VA
STATE_MAGIC = 0x4E563731                                          # 'NV71'
CFG_MAGIC, CFG_XOR, CFG_BYTES = V70.CFG_MAGIC, V70.CFG_XOR, V70.CFG_BYTES
STATE_BYTES = V70.STATE_BYTES
PATH_LUTS = V70.PATH_LUTS

S_TRIG, S_HOLD, S_REPLAY, S_REPLAY_KEY, S_PREV_RAW, S_VIS_HITS, S_HOME_ROW, S_PRESETS = (
    V70.S_TRIG, V70.S_HOLD, V70.S_REPLAY, V70.S_REPLAY_KEY, V70.S_PREV_RAW,
    V70.S_VIS_HITS, V70.S_HOME_ROW, V70.S_PRESETS)
S_PRE_RET_B, S_TEST_STEP_B, S_TEST_TAKEN_B, S_EXT_LUTS_B = (
    V70.S_PRE_RET_B, V70.S_TEST_STEP_B, V70.S_TEST_TAKEN_B, V70.S_EXT_LUTS_B)
S_LUT2_FILM_B, S_LUT2_STR_B, S_PICK_TGT_B, S_OVL_GUIDE_B, S_OVL_SAFE_B = (
    V70.S_LUT2_FILM_B, V70.S_LUT2_STR_B, V70.S_PICK_TGT_B, V70.S_OVL_GUIDE_B, V70.S_OVL_SAFE_B)

INST_OFF, INST_MAX = V70.INST_OFF, V70.INST_MAX
FS_WRITE_OFF, FS_WRITE_MAX = V70.FS_WRITE_OFF, V70.FS_WRITE_MAX
CFG_READ_OFF, CFG_READ_MAX = V70.CFG_READ_OFF, V70.CFG_READ_MAX
SYNC_OFF, SYNC_MAX = V70.SYNC_OFF, V70.SYNC_MAX
HELPER_OFF, HELPER_MAX = V70.HELPER_OFF, V70.HELPER_MAX
PATHS_OFF, PATHS_MAX = V70.PATHS_OFF, V70.PATHS_MAX
TRAMP_OFF, TRAMP_MAX = V70.TRAMP_OFF, V70.TRAMP_MAX
SWAP_OFF, SWAP_MAX = V70.SWAP_OFF, V70.SWAP_MAX
TEXT_OFF, TEXT_MAX = V70.TEXT_OFF, V70.TEXT_MAX
TOGGLE_OFF, TOGGLE_MAX = V70.TOGGLE_OFF, V70.TOGGLE_MAX
DRAW_OFF, DRAW_MAX = V70.DRAW_OFF, V70.DRAW_MAX
BG_TASK_OFF, BG_TASK_MAX = V70.BG_TASK_OFF, V70.BG_TASK_MAX
REDRAW_OFF, REDRAW_MAX = V70.REDRAW_OFF, V70.REDRAW_MAX
ERASE_OFF, ERASE_MAX = V70.ERASE_OFF, V70.ERASE_MAX
VID_APPLY_OFF, VID_APPLY_MAX = V70.VID_APPLY_OFF, V70.VID_APPLY_MAX
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = V70.LIVE_TRAMP_OFF, V70.LIVE_TRAMP_MAX
STILL_TRAMP_OFF, STILL_TRAMP_MAX = V70.STILL_TRAMP_OFF, V70.STILL_TRAMP_MAX
LUT_STUB_OFF, LUT_STUB_MAX = V70.LUT_STUB_OFF, V70.LUT_STUB_MAX
KEY_STUB_OFF, KEY_STUB_MAX = V70.KEY_STUB_OFF, V70.KEY_STUB_MAX
VIS_HOOK_OFF, VIS_HOOK_MAX = V70.VIS_HOOK_OFF, V70.VIS_HOOK_MAX
VIS_REAP_OFF, VIS_REAP_MAX = V70.VIS_REAP_OFF, V70.VIS_REAP_MAX
LUT_READ_OFF, LUT_READ_MAX = V70.LUT_READ_OFF, V70.LUT_READ_MAX
WIDTH_OFF, WIDTH_MAX = V70.WIDTH_OFF, V70.WIDTH_MAX
DATA_OFF, DATA_MAX = V70.DATA_OFF, V70.DATA_MAX
FONT_OFF, FONT_MAX = V70.FONT_OFF, V70.FONT_MAX
ID_LUT_OFF, TABLE_BYTES, FILM_COUNT, FILMS_OFF, PLUGIN_SIZE, SECTION_BYTES = (
    V70.ID_LUT_OFF, V70.TABLE_BYTES, V70.FILM_COUNT, V70.FILMS_OFF, V70.PLUGIN_SIZE, V70.SECTION_BYTES)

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
    V70.VIEW_W, V70.VIEW_H, V70.PANEL_STRIDE, V70.ERASE_BYTES, V70.FTR_TXT_Y)


def build_installer_v71(new_key: int, new_fb: int, new_live: int, new_still: int, new_vis: int) -> bytes:
    """v7.1 Installer: records S_BG_TID in STATE_VA so G95MENU.BIN shows exact acre_tsk result."""
    src = [
        "push {r4-r11, lr}", "sub sp, #0x20",
        *S.mm("r5", STATE_VA),
        "ldr r0, [r5, #%d]" % V2.S_MAGIC, *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "beq warm",
        "mov r0, r5", "movs r1, #0", *S.mm("r2", STATE_BYTES),
        "zlp:", "str r1, [r0], #4", "subs r2, #4", "bne zlp",
        *S.mm("r0", STATE_MAGIC), "str r0, [r5, #%d]" % V2.S_MAGIC,
        "movs r0, #10", "str r0, [r5, #%d]" % V2.S_STRENGTH,
        "movs r0, #1", "str r0, [r5, #%d]" % V2.S_LUT_VER,
        "movs r0, #0", "str r0, [r5, #%d]" % S_TRIG, "str r0, [r5, #%d]" % V2.S_VID_RATE,
        "strb r0, [r5, #%d]" % S_LUT2_FILM_B, "strb r0, [r5, #%d]" % S_LUT2_STR_B,
        *S.mm("r1", BG_LAST_KEY_VA), "str r0, [r1]",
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
        "ldr.w r2, [r1, #0xd8]", *S.mm("r3", BG_TASK_VA | 1), "cmp r2, r3", "beq bg_keep",
        "bg_spawn:",
        *S.mm("r0", BG_CTSK_VA),
        "movs r1, #2", "str r1, [r0, #0]",
        "movs r1, #0", "str r1, [r0, #4]",
        *S.mm("r1", BG_TASK_VA | 1), "str r1, [r0, #8]",
        "movs r1, #150", "str r1, [r0, #12]",
        *S.mm("r1", BG_STACK_SIZE), "str r1, [r0, #16]",
        *S.mm("r1", BG_STACK_VA), "str r1, [r0, #20]",
        *S.mm("r12", ACRE_TSK), "blx r12",
        "str r0, [r6]",
        "bg_keep:",
        "ldr r0, [r6]", "str r0, [r5, #%d]" % S_BG_TID,
        *S.mm("r4", LOWBUF), "mov r6, r5", "mov r7, r4", "movs r0, #%d" % (STATE_BYTES // 4),
        "cl:", "ldr r1, [r6], #4", "str r1, [r7], #4", "subs r0, #1", "bne cl",
        "mov r0, r4", "movs r1, #%d" % STATE_BYTES, *S.mm("r2", PATH_LOG_VA),
        f"bl #{FS_WRITE_VA:#x}",
        "add sp, #0x20", "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, INST_VA, "installer_v71"), INST_VA,
        [LUT_READ_VA, CFG_READ_VA, VID_APPLY_VA, FS_WRITE_VA, SYNC_VA, FS_WRITE_VA])


def build_bg_task_v71() -> bytes:
    """Safe Background Auto-Save RTOS Task (v7.1):
    - Uses verified G95 hardware card-detect 0x0426612C(0) == 1 (replaces unverified 0x0614EDC4 == 2!).
    - NEVER touches framebuffer (sets S_FLAGS |= 0x80 so key_stub_v71 refreshes top bar single-threaded!).
    - Records S_BG_TICKS (0xF4) and S_BG_SAVES (0xF8) inside STATE_VA.
    """
    src = [
        "push {r4-r7, lr}",
        *S.mm("r5", STATE_VA),
        "bg_loop:",
        "movs r0, #250",
        *S.mm("r12", DLY_TSK), "blx r12",
        "ldr r0, [r5, #%d]" % V2.S_MAGIC, *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "bne bg_loop",
        "ldr r0, [r5, #%d]" % S_BG_TICKS, "adds r0, #1", "str r0, [r5, #%d]" % S_BG_TICKS,
        "ldr r0, [r5, #%d]" % V2.S_FLAGS, "tst r0, #8", "beq bg_loop",
        "ldr r1, [r5, #%d]" % V2.S_SCANS,
        *S.mm("r2", BG_LAST_KEY_VA), "ldr r2, [r2]",
        "subs r1, r1, r2", "cmp r1, #35", "blo bg_loop",
        # Verified G95 hardware SD card-detect: 0x0426612C(0) == 1
        "movs r0, #0", *S.mm("r12", CARD_PRESENT_FN), "blx r12",
        "cmp r0, #1", "bne bg_loop",
        # Clear cfg_dirty before write
        "ldr r0, [r5, #%d]" % V2.S_FLAGS, "bic r0, r0, #8", "str r0, [r5, #%d]" % V2.S_FLAGS,
        # Pack exact 68 B G95CFG.BIN into LOWBUF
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
        "ldr r0, [r5, #%d]" % S_BG_SAVES, "adds r0, #1", "str r0, [r5, #%d]" % S_BG_SAVES,
        *S.mm("r0", BG_SAVES_VA), "ldr r1, [r0]", "adds r1, #1", "str r1, [r0]",
        # Request single-threaded top-bar refresh on key_stub_v71 (bit 7 = 0x80)
        "ldr r0, [r5, #%d]" % V2.S_FLAGS, "orr r0, r0, #0x80", "str r0, [r5, #%d]" % V2.S_FLAGS,
        "b bg_loop",
    ]
    return S.fix_external_bls(S.assemble(src, BG_TASK_VA, "bg_task_v71"), BG_TASK_VA, [FS_WRITE_VA])


def build_key_stub_v71() -> bytes:
    """v7.1 Key Handler: single-threaded owner of REDRAW_VA/ERASE_VA; consumes S_FLAGS & 0x80 from bg_task_v71."""
    # Take V70's key_stub logic and add 4 instructions at io_no_ka: if (r5==0 && (S_FLAGS & 0x80)) clear 0x80 and b do_rd!
    # Also clear 0x80 in do_close so stale refresh never fires!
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
        "bic r1, r1, #0xe5", "str r1, [r3, #%d]" % V2.S_FLAGS,
        *S.mm("r6", GUARD_VA), "movs r2, #0", "str r2, [r6]",
        f"bl #{ERASE_VA:#x}", "b ks_done",
        "chk_pb_close:",
        "tst r5, #0x200", "beq chk_open",
        "tst r1, #1", "beq chk_open",
        "bic r1, r1, #0xe5", "str r1, [r3, #%d]" % V2.S_FLAGS,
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
        "orr r1, r1, #0x51", "bic r1, r1, #0x80", "str r1, [r3, #%d]" % V2.S_FLAGS,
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
        "cmp r5, #0", "beq chk_bg_rd",
        "ldr r2, [r3, #%d]" % V2.S_FLAGS, "orr r2, r2, #0x40", "str r2, [r3, #%d]" % V2.S_FLAGS,
        "ldr r2, [r3, #%d]" % V2.S_SCANS, *S.mm("r6", BG_LAST_KEY_VA), "str r2, [r6]",
        "b io_disp",
        # Single-threaded top-bar refresh requested by bg_task_v71 after auto-save!
        "chk_bg_rd:",
        "ldr r2, [r3, #%d]" % V2.S_FLAGS, "tst r2, #0x80", "beq do_mt",
        "bic r2, r2, #0x80", "str r2, [r3, #%d]" % V2.S_FLAGS,
        "b do_rd",
        "io_disp:",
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
        "ldr r1, [r3, #%d]" % V2.S_FLAGS, "bic r1, r1, #0xc1", "orr r1, r1, #4", "str r1, [r3, #%d]" % V2.S_FLAGS,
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
        S.assemble(src, KEY_STUB_VA, "key_stub_v71"), KEY_STUB_VA,
        [KEY_TARGET, ERASE_VA, ERASE_VA, VIS_REAP_VA, VIS_REAP_VA, REDRAW_VA,
         VID_APPLY_VA, VID_APPLY_VA, VID_APPLY_VA, REDRAW_VA, ERASE_VA, VIS_REAP_VA])


def _sync_vas() -> None:
    V70._sync_vas()
    for name in ("INST_VA", "FS_WRITE_VA", "CFG_READ_VA", "SYNC_VA", "HELPER_VA",
                 "PATH_LOG_VA", "PATH_CFG_VA", "PATH_LUTS_VA", "TRAMP_VA", "SWAP_VA", "TEXT_VA",
                 "TOGGLE_VA", "DRAW_VA", "REDRAW_VA", "ERASE_VA", "VID_APPLY_VA",
                 "LIVE_TRAMP_VA", "STILL_TRAMP_VA", "LUT_STUB_VA", "KEY_STUB_VA",
                 "VIS_HOOK_VA", "VIS_REAP_VA", "LUT_READ_VA", "WIDTH_VA", "DATA_VA", "FONT_VA",
                 "ID_LUT_VA", "FILMS_VA", "WORK_LUT_VA", "STOCK_BUF_VA", "PLUGIN_SIZE",
                 "STATE_MAGIC", "STATE_BYTES", "CFG_MAGIC", "SW30_MASK", "DATA_MAX", "FONT_MAX"):
        for mod in (V2, V3, V31, V34, V35, V40, V41, V42, V43, V44, V50, V60, V61, V70):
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

    widths, font_bytes, data_sec, sym, n_glyphs = V70.build_v70_strings_and_font()
    parts = [
        ("installer", build_installer_v71(new_key, new_fb, new_live, new_still, new_vis), INST_OFF, INST_MAX),
        ("fs_write", V2.build_fs_write(), FS_WRITE_OFF, FS_WRITE_MAX),
        ("cfg_read", V41.build_cfg_read_v41(), CFG_READ_OFF, CFG_READ_MAX),
        ("sync_v40", V40.build_sync_v40(), SYNC_OFF, SYNC_MAX),
        ("helper", V2.build_helper(), HELPER_OFF, HELPER_MAX),
        ("tramp", V2.build_tramp(), TRAMP_OFF, TRAMP_MAX),
        ("swap_v60", V60.build_swap_v60(), SWAP_OFF, SWAP_MAX),
        ("text_aa", V3.build_text_aa(), TEXT_OFF, TEXT_MAX),
        ("toggle", V31.build_toggle_pill_30(), TOGGLE_OFF, TOGGLE_MAX),
        ("draw_v71", V61.build_draw_v61(sym), DRAW_OFF, DRAW_MAX),
        ("bg_task_v71", build_bg_task_v71(), BG_TASK_OFF, BG_TASK_MAX),
        ("redraw_v42", V42.build_redraw_v42(), REDRAW_OFF, REDRAW_MAX),
        ("erase", V31.build_erase_v31(), ERASE_OFF, ERASE_MAX),
        ("vid_apply", V61.build_vid_apply_v61(), VID_APPLY_OFF, VID_APPLY_MAX),
        ("live_tramp", V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt71"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st71"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub", V70.build_lut_stub_v70(sym), LUT_STUB_OFF, LUT_STUB_MAX),
        ("key_stub", build_key_stub_v71(), KEY_STUB_OFF, KEY_STUB_MAX),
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
        "acre_tsk": hex(ACRE_TSK), "dly_tsk": hex(DLY_TSK), "card_present_fn": hex(CARD_PRESENT_FN),
        "bg_task_va": hex(BG_TASK_VA), "bg_stack_va": hex(BG_STACK_VA),
        "width_va": hex(WIDTH_VA), "font_va": hex(FONT_VA),
        "films_va": hex(FILMS_VA), "film_flags_va": hex(sym["film_flags"]),
        "glyph_count": n_glyphs, "budget": budget,
    }
    with open(REPORT, "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=2)
    print(f"BUILT NOVA v7.1 ZH (Fix GPU Blit Race + Single-Thread Redraw + HW Card-Detect Auto-Save): {OUT} ({PLUGIN_SIZE} B) glyphs={n_glyphs} sha256={sha}")


if __name__ == "__main__":
    main()
