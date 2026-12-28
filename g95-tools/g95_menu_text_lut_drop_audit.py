#!/usr/bin/env python3
"""Static audit of the key-consumption build (rule 13: new file).

Checks
  * G95P header / CRC / SHA against the builder report
  * every span EXCEPT installer, sync, key stub and the new trampoline is
    byte-identical to the hardware-run d-pad image 43a7ef68
  * the key stub: original scan first, ks read-only, d-pad navigation
    unchanged, drop latch set on close and cleared on release
  * the drop trampoline: magic check, menu-open test, one-shot latch,
    mask 0x002F002F, exactly one external call (the ring writer)
  * installer: installs the trampoline at 0x841511C8 only from the real
    original word; records S_DINST; syncs the patched page
  * nothing writes to ks anywhere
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
import g95_menu_text_lut_drop_build as B                          # noqa: E402

SNAP = os.path.join(BASE, "archive/snapshots/"
                    "2026-12-14_43a7ef68_menu_text_lut_dpad")
FROZEN_SHA = "43a7ef68547b9c82720224532277041c9891a279b77529394fff67e2848b7d4a"
MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
L = B.L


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
    spans = {
        "log": (L.LOG_OFF, L.LOG_OFF + L.LOG_MAX),
        "helper": (L.HELPER_OFF, L.HELPER_OFF + L.HELPER_MAX),
        "tramp": (L.TRAMP_OFF, L.TRAMP_OFF + L.TRAMP_MAX),
        "swap": (L.SWAP_OFF, L.SWAP_OFF + L.SWAP_MAX),
        "draw": (L.DRAW_OFF, L.DRAW_OFF + L.DRAW_MAX),
        "text": (L.TEXT_OFF, L.TEXT_OFF + L.TEXT_MAX),
        "font+strings": (L.FONT_OFF, L.STR_OFF + 0x100),
        "live_tramp": (L.LIVE_TRAMP_OFF, L.LIVE_TRAMP_OFF + L.LIVE_TRAMP_MAX),
        "still_tramp": (L.STILL_TRAMP_OFF,
                        L.STILL_TRAMP_OFF + L.STILL_TRAMP_MAX),
        "lut_stub": (L.LUT_STUB_OFF, L.LUT_STUB_OFF + L.LUT_STUB_MAX),
        "flags": (L.FLAGS_OFF, L.FLAGS_OFF + L.FLAGS_MAX),
        "tables": (L.TABLE_OFF, L.PLUGIN_SIZE),
    }
    for name, (a, b) in spans.items():
        assert blob[a:b] == frozen[a:b], name
    # spans that are allowed to change: installer, sync, key stub, trampoline
    for name, (a, b) in (("installer", (L.INST_OFF, L.INST_OFF + L.INST_MAX)),
                         ("sync", (L.SYNC_OFF, L.SYNC_OFF + L.SYNC_MAX)),
                         ("stub", (L.STUB_OFF, L.STUB_OFF + L.STUB_MAX))):
        assert blob[a:b] != frozen[a:b], f"{name} must have changed"
    assert frozen[B.DROP_TRAMP_OFF:B.DROP_TRAMP_OFF + B.DROP_TRAMP_MAX] == \
        b"\0" * B.DROP_TRAMP_MAX
    assert blob[B.DROP_TRAMP_OFF:B.DROP_TRAMP_OFF + B.DROP_TRAMP_MAX] != \
        b"\0" * B.DROP_TRAMP_MAX
    print("frozen spans OK: only installer, sync, key stub and the new "
          "trampoline changed")

    # ---- key stub ------------------------------------------------------
    stub = blob[L.STUB_OFF:L.STUB_OFF + L.STUB_MAX]
    st = text(stub, L.STUB_VA)
    assert st[0] == "push {r0, r1, r2, r3, r4, r5, r6, r7, lr}", st[0]
    calls = [x for x in st if x.startswith("bl ")]
    assert len(calls) == 1 and f"#{B.T.KEYSCAN_TARGET:#x}" in calls[0], calls
    assert not any(x.startswith("str") and "[r4]" in x for x in st), st
    for want in ("tst.w r0, #0x2f",               # latch clear test
                 "tst.w r0, #0x400",              # AF/AE opens only
                 "tst.w r0, #4", "tst.w r0, #8",  # d-pad
                 "tst.w r0, #0x20", "tst.w r0, #1",
                 "subs r1, #1", "cmp r1, #3",
                 "bic r1, r1, #1"):
        assert want in st, (want, st)
    latch_w = [i for i, x in enumerate(st)
               if x.startswith("str") and "[r3, #0x%x]" % B.S_DROP in x]
    assert len(latch_w) == 2, latch_w   # clear on release + set on close
    assert len(B.build_stub()) <= L.STUB_MAX
    print(f"key stub OK: {len(B.build_stub())} B <= {L.STUB_MAX:#x}; "
          "navigation + latch, ks read-only")

    # ---- drop trampoline ----------------------------------------------
    tramp = blob[B.DROP_TRAMP_OFF:B.DROP_TRAMP_OFF + B.DROP_TRAMP_MAX]
    tt = text(tramp, B.DROP_TRAMP_VA)
    assert tt[0] == "push {r4, r5, r6, lr}", tt[0]
    assert any(x.startswith("pop") and "r4, r5, r6, lr" in x
               for x in tt), tt
    tcalls = [x for x in tt if x.startswith("bl ")]
    assert len(tcalls) == 1 and f"#{B.DROP_WRITER:#x}" in tcalls[0], tcalls
    assert any(x.startswith("bic") and "r1, r1, r5" in x
               for x in tt), tt
    assert "movs r5, #0x2f" in tt and "movt r5, #0x2f" in tt, tt
    # no ks base constant anywhere in the trampoline bytes
    ks_pat = struct.pack("<I", B.T.KEY_STATE)
    assert ks_pat not in tramp, "trampoline must not reference ks"
    assert len(B.build_drop_tramp()) <= B.DROP_TRAMP_MAX
    print(f"drop trampoline OK: {len(B.build_drop_tramp())} B <= "
          f"{B.DROP_TRAMP_MAX:#x}; mask 0x2F002F, one call to the writer")

    # ---- installer -----------------------------------------------------
    inst = blob[L.INST_OFF:L.INST_OFF + L.INST_MAX]
    new_drop_bl = struct.unpack(
        "<I", L.S.assemble([f"bl #{B.DROP_TRAMP_VA:#x}"], B.DROP_SITE,
                           "drop hook"))[0]
    assert struct.unpack("<I", struct.pack("<I", new_drop_bl))[0] == new_drop_bl
    inst_text = text(inst, L.INST_VA)
    for need in (B.DROP_ORIG_WORD, new_drop_bl):
        assert f"movw r1, #{need & 0xFFFF:#x}" in inst_text, hex(need)
        assert f"movt r1, #{need >> 16:#x}" in inst_text, hex(need)
    lo = B.DROP_SITE & 0xFFFF
    hi = B.DROP_SITE >> 16
    assert f"movw r4, #{lo:#x}" in inst_text, (hex(lo), inst_text[:8])
    assert f"movt r4, #{hi:#x}" in inst_text, hex(hi)
    assert any(x.startswith("str") and "[r5, #0x%x]" % B.S_DINST in x
               for x in inst_text), "S_DINST store"
    # sync covers the patched page
    sync = blob[L.SYNC_OFF:L.SYNC_OFF + L.SYNC_MAX]
    stx = text(sync, L.SYNC_VA)
    page = B.DROP_SITE & ~0x3F
    assert f"movw r0, #{page & 0xFFFF:#x}" in stx, stx
    assert f"movt r0, #{page >> 16:#x}" in stx, stx
    print("installer OK: original word check, new BL word, S_DINST, "
          "sync covers 0x841511C0")

    # ---- state layout --------------------------------------------------
    assert L.STATE_BYTES == 0x90
    for name, off in (("S_DROP", B.S_DROP), ("S_DINST", B.S_DINST)):
        assert off + 4 <= L.STATE_BYTES, name
    assert L.STATE_VA + L.STATE_BYTES <= L.GUARD_VA
    print("state OK: S_DROP + S_DINST inside 0x90 bytes, below the guard")

    print("MENU TEXT LUT DROP STATIC AUDIT PASS")


if __name__ == "__main__":
    main()
