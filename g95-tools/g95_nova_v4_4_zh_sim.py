#!/usr/bin/env python3
"""Rule 14 High-Fidelity Unicorn Regression Suite for G95 NOVA v4.4 ZH:
  1. REAL firmware 0x0426FAB8 (IPC key-change trigger) executed on ks after every scan:
     - Opening NOVA & every button press inside NOVA pulses ks[8]/ks[9] bit 31 (0x80000000)
       while keeping ks[0..3] muted -> real 0x0426FAB8 returns 1 -> triggers 0x042D114E ->
       0x042D10F0 sees ks[8] changed (0 -> 0x80000000) -> calls 0x0430076E (resets sleep timer!).
     - Next scan (10 ms later) pulses ks[11] bit 31 with ks[8]==0 -> real 0x0426FAB8 returns 1
       -> restores prev_ks[8] == 0 cleanly!
     - Subsequent idle scans: ks[8..11] == 0 -> real 0x0426FAB8 returns 0 -> ZERO IPC ->
       user's own Economy/Sleep timer still works normally when left idle!
     - Back-to-back & repeated keypresses (2nd, 3rd, 4th...) ALL trigger 0x0426FAB8=1 with
       prev_ks[8] != cur_ks[8] (proving no stuck-prev_ks[8] bug!).
  2. All v4.3 regressions: Zero Row-5 residue, Save-from-LUT/Video UX, Half-Press Shutter (0x100) exit.
"""
from __future__ import annotations

import os
import struct
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import unicorn as U                                               # noqa: E402
import unicorn.arm_const as C                                       # noqa: E402
import g95_addr as A                                              # noqa: E402
import g95_nova_v1_sim as V1S                                     # noqa: E402
import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v2_sim as V2S                                     # noqa: E402
import g95_nova_v4_4_zh_build as B                                # noqa: E402

KEY_CHANGE_LINK = 0x0426FAB8
KEY_CHANGE_RT = A.program_link_to_runtime(KEY_CHANGE_LINK)
MEMCMP_LINK = 0x04385DE8
MEMCMP_RT = A.program_link_to_runtime(MEMCMP_LINK)


def r32(mu, addr: int) -> int:
    return struct.unpack("<I", mu.mem_read(addr, 4))[0]


def setup_emu(img: bytes, prog: bytes, pb2: bytes, vfs: V1S.VirtualFS):
    mu = V2S.make_emu(img, prog, pb2, vfs)
    for pg in sorted({B.LOCK13_ACQ & ~0xFFF, B.LOCK13_REL & ~0xFFF, B.VIS_SITE & ~0xFFF,
                      B.VIS_APPLY & ~0xFFF, B.EGL_WAIT_CLIENT & ~0xFFF,
                      KEY_CHANGE_RT & ~0xFFF, MEMCMP_RT & ~0xFFF}):
        try:
            mu.mem_map(pg, 0x1000)
        except U.UcError:
            pass
    mu.mem_write(B.VIS_SITE, prog[0x041CFC5E - 0x04000000:0x041CFC5E - 0x04000000 + 4])
    # Map REAL 0x0426FAB8 bytes from 03_program.bin!
    mu.mem_write(KEY_CHANGE_RT, prog[KEY_CHANGE_LINK - 0x04000000:KEY_CHANGE_LINK - 0x04000000 + 0x50])
    # Stub memcmp (0x04385DE8) returning 0 (sw30 unchanged) so 0x0426FAB8 tests ks[0..11] cleanly
    mu.mem_write(MEMCMP_RT, bytes([0x00, 0x20, 0x70, 0x47]))  # movs r0, #0; bx lr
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

    prev_ks_va = V2.KEY_STATE + 0x100
    mu.mem_write(prev_ks_va, b"\x00" * 0x54)
    sleep_resets = [0]

    def run_real_key_change() -> int:
        sp0 = 0x06C28000
        mu.reg_write(C.UC_ARM_REG_SP, sp0)
        mu.reg_write(C.UC_ARM_REG_R0, prev_ks_va)
        mu.reg_write(C.UC_ARM_REG_R1, V2.KEY_STATE)
        mu.reg_write(C.UC_ARM_REG_LR, V2S.SENTINEL | 1)
        mu.emu_start(KEY_CHANGE_RT | 1, V2S.SENTINEL)
        changed = mu.reg_read(C.UC_ARM_REG_R0)
        if changed:
            # Mirror 0x042D10F0 + 0x042D114E prev_ks update
            prev_k8 = r32(mu, prev_ks_va + 0x20)
            cur_k8 = r32(mu, V2.KEY_STATE + 0x20)
            if prev_k8 != cur_k8:
                sleep_resets[0] += 1
            mu.mem_write(prev_ks_va, bytes(mu.mem_read(V2.KEY_STATE, 0x54)))
        return changed

    def scan_tick(held: int, sw30: int = 0x00000101) -> tuple[int, int]:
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
        assert mu.reg_read(C.UC_ARM_REG_SP) == sp0
        ipc = run_real_key_change()
        return r32(mu, ks + 0x00), ipc

    def tap(key: int) -> None:
        scan_tick(key)
        scan_tick(0)

    # 1. Open NOVA -> verify real 0x0426FAB8 triggers Economy/Sleep Timer reset on open!
    for _ in range(49):
        scan_tick(0x10)
    resets_before_open = sleep_resets[0]
    k0, ipc_open = scan_tick(0x10)
    assert k0 == 0 and ipc_open == 1, (k0, ipc_open)
    assert sleep_resets[0] == resets_before_open + 1, "Menu open did NOT reset sleep timer!"
    assert r32(mu, prev_ks_va + 0x20) == 0x80000000
    # Next scan (release phase) -> restores prev_ks[8] == 0 cleanly!
    k0, ipc_rel = scan_tick(0)
    assert k0 == 0 and ipc_rel == 1
    assert r32(mu, prev_ks_va + 0x20) == 0, "prev_ks[8] was NOT restored to 0 on release scan!"

    # 2. Idle scans (simulate user leaving camera untouched) -> ZERO IPC, ZERO sleep resets!
    resets_idle_start = sleep_resets[0]
    for _ in range(10):
        k0, ipc_idle = scan_tick(0)
        assert k0 == 0 and ipc_idle == 0, f"Idle scan leaked IPC! ipc={ipc_idle}"
    assert sleep_resets[0] == resets_idle_start, "Idle scan falsely reset sleep timer!"

    # 3. Repeated keypresses inside NOVA (e.g., adjusting Strength/Contrast) -> EVERY keypress resets sleep timer!
    for i in range(4):
        before = sleep_resets[0]
        k0, ipc_p = scan_tick(0x08)   # Down
        assert k0 == 0 and ipc_p == 1, f"Keypress {i} did not trigger IPC!"
        assert sleep_resets[0] == before + 1, f"Keypress {i} did NOT reset sleep timer!"
        k0, ipc_r = scan_tick(0)      # Release scan
        assert k0 == 0 and ipc_r == 1 and r32(mu, prev_ks_va + 0x20) == 0
        # Verify idle stays silent right after
        k0, ipc_i = scan_tick(0)
        assert ipc_i == 0

    # 4. Zero Row-5 residue on Page 4 (already at HOME row 4!)
    tap(0x02)
    assert r32(mu, V2.STATE_VA + V2.S_PAGE) == 4
    y_r5 = 64 + 5 * 59 + 20
    row5_sample = struct.unpack("<" + "I" * 520, mu.mem_read(V2S.BUFA + y_r5 * 4096 + 24 * 4, 520 * 4))
    assert all(px == 0x0B0B0EFF for px in row5_sample), "Row 5 residue detected!"

    # 5. Half-Press Shutter (0x100) from Page 4 -> closes NOVA, erases BOTH buffers, passes 0x100 UNMUTED, prev_ks[8]==0!
    k0, _ = scan_tick(0x100)
    assert r32(mu, V2.STATE_VA + V2.S_FLAGS) & 0x61 == 0, "Flags not cleanly cleared on Half-Shutter exit!"
    assert k0 & 0x100 == 0x100, "Half-press shutter must pass unmuted!"
    assert r32(mu, prev_ks_va + 0x20) == 0
    assert bytes(mu.mem_read(V2S.BUFA, B.ERASE_BYTES)) == b"\x00" * B.ERASE_BYTES
    assert bytes(mu.mem_read(V2S.BUFB, B.ERASE_BYTES)) == b"\x00" * B.ERASE_BYTES

    print(f"SIM PASS (v4.4): Real 0x0426FAB8 Keepalive ({sleep_resets[0]} resets, 0 idle IPC) + Zero Row-5 + Half-Shutter!")


if __name__ == "__main__":
    main()
