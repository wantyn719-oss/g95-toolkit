#!/usr/bin/env python3
"""Static audit for G95 NOVA v4.5 ZH (includes WIDTH_VA / FONT_VA machine-code verification)."""
from __future__ import annotations

import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import capstone                                                   # noqa: E402
import g95_nova_v2_audit as VA                                    # noqa: E402
import g95_nova_v4_5_zh_build as B                                # noqa: E402

VA.B = B


def verify_text_aa_vas() -> None:
    blob = open(B.OUT, "rb").read()
    code = blob[B.TEXT_OFF:B.TEXT_OFF + B.TEXT_MAX]
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
    movw_vals: dict[str, int] = {}
    full_vals: set[int] = set()
    for i in md.disasm(code, B.TEXT_VA):
        if i.mnemonic == "movw":
            reg, imm = i.op_str.split(", ")
            movw_vals[reg] = int(imm.lstrip("#"), 0)
        elif i.mnemonic == "movt":
            reg, imm = i.op_str.split(", ")
            if reg in movw_vals:
                full_vals.add(movw_vals[reg] | (int(imm.lstrip("#"), 0) << 16))
    assert B.WIDTH_VA in full_vals, f"text_aa missing WIDTH_VA {B.WIDTH_VA:#x}! got {[hex(x) for x in full_vals]}"
    assert B.FONT_VA in full_vals, f"text_aa missing FONT_VA {B.FONT_VA:#x}! got {[hex(x) for x in full_vals]}"
    print(f"TEXT_AA VA CHECK PASS: WIDTH_VA={B.WIDTH_VA:#x}, FONT_VA={B.FONT_VA:#x}")


if __name__ == "__main__":
    VA.main()
    verify_text_aa_vas()
