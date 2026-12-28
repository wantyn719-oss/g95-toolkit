#!/usr/bin/env python3
"""Build the G95 UI-action event-only probe (NOVA-style minimal hook).

Why this exists
---------------
The first probe also hooked the physical-state path (0x840F0CB2 /
0x840F1204) and did a 0x54-byte copy + ring write *before* calling the
original. Half-press froze the camera. NOVA's key-scan hook instead calls
the original scan first and only pushes a tiny event; the menu work runs in
a task, not in the key-scan context. This build follows that order:

  0x842DAF82  bl 0x842DA828   UI action dispatcher call
  stub: call original first, then log saved (event_id, arg) into a small
        ring in the plugin page, then clear the loader guard.
  No physical-state hooks. No 0x54-byte copy in any hot path.

Installer:
  - restores stale 24-in-1 live/still/UI hooks
  - replaces prior probe event-hook words
  - always writes A:\\G95ACT.BIN (first load gives a zero-count marker)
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

OUT_DIR = os.environ.get("G95_ACT2_OUTDIR",
                         os.path.join(BASE, "archive/experiments/ui_action_probe2"))
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "ui_action_probe2_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT
HDR = 0x20
INST_OFF = 0x020
INST_MAX = 0x300
LOG_OFF = 0x340
LOG_MAX = 0xB0
SYNC_OFF = 0x400
SYNC_MAX = 0x100
EVENT_OFF = 0x500
EVENT_MAX = 0xA0
PATH_OFF = 0x5C0
HELPER_OFF = 0x600
PLUGIN_SIZE = 0x680

INST_VA = PLUGIN_LOAD + INST_OFF
LOG_VA = PLUGIN_LOAD + LOG_OFF
SYNC_VA = PLUGIN_LOAD + SYNC_OFF
EVENT_VA = PLUGIN_LOAD + EVENT_OFF
HELPER_VA = PLUGIN_LOAD + HELPER_OFF

EVENT_HOOK = A.program_link_to_runtime(0x0445AF82)
EVENT_TARGET = A.program_link_to_runtime(0x0445A828)
EVENT_ORIG_WORD = 0xFC51F7FF
EVENT_OLD_WORDS = (0xF28DF0F5,)          # probe v1/v2 stub at 0x847D04A0

LIVE_HOOK = A.program_link_to_runtime(0x041DC506)
LIVE_ORIG_WORD = 0xFB37F7FF
LIVE_STALE_WORD = 0xF4FBF364
STILL_HOOK = A.program_link_to_runtime(0x041DC99E)
STILL_ORIG_WORD = 0xB8EBF7FF
STILL_STALE_WORD = 0xB2CFF364
UI_HOOK = 0x847F0034
UI_ORIG_WORD = 0x22149905
UI_STALE_WORDS = (0xFFA4F7D0, 0xFF64F7D0)

# Selector LOG_BUF page: proven writable by the hardware-tested selector.
RING_VA = 0x847D3000
RING_MAGIC = 0x34544341                    # 'ACT4'
EVENT_MAX_COUNT = 16
RING_HEADER = 0x10
RING_BYTES = RING_HEADER + EVENT_MAX_COUNT * 8
GUARD_VA = 0x847C0E00
LOWBUF = 0x0639A140
PATH_ACT = b"A:" + bytes([92]) + b"G95ACT.BIN" + bytes([0])

FS_PARSE = A.program_link_to_runtime(0x0437F534)
FS_OPEN = A.program_link_to_runtime(0x042E8268)
FS_WRITE = A.program_link_to_runtime(0x042E8552)
FS_CLOSE = A.program_link_to_runtime(0x042E839E)
FS_FLUSH = A.program_link_to_runtime(0x043C285E)
DCACHE_CLEAN = A.program_link_to_runtime(0x044CAFFC)


def build_event_stub() -> bytes:
    src = [
        # NOVA order: run the stock dispatcher first, then record.
        "push {r0-r3, r4, lr}",
        f"bl #{EVENT_TARGET:#x}",
        *S.mm("r3", RING_VA),
        "ldr r12, [r3]",
        *S.mm("r0", RING_MAGIC),
        "cmp r12, r0",
        "bne ev_done",
        "ldr r0, [r3, #4]",                  # event count
        "cmp r0, #%d" % EVENT_MAX_COUNT,
        "bhs ev_done",
        "add r12, r3, #0x10",
        "add r12, r12, r0, lsl #3",
        "ldr r1, [sp]",                      # saved event id
        "str r1, [r12]",
        "ldr r1, [sp, #4]",                  # saved arg
        "str r1, [r12, #4]",
        "adds r0, #1",
        "str r0, [r3, #4]",
        "ldr r1, [r3, #8]",
        "adds r1, #1",
        "str r1, [r3, #8]",
        # request one loader reload/log on the next UI iteration
        *S.mm("r3", GUARD_VA),
        "movs r0, #0",
        "str r0, [r3]",
        "ev_done:",
        "pop {r0-r3, r4, lr}",
        "bx lr",
    ]
    return S.fix_external_bls(
        S.assemble(src, EVENT_VA, "event stub"), EVENT_VA, [EVENT_TARGET])


def build_log() -> bytes:
    src = [
        "push {r4-r7, lr}",
        "sub sp, #0x40",
        "mov r7, r0",
        "mov r6, r1",
        *S.mm("r0", PLUGIN_LOAD + PATH_OFF),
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
    return S.fix_external_bls(
        S.assemble(src, LOG_VA, "event log"), LOG_VA,
        [FS_PARSE, FS_OPEN, FS_WRITE, FS_CLOSE, FS_FLUSH])


def build_sync() -> bytes:
    src = [
        "push {r4-r7, lr}",
        *S.mm("r0", PLUGIN_LOAD), *S.mm("r1", PLUGIN_SIZE),
        *S.mm("r12", DCACHE_CLEAN), "blx r12",
        *S.mm("r0", EVENT_HOOK & ~0x3F), "movs r1, #0x80",
        *S.mm("r12", DCACHE_CLEAN), "blx r12",
        *S.mm("r0", LIVE_HOOK & ~0x3F), "movs r1, #0x80",
        *S.mm("r12", DCACHE_CLEAN), "blx r12",
        *S.mm("r0", STILL_HOOK & ~0x3F), "movs r1, #0x80",
        *S.mm("r12", DCACHE_CLEAN), "blx r12",
        *S.mm("r0", UI_HOOK & ~0x3F), "movs r1, #0x80",
        *S.mm("r12", DCACHE_CLEAN), "blx r12",
        *S.mm("r0", RING_VA), *S.mm("r1", RING_BYTES),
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


def build_installer(new_event_bl: int) -> bytes:
    src = [
        "push {r4-r11, lr}",
        "sub sp, #0x20",
        # Restore stale 24-in-1 LUT/UI hooks before anything else.
        *S.mm("r4", LIVE_HOOK),
        "ldr r0, [r4]",
        *S.mm("r1", LIVE_STALE_WORD),
        "cmp r0, r1",
        "bne clean_live_done",
        *S.mm("r1", LIVE_ORIG_WORD),
        "str r1, [r4]",
        "clean_live_done:",
        *S.mm("r4", STILL_HOOK),
        "ldr r0, [r4]",
        *S.mm("r1", STILL_STALE_WORD),
        "cmp r0, r1",
        "bne clean_still_done",
        *S.mm("r1", STILL_ORIG_WORD),
        "str r1, [r4]",
        "clean_still_done:",
        *S.mm("r4", UI_HOOK),
        "ldr r0, [r4]",
        *S.mm("r1", UI_STALE_WORDS[0]),
        "cmp r0, r1",
        "beq clean_ui",
        *S.mm("r1", UI_STALE_WORDS[1]),
        "cmp r0, r1",
        "bne clean_ui_done",
        "clean_ui:",
        *S.mm("r1", UI_ORIG_WORD),
        "str r1, [r4]",
        "clean_ui_done:",
        # Ring init / flush. Always write, so the first load leaves a marker.
        *S.mm("r4", RING_VA),
        "ldr r0, [r4]",
        *S.mm("r1", RING_MAGIC),
        "cmp r0, r1",
        "beq have_ring",
        "str r1, [r4]",
        "movs r0, #0",
        "str r0, [r4, #4]",
        "str r0, [r4, #8]",
        "str r0, [r4, #0xc]",
        "have_ring:",
        *S.mm("r5", LOWBUF),
        "mov r6, r4",
        "mov r7, r5",
        "movw r0, #%d" % (RING_BYTES // 4),
        "copy_ring:",
        "ldr r1, [r6], #4",
        "str r1, [r7], #4",
        "subs r0, #1",
        "bne copy_ring",
        "mov r0, r5",
        "movw r1, #%d" % RING_BYTES,
        f"bl #{LOG_VA:#x}",
        # Event hook: original / old probe / current probe.
        *S.mm("r4", EVENT_HOOK),
        "ldr r0, [r4]",
        *S.mm("r1", EVENT_ORIG_WORD),
        "cmp r0, r1",
        "beq patch_event",
        *S.mm("r1", EVENT_OLD_WORDS[0]),
        "cmp r0, r1",
        "beq patch_event",
        *S.mm("r1", new_event_bl),
        "cmp r0, r1",
        "beq sync",
        "b done",
        "patch_event:",
        *S.mm("r1", new_event_bl),
        "str r1, [r4]",
        "sync:",
        f"bl #{SYNC_VA:#x}",
        "done:",
        "add sp, #0x20",
        "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, INST_VA, "event installer"), INST_VA, [LOG_VA, SYNC_VA])


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    assert RING_VA == 0x847D3000, hex(RING_VA)
    assert RING_VA + RING_BYTES <= 0x847D4000, \
        (hex(RING_VA), hex(RING_BYTES))

    new_event = S.assemble([f"bl #{EVENT_VA:#x}"], EVENT_HOOK, "event hook")
    assert len(new_event) == 4
    new_event_bl = struct.unpack("<I", new_event)[0]

    event = build_event_stub()
    logfn = build_log()
    sync = build_sync()
    helper = build_helper()
    inst = build_installer(new_event_bl)

    assert len(event) <= EVENT_MAX, hex(len(event))
    assert len(logfn) <= LOG_MAX, hex(len(logfn))
    assert len(sync) <= SYNC_MAX, hex(len(sync))
    assert len(helper) <= 0x40, hex(len(helper))
    assert len(inst) <= INST_MAX, hex(len(inst))

    blob = bytearray(PLUGIN_SIZE)
    blob[INST_OFF:INST_OFF + len(inst)] = inst
    blob[LOG_OFF:LOG_OFF + len(logfn)] = logfn
    blob[SYNC_OFF:SYNC_OFF + len(sync)] = sync
    blob[EVENT_OFF:EVENT_OFF + len(event)] = event
    blob[PATH_OFF:PATH_OFF + len(PATH_ACT)] = PATH_ACT
    blob[HELPER_OFF:HELPER_OFF + len(helper)] = helper

    assert INST_OFF + len(inst) <= LOG_OFF
    assert LOG_OFF + len(logfn) <= SYNC_OFF
    assert SYNC_OFF + len(sync) <= EVENT_OFF
    assert EVENT_OFF + len(event) <= PATH_OFF
    assert PATH_OFF + len(PATH_ACT) <= HELPER_OFF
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
        "event_hook": hex(EVENT_HOOK), "event_target": hex(EVENT_TARGET),
        "event_orig": hex(EVENT_ORIG_WORD),
        "event_old": [hex(x) for x in EVENT_OLD_WORDS],
        "event_new_bl": hex(new_event_bl),
        "live_hook": hex(LIVE_HOOK), "live_orig": hex(LIVE_ORIG_WORD),
        "live_stale": hex(LIVE_STALE_WORD),
        "still_hook": hex(STILL_HOOK), "still_orig": hex(STILL_ORIG_WORD),
        "still_stale": hex(STILL_STALE_WORD),
        "ui_hook": hex(UI_HOOK), "ui_orig": hex(UI_ORIG_WORD),
        "ui_stale": [hex(x) for x in UI_STALE_WORDS],
        "ring_va": hex(RING_VA), "ring_magic": hex(RING_MAGIC),
        "ring_bytes": RING_BYTES, "event_max": EVENT_MAX_COUNT,
        "path": PATH_ACT.decode("latin1"),
        "installer_len": len(inst), "log_len": len(logfn),
        "sync_len": len(sync), "event_len": len(event),
        "layout": {"inst": hex(INST_OFF), "log": hex(LOG_OFF),
                   "sync": hex(SYNC_OFF), "event": hex(EVENT_OFF),
                   "path": hex(PATH_OFF), "helper": hex(HELPER_OFF)},
    }
    open(REPORT, "w", encoding="utf-8").write(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    print("built", OUT)


if __name__ == "__main__":
    main()
