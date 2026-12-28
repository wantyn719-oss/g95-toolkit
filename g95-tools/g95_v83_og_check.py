#!/usr/bin/env python3
"""Verify G95 qid 0x79 (4K 24p) / 0x7e (4:3 Open Gate 24p) / 0x80 (Cinema 4K 24p) around 0x04370D8A."""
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


def main() -> None:
    print("=== 1. DISASM 0x04370D68..0x04370DC0 (G95 menu_qid -> movie_key switch!) ===")
    for ins in MD.disasm(PROG[0x370d68:0x370dc0], 0x04370d68):
        print(f"  {ins.address:#010x}: {ins.bytes.hex():<10} {ins.mnemonic} {ins.op_str}")

    print("\n=== 2. CHECK MASTER VIDEO QUALITY ENTRIES FOR 0x77..0x80 ===")
    off0 = 0x045EE49C - BASE
    for i in range(0xCF):
        o = off0 + i * 0x3C
        ws = struct.unpack_from("<13I", PROG, o)
        if ws[0] in (0x77, 0x78, 0x79, 0x7a, 0x7b, 0x7c, 0x7d, 0x7e, 0x7f, 0x80, 0x9a, 0x9e, 0x26d):
            tag = PROG[o + 0x34:o + 0x3C].split(b"\x00")[0]
            print(f"  qid={ws[0]:3d} ({ws[0]:#04x}) tag={tag!r:5s} typ={ws[1]} w2={ws[2]} w3={ws[3]} "
                  f"w4={ws[4]} w5={ws[5]} br={ws[6]/1e6:5.1f}M w7={ws[7]} w8={ws[8]} w9={ws[9]} w10={ws[10]} w11={ws[11]}")

    print("\n=== 3. RUNTIME ADDRESS OF 0x04370D8A ===")
    print(f"  0x04370D8A -> runtime {A.program_link_to_runtime(0x04370D8A):#010x}, orig u16 = {struct.unpack_from('<H', PROG, 0x370d8a)[0]:#06x}")


if __name__ == "__main__":
    main()
