#!/usr/bin/env python3
"""G95 playback text menu + LUT + GX9-style MUTEKEY=2 upstream selective key filter.

New file (AGENTS rule 13: never overwrite verified builders/snapshots).
Base: g95_menu_text_lut_build.py (hardware PASS 92e8ad7a, 2026-12-13).

prior-art:
  * third_party/repos/gx9-nova-menu/port/gx9/navv9/mute_key2.h & mute_key2.S (MUTEKEY=2):
    hook the key task's single BL to the 0x54-byte key-record builder
    (GX9 0x041B5C2C: bl 0x041B5150), call the original builder FIRST, then
    IRQ-locked clear ONLY the navigation bits in the published record BEFORE
    the compare/IPC publisher (GX9 0x041B4EE4) runs; never touch raw input,
    shutter, power, or mode dial.
  * third_party/repos/nova/developer/src/fw.c:197-244 (key_after):
    original scan first, edge detection via our own prev_raw, wait_release on
    menu close so closing a menu never leaks a release edge to the camera.
  * G95 03_program.bin static disassembly (2026-12-14):
    0x04270C3E (unique caller of 0x0426FCE4, orig 0xF851F7FF) is the exact G95
    equivalent of GX9 0x041B5C2C.  0x0426FCE4 builds ks = 0x06258348 (bank 0:
    +0x00 held, +0x04 pressed, +0x08 repeat, +0x0C released) from raw block
    0x062582F4; 0x0426FAB8 then checks +0x04/+0x08/+0x0C/... and 0x0426FA7A
    publishes 0x000EC001 IPC to task 8.

What changes vs 92e8ad7a:
  * Key hook moves from 0x040F8EF6 (bl 0x04270C02) to 0x04270C3E (bl 0x0426FCE4),
    the unique upstream funnel for both mode 0/1 and full/fast scan paths.
  * Key stub:
      - calls original 0x0426FCE4 FIRST with exact r0/r1/r2 and 8-byte aligned SP;
      - reads raw bank 0 held (word0) and released (word3) for our menu state
        machine (AF/AE opens in playback, Up/Down move sel 0..2, Left closes
        with wait_release, Right absorbed, Playback exit closes);
      - while menu is open (S_FLAGS bit0) or waiting for d-pad release (bit2),
        IRQ-locked clears ONLY d-pad mask 0x0F (Left|Right|Up|Down) from
        ks+0x00/0x04/0x08/0x0C; never touches 0x062582F4, Playback (0x20),
        AF/AE (0x400), MENU (0x10), DISP (0x40), shutter, or power.
  * S_HOLD (+0x18, unused in 92e8ad7a) counts muted scans.
  * Everything else (display swap hook, text renderer, font, strings, LUT live/
    still hooks, Velvia/Acros tables, stock buffers, log layout) is unchanged
    from verified 92e8ad7a.
"""
from __future__ import annotations

import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_addr as A                                              # noqa: E402
import g95_menu_text_build as T                                   # noqa: E402
import g95_menu_text_lut_build as L                               # noqa: E402

# Upstream key-record builder call site (exact G95 equivalent of GX9 0x041B5C2C)
MUTE2_LINK = 0x04270C3E
MUTE2_TARGET_LINK = 0x0426FCE4
MUTE2_SITE = A.program_link_to_runtime(MUTE2_LINK)
MUTE2_TARGET = A.program_link_to_runtime(MUTE2_TARGET_LINK)
MUTE2_ORIG = 0xF851F7FF            # ff f7 51 f8 = bl 0x0426FCE4
MUTE2_MASK = 0x0F                  # Left(1)|Right(2)|Up(4)|Down(8) only

OUT_DIR = os.path.join(BASE, "archive/experiments/menu_lut_mute2")
L.OUT_DIR = OUT_DIR
L.OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
L.REPORT = os.path.join(OUT_DIR, "menu_lut_mute2_report.json")
L.L.NOVALUTS = os.path.join(BASE, "third_party/repos/nova_dl/extracted/NOVALUTS.BIN")

# Point both T and L key-hook constants at the upstream builder call site
T.KEYSCAN_SITE = MUTE2_SITE
T.KEYSCAN_ORIG = MUTE2_ORIG
T.KEYSCAN_TARGET = MUTE2_TARGET
L.KEYSCAN_SITE = MUTE2_SITE
L.KEYSCAN_ORIG = MUTE2_ORIG


def build_stub() -> bytes:
    """Upstream MUTEKEY=2 hook at bl 0x0426FCE4: original first, then menu + mute."""
    src = [
        "push {r0-r6, lr}",                  # 32 B -> SP stays 8-byte aligned
        f"bl #{MUTE2_TARGET:#x}",            # call original 0x0426FCE4(ks, raw, mode) FIRST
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
        # ---- snapshot raw bank 0 held (word0) and released (word3) ------
        *L.S.mm("r4", T.KEY_STATE),
        "ldr r0, [r4]",                      # raw bank 0 held (d-pad/AF-AE/MENU)
        "ldr r6, [r3, #%d]" % L.S_PREV_AF,
        "str r0, [r3, #%d]" % L.S_PREV_AF,
        "ldr r2, [r4, #0xc]",                # bank 0 released (Playback = 0x20)
        "ldr r5, [r3, #%d]" % L.S_PREV_PLAY,
        "str r2, [r3, #%d]" % L.S_PREV_PLAY,
        "str r2, [r3, #%d]" % L.S_W3,
        # ---- Playback rising edge: toggle playback bit, close on leave ---
        "tst r2, #0x20",
        "beq play_done",
        "tst r5, #0x20",
        "bne play_done",
        "ldr r1, [r3, #%d]" % L.S_FLAGS,
        "eor r1, r1, #2",
        "str r1, [r3, #%d]" % L.S_FLAGS,
        "tst r1, #2",
        "bne play_done",
        "tst r1, #1",
        "beq play_done",
        "bic r1, r1, #1",
        "orr r1, r1, #4",                    # wait_release on playback exit
        "str r1, [r3, #%d]" % L.S_FLAGS,
        "ldr r5, [r3, #%d]" % L.S_CLOSE,
        "adds r5, #1",
        "str r5, [r3, #%d]" % L.S_CLOSE,
        *L.S.mm("r5", L.GUARD_VA),
        "movs r2, #0",
        "str r2, [r5]",
        "play_done:",
        # ---- menu state machine (r0 = raw held, r6 = prev raw held) ------
        "bic r5, r0, r6",                    # r5 = rising edges (raw & ~prev)
        "ldr r1, [r3, #%d]" % L.S_FLAGS,
        "tst r1, #1",
        "bne menu_open",
        # closed: AF/AE rising edge in playback opens menu (keeps S_SEL)
        "tst r5, #0x400",
        "beq check_mute",
        "tst r1, #2",
        "beq check_mute",
        "orr r1, r1, #1",
        "str r1, [r3, #%d]" % L.S_FLAGS,
        "ldr r2, [r3, #%d]" % L.S_OPEN,
        "adds r2, #1",
        "str r2, [r3, #%d]" % L.S_OPEN,
        "b check_mute",
        # open: Up(4), Down(8), Left(1) closes with wait_release; Right(2) absorbed
        "menu_open:",
        "tst r5, #0x4",
        "beq dpad_down",
        "ldr r2, [r3, #%d]" % L.S_SEL,
        "subs r2, #1",
        "bge up_ok",
        "movs r2, #2",
        "up_ok:",
        "str r2, [r3, #%d]" % L.S_SEL,
        "b sel_step",
        "dpad_down:",
        "tst r5, #0x8",
        "beq dpad_close",
        "ldr r2, [r3, #%d]" % L.S_SEL,
        "adds r2, #1",
        "cmp r2, #3",
        "blo down_ok",
        "movs r2, #0",
        "down_ok:",
        "str r2, [r3, #%d]" % L.S_SEL,
        "sel_step:",
        "ldr r2, [r3, #%d]" % L.S_DPOS,
        "adds r2, #1",
        "str r2, [r3, #%d]" % L.S_DPOS,
        "b check_mute",
        "dpad_close:",
        "tst r5, #0x1",
        "beq check_mute",
        "bic r1, r1, #1",                    # close menu
        "orr r1, r1, #4",                    # set wait_release (NOVA fw.c)
        "str r1, [r3, #%d]" % L.S_FLAGS,
        "ldr r2, [r3, #%d]" % L.S_CLOSE,
        "adds r2, #1",
        "str r2, [r3, #%d]" % L.S_CLOSE,
        "ldr r2, [r3, #%d]" % L.S_DNEG,
        "adds r2, #1",
        "str r2, [r3, #%d]" % L.S_DNEG,
        *L.S.mm("r5", L.GUARD_VA),
        "movs r2, #0",
        "str r2, [r5]",
        # ---- MUTEKEY=2: IRQ-locked clear of d-pad 0x0F in ks[0..3] -------
        "check_mute:",
        "ldr r1, [r3, #%d]" % L.S_FLAGS,
        "tst r1, #5",                        # bit0 menu_open | bit2 wait_release
        "beq ks_done",
        "tst r1, #1",
        "bne do_mute",
        # menu closed, wait_release active: clear wait_release once d-pad == 0
        "tst r0, #%d" % MUTE2_MASK,
        "bne do_mute",
        "bic r1, r1, #4",
        "str r1, [r3, #%d]" % L.S_FLAGS,
        "b ks_done",
        "do_mute:",
        "mrs r5, cpsr",
        "cpsid i",
        "movs r1, #4",
        "mute_loop:",
        "ldr r2, [r4]",
        "bic r2, r2, #%d" % MUTE2_MASK,
        "str r2, [r4], #4",
        "subs r1, #1",
        "bne mute_loop",
        "msr cpsr_c, r5",
        "ldr r2, [r3, #%d]" % L.S_HOLD,      # muted-scan counter
        "adds r2, #1",
        "str r2, [r3, #%d]" % L.S_HOLD,
        "ks_done:",
        "pop {r0-r6, pc}",
    ]
    return L.S.fix_external_bls(
        L.S.assemble(src, L.STUB_VA, "menu lut mute2 stub"),
        L.STUB_VA, [MUTE2_TARGET])


T.build_stub = build_stub

if __name__ == "__main__":
    L.main()
