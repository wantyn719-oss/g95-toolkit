#!/usr/bin/env python3
"""Unicorn check of the UI-action swallow trampoline (rule 13).

Asserts, against the real image:
  * every path returns to the caller's continuation (the LR regression)
  * UI actions (r0 < 0x60) are recorded (id, arg, ks w0, ks w3)
  * drop only when menu open and a d-pad/SET bit is down, or S_DROP latch
  * a stale old ring hook (r0 >= 0x60) is forwarded to the ring writer,
    not the dispatcher, and is not recorded
  * the dispatcher receives the original r0/r1 unchanged when it is called
"""
from __future__ import annotations

import os
import struct
import sys

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_PROT_ALL
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                               UC_ARM_REG_SP)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_menu_text_lut_swallow_build as B                        # noqa: E402

L = B.L
D = B.D
STACK = 0x90000800
SENT = 0x90000010
CONT = 0x90000100
MARK = 0x90002040
WD = 0x90002050          # dispatcher saw
WR = 0x90002060          # ring writer saw


def make_uc():
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((0x84000000, 0x400000), (0x847C0000, 0x2000),
                       (0x847D0000, 0x20000), (0x06250000, 0x10000),
                       (0x06390000, 0x10000), (0x90000000, 0x3000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    uc.mem_write(L.PLUGIN_LOAD, open(L.OUT, "rb").read())
    stub = L.S.assemble(
        [f"push {{r0-r7, lr}}", *L.S.mm("r7", 0), "bx lr"],
        0x84000000, "placeholder")
    # dispatcher stub: record r0/r1, return
    disp = L.S.assemble(
        ["push {r0-r7, lr}", *L.S.mm("r7", WD),
         "str r0, [r7]", "str r1, [r7, #4]", "pop {r0-r7, pc}"],
        B.EV_DISPATCH, "dispatcher")
    uc.mem_write(B.EV_DISPATCH, disp)
    # ring writer stub: record r0/r1, return
    ring = L.S.assemble(
        ["push {r0-r7, lr}", *L.S.mm("r7", WR),
         "str r0, [r7]", "str r1, [r7, #4]", "pop {r0-r7, pc}"],
        D.DROP_WRITER, "ring writer")
    uc.mem_write(D.DROP_WRITER, ring)
    # continuation stub
    cont = L.S.assemble(
        [*L.S.mm("r7", MARK), "movs r0, #1", "str r0, [r7]",
         f"b #{SENT:#x}"], CONT, "continuation")
    uc.mem_write(CONT, cont)
    uc.mem_write(D.DROP_SITE, b"\0" * 4)
    uc.mem_write(D.T.KEY_STATE, b"\0" * 0x100)
    uc.mem_write(B.RING_VA, b"\0" * B.RING_BYTES)
    reset_state(uc, flags=2, latch=0)
    return uc


def reset_state(uc, flags, latch):
    blob = bytearray(L.STATE_BYTES)
    struct.pack_into("<I", blob, 0, L.STATE_MAGIC)
    struct.pack_into("<I", blob, L.S_FLAGS, flags)
    struct.pack_into("<I", blob, D.S_DROP, latch)
    uc.mem_write(L.STATE_VA, bytes(blob))


def st(uc, off):
    return struct.unpack("<I", bytes(uc.mem_read(L.STATE_VA + off, 4)))[0]


def ring_count(uc):
    return struct.unpack("<I", bytes(uc.mem_read(B.RING_VA + 4, 4)))[0]


def ring_entry(uc, i):
    return struct.unpack("<IIII", bytes(uc.mem_read(
        B.RING_VA + 16 + i * 16, 16)))


def call(uc, r0, r1=0x1234, w0=0, w3=0):
    uc.mem_write(D.T.KEY_STATE, struct.pack("<I", w0))
    uc.mem_write(D.T.KEY_STATE + 0xC, struct.pack("<I", w3))
    uc.mem_write(WD, b"\xff" * 8)
    uc.mem_write(WR, b"\xff" * 8)
    uc.mem_write(MARK, b"\0" * 4)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_LR, CONT | 1)
    uc.reg_write(UC_ARM_REG_R0, r0)
    uc.reg_write(UC_ARM_REG_R1, r1)
    uc.reg_write(UC_ARM_REG_R2, 0x2222)
    uc.reg_write(UC_ARM_REG_R3, 0)
    uc.reg_write(UC_ARM_REG_PC, B.EV_TRAMP_VA | 1)
    uc.emu_start(B.EV_TRAMP_VA | 1, SENT, timeout=20_000_000,
                 count=2_000_000)
    assert uc.reg_read(UC_ARM_REG_PC) == SENT
    assert uc.reg_read(UC_ARM_REG_SP) == STACK
    mark = struct.unpack("<I", bytes(uc.mem_read(MARK, 4)))[0]
    assert mark == 1, "trampoline never returned to the continuation"
    return (struct.unpack("<II", bytes(uc.mem_read(WD, 8))),
            struct.unpack("<II", bytes(uc.mem_read(WR, 8))))


def main():
    uc = make_uc()

    # ---- menu closed: action passes with original args -----------------
    disp, ring = call(uc, 0x44, 0xAA)
    assert disp == (0x44, 0xAA) and ring == (0xFFFFFFFF, 0xFFFFFFFF)
    assert ring_count(uc) == 1 and ring_entry(uc, 0) == (0x44, 0xAA, 0, 0)
    print("closed: dispatcher called with (0x44,0xaa); recorded")

    # ---- menu open, no d-pad bit: action passes ------------------------
    reset_state(uc, flags=3, latch=0)
    uc.mem_write(B.RING_VA, b"\0" * B.RING_BYTES)
    disp, ring = call(uc, 0x44, 0xAA, w0=0)
    assert disp == (0x44, 0xAA)
    print("open + no key: passes")

    # ---- menu open with d-pad down: action dropped ---------------------
    disp, ring = call(uc, 0x44, 0xAA, w0=0x8)
    assert disp == (0xFFFFFFFF, 0xFFFFFFFF)
    assert ring_count(uc) == 2
    assert ring_entry(uc, 1) == (0x44, 0xAA, 0x8, 0)
    print("open + Down held: dropped, recorded with ks word0/word3")

    # ---- SET also dropped; MENU/DISP/AF-AE not -------------------------
    for w0, want in ((0x20, False), (0x1, False), (0x2, False),
                     (0x4, False), (0x10, True), (0x40, True), (0x400, True)):
        disp, ring = call(uc, 0x44, 0, w0=w0)
        passed = disp != (0xFFFFFFFF, 0xFFFFFFFF)
        assert passed == want, (hex(w0), disp)
    print("mask: left/right/up/down/SET dropped; MENU/DISP/AF-AE pass")

    # ---- latch: one dispatcher action dropped, then cleared ------------
    reset_state(uc, flags=2, latch=1)
    disp, ring = call(uc, 0x01, 0, w0=0x1)
    assert disp == (0xFFFFFFFF, 0xFFFFFFFF)
    assert st(uc, D.S_DROP) == 0
    disp, ring = call(uc, 0x01, 0, w0=0x1)
    assert disp == (0x01, 0)
    print("latch: first action after close dropped, latch cleared")

    # ---- stale ring hook (r0 >= 0x60) goes to the writer --------------
    reset_state(uc, flags=3, latch=0)
    before = ring_count(uc)
    disp, ring = call(uc, 0x100, 0x47F0047F)
    assert disp == (0xFFFFFFFF, 0xFFFFFFFF)
    assert ring == (0x100, 0x47F0047F)
    assert ring_count(uc) == before, "ring calls must not be recorded"
    print("stale old hook (0x100): forwarded to the ring writer, not recorded")

    # ---- ring cap ------------------------------------------------------
    uc.mem_write(B.RING_VA + 4, struct.pack("<I", B.RING_ENTRIES))
    disp, ring = call(uc, 0x44, 0xAA)
    assert ring_count(uc) == B.RING_ENTRIES
    print("ring cap: no wraparound past %d entries" % B.RING_ENTRIES)

    print("MENU TEXT LUT SWALLOW SIM PASS")


if __name__ == "__main__":
    main()
