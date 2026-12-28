#!/usr/bin/env python3
"""Static RE to pin down exact G95 V1.2 addresses for v8.0:
  1. Night Red Screen: ACT_OUT (LCD=0 / EVF=1) via callers of 0x0437BEC0.
  2. Shutter Count: SHTCNT reader function in 05_postboot1.bin (around 0x63819).
  3. Recording Active Flag: p_recording() via 06_postboot2.bin ARM32 around REC_LIMIT_SITE (0x84C35A8C) & 03_program.bin.
  4. AE Min Shutter focal-length offset instruction (C_OFS76) around 0x041FF3D0 / 0x04217700 / 0x04224900.
"""
from __future__ import annotations

import os
import struct
import sys

from capstone import CS_ARCH_ARM, CS_MODE_ARM, CS_MODE_THUMB, Cs

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE_DIR, "g95-tools"))
import g95_addr as A                                              # noqa: E402

PROG = open(os.path.join(BASE_DIR, "firmware/decoded/03_program.bin"), "rb").read()
PB1 = open(os.path.join(BASE_DIR, "firmware/decoded/05_postboot1.bin"), "rb").read()
PB2 = open(os.path.join(BASE_DIR, "firmware/decoded/06_postboot2.bin"), "rb").read()
BASE = A.PROGRAM_LINK_BASE
MD_T = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
MD_A = Cs(CS_ARCH_ARM, CS_MODE_ARM)


def dis_t(buf: bytes, base: int, va: int, n: int = 96) -> None:
    off = va - base
    for ins in MD_T.disasm(buf[off:off + n], va):
        print(f"  {ins.address:#010x}: {ins.bytes.hex():<10} {ins.mnemonic} {ins.op_str}")


def dis_a(buf: bytes, base: int, va: int, n: int = 96) -> None:
    off = va - base
    for ins in MD_A.disasm(buf[off:off + n], va):
        print(f"  {ins.address:#010x}: {ins.bytes.hex():<10} {ins.mnemonic} {ins.op_str}")


def find_thumb_bl_callers(buf: bytes, base: int, target: int) -> list[int]:
    hits = []
    for off in range(0, len(buf) - 4, 2):
        h1, h2 = struct.unpack_from("<HH", buf, off)
        if (h1 & 0xF800) == 0xF000 and (h2 & 0xD000) == 0xD000:
            s = (h1 >> 10) & 1
            j1 = (h2 >> 13) & 1
            j2 = (h2 >> 11) & 1
            i1 = ~(j1 ^ s) & 1
            i2 = ~(j2 ^ s) & 1
            imm = (s << 24) | (i1 << 23) | (i2 << 22) | ((h1 & 0x3FF) << 12) | ((h2 & 0x7FF) << 1)
            if s:
                imm -= 1 << 25
            pc = base + off + 4
            if (pc + imm) == target:
                hits.append(base + off)
    return hits


def main() -> None:
    print("=== 1. NIGHT RED SCREEN: CALLERS OF 0x0437BEBC (MTX SWITCH) ===")
    dis_t(PROG, BASE, 0x0437BEA8, 0x24)
    for tgt in (0x0437BEB4, 0x0437BEF0):
        c = find_thumb_bl_callers(PROG, BASE, tgt)
        if c:
            print(f"  callers of {tgt:#010x}: {[hex(x) for x in c[:10]]}")

    print("\n=== 2. SHUTTER COUNT IN 05_postboot1.bin (SHTCNT @ off 0x63819) ===")
    # Check postboot1 load/common base from g95_addr
    print(f"  postboot_common_to_runtime(0x047C0000) = {A.postboot_common_to_runtime(0x047C0000):#010x}")
    # Note 05_postboot1.bin size and where 0x63819 maps
    print(f"  len(PB1) = {len(PB1):#x}")
    # Scan PB1 for pointers ending in 0x3801 / 0x3819 / 0x382d / 0x37ec
    for off in range(0, len(PB1) - 4, 4):
        v = struct.unpack_from("<I", PB1, off)[0]
        if (v & 0xFFFF) in (0x37EC, 0x3801, 0x3819, 0x382D) and 0x04000000 <= v <= 0x85000000:
            print(f"  PB1 lit @+{off:#x} -> {v:#010x}")

    print("\n=== 3. RECORDING ACTIVE FLAG (06_postboot2.bin ARM32 around REC_LIMIT 0x235A8C) ===")
    pb2_rt = 0x84A00000
    dis_a(PB2, pb2_rt, 0x84C35A20, 0x90)

    print("\n=== 4. AE FOCAL-LENGTH OFFSET (around 0x04217700..0x04217760) ===")
    dis_t(PROG, BASE, 0x042176E0, 0x70)


if __name__ == "__main__":
    main()
