#!/usr/bin/env python3
"""Unicorn check of the G95 UI-action/physical-state probe stubs.

Covers the event stub, the state stub, ring-full/magic-mismatch guards, and
argument preservation for the original callee. No camera, no SD card.
"""
from __future__ import annotations

import os
import struct
import sys

from unicorn import (Uc, UcError, UC_ARCH_ARM, UC_MODE_THUMB,
                     UC_PROT_ALL, UC_HOOK_CODE)
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_LR,
                               UC_ARM_REG_SP, UC_ARM_REG_PC)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_ui_action_probe_build as B                              # noqa: E402

STACK = 0x90000800
SENT = 0x90000010
STATE_BUF = 0x90000200
STATE_PAT = bytes((i * 7 + 3) & 0xFF for i in range(B.STATE_BYTES))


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
    uc.mem_write(STATE_BUF, STATE_PAT)
    # Fake original callees: bx lr, and a hook records the incoming registers.
    uc.mem_write(B.EVENT_TARGET, b"\x70\x47")
    uc.mem_write(B.STATE_TARGET, b"\x70\x47")
    seen = {}

    def rec_event(uc, addr, size, _):
        seen["event"] = (uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1),
                         uc.reg_read(UC_ARM_REG_R2), uc.reg_read(UC_ARM_REG_R3))
    def rec_state(uc, addr, size, _):
        seen["state"] = (uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1),
                         uc.reg_read(UC_ARM_REG_R2), uc.reg_read(UC_ARM_REG_R3))
    uc.hook_add(UC_HOOK_CODE, rec_event, begin=B.EVENT_TARGET, end=B.EVENT_TARGET)
    uc.hook_add(UC_HOOK_CODE, rec_state, begin=B.STATE_TARGET, end=B.STATE_TARGET)
    return uc, seen


def run(uc, entry, r0, r1, r2=0x22222222, r3=0x33333333):
    uc.reg_write(UC_ARM_REG_LR, SENT | 1)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_R0, r0)
    uc.reg_write(UC_ARM_REG_R1, r1)
    uc.reg_write(UC_ARM_REG_R2, r2)
    uc.reg_write(UC_ARM_REG_R3, r3)
    uc.emu_start(entry | 1, SENT, timeout=5_000_000, count=200_000)
    return uc.reg_read(UC_ARM_REG_SP)


def ring(uc):
    raw = bytes(uc.mem_read(B.RING_VA, 16))
    return struct.unpack("<IIII", raw)


def event_rec(uc, i):
    return struct.unpack("<II", bytes(uc.mem_read(
        B.RING_VA + 0x10 + i * 8, 8)))


def state_rec(uc, i):
    off = B.RING_VA + 0x210 + i * B.STATE_REC
    seq = struct.unpack("<I", bytes(uc.mem_read(off, 4)))[0]
    data = bytes(uc.mem_read(off + 4, B.STATE_BYTES))
    return seq, data


def main() -> None:
    uc, seen = make_uc()
    # Regression for the 2026-12-11 freeze: the old ring address 0x847E0000
    # is outside the first mapped plugin page for this 0x700-byte image.
    assert B.RING_VA == 0x847D3000 and B.RING_VA + B.RING_WRITE_BYTES <= 0x847D4000
    try:
        uc.mem_read(0x847E0000, 4)
    except UcError:
        print("regression: ring 0x847D3000 mapped; old 0x847E0000 unmapped")
    else:
        raise AssertionError("old ring 0x847E0000 unexpectedly mapped")

    # 1. event stub: log id/arg, preserve r0-r3 for the original, clear guard.
    sp = run(uc, B.EVENT_VA, 0x44, 0x12345678)
    magic, ec, sc, total = ring(uc)
    assert magic == B.RING_MAGIC and (ec, sc, total) == (1, 0, 1), (ec, sc, total)
    assert event_rec(uc, 0) == (0x44, 0x12345678), event_rec(uc, 0)
    assert seen["event"] == (0x44, 0x12345678, 0x22222222, 0x33333333), \
        [hex(x) for x in seen["event"]]
    assert struct.unpack("<I", bytes(uc.mem_read(B.GUARD_VA, 4)))[0] == 0
    assert sp == STACK, hex(sp)
    print("event stub: id/arg logged, original args preserved, guard=0, sp restored")

    # 2. state stub: copy 0x54 bytes, log seq, preserve r0-r3, clear guard.
    sp = run(uc, B.STATE_VA, STATE_BUF, 0x99)
    magic, ec, sc, total = ring(uc)
    assert (ec, sc, total) == (1, 1, 2), (ec, sc, total)
    seq, data = state_rec(uc, 0)
    assert seq == 0 and data == STATE_PAT, (seq, data[:8])
    assert seen["state"] == (STATE_BUF, 0x99, 0x22222222, 0x33333333), \
        [hex(x) for x in seen["state"]]
    assert struct.unpack("<I", bytes(uc.mem_read(B.GUARD_VA, 4)))[0] == 0
    assert sp == STACK, hex(sp)
    print("state stub: 0x54 bytes copied, original args preserved, guard=0")

    # 3. ring full: event count stays 64, original still called, no overwrite.
    uc, seen = make_uc()
    uc.mem_write(B.RING_VA, struct.pack("<IIII", B.RING_MAGIC, 64, 0, 64))
    sentinel = b"\xaa" * 8
    uc.mem_write(B.RING_VA + 0x10 + 64 * 8, sentinel)
    run(uc, B.EVENT_VA, 0x45, 1)
    assert ring(uc) == (B.RING_MAGIC, 64, 0, 64), ring(uc)
    assert bytes(uc.mem_read(B.RING_VA + 0x10 + 64 * 8, 8)) == sentinel
    assert seen["event"][0] == 0x45
    print("event full: no append, no overwrite, original still called")

    # 4. magic mismatch: no append, original still called.
    uc, seen = make_uc()
    uc.mem_write(B.RING_VA, struct.pack("<IIII", 0, 0, 0, 0))
    run(uc, B.EVENT_VA, 0x44, 1)
    assert ring(uc) == (0, 0, 0, 0), ring(uc)
    assert seen["event"][0] == 0x44
    print("event magic mismatch: no append, original still called")

    # 5. state ring full: no copy, original still called.
    uc, seen = make_uc()
    uc.mem_write(B.RING_VA, struct.pack("<IIII", B.RING_MAGIC, 0, B.STATE_MAX_COUNT, B.STATE_MAX_COUNT))
    run(uc, B.STATE_VA, STATE_BUF, 0x99)
    assert ring(uc) == (B.RING_MAGIC, 0, B.STATE_MAX_COUNT, B.STATE_MAX_COUNT), ring(uc)
    assert seen["state"][0] == STATE_BUF
    print("state full: no copy, original still called")

    print("UI ACTION PROBE STUB SIM PASS")


if __name__ == "__main__":
    main()
