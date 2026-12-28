#!/usr/bin/env python3
"""Audit the B2 key-drop probe."""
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
import g95_key_drop_build as B                                    # noqa: E402

PROGRAM = os.path.join(BASE, "firmware/decoded/03_program.bin")
PBASE = 0x04000000
MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)


def text(code, base):
    return [(i.mnemonic + " " + i.op_str).replace("ip", "r12").replace(".w", "")
            for i in MD.disasm(code, base)]


def bls(code, base):
    return [(i.address, int(i.op_str.lstrip("#"), 16))
            for i in MD.disasm(code, base) if i.mnemonic in ("bl", "blx")]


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

    assert B.RING_SITE == A.program_link_to_runtime(0x042D11C8) == 0x841511C8
    assert B.RING_TARGET == A.program_link_to_runtime(0x04332762) == 0x841B2762
    assert B.RING_ORIG == 0xFACBF061
    prog = open(PROGRAM, "rb").read()
    got = struct.unpack_from("<I", prog, 0x042D11C8 - PBASE)[0]
    assert got == B.RING_ORIG, (hex(got), hex(B.RING_ORIG))
    print(f"ring site/original OK: {B.RING_SITE:#x} / 0xFACBF061")

    ins = list(MD.disasm(struct.pack("<I", int(rep["new_bl"], 16)),
                         B.RING_SITE, count=1))[0]
    assert ins.mnemonic == "bl" and \
        int(ins.op_str.lstrip("#"), 16) == B.TRAMP_VA
    print("ring hook BL -> trampoline")

    tr = blob[B.TRAMP_OFF:B.TRAMP_OFF + rep["tramp_len"]]
    tt = text(tr, B.TRAMP_VA)
    for want in ("push {r0, r1, r2, r3, r4, r5, lr}",
                 "movw r4, #0x8348", "movt r4, #0x625",
                 "ldr r4, [r4, #0xc]", "tst r4, #0x20",
                 "movw r4, #0xd00", "movt r4, #0x847c",
                 "ldr r5, [r4, #0xc]", "adds r5, #1",
                 "str r5, [r4, #0xc]",
                 "pop {r0, r1, r2, r3, r4, r5, lr}", "bx lr",
                 f"b #{B.RING_TARGET:#x}"):
        assert want in tt, (want, tt)
    # No store to the ks pointer: the only store is after r4 is reloaded
    # with STATE_VA.
    assert tt.index("str r5, [r4, #0xc]") > tt.index("movw r4, #0xd00")
    print("trampoline OK: Playback dropped, other keys tail-branch to ring")

    inst = blob[B.INST_OFF:B.INST_OFF + rep["installer_len"]]
    it = text(inst, B.INST_VA)
    for want in ("movw r4, #0x11c8", "movt r4, #0x842d",
                 "movw r4, #0xd00", "movt r4, #0x847c",
                 "movw r5, #0xa140", "movt r5, #0x639",
                 "movw r6, #0xd00", "movt r6, #0x847c",
                 "movw r2, #0x600", "movt r2, #0x847d",
                 "movw r1, #0x5244", "movt r1, #0x504f"):
        assert want in it, (want, it)
    ext = [t for _, t in bls(inst, B.INST_VA)
           if not (B.INST_VA <= t < B.INST_VA + len(inst))]
    assert ext == [B.LOG_VA, B.SYNC_VA], [hex(t) for t in ext]
    print("installer OK: ring BL patch + state init + log/sync")

    logfn = blob[B.LOG_OFF:B.LOG_OFF + rep["log_len"]]
    ext = [t for _, t in bls(logfn, B.LOG_VA)
           if not (B.LOG_VA <= t < B.LOG_VA + len(logfn))]
    assert ext == [B.FS_PARSE, B.FS_OPEN, B.FS_WRITE, B.FS_CLOSE, B.FS_FLUSH]
    assert blob[B.PATH_OFF:B.PATH_OFF + len(B.PATH_ACT)] == B.PATH_ACT
    print("log/path OK: A:\\G95DROP.BIN")
    print("KEY-DROP PROBE STATIC AUDIT PASS")


if __name__ == "__main__":
    main()
