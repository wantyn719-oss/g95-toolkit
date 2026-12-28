#!/usr/bin/env python3
"""Unicorn check of the logging-enabled LUT plugin (G95P v1).

Verifies:
  * installer verifies/patchs the hook, copies the trampoline, calls raw
    ARM dcache/icache, writes both log stages, sets status/magic;
  * trampoline -> edit stub -> original callee -> return;
  * LUT section flags/mode/nodes/signature;
  * idempotent second install.
"""
from __future__ import annotations

import os
import struct
import sys
import zlib

from keystone import Ks, KS_ARCH_ARM, KS_MODE_ARM, KS_MODE_THUMB
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_PROT_ALL
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R3, UC_ARM_REG_LR, UC_ARM_REG_SP)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_lut_plugin_v3_build as B                               # noqa: E402

PLUGIN = os.path.join(BASE, "archive/experiments/lut_probe2_v3/G95LDR.BIN")
PLUGIN_LOAD = A.PLUGIN_LOAD_RT
HELPER_VA = PLUGIN_LOAD + 0xF00
HOOK = A.program_link_to_runtime(0x041DC506)
ORIG_FUNC = A.program_link_to_runtime(0x041DBB78)
TRAMP = A.LOADER_BRIDGE_RT + 0xF00
SECTION = 0x075549B8 + 0x14E4
COUNTER = 0x847C0D88
STATUS = 0x847C0D84
UNIT = 0x847C0D8C
MAGIC = 0x847C0D80
FS_PARSE = A.program_link_to_runtime(0x0437F534)
FS_OPEN = A.program_link_to_runtime(0x042E8268)
FS_WRITE = A.program_link_to_runtime(0x042E8552)
FS_CLOSE = A.program_link_to_runtime(0x042E839E)
FS_FLUSH = A.program_link_to_runtime(0x043C285E)
DCACHE = A.program_link_to_runtime(0x044CAF3C)
DCACHE_CLEAN = A.program_link_to_runtime(0x044CAFFC)
ICACHE = A.program_link_to_runtime(0x044CB110)

SENT1 = 0x90000000
SENT2 = 0x90000010
ORIG_MAGIC = 0x90000104
LOG_BUF = 0x90000200
LOG_CNT = 0x90000300


def asm(src, addr):
    enc, _ = Ks(KS_ARCH_ARM, KS_MODE_THUMB).asm(src, addr)
    return bytes(enc)


def arm_asm(src, addr):
    enc, _ = Ks(KS_ARCH_ARM, KS_MODE_ARM).asm(src, addr)
    return bytes(enc)


def main():
    blob = open(PLUGIN, "rb").read()
    assert blob[:4] == b"G95P"
    ver, hsz, fsz, ent, load, crc, api, flags = struct.unpack_from("<HHIIIIII", blob, 4)
    print(f"header v{ver} size={fsz:#x} entry={ent:#x} load={load:#x} flags={flags}")
    assert fsz == len(blob) and load == PLUGIN_LOAD and ent == hsz
    c = bytearray(blob); struct.pack_into("<I", c, 0x14, 0)
    assert (zlib.crc32(bytes(c)) & 0xFFFFFFFF) == crc

    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((0x84000000, 0x100000), (0x84100000, 0x100000),
                       (0x84200000, 0x100000), (0x84340000, 0x10000),
                       (0x847C0000, 0x10000), (0x847D0000, 0x20000),
                       (0x07550000, 0x10000), (0x90000000, 0x1000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    uc.mem_write(PLUGIN_LOAD, blob)
    # The broadcast helper uses CP15; the simulator has no cache model, so
    # replace it with an ARM bx lr (the installer's call/return is still tested).
    uc.mem_write(HELPER_VA, arm_asm("bx lr", HELPER_VA))
    uc.mem_write(HOOK, bytes.fromhex("fff737fb"))

    # fake original callee
    uc.mem_write(ORIG_FUNC, asm(f"""
        movw r1, #{ORIG_MAGIC & 0xffff:#x}
        movt r1, #{ORIG_MAGIC >> 16:#x}
        movs r2, #0x5a
        str r2, [r1]
        bx lr
    """, ORIG_FUNC))
    # raw ARM cache stubs: bx lr in ARM state
    arm_bx_lr = arm_asm("bx lr", DCACHE)
    uc.mem_write(DCACHE, arm_bx_lr)
    uc.mem_write(DCACHE_CLEAN, arm_bx_lr)
    uc.mem_write(ICACHE, arm_bx_lr)
    # fake FS
    uc.mem_write(FS_PARSE, asm("movs r0,#0; str r0,[r1]; str r0,[r2]; bx lr", FS_PARSE))
    uc.mem_write(FS_OPEN, asm("movs r0,#1; str r0,[r1]; movs r0,#0; bx lr", FS_OPEN))
    # write: copy r2 bytes from r1 to LOG_BUF + counter*0x20
    uc.mem_write(FS_WRITE, asm(f"""
        push {{r4-r7, lr}}
        movw r4, #{LOG_CNT & 0xffff:#x}
        movt r4, #{LOG_CNT >> 16:#x}
        ldr r5, [r4]
        movw r6, #{LOG_BUF & 0xffff:#x}
        movt r6, #{LOG_BUF >> 16:#x}
        movs r7, #0x20
        mla r6, r5, r7, r6
        adds r5, #1
        str r5, [r4]
        movs r3, #0
    copy:
        cmp r3, r2
        bhs done
        ldrb r0, [r1, r3]
        strb r0, [r6, r3]
        adds r3, #1
        b copy
    done:
        movs r0, #0
        pop {{r4-r7, pc}}
    """, FS_WRITE))
    uc.mem_write(FS_CLOSE, asm("movs r0,#0; bx lr", FS_CLOSE))
    uc.mem_write(FS_FLUSH, asm("bx lr", FS_FLUSH))
    uc.mem_write(SENT1, b"\x00\xbf\x00\xbf")
    uc.mem_write(SENT2, b"\x00\xbf\x00\xbf")
    uc.mem_write(SECTION, bytes([1, 0, 0, 0]))
    uc.mem_write(COUNTER, b"\x00\x00\x00\x00")

    # ---- install ----
    uc.reg_write(UC_ARM_REG_LR, SENT1 | 1)
    uc.reg_write(UC_ARM_REG_SP, 0x847DF000)
    uc.emu_start(PLUGIN_LOAD + ent | 1, SENT1, timeout=3_000_000, count=300000)
    hook_now = bytes(uc.mem_read(HOOK, 4))
    status = struct.unpack("<I", bytes(uc.mem_read(STATUS, 4)))[0]
    magic = struct.unpack("<I", bytes(uc.mem_read(MAGIC, 4)))[0]
    tramp = bytes(uc.mem_read(TRAMP, 8))
    logcnt = struct.unpack("<I", bytes(uc.mem_read(LOG_CNT, 4)))[0]
    logs = bytes(uc.mem_read(LOG_BUF, 0x40))
    print(f"install: hook={hook_now.hex()} status={status:#x} magic={magic:#x} "
          f"tramp={tramp.hex()} logs={logcnt}")
    assert hook_now == bytes.fromhex("64f3fbf4"), hook_now.hex()
    assert status == 0xA5 and magic == 0x54314C55
    assert logcnt == 2, logcnt
    assert logs[:8] == b"LUT01 S1" and logs[0x20:0x28] == b"LUT01 S2", logs

    # ---- second install is idempotent ----
    uc.reg_write(UC_ARM_REG_LR, SENT1 | 1)
    uc.reg_write(UC_ARM_REG_SP, 0x847DF000)
    uc.emu_start(PLUGIN_LOAD + ent | 1, SENT1, timeout=3_000_000, count=300000)
    status2 = struct.unpack("<I", bytes(uc.mem_read(STATUS, 4)))[0]
    hook2 = bytes(uc.mem_read(HOOK, 4))
    print(f"second install: hook={hook2.hex()} status={status2:#x}")
    assert status2 == 0xA6 and hook2 == bytes.fromhex("64f3fbf4")

    # ---- trampoline ----
    uc.reg_write(UC_ARM_REG_LR, SENT2 | 1)
    uc.reg_write(UC_ARM_REG_R0, 0x12345678)
    uc.reg_write(UC_ARM_REG_R1, 0x11111111)
    uc.reg_write(UC_ARM_REG_R2, 0x22222222)
    uc.reg_write(UC_ARM_REG_R3, 0x33333333)
    uc.reg_write(UC_ARM_REG_SP, 0x847DF000)
    uc.emu_start(TRAMP | 1, SENT2, timeout=5_000_000, count=500000)
    sec = bytes(uc.mem_read(SECTION, 0xB78))
    flags_v = sec[4]
    u16 = struct.unpack_from("<H", sec, 6)[0]
    mode = struct.unpack_from("<I", sec, 8)[0]
    sig = sec[0xB70:0xB78].hex()
    cnt = struct.unpack("<I", bytes(uc.mem_read(COUNTER, 4)))[0]
    unit = bytes(uc.mem_read(UNIT, 1))[0]
    om = struct.unpack("<I", bytes(uc.mem_read(ORIG_MAGIC, 4)))[0]
    print(f"tramp: flags={flags_v} u16={u16} mode={mode} sig={sig} "
          f"counter={cnt} unit={unit} orig={om:#x}")
    assert (flags_v, u16, mode) == (5, 0, 7)
    assert sig == "0100004c0058334c", sig
    assert cnt == 1 and unit == 1 and om == 0x5A
    lut = B.build_test_lut(swap=True)
    assert sec[0xC:0xC + len(lut)] == lut, "node data mismatch"
    print("NODES OK:", len(lut), "bytes")
    print("LUT PLUGIN V2 SIM PASS")


if __name__ == "__main__":
    main()
