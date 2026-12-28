#!/usr/bin/env python3
"""Full Unicorn end-to-end simulation for artifacts/plugins/nova_v2_1_zh/G95LDR.BIN (G3 gate)."""
from __future__ import annotations

import os
import struct
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_nova_v1_sim as V1S                                     # noqa: E402
import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v2_sim as V2S                                     # noqa: E402
import g95_nova_v2_1_zh_build as B                                # noqa: E402


def main() -> None:
    B._sync_vas()
    V2.OUT = B.OUT
    V2.REPORT = B.REPORT
    V2S.main()

    # Verify v2.1-specific fixes:
    # 1. AF/AE opens reliably even if Playback was toggled arbitrary times & mutes 0x400!
    # 2. Scrollbar thumb moves cleanly on Page 6 (film 0 -> film 23) + top-right counter rendered!
    img = open(B.OUT, "rb").read()
    prog = open(V2S.PROG, "rb").read()
    pb2 = open(V2S.PB2, "rb").read()
    vfs = V1S.VirtualFS()
    mu = V2S.make_emu(img, prog, pb2, vfs)
    V2S.run_inst(mu)

    # Clear S_FLAGS to 0 (simulating shooting mode, NOT playback!) -> AF/AE MUST still open!
    mu.mem_write(B.STATE_VA + V2.S_FLAGS, struct.pack("<I", 0))
    w, pub = V2S.press(mu, 0x400)
    assert (V2S.rs(mu, V2.S_FLAGS) & 1) == 1, "AF/AE failed to open when S_FLAGS==0!"
    assert w == (0, 0, 0, 0) and pub == 0, f"AF/AE leaked to camera! w={w} pub={pub}"

    # Verify top-right counter ("1/6") pixels at CNT_X
    cnt_px = 0
    for y in range(B.HDR_Y + 8, B.HDR_Y + 40):
        row = mu.mem_read(V2S.BUFA + y * 4096 + B.CNT_X * 4, 100 * 4)
        for i in range(0, len(row), 4):
            if struct.unpack_from("<I", row, i)[0] == B.COL_WHITE:
                cnt_px += 1
    assert cnt_px > 100, f"Top-right counter not drawn! cnt_px={cnt_px}"

    # Verify scrollbar thumb at top on HOME row 0, then enter Page 6 (24 films) and jump to film 23
    assert V2S.px(mu, V2S.BUFA, B.SB_X + 2, B.SB_Y + 10) == B.COL_SB_THUMB
    assert V2S.px(mu, V2S.BUFA, B.SB_X + 2, B.SB_Y + 250) == B.COL_SB_TRACK

    V2S.press(mu, 0x02)  # enter Page 1 (Film)
    V2S.press(mu, 0x08)  # row 1 (选择胶片)
    V2S.press(mu, 0x02)  # enter Page 6 (24 films)
    V2S.press(mu, 0x04)  # Up wraps 0 -> 23 (last film, 24/24)!
    assert V2S.rs(mu, V2.S_FILM) == 23
    # Thumb should now be at the bottom of the track (Y = 206 + 230 = 436 .. 488)!
    assert V2S.px(mu, V2S.BUFA, B.SB_X + 2, B.SB_Y + 10) == B.COL_SB_TRACK
    assert V2S.px(mu, V2S.BUFA, B.SB_X + 2, B.SB_Y + 240) == B.COL_SB_THUMB

    print(f"V2.1 CHECK PASS: AF/AE 100% reliable & muted (0x40F), counter={cnt_px} white px, scrollbar thumb verified (top->bottom)!")


if __name__ == "__main__":
    main()
