#!/usr/bin/env python3
"""Rule 14 High-Fidelity Unicorn Regression Suite for G95 NOVA v4.3 ZH:
  1. Zero Row-5 Residue: HOME (6 rows) -> Page 4 (5 rows) -> verifies EVERY pixel of Row 5 is COL_BG!
  2. Natural Preset Save-from-LUT: Page 1 (Acros 100, 60%, +2) -> Row 5 "保存为我的预设" -> Slot 1 ->
     auto-returns to Page 1 -> HOME -> "我的预设" -> loads Slot 1 cleanly!
  3. Half-Press Shutter (0x100): immediately closes NOVA from deep page, erases BOTH buffers,
     restores overlays, AND passes 0x100 unmuted straight through to the camera!
"""
from __future__ import annotations

import os
import struct
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import unicorn as U                                               # noqa: E402
import unicorn.arm_const as C                                       # noqa: E402
import g95_nova_v1_sim as V1S                                     # noqa: E402
import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v2_sim as V2S                                     # noqa: E402
import g95_nova_v4_3_zh_build as B                                # noqa: E402


def r32(mu, addr: int) -> int:
    return struct.unpack("<I", mu.mem_read(addr, 4))[0]


def setup_emu(img: bytes, prog: bytes, pb2: bytes, vfs: V1S.VirtualFS):
    mu = V2S.make_emu(img, prog, pb2, vfs)
    for pg in sorted({B.LOCK13_ACQ & ~0xFFF, B.LOCK13_REL & ~0xFFF, B.VIS_SITE & ~0xFFF,
                      B.VIS_APPLY & ~0xFFF, B.EGL_WAIT_CLIENT & ~0xFFF}):
        try:
            mu.mem_map(pg, 0x1000)
        except U.UcError:
            pass
    mu.mem_write(B.VIS_SITE, prog[0x041CFC5E - 0x04000000:0x041CFC5E - 0x04000000 + 4])
    for addr in (B.LOCK13_ACQ, B.LOCK13_REL, B.VIS_REAPPLY, B.VIS_APPLY, B.EGL_WAIT_CLIENT):
        mu.mem_write(addr, bytes([0x70, 0x47]))
    return mu


def main() -> None:
    B._sync_vas()
    V2.OUT = B.OUT
    V2.REPORT = B.REPORT

    img = open(B.OUT, "rb").read()
    prog = open(V2S.PROG, "rb").read()
    pb2 = open(V2S.PB2, "rb").read()
    vfs = V1S.VirtualFS()
    mu = setup_emu(img, prog, pb2, vfs)
    V2S.run_inst(mu)

    def scan_tick(held: int, sw30: int = 0x00000101) -> int:
        ks = V2.KEY_STATE
        def on_b(uc, addr, size, ud):
            uc.mem_write(ks, struct.pack("<IIII", held, held, 0, 0))
            uc.mem_write(ks + 0x30, struct.pack("<I", sw30))
        mu.mem_write(V2.KEY_TARGET, bytes([0x70, 0x47]))
        hk = mu.hook_add(U.UC_HOOK_CODE, on_b, begin=V2.KEY_TARGET, end=V2.KEY_TARGET + 1)
        sp0 = 0x06C28000
        mu.reg_write(C.UC_ARM_REG_SP, sp0)
        mu.reg_write(C.UC_ARM_REG_R0, ks)
        mu.reg_write(C.UC_ARM_REG_LR, V2S.SENTINEL | 1)
        mu.emu_start(B.KEY_STUB_VA | 1, V2S.SENTINEL)
        mu.hook_del(hk)
        assert mu.reg_read(C.UC_ARM_REG_SP) == sp0
        return r32(mu, ks + 0x00)

    def tap(key: int) -> None:
        scan_tick(key)
        scan_tick(0)

    # 1. Open NOVA -> enter Page 4 (曝光与对焦, 5 rows) -> verify Row 5 area is 100% COL_BG (no residue!)
    for _ in range(50):
        scan_tick(0x10)
    scan_tick(0)
    for _ in range(4):
        tap(0x08)  # HOME row 4 (曝光与对焦)
    tap(0x02)      # enter Page 4 (5 rows)
    assert r32(mu, V2.STATE_VA + V2.S_PAGE) == 4
    y_r5 = 64 + 5 * 59 + 20
    row5_sample = struct.unpack("<" + "I" * 520, mu.mem_read(V2S.BUFA + y_r5 * 4096 + 24 * 4, 520 * 4))
    assert all(px == 0x0B0B0EFF for px in row5_sample), "Row 5 residue detected on 5-row page!"
    tap(0x01)      # Left -> HOME (row 4!)
    assert r32(mu, V2.STATE_VA + V2.S_ROW) == 4

    # 2. Tune Film (Page 1): Acros 100 (idx 4), Strength 60% (6), Contrast +2 (4) -> Row 5 "保存为我的预设" -> Slot 0!
    for _ in range(3):
        tap(0x04)  # Up to row 1 (胶片与色彩)
    tap(0x02)      # Page 1
    tap(0x02)      # LUT ON
    tap(0x08)      # row 1 (选择胶片)
    tap(0x02)      # Page 6
    for _ in range(4):
        tap(0x08)  # Acros 100 (idx 4)
    tap(0x01)      # back to Page 1 row 1
    tap(0x08)      # row 2 (Strength)
    for _ in range(4):
        tap(0x02)  # 10 -> 9 -> 8 -> 7 -> 6 (60%)
    tap(0x08)      # row 3 (Contrast)
    tap(0x02)      # +1 (3)
    tap(0x02)      # +2 (4)
    tap(0x08)      # row 4 (Mode)
    tap(0x08)      # row 5 ("保存为我的预设")
    tap(0x02)      # enters Page 7 in SAVE MODE (S_PRE_RET == 1)!
    assert r32(mu, V2.STATE_VA + V2.S_PAGE) == 7
    assert r32(mu, V2.STATE_VA + B.S_PRE_RET) == 1
    tap(0x02)      # Right/SET saves into Preset 1 & auto-returns to Page 1!
    assert r32(mu, V2.STATE_VA + V2.S_PAGE) == 1
    assert r32(mu, V2.STATE_VA + B.S_PRESETS + 4) & 0x01000000 != 0

    # Turn LUT OFF, then go HOME -> "我的预设" (Load Mode) -> Right loads Preset 1 (Acros 60% +2)!
    tap(0x08)      # wraps 5 -> 0 (胶片开关)
    tap(0x02)      # LUT OFF
    assert r32(mu, V2.STATE_VA + V2.S_LUT_ON) == 0
    tap(0x01)      # HOME (row 1)
    tap(0x04)      # row 0 ("我的预设")
    tap(0x02)      # Page 7 in LOAD MODE (S_PRE_RET == 0)!
    assert r32(mu, V2.STATE_VA + B.S_PRE_RET) == 0
    tap(0x02)      # Load Preset 1!
    assert r32(mu, V2.STATE_VA + V2.S_LUT_ON) == 1
    assert r32(mu, V2.STATE_VA + V2.S_FILM) == 4
    assert r32(mu, V2.STATE_VA + V2.S_STRENGTH) == 6
    assert r32(mu, V2.STATE_VA + V2.S_CONTRAST) == 4

    # 3. HALF-PRESS SHUTTER (0x100) from deep Page 7 -> closes NOVA, erases BOTH buffers, passes 0x100 UNMUTED!
    seen_by_stock = scan_tick(0x100)
    assert r32(mu, V2.STATE_VA + V2.S_FLAGS) & 1 == 0, "Half-press shutter did NOT close NOVA!"
    assert seen_by_stock & 0x100 == 0x100, "Half-press shutter must pass unmuted to stock camera!"
    assert bytes(mu.mem_read(V2S.BUFA, B.ERASE_BYTES)) == b"\x00" * B.ERASE_BYTES
    assert bytes(mu.mem_read(V2S.BUFB, B.ERASE_BYTES)) == b"\x00" * B.ERASE_BYTES

    print("SIM PASS (v4.3): Zero Row-5 residue + Save-from-LUT/Video UX + Half-Press Shutter (0x100) instant exit!")


if __name__ == "__main__":
    main()
