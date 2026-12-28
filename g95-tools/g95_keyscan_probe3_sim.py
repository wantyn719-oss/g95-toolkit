#!/usr/bin/env python3
"""Unicorn check of the latch-first-key key-scan stub."""
from __future__ import annotations

import os
import struct
import sys

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_PROT_ALL
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R3, UC_ARM_REG_LR, UC_ARM_REG_SP)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_keyscan_probe3_build as B                               # noqa: E402

STACK = 0x90000800
SENT = 0x90000010


def make_uc():
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((0x84000000, 0x100000), (0x847C0000, 0x1000),
                       (0x847D0000, 0x1000), (0x06250000, 0x10000),
                       (0x90000000, 0x1000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    uc.mem_write(B.PLUGIN_LOAD, open(B.OUT, "rb").read())
    uc.mem_write(B.RING_VA, struct.pack("<IIII", B.RING_MAGIC, 1, 0, 0))
    uc.mem_write(B.GUARD_VA, b"\x00\x00\x00\x00")
    uc.mem_write(B.KEYSCAN_TARGET, b"\x70\x47")
    return uc


def run(uc):
    uc.reg_write(UC_ARM_REG_LR, SENT | 1)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_R0, 0)
    uc.reg_write(UC_ARM_REG_R1, 0)
    uc.reg_write(UC_ARM_REG_R2, 0)
    uc.reg_write(UC_ARM_REG_R3, 0)
    uc.emu_start(B.STUB_VA | 1, SENT, timeout=5_000_000, count=200_000)


def header(uc):
    return struct.unpack("<IIII", bytes(uc.mem_read(B.RING_VA, 16)))


def rec(uc, i):
    return struct.unpack("<II", bytes(uc.mem_read(B.RING_VA + 0x10 + i * 8, 8)))


def main():
    uc = make_uc()
    uc.mem_write(B.KEY_STATE, b"\0" * 16)
    uc.mem_write(B.KEY_STATE_PREV, b"\0" * 16)
    run(uc)
    assert header(uc) == (B.RING_MAGIC, 1, 1, 0), header(uc)
    assert rec(uc, 0) == (0, 0), rec(uc, 0)
    print("idle scan: scans=1, not captured, no state written")

    uc.mem_write(B.KEY_STATE, struct.pack("<IIII", 0x00010001, 0, 0, 0))
    uc.mem_write(B.KEY_STATE_PREV, struct.pack("<IIII", 0x00000001, 0, 0, 0))
    run(uc)
    assert header(uc) == (B.RING_MAGIC, 1, 2, 1), header(uc)
    assert rec(uc, 0) == (0x200, 0x00010001), rec(uc, 0)
    assert rec(uc, 4) == (0x204, 0x00000001), rec(uc, 4)
    print("first key: captured=1, new/previous state written")

    uc.mem_write(B.KEY_STATE, struct.pack("<IIII", 0x99999999, 0, 0, 0))
    run(uc)
    assert header(uc) == (B.RING_MAGIC, 1, 3, 1), header(uc)
    assert rec(uc, 0) == (0x200, 0x00010001), rec(uc, 0)
    print("later scan: captured stays, first key state preserved")
    print("LATCH PROBE STUB SIM PASS")


if __name__ == "__main__":
    main()
