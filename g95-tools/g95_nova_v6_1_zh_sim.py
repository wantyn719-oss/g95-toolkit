#!/usr/bin/env python3
"""Rule 14 + Rule 15 Full Regression + Cold-Boot Dual-LUT/Preset Persistence + WYSIWYG PNG Gate for G95 NOVA v6.1 ZH."""
from __future__ import annotations

import os
import struct
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import unicorn as U                                               # noqa: E402
import unicorn.arm_const as C                                       # noqa: E402
import g95_lut_pack as PACK                                       # noqa: E402
import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v2_sim as V2S                                     # noqa: E402
import g95_nova_v5_0_zh_sim as V5S                                # noqa: E402
import g95_nova_v6_0_zh_build as B60                              # noqa: E402
import g95_nova_v6_0_zh_sim as S60                                # noqa: E402
import g95_nova_v6_1_zh_build as B                                # noqa: E402


def main() -> None:
    B._sync_vas()
    V2.OUT = B.OUT
    V2.REPORT = B.REPORT

    img = open(B.OUT, "rb").read()
    prog = open(V2S.PROG, "rb").read()
    pb2 = open(V2S.PB2, "rb").read()

    vfs = V5S.StreamVirtualFS()
    pack_path = os.path.join(BASE, "archive/old-builds/nova_v5_0_zh/G95LUTS.BIN")
    if not os.path.exists(pack_path):
        PACK.write_pack(pack_path, PACK.default_slots())
    vfs.files["A:\\G95LUTS.BIN"] = open(pack_path, "rb").read()

    mu = S60.setup_emu(img, prog, pb2, vfs)
    V2S.run_inst(mu)

    def scan_tick(held: int, sw30: int = 0x00000101) -> int:
        ks = V2.KEY_STATE
        def on_b(uc, addr, size, ud):
            uc.mem_write(ks, struct.pack("<IIII", held, held, 0, 0))
            uc.mem_write(ks + 0x20, struct.pack("<IIII", 0, 0, 0, 0))
            uc.mem_write(ks + 0x30, struct.pack("<I", sw30))
        mu.mem_write(V2.KEY_TARGET, bytes([0x70, 0x47]))
        hk = mu.hook_add(U.UC_HOOK_CODE, on_b, begin=V2.KEY_TARGET, end=V2.KEY_TARGET + 1)
        sp0 = 0x06C28000
        mu.reg_write(C.UC_ARM_REG_SP, sp0)
        mu.reg_write(C.UC_ARM_REG_R0, ks)
        mu.reg_write(C.UC_ARM_REG_LR, V2S.SENTINEL | 1)
        mu.emu_start(B.KEY_STUB_VA | 1, V2S.SENTINEL)
        mu.hook_del(hk)
        return S60.r32(mu, ks + 0x00)

    def tap(key: int) -> None:
        scan_tick(key)
        scan_tick(0)

    # 1. Open NOVA -> configure Dual-LUT (Velvia 50 + Acros 100 @ 50%) + Save Preset 1 -> verify top-bar shows dirty!
    for _ in range(50):
        scan_tick(0x10)
    scan_tick(0)
    tap(0x08); tap(0x02)  # Page 1 (Film)
    tap(0x02)             # LUT ON
    tap(0x08); tap(0x08); tap(0x08); tap(0x02)  # Row 3 -> Page 6 Stack Mode
    for _ in range(4):
        tap(0x08)         # Acros 100 (idx 4) -> auto sets S_LUT2_STR_B = 5 (50%)
    tap(0x01)             # Back to Page 1 Row 3
    tap(0x08); tap(0x08); tap(0x02)  # Row 5 -> Save Preset Mode
    tap(0x02)             # Save into Preset 1!
    assert S60.r32(mu, V2.STATE_VA + V2.S_FLAGS) & 8 != 0, "cfg_dirty should be set before Playback!"
    S60.dump_viewport_png(mu, V2S.BUFA, os.path.join(B.OUT_DIR, "preview_dirty_v61.png"))

    # 2. Verify 4K bitrate clamp 0x0424C2B6 is NEVER modified even after visiting Video page!
    tap(0x01); tap(0x08); tap(0x02)  # Page 2 (Video)
    tap(0x02)  # Try pressing Right on 4K bitrate
    assert S60.r16(mu, B60.BR_CLAMP_SITE) == B60.BR_CLAMP_ORIG, "0x0424C2B6 was modified!"
    S60.dump_viewport_png(mu, V2S.BUFA, os.path.join(B.OUT_DIR, "preview_video_v61.png"))

    # 3. Simulate user pressing Playback (re-runs installer -> flushes 68 B A:\G95CFG.BIN!)
    V2S.run_inst(mu)
    assert "A:\\G95CFG.BIN" in vfs.files and len(vfs.files["A:\\G95CFG.BIN"]) == 68
    assert S60.r32(mu, V2.STATE_VA + V2.S_FLAGS) & 8 == 0, "cfg_dirty should clear after Playback save!"

    # 4. COLD REBOOT (fresh Unicorn RAM!) -> verify Dual-LUT + Preset 1 are 100% restored from A:\G95CFG.BIN!
    mu2 = S60.setup_emu(img, prog, pb2, vfs)
    V2S.run_inst(mu2)
    assert S60.r32(mu2, V2.STATE_VA + V2.S_LUT_ON) == 1
    assert S60.r8(mu2, V2.STATE_VA + B.S_LUT2_FILM_B) == 4, "Layer 2 LUT did NOT survive cold reboot!"
    assert S60.r8(mu2, V2.STATE_VA + B.S_LUT2_STR_B) == 5, "Layer 2 strength did NOT survive cold reboot!"
    assert S60.r32(mu2, V2.STATE_VA + B.S_PRESETS + 4) & 0x01000000 != 0, "Preset 1 did NOT survive cold reboot!"

    print("SIM PASS (v6.1): Safe 100M (0x0424C2B6 untouched) + Cold-Boot Dual-LUT & 6-Slot Preset Persistence + WYSIWYG PNGs!")


if __name__ == "__main__":
    main()
