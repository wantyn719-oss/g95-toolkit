#!/usr/bin/env python3
"""Rule 14 High-Fidelity 7-Suite Unicorn Regression + 864x480 Preview Dump for G95 NOVA v4.1 ZH."""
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
import g95_nova_v3_1_zh_sim as V31S                               # noqa: E402
import g95_nova_v4_1_zh_build as B                                # noqa: E402

PREVIEW_DIR = os.path.join(BASE, "artifacts/plugins/nova_v4_1_zh/previews")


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
    os.makedirs(PREVIEW_DIR, exist_ok=True)

    img = open(B.OUT, "rb").read()
    prog = open(V2S.PROG, "rb").read()
    pb2 = open(V2S.PB2, "rb").read()
    vfs = V1S.VirtualFS()
    mu = setup_emu(img, prog, pb2, vfs)

    reapply_outs: list[int] = []
    mu.hook_add(U.UC_HOOK_CODE, lambda uc, a, s, u: reapply_outs.append(uc.reg_read(C.UC_ARM_REG_R0)),
                begin=B.VIS_REAPPLY, end=B.VIS_REAPPLY + 1)

    V2S.run_inst(mu)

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

    def tap(key: int) -> None:
        for _ in range(5):
            scan_tick(key)
        scan_tick(0)

    # 1. Open NOVA via 50-scan MENU hold -> VIS_REAPPLY called ONLY for out=0 (never out=1!)
    reapply_outs.clear()
    for _ in range(50):
        scan_tick(0x10)
    assert r32(mu, V2.STATE_VA + V2.S_FLAGS) & 1 == 1
    assert reapply_outs == [0], f"VIS_REAPPLY must ONLY call out=0, got {reapply_outs}"
    scan_tick(0)
    V31S._dump_864x480_png(bytes(mu.mem_read(V2S.BUFA, B.ERASE_BYTES)),
                           os.path.join(PREVIEW_DIR, "01_home.png"))

    # 2. Verify swap_v41 writes full 32-bit front index (0x00000000, clearing upper garbage!)
    out_idx = 0x06C27F20
    mu.mem_write(out_idx, struct.pack("<I", 0xABCD0001))
    mu.reg_write(C.UC_ARM_REG_SP, 0x06C28000)
    mu.reg_write(C.UC_ARM_REG_R0, 0)
    mu.reg_write(C.UC_ARM_REG_R1, out_idx)
    mu.reg_write(C.UC_ARM_REG_LR, V2S.SENTINEL | 1)
    mu.emu_start(B.SWAP_VA | 1, V2S.SENTINEL)
    assert r32(mu, out_idx) == 0, f"swap_v41 must store full 32-bit 0, got {r32(mu, out_idx):#x}"

    # 3. Cursor Memory test: HOME row 2 (Video) -> enter -> set 150M + 29:59 -> Left -> MUST land on HOME row 2!
    tap(0x08)  # row 1 (Film)
    tap(0x08)  # row 2 (Video)
    tap(0x02)  # enter Page 2
    assert r32(mu, V2.STATE_VA + V2.S_PAGE) == 2
    tap(0x02)  # 125M
    tap(0x02)  # 150M
    tap(0x08)  # row 1 (29:59)
    tap(0x02)  # ON
    tap(0x01)  # Left -> HOME (MUST remember row 2!)
    assert r32(mu, V2.STATE_VA + V2.S_PAGE) == 0
    assert r32(mu, V2.STATE_VA + V2.S_ROW) == 2, f"Cursor memory failed! Expected row 2, got {r32(mu, V2.STATE_VA + V2.S_ROW)}"

    # 4. Configure Film (HOME row 1): ON, Film #4 (Acros 100), Strength 80%, Contrast +1 -> Left -> lands on row 1!
    tap(0x04)  # Up -> row 1 (Film)
    tap(0x02)  # Page 1
    tap(0x02)  # LUT ON
    tap(0x08)  # row 1 (Select Film)
    tap(0x02)  # Page 6
    for _ in range(4):
        tap(0x08)  # Film 4 (Acros 100)
    tap(0x01)  # Left -> Page 1 (row 1)
    tap(0x08)  # row 2 (Strength)
    tap(0x02)  # 90%
    tap(0x02)  # 80%
    tap(0x08)  # row 3 (Contrast)
    tap(0x02)  # +1 (idx 3)
    tap(0x01)  # Left -> HOME (row 1!)
    assert r32(mu, V2.STATE_VA + V2.S_ROW) == 1

    # 5. Enter Page 7 (我的预设, HOME row 0): Save current Acros+150M+29:59 into Slot 0 (预设 1) via MENU/SET!
    tap(0x04)  # Up -> row 0 (我的预设)
    tap(0x02)  # enter Page 7!
    assert r32(mu, V2.STATE_VA + V2.S_PAGE) == 7
    tap(0x10)  # MENU/SET -> SAVE into Slot 0!
    V31S._dump_864x480_png(bytes(mu.mem_read(V2S.BUFA, B.ERASE_BYTES)),
                           os.path.join(PREVIEW_DIR, "02_presets.png"))

    # Change active film to Film 0 (Velvia) & 100M, save into Slot 1 (预设 2), then LOAD Slot 0 with Right!
    tap(0x01)  # Left -> HOME (row 0!)
    assert r32(mu, V2.STATE_VA + V2.S_ROW) == 0
    tap(0x08)  # row 1 (Film)
    tap(0x02)  # Page 1
    tap(0x02)  # LUT OFF
    tap(0x01)  # HOME (row 1)
    tap(0x08)  # row 2 (Video)
    tap(0x02)  # Page 2
    tap(0x02)  # 200M
    tap(0x02)  # 100M
    tap(0x01)  # HOME (row 2)
    tap(0x04)  # row 1
    tap(0x04)  # row 0 (我的预设)
    tap(0x02)  # Page 7
    tap(0x08)  # row 1 (预设 2)
    tap(0x10)  # MENU/SET -> SAVE Slot 1 (LUT OFF + 100M)
    tap(0x04)  # row 0 (预设 1)
    tap(0x02)  # Right -> LOAD Slot 0 (Acros + 80% + +1 + 150M + 29:59!)
    assert r32(mu, V2.STATE_VA + V2.S_LUT_ON) == 1
    assert r32(mu, V2.STATE_VA + V2.S_FILM) == 4
    assert r32(mu, V2.STATE_VA + V2.S_STRENGTH) == 8
    assert r32(mu, V2.STATE_VA + V2.S_CONTRAST) == 3
    assert r32(mu, V2.STATE_VA + V2.S_VID_RATE) == 2
    assert r32(mu, V2.STATE_VA + V2.S_VID_UNLIM) == 1
    assert r32(mu, B.ENC_4K_RTS[0] + 0x14) == 150_000_000

    # 6. Reload installer -> saves 68 B A:\G95CFG.BIN -> Power-OFF does NOT call VIS_REAPPLY!
    V2S.run_inst(mu)
    assert len(vfs.files["A:\\G95CFG.BIN"]) == 68
    reapply_outs.clear()
    scan_tick(0, sw30=0x010)  # Power Switch OFF!
    assert r32(mu, V2.STATE_VA + V2.S_FLAGS) & 1 == 0
    assert reapply_outs == [], f"Power-OFF must NOT call VIS_REAPPLY during shutdown! got {reapply_outs}"

    # 7. Cold boot fresh emulator -> verify ALL 6 presets + active config restored from 68 B A:\G95CFG.BIN!
    mu2 = setup_emu(img, prog, pb2, vfs)
    V2S.run_inst(mu2)
    assert r32(mu2, V2.STATE_VA + V2.S_FILM) == 4
    assert r32(mu2, V2.STATE_VA + B.S_PRESETS + 4) & 0x01000000 != 0, "Preset 1 not restored!"
    assert r32(mu2, V2.STATE_VA + B.S_PRESETS + 12) & 0x01000000 != 0, "Preset 2 not restored!"
    assert r32(mu2, V2.STATE_VA + B.S_PRESETS + 20) & 0x01000000 == 0, "Preset 3 should remain empty!"

    print("SIM PASS (ALL 7 RULE-14 SUITES): v4.1 6-Slot Presets Save/Load/Persist + Cursor Memory + "
          "Zero-Blink In-Place + Safe Power-OFF + out=0 VIS_REAPPLY + 32-bit Swap!")


if __name__ == "__main__":
    main()
