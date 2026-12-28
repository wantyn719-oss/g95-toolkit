#!/usr/bin/env python3
"""Offline RE for G95 Open Gate 4:3, Hidden Qualities (C4K / FHD 200M), and Rec Active Flag (p_recording)."""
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
    print("=== 1. SEARCH qid -> key SWITCH (movs r0, #0x79 near movs r0, #0x94) ===")
    # movs r0, #0x79 = 0x2079 (bytes 79 20); movs r0, #0x94 = 0x2094 (bytes 94 20)
    h79 = [BASE + m.start() for m in re.finditer(b"\x79\x20", PROG)]
    h94 = [BASE + m.start() for m in re.finditer(b"\x94\x20", PROG)]
    for a in h79:
        near = [b for b in h94 if abs(b - a) < 0x300]
        if near:
            print(f"  MATCH! 0x2079 @ {a:#010x} near 0x2094 @ {[hex(x) for x in near]}")
            dis(a - 16, 48)

    print("\n=== 2. SEARCH PRO-AUDIO RANGE CHECK (subs r?, #0x89 or cmp r0, #0x11) ===")
    # In GX80: subs r0, #0x89 (89 38) followed within 8 bytes by cmp r0, #0x11 (11 28) or #0x12..#0x16
    for m in re.finditer(b"\x89\x38", PROG):
        a = BASE + m.start()
        chunk = PROG[m.start():m.start() + 12]
        if any(chunk[i + 1] == 0x28 and 0x0C <= chunk[i] <= 0x20 for i in range(0, 10, 2)):
            print(f"  PRO-AUDIO MATCH @ {a:#010x}:")
            dis(a - 8, 32)

    print("\n=== 3. CHECK 0x0424C580..0x0424C5F0 (3rd caller of 0x0427AB88) ===")
    dis(0x0424C580, 0x70)

    print("\n=== 4. CHECK 0x04334084..0x043340A8 & CALLERS OF s_before_movie ===")
    # Find literal 0x05EC4EB8 (read by 0x04334084)
    lit = struct.unpack_from("<I", PROG, 0x3340A8)[0]
    print(f"  0x04334084 reads literal @0x043340A8 = {lit:#010x}")
    # Also find movie recording start/stop function via 'AVIO_AUDIO_Rec_S' or 'REC_START'
    for s in (b"REC_START", b"REC_STOP"):
        for m in re.finditer(re.escape(s), PROG):
            a = BASE + m.start()
            txt = PROG[m.start():m.start() + 44].split(b"\x00")[0]
            print(f"  str {a:#010x}: {txt!r}")


if __name__ == "__main__":
    main()
