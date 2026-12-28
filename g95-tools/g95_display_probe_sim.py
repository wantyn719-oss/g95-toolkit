#!/usr/bin/env python3
"""Unicorn check of the read-only display probe.

Fills the fixed G95 display/plane addresses with patterns, stubs the FS calls,
runs the plugin entry, and checks that A:\\G95DSP.BIN would contain exactly the
expected 0x240-byte dump. Also checks the bad-DMP-pointer path.
"""
from __future__ import annotations

import os
import struct
import sys

from unicorn import (Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_MODE_THUMB,
                     UC_PROT_ALL, UC_HOOK_CODE)
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_SP)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_display_probe_build as B                               # noqa: E402

STACK = 0x90000800
SENT = 0x90000010
DMP = 0x07000000

FS_ADDRS = [B.FS_PARSE, B.FS_OPEN, B.FS_WRITE, B.FS_CLOSE, B.FS_FLUSH]


def pat(n, seed):
    return bytes(((seed + i * 7) & 0xFF) for i in range(n))


def make_uc(dmp_ptr):
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    # Program runtime (FS/cache helpers), plugin, probe buffer, fixed tables.
    for base, size in ((0x83E80000, 0x00600000),
                       (0x847D0000, 0x2000),
                       (0x06390000, 0x10000),
                       (0x07E60000, 0x10000),
                       (0x07F90000, 0x10000),
                       (0x05F90000, 0x10000),
                       (0x05EC0000, 0x10000),
                       (0xD0000000, 0x200000),
                       (DMP, 0x1000),
                       (0x90000000, 0x1000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    uc.mem_write(B.PLUGIN_LOAD, open(B.OUT, "rb").read())
    # Fixed table patterns.
    uc.mem_write(B.UI_STATE, pat(B.UI_LEN, 0x10))
    ui = bytearray(pat(B.UI_LEN, 0x10))
    struct.pack_into("<I", ui, 0x1C, dmp_ptr)
    uc.mem_write(B.UI_STATE, bytes(ui))
    uc.mem_write(DMP, pat(B.DMP_LEN, 0x40))
    uc.mem_write(B.PLANE_TBL, pat(B.PLANE_LEN, 0x80))
    uc.mem_write(B.SHADOW, pat(B.SHADOW_LEN, 0xA0))
    uc.mem_write(B.RECORDS, pat(B.RECORDS_LEN, 0xC0))
    uc.mem_write(B.VIS, pat(B.VIS_LEN, 0xE0))
    uc.mem_write(B.GFX_BASE, b"\xa5" * 0x100000)
    uc.mem_write(B.BUF, b"\0" * B.BUF_SIZE)
    # Thumb FS stubs and ARM cache stub.
    for a in FS_ADDRS:
        uc.mem_write(a, b"\x70\x47")
    uc.mem_write(B.DCACHE_CLEAN, b"\x1e\xff\x2f\xe1")
    return uc


def run(uc):
    captured = {}

    def hook(uc, address, size, _):
        if address == B.FS_OPEN:
            uc.reg_write(UC_ARM_REG_R0, 0)
            uc.mem_write(uc.reg_read(UC_ARM_REG_R1), struct.pack("<I", 1))
        elif address == B.FS_WRITE:
            captured["buf"] = uc.reg_read(UC_ARM_REG_R1)
            captured["size"] = uc.reg_read(UC_ARM_REG_R2)
            uc.reg_write(UC_ARM_REG_R0, 0)
        else:
            uc.reg_write(UC_ARM_REG_R0, 0)

    for a in FS_ADDRS:
        uc.hook_add(UC_HOOK_CODE, hook, begin=a, end=a)
    uc.reg_write(UC_ARM_REG_LR, SENT | 1)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_PC, B.INST_VA | 1)
    uc.emu_start(B.INST_VA | 1, SENT, timeout=5_000_000, count=200_000)
    return captured


def dump(uc):
    return bytes(uc.mem_read(B.BUF, B.BUF_SIZE))


def expect_block(blob, off, addr, data, length):
    assert struct.unpack_from("<I", blob, off)[0] == addr, (off, hex(addr))
    assert struct.unpack_from("<I", blob, off + 4)[0] == length
    assert blob[off + 8:off + 8 + length] == data[:length], hex(off)


def main():
    uc = make_uc(DMP)
    cap = run(uc)
    assert cap.get("buf") == B.BUF and cap.get("size") == B.BUF_SIZE, cap
    blob = dump(uc)
    assert struct.unpack_from("<I", blob, 0)[0] == 0x31505344
    assert struct.unpack_from("<I", blob, 4)[0] == 1
    ui = bytes(uc.mem_read(B.UI_STATE, B.UI_LEN))
    expect_block(blob, 0x08, B.UI_STATE, ui, B.UI_LEN)
    expect_block(blob, 0x40, DMP, bytes(uc.mem_read(DMP, B.DMP_LEN)), B.DMP_LEN)
    expect_block(blob, 0x80, B.PLANE_TBL,
                 bytes(uc.mem_read(B.PLANE_TBL, B.PLANE_LEN)), B.PLANE_LEN)
    expect_block(blob, 0x128, B.SHADOW,
                 bytes(uc.mem_read(B.SHADOW, B.SHADOW_LEN)), B.SHADOW_LEN)
    expect_block(blob, 0x170, B.RECORDS,
                 bytes(uc.mem_read(B.RECORDS, B.RECORDS_LEN)), B.RECORDS_LEN)
    expect_block(blob, 0x1F8, B.VIS,
                 bytes(uc.mem_read(B.VIS, B.VIS_LEN)), B.VIS_LEN)
    assert struct.unpack_from("<I", blob, 0x240)[0] == B.GFX_BASE
    assert struct.unpack_from("<I", blob, 0x244)[0] == B.GFX_STRIDE
    assert struct.unpack_from("<I", blob, 0x248)[0] == B.GFX_W
    assert struct.unpack_from("<I", blob, 0x24C)[0] == B.GFX_H
    assert struct.unpack_from("<I", blob, 0x250)[0] == B.GFX_BPP
    assert struct.unpack_from("<I", blob, 0x254)[0] == B.TEST_X
    assert struct.unpack_from("<I", blob, 0x258)[0] == B.TEST_Y
    assert struct.unpack_from("<I", blob, 0x25C)[0] == B.TEST_W
    assert struct.unpack_from("<I", blob, 0x260)[0] == B.TEST_H
    assert blob[0x264:0x364] == b"\xa5" * 0x100
    print("dump: UI/DMP/plane/shadow/records/vis + GFX metadata/sample copied")

    assert bytes(uc.mem_read(B.TEST_ADDR, 0x100)) == b"\xff" * 0x100
    last = B.TEST_ADDR + (B.TEST_H - 1) * B.GFX_STRIDE
    assert bytes(uc.mem_read(last, 0x100)) == b"\xff" * 0x100
    assert bytes(uc.mem_read(B.TEST_ADDR - 4, 4)) == b"\xa5" * 4
    assert bytes(uc.mem_read(B.TEST_ADDR + B.TEST_W * 4, 4)) == b"\xa5" * 4
    assert bytes(uc.mem_read(B.TEST_ADDR + B.TEST_H * B.GFX_STRIDE, 4)) == b"\xa5" * 4
    print("draw: white 64x64 block written at the GFX test address, neighbors untouched")
    print("FS write 0x%x B" % B.BUF_SIZE)

    uc = make_uc(0)
    cap = run(uc)
    assert cap.get("size") == B.BUF_SIZE
    blob = dump(uc)
    assert struct.unpack_from("<I", blob, 0x40)[0] == 0
    assert struct.unpack_from("<I", blob, 0x44)[0] == 0
    assert blob[0x48:0x80] == b"\0" * B.DMP_LEN
    print("bad DMP pointer: length 0, block zeroed, probe continues")
    print("DISPLAY PROBE SIM PASS")


if __name__ == "__main__":
    main()
