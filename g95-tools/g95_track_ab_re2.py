#!/usr/bin/env python3
"""Round 2 Static RE for G95 Track A & Track B: ACT_OUT, Rec Flag, AE Table xrefs, Shutter Count, Open Gate key table."""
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
PB2 = open(os.path.join(BASE_DIR, "firmware/decoded/06_postboot2.bin"), "rb").read()
BASE = A.PROGRAM_LINK_BASE
MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)


def dis(va: int, n: int = 96) -> None:
    off = va - BASE
    for ins in MD.disasm(PROG[off:off + n], va):
        print(f"  {ins.address:#010x}: {ins.bytes.hex():<10} {ins.mnemonic} {ins.op_str}")


def main() -> None:
    print("=== 1. NIGHT MTX ENTRY (0x0437BEC0..0x0437BF14) & ACT_OUT ===")
    dis(0x0437BEC0, 0x54)
    # Find callers of 0x0437BEC0..0x0437BEE0 or refs to 0x05ec4ed0
    pat_mtx = struct.pack("<I", 0x05EC4ED0)
    print("  refs to 0x05ec4ed0:", [hex(BASE + m.start()) for m in re.finditer(re.escape(pat_mtx), PROG)])

    print("\n=== 2. AE TABLE BASE XREFS (0x04514700..0x04514870) ===")
    for off in range(0, len(PROG) - 4, 4):
        v = struct.unpack_from("<I", PROG, off)[0]
        if 0x04514600 <= v <= 0x04514870:
            print(f"  lit @{BASE + off:#010x} -> {v:#010x}")

    print("\n=== 3. RECORDING STATE / MOVIE REC STRINGS IN 03_program.bin ===")
    for pat in [b"MovieRec", b"REC_START", b"RecStart", b"IsRec", b"RECORDING", b"RecMode", b"REC_STATE"]:
        hits = [BASE + m.start() for m in re.finditer(re.escape(pat), PROG, re.I)]
        if hits:
            print(f"  {pat!r}: {[hex(x) for x in hits[:8]]}")

    print("\n=== 4. SHUTTER COUNT / EEPROM STRINGS (ASCII + UTF-16LE) ===")
    for s in [b"SHTCNT", b"PWRCNT", b"STBCNT", b"SHUTTER", b"Shutt", b"EEPROM"]:
        h1 = [BASE + m.start() for m in re.finditer(re.escape(s), PROG, re.I)]
        s16 = s.decode().encode("utf-16le")
        h16 = [BASE + m.start() for m in re.finditer(re.escape(s16), PROG)]
        h2 = [m.start() for m in re.finditer(re.escape(s), PB2, re.I)]
        if h1 or h16 or h2:
            print(f"  {s!r}: prog={len(h1)} {[hex(x) for x in h1[:4]]}, u16={len(h16)} {[hex(x) for x in h16[:4]]}, pb2={len(h2)}")

    print("\n=== 5. ENCODER TABLE 0x04503130 XREFS & 0x0427AB88 DISASM ===")
    for off in range(0, len(PROG) - 4, 4):
        v = struct.unpack_from("<I", PROG, off)[0]
        if 0x04503120 <= v <= 0x04503140:
            print(f"  lit @{BASE + off:#010x} -> {v:#010x}")
    print("  0x0427AB88 (mode -> encoder_entry):")
    dis(0x0427AB88, 0x60)

    print("\n=== 6. CHECK 0x0424C246..0x0424C270 (RATE CONTROL CALLER) ===")
    dis(0x0424C246, 0x30)


if __name__ == "__main__":
    main()
