#!/usr/bin/env python3
"""G95 NOVA v12.0-zh — Luminol-Style Native Rec Quality Menu Unlock + Generic Sub-Pickers + Dial/Wheel Control + 4K 1.12X Standby LV Sync.

Built strictly non-overwriting on top of hardware-verified v11.1-zh (locked r12 / v11.0 / v11.1 files untouched):
  1. Luminol-style Opt-In Native Rec Quality Menu Unlock (`S_NAT_MENU_B`, Page 2 Row 0, cold-boot OFF):
     - Unlocks 10 built-in MP4 FHD high-bitrate/24p QIDs directly into Panasonic's native Rec Quality menu & Q-Menu
       with official built-in UTF-16LE strings already present in 05_postboot1.bin (preserving 100% of stock modes!):
         * FHD 60p/50p: 50M (0x63), 100M (0x50), 200M ALL-I (0x62)
         * FHD 30p/25p: 50M (0x65), 100M (0x53), 200M ALL-I (0x64)
         * FHD 24p:     24M (0x25), 50M (0x69), 100M (0x56), 200M ALL-I (0x68)
     - Fail-closed anchor check across ALL 16 firmware sites before any write; flips 9 w7=2 encoder rows fmt 3->1
       (standard MP4+AAC audio, matching hardware-verified P1104541.MP4); 2 tiny visibility hooks at 0x841205E4
       (main Rec Quality menu) & 0x84120D72 (Q-Menu); 100% atomic restore when toggled OFF or card removed!
  2. Generic Sub-Picker List UI (Page 8, `S_PAGE == 8`):
     - Replaces inline right-key cycling on ALL 7 multi-option rows with a unified scrollable sub-picker list
       (matching the Film Picker): UP/DOWN or Dial scrolls, live right-hand help card, amber '已选' active marker,
       SET/RIGHT confirms & returns, LEFT cancels & returns. Pure binary toggles remain fast inline switches.
     - Consolidates 4K modes into a single 5-option '4K 24p 模式' sub-picker (原厂 16:9 / 宽幅 1.12X / 3:2 3504 /
       4:3 3328 / C4K 4096) and permanently drops the silicon-exceeding 4800 / 5184 tiers proven in v11.1 UAT.
     - Fallback Stage 7 'FHD 兼容码率' also patches duplicate FHD30 row 0x045EE640 (id=0x6e) for 100% 25p/30p coverage.
  3. Full Dial & Control Wheel Navigation:
     - Reads G95 Bank-1 virtual dial bits at KEY_STATE+0x10 (0x55 = CW -> DOWN/Next, 0xAA = CCW -> UP/Prev)
       covering D-pad Control Wheel + Front Dial + Rear Dial across ALL 9 menu pages & DISP. Peek, while keeping
       100% dial mute in `do_mt:` (0% leak to stock camera).
  4. 4K 24p 1.12X (4608x2592) 1:1 Standby Live View Framing Sync:
     - `fw4k_hook_v120` widens both recording (`lvm == 33`) AND 4K 24p standby Live View (`lvm == 0` when
       `CAP_REC_VA+0x156 == 5 && CAP_REC_VA+0x155 == 1`), keeping 4K 30p / FHD / photo untouched!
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
import g95_nova_v11_0_zh_build as V110                            # noqa: E402
import g95_nova_v11_1_zh_build as V111                            # noqa: E402
import g95_pad_ref_scan as PADS                                   # noqa: E402

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v12_0_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
OUT_FONT = os.path.join(OUT_DIR, "G95FONT.BIN")

# Re-export verified firmware constants from v11.0 / v11.1 (layout & magic defined fresh below!)
PLUGIN_LOAD = V110.PLUGIN_LOAD
HOLD_SCANS, SW30_MASK, MUTE_MASK = V110.HOLD_SCANS, V110.SW30_MASK, V110.MUTE_MASK
TOUCH_SITE, TOUCH_ORIG, TOUCH_TARGET = V110.TOUCH_SITE, V110.TOUCH_ORIG, V110.TOUCH_TARGET
C4K_TBL1_VA, C4K_TBL2_VA = V110.C4K_TBL1_VA, V110.C4K_TBL2_VA
CAM_MODE_VA, REC_STATE_VA = V110.CAM_MODE_VA, V110.REC_STATE_VA
DCACHE_CLEAN_INV = V110.DCACHE_CLEAN_INV
CAP_ASP_SITE, CAP_ASP_ORIG, CAP_ASP_OG43, CAP_ASP_OG32 = (
    V110.CAP_ASP_SITE, V110.CAP_ASP_ORIG, V110.CAP_ASP_OG43, V110.CAP_ASP_OG32)
CAP_WIN_SITE, CAP_WIN_STOCK, CAP_WIN_OG43, CAP_WIN_C4K, CAP_WIN_OG32 = (
    V110.CAP_WIN_SITE, V110.CAP_WIN_STOCK, V110.CAP_WIN_OG43, V110.CAP_WIN_C4K, V110.CAP_WIN_OG32)
ENC_RES_SITE, ENC_RES_STOCK, ENC_RES_OG43, ENC_RES_C4K, ENC_RES_OG32 = (
    V110.ENC_RES_SITE, V110.ENC_RES_STOCK, V110.ENC_RES_OG43, V110.ENC_RES_C4K, V110.ENC_RES_OG32)
MENU_ON_VA = V110.MENU_ON_VA
Q23_ROW_VA, Q23_TAG_U32 = V110.Q23_ROW_VA, V110.Q23_TAG_U32
Q23_CLS_STOCK, Q23_ENG_STOCK = V110.Q23_CLS_STOCK, V110.Q23_ENG_STOCK
Q23_CLS_OG43, Q23_ENG_OG43 = V110.Q23_CLS_OG43, V110.Q23_ENG_OG43
Q23_CLS_C4K, Q23_ENG_C4K = V110.Q23_CLS_C4K, V110.Q23_ENG_C4K
Q23_CLS_OG32, Q23_ENG_OG32 = V110.Q23_CLS_OG32, V110.Q23_ENG_OG32
AE_SELF_PTR, COL_REC_RED = V110.AE_SELF_PTR, V110.COL_REC_RED
CAMINFO_NVRAM_VA, SHUTTER_BUF_VA = V110.CAMINFO_NVRAM_VA, V110.SHUTTER_BUF_VA
ACRE_TSK, DLY_TSK, CARD_PRESENT_FN = V110.ACRE_TSK, V110.DLY_TSK, V110.CARD_PRESENT_FN
TASK_PTR_ARR, THRD_MAGIC = V110.TASK_PTR_ARR, V110.THRD_MAGIC
MTX_STATE_VA, MTX_TABLE_A_VA, MTX_TABLE_B_VA = V110.MTX_STATE_VA, V110.MTX_TABLE_A_VA, V110.MTX_TABLE_B_VA
NIGHT_ORIG_VA, NIGHT_SAVED_VA = V110.NIGHT_ORIG_VA, V110.NIGHT_SAVED_VA
AE_ENTRY_VA, AE_FLASH1_VA, AE_FLASH2_VA = V110.AE_ENTRY_VA, V110.AE_FLASH1_VA, V110.AE_FLASH2_VA
PRESETS_VA, PRE_CAP_VA, PRE_SCROLL_VA, PRE_SEL_VA = (
    V110.PRESETS_VA, V110.PRE_CAP_VA, V110.PRE_SCROLL_VA, V110.PRE_SEL_VA)
MAX_PRESETS, CFG_BYTES, CFG_VER = V110.MAX_PRESETS, V110.CFG_BYTES, V110.CFG_VER
BG_CTSK_VA, BG_TASK_ID_VA, BG_SAVES_VA, BG_LAST_KEY_VA = (
    V110.BG_CTSK_VA, V110.BG_TASK_ID_VA, V110.BG_SAVES_VA, V110.BG_LAST_KEY_VA)
BG_CFG_GEN_VA, BG_SAVED_GEN_VA, BG_UI_REQ_GEN_VA, BG_UI_SEEN_GEN_VA = (
    V110.BG_CFG_GEN_VA, V110.BG_SAVED_GEN_VA, V110.BG_UI_REQ_GEN_VA, V110.BG_UI_SEEN_GEN_VA)
BG_SESSION_DIRTY_VA = V110.BG_SESSION_DIRTY_VA
BG_STACK_VA, BG_STACK_SIZE = V110.BG_STACK_VA, V110.BG_STACK_SIZE
WORK_LUT_VA, LUT2_TMP_VA, STOCK_BUF_VA = V110.WORK_LUT_VA, V110.LUT2_TMP_VA, V110.STOCK_BUF_VA
S_BG_TID, S_BG_TICKS, S_BG_SAVES = V110.S_BG_TID, V110.S_BG_TICKS, V110.S_BG_SAVES
KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = V110.KEY_SITE, V110.KEY_ORIG, V110.KEY_TARGET, V110.KEY_STATE
FUNNEL_SITE, FUNNEL_ORIG, FUNNEL_CONT, SCREEN_CTX, EGL_WAIT_CLIENT = (
    V110.FUNNEL_SITE, V110.FUNNEL_ORIG, V110.FUNNEL_CONT, V110.SCREEN_CTX, V110.EGL_WAIT_CLIENT)
LIVE_HOOK, LIVE_ORIG, LIVE_STALE = V110.LIVE_HOOK, V110.LIVE_ORIG, V110.LIVE_STALE
STILL_HOOK, STILL_ORIG, STILL_STALE, LUT_ORIG_RT = (
    V110.STILL_HOOK, V110.STILL_ORIG, V110.STILL_STALE, V110.LUT_ORIG_RT)
VIS_SITE, VIS_ORIG, VIS_APPLY, VIS_REAPPLY, LOCK13_ACQ, LOCK13_REL = (
    V110.VIS_SITE, V110.VIS_ORIG, V110.VIS_APPLY, V110.VIS_REAPPLY, V110.LOCK13_ACQ, V110.LOCK13_REL)
REC_LIMIT_SITE, REC_LIMIT_ORIG, REC_LIMIT_PATCH = (
    V110.REC_LIMIT_SITE, V110.REC_LIMIT_ORIG, V110.REC_LIMIT_PATCH)
FS_PARSE, FS_OPEN, FS_READ, FS_WRITE, FS_CLOSE, FS_FLUSH, DCACHE_CLEAN = (
    V110.FS_PARSE, V110.FS_OPEN, V110.FS_READ, V110.FS_WRITE, V110.FS_CLOSE, V110.FS_FLUSH, V110.DCACHE_CLEAN)
LOWBUF, GUARD_VA, STATE_VA = V110.LOWBUF, V110.GUARD_VA, V110.STATE_VA
SSCAN_SITE_LINK, SSCAN_TARGET_LINK = V110.SSCAN_SITE_LINK, V110.SSCAN_TARGET_LINK
SSCAN_SITE, SSCAN_TARGET, SSCAN_ORIG = V110.SSCAN_SITE, V110.SSCAN_TARGET, V110.SSCAN_ORIG
CAP_REC_VA, ID_LUT_VA = V110.CAP_REC_VA, V110.ID_LUT_VA
PAD_FILE_OFF, PAD_LO_VA, PAD_HI_VA = V110.PAD_FILE_OFF, V110.PAD_LO_VA, V110.PAD_HI_VA
FONT_SLOT_BYTES, FONT_VA, FONT_TAG_VA = V110.FONT_SLOT_BYTES, V110.FONT_VA, V110.FONT_TAG_VA
FONT_MAGIC, FONT_TAG_MAGIC, FONT_LOG_MAGIC, FONT_HDR_BYTES = (
    V110.FONT_MAGIC, V110.FONT_TAG_MAGIC, V110.FONT_LOG_MAGIC, V110.FONT_HDR_BYTES)
PATH_FONT, PATH_FONTLOG = V110.PATH_FONT, V110.PATH_FONTLOG
FW4K_SITE_LINK, FW4K_SITE, FW4K_ORIG0, FW4K_ORIG1, FW4K_NOPW = (
    V110.FW4K_SITE_LINK, V110.FW4K_SITE, V110.FW4K_ORIG0, V110.FW4K_ORIG1, V110.FW4K_NOPW)
NEWREC_VA, NEWSUB_VA, NEWREC_CM, NEWSUB_CM = V110.NEWREC_VA, V110.NEWSUB_VA, V110.NEWREC_CM, V110.NEWSUB_CM
REC_4_2997_VA, SUB_4_2997_VA, SUB_B_2398_VA, RATE11_OFFS = (
    V110.REC_4_2997_VA, V110.SUB_4_2997_VA, V110.SUB_B_2398_VA, V110.RATE11_OFFS)
TIMING_ROW6_VA, REC_9_3996_CM = V110.TIMING_ROW6_VA, V110.REC_9_3996_CM
LVM33_MODE_VA, LVM33_FPS_VA, LVM33_FPS100_VA, LVM33_AUX_VA, LVM33_DRV_VA = (
    V110.LVM33_MODE_VA, V110.LVM33_FPS_VA, V110.LVM33_FPS100_VA, V110.LVM33_AUX_VA, V110.LVM33_DRV_VA)
TBL1_ROW1_LVM_VA, TBL21_ROW1_LVM_VA = V110.TBL1_ROW1_LVM_VA, V110.TBL21_ROW1_LVM_VA
M60_ROW_LINK, M60_ROW_VA, M60_TAG_U32, M60_PROFILES = (
    V110.M60_ROW_LINK, V110.M60_ROW_VA, V110.M60_TAG_U32, V110.M60_PROFILES)
FHD30_ROW_LINK, FHD30_ROW_VA, FHD30_TAG_U32, FHD30_PROFILES = (
    V110.FHD30_ROW_LINK, V110.FHD30_ROW_VA, V110.FHD30_TAG_U32, V110.FHD30_PROFILES)
FHD24_ROW_LINK, FHD24_ROW_VA, FHD24_TAG_U32, FHD24_PROFILES = (
    V110.FHD24_ROW_LINK, V110.FHD24_ROW_VA, V110.FHD24_TAG_U32, V110.FHD24_PROFILES)
# Duplicate FHD 30p/25p row (id=0x6e, tag='FHD\0', engN=0x5c, engP=0x5d) for 100% Stage-7 fallback coverage!
FHD30B_ROW_LINK = 0x045EE640
FHD30B_ROW_VA = A.program_link_to_runtime(FHD30B_ROW_LINK)        # 0x8446E640
FHD30B_TAG_U32 = FHD30_TAG_U32                                    # 'FHD\0' = 0x00444846 at +0x34
FHD30B_PROFILES = (
    (21_000_000,  0, 0x5C, 0x5D),                                 # 0: stock FHD 21M 30p/25p alt
    (50_000_000,  0, 0x54, 0x55),                                 # 1: AC 50M IPB
    (100_000_000, 0, 0x52, 0x53),                                 # 2: AI 100M IPB
    (200_000_000, 1, 0x4E, 0x4F),                                 # 3: AH 200M ALL-Intra
)

# ---- v12.0 Verified Luminol-Style Native Rec Quality Menu Unlock Constants ----
NAT_UNLOCK_QIDS = (
    0x0063,  # MP4 FHD 60p/50p  50M IPB   (enc 0x09d 'AA', engN=0x40, engP=0x41)
    0x0050,  # MP4 FHD 60p/50p 100M IPB   (enc 0x09c 'AG', engN=0x3e, engP=0x3f)
    0x0062,  # MP4 FHD 60p/50p 200M ALL-I (enc 0x09a 'AM', engN=0x3c, engP=0x3d)
    0x0065,  # MP4 FHD 30p/25p  50M IPB   (enc 0x0a1 'AC', engN=0x54, engP=0x55)
    0x0053,  # MP4 FHD 30p/25p 100M IPB   (enc 0x0a0 'AI', engN=0x52, engP=0x53)
    0x0064,  # MP4 FHD 30p/25p 200M ALL-I (enc 0x09e 'AH', engN=0x4e, engP=0x4f)
    0x0025,  # MP4 FHD 24p      24M IPB   (enc 0x06f 'C24', fmt=1 stock)
    0x0069,  # MP4 FHD 24p      50M IPB   (enc 0x0a9 'AE', engN/P=0x69)
    0x0056,  # MP4 FHD 24p     100M IPB   (enc 0x0a8 'AK', engN/P=0x68)
    0x0068,  # MP4 FHD 24p     200M ALL-I (enc 0x0a6 'AJ', engN/P=0x66)
)
# Expanded RAM buffers in verified free pad region 0x847C2C00..0x847C3100 (between ID_LUT & NEWREC)
NAT_MENU_VA    = 0x847C2C00                                       # 0x300 B (up to 96 x 8B menu entries)
NAT_WL_NTSC_VA = 0x847C2F00                                       # 0x100 B (up to 128 u16 NTSC whitelist)
NAT_WL_PAL_VA  = 0x847C3000                                       # 0x100 B (up to 128 u16 PAL whitelist)
NAT_MENU_CM    = A.runtime_to_postboot_common(NAT_MENU_VA)        # 0x047C2C00
NAT_WL_NTSC_CM = A.runtime_to_postboot_common(NAT_WL_NTSC_VA)     # 0x047C2F00
NAT_WL_PAL_CM  = A.runtime_to_postboot_common(NAT_WL_PAL_VA)      # 0x047C3000

# Stock firmware targets & verified anchors (all derived via g95_addr!)
NAT_MENU_ORIG_VA   = 0x05EB11B4                                   # stock .data active Rec Quality menu table (28 entries)
NAT_WL_NTSC_ORIG_CM = 0x045A3BD4                                  # stock NTSC whitelist common VA (20 u16s)
NAT_WL_PAL_ORIG_CM  = 0x045A3BFE                                  # stock PAL  whitelist common VA (26 u16s)
NAT_WL_NTSC_ORIG_RT = A.program_common_to_runtime(NAT_WL_NTSC_ORIG_CM)  # 0x845A3BD4
NAT_WL_PAL_ORIG_RT  = A.program_common_to_runtime(NAT_WL_PAL_ORIG_CM)   # 0x845A3BFE

NAT_QV_CMP_CM    = 0x04027D08                                     # cmp r0,#2; beq #0x4027dd4 (w7==2 MP4 gate)
NAT_QV_CMP_VA    = A.program_common_to_runtime(NAT_QV_CMP_CM)     # 0x84027D08
NAT_QV_CMP_ORIG  = 0xD0632802                                     # stock: cmp r0,#2 ; beq +0x63
NAT_QV_CMP_PATCH = 0xBF002802                                     # unlock: cmp r0,#2 ; nop

NAT_WL_NTSC_LIT_VA = A.program_common_to_runtime(0x040281E8)      # literal pool -> 0x045A3BD4
NAT_WL_PAL_LIT_VA  = A.program_common_to_runtime(0x040281EC)      # literal pool -> 0x045A3BFE

# ALL 13 verified references to 0x05EB11B4 (8 code literal pool words + 5 .data table words)
NAT_MENU_CODE_LITS = tuple(
    A.program_common_to_runtime(c) for c in (
        0x041205AC, 0x041209C0, 0x04120E00, 0x04121208,
        0x0425422C, 0x04289270, 0x042ACE8C, 0x042B2E30,
    )
)
NAT_MENU_DATA_PTRS = (
    0x05EB51F8, 0x05EB5310, 0x05EB5410, 0x05EB5490, 0x05EBC780,
)
NAT_MENU_ALL_REFS = NAT_MENU_CODE_LITS + NAT_MENU_DATA_PTRS

# 9 hidden w7=2 encoder rows in 0x0446E460: flip fmt (+4) 3 (LPCM/MOV) <-> 1 (standard MP4+AAC)
NAT_ENC_FMT_VAS = tuple(
    A.program_common_to_runtime(c) + 4 for c in (
        0x0446EF28,  # 0x9a AM (60/50p 200M ALL-I)
        0x0446EF64,  # 0x9c AG (60/50p 100M IPB)
        0x0446EFA0,  # 0x9d AA (60/50p  50M IPB)
        0x0446EFDC,  # 0x9e AH (30/25p 200M ALL-I)
        0x0446F054,  # 0xa0 AI (30/25p 100M IPB)
        0x0446F090,  # 0xa1 AC (30/25p  50M IPB)
        0x0446F1BC,  # 0xa6 AJ (24p    200M ALL-I)
        0x0446F234,  # 0xa8 AK (24p    100M IPB)
        0x0446F270,  # 0xa9 AE (24p     50M IPB)
    )
)

# 9th & 10th hooks: Rec Quality menu visibility hooks (Main menu + Q-Menu MP4 0x20 visibility calls)
NAT_VIS1_CM    = 0x041205E4                                       # bl #0x0413e122 in 0x041203f6 (Main Menu)
NAT_VIS2_CM    = 0x04120D72                                       # bl #0x0413e122 in 0x04120c40 (Q-Menu)
NAT_VIS_TGT_CM = 0x0413E122                                       # set_menu_item_vis(qid, vis, tbl)
NAT_VIS1_SITE  = A.program_common_to_runtime(NAT_VIS1_CM)         # 0x841205E4
NAT_VIS2_SITE  = A.program_common_to_runtime(NAT_VIS2_CM)         # 0x84120D72
NAT_VIS_TARGET = A.program_common_to_runtime(NAT_VIS_TGT_CM)      # 0x8413E122
NAT_VIS1_ORIG  = 0xFD9DF01D                                       # exact LE Thumb-2 bl #0x0413e122 @0x041205E4
NAT_VIS2_ORIG  = 0xF9D6F01D                                       # exact LE Thumb-2 bl #0x0413e122 @0x04120D72

# ---- State Block (STATE_VA = 0x847C0D00, 256 B) ----
STATE_MAGIC = int.from_bytes(b"N120", "little")                   # 'N120' (clean cold reload over v11.1)
CFG_MAGIC, CFG_XOR, STATE_BYTES, PATH_LUTS = V110.CFG_MAGIC, V110.CFG_XOR, V110.STATE_BYTES, V110.PATH_LUTS
S_TRIG, S_HOLD, S_REPLAY, S_REPLAY_KEY, S_PREV_RAW, S_VIS_HITS, S_HOME_ROW = (
    V110.S_TRIG, V110.S_HOLD, V110.S_REPLAY, V110.S_REPLAY_KEY, V110.S_PREV_RAW, V110.S_VIS_HITS, V110.S_HOME_ROW)
S_PRE_RET_B, S_TEST_STEP_B, S_TEST_TAKEN_B, S_EXT_LUTS_B = (
    V110.S_PRE_RET_B, V110.S_TEST_STEP_B, V110.S_TEST_TAKEN_B, V110.S_EXT_LUTS_B)
S_LUT2_FILM_B, S_LUT2_STR_B, S_PICK_TGT_B, S_OVL_GUIDE_B, S_OVL_SAFE_B = (
    V110.S_LUT2_FILM_B, V110.S_LUT2_STR_B, V110.S_PICK_TGT_B, V110.S_OVL_GUIDE_B, V110.S_OVL_SAFE_B)
S_NIGHT_LVL_B, S_AE_MINSS_B, S_AE_ISO_B, S_OVL_REC_B, S_VID_MODE_B = (
    V110.S_NIGHT_LVL_B, V110.S_AE_MINSS_B, V110.S_AE_ISO_B, V110.S_OVL_REC_B, V110.S_VID_MODE_B)
S_FHD_MODE_B, S_SSCAN_IDX_B, S_PEEK_B, S_LUT_TAB_B = (
    V110.S_FHD_MODE_B, V110.S_SSCAN_IDX_B, V110.S_PEEK_B, V110.S_LUT_TAB_B)
S_PK_ORIG_ON, S_PK_ORIG_FILM, S_PK_ORIG_STR, S_PK_ORIG_L2, S_PK_MB_SAVE = (
    V110.S_PK_ORIG_ON, V110.S_PK_ORIG_FILM, V110.S_PK_ORIG_STR, V110.S_PK_ORIG_L2, V110.S_PK_MB_SAVE)
S_FW4K_B, S_FW4K_HITS_B, S_FW4K_LAST_LVM = V111.S_FW4K_B, V111.S_FW4K_HITS_B, V111.S_FW4K_LAST_LVM
KEY_MAILBOX_VA, KEY_MIRROR_VA = V110.KEY_MAILBOX_VA, V110.KEY_MIRROR_VA

# New v12.0 state bytes (all in verified free slots 0xA4..0xA7 and 0xE7..0xEA)
S_SP_RET_PG     = 0xA4                                            # Return page from Page 8 Sub-Picker (2/3/4)
S_SP_RET_RW     = 0xA5                                            # Return row from Page 8 Sub-Picker (0..4)
S_NAT_APPLIED_B = 0xA6                                            # Telemetry: 1 when native menu unlock applied
S_DIAL_HITS_B   = 0xA7                                            # Telemetry: saturating u8 dial navigation count
S_NAT_MENU_B    = 0xE7                                            # 0=stock, 1=unlock 10 MP4 FHD QIDs in native menu
S_SP_ID_B       = 0xE8                                            # Active Sub-Picker ID (0..6) when S_PAGE == 8
S_SP_SEL_B      = 0xE9                                            # Current cursor inside Sub-Picker (0..count-1)
S_SP_SCR_B      = 0xEA                                            # Current scroll top inside Sub-Picker

_STATE_BYTES_V120 = {
    **V111._STATE_BYTES_V111,
    "S_SP_RET_PG": S_SP_RET_PG, "S_SP_RET_RW": S_SP_RET_RW,
    "S_NAT_APPLIED_B": S_NAT_APPLIED_B, "S_DIAL_HITS_B": S_DIAL_HITS_B,
    "S_NAT_MENU_B": S_NAT_MENU_B, "S_SP_ID_B": S_SP_ID_B,
    "S_SP_SEL_B": S_SP_SEL_B, "S_SP_SCR_B": S_SP_SCR_B,
}
assert len(set(_STATE_BYTES_V120.values())) == len(_STATE_BYTES_V120), f"STATE_VA overlap: {_STATE_BYTES_V120}"
assert all(0 <= v < STATE_BYTES for v in _STATE_BYTES_V120.values()), _STATE_BYTES_V120

SSCAN_ENTRIES, SSCAN_COUNT = V110.SSCAN_ENTRIES, V110.SSCAN_COUNT
FONT_BYTES = FONT_NGLYPHS = FONT_CRC32 = FONT_FILE_BYTES = 0

# ---- v12.0 SSOT Section Layout ----
_cur = 0x0020


def _alloc(sz: int) -> tuple[int, int]:
    global _cur
    off = _cur
    _cur += sz
    return off, sz


INST_OFF, INST_MAX             = _alloc(0x0500)                   # 1,280 B (+10 hooks incl. NAT_VIS1/2)
FS_WRITE_OFF, FS_WRITE_MAX     = _alloc(0x0060)                   # 96 B
CFG_READ_OFF, CFG_READ_MAX     = _alloc(0x0070)                   # 112 B
SYNC_OFF, SYNC_MAX             = _alloc(0x01C0)                   # 448 B (+NAT_VIS1/2 + NAT_QV_CMP)
HELPER_OFF, HELPER_MAX         = _alloc(0x0020)                   # 32 B
PATHS_OFF, PATHS_MAX           = _alloc(0x0040)                   # 64 B
TRAMP_OFF, TRAMP_MAX           = _alloc(0x0028)                   # 40 B
SWAP_OFF, SWAP_MAX             = _alloc(0x04E0)                   # 1,248 B
TEXT_OFF, TEXT_MAX             = _alloc(0x0090)                   # 144 B
TOGGLE_OFF, TOGGLE_MAX         = _alloc(0x0070)                   # 112 B
FMT_U32_OFF, FMT_U32_MAX       = _alloc(0x0060)                   # 96 B
DRAW_OFF, DRAW_MAX             = _alloc(0x2100)                   # 8,448 B (+Page 8 Generic Sub-Picker UI!)
BG_TASK_OFF, BG_TASK_MAX       = _alloc(0x0180)                   # 384 B
REDRAW_OFF, REDRAW_MAX         = _alloc(0x00D0)                   # 208 B
ERASE_OFF, ERASE_MAX           = _alloc(0x00E0)                   # 224 B
VID_APPLY_OFF, VID_APPLY_MAX   = _alloc(0x0B80)                   # 2,944 B (9 stages: +FHD30B + Native Menu Unlock!)
TOUCH_HOOK_OFF, TOUCH_HOOK_MAX = _alloc(0x0030)                   # 48 B
SSCAN_HOOK_OFF, SSCAN_HOOK_MAX = _alloc(0x00B0)                   # 176 B
FW4K_HOOK_OFF, FW4K_HOOK_MAX   = _alloc(0x00E0)                   # 224 B (4K 1.12X Rec + Standby LV 1:1 sync!)
NAT_VIS_OFF, NAT_VIS_MAX       = _alloc(0x0080)                   # 128 B (9th/10th shared hook: native menu vis!)
IDGEN_OFF, IDGEN_MAX           = _alloc(0x0070)                   # 112 B
AE_NIGHT_OFF, AE_NIGHT_MAX     = _alloc(0x01B0)                   # 432 B
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = _alloc(0x0018)                   # 24 B
STILL_TRAMP_OFF, STILL_TRAMP_MAX = _alloc(0x0018)                 # 24 B
LUT_STUB_OFF, LUT_STUB_MAX     = _alloc(0x0460)                   # 1,120 B
KEY_STUB_OFF, KEY_STUB_MAX     = _alloc(0x1100)                   # 4,352 B (+Dial nav + Page 8 Sub-Picker!)
VIS_HOOK_OFF, VIS_HOOK_MAX     = _alloc(0x0050)                   # 80 B
VIS_REAP_OFF, VIS_REAP_MAX     = _alloc(0x0040)                   # 64 B
LUT_READ_OFF, LUT_READ_MAX     = _alloc(0x0160)                   # 352 B
WIDTH_OFF, WIDTH_MAX           = _alloc(0x0100)                   # 256 B
DATA_OFF, DATA_MAX             = _alloc(0x2600)                   # 9,728 B (+sp_desc_tab + vm5_help + counters)
FONT_READ_OFF, FONT_READ_MAX   = _alloc(0x0600)                   # 1,536 B
FONT_CODE_MAX = 0x0540
FONT_OFF = FONT_READ_OFF
FONT_MAX = 0x8F80
TABLE_BYTES, FILM_COUNT, SECTION_BYTES = V110.TABLE_BYTES, V110.FILM_COUNT, V110.SECTION_BYTES
FILMS_OFF = V110.FILMS_OFF                                        # 0xEE70
assert _cur <= FILMS_OFF, f"Code+Data overflows FILMS_OFF: {_cur:#x} > {FILMS_OFF:#x}"
RESERVE_OFF = _cur
RESERVE_MAX = FILMS_OFF - RESERVE_OFF
PLUGIN_SIZE = FILMS_OFF + FILM_COUNT * TABLE_BYTES                # 131,024 B

INST_VA        = PLUGIN_LOAD + INST_OFF
FS_WRITE_VA    = PLUGIN_LOAD + FS_WRITE_OFF
CFG_READ_VA    = PLUGIN_LOAD + CFG_READ_OFF
SYNC_VA        = PLUGIN_LOAD + SYNC_OFF
HELPER_VA      = PLUGIN_LOAD + HELPER_OFF
PATH_LOG_VA    = PLUGIN_LOAD + PATHS_OFF
PATH_CFG_VA    = PLUGIN_LOAD + PATHS_OFF + 0x18
PATH_LUTS_VA   = PLUGIN_LOAD + PATHS_OFF + 0x30
TRAMP_VA       = PLUGIN_LOAD + TRAMP_OFF
SWAP_VA        = PLUGIN_LOAD + SWAP_OFF
TEXT_VA        = PLUGIN_LOAD + TEXT_OFF
TOGGLE_VA      = PLUGIN_LOAD + TOGGLE_OFF
FMT_U32_VA     = PLUGIN_LOAD + FMT_U32_OFF
DRAW_VA        = PLUGIN_LOAD + DRAW_OFF
BG_TASK_VA     = PLUGIN_LOAD + BG_TASK_OFF
REDRAW_VA      = PLUGIN_LOAD + REDRAW_OFF
ERASE_VA       = PLUGIN_LOAD + ERASE_OFF
VID_APPLY_VA   = PLUGIN_LOAD + VID_APPLY_OFF
TOUCH_HOOK_VA  = PLUGIN_LOAD + TOUCH_HOOK_OFF
SSCAN_HOOK_VA  = PLUGIN_LOAD + SSCAN_HOOK_OFF
FW4K_HOOK_VA   = PLUGIN_LOAD + FW4K_HOOK_OFF
NAT_VIS_HOOK_VA = PLUGIN_LOAD + NAT_VIS_OFF
IDGEN_VA       = PLUGIN_LOAD + IDGEN_OFF
AE_NIGHT_VA    = PLUGIN_LOAD + AE_NIGHT_OFF
LIVE_TRAMP_VA  = PLUGIN_LOAD + LIVE_TRAMP_OFF
STILL_TRAMP_VA = PLUGIN_LOAD + STILL_TRAMP_OFF
LUT_STUB_VA    = PLUGIN_LOAD + LUT_STUB_OFF
KEY_STUB_VA    = PLUGIN_LOAD + KEY_STUB_OFF
VIS_HOOK_VA    = PLUGIN_LOAD + VIS_HOOK_OFF
VIS_REAP_VA    = PLUGIN_LOAD + VIS_REAP_OFF
LUT_READ_VA    = PLUGIN_LOAD + LUT_READ_OFF
WIDTH_VA       = PLUGIN_LOAD + WIDTH_OFF
DATA_VA        = PLUGIN_LOAD + DATA_OFF
FONT_READ_VA   = PLUGIN_LOAD + FONT_READ_OFF
UNHOOK_OFF_IN_BLOCK = 0x0400
UNHOOK_MAX     = FONT_CODE_MAX - UNHOOK_OFF_IN_BLOCK
FONT_UNHOOK_VA = FONT_READ_VA + UNHOOK_OFF_IN_BLOCK
PATH_FONT_VA   = FONT_READ_VA + 0x0540
PATH_FONTLOG_VA = FONT_READ_VA + 0x0550
FILMS_VA       = PLUGIN_LOAD + FILMS_OFF
VIEW_W, VIEW_H, PANEL_STRIDE, ERASE_BYTES, FTR_TXT_Y = (
    V110.VIEW_W, V110.VIEW_H, V110.PANEL_STRIDE, V110.ERASE_BYTES, V110.FTR_TXT_Y)

# ---- v12.0 Strings (carefully reuses existing glyphs -> strictly <= 254 glyphs, all cards <= 240 px!) ----
V120_STRINGS: dict[str, str] = {
    **V111.V110_STRINGS,
    "about_v": "NOVA V12.0",
    "ht4_0":   "NOVA V12.0",
    # Page 2 (视频性能解锁) — 6 clean rows:
    #   Row 0: 原厂菜单解锁 (toggle)
    #   Row 1: 无限录制时长 (toggle)
    #   Row 2: 4K 24p 模式  (Sub-Picker 0: 5 modes)
    #   Row 3: FHD 码率     (Sub-Picker 6: 4 modes fallback)
    #   Row 4: 同步扫描     (Sub-Picker 1: 24 modes)
    #   Row 5: 保存当前预设 (action)
    "v0": "原厂菜单解锁",
    "v2": "4K 24p 画幅",
    "v3": "FHD 码率",
    # Unified 5-option 4K 24p Mode sub-picker labels (broken 4800/5184 removed!)
    "vm5_0": "原厂 16:9",
    "vm5_1": "无切幅 1.12X",
    "vm5_2": "3:2 3504",
    "vm5_3": "4:3 3328",
    "vm5_4": "C4K 4096",
    # Per-option right-hand help cards for Sub-Picker 0 (4K 24p 画幅, all <= 240 px!)
    "vm5h0_0": "原厂 4K 24p 16:9",
    "vm5h0_1": "1.26X 默认切幅",
    "vm5h0_2": "原厂默认设置",
    "vm5h1_0": "4608X2592 大画幅",
    "vm5h1_1": "待机与录制1:1同步",
    "vm5h1_2": "大画幅最安全档位",
    "vm5h2_0": "全片门 3:2",
    "vm5h2_1": "3504X2336 24p",
    "vm5h2_2": "画幅高适合重切图",
    "vm5h3_0": "全片门 4:3",
    "vm5h3_1": "3328X2496 24p",
    "vm5h3_2": "适合电影大画幅",
    "vm5h4_0": "电影 4K 17:9",
    "vm5h4_1": "4096X2160 24p",
    "vm5h4_2": "电影画幅可回放",
    # Active badge & Sub-Picker footer (<= 676 px, crisp & compact)
    "sp_sel":  "已选",
    "ftr_sp":  "上下/拨轮切换  SET选择  左返回",
    "ftr_sub": "上下/拨轮  SET进入  DISP预览  左返",
    # Updated Page 2 help cards (all <= 240 px!)
    "hh2_0": "原厂菜单解锁FHD",
    "hh2_1": "4K 24p 画幅/无切",
    "hh2_2": "无限录/同步扫描",
    "hv0_0": "原厂画质菜单解锁",
    "hv0_1": "加FHD 24-60p高码",
    "hv0_2": "关机拔卡自动恢复",
    "hv2_0": "原厂/无切幅1.12X",
    "hv2_1": "3:2 / 4:3 / C4K",
    "hv2_2": "按SET进菜单选择",
    "hv3_0": "FHD 60/50/30/25p",
    "hv3_1": "选50/100/200M档",
    "hv3_2": "原厂解锁关闭时用",
}
# Drop unused old v11.0 strings to reclaim glyph slots
for _drop in ("fw_0", "fw_1", "fw_2", "fw_3", "vm_0", "vm_1", "vm_2", "vm_3"):
    V120_STRINGS.pop(_drop, None)


def build_v120_strings_and_font() -> tuple[bytes, bytes, bytes, dict[str, int], int, dict[str, int], dict[str, str]]:
    """Build v12.0 strings, pointer tables (incl. sp_desc_tab, vm5_ptrs, vm5_help_ptrs, cnt4/7/8), and 24px AA font."""
    str_src = inspect.getsource(V81.build_v81_strings_and_font)
    end_anchor = '    for i, (l0, l1, l2) in enumerate(film24_help):'
    assert end_anchor in str_src
    inject = (
        '    raw_strings.update(V120_STRINGS)\n'
        '    for _si, (_slbl, _) in enumerate(SSCAN_ENTRIES):\n'
        '        raw_strings[f"ss_{_si}"] = _slbl\n'
        '    for _n in (4, 7, 8):\n'
        '        for _k in range(_n):\n'
        '            raw_strings[f"c{_n}_{_k}"] = f"{_k + 1} / {_n}"\n'
        '    film24_help[23] = ("高反差冷青负冲", "冷调复古风格感", "适合风光与街拍")\n'
        '    for i, (l0, l1, l2) in enumerate(film24_help):'
    )
    str_src = str_src.replace(end_anchor, inject, 1)

    ptr_anchor = '    add_ptrs("rate_ptrs", [f"r{i}" for i in range(4)])'
    assert ptr_anchor in str_src
    str_src = str_src.replace(
        ptr_anchor,
        ptr_anchor
        + '\n    add_ptrs("vm5_ptrs", [f"vm5_{i}" for i in range(5)])'
        + '\n    add_ptrs("vm5_help_ptrs", [f"vm5h{i}_{j}" for i in range(5) for j in range(3)])'
        + '\n    add_ptrs("sscan_ptrs", [f"ss_{i}" for i in range(SSCAN_COUNT)])'
        + '\n    add_ptrs("cnt4_ptrs", [f"c4_{i}" for i in range(4)])'
        + '\n    add_ptrs("cnt7_ptrs", [f"c7_{i}" for i in range(7)])'
        + '\n    add_ptrs("cnt8_ptrs", [f"c8_{i}" for i in range(8)])'
        + '\n    add_ptrs("sp_help_ptrs", ['
        + '"hv2_0","hv2_1","hv2_2", "hv4_0","hv4_1","hv4_2", "ho0_0","ho0_1","ho0_2", '
        + '"ho3_0","ho3_1","ho3_2", "he1_0","he1_1","he1_2", "he2_0","he2_1","he2_2", '
        + '"hv3_0","hv3_1","hv3_2"])',
        1,
    )

    ret_anchor = '    assert len(buf) <= DATA_MAX, (len(buf), DATA_MAX)'
    assert ret_anchor in str_src
    # Append binary tables at end of DATA:
    #   - sscan_ns_tab (24 x u32)
    #   - sp_desc_tab (7 x 24B): {title_ptr, labels_ptrs, cnt_ptrs, count, state_off, flags}
    #     flags: bit0=VID_APPLY, bit1=AE_NIGHT, bit2=BUMP_CFG
    str_src = str_src.replace(
        ret_anchor,
        '    sym["sscan_ns_tab"] = DATA_VA + len(buf)\n'
        '    for _, _ns in SSCAN_ENTRIES:\n'
        '        buf.extend(struct.pack("<I", _ns))\n'
        '    sym["sp_desc_tab"] = DATA_VA + len(buf)\n'
        '    _sp_rows = [\n'
        '        (sym["v2"], sym["vm5_ptrs"],   sym["cnt5_ptrs"],  5,           0xFF,          1),\n'
        '        (sym["v4"], sym["sscan_ptrs"], sym["cnt24_ptrs"], SSCAN_COUNT, S_SSCAN_IDX_B, 0),\n'
        '        (sym["o0"], sym["guide_ptrs"], sym["cnt4_ptrs"],  4,           S_OVL_GUIDE_B, 4),\n'
        '        (sym["o3"], sym["night_ptrs"], sym["cnt6_ptrs"],  6,           S_NIGHT_LVL_B, 6),\n'
        '        (sym["e1"], sym["minss_ptrs"], sym["cnt8_ptrs"],  8,           S_AE_MINSS_B,  6),\n'
        '        (sym["e2"], sym["iso_ptrs"],   sym["cnt7_ptrs"],  7,           S_AE_ISO_B,    6),\n'
        '        (sym["v3"], sym["rate_ptrs"],  sym["cnt4_ptrs"],  4,           S_FHD_MODE_B,  1),\n'
        '    ]\n'
        '    for _t, _lp, _cp, _cnt, _off, _flg in _sp_rows:\n'
        '        buf.extend(struct.pack("<IIIIII", _t, _lp, _cp, _cnt, _off, _flg))\n'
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


def build_fw4k_hook_v120() -> bytes:
    """8th hook at FW4K_SITE (0x041B51EA -> rt 0x840351EA: movw r2,#0x1020; movw r1,#0x912).
    v12.0: Widens to hardware-proven 1.125X (4608x2592, 286.4 Mpx/s) for BOTH:
      - Recording / CV-LV: `[orig_r0 + 0x24] == 33` (Mode-4 24p LVM), AND
      - Standby 4K 24p Live View: `[orig_r0 + 0x24] == 0` AND `[CAP_REC_VA+0x156] == 5` (4K MP4)
        AND `[CAP_REC_VA+0x155] == 1` (24p)!
    Keeps 4K 30p, FHD, and Photo 100% stock 4128x2322. Drops silicon-exceeding 4800/5184 tiers.
    Preserves r0, r4..r11 and restores exact APSR via `cmp r5, #6`."""
    src = [
        "movw r2, #0x1020",
        "movw r1, #0x0912",
        "ldr r12, [sp, #0x2c]",                                   # orig r0 saved by 0x041B5002 prologue
        "cmp r12, #0", "beq fw_ret",
        "ldr.w r12, [r12, #0x24]",                                # exact LVM ID
        *S.mm("r3", STATE_VA),
        "push {r0, r1}",
        "ldr r0, [r3, #%d]" % V2.S_MAGIC,
        *S.mm("r1", STATE_MAGIC),
        "cmp r0, r1",
        "pop {r0, r1}",
        "bne fw_ret",
        "strb r12, [r3, #%d]" % S_FW4K_LAST_LVM,                  # telemetry
        "ldrb r3, [r3, #%d]" % S_VID_MODE_B,
        "cmp r3, #0", "bne fw_ret",                               # mutually exclusive with 3:2 / 4:3 / C4K
        *S.mm("r3", STATE_VA),
        "ldrb r3, [r3, #%d]" % S_FW4K_B,
        "cmp r3, #1", "bne fw_ret",                               # ONLY 1.12X (4608x2592)!
        "cmp r12, #33", "beq fw_go",                              # Recording / CV-LV Mode-4 LVM 33
        "cmp r12, #0", "bne fw_ret",                              # Standby 60p LV check
        "push {r0}",
        *S.mm("r3", CAP_REC_VA),
        "ldrb.w r0, [r3, #0x156]", "cmp r0, #5", "bne fw_pop_ret",   # 5 = 4K MP4
        "ldrb.w r0, [r3, #0x155]", "cmp r0, #1", "bne fw_pop_ret",   # 1 = 24p (NOT 0 = 30p!)
        "pop {r0}",
        "fw_go:",
        "push {r0}",
        *S.mm("r3", STATE_VA),
        "ldrb r0, [r3, #%d]" % S_FW4K_HITS_B,
        "cmp r0, #255", "bhs fw_nocnt",
        "adds r0, #1",
        "strb r0, [r3, #%d]" % S_FW4K_HITS_B,
        "fw_nocnt:",
        "pop {r0}",
        "movw r2, #0x1200",                                       # 4608 px (exact Venus 9 clean limit)
        "movw r1, #0x0a20",                                       # 2592 px (16:9, 286.4 Mpx/s)
        "b fw_ret",
        "fw_pop_ret:",
        "pop {r0}",
        "fw_ret:",
        "cmp r5, #6",                                             # exact APSR restore for 0x041B51F2: beq
        "bx lr",
    ]
    return S.assemble(src, FW4K_HOOK_VA, "fw4k_hook_v120")


def build_nat_vis_hook_v120() -> bytes:
    """9th/10th shared hook at NAT_VIS1_SITE (0x841205E4) & NAT_VIS2_SITE (0x84120D72).
    Replaces `bl #0x0413e122` on MP4 0x20 (FHD 60p) visibility call:
      1. Calls original `0x0413E122(r0, r1, r2)` first (preserves stock 0x20 visibility).
      2. If STATE_MAGIC == 'N120' and S_NAT_MENU_B == 1 and S_NAT_APPLIED_B == 1:
         extracts `hi = r0 & 0x8000` (4K-crop/Ex-Tele bit), then loops over all 10 NAT_UNLOCK_QIDS
         calling `0x0413E122(qid | hi, 4, r2)` to mark them visible directly in Panasonic's menu & Q-Menu!
    Preserves r4-r11 and lr cleanly."""
    src = [
        "push {r4-r7, lr}",
        "mov r4, r0",                                             # save r0 (has 0x8000 flag bit!)
        "mov r6, r1",                                             # save r1 (must be 4 = VISIBLE!)
        "mov r5, r2",                                             # save r2 (menu table ptr)
        f"bl #{NAT_VIS_TARGET:#x}",                               # stock call for 0x20
        "cmp r6, #4", "bne nv_done",                              # ONLY unhide when caller is showing (r1==4)!
        *S.mm("r3", STATE_VA),
        "ldr r0, [r3, #%d]" % V2.S_MAGIC,
        *S.mm("r1", STATE_MAGIC),
        "cmp r0, r1", "bne nv_done",
        "ldrb r0, [r3, #%d]" % S_NAT_MENU_B,
        "cmp r0, #1", "bne nv_done",
        "ldrb r0, [r3, #%d]" % S_NAT_APPLIED_B,
        "cmp r0, #1", "bne nv_done",
        "and r4, r4, #0x8000",                                    # hi_bit = 0 or 0x8000
        "adr r6, nv_qids",
        "movs r7, #%d" % len(NAT_UNLOCK_QIDS),
        "nv_lp:",
        "ldrh r0, [r6], #2",
        "orr r0, r0, r4",
        "movs r1, #4",                                            # 4 = VISIBLE in Panasonic Rec Quality menu
        "mov r2, r5",
        f"bl #{NAT_VIS_TARGET:#x}",
        "subs r7, #1", "bne nv_lp",
        "nv_done:",
        "pop {r4-r7, pc}",
        ".balign 4",
        "nv_qids:",
        ".hword " + ", ".join(hex(q) for q in NAT_UNLOCK_QIDS),
    ]
    return S.fix_external_bls(
        S.assemble(src, NAT_VIS_HOOK_VA, "nat_vis_hook_v120"),
        NAT_VIS_HOOK_VA,
        [NAT_VIS_TARGET, NAT_VIS_TARGET],
    )


def build_vid_apply_v120() -> bytes:
    """v12.0 Complete 9-Stage Fail-Closed Video Apply:
      Stages 1-6: identical to v11.0 (29:59 limit, Q23, CAP_ASP, CAP_WIN, ENC_RES, C4K playback).
      Stage 7: Full-FPS FHD Compat Bitrate (M60 + FHD30 + FHD30B + FHD24).
      Stage 8: Mode-4 4K 1.12X Uncropped Readout (identical to v11.0).
      Stage 9: Luminol-Style Native Rec Quality Menu Unlock (`S_NAT_MENU_B`):
        - Anchor-verifies QV_CMP + 2 WL literals + all 13 0x05EB11B4 refs + 9 enc fmt words BEFORE writing.
        - ON: builds expanded NAT_MENU_VA (48 entries) & NAT_WL_NTSC_VA / NAT_WL_PAL_VA, flips 9 enc rows
          fmt 3->1 (MP4+AAC), patches QV_CMP -> NOP, redirects 2 WL + 13 menu ptrs, SMP cache sync!
        - OFF: atomically restores all 13 menu ptrs -> 0x05EB11B4, 2 WL -> stock, QV_CMP -> stock,
          9 enc rows fmt 1->3, SMP cache sync!
    """
    # Take v11.0's proven stages 1..8 and cleanly add FHD30B + Stage 9!
    src_text = inspect.getsource(V110.build_vid_apply_v110)

    # 1. Insert FHD30B row right after FHD30 in Stage 7
    old_s7 = '*_emit_fhd_row("fhd30", FHD30_ROW_VA, FHD30_TAG_U32, FHD30_PROFILES, "fhd24_stage"),'
    new_s7 = (
        '*_emit_fhd_row("fhd30",  FHD30_ROW_VA,  FHD30_TAG_U32, FHD30_PROFILES,  "fhd30b_stage"),\n'
        '        "fhd30b_stage:",\n'
        '        *_emit_fhd_row("fhd30b", FHD30B_ROW_VA, FHD30B_TAG_U32, FHD30B_PROFILES, "fhd24_stage"),'
    )
    assert old_s7 in src_text, "Missing fhd30 anchor in V110 vid_apply"
    src_text = src_text.replace(old_s7, new_s7, 1)

    # 2. Route end of Stage 8 (fw_fl_lvm / b vid_done inside Stage 8) to Stage 9 (`nat_stage`),
    #    keeping the recording guard (`cmp r0, #0; bne vid_done`) jumping straight to `vid_done`!
    old_fw_end = (
        '        "cmp r0, #33", "bne vid_done",                            # Fail-closed!\n'
    )
    assert old_fw_end in src_text
    src_text = src_text.replace(old_fw_end, '        "cmp r0, #33", "bne nat_stage",\n', 1)

    for _old_jmp in (
        '        "cmp r0, #37", "beq vid_done",                            # Already stock -> zero-write skip!',
        '        "cmp r0, #33", "beq vid_done",                            # Already Mode-4 LVM 33 -> zero-write skip!',
        '        "cmp r0, #4", "bne vid_done",',
        '        "b vid_done",',
    ):
        assert _old_jmp in src_text, f"Missing Stage 8 anchor: {_old_jmp}"
        src_text = src_text.replace(_old_jmp, _old_jmp.replace("vid_done", "nat_stage"))

    # Insert Stage 9 right before `vid_done:`
    old_done = '        "vid_done:",\n        "pop {r3-r7, pc}",'
    assert old_done in src_text
    stage9_src = '''        # ---- 9. Luminol-Style Native Rec Quality Menu Unlock (S_NAT_MENU_B) ----
        "nat_stage:",
        # Fail-closed anchor check: QV_CMP + 2 WL literals + all 13 menu table refs!
        *S.mm("r4", NAT_QV_CMP_VA), "ldr r0, [r4]",
        *S.mm("r1", NAT_QV_CMP_ORIG), "cmp r0, r1", "beq nat_a1",
        *S.mm("r2", NAT_QV_CMP_PATCH), "cmp r0, r2", "bne nat_abort",
        "nat_a1:",
        *S.mm("r4", NAT_WL_NTSC_LIT_VA), "ldr r0, [r4]",
        *S.mm("r1", NAT_WL_NTSC_ORIG_CM), "cmp r0, r1", "beq nat_a2",
        *S.mm("r2", NAT_WL_NTSC_CM), "cmp r0, r2", "bne nat_abort",
        "nat_a2:",
        *S.mm("r4", NAT_WL_PAL_LIT_VA), "ldr r0, [r4]",
        *S.mm("r1", NAT_WL_PAL_ORIG_CM), "cmp r0, r1", "beq nat_a3",
        *S.mm("r2", NAT_WL_PAL_CM), "cmp r0, r2", "bne nat_abort",
        "nat_a3:",
        "adr r7, nat_refs_tbl", "movs r3, #%d" % len(NAT_MENU_ALL_REFS),
        *S.mm("r1", NAT_MENU_ORIG_VA), *S.mm("r2", NAT_MENU_CM),
        "nat_al:",
        "ldr r4, [r7], #4", "ldr r0, [r4]",
        "cmp r0, r1", "beq nat_an",
        "cmp r0, r2", "bne nat_abort",
        "nat_an:", "subs r3, #1", "bne nat_al",
        # Check encoder fmt anchors (all 9 must be 3 or 1)
        "adr r7, nat_enc_tbl", "movs r3, #%d" % len(NAT_ENC_FMT_VAS),
        "nat_el:",
        "ldr r4, [r7], #4", "ldr r0, [r4]",
        "cmp r0, #3", "beq nat_en",
        "cmp r0, #1", "bne nat_abort",
        "nat_en:", "subs r3, #1", "bne nat_el",

        # Branch on S_NAT_MENU_B
        "ldrb r3, [r5, #%d]" % S_NAT_MENU_B,
        "cmp r3, #0", "bne nat_want_on",

        # ---- Restore stock (zero-write skip if QV_CMP already stock AND S_NAT_APPLIED_B == 0) ----
        *S.mm("r4", NAT_QV_CMP_VA), "ldr r0, [r4]",
        *S.mm("r1", NAT_QV_CMP_ORIG), "cmp r0, r1", "bne nat_do_off",
        "ldrb r0, [r5, #%d]" % S_NAT_APPLIED_B, "cmp r0, #0", "beq vid_done",
        "nat_do_off:",
        # 1. Restore all 13 menu ptrs -> NAT_MENU_ORIG_VA (0x05EB11B4)
        "adr r7, nat_refs_tbl", "movs r3, #%d" % len(NAT_MENU_ALL_REFS),
        *S.mm("r1", NAT_MENU_ORIG_VA),
        "nat_r0:", "ldr r4, [r7], #4", "str r1, [r4]",
        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",
        *S.mm("r1", NAT_MENU_ORIG_VA),
        "subs r3, #1", "bne nat_r0",
        # 2. Restore NTSC/PAL WL literals + QV_CMP
        *S.mm("r4", NAT_WL_NTSC_LIT_VA), *S.mm("r1", NAT_WL_NTSC_ORIG_CM), "str r1, [r4]",
        *S.mm("r1", NAT_WL_PAL_ORIG_CM), "str r1, [r4, #4]",
        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",
        *S.mm("r4", NAT_QV_CMP_VA), *S.mm("r1", NAT_QV_CMP_ORIG), "str r1, [r4]",
        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",
        # 3. Restore 9 encoder rows fmt -> 3
        "adr r7, nat_enc_tbl", "movs r3, #%d" % len(NAT_ENC_FMT_VAS),
        "nat_re:", "ldr r4, [r7], #4", "movs r1, #3", "str r1, [r4]",
        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",
        "subs r3, #1", "bne nat_re",
        *S.mm("r12", HELPER_VA), "blx r12",
        "movs r0, #0", "strb r0, [r5, #%d]" % S_NAT_APPLIED_B,
        "b vid_done",

        # ---- Enable Native Rec Quality Menu Unlock ----
        "nat_want_on:",
        "ldrb r0, [r5, #%d]" % S_NAT_APPLIED_B, "cmp r0, #1", "beq vid_done",
        # Step A: Copy stock menu table (0x05EB11B4 until 0xFFFF) into NAT_MENU_VA + append 20 unlocked entries
        *S.mm("r0", NAT_MENU_ORIG_VA), *S.mm("r1", NAT_MENU_VA), "movw r2, #0xffff",
        "nat_cm:", "ldrh r3, [r0]", "cmp r3, r2", "beq nat_cm_ap",
        "ldr r3, [r0], #4", "str r3, [r1], #4",
        "ldr r3, [r0], #4", "str r3, [r1], #4",
        "b nat_cm",
        "nat_cm_ap:",
        "adr r7, nat_qids_tbl", "movs r3, #%d" % len(NAT_UNLOCK_QIDS),
        "movw r2, #0x0101", "movs r4, #0",
        "nat_am:",
        "ldrh r0, [r7], #2",
        "strh r0, [r1]", "strh r2, [r1, #2]", "str r4, [r1, #4]", "adds r1, #8",
        "orr r0, r0, #0x8000",
        "strh r0, [r1]", "strh r2, [r1, #2]", "str r4, [r1, #4]", "adds r1, #8",
        "subs r3, #1", "bne nat_am",
        "movw r2, #0xffff", "strh r2, [r1]", "strh r4, [r1, #2]", "str r4, [r1, #4]",

        # Step B: Copy stock NTSC whitelist (0x845A3BD4) -> NAT_WL_NTSC_VA + append 20 u16s
        *S.mm("r0", NAT_WL_NTSC_ORIG_RT), *S.mm("r1", NAT_WL_NTSC_VA), "movw r2, #0xffff",
        "nat_wn:", "ldrh r3, [r0], #2", "cmp r3, r2", "beq nat_wn_ap",
        "strh r3, [r1], #2", "b nat_wn",
        "nat_wn_ap:",
        "adr r7, nat_qids_tbl", "movs r3, #%d" % len(NAT_UNLOCK_QIDS),
        "nat_anl:", "ldrh r0, [r7], #2", "strh r0, [r1], #2",
        "orr r0, r0, #0x8000", "strh r0, [r1], #2", "subs r3, #1", "bne nat_anl",
        "strh r2, [r1]",

        # Step C: Copy stock PAL whitelist (0x845A3BFE) -> NAT_WL_PAL_VA + append 20 u16s
        *S.mm("r0", NAT_WL_PAL_ORIG_RT), *S.mm("r1", NAT_WL_PAL_VA), "movw r2, #0xffff",
        "nat_wp:", "ldrh r3, [r0], #2", "cmp r3, r2", "beq nat_wp_ap",
        "strh r3, [r1], #2", "b nat_wp",
        "nat_wp_ap:",
        "adr r7, nat_qids_tbl", "movs r3, #%d" % len(NAT_UNLOCK_QIDS),
        "nat_apl:", "ldrh r0, [r7], #2", "strh r0, [r1], #2",
        "orr r0, r0, #0x8000", "strh r0, [r1], #2", "subs r3, #1", "bne nat_apl",
        "strh r2, [r1]",

        # Clean D-cache for all 3 new RAM tables BEFORE publishing any pointer!
        *S.mm("r0", NAT_MENU_VA), *S.mm("r1", 0x500), "blx r6",

        # Step D: Flip 9 encoder rows fmt 3 -> 1 (MP4+AAC safe audio)
        "adr r7, nat_enc_tbl", "movs r3, #%d" % len(NAT_ENC_FMT_VAS),
        "nat_we:", "ldr r4, [r7], #4", "movs r1, #1", "str r1, [r4]",
        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",
        "subs r3, #1", "bne nat_we",

        # Step E: Patch QV_CMP -> NOP, NTSC/PAL WL literals -> NAT_WL_*_CM, all 13 menu ptrs -> NAT_MENU_CM
        *S.mm("r4", NAT_QV_CMP_VA), *S.mm("r1", NAT_QV_CMP_PATCH), "str r1, [r4]",
        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",
        *S.mm("r4", NAT_WL_NTSC_LIT_VA), *S.mm("r1", NAT_WL_NTSC_CM), "str r1, [r4]",
        *S.mm("r1", NAT_WL_PAL_CM), "str r1, [r4, #4]",
        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",
        "adr r7, nat_refs_tbl", "movs r3, #%d" % len(NAT_MENU_ALL_REFS),
        "nat_w0:", "ldr r4, [r7], #4", *S.mm("r1", NAT_MENU_CM), "str r1, [r4]",
        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",
        "subs r3, #1", "bne nat_w0",
        *S.mm("r12", HELPER_VA), "blx r12",
        "movs r0, #1", "strb r0, [r5, #%d]" % S_NAT_APPLIED_B,
        "b vid_done",

        "nat_abort:",
        "movs r0, #0", "strb r0, [r5, #%d]" % S_NAT_APPLIED_B,
        "vid_done:",
        "pop {r3-r7, pc}",'''
    src_text = src_text.replace(old_done, stage9_src, 1)

    old_tbl = '        "rate11_tbl:",\n        ".hword " + ", ".join(hex(x) for x in RATE11_OFFS),'
    new_tbl = (
        '        "rate11_tbl:",\n'
        '        ".hword " + ", ".join(hex(x) for x in RATE11_OFFS),\n'
        '        ".balign 4",\n'
        '        "nat_qids_tbl:",\n'
        '        ".hword " + ", ".join(hex(q) for q in NAT_UNLOCK_QIDS),\n'
        '        ".balign 4",\n'
        '        "nat_refs_tbl:",\n'
        '        ".word " + ", ".join(hex(a) for a in NAT_MENU_ALL_REFS),\n'
        '        "nat_enc_tbl:",\n'
        '        ".word " + ", ".join(hex(a) for a in NAT_ENC_FMT_VAS),'
    )
    assert old_tbl in src_text
    src_text = src_text.replace(old_tbl, new_tbl, 1)

    ns = dict(globals())
    ns["_emit_fhd_row"] = V110._emit_fhd_row
    exec(src_text, ns)
    return ns["build_vid_apply_v110"]()


def build_sync_v120() -> bytes:
    """SMP cache sync: v11.0 + NAT_VIS1/2 + NAT_QV_CMP + NAT_WL literals."""
    src_text = inspect.getsource(V40.build_sync_v40)
    old = "(KEY_SITE & ~0x3F, 0x80)"
    new = (
        "(KEY_SITE & ~0x3F, 0x100), (SSCAN_SITE & ~0x3F, 0x80), "
        "(FW4K_SITE & ~0x3F, 0x80), (NAT_VIS1_SITE & ~0x3F, 0x80), "
        "(NAT_VIS2_SITE & ~0x3F, 0x80), (NAT_QV_CMP_VA & ~0x3F, 0x80), "
        "(ID_LUT_VA, 0xC00)"
    )
    assert old in src_text
    src_text = src_text.replace(old, new, 1)
    ns = dict(globals())
    ns["UI_HOOK"], ns["EVENT_HOOK"] = V40.UI_HOOK, V40.EVENT_HOOK
    exec(src_text, ns)
    return ns["build_sync_v40"]()


def build_font_unhook_v120() -> bytes:
    """Fail-closed font failure teardown: restore ALL 10 hook sites (incl. NAT_VIS1/2) + SMP sync."""
    src = ["push {r4-r6, lr}"]
    for site, orig in (
        (KEY_SITE, KEY_ORIG), (FUNNEL_SITE, FUNNEL_ORIG), (LIVE_HOOK, LIVE_ORIG),
        (STILL_HOOK, STILL_ORIG), (VIS_SITE, VIS_ORIG), (TOUCH_SITE, TOUCH_ORIG),
        (SSCAN_SITE, SSCAN_ORIG), (FW4K_SITE, FW4K_ORIG0), (FW4K_SITE + 4, FW4K_ORIG1),
        (NAT_VIS1_SITE, NAT_VIS1_ORIG), (NAT_VIS2_SITE, NAT_VIS2_ORIG),
    ):
        src += [*S.mm("r4", site), *S.mm("r1", orig), "str r1, [r4]"]
    src += [*S.mm("r12", SYNC_VA | 1), "blx r12", "pop {r4-r6, pc}"]
    code = S.assemble(src, FONT_UNHOOK_VA, "font_unhook_v120")
    assert len(code) <= UNHOOK_MAX, (len(code), UNHOOK_MAX)
    return code


def build_font_read_v120() -> bytes:
    src_text = inspect.getsource(R12.build_font_read_v110)
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_font_read_v110"]()


def build_font_block_v120() -> bytes:
    return build_font_read_v120().ljust(UNHOOK_OFF_IN_BLOCK, b"\x00") + build_font_unhook_v120()


def build_lut_pack_read_v120(sym: dict[str, int]) -> bytes:
    src_text = inspect.getsource(R12.build_lut_pack_read_v110)
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_lut_pack_read_v110"](sym)


def build_idgen_v120(sym: dict[str, int]) -> bytes:
    src_text = inspect.getsource(R12.build_idgen_v100)
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_idgen_v100"](sym)


def build_sscan_hook_v120(sym: dict[str, int]) -> bytes:
    src_text = inspect.getsource(R12.build_sscan_hook_v100)
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_sscan_hook_v100"](sym)


def build_bg_task_v120() -> bytes:
    src_text = inspect.getsource(R12.build_bg_task_v100)
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_bg_task_v100"]()


def build_installer_v120(
    new_key: int, new_fb: int, new_live: int, new_still: int,
    new_vis: int, new_touch: int, new_sscan: int, new_fw4k: int,
    new_nat1: int, new_nat2: int,
) -> bytes:
    """v12.0 Installer: v11.0 8 hooks + 9th/10th hooks NAT_VIS1_SITE & NAT_VIS2_SITE."""
    src_text = inspect.getsource(V82.build_installer_v82)
    old_sig = "def build_installer_v82(new_key: int, new_fb: int, new_live: int, new_still: int, new_vis: int) -> bytes:"
    new_sig = (
        "def build_installer_v82(new_key: int, new_fb: int, new_live: int, "
        "new_still: int, new_vis: int, new_touch: int, new_sscan: int, new_fw4k: int, "
        "new_nat1: int, new_nat2: int) -> bytes:"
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
        '        "h8:",\n'
        '        *S.mm("r4", NAT_VIS1_SITE), "ldr r8, [r4]",\n'
        '        *S.mm("r1", NAT_VIS1_ORIG), "cmp r8, r1", "bne h9", *S.mm("r1", new_nat1), "str r1, [r4]",\n'
        '        "h9:",\n'
        '        *S.mm("r4", NAT_VIS2_SITE), "ldr r8, [r4]",\n'
        '        *S.mm("r1", NAT_VIS2_ORIG), "cmp r8, r1", "bne h10", *S.mm("r1", new_nat2), "str r1, [r4]",\n'
        '        "h10:",'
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
    src_text = (
        src_text
        .replace(old_sig, new_sig, 1)
        .replace(old_warm, new_warm, 1)
        .replace(old_h5, new_h5, 1)
        .replace(old_cold, new_cold, 1)
        .replace(old_ret, new_ret, 1)
        .replace(old_bls, new_bls, 1)
    )
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_installer_v82"](
        new_key, new_fb, new_live, new_still, new_vis, new_touch, new_sscan, new_fw4k, new_nat1, new_nat2
    )


def build_key_stub_v120(sym: dict[str, int]) -> bytes:
    """v12.0 Key Handler:
      1. Dial & Control Wheel Navigation: reads KEY_STATE+0x10 Bank-1 dial bits (0x55 -> DOWN, 0xAA -> UP)
         whenever no physical button pressed; `do_mt:` still zeroes all dial bits & deltas (0% leak!).
      2. Page 2 (Video): Row 0 Native Menu Unlock toggle (`S_NAT_MENU_B`), Row 1 Unlimited toggle,
         Row 2 -> Sub-Picker 0 (4K 24p 模式, 5 opts), Row 3 -> Sub-Picker 6 (FHD 码率, 4 opts),
         Row 4 -> Sub-Picker 1 (同步扫描, 24 opts), Row 5 -> Save Preset.
      3. Page 3 (Overlays): Row 0 -> Sub-Picker 2 (构图参考线), Row 3 -> Sub-Picker 3 (夜间红屏).
      4. Page 4 (Exposure): Row 1 -> Sub-Picker 4 (最低快门), Row 2 -> Sub-Picker 5 (自动 ISO).
      5. Page 8 (Generic Sub-Picker): UP/DOWN/Dial scrolls smoothly across 6 visible rows; SET/RIGHT commits
         & runs VID_APPLY / AE_NIGHT / bump_cfg_gen per sp_desc_tab flags & returns; LEFT cancels & returns.
      6. Reset clears S_NAT_MENU_B, S_FW4K_B, S_VID_MODE_B, S_FHD_MODE_B, S_SSCAN_IDX_B, S_PEEK_B.
    """
    src_text = inspect.getsource(R12.build_key_stub_v100)

    # 1. Dial / Control Wheel synthesis at io_run: (BEFORE `tst r5, #0x5f; beq do_mt`)
    old_io_chk = '\'        "tst r5, #0x5f", "beq do_mt",\\n\''
    new_io_chk = (
        '\'        "tst r5, #0x5f", "bne io_has_key",\\n\'\n'
        '        \'        "ldr r1, [r4, #0x10]",\\n\'\n'
        '        \'        "tst r1, #0x55", "bne io_dl_dn",\\n\'\n'
        '        \'        "tst r1, #0xaa", "beq do_mt",\\n\'\n'
        '        \'        "movs r5, #0x04", "b io_dl_cnt",\\n\'\n'
        '        \'        "io_dl_dn:", "movs r5, #0x08",\\n\'\n'
        '        \'        "io_dl_cnt:",\\n\'\n'
        '        \'        "ldrb r2, [r3, #%d]" % S_DIAL_HITS_B, "cmp r2, #255", "bhs io_has_key",\\n\'\n'
        '        \'        "adds r2, #1", "strb r2, [r3, #%d]" % S_DIAL_HITS_B,\\n\'\n'
        '        \'        "io_has_key:",\\n\''
    )
    assert src_text.count(old_io_chk) == 1, "Missing io_run key check anchor"
    src_text = src_text.replace(old_io_chk, new_io_chk, 1)

    # 2. Dispatch Page 8 (Generic Sub-Picker) in io_disp_pg!
    old_disp = '\'        "io_disp_pg:",\''
    new_disp = (
        '\'        "io_disp_pg:",\\n\'\n'
        '        \'        "ldr r2, [r3, #%d]" % V2.S_PAGE, "cmp r2, #8", "beq k_sp",\''
    )
    assert src_text.count(old_disp) == 1, "Missing io_disp_pg anchor"
    src_text = src_text.replace(old_disp, new_disp, 1)

    # 3. Replace k_vid handlers: Row 0 = S_NAT_MENU_B toggle, Row 2/3/4 -> Sub-Pickers 0/6/1!
    old_kv_block = (
        '        \'        "kv_fhd:",\\n\'\n'
        '        \'        "ldrb r2, [r3, #%d]" % S_FHD_MODE_B, "adds r2, #1", "cmp r2, #4", "blo kvf_ok", "movs r2, #0",\\n\'\n'
        '        \'        "kvf_ok:", "strb r2, [r3, #%d]" % S_FHD_MODE_B, "b kv_ap",\\n\'\n'
        '        \'        "kv_og:",\\n\'\n'
        '        \'        "ldrb r2, [r3, #%d]" % S_VID_MODE_B, "cmp r2, #1", "beq kv_m0", "movs r2, #1", "b kv_ms",\\n\'\n'
        '        \'        "kv_c4k:",\\n\'\n'
        '        \'        "ldrb r2, [r3, #%d]" % S_VID_MODE_B, "cmp r2, #2", "beq kv_m0", "movs r2, #2", "b kv_ms",\\n\'\n'
        '        \'        "kv_m0:", "movs r2, #0",\\n\'\n'
        '        \'        "kv_ms:", "strb r2, [r3, #%d]" % S_VID_MODE_B,\\n\'\n'
        '        \'        "kv_ap:", f"bl #{VID_APPLY_VA:#x}", "b do_rd",\\n\'\n'
        '        \'        "kv_ss:",\\n\'\n'
        '        \'        "ldrb r2, [r3, #%d]" % S_SSCAN_IDX_B, "adds r2, #1", "cmp r2, #%d" % SSCAN_COUNT, "blo kvs_st", "movs r2, #0",\\n\'\n'
        '        \'        "kvs_st:", "strb r2, [r3, #%d]" % S_SSCAN_IDX_B, "b do_rd",\\n\'\n'
        '        \'        "kv_ss_dec:",\\n\'\n'
        '        \'        "ldrb r2, [r3, #%d]" % S_SSCAN_IDX_B, "subs r2, #1", "bge kvs_st", "movs r2, #%d" % (SSCAN_COUNT - 1), "b kvs_st",\''
    )
    new_kv_block = (
        '        \'        "kv_fhd:",\\n\'\n'
        '        \'        "ldrb r2, [r3, #%d]" % S_NAT_MENU_B, "eor r2, r2, #1", "strb r2, [r3, #%d]" % S_NAT_MENU_B, "b kv_ap",\\n\'\n'
        '        \'        "kv_og:", "movs r0, #0", "b open_sp",\\n\'\n'
        '        \'        "kv_c4k:", "movs r0, #6", "b open_sp",\\n\'\n'
        '        \'        "kv_ss:", "movs r0, #1", "b open_sp",\\n\'\n'
        '        \'        "kv_ap:", f"bl #{VID_APPLY_VA:#x}", "b do_rd",\\n\'\n'
        '        # ---- Generic Sub-Picker Open (r0 = sp_id 0..6) ----\n'
        '        \'        "open_sp:",\\n\'\n'
        '        \'        "strb r0, [r3, #%d]" % S_SP_ID_B,\\n\'\n'
        '        \'        "ldr r1, [r3, #%d]" % V2.S_PAGE, "strb r1, [r3, #%d]" % S_SP_RET_PG,\\n\'\n'
        '        \'        "ldr r1, [r3, #%d]" % V2.S_ROW,  "strb r1, [r3, #%d]" % S_SP_RET_RW,\\n\'\n'
        '        \'        "movs r1, #24", "mul r1, r0, r1", *S.mm("r6", sym["sp_desc_tab"]), "add r6, r6, r1",\\n\'\n'
        '        \'        "ldr r1, [r6, #16]", "cmp r1, #0xff", "beq osp_vm5",\\n\'\n'
        '        \'        "ldrb r2, [r3, r1]", "b osp_sc",\\n\'\n'
        '        \'        "osp_vm5:",\\n\'\n'
        '        \'        "ldrb r1, [r3, #%d]" % S_VID_MODE_B, "ldrb r2, [r3, #%d]" % S_FW4K_B,\\n\'\n'
        '        \'        "cmp r1, #3", "beq osp_v2", "cmp r1, #1", "beq osp_v3", "cmp r1, #2", "beq osp_v4",\\n\'\n'
        '        \'        "cmp r2, #0", "bne osp_v1", "movs r2, #0", "b osp_sc",\\n\'\n'
        '        \'        "osp_v1:", "movs r2, #1", "b osp_sc",\\n\'\n'
        '        \'        "osp_v2:", "movs r2, #2", "b osp_sc",\\n\'\n'
        '        \'        "osp_v3:", "movs r2, #3", "b osp_sc",\\n\'\n'
        '        \'        "osp_v4:", "movs r2, #4",\\n\'\n'
        '        \'        "osp_sc:", "strb r2, [r3, #%d]" % S_SP_SEL_B,\\n\'\n'
        '        \'        "ldr r1, [r6, #12]", "cmp r1, #6", "bls osp_sc0",\\n\'\n'
        '        \'        "subs r0, r2, #2", "bge osp_sc1", "movs r0, #0",\\n\'\n'
        '        \'        "osp_sc1:", "subs r1, #6", "cmp r0, r1", "ble osp_scs", "mov r0, r1", "b osp_scs",\\n\'\n'
        '        \'        "osp_sc0:", "movs r0, #0",\\n\'\n'
        '        \'        "osp_scs:", "strb r0, [r3, #%d]" % S_SP_SCR_B,\\n\'\n'
        '        \'        "movs r0, #8", "str r0, [r3, #%d]" % V2.S_PAGE, "b do_rd",\\n\'\n'
        '        # ---- Page 8 Generic Sub-Picker Key Handler ----\n'
        '        \'        "k_sp:",\\n\'\n'
        '        \'        "tst r5, #0x1", "bne ksp_back",\\n\'\n'
        '        \'        "ldrb r0, [r3, #%d]" % S_SP_ID_B, "movs r1, #24", "mul r1, r0, r1",\\n\'\n'
        '        \'        *S.mm("r6", sym["sp_desc_tab"]), "add r6, r6, r1",\\n\'\n'
        '        \'        "tst r5, #0x12", "bne ksp_ok",\\n\'\n'
        '        \'        "tst r5, #0xc", "beq do_mt",\\n\'\n'
        '        \'        "ldr r1, [r6, #12]", "ldrb r2, [r3, #%d]" % S_SP_SEL_B,\\n\'\n'
        '        \'        "tst r5, #0x4", "beq ksp_dn",\\n\'\n'
        '        \'        "subs r2, #1", "bge ksp_mv", "subs r2, r1, #1", "b ksp_mv",\\n\'\n'
        '        \'        "ksp_dn:", "adds r2, #1", "cmp r2, r1", "blo ksp_mv", "movs r2, #0",\\n\'\n'
        '        \'        "ksp_mv:", "strb r2, [r3, #%d]" % S_SP_SEL_B,\\n\'\n'
        '        \'        "ldrb r0, [r3, #%d]" % S_SP_SCR_B,\\n\'\n'
        '        \'        "cmp r2, r0", "bge ksp_ch", "mov r0, r2", "b ksp_cs",\\n\'\n'
        '        \'        "ksp_ch:", "adds r7, r0, #5", "cmp r2, r7", "ble ksp_cs", "subs r0, r2, #5",\\n\'\n'
        '        \'        "ksp_cs:", "strb r0, [r3, #%d]" % S_SP_SCR_B, "b do_rd",\\n\'\n'
        '        \'        "ksp_ok:",\\n\'\n'
        '        \'        "ldrb r2, [r3, #%d]" % S_SP_SEL_B, "ldr r1, [r6, #16]",\\n\'\n'
        '        \'        "cmp r1, #0xff", "beq ksp_vm5",\\n\'\n'
        '        \'        "strb r2, [r3, r1]", "b ksp_ap",\\n\'\n'
        '        \'        "ksp_vm5:",\\n\'\n'
        '        \'        "movs r0, #0", "movs r1, #0",\\n\'\n'
        '        \'        "cmp r2, #1", "beq kvm_1", "cmp r2, #2", "beq kvm_2",\\n\'\n'
        '        \'        "cmp r2, #3", "beq kvm_3", "cmp r2, #4", "beq kvm_4", "b kvm_s",\\n\'\n'
        '        \'        "kvm_1:", "movs r1, #1", "b kvm_s",\\n\'\n'
        '        \'        "kvm_2:", "movs r0, #3", "b kvm_s",\\n\'\n'
        '        \'        "kvm_3:", "movs r0, #1", "b kvm_s",\\n\'\n'
        '        \'        "kvm_4:", "movs r0, #2",\\n\'\n'
        '        \'        "kvm_s:", "strb r0, [r3, #%d]" % S_VID_MODE_B, "strb r1, [r3, #%d]" % S_FW4K_B,\\n\'\n'
        '        \'        "ksp_ap:",\\n\'\n'
        '        \'        "ldr r7, [r6, #20]",\\n\'\n'
        '        \'        "tst r7, #4", "beq ksp_a1", *bump_cfg_gen(),\\n\'\n'
        '        \'        "ksp_a1:", "tst r7, #1", "beq ksp_a2", f"bl #{VID_APPLY_VA:#x}",\\n\'\n'
        '        \'        "ksp_a2:", "tst r7, #2", "beq ksp_back", f"bl #{AE_NIGHT_VA:#x}",\\n\'\n'
        '        \'        "ksp_back:",\\n\'\n'
        '        \'        "ldrb r0, [r3, #%d]" % S_SP_RET_PG, "str r0, [r3, #%d]" % V2.S_PAGE,\\n\'\n'
        '        \'        "ldrb r0, [r3, #%d]" % S_SP_RET_RW, "str r0, [r3, #%d]" % V2.S_ROW, "b do_rd",\''
    )
    assert old_kv_block in src_text, "Missing kv_fhd/og/c4k/ss anchor in R12 key_stub"
    src_text = src_text.replace(old_kv_block, new_kv_block, 1)

    # 4. Route Page 3 (ov_g -> SP 2, ov_ng -> SP 3) and Page 4 (ke_ms -> SP 4, ke_is -> SP 5) to open_sp!
    old_post_rst = '    # 5. Reset clears S_VID_MODE_B, S_FHD_MODE_B, S_SSCAN_IDX_B, S_PEEK_B'
    sp_routes = (
        '    # 4b. Route Page 3 (Guide/Night) & Page 4 (MinSS/ISO) multi-option rows to Sub-Pickers 2..5!\n'
        '    src_text = src_text.replace(\n'
        '        \'"ov_g:",\\n        "ldrb r2, [r3, #%d]" % S_OVL_GUIDE_B, "adds r2, #1", "cmp r2, #4", "blo ovg_ok", "movs r2, #0",\\n        "ovg_ok:", "strb r2, [r3, #%d]" % S_OVL_GUIDE_B, *bump_cfg_gen(), "b do_rd",\',\n'
        '        \'"ov_g:", "movs r0, #2", "b open_sp",\', 1)\n'
        '    src_text = src_text.replace(\n'
        '        \'"ov_ng:",\\n        "ldrb r2, [r3, #%d]" % S_NIGHT_LVL_B, "adds r2, #1", "cmp r2, #6", "blo ovng_ok", "movs r2, #0",\\n        "ovng_ok:", "strb r2, [r3, #%d]" % S_NIGHT_LVL_B, *bump_cfg_gen(), f"bl #{AE_NIGHT_VA:#x}", "b do_rd",\',\n'
        '        \'"ov_ng:", "movs r0, #3", "b open_sp",\', 1)\n'
        '    src_text = src_text.replace(\n'
        '        \'"ke_ms:",\\n        "ldrb r2, [r3, #%d]" % S_AE_MINSS_B, "adds r2, #1", "cmp r2, #8", "blo kems_ok", "movs r2, #0",\\n        "kems_ok:", "strb r2, [r3, #%d]" % S_AE_MINSS_B, *bump_cfg_gen(), f"bl #{AE_NIGHT_VA:#x}", "b do_rd",\',\n'
        '        \'"ke_ms:", "movs r0, #4", "b open_sp",\', 1)\n'
        '    src_text = src_text.replace(\n'
        '        \'"ke_is:",\\n        "ldrb r2, [r3, #%d]" % S_AE_ISO_B, "adds r2, #1", "cmp r2, #7", "blo keis_ok", "movs r2, #0",\\n        "keis_ok:", "strb r2, [r3, #%d]" % S_AE_ISO_B, *bump_cfg_gen(), f"bl #{AE_NIGHT_VA:#x}", "b do_rd",\',\n'
        '        \'"ke_is:", "movs r0, #5", "b open_sp",\', 1)\n'
        '    assert \'"ov_g:", "movs r0, #2", "b open_sp",\' in src_text\n'
        '    assert \'"ov_ng:", "movs r0, #3", "b open_sp",\' in src_text\n'
        '    assert \'"ke_ms:", "movs r0, #4", "b open_sp",\' in src_text\n'
        '    assert \'"ke_is:", "movs r0, #5", "b open_sp",\' in src_text\n\n'
        '    ' + old_post_rst.strip()
    )
    assert old_post_rst in src_text
    src_text = src_text.replace(old_post_rst, sp_routes, 1)

    # 5. Reset clears S_FW4K_B + S_NAT_MENU_B too!
    old_rst = (
        '        \'        "strb r2, [r3, #%d]" % S_PEEK_B,\\n\'\n'
        '        \'        "strb r2, [r3, #%d]" % S_NIGHT_LVL_B, "strb r2, [r3, #%d]" % S_AE_MINSS_B,\''
    )
    new_rst = (
        '        \'        "strb r2, [r3, #%d]" % S_PEEK_B, "strb r2, [r3, #%d]" % S_FW4K_B, "strb r2, [r3, #%d]" % S_NAT_MENU_B,\\n\'\n'
        '        \'        "strb r2, [r3, #%d]" % S_NIGHT_LVL_B, "strb r2, [r3, #%d]" % S_AE_MINSS_B,\''
    )
    assert src_text.count(old_rst) == 1, "Missing unique kt_rst anchor"
    src_text = src_text.replace(old_rst, new_rst, 1)

    # 6. Update external BL target list in EXACT source order (17 BLs)!
    #    Removed 3 AE_NIGHT_VA (ke_ms, ke_is, ov_ng); added VID_APPLY_VA + AE_NIGHT_VA in ksp_a1/ksp_a2 right after kv_ap.
    old_bls_r12 = (
        "        '[KEY_TARGET, ERASE_VA, VIS_REAP_VA, REDRAW_VA, REDRAW_VA, ERASE_VA, REDRAW_VA,\\n'\n"
        "        '         AE_NIGHT_VA, AE_NIGHT_VA, AE_NIGHT_VA,\\n'\n"
        "        '         VID_APPLY_VA, VID_APPLY_VA, VID_APPLY_VA, VID_APPLY_VA,\\n'\n"
        "        '         AE_NIGHT_VA, REDRAW_VA, ERASE_VA, VIS_REAP_VA]'"
    )
    new_bls_v12 = (
        "        '[KEY_TARGET, ERASE_VA, VIS_REAP_VA, REDRAW_VA, REDRAW_VA, ERASE_VA, REDRAW_VA,\\n'\n"
        "        '         VID_APPLY_VA, VID_APPLY_VA, VID_APPLY_VA, AE_NIGHT_VA, VID_APPLY_VA,\\n'\n"
        "        '         VID_APPLY_VA, AE_NIGHT_VA, REDRAW_VA, ERASE_VA, VIS_REAP_VA]'"
    )
    assert old_bls_r12 in src_text, "Missing R12 new_bls anchor"
    src_text = src_text.replace(old_bls_r12, new_bls_v12, 1)

    ns = dict(globals())
    ns["sym"] = sym
    ns["fix_external_bls_all"] = R12.fix_external_bls_all
    exec(src_text, ns)
    return ns["build_key_stub_v100"]()


def build_draw_v120(sym: dict[str, int]) -> bytes:
    """v12.0 Renderer:
      - Page 2 Row 0: '原厂菜单解锁' toggle pill (`S_NAT_MENU_B`).
      - Page 2 Row 2: '4K 24p 模式' unified 5-state label (`vm5_ptrs`).
      - Page 2 Row 3: 'FHD 码率' 4-state label (`rate_ptrs`, `S_FHD_MODE_B`).
      - Page 8 (Generic Sub-Picker): full scrollable list (up to 6 visible rows), dynamic header/counter/scrollbar,
        live right-hand card (per-option cards for 4K 24p 模式!), amber '已选' active marker, footer 'ftr_sp'.
      - Peek bottom-bar 12 px spacing (#48 B) preserved from v11.0.
    """
    src_text = inspect.getsource(R12.build_draw_v100)

    # 1. Replace Page 2 value draw (vv_r, vv_og, vv_c4k)
    old_vvr = (
        '        (\'"vv_r:", "ldr r0, [r11, #%d]" % V2.S_VID_RATE, *S.mm("r2", sym["rate_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",\',\n'
        '         \'"vv_r:", "ldrb r0, [r11, #%d]" % S_FHD_MODE_B, *S.mm("r2", sym["rate_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",\\n\'\n'
        '         \'        "ldrb r0, [r11, #%d]" % S_FHD_MODE_B, "cmp r0, #0", "bne dr_val_amb", "b dr_val_gray",\'),\n'
        '        (\'"vv_l:", "ldr r2, [r11, #%d]" % V2.S_VID_UNLIM, "b dr_tog",\',\n'
        '         \'"vv_l:", "ldr r2, [r11, #%d]" % V2.S_VID_UNLIM, "b dr_tog",\\n\'\n'
        '         \'        "vv_og:", "ldrb r0, [r11, #%d]" % S_VID_MODE_B, "movs r2, #0", "cmp r0, #1", "bne dr_tog", "movs r2, #1", "b dr_tog",\\n\'\n'
        '         \'        "vv_c4k:", "ldrb r0, [r11, #%d]" % S_VID_MODE_B, "movs r2, #0", "cmp r0, #2", "bne dr_tog", "movs r2, #1", "b dr_tog",\\n\''
    )
    new_vvr = (
        '        (\'"vv_r:", "ldr r0, [r11, #%d]" % V2.S_VID_RATE, *S.mm("r2", sym["rate_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",\',\n'
        '         \'"vv_r:", "ldrb r2, [r11, #%d]" % S_NAT_MENU_B, "b dr_tog",\'),\n'
        '        (\'"vv_l:", "ldr r2, [r11, #%d]" % V2.S_VID_UNLIM, "b dr_tog",\',\n'
        '         \'"vv_l:", "ldr r2, [r11, #%d]" % V2.S_VID_UNLIM, "b dr_tog",\\n\'\n'
        '         \'        "vv_og:", "ldrb r0, [r11, #%d]" % S_VID_MODE_B, "ldrb r1, [r11, #%d]" % S_FW4K_B,\\n\'\n'
        '         \'        "cmp r0, #3", "beq vv_m2", "cmp r0, #1", "beq vv_m3", "cmp r0, #2", "beq vv_m4",\\n\'\n'
        '         \'        "cmp r1, #0", "bne vv_m1", "movs r0, #0", "b vv_md",\\n\'\n'
        '         \'        "vv_m1:", "movs r0, #1", "b vv_md",\\n\'\n'
        '         \'        "vv_m2:", "movs r0, #2", "b vv_md",\\n\'\n'
        '         \'        "vv_m3:", "movs r0, #3", "b vv_md",\\n\'\n'
        '         \'        "vv_m4:", "movs r0, #4",\\n\'\n'
        '         \'        "vv_md:", *S.mm("r2", sym["vm5_ptrs"]), "ldr.w r2, [r2, r0, lsl #2]",\\n\'\n'
        '         \'        "cmp r0, #0", "bne dr_val_amb", "b dr_val_gray",\\n\'\n'
        '         \'        "vv_c4k:", "ldrb r0, [r11, #%d]" % S_FHD_MODE_B, *S.mm("r2", sym["rate_ptrs"]), "ldr.w r2, [r2, r0, lsl #2]",\\n\'\n'
        '         \'        "ldrb r0, [r11, #%d]" % S_FHD_MODE_B, "cmp r0, #0", "bne dr_val_amb", "b dr_val_gray",\\n\''
    )
    assert old_vvr in src_text, "Missing Page 2 vv_* anchor in R12 draw"
    src_text = src_text.replace(old_vvr, new_vvr, 1)

    # 2. Peek 12 px spacing (#48 B)
    assert src_text.count('"adds r6, r0, #16",') == 3
    src_text = src_text.replace('"adds r6, r0, #16",', '"adds r6, r0, #48",')

    # 3. Inject Page 8 (Generic Sub-Picker) hooks into V81 draw source right before exec(src_text, ns)
    old_exec = '    ns = dict(globals())\n    exec(src_text, ns)'
    p8_inject = '''    # ---- v12.0 Page 8 (Generic Sub-Picker) Draw Support ----
    # Helper: load sp_desc_tab[S_SP_ID_B] into r4 (clobbers r0, r1, r4)
    _p8_patches = [
        # (a) Scrollbar: cmp r0, #8 -> sb8
        ('"cmp r0, #6", "beq sb6", "cmp r0, #7", "beq sb7",',
         '"cmp r0, #6", "beq sb6", "cmp r0, #7", "beq sb7", "cmp r0, #8", "beq sb8",'),
        ('"sb7:", *S.mm("r0", PRE_SEL_VA),',
         '"sb8:", "ldrb r0, [r11, #%d]" % S_SP_ID_B, "movs r1, #24", "mul r1, r0, r1", '
         '*S.mm("r2", sym["sp_desc_tab"]), "add r2, r2, r1", "ldr r2, [r2, #12]", '
         '"ldrb r0, [r11, #%d]" % S_SP_SEL_B, '
         '"cmp r2, #4", "beq sb8_4", "cmp r2, #5", "beq sb8_5", "cmp r2, #7", "beq sb8_7", "cmp r2, #8", "beq sb8_8", '
         '"movs r1, #13", "mul r0, r1", "movs r7, #48", "b sb_g", '
         '"sb8_4:", "movs r1, #86", "mul r0, r1", "movs r7, #89", "b sb_g", '
         '"sb8_5:", "movs r1, #69", "mul r0, r1", "movs r7, #71", "b sb_g", '
         '"sb8_7:", "movs r1, #49", "mul r0, r1", "movs r7, #53", "b sb_g", '
         '"sb8_8:", "movs r1, #43", "mul r0, r1", "movs r7, #46", "b sb_g",\\n        '
         '"sb7:", *S.mm("r0", PRE_SEL_VA),'),
        # (b) Header: cmp r0, #8 -> hdr_p8
        ('"cmp r0, #7", "beq hdr_p7", "cmp r0, #6", "beq hdr_p6",',
         '"cmp r0, #8", "beq hdr_p8", "cmp r0, #7", "beq hdr_p7", "cmp r0, #6", "beq hdr_p6",'),
        ('"hdr_p6:",',
         '"hdr_p8:", "ldrb r0, [r11, #%d]" % S_SP_ID_B, "movs r1, #24", "mul r1, r0, r1", '
         '*S.mm("r2", sym["sp_desc_tab"]), "add r2, r2, r1", "ldr r2, [r2, #0]", "b hdr_go",\\n        '
         '"hdr_p6:",'),
        # (c) Top-right counter: cmp r0, #8 -> cnt_p8
        ('"cmp r0, #6", "beq cnt_p6", "cmp r0, #7", "beq cnt_p7",',
         '"cmp r0, #6", "beq cnt_p6", "cmp r0, #7", "beq cnt_p7", "cmp r0, #8", "beq cnt_p8",'),
        ('"cnt_p7:",',
         '"cnt_p8:", "ldrb r0, [r11, #%d]" % S_SP_ID_B, "movs r1, #24", "mul r1, r0, r1", '
         '*S.mm("r2", sym["sp_desc_tab"]), "add r2, r2, r1", "ldr r2, [r2, #8]", '
         '"ldrb r0, [r11, #%d]" % S_SP_SEL_B, "b cnt_ld",\\n        '
         '"cnt_p7:",'),
        # (d) Footer: cmp r0, #8 -> ftr_sp
        ('"cmp r0, #0", "beq ftr_h", "cmp r0, #6", "beq ftr_p", "cmp r0, #7", "beq ftr_pr",',
         '"cmp r0, #0", "beq ftr_h", "cmp r0, #6", "beq ftr_p", "cmp r0, #7", "beq ftr_pr", "cmp r0, #8", "beq ftr_p8",'),
        ('"ftr_h:",',
         '"ftr_p8:", *S.mm("r2", sym["ftr_sp"]), "b ftr_g",\\n        '
         '"ftr_h:",'),
        # (e) Right-hand help card: cmp r0, #8 -> rc_p8 (per-option for SP 0, parent help for SP 1..6!)
        ('"cmp r0, #7", "beq rc_preset", "cmp r0, #6", "beq rc_film24",',
         '"cmp r0, #8", "beq rc_p8", "cmp r0, #7", "beq rc_preset", "cmp r0, #6", "beq rc_film24",'),
        ('"rc_film24:",',
         '"rc_p8:", '
         '"ldrb r0, [r11, #%d]" % S_SP_ID_B, "cmp r0, #0", "bne rc8_gen", '
         '"ldrb r0, [r11, #%d]" % S_SP_SEL_B, "movs r1, #3", "mul r0, r1", '
         '*S.mm("r4", sym["vm5_help_ptrs"]), "add r4, r4, r0, lsl #2", "b rc8_dr", '
         '"rc8_gen:", "movs r1, #3", "mul r0, r1", '
         '*S.mm("r4", sym["sp_help_ptrs"]), "add r4, r4, r0, lsl #2", '
         '"rc8_dr:", '
         '*S.mm("r0", V31.CARD_Y + 26), "mul r0, r10", *S.mm("r1", (V31.CARD_X + 16) * 4), '
         '"add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", "ldr r2, [r4, #0]", *S.mm("r3", sym["pal_white_crd"]), call_text(), '
         '*S.mm("r0", V31.CARD_Y + 62), "mul r0, r10", *S.mm("r1", (V31.CARD_X + 16) * 4), '
         '"add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", "ldr r2, [r4, #4]", *S.mm("r3", sym["pal_gray_crd"]), call_text(), '
         '*S.mm("r0", V31.CARD_Y + 98), "mul r0, r10", *S.mm("r1", (V31.CARD_X + 16) * 4), '
         '"add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", "ldr r2, [r4, #8]", *S.mm("r3", sym["pal_amber_crd"]), call_text(), '
         '"b rc_done",\\n        '
         '"rc_film24:",'),
        # (f) Row selection bg & accent bar: Page 8
        ('"cmp r0, #6", "beq cs6", "cmp r0, #7", "beq cs7",',
         '"cmp r0, #6", "beq cs6", "cmp r0, #7", "beq cs7", "cmp r0, #8", "beq cs8",'),
        ('"cs7:",',
         '"cs8:", "ldrb r0, [r11, #%d]" % S_SP_SCR_B, "add r0, r0, r8", '
         '"ldrb r1, [r11, #%d]" % S_SP_SEL_B, "cmp r0, r1", "beq rs", "b ru",\\n        '
         '"cs7:",'),
        ('"cmp r0, #6", "beq ac6", "cmp r0, #7", "beq ac7",',
         '"cmp r0, #6", "beq ac6", "cmp r0, #7", "beq ac7", "cmp r0, #8", "beq ac8",'),
        ('"ac7:",',
         '"ac8:", "ldrb r0, [r11, #%d]" % S_SP_SCR_B, "add r0, r0, r8", '
         '"ldrb r1, [r11, #%d]" % S_SP_SEL_B, "cmp r0, r1", "bne noac", "b doac",\\n        '
         '"ac7:",'),
        # (f2) Suppress separator line on empty Page 8 trailing rows (when scr+r8 >= count)
        ('*S.mm("r4", V3.COL_LINE), "movs r7, #1", *band("rln", V31.LIST_W),',
         '*S.mm("r4", V3.COL_LINE), '
         '"ldr r0, [r11, #%d]" % V2.S_PAGE, "cmp r0, #8", "bne rln_go", '
         '"ldrb r0, [r11, #%d]" % S_SP_ID_B, "movs r1, #24", "mul r1, r0, r1", '
         '*S.mm("r2", sym["sp_desc_tab"]), "add r2, r2, r1", "ldr r1, [r2, #12]", '
         '"ldrb r0, [r11, #%d]" % S_SP_SCR_B, "add r0, r0, r8", "cmp r0, r1", "blo rln_go", '
         '*S.mm("r4", V3.COL_BG), "rln_go:", "movs r7, #1", *band("rln", V31.LIST_W),'),
        # (g) Row label & palette: Page 8 (skip blank rows when scr+r8 >= count!)
        ('"cmp r0, #7", "beq lbl_p7",',
         '"cmp r0, #7", "beq lbl_p7", "cmp r0, #8", "beq lbl_p8",'),
        ('"lbl_p7:",',
         '"lbl_p8:", "ldrb r0, [r11, #%d]" % S_SP_ID_B, "movs r1, #24", "mul r1, r0, r1", '
         '*S.mm("r2", sym["sp_desc_tab"]), "add r2, r2, r1", '
         '"ldrb r0, [r11, #%d]" % S_SP_SCR_B, "add r0, r0, r8", '
         '"ldr r1, [r2, #12]", "cmp r0, r1", "bhs nr", '
         '"ldr r2, [r2, #4]", "ldr.w r2, [r2, r0, lsl #2]", "b lbl_pal",\\n        '
         '"lbl_p7:",'),
        ('"cmp r0, #6", "beq lp6", "cmp r0, #7", "beq lp7",',
         '"cmp r0, #6", "beq lp6", "cmp r0, #7", "beq lp7", "cmp r0, #8", "beq lp8",'),
        ('"lp7:",',
         '"lp8:", "ldrb r0, [r11, #%d]" % S_SP_SCR_B, "add r0, r0, r8", '
         '"ldrb r1, [r11, #%d]" % S_SP_SEL_B, "cmp r0, r1", "beq lp_s", "b lp_u",\\n        '
         '"lp7:",'),
        # (h) Row value: Page 8 draws amber '已选' on currently-active value!
        ('"cmp r0, #7", "beq val_p7", "b nr",',
         '"cmp r0, #7", "beq val_p7", "cmp r0, #8", "beq val_p8", "b nr",'),
        ('"val_p7:",',
         '"val_p8:", '
         '"ldrb r0, [r11, #%d]" % S_SP_ID_B, "movs r1, #24", "mul r1, r0, r1", '
         '*S.mm("r2", sym["sp_desc_tab"]), "add r2, r2, r1", "ldr r1, [r2, #16]", '
         '"cmp r1, #0xff", "beq vp8_vm5", '
         '"ldrb r1, [r11, r1]", "b vp8_cmp", '
         '"vp8_vm5:", '
         '"ldrb r0, [r11, #%d]" % S_VID_MODE_B, "ldrb r2, [r11, #%d]" % S_FW4K_B, '
         '"cmp r0, #3", "beq vp8_2", "cmp r0, #1", "beq vp8_3", "cmp r0, #2", "beq vp8_4", '
         '"cmp r2, #0", "bne vp8_1", "movs r1, #0", "b vp8_cmp", '
         '"vp8_1:", "movs r1, #1", "b vp8_cmp", '
         '"vp8_2:", "movs r1, #2", "b vp8_cmp", '
         '"vp8_3:", "movs r1, #3", "b vp8_cmp", '
         '"vp8_4:", "movs r1, #4", '
         '"vp8_cmp:", "ldrb r0, [r11, #%d]" % S_SP_SCR_B, "add r0, r0, r8", '
         '"cmp r0, r1", "bne nr", *S.mm("r2", sym["sp_sel"]), "b dr_val_amb",\\n        '
         '"val_p7:",'),
        # (i) Fix dr_val_amb / dr_val_gray selection palette on Page 8!
        ('"ldr r0, [r11, #%d]" % V2.S_PAGE, "cmp r0, #7", "beq dva_p7",',
         '"ldr r0, [r11, #%d]" % V2.S_PAGE, "cmp r0, #7", "beq dva_p7", "cmp r0, #8", "beq dva_p8",'),
        ('"dva_p7:",',
         '"dva_p8:", "ldrb r0, [r11, #%d]" % S_SP_SCR_B, "add r0, r0, r8", '
         '"ldrb r1, [r11, #%d]" % S_SP_SEL_B, "cmp r0, r1", "beq dva_sel", "b dva_bg",\\n        '
         '"dva_p7:",'),
    ]
    for _o, _n in _p8_patches:
        assert _o in src_text, f"Missing Page 8 draw anchor: {_o}"
        src_text = src_text.replace(_o, _n, 1)

    ns = dict(globals())
    exec(src_text, ns)'''
    assert old_exec in src_text
    src_text = src_text.replace(old_exec, p8_inject, 1)

    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_draw_v100"](sym)


def _sync_vas() -> None:
    V111._sync_vas()
    for name in (
        "INST_VA", "FS_WRITE_VA", "CFG_READ_VA", "SYNC_VA", "HELPER_VA",
        "PATH_LOG_VA", "PATH_CFG_VA", "PATH_LUTS_VA", "TRAMP_VA", "SWAP_VA", "TEXT_VA",
        "TOGGLE_VA", "FMT_U32_VA", "DRAW_VA", "BG_TASK_VA", "REDRAW_VA", "ERASE_VA",
        "VID_APPLY_VA", "TOUCH_HOOK_VA", "SSCAN_HOOK_VA", "FW4K_HOOK_VA", "NAT_VIS_HOOK_VA",
        "IDGEN_VA", "AE_NIGHT_VA", "LIVE_TRAMP_VA", "STILL_TRAMP_VA",
        "LUT_STUB_VA", "KEY_STUB_VA", "VIS_HOOK_VA", "VIS_REAP_VA", "LUT_READ_VA",
        "WIDTH_VA", "DATA_VA", "FONT_VA", "FONT_READ_VA", "FONT_UNHOOK_VA",
        "PATH_FONT_VA", "PATH_FONTLOG_VA", "ID_LUT_VA", "FILMS_VA", "WORK_LUT_VA",
        "STOCK_BUF_VA", "PLUGIN_SIZE", "STATE_MAGIC", "STATE_BYTES", "CFG_MAGIC",
        "SW30_MASK", "DATA_MAX", "FONT_MAX", "S_OVL_REC_B", "S_VID_MODE_B",
        "BG_SESSION_DIRTY_VA", "REC_STATE_VA", "CAM_MODE_VA",
        "S_FHD_MODE_B", "S_SSCAN_IDX_B", "S_PEEK_B", "S_LUT_TAB_B", "S_FW4K_B",
        "S_NAT_MENU_B", "S_SP_ID_B", "S_SP_SEL_B", "S_SP_SCR_B",
        "S_SP_RET_PG", "S_SP_RET_RW", "S_NAT_APPLIED_B", "S_DIAL_HITS_B",
        "FONT_BYTES", "FONT_NGLYPHS", "FONT_CRC32", "FONT_FILE_BYTES",
    ):
        for mod in (
            V2, V3, V31, V34, V35, V40, V41, V42, V50, V60, V61, V70, V73, V80, V81, V82,
            V83, V84, V85, V86, V87, V88, V89, V90, V91, V92, V93, V94, V95, V96, V97, V98, V99, R12, V110, V111,
        ):
            if hasattr(mod, name):
                setattr(mod, name, globals()[name])


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    _sync_vas()
    assert PLUGIN_LOAD + PLUGIN_SIZE <= 0x847F0000, f"Plugin overflows 128 KiB: {PLUGIN_SIZE}"

    new_key   = struct.unpack("<I", S.assemble([f"bl #{KEY_STUB_VA:#x}"],     KEY_SITE,      "k"))[0]
    new_fb    = struct.unpack("<I", S.assemble([f"b.w #{TRAMP_VA:#x}"],       FUNNEL_SITE,   "f"))[0]
    new_live  = struct.unpack("<I", S.assemble([f"bl #{LIVE_TRAMP_VA:#x}"],   LIVE_HOOK,     "l"))[0]
    new_still = struct.unpack("<I", S.assemble([f"b.w #{STILL_TRAMP_VA:#x}"], STILL_HOOK,    "s"))[0]
    new_vis   = struct.unpack("<I", S.assemble([f"bl #{VIS_HOOK_VA:#x}"],     VIS_SITE,      "v"))[0]
    new_touch = struct.unpack("<I", S.assemble([f"bl #{TOUCH_HOOK_VA:#x}"],   TOUCH_SITE,    "t"))[0]
    new_sscan = struct.unpack("<I", S.assemble([f"bl #{SSCAN_HOOK_VA:#x}"],   SSCAN_SITE,    "ss"))[0]
    new_fw4k  = struct.unpack("<I", S.assemble([f"bl #{FW4K_HOOK_VA:#x}"],    FW4K_SITE,     "fw"))[0]
    new_nat1  = struct.unpack("<I", S.assemble([f"bl #{NAT_VIS_HOOK_VA:#x}"], NAT_VIS1_SITE, "nv1"))[0]
    new_nat2  = struct.unpack("<I", S.assemble([f"bl #{NAT_VIS_HOOK_VA:#x}"], NAT_VIS2_SITE, "nv2"))[0]

    widths, font_bytes, data_sec, sym, n_glyphs, seen, rs = build_v120_strings_and_font()
    global FONT_BYTES, FONT_NGLYPHS, FONT_CRC32, FONT_FILE_BYTES
    font_bytes = font_bytes[:(n_glyphs + 1) * 144]
    FONT_NGLYPHS, FONT_BYTES = len(font_bytes) // 144, len(font_bytes)
    assert FONT_BYTES == (n_glyphs + 1) * 144 and FONT_NGLYPHS == n_glyphs + 1 and FONT_BYTES + 0x10 <= FONT_MAX
    FONT_CRC32 = zlib.crc32(font_bytes) & 0xFFFFFFFF
    font_file = R12.build_font_file_v110(font_bytes)
    FONT_FILE_BYTES = len(font_file)
    _sync_vas()

    # Static binary contract assertions against decoded 03_program.bin
    _prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    assert PADS.pad_start(_prog) == PAD_FILE_OFF
    assert all(b == 0xFF for b in _prog[PAD_FILE_OFF:A.PROGRAM_TAIL_FILE_OFF])
    assert struct.unpack_from("<2I", _prog, FW4K_SITE_LINK - A.PROGRAM_LINK_BASE) == (FW4K_ORIG0, FW4K_ORIG1)
    assert struct.unpack_from("<I", _prog, NAT_VIS1_CM - 0x03E80000)[0] == NAT_VIS1_ORIG
    assert struct.unpack_from("<I", _prog, NAT_VIS2_CM - 0x03E80000)[0] == NAT_VIS2_ORIG
    assert struct.unpack_from("<I", _prog, NAT_QV_CMP_CM - 0x03E80000)[0] == NAT_QV_CMP_ORIG
    assert struct.unpack_from("<I", _prog, 0x040281E8 - 0x03E80000)[0] == NAT_WL_NTSC_ORIG_CM
    assert struct.unpack_from("<I", _prog, 0x040281EC - 0x03E80000)[0] == NAT_WL_PAL_ORIG_CM
    for c_rt in NAT_MENU_CODE_LITS:
        c_cm = A.runtime_to_program_common(c_rt)
        assert struct.unpack_from("<I", _prog, c_cm - 0x03E80000)[0] == NAT_MENU_ORIG_VA
    for e_rt in NAT_ENC_FMT_VAS:
        e_cm = A.runtime_to_program_common(e_rt)
        assert struct.unpack_from("<I", _prog, e_cm - 0x03E80000)[0] == 3
    assert struct.unpack_from("<I", _prog, FHD30B_ROW_LINK + 0x34 - A.PROGRAM_LINK_BASE)[0] == FHD30_TAG_U32

    # Exact pixel-width audit on all right-hand card lines (<= 240 px) & footers (<= 676 px)
    def px_w(txt: str) -> int:
        return sum(widths[seen[ch]] for ch in txt)

    max_card_px, max_card_k = 0, ""
    for k, v in rs.items():
        if k.startswith(("hh", "hf", "hv", "ho", "he", "ht", "f24_", "vm5h")) and k[-2:] in ("_0", "_1", "_2"):
            w = px_w(v)
            if w > max_card_px:
                max_card_px, max_card_k = w, f"{k}={v!r}"
            assert w <= 240, f"Right-card line overflow ({w} > 240 px): {k}={v!r}"
    for fk in ("ftr_home", "ftr_sub", "ftr_pick", "ftr_pre", "ftr_pres", "ftr_sp"):
        assert px_w(rs[fk]) <= 676, f"Footer overlaps autosave ({px_w(rs[fk])} > 676 px): {fk}={rs[fk]!r}"
    for pk in ("pk_ftr_ss", "pk_ftr_sub", "pk_hint_lut"):
        assert px_w(rs[pk]) <= 816, f"Peek footer overflow ({px_w(rs[pk])} > 816 px): {pk}={rs[pk]!r}"

    parts = [
        ("installer_v120", build_installer_v120(new_key, new_fb, new_live, new_still, new_vis, new_touch, new_sscan, new_fw4k, new_nat1, new_nat2), INST_OFF, INST_MAX),
        ("fs_write",       V2.build_fs_write(),                 FS_WRITE_OFF,    FS_WRITE_MAX),
        ("cfg_read_v120",  V73.build_cfg_read_v73(),            CFG_READ_OFF,    CFG_READ_MAX),
        ("sync_v120",      build_sync_v120(),                   SYNC_OFF,        SYNC_MAX),
        ("helper",         V2.build_helper(),                   HELPER_OFF,      HELPER_MAX),
        ("tramp",          V2.build_tramp(),                    TRAMP_OFF,       TRAMP_MAX),
        ("swap_v96",       V96.build_swap_v96(),                SWAP_OFF,        SWAP_MAX),
        ("text_aa_v73",    V73.build_text_aa_v73(),             TEXT_OFF,        TEXT_MAX),
        ("toggle",         V31.build_toggle_pill_30(),          TOGGLE_OFF,      TOGGLE_MAX),
        ("fmt_u32_v81",    V81.build_fmt_u32_v81(sym),          FMT_U32_OFF,     FMT_U32_MAX),
        ("draw_v120",      build_draw_v120(sym),                DRAW_OFF,        DRAW_MAX),
        ("bg_task_v120",   build_bg_task_v120(),                BG_TASK_OFF,     BG_TASK_MAX),
        ("redraw_v42",     V42.build_redraw_v42(),              REDRAW_OFF,      REDRAW_MAX),
        ("erase",          V31.build_erase_v31(),               ERASE_OFF,       ERASE_MAX),
        ("vid_apply_v120", build_vid_apply_v120(),              VID_APPLY_OFF,   VID_APPLY_MAX),
        ("touch_hook_v96", V96.build_touch_hook_v96(),          TOUCH_HOOK_OFF,  TOUCH_HOOK_MAX),
        ("sscan_hook_v120", build_sscan_hook_v120(sym),         SSCAN_HOOK_OFF,  SSCAN_HOOK_MAX),
        ("fw4k_hook_v120", build_fw4k_hook_v120(),              FW4K_HOOK_OFF,   FW4K_HOOK_MAX),
        ("nat_vis_v120",   build_nat_vis_hook_v120(),           NAT_VIS_OFF,     NAT_VIS_MAX),
        ("idgen_v120",     build_idgen_v120(sym),               IDGEN_OFF,       IDGEN_MAX),
        ("ae_night_v84",   V84.build_ae_night_apply_v84(sym),   AE_NIGHT_OFF,    AE_NIGHT_MAX),
        ("live_tramp",     V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt120"),  LIVE_TRAMP_OFF,  LIVE_TRAMP_MAX),
        ("still_tramp",    V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st120"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub_v97",   V97.build_lut_stub_v97(sym),         LUT_STUB_OFF,    LUT_STUB_MAX),
        ("key_stub_v120",  build_key_stub_v120(sym),            KEY_STUB_OFF,    KEY_STUB_MAX),
        ("vis_hook",       V35.build_vis_hook_v35(),            VIS_HOOK_OFF,    VIS_HOOK_MAX),
        ("vis_reap",       V41.build_vis_reapply_v41(),         VIS_REAP_OFF,    VIS_REAP_MAX),
        ("lut_read",       build_lut_pack_read_v120(sym),       LUT_READ_OFF,    LUT_READ_MAX),
        ("widths",         widths,                              WIDTH_OFF,       WIDTH_MAX),
        ("data",           data_sec,                            DATA_OFF,        DATA_MAX),
        ("font_read_v120", build_font_block_v120(),             FONT_READ_OFF,   FONT_READ_MAX),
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

    img[PATHS_OFF:PATHS_OFF + len(V110.V1.PATH_LOG)] = V110.V1.PATH_LOG
    img[PATHS_OFF + 0x18:PATHS_OFF + 0x18 + len(V110.V1.PATH_CFG)] = V110.V1.PATH_CFG
    img[PATHS_OFF + 0x30:PATHS_OFF + 0x30 + len(PATH_LUTS)] = PATH_LUTS
    assert budget["font_read_v120"]["len"] <= FONT_CODE_MAX
    img[PATH_FONT_VA - PLUGIN_LOAD:PATH_FONT_VA - PLUGIN_LOAD + len(PATH_FONT)] = PATH_FONT
    img[PATH_FONTLOG_VA - PLUGIN_LOAD:PATH_FONTLOG_VA - PLUGIN_LOAD + len(PATH_FONTLOG)] = PATH_FONTLOG
    assert not any(img[RESERVE_OFF:FILMS_OFF]), "v12.0 reserve must stay zero"

    recs = V110.LSEL.load_pack(V110.V1.NOVALUTS)
    for i, (_, idx, _) in enumerate(V110.ZH.FILMS_ZH):
        off = FILMS_OFF + i * TABLE_BYTES
        img[off:off + TABLE_BYTES] = V110.LSEL.pack_logical(recs[idx][2])

    struct.pack_into("<4sIIIIIII", img, 0, b"G95P", 0x00200001, PLUGIN_SIZE, 0x20, PLUGIN_LOAD, 0, 1, 1)
    struct.pack_into("<I", img, 0x14, zlib.crc32(img) & 0xFFFFFFFF)
    blob = bytes(img)
    sha = hashlib.sha256(blob).hexdigest()
    fsha = hashlib.sha256(font_file).hexdigest()
    with open(OUT, "wb") as fp:
        fp.write(blob)
    with open(OUT_FONT, "wb") as fp:
        fp.write(font_file)

    meta = {
        "version": "v12.0-zh", "path": OUT, "size": len(blob), "free_128k": 0x20000 - len(blob),
        "free_for_new_code": RESERVE_MAX + sum(b["free"] for k, b in budget.items() if k != "widths"),
        "font": {
            "path": OUT_FONT, "size": len(font_file), "sha256": fsha,
            "payload_bytes": FONT_BYTES, "payload_crc32": f"{FONT_CRC32:08x}",
            "va": hex(FONT_VA), "slot_bytes": FONT_SLOT_BYTES,
            "pad_lo_va": hex(PAD_LO_VA), "pad_hi_va": hex(PAD_HI_VA), "sd_path": "A:\\G95FONT.BIN",
        },
        "sha256": sha, "plugin_load": hex(PLUGIN_LOAD), "state_va": hex(STATE_VA),
        "state_magic": hex(STATE_MAGIC), "id_lut_va": hex(ID_LUT_VA),
        "fw4k_site": hex(FW4K_SITE), "fw4k_hook_va": hex(FW4K_HOOK_VA),
        "nat_vis1_site": hex(NAT_VIS1_SITE), "nat_vis2_site": hex(NAT_VIS2_SITE),
        "nat_vis_hook_va": hex(NAT_VIS_HOOK_VA), "nat_menu_va": hex(NAT_MENU_VA),
        "nat_wl_ntsc_va": hex(NAT_WL_NTSC_VA), "nat_wl_pal_va": hex(NAT_WL_PAL_VA),
        "newrec_va": hex(NEWREC_VA), "newsub_va": hex(NEWSUB_VA),
        "m60_row_va": hex(M60_ROW_VA), "fhd30_row_va": hex(FHD30_ROW_VA),
        "fhd30b_row_va": hex(FHD30B_ROW_VA), "fhd24_row_va": hex(FHD24_ROW_VA),
        "sscan_site": hex(SSCAN_SITE), "sscan_target": hex(SSCAN_TARGET), "cap_rec_va": hex(CAP_REC_VA),
        "glyphs": n_glyphs, "max_card_px": max_card_px, "max_card_key": max_card_k, "budget": budget,
    }
    with open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8") as fp:
        json.dump(meta, fp, indent=2, ensure_ascii=False)
    print(f"BUILT NOVA v12.0 ZH: {OUT} ({len(blob)} B) + {OUT_FONT} ({len(font_file)} B, sha256={fsha})")
    print(f"  plugin sha256={sha}  glyphs={n_glyphs}/254  max_card={max_card_px}/240px ({max_card_k})  reserve={RESERVE_MAX} B")
    for k in ("installer_v120", "sync_v120", "draw_v120", "vid_apply_v120",
              "fw4k_hook_v120", "nat_vis_v120", "key_stub_v120", "data", "font_read_v120"):
        b = budget[k]
        print(f"  {k:16s}: {b['len']:5d}/{b['max']:5d} (free {b['free']:5d})")


if __name__ == "__main__":
    main()
