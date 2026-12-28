#!/usr/bin/env python3
"""Unicorn check of the menu_on entry stub."""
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
import g95_menu_state_probe_build as B                             # noqa: E402

STACK = 0x90000800
SENT = 0x90000010


def make_uc():
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((0x84000000, 0x100000), (0x847C0000, 0x1000),
                       (0x847D0000, 0x1000), (0x06390000, 0x10000),
                       (0x90000000, 0x1000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    uc.mem_write(B.PLUGIN_LOAD, open(B.OUT, "rb").read())
    uc.mem_write(B.RING_VA, struct.pack("<IIII", B.RING_MAGIC, 0, 0, 0))
    uc.mem_write(B.GUARD_VA, b"\x00\x00\x00\x00")
    uc.mem_write(B.MENU_STATE_NEXT, b"\x70\x47")
    return uc


def run(uc, r0, r1):
    uc.reg_write(UC_ARM_REG_LR, SENT | 1)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_R0, r0)
    uc.reg_write(UC_ARM_REG_R1, r1)
    uc.reg_write(UC_ARM_REG_R2, 0x22222222)
    uc.reg_write(UC_ARM_REG_R3, 0x33333333)
    uc.emu_start(B.STUB_VA | 1, SENT, timeout=5_000_000, count=200_000)


def ring(uc):
    return struct.unpack("<IIII", bytes(uc.mem_read(B.RING_VA, 16)))


def rec_at(uc, i):
    return struct.unpack("<II", bytes(uc.mem_read(B.RING_VA + 0x10 + i * 8, 8)))


def main():
    uc = make_uc()
    run(uc, 0x2A, 1)
    assert ring(uc)[:3] == (B.RING_MAGIC, 2, 2), ring(uc)
    assert rec_at(uc, 0) == (0x104, 1), rec_at(uc, 0)
    assert rec_at(uc, 1) == (0x105, 0x2A), rec_at(uc, 1)
    assert struct.unpack("<I", bytes(uc.mem_read(B.GUARD_VA, 4)))[0] == 0
    assert uc.reg_read(UC_ARM_REG_PC) == SENT
    print("open: 0x104=1, 0x105=index, original entry continues, guard=0")

    run(uc, 0x2A, 0)
    assert ring(uc)[:3] == (B.RING_MAGIC, 4, 4), ring(uc)
    assert rec_at(uc, 2) == (0x104, 0), rec_at(uc, 2)
    assert rec_at(uc, 3) == (0x105, 0x2A), rec_at(uc, 3)
    print("close: 0x104=0, 0x105=index")

    uc = make_uc()
    uc.mem_write(B.RING_VA, struct.pack("<IIII", B.RING_MAGIC, 14, 14, 0))
    run(uc, 1, 1)
    assert ring(uc) == (B.RING_MAGIC, 14, 14, 0), ring(uc)
    print("near full: no append, original still called")
    print("MENU-STATE PROBE STUB SIM PASS")


if __name__ == "__main__":
    main()
