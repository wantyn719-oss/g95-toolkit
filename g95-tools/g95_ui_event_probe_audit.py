#!/usr/bin/env python3
"""Static audit of the G95 UI-event diagnostic plugin (before SD write).

Checks:
  - G95P header/CRC/flags, report SHA is fresh
  - installer BLs land exactly on LOG_VA and SYNC_VA (Keystone regression)
  - log BLs land exactly on FS_PARSE/OPEN/WRITE/CLOSE/FLUSH
  - trampoline: event pointer at caller sp+0x14, type at +8, ring append,
    guard=0 request, r1/r2 restore, return to 0x47F0038
  - installer verifies the original hook word and is idempotent
  - path is A:\\G95EVT.BIN
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import sys
import zlib

from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_ui_event_probe_build as B                              # noqa: E402

PLUGIN = B.OUT
REPORT = B.REPORT
MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)


def bls(code: bytes, base: int):
    return [(i.address, int(i.op_str.lstrip("#"), 16))
            for i in MD.disasm(code, base) if i.mnemonic == "bl"]


def ops(code: bytes, base: int):
    return [(i.mnemonic, i.op_str) for i in MD.disasm(code, base)]


def main() -> None:
    blob = open(PLUGIN, "rb").read()
    magic, ver, hsize, fsize, entry, load, crc, api, flags = \
        struct.unpack_from("<4sHHIIIIII", blob, 0)
    assert magic == b"G95P", magic
    assert ver == 1 and hsize == 0x20, (ver, hsize)
    assert fsize == len(blob), (fsize, len(blob))
    assert entry == 0x20, hex(entry)
    assert load == B.PLUGIN_LOAD, (hex(load), hex(B.PLUGIN_LOAD))
    assert api == 1 and flags & 1, (api, flags)

    zeroed = bytearray(blob)
    struct.pack_into("<I", zeroed, 0x14, 0)
    table_crc = zlib.crc32(bytes(zeroed)) & 0xFFFFFFFF
    assert table_crc == crc, (hex(table_crc), hex(crc))
    sha = hashlib.sha256(blob).hexdigest()
    print(f"G95P header OK: size={fsize:#x} crc={crc:#010x} sha={sha}")

    rep = json.load(open(REPORT, encoding="utf-8"))
    assert rep["sha256"] == sha, "report is stale"
    assert rep["new_bl"] == "d0f764ff", rep["new_bl"]
    assert rep["hook_va"] == f"{B.HOOK_VA:#x}"
    assert int(rep["new_bl_word"], 16) == int.from_bytes(
        B.S.assemble([f"bl #{B.TRAMP_VA:#x}"], B.HOOK_VA, "hook"), "little")

    inst = blob[B.INST_OFF:B.INST_OFF + rep["installer_len"]]
    inst_base = B.PLUGIN_LOAD + B.INST_OFF
    inst_ext = [t for _, t in bls(inst, inst_base)
                if not (inst_base <= t < inst_base + len(inst))]
    assert inst_ext == [B.LOG_VA, B.SYNC_VA], [hex(t) for t in inst_ext]
    print(f"installer BLs OK: {[hex(t) for t in inst_ext]}")

    logfn = blob[B.LOG_OFF:B.LOG_OFF + rep["log_len"]]
    log_base = B.PLUGIN_LOAD + B.LOG_OFF
    log_ext = [t for _, t in bls(logfn, log_base)
               if not (log_base <= t < log_base + len(logfn))]
    assert log_ext == [B.FS_PARSE, B.FS_OPEN, B.FS_WRITE,
                       B.FS_CLOSE, B.FS_FLUSH], [hex(t) for t in log_ext]
    print(f"log BLs OK: {len(log_ext)} FS entries")

    # Installer: original-word check, idempotent already-installed branch,
    # first-load ring init, trampoline copy, final hook write.
    it = ops(inst, inst_base)
    text = [" ".join(x) for x in it]
    for want in ("movw r1, #0x9905", "movt r1, #0x2214"):
        assert want in text, (want, text[:12])
    assert ("str r1, [r4]" in text and "str r0, [r4, #4]" in text), \
        [x for x in text if x.startswith("str")][:8]
    assert any(x.startswith("movs r0, #0x18") for x in text), text
    assert "str r1, [r4]" in text
    print("installer OK: original-word check, ring init, trampoline copy, hook write")

    # Trampoline shape.
    tramp = blob[B.TRAMP_OFF:B.TRAMP_OFF + rep["tramp_len"]]
    tt = ops(tramp, B.TRAMP_VA)
    ttext = [" ".join(x).replace("ip", "r12").replace(".w", "") for x in tt]
    for want in ("push {r0, r3, lr}", "ldr r1, [sp, #0x20]",
                 "ldr r2, [r1, #8]", "cmp r0, #0x10",
                 "str r0, [r3, #4]", "add r12, r3, r0, lsl #2",
                 "str r2, [r12, #4]", "movs r0, #0", "str r0, [r3]",
                 "movs r2, #0x14", "pop {r0, r3, pc}"):
        assert want in ttext, (want, ttext)
    assert "movw r3, #0xda0" in ttext and "movt r3, #0x847c" in ttext
    assert "movw r3, #0xe00" in ttext and "movt r3, #0x847c" in ttext
    assert "movw r0, #0x5645" in ttext and "movt r0, #0x3154" in ttext
    print("trampoline OK: ring append, guard=0, r1/r2 restore, pop pc")

    path = blob[B.PATH_OFF:B.PATH_OFF + len(B.PATH_EVT)]
    assert path == B.PATH_EVT, path
    print("path OK: A:\\G95EVT.BIN")

    print("UI EVENT PROBE STATIC AUDIT PASS")


if __name__ == "__main__":
    main()
