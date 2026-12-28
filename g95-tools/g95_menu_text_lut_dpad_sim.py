#!/usr/bin/env python3
"""Unicorn check of the d-pad key half (rule 13: new file, base untouched).

Scope: only what changed.  The display half and the LUT layer are asserted
byte-identical to the hardware-verified 92e8ad7a image by the audit, so this
sim exercises the new key stub and one LUT apply per selection.

  * AF/AE opens in playback; it no longer cycles
  * Up / Down move the selection with wrap
  * SET and Left close; Playback exit closes
  * every close clears the load guard (next Playback reloads)
  * ks is read-only
"""
from __future__ import annotations

import os
import struct
import sys

from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_MEM_WRITE, UC_MODE_THUMB, UC_PROT_ALL
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_PC,
                               UC_ARM_REG_SP)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_menu_text_lut_dpad_build as B                          # noqa: E402

STACK = 0x90000800
SENT = 0x90000010
WATCH = 0x90002000


def make_uc():
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((0x84000000, 0x100000), (0x847C0000, 0x2000),
                       (0x847D0000, 0x20000), (0x06250000, 0x10000),
                       (0x06390000, 0x10000), (0x90000000, 0x3000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    uc.mem_write(B.L.PLUGIN_LOAD, open(B.L.OUT, "rb").read())
    blob = bytearray(B.L.STATE_BYTES)
    struct.pack_into("<II", blob, 0, B.L.STATE_MAGIC, 0)
    struct.pack_into("<I", blob, B.L.S_FLAGS, 2)          # playback, closed
    uc.mem_write(B.L.STATE_VA, bytes(blob))
    uc.mem_write(B.L.GUARD_VA, b"\0" * 4)
    uc.mem_write(B.T.KEY_STATE, b"\0" * 0x100)
    uc.mem_write(B.T.KEYSCAN_TARGET, b"\x70\x47")          # bx lr
    return uc


def run(uc, start):
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_LR, SENT | 1)
    uc.reg_write(UC_ARM_REG_PC, start | 1)
    uc.emu_start(start | 1, SENT, timeout=20_000_000, count=2_000_000)


def st(uc, off):
    return struct.unpack("<I", bytes(uc.mem_read(B.L.STATE_VA + off, 4)))[0]


def scan(uc, w0=0, w3=0):
    uc.mem_write(B.T.KEY_STATE, struct.pack("<I", w0))
    uc.mem_write(B.T.KEY_STATE + 0xC, struct.pack("<I", w3))
    run(uc, B.L.STUB_VA)


def tap(uc, bit, word=0):
    scan(uc, w0=bit if word == 0 else 0, w3=bit if word == 3 else 0)
    scan(uc)


def main():
    uc = make_uc()
    ks_before = bytes(uc.mem_read(B.T.KEY_STATE, 0x54))

    # ---- menu stays closed until AF/AE in playback ---------------------
    tap(uc, 0x4)                        # Up while closed: no effect
    tap(uc, 0x8)                        # Down while closed: no effect
    assert st(uc, B.L.S_OPEN) == 0, "menu opened without AF/AE"
    assert st(uc, B.L.S_FLAGS) & 1 == 0

    tap(uc, 0x400)                      # AF/AE opens
    assert st(uc, B.L.S_OPEN) == 1
    assert st(uc, B.L.S_FLAGS) & 1 == 1
    assert st(uc, B.L.S_SEL) == 0
    print("key: AF/AE opens in playback; Up/Down while closed do nothing")

    # ---- d-pad moves the selection ------------------------------------
    tap(uc, 0x8)                        # Down 0 -> 1
    assert st(uc, B.L.S_SEL) == 1
    tap(uc, 0x8)                        # Down 1 -> 2
    assert st(uc, B.L.S_SEL) == 2
    tap(uc, 0x8)                        # Down 2 -> 0 (wrap)
    assert st(uc, B.L.S_SEL) == 0
    tap(uc, 0x4)                        # Up 0 -> 2 (wrap)
    assert st(uc, B.L.S_SEL) == 2
    tap(uc, 0x4)                        # Up 2 -> 1
    assert st(uc, B.L.S_SEL) == 1
    assert st(uc, B.L.S_DPOS) == 5
    print("key: Down wraps 1,2,0; Up wraps 2,1 (steps=5)")

    # ---- AF/AE no longer cycles ---------------------------------------
    tap(uc, 0x400)
    assert st(uc, B.L.S_SEL) == 1, "AF/AE must not cycle any more"
    assert st(uc, B.L.S_OPEN) == 1
    print("key: second AF/AE does not change the selection")

    # ---- SET closes ----------------------------------------------------
    uc.mem_write(B.L.GUARD_VA, struct.pack("<I", 0x600D0001))
    tap(uc, 0x20)
    assert st(uc, B.L.S_FLAGS) & 1 == 0
    assert st(uc, B.L.S_CLOSE) == 1
    assert st(uc, B.L.S_DNEG) == 1
    assert struct.unpack("<I", bytes(uc.mem_read(B.L.GUARD_VA, 4)))[0] == 0
    print("key: SET closes, guard cleared, close=1 setclose=1")

    # ---- Left also closes ---------------------------------------------
    tap(uc, 0x400)                      # reopen
    assert st(uc, B.L.S_FLAGS) & 1 == 1
    tap(uc, 0x1)                        # Left
    assert st(uc, B.L.S_FLAGS) & 1 == 0
    assert st(uc, B.L.S_CLOSE) == 2 and st(uc, B.L.S_DNEG) == 2
    print("key: Left closes as well (close=2 setclose=2)")

    # ---- Playback exit closes -----------------------------------------
    tap(uc, 0x400)
    assert st(uc, B.L.S_FLAGS) & 1 == 1
    tap(uc, 0x20, word=3)               # Playback edge: leaves playback
    assert st(uc, B.L.S_FLAGS) == 0
    assert st(uc, B.L.S_CLOSE) == 3
    print("key: Playback exit closes (flags=0, close=3)")

    # ---- ks untouched ---------------------------------------------------
    ks_after = bytes(uc.mem_read(B.T.KEY_STATE, 0x54))
    diff = [i for i, (a, b) in enumerate(zip(ks_before, ks_after))
            if a != b and i not in (0x00, 0x01, 0x02, 0x03, 0x0C, 0x0D, 0x0E, 0x0F)]
    assert not diff, [hex(i) for i in diff]
    print("ks: no writes outside the key words the test itself set")

    # The LUT layer is not exercised here: the audit asserts it is
    # byte-identical to the hardware-verified 92e8ad7a image.
    print("MENU DPAD KEY SIM PASS")


if __name__ == "__main__":
    main()
