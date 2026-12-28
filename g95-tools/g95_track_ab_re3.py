#!/usr/bin/env python3
"""Round 3 Static RE for G95 Track A & Track B: Movie Rec Flag, ACT_OUT, Shutter Count, AE movw/movt, Open Gate."""
from __future__ import annotations

import os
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
    print("=== 1. 0x041C0550 (Night MTX table selector) ===")
    dis(0x041C0550, 0x30)

    print("\n=== 2. 0x0424C78A (Movie ctx getter) & 0x0427AC04 (mode->entry table) ===")
    dis(0x0424C78A, 0x34)
    print("  0x0427AC04:")
    dis(0x0427AC04, 0x60)

    print("\n=== 3. STRINGS AROUND SHUTTER / EEPROM / RECORDING ===")
    for va in [0x04261C10, 0x0449F520, 0x042F8380, 0x048F62E0, 0x048F6390, 0x041C88E0, 0x04520DF0]:
        chunk = PROG[va - BASE:va - BASE + 96]
        s = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        print(f"  {va:#010x}: {s}")

    print("\n=== 4. SCAN FOR 0x045148xx (AE TABLE) VIA MOVW/MOVT OR LITERAL ===")
    # Check table layout around 0x04514850..0x045148E0
    for off in range(0x04514858 - BASE, 0x045148E0 - BASE, 8):
        hx = PROG[off:off + 8].hex()
        print(f"  {BASE + off:#010x}: {hx}")
    # Scan for Thumb-2 movt with 0x0451 (imm16 = 0x0451: i=0, imm4=0, imm3=4, imm8=0x51 -> h1=0xf2c0, h2=0x4?51)
    hits_movt = []
    for off in range(0, len(PROG) - 4, 2):
        h1, h2 = struct.unpack_from("<HH", PROG, off)
        if h1 == 0xF2C0 and (h2 & 0x70FF) == 0x4051:
            hits_movt.append(BASE + off)
    print(f"  movt #0x0451 hits ({len(hits_movt)}): {[hex(x) for x in hits_movt[:15]]}")

    print("\n=== 5. SCAN FOR 0x04848Exx (IMX269 READOUT TABLE) VIA LITERAL/MOVT ===")
    hits_84 = []
    for off in range(0, len(PROG) - 4, 2):
        h1, h2 = struct.unpack_from("<HH", PROG, off)
        if h1 == 0xF2C0 and (h2 & 0x70FF) == 0x4084:
            hits_84.append(BASE + off)
    print(f"  movt #0x0484 hits ({len(hits_84)}): {[hex(x) for x in hits_84[:15]]}")
    # Also scan 4-byte aligned literals in 0x04847000..0x0484A000
    lits = []
    for off in range(0, len(PROG) - 4, 4):
        v = struct.unpack_from("<I", PROG, off)[0]
        if 0x04848D00 <= v <= 0x04849400:
            lits.append((BASE + off, v))
    print(f"  lits 0x04848D00..9400 ({len(lits)}): {[(hex(a), hex(v)) for a, v in lits[:15]]}")


if __name__ == "__main__":
    main()
