#!/usr/bin/env python3
"""d-pad navigation for the verified three-row menu (new file, rule 13).

Base: g95_menu_text_lut_build.py (hardware PASS 92e8ad7a, 2026-12-13).
Only the key stub changes:

  * AF/AE  : opens the menu in playback (no longer cycles the selection)
  * Up     : sel = (sel + 2) % 3
  * Down   : sel = (sel + 1) % 3
  * SET    : closes the menu (bit inferred from the key map, never measured)
  * Left   : closes the menu (measured bit 0x01; back-up for SET)
  * Playback exit still closes, and still reloads on the next Playback.

Everything else (display half, LUT layer, tables, installer, hooks) is taken
from the verified base unchanged; the audit asserts those spans are
byte-identical to the 92e8ad7a snapshot.
"""
from __future__ import annotations

import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_menu_text_build as T                                   # noqa: E402
import g95_menu_text_lut_build as L                               # noqa: E402

OUT_DIR = os.path.join(BASE, "archive/experiments/menu_text_lut_dpad")
L.OUT_DIR = OUT_DIR
L.OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
L.REPORT = os.path.join(OUT_DIR, "menu_text_lut_dpad_report.json")


def build_stub() -> bytes:
    """Key half: d-pad navigation. Original scan first, ks is read-only."""
    src = [
        "push {r0-r7, lr}",
        f"bl #{T.KEYSCAN_TARGET:#x}",        # NOVA: original scan first
        *L.S.mm("r3", L.STATE_VA),
        "ldr r0, [r3, #%d]" % L.S_HITS,
        "adds r0, #1",
        "str r0, [r3, #%d]" % L.S_HITS,
        "ldr r12, [r3]",
        "str r12, [r3, #%d]" % L.S_SEEN,
        *L.S.mm("r0", L.STATE_MAGIC),
        "cmp r12, r0",
        "bne ks_done",
        "ldr r0, [r3, #%d]" % L.S_SCANS,
        "adds r0, #1",
        "str r0, [r3, #%d]" % L.S_SCANS,
        # ---- snapshot both key words -----------------------------------
        *L.S.mm("r4", T.KEY_STATE),
        "ldr r0, [r4]",                      # word0: d-pad/AF-AE/SET
        "ldr r6, [r3, #%d]" % L.S_PREV_AF,
        "str r0, [r3, #%d]" % L.S_PREV_AF,
        "ldr r2, [r4, #0xc]",                # word3: Playback
        "ldr r7, [r3, #%d]" % L.S_PREV_PLAY,
        "str r2, [r3, #%d]" % L.S_PREV_PLAY,
        "str r2, [r3, #%d]" % L.S_W3,
        # ---- Playback rising edge: toggle playback bit, close on leave ---
        "tst r2, #0x20",
        "beq play_done",
        "tst r7, #0x20",
        "bne play_done",
        "ldr r1, [r3, #%d]" % L.S_FLAGS,
        "eor r1, r1, #2",
        "str r1, [r3, #%d]" % L.S_FLAGS,
        "tst r1, #2",
        "bne play_done",
        "tst r1, #1",
        "beq play_done",
        "bic r1, r1, #1",
        "str r1, [r3, #%d]" % L.S_FLAGS,
        "ldr r0, [r3, #%d]" % L.S_CLOSE,
        "adds r0, #1",
        "str r0, [r3, #%d]" % L.S_CLOSE,
        *L.S.mm("r5", L.GUARD_VA),
        "movs r0, #0",
        "str r0, [r5]",
        "b play_done",
        "play_done:",
        # ---- menu closed: AF/AE rising edge in playback opens it ---------
        "ldr r1, [r3, #%d]" % L.S_FLAGS,
        "tst r1, #1",
        "bne menu_open",
        "tst r0, #0x400",
        "beq ks_done",
        "tst r6, #0x400",
        "bne ks_done",
        "tst r1, #2",
        "beq ks_done",
        "orr r1, r1, #1",
        "str r1, [r3, #%d]" % L.S_FLAGS,
        "ldr r0, [r3, #%d]" % L.S_OPEN,
        "adds r0, #1",
        "str r0, [r3, #%d]" % L.S_OPEN,
        "movs r0, #0",
        "str r0, [r3, #%d]" % L.S_SEL,
        "b ks_done",
        # ---- menu open: d-pad navigation --------------------------------
        "menu_open:",
        # Up (0x4): sel = (sel + 2) % 3
        "tst r0, #0x4",
        "beq dpad_down",
        "tst r6, #0x4",
        "bne dpad_down",
        "ldr r1, [r3, #%d]" % L.S_SEL,
        "subs r1, #1",
        "bge up_ok",
        "movs r1, #2",
        "up_ok:",
        "str r1, [r3, #%d]" % L.S_SEL,
        "b sel_step",
        # Down (0x8): sel = (sel + 1) % 3
        "dpad_down:",
        "tst r0, #0x8",
        "beq dpad_close",
        "tst r6, #0x8",
        "bne dpad_close",
        "ldr r1, [r3, #%d]" % L.S_SEL,
        "adds r1, #1",
        "cmp r1, #3",
        "blo down_ok",
        "movs r1, #0",
        "down_ok:",
        "str r1, [r3, #%d]" % L.S_SEL,
        "b sel_step",
        "sel_step:",
        "ldr r0, [r3, #%d]" % L.S_DPOS,
        "adds r0, #1",
        "str r0, [r3, #%d]" % L.S_DPOS,
        "b ks_done",
        # SET (0x20) or Left (0x01): close
        "dpad_close:",
        "tst r0, #0x20",
        "beq try_left",
        "tst r6, #0x20",
        "bne ks_done",
        "b do_close",
        "try_left:",
        "tst r0, #0x1",
        "beq ks_done",
        "tst r6, #0x1",
        "bne ks_done",
        "do_close:",
        "ldr r1, [r3, #%d]" % L.S_FLAGS,
        "bic r1, r1, #1",
        "str r1, [r3, #%d]" % L.S_FLAGS,
        "ldr r0, [r3, #%d]" % L.S_CLOSE,
        "adds r0, #1",
        "str r0, [r3, #%d]" % L.S_CLOSE,
        "ldr r0, [r3, #%d]" % L.S_DNEG,     # SET/Left close counter
        "adds r0, #1",
        "str r0, [r3, #%d]" % L.S_DNEG,
        *L.S.mm("r5", L.GUARD_VA),
        "movs r0, #0",
        "str r0, [r5]",
        "ks_done:",
        "pop {r0-r7, lr}",
        "bx lr",
    ]
    return L.S.fix_external_bls(
        L.S.assemble(src, L.STUB_VA, "menu text d-pad stub"),
        L.STUB_VA, [T.KEYSCAN_TARGET])


# Patch the base builder's stub factory before it assembles the image.
T.build_stub = build_stub

if __name__ == "__main__":
    L.main()
