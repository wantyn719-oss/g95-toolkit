#!/usr/bin/env python3
"""Full Unicorn end-to-end simulation for artifacts/plugins/nova_v2_zh/G95LDR.BIN (G3 gate)."""
from __future__ import annotations

import os
import struct
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_nova_v1_sim as V1S                                     # noqa: E402
import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v2_sim as V2S                                     # noqa: E402
import g95_nova_v2_zh_build as B                                  # noqa: E402


def main() -> None:
    B._sync_v2_vas()
    V2.OUT = B.OUT
    V2.REPORT = B.REPORT
    # Reuse the complete 7-suite V2 Unicorn simulator on the ZH binary!
    V2S.main()

    # Extra visual check: verify Chinese text pixels were actually rendered inside header & row 0!
    img = open(B.OUT, "rb").read()
    prog = open(V2S.PROG, "rb").read()
    pb2 = open(V2S.PB2, "rb").read()
    vfs = V1S.VirtualFS()
    mu = V2S.make_emu(img, prog, pb2, vfs)
    V2S.run_inst(mu)
    V2S.press(mu, 0x400)  # Open Chinese HOME menu

    white_hdr = 0
    for y in range(B.HDR_Y + 8, B.HDR_Y + 40):
        row = mu.mem_read(V2S.BUFA + y * 4096 + B.TEXT_X * 4, 400 * 4)
        for i in range(0, len(row), 4):
            if struct.unpack_from("<I", row, i)[0] == B.COL_WHITE:
                white_hdr += 1
    assert white_hdr > 500, f"Header Chinese text not rendered! white_px={white_hdr}"

    white_row0 = 0
    for y in range(B.ROW_Y0 + 9, B.ROW_Y0 + 41):
        row = mu.mem_read(V2S.BUFA + y * 4096 + B.TEXT_X * 4, 400 * 4)
        for i in range(0, len(row), 4):
            if struct.unpack_from("<I", row, i)[0] == B.COL_WHITE:
                white_row0 += 1
    assert white_row0 > 500, f"Row 0 Chinese text not rendered! white_px={white_row0}"
    print(f"ZH PIXEL CHECK PASS: header={white_hdr} white px, row0={white_row0} white px")


if __name__ == "__main__":
    main()
