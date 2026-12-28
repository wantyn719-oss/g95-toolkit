#!/usr/bin/env python3
"""Unicorn simulation for G95 NOVA v3.5 ZH:
  1. Verifies VIS_HOOK zeroes v[4]/v[5]/v[6] AND v[8] (LCD routed Plane A: Histogram/Level) on out=0,
     while keeping v[7] (UI plane) intact and preserving v[8] untouched after close!
  2. Verifies EVF eye-sensor bit change in [ks+0x30] (e.g. bit 21) does NOT auto-close NOVA,
     while Power-Switch OFF (bit 10 = 0x400) immediately closes & erases NOVA!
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
import g95_nova_v3_5_zh_build as B                                # noqa: E402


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

    for pg in sorted({B.LOCK13_ACQ & ~0xFFF, B.LOCK13_REL & ~0xFFF, B.VIS_SITE & ~0xFFF, B.VIS_APPLY & ~0xFFF}):
        try:
            mu.mem_map(pg, 0x1000)
        except U.UcError:
            pass
    mu.mem_write(B.VIS_SITE, prog[0x041CFC5E - 0x04000000:0x041CFC5E - 0x04000000 + 4])
    for addr in (B.LOCK13_ACQ, B.LOCK13_REL, B.VIS_REAPPLY, B.VIS_APPLY):
        mu.mem_write(addr, bytes([0x70, 0x47]))

    vis_records: list[tuple[int, int, int, int, int, int]] = []

    def on_vis_apply(uc, addr, size, ud):
        vptr = uc.reg_read(C.UC_ARM_REG_R0)
        v = struct.unpack("<IIIIIIIIIII", uc.mem_read(vptr, 44))
        vis_records.append((v[0], v[4], v[5], v[6], v[7], v[8]))

    mu.hook_add(U.UC_HOOK_CODE, on_vis_apply, begin=B.VIS_APPLY, end=B.VIS_APPLY + 1)
    V2S.run_inst(mu)

    def call_vis_hook(out_id: int) -> None:
        vbuf = 0x06C27F00
        # Simulate G95 LCD (out=0): Plane A routed to v[8]=1, B=1, C=1, UI=2!
        mu.mem_write(vbuf, struct.pack("<IIIIIIIIIII", out_id, 1, 1, 0, 0, 1, 1, 2, 1, 0, 2))
        sp0 = 0x06C27E00
        mu.reg_write(C.UC_ARM_REG_SP, sp0)
        mu.reg_write(C.UC_ARM_REG_R0, vbuf)
        mu.reg_write(C.UC_ARM_REG_LR, V2S.SENTINEL | 1)
        mu.emu_start(B.VIS_HOOK_VA | 1, V2S.SENTINEL)
        assert mu.reg_read(C.UC_ARM_REG_SP) == sp0

    def scan_tick(held: int, sw30: int = 0x410) -> None:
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

    # 1. Open via 50-scan MENU hold (sw30 = 0x410 -> Power ON + Mode 1)
    for _ in range(50):
        scan_tick(0x10, sw30=0x410)
    assert r32(mu, V2.STATE_VA + V2.S_FLAGS) & 1 == 1
    scan_tick(0, sw30=0x410)

    # 2. Verify LCD v[8] (routed Plane A = Histogram/Level) is ZEROED while open, UI v[7]=2 intact!
    call_vis_hook(0)
    assert vis_records[-1] == (0, 0, 0, 0, 2, 0), f"LCD v[8] not zeroed: {vis_records[-1]}"

    # 3. Simulate EVF eye-sensor toggling (bit 21 = 0x200000) -> menu MUST STAY OPEN!
    scan_tick(0, sw30=0x410 | 0x200000)
    assert r32(mu, V2.STATE_VA + V2.S_FLAGS) & 1 == 1, "EVF eye-sensor falsely closed menu!"

    # 4. Simulate Power Switch OFF (bit 10 cleared: 0x010) -> menu MUST CLOSE & ERASE immediately!
    scan_tick(0, sw30=0x010)
    assert r32(mu, V2.STATE_VA + V2.S_FLAGS) & 1 == 0, "Power OFF failed to close menu!"
    assert bytes(mu.mem_read(V2S.BUFA, B.ERASE_BYTES)) == b"\x00" * B.ERASE_BYTES

    # 5. After close: LCD v[8]=1 restored untouched!
    call_vis_hook(0)
    assert vis_records[-1] == (0, 0, 1, 1, 2, 1), f"Post-close v[8] not restored: {vis_records[-1]}"

    print("SIM PASS: v3.5 LCD v[8] Plane-A hide/restore + EVF-immune 0x4F0 Power-Switch monitor!")


if __name__ == "__main__":
    main()
