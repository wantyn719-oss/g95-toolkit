#!/usr/bin/env python3
"""Unicorn check of the playback-mode AF/AE menu stub.

v2: playback mode is the menu environment. The first AF/AE press opens the
menu; later AF/AE presses cycle the selection 0..2. Leaving playback closes
the menu and clears the load guard. No dial, no key suppression.
"""
from __future__ import annotations

import os
import struct
import sys

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_PROT_ALL
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_SP

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_menu_playback_build as B                               # noqa: E402

STACK = 0x90000800
SENT = 0x90000010


def make_uc():
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((0x84000000, 0x100000), (0x847C0000, 0x1000),
                       (0x847D0000, 0x2000), (0x06250000, 0x10000),
                       (0x90000000, 0x1000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    uc.mem_write(B.PLUGIN_LOAD, open(B.OUT, "rb").read())
    uc.mem_write(B.KEYSCAN_TARGET, b"\x70\x47")
    blob = bytearray(B.STATE_BYTES)
    struct.pack_into("<II", blob, 0, B.STATE_MAGIC, 0)
    struct.pack_into("<I", blob, B.S_FLAGS, 2)   # playback mode, menu closed
    uc.mem_write(B.STATE_VA, bytes(blob))
    uc.mem_write(B.GUARD_VA, b"\0" * 4)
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


def set_word0(uc, val):
    uc.mem_write(B.KEY_STATE, struct.pack("<I", val))


def set_word3(uc, val):
    uc.mem_write(B.KEY_STATE + 0x0C, struct.pack("<I", val))


def press_afae(uc):
    set_word0(uc, 0x400)
    run(uc)
    set_word0(uc, 0)
    run(uc)


def press_playback(uc):
    set_word3(uc, 0x20)
    run(uc)
    set_word3(uc, 0)
    run(uc)


def main():
    uc = make_uc()
    set_word0(uc, 0); set_word3(uc, 0)
    run(uc)
    assert st(uc, B.S_OPEN) == 0

    # First AF/AE press in playback opens the menu; guard is untouched.
    press_afae(uc)
    assert st(uc, B.S_OPEN) == 1, st(uc, B.S_OPEN)
    assert st(uc, B.S_FLAGS) & 1 == 1
    assert st(uc, B.S_SEL) == 0
    assert guard(uc) == 0, "open must not clear the guard (close does)"
    print("AF/AE in playback: open=1, sel=0, guard preserved")

    # Later AF/AE presses cycle 0->1->2->0->1.
    for want in (1, 2, 0, 1):
        press_afae(uc)
        assert st(uc, B.S_SEL) == want, (want, st(uc, B.S_SEL))
    assert st(uc, B.S_DPOS) == 4, st(uc, B.S_DPOS)
    assert st(uc, B.S_CLOSE) == 0
    print("AF/AE cycles sel 1,2,0,1 (steps=4), menu stays open")

    # Leaving playback closes the menu and clears the load guard.
    uc.mem_write(B.GUARD_VA, b"\x01\x00\x0d\x60")
    press_playback(uc)
    assert st(uc, B.S_FLAGS) & 2 == 0
    assert st(uc, B.S_FLAGS) & 1 == 0
    assert st(uc, B.S_CLOSE) == 1, st(uc, B.S_CLOSE)
    assert guard(uc) == 0
    print("Playback exit: close=1, menu closed, guard cleared")

    # AF/AE outside playback is ignored.
    press_afae(uc)
    assert st(uc, B.S_OPEN) == 1, "AF/AE outside playback must not open"
    assert st(uc, B.S_SEL) == 1
    print("outside playback: AF/AE ignored")

    # Playback again: AF/AE opens again with sel reset to 0.
    press_playback(uc)
    assert st(uc, B.S_FLAGS) & 2 == 2
    press_afae(uc)
    assert st(uc, B.S_OPEN) == 2, st(uc, B.S_OPEN)
    assert st(uc, B.S_SEL) == 0
    print("back in playback: AF/AE opens again, sel=0")

    snap = bytes(uc.mem_read(B.KEY_STATE, 0x54))
    for i, b in enumerate(snap):
        if i in (0x00, 0x01, 0x02, 0x03, 0x0C, 0x0D, 0x0E, 0x0F):
            continue
        assert b == 0, (hex(i), b)
    print("ks writes: none outside the key words the test itself set")
    print("MENU PLAYBACK (AF/AE CYCLING) STUB SIM PASS")


if __name__ == "__main__":
    main()
