#!/usr/bin/env python3
"""Build the first G95 in-camera 3D LUT probe plugin (G95P v1).

Strategy (ported from NOVA/GX80; the structure is identical on G95):
  * G95 image register image = 0x210C bytes, banks at 0x075549B8 + i*0x210C.
  * LUT section at image+0x14E4: flags +4, u16 +6, mode +8 (7=custom),
    729 nodes at +0xC (0xB64 bytes), signature at +0xB70.
  * 2026-12-09: descriptor builder 0x41DBA10 shows the 729 nodes are
    8 segments with sizes 125/100/100/80/100/80/80/64 at offsets
    +0x000/+0x1F4/+0x384/+0x514/+0x654/+0x7E4/+0x924/+0xA64.
    The sizes equal the 9^3 parity-group counts (5 even / 4 odd per axis);
    grp_order below is a CANDIDATE mapping, not hardware-confirmed.
  * Hook the per-job call site at PA 0x840A7B2E (link 0x04227B2E,
    "bl 0x4227558") to a trampoline at PA 0x847C0F00 (free gap in the
    loader window), which BLXes the plugin edit stub and then calls the
    original function PA 0x840A7558. The plugin executes at PA 0x847D0000,
    so all firmware targets are physical aliases.

Test LUT: Cb/Cr swap (strong, instantly visible). flags=0x05 (GX80-proven).
Pure RAM: the plugin installs a hook, does not touch flash.

Output: archive/experiments/lut_probe/G95LDR.BIN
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

OUT_DIR = os.path.join(BASE, "archive/experiments/lut_probe")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "lut_probe_report.json")

PLUGIN_LOAD = 0x847D0000
HDR = 0x20
TRAMP_OFF = 0x100
STUB_OFF = 0x140
LUT_OFF = 0x200
LUT_NODES = 729
LUT_BYTES = LUT_NODES * 4

HOOK_VA = 0x840A7B2E          # PA of "bl 0x4227558"
HOOK_ORIG = 0xFD13F7FF        # bytes ff f7 13 fd
ORIG_FUNC = 0x840A7558        # PA of 0x4227558
TRAMP_VA = 0x847C0F00
STUB_VA = PLUGIN_LOAD + STUB_OFF
LUT_VA = PLUGIN_LOAD + LUT_OFF
SECTION = 0x075549B8 + 0x14E4
FLUSH_VA = 0x8424285E
MAGIC_SLOT = 0x847C0D80
STATUS_SLOT = 0x847C0D84
COUNT_SLOT = 0x847C0D88
UNIT_SLOT = 0x847C0D8C
MAGIC = 0x54314C55             # bytes 55 4c 31 54 = "UL1T"


def crc32_bitwise(data: bytes) -> int:
    crc = 0xFFFFFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xEDB88320 if crc & 1 else crc >> 1
    return crc ^ 0xFFFFFFFF


def build_test_lut(swap: bool = True) -> bytes:
    """729x3 table {Y,Cb,Cr}, 0..63, then pack like NOVA's lut3d_pack."""
    lut = bytearray(LUT_NODES * 3)
    for iy in range(9):
        for icb in range(9):
            for icr in range(9):
                y = min(iy * 8, 63)
                cb = min(icb * 8, 63)
                cr = min(icr * 8, 63)
                idx = ((iy * 9 + icb) * 9 + icr) * 3
                if swap:
                    lut[idx:idx + 3] = bytes((y, cr, cb))
                else:
                    lut[idx:idx + 3] = bytes((y, cb, cr))
    grp_order = (0, 4, 1, 2, 5, 6, 3, 7)
    packed = bytearray(LUT_BYTES)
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
    assert n == LUT_NODES, n
    return bytes(packed)


def assemble(src: list[str], addr: int, label: str) -> bytes:
    from keystone import Ks, KS_ARCH_ARM, KS_MODE_THUMB
    ks = Ks(KS_ARCH_ARM, KS_MODE_THUMB)
    enc, _ = ks.asm("\n".join(src), addr)
    if enc is None:
        raise SystemExit(f"{label} assembly failed")
    return bytes(enc)


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    lut = build_test_lut(swap=True)

    # ---- trampoline (executes at TRAMP_VA) ----
    tramp_src = [
        "push {r0-r11, lr}",
        "sub sp, #4",
        f"movw r12, #{(STUB_VA + 1) & 0xffff:#x}",
        f"movt r12, #{((STUB_VA + 1) >> 16) & 0xffff:#x}",
        "blx r12",
        "ldr r0, [sp, #4]",
        "ldr r1, [sp, #8]",
        "ldr r2, [sp, #0xc]",
        "ldr r3, [sp, #0x10]",
        f"bl #{ORIG_FUNC:#x}",
        "add sp, #4",
        "pop {r0-r11, lr}",
        "bx lr",
    ]
    tramp = assemble(tramp_src, TRAMP_VA, "trampoline")
    assert len(tramp) <= 0x30, hex(len(tramp))

    # ---- edit stub (executes at STUB_VA) ----
    stub_src = [
        "push {r0-r7, lr}",
        f"movw r0, #{SECTION & 0xffff:#x}",
        f"movt r0, #{SECTION >> 16:#x}",
        "movs r1, #5",
        "strb r1, [r0, #4]",
        "movs r1, #0",
        "strh r1, [r0, #6]",
        "movs r1, #7",
        "str r1, [r0, #8]",
        f"movw r1, #{LUT_VA & 0xffff:#x}",
        f"movt r1, #{LUT_VA >> 16:#x}",
        "adds r0, #0xc",
        f"movw r2, #{LUT_NODES:#x}",
        "copy_lut:",
        "ldr r3, [r1], #4",
        "str r3, [r0], #4",
        "subs r2, #1",
        "bne copy_lut",
        # r0 == section + 0xB70 now
        "movw r3, #0x0001",
        "movt r3, #0x4c00",
        "str r3, [r0]",
        "movw r3, #0x5800",
        "movt r3, #0x4c33",
        "str r3, [r0, #4]",
        # diagnostics
        f"movw r4, #{COUNT_SLOT & 0xffff:#x}",
        f"movt r4, #{COUNT_SLOT >> 16:#x}",
        "ldr r5, [r4]",
        "adds r5, #1",
        "str r5, [r4]",
        f"movw r6, #{SECTION & 0xffff:#x}",
        f"movt r6, #{SECTION >> 16:#x}",
        "ldrb r6, [r6]",
        f"movw r7, #{UNIT_SLOT & 0xffff:#x}",
        f"movt r7, #{UNIT_SLOT >> 16:#x}",
        "strb r6, [r7]",
        "pop {r0-r7, pc}",
    ]
    stub = assemble(stub_src, STUB_VA, "stub")
    assert len(stub) <= (LUT_OFF - STUB_OFF), (len(stub), LUT_OFF - STUB_OFF)

    # ---- installer (entry at PLUGIN_LOAD+0x20) ----
    new_bl = assemble([f"bl #{TRAMP_VA:#x}"], HOOK_VA, "hook bl")
    assert len(new_bl) == 4
    bl_word = struct.unpack("<I", new_bl)[0]
    inst_src = [
        "push {r4-r11, lr}",
        # magic
        f"movw r0, #{MAGIC_SLOT & 0xffff:#x}",
        f"movt r0, #{MAGIC_SLOT >> 16:#x}",
        f"movw r1, #{MAGIC & 0xffff:#x}",
        f"movt r1, #{MAGIC >> 16:#x}",
        "str r1, [r0]",
        # verify hook bytes
        f"movw r0, #{HOOK_VA & 0xffff:#x}",
        f"movt r0, #{HOOK_VA >> 16:#x}",
        "ldr r1, [r0]",
        f"movw r2, #{HOOK_ORIG & 0xffff:#x}",
        f"movt r2, #{HOOK_ORIG >> 16:#x}",
        "cmp r1, r2",
        "beq do_install",
        f"movw r2, #{bl_word & 0xffff:#x}",
        f"movt r2, #{bl_word >> 16:#x}",
        "cmp r1, r2",
        "beq already_installed",
        "b install_fail",
        "do_install:",
        # copy trampoline to TRAMP_VA
        f"movw r0, #{TRAMP_VA & 0xffff:#x}",
        f"movt r0, #{TRAMP_VA >> 16:#x}",
        f"movw r1, #{(PLUGIN_LOAD + TRAMP_OFF) & 0xffff:#x}",
        f"movt r1, #{(PLUGIN_LOAD + TRAMP_OFF) >> 16:#x}",
        f"movs r2, #{(len(tramp) + 3) // 4:#x}",
        "copy_tramp:",
        "ldr r3, [r1], #4",
        "str r3, [r0], #4",
        "subs r2, #1",
        "bne copy_tramp",
        # patch the hook with BL to trampoline
        f"movw r0, #{HOOK_VA & 0xffff:#x}",
        f"movt r0, #{HOOK_VA >> 16:#x}",
        f"movw r1, #{bl_word & 0xffff:#x}",
        f"movt r1, #{bl_word >> 16:#x}",
        "str r1, [r0]",
        # flush caches via the firmware wrapper
        f"bl #{FLUSH_VA:#x}",
        # status ok
        f"movw r0, #{STATUS_SLOT & 0xffff:#x}",
        f"movt r0, #{STATUS_SLOT >> 16:#x}",
        "movs r1, #0xa5",
        "str r1, [r0]",
        "b install_done",
        "already_installed:",
        f"movw r0, #{STATUS_SLOT & 0xffff:#x}",
        f"movt r0, #{STATUS_SLOT >> 16:#x}",
        "movs r1, #0xa6",
        "str r1, [r0]",
        "b install_done",
        "install_fail:",
        f"movw r0, #{STATUS_SLOT & 0xffff:#x}",
        f"movt r0, #{STATUS_SLOT >> 16:#x}",
        "movs r1, #0xee",
        "str r1, [r0]",
        "install_done:",
        "pop {r4-r11, pc}",
    ]
    inst = assemble(inst_src, PLUGIN_LOAD + HDR, "installer")
    assert len(inst) <= (TRAMP_OFF - HDR), (len(inst), TRAMP_OFF - HDR)

    # ---- assemble plugin image ----
    blob = bytearray(LUT_OFF + LUT_BYTES)
    blob[HDR:HDR + len(inst)] = inst
    blob[TRAMP_OFF:TRAMP_OFF + len(tramp)] = tramp
    blob[STUB_OFF:STUB_OFF + len(stub)] = stub
    blob[LUT_OFF:LUT_OFF + LUT_BYTES] = lut

    size = len(blob)
    hdr = bytearray(HDR)
    hdr[0:4] = b"G95P"
    struct.pack_into("<HHIIIIII", hdr, 4, 1, HDR, size, HDR,
                     PLUGIN_LOAD, 0, 1, 0)
    blob[0:HDR] = hdr
    crc = crc32_bitwise(bytes(blob))
    assert crc == (zlib.crc32(bytes(blob)) & 0xFFFFFFFF)
    struct.pack_into("<I", blob, 0x14, crc)
    check = bytearray(blob)
    struct.pack_into("<I", check, 0x14, 0)
    assert crc32_bitwise(bytes(check)) == crc
    open(OUT, "wb").write(bytes(blob))

    report = {
        "plugin": OUT,
        "size": size,
        "sha256": hashlib.sha256(bytes(blob)).hexdigest(),
        "hook_va": hex(HOOK_VA),
        "hook_orig": hex(HOOK_ORIG),
        "new_bl_bytes": new_bl.hex(),
        "tramp_va": hex(TRAMP_VA),
        "tramp_len": len(tramp),
        "stub_va": hex(STUB_VA),
        "stub_len": len(stub),
        "lut_va": hex(LUT_VA),
        "lut_test": "Cb/Cr swap",
        "section": hex(SECTION),
        "flags": 5,
        "mode": 7,
    }
    open(REPORT, "w", encoding="utf-8").write(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    print("built", OUT)


if __name__ == "__main__":
    main()
