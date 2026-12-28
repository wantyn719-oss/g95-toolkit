#!/usr/bin/env python3
"""Unicorn test of the photo-driven G95 24-in-1 Fuji look plugin.

The unreliable 0x6D101 Playback event is no longer used. The live stub
applies ML_CUR; the still stub latches the current table for the photo,
applies it, then advances ML_CUR so the next photo uses the next look.
A second still commit during the same save re-applies the latched table
and does not skip a look.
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
import g95_lut_multilook_build as B                              # noqa: E402

PLUGIN = B.OUT
SENT1 = 0x90000000
SENT2 = 0x8405D000
EVENT = 0x90000200
STACK = 0x90001000
ORIG_MAGIC = 0x90000104
R0_SENT = 0x90000108
R123_SENT = 0x9000010C

BANK_STEP = 0x210C
STILL = 0x075549B8 + 0x14E4
ACTIVE = 0x075549B8 + 3 * BANK_STEP + 0x14E4
BANK_SENT = 0x075549B8 + 1 * BANK_STEP + 0x14E4

SEL_BL = B.S.assemble([f"bl #{B.S.TRAMP_VA:#x}"], B.S.HOOK_VA, "site1")
EVT_BL = B.S.assemble([f"bl #{B.EVT_TRAMP_VA:#x}"], B.EVT_HOOK_VA, "ui")
EVT_STALE = B.S.assemble([f"bl #{B.S.TRAMP_VA:#x}"], B.EVT_HOOK_VA,
                         "ui stale")
STILL_BR = B.S.assemble([f"b.w #{B.STILL_TRAMP_VA:#x}"], B.STILL_HOOK_VA,
                        "still")
SEL_W = struct.unpack("<I", SEL_BL)[0]
EVT_W = struct.unpack("<I", EVT_BL)[0]
STILL_W = struct.unpack("<I", STILL_BR)[0]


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


def stock_pattern() -> bytes:
    b = bytearray(((i * 37 + 11) & 0xFF) ^ ((i >> 7) & 0xFF)
                  for i in range(B.SECTION_BYTES))
    b[0:4] = bytes([3, 0, 0, 0])
    return bytes(b)


def make_uc():
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((0x84000000, 0x100000), (0x84100000, 0x100000),
                       (0x84200000, 0x100000), (0x84340000, 0x10000),
                       (0x847C0000, 0x10000), (0x847D0000, 0x20000),
                       (0x847F0000, 0x10000), (0x07550000, 0x20000),
                       (0x06390000, 0x10000), (0x90000000, 0x2000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    blob = open(PLUGIN, "rb").read()
    assert blob[:4] == b"G95P"
    uc.mem_write(B.PLUGIN_LOAD, blob)
    uc.mem_write(B.S.HOOK_VA, struct.pack("<I", B.S.HOOK_ORIG))
    uc.mem_write(B.EVT_HOOK_VA, EVT_STALE)
    uc.mem_write(B.STILL_HOOK_VA, struct.pack("<I", B.STILL_HOOK_ORIG))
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
    uc.mem_write(B.HELPER_VA, B.S.assemble_arm("bx lr", B.HELPER_VA, "helper"))
    uc.mem_write(STILL, stock_pattern())
    uc.mem_write(ACTIVE, b"\xaa" * B.SECTION_BYTES)
    uc.mem_write(BANK_SENT, b"\x55" * B.SECTION_BYTES)
    uc.mem_write(SENT1, b"\x00\xbf\x00\xbf")
    uc.mem_write(SENT2, b"\x00\xbf\x00\xbf")

    state = {"cur": "", "handle": 0, "log": bytearray()}
    log_path = B.PATH_LOG.rstrip(b"\0").decode("latin1")

    def fs_parse(uc, addr, size, _):
        state["cur"] = cstr(uc, uc.reg_read(UC_ARM_REG_R0))
        uc.mem_write(uc.reg_read(UC_ARM_REG_R1), b"\0\0\0\0")
        uc.mem_write(uc.reg_read(UC_ARM_REG_R2), b"\0\0\0\0")
        uc.reg_write(UC_ARM_REG_R0, 0)
        ret(uc)

    def fs_open(uc, addr, size, _):
        mode = uc.reg_read(UC_ARM_REG_R3)
        if state["cur"] == log_path and mode == 1:
            state["handle"] = 1
            state["log"] = bytearray()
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

    for addr, fn in ((B.S.FS_PARSE, fs_parse), (B.S.FS_OPEN, fs_open),
                     (B.S.FS_WRITE, fs_write), (B.S.FS_CLOSE, fs_ok),
                     (B.S.FS_FLUSH, fs_ok)):
        uc.hook_add(UC_HOOK_CODE, fn, begin=addr, end=addr)
    return uc, state


def run_install(uc):
    uc.reg_write(UC_ARM_REG_LR, SENT1 | 1)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    try:
        uc.emu_start(B.WRAP_VA | 1, SENT1, timeout=20_000_000,
                     count=5_000_000)
    except Exception as e:
        print("EMU ERROR", e, "PC", hex(uc.reg_read(UC_ARM_REG_PC)),
              "LR", hex(uc.reg_read(UC_ARM_REG_LR)),
              "SP", hex(uc.reg_read(UC_ARM_REG_SP)))
        raise


def run_live(uc):
    uc.reg_write(UC_ARM_REG_LR, SENT2 | 1)
    uc.reg_write(UC_ARM_REG_R0, ACTIVE)
    uc.reg_write(UC_ARM_REG_R1, 0x11111111)
    uc.reg_write(UC_ARM_REG_R2, 0x22222222)
    uc.reg_write(UC_ARM_REG_R3, 0x33333333)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    try:
        uc.emu_start(B.S.HOOK_VA | 1, SENT2, timeout=5_000_000,
                     count=500_000)
    except Exception as e:
        print("LIVE ERROR", e, "PC", hex(uc.reg_read(UC_ARM_REG_PC)),
              "LR", hex(uc.reg_read(UC_ARM_REG_LR)))
        raise


def run_still(uc):
    uc.reg_write(UC_ARM_REG_LR, SENT2 | 1)
    uc.reg_write(UC_ARM_REG_R0, STILL)
    uc.reg_write(UC_ARM_REG_R1, 0x11111111)
    uc.reg_write(UC_ARM_REG_R2, 0x22222222)
    uc.reg_write(UC_ARM_REG_R3, 0x33333333)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    try:
        uc.emu_start(B.STILL_HOOK_VA | 1, SENT2, timeout=5_000_000,
                     count=500_000)
    except Exception as e:
        print("STILL ERROR", e, "PC", hex(uc.reg_read(UC_ARM_REG_PC)),
              "LR", hex(uc.reg_read(UC_ARM_REG_LR)))
        raise


def run_event(uc, evt_type: int):
    uc.mem_write(EVENT + 8, struct.pack("<I", evt_type))
    uc.mem_write(STACK + 0x14, struct.pack("<I", EVENT))
    uc.reg_write(UC_ARM_REG_LR, SENT2 | 1)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_R0, 0x79)
    uc.reg_write(UC_ARM_REG_R1, 0x11111111)
    uc.reg_write(UC_ARM_REG_R2, 0x22222222)
    uc.reg_write(UC_ARM_REG_R3, 0x33333333)
    uc.emu_start(B.EVT_HOOK_VA | 1, SENT2, timeout=5_000_000, count=500_000)
    return (uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1),
            uc.reg_read(UC_ARM_REG_R2), uc.reg_read(UC_ARM_REG_R3))


def slot(uc, addr: int):
    return struct.unpack("<I", bytes(uc.mem_read(addr, 4)))[0]


def parse_log(raw: bytes):
    assert len(raw) == 0x34, len(raw)
    magic, evt, idx, cur, reload, section, site1, ui, still, l0, l1, s0, s1 = \
        struct.unpack("<4sIIIIIIIIIIII", raw)
    assert magic == b"MLK1", raw.hex()
    return (evt, idx, cur, reload, section, site1, ui, still,
            l0, l1, s0, s1)


def table(i: int) -> bytes:
    blob = open(PLUGIN, "rb").read()
    o = B.TABLE_OFF + i * B.TABLE_BYTES
    return blob[o:o + B.TABLE_BYTES]


def check_section(uc, section: int, i: int):
    sec = bytes(uc.mem_read(section, B.SECTION_BYTES))
    want = table(i)
    if sec[0xC:0xC + B.TABLE_BYTES] != want:
        got = sec[0xC:0xC + B.TABLE_BYTES]
        diffs = [(j, a, b) for j, (a, b) in enumerate(zip(got, want)) if a != b]
        print(f"table {i} section {section:#x}: {len(diffs)} diff byte(s); "
              f"first {diffs[:5]}")
    assert sec[0xC:0xC + B.TABLE_BYTES] == want, \
        f"table {i} mismatch at {section:#x}"
    assert sec[4] == B.LUT_FLAGS and struct.unpack_from("<I", sec, 8)[0] == 7
    assert sec[0xB70:0xB78].hex() == "0100004c0058334c"
    assert slot(uc, ORIG_MAGIC) == 0x5A
    assert struct.unpack("<I", uc.mem_read(R0_SENT, 4))[0] == section
    assert struct.unpack("<IIII", uc.mem_read(R123_SENT, 16)) == (
        section, 0x11111111, 0x22222222, 0x33333333)


def apply_pair(uc, i: int, count: int):
    """Live + still both apply look i; neither advances the index."""
    assert slot(uc, B.ML_INDEX) == i + 1, (i, slot(uc, B.ML_INDEX))
    assert slot(uc, B.ML_CUR) ==         B.PLUGIN_LOAD + B.TABLE_OFF + i * B.TABLE_BYTES
    run_live(uc)
    check_section(uc, ACTIVE, i)
    assert slot(uc, B.ML_COUNT) == count + 1
    run_still(uc)
    check_section(uc, STILL, i)
    assert slot(uc, B.ML_COUNT) == count + 2
    assert slot(uc, B.ML_INDEX) == i + 1
    assert slot(uc, B.ML_CUR) ==         B.PLUGIN_LOAD + B.TABLE_OFF + i * B.TABLE_BYTES
    assert bytes(uc.mem_read(BANK_SENT, B.SECTION_BYTES)) ==         b"U" * B.SECTION_BYTES
    return count + 2


def main():
    uc, st = make_uc()
    blob = open(PLUGIN, "rb").read()

    # Cross-build swap regression: old trampolines + stale diagnostic UI hook.
    uc.mem_write(B.S.TRAMP_VA, B.S.assemble(
        ["movs r0, #0", "bx lr"], B.S.TRAMP_VA, "old live tramp"))
    uc.mem_write(B.EVT_TRAMP_VA, b"@@" * 0x50)
    uc.mem_write(B.STILL_TRAMP_VA, B.S.assemble(
        ["movs r0, #0", "bx lr"], B.STILL_TRAMP_VA, "old still tramp"))
    uc.mem_write(B.S.HOOK_VA, SEL_BL)
    uc.mem_write(B.EVT_HOOK_VA, EVT_STALE)
    uc.mem_write(B.STILL_HOOK_VA, STILL_BR)
    run_install(uc)
    assert bytes(uc.mem_read(B.S.TRAMP_VA, 0x14)) ==         blob[B.SEL_TRAMP_OFF:B.SEL_TRAMP_OFF + 0x14], "old live tramp kept"
    assert bytes(uc.mem_read(B.EVT_TRAMP_VA, 0x08)) ==         blob[B.EVT_TRAMP_OFF:B.EVT_TRAMP_OFF + 0x08], "old UI tramp kept"
    assert bytes(uc.mem_read(B.STILL_TRAMP_VA, 0x14)) ==         blob[B.STILL_TRAMP_OFF:B.STILL_TRAMP_OFF + 0x14],         "old still tramp kept"
    assert bytes(uc.mem_read(B.EVT_HOOK_VA, 4)) == EVT_BL,         "stale diagnostic UI hook not replaced"
    print("cross-build swap: live/UI/still trampolines refreshed; "
          "stale diagnostic UI hook replaced")

    # Normal load: hooks, fresh state, log with trampoline snapshots.
    run_install(uc)
    (evt, idx, cur, reload, section, s1, ui, stw, l0, l1, s0, s1w) =         parse_log(bytes(st["log"]))
    assert (idx, cur, reload, section) ==         (1, B.PLUGIN_LOAD + B.TABLE_OFF, 2, 0),         (idx, hex(cur), reload, hex(section))
    assert (s1, ui, stw) == (SEL_W, EVT_W, STILL_W),         (hex(s1), hex(ui), hex(stw))
    assert l0 == 0xF240B50F, hex(l0)
    assert s0 == 0xF240B50F, hex(s0)
    assert bytes(uc.mem_read(B.S.HOOK_VA, 4)) == SEL_BL
    assert bytes(uc.mem_read(B.EVT_HOOK_VA, 4)) == EVT_BL
    assert bytes(uc.mem_read(B.STILL_HOOK_VA, 4)) == STILL_BR
    assert slot(uc, B.ML_MAGIC) == B.ML_MAGIC_VAL
    assert slot(uc, B.ML_INDEX) == 1
    assert slot(uc, B.ML_INIT) == 0
    assert slot(uc, B.ML_CUR) == B.PLUGIN_LOAD + B.TABLE_OFF
    assert slot(uc, B.ML_COUNT) == 0
    print("load: all hooks, index=1/table0, init=0, log snapshots OK")

    # Sentinels after the BL-return addresses of the live and UI hooks.
    uc.mem_write(B.S.HOOK_VA + 4, B.S.assemble(
        [f"b.w #{SENT2:#x}"], B.S.HOOK_VA + 4, "live sentinel"))
    uc.mem_write(B.EVT_HOOK_VA + 4, B.S.assemble(
        [f"b.w #{SENT2:#x}"], B.EVT_HOOK_VA + 4, "ui sentinel"))

    # Look 1: both paths apply table 0, no advance.
    count = apply_pair(uc, 0, 0)
    print("look 1: live + JPEG apply table 0, index stays 1")

    # The Playback that loads the plugin consumes the first 0x6D101.
    r = run_event(uc, B.TG_TRIGGER)
    assert r == (0x79, EVENT, 0x14, 0x33333333), [hex(x) for x in r]
    assert slot(uc, B.ML_INIT) == 1
    assert slot(uc, B.ML_INDEX) == 1
    assert slot(uc, B.ML_CUR) == B.PLUGIN_LOAD + B.TABLE_OFF
    print("load Playback: first 0x6D101 consumed, look 1 stays")

    # Non-trigger event ignored.
    run_event(uc, 0x0FF001)
    assert slot(uc, B.ML_INDEX) == 1
    print("0x0FF001 ignored")

    # Each later Playback advances one look; both paths apply it.
    for i in range(1, B.PTR_COUNT):
        run_event(uc, B.TG_TRIGGER)
        assert slot(uc, B.ML_INDEX) == i + 1, (i, slot(uc, B.ML_INDEX))
        assert slot(uc, B.ML_CUR) ==             B.PLUGIN_LOAD + B.TABLE_OFF + i * B.TABLE_BYTES
        count = apply_pair(uc, i, count)
    print(f"looks 1..{B.PTR_COUNT}: all tables applied on live+JPEG")

    # Next event wraps 24 -> 1.
    run_event(uc, B.TG_TRIGGER)
    assert slot(uc, B.ML_INDEX) == 1
    assert slot(uc, B.ML_CUR) == B.PLUGIN_LOAD + B.TABLE_OFF
    count = apply_pair(uc, 0, count)
    print("wrap 24 -> look 1")

    # Reload: state preserved, hooks idempotent, log written again.
    st["log"] = bytearray()
    run_install(uc)
    (evt, idx, cur, reload, section, s1, ui, stw, l0, l1, s0, s1w) =         parse_log(bytes(st["log"]))
    assert idx == 1 and cur == B.PLUGIN_LOAD + B.TABLE_OFF, (idx, hex(cur))
    assert reload == 3 and section in (STILL, ACTIVE), (reload, hex(section))
    assert (s1, ui, stw) == (SEL_W, EVT_W, STILL_W),         (hex(s1), hex(ui), hex(stw))
    assert l0 == 0xF240B50F and s0 == 0xF240B50F, (hex(l0), hex(s0))
    assert evt == count, (evt, count)
    assert slot(uc, B.ML_INDEX) == 1
    assert slot(uc, B.ML_INIT) == 1
    assert slot(uc, B.ML_COUNT) == count
    assert bytes(uc.mem_read(B.S.HOOK_VA, 4)) == SEL_BL
    assert bytes(uc.mem_read(B.EVT_HOOK_VA, 4)) == EVT_BL
    assert bytes(uc.mem_read(B.STILL_HOOK_VA, 4)) == STILL_BR
    print("reload: index/init/count preserved, all hooks idempotent, log OK")
    print("LUT MULTILOOK EVENT-DRIVEN SIM PASS")


if __name__ == "__main__":
    main()
