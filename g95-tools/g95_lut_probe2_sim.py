#!/usr/bin/env python3
"""Unicorn verification of LUT probe v2 (hook + SD log)."""
from __future__ import annotations

import os
import struct
import sys
import zlib

from keystone import Ks, KS_ARCH_ARM, KS_MODE_THUMB
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_PROT_ALL
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R3, UC_ARM_REG_LR, UC_ARM_REG_SP)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(BASE, "archive/experiments/lut_probe2/G95LDR.BIN")
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_lut_probe2_build as B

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
REC = B.REC_VA
PARSE = 0x841FF534
OPEN = 0x84168268
WRITE = 0x84168552
CLOSE = 0x8416839E

SENT1 = 0x90000000
SENT2 = 0x90000010
CAP = 0x90000300           # parse/open/write/close flags + args
FLUSH_MAGIC = 0x90000100
ORIG_MAGIC = 0x90000104


def asm(src, addr):
    ks = Ks(KS_ARCH_ARM, KS_MODE_THUMB)
    enc, _ = ks.asm(src, addr)
    return bytes(enc)


def main():
    blob = open(PLUGIN, "rb").read()
    assert blob[:4] == b"G95P"
    ver, hsz, fsz, ent, load, crc, api, flags = struct.unpack_from("<HHIIIIII", blob, 4)
    print(f"header v{ver} size={fsz:#x} entry={ent:#x} load={load:#x} crc={crc:#x}")
    assert fsz == len(blob) and load == PLUGIN_LOAD and ent == hsz
    c = bytearray(blob); struct.pack_into("<I", c, 0x14, 0)
    assert (zlib.crc32(bytes(c)) & 0xFFFFFFFF) == crc
    assert blob[B.PATH_OFF:B.PATH_OFF + len(B.PATH_BYTES)] == B.PATH_BYTES
    assert blob[REC - PLUGIN_LOAD:REC - PLUGIN_LOAD + 4] == bytes(4)

    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((0x84000000, 0x100000), (0x84100000, 0x100000),
                       (0x84200000, 0x100000), (0x847C0000, 0x10000),
                       (0x847D0000, 0x20000), (0x07550000, 0x10000),
                       (0x90000000, 0x1000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    uc.mem_write(PLUGIN_LOAD, blob)
    uc.mem_write(HOOK, bytes.fromhex("fff713fd"))
    # fake original image copy
    uc.mem_write(ORIG_FUNC, asm(f"""
        movw r1, #{ORIG_MAGIC & 0xffff:#x}
        movt r1, #{ORIG_MAGIC >> 16:#x}
        movs r2, #0x5a
        str r2, [r1]
        bx lr
    """, ORIG_FUNC))
    # fake flush
    uc.mem_write(FLUSH, asm(f"""
        movw r1, #{FLUSH_MAGIC & 0xffff:#x}
        movt r1, #{FLUSH_MAGIC >> 16:#x}
        movs r2, #0x77
        str r2, [r1]
        bx lr
    """, FLUSH))
    # fake FS: parse
    uc.mem_write(PARSE, asm(f"""
        movw r12, #{CAP & 0xffff:#x}
        movt r12, #{CAP >> 16:#x}
        movs r3, #1
        str r3, [r12, #0]
        movw r3, #0x1111
        str r3, [r1]
        movw r3, #0x2222
        str r3, [r2]
        movs r0, #0
        bx lr
    """, PARSE))
    # fake FS: open write
    uc.mem_write(OPEN, asm(f"""
        movw r12, #{CAP & 0xffff:#x}
        movt r12, #{CAP >> 16:#x}
        movs r3, #1
        str r3, [r12, #4]
        movw r3, #0x7777
        str r3, [r1]
        movs r0, #0
        bx lr
    """, OPEN))
    # fake FS: write
    uc.mem_write(WRITE, asm(f"""
        movw r12, #{CAP & 0xffff:#x}
        movt r12, #{CAP >> 16:#x}
        movs r0, #1
        str r0, [r12, #8]
        str r1, [r12, #0xc]
        str r2, [r12, #0x10]
        str r2, [r3]
        movs r0, #0
        bx lr
    """, WRITE))
    # fake FS: close
    uc.mem_write(CLOSE, asm(f"""
        movw r12, #{CAP & 0xffff:#x}
        movt r12, #{CAP >> 16:#x}
        movs r3, #1
        str r3, [r12, #0x14]
        movs r0, #0
        bx lr
    """, CLOSE))
    uc.mem_write(SENT1, b"\x00\xbf\x00\xbf")
    uc.mem_write(SENT2, b"\x00\xbf\x00\xbf")
    uc.mem_write(SECTION, bytes([1, 0, 0, 0]))
    uc.mem_write(COUNTER, b"\x05\x00\x00\x00")   # pretend 5 image jobs before
    uc.mem_write(UNIT, bytes([0]))

    # ---- installer run 1 ----
    uc.reg_write(UC_ARM_REG_LR, SENT1 | 1)
    uc.reg_write(UC_ARM_REG_SP, 0x847DF000)
    uc.emu_start(PLUGIN_LOAD + ent | 1, SENT1, timeout=3_000_000, count=500000)
    hook_now = bytes(uc.mem_read(HOOK, 4))
    status = struct.unpack("<I", bytes(uc.mem_read(STATUS, 4)))[0]
    rec = bytes(uc.mem_read(REC, 20))
    fc = bytes(uc.mem_read(CAP, 0x18))
    parse_f, open_f, write_f, wbuf, wlen, close_f = struct.unpack("<III III", fc)
    fm = struct.unpack("<I", bytes(uc.mem_read(FLUSH_MAGIC, 4)))[0]
    print(f"run1: hook={hook_now.hex()} status={status:#x} flush={fm:#x}")
    print(f"      FS flags parse={parse_f} open={open_f} write={write_f} close={close_f} "
          f"wbuf={wbuf:#x} wlen={wlen}")
    print(f"      rec={rec.hex()}")
    assert hook_now == bytes.fromhex("19f3e7f1")
    assert status == 0xA5
    assert (parse_f, open_f, write_f, close_f) == (1, 1, 1, 1)
    assert (wbuf, wlen) == (REC, 20)
    magic, st, cnt, unit, hookw = struct.unpack("<IIIII", rec)
    assert magic == B.MAGIC and st == 0xA5 and cnt == 5 and unit == 0
    assert hookw == B.HOOK_ORIG
    assert fm == 0x77

    # ---- installer run 2: idempotent, logs A6 ----
    uc.mem_write(CAP, b"\x00" * 0x18)
    uc.reg_write(UC_ARM_REG_LR, SENT1 | 1)
    uc.reg_write(UC_ARM_REG_SP, 0x847DF000)
    uc.emu_start(PLUGIN_LOAD + ent | 1, SENT1, timeout=3_000_000, count=500000)
    status2 = struct.unpack("<I", bytes(uc.mem_read(STATUS, 4)))[0]
    rec2 = bytes(uc.mem_read(REC, 20))
    print(f"run2: status={status2:#x} rec={rec2.hex()}")
    assert status2 == 0xA6
    assert struct.unpack("<I", rec2[4:8])[0] == 0xA6
    assert struct.unpack("<I", rec2[0x10:0x14])[0] == 0xF1E7F319

    # ---- trampoline: LUT + counter ----
    uc.reg_write(UC_ARM_REG_LR, SENT2 | 1)
    uc.reg_write(UC_ARM_REG_R0, 0x1234)
    uc.reg_write(UC_ARM_REG_R1, 0x1111)
    uc.reg_write(UC_ARM_REG_R2, 0x2222)
    uc.reg_write(UC_ARM_REG_R3, 0x3333)
    uc.reg_write(UC_ARM_REG_SP, 0x847DF000)
    uc.emu_start(TRAMP | 1, SENT2, timeout=5_000_000, count=500000)
    sec = bytes(uc.mem_read(SECTION, 0xB78))
    flags, u16, mode = sec[4], struct.unpack_from("<H", sec, 6)[0], struct.unpack_from("<I", sec, 8)[0]
    sig = sec[0xB70:0xB78].hex()
    cnt = struct.unpack("<I", bytes(uc.mem_read(COUNTER, 4)))[0]
    unit_seen = bytes(uc.mem_read(UNIT, 1))[0]
    om = struct.unpack("<I", bytes(uc.mem_read(ORIG_MAGIC, 4)))[0]
    print(f"tramp: flags={flags} u16={u16} mode={mode} sig={sig} counter={cnt} "
          f"unit={unit_seen} orig={om:#x}")
    assert (flags, u16, mode) == (5, 0, 7)
    assert sig == "0100004c0058334c"
    assert cnt == 6 and unit_seen == 1 and om == 0x5A
    lut = B.build_test_lut(swap=True)
    assert sec[0xC:0xC + len(lut)] == lut
    print("ALL CHECKS PASSED")


if __name__ == "__main__":
    main()
