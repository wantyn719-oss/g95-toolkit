#!/usr/bin/env python3
"""Round 4 Static RE using exact G95 common_addr = link - 0x180000 (g95_addr.py)."""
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


def to_common(link_va: int) -> int:
    return A.program_link_to_runtime(link_va) - 0x80000000


def dis(va: int, n: int = 80) -> None:
    off = va - BASE
    for ins in MD.disasm(PROG[off:off + n], va):
        print(f"  {ins.address:#010x}: {ins.bytes.hex():<10} {ins.mnemonic} {ins.op_str}")


def main() -> None:
    print("=== 1. AE TABLE XREFS (common 0x04394850..0x04394900) ===")
    for off in range(0, len(PROG) - 4, 4):
        v = struct.unpack_from("<I", PROG, off)[0]
        if 0x04394850 <= v <= 0x04394900:
            print(f"  lit @{BASE + off:#010x} -> common {v:#010x}")

    print("\n=== 2. IMX269 READOUT TABLE XREFS (common 0x046C8C00..0x046C9500) ===")
    hits = []
    for off in range(0, len(PROG) - 4, 4):
        v = struct.unpack_from("<I", PROG, off)[0]
        if 0x046C8C00 <= v <= 0x046C9500:
            hits.append((BASE + off, v))
    print(f"  found {len(hits)}: {[(hex(a), hex(v)) for a, v in hits[:20]]}")

    print("\n=== 3. ENCODER TABLE 0x04503130 -> common 0x04383130 XREFS ===")
    c_enc = to_common(0x04503130)
    print(f"  0x04503130 common = {c_enc:#010x}")
    ehits = []
    for off in range(0, len(PROG) - 4, 4):
        v = struct.unpack_from("<I", PROG, off)[0]
        if c_enc <= v <= c_enc + 0x1200:
            ehits.append((BASE + off, v, (v - c_enc) // 0x74))
    print(f"  found {len(ehits)} refs to encoder entries (first 25):")
    for a, v, idx in ehits[:25]:
        print(f"    lit @{a:#010x} -> {v:#010x} (idx={idx})")

    print("\n=== 4. CHECK 0x0427AB88 SWITCH TABLE (engine_mode -> encoder_entry) ===")
    # 0x0427ac08: add r3, pc; ldr r3, [r3, #4]; add pc, r3
    # PC at 0x0427ac08 is 0x0427ac0c; [r3+4] reads table at 0x0427ac10 + mode*4
    # target = 0x0427ac10 + offset
    targets = {}
    for mode in range(0xCE):
        off_val = struct.unpack_from("<I", PROG, (0x0427AC10 - BASE) + mode * 4)[0]
        tgt = 0x0427AC10 + off_val
        if tgt != 0x0427B1D2:  # default return 0
            targets[mode] = tgt
    print(f"  Active engine modes ({len(targets)}): sample first 25:")
    for m, t in list(targets.items())[:25]:
        # read ldr r0, [pc, #imm] at tgt
        h = struct.unpack_from("<H", PROG, t - BASE)[0]
        if (h & 0xF800) == 0x4800:
            imm = (h & 0xFF) * 4
            lit_addr = ((t + 4) & ~3) + imm
            val = struct.unpack_from("<I", PROG, lit_addr - BASE)[0]
            idx = (val - c_enc) // 0x74 if c_enc <= val < c_enc + 0x2000 else -1
            if idx >= 0:
                ea = 0x04503130 + idx * 0x74
                w, hh = struct.unpack_from("<II", PROG, ea - BASE + 0x1C)
                br = struct.unpack_from("<I", PROG, ea - BASE + 0x14)[0]
                print(f"    mode={m:3d} ({m:#x}) -> idx={idx:2d} ({w}x{hh}, {br/1e6:.0f}M)")

    print("\n=== 5. MOVIE REC STATE / p_recording CANDIDATES ===")
    # Search for callers of 0x0424c246 or refs to 0x05ef2f2c (movie ctx)
    pat = struct.pack("<I", 0x05EF2F2C)
    rh = [BASE + m.start() for m in re.finditer(re.escape(pat), PROG)]
    print(f"  refs to 0x05ef2f2c ({len(rh)}): {[hex(x) for x in rh[:15]]}")
    # Also check function at 0x04261BF0..0x04261C10 (right before 'recording()' string)
    dis(0x04261BC0, 0x50)


if __name__ == "__main__":
    main()
