#!/usr/bin/env python3
"""Offline RE for G95 v8.3:
  1. Master Video Quality Module (03_program.bin @ 0x0427E600..0x0427EA20) -> maps quality ID -> type/bitrate/res!
  2. Who writes [0x08030704 + 0x48] (0x0803074C) in 06_postboot2.bin -> Movie Quality Setter!
  3. M-mode / Metering Exposure Compensation (Bv bias): locate exact Bv subtraction in G95 AE (0x041F0000..0x04228000).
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
PB2 = open(os.path.join(BASE_DIR, "firmware/decoded/06_postboot2.bin"), "rb").read()
BASE = A.PROGRAM_LINK_BASE
MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)


def dis(buf: bytes, base: int, va: int, n: int = 80) -> None:
    off = va - base
    for ins in MD.disasm(buf[off:off + n], va):
        print(f"  {ins.address:#010x}: {ins.bytes.hex():<10} {ins.mnemonic} {ins.op_str}")


def main() -> None:
    print("=== 1. 03_program.bin 0x0427E670..0x0427E720 (Video Quality Type & Bitrate getters!) ===")
    dis(PROG, BASE, 0x0427E670, 0xA0)

    print("\n=== 2. REFS TO 0x08030704 IN 06_postboot2.bin ===")
    pat = struct.pack("<I", 0x08030704)
    hits = [0x04C30000 + m.start() for m in re.finditer(re.escape(pat), PB2)]
    print(f"  0x08030704 in PB2 ({len(hits)}): {[hex(x) for x in hits[:20]]}")

    print("\n=== 3. SEARCH G95 AE FOR METERING-CODE (0=spot,1=center,2=multi) + Bv BIAS ===")
    # In GX80 g9_ae.c: C_ECAPP(u8 *out, i16 *bv, u32 ec, u32 cfg) reads [r1] as ldrsh, adjusts by ec!
    # Look for functions in 0x041F0000..0x04228000 with ldrsh r?, [r1] near entry!
    # ldrsh.w Rt, [r1] = 0xF9B1 ?000
    ec_hits = []
    for off in range(0x1F0000, 0x228000, 2):
        h1, h2 = struct.unpack_from("<HH", PROG, off)
        if h1 == 0xF9B1 and (h2 & 0x0FFF) == 0x0000:
            # check if push {..., lr} is within 16 bytes before
            pre = PROG[off - 16:off]
            if b"\xb5" in pre:
                ec_hits.append(BASE + off)
    print(f"  ldrsh.w Rt, [r1] near push in AE ({len(ec_hits)}): {[hex(x) for x in ec_hits[:12]]}")
    for va in ec_hits[:4]:
        print(f"  --- around {va:#010x} ---")
        dis(PROG, BASE, va - 12, 44)


if __name__ == "__main__":
    main()
