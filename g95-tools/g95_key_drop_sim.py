#!/usr/bin/env python3
"""Unicorn check of the B2 key-drop trampoline."""
from __future__ import annotations

import os
import struct
import sys

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_PROT_ALL
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_SP

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_lut_selector_build as S                                # noqa: E402
import g95_key_drop_build as B                                    # noqa: E402

STACK = 0x90000800
SENT = 0x90000010
COUNTER = 0x0639A200


def make_uc():
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((0x84100000, 0x100000), (0x847C0000, 0x1000),
                       (0x847D0000, 0x1000), (0x06250000, 0x10000),
                       (0x06390000, 0x10000), (0x90000000, 0x1000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    uc.mem_write(B.PLUGIN_LOAD, open(B.OUT, "rb").read())
    uc.mem_write(B.STATE_VA,
                 struct.pack("<I", B.STATE_MAGIC) + b"\0" * (B.STATE_BYTES - 4))
    uc.mem_write(B.KEY_STATE, b"\0" * 0x100)
    uc.mem_write(COUNTER, b"\0" * 4)
    # Ring-writer stub: increment COUNTER, bx lr.
    stub = S.assemble([
        "movw r0, #0xa200", "movt r0, #0x0639",
        "ldr r1, [r0]", "adds r1, #1", "str r1, [r0]", "bx lr",
    ], B.RING_TARGET, "ring stub")
    uc.mem_write(B.RING_TARGET, stub)
    return uc


def run(uc):
    uc.reg_write(UC_ARM_REG_LR, SENT | 1)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.emu_start(B.TRAMP_VA | 1, SENT, timeout=5_000_000, count=200_000)


def st(uc, off):
    return struct.unpack("<I", bytes(uc.mem_read(B.STATE_VA + off, 4)))[0]


def counter(uc):
    return struct.unpack("<I", bytes(uc.mem_read(COUNTER, 4)))[0]


def set_word3(uc, val):
    uc.mem_write(B.KEY_STATE + 0x0C, struct.pack("<I", val))


def main():
    uc = make_uc()
    set_word3(uc, 0x20)
    run(uc)
    assert st(uc, B.S_DROPS) == 1, st(uc, B.S_DROPS)
    assert counter(uc) == 0, counter(uc)
    print("Playback: dropped, ring writer not called")

    set_word3(uc, 0)
    run(uc)
    assert st(uc, B.S_DROPS) == 1
    assert counter(uc) == 1, counter(uc)
    print("other keys: ring writer called once")

    snap = bytes(uc.mem_read(B.KEY_STATE, 0x54))
    for i, b in enumerate(snap):
        if i in (0x0C, 0x0D, 0x0E, 0x0F):
            continue
        assert b == 0, (hex(i), b)
    print("ks writes: none outside the test's word3")
    print("KEY-DROP TRAMPOLINE SIM PASS")


if __name__ == "__main__":
    main()
