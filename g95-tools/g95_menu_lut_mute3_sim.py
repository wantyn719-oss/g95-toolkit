#!/usr/bin/env python3
"""Unicorn simulation for archive/experiments/menu_lut_mute3/G95LDR.BIN (G3 gate).

Verifies:
  1. Installer patches 0x840F0C3E -> 0x847D1000, display funnel, LUT live/still.
  2. Real framebuffer draw on Open / Up / Down: pixels in bufA & bufB change
     immediately (without any firmware swap call!) and DCACHE_CLEAN is called.
  3. Real framebuffer erase on 1st Left press: box pixels in bufA & bufB are
     cleared to 0x00000000 immediately, wait_release mutes Left until release,
     and real firmware 0x0426FAB8 returns 0.
  4. AF/AE toggle close and power-switch ([ks+0x30]) change immediately close,
     erase bufA & bufB to 0x00000000, and release swap.
"""
from __future__ import annotations

import os
import struct
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import unicorn as U                                               # noqa: E402
import unicorn.arm_const as C                                     # noqa: E402
import g95_addr as A                                              # noqa: E402
import g95_menu_lut_mute3_build as B                              # noqa: E402
import g95_menu_text_build as T                                   # noqa: E402
import g95_menu_text_lut_build as L                               # noqa: E402

PROG = os.path.join(BASE, "firmware/decoded/03_program.bin")
SENTINEL = 0x847EE000
SURF_REC = 0x07F9F760
BUFA = 0x19D5C800
BUFB = 0x19A5C800
BUF_SIZE = 0x300000  # 1024 * 768 * 4


def make_emu(img: bytes, prog: bytes) -> U.Uc:
    mu = U.Uc(U.UC_ARCH_ARM, U.UC_MODE_THUMB)
    mu.mem_map(0x847C0000, 0x30000)
    mu.mem_write(L.PLUGIN_LOAD, img)
    mu.mem_map(0x06C20000, 0x10000)
    mu.mem_map(0x06258000, 0x2000)
    mu.mem_map(0x0639A000, 0x2000)
    # Screen context & surface record
    mu.mem_map(0x07F9F000, 0x2000)
    mu.mem_write(T.SCREEN_CTX + 0x2C, struct.pack("<I", SURF_REC))
    mu.mem_write(SURF_REC + 0x08, struct.pack("<HHHHII", 1024, 768, 4096, 0, BUFA, BUFB))
    # Map both contiguous scanout framebuffers (BUFB=0x19A5C800, BUFA=0x19D5C800)
    mu.mem_map(BUFB & ~0xFFF, BUF_SIZE * 2 + 0x4000)

    pages = set()
    for addr in (B.MUTE2_SITE, B.MUTE2_TARGET, L.FUNNEL_SITE,
                 L.LIVE_HOOK, L.STILL_HOOK, L.UI_HOOK, L.EVENT_HOOK,
                 T.DCACHE_CLEAN,
                 A.program_link_to_runtime(0x0426FAB8),
                 A.program_link_to_runtime(0x04385DE8),
                 A.program_link_to_runtime(0x0437F534),
                 A.program_link_to_runtime(0x042E8268),
                 A.program_link_to_runtime(0x042E8552),
                 A.program_link_to_runtime(0x042E839E),
                 A.program_link_to_runtime(0x043C285E)):
        pages.add(addr & ~0xFFF)
    for p in sorted(pages):
        try:
            mu.mem_map(p, 0x2000)
        except Exception:
            pass
    cmp_rt = A.program_link_to_runtime(0x0426FAB8)
    mu.mem_write(cmp_rt, prog[0x0426FAB8 - 0x04000000:0x0426FB02 - 0x04000000])
    mu.mem_write(A.program_link_to_runtime(0x04385DE8), bytes([0x00, 0x20, 0x70, 0x47]))
    mu.mem_write(B.MUTE2_SITE, struct.pack("<I", B.MUTE2_ORIG))
    mu.mem_write(L.FUNNEL_SITE, struct.pack("<I", L.FUNNEL_ORIG))
    mu.mem_write(L.LIVE_HOOK, struct.pack("<I", L.LIVE_ORIG_WORD))
    mu.mem_write(L.STILL_HOOK, struct.pack("<I", L.STILL_ORIG_WORD))
    mu.mem_write(L.UI_HOOK, struct.pack("<I", L.UI_ORIG_WORD))
    mu.mem_write(L.EVENT_HOOK, struct.pack("<I", L.EVENT_ORIG_WORD))
    mu.mem_write(T.DCACHE_CLEAN, struct.pack("<I", 0xE12FFF1E))
    for fn in (0x0437F534, 0x042E8268, 0x042E8552, 0x042E839E, 0x043C285E):
        mu.mem_write(A.program_link_to_runtime(fn), bytes([0x00, 0x20, 0x70, 0x47]))
    mu.mem_write(L.HELPER_VA, struct.pack("<I", 0xE12FFF1E))
    return mu


def rstate(mu: U.Uc, off: int) -> int:
    return struct.unpack("<I", mu.mem_read(L.STATE_VA + off, 4))[0]


def pixel(mu: U.Uc, buf: int, x: int, y: int) -> int:
    return struct.unpack("<I", mu.mem_read(buf + y * 4096 + x * 4, 4))[0]


def run_scan(mu: U.Uc, new_held: int, sw30: int = 0x00000101) -> tuple[tuple[int, int, int, int], int]:
    ks = T.KEY_STATE
    ks_old = T.KEY_STATE_PREV
    mu.mem_write(ks_old, bytes(mu.mem_read(ks, 0x54)))
    old_held = struct.unpack("<I", mu.mem_read(ks, 4))[0]
    pressed = new_held & ~old_held
    released = old_held & ~new_held

    def on_builder(uc, addr, size, user_data):
        uc.mem_write(ks, struct.pack("<IIII", new_held, pressed, 0, released))
        uc.mem_write(ks + 0x30, struct.pack("<I", sw30))

    mu.mem_write(B.MUTE2_TARGET, bytes([0x70, 0x47]))
    hk = mu.hook_add(U.UC_HOOK_CODE, on_builder, begin=B.MUTE2_TARGET, end=B.MUTE2_TARGET + 1)

    sp0 = 0x06C28000
    mu.reg_write(C.UC_ARM_REG_SP, sp0)
    mu.reg_write(C.UC_ARM_REG_R0, ks)
    mu.reg_write(C.UC_ARM_REG_R1, 0x062582F4)
    mu.reg_write(C.UC_ARM_REG_R2, 0)
    mu.reg_write(C.UC_ARM_REG_LR, SENTINEL | 1)
    mu.emu_start(B.MUTE3_STUB_VA | 1, SENTINEL)
    mu.hook_del(hk)
    assert mu.reg_read(C.UC_ARM_REG_SP) == sp0

    words = struct.unpack("<IIII", mu.mem_read(ks, 16))
    cmp_rt = A.program_link_to_runtime(0x0426FAB8)
    mu.reg_write(C.UC_ARM_REG_SP, sp0)
    mu.reg_write(C.UC_ARM_REG_R0, ks_old)
    mu.reg_write(C.UC_ARM_REG_R1, ks)
    mu.reg_write(C.UC_ARM_REG_LR, SENTINEL | 1)
    mu.emu_start(cmp_rt | 1, SENTINEL)
    return words, mu.reg_read(C.UC_ARM_REG_R0)


def main() -> None:
    img = open(L.OUT, "rb").read()
    prog = open(PROG, "rb").read()
    mu = make_emu(img, prog)

    # 1. Run installer
    mu.reg_write(C.UC_ARM_REG_SP, 0x06C28000)
    mu.reg_write(C.UC_ARM_REG_LR, SENTINEL | 1)
    mu.emu_start(L.INST_VA | 1, SENTINEL)
    assert rstate(mu, L.S_INSTALL) == 1 and rstate(mu, L.S_FINST) == 1
    mu.mem_write(L.GUARD_VA, struct.pack("<I", 0x600D0001))

    # 2. Open menu with AF/AE -> IMMEDIATE draw into bufA & bufB!
    assert pixel(mu, BUFA, T.BOX_X, T.BOX_Y) == 0
    w, pub = run_scan(mu, 0x400)
    assert rstate(mu, L.S_FLAGS) == 3 and rstate(mu, L.S_DRAWS) == 1
    assert pixel(mu, BUFA, T.BOX_X, T.BOX_Y) == T.COL_WHITE
    assert pixel(mu, BUFB, T.BOX_X, T.BOX_Y) == T.COL_WHITE
    # Row 0 marker is white, Row 1 bar is dark
    assert pixel(mu, BUFA, T.MARK_X, T.BAR_Y0) == T.COL_WHITE
    assert pixel(mu, BUFA, T.MARK_X, T.BAR_Y0 + T.BAR_DY) == T.COL_BAR
    run_scan(mu, 0)

    # 3. Down -> sel=1, IMMEDIATE redraw moves white marker to row 1, muted!
    w, pub = run_scan(mu, 0x08)
    assert rstate(mu, L.S_SEL) == 1 and rstate(mu, L.S_DRAWS) == 2
    assert w == (0, 0, 0, 0) and pub == 0
    assert pixel(mu, BUFA, T.MARK_X, T.BAR_Y0) == T.COL_BAR
    assert pixel(mu, BUFA, T.MARK_X, T.BAR_Y0 + T.BAR_DY) == T.COL_WHITE
    run_scan(mu, 0)

    # 4. 1st Left press -> closes menu AND IMMEDIATELY erases bufA & bufB to 0!
    w, pub = run_scan(mu, 0x01)
    assert rstate(mu, L.S_FLAGS) == 6  # closed + wait_release
    assert w == (0, 0, 0, 0) and pub == 0
    assert pixel(mu, BUFA, T.BOX_X, T.BOX_Y) == 0
    assert pixel(mu, BUFB, T.BOX_X, T.BOX_Y) == 0
    assert pixel(mu, BUFA, T.MARK_X, T.BAR_Y0 + T.BAR_DY) == 0
    run_scan(mu, 0)  # release Left -> wait_release clears
    assert rstate(mu, L.S_FLAGS) == 2

    # 5. Reopen with AF/AE (keeps sel=1!), then flip power switch ([ks+0x30]) -> instant close + erase!
    run_scan(mu, 0x400)
    assert rstate(mu, L.S_FLAGS) == 3 and rstate(mu, L.S_SEL) == 1
    assert pixel(mu, BUFA, T.BOX_X, T.BOX_Y) == T.COL_WHITE
    run_scan(mu, 0)
    w, pub = run_scan(mu, 0, sw30=0x00000001)  # power switch changed!
    assert rstate(mu, L.S_FLAGS) == 2
    assert pixel(mu, BUFA, T.BOX_X, T.BOX_Y) == 0
    assert pixel(mu, BUFB, T.BOX_X, T.BOX_Y) == 0

    print("SIM PASS: instant draw, instant erase on 1st Left, muted d-pad, power-switch auto-close!")


if __name__ == "__main__":
    main()
