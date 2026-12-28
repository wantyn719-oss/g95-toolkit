#!/usr/bin/env python3
"""Static audit of the event-only UI-action probe (NOVA-style order)."""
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
import g95_ui_action_probe2_build as B                             # noqa: E402

PROGRAM = os.path.join(BASE, "firmware/decoded/03_program.bin")
PROGRAM_BASE = 0x04000000
MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)


def text(code: bytes, base: int):
    return [(i.mnemonic + " " + i.op_str).replace("ip", "r12").replace(".w", "")
            for i in MD.disasm(code, base)]


def bls(code: bytes, base: int):
    out = []
    for i in MD.disasm(code, base):
        if i.mnemonic == "bl":
            out.append((i.address, int(i.op_str.lstrip("#"), 16)))
    return out


def main() -> None:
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
    print(f"G95P header OK: size={fsize:#x} crc={crc:#010x} sha={sha}")

    rep = json.load(open(B.REPORT, encoding="utf-8"))
    assert rep["sha256"] == sha, "report is stale"

    assert B.EVENT_HOOK == A.program_link_to_runtime(0x0445AF82) == 0x842DAF82
    assert B.EVENT_TARGET == A.program_link_to_runtime(0x0445A828) == 0x842DA828
    assert B.LIVE_HOOK == A.program_link_to_runtime(0x041DC506) == 0x8405C506
    assert B.STILL_HOOK == A.program_link_to_runtime(0x041DC99E) == 0x8405C99E
    assert B.RING_VA == 0x847D3000
    assert B.RING_VA + B.RING_BYTES <= 0x847D4000
    print("address model/ring page OK: 0x842DAF82, 0x847D3000")

    prog = open(PROGRAM, "rb").read()
    got = struct.unpack_from("<I", prog, 0x0445AF82 - PROGRAM_BASE)[0]
    assert got == B.EVENT_ORIG_WORD, (hex(got), hex(B.EVENT_ORIG_WORD))
    print("original event call-site word OK: fc51f7ff")

    word = struct.pack("<I", int(rep["event_new_bl"], 16))
    ins = list(MD.disasm(word, B.EVENT_HOOK, count=1))[0]
    assert ins.mnemonic == "bl" and \
        int(ins.op_str.lstrip("#"), 16) == B.EVENT_VA
    print("patched event BL target OK: -> event stub")

    ev = blob[B.EVENT_OFF:B.EVENT_OFF + rep["event_len"]]
    et = text(ev, B.EVENT_VA)
    for want in ("push {r0, r1, r2, r3, r4, lr}",
                 "movw r3, #0x3000", "movt r3, #0x847d",
                 "ldr r12, [r3]", "movw r0, #0x4341", "movt r0, #0x3454",
                 "cmp r12, r0", "ldr r0, [r3, #4]", "cmp r0, #0x10",
                 "add r12, r3, #0x10", "add r12, r12, r0, lsl #3",
                 "ldr r1, [sp]", "str r1, [r12]",
                 "ldr r1, [sp, #4]", "str r1, [r12, #4]",
                 "adds r0, #1", "str r0, [r3, #4]",
                 "ldr r1, [r3, #8]", "str r1, [r3, #8]",
                 "movw r3, #0xe00", "movt r3, #0x847c",
                 "movs r0, #0", "str r0, [r3]",
                 "pop {r0, r1, r2, r3, r4, lr}", "bx lr"):
        assert want in et, (want, et)
    # NOVA order: the original dispatcher BL must come before the ring stores.
    bl_addr = [a for a, t in bls(ev, B.EVENT_VA)
               if not (B.EVENT_VA <= t < B.EVENT_VA + len(ev))]
    assert bl_addr == [B.EVENT_VA + 2], [hex(x) for x in bl_addr]
    assert et.index("bl #0x842da828") < et.index("movw r3, #0x3000")
    print("event stub OK: original first, then ring append/guard=0")

    inst = blob[B.INST_OFF:B.INST_OFF + rep["installer_len"]]
    it = text(inst, B.INST_VA)
    for want in ("push {r4, r5, r6, r7, r8, sb, sl, fp, lr}",
                 "movw r4, #0x3000", "movt r4, #0x847d",
                 "movw r1, #0x4341", "movt r1, #0x3454",
                 "movw r5, #0xa140", "movt r5, #0x639",
                 "movw r0, #0x24", "movw r1, #0x90",
                 "movw r4, #0xc506", "movt r4, #0x8405",
                 "movw r1, #0xf364", "movt r1, #0xf4fb",
                 "movw r1, #0xf7ff", "movt r1, #0xfb37",
                 "movw r4, #0xc99e", "movt r4, #0x8405",
                 "movw r1, #0xf364", "movt r1, #0xb2cf",
                 "movw r1, #0xf7ff", "movt r1, #0xb8eb",
                 "movw r4, #0x34", "movt r4, #0x847f",
                 "movw r1, #0xf7d0", "movt r1, #0xffa4",
                 "movw r1, #0xf7d0", "movt r1, #0xff64",
                 "movw r1, #0x9905", "movt r1, #0x2214",
                 "movw r4, #0xaf82", "movt r4, #0x842d",
                 "movw r1, #0xf7ff", "movt r1, #0xfc51",
                 "movw r1, #0xf0f5", "movt r1, #0xf28d"):
        assert want in it, (want, it)
    ext = [t for _, t in bls(inst, B.INST_VA)
           if not (B.INST_VA <= t < B.INST_VA + len(inst))]
    assert ext == [B.LOG_VA, B.SYNC_VA], [hex(t) for t in ext]
    print("installer OK: stale hook restore, ring marker/flush, event patch")

    logfn = blob[B.LOG_OFF:B.LOG_OFF + rep["log_len"]]
    ext = [t for _, t in bls(logfn, B.LOG_VA)
           if not (B.LOG_VA <= t < B.LOG_VA + len(logfn))]
    assert ext == [B.FS_PARSE, B.FS_OPEN, B.FS_WRITE, B.FS_CLOSE, B.FS_FLUSH]
    print("log BLs OK: FS parse/open/write/close/flush")

    path = blob[B.PATH_OFF:B.PATH_OFF + len(B.PATH_ACT)]
    assert path == B.PATH_ACT, path
    print("path/layout OK: A:\\G95ACT.BIN, ring 0x90")
    print("EVENT-ONLY PROBE STATIC AUDIT PASS")


if __name__ == "__main__":
    main()
