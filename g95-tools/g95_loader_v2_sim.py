#!/usr/bin/env python3
"""Unicorn simulation of loader v2 (before any hardware test).

Mimics: parse/open/getsize/read/close/flush stubs, the low-buffer chunked read,
the plugin copy, CRC32 verification, guard transitions, and the BLX into the
plugin. Runs several scenarios in one process:
  1. flags=0 first load        -> executes, guard 0x600D0000
  2. flags=0 second key press  -> reloads and executes again
  3. flags=1 first load        -> executes, guard 0x600D0001
  4. flags=1 second key press  -> SKIPS (no FS calls, no re-execution)
  5. corrupt CRC               -> fails, guard 0, plugin not executed
"""
from __future__ import annotations

import struct
import sys
import os

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_loader_v2_build as L                                  # noqa: E402

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE  # noqa: E402
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1,      # noqa: E402
                               UC_ARM_REG_R2, UC_ARM_REG_R3,
                               UC_ARM_REG_PC, UC_ARM_REG_LR,
                               UC_ARM_REG_SP)

CODE_ADDR = 0x847C0800
GUARD = L.GUARD
DEST = L.DEST
LOWBUF = L.LOWBUF
TABLE = L.TABLE
MAGIC_SLOT = 0x847C0D00
RET_SLOT = 0x847C0144
STOP_ADDR = 0x840F0C03

STUB_PARSE = 0x841FF534
STUB_OPEN = 0x84168268
STUB_GETSIZE = 0x841693F2
STUB_READ = 0x84168490
STUB_CLOSE = 0x8416839E
STUB_FLUSH = 0x8424285E
STUBS = {STUB_PARSE, STUB_OPEN, STUB_GETSIZE, STUB_READ, STUB_CLOSE, STUB_FLUSH}


def assemble_payload() -> bytes:
    from keystone import Ks, KS_ARCH_ARM, KS_MODE_THUMB
    ks = Ks(KS_ARCH_ARM, KS_MODE_THUMB)
    enc, _ = ks.asm("\n".join(L.PAYLOAD_SRC), 0x047C0800)
    return bytes(enc)


class Sim:
    def __init__(self, plugin: bytes, guard: int = 0):
        self.plugin = plugin
        self.file_off = 0
        self.read_calls = 0
        self.uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        uc = self.uc
        uc.mem_map(0x84000000, 0x300000)          # stub functions region
        uc.mem_map(0x847C0000, 0x4000)            # payload, path, guard, table
        uc.mem_map(0x847D0000, 0x1000)            # plugin destination
        uc.mem_map(0x0639A000, 0x2000)            # low buffer
        uc.mem_map(0x84800000, 0x10000)           # stack
        self.code = assemble_payload()
        uc.mem_write(CODE_ADDR, self.code)
        uc.mem_write(L.GUARD, struct.pack("<I", guard))
        uc.mem_write(0x847C0D00, struct.pack("<I", 0xDEADBEEF))
        uc.mem_write(0x847C0144, struct.pack("<I", 0xDEADBEEF))
        # path string at PAYLOAD+0x380
        uc.mem_write(0x847C0800 + L.PATH_REL, L.PATH_BYTES)
        uc.hook_add(UC_HOOK_CODE, self._hook)

    def _hook(self, uc, address, size, user):
        if (address & ~1) == (STOP_ADDR & ~1):
            uc.emu_stop()
            return
        if address not in STUBS:
            return
        lr = uc.reg_read(UC_ARM_REG_LR)
        r0 = uc.reg_read(UC_ARM_REG_R0)
        r1 = uc.reg_read(UC_ARM_REG_R1)
        r2 = uc.reg_read(UC_ARM_REG_R2)
        r3 = uc.reg_read(UC_ARM_REG_R3)
        ret = 0
        if address == STUB_PARSE:
            uc.mem_write(r1, struct.pack("<I", 0x18DCD3D8))
            uc.mem_write(r2, struct.pack("<I", 0x847C0B80))
        elif address == STUB_OPEN:
            uc.mem_write(r1, struct.pack("<I", 0x11111111))
            self.file_off = 0
        elif address == STUB_GETSIZE:
            uc.mem_write(r1, struct.pack("<Q", len(self.plugin)))
        elif address == STUB_READ:
            self.read_calls += 1
            n = min(r2, len(self.plugin) - self.file_off)
            if n > 0:
                uc.mem_write(r1, self.plugin[self.file_off:self.file_off + n])
                self.file_off += n
            else:
                n = 0
            uc.mem_write(r3, struct.pack("<I", n))
        uc.reg_write(UC_ARM_REG_R0, ret)
        uc.reg_write(UC_ARM_REG_PC, lr)

    def run(self):
        uc = self.uc
        uc.reg_write(UC_ARM_REG_SP, 0x84808000)
        uc.reg_write(UC_ARM_REG_LR, 0x8480FFF0)
        uc.reg_write(UC_ARM_REG_PC, CODE_ADDR | 1)
        from unicorn import UcError
        try:
            uc.emu_start(CODE_ADDR | 1, 0xFFFFFFFF, timeout=2_000_000, count=2_000_000)
        except UcError as e:
            print("UcError", e, "PC=", hex(uc.reg_read(UC_ARM_REG_PC)),
                  "LR=", hex(uc.reg_read(UC_ARM_REG_LR)),
                  "SP=", hex(uc.reg_read(UC_ARM_REG_SP)))
            raise


def expect(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        raise SystemExit(1)


def check_load(name, plugin, guard_before, guard_after, expect_exec=True, expect_reads=None):
    sim = Sim(plugin, guard=guard_before)
    sim.run()
    g = struct.unpack("<I", sim.uc.mem_read(GUARD, 4))[0]
    magic = struct.unpack("<I", sim.uc.mem_read(MAGIC_SLOT, 4))[0]
    ret = struct.unpack("<I", sim.uc.mem_read(RET_SLOT, 4))[0]
    dest = bytes(sim.uc.mem_read(DEST, len(plugin)))
    expect(g == guard_after, f"{name}: guard {g:#010x} == {guard_after:#010x}")
    if expect_exec:
        expect(magic == 0x47393557, f"{name}: plugin magic executed")
        expect(ret == 7, f"{name}: plugin return 7")
        zeroed = bytearray(plugin)
        struct.pack_into("<I", zeroed, 0x14, 0)
        expect(dest == bytes(zeroed), f"{name}: DEST == plugin with zeroed CRC field")
        expect(sim.read_calls >= 1, f"{name}: FS read called")
    else:
        expect(magic == 0xDEADBEEF, f"{name}: plugin NOT executed")
    if expect_reads is not None:
        expect((sim.read_calls > 0) == expect_reads,
               f"{name}: FS reads {'expected' if expect_reads else 'none'}")
    return sim


def main() -> None:
    p_flags0 = L.build_plugin()            # PLUGIN_FLAGS = 0
    saved = L.PLUGIN_FLAGS
    L.PLUGIN_FLAGS = 1
    p_flags1 = L.build_plugin()
    L.PLUGIN_FLAGS = saved
    p_bad = bytearray(p_flags0)
    p_bad[0x20] ^= 0xFF                    # corrupt code -> CRC mismatch
    p_bad = bytes(p_bad)

    # 1. first load, always-load plugin
    check_load("flags0 run1", p_flags0, 0x00000000, 0x600D0000, True)
    # 2. second key press, always-load -> reload and execute
    check_load("flags0 run2", p_flags0, 0x600D0000, 0x600D0000, True)
    # 3. first load, load-once plugin
    check_load("flags1 run1", p_flags1, 0x00000000, 0x600D0001, True)
    # 4. second key press, load-once -> skip without FS access
    check_load("flags1 run2", p_flags1, 0x600D0001, 0x600D0001, False, expect_reads=False)
    # 5. corrupt CRC -> fail, guard cleared, no execution
    check_load("bad crc", p_bad, 0x00000000, 0x00000000, False, expect_reads=True)
    print("ALL SIM SCENARIOS PASSED")


if __name__ == "__main__":
    main()
