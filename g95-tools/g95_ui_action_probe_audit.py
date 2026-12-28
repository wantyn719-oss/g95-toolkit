#!/usr/bin/env python3
"""Static audit of the G95 UI-action/physical-state probe (before SD write).

Checks:
  - G95P header/CRC/flags, report SHA is fresh
  - every hook address is derived from g95_addr.py, never hand-written
  - the three original call-site words match 03_program.bin
  - the three patched BL words decode to the right stub entry
  - event stub: ring append, guard=0, original args restored, BL target
  - state stub: 0x54-byte copy, ring append, guard=0, BL target
  - installer: original/new word checks, ring flush, LOG/SYNC BL targets
  - log path A:\\G95ACT.BIN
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
import g95_ui_action_probe_build as B                              # noqa: E402

PROGRAM = os.path.join(BASE, "firmware/decoded/03_program.bin")
PROGRAM_BASE = 0x04000000
MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)


def dis(code: bytes, base: int):
    return [(i.address, i.bytes, i.mnemonic, i.op_str)
            for i in MD.disasm(code, base)]


def text(code: bytes, base: int):
    return [(i.mnemonic + " " + i.op_str).replace("ip", "r12").replace(".w", "")
            for i in MD.disasm(code, base)]


def bls(code: bytes, base: int):
    return [(a, int(o.lstrip("#"), 16))
            for a, _, m, o in dis(code, base) if m == "bl"]


def words(code: bytes, base: int):
    return [(a, m, o) for a, _, m, o in dis(code, base)]


def main() -> None:
    blob = open(B.OUT, "rb").read()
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
    assert (zlib.crc32(bytes(zeroed)) & 0xFFFFFFFF) == crc
    sha = hashlib.sha256(blob).hexdigest()
    print(f"G95P header OK: size={fsize:#x} crc={crc:#010x} sha={sha}")

    rep = json.load(open(B.REPORT, encoding="utf-8"))
    assert rep["sha256"] == sha, "report is stale"

    # Address model: every hook must come from g95_addr.py.
    assert B.EVENT_HOOK == A.program_link_to_runtime(0x0445AF82) == 0x842DAF82
    assert B.EVENT_TARGET == A.program_link_to_runtime(0x0445A828) == 0x842DA828
    assert B.STATE_HOOK1 == A.program_link_to_runtime(0x04270CB2) == 0x840F0CB2
    assert B.STATE_HOOK2 == A.program_link_to_runtime(0x04271204) == 0x840F1204
    assert B.STATE_TARGET == A.program_link_to_runtime(0x0426FA7A) == 0x840EFA7A
    print("address model OK: 0x842DAF82 / 0x840F0CB2 / 0x840F1204")
    assert B.RING_VA == 0x847D3000, hex(B.RING_VA)
    assert B.RING_VA + B.RING_WRITE_BYTES <= 0x847D4000,         (hex(B.RING_VA), hex(B.RING_WRITE_BYTES))
    print(f"ring page OK: {B.RING_VA:#x}..{B.RING_VA + B.RING_WRITE_BYTES:#x} "
          f"inside selector LOG_BUF page")

    # Original call-site words must match the program image.
    prog = open(PROGRAM, "rb").read()
    for link, want, name in ((0x0445AF82, B.EVENT_ORIG_WORD, "event"),
                             (0x04270CB2, B.STATE_ORIG1_WORD, "state1"),
                             (0x04271204, B.STATE_ORIG2_WORD, "state2")):
        got = struct.unpack_from("<I", prog, link - PROGRAM_BASE)[0]
        assert got == want, (name, hex(got), hex(want))
    print("original call-site words OK: fc51f7ff / fee2f7fe / fc39f7fe")

    # Patched BL words must decode to the stub entries.
    for hook, key, target, name in (
            (B.EVENT_HOOK, "event_new_bl", B.EVENT_VA, "event"),
            (B.STATE_HOOK1, "state_new_bl1", B.STATE_VA, "state1"),
            (B.STATE_HOOK2, "state_new_bl2", B.STATE_VA, "state2")):
        word = struct.pack("<I", int(rep[key], 16))
        ins = list(MD.disasm(word, hook, count=1))
        assert len(ins) == 1 and ins[0].mnemonic == "bl", (name, ins)
        assert int(ins[0].op_str.lstrip("#"), 16) == target, \
            (name, ins[0].op_str, hex(target))
    print("patched BL targets OK: event/state1/state2 -> stub entries")

    # Event stub shape.
    ev = blob[B.EVENT_OFF:B.EVENT_OFF + rep["event_len"]]
    et = text(ev, B.EVENT_VA)
    for want in ("push {r0, r1, r2, r3, r4, lr}",
                 "movw r3, #0x3000", "movt r3, #0x847d",
                 "ldr r12, [r3]", "movw r0, #0x4341",
                 "movt r0, #0x3154", "cmp r12, r0",
                 "ldr r0, [r3, #4]", "cmp r0, #0x40",
                 "add r12, r3, #0x10", "add r12, r12, r0, lsl #3",
                 "ldr r1, [sp]", "str r1, [r12]",
                 "ldr r1, [sp, #4]", "str r1, [r12, #4]",
                 "adds r0, #1", "str r0, [r3, #4]",
                 "ldr r1, [r3, #0xc]", "str r1, [r3, #0xc]",
                 "movw r3, #0xe00", "movt r3, #0x847c",
                 "movs r0, #0", "str r0, [r3]",
                 "pop {r0, r1, r2, r3, r4, lr}",
                 "bx lr"):
        assert want in et, (want, et)
    assert [t for a, t in bls(ev, B.EVENT_VA)
            if not (B.EVENT_VA <= t < B.EVENT_VA + len(ev))] == [B.EVENT_TARGET]
    print("event stub OK: ring append, guard=0, original args restored")

    # State stub shape.
    st = blob[B.STATE_OFF:B.STATE_OFF + rep["state_len"]]
    stt = text(st, B.STATE_VA)
    for want in ("push {r0, r1, r2, r3, r4, lr}",
                 "movw r3, #0x3000", "movt r3, #0x847d",
                 "ldr r12, [r3]", "movw r0, #0x4341",
                 "movt r0, #0x3154",
                 "ldr r0, [r3, #8]", "cmp r0, #0x10",
                 "movw r4, #0x58", "mul r12, r0, r4",
                 "movw r4, #0x210", "add r4, r3", "add r12, r4",
                 "str r0, [r12]", "ldr r0, [sp]",
                 "add r12, r12, #4", "movs r4, #0x15",
                 "ldr r1, [r0], #4", "str r1, [r12], #4",
                 "subs r4, #1",
                 "ldr r0, [r3, #8]", "str r0, [r3, #8]",
                 "ldr r1, [r3, #0xc]", "str r1, [r3, #0xc]",
                 "movw r3, #0xe00", "movt r3, #0x847c",
                 "pop {r0, r1, r2, r3, r4, lr}", "bx lr"):
        assert want in stt, (want, stt)
    assert any(x.startswith("bne ") for x in stt), stt
    assert [t for a, t in bls(st, B.STATE_VA)
            if not (B.STATE_VA <= t < B.STATE_VA + len(st))] == [B.STATE_TARGET]
    print("state stub OK: 0x54-byte copy, ring append, original args restored")

    # Installer shape.
    inst = blob[B.INST_OFF:B.INST_OFF + rep["installer_len"]]
    it = text(inst, B.INST_VA)
    for want in ("push {r4, r5, r6, r7, r8, sb, sl, fp, lr}",
                 "movw r4, #0x3000", "movt r4, #0x847d",
                 "movw r1, #0x4341", "movt r1, #0x3154",
                 "movw r5, #0xa140", "movt r5, #0x639",
                 "movw r0, #0x1e4", "movw r1, #0x790",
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
                 "movw r1, #0xf0f5", "movt r1, #0xf28d",
                 "movw r4, #0xaf82", "movt r4, #0x842d",
                 "movw r4, #0xcb2", "movt r4, #0x840f",
                 "movw r4, #0x1204", "movt r4, #0x840f"):
        assert want in it, (want, it)
    assert [t for a, t in bls(inst, B.INST_VA)
            if not (B.INST_VA <= t < B.INST_VA + len(inst))] == \
        [B.LOG_VA, B.SYNC_VA]
    print("installer OK: ring flush, three original/new word checks, LOG/SYNC")

    # Log function FS targets.
    logfn = blob[B.LOG_OFF:B.LOG_OFF + rep["log_len"]]
    assert [t for a, t in bls(logfn, B.LOG_VA)
            if not (B.LOG_VA <= t < B.LOG_VA + len(logfn))] == \
        [B.FS_PARSE, B.FS_OPEN, B.FS_WRITE, B.FS_CLOSE, B.FS_FLUSH]
    print("log BLs OK: FS parse/open/write/close/flush")

    path = blob[B.PATH_OFF:B.PATH_OFF + len(B.PATH_ACT)]
    assert path == B.PATH_ACT, path
    assert B.RING_EXPECTED == B.RING_WRITE_BYTES == \
        0x10 + B.EVENT_MAX_COUNT * 8 + B.STATE_MAX_COUNT * B.STATE_REC
    print("path/layout OK: A:\\G95ACT.BIN, ring 0x790")

    print("UI ACTION PROBE STATIC AUDIT PASS")


if __name__ == "__main__":
    main()
