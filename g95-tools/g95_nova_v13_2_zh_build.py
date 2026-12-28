#!/usr/bin/env python3
"""G95 NOVA v13.2-zh — Minimal Read-Only Gyroflow Probe (Zero New Firmware Hooks).

Built strictly non-overwriting over hardware-verified locked v13.1-zh (`482445da`, Font v2 `69a2719a`, Rule 13):
  - Single-variable change: hooks ONLY our existing `bg_task` (via `b.w bg_task_v132` at `BG_TASK_OFF`,
    ZERO new firmware code hooks, ZERO changes to key_stub/swap/draw/lut_stub/livend/font_read/text_aa).
  - Reuses the exact same `G95FONT.BIN` v2 glyph budget (254/846 glyphs; `'2'` already pinned to 1-byte ID 3).
  - Version label updated to `NOVA V13.2`; `STATE_MAGIC = b"N13G"` forces clean cold reload over `N13F`.

Probe Capture Design (`A:\\G95GYRO.BIN`, magic `GYP1`, v1):
  - Trigger: automatic on `REC_STATE_VA (0x05ECAD00)` `0 -> !=0` (single-shot per boot once `full_n >= 10`).
  - Safe RAM ring buffer inside verified-unused lower pad `[PAD_LO_VA, FONT_VA)` with untouched `0xFF` guards:
      * `GYRO_BUF_VA    = 0x847A2100` (256 B untouched `0xFF` guard above `PAD_LO_VA = 0x847A2000`)
      * `GYRO_CLR_BYTES = 0x14600` (83,456 B -> ends `0x847B6700`, 2,048 B guard below `FONT_VA = 0x847B6F00`)
      * Checks `FONT_TAG_VA == b"NVF2"` before writing a single byte; clears buffer back to `0xFFFFFFFF` after flush!
  - Two-phase lossless capture (~100 Hz while recording, `DLY_TSK(10)`):
      * Header (64 B): magic, ver, full_n, full_sz=432, cmp_n, cmp_sz=40, start_tick, stop_tick, bis_ptr0, flags,
        max_full=64, max_cmp=1390, rec0, dly_full=10, dly_cmp=10, flush_err.
      * Phase 1 (`64 x 432 B = 27,648 B`, 0.64 s @ 100 Hz): full `ptr+0x6F4` (0xC0 B), `ptr+0x7B4` (0xC0 B),
        `ptr+0x874..0x87C` (12 B), `ptr+0x434..0x43C` (12 B), `tick_now`, `rec_state`, `bis_ptr`, BIS flags.
        Proves exact FIFO semantics (1600 Hz fresh block vs sliding window) & `TICK_DIFF` wall-clock scale!
      * Phase 2 (`1390 x 40 B = 55,600 B`, ~13.9 s @ 100 Hz): `tick_now`, newest sample per axis from
        `ptr+0x6F4` & `ptr+0x7B4`, and `ptr+0x874..0x87C` for manual Pitch/Yaw/Roll 90 deg calibration!
  - Post-recording safe flush (HwFS rule): waits 500 ms (`10 x 50 ms`) after `REC_STATE_VA !=0 -> 0`,
    checks `CARD_PRESENT_FN(0) == 1`, then streams `GYRO_BUF_VA` in `0x140 B` (320 B) chunks through
    `LOWBUF (0x0639A140 < 0x10000000)` to `A:\\G95GYRO.BIN` (NEVER writes SD during active video recording!).
  - Strict `bis_ptr` guard: `(ptr & 3) == 0` and `(0x00100000 <= ptr < 0x20000000) || (0x80000000 <= ptr < 0x90000000)`;
    if invalid/NULL, writes zeros instead of dereferencing.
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
import g95_nova_v10_0_zh_build_r12 as R12                         # noqa: E402
import g95_nova_v13_0_zh_build as V130                            # noqa: E402
import g95_nova_v13_0_2_zh_build as V1302                         # noqa: E402
import g95_nova_v13_1_zh_build as V131                            # noqa: E402
from g95_nova_v13_1_zh_build import *                             # noqa: F401,F403,E402

OUT_DIR  = os.path.join(BASE, "artifacts/plugins/nova_v13_2_zh")
OUT      = os.path.join(OUT_DIR, "G95LDR.BIN")
OUT_FONT = os.path.join(OUT_DIR, "G95FONT.BIN")

STATE_MAGIC = int.from_bytes(b"N13G", "little")                   # clean cold reload over N13F

# Verified G95 Gyroflow firmware addresses (all checked in g95-gyroflow-static.md via g95_addr.py)
BIS_PTR_BASE_VA = 0x05EC5EA8                                      # ptr = [0x05EC5EA8 + 0x58]
BIS_FLAG_A_VA   = 0x05F9EC80                                      # u16 at +0x02 (bit 10)
BIS_FLAG_B_VA   = 0x05FA6E30                                      # u16 at +0x24
TICK_NOW_VA     = A.program_link_to_runtime(0x0437863E)           # 0x841F863E (calls 0x0437F3BC(1))

# Gyro probe binary format constants
GYRO_MAGIC      = int.from_bytes(b"GYP1", "little")
GYRO_VER        = 1
GYRO_HDR_SZ     = 64
GYRO_FULL_SZ    = 432                                             # 0x1B0
GYRO_FULL_MAX   = 64                                              # 64 x 432 = 27,648 B (~0.64 s full FIFO)
GYRO_CMP_SZ     = 40                                              # 0x28
GYRO_CMP_MAX    = 1390                                            # 1390 x 40 = 55,600 B (~13.9 s compact)
GYRO_TOTAL_MAX  = GYRO_HDR_SZ + GYRO_FULL_MAX * GYRO_FULL_SZ + GYRO_CMP_MAX * GYRO_CMP_SZ  # 83,312 B
GYRO_CLR_BYTES  = 0x14600                                         # 83,456 B (multiple of 4)
GYRO_CHUNK_SZ   = 0x140                                           # 320 B (<= 0x148 B proven safe LOWBUF chunk)
GYRO_SETTLE_TKS = 10                                              # 10 x 50 ms = 500 ms after rec stops
PATH_GYRO       = b"A:\\G95GYRO.BIN\x00"

# Buffer inside verified-unused lower pad [0x847A2000, 0x847B6F00) with untouched 0xFF guards!
GYRO_BUF_VA     = PAD_LO_VA + 0x100                               # 0x847A2100 (256 B guard above PAD_LO_VA)
assert GYRO_TOTAL_MAX <= GYRO_CLR_BYTES
assert (GYRO_BUF_VA + GYRO_CLR_BYTES) <= PAD_HI_VA - 0x9900  # >= 2 KiB guard below FONT_VA

# Reserve layout right after text_aa_v131 (0x8948..0xEE60 = 25,896 B free; zero shift to locked sections!)
BG_V132_OFF     = V131.RESERVE_OFF                                # 0x8948
BG_V132_MAX     = 0x0200                                          # 512 B (bg_task_v132 body)
BG_V132_VA      = PLUGIN_LOAD + BG_V132_OFF

GYRO_TICK_OFF   = BG_V132_OFF + BG_V132_MAX                       # 0x8B48
GYRO_TICK_MAX   = 0x0480                                          # 1,152 B (gyro_tick_v132 + gyro_flush_v132)
GYRO_TICK_VA    = PLUGIN_LOAD + GYRO_TICK_OFF

GYRO_PATH_OFF   = GYRO_TICK_OFF + GYRO_TICK_MAX                   # 0x8FC8
GYRO_PATH_MAX   = 0x0018                                          # 24 B ("A:\\G95GYRO.BIN\0")
GYRO_PATH_VA    = PLUGIN_LOAD + GYRO_PATH_OFF

GYRO_BSS_OFF    = GYRO_PATH_OFF + GYRO_PATH_MAX                   # 0x8FE0
GYRO_BSS_MAX    = 0x0040                                          # 64 B zeroed runtime state
GYRO_BSS_VA     = PLUGIN_LOAD + GYRO_BSS_OFF

RESERVE_OFF     = GYRO_BSS_OFF + GYRO_BSS_MAX                     # 0x9020
RESERVE_MAX     = FILMS_OFF - RESERVE_OFF                         # 24,128 B still free!
assert RESERVE_OFF <= FILMS_OFF

# Offsets within GYRO_BSS_VA (all u32, zero-initialized in G95LDR.BIN)
GB_ACTIVE   = 0x00   # 0=idle, 1=capturing, 2=waiting_flush, 3=done
GB_FULL_N   = 0x04
GB_CMP_N    = 0x08
GB_START_TK = 0x0C
GB_STOP_TK  = 0x10
GB_PTR0     = 0x14
GB_REC0     = 0x18
GB_SETTLE   = 0x1C
GB_LAST_ERR = 0x20
GB_SEQ      = 0x24
GB_WRITTEN  = 0x28

# Update ONLY version label strings (zero new glyphs; '2' is already pinned 1-byte ID 3!)
V132_STRINGS: dict[str, str] = {
    **V131.V130_STRINGS,
    "about_v": "NOVA V13.2",
    "ht4_0":   "NOVA V13.2",
}
V130_STRINGS = V132_STRINGS
V120_STRINGS = V132_STRINGS

# Dynamic font v2 globals populated in main()
FONT_SLOT_BYTES = 0
FONT_VA         = 0
FONT_TAG_VA     = 0
FONT_BYTES      = 0
FONT_NGLYPHS    = 0
FONT_GLYPHS_OFF = 0
FONT_CRC32      = 0
FONT_FILE_BYTES = 0


def _exec_with_v132(fn):
    src_text = inspect.getsource(fn)
    ns = dict(globals())
    exec(src_text, ns)
    return ns[fn.__name__]


def build_bg_task_tramp_v132() -> bytes:
    """4-byte `b.w bg_task_v132` at legacy BG_TASK_VA."""
    code = S.assemble([f"b.w #{BG_V132_VA:#x}"], BG_TASK_VA, "bg_task_tramp_v132")
    assert len(code) == 4
    return code


def build_bg_task_v132() -> bytes:
    """Exact copy of v13.1-zh `bg_task_v100` (auto-save + rec guard + peek guard) + Gyroflow tick call.
    Sleeps 10 ms while recording (r0 returned from `gyro_tick_v132`), 50 ms when idle.
    """
    src_text = inspect.getsource(V82.build_bg_task_v82)
    # Apply R12's recording guard + peek guard fixes verbatim
    old_rec = '"cmp r0, #5", "beq bg_loop", "cmp r0, #6", "beq bg_loop",'
    new_rec = '"cmp r0, #0", "bne bg_loop",'
    assert old_rec in src_text
    src_text = src_text.replace(old_rec, new_rec, 1)

    old_pk = '"cmp r8, r1", "beq bg_loop",\n'
    new_pk = '"cmp r8, r1", "beq bg_loop",\n        "ldrb r0, [r5, #%d]" % S_PEEK_B, "cmp r0, #0", "bne bg_loop",\n'
    assert old_pk in src_text
    src_text = src_text.replace(old_pk, new_pk, 1)

    # Replace fixed 50 ms sleep with dynamic `gyro_tick_v132` sleep (50 ms idle, 10 ms capturing)
    old_slp = '"movs r0, #50", *S.mm("r12", DLY_TSK), "blx r12",'
    new_slp = f'"bl #{GYRO_TICK_VA:#x}", *S.mm("r12", DLY_TSK), "blx r12",'
    assert old_slp in src_text
    src_text = src_text.replace(old_slp, new_slp, 1)

    # Assemble at BG_V132_VA instead of BG_TASK_VA
    src_text = src_text.replace(
        'S.fix_external_bls(S.assemble(src, BG_TASK_VA, "bg_task_v82"), BG_TASK_VA, [FS_WRITE_VA])',
        'S.fix_external_bls(S.assemble(src, BG_V132_VA, "bg_task_v132"), BG_V132_VA, [GYRO_TICK_VA, FS_WRITE_VA])',
    )
    ns = dict(globals())
    exec(src_text, ns)
    code = ns["build_bg_task_v82"]()
    assert len(code) <= BG_V132_MAX, (len(code), BG_V132_MAX)
    return code


def build_gyro_tick_v132() -> bytes:
    """Read-only Gyroflow probe FSM called inside `bg_task_v132` every loop iteration.

    Input: none (reads `STATE_VA`, `REC_STATE_VA`, `GYRO_BSS_VA`, `FONT_TAG_VA`, `BIS_PTR_BASE_VA`).
    Output: `r0` = sleep_ms (`10` during active capture, `50` otherwise).
    Preserves `{r4-r11, lr}` (AAPCS, 8-byte aligned stack, zero DIV, zero SD writes while recording!).
    """
    assert FONT_TAG_VA and GYRO_BUF_VA + GYRO_CLR_BYTES <= FONT_VA
    src = [
        "push {r4-r11, lr}",
        "sub sp, #0x44",                                          # keep SP 8-byte aligned (9*4=36 + 0x44=68 -> 104 B)

        # Require live STATE_MAGIC == N13G before doing anything
        *S.mm("r4", STATE_VA),
        "ldr r0, [r4, #%d]" % V2.S_MAGIC,
        *S.mm("r1", STATE_MAGIC),
        "cmp r0, r1", "bne gt_idle50",

        *S.mm("r4", GYRO_BSS_VA),
        "ldr r5, [r4, #%d]" % GB_ACTIVE,                          # r5 = 0 idle, 1 capturing, 2 waiting_flush, 3 done
        "cmp r5, #3", "beq gt_idle50",

        *S.mm("r0", REC_STATE_VA),
        "ldr r6, [r0]",                                           # r6 = rec_state

        "cmp r5, #1", "beq gt_cap",
        "cmp r5, #2", "beq gt_wait",

        # ---- State 0 (IDLE): wait for REC_STATE_VA != 0 ----
        "cmp r6, #0", "beq gt_idle50",
        # Fail-closed guard: FONT_TAG_VA must hold 'NVF2' before touching lower pad buffer!
        *S.mm("r0", FONT_TAG_VA),
        "ldr r0, [r0]",
        *S.mm("r1", FONT_TAG_MAGIC),
        "cmp r0, r1", "bne gt_idle50",

        # Transition 0 -> 1 (START capture)
        "movs r0, #1", "str r0, [r4, #%d]" % GB_ACTIVE,
        "movs r0, #0",
        "str r0, [r4, #%d]" % GB_FULL_N,
        "str r0, [r4, #%d]" % GB_CMP_N,
        "str r0, [r4, #%d]" % GB_PTR0,
        "str r0, [r4, #%d]" % GB_SETTLE,
        "str r0, [r4, #%d]" % GB_SEQ,
        "str r0, [r4, #%d]" % GB_LAST_ERR,
        "str r6, [r4, #%d]" % GB_REC0,
        *S.mm("r12", TICK_NOW_VA | 1), "blx r12",
        "str r0, [r4, #%d]" % GB_START_TK,
        # Clear 64 B header at GYRO_BUF_VA
        *S.mm("r1", GYRO_BUF_VA),
        "movs r2, #0", "movs r3, #16",
        "gt_zhdr:", "str r2, [r1], #4", "subs r3, #1", "bne gt_zhdr",
        "movs r5, #1",
        "b gt_cap_sample",

        # ---- State 1 (CAPTURING): if rec stopped -> state 2; else record sample ----
        "gt_cap:",
        "cmp r6, #0", "bne gt_cap_sample",
        # Recording stopped!
        *S.mm("r12", TICK_NOW_VA | 1), "blx r12",
        "str r0, [r4, #%d]" % GB_STOP_TK,
        "ldr r0, [r4, #%d]" % GB_FULL_N,
        "cmp r0, #10", "bhs gt_to_wait",
        # Ignore ultra-short glitch (< 10 ticks): clear pad back to 0xFF and return to IDLE
        "bl gt_clear_buf",
        "movs r0, #0", "str r0, [r4, #%d]" % GB_ACTIVE,
        "b gt_idle50",
        "gt_to_wait:",
        "movs r0, #0", "str r0, [r4, #%d]" % GB_SETTLE,
        "movs r0, #2", "str r0, [r4, #%d]" % GB_ACTIVE,
        "b gt_idle50",

        # ---- Capture one sample (Phase 1 full 432 B, then Phase 2 compact 40 B) ----
        "gt_cap_sample:",
        *S.mm("r12", TICK_NOW_VA | 1), "blx r12",
        "mov r8, r0",                                             # r8 = tick_now

        # Read and validate bis_ptr = [BIS_PTR_BASE_VA + 0x58]
        *S.mm("r0", BIS_PTR_BASE_VA),
        "ldr r7, [r0, #0x58]",                                    # r7 = bis_ptr (0 if invalid)
        "ands r0, r7, #3", "bne gt_bad_ptr",
        *S.mm("r0", 0x00100000), "cmp r7, r0", "blo gt_bad_ptr",
        *S.mm("r0", 0x20000000), "cmp r7, r0", "blo gt_ptr_ok",
        *S.mm("r0", 0x80000000), "cmp r7, r0", "blo gt_bad_ptr",
        *S.mm("r0", 0x90000000), "cmp r7, r0", "bhs gt_bad_ptr",
        "b gt_ptr_ok",
        "gt_bad_ptr:",
        "movs r7, #0",
        "gt_ptr_ok:",
        "ldr r0, [r4, #%d]" % GB_PTR0,
        "cmp r0, #0", "bne gt_p0_ok",
        "cmp r7, #0", "beq gt_p0_ok",
        "str r7, [r4, #%d]" % GB_PTR0,
        "gt_p0_ok:",

        "ldr r9, [r4, #%d]" % GB_FULL_N,
        "cmp r9, #%d" % GYRO_FULL_MAX, "bhs gt_phase2",

        # --- Phase 1: full 432 B record at GYRO_BUF_VA + 64 + full_n * 432 ---
        *S.mm("r0", GYRO_FULL_SZ),
        "mul r10, r9, r0",
        *S.mm("r0", GYRO_BUF_VA + GYRO_HDR_SZ),
        "add r10, r0, r10",                                       # r10 = dst record ptr
        "str r8, [r10, #0x00]",                                   # tick_now
        "str r6, [r10, #0x04]",                                   # rec_state
        "str r7, [r10, #0x08]",                                   # bis_ptr (0 if invalid)
        *S.mm("r0", BIS_FLAG_A_VA), "ldrh r0, [r0, #0x02]", "strh r0, [r10, #0x0C]",
        *S.mm("r0", BIS_FLAG_B_VA), "ldrh r0, [r0, #0x24]", "strh r0, [r10, #0x0E]",
        "cmp r7, #0", "beq gt_p1_zero",
        # Copy fifo0 (ptr+0x6F4, 0xC0 B = 48 words) -> dst+0x10
        "movw r0, #0x6f4", "add r1, r7, r0", "add r2, r10, #0x10", "movs r3, #48",
        "gt_cp0:", "ldr r0, [r1], #4", "str r0, [r2], #4", "subs r3, #1", "bne gt_cp0",
        # Copy fifo1 (ptr+0x7B4, 0xC0 B = 48 words) -> dst+0xD0
        "movw r0, #0x7b4", "add r1, r7, r0", "add r2, r10, #0xD0", "movs r3, #48",
        "gt_cp1:", "ldr r0, [r1], #4", "str r0, [r2], #4", "subs r3, #1", "bne gt_cp1",
        # Copy rt874 (ptr+0x874, 3 words) -> dst+0x190
        "movw r0, #0x874", "add r1, r7, r0", "movw r0, #0x190", "add r2, r10, r0",
        "ldr r0, [r1, #0]", "str r0, [r2, #0]",
        "ldr r0, [r1, #4]", "str r0, [r2, #4]",
        "ldr r0, [r1, #8]", "str r0, [r2, #8]",
        # Copy rt434 (ptr+0x434, 3 words) -> dst+0x19C
        "movw r0, #0x434", "add r1, r7, r0", "movw r0, #0x19C", "add r2, r10, r0",
        "ldr r0, [r1, #0]", "str r0, [r2, #0]",
        "ldr r0, [r1, #4]", "str r0, [r2, #4]",
        "ldr r0, [r1, #8]", "str r0, [r2, #8]",
        "b gt_p1_tail",
        "gt_p1_zero:",
        "add r2, r10, #0x10", "movs r0, #0", "movs r3, #102",     # 48 + 48 + 3 + 3 = 102 words
        "gt_z1:", "str r0, [r2], #4", "subs r3, #1", "bne gt_z1",
        "gt_p1_tail:",
        "ldr r0, [r4, #%d]" % GB_SEQ,
        "movw r1, #0x1A8", "str r0, [r10, r1]",
        "movs r2, #0", "movw r1, #0x1AC", "str r2, [r10, r1]",
        "adds r0, #1", "str r0, [r4, #%d]" % GB_SEQ,
        "adds r9, #1", "str r9, [r4, #%d]" % GB_FULL_N,
        "b gt_ret10",

        # --- Phase 2: compact 40 B record at GYRO_BUF_VA + 64 + 64*432 + cmp_n * 40 ---
        "gt_phase2:",
        "ldr r9, [r4, #%d]" % GB_CMP_N,
        *S.mm("r0", GYRO_CMP_MAX),
        "cmp r9, r0", "bhs gt_ret10",                             # buffer full; wait for REC stop
        "movs r0, #%d" % GYRO_CMP_SZ,
        "mul r10, r9, r0",
        *S.mm("r0", GYRO_BUF_VA + GYRO_HDR_SZ + GYRO_FULL_MAX * GYRO_FULL_SZ),
        "add r10, r0, r10",
        "str r8, [r10, #0x00]",                                   # tick_now
        "cmp r7, #0", "beq gt_p2_zero",
        # fifo0 newest sample per axis: [ptr+0x730], [ptr+0x770], [ptr+0x7B0]
        "movw r0, #0x730", "ldr r0, [r7, r0]", "str r0, [r10, #0x04]",
        "movw r0, #0x770", "ldr r0, [r7, r0]", "str r0, [r10, #0x08]",
        "movw r0, #0x7b0", "ldr r0, [r7, r0]", "str r0, [r10, #0x0C]",
        # fifo1 newest sample per axis: [ptr+0x7F0], [ptr+0x830], [ptr+0x870]
        "movw r0, #0x7f0", "ldr r0, [r7, r0]", "str r0, [r10, #0x10]",
        "movw r0, #0x830", "ldr r0, [r7, r0]", "str r0, [r10, #0x14]",
        "movw r0, #0x870", "ldr r0, [r7, r0]", "str r0, [r10, #0x18]",
        # rt874[0..2]
        "movw r0, #0x874", "ldr r0, [r7, r0]", "str r0, [r10, #0x1C]",
        "movw r0, #0x878", "ldr r0, [r7, r0]", "str r0, [r10, #0x20]",
        "movw r0, #0x87c", "ldr r0, [r7, r0]", "str r0, [r10, #0x24]",
        "b gt_p2_tail",
        "gt_p2_zero:",
        "movs r0, #0", "add r2, r10, #0x04", "movs r3, #9",
        "gt_z2:", "str r0, [r2], #4", "subs r3, #1", "bne gt_z2",
        "gt_p2_tail:",
        "adds r9, #1", "str r9, [r4, #%d]" % GB_CMP_N,
        "ldr r0, [r4, #%d]" % GB_SEQ, "adds r0, #1", "str r0, [r4, #%d]" % GB_SEQ,
        "b gt_ret10",

        # ---- State 2 (WAIT_FLUSH): settle 500 ms after recording stopped, then flush via LOWBUF ----
        "gt_wait:",
        "cmp r6, #0", "beq gt_w_cnt",
        # User started recording again before settle finished -> pause flush until idle again
        "movs r0, #0", "str r0, [r4, #%d]" % GB_SETTLE,
        "b gt_idle50",
        "gt_w_cnt:",
        "ldr r0, [r4, #%d]" % GB_SETTLE, "adds r0, #1", "str r0, [r4, #%d]" % GB_SETTLE,
        "cmp r0, #%d" % GYRO_SETTLE_TKS, "blo gt_idle50",
        "movs r0, #0", *S.mm("r12", CARD_PRESENT_FN), "blx r12",
        "cmp r0, #1", "bne gt_idle50",

        # Populate 64 B header in GYRO_BUF_VA
        *S.mm("r5", GYRO_BUF_VA),
        *S.mm("r0", GYRO_MAGIC), "str r0, [r5, #0x00]",
        "movs r0, #%d" % GYRO_VER, "str r0, [r5, #0x04]",
        "ldr r8, [r4, #%d]" % GB_FULL_N, "str r8, [r5, #0x08]",
        "movw r0, #%d" % GYRO_FULL_SZ, "str r0, [r5, #0x0C]",
        "ldr r9, [r4, #%d]" % GB_CMP_N, "str r9, [r5, #0x10]",
        "movs r0, #%d" % GYRO_CMP_SZ, "str r0, [r5, #0x14]",
        "ldr r0, [r4, #%d]" % GB_START_TK, "str r0, [r5, #0x18]",
        "ldr r0, [r4, #%d]" % GB_STOP_TK, "str r0, [r5, #0x1C]",
        "ldr r0, [r4, #%d]" % GB_PTR0, "str r0, [r5, #0x20]",
        "ldr r0, [r4, #%d]" % GB_REC0, "str r0, [r5, #0x24]",
        "movs r0, #%d" % GYRO_FULL_MAX, "str r0, [r5, #0x28]",
        *S.mm("r0", GYRO_CMP_MAX), "str r0, [r5, #0x2C]",
        "movs r0, #10", "str r0, [r5, #0x30]",                    # dly_full_ms
        "str r0, [r5, #0x34]",                                    # dly_cmp_ms
        "movs r0, #0", "str r0, [r5, #0x38]", "str r0, [r5, #0x3C]",

        # total_bytes = 64 + full_n * 432 + cmp_n * 40
        *S.mm("r0", GYRO_FULL_SZ), "mul r6, r8, r0",
        "movs r0, #%d" % GYRO_CMP_SZ, "mul r1, r9, r0",
        "add r6, r6, r1", "adds r6, #%d" % GYRO_HDR_SZ,           # r6 = total_bytes

        # FS_PARSE -> FS_OPEN(create/write)
        *S.mm("r0", GYRO_PATH_VA), "add r1, sp, #0x2c", "add r2, sp, #0x30",
        f"bl #{FS_PARSE:#x}", "cmp r0, #0", "bne gt_fl_err",
        "movs r0, #1", "str r0, [sp]", "movs r0, #0", "str r0, [sp, #4]",
        "ldr r0, [sp, #0x2c]", "add r1, sp, #0x24", "ldr r2, [sp, #0x30]", "movs r3, #1",
        f"bl #{FS_OPEN:#x}", "cmp r0, #0", "bne gt_fl_err",

        # Stream GYRO_BUF_VA -> LOWBUF (0x140 B chunks) -> FS_WRITE
        "movs r7, #0",                                            # r7 = pos
        "gt_fl_lp:",
        "cmp r7, r6", "bhs gt_fl_close",
        "subs r8, r6, r7",                                        # r8 = remaining
        *S.mm("r0", GYRO_CHUNK_SZ),
        "cmp r8, r0", "bls gt_fl_c_ok",
        "mov r8, r0",
        "gt_fl_c_ok:",
        # Copy r8 bytes (round up to 4 B words safely; buffer has guard padding) from r5+r7 -> LOWBUF
        "add r1, r5, r7",
        *S.mm("r2", LOWBUF),
        "adds r3, r8, #3", "lsrs r3, r3, #2",
        "gt_fl_cp:", "ldr r0, [r1], #4", "str r0, [r2], #4", "subs r3, #1", "bne gt_fl_cp",
        "movs r0, #0", "str r0, [sp]", "str r0, [sp, #4]",
        "ldr r0, [sp, #0x24]", *S.mm("r1", LOWBUF), "mov r2, r8", "add r3, sp, #0x20",
        f"bl #{FS_WRITE:#x}",
        "cmp r0, #0", "bne gt_fl_werr",
        "ldr r0, [sp, #0x20]", "cmp r0, r8", "bne gt_fl_werr",
        "add r7, r7, r8",
        "b gt_fl_lp",

        "gt_fl_werr:",
        "str r0, [r4, #%d]" % GB_LAST_ERR,
        "gt_fl_close:",
        "str r7, [r4, #%d]" % GB_WRITTEN,
        "ldr r0, [sp, #0x24]", "movs r1, #0", f"bl #{FS_CLOSE:#x}",
        f"bl #{FS_FLUSH:#x}",
        "b gt_fl_done",

        "gt_fl_err:",
        "str r0, [r4, #%d]" % GB_LAST_ERR,

        "gt_fl_done:",
        "bl gt_clear_buf",
        "movs r0, #3", "str r0, [r4, #%d]" % GB_ACTIVE,
        "b gt_idle50",

        # Helper: restore [GYRO_BUF_VA, GYRO_BUF_VA + GYRO_CLR_BYTES) back to 0xFFFFFFFF
        "gt_clear_buf:",
        *S.mm("r1", GYRO_BUF_VA),
        *S.mm("r2", GYRO_CLR_BYTES // 4),
        "mvn r0, #0",
        "gt_cl_lp:", "str r0, [r1], #4", "subs r2, #1", "bne gt_cl_lp",
        "bx lr",

        "gt_ret10:",
        "movs r0, #10",
        "add sp, #0x44", "pop {r4-r11, pc}",
        "gt_idle50:",
        "movs r0, #50",
        "add sp, #0x44", "pop {r4-r11, pc}",
    ]
    code = S.fix_external_bls(
        S.assemble(src, GYRO_TICK_VA, "gyro_tick_v132"),
        GYRO_TICK_VA, [FS_PARSE, FS_OPEN, FS_WRITE, FS_CLOSE, FS_FLUSH],
    )
    assert len(code) <= GYRO_TICK_MAX, (len(code), GYRO_TICK_MAX)
    return code


def main() -> None:
    global FONT_SLOT_BYTES, FONT_VA, FONT_TAG_VA, FONT_BYTES, FONT_NGLYPHS, FONT_GLYPHS_OFF, FONT_CRC32, FONT_FILE_BYTES
    os.makedirs(OUT_DIR, exist_ok=True)
    A.selftest()

    # Reuse v13.1 Font v2 encoder verbatim
    widths_padded, glyph_bitmaps, data_sec, sym, n_glyphs, seen, rs, n_slots, glyphs_off = _exec_with_v132(V131.build_v131_strings_and_font)()
    font_file, font_payload, glyphs_off_chk, crc = V131.build_font_file_v2(widths_padded, glyph_bitmaps, n_slots)
    assert glyphs_off_chk == glyphs_off
    FONT_SLOT_BYTES, FONT_VA, FONT_TAG_VA = V131.compute_font_layout_v2(len(font_payload))
    FONT_BYTES, FONT_NGLYPHS, FONT_GLYPHS_OFF = len(font_payload), n_slots, glyphs_off
    FONT_CRC32, FONT_FILE_BYTES = crc, len(font_file)
    assert GYRO_BUF_VA + GYRO_CLR_BYTES <= FONT_VA - 0x700, "Gyro buffer must leave >= 1.75 KiB guard below FONT_VA"

    # Re-sync V131's dynamic font globals for inherited builders
    for _k in ("FONT_SLOT_BYTES", "FONT_VA", "FONT_TAG_VA", "FONT_BYTES", "FONT_NGLYPHS",
               "FONT_GLYPHS_OFF", "FONT_CRC32", "FONT_FILE_BYTES"):
        setattr(V131, _k, globals()[_k])
    _exec_with_v132(V131._sync_vas)()

    # Firmware anchors check
    _prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    _pb   = open(os.path.join(BASE, "firmware/decoded/05_postboot1.bin"), "rb").read()
    assert all(b == 0xFF for b in _prog[PAD_FILE_OFF:A.PROGRAM_TAIL_FILE_OFF])
    assert struct.unpack_from("<I", _prog, 0x31C78C)[0] == ST_S2_VA
    assert struct.unpack_from("<I", _prog, 0x31C7A8)[0] == ME_PROMPT_VA
    assert struct.unpack_from("<I", _prog, 0x31C7B0)[0] + 0x41B == ME_LIMIT_VA
    assert struct.unpack_from("<I", _prog, 0x31C8E0)[0] == ME_SEL_VA
    assert struct.unpack_from("<HH", _prog, 0x38B578) == (0xFBB0, 0xF0F1)
    assert struct.unpack_from("<2I", _pb, NAT_LPCM_STR_OFF) == (NAT_LPCM_ORIG_W0, NAT_LPCM_ORIG_W1)
    # Gyro probe firmware anchors (literal refs verified in g95-gyroflow-static.md)
    assert struct.unpack_from("<I", _prog, 0x2C4164)[0] == BIS_PTR_BASE_VA
    assert struct.unpack_from("<I", _prog, 0x3D8398)[0] == BIS_FLAG_A_VA
    assert struct.unpack_from("<I", _prog, 0x25A2CC)[0] == BIS_FLAG_B_VA
    assert struct.unpack_from("<2H", _prog, 0x37863E) == (0x2001, 0xF006)  # movs r0,#1 ; b.w 0x437f3bc

    # Build components (10-hook installer identical to locked v13.1-zh — ZERO new firmware hooks!)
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
    build_sync     = _exec_with_v132(V120.build_sync_v120)
    build_vid_app  = _exec_with_v132(V123.build_vid_apply_v123)
    build_fw4k     = _exec_with_v132(V123.build_fw4k_hook_v123)
    build_sscan    = _exec_with_v132(V120.build_sscan_hook_v120)
    build_nat_vis  = _exec_with_v132(V120.build_nat_vis_hook_v120)
    build_idgen    = _exec_with_v132(V120.build_idgen_v120)
    build_lut_read = _exec_with_v132(V120.build_lut_pack_read_v120)
    build_font_uh  = _exec_with_v132(V120.build_font_unhook_v120)
    build_font_rd  = _exec_with_v132(V131.build_font_read_v131)
    build_font_blk = lambda: build_font_rd().ljust(UNHOOK_OFF_IN_BLOCK, b"\x00") + build_font_uh()
    build_ta_tramp = _exec_with_v132(V131.build_text_aa_tramp_v131)
    build_ta_v131  = _exec_with_v132(V131.build_text_aa_v131)

    parts = [
        ("installer_v132",    build_installer_v130(new_key, new_fb, new_live, new_still, new_vis, new_touch, new_sscan, new_fw4k, new_nat1, new_nat2), INST_OFF, INST_MAX),
        ("fs_write",          V2.build_fs_write(),                 FS_WRITE_OFF,    FS_WRITE_MAX),
        ("cfg_read_v130",     V73.build_cfg_read_v73(),            CFG_READ_OFF,    CFG_READ_MAX),
        ("sync_v130",         build_sync(),                        SYNC_OFF,        SYNC_MAX),
        ("helper",            V2.build_helper(),                   HELPER_OFF,      HELPER_MAX),
        ("tramp",             V2.build_tramp(),                    TRAMP_OFF,       TRAMP_MAX),
        ("swap_v96",          V96.build_swap_v96(),                SWAP_OFF,        SWAP_MAX),
        ("text_aa_tramp",     build_ta_tramp(),                    TEXT_OFF,        TEXT_MAX),
        ("toggle",            V31.build_toggle_pill_30(),          TOGGLE_OFF,      TOGGLE_MAX),
        ("fmt_u32_v81",       V81.build_fmt_u32_v81(sym),          FMT_U32_OFF,     FMT_U32_MAX),
        ("draw_v130",         build_draw_v130(sym),                DRAW_OFF,        DRAW_MAX),
        ("bg_task_tramp",     build_bg_task_tramp_v132(),          BG_TASK_OFF,     BG_TASK_MAX),
        ("redraw_v42",        V42.build_redraw_v42(),              REDRAW_OFF,      REDRAW_MAX),
        ("erase",             V31.build_erase_v31(),               ERASE_OFF,       ERASE_MAX),
        ("vid_apply_v130",    build_vid_app(),                     VID_APPLY_OFF,   VID_APPLY_MAX),
        ("touch_hook_v96",    V96.build_touch_hook_v96(),          TOUCH_HOOK_OFF,  TOUCH_HOOK_MAX),
        ("sscan_hook_v130",   build_sscan(sym),                    SSCAN_HOOK_OFF,  SSCAN_HOOK_MAX),
        ("fw4k_hook_v130",    build_fw4k(),                        FW4K_HOOK_OFF,   FW4K_HOOK_MAX),
        ("nat_vis_v130",      build_nat_vis(),                     NAT_VIS_OFF,     NAT_VIS_MAX),
        ("idgen_v130",        build_idgen(sym),                    IDGEN_OFF,       IDGEN_MAX),
        ("ae_night_v84",      V84.build_ae_night_apply_v84(sym),   AE_NIGHT_OFF,    AE_NIGHT_MAX),
        ("live_tramp",        V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt132"),  LIVE_TRAMP_OFF,  LIVE_TRAMP_MAX),
        ("still_tramp",       V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st132"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub_v97",      V97.build_lut_stub_v97(sym),         LUT_STUB_OFF,    LUT_STUB_MAX),
        ("key_stub_v130",     build_key_stub_v130(sym),            KEY_STUB_OFF,    KEY_STUB_MAX),
        ("vis_hook",          V35.build_vis_hook_v35(),            VIS_HOOK_OFF,    VIS_HOOK_MAX),
        ("vis_reap",          V41.build_vis_reapply_v41(),         VIS_REAP_OFF,    VIS_REAP_MAX),
        ("lut_read",          build_lut_read(sym),                 LUT_READ_OFF,    LUT_READ_MAX),
        ("widths_legacy_pad", b"",                                 WIDTH_OFF,       WIDTH_MAX),
        ("data",              data_sec,                            DATA_OFF,        DATA_MAX),
        ("font_read_v131",    build_font_blk(),                    FONT_READ_OFF,   FONT_READ_MAX),
        ("livend_poll_v130",  V1302.build_livend_poll_v1302(),     LIVEND_OFF,      LIVEND_MAX),
        ("text_aa_v131",      build_ta_v131(FONT_VA, FONT_NGLYPHS, FONT_GLYPHS_OFF), TEXT_V131_OFF, TEXT_V131_MAX),
        ("bg_task_v132",      build_bg_task_v132(),                BG_V132_OFF,     BG_V132_MAX),
        ("gyro_tick_v132",    build_gyro_tick_v132(),              GYRO_TICK_OFF,   GYRO_TICK_MAX),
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
    assert not any(img[GYRO_BSS_OFF:GYRO_BSS_OFF + GYRO_BSS_MAX])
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
    with open(OUT, "wb") as fp:
        fp.write(blob)
    with open(OUT_FONT, "wb") as fp:
        fp.write(font_file)

    meta = {
        "version": "NOVA v13.2-zh",
        "path": OUT,
        "size": len(blob),
        "sha256": sha,
        "state_va": hex(STATE_VA),
        "state_magic": "N13G",
        "plugin_load": hex(PLUGIN_LOAD),
        "font": {
            "version": FONT_V2_VER,
            "path": OUT_FONT,
            "size": len(font_file),
            "sha256": fsha,
            "payload_bytes": FONT_BYTES,
            "n_slots": FONT_NGLYPHS,
            "n_glyphs": n_glyphs,
            "glyphs_off": FONT_GLYPHS_OFF,
            "payload_crc32": f"{FONT_CRC32:08x}",
            "va": hex(FONT_VA),
            "tag_va": hex(FONT_TAG_VA),
            "tag_magic": "NVF2",
            "slot_bytes": FONT_SLOT_BYTES,
        },
        "gyro_probe": {
            "bg_v132_va": hex(BG_V132_VA),
            "tick_va": hex(GYRO_TICK_VA),
            "path_va": hex(GYRO_PATH_VA),
            "bss_va": hex(GYRO_BSS_VA),
            "buf_va": hex(GYRO_BUF_VA),
            "clr_bytes": GYRO_CLR_BYTES,
            "total_max_bytes": GYRO_TOTAL_MAX,
            "guard_lo_bytes": GYRO_BUF_VA - PAD_LO_VA,
            "guard_hi_bytes": FONT_VA - (GYRO_BUF_VA + GYRO_CLR_BYTES),
            "full_max": GYRO_FULL_MAX,
            "full_sz": GYRO_FULL_SZ,
            "cmp_max": GYRO_CMP_MAX,
            "cmp_sz": GYRO_CMP_SZ,
            "bis_ptr_base_va": hex(BIS_PTR_BASE_VA),
            "bis_flag_a_va": hex(BIS_FLAG_A_VA),
            "bis_flag_b_va": hex(BIS_FLAG_B_VA),
            "tick_now_va": hex(TICK_NOW_VA),
            "sd_path": "A:\\G95GYRO.BIN",
        },
        "budget": budget,
        "reserve_free": RESERVE_MAX,
        "data_free": budget["data"]["free"],
    }
    with open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8") as fp:
        json.dump(meta, fp, indent=2, ensure_ascii=False)

    print(f"BUILT NOVA v13.2-zh (Gyroflow probe): {OUT} ({len(blob)} B, sha256={sha[:12]}...)")
    print(f"  G95FONT.BIN v2 : {OUT_FONT} ({len(font_file)} B, sha256={fsha[:12]}...)")
    print(f"  gyro_tick_v132 : {budget['gyro_tick_v132']['len']}/{budget['gyro_tick_v132']['max']} B (free {budget['gyro_tick_v132']['free']})")
    print(f"  bg_task_v132   : {budget['bg_task_v132']['len']}/{budget['bg_task_v132']['max']} B (free {budget['bg_task_v132']['free']})")
    print(f"  gyro buf       : {GYRO_BUF_VA:#x}..{GYRO_BUF_VA + GYRO_CLR_BYTES:#x} (guard lo={GYRO_BUF_VA - PAD_LO_VA} B, hi={FONT_VA - (GYRO_BUF_VA + GYRO_CLR_BYTES)} B)")
    print(f"  reserve free   : {RESERVE_MAX:,} B | data free: {budget['data']['free']} B")


if __name__ == "__main__":
    main()
