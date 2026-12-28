#!/usr/bin/env python3
"""Offline RE for G95 v8.2:
  1. M-mode / Metering Exposure Compensation hook (C_ECAPP: GX80 0x130904 'push {r4-r6,lr}; mov r5, r0' in AE region).
  2. Recording Active Flag (p_recording) in 03_program.bin.
  3. Hidden Quality / Open Gate 4:3: locate G95 S_BASE (Rec Format / Rec Quality) & quality-ID table!
"""
from __future__ import annotations

import os
import re
import struct
import sys

from capstone import CS_ARCH_ARM, CS_MODE_THUMB, Cs

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE_DIR, "g95-tools"))
import g95_addr as A                                              # noqa: E402

PROG = open(os.path.join(BASE_DIR, "firmware/decoded/03_program.bin"), "rb").read()
BASE = A.PROGRAM_LINK_BASE
MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)


def dis(va: int, n: int = 80) -> None:
    off = va - BASE
    for ins in MD.disasm(PROG[off:off + n], va):
        print(f"  {ins.address:#010x}: {ins.bytes.hex():<10} {ins.mnemonic} {ins.op_str}")


def main() -> None:
    print("=== 1. SEARCH C_ECAPP (70 b5 05 46) IN G95 AE REGION (0x041F0000..0x04235000) ===")
    ae_slice = PROG[0x1F0000:0x235000]
    for m in re.finditer(b"\x70\xb5\x05\x46", ae_slice):
        va = BASE + 0x1F0000 + m.start()
        print(f"  HIT C_ECAPP candidate @ {va:#010x}:")
        dis(va, 48)

    print("\n=== 2. CHECK GX80-STYLE RECORDING GETTER IN 03_program.bin ===")
    # Search for 'Rec_Start' / 'Rec_Stop' callers or strings with 'MovieRec' / 'RecStatus'
    for pat in (b"RecStatus", b"REC_STATUS", b"IsRec", b"Movie_Rec", b"MOVREC"):
        hits = [BASE + m.start() for m in re.finditer(re.escape(pat), PROG, re.I)]
        if hits:
            print(f"  {pat!r}: {[hex(x) for x in hits[:8]]}")

    print("\n=== 3. SEARCH QUALITY RECORD TABLE FOR 3840x2160 / 3328x2496 / 4096x2160 ===")
    # Earlier we saw 3840x2160 u32 at 0x044D72E0, 0x044D72FC, 0x044D7318, and 4096x2160 at 0x044D7334!
    # Stride is 0x1C (28 bytes)!! Let's dump 0x044D72C0..0x044D7400!
    print("  Table around 0x044D72C0 (stride 0x1C):")
    for idx in range(12):
        va = 0x044D72CC + idx * 0x1C
        ws = struct.unpack_from("<7I", PROG, va - BASE)
        print(f"    row {idx:2d} @{va:#x}: {[hex(x) if x > 10000 else x for x in ws]}")


if __name__ == "__main__":
    main()
