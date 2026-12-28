#!/usr/bin/env python3
"""Unicorn check of LUT plugin v5 (NOVA port on the ACTIVE LUT section).

The v3 bug was a hardcoded bank0 section. v5 edits r0, the section pointer
passed by the LUT commit (image + 0x14E4). This test proves:
  * r0 points at bank3 (not bank0): only bank3 is written, bank0 is untouched;
  * the active section gets NOVA's flags 0x05, mode 7, 729 packed nodes,
    NOVA's 8-byte signature;
  * r0-r3 are preserved for the original commit (tail-jump);
  * the installer patches the stock hook, logs LUT05 S1/S2, is idempotent;
  * the node packer matches an independent Python port of NOVA lut3d_pack().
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
import g95_lut_plugin_v6_build as B                               # noqa: E402

PLUGIN = os.path.join(BASE, "archive/experiments/lut_film_classic_neg/G95LDR.BIN")
PLUGIN_LOAD = A.PLUGIN_LOAD_RT
HELPER_VA = PLUGIN_LOAD + 0xF00
HOOK = A.program_link_to_runtime(0x041DC506)
ORIG_FUNC = A.program_link_to_runtime(0x041DBB78)
TRAMP = A.LOADER_BRIDGE_RT + 0xF00
BANK_STEP = 0x210C
SECTION = 0x075549B8 + 0x14E4                    # bank0 section (sentinel)
ACTIVE = 0x075549B8 + 3 * BANK_STEP + 0x14E4     # bank3 section (active test)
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
R0_SENT = 0x90000108
R123_SENT = 0x9000010C
LOG_BUF = 0x90000200
LOG_CNT = 0x90000300


def asm(src, addr):
    enc, _ = Ks(KS_ARCH_ARM, KS_MODE_THUMB).asm(src, addr)
    return bytes(enc)


def arm_asm(src, addr):
    enc, _ = Ks(KS_ARCH_ARM, KS_MODE_ARM).asm(src, addr)
    return bytes(enc)


# ---- independent NOVA lut3d_pack() reference (from lut3d.c) ----
def logical_swap():
    lut = bytearray(729 * 3)
    for iy in range(9):
        for icb in range(9):
            for icr in range(9):
                y = min(iy * 8, 63)
                cb = min(icb * 8, 63)
                cr = min(icr * 8, 63)
                idx = ((iy * 9 + icb) * 9 + icr) * 3
                lut[idx:idx + 3] = bytes((y, cr, cb))   # swap=True
    return bytes(lut)


def nova_pack_ref(lut):
    grp_order = (0, 4, 1, 2, 5, 6, 3, 7)
    packed = bytearray(729 * 4)
    n = 0
    for d in range(8):
        pb, pc, pa = d & 1, (d >> 1) & 1, (d >> 2) & 1
        for g in range(8):
            want = grp_order[g]
            for i in range(pa, 9, 2):
                for k in range(pc, 9, 2):
                    for j in range(pb, 9, 2):
                        m = ((i == 8) << 2) | ((j == 8) << 1) | (k == 8)
                        if m != want:
                            continue
                        e = ((i * 9 + k) * 9 + j) * 3
                        a = lut[e] & 63
                        bc = (lut[e + 2] & 63) | ((lut[e + 1] & 63) << 6)
                        struct.pack_into("<HH", packed, 4 * n, a, bc)
                        n += 1
    assert n == 729, n
    return bytes(packed)


def main():
    # ---- independent packer check against the plugin's table ----
    ref = nova_pack_ref(B.RECORD_TABLE)
    assert B.pack_logical(B.RECORD_TABLE) == ref, "NOVA pack reference mismatch"
    print("film:", B.FILM_NAME, "record", B.RECORD_INDEX, "table", len(B.RECORD_TABLE), "bytes")
    print("NOVA pack reference OK:", len(ref), "bytes")

    blob = open(PLUGIN, "rb").read()
    assert blob[:4] == b"G95P"
    ver, hsz, fsz, ent, load, crc, api, flags = struct.unpack_from("<HHIIIIII", blob, 4)
    print(f"header v{ver} size={fsz:#x} entry={ent:#x} load={load:#x} flags={flags}")
    assert fsz == len(blob) and load == PLUGIN_LOAD and ent == hsz
    c = bytearray(blob)
    struct.pack_into("<I", c, 0x14, 0)
    assert (zlib.crc32(bytes(c)) & 0xFFFFFFFF) == crc

    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((0x84000000, 0x100000), (0x84100000, 0x100000),
                       (0x84200000, 0x100000), (0x84340000, 0x10000),
                       (0x847C0000, 0x10000), (0x847D0000, 0x20000),
                       (0x07550000, 0x10000), (0x90000000, 0x1000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    uc.mem_write(PLUGIN_LOAD, blob)
    # CP15 cache helper is replaced by ARM bx lr; call/return is still exercised.
    uc.mem_write(HELPER_VA, arm_asm("bx lr", HELPER_VA))
    uc.mem_write(HOOK, bytes.fromhex("fff737fb"))

    # fake original LUT commit: record r0-r3, then a magic
    uc.mem_write(ORIG_FUNC, asm(f"""
        push {{r4, lr}}
        movw r4, #{R0_SENT & 0xffff:#x}
        movt r4, #{R0_SENT >> 16:#x}
        str r0, [r4]
        movw r4, #{R123_SENT & 0xffff:#x}
        movt r4, #{R123_SENT >> 16:#x}
        str r0, [r4]
        str r1, [r4, #4]
        str r2, [r4, #8]
        str r3, [r4, #12]
        movw r4, #{ORIG_MAGIC & 0xffff:#x}
        movt r4, #{ORIG_MAGIC >> 16:#x}
        movs r3, #0x5a
        str r3, [r4]
        pop {{r4, lr}}
        bx lr
    """, ORIG_FUNC))
    arm_bx_lr = arm_asm("bx lr", DCACHE)
    uc.mem_write(DCACHE, arm_bx_lr)
    uc.mem_write(DCACHE_CLEAN, arm_bx_lr)
    uc.mem_write(ICACHE, arm_bx_lr)
    # fake FS
    uc.mem_write(FS_PARSE, asm("movs r0,#0; str r0,[r1]; str r0,[r2]; bx lr", FS_PARSE))
    uc.mem_write(FS_OPEN, asm("movs r0,#1; str r0,[r1]; movs r0,#0; bx lr", FS_OPEN))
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
    # bank0 sentinel: v5 must NOT touch it; bank3 is the active section.
    uc.mem_write(SECTION, b"\xaa" * 0xB78)
    uc.mem_write(ACTIVE, b"\xaa" * 0xB78)
    uc.mem_write(ACTIVE, bytes([3, 0, 0, 0]))   # active unit = 3
    uc.mem_write(COUNTER, b"\x00\x00\x00\x00")

    # ---- install ----
    uc.reg_write(UC_ARM_REG_LR, SENT1 | 1)
    uc.reg_write(UC_ARM_REG_SP, 0x847DF000)
    uc.emu_start(PLUGIN_LOAD + ent | 1, SENT1, timeout=3_000_000, count=300000)
    hook_now = bytes(uc.mem_read(HOOK, 4))
    status = struct.unpack("<I", bytes(uc.mem_read(STATUS, 4)))[0]
    magic = struct.unpack("<I", bytes(uc.mem_read(MAGIC, 4)))[0]
    logcnt = struct.unpack("<I", bytes(uc.mem_read(LOG_CNT, 4)))[0]
    logs = bytes(uc.mem_read(LOG_BUF, 0x40))
    print(f"install: hook={hook_now.hex()} status={status:#x} magic={magic:#x} logs={logcnt}")
    assert hook_now == bytes.fromhex("64f3fbf4"), hook_now.hex()
    assert status == 0xA5 and magic == B.MAGIC
    assert logcnt == 2, logcnt
    assert logs[:8] == b"LUT06 S1" and logs[0x20:0x28] == b"LUT06 S2", logs

    # ---- second install is idempotent ----
    uc.reg_write(UC_ARM_REG_LR, SENT1 | 1)
    uc.reg_write(UC_ARM_REG_SP, 0x847DF000)
    uc.emu_start(PLUGIN_LOAD + ent | 1, SENT1, timeout=3_000_000, count=300000)
    status2 = struct.unpack("<I", bytes(uc.mem_read(STATUS, 4)))[0]
    hook2 = bytes(uc.mem_read(HOOK, 4))
    print(f"second install: hook={hook2.hex()} status={status2:#x}")
    assert status2 == 0xA6 and hook2 == bytes.fromhex("64f3fbf4")

    # ---- trampoline: r0 = bank3 section ----
    uc.reg_write(UC_ARM_REG_LR, SENT2 | 1)
    uc.reg_write(UC_ARM_REG_R0, ACTIVE)
    uc.reg_write(UC_ARM_REG_R1, 0x11111111)
    uc.reg_write(UC_ARM_REG_R2, 0x22222222)
    uc.reg_write(UC_ARM_REG_R3, 0x33333333)
    uc.reg_write(UC_ARM_REG_SP, 0x847DF000)
    uc.emu_start(TRAMP | 1, SENT2, timeout=5_000_000, count=500000)

    active = bytes(uc.mem_read(ACTIVE, 0xB78))
    bank0 = bytes(uc.mem_read(SECTION, 0xB78))
    flags_v = active[4]
    u16 = struct.unpack_from("<H", active, 6)[0]
    mode = struct.unpack_from("<I", active, 8)[0]
    sig = active[0xB70:0xB78].hex()
    cnt = struct.unpack("<I", bytes(uc.mem_read(COUNTER, 4)))[0]
    unit = bytes(uc.mem_read(UNIT, 1))[0]
    om = struct.unpack("<I", bytes(uc.mem_read(ORIG_MAGIC, 4)))[0]
    r0_seen = struct.unpack("<I", bytes(uc.mem_read(R0_SENT, 4)))[0]
    r123 = struct.unpack("<IIII", bytes(uc.mem_read(R123_SENT, 16)))
    print(f"tramp: flags={flags_v} u16={u16} mode={mode} sig={sig} "
          f"counter={cnt} unit={unit} orig={om:#x}")
    print(f"       r0_seen={r0_seen:#x} r123={[hex(x) for x in r123]}")
    assert (flags_v, u16, mode) == (5, 0, 7)
    assert sig == "0100004c0058334c", sig
    assert cnt == 1 and unit == 3 and om == 0x5A
    assert active[0xC:0xC + len(ref)] == ref, "active-section node data mismatch"
    assert bank0 == b"\xaa" * 0xB78, "bank0 was modified (v5 must write only r0)"
    assert r0_seen == ACTIVE, hex(r0_seen)
    assert r123[0] == ACTIVE and r123[1:] == (0x11111111, 0x22222222, 0x33333333), r123
    print("ACTIVE section OK:", len(ref), "bytes; bank0 untouched; r0-r3 preserved")
    print("LUT PLUGIN V6 CLASSIC NEG SIM PASS")


if __name__ == "__main__":
    main()
