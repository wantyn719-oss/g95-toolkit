#!/usr/bin/env python3
"""Rule 15.2 Binary Contract Audit for G95 NOVA v6.1 ZH (confirms 0x0424C2B6 is NEVER touched!)."""
from __future__ import annotations

import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_nova_v2_audit as VA                                    # noqa: E402
import g95_nova_v6_0_zh_audit as A60                              # noqa: E402
import g95_nova_v6_0_zh_build as B60                              # noqa: E402
import g95_nova_v6_1_zh_build as B                                # noqa: E402

VA.B = B


def verify_binary_contracts() -> None:
    blob = open(B.OUT, "rb").read()
    rep = json.loads(open(B.REPORT, "r", encoding="utf-8").read())
    film_flags_va = int(rep["film_flags_va"], 16)

    text_lits = A60.extract_movwt_literals(blob[B.TEXT_OFF:B.TEXT_OFF + B.TEXT_MAX], B.TEXT_VA)
    assert B.WIDTH_VA in text_lits and B.FONT_VA in text_lits

    lr_lits = A60.extract_movwt_literals(blob[B.LUT_READ_OFF:B.LUT_READ_OFF + B.LUT_READ_MAX], B.LUT_READ_VA)
    assert B.PATH_LUTS_VA in lr_lits and B.FILMS_VA in lr_lits and film_flags_va in lr_lits

    vid_lits = A60.extract_movwt_literals(blob[B.VID_APPLY_OFF:B.VID_APPLY_OFF + B.VID_APPLY_MAX], B.VID_APPLY_VA)
    assert B60.BR_CLAMP_SITE not in vid_lits, "v6.1 MUST NOT touch 0x0424C2B6 96M clamp!"
    assert B.REC_LIMIT_SITE in vid_lits

    print(f"BINARY CONTRACT AUDIT PASS (v6.1): WIDTH={B.WIDTH_VA:#x} FONT={B.FONT_VA:#x} 4K_CLAMP_UNTOUCHED=OK")


if __name__ == "__main__":
    VA.main()
    verify_binary_contracts()
