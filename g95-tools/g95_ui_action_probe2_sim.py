#!/usr/bin/env python3
"""Unicorn check of the event-only UI-action probe stub (NOVA order)."""
from __future__ import annotations

import os
import struct
import sys

from unicorn import (Uc, UcError, UC_ARCH_ARM, UC_MODE_THUMB,
                     UC_PROT_ALL, UC_HOOK_CODE)
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R3, UC_ARM_REG_LR, UC_ARM_REG_SP,
                               UC_ARM_REG_PC)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_ui_action_probe2_build as B                             # noqa: E402

STACK = 0x90000800
SENT = 0x90000010


def make_uc():
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((0x84000000, 0x200000), (0x84200000, 0x200000),
                       (0x847C0000, 0x1000), (0x847D0000, 0x1000),
                       (0x847D3000, 0x1000), (0x90000000, 0x1000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    blob = open(B.OUT, "rb").read()
    uc.mem_write(B.PLUGIN_LOAD, blob)
    uc.mem_write(B.RING_VA, struct.pack("<IIII", B.RING_MAGIC, 0, 0, 0))
    uc.mem_write(B.GUARD_VA, b"\x00\x00\x00\x00")
    uc.mem_write(B.EVENT_TARGET, b"\x70\x47")
    seen = {}

    def rec_event(uc, addr, size, _):
        seen["args"] = (uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1),
                        uc.reg_read(UC_ARM_REG_R2), uc.reg_read(UC_ARM_REG_R3))
        # The ring must still be empty when the stock dispatcher runs.
        seen["count_at_target"] = struct.unpack(
            "<I", bytes(uc.mem_read(B.RING_VA + 4, 4)))[0]
    uc.hook_add(UC_HOOK_CODE, rec_event, begin=B.EVENT_TARGET, end=B.EVENT_TARGET)
    return uc, seen


def run(uc, r0, r1, r2=0x22222222, r3=0x33333333):
    uc.reg_write(UC_ARM_REG_LR, SENT | 1)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_R0, r0)
    uc.reg_write(UC_ARM_REG_R1, r1)
    uc.reg_write(UC_ARM_REG_R2, r2)
    uc.reg_write(UC_ARM_REG_R3, r3)
    uc.emu_start(B.EVENT_VA | 1, SENT, timeout=5_000_000, count=200_000)
    return uc.reg_read(UC_ARM_REG_SP)


def ring(uc):
    return struct.unpack("<IIII", bytes(uc.mem_read(B.RING_VA, 16)))


def event_rec(uc, i):
    return struct.unpack("<II", bytes(uc.mem_read(B.RING_VA + 0x10 + i * 8, 8)))


def main() -> None:
    uc, seen = make_uc()
    assert B.RING_VA == 0x847D3000 and B.RING_VA + B.RING_BYTES <= 0x847D4000
    try:
        uc.mem_read(0x847E0000, 4)
    except UcError:
        print("regression: old 0x847E0000 unmapped; ring page 0x847D3000 mapped")
    else:
        raise AssertionError("old ring 0x847E0000 unexpectedly mapped")

    sp = run(uc, 0x44, 0x12345678)
    magic, ec, total, _ = ring(uc)
    assert magic == B.RING_MAGIC and (ec, total) == (1, 1), (ec, total)
    assert event_rec(uc, 0) == (0x44, 0x12345678), event_rec(uc, 0)
    assert seen["args"] == (0x44, 0x12345678, 0x22222222, 0x33333333), \
        [hex(x) for x in seen["args"]]
    assert seen["count_at_target"] == 0, "ring was written before the original"
    assert struct.unpack("<I", bytes(uc.mem_read(B.GUARD_VA, 4)))[0] == 0
    assert sp == STACK, hex(sp)
    print("event stub: original first, then log id/arg, guard=0, sp restored")

    uc, seen = make_uc()
    uc.mem_write(B.RING_VA, struct.pack("<IIII", B.RING_MAGIC, 16, 16, 0))
    sentinel = b"\xaa" * 8
    uc.mem_write(B.RING_VA + 0x10 + 16 * 8, sentinel)
    run(uc, 0x45, 1)
    assert ring(uc) == (B.RING_MAGIC, 16, 16, 0), ring(uc)
    assert bytes(uc.mem_read(B.RING_VA + 0x10 + 16 * 8, 8)) == sentinel
    assert seen["args"][0] == 0x45
    print("ring full: no append, no overwrite, original still called")

    uc, seen = make_uc()
    uc.mem_write(B.RING_VA, b"\0\0\0\0")
    run(uc, 0x44, 1)
    assert ring(uc) == (0, 0, 0, 0), ring(uc)
    assert seen["args"][0] == 0x44
    print("magic mismatch: no append, original still called")

    print("EVENT-ONLY PROBE STUB SIM PASS")


if __name__ == "__main__":
    main()
