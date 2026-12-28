#!/usr/bin/env python3
"""Unicorn audit of the G95 LUT selector plugin v1.

Covers: Acros / Velvia / Classic Neg (real NOVALUTS records via the PC tool),
OFF, missing G95LUT.BIN, bad table CRC, and a second install (A6).

The FS calls are Python hooks: A:\\G95LUT.BIN is read in 0x148 chunks into the
plugin's low buffer, A:\\G95LOG.TXT is captured, and the installer's log is
parsed. The trampoline is run with r0 = bank3 (NOT bank0); it must write only
bank3, leave bank0 untouched, preserve r0-r3 for the original commit, and
apply exactly the selected packed table with flags 5 / mode 7 / NOVA signature.
"""
from __future__ import annotations

import os
import struct
import sys
import zlib

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_PROT_ALL, UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R3, UC_ARM_REG_LR, UC_ARM_REG_SP,
                               UC_ARM_REG_PC)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_lut_selector_build as B                               # noqa: E402
import g95_lut_select as S                                       # noqa: E402
import g95_lut_custom as V                                       # noqa: E402

PLUGIN = B.OUT
PLUGIN_LOAD = B.PLUGIN_LOAD
INST_VA = B.INST_VA
TRAMP_VA = B.TRAMP_VA
HOOK_VA = B.HOOK_VA
ORIG_RT = B.ORIG_RT
LUT_VA = B.LUT_VA
RBUF_VA = B.RBUF_VA
LOG_BUF = B.LOG_BUF
CRC_TABLE = B.CRC_TABLE
LOWBUF = B.LOWBUF
MAGIC_SLOT = B.MAGIC_SLOT
STATUS_SLOT = B.STATUS_SLOT
COUNT_SLOT = B.COUNT_SLOT
UNIT_SLOT = B.UNIT_SLOT
IDX_SLOT = B.IDX_SLOT
CRC_SLOT = B.CRC_SLOT
PATH_LUT = B.PATH_LUT.rstrip(b"\0").decode("latin1")
PATH_LOG = B.PATH_LOG.rstrip(b"\0").decode("latin1")

BANK_STEP = 0x210C
SECTION = 0x075549B8 + 0x14E4                      # bank0 sentinel
ACTIVE = 0x075549B8 + 3 * BANK_STEP + 0x14E4       # bank3 active test

SENT1 = 0x90000000
SENT2 = 0x90000010
ORIG_MAGIC = 0x90000104
R0_SENT = 0x90000108
R123_SENT = 0x9000010C

NEW_BL = B.assemble([f"bl #{TRAMP_VA:#x}"], HOOK_VA, "hook")
STOCK = struct.pack("<I", B.HOOK_ORIG)
assert len(NEW_BL) == 4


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


def make_uc(lut: bytes | None):
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((0x84000000, 0x100000), (0x84100000, 0x100000),
                       (0x84200000, 0x100000), (0x84340000, 0x10000),
                       (0x847C0000, 0x10000), (0x847D0000, 0x20000),
                       (0x07550000, 0x10000), (0x06390000, 0x10000),
                       (0x90000000, 0x1000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    blob = open(PLUGIN, "rb").read()
    assert blob[:4] == b"G95P"
    uc.mem_write(PLUGIN_LOAD, blob)
    uc.mem_write(HOOK_VA, STOCK)
    # original LUT commit: record r0-r3 and a magic
    uc.mem_write(ORIG_RT, B.assemble([
        "push {r4, lr}",
        *B.mm("r4", R0_SENT), "str r0, [r4]",
        *B.mm("r4", R123_SENT),
        "str r0, [r4]", "str r1, [r4, #4]", "str r2, [r4, #8]", "str r3, [r4, #12]",
        *B.mm("r4", ORIG_MAGIC), "movs r3, #0x5a", "str r3, [r4]",
        "pop {r4, lr}", "bx lr",
    ], ORIG_RT, "orig"))
    arm_bx = B.assemble_arm("bx lr", 0x84340000, "arm")
    for addr in (B.DCACHE, B.DCACHE_CLEAN, B.ICACHE):
        uc.mem_write(addr, arm_bx)
    uc.mem_write(B.HELPER_VA, B.assemble_arm("bx lr", B.HELPER_VA, "helper"))
    uc.mem_write(CRC_TABLE, crc_table_bytes())
    uc.mem_write(SECTION, b"\xaa" * 0xB78)
    uc.mem_write(ACTIVE, b"\xaa" * 0xB78)
    uc.mem_write(ACTIVE, bytes([3, 0, 0, 0]))
    uc.mem_write(SENT1, b"\x00\xbf\x00\xbf")
    uc.mem_write(SENT2, b"\x00\xbf\x00\xbf")

    state = {"lut": lut, "cur": None, "pos": 0, "handle": 0, "log": bytearray()}

    def fs_parse(uc, addr, size, _):
        print("FS_PARSE SP", hex(uc.reg_read(UC_ARM_REG_SP)),
              "r1", hex(uc.reg_read(UC_ARM_REG_R1)),
              "r2", hex(uc.reg_read(UC_ARM_REG_R2)),
              "savedLR", bytes(uc.mem_read(0x847DEFFC, 4)).hex())
        state["cur"] = cstr(uc, uc.reg_read(UC_ARM_REG_R0))
        uc.mem_write(uc.reg_read(UC_ARM_REG_R1), b"\0\0\0\0")
        uc.mem_write(uc.reg_read(UC_ARM_REG_R2), b"\0\0\0\0")
        uc.reg_write(UC_ARM_REG_R0, 0)
        ret(uc)

    def fs_open(uc, addr, size, _):
        cur = state["cur"]
        mode = uc.reg_read(UC_ARM_REG_R3)
        if cur == PATH_LUT and state["lut"] is not None and mode == 2:
            state["handle"] = 1
            state["pos"] = 0
            uc.mem_write(uc.reg_read(UC_ARM_REG_R1), struct.pack("<I", 1))
            uc.reg_write(UC_ARM_REG_R0, 0)
        elif cur == PATH_LOG and mode == 1:
            state["handle"] = 2
            state["log"] = bytearray()
            uc.mem_write(uc.reg_read(UC_ARM_REG_R1), struct.pack("<I", 2))
            uc.reg_write(UC_ARM_REG_R0, 0)
        else:
            uc.reg_write(UC_ARM_REG_R0, 1)
        ret(uc)

    def fs_read(uc, addr, size, _):
        n = uc.reg_read(UC_ARM_REG_R2)
        lut = state["lut"]
        pos = state["pos"]
        if state["handle"] == 1 and lut is not None:
            count = min(n, len(lut) - pos)
            uc.mem_write(uc.reg_read(UC_ARM_REG_R1), lut[pos:pos + count])
            uc.mem_write(uc.reg_read(UC_ARM_REG_R3), struct.pack("<I", count))
            state["pos"] = pos + count
            uc.reg_write(UC_ARM_REG_R0, 0)
        else:
            uc.reg_write(UC_ARM_REG_R0, 1)
        ret(uc)

    def fs_write(uc, addr, size, _):
        n = uc.reg_read(UC_ARM_REG_R2)
        data = bytes(uc.mem_read(uc.reg_read(UC_ARM_REG_R1), n))
        state["log"] += data
        uc.mem_write(uc.reg_read(UC_ARM_REG_R3), struct.pack("<I", n))
        uc.reg_write(UC_ARM_REG_R0, 0)
        ret(uc)

    def fs_ok(uc, addr, size, _):
        uc.reg_write(UC_ARM_REG_R0, 0)
        ret(uc)

    for addr, fn in ((B.FS_PARSE, fs_parse), (B.FS_OPEN, fs_open),
                     (B.FS_READ, fs_read), (B.FS_WRITE, fs_write),
                     (B.FS_CLOSE, fs_ok), (B.FS_FLUSH, fs_ok)):
        uc.hook_add(UC_HOOK_CODE, fn, begin=addr, end=addr)
    return uc, state


def run_install(uc):
    uc.reg_write(UC_ARM_REG_LR, SENT1 | 1)
    uc.reg_write(UC_ARM_REG_SP, 0x847DF000)
    try:
        uc.emu_start(INST_VA | 1, SENT1, timeout=10_000_000, count=2_000_000)
    except Exception as e:
        print("EMU ERROR", e, "PC", hex(uc.reg_read(UC_ARM_REG_PC)),
              "LR", hex(uc.reg_read(UC_ARM_REG_LR)),
              "SP", hex(uc.reg_read(UC_ARM_REG_SP)))
        raise


def run_tramp(uc):
    uc.reg_write(UC_ARM_REG_LR, SENT2 | 1)
    uc.reg_write(UC_ARM_REG_R0, ACTIVE)
    uc.reg_write(UC_ARM_REG_R1, 0x11111111)
    uc.reg_write(UC_ARM_REG_R2, 0x22222222)
    uc.reg_write(UC_ARM_REG_R3, 0x33333333)
    uc.reg_write(UC_ARM_REG_SP, 0x847DF000)
    uc.emu_start(TRAMP_VA | 1, SENT2, timeout=5_000_000, count=500_000)


def parse_log(raw: bytes):
    t = raw.decode("latin1")
    lines = t.split("\n")
    assert lines[0] == "G95SEL1", lines[0]
    assert lines[1][:4] == "HDR:", lines[1]
    assert lines[2][:3] == "ST:", lines[2]
    assert lines[3][:2] == "S:", lines[3]
    assert lines[4][:3] == "RD:", lines[4]
    hdr = bytes.fromhex(lines[1][4:])
    status = int(lines[2][3:], 16)
    idx = int(lines[3][2:], 16)
    rd = int(lines[4][3:], 16)
    assert len(hdr) == 32
    return hdr, status, idx, rd


def sentinel() -> bytes:
    b = bytearray(b"\xaa" * 0xB78)
    b[0:4] = bytes([3, 0, 0, 0])
    return bytes(b)


def one_case(label, lut, expect_st, expect_idx, expect_hook):
    uc, st = make_uc(lut)
    run_install(uc)
    hdr, status, idx, rd = parse_log(st["log"])
    assert status == expect_st, (label, hex(status), hex(expect_st))
    assert idx == expect_idx, (label, hex(idx), hex(expect_idx))
    if lut is not None:
        assert hdr == lut[:0x20], label
        assert rd == 0xB84, (label, hex(rd))
        if expect_hook:
            assert struct.unpack_from("<I", hdr, 0x0C)[0] == (zlib.crc32(lut[0x20:]) & 0xFFFFFFFF)
    else:
        assert rd == 0, (label, rd)

    assert uc.mem_read(MAGIC_SLOT, 4) == struct.pack("<I", B.MAGIC)
    assert struct.unpack("<I", uc.mem_read(STATUS_SLOT, 4))[0] == status
    assert struct.unpack("<I", uc.mem_read(IDX_SLOT, 4))[0] == idx
    if expect_hook:
        assert struct.unpack("<I", uc.mem_read(CRC_SLOT, 4))[0] == struct.unpack_from("<I", hdr, 0x0C)[0]

    site = uc.mem_read(HOOK_VA, 4)
    active = uc.mem_read(ACTIVE, 0xB78)
    if expect_hook:
        assert site == NEW_BL, (label, site.hex())
        run_tramp(uc)
        run_install(uc)
        hdr2, st2, idx2, rd2 = parse_log(st["log"])
        assert st2 == 0xA6, (label, hex(st2))
        assert idx2 == expect_idx and hdr2 == hdr
        site2 = uc.mem_read(HOOK_VA, 4)
        assert site2 == NEW_BL
        run_tramp(uc)
        active = uc.mem_read(ACTIVE, 0xB78)
        assert active[0xC:0xC + 2916] == lut[0x20:], label
        assert active[4] == B.LUT_FLAGS and struct.unpack_from("<I", active, 8)[0] == 7
        assert active[0xB70:0xB78].hex() == "0100004c0058334c"
        assert uc.mem_read(SECTION, 0xB78) == b"\xaa" * 0xB78, label
        assert struct.unpack("<I", uc.mem_read(R0_SENT, 4))[0] == ACTIVE
        assert struct.unpack("<IIII", uc.mem_read(R123_SENT, 16)) == (
            ACTIVE, 0x11111111, 0x22222222, 0x33333333)
        assert struct.unpack("<I", uc.mem_read(ORIG_MAGIC, 4))[0] == 0x5A
        assert struct.unpack("<I", uc.mem_read(COUNT_SLOT, 4))[0] == 2
        assert uc.mem_read(UNIT_SLOT, 1)[0] == 3
        print(f"{label}: {status:#04x} idx={idx:#06x} table={hdr[0x0C:0x10].hex()} "
              f"active+bank0 OK, r0-r3 OK, count=2, unit=3")
    else:
        assert site == STOCK, (label, site.hex())
        assert active == sentinel(), label
        print(f"{label}: {status:#04x} idx={idx:#06x} rd={rd:#06x} hook=stock OK")


def main():
    recs = S.load_pack(S.NOVALUTS)

    def lut_for(idx):
        S.build(recs, idx, None, False)
        return open(S.OUT, "rb").read()

    acros = lut_for(289)
    velvia = lut_for(122)
    classic = lut_for(313)
    S.build(recs, 122, None, False, strength=70)
    velvia70 = open(S.OUT, "rb").read()
    S.build(recs, None, None, True)
    off = open(S.OUT, "rb").read()

    one_case("Acros", acros, 0xA5, 289, True)
    one_case("Velvia", velvia, 0xA5, 122, True)
    one_case("Velvia70", velvia70, 0xA5, 122, True)
    one_case("ClassicNeg", classic, 0xA5, 313, True)
    one_case("OFF", off, 0xE1, 0xFFFF, False)
    one_case("missing", None, 0xE2, 0xFFFF, False)

    bad = bytearray(acros)
    crc = struct.unpack_from("<I", bad, 0x0C)[0]
    struct.pack_into("<I", bad, 0x0C, crc ^ 1)
    one_case("badCRC", bytes(bad), 0xE2, 289, False)

    vivid, _, _ = V.build(1.35, 1.05, "Velvia Vivid", 0x0100)
    one_case("Vivid", vivid, 0xA5, 0x0100, True)

    print("LUT SELECTOR V1 SIM PASS")


if __name__ == "__main__":
    main()
