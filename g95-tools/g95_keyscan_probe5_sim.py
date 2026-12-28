#!/usr/bin/env python3
"""Unicorn check of the KSN5 last-change key-scan stub."""
from __future__ import annotations

import os
import struct
import sys

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_PROT_ALL
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_SP

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_keyscan_probe5_build as B                               # noqa: E402

STACK = 0x90000800
SENT = 0x90000010


def make_uc():
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((0x84000000, 0x100000), (0x847C0000, 0x1000),
                       (0x847D0000, 0x1000), (0x06250000, 0x10000),
                       (0x90000000, 0x1000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    uc.mem_write(B.PLUGIN_LOAD, open(B.OUT, "rb").read())
    uc.mem_write(B.RING_VA, struct.pack("<IIII", B.RING_MAGIC, 0, 0, 0))
    uc.mem_write(B.GUARD_VA, b"\x00\x00\x00\x00")
    uc.mem_write(B.KEYSCAN_TARGET, b"\x70\x47")   # bx lr
    return uc


def run(uc):
    uc.reg_write(UC_ARM_REG_LR, SENT | 1)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.emu_start(B.STUB_VA | 1, SENT, timeout=5_000_000, count=200_000)


def header(uc):
    return struct.unpack("<IIII", bytes(uc.mem_read(B.RING_VA, 16)))


def rec(uc, i):
    return struct.unpack("<II", bytes(uc.mem_read(B.RING_VA + 0x10 + i * 8, 8)))


def set_state(uc, new, prev):
    uc.mem_write(B.KEY_STATE, struct.pack("<21I", *new))
    uc.mem_write(B.KEY_STATE_PREV, struct.pack("<21I", *prev))


def main():
    uc = make_uc()
    zeros = [0] * 21
    set_state(uc, zeros, zeros)
    run(uc)
    assert header(uc) == (B.RING_MAGIC, 0, 1, 0), header(uc)
    print("idle scan: count=0, scans=1, not captured")

    # Change A: a half-press-like state in words 0/1.
    a = zeros[:]
    a[0] = a[1] = 0x200
    set_state(uc, a, zeros)
    uc.mem_write(B.GUARD_VA, b"\x01\x00\x0d\x60")
    run(uc)
    assert header(uc) == (B.RING_MAGIC, 4, 2, 1), header(uc)
    assert rec(uc, 0) == (0x300, 0x200), rec(uc, 0)
    assert rec(uc, 1) == (0x320, 0), rec(uc, 1)
    assert rec(uc, 2) == (0x301, 0x200), rec(uc, 2)
    assert rec(uc, 3) == (0x321, 0), rec(uc, 3)
    assert struct.unpack("<I", bytes(uc.mem_read(B.GUARD_VA, 4)))[0] == 0
    print("change A: count=4, words 0/1=0x200, guard cleared")

    # Change B (later): delete-like 0x80 + UI mode 0x1000. Must overwrite A.
    b = zeros[:]
    b[0] = b[1] = 0x80
    b[4] = b[5] = 0x1000
    set_state(uc, b, zeros)
    uc.mem_write(B.GUARD_VA, b"\x01\x00\x0d\x60")
    run(uc)
    assert header(uc) == (B.RING_MAGIC, 8, 3, 1), header(uc)
    got = [rec(uc, i) for i in range(8)]
    assert got[0] == (0x300, 0x80), got
    assert got[1] == (0x320, 0), got
    assert got[2] == (0x301, 0x80), got
    assert got[3] == (0x321, 0), got
    assert got[4] == (0x304, 0x1000), got
    assert got[5] == (0x324, 0), got
    assert got[6] == (0x305, 0x1000), got
    assert got[7] == (0x325, 0), got
    assert not any(v == 0x200 for _, v in got), got
    assert struct.unpack("<I", bytes(uc.mem_read(B.GUARD_VA, 4)))[0] == 0
    print("change B: count=8, delete 0x80 + mode 0x1000, A overwritten")

    # Idle after B must not erase the last change.
    set_state(uc, b, b)
    run(uc)
    assert header(uc) == (B.RING_MAGIC, 8, 4, 1), header(uc)
    assert rec(uc, 0) == (0x300, 0x80), rec(uc, 0)
    print("idle after B: last change preserved")
    print("KSN5 LAST-CHANGE STUB SIM PASS")


if __name__ == "__main__":
    main()
