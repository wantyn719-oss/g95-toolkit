#!/usr/bin/env python3
"""Build the G95 UI-event diagnostic plugin (RAM-only hot path).

Goal: map physical keys to the postboot1 UI event types without guessing.
The plugin installs a tiny hook at postboot1 0x847F0034. The hook only appends
the event type ([event+8]) to a fixed RAM ring and clears the loader guard, so
the loader reloads the plugin once on the next UI iteration. The reload runs
the installer, which copies the ring to A:\\G95EVT.BIN (72 bytes, binary) and
re-installs/keeps the hook. No FS access happens in the UI hot path.

Ring layout (also the log file layout):
  0x00 'EVT1'   0x04 u32 count (0..16)   0x08 16 x u32 event type

First load initializes the ring and installs the hook (no log). Every later
load writes the ring, so the final card file contains the whole sequence.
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

OUT_DIR = os.environ.get("G95_EVT_OUTDIR",
                         os.path.join(BASE, "archive/experiments/ui_event_probe"))
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "ui_event_probe_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT
HDR = 0x20
INST_OFF = 0x020
INST_MAX = 0x3A0
LOG_OFF = 0x3C0
LOG_MAX = 0xA0
SYNC_OFF = 0x460
SYNC_MAX = 0x80
TRAMP_OFF = 0x4E0
TRAMP_MAX = 0x60
PATH_OFF = 0x560
HELPER_OFF = 0x5E0
PLUGIN_SIZE = 0x600

INST_VA = PLUGIN_LOAD + INST_OFF
LOG_VA = PLUGIN_LOAD + LOG_OFF
SYNC_VA = PLUGIN_LOAD + SYNC_OFF
TRAMP_VA = A.LOADER_BRIDGE_RT + 0xF00          # 0x847C0F00
HELPER_VA = PLUGIN_LOAD + HELPER_OFF

IGNORE_TYPE = int(os.environ.get("G95_EVT_IGNORE", "0xFFFFFFFF"), 16)
HOOK_VA = 0x847F0034
HOOK_ORIG_WORD = 0x22149905                    # bytes 05 99 14 22
RING_VA = 0x847C0DA0
GUARD_VA = 0x847C0E00
RING_MAGIC = 0x31545645                        # 'EVT1'
RING_BYTES = 8 + 16 * 4                        # 72
LOWBUF = 0x0639A140
PATH_EVT = b"A:" + bytes([92]) + b"G95EVT.BIN" + bytes([0])

FS_PARSE = A.program_link_to_runtime(0x0437F534)
FS_OPEN = A.program_link_to_runtime(0x042E8268)
FS_WRITE = A.program_link_to_runtime(0x042E8552)
FS_CLOSE = A.program_link_to_runtime(0x042E839E)
FS_FLUSH = A.program_link_to_runtime(0x043C285E)
DCACHE_CLEAN = A.program_link_to_runtime(0x044CAFFC)


def build_tramp() -> bytes:
    src = [
        # Entered via BL from 0x847F0034; caller sp+0x14 = event pointer.
        "push {r0, r3, lr}",
        "ldr r1, [sp, #0x20]",
        "cbz r1, evt_done",
        "ldr r2, [r1, #8]",                  # event type
        *([] if IGNORE_TYPE == 0xFFFFFFFF else [
            *S.mm("r0", IGNORE_TYPE),
            "cmp r2, r0",
            "beq evt_done",
        ]),
        *S.mm("r3", RING_VA),
        "ldr r12, [r3]",                     # magic
        *S.mm("r0", RING_MAGIC),
        "cmp r12, r0",
        "bne evt_done",
        "ldr r0, [r3, #4]",                  # count
        "cmp r0, #16",
        "bhs evt_no_append",
        "adds r0, #1",
        "str r0, [r3, #4]",
        "add r12, r3, r0, lsl #2",
        "str r2, [r12, #4]",                 # events[count-1]
        "evt_no_append:",
        # Request one loader reload/log on the next UI iteration.
        *S.mm("r3", GUARD_VA),
        "movs r0, #0",
        "str r0, [r3]",
        "evt_done:",
        "ldr r1, [sp, #0x20]",               # restore caller r1/r2
        "movs r2, #0x14",
        "pop {r0, r3, pc}",                  # returns to 0x47F0038
    ]
    return S.assemble(src, TRAMP_VA, "event trampoline")


def build_log() -> bytes:
    src = [
        "push {r4-r7, lr}",
        "sub sp, #0x40",
        "mov r7, r0",                        # source
        "mov r6, r1",                        # length
        *S.mm("r0", PLUGIN_LOAD + PATH_OFF),
        "add r1, sp, #0x2c",
        "add r2, sp, #0x30",
        f"bl #{FS_PARSE:#x}",
        "movs r0, #1",                       # write mode
        "str r0, [sp]",
        "movs r0, #0",
        "str r0, [sp, #4]",
        "ldr r0, [sp, #0x2c]",
        "add r1, sp, #0x24",
        "ldr r2, [sp, #0x30]",
        "movs r3, #1",
        f"bl #{FS_OPEN:#x}",
        "cmp r0, #0",
        "bne log_done",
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
        "log_done:",
        "add sp, #0x40",
        "pop {r4-r7, pc}",
    ]
    return S.assemble(src, LOG_VA, "event log")


def build_sync() -> bytes:
    src = [
        "push {r4-r7, lr}",
        *S.mm("r0", PLUGIN_LOAD), *S.mm("r1", PLUGIN_SIZE),
        *S.mm("r12", DCACHE_CLEAN), "blx r12",
        *S.mm("r0", TRAMP_VA), "movs r1, #0x60",
        *S.mm("r12", DCACHE_CLEAN), "blx r12",
        *S.mm("r0", HOOK_VA & ~0x3F), "movs r1, #0x80",
        *S.mm("r12", DCACHE_CLEAN), "blx r12",
        *S.mm("r12", HELPER_VA), "blx r12",
        "pop {r4-r7, pc}",
    ]
    return S.assemble(src, SYNC_VA, "event sync")


def build_helper() -> bytes:
    src = """
        mov r0, #0
        mcr p15, 0, r0, c7, c1, 0
        mcr p15, 0, r0, c7, c1, 6
        mcr p15, 0, r0, c7, c10, 4
        mcr p15, 0, r0, c7, c5, 4
        bx lr
    """
    return S.assemble_arm(src, HELPER_VA, "event helper")


def build_installer(new_bl_word: int) -> bytes:
    src = [
        "push {r4-r11, lr}",
        "sub sp, #0x20",
        *S.mm("r4", RING_VA),
        "ldr r0, [r4]",
        *S.mm("r1", RING_MAGIC),
        "cmp r0, r1",
        "beq have_ring",
        # first load: initialize the ring, no log yet
        "str r1, [r4]",
        "movs r0, #0",
        "str r0, [r4, #4]",
        "b install",
        "have_ring:",
        # copy the ring to the low FS buffer and write A:\G95EVT.BIN
        *S.mm("r5", LOWBUF),
        "mov r6, r4",
        "mov r7, r5",
        "movs r0, #18",                      # 72 bytes / 4
        "copy_ring:",
        "ldr r1, [r6], #4",
        "str r1, [r7], #4",
        "subs r0, #1",
        "bne copy_ring",
        "mov r0, r5",
        "movs r1, #72",
        f"bl #{LOG_VA:#x}",
        "install:",
        # verify the original hook word before patching
        *S.mm("r4", HOOK_VA),
        "ldr r0, [r4]",
        *S.mm("r1", HOOK_ORIG_WORD),
        "cmp r0, r1",
        "beq do_install",
        *S.mm("r1", new_bl_word),
        "cmp r0, r1",
        "beq done",                          # already installed
        "b done",                            # unknown: do not patch
        "do_install:",
        # copy the trampoline to the loader page
        *S.mm("r5", TRAMP_VA),
        *S.mm("r6", PLUGIN_LOAD + TRAMP_OFF),
        "movs r0, #0x18",                    # 0x60 bytes / 4
        "copy_tramp:",
        "ldr r1, [r6], #4",
        "str r1, [r5], #4",
        "subs r0, #1",
        "bne copy_tramp",
        *S.mm("r4", HOOK_VA),
        *S.mm("r1", new_bl_word),
        "str r1, [r4]",
        f"bl #{SYNC_VA:#x}",
        "done:",
        "add sp, #0x20",
        "pop {r4-r11, pc}",
    ]
    return S.assemble(src, INST_VA, "event installer")


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    new_bl = S.assemble([f"bl #{TRAMP_VA:#x}"], HOOK_VA, "hook bl")
    assert len(new_bl) == 4
    new_bl_word = struct.unpack("<I", new_bl)[0]

    tramp = build_tramp()
    logfn = S.fix_external_bls(
        build_log(), LOG_VA,
        [FS_PARSE, FS_OPEN, FS_WRITE, FS_CLOSE, FS_FLUSH])
    sync = build_sync()
    helper = build_helper()
    inst = S.fix_external_bls(
        build_installer(new_bl_word), INST_VA, [LOG_VA, SYNC_VA])

    assert len(tramp) <= TRAMP_MAX, hex(len(tramp))
    assert len(logfn) <= LOG_MAX, hex(len(logfn))
    assert len(sync) <= SYNC_MAX, hex(len(sync))
    assert len(helper) <= 0x20, hex(len(helper))
    assert len(inst) <= INST_MAX, hex(len(inst))

    blob = bytearray(PLUGIN_SIZE)
    blob[INST_OFF:INST_OFF + len(inst)] = inst
    blob[LOG_OFF:LOG_OFF + len(logfn)] = logfn
    blob[SYNC_OFF:SYNC_OFF + len(sync)] = sync
    blob[TRAMP_OFF:TRAMP_OFF + len(tramp)] = tramp
    blob[PATH_OFF:PATH_OFF + len(PATH_EVT)] = PATH_EVT
    blob[HELPER_OFF:HELPER_OFF + len(helper)] = helper

    assert INST_OFF + len(inst) <= LOG_OFF
    assert LOG_OFF + len(logfn) <= SYNC_OFF
    assert SYNC_OFF + len(sync) <= TRAMP_OFF
    assert TRAMP_OFF + len(tramp) <= PATH_OFF
    assert PATH_OFF + len(PATH_EVT) <= HELPER_OFF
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

    report = {
        "plugin": OUT, "size": PLUGIN_SIZE,
        "sha256": hashlib.sha256(bytes(blob)).hexdigest(),
        "hook_va": hex(HOOK_VA), "hook_orig": hex(HOOK_ORIG_WORD),
        "new_bl": new_bl.hex(), "new_bl_word": hex(new_bl_word),
        "tramp_va": hex(TRAMP_VA), "ring_va": hex(RING_VA),
        "guard_va": hex(GUARD_VA), "ring_bytes": RING_BYTES,
        "ignore_type": hex(IGNORE_TYPE),
        "path": PATH_EVT.decode("latin1"),
        "installer_len": len(inst), "log_len": len(logfn),
        "sync_len": len(sync), "tramp_len": len(tramp),
        "layout": {"inst": hex(INST_OFF), "log": hex(LOG_OFF),
                   "sync": hex(SYNC_OFF), "tramp": hex(TRAMP_OFF),
                   "path": hex(PATH_OFF), "helper": hex(HELPER_OFF)},
    }
    open(REPORT, "w", encoding="utf-8").write(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    print("built", OUT)


if __name__ == "__main__":
    main()
