#!/usr/bin/env python3
"""Unicorn test of the G95 RAM snapshot plugin.

Verifies the real installer writes G95RAM0/1.BIN with the right header/data,
the press/release hook sets armed/req/guard correctly, and a second load
writes the next snapshot without reinstalling the hook.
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
sys.path.insert(0, BASE + "/g95-tools")
import g95_ram_snapshot_build as B                                # noqa: E402

PLUGIN = B.OUT
SENT1 = 0x90000000
SENT2 = 0x90000010
EVENT = 0x90000200
STACK = 0x847DE000
NEW_BL = B.S.assemble([f"bl #{B.TRAMP_VA:#x}"], B.HOOK_VA, "hook")

REGIONS = [
    (B.R0_ADDR, bytes((i * 7 + 1) & 0xFF for i in range(B.R0_SIZE))),
    (B.R1_ADDR, bytes((i * 11 + 3) & 0xFF for i in range(B.R1_SIZE))),
    (B.R2_ADDR, bytes((i * 13 + 5) & 0xFF for i in range(B.R2_SIZE))),
]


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
                       (0x84200000, 0x100000), (0x84340000, 0x10000),
                       (0x847C0000, 0x10000), (0x847D0000, 0x20000),
                       (0x847F0000, 0x10000), (0x06390000, 0x10000),
                       (0x04970000, 0x100000), (0x05E00000, 0x400000),
                       (0x06C00000, 0x30000), (0x90000000, 0x1000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    blob = open(PLUGIN, "rb").read()
    assert blob[:4] == b"G95P"
    uc.mem_write(B.PLUGIN_LOAD, blob)
    uc.mem_write(B.HOOK_VA, struct.pack("<I", B.HOOK_ORIG_WORD))
    uc.mem_write(B.GUARD_VA, struct.pack("<I", 0x600D0001))
    for addr, data in REGIONS:
        uc.mem_write(addr, data)
    arm_bx = B.S.assemble_arm("bx lr", 0x84340000, "arm")
    uc.mem_write(B.DCACHE_CLEAN, arm_bx)
    uc.mem_write(B.HELPER_VA, B.S.assemble_arm("bx lr", B.HELPER_VA, "helper"))

    state = {"cur": "", "file": bytearray(), "path": "", "files": {}}

    def fs_parse(uc, addr, size, _):
        state["cur"] = cstr(uc, uc.reg_read(UC_ARM_REG_R0))
        uc.mem_write(uc.reg_read(UC_ARM_REG_R1), b"\0\0\0\0")
        uc.mem_write(uc.reg_read(UC_ARM_REG_R2), b"\0\0\0\0")
        uc.reg_write(UC_ARM_REG_R0, 0)
        ret(uc)

    def fs_open(uc, addr, size, _):
        mode = uc.reg_read(UC_ARM_REG_R3)
        if mode == 1 and state["cur"].startswith("A:\\G95RAM"):
            state["path"] = state["cur"]
            state["file"] = bytearray()
            uc.mem_write(uc.reg_read(UC_ARM_REG_R1), struct.pack("<I", 1))
            uc.reg_write(UC_ARM_REG_R0, 0)
        else:
            uc.reg_write(UC_ARM_REG_R0, 1)
        ret(uc)

    def fs_write(uc, addr, size, _):
        n = uc.reg_read(UC_ARM_REG_R2)
        state["file"] += bytes(uc.mem_read(uc.reg_read(UC_ARM_REG_R1), n))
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
    uc.emu_start(B.INST_VA | 1, SENT1, timeout=30_000_000, count=20_000_000)


def run_hook(uc, evt_type: int):
    uc.mem_write(EVENT + 8, struct.pack("<I", evt_type))
    uc.mem_write(STACK + 0x14, struct.pack("<I", EVENT))
    uc.reg_write(UC_ARM_REG_LR, SENT2 | 1)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_R0, 0x79)
    uc.reg_write(UC_ARM_REG_R1, 0x11111111)
    uc.reg_write(UC_ARM_REG_R2, 0x22222222)
    uc.reg_write(UC_ARM_REG_R3, 0x33333333)
    uc.emu_start(B.TRAMP_VA | 1, SENT2, timeout=5_000_000, count=500_000)
    return (uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1),
            uc.reg_read(UC_ARM_REG_R2), uc.reg_read(UC_ARM_REG_R3))


def slot(uc, addr):
    return struct.unpack("<I", bytes(uc.mem_read(addr, 4)))[0]


def check_snap(raw: bytes, seq: int):
    assert len(raw) == 0x40 + B.R0_SIZE + B.R1_SIZE + B.R2_SIZE, len(raw)
    magic, s, count, hsize = struct.unpack_from("<4sIII", raw, 0)
    assert magic == b"G95R" and s == seq and count == 3 and hsize == 0x40, (
        magic, s, count, hsize)
    regs = struct.unpack_from("<6I", raw, 0x10)
    assert regs == (B.R0_ADDR, B.R0_SIZE, B.R1_ADDR, B.R1_SIZE,
                    B.R2_ADDR, B.R2_SIZE), [hex(x) for x in regs]
    assert raw[0x28:0x40] == b"\0" * 0x18
    data = raw[0x40:]
    assert data == REGIONS[0][1] + REGIONS[1][1] + REGIONS[2][1]


def main():
    uc, st = make_uc()

    # First load: snapshot 0 + hook install.
    run_install(uc)
    assert st["path"] == "A:\\G95RAM0.BIN", st["path"]
    check_snap(bytes(st["file"]), 0)
    st["files"][st["path"]] = bytes(st["file"])
    assert bytes(uc.mem_read(B.HOOK_VA, 4)) == NEW_BL
    assert slot(uc, B.SNAP_INIT) == 1
    assert slot(uc, B.SNAP_SEQ) == 1
    assert slot(uc, B.SNAP_ARMED) == 0
    assert slot(uc, B.SNAP_REQ) == 0
    assert slot(uc, B.GUARD_VA) == 0x600D0001
    print("first load: G95RAM0.BIN header/data OK, hook installed, seq=1")

    if B.SIMPLE:
        run_hook(uc, B.PRESS_TYPE)
        assert slot(uc, B.SNAP_REQ) == 1
        assert slot(uc, B.GUARD_VA) == 0
        uc.mem_write(B.GUARD_VA, struct.pack("<I", 0x600D0001))
        run_install(uc)
        assert st["path"] == "A:\\G95RAM1.BIN", st["path"]
        check_snap(bytes(st["file"]), 1)
        assert slot(uc, B.SNAP_SEQ) == 2
        assert slot(uc, B.SNAP_REQ) == 0
        run_hook(uc, B.PRESS_TYPE)
        assert slot(uc, B.SNAP_REQ) == 1
        assert slot(uc, B.GUARD_VA) == 0
        uc.mem_write(B.GUARD_VA, struct.pack("<I", 0x600D0001))
        run_install(uc)
        assert st["path"] == "A:\\G95RAM2.BIN", st["path"]
        check_snap(bytes(st["file"]), 2)
        assert slot(uc, B.SNAP_SEQ) == 3
        assert slot(uc, B.SNAP_REQ) == 0
        assert bytes(uc.mem_read(B.HOOK_VA, 4)) == NEW_BL
        print("simple trigger: G95RAM1/2 without release, req cleared")
        print("RAM SNAPSHOT SIM PASS")
        return

    # Release arms; press requests a snapshot and clears the guard.
    r = run_hook(uc, B.RELEASE_TYPE)
    assert r == (0x79, EVENT, 0x14, 0x33333333), [hex(x) for x in r]
    assert slot(uc, B.SNAP_ARMED) == 1
    assert slot(uc, B.SNAP_REQ) == 0
    assert slot(uc, B.GUARD_VA) == 0x600D0001
    r = run_hook(uc, B.PRESS_TYPE)
    assert r == (0x79, EVENT, 0x14, 0x33333333)
    assert slot(uc, B.SNAP_ARMED) == 0
    assert slot(uc, B.SNAP_REQ) == 1
    assert slot(uc, B.GUARD_VA) == 0
    print("hook: release arms, press sets req=1/guard=0, r1/r2 restored")

    # Second load: snapshot 1, req cleared, hook idempotent.
    uc.mem_write(B.GUARD_VA, struct.pack("<I", 0x600D0001))
    run_install(uc)
    assert st["path"] == "A:\\G95RAM1.BIN", st["path"]
    check_snap(bytes(st["file"]), 1)
    st["files"][st["path"]] = bytes(st["file"])
    assert slot(uc, B.SNAP_SEQ) == 2
    assert slot(uc, B.SNAP_REQ) == 0
    assert slot(uc, B.GUARD_VA) == 0x600D0001
    assert bytes(uc.mem_read(B.HOOK_VA, 4)) == NEW_BL
    print("second load: G95RAM1.BIN header/data OK, seq=2, req=0")

    # Press while disarmed does nothing.
    run_hook(uc, B.PRESS_TYPE)
    assert slot(uc, B.SNAP_REQ) == 0
    assert slot(uc, B.GUARD_VA) == 0x600D0001
    print("disarmed press: no request/guard change")

    # Release + press requests snapshot 2.
    run_hook(uc, B.RELEASE_TYPE)
    run_hook(uc, B.PRESS_TYPE)
    assert slot(uc, B.SNAP_REQ) == 1 and slot(uc, B.GUARD_VA) == 0
    print("rearmed press: req=1/guard=0")

    print("RAM SNAPSHOT SIM PASS")


if __name__ == "__main__":
    main()
