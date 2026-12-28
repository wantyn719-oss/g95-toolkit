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

OUT_DIR = os.environ.get("G95_MENU_DOUBLE_OUTDIR",
                         os.path.join(BASE, "archive/experiments/menu_double"))
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "menu_double_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT
HDR = 0x20
INST_OFF = 0x020
INST_MAX = 0x300
LOG_OFF = 0x340
LOG_MAX = 0xB0
SYNC_OFF = 0x400
SYNC_MAX = 0x100
STUB_OFF = 0x500
STUB_MAX = 0x180
PATH_OFF = 0x680
HELPER_OFF = 0x700
PLUGIN_SIZE = 0x780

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

STATE_VA = 0x847C0D00
STATE_MAGIC = 0x554E454D                   # 'MENU'
STATE_BYTES = 0x80
LOWBUF = 0x0639A140
GUARD_VA = 0x847C0E00
PATH_ACT = b"A:" + bytes([92]) + b"G95MENU.BIN" + bytes([0])

# State layout (all u32)
S_MAGIC = 0x00
S_OPEN = 0x04
S_CLOSE = 0x08
S_SEL = 0x0C
S_DPOS = 0x10
S_DNEG = 0x14
S_HOLD = 0x18
S_FLAGS = 0x1C       # bit0 menu_open, bit1 fired
S_W3 = 0x20
S_SCANS = 0x24
S_LASTDIAL = 0x28
S_SITE = 0x2C
S_INSTALL = 0x30
S_HITS = 0x34
S_SEEN = 0x38
S_PLAYCOUNT = 0x44
S_PREV = 0x48

FS_PARSE = A.program_link_to_runtime(0x0437F534)
FS_OPEN = A.program_link_to_runtime(0x042E8268)
FS_WRITE = A.program_link_to_runtime(0x042E8552)
FS_CLOSE = A.program_link_to_runtime(0x042E839E)
FS_FLUSH = A.program_link_to_runtime(0x043C285E)
DCACHE_CLEAN = A.program_link_to_runtime(0x044CAFFC)


def build_stub() -> bytes:
    src = [
        "push {r0-r7, lr}",
        f"bl #{KEYSCAN_TARGET:#x}",          # NOVA: original scan first
        *S.mm("r3", STATE_VA),
        # Diagnostics: count every entry and record the magic seen.
        "ldr r0, [r3, #%d]" % S_HITS,
        "adds r0, #1",
        "str r0, [r3, #%d]" % S_HITS,
        "ldr r12, [r3]",
        "str r12, [r3, #%d]" % S_SEEN,
        *S.mm("r0", STATE_MAGIC),
        "cmp r12, r0",
        "bne ks_done",
        "ldr r0, [r3, #%d]" % S_SCANS,
        "adds r0, #1",
        "str r0, [r3, #%d]" % S_SCANS,
        *S.mm("r4", KEY_STATE),
        "ldr r0, [r4, #0xc]",                # current word3
        "ldr r6, [r3, #%d]" % S_PREV,        # previous word3
        "str r0, [r3, #%d]" % S_PREV,
        "str r0, [r3, #%d]" % S_W3,
        # Any non-Playback key resets the press counter.
        "ldr r1, [r4]",
        "ldr r2, [r4, #4]",
        "orr r1, r1, r2",
        "ldr r2, [r4, #0xc]",
        "bic r2, r2, #0x20",
        "orr r1, r1, r2",
        "cmp r1, #0",
        "beq no_other",
        "movs r1, #0",
        "str r1, [r3, #%d]" % S_PLAYCOUNT,
        "no_other:",
        # Playback rising edge only.
        "tst r0, #0x20",
        "beq ks_released",
        "tst r6, #0x20",
        "bne ks_done",                       # still held: not an edge
        "ldr r1, [r3, #%d]" % S_FLAGS,
        "tst r1, #0x8",                      # armed after the load release?
        "beq ks_done",
        "ldr r1, [r3, #%d]" % S_PLAYCOUNT,
        "adds r1, #1",
        "str r1, [r3, #%d]" % S_PLAYCOUNT,
        "cmp r1, #2",
        "bne ks_not_double",
        # second press: toggle menu
        "ldr r2, [r3, #%d]" % S_FLAGS,
        "tst r2, #1",
        "beq ks_open",
        "bic r2, r2, #1",
        "str r2, [r3, #%d]" % S_FLAGS,
        "ldr r0, [r3, #%d]" % S_CLOSE,
        "adds r0, #1",
        "str r0, [r3, #%d]" % S_CLOSE,
        "movs r1, #0",
        "str r1, [r3, #%d]" % S_PLAYCOUNT,
        "b ks_guard",
        "ks_open:",
        "orr r2, r2, #1",
        "str r2, [r3, #%d]" % S_FLAGS,
        "ldr r0, [r3, #%d]" % S_OPEN,
        "adds r0, #1",
        "str r0, [r3, #%d]" % S_OPEN,
        "b ks_guard",
        "ks_not_double:",
        "cmp r1, #3",
        "bne ks_done",
        # third press: close if open, then reset
        "ldr r2, [r3, #%d]" % S_FLAGS,
        "tst r2, #1",
        "beq ks_reset",
        "bic r2, r2, #1",
        "str r2, [r3, #%d]" % S_FLAGS,
        "ldr r0, [r3, #%d]" % S_CLOSE,
        "adds r0, #1",
        "str r0, [r3, #%d]" % S_CLOSE,
        "ks_reset:",
        "movs r1, #0",
        "str r1, [r3, #%d]" % S_PLAYCOUNT,
        "ks_guard:",
        *S.mm("r5", GUARD_VA),
        "movs r0, #0",
        "str r0, [r5]",
        "b ks_done",
        "ks_released:",
        "ldr r1, [r3, #%d]" % S_FLAGS,
        "orr r1, r1, #0x8",                  # arm after the first release
        "str r1, [r3, #%d]" % S_FLAGS,
        "ks_done:",
        # rear dial delta (do not write ks)
        "ldr r1, [r3, #%d]" % S_FLAGS,
        "tst r1, #1",
        "beq ks_exit",
        "ldrsh r0, [r4, #0x26]",
        "ldrsh r1, [r4, #0x2a]",
        "add r0, r0, r1",
        "ldr r2, [r3, #%d]" % S_LASTDIAL,
        "str r0, [r3, #%d]" % S_LASTDIAL,
        "cmp r0, #0",
        "beq ks_exit",
        "cmp r0, r2",
        "beq ks_exit",
        "ldr r1, [r3, #%d]" % S_SEL,
        "cmp r0, #0",
        "ble ks_dneg",
        "adds r1, #1",
        "ldr r0, [r3, #%d]" % S_DPOS,
        "adds r0, #1",
        "str r0, [r3, #%d]" % S_DPOS,
        "b ks_clamp",
        "ks_dneg:",
        "subs r1, #1",
        "ldr r0, [r3, #%d]" % S_DNEG,
        "adds r0, #1",
        "str r0, [r3, #%d]" % S_DNEG,
        "ks_clamp:",
        "cmp r1, #0",
        "bge ks_hi",
        "movs r1, #0",
        "ks_hi:",
        "cmp r1, #2",
        "ble ks_store",
        "movs r1, #2",
        "ks_store:",
        "str r1, [r3, #%d]" % S_SEL,
        "ks_exit:",
        "pop {r0-r7, lr}",
        "bx lr",
    ]
    return S.fix_external_bls(S.assemble(src, STUB_VA, "menu double stub"),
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
                       (STATE_VA, STATE_BYTES)):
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
        # State init: magic + zero the rest on the first load.
        *S.mm("r4", STATE_VA), "ldr r0, [r4]",
        *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "beq state_ok",
        "str r1, [r4]",
        "mov r5, r4", "adds r5, #4", "movs r0, #0", "movs r1, #31",
        "clear_state:",
        "str r0, [r5], #4", "subs r1, #1", "bne clear_state",
        "state_ok:",
        # Install the read-only key-scan hook; log the site word and status.
        *S.mm("r4", KEYSCAN_SITE), "ldr r8, [r4]",
        *S.mm("r5", STATE_VA), "str r8, [r5, #%d]" % S_SITE,
        "movs r7, #0",
        *S.mm("r1", KEYSCAN_ORIG), "cmp r8, r1", "bne ks_done",
        *S.mm("r1", new_bl), "str r1, [r4]", "orr r7, r7, #1",
        "ks_done:",
        *S.mm("r5", STATE_VA), "str r7, [r5, #%d]" % S_INSTALL,
        # Copy the persistent state to the low buffer and log it.
        *S.mm("r5", LOWBUF), *S.mm("r6", STATE_VA), "mov r7, r5",
        "movw r0, #%d" % (STATE_BYTES // 4),
        "copy_state:",
        "ldr r1, [r6], #4", "str r1, [r7], #4",
        "subs r0, #1", "bne copy_state",
        "mov r0, r5", "movw r1, #%d" % STATE_BYTES,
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
    assert STATE_VA == 0x847C0D00
    assert STATE_VA + STATE_BYTES <= 0x847C0E00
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
        "stub": hex(STUB_VA), "key_state": hex(KEY_STATE),
        "state_va": hex(STATE_VA), "state_magic": hex(STATE_MAGIC),
        "state_bytes": STATE_BYTES, "path": PATH_ACT.decode("latin1"),
        "installer_len": len(inst), "log_len": len(logfn),
        "sync_len": len(sync), "stub_len": len(stub),
    }
    open(REPORT, "w", encoding="utf-8").write(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    print("built", OUT)


if __name__ == "__main__":
    main()
