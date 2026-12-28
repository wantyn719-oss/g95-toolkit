#!/usr/bin/env python3
"""Static audit of the menu-open probe v2 (three callers, low-RAM ring)."""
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
import g95_menu_open_probe2_build as B                             # noqa: E402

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

    assert B.MENU_SITE_A == A.program_link_to_runtime(0x043D3FF4) == 0x84253FF4
    assert B.MENU_SITE_B == A.program_link_to_runtime(0x0442C55A) == 0x842AC55A
    assert B.MENU_SITE_C == A.program_link_to_runtime(0x0445AD74) == 0x842DAD74
    assert B.MENU_TARGET == A.program_link_to_runtime(0x04444978) == 0x842C4978
    assert B.RING_VA == 0x0639A340
    assert B.RING_VA >= 0x0639A140 + 0x148
    assert B.RING_VA + B.RING_BYTES <= 0x0639ACA4
    print("address model/ring OK: A/B/C sites, low ring 0x0639A340")

    prog = open(PROGRAM, "rb").read()
    for link, want, name in ((0x043D3FF4, B.MENU_A_ORIG, "A"),
                             (0x0442C55A, B.MENU_B_ORIG, "B"),
                             (0x0445AD74, B.MENU_C_ORIG, "C")):
        got = struct.unpack_from("<I", prog, link - PBASE)[0]
        assert got == want, (name, hex(got), hex(want))
    print("original words OK: fcc0f070 / fa0df018 / be00f7e9")

    for hook, key, target, name, mn in (
            (B.MENU_SITE_A, "menu_new_a", B.STUB_A_VA, "A", "bl"),
            (B.MENU_SITE_B, "menu_new_b", B.STUB_B_VA, "B", "bl"),
            (B.MENU_SITE_C, "menu_new_c", B.STUB_C_VA, "C", "b.w")):
        ins = list(MD.disasm(struct.pack("<I", int(rep[key], 16)),
                             hook, count=1))[0]
        assert ins.mnemonic == mn, (name, ins.mnemonic, ins.op_str)
        assert int(ins.op_str.lstrip("#"), 16) == target, \
            (name, ins.op_str, hex(target))
    print("patched targets OK: A/B bl, C b.w -> stubs")

    for off, va, site, tail, name in (
            (B.STUB_A_OFF, B.STUB_A_VA, 0x101, False, "a"),
            (B.STUB_B_OFF, B.STUB_B_VA, 0x102, False, "b"),
            (B.STUB_C_OFF, B.STUB_C_VA, 0x103, True, "c")):
        st = blob[off:off + rep[f"stub_{name}_len"]]
        stt = text(st, va)
        for want in ("push {r0, r1, r2, r3, r4, lr}",
                     "movw r3, #0xa340", "movt r3, #0x639",
                     "ldr r12, [r3]", "movw r0, #0x4341",
                     "movt r0, #0x3454", "cmp r12, r0",
                     "ldr r0, [r3, #4]", "cmp r0, #0x10",
                     "add r12, r3, #0x10", "add r12, r12, r0, lsl #3",
                     f"movw r1, #0x{site:03x}", "movt r1, #0",
                     "ldr r1, [sp]", "str r1, [r12, #4]",
                     "adds r0, #1", "str r0, [r3, #4]",
                     "ldr r1, [r3, #8]", "str r1, [r3, #8]",
                     "movw r3, #0xe00", "movt r3, #0x847c",
                     "movs r0, #0", "str r0, [r3]",
                     "pop {r0, r1, r2, r3, r4, lr}"):
            assert want in stt, (name, want, stt)
        # record before the original
        idx = stt.index("movw r3, #0xa340")
        assert idx < len(stt)
        if tail:
            assert ins.mnemonic == "b.w" and \
                int(ins.op_str.lstrip("#"), 16) == B.STUB_C_VA
            assert st[-4:] == B.bw(va + len(st) - 4, B.MENU_TARGET)
        else:
            assert "bl #0x842c4978" in stt and "bx lr" in stt
    print("stubs OK: record before original; A/B return, C tail-branches")

    inst = blob[B.INST_OFF:B.INST_OFF + rep["installer_len"]]
    it = text(inst, B.INST_VA)
    for want in ("movw r4, #0x3ff4", "movt r4, #0x8425",
                 "movw r4, #0xc55a", "movt r4, #0x842a",
                 "movw r4, #0xad74", "movt r4, #0x842d",
                 "movw r4, #0xa340", "movt r4, #0x639",
                 "movw r1, #0x1f1", "movw r1, #0x1f2",
                 "movw r1, #0x1f3", "movw r1, #0x1f4",
                 "movw r2, #0x500", "movt r2, #0x847d"):
        assert want in it, (want, it)
    ext = [t for _, t in bls(inst, B.INST_VA)
           if not (B.INST_VA <= t < B.INST_VA + len(inst))]
    assert ext == [B.LOG_VA, B.SYNC_VA], [hex(t) for t in ext]
    print("installer OK: pre/post words + status, three patches, low-ring log")

    logfn = blob[B.LOG_OFF:B.LOG_OFF + rep["log_len"]]
    ext = [t for _, t in bls(logfn, B.LOG_VA)
           if not (B.LOG_VA <= t < B.LOG_VA + len(logfn))]
    assert ext == [B.FS_PARSE, B.FS_OPEN, B.FS_WRITE, B.FS_CLOSE, B.FS_FLUSH]
    assert blob[B.PATH_OFF:B.PATH_OFF + len(B.PATH_ACT)] == B.PATH_ACT
    print("log/path OK: path in r2, A:\\G95ACT.BIN")
    print("MENU-OPEN PROBE v2 STATIC AUDIT PASS")


if __name__ == "__main__":
    main()
