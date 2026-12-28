#!/usr/bin/env python3
"""G95 GND probe v6c — key-scan hook + install-time flush (new file).

Why v6c: v6a hooked the UI action dispatcher 0x842DAF82, but two hardware
runs (Playback, then MENU/arrow/SET) produced no file at all.  The project
already has a *proven* trigger: the normal-mode key-scan call site
0x83F78EF6 (keyscan_probe2/4/5, all read-only, all recorded on hardware).

v6c mirrors keyscan_probe5's proven structure:
  * installer runs on each card mount (first Playback, and later on re-entry):
      1. initialise the ring if needed (magic 'GNP3')
      2. copy the ring to LOWBUF and write A:\\GNDPROBE.BIN  (loader FS,
         exactly like keyscan_probe5's log write)
      3. install the key-scan hook if the site word is stock
      4. clean cache + broadcast ICIALLUIS/BPIALLIS
  * key-scan stub: call the ORIGINAL scan first (NOVA order), then
      1. scans++ in the ring
      2. once only: read postboot2 0x84E7B414/+4 (READ ONLY) into the ring
  * the next card mount writes a second file containing those words.

Safety: no postboot2 write ever.  File I/O only in the installer, the same
context the proven keyscan probes use.  Power cycle clears everything.

Usage:  python g95-tools/g95_gnd_probe3_build.py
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

OUTDIR = os.path.join(ROOT, "archive", "experiments", "gnd_probe3")
OUT = os.path.join(OUTDIR, "G95LDR.BIN")
REPORT = os.path.join(OUTDIR, "gnd_probe3_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT          # 0x847D0000
HDR = 0x20
INST_OFF = 0x020
LOG_OFF = 0x200
STUB_OFF = 0x300
SYNC_OFF = 0x380
HELPER_OFF = 0x420
PATH_OFF = 0x4A0
PLUGIN_SIZE = 0x600

INST_VA = PLUGIN_LOAD + INST_OFF
LOG_VA = PLUGIN_LOAD + LOG_OFF
STUB_VA = PLUGIN_LOAD + STUB_OFF
SYNC_VA = PLUGIN_LOAD + SYNC_OFF
HELPER_VA = PLUGIN_LOAD + HELPER_OFF
PATH_VA = PLUGIN_LOAD + PATH_OFF

RING_VA = 0x847E0000
RING_BYTES = 64
GUARD_VA = PLUGIN_LOAD - 0xF200         # loader guard 0x847C0E00
MAGIC = 0x33504E47                      # 'GNP3'

KEYSCAN_SITE = A.program_link_to_runtime(0x040F8EF6)   # 0x83F78EF6
KEYSCAN_ORIG = 0xFE84F177               # stock BL word (keyscan_probe5)
KEYSCAN_TARGET = A.program_link_to_runtime(0x04270C02)

PB_SITE = 0x84E7B414                    # read only
PB_EXPECT0 = 0xE5940068
PB_EXPECT1 = 0xE596201C

FS_PARSE, FS_OPEN = S.FS_PARSE, S.FS_OPEN
FS_WRITE, FS_CLOSE, FS_FLUSH = S.FS_WRITE, S.FS_CLOSE, S.FS_FLUSH
DCACHE_CLEAN = A.program_link_to_runtime(0x044CAFFC)
LOWBUF = S.LOWBUF
PATH = b"A:\\GNDPROBE.BIN\x00"


def build_log() -> bytes:
    src = [
        "push {r4-r7, lr}",
        "sub sp, #0x40",
        "mov r7, r0",                     # buffer
        "mov r6, r1",                     # length
        "mov r5, r2",                     # path
        "mov r0, r5",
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
        "bne g3l_done",
        "movs r0, #0",
        "str r0, [sp]",
        "str r0, [sp, #4]",
        "ldr r0, [sp, #0x24]",
        "mov r1, r7",
        "mov r2, r6",
        "add r3, sp, #0x20",
        f"bl #{FS_WRITE:#x}",
        "ldr r0, [sp, #0x24]",
        "movs r1, #0",
        f"bl #{FS_CLOSE:#x}",
        f"bl #{FS_FLUSH:#x}",
        "g3l_done:",
        "add sp, #0x40",
        "pop {r4-r7, pc}",
    ]
    return S.fix_external_bls(S.assemble(src, LOG_VA, "g3log"), LOG_VA,
                              [FS_PARSE, FS_OPEN, FS_WRITE, FS_CLOSE, FS_FLUSH])


def build_sync() -> bytes:
    src = ["push {r4-r7, lr}"]
    for addr, size in ((PLUGIN_LOAD, PLUGIN_SIZE),
                       (KEYSCAN_SITE & ~0x3F, 0x80),
                       (RING_VA, RING_BYTES)):
        src += [*S.mm("r0", addr), *S.mm("r1", size),
                *S.mm("r12", DCACHE_CLEAN), "blx r12"]
    src += [*S.mm("r12", HELPER_VA), "blx r12", "pop {r4-r7, pc}"]
    return S.assemble(src, SYNC_VA, "g3sync")


def build_helper() -> bytes:
    src = """
        mov r0, #0
        mcr p15, 0, r0, c7, c1, 0
        mcr p15, 0, r0, c7, c1, 6
        mcr p15, 0, r0, c7, c10, 4
        mcr p15, 0, r0, c7, c5, 4
        bx lr
    """
    return S.assemble_arm(src, HELPER_VA, "g3helper")


def build_stub() -> bytes:
    src = [
        "push {r0-r7, lr}",
        f"bl #{KEYSCAN_TARGET:#x}",        # NOVA order: original scan first
        *S.mm("r3", RING_VA),
        "ldr r0, [r3, #8]",
        "adds r0, r0, #1",
        "str r0, [r3, #8]",               # scans++
        "ldr r0, [r3, #12]",
        "cmp r0, #0",
        "bne g3s_done",
        *S.mm("r0", PB_SITE),
        "ldr r1, [r0]",
        "str r1, [r3, #16]",              # pb0
        "ldr r1, [r0, #4]",
        "str r1, [r3, #20]",              # pb1
        "movs r0, #1",
        "str r0, [r3, #12]",              # ready
        *S.mm("r3", GUARD_VA),
        "movs r0, #0",
        "str r0, [r3]",                   # allow next mount to reload/flush
        "g3s_done:",
        "pop {r0-r7, lr}",
        "bx lr",
    ]
    return S.fix_external_bls(S.assemble(src, STUB_VA, "g3stub"), STUB_VA,
                              [KEYSCAN_TARGET])


def build_inst(new_bl: int) -> bytes:
    src = [
        "push {r4-r11, lr}",
        "sub sp, #0x20",
        *S.mm("r4", RING_VA),
        "ldr r0, [r4]",
        *S.mm("r1", MAGIC),
        "cmp r0, r1",
        "beq g3i_have",
        "str r1, [r4]",
        "movs r0, #0",
        "str r0, [r4, #4]",
        "str r0, [r4, #8]",
        "str r0, [r4, #12]",
        "str r0, [r4, #16]",
        "str r0, [r4, #20]",
        "str r0, [r4, #24]",
        "str r0, [r4, #28]",
        "g3i_have:",
        "ldr r0, [r4, #4]",
        "adds r0, r0, #1",
        "str r0, [r4, #4]",               # installer_runs++
        *S.mm("r4", KEYSCAN_SITE),
        "ldr r0, [r4]",
        *S.mm("r3", RING_VA),
        "str r0, [r3, #24]",              # hook_orig read-back
        *S.mm("r1", KEYSCAN_ORIG),
        "cmp r0, r1",
        "bne g3i_skip",
        *S.mm("r1", new_bl),
        "str r1, [r4]",
        *S.mm("r3", RING_VA),
        "movs r1, #1",
        "str r1, [r3, #28]",              # flags: hook installed
        "g3i_skip:",
        *S.mm("r4", RING_VA),
        *S.mm("r5", LOWBUF),
        "mov r6, r4",
        "mov r7, r5",
        "movs r0, #16",
        "g3i_copy:",
        "ldr r1, [r6], #4",
        "str r1, [r7], #4",
        "subs r0, r0, #1",
        "bne g3i_copy",
        "mov r0, r5",
        f"movs r1, #{RING_BYTES}",
        *S.mm("r2", PATH_VA),
        f"bl #{LOG_VA:#x}",
        f"bl #{SYNC_VA:#x}",
        "add sp, #0x20",
        "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(S.assemble(src, INST_VA, "g3inst"), INST_VA,
                              [LOG_VA, SYNC_VA])


def main() -> int:
    os.makedirs(OUTDIR, exist_ok=True)
    new_bl = struct.unpack("<I", S.assemble([f"bl #{STUB_VA:#x}"],
                                            KEYSCAN_SITE, "g3 hook"))[0]
    logfn = build_log()
    sync = build_sync()
    helper = build_helper()
    stub = build_stub()
    inst = build_inst(new_bl)

    blob = bytearray(PLUGIN_SIZE)
    blob[INST_OFF:INST_OFF + len(inst)] = inst
    blob[LOG_OFF:LOG_OFF + len(logfn)] = logfn
    blob[STUB_OFF:STUB_OFF + len(stub)] = stub
    blob[SYNC_OFF:SYNC_OFF + len(sync)] = sync
    blob[HELPER_OFF:HELPER_OFF + len(helper)] = helper
    blob[PATH_OFF:PATH_OFF + len(PATH)] = PATH

    assert INST_OFF + len(inst) <= LOG_OFF, "inst overlaps log"
    assert LOG_OFF + len(logfn) <= STUB_OFF, "log overlaps stub"
    assert STUB_OFF + len(stub) <= SYNC_OFF, "stub overlaps sync"
    assert SYNC_OFF + len(sync) <= HELPER_OFF, "sync overlaps helper"
    assert HELPER_OFF + len(helper) <= PATH_OFF, "helper overlaps path"
    assert PATH_OFF + len(PATH) <= PLUGIN_SIZE, "path overflows"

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
        "inst_len": len(inst), "log_len": len(logfn), "stub_len": len(stub),
        "sync_len": len(sync), "helper_len": len(helper),
        "ring_va": hex(RING_VA), "magic": hex(MAGIC),
        "keyscan_site": hex(KEYSCAN_SITE), "keyscan_orig": hex(KEYSCAN_ORIG),
        "keyscan_target": hex(KEYSCAN_TARGET), "new_bl": hex(new_bl),
        "pb_site_readonly": hex(PB_SITE),
        "pb_expect": [hex(PB_EXPECT0), hex(PB_EXPECT1)],
        "note": "key-scan trigger; install-time flush; no postboot2 writes",
    }
    with open(REPORT, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=1)
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
