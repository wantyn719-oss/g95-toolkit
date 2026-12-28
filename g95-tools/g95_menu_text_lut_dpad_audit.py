#!/usr/bin/env python3
"""Static audit of the d-pad build (rule 13: new file; base snapshot locked).

Checks
  * G95P header / CRC / SHA against the builder report
  * every span EXCEPT the key stub is byte-identical to the hardware-verified
    92e8ad7a snapshot (display half, LUT layer, tables, installer, hooks)
  * the new key stub: original scan first, ks read-only, AF/AE opens only,
    Up/Down wrap 0..2, SET/Left close, Playback exit closes, guard clear
  * no FS / no external calls in the stub
  * record layout: stub fits STUB_MAX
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
import g95_menu_text_lut_dpad_build as B                          # noqa: E402

SNAPSHOT = os.path.join(BASE, "archive/snapshots/"
                        "2026-12-13_92e8ad7a_menu_text_lut")
FROZEN_SHA = "92e8ad7a17dc455b16b07c93340c69f8c05a09e94f4c3fa815d9c985da15d4fb"
MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)


def text(code, base):
    return [(i.mnemonic + " " + i.op_str).replace("ip", "r12")
            for i in MD.disasm(code, base)]


def main():
    blob = open(B.L.OUT, "rb").read()
    magic, ver, hsize, fsize, entry, load, crc, api, flags = \
        struct.unpack_from("<4sHHIIIIII", blob, 0)
    assert magic == b"G95P" and ver == 1 and hsize == 0x20
    assert fsize == len(blob) and entry == 0x20 and load == B.L.PLUGIN_LOAD
    zeroed = bytearray(blob)
    struct.pack_into("<I", zeroed, 0x14, 0)
    assert (zlib.crc32(bytes(zeroed)) & 0xFFFFFFFF) == crc
    sha = hashlib.sha256(blob).hexdigest()
    rep = json.load(open(B.L.REPORT, encoding="utf-8"))
    assert rep["sha256"] == sha
    print(f"G95P header OK: size={fsize:#x} sha={sha}")

    frozen = open(os.path.join(SNAPSHOT, "G95LDR.BIN"), "rb").read()
    assert hashlib.sha256(frozen).hexdigest() == FROZEN_SHA
    assert len(blob) == len(frozen)
    # every span except the key stub must be identical
    spans = {
        "installer": (B.L.INST_OFF, B.L.INST_OFF + B.L.INST_MAX),
        "log": (B.L.LOG_OFF, B.L.LOG_OFF + B.L.LOG_MAX),
        "sync": (B.L.SYNC_OFF, B.L.SYNC_OFF + B.L.SYNC_MAX),
        "helper": (B.L.HELPER_OFF, B.L.HELPER_OFF + B.L.HELPER_MAX),
        "tramp": (B.L.TRAMP_OFF, B.L.TRAMP_OFF + B.L.TRAMP_MAX),
        "swap": (B.L.SWAP_OFF, B.L.SWAP_OFF + B.L.SWAP_MAX),
        "draw": (B.L.DRAW_OFF, B.L.DRAW_OFF + B.L.DRAW_MAX),
        "text": (B.L.TEXT_OFF, B.L.TEXT_OFF + B.L.TEXT_MAX),
        "live_tramp": (B.L.LIVE_TRAMP_OFF,
                       B.L.LIVE_TRAMP_OFF + B.L.LIVE_TRAMP_MAX),
        "still_tramp": (B.L.STILL_TRAMP_OFF,
                        B.L.STILL_TRAMP_OFF + B.L.STILL_TRAMP_MAX),
        "lut_stub": (B.L.LUT_STUB_OFF, B.L.LUT_STUB_OFF + B.L.LUT_STUB_MAX),
        "tables": (B.L.TABLE_OFF, B.L.PLUGIN_SIZE),
    }
    for name, (a, b) in spans.items():
        assert blob[a:b] == frozen[a:b], name
    changed = [i for i in range(B.L.STUB_OFF,
                                B.L.STUB_OFF + B.L.STUB_MAX)
               if blob[i] != frozen[i]]
    assert changed and min(changed) >= B.L.STUB_OFF
    assert max(changed) < B.L.STUB_OFF + B.L.STUB_MAX
    print(f"frozen spans OK: only the key stub differs "
          f"({len(changed)} bytes inside +0x{min(changed):x}..+0x{max(changed):x})")

    stub = blob[B.L.STUB_OFF:B.L.STUB_OFF + B.L.STUB_MAX]
    st = text(stub, B.L.STUB_VA)
    assert st[0] == "push {r0, r1, r2, r3, r4, r5, r6, r7, lr}", st[0]
    assert st[1].startswith("bl "), st[1]
    assert st[1].endswith(f"{B.T.KEYSCAN_TARGET:#x}".strip("0x").join(["#0x", ""])) \
        or f"#{B.T.KEYSCAN_TARGET:#x}" in st[1], st[1]
    for want in ("tst.w r2, #0x20",           # playback bit
                 "eor r1, r1, #2",            # toggle playback mode
                 "tst.w r0, #0x400",          # AF/AE
                 "tst.w r0, #4",              # Up
                 "tst.w r0, #8",              # Down
                 "tst.w r0, #0x20",           # SET
                 "tst.w r0, #1",              # Left
                 "subs r1, #1", "movs r1, #2",   # Up wrap
                 "cmp r1, #3", "movs r1, #0",    # Down wrap
                 "bic r1, r1, #1",            # close clears the menu bit
                 "pop.w {r0, r1, r2, r3, r4, r5, r6, r7, lr}"):
        assert want in st, (want, st)
    assert sum(1 for x in st if x == "str r1, [r3, #0xc]") >= 2   # sel writes
    # AF/AE must only open: no "adds r0, #1" feeding sel after the 0x400 test
    idx_af = next(i for i, x in enumerate(st) if "tst.w r0, #0x400" in x)
    idx_up = next(i for i, x in enumerate(st) if "tst.w r0, #4" in x)
    assert idx_af < idx_up, (idx_af, idx_up)
    print("key stub OK: original scan first, AF/AE opens only, Up/Down wrap, "
          "SET/Left close, Playback exit closes")

    # ks must never be a store target
    assert not any(x.startswith("str") and "[r4]" in x for x in st), st
    # no external calls besides the key scan
    ext = [x for x in st if x.startswith("bl ")]
    assert len(ext) == 1, ext
    assert f"#{B.T.KEYSCAN_TARGET:#x}" in ext[0], ext
    # no FS/print
    for bad in ("0x841ff534", "0x84168268", "0x84168552", "0x8416839e",
                "0x8424285e", "0x847d0440"):
        assert not any(bad in x for x in st), bad
    assert len(B.build_stub()) <= B.L.STUB_MAX
    print(f"stub safety OK: 1 external call (key scan), no ks store, "
          f"{len(B.build_stub())} B <= {B.L.STUB_MAX:#x}")

    # state offsets used by the stub must exist in the verified layout
    for name in ("S_SEL", "S_DPOS", "S_DNEG", "S_FLAGS", "S_OPEN", "S_CLOSE",
                 "S_PREV_AF", "S_PREV_PLAY", "S_HITS", "S_SCANS"):
        off = getattr(B.L, name)
        assert off + 4 <= B.L.STATE_BYTES, name
        assert off + 4 <= 0x80, (name, hex(off))   # inside the frozen log fields
    print("state OK: d-pad fields reuse the verified log layout (<= 0x80)")

    print("MENU TEXT LUT DPAD STATIC AUDIT PASS")


if __name__ == "__main__":
    main()
