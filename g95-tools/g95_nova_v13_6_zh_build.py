#!/usr/bin/env python3
"""G95 NOVA v13.6-zh — Single-Variable Photo Style Refresh Test + Full BIS Struct Diff (`A:\\G95BIS.BIN`).

Strictly non-overwriting over v13.5-zh (`189d121e`), v13.4-zh (`73f09015`), and locked v13.1-zh (`482445da`, Rule 13).
Based directly on real DC-G95 hardware evidence from v13.5-zh (`2026-12-21`):
  - `G95DBG.BIN` (`DBG1 v2`, 747 non-zero B) proved `film_apply_v135` edited `PS_FAM[0]+0x40..+0xBF` (124 B),
    `MakerNote 0x0089 = 1` (Standard = `fam[0]`), yet `[0x03EA05F6]` stayed `0x0001` (never consumed) and
    `P1104626/4627.JPG` showed only ~1.3 LSB shift (matching white `'8:52'`).
  - `G95GYRO.BIN` (`75,712 B`, 23 s) proved `ptr58 = 0x7C1C5944` holds live ~200 Hz ring buffers (`+0x6F4/+0x7B4`),
    which are unsigned variance/energy rings (NOT signed angular velocity); `rt434` & `rt874` stayed `(0,0,0)` with
    stabilizer OFF (`fa = 0x0000`).

Changes vs v13.5-zh:
  1. Single-variable refresh test on `PS_FAM[0..4]`:
     - Re-enables `[0x06393CD0] |= 0x40` (the real dirty bit consumed by `0x04346AFE` -> `0x04185A4C(1, 0x06393AA0)`)
       while KEEPING `PS_FAM_EDIT_COUNT = 5` (families `0..4` only, `5..10` ROM) — isolates whether v13.3-zh's green
       cast came from `fam[5..10]` or from `[0x06393CD0] |= 0x40`!
     - Boosts HSL preset 4 (`浓暖日落`) to unmistakable strength (`sat +55/-50`, `hue +18/-18`) so any real effect
       is obvious in 1 shot.
     - Zero-inits lower-pad `DBG_BSS_VA` via `DB_INIT_MAGIC = b"DB2M"` so `pre_fam0`/`pre_desc01`/`dirty_pre`
       capture cleanly instead of seeing `0xFF` (`0xFFFFFFFF`).
  2. Full BIS struct two-snapshot diff (`A:\\G95BIS.BIN`, `5,120 B`, magic `BIS1` v1):
     - Trims `GYRO_CMP_MAX` `1200 -> 990` (~10.5 s capture) to make room in lower pad for `BIS_SNAP_VA` (`0x847B2A00`)
       and `DB_STAGE_VA` (`0x847B3F00`), keeping `5,312 B` untouched `0xFF` guard below `FONT_VA = 0x847B5800`.
     - Captures `ptr58[0x000..0x8FF]` (`2,304 B`) at `seq == 40` (~0.44 s) and `seq == 240` (~2.64 s), plus
       `0x05F9EC80[0x00..0x3F]` (`fa` + `gyro_yaw.txt` pointer `[+0x1C]`), `ptr68[0..0xBF]`, and `ptr5c[0..0xBF]`.
     - Flushes safely via `LOWBUF` + `DCACHE_CLEAN` when `GB_ACTIVE == 3 && REC_STATE == 0 && card_present == 1`.
  3. Version label `NOVA V13.6` (zero new glyphs); `STATE_MAGIC = b"N13K"`.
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
import g95_nova_v13_4_zh_build as V134                            # noqa: E402
import g95_nova_v13_5_zh_build as V135                            # noqa: E402
from g95_nova_v13_5_zh_build import *                             # noqa: F401,F403,E402

OUT_DIR  = os.path.join(BASE, "artifacts/plugins/nova_v13_6_zh")
OUT      = os.path.join(OUT_DIR, "G95LDR.BIN")
OUT_FONT = os.path.join(OUT_DIR, "G95FONT.BIN")

STATE_MAGIC   = int.from_bytes(b"N13K", "little")
DBG_VER       = 3
DB_INIT_MAGIC = int.from_bytes(b"DB2M", "little")
DB_INIT_OFF   = 0x28                                              # inside DBG_BSS_VA (64 B)

# Boost HSL preset 4 (浓暖日落) to unmistakable demo delta so 1 photo settles refresh definitively!
HSL_PRESETS = list(V133.HSL_PRESETS)
HSL_PRESETS[4] = ([55, 50, 45, -25, -45, -50, 15, 25], [14, 16, 18, -12, -16, -18, 8, 12])

# Lower-pad budget: trim GYRO_CMP_MAX 1200 -> 990 (~10.5 s gyro), carve BIS_SNAP (5,120 B) + DBG1 v3 (1,088 B)
GYRO_CMP_MAX   = 990
GYRO_TOTAL_MAX = GYRO_HDR_SZ + GYRO_FULL_MAX * GYRO_FULL_SZ + GYRO_CMP_MAX * GYRO_CMP_SZ  # 67,312 B
GYRO_CLR_BYTES = 0x10800                                          # 67,584 B -> ends 0x847B2900
assert GYRO_TOTAL_MAX <= GYRO_CLR_BYTES

BIS_MAGIC      = int.from_bytes(b"BIS1", "little")
BIS_VER        = 1
BIS_TOTAL_SZ   = 0x1400                                           # 5,120 B
BIS_CHUNK_SZ   = 0x0140                                           # 320 B
BIS_SEQ_T0     = 40                                               # ~0.44 s after rec start
BIS_SEQ_T1     = 240                                              # ~2.64 s after rec start
PATH_BIS       = b"A:\\G95BIS.BIN\x00"

BIS_SNAP_VA    = GYRO_BUF_VA + GYRO_CLR_BYTES + 0x100             # 0x847B2A00..0x847B3E00 (5,120 B)
DB_STAGE_VA    = BIS_SNAP_VA + BIS_TOTAL_SZ + 0x100               # 0x847B3F00..0x847B4300 (1,024 B)
DBG_BSS_VA     = DB_STAGE_VA + DBG_TOTAL_SZ                       # 0x847B4300..0x847B4340 (64 B)
BIS_BSS_VA     = DBG_BSS_VA + 0x40                                # 0x847B4340..0x847B4380 (64 B)
DBG_PAD_END    = BIS_BSS_VA + 0x40                                # 0x847B4380 (>= 5,248 B below FONT_VA 0x847B5800!)

# Offsets inside BIS_BSS_VA (64 B)
BS_MAGIC   = 0x00   # b"BS1M" once initialized
BS_T0_DONE = 0x04
BS_T1_DONE = 0x08
BS_FLUSHED = 0x0C
BS_ERR     = 0x10
BS_WRITTEN = 0x14
BS_INIT_MAGIC = int.from_bytes(b"BS1M", "little")

# Carve BIS code & path out of RESERVE (0xD538..0xEE70 = 6,456 B free!)
BIS_FN_OFF   = V134.RESERVE_OFF                                   # 0xD538
BIS_FN_MAX   = 0x0600                                             # 1,536 B (bis_snap_v136 + bis_dump_v136)
BIS_SNAP_VA_FN = PLUGIN_LOAD + BIS_FN_OFF
BIS_DUMP_VA_FN = BIS_SNAP_VA_FN + 0x0280                          # +640 B

BIS_PATH_OFF = BIS_FN_OFF + BIS_FN_MAX                            # 0xDB38
BIS_PATH_MAX = 0x0018                                             # 24 B
BIS_PATH_VA  = PLUGIN_LOAD + BIS_PATH_OFF

RESERVE_OFF  = BIS_PATH_OFF + BIS_PATH_MAX                        # 0xDB50
RESERVE_MAX  = FILMS_OFF - RESERVE_OFF                            # 4,896 B still free!
assert RESERVE_OFF <= FILMS_OFF

V136_STRINGS: dict[str, str] = {
    **V135.V135_STRINGS,
    "about_v": "NOVA V13.6",
    "ht4_0":   "NOVA V13.6",
}
V135_STRINGS = V136_STRINGS
V134_STRINGS = V136_STRINGS
V133_STRINGS = V136_STRINGS
V132_STRINGS = V136_STRINGS
V130_STRINGS = V136_STRINGS
V120_STRINGS = V136_STRINGS

FONT_SLOT_BYTES = FONT_VA = FONT_TAG_VA = FONT_BYTES = FONT_NGLYPHS = FONT_GLYPHS_OFF = FONT_CRC32 = FONT_FILE_BYTES = 0


def _exec_with_v136(fn):
    src_text = inspect.getsource(fn)
    ns = dict(globals())
    exec(src_text, ns)
    return ns[fn.__name__]


def build_bis_snap_v136() -> bytes:
    """Called from `gyro_tick_v136` after each sample (captures t0 @ seq=40 and t1 @ seq=240 into `BIS_SNAP_VA`).
    Preserves ALL registers `{r0-r11, lr}`! Fail-closed on `NVF2` and `[0x7C000000, 0x7E000000)`!
    """
    src = [
        "push {r0-r11, lr}",
        *S.mm("r0", FONT_TAG_VA), "ldr r0, [r0]", *S.mm("r1", FONT_TAG_MAGIC), "cmp r0, r1", "bne bs_ret",

        # Lazy init BIS_BSS_VA (lower pad starts 0xFF!)
        *S.mm("r4", BIS_BSS_VA),
        "ldr r0, [r4, #%d]" % BS_MAGIC, *S.mm("r1", BS_INIT_MAGIC), "cmp r0, r1", "beq bs_inited",
        "movs r0, #0", "movs r2, #16", "mov r3, r4",
        "bs_zb:", "str r0, [r3], #4", "subs r2, #1", "bne bs_zb",
        "str r1, [r4, #%d]" % BS_MAGIC,
        # Clear BIS_SNAP_VA header (64 B)
        *S.mm("r3", BIS_SNAP_VA), "movs r2, #16",
        "bs_zh:", "str r0, [r3], #4", "subs r2, #1", "bne bs_zh",
        *S.mm("r0", BIS_MAGIC), *S.mm("r3", BIS_SNAP_VA), "str r0, [r3, #0x00]",
        "movs r0, #%d" % BIS_VER, "str r0, [r3, #0x04]",
        "bs_inited:",

        "ldr r0, [r4, #%d]" % BS_FLUSHED, "cmp r0, #0", "bne bs_ret",
        *S.mm("r5", GYRO_BSS_VA),
        "ldr r6, [r5, #%d]" % GB_SEQ,
        *S.mm("r7", BIS_SNAP_VA),

        # Check t0 (seq >= 40 and t0_done == 0)
        "ldr r0, [r4, #%d]" % BS_T0_DONE, "cmp r0, #0", "bne bs_chk_t1",
        "cmp r6, #%d" % BIS_SEQ_T0, "blo bs_ret",
        "movs r0, #1", "str r0, [r4, #%d]" % BS_T0_DONE,
        *S.mm("r8", BIS_PTR_BASE_VA),
        "ldr r9, [r8, #0x58]", "str r9, [r7, #0x08]",             # ptr58
        "ldr r0, [r8, #0x5C]", "str r0, [r7, #0x0C]",             # ptr5c
        "ldr r0, [r8, #0x68]", "str r0, [r7, #0x10]",             # ptr68
        *S.mm("r0", BIS_FLAG_A_VA), "ldrh r0, [r0, #0x02]", "strh r0, [r7, #0x14]",
        *S.mm("r0", BIS_FLAG_B_VA), "ldrh r0, [r0, #0x24]", "strh r0, [r7, #0x16]",
        *S.mm("r12", TICK_NOW_VA | 1), "blx r12", "str r0, [r7, #0x1C]",
        "ldr r0, [r5, #%d]" % GB_REC0, "str r0, [r7, #0x24]",
        "mov r0, r9", "bl bs_chk_heap", "cmp r0, #0", "beq bs_ret",
        "mov r1, r9", "add r2, r7, #0x40", "movw r3, #576",       # 2,304 B = 576 words
        "bs_c0:", "ldr r0, [r1], #4", "str r0, [r2], #4", "subs r3, #1", "bne bs_c0",
        "b bs_ret",

        # Check t1 (seq >= 240 and t1_done == 0)
        "bs_chk_t1:",
        "ldr r0, [r4, #%d]" % BS_T1_DONE, "cmp r0, #0", "bne bs_ret",
        "cmp r6, #%d" % BIS_SEQ_T1, "blo bs_ret",
        "movs r0, #1", "str r0, [r4, #%d]" % BS_T1_DONE,
        *S.mm("r8", BIS_PTR_BASE_VA),
        "ldr r9, [r8, #0x58]",
        *S.mm("r0", BIS_FLAG_A_VA), "ldrh r0, [r0, #0x02]", "strh r0, [r7, #0x18]",
        *S.mm("r0", BIS_FLAG_B_VA), "ldrh r0, [r0, #0x24]", "strh r0, [r7, #0x1A]",
        *S.mm("r12", TICK_NOW_VA | 1), "blx r12", "str r0, [r7, #0x20]",
        # ptr58[0..0x8FF] -> +0x940
        "mov r0, r9", "bl bs_chk_heap", "cmp r0, #0", "beq bs_t1_fa",
        "mov r1, r9", "movw r0, #0x940", "add r2, r7, r0", "movw r3, #576",
        "bs_c1:", "ldr r0, [r1], #4", "str r0, [r2], #4", "subs r3, #1", "bne bs_c1",
        # 0x05F9EC80[0..0x3F] -> +0x1240 (includes gyro_yaw.txt ptr @ +0x1C!)
        "bs_t1_fa:",
        *S.mm("r1", BIS_FLAG_A_VA), "ldr r0, [r1, #0x1C]", "str r0, [r7, #0x28]",
        "movw r0, #0x1240", "add r2, r7, r0", "movs r3, #16",
        "bs_cfa:", "ldr r0, [r1], #4", "str r0, [r2], #4", "subs r3, #1", "bne bs_cfa",
        # ptr68[0..0xBF] -> +0x1280
        "ldr r9, [r8, #0x68]", "mov r0, r9", "bl bs_chk_heap", "cmp r0, #0", "beq bs_t1_5c",
        "mov r1, r9", "movw r0, #0x1280", "add r2, r7, r0", "movs r3, #48",
        "bs_c68:", "ldr r0, [r1], #4", "str r0, [r2], #4", "subs r3, #1", "bne bs_c68",
        # ptr5c[0..0xBF] -> +0x1340
        "bs_t1_5c:",
        "ldr r9, [r8, #0x5C]", "mov r0, r9", "bl bs_chk_heap", "cmp r0, #0", "beq bs_ret",
        "mov r1, r9", "movw r0, #0x1340", "add r2, r7, r0", "movs r3, #48",
        "bs_c5c:", "ldr r0, [r1], #4", "str r0, [r2], #4", "subs r3, #1", "bne bs_c5c",
        "b bs_ret",

        # Helper: return r0=1 iff 4B-aligned inside [BIS_HEAP_LO, BIS_HEAP_HI)
        "bs_chk_heap:",
        "ands r1, r0, #3", "bne bch_no",
        *S.mm("r1", BIS_HEAP_LO), "cmp r0, r1", "blo bch_no",
        *S.mm("r1", BIS_HEAP_HI), "cmp r0, r1", "bhs bch_no",
        "movs r0, #1", "bx lr",
        "bch_no:", "movs r0, #0", "bx lr",

        "bs_ret:", "pop {r0-r11, pc}",
    ]
    code = S.assemble(src, BIS_SNAP_VA_FN, "bis_snap_v136")
    assert len(code) <= 0x280, (len(code), 0x280)
    return code


def build_bis_dump_v136() -> bytes:
    """Idle-only flusher for `A:\\G95BIS.BIN` (5,120 B via `LOWBUF` + `DCACHE_CLEAN`). Runs once `t0_done && GB_ACTIVE==3`."""
    src = [
        "push {r0-r11, lr}",
        "sub sp, #0x44",
        *S.mm("r11", STATE_VA), "ldr r0, [r11, #%d]" % V2.S_MAGIC, *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "bne bd_ret",
        *S.mm("r0", REC_STATE_VA), "ldr r0, [r0]", "cmp r0, #0", "bne bd_ret",
        *S.mm("r0", FONT_TAG_VA), "ldr r0, [r0]", *S.mm("r1", FONT_TAG_MAGIC), "cmp r0, r1", "bne bd_ret",
        *S.mm("r4", BIS_BSS_VA),
        "ldr r0, [r4, #%d]" % BS_MAGIC, *S.mm("r1", BS_INIT_MAGIC), "cmp r0, r1", "bne bd_ret",
        "ldr r0, [r4, #%d]" % BS_FLUSHED, "cmp r0, #0", "bne bd_ret",
        "ldr r0, [r4, #%d]" % BS_T0_DONE, "cmp r0, #0", "beq bd_ret",
        *S.mm("r0", GYRO_BSS_VA), "ldr r0, [r0, #%d]" % GB_ACTIVE, "cmp r0, #3", "bne bd_ret",
        "movs r0, #0", *S.mm("r12", CARD_PRESENT_FN), "blx r12", "cmp r0, #1", "bne bd_ret",

        "movs r0, #1", "str r0, [r4, #%d]" % BS_FLUSHED,
        *S.mm("r5", BIS_SNAP_VA),
        *S.mm("r0", BIS_PATH_VA), "add r1, sp, #0x2c", "add r2, sp, #0x30",
        f"bl #{FS_PARSE:#x}", "cmp r0, #0", "bne bd_err",
        "movs r0, #1", "str r0, [sp]", "movs r0, #0", "str r0, [sp, #4]",
        "ldr r0, [sp, #0x2c]", "add r1, sp, #0x24", "ldr r2, [sp, #0x30]", "movs r3, #1",
        f"bl #{FS_OPEN:#x}", "cmp r0, #0", "bne bd_err",
        "movs r7, #0", *S.mm("r6", BIS_TOTAL_SZ),
        "bd_lp:",
        "cmp r7, r6", "bhs bd_close",
        "subs r8, r6, r7", *S.mm("r0", BIS_CHUNK_SZ), "cmp r8, r0", "bls bd_ok", "mov r8, r0",
        "bd_ok:",
        "add r1, r5, r7", *S.mm("r2", LOWBUF), "adds r3, r8, #3", "lsrs r3, r3, #2",
        "bd_cp:", "ldr r0, [r1], #4", "str r0, [r2], #4", "subs r3, #1", "bne bd_cp",
        *S.mm("r12", DCACHE_CLEAN), *S.mm("r0", LOWBUF & ~0x3F), *S.mm("r1", 0x180), "blx r12",
        "movs r0, #0", "str r0, [sp]", "str r0, [sp, #4]",
        "ldr r0, [sp, #0x24]", *S.mm("r1", LOWBUF), "mov r2, r8", "add r3, sp, #0x20",
        f"bl #{FS_WRITE:#x}", "cmp r0, #0", "bne bd_werr",
        "ldr r0, [sp, #0x20]", "cmp r0, r8", "bne bd_werr",
        "add r7, r7, r8", "b bd_lp",
        "bd_werr:", "str r0, [r4, #%d]" % BS_ERR,
        "bd_close:", "str r7, [r4, #%d]" % BS_WRITTEN,
        "ldr r0, [sp, #0x24]", "movs r1, #0", f"bl #{FS_CLOSE:#x}",
        f"bl #{FS_FLUSH:#x}",
        "b bd_ret",
        "bd_err:", "str r0, [r4, #%d]" % BS_ERR,
        "bd_ret:", "add sp, #0x44", "pop {r0-r11, pc}",
    ]
    code = S.fix_external_bls(
        S.assemble(src, BIS_DUMP_VA_FN, "bis_dump_v136"),
        BIS_DUMP_VA_FN, [FS_PARSE, FS_OPEN, FS_WRITE, FS_CLOSE, FS_FLUSH],
    )
    assert len(code) <= BIS_FN_MAX - 0x280, (len(code), BIS_FN_MAX - 0x280)
    return code


def build_gyro_tick_v136() -> bytes:
    """`gyro_tick_v135` + 1 `bl BIS_SNAP_VA_FN` right after sample increment (`gt_p1_tail` & `gt_p2_tail`)."""
    src = inspect.getsource(V135.build_gyro_tick_v135)
    # Inject `bl BIS_SNAP_VA_FN` right before `gt_ret10:` return!
    anchor = '    ns = dict(globals())\n    exec(src, ns)\n    return ns["build_gyro_tick_v134"]()'
    inject = (
        '    _o_bs = \'        "gt_ret10:",\'\n'
        '    _n_bs = f\'        "gt_ret10:", "bl #{BIS_SNAP_VA_FN:#x}",\'\n'
        '    src = src.replace("exec(src, ns)", "src = src.replace(\\"\\\\\\"gt_ret10:\\\\\\",\\", \\"\\\\\\"gt_ret10:\\\\\\", f\\\\\\"bl #{BIS_SNAP_VA_FN:#x}\\\\\\",\\", 1); exec(src, ns)", 1)\n'
        '    ns = dict(globals())\n'
        '    exec(src, ns)\n'
        '    return ns["build_gyro_tick_v134"]()'
    )
    # Simpler & cleaner: patch V132 directly (same exact 5 small replacements + BIS hook)!
    gsrc = inspect.getsource(V132.build_gyro_tick_v132)
    gsrc = gsrc.replace(
        '"str r0, [r4, #%d]" % GB_LAST_ERR,',
        '"str r0, [r4, #%d]" % GB_LAST_ERR,\n        "str r0, [r4, #%d]" % GB_RAW_PTR58,\n        "str r0, [r4, #%d]" % GB_RAW_PTR5C,', 1)
    gsrc = gsrc.replace(
        '"ldr r0, [r4, #%d]" % GB_FULL_N,\n        "cmp r0, #10", "bhs gt_to_wait",',
        '"ldr r0, [r4, #%d]" % GB_SEQ,\n        "cmp r0, #%d" % GYRO_MIN_FULL_TICKS, "bhs gt_to_wait",', 1)
    gsrc = gsrc.replace(
        '"ldr r7, [r0, #0x58]",                                    # r7 = bis_ptr (0 if invalid)',
        '"ldr r7, [r0, #0x58]", "str r7, [sp, #0x38]",\n'
        '        "ldr r1, [r4, #%d]" % GB_RAW_PTR58, "cmp r1, #0", "bne gt_rp58_ok", "str r7, [r4, #%d]" % GB_RAW_PTR58, "gt_rp58_ok:",\n'
        '        "ldr r1, [r0, #0x5C]", "ldr r2, [r4, #%d]" % GB_RAW_PTR5C, "cmp r2, #0", "bne gt_rp5c_ok", "str r1, [r4, #%d]" % GB_RAW_PTR5C, "gt_rp5c_ok:",', 1)
    gsrc = gsrc.replace(
        '*S.mm("r0", 0x80000000), "cmp r7, r0", "blo gt_bad_ptr",',
        '*S.mm("r0", BIS_HEAP_LO), "cmp r7, r0", "blo gt_bad_ptr",\n'
        '        *S.mm("r0", BIS_HEAP_HI), "cmp r7, r0", "blo gt_ptr_ok",\n'
        '        *S.mm("r0", 0x80000000), "cmp r7, r0", "blo gt_bad_ptr",', 1)
    gsrc = gsrc.replace(
        '"str r7, [r10, #0x08]",                                   # bis_ptr (0 if invalid)',
        '"ldr r0, [sp, #0x38]", "str r0, [r10, #0x08]",', 1)
    gsrc = gsrc.replace(
        '"movs r0, #0", "str r0, [r5, #0x38]", "str r0, [r5, #0x3C]",',
        '"ldr r0, [r4, #%d]" % GB_RAW_PTR58, "str r0, [r5, #0x38]",\n        "ldr r0, [r4, #%d]" % GB_RAW_PTR5C, "str r0, [r5, #0x3C]",', 1)
    gsrc = gsrc.replace(
        '"gt_ret10:",\n        "movs r0, #10",',
        f'"gt_ret10:",\n        "bl #{BIS_SNAP_VA_FN:#x}",\n        "movs r0, #10",', 1)
    gsrc = gsrc.replace(
        'GYRO_TICK_VA, [FS_PARSE, FS_OPEN, FS_WRITE, FS_CLOSE, FS_FLUSH],',
        'GYRO_TICK_VA, [FS_PARSE, FS_OPEN, FS_WRITE, FS_CLOSE, FS_FLUSH, BIS_SNAP_VA_FN],', 1)
    ns = dict(globals())
    exec(gsrc, ns)
    return ns["build_gyro_tick_v132"]()


def build_bg_task_v136() -> bytes:
    """`bg_task_v134` + idle-only `bl BIS_DUMP_VA_FN` right after `bl DBG_DUMP_VA`."""
    src_text = inspect.getsource(V82.build_bg_task_v82)
    src_text = src_text.replace('"cmp r0, #5", "beq bg_loop", "cmp r0, #6", "beq bg_loop",', '"cmp r0, #0", "bne bg_loop",', 1)
    src_text = src_text.replace(
        '"cmp r8, r1", "beq bg_loop",\n',
        '"cmp r8, r1", "beq bg_loop",\n        "ldrb r0, [r5, #%d]" % S_PEEK_B, "cmp r0, #0", "bne bg_loop",\n', 1)
    src_text = src_text.replace(
        '"movs r0, #50", *S.mm("r12", DLY_TSK), "blx r12",',
        f'"bl #{GYRO_TICK_VA:#x}", "cmp r0, #50", "bne bg_slp_go", '
        f'"bl #{DBG_DUMP_VA:#x}", "bl #{BIS_DUMP_VA_FN:#x}", "bg_slp_go:", *S.mm("r12", DLY_TSK), "blx r12",', 1)
    src_text = src_text.replace(
        'S.fix_external_bls(S.assemble(src, BG_TASK_VA, "bg_task_v82"), BG_TASK_VA, [FS_WRITE_VA])',
        'S.fix_external_bls(S.assemble(src, BG_V132_VA, "bg_task_v136"), BG_V132_VA, [GYRO_TICK_VA, DBG_DUMP_VA, BIS_DUMP_VA_FN, FS_WRITE_VA])', 1)
    ns = dict(globals())
    exec(src_text, ns)
    code = ns["build_bg_task_v82"]()
    assert len(code) <= BG_V132_MAX, (len(code), BG_V132_MAX)
    return code


def build_film_apply_v136() -> bytes:
    """Single-variable refresh test: keeps `PS_FAM_EDIT_COUNT=5`, re-enables `[0x06393CD0] |= 0x40`,
    and lazy-inits lower-pad `DBG_BSS_VA` via `DB_INIT_MAGIC = b'DB2M'`!"""
    src = inspect.getsource(V134.build_film_apply_v134)
    old_pre = (
        '        # ---- PART 0: One-time pre-edit live RAM snapshot into DBG_BSS_VA ----\n'
        '        *S.mm("r0", DBG_BSS_VA),'
    )
    new_pre = (
        '        *S.mm("r0", FONT_TAG_VA), "ldr r0, [r0]", *S.mm("r1", FONT_TAG_MAGIC), "cmp r0, r1", "bne fa_snap_done",\n'
        '        *S.mm("r0", DBG_BSS_VA),\n'
        '        "ldr r1, [r0, #%d]" % DB_INIT_OFF, *S.mm("r2", DB_INIT_MAGIC), "cmp r1, r2", "beq fa_db_ok",\n'
        '        "movs r1, #0", "movs r3, #16", "mov r4, r0",\n'
        '        "fa_zb:", "str r1, [r4], #4", "subs r3, #1", "bne fa_zb",\n'
        '        "str r2, [r0, #%d]" % DB_INIT_OFF,\n'
        '        "fa_db_ok:",'
    )
    old_ref = '        *S.mm("r0", PS_DIRTY_REQ_VA), "ldrh r1, [r0]", "orr r1, r1, #0x01", "strh r1, [r0]",'
    new_ref = (
        '        *S.mm("r0", PS_DIRTY_SET_VA), "ldrh r1, [r0]", "orr r1, r1, #0x40", "strh r1, [r0]",\n'
        '        *S.mm("r0", PS_DIRTY_REQ_VA), "ldrh r1, [r0]", "orr r1, r1, #0x01", "strh r1, [r0]",'
    )
    old_post = (
        '        # Record dirty_post & arm debounced A:\\G95DBG.BIN dump\n'
        '        *S.mm("r0", DBG_BSS_VA),'
    )
    new_post = (
        '        *S.mm("r0", FONT_TAG_VA), "ldr r0, [r0]", *S.mm("r1", FONT_TAG_MAGIC), "cmp r0, r1", "bne fa_done_ret",\n'
        '        *S.mm("r0", DBG_BSS_VA),'
    )
    old_ret = '        "add sp, #0x24", "pop {r0-r11, pc}",'
    new_ret = '        "fa_done_ret:",\n        "add sp, #0x24", "pop {r0-r11, pc}",'
    assert old_pre in src and old_ref in src and old_post in src and old_ret in src
    src = src.replace(old_pre, new_pre, 1).replace(old_ref, new_ref, 1).replace(old_post, new_post, 1).replace(old_ret, new_ret, 1)
    ns = dict(globals())
    exec(src, ns)
    return ns["build_film_apply_v134"]()


def build_dbg_dump_v136() -> bytes:
    """`dbg_dump_v135` + lazy-init lower-pad `DBG_BSS_VA` via `DB_INIT_MAGIC = b'DB2M'`!"""
    src = inspect.getsource(V134.build_dbg_dump_v134)
    old_bss = '        *S.mm("r4", DBG_BSS_VA),'
    new_bss = (
        '        *S.mm("r4", DBG_BSS_VA),\n'
        '        "ldr r0, [r4, #%d]" % DB_INIT_OFF, *S.mm("r1", DB_INIT_MAGIC), "cmp r0, r1", "beq dd_db_ok",\n'
        '        "movs r0, #0", "movs r2, #16", "mov r3, r4",\n'
        '        "dd_zb:", "str r0, [r3], #4", "subs r2, #1", "bne dd_zb",\n'
        '        "str r1, [r4, #%d]" % DB_INIT_OFF,\n'
        '        "dd_db_ok:",'
    )
    old_tk = '*S.mm("r12", TICK_NOW_VA | 1), "blx r12", "str r0, [r2, #0x18]",'
    new_tk = '"mov r9, r2", *S.mm("r12", TICK_NOW_VA | 1), "blx r12", "mov r2, r9", "str r0, [r2, #0x18]",'
    old_wr = (
        '        "movs r0, #0", "str r0, [sp]", "str r0, [sp, #4]",\n'
        '        "ldr r0, [sp, #0x24]", *S.mm("r1", LOWBUF), "mov r2, r8", "add r3, sp, #0x20",\n'
        '        f"bl #{FS_WRITE:#x}",'
    )
    new_wr = (
        '        *S.mm("r12", DCACHE_CLEAN), *S.mm("r0", LOWBUF & ~0x3F), *S.mm("r1", 0x180), "blx r12",\n'
        '        "movs r0, #0", "str r0, [sp]", "str r0, [sp, #4]",\n'
        '        "ldr r0, [sp, #0x24]", *S.mm("r1", LOWBUF), "mov r2, r8", "add r3, sp, #0x20",\n'
        '        f"bl #{FS_WRITE:#x}",'
    )
    assert old_bss in src and old_tk in src and old_wr in src
    src = src.replace(old_bss, new_bss, 1).replace(old_tk, new_tk, 1).replace(old_wr, new_wr, 1)
    ns = dict(globals())
    exec(src, ns)
    return ns["build_dbg_dump_v134"]()


def main() -> None:
    global FONT_SLOT_BYTES, FONT_VA, FONT_TAG_VA, FONT_BYTES, FONT_NGLYPHS
    global FONT_GLYPHS_OFF, FONT_CRC32, FONT_FILE_BYTES
    os.makedirs(OUT_DIR, exist_ok=True)
    A.selftest()

    for mod in (V2, V3, V120, V123, V130, V1302, V131, V132, V133, V134, V135):
        for name in ("DATA_OFF", "DATA_MAX", "DATA_VA", "RESERVE_OFF", "RESERVE_MAX"):
            if hasattr(mod, name):
                setattr(mod, name, globals()[name])

    widths_padded, glyph_bitmaps, data_sec, sym, n_glyphs, seen, rs, n_slots, glyphs_off = _exec_with_v136(V133.build_v133_strings_and_font)()
    font_file, font_payload, glyphs_off_chk, crc = V131.build_font_file_v2(widths_padded, glyph_bitmaps, n_slots)
    assert glyphs_off_chk == glyphs_off
    FONT_SLOT_BYTES, FONT_VA, FONT_TAG_VA = V131.compute_font_layout_v2(len(font_payload))
    FONT_BYTES, FONT_NGLYPHS, FONT_GLYPHS_OFF = len(font_payload), n_slots, glyphs_off
    FONT_CRC32, FONT_FILE_BYTES = crc, len(font_file)
    assert DBG_PAD_END <= FONT_VA - 0x500

    for _k in ("FONT_SLOT_BYTES", "FONT_VA", "FONT_TAG_VA", "FONT_BYTES", "FONT_NGLYPHS",
               "FONT_GLYPHS_OFF", "FONT_CRC32", "FONT_FILE_BYTES", "DATA_OFF", "DATA_MAX", "DATA_VA"):
        for mod in (V131, V132, V133, V134, V135):
            setattr(mod, _k, globals()[_k])
    _exec_with_v136(V131._sync_vas)()

    _prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    _pb   = open(os.path.join(BASE, "firmware/decoded/05_postboot1.bin"), "rb").read()
    fam_rom, desc_rom, uniq_recs = V133._extract_ps_tables()
    # Patch V133.HSL_PRESETS inside _build_film_tables call!
    V133.HSL_PRESETS = HSL_PRESETS
    film_tab, max_ys, _ = V134._build_film_tables_v134(_prog, uniq_recs)

    def px_w(txt: str) -> int:
        return sum(widths_padded[seen[ch]] for ch in txt)
    max_card_px, max_card_k = 0, ""
    for k, v in rs.items():
        if k.startswith(("hh", "hf", "hv", "ho", "he", "ht", "hft", "f24_", "vm5h")) and k[-2:] in ("_0", "_1", "_2"):
            w = px_w(v)
            if w > max_card_px:
                max_card_px, max_card_k = w, f"{k}={v!r}"
            assert w <= 240, f"Right-card overflow ({w} > 240 px): {k}={v!r}"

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
    build_inst     = _exec_with_v136(V133.build_installer_v133)
    build_draw     = _exec_with_v136(V133.build_draw_v133)
    build_key      = _exec_with_v136(V133.build_key_stub_v133)
    build_sync     = _exec_with_v136(V120.build_sync_v120)
    build_vid_app  = _exec_with_v136(V123.build_vid_apply_v123)
    build_fw4k     = _exec_with_v136(V123.build_fw4k_hook_v123)
    build_sscan    = _exec_with_v136(V120.build_sscan_hook_v120)
    build_nat_vis  = _exec_with_v136(V120.build_nat_vis_hook_v120)
    build_idgen    = _exec_with_v136(V120.build_idgen_v120)
    build_lut_read = _exec_with_v136(V120.build_lut_pack_read_v120)
    build_font_uh  = _exec_with_v136(V120.build_font_unhook_v120)
    build_font_rd  = _exec_with_v136(V131.build_font_read_v131)
    build_font_blk = lambda: build_font_rd().ljust(UNHOOK_OFF_IN_BLOCK, b"\x00") + build_font_uh()
    build_ta_tramp = _exec_with_v136(V131.build_text_aa_tramp_v131)
    build_ta_v131  = _exec_with_v136(V131.build_text_aa_v131)
    build_bg_tramp = _exec_with_v136(V132.build_bg_task_tramp_v132)

    parts = [
        ("installer_v136",    build_inst(new_key, new_fb, new_live, new_still, new_vis, new_touch, new_sscan, new_fw4k, new_nat1, new_nat2), INST_OFF, INST_MAX),
        ("fs_write",          V2.build_fs_write(),                 FS_WRITE_OFF,    FS_WRITE_MAX),
        ("cfg_read_v130",     V73.build_cfg_read_v73(),            CFG_READ_OFF,    CFG_READ_MAX),
        ("sync_v130",         build_sync(),                        SYNC_OFF,        SYNC_MAX),
        ("helper",            V2.build_helper(),                   HELPER_OFF,      HELPER_MAX),
        ("tramp",             V2.build_tramp(),                    TRAMP_OFF,       TRAMP_MAX),
        ("swap_v96",          V96.build_swap_v96(),                SWAP_OFF,        SWAP_MAX),
        ("text_aa_tramp",     build_ta_tramp(),                    TEXT_OFF,        TEXT_MAX),
        ("toggle",            V31.build_toggle_pill_30(),          TOGGLE_OFF,      TOGGLE_MAX),
        ("fmt_u32_v81",       V81.build_fmt_u32_v81(sym),          FMT_U32_OFF,     FMT_U32_MAX),
        ("draw_v136",         build_draw(sym),                     DRAW_OFF,        DRAW_MAX),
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
        ("live_tramp",        V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt136"),  LIVE_TRAMP_OFF,  LIVE_TRAMP_MAX),
        ("still_tramp",       V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st136"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub_v97",      V97.build_lut_stub_v97(sym),         LUT_STUB_OFF,    LUT_STUB_MAX),
        ("key_stub_v136",     build_key(sym),                      KEY_STUB_OFF,    KEY_STUB_MAX),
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
        ("bg_task_v136",      build_bg_task_v136(),                BG_V132_OFF,     BG_V132_MAX),
        ("gyro_tick_v136",    build_gyro_tick_v136(),              GYRO_TICK_OFF,   GYRO_TICK_MAX),
        ("data_v136",         data_sec,                            DATA_OFF,        DATA_MAX),
        ("film_apply_v136",   build_film_apply_v136(),             FILM_FN_OFF,     FILM_FN_MAX),
        ("film_tab_v136",     film_tab,                            FILM_TAB_OFF,    FILM_TAB_MAX),
        ("dbg_dump_v136",     build_dbg_dump_v136(),               DBG_DUMP_OFF,    DBG_DUMP_MAX),
        ("bis_snap_v136",     build_bis_snap_v136(),               BIS_FN_OFF,      0x280),
        ("bis_dump_v136",     build_bis_dump_v136(),               BIS_FN_OFF + 0x280, BIS_FN_MAX - 0x280),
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
    img[BIS_PATH_OFF:BIS_PATH_OFF + len(PATH_BIS)] = PATH_BIS
    assert not any(img[GYRO_BSS_OFF:GYRO_BSS_OFF + GYRO_BSS_MAX])
    assert not any(img[RESERVE_OFF:FILMS_OFF])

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

    meta = {
        "version": "NOVA v13.6-zh",
        "path": OUT, "size": len(blob), "sha256": sha,
        "state_va": hex(STATE_VA), "state_magic": "N13K", "plugin_load": hex(PLUGIN_LOAD),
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
            "ps_fam_edit_count": PS_FAM_EDIT_COUNT,
            "ps_dirty_set_va": hex(PS_DIRTY_SET_VA), "ps_dirty_set_written": True,
            "ps_dirty_req_va": hex(PS_DIRTY_REQ_VA),
            "hsl4_boosted": HSL_PRESETS[4],
        },
        "dbg_dump": {
            "va": hex(DBG_DUMP_VA), "bss_va": hex(DBG_BSS_VA), "stage_va": hex(DB_STAGE_VA),
            "init_magic": "DB2M", "ver": DBG_VER, "sd_path": "A:\\G95DBG.BIN",
        },
        "bis_snap": {
            "snap_fn_va": hex(BIS_SNAP_VA_FN), "dump_fn_va": hex(BIS_DUMP_VA_FN),
            "buf_va": hex(BIS_SNAP_VA), "bss_va": hex(BIS_BSS_VA), "path_va": hex(BIS_PATH_VA),
            "total_bytes": BIS_TOTAL_SZ, "font_guard_bytes": FONT_VA - DBG_PAD_END,
            "seq_t0": BIS_SEQ_T0, "seq_t1": BIS_SEQ_T1, "sd_path": "A:\\G95BIS.BIN",
        },
        "gyro_probe": {
            "ver": GYRO_VER, "cmp_max": GYRO_CMP_MAX, "buf_va": hex(GYRO_BUF_VA),
            "clr_bytes": GYRO_CLR_BYTES, "guard_lo_bytes": GYRO_BUF_VA - PAD_LO_VA,
            "guard_hi_bytes": BIS_SNAP_VA - (GYRO_BUF_VA + GYRO_CLR_BYTES),
            "sd_path": "A:\\G95GYRO.BIN",
        },
        "max_card_px": max_card_px, "max_card_key": max_card_k,
        "reserve_free": RESERVE_MAX, "budget": budget,
    }
    json.dump(meta, open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    print(f"BUILT NOVA v13.6-zh: {OUT} ({len(blob)} B, sha256={sha[:12]}...)")
    print(f"  G95FONT.BIN v2 : {fsha[:12]}... ({n_glyphs}/{FONT_V2_MAX_GLYPHS} glyphs)")
    print(f"  gyro_tick_v136 : {budget['gyro_tick_v136']['len']}/{budget['gyro_tick_v136']['max']} B (free {budget['gyro_tick_v136']['free']})")
    print(f"  bis_snap/dump  : {budget['bis_snap_v136']['len']}/640 + {budget['bis_dump_v136']['len']}/{BIS_FN_MAX-0x280} B, font_guard={FONT_VA - DBG_PAD_END} B")
    print(f"  film_apply_v136: {budget['film_apply_v136']['len']}/{budget['film_apply_v136']['max']} B, fam_edit=5, dirty_set|=0x40")
    print(f"  dbg_dump_v136  : {budget['dbg_dump_v136']['len']}/{budget['dbg_dump_v136']['max']} B | reserve_free={RESERVE_MAX:,} B")


if __name__ == "__main__":
    main()
