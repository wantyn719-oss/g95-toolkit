#!/usr/bin/env python3
"""Offline verification of the G95 LUT probe plugin (Unicorn, Thumb-2).

Checks:
  1. Plugin header (G95P v1) + CRC32.
  2. Installer verifies the hook bytes and patches them with a BL to the
     trampoline; trampoline bytes copied; caches "flushed" (fake).
  3. Trampoline BLXes the edit stub, calls the original function, returns.
  4. Edit stub writes the LUT section (flags/mode/nodes/signature) and
     increments the diagnostic counter.
"""
from __future__ import annotations

import os
import struct
import sys

from keystone import Ks, KS_ARCH_ARM, KS_MODE_THUMB
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_PROT_ALL
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R3, UC_ARM_REG_LR, UC_ARM_REG_PC,
                               UC_ARM_REG_SP)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(BASE, "archive/experiments/lut_probe/G95LDR.BIN")

PLUGIN_LOAD = 0x847D0000
HOOK = 0x840A7B2E
ORIG_FUNC = 0x840A7558
TRAMP = 0x847C0F00
SECTION = 0x07555E9C
COUNTER = 0x847C0D88
STATUS = 0x847C0D84
UNIT = 0x847C0D8C
FLUSH = 0x8424285E
MAGIC = 0x847C0D80

SENT1 = 0x90000000
SENT2 = 0x90000010
FLUSH_MAGIC = 0x90000100
ORIG_MAGIC = 0x90000104


def asm(src, addr):
    ks = Ks(KS_ARCH_ARM, KS_MODE_THUMB)
    enc, _ = ks.asm(src, addr)
    return bytes(enc)


def main():
    blob = open(PLUGIN, "rb").read()
    assert blob[:4] == b"G95P", blob[:4]
    ver, hsz, fsz, ent, load, crc, api, flags = struct.unpack_from("<HHIIIIII", blob, 4)
    print(f"header v{ver} hsz={hsz:#x} size={fsz:#x} entry={ent:#x} load={load:#x} "
          f"api={api} flags={flags} crc={crc:#x}")
    assert fsz == len(blob) and load == PLUGIN_LOAD and ent == hsz
    c = bytearray(blob); struct.pack_into("<I", c, 0x14, 0)
    import zlib
    assert (zlib.crc32(bytes(c)) & 0xFFFFFFFF) == crc, "CRC mismatch"

    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    # memory map
    for base, size in ((0x84000000, 0x100000), (0x84100000, 0x1000),
                       (0x84200000, 0x100000), (0x847C0000, 0x10000),
                       (0x847D0000, 0x20000), (0x07550000, 0x10000),
                       (0x90000000, 0x1000), (0x80000000, 0x1000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    # plugin image
    uc.mem_write(PLUGIN_LOAD, blob)
    # stock hook bytes
    uc.mem_write(HOOK, bytes.fromhex("fff713fd"))
    # fake original function: write ORIG_MAGIC then return
    orig = asm(f"""
        movw r1, #{ORIG_MAGIC & 0xffff:#x}
        movt r1, #{ORIG_MAGIC >> 16:#x}
        movs r2, #0x5a
        str r2, [r1]
        bx lr
    """, ORIG_FUNC)
    uc.mem_write(ORIG_FUNC, orig)
    # fake cache flush: write FLUSH_MAGIC then return
    flush = asm(f"""
        movw r1, #{FLUSH_MAGIC & 0xffff:#x}
        movt r1, #{FLUSH_MAGIC >> 16:#x}
        movs r2, #0x77
        str r2, [r1]
        bx lr
    """, FLUSH)
    uc.mem_write(FLUSH, flush)
    # stub in memory: sentinel code at return addresses
    uc.mem_write(SENT1, b"\x00\xbf\x00\xbf")  # nop;nop (will stop by until)
    uc.mem_write(SENT2, b"\x00\xbf\x00\xbf")
    # preset section unit byte and counter
    uc.mem_write(SECTION, bytes([1, 0, 0, 0]))
    uc.mem_write(COUNTER, b"\x00\x00\x00\x00")

    # ---- run installer ----
    uc.reg_write(UC_ARM_REG_LR, SENT1 | 1)
    uc.reg_write(UC_ARM_REG_SP, 0x847DF000)
    uc.emu_start(PLUGIN_LOAD + ent | 1, SENT1, timeout=2_000_000, count=200000)
    hook_now = bytes(uc.mem_read(HOOK, 4))
    status = struct.unpack("<I", bytes(uc.mem_read(STATUS, 4)))[0]
    magic = struct.unpack("<I", bytes(uc.mem_read(MAGIC, 4)))[0]
    tramp = bytes(uc.mem_read(TRAMP, 8))
    fm = struct.unpack("<I", bytes(uc.mem_read(FLUSH_MAGIC, 4)))[0]
    print(f"installer: hook={hook_now.hex()} status={status:#x} magic={magic:#x} "
          f"tramp={tramp.hex()} flush={fm:#x}")
    assert hook_now == bytes.fromhex("19f3e7f1"), hook_now.hex()
    assert status == 0xA5
    assert magic == 0x54314C55
    assert fm == 0x77

    # ---- run installer a SECOND time: must be idempotent (status 0xA6) ----
    uc.reg_write(UC_ARM_REG_LR, SENT1 | 1)
    uc.reg_write(UC_ARM_REG_SP, 0x847DF000)
    uc.emu_start(PLUGIN_LOAD + ent | 1, SENT1, timeout=2_000_000, count=200000)
    status2 = struct.unpack("<I", bytes(uc.mem_read(STATUS, 4)))[0]
    hook2 = bytes(uc.mem_read(HOOK, 4))
    print(f"second install: hook={hook2.hex()} status={status2:#x}")
    assert status2 == 0xA6 and hook2 == bytes.fromhex("19f3e7f1")

    # ---- run trampoline as the hook would ----
    # It expects to be entered via BL, so LR = return address into caller (SENT2)
    uc.reg_write(UC_ARM_REG_LR, SENT2 | 1)
    uc.reg_write(UC_ARM_REG_R0, 0x12345678)
    uc.reg_write(UC_ARM_REG_R1, 0x11111111)
    uc.reg_write(UC_ARM_REG_R2, 0x22222222)
    uc.reg_write(UC_ARM_REG_R3, 0x33333333)
    uc.reg_write(UC_ARM_REG_SP, 0x847DF000)
    uc.emu_start(TRAMP | 1, SENT2, timeout=5_000_000, count=500000)
    sec = bytes(uc.mem_read(SECTION, 0xB78))
    flags = sec[4]
    u16 = struct.unpack_from("<H", sec, 6)[0]
    mode = struct.unpack_from("<I", sec, 8)[0]
    sig = sec[0xB70:0xB78].hex()
    cnt = struct.unpack("<I", bytes(uc.mem_read(COUNTER, 4)))[0]
    unit = bytes(uc.mem_read(UNIT, 1))[0]
    om = struct.unpack("<I", bytes(uc.mem_read(ORIG_MAGIC, 4)))[0]
    print(f"trampoline: flags={flags} u16={u16} mode={mode} sig={sig} "
          f"counter={cnt} unit={unit} orig={om:#x}")
    assert (flags, u16, mode) == (5, 0, 7)
    assert sig == "0100004c0058334c", sig
    assert cnt == 1
    assert unit == 1
    assert om == 0x5A

    # compare nodes against the source LUT
    sys.path.insert(0, os.path.join(BASE, "g95-tools"))
    import g95_lut_probe_build as B
    lut = B.build_test_lut(swap=True)
    assert sec[0xC:0xC + len(lut)] == lut, "node data mismatch"
    print("NODES OK:", len(lut), "bytes")

    # verify node count and a couple of known swapped entries
    n0 = struct.unpack_from("<HH", sec, 0xC)
    print("first node", n0)
    print("ALL CHECKS PASSED")


if __name__ == "__main__":
    main()
