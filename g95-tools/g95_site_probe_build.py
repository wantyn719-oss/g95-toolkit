#!/usr/bin/env python3
"""Build an 8-site image-path counter probe (G95P v1).

Each site is a BL in the program; the installer verifies the original BL,
patches it to a per-site trampoline that increments a RAM counter and then
tail-jumps to the original callee. One normal boot tells which image paths
actually run during live view / photo.

Counters: 0x847C0D90 + i*4 (0xFFFFFFFF = not patched; 0xEE = site mismatch;
0 = patched but not called; >0 = called).
Magic:    0x847C0D80 = "SITE".

No FS, no LUT edit, no flash. Read the counters in service mode after the test.
Output: archive/experiments/site_probe/G95LDR.BIN
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import sys
import zlib

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_addr as A                                              # noqa: E402

OUT_DIR = os.path.join(BASE, "archive/experiments/site_probe")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "site_probe_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT
HDR = 0x20
INST_OFF, INST_MAX = 0x020, 0x120
SYNC_OFF, SYNC_MAX = 0x140, 0xC0
TABLE_OFF = 0x200
TABLE_N = 8
TABLE_ENT = 24
TRAMP_OFF = 0x300
TRAMP_STRIDE = 0x40
HELPER_OFF = 0x500
PLUGIN_SIZE = 0x540

INST_VA = PLUGIN_LOAD + INST_OFF
SYNC_VA = PLUGIN_LOAD + SYNC_OFF
TABLE_VA = PLUGIN_LOAD + TABLE_OFF
HELPER_VA = PLUGIN_LOAD + HELPER_OFF
COUNTER_BASE = 0x847C0D90
MAGIC_SLOT = 0x847C0D80
MAGIC = 0x45544953                                  # "SITE"

DCACHE_CLEAN = A.program_link_to_runtime(0x044CAFFC)

# (link site, link original callee)
SITES = [
    (0x4227B2E, 0x4227558),   # image-job bank copy
    (0x41DC506, 0x41DBB78),   # LUT section commit
    (0x4233374, 0x43501F6),   # image-config bank getter
    (0x4227BBE, 0x41DBA58),   # image-job bank getter
    (0x42286F8, 0x41DBA58),   # image-config bank getter
    (0x41F2B20, 0x41DBA10),   # 5-bank LUT descriptor
    (0x433A2A4, 0x41DBA10),   # custom LUT descriptor
    (0x4227B38, 0x4326790),   # image-job submit
]


def mm(reg: str, value: int) -> list[str]:
    return [f"movw {reg}, #0x{value & 0xFFFF:04x}",
            f"movt {reg}, #0x{(value >> 16) & 0xFFFF:04x}"]


def assemble(src: list[str], addr: int, label: str) -> bytes:
    from keystone import Ks, KS_ARCH_ARM, KS_MODE_THUMB
    enc, _ = Ks(KS_ARCH_ARM, KS_MODE_THUMB).asm("\n".join(src), addr)
    if enc is None:
        raise SystemExit(f"{label} assembly failed")
    return bytes(enc)


def assemble_arm(src: str, addr: int, label: str) -> bytes:
    from keystone import Ks, KS_ARCH_ARM, KS_MODE_ARM
    enc, _ = Ks(KS_ARCH_ARM, KS_MODE_ARM).asm(src, addr)
    if enc is None:
        raise SystemExit(f"{label} assembly failed")
    return bytes(enc)


def crc32_bitwise(data: bytes) -> int:
    crc = 0xFFFFFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xEDB88320 if crc & 1 else crc >> 1
    return crc ^ 0xFFFFFFFF


def main() -> None:
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
    os.makedirs(OUT_DIR, exist_ok=True)
    prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)

    table = bytearray(TABLE_N * TABLE_ENT)
    tramps = bytearray(TABLE_N * TRAMP_STRIDE)
    site_info = []
    for i, (site, orig_link) in enumerate(SITES):
        site_rt = A.program_link_to_runtime(site)
        orig_rt = A.program_link_to_runtime(orig_link)
        off = site - 0x04000000
        ins = list(md.disasm(prog[off:off + 4], site))
        if not ins or ins[0].mnemonic != "bl":
            raise SystemExit(f"site {site:#x} is not a BL")
        if int(ins[0].op_str.replace("#", ""), 16) != orig_link:
            raise SystemExit(f"site {site:#x} target {ins[0].op_str} != {orig_link:#x}")
        expected = struct.unpack_from("<I", prog, off)[0]
        tramp_va = PLUGIN_LOAD + TRAMP_OFF + i * TRAMP_STRIDE
        counter_va = COUNTER_BASE + i * 4
        new_bl = assemble([f"bl #{tramp_va:#x}"], site_rt, f"hook{i}")
        if len(new_bl) != 4:
            raise SystemExit("hook BL size")
        new_word = struct.unpack("<I", new_bl)[0]
        # per-site trampoline: counter++, restore args, tail-jump to original
        ts = [
            "push {r0-r3, lr}",
            *mm("r0", counter_va),
            "ldr r1, [r0]",
            "adds r1, #1",
            "str r1, [r0]",
            "pop {r0-r3, lr}",
            f"b.w #{orig_rt:#x}",
        ]
        tb = assemble(ts, tramp_va, f"tramp{i}")
        if len(tb) > TRAMP_STRIDE:
            raise SystemExit(f"tramp{i} too big {len(tb):#x}")
        tramps[i * TRAMP_STRIDE:i * TRAMP_STRIDE + len(tb)] = tb
        # verify the tail-jump target with capstone
        last = list(md.disasm(tb, tramp_va))[-1]
        if last.mnemonic not in ("b.w", "b") or int(last.op_str.replace("#", ""), 16) != orig_rt:
            raise SystemExit(f"tramp{i} tail {last.mnemonic} {last.op_str}")
        struct.pack_into("<IIIIII", table, i * TABLE_ENT,
                         site_rt, expected, new_word, tramp_va, counter_va, orig_rt)
        site_info.append({
            "index": i, "site_link": hex(site), "site_runtime": hex(site_rt),
            "orig_link": hex(orig_link), "orig_runtime": hex(orig_rt),
            "expected": hex(expected), "new_bl": new_bl.hex(),
            "tramp": hex(tramp_va), "counter": hex(counter_va),
        })

    # ---- broadcast cache helper (ARM) ----
    helper = assemble_arm("""
        mov r0, #0
        mcr p15, 0, r0, c7, c1, 0
        mcr p15, 0, r0, c7, c1, 6
        mcr p15, 0, r0, c7, c10, 4
        mcr p15, 0, r0, c7, c5, 4
        bx lr
    """, HELPER_VA, "cache helper")

    # ---- sync: clean plugin image + each hook line, then broadcast ----
    sync_src = [
        "push {r4-r7, lr}",
        *mm("r0", PLUGIN_LOAD), *mm("r1", PLUGIN_SIZE),
        *mm("r12", DCACHE_CLEAN), "blx r12",
        *mm("r4", TABLE_VA), "movs r5, #8",
        "sync_loop:",
        "ldr r0, [r4]",
        "lsrs r0, r0, #6",
        "lsls r0, r0, #6",
        "movs r1, #0x80",
        *mm("r12", DCACHE_CLEAN), "blx r12",
        "adds r4, #24",
        "subs r5, #1",
        "bne sync_loop",
        *mm("r12", HELPER_VA), "blx r12",
        "pop {r4-r7, pc}",
    ]
    sync = assemble(sync_src, SYNC_VA, "sync")
    if len(sync) > SYNC_MAX:
        raise SystemExit(f"sync too big {len(sync):#x}")

    # ---- installer ----
    inst_src = [
        "push {r4-r7, lr}",
        "sub sp, #4",
        *mm("r0", MAGIC_SLOT), *mm("r1", MAGIC), "str r1, [r0]",
        *mm("r4", TABLE_VA), "movs r5, #8",
        "loop:",
        "ldr r0, [r4]",
        "ldrh r1, [r0]",
        "ldrh r2, [r0, #2]",
        "orr r1, r1, r2, lsl #16",
        "ldr r2, [r4, #4]",
        "cmp r1, r2",
        "bne mismatch",
        "ldr r3, [r4, #8]",
        "strh r3, [r0]",
        "lsrs r3, r3, #16",
        "strh r3, [r0, #2]",
        "ldr r0, [r4, #16]",
        "movs r1, #0",
        "str r1, [r0]",
        "b next",
        "mismatch:",
        "ldr r0, [r4, #16]",
        "movs r1, #0xEE",
        "str r1, [r0]",
        "next:",
        "adds r4, #24",
        "subs r5, #1",
        "bne loop",
        f"bl #{SYNC_VA:#x}",
        "add sp, #4",
        "pop {r4-r7, pc}",
    ]
    inst = assemble(inst_src, INST_VA, "installer")
    if len(inst) > INST_MAX:
        raise SystemExit(f"installer too big {len(inst):#x}")

    # ---- assemble image ----
    blob = bytearray(PLUGIN_SIZE)
    blob[INST_OFF:INST_OFF + len(inst)] = inst
    blob[SYNC_OFF:SYNC_OFF + len(sync)] = sync
    blob[TABLE_OFF:TABLE_OFF + len(table)] = table
    blob[TRAMP_OFF:TRAMP_OFF + len(tramps)] = tramps
    blob[HELPER_OFF:HELPER_OFF + len(helper)] = helper
    if INST_OFF + len(inst) > SYNC_OFF or SYNC_OFF + len(sync) > TABLE_OFF:
        raise SystemExit("layout overlap")
    hdr = bytearray(HDR)
    hdr[0:4] = b"G95P"
    struct.pack_into("<HHIIIIII", hdr, 4, 1, HDR, PLUGIN_SIZE, HDR,
                     PLUGIN_LOAD, 0, 1, 1)
    blob[0:HDR] = hdr
    crc = crc32_bitwise(bytes(blob))
    struct.pack_into("<I", blob, 0x14, crc)
    check = bytearray(blob)
    struct.pack_into("<I", check, 0x14, 0)
    if crc32_bitwise(bytes(check)) != crc:
        raise SystemExit("CRC mismatch")
    open(OUT, "wb").write(bytes(blob))
    report = {
        "plugin": OUT, "size": PLUGIN_SIZE,
        "sha256": hashlib.sha256(bytes(blob)).hexdigest(),
        "magic_slot": hex(MAGIC_SLOT), "magic": hex(MAGIC),
        "counter_base": hex(COUNTER_BASE),
        "installer_len": len(inst), "sync_len": len(sync),
        "sites": site_info,
        "usage": "normal boot; then service mode read 0x847C0D80..0x847C0DAF",
    }
    open(REPORT, "w", encoding="utf-8").write(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    print("built", OUT)


if __name__ == "__main__":
    main()
