#!/usr/bin/env python3
"""G95 LUT probe v2: hook + SD-card logging (survives reboot).

v1 wrote diagnostics only to RAM; entering service mode reloads the program
image and wipes them. v2 logs to A:\\LUTLOG.TXT on every key press, so we can
see whether the installer ran and what the image-job counter was.

Plugin layout (loaded at PA 0x847D0000):
  0x0000  G95P header
  0x0020  installer (logs status/counter/unit/hook to A:\\LUTLOG.TXT, then
          installs the trampoline + hook if needed)
  0x0140  trampoline bytes (copied to PA 0x847C0F00)
  0x0180  edit stub (called per image job; writes the LUT section)
  0x0200  729-node packed test LUT (Cb/Cr swap)
  0x0E00  path "A:\\LUTLOG.TXT"
  0x0E20  20-byte log record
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

OUT_DIR = os.path.join(BASE, "archive/experiments/lut_probe2")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "lut_probe2_report.json")

PLUGIN_LOAD = 0x847D0000
HDR = 0x20
TRAMP_OFF = 0x140
STUB_OFF = 0x180
LUT_OFF = 0x200
PATH_OFF = 0xE00
REC_OFF = 0xE20
TOTAL = 0xE40
LUT_NODES = 729
LUT_BYTES = LUT_NODES * 4

HOOK_VA = 0x840A7B2E          # PA of "bl 0x4227558"
HOOK_ORIG = 0xFD13F7FF        # bytes ff f7 13 fd
ORIG_FUNC = 0x840A7558        # PA of 0x4227558
TRAMP_VA = 0x847C0F00
STUB_VA = PLUGIN_LOAD + STUB_OFF
LUT_VA = PLUGIN_LOAD + LUT_OFF
PATH_VA = PLUGIN_LOAD + PATH_OFF
REC_VA = PLUGIN_LOAD + REC_OFF
SECTION = 0x075549B8 + 0x14E4
FLUSH_VA = 0x8424285E
MAGIC_SLOT = 0x847C0D80
STATUS_SLOT = 0x847C0D84
COUNT_SLOT = 0x847C0D88
UNIT_SLOT = 0x847C0D8C
MAGIC = 0x54324C55             # 'LUT2' little-endian

PARSE_VA = 0x841FF534
OPEN_WRITE_VA = 0x84168268
FS_WRITE_VA = 0x84168552
CLOSE_VA = 0x8416839E

PATH_BYTES = b"A:" + bytes([92]) + b"LUTLOG.TXT" + bytes([0])


def crc32_bitwise(data: bytes) -> int:
    crc = 0xFFFFFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xEDB88320 if crc & 1 else crc >> 1
    return crc ^ 0xFFFFFFFF


def build_test_lut(swap: bool = True) -> bytes:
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
        "movw r3, #0x0001",
        "movt r3, #0x4c00",
        "str r3, [r0]",
        "movw r3, #0x5800",
        "movt r3, #0x4c33",
        "str r3, [r0, #4]",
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

    new_bl = assemble([f"bl #{TRAMP_VA:#x}"], HOOK_VA, "hook bl")
    assert len(new_bl) == 4
    bl_word = struct.unpack("<I", new_bl)[0]

    inst_src = [
        "push {r4-r11, lr}",
        "sub sp, #0x104",
        # magic
        f"movw r0, #{MAGIC_SLOT & 0xffff:#x}",
        f"movt r0, #{MAGIC_SLOT >> 16:#x}",
        f"movw r1, #{MAGIC & 0xffff:#x}",
        f"movt r1, #{MAGIC >> 16:#x}",
        "str r1, [r0]",
        # hook word -> r6
        f"movw r0, #{HOOK_VA & 0xffff:#x}",
        f"movt r0, #{HOOK_VA >> 16:#x}",
        "ldr r6, [r0]",
        # status: original -> A5, ours -> A6, other -> EE
        f"movw r2, #{HOOK_ORIG & 0xffff:#x}",
        f"movt r2, #{HOOK_ORIG >> 16:#x}",
        "cmp r6, r2",
        "beq st_install",
        f"movw r2, #{bl_word & 0xffff:#x}",
        f"movt r2, #{bl_word >> 16:#x}",
        "cmp r6, r2",
        "beq st_already",
        "movs r4, #0xee",
        "b st_store",
        "st_install:",
        "movs r4, #0xa5",
        "b st_store",
        "st_already:",
        "movs r4, #0xa6",
        "st_store:",
        f"movw r0, #{STATUS_SLOT & 0xffff:#x}",
        f"movt r0, #{STATUS_SLOT >> 16:#x}",
        "str r4, [r0]",
        # build log record at REC_VA
        f"movw r5, #{REC_VA & 0xffff:#x}",
        f"movt r5, #{REC_VA >> 16:#x}",
        f"movw r0, #{MAGIC & 0xffff:#x}",
        f"movt r0, #{MAGIC >> 16:#x}",
        "str r0, [r5]",
        "str r4, [r5, #4]",
        f"movw r0, #{COUNT_SLOT & 0xffff:#x}",
        f"movt r0, #{COUNT_SLOT >> 16:#x}",
        "ldr r0, [r0]",
        "str r0, [r5, #8]",
        f"movw r0, #{UNIT_SLOT & 0xffff:#x}",
        f"movt r0, #{UNIT_SLOT >> 16:#x}",
        "ldrb r0, [r0]",
        "str r0, [r5, #0xc]",
        "str r6, [r5, #0x10]",
        # parse path
        f"movw r0, #{PATH_VA & 0xffff:#x}",
        f"movt r0, #{PATH_VA >> 16:#x}",
        "add r1, sp, #0xac",
        "add r2, sp, #0xb0",
        f"bl #{PARSE_VA:#x}",
        # open for write (existing file)
        "movs r0, #1",
        "str r0, [sp]",
        "movs r0, #0",
        "str r0, [sp, #4]",
        "ldr r0, [sp, #0xac]",
        "add r1, sp, #0xa4",
        "ldr r2, [sp, #0xb0]",
        "movs r3, #1",
        f"bl #{OPEN_WRITE_VA:#x}",
        "cmp r0, #0",
        "bne fs_done",
        # write 20 bytes
        "movs r0, #0",
        "str r0, [sp]",
        "str r0, [sp, #4]",
        "ldr r0, [sp, #0xa4]",
        f"movw r1, #{REC_VA & 0xffff:#x}",
        f"movt r1, #{REC_VA >> 16:#x}",
        "movs r2, #0x14",
        "add r3, sp, #0x20",
        f"bl #{FS_WRITE_VA:#x}",
        # close
        "ldr r0, [sp, #0xa4]",
        "movs r1, #0",
        f"bl #{CLOSE_VA:#x}",
        "bl #0x8424285E",
        "fs_done:",
        # install hook only if status == A5
        "cmp r4, #0xa5",
        "bne install_done",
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
        f"movw r0, #{HOOK_VA & 0xffff:#x}",
        f"movt r0, #{HOOK_VA >> 16:#x}",
        f"movw r1, #{bl_word & 0xffff:#x}",
        f"movt r1, #{bl_word >> 16:#x}",
        "str r1, [r0]",
        "bl #0x8424285E",
        "install_done:",
        "add sp, #0x104",
        "pop {r4-r11, pc}",
    ]
    inst = assemble(inst_src, PLUGIN_LOAD + HDR, "installer")
    assert len(inst) <= (TRAMP_OFF - HDR), (len(inst), TRAMP_OFF - HDR)

    blob = bytearray(TOTAL)
    blob[HDR:HDR + len(inst)] = inst
    blob[TRAMP_OFF:TRAMP_OFF + len(tramp)] = tramp
    blob[STUB_OFF:STUB_OFF + len(stub)] = stub
    blob[LUT_OFF:LUT_OFF + LUT_BYTES] = lut
    blob[PATH_OFF:PATH_OFF + len(PATH_BYTES)] = PATH_BYTES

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
        "new_bl_bytes": new_bl.hex(),
        "tramp_len": len(tramp),
        "stub_len": len(stub),
        "inst_len": len(inst),
        "path": PATH_BYTES.decode("latin1"),
        "section": hex(SECTION),
        "flags": 5,
        "mode": 7,
        "log_record": "20 bytes: 'LUT2', status, counter, unit, hook_word",
    }
    open(REPORT, "w", encoding="utf-8").write(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    print("built", OUT)


if __name__ == "__main__":
    main()
