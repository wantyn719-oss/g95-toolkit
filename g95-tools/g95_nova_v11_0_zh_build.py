#!/usr/bin/env python3
"""G95 NOVA v11.0 — 4K Uncropped 24p Readout (Mode 4, 3 tiers) + Open Gate 3:2 (3504x2336) + Full-FPS FHD Bitrate + Peek Spacing Fix.

Built cleanly on top of the locked hardware-verified v10.0 r12 (7b52a593) & v9.8 (5d1ff0e4) runtime
(Rule 13: never modify r12 or previous snapshots):

  1. 4K Uncropped / Wide Readout (4K 无切幅, Page 2 Row 3, S_FW4K_B = 0..3):
     - Eliminates or reduces the stock 1.256x 4K 24p crop by switching 4K 24p sensor readout from
       Mode 11 (5280x2400, vertical window crop reg 0x020E=829 / 0x0210=2400) to factory Mode 4
       (5280x3044, 66/67 identical IMX272 SPI regs, reg 0x0201=0x04, drive_id 0x40000024 -> state 0x1F).
     - Fixes ALL root causes of the earlier v8.8/v9.1 Mode-4 flicker:
         (a) NEWSUB copies ONLY the 11 verified rate offsets from SUB_B_2398, preserving Mode 4's
             mode-specific +0x02A = 0x0180 (v8.8/v9.1 corrupted +0x02A with Mode 11's 0x0880!).
         (b) Uses empty per-LVM slot 33 (all 5 tables verified 0xFFFF) + dead Timing Row 6
             (0x0484AF80, stock mode=9/3996, 0 LVM callers) instead of overwriting live LVM[37]/Row 14.
         (c) Keeps w0=0x0c and w4=0x05ECE680 intact so still-photo aspect ratio NEVER interferes with 4K 24p.
         (d) Atomic write ordering: NEWREC/NEWSUB -> LVM[33] -> Timing Row 6 -> Table[1][1]/Table[21][1]
             on enable; reverse order on disable; zero-write skip when already in target state.
     - 8th hook at FW4K_SITE (0x041B51EA -> runtime 0x840351EA, 8 B: movw r2,#0x1020; movw r1,#0x912)
       overrides the capture window ONLY when STATE_MAGIC matches, S_FW4K_B in {1,2,3}, S_VID_MODE_B==0,
       and active readout [sl+0x24] == 33 (never touches 4K 30p/25p or other modes), restoring exact
       APSR flags via `cmp r5, #6` before returning:
         0: stock 1.26X (4128x2322, 230 Mpx/s)
         1: 1.12X (4608x2592, 286 Mpx/s — within factory 4K Photo 30p 287 Mpx/s budget!)
         2: 1.08X (4800x2700, 311 Mpx/s — matches GX80 proven clean 307 Mpx/s rate)
         3: 1.00X (5184x2920, 363 Mpx/s — true 0-crop 5.2K->4K oversampling)

  2. Open Gate 3:2 (3504x2336 23.976p 100M, Page 2 Row 2 '4K 画幅', S_VID_MODE_B = 3):
     - Unified '4K 画幅' row cycles: 原厂 16:9 (0) -> 4:3 3328 (1) -> C4K 4096 (2) -> 3:2 3504 (3).
     - Complete 4-stage firmware-backed chain (100% symmetric with hardware-PASS v9.3 4:3 Open Gate):
         * Q23 (0x045EE730): sz=0x07, eng=0x32/0x32 (Unicorn-verified via 0x0427AC06 -> 0x04503954 3504x2336 23.976p 100M)
         * CAP_ASP_SITE (0x041B59E2): 0x2001 (movs r0, #1 = 3:2)
         * CAP_WIN_SITE (0x041B5A64): 0xD1E3 (bne #0x41b5a2e -> 3504x2336)
         * ENC_RES_SITE (0x04360B80): 0x2404 (movs r4, #4 -> 0x0423068A: 3504x2336)
     - Strict mutual exclusion with '4K 无切幅' (enabling either auto-clears the other).

  3. Full-FPS FHD Bitrate Upgrade (FHD 码率, Page 2 Row 0, S_FHD_MODE_B = 0..3):
     - Upgrades ALL THREE normal consumer MP4+AAC FHD rows (preserving w1=1) simultaneously:
         * FHD 60p/50p M60 (0x045EE6B8): 28M (0x44/45) / 50M (0x40/41) / 100M (0x3E/3F) / 200M ALL-I (0x3C/3D)
         * FHD 30p/25p FHD (0x045EE604): 21M (0x5A/5B) / 50M (0x54/55) / 100M (0x52/53) / 200M ALL-I (0x4E/4F)
         * FHD 24p     C24 (0x045EE67C): 21M (0x6B/6B) / 50M (0x69/69) / 100M (0x68/68) / 200M ALL-I (0x66/66)
     - Leaves qid=0x6e (0x045EE640) untouched so High-Speed Video 120p stays within safe bandwidth.

  4. Peek Bottom Bar Spacing Polish:
     - Fixes the cramped 4 px (`adds r6, r0, #16`) gap between film name and strength percentage in
       both Single-LUT and Dual-LUT Peek tabs to a clean 12 px (`adds r6, r0, #48`).

  5. External Font + Fail-Closed 8-Hook Teardown:
     - Retains r11/r12 external A:\\G95FONT.BIN chunked LOWBUF loader + full (n+1)*144 glyph payload.
     - STATE_MAGIC = 'NV11' so r12 -> v11.0 card swaps without battery pull take the cold path cleanly.
     - font_unhook restores all 8 hook sites (including both 4-byte stock words at FW4K_SITE).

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
import g95_nova_v9_8_zh_build as V98                              # noqa: E402
import g95_nova_v9_9_zh_build as V99                              # noqa: E402
import g95_nova_v10_0_zh_build_r12 as R12                         # noqa: E402
import g95_pad_ref_scan as PADS                                   # noqa: E402

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v11_0_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
OUT_FONT = os.path.join(OUT_DIR, "G95FONT.BIN")

# ---- Re-exported locked firmware constants ----
PLUGIN_LOAD = R12.PLUGIN_LOAD
HOLD_SCANS, SW30_MASK, MUTE_MASK = R12.HOLD_SCANS, R12.SW30_MASK, R12.MUTE_MASK
TOUCH_SITE, TOUCH_ORIG, TOUCH_TARGET = R12.TOUCH_SITE, R12.TOUCH_ORIG, R12.TOUCH_TARGET
C4K_TBL1_VA, C4K_TBL2_VA = R12.C4K_TBL1_VA, R12.C4K_TBL2_VA
CAM_MODE_VA, REC_STATE_VA = R12.CAM_MODE_VA, R12.REC_STATE_VA
DCACHE_CLEAN_INV = R12.DCACHE_CLEAN_INV
CAP_ASP_SITE, CAP_ASP_ORIG, CAP_ASP_OG43 = R12.CAP_ASP_SITE, R12.CAP_ASP_ORIG, R12.CAP_ASP_OG43
CAP_WIN_SITE, CAP_WIN_STOCK, CAP_WIN_OG43, CAP_WIN_C4K = (
    R12.CAP_WIN_SITE, R12.CAP_WIN_STOCK, R12.CAP_WIN_OG43, R12.CAP_WIN_C4K)
ENC_RES_SITE, ENC_RES_STOCK, ENC_RES_OG43, ENC_RES_C4K = (
    R12.ENC_RES_SITE, R12.ENC_RES_STOCK, R12.ENC_RES_OG43, R12.ENC_RES_C4K)
MENU_ON_VA = R12.MENU_ON_VA
Q23_ROW_VA, Q23_TAG_U32 = R12.Q23_ROW_VA, R12.Q23_TAG_U32
Q23_CLS_STOCK, Q23_ENG_STOCK = R12.Q23_CLS_STOCK, R12.Q23_ENG_STOCK
Q23_CLS_OG43, Q23_ENG_OG43 = R12.Q23_CLS_OG43, R12.Q23_ENG_OG43
Q23_CLS_C4K, Q23_ENG_C4K = R12.Q23_CLS_C4K, R12.Q23_ENG_C4K
AE_SELF_PTR, COL_REC_RED = R12.AE_SELF_PTR, R12.COL_REC_RED
CAMINFO_NVRAM_VA, SHUTTER_BUF_VA = R12.CAMINFO_NVRAM_VA, R12.SHUTTER_BUF_VA
ACRE_TSK, DLY_TSK, CARD_PRESENT_FN = R12.ACRE_TSK, R12.DLY_TSK, R12.CARD_PRESENT_FN
TASK_PTR_ARR, THRD_MAGIC = R12.TASK_PTR_ARR, R12.THRD_MAGIC
MTX_STATE_VA, MTX_TABLE_A_VA, MTX_TABLE_B_VA = R12.MTX_STATE_VA, R12.MTX_TABLE_A_VA, R12.MTX_TABLE_B_VA
NIGHT_ORIG_VA, NIGHT_SAVED_VA = R12.NIGHT_ORIG_VA, R12.NIGHT_SAVED_VA
AE_ENTRY_VA, AE_FLASH1_VA, AE_FLASH2_VA = R12.AE_ENTRY_VA, R12.AE_FLASH1_VA, R12.AE_FLASH2_VA
PRESETS_VA, PRE_CAP_VA, PRE_SCROLL_VA, PRE_SEL_VA = (
    R12.PRESETS_VA, R12.PRE_CAP_VA, R12.PRE_SCROLL_VA, R12.PRE_SEL_VA)
MAX_PRESETS, CFG_BYTES, CFG_VER = R12.MAX_PRESETS, R12.CFG_BYTES, R12.CFG_VER
BG_CTSK_VA, BG_TASK_ID_VA, BG_SAVES_VA, BG_LAST_KEY_VA = (
    R12.BG_CTSK_VA, R12.BG_TASK_ID_VA, R12.BG_SAVES_VA, R12.BG_LAST_KEY_VA)
BG_CFG_GEN_VA, BG_SAVED_GEN_VA, BG_UI_REQ_GEN_VA, BG_UI_SEEN_GEN_VA = (
    R12.BG_CFG_GEN_VA, R12.BG_SAVED_GEN_VA, R12.BG_UI_REQ_GEN_VA, R12.BG_UI_SEEN_GEN_VA)
BG_SESSION_DIRTY_VA = R12.BG_SESSION_DIRTY_VA
BG_STACK_VA, BG_STACK_SIZE = R12.BG_STACK_VA, R12.BG_STACK_SIZE
WORK_LUT_VA, LUT2_TMP_VA, STOCK_BUF_VA = R12.WORK_LUT_VA, R12.LUT2_TMP_VA, R12.STOCK_BUF_VA
S_BG_TID, S_BG_TICKS, S_BG_SAVES = R12.S_BG_TID, R12.S_BG_TICKS, R12.S_BG_SAVES
KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = R12.KEY_SITE, R12.KEY_ORIG, R12.KEY_TARGET, R12.KEY_STATE
FUNNEL_SITE, FUNNEL_ORIG, FUNNEL_CONT, SCREEN_CTX, EGL_WAIT_CLIENT = (
    R12.FUNNEL_SITE, R12.FUNNEL_ORIG, R12.FUNNEL_CONT, R12.SCREEN_CTX, R12.EGL_WAIT_CLIENT)
LIVE_HOOK, LIVE_ORIG, LIVE_STALE = R12.LIVE_HOOK, R12.LIVE_ORIG, R12.LIVE_STALE
STILL_HOOK, STILL_ORIG, STILL_STALE, LUT_ORIG_RT = (
    R12.STILL_HOOK, R12.STILL_ORIG, R12.STILL_STALE, R12.LUT_ORIG_RT)
VIS_SITE, VIS_ORIG, VIS_APPLY, VIS_REAPPLY, LOCK13_ACQ, LOCK13_REL = (
    R12.VIS_SITE, R12.VIS_ORIG, R12.VIS_APPLY, R12.VIS_REAPPLY, R12.LOCK13_ACQ, R12.LOCK13_REL)
REC_LIMIT_SITE, REC_LIMIT_ORIG, REC_LIMIT_PATCH = (
    R12.REC_LIMIT_SITE, R12.REC_LIMIT_ORIG, R12.REC_LIMIT_PATCH)
FS_PARSE, FS_OPEN, FS_READ, FS_WRITE, FS_CLOSE, FS_FLUSH, DCACHE_CLEAN = (
    R12.FS_PARSE, R12.FS_OPEN, R12.FS_READ, R12.FS_WRITE, R12.FS_CLOSE, R12.FS_FLUSH, R12.DCACHE_CLEAN)
LOWBUF, GUARD_VA, STATE_VA = R12.LOWBUF, R12.GUARD_VA, R12.STATE_VA
SSCAN_SITE_LINK, SSCAN_TARGET_LINK = R12.SSCAN_SITE_LINK, R12.SSCAN_TARGET_LINK
SSCAN_SITE, SSCAN_TARGET, SSCAN_ORIG = R12.SSCAN_SITE, R12.SSCAN_TARGET, R12.SSCAN_ORIG
CAP_REC_VA = R12.CAP_REC_VA
ID_LUT_VA = R12.ID_LUT_VA
PAD_FILE_OFF, PAD_LO_VA, PAD_HI_VA = R12.PAD_FILE_OFF, R12.PAD_LO_VA, R12.PAD_HI_VA
FONT_SLOT_BYTES, FONT_VA, FONT_TAG_VA = R12.FONT_SLOT_BYTES, R12.FONT_VA, R12.FONT_TAG_VA
FONT_MAGIC, FONT_TAG_MAGIC, FONT_LOG_MAGIC, FONT_HDR_BYTES = (
    R12.FONT_MAGIC, R12.FONT_TAG_MAGIC, R12.FONT_LOG_MAGIC, R12.FONT_HDR_BYTES)
PATH_FONT, PATH_FONTLOG = R12.PATH_FONT, R12.PATH_FONTLOG
FONT_BYTES = FONT_NGLYPHS = FONT_CRC32 = FONT_FILE_BYTES = 0

# ---- v11.0 Open Gate 3:2 (3504x2336 23.976p 100M) Verified Constants ----
Q23_CLS_OG32 = 0x07
Q23_ENG_OG32 = 0x32                                               # Unicorn-verified 0x0427AC06 -> 0x04503954 (3504x2336 23.976p 100M)
CAP_ASP_OG32 = 0x2001                                             # movs r0, #1 (3:2 capture window index)
CAP_WIN_OG32 = 0xD1E3                                             # bne #0x041B5A2E (3504x2336)
ENC_RES_OG32 = 0x2404                                             # movs r4, #4 -> 0x0423068A (3504x2336)

# ---- v11.0 Full-FPS FHD Bitrate Rows (60p/50p + 30p/25p + 24p, all w1=1 MP4+AAC!) ----
M60_ROW_LINK, M60_ROW_VA, M60_TAG_U32, M60_PROFILES = (
    R12.M60_ROW_LINK, R12.M60_ROW_VA, R12.M60_TAG_U32, R12.M60_PROFILES)
FHD30_ROW_LINK = 0x045EE604                                       # Stock MP4 FHD 21M 30p/25p (qid=0x6d, w1=1)
FHD30_ROW_VA = A.program_link_to_runtime(FHD30_ROW_LINK)          # 0x8446E604
FHD30_TAG_U32 = int.from_bytes(b"FHD\x00", "little")
FHD30_PROFILES = (
    (21_000_000,  0, 0x5A, 0x5B),                                 # 0: stock FHD 21M 30p/25p
    (50_000_000,  0, 0x54, 0x55),                                 # 1: AC 50M IPB
    (100_000_000, 0, 0x52, 0x53),                                 # 2: AI 100M IPB
    (200_000_000, 1, 0x4E, 0x4F),                                 # 3: AH 200M ALL-Intra
)
FHD24_ROW_LINK = 0x045EE67C                                       # Stock MP4 FHD 21M 24p (qid=0x6f, w1=1)
FHD24_ROW_VA = A.program_link_to_runtime(FHD24_ROW_LINK)          # 0x8446E67C
FHD24_TAG_U32 = int.from_bytes(b"C24\x00", "little")
FHD24_PROFILES = (
    (21_000_000,  0, 0x6B, 0x6B),                                 # 0: stock C24 21M 24p
    (50_000_000,  0, 0x69, 0x69),                                 # 1: AE 50M IPB
    (100_000_000, 0, 0x68, 0x68),                                 # 2: AK 100M IPB
    (200_000_000, 1, 0x66, 0x66),                                 # 3: AJ 200M ALL-Intra
)

# ---- v11.0 4K Uncropped / Wide Readout (Mode 4 @ 23.976p via empty LVM 33 + dead Row 6) ----
FW4K_SITE_LINK = 0x041B51EA                                       # movw r2,#0x1020 (4128); movw r1,#0x912 (2322)
FW4K_SITE = A.program_link_to_runtime(FW4K_SITE_LINK)             # 0x840351EA
FW4K_ORIG0 = 0x0220F241                                           # movw r2, #0x1020
FW4K_ORIG1 = 0x1112F640                                           # movw r1, #0x912
FW4K_NOPW  = 0x8000F3AF                                           # Thumb-2 nop.w

NEWREC_VA = 0x847C3800                                            # Free bridge RAM (0x3C B; clear of ID_LUT & NIGHT_ORIG)
NEWSUB_VA = 0x847C3840                                            # Free bridge RAM (0x154 B; ends 0x847C3994)
NEWREC_CM = A.runtime_to_postboot_common(NEWREC_VA)               # 0x047C3800
NEWSUB_CM = A.runtime_to_postboot_common(NEWSUB_VA)               # 0x047C3840

REC_4_2997_VA = A.program_link_to_runtime(0x048495F4)             # Mode 4 29.97p timing record (0x3C B)
SUB_4_2997_VA = A.program_link_to_runtime(0x0484934C)             # Mode 4 29.97p subtable (0x154 B, +0x2A=0x0180!)
SUB_B_2398_VA = A.program_link_to_runtime(0x0484AD30)             # Mode 11 23.98p subtable (11 verified rate fields!)
# CRITICAL FIX vs v8.8/v9.1: ONLY the 11 verified rate offsets (EXCLUDES +0x02A, which is mode-specific 0x0180 in Mode 4!)
RATE11_OFFS = (0x10, 0x1A, 0x1C, 0x1E, 0x34, 0x46, 0x4A, 0xEA, 0xF4, 0x100, 0x108)

TIMING_ROW6_VA = A.program_link_to_runtime(0x0484AF80)            # Dead row 6: {9, 3996, 0x046CA488} (0 LVM callers!)
REC_9_3996_CM  = A.runtime_to_program_common(A.program_link_to_runtime(0x0484A488))  # 0x046CA488
LVM33_MODE_VA   = A.program_link_to_runtime(0x0484544C)           # slot 33 mode:   0xFFFF <-> 4
LVM33_FPS_VA    = A.program_link_to_runtime(0x04845526)           # slot 33 fps:    0xFFFF <-> 24
LVM33_FPS100_VA = A.program_link_to_runtime(0x048455B4)           # slot 33 fps100: 0xFFFF <-> 2398
LVM33_AUX_VA    = A.program_link_to_runtime(0x048456D8)           # slot 33 aux:    0xFFFF <-> 3
LVM33_DRV_VA    = A.program_link_to_runtime(0x048457F4)           # slot 33 drv:    0xFFFF <-> 0x40000024
TBL1_ROW1_LVM_VA  = A.program_link_to_runtime(0x04845078)         # Table[1][1]  (4K 24p Rec/CV-LV): 37 <-> 33
TBL21_ROW1_LVM_VA = A.program_link_to_runtime(0x04845000)         # Table[21][1] (4K 24p Photo-LV):  37 <-> 33

# ---- State block (STATE_VA = 0x847C0D00, 256 B) ----
STATE_MAGIC = int.from_bytes(b"NV11", "little")                   # 'NV11' (cold reload on r12 -> v11.0 swap!)
CFG_MAGIC, CFG_XOR, STATE_BYTES, PATH_LUTS = R12.CFG_MAGIC, R12.CFG_XOR, R12.STATE_BYTES, R12.PATH_LUTS
S_TRIG, S_HOLD, S_REPLAY, S_REPLAY_KEY, S_PREV_RAW, S_VIS_HITS, S_HOME_ROW = (
    R12.S_TRIG, R12.S_HOLD, R12.S_REPLAY, R12.S_REPLAY_KEY, R12.S_PREV_RAW, R12.S_VIS_HITS, R12.S_HOME_ROW)
S_PRE_RET_B, S_TEST_STEP_B, S_TEST_TAKEN_B, S_EXT_LUTS_B = (
    R12.S_PRE_RET_B, R12.S_TEST_STEP_B, R12.S_TEST_TAKEN_B, R12.S_EXT_LUTS_B)
S_LUT2_FILM_B, S_LUT2_STR_B, S_PICK_TGT_B, S_OVL_GUIDE_B, S_OVL_SAFE_B = (
    R12.S_LUT2_FILM_B, R12.S_LUT2_STR_B, R12.S_PICK_TGT_B, R12.S_OVL_GUIDE_B, R12.S_OVL_SAFE_B)
S_NIGHT_LVL_B, S_AE_MINSS_B, S_AE_ISO_B, S_OVL_REC_B, S_VID_MODE_B = (
    R12.S_NIGHT_LVL_B, R12.S_AE_MINSS_B, R12.S_AE_ISO_B, R12.S_OVL_REC_B, R12.S_VID_MODE_B)
S_FHD_MODE_B, S_SSCAN_IDX_B, S_PEEK_B, S_LUT_TAB_B = (
    R12.S_FHD_MODE_B, R12.S_SSCAN_IDX_B, R12.S_PEEK_B, R12.S_LUT_TAB_B)
S_PK_ORIG_ON, S_PK_ORIG_FILM, S_PK_ORIG_STR, S_PK_ORIG_L2, S_PK_MB_SAVE = (
    R12.S_PK_ORIG_ON, R12.S_PK_ORIG_FILM, R12.S_PK_ORIG_STR, R12.S_PK_ORIG_L2, R12.S_PK_MB_SAVE)
S_FW4K_B = 0xE4                                                   # 0=OFF(1.26X), 1=1.12X, 2=1.08X, 3=1.00X (cold-boot 0)
KEY_MAILBOX_VA, KEY_MIRROR_VA = R12.KEY_MAILBOX_VA, R12.KEY_MIRROR_VA
_STATE_BYTES_V110 = {
    "S_FHD_MODE_B": S_FHD_MODE_B, "S_SSCAN_IDX_B": S_SSCAN_IDX_B, "S_PEEK_B": S_PEEK_B,
    "S_LUT_TAB_B": S_LUT_TAB_B,
    "S_PK_ORIG_ON": S_PK_ORIG_ON, "S_PK_ORIG_FILM": S_PK_ORIG_FILM,
    "S_PK_ORIG_STR": S_PK_ORIG_STR, "S_PK_ORIG_L2": S_PK_ORIG_L2,
    "S_PK_MB_SAVE": S_PK_MB_SAVE, "S_FW4K_B": S_FW4K_B,
    "S_OVL_REC_B": S_OVL_REC_B, "S_VID_MODE_B": S_VID_MODE_B,
    "S_NIGHT_LVL_B": S_NIGHT_LVL_B, "S_AE_MINSS_B": S_AE_MINSS_B, "S_AE_ISO_B": S_AE_ISO_B,
}
assert len(set(_STATE_BYTES_V110.values())) == len(_STATE_BYTES_V110), f"STATE_VA overlap: {_STATE_BYTES_V110}"
assert all(0 <= v < 0x100 for v in _STATE_BYTES_V110.values()), _STATE_BYTES_V110

SSCAN_ENTRIES, SSCAN_COUNT = R12.SSCAN_ENTRIES, R12.SSCAN_COUNT

# ---- v11.0 SSOT Section Layout (generous headroom using the 34 KiB externalized-font reserve!) ----
_cur = 0x0020


def _alloc(sz: int) -> tuple[int, int]:
    global _cur
    off = _cur
    _cur += sz
    return off, sz


INST_OFF, INST_MAX = _alloc(0x0480)                               # 1,152 B (+8th hook FW4K_SITE)
FS_WRITE_OFF, FS_WRITE_MAX = _alloc(0x0060)                       # 96 B
CFG_READ_OFF, CFG_READ_MAX = _alloc(0x0070)                       # 112 B
SYNC_OFF, SYNC_MAX = _alloc(0x0180)                               # 384 B (+FW4K_SITE)
HELPER_OFF, HELPER_MAX = _alloc(0x0020)                           # 32 B
PATHS_OFF, PATHS_MAX = _alloc(0x0040)                             # 64 B
TRAMP_OFF, TRAMP_MAX = _alloc(0x0028)                             # 40 B
SWAP_OFF, SWAP_MAX = _alloc(0x04E0)                               # 1,248 B
TEXT_OFF, TEXT_MAX = _alloc(0x0090)                               # 144 B
TOGGLE_OFF, TOGGLE_MAX = _alloc(0x0070)                           # 112 B
FMT_U32_OFF, FMT_U32_MAX = _alloc(0x0060)                         # 96 B
DRAW_OFF, DRAW_MAX = _alloc(0x1B00)                               # 6,912 B (+4K aspect/wide + Peek gap)
BG_TASK_OFF, BG_TASK_MAX = _alloc(0x0180)                         # 384 B
REDRAW_OFF, REDRAW_MAX = _alloc(0x00D0)                           # 208 B
ERASE_OFF, ERASE_MAX = _alloc(0x00E0)                             # 224 B
VID_APPLY_OFF, VID_APPLY_MAX = _alloc(0x0780)                     # 1,920 B (all 8 stages: 29:59+Q23/3:2/C4K+3xFHD+Mode4)
TOUCH_HOOK_OFF, TOUCH_HOOK_MAX = _alloc(0x0030)                   # 48 B
SSCAN_HOOK_OFF, SSCAN_HOOK_MAX = _alloc(0x00B0)                   # 176 B
FW4K_HOOK_OFF, FW4K_HOOK_MAX = _alloc(0x00C0)                     # 192 B (8th hook: 4K uncropped window)
IDGEN_OFF, IDGEN_MAX = _alloc(0x0070)                             # 112 B
AE_NIGHT_OFF, AE_NIGHT_MAX = _alloc(0x01B0)                       # 432 B
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = _alloc(0x0018)                   # 24 B
STILL_TRAMP_OFF, STILL_TRAMP_MAX = _alloc(0x0018)                 # 24 B
LUT_STUB_OFF, LUT_STUB_MAX = _alloc(0x0460)                       # 1,120 B
KEY_STUB_OFF, KEY_STUB_MAX = _alloc(0x0D80)                       # 3,456 B (+4K aspect/wide mutual-excl)
VIS_HOOK_OFF, VIS_HOOK_MAX = _alloc(0x0050)                       # 80 B
VIS_REAP_OFF, VIS_REAP_MAX = _alloc(0x0040)                       # 64 B
LUT_READ_OFF, LUT_READ_MAX = _alloc(0x0160)                       # 352 B (r11 chunked LOWBUF loader)
WIDTH_OFF, WIDTH_MAX = _alloc(0x0100)                             # 256 B
DATA_OFF, DATA_MAX = _alloc(0x2000)                               # 8,192 B (+vm_ptrs/fw_ptrs)
FONT_READ_OFF, FONT_READ_MAX = _alloc(0x0600)                     # 1,536 B (loader + 8-hook unhook + paths)
FONT_CODE_MAX = 0x0540
FONT_OFF = FONT_READ_OFF
FONT_MAX = 0x8F80                                                 # 36,736 B glyph budget (255 x 144 B)
TABLE_BYTES, FILM_COUNT, SECTION_BYTES = R12.TABLE_BYTES, R12.FILM_COUNT, R12.SECTION_BYTES
FILMS_OFF = 0x20000 - FILM_COUNT * TABLE_BYTES - 0x30             # 0xEE70 — exact r12 FILMS_OFF!
assert _cur <= FILMS_OFF, f"Code+Data overflows FILMS_OFF: {_cur:#x} > {FILMS_OFF:#x}"
RESERVE_OFF = _cur
RESERVE_MAX = FILMS_OFF - RESERVE_OFF
PLUGIN_SIZE = FILMS_OFF + FILM_COUNT * TABLE_BYTES                # 131,024 B (48 B free in 128 KiB)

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
TOUCH_HOOK_VA = PLUGIN_LOAD + TOUCH_HOOK_OFF
SSCAN_HOOK_VA = PLUGIN_LOAD + SSCAN_HOOK_OFF
FW4K_HOOK_VA = PLUGIN_LOAD + FW4K_HOOK_OFF
IDGEN_VA = PLUGIN_LOAD + IDGEN_OFF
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
FONT_READ_VA = PLUGIN_LOAD + FONT_READ_OFF
UNHOOK_OFF_IN_BLOCK = 0x0400
UNHOOK_MAX = FONT_CODE_MAX - UNHOOK_OFF_IN_BLOCK
FONT_UNHOOK_VA = FONT_READ_VA + UNHOOK_OFF_IN_BLOCK
PATH_FONT_VA = FONT_READ_VA + 0x0540
PATH_FONTLOG_VA = FONT_READ_VA + 0x0550
FILMS_VA = PLUGIN_LOAD + FILMS_OFF
VIEW_W, VIEW_H, PANEL_STRIDE, ERASE_BYTES, FTR_TXT_Y = (
    R12.VIEW_W, R12.VIEW_H, R12.PANEL_STRIDE, R12.ERASE_BYTES, R12.FTR_TXT_Y)

# ---- v11.0 String Overrides (0 new glyphs vs r12 -> strictly <= 254 glyphs, all cards <= 240 px!) ----
V110_STRINGS: dict[str, str] = {
    **R12.V100_STRINGS,
    "about_v": "NOVA V11.0",
    "ht4_0":   "NOVA V11.0",
    # Page 2 Row labels & multi-value labels
    "v0": "FHD 码率",
    "v2": "4K 画幅",
    "v3": "4K 无切幅",
    "r0": "原厂码率",
    "r1": "FHD 50M",
    "r2": "FHD 100M",
    "r3": "200M ALL-I",
    "vm_0": "原厂 16:9",
    "vm_1": "4:3 3328",
    "vm_2": "C4K 4096",
    "vm_3": "3:2 3504",
    "fw_0": "原厂 1.26X",
    "fw_1": "1.12X 4608",
    "fw_2": "1.08X 4800",
    "fw_3": "1.00X 5184",
    # Updated right-hand help cards (all <= 240 px!)
    "hh2_0": "FHD 码率与 4K 画幅",
    "hh2_1": "4K 无切幅/同步扫描",
    "hh2_2": "解 29:59 录制时限",
    "hv0_0": "FHD 60/30/24p MP4",
    "hv0_1": "可选 50/100/200M",
    "hv0_2": "200M 用 V60 卡",
    "hv2_0": "4:3 / 3:2 / C4K",
    "hv2_1": "选 4K 24p MP4 录",
    "hv2_2": "与无切幅不同开",
    "hv3_0": "4K 24p 全画幅录",
    "hv3_1": "1.12X安全 1.00X全",
    "hv3_2": "与 4K 画幅不同开",
}


def build_v110_strings_and_font() -> tuple[bytes, bytes, bytes, dict[str, int], int, dict[str, int], dict[str, str]]:
    """Build v11.0 strings, pointer tables (incl. vm_ptrs, fw_ptrs, sscan_ns_tab), and 24px AA font."""
    str_src = inspect.getsource(V81.build_v81_strings_and_font)
    end_anchor = '    for i, (l0, l1, l2) in enumerate(film24_help):'
    assert end_anchor in str_src
    inject = (
        '    raw_strings.update(V110_STRINGS)\n'
        '    for _si, (_slbl, _) in enumerate(SSCAN_ENTRIES):\n'
        '        raw_strings[f"ss_{_si}"] = _slbl\n'
        '    film24_help[23] = ("高反差冷青负冲", "冷调复古风格感", "适合风光与街拍")\n'
        '    for i, (l0, l1, l2) in enumerate(film24_help):'
    )
    str_src = str_src.replace(end_anchor, inject, 1)

    ptr_anchor = '    add_ptrs("rate_ptrs", [f"r{i}" for i in range(4)])'
    assert ptr_anchor in str_src
    str_src = str_src.replace(
        ptr_anchor,
        ptr_anchor
        + '\n    add_ptrs("vm_ptrs", [f"vm_{i}" for i in range(4)])'
        + '\n    add_ptrs("fw_ptrs", [f"fw_{i}" for i in range(4)])'
        + '\n    add_ptrs("sscan_ptrs", [f"ss_{i}" for i in range(SSCAN_COUNT)])',
        1,
    )

    ret_anchor = '    assert len(buf) <= DATA_MAX, (len(buf), DATA_MAX)'
    assert ret_anchor in str_src
    str_src = str_src.replace(
        ret_anchor,
        '    sym["sscan_ns_tab"] = DATA_VA + len(buf)\n'
        '    for _, _ns in SSCAN_ENTRIES:\n'
        '        buf.extend(struct.pack("<I", _ns))\n'
        '    _cap["seen"] = dict(seen)\n'
        '    _cap["rs"] = dict(raw_strings)\n'
        '    ' + ret_anchor.strip(),
        1,
    )

    cap: dict = {}
    ns = dict(globals())
    ns["_cap"] = cap
    exec(str_src, ns)
    widths, font_bytes, data_sec, sym, n_glyphs = ns["build_v81_strings_and_font"]()
    assert n_glyphs <= 254, f"Glyph budget exceeded: {n_glyphs} > 254"
    return widths, font_bytes, data_sec, sym, n_glyphs, cap["seen"], cap["rs"]


def build_fw4k_hook_v110() -> bytes:
    """8th hook at FW4K_SITE (0x041B51EA -> rt 0x840351EA: movw r2,#0x1020; movw r1,#0x912).
    Replaces (r2, r1) ONLY when STATE_MAGIC == 'NV11', S_FW4K_B in {1,2,3}, S_VID_MODE_B == 0,
    and active readout struct [sl+0x24] == 33 (Mode-4 24p LVM).
    Preserves r0, r4..r11 and restores exact APSR flags via `cmp r5, #6` for 0x041B51F2: beq."""
    src = [
        # Default stock 4128 x 2322
        "movw r2, #0x1020",
        "movw r1, #0x0912",
        *S.mm("r3", STATE_VA),
        "ldr r12, [r3, #%d]" % V2.S_MAGIC,
        "push {r0}",
        *S.mm("r0", STATE_MAGIC),
        "cmp r12, r0",
        "pop {r0}",
        "bne fw_ret",
        "ldrb r12, [r3, #%d]" % S_VID_MODE_B,
        "cmp r12, #0", "bne fw_ret",                              # mutually exclusive with 4:3 / 3:2 / C4K
        "ldrb r3, [r3, #%d]" % S_FW4K_B,
        "cmp r3, #0", "beq fw_ret",
        "cmp r3, #4", "bhs fw_ret",
        # Verify active readout struct sl != NULL and [sl + 0x24] == 33 (our Mode-4 24p LVM!)
        "cmp sl, #0", "beq fw_ret",
        "ldr.w r12, [sl, #0x24]",
        "cmp r12, #33", "bne fw_ret",
        "cmp r3, #1", "beq fw_112",
        "cmp r3, #2", "beq fw_108",
        # S_FW4K_B == 3 -> 1.00X (5184 x 2920, 362.9 Mpx/s)
        "movw r2, #0x1440",
        "movw r1, #0x0b68",
        "b fw_ret",
        "fw_112:",                                                # 1.125X (4608 x 2592, 286.4 Mpx/s)
        "movw r2, #0x1200",
        "movw r1, #0x0a20",
        "b fw_ret",
        "fw_108:",                                                # 1.080X (4800 x 2700, 310.7 Mpx/s)
        "movw r2, #0x12c0",
        "movw r1, #0x0a8c",
        "fw_ret:",
        "cmp r5, #6",                                             # exact APSR restore for 0x041B51F2: beq!
        "bx lr",
    ]
    return S.assemble(src, FW4K_HOOK_VA, "fw4k_hook_v110")


def build_sync_v110() -> bytes:
    """SMP cache sync: v10.0 + FW4K_SITE."""
    src_text = inspect.getsource(V40.build_sync_v40)
    old = "(KEY_SITE & ~0x3F, 0x80)"
    new = (
        "(KEY_SITE & ~0x3F, 0x100), (SSCAN_SITE & ~0x3F, 0x80), "
        "(FW4K_SITE & ~0x3F, 0x80), (ID_LUT_VA, 0xC00)"
    )
    assert old in src_text
    src_text = src_text.replace(old, new, 1)
    ns = dict(globals())
    ns["UI_HOOK"], ns["EVENT_HOOK"] = V40.UI_HOOK, V40.EVENT_HOOK
    exec(src_text, ns)
    return ns["build_sync_v40"]()


def build_font_unhook_v110() -> bytes:
    """Fail-closed font failure teardown: restore ALL 8 hook sites (incl. 8 B FW4K_SITE) + SMP sync."""
    src = ["push {r4-r6, lr}"]
    for site, orig in (
        (KEY_SITE, KEY_ORIG), (FUNNEL_SITE, FUNNEL_ORIG), (LIVE_HOOK, LIVE_ORIG),
        (STILL_HOOK, STILL_ORIG), (VIS_SITE, VIS_ORIG), (TOUCH_SITE, TOUCH_ORIG),
        (SSCAN_SITE, SSCAN_ORIG), (FW4K_SITE, FW4K_ORIG0), (FW4K_SITE + 4, FW4K_ORIG1),
    ):
        src += [*S.mm("r4", site), *S.mm("r1", orig), "str r1, [r4]"]
    src += [*S.mm("r12", SYNC_VA | 1), "blx r12", "pop {r4-r6, pc}"]
    code = S.assemble(src, FONT_UNHOOK_VA, "font_unhook_v110")
    assert len(code) <= UNHOOK_MAX, (len(code), UNHOOK_MAX)
    return code


def build_font_read_v110() -> bytes:
    """r11/r12 chunked LOWBUF font loader bound to v11.0 addresses."""
    src_text = inspect.getsource(R12.build_font_read_v110)
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_font_read_v110"]()


def build_font_block_v110() -> bytes:
    return build_font_read_v110().ljust(UNHOOK_OFF_IN_BLOCK, b"\x00") + build_font_unhook_v110()


def build_lut_pack_read_v110(sym: dict[str, int]) -> bytes:
    src_text = inspect.getsource(R12.build_lut_pack_read_v110)
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_lut_pack_read_v110"](sym)


def build_idgen_v110(sym: dict[str, int]) -> bytes:
    src_text = inspect.getsource(R12.build_idgen_v100)
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_idgen_v100"](sym)


def build_sscan_hook_v110(sym: dict[str, int]) -> bytes:
    src_text = inspect.getsource(R12.build_sscan_hook_v100)
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_sscan_hook_v100"](sym)


def build_bg_task_v110() -> bytes:
    src_text = inspect.getsource(R12.build_bg_task_v100)
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_bg_task_v100"]()


def build_installer_v110(
    new_key: int, new_fb: int, new_live: int, new_still: int,
    new_vis: int, new_touch: int, new_sscan: int, new_fw4k: int,
) -> bytes:
    """v11.0 Installer: r12 7 hooks + 8th hook FW4K_SITE (8 B: bl FW4K_HOOK_VA + nop.w)."""
    src_text = inspect.getsource(V82.build_installer_v82)
    old_sig = "def build_installer_v82(new_key: int, new_fb: int, new_live: int, new_still: int, new_vis: int) -> bytes:"
    new_sig = (
        "def build_installer_v82(new_key: int, new_fb: int, new_live: int, "
        "new_still: int, new_vis: int, new_touch: int, new_sscan: int, new_fw4k: int) -> bytes:"
    )
    old_warm = '"warm:",\n        "st_go:",'
    new_warm = (
        '"warm:",\n'
        '        "movs r0, #0", "strb r0, [r5, #%d]" % S_PEEK_B,\n'
        '        "st_go:",\n'
        '        f"bl #{IDGEN_VA:#x}",'
    )
    old_h5 = '"h5:",'
    new_h5 = (
        '"h5:",\n'
        '        *S.mm("r4", TOUCH_SITE), "ldr r8, [r4]",\n'
        '        *S.mm("r1", TOUCH_ORIG), "cmp r8, r1", "bne h6", *S.mm("r1", new_touch), "str r1, [r4]",\n'
        '        "h6:",\n'
        '        *S.mm("r4", SSCAN_SITE), "ldr r8, [r4]",\n'
        '        *S.mm("r1", SSCAN_ORIG), "cmp r8, r1", "bne h7", *S.mm("r1", new_sscan), "str r1, [r4]",\n'
        '        "h7:",\n'
        '        *S.mm("r4", FW4K_SITE), "ldr r8, [r4]",\n'
        '        *S.mm("r1", FW4K_ORIG0), "cmp r8, r1", "bne h8",\n'
        '        "ldr r8, [r4, #4]", *S.mm("r1", FW4K_ORIG1), "cmp r8, r1", "bne h8",\n'
        '        *S.mm("r1", new_fw4k), "str r1, [r4]",\n'
        '        *S.mm("r1", FW4K_NOPW), "str r1, [r4, #4]",\n'
        '        "h8:",'
    )
    old_cold = (
        '        "ldr r0, [r5, #%d]" % V2.S_MAGIC, *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "beq warm",\n'
        '        "mov r0, r5", "movs r1, #0", *S.mm("r2", STATE_BYTES),\n'
    )
    new_cold = (
        '        "ldr r0, [r5, #%d]" % V2.S_MAGIC, *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "beq warm",\n'
        '        f"bl #{FONT_READ_VA:#x}", "cmp r0, #1", "bne st_font_fail",\n'
        '        "mov r0, r5", "movs r1, #0", *S.mm("r2", STATE_BYTES),\n'
    )
    old_ret = '        "add sp, #0x20", "pop {r4-r11, pc}",\n'
    new_ret = (
        '        "add sp, #0x20", "pop {r4-r11, pc}",\n'
        '        "st_font_fail:", *S.mm("r0", FONT_UNHOOK_VA | 1), "blx r0",\n'
        '        "add sp, #0x20", "pop {r4-r11, pc}",\n'
    )
    old_bls = "[LUT_READ_VA, CFG_READ_VA, VID_APPLY_VA, AE_NIGHT_VA, SYNC_VA, FS_WRITE_VA]"
    new_bls = "[FONT_READ_VA, LUT_READ_VA, CFG_READ_VA, VID_APPLY_VA, AE_NIGHT_VA, IDGEN_VA, SYNC_VA, FS_WRITE_VA]"
    for a in (old_sig, old_warm, old_h5, old_cold, old_ret, old_bls):
        assert a in src_text, f"Missing anchor in V82 installer: {a}"
    src_text = (src_text
                .replace(old_sig, new_sig, 1)
                .replace(old_warm, new_warm, 1)
                .replace(old_h5, new_h5, 1)
                .replace(old_cold, new_cold, 1)
                .replace(old_ret, new_ret, 1)
                .replace(old_bls, new_bls, 1))
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_installer_v82"](
        new_key, new_fb, new_live, new_still, new_vis, new_touch, new_sscan, new_fw4k)


def _emit_fhd_row(prefix: str, row_va: int, tag_u32: int, profiles: tuple, next_lbl: str) -> list[str]:
    """Emit fail-closed tag-guarded bitrate patcher for one FHD quality row (preserves w1=1 MP4+AAC)."""
    (br0, w0, e0a, e0b), (br1, w1, e1a, e1b), (br2, w2, e2a, e2b), (br3, w3, e3a, e3b) = profiles
    return [
        *S.mm("r4", row_va),
        "ldr r0, [r4, #0x34]", *S.mm("r1", tag_u32), "cmp r0, r1", f"bne {next_lbl}",
        "ldrb r3, [r5, #%d]" % S_FHD_MODE_B,
        f"cmp r3, #1", f"beq {prefix}_50",
        f"cmp r3, #2", f"beq {prefix}_100",
        f"cmp r3, #3", f"beq {prefix}_200",
        *S.mm("r1", br0), f"movs r2, #{w0}", f"movs r3, #{e0a}", f"mov.w r12, #{e0b}", f"b {prefix}_ap",
        f"{prefix}_50:",
        *S.mm("r1", br1), f"movs r2, #{w1}", f"movs r3, #{e1a}", f"mov.w r12, #{e1b}", f"b {prefix}_ap",
        f"{prefix}_100:",
        *S.mm("r1", br2), f"movs r2, #{w2}", f"movs r3, #{e2a}", f"mov.w r12, #{e2b}", f"b {prefix}_ap",
        f"{prefix}_200:",
        *S.mm("r1", br3), f"movs r2, #{w3}", f"movs r3, #{e3a}", f"mov.w r12, #{e3b}",
        f"{prefix}_ap:",
        # Zero-write skip if already matching!
        "ldr r0, [r4, #0x18]", "cmp r0, r1", f"bne {prefix}_wr",
        "ldr r0, [r4, #0x1c]", "cmp r0, r2", f"bne {prefix}_wr",
        "ldr r0, [r4, #0x2c]", "cmp r0, r3", f"bne {prefix}_wr",
        "ldr r0, [r4, #0x30]", "cmp r0, r12", f"beq {next_lbl}",
        f"{prefix}_wr:",
        "str r1, [r4, #0x18]", "str r2, [r4, #0x1c]",
        "str r3, [r4, #0x2c]", "str.w r12, [r4, #0x30]",
        "bic r0, r4, #0x3f", "movs r1, #0x80", "blx r6",
    ]


def build_vid_apply_v110() -> bytes:
    """v11.0 Complete Fail-Closed 8-Stage Video Apply:
      1. 29:59 recording limit (0x84C35A8C: 0xD301 <-> 0xE001)
      [Recording guard: skip stages 2-8 whenever [REC_STATE_VA] != 0!]
      2. Q23 RAM row (0x8446E730): Stock (0x08/0x31), 4:3 (0x06/0x33), C4K (0x04/0x1C), 3:2 (0x07/0x32)
      3. CAP_ASP_SITE (0x840359E2): 0x2002 (16:9/C4K), 0x2000 (4:3), 0x2001 (3:2)
      4. CAP_WIN_SITE (0x84035A64): 0xD1E9 (16:9), 0xD1DD (4:3), 0xD1F5 (C4K), 0xD1E3 (3:2)
      5. ENC_RES_SITE (0x841E0B80): 0x2403 (16:9), 0x2405 (4:3), 0x2408 (C4K), 0x2404 (3:2)
      6. C4K_TBL1/TBL2 (0x8438313C / 0x84384F24): 24.00p <-> 23.976p for C4K in-camera playback
      7. Full-FPS FHD Bitrate: M60 (60/50p) + FHD30 (30/25p) + FHD24 (24p) -> stock / 50M / 100M / 200M ALL-I
      8. Mode-4 4K Uncropped Readout: atomic NEWREC/NEWSUB (11 rate offs, +0x2A=0x0180 preserved!)
         + LVM[33] + dead Timing Row 6 + Table[1][1]/Table[21][1] 37 <-> 33!
    """
    src = [
        "push {r3-r7, lr}",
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

        # ---- Recording guard (skip all mode/sensor/encoder patches if recording!) ----
        *S.mm("r0", REC_STATE_VA), "ldr r0, [r0]",
        "cmp r0, #0", "bne vid_done",

        # ---- 2. Q23 RAM row (0x8446E730) ----
        *S.mm("r4", Q23_ROW_VA),
        "ldr r0, [r4, #0x34]", *S.mm("r1", Q23_TAG_U32), "cmp r0, r1", "bne q23_skip",
        "ldrb r3, [r5, #%d]" % S_VID_MODE_B,
        "cmp r3, #1", "beq q23_og43",
        "cmp r3, #2", "beq q23_c4k",
        "cmp r3, #3", "beq q23_og32",
        "movs r1, #%d" % Q23_CLS_STOCK, "movs r2, #%d" % Q23_ENG_STOCK, "b q23_chk",
        "q23_og43:",
        "movs r1, #%d" % Q23_CLS_OG43,  "movs r2, #%d" % Q23_ENG_OG43,  "b q23_chk",
        "q23_c4k:",
        "movs r1, #%d" % Q23_CLS_C4K,   "movs r2, #%d" % Q23_ENG_C4K,   "b q23_chk",
        "q23_og32:",
        "movs r1, #%d" % Q23_CLS_OG32,  "movs r2, #%d" % Q23_ENG_OG32,
        "q23_chk:",
        "ldr r0, [r4, #0x2c]", "cmp r0, r2", "bne q23_wr",
        "ldr r0, [r4, #0x20]", "cmp r0, r1", "beq q23_skip",
        "q23_wr:",
        "str r1, [r4, #0x20]", "str r2, [r4, #0x2c]", "str r2, [r4, #0x30]",
        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",
        "q23_skip:",

        # ---- 3. CAP_ASP_SITE (0x840359E2: 0x2002 / 0x2000 4:3 / 0x2001 3:2) ----
        *S.mm("r4", CAP_ASP_SITE),
        "ldrh r0, [r4]",
        *S.mm("r1", CAP_ASP_ORIG), "cmp r0, r1", "beq asp_ok",
        *S.mm("r1", CAP_ASP_OG43), "cmp r0, r1", "beq asp_ok",
        *S.mm("r1", CAP_ASP_OG32), "cmp r0, r1", "bne asp_skip",
        "asp_ok:",
        "ldrb r3, [r5, #%d]" % S_VID_MODE_B,
        "cmp r3, #1", "beq asp_43",
        "cmp r3, #3", "beq asp_32",
        *S.mm("r2", CAP_ASP_ORIG), "b asp_chk",
        "asp_43:",
        *S.mm("r2", CAP_ASP_OG43), "b asp_chk",
        "asp_32:",
        *S.mm("r2", CAP_ASP_OG32),
        "asp_chk:",
        "cmp r0, r2", "beq asp_skip",
        "strh r2, [r4]",
        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",
        *S.mm("r12", HELPER_VA), "blx r12",
        "asp_skip:",

        # ---- 4. CAP_WIN_SITE (0x84035A64: 0xD1E9 / 0xD1DD 4:3 / 0xD1F5 C4K / 0xD1E3 3:2) ----
        *S.mm("r4", CAP_WIN_SITE),
        "ldrh r0, [r4]",
        *S.mm("r1", CAP_WIN_STOCK), "cmp r0, r1", "beq win_ok",
        *S.mm("r1", CAP_WIN_OG43),  "cmp r0, r1", "beq win_ok",
        *S.mm("r1", CAP_WIN_C4K),   "cmp r0, r1", "beq win_ok",
        *S.mm("r1", CAP_WIN_OG32),  "cmp r0, r1", "bne win_skip",
        "win_ok:",
        "ldrb r3, [r5, #%d]" % S_VID_MODE_B,
        "cmp r3, #1", "beq win_43",
        "cmp r3, #2", "beq win_c4k",
        "cmp r3, #3", "beq win_32",
        *S.mm("r2", CAP_WIN_STOCK), "b win_chk",
        "win_43:",
        *S.mm("r2", CAP_WIN_OG43), "b win_chk",
        "win_c4k:",
        *S.mm("r2", CAP_WIN_C4K),  "b win_chk",
        "win_32:",
        *S.mm("r2", CAP_WIN_OG32),
        "win_chk:",
        "cmp r0, r2", "beq win_skip",
        "strh r2, [r4]",
        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",
        *S.mm("r12", HELPER_VA), "blx r12",
        "win_skip:",

        # ---- 5. ENC_RES_SITE (0x841E0B80: 0x2403 / 0x2405 4:3 / 0x2408 C4K / 0x2404 3:2) ----
        *S.mm("r4", ENC_RES_SITE),
        "ldrh r0, [r4]",
        *S.mm("r1", ENC_RES_STOCK), "cmp r0, r1", "beq enc_ok",
        *S.mm("r1", ENC_RES_OG43),  "cmp r0, r1", "beq enc_ok",
        *S.mm("r1", ENC_RES_C4K),   "cmp r0, r1", "beq enc_ok",
        *S.mm("r1", ENC_RES_OG32),  "cmp r0, r1", "bne c4k_stage",
        "enc_ok:",
        "ldrb r3, [r5, #%d]" % S_VID_MODE_B,
        "cmp r3, #1", "beq enc_43",
        "cmp r3, #2", "beq enc_c4k",
        "cmp r3, #3", "beq enc_32",
        *S.mm("r2", ENC_RES_STOCK), "b enc_chk",
        "enc_43:",
        *S.mm("r2", ENC_RES_OG43), "b enc_chk",
        "enc_c4k:",
        *S.mm("r2", ENC_RES_C4K),  "b enc_chk",
        "enc_32:",
        *S.mm("r2", ENC_RES_OG32),
        "enc_chk:",
        "cmp r0, r2", "beq c4k_stage",
        "strh r2, [r4]",
        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",
        *S.mm("r12", HELPER_VA), "blx r12",

        # ---- 6. C4K 23.976p in-camera playback rate fix ----
        "c4k_stage:",
        "ldrb r3, [r5, #%d]" % S_VID_MODE_B,
        "cmp r3, #2", "beq c4k_23",
        "movs r1, #5", *S.mm("r2", 1000), "b c4k_ap",
        "c4k_23:",
        "movs r1, #6", *S.mm("r2", 1001),
        "c4k_ap:",
        *S.mm("r4", C4K_TBL1_VA),
        "ldr r0, [r4, #0x10]", "cmp r0, #0x1000", "bne c4k_t2",
        "ldr r0, [r4, #0x18]", "cmp r0, r1", "bne c4k_w1",
        "ldr r0, [r4, #0x3c]", "cmp r0, r2", "beq c4k_t2",
        "c4k_w1:",
        "str r1, [r4, #0x18]", "str r2, [r4, #0x3c]",
        "push {r1, r2}", "bic r0, r4, #0x3f", "movs r1, #0x80", "blx r6", "pop {r1, r2}",
        "c4k_t2:",
        *S.mm("r4", C4K_TBL2_VA),
        "ldr r0, [r4, #0x10]", "cmp r0, #0x1000", "bne fhd60_stage",
        "ldr r0, [r4, #0x18]", "cmp r0, r1", "bne c4k_w2",
        "ldr r0, [r4, #0x3c]", "cmp r0, r2", "beq fhd60_stage",
        "c4k_w2:",
        "str r1, [r4, #0x18]", "str r2, [r4, #0x3c]",
        "bic r0, r4, #0x3f", "movs r1, #0x80", "blx r6",

        # ---- 7. Full-FPS FHD Bitrate (M60 60/50p + FHD 30/25p + C24 24p) ----
        "fhd60_stage:",
        *_emit_fhd_row("m60",   M60_ROW_VA,   M60_TAG_U32,   M60_PROFILES,   "fhd30_stage"),
        "fhd30_stage:",
        *_emit_fhd_row("fhd30", FHD30_ROW_VA, FHD30_TAG_U32, FHD30_PROFILES, "fhd24_stage"),
        "fhd24_stage:",
        *_emit_fhd_row("fhd24", FHD24_ROW_VA, FHD24_TAG_U32, FHD24_PROFILES, "fw4k_stage"),

        # ---- 8. Mode-4 4K Uncropped Readout (atomic LVM 33 + dead Row 6 + 11-off NEWSUB!) ----
        "fw4k_stage:",
        *S.mm("r4", TBL1_ROW1_LVM_VA),
        "ldr r0, [r4]",
        "cmp r0, #37", "beq fw_tbl_ok",
        "cmp r0, #33", "bne vid_done",                            # Fail-closed!
        "fw_tbl_ok:",
        # Want Mode-4 LVM 33 ONLY when S_VID_MODE_B == 0 AND S_FW4K_B != 0
        "ldrb r2, [r5, #%d]" % S_VID_MODE_B,
        "cmp r2, #0", "bne fw_want_off",
        "ldrb r3, [r5, #%d]" % S_FW4K_B,
        "cmp r3, #0", "bne fw_want_on",

        "fw_want_off:",
        "cmp r0, #37", "beq vid_done",                            # Already stock -> zero-write skip!
        # Reverse-order atomic restore: Table[1][1] & Table[21][1] FIRST -> Timing Row 6 -> LVM[33]
        "movs r1, #37",
        "str r1, [r4]",
        *S.mm("r2", TBL21_ROW1_LVM_VA), "str r1, [r2]",
        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",
        *S.mm("r0", TBL21_ROW1_LVM_VA & ~0x3F), "movs r1, #0x40", "blx r6",
        # Restore Timing Row 6 -> {9, 3996, REC_9_3996_CM}
        *S.mm("r4", TIMING_ROW6_VA),
        "movs r1, #9", "str r1, [r4, #0]",
        *S.mm("r1", 3996), "str r1, [r4, #4]",
        *S.mm("r1", REC_9_3996_CM), "str r1, [r4, #8]",
        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",
        # Restore empty LVM slot 33 -> 0xFFFF across all 5 tables
        *S.mm("r1", 0xFFFF),
        *S.mm("r2", LVM33_MODE_VA),   "str r1, [r2]",
        *S.mm("r2", LVM33_FPS_VA),    "strh r1, [r2]",
        *S.mm("r2", LVM33_FPS100_VA), "strh r1, [r2]",
        *S.mm("r2", LVM33_AUX_VA),    "str r1, [r2]",
        *S.mm("r2", LVM33_DRV_VA),    "str r1, [r2]",
        "b fw_fl_lvm",

        "fw_want_on:",
        "cmp r0, #33", "beq vid_done",                            # Already Mode-4 LVM 33 -> zero-write skip!
        # Fail-closed check: LVM33_MODE must be 0xFFFF (or 4) and Timing Row 6 must be 9 (or 4)
        *S.mm("r2", LVM33_MODE_VA), "ldr r0, [r2]",
        *S.mm("r1", 0xFFFF), "cmp r0, r1", "beq fw_m33_ok",
        "cmp r0, #4", "bne vid_done",
        "fw_m33_ok:",
        *S.mm("r2", TIMING_ROW6_VA), "ldr r0, [r2]",
        "cmp r0, #9", "beq fw_r6_ok",
        "cmp r0, #4", "bne vid_done",
        "fw_r6_ok:",
        # Step A: Build NEWREC (0x3C B = 15 words) from REC_4_2997
        *S.mm("r0", REC_4_2997_VA), *S.mm("r1", NEWREC_VA), "movs r2, #15",
        "cp_nr:", "ldr r3, [r0], #4", "str r3, [r1], #4", "subs r2, #1", "bne cp_nr",
        *S.mm("r1", NEWREC_VA),
        *S.mm("r2", 826), "strh r2, [r1, #8]",
        *S.mm("r2", 861), "strh r2, [r1, #10]",
        *S.mm("r2", 4090), "strh r2, [r1, #12]",
        *S.mm("r2", NEWSUB_CM), "str r2, [r1, #0x1c]",
        # Step B: Build NEWSUB (0x154 B = 85 words) from SUB_4_2997 + ONLY 11 RATE11_OFFS (preserve +0x2A=0x0180!)
        *S.mm("r0", SUB_4_2997_VA), *S.mm("r1", NEWSUB_VA), "movs r2, #85",
        "cp_ns:", "ldr r3, [r0], #4", "str r3, [r1], #4", "subs r2, #1", "bne cp_ns",
        *S.mm("r0", SUB_B_2398_VA), *S.mm("r1", NEWSUB_VA),
        "adr r7, rate11_tbl", "movs r2, #11",
        "cp_rt:",
        "ldrh r3, [r7], #2",
        "ldrh r12, [r0, r3]",
        "strh r12, [r1, r3]",
        "subs r2, #1", "bne cp_rt",
        *S.mm("r0", NEWREC_VA), *S.mm("r1", 0x1C0), "blx r6",
        # Step C: Populate empty LVM slot 33 across all 5 tables
        *S.mm("r2", LVM33_MODE_VA),   "movs r1, #4", "str r1, [r2]",
        *S.mm("r2", LVM33_FPS_VA),    "movs r1, #24", "strh r1, [r2]",
        *S.mm("r2", LVM33_FPS100_VA), *S.mm("r1", 2398), "strh r1, [r2]",
        *S.mm("r2", LVM33_AUX_VA),    "movs r1, #3", "str r1, [r2]",
        *S.mm("r2", LVM33_DRV_VA),    *S.mm("r1", 0x40000024), "str r1, [r2]",
        # Step D: Write dead Timing Row 6 -> {4, 2398, NEWREC_CM}
        *S.mm("r2", TIMING_ROW6_VA),
        "movs r1, #4", "str r1, [r2, #0]",
        *S.mm("r1", 2398), "str r1, [r2, #4]",
        *S.mm("r1", NEWREC_CM), "str r1, [r2, #8]",
        *S.mm("r0", TIMING_ROW6_VA & ~0x3F), "movs r1, #0x40", "blx r6",
        # Clean all 5 LVM[33] lines BEFORE flipping Table[1][1]/Table[21][1]
        *S.mm("r0", LVM33_MODE_VA & ~0x3F),   "movs r1, #0x40", "blx r6",
        *S.mm("r0", LVM33_FPS_VA & ~0x3F),    "movs r1, #0x40", "blx r6",
        *S.mm("r0", LVM33_FPS100_VA & ~0x3F), "movs r1, #0x40", "blx r6",
        *S.mm("r0", LVM33_AUX_VA & ~0x3F),    "movs r1, #0x40", "blx r6",
        *S.mm("r0", LVM33_DRV_VA & ~0x3F),    "movs r1, #0x40", "blx r6",
        # Step E (LAST): Flip Table[1][1] & Table[21][1] 37 -> 33!
        "movs r1, #33",
        "str r1, [r4]",
        *S.mm("r2", TBL21_ROW1_LVM_VA), "str r1, [r2]",
        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",
        *S.mm("r0", TBL21_ROW1_LVM_VA & ~0x3F), "movs r1, #0x40", "blx r6",
        "b vid_done",

        "fw_fl_lvm:",
        *S.mm("r0", LVM33_MODE_VA & ~0x3F),   "movs r1, #0x40", "blx r6",
        *S.mm("r0", LVM33_FPS_VA & ~0x3F),    "movs r1, #0x40", "blx r6",
        *S.mm("r0", LVM33_FPS100_VA & ~0x3F), "movs r1, #0x40", "blx r6",
        *S.mm("r0", LVM33_AUX_VA & ~0x3F),    "movs r1, #0x40", "blx r6",
        *S.mm("r0", LVM33_DRV_VA & ~0x3F),    "movs r1, #0x40", "blx r6",

        "vid_done:",
        "pop {r3-r7, pc}",
        ".balign 4",
        "rate11_tbl:",
        ".hword " + ", ".join(hex(x) for x in RATE11_OFFS),
    ]
    return S.assemble(src, VID_APPLY_VA, "vid_apply_v110")


def build_key_stub_v110() -> bytes:
    """v11.0 Key Handler: r12 base + 4-way 4K 画幅 (Row 2) + 4-way 4K 无切幅 (Row 3) with mutual exclusion + Reset."""
    src_text = inspect.getsource(R12.build_key_stub_v100)

    # Replace kv_og / kv_c4k with 4-way S_VID_MODE_B (0..3, clears S_FW4K_B) & 4-way S_FW4K_B (0..3, clears S_VID_MODE_B)
    old_kv_block = (
        '        \'        "kv_og:",\\n\'\n'
        '        \'        "ldrb r2, [r3, #%d]" % S_VID_MODE_B, "cmp r2, #1", "beq kv_m0", "movs r2, #1", "b kv_ms",\\n\'\n'
        '        \'        "kv_c4k:",\\n\'\n'
        '        \'        "ldrb r2, [r3, #%d]" % S_VID_MODE_B, "cmp r2, #2", "beq kv_m0", "movs r2, #2", "b kv_ms",\\n\'\n'
        '        \'        "kv_m0:", "movs r2, #0",\\n\'\n'
        '        \'        "kv_ms:", "strb r2, [r3, #%d]" % S_VID_MODE_B,\\n\''
    )
    new_kv_block = (
        '        \'        "kv_og:",\\n\'\n'
        '        \'        "ldrb r2, [r3, #%d]" % S_VID_MODE_B, "adds r2, #1", "cmp r2, #4", "blo kv_ms", "movs r2, #0",\\n\'\n'
        '        \'        "kv_ms:", "strb r2, [r3, #%d]" % S_VID_MODE_B,\\n\'\n'
        '        \'        "cmp r2, #0", "beq kv_ap", "movs r2, #0", "strb r2, [r3, #%d]" % S_FW4K_B, "b kv_ap",\\n\'\n'
        '        \'        "kv_c4k:",\\n\'\n'
        '        \'        "ldrb r2, [r3, #%d]" % S_FW4K_B, "adds r2, #1", "cmp r2, #4", "blo kv_fw", "movs r2, #0",\\n\'\n'
        '        \'        "kv_fw:", "strb r2, [r3, #%d]" % S_FW4K_B,\\n\'\n'
        '        \'        "cmp r2, #0", "beq kv_ap", "movs r2, #0", "strb r2, [r3, #%d]" % S_VID_MODE_B,\\n\''
    )
    assert old_kv_block in src_text, "Missing kv_og/kv_c4k anchor in R12 key_stub"
    src_text = src_text.replace(old_kv_block, new_kv_block, 1)

    # Also clear S_FW4K_B on Reset (kt_rst) — include following S_NIGHT_LVL_B line so it matches ONLY kt_rst (NOT DISP toggle!)
    old_rst_v100 = (
        '        \'        "strb r2, [r3, #%d]" % S_PEEK_B,\\n\'\n'
        '        \'        "strb r2, [r3, #%d]" % S_NIGHT_LVL_B, "strb r2, [r3, #%d]" % S_AE_MINSS_B,\''
    )
    new_rst_v100 = (
        '        \'        "strb r2, [r3, #%d]" % S_PEEK_B, "strb r2, [r3, #%d]" % S_FW4K_B,\\n\'\n'
        '        \'        "strb r2, [r3, #%d]" % S_NIGHT_LVL_B, "strb r2, [r3, #%d]" % S_AE_MINSS_B,\''
    )
    assert src_text.count(old_rst_v100) == 1, "Missing unique kt_rst anchor in R12 key_stub"
    src_text = src_text.replace(old_rst_v100, new_rst_v100, 1)

    ns = dict(globals())
    ns["fix_external_bls_all"] = R12.fix_external_bls_all
    exec(src_text, ns)
    return ns["build_key_stub_v100"]()


def build_draw_v110(sym: dict[str, int]) -> bytes:
    """v11.0 Renderer:
      - Page 2 Row 2 ('4K 画幅') draws 4-state vm_ptrs (原厂 16:9 / 4:3 3328 / C4K 4096 / 3:2 3504).
      - Page 2 Row 3 ('4K 无切幅') draws 4-state fw_ptrs (原厂 1.26X / 1.12X 4608 / 1.08X 4800 / 1.00X 5184).
      - Peek bottom bar fixes cramped 4 px (#16 bytes) -> clean 12 px (#48 bytes) gap before strength %.
    """
    src_text = inspect.getsource(R12.build_draw_v100)

    old_vv = (
        '         \'        "vv_og:", "ldrb r0, [r11, #%d]" % S_VID_MODE_B, "movs r2, #0", "cmp r0, #1", "bne dr_tog", "movs r2, #1", "b dr_tog",\\n\'\n'
        '         \'        "vv_c4k:", "ldrb r0, [r11, #%d]" % S_VID_MODE_B, "movs r2, #0", "cmp r0, #2", "bne dr_tog", "movs r2, #1", "b dr_tog",\\n\''
    )
    new_vv = (
        '         \'        "vv_og:", "ldrb r0, [r11, #%d]" % S_VID_MODE_B, *S.mm("r2", sym["vm_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",\\n\'\n'
        '         \'        "ldrb r0, [r11, #%d]" % S_VID_MODE_B, "cmp r0, #0", "bne dr_val_amb", "b dr_val_gray",\\n\'\n'
        '         \'        "vv_c4k:", "ldrb r0, [r11, #%d]" % S_FW4K_B, *S.mm("r2", sym["fw_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",\\n\'\n'
        '         \'        "ldrb r0, [r11, #%d]" % S_FW4K_B, "cmp r0, #0", "bne dr_val_amb", "b dr_val_gray",\\n\''
    )
    assert old_vv in src_text, "Missing vv_og/vv_c4k anchor in R12 draw"
    src_text = src_text.replace(old_vv, new_vv, 1)

    # Fix Peek bottom-bar spacing between film name and strength (and main film -> stack label):
    # 32-bit BGRA = 4 Bpp, so #16 was 4 px; #48 = 12 px clean visual gap (still fits inside 610 px)!
    assert src_text.count('"adds r6, r0, #16",') == 3, "Expected 3 Peek spacing anchors"
    src_text = src_text.replace('"adds r6, r0, #16",', '"adds r6, r0, #48",')

    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_draw_v100"](sym)


def _sync_vas() -> None:
    R12._sync_vas()
    for name in (
        "INST_VA", "FS_WRITE_VA", "CFG_READ_VA", "SYNC_VA", "HELPER_VA",
        "PATH_LOG_VA", "PATH_CFG_VA", "PATH_LUTS_VA", "TRAMP_VA", "SWAP_VA", "TEXT_VA",
        "TOGGLE_VA", "FMT_U32_VA", "DRAW_VA", "BG_TASK_VA", "REDRAW_VA", "ERASE_VA",
        "VID_APPLY_VA", "TOUCH_HOOK_VA", "SSCAN_HOOK_VA", "FW4K_HOOK_VA", "IDGEN_VA",
        "AE_NIGHT_VA", "LIVE_TRAMP_VA", "STILL_TRAMP_VA",
        "LUT_STUB_VA", "KEY_STUB_VA", "VIS_HOOK_VA", "VIS_REAP_VA", "LUT_READ_VA",
        "WIDTH_VA", "DATA_VA", "FONT_VA", "FONT_READ_VA", "FONT_UNHOOK_VA",
        "PATH_FONT_VA", "PATH_FONTLOG_VA", "ID_LUT_VA", "FILMS_VA", "WORK_LUT_VA",
        "STOCK_BUF_VA", "PLUGIN_SIZE", "STATE_MAGIC", "STATE_BYTES", "CFG_MAGIC",
        "SW30_MASK", "DATA_MAX", "FONT_MAX", "S_OVL_REC_B", "S_VID_MODE_B",
        "BG_SESSION_DIRTY_VA", "REC_STATE_VA", "CAM_MODE_VA",
        "S_FHD_MODE_B", "S_SSCAN_IDX_B", "S_PEEK_B", "S_LUT_TAB_B", "S_FW4K_B",
    ):
        for mod in (
            V2, V3, V31, V34, V35, V40, V41, V42, V50, V60, V61, V70, V73, V80, V81, V82,
            V83, V84, V85, V86, V87, V88, V89, V90, V91, V92, V93, V94, V95, V96, V97, V98, V99, R12,
        ):
            if hasattr(mod, name):
                setattr(mod, name, globals()[name])


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    _sync_vas()
    assert PLUGIN_LOAD + PLUGIN_SIZE <= 0x847F0000, f"Plugin overflows 128 KiB: {PLUGIN_SIZE} > 0x20000"

    new_key   = struct.unpack("<I", S.assemble([f"bl #{KEY_STUB_VA:#x}"],    KEY_SITE,    "k"))[0]
    new_fb    = struct.unpack("<I", S.assemble([f"b.w #{TRAMP_VA:#x}"],      FUNNEL_SITE, "f"))[0]
    new_live  = struct.unpack("<I", S.assemble([f"bl #{LIVE_TRAMP_VA:#x}"],  LIVE_HOOK,   "l"))[0]
    new_still = struct.unpack("<I", S.assemble([f"b.w #{STILL_TRAMP_VA:#x}"], STILL_HOOK, "s"))[0]
    new_vis   = struct.unpack("<I", S.assemble([f"bl #{VIS_HOOK_VA:#x}"],    VIS_SITE,    "v"))[0]
    new_touch = struct.unpack("<I", S.assemble([f"bl #{TOUCH_HOOK_VA:#x}"],  TOUCH_SITE,  "t"))[0]
    new_sscan = struct.unpack("<I", S.assemble([f"bl #{SSCAN_HOOK_VA:#x}"],  SSCAN_SITE,  "ss"))[0]
    new_fw4k  = struct.unpack("<I", S.assemble([f"bl #{FW4K_HOOK_VA:#x}"],   FW4K_SITE,   "fw"))[0]

    widths, font_bytes, data_sec, sym, n_glyphs, seen, rs = build_v110_strings_and_font()
    global FONT_BYTES, FONT_NGLYPHS, FONT_CRC32, FONT_FILE_BYTES
    font_bytes = font_bytes[:(n_glyphs + 1) * 144]
    FONT_NGLYPHS, FONT_BYTES = len(font_bytes) // 144, len(font_bytes)
    assert FONT_BYTES == (n_glyphs + 1) * 144 and FONT_NGLYPHS == n_glyphs + 1 and FONT_BYTES + 0x10 <= FONT_MAX
    FONT_CRC32 = zlib.crc32(font_bytes) & 0xFFFFFFFF
    font_file = R12.build_font_file_v110(font_bytes)
    FONT_FILE_BYTES = len(font_file)

    # Static binary contract checks against decoded 03_program.bin
    _prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    assert PADS.pad_start(_prog) == PAD_FILE_OFF
    assert all(b == 0xFF for b in _prog[PAD_FILE_OFF:A.PROGRAM_TAIL_FILE_OFF])
    assert struct.unpack_from("<2I", _prog, FW4K_SITE_LINK - A.PROGRAM_LINK_BASE) == (FW4K_ORIG0, FW4K_ORIG1)
    assert struct.unpack_from("<I", _prog, 0x04845078 - A.PROGRAM_LINK_BASE)[0] == 37
    assert struct.unpack_from("<I", _prog, 0x04845000 - A.PROGRAM_LINK_BASE)[0] == 37
    assert struct.unpack_from("<3I", _prog, 0x0484AF80 - A.PROGRAM_LINK_BASE) == (9, 3996, REC_9_3996_CM)
    assert struct.unpack_from("<I", _prog, 0x0484544C - A.PROGRAM_LINK_BASE)[0] == 0xFFFF
    assert struct.unpack_from("<I", _prog, 0x048457F4 - A.PROGRAM_LINK_BASE)[0] == 0xFFFF
    assert struct.unpack_from("<H", _prog, 0x0484934C + 0x2A - A.PROGRAM_LINK_BASE)[0] == 0x0180
    assert struct.unpack_from("<I", _prog, FHD30_ROW_LINK + 0x34 - A.PROGRAM_LINK_BASE)[0] == FHD30_TAG_U32
    assert struct.unpack_from("<I", _prog, FHD24_ROW_LINK + 0x34 - A.PROGRAM_LINK_BASE)[0] == FHD24_TAG_U32

    # Exact pixel-width audit on all right-hand card lines (<= 240 px), footers, and Peek bar (12 px gap!)
    def px_w(txt: str) -> int:
        return sum(widths[seen[ch]] for ch in txt)

    max_card_px, max_card_k = 0, ""
    for k, v in rs.items():
        if k.startswith(("hh", "hf", "hv", "ho", "he", "ht", "f24_")) and k[-2:] in ("_0", "_1", "_2"):
            w = px_w(v)
            if w > max_card_px:
                max_card_px, max_card_k = w, f"{k}={v!r}"
            assert w <= 240, f"Right-card line overflow ({w} > 240 px): {k}={v!r}"
    for fk in ("ftr_home", "ftr_sub", "ftr_pick", "ftr_pre", "ftr_pres"):
        assert px_w(rs[fk]) <= 676, f"Footer overlaps autosave ({px_w(rs[fk])} > 676 px): {fk}={rs[fk]!r}"
    for pk in ("pk_ftr_ss", "pk_ftr_sub", "pk_hint_lut"):
        assert px_w(rs[pk]) <= 816, f"Peek footer overflow ({px_w(rs[pk])} > 816 px): {pk}={rs[pk]!r}"
    _max_film_px = max(px_w(rs[f"film_{i}"]) for i in range(24))
    _dual_w = px_w(rs["pk_main"]) + _max_film_px + 12 + px_w(rs["pk_stack"]) + _max_film_px + 12 + px_w(rs["str_10"])
    assert _dual_w <= 610, f"Peek dual line too wide ({_dual_w} > 610 px)"
    assert px_w(rs["tab_single"]) <= 80 and px_w(rs["tab_dual"]) <= 80

    parts = [
        ("installer_v110", build_installer_v110(new_key, new_fb, new_live, new_still, new_vis, new_touch, new_sscan, new_fw4k), INST_OFF, INST_MAX),
        ("fs_write",       V2.build_fs_write(),                 FS_WRITE_OFF,    FS_WRITE_MAX),
        ("cfg_read_v110",  V73.build_cfg_read_v73(),            CFG_READ_OFF,    CFG_READ_MAX),
        ("sync_v110",      build_sync_v110(),                   SYNC_OFF,        SYNC_MAX),
        ("helper",         V2.build_helper(),                   HELPER_OFF,      HELPER_MAX),
        ("tramp",          V2.build_tramp(),                    TRAMP_OFF,       TRAMP_MAX),
        ("swap_v96",       V96.build_swap_v96(),                SWAP_OFF,        SWAP_MAX),
        ("text_aa_v73",    V73.build_text_aa_v73(),             TEXT_OFF,        TEXT_MAX),
        ("toggle",         V31.build_toggle_pill_30(),          TOGGLE_OFF,      TOGGLE_MAX),
        ("fmt_u32_v81",    V81.build_fmt_u32_v81(sym),          FMT_U32_OFF,     FMT_U32_MAX),
        ("draw_v110",      build_draw_v110(sym),                DRAW_OFF,        DRAW_MAX),
        ("bg_task_v110",   build_bg_task_v110(),                BG_TASK_OFF,     BG_TASK_MAX),
        ("redraw_v42",     V42.build_redraw_v42(),              REDRAW_OFF,      REDRAW_MAX),
        ("erase",          V31.build_erase_v31(),               ERASE_OFF,       ERASE_MAX),
        ("vid_apply_v110", build_vid_apply_v110(),              VID_APPLY_OFF,   VID_APPLY_MAX),
        ("touch_hook_v96", V96.build_touch_hook_v96(),          TOUCH_HOOK_OFF,  TOUCH_HOOK_MAX),
        ("sscan_hook_v110", build_sscan_hook_v110(sym),         SSCAN_HOOK_OFF,  SSCAN_HOOK_MAX),
        ("fw4k_hook_v110", build_fw4k_hook_v110(),              FW4K_HOOK_OFF,   FW4K_HOOK_MAX),
        ("idgen_v110",     build_idgen_v110(sym),               IDGEN_OFF,       IDGEN_MAX),
        ("ae_night_v84",   V84.build_ae_night_apply_v84(sym),   AE_NIGHT_OFF,    AE_NIGHT_MAX),
        ("live_tramp",     V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt110"),  LIVE_TRAMP_OFF,  LIVE_TRAMP_MAX),
        ("still_tramp",    V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st110"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub_v97",   V97.build_lut_stub_v97(sym),         LUT_STUB_OFF,    LUT_STUB_MAX),
        ("key_stub_v110",  build_key_stub_v110(),               KEY_STUB_OFF,    KEY_STUB_MAX),
        ("vis_hook",       V35.build_vis_hook_v35(),            VIS_HOOK_OFF,    VIS_HOOK_MAX),
        ("vis_reap",       V41.build_vis_reapply_v41(),         VIS_REAP_OFF,    VIS_REAP_MAX),
        ("lut_read",       build_lut_pack_read_v110(sym),       LUT_READ_OFF,    LUT_READ_MAX),
        ("widths",         widths,                              WIDTH_OFF,       WIDTH_MAX),
        ("data",           data_sec,                            DATA_OFF,        DATA_MAX),
        ("font_read_v110", build_font_block_v110(),             FONT_READ_OFF,   FONT_READ_MAX),
    ]

    img = bytearray(PLUGIN_SIZE)
    budget = {}
    over = [(n, len(c), m) for n, c, _, m in parts if len(c) > m]
    if over:
        for n, c, _, m in parts:
            print(f"  {n:16s}: {len(c):5d} / {m:5d} (free {m - len(c):5d})")
        raise AssertionError(f"Section overflow: {over}")
    for name, code, off, maxn in parts:
        img[off:off + len(code)] = code
        budget[name] = {"off": hex(off), "len": len(code), "max": maxn, "free": maxn - len(code)}

    img[PATHS_OFF:PATHS_OFF + len(V1.PATH_LOG)] = V1.PATH_LOG
    img[PATHS_OFF + 0x18:PATHS_OFF + 0x18 + len(V1.PATH_CFG)] = V1.PATH_CFG
    img[PATHS_OFF + 0x30:PATHS_OFF + 0x30 + len(PATH_LUTS)] = PATH_LUTS
    assert budget["font_read_v110"]["len"] <= FONT_CODE_MAX
    img[PATH_FONT_VA - PLUGIN_LOAD:PATH_FONT_VA - PLUGIN_LOAD + len(PATH_FONT)] = PATH_FONT
    img[PATH_FONTLOG_VA - PLUGIN_LOAD:PATH_FONTLOG_VA - PLUGIN_LOAD + len(PATH_FONTLOG)] = PATH_FONTLOG
    assert not any(img[RESERVE_OFF:FILMS_OFF]), "v11.0 reserve must stay zero"

    recs = LSEL.load_pack(V1.NOVALUTS)
    for i, (_, idx, _) in enumerate(ZH.FILMS_ZH):
        off = FILMS_OFF + i * TABLE_BYTES
        img[off:off + TABLE_BYTES] = LSEL.pack_logical(recs[idx][2])

    struct.pack_into("<4sIIIIIII", img, 0, b"G95P", 0x00200001, PLUGIN_SIZE, 0x20, PLUGIN_LOAD, 0, 1, 1)
    struct.pack_into("<I", img, 0x14, zlib.crc32(img) & 0xFFFFFFFF)
    with open(OUT, "wb") as fp:
        fp.write(img)
    with open(OUT_FONT, "wb") as fp:
        fp.write(font_file)

    sha = hashlib.sha256(img).hexdigest()
    font_sha = hashlib.sha256(font_file).hexdigest()
    meta = {
        "version": "v11.0-zh", "path": OUT, "size": len(img), "free_128k": 0x20000 - len(img),
        "free_for_new_code": RESERVE_MAX + sum(b["free"] for b in budget.values()),
        "font": {"path": OUT_FONT, "size": len(font_file), "sha256": font_sha, "payload_bytes": FONT_BYTES,
                 "payload_crc32": f"{FONT_CRC32:08x}", "va": hex(FONT_VA), "slot_bytes": FONT_SLOT_BYTES,
                 "pad_lo_va": hex(PAD_LO_VA), "pad_hi_va": hex(PAD_HI_VA), "sd_path": "A:\\G95FONT.BIN"},
        "sha256": sha, "plugin_load": hex(PLUGIN_LOAD), "state_va": hex(STATE_VA),
        "state_magic": hex(STATE_MAGIC), "id_lut_va": hex(ID_LUT_VA),
        "fw4k_site": hex(FW4K_SITE), "fw4k_hook_va": hex(FW4K_HOOK_VA),
        "newrec_va": hex(NEWREC_VA), "newsub_va": hex(NEWSUB_VA),
        "m60_row_va": hex(M60_ROW_VA), "fhd30_row_va": hex(FHD30_ROW_VA), "fhd24_row_va": hex(FHD24_ROW_VA),
        "sscan_site": hex(SSCAN_SITE), "sscan_target": hex(SSCAN_TARGET), "cap_rec_va": hex(CAP_REC_VA),
        "glyphs": n_glyphs, "max_card_px": max_card_px, "max_card_key": max_card_k,
        "budget": budget,
    }
    with open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8") as fp:
        json.dump(meta, fp, indent=2, ensure_ascii=False)
    print(f"BUILT NOVA v11.0 ZH: {OUT} ({len(img)} B) + {OUT_FONT} ({len(font_file)} B, sha256={font_sha})")
    print(f"  plugin sha256={sha}  glyphs={n_glyphs}/254  max_card={max_card_px}/240px ({max_card_k})  reserve={RESERVE_MAX} B")
    for k in ("installer_v110", "sync_v110", "draw_v110", "vid_apply_v110",
              "fw4k_hook_v110", "sscan_hook_v110", "key_stub_v110", "data", "font_read_v110"):
        b = budget[k]
        print(f"  {k:16s}: {b['len']:5d}/{b['max']:5d} (free {b['free']:5d})")


if __name__ == "__main__":
    main()
