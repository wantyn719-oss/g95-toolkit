#!/usr/bin/env python3
"""Unicorn check of the menu-open probe v2 stubs (low ring, three paths)."""
from __future__ import annotations

import os
import struct
import sys

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_PROT_ALL, UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R3, UC_ARM_REG_LR, UC_ARM_REG_SP,
                               UC_ARM_REG_PC)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_menu_open_probe2_build as B                             # noqa: E402

STACK = 0x90000800
SENT = 0x90000010


def make_uc():
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((0x84000000, 0x400000), (0x847C0000, 0x1000),
                       (0x847D0000, 0x1000), (0x06390000, 0x10000),
                       (0x90000000, 0x1000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    uc.mem_write(B.PLUGIN_LOAD, open(B.OUT, "rb").read())
    uc.mem_write(B.RING_VA, struct.pack("<IIII", B.RING_MAGIC, 0, 0, 0))
    uc.mem_write(B.GUARD_VA, b"\x00\x00\x00\x00")
    uc.mem_write(B.MENU_TARGET, b"\x70\x47")
    seen = {}

    def rec(uc, addr, size, _):
        seen["mode"] = uc.reg_read(UC_ARM_REG_R0)
        seen["count_at_target"] = struct.unpack(
            "<I", bytes(uc.mem_read(B.RING_VA + 4, 4)))[0]
    uc.hook_add(UC_HOOK_CODE, rec, begin=B.MENU_TARGET, end=B.MENU_TARGET)
    return uc, seen


def run(uc, entry, mode, until=SENT):
    uc.reg_write(UC_ARM_REG_LR, SENT | 1)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_R0, mode)
    uc.reg_write(UC_ARM_REG_R1, 0x11111111)
    uc.reg_write(UC_ARM_REG_R2, 0x22222222)
    uc.reg_write(UC_ARM_REG_R3, 0x33333333)
    uc.emu_start(entry | 1, until, timeout=5_000_000, count=200_000)


def ring(uc):
    return struct.unpack("<IIII", bytes(uc.mem_read(B.RING_VA, 16)))


def rec_at(uc, i):
    return struct.unpack("<II", bytes(uc.mem_read(B.RING_VA + 0x10 + i * 8, 8)))


def main():
    uc, seen = make_uc()
    run(uc, B.STUB_A_VA, 1)
    assert ring(uc)[:3] == (B.RING_MAGIC, 1, 1), ring(uc)
    assert rec_at(uc, 0) == (0x101, 1), rec_at(uc, 0)
    assert seen["mode"] == 1 and seen["count_at_target"] == 1
    print("stub A: record before original, then bl/return")

    run(uc, B.STUB_B_VA, 2)
    assert ring(uc)[:3] == (B.RING_MAGIC, 2, 2), ring(uc)
    assert rec_at(uc, 1) == (0x102, 2), rec_at(uc, 1)
    assert seen["mode"] == 2 and seen["count_at_target"] == 2
    print("stub B: record before original, then bl/return")

    # Tail stub: B.W to the original; fake original bx lr returns to SENT,
    # not back into the stub.
    run(uc, B.STUB_C_VA, 1)
    assert ring(uc)[:3] == (B.RING_MAGIC, 3, 3), ring(uc)
    assert rec_at(uc, 2) == (0x103, 1), rec_at(uc, 2)
    assert seen["mode"] == 1 and seen["count_at_target"] == 3
    assert uc.reg_read(UC_ARM_REG_PC) == SENT, hex(uc.reg_read(UC_ARM_REG_PC))
    print("stub C: record before original, tail-branch returns to caller")

    uc, seen = make_uc()
    uc.mem_write(B.RING_VA, struct.pack("<IIII", B.RING_MAGIC, 16, 16, 0))
    sentinel = b"\xaa" * 8
    uc.mem_write(B.RING_VA + 0x10 + 16 * 8, sentinel)
    run(uc, B.STUB_A_VA, 1)
    assert ring(uc) == (B.RING_MAGIC, 16, 16, 0)
    assert bytes(uc.mem_read(B.RING_VA + 0x10 + 16 * 8, 8)) == sentinel
    assert seen["mode"] == 1
    print("ring full: no append, original still called")
    print("MENU-OPEN PROBE v2 STUB SIM PASS")


if __name__ == "__main__":
    main()
