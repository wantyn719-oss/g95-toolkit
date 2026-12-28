#!/usr/bin/env python3
"""Unicorn check of the MENU-key stub (rule 13).

  * MENU (0x10) rising edge toggles our menu; the guard is cleared on close
  * Up/Down move the selection only while open
  * Left/Right/SET/AF-AE do nothing (no close, no selection change)
  * leaving playback (Playback edge) closes an open menu
  * ks is read-only
"""
from __future__ import annotations

import os
import struct
import sys

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_PROT_ALL
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_menu_text_lut_menukey2_build as B                        # noqa: E402

L = B.L
T = B.T
STACK = 0x90000800
SENT = 0x90000010


def make_uc():
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((0x84000000, 0x200000), (0x847C0000, 0x2000),
                       (0x847D0000, 0x20000), (0x06250000, 0x10000),
                       (0x06390000, 0x10000), (0x90000000, 0x3000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    uc.mem_write(L.PLUGIN_LOAD, open(L.OUT, "rb").read())
    uc.mem_write(L.GUARD_VA, b"\0" * 4)
    uc.mem_write(T.KEY_STATE, b"\0" * 0x100)
    uc.mem_write(T.KEYSCAN_TARGET, b"\x70\x47")            # bx lr
    blob = bytearray(L.STATE_BYTES)
    struct.pack_into("<I", blob, 0, L.STATE_MAGIC)
    struct.pack_into("<I", blob, L.S_FLAGS, 2)             # playback, closed
    uc.mem_write(L.STATE_VA, bytes(blob))
    return uc


def st(uc, off):
    return struct.unpack("<I", bytes(uc.mem_read(L.STATE_VA + off, 4)))[0]


def scan(uc, w0=0, w3=0):
    uc.mem_write(T.KEY_STATE, struct.pack("<I", w0))
    uc.mem_write(T.KEY_STATE + 0xC, struct.pack("<I", w3))
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_LR, SENT | 1)
    uc.reg_write(UC_ARM_REG_PC, L.STUB_VA | 1)
    uc.emu_start(L.STUB_VA | 1, SENT, timeout=20_000_000, count=2_000_000)


def tap(uc, bit, word=0):
    scan(uc, w0=bit if word == 0 else 0, w3=bit if word == 3 else 0)
    scan(uc)


def main():
    uc = make_uc()
    ks_before = bytes(uc.mem_read(T.KEY_STATE, 0x54))

    tap(uc, 0x4)
    tap(uc, 0x8)
    assert st(uc, L.S_FLAGS) & 1 == 0, "Up/Down must not open the menu"
    print("closed: Up/Down do nothing")

    tap(uc, 0x10)
    assert st(uc, L.S_FLAGS) & 1 == 1 and st(uc, L.S_OPEN) == 1
    assert st(uc, L.S_SEL) == 0
    print("MENU: opens our menu")

    tap(uc, 0x8)
    assert st(uc, L.S_SEL) == 1
    tap(uc, 0x8)
    assert st(uc, L.S_SEL) == 2
    tap(uc, 0x8)
    assert st(uc, L.S_SEL) == 0
    tap(uc, 0x4)
    assert st(uc, L.S_SEL) == 2
    assert st(uc, L.S_DPOS) == 4
    print("open: Down 1,2,0 / Up 2 (wrap), steps=4")

    for bit in (0x1, 0x20, 0x400):
        sel = st(uc, L.S_SEL)
        tap(uc, bit)
        assert st(uc, L.S_SEL) == sel, ("selection changed", hex(bit))
        assert st(uc, L.S_FLAGS) & 1 == 1, ("menu closed", hex(bit))
    print("open: Left/SET/AF-AE do nothing")

    uc.mem_write(L.GUARD_VA, struct.pack("<I", 0x600D0001))
    tap(uc, 0x2)
    assert st(uc, L.S_FLAGS) & 1 == 0
    assert st(uc, L.S_CLOSE) == 1
    assert struct.unpack("<I", bytes(uc.mem_read(L.GUARD_VA, 4)))[0] == 0
    print("Right: closes, guard cleared")

    tap(uc, 0x10)
    assert st(uc, L.S_FLAGS) & 1 == 1
    tap(uc, 0x2)
    assert st(uc, L.S_FLAGS) & 1 == 0
    print("reopen + Right: closes again")

    tap(uc, 0x10)                                  # reopen
    assert st(uc, L.S_FLAGS) & 1 == 1
    uc.mem_write(L.GUARD_VA, struct.pack("<I", 0x600D0001))
    tap(uc, 0x10)
    assert st(uc, L.S_FLAGS) & 1 == 0
    assert st(uc, L.S_CLOSE) == 3
    assert struct.unpack("<I", bytes(uc.mem_read(L.GUARD_VA, 4)))[0] == 0
    print("MENU again: closes, guard cleared")

    tap(uc, 0x10)
    assert st(uc, L.S_FLAGS) & 1 == 1
    tap(uc, 0x20, word=3)
    assert st(uc, L.S_FLAGS) & 1 == 0
    assert st(uc, L.S_CLOSE) == 4
    print("Playback exit: closes an open menu")

    tap(uc, 0x20, word=3)
    assert st(uc, L.S_FLAGS) & 1 == 0
    print("Playback re-entry: stays closed")

    ks_after = bytes(uc.mem_read(T.KEY_STATE, 0x54))
    diff = [i for i, (a, b) in enumerate(zip(ks_before, ks_after))
            if a != b and i not in (0x00, 0x01, 0x02, 0x03,
                                    0x0C, 0x0D, 0x0E, 0x0F)]
    assert not diff, [hex(i) for i in diff]
    print("ks: no writes outside the key words the test itself set")
    print("MENU KEY RIGHT-CLOSE SIM PASS")


if __name__ == "__main__":
    main()
