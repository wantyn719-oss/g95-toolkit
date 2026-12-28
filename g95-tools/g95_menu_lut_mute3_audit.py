#!/usr/bin/env python3
"""Static audit for archive/experiments/menu_lut_mute3/G95LDR.BIN (G2 gate)."""
from __future__ import annotations

import hashlib
import json
import os
import struct
import sys
import zlib

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import capstone                                                   # noqa: E402
import g95_menu_lut_mute3_build as B                              # noqa: E402
import g95_menu_text_lut_build as L                               # noqa: E402

PROG = os.path.join(BASE, "firmware/decoded/03_program.bin")
PB1 = os.path.join(BASE, "firmware/decoded/05_postboot1.bin")
VERIFIED_92E8 = os.path.join(
    BASE, "archive/snapshots/2026-12-13_92e8ad7a_menu_text_lut/G95LDR.BIN")


def decode_t4_branch(word: int, pc: int) -> tuple[str, int]:
    h1, h2 = word & 0xFFFF, (word >> 16) & 0xFFFF
    assert (h1 >> 11) == 0x1E
    op = (h2 >> 14) & 3
    assert op in (2, 3) and ((h2 >> 12) & 1) == 1
    s = (h1 >> 10) & 1
    i10 = h1 & 0x3FF
    j1 = (h2 >> 13) & 1
    j2 = (h2 >> 11) & 1
    i11 = h2 & 0x7FF
    i1 = (~(j1 ^ s)) & 1
    i2 = (~(j2 ^ s)) & 1
    disp = (s << 24) | (i1 << 23) | (i2 << 22) | (i10 << 12) | (i11 << 1)
    if s:
        disp |= 0xFE000000
    dst = (pc + 4 + disp) & 0xFFFFFFFF
    return ("BL" if op == 3 else "B.W"), dst


def main() -> None:
    img = open(L.OUT, "rb").read()
    rep = json.loads(open(L.REPORT, "r", encoding="utf-8").read())
    prog = open(PROG, "rb").read()
    pb1 = open(PB1, "rb").read()
    base92 = open(VERIFIED_92E8, "rb").read()

    # 1. Header & CRC
    magic, ver_hdr, total_size, entry_off, load_va, crc_hdr, f1, f2 = (
        struct.unpack_from("<4sIIIIIII", img, 0))
    assert magic == b"G95P" and len(img) == total_size == 87752
    assert entry_off == 0x20 and load_va == L.PLUGIN_LOAD
    assert (zlib.crc32(img[:0x14] + bytes(4) + img[0x18:]) & 0xFFFFFFFF) == crc_hdr
    assert hashlib.sha256(img).hexdigest() == rep["sha256"]

    # 2. Upstream hook site & new_bl -> MUTE3_STUB_VA (0x847D1000)
    orig_w = struct.unpack_from("<I", prog, B.MUTE2_LINK - 0x04000000)[0]
    assert orig_w == B.MUTE2_ORIG
    new_bl = int(rep["new_bl"], 16)
    kind, dst = decode_t4_branch(new_bl, B.MUTE2_SITE)
    assert kind == "BL" and dst == B.MUTE3_STUB_VA, (kind, hex(dst), hex(B.MUTE3_STUB_VA))

    # 3. Verify mute3_stub, redraw_now, erase_now are present and valid Thumb
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
    stub_code = B.build_mute3_stub()
    rd_code = B.build_redraw_now()
    er_code = B.build_erase_now()
    assert img[B.MUTE3_STUB_OFF:B.MUTE3_STUB_OFF + len(stub_code)] == stub_code
    assert img[B.REDRAW_OFF:B.REDRAW_OFF + len(rd_code)] == rd_code
    assert img[B.ERASE_OFF:B.ERASE_OFF + len(er_code)] == er_code

    insns = list(md.disasm(stub_code, B.MUTE3_STUB_VA))
    assert insns[0].mnemonic == "push" and "lr" in insns[0].op_str
    assert insns[1].mnemonic == "bl" and int(insns[1].op_str.lstrip("#"), 16) == B.MUTE2_TARGET
    assert insns[-1].mnemonic == "pop" and "pc" in insns[-1].op_str

    # 4. Frozen display + LUT + tables identical to 92e8ad7a
    assert img[L.PATH_OFF:0x0F00] == base92[L.PATH_OFF:0x0F00]
    assert img[L.FLAGS_OFF:] == base92[L.FLAGS_OFF:]
    assert struct.unpack_from("<I", pb1, 0x048DE420 - 0x047F0000)[0] == L.FUNNEL_ORIG

    print("AUDIT PASS:", rep["sha256"][:16],
          f"stub={len(stub_code)}B redraw={len(rd_code)}B erase={len(er_code)}B",
          "display+LUT+tables byte-identical to 92e8ad7a")


if __name__ == "__main__":
    main()
