#!/usr/bin/env python3
"""Audit of the MENU-key build (rule 13).

  * only installer / sync / key stub / CRC differ from 43a7ef68;
    the old 0xF00 trampoline slot stays zero (no event hook is installed)
  * stub: MENU 0x10 toggles, Up/Down move, no SET/Left close, ks read-only
  * installer restores the dead dispatcher hook and the old ring filter,
    installs nothing at either site, logs 0x98 bytes of state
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
import g95_menu_text_lut_menukey2_build as B                        # noqa: E402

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
               (0x14, 0x18)]
    diff = [i for i in range(len(blob)) if blob[i] != frozen[i]]
    outside = [i for i in diff if not any(a <= i < b for a, b in allowed)]
    assert not outside, [hex(i) for i in outside[:8]]
    assert blob[0xF00:0xFC0] == frozen[0xF00:0xFC0] == b"\0" * 0xC0, \
        "no event trampoline is installed"
    print(f"spans OK: {len(diff)} bytes differ; 0xF00 slot stays zero")

    # ---- key stub ------------------------------------------------------
    stub = blob[L.STUB_OFF:L.STUB_OFF + L.STUB_MAX]
    st = text(stub, L.STUB_VA)
    assert st[0] == "push {r0, r1, r2, r3, r4, r5, r6, r7, lr}", st[0]
    calls = [x for x in st if x.startswith("bl ")]
    assert len(calls) == 1 and f"#{D.T.KEYSCAN_TARGET:#x}" in calls[0], calls
    assert not any(x.startswith("str") and "[r4]" in x for x in st)
    for want in ("tst.w r0, #0x10", "eor r1, r1, #1",         # MENU toggle
                 "tst.w r0, #4", "tst.w r0, #8",              # up/down
                 "subs r1, #1", "cmp r1, #3",
                 "eor r1, r1, #2", "bic r1, r1, #1"):         # playback
        assert want in st, (want, st)
    # Right is the close key; SET and Left must not act
    assert any(x.startswith("tst") and "r0, #2" in x for x in st),         "Right close branch missing"
    assert not any(x.startswith("tst") and ("r0, #0x20" in x or "r0, #1" in x)
                   for x in st), "SET/Left must not act"
    assert len(B.build_stub()) <= L.STUB_MAX
    print(f"stub OK: {len(B.build_stub())} B; MENU toggle + up/down, Right "
          "closes, ks read-only")

    # ---- installer -----------------------------------------------------
    inst = blob[L.INST_OFF:L.INST_OFF + L.INST_MAX]
    it = text(inst, L.INST_VA)
    for need in (B.M.OLD_SWALLOW_BL, B.M.OLD_DROP_BL):
        assert f"movw r1, #{need & 0xFFFF:#x}" in it
        assert f"movt r1, #{need >> 16:#x}" in it
    assert f"movw r4, #{L.EVENT_HOOK & 0xFFFF:#x}" in it
    assert f"movw r4, #{D.DROP_SITE & 0xFFFF:#x}" in it
    # no new BL is written at the event site: no movw/movt of a 0x847D value
    assert not any(x.startswith(("movw r9", "movt sb")) for x in it), \
        "no event trampoline install"
    total = L.STATE_BYTES
    assert f"movw r1, #{total:#x}" in " ".join(it)
    print("installer OK: restores both dead hooks, installs no event hook")

    sync = text(blob[L.SYNC_OFF:L.SYNC_OFF + L.SYNC_MAX], L.SYNC_VA)
    for page in (L.EVENT_HOOK & ~0x3F, D.DROP_SITE & ~0x3F):
        assert f"movw r0, #{page & 0xFFFF:#x}" in sync
        assert f"movt r0, #{page >> 16:#x}" in sync
    print("sync OK: both restored pages are cleaned")

    assert L.STATE_VA + L.STATE_BYTES <= L.GUARD_VA
    print("MENU KEY RIGHT-CLOSE STATIC AUDIT PASS")


if __name__ == "__main__":
    main()
