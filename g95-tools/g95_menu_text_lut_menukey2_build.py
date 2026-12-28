#!/usr/bin/env python3
"""MENU-key menu, Right closes (new file, rule 13).

2026-12-14 test of 355088b3:
  * the frozen overlay does cover the stock menu (not visible) -- good;
  * Left is consumed by the stock menu, but Right leaks to playback
    (photo switch) and seems to close the stock menu, after which every
    later key leaks and lags;
  * MENU closes our menu while the stock menu had been closed, so the
    stock menu gets revealed.

Fix (one change): Right (0x2) rising edge closes our menu and clears the
guard, so the state never stays "open" after the stock menu has been
kicked out by Right.  Everything else is 355088b3.
"""
from __future__ import annotations

import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_menu_text_lut_menukey_build as M                        # noqa: E402

L = M.L
S = L.S
T = M.T
D = M.D

OUT_DIR = os.path.join(BASE, "archive/experiments/menu_text_lut_menukey2")
L.OUT_DIR = OUT_DIR
L.OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
L.REPORT = os.path.join(OUT_DIR, "menu_text_lut_menukey2_report.json")


def build_stub() -> bytes:
    src = [
        "push {r0-r7, lr}",
        f"bl #{T.KEYSCAN_TARGET:#x}",
        *S.mm("r3", L.STATE_VA),
        "ldr r0, [r3, #%d]" % L.S_HITS,
        "adds r0, #1",
        "str r0, [r3, #%d]" % L.S_HITS,
        "ldr r12, [r3]",
        "str r12, [r3, #%d]" % L.S_SEEN,
        *S.mm("r0", L.STATE_MAGIC),
        "cmp r12, r0",
        "bne ks_done",
        "ldr r0, [r3, #%d]" % L.S_SCANS,
        "adds r0, #1",
        "str r0, [r3, #%d]" % L.S_SCANS,
        *S.mm("r4", T.KEY_STATE),
        "ldr r0, [r4]",
        "ldr r6, [r3, #%d]" % L.S_PREV_AF,
        "str r0, [r3, #%d]" % L.S_PREV_AF,
        "ldr r2, [r4, #0xc]",
        "ldr r7, [r3, #%d]" % L.S_PREV_PLAY,
        "str r2, [r3, #%d]" % L.S_PREV_PLAY,
        "str r2, [r3, #%d]" % L.S_W3,
        # ---- MENU rising edge: toggle our menu -------------------------
        "tst r0, #0x10",
        "beq no_menu_key",
        "tst r6, #0x10",
        "bne no_menu_key",
        "ldr r1, [r3, #%d]" % L.S_FLAGS,
        "eor r1, r1, #1",
        "str r1, [r3, #%d]" % L.S_FLAGS,
        "tst r1, #1",
        "beq menu_key_close",
        "ldr r0, [r3, #%d]" % L.S_OPEN,
        "adds r0, #1",
        "str r0, [r3, #%d]" % L.S_OPEN,
        "movs r0, #0",
        "str r0, [r3, #%d]" % L.S_SEL,
        "b ks_done",
        "menu_key_close:",
        "ldr r0, [r3, #%d]" % L.S_CLOSE,
        "adds r0, #1",
        "str r0, [r3, #%d]" % L.S_CLOSE,
        *S.mm("r5", L.GUARD_VA),
        "movs r0, #0",
        "str r0, [r5]",
        "b ks_done",
        "no_menu_key:",
        # ---- Right rising edge: close our menu (the stock menu leaks it) -
        "tst r0, #0x2",
        "beq no_right",
        "tst r6, #0x2",
        "bne no_right",
        "ldr r1, [r3, #%d]" % L.S_FLAGS,
        "tst r1, #1",
        "beq no_right",
        "bic r1, r1, #1",
        "str r1, [r3, #%d]" % L.S_FLAGS,
        "ldr r0, [r3, #%d]" % L.S_CLOSE,
        "adds r0, #1",
        "str r0, [r3, #%d]" % L.S_CLOSE,
        *S.mm("r5", L.GUARD_VA),
        "movs r0, #0",
        "str r0, [r5]",
        "b ks_done",
        "no_right:",
        # ---- leaving playback closes ------------------------------------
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
        *S.mm("r5", L.GUARD_VA),
        "movs r0, #0",
        "str r0, [r5]",
        "play_done:",
        # ---- open: Up / Down --------------------------------------------
        "ldr r1, [r3, #%d]" % L.S_FLAGS,
        "tst r1, #1",
        "beq ks_done",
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
        "dpad_down:",
        "tst r0, #0x8",
        "beq ks_done",
        "tst r6, #0x8",
        "bne ks_done",
        "ldr r1, [r3, #%d]" % L.S_SEL,
        "adds r1, #1",
        "cmp r1, #3",
        "blo down_ok",
        "movs r1, #0",
        "down_ok:",
        "str r1, [r3, #%d]" % L.S_SEL,
        "sel_step:",
        "ldr r0, [r3, #%d]" % L.S_DPOS,
        "adds r0, #1",
        "str r0, [r3, #%d]" % L.S_DPOS,
        "ks_done:",
        "pop {r0-r7, lr}",
        "bx lr",
    ]
    return S.fix_external_bls(
        S.assemble(src, L.STUB_VA, "menu key stub right-close"),
        L.STUB_VA, [T.KEYSCAN_TARGET])


T.build_stub = build_stub


def main() -> None:
    L.main()
    rep = json.load(open(L.REPORT, encoding="utf-8"))
    rep["mode"] = ("MENU toggles the menu; Right closes it (the stock menu "
                   "leaks Right and drops out); Up/Down select")
    rep["right_close"] = ("0x2 rising edge while open: close, guard cleared "
                          "-- prevents every later key leaking to playback")
    open(L.REPORT, "w", encoding="utf-8").write(json.dumps(rep, indent=2))
    print(f"menukey2 build: {L.OUT} sha={rep['sha256']}")


if __name__ == "__main__":
    main()
