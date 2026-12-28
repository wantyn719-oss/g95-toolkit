#!/usr/bin/env python3
"""Rule 15.2 Binary Contract Audit for G95 NOVA v5.0 ZH."""
from __future__ import annotations

import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import capstone                                                   # noqa: E402
import g95_nova_v2_audit as VA                                    # noqa: E402
import g95_nova_v5_0_zh_build as B                                # noqa: E402

VA.B = B


def extract_movwt_literals(code: bytes, base_va: int) -> set[int]:
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
    movw_vals: dict[str, int] = {}
    full_vals: set[int] = set()
    for i in md.disasm(code, base_va):
        if i.mnemonic == "movw":
            reg, imm = i.op_str.split(", ")
            movw_vals[reg] = int(imm.lstrip("#"), 0)
        elif i.mnemonic == "movt":
            reg, imm = i.op_str.split(", ")
            if reg in movw_vals:
                full_vals.add(movw_vals[reg] | (int(imm.lstrip("#"), 0) << 16))
    return full_vals


def verify_binary_contracts() -> None:
    blob = open(B.OUT, "rb").read()
    rep = json.loads(open(B.REPORT, "r", encoding="utf-8").read())
    film_flags_va = int(rep["film_flags_va"], 16)

    text_lits = extract_movwt_literals(blob[B.TEXT_OFF:B.TEXT_OFF + B.TEXT_MAX], B.TEXT_VA)
    assert B.WIDTH_VA in text_lits, f"text_aa missing WIDTH_VA {B.WIDTH_VA:#x}"
    assert B.FONT_VA in text_lits, f"text_aa missing FONT_VA {B.FONT_VA:#x}"

    lr_lits = extract_movwt_literals(blob[B.LUT_READ_OFF:B.LUT_READ_OFF + B.LUT_READ_MAX], B.LUT_READ_VA)
    assert B.PATH_LUTS_VA in lr_lits, f"lut_read missing PATH_LUTS_VA {B.PATH_LUTS_VA:#x}"
    assert B.FILMS_VA in lr_lits, f"lut_read missing FILMS_VA {B.FILMS_VA:#x}"
    assert film_flags_va in lr_lits, f"lut_read missing film_flags_va {film_flags_va:#x}"

    lut_lits = extract_movwt_literals(blob[B.LUT_STUB_OFF:B.LUT_STUB_OFF + B.LUT_STUB_MAX], B.LUT_STUB_VA)
    assert B.FILMS_VA in lut_lits, f"lut_stub missing FILMS_VA {B.FILMS_VA:#x}"
    assert B.STATE_VA in lut_lits, f"lut_stub missing STATE_VA {B.STATE_VA:#x}"
    assert film_flags_va in lut_lits, f"lut_stub missing film_flags_va {film_flags_va:#x}"

    print(f"BINARY CONTRACT AUDIT PASS: WIDTH={B.WIDTH_VA:#x} FONT={B.FONT_VA:#x} FILMS={B.FILMS_VA:#x} FLAGS={film_flags_va:#x}")


if __name__ == "__main__":
    VA.main()
    verify_binary_contracts()
