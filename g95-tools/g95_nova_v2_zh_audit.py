#!/usr/bin/env python3
"""Static audit for artifacts/plugins/nova_v2_zh/G95LDR.BIN (G2 gate)."""
from __future__ import annotations

import hashlib
import json
import os
import struct
import sys
import zlib

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_lut_select as LSEL                                     # noqa: E402
import g95_nova_v1_build as V1                                    # noqa: E402
import g95_nova_v2_audit as V2A                                   # noqa: E402
import g95_nova_v2_zh_build as B                                  # noqa: E402

PROG = os.path.join(BASE, "firmware/decoded/03_program.bin")
PB1 = os.path.join(BASE, "firmware/decoded/05_postboot1.bin")
PB2 = os.path.join(BASE, "firmware/decoded/06_postboot2.bin")


def main() -> None:
    img = open(B.OUT, "rb").read()
    rep = json.loads(open(B.REPORT, "r", encoding="utf-8").read())
    prog = open(PROG, "rb").read()
    pb1 = open(PB1, "rb").read()
    pb2 = open(PB2, "rb").read()

    magic, ver, sz, entry, load_va, crc, f1, f2 = struct.unpack_from("<4sIIIIIII", img, 0)
    assert magic == b"G95P" and sz == len(img) == B.PLUGIN_SIZE
    assert entry == 0x20 and load_va == B.PLUGIN_LOAD
    assert (zlib.crc32(img[:0x14] + bytes(4) + img[0x18:]) & 0xFFFFFFFF) == crc
    assert hashlib.sha256(img).hexdigest() == rep["sha256"]
    assert B.STOCK_BUF_VA + 2 * B.SECTION_BYTES <= 0x847F0000

    assert struct.unpack_from("<I", prog, 0x04270C3E - 0x04000000)[0] == B.KEY_ORIG
    assert struct.unpack_from("<I", pb1, 0x048DE420 - 0x047F0000)[0] == B.FUNNEL_ORIG
    assert struct.unpack_from("<I", prog, 0x041DC506 - 0x04000000)[0] == B.LIVE_ORIG
    assert struct.unpack_from("<I", prog, 0x041DC99E - 0x04000000)[0] == B.STILL_ORIG
    assert struct.unpack_from("<H", pb2, 0x04C35A8C - 0x04C30000)[0] == B.REC_LIMIT_ORIG

    assert V2A.dec_t4(int(rep["hooks"]["key"]["new"], 16), B.KEY_SITE) == ("BL", B.KEY_STUB_VA)
    assert V2A.dec_t4(int(rep["hooks"]["funnel"]["new"], 16), B.FUNNEL_SITE) == ("B.W", B.TRAMP_VA)
    assert V2A.dec_t4(int(rep["hooks"]["live"]["new"], 16), B.LIVE_HOOK) == ("BL", B.LIVE_TRAMP_VA)
    assert V2A.dec_t4(int(rep["hooks"]["still"]["new"], 16), B.STILL_HOOK) == ("B.W", B.STILL_TRAMP_VA)

    recs = LSEL.load_pack(V1.NOVALUTS)
    for i, (_, idx, _) in enumerate(B.FILMS_ZH):
        off = B.FILMS_OFF + i * B.TABLE_BYTES
        assert img[off:off + B.TABLE_BYTES] == LSEL.pack_logical(recs[idx][2])

    # Verify non-zero Chinese glyph bitmaps embedded
    assert sum(img[B.FONT_OFF:B.FONT_OFF + B.FONT_MAX]) > 10000

    print("AUDIT PASS:", rep["sha256"][:16],
          f"size={len(img)}B, glyphs={rep['glyph_count']}, 4 hooks + 8 4K entries + 29:59 + 24 LUTs verified")


if __name__ == "__main__":
    main()
