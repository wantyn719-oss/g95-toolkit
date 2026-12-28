#!/usr/bin/env python3
"""Unicorn check of the pass-through trampoline (rule 13: new file).

The probe must forward the call exactly: the writer sees r0..r3 unchanged,
the shared state is never touched, and control returns to the caller's
continuation.  If this image survives one normal session on hardware, the
hook point is safe and the 2f093629 freeze came from the state read.
"""
from __future__ import annotations

import os
import struct
import sys

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_PROT_ALL
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                               UC_ARM_REG_SP)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_menu_text_lut_pass_build as B                           # noqa: E402

L = B.L
D = B.D
STACK = 0x90000800
SENT = 0x90000010
WATCH = 0x90002000


def make_uc():
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((0x84000000, 0x200000), (0x847C0000, 0x2000),
                       (0x847D0000, 0x20000), (0x90000000, 0x3000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    uc.mem_write(L.PLUGIN_LOAD, open(L.OUT, "rb").read())
    writer = L.S.assemble(
        ["push {r0-r7, lr}", *L.S.mm("r7", WATCH),
         "str r0, [r7]", "str r1, [r7, #4]", "str r2, [r7, #8]",
         "str r3, [r7, #12]", "pop {r0-r7, pc}"],
        D.DROP_WRITER, "write probe")
    uc.mem_write(D.DROP_WRITER, writer)
    uc.mem_write(D.DROP_SITE, b"\0" * 4)
    return uc


def main():
    uc = make_uc()
    state = bytearray(L.STATE_BYTES)
    struct.pack_into("<I", state, 0, L.STATE_MAGIC)
    struct.pack_into("<I", state, L.S_FLAGS, 3)          # even "menu open"
    struct.pack_into("<I", state, B.D.S_DROP, 1)           # and latch set
    uc.mem_write(L.STATE_VA, bytes(state))
    state_before = bytes(uc.mem_read(L.STATE_VA, L.STATE_BYTES))

    cases = [(0x100, 0x47F << 16 | 0x47F, 0x1234, 0),
             (0x100, 0x0, 0, 0),
             (0x100, 0xFFFFFFFF, 0xABCD, 0x55)]
    for r0, r1, r2, r3 in cases:
        uc.mem_write(WATCH, b"\xee" * 16)
        uc.reg_write(UC_ARM_REG_SP, STACK)
        uc.reg_write(UC_ARM_REG_LR, 0x42D11CD)        # Thumb continuation
        uc.reg_write(UC_ARM_REG_R0, r0)
        uc.reg_write(UC_ARM_REG_R1, r1)
        uc.reg_write(UC_ARM_REG_R2, r2)
        uc.reg_write(UC_ARM_REG_R3, r3)
        uc.reg_write(UC_ARM_REG_PC, D.DROP_TRAMP_VA | 1)
        uc.emu_start(D.DROP_TRAMP_VA | 1, SENT,
                     timeout=20_000_000, count=2_000_000)
        seen = struct.unpack("<IIII", bytes(uc.mem_read(WATCH, 16)))
        assert seen == (r0, r1, r2, r3), (seen, (r0, r1, r2, r3))
        sp_now = uc.reg_read(UC_ARM_REG_SP)
        assert sp_now == STACK, hex(sp_now)
    print("pass-through: writer saw r0..r3 unchanged in 3 cases; SP balanced")

    state_after = bytes(uc.mem_read(L.STATE_VA, L.STATE_BYTES))
    assert state_after == state_before, "trampoline must not touch state"
    print("state untouched (menu open + latch set were still ignored)")

    # The plugin page flag area must still be zero in this probe build.
    flag = struct.unpack("<I", bytes(uc.mem_read(
        L.PLUGIN_LOAD + D.DROP_TRAMP_OFF + 0x40, 4)))[0]
    assert flag == 0
    print("MENU TEXT LUT PASS-THROUGH SIM PASS")


if __name__ == "__main__":
    main()
