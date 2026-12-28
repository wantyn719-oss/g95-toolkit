#!/usr/bin/env python3
"""Round 5 Static RE: p_recording (around REC_LIMIT_SITE), AE C_OFS76/C_MOVHI/C_ECAPP, and Shutter Count."""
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


def dis_buf(buf: bytes, base: int, va: int, n: int = 96) -> None:
    off = va - base
    for ins in MD.disasm(buf[off:off + n], va):
        print(f"  {ins.address:#010x}: {ins.bytes.hex():<10} {ins.mnemonic} {ins.op_str}")


def main() -> None:
    print("=== 1. AE FUNCTION AROUND 0x04224940..0x042249C0 (uses 0x04394870) ===")
    dis_buf(PROG, BASE, 0x04224900, 0xB8)

    print("\n=== 2. AE FUNCTION AROUND 0x041FF3E0..0x041FF440 (uses 0x04394870) ===")
    dis_buf(PROG, BASE, 0x041FF3D0, 0x64)

    print("\n=== 3. MOVIE AUTO-ISO CEILING (movw r?, #0x500 in 03_program.bin) ===")
    # movw Rd, #0x500: imm16=0x0500 -> i=0, imm4=0, imm3=5, imm8=0 -> h1=0xf240, h2=0x5?00
    hits = []
    for off in range(0, len(PROG) - 4, 2):
        h1, h2 = struct.unpack_from("<HH", PROG, off)
        if h1 == 0xF240 and (h2 & 0x70FF) == 0x5000:
            rd = (h2 >> 8) & 0xF
            hits.append((BASE + off, rd))
    print(f"  movw r?, #0x500 ({len(hits)}): {[(hex(a), f'r{r}') for a, r in hits[:20]]}")

    print("\n=== 4. 06_postboot2.bin AROUND REC_LIMIT_SITE (file off 0x00235A8C) ===")
    # REC_LIMIT_SITE runtime = 0x84C35A8C -> postboot2 runtime base 0x84A00000 -> off 0x235A8C
    pb2_rt = 0x84A00000
    dis_buf(PB2, pb2_rt, 0x84C35A40, 0x80)

    print("\n=== 5. SEARCH ALL DECODED FIRMWARE FILES FOR SHTCNT / PWRCNT ===")
    dec_dir = os.path.join(BASE_DIR, "firmware/decoded")
    for fn in sorted(os.listdir(dec_dir)):
        fp = os.path.join(dec_dir, fn)
        if not os.path.isfile(fp) or os.path.getsize(fp) > 40_000_000:
            continue
        data = open(fp, "rb").read()
        for tok in (b"SHTCNT", b"PWRCNT", b"STBCNT"):
            idx = data.find(tok)
            if idx >= 0:
                print(f"  FOUND {tok!r} in {fn} @ off {idx:#x}")


if __name__ == "__main__":
    main()
