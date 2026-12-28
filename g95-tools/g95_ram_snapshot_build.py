#!/usr/bin/env python3
"""Build the G95 RAM snapshot diagnostic plugin (read-only hot path).

The plugin installs the same postboot1 0x847F0034 hook. On a configured
press/release event pair it requests one loader reload; the installer writes
a snapshot of three low-DRAM regions to A:\\G95RAM<N>.BIN. The hook itself
only writes RAM flags/guard; all FS work happens in the loader context.

Snapshot file:
  0x00 'G95R' 0x04 u32 seq 0x08 u32 count 0x0C u32 header_size
  0x10 3 x {u32 addr, u32 size} 0x28..0x3F zero
  then the three regions concatenated.

Regions (all < 0x10000000, so FS write can read them directly):
  0x04970000 0x00100000  (program BSS start)
  0x05E00000 0x00400000  (RTOS / A: handle area)
  0x06C00000 0x00030000  (UI task stack area)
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
import g95_lut_selector_build as S                                # noqa: E402

OUT_DIR = os.environ.get("G95_SNAP_OUTDIR",
                         os.path.join(BASE, "archive/experiments/ram_snapshot"))
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "ram_snapshot_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT
HDR = 0x20
INST_OFF = 0x020
INST_MAX = 0x400
SYNC_OFF = 0x440
SYNC_MAX = 0x80
TRAMP_OFF = 0x4C0
TRAMP_MAX = 0x80
PATH_OFF = 0x560
PATH_STRIDE = 15
PATH_COUNT = 4
REGION_OFF = 0x5A0
HELPER_OFF = 0x5E0
PLUGIN_SIZE = 0x600

INST_VA = PLUGIN_LOAD + INST_OFF
SYNC_VA = PLUGIN_LOAD + SYNC_OFF
TRAMP_VA = A.LOADER_BRIDGE_RT + 0xF00          # 0x847C0F00
HELPER_VA = PLUGIN_LOAD + HELPER_OFF

HOOK_VA = 0x847F0034
HOOK_ORIG_WORD = 0x22149905                    # bytes 05 99 14 22
SNAP_SEQ = 0x847C0DA0
SNAP_ARMED = 0x847C0DA4
SNAP_REQ = 0x847C0DA8
SNAP_INIT = 0x847C0DAC
GUARD_VA = 0x847C0E00
LOWBUF = 0x0639A140

R0_ADDR, R0_SIZE = 0x04970000, 0x00100000
R1_ADDR, R1_SIZE = 0x05E00000, 0x00400000
R2_ADDR, R2_SIZE = 0x06C00000, 0x00030000

PRESS_TYPE = int(os.environ.get("G95_SNAP_PRESS", "0x6D106"), 16)
RELEASE_TYPE = int(os.environ.get("G95_SNAP_RELEASE", "0x6D107"), 16)
SIMPLE = int(os.environ.get("G95_SNAP_SIMPLE", "0")) != 0

FS_PARSE = A.program_link_to_runtime(0x0437F534)
FS_OPEN = A.program_link_to_runtime(0x042E8268)
FS_WRITE = A.program_link_to_runtime(0x042E8552)
FS_CLOSE = A.program_link_to_runtime(0x042E839E)
FS_FLUSH = A.program_link_to_runtime(0x043C285E)
DCACHE_CLEAN = A.program_link_to_runtime(0x044CAFFC)

PATHS = b"".join(
    b"A:" + bytes([92]) + f"G95RAM{i}.BIN".encode() + bytes([0])
    for i in range(PATH_COUNT))
assert len(PATHS) == PATH_COUNT * PATH_STRIDE, len(PATHS)


def build_tramp() -> bytes:
    if SIMPLE:
        src = [
            "push {r0, r3, lr}",
            "ldr r1, [sp, #0x20]",
            "cbz r1, snap_done_s",
            "ldr r2, [r1, #8]",
            *S.mm("r0", PRESS_TYPE),
            "cmp r2, r0",
            "bne snap_done_s",
            *S.mm("r3", SNAP_REQ),
            "ldr r0, [r3]",
            "cmp r0, #0",
            "bne snap_done_s",
            "movs r0, #1",
            "str r0, [r3]",
            *S.mm("r3", GUARD_VA),
            "movs r0, #0",
            "str r0, [r3]",
            "snap_done_s:",
            "ldr r1, [sp, #0x20]",
            "movs r2, #0x14",
            "pop {r0, r3, pc}",
        ]
        return S.assemble(src, TRAMP_VA, "simple snapshot trampoline")
    src = [
        "push {r0, r3, lr}",
        "ldr r1, [sp, #0x20]",
        "cbz r1, snap_done",
        "ldr r2, [r1, #8]",                  # event type
        *S.mm("r3", SNAP_ARMED),
        *S.mm("r0", RELEASE_TYPE),
        "cmp r2, r0",
        "bne snap_press",
        "movs r0, #1",
        "str r0, [r3]",                      # armed = 1
        "b snap_done",
        "snap_press:",
        *S.mm("r0", PRESS_TYPE),
        "cmp r2, r0",
        "bne snap_done",
        "ldr r0, [r3]",                      # armed?
        "cmp r0, #0",
        "beq snap_done",
        *S.mm("r3", SNAP_REQ),
        "ldr r0, [r3]",                      # already requested?
        "cmp r0, #0",
        "bne snap_done",
        "movs r0, #1",
        "str r0, [r3]",                      # req = 1
        *S.mm("r3", SNAP_ARMED),
        "movs r0, #0",
        "str r0, [r3]",                      # armed = 0
        *S.mm("r3", GUARD_VA),
        "str r0, [r3]",                      # request one reload
        "snap_done:",
        "ldr r1, [sp, #0x20]",
        "movs r2, #0x14",
        "pop {r0, r3, pc}",
    ]
    return S.assemble(src, TRAMP_VA, "snapshot trampoline")


def build_sync() -> bytes:
    src = [
        "push {r4-r7, lr}",
        *S.mm("r0", PLUGIN_LOAD), *S.mm("r1", PLUGIN_SIZE),
        *S.mm("r12", DCACHE_CLEAN), "blx r12",
        *S.mm("r0", TRAMP_VA), "movs r1, #0x80",
        *S.mm("r12", DCACHE_CLEAN), "blx r12",
        *S.mm("r0", HOOK_VA & ~0x3F), "movs r1, #0x80",
        *S.mm("r12", DCACHE_CLEAN), "blx r12",
        *S.mm("r12", HELPER_VA), "blx r12",
        "pop {r4-r7, pc}",
    ]
    return S.assemble(src, SYNC_VA, "snapshot sync")


def build_helper() -> bytes:
    src = """
        mov r0, #0
        mcr p15, 0, r0, c7, c1, 0
        mcr p15, 0, r0, c7, c1, 6
        mcr p15, 0, r0, c7, c10, 4
        mcr p15, 0, r0, c7, c5, 4
        bx lr
    """
    return S.assemble_arm(src, HELPER_VA, "snapshot helper")


def build_installer(new_bl_word: int) -> bytes:
    src = [
        "push {r4-r11, lr}",
        "sub sp, #0x40",
        # first load?
        *S.mm("r4", SNAP_INIT),
        "ldr r0, [r4]",
        "cmp r0, #0",
        "bne snap_have_init",
        "movs r0, #1",
        "str r0, [r4]",
        *S.mm("r4", SNAP_SEQ),
        "movs r0, #0",
        "str r0, [r4]",
        *S.mm("r4", SNAP_ARMED),
        "str r0, [r4]",
        *S.mm("r4", SNAP_REQ),
        "str r0, [r4]",
        "movs r5, #0",                       # seq = 0
        "b snap_build",
        "snap_have_init:",
        *S.mm("r4", SNAP_REQ),
        "ldr r0, [r4]",
        "cmp r0, #0",
        "beq snap_install",                  # no request -> only hook
        "movs r0, #0",
        "str r0, [r4]",                      # clear request
        *S.mm("r4", SNAP_SEQ),
        "ldr r5, [r4]",
        "cmp r5, #4",
        "blo snap_build",
        "movs r5, #0",
        "snap_build:",
        # header in LOWBUF
        *S.mm("r8", LOWBUF),
        "movw r0, #0x3947",
        "movt r0, #0x5235",                  # 'G95R'
        "str r0, [r8]",
        "str r5, [r8, #4]",
        "movs r0, #3",
        "str r0, [r8, #8]",
        "movs r0, #0x40",
        "str r0, [r8, #0xC]",
        *S.mm("r0", R0_ADDR), "str r0, [r8, #0x10]",
        *S.mm("r0", R0_SIZE), "str r0, [r8, #0x14]",
        *S.mm("r0", R1_ADDR), "str r0, [r8, #0x18]",
        *S.mm("r0", R1_SIZE), "str r0, [r8, #0x1C]",
        *S.mm("r0", R2_ADDR), "str r0, [r8, #0x20]",
        *S.mm("r0", R2_SIZE), "str r0, [r8, #0x24]",
        "movs r0, #0",
        "str r0, [r8, #0x28]",
        "str r0, [r8, #0x2C]",
        "str r0, [r8, #0x30]",
        "str r0, [r8, #0x34]",
        "str r0, [r8, #0x38]",
        "str r0, [r8, #0x3C]",
        # path = PATH_OFF + seq*15
        *S.mm("r6", PLUGIN_LOAD + PATH_OFF),
        "movs r0, #15",
        "muls r0, r5, r0",
        "add r6, r6, r0",
        "mov r0, r6",
        "add r1, sp, #0x2c",
        "add r2, sp, #0x30",
        f"bl #{FS_PARSE:#x}",
        "movs r0, #1",
        "str r0, [sp]",
        "movs r0, #0",
        "str r0, [sp, #4]",
        "ldr r0, [sp, #0x2c]",
        "add r1, sp, #0x24",
        "ldr r2, [sp, #0x30]",
        "movs r3, #1",
        f"bl #{FS_OPEN:#x}",
        "cmp r0, #0",
        "bne snap_install",
        # write header
        "movs r0, #0",
        "str r0, [sp]",
        "str r0, [sp, #4]",
        "ldr r0, [sp, #0x24]",
        "mov r1, r8",
        "movs r2, #0x40",
        "add r3, sp, #0x20",
        f"bl #{FS_WRITE:#x}",
        # three regions
        *S.mm("r9", PLUGIN_LOAD + REGION_OFF),
        "movs r7, #3",
        "snap_region:",
        "ldr r10, [r9]",
        "ldr r11, [r9, #4]",
        "adds r9, #8",
        "snap_chunk:",
        "movs r2, #0x10000",
        "cmp r11, r2",
        "bhs snap_chunk_ok",
        "mov r2, r11",
        "snap_chunk_ok:",
        "mov r6, r2",
        "movs r0, #0",
        "str r0, [sp]",
        "str r0, [sp, #4]",
        "ldr r0, [sp, #0x24]",
        "mov r1, r10",
        "add r3, sp, #0x20",
        f"bl #{FS_WRITE:#x}",
        "add r10, r10, r6",
        "subs r11, r11, r6",
        "bne snap_chunk",
        "subs r7, r7, #1",
        "bne snap_region",
        # close + flush
        "ldr r0, [sp, #0x24]",
        "movs r1, #0",
        f"bl #{FS_CLOSE:#x}",
        f"bl #{FS_FLUSH:#x}",
        # seq++
        *S.mm("r4", SNAP_SEQ),
        "adds r5, r5, #1",
        "cmp r5, #4",
        "blo snap_store",
        "movs r5, #0",
        "snap_store:",
        "str r5, [r4]",
        "snap_install:",
        # hook install (idempotent)
        *S.mm("r4", HOOK_VA),
        "ldr r0, [r4]",
        *S.mm("r1", HOOK_ORIG_WORD),
        "cmp r0, r1",
        "beq snap_do_install",
        *S.mm("r1", new_bl_word),
        "cmp r0, r1",
        "beq snap_done",
        "b snap_done",
        "snap_do_install:",
        *S.mm("r5", TRAMP_VA),
        *S.mm("r6", PLUGIN_LOAD + TRAMP_OFF),
        "movs r0, #0x20",                    # 0x80 bytes / 4
        "snap_copy:",
        "ldr r1, [r6], #4",
        "str r1, [r5], #4",
        "subs r0, #1",
        "bne snap_copy",
        *S.mm("r4", HOOK_VA),
        *S.mm("r1", new_bl_word),
        "str r1, [r4]",
        f"bl #{SYNC_VA:#x}",
        "snap_done:",
        "add sp, #0x40",
        "pop {r4-r11, pc}",
    ]
    return S.assemble(src, INST_VA, "snapshot installer")


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    new_bl = S.assemble([f"bl #{TRAMP_VA:#x}"], HOOK_VA, "hook bl")
    assert len(new_bl) == 4
    new_bl_word = struct.unpack("<I", new_bl)[0]

    tramp = build_tramp()
    sync = build_sync()
    helper = build_helper()
    inst = S.fix_external_bls(
        build_installer(new_bl_word), INST_VA,
        [FS_PARSE, FS_OPEN, FS_WRITE, FS_WRITE, FS_CLOSE, FS_FLUSH, SYNC_VA])

    assert len(tramp) <= TRAMP_MAX, hex(len(tramp))
    assert len(sync) <= SYNC_MAX, hex(len(sync))
    assert len(helper) <= 0x20, hex(len(helper))
    assert len(inst) <= INST_MAX, hex(len(inst))

    blob = bytearray(PLUGIN_SIZE)
    blob[INST_OFF:INST_OFF + len(inst)] = inst
    blob[SYNC_OFF:SYNC_OFF + len(sync)] = sync
    blob[TRAMP_OFF:TRAMP_OFF + len(tramp)] = tramp
    blob[PATH_OFF:PATH_OFF + len(PATHS)] = PATHS
    regions = struct.pack("<6I", R0_ADDR, R0_SIZE, R1_ADDR, R1_SIZE,
                          R2_ADDR, R2_SIZE)
    blob[REGION_OFF:REGION_OFF + len(regions)] = regions
    blob[HELPER_OFF:HELPER_OFF + len(helper)] = helper

    assert INST_OFF + len(inst) <= SYNC_OFF
    assert SYNC_OFF + len(sync) <= TRAMP_OFF
    assert TRAMP_OFF + len(tramp) <= PATH_OFF
    assert PATH_OFF + len(PATHS) <= REGION_OFF
    assert REGION_OFF + len(regions) <= HELPER_OFF
    assert HELPER_OFF + len(helper) <= PLUGIN_SIZE

    hdr = bytearray(HDR)
    hdr[0:4] = b"G95P"
    struct.pack_into("<HHIIIIII", hdr, 4, 1, HDR, PLUGIN_SIZE, HDR,
                     PLUGIN_LOAD, 0, 1, 1)
    blob[0:HDR] = hdr
    crc = S.crc32_bitwise(bytes(blob))
    assert crc == (zlib.crc32(bytes(blob)) & 0xFFFFFFFF)
    struct.pack_into("<I", blob, 0x14, crc)
    check = bytearray(blob)
    struct.pack_into("<I", check, 0x14, 0)
    assert S.crc32_bitwise(bytes(check)) == crc
    open(OUT, "wb").write(bytes(blob))

    rep = {
        "plugin": OUT, "size": PLUGIN_SIZE,
        "sha256": hashlib.sha256(bytes(blob)).hexdigest(),
        "hook_va": hex(HOOK_VA), "hook_orig": hex(HOOK_ORIG_WORD),
        "new_bl": new_bl.hex(), "new_bl_word": hex(new_bl_word),
        "tramp_va": hex(TRAMP_VA), "sync_va": hex(SYNC_VA),
        "press_type": hex(PRESS_TYPE), "release_type": hex(RELEASE_TYPE),
        "simple": SIMPLE,
        "regions": [[hex(R0_ADDR), hex(R0_SIZE)],
                    [hex(R1_ADDR), hex(R1_SIZE)],
                    [hex(R2_ADDR), hex(R2_SIZE)]],
        "paths": [p.rstrip(b"\0").decode("latin1") for p in
                  [PATHS[i * PATH_STRIDE:(i + 1) * PATH_STRIDE]
                   for i in range(PATH_COUNT)]],
        "installer_len": len(inst), "sync_len": len(sync),
        "tramp_len": len(tramp),
        "layout": {"inst": hex(INST_OFF), "sync": hex(SYNC_OFF),
                   "tramp": hex(TRAMP_OFF), "paths": hex(PATH_OFF),
                   "regions": hex(REGION_OFF), "helper": hex(HELPER_OFF)},
    }
    open(REPORT, "w", encoding="utf-8").write(json.dumps(rep, indent=2))
    print(json.dumps(rep, indent=2))
    print("built", OUT)


if __name__ == "__main__":
    main()
