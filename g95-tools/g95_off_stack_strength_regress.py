#!/usr/bin/env python3
"""Focused regression check for the 'stack LUT OFF + RIGHT' bug (normal menu + Peek dual tab).

Runs the real key stub from the built plugin (Unicorn) with real installer-loaded state:
  1. Normal NOVA menu Page 1 Row 4 (胶片与色彩 -> 叠加强度): S_LUT2_STR_B=0, press RIGHT
     must be a strict no-op (strength stays 0, film stays unchanged, LUT_ON/VER unchanged).
  2. Peek dual-tab stack strength: same no-op when S_LUT2_STR_B=0.

Usage: python g95-tools/g95_off_stack_strength_regress.py [suffix]   # default r9
Exit 0 only if BOTH paths pass.
"""
from __future__ import annotations

import importlib
import os
import struct
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))


def main() -> int:
    suffix = sys.argv[1] if len(sys.argv) > 1 else "r9"
    B = importlib.import_module(f"g95_nova_v10_0_zh_build_{suffix}")
    V = importlib.import_module(f"g95_nova_v10_0_zh_verify_{suffix}")
    blob = open(B.OUT, "rb").read()
    prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    uc, vfs, meta = V.make_sim(blob, prog)
    V.run_fn(uc, B.INST_VA)

    def state_u32(off: int) -> int:
        return struct.unpack("<I", uc.mem_read(B.STATE_VA + off, 4))[0]

    def state_b(off: int) -> int:
        return uc.mem_read(B.STATE_VA + off, 1)[0]

    failures = []

    # 1) Normal NOVA menu: Page 1 Row 4 (叠加强度), stack OFF, press RIGHT.
    uc.mem_write(B.STATE_VA + B.V2.S_SW30, struct.pack("<I", 0x100 & B.SW30_MASK))
    meta["sw30"] = 0x100
    uc.mem_write(B.STATE_VA + B.V2.S_FLAGS, struct.pack("<I", 1))
    uc.mem_write(B.STATE_VA + B.V2.S_PAGE, struct.pack("<I", 1))
    uc.mem_write(B.STATE_VA + B.V2.S_ROW, struct.pack("<I", 4))
    uc.mem_write(B.STATE_VA + B.S_PEEK_B, b"\x00")
    uc.mem_write(B.STATE_VA + B.S_LUT2_FILM_B, b"\x00")
    uc.mem_write(B.STATE_VA + B.S_LUT2_STR_B, b"\x00")
    uc.mem_write(B.STATE_VA + B.V2.S_LUT_ON, struct.pack("<I", 1))
    ver0 = state_u32(B.V2.S_LUT_VER)
    V.press_key(uc, meta, 0x02)
    got = (state_b(B.S_LUT2_STR_B), state_b(B.S_LUT2_FILM_B), state_u32(B.V2.S_LUT_ON), state_u32(B.V2.S_LUT_VER))
    want = (0, 0, 1, ver0)
    print(f"normal_menu_row4 off+RIGHT: got (str,film,on,ver)={got} want={want}")
    if got != want:
        failures.append("normal menu Page1 Row4 叠加强度 OFF+RIGHT changed state "
                        f"(str={got[0]}, film={got[1]}, on={got[2]}, ver={got[3]}, ver0={ver0})")

    # 2) Peek dual-tab stack strength, stack OFF, press RIGHT.
    uc.mem_write(B.STATE_VA + B.V2.S_SW30, struct.pack("<I", 0x100 & B.SW30_MASK))
    meta["sw30"] = 0x100
    uc.mem_write(B.STATE_VA + B.V2.S_FLAGS, struct.pack("<I", 1))
    uc.mem_write(B.STATE_VA + B.V2.S_PAGE, struct.pack("<I", 1))
    uc.mem_write(B.STATE_VA + B.V2.S_ROW, struct.pack("<I", 1))
    uc.mem_write(B.STATE_VA + B.S_PEEK_B, b"\x01")
    uc.mem_write(B.STATE_VA + B.S_LUT_TAB_B, b"\x01")
    uc.mem_write(B.STATE_VA + B.S_LUT2_FILM_B, b"\x00")
    uc.mem_write(B.STATE_VA + B.S_LUT2_STR_B, b"\x00")
    uc.mem_write(B.STATE_VA + B.V2.S_LUT_ON, struct.pack("<I", 1))
    ver1 = state_u32(B.V2.S_LUT_VER)
    V.press_key(uc, meta, 0x02)
    got2 = (state_b(B.S_LUT2_STR_B), state_b(B.S_LUT2_FILM_B), state_u32(B.V2.S_LUT_ON), state_u32(B.V2.S_LUT_VER))
    want2 = (0, 0, 1, ver1)
    print(f"peek_dual_tab off+RIGHT: got (str,film,on,ver)={got2} want={want2}")
    if got2 != want2:
        failures.append("Peek dual tab stack OFF+RIGHT changed state")

    if failures:
        for f in failures:
            print("FAIL:", f)
        return 1
    print("PASS: both normal menu Row4 and Peek dual-tab stack OFF+RIGHT are strict no-ops")
    return 0


if __name__ == "__main__":
    sys.exit(main())
