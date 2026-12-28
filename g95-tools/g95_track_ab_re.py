#!/usr/bin/env python3
"""Read-only static RE scanner for G95 Track A (Open Gate / 4K Crop / 10-bit) & Track B (Night / AE / Rec Tally / Shutter)."""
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


def dis(va: int, n: int = 96) -> None:
    off = va - BASE
    for ins in MD.disasm(PROG[off:off + n], va):
        print(f"  {ins.address:#010x}: {ins.bytes.hex():<10} {ins.mnemonic} {ins.op_str}")


def main() -> None:
    print("=== 1. NIGHT RED SCREEN COMMIT FN (0x0437BF10..0x0437BF78) ===")
    dis(0x0437BF10, 0x5C)
    for a in range(0x0437BF64, 0x0437BF84, 4):
        v = struct.unpack_from("<I", PROG, a - BASE)[0]
        print(f"  lit {a:#010x}: {v:#010x}")

    print("\n=== 2. ENCODER TABLE ENTRIES (0x04503130, stride 0x74) ===")
    for idx in range(40):
        ea = 0x04503130 + idx * 0x74
        if ea + 0x74 > BASE + len(PROG):
            break
        words = struct.unpack_from("<29I", PROG, ea - BASE)
        w, h = words[7], words[8]
        if 320 <= w <= 6000 and 240 <= h <= 4500:
            print(f"  idx={idx:2d} @ {ea:#x}: {w:4d}x{h:4d}  fps={words[9]}/{words[10]}  "
                  f"br={words[11]/1e6:5.1f}M max={words[12]/1e6:5.1f}M  "
                  f"w0={words[0]} w1={words[1]} w4={words[4]} w5={words[5]} w19={words[19]}")

    print("\n=== 3. XREFS TO AE TABLE 0x04514868 ===")
    for off in range(0, len(PROG) - 4, 4):
        v = struct.unpack_from("<I", PROG, off)[0]
        if 0x04514850 <= v <= 0x04514880:
            print(f"  lit @{BASE + off:#010x} -> {v:#010x}")

    print("\n=== 4. XREFS TO IMX269 READOUT TABLE 0x04848E96 ===")
    for off in range(0, len(PROG) - 4, 4):
        v = struct.unpack_from("<I", PROG, off)[0]
        if 0x04848E80 <= v <= 0x04848EB0:
            print(f"  lit @{BASE + off:#010x} -> {v:#010x}")


if __name__ == "__main__":
    main()
