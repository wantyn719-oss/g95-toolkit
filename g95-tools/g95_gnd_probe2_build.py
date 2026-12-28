#!/usr/bin/env python3
"""G95 GND probe v6a — READ-ONLY, zero load-time file I/O (new file).

Design goals (after the 2026-12-22 freezes):
  * the installer NEVER touches postboot2 and NEVER does file I/O;
  * the installer only reads the program-side dispatcher word, writes a small
    ring inside the plugin window (0x847E0000) and, if the word matches,
    replaces that one BL with a BL to our hook (NOVA-style, proven safe);
  * the hook runs from the program UI dispatcher and, on its first call:
        1. writes A:\\GNDPROBE.BIN  (installer markers, before any risky read)
        2. reads postboot2 0x84E7B414 / 0x84E7B418 (the would-be patch site)
        3. re-reads the hook site
        4. writes A:\\GNDPROBE2.BIN (read-back words)
    then tail-calls the original dispatcher target.
  * if step 2 faults, A:\\GNDPROBE.BIN still proves installer + hook + FS work.

No postboot2 write is ever performed by this plugin. A power cycle removes it.

Usage:  python g95-tools/g95_gnd_probe2_build.py
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import sys
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_lut_selector_build as S                                # noqa: E402

OUTDIR = os.path.join(ROOT, "archive", "experiments", "gnd_probe2")
OUT = os.path.join(OUTDIR, "G95LDR.BIN")
REPORT = os.path.join(OUTDIR, "gnd_probe2_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT          # 0x847D0000
HDR = 0x20
INST_OFF = 0x020
HOOK_OFF = 0x100
DUMP1_OFF = 0x1C0
DUMP2_OFF = 0x2C0
PATH1_OFF = 0x480
PATH2_OFF = 0x4A0
PLUGIN_SIZE = 0x600

INST_VA = PLUGIN_LOAD + INST_OFF
HOOK_VA = PLUGIN_LOAD + HOOK_OFF
DUMP1_VA = PLUGIN_LOAD + DUMP1_OFF
DUMP2_VA = PLUGIN_LOAD + DUMP2_OFF
PATH1_VA = PLUGIN_LOAD + PATH1_OFF
PATH2_VA = PLUGIN_LOAD + PATH2_OFF

RING_VA = 0x847E0000
RING_BYTES = 64
MAGIC = 0x47504E32                      # 'GNP2'

EVENT_HOOK = A.program_link_to_runtime(0x0445AF82)     # 0x842DAF82
EVENT_TARGET = A.program_link_to_runtime(0x0445A828)   # 0x842DA828
EVENT_ORIG = 0xFC51F7FF                 # bl 0x842DA828 (verified in file)
PROG_HOOK_PAGE = A.program_link_to_runtime(0x04450000)  # 0x842D0000

PB_SITE = 0x84E7B414                    # still input path (read only!)
PB_EXPECT0 = 0xE5940068
PB_EXPECT1 = 0xE596201C

FS_PARSE, FS_OPEN = S.FS_PARSE, S.FS_OPEN
FS_WRITE, FS_CLOSE, FS_FLUSH = S.FS_WRITE, S.FS_CLOSE, S.FS_FLUSH
DCACHE, ICACHE = S.DCACHE, S.ICACHE
LOWBUF = S.LOWBUF

PATH1 = b"A:\\GNDPROBE.BIN\x00"
PATH2 = b"A:\\GNDPROBE2.BIN\x00"


def build_dump(path_va: int, label: str) -> bytes:
    src = [
        "push {r4-r7, lr}",
        "sub sp, #0x40",
        *S.mm("r0", RING_VA),
        *S.mm("r1", LOWBUF),
        f"movs r2, #{RING_BYTES}",
        f"{label}_copy:",
        "ldrb r3, [r0], #1",
        "strb r3, [r1], #1",
        "subs r2, r2, #1",
        f"bne {label}_copy",
        *S.mm("r0", path_va),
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
        f"bne {label}_done",
        "movs r0, #0",
        "str r0, [sp]",
        "str r0, [sp, #4]",
        "ldr r0, [sp, #0x24]",
        *S.mm("r1", LOWBUF),
        f"movs r2, #{RING_BYTES}",
        "add r3, sp, #0x20",
        f"bl #{FS_WRITE:#x}",
        "ldr r0, [sp, #0x24]",
        "movs r1, #0",
        f"bl #{FS_CLOSE:#x}",
        f"bl #{FS_FLUSH:#x}",
        f"{label}_done:",
        "add sp, #0x40",
        "pop {r4-r7, pc}",
    ]
    base = DUMP1_VA if label == "g2d1" else DUMP2_VA
    return S.fix_external_bls(S.assemble(src, base, label), base,
                              [FS_PARSE, FS_OPEN, FS_WRITE, FS_CLOSE, FS_FLUSH])


def build_hook() -> bytes:
    src = [
        "push {r0, r1, r2, r3, r4, lr}",
        *S.mm("r4", RING_VA),
        "ldr r0, [r4]",
        *S.mm("r1", MAGIC),
        "cmp r0, r1",
        "bne g2h_out",
        "ldr r0, [r4, #16]",
        "adds r0, r0, #1",
        "str r0, [r4, #16]",
        "ldr r0, [r4, #20]",
        "cmp r0, #0",
        "bne g2h_out",
        "movs r0, #1",
        "str r0, [r4, #20]",
        *S.mm("r12", DUMP1_VA | 1), "blx r12",
        *S.mm("r0", PB_SITE),
        "ldr r1, [r0]",
        "str r1, [r4, #24]",
        "ldr r1, [r0, #4]",
        "str r1, [r4, #28]",
        *S.mm("r0", EVENT_HOOK),
        "ldr r1, [r0]",
        "str r1, [r4, #32]",
        "movs r0, #2",
        "str r0, [r4, #20]",
        *S.mm("r12", DUMP2_VA | 1), "blx r12",
        "g2h_out:",
        "pop {r0, r1, r2, r3, r4, lr}",
        *S.mm("r12", EVENT_TARGET | 1), "bx r12",
    ]
    return S.assemble(src, HOOK_VA, "g2h")


def build_inst(bl_word: int) -> bytes:
    src = [
        "push {r4, r5, r6, lr}",
        *S.mm("r0", RING_VA),
        *S.mm("r1", MAGIC),
        "str r1, [r0]",
        "movs r1, #0",
        "str r1, [r0, #4]",
        "str r1, [r0, #8]",
        "str r1, [r0, #12]",
        "str r1, [r0, #16]",
        "str r1, [r0, #20]",
        "str r1, [r0, #24]",
        "str r1, [r0, #28]",
        "str r1, [r0, #32]",
        "str r1, [r0, #36]",
        *S.mm("r0", EVENT_HOOK),
        "ldr r1, [r0]",
        *S.mm("r2", RING_VA),
        "str r1, [r2, #8]",
        *S.mm("r3", EVENT_ORIG),
        "cmp r1, r3",
        "bne g2i_skip",
        *S.mm("r1", bl_word),
        "str r1, [r0]",
        *S.mm("r3", RING_VA),
        "movs r1, #1",
        "str r1, [r3, #12]",
        "g2i_skip:",
        *S.mm("r0", 0x847D0000),
        *S.mm("r1", 0x10000),
        *S.mm("r12", DCACHE), "blx r12",
        *S.mm("r0", PROG_HOOK_PAGE),
        *S.mm("r1", 0x1000),
        *S.mm("r12", DCACHE), "blx r12",
        *S.mm("r12", ICACHE), "blx r12",
        *S.mm("r0", RING_VA),
        "movs r1, #1",
        "str r1, [r0, #4]",
        "pop {r4, r5, r6, pc}",
    ]
    return S.assemble(src, INST_VA, "g2i")


def main() -> int:
    os.makedirs(OUTDIR, exist_ok=True)
    bl_enc = S.assemble(["bl #0x%08X" % HOOK_VA], EVENT_HOOK, "g2 bl")
    bl_word = struct.unpack("<I", bl_enc)[0]
    inst = build_inst(bl_word)
    hook = build_hook()
    d1 = build_dump(PATH1_VA, "g2d1")
    d2 = build_dump(PATH2_VA, "g2d2")

    blob = bytearray(PLUGIN_SIZE)
    blob[INST_OFF:INST_OFF + len(inst)] = inst
    blob[HOOK_OFF:HOOK_OFF + len(hook)] = hook
    blob[DUMP1_OFF:DUMP1_OFF + len(d1)] = d1
    blob[DUMP2_OFF:DUMP2_OFF + len(d2)] = d2
    blob[PATH1_OFF:PATH1_OFF + len(PATH1)] = PATH1
    blob[PATH2_OFF:PATH2_OFF + len(PATH2)] = PATH2

    assert INST_OFF + len(inst) <= HOOK_OFF, "inst overlaps hook"
    assert HOOK_OFF + len(hook) <= DUMP1_OFF, "hook overlaps dump1"
    assert DUMP1_OFF + len(d1) <= DUMP2_OFF, "dump1 overlaps dump2"
    assert DUMP2_OFF + len(d2) <= PATH1_OFF, "dump2 overlaps path1"
    assert PATH2_OFF + len(PATH2) <= PLUGIN_SIZE, "path2 overflows"

    hdr = bytearray(HDR)
    hdr[0:4] = b"G95P"
    struct.pack_into("<HHIIIIII", hdr, 4, 1, HDR, PLUGIN_SIZE, HDR,
                     PLUGIN_LOAD, 0, 1, 1)
    blob[0:HDR] = hdr
    crc = S.crc32_bitwise(bytes(blob))
    assert crc == (zlib.crc32(bytes(blob)) & 0xFFFFFFFF)
    struct.pack_into("<I", blob, 0x14, crc)
    open(OUT, "wb").write(bytes(blob))

    report = {
        "plugin": OUT,
        "size": PLUGIN_SIZE,
        "sha256": hashlib.sha256(bytes(blob)).hexdigest(),
        "inst_len": len(inst), "hook_len": len(hook),
        "dump1_len": len(d1), "dump2_len": len(d2),
        "ring_va": hex(RING_VA), "magic": hex(MAGIC),
        "event_hook": hex(EVENT_HOOK), "event_target": hex(EVENT_TARGET),
        "event_orig": hex(EVENT_ORIG), "event_new_bl": bl_enc.hex(),
        "pb_site_readonly": hex(PB_SITE),
        "pb_expect": [hex(PB_EXPECT0), hex(PB_EXPECT1)],
        "note": "read-only probe: no postboot2 writes, no load-time FS",
    }
    with open(REPORT, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=1)
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
