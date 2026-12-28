#!/usr/bin/env python3
"""Unicorn test of selector v2: live site1 hook + still/JPEG hook.

Runs the real wrapper/installer, then the real site1 trampoline with the live
section and the real still trampoline with a different still section. Both
must receive the packed table and call the original commit with r0-r3 intact.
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
import g95_lut_selector2_build as B                              # noqa: E402
import g95_lut_selector_build as S                               # noqa: E402

PLUGIN = B.OUT
LUT_PATH = os.path.join(BASE, "archive/experiments/lut_select/G95LUT.BIN")
SENT1 = 0x90000000
SENT2 = 0x8405D000
STACK = 0x90001000
ORIG_MAGIC = 0x90000104
R0_SENT = 0x90000108
R123_SENT = 0x9000010C

BANK_STEP = 0x210C
LIVE = 0x075549B8 + 0x14E4
STILL = 0x075549B8 + BANK_STEP + 0x14E4

SEL_BL = S.assemble([f"bl #{S.TRAMP_VA:#x}"], S.HOOK_VA, "site1")
STILL_BL = S.assemble([f"b.w #{B.STILL_TRAMP_VA:#x}"], B.STILL_HOOK_VA,
                      "still")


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


def crc_table_bytes() -> bytes:
    out = bytearray()
    for i in range(256):
        c = i
        for _ in range(8):
            c = (c >> 1) ^ 0xEDB88320 if c & 1 else c >> 1
        out += struct.pack("<I", c)
    return bytes(out)


def make_uc(lut: bytes):
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((0x84000000, 0x100000), (0x84100000, 0x100000),
                       (0x84200000, 0x100000), (0x84340000, 0x10000),
                       (0x847C0000, 0x10000), (0x847D0000, 0x20000),
                       (0x07550000, 0x20000), (0x06390000, 0x10000),
                       (0x90000000, 0x2000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    blob = open(PLUGIN, "rb").read()
    assert blob[:4] == b"G95P"
    uc.mem_write(B.PLUGIN_LOAD, blob)
    uc.mem_write(S.HOOK_VA, struct.pack("<I", S.HOOK_ORIG))
    uc.mem_write(B.STILL_HOOK_VA, struct.pack("<I", B.STILL_HOOK_ORIG))
    uc.mem_write(S.ORIG_RT, S.assemble([
        "push {r4, lr}",
        *S.mm("r4", R0_SENT), "str r0, [r4]",
        *S.mm("r4", R123_SENT),
        "str r0, [r4]", "str r1, [r4, #4]",
        "str r2, [r4, #8]", "str r3, [r4, #12]",
        *S.mm("r4", ORIG_MAGIC), "movs r3, #0x5a", "str r3, [r4]",
        "pop {r4, lr}", "bx lr",
    ], S.ORIG_RT, "orig"))
    arm_bx = S.assemble_arm("bx lr", 0x84340000, "arm")
    for addr in (S.DCACHE, S.DCACHE_CLEAN, S.ICACHE):
        uc.mem_write(addr, arm_bx)
    uc.mem_write(S.HELPER_VA, S.assemble_arm("bx lr", S.HELPER_VA, "helper"))
    uc.mem_write(S.CRC_TABLE, crc_table_bytes())
    uc.mem_write(LIVE, b"\xaa" * 0xB78)
    uc.mem_write(LIVE, bytes([3, 0, 0, 0]))
    uc.mem_write(STILL, b"\xaa" * 0xB78)
    uc.mem_write(STILL, bytes([4, 0, 0, 0]))
    uc.mem_write(SENT1, b"\x00\xbf\x00\xbf")
    uc.mem_write(SENT2, b"\x00\xbf\x00\xbf")

    state = {"lut": lut, "cur": "", "pos": 0, "handle": 0, "log": bytearray()}
    lut_path = S.PATH_LUT.rstrip(b"\0").decode("latin1")
    log_path = S.PATH_LOG.rstrip(b"\0").decode("latin1")

    def fs_parse(uc, addr, size, _):
        state["cur"] = cstr(uc, uc.reg_read(UC_ARM_REG_R0))
        uc.mem_write(uc.reg_read(UC_ARM_REG_R1), b"\0\0\0\0")
        uc.mem_write(uc.reg_read(UC_ARM_REG_R2), b"\0\0\0\0")
        uc.reg_write(UC_ARM_REG_R0, 0)
        ret(uc)

    def fs_open(uc, addr, size, _):
        cur = state["cur"]
        mode = uc.reg_read(UC_ARM_REG_R3)
        if cur == lut_path and mode == 2:
            state["handle"] = 1
            state["pos"] = 0
            uc.mem_write(uc.reg_read(UC_ARM_REG_R1), struct.pack("<I", 1))
            uc.reg_write(UC_ARM_REG_R0, 0)
        elif cur == log_path and mode == 1:
            state["handle"] = 2
            state["log"] = bytearray()
            uc.mem_write(uc.reg_read(UC_ARM_REG_R1), struct.pack("<I", 2))
            uc.reg_write(UC_ARM_REG_R0, 0)
        else:
            uc.reg_write(UC_ARM_REG_R0, 1)
        ret(uc)

    def fs_read(uc, addr, size, _):
        n = uc.reg_read(UC_ARM_REG_R2)
        pos = state["pos"]
        if state["handle"] == 1:
            count = min(n, len(state["lut"]) - pos)
            uc.mem_write(uc.reg_read(UC_ARM_REG_R1),
                         state["lut"][pos:pos + count])
            uc.mem_write(uc.reg_read(UC_ARM_REG_R3),
                         struct.pack("<I", count))
            state["pos"] = pos + count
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

    for addr, fn in ((S.FS_PARSE, fs_parse), (S.FS_OPEN, fs_open),
                     (S.FS_READ, fs_read), (S.FS_WRITE, fs_write),
                     (S.FS_CLOSE, fs_ok), (S.FS_FLUSH, fs_ok)):
        uc.hook_add(UC_HOOK_CODE, fn, begin=addr, end=addr)
    return uc, state


def run_install(uc):
    uc.reg_write(UC_ARM_REG_LR, SENT1 | 1)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.emu_start(B.WRAP_VA | 1, SENT1, timeout=20_000_000,
                 count=5_000_000)


def run_hook(uc, hook_va: int, section: int):
    uc.reg_write(UC_ARM_REG_LR, SENT2 | 1)
    uc.reg_write(UC_ARM_REG_R0, section)
    uc.reg_write(UC_ARM_REG_R1, 0x11111111)
    uc.reg_write(UC_ARM_REG_R2, 0x22222222)
    uc.reg_write(UC_ARM_REG_R3, 0x33333333)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.emu_start(hook_va | 1, SENT2, timeout=5_000_000, count=500_000)


def slot(uc, addr: int):
    return struct.unpack("<I", bytes(uc.mem_read(addr, 4)))[0]


def check_section(uc, section: int, lut: bytes):
    sec = bytes(uc.mem_read(section, 0xB78))
    assert sec[0xC:0xC + 2916] == lut[0x20:], hex(section)
    assert sec[4] == S.LUT_FLAGS and struct.unpack_from("<I", sec, 8)[0] == 7
    assert sec[0xB70:0xB78].hex() == "0100004c0058334c"
    assert slot(uc, ORIG_MAGIC) == 0x5A
    assert struct.unpack("<I", uc.mem_read(R0_SENT, 4))[0] == section
    assert struct.unpack("<IIII", uc.mem_read(R123_SENT, 16)) == (
        section, 0x11111111, 0x22222222, 0x33333333)


def main():
    lut = open(LUT_PATH, "rb").read()
    assert len(lut) == 2948
    uc, st = make_uc(lut)
    run_install(uc)
    assert bytes(uc.mem_read(S.HOOK_VA, 4)) == SEL_BL
    assert bytes(uc.mem_read(B.STILL_HOOK_VA, 4)) == STILL_BL
    assert bytes(uc.mem_read(S.TRAMP_VA, len(
        open(PLUGIN, "rb").read()[S.TRAMP_OFF:S.TRAMP_OFF + 0x14]))) == \
        open(PLUGIN, "rb").read()[S.TRAMP_OFF:S.TRAMP_OFF + 0x14]
    assert bytes(uc.mem_read(B.STILL_TRAMP_VA, 0x14)) == \
        open(PLUGIN, "rb").read()[B.STILL_TRAMP_OFF:
                                 B.STILL_TRAMP_OFF + 0x14]
    assert b"\nST:A5\n" in bytes(st["log"]), st["log"]
    print("install: live+still hooks, trampolines, log A5")

    # Live hook path: BL at 0x8405C506 -> trampoline -> ORIG_RT returns to
    # the instruction after the hook. Put a branch-to-SENT2 there.
    uc.mem_write(S.HOOK_VA + 4, S.assemble(
        [f"b.w #{SENT2:#x}"], S.HOOK_VA + 4, "live sentinel"))
    run_hook(uc, S.HOOK_VA, LIVE)
    check_section(uc, LIVE, lut)
    assert slot(uc, S.COUNT_SLOT) == 1
    print("live hook: table applied to live section, returns after hook, r0-r3 intact")

    # Still hook path: the original is a tail branch; the replacement must be
    # a BRANCH so the caller's LR is preserved and ORIG_RT returns to SENT2.
    assert bytes(uc.mem_read(B.STILL_HOOK_VA, 4)) == STILL_BL
    run_hook(uc, B.STILL_HOOK_VA, STILL)
    check_section(uc, STILL, lut)
    assert slot(uc, S.COUNT_SLOT) == 2
    print("still hook: branch -> same table on still section, caller LR intact")
    print("SELECTOR V2 SIM PASS")


if __name__ == "__main__":
    main()
