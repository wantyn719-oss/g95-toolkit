#!/usr/bin/env python3
"""Key-event filter, LR-corrected (new file, rule 13).

2f093629 and the 9aaa0776 probe both froze on the first key event.  Root
cause found: the trampoline popped LR *before* `bl writer`, so the BL
overwrote LR with its own return address and the final `bx lr` jumped back
into the trampoline -- an infinite loop.  The site itself was never at
fault.

This build keeps the filtering logic but restores LR *after* the call:

    push {r4,r5,r6,lr}
    ...read state, filter r1...
    bl   writer            ; LR := inside trampoline
    pop  {r4,r5,r6,lr}     ; LR := the consumer's continuation
    bx   lr                ; returns to the continuation

Everything else is the verified d-pad image (43a7ef68) plus the drop
layer from 2f093629.
"""
from __future__ import annotations

import json
import os
import struct
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_menu_text_lut_drop_build as D                          # noqa: E402

L = D.L
S = L.S

OUT_DIR = os.path.join(BASE, "archive/experiments/menu_text_lut_drop2")
L.OUT_DIR = OUT_DIR
L.OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
L.REPORT = os.path.join(OUT_DIR, "menu_text_lut_drop2_report.json")


def build_drop_tramp() -> bytes:
    """Filter d-pad/SET out of the key event; LR restored after the call."""
    src = [
        "push {r4, r5, r6, lr}",
        *S.mm("r4", L.STATE_VA),
        "ldr r5, [r4]",
        *S.mm("r6", L.STATE_MAGIC),
        "cmp r5, r6",
        "bne drop_call",
        "ldr r5, [r4, #%d]" % L.S_FLAGS,
        "tst r5, #1",
        "bne drop_apply",
        "ldr r5, [r4, #%d]" % D.S_DROP,
        "cbz r5, drop_call",
        "drop_apply:",
        "movs r5, #0x2f",
        "movt r5, #0x2f",
        "bic r1, r1, r5",
        "drop_call:",
        f"bl #{D.DROP_WRITER:#x}",     # LR is clobbered here, on purpose
        "pop {r4, r5, r6, lr}",        # restore the continuation AFTER
        "bx lr",
    ]
    code = S.assemble(src, D.DROP_TRAMP_VA, "drop tramp lr-fix")
    return S.fix_external_bls(code, D.DROP_TRAMP_VA, [D.DROP_WRITER])


D.build_drop_tramp = build_drop_tramp


def main() -> None:
    D.main()
    rep = json.load(open(L.REPORT, encoding="utf-8"))
    rep["mode"] = "key filter, LR restored after the writer call"
    rep["drop"]["lr_fix"] = ("pop moved after bl; the 2f093629 and 9aaa0776 "
                             "freeze was bx lr looping inside the trampoline")
    open(L.REPORT, "w", encoding="utf-8").write(json.dumps(rep, indent=2))
    print(f"drop2 build: {L.OUT} sha={rep['sha256']}")


if __name__ == "__main__":
    main()
