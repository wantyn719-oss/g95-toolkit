#!/usr/bin/env python3
"""G95 GND probe — standalone SD-card plugin builder (READ-ONLY probe).

NEW, self-contained probe plugin. It does not import, patch or replace any
NOVA (v13.x) code, state area or file:

  * output goes to its own directory `archive/experiments/gnd_probe/`
  * own RAM ring at 0x847E0000 (outside the plugin image)
  * patches ONLY postboot2's RAM instruction at 0x04E7B414 (a power cycle
    restores it) and hooks only the UI action dispatcher, which it tail-calls
  * nothing under `sd卡上最新版本/`, `archive/snapshots/` or any existing
    builder is touched

Flow
  1. on load: copies the ARM stub to 0x847D0400, writes the 8-byte trampoline
     at postboot2 0x04E7B414, replaces the dispatcher BL with a BL to the
     probe hook, then flushes dcache + icache;
  2. the stub records `[r6+0x1C]`, `[r6+0xC]` and 64 bytes at that pointer
     into the ring on every still-encode hit;
  3. on the next UI action the hook writes the 128-byte ring to
     `A:\\GNDPROBE.BIN` once and tail-calls the original dispatcher target.

Recovery: power cycle clears all RAM patches (nothing is written to flash).
To put the card back to the stable baseline, copy the two files of the locked
snapshot (`G95LDR.BIN` + `G95FONT.BIN`) back onto the card.

Usage:  python g95-tools/g95_gnd_probe_plugin_build.py
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import sys
import zlib

from keystone import Ks, KS_ARCH_ARM, KS_MODE_ARM

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_lut_selector_build as S                                # noqa: E402

OUTDIR = os.path.join(ROOT, "archive", "experiments", "gnd_probe")
OUT = os.path.join(OUTDIR, "G95LDR.BIN")
REPORT = os.path.join(OUTDIR, "gnd_probe_plugin_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT          # 0x847D0000
HDR = 0x20
INST_OFF = 0x020
DUMP_OFF = 0x200
HOOK_OFF = 0x340
STUB_OFF = 0x400
PATH_OFF = 0x500
PLUGIN_SIZE = 0x600

INST_VA = PLUGIN_LOAD + INST_OFF
DUMP_VA = PLUGIN_LOAD + DUMP_OFF
HOOK_VA = PLUGIN_LOAD + HOOK_OFF
STUB_VA = PLUGIN_LOAD + STUB_OFF
PATH_VA = PLUGIN_LOAD + PATH_OFF

RING_VA = 0x847E0000
RING_BYTES = 0x80
MAGIC = 0x47504E31                      # 'GNP1'

PATCH_SITE = 0x84E7B414                 # postboot2 code via the Cached high alias (PA identity)
RESUME = 0x84E7B41C
PATCH_BYTES = struct.pack("<II", 0xE51FF004, STUB_VA)

EVENT_HOOK = A.program_link_to_runtime(0x0445AF82)
EVENT_TARGET = A.program_link_to_runtime(0x0445A828)
EVENT_ORIG = 0xFC51F7FF                 # bl 0x0445A828

FS_PARSE, FS_OPEN = S.FS_PARSE, S.FS_OPEN
FS_WRITE, FS_CLOSE, FS_FLUSH = S.FS_WRITE, S.FS_CLOSE, S.FS_FLUSH
DCACHE, ICACHE = S.DCACHE, S.ICACHE
LOWBUF = S.LOWBUF
PATH = b"A:\\GNDPROBE.BIN\x00"

STUB_ASM = f"""
    ldr r0, [r4, #0x68]
    ldr r2, [r6, #0x1c]
    ldr r3, [r6, #0x0c]
    ldr r12, ={RING_VA}
    ldr r0, [r12, #4]
    add r0, r0, #1
    str r0, [r12, #4]
    str r2, [r12, #8]
    str r3, [r12, #12]
    ldr r0, ={MAGIC}
    str r0, [r12, #0]
    ldr r0, =0x0FFFFFFF
    cmp r2, r0
    bhi probe_done
    cmp r2, #0x04000000
    blo probe_done
    mov r0, #0
probe_copy:
    cmp r0, #64
    bhs probe_done
    ldrb r3, [r2, r0]
    add r1, r12, r0
    strb r3, [r1, #16]
    add r0, r0, #1
    b probe_copy
probe_done:
    ldr r0, [r4, #0x68]
    ldr r2, [r6, #0x1c]
    ldr pc, ={RESUME}
"""


def build_stub() -> bytes:
    enc, _ = Ks(KS_ARCH_ARM, KS_MODE_ARM).asm(STUB_ASM)
    return bytes(enc)


def build_dump() -> bytes:
    src = [
        "push {r4-r7, lr}",
        "sub sp, #0x40",
        *S.mm("r0", RING_VA),
        *S.mm("r1", LOWBUF),
        f"movs r2, #{RING_BYTES}",
        "gnd_copy:",
        "ldrb r3, [r0], #1",
        "strb r3, [r1], #1",
        "subs r2, r2, #1",
        "bne gnd_copy",
        *S.mm("r0", PATH_VA),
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
        "bne dump_done",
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
        "dump_done:",
        "add sp, #0x40",
        "pop {r4-r7, pc}",
    ]
    return S.fix_external_bls(S.assemble(src, DUMP_VA, "gnd dump"), DUMP_VA,
                              [FS_PARSE, FS_OPEN, FS_WRITE, FS_CLOSE, FS_FLUSH])


def build_hook() -> bytes:
    src = [
        "push {r0-r3, r4, lr}",
        *S.mm("r4", RING_VA),
        "ldr r0, [r4]",
        *S.mm("r1", MAGIC),
        "cmp r0, r1",
        "bne hook_skip",
        "movs r0, #0",
        "str r0, [r4]",
        *S.mm("r12", DUMP_VA), "blx r12",
        "hook_skip:",
        "pop {r0-r3, r4, lr}",
        *S.mm("r12", EVENT_TARGET), "bx r12",
    ]
    return S.assemble(src, HOOK_VA, "gnd hook")


def build_inst(stub_len: int) -> tuple[bytes, bytes]:
    bl_enc = S.assemble(["bl #0x%08X" % HOOK_VA], EVENT_HOOK, "gnd bl")
    bl_word = struct.unpack("<I", bl_enc)[0]
    src = [
        "push {r4-r7, lr}",
        # ---- FIRST: ring init (proves the plugin loaded even if later steps fault) ----
        *S.mm("r0", RING_VA),
        *S.mm("r1", MAGIC),
        "str r1, [r0]",
        "movs r1, #0",
        "str r1, [r0, #4]",
        "str r1, [r0, #8]",
        "str r1, [r0, #12]",
        # ---- early dump: proves the plugin loaded and FS works ----
        *S.mm("r12", DUMP_VA), "blx r12",
        # ---- patch postboot2 ONLY if the original words are what we expect ----
        *S.mm("r0", PATCH_SITE),
        "ldr r1, [r0]",
        *S.mm("r2", 0xE5940068),
        "cmp r1, r2",
        "bne gnd_skip_patch",
        "ldr r1, [r0, #4]",
        *S.mm("r2", 0xE596201C),
        "cmp r1, r2",
        "bne gnd_skip_patch",
        *S.mm("r1", 0xE51FF004),
        "str r1, [r0]",
        *S.mm("r1", STUB_VA),
        "str r1, [r0, #4]",
        *S.mm("r0", RING_VA),          # r0 must point at the ring, NOT the patch site
        *S.mm("r1", 1),
        "strb r1, [r0, #0x14]",       # marker: patch applied
        "gnd_skip_patch:",
        # ---- hook the dispatcher ONLY if its BL is the expected one ----
        *S.mm("r0", EVENT_HOOK),
        "ldr r1, [r0]",
        *S.mm("r2", EVENT_ORIG),
        "cmp r1, r2",
        "bne gnd_skip_hook",
        *S.mm("r1", bl_word),
        "str r1, [r0]",
        *S.mm("r0", RING_VA),
        *S.mm("r1", 1),
        "strb r1, [r0, #0x15]",       # marker: hook path reached
        "gnd_skip_hook:",
        # ---- flush the patched code and the stub ----
        *S.mm("r0", 0x847D0000), *S.mm("r1", 0x10000),
        *S.mm("r12", DCACHE), "blx r12",
        *S.mm("r12", ICACHE), "blx r12",
        # ---- final dump: records how far the installer got ----
        *S.mm("r12", DUMP_VA), "blx r12",
        "pop {r4-r7, pc}",
    ]
    inst = S.assemble(src, INST_VA, "gnd inst")
    return inst, bl_enc


def main() -> int:
    os.makedirs(OUTDIR, exist_ok=True)
    stub = build_stub()
    dump = build_dump()
    hook = build_hook()
    inst, bl_enc = build_inst(len(stub))

    blob = bytearray(PLUGIN_SIZE)
    blob[INST_OFF:INST_OFF + len(inst)] = inst
    blob[DUMP_OFF:DUMP_OFF + len(dump)] = dump
    blob[HOOK_OFF:HOOK_OFF + len(hook)] = hook
    blob[STUB_OFF:STUB_OFF + len(stub)] = stub
    blob[PATH_OFF:PATH_OFF + len(PATH)] = PATH

    assert INST_OFF + len(inst) <= DUMP_OFF, "inst overlaps dump"
    assert DUMP_OFF + len(dump) <= HOOK_OFF, "dump overlaps hook"
    assert HOOK_OFF + len(hook) <= STUB_OFF, "hook overlaps stub"
    assert STUB_OFF + len(stub) <= PATH_OFF, "stub overlaps path"
    assert PATH_OFF + len(PATH) <= PLUGIN_SIZE, "path overflows image"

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
        "stub_len": len(stub), "dump_len": len(dump), "hook_len": len(hook),
        "inst_len": len(inst),
        "patch_site": hex(PATCH_SITE), "patch": PATCH_BYTES.hex(),
        "stub_va": hex(STUB_VA), "ring_va": hex(RING_VA),
        "event_hook": hex(EVENT_HOOK), "event_target": hex(EVENT_TARGET),
        "event_orig": hex(EVENT_ORIG), "event_new_bl": bl_enc.hex(),
        "note": "read-only probe; RAM patch only, power cycle restores",
    }
    with open(REPORT, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=1)
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
