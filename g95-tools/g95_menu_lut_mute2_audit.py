#!/usr/bin/env python3
"""Static audit for archive/experiments/menu_lut_mute2/G95LDR.BIN (G2 gate)."""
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
import g95_addr as A                                              # noqa: E402
import g95_menu_lut_mute2_build as B                              # noqa: E402
import g95_menu_text_lut_build as L                               # noqa: E402

PROG = os.path.join(BASE, "firmware/decoded/03_program.bin")
PB1 = os.path.join(BASE, "firmware/decoded/05_postboot1.bin")
VERIFIED_92E8 = os.path.join(
    BASE, "archive/snapshots/2026-12-13_92e8ad7a_menu_text_lut/G95LDR.BIN")


def decode_t4_branch(word: int, pc: int) -> tuple[str, int]:
    h1, h2 = word & 0xFFFF, (word >> 16) & 0xFFFF
    assert (h1 >> 11) == 0x1E, f"not T4 prefix: {word:#x}"
    op = (h2 >> 14) & 3
    assert op in (2, 3) and ((h2 >> 12) & 1) == 1, f"not BL/B.W: {word:#x}"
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

    # 1. G95P header & CRC32
    magic, ver_hdr, total_size, entry_off, load_va, crc_hdr, f1, f2 = (
        struct.unpack_from("<4sIIIIIII", img, 0))
    assert magic == b"G95P", magic
    assert len(img) == total_size == 87752, (len(img), total_size)
    assert entry_off == 0x20 and load_va == L.PLUGIN_LOAD, (hex(entry_off), hex(load_va))
    assert (zlib.crc32(img[:0x14] + bytes(4) + img[0x18:]) & 0xFFFFFFFF) == crc_hdr, "CRC mismatch"
    assert hashlib.sha256(img).hexdigest() == rep["sha256"]
    assert L.PLUGIN_LOAD + len(img) <= 0x847F0000

    # 2. Verify MUTE2 site in real 03_program.bin
    off = B.MUTE2_LINK - 0x04000000
    orig_w = struct.unpack_from("<I", prog, off)[0]
    assert orig_w == B.MUTE2_ORIG, (hex(orig_w), hex(B.MUTE2_ORIG))
    kind, dst = decode_t4_branch(orig_w, B.MUTE2_LINK)
    assert kind == "BL" and dst == B.MUTE2_TARGET_LINK, (kind, hex(dst))

    # Context words around 0x04270C3E
    assert struct.unpack_from("<I", prog, 0x04270FB4 - 0x04000000)[0] == 0x062582F4
    assert struct.unpack_from("<I", prog, 0x04270C3A - 0x04000000)[0] == 0x0054F101
    assert struct.unpack_from("<I", prog, 0x0426FCE4 - 0x04000000)[0] == 0x5FF0E92D

    # Verify new_bl decodes to BL STUB_VA
    new_bl = int(rep["new_bl"], 16)
    nkind, ndst = decode_t4_branch(new_bl, B.MUTE2_SITE)
    assert nkind == "BL" and ndst == L.STUB_VA, (nkind, hex(ndst), hex(L.STUB_VA))

    # 3. Disassemble stub: first BL must be original 0x840EFCE4, must use cpsr, pop pc
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
    stub_bytes = img[L.STUB_OFF:L.STUB_OFF + rep["lengths"]["stub"]]
    insns = list(md.disasm(stub_bytes, L.STUB_VA))
    assert insns[0].mnemonic == "push" and "lr" in insns[0].op_str
    assert insns[1].mnemonic == "bl" and int(insns[1].op_str.lstrip("#"), 16) == B.MUTE2_TARGET
    mnems = [f"{i.mnemonic} {i.op_str}" for i in insns]
    assert any("mrs" in m and ("cpsr" in m or "apsr" in m) for m in mnems), "missing mrs cpsr/apsr"
    assert any("cpsid i" in m for m in mnems), "missing cpsid i"
    assert any("msr" in m and "cpsr" in m for m in mnems), "missing msr cpsr"
    assert insns[-1].mnemonic == "pop" and "pc" in insns[-1].op_str

    # 4. Byte-identical reuse check against hardware-verified 92e8ad7a
    # Display + LUT + tables from 0x600 to end must be 100% identical to 92e8ad7a!
    assert img[L.PATH_OFF:] == base92[L.PATH_OFF:], "non-key sections diverged from 92e8ad7a!"
    assert img[L.LOG_OFF:L.LOG_OFF + L.LOG_MAX] == base92[L.LOG_OFF:L.LOG_OFF + L.LOG_MAX]

    # 5. Funnel & LUT sites in real firmware
    assert struct.unpack_from("<I", pb1, 0x048DE420 - 0x047F0000)[0] == L.FUNNEL_ORIG
    assert struct.unpack_from("<I", prog, 0x041DC506 - 0x04000000)[0] == L.LIVE_ORIG_WORD
    assert struct.unpack_from("<I", prog, 0x041DC99E - 0x04000000)[0] == L.STILL_ORIG_WORD

    print("AUDIT PASS:", rep["sha256"][:16],
          f"site={hex(B.MUTE2_SITE)} orig={hex(orig_w)} new={hex(new_bl)}",
          "display+LUT+tables byte-identical to 92e8ad7a")


if __name__ == "__main__":
    main()
