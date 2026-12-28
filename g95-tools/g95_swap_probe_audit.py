#!/usr/bin/env python3
"""Audit the read-only G95 swap-funnel probe."""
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
import g95_swap_probe_build as B                                 # noqa: E402

MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)


def text(code, base):
    return [(i.mnemonic + " " + i.op_str).replace("ip", "r12")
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
    rep = json.load(open(B.REPORT, encoding="utf-8"))
    sha = hashlib.sha256(blob).hexdigest()
    assert rep["sha256"] == sha
    print(f"G95P header OK: size={fsize:#x} crc={crc:#010x} sha={sha}")

    assert B.FUNNEL_SITE == 0x848DE420
    assert B.FUNNEL_CONT == 0x848DE424
    assert B.FUNNEL_ORIG == 0x3A14B570
    assert B.SCREEN_CTX == 0x07F9F810
    new_b = int(rep["new_b"], 16)
    ins = list(MD.disasm(struct.pack("<I", new_b), B.FUNNEL_SITE, count=1))[0]
    assert ins.mnemonic in ("b", "b.w") and int(ins.op_str.lstrip("#"), 16) == B.TRAMP_VA
    print("funnel patch OK: b.w -> trampoline at 0x847d0440")

    tr = blob[B.TRAMP_OFF:B.TRAMP_OFF + rep["tramp_len"]]
    tt = text(tr, B.TRAMP_VA)
    for want in ("push.w {r0, r1, r2, r3, r12, lr}",
                 "bl #0x847d0480",
                 "pop.w {r0, r1, r2, r3, r12, lr}",
                 "push {r4, r5, r6, lr}",
                 "subs r2, #0x14",
                 "b.w #0x848de424"):
        assert want in tt, (want, tt)
    assert "pop {r4, r5, r6, pc}" not in tt
    print("trampoline OK: probe first, replay prologue, b.w to 0x848de424")

    pr = blob[B.PROBE_OFF:B.PROBE_OFF + rep["probe_len"]]
    pt = text(pr, B.PROBE_VA)
    for want in ("mov r8, r0", "mov sb, r1",
                 "movw r3, #0xd00", "movt r3, #0x847c",
                 "movw r0, #0xf810", "movt r0, #0x7f9",
                 "ldr r1, [r0, #0x2c]",
                 "movs r2, #6",
                 "ldrh r0, [r1, #0xe]",
                 "ldr r0, [r1, #0x10]",
                 "ldr r0, [r1, #0x14]",
                 "movw r0, #0xe00", "movt r0, #0x847c",
                 "str r1, [r0]"):
        assert want in pt, (want, pt)
    assert not any(s.startswith("bl ") for s in pt), pt
    assert not any(s.startswith("str") and "[r1" in s for s in pt), pt
    print("probe OK: screen record read, fields stored, guard cleared, no calls")

    logfn = blob[B.LOG_OFF:B.LOG_OFF + rep["log_len"]]
    ext = [t for _, t in bls(logfn, B.LOG_VA)
           if not (B.LOG_VA <= t < B.LOG_VA + len(logfn))]
    assert ext == [B.FS_PARSE, B.FS_OPEN, B.FS_WRITE, B.FS_CLOSE, B.FS_FLUSH]
    assert blob[B.PATH_OFF:B.PATH_OFF + len(B.PATH_ACT)] == B.PATH_ACT
    print("log/path OK: A:\\G95SWAP.BIN")
    print("SWAP PROBE STATIC AUDIT PASS")


if __name__ == "__main__":
    main()
