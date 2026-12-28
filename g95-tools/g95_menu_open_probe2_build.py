#!/usr/bin/env python3
"""Build the G95 menu-open probe v2: all three callers, low-RAM ring.

The first menu probe hooked only the two direct BL callers and logged after
the original; the log stayed empty. The diagnostic confirmed the stock words
match, so the addresses are right. This build covers all three paths into the
common menu-open function 0x4444978:

  0x84253FF4  BL  r0=1
  0x842AC55A  BL  r0=0/2
  0x842DAD74  B.W (tail branch, event 0x44 path)

Stubs record BEFORE the original (the tail path may not return) and use a
low-RAM ring at 0x0639A340 inside the hardware-proven selector buffer but
after the loader's 0x148-byte plugin-read area. The installer also writes
pre-patch words + patch status into the log, so a missing event can be
distinguished from a missing patch.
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

OUT_DIR = os.environ.get("G95_MENU2_OUTDIR",
                         os.path.join(BASE, "archive/experiments/menu_open_probe2"))
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "menu_open_probe2_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT
HDR = 0x20
INST_OFF = 0x020
INST_MAX = 0x300
LOG_OFF = 0x340
LOG_MAX = 0xB0
PATH_OFF = 0x500
STUB_A_OFF = 0x520
STUB_MAX = 0xA0
STUB_B_OFF = 0x5C0
STUB_C_OFF = 0x660
HELPER_OFF = 0x700
PLUGIN_SIZE = 0x780

INST_VA = PLUGIN_LOAD + INST_OFF
LOG_VA = PLUGIN_LOAD + LOG_OFF
STUB_A_VA = PLUGIN_LOAD + STUB_A_OFF
STUB_B_VA = PLUGIN_LOAD + STUB_B_OFF
STUB_C_VA = PLUGIN_LOAD + STUB_C_OFF
HELPER_VA = PLUGIN_LOAD + HELPER_OFF

MENU_SITE_A = A.program_link_to_runtime(0x043D3FF4)
MENU_SITE_B = A.program_link_to_runtime(0x0442C55A)
MENU_SITE_C = A.program_link_to_runtime(0x0445AD74)
MENU_TARGET = A.program_link_to_runtime(0x04444978)
MENU_A_ORIG = 0xFCC0F070
MENU_B_ORIG = 0xFA0DF018
MENU_C_ORIG = 0xBE00F7E9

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

# Low RAM: inside the hardware-proven selector buffer (0x0639A140 + 2916),
# after the loader's 0x148-byte plugin-read area.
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
    hw1 = 0xF000 | (s << 10) | imm10
    hw2 = 0x9000 | (j1 << 13) | (j2 << 11) | imm11
    return struct.pack("<HH", hw1, hw2)


def build_menu_stub(site: int, va: int, tail: bool) -> bytes:
    body = [
        "push {r0-r3, r4, lr}",
        # Record first: the tail path may not return through this stub.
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
        "ldr r1, [sp]",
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
    ]
    if tail:
        body += ["nop", "nop"]              # 4-byte B.W patched below
        code = bytearray(S.assemble(body, va, f"menu stub {site}"))
        off = len(code) - 4
        code[off:off + 4] = bw(va + off, MENU_TARGET)
        return bytes(code)
    body += [f"bl #{MENU_TARGET:#x}", "bx lr"]
    return S.fix_external_bls(S.assemble(body, va, f"menu stub {site}"),
                              va, [MENU_TARGET])


def build_log() -> bytes:
    src = [
        "push {r4-r7, lr}",
        "sub sp, #0x40",
        "mov r7, r0",                        # source
        "mov r6, r1",                        # length
        "mov r5, r2",                        # full path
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
        S.assemble(src, LOG_VA, "event log"), LOG_VA,
        [FS_PARSE, FS_OPEN, FS_WRITE, FS_CLOSE, FS_FLUSH])


def build_sync() -> bytes:
    src = ["push {r4-r7, lr}"]
    for addr, size in ((PLUGIN_LOAD, PLUGIN_SIZE),
                       (MENU_SITE_A & ~0x3F, 0x80),
                       (MENU_SITE_B & ~0x3F, 0x80),
                       (MENU_SITE_C & ~0x3F, 0x80),
                       (EVENT_HOOK & ~0x3F, 0x80),
                       (LIVE_HOOK & ~0x3F, 0x80),
                       (STILL_HOOK & ~0x3F, 0x80),
                       (UI_HOOK & ~0x3F, 0x80),
                       (RING_VA, RING_BYTES)):
        src += [*S.mm("r0", addr), *S.mm("r1", size),
                *S.mm("r12", DCACHE_CLEAN), "blx r12"]
    src += [*S.mm("r12", HELPER_VA), "blx r12", "pop {r4-r7, pc}"]
    return S.assemble(src, LOG_VA + 0x200, "event sync") if False else \
        S.assemble(src, SYNC_VA, "event sync")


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


SYNC_VA = PLUGIN_LOAD + 0x400


def build_installer(new_a: int, new_b: int, new_c: int) -> bytes:
    src = [
        "push {r4-r11, lr}",
        "sub sp, #0x20",
        # stale live/still/UI restore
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
        # old event-only hook restore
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
        # read pre words
        *S.mm("r4", MENU_SITE_A), "ldr r8, [r4]",
        *S.mm("r4", MENU_SITE_B), "ldr r9, [r4]",
        *S.mm("r4", MENU_SITE_C), "ldr r10, [r4]",
        "movs r7, #0",                       # status
        # patch A
        *S.mm("r4", MENU_SITE_A), "ldr r0, [r4]",
        *S.mm("r1", MENU_A_ORIG), "cmp r0, r1", "bne a_done",
        *S.mm("r1", new_a), "str r1, [r4]", "orr r7, r7, #1",
        "a_done:",
        # patch B
        *S.mm("r4", MENU_SITE_B), "ldr r0, [r4]",
        *S.mm("r1", MENU_B_ORIG), "cmp r0, r1", "bne b_done",
        *S.mm("r1", new_b), "str r1, [r4]", "orr r7, r7, #2",
        "b_done:",
        # patch C (B.W word)
        *S.mm("r4", MENU_SITE_C), "ldr r0, [r4]",
        *S.mm("r1", MENU_C_ORIG), "cmp r0, r1", "bne c_done",
        *S.mm("r1", new_c), "str r1, [r4]", "orr r7, r7, #4",
        "c_done:",
        # diagnostics, only once
        *S.mm("r4", RING_VA), "ldr r0, [r4, #0xc]", "cbnz r0, flush",
        *S.mm("r1", 0x1F1), "str r1, [r4, #0x10]", "str r8, [r4, #0x14]",
        *S.mm("r1", 0x1F2), "str r1, [r4, #0x18]", "str r9, [r4, #0x1c]",
        *S.mm("r1", 0x1F3), "str r1, [r4, #0x20]", "str r10, [r4, #0x24]",
        *S.mm("r1", 0x1F4), "str r1, [r4, #0x28]", "str r7, [r4, #0x2c]",
        "movs r0, #4", "str r0, [r4, #4]", "str r0, [r4, #8]",
        "movs r0, #1", "str r0, [r4, #0xc]",
        "flush:",
        # log ring directly (low RAM)
        *S.mm("r0", RING_VA), "movs r1, #%d" % RING_BYTES,
        *S.mm("r2", PLUGIN_LOAD + PATH_OFF),
        f"bl #{LOG_VA:#x}",
        f"bl #{SYNC_VA:#x}",
        "add sp, #0x20",
        "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, INST_VA, "menu installer"), INST_VA,
        [LOG_VA, SYNC_VA])


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    assert RING_VA == 0x0639A340
    assert RING_VA >= 0x0639A140 + 0x148
    assert RING_VA + RING_BYTES <= 0x0639ACA4

    new_a = struct.unpack(
        "<I", S.assemble([f"bl #{STUB_A_VA:#x}"], MENU_SITE_A, "a"))[0]
    new_b = struct.unpack(
        "<I", S.assemble([f"bl #{STUB_B_VA:#x}"], MENU_SITE_B, "b"))[0]
    new_c = struct.unpack("<I", bw(MENU_SITE_C, STUB_C_VA))[0]

    stub_a = build_menu_stub(1, STUB_A_VA, False)
    stub_b = build_menu_stub(2, STUB_B_VA, False)
    stub_c = build_menu_stub(3, STUB_C_VA, True)
    logfn = build_log()
    sync = build_sync()
    helper = build_helper()
    inst = build_installer(new_a, new_b, new_c)

    assert len(stub_a) <= STUB_MAX and len(stub_b) <= STUB_MAX
    assert len(stub_c) <= STUB_MAX
    assert len(logfn) <= LOG_MAX and len(sync) <= 0x100
    assert len(helper) <= 0x40 and len(inst) <= INST_MAX

    blob = bytearray(PLUGIN_SIZE)
    blob[INST_OFF:INST_OFF + len(inst)] = inst
    blob[LOG_OFF:LOG_OFF + len(logfn)] = logfn
    blob[SYNC_VA - PLUGIN_LOAD:SYNC_VA - PLUGIN_LOAD + len(sync)] = sync
    blob[PATH_OFF:PATH_OFF + len(PATH_ACT)] = PATH_ACT
    blob[STUB_A_OFF:STUB_A_OFF + len(stub_a)] = stub_a
    blob[STUB_B_OFF:STUB_B_OFF + len(stub_b)] = stub_b
    blob[STUB_C_OFF:STUB_C_OFF + len(stub_c)] = stub_c
    blob[HELPER_OFF:HELPER_OFF + len(helper)] = helper

    assert INST_OFF + len(inst) <= LOG_OFF
    assert LOG_OFF + len(logfn) <= 0x400
    assert SYNC_VA - PLUGIN_LOAD + len(sync) <= PATH_OFF
    assert PATH_OFF + len(PATH_ACT) <= STUB_A_OFF
    assert STUB_A_OFF + len(stub_a) <= STUB_B_OFF
    assert STUB_B_OFF + len(stub_b) <= STUB_C_OFF
    assert STUB_C_OFF + len(stub_c) <= HELPER_OFF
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
        "menu_site_c": hex(MENU_SITE_C), "menu_c_orig": hex(MENU_C_ORIG),
        "menu_new_c": hex(new_c), "stub_c": hex(STUB_C_VA),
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
        "stub_b_len": len(stub_b), "stub_c_len": len(stub_c),
    }
    open(REPORT, "w", encoding="utf-8").write(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    print("built", OUT)


if __name__ == "__main__":
    main()
