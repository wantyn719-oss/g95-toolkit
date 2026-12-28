#!/usr/bin/env python3
"""Audit the B4a' present-hook menu prototype."""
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
import g95_menu_present_build as B                                # noqa: E402

PB1 = os.path.join(BASE, "firmware/decoded/05_postboot1.bin")
PB1_BASE = 0x047F0000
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

    assert B.PRESENT_SITE == 0x848F1AD0
    assert B.PRESENT_ORIG == 0x43F8E92D
    assert B.STATE_VA == 0x847C0D00
    assert B.STATE_VA + B.STATE_BYTES <= 0x847C0E00
    pb1 = open(PB1, "rb").read()
    got = struct.unpack_from(
        "<I", pb1, (B.PRESENT_SITE - 0x80000000) - PB1_BASE)[0]
    assert got == B.PRESENT_ORIG, (hex(got), hex(B.PRESENT_ORIG))
    print("present site/original OK: 0x848F1AD0 / 0x43F8E92D")

    ins = list(MD.disasm(struct.pack("<I", int(rep["new_b"], 16)),
                         B.PRESENT_SITE, count=1))[0]
    assert ins.mnemonic in ("b", "b.w") and \
        int(ins.op_str.lstrip("#"), 16) == B.TRAMP_VA
    print("present hook is B.W -> trampoline (LR preserved)")

    tr = blob[B.TRAMP_OFF:B.TRAMP_OFF + rep["tramp_len"]]
    tt = text(tr, B.TRAMP_VA)
    for want in ("push {r0, r1, r2, r3, lr}",
                 f"bl #{B.TICK_VA:#x}",
                 "pop {r0, r1, r2, r3, lr}",
                 "push {r3, r4, r5, r6, r7, r8, sb, lr}",
                 f"b #{B.PRESENT_BACK:#x}"):
        assert want in tt, (want, tt)
    # The original first instruction must be replayed byte-for-byte.
    assert tr[-8:-4] == b"\x2d\xe9\xf8\x43", tr.hex()
    print("trampoline OK: save LR, tick, replay push.w, b.w back")

    tk = blob[B.TICK_OFF:B.TICK_OFF + rep["tick_len"]]
    kt = text(tk, B.TICK_VA)
    for want in ("push {r0, r1, r2, r3, r4, r5, r6, r7, lr}",
                 "movw r3, #0xd00", "movt r3, #0x847c",
                 "movw r0, #0x454d", "movt r0, #0x554e",
                 "ldr r0, [r3, #0x3c]", "cmp r0, #0x5a",
                 "movw r4, #0x8348", "movt r4, #0x625",
                 "ldr r0, [r4, #0xc]", "tst r0, #0x20",
                 "cmp r0, #0xf",
                 "ldrsh r0, [r4, #0x26]", "ldrsh r1, [r4, #0x2a]",
                 "cmp r1, #2",
                 "movw r5, #0xe00", "movt r5, #0x847c",
                 "str r0, [r5]",
                 "pop {r0, r1, r2, r3, r4, r5, r6, r7, lr}", "bx lr"):
        assert want in kt, (want, kt)
    assert not any(s.startswith("str") and "[r4" in s for s in kt), kt
    print("tick OK: frame hold 15, Playback 0x20, dial 0x26/0x2a, ks read-only")

    inst = blob[B.INST_OFF:B.INST_OFF + rep["installer_len"]]
    it = text(inst, B.INST_VA)
    for want in ("movw r4, #0x1ad0", "movt r4, #0x848f",
                 "movw r4, #0xd00", "movt r4, #0x847c",
                 "movw r5, #0xa140", "movt r5, #0x639",
                 "movw r6, #0xd00", "movt r6, #0x847c",
                 "movw r2, #0x640", "movt r2, #0x847d",
                 "movw r1, #0x454d", "movt r1, #0x554e"):
        assert want in it, (want, it)
    ext = [t for _, t in bls(inst, B.INST_VA)
           if not (B.INST_VA <= t < B.INST_VA + len(inst))]
    assert ext == [B.LOG_VA, B.SYNC_VA], [hex(t) for t in ext]
    print("installer OK: present B.W patch + state init + log/sync")

    logfn = blob[B.LOG_OFF:B.LOG_OFF + rep["log_len"]]
    ext = [t for _, t in bls(logfn, B.LOG_VA)
           if not (B.LOG_VA <= t < B.LOG_VA + len(logfn))]
    assert ext == [B.FS_PARSE, B.FS_OPEN, B.FS_WRITE, B.FS_CLOSE, B.FS_FLUSH]
    assert blob[B.PATH_OFF:B.PATH_OFF + len(B.PATH_ACT)] == B.PATH_ACT
    print("log/path OK: A:\\G95MENU.BIN")
    print("MENU PRESENT (B4a') STATIC AUDIT PASS")


if __name__ == "__main__":
    main()
