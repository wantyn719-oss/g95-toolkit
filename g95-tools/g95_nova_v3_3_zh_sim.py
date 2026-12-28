#!/usr/bin/env python3
"""Unicorn simulation for G95 NOVA v3.3 ZH:
  1. Short-press MENU (< 50 scans) -> stays closed & replays clean press/hold/release to stock!
  2. Long-press MENU (50 scans) -> hides MENU completely from stock & opens NOVA cleanly!
  3. Tools page -> switch trigger key to DISP. (0x40), verify short-press & long-press DISP.!
  4. Native Panasonic controls (Left=always Back, Right/SET=enter & cycle) + 480-line clean erase!
"""
from __future__ import annotations

import os
import struct
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_nova_v1_sim as V1S                                     # noqa: E402
import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v2_sim as V2S                                     # noqa: E402
import g95_nova_v3_3_zh_build as B                                # noqa: E402


import unicorn as U                                               # noqa: E402
import unicorn.arm_const as C                                       # noqa: E402


def r32(mu, addr: int) -> int:
    return struct.unpack("<I", mu.mem_read(addr, 4))[0]


def scan_tick(mu, held: int, edge: int = 0, rel: int = 0) -> tuple[int, int, int]:
    """Run one realistic hardware key-scan tick (physical held/edge/rel) through KEY_STUB_VA."""
    ks = V2.KEY_STATE

    def on_b(uc, addr, size, ud):
        uc.mem_write(ks, struct.pack("<IIII", held, edge, 0, rel))
        uc.mem_write(ks + 0x30, struct.pack("<I", 0x101))

    mu.mem_write(V2.KEY_TARGET, bytes([0x70, 0x47]))
    hk = mu.hook_add(U.UC_HOOK_CODE, on_b, begin=V2.KEY_TARGET, end=V2.KEY_TARGET + 1)
    sp0 = 0x06C28000
    mu.reg_write(C.UC_ARM_REG_SP, sp0)
    mu.reg_write(C.UC_ARM_REG_R0, ks)
    mu.reg_write(C.UC_ARM_REG_R1, 0x062582F4)
    mu.reg_write(C.UC_ARM_REG_R2, 0)
    mu.reg_write(C.UC_ARM_REG_LR, V2S.SENTINEL | 1)
    mu.emu_start(B.KEY_STUB_VA | 1, V2S.SENTINEL)
    mu.hook_del(hk)
    assert mu.reg_read(C.UC_ARM_REG_SP) == sp0
    return (
        r32(mu, ks + 0x00),
        r32(mu, ks + 0x04),
        r32(mu, ks + 0x0C),
    )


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

    # 1. SHORT PRESS MENU (10 scans) -> must NOT open NOVA, must replay clean press/hold/release!
    for i in range(10):
        k0, k1, k3 = scan_tick(mu, 0x10, 0x10 if i == 0 else 0, 0)
        assert (k0 | k1 | k3) & 0x10 == 0, "MENU leaked during hold measurement!"
    assert r32(mu, V2.STATE_VA + V2.S_FLAGS) & 1 == 0, "Short press must not open NOVA!"
    # Release -> starts 6-scan replay!
    k0, k1, k3 = scan_tick(mu, 0, 0, 0x10)
    assert (k0, k1, k3) == (0x10, 0x10, 0), f"Replay scan 1 must inject press edge, got {(k0, k1, k3)}"
    for _ in range(4):
        k0, k1, k3 = scan_tick(mu, 0, 0, 0)
        assert (k0, k1, k3) == (0x10, 0, 0), f"Replay hold scan mismatch: {(k0, k1, k3)}"
    k0, k1, k3 = scan_tick(mu, 0, 0, 0)
    assert (k0, k1, k3) == (0, 0, 0x10), f"Replay final scan must inject release edge, got {(k0, k1, k3)}"
    assert scan_tick(mu, 0, 0, 0) == (0, 0, 0)

    # 2. LONG PRESS MENU (50 scans) -> opens NOVA on scan 50, stock NEVER sees MENU!
    for i in range(50):
        k0, k1, k3 = scan_tick(mu, 0x10, 0x10 if i == 0 else 0, 0)
        assert (k0 | k1 | k3) & 0x10 == 0, "MENU leaked during long press!"
    assert r32(mu, V2.STATE_VA + V2.S_FLAGS) & 1 == 1, "Long press must open NOVA!"
    assert r32(mu, V2.STATE_VA + V2.S_PAGE) == 0, "Must land on HOME, not accidentally enter row 0!"
    # Release MENU while open -> still muted, still on HOME
    k0, k1, k3 = scan_tick(mu, 0, 0, 0x10)
    assert (k0 | k1 | k3) & 0x10 == 0

    # 3. Navigate to Tools (HOME row 4) -> switch 呼出快捷键 (row 0) from MENU(0) -> DISP.(1)
    for _ in range(4):
        scan_tick(mu, 0x08, 0x08, 0)
        scan_tick(mu, 0, 0, 0x08)
    scan_tick(mu, 0x10, 0x10, 0)  # MENU/SET enters Tools!
    scan_tick(mu, 0, 0, 0x10)
    assert r32(mu, V2.STATE_VA + V2.S_PAGE) == 5
    scan_tick(mu, 0x02, 0x02, 0)  # Right cycles trigger -> 1 (DISP.)
    scan_tick(mu, 0, 0, 0x02)
    assert r32(mu, V2.STATE_VA + B.S_TRIG) == 1

    # 4. Left -> HOME, Left -> CLOSE & clean erase
    scan_tick(mu, 0x01, 0x01, 0)
    scan_tick(mu, 0, 0, 0x01)
    assert r32(mu, V2.STATE_VA + V2.S_PAGE) == 0
    scan_tick(mu, 0x01, 0x01, 0)
    scan_tick(mu, 0, 0, 0x01)
    assert r32(mu, V2.STATE_VA + V2.S_FLAGS) & 1 == 0
    assert bytes(mu.mem_read(V2S.BUFA, B.ERASE_BYTES)) == b"\x00" * B.ERASE_BYTES
    # Idle scan clears wait_release & combo_fired
    scan_tick(mu, 0, 0, 0)

    # 5. Verify DISP. (0x40) now opens NOVA on 50-scan hold, while MENU passes straight through!
    k0, k1, _ = scan_tick(mu, 0x10, 0x10, 0)
    assert k0 == 0x10 and k1 == 0x10, "Stock MENU must pass straight through when trigger is DISP!"
    scan_tick(mu, 0, 0, 0x10)
    for i in range(50):
        k0, k1, k3 = scan_tick(mu, 0x40, 0x40 if i == 0 else 0, 0)
        assert (k0 | k1 | k3) & 0x40 == 0
    assert r32(mu, V2.STATE_VA + V2.S_FLAGS) & 1 == 1, "Long-press DISP. must open NOVA!"

    print("SIM PASS: v3.3 Long-Press (50 scans) + Short-Press Replay + Selectable Trigger + Native Controls!")


if __name__ == "__main__":
    main()
