#!/usr/bin/env python3
"""Build the UI-loader test plugin: write a UILOAD record to A:\\G95W.TXT.

The plugin is loaded by the postboot1 UI-loop loader at 0x847D0000 (entry
+0x20). It uses the probe31 FS write recipe: parse -> open-write (r3=1,
[sp]=1) -> write 32 B -> close -> flush. On success A:\\G95W.TXT starts with
`UILOAD`, proving the UI loader executed the plugin.

Output: archive/experiments/ui_loader_probe/G95LDR.BIN
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-sdk"))
import build_plugin as SDK                                        # noqa: E402

OUT_DIR = os.path.join(BASE, "archive/experiments/ui_loader_probe")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "ui_loader_plugin_report.json")

ENTRY = 0x847D0020
PATH_ABS = 0x847D0180
REC_ABS = 0x847D01A0
PATH_BYTES = b"A:" + bytes([92]) + b"G95W.TXT" + bytes([0])
RECORD = b"UILOAD" + bytes(26)

SRC = [
    "push {r4, r5, r6, r7, lr}",
    "sub sp, #0x40",
    "mov r7, #0",
    # parse path
    f"movw r0, #{PATH_ABS & 0xffff:#x}", f"movt r0, #{PATH_ABS >> 16:#x}",
    "add r1, sp, #0x2c",
    "add r2, sp, #0x30",
    "bl #0x841ff534",
    # open for write (existing file): r3=1, [sp]=1, [sp+4]=0
    "movs r0, #1",
    "str r0, [sp]",
    "str r7, [sp, #4]",
    "ldr r0, [sp, #0x2c]",
    "add r1, sp, #0x24",
    "ldr r2, [sp, #0x30]",
    "movs r3, #1",
    "bl #0x84168268",
    "cmp r0, #0",
    "bne done",
    # write 32 bytes
    "str r7, [sp]",
    "str r7, [sp, #4]",
    "ldr r0, [sp, #0x24]",
    f"movw r1, #{REC_ABS & 0xffff:#x}", f"movt r1, #{REC_ABS >> 16:#x}",
    "movs r2, #32",
    "add r3, sp, #0x20",
    "bl #0x84168552",
    # close + full cache refresh
    "ldr r0, [sp, #0x24]",
    "movs r1, #0",
    "bl #0x8416839e",
    "bl #0x8424285e",
    "done:",
    "add sp, #0x40",
    "pop {r4, r5, r6, r7, pc}",
]


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    from keystone import Ks, KS_ARCH_ARM, KS_MODE_THUMB
    ks = Ks(KS_ARCH_ARM, KS_MODE_THUMB)
    enc, _ = ks.asm("\n".join(SRC), ENTRY)
    code = bytes(enc)
    path_off = PATH_ABS - ENTRY
    rec_off = REC_ABS - ENTRY
    if len(code) > path_off:
        raise SystemExit(f"code {len(code):#x} overlaps path {path_off:#x}")
    body = bytearray(max(rec_off + len(RECORD), path_off + len(PATH_BYTES)))
    body[:len(code)] = code
    body[path_off:path_off + len(PATH_BYTES)] = PATH_BYTES
    body[rec_off:rec_off + len(RECORD)] = RECORD
    blob = SDK.build(bytes(body), 1)   # flags=1 (load once)
    open(OUT, "wb").write(blob)
    # verify header + payload bytes
    assert blob[:4] == b"G95P"
    ver, hsz, fsz, entry, load, crc, api, flags = struct.unpack_from("<HHIIIIII", blob, 4)
    assert (ver, hsz, entry, load, api, flags) == (1, 0x20, 0x20, 0x847D0000, 1, 1)
    assert fsz == len(blob)
    assert blob[0x20 + path_off:0x20 + path_off + len(PATH_BYTES)] == PATH_BYTES
    assert blob[0x20 + rec_off:0x20 + rec_off + len(RECORD)] == RECORD
    rep = {
        "plugin": OUT, "size": len(blob),
        "sha256": hashlib.sha256(blob).hexdigest(),
        "entry_exec": hex(ENTRY), "code_len": len(code),
        "path": PATH_BYTES.decode("latin1"), "record": RECORD.decode("latin1"),
        "flags": 1,
    }
    open(REPORT, "w", encoding="utf-8").write(json.dumps(rep, indent=2))
    print(json.dumps(rep, indent=2))
    print("UI loader test plugin OK")


if __name__ == "__main__":
    main()
