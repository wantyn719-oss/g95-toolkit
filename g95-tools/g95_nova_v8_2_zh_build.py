#!/usr/bin/env python3
"""G95 NOVA v8.2 — Live Rec Tally Red Frame + Recording-Safe Auto-Save Guard + Shutter/Power Count + Night Red + Min Shutter + Auto-ISO.

Upgrades over v8.1 (AGENTS Rules 0, 13, 14, 15):
  1. Live Recording Red Frame / Rec Tally (Page 3 Row 2: 构图与叠加层 -> 录制红框):
     - Reads G95's verified movie recorder state [0x08030738] (from 06_postboot2.bin @ 0x04E13CD8: 5 or 6 = recording).
     - When enabled and recording, swap_v82 composites a crisp 4px bright red (0xEB2828FF, matching G85 NOVA ovl.c)
       border around the entire 864x480 Live View viewport (top, bottom, left, right)!
  2. Recording-Safe Background Auto-Save Guard:
     - bg_task_v82 checks [0x08030738] != 5 && != 6 before flushing A:\\G95CFG.BIN so SD writes NEVER happen during video recording.
  3. Persists S_OVL_REC_B in bit 23 of cfg_word2 (120 B v5 A:\\G95CFG.BIN) alongside all v8.1 features:
     Real Shutter/Power Count, Hardware Night Red Screen (1-5), Min Shutter Speed (8), Auto-ISO Limits (7),
     Silent Auto-Save Footer, 6..12 Expandable Presets, Nullable Stack LUT, 24-Film Style Cards.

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
import g95_nova_v5_0_zh_build as V50                              # noqa: E402
import g95_nova_v6_0_zh_build as V60                              # noqa: E402
import g95_nova_v6_1_zh_build as V61                              # noqa: E402
import g95_nova_v7_0_zh_build as V70                              # noqa: E402
import g95_nova_v7_3_zh_build as V73                              # noqa: E402
import g95_nova_v8_0_zh_build as V80                              # noqa: E402
import g95_nova_v8_1_zh_build as V81                              # noqa: E402

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v8_2_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
PLUGIN_LOAD = V81.PLUGIN_LOAD
HOLD_SCANS, SW30_MASK, MUTE_MASK = V81.HOLD_SCANS, V81.SW30_MASK, V81.MUTE_MASK

# Verified G95 Movie Recorder State (06_postboot2.bin @ 0x04E13CD8: [0x08030704 + 0x34] == 5 or 6 -> recording!)
REC_STATE_VA = 0x08030738
COL_REC_RED = 0xEB2828FF                                          # RGBA (R=235, G=40, B=40, A=255), matches NOVA ovl.c!

# Inherit all verified v8.1 addresses
CAMINFO_NVRAM_VA, SHUTTER_BUF_VA = V81.CAMINFO_NVRAM_VA, V81.SHUTTER_BUF_VA
ACRE_TSK, DLY_TSK, CARD_PRESENT_FN = V81.ACRE_TSK, V81.DLY_TSK, V81.CARD_PRESENT_FN
TASK_PTR_ARR, THRD_MAGIC = V81.TASK_PTR_ARR, V81.THRD_MAGIC
MTX_STATE_VA, MTX_TABLE_A_VA, MTX_TABLE_B_VA = V81.MTX_STATE_VA, V81.MTX_TABLE_A_VA, V81.MTX_TABLE_B_VA
NIGHT_ORIG_VA, NIGHT_SAVED_VA = V81.NIGHT_ORIG_VA, V81.NIGHT_SAVED_VA
AE_ENTRY_VA, AE_FLASH1_VA, AE_FLASH2_VA = V81.AE_ENTRY_VA, V81.AE_FLASH1_VA, V81.AE_FLASH2_VA
PRESETS_VA, PRE_CAP_VA, PRE_SCROLL_VA, PRE_SEL_VA = (
    V81.PRESETS_VA, V81.PRE_CAP_VA, V81.PRE_SCROLL_VA, V81.PRE_SEL_VA)
MAX_PRESETS, CFG_BYTES, CFG_VER = V81.MAX_PRESETS, V81.CFG_BYTES, V81.CFG_VER
BG_CTSK_VA, BG_TASK_ID_VA, BG_SAVES_VA, BG_LAST_KEY_VA = (
    V81.BG_CTSK_VA, V81.BG_TASK_ID_VA, V81.BG_SAVES_VA, V81.BG_LAST_KEY_VA)
BG_CFG_GEN_VA, BG_SAVED_GEN_VA, BG_UI_REQ_GEN_VA, BG_UI_SEEN_GEN_VA = (
    V81.BG_CFG_GEN_VA, V81.BG_SAVED_GEN_VA, V81.BG_UI_REQ_GEN_VA, V81.BG_UI_SEEN_GEN_VA)
BG_SESSION_DIRTY_VA = V81.BG_SESSION_DIRTY_VA
BG_STACK_VA, BG_STACK_SIZE = V81.BG_STACK_VA, V81.BG_STACK_SIZE
WORK_LUT_VA, LUT2_TMP_VA, STOCK_BUF_VA = V81.WORK_LUT_VA, V81.LUT2_TMP_VA, V81.STOCK_BUF_VA
S_BG_TID, S_BG_TICKS, S_BG_SAVES = V81.S_BG_TID, V81.S_BG_TICKS, V81.S_BG_SAVES
KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = V81.KEY_SITE, V81.KEY_ORIG, V81.KEY_TARGET, V81.KEY_STATE
FUNNEL_SITE, FUNNEL_ORIG, FUNNEL_CONT, SCREEN_CTX, EGL_WAIT_CLIENT = (
    V81.FUNNEL_SITE, V81.FUNNEL_ORIG, V81.FUNNEL_CONT, V81.SCREEN_CTX, V81.EGL_WAIT_CLIENT)
LIVE_HOOK, LIVE_ORIG, LIVE_STALE = V81.LIVE_HOOK, V81.LIVE_ORIG, V81.LIVE_STALE
STILL_HOOK, STILL_ORIG, STILL_STALE, LUT_ORIG_RT = (
    V81.STILL_HOOK, V81.STILL_ORIG, V81.STILL_STALE, V81.LUT_ORIG_RT)
VIS_SITE, VIS_ORIG, VIS_APPLY, VIS_REAPPLY, LOCK13_ACQ, LOCK13_REL = (
    V81.VIS_SITE, V81.VIS_ORIG, V81.VIS_APPLY, V81.VIS_REAPPLY, V81.LOCK13_ACQ, V81.LOCK13_REL)
REC_LIMIT_SITE, REC_LIMIT_ORIG, REC_LIMIT_PATCH = (
    V81.REC_LIMIT_SITE, V81.REC_LIMIT_ORIG, V81.REC_LIMIT_PATCH)
FS_PARSE, FS_OPEN, FS_READ, FS_WRITE, FS_CLOSE, FS_FLUSH, DCACHE_CLEAN = (
    V81.FS_PARSE, V81.FS_OPEN, V81.FS_READ, V81.FS_WRITE, V81.FS_CLOSE, V81.FS_FLUSH, V81.DCACHE_CLEAN)
LOWBUF, GUARD_VA, STATE_VA = V81.LOWBUF, V81.GUARD_VA, V81.STATE_VA
STATE_MAGIC = 0x4E563832                                          # 'NV82'
CFG_MAGIC, CFG_XOR, STATE_BYTES, PATH_LUTS = V81.CFG_MAGIC, V81.CFG_XOR, V81.STATE_BYTES, V81.PATH_LUTS
S_TRIG, S_HOLD, S_REPLAY, S_REPLAY_KEY, S_PREV_RAW, S_VIS_HITS, S_HOME_ROW = (
    V81.S_TRIG, V81.S_HOLD, V81.S_REPLAY, V81.S_REPLAY_KEY, V81.S_PREV_RAW,
    V81.S_VIS_HITS, V81.S_HOME_ROW)
S_PRE_RET_B, S_TEST_STEP_B, S_TEST_TAKEN_B, S_EXT_LUTS_B = (
    V81.S_PRE_RET_B, V81.S_TEST_STEP_B, V81.S_TEST_TAKEN_B, V81.S_EXT_LUTS_B)
S_LUT2_FILM_B, S_LUT2_STR_B, S_PICK_TGT_B, S_OVL_GUIDE_B, S_OVL_SAFE_B = (
    V81.S_LUT2_FILM_B, V81.S_LUT2_STR_B, V81.S_PICK_TGT_B, V81.S_OVL_GUIDE_B, V81.S_OVL_SAFE_B)
S_NIGHT_LVL_B, S_AE_MINSS_B, S_AE_ISO_B = V81.S_NIGHT_LVL_B, V81.S_AE_MINSS_B, V81.S_AE_ISO_B
S_OVL_REC_B = 0xFC                                                # 0=off, 1=4px red Rec Tally border!

# ---- v8.2 Section Layout (within 128 KiB: 0x847D0000..0x847EFFFF!) ----
INST_OFF, INST_MAX = 0x0020, 0x03C0
FS_WRITE_OFF, FS_WRITE_MAX = 0x03E0, 0x0060
CFG_READ_OFF, CFG_READ_MAX = 0x0440, 0x0080
SYNC_OFF, SYNC_MAX = 0x04C0, 0x0110
HELPER_OFF, HELPER_MAX = 0x05D0, 0x0020
PATHS_OFF, PATHS_MAX = 0x05F0, 0x0040
TRAMP_OFF, TRAMP_MAX = 0x0630, 0x0030
SWAP_OFF, SWAP_MAX = 0x0660, 0x04D0                               # +208 B for 4px Rec Tally Red Frame!
TEXT_OFF, TEXT_MAX = 0x0B30, 0x00A0
TOGGLE_OFF, TOGGLE_MAX = 0x0BD0, 0x0080
FMT_U32_OFF, FMT_U32_MAX = 0x0C50, 0x0080
DRAW_OFF, DRAW_MAX = 0x0CD0, 0x1540
BG_TASK_OFF, BG_TASK_MAX = 0x2210, 0x0190
REDRAW_OFF, REDRAW_MAX = 0x23A0, 0x00E0
ERASE_OFF, ERASE_MAX = 0x2480, 0x00E0
VID_APPLY_OFF, VID_APPLY_MAX = 0x2560, 0x00B0
AE_NIGHT_OFF, AE_NIGHT_MAX = 0x2610, 0x01C0
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = 0x27D0, 0x0030
STILL_TRAMP_OFF, STILL_TRAMP_MAX = 0x2800, 0x0030
LUT_STUB_OFF, LUT_STUB_MAX = 0x2830, 0x0560
KEY_STUB_OFF, KEY_STUB_MAX = 0x2D90, 0x0980
VIS_HOOK_OFF, VIS_HOOK_MAX = 0x3710, 0x0050
VIS_REAP_OFF, VIS_REAP_MAX = 0x3760, 0x0050
LUT_READ_OFF, LUT_READ_MAX = 0x37B0, 0x0120
WIDTH_OFF, WIDTH_MAX = 0x38D0, 0x0100
DATA_OFF, DATA_MAX = 0x39D0, 0x19B0                               # 6,576 B (exact fit!)
FONT_OFF, FONT_MAX = 0x5380, 0x8F80                               # ends at 0xE300
ID_LUT_OFF = 0xE300
TABLE_BYTES, FILM_COUNT = V2.TABLE_BYTES, V2.FILM_COUNT
FILMS_OFF = ID_LUT_OFF + TABLE_BYTES
PLUGIN_SIZE = FILMS_OFF + FILM_COUNT * TABLE_BYTES                # 131,012 B <= 131,072 B!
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
FMT_U32_VA = PLUGIN_LOAD + FMT_U32_OFF
DRAW_VA = PLUGIN_LOAD + DRAW_OFF
BG_TASK_VA = PLUGIN_LOAD + BG_TASK_OFF
REDRAW_VA = PLUGIN_LOAD + REDRAW_OFF
ERASE_VA = PLUGIN_LOAD + ERASE_OFF
VID_APPLY_VA = PLUGIN_LOAD + VID_APPLY_OFF
AE_NIGHT_VA = PLUGIN_LOAD + AE_NIGHT_OFF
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
    V81.VIEW_W, V81.VIEW_H, V81.PANEL_STRIDE, V81.ERASE_BYTES, V81.FTR_TXT_Y)


def build_swap_v82() -> bytes:
    """v8.2 Swap Hook: freezes swap when menu open; when closed, draws Guides + Safe Frame + 4px Red Rec Tally!"""
    n = [0]

    def hline(x0: int, y0: int, w: int, h: int, col: int) -> list[str]:
        n[0] += 1
        k = n[0]
        return [
            *S.mm("r0", y0), "mul r0, r10", *S.mm("r1", x0 * 4),
            "add r0, r0, r1", "add r5, r9, r0", *S.mm("r4", col), "movs r7, #%d" % h,
            f"hr{k}:", *S.mm("r6", w), "mov r0, r5",
            f"hc{k}:", "str r4, [r0], #4", "subs r6, #1", f"bne hc{k}",
            "add r5, r5, r10", "subs r7, #1", f"bne hr{k}",
        ]

    def vline(x0: int, y0: int, w: int, h: int, col: int) -> list[str]:
        n[0] += 1
        k = n[0]
        return [
            *S.mm("r0", y0), "mul r0, r10", *S.mm("r1", x0 * 4),
            "add r0, r0, r1", "add r5, r9, r0", *S.mm("r4", col), *S.mm("r7", h),
            f"vr{k}:", "movs r6, #%d" % w, "mov r0, r5",
            f"vc{k}:", "str r4, [r0], #4", "subs r6, #1", f"bne vc{k}",
            "add r5, r5, r10", "subs r7, #1", f"bne vr{k}",
        ]

    col_g = 0xF5B841D0                                            # Translucent amber guide line
    col_s = 0xFFFFFFB8                                            # Translucent white 90% safe frame
    src = [
        "push {r4-r11, lr}",
        "mov r8, r0",
        *S.mm("r11", STATE_VA),
        "ldr r0, [r11, #%d]" % V2.S_MAGIC, *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "bne sw_pass",
        "ldr r0, [r11, #%d]" % V2.S_FLAGS, "tst r0, #1", "beq sw_closed",
        "ldr r0, [r11, #%d]" % V2.S_DRAWS, "adds r0, #1", "str r0, [r11, #%d]" % V2.S_DRAWS,
        "movs r0, #1", "pop {r4-r11, pc}",                        # Freeze swap while menu open!
        "sw_closed:",
        # Check if any live overlay is enabled (Guides OR Safe Frame OR Rec Tally!)
        "ldrb r0, [r11, #%d]" % S_OVL_GUIDE_B,
        "ldrb r1, [r11, #%d]" % S_OVL_SAFE_B, "orr r0, r0, r1",
        "ldrb r1, [r11, #%d]" % S_OVL_REC_B, "orr r0, r0, r1",
        "cmp r0, #0", "beq sw_pass",
        # Locate active back buffer from r8 (screen record)
        "cmp r8, #0", "beq sw_pass",
        "ldr r9, [r8, #0x14]", "cmp r9, #0", "beq sw_pass",
        "ldrh r10, [r8, #0x0c]", "cmp r10, #0", "beq sw_pass",
        # 1. Guides
        "ldrb r0, [r11, #%d]" % S_OVL_GUIDE_B,
        "cmp r0, #1", "beq ov_239", "cmp r0, #2", "beq ov_45", "cmp r0, #3", "beq ov_3rd", "b ov_sf",
        "ov_239:", *hline(0, 60, VIEW_W, 2, col_g), *hline(0, 418, VIEW_W, 2, col_g), "b ov_sf",
        "ov_45:", *vline(240, 0, 2, VIEW_H, col_g), *vline(622, 0, 2, VIEW_H, col_g), "b ov_sf",
        "ov_3rd:",
        *hline(0, 160, VIEW_W, 2, col_g), *hline(0, 320, VIEW_W, 2, col_g),
        *vline(288, 0, 2, VIEW_H, col_g), *vline(576, 0, 2, VIEW_H, col_g),
        # 2. Safe Frame (90%)
        "ov_sf:",
        "ldrb r0, [r11, #%d]" % S_OVL_SAFE_B, "cmp r0, #0", "beq ov_rec",
        *hline(43, 24, 778, 2, col_s), *hline(43, 454, 778, 2, col_s),
        *vline(43, 24, 2, 432, col_s), *vline(819, 24, 2, 432, col_s),
        # 3. Rec Tally Red Frame (4px bright red border when [0x08030738] == 5 or 6!)
        "ov_rec:",
        "ldrb r0, [r11, #%d]" % S_OVL_REC_B, "cmp r0, #0", "beq ov_fl",
        *S.mm("r0", REC_STATE_VA), "ldr r0, [r0]",
        "cmp r0, #5", "beq ov_rec_dr", "cmp r0, #6", "bne ov_fl",
        "ov_rec_dr:",
        *hline(0, 0, VIEW_W, 4, COL_REC_RED),
        *hline(0, VIEW_H - 4, VIEW_W, 4, COL_REC_RED),
        *vline(0, 4, 4, VIEW_H - 8, COL_REC_RED),
        *vline(VIEW_W - 4, 4, 4, VIEW_H - 8, COL_REC_RED),
        "ov_fl:",
        "mov r0, r9", *S.mm("r1", ERASE_BYTES), f"bl #{DCACHE_CLEAN:#x}",
        "sw_pass:",
        "movs r0, #0", "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(S.assemble(src, SWAP_VA, "swap_v82"), SWAP_VA, [DCACHE_CLEAN])


def build_installer_v82(new_key: int, new_fb: int, new_live: int, new_still: int, new_vis: int) -> bytes:
    """v8.2 Installer: restores S_OVL_REC_B (bit 23 of cfg_word2) + all v8.1 state."""
    src = [
        "push {r4-r11, lr}", "sub sp, #0x20",
        *S.mm("r5", STATE_VA),
        "ldr r0, [r5, #%d]" % V2.S_MAGIC, *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "beq warm",
        "mov r0, r5", "movs r1, #0", *S.mm("r2", STATE_BYTES),
        "zlp:", "str r1, [r0], #4", "subs r2, #4", "bne zlp",
        *S.mm("r0", PRESETS_VA), "movs r1, #0", "movs r2, #96",
        "zpr:", "str r1, [r0], #4", "subs r2, #4", "bne zpr",
        *S.mm("r0", PRE_CAP_VA), "movs r1, #6", "str r1, [r0]",
        "movs r1, #0",
        *S.mm("r0", PRE_SCROLL_VA), "str r1, [r0]",
        *S.mm("r0", PRE_SEL_VA), "str r1, [r0]",
        *S.mm("r0", NIGHT_SAVED_VA), "str r1, [r0]",
        *S.mm("r0", STATE_MAGIC), "str r0, [r5, #%d]" % V2.S_MAGIC,
        "movs r0, #10", "str r0, [r5, #%d]" % V2.S_STRENGTH,
        "movs r0, #1", "str r0, [r5, #%d]" % V2.S_LUT_VER,
        "movs r0, #0", "str r0, [r5, #%d]" % S_TRIG, "str r0, [r5, #%d]" % V2.S_VID_RATE,
        "strb r0, [r5, #%d]" % S_LUT2_FILM_B, "strb r0, [r5, #%d]" % S_LUT2_STR_B,
        "strb r0, [r5, #%d]" % S_OVL_GUIDE_B, "strb r0, [r5, #%d]" % S_OVL_SAFE_B,
        "strb r0, [r5, #%d]" % S_OVL_REC_B,
        "strb r0, [r5, #%d]" % S_NIGHT_LVL_B, "strb r0, [r5, #%d]" % S_AE_MINSS_B,
        "strb r0, [r5, #%d]" % S_AE_ISO_B,
        *S.mm("r1", BG_LAST_KEY_VA), "str r0, [r1]",
        *S.mm("r1", BG_CFG_GEN_VA), "str r0, [r1]",
        *S.mm("r1", BG_SAVED_GEN_VA), "str r0, [r1]",
        *S.mm("r1", BG_UI_REQ_GEN_VA), "str r0, [r1]",
        *S.mm("r1", BG_UI_SEEN_GEN_VA), "str r0, [r1]",
        *S.mm("r1", BG_SESSION_DIRTY_VA), "str r0, [r1]",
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
        "ubfx r1, r2, #8, #4", "cmp r1, #4", "bhs cf4b", "strb r1, [r5, #%d]" % S_OVL_GUIDE_B,
        "cf4b:",
        "ubfx r1, r2, #12, #1", "strb r1, [r5, #%d]" % S_OVL_SAFE_B,
        "ubfx r1, r2, #13, #3", "cmp r1, #6", "bhs cf4c", "strb r1, [r5, #%d]" % S_NIGHT_LVL_B,
        "cf4c:",
        "movs r1, #0", "str r1, [r5, #%d]" % V2.S_VID_RATE,
        "ubfx r1, r2, #16, #1", "str r1, [r5, #%d]" % V2.S_VID_UNLIM,
        "ubfx r1, r2, #17, #3", "cmp r1, #8", "bhs cf4d", "strb r1, [r5, #%d]" % S_AE_MINSS_B,
        "cf4d:",
        "ubfx r1, r2, #20, #3", "cmp r1, #7", "bhs cf4e", "strb r1, [r5, #%d]" % S_AE_ISO_B,
        "cf4e:",
        "ubfx r1, r2, #23, #1", "strb r1, [r5, #%d]" % S_OVL_REC_B,
        "ubfx r1, r2, #24, #8", "cmp r1, #3", "bhs cf5", "str r1, [r5, #%d]" % S_TRIG,
        "cf5:",
        "ldr r1, [r4, #16]", "cmp r1, #%d" % CFG_VER, "bne st_ap",
        "ldr r1, [r4, #20]", "cmp r1, #6", "blo cf6", "cmp r1, #12", "bhi cf6",
        *S.mm("r0", PRE_CAP_VA), "str r1, [r0]",
        "cf6:",
        "add r6, r4, #24", *S.mm("r7", PRESETS_VA), "movs r0, #24",
        "ld_pr:", "ldr r1, [r6], #4", "str r1, [r7], #4", "subs r0, #1", "bne ld_pr",
        "st_ap:",
        f"bl #{VID_APPLY_VA:#x}",
        f"bl #{AE_NIGHT_VA:#x}",
        "b st_go",
        "warm:",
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
        *S.mm("r6", BG_TASK_ID_VA),
        "ldr r0, [r6]", "cmp r0, #1", "blt bg_spawn",
        *S.mm("r1", 512), "cmp r0, r1", "bgt bg_spawn",
        "subs r0, #1", *S.mm("r1", TASK_PTR_ARR), "ldr.w r1, [r1, r0, lsl #2]",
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
        *S.mm("r12", ACRE_TSK), "blx r12", "str r0, [r6]",
        "bg_keep:",
        "ldr r0, [r6]", "str r0, [r5, #%d]" % S_BG_TID,
        *S.mm("r4", LOWBUF), "mov r6, r5", "mov r7, r4", "movs r0, #%d" % (STATE_BYTES // 4),
        "cl:", "ldr r1, [r6], #4", "str r1, [r7], #4", "subs r0, #1", "bne cl",
        "mov r0, r4", "movs r1, #%d" % STATE_BYTES, *S.mm("r2", PATH_LOG_VA),
        f"bl #{FS_WRITE_VA:#x}",
        "add sp, #0x20", "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, INST_VA, "installer_v82"), INST_VA,
        [LUT_READ_VA, CFG_READ_VA, VID_APPLY_VA, AE_NIGHT_VA, SYNC_VA, FS_WRITE_VA])


def build_bg_task_v82() -> bytes:
    """Lock-Free Background Auto-Save Task (v8.2):
    - Recording-Safe Guard: NEVER writes to SD while [0x08030738] == 5 or 6 (video recording)!
    - Packs S_OVL_REC_B into bit 23 of cfg_word2.
    """
    src = [
        "push {r4-r8, lr}",                                       # 8-byte aligned!
        *S.mm("r5", STATE_VA),
        "bg_loop:",
        "movs r0, #50", *S.mm("r12", DLY_TSK), "blx r12",
        "ldr r0, [r5, #%d]" % S_BG_TICKS, "adds r0, #1", "str r0, [r5, #%d]" % S_BG_TICKS,
        "ldr r0, [r5, #%d]" % V2.S_MAGIC, *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "bne bg_loop",
        *S.mm("r0", BG_CFG_GEN_VA), "ldr r8, [r0]",
        *S.mm("r1", BG_SAVED_GEN_VA), "ldr r1, [r1]",
        "cmp r8, r1", "beq bg_loop",
        # Never write SD while video recording is active!
        *S.mm("r0", REC_STATE_VA), "ldr r0, [r0]",
        "cmp r0, #5", "beq bg_loop", "cmp r0, #6", "beq bg_loop",
        "ldr r0, [r5, #%d]" % V2.S_SCANS,
        *S.mm("r1", BG_LAST_KEY_VA), "ldr r1, [r1]",
        "subs r0, r0, r1", "cmp r0, #18", "blo bg_loop",
        "movs r0, #0", *S.mm("r12", CARD_PRESENT_FN), "blx r12",
        "cmp r0, #1", "bne bg_loop",
        "ldr r0, [r5, #%d]" % V2.S_LUT_ON,
        "ldr r1, [r5, #%d]" % V2.S_FILM, "lsls r1, r1, #8", "orr r0, r0, r1",
        "ldr r1, [r5, #%d]" % V2.S_STRENGTH, "lsls r1, r1, #16", "orr r0, r0, r1",
        "ldrb r1, [r5, #%d]" % S_LUT2_FILM_B, "lsls r1, r1, #24", "orr r0, r0, r1",
        "ldrb r2, [r5, #%d]" % S_LUT2_STR_B,
        "ldrb r1, [r5, #%d]" % S_OVL_GUIDE_B, "orr r2, r2, r1, lsl #8",
        "ldrb r1, [r5, #%d]" % S_OVL_SAFE_B, "orr r2, r2, r1, lsl #12",
        "ldrb r1, [r5, #%d]" % S_NIGHT_LVL_B, "orr r2, r2, r1, lsl #13",
        "ldr r1, [r5, #%d]" % V2.S_VID_UNLIM, "orr r2, r2, r1, lsl #16",
        "ldrb r1, [r5, #%d]" % S_AE_MINSS_B, "orr r2, r2, r1, lsl #17",
        "ldrb r1, [r5, #%d]" % S_AE_ISO_B, "orr r2, r2, r1, lsl #20",
        "ldrb r1, [r5, #%d]" % S_OVL_REC_B, "orr r2, r2, r1, lsl #23",
        "ldr r1, [r5, #%d]" % S_TRIG, "orr r2, r2, r1, lsl #24",
        *S.mm("r4", LOWBUF),
        *S.mm("r1", CFG_MAGIC), "str r1, [r4, #0]",
        "str r0, [r4, #4]", "str r2, [r4, #8]",
        "eor r0, r0, r2", *S.mm("r1", CFG_XOR), "eor r0, r0, r1", "str r0, [r4, #12]",
        "movs r0, #%d" % CFG_VER, "str r0, [r4, #16]",
        *S.mm("r0", PRE_CAP_VA), "ldr r0, [r0]", "str r0, [r4, #20]",
        *S.mm("r6", PRESETS_VA), "add r7, r4, #24", "movs r0, #24",
        "bg_cp:", "ldr r1, [r6], #4", "str r1, [r7], #4", "subs r0, #1", "bne bg_cp",
        "mov r0, r4", "movs r1, #%d" % CFG_BYTES, *S.mm("r2", PATH_CFG_VA),
        f"bl #{FS_WRITE_VA:#x}",
        *S.mm("r0", BG_SAVED_GEN_VA), "str r8, [r0]",
        "ldr r0, [r5, #%d]" % V2.S_CFG_SAVED, "adds r0, #1", "str r0, [r5, #%d]" % V2.S_CFG_SAVED,
        "ldr r0, [r5, #%d]" % S_BG_SAVES, "adds r0, #1", "str r0, [r5, #%d]" % S_BG_SAVES,
        *S.mm("r0", BG_SAVES_VA), "ldr r1, [r0]", "adds r1, #1", "str r1, [r0]",
        *S.mm("r0", BG_UI_REQ_GEN_VA), "ldr r1, [r0]", "adds r1, #1", "str r1, [r0]",
        "b bg_loop",
    ]
    return S.fix_external_bls(S.assemble(src, BG_TASK_VA, "bg_task_v82"), BG_TASK_VA, [FS_WRITE_VA])


def build_key_stub_v82() -> bytes:
    """v8.2 Key Handler: adds Page 3 Row 2 ('录制红框') toggle + Reset clears S_OVL_REC_B."""
    # Patch V80's key_stub cleanly by reusing exact source with ov_r added!
    def bump_cfg_gen() -> list[str]:
        return [
            *S.mm("r6", BG_CFG_GEN_VA), "ldr r7, [r6]", "adds r7, #1", "str r7, [r6]",
            *S.mm("r6", BG_SESSION_DIRTY_VA), "movs r7, #1", "str r7, [r6]",
        ]

    src = [
        "push {r0-r7, lr}",
        f"bl #{KEY_TARGET:#x}",
        *S.mm("r3", STATE_VA),
        "ldr r0, [r3, #%d]" % V2.S_MAGIC, *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "bne ks_done",
        "ldr r0, [r3, #%d]" % V2.S_SCANS, "adds r0, #1", "str r0, [r3, #%d]" % V2.S_SCANS,
        *S.mm("r4", KEY_STATE),
        "ldr r0, [r4, #0x00]", "ldr r2, [r3, #%d]" % S_PREV_RAW,
        "bic r5, r0, r2", "str r0, [r3, #%d]" % S_PREV_RAW,
        "ldr r1, [r3, #%d]" % V2.S_FLAGS,
        "tst r1, #1", "beq chk_pb_close",
        "ldr r2, [r4, #0x30]", *S.mm("r6", SW30_MASK), "and r2, r2, r6",
        "ldr r6, [r3, #%d]" % V2.S_SW30, "cmp r2, r6", "beq chk_pb_close",
        "bic r1, r1, #0x65", "str r1, [r3, #%d]" % V2.S_FLAGS,
        *S.mm("r6", GUARD_VA), "movs r2, #0", "str r2, [r6]",
        f"bl #{ERASE_VA:#x}", "b ks_done",
        "chk_pb_close:",
        "tst r5, #0x200", "beq chk_open", "tst r1, #1", "beq chk_open",
        "bic r1, r1, #0x65", "str r1, [r3, #%d]" % V2.S_FLAGS,
        *S.mm("r6", GUARD_VA), "movs r2, #0", "str r2, [r6]",
        f"bl #{ERASE_VA:#x}", f"bl #{VIS_REAP_VA:#x}", "b ks_done",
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
        "tr_ok:", "tst r0, r7", "beq tr_rel",
        "mrs r6, cpsr", "cpsid i",
        "ldr r2, [r4, #0x00]", "bic r2, r2, r7", "str r2, [r4, #0x00]",
        "ldr r2, [r4, #0x04]", "bic r2, r2, r7", "str r2, [r4, #0x04]",
        "ldr r2, [r4, #0x08]", "bic r2, r2, r7", "str r2, [r4, #0x08]",
        "ldr r2, [r4, #0x0c]", "bic r2, r2, r7", "str r2, [r4, #0x0c]",
        "msr cpsr_c, r6",
        "tst r1, #0x10", "bne cl_replay",
        "ldr r2, [r3, #%d]" % S_HOLD, "adds r2, #1", "str r2, [r3, #%d]" % S_HOLD,
        "cmp r2, #%d" % HOLD_SCANS, "blt cl_replay",
        "movs r2, #0", "str r2, [r3, #%d]" % S_HOLD, "str r2, [r3, #%d]" % S_REPLAY,
        *S.mm("r6", BG_SESSION_DIRTY_VA), "str r2, [r6]",
        "orr r1, r1, #0x51", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "ldr r2, [r4, #0x30]", *S.mm("r6", SW30_MASK), "and r2, r2, r6",
        "str r2, [r3, #%d]" % V2.S_SW30,
        "ldr r2, [r3, #%d]" % V2.S_OPEN, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_OPEN,
        f"bl #{VIS_REAP_VA:#x}", "movs r0, #1", f"bl #{REDRAW_VA:#x}", "b do_mt",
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
        "movs r2, #6", "str r2, [r3, #%d]" % S_REPLAY, "str r7, [r3, #%d]" % S_REPLAY_KEY,
        "mrs r6, cpsr", "cpsid i",
        "ldr r2, [r4, #0x0c]", "bic r2, r2, r7", "str r2, [r4, #0x0c]",
        "msr cpsr_c, r6",
        "cl_replay:",
        "ldr r2, [r3, #%d]" % S_REPLAY, "cmp r2, #0", "beq ks_done",
        "ldr r7, [r3, #%d]" % S_REPLAY_KEY,
        "subs r6, r2, #1", "str r6, [r3, #%d]" % S_REPLAY,
        "mrs r6, cpsr", "cpsid i",
        "cmp r2, #1", "beq cr_end",
        "ldr r2, [r4, #0x00]", "orr r2, r2, r7", "str r2, [r4, #0x00]",
        "ldr r2, [r4, #0x04]", "orr r2, r2, r7", "str r2, [r4, #0x04]",
        "ldr r2, [r4, #0x08]", "orr r2, r2, r7", "str r2, [r4, #0x08]",
        "ldr r2, [r4, #0x0c]", "orr r2, r2, r7", "str r2, [r4, #0x0c]", "b cr_done",
        "cr_end:",
        "ldr r2, [r4, #0x00]", "bic r2, r2, r7", "str r2, [r4, #0x00]",
        "ldr r2, [r4, #0x04]", "bic r2, r2, r7", "str r2, [r4, #0x04]",
        "ldr r2, [r4, #0x08]", "bic r2, r2, r7", "str r2, [r4, #0x08]",
        "ldr r2, [r4, #0x0c]", "bic r2, r2, r7", "str r2, [r4, #0x0c]",
        "cr_done:", "msr cpsr_c, r6", "b ks_done",

        "is_open:",
        "tst r1, #0x10", "beq io_bg",
        "ldr r2, [r3, #%d]" % S_TRIG,
        "cmp r2, #1", "beq mr_d", "cmp r2, #2", "beq mr_a",
        "movs r7, #0x10", "b mr_c",
        "mr_d:", "movs r7, #0x40", "b mr_c",
        "mr_a:", *S.mm("r7", 0x400),
        "mr_c:", "tst r0, r7", "bne do_mt",
        "bic r1, r1, #0x10", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "io_bg:",
        *S.mm("r6", BG_UI_REQ_GEN_VA), "ldr r2, [r6]",
        *S.mm("r7", BG_UI_SEEN_GEN_VA), "ldr r6, [r7]",
        "cmp r2, r6", "beq io_run", "str r2, [r7]",
        "movs r0, #0", f"bl #{REDRAW_VA:#x}", "b do_mt",
        "io_run:",
        "tst r5, #0x1f", "beq do_mt",
        "ldr r6, [r3, #%d]" % V2.S_SCANS, *S.mm("r7", BG_LAST_KEY_VA), "str r6, [r7]",
        "ldr r2, [r3, #%d]" % V2.S_PAGE,
        "cmp r2, #0", "beq k_home", "cmp r2, #1", "beq k_film", "cmp r2, #2", "beq k_vid",
        "cmp r2, #3", "beq k_ovl", "cmp r2, #4", "beq k_exp", "cmp r2, #5", "beq k_tls",
        "cmp r2, #7", "beq k_pre", "b k_pick",

        "k_exp:",
        "tst r5, #0xc", "bne move_5", "tst r5, #0x1", "bne go_home", "tst r5, #0x12", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #1", "beq ke_ms", "cmp r2, #2", "beq ke_is", "cmp r2, #4", "beq go_home", "b do_mt",
        "ke_ms:",
        "ldrb r2, [r3, #%d]" % S_AE_MINSS_B, "adds r2, #1", "cmp r2, #8", "blo kems_ok", "movs r2, #0",
        "kems_ok:", "strb r2, [r3, #%d]" % S_AE_MINSS_B, *bump_cfg_gen(), f"bl #{AE_NIGHT_VA:#x}", "b do_rd",
        "ke_is:",
        "ldrb r2, [r3, #%d]" % S_AE_ISO_B, "adds r2, #1", "cmp r2, #7", "blo keis_ok", "movs r2, #0",
        "keis_ok:", "strb r2, [r3, #%d]" % S_AE_ISO_B, *bump_cfg_gen(), f"bl #{AE_NIGHT_VA:#x}", "b do_rd",

        # Page 3: Overlays (o0=Guide, o1=Safe, o2=Rec Tally!, o3=Night Red, o4=Back)
        "k_ovl:",
        "tst r5, #0xc", "bne move_5", "tst r5, #0x1", "bne go_home", "tst r5, #0x12", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #0", "beq ov_g", "cmp r2, #1", "beq ov_s", "cmp r2, #2", "beq ov_r",
        "cmp r2, #3", "beq ov_ng", "cmp r2, #4", "beq go_home", "b do_mt",
        "ov_g:",
        "ldrb r2, [r3, #%d]" % S_OVL_GUIDE_B, "adds r2, #1", "cmp r2, #4", "blo ovg_ok", "movs r2, #0",
        "ovg_ok:", "strb r2, [r3, #%d]" % S_OVL_GUIDE_B, *bump_cfg_gen(), "b do_rd",
        "ov_s:",
        "ldrb r2, [r3, #%d]" % S_OVL_SAFE_B, "eor r2, r2, #1", "strb r2, [r3, #%d]" % S_OVL_SAFE_B,
        *bump_cfg_gen(), "b do_rd",
        "ov_r:",
        "ldrb r2, [r3, #%d]" % S_OVL_REC_B, "eor r2, r2, #1", "strb r2, [r3, #%d]" % S_OVL_REC_B,
        *bump_cfg_gen(), "b do_rd",
        "ov_ng:",
        "ldrb r2, [r3, #%d]" % S_NIGHT_LVL_B, "adds r2, #1", "cmp r2, #6", "blo ovng_ok", "movs r2, #0",
        "ovng_ok:", "strb r2, [r3, #%d]" % S_NIGHT_LVL_B, *bump_cfg_gen(), f"bl #{AE_NIGHT_VA:#x}", "b do_rd",

        "move_5:",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "tst r5, #0x4", "beq m5_dn", "subs r2, #1", "bge m5_st", "movs r2, #4", "b m5_st",
        "m5_dn:", "tst r5, #0x8", "beq do_mt", "adds r2, #1", "cmp r2, #5", "blo m5_st", "movs r2, #0",
        "m5_st:", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",

        "k_home:",
        "tst r5, #0x1", "bne do_close", "tst r5, #0x12", "beq move_6",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "str r2, [r3, #%d]" % S_HOME_ROW,
        "cmp r2, #0", "beq ent_pre",
        "str r2, [r3, #%d]" % V2.S_PAGE, "movs r2, #0", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "ent_pre:",
        "movs r2, #0", "strb r2, [r3, #%d]" % S_PRE_RET_B, "movs r2, #7", "str r2, [r3, #%d]" % V2.S_PAGE,
        "movs r2, #0", *S.mm("r6", PRE_SEL_VA), "str r2, [r6]", *S.mm("r6", PRE_SCROLL_VA), "str r2, [r6]", "b do_rd",

        "k_pre:",
        "tst r5, #0xc", "bne kp_mv", "tst r5, #0x1", "beq kp_act",
        "ldrb r2, [r3, #%d]" % S_PRE_RET_B, "cmp r2, #0", "beq go_home",
        "str r2, [r3, #%d]" % V2.S_PAGE, "movs r2, #5", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "kp_mv:",
        *S.mm("r6", PRE_CAP_VA), "ldr r1, [r6]", "cmp r1, #12", "bhs kpm_n", "adds r1, #1",
        "kpm_n:", *S.mm("r6", PRE_SEL_VA), "ldr r2, [r6]",
        "tst r5, #0x4", "beq kpm_dn", "subs r2, #1", "bge kpm_st", "subs r2, r1, #1", "b kpm_st",
        "kpm_dn:", "adds r2, #1", "cmp r2, r1", "blo kpm_st", "movs r2, #0",
        "kpm_st:", "str r2, [r6]",
        *S.mm("r6", PRE_SCROLL_VA), "ldr r1, [r6]",
        "cmp r2, r1", "bge kps_h", "mov r1, r2", "b kps_s",
        "kps_h:", "adds r0, r1, #5", "cmp r2, r0", "ble kps_s", "subs r1, r2, #5",
        "kps_s:", "str r1, [r6]", "b do_rd",
        "kp_act:",
        "tst r5, #0x12", "beq do_mt",
        *S.mm("r6", PRE_SEL_VA), "ldr r2, [r6]", *S.mm("r7", PRE_CAP_VA), "ldr r1, [r7]",
        "cmp r2, r1", "blo kp_slot", "cmp r1, #12", "bhs do_mt",
        "adds r1, #1", "str r1, [r7]", *bump_cfg_gen(), "b do_rd",
        "kp_slot:",
        "lsls r2, r2, #3", *S.mm("r6", PRESETS_VA), "add r6, r6, r2",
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
        "ldrb r1, [r3, #%d]" % S_LUT2_FILM_B, "lsls r1, r1, #24", "orr r0, r0, r1", "str r0, [r6, #0]",
        "ldrb r0, [r3, #%d]" % S_LUT2_STR_B,
        "ldr r1, [r3, #%d]" % V2.S_VID_UNLIM, "lsls r1, r1, #16", "orr r0, r0, r1",
        "orr r0, r0, #0x01000000", "str r0, [r6, #4]", *bump_cfg_gen(),
        "ldrb r2, [r3, #%d]" % S_PRE_RET_B, "str r2, [r3, #%d]" % V2.S_PAGE,
        "movs r2, #5", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",

        "k_film:",
        "tst r5, #0x1", "bne go_home", "tst r5, #0x12", "beq move_6",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #0", "beq kf_tog", "cmp r2, #1", "beq kf_p1",
        "cmp r2, #2", "beq kf_str", "cmp r2, #3", "beq kf_p2", "cmp r2, #5", "beq kf_sav",
        "ldrb r2, [r3, #%d]" % S_LUT2_STR_B, "adds r2, #1", "cmp r2, #11", "blo kf2s", "movs r2, #0",
        "kf2s:", "strb r2, [r3, #%d]" % S_LUT2_STR_B, "b dirty_lut",
        "kf_sav:",
        "movs r2, #1", "strb r2, [r3, #%d]" % S_PRE_RET_B, "movs r2, #7", "str r2, [r3, #%d]" % V2.S_PAGE,
        "movs r2, #0", *S.mm("r6", PRE_SEL_VA), "str r2, [r6]", *S.mm("r6", PRE_SCROLL_VA), "str r2, [r6]", "b do_rd",
        "kf_tog:", "ldr r2, [r3, #%d]" % V2.S_LUT_ON, "eor r2, r2, #1", "str r2, [r3, #%d]" % V2.S_LUT_ON, "b dirty_lut",
        "kf_p1:",
        "movs r2, #0", "strb r2, [r3, #%d]" % S_PICK_TGT_B, "movs r2, #6", "str r2, [r3, #%d]" % V2.S_PAGE,
        "ldr r2, [r3, #%d]" % V2.S_FILM, "cmp r2, #18", "bls psc", "movs r2, #18", "b psc",
        "kf_p2:",
        "movs r2, #1", "strb r2, [r3, #%d]" % S_PICK_TGT_B, "movs r2, #6", "str r2, [r3, #%d]" % V2.S_PAGE,
        "ldrb r2, [r3, #%d]" % S_LUT2_STR_B, "cmp r2, #0", "beq psc",
        "ldrb r2, [r3, #%d]" % S_LUT2_FILM_B, "adds r2, #1", "cmp r2, #19", "bls psc", "movs r2, #19",
        "psc:", "str r2, [r3, #%d]" % V2.S_SCROLL, "b do_rd",
        "kf_str:",
        "ldr r2, [r3, #%d]" % V2.S_STRENGTH, "adds r2, #1", "cmp r2, #11", "blo kfs", "movs r2, #1",
        "kfs:", "str r2, [r3, #%d]" % V2.S_STRENGTH, "b dirty_lut",

        "k_vid:",
        "tst r5, #0x1", "bne go_home", "tst r5, #0x12", "beq move_6",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #1", "beq kv_l", "cmp r2, #5", "beq kv_sav", "b do_mt",
        "kv_sav:",
        "movs r2, #2", "strb r2, [r3, #%d]" % S_PRE_RET_B, "movs r2, #7", "str r2, [r3, #%d]" % V2.S_PAGE,
        "movs r2, #0", *S.mm("r6", PRE_SEL_VA), "str r2, [r6]", *S.mm("r6", PRE_SCROLL_VA), "str r2, [r6]", "b do_rd",
        "kv_l:",
        "ldr r2, [r3, #%d]" % V2.S_VID_UNLIM, "eor r2, r2, #1", "str r2, [r3, #%d]" % V2.S_VID_UNLIM,
        *bump_cfg_gen(), f"bl #{VID_APPLY_VA:#x}", "b do_rd",

        "k_tls:",
        "tst r5, #0x1", "bne go_home", "tst r5, #0x12", "beq move_6",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #0", "beq kt_tr", "cmp r2, #1", "beq kt_ts", "cmp r2, #2", "beq kt_rst",
        "cmp r2, #5", "beq go_home", "b do_mt",
        "kt_tr:",
        "ldr r2, [r3, #%d]" % S_TRIG, "adds r2, #1", "cmp r2, #3", "blo kt_tr_ok", "movs r2, #0",
        "kt_tr_ok:", "str r2, [r3, #%d]" % S_TRIG, *bump_cfg_gen(), "b do_rd",
        "kt_ts:",
        "ldrb r2, [r3, #%d]" % S_TEST_STEP_B, "cmp r2, #0", "bne kt_ts_off",
        "movs r2, #1", "strb r2, [r3, #%d]" % S_TEST_STEP_B,
        "movs r2, #0", "strb r2, [r3, #%d]" % S_TEST_TAKEN_B,
        "str r2, [r3, #%d]" % V2.S_LUT_ON, "movs r2, #10", "str r2, [r3, #%d]" % V2.S_STRENGTH,
        "ldr r2, [r3, #%d]" % V2.S_LUT_VER, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_LUT_VER, "b do_close",
        "kt_ts_off:",
        "movs r2, #0", "strb r2, [r3, #%d]" % S_TEST_STEP_B, "strb r2, [r3, #%d]" % S_TEST_TAKEN_B, "b do_rd",
        "kt_rst:",
        "movs r2, #0", "str r2, [r3, #%d]" % V2.S_LUT_ON, "str r2, [r3, #%d]" % V2.S_FILM,
        "movs r6, #10", "str r6, [r3, #%d]" % V2.S_STRENGTH,
        "strb r2, [r3, #%d]" % S_LUT2_FILM_B, "strb r2, [r3, #%d]" % S_LUT2_STR_B,
        "strb r2, [r3, #%d]" % S_OVL_GUIDE_B, "strb r2, [r3, #%d]" % S_OVL_SAFE_B,
        "strb r2, [r3, #%d]" % S_OVL_REC_B,
        "strb r2, [r3, #%d]" % S_NIGHT_LVL_B, "strb r2, [r3, #%d]" % S_AE_MINSS_B,
        "strb r2, [r3, #%d]" % S_AE_ISO_B,
        "str r2, [r3, #%d]" % V2.S_VID_RATE, "str r2, [r3, #%d]" % V2.S_VID_UNLIM,
        "str r2, [r3, #%d]" % S_TRIG, "strb r2, [r3, #%d]" % S_TEST_STEP_B,
        f"bl #{VID_APPLY_VA:#x}", f"bl #{AE_NIGHT_VA:#x}", "b dirty_lut",

        "move_6:",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "tst r5, #0x4", "beq m6_dn", "subs r2, #1", "bge m6_st", "movs r2, #5", "b m6_st",
        "m6_dn:", "tst r5, #0x8", "beq do_mt", "adds r2, #1", "cmp r2, #6", "blo m6_st", "movs r2, #0",
        "m6_st:", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",

        "k_pick:",
        "tst r5, #0x1", "beq kp_k",
        "movs r2, #1", "str r2, [r3, #%d]" % V2.S_PAGE,
        "ldrb r2, [r3, #%d]" % S_PICK_TGT_B, "cmp r2, #0", "bne kpr_2", "movs r2, #1", "b kpr_s",
        "kpr_2:", "movs r2, #3",
        "kpr_s:", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "kp_k:",
        "ldrb r6, [r3, #%d]" % S_PICK_TGT_B, "cmp r6, #0", "bne kp_l2",
        "ldr r2, [r3, #%d]" % V2.S_FILM,
        "tst r5, #0x4", "beq kp_d1", "subs r2, #1", "bge kp_s1", "movs r2, #23", "b kp_s1",
        "kp_d1:", "tst r5, #0x8", "beq kp_p1", "adds r2, #1", "cmp r2, #24", "blo kp_s1", "movs r2, #0", "b kp_s1",
        "kp_p1:", "tst r5, #0x12", "beq do_mt", "adds r2, #6", "cmp r2, #24", "blo kp_s1", "subs r2, #24",
        "kp_s1:", "str r2, [r3, #%d]" % V2.S_FILM, "movs r1, #1", "str r1, [r3, #%d]" % V2.S_LUT_ON, "b sync_sc",
        "kp_l2:",
        "ldrb r1, [r3, #%d]" % S_LUT2_STR_B, "cmp r1, #0", "beq kpl2_z",
        "ldrb r2, [r3, #%d]" % S_LUT2_FILM_B, "adds r2, #1", "b kpl2_m",
        "kpl2_z:", "movs r2, #0",
        "kpl2_m:",
        "tst r5, #0x4", "beq kp_d2", "subs r2, #1", "bge kp_s2", "movs r2, #24", "b kp_s2",
        "kp_d2:", "tst r5, #0x8", "beq kp_p2", "adds r2, #1", "cmp r2, #25", "blo kp_s2", "movs r2, #0", "b kp_s2",
        "kp_p2:", "tst r5, #0x12", "beq do_mt", "adds r2, #6", "cmp r2, #25", "blo kp_s2", "subs r2, #25",
        "kp_s2:",
        "cmp r2, #0", "bne kpl2_on",
        "movs r1, #0", "strb r1, [r3, #%d]" % S_LUT2_STR_B, "b sync_sc",
        "kpl2_on:",
        "subs r1, r2, #1", "strb r1, [r3, #%d]" % S_LUT2_FILM_B,
        "ldrb r1, [r3, #%d]" % S_LUT2_STR_B, "cmp r1, #0", "bne sync_sc",
        "movs r1, #5", "strb r1, [r3, #%d]" % S_LUT2_STR_B, "movs r1, #1", "str r1, [r3, #%d]" % V2.S_LUT_ON,
        "sync_sc:",
        "ldr r1, [r3, #%d]" % V2.S_SCROLL, "cmp r2, r1", "bge sc_h", "mov r1, r2", "b sc_s",
        "sc_h:", "adds r5, r1, #5", "cmp r2, r5", "ble sc_s", "subs r1, r2, #5",
        "sc_s:", "str r1, [r3, #%d]" % V2.S_SCROLL,
        "dirty_lut:",
        "ldr r2, [r3, #%d]" % V2.S_LUT_VER, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_LUT_VER,
        *bump_cfg_gen(),
        "do_rd:", "movs r0, #0", f"bl #{REDRAW_VA:#x}", "b do_mt",
        "go_home:",
        "movs r2, #0", "str r2, [r3, #%d]" % V2.S_PAGE, "ldr r2, [r3, #%d]" % S_HOME_ROW, "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "do_close:",
        "ldr r1, [r3, #%d]" % V2.S_FLAGS, "bic r1, r1, #0x41", "orr r1, r1, #4", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "ldr r2, [r3, #%d]" % V2.S_CLOSE, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_CLOSE,
        *S.mm("r5", GUARD_VA), "movs r2, #0", "str r2, [r5]", f"bl #{ERASE_VA:#x}", f"bl #{VIS_REAP_VA:#x}",
        "do_mt:",
        *S.mm("r3", STATE_VA),
        "mrs r5, cpsr", "cpsid i", "movs r1, #4", *S.mm("r6", MUTE_MASK),
        "mt_lp:", "ldr r2, [r4]", "bic r2, r2, r6", "str r2, [r4], #4", "subs r1, #1", "bne mt_lp",
        "ldr r1, [r3, #%d]" % V2.S_FLAGS, "mov.w r6, #0x80000000",
        "tst r1, #0x40", "beq ka_chk_rel",
        "bic r1, r1, #0x40", "orr r1, r1, #0x20", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "ldr r2, [r4, #0x14]", "orr r2, r2, r6", "str r2, [r4, #0x14]", "b mt_done",
        "ka_chk_rel:", "tst r1, #0x20", "beq ka_chk_trig",
        "bic r1, r1, #0x20", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "ldr r2, [r4, #0x14]", "bic r2, r2, r6", "str r2, [r4, #0x14]", "b mt_done",
        "ka_chk_trig:", "tst r1, #1", "beq mt_done",
        "ldr r2, [r3, #%d]" % V2.S_SCANS, "movs r7, #255", "ands r2, r2, r7", "cmp r2, #0", "bne mt_done",
        "orr r1, r1, #0x40", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "mt_done:", "msr cpsr_c, r5",
        "ks_done:", "pop {r0-r7, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, KEY_STUB_VA, "key_stub_v82"), KEY_STUB_VA,
        [KEY_TARGET, ERASE_VA, ERASE_VA, VIS_REAP_VA, VIS_REAP_VA, REDRAW_VA, REDRAW_VA,
         AE_NIGHT_VA, AE_NIGHT_VA, AE_NIGHT_VA, VID_APPLY_VA, VID_APPLY_VA, VID_APPLY_VA,
         AE_NIGHT_VA, REDRAW_VA, ERASE_VA, VIS_REAP_VA])


def build_draw_v82(sym: dict[str, int]) -> bytes:
    """v8.2 Renderer: enables Toggle Pill for Page 3 Row 2 ('录制红框') by patching V81 draw source cleanly!"""
    # Reuse V81.build_draw_v81 directly? Just override `val_o` branch via a tiny wrapper?
    # Better: assemble V81's draw with Page 3 Row 2 ('录制红框') routed to dr_tog!
    import inspect
    src_text = inspect.getsource(V81.build_draw_v81)
    src_text = src_text.replace(
        '"val_o:", "cmp r8, #0", "beq vo_g", "cmp r8, #1", "beq vo_s", "cmp r8, #3", "beq vo_ng", "cmp r8, #4", "beq nr", "b dr_soon",',
        '"val_o:", "cmp r8, #0", "beq vo_g", "cmp r8, #1", "beq vo_s", "cmp r8, #2", "beq vo_r", "cmp r8, #3", "beq vo_ng", "b nr",'
    ).replace(
        '"vo_s:", "ldrb r2, [r11, #%d]" % S_OVL_SAFE_B, "b dr_tog",',
        '"vo_s:", "ldrb r2, [r11, #%d]" % S_OVL_SAFE_B, "b dr_tog",\n        "vo_r:", "ldrb r2, [r11, #%d]" % S_OVL_REC_B, "b dr_tog",'
    )
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_draw_v81"](sym)


def _sync_vas() -> None:
    V81._sync_vas()
    for name in ("INST_VA", "FS_WRITE_VA", "CFG_READ_VA", "SYNC_VA", "HELPER_VA",
                 "PATH_LOG_VA", "PATH_CFG_VA", "PATH_LUTS_VA", "TRAMP_VA", "SWAP_VA", "TEXT_VA",
                 "TOGGLE_VA", "FMT_U32_VA", "DRAW_VA", "BG_TASK_VA", "REDRAW_VA", "ERASE_VA",
                 "VID_APPLY_VA", "AE_NIGHT_VA", "LIVE_TRAMP_VA", "STILL_TRAMP_VA", "LUT_STUB_VA",
                 "KEY_STUB_VA", "VIS_HOOK_VA", "VIS_REAP_VA", "LUT_READ_VA", "WIDTH_VA", "DATA_VA",
                 "FONT_VA", "ID_LUT_VA", "FILMS_VA", "WORK_LUT_VA", "STOCK_BUF_VA", "PLUGIN_SIZE",
                 "STATE_MAGIC", "STATE_BYTES", "CFG_MAGIC", "SW30_MASK", "DATA_MAX", "FONT_MAX"):
        for mod in (V2, V3, V31, V34, V35, V40, V41, V42, V50, V60, V61, V70, V73, V80, V81):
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

    import inspect
    str_src = inspect.getsource(V81.build_v81_strings_and_font)
    str_src = str_src.replace('"about_v": "NOVA V8.1"', '"about_v": "NOVA V8.2"')
    str_src = str_src.replace('"ht4_0": "NOVA V8.1"', '"ht4_0": "NOVA V8.2"')
    str_src = str_src.replace('"ho2_2": "待开发后续开启"', '"ho2_2": "取景参考显示"')
    str_ns = dict(globals())
    exec(str_src, str_ns)
    widths, font_bytes, data_sec, sym, n_glyphs = str_ns["build_v81_strings_and_font"]()
    parts = [
        ("installer_v82", build_installer_v82(new_key, new_fb, new_live, new_still, new_vis), INST_OFF, INST_MAX),
        ("fs_write", V2.build_fs_write(), FS_WRITE_OFF, FS_WRITE_MAX),
        ("cfg_read_v82", V73.build_cfg_read_v73(), CFG_READ_OFF, CFG_READ_MAX),
        ("sync_v40", V40.build_sync_v40(), SYNC_OFF, SYNC_MAX),
        ("helper", V2.build_helper(), HELPER_OFF, HELPER_MAX),
        ("tramp", V2.build_tramp(), TRAMP_OFF, TRAMP_MAX),
        ("swap_v82", build_swap_v82(), SWAP_OFF, SWAP_MAX),
        ("text_aa_v73", V73.build_text_aa_v73(), TEXT_OFF, TEXT_MAX),
        ("toggle", V31.build_toggle_pill_30(), TOGGLE_OFF, TOGGLE_MAX),
        ("fmt_u32_v81", V81.build_fmt_u32_v81(sym), FMT_U32_OFF, FMT_U32_MAX),
        ("draw_v82", build_draw_v82(sym), DRAW_OFF, DRAW_MAX),
        ("bg_task_v82", build_bg_task_v82(), BG_TASK_OFF, BG_TASK_MAX),
        ("redraw_v42", V42.build_redraw_v42(), REDRAW_OFF, REDRAW_MAX),
        ("erase", V31.build_erase_v31(), ERASE_OFF, ERASE_MAX),
        ("vid_apply", V61.build_vid_apply_v61(), VID_APPLY_OFF, VID_APPLY_MAX),
        ("ae_night_v80", V80.build_ae_night_apply_v80(sym), AE_NIGHT_OFF, AE_NIGHT_MAX),
        ("live_tramp", V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt82"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st82"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub_v70", V70.build_lut_stub_v70(sym), LUT_STUB_OFF, LUT_STUB_MAX),
        ("key_stub_v82", build_key_stub_v82(), KEY_STUB_OFF, KEY_STUB_MAX),
        ("vis_hook", V35.build_vis_hook_v35(), VIS_HOOK_OFF, VIS_HOOK_MAX),
        ("vis_reap", V41.build_vis_reapply_v41(), VIS_REAP_OFF, VIS_REAP_MAX),
        ("lut_read", V50.build_lut_pack_read_v50(sym), LUT_READ_OFF, LUT_READ_MAX),
        ("widths", widths, WIDTH_OFF, WIDTH_MAX),
        ("data", data_sec, DATA_OFF, DATA_MAX),
        ("font_aa", font_bytes, FONT_OFF, FONT_MAX),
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
        "version": "v8.2-zh", "path": OUT, "size": len(img), "sha256": sha, "glyphs": n_glyphs,
        "rec_state_va": hex(REC_STATE_VA), "budget": budget,
    }
    with open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2, ensure_ascii=False)
    print(f"BUILT NOVA v8.2 ZH (Rec Tally Red Frame + Rec-Safe Auto-Save + Shutter/Power + Night Red + AE): "
          f"{OUT} ({len(img)} B) glyphs={n_glyphs} sha256={sha}")


if __name__ == "__main__":
    main()
