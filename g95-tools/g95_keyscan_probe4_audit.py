#!/usr/bin/env python3
"""Audit the KSN3 normal-mode key-scan probe (probe4 builder).

The KSN3 probe is the one with hardware evidence (MENU bit 0x10,
`research/evidence/keyscan_menu_bit_hw_2026-12-11.json`). The older probe2 audit
expects KSN2, so it cannot audit this file. This audit checks the actual
KSN3 properties and the hard safety rule: the stub calls the original scan
first, only reads `ks`, never writes it, and clears the load guard.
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
import g95_keyscan_probe4_build as B                              # noqa: E402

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
    assert B.RING_VA == 0x847C0D00
    assert B.RING_VA + B.RING_BYTES <= 0x847C0D90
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
                 "ldr r12, [r3]", "movw r0, #0x534b",
                 "movt r0, #0x334e", "cmp r12, r0",
                 "ldr r0, [r3, #8]", "adds r0, #1",
                 "str r0, [r3, #8]",
                 "ldr r0, [r3, #0xc]",
                 "movs r0, #0",
                 "movw r4, #0x8348", "movt r4, #0x625",
                 "movw r5, #0x839c", "movt r5, #0x625",
                 "movs r6, #0", "ldr r2, [r4], #4",
                 "ldr r7, [r5], #4", "cmp r2, r7",
                 "cmp r0, #0xc",
                 "movw r1, #0x300", "movw r1, #0x320",
                 "cmp r6, #0x15",
                 "adds r0, #2", "str r0, [r3, #4]",
                 "movs r0, #1", "str r0, [r3, #0xc]",
                 "movw r3, #0xe00", "movt r3, #0x847c",
                 "pop {r0, r1, r2, r3, r4, r5, r6, r7, lr}", "bx lr"):
        assert want in stt, (want, stt)
    assert any(s.startswith("cbnz r0") for s in stt), stt
    bl = [t for _, t in bls(st, B.STUB_VA)
          if not (B.STUB_VA <= t < B.STUB_VA + len(st))]
    assert bl == [B.KEYSCAN_TARGET], [hex(x) for x in bl]
    assert stt.index("bl #0x840f0c02") < stt.index("movw r3, #0xd00")
    # Hard rule: the stub only loads ks[0]/ks[1]; it must never store to them.
    assert not any(s.startswith("str") and ("[r4" in s or "[r5" in s)
                   for s in stt), stt
    print("stub OK: original first, KSN3, 21 words, max 12, ks read-only, guard=0")

    inst = blob[B.INST_OFF:B.INST_OFF + rep["installer_len"]]
    it = text(inst, B.INST_VA)
    for want in ("movw r4, #0x8ef6", "movt r4, #0x83f7",
                 "movw r4, #0xd00", "movt r4, #0x847c",
                 "movw r5, #0xa140", "movt r5, #0x639",
                 "movw r2, #0x600", "movt r2, #0x847d"):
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
    print("log/path OK: A:\\G95ACT.BIN")
    print("KEY-SCAN PROBE v4 (KSN3) STATIC AUDIT PASS")


if __name__ == "__main__":
    main()
