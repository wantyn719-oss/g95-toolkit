#!/usr/bin/env python3
"""G95 GND — Thumb-2 row-gradient blend: build + offline Unicorn self-test.

Builds a position-independent Thumb-2 routine implementing

    for each row y:
        m  = clamp((y - lo) * step_q16, 0, 0x10000)   # 1.0 -> bright frame
        out[y][x] = (bright[y][x]*m + dark[y][x]*(0x10000-m)) >> 16

    (bytes are blended IN PLACE into the bright plane)

API (AAPCS, 4 register args + 2 stack args):
    r0 = bright plane address (8-bit, tightly packed, blended in place)
    r1 = dark   plane address
    r2 = width  (bytes per row)
    r3 = height (rows)
    [sp+0] = lo        (first row of the transition band, signed)
    [sp+4] = step_q16  (65536 / band_height, computed by the caller)

Design notes
  * No UDIV/MUL-divide inside the loops (Cortex-A9 safe, deterministic timing).
  * No literal pools, no external calls, no NEON/VFP: safe to run from any
    plugin slot and easy to relocate.
  * `step_q16` is computed once by the caller (the plugin menu code, which may
    use UDIV) from the GND settings: band = 2*half; step = 65536 / band.

Usage:  python g95-tools/g95_gnd_blend_thumb_build.py
"""
from __future__ import annotations

import os
import struct
import sys

from keystone import Ks, KS_ARCH_ARM, KS_MODE_THUMB
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R3, UC_ARM_REG_SP, UC_ARM_REG_LR)

BASE = 0x847E0000          # scratch VA for the sim only
SENTINEL = 0x0F000000
STACK = 0x0E001000
BRIGHT = 0x10000000
DARK = 0x10080000

ASM = [
    "push {r4-r11, lr}",
    "sub sp, sp, #8",
    # keep the args
    "mov r4, r0",                 # bright base
    "mov r5, r1",                 # dark base
    "mov r6, r2",                 # width
    "mov r7, r3",                 # height
    # lo / step from the caller stack (36 push + 8 sub = 44)
    "ldr r9, [sp, #44]",          # lo
    "ldr r10, [sp, #48]",         # step_q16
    "movs r0, #0",
    "mov r8, r0",                 # y = 0
    "row_loop:",
    "cmp r8, r7",
    "bhs done",
    "mov r0, r8",
    "mul r0, r6",                 # y * width
    "add r11, r4, r0",            # bright row
    "add r12, r5, r0",            # dark row
    # m = clamp((y - lo) * step, 0, 0x10000)
    "cmp r8, r9",
    "bgt y_above",   # SIGNED: lo may be negative (band above the frame)
    "movs r0, #0",
    "b m_ready",
    "y_above:",
    "sub r0, r8, r9",
    "mul r0, r10",
    "movw r1, #0x0000",
    "movt r1, #0x0001",
    "cmp r0, r1",
    "bls m_ready",
    "mov r0, r1",
    "m_ready:",
    "str r0, [sp, #0]",           # m
    "movw r1, #0x0000",
    "movt r1, #0x0001",
    "sub r1, r1, r0",
    "str r1, [sp, #4]",           # 0x10000 - m
    "movs r0, #0",                # x = 0
    "px_loop:",
    "cmp r0, r6",
    "bhs next_row",
    "ldrb r1, [r11, r0]",
    "ldrb r2, [r12, r0]",
    "ldr r3, [sp, #0]",
    "mul r1, r1, r3",
    "ldr r3, [sp, #4]",
    "mul r2, r2, r3",
    "add r1, r1, r2",
    "lsrs r1, r1, #16",
    "strb r1, [r11, r0]",
    "adds r0, r0, #1",
    "b px_loop",
    "next_row:",
    "adds r8, r8, #1",
    "b row_loop",
    "done:",
    "add sp, sp, #8",
    "pop {r4-r11, pc}",
]


def build() -> bytes:
    ks = Ks(KS_ARCH_ARM, KS_MODE_THUMB)
    enc, cnt = ks.asm("\n".join(ASM))
    if enc is None:
        raise RuntimeError("keystone failed")
    print("assembled %d instructions, %d bytes" % (cnt, len(enc)))
    return bytes(enc)


def run(code: bytes, bright: bytes, dark: bytes, width: int, height: int,
        lo: int, step_q16: int):
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(BASE, 0x1000)
    uc.mem_write(BASE, code)
    size = ((width * height) + 0xFFF) & ~0xFFF
    uc.mem_map(BRIGHT, size)
    uc.mem_map(DARK, size)
    uc.mem_map(STACK - 0x1000, 0x2000)
    uc.mem_map(SENTINEL, 0x1000)
    uc.mem_write(BRIGHT, bright)
    uc.mem_write(DARK, dark)
    uc.mem_write(STACK, struct.pack("<ii", lo, step_q16))
    uc.reg_write(UC_ARM_REG_R0, BRIGHT)
    uc.reg_write(UC_ARM_REG_R1, DARK)
    uc.reg_write(UC_ARM_REG_R2, width)
    uc.reg_write(UC_ARM_REG_R3, height)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_LR, SENTINEL | 1)
    uc.emu_start(BASE | 1, SENTINEL, count=80_000_000)
    return bytes(uc.mem_read(BRIGHT, width * height))


def reference(bright: bytes, dark: bytes, width: int, height: int,
              lo: int, step_q16: int) -> bytes:
    """Bit-exact model of the asm (integer maths, same clamping)."""
    out = bytearray(width * height)
    for y in range(height):
        if y <= lo:
            m = 0
        else:
            m = (y - lo) * step_q16
            if m > 0x10000:
                m = 0x10000
        inv = 0x10000 - m
        base = y * width
        for x in range(width):
            i = base + x
            v = (bright[i] * m + dark[i] * inv) >> 16
            out[i] = v & 0xFF
    return bytes(out)


def band_params(boundary: int, half: int):
    lo = boundary - half
    band = 2 * half
    if band < 1:
        band = 1
    return lo, 0x10000 // band


def selftest() -> int:
    code = build()
    ok = True
    cases = [
        (16, 12, 6, 3),
        (32, 24, 12, 6),
        (8, 8, 0, 2),
        (8, 8, -2, 2),
        (8, 8, 8, 2),
        (8, 8, 4, 0),
        (64, 48, 24, 12),
    ]
    for width, height, boundary, half in cases:
        lo, step = band_params(boundary, half)
        bright = bytes(((x * 7 + y * 13) & 0xFF) for y in range(height)
                       for x in range(width))
        dark = bytes(((x * 3 + y * 5) & 0xFF) for y in range(height)
                     for x in range(width))
        got = run(code, bright, dark, width, height, lo, step)
        want = reference(bright, dark, width, height, lo, step)
        diff = sum(1 for a, b in zip(got, want) if a != b)
        tag = "PASS" if diff == 0 else "FAIL"
        print("%s w=%d h=%d b=%d half=%d  diff=%d" %
              (tag, width, height, boundary, half, diff))
        if diff:
            ok = False
            for i, (a, b) in enumerate(zip(got, want)):
                if a != b:
                    print("   first diff at %d: got %d want %d (row %d)"
                          % (i, a, b, i // width))
                    break
    print("\nTHUMB BLEND SELFTEST %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


def main() -> int:
    return selftest()


if __name__ == "__main__":
    sys.exit(main())
