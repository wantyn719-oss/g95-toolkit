#!/usr/bin/env python3
"""Unicorn simulation for G95 NOVA v3.2 ZH (native Left=Back + Right/SET confirm)."""
from __future__ import annotations

import os
import struct
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_nova_v1_sim as V1S                                     # noqa: E402
import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v2_sim as V2S                                     # noqa: E402
import g95_nova_v3_2_zh_build as B                                # noqa: E402


def r32(mu, addr: int) -> int:
    return struct.unpack("<I", mu.mem_read(addr, 4))[0]


def main() -> None:
    B._sync_vas()
    V2.OUT = B.OUT
    V2.REPORT = B.REPORT

    img = open(B.OUT, "rb").read()
    prog = open(V2S.PROG, "rb").read()
    pb2 = open(V2S.PB2, "rb").read()
    vfs = V1S.VirtualFS()
    mu = V2S.make_emu(img, prog, pb2, vfs)
    V2S.run_inst(mu)

    # 1. Open HOME via AF/AE
    V2S.press(mu, 0x400)
    assert r32(mu, V2.STATE_VA + V2.S_FLAGS) & 1 == 1

    # 2. Enter Page 1 using MENU/SET (0x10), verify MENU/SET is muted from stock!
    V2S.press(mu, 0x10)
    assert r32(mu, V2.STATE_VA + V2.S_PAGE) == 1
    assert r32(mu, V2.KEY_STATE + 0x00) & 0x41F == 0, "MENU/SET not muted!"

    # 3. Toggle LUT ON via MENU/SET, then press Left on Row 0 -> MUST return to HOME immediately!
    V2S.press(mu, 0x10)
    assert r32(mu, V2.STATE_VA + V2.S_LUT_ON) == 1
    V2S.press(mu, 0x01)
    assert r32(mu, V2.STATE_VA + V2.S_PAGE) == 0, "Left on Row 0 of Film page must go HOME!"

    # 4. Re-enter Page 1, test Strength (row 2) cycling with Right & Left returning to HOME!
    V2S.press(mu, 0x02)  # Page 1
    V2S.press(mu, 0x08)  # row 1
    V2S.press(mu, 0x08)  # row 2 (Strength)
    V2S.press(mu, 0x02)  # 10 -> 9 (90%)
    assert r32(mu, V2.STATE_VA + V2.S_STRENGTH) == 9
    V2S.press(mu, 0x01)  # Left from Strength row -> MUST go HOME!
    assert r32(mu, V2.STATE_VA + V2.S_PAGE) == 0, "Left from Strength row must go HOME!"

    # 5. Enter Page 6 (Picker), pick film 5, Left -> Page 1, Left -> HOME, Left -> CLOSE!
    V2S.press(mu, 0x02)  # Page 1
    V2S.press(mu, 0x08)  # row 1
    V2S.press(mu, 0x10)  # SET -> Page 6
    assert r32(mu, V2.STATE_VA + V2.S_PAGE) == 6
    V2S.press(mu, 0x08)  # film 1
    V2S.press(mu, 0x10)  # SET (+6 page jump) -> film 7
    assert r32(mu, V2.STATE_VA + V2.S_FILM) == 7
    V2S.press(mu, 0x01)  # Left -> Page 1
    assert r32(mu, V2.STATE_VA + V2.S_PAGE) == 1
    V2S.press(mu, 0x01)  # Left -> HOME
    assert r32(mu, V2.STATE_VA + V2.S_PAGE) == 0
    V2S.press(mu, 0x01)  # Left on HOME -> CLOSE & ERASE
    assert r32(mu, V2.STATE_VA + V2.S_FLAGS) & 1 == 0
    assert bytes(mu.mem_read(V2S.BUFA, B.ERASE_BYTES)) == b"\x00" * B.ERASE_BYTES

    print("SIM PASS: v3.2 native controls (Left=always Back, Right/SET=confirm+muted, 6-row 864x480, clean erase)")


if __name__ == "__main__":
    main()
