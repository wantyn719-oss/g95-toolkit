#!/usr/bin/env python3
"""Static audit of the NOVA-style key-scan probe."""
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
import g95_keyscan_probe_build as B                                # noqa: E402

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

    assert B.KEYSCAN_SITE == A.program_link_to_runtime(0x040F9060) == 0x83F79060
    assert B.KEYSCAN_TARGET == A.program_link_to_runtime(0x04270C02) == 0x840F0C02
    assert B.KEY_STATE == 0x06258348
    assert B.RING_VA == 0x06258400
    assert B.RING_VA + B.RING_BYTES <= 0x062584A4
    prog = open(PROGRAM, "rb").read()
    got = struct.unpack_from("<I", prog, 0x040F9060 - PBASE)[0]
    assert got == B.KEYSCAN_ORIG, (hex(got), hex(B.KEYSCAN_ORIG))
    print("address/original word OK: 0x83F79060 / 0xFDCFF177")

    ins = list(MD.disasm(struct.pack("<I", int(rep["new_bl"], 16)),
                         B.KEYSCAN_SITE, count=1))[0]
    assert ins.mnemonic == "bl" and \
        int(ins.op_str.lstrip("#"), 16) == B.STUB_VA
    print("key-scan hook BL target OK: -> stub")

    st = blob[B.STUB_OFF:B.STUB_OFF + rep["stub_len"]]
    stt = text(st, B.STUB_VA)
    for want in ("push {r0, r1, r2, r3, r4, lr}",
                 "movw r3, #0x8400", "movt r3, #0x625",
                 "ldr r12, [r3]", "movw r0, #0x534b",
                 "movt r0, #0x314e", "cmp r12, r0",
                 "ldr r0, [r3, #4]", "cmp r0, #8",
                 "movw r4, #0x8348", "movt r4, #0x625",
                 "movw r1, #0x200", "ldr r2, [r4]",
                 "ldr r2, [r4, #4]", "ldr r2, [r4, #8]",
                 "ldr r2, [r4, #0xc]",
                 "adds r0, #4", "str r0, [r3, #4]",
                 "ldr r1, [r3, #8]", "str r1, [r3, #8]",
                 "movw r3, #0xe00", "movt r3, #0x847c",
                 "pop {r0, r1, r2, r3, r4, lr}", "bx lr"):
        assert want in stt, (want, stt)
    bl = [t for _, t in bls(st, B.STUB_VA)
          if not (B.STUB_VA <= t < B.STUB_VA + len(st))]
    assert bl == [B.KEYSCAN_TARGET], [hex(x) for x in bl]
    # original scan first
    assert stt.index("bl #0x840f0c02") < stt.index("movw r3, #0x8400")
    print("stub OK: original scan first, then four state words, guard=0")

    inst = blob[B.INST_OFF:B.INST_OFF + rep["installer_len"]]
    it = text(inst, B.INST_VA)
    for want in ("movw r4, #0x9060", "movt r4, #0x83f7",
                 "movw r4, #0x8400", "movt r4, #0x625",
                 "movw r1, #0x1f1", "movw r1, #0x1f2",
                 "movw r2, #0x600", "movt r2, #0x847d"):
        assert want in it, (want, it)
    ext = [t for _, t in bls(inst, B.INST_VA)
           if not (B.INST_VA <= t < B.INST_VA + len(inst))]
    assert ext == [B.LOG_VA, B.SYNC_VA], [hex(t) for t in ext]
    print("installer OK: key-scan patch + diagnostics")

    logfn = blob[B.LOG_OFF:B.LOG_OFF + rep["log_len"]]
    ext = [t for _, t in bls(logfn, B.LOG_VA)
           if not (B.LOG_VA <= t < B.LOG_VA + len(logfn))]
    assert ext == [B.FS_PARSE, B.FS_OPEN, B.FS_WRITE, B.FS_CLOSE, B.FS_FLUSH]
    assert blob[B.PATH_OFF:B.PATH_OFF + len(B.PATH_ACT)] == B.PATH_ACT
    print("log/path OK: A:\\G95ACT.BIN")
    print("KEY-SCAN PROBE STATIC AUDIT PASS")


if __name__ == "__main__":
    main()
