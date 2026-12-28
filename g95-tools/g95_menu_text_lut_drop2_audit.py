#!/usr/bin/env python3
"""Static audit of the LR-corrected filter build (rule 13: new file).

  * G95P header / CRC / SHA against the builder report
  * only installer / sync / key stub / trampoline / header CRC differ from
    the hardware-run d-pad image 43a7ef68
  * trampoline: exactly one external call (the writer), and the LR restore
    (`pop`) comes AFTER that call -- the regression for the 2f093629 and
    9aaa0776 freezes, where `pop` came first and `bx lr` looped
  * key stub: navigation + latch, ks read-only
  * installer installs the trampoline only from the real original word and
    syncs the patched page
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
import g95_menu_text_lut_drop2_build as B                          # noqa: E402

SNAP = os.path.join(BASE, "archive/snapshots/"
                    "2026-12-14_43a7ef68_menu_text_lut_dpad")
FROZEN_SHA = "43a7ef68547b9c82720224532277041c9891a279b77529394fff67e2848b7d4a"
MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
L = B.L
D = B.D


def text(code, base):
    return [(i.mnemonic + " " + i.op_str).replace("ip", "r12")
            for i in MD.disasm(code, base)]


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
    assert rep["sha256"] == sha
    print(f"G95P header OK: size={fsize:#x} sha={sha}")

    frozen = open(os.path.join(SNAP, "G95LDR.BIN"), "rb").read()
    assert hashlib.sha256(frozen).hexdigest() == FROZEN_SHA
    assert len(blob) == len(frozen)
    allowed = [(L.INST_OFF, L.INST_OFF + L.INST_MAX),
               (L.SYNC_OFF, L.SYNC_OFF + L.SYNC_MAX),
               (L.STUB_OFF, L.STUB_OFF + L.STUB_MAX),
               (D.DROP_TRAMP_OFF, D.DROP_TRAMP_OFF + D.DROP_TRAMP_MAX),
               (0x14, 0x18)]
    diff = [i for i in range(len(blob)) if blob[i] != frozen[i]]
    outside = [i for i in diff if not any(a <= i < b for a, b in allowed)]
    assert not outside, [hex(i) for i in outside[:8]]
    print(f"spans OK: {len(diff)} bytes differ, only the four registered "
          "spans + header CRC")

    # ---- trampoline: the LR order is the regression ---------------------
    tramp = blob[D.DROP_TRAMP_OFF:D.DROP_TRAMP_OFF + D.DROP_TRAMP_MAX]
    tt = text(tramp, D.DROP_TRAMP_VA)
    assert tt[0] == "push {r4, r5, r6, lr}", tt[0]
    bl_idx = [i for i, x in enumerate(tt) if x.startswith("bl ")]
    assert len(bl_idx) == 1, bl_idx
    assert f"#{D.DROP_WRITER:#x}" in tt[bl_idx[0]], tt
    pop_idx = [i for i, x in enumerate(tt)
               if x.startswith("pop") and "r4, r5, r6, lr" in x]
    assert len(pop_idx) == 1, tt
    assert pop_idx[0] > bl_idx[0], ("LR must be restored after the call", tt)
    assert tt[pop_idx[0] + 1] == "bx lr", tt
    assert any(x.startswith("bic") and "r1, r1, r5" in x for x in tt), tt
    assert "movs r5, #0x2f" in tt and "movt r5, #0x2f" in tt, tt
    assert struct.pack("<I", D.T.KEY_STATE) not in tramp
    assert len(B.build_drop_tramp()) <= D.DROP_TRAMP_MAX
    print("trampoline OK: one writer call, LR restored AFTER it, mask 0x2F002F, "
          f"{len(B.build_drop_tramp())} B")

    # ---- key stub --------------------------------------------------------
    stub = blob[L.STUB_OFF:L.STUB_OFF + L.STUB_MAX]
    st = text(stub, L.STUB_VA)
    assert st[0] == "push {r0, r1, r2, r3, r4, r5, r6, r7, lr}", st[0]
    calls = [x for x in st if x.startswith("bl ")]
    assert len(calls) == 1 and f"#{D.T.KEYSCAN_TARGET:#x}" in calls[0], calls
    assert not any(x.startswith("str") and "[r4]" in x for x in st)
    for want in ("tst.w r0, #0x2f", "tst.w r0, #0x400", "tst.w r0, #4",
                 "tst.w r0, #8", "tst.w r0, #0x20", "tst.w r0, #1",
                 "subs r1, #1", "cmp r1, #3", "bic r1, r1, #1"):
        assert want in st, (want, st)
    latch = [x for x in st
             if x.startswith("str") and "[r3, #0x%x]" % D.S_DROP in x]
    assert len(latch) == 2, latch
    print("key stub OK: navigation + latch, ks read-only")

    # ---- installer -------------------------------------------------------
    inst = blob[L.INST_OFF:L.INST_OFF + L.INST_MAX]
    it = text(inst, L.INST_VA)
    new_drop_bl = struct.unpack(
        "<I", L.S.assemble([f"bl #{D.DROP_TRAMP_VA:#x}"], D.DROP_SITE,
                           "x"))[0]
    for need in (D.DROP_ORIG_WORD, new_drop_bl):
        assert f"movw r1, #{need & 0xFFFF:#x}" in it, hex(need)
        assert f"movt r1, #{need >> 16:#x}" in it, hex(need)
    assert f"movw r4, #{D.DROP_SITE & 0xFFFF:#x}" in it
    assert f"movt r4, #{D.DROP_SITE >> 16:#x}" in it
    assert any(x.startswith("str") and "[r5, #0x%x]" % D.S_DINST in x
               for x in it), "S_DINST store"
    sync = text(blob[L.SYNC_OFF:L.SYNC_OFF + L.SYNC_MAX], L.SYNC_VA)
    page = D.DROP_SITE & ~0x3F
    assert f"movw r0, #{page & 0xFFFF:#x}" in sync
    assert f"movt r0, #{page >> 16:#x}" in sync
    print("installer OK: site word check, new BL, S_DINST, sync page")

    assert L.STATE_VA + L.STATE_BYTES <= L.GUARD_VA
    print("MENU TEXT LUT DROP2 STATIC AUDIT PASS")


if __name__ == "__main__":
    main()
