#!/usr/bin/env python3
"""Build the G95 24-in-1 Fuji look plugin (G85/NOVA tables, flags=7).

One plugin contains all 24 Fuji-related LUT records from NOVA's NOVALUTS.BIN.
Both LUT commit paths are hooked:

  live view  0x8405C506  bl   -> trampoline 0x847C0F00 -> stub
  still/JPEG 0x8405C99E  b.w  -> trampoline 0x847C0F40 -> same stub

The still site is a tail branch, so it MUST be replaced by a branch (not BL);
the trampoline saves/restores the caller LR.

The Playback event 0x6D101 advances the look index. The wrapper starts at
index 1, so the first image after loading uses look 1; each later Playback
advances 2..24, then wraps to 1. There is no stock index in this build: the
first batch is "always one of the 24 looks", which avoids mixing live/still
stock buffers. No 5-slot writes and no fixed-offset block writes.

Layout (plugin load 0x847D0000, 24 tables x 0xB64 = 0x11160):
  0x0020 installer (site1 + UI hooks + sync + log)
  0x02A0 log writer
  0x0340 cache sync (plugin + site1 + UI)
  0x0400 site1 trampoline -> stub
  0x0420 UI event trampoline
  0x04E0 apply helper (active section only)
  0x0600 shared stub (both paths)
  0x0740 entry wrapper (first-load state + both installers)
  0x0900 still trampoline -> same stub
  0x0940 still hook installer
  0x0A80 still cache sync
  0x1800 24 x u32 table pointer table
  0x1A00 paths (dummy LUT + G95LOG.TXT)
  0x1A40 log text
  0x1A80 ARM cache helper
  0x2000 24 x 2916-byte packed tables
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
import g95_lut_selector_build as S                                # noqa: E402
import g95_lut_select as L                                        # noqa: E402

OUT_DIR = os.environ.get("G95_MULTI_OUTDIR",
                         os.path.join(BASE, "archive/experiments/lut_multilook2"))
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "lut_multilook_report.json")

PLUGIN_LOAD = S.PLUGIN_LOAD
HDR = S.HDR
INST_OFF = 0x020
INST_MAX = 0x260
LOG_OFF = 0x2A0
LOG_MAX = 0xA0
SYNC_OFF = 0x340
SYNC_MAX = 0xC0
SEL_TRAMP_OFF = 0x400
SEL_TRAMP_MAX = 0x40
EVT_TRAMP_OFF = 0x440
EVT_TRAMP_MAX = 0xC0
APPLY_OFF = 0x4E0
APPLY_MAX = 0x120
STUB_OFF = 0x600
STUB_MAX = 0x100
STILL_STUB_OFF = 0x700
STILL_STUB_MAX = 0x100
WRAP_OFF = 0x800
WRAP_MAX = 0x100
STILL_TRAMP_OFF = 0x900
STILL_TRAMP_MAX = 0x40
STILL_INST_OFF = 0x940
STILL_INST_MAX = 0x120
STILL_SYNC_OFF = 0xA80
STILL_SYNC_MAX = 0xA0
PTR_OFF = 0x1800
PTR_COUNT = 24
PATH_OFF = 0x1A00
PATH_LUT = b"A:" + bytes([92]) + b"G95DUM.BIN" + bytes([0])
PATH_LOG = b"A:" + bytes([92]) + b"G95LOG.TXT" + bytes([0])
LOG_TEXT_OFF = 0x1A40
LUT_FLAGS = int(os.environ.get("G95_MULTI_FLAGS", "7"))
DIRECT = int(os.environ.get("G95_MULTI_DIRECT", "0")) != 0
RELOAD = int(os.environ.get("G95_MULTI_RELOAD", "0")) != 0
# Diagnostic: point the still trampoline at the known-good live stub.
STILL_SHARED = int(os.environ.get("G95_MULTI_STILL_SHARED", "0")) != 0
assert not (DIRECT and RELOAD)
GUARD_VA = 0x847C0E00
LOG_TEXT = b"G95ML9\nST:A5\nN:24\n" if LUT_FLAGS == 5 else \
    b"G95ML8\nST:A5\nN:24\n"
HELPER_OFF = 0x1A80
TABLE_OFF = 0x2000
TABLE_BYTES = 2916
TABLE_WORDS = TABLE_BYTES // 4
PLUGIN_SIZE = TABLE_OFF + PTR_COUNT * TABLE_BYTES

INST_VA = PLUGIN_LOAD + INST_OFF
LOG_VA = PLUGIN_LOAD + LOG_OFF
SYNC_VA = PLUGIN_LOAD + SYNC_OFF
STUB_VA = PLUGIN_LOAD + STUB_OFF
STILL_STUB_VA = PLUGIN_LOAD + STILL_STUB_OFF
APPLY_VA = PLUGIN_LOAD + APPLY_OFF
WRAP_VA = PLUGIN_LOAD + WRAP_OFF
HELPER_VA = PLUGIN_LOAD + HELPER_OFF
EVT_TRAMP_VA = S.TRAMP_VA + 0x80                   # 0x847C0F80
STILL_TRAMP_VA = 0x847C0F40
STILL_INST_VA = PLUGIN_LOAD + STILL_INST_OFF
STILL_SYNC_VA = PLUGIN_LOAD + STILL_SYNC_OFF
STILL_HOOK_VA = A.program_link_to_runtime(0x041DC99E)   # 0x8405C99E
STILL_HOOK_ORIG = 0xB8EBF7FF

LOG_BUF = 0x847E4000
SECTION_BYTES = 0xB78
ML_MAGIC = 0x847C0D60
ML_INDEX = 0x847C0D64
ML_INIT = 0x847C0D68                    # unused in the photo-driven build
ML_SAVED = 0x847C0D6C                    # unused in v2; kept out of state
ML_CUR = 0x847C0D70
ML_COUNT = 0x847C0D74
ML_UNIT = 0x847C0D78
ML_SECTION = 0x847C0D7C
ML_ARMED = 0x847C0D80                    # live view has run since the last shot
ML_STILL = 0x847C0D84                    # table latched for the current photo
ML_PATH = 0x847C0D88                     # 0 = live trampoline, 1 = still
ML_EVT_COUNT = 0x847C0D58
ML_RELOAD_COUNT = 0x847C0D5C
# Bump the state magic: the v1 multi-look used MLT6/MLT7 with stock/5-slot
# semantics. v2 is two-path, no stock, 1..24 wrap.
ML_MAGIC_VAL = 0x39544C4D if LUT_FLAGS == 5 else 0x38544C4D  # MLT9 / MLT8
TG_TRIGGER = 0x6D101
EVT_HOOK_VA = 0x847F0034
EVT_HOOK_ORIG = 0x22149905
# MENU key hook: normal-mode key scan (NOVA key_tramp pattern)
KEYSCAN_SITE = A.program_link_to_runtime(0x040F8EF6)
KEYSCAN_ORIG = 0xFE84F177
KEYSCAN_TARGET = A.program_link_to_runtime(0x04270C02)
EVENT_HOOK = A.program_link_to_runtime(0x0445AF82)
EVENT_ORIG = 0xFC51F7FF
EVENT_STALE = (0xF28DF0F5, 0xF2BDF0F5)
# State-sender call sites: clear MENU + advance look BEFORE 0x0426FA7A
# sends the key event to the camera UI.
SEND_SITE1 = A.program_link_to_runtime(0x04270CB2)
SEND_ORIG1 = 0xFEE2F7FE
SEND_SITE2 = A.program_link_to_runtime(0x04271204)
SEND_ORIG2 = 0xFC39F7FE
SEND_TARGET = A.program_link_to_runtime(0x0426FA7A)
KEY_BL_OLD = 0xD843F048

# 24 Fuji-related looks from NOVA looks.c / NOVALUTS.BIN.
# Order is deliberate: black & white first, then strong colour changes, so a
# failed/stuck switch is obvious on the camera screen.
LOOKS = [
    ("Acros 100", 289),
    ("Velvia 50", 122),
    ("Classic Neg", 313),
    ("Classic Chrome", 276),
    ("Eterna", 318),
    ("Provia 100F", 116),
    ("Astia 100F", 113),
    ("Sensia 100", 119),
    ("Provia 400F", 117),
    ("Provia 400X", 118),
    ("Velvia 100", 324),
    ("Superia 100", 71),
    ("Superia 200", 17),
    ("Superia 400", 79),
    ("Superia 800", 83),
    ("Superia 1600", 18),
    ("X-TRA 800", 20),
    ("Reala 100", 19),
    ("160C", 28),
    ("400H", 32),
    ("800Z", 36),
    ("Neopan 1600", 288),
    ("3513 CL-map", 141),
    ("Superia 200 X-Pro", 120),
]
assert len(LOOKS) == PTR_COUNT


def build_sel_tramp() -> bytes:
    src = [
        "push {r0-r3, lr}",
        *S.mm("r12", STUB_VA + 1),
        "blx r12",
        "pop {r0-r3, lr}",
        f"b.w #{S.ORIG_RT:#x}",
    ]
    return S.assemble(src, S.TRAMP_VA, "multilook site1 trampoline")


def build_sender_stub() -> bytes:
    # Runs at the state-sender call sites, BEFORE 0x0426FA7A builds/sends the
    # key event. Minimal work: read MENU, advance ML_CUR, clear the bit.
    src = [
        "push {r0-r3, r4, lr}",
        "ldr r1, [r0]",                      # ks[0]
        "tst r1, #0x10",
        "beq send_release",
        *S.mm("r2", ML_INIT),
        "ldr r3, [r2]",
        "cbnz r3, send_clear",
        *S.mm("r2", ML_INDEX),
        "ldr r3, [r2]",
        "adds r3, #1",
        "cmp r3, #24",
        "bls send_store",
        "movs r3, #1",
        "send_store:",
        "str r3, [r2]",
        "subs r3, #1",
        "lsls r3, r3, #2",
        *S.mm("r2", PLUGIN_LOAD + PTR_OFF),
        "ldr r3, [r2, r3]",
        *S.mm("r2", ML_CUR),
        "str r3, [r2]",
        *S.mm("r2", ML_INIT),
        "movs r3, #1",
        "str r3, [r2]",
        "send_clear:",
        "ldr r1, [r0]",
        "bic r1, r1, #0x10",
        "str r1, [r0]",
        "ldr r1, [r0, #4]",
        "bic r1, r1, #0x10",
        "str r1, [r0, #4]",
        "b send_call",
        "send_release:",
        *S.mm("r2", ML_INIT),
        "movs r3, #0",
        "str r3, [r2]",
        "send_call:",
        "pop {r0-r3, r4, lr}",
        f"bl #{SEND_TARGET:#x}",
        "bx lr",
    ]
    return S.fix_external_bls(S.assemble(src, EVT_TRAMP_VA, "sender stub"),
                              EVT_TRAMP_VA, [SEND_TARGET])


def build_apply() -> bytes:
    src = [
        "push {r4, lr}",
        "mov r4, r0",
        # Active staging section only: flags / mode / table / trailer.
        # No 5-slot or fixed-offset block writes (card-error incident).
        f"movs r2, #{LUT_FLAGS}",
        "strb r2, [r4, #4]",
        "movs r2, #0",
        "strh r2, [r4, #6]",
        "movs r2, #7",
        "str r2, [r4, #8]",
        "adds r0, r4, #0xc",
        "movw r2, #729",
        "ml_apply_copy:",
        "ldr r3, [r1], #4",
        "str r3, [r0], #4",
        "subs r2, #1",
        "bne ml_apply_copy",
        "movw r3, #0x0001",
        "movt r3, #0x4c00",
        "str r3, [r0]",
        "movw r3, #0x5800",
        "movt r3, #0x4c33",
        "str r3, [r0, #4]",
        "pop {r4, pc}",
    ]
    return S.assemble(src, APPLY_VA, "multilook apply helper")


def build_stub() -> bytes:
    src = [
        "push {r0-r7, lr}",
        "mov r4, r0",
        # Remember the last section (diagnostics only).
        *S.mm("r5", ML_SECTION),
        "str r4, [r5]",
        # Both live and still apply ML_CUR; only the UI 0x6D101 event
        # advances the look (the still path runs many times per photo).
        *S.mm("r5", ML_CUR),
        "ldr r1, [r5]",
        "cbz r1, ml_done",
        "mov r0, r4",
        *S.mm("r12", APPLY_VA + 1),
        "blx r12",
        *S.mm("r5", ML_COUNT),
        "ldr r6, [r5]",
        "adds r6, #1",
        "str r6, [r5]",
        "ldrb r6, [r4]",
        *S.mm("r7", ML_UNIT),
        "strb r6, [r7]",
        *S.mm("r5", ML_EVT_COUNT),
        "ldr r6, [r5]",
        "adds r6, #1",
        "str r6, [r5]",
        "ml_done:",
        "pop {r0-r7, pc}",
    ]
    return S.assemble(src, STUB_VA, "multilook shared stub")


def build_installer(sel_bl_word: int, evt_bl_word: int,
                    stale_evt_word: int, sender1_bl_word: int,
                    sender2_bl_word: int) -> bytes:
    src = [
        "push {r4-r7, lr}",
        "sub sp, #4",
        # site1 hook
        *S.mm("r4", S.HOOK_VA),
        "ldr r0, [r4]",
        *S.mm("r1", S.HOOK_ORIG),
        "cmp r0, r1",
        "beq ml_site_install",
        *S.mm("r1", sel_bl_word),
        "cmp r0, r1",
        "beq ml_site_install",              # same BL target, but the old
        "b ml_site_done",                   # trampoline may point at old code
        "ml_site_install:",
        *S.mm("r5", S.TRAMP_VA),
        *S.mm("r6", PLUGIN_LOAD + SEL_TRAMP_OFF),
        "movs r0, #9",                    # 36 B: full 34 B live trampoline
        "ml_site_copy:",
        "ldr r1, [r6], #4",
        "str r1, [r5], #4",
        "subs r0, #1",
        "bne ml_site_copy",
        *S.mm("r4", S.HOOK_VA),
        *S.mm("r1", sel_bl_word),
        "str r1, [r4]",
        "ml_site_done:",
        # Restore any old UI event hook to stock (the key hook replaces it).
        *S.mm("r4", EVT_HOOK_VA),
        "ldr r0, [r4]",
        *S.mm("r1", EVT_HOOK_ORIG),
        "cmp r0, r1",
        "beq ml_ui_done",
        *S.mm("r1", evt_bl_word),
        "cmp r0, r1",
        "beq ml_ui_restore",
        *S.mm("r1", stale_evt_word),
        "cmp r0, r1",
        "bne ml_ui_done",
        "ml_ui_restore:",
        *S.mm("r1", EVT_HOOK_ORIG),
        "str r1, [r4]",
        "ml_ui_done:",
        # Restore an old event-only hook if present.
        *S.mm("r4", EVENT_HOOK),
        "ldr r0, [r4]",
        *S.mm("r1", EVENT_STALE[0]),
        "cmp r0, r1",
        "beq ml_ev_restore",
        *S.mm("r1", EVENT_STALE[1]),
        "cmp r0, r1",
        "bne ml_ev_done",
        "ml_ev_restore:",
        *S.mm("r1", EVENT_ORIG),
        "str r1, [r4]",
        "ml_ev_done:",
        # Restore the old key-scan trampoline site to stock.
        *S.mm("r4", KEYSCAN_SITE),
        "ldr r0, [r4]",
        *S.mm("r1", KEY_BL_OLD),
        "cmp r0, r1",
        "bne ml_key_restored",
        *S.mm("r1", KEYSCAN_ORIG),
        "str r1, [r4]",
        "ml_key_restored:",
        # Sender site 1: original OR same BL target -> force-copy current stub.
        *S.mm("r4", SEND_SITE1),
        "ldr r0, [r4]",
        *S.mm("r1", SEND_ORIG1),
        "cmp r0, r1",
        "beq ml_send_copy",
        *S.mm("r1", sender1_bl_word),
        "cmp r0, r1",
        "beq ml_send_site2",
        "b ml_send_site2",
        "ml_send_copy:",
        *S.mm("r5", EVT_TRAMP_VA),
        *S.mm("r6", PLUGIN_LOAD + EVT_TRAMP_OFF),
        "movs r0, #0x30",                    # 0xC0 / 4
        "ml_send_copy_loop:",
        "ldr r1, [r6], #4",
        "str r1, [r5], #4",
        "subs r0, #1",
        "bne ml_send_copy_loop",
        *S.mm("r4", SEND_SITE1),
        *S.mm("r1", sender1_bl_word),
        "str r1, [r4]",
        "ml_send_site2:",
        # Sender site 2: original OR same BL target -> keep/copy current stub.
        *S.mm("r4", SEND_SITE2),
        "ldr r0, [r4]",
        *S.mm("r1", SEND_ORIG2),
        "cmp r0, r1",
        "beq ml_send2_patch",
        *S.mm("r1", sender2_bl_word),
        "cmp r0, r1",
        "beq ml_send2_done",
        "b ml_send2_done",
        "ml_send2_patch:",
        *S.mm("r1", sender2_bl_word),
        "str r1, [r4]",
        "ml_send2_done:"
        f"bl #{SYNC_VA:#x}",
        # Binary diagnostic log at A:\G95LOG.TXT: 'MLK1', evt_count,
        # index, cur, reload_count, section, 0.
        *S.mm("r4", ML_RELOAD_COUNT),
        "ldr r0, [r4]",
        "adds r0, #1",
        "str r0, [r4]",
        *S.mm("r4", LOG_BUF),
        "movw r0, #0x4c4d",
        "movt r0, #0x314b",                  # 'MLK1'
        "str r0, [r4]",
        *S.mm("r5", ML_EVT_COUNT), "ldr r0, [r5]", "str r0, [r4, #4]",
        *S.mm("r5", ML_INDEX), "ldr r0, [r5]", "str r0, [r4, #8]",
        *S.mm("r5", ML_CUR), "ldr r0, [r5]", "str r0, [r4, #0xC]",
        *S.mm("r5", ML_RELOAD_COUNT), "ldr r0, [r5]", "str r0, [r4, #0x10]",
        *S.mm("r5", ML_SECTION), "ldr r0, [r5]", "str r0, [r4, #0x14]",
        # Actual hook words after installation: site1, UI, still.
        # Offline decode tells us whether each installer took effect.
        *S.mm("r5", S.HOOK_VA), "ldr r0, [r5]", "str r0, [r4, #0x18]",
        *S.mm("r5", SEND_SITE1), "ldr r0, [r5]", "str r0, [r4, #0x1C]",
        *S.mm("r5", SEND_SITE2), "ldr r0, [r5]", "str r0, [r4, #0x20]",
        # Installed trampoline first words: proves the copy was refreshed.
        *S.mm("r5", S.TRAMP_VA),
        "ldr r0, [r5]", "str r0, [r4, #0x24]",
        "ldr r0, [r5, #4]", "str r0, [r4, #0x28]",
        *S.mm("r5", STILL_TRAMP_VA),
        "ldr r0, [r5]", "str r0, [r4, #0x2C]",
        "ldr r0, [r5, #4]", "str r0, [r4, #0x30]",
        *S.mm("r0", LOG_BUF),
        "movs r1, #0x34",
        f"bl #{LOG_VA:#x}",
        "add sp, #4",
        "pop {r4-r7, pc}",
    ]
    return S.assemble(src, INST_VA, "multilook installer")


def build_wrapper() -> bytes:
    src = [
        "push {r4-r7, lr}",
        "sub sp, #4",
        *S.mm("r4", ML_MAGIC),
        "ldr r0, [r4]",
        *S.mm("r1", ML_MAGIC_VAL),
        "cmp r0, r1",
        "beq ml_have_state",
        "str r1, [r4]",
        # Fresh load: look 1 active. ML_INIT=0 so the Playback that loads
        # the plugin consumes the first 0x6D101 without advancing.
        *S.mm("r4", ML_INDEX),
        "movs r0, #1",
        "str r0, [r4]",
        *S.mm("r4", ML_INIT),
        "movs r0, #0",
        "str r0, [r4]",
        *S.mm("r4", ML_CUR),
        *S.mm("r5", PLUGIN_LOAD + PTR_OFF),
        "ldr r0, [r5]",
        "str r0, [r4]",
        *S.mm("r4", ML_COUNT),
        "movs r0, #0",
        "str r0, [r4]",
        *S.mm("r4", ML_UNIT),
        "str r0, [r4]",
        *S.mm("r4", ML_SECTION),
        "str r0, [r4]",
        "ml_have_state:",
        # Still installer first, so the main installer's log can record the
        # final still hook word as well.
        f"bl #{STILL_INST_VA:#x}",
        f"bl #{INST_VA:#x}",
        "add sp, #4",
        "pop {r4-r7, pc}",
    ]
    return S.assemble(src, WRAP_VA, "multilook wrapper")


def build_still_tramp() -> bytes:
    src = [
        "push {r0-r3, lr}",
        *S.mm("r12", STUB_VA + 1),
        "blx r12",
        "pop {r0-r3, lr}",
        f"b.w #{S.ORIG_RT:#x}",
    ]
    return S.assemble(src, STILL_TRAMP_VA, "multilook still trampoline")


def build_still_install(still_word: int) -> bytes:
    src = [
        "push {r4-r7, lr}",
        "sub sp, #4",
        # The still site 0x8405C99E is a tail branch: replace it with a
        # BRANCH to the trampoline, never a BL (LR must stay the caller's).
        *S.mm("r4", STILL_HOOK_VA),
        "ldr r0, [r4]",
        *S.mm("r1", STILL_HOOK_ORIG),
        "cmp r0, r1",
        "beq ml_still_copy",
        *S.mm("r1", still_word),
        "cmp r0, r1",
        "beq ml_still_copy",               # same branch target, refresh code
        "b ml_still_done",
        "ml_still_copy:",
        *S.mm("r5", STILL_TRAMP_VA),
        *S.mm("r6", PLUGIN_LOAD + STILL_TRAMP_OFF),
        "movs r0, #9",                    # 36 B: full 34 B still trampoline
        "ml_still_loop:",
        "ldr r1, [r6], #4",
        "str r1, [r5], #4",
        "subs r0, #1",
        "bne ml_still_loop",
        *S.mm("r4", STILL_HOOK_VA),
        *S.mm("r1", still_word),
        "str r1, [r4]",
        "ml_still_done:",
        f"bl #{STILL_SYNC_VA:#x}",
        "add sp, #4",
        "pop {r4-r7, pc}",
    ]
    return S.assemble(src, STILL_INST_VA, "multilook still installer")


def build_still_sync() -> bytes:
    src = [
        "push {r4-r7, lr}",
        *S.mm("r0", STILL_TRAMP_VA), "movs r1, #0x40",
        *S.mm("r12", S.DCACHE_CLEAN), "blx r12",
        *S.mm("r0", STILL_HOOK_VA & ~0x3F), "movs r1, #0x80",
        *S.mm("r12", S.DCACHE_CLEAN), "blx r12",
        *S.mm("r12", HELPER_VA), "blx r12",
        "pop {r4-r7, pc}",
    ]
    return S.assemble(src, STILL_SYNC_VA, "multilook still sync")


def build_log() -> bytes:
    # Reuse the selector log writer, but with our own PATH_OFF layout.
    src = [
        "push {r4-r7, lr}",
        "sub sp, #0x40",
        "mov r7, r0",
        "mov r6, r1",
        *S.mm("r0", PLUGIN_LOAD + PATH_OFF + len(PATH_LUT)),
        "add r1, sp, #0x2c",
        "add r2, sp, #0x30",
        f"bl #{S.FS_PARSE:#x}",
        "movs r0, #1",
        "str r0, [sp]",
        "movs r0, #0",
        "str r0, [sp, #4]",
        "ldr r0, [sp, #0x2c]",
        "add r1, sp, #0x24",
        "ldr r2, [sp, #0x30]",
        "movs r3, #1",
        f"bl #{S.FS_OPEN:#x}",
        "cmp r0, #0",
        "bne ml_log_done",
        "movs r0, #0",
        "str r0, [sp]",
        "str r0, [sp, #4]",
        "ldr r0, [sp, #0x24]",
        "mov r1, r7",
        "mov r2, r6",
        "add r3, sp, #0x20",
        f"bl #{S.FS_WRITE:#x}",
        "ldr r0, [sp, #0x24]",
        "movs r1, #0",
        f"bl #{S.FS_CLOSE:#x}",
        f"bl #{S.FS_FLUSH:#x}",
        "ml_log_done:",
        "add sp, #0x40",
        "pop {r4-r7, pc}",
    ]
    return S.assemble(src, LOG_VA, "multilook log")


def build_sync() -> bytes:
    src = [
        "push {r4-r7, lr}",
        *S.mm("r0", PLUGIN_LOAD), *S.mm("r1", PLUGIN_SIZE),
        *S.mm("r12", S.DCACHE_CLEAN), "blx r12",
        *S.mm("r0", S.TRAMP_VA), "movs r1, #0x40",
        *S.mm("r12", S.DCACHE_CLEAN), "blx r12",
        *S.mm("r0", S.HOOK_VA & ~0x3F), "movs r1, #0x80",
        *S.mm("r12", S.DCACHE_CLEAN), "blx r12",
        *S.mm("r0", EVT_TRAMP_VA), "movs r1, #0xC0",
        *S.mm("r12", S.DCACHE_CLEAN), "blx r12",
        *S.mm("r0", SEND_SITE1 & ~0x3F), "movs r1, #0x80",
        *S.mm("r12", S.DCACHE_CLEAN), "blx r12",
        *S.mm("r0", SEND_SITE2 & ~0x3F), "movs r1, #0x80",
        *S.mm("r12", S.DCACHE_CLEAN), "blx r12",
        *S.mm("r0", KEYSCAN_SITE & ~0x3F), "movs r1, #0x80",
        *S.mm("r12", S.DCACHE_CLEAN), "blx r12",
        *S.mm("r0", EVT_HOOK_VA & ~0x3F), "movs r1, #0x80",
        *S.mm("r12", S.DCACHE_CLEAN), "blx r12",
        *S.mm("r12", HELPER_VA), "blx r12",
        "pop {r4-r7, pc}",
    ]
    return S.assemble(src, SYNC_VA, "multilook sync")


def build_helper() -> bytes:
    src = """
        mov r0, #0
        mcr p15, 0, r0, c7, c1, 0
        mcr p15, 0, r0, c7, c1, 6
        mcr p15, 0, r0, c7, c10, 4
        mcr p15, 0, r0, c7, c5, 4
        bx lr
    """
    return S.assemble_arm(src, HELPER_VA, "multilook helper")


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)

    sel_bl = S.assemble([f"bl #{S.TRAMP_VA:#x}"], S.HOOK_VA, "site1 bl")
    evt_bl = S.assemble([f"bl #{EVT_TRAMP_VA:#x}"], EVT_HOOK_VA, "ui bl")
    sender1_bl = S.assemble([f"bl #{EVT_TRAMP_VA:#x}"], SEND_SITE1, "sender1")
    sender2_bl = S.assemble([f"bl #{EVT_TRAMP_VA:#x}"], SEND_SITE2, "sender2")
    # Old diagnostic plugins hooked 0x847F0034 to 0x847C0F00 (the site1
    # trampoline). Recognize and replace that stale word too.
    stale_evt = S.assemble([f"bl #{S.TRAMP_VA:#x}"], EVT_HOOK_VA, "ui stale bl")
    # The still site is a tail branch: use b.w, never bl.
    still_bl = S.assemble([f"b.w #{STILL_TRAMP_VA:#x}"], STILL_HOOK_VA,
                          "still branch")
    assert len(sel_bl) == 4 and len(evt_bl) == 4 and len(still_bl) == 4
    assert len(sender1_bl) == 4 and len(sender2_bl) == 4
    assert len(stale_evt) == 4
    sel_bl_word = struct.unpack("<I", sel_bl)[0]
    evt_bl_word = struct.unpack("<I", evt_bl)[0]
    sender1_bl_word = struct.unpack("<I", sender1_bl)[0]
    sender2_bl_word = struct.unpack("<I", sender2_bl)[0]
    stale_evt_word = struct.unpack("<I", stale_evt)[0]
    still_bl_word = struct.unpack("<I", still_bl)[0]

    recs = L.load_pack(L.NOVALUTS)
    tables = []
    table_meta = []
    for name, idx in LOOKS:
        if idx < 0 or idx >= len(recs):
            raise SystemExit(f"look {name}: index {idx} out of range")
        packed = L.pack_logical(recs[idx][2])
        assert len(packed) == TABLE_BYTES, (name, len(packed))
        tables.append(packed)
        table_meta.append({
            "name": name, "index": idx, "pack_name": recs[idx][0],
            "crc32": f"{zlib.crc32(packed) & 0xFFFFFFFF:08x}",
            "sha256": hashlib.sha256(packed).hexdigest(),
        })

    sel_tramp = build_sel_tramp()
    evt_tramp = build_sender_stub()
    apply = build_apply()
    stub = build_stub()
    still_tramp = build_still_tramp()
    still_inst = S.fix_external_bls(build_still_install(still_bl_word),
                                    STILL_INST_VA, [STILL_SYNC_VA])
    still_sync = build_still_sync()
    inst = S.fix_external_bls(build_installer(sel_bl_word, evt_bl_word,
                                              stale_evt_word, sender1_bl_word,
                                              sender2_bl_word), INST_VA,
                              [SYNC_VA, LOG_VA])
    logfn = S.fix_external_bls(build_log(), LOG_VA,
                               [S.FS_PARSE, S.FS_OPEN, S.FS_WRITE,
                                S.FS_CLOSE, S.FS_FLUSH])
    wrap = S.fix_external_bls(build_wrapper(), WRAP_VA,
                              [STILL_INST_VA, INST_VA])
    sync = build_sync()
    helper = build_helper()

    assert len(sel_tramp) <= SEL_TRAMP_MAX, hex(len(sel_tramp))
    assert len(evt_tramp) <= EVT_TRAMP_MAX, hex(len(evt_tramp))
    assert len(apply) <= APPLY_MAX, hex(len(apply))
    assert len(stub) <= STUB_MAX, hex(len(stub))
    assert len(still_tramp) <= STILL_TRAMP_MAX, hex(len(still_tramp))
    assert len(still_inst) <= STILL_INST_MAX, hex(len(still_inst))
    assert len(still_sync) <= STILL_SYNC_MAX, hex(len(still_sync))
    assert len(inst) <= INST_MAX, hex(len(inst))
    assert len(logfn) <= LOG_MAX, hex(len(logfn))
    assert len(wrap) <= WRAP_MAX, hex(len(wrap))
    assert len(sync) <= SYNC_MAX, hex(len(sync))
    assert len(helper) <= 0x20, hex(len(helper))

    blob = bytearray(PLUGIN_SIZE)
    blob[INST_OFF:INST_OFF + len(inst)] = inst
    blob[LOG_OFF:LOG_OFF + len(logfn)] = logfn
    blob[SYNC_OFF:SYNC_OFF + len(sync)] = sync
    blob[SEL_TRAMP_OFF:SEL_TRAMP_OFF + len(sel_tramp)] = sel_tramp
    blob[EVT_TRAMP_OFF:EVT_TRAMP_OFF + len(evt_tramp)] = evt_tramp
    blob[APPLY_OFF:APPLY_OFF + len(apply)] = apply
    blob[STUB_OFF:STUB_OFF + len(stub)] = stub
    blob[WRAP_OFF:WRAP_OFF + len(wrap)] = wrap
    blob[STILL_TRAMP_OFF:STILL_TRAMP_OFF + len(still_tramp)] = still_tramp
    blob[STILL_INST_OFF:STILL_INST_OFF + len(still_inst)] = still_inst
    blob[STILL_SYNC_OFF:STILL_SYNC_OFF + len(still_sync)] = still_sync

    ptrs = [PLUGIN_LOAD + TABLE_OFF + i * TABLE_BYTES
            for i in range(PTR_COUNT)]
    struct.pack_into("<%dI" % PTR_COUNT, blob, PTR_OFF, *ptrs)
    blob[PATH_OFF:PATH_OFF + len(PATH_LUT)] = PATH_LUT
    off = PATH_OFF + len(PATH_LUT)
    blob[off:off + len(PATH_LOG)] = PATH_LOG
    blob[LOG_TEXT_OFF:LOG_TEXT_OFF + len(LOG_TEXT)] = LOG_TEXT
    blob[HELPER_OFF:HELPER_OFF + len(helper)] = helper
    for i, table in enumerate(tables):
        o = TABLE_OFF + i * TABLE_BYTES
        blob[o:o + TABLE_BYTES] = table

    # layout checks
    assert INST_OFF + len(inst) <= LOG_OFF
    assert LOG_OFF + len(logfn) <= SYNC_OFF
    assert SYNC_OFF + len(sync) <= SEL_TRAMP_OFF
    assert SEL_TRAMP_OFF + len(sel_tramp) <= EVT_TRAMP_OFF
    assert EVT_TRAMP_OFF + len(evt_tramp) <= APPLY_OFF
    assert APPLY_OFF + len(apply) <= STUB_OFF
    assert STUB_OFF + len(stub) <= WRAP_OFF
    assert WRAP_OFF + len(wrap) <= STILL_TRAMP_OFF
    assert STILL_TRAMP_OFF + len(still_tramp) <= STILL_INST_OFF
    assert STILL_INST_OFF + len(still_inst) <= STILL_SYNC_OFF
    assert STILL_SYNC_OFF + len(still_sync) <= PTR_OFF
    assert PTR_OFF + PTR_COUNT * 4 <= PATH_OFF
    assert PATH_OFF + len(PATH_LUT) + len(PATH_LOG) <= LOG_TEXT_OFF
    assert LOG_TEXT_OFF + len(LOG_TEXT) <= HELPER_OFF
    assert HELPER_OFF + len(helper) <= TABLE_OFF
    assert TABLE_OFF + PTR_COUNT * TABLE_BYTES == PLUGIN_SIZE

    hdr = bytearray(HDR)
    hdr[0:4] = b"G95P"
    struct.pack_into("<HHIIIIII", hdr, 4, 1, HDR, PLUGIN_SIZE, WRAP_OFF,
                     PLUGIN_LOAD, 0, 1, 1)
    blob[0:HDR] = hdr
    crc = S.crc32_bitwise(bytes(blob))
    assert crc == (zlib.crc32(bytes(blob)) & 0xFFFFFFFF)
    struct.pack_into("<I", blob, 0x14, crc)
    check = bytearray(blob)
    struct.pack_into("<I", check, 0x14, 0)
    assert S.crc32_bitwise(bytes(check)) == crc
    open(OUT, "wb").write(bytes(blob))

    rep = {
        "plugin": OUT, "size": PLUGIN_SIZE, "table_bytes": TABLE_BYTES,
        "look_count": PTR_COUNT,
        "sha256": hashlib.sha256(bytes(blob)).hexdigest(),
        "entry": hex(WRAP_OFF),
        "flags": LUT_FLAGS, "mode": 7,
        "site1_hook_va": hex(S.HOOK_VA),
        "site1_hook_orig": hex(S.HOOK_ORIG),
        "site1_new_bl": sel_bl.hex(), "site1_bl_word": hex(sel_bl_word),
        "ui_hook_va": hex(EVT_HOOK_VA), "ui_hook_orig": hex(EVT_HOOK_ORIG),
        "ui_new_bl": evt_bl.hex(), "ui_bl_word": hex(evt_bl_word),
        "ui_stale_bl": stale_evt.hex(),
        "ui_stale_bl_word": hex(stale_evt_word),
        "still_hook_va": hex(STILL_HOOK_VA),
        "still_hook_orig": hex(STILL_HOOK_ORIG),
        "still_new_branch": still_bl.hex(),
        "still_branch_word": hex(still_bl_word),
        "still_tramp_va": hex(STILL_TRAMP_VA),
        "still_shared": STILL_SHARED,
        "trigger_type": hex(TG_TRIGGER),
        "cycle": "1..24 wrap to 1; no stock index",
        "first_event": "the Playback event that loads the plugin re-affirms look 1 (no advance); later events advance 2..24",
        "state": {"magic": hex(ML_MAGIC), "magic_value": hex(ML_MAGIC_VAL),
                  "index": hex(ML_INDEX), "cur": hex(ML_CUR),
                  "armed": hex(ML_ARMED), "still": hex(ML_STILL),
                  "count": hex(ML_COUNT), "unit": hex(ML_UNIT),
                  "section": hex(ML_SECTION)},
        "section_bytes": hex(SECTION_BYTES),
        "ptr_va": hex(PLUGIN_LOAD + PTR_OFF),
        "table_va": hex(PLUGIN_LOAD + TABLE_OFF),
        "helper_va": hex(HELPER_VA),
        "lengths": {"inst": len(inst), "log": len(logfn),
                    "sync": len(sync), "sel_tramp": len(sel_tramp),
                    "evt_tramp": len(evt_tramp), "apply": len(apply),
                    "stub": len(stub), "wrap": len(wrap),
                    "still_tramp": len(still_tramp),
                    "still_inst": len(still_inst),
                    "still_sync": len(still_sync),
                    "helper": len(helper)},
        "layout": {"inst": hex(INST_OFF), "log": hex(LOG_OFF),
                   "sync": hex(SYNC_OFF), "sel_tramp": hex(SEL_TRAMP_OFF),
                   "evt_tramp": hex(EVT_TRAMP_OFF), "apply": hex(APPLY_OFF),
                   "stub": hex(STUB_OFF), "wrap": hex(WRAP_OFF),
                   "still_tramp": hex(STILL_TRAMP_OFF),
                   "still_inst": hex(STILL_INST_OFF),
                   "still_sync": hex(STILL_SYNC_OFF),
                   "ptrs": hex(PTR_OFF), "paths": hex(PATH_OFF),
                   "log_text": hex(LOG_TEXT_OFF), "helper": hex(HELPER_OFF),
                   "tables": hex(TABLE_OFF)},
        "paths": [PATH_LUT.decode("latin1"), PATH_LOG.decode("latin1")],
        "looks": table_meta,
    }
    open(REPORT, "w", encoding="utf-8").write(json.dumps(rep, indent=2))
    print(json.dumps(rep, indent=2))
    print("built", OUT)


if __name__ == "__main__":
    main()
