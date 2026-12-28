#!/usr/bin/env python3
"""Unicorn check of the B4a menu state-machine stub."""
from __future__ import annotations

import os
import struct
import sys

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_PROT_ALL
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_SP

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_menu_proto_build as B                                   # noqa: E402

STACK = 0x90000800
SENT = 0x90000010


def make_uc():
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((0x84000000, 0x100000), (0x847C0000, 0x1000),
                       (0x847D0000, 0x1000), (0x06250000, 0x10000),
                       (0x90000000, 0x1000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    uc.mem_write(B.PLUGIN_LOAD, open(B.OUT, "rb").read())
    uc.mem_write(B.KEYSCAN_TARGET, b"\x70\x47")   # bx lr
    uc.mem_write(B.STATE_VA, struct.pack("<I", B.STATE_MAGIC) + b"\0" * (B.STATE_BYTES - 4))
    uc.mem_write(B.GUARD_VA, b"\x00\x00\x00\x00")
    uc.mem_write(B.KEY_STATE, b"\0" * 0x100)
    return uc


def run(uc):
    uc.reg_write(UC_ARM_REG_LR, SENT | 1)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.emu_start(B.STUB_VA | 1, SENT, timeout=5_000_000, count=200_000)


def st(uc, off):
    return struct.unpack("<I", bytes(uc.mem_read(B.STATE_VA + off, 4)))[0]


def guard(uc):
    return struct.unpack("<I", bytes(uc.mem_read(B.GUARD_VA, 4)))[0]


def set_word3(uc, val):
    uc.mem_write(B.KEY_STATE + 0x0C, struct.pack("<I", val))


def set_dial(uc, a, b):
    uc.mem_write(B.KEY_STATE + 0x26, struct.pack("<h", a))
    uc.mem_write(B.KEY_STATE + 0x2A, struct.pack("<h", b))


def main():
    uc = make_uc()
    set_word3(uc, 0)
    set_dial(uc, 0, 0)
    run(uc)
    assert st(uc, B.S_HOLD) == 0 and st(uc, B.S_FLAGS) == 0
    print("idle: hold=0 flags=0")

    # 59 held scans: not open yet.
    set_word3(uc, 0x20)
    for _ in range(59):
        run(uc)
    assert st(uc, B.S_OPEN) == 0, st(uc, B.S_OPEN)
    assert st(uc, B.S_FLAGS) & 1 == 0
    # 60th: open.
    uc.mem_write(B.GUARD_VA, b"\x01\x00\x0d\x60")
    run(uc)
    assert st(uc, B.S_OPEN) == 1, st(uc, B.S_OPEN)
    assert st(uc, B.S_FLAGS) & 1 == 1
    assert guard(uc) == 0
    print("Playback hold 60: open=1, guard cleared")

    # Release re-arms without closing.
    set_word3(uc, 0)
    run(uc)
    assert st(uc, B.S_HOLD) == 0
    assert st(uc, B.S_FLAGS) & 2 == 0
    assert st(uc, B.S_FLAGS) & 1 == 1
    print("release: hold=0, fired=0, menu stays open")

    # Dial: +1, repeat suppressed, 0, +2 (clamp at 2), -1, -2, -3 (clamp at 0).
    set_dial(uc, 1, 0)
    run(uc)
    assert st(uc, B.S_SEL) == 1 and st(uc, B.S_DPOS) == 1, (st(uc, B.S_SEL), st(uc, B.S_DPOS))
    run(uc)
    assert st(uc, B.S_SEL) == 1 and st(uc, B.S_DPOS) == 1, "same delta must not repeat"
    set_dial(uc, 0, 0)
    run(uc)
    set_dial(uc, 2, 0)
    run(uc)
    assert st(uc, B.S_SEL) == 2, st(uc, B.S_SEL)
    set_dial(uc, 0, 0)
    run(uc)
    set_dial(uc, -1, 0)
    run(uc)
    assert st(uc, B.S_SEL) == 1, st(uc, B.S_SEL)
    set_dial(uc, 0, 0)
    run(uc)
    set_dial(uc, -2, 0)
    run(uc)
    assert st(uc, B.S_SEL) == 0, st(uc, B.S_SEL)
    set_dial(uc, 0, 0)
    run(uc)
    set_dial(uc, -3, 0)
    run(uc)
    assert st(uc, B.S_SEL) == 0, st(uc, B.S_SEL)
    print("dial: selection moves and clamps 0..2, repeats suppressed")

    # Hold again: close.
    set_word3(uc, 0)
    run(uc)
    set_word3(uc, 0x20)
    for _ in range(59):
        run(uc)
    assert st(uc, B.S_CLOSE) == 0
    uc.mem_write(B.GUARD_VA, b"\x01\x00\x0d\x60")
    run(uc)
    assert st(uc, B.S_CLOSE) == 1, st(uc, B.S_CLOSE)
    assert st(uc, B.S_FLAGS) & 1 == 0
    assert guard(uc) == 0
    print("Playback hold again: close=1, menu closed, guard cleared")

    # The stub must never write ks; compare the 0x54B state to a zero baseline.
    snap = bytes(uc.mem_read(B.KEY_STATE, 0x54))
    for i, b in enumerate(snap):
        if i in (0x0C, 0x0D, 0x0E, 0x0F, 0x26, 0x27, 0x2A, 0x2B):
            continue
        assert b == 0, (hex(i), b)
    print("ks writes: none outside the fields the test itself set")
    print("MENU PROTO (B4a) STUB SIM PASS")


if __name__ == "__main__":
    main()
