#!/usr/bin/env python3
"""Static audit of the UI-action swallow build (rule 13: new file).

  * header / CRC / SHA
  * only installer / sync / key stub / event trampoline / CRC differ from
    the hardware-run 43a7ef68 d-pad image
  * trampoline: two external calls (dispatcher, ring writer), LR restored
    after both, ring recording, drop mask, ring fallback for r0 >= 0x60
  * installer: event hook install (S_EVINST), ring copy, state+ring log
  * ring is outside the plugin image and below the LUT stock buffer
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
import g95_menu_text_lut_swallow_build as B                        # noqa: E402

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
               (B.EV_TRAMP_OFF, B.EV_TRAMP_OFF + B.EV_TRAMP_MAX),
               (0x14, 0x18)]
    diff = [i for i in range(len(blob)) if blob[i] != frozen[i]]
    outside = [i for i in diff if not any(a <= i < b for a, b in allowed)]
    assert not outside, [hex(i) for i in outside[:8]]
    print(f"spans OK: {len(diff)} bytes differ, only the four registered "
          "spans + CRC")

    # ---- event trampoline ---------------------------------------------
    tramp = blob[B.EV_TRAMP_OFF:B.EV_TRAMP_OFF + B.EV_TRAMP_MAX]
    tt = text(tramp, B.EV_TRAMP_VA)
    calls = [i for i, x in enumerate(tt) if x.startswith("bl ")]
    assert len(calls) == 2, tt
    assert f"#{B.EV_DISPATCH:#x}" in tt[calls[0]]
    assert f"#{D.DROP_WRITER:#x}" in tt[calls[1]]
    pop = [i for i, x in enumerate(tt)
           if x.startswith("pop") and "r4, r5, r6, r7, r8" in x]
    assert len(pop) == 1 and pop[0] > max(calls), ("LR must be restored "
                                                   "after both calls", tt)
    assert tt[pop[0] + 1] == "bx lr"
    assert any(x.startswith("cmp r0, #0x60") for x in tt), tt
    assert any(x.startswith("tst") and "r6, #0x2f" in x for x in tt), tt
    assert any(x.startswith("ldr") and "[r4, #0x88]" in x for x in tt), tt
    assert any(x.startswith("str") and "[sb, #8]" in x for x in tt),         "ks word0 record"
    assert any(x.startswith("str") and "[sb, #0xc]" in x for x in tt),         "ks word3 record"
    assert any(x.startswith("ldr") and "[sl, #0xc]" in x for x in tt),         "ks word3 read"
    lo, hi = D.T.KEY_STATE & 0xFFFF, D.T.KEY_STATE >> 16
    assert f"movw sl, #{lo:#x}" in tt and f"movt sl, #{hi:#x}" in tt, tt
    assert not any(x.startswith("str") and "[sl" in x for x in tt)
    assert len(B.build_event_tramp()) <= B.EV_TRAMP_MAX
    print(f"event trampoline OK: {len(B.build_event_tramp())} B; record + "
          "drop + ring fallback, LR after both calls, ks read-only")

    # ---- installer -----------------------------------------------------
    inst = blob[L.INST_OFF:L.INST_OFF + L.INST_MAX]
    it = text(inst, L.INST_VA)
    new_ev_bl = struct.unpack(
        "<I", L.S.assemble([f"bl #{B.EV_TRAMP_VA:#x}"], B.EV_HOOK, "x"))[0]
    assert f"movw sb, #{new_ev_bl & 0xFFFF:#x}" in it
    assert f"movt sb, #{new_ev_bl >> 16:#x}" in it
    assert f"movw r4, #{B.EV_HOOK & 0xFFFF:#x}" in it
    assert f"movt r4, #{B.EV_HOOK >> 16:#x}" in it
    assert any(x.startswith("str") and "[r5, #0x%x]" % B.S_EVINST in x
               for x in it), "S_EVINST store"
    assert f"movw r6, #{B.RING_VA & 0xFFFF:#x}" in it
    assert f"movt r6, #{B.RING_VA >> 16:#x}" in it
    total = L.STATE_BYTES + B.RING_BYTES
    assert f"movw r1, #{total:#x}" in " ".join(it), hex(total)
    sync = text(blob[L.SYNC_OFF:L.SYNC_OFF + L.SYNC_MAX], L.SYNC_VA)
    page = B.EV_HOOK & ~0x3F
    assert f"movw r0, #{page & 0xFFFF:#x}" in sync
    assert f"movt r0, #{page >> 16:#x}" in sync
    print("installer OK: event hook install + S_EVINST + ring copy + sync")

    # ---- ring placement ------------------------------------------------
    assert B.RING_VA >= L.PLUGIN_LOAD + L.PLUGIN_SIZE, "ring inside image"
    assert B.RING_VA + B.RING_BYTES <= L.STOCK_BUF, "ring hits stock buffer"
    assert B.RING_MAGIC == 0x35544341
    print(f"ring OK: {hex(B.RING_VA)}..{hex(B.RING_VA + B.RING_BYTES)}, "
          "outside the image, below the stock buffer")

    for off in (B.S_EVSITE, B.S_EVINST):
        assert off + 4 <= L.STATE_BYTES
    assert L.STATE_VA + L.STATE_BYTES <= L.GUARD_VA
    print("state OK: S_EVSITE/S_EVINST inside the state, below the guard")
    print("MENU TEXT LUT SWALLOW STATIC AUDIT PASS")


if __name__ == "__main__":
    main()
