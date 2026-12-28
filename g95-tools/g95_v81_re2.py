#!/usr/bin/env python3
"""Pin down exact Shutter Count RAM address in PB1 + Open Gate key->engine_mode table in PB2."""
from __future__ import annotations

import os
import struct
from capstone import CS_ARCH_ARM, CS_MODE_THUMB, Cs

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PB1 = open(os.path.join(BASE_DIR, "firmware/decoded/05_postboot1.bin"), "rb").read()
PB2 = open(os.path.join(BASE_DIR, "firmware/decoded/06_postboot2.bin"), "rb").read()
MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)

print("=== 1. PB1 CAMERA INFO FUNCTION (0x63620..0x63760) ===")
for ins in MD.disasm(PB1[0x63620:0x63760], 0x63620):
    print(f"  {ins.address:#08x}: {ins.mnemonic} {ins.op_str}")

print("\n=== 2. PB1 LITERALS (0x63770..0x637E4) ===")
for o in range(0x63770, 0x637E4, 4):
    v = struct.unpack_from("<I", PB1, o)[0]
    print(f"  +{o:#x}: {v:#010x}")

print("\n=== 3. PB2 AROUND 0x3749C0..0x374A60 (Open Gate 60,60 hits) ===")
for o in range(0x3749C0, 0x374A60, 16):
    ws = struct.unpack_from("<4I", PB2, o)
    print(f"  pb2+{o:#x}: {ws[0]:4d} {ws[1]:4d} {ws[2]:4d} {ws[3]:4d}")
