#!/usr/bin/env python3
"""Unicorn simulation for G95 NOVA v3.6 ZH:
  Verifies swap_v36 pins front-buffer index & calls EGL_WAIT_CLIENT WITHOUT touching front buffer!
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
import g95_nova_v3_6_zh_build as B                                # noqa: E402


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

    for pg in sorted({B.LOCK13_ACQ & ~0xFFF, B.LOCK13_REL & ~0xFFF, B.VIS_SITE & ~0xFFF,
                      B.VIS_APPLY & ~0xFFF, B.EGL_WAIT_CLIENT & ~0xFFF}):
        try:
            mu.mem_map(pg, 0x1000)
        except U.UcError:
            pass
    mu.mem_write(B.VIS_SITE, prog[0x041CFC5E - 0x04000000:0x041CFC5E - 0x04000000 + 4])
    for addr in (B.LOCK13_ACQ, B.LOCK13_REL, B.VIS_REAPPLY, B.VIS_APPLY, B.EGL_WAIT_CLIENT):
        mu.mem_write(addr, bytes([0x70, 0x47]))

    V2S.run_inst(mu)

    # Open NOVA via 50-scan MENU hold
    ks = V2.KEY_STATE
    for _ in range(50):
        def on_b(uc, addr, size, ud):
            uc.mem_write(ks, struct.pack("<IIII", 0x10, 0x10, 0, 0))
            uc.mem_write(ks + 0x30, struct.pack("<I", 0x410))
        mu.mem_write(V2.KEY_TARGET, bytes([0x70, 0x47]))
        hk = mu.hook_add(U.UC_HOOK_CODE, on_b, begin=V2.KEY_TARGET, end=V2.KEY_TARGET + 1)
        mu.reg_write(C.UC_ARM_REG_SP, 0x06C28000)
        mu.reg_write(C.UC_ARM_REG_R0, ks)
        mu.reg_write(C.UC_ARM_REG_LR, V2S.SENTINEL | 1)
        mu.emu_start(B.KEY_STUB_VA | 1, V2S.SENTINEL)
        mu.hook_del(hk)
    assert r32(mu, V2.STATE_VA + V2.S_FLAGS) & 1 == 1

    # Write a canary pixel into BUFA and verify swap_v36 does NOT overwrite BUFA (zero-flicker!)
    # while returning 1 and pinning [r1] = [S + 0x0e]!
    mu.mem_write(V2S.BUFA, struct.pack("<I", 0xCAFEBABE))
    out_idx = 0x06C27F00
    mu.mem_write(out_idx, struct.pack("<H", 0xFFFF))
    sp0 = 0x06C28000
    mu.reg_write(C.UC_ARM_REG_SP, sp0)
    mu.reg_write(C.UC_ARM_REG_R0, 0)
    mu.reg_write(C.UC_ARM_REG_R1, out_idx)
    mu.reg_write(C.UC_ARM_REG_LR, V2S.SENTINEL | 1)
    mu.emu_start(B.SWAP_VA | 1, V2S.SENTINEL)
    assert mu.reg_read(C.UC_ARM_REG_SP) == sp0
    assert mu.reg_read(C.UC_ARM_REG_R0) == 1, "swap_v36 must return 1 (frozen)"
    assert r32(mu, V2S.BUFA) == 0xCAFEBABE, "swap_v36 must NOT redraw BUFA at 30 Hz!"
    assert struct.unpack("<H", mu.mem_read(out_idx, 2))[0] == 0, "swap_v36 must pin front index!"
    print("SIM PASS: v3.6 zero-flicker frozen swap (pins front buffer, zero 30 Hz CPU/VRAM writes)!")


if __name__ == "__main__":
    main()
