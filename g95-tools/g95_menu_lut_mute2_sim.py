#!/usr/bin/env python3
"""Unicorn simulation for archive/experiments/menu_lut_mute2/G95LDR.BIN (G3 gate).

Runs:
  1. Full installer in Unicorn: checks all 4 hook sites patched, cache synced,
     A:\\G95MENU.BIN written, state initialized cleanly.
  2. Real-compare key-mute simulation: executes our stub at 0x847D04C0 with a
     realistic 0x0426FCE4 bank-0 edge builder AND runs the REAL firmware
     0x0426FAB8 compare function from 03_program.bin afterwards, verifying:
       - menu closed -> d-pad passes through, real 0x0426FAB8 returns 1
       - AF/AE in playback -> opens menu, AF/AE bit not muted
       - menu open -> Up/Down step sel (no repeat on hold), Right absorbed,
         ks[0..3] d-pad bits 0x0F cleared, real 0x0426FAB8 returns 0
       - menu open + simultaneous non-nav bit (0x400) -> 0x400 preserved!
       - Left closes menu + sets wait_release -> d-pad muted while held,
         wait_release clears on release with 0 release edge, next d-pad passes!
"""
from __future__ import annotations

import os
import struct
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import unicorn as U                                               # noqa: E402
import unicorn.arm_const as C                                     # noqa: E402
import g95_addr as A                                              # noqa: E402
import g95_menu_lut_mute2_build as B                              # noqa: E402
import g95_menu_text_build as T                                   # noqa: E402
import g95_menu_text_lut_build as L                               # noqa: E402

PROG = os.path.join(BASE, "firmware/decoded/03_program.bin")
SENTINEL = 0x847EE000


def make_emu(img: bytes, prog: bytes) -> U.Uc:
    mu = U.Uc(U.UC_ARCH_ARM, U.UC_MODE_THUMB)
    # Map plugin + state + sentinel (0x847C0000..0x847F0000)
    mu.mem_map(0x847C0000, 0x30000)
    mu.mem_write(L.PLUGIN_LOAD, img)
    # Map stack
    mu.mem_map(0x06C20000, 0x10000)
    # Map key state + lowbuf (0x06258000..0x06259000, 0x0639A000..0x0639B000)
    mu.mem_map(0x06258000, 0x2000)
    mu.mem_map(0x0639A000, 0x2000)
    # Map hook target pages in program/postboot1
    pages = set()
    for addr in (B.MUTE2_SITE, B.MUTE2_TARGET, L.FUNNEL_SITE,
                 L.LIVE_HOOK, L.STILL_HOOK, L.UI_HOOK, L.EVENT_HOOK,
                 T.DCACHE_CLEAN,
                 A.program_link_to_runtime(0x0426FAB8),
                 A.program_link_to_runtime(0x04385DE8),
                 A.program_link_to_runtime(0x0437F534),
                 A.program_link_to_runtime(0x042E8268),
                 A.program_link_to_runtime(0x042E8552),
                 A.program_link_to_runtime(0x042E839E),
                 A.program_link_to_runtime(0x043C285E)):
        pages.add(addr & ~0xFFF)
    for p in sorted(pages):
        try:
            mu.mem_map(p, 0x2000)
        except Exception:
            pass
    # Load real 0x0426FAB8 (compare) from 03_program.bin
    cmp_rt = A.program_link_to_runtime(0x0426FAB8)
    mu.mem_write(cmp_rt, prog[0x0426FAB8 - 0x04000000:0x0426FB02 - 0x04000000])
    # Stub memcmp 0x04385DE8 -> return 0 (no switch/dial change in +0x30..+0x43)
    memcmp_rt = A.program_link_to_runtime(0x04385DE8)
    mu.mem_write(memcmp_rt, bytes([0x00, 0x20, 0x70, 0x47]))  # movs r0,#0; bx lr
    # Original hook words
    mu.mem_write(B.MUTE2_SITE, struct.pack("<I", B.MUTE2_ORIG))
    mu.mem_write(L.FUNNEL_SITE, struct.pack("<I", L.FUNNEL_ORIG))
    mu.mem_write(L.LIVE_HOOK, struct.pack("<I", L.LIVE_ORIG_WORD))
    mu.mem_write(L.STILL_HOOK, struct.pack("<I", L.STILL_ORIG_WORD))
    mu.mem_write(L.UI_HOOK, struct.pack("<I", L.UI_ORIG_WORD))
    mu.mem_write(L.EVENT_HOOK, struct.pack("<I", L.EVENT_ORIG_WORD))
    # Stub cache & FS calls (ARM for dcache, Thumb for FS)
    mu.mem_write(T.DCACHE_CLEAN, struct.pack("<I", 0xE12FFF1E))
    for fn in (0x0437F534, 0x042E8268, 0x042E8552, 0x042E839E, 0x043C285E):
        rt = A.program_link_to_runtime(fn)
        mu.mem_write(rt, bytes([0x00, 0x20, 0x70, 0x47]))  # movs r0,#0; bx lr
    # Helper ARM cache sync: replace CP15 ops with bx lr in Unicorn
    mu.mem_write(L.HELPER_VA, struct.pack("<I", 0xE12FFF1E))
    return mu


def run_installer(mu: U.Uc) -> None:
    mu.reg_write(C.UC_ARM_REG_SP, 0x06C28000)
    mu.reg_write(C.UC_ARM_REG_LR, SENTINEL | 1)
    mu.emu_start(L.INST_VA | 1, SENTINEL)
    assert struct.unpack("<I", mu.mem_read(L.STATE_VA + L.S_MAGIC, 4))[0] == L.STATE_MAGIC
    assert struct.unpack("<I", mu.mem_read(L.STATE_VA + L.S_INSTALL, 4))[0] == 1
    assert struct.unpack("<I", mu.mem_read(L.STATE_VA + L.S_FINST, 4))[0] == 1
    assert struct.unpack("<I", mu.mem_read(L.STATE_VA + L.S_LUTINST, 4))[0] == 1
    assert struct.unpack("<I", mu.mem_read(L.STATE_VA + L.S_STILLINST, 4))[0] == 1
    assert struct.unpack("<I", mu.mem_read(L.STATE_VA + L.S_FLAGS, 4))[0] == 2


def run_scan_and_compare(mu: U.Uc, new_held: int, play_rel: int = 0) -> tuple[tuple[int, int, int, int], int]:
    """Simulate 0x04270C3E:
      1. Copy old ks -> 0x0625839C
      2. Install a tiny 0x0426FCE4 body that computes real bank-0 held/press/rep/rel
         from old ks[0] and `new_held` (plus optional `play_rel` in word3)
      3. Execute our stub at L.STUB_VA
      4. Execute REAL firmware 0x0426FAB8(old=0x0625839C, new=0x06258348)
    """
    ks = T.KEY_STATE
    ks_old = T.KEY_STATE_PREV
    mu.mem_write(ks_old, bytes(mu.mem_read(ks, 0x54)))

    # Hook B.MUTE2_TARGET via UC_HOOK_CODE? Easier: pre-compute bank0 inside
    # a 1-instruction bx lr stub by using a hook on B.MUTE2_TARGET!
    old_held = struct.unpack("<I", mu.mem_read(ks, 4))[0]
    pressed = new_held & ~old_held
    released = (old_held & ~new_held) | play_rel

    def on_builder(uc, addr, size, user_data):
        uc.mem_write(ks, struct.pack("<IIII", new_held, pressed, 0, released))

    mu.mem_write(B.MUTE2_TARGET, bytes([0x70, 0x47]))  # bx lr
    hk = mu.hook_add(U.UC_HOOK_CODE, on_builder, begin=B.MUTE2_TARGET, end=B.MUTE2_TARGET + 1)

    sp0 = 0x06C28000
    mu.reg_write(C.UC_ARM_REG_SP, sp0)
    mu.reg_write(C.UC_ARM_REG_R0, ks)
    mu.reg_write(C.UC_ARM_REG_R1, 0x062582F4)
    mu.reg_write(C.UC_ARM_REG_R2, 0)
    mu.reg_write(C.UC_ARM_REG_LR, SENTINEL | 1)
    mu.emu_start(L.STUB_VA | 1, SENTINEL)
    mu.hook_del(hk)
    assert mu.reg_read(C.UC_ARM_REG_SP) == sp0, "SP unbalanced!"

    words = struct.unpack("<IIII", mu.mem_read(ks, 16))

    # Now run REAL firmware 0x0426FAB8(old, new)
    cmp_rt = A.program_link_to_runtime(0x0426FAB8)
    mu.reg_write(C.UC_ARM_REG_SP, sp0)
    mu.reg_write(C.UC_ARM_REG_R0, ks_old)
    mu.reg_write(C.UC_ARM_REG_R1, ks)
    mu.reg_write(C.UC_ARM_REG_LR, SENTINEL | 1)
    mu.emu_start(cmp_rt | 1, SENTINEL)
    would_publish = mu.reg_read(C.UC_ARM_REG_R0)
    return words, would_publish


def rstate(mu: U.Uc, off: int) -> int:
    return struct.unpack("<I", mu.mem_read(L.STATE_VA + off, 4))[0]


def main() -> None:
    img = open(L.OUT, "rb").read()
    prog = open(PROG, "rb").read()
    mu = make_emu(img, prog)
    run_installer(mu)
    mu.mem_write(L.GUARD_VA, struct.pack("<I", 0x600D0001))

    # 1. Menu closed: Up passes through untouched, real 0x0426FAB8 returns 1
    w, pub = run_scan_and_compare(mu, 0x04)
    assert w == (0x04, 0x04, 0, 0) and pub == 1, (w, pub)
    w, pub = run_scan_and_compare(mu, 0x00)
    assert w == (0x00, 0x00, 0, 0x04) and pub == 1, (w, pub)

    # 2. AF/AE in playback opens menu (bit0 set); AF/AE itself not muted
    w, pub = run_scan_and_compare(mu, 0x400)
    assert rstate(mu, L.S_FLAGS) == 3 and rstate(mu, L.S_OPEN) == 1
    assert w[0] == 0x400 and w[1] == 0x400 and pub == 1
    run_scan_and_compare(mu, 0x000)

    # 3. Menu open: Down -> sel 0->1, ks[0..3] d-pad cleared, 0x0426FAB8 == 0!
    w, pub = run_scan_and_compare(mu, 0x08)
    assert rstate(mu, L.S_SEL) == 1
    assert w == (0, 0, 0, 0) and pub == 0, (w, pub)

    # 4. Holding Down on 2nd scan -> sel stays 1 (no double step), still muted
    w, pub = run_scan_and_compare(mu, 0x08)
    assert rstate(mu, L.S_SEL) == 1
    assert w == (0, 0, 0, 0) and pub == 0

    # 5. Releasing Down -> sel stays 1, 0 release edge, 0x0426FAB8 == 0
    w, pub = run_scan_and_compare(mu, 0x00)
    assert rstate(mu, L.S_SEL) == 1
    assert w == (0, 0, 0, 0) and pub == 0

    # 6. Simultaneous Up (0x04) + AF/AE (0x400) -> sel 1->0, 0x04 muted, 0x400 kept!
    w, pub = run_scan_and_compare(mu, 0x404)
    assert rstate(mu, L.S_SEL) == 0
    assert w[0] == 0x400 and w[1] == 0x400 and (w[0] & 0x0F) == 0 and pub == 1
    run_scan_and_compare(mu, 0x000)

    # 7. Right (0x02) -> absorbed, sel unchanged, 0x0426FAB8 == 0
    w, pub = run_scan_and_compare(mu, 0x02)
    assert rstate(mu, L.S_SEL) == 0
    assert w == (0, 0, 0, 0) and pub == 0
    run_scan_and_compare(mu, 0x00)

    # 8. Left (0x01) -> closes menu, sets wait_release (bit2), clears guard, muted!
    w, pub = run_scan_and_compare(mu, 0x01)
    assert rstate(mu, L.S_FLAGS) == 6  # bit1 playback | bit2 wait_release
    assert rstate(mu, L.S_CLOSE) == 1
    assert struct.unpack("<I", mu.mem_read(L.GUARD_VA, 4))[0] == 0
    assert w == (0, 0, 0, 0) and pub == 0

    # 9. Still holding Left -> wait_release stays active, still muted!
    w, pub = run_scan_and_compare(mu, 0x01)
    assert rstate(mu, L.S_FLAGS) == 6
    assert w == (0, 0, 0, 0) and pub == 0

    # 10. Release Left -> wait_release clears to 0, ZERO release edge!
    w, pub = run_scan_and_compare(mu, 0x00)
    assert rstate(mu, L.S_FLAGS) == 2
    assert w == (0, 0, 0, 0) and pub == 0

    # 11. After wait_release cleared, Up passes through to camera normally!
    w, pub = run_scan_and_compare(mu, 0x04)
    assert w == (0x04, 0x04, 0, 0) and pub == 1

    print("SIM PASS: all 11 scenarios verified with REAL firmware 0x0426FAB8!",
          f"muted_scans={rstate(mu, L.S_HOLD)}")


if __name__ == "__main__":
    main()
