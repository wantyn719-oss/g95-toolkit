#!/usr/bin/env python3
"""Pin down ACT_OUT (0x0425576c), SHTCNT reader (05_postboot1.bin), p_recording() in 03_program.bin, and AE C_OFS76."""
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
PB1 = open(os.path.join(BASE_DIR, "firmware/decoded/05_postboot1.bin"), "rb").read()
BASE = A.PROGRAM_LINK_BASE
MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)


def dis(buf: bytes, base: int, va: int, n: int = 80) -> None:
    off = va - base
    for ins in MD.disasm(buf[off:off + n], va):
        print(f"  {ins.address:#010x}: {ins.bytes.hex():<10} {ins.mnemonic} {ins.op_str}")


def main() -> None:
    print("=== 1. CALLER OF 0x0437BEB4 (0x04255730..0x04255790) -> ACT_OUT ===")
    dis(PROG, BASE, 0x04255730, 0x60)

    print("\n=== 2. FIND ACTIVE-OUTPUT GETTER (like GX80 0x2b6c9c) ===")
    # Search for callers of 0x04255730 or string 'lcdevf'
    for m in re.finditer(b"lcdevf", PROG, re.I):
        a = BASE + m.start()
        s = PROG[m.start():m.start() + 48].split(b"\x00")[0]
        print(f"  {a:#010x}: {s!r}")

    print("\n=== 3. FIND p_recording() IN 03_program.bin ===")
    # Search for functions that print/reference 'is_rec' or 'RecState' or 'MovieRec' or 'recording'
    for m in re.finditer(b"rec_stat|is_rec|movie_rec|rec_mode|RecStat", PROG, re.I):
        a = BASE + m.start()
        s = PROG[m.start():m.start() + 48].split(b"\x00")[0]
        print(f"  {a:#010x}: {s!r}")
    # Also check 0x0424C246 callers -> movie encoder start!
    # Check what 0x04216F00..0x04217760 uses for focal length offset in AE
    print("\n=== 4. AE FOCAL LENGTH OFFSET (search ldrh/ldrsh [r?, #0x76] near 0x041FE000..0x04228000) ===")
    for off in range(0x041F0000 - BASE, 0x04228000 - BASE, 2):
        h1, h2 = struct.unpack_from("<HH", PROG, off)
        # ldrh.w Rt, [Rn, #0x76]: 0xF8B0..0xF8BF, imm12=0x076
        if (h1 & 0xFFF0) in (0xF8B0, 0xF9B0) and (h2 & 0x0FFF) == 0x0076:
            print(f"  hit @{BASE + off:#010x}: {h1:04x} {h2:04x}")
            dis(PROG, BASE, BASE + off - 8, 24)

    print("\n=== 5. PB1 SHTCNT BASE DETECTION ===")
    # Check code right BEFORE 0x637E0 in PB1 (the function that formats PWRCNT/SHTCNT/STBCNT is usually right above its strings!)
    dis(PB1, 0, 0x63600, 0x100)


if __name__ == "__main__":
    main()
