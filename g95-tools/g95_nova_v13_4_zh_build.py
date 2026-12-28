#!/usr/bin/env python3
"""G95 NOVA v13.4-zh — Targeted Fix & Live RAM Diagnostic Build over v13.3-zh.

Strictly non-overwriting over v13.3-zh (`693e1a73`), v13.2-zh (`8926788d`), and locked v13.1-zh (`482445da`, Rule 13).
Scoped strictly to fixing/diagnosing existing v13.3-zh issues BEFORE Scheme 1 (per-LUT recipes):
  1. Still green-cast & dark live view fix/diagnostics:
     - Limits `PS_FAM` saturation & 8-band HSL edits to families `0..4` (`PS_FAM_EDIT_COUNT = 5`, matching GX80 `pstyle.c:160`;
       restore still copies all 11 families so `5..10` stay factory ROM).
     - Removes `[0x06393CD0] |= 0x40` (unpaired without `0x04185A4C(0, 0x06393AA0)`); keeps only request bit
       `[0x03EA05F6] |= 0x01` (matching GX80 `pstyle_refresh()`).
     - Fixes `fa_tune_q14` clipping on the `37/43` factory G95 `PS_TONE_RECS` with `sum_y > 16384` (up to `29,568`)
       via precomputed `rec_max_y[43]` & `inv_max_q14[43]` inside `FILM_TAB` (zero DIV, lossless endpoints).
     - Adds read-only `A:\\G95DBG.BIN` (`1,024 B`, magic `DBG1` v1) written safely via `LOWBUF` (`<= 0x140 B` chunks)
       when `REC_STATE == 0 && card_present == 1`: snapshots live `PS_FAM[0]` + `PS_DESC[0..1]` + dirty words
       strictly BEFORE any edit (and on cold boot after `NVF2`), plus live `PS_FAM[0]` + `PS_DESC[0..5]` +
       `ps_ovr_flag [0x03F155CC]` + `S_FT_*` + `S_LUT_ON/FILM/STRENGTH/LAST_FLAGS` + `0x05EC5EA8+0x40..+0x7F` + `fa/fb`.
  2. Gyroflow probe v2 (`A:\\G95GYRO.BIN`, magic `GYP1` v2):
     - Raises short-glitch threshold `10` -> `100` ticks (~1.1 s) so still shutter pulses (e.g. `P1104618.JPG` 16 ticks /
       176 ms) never consume the single-shot video probe.
     - Records unfiltered raw `ptr58` (`sample.ptr` + header `+0x38`) and `raw_ptr5c` (header `+0x3C`) while keeping the
       strict alignment/range guard before dereferencing `ptr58`.
  3. UX clarity labels (ZERO new glyphs — exact same 301/846 Font v2 budget!):
     - `8色微调` -> `分色预设`, `饱和与8色微调` -> `饱和与分色预设`, `8通道HSL分色预设 / 叠加全部24款LUT`, `NOVA V13.4`.
     - `STATE_MAGIC = b"N13I"` forces clean cold reload over `N13H`.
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
import g95_lut_selector_build as S                                # noqa: E402
import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v3_zh_build as V3                                 # noqa: E402
import g95_nova_v8_2_zh_build as V82                              # noqa: E402
import g95_nova_v12_0_zh_build as V120                            # noqa: E402
import g95_nova_v12_3_zh_build as V123                            # noqa: E402
import g95_nova_v13_0_zh_build as V130                            # noqa: E402
import g95_nova_v13_0_2_zh_build as V1302                         # noqa: E402
import g95_nova_v13_1_zh_build as V131                            # noqa: E402
import g95_nova_v13_2_zh_build as V132                            # noqa: E402
import g95_nova_v13_3_zh_build as V133                            # noqa: E402
from g95_nova_v13_3_zh_build import *                             # noqa: F401,F403,E402

OUT_DIR  = os.path.join(BASE, "artifacts/plugins/nova_v13_4_zh")
OUT      = os.path.join(OUT_DIR, "G95LDR.BIN")
OUT_FONT = os.path.join(OUT_DIR, "G95FONT.BIN")

STATE_MAGIC = int.from_bytes(b"N13I", "little")                   # clean cold reload over N13H

# Match GX80 pstyle.c:160 — edit only families 0..4 (restore still copies all 11 ROM families)
PS_FAM_EDIT_COUNT = 5
PS_OVR_FLAG_VA    = 0x03F155CC                                    # literal hit @ 0x0433C914; u8 override selector

# Gyroflow probe v2 parameters
GYRO_VER            = 2
GYRO_MIN_FULL_TICKS = 100                                         # ~1.1 s @ 10.98 ms/poll (reject still shutters)
GB_RAW_PTR58        = 0x2C                                        # inside GYRO_BSS_MAX = 0x40
GB_RAW_PTR5C        = 0x30                                        # inside GYRO_BSS_MAX = 0x40

# Diagnostic RAM snapshot `A:\G95DBG.BIN` (1,024 B, magic DBG1 v1) carved from RESERVE
DBG_MAGIC      = int.from_bytes(b"DBG1", "little")
DBG_VER        = 1
DBG_TOTAL_SZ   = 0x0400                                           # 1,024 B
DBG_CHUNK_SZ   = 0x0140                                           # 320 B (<= 0x148 B proven safe LOWBUF chunk)
DBG_WAIT_TICKS = 4                                                # 4 x 50 ms = 200 ms debounce after slider edit
PATH_DBG       = b"A:\\G95DBG.BIN\x00"

DBG_DUMP_OFF   = V133.RESERVE_OFF                                 # 0xCC20
DBG_DUMP_MAX   = 0x0480                                           # 1,152 B code
DBG_DUMP_VA    = PLUGIN_LOAD + DBG_DUMP_OFF

DBG_BSS_OFF    = DBG_DUMP_OFF + DBG_DUMP_MAX                      # 0xD0A0
DBG_BSS_MAX    = 0x0480                                           # 1,152 B (0x40 ctrl + 0x400 stage)
DBG_BSS_VA     = PLUGIN_LOAD + DBG_BSS_OFF

DBG_PATH_OFF   = DBG_BSS_OFF + DBG_BSS_MAX                        # 0xD520
DBG_PATH_MAX   = 0x0018                                           # 24 B ("A:\\G95DBG.BIN\0")
DBG_PATH_VA    = PLUGIN_LOAD + DBG_PATH_OFF

RESERVE_OFF    = DBG_PATH_OFF + DBG_PATH_MAX                      # 0xD538
RESERVE_MAX    = FILMS_OFF - RESERVE_OFF                          # 6,456 B still free!
assert RESERVE_OFF <= FILMS_OFF

# Offsets inside DBG_BSS_VA
DB_REQ         = 0x00
DB_BOOT_DONE   = 0x04
DB_PRE_VALID   = 0x08
DB_APPLY_CNT   = 0x0C
DB_DUMP_CNT    = 0x10
DB_DIRTY_PRE   = 0x14                                             # u16 set | (u16 req << 16)
DB_DIRTY_POST  = 0x18                                             # u16 set | (u16 req << 16)
DB_LAST_ERR    = 0x1C
DB_WRITTEN     = 0x20
DB_WAIT        = 0x24
DB_STAGE_OFF   = 0x40                                             # 1,024 B staging buffer (ends 0x440 <= 0x480)
DB_STAGE_VA    = DBG_BSS_VA + DB_STAGE_OFF

# FILM_TAB offsets (512 B total; 460 B used, 52 B free)
FT_SRC_CM_OFF  = 0x000                                            # u32[43] (172 B)
FT_MS_OFF      = 0x0AC                                            # i8[6][8] (48 B)
FT_MH_OFF      = 0x0DC                                            # i8[6][8] (48 B)
FT_BMAP_OFF    = 0x10C                                            # u8[16] (16 B)
FT_FLIP_OFF    = 0x11C                                            # u32 (4 B)
FT_MAXY_OFF    = 0x120                                            # u16[43] (86 B): 0 if sum_y<=16384 else sum_y
FT_INVY_OFF    = 0x176                                            # u16[43] (86 B): (16384<<14)//sum_y if >16384 else 16384
assert FT_INVY_OFF + PS_REC_COUNT * 2 <= FILM_TAB_MAX

# v13.4 Strings (ZERO new glyphs vs v13.3-zh!)
V134_STRINGS: dict[str, str] = {
    **V133.V133_STRINGS,
    "about_v": "NOVA V13.4",
    "ht4_0":   "NOVA V13.4",
    "hf5_1":   "饱和与分色预设",
    "ft4":     "分色预设",
    "hft4_0":  "8通道HSL分色预设",
    "hft4_1":  "叠加全部24款LUT",
}
V133_STRINGS = V134_STRINGS
V132_STRINGS = V134_STRINGS
V130_STRINGS = V134_STRINGS
V120_STRINGS = V134_STRINGS

FONT_SLOT_BYTES = FONT_VA = FONT_TAG_VA = FONT_BYTES = FONT_NGLYPHS = FONT_GLYPHS_OFF = FONT_CRC32 = FONT_FILE_BYTES = 0


def _exec_with_v134(fn):
    src_text = inspect.getsource(fn)
    ns = dict(globals())
    exec(src_text, ns)
    return ns[fn.__name__]


def _build_film_tables_v134(prog: bytes, uniq_recs: list[int]) -> tuple[bytes, list[int], list[int]]:
    """Pack FILM_TAB metadata (460 / 512 B) with rec_max_y[43] & inv_max_q14[43] for lossless sum_y > 16384 scaling."""
    buf = bytearray(V133._build_film_tables(uniq_recs))
    max_ys = []
    inv_ys = []
    for i, comm_va in enumerate(uniq_recs):
        off = A.program_common_to_runtime(comm_va) - 0x7FE80000 - 0x04000000
        raw = prog[off : off + 42]
        sum_y = sum(raw[14 + k] << 5 for k in range(28))
        assert 0 < sum_y <= 65535, f"rec[{i}] sum_y out of u16 range: {sum_y}"
        if sum_y > 16384:
            inv_q14 = (16384 << 14) // sum_y
            assert 1 <= inv_q14 <= 16384
            my_val = sum_y
        else:
            inv_q14 = 16384
            my_val = 0
        struct.pack_into("<H", buf, FT_MAXY_OFF + 2 * i, my_val)
        struct.pack_into("<H", buf, FT_INVY_OFF + 2 * i, inv_q14)
        max_ys.append(my_val)
        inv_ys.append(inv_q14)
    return bytes(buf), max_ys, inv_ys


def build_film_apply_v134() -> bytes:
    """Pure ARM Thumb-2 Native Film Fine-Tune Engine v13.4 (0 DIV, exact GX80 fam 0..4, scaled tone, DBG1 snap)."""
    src = [
        "push {r0-r11, lr}",
        "sub sp, #0x24",                                          # SP 8-byte aligned (52 + 36 = 88)

        *S.mm("r11", STATE_VA),
        *S.mm("r10", FILM_TAB_VA),

        # ---- PART 0: One-time pre-edit live RAM snapshot into DBG_BSS_VA ----
        *S.mm("r0", DBG_BSS_VA),
        "ldr r1, [r0, #%d]" % DB_PRE_VALID,
        "cmp r1, #0", "bne fa_snap_done",
        # Save dirty_pre = set_u16 | (req_u16 << 16)
        *S.mm("r1", PS_DIRTY_SET_VA), "ldrh r1, [r1]",
        *S.mm("r2", PS_DIRTY_REQ_VA), "ldrh r2, [r2]",
        "orr r1, r1, r2, lsl #16",
        "str r1, [r0, #%d]" % DB_DIRTY_PRE,
        # Copy live PS_FAM[0] (318 B) -> DB_STAGE_VA + 0x040
        *S.mm("r1", PS_FAM_RT_VA),
        *S.mm("r2", DB_STAGE_VA + 0x040),
        "movw r3, #%d" % (PS_FAM_SIZE // 2),
        "fa_spf:", "ldrh r0, [r1], #2", "strh r0, [r2], #2", "subs r3, #1", "bne fa_spf",
        # Copy live PS_DESC[0..1] (48 B) -> DB_STAGE_VA + 0x2C0
        *S.mm("r1", PS_DESC_RT_VA),
        *S.mm("r2", DB_STAGE_VA + 0x2C0),
        "movs r3, #12",
        "fa_spd:", "ldr r0, [r1], #4", "str r0, [r2], #4", "subs r3, #1", "bne fa_spd",
        *S.mm("r0", DBG_BSS_VA),
        "movs r1, #1", "str r1, [r0, #%d]" % DB_PRE_VALID,
        "fa_snap_done:",

        # ---- PART 1: Restore ALL 11 families from PS_FAM_ROM_VA (keeps 5..10 factory ROM) ----
        *S.mm("r1", PS_FAM_ROM_VA),
        *S.mm("r2", PS_FAM_RT_VA),
        *S.mm("r3", PS_FAM_BYTES // 2),
        "fa_fcp:", "ldrh r0, [r1], #2", "strh r0, [r2], #2", "subs r3, #1", "bne fa_fcp",

        # Global Saturation: ONLY families 0..4 (matching GX80 pstyle.c:160!)
        "ldrb r0, [r11, #%d]" % S_FT_SAT_B,
        "cmp r0, #6", "bls fa_sat_c", "movs r0, #3",
        "fa_sat_c:",
        "cmp r0, #3", "beq fa_hsl",
        "subs r0, #3", "movs r1, #10", "mul r0, r1", "adds r4, r0, #100",
        *S.mm("r5", PS_FAM_RT_VA),
        "movs r6, #%d" % PS_FAM_EDIT_COUNT,
        "fa_sf_lp:",
        "add r7, r5, #0x10", "movs r8, #8",
        "fa_si_lp:",
        "ldrh r0, [r7]", "mul r0, r4",
        "movw r1, #5243", "mul r0, r1", "lsrs r0, r0, #19",
        "cmp r0, #255", "bls fa_si_ok", "movs r0, #255",
        "fa_si_ok:", "strh r0, [r7], #2",
        "subs r8, #1", "bne fa_si_lp",
        "movw r1, #%d" % PS_FAM_SIZE, "add r5, r5, r1",
        "subs r6, #1", "bne fa_sf_lp",

        # 8-Band HSL: ONLY families 0..4 (matching GX80 pstyle.c:160!)
        "fa_hsl:",
        "ldrb r0, [r11, #%d]" % S_FT_HSL_B,
        "cmp r0, #0", "beq fa_tone",
        "cmp r0, #5", "bhi fa_tone",
        "lsls r0, r0, #3",
        "add r1, r10, #%d" % FT_MS_OFF, "add r8, r1, r0",
        "add r1, r10, #%d" % FT_MH_OFF, "add r9, r1, r0",
        *S.mm("r1", FILM_TAB_VA + FT_BMAP_OFF), "str r1, [sp, #0x00]",
        *S.mm("r5", PS_FAM_RT_VA),
        "movs r6, #%d" % PS_FAM_EDIT_COUNT,
        "fa_hf_lp:",
        "movs r4, #0",
        "fa_hs_lp:",
        "ldr r1, [sp, #0x00]", "ldrb r2, [r1, r4]",
        "ldrsb r3, [r8, r2]", "adds r3, r3, #100",
        "ldrsb r7, [r9, r2]",
        "add r0, r5, #0x40", "add.w r0, r0, r4, lsl #1",
        "bl fa_sat_pair",
        "add r0, r5, #0x60", "add.w r0, r0, r4, lsl #1",
        "bl fa_sat_pair",
        "add r0, r5, #0x80", "add.w r0, r0, r4, lsl #1",
        "bl fa_hue_pair",
        "add r0, r5, #0xA0", "add.w r0, r0, r4, lsl #1",
        "bl fa_hue_pair",
        "adds r4, #1", "cmp r4, #16", "blo fa_hs_lp",
        "movw r1, #%d" % PS_FAM_SIZE, "add r5, r5, r1",
        "subs r6, #1", "bne fa_hf_lp",

        # ---- PART 2: Tone Curve Descriptor Table (PS_DESC_RT_VA) ----
        "fa_tone:",
        "ldrb r4, [r11, #%d]" % S_FT_CONT_B,
        "cmp r4, #6", "bls fa_c_ok", "movs r4, #3",
        "fa_c_ok:", "subs r4, #3", "movs r0, #14", "mul r4, r0",
        "ldrb r5, [r11, #%d]" % S_FT_HI_B,
        "cmp r5, #6", "bls fa_h_ok", "movs r5, #3",
        "fa_h_ok:", "subs r5, #3", "mul r5, r0",
        "ldrb r6, [r11, #%d]" % S_FT_SHAD_B,
        "cmp r6, #6", "bls fa_s_ok", "movs r6, #3",
        "fa_s_ok:", "subs r6, #3", "mul r6, r0",

        "orr r0, r4, r5", "orr r0, r0, r6",
        "cmp r0, #0", "bne fa_t_custom",
        *S.mm("r1", PS_DESC_ROM_VA),
        *S.mm("r2", PS_DESC_RT_VA),
        *S.mm("r3", PS_DESC_BYTES // 4),
        "fa_drst:", "ldr r0, [r1], #4", "str r0, [r2], #4", "subs r3, #1", "bne fa_drst",
        "b fa_refresh",

        "fa_t_custom:",
        "str r4, [sp, #0x04]", "str r5, [sp, #0x08]", "str r6, [sp, #0x0C]",
        "ldr r0, [r10, #%d]" % FT_FLIP_OFF,
        "eor r0, r0, #1", "str r0, [r10, #%d]" % FT_FLIP_OFF,
        *S.mm("r1", PS_REC_COUNT * PS_REC_SLOT_SZ),
        "mul r0, r1",
        *S.mm("r1", PS_CBUF_VA),
        "add r8, r1, r0",
        "str r8, [sp, #0x10]",

        # Build all 43 custom 42 B tone records with sum_y > 16384 normalization!
        "movs r9, #0",
        "fa_rec_lp:",
        "lsls r0, r9, #2", "ldr r4, [r10, r0]",
        "orr r4, r4, #0x80000000",
        "movs r0, #%d" % PS_REC_SLOT_SZ, "mul r0, r9, r0",
        "ldr r1, [sp, #0x10]", "add r5, r1, r0",
        # Load rec_max_y[r9] -> [sp, #0x14], inv_max_q14[r9] -> [sp, #0x18]
        "add.w r1, r10, r9, lsl #1",
        "movw r3, #%d" % FT_MAXY_OFF, "ldrh r0, [r1, r3]", "str r0, [sp, #0x14]",
        "movw r3, #%d" % FT_INVY_OFF, "ldrh r0, [r1, r3]", "str r0, [sp, #0x18]",
        "movs r2, #0",
        "fa_hdr_cp:", "ldrb r0, [r4, r2]", "strb r0, [r5, r2]", "adds r2, #1", "cmp r2, #14", "blo fa_hdr_cp",
        "movs r6, #0", "movs r7, #0", "movs r2, #0",
        "fa_k_lp:",
        "add r3, r4, #14", "ldrb r0, [r3, r2]",
        "add r6, r6, r0, lsl #5",
        "mov r0, r6",
        "ldr r1, [sp, #0x14]", "cmp r1, #0", "beq fa_k_nosc",
        "ldr r3, [sp, #0x18]", "mul r0, r0, r3", "movw r3, #8192", "add r0, r0, r3", "lsrs r0, r0, #14",
        "fa_k_nosc:",
        "bl fa_tune_q14",
        "ldr r1, [sp, #0x14]", "cmp r1, #0", "beq fa_k_nosc2",
        "mul r0, r0, r1", "movw r3, #8192", "add r0, r0, r3", "lsrs r0, r0, #14",
        "fa_k_nosc2:",
        "adds r0, r0, #16", "lsrs r0, r0, #5",
        "subs r1, r0, r7",
        "cmp r1, #0", "bge fa_d0", "movs r1, #0",
        "fa_d0:", "cmp r1, #255", "ble fa_d1", "movs r1, #255",
        "fa_d1:",
        "add r3, r5, #14", "strb r1, [r3, r2]",
        "add r7, r7, r1",
        "adds r2, #1", "cmp r2, #28", "blo fa_k_lp",
        "adds r9, #1", "cmp r9, #%d" % PS_REC_COUNT, "blo fa_rec_lp",

        # Update PS_DESC_RT_VA rows 0..44 with cbuf[flip][idx] common VAs
        *S.mm("r4", PS_DESC_ROM_VA),
        *S.mm("r5", PS_DESC_RT_VA),
        "movs r6, #%d" % PS_DESC_ROWS,
        "fa_dw_lp:",
        "ldr r0, [r4, #0]", "str r0, [r5, #0]",
        "ldr r0, [r4, #20]", "str r0, [r5, #20]",
        "movs r7, #4",
        "fa_dp_lp:",
        "ldr r0, [r4, r7]",
        "cmp r0, #0", "beq fa_dp_st",
        "movs r2, #0",
        "fa_lu:",
        "lsls r3, r2, #2", "ldr r1, [r10, r3]",
        "cmp r1, r0", "beq fa_lu_ok",
        "adds r2, #1", "cmp r2, #%d" % PS_REC_COUNT, "blo fa_lu",
        "b fa_dp_st",
        "fa_lu_ok:",
        "movs r1, #%d" % PS_REC_SLOT_SZ, "mul r0, r2, r1",
        "ldr r1, [sp, #0x10]", "add r0, r1, r0",
        "bic r0, r0, #0x80000000",
        "fa_dp_st:", "str r0, [r5, r7]",
        "adds r7, #4", "cmp r7, #20", "blo fa_dp_lp",
        "adds r4, #24", "adds r5, #24",
        "subs r6, #1", "bne fa_dw_lp",

        # ---- PART 3: Clean D-cache + request bit ONLY (remove [0x06393CD0] |= 0x40!) ----
        "fa_refresh:",
        *S.mm("r12", DCACHE_CLEAN),
        *S.mm("r0", PS_FAM_RT_VA & ~0x3F),
        *S.mm("r1", ((PS_FAM_RT_VA + PS_FAM_BYTES + 0x3F) & ~0x3F) - (PS_FAM_RT_VA & ~0x3F)),
        "blx r12",
        *S.mm("r12", DCACHE_CLEAN),
        *S.mm("r0", PS_CBUF_VA & ~0x3F),
        *S.mm("r1", ((PS_CBUF_VA + PS_CBUF_BYTES + 0x3F) & ~0x3F) - (PS_CBUF_VA & ~0x3F)),
        "blx r12",
        *S.mm("r12", DCACHE_CLEAN),
        *S.mm("r0", PS_DESC_RT_VA & ~0x3F),
        *S.mm("r1", ((PS_DESC_RT_VA + PS_DESC_BYTES + 0x3F) & ~0x3F) - (PS_DESC_RT_VA & ~0x3F)),
        "blx r12",
        # Match GX80 pstyle_refresh(): set ONLY request bit [0x03EA05F6] |= 0x01
        *S.mm("r0", PS_DIRTY_REQ_VA), "ldrh r1, [r0]", "orr r1, r1, #0x01", "strh r1, [r0]",

        # Record dirty_post & arm debounced A:\G95DBG.BIN dump
        *S.mm("r0", DBG_BSS_VA),
        *S.mm("r1", PS_DIRTY_SET_VA), "ldrh r1, [r1]",
        *S.mm("r2", PS_DIRTY_REQ_VA), "ldrh r2, [r2]",
        "orr r1, r1, r2, lsl #16",
        "str r1, [r0, #%d]" % DB_DIRTY_POST,
        "ldr r1, [r0, #%d]" % DB_APPLY_CNT, "adds r1, #1", "str r1, [r0, #%d]" % DB_APPLY_CNT,
        "movs r1, #%d" % DBG_WAIT_TICKS, "str r1, [r0, #%d]" % DB_WAIT,
        "movs r1, #1", "str r1, [r0, #%d]" % DB_REQ,
        "add sp, #0x24", "pop {r0-r11, pc}",

        # ---- Helper: scale 2 bytes at [r0] by r3 (70..130) / 100, clamp 0..255 ----
        "fa_sat_pair:",
        "ldrb r1, [r0]", "mul r1, r3", "movw r2, #5243", "mul r1, r2", "lsrs r1, r1, #19",
        "cmp r1, #255", "bls fsp1", "movs r1, #255",
        "fsp1:", "strb r1, [r0]",
        "ldrb r1, [r0, #1]", "mul r1, r3", "mul r1, r2", "lsrs r1, r1, #19",
        "cmp r1, #255", "bls fsp2", "movs r1, #255",
        "fsp2:", "strb r1, [r0, #1]",
        "bx lr",

        # ---- Helper: add signed r7 to 2 signed bytes at [r0], clamp -128..127 ----
        "fa_hue_pair:",
        "ldrsb r1, [r0]", "add r1, r1, r7",
        "cmp r1, #127", "ble fhp1a", "movs r1, #127",
        "fhp1a:", "cmn r1, #128", "bge fhp1b", "mvn r1, #127",
        "fhp1b:", "strb r1, [r0]",
        "ldrsb r1, [r0, #1]", "add r1, r1, r7",
        "cmp r1, #127", "ble fhp2a", "movs r1, #127",
        "fhp2a:", "cmn r1, #128", "bge fhp2b", "mvn r1, #127",
        "fhp2b:", "strb r1, [r0, #1]",
        "bx lr",

        # ---- Helper: exact GX80 feat.c Q14 tune(y) (r0 = y 0..16384; [sp+4..0xC]=c,h,sh; preserves r2..r11) ----
        "fa_tune_q14:",
        "push {r2, r3, r4, r5, lr}",
        "cmp r0, #0", "bge ftq_lo", "movs r0, #0",
        "ftq_lo:", "movw r1, #16384", "cmp r0, r1", "ble ftq_c", "mov r0, r1",
        "ftq_c:",
        "ldr r4, [sp, #0x18]",
        "cmp r4, #0", "beq ftq_sh",
        "movw r2, #7373", "subs r3, r0, r2", "mul r3, r0", "asrs r3, r3, #14",
        "subs r2, r1, r0", "mul r3, r2", "asrs r3, r3, #14",
        "mul r3, r4", "lsls r3, r3, #1", "movw r2, #1311", "mul r3, r2", "asrs r3, r3, #16",
        "add r0, r0, r3",
        "cmp r0, #0", "bge ftq_c1", "movs r0, #0",
        "ftq_c1:", "cmp r0, r1", "ble ftq_sh", "mov r0, r1",
        "ftq_sh:",
        "ldr r4, [sp, #0x20]",
        "cmp r4, #0", "beq ftq_hi",
        "subs r2, r1, r0",
        "mul r3, r0, r2", "lsrs r3, r3, #14",
        "mul r3, r2", "lsrs r3, r3, #14",
        "mul r3, r2", "lsrs r3, r3, #14",
        "movs r2, #3", "mul r3, r4", "mul r3, r2", "movw r2, #1311", "mul r3, r2", "asrs r3, r3, #16",
        "add r0, r0, r3",
        "cmp r0, #0", "bge ftq_s1", "movs r0, #0",
        "ftq_s1:", "cmp r0, r1", "ble ftq_hi", "mov r0, r1",
        "ftq_hi:",
        "ldr r4, [sp, #0x1C]",
        "cmp r4, #0", "beq ftq_done",
        "subs r2, r1, r0",
        "mul r3, r0, r0", "lsrs r3, r3, #14",
        "mul r3, r0", "lsrs r3, r3, #14",
        "mul r3, r2", "lsrs r3, r3, #14",
        "movs r2, #3", "mul r3, r4", "mul r3, r2", "movw r2, #1311", "mul r3, r2", "asrs r3, r3, #16",
        "add r0, r0, r3",
        "cmp r0, #0", "bge ftq_h1", "movs r0, #0",
        "ftq_h1:", "cmp r0, r1", "ble ftq_done", "mov r0, r1",
        "ftq_done:",
        "pop {r2, r3, r4, r5, pc}",
    ]
    code = S.assemble(src, FILM_APPLY_VA, "film_apply_v134")
    assert len(code) <= FILM_FN_MAX, (len(code), FILM_FN_MAX)
    return code


def build_dbg_dump_v134() -> bytes:
    """Read-only diagnostic snapshot writer (`A:\\G95DBG.BIN`, 1,024 B `DBG1` v1) via `LOWBUF` chunks.

    Called from `bg_task_v134` ONLY when `gyro_tick_v134` returned 50 ms (idle).
    Preserves `{r0-r11, lr}` (AAPCS, 8-byte aligned stack, zero DIV, never touches SD while recording!).
    """
    src = [
        "push {r0-r11, lr}",
        "sub sp, #0x44",                                          # SP 8-byte aligned (52 + 68 = 120)

        *S.mm("r11", STATE_VA),
        "ldr r0, [r11, #%d]" % V2.S_MAGIC,
        *S.mm("r1", STATE_MAGIC),
        "cmp r0, r1", "bne dd_ret",

        *S.mm("r0", REC_STATE_VA),
        "ldr r6, [r0]",
        "cmp r6, #0", "bne dd_ret",                               # NEVER touch SD during recording

        *S.mm("r0", FONT_TAG_VA),
        "ldr r0, [r0]",
        *S.mm("r1", FONT_TAG_MAGIC),
        "cmp r0, r1", "bne dd_ret",

        *S.mm("r4", DBG_BSS_VA),
        # Boot snapshot (one-shot, strictly idle & NVF2 ready)
        "ldr r0, [r4, #%d]" % DB_BOOT_DONE,
        "cmp r0, #0", "bne dd_chk_req",
        "movs r0, #0", *S.mm("r12", CARD_PRESENT_FN), "blx r12",
        "cmp r0, #1", "bne dd_ret",
        "ldr r0, [r4, #%d]" % DB_PRE_VALID,
        "cmp r0, #0", "bne dd_boot_arm",
        # Capture boot-time pre_fam0, pre_desc01, dirty_pre
        *S.mm("r1", PS_DIRTY_SET_VA), "ldrh r1, [r1]",
        *S.mm("r2", PS_DIRTY_REQ_VA), "ldrh r2, [r2]",
        "orr r1, r1, r2, lsl #16",
        "str r1, [r4, #%d]" % DB_DIRTY_PRE,
        *S.mm("r1", PS_FAM_RT_VA), *S.mm("r2", DB_STAGE_VA + 0x040), "movw r3, #%d" % (PS_FAM_SIZE // 2),
        "dd_bpf:", "ldrh r0, [r1], #2", "strh r0, [r2], #2", "subs r3, #1", "bne dd_bpf",
        *S.mm("r1", PS_DESC_RT_VA), *S.mm("r2", DB_STAGE_VA + 0x2C0), "movs r3, #12",
        "dd_bpd:", "ldr r0, [r1], #4", "str r0, [r2], #4", "subs r3, #1", "bne dd_bpd",
        "movs r0, #1", "str r0, [r4, #%d]" % DB_PRE_VALID,
        "dd_boot_arm:",
        "movs r0, #1", "str r0, [r4, #%d]" % DB_BOOT_DONE,
        "str r0, [r4, #%d]" % DB_REQ,
        "movs r0, #0", "str r0, [r4, #%d]" % DB_WAIT,
        "b dd_do_write",

        "dd_chk_req:",
        "ldr r0, [r4, #%d]" % DB_REQ,
        "cmp r0, #0", "beq dd_ret",
        "ldr r0, [r4, #%d]" % DB_WAIT,
        "cmp r0, #0", "beq dd_chk_card",
        "subs r0, #1", "str r0, [r4, #%d]" % DB_WAIT,
        "b dd_ret",
        "dd_chk_card:",
        "movs r0, #0", *S.mm("r12", CARD_PRESENT_FN), "blx r12",
        "cmp r0, #1", "bne dd_ret",

        # Populate live fields inside DB_STAGE_VA (preserving pre_fam0 @ +0x040 & pre_desc01 @ +0x2C0!)
        "dd_do_write:",
        *S.mm("r5", DB_STAGE_VA),
        *S.mm("r0", DBG_MAGIC), "str r0, [r5, #0x00]",
        "movs r0, #%d" % DBG_VER, "str r0, [r5, #0x04]",
        "ldr r0, [r4, #%d]" % DB_APPLY_CNT, "str r0, [r5, #0x08]",
        "ldr r0, [r4, #%d]" % DB_PRE_VALID, "str r0, [r5, #0x0C]",
        *S.mm("r0", CAM_MODE_VA), "ldr r0, [r0]", "str r0, [r5, #0x10]",
        "str r6, [r5, #0x14]",                                    # rec_state
        "ldr r0, [r11, #%d]" % V2.S_LUT_ON, "str r0, [r5, #0x18]",
        "ldr r0, [r11, #%d]" % V2.S_FILM, "str r0, [r5, #0x1C]",
        "ldr r0, [r11, #%d]" % V2.S_STRENGTH, "str r0, [r5, #0x20]",
        "ldr r0, [r11, #%d]" % V2.S_LAST_FLAGS, "str r0, [r5, #0x24]",
        # 5 fine-tune bytes + 3 zero pad at +0x28..+0x2F
        "movs r0, #0", "str r0, [r5, #0x28]", "str r0, [r5, #0x2C]",
        "ldrb r0, [r11, #%d]" % S_FT_CONT_B, "strb r0, [r5, #0x28]",
        "ldrb r0, [r11, #%d]" % S_FT_HI_B,   "strb r0, [r5, #0x29]",
        "ldrb r0, [r11, #%d]" % S_FT_SHAD_B, "strb r0, [r5, #0x2A]",
        "ldrb r0, [r11, #%d]" % S_FT_SAT_B,  "strb r0, [r5, #0x2B]",
        "ldrb r0, [r11, #%d]" % S_FT_HSL_B,  "strb r0, [r5, #0x2C]",
        "ldr r0, [r4, #%d]" % DB_DIRTY_PRE,  "str r0, [r5, #0x30]",
        "ldr r0, [r4, #%d]" % DB_DIRTY_POST, "str r0, [r5, #0x34]",
        *S.mm("r1", PS_DIRTY_SET_VA), "ldrh r1, [r1]",
        *S.mm("r2", PS_DIRTY_REQ_VA), "ldrh r2, [r2]",
        "orr r1, r1, r2, lsl #16", "str r1, [r5, #0x38]",
        *S.mm("r0", PS_OVR_FLAG_VA), "ldrb r0, [r0]", "str r0, [r5, #0x3C]",

        # Live post_fam0 (318 B) -> +0x180
        *S.mm("r1", PS_FAM_RT_VA),
        "add.w r2, r5, #0x180",
        "movw r3, #%d" % (PS_FAM_SIZE // 2),
        "dd_pf:", "ldrh r0, [r1], #2", "strh r0, [r2], #2", "subs r3, #1", "bne dd_pf",
        "movs r0, #0", "strh r0, [r2]",

        # Live post_desc05 (6 x 24 B = 144 B = 36 words) -> +0x2F0
        *S.mm("r1", PS_DESC_RT_VA),
        "movw r0, #0x2F0", "add r2, r5, r0",
        "movs r3, #36",
        "dd_pd:", "ldr r0, [r1], #4", "str r0, [r2], #4", "subs r3, #1", "bne dd_pd",

        # Live BIS struct block 0x05EC5EA8+0x40..+0x7F (64 B = 16 words) -> +0x380
        *S.mm("r1", BIS_PTR_BASE_VA + 0x40),
        "movw r0, #0x380", "add r2, r5, r0",
        "movs r3, #16",
        "dd_bis:", "ldr r0, [r1], #4", "str r0, [r2], #4", "subs r3, #1", "bne dd_bis",

        # Tail metadata +0x3C0..+0x3FF
        "movw r0, #0x3C0", "add r2, r5, r0",
        *S.mm("r0", BIS_FLAG_A_VA), "ldrh r0, [r0, #0x02]", "strh r0, [r2, #0x00]",
        *S.mm("r0", BIS_FLAG_B_VA), "ldrh r0, [r0, #0x24]", "strh r0, [r2, #0x02]",
        *S.mm("r1", BIS_PTR_BASE_VA),
        "ldr r0, [r1, #0x54]", "str r0, [r2, #0x04]",
        "ldr r0, [r1, #0x58]", "str r0, [r2, #0x08]",
        "ldr r0, [r1, #0x5C]", "str r0, [r2, #0x0C]",
        "movs r0, #%d" % PS_FAM_EDIT_COUNT, "str r0, [r2, #0x10]",
        *S.mm("r0", FILM_TAB_VA + FT_FLIP_OFF), "ldr r0, [r0]", "str r0, [r2, #0x14]",
        *S.mm("r12", TICK_NOW_VA | 1), "blx r12", "str r0, [r2, #0x18]",
        "movs r0, #0", "str r0, [r2, #0x1C]", "str r0, [r2, #0x20]",
        "ldr r0, [r4, #%d]" % DB_DUMP_CNT, "adds r0, #1", "str r0, [r4, #%d]" % DB_DUMP_CNT,
        "str r0, [r2, #0x24]",

        # Clear DB_REQ before FS write (single-shot per arm, no infinite loop on SD error)
        "movs r0, #0", "str r0, [r4, #%d]" % DB_REQ,

        # FS_PARSE -> FS_OPEN(create/write) -> LOWBUF chunk stream -> FS_CLOSE -> FS_FLUSH
        *S.mm("r0", DBG_PATH_VA), "add r1, sp, #0x2c", "add r2, sp, #0x30",
        f"bl #{FS_PARSE:#x}", "cmp r0, #0", "bne dd_err",
        "movs r0, #1", "str r0, [sp]", "movs r0, #0", "str r0, [sp, #4]",
        "ldr r0, [sp, #0x2c]", "add r1, sp, #0x24", "ldr r2, [sp, #0x30]", "movs r3, #1",
        f"bl #{FS_OPEN:#x}", "cmp r0, #0", "bne dd_err",

        "movs r7, #0",
        "movw r6, #%d" % DBG_TOTAL_SZ,
        "dd_lp:",
        "cmp r7, r6", "bhs dd_close",
        "subs r8, r6, r7",
        *S.mm("r0", DBG_CHUNK_SZ),
        "cmp r8, r0", "bls dd_ck_ok", "mov r8, r0",
        "dd_ck_ok:",
        "add r1, r5, r7", *S.mm("r2", LOWBUF),
        "adds r3, r8, #3", "lsrs r3, r3, #2",
        "dd_cp:", "ldr r0, [r1], #4", "str r0, [r2], #4", "subs r3, #1", "bne dd_cp",
        "movs r0, #0", "str r0, [sp]", "str r0, [sp, #4]",
        "ldr r0, [sp, #0x24]", *S.mm("r1", LOWBUF), "mov r2, r8", "add r3, sp, #0x20",
        f"bl #{FS_WRITE:#x}",
        "cmp r0, #0", "bne dd_werr",
        "ldr r0, [sp, #0x20]", "cmp r0, r8", "bne dd_werr",
        "add r7, r7, r8",
        "b dd_lp",

        "dd_werr:", "str r0, [r4, #%d]" % DB_LAST_ERR,
        "dd_close:", "str r7, [r4, #%d]" % DB_WRITTEN,
        "ldr r0, [sp, #0x24]", "movs r1, #0", f"bl #{FS_CLOSE:#x}",
        f"bl #{FS_FLUSH:#x}",
        "b dd_ret",

        "dd_err:", "str r0, [r4, #%d]" % DB_LAST_ERR,
        "dd_ret:",
        "add sp, #0x44", "pop {r0-r11, pc}",
    ]
    code = S.fix_external_bls(
        S.assemble(src, DBG_DUMP_VA, "dbg_dump_v134"),
        DBG_DUMP_VA, [FS_PARSE, FS_OPEN, FS_WRITE, FS_CLOSE, FS_FLUSH],
    )
    assert len(code) <= DBG_DUMP_MAX, (len(code), DBG_DUMP_MAX)
    return code


def build_bg_task_v134() -> bytes:
    """`bg_task_v132` + idle-only `bl DBG_DUMP_VA` (skipped while recording!)."""
    src_text = inspect.getsource(V82.build_bg_task_v82)
    old_rec = '"cmp r0, #5", "beq bg_loop", "cmp r0, #6", "beq bg_loop",'
    new_rec = '"cmp r0, #0", "bne bg_loop",'
    assert old_rec in src_text
    src_text = src_text.replace(old_rec, new_rec, 1)

    old_pk = '"cmp r8, r1", "beq bg_loop",\n'
    new_pk = '"cmp r8, r1", "beq bg_loop",\n        "ldrb r0, [r5, #%d]" % S_PEEK_B, "cmp r0, #0", "bne bg_loop",\n'
    assert old_pk in src_text
    src_text = src_text.replace(old_pk, new_pk, 1)

    old_slp = '"movs r0, #50", *S.mm("r12", DLY_TSK), "blx r12",'
    new_slp = (
        f'"bl #{GYRO_TICK_VA:#x}", "cmp r0, #50", "bne bg_slp_go", '
        f'"bl #{DBG_DUMP_VA:#x}", "bg_slp_go:", *S.mm("r12", DLY_TSK), "blx r12",'
    )
    assert old_slp in src_text
    src_text = src_text.replace(old_slp, new_slp, 1)

    src_text = src_text.replace(
        'S.fix_external_bls(S.assemble(src, BG_TASK_VA, "bg_task_v82"), BG_TASK_VA, [FS_WRITE_VA])',
        'S.fix_external_bls(S.assemble(src, BG_V132_VA, "bg_task_v134"), BG_V132_VA, [GYRO_TICK_VA, DBG_DUMP_VA, FS_WRITE_VA])',
    )
    ns = dict(globals())
    exec(src_text, ns)
    code = ns["build_bg_task_v82"]()
    assert len(code) <= BG_V132_MAX, (len(code), BG_V132_MAX)
    return code


def build_gyro_tick_v134() -> bytes:
    """GYP1 v2: min_ticks = 100 (~1.1 s), logs unfiltered raw_ptr58 (sample.ptr + hdr+0x38) & raw_ptr5c (hdr+0x3C)."""
    src = inspect.getsource(V132.build_gyro_tick_v132)
    # 1) Clear raw_ptr58 & raw_ptr5c on 0 -> 1 start transition
    old_clr = '"str r0, [r4, #%d]" % GB_LAST_ERR,'
    new_clr = (
        '"str r0, [r4, #%d]" % GB_LAST_ERR,\n'
        '        "str r0, [r4, #%d]" % GB_RAW_PTR58,\n'
        '        "str r0, [r4, #%d]" % GB_RAW_PTR5C,'
    )
    assert old_clr in src
    src = src.replace(old_clr, new_clr, 1)

    # 2) Raise glitch threshold 10 -> 100 (~1.1 s) using GB_SEQ (full_n caps at GYRO_FULL_MAX=64!)
    old_thr = '"ldr r0, [r4, #%d]" % GB_FULL_N,\n        "cmp r0, #10", "bhs gt_to_wait",'
    new_thr = '"ldr r0, [r4, #%d]" % GB_SEQ,\n        "cmp r0, #%d" % GYRO_MIN_FULL_TICKS, "bhs gt_to_wait",'
    assert old_thr in src
    src = src.replace(old_thr, new_thr, 1)

    # 3) Save raw unfiltered ptr58 into [sp, #0x38] + GB_RAW_PTR58, raw_ptr5c into GB_RAW_PTR5C BEFORE range check
    old_ptr = '"ldr r7, [r0, #0x58]",                                    # r7 = bis_ptr (0 if invalid)'
    new_ptr = (
        '"ldr r7, [r0, #0x58]", "str r7, [sp, #0x38]",\n'
        '        "ldr r1, [r4, #%d]" % GB_RAW_PTR58, "cmp r1, #0", "bne gt_rp58_ok", "str r7, [r4, #%d]" % GB_RAW_PTR58, "gt_rp58_ok:",\n'
        '        "ldr r1, [r0, #0x5C]", "ldr r2, [r4, #%d]" % GB_RAW_PTR5C, "cmp r2, #0", "bne gt_rp5c_ok", "str r1, [r4, #%d]" % GB_RAW_PTR5C, "gt_rp5c_ok:",'
    )
    assert old_ptr in src
    src = src.replace(old_ptr, new_ptr, 1)

    # 4) Write raw unfiltered ptr58 into Phase 1 sample.ptr (+0x08) instead of masked r7
    old_sp = '"str r7, [r10, #0x08]",                                   # bis_ptr (0 if invalid)'
    new_sp = '"ldr r0, [sp, #0x38]", "str r0, [r10, #0x08]",'
    assert old_sp in src
    src = src.replace(old_sp, new_sp, 1)

    # 5) Populate header +0x38 = GB_RAW_PTR58, +0x3C = GB_RAW_PTR5C (GYP1 v2!)
    old_rsv = '"movs r0, #0", "str r0, [r5, #0x38]", "str r0, [r5, #0x3C]",'
    new_rsv = (
        '"ldr r0, [r4, #%d]" % GB_RAW_PTR58, "str r0, [r5, #0x38]",\n'
        '        "ldr r0, [r4, #%d]" % GB_RAW_PTR5C, "str r0, [r5, #0x3C]",'
    )
    assert old_rsv in src
    src = src.replace(old_rsv, new_rsv, 1)

    ns = dict(globals())
    exec(src, ns)
    code = ns["build_gyro_tick_v132"]()
    assert len(code) <= GYRO_TICK_MAX, (len(code), GYRO_TICK_MAX)
    return code


def main() -> None:
    global FONT_SLOT_BYTES, FONT_VA, FONT_TAG_VA, FONT_BYTES, FONT_NGLYPHS
    global FONT_GLYPHS_OFF, FONT_CRC32, FONT_FILE_BYTES
    os.makedirs(OUT_DIR, exist_ok=True)
    A.selftest()

    for mod in (V2, V3, V120, V123, V130, V1302, V131, V132, V133):
        for name in ("DATA_OFF", "DATA_MAX", "DATA_VA", "RESERVE_OFF", "RESERVE_MAX"):
            if hasattr(mod, name):
                setattr(mod, name, globals()[name])

    # Build Font v2 strings & bitmaps (reuses v13.3 builder with V134_STRINGS!)
    widths_padded, glyph_bitmaps, data_sec, sym, n_glyphs, seen, rs, n_slots, glyphs_off = _exec_with_v134(V133.build_v133_strings_and_font)()
    font_file, font_payload, glyphs_off_chk, crc = V131.build_font_file_v2(widths_padded, glyph_bitmaps, n_slots)
    assert glyphs_off_chk == glyphs_off
    FONT_SLOT_BYTES, FONT_VA, FONT_TAG_VA = V131.compute_font_layout_v2(len(font_payload))
    FONT_BYTES, FONT_NGLYPHS, FONT_GLYPHS_OFF = len(font_payload), n_slots, glyphs_off
    FONT_CRC32, FONT_FILE_BYTES = crc, len(font_file)
    assert GYRO_BUF_VA + GYRO_CLR_BYTES <= FONT_VA - 0x500, "Gyro buffer guard < 1.25 KiB!"

    for _k in ("FONT_SLOT_BYTES", "FONT_VA", "FONT_TAG_VA", "FONT_BYTES", "FONT_NGLYPHS",
               "FONT_GLYPHS_OFF", "FONT_CRC32", "FONT_FILE_BYTES", "DATA_OFF", "DATA_MAX", "DATA_VA"):
        setattr(V131, _k, globals()[_k])
        setattr(V132, _k, globals()[_k])
        setattr(V133, _k, globals()[_k])
    _exec_with_v134(V131._sync_vas)()

    _prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    _pb   = open(os.path.join(BASE, "firmware/decoded/05_postboot1.bin"), "rb").read()
    fam_rom, desc_rom, uniq_recs = V133._extract_ps_tables()
    film_tab, max_ys, inv_ys = _build_film_tables_v134(_prog, uniq_recs)

    def px_w(txt: str) -> int:
        return sum(widths_padded[seen[ch]] for ch in txt)
    max_card_px, max_card_k = 0, ""
    for k, v in rs.items():
        if k.startswith(("hh", "hf", "hv", "ho", "he", "ht", "hft", "f24_", "vm5h")) and k[-2:] in ("_0", "_1", "_2"):
            w = px_w(v)
            if w > max_card_px:
                max_card_px, max_card_k = w, f"{k}={v!r}"
            assert w <= 240, f"Right-card overflow ({w} > 240 px): {k}={v!r}"

    # Verify firmware anchors
    assert all(b == 0xFF for b in _prog[PAD_FILE_OFF:A.PROGRAM_TAIL_FILE_OFF])
    assert struct.unpack_from("<I", _prog, 0x31C78C)[0] == ST_S2_VA
    assert struct.unpack_from("<I", _prog, 0x31C7A8)[0] == ME_PROMPT_VA
    assert struct.unpack_from("<I", _prog, 0x31C7B0)[0] + 0x41B == ME_LIMIT_VA
    assert struct.unpack_from("<I", _prog, 0x31C8E0)[0] == ME_SEL_VA
    assert struct.unpack_from("<HH", _prog, 0x38B578) == (0xFBB0, 0xF0F1)
    assert struct.unpack_from("<2I", _pb, NAT_LPCM_STR_OFF) == (NAT_LPCM_ORIG_W0, NAT_LPCM_ORIG_W1)
    assert struct.unpack_from("<I", _prog, 0x2C4164)[0] == BIS_PTR_BASE_VA
    assert struct.unpack_from("<I", _prog, 0x3D8398)[0] == BIS_FLAG_A_VA
    assert struct.unpack_from("<I", _prog, 0x25A2CC)[0] == BIS_FLAG_B_VA
    assert struct.unpack_from("<I", _prog, 0x185C50)[0] == PS_DESC_COMM_VA
    assert struct.unpack_from("<I", _prog, 0x33C910)[0] == PS_FAM_COMM_VA
    assert struct.unpack_from("<I", _prog, 0x33C914)[0] == PS_OVR_FLAG_VA
    assert struct.unpack_from("<I", _prog, 0x347020)[0] == 0x06392DA8
    assert struct.unpack_from("<I", _prog, 0x347034)[0] == 0x03EA0000

    # Assemble 10 hooks (ZERO new firmware hooks!)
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

    V130.build_livend_poll_v130 = V1302.build_livend_poll_v1302
    build_inst     = _exec_with_v134(V133.build_installer_v133)
    build_draw     = _exec_with_v134(V133.build_draw_v133)
    build_key      = _exec_with_v134(V133.build_key_stub_v133)
    build_sync     = _exec_with_v134(V120.build_sync_v120)
    build_vid_app  = _exec_with_v134(V123.build_vid_apply_v123)
    build_fw4k     = _exec_with_v134(V123.build_fw4k_hook_v123)
    build_sscan    = _exec_with_v134(V120.build_sscan_hook_v120)
    build_nat_vis  = _exec_with_v134(V120.build_nat_vis_hook_v120)
    build_idgen    = _exec_with_v134(V120.build_idgen_v120)
    build_lut_read = _exec_with_v134(V120.build_lut_pack_read_v120)
    build_font_uh  = _exec_with_v134(V120.build_font_unhook_v120)
    build_font_rd  = _exec_with_v134(V131.build_font_read_v131)
    build_font_blk = lambda: build_font_rd().ljust(UNHOOK_OFF_IN_BLOCK, b"\x00") + build_font_uh()
    build_ta_tramp = _exec_with_v134(V131.build_text_aa_tramp_v131)
    build_ta_v131  = _exec_with_v134(V131.build_text_aa_v131)
    build_bg_tramp = _exec_with_v134(V132.build_bg_task_tramp_v132)

    parts = [
        ("installer_v134",    build_inst(new_key, new_fb, new_live, new_still, new_vis, new_touch, new_sscan, new_fw4k, new_nat1, new_nat2), INST_OFF, INST_MAX),
        ("fs_write",          V2.build_fs_write(),                 FS_WRITE_OFF,    FS_WRITE_MAX),
        ("cfg_read_v130",     V73.build_cfg_read_v73(),            CFG_READ_OFF,    CFG_READ_MAX),
        ("sync_v130",         build_sync(),                        SYNC_OFF,        SYNC_MAX),
        ("helper",            V2.build_helper(),                   HELPER_OFF,      HELPER_MAX),
        ("tramp",             V2.build_tramp(),                    TRAMP_OFF,       TRAMP_MAX),
        ("swap_v96",          V96.build_swap_v96(),                SWAP_OFF,        SWAP_MAX),
        ("text_aa_tramp",     build_ta_tramp(),                    TEXT_OFF,        TEXT_MAX),
        ("toggle",            V31.build_toggle_pill_30(),          TOGGLE_OFF,      TOGGLE_MAX),
        ("fmt_u32_v81",       V81.build_fmt_u32_v81(sym),          FMT_U32_OFF,     FMT_U32_MAX),
        ("draw_v134",         build_draw(sym),                     DRAW_OFF,        DRAW_MAX),
        ("bg_task_tramp",     build_bg_tramp(),                    BG_TASK_OFF,     BG_TASK_MAX),
        ("redraw_v42",        V42.build_redraw_v42(),              REDRAW_OFF,      REDRAW_MAX),
        ("erase",             V31.build_erase_v31(),               ERASE_OFF,       ERASE_MAX),
        ("vid_apply_v130",    build_vid_app(),                     VID_APPLY_OFF,   VID_APPLY_MAX),
        ("touch_hook_v96",    V96.build_touch_hook_v96(),          TOUCH_HOOK_OFF,  TOUCH_HOOK_MAX),
        ("sscan_hook_v130",   build_sscan(sym),                    SSCAN_HOOK_OFF,  SSCAN_HOOK_MAX),
        ("fw4k_hook_v130",    build_fw4k(),                        FW4K_HOOK_OFF,   FW4K_HOOK_MAX),
        ("nat_vis_v130",      build_nat_vis(),                     NAT_VIS_OFF,     NAT_VIS_MAX),
        ("idgen_v130",        build_idgen(sym),                    IDGEN_OFF,       IDGEN_MAX),
        ("ae_night_v84",      V84.build_ae_night_apply_v84(sym),   AE_NIGHT_OFF,    AE_NIGHT_MAX),
        ("live_tramp",        V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt134"),  LIVE_TRAMP_OFF,  LIVE_TRAMP_MAX),
        ("still_tramp",       V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st134"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub_v97",      V97.build_lut_stub_v97(sym),         LUT_STUB_OFF,    LUT_STUB_MAX),
        ("key_stub_v134",     build_key(sym),                      KEY_STUB_OFF,    KEY_STUB_MAX),
        ("vis_hook",          V35.build_vis_hook_v35(),            VIS_HOOK_OFF,    VIS_HOOK_MAX),
        ("vis_reap",          V41.build_vis_reapply_v41(),         VIS_REAP_OFF,    VIS_REAP_MAX),
        ("lut_read",          build_lut_read(sym),                 LUT_READ_OFF,    LUT_READ_MAX),
        ("widths_legacy_pad", b"",                                 WIDTH_OFF,       WIDTH_MAX),
        ("ps_fam_rom",        fam_rom,                             PS_FAM_ROM_OFF,  PS_FAM_PAD_BYTES),
        ("ps_desc_rom",       desc_rom,                            PS_DESC_ROM_OFF, PS_DESC_BYTES),
        ("ps_cbuf",           b"",                                 PS_CBUF_OFF,     PS_CBUF_BYTES),
        ("font_read_v131",    build_font_blk(),                    FONT_READ_OFF,   FONT_READ_MAX),
        ("livend_poll_v130",  V1302.build_livend_poll_v1302(),     LIVEND_OFF,      LIVEND_MAX),
        ("text_aa_v131",      build_ta_v131(FONT_VA, FONT_NGLYPHS, FONT_GLYPHS_OFF), TEXT_V131_OFF, TEXT_V131_MAX),
        ("bg_task_v134",      build_bg_task_v134(),                BG_V132_OFF,     BG_V132_MAX),
        ("gyro_tick_v134",    build_gyro_tick_v134(),              GYRO_TICK_OFF,   GYRO_TICK_MAX),
        ("data_v134",         data_sec,                            DATA_OFF,        DATA_MAX),
        ("film_apply_v134",   build_film_apply_v134(),             FILM_FN_OFF,     FILM_FN_MAX),
        ("film_tab_v134",     film_tab,                            FILM_TAB_OFF,    FILM_TAB_MAX),
        ("dbg_dump_v134",     build_dbg_dump_v134(),               DBG_DUMP_OFF,    DBG_DUMP_MAX),
    ]

    img = bytearray(PLUGIN_SIZE)
    budget = {}
    over = [(n, len(c), m) for n, c, _, m in parts if len(c) > m]
    if over:
        for n, c, _, m in parts:
            print(f"  {n:18s}: {len(c):5d} / {m:5d} (free {m - len(c):5d})")
        raise AssertionError(f"Section overflow: {over}")
    for name, code, off, maxn in parts:
        if code:
            img[off:off + len(code)] = code
        budget[name] = {"off": hex(off), "len": len(code), "max": maxn, "free": maxn - len(code)}

    img[PATHS_OFF:PATHS_OFF + len(V110.V1.PATH_LOG)] = V110.V1.PATH_LOG
    img[PATHS_OFF + 0x18:PATHS_OFF + 0x18 + len(V110.V1.PATH_CFG)] = V110.V1.PATH_CFG
    img[PATHS_OFF + 0x30:PATHS_OFF + 0x30 + len(PATH_LUTS)] = PATH_LUTS
    img[PATH_FONT_VA - PLUGIN_LOAD:PATH_FONT_VA - PLUGIN_LOAD + len(PATH_FONT)] = PATH_FONT
    img[PATH_FONTLOG_VA - PLUGIN_LOAD:PATH_FONTLOG_VA - PLUGIN_LOAD + len(PATH_FONTLOG)] = PATH_FONTLOG
    img[GYRO_PATH_OFF:GYRO_PATH_OFF + len(PATH_GYRO)] = PATH_GYRO
    img[DBG_PATH_OFF:DBG_PATH_OFF + len(PATH_DBG)] = PATH_DBG
    assert not any(img[GYRO_BSS_OFF:GYRO_BSS_OFF + GYRO_BSS_MAX])
    assert not any(img[DBG_BSS_OFF:DBG_BSS_OFF + DBG_BSS_MAX])
    assert not any(img[RESERVE_OFF:FILMS_OFF])
    assert not any(img[WIDTH_OFF:WIDTH_OFF + WIDTH_MAX])

    recs = V110.LSEL.load_pack(V110.V1.NOVALUTS)
    for i, (_, idx, _) in enumerate(V110.ZH.FILMS_ZH):
        off = FILMS_OFF + i * TABLE_BYTES
        img[off:off + TABLE_BYTES] = V110.LSEL.pack_logical(recs[idx][2])

    struct.pack_into("<4sIIIIIII", img, 0, b"G95P", 0x00200001, PLUGIN_SIZE, 0x20, PLUGIN_LOAD, 0, 1, 1)
    struct.pack_into("<I", img, 0x14, zlib.crc32(img) & 0xFFFFFFFF)
    blob = bytes(img)
    sha = hashlib.sha256(blob).hexdigest()
    fsha = hashlib.sha256(font_file).hexdigest()
    open(OUT, "wb").write(blob)
    open(OUT_FONT, "wb").write(font_file)

    scaled_recs = sum(1 for x in max_ys if x > 0)
    meta = {
        "version": "NOVA v13.4-zh",
        "path": OUT,
        "size": len(blob),
        "sha256": sha,
        "state_va": hex(STATE_VA),
        "state_magic": "N13I",
        "plugin_load": hex(PLUGIN_LOAD),
        "font": {
            "version": FONT_V2_VER, "path": OUT_FONT, "size": len(font_file), "sha256": fsha,
            "payload_bytes": FONT_BYTES, "n_slots": FONT_NGLYPHS, "n_glyphs": n_glyphs,
            "max_glyphs": FONT_V2_MAX_GLYPHS, "glyphs_off": FONT_GLYPHS_OFF,
            "payload_crc32": f"{FONT_CRC32:08x}", "va": hex(FONT_VA), "tag_va": hex(FONT_TAG_VA),
            "tag_magic": "NVF2", "slot_bytes": FONT_SLOT_BYTES,
            "free_pad_bytes": FONT_VA - PAD_LO_VA,
            "free_pad_glyphs": (FONT_VA - PAD_LO_VA) // (FONT_GLYPH_SZ + 1),
        },
        "film_finetune": {
            "apply_va": hex(FILM_APPLY_VA), "tab_va": hex(FILM_TAB_VA),
            "ps_fam_rom_va": hex(PS_FAM_ROM_VA), "ps_desc_rom_va": hex(PS_DESC_ROM_VA),
            "ps_cbuf_va": hex(PS_CBUF_VA), "ps_cbuf_cm": hex(PS_CBUF_CM),
            "ps_desc_rt_va": hex(PS_DESC_RT_VA), "ps_fam_rt_va": hex(PS_FAM_RT_VA),
            "ps_fam_edit_count": PS_FAM_EDIT_COUNT,
            "ps_dirty_set_va": hex(PS_DIRTY_SET_VA), "ps_dirty_set_written": False,
            "ps_dirty_req_va": hex(PS_DIRTY_REQ_VA), "ps_ovr_flag_va": hex(PS_OVR_FLAG_VA),
            "s_cont_b": S_FT_CONT_B, "s_hi_b": S_FT_HI_B, "s_shad_b": S_FT_SHAD_B,
            "s_sat_b": S_FT_SAT_B, "s_hsl_b": S_FT_HSL_B,
            "uniq_tone_recs": len(uniq_recs), "scaled_tone_recs": scaled_recs,
            "max_sum_y": max(max_ys),
        },
        "dbg_dump": {
            "va": hex(DBG_DUMP_VA), "bss_va": hex(DBG_BSS_VA),
            "stage_va": hex(DB_STAGE_VA), "path_va": hex(DBG_PATH_VA),
            "total_bytes": DBG_TOTAL_SZ, "chunk_bytes": DBG_CHUNK_SZ,
            "sd_path": "A:\\G95DBG.BIN", "magic": "DBG1", "ver": DBG_VER,
        },
        "gyro_probe": {
            "ver": GYRO_VER, "min_full_ticks": GYRO_MIN_FULL_TICKS,
            "bg_v134_va": hex(BG_V132_VA), "tick_va": hex(GYRO_TICK_VA),
            "path_va": hex(GYRO_PATH_VA), "bss_va": hex(GYRO_BSS_VA),
            "buf_va": hex(GYRO_BUF_VA), "clr_bytes": GYRO_CLR_BYTES,
            "guard_lo_bytes": GYRO_BUF_VA - PAD_LO_VA,
            "guard_hi_bytes": FONT_VA - (GYRO_BUF_VA + GYRO_CLR_BYTES),
            "sd_path": "A:\\G95GYRO.BIN",
        },
        "max_card_px": max_card_px, "max_card_key": max_card_k,
        "data_relocated": {"off": hex(DATA_OFF), "len": len(data_sec), "max": DATA_MAX, "free": DATA_MAX - len(data_sec)},
        "reserve_free": RESERVE_MAX,
        "budget": budget,
    }
    json.dump(meta, open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8"), indent=2, ensure_ascii=False)

    print(f"BUILT NOVA v13.4-zh: {OUT} ({len(blob)} B, sha256={sha[:12]}...)")
    print(f"  G95FONT.BIN v2 : {OUT_FONT} ({len(font_file)} B, sha256={fsha[:12]}..., {n_glyphs}/{FONT_V2_MAX_GLYPHS} glyphs)")
    print(f"  film_apply_v134: {budget['film_apply_v134']['len']}/{budget['film_apply_v134']['max']} B (free {budget['film_apply_v134']['free']}), fam_edit={PS_FAM_EDIT_COUNT}, scaled={scaled_recs}/43")
    print(f"  dbg_dump_v134  : {budget['dbg_dump_v134']['len']}/{budget['dbg_dump_v134']['max']} B (free {budget['dbg_dump_v134']['free']})")
    print(f"  gyro_tick_v134 : {budget['gyro_tick_v134']['len']}/{budget['gyro_tick_v134']['max']} B (free {budget['gyro_tick_v134']['free']}), GYP1 v{GYRO_VER}, min_ticks={GYRO_MIN_FULL_TICKS}")
    print(f"  bg_task_v134   : {budget['bg_task_v134']['len']}/{budget['bg_task_v134']['max']} B (free {budget['bg_task_v134']['free']})")
    print(f"  reserve free   : {RESERVE_MAX:,} B | max_card={max_card_px}/240px ({max_card_k})")


if __name__ == "__main__":
    main()
