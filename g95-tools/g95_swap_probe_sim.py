#!/usr/bin/env python3
"""Unicorn check of the read-only swap-funnel probe.

Synthetic surface record at 0x0639B000; the trampoline must capture it, clear
the load guard, replay the funnel prologue and return through 0x848DE424.
"""
from __future__ import annotations

import os
import struct
import sys

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_PROT_ALL
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_SP)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_swap_probe_build as B                                 # noqa: E402

STACK = 0x90000800
SENT = 0x90000010
S_REC = 0x0639B000
SURFACE = 0x11223344
IDXP = 0x90000700


def make_uc():
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((0x847C0000, 0x2000), (0x847D0000, 0x2000),
                       (0x848DE000, 0x1000), (0x06390000, 0x10000),
                       (0x07F9F000, 0x1000), (0x90000000, 0x1000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    uc.mem_write(B.PLUGIN_LOAD, open(B.OUT, "rb").read())
    blob = bytearray(B.STATE_BYTES)
    struct.pack_into("<I", blob, 0, B.STATE_MAGIC)
    uc.mem_write(B.STATE_VA, bytes(blob))
    uc.mem_write(B.GUARD_VA, struct.pack("<I", 0x600D0001))
    struct.pack_into("<I", blob, 0, 0)  # no-op to keep flake quiet
    # screen context + surface record
    rec = bytearray(0x40)
    struct.pack_into("<I", rec, 0x04, SURFACE)
    struct.pack_into("<HHH", rec, 0x08, 720, 480, 2880)
    struct.pack_into("<H", rec, 0x0E, 1)
    struct.pack_into("<II", rec, 0x10, 0xD0000000, 0xD0100000)
    uc.mem_write(S_REC, bytes(rec))
    uc.mem_write(B.SCREEN_CTX, struct.pack("<I", 0))  # patched below
    uc.mem_write(B.SCREEN_CTX + B.SURF_REC_OFF, struct.pack("<I", S_REC))
    # idxp current value
    uc.mem_write(IDXP, struct.pack("<H", 1))
    # original continuation: pop {r4,r5,r6,pc}
    uc.mem_write(B.FUNNEL_CONT, b"\x70\xbd")
    return uc


def st(uc, off):
    return struct.unpack("<I", bytes(uc.mem_read(B.STATE_VA + off, 4)))[0]


def main():
    uc = make_uc()
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_LR, SENT | 1)
    uc.reg_write(UC_ARM_REG_R0, SURFACE)
    uc.reg_write(UC_ARM_REG_R1, IDXP)
    uc.reg_write(UC_ARM_REG_R2, 0x07DF5BBC)
    uc.reg_write(UC_ARM_REG_PC, B.TRAMP_VA | 1)
    uc.emu_start(B.TRAMP_VA | 1, SENT, timeout=5_000_000, count=200_000)
    assert uc.reg_read(UC_ARM_REG_PC) == SENT
    assert uc.reg_read(UC_ARM_REG_SP) == STACK, hex(uc.reg_read(UC_ARM_REG_SP))
    assert st(uc, B.S_CALLS) == 1
    assert st(uc, B.S_S) == S_REC
    assert st(uc, B.S_SURF) == SURFACE
    assert st(uc, B.S_IDXP) == IDXP
    assert st(uc, B.S_IDX) == 1
    assert st(uc, B.S_W) == 720
    assert st(uc, B.S_H) == 480
    assert st(uc, B.S_STRIDE) == 2880
    assert st(uc, B.S_BUFA) == 0xD0000000
    assert st(uc, B.S_BUFB) == 0xD0100000
    assert st(uc, B.S_WHY) == 1
    raw = bytes(uc.mem_read(B.STATE_VA + B.S_RAW, 0x18))
    assert raw == bytes(uc.mem_read(S_REC, 0x18))
    assert struct.unpack("<I", bytes(uc.mem_read(B.GUARD_VA, 4)))[0] == 0
    print("swap probe: record captured, guard cleared, prologue replayed, returned")
    print("SWAP PROBE SIM PASS")


if __name__ == "__main__":
    main()
