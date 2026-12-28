#!/usr/bin/env python3
"""Unicorn test of the G95 UI-event diagnostic plugin.

Runs the real installer twice (first load: init ring + install hook; second
load: log the ring), then calls the real trampoline with fake events and
checks the ring, guard, and r1/r2 restore.

No camera, no SD card.
"""
from __future__ import annotations

import os
import struct
import sys

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_PROT_ALL, UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R3, UC_ARM_REG_LR, UC_ARM_REG_SP,
                               UC_ARM_REG_PC)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_ui_event_probe_build as B                              # noqa: E402

PLUGIN = B.OUT
SENT1 = 0x90000000
SENT2 = 0x90000010
EVENT = 0x90000200
STACK = 0x847DE000
NEW_BL = B.S.assemble([f"bl #{B.TRAMP_VA:#x}"], B.HOOK_VA, "hook")


def cstr(uc, addr: int) -> str:
    out = bytearray()
    for _ in range(64):
        b = uc.mem_read(addr, 1)[0]
        if b == 0:
            break
        out.append(b)
        addr += 1
    return out.decode("latin1")


def ret(uc):
    uc.reg_write(UC_ARM_REG_PC, (uc.reg_read(UC_ARM_REG_LR) | 1))


def make_uc():
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((0x84000000, 0x100000), (0x84100000, 0x100000),
                       (0x84200000, 0x100000),
                       (0x847C0000, 0x10000), (0x847D0000, 0x20000),
                       (0x847F0000, 0x10000), (0x06390000, 0x10000),
                       (0x84340000, 0x10000), (0x90000000, 0x1000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    blob = open(PLUGIN, "rb").read()
    assert blob[:4] == b"G95P"
    uc.mem_write(B.PLUGIN_LOAD, blob)
    uc.mem_write(B.HOOK_VA, struct.pack("<I", B.HOOK_ORIG_WORD))
    uc.mem_write(B.GUARD_VA, struct.pack("<I", 0x600D0001))
    arm_bx = B.S.assemble_arm("bx lr", 0x84340000, "arm")
    uc.mem_write(B.DCACHE_CLEAN, arm_bx)
    uc.mem_write(B.HELPER_VA, B.S.assemble_arm("bx lr", B.HELPER_VA, "helper"))

    state = {"cur": None, "handle": 0, "log": bytearray()}

    def fs_parse(uc, addr, size, _):
        state["cur"] = cstr(uc, uc.reg_read(UC_ARM_REG_R0))
        uc.mem_write(uc.reg_read(UC_ARM_REG_R1), b"\0\0\0\0")
        uc.mem_write(uc.reg_read(UC_ARM_REG_R2), b"\0\0\0\0")
        uc.reg_write(UC_ARM_REG_R0, 0)
        ret(uc)

    def fs_open(uc, addr, size, _):
        mode = uc.reg_read(UC_ARM_REG_R3)
        if state["cur"] == B.PATH_EVT.rstrip(b"\0").decode("latin1") and mode == 1:
            state["handle"] = 1
            uc.mem_write(uc.reg_read(UC_ARM_REG_R1), struct.pack("<I", 1))
            uc.reg_write(UC_ARM_REG_R0, 0)
        else:
            uc.reg_write(UC_ARM_REG_R0, 1)
        ret(uc)

    def fs_write(uc, addr, size, _):
        n = uc.reg_read(UC_ARM_REG_R2)
        state["log"] += bytes(uc.mem_read(uc.reg_read(UC_ARM_REG_R1), n))
        uc.mem_write(uc.reg_read(UC_ARM_REG_R3), struct.pack("<I", n))
        uc.reg_write(UC_ARM_REG_R0, 0)
        ret(uc)

    def fs_ok(uc, addr, size, _):
        uc.reg_write(UC_ARM_REG_R0, 0)
        ret(uc)

    for addr, fn in ((B.FS_PARSE, fs_parse), (B.FS_OPEN, fs_open),
                     (B.FS_WRITE, fs_write), (B.FS_CLOSE, fs_ok),
                     (B.FS_FLUSH, fs_ok)):
        uc.hook_add(UC_HOOK_CODE, fn, begin=addr, end=addr)
    return uc, state


def run_install(uc):
    uc.reg_write(UC_ARM_REG_LR, SENT1 | 1)
    uc.reg_write(UC_ARM_REG_SP, 0x847DF000)
    uc.emu_start(B.INST_VA | 1, SENT1, timeout=10_000_000, count=2_000_000)


def run_hook(uc, evt_type: int, r0=0x79):
    uc.mem_write(EVENT + 8, struct.pack("<I", evt_type))
    uc.mem_write(STACK + 0x14, struct.pack("<I", EVENT))
    uc.reg_write(UC_ARM_REG_LR, SENT2 | 1)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_R0, r0)
    uc.reg_write(UC_ARM_REG_R1, 0x11111111)
    uc.reg_write(UC_ARM_REG_R2, 0x22222222)
    uc.reg_write(UC_ARM_REG_R3, 0x33333333)
    uc.emu_start(B.TRAMP_VA | 1, SENT2, timeout=5_000_000, count=500_000)
    return (uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1),
            uc.reg_read(UC_ARM_REG_R2), uc.reg_read(UC_ARM_REG_R3))


def ring(uc):
    raw = bytes(uc.mem_read(B.RING_VA, B.RING_BYTES))
    magic, count = struct.unpack_from("<II", raw, 0)
    evs = list(struct.unpack_from("<16I", raw, 8))[:count]
    return magic, count, evs, raw


def main():
    uc, st = make_uc()

    # First load: ring invalid -> init, install hook, no log.
    run_install(uc)
    magic, count, evs, raw = ring(uc)
    assert magic == B.RING_MAGIC, hex(magic)
    assert count == 0 and evs == []
    assert bytes(uc.mem_read(B.HOOK_VA, 4)) == NEW_BL, uc.mem_read(B.HOOK_VA, 4).hex()
    assert bytes(uc.mem_read(B.TRAMP_VA, 16)) == open(PLUGIN, "rb").read()[
        B.TRAMP_OFF:B.TRAMP_OFF + 16]
    assert st["log"] == b""
    assert struct.unpack("<I", uc.mem_read(B.GUARD_VA, 4))[0] == 0x600D0001
    print("first load: ring init, hook installed, no log, guard untouched")

    # Hook two events: append type and request a reload (guard=0).
    r = run_hook(uc, 0x6D106)
    assert r == (0x79, EVENT, 0x14, 0x33333333), [hex(x) for x in r]
    assert struct.unpack("<I", uc.mem_read(B.GUARD_VA, 4))[0] == 0
    magic, count, evs, raw = ring(uc)
    assert magic == B.RING_MAGIC and count == 1 and evs == [0x6D106], (count, evs)
    r = run_hook(uc, 0x6D101)
    magic, count, evs, raw = ring(uc)
    assert count == 2 and evs == [0x6D106, 0x6D101], (count, evs)
    print("hook: two events appended, r0/r3 preserved, r1/r2 restored, guard=0")

    # Second load (simulating the next bridge call): log the 72-byte ring.
    uc.mem_write(B.GUARD_VA, struct.pack("<I", 0x600D0001))
    st["log"] = bytearray()
    run_install(uc)
    assert bytes(st["log"]) == raw, (len(st["log"]), len(raw))
    assert bytes(uc.mem_read(B.HOOK_VA, 4)) == NEW_BL
    assert struct.unpack("<I", uc.mem_read(B.GUARD_VA, 4))[0] == 0x600D0001
    print("second load: 72-byte log equals ring, hook idempotent, guard untouched")

    if B.IGNORE_TYPE != 0xFFFFFFFF:
        before = ring(uc)[3]
        r = run_hook(uc, B.IGNORE_TYPE)
        assert ring(uc)[3] == before, "ignored type changed the ring"
        assert struct.unpack("<I", uc.mem_read(B.GUARD_VA, 4))[0] == 0x600D0001
        assert r == (0x79, EVENT, 0x14, 0x33333333), [hex(x) for x in r]
        print("ignore type: no append, guard untouched, r1/r2 restored")

    # Ring-full guard: count stays 16, no overflow, hook still requests reload.
    for i in range(14):
        run_hook(uc, 0x6D102 + (i & 1))
    magic, count, evs, raw = ring(uc)
    assert count == 16, count
    run_hook(uc, 0x6D108)
    magic, count2, evs2, raw2 = ring(uc)
    assert count2 == 16 and raw2 == raw, (count2, raw2 == raw)
    assert struct.unpack("<I", uc.mem_read(B.GUARD_VA, 4))[0] == 0
    print("ring full: 16 events, no overflow, guard still requests one reload")

    print("UI EVENT PROBE SIM PASS")


if __name__ == "__main__":
    main()
