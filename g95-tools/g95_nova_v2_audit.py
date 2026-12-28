#!/usr/bin/env python3
"""Static audit for artifacts/plugins/nova_v2/G95LDR.BIN (G2 gate)."""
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
import g95_lut_select as LSEL                                     # noqa: E402
import g95_nova_v1_build as V1                                    # noqa: E402
import g95_nova_v2_build as B                                     # noqa: E402

PROG = os.path.join(BASE, "firmware/decoded/03_program.bin")
PB1 = os.path.join(BASE, "firmware/decoded/05_postboot1.bin")
PB2 = os.path.join(BASE, "firmware/decoded/06_postboot2.bin")


def dec_t4(word: int, pc: int) -> tuple[str, int]:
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
    return ("BL" if op == 3 else "B.W"), ((pc + 4 + disp) & 0xFFFFFFFF)


def main() -> None:
    img = open(B.OUT, "rb").read()
    rep = json.loads(open(B.REPORT, "r", encoding="utf-8").read())
    prog = open(PROG, "rb").read()
    pb1 = open(PB1, "rb").read()
    pb2 = open(PB2, "rb").read()

    # 1. Header & CRC
    magic, ver, sz, entry, load_va, crc, f1, f2 = struct.unpack_from("<4sIIIIIII", img, 0)
    assert magic == b"G95P" and sz == len(img) == B.PLUGIN_SIZE
    assert entry == 0x20 and load_va == B.PLUGIN_LOAD
    assert (zlib.crc32(img[:0x14] + bytes(4) + img[0x18:]) & 0xFFFFFFFF) == crc
    assert hashlib.sha256(img).hexdigest() == rep["sha256"]
    assert B.STOCK_BUF_VA + 2 * B.SECTION_BYTES <= 0x847F0000

    # 2. All 4 hook sites + 8 4K encoder entries + postboot2 29:59 site
    assert struct.unpack_from("<I", prog, 0x04270C3E - 0x04000000)[0] == B.KEY_ORIG
    assert struct.unpack_from("<I", pb1, 0x048DE420 - 0x047F0000)[0] == B.FUNNEL_ORIG
    assert struct.unpack_from("<I", prog, 0x041DC506 - 0x04000000)[0] == B.LIVE_ORIG
    assert struct.unpack_from("<I", prog, 0x041DC99E - 0x04000000)[0] == B.STILL_ORIG
    for lk in B.ENC_4K_LINKS:
        o = lk - 0x04000000
        tgt, z, w, h = struct.unpack_from("<IIII", prog, o + 0x14)
        mx = struct.unpack_from("<I", prog, o + 0x44)[0]
        assert (tgt, z, w, h, mx) == (100_000_000, 0, 3840, 2160, 96_000_000), hex(lk)
    assert struct.unpack_from("<H", pb2, 0x04C35A8C - 0x04C30000)[0] == B.REC_LIMIT_ORIG

    assert dec_t4(int(rep["hooks"]["key"]["new"], 16), B.KEY_SITE) == ("BL", B.KEY_STUB_VA)
    assert dec_t4(int(rep["hooks"]["funnel"]["new"], 16), B.FUNNEL_SITE) == ("B.W", B.TRAMP_VA)
    assert dec_t4(int(rep["hooks"]["live"]["new"], 16), B.LIVE_HOOK) == ("BL", B.LIVE_TRAMP_VA)
    assert dec_t4(int(rep["hooks"]["still"]["new"], 16), B.STILL_HOOK) == ("B.W", B.STILL_TRAMP_VA)

    # 3. Key stub structure
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
    ks_len = rep["budget"]["key_stub"]["len"]
    insns = list(md.disasm(img[B.KEY_STUB_OFF:B.KEY_STUB_OFF + ks_len], B.KEY_STUB_VA))
    assert insns[0].mnemonic == "push" and "lr" in insns[0].op_str
    assert insns[1].mnemonic == "bl" and int(insns[1].op_str.lstrip("#"), 16) == B.KEY_TARGET
    assert insns[-1].mnemonic == "pop" and "pc" in insns[-1].op_str

    # 4. All 24 Fuji LUTs bit-exact
    recs = LSEL.load_pack(V1.NOVALUTS)
    for i, (_, idx, _) in enumerate(V1.FILMS):
        off = B.FILMS_OFF + i * B.TABLE_BYTES
        assert img[off:off + B.TABLE_BYTES] == LSEL.pack_logical(recs[idx][2])

    print("AUDIT PASS:", rep["sha256"][:16],
          f"size={len(img)}B, 4 hooks + 8 4K encoder entries + 29:59 site + 24 LUTs verified")


if __name__ == "__main__":
    main()
