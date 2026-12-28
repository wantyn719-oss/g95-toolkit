#!/usr/bin/env python3
"""Pass-through probe for the key-event hook (new file, rule 13).

2f093629 froze on the first call after install.  The site encoding, the
trampoline bytes and the writer call were all verified, and the sim
passes, so the open question is whether the *site/context* is safe at all.
This image is byte-identical to 2f093629 except the trampoline body:

    push {r4, lr}
    pop  {r4, lr}
    bl   <ring writer>
    bx   lr

No memory reads, no filtering, no state dependency -- exactly the original
call, forwarded.  One normal session tells us:

  * survives -> the hook point is safe; the freeze came from the state
    read (0x847C0D00) in that context.  Next step: keep the decision flag
    in the plugin's own executing page.
  * freezes  -> this consumer path is not safe to hook; abandon this layer
    and move to the UI action dispatcher probe.

Card is restored to 43a7ef68 until this probe is explicitly authorised.
"""
from __future__ import annotations

import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_menu_text_lut_drop_build as D                          # noqa: E402

L = D.L
S = L.S

OUT_DIR = os.path.join(BASE, "archive/experiments/menu_text_lut_pass")
L.OUT_DIR = OUT_DIR
L.OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
L.REPORT = os.path.join(OUT_DIR, "menu_text_lut_pass_report.json")


def build_drop_tramp() -> bytes:
    """Original call forwarded unchanged; no memory access at all."""
    src = [
        "push {r4, lr}",          # keep 8-byte alignment at the call
        "pop {r4, lr}",
        f"bl #{D.DROP_WRITER:#x}",
        "bx lr",
    ]
    code = S.assemble(src, D.DROP_TRAMP_VA, "pass-through tramp")
    return S.fix_external_bls(code, D.DROP_TRAMP_VA, [D.DROP_WRITER])


D.build_drop_tramp = build_drop_tramp


def main() -> None:
    D.main()
    rep = json.load(open(L.REPORT, encoding="utf-8"))
    rep["mode"] = "pass-through probe (no memory access, no filtering)"
    rep["drop"]["mode"] = rep["mode"]
    rep["drop"]["mask"] = "none in this probe"
    rep["drop"]["purpose"] = ("isolate site/context safety from the state "
                              "read that 2f093629 depended on")
    open(L.REPORT, "w", encoding="utf-8").write(json.dumps(rep, indent=2))
    print(f"pass-through probe: {L.OUT} sha={rep['sha256']}")


if __name__ == "__main__":
    main()
