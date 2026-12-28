#!/usr/bin/env python3
"""G95 GND — offline end-to-end check of the planned insertion path.

Simulates exactly what the plugin will do inside postboot2's still-encode path:

    STC_BuffInfo (forged)          { +0x04 = Size, +0x08 = Buf, +0x20 = flag }
        │
        ├── glue stub: bright = *(bi_bright+8), dark = *(bi_dark+8)
        └── Thumb-2 blend (built by g95_gnd_blend_thumb_build.py)
                └── writes the gradient result back into the bright plane

The glue stub is assembled together with the blend so the `bl` target is a
real label inside the same image (no relocation assumptions).

Success criteria
  1. the glue reads the pointers from BuffInfo+8 (not from anywhere else),
  2. the blend runs unmodified and writes back in place,
  3. the output is byte-identical to the integer reference model.

Usage:  python g95-tools/g95_gnd_pipeline_sim.py
"""
from __future__ import annotations

import os
import struct
import sys

from keystone import Ks, KS_ARCH_ARM, KS_MODE_THUMB
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_PROT_ALL
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R3, UC_ARM_REG_SP, UC_ARM_REG_LR)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "g95-tools"))
import g95_gnd_blend_thumb_build as B  # noqa: E402

BASE = 0x847E0000
SENTINEL = 0x0F000000
STACK = 0x0E001000
BRIGHT = 0x10000000
DARK = 0x10080000
BI_BRIGHT = 0x10100000     # forged STC_BuffInfo for the bright frame
BI_DARK = 0x10100100       # forged STC_BuffInfo for the dark frame

GLUE = [
    "gnd_apply:",
    "push {r4-r7, lr}",          # 20 bytes; caller args now at sp+20/+24
    "mov r4, r2",                # width
    "mov r5, r3",                # height
    "ldr r6, [r0, #8]",          # bright Buf from BuffInfo+8
    "ldr r7, [r1, #8]",          # dark   Buf from BuffInfo+8
    "ldr r2, [sp, #20]",         # lo
    "ldr r3, [sp, #24]",         # step_q16
    "sub sp, sp, #8",
    "str r2, [sp, #0]",          # blend arg [sp+0]   = lo
    "str r3, [sp, #4]",          # blend arg [sp+4]   = step
    "mov r0, r6",
    "mov r1, r7",
    "mov r2, r4",
    "mov r3, r5",
    "bl gnd_blend",
    "add sp, sp, #8",
    "pop {r4-r7, pc}",
]


def build() -> tuple[bytes, int]:
    """Assemble blend + glue into one blob; return (blob, blend_entry_offset)."""
    # glue first so the entry point (BASE) is gnd_apply; the blend follows
    src = "\n".join(GLUE) + "\ngnd_blend:\n" + "\n".join(B.ASM)
    ks = Ks(KS_ARCH_ARM, KS_MODE_THUMB)
    enc, cnt = ks.asm(src)
    if enc is None:
        raise RuntimeError("keystone failed")
    blob = bytes(enc)
    print("assembled %d instructions, %d bytes (blend + glue)" % (cnt, len(blob)))
    return blob, 0


def run(blob: bytes, bright: bytes, dark: bytes, width: int, height: int,
        lo: int, step: int):
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(BASE, 0x1000)
    uc.mem_write(BASE, blob)
    size = ((width * height) + 0xFFF) & ~0xFFF
    for addr in (BRIGHT, DARK):
        uc.mem_map(addr, max(size, 0x1000))
    uc.mem_map(BI_BRIGHT, 0x2000)      # both forged BuffInfos live here
    uc.mem_map(STACK - 0x1000, 0x2000)
    uc.mem_map(SENTINEL, 0x1000)
    uc.mem_write(BRIGHT, bright)
    uc.mem_write(DARK, dark)
    # forged STC_BuffInfo: +4 Size, +8 Buf, +0x20 flag
    uc.mem_write(BI_BRIGHT, struct.pack("<IIII", 0, len(bright), BRIGHT, 0)
                 + b"\x00" * 0x10 + b"\x00" * 4)
    uc.mem_write(BI_DARK, struct.pack("<IIII", 0, len(dark), DARK, 0)
                 + b"\x00" * 0x10 + b"\x00" * 4)
    sp = STACK
    uc.mem_write(sp, struct.pack("<ii", lo, step))
    uc.reg_write(UC_ARM_REG_R0, BI_BRIGHT)
    uc.reg_write(UC_ARM_REG_R1, BI_DARK)
    uc.reg_write(UC_ARM_REG_R2, width)
    uc.reg_write(UC_ARM_REG_R3, height)
    uc.reg_write(UC_ARM_REG_SP, sp)
    uc.reg_write(UC_ARM_REG_LR, SENTINEL | 1)
    uc.emu_start(BASE | 1, SENTINEL, count=100_000_000)
    return bytes(uc.mem_read(BRIGHT, width * height))


def main() -> int:
    blob, _ = build()
    ok = True
    cases = [(16, 12, 6, 3), (32, 24, 12, 6), (64, 48, 24, 12),
             (8, 8, 0, 2), (8, 8, 8, 2)]
    for width, height, boundary, half in cases:
        lo, step = B.band_params(boundary, half)
        bright = bytes(((x * 7 + y * 13) & 0xFF) for y in range(height)
                       for x in range(width))
        dark = bytes(((x * 3 + y * 5) & 0xFF) for y in range(height)
                     for x in range(width))
        got = run(blob, bright, dark, width, height, lo, step)
        want = B.reference(bright, dark, width, height, lo, step)
        diff = sum(1 for a, b in zip(got, want) if a != b)
        print("%s w=%d h=%d b=%d half=%d  diff=%d" %
              ("PASS" if diff == 0 else "FAIL", width, height, boundary, half, diff))
        if diff:
            ok = False
            for i, (a, b) in enumerate(zip(got, want)):
                if a != b:
                    print("   first diff at %d: got %d want %d" % (i, a, b))
                    break
    print("\nPIPELINE SIM %s  (BuffInfo+8 -> blend -> write-back)" %
          ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
