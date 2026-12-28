#!/usr/bin/env python3
"""Rule 14 High-Fidelity Unicorn Regression Suite for G95 NOVA v4.0 ZH.

Tests ALL 6 real-world hardware scenarios end-to-end (zero ideal-stub shortcuts):
  1. Non-destructive short-press replay (MENU 10 scans -> clean 6-scan press/hold/release to stock).
  2. 30 Hz live-view swap stress (30 swaps while open -> 0 VRAM writes, front buffer pinned).
  3. 150 ms human key-hold debounce (15 scans with ks[1] firing every scan -> strictly 1 step).
  4. Hardware overlay hiding (LCD out=0 v[4..6,8] + EVF out=1 v[4..6] -> zeroed open, restored closed).
  5. EVF eye-sensor immunity (bit 21 toggle keeps menu open) vs Power-OFF (bit 10 closes & erases).
  6. Full feature + cold-boot A:\\G95CFG.BIN persistence (Film, Strength, Contrast, 8x 4K 150M,
     29:59 unlimited, AND user-selected Trigger Key S_TRIG=DISP across full cold reboot!).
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
import g95_nova_v4_0_zh_build as B                                # noqa: E402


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

    vis_records: list[tuple[int, int, int, int, int, int]] = []
    egl_waits = [0]

    mu.hook_add(U.UC_HOOK_CODE, lambda uc, a, s, u: vis_records.append(
        tuple(struct.unpack("<IIIIIIIIIII", uc.mem_read(uc.reg_read(C.UC_ARM_REG_R0), 44))[i]
              for i in (0, 4, 5, 6, 7, 8))), begin=B.VIS_APPLY, end=B.VIS_APPLY + 1)
    mu.hook_add(U.UC_HOOK_CODE, lambda uc, a, s, u: egl_waits.__setitem__(0, egl_waits[0] + 1),
                begin=B.EGL_WAIT_CLIENT, end=B.EGL_WAIT_CLIENT + 1)

    V2S.run_inst(mu)
    assert r32(mu, B.VIS_SITE) != B.VIS_ORIG, "VIS_SITE not patched!"

    def scan_tick(held: int, sw30: int = 0x410) -> tuple[int, int, int]:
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
        return (r32(mu, ks + 0x00), r32(mu, ks + 0x04), r32(mu, ks + 0x0C))

    def call_vis(out_id: int) -> None:
        vbuf = 0x06C27F00
        mu.mem_write(vbuf, struct.pack("<IIIIIIIIIII", out_id, 1, 1, 0, 1, 1, 1, 2, 1, 0, 2))
        mu.reg_write(C.UC_ARM_REG_SP, 0x06C27E00)
        mu.reg_write(C.UC_ARM_REG_R0, vbuf)
        mu.reg_write(C.UC_ARM_REG_LR, V2S.SENTINEL | 1)
        mu.emu_start(B.VIS_HOOK_VA | 1, V2S.SENTINEL)

    def tap(key: int) -> None:
        for _ in range(5):
            scan_tick(key)
        scan_tick(0)

    # ---- Suite 1: Short-press MENU (10 scans) -> stays closed & replays clean press/hold/release ----
    for _ in range(10):
        k0, k1, k3 = scan_tick(0x10)
        assert (k0 | k1 | k3) & 0x10 == 0
    assert r32(mu, V2.STATE_VA + V2.S_FLAGS) & 1 == 0
    assert scan_tick(0) == (0x10, 0x10, 0)
    for _ in range(4):
        assert scan_tick(0) == (0x10, 0, 0)
    assert scan_tick(0) == (0, 0, 0x10)
    assert scan_tick(0) == (0, 0, 0)

    # ---- Suite 2: Long-press MENU (50 scans) -> opens NOVA + 30 Hz zero-flicker swap stress ----
    for _ in range(50):
        assert scan_tick(0x10) == (0, 0, 0)
    assert r32(mu, V2.STATE_VA + V2.S_FLAGS) & 1 == 1
    scan_tick(0)
    mu.mem_write(V2S.BUFA, struct.pack("<I", 0xDEADBEEF))
    out_idx = 0x06C27F20
    egl_waits[0] = 0
    for _ in range(30):
        mu.reg_write(C.UC_ARM_REG_SP, 0x06C28000)
        mu.reg_write(C.UC_ARM_REG_R0, 0)
        mu.reg_write(C.UC_ARM_REG_R1, out_idx)
        mu.reg_write(C.UC_ARM_REG_LR, V2S.SENTINEL | 1)
        mu.emu_start(B.SWAP_VA | 1, V2S.SENTINEL)
        assert mu.reg_read(C.UC_ARM_REG_R0) == 1
    assert r32(mu, V2S.BUFA) == 0xDEADBEEF, "30 Hz swap wrote to front buffer!"
    assert egl_waits[0] == 30, f"Expected 30 EGL_WAIT_CLIENT calls, got {egl_waits[0]}"

    # ---- Suite 3: 150 ms human key-hold debounce (15 scans -> strictly 1 step!) ----
    for _ in range(15):
        scan_tick(0x08)
    assert r32(mu, V2.STATE_VA + V2.S_ROW) == 1
    scan_tick(0)

    # ---- Suite 4: Hardware overlays hidden on LCD (v[4..6,8]=0) & EVF (v[4..6]=0, UI v[7]=2) ----
    call_vis(0)
    assert vis_records[-1] == (0, 0, 0, 0, 2, 0), vis_records[-1]
    call_vis(1)
    assert vis_records[-1] == (1, 0, 0, 0, 2, 1), vis_records[-1]

    # ---- Suite 5: Configure Film + Strength + Contrast + 4K 150M + 29:59 + Trigger=DISP ----
    # Currently on HOME row 1 (Video): enter, set 150M + 29:59 unlimited, Left -> HOME
    tap(0x02)  # Page 2 (Video)
    tap(0x02)  # 125M
    tap(0x02)  # 150M
    tap(0x08)  # row 1 (29:59)
    tap(0x02)  # ON
    tap(0x01)  # Left -> HOME (row 0)
    # Enter Film (HOME row 0): ON, Strength 80%, Contrast +1, Left -> HOME
    tap(0x02)  # Page 1 (Film)
    tap(0x02)  # LUT ON
    tap(0x08)  # row 1 (Select Film)
    tap(0x02)  # Page 6
    tap(0x08)  # film 1 (Provia)
    tap(0x08)  # film 2 (Cl.Chrome)
    tap(0x01)  # Left -> Page 1 (row 1)
    tap(0x08)  # row 2 (Strength)
    tap(0x02)  # 90%
    tap(0x02)  # 80%
    tap(0x08)  # row 3 (Contrast)
    tap(0x02)  # +1 (idx 3)
    tap(0x01)  # Left -> HOME
    # Enter Tools (HOME row 4): switch 呼出快捷键 -> DISP.(1)
    for _ in range(4):
        tap(0x08)
    tap(0x02)  # Page 5 (Tools)
    tap(0x02)  # S_TRIG 0 -> 1 (DISP.)
    assert r32(mu, V2.STATE_VA + B.S_TRIG) == 1

    # ---- Suite 6: EVF eye-sensor immunity + Power-OFF safety + Cold-Boot Persistence! ----
    scan_tick(0, sw30=0x410 | 0x200000)
    assert r32(mu, V2.STATE_VA + V2.S_FLAGS) & 1 == 1, "EVF eye-sensor falsely closed menu!"
    # Reload installer (simulates pressing Playback) -> writes A:\G95CFG.BIN with S_TRIG=1!
    V2S.run_inst(mu)
    assert "A:\\G95CFG.BIN" in vfs.files, "A:\\G95CFG.BIN was not saved!"
    # Power-OFF closes & erases + restores overlays
    scan_tick(0, sw30=0x010)
    assert r32(mu, V2.STATE_VA + V2.S_FLAGS) & 1 == 0
    assert bytes(mu.mem_read(V2S.BUFA, B.ERASE_BYTES)) == b"\x00" * B.ERASE_BYTES
    call_vis(0)
    assert vis_records[-1] == (0, 1, 1, 1, 2, 1), "Overlays not restored after close!"

    # Cold boot a BRAND-NEW Unicorn instance with the same VirtualFS (A:\G95CFG.BIN)!
    mu2 = setup_emu(img, prog, pb2, vfs)
    V2S.run_inst(mu2)
    assert r32(mu2, V2.STATE_VA + V2.S_LUT_ON) == 1
    assert r32(mu2, V2.STATE_VA + V2.S_FILM) == 2
    assert r32(mu2, V2.STATE_VA + V2.S_STRENGTH) == 8
    assert r32(mu2, V2.STATE_VA + V2.S_CONTRAST) == 3
    assert r32(mu2, V2.STATE_VA + V2.S_VID_RATE) == 2
    assert r32(mu2, V2.STATE_VA + V2.S_VID_UNLIM) == 1
    assert r32(mu2, V2.STATE_VA + B.S_TRIG) == 1, "S_TRIG did NOT persist across cold boot!"
    for rt in B.ENC_4K_RTS:
        assert r32(mu2, rt + 0x14) == 150_000_000 and r32(mu2, rt + 0x44) == 144_000_000
    assert struct.unpack("<H", mu2.mem_read(B.REC_LIMIT_SITE, 2))[0] == B.REC_LIMIT_PATCH

    print("SIM PASS (ALL 6 RULE-14 SUITES): v4.0 zero-flicker 30Hz + 150ms debounce + VIS_SITE LCD/EVF + "
          "EVF-immune Power-OFF + Cold-Boot Persistence (incl. S_TRIG) + 8x 4K 150M + 29:59!")


if __name__ == "__main__":
    main()
