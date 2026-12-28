#!/usr/bin/env python3
"""G95 NOVA v10.0 — Full-Screen DISP. Live Preview (Peek) + Synchro Scan + FHD 50/100/200M + Native M-EC Cleanup.

Built cleanly on top of the locked 100% 8-scenario hardware-verified v9.8 (5d1ff0e4) runtime and
v9.9 (59b14919) full 34-card Chinese help polish:
  1. DISP. Full-Screen Live Preview (Peek) — exact prior art from third_party/repos/nova menu.c L562-584 & L1264-1286:
     - Inside the NOVA menu, pressing DISP. (0x40, already muted by MUTE_MASK=0x45F) clears bufA & bufB to
       100% transparent (0x00000000), exposing 85% (408/480) of the full-screen live view with only a slim
       72 px dark bar + amber top accent at y=408..480 showing current item/film/value and exit hints.
     - In Film/LUT Picker (Page 6): UP/DOWN switches LUTs live on the full screen; DISP./LEFT returns to menu;
       half-shutter closes menu to shoot.
     - In Synchro Scan (Page 2 Row 4): UP/DOWN steps -1/+1 (and RIGHT/SET +1) live so you can watch LED/screen
       banding vanish in real time; DISP./LEFT returns to menu.
     - On all other pages (strength, layer 2, night red screen, etc.): UP/DOWN selects row, RIGHT/SET adjusts
       live; DISP./LEFT returns to menu.
     - Always cleared on menu open, close, Playback press, SW30 power-off, and reset.
  2. Synchro Scan (同步扫描) — hooks SSCAN_SITE = 0x04216FB8 (bl 0x04216ECE, inside central Tv->lines funnel
     0x04216F92, all 7 live/video exposure commit callers). 24 states: OFF + 23 curated anti-flicker speeds
     (1/49.8s..1/240s, including 0.1 Hz steps around 50 Hz and 60 Hz). Exact precomputed ns table (zero UDIV,
     100% Cortex-A9-safe Thumb-2). Guarded to STATE_MAGIC, CAM_MODE==1, Tv<0xA00, CAP_REC (0x06395F08) Creative
     Video S/M (+2==1, +0 in {0x11, 0x12}). Clamped safely to [k, VD - mg] (never extends frame duration).
     Cold-boot default 0 (OFF).
  3. FHD 50M / 100M / 200M ALL-Intra (FHD 码率) — Stage 7 in vid_apply_v100 patches stock consumer MP4+AAC
     M60 row (0x045EE6B8, tag 'M60', w1=1 preserved to avoid GX80 LPCM 'twos' stbl bug) with G95's native
     hidden AA (50M, eng 0x40/0x41), AG (100M, eng 0x3e/0x3f), or AM (200M ALL-I, w7=1, eng 0x3c/0x3d) entries.
     Guarded by REC_STATE_VA != 0 and 'M60' tag match. Cold-boot default 0 (stock 28M).
  4. Native M-Mode EC Cleanup & C4K label — Page 4 Row 0 now displays '原厂可用' with accurate help text
     (G95 natively supports EC in M mode with Auto ISO); Page 2 Row 3 renamed 'Cinema 4K' (was '隐藏画质').
  5. Runtime ID_LUT Generation (frees 2,916 B in the 128 KiB SD plugin) — generates the byte-exact packed
     9x9x9 identity LUT into verified 0xFF-pad RAM at ID_LUT_VA = A.program_link_to_runtime(0x04942000)
     (0x847C2000..0x847C2B64, cleanly between GUARD_VA 0x847C0E00 and NIGHT_ORIG_VA 0x847C3B00, zero overlap
     with 5-section STOCK_BUF_VA 0x847CB800..0x847CF158).
  6. Bug fix: V94.build_bg_task_v94 had a typo ('bg_lp' vs 'bg_loop') that left the SD recording guard on
     legacy 5/6; bg_task_v100 fixes it with an assertion so background SD writes pause whenever
     [REC_STATE_VA] != 0.

r9 fixes on top of r8:
  7. Dual-LUT Peek stack-strength guard: while the stack LUT is OFF (`S_LUT2_STR_B == 0`),
     RIGHT/SET on the stack-strength item is a strict no-op. It no longer auto-enables the
     default film (Velvia) at 10% or silently flips the preview back to ON.
  8. Playback flash guard in normal NOVA menu: FCE4 (0x0426FCE4) mirrors raw button words to
     the shared input mailbox `0x03EA9000+0x210` every scan (`0x04270080 str.w r0,[r2,#0x210]`,
     literal `0x04270200 = 0x03EA9000`). The key stub snapshots that mailbox BEFORE calling
     KEY_TARGET and, only when the menu is OPEN and the Playback bit (KEY_STATE word3 0x20)
     appeared, writes the pre-scan value back AFTER KEY_TARGET. Stock Playback path sees no
     press and the menu no longer flashes a live/photo frame; when the menu is closed the
     mailbox is left untouched so stock Playback works exactly as before.

r10 changes on top of r9 (2026-12-19; the plugin file was full: 131,024 / 131,072 B, 48 B free):
  9. External font - frees the 36,736 B embedded-font block for new code. The 24 px AA font no longer
     lives in G95LDR.BIN. It ships as a second SD file `A:\\G95FONT.BIN` (32 B header + n*144 B payload)
     and is loaded at cold boot into the unused LOWER half of the program image's 0xFF pad:
     FONT_VA = PAD_HI_VA - FONT_SLOT_BYTES (0x847B7000..0x847C0000, directly below the bridge window
     this project has used on hardware since 2026-12-08). Proof that nothing in the firmware names
     that RAM: g95_pad_ref_scan.py (0 movt, 0 loaded literal-pool pointers, 0 image-end sentinels
     across all 14 code components).
     Fail-closed runtime self-check: before touching the slot the loader verifies the whole lower pad
     still reads as the untouched 0xFF image pad; then the file must pass magic / version / length /
     glyph-count checks and a bitwise CRC32 of its payload. Any failure => NOTHING is installed
     (stock camera) and a 32 B `A:\\G95FONT.LOG` records the reason.  On that failure path the installer
     also takes down whatever hooks an OLDER plugin left armed (font_unhook_v111: 7 stock words + the
     SMP cache sync), so an r9 -> r10 card swap without a power cycle cannot run r10 code against an
     empty font slot.
     Every other block keeps its exact r9 address. STATE_MAGIC moves 'NVA6' -> 'NVA7' so an r9 -> r10
     swap without a battery pull takes the cold path and loads the font.
 10. bug3 (hardware r9): normal NOVA menu, Page 1 Row 4 '叠加强度' - RIGHT/SET while the stack is OFF
     is now a strict no-op (the rule r9 gave only the Peek dual tab). It no longer auto-enables the
     default film (Velvia) at 10 %. 10..90 % still steps +10 % and 100 % -> OFF, both through
     dirty_lut (auto-save + LUT_VER) exactly as before.

r11 changes on top of r10 (2026-12-19 evening; hardware r10 result: G95FONT.LOG reason 5 = CRC mismatch):
 11. FS_READ low-buffer fix (font + LUT pack).  The firmware's file-read primitive (0x04167DC2) branches on the
     buffer address: buffer < 0x10000000 and 8-byte aligned -> bounce buffer + CPU memcpy; buffer >= 0x10000000
     -> the caller's buffer is handed to the media driver, and on hardware that path returns success with the
     full count but delivers NOTHING (probe18/19; loader-v3-plan.md section 3.2: 'low_buf must be < 0x10000000').
     r10 read the 36,576 B G95FONT.BIN payload straight into FONT_VA (0x847B7000): the CRC ran over the untouched
     0xFF slot -> fail-closed -> stock camera, no menu.  r11 reads the payload in 0x148 B chunks into LOWBUF
     (0x0639A140) and copies it into FONT_VA with CPU ldrb/strb (same pattern as the hardware-proven loader).
     The same latent bug in lut_pack_read_v50 (A:\\G95LUTS.BIN payload straight into FILMS_VA since v5.0) is fixed
     the same way by lut_pack_read_v110 placed in the reserve; its 24 flag bytes are copied from the header
     BEFORE the chunk loop (LOWBUF is reused).  The old 0xF0 B lut_read slot (0x40F0) stays zero; every other
     block keeps its r9 address; the font block grew by 0x200 B inside the old font area:
     loader 0x5EF0..0x62F0 (room 0x400), unhook at +0x400, paths at +0x540/+0x550, block ends at +0x600.
     The Unicorn test FS (StreamVirtualFS) now models the hardware rule (see verify_r11 Gate Q / Gate L).

r12 changes on top of r11 (2026-12-19 night 2; hardware r11 result: menu works, bug3 fixed):
 12. Font payload: include the LAST glyph slot. Glyph ids are 1..254 and slot g sits at g*144 (slot 0 unused),
     so the table needs (n+1)*144 = 36,720 B. r10/r11 sliced n_glyphs*144 = 36,576 B and cut glyph 254 = 'j'
     (the very last unique character assigned) -> '电影 Fuji 3513' rendered the bytes after the payload (0xFF pad)
     as a solid box in every place the name appears.  r12: FONT_BYTES = (n_glyphs + 1) * 144 = 0x8F70, the 16 B
     slot tag moves to FONT_VA + 0x8F70 (ends exactly at FONT_VA + FONT_MAX = 0x8F80).  FONT_NGLYPHS (header
     word 12) stays 254.
 13. Peek (DISP. live preview) is now ALWAYS the single/dual LUT tab page, from every menu page.  r9-r11 showed
     the old per-page value bar ('预览 <页面名> <当前值>') on pages 2/3/4/5/7 (e.g. 工具与系统) and only switched
     to the LUT tabs after one MENU press.  r12: the draw always goes to dr_lutpk and the key stub routes every
     non-LEFT peek key to io_pk_lut (LEFT still exits Peek; MENU toggles the tab; UP/DOWN change film;
     RIGHT/SET steps strength).  The old per-page Peek (incl. the Page 2 Row 4 Synchro-Scan UP/DOWN shortcut
     inside Peek) is gone - Synchro Scan itself is unchanged in the normal menu.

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
import g95_pad_ref_scan as PADS

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v10_0_zh_r12")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
OUT_FONT = os.path.join(OUT_DIR, "G95FONT.BIN")                      # r10: second SD file (the font)
PLUGIN_LOAD = V99.PLUGIN_LOAD
HOLD_SCANS, SW30_MASK, MUTE_MASK = V99.HOLD_SCANS, V99.SW30_MASK, V99.MUTE_MASK
TOUCH_SITE, TOUCH_ORIG, TOUCH_TARGET = V99.TOUCH_SITE, V99.TOUCH_ORIG, V99.TOUCH_TARGET
C4K_TBL1_VA, C4K_TBL2_VA = V99.C4K_TBL1_VA, V99.C4K_TBL2_VA
CAM_MODE_VA, REC_STATE_VA = V99.CAM_MODE_VA, V99.REC_STATE_VA
DCACHE_CLEAN_INV = V99.DCACHE_CLEAN_INV
CAP_ASP_SITE, CAP_ASP_ORIG, CAP_ASP_OG43 = V99.CAP_ASP_SITE, V99.CAP_ASP_ORIG, V99.CAP_ASP_OG43
CAP_WIN_SITE, CAP_WIN_STOCK, CAP_WIN_OG43, CAP_WIN_C4K = (
    V99.CAP_WIN_SITE, V99.CAP_WIN_STOCK, V99.CAP_WIN_OG43, V99.CAP_WIN_C4K)
ENC_RES_SITE, ENC_RES_STOCK, ENC_RES_OG43, ENC_RES_C4K = (
    V99.ENC_RES_SITE, V99.ENC_RES_STOCK, V99.ENC_RES_OG43, V99.ENC_RES_C4K)
MENU_ON_VA = V99.MENU_ON_VA
Q23_ROW_VA, Q23_TAG_U32 = V99.Q23_ROW_VA, V99.Q23_TAG_U32
Q23_CLS_STOCK, Q23_ENG_STOCK = V99.Q23_CLS_STOCK, V99.Q23_ENG_STOCK
Q23_CLS_OG43, Q23_ENG_OG43 = V99.Q23_CLS_OG43, V99.Q23_ENG_OG43
Q23_CLS_C4K, Q23_ENG_C4K = V99.Q23_CLS_C4K, V99.Q23_ENG_C4K
AE_SELF_PTR, COL_REC_RED = V99.AE_SELF_PTR, V99.COL_REC_RED
CAMINFO_NVRAM_VA, SHUTTER_BUF_VA = V99.CAMINFO_NVRAM_VA, V99.SHUTTER_BUF_VA
ACRE_TSK, DLY_TSK, CARD_PRESENT_FN = V99.ACRE_TSK, V99.DLY_TSK, V99.CARD_PRESENT_FN
TASK_PTR_ARR, THRD_MAGIC = V99.TASK_PTR_ARR, V99.THRD_MAGIC
MTX_STATE_VA, MTX_TABLE_A_VA, MTX_TABLE_B_VA = V99.MTX_STATE_VA, V99.MTX_TABLE_A_VA, V99.MTX_TABLE_B_VA
NIGHT_ORIG_VA, NIGHT_SAVED_VA = V99.NIGHT_ORIG_VA, V99.NIGHT_SAVED_VA
AE_ENTRY_VA, AE_FLASH1_VA, AE_FLASH2_VA = V99.AE_ENTRY_VA, V99.AE_FLASH1_VA, V99.AE_FLASH2_VA
PRESETS_VA, PRE_CAP_VA, PRE_SCROLL_VA, PRE_SEL_VA = (
    V99.PRESETS_VA, V99.PRE_CAP_VA, V99.PRE_SCROLL_VA, V99.PRE_SEL_VA)
MAX_PRESETS, CFG_BYTES, CFG_VER = V99.MAX_PRESETS, V99.CFG_BYTES, V99.CFG_VER
BG_CTSK_VA, BG_TASK_ID_VA, BG_SAVES_VA, BG_LAST_KEY_VA = (
    V99.BG_CTSK_VA, V99.BG_TASK_ID_VA, V99.BG_SAVES_VA, V99.BG_LAST_KEY_VA)
BG_CFG_GEN_VA, BG_SAVED_GEN_VA, BG_UI_REQ_GEN_VA, BG_UI_SEEN_GEN_VA = (
    V99.BG_CFG_GEN_VA, V99.BG_SAVED_GEN_VA, V99.BG_UI_REQ_GEN_VA, V99.BG_UI_SEEN_GEN_VA)
BG_SESSION_DIRTY_VA = V99.BG_SESSION_DIRTY_VA
BG_STACK_VA, BG_STACK_SIZE = V99.BG_STACK_VA, V99.BG_STACK_SIZE
WORK_LUT_VA, LUT2_TMP_VA, STOCK_BUF_VA = V99.WORK_LUT_VA, V99.LUT2_TMP_VA, V99.STOCK_BUF_VA
S_BG_TID, S_BG_TICKS, S_BG_SAVES = V99.S_BG_TID, V99.S_BG_TICKS, V99.S_BG_SAVES
KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = V99.KEY_SITE, V99.KEY_ORIG, V99.KEY_TARGET, V99.KEY_STATE
FUNNEL_SITE, FUNNEL_ORIG, FUNNEL_CONT, SCREEN_CTX, EGL_WAIT_CLIENT = (
    V99.FUNNEL_SITE, V99.FUNNEL_ORIG, V99.FUNNEL_CONT, V99.SCREEN_CTX, V99.EGL_WAIT_CLIENT)
LIVE_HOOK, LIVE_ORIG, LIVE_STALE = V99.LIVE_HOOK, V99.LIVE_ORIG, V99.LIVE_STALE
STILL_HOOK, STILL_ORIG, STILL_STALE, LUT_ORIG_RT = (
    V99.STILL_HOOK, V99.STILL_ORIG, V99.STILL_STALE, V99.LUT_ORIG_RT)
VIS_SITE, VIS_ORIG, VIS_APPLY, VIS_REAPPLY, LOCK13_ACQ, LOCK13_REL = (
    V99.VIS_SITE, V99.VIS_ORIG, V99.VIS_APPLY, V99.VIS_REAPPLY, V99.LOCK13_ACQ, V99.LOCK13_REL)
REC_LIMIT_SITE, REC_LIMIT_ORIG, REC_LIMIT_PATCH = (
    V99.REC_LIMIT_SITE, V99.REC_LIMIT_ORIG, V99.REC_LIMIT_PATCH)
FS_PARSE, FS_OPEN, FS_READ, FS_WRITE, FS_CLOSE, FS_FLUSH, DCACHE_CLEAN = (
    V99.FS_PARSE, V99.FS_OPEN, V99.FS_READ, V99.FS_WRITE, V99.FS_CLOSE, V99.FS_FLUSH, V99.DCACHE_CLEAN)
LOWBUF, GUARD_VA, STATE_VA = V99.LOWBUF, V99.GUARD_VA, V99.STATE_VA

# ---- New v10.0 Verified Firmware Addresses ----
M60_ROW_LINK = 0x045EE6B8                                         # Stock MP4 FHD 28M 60p/50p (w1=1 MP4+AAC)
M60_ROW_VA = A.program_link_to_runtime(M60_ROW_LINK)              # 0x8446E6B8
M60_TAG_U32 = 0x0030364D                                          # "M60\0"
M60_PROFILES = (
    # (br_bps, w7_alli, eng_ntsc, eng_pal)
    (28_000_000,  0, 0x44, 0x45),                                 # 0: stock M60 28M IPB
    (50_000_000,  0, 0x40, 0x41),                                 # 1: AA 50M IPB
    (100_000_000, 0, 0x3E, 0x3F),                                 # 2: AG 100M IPB
    (200_000_000, 1, 0x3C, 0x3D),                                 # 3: AM 200M ALL-Intra
)

SSCAN_SITE_LINK = 0x04216FB8                                      # bl #0x04216ece inside 0x04216f92 (Tv->lines)
SSCAN_TARGET_LINK = 0x04216ECE                                    # ns -> integration lines (Unicorn-verified!)
SSCAN_SITE = A.program_link_to_runtime(SSCAN_SITE_LINK)
SSCAN_TARGET = A.program_link_to_runtime(SSCAN_TARGET_LINK)
SSCAN_ORIG = 0xFF89F7FF                                           # exact 4-byte LE Thumb-2 `bl #0x04216ece`
CAP_REC_VA = 0x06395F08                                           # active mode capability record (+0=mode, +2=CV flag)

# Relocated runtime-generated 9x9x9 identity LUT (2,916 B in verified 0xFF-pad RAM; frees 2,916 B in .BIN!)
ID_LUT_VA = A.program_link_to_runtime(0x04942000)                 # 0x847C2000..0x847C2B64 (clear of GUARD & NIGHT_ORIG)
# ---- r10: external font in the unused LOWER half of the program image's 0xFF pad ----
# The pad (all 0xFF in 03_program.bin) starts at file 0x922000 and ends at the bridge (file 0x940000).
# This project has used its upper 192 KiB (bridge / payload / state / plugin) on hardware since
# 2026-12-08. g95_pad_ref_scan.py proves that no firmware code or data references the lower 120 KiB.
PAD_FILE_OFF = 0x04922000 - A.PROGRAM_LINK_BASE                    # asserted against the image in main()
PAD_LO_VA = A.program_link_to_runtime(A.PROGRAM_LINK_BASE + PAD_FILE_OFF)
PAD_HI_VA = A.LOADER_BRIDGE_RT                                    # 0x847C0000
FONT_SLOT_BYTES = 0x9000                                          # top-aligned slot directly below the bridge
FONT_VA = PAD_HI_VA - FONT_SLOT_BYTES                             # 0x847B7000
FONT_TAG_VA = FONT_VA + 0x8F70                                    # r12: 16 B tag above the 255 x 144 B glyph table (ids 0..254)
# Four-char tags as little-endian u32, always derived from the bytes (never hand-typed: a hand-typed
# 'G95F' = 0x46393547 was caught by the r10 simulator and would have refused every install on the camera).
FONT_MAGIC = int.from_bytes(b"G95F", "little")                    # file magic
FONT_TAG_MAGIC = int.from_bytes(b"NVF1", "little")                # slot-tail tag written after a verified load
FONT_LOG_MAGIC = int.from_bytes(b"FNTE", "little")                # diagnostic record magic
FONT_HDR_BYTES = 0x20
PATH_FONT = b"A:\\G95FONT.BIN\x00"
PATH_FONTLOG = b"A:\\G95FONT.LOG\x00"
FONT_BYTES = FONT_NGLYPHS = FONT_CRC32 = FONT_FILE_BYTES = 0      # filled in main() once the font is built

STATE_MAGIC = 0x4E564137                                          # 'NVA7' (r10: external font + bug3)
CFG_MAGIC, CFG_XOR, STATE_BYTES, PATH_LUTS = V99.CFG_MAGIC, V99.CFG_XOR, V99.STATE_BYTES, V99.PATH_LUTS
S_TRIG, S_HOLD, S_REPLAY, S_REPLAY_KEY, S_PREV_RAW, S_VIS_HITS, S_HOME_ROW = (
    V99.S_TRIG, V99.S_HOLD, V99.S_REPLAY, V99.S_REPLAY_KEY, V99.S_PREV_RAW,
    V99.S_VIS_HITS, V99.S_HOME_ROW)
S_PRE_RET_B, S_TEST_STEP_B, S_TEST_TAKEN_B, S_EXT_LUTS_B = (
    V99.S_PRE_RET_B, V99.S_TEST_STEP_B, V99.S_TEST_TAKEN_B, V99.S_EXT_LUTS_B)
S_LUT2_FILM_B, S_LUT2_STR_B, S_PICK_TGT_B, S_OVL_GUIDE_B, S_OVL_SAFE_B = (
    V99.S_LUT2_FILM_B, V99.S_LUT2_STR_B, V99.S_PICK_TGT_B, V99.S_OVL_GUIDE_B, V99.S_OVL_SAFE_B)
S_NIGHT_LVL_B, S_AE_MINSS_B, S_AE_ISO_B, S_OVL_REC_B, S_VID_MODE_B = (
    V99.S_NIGHT_LVL_B, V99.S_AE_MINSS_B, V99.S_AE_ISO_B, V99.S_OVL_REC_B, V99.S_VID_MODE_B)
# v10.0-r2 state offset fix: 0xED..0xEF are S_NIGHT_LVL_B / S_AE_MINSS_B / S_AE_ISO_B!
# 0xCC..0xEA has been free since v7.3 moved S_PRESETS to external PRESETS_VA (0x847C3E00).
S_FHD_MODE_B = 0xCC                                               # 0=28M, 1=50M, 2=100M, 3=200M ALL-I (cold-boot 0)
S_SSCAN_IDX_B = 0xCD                                              # 0=OFF, 1..23=SSCAN_ENTRIES (cold-boot 0)
S_PEEK_B = 0xCE                                                   # 0=full menu, 1=DISP. full-screen live preview
S_LUT_TAB_B = 0xCF                                                # 0=single LUT tab, 1=dual LUT stack tab (r6)
S_PK_ORIG_ON = 0xD0                                               # u32 backup of S_LUT_ON (r8 preview sandbox)
S_PK_ORIG_FILM = 0xD4                                             # u32 backup of S_FILM
S_PK_ORIG_STR = 0xD8                                              # u32 backup of S_STRENGTH
S_PK_ORIG_L2 = 0xDC                                               # u16 backup of LUT2_FILM_B/LUT2_STR_B pair
S_PK_MB_SAVE = 0xE0                                               # u32 (r9) snapshot of shared key mailbox 0x03EA9210 before FCE4
KEY_MAILBOX_VA = 0x03EA9000                                       # r9: shared input mailbox written by FCE4 (@0x04270200 literal)
KEY_MIRROR_VA = KEY_MAILBOX_VA + 0x210                            # r9: raw button word written by FCE4 @0x04270080
_STATE_BYTES_V100 = {
    "S_FHD_MODE_B": S_FHD_MODE_B, "S_SSCAN_IDX_B": S_SSCAN_IDX_B, "S_PEEK_B": S_PEEK_B,
    "S_LUT_TAB_B": S_LUT_TAB_B,
    "S_PK_ORIG_ON": S_PK_ORIG_ON, "S_PK_ORIG_FILM": S_PK_ORIG_FILM,
    "S_PK_ORIG_STR": S_PK_ORIG_STR, "S_PK_ORIG_L2": S_PK_ORIG_L2,
    "S_PK_MB_SAVE": S_PK_MB_SAVE,
    "S_OVL_REC_B": S_OVL_REC_B, "S_VID_MODE_B": S_VID_MODE_B,
    "S_NIGHT_LVL_B": S_NIGHT_LVL_B, "S_AE_MINSS_B": S_AE_MINSS_B, "S_AE_ISO_B": S_AE_ISO_B,
}
assert len(set(_STATE_BYTES_V100.values())) == len(_STATE_BYTES_V100), f"STATE_VA byte overlap: {_STATE_BYTES_V100}"
assert all(0 <= v < 0x100 for v in _STATE_BYTES_V100.values()), _STATE_BYTES_V100

# 24 curated Synchro Scan shutter frequencies (strictly monotonic, 0.1 Hz steps around 50/60 Hz mains)
SSCAN_ENTRIES: list[tuple[str, int]] = [
    ("已关闭", 0),
    ("1/49.8s", round(1_000_000_000 / 49.8)),
    ("1/49.9s", round(1_000_000_000 / 49.9)),
    ("1/50.0s", round(1_000_000_000 / 50.0)),
    ("1/50.1s", round(1_000_000_000 / 50.1)),
    ("1/50.2s", round(1_000_000_000 / 50.2)),
    ("1/50.3s", round(1_000_000_000 / 50.3)),
    ("1/50.5s", round(1_000_000_000 / 50.5)),
    ("1/59.8s", round(1_000_000_000 / 59.8)),
    ("1/59.9s", round(1_000_000_000 / 59.9)),
    ("1/60.0s", round(1_000_000_000 / 60.0)),
    ("1/60.1s", round(1_000_000_000 / 60.1)),
    ("1/60.2s", round(1_000_000_000 / 60.2)),
    ("1/60.3s", round(1_000_000_000 / 60.3)),
    ("1/60.5s", round(1_000_000_000 / 60.5)),
    ("1/75s",   round(1_000_000_000 / 75.0)),
    ("1/100s",  round(1_000_000_000 / 100.0)),
    ("1/100.3s", round(1_000_000_000 / 100.3)),
    ("1/100.5s", round(1_000_000_000 / 100.5)),
    ("1/120s",  round(1_000_000_000 / 120.0)),
    ("1/120.3s", round(1_000_000_000 / 120.3)),
    ("1/144s",  round(1_000_000_000 / 144.0)),
    ("1/200s",  round(1_000_000_000 / 200.0)),
    ("1/240s",  round(1_000_000_000 / 240.0)),
]
SSCAN_COUNT = len(SSCAN_ENTRIES)                                  # 24

# ---- v10.0 Expanded Section Layout (no embedded ID_LUT -> ~2.8 KiB fresh headroom!) ----
_cur = 0x0020


def _alloc(sz: int) -> tuple[int, int]:
    global _cur
    off = _cur
    _cur += sz
    return off, sz


INST_OFF, INST_MAX = _alloc(0x0400)                               # 1,024 B
FS_WRITE_OFF, FS_WRITE_MAX = _alloc(0x0058)                       # 88 B
CFG_READ_OFF, CFG_READ_MAX = _alloc(0x0070)                       # 112 B
SYNC_OFF, SYNC_MAX = _alloc(0x0140)                               # 320 B (+SSCAN_SITE +ID_LUT_VA)
HELPER_OFF, HELPER_MAX = _alloc(0x0020)                           # 32 B
PATHS_OFF, PATHS_MAX = _alloc(0x0040)                             # 64 B
TRAMP_OFF, TRAMP_MAX = _alloc(0x0028)                             # 40 B
SWAP_OFF, SWAP_MAX = _alloc(0x04E0)                               # 1,248 B
TEXT_OFF, TEXT_MAX = _alloc(0x0090)                               # 144 B
TOGGLE_OFF, TOGGLE_MAX = _alloc(0x0070)                           # 112 B
FMT_U32_OFF, FMT_U32_MAX = _alloc(0x0060)                         # 96 B
DRAW_OFF, DRAW_MAX = _alloc(0x19A0)                               # 6,608 B (+r6 two-tab LUT Peek)
BG_TASK_OFF, BG_TASK_MAX = _alloc(0x0180)                         # 384 B
REDRAW_OFF, REDRAW_MAX = _alloc(0x00D0)                           # 208 B
ERASE_OFF, ERASE_MAX = _alloc(0x00E0)                             # 224 B
VID_APPLY_OFF, VID_APPLY_MAX = _alloc(0x02CC)                     # 716 B (+Stage 7 M60 28/50/100/200M; 36 B moved to KEY_STUB)
TOUCH_HOOK_OFF, TOUCH_HOOK_MAX = _alloc(0x0028)                   # 40 B (8 B moved to KEY_STUB)
SSCAN_HOOK_OFF, SSCAN_HOOK_MAX = _alloc(0x00B0)                   # 176 B (Cortex-A9-safe, no UDIV)
IDGEN_OFF, IDGEN_MAX = _alloc(0x0070)                             # 112 B (runtime identity LUT builder)
AE_NIGHT_OFF, AE_NIGHT_MAX = _alloc(0x01B0)                       # 432 B
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = _alloc(0x0018)                   # 24 B (8 B moved to KEY_STUB)
STILL_TRAMP_OFF, STILL_TRAMP_MAX = _alloc(0x0018)                 # 24 B (8 B moved to KEY_STUB)
LUT_STUB_OFF, LUT_STUB_MAX = _alloc(0x0460)                       # 1,120 B
KEY_STUB_OFF, KEY_STUB_MAX = _alloc(0x0C4C)                       # 3,148 B (r8 3,088 + 60 B: r9 mailbox snapshot/restore + dual-STR guard)
VIS_HOOK_OFF, VIS_HOOK_MAX = _alloc(0x0050)                       # 80 B
VIS_REAP_OFF, VIS_REAP_MAX = _alloc(0x0040)                       # 64 B
LUT_READ_OFF, LUT_READ_MAX = _alloc(0x00F0)                       # 240 B
WIDTH_OFF, WIDTH_MAX = _alloc(0x0100)                             # 256 B
DATA_OFF, DATA_MAX = _alloc(0x1C10)                               # 7,216 B
# r10: the embedded font block (0x8F80) becomes the font loader block + free reserve. FONT_MAX stays
# the glyph-budget constant of the whole chain (254 x 144 B); no font bytes live in the image any more.
FONT_READ_OFF, FONT_READ_MAX = _alloc(0x0600)                     # r11 font loader block (chunked read needs room) + path strings
FONT_CODE_MAX = 0x0540                                           # code must end before the path strings
FONT_OFF = FONT_READ_OFF                                         # chain compatibility only (no font bytes here)
FONT_MAX = 0x8F80                                                # 36,736 B glyph budget (254 x 144 B)
LUT_READ2_OFF, LUT_READ2_MAX = _alloc(0x0160)                     # r11 chunked LUT pack loader (moved here from the 0x40F0 slot)
RESERVE_OFF, RESERVE_MAX = _alloc(0x8F80 - 0x0600 - 0x0160)       # r11 free space for new features (stays zero)
TABLE_BYTES, FILM_COUNT, SECTION_BYTES = V99.TABLE_BYTES, V99.FILM_COUNT, V99.SECTION_BYTES
FILMS_OFF = _cur                                                  # unchanged vs r9: every block keeps its r9 address
PLUGIN_SIZE = FILMS_OFF + FILM_COUNT * TABLE_BYTES                # <= 0x20000 (131,072 B)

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
IDGEN_VA = PLUGIN_LOAD + IDGEN_OFF
AE_NIGHT_VA = PLUGIN_LOAD + AE_NIGHT_OFF
LIVE_TRAMP_VA = PLUGIN_LOAD + LIVE_TRAMP_OFF
STILL_TRAMP_VA = PLUGIN_LOAD + STILL_TRAMP_OFF
LUT_STUB_VA = PLUGIN_LOAD + LUT_STUB_OFF
KEY_STUB_VA = PLUGIN_LOAD + KEY_STUB_OFF
VIS_HOOK_VA = PLUGIN_LOAD + VIS_HOOK_OFF
VIS_REAP_VA = PLUGIN_LOAD + VIS_REAP_OFF
LUT_READ_VA = PLUGIN_LOAD + LUT_READ2_OFF                       # r11: chunked loader in the reserve (old 0x40F0 slot stays zero)
WIDTH_VA = PLUGIN_LOAD + WIDTH_OFF
DATA_VA = PLUGIN_LOAD + DATA_OFF
FONT_READ_VA = PLUGIN_LOAD + FONT_READ_OFF
UNHOOK_OFF_IN_BLOCK = 0x0400                                   # r11: second entry point inside the font block window (loader room 0x400)
UNHOOK_MAX = FONT_CODE_MAX - UNHOOK_OFF_IN_BLOCK               # ends before the two path strings
FONT_UNHOOK_VA = FONT_READ_VA + UNHOOK_OFF_IN_BLOCK
PATH_FONT_VA = FONT_READ_VA + 0x0540
PATH_FONTLOG_VA = FONT_READ_VA + 0x0550
FILMS_VA = PLUGIN_LOAD + FILMS_OFF
VIEW_W, VIEW_H, PANEL_STRIDE, ERASE_BYTES, FTR_TXT_Y = (
    V99.VIEW_W, V99.VIEW_H, V99.PANEL_STRIDE, V99.ERASE_BYTES, V99.FTR_TXT_Y)

# ---- v10.0 String Overrides (strictly <= 254 glyphs, max right-card line width <= 240 px!) ----
# Reclaims 2 rare single-use glyphs ('在' -> '进', '空' -> '未保存') to add '览' (预览) & '闪' (频闪).
V100_STRINGS: dict[str, str] = {
    **V99.POLISHED_HELP,
    "about_v": "NOVA V10.0",
    "ht4_0": "NOVA V10.0",
    "pi_e_l2": "进胶片或视频页",
    "pi_empty": "未保存",
    # Row labels & values
    "v0": "FHD 码率",
    "v3": "Cinema 4K",
    "r0": "原厂 28M",
    "r1": "FHD 50M",
    "r2": "FHD 100M",
    "r3": "200M ALL-I",
    "st_native": "原厂可用",
    # Footers (all comfortably < 680 px so they never overlap '已自动保存' at x=716!)
    "ftr_home": "上下 选  右/SET 进  DISP 预览  左 关",
    "ftr_sub":  "上下 选  右/SET 调  DISP 预览  左 返",
    "ftr_pick": "上下 切换  DISP 预览  左 返  快门 关",
    # Peek (DISP. full-screen live preview) strings
    "pk_tag":      "预览",
    "tab_single":  "单 LUT",
    "tab_dual":    "双 LUT",
    "pk_hint_lut": "MENU 切换  上下 换胶片  右 调强度  左/DISP 返回",
    "pk_main":     "主:",
    "pk_stack":    "叠:",
    "pk_ftr_ss":   "上下/右 微调  DISP/左 返回菜单  快门 关",
    "pk_ftr_sub":  "上下 选  右/SET 调节  DISP/左 返回菜单",
    # Updated right-hand help cards
    "hh1_2": "按 DISP 全屏预览",
    "hh2_0": "FHD 高码率与 4:3",
    "hh2_1": "C4K 与同步扫描",
    "hh2_2": "解 29:59 录制时限",
    "hf0_0": "取景按 DISP 预览",
    "hf0_1": "单/双 LUT 预览",
    "hf0_2": "关闭回原厂色彩",
    "hf1_1": "取景按 DISP 预览",
    "hf1_2": "可用卡上外置 LUT",
    "hf2_2": "DISP 预览按右调",
    "hf3_1": "DISP 双 LUT 预览",
    "hf3_2": "可选关闭或叠胶片",
    "hf4_1": "20%-50% 微调风格",
    "hf4_2": "DISP 预览按右调",
    "hv0_0": "选 FHD 60p MP4 录",
    "hv0_1": "可选 50/100/200M",
    "hv0_2": "200M 用 V60 卡",
    "hv4_0": "微调快门防频闪",
    "hv4_1": "视频 M/S 档可用",
    "hv4_2": "按 DISP 全屏查看",
    "he0_0": "M档自动 ISO 下",
    "he0_1": "原厂已可调补偿",
    "he0_2": "不用重复开启",
}


def build_v100_strings_and_font() -> tuple[bytes, bytes, bytes, dict[str, int], int, dict[str, int], dict[str, str]]:
    """Build v10.0 strings, pointer tables, 24px AA font, and sscan_ns_tab."""
    str_src = inspect.getsource(V81.build_v81_strings_and_font)
    end_anchor = '    for i, (l0, l1, l2) in enumerate(film24_help):'
    assert end_anchor in str_src
    inject = (
        '    raw_strings.update(V100_STRINGS)\n'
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
        ptr_anchor + '\n    add_ptrs("sscan_ptrs", [f"ss_{i}" for i in range(SSCAN_COUNT)])',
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


def build_idgen_v100(sym: dict[str, int]) -> bytes:
    """Generate the byte-exact packed 9x9x9 identity LUT into ID_LUT_VA using sym['grid_to_hw']."""
    # Verify grid_to_hw matches LSEL.pack_logical(COMP.identity()) order ((iy*9+icb)*9+icr)
    g2h = V70.build_grid_to_hw_table()
    assert len(g2h) == 729
    # In Python, build reference from g2h and verify identical to LSEL.pack_logical(COMP.identity())
    ref = bytearray(TABLE_BYTES)
    idx = 0
    for iy in range(9):
        a = 63 if iy == 8 else iy * 8
        for icb in range(9):
            b = 63 if icb == 8 else icb * 8
            for icr in range(9):
                c = 63 if icr == 8 else icr * 8
                struct.pack_into("<HH", ref, g2h[idx] * 4, a, c | (b << 6))
                idx += 1
    assert bytes(ref) == LSEL.pack_logical(COMP.identity()), "grid_to_hw mismatch!"

    src = [
        "push {r4-r10, lr}",
        *S.mm("r4", ID_LUT_VA),
        *S.mm("r5", sym["grid_to_hw"]),
        "movs r6, #0",                                            # iy = 0..8
        "ig_y:",
        "lsls r0, r6, #3", "cmp r6, #8", "bne ig_yok", "movs r0, #63",
        "ig_yok:",
        "movs r7, #0",                                            # icb = 0..8
        "ig_b:",
        "lsls r1, r7, #3", "cmp r7, #8", "bne ig_bok", "movs r1, #63",
        "ig_bok:",
        "lsls r8, r1, #6",                                        # b << 6
        "movs r9, #0",                                            # icr = 0..8
        "ig_r:",
        "lsl.w r2, r9, #3", "cmp r9, #8", "bne ig_rok", "movs r2, #63",
        "ig_rok:",
        "orr.w r2, r2, r8",                                       # bc = c | (b << 6)
        "orr.w r2, r0, r2, lsl #16",                              # packed u32 (a | (bc << 16))
        "ldrh r3, [r5], #2",                                      # hw_idx
        "str.w r2, [r4, r3, lsl #2]",
        "add.w r9, r9, #1", "cmp r9, #9", "blo ig_r",
        "adds r7, #1", "cmp r7, #9", "blo ig_b",
        "adds r6, #1", "cmp r6, #9", "blo ig_y",
        "pop {r4-r10, pc}",
    ]
    return S.assemble(src, IDGEN_VA, "idgen_v100")


def build_sscan_hook_v100(sym: dict[str, int]) -> bytes:
    """Synchro Scan hook at SSCAN_SITE (0x04216FB8: bl 0x04216ECE). Pure Cortex-A9-safe Thumb-2 (NO UDIV!)."""
    src = [
        # Fast-path guard using ONLY caller-saved r2, r3, r12 (preserves r0=ns, r1=timing, r4, r5=Tv!)
        *S.mm("r3", STATE_VA),
        "ldr r2, [r3, #%d]" % V2.S_MAGIC, *S.mm("r12", STATE_MAGIC),
        "cmp r2, r12", "bne ss_orig",
        "ldrb r2, [r3, #%d]" % S_SSCAN_IDX_B,
        "cmp r2, #0", "beq ss_orig",
        "cmp r2, #%d" % SSCAN_COUNT, "bhs ss_orig",
        *S.mm("r3", CAM_MODE_VA), "ldr r3, [r3]",
        "cmp r3, #1", "bne ss_orig",
        "cmp.w r5, #0xa00", "bge ss_orig",                        # ignore ultra-fast Tv >= 1/1024s
        *S.mm("r3", CAP_REC_VA),
        "ldrb.w r12, [r3, #2]", "cmp r12, #1", "bne ss_orig",     # Creative Video ONLY
        "ldrb.w r12, [r3, #0]",
        "cmp r12, #0x11", "beq ss_go",                            # S mode
        "cmp r12, #0x12", "bne ss_orig",                          # M mode
        "ss_go:",
        "push {r4, lr}",
        "mov r4, r1",                                             # preserve timing struct ptr
        *S.mm("r3", sym["sscan_ns_tab"]),
        "ldr.w r0, [r3, r2, lsl #2]",                             # exact ns override
        *S.mm("r12", SSCAN_TARGET | 1), "blx r12",
        # Safe 1-frame clamp: k <= r0 <= vd - mg (never extends frame duration!)
        "ldrh r1, [r4, #0x12]",                                   # k
        "ldrh r2, [r4, #0x04]",                                   # vd
        "ldrh r3, [r4, #0x0c]",                                   # mg
        "cmp r0, r1", "bhs ss_c1", "mov r0, r1",
        "ss_c1:",
        "add.w r12, r3, r1", "cmp r2, r12", "bls ss_ret",
        "subs r2, r2, r3",                                        # max_lines = vd - mg
        "cmp r0, r2", "bls ss_ret", "mov r0, r2",
        "ss_ret:",
        "pop {r4, pc}",
        "ss_orig:",
        *S.mm("r12", SSCAN_TARGET | 1), "bx r12",
    ]
    return S.assemble(src, SSCAN_HOOK_VA, "sscan_hook_v100")


def build_sync_v100() -> bytes:
    """SMP cache sync: v9.6 + SSCAN_SITE + runtime ID_LUT_VA."""
    src_text = inspect.getsource(V40.build_sync_v40)
    old = "(KEY_SITE & ~0x3F, 0x80)"
    new = "(KEY_SITE & ~0x3F, 0x100), (SSCAN_SITE & ~0x3F, 0x80), (ID_LUT_VA, 0xC00)"
    assert old in src_text
    src_text = src_text.replace(old, new, 1)
    ns = dict(globals())
    ns["UI_HOOK"], ns["EVENT_HOOK"] = V40.UI_HOOK, V40.EVENT_HOOK
    exec(src_text, ns)
    return ns["build_sync_v40"]()


def build_font_file_v110(font_bytes: bytes) -> bytes:
    """A:\\G95FONT.BIN = 32 B header + font payload.
    header: 'G95F', version 1, payload length, glyph count, CRC32(payload), CRC32 again (tag), 8 B zero."""
    crc = zlib.crc32(font_bytes) & 0xFFFFFFFF
    return struct.pack("<4sIIIII8x", b"G95F", 1, len(font_bytes), len(font_bytes) // 144, crc, crc) + font_bytes


def build_font_read_v110() -> bytes:
    """r11: load A:\\G95FONT.BIN into the lower-pad font slot. Fail-closed, preserves r4-r11.
    Returns r0 = 1 only when FONT_VA..+FONT_BYTES holds the verified font and the slot-tail tag is set;
    r0 = 0 otherwise, after writing a 32 B diagnostic record to A:\\G95FONT.LOG:
      [0]'FNTE' [4]reason [8]detail address / claimed CRC [12]detail word / computed CRC
      [16]word at PAD_LO_VA  [20]word below the slot  [24]old slot tag  [28]0
    reasons: 1 lower pad is not the untouched 0xFF image pad, 2 file missing, 3 header invalid,
             4 payload chunk read failed/short, 5 CRC mismatch. Cortex-A9-safe Thumb-2, no UDIV.
    r11 fix: the payload is read with FS_READ into LOWBUF (0x0639A140, < 0x10000000 and 8-byte aligned
    -> the firmware's bounce-buffer path) in 0x148 B chunks and copied into FONT_VA with CPU loads/stores.
    r10 read the payload straight into FONT_VA (>= 0x10000000): the firmware hands such buffers to the
    media driver, which returns success + full count but delivers NOTHING on hardware (probe18/19;
    incident_2026-12-19_r10_font_highbuf_fs_read.json)."""
    assert FONT_BYTES and FONT_NGLYPHS and FONT_CRC32 and FONT_FILE_BYTES
    assert FONT_BYTES + 0x10 <= FONT_MAX and FONT_VA + FONT_SLOT_BYTES == PAD_HI_VA
    assert PAD_LO_VA < FONT_VA and FONT_VA + FONT_BYTES <= FONT_TAG_VA
    src = [
        "push {r4-r8, lr}", "sub sp, #0x40",
        # (1) the whole lower pad below the font slot must still be the untouched 0xFF image pad
        *S.mm("r4", PAD_LO_VA), *S.mm("r5", FONT_VA),
        "fr_pad:", "ldr r0, [r4], #4", "cmn r0, #1", "bne fr_e_pad", "cmp r4, r5", "blo fr_pad",
        # (2) open A:\\G95FONT.BIN (same FS call pattern as the hardware-proven LUT pack read)
        *S.mm("r0", PATH_FONT_VA), "add r1, sp, #0x20", "add r2, sp, #0x24",
        f"bl #{FS_PARSE:#x}", "cmp r0, #0", "bne fr_e_open",
        "movs r0, #2", "str r0, [sp]", "movs r0, #0", "str r0, [sp, #4]",
        "ldr r0, [sp, #0x20]", "add r1, sp, #0x08", "ldr r2, [sp, #0x24]", "movs r3, #2",
        f"bl #{FS_OPEN:#x}", "cmp r0, #0", "bne fr_e_open",
        # (3) 32 B header into LOWBUF (low address -> bounce-buffer path)
        "movs r0, #0", "str r0, [sp]", "str r0, [sp, #4]",
        "ldr r0, [sp, #0x08]", *S.mm("r1", LOWBUF), "movs r2, #%d" % FONT_HDR_BYTES, "add r3, sp, #0x0c",
        f"bl #{FS_READ:#x}", "cmp r0, #0", "bne fr_e_hdr",
        "ldr r0, [sp, #0x0c]", "cmp r0, #%d" % FONT_HDR_BYTES, "bne fr_e_hdr",
        *S.mm("r4", LOWBUF),
        "ldr r0, [r4, #0]", *S.mm("r1", FONT_MAGIC), "cmp r0, r1", "bne fr_e_hdr",
        "ldr r0, [r4, #4]", "cmp r0, #1", "bne fr_e_hdr",
        "ldr r0, [r4, #8]", *S.mm("r1", FONT_BYTES), "cmp r0, r1", "bne fr_e_hdr",
        "ldr r0, [r4, #12]", *S.mm("r1", FONT_NGLYPHS), "cmp r0, r1", "bne fr_e_hdr",
        "ldr r7, [r4, #16]",                                    # claimed CRC32
        # (4) payload: 0x148 B chunks -> LOWBUF (bounce path) -> CPU copy into the font slot
        "ldr r6, [sp, #0x08]",                                  # handle
        *S.mm("r4", FONT_VA), *S.mm("r5", FONT_BYTES), "movs r8, #0",
        "fr_rloop:", "cmp r5, #0", "beq fr_rdone",
        "movw r2, #0x148", "cmp r5, r2", "bhs fr_chunk",
        "mov r2, r5",
        "fr_chunk:",
        "movs r0, #0", "str r0, [sp]", "str r0, [sp, #4]",
        "mov r0, r6", *S.mm("r1", LOWBUF), "add r3, sp, #0x0c",
        f"bl #{FS_READ:#x}", "mov r8, r0", "cmp r8, #0", "bne fr_e_read",
        "ldr r3, [sp, #0x0c]",                                  # bytes delivered in this chunk
        "cmp r3, #0", "beq fr_e_read",
        "cmp r3, r5", "bhi fr_e_read",
        "subs r5, r5, r3",                                      # remaining -= count
        *S.mm("r0", LOWBUF),
        "fr_cp:", "ldrb r1, [r0], #1", "strb r1, [r4], #1", "subs r3, #1", "bne fr_cp",
        "b fr_rloop",
        "fr_rdone:",
        "ldr r0, [sp, #0x08]", "movs r1, #0", f"bl #{FS_CLOSE:#x}",
        # (5) bitwise CRC32 (poly 0xEDB88320, reflected, init/final 0xFFFFFFFF == zlib.crc32)
        *S.mm("r4", FONT_VA), *S.mm("r5", FONT_BYTES), "add r5, r4",
        "mvn r6, #0", *S.mm("r8", 0xEDB88320),
        "fr_crc:", "ldrb r0, [r4], #1", "eor.w r6, r6, r0", "movs r1, #8",
        "fr_bit:", "lsrs r2, r6, #1", "bcc fr_bit0", "eor.w r6, r2, r8", "b fr_bitn",
        "fr_bit0:", "mov r6, r2",
        "fr_bitn:", "subs r1, #1", "bne fr_bit",
        "cmp r4, r5", "blo fr_crc",
        "mvn r6, r6", "cmp r6, r7", "bne fr_e_crc",
        # (6) success: tag the slot tail (magic + payload CRC)
        *S.mm("r4", FONT_TAG_VA), *S.mm("r0", FONT_TAG_MAGIC), "str r0, [r4]", "str r6, [r4, #4]",
        "movs r0, #1", "b fr_done",
        # ---- failure paths: r0 = reason, r5 = detail address, r6 = detail word ----
        "fr_e_pad:", "mov r6, r0", "subs r5, r4, #4", "movs r0, #1", "b fr_log",
        "fr_e_open:", "movs r0, #2", "movs r5, #0", "movs r6, #0", "b fr_log",
        "fr_e_hdr:", "ldr r0, [sp, #0x08]", "movs r1, #0", f"bl #{FS_CLOSE:#x}",
        "movs r0, #3", *S.mm("r5", LOWBUF), "ldr r6, [r5]", "b fr_log",
        "fr_e_read:", "ldr r0, [sp, #0x08]", "movs r1, #0", f"bl #{FS_CLOSE:#x}",
        "ldr r5, [sp, #0x0c]", "mov r6, r8", "movs r0, #4", "b fr_log",
        "fr_e_crc:", "mov r5, r7", "movs r0, #5", "b fr_log",
        "fr_log:",
        *S.mm("r4", LOWBUF), *S.mm("r1", FONT_LOG_MAGIC), "str r1, [r4]",
        "str r0, [r4, #4]", "str r5, [r4, #8]", "str r6, [r4, #12]",
        *S.mm("r1", PAD_LO_VA), "ldr r1, [r1]", "str r1, [r4, #16]",
        *S.mm("r1", FONT_VA - 4), "ldr r1, [r1]", "str r1, [r4, #20]",
        *S.mm("r1", FONT_TAG_VA), "ldr r1, [r1]", "str r1, [r4, #24]",
        "movs r1, #0", "str r1, [r4, #28]",
        "mov r0, r4", "movs r1, #32", *S.mm("r2", PATH_FONTLOG_VA), f"bl #{FS_WRITE_VA:#x}",
        "movs r0, #0",
        "fr_done:", "add sp, #0x40", "pop {r4-r8, pc}",
    ]
    code = S.fix_external_bls(
        S.assemble(src, FONT_READ_VA, "font_read_v110"), FONT_READ_VA,
        [FS_PARSE, FS_OPEN, FS_READ, FS_READ, FS_CLOSE, FS_CLOSE, FS_CLOSE, FS_WRITE_VA])
    assert len(code) <= UNHOOK_OFF_IN_BLOCK, (len(code), UNHOOK_OFF_IN_BLOCK)      # room for the unhook entry below
    return code


def build_lut_pack_read_v110(sym: dict[str, int]) -> bytes:
    """r11: load A:\\G95LUTS.BIN (64 B 'G95L' v1 header + 69,984 B 24*2916 tables) into FILMS_VA.
    Returns r0=1 if loaded, r0=0 if absent/invalid (retaining built-in 24 default LUTs safely).
    r11 fix: payload read in 0x148 B chunks into LOWBUF (low + 8-aligned -> bounce path) + CPU copy into
    FILMS_VA; the 24 flag bytes are copied from the header in LOWBUF BEFORE the chunk loop reuses LOWBUF.
    (v5.0's straight FS_READ into FILMS_VA >= 0x10000000 silently delivered nothing on hardware.)"""
    hdr = V50.LUT_PACK_HDR_BYTES
    pay = V50.LUT_PACK_PAYLOAD_BYTES
    src = [
        "push {r4-r8, lr}", "sub sp, #0x40",
        *S.mm("r0", PATH_LUTS_VA), "add r1, sp, #0x20", "add r2, sp, #0x24",
        f"bl #{FS_PARSE:#x}", "cmp r0, #0", "bne lr_fail",
        "movs r0, #2", "str r0, [sp]", "movs r0, #0", "str r0, [sp, #4]",
        "ldr r0, [sp, #0x20]", "add r1, sp, #0x08", "ldr r2, [sp, #0x24]", "movs r3, #2",
        f"bl #{FS_OPEN:#x}", "cmp r0, #0", "bne lr_fail",
        # 64 B header into LOWBUF
        "movs r0, #0", "str r0, [sp]", "str r0, [sp, #4]",
        "ldr r0, [sp, #0x08]", *S.mm("r1", LOWBUF), "movs r2, #%d" % hdr, "add r3, sp, #0x0c",
        f"bl #{FS_READ:#x}", "cmp r0, #0", "bne lr_close_fail",
        "ldr r0, [sp, #0x0c]", "cmp r0, #%d" % hdr, "bne lr_close_fail",
        *S.mm("r4", LOWBUF),
        "ldr r0, [r4, #0]", *S.mm("r1", V50.LUT_PACK_MAGIC), "cmp r0, r1", "bne lr_close_fail",
        "ldr r0, [r4, #4]", "cmp r0, #1", "bne lr_close_fail",
        "ldr r0, [r4, #8]", "cmp r0, #24", "bne lr_close_fail",
        # 24 flags bytes (header + 0x10) into sym['film_flags'] BEFORE the chunk loop overwrites LOWBUF
        "add r6, r4, #0x10", *S.mm("r7", sym["film_flags"]), "movs r0, #24",
        "lr_fl:", "ldrb r1, [r6], #1", "strb r1, [r7], #1", "subs r0, #1", "bne lr_fl",
        # payload: 0x148 B chunks -> LOWBUF -> CPU copy into FILMS_VA
        "ldr r6, [sp, #0x08]",                                  # handle
        *S.mm("r4", FILMS_VA), *S.mm("r5", pay), "movs r8, #0",
        "lr_loop:", "cmp r5, #0", "beq lr_rdone",
        "movw r2, #0x148", "cmp r5, r2", "bhs lr_chunk",
        "mov r2, r5",
        "lr_chunk:",
        "movs r0, #0", "str r0, [sp]", "str r0, [sp, #4]",
        "mov r0, r6", *S.mm("r1", LOWBUF), "add r3, sp, #0x0c",
        f"bl #{FS_READ:#x}", "mov r8, r0", "cmp r8, #0", "bne lr_close_fail",
        "ldr r3, [sp, #0x0c]",
        "cmp r3, #0", "beq lr_close_fail",
        "cmp r3, r5", "bhi lr_close_fail",
        "subs r5, r5, r3",
        *S.mm("r0", LOWBUF),
        "lr_cp:", "ldrb r1, [r0], #1", "strb r1, [r4], #1", "subs r3, #1", "bne lr_cp",
        "b lr_loop",
        "lr_rdone:",
        "ldr r0, [sp, #0x08]", "movs r1, #0", f"bl #{FS_CLOSE:#x}",
        *S.mm("r5", STATE_VA), "movs r0, #1", "strb r0, [r5, #%d]" % S_EXT_LUTS_B,
        "b lr_done",
        "lr_close_fail:",
        "ldr r0, [sp, #0x08]", "movs r1, #0", f"bl #{FS_CLOSE:#x}",
        "lr_fail:", "movs r0, #0",
        "lr_done:", "add sp, #0x40", "pop {r4-r8, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, LUT_READ_VA, "lut_pack_read_v110"),
        LUT_READ_VA, [FS_PARSE, FS_OPEN, FS_READ, FS_READ, FS_CLOSE, FS_CLOSE])


def build_font_unhook_v111() -> bytes:
    """r10 failure path: put all 7 hook sites back to their stock words, then the SMP cache sync.
    Only reachable when the font could not be loaded on a COLD run - i.e. an older plugin was swapped for r10
    without a power cycle and its hooks are still armed.  Without this the old hooks would keep running r10
    code against an empty font slot.  With a pulled battery the words are already stock, so this is a no-op
    plus the same sync every successful install does.  Clobbers r0-r3/r12 only (r4-r11 preserved)."""
    src = ["push {r4-r6, lr}"]
    for site, orig in ((KEY_SITE, KEY_ORIG), (FUNNEL_SITE, FUNNEL_ORIG), (LIVE_HOOK, LIVE_ORIG),
                       (STILL_HOOK, STILL_ORIG), (VIS_SITE, VIS_ORIG), (TOUCH_SITE, TOUCH_ORIG), (SSCAN_SITE, SSCAN_ORIG)):
        src += [*S.mm("r4", site), *S.mm("r1", orig), "str r1, [r4]"]
    src += [*S.mm("r12", SYNC_VA | 1), "blx r12", "pop {r4-r6, pc}"]      # | 1: sync_v100 is Thumb code
    code = S.assemble(src, FONT_UNHOOK_VA, "font_unhook_v111")
    assert len(code) <= UNHOOK_MAX, (len(code), UNHOOK_MAX)
    return code


def build_font_block_v110() -> bytes:
    """The whole font block window as stored in the image: loader, zero gap, unhook entry."""
    return build_font_read_v110().ljust(UNHOOK_OFF_IN_BLOCK, b"\x00") + build_font_unhook_v111()

def build_installer_v100(
    new_key: int, new_fb: int, new_live: int, new_still: int,
    new_vis: int, new_touch: int, new_sscan: int,
) -> bytes:
    """v10.0 Installer: generates ID_LUT_VA, clears S_PEEK_B on warm reload, installs 7th hook SSCAN_SITE."""
    src_text = inspect.getsource(V82.build_installer_v82)
    old_sig = "def build_installer_v82(new_key: int, new_fb: int, new_live: int, new_still: int, new_vis: int) -> bytes:"
    new_sig = (
        "def build_installer_v82(new_key: int, new_fb: int, new_live: int, "
        "new_still: int, new_vis: int, new_touch: int, new_sscan: int) -> bytes:"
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
        '        "h7:",'
    )
    # r10: fail-closed font gate on the COLD path - before STATE_VA is touched or any hook is written.
    # font_read preserves r4-r11, so r5 (STATE_VA) is still valid on the success path.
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
    # font_read returns 0 with nothing installed; whatever an older plugin left armed is taken down first.
    # Its own tail AFTER the shared epilogue: the success path must never fall through into the teardown.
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
    return ns["build_installer_v82"](new_key, new_fb, new_live, new_still, new_vis, new_touch, new_sscan)


def build_bg_task_v100() -> bytes:
    """v10.0 Background Auto-Save Task: fixes V94's silent 'bg_lp' typo -> pauses whenever [REC_STATE_VA] != 0."""
    src_text = inspect.getsource(V82.build_bg_task_v82)
    old = '"cmp r0, #5", "beq bg_loop", "cmp r0, #6", "beq bg_loop",'
    new = '"cmp r0, #0", "bne bg_loop",'
    assert old in src_text, "Missing recording guard anchor in V82 bg_task!"
    src_text = src_text.replace(old, new, 1)
    # v10.0-r8: never auto-save SD while preview sandbox (Peek) is active
    old_peek = '"cmp r8, r1", "beq bg_loop",\n'
    new_peek = '"cmp r8, r1", "beq bg_loop",\n        "ldrb r0, [r5, #%d]" % S_PEEK_B, "cmp r0, #0", "bne bg_loop",\n'
    assert old_peek in src_text, "Missing bg dirty check anchor"
    src_text = src_text.replace(old_peek, new_peek, 1)
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_bg_task_v82"]()


def build_vid_apply_v100() -> bytes:
    """v10.0 Video Apply: v9.6 Stages 1-6 + Stage 7 M60 FHD 28M/50M/100M/200M ALL-Intra (keeps w1=1 MP4+AAC!)."""
    src_text = inspect.getsource(V93.build_vid_apply_v93)
    old_rec = '"cmp r0, #5", "beq vid_done", "cmp r0, #6", "beq vid_done",'
    assert old_rec in src_text, "Missing REC_STATE guard in V93 vid_apply!"
    src_text = src_text.replace(old_rec, '"cmp r0, #0", "bne vid_done",', 1)

    br0, w0, e0a, e0b = M60_PROFILES[0]
    br1, w1, e1a, e1b = M60_PROFILES[1]
    br2, w2, e2a, e2b = M60_PROFILES[2]
    br3, w3, e3a, e3b = M60_PROFILES[3]

    extra = (
        '"c4k_stage:",\n'
        '        "ldrb r3, [r5, #%d]" % S_VID_MODE_B,\n'
        '        "cmp r3, #2", "beq c4k_23",\n'
        '        "movs r1, #5", *S.mm("r2", 1000), "b c4k_ap",\n'
        '        "c4k_23:",\n'
        '        "movs r1, #6", *S.mm("r2", 1001),\n'
        '        "c4k_ap:",\n'
        '        *S.mm("r4", C4K_TBL1_VA),\n'
        '        "ldr r0, [r4, #0x10]", "cmp r0, #0x1000", "bne c4k_t2",\n'
        '        "str r1, [r4, #0x18]", "str r2, [r4, #0x3c]",\n'
        '        "push {r1, r2}", "bic r0, r4, #0x3f", "movs r1, #0x80", "blx r6", "pop {r1, r2}",\n'
        '        "c4k_t2:",\n'
        '        *S.mm("r4", C4K_TBL2_VA),\n'
        '        "ldr r0, [r4, #0x10]", "cmp r0, #0x1000", "bne m60_stage",\n'
        '        "str r1, [r4, #0x18]", "str r2, [r4, #0x3c]",\n'
        '        "bic r0, r4, #0x3f", "movs r1, #0x80", "blx r6",\n'
        '        "m60_stage:",\n'
        '        *S.mm("r4", M60_ROW_VA),\n'
        '        "ldr r0, [r4, #0x34]", *S.mm("r1", M60_TAG_U32), "cmp r0, r1", "bne vid_done",\n'
        '        "ldrb r3, [r5, #%d]" % S_FHD_MODE_B,\n'
        '        "cmp r3, #1", "beq m60_50", "cmp r3, #2", "beq m60_100", "cmp r3, #3", "beq m60_200",\n'
        f'        *S.mm("r1", {br0}), "movs r2, #{w0}", "movs r3, #{e0a}", "mov.w r12, #{e0b}", "b m60_ap",\n'
        '        "m60_50:",\n'
        f'        *S.mm("r1", {br1}), "movs r2, #{w1}", "movs r3, #{e1a}", "mov.w r12, #{e1b}", "b m60_ap",\n'
        '        "m60_100:",\n'
        f'        *S.mm("r1", {br2}), "movs r2, #{w2}", "movs r3, #{e2a}", "mov.w r12, #{e2b}", "b m60_ap",\n'
        '        "m60_200:",\n'
        f'        *S.mm("r1", {br3}), "movs r2, #{w3}", "movs r3, #{e3a}", "mov.w r12, #{e3b}",\n'
        '        "m60_ap:",\n'
        '        "str r1, [r4, #0x18]", "str r2, [r4, #0x1c]",\n'
        '        "str r3, [r4, #0x2c]", "str.w r12, [r4, #0x30]",\n'
        '        "bic r0, r4, #0x3f", "movs r1, #0x80", "blx r6",\n'
        '        "vid_done:",'
    )
    assert '"cmp r0, r1", "bne vid_done",' in src_text
    assert '"cmp r0, r2", "beq vid_done",' in src_text
    assert '"vid_done:",' in src_text
    src_text = (src_text
                .replace('"cmp r0, r1", "bne vid_done",', '"cmp r0, r1", "bne c4k_stage",', 1)
                .replace('"cmp r0, r2", "beq vid_done",', '"cmp r0, r2", "beq c4k_stage",', 1)
                .replace('"vid_done:",', extra, 1))
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_vid_apply_v93"]()


def fix_external_bls_all(code: bytes, base: int, targets: list[int]) -> bytes:
    """Patch every BL (in source order) in a block that contains only external BL calls."""
    out = bytearray(code)
    bls = [addr for addr, _ in S.decoded_bls(code, base)]
    assert len(bls) == len(targets), (hex(base), len(bls), len(targets))
    for addr, tgt in zip(bls, targets):
        enc = S.assemble([f"bl #{tgt:#x}"], addr, "bl fixup")
        assert len(enc) == 4
        out[addr - base:addr - base + 4] = enc
    got = [t for _, t in S.decoded_bls(bytes(out), base)]
    assert got == targets, (hex(base), got, targets)
    return bytes(out)


def build_key_stub_v100() -> bytes:
    """v10.0-r9 Key Handler: locked v9.8 + DISP. Peek + r9 dual-STR guard + shared mailbox Playback flash guard."""
    src_text = inspect.getsource(V82.build_key_stub_v82)

    # 0. v10.0-r9: snapshot the shared raw-key mailbox (FCE4 writes raw buttons to 0x03EA9210)
    #    BEFORE KEY_TARGET; restore it after KEY_TARGET only when menu is open and Playback bit
    #    (KEY_STATE word3 0x20) appeared, so the external display/AVP side never sees Playback.
    old_head = (
        'src = [\n'
        '        "push {r0-r7, lr}",\n'
        '        f"bl #{KEY_TARGET:#x}",'
    )
    new_head = (
        'src = [\n'
        '        "push {r0-r7, lr}",\n'
        '        *S.mm("r6", STATE_VA),\n'
        '        *S.mm("r7", KEY_MIRROR_VA),\n'
        '        "ldr r7, [r7]",\n'
        '        "str r7, [r6, #%d]" % S_PK_MB_SAVE,\n'
        '        f"bl #{KEY_TARGET:#x}",'
    )
    assert old_head in src_text, "Missing key stub head anchor"
    src_text = src_text.replace(old_head, new_head, 1)

    old_flags = (
        '        "ldr r1, [r3, #%d]" % V2.S_FLAGS,\n'
        '        "tst r1, #1", "beq chk_pb_close",'
    )
    new_flags = (
        '        "ldr r1, [r3, #%d]" % V2.S_FLAGS,\n'
        '        "ldr r6, [r4, #0x0c]", "tst r6, #0x20", "beq pb_mb_skip",\n'
        '        "tst r1, #1", "beq pb_mb_skip",\n'
        '        *S.mm("r7", KEY_MIRROR_VA), "ldr r6, [r3, #%d]" % S_PK_MB_SAVE, "str r6, [r7]",\n'
        '        "pb_mb_skip:",\n'
        '        "tst r1, #1", "beq chk_pb_close",'
    )
    assert old_flags in src_text, "Missing key stub flags anchor"
    src_text = src_text.replace(old_flags, new_flags, 1)

    # 1. Exact 3-scan short-press replay (locked v9.8)
    old_replay = (
        '        "movs r2, #6", "str r2, [r3, #%d]" % S_REPLAY, "str r7, [r3, #%d]" % S_REPLAY_KEY,\n'
        '        "mrs r6, cpsr", "cpsid i",\n'
        '        "ldr r2, [r4, #0x0c]", "bic r2, r2, r7", "str r2, [r4, #0x0c]",\n'
        '        "msr cpsr_c, r6",\n'
        '        "cl_replay:",\n'
        '        "ldr r2, [r3, #%d]" % S_REPLAY, "cmp r2, #0", "beq ks_done",\n'
        '        "ldr r7, [r3, #%d]" % S_REPLAY_KEY,\n'
        '        "subs r6, r2, #1", "str r6, [r3, #%d]" % S_REPLAY,\n'
        '        "mrs r6, cpsr", "cpsid i",\n'
        '        "cmp r2, #1", "beq cr_end",\n'
        '        "ldr r2, [r4, #0x00]", "orr r2, r2, r7", "str r2, [r4, #0x00]",\n'
        '        "ldr r2, [r4, #0x04]", "orr r2, r2, r7", "str r2, [r4, #0x04]",\n'
        '        "ldr r2, [r4, #0x08]", "orr r2, r2, r7", "str r2, [r4, #0x08]",\n'
        '        "ldr r2, [r4, #0x0c]", "orr r2, r2, r7", "str r2, [r4, #0x0c]", "b cr_done",\n'
        '        "cr_end:",\n'
        '        "ldr r2, [r4, #0x00]", "bic r2, r2, r7", "str r2, [r4, #0x00]",\n'
        '        "ldr r2, [r4, #0x04]", "bic r2, r2, r7", "str r2, [r4, #0x04]",\n'
        '        "ldr r2, [r4, #0x08]", "bic r2, r2, r7", "str r2, [r4, #0x08]",\n'
        '        "ldr r2, [r4, #0x0c]", "bic r2, r2, r7", "str r2, [r4, #0x0c]",\n'
        '        "cr_done:", "msr cpsr_c, r6", "b ks_done",'
    )
    new_replay = (
        '        "movs r2, #3", "str r2, [r3, #%d]" % S_REPLAY, "str r7, [r3, #%d]" % S_REPLAY_KEY,\n'
        '        "mrs r6, cpsr", "cpsid i",\n'
        '        "ldr r2, [r4, #0x0c]", "bic r2, r2, r7", "str r2, [r4, #0x0c]",\n'
        '        "msr cpsr_c, r6",\n'
        '        "cl_replay:",\n'
        '        "ldr r5, [r3, #%d]" % S_REPLAY, "cmp r5, #0", "beq ks_done",\n'
        '        "ldr r7, [r3, #%d]" % S_REPLAY_KEY,\n'
        '        "subs r6, r5, #1", "str r6, [r3, #%d]" % S_REPLAY,\n'
        '        "mrs r6, cpsr", "cpsid i",\n'
        '        "ldr r2, [r4, #0x00]", "bic r2, r2, r7", "str r2, [r4, #0x00]",\n'
        '        "ldr r2, [r4, #0x04]", "bic r2, r2, r7", "str r2, [r4, #0x04]",\n'
        '        "ldr r2, [r4, #0x08]", "bic r2, r2, r7", "str r2, [r4, #0x08]",\n'
        '        "ldr r2, [r4, #0x0c]", "bic r2, r2, r7", "str r2, [r4, #0x0c]",\n'
        '        "cmp r5, #1", "beq cr_rel",\n'
        '        "ldr r2, [r4, #0x00]", "orr r2, r2, r7", "str r2, [r4, #0x00]",\n'
        '        "cmp r5, #3", "bne cr_done",\n'
        '        "ldr r2, [r4, #0x04]", "orr r2, r2, r7", "str r2, [r4, #0x04]", "b cr_done",\n'
        '        "cr_rel:",\n'
        '        "ldr r2, [r4, #0x0c]", "orr r2, r2, r7", "str r2, [r4, #0x0c]",\n'
        '        "cr_done:", "msr cpsr_c, r6", "b ks_done",'
    )
    assert old_replay in src_text
    src_text = src_text.replace(old_replay, new_replay, 1)

    # 2. Clear S_PEEK_B = 0 on SW30 power-off, Playback close, menu open, and do_close
    for old_clr, new_clr in (
        ('*S.mm("r6", GUARD_VA), "movs r2, #0", "str r2, [r6]",\n        f"bl #{ERASE_VA:#x}", "b ks_done",',
         '*S.mm("r6", GUARD_VA), "movs r2, #0", "str r2, [r6]", "strb r2, [r3, #%d]" % S_PEEK_B,\n        f"bl #{ERASE_VA:#x}", "b ks_done",'),
        ('*S.mm("r6", GUARD_VA), "movs r2, #0", "str r2, [r6]",\n        f"bl #{ERASE_VA:#x}", f"bl #{VIS_REAP_VA:#x}", "b ks_done",',
         '*S.mm("r6", GUARD_VA), "movs r2, #0", "str r2, [r6]", "strb r2, [r3, #%d]" % S_PEEK_B,\n        f"bl #{ERASE_VA:#x}", f"bl #{VIS_REAP_VA:#x}", "b ks_done",'),
        ('*S.mm("r6", BG_SESSION_DIRTY_VA), "str r2, [r6]",',
         '*S.mm("r6", BG_SESSION_DIRTY_VA), "str r2, [r6]", "strb r2, [r3, #%d]" % S_PEEK_B,'),
        ('*S.mm("r5", GUARD_VA), "movs r2, #0", "str r2, [r5]", f"bl #{ERASE_VA:#x}", f"bl #{VIS_REAP_VA:#x}",',
         '*S.mm("r5", GUARD_VA), "movs r2, #0", "str r2, [r5]", "strb r2, [r3, #%d]" % S_PEEK_B, f"bl #{ERASE_VA:#x}", f"bl #{VIS_REAP_VA:#x}",'),
    ):
        assert old_clr in src_text, f"Missing clear-peek anchor: {old_clr[:50]}"
        src_text = src_text.replace(old_clr, new_clr, 1)

    # 2b. v10.0-r6: cancel Playback button close-in-menu (0x200 branch was wrong bit anyway; Playback is word3 0x20)
    old_pb = (
        '"chk_pb_close:",\n'
        '        "tst r5, #0x200", "beq chk_open", "tst r1, #1", "beq chk_open",\n'
        '        "bic r1, r1, #0x65", "str r1, [r3, #%d]" % V2.S_FLAGS,\n'
        '        *S.mm("r6", GUARD_VA), "movs r2, #0", "str r2, [r6]", "strb r2, [r3, #%d]" % S_PEEK_B,\n'
        '        f"bl #{ERASE_VA:#x}", f"bl #{VIS_REAP_VA:#x}", "b ks_done",\n'
        '        "chk_open:",'
    )
    new_pb = '"chk_pb_close:",\n        "chk_open:",'
    assert old_pb in src_text, "Missing chk_pb_close block"
    src_text = src_text.replace(old_pb, new_pb, 1)

    # 2c. v10.0-r8: preview sandbox dirty path (bump LUT_VER WITHOUT bump_cfg_gen)
    old_dl = '"dirty_lut:",\n'
    new_dl = (
        '"pk_dirty:",\n'
        '        "ldr r2, [r3, #%d]" % V2.S_LUT_VER, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_LUT_VER,\n'
        '        "b do_rd",\n'
        '        "dirty_lut:",\n'
    )
    assert old_dl in src_text, "Missing dirty_lut label"
    src_text = src_text.replace(old_dl, new_dl, 1)

    # 2d. v10.0-r8: preview-original settings restore snippet (used by SW30 power-off from Peek)
    _pk_restore = (
        '        "ldr r7, [r3, #%d]" % S_PK_ORIG_ON, "str r7, [r3, #%d]" % V2.S_LUT_ON,\n'
        '        "ldr r7, [r3, #%d]" % S_PK_ORIG_FILM, "str r7, [r3, #%d]" % V2.S_FILM,\n'
        '        "ldr r7, [r3, #%d]" % S_PK_ORIG_STR, "str r7, [r3, #%d]" % V2.S_STRENGTH,\n'
        '        "ldrh r7, [r3, #%d]" % S_PK_ORIG_L2, "strh r7, [r3, #%d]" % S_LUT2_FILM_B,\n'
        '        "ldr r7, [r3, #%d]" % V2.S_LUT_VER, "adds r7, #1", "str r7, [r3, #%d]" % V2.S_LUT_VER,\n'
    )
    old_sw = (
        '"bic r1, r1, #0x65", "str r1, [r3, #%d]" % V2.S_FLAGS,\n'
        '        *S.mm("r6", GUARD_VA), "movs r2, #0", "str r2, [r6]", "strb r2, [r3, #%d]" % S_PEEK_B,\n'
        '        f"bl #{ERASE_VA:#x}", "b ks_done",'
    )
    new_sw = (
        '"bic r1, r1, #0x65", "str r1, [r3, #%d]" % V2.S_FLAGS,\n'
        '        "ldrb r2, [r3, #%d]" % S_PEEK_B, "cmp r2, #0", "beq sw30_nopk",\n'
        + _pk_restore +
        '        "sw30_nopk:",\n'
        '        *S.mm("r6", GUARD_VA), "movs r2, #0", "str r2, [r6]", "strb r2, [r3, #%d]" % S_PEEK_B,\n'
        '        f"bl #{ERASE_VA:#x}", "b ks_done",'
    )
    assert old_sw in src_text, "Missing SW30 close anchor"
    src_text = src_text.replace(old_sw, new_sw, 1)

    # 3. io_run: half-shutter/AF-AE close + DISP. (0x40) Peek toggle + Peek LEFT exit + Synchro Scan UP/DOWN
    old_io = '"io_run:",\n        "tst r5, #0x1f", "beq do_mt",'
    new_io = (
        '"io_run:",\n'
        '        "tst r5, #0x500", "bne io_close_half",\n'
        '        "tst r5, #0x5f", "beq do_mt",\n'
        '        "tst r5, #0x40", "beq io_chk_pk",\n'
        '        "ldrb r2, [r3, #%d]" % S_PEEK_B, "eor r2, r2, #1",\n'
        '        "cmp r2, #0", "beq io_pk_off",\n'
        # r6: only enter Peek from live view (CAM_MODE_VA == 1); playback/USB protected
        '        *S.mm("r1", CAM_MODE_VA), "ldr r1, [r1]", "cmp r1, #1", "bne do_mt",\n'
        '        "ldr r7, [r3, #%d]" % V2.S_LUT_ON, "str r7, [r3, #%d]" % S_PK_ORIG_ON,\n'
        '        "ldr r7, [r3, #%d]" % V2.S_FILM, "str r7, [r3, #%d]" % S_PK_ORIG_FILM,\n'
        '        "ldr r7, [r3, #%d]" % V2.S_STRENGTH, "str r7, [r3, #%d]" % S_PK_ORIG_STR,\n'
        '        "ldrh r7, [r3, #%d]" % S_LUT2_FILM_B, "strh r7, [r3, #%d]" % S_PK_ORIG_L2,\n'
        '        "strb r2, [r3, #%d]" % S_PEEK_B,\n'
        # r6: default tab = dual if Page1 Row3/4 or Page6 stack picker, else single
        '        "movs r1, #0",\n'
        '        "ldr r2, [r3, #%d]" % V2.S_PAGE,\n'
        '        "cmp r2, #1", "bne io_pk_t6",\n'
        '        "ldr r2, [r3, #%d]" % V2.S_ROW, "cmp r2, #3", "beq io_pk_td", "cmp r2, #4", "beq io_pk_td", "b io_pk_ts",\n'
        '        "io_pk_t6:", "cmp r2, #6", "bne io_pk_ts",\n'
        '        "ldrb r2, [r3, #%d]" % S_PICK_TGT_B, "cmp r2, #0", "beq io_pk_ts",\n'
        '        "io_pk_td:", "movs r1, #1",\n'
        '        "io_pk_ts:", "strb r1, [r3, #%d]" % S_LUT_TAB_B,\n'
        '        "cmp r1, #0", "beq io_pk_enter",\n'
        '        "ldr r2, [r3, #%d]" % V2.S_LUT_ON, "cmp r2, #0", "bne io_pk_enter",\n'
        '        "movs r2, #1", "str r2, [r3, #%d]" % V2.S_LUT_ON,\n'
        '        "ldr r2, [r3, #%d]" % V2.S_LUT_VER, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_LUT_VER,\n'
        '        "io_pk_enter:",\n'
        '        f"bl #{ERASE_VA:#x}", "b do_rd",\n'
        '        "io_pk_off:",\n'
        '        "io_pk_exit:",\n'
        '        "ldr r7, [r3, #%d]" % S_PK_ORIG_ON, "str r7, [r3, #%d]" % V2.S_LUT_ON,\n'
        '        "ldr r7, [r3, #%d]" % S_PK_ORIG_FILM, "str r7, [r3, #%d]" % V2.S_FILM,\n'
        '        "ldr r7, [r3, #%d]" % S_PK_ORIG_STR, "str r7, [r3, #%d]" % V2.S_STRENGTH,\n'
        '        "ldrh r7, [r3, #%d]" % S_PK_ORIG_L2, "strh r7, [r3, #%d]" % S_LUT2_FILM_B,\n'
        '        "ldr r7, [r3, #%d]" % V2.S_LUT_VER, "adds r7, #1", "str r7, [r3, #%d]" % V2.S_LUT_VER,\n'
        '        "movs r2, #0", "strb r2, [r3, #%d]" % S_PEEK_B, "b do_rd_full",\n'
        '        "do_rd_full:", "movs r0, #1", f"bl #{REDRAW_VA:#x}", "b do_mt",\n'
        '        "io_chk_pk:",\n'
        '        "ldrb r2, [r3, #%d]" % S_PEEK_B, "cmp r2, #0", "beq io_disp_pg",\n'
        '        "tst r5, #0x1", "beq io_pk_ss",\n'
        '        "b io_pk_exit",\n'
        '        "io_pk_ss:",\n'
        # r12: every page in Peek uses the single/dual LUT tab key logic (no per-page old Peek)
        '        "b io_pk_lut",\n'
        # ---- r6 LUT preview (Page 1 / Page 6): two tabs ----
        '        "io_pk_lut:",\n'
        '        "tst r5, #0x10", "bne io_pk_tab",\n'
        '        "ldrb r6, [r3, #%d]" % S_LUT_TAB_B, "cmp r6, #0", "bne io_pk_dual",\n'
        # single tab: UP/DOWN = stock<->24 films ; RIGHT = main strength +10%
        '        "tst r5, #0x4", "bne io_pk_s_up",\n'
        '        "tst r5, #0x8", "bne io_pk_s_dn",\n'
        '        "tst r5, #0x2", "bne io_pk_s_str",\n'
        '        "b do_mt",\n'
        '        "io_pk_s_str:",\n'
        '        "ldr r2, [r3, #%d]" % V2.S_STRENGTH, "adds r2, #1", "cmp r2, #11", "blo io_pk_s_str_st", "movs r2, #1",\n'
        '        "io_pk_s_str_st:", "str r2, [r3, #%d]" % V2.S_STRENGTH, "b pk_dirty",\n'
        '        "io_pk_s_dn:",\n'
        '        "ldr r2, [r3, #%d]" % V2.S_LUT_ON, "cmp r2, #0", "beq io_pk_s_dn_on",\n'
        '        "ldr r2, [r3, #%d]" % V2.S_FILM, "cmp r2, #23", "beq io_pk_s_off",\n'
        '        "adds r2, #1", "str r2, [r3, #%d]" % V2.S_FILM, "b pk_dirty",\n'
        '        "io_pk_s_dn_on:", "movs r2, #0", "str r2, [r3, #%d]" % V2.S_FILM,\n'
        '        "movs r1, #1", "str r1, [r3, #%d]" % V2.S_LUT_ON, "b pk_dirty",\n'
        '        "io_pk_s_up:",\n'
        '        "ldr r2, [r3, #%d]" % V2.S_LUT_ON, "cmp r2, #0", "beq io_pk_s_up_on",\n'
        '        "ldr r2, [r3, #%d]" % V2.S_FILM, "cmp r2, #0", "beq io_pk_s_off",\n'
        '        "subs r2, #1", "str r2, [r3, #%d]" % V2.S_FILM, "b pk_dirty",\n'
        '        "io_pk_s_up_on:", "movs r2, #23", "str r2, [r3, #%d]" % V2.S_FILM,\n'
        '        "movs r1, #1", "str r1, [r3, #%d]" % V2.S_LUT_ON, "b pk_dirty",\n'
        '        "io_pk_s_off:", "movs r1, #0", "str r1, [r3, #%d]" % V2.S_LUT_ON, "b pk_dirty",\n'
        # dual tab: UP/DOWN = stack off<->24 films ; RIGHT = stack strength +10%
        '        "io_pk_dual:",\n'
        '        "tst r5, #0x4", "bne io_pk_d_up",\n'
        '        "tst r5, #0x8", "bne io_pk_d_dn",\n'
        '        "tst r5, #0x2", "bne io_pk_d_str",\n'
        '        "b do_mt",\n'
        '        "io_pk_d_str:",\n'
        '        "ldrb r1, [r3, #%d]" % S_LUT2_STR_B, "cmp r1, #0", "beq do_mt",\n'
        '        "adds r1, #1", "cmp r1, #11", "blo io_pk_d_str_st", "movs r1, #0",\n'
        '        "io_pk_d_str_st:", "strb r1, [r3, #%d]" % S_LUT2_STR_B,\n'
        '        "cmp r1, #0", "beq pk_dirty",\n'
        '        "movs r2, #1", "str r2, [r3, #%d]" % V2.S_LUT_ON, "b pk_dirty",\n'
        '        "io_pk_d_dn:",\n'
        '        "ldrb r1, [r3, #%d]" % S_LUT2_STR_B, "cmp r1, #0", "beq io_pk_d_dn_off",\n'
        '        "ldrb r2, [r3, #%d]" % S_LUT2_FILM_B, "cmp r2, #23", "beq io_pk_d_off",\n'
        '        "adds r2, #1", "strb r2, [r3, #%d]" % S_LUT2_FILM_B, "adds r2, #1",\n'
        '        "movs r1, #1", "str r1, [r3, #%d]" % V2.S_LUT_ON, "b pk_dirty",\n'
        '        "io_pk_d_dn_off:",\n'
        '        "movs r2, #0", "strb r2, [r3, #%d]" % S_LUT2_FILM_B,\n'
        '        "movs r1, #5", "strb r1, [r3, #%d]" % S_LUT2_STR_B, "movs r2, #1",\n'
        '        "movs r1, #1", "str r1, [r3, #%d]" % V2.S_LUT_ON, "b pk_dirty",\n'
        '        "io_pk_d_off:", "movs r1, #0", "strb r1, [r3, #%d]" % S_LUT2_STR_B, "movs r2, #0", "b pk_dirty",\n'
        '        "io_pk_d_up:",\n'
        '        "ldrb r1, [r3, #%d]" % S_LUT2_STR_B, "cmp r1, #0", "beq io_pk_d_up_off",\n'
        '        "ldrb r2, [r3, #%d]" % S_LUT2_FILM_B, "cmp r2, #0", "beq io_pk_d_off",\n'
        '        "subs r2, #1", "strb r2, [r3, #%d]" % S_LUT2_FILM_B, "adds r2, #1",\n'
        '        "movs r1, #1", "str r1, [r3, #%d]" % V2.S_LUT_ON, "b pk_dirty",\n'
        '        "io_pk_d_up_off:",\n'
        '        "movs r2, #23", "strb r2, [r3, #%d]" % S_LUT2_FILM_B,\n'
        '        "movs r1, #5", "strb r1, [r3, #%d]" % S_LUT2_STR_B, "movs r2, #24",\n'
        '        "movs r1, #1", "str r1, [r3, #%d]" % V2.S_LUT_ON, "b pk_dirty",\n'
        '        "io_pk_tab:",\n'
        '        "ldrb r6, [r3, #%d]" % S_LUT_TAB_B, "eor r6, r6, #1", "strb r6, [r3, #%d]" % S_LUT_TAB_B,\n'
        '        "cmp r6, #0", "beq do_rd",\n'
        '        "ldr r2, [r3, #%d]" % V2.S_LUT_ON, "cmp r2, #0", "bne do_rd",\n'
        '        "movs r2, #1", "str r2, [r3, #%d]" % V2.S_LUT_ON, "b pk_dirty",\n'
        '        "io_close_half:",\n'
        '        "ldrb r2, [r3, #%d]" % S_PEEK_B, "cmp r2, #0", "beq io_close_go",\n'
        '        "ldr r7, [r3, #%d]" % S_PK_ORIG_ON, "str r7, [r3, #%d]" % V2.S_LUT_ON,\n'
        '        "ldr r7, [r3, #%d]" % S_PK_ORIG_FILM, "str r7, [r3, #%d]" % V2.S_FILM,\n'
        '        "ldr r7, [r3, #%d]" % S_PK_ORIG_STR, "str r7, [r3, #%d]" % V2.S_STRENGTH,\n'
        '        "ldrh r7, [r3, #%d]" % S_PK_ORIG_L2, "strh r7, [r3, #%d]" % S_LUT2_FILM_B,\n'
        '        "ldr r7, [r3, #%d]" % V2.S_LUT_VER, "adds r7, #1", "str r7, [r3, #%d]" % V2.S_LUT_VER,\n'
        '        "io_close_go:",\n'
        '        "b do_close",\n'
        '        "io_disp_pg:",'
    )
    assert old_io in src_text
    src_text = src_text.replace(old_io, new_io, 1)

    # 4. k_vid: Row 0 FHD bitrate, Row 1 limit, Row 2 OG, Row 3 C4K, Row 4 Synchro Scan, Row 5 save
    old_kv = (
        '"k_vid:",\n        "tst r5, #0x1", "bne go_home", "tst r5, #0x12", "beq move_6",\n'
        '        "ldr r2, [r3, #%d]" % V2.S_ROW,\n'
        '        "cmp r2, #1", "beq kv_l", "cmp r2, #5", "beq kv_sav", "b do_mt",'
    )
    new_kv = (
        '"k_vid:",\n        "tst r5, #0x1", "bne go_home", "tst r5, #0x12", "beq move_6",\n'
        '        "ldr r2, [r3, #%d]" % V2.S_ROW,\n'
        '        "cmp r2, #0", "beq kv_fhd", "cmp r2, #1", "beq kv_l", "cmp r2, #2", "beq kv_og",\n'
        '        "cmp r2, #3", "beq kv_c4k", "cmp r2, #4", "beq kv_ss", "cmp r2, #5", "beq kv_sav", "b do_mt",\n'
        '        "kv_fhd:",\n'
        '        "ldrb r2, [r3, #%d]" % S_FHD_MODE_B, "adds r2, #1", "cmp r2, #4", "blo kvf_ok", "movs r2, #0",\n'
        '        "kvf_ok:", "strb r2, [r3, #%d]" % S_FHD_MODE_B, "b kv_ap",\n'
        '        "kv_og:",\n'
        '        "ldrb r2, [r3, #%d]" % S_VID_MODE_B, "cmp r2, #1", "beq kv_m0", "movs r2, #1", "b kv_ms",\n'
        '        "kv_c4k:",\n'
        '        "ldrb r2, [r3, #%d]" % S_VID_MODE_B, "cmp r2, #2", "beq kv_m0", "movs r2, #2", "b kv_ms",\n'
        '        "kv_m0:", "movs r2, #0",\n'
        '        "kv_ms:", "strb r2, [r3, #%d]" % S_VID_MODE_B,\n'
        '        "kv_ap:", f"bl #{VID_APPLY_VA:#x}", "b do_rd",\n'
        '        "kv_ss:",\n'
        '        "ldrb r2, [r3, #%d]" % S_SSCAN_IDX_B, "adds r2, #1", "cmp r2, #%d" % SSCAN_COUNT, "blo kvs_st", "movs r2, #0",\n'
        '        "kvs_st:", "strb r2, [r3, #%d]" % S_SSCAN_IDX_B, "b do_rd",\n'
        '        "kv_ss_dec:",\n'
        '        "ldrb r2, [r3, #%d]" % S_SSCAN_IDX_B, "subs r2, #1", "bge kvs_st", "movs r2, #%d" % (SSCAN_COUNT - 1), "b kvs_st",'
    )
    assert old_kv in src_text
    src_text = src_text.replace(old_kv, new_kv, 1)

    # 5. Reset clears S_VID_MODE_B, S_FHD_MODE_B, S_SSCAN_IDX_B, S_PEEK_B
    # Anchor includes the following NIGHT_LVL line so this matches ONLY kt_rst,
    # NOT the earlier ov_r Rec-Tally toggle line (v10.0 r2 matched ov_r by mistake!).
    old_rst = (
        '"strb r2, [r3, #%d]" % S_OVL_REC_B,\n'
        '        "strb r2, [r3, #%d]" % S_NIGHT_LVL_B, "strb r2, [r3, #%d]" % S_AE_MINSS_B,'
    )
    new_rst = (
        '"strb r2, [r3, #%d]" % S_OVL_REC_B, "strb r2, [r3, #%d]" % S_VID_MODE_B,\n'
        '        "strb r2, [r3, #%d]" % S_FHD_MODE_B, "strb r2, [r3, #%d]" % S_SSCAN_IDX_B,\n'
        '        "strb r2, [r3, #%d]" % S_PEEK_B,\n'
        '        "strb r2, [r3, #%d]" % S_NIGHT_LVL_B, "strb r2, [r3, #%d]" % S_AE_MINSS_B,'
    )
    assert old_rst in src_text
    src_text = src_text.replace(old_rst, new_rst, 1)

    # 6. Clear S_LUT2_STR_B = 0 when starting ColorChecker test (locked v9.6)
    old_kt = '"movs r2, #0", "strb r2, [r3, #%d]" % S_TEST_TAKEN_B,'
    new_kt = '"movs r2, #0", "strb r2, [r3, #%d]" % S_TEST_TAKEN_B, "strb r2, [r3, #%d]" % S_LUT2_STR_B,'
    assert old_kt in src_text
    src_text = src_text.replace(old_kt, new_kt, 1)

    # 7. Swallow ALL dials: Bank-1 virtual dial bits 0xFF + raw deltas (locked v9.7)
    old_mt = '"mt_lp:", "ldr r2, [r4]", "bic r2, r2, r6", "str r2, [r4], #4", "subs r1, #1", "bne mt_lp",'
    new_mt = (
        '"mt_lp:", "ldr r2, [r4]", "bic r2, r2, r6", "str r2, [r4], #4", "subs r1, #1", "bne mt_lp",\n'
        '        "movs r1, #0",\n'
        '        "mt_d:", "ldr r2, [r4, r1]", "bic r2, r2, #0xff", "str r2, [r4, r1]", "adds r1, #4", "cmp r1, #16", "bne mt_d",\n'
        '        "movs r2, #0", "strb.w r2, [r4, #0x2d]", "strh.w r2, [r4, #0x2e]", "strh.w r2, [r4, #0x30]", "strb.w r2, [r4, #0x32]",\n'
        '        "subs r1, r4, #4", "ldr r2, [r1]", "bic r2, r2, #0x20", "str r2, [r1]",'
    )
    assert old_mt in src_text
    src_text = src_text.replace(old_mt, new_mt, 1)

    # 8. Compact bump_cfg_gen + 0x400 (locked v9.7)
    assert BG_SESSION_DIRTY_VA == BG_CFG_GEN_VA + 0x10
    old_bump = (
        '*S.mm("r6", BG_CFG_GEN_VA), "ldr r7, [r6]", "adds r7, #1", "str r7, [r6]",\n'
        '            *S.mm("r6", BG_SESSION_DIRTY_VA), "movs r7, #1", "str r7, [r6]",'
    )
    new_bump = (
        '*S.mm("r6", BG_CFG_GEN_VA), "ldr r7, [r6]", "adds r7, #1", "str r7, [r6]",\n'
        '            "movs r7, #1", "str r7, [r6, #0x10]",'
    )
    assert old_bump in src_text
    src_text = src_text.replace(old_bump, new_bump, 1)
    src_text = src_text.replace('*S.mm("r7", 0x400)', '"mov.w r7, #0x400"')

    # 8b. r10 (bug3, hardware r9): normal menu Page 1 Row 4 '叠加强度' - RIGHT/SET while the stack is
    #     OFF is a strict no-op (r9 fixed only the Peek dual tab, io_pk_d_str). No auto Velvia at 10 %.
    old_kf = (
        '        "cmp r2, #2", "beq kf_str", "cmp r2, #3", "beq kf_p2", "cmp r2, #5", "beq kf_sav",\n'
        '        "ldrb r2, [r3, #%d]" % S_LUT2_STR_B, "adds r2, #1", "cmp r2, #11", "blo kf2s", "movs r2, #0",\n'
    )
    new_kf = (
        '        "cmp r2, #2", "beq kf_str", "cmp r2, #3", "beq kf_p2", "cmp r2, #5", "beq kf_sav",\n'
        '        "ldrb r2, [r3, #%d]" % S_LUT2_STR_B, "cmp r2, #0", "beq do_mt",\n'
        '        "adds r2, #1", "cmp r2, #11", "blo kf2s", "movs r2, #0",\n'
    )
    assert old_kf in src_text, "Missing k_film Row4 anchor"
    src_text = src_text.replace(old_kf, new_kf, 1)
    # 9. Update external BL list in exact call order!
    old_bls = (
        '[KEY_TARGET, ERASE_VA, ERASE_VA, VIS_REAP_VA, VIS_REAP_VA, REDRAW_VA, REDRAW_VA,\n'
        '         AE_NIGHT_VA, AE_NIGHT_VA, AE_NIGHT_VA, VID_APPLY_VA, VID_APPLY_VA, VID_APPLY_VA,\n'
        '         AE_NIGHT_VA, REDRAW_VA, ERASE_VA, VIS_REAP_VA]'
    )
    new_bls = (
        '[KEY_TARGET, ERASE_VA, VIS_REAP_VA, REDRAW_VA, REDRAW_VA, ERASE_VA, REDRAW_VA,\n'
        '         AE_NIGHT_VA, AE_NIGHT_VA, AE_NIGHT_VA,\n'
        '         VID_APPLY_VA, VID_APPLY_VA, VID_APPLY_VA, VID_APPLY_VA,\n'
        '         AE_NIGHT_VA, REDRAW_VA, ERASE_VA, VIS_REAP_VA]'
    )
    assert old_bls in src_text
    src_text = src_text.replace(old_bls, new_bls, 1)
    # v10.0-r6: key stub has NO internal BLs; patch every BL in source order so Keystone's
    # branch-relaxation misresolved targets (landing inside block) are still fixed.
    assert "return S.fix_external_bls(" in src_text
    src_text = src_text.replace("return S.fix_external_bls(", "return fix_external_bls_all(", 1)

    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_key_stub_v82"]()


def build_draw_v100(sym: dict[str, int]) -> bytes:
    """v10.0 Renderer: v9.6 + FHD bitrate/Synchro Scan/Native M-EC values + DISP. full-screen Peek bottom bar."""
    src_text = inspect.getsource(V81.build_draw_v81)

    # Apply v8.3 + v9.6 patches
    for old_s, new_s in (
        ('"val_o:", "cmp r8, #0", "beq vo_g", "cmp r8, #1", "beq vo_s", "cmp r8, #3", "beq vo_ng", "cmp r8, #4", "beq nr", "b dr_soon",',
         '"val_o:", "cmp r8, #0", "beq vo_g", "cmp r8, #1", "beq vo_s", "cmp r8, #2", "beq vo_r", "cmp r8, #3", "beq vo_ng", "b nr",'),
        ('"vo_s:", "ldrb r2, [r11, #%d]" % S_OVL_SAFE_B, "b dr_tog",',
         '"vo_s:", "ldrb r2, [r11, #%d]" % S_OVL_SAFE_B, "b dr_tog",\n        "vo_r:", "ldrb r2, [r11, #%d]" % S_OVL_REC_B, "b dr_tog",'),
        ('"vp7_off:", *S.mm("r2", sym["st_off"]), "b dr_val_gray",',
         '"vp7_off:", *S.mm("r2", sym["st_stock"]), "b dr_val_amb",'),
        # v10.0 Page 2: Row 0 FHD bitrate, Row 1 limit, Row 2 OG, Row 3 C4K, Row 4 Synchro Scan, Row 5 save
        ('"val_v:", "cmp r8, #0", "beq vv_r", "cmp r8, #1", "beq vv_l", "cmp r8, #5", "beq dr_chev", "b dr_soon",',
         '"val_v:", "cmp r8, #0", "beq vv_r", "cmp r8, #1", "beq vv_l", "cmp r8, #2", "beq vv_og", "cmp r8, #3", "beq vv_c4k", "cmp r8, #4", "beq vv_ss", "b dr_chev",'),
        ('"vv_r:", "ldr r0, [r11, #%d]" % V2.S_VID_RATE, *S.mm("r2", sym["rate_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",',
         '"vv_r:", "ldrb r0, [r11, #%d]" % S_FHD_MODE_B, *S.mm("r2", sym["rate_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",\n'
         '        "ldrb r0, [r11, #%d]" % S_FHD_MODE_B, "cmp r0, #0", "bne dr_val_amb", "b dr_val_gray",'),
        ('"vv_l:", "ldr r2, [r11, #%d]" % V2.S_VID_UNLIM, "b dr_tog",',
         '"vv_l:", "ldr r2, [r11, #%d]" % V2.S_VID_UNLIM, "b dr_tog",\n'
         '        "vv_og:", "ldrb r0, [r11, #%d]" % S_VID_MODE_B, "movs r2, #0", "cmp r0, #1", "bne dr_tog", "movs r2, #1", "b dr_tog",\n'
         '        "vv_c4k:", "ldrb r0, [r11, #%d]" % S_VID_MODE_B, "movs r2, #0", "cmp r0, #2", "bne dr_tog", "movs r2, #1", "b dr_tog",\n'
         '        "vv_ss:", "ldrb r0, [r11, #%d]" % S_SSCAN_IDX_B, *S.mm("r2", sym["sscan_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",\n'
         '        "ldrb r0, [r11, #%d]" % S_SSCAN_IDX_B, "cmp r0, #0", "bne dr_val_amb", "b dr_val_gray",'),
        # v10.0 Page 4: Row 0 native M-mode EC -> '原厂可用'
        ('"val_e:", "cmp r8, #1", "beq ve_ms", "cmp r8, #2", "beq ve_is", "cmp r8, #4", "beq nr", "b dr_soon",',
         '"val_e:", "cmp r8, #0", "beq ve_nat", "cmp r8, #1", "beq ve_ms", "cmp r8, #2", "beq ve_is", "cmp r8, #4", "beq nr", "b dr_soon",\n'
         '        "ve_nat:", *S.mm("r2", sym["st_native"]), "b dr_val_amb",'),
    ):
        assert old_s in src_text, f"Missing draw anchor: {old_s[:60]}"
        src_text = src_text.replace(old_s, new_s, 1)

    # Early dispatch to dr_peek when S_PEEK_B != 0
    old_ent = '"cmp r2, #0", "beq dr_partial",'
    new_ent = (
        '"ldrb r0, [r11, #%d]" % S_PEEK_B, "cbz r0, dr_not_pk", "b.w dr_peek",\n'
        '        "dr_not_pk:", "cmp r2, #0", "beq dr_partial",'
    )
    assert old_ent in src_text
    src_text = src_text.replace(old_ent, new_ent, 1)

    # Slim 72 px Peek bottom strip (y=408..480, leaving y=0..407 100% transparent live view!)
    old_end = '    src += ["dr_done:", "pop {r4-r11, pc}"]'
    peek_code = '''
    # 5-row pages (Page 3/4) fall through the row-5 clear rect; jump over dr_peek! (v10.0-r4 fix)
    src += ["b dr_done"]
    src += ["dr_peek:"]
    src += rect(0, 408, VIEW_W, 72, V3.COL_BG)
    src += rect(0, 408, VIEW_W, 2, V3.COL_AMBER)
    src += [
        # Badge '预览' at (20, 418) in amber; r6 = chained dst ptr
        "movs r8, #0", "movs r5, #0",
        *S.mm("r0", 418), "mul r0, r10", *S.mm("r1", 12 * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10",
        *S.mm("r2", sym["pk_tag"]), *S.mm("r3", sym["pal_amber_bg"]), call_text(),
        "adds r6, r0, #80",
        # r12: every page enters the single/dual LUT tab page directly (no old page-value peek first)
        "b dr_lutpk",
        "pk_p7:", *S.mm("r4", sym["hdr7"]),
        "pk_act_lut:",
        "ldr r0, [r11, #%d]" % V2.S_LUT_ON, "cmp r0, #0", "beq pk_al_off",
        "ldr r0, [r11, #%d]" % V2.S_FILM, *S.mm("r5", sym["film_ptrs"]), "ldr.w r5, [r5, r0, lsl #2]", "b pk_draw_lv",
        "pk_al_off:", *S.mm("r5", sym["top_off"]), "b pk_draw_lv",

        "pk_p2:",
        "ldr r7, [r11, #%d]" % V2.S_ROW,
        *S.mm("r4", sym["vid_row_ptrs"]), "ldr.w r4, [r4, r7, lsl #2]",
        "cmp r7, #0", "beq pk2_0", "cmp r7, #1", "beq pk2_1", "cmp r7, #2", "beq pk2_2",
        "cmp r7, #3", "beq pk2_3", "cmp r7, #4", "beq pk2_4", "b pk_draw_lv",
        "pk2_0:", "ldrb r0, [r11, #%d]" % S_FHD_MODE_B, *S.mm("r5", sym["rate_ptrs"]), "ldr.w r5, [r5, r0, lsl #2]", "b pk_draw_lv",
        "pk2_1:", "ldr r0, [r11, #%d]" % V2.S_VID_UNLIM, *S.mm("r5", sym["lim_ptrs"]), "ldr.w r5, [r5, r0, lsl #2]", "b pk_draw_lv",
        "pk2_2:", "ldrb r0, [r11, #%d]" % S_VID_MODE_B, "cmp r0, #1", "beq pk_on", "b pk_off",
        "pk2_3:", "ldrb r0, [r11, #%d]" % S_VID_MODE_B, "cmp r0, #2", "beq pk_on", "b pk_off",
        "pk2_4:", "ldrb r0, [r11, #%d]" % S_SSCAN_IDX_B, *S.mm("r5", sym["sscan_ptrs"]), "ldr.w r5, [r5, r0, lsl #2]", "b pk_draw_lv",

        "pk_p3:",
        "ldr r7, [r11, #%d]" % V2.S_ROW,
        *S.mm("r4", sym["ovl_row_ptrs"]), "ldr.w r4, [r4, r7, lsl #2]",
        "cmp r7, #0", "beq pk3_0", "cmp r7, #1", "beq pk3_1", "cmp r7, #2", "beq pk3_2",
        "cmp r7, #3", "beq pk3_3", "b pk_draw_lv",
        "pk3_0:", "ldrb r0, [r11, #%d]" % S_OVL_GUIDE_B, *S.mm("r5", sym["guide_ptrs"]), "ldr.w r5, [r5, r0, lsl #2]", "b pk_draw_lv",
        "pk3_1:", "ldrb r0, [r11, #%d]" % S_OVL_SAFE_B, "b pk_bool",
        "pk3_2:", "ldrb r0, [r11, #%d]" % S_OVL_REC_B, "b pk_bool",
        "pk3_3:", "ldrb r0, [r11, #%d]" % S_NIGHT_LVL_B, *S.mm("r5", sym["night_ptrs"]), "ldr.w r5, [r5, r0, lsl #2]", "b pk_draw_lv",

        "pk_bool:", "cmp r0, #0", "beq pk_off",
        "pk_on:", *S.mm("r5", sym["st_on"]), "b pk_draw_lv",
        "pk_off:", *S.mm("r5", sym["st_off"]),

        "pk_draw_lv:",
        "mov r0, r6", "mov r1, r10", "mov r2, r4", *S.mm("r3", sym["pal_white_bg"]), call_text(),
        "cmp r5, #0", "beq pk_cnt",
        "adds r0, #80", "mov r1, r10", "mov r2, r5", *S.mm("r3", sym["pal_amber_bg"]), call_text(),
        "pk_cnt:",
        "cmp r8, #0", "beq pk_hint",
        *S.mm("r0", 418), "mul r0, r10", *S.mm("r1", 756 * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", "mov r2, r8", *S.mm("r3", sym["pal_gray_bg"]), call_text(),
        "pk_hint:",
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #2", "bne pkh_sub",
        "ldr r0, [r11, #%d]" % V2.S_ROW, "cmp r0, #4", "beq pkh_ss",
        "pkh_sub:", *S.mm("r2", sym["pk_ftr_sub"]), "b pkh_go",
        "pkh_ss:", *S.mm("r2", sym["pk_ftr_ss"]),
        "pkh_go:",
        *S.mm("r0", 448), "mul r0, r10", *S.mm("r1", 24 * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_gray_bg"]), call_text(),
        "b dr_done",

        # ---- r6: unified two-tab LUT preview for Page 1 / Page 6 ----
        "dr_lutpk:",
        "ldrb r7, [r11, #%d]" % S_LUT_TAB_B,
        # tab '单 LUT' at x=80 (amber when active, white otherwise)
        *S.mm("r0", 418), "mul r0, r10", *S.mm("r1", 70 * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10",
        *S.mm("r2", sym["tab_single"]),
        "cmp r7, #0", "beq dl_t1_a",
        *S.mm("r3", sym["pal_white_bg"]), "b dl_t1_d",
        "dl_t1_a:", *S.mm("r3", sym["pal_amber_bg"]),
        "dl_t1_d:", call_text(),
        # tab '双 LUT' at x=164
        *S.mm("r0", 418), "mul r0, r10", *S.mm("r1", 155 * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10",
        *S.mm("r2", sym["tab_dual"]),
        "cmp r7, #0", "beq dl_t2_w",
        *S.mm("r3", sym["pal_amber_bg"]), "b dl_t2_d",
        "dl_t2_w:", *S.mm("r3", sym["pal_white_bg"]),
        "dl_t2_d:", call_text(),
        # content base pointer x=252, y=418 -> r6
        *S.mm("r0", 418), "mul r0, r10", *S.mm("r1", 242 * 4),
        "add r0, r0, r1", "add r6, r9, r0",
        "cmp r7, #0", "bne dl_dual",
        # ----- single tab: film name + strength + NN/24 (or 原厂色彩) -----
        "ldr r0, [r11, #%d]" % V2.S_LUT_ON, "cmp r0, #0", "beq dl_s_off",
        "ldr r0, [r11, #%d]" % V2.S_FILM,
        *S.mm("r2", sym["film_ptrs"]), "ldr.w r2, [r2, r0, lsl #2]",
        "mov r0, r6", "mov r1, r10", *S.mm("r3", sym["pal_white_bg"]), call_text(),
        "adds r6, r0, #16",
        "ldr r1, [r11, #%d]" % V2.S_STRENGTH, *S.mm("r2", sym["str_ptrs"]), "ldr.w r2, [r2, r1, lsl #2]",
        "mov r0, r6", "mov r1, r10", *S.mm("r3", sym["pal_amber_bg"]), call_text(),
        "ldr r0, [r11, #%d]" % V2.S_FILM, *S.mm("r2", sym["cnt24_ptrs"]), "ldr.w r2, [r2, r0, lsl #2]",
        *S.mm("r0", 418), "mul r0, r10", *S.mm("r1", 756 * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10",
        *S.mm("r3", sym["pal_gray_bg"]), call_text(), "b dl_hint",
        "dl_s_off:",
        "mov r0, r6", "mov r1, r10", *S.mm("r2", sym["top_off"]), *S.mm("r3", sym["pal_white_bg"]), call_text(), "b dl_hint",
        # ----- dual tab: 主:<film>  叠:<stack or 关闭叠加>  <strength>% -----
        "dl_dual:",
        "mov r0, r6", "mov r1, r10", *S.mm("r2", sym["pk_main"]), *S.mm("r3", sym["pal_gray_bg"]), call_text(),
        "mov r6, r0",
        "ldr r0, [r11, #%d]" % V2.S_LUT_ON, "cmp r0, #0", "beq dl_d_main_off",
        "ldr r0, [r11, #%d]" % V2.S_FILM, *S.mm("r2", sym["film_ptrs"]), "ldr.w r2, [r2, r0, lsl #2]", "b dl_d_main_draw",
        "dl_d_main_off:", *S.mm("r2", sym["top_off"]),
        "dl_d_main_draw:",
        "mov r0, r6", "mov r1, r10", *S.mm("r3", sym["pal_white_bg"]), call_text(),
        "adds r6, r0, #16",
        "mov r0, r6", "mov r1, r10", *S.mm("r2", sym["pk_stack"]), *S.mm("r3", sym["pal_gray_bg"]), call_text(),
        "mov r6, r0",
        "ldrb r1, [r11, #%d]" % S_LUT2_STR_B, "cmp r1, #0", "beq dl_d_stk_off",
        "ldrb r0, [r11, #%d]" % S_LUT2_FILM_B, *S.mm("r2", sym["film_ptrs"]), "ldr.w r2, [r2, r0, lsl #2]", "b dl_d_stk_draw",
        "dl_d_stk_off:", *S.mm("r2", sym["stk_none"]),
        "dl_d_stk_draw:",
        "mov r0, r6", "mov r1, r10", *S.mm("r3", sym["pal_white_bg"]), call_text(),
        "adds r6, r0, #16",
        "ldrb r1, [r11, #%d]" % S_LUT2_STR_B, *S.mm("r2", sym["str_ptrs"]), "ldr.w r2, [r2, r1, lsl #2]",
        "mov r0, r6", "mov r1, r10", *S.mm("r3", sym["pal_amber_bg"]), call_text(),
        "dl_hint:",
        *S.mm("r0", 448), "mul r0, r10", *S.mm("r1", 24 * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10",
        *S.mm("r2", sym["pk_hint_lut"]), *S.mm("r3", sym["pal_gray_bg"]), call_text(),
    ]
    src += ["dr_done:", "pop {r4-r11, pc}"]'''
    assert old_end in src_text
    src_text = src_text.replace(old_end, peek_code, 1)

    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_draw_v81"](sym)


def _sync_vas() -> None:
    V99._sync_vas()
    for name in ("INST_VA", "FS_WRITE_VA", "CFG_READ_VA", "SYNC_VA", "HELPER_VA",
                 "PATH_LOG_VA", "PATH_CFG_VA", "PATH_LUTS_VA", "TRAMP_VA", "SWAP_VA", "TEXT_VA",
                 "TOGGLE_VA", "FMT_U32_VA", "DRAW_VA", "BG_TASK_VA", "REDRAW_VA", "ERASE_VA",
                 "VID_APPLY_VA", "TOUCH_HOOK_VA", "AE_NIGHT_VA", "LIVE_TRAMP_VA", "STILL_TRAMP_VA",
                 "LUT_STUB_VA", "KEY_STUB_VA", "VIS_HOOK_VA", "VIS_REAP_VA", "LUT_READ_VA",
                 "WIDTH_VA", "DATA_VA", "FONT_VA", "ID_LUT_VA", "FILMS_VA", "WORK_LUT_VA",
                 "STOCK_BUF_VA", "PLUGIN_SIZE", "STATE_MAGIC", "STATE_BYTES", "CFG_MAGIC",
                 "SW30_MASK", "DATA_MAX", "FONT_MAX", "S_OVL_REC_B", "S_VID_MODE_B",
                 "BG_SESSION_DIRTY_VA", "REC_STATE_VA", "CAM_MODE_VA",
                 "S_FHD_MODE_B", "S_SSCAN_IDX_B", "S_PEEK_B", "S_LUT_TAB_B"):
        for mod in (V2, V3, V31, V34, V35, V40, V41, V42, V50, V60, V61, V70, V73, V80, V81, V82,
                    V83, V84, V85, V86, V87, V88, V89, V90, V91, V92, V93, V94, V95, V96, V97, V98, V99):
            if hasattr(mod, name):
                setattr(mod, name, globals()[name])


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    _sync_vas()
    assert PLUGIN_LOAD + PLUGIN_SIZE <= 0x847F0000, f"Plugin overflows 128 KiB: {PLUGIN_SIZE} > 0x20000"

    new_key = struct.unpack("<I", S.assemble([f"bl #{KEY_STUB_VA:#x}"], KEY_SITE, "k"))[0]
    new_fb = struct.unpack("<I", S.assemble([f"b.w #{TRAMP_VA:#x}"], FUNNEL_SITE, "f"))[0]
    new_live = struct.unpack("<I", S.assemble([f"bl #{LIVE_TRAMP_VA:#x}"], LIVE_HOOK, "l"))[0]
    new_still = struct.unpack("<I", S.assemble([f"b.w #{STILL_TRAMP_VA:#x}"], STILL_HOOK, "s"))[0]
    new_vis = struct.unpack("<I", S.assemble([f"bl #{VIS_HOOK_VA:#x}"], VIS_SITE, "v"))[0]
    new_touch = struct.unpack("<I", S.assemble([f"bl #{TOUCH_HOOK_VA:#x}"], TOUCH_SITE, "t"))[0]
    new_sscan = struct.unpack("<I", S.assemble([f"bl #{SSCAN_HOOK_VA:#x}"], SSCAN_SITE, "ss"))[0]

    widths, font_bytes, data_sec, sym, n_glyphs, seen, rs = build_v100_strings_and_font()
    # r10: the font leaves the image -> second SD file + lower-pad slot (module docstring item 9)
    global FONT_BYTES, FONT_NGLYPHS, FONT_CRC32, FONT_FILE_BYTES
    # r12: glyph ids are 1..n and slot g sits at g*144 (slot 0 unused) -> the payload needs (n+1)*144 bytes.
    # r10/r11 sliced n*144 and cut the LAST glyph ('j', id 254) -> '电影 Fuji 3513' rendered a solid box.
    font_bytes = font_bytes[:(n_glyphs + 1) * 144]
    FONT_NGLYPHS, FONT_BYTES = len(font_bytes) // 144, len(font_bytes)      # r12: slot count (255 = blank slot 0 + ids 1..254)
    assert FONT_BYTES == (n_glyphs + 1) * 144 and FONT_NGLYPHS == n_glyphs + 1 and FONT_BYTES + 0x10 <= FONT_MAX, (FONT_BYTES, FONT_MAX)
    FONT_CRC32 = zlib.crc32(font_bytes) & 0xFFFFFFFF
    font_file = build_font_file_v110(font_bytes)
    FONT_FILE_BYTES = len(font_file)
    # Build-time static proof: the slot sits in the program image's 0xFF pad (exact pad start + bytes).
    # The firmware-wide "nothing references this RAM" scan is run by the preflight (g95_pad_ref_scan.py).
    _prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    _pad_off = PADS.pad_start(_prog)
    assert _pad_off == PAD_FILE_OFF, (hex(_pad_off), hex(PAD_FILE_OFF))
    assert not all(b == 0xFF for b in _prog[PAD_FILE_OFF - 0x1000:PAD_FILE_OFF]), "pad start is not the first 0xFF page"
    assert all(b == 0xFF for b in _prog[PAD_FILE_OFF:A.PROGRAM_TAIL_FILE_OFF]), "pad is not all 0xFF"
    assert A.program_link_to_runtime(A.PROGRAM_LINK_BASE + A.PROGRAM_TAIL_FILE_OFF) == PAD_HI_VA
    assert PAD_LO_VA < FONT_VA and FONT_VA + FONT_SLOT_BYTES == PAD_HI_VA == PLUGIN_LOAD - 0x10000
    assert FONT_TAG_VA >= FONT_VA + FONT_BYTES and FONT_TAG_VA + 0x10 <= PAD_HI_VA

    # Exact pixel-width audit on all right-hand card lines (<= 240 px) and footers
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
    assert px_w(rs["tab_single"]) + px_w(rs["tab_dual"]) <= 160, "Peek tab labels too wide"
    _max_film_px = max(px_w(rs[f"film_{i}"]) for i in range(24))
    _dual_w = (px_w(rs["pk_main"]) + _max_film_px + 16 + px_w(rs["pk_stack"]) + _max_film_px + 16 + px_w(rs["str_10"]))
    assert _dual_w <= 610, f"Peek dual line too wide ({_dual_w} > 612 px)"
    assert px_w(rs["tab_single"]) <= 80 and px_w(rs["tab_dual"]) <= 80, "Peek tab overlap"

    parts = [
        ("installer_v100", build_installer_v100(new_key, new_fb, new_live, new_still, new_vis, new_touch, new_sscan), INST_OFF, INST_MAX),
        ("fs_write", V2.build_fs_write(), FS_WRITE_OFF, FS_WRITE_MAX),
        ("cfg_read_v100", V73.build_cfg_read_v73(), CFG_READ_OFF, CFG_READ_MAX),
        ("sync_v100", build_sync_v100(), SYNC_OFF, SYNC_MAX),
        ("helper", V2.build_helper(), HELPER_OFF, HELPER_MAX),
        ("tramp", V2.build_tramp(), TRAMP_OFF, TRAMP_MAX),
        ("swap_v96", V96.build_swap_v96(), SWAP_OFF, SWAP_MAX),
        ("text_aa_v73", V73.build_text_aa_v73(), TEXT_OFF, TEXT_MAX),
        ("toggle", V31.build_toggle_pill_30(), TOGGLE_OFF, TOGGLE_MAX),
        ("fmt_u32_v81", V81.build_fmt_u32_v81(sym), FMT_U32_OFF, FMT_U32_MAX),
        ("draw_v100", build_draw_v100(sym), DRAW_OFF, DRAW_MAX),
        ("bg_task_v100", build_bg_task_v100(), BG_TASK_OFF, BG_TASK_MAX),
        ("redraw_v42", V42.build_redraw_v42(), REDRAW_OFF, REDRAW_MAX),
        ("erase", V31.build_erase_v31(), ERASE_OFF, ERASE_MAX),
        ("vid_apply_v100", build_vid_apply_v100(), VID_APPLY_OFF, VID_APPLY_MAX),
        ("touch_hook_v96", V96.build_touch_hook_v96(), TOUCH_HOOK_OFF, TOUCH_HOOK_MAX),
        ("sscan_hook_v100", build_sscan_hook_v100(sym), SSCAN_HOOK_OFF, SSCAN_HOOK_MAX),
        ("idgen_v100", build_idgen_v100(sym), IDGEN_OFF, IDGEN_MAX),
        ("ae_night_v84", V84.build_ae_night_apply_v84(sym), AE_NIGHT_OFF, AE_NIGHT_MAX),
        ("live_tramp", V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt100"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st100"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub_v97", V97.build_lut_stub_v97(sym), LUT_STUB_OFF, LUT_STUB_MAX),
        ("key_stub_v100", build_key_stub_v100(), KEY_STUB_OFF, KEY_STUB_MAX),
        ("vis_hook", V35.build_vis_hook_v35(), VIS_HOOK_OFF, VIS_HOOK_MAX),
        ("vis_reap", V41.build_vis_reapply_v41(), VIS_REAP_OFF, VIS_REAP_MAX),
        ("lut_read", build_lut_pack_read_v110(sym), LUT_READ2_OFF, LUT_READ2_MAX),
        ("widths", widths, WIDTH_OFF, WIDTH_MAX),
        ("data", data_sec, DATA_OFF, DATA_MAX),
        ("font_read_v110", build_font_block_v110(), FONT_READ_OFF, FONT_READ_MAX),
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
    # r10: no font bytes in the image any more; the loader block carries its two path strings at its tail
    assert budget["font_read_v110"]["len"] <= FONT_CODE_MAX
    _fo = FONT_READ_VA - PLUGIN_LOAD
    assert _fo + FONT_CODE_MAX <= (PATH_FONT_VA - PLUGIN_LOAD) and len(PATH_FONT) <= 0x10 and len(PATH_FONTLOG) <= 0x10
    img[PATH_FONT_VA - PLUGIN_LOAD:PATH_FONT_VA - PLUGIN_LOAD + len(PATH_FONT)] = PATH_FONT
    img[PATH_FONTLOG_VA - PLUGIN_LOAD:PATH_FONTLOG_VA - PLUGIN_LOAD + len(PATH_FONTLOG)] = PATH_FONTLOG
    assert not any(img[RESERVE_OFF:FILMS_OFF]), "r11 reserve must stay zero"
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
        "version": "v10.0-zh-r12", "path": OUT, "size": len(img), "free_128k": 0x20000 - len(img),
        "free_for_new_code": RESERVE_MAX + sum(b["free"] for b in budget.values()),
        "font": {"path": OUT_FONT, "size": len(font_file), "sha256": font_sha, "payload_bytes": FONT_BYTES,
                 "payload_crc32": f"{FONT_CRC32:08x}", "va": hex(FONT_VA), "slot_bytes": FONT_SLOT_BYTES,
                 "pad_lo_va": hex(PAD_LO_VA), "pad_hi_va": hex(PAD_HI_VA), "sd_path": "A:\\G95FONT.BIN"},
        "sha256": sha, "plugin_load": hex(PLUGIN_LOAD), "state_va": hex(STATE_VA),
        "state_magic": hex(STATE_MAGIC), "id_lut_va": hex(ID_LUT_VA),
        "m60_row_va": hex(M60_ROW_VA), "sscan_site": hex(SSCAN_SITE),
        "sscan_target": hex(SSCAN_TARGET), "cap_rec_va": hex(CAP_REC_VA),
        "glyphs": n_glyphs, "max_card_px": max_card_px, "max_card_key": max_card_k,
        "budget": budget,
    }
    with open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8") as fp:
        json.dump(meta, fp, indent=2, ensure_ascii=False)
    print(f"BUILT NOVA v10.0 ZH r12: {OUT} ({len(img)} B) + {OUT_FONT} ({len(font_file)} B, sha256={font_sha}) glyphs={n_glyphs}/254 max_card={max_card_px}/240px ({max_card_k}) plugin sha256={sha}")
    print(f"  font: {FONT_BYTES} B from A:\\G95FONT.BIN -> {FONT_VA:#x}..{PAD_HI_VA:#x} (lower pad, see g95_pad_ref_scan.py); "
          f"reserve for new code = {RESERVE_MAX} B; slack in block windows = {sum(b['free'] for b in budget.values())} B")
    for k in ("installer_v100", "sync_v100", "draw_v100", "bg_task_v100", "vid_apply_v100",
              "sscan_hook_v100", "idgen_v100", "key_stub_v100", "data", "font_read_v110"):
        b = budget[k]
        print(f"  {k:16s}: {b['len']:5d}/{b['max']:5d} (free {b['free']:5d})")


if __name__ == "__main__":
    main()
