#!/usr/bin/env python3
"""Unicorn test of the G95 LUT selector + Playback-toggle plugin.

Runs the real entry wrapper (selector install + UI hook install), then the
real site1 trampoline and UI event trampoline:

  first site1 call  -> captures stock section, writes Velvia
  first 0x6D101     -> INIT consumed, LUT stays ON
  second 0x6D101    -> LUT OFF
  site1 call OFF    -> restores the exact stock section
  third 0x6D101     -> LUT ON, site1 call writes Velvia again
  reload            -> A6, state/trampolines preserved

No camera, no SD card. Uses the real Velvia 50 G95LUT.BIN.
"""
from __future__ import annotations

import hashlib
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
import g95_lut_toggle_build as B                                  # noqa: E402

PLUGIN = B.OUT
LUT_PATH = os.path.join(BASE, "archive/experiments/lut_select/G95LUT.BIN")
LUT_SHA = "6bee52f24e83462c6634ebef96d465ac567f30d549138fd25e2743c4bb2e3969"

SENT1 = 0x90000000
SENT2 = 0x90000010
EVENT = 0x90000200
STACK = 0x847DE000
ORIG_MAGIC = 0x90000104
R0_SENT = 0x90000108
R123_SENT = 0x9000010C

BANK_STEP = 0x210C
SECTION = 0x075549B8 + 0x14E4
ACTIVE = 0x075549B8 + 3 * BANK_STEP + 0x14E4

SEL_BL = B.S.assemble([f"bl #{B.S.TRAMP_VA:#x}"], B.S.HOOK_VA, "site1")
EVT_BL = B.S.assemble([f"bl #{B.EVT_TRAMP_VA:#x}"], B.EVT_HOOK_VA, "ui")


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


def stock_pattern() -> bytes:
    return bytes(((i * 37 + 11) & 0xFF) ^ ((i >> 7) & 0xFF)
                 for i in range(B.STOCK_BYTES))


def make_uc(lut: bytes):
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((0x84000000, 0x100000), (0x84100000, 0x100000),
                       (0x84200000, 0x100000), (0x84340000, 0x10000),
                       (0x847C0000, 0x10000), (0x847D0000, 0x20000),
                       (0x847F0000, 0x10000), (0x07550000, 0x10000),
                       (0x06390000, 0x10000), (0x90000000, 0x1000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    blob = open(PLUGIN, "rb").read()
    assert blob[:4] == b"G95P"
    uc.mem_write(B.PLUGIN_LOAD, blob)
    uc.mem_write(B.S.HOOK_VA, struct.pack("<I", B.S.HOOK_ORIG))
    uc.mem_write(B.EVT_HOOK_VA, struct.pack("<I", B.EVT_HOOK_ORIG))
    uc.mem_write(B.S.ORIG_RT, B.S.assemble([
        "push {r4, lr}",
        *B.S.mm("r4", R0_SENT), "str r0, [r4]",
        *B.S.mm("r4", R123_SENT),
        "str r0, [r4]", "str r1, [r4, #4]",
        "str r2, [r4, #8]", "str r3, [r4, #12]",
        *B.S.mm("r4", ORIG_MAGIC), "movs r3, #0x5a", "str r3, [r4]",
        "pop {r4, lr}", "bx lr",
    ], B.S.ORIG_RT, "orig"))
    arm_bx = B.S.assemble_arm("bx lr", 0x84340000, "arm")
    for addr in (B.S.DCACHE, B.S.DCACHE_CLEAN, B.S.ICACHE):
        uc.mem_write(addr, arm_bx)
    uc.mem_write(B.S.HELPER_VA,
                 B.S.assemble_arm("bx lr", B.S.HELPER_VA, "helper"))
    uc.mem_write(B.S.CRC_TABLE, crc_table_bytes())
    uc.mem_write(SECTION, b"\xaa" * B.STOCK_BYTES)
    uc.mem_write(ACTIVE, stock_pattern())
    uc.mem_write(ACTIVE, bytes([3, 0, 0, 0]))
    uc.mem_write(SENT1, b"\x00\xbf\x00\xbf")
    uc.mem_write(SENT2, b"\x00\xbf\x00\xbf")

    state = {"lut": lut, "cur": None, "pos": 0, "handle": 0,
             "log": bytearray()}

    def fs_parse(uc, addr, size, _):
        state["cur"] = cstr(uc, uc.reg_read(UC_ARM_REG_R0))
        uc.mem_write(uc.reg_read(UC_ARM_REG_R1), b"\0\0\0\0")
        uc.mem_write(uc.reg_read(UC_ARM_REG_R2), b"\0\0\0\0")
        uc.reg_write(UC_ARM_REG_R0, 0)
        ret(uc)

    def fs_open(uc, addr, size, _):
        cur = state["cur"]
        mode = uc.reg_read(UC_ARM_REG_R3)
        if cur == B.S.PATH_LUT.rstrip(b"\0").decode("latin1") and mode == 2:
            state["handle"] = 1
            state["pos"] = 0
            uc.mem_write(uc.reg_read(UC_ARM_REG_R1), struct.pack("<I", 1))
            uc.reg_write(UC_ARM_REG_R0, 0)
        elif cur == B.S.PATH_LOG.rstrip(b"\0").decode("latin1") and mode == 1:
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

    for addr, fn in ((B.S.FS_PARSE, fs_parse), (B.S.FS_OPEN, fs_open),
                     (B.S.FS_READ, fs_read), (B.S.FS_WRITE, fs_write),
                     (B.S.FS_CLOSE, fs_ok), (B.S.FS_FLUSH, fs_ok)):
        uc.hook_add(UC_HOOK_CODE, fn, begin=addr, end=addr)
    return uc, state


def run_install(uc):
    uc.reg_write(UC_ARM_REG_LR, SENT1 | 1)
    uc.reg_write(UC_ARM_REG_SP, 0x847DF000)
    try:
        uc.emu_start(B.WRAP_VA | 1, SENT1, timeout=20_000_000,
                     count=5_000_000)
    except Exception as e:
        print("EMU ERROR", e, "PC", hex(uc.reg_read(UC_ARM_REG_PC)),
              "LR", hex(uc.reg_read(UC_ARM_REG_LR)),
              "SP", hex(uc.reg_read(UC_ARM_REG_SP)))
        raise


def run_site1(uc):
    uc.reg_write(UC_ARM_REG_LR, SENT2 | 1)
    uc.reg_write(UC_ARM_REG_R0, ACTIVE)
    uc.reg_write(UC_ARM_REG_R1, 0x11111111)
    uc.reg_write(UC_ARM_REG_R2, 0x22222222)
    uc.reg_write(UC_ARM_REG_R3, 0x33333333)
    uc.reg_write(UC_ARM_REG_SP, 0x847DF000)
    uc.emu_start(B.S.TRAMP_VA | 1, SENT2, timeout=5_000_000, count=500_000)
    return (uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1),
            uc.reg_read(UC_ARM_REG_R2), uc.reg_read(UC_ARM_REG_R3))


def run_event(uc, evt_type: int):
    uc.mem_write(EVENT + 8, struct.pack("<I", evt_type))
    uc.mem_write(STACK + 0x14, struct.pack("<I", EVENT))
    uc.reg_write(UC_ARM_REG_LR, SENT2 | 1)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_R0, 0x79)
    uc.reg_write(UC_ARM_REG_R1, 0x11111111)
    uc.reg_write(UC_ARM_REG_R2, 0x22222222)
    uc.reg_write(UC_ARM_REG_R3, 0x33333333)
    uc.emu_start(B.EVT_TRAMP_VA | 1, SENT2, timeout=5_000_000, count=500_000)
    return (uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1),
            uc.reg_read(UC_ARM_REG_R2), uc.reg_read(UC_ARM_REG_R3))


def slot(uc, addr: int):
    return struct.unpack("<I", bytes(uc.mem_read(addr, 4)))[0]


def parse_log(raw: bytes):
    t = raw.decode("latin1")
    lines = t.split("\n")
    assert lines[0] == "G95SEL1", lines[0]
    assert lines[2][:3] == "ST:", lines[2]
    return int(lines[2][3:], 16)


def main():
    lut = open(LUT_PATH, "rb").read()
    assert len(lut) == 2948 and hashlib.sha256(lut).hexdigest() == LUT_SHA
    uc, st = make_uc(lut)

    # First load: selector A5 + UI hook + fresh toggle state.
    run_install(uc)
    assert parse_log(bytes(st["log"])) == 0xA5, st["log"]
    assert bytes(uc.mem_read(B.S.HOOK_VA, 4)) == SEL_BL, \
        uc.mem_read(B.S.HOOK_VA, 4).hex()
    assert bytes(uc.mem_read(B.EVT_HOOK_VA, 4)) == EVT_BL, \
        uc.mem_read(B.EVT_HOOK_VA, 4).hex()
    assert slot(uc, B.TG_MAGIC) == B.TG_MAGIC_VAL, hex(slot(uc, B.TG_MAGIC))
    assert slot(uc, B.TG_FLAG) == 1
    assert slot(uc, B.TG_INIT) == 0
    assert slot(uc, B.TG_SAVED) == 0
    assert bytes(uc.mem_read(B.EVT_TRAMP_VA, len(
        open(PLUGIN, "rb").read()[B.EVT_TRAMP_OFF:
                                 B.EVT_TRAMP_OFF + 0x60]))) == \
        open(PLUGIN, "rb").read()[B.EVT_TRAMP_OFF:B.EVT_TRAMP_OFF + 0x60]
    print("first load: A5, site1+UI hooks installed, FLAG=1 INIT=0 SAVED=0")

    initial = bytes(uc.mem_read(ACTIVE, B.STOCK_BYTES))
    assert initial[0] == 3, "test setup"
    assert slot(uc, B.S.COUNT_SLOT) == 0

    # First site1 call: stock captured, Velvia written, original called.
    run_site1(uc)
    assert slot(uc, B.TG_SAVED) == 1
    assert bytes(uc.mem_read(B.STOCK_VA, B.STOCK_BYTES)) == initial
    active = bytes(uc.mem_read(ACTIVE, B.STOCK_BYTES))
    assert active[0xC:0xC + 2916] == lut[0x20:]
    assert active[4] == B.S.LUT_FLAGS and struct.unpack_from("<I", active, 8)[0] == 7
    assert active[0xB70:0xB78].hex() == "0100004c0058334c"
    assert slot(uc, B.S.COUNT_SLOT) == 1
    assert uc.mem_read(B.S.UNIT_SLOT, 1)[0] == 3
    assert uc.mem_read(SECTION, B.STOCK_BYTES) == b"\xaa" * B.STOCK_BYTES
    assert struct.unpack("<I", uc.mem_read(R0_SENT, 4))[0] == ACTIVE
    assert struct.unpack("<IIII", uc.mem_read(R123_SENT, 16)) == (
        ACTIVE, 0x11111111, 0x22222222, 0x33333333)
    assert slot(uc, ORIG_MAGIC) == 0x5A
    print("site1 ON: stock captured, Velvia written, r0-r3 preserved")

    # UI events: first trigger consumes INIT and forces ON.
    r = run_event(uc, B.TG_TRIGGER)
    assert r == (0x79, EVENT, 0x14, 0x33333333), [hex(x) for x in r]
    assert slot(uc, B.TG_INIT) == 1 and slot(uc, B.TG_FLAG) == 1
    run_event(uc, 0x0FF001)
    assert slot(uc, B.TG_FLAG) == 1, "non-trigger event changed FLAG"
    print("UI first trigger: INIT=1, FLAG stays ON; 0x0FF001 ignored")

    # Second trigger -> OFF; site1 restores the exact stock section.
    run_event(uc, B.TG_TRIGGER)
    assert slot(uc, B.TG_FLAG) == 0
    run_site1(uc)
    now = bytes(uc.mem_read(ACTIVE, B.STOCK_BYTES))
    if now != initial:
        for i, (a, b) in enumerate(zip(initial, now)):
            if a != b:
                print(f"OFF diff at +{i:#x}: {a:#04x} -> {b:#04x}")
                break
        stock = bytes(uc.mem_read(B.STOCK_VA, B.STOCK_BYTES))
        print("stock==initial", stock == initial)
    assert now == initial, \
        "OFF did not restore stock"
    assert slot(uc, B.S.COUNT_SLOT) == 1, "OFF must not increment apply count"
    assert slot(uc, ORIG_MAGIC) == 0x5A
    print("UI second trigger: OFF; site1 restores exact stock, count unchanged")

    # Third trigger -> ON; site1 writes Velvia again.
    run_event(uc, B.TG_TRIGGER)
    assert slot(uc, B.TG_FLAG) == 1
    run_site1(uc)
    active = bytes(uc.mem_read(ACTIVE, B.STOCK_BYTES))
    assert active[0xC:0xC + 2916] == lut[0x20:]
    assert slot(uc, B.S.COUNT_SLOT) == 2
    print("UI third trigger: ON; site1 writes Velvia, count=2")

    # Reload: A6, event hook idempotent, FLAG/stock preserved.
    run_event(uc, B.TG_TRIGGER)                 # OFF before reload
    assert slot(uc, B.TG_FLAG) == 0
    stock_before = bytes(uc.mem_read(B.STOCK_VA, B.STOCK_BYTES))
    st["log"] = bytearray()
    run_install(uc)
    assert parse_log(bytes(st["log"])) == 0xA6, st["log"]
    assert slot(uc, B.TG_FLAG) == 0, "reload reset FLAG"
    assert slot(uc, B.TG_SAVED) == 1
    assert bytes(uc.mem_read(B.STOCK_VA, B.STOCK_BYTES)) == stock_before
    assert bytes(uc.mem_read(B.S.HOOK_VA, 4)) == SEL_BL
    assert bytes(uc.mem_read(B.EVT_HOOK_VA, 4)) == EVT_BL
    print("reload: A6, FLAG=0/stock preserved, both hooks idempotent")

    print("LUT TOGGLE SIM PASS")


if __name__ == "__main__":
    main()
