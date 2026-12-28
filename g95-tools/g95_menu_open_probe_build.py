#!/usr/bin/env python3
"""Build the G95 menu-open call-site probe.

The event-only probe showed the physical MENU key does NOT go through the
0x445A828 UI-action dispatcher (log stayed count=0 while the stock menu
opened). 0x4444978 is the common menu-open function; it has two direct BL
callers plus the event-0x44 tail branch:

  0x043D3FF4  bl 0x4444978   r0=1
  0x0442C55A  bl 0x4444978   r0=0/2

This probe hooks both direct call sites with two small stubs. Each stub calls
the original menu-open function first, then records (site, mode) in a
16-entry ring. It also restores any old event-only hook at 0x842DAF82.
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

OUT_DIR = os.environ.get("G95_MENU_PROBE_OUTDIR",
                         os.path.join(BASE, "archive/experiments/menu_open_probe"))
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "menu_open_probe_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT
HDR = 0x20
INST_OFF = 0x020
INST_MAX = 0x300
LOG_OFF = 0x340
LOG_MAX = 0xB0
SYNC_OFF = 0x400
SYNC_MAX = 0x100
STUB_A_OFF = 0x500
STUB_MAX = 0xA0
STUB_B_OFF = 0x5A0
PATH_OFF = 0x640
HELPER_OFF = 0x680
PLUGIN_SIZE = 0x700

INST_VA = PLUGIN_LOAD + INST_OFF
LOG_VA = PLUGIN_LOAD + LOG_OFF
SYNC_VA = PLUGIN_LOAD + SYNC_OFF
STUB_A_VA = PLUGIN_LOAD + STUB_A_OFF
STUB_B_VA = PLUGIN_LOAD + STUB_B_OFF
HELPER_VA = PLUGIN_LOAD + HELPER_OFF

MENU_SITE_A = A.program_link_to_runtime(0x043D3FF4)
MENU_SITE_B = A.program_link_to_runtime(0x0442C55A)
MENU_TARGET = A.program_link_to_runtime(0x04444978)
MENU_A_ORIG = 0xFCC0F070
MENU_B_ORIG = 0xFA0DF018

EVENT_HOOK = A.program_link_to_runtime(0x0445AF82)
EVENT_ORIG_WORD = 0xFC51F7FF
EVENT_OLD_WORDS = (0xF28DF0F5, 0xF2BDF0F5)

LIVE_HOOK = A.program_link_to_runtime(0x041DC506)
LIVE_ORIG_WORD = 0xFB37F7FF
LIVE_STALE_WORD = 0xF4FBF364
STILL_HOOK = A.program_link_to_runtime(0x041DC99E)
STILL_ORIG_WORD = 0xB8EBF7FF
STILL_STALE_WORD = 0xB2CFF364
UI_HOOK = 0x847F0034
UI_ORIG_WORD = 0x22149905
UI_STALE_WORDS = (0xFFA4F7D0, 0xFF64F7D0)

RING_VA = 0x847D3000
RING_MAGIC = 0x34544341                    # 'ACT4'
EVENT_MAX_COUNT = 16
RING_BYTES = 0x10 + EVENT_MAX_COUNT * 8
GUARD_VA = 0x847C0E00
LOWBUF = 0x0639A140
PATH_ACT = b"A:" + bytes([92]) + b"G95ACT.BIN" + bytes([0])

FS_PARSE = A.program_link_to_runtime(0x0437F534)
FS_OPEN = A.program_link_to_runtime(0x042E8268)
FS_WRITE = A.program_link_to_runtime(0x042E8552)
FS_CLOSE = A.program_link_to_runtime(0x042E839E)
FS_FLUSH = A.program_link_to_runtime(0x043C285E)
DCACHE_CLEAN = A.program_link_to_runtime(0x044CAFFC)


def build_menu_stub(site: int) -> bytes:
    src = [
        "push {r0-r3, r4, lr}",
        f"bl #{MENU_TARGET:#x}",             # stock menu open first
        *S.mm("r3", RING_VA),
        "ldr r12, [r3]",
        *S.mm("r0", RING_MAGIC),
        "cmp r12, r0",
        "bne menu_done",
        "ldr r0, [r3, #4]",
        "cmp r0, #%d" % EVENT_MAX_COUNT,
        "bhs menu_done",
        "add r12, r3, #0x10",
        "add r12, r12, r0, lsl #3",
        *S.mm("r1", 0x100 + site),
        "str r1, [r12]",
        "ldr r1, [sp]",                      # saved r0 = menu mode
        "str r1, [r12, #4]",
        "adds r0, #1",
        "str r0, [r3, #4]",
        "ldr r1, [r3, #8]",
        "adds r1, #1",
        "str r1, [r3, #8]",
        *S.mm("r3", GUARD_VA),
        "movs r0, #0",
        "str r0, [r3]",
        "menu_done:",
        "pop {r0-r3, r4, lr}",
        "bx lr",
    ]
    va = STUB_A_VA if site == 1 else STUB_B_VA
    return S.fix_external_bls(S.assemble(src, va, f"menu stub {site}"),
                              va, [MENU_TARGET])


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
        *S.mm("r0", MENU_SITE_A & ~0x3F), "movs r1, #0x80",
        *S.mm("r12", DCACHE_CLEAN), "blx r12",
        *S.mm("r0", MENU_SITE_B & ~0x3F), "movs r1, #0x80",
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


def build_installer(new_a: int, new_b: int) -> bytes:
    src = [
        "push {r4-r11, lr}",
        "sub sp, #0x20",
        # restore stale 24-in-1 LUT/UI hooks
        *S.mm("r4", LIVE_HOOK),
        "ldr r0, [r4]",
        *S.mm("r1", LIVE_STALE_WORD),
        "cmp r0, r1",
        "bne cl_live",
        *S.mm("r1", LIVE_ORIG_WORD),
        "str r1, [r4]",
        "cl_live:",
        *S.mm("r4", STILL_HOOK),
        "ldr r0, [r4]",
        *S.mm("r1", STILL_STALE_WORD),
        "cmp r0, r1",
        "bne cl_still",
        *S.mm("r1", STILL_ORIG_WORD),
        "str r1, [r4]",
        "cl_still:",
        *S.mm("r4", UI_HOOK),
        "ldr r0, [r4]",
        *S.mm("r1", UI_STALE_WORDS[0]),
        "cmp r0, r1",
        "beq cl_ui",
        *S.mm("r1", UI_STALE_WORDS[1]),
        "cmp r0, r1",
        "bne cl_ui_done",
        "cl_ui:",
        *S.mm("r1", UI_ORIG_WORD),
        "str r1, [r4]",
        "cl_ui_done:",
        # restore old event-only hook at 0x842DAF82
        *S.mm("r4", EVENT_HOOK),
        "ldr r0, [r4]",
        *S.mm("r1", EVENT_OLD_WORDS[0]),
        "cmp r0, r1",
        "beq cl_ev",
        *S.mm("r1", EVENT_OLD_WORDS[1]),
        "cmp r0, r1",
        "bne cl_ev_done",
        "cl_ev:",
        *S.mm("r1", EVENT_ORIG_WORD),
        "str r1, [r4]",
        "cl_ev_done:",
        # ring init / always flush (marker)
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
        # menu site A
        *S.mm("r4", MENU_SITE_A),
        "ldr r0, [r4]",
        *S.mm("r1", MENU_A_ORIG),
        "cmp r0, r1",
        "beq patch_a",
        *S.mm("r1", new_a),
        "cmp r0, r1",
        "beq site_b",
        "b done",
        "patch_a:",
        *S.mm("r1", new_a),
        "str r1, [r4]",
        "site_b:",
        *S.mm("r4", MENU_SITE_B),
        "ldr r0, [r4]",
        *S.mm("r1", MENU_B_ORIG),
        "cmp r0, r1",
        "beq patch_b",
        *S.mm("r1", new_b),
        "cmp r0, r1",
        "beq sync",
        "b done",
        "patch_b:",
        *S.mm("r1", new_b),
        "str r1, [r4]",
        "sync:",
        f"bl #{SYNC_VA:#x}",
        "done:",
        "add sp, #0x20",
        "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, INST_VA, "menu installer"), INST_VA,
        [LOG_VA, SYNC_VA])


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    assert RING_VA == 0x847D3000
    assert RING_VA + RING_BYTES <= 0x847D4000
    new_a = struct.unpack(
        "<I", S.assemble([f"bl #{STUB_A_VA:#x}"], MENU_SITE_A, "a"))[0]
    new_b = struct.unpack(
        "<I", S.assemble([f"bl #{STUB_B_VA:#x}"], MENU_SITE_B, "b"))[0]

    stub_a = build_menu_stub(1)
    stub_b = build_menu_stub(2)
    logfn = build_log()
    sync = build_sync()
    helper = build_helper()
    inst = build_installer(new_a, new_b)

    assert len(stub_a) <= STUB_MAX and len(stub_b) <= STUB_MAX
    assert len(logfn) <= LOG_MAX and len(sync) <= SYNC_MAX
    assert len(helper) <= 0x40 and len(inst) <= INST_MAX

    blob = bytearray(PLUGIN_SIZE)
    blob[INST_OFF:INST_OFF + len(inst)] = inst
    blob[LOG_OFF:LOG_OFF + len(logfn)] = logfn
    blob[SYNC_OFF:SYNC_OFF + len(sync)] = sync
    blob[STUB_A_OFF:STUB_A_OFF + len(stub_a)] = stub_a
    blob[STUB_B_OFF:STUB_B_OFF + len(stub_b)] = stub_b
    blob[PATH_OFF:PATH_OFF + len(PATH_ACT)] = PATH_ACT
    blob[HELPER_OFF:HELPER_OFF + len(helper)] = helper

    assert INST_OFF + len(inst) <= LOG_OFF
    assert LOG_OFF + len(logfn) <= SYNC_OFF
    assert SYNC_OFF + len(sync) <= STUB_A_OFF
    assert STUB_A_OFF + len(stub_a) <= STUB_B_OFF
    assert STUB_B_OFF + len(stub_b) <= PATH_OFF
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
        "menu_site_a": hex(MENU_SITE_A), "menu_a_orig": hex(MENU_A_ORIG),
        "menu_new_a": hex(new_a), "stub_a": hex(STUB_A_VA),
        "menu_site_b": hex(MENU_SITE_B), "menu_b_orig": hex(MENU_B_ORIG),
        "menu_new_b": hex(new_b), "stub_b": hex(STUB_B_VA),
        "menu_target": hex(MENU_TARGET),
        "event_hook": hex(EVENT_HOOK), "event_orig": hex(EVENT_ORIG_WORD),
        "event_old": [hex(x) for x in EVENT_OLD_WORDS],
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
        "sync_len": len(sync), "stub_a_len": len(stub_a),
        "stub_b_len": len(stub_b),
    }
    open(REPORT, "w", encoding="utf-8").write(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    print("built", OUT)


if __name__ == "__main__":
    main()
