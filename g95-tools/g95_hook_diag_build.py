#!/usr/bin/env python3
"""Build a pure read-only hook-site diagnostic.

Installer reads the current runtime words at the menu-open call sites and the
LUT/UI hook sites, writes them to A:\\G95DBG.BIN (28 bytes), and returns.
No hooks are installed, no cache is flushed, no camera state is written.
Purpose: distinguish 'installer skipped the patch' from 'patch installed but
the button path is elsewhere'.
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

OUT_DIR = os.environ.get("G95_DBG_OUTDIR",
                         os.path.join(BASE, "archive/experiments/hook_diag"))
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "hook_diag_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT
HDR = 0x20
INST_OFF = 0x020
INST_MAX = 0x200
LOG_OFF = 0x240
LOG_MAX = 0xB0
PATH_OFF = 0x300
DBG_OFF = 0x320
DBG_BYTES = 28
PLUGIN_SIZE = 0x380

INST_VA = PLUGIN_LOAD + INST_OFF
LOG_VA = PLUGIN_LOAD + LOG_OFF
DBG_VA = PLUGIN_LOAD + DBG_OFF

MENU_SITE_A = A.program_link_to_runtime(0x043D3FF4)
MENU_SITE_B = A.program_link_to_runtime(0x0442C55A)
EVENT_HOOK = A.program_link_to_runtime(0x0445AF82)
LIVE_HOOK = A.program_link_to_runtime(0x041DC506)
STILL_HOOK = A.program_link_to_runtime(0x041DC99E)
UI_HOOK = 0x847F0034

PATH_DBG = b"A:" + bytes([92]) + b"G95DBG.BIN" + bytes([0])
FS_PARSE = A.program_link_to_runtime(0x0437F534)
FS_OPEN = A.program_link_to_runtime(0x042E8268)
FS_WRITE = A.program_link_to_runtime(0x042E8552)
FS_CLOSE = A.program_link_to_runtime(0x042E839E)
FS_FLUSH = A.program_link_to_runtime(0x043C285E)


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
        S.assemble(src, LOG_VA, "debug log"), LOG_VA,
        [FS_PARSE, FS_OPEN, FS_WRITE, FS_CLOSE, FS_FLUSH])


def build_installer() -> bytes:
    src = [
        "push {r4-r11, lr}",
        "sub sp, #0x20",
        *S.mm("r4", DBG_VA),
        *S.mm("r0", 0x31474244),             # 'DBG1'
        "str r0, [r4]",
        *S.mm("r5", MENU_SITE_A), "ldr r0, [r5]", "str r0, [r4, #4]",
        *S.mm("r5", MENU_SITE_B), "ldr r0, [r5]", "str r0, [r4, #8]",
        *S.mm("r5", EVENT_HOOK), "ldr r0, [r5]", "str r0, [r4, #0xc]",
        *S.mm("r5", LIVE_HOOK), "ldr r0, [r5]", "str r0, [r4, #0x10]",
        *S.mm("r5", STILL_HOOK), "ldr r0, [r5]", "str r0, [r4, #0x14]",
        *S.mm("r5", UI_HOOK), "ldr r0, [r5]", "str r0, [r4, #0x18]",
        "mov r0, r4",
        "movs r1, #%d" % DBG_BYTES,
        *S.mm("r2", PLUGIN_LOAD + PATH_OFF),
        f"bl #{LOG_VA:#x}",
        "add sp, #0x20",
        "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, INST_VA, "debug installer"), INST_VA, [LOG_VA])


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    logfn = build_log()
    inst = build_installer()
    assert len(logfn) <= LOG_MAX, hex(len(logfn))
    assert len(inst) <= INST_MAX, hex(len(inst))

    blob = bytearray(PLUGIN_SIZE)
    blob[INST_OFF:INST_OFF + len(inst)] = inst
    blob[LOG_OFF:LOG_OFF + len(logfn)] = logfn
    blob[PATH_OFF:PATH_OFF + len(PATH_DBG)] = PATH_DBG
    assert PATH_OFF + len(PATH_DBG) <= DBG_OFF
    assert DBG_OFF + DBG_BYTES <= PLUGIN_SIZE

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
        "sites": {
            "menu_a": hex(MENU_SITE_A), "menu_b": hex(MENU_SITE_B),
            "event": hex(EVENT_HOOK), "live": hex(LIVE_HOOK),
            "still": hex(STILL_HOOK), "ui": hex(UI_HOOK),
        },
        "path": PATH_DBG.decode("latin1"), "dbg_bytes": DBG_BYTES,
        "installer_len": len(inst), "log_len": len(logfn),
    }
    open(REPORT, "w", encoding="utf-8").write(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    print("built", OUT)


if __name__ == "__main__":
    main()
