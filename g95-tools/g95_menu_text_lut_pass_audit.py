#!/usr/bin/env python3
"""Audit of the pass-through probe (rule 13).

One-variable assertion: the image is byte-identical to the withdrawn
2f093629 image except the trampoline slot (0xF00..0xF40) and the header
CRC.  The installer, sync, key stub, LUT layer and tables must not differ.
The trampoline must contain no memory access and exactly the forwarded
call.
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
import g95_menu_text_lut_pass_build as B                           # noqa: E402

DROP_SNAP = os.path.join(
    BASE, "archive/snapshots/2026-12-14_2f093629_menu_lut_drop")
DROP_SHA = "2f0936292c165021ce2af7bad8e07062c32d8ec27e2e51c5dc97714b4c221b54"
MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
L = B.L
D = B.D


def main():
    blob = open(L.OUT, "rb").read()
    magic, ver, hsize, fsize, entry, load, crc, api, flags = \
        struct.unpack_from("<4sHHIIIIII", blob, 0)
    assert magic == b"G95P" and ver == 1 and hsize == 0x20
    assert fsize == len(blob) and entry == 0x20 and load == L.PLUGIN_LOAD
    zeroed = bytearray(blob)
    struct.pack_into("<I", zeroed, 0x14, 0)
    assert (zlib.crc32(bytes(zeroed)) & 0xFFFFFFFF) == crc
    sha = hashlib.sha256(blob).hexdigest()
    rep = json.load(open(L.REPORT, encoding="utf-8"))
    assert rep["sha256"] == sha and rep["size"] == len(blob)
    print(f"G95P header OK: size={fsize:#x} sha={sha}")

    old = open(os.path.join(DROP_SNAP, "G95LDR.BIN"), "rb").read()
    assert hashlib.sha256(old).hexdigest() == DROP_SHA
    assert len(blob) == len(old)
    diff = [i for i in range(len(blob)) if blob[i] != old[i]]
    outside = [i for i in diff
               if not (D.DROP_TRAMP_OFF <= i < D.DROP_TRAMP_OFF +
                       D.DROP_TRAMP_MAX) and not (0x14 <= i < 0x18)]
    assert not outside, [hex(i) for i in outside[:8]]
    assert diff, "trampoline must differ"
    print(f"one variable OK: {len(diff)} bytes differ, only the trampoline "
          f"slot + header CRC")

    tramp = blob[D.DROP_TRAMP_OFF:D.DROP_TRAMP_OFF + D.DROP_TRAMP_MAX]
    tt = [(i.mnemonic + " " + i.op_str) for i in MD.disasm(
        tramp, D.DROP_TRAMP_VA)]
    assert tt[0] == "push {r4, lr}", tt
    assert tt[1] in ("pop {r4, lr}", "pop.w {r4, lr}"), tt
    calls = [x for x in tt if x.startswith("bl ")]
    assert len(calls) == 1 and f"#{D.DROP_WRITER:#x}" in calls[0], calls
    assert tt[3] == "bx lr", tt
    for bad in ("ldr", "str", "ldrb", "strb", "ldrh", "strh", "movw", "movt"):
        assert not any(x.startswith(bad) for x in tt), (bad, tt)
    assert struct.pack("<I", B.D.T.KEY_STATE) not in tramp
    print("trampoline OK: no memory access, exactly one forwarded call, "
          "returns via bx lr")

    inst = blob[L.INST_OFF:L.INST_OFF + L.INST_MAX]
    old_inst = old[L.INST_OFF:L.INST_OFF + L.INST_MAX]
    assert inst == old_inst, "installer must be identical to 2f093629"
    print("installer identical to 2f093629 (same site patch, same state)")

    print("MENU TEXT LUT PASS-THROUGH AUDIT PASS")


if __name__ == "__main__":
    main()
