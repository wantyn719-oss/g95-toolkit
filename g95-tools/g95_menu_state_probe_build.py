#!/usr/bin/env python3
"""Hook the menu_on setter entry 0x84040C30 (r1=1 open / 0 close).

The v2 log proved the three 0x4444978 callers are not the MENU path even
though all three patches installed (status=7). The stock menu sets menu_on
through 0x41C0C30, so its entry must run when MENU opens. This probe patches
that entry with a B.W to a stub which records (r1, r0), executes the original
prologue, and tail-branches to entry+4.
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

OUT_DIR = os.environ.get("G95_MENUSTATE_OUTDIR",
                         os.path.join(BASE, "archive/experiments/menu_state_probe"))
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "menu_state_probe_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT
HDR = 0x20
INST_OFF = 0x020
INST_MAX = 0x300
LOG_OFF = 0x340
LOG_MAX = 0xB0
SYNC_OFF = 0x400
SYNC_MAX = 0x100
STUB_OFF = 0x500
STUB_MAX = 0xC0
PATH_OFF = 0x600
HELPER_OFF = 0x680
PLUGIN_SIZE = 0x700

INST_VA = PLUGIN_LOAD + INST_OFF
LOG_VA = PLUGIN_LOAD + LOG_OFF
SYNC_VA = PLUGIN_LOAD + SYNC_OFF
STUB_VA = PLUGIN_LOAD + STUB_OFF
HELPER_VA = PLUGIN_LOAD + HELPER_OFF

MENU_STATE = A.program_link_to_runtime(0x041C0C30)
MENU_STATE_NEXT = MENU_STATE + 4
MENU_STATE_ORIG = 0x41F0E92D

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

RING_VA = 0x0639A340
RING_MAGIC = 0x34544341                    # 'ACT4'
EVENT_MAX_COUNT = 16
RING_BYTES = 0x10 + EVENT_MAX_COUNT * 8
GUARD_VA = 0x847C0E00
PATH_ACT = b"A:" + bytes([92]) + b"G95ACT.BIN" + bytes([0])

FS_PARSE = A.program_link_to_runtime(0x0437F534)
FS_OPEN = A.program_link_to_runtime(0x042E8268)
FS_WRITE = A.program_link_to_runtime(0x042E8552)
FS_CLOSE = A.program_link_to_runtime(0x042E839E)
FS_FLUSH = A.program_link_to_runtime(0x043C285E)
DCACHE_CLEAN = A.program_link_to_runtime(0x044CAFFC)


def bw(src: int, dst: int) -> bytes:
    off = dst - (src + 4)
    assert off % 2 == 0 and -(1 << 24) <= off < (1 << 24)
    s = (off >> 24) & 1
    i1 = (off >> 23) & 1
    i2 = (off >> 22) & 1
    imm10 = (off >> 12) & 0x3FF
    imm11 = (off >> 1) & 0x7FF
    j1 = ((~i1) & 1) ^ s
    j2 = ((~i2) & 1) ^ s
    return struct.pack("<HH", 0xF000 | (s << 10) | imm10,
                       0x9000 | (j1 << 13) | (j2 << 11) | imm11)


def build_stub() -> bytes:
    src = [
        "push {r0-r3, r4, lr}",
        *S.mm("r3", RING_VA),
        "ldr r12, [r3]",
        *S.mm("r0", RING_MAGIC),
        "cmp r12, r0",
        "bne st_done",
        "ldr r0, [r3, #4]",
        "cmp r0, #14",
        "bhs st_done",
        # record 0x104 = menu_on (saved r1)
        "add r12, r3, #0x10",
        "add r12, r12, r0, lsl #3",
        *S.mm("r1", 0x104),
        "str r1, [r12]",
        "ldr r1, [sp, #4]",
        "str r1, [r12, #4]",
        # record 0x105 = menu index (saved r0)
        "add r12, r12, #8",
        *S.mm("r1", 0x105),
        "str r1, [r12]",
        "ldr r1, [sp]",
        "str r1, [r12, #4]",
        "adds r0, #2",
        "str r0, [r3, #4]",
        "ldr r1, [r3, #8]",
        "adds r1, #2",
        "str r1, [r3, #8]",
        *S.mm("r3", GUARD_VA),
        "movs r0, #0",
        "str r0, [r3]",
        "st_done:",
        "pop {r0-r3, r4, lr}",
        "push.w {r4-r8, lr}",               # original prologue
        "nop", "nop",                        # 4-byte B.W patched below
    ]
    code = bytearray(S.assemble(src, STUB_VA, "menu-state stub"))
    # Find the final 4 bytes (two nops) and replace with B.W entry+4.
    off = len(code) - 4
    code[off:off + 4] = bw(STUB_VA + off, MENU_STATE_NEXT)
    return bytes(code)


def build_log() -> bytes:
    src = [
        "push {r4-r7, lr}",
        "sub sp, #0x40",
        "mov r7, r0",
        "mov r6, r1",
        "mov r5, r2",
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
        S.assemble(src, LOG_VA, "debug log"), LOG_VA,
        [FS_PARSE, FS_OPEN, FS_WRITE, FS_CLOSE, FS_FLUSH])


def build_sync() -> bytes:
    src = ["push {r4-r7, lr}"]
    for addr, size in ((PLUGIN_LOAD, PLUGIN_SIZE),
                       (MENU_STATE & ~0x3F, 0x80),
                       (EVENT_HOOK & ~0x3F, 0x80),
                       (LIVE_HOOK & ~0x3F, 0x80),
                       (STILL_HOOK & ~0x3F, 0x80),
                       (UI_HOOK & ~0x3F, 0x80),
                       (RING_VA, RING_BYTES)):
        src += [*S.mm("r0", addr), *S.mm("r1", size),
                *S.mm("r12", DCACHE_CLEAN), "blx r12"]
    src += [*S.mm("r12", HELPER_VA), "blx r12", "pop {r4-r7, pc}"]
    return S.assemble(src, SYNC_VA, "menu-state sync")


def build_helper() -> bytes:
    src = """
        mov r0, #0
        mcr p15, 0, r0, c7, c1, 0
        mcr p15, 0, r0, c7, c1, 6
        mcr p15, 0, r0, c7, c10, 4
        mcr p15, 0, r0, c7, c5, 4
        bx lr
    """
    return S.assemble_arm(src, HELPER_VA, "menu-state helper")


def build_installer(new_bl: int) -> bytes:
    src = [
        "push {r4-r11, lr}",
        "sub sp, #0x20",
        # stale live/still/UI
        *S.mm("r4", LIVE_HOOK), "ldr r0, [r4]",
        *S.mm("r1", LIVE_STALE_WORD), "cmp r0, r1", "bne cl_live",
        *S.mm("r1", LIVE_ORIG_WORD), "str r1, [r4]",
        "cl_live:",
        *S.mm("r4", STILL_HOOK), "ldr r0, [r4]",
        *S.mm("r1", STILL_STALE_WORD), "cmp r0, r1", "bne cl_still",
        *S.mm("r1", STILL_ORIG_WORD), "str r1, [r4]",
        "cl_still:",
        *S.mm("r4", UI_HOOK), "ldr r0, [r4]",
        *S.mm("r1", UI_STALE_WORDS[0]), "cmp r0, r1", "beq cl_ui",
        *S.mm("r1", UI_STALE_WORDS[1]), "cmp r0, r1", "bne cl_ui_done",
        "cl_ui:", *S.mm("r1", UI_ORIG_WORD), "str r1, [r4]",
        "cl_ui_done:",
        # old event hook
        *S.mm("r4", EVENT_HOOK), "ldr r0, [r4]",
        *S.mm("r1", EVENT_OLD_WORDS[0]), "cmp r0, r1", "beq cl_ev",
        *S.mm("r1", EVENT_OLD_WORDS[1]), "cmp r0, r1", "bne cl_ev_done",
        "cl_ev:", *S.mm("r1", EVENT_ORIG_WORD), "str r1, [r4]",
        "cl_ev_done:",
        # ring init
        *S.mm("r4", RING_VA), "ldr r0, [r4]",
        *S.mm("r1", RING_MAGIC), "cmp r0, r1", "beq have_ring",
        "str r1, [r4]", "movs r0, #0",
        "str r0, [r4, #4]", "str r0, [r4, #8]", "str r0, [r4, #0xc]",
        "have_ring:",
        # patch menu-state entry
        *S.mm("r4", MENU_STATE), "ldr r8, [r4]",
        "movs r7, #0",
        *S.mm("r1", MENU_STATE_ORIG), "cmp r8, r1", "bne ms_done",
        *S.mm("r1", new_bl), "str r1, [r4]", "orr r7, r7, #1",
        "ms_done:",
        # diagnostics once
        *S.mm("r4", RING_VA), "ldr r0, [r4, #0xc]", "cbnz r0, flush",
        *S.mm("r1", 0x1F1), "str r1, [r4, #0x10]", "str r8, [r4, #0x14]",
        *S.mm("r1", 0x1F2), "str r1, [r4, #0x18]", "str r7, [r4, #0x1c]",
        "movs r0, #2", "str r0, [r4, #4]", "str r0, [r4, #8]",
        "movs r0, #1", "str r0, [r4, #0xc]",
        "flush:",
        *S.mm("r0", RING_VA), "movs r1, #%d" % RING_BYTES,
        *S.mm("r2", PLUGIN_LOAD + PATH_OFF),
        f"bl #{LOG_VA:#x}",
        f"bl #{SYNC_VA:#x}",
        "add sp, #0x20",
        "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, INST_VA, "menu-state installer"), INST_VA,
        [LOG_VA, SYNC_VA])


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    assert RING_VA == 0x0639A340
    assert RING_VA + RING_BYTES <= 0x0639ACA4
    new_bl = struct.unpack("<I", bw(MENU_STATE, STUB_VA))[0]
    stub = build_stub()
    logfn = build_log()
    sync = build_sync()
    helper = build_helper()
    inst = build_installer(new_bl)
    assert len(stub) <= STUB_MAX and len(logfn) <= LOG_MAX
    assert len(sync) <= SYNC_MAX and len(helper) <= 0x40
    assert len(inst) <= INST_MAX

    blob = bytearray(PLUGIN_SIZE)
    blob[INST_OFF:INST_OFF + len(inst)] = inst
    blob[LOG_OFF:LOG_OFF + len(logfn)] = logfn
    blob[SYNC_OFF:SYNC_OFF + len(sync)] = sync
    blob[STUB_OFF:STUB_OFF + len(stub)] = stub
    blob[PATH_OFF:PATH_OFF + len(PATH_ACT)] = PATH_ACT
    blob[HELPER_OFF:HELPER_OFF + len(helper)] = helper
    assert INST_OFF + len(inst) <= LOG_OFF
    assert LOG_OFF + len(logfn) <= SYNC_OFF
    assert SYNC_OFF + len(sync) <= STUB_OFF
    assert STUB_OFF + len(stub) <= PATH_OFF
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
        "menu_state": hex(MENU_STATE), "menu_state_orig": hex(MENU_STATE_ORIG),
        "menu_state_next": hex(MENU_STATE_NEXT), "menu_new_bl": hex(new_bl),
        "stub": hex(STUB_VA), "event_hook": hex(EVENT_HOOK),
        "event_orig": hex(EVENT_ORIG_WORD),
        "event_old": [hex(x) for x in EVENT_OLD_WORDS],
        "live_hook": hex(LIVE_HOOK), "still_hook": hex(STILL_HOOK),
        "ui_hook": hex(UI_HOOK), "ring_va": hex(RING_VA),
        "ring_bytes": RING_BYTES, "path": PATH_ACT.decode("latin1"),
        "installer_len": len(inst), "log_len": len(logfn),
        "sync_len": len(sync), "stub_len": len(stub),
    }
    open(REPORT, "w", encoding="utf-8").write(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    print("built", OUT)


if __name__ == "__main__":
    main()
