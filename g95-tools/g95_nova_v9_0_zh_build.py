#!/usr/bin/env python3
"""G95 NOVA v9.0 — Auto-Hide Overlays in Stock Menu (3-Point OSD Alpha Guard) + Open Gate 4:3 Capture Window Fix.

Two hardware-targeted breakthroughs built on hardware-verified v8.9 (zero-flicker osd_back() + EGL_WAIT_CLIENT):
  1. Auto-Hide Safe Frame / Guides in Stock MENU & Q.MENU (swap_v90):
     - Uses G95's verified ARM DCCIMVAC routine DCACHE_CLEAN_INV = 0x8434AEE8 (link 0x044CAEE8:
       mcr p15, 0, r4, c7, c14, 1; 64-byte line loop, IRQ-masked, called via ARM 'blx r12').
     - After EGL_WAIT_CLIENT and selecting osd_back(), invalidates 3 single 64-byte cache lines at interior
       viewport points (200, 120), (660, 120), (432, 360) — all clear of guides, safe frame, top/bottom icons,
       center AF box, and histogram.
     - If ANY point has alpha == 0 (transparent Live View), draws overlays normally.
     - If ALL 3 points have alpha != 0 (opaque stock MENU / Q.MENU / info screen), skips overlays cleanly!
  2. Open Gate 4:3 (3328x2496) Capture Window Aspect Fix (vid_apply_v90):
     - Patches G95's exact equivalent of GX80 opengate.c 0x000fa7fa:
       CAP_ASP_SITE = A.program_link_to_runtime(0x041B59E2) = 0x840359E2 (movs r0, #2 -> movs r0, #0).
     - Verified all 5 callers of 0x041B59B8 are inside the capture-window module (0x041B4F94..0x041B5B96).
     - Converts 16:9 (0x300) capture-window request to 4:3 index 0 when S_VID_MODE_B == 1 (Open Gate 4:3),
       and restores 0x2002 when S_VID_MODE_B == 0 or 2. Fail-closed, zero-write skip, D-cache + I-cache SMP synced.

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

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v9_0_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
PLUGIN_LOAD = V89.PLUGIN_LOAD
HOLD_SCANS, SW30_MASK, MUTE_MASK = V89.HOLD_SCANS, V89.SW30_MASK, V89.MUTE_MASK

# Newly verified G95 firmware constants (derived via g95_addr.py)
DCACHE_CLEAN_INV = A.program_link_to_runtime(0x044CAEE8)          # 0x8434AEE8 (ARM DCCIMVAC, IRQ-masked)
CAP_ASP_SITE = A.program_link_to_runtime(0x041B59E2)              # 0x840359E2 (movs r0, #2 -> #0)
CAP_ASP_ORIG = 0x2002                                             # movs r0, #2 (16:9 capture-window index)
CAP_ASP_OG43 = 0x2000                                             # movs r0, #0 (4:3 capture-window index)

MENU_ON_VA = V89.MENU_ON_VA
Q23_ROW_VA, Q23_TAG_U32 = V89.Q23_ROW_VA, V89.Q23_TAG_U32
Q23_CLS_STOCK, Q23_ENG_STOCK = V89.Q23_CLS_STOCK, V89.Q23_ENG_STOCK
Q23_CLS_OG43, Q23_ENG_OG43 = V89.Q23_CLS_OG43, V89.Q23_ENG_OG43
Q23_CLS_C4K, Q23_ENG_C4K = V89.Q23_CLS_C4K, V89.Q23_ENG_C4K
AE_SELF_PTR, REC_STATE_VA, COL_REC_RED = V89.AE_SELF_PTR, V89.REC_STATE_VA, V89.COL_REC_RED
CAMINFO_NVRAM_VA, SHUTTER_BUF_VA = V89.CAMINFO_NVRAM_VA, V89.SHUTTER_BUF_VA
ACRE_TSK, DLY_TSK, CARD_PRESENT_FN = V89.ACRE_TSK, V89.DLY_TSK, V89.CARD_PRESENT_FN
TASK_PTR_ARR, THRD_MAGIC = V89.TASK_PTR_ARR, V89.THRD_MAGIC
MTX_STATE_VA, MTX_TABLE_A_VA, MTX_TABLE_B_VA = V89.MTX_STATE_VA, V89.MTX_TABLE_A_VA, V89.MTX_TABLE_B_VA
NIGHT_ORIG_VA, NIGHT_SAVED_VA = V89.NIGHT_ORIG_VA, V89.NIGHT_SAVED_VA
AE_ENTRY_VA, AE_FLASH1_VA, AE_FLASH2_VA = V89.AE_ENTRY_VA, V89.AE_FLASH1_VA, V89.AE_FLASH2_VA
PRESETS_VA, PRE_CAP_VA, PRE_SCROLL_VA, PRE_SEL_VA = (
    V89.PRESETS_VA, V89.PRE_CAP_VA, V89.PRE_SCROLL_VA, V89.PRE_SEL_VA)
MAX_PRESETS, CFG_BYTES, CFG_VER = V89.MAX_PRESETS, V89.CFG_BYTES, V89.CFG_VER
BG_CTSK_VA, BG_TASK_ID_VA, BG_SAVES_VA, BG_LAST_KEY_VA = (
    V89.BG_CTSK_VA, V89.BG_TASK_ID_VA, V89.BG_SAVES_VA, V89.BG_LAST_KEY_VA)
BG_CFG_GEN_VA, BG_SAVED_GEN_VA, BG_UI_REQ_GEN_VA, BG_UI_SEEN_GEN_VA = (
    V89.BG_CFG_GEN_VA, V89.BG_SAVED_GEN_VA, V89.BG_UI_REQ_GEN_VA, V89.BG_UI_SEEN_GEN_VA)
BG_SESSION_DIRTY_VA = V89.BG_SESSION_DIRTY_VA
BG_STACK_VA, BG_STACK_SIZE = V89.BG_STACK_VA, V89.BG_STACK_SIZE
WORK_LUT_VA, LUT2_TMP_VA, STOCK_BUF_VA = V89.WORK_LUT_VA, V89.LUT2_TMP_VA, V89.STOCK_BUF_VA
S_BG_TID, S_BG_TICKS, S_BG_SAVES = V89.S_BG_TID, V89.S_BG_TICKS, V89.S_BG_SAVES
KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = V89.KEY_SITE, V89.KEY_ORIG, V89.KEY_TARGET, V89.KEY_STATE
FUNNEL_SITE, FUNNEL_ORIG, FUNNEL_CONT, SCREEN_CTX, EGL_WAIT_CLIENT = (
    V89.FUNNEL_SITE, V89.FUNNEL_ORIG, V89.FUNNEL_CONT, V89.SCREEN_CTX, V89.EGL_WAIT_CLIENT)
LIVE_HOOK, LIVE_ORIG, LIVE_STALE = V89.LIVE_HOOK, V89.LIVE_ORIG, V89.LIVE_STALE
STILL_HOOK, STILL_ORIG, STILL_STALE, LUT_ORIG_RT = (
    V89.STILL_HOOK, V89.STILL_ORIG, V89.STILL_STALE, V89.LUT_ORIG_RT)
VIS_SITE, VIS_ORIG, VIS_APPLY, VIS_REAPPLY, LOCK13_ACQ, LOCK13_REL = (
    V89.VIS_SITE, V89.VIS_ORIG, V89.VIS_APPLY, V89.VIS_REAPPLY, V89.LOCK13_ACQ, V89.LOCK13_REL)
REC_LIMIT_SITE, REC_LIMIT_ORIG, REC_LIMIT_PATCH = (
    V89.REC_LIMIT_SITE, V89.REC_LIMIT_ORIG, V89.REC_LIMIT_PATCH)
FS_PARSE, FS_OPEN, FS_READ, FS_WRITE, FS_CLOSE, FS_FLUSH, DCACHE_CLEAN = (
    V89.FS_PARSE, V89.FS_OPEN, V89.FS_READ, V89.FS_WRITE, V89.FS_CLOSE, V89.FS_FLUSH, V89.DCACHE_CLEAN)
LOWBUF, GUARD_VA, STATE_VA = V89.LOWBUF, V89.GUARD_VA, V89.STATE_VA
STATE_MAGIC = 0x4E563930                                          # 'NV90'
CFG_MAGIC, CFG_XOR, STATE_BYTES, PATH_LUTS = V89.CFG_MAGIC, V89.CFG_XOR, V89.STATE_BYTES, V89.PATH_LUTS
S_TRIG, S_HOLD, S_REPLAY, S_REPLAY_KEY, S_PREV_RAW, S_VIS_HITS, S_HOME_ROW = (
    V89.S_TRIG, V89.S_HOLD, V89.S_REPLAY, V89.S_REPLAY_KEY, V89.S_PREV_RAW,
    V89.S_VIS_HITS, V89.S_HOME_ROW)
S_PRE_RET_B, S_TEST_STEP_B, S_TEST_TAKEN_B, S_EXT_LUTS_B = (
    V89.S_PRE_RET_B, V89.S_TEST_STEP_B, V89.S_TEST_TAKEN_B, V89.S_EXT_LUTS_B)
S_LUT2_FILM_B, S_LUT2_STR_B, S_PICK_TGT_B, S_OVL_GUIDE_B, S_OVL_SAFE_B = (
    V89.S_LUT2_FILM_B, V89.S_LUT2_STR_B, V89.S_PICK_TGT_B, V89.S_OVL_GUIDE_B, V89.S_OVL_SAFE_B)
S_NIGHT_LVL_B, S_AE_MINSS_B, S_AE_ISO_B, S_OVL_REC_B, S_VID_MODE_B = (
    V89.S_NIGHT_LVL_B, V89.S_AE_MINSS_B, V89.S_AE_ISO_B, V89.S_OVL_REC_B, V89.S_VID_MODE_B)

INST_OFF, INST_MAX = V89.INST_OFF, V89.INST_MAX
FS_WRITE_OFF, FS_WRITE_MAX = V89.FS_WRITE_OFF, V89.FS_WRITE_MAX
CFG_READ_OFF, CFG_READ_MAX = V89.CFG_READ_OFF, V89.CFG_READ_MAX
SYNC_OFF, SYNC_MAX = V89.SYNC_OFF, V89.SYNC_MAX
HELPER_OFF, HELPER_MAX = V89.HELPER_OFF, V89.HELPER_MAX
PATHS_OFF, PATHS_MAX = V89.PATHS_OFF, V89.PATHS_MAX
TRAMP_OFF, TRAMP_MAX = V89.TRAMP_OFF, V89.TRAMP_MAX
SWAP_OFF, SWAP_MAX = V89.SWAP_OFF, V89.SWAP_MAX
TEXT_OFF, TEXT_MAX = V89.TEXT_OFF, V89.TEXT_MAX
TOGGLE_OFF, TOGGLE_MAX = V89.TOGGLE_OFF, V89.TOGGLE_MAX
FMT_U32_OFF, FMT_U32_MAX = V89.FMT_U32_OFF, V89.FMT_U32_MAX
DRAW_OFF, DRAW_MAX = V89.DRAW_OFF, V89.DRAW_MAX
BG_TASK_OFF, BG_TASK_MAX = V89.BG_TASK_OFF, V89.BG_TASK_MAX
REDRAW_OFF, REDRAW_MAX = V89.REDRAW_OFF, V89.REDRAW_MAX
ERASE_OFF, ERASE_MAX = V89.ERASE_OFF, V89.ERASE_MAX
VID_APPLY_OFF, VID_APPLY_MAX = V89.VID_APPLY_OFF, V89.VID_APPLY_MAX
AE_NIGHT_OFF, AE_NIGHT_MAX = V89.AE_NIGHT_OFF, V89.AE_NIGHT_MAX
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = V89.LIVE_TRAMP_OFF, V89.LIVE_TRAMP_MAX
STILL_TRAMP_OFF, STILL_TRAMP_MAX = V89.STILL_TRAMP_OFF, V89.STILL_TRAMP_MAX
LUT_STUB_OFF, LUT_STUB_MAX = V89.LUT_STUB_OFF, V89.LUT_STUB_MAX
KEY_STUB_OFF, KEY_STUB_MAX = V89.KEY_STUB_OFF, V89.KEY_STUB_MAX
VIS_HOOK_OFF, VIS_HOOK_MAX = V89.VIS_HOOK_OFF, V89.VIS_HOOK_MAX
VIS_REAP_OFF, VIS_REAP_MAX = V89.VIS_REAP_OFF, V89.VIS_REAP_MAX
LUT_READ_OFF, LUT_READ_MAX = V89.LUT_READ_OFF, V89.LUT_READ_MAX
WIDTH_OFF, WIDTH_MAX = V89.WIDTH_OFF, V89.WIDTH_MAX
DATA_OFF, DATA_MAX = V89.DATA_OFF, V89.DATA_MAX
FONT_OFF, FONT_MAX = V89.FONT_OFF, V89.FONT_MAX
ID_LUT_OFF = V89.ID_LUT_OFF
TABLE_BYTES, FILM_COUNT, FILMS_OFF, PLUGIN_SIZE, SECTION_BYTES = (
    V89.TABLE_BYTES, V89.FILM_COUNT, V89.FILMS_OFF, V89.PLUGIN_SIZE, V89.SECTION_BYTES)

INST_VA, FS_WRITE_VA, CFG_READ_VA, SYNC_VA = V89.INST_VA, V89.FS_WRITE_VA, V89.CFG_READ_VA, V89.SYNC_VA
HELPER_VA, PATH_LOG_VA, PATH_CFG_VA, PATH_LUTS_VA = (
    V89.HELPER_VA, V89.PATH_LOG_VA, V89.PATH_CFG_VA, V89.PATH_LUTS_VA)
TRAMP_VA, SWAP_VA, TEXT_VA, TOGGLE_VA, FMT_U32_VA = (
    V89.TRAMP_VA, V89.SWAP_VA, V89.TEXT_VA, V89.TOGGLE_VA, V89.FMT_U32_VA)
DRAW_VA, BG_TASK_VA, REDRAW_VA, ERASE_VA = V89.DRAW_VA, V89.BG_TASK_VA, V89.REDRAW_VA, V89.ERASE_VA
VID_APPLY_VA, AE_NIGHT_VA = V89.VID_APPLY_VA, V89.AE_NIGHT_VA
LIVE_TRAMP_VA, STILL_TRAMP_VA, LUT_STUB_VA, KEY_STUB_VA = (
    V89.LIVE_TRAMP_VA, V89.STILL_TRAMP_VA, V89.LUT_STUB_VA, V89.KEY_STUB_VA)
VIS_HOOK_VA, VIS_REAP_VA, LUT_READ_VA = V89.VIS_HOOK_VA, V89.VIS_REAP_VA, V89.LUT_READ_VA
WIDTH_VA, DATA_VA, FONT_VA, ID_LUT_VA, FILMS_VA = (
    V89.WIDTH_VA, V89.DATA_VA, V89.FONT_VA, V89.ID_LUT_VA, V89.FILMS_VA)
VIEW_W, VIEW_H, PANEL_STRIDE, ERASE_BYTES, FTR_TXT_Y = (
    V89.VIEW_W, V89.VIEW_H, V89.PANEL_STRIDE, V89.ERASE_BYTES, V89.FTR_TXT_Y)


def build_swap_v90() -> bytes:
    """v9.0 Swap Hook — Zero-Flicker osd_back() + 3-Point OSD Alpha Ownership Guard (auto-hides in stock MENU!).
    Uses compact local hl_fn/vl_fn helpers so SWAP fits comfortably inside SWAP_MAX=1240 bytes.
    """
    COL_GUIDE = 0xFFFFFFCC
    COL_SAFE = 0xF5A623AA

    def call_hl(x: int, y: int, w: int) -> list[str]:
        return [*S.mm("r0", y), *S.mm("r1", x * 4), *S.mm("r3", w), "bl hl_fn"]

    def call_vl(x: int, y: int, h: int) -> list[str]:
        return [*S.mm("r0", y), *S.mm("r1", x * 4), *S.mm("r3", h), "bl vl_fn"]

    def chk_pt(x: int, y: int) -> list[str]:
        return [
            *S.mm("r0", y), "mul r0, r9", *S.mm("r1", x * 4), "add r0, r0, r1", "add r4, r8, r0",
            "bic r0, r4, #0x3f", "movs r1, #0x40", *S.mm("r12", DCACHE_CLEAN_INV), "blx r12",
            "ldr r0, [r4]", "tst r0, #0xff", "beq sw_draw_ok",
        ]

    n = [0]

    def rect_bar(x: int, y: int, w: int, h: int) -> list[str]:
        n[0] += 1
        k = n[0]
        return [
            *S.mm("r0", y), "mul r0, r9", *S.mm("r1", x * 4), "add r0, r0, r1", "add r4, r8, r0",
            *S.mm("r1", h),
            f"rr{k}:", *S.mm("r3", w), "mov r0, r4",
            f"rc{k}:", "str r2, [r0], #4", "subs r3, #1", f"bne rc{k}",
            "add r4, r4, r9", "subs r1, #1", f"bne rr{k}",
        ]

    src = [
        # ==== Menu OPEN path: 100% identical to hardware-verified v7.3/v8.9! ====
        "push {r4-r11, lr}", "mov r5, r1", *S.mm("r6", STATE_VA),
        "ldr r0, [r6, #%d]" % V2.S_FLAGS, "tst r0, #1", "beq sw_closed",
        *V2._val_surf("sw_no"),
        *S.mm("r0", V2.S_S), "str r7, [r6, r0]",
        *S.mm("r0", V2.S_BUFB), "str r11, [r6, r0]",
        "ldrh r8, [r7, #0x0e]",
        f"bl #{EGL_WAIT_CLIENT:#x}",
        "str r8, [r5]",
        "movs r0, #1", "pop {r4-r11, pc}",

        # ==== Menu CLOSED path: Guides + 90% Safe Frame + 4px Red Rec Tally ====
        "sw_closed:",
        "ldrb r0, [r6, #%d]" % S_OVL_GUIDE_B,
        "ldrb r1, [r6, #%d]" % S_OVL_SAFE_B, "orr r0, r0, r1",
        "ldrb r1, [r6, #%d]" % S_OVL_REC_B, "orr r0, r0, r1",
        "cmp r0, #0", "beq sw_no",
        *V2._val_surf("sw_no"),
        f"bl #{EGL_WAIT_CLIENT:#x}",
        "ldrh r2, [r7, #0x0e]", "cmp r2, #0", "beq sw_b0", "mov r8, r11", "b sw_b1",
        "sw_b0:", "mov r8, r10",
        "sw_b1:",
        # ---- 3-Point OSD Alpha Ownership Guard (auto-hides in stock MENU / Q.MENU / opaque screens!) ----
        *chk_pt(200, 120),
        *chk_pt(660, 120),
        *chk_pt(432, 360),
        "b sw_no",                                                # All 3 interior points opaque -> stock menu!

        "sw_draw_ok:",
        # 1. Guides
        "ldrb r4, [r6, #%d]" % S_OVL_GUIDE_B,
        *S.mm("r2", COL_GUIDE),
        "cmp r4, #1", "beq ov_239", "cmp r4, #2", "beq ov_45", "cmp r4, #3", "beq ov_3rd",
        "b ov_safe",
        "ov_239:", *call_hl(0, 59, VIEW_W), *call_hl(0, 421, VIEW_W), "b ov_safe",
        "ov_45:", *call_vl(240, 0, VIEW_H), *call_vl(624, 0, VIEW_H), "b ov_safe",
        "ov_3rd:",
        *call_hl(0, 160, VIEW_W), *call_hl(0, 320, VIEW_W),
        *call_vl(288, 0, VIEW_H), *call_vl(576, 0, VIEW_H),

        # 2. Safe Frame (90%)
        "ov_safe:",
        "ldrb r4, [r6, #%d]" % S_OVL_SAFE_B, "cmp r4, #0", "beq ov_rec",
        *S.mm("r2", COL_SAFE),
        *call_hl(43, 24, 778), *call_hl(43, 456, 778),
        *call_vl(43, 24, 432), *call_vl(821, 24, 432),

        # 3. 4px Bright Red Rec Tally Border (when [REC_STATE_VA] == 5 or 6)
        "ov_rec:",
        "ldrb r4, [r6, #%d]" % S_OVL_REC_B, "cmp r4, #0", "beq ov_fl",
        *S.mm("r0", REC_STATE_VA), "ldr r0, [r0]",
        "cmp r0, #5", "beq ov_rec_dr", "cmp r0, #6", "bne ov_fl",
        "ov_rec_dr:",
        *S.mm("r2", COL_REC_RED),
        *rect_bar(0, 0, VIEW_W, 4),
        *rect_bar(0, VIEW_H - 4, VIEW_W, 4),
        *rect_bar(0, 4, 4, VIEW_H - 8),
        *rect_bar(VIEW_W - 4, 4, 4, VIEW_H - 8),

        "ov_fl:",
        "mov r0, r8", *S.mm("r1", ERASE_BYTES), *S.mm("r12", DCACHE_CLEAN), "blx r12",
        "sw_no:", "movs r0, #0", "pop {r4-r11, pc}",

        # ---- Local line helpers (r0=y, r1=x*4, r2=color, r3=len, r8=fb, r9=stride) ----
        "hl_fn:",
        "mul r0, r9", "add r0, r0, r1", "add r0, r8, r0",
        "hl_lp:", "str r2, [r0], #4", "subs r3, #1", "bne hl_lp", "bx lr",
        "vl_fn:",
        "mul r0, r9", "add r0, r0, r1", "add r0, r8, r0",
        "vl_lp:", "str r2, [r0]", "add r0, r0, r9", "subs r3, #1", "bne vl_lp", "bx lr",
    ]
    return S.fix_external_bls(S.assemble(src, SWAP_VA, "swap_v90"), SWAP_VA, [EGL_WAIT_CLIENT, EGL_WAIT_CLIENT])


def build_vid_apply_v90() -> bytes:
    """v9.0 Fail-Closed Video Apply:
    1. 29:59 recording timer (0x84C35A8C: 0xD301 <-> 0xE001), zero-write skip + D/I-cache SMP sync.
    2. Q23 RAM row (0x8446E730): Open Gate 4:3 (3328x2496, eng=0x33) & Cinema 4K (4096x2160, eng=0x1C),
       recording-guarded, fail-closed 'Q23' tag check, zero-write skip.
    3. Open Gate 4:3 Capture-Window Aspect Fix (CAP_ASP_SITE = 0x840359E2: 0x2002 <-> 0x2000):
       G95 exact equivalent of GX80 opengate.c 0x000fa7fa! Converts 16:9 (0x300) capture-window request
       to 4:3 index 0 when S_VID_MODE_B == 1, restores 0x2002 otherwise. Fail-closed, zero-write skip,
       ARM blx r12 DCACHE_CLEAN + HELPER_VA (ICIALLUIS/BPIALLIS) SMP sync!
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
        "bic r0, r4, #0x3f", "movs r1, #0x40", *S.mm("r12", DCACHE_CLEAN), "blx r12",
        *S.mm("r12", HELPER_VA), "blx r12",
        "lim_skip:",

        # ---- Recording guard for Q23 & CAP_ASP_SITE ----
        *S.mm("r0", REC_STATE_VA), "ldr r0, [r0]",
        "cmp r0, #5", "beq vid_done", "cmp r0, #6", "beq vid_done",

        # ---- 2. Open Gate 4:3 (eng=0x33) & Cinema 4K (eng=0x1C) via Q23 RAM row (0x8446E730) ----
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
        "bic r0, r4, #0x3f", "movs r1, #0x40", *S.mm("r12", DCACHE_CLEAN), "blx r12",
        "q23_skip:",

        # ---- 3. Open Gate 4:3 Capture-Window Aspect Fix (0x840359E2: 0x2002 <-> 0x2000) ----
        *S.mm("r4", CAP_ASP_SITE),
        "ldrh r0, [r4]",
        *S.mm("r1", CAP_ASP_ORIG), "cmp r0, r1", "beq asp_ok",
        *S.mm("r2", CAP_ASP_OG43), "cmp r0, r2", "bne vid_done",  # Fail-closed!
        "asp_ok:",
        "ldrb r3, [r5, #%d]" % S_VID_MODE_B,
        "cmp r3, #1", "beq asp_og",
        *S.mm("r2", CAP_ASP_ORIG), "b asp_chk",
        "asp_og:",
        *S.mm("r2", CAP_ASP_OG43),
        "asp_chk:",
        "cmp r0, r2", "beq vid_done",                             # Zero-write skip!
        "strh r2, [r4]",
        "bic r0, r4, #0x3f", "movs r1, #0x40", *S.mm("r12", DCACHE_CLEAN), "blx r12",
        *S.mm("r12", HELPER_VA), "blx r12",
        "vid_done:",
        "pop {r3-r6, pc}",
    ]
    return S.assemble(src, VID_APPLY_VA, "vid_apply_v90")


def _sync_vas() -> None:
    V89._sync_vas()
    for name in ("INST_VA", "FS_WRITE_VA", "CFG_READ_VA", "SYNC_VA", "HELPER_VA",
                 "PATH_LOG_VA", "PATH_CFG_VA", "PATH_LUTS_VA", "TRAMP_VA", "SWAP_VA", "TEXT_VA",
                 "TOGGLE_VA", "FMT_U32_VA", "DRAW_VA", "BG_TASK_VA", "REDRAW_VA", "ERASE_VA",
                 "VID_APPLY_VA", "AE_NIGHT_VA", "LIVE_TRAMP_VA", "STILL_TRAMP_VA", "LUT_STUB_VA",
                 "KEY_STUB_VA", "VIS_HOOK_VA", "VIS_REAP_VA", "LUT_READ_VA", "WIDTH_VA", "DATA_VA",
                 "FONT_VA", "ID_LUT_VA", "FILMS_VA", "WORK_LUT_VA", "STOCK_BUF_VA", "PLUGIN_SIZE",
                 "STATE_MAGIC", "STATE_BYTES", "CFG_MAGIC", "SW30_MASK", "DATA_MAX", "FONT_MAX",
                 "S_OVL_REC_B", "S_VID_MODE_B", "BG_SESSION_DIRTY_VA"):
        for mod in (V2, V3, V31, V34, V35, V40, V41, V42, V50, V60, V61, V70, V73, V80, V81, V82, V83, V84, V85, V86, V87, V88, V89):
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
    str_src = str_src.replace('"about_v": "NOVA V8.1"', '"about_v": "NOVA V9.0"')
    str_src = str_src.replace('"ht4_0": "NOVA V8.1"', '"ht4_0": "NOVA V9.0"')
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
        ("cfg_read_v90", V73.build_cfg_read_v73(), CFG_READ_OFF, CFG_READ_MAX),
        ("sync_v40", V40.build_sync_v40(), SYNC_OFF, SYNC_MAX),
        ("helper", V2.build_helper(), HELPER_OFF, HELPER_MAX),
        ("tramp", V2.build_tramp(), TRAMP_OFF, TRAMP_MAX),
        ("swap_v90", build_swap_v90(), SWAP_OFF, SWAP_MAX),
        ("text_aa_v73", V73.build_text_aa_v73(), TEXT_OFF, TEXT_MAX),
        ("toggle", V31.build_toggle_pill_30(), TOGGLE_OFF, TOGGLE_MAX),
        ("fmt_u32_v81", V81.build_fmt_u32_v81(sym), FMT_U32_OFF, FMT_U32_MAX),
        ("draw_v83", V83.build_draw_v83(sym), DRAW_OFF, DRAW_MAX),
        ("bg_task_v82", V82.build_bg_task_v82(), BG_TASK_OFF, BG_TASK_MAX),
        ("redraw_v42", V42.build_redraw_v42(), REDRAW_OFF, REDRAW_MAX),
        ("erase", V31.build_erase_v31(), ERASE_OFF, ERASE_MAX),
        ("vid_apply_v90", build_vid_apply_v90(), VID_APPLY_OFF, VID_APPLY_MAX),
        ("ae_night_v84", V84.build_ae_night_apply_v84(sym), AE_NIGHT_OFF, AE_NIGHT_MAX),
        ("live_tramp", V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt90"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st90"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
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
        "version": "v9.0-zh", "path": OUT, "size": len(img), "sha256": sha,
        "plugin_load": hex(PLUGIN_LOAD), "state_va": hex(STATE_VA),
        "state_magic": hex(STATE_MAGIC), "glyphs": n_glyphs,
        "dcache_clean_inv": hex(DCACHE_CLEAN_INV),
        "cap_asp_site": hex(CAP_ASP_SITE),
        "q23_row_va": hex(Q23_ROW_VA),
        "budget": budget,
    }
    with open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8") as fp:
        json.dump(meta, fp, indent=2, ensure_ascii=False)
    print(f"BUILT NOVA v9.0 ZH (3-Point Alpha Menu Auto-Hide + Open Gate 4:3 Capture Window Fix): "
          f"{OUT} ({len(img)} B) glyphs={n_glyphs} sha256={sha}")
    for k in ("swap_v90", "vid_apply_v90", "key_stub_v86"):
        b = budget[k]
        print(f"  {k:16s}: {b['len']:4d}/{b['max']:4d} (free {b['free']:4d})")


if __name__ == "__main__":
    main()
