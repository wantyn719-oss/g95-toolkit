#!/usr/bin/env python3
"""Offline RE for G95 NOVA v8.1:
  1. Shutter Count (SHTCNT) in 05_postboot1.bin (exact base & reader fn).
  2. Recording Active Flag (p_recording) in 03_program.bin (via movie encoder / Audio / Rec state).
  3. Hidden Quality & Open Gate 4:3 chain: find who calls 0x0427AB88 (engine_mode -> encoder_entry)
     and find the key -> engine_mode table (modes 32..49 -> C4K / 3:2 / 4:3 Open Gate / FHD 200M)!
"""
from __future__ import annotations

import os
import re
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


def dis_t(buf: bytes, base: int, va: int, n: int = 80) -> None:
    off = va - base
    for ins in MD_T.disasm(buf[off:off + n], va):
        print(f"  {ins.address:#010x}: {ins.bytes.hex():<10} {ins.mnemonic} {ins.op_str}")


def find_thumb_bl_callers(buf: bytes, base: int, target: int) -> list[int]:
    hits = []
    for off in range(0, len(buf) - 4, 2):
        h1, h2 = struct.unpack_from("<HH", buf, off)
        if (h1 & 0xF800) == 0xF000 and (h2 & 0xD000) == 0xD000:
            s = (h1 >> 10) & 1
            j1, j2 = (h2 >> 13) & 1, (h2 >> 11) & 1
            i1, i2 = ~(j1 ^ s) & 1, ~(j2 ^ s) & 1
            imm = (s << 24) | (i1 << 23) | (i2 << 22) | ((h1 & 0x3FF) << 12) | ((h2 & 0x7FF) << 1)
            if s:
                imm -= 1 << 25
            if (base + off + 4 + imm) == target:
                hits.append(base + off)
    return hits


def main() -> None:
    print("=== 1. CALLERS OF 0x0427AB88 (engine_mode -> encoder_entry) ===")
    callers = find_thumb_bl_callers(PROG, BASE, 0x0427AB88)
    print(f"  callers ({len(callers)}): {[hex(x) for x in callers[:15]]}")

    print("\n=== 2. ALL 122 ENGINE MODES IN 0x0427AB88 FOR 4K / OPEN GATE / FHD 200M ===")
    c_enc = A.program_link_to_runtime(0x04503130) - 0x80000000
    interesting = []
    for mode in range(0xCE):
        off_val = struct.unpack_from("<I", PROG, (0x0427AC10 - BASE) + mode * 4)[0]
        tgt = 0x0427AC10 + off_val
        if tgt == 0x0427B1D2:
            continue
        h = struct.unpack_from("<H", PROG, tgt - BASE)[0]
        if (h & 0xF800) == 0x4800:
            lit_addr = ((tgt + 4) & ~3) + (h & 0xFF) * 4
            val = struct.unpack_from("<I", PROG, lit_addr - BASE)[0]
            if c_enc <= val < c_enc + 0x2000:
                idx = (val - c_enc) // 0x74
                ea = 0x04503130 + idx * 0x74
                w, hh = struct.unpack_from("<II", PROG, ea - BASE + 0x1C)
                br = struct.unpack_from("<I", PROG, ea - BASE + 0x14)[0]
                if w >= 3328 or br >= 100_000_000:
                    interesting.append((mode, idx, w, hh, br // 1_000_000))
    for m, idx, w, hh, br in interesting[:35]:
        print(f"  mode={m:3d} ({m:#04x}) -> idx={idx:2d} ({w}x{hh} @ {br}M)")

    print("\n=== 3. SEARCH PB2 FOR key->engine_mode TABLE (e.g. 38,39,42 or 32,33,34) ===")
    # In GX80 opengate.c: postboot2 0x1037c44 had consecutive u32 engine_mode pairs like (41, 41) for key 0x94!
    # Look for u32 pairs (m, m) where m is one of our 3328x2496 modes!
    m_og = {m for m, _, w, hh, _ in interesting if w == 3328 and hh == 2496}
    print(f"  3328x2496 engine modes: {sorted(m_og)}")
    for m in sorted(m_og):
        pat = struct.pack("<II", m, m)
        hits = [m_.start() for m_ in re.finditer(re.escape(pat), PB2)]
        if hits:
            print(f"  PB2 pair ({m},{m}) hits ({len(hits)}): {[hex(x) for x in hits[:8]]}")

    print("\n=== 4. FIND SHTCNT FUNCTION IN 05_postboot1.bin (search Thumb/ARM PC-rel ADR/LDR to 0x63819) ===")
    # Check what 05_postboot1.bin header/strings look like around 0x637E0 and search for 'CAMERA INFO'
    for m in re.finditer(b"CAMERA INFO", PB1):
        print(f"  PB1 'CAMERA INFO' @ {m.start():#x}: {PB1[m.start():m.start()+40]!r}")
    # Also search for 0x05xx / 0x06xx pointers or Thumb ADR to 0x63801 / 0x63819 in PB1
    # Check if PB1 has code right before 0x637E0 in Thumb mode!
    print("  PB1 Thumb disasm @ 0x63680..0x63700:")
    dis_t(PB1, 0, 0x63680, 0x60)

    print("\n=== 5. FIND p_recording() IN 03_program.bin (check 0x04261BA0 & 0x043340E1 'current_movie') ===")
    # Look at 0x043340e1: 'lcdevf_venus_LCDIF(s_before_movie:%d->current_movie:%d)'!
    # The function at 0x04334084..0x043340e0 reads current_movie!
    dis_t(PROG, BASE, 0x04334084, 0x60)


if __name__ == "__main__":
    main()
