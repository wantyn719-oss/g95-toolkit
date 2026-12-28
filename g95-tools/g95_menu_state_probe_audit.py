#!/usr/bin/env python3
"""Static audit of the menu_on entry probe."""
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
import g95_menu_state_probe_build as B                             # noqa: E402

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

    assert B.MENU_STATE == A.program_link_to_runtime(0x041C0C30) == 0x84040C30
    assert B.MENU_STATE_NEXT == 0x84040C34
    assert B.RING_VA == 0x0639A340
    assert B.RING_VA + B.RING_BYTES <= 0x0639ACA4
    prog = open(PROGRAM, "rb").read()
    got = struct.unpack_from("<I", prog, 0x041C0C30 - PBASE)[0]
    assert got == B.MENU_STATE_ORIG, (hex(got), hex(B.MENU_STATE_ORIG))
    print("address/original word OK: 0x84040C30 / 0x41F0E92D")

    ins = list(MD.disasm(struct.pack("<I", int(rep["menu_new_bl"], 16)),
                         B.MENU_STATE, count=1))[0]
    assert ins.mnemonic == "b.w" and \
        int(ins.op_str.lstrip("#"), 16) == B.STUB_VA
    print("entry b.w target OK: -> stub")

    st = blob[B.STUB_OFF:B.STUB_OFF + rep["stub_len"]]
    stt = text(st, B.STUB_VA)
    for want in ("push {r0, r1, r2, r3, r4, lr}",
                 "movw r3, #0xa340", "movt r3, #0x639",
                 "ldr r12, [r3]", "movw r0, #0x4341",
                 "movt r0, #0x3454", "cmp r12, r0",
                 "ldr r0, [r3, #4]", "cmp r0, #0xe",
                 "movw r1, #0x104", "ldr r1, [sp, #4]",
                 "movw r1, #0x105", "ldr r1, [sp]",
                 "adds r0, #2", "str r0, [r3, #4]",
                 "movw r3, #0xe00", "movt r3, #0x847c",
                 "pop {r0, r1, r2, r3, r4, lr}"):
        assert want in stt, (want, stt)
    assert st[-8:-4] == bytes.fromhex("2de9f041"), st[-8:].hex()
    assert st[-4:] == B.bw(B.STUB_VA + len(st) - 4, B.MENU_STATE_NEXT)
    print("stub OK: records 0x104/0x105, original prologue, b.w entry+4")

    inst = blob[B.INST_OFF:B.INST_OFF + rep["installer_len"]]
    it = text(inst, B.INST_VA)
    for want in ("movw r4, #0xc30", "movt r4, #0x8404",
                 "movw r4, #0xa340", "movt r4, #0x639",
                 "movw r1, #0x1f1", "movw r1, #0x1f2",
                 "movw r2, #0x600", "movt r2, #0x847d"):
        assert want in it, (want, it)
    ext = [t for _, t in bls(inst, B.INST_VA)
           if not (B.INST_VA <= t < B.INST_VA + len(inst))]
    assert ext == [B.LOG_VA, B.SYNC_VA], [hex(t) for t in ext]
    print("installer OK: entry patch + 0x1f1/0x1f2 diagnostics")

    logfn = blob[B.LOG_OFF:B.LOG_OFF + rep["log_len"]]
    ext = [t for _, t in bls(logfn, B.LOG_VA)
           if not (B.LOG_VA <= t < B.LOG_VA + len(logfn))]
    assert ext == [B.FS_PARSE, B.FS_OPEN, B.FS_WRITE, B.FS_CLOSE, B.FS_FLUSH]
    assert blob[B.PATH_OFF:B.PATH_OFF + len(B.PATH_ACT)] == B.PATH_ACT
    print("log/path OK: A:\\G95ACT.BIN")
    print("MENU-STATE PROBE STATIC AUDIT PASS")


if __name__ == "__main__":
    main()
