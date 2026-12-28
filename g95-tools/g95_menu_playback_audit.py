#!/usr/bin/env python3
"""Audit the playback-mode AF/AE menu prototype.

The stub calls the original key scan first, only reads `ks`, toggles the
playback-mode flag on the Playback edge, opens the menu on the first AF/AE
press in playback, cycles the selection 0..2 on later AF/AE presses, and
closes the menu (clearing the load guard) when playback is left.
It never writes `ks` and does not install a display/LUT hook.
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
import g95_menu_playback_build as B                                # noqa: E402

PROGRAM = os.path.join(BASE, "firmware/decoded/03_program.bin")
PBASE = 0x04000000
MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)


def text(code, base):
    return [(i.mnemonic + " " + i.op_str).replace("ip", "r12").replace(".w", "")
            for i in MD.disasm(code, base)]


def bls(code, base):
    return [(i.address, int(i.op_str.lstrip("#"), 16))
            for i in MD.disasm(code, base) if i.mnemonic == "bl"]


def main():
    blob = open(B.OUT, "rb").read()
    magic, ver, hsize, fsize, entry, load, crc, api, flags = \
        struct.unpack_from("<4sHHIIIIII", blob, 0)
    assert magic == b"G95P" and ver == 1 and hsize == 0x20
    assert fsize == len(blob) and entry == 0x20
    assert load == B.PLUGIN_LOAD and api == 1 and flags & 1
    zeroed = bytearray(blob)
    struct.pack_into("<I", zeroed, 0x14, 0)
    assert (zlib.crc32(bytes(zeroed)) & 0xFFFFFFFF) == crc
    sha = hashlib.sha256(blob).hexdigest()
    rep = json.load(open(B.REPORT, encoding="utf-8"))
    assert rep["sha256"] == sha
    print(f"G95P header OK: size={fsize:#x} crc={crc:#010x} sha={sha}")

    assert B.KEYSCAN_SITE == A.program_link_to_runtime(0x040F8EF6) == 0x83F78EF6
    assert B.KEYSCAN_TARGET == A.program_link_to_runtime(0x04270C02) == 0x840F0C02
    assert B.STATE_VA == 0x847C0D00
    assert B.STATE_VA + B.STATE_BYTES <= 0x847C0E00
    prog = open(PROGRAM, "rb").read()
    got = struct.unpack_from("<I", prog, 0x040F8EF6 - PBASE)[0]
    assert got == B.KEYSCAN_ORIG, (hex(got), hex(B.KEYSCAN_ORIG))
    print("address/original word OK: 0x83F78EF6 / 0xFE84F177")

    ins = list(MD.disasm(struct.pack("<I", int(rep["new_bl"], 16)),
                         B.KEYSCAN_SITE, count=1))[0]
    assert ins.mnemonic == "bl" and \
        int(ins.op_str.lstrip("#"), 16) == B.STUB_VA
    print("normal key-scan BL target OK: -> stub")

    st = blob[B.STUB_OFF:B.STUB_OFF + rep["stub_len"]]
    stt = text(st, B.STUB_VA)
    for want in ("push {r0, r1, r2, r3, r4, r5, r6, r7, lr}",
                 "bl #0x840f0c02",
                 "movw r3, #0xd00", "movt r3, #0x847c",
                 "ldr r12, [r3]", "movw r0, #0x454d",
                 "movt r0, #0x554e", "cmp r12, r0",
                 "movw r4, #0x8348", "movt r4, #0x625",
                 "ldr r0, [r4]", "tst r0, #0x400",
                 "ldr r2, [r4, #0xc]", "tst r2, #0x20",
                 "tst r1, #2", "tst r1, #1",
                 "cmp r0, #3", "movs r0, #0",
                 "movw r5, #0xe00", "movt r5, #0x847c",
                 "str r0, [r5]",
                 "pop {r0, r1, r2, r3, r4, r5, r6, r7, lr}", "bx lr"):
        assert want in stt, (want, stt)
    bl = [t for _, t in bls(st, B.STUB_VA)
          if not (B.STUB_VA <= t < B.STUB_VA + len(st))]
    assert bl == [B.KEYSCAN_TARGET], [hex(x) for x in bl]
    assert stt.index("bl #0x840f0c02") < stt.index("movw r3, #0xd00")
    # Hard rule: the stub must never store to the ks pointer (r4).
    assert not any(s.startswith("str") and "[r4" in s for s in stt), stt
    print("stub OK: original first, playback mode, AF/AE opens/cycles 0..2, "
          "Playback exit closes, ks read-only, guard=0")

    inst = blob[B.INST_OFF:B.INST_OFF + rep["installer_len"]]
    it = text(inst, B.INST_VA)
    for want in ("movw r4, #0x8ef6", "movt r4, #0x83f7",
                 "movw r4, #0xd00", "movt r4, #0x847c",
                 "movw r5, #0xa140", "movt r5, #0x639",
                 "movw r6, #0xd00", "movt r6, #0x847c",
                 "movw r2, #0x680", "movt r2, #0x847d",
                 "movw r1, #0x454d", "movt r1, #0x554e",
                 "movs r0, #2", "str r0, [r4, #0x1c]"):
        assert want in it, (want, it)
    ext = [t for _, t in bls(inst, B.INST_VA)
           if not (B.INST_VA <= t < B.INST_VA + len(inst))]
    assert ext == [B.LOG_VA, B.SYNC_VA], [hex(t) for t in ext]
    print("installer OK: normal site patch + copy to low buffer + diagnostics")

    logfn = blob[B.LOG_OFF:B.LOG_OFF + rep["log_len"]]
    ext = [t for _, t in bls(logfn, B.LOG_VA)
           if not (B.LOG_VA <= t < B.LOG_VA + len(logfn))]
    assert ext == [B.FS_PARSE, B.FS_OPEN, B.FS_WRITE, B.FS_CLOSE, B.FS_FLUSH]
    assert blob[B.PATH_OFF:B.PATH_OFF + len(B.PATH_ACT)] == B.PATH_ACT
    print("log/path OK: A:\\G95MENU.BIN")
    print("MENU PLAYBACK (AF/AE) STATIC AUDIT PASS")


if __name__ == "__main__":
    main()
