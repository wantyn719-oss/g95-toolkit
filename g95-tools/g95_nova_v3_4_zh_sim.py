#!/usr/bin/env python3
"""Unicorn simulation for G95 NOVA v3.4 ZH:
  1. Multi-jump regression test: hold Down for 15 consecutive scans (simulating 150 ms human press)
     while firmware's ks[1] fires on every scan -> S_ROW MUST advance by STRICTLY 1 (not 15)!
  2. Hardware overlay hiding test: VIS_SITE hook zeroes v[4]/v[5]/v[6] (Histogram/Level/Center/Grid/Peaking)
     while NOVA is open, keeps v[2]/v[3]/v[7] intact, and restores v[4]/v[5]/v[6] untouched on close!
  3. Non-destructive long-press (50 scans) + short-press replay + AF/AE instant close from deep page!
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
import g95_nova_v3_4_zh_build as B                                # noqa: E402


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

    # Stub LOCK13_ACQ, LOCK13_REL, VIS_REAPPLY, VIS_APPLY in Unicorn to verify exact calls & v[4..6] masking!
    vis_records: list[tuple[int, int, int, int, int]] = []
    reapply_calls: list[int] = []

    # Map VIS_SITE/LOCK13/VIS_APPLY pages in Unicorn (outside V2S's minimal map) and copy real VIS_SITE bytes
    for pg in sorted({B.LOCK13_ACQ & ~0xFFF, B.LOCK13_REL & ~0xFFF, B.VIS_SITE & ~0xFFF, B.VIS_APPLY & ~0xFFF}):
        try:
            mu.mem_map(pg, 0x1000)
        except U.UcError:
            pass
    vis_off = 0x041CFC5E - 0x04000000
    mu.mem_write(B.VIS_SITE, prog[vis_off:vis_off + 4])

    mu.mem_write(B.LOCK13_ACQ, bytes([0x70, 0x47]))
    mu.mem_write(B.LOCK13_REL, bytes([0x70, 0x47]))
    mu.mem_write(B.VIS_APPLY, bytes([0x70, 0x47]))
    # Stub VIS_REAPPLY to build a realistic v[11] on stack (Planes A=1, B=1, C=1, UI=2) and branch to VIS_SITE!
    # Even cleaner: hook VIS_REAPPLY in Python to record call + run VIS_HOOK_VA on a synthetic v[11]!
    mu.mem_write(B.VIS_REAPPLY, bytes([0x70, 0x47]))

    def on_reapply(uc, addr, size, ud):
        out_id = uc.reg_read(C.UC_ARM_REG_R0)
        reapply_calls.append(out_id)

    def on_vis_apply(uc, addr, size, ud):
        vptr = uc.reg_read(C.UC_ARM_REG_R0)
        v = struct.unpack("<IIIIIIIIIII", uc.mem_read(vptr, 44))
        vis_records.append((v[0], v[4], v[5], v[6], v[7]))

    mu.hook_add(U.UC_HOOK_CODE, on_reapply, begin=B.VIS_REAPPLY, end=B.VIS_REAPPLY + 1)
    mu.hook_add(U.UC_HOOK_CODE, on_vis_apply, begin=B.VIS_APPLY, end=B.VIS_APPLY + 1)

    V2S.run_inst(mu)
    # Verify VIS_SITE was patched by installer!
    assert r32(mu, B.VIS_SITE) != B.VIS_ORIG, "VIS_SITE was not patched by installer!"

    def call_vis_hook(out_id: int) -> None:
        vbuf = 0x06C27F00
        # Simulate live-view with Histogram (A=1), Grid (B=1), Peaking (C=1), UI (mode=2) all ON!
        mu.mem_write(vbuf, struct.pack("<IIIIIIIIIII", out_id, 1, 1, 0, 1, 1, 1, 2, 0, 0, 2))
        sp0 = 0x06C27E00
        mu.reg_write(C.UC_ARM_REG_SP, sp0)
        mu.reg_write(C.UC_ARM_REG_R0, vbuf)
        mu.reg_write(C.UC_ARM_REG_LR, V2S.SENTINEL | 1)
        mu.emu_start(B.VIS_HOOK_VA | 1, V2S.SENTINEL)
        assert mu.reg_read(C.UC_ARM_REG_SP) == sp0

    def scan_tick(held: int) -> tuple[int, int, int]:
        ks = V2.KEY_STATE
        # Simulate REAL hardware bug: because do_mt clears ks[0]=0, firmware sets ks[1]=held on EVERY scan!
        def on_b(uc, addr, size, ud):
            uc.mem_write(ks, struct.pack("<IIII", held, held, 0, 0))
            uc.mem_write(ks + 0x30, struct.pack("<I", 0x101))
        mu.mem_write(V2.KEY_TARGET, bytes([0x70, 0x47]))
        hk = mu.hook_add(U.UC_HOOK_CODE, on_b, begin=V2.KEY_TARGET, end=V2.KEY_TARGET + 1)
        sp0 = 0x06C28000
        mu.reg_write(C.UC_ARM_REG_SP, sp0)
        mu.reg_write(C.UC_ARM_REG_R0, ks)
        mu.reg_write(C.UC_ARM_REG_LR, V2S.SENTINEL | 1)
        mu.emu_start(B.KEY_STUB_VA | 1, V2S.SENTINEL)
        mu.hook_del(hk)
        assert mu.reg_read(C.UC_ARM_REG_SP) == sp0
        return (r32(mu, ks + 0x00), r32(mu, ks + 0x04), r32(mu, ks + 0x0C))

    # 1. Closed: VIS_HOOK must pass v[4..6] = (1, 1, 1) untouched!
    call_vis_hook(0)
    assert vis_records[-1] == (0, 1, 1, 1, 2), f"Closed vis_hook corrupted overlays: {vis_records[-1]}"

    # 2. Long-press MENU (50 scans) -> opens NOVA + triggers vis_reapply(0, 1)!
    reapply_calls.clear()
    for _ in range(50):
        k0, k1, k3 = scan_tick(0x10)
        assert (k0 | k1 | k3) & 0x10 == 0
    assert r32(mu, V2.STATE_VA + V2.S_FLAGS) & 1 == 1
    assert reapply_calls == [0, 1], f"Open must call vis_reapply(0, 1), got {reapply_calls}"
    # Release MENU
    scan_tick(0)

    # 3. While OPEN: VIS_HOOK must ZERO v[4..6] (Histogram/Level/Center/Grid/Peaking) while keeping UI=2!
    call_vis_hook(0)
    assert vis_records[-1] == (0, 0, 0, 0, 2), f"Open vis_hook failed to hide overlays: {vis_records[-1]}"
    assert r32(mu, V2.STATE_VA + B.S_VIS_HITS) == 1

    # 4. MULTI-JUMP REGRESSION TEST: hold Down (0x08) for 15 consecutive scans (150 ms human press)
    #    where firmware sets ks[1]=0x08 on EVERY scan -> S_ROW must advance by STRICTLY 1!
    for _ in range(15):
        scan_tick(0x08)
    assert r32(mu, V2.STATE_VA + V2.S_ROW) == 1, f"Multi-jump bug! Expected row=1, got {r32(mu, V2.STATE_VA + V2.S_ROW)}"
    scan_tick(0)  # release

    # 5. Enter Page 2 (Video), then press AF/AE (0x400) -> INSTANT CLOSE from deep page + vis_reapply(0, 1)!
    scan_tick(0x02)  # enter Page 2
    scan_tick(0)
    assert r32(mu, V2.STATE_VA + V2.S_PAGE) == 2
    reapply_calls.clear()
    scan_tick(0x400)  # AF/AE instant close!
    assert r32(mu, V2.STATE_VA + V2.S_FLAGS) & 1 == 0
    assert reapply_calls == [0, 1], f"Close must call vis_reapply(0, 1), got {reapply_calls}"
    assert bytes(mu.mem_read(V2S.BUFA, B.ERASE_BYTES)) == b"\x00" * B.ERASE_BYTES

    # 6. After CLOSE: VIS_HOOK must restore v[4..6] = (1, 1, 1) untouched!
    call_vis_hook(0)
    assert vis_records[-1] == (0, 1, 1, 1, 2), f"Post-close overlays not restored: {vis_records[-1]}"

    print("SIM PASS: v3.4 VIS_SITE overlay hide/restore + S_PREV_RAW 15-scan debounce + instant AF/AE close!")


if __name__ == "__main__":
    main()
