#!/usr/bin/env python3
"""Locate G95's S2 / S_BASE (UI/Camera working struct) & p_recording() via 1799 (0x707 = 29:59) & 0x40000 setting base."""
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


def dis(va: int, n: int = 72) -> None:
    off = va - BASE
    for ins in MD.disasm(PROG[off:off + n], va):
        print(f"  {ins.address:#010x}: {ins.bytes.hex():<10} {ins.mnemonic} {ins.op_str}")


def main() -> None:
    print("=== 1. SEARCH movw r?, #0x707 (1799 = 29:59) or #0x708 (1800) IN 03_program.bin ===")
    # movw Rd, #0x0707: i=0, imm4=0, imm3=7, imm8=0x07 -> h1=0xf240, h2=0x7?07
    # movw Rd, #0x0708: h1=0xf240, h2=0x7?08
    for target, label in ((0x707, "1799 (29:59)"), (0x708, "1800 (30:00)")):
        hits = []
        for off in range(0, len(PROG) - 4, 2):
            h1, h2 = struct.unpack_from("<HH", PROG, off)
            if h1 == 0xF240 and (h2 & 0x70FF) == ((target & 0x700) << 4 | (target & 0xFF)):
                hits.append(BASE + off)
        print(f"  movw #{label} ({len(hits)}): {[hex(x) for x in hits[:12]]}")

    print("\n=== 2. SEARCH FOR SETTING-ID 0x00040000 BASE IN 03_program.bin ===")
    hits40k = []
    for off in range(0, len(PROG) - 4, 4):
        v = struct.unpack_from("<I", PROG, off)[0]
        if v == 0x00040000:
            hits40k.append(BASE + off)
    print(f"  0x00040000 literal hits ({len(hits40k)}): {[hex(x) for x in hits40k[:12]]}")

    print("\n=== 3. SEARCH FOR 0x000400CC (MF Assist Mag) OR 0x000400EF (Movie Quality) ===")
    for val, name in ((0x000400CC, "MFA_MAG"), (0x000400EF, "MOV_QUAL"), (0x00040074, "REC_FMT")):
        h = []
        for off in range(0, len(PROG) - 4, 4):
            if struct.unpack_from("<I", PROG, off)[0] == val:
                h.append(BASE + off)
        if h:
            print(f"  {name} ({val:#x}): {[hex(x) for x in h[:8]]}")

    print("\n=== 4. CHECK 0x041F0000..0x04235000 FOR Bv/EC SUBTRACTION (sub r?, r?, r? near ldrsh) ===")
    # Disassemble around 0x042126b8 or check who calls 0x041feda0 (from earlier 0x041ff424!)
    print("  0x041feda0 (called right after AE table load at 0x041ff424):")
    dis(0x041FEDA0, 64)


if __name__ == "__main__":
    main()
