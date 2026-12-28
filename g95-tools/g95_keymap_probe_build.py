#!/usr/bin/env python3
"""NOVA-style key-scan call-site probe.

Hooks the RTOS loop's 0xE002 key-scan BL at 0x83F79060. The stub calls the
original key scan 0x840F0C02 first (NOVA order), then records four words from
the 0x54B key state at 0x06258348 into a low-RAM ring at 0x06258400.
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

OUT_DIR = os.environ.get("G95_KEYMAP_OUTDIR",
                         os.path.join(BASE, "archive/experiments/keymap_probe"))
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "keymap_probe_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT
HDR = 0x20
INST_OFF = 0x020
INST_MAX = 0x300
LOG_OFF = 0x340
LOG_MAX = 0xB0
SYNC_OFF = 0x400
SYNC_MAX = 0x100
STUB_OFF = 0x500
STUB_MAX = 0xD0
PATH_OFF = 0x600
HELPER_OFF = 0x680
PLUGIN_SIZE = 0x700

INST_VA = PLUGIN_LOAD + INST_OFF
LOG_VA = PLUGIN_LOAD + LOG_OFF
SYNC_VA = PLUGIN_LOAD + SYNC_OFF
STUB_VA = PLUGIN_LOAD + STUB_OFF
HELPER_VA = PLUGIN_LOAD + HELPER_OFF

KEYSCAN_SITE = A.program_link_to_runtime(0x040F8EF6)
KEYSCAN_ORIG = 0xFE84F177
KEYSCAN_TARGET = A.program_link_to_runtime(0x04270C02)
KEY_STATE = 0x06258348
KEY_STATE_PREV = 0x0625839C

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

RING_VA = 0x847C0D00
RING_MAGIC = 0x314D4559                    # 'YEM1'
RING_RECORDS = 20
LOWBUF = 0x0639A140
RING_BYTES = 0x18 + RING_RECORDS * 8
KEY_TABLE_VA = 0x06174BD0
TABLE_BYTES = 0x38
LOG_BYTES = RING_BYTES + TABLE_BYTES
GUARD_VA = 0x847C0E00
PATH_ACT = b"A:" + bytes([92]) + b"G95KEY.BIN" + bytes([0])

FS_PARSE = A.program_link_to_runtime(0x0437F534)
FS_OPEN = A.program_link_to_runtime(0x042E8268)
FS_WRITE = A.program_link_to_runtime(0x042E8552)
FS_CLOSE = A.program_link_to_runtime(0x042E839E)
FS_FLUSH = A.program_link_to_runtime(0x043C285E)
DCACHE_CLEAN = A.program_link_to_runtime(0x044CAFFC)


def build_stub() -> bytes:
    src = [
        "push {r0-r7, lr}",
        f"bl #{KEYSCAN_TARGET:#x}",          # original scan first
        *S.mm("r3", RING_VA),
        "ldr r12, [r3]",
        *S.mm("r0", RING_MAGIC),
        "cmp r12, r0",
        "bne ks_done",
        "ldr r0, [r3, #8]",
        "adds r0, #1",
        "str r0, [r3, #8]",                  # scans++
        *S.mm("r4", KEY_STATE),
        *S.mm("r5", KEY_STATE_PREV),
        "movs r6, #0",                       # word index
        "ks_loop:",
        "ldr r2, [r4], #4",
        "ldr r7, [r5], #4",
        "cmp r2, r7",
        "beq ks_next",
        "ldr r0, [r3, #4]",                  # append count
        "cmp r0, #%d" % RING_RECORDS,
        "bhs ks_done",
        "add r12, r3, #0x18",
        "add r12, r12, r0, lsl #3",
        *S.mm("r1", 0x300),
        "add r1, r1, r6",
        "str r1, [r12]",
        "str r2, [r12, #4]",
        "adds r0, #1",
        "str r0, [r3, #4]",
        "movs r0, #1",
        "str r0, [r3, #0xc]",
        "ks_next:",
        "adds r6, #1",
        "cmp r6, #21",
        "blt ks_loop",
        "ldr r0, [r3, #4]",
        "cbz r0, ks_done",
        *S.mm("r3", GUARD_VA),
        "movs r0, #0",
        "str r0, [r3]",                      # next Playback flushes
        "ks_done:",
        "pop {r0-r7, lr}",
        "bx lr",
    ]
    return S.fix_external_bls(S.assemble(src, STUB_VA, "keymap stub"),
                              STUB_VA, [KEYSCAN_TARGET])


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
                       (KEYSCAN_SITE & ~0x3F, 0x80),
                       (EVENT_HOOK & ~0x3F, 0x80),
                       (LIVE_HOOK & ~0x3F, 0x80),
                       (STILL_HOOK & ~0x3F, 0x80),
                       (UI_HOOK & ~0x3F, 0x80),
                       (RING_VA, RING_BYTES)):
        src += [*S.mm("r0", addr), *S.mm("r1", size),
                *S.mm("r12", DCACHE_CLEAN), "blx r12"]
    src += [*S.mm("r12", HELPER_VA), "blx r12", "pop {r4-r7, pc}"]
    return S.assemble(src, SYNC_VA, "keyscan sync")


def build_helper() -> bytes:
    src = """
        mov r0, #0
        mcr p15, 0, r0, c7, c1, 0
        mcr p15, 0, r0, c7, c1, 6
        mcr p15, 0, r0, c7, c10, 4
        mcr p15, 0, r0, c7, c5, 4
        bx lr
    """
    return S.assemble_arm(src, HELPER_VA, "keyscan helper")


def build_installer(new_bl: int) -> bytes:
    src = [
        "push {r4-r11, lr}",
        "sub sp, #0x20",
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
        *S.mm("r4", EVENT_HOOK), "ldr r0, [r4]",
        *S.mm("r1", EVENT_OLD_WORDS[0]), "cmp r0, r1", "beq cl_ev",
        *S.mm("r1", EVENT_OLD_WORDS[1]), "cmp r0, r1", "bne cl_ev_done",
        "cl_ev:", *S.mm("r1", EVENT_ORIG_WORD), "str r1, [r4]",
        "cl_ev_done:",
        *S.mm("r4", RING_VA), "ldr r0, [r4]",
        *S.mm("r1", RING_MAGIC), "cmp r0, r1", "beq have_ring",
        "str r1, [r4]", "movs r0, #0",
        "str r0, [r4, #4]", "str r0, [r4, #8]", "str r0, [r4, #0xc]",
        "have_ring:",
        *S.mm("r4", KEYSCAN_SITE), "ldr r8, [r4]",
        *S.mm("r5", RING_VA), "str r8, [r5, #0x10]",
        "movs r7, #0",
        *S.mm("r1", KEYSCAN_ORIG), "cmp r8, r1", "beq ks_patch",
        *S.mm("r1", 0xDBE3F057), "cmp r8, r1", "beq ks_patch",
        *S.mm("r1", new_bl), "cmp r8, r1", "beq ks_done",
        "b ks_done",
        "ks_patch:",
        *S.mm("r1", new_bl), "str r1, [r4]", "orr r7, r7, #1",
        "ks_done:",
        *S.mm("r5", RING_VA), "str r7, [r5, #0x14]",
        *S.mm("r4", RING_VA),
        "flush:",
        *S.mm("r5", LOWBUF), *S.mm("r6", RING_VA), "mov r7, r5",
        "movw r0, #%d" % (RING_BYTES // 4),
        "copy_ring:",
        "ldr r1, [r6], #4", "str r1, [r7], #4",
        "subs r0, #1", "bne copy_ring",
        *S.mm("r5", LOWBUF + RING_BYTES),
        *S.mm("r6", KEY_TABLE_VA),
        "movw r0, #%d" % (TABLE_BYTES // 4),
        "copy_tbl:",
        "ldr r1, [r6], #4", "str r1, [r5], #4",
        "subs r0, #1", "bne copy_tbl",
        *S.mm("r0", LOWBUF), "movw r1, #%d" % LOG_BYTES,
        *S.mm("r2", PLUGIN_LOAD + PATH_OFF),
        f"bl #{LOG_VA:#x}",
        f"bl #{SYNC_VA:#x}",
        "add sp, #0x20",
        "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, INST_VA, "keyscan installer"), INST_VA,
        [LOG_VA, SYNC_VA])


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    assert RING_VA == 0x847C0D00
    assert RING_VA + RING_BYTES <= 0x847C0E00
    new_bl = struct.unpack(
        "<I", S.assemble([f"bl #{STUB_VA:#x}"], KEYSCAN_SITE, "ks hook"))[0]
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
        "keyscan_site": hex(KEYSCAN_SITE), "keyscan_orig": hex(KEYSCAN_ORIG),
        "keyscan_target": hex(KEYSCAN_TARGET), "new_bl": hex(new_bl),
        "stub": hex(STUB_VA), "key_state": hex(KEY_STATE), "key_state_prev": hex(KEY_STATE_PREV),
        "ring_va": hex(RING_VA), "ring_magic": hex(RING_MAGIC),
        "ring_bytes": RING_BYTES, "table_va": hex(KEY_TABLE_VA), "log_bytes": LOG_BYTES, "path": PATH_ACT.decode("latin1"),
        "installer_len": len(inst), "log_len": len(logfn),
        "sync_len": len(sync), "stub_len": len(stub),
    }
    open(REPORT, "w", encoding="utf-8").write(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    print("built", OUT)


if __name__ == "__main__":
    main()
