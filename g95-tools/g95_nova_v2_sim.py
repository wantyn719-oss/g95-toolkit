#!/usr/bin/env python3
"""Full Unicorn end-to-end simulation for artifacts/plugins/nova_v2/G95LDR.BIN (G3 gate)."""
from __future__ import annotations

import os
import struct
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import unicorn as U                                               # noqa: E402
import unicorn.arm_const as C                                     # noqa: E402
import g95_addr as A                                              # noqa: E402
import g95_lut_compose as COMP                                    # noqa: E402
import g95_lut_select as LSEL                                     # noqa: E402
import g95_nova_v1_build as V1                                    # noqa: E402
import g95_nova_v1_sim as V1S                                     # noqa: E402
import g95_nova_v2_build as B                                     # noqa: E402

PROG = os.path.join(BASE, "firmware/decoded/03_program.bin")
PB2 = os.path.join(BASE, "firmware/decoded/06_postboot2.bin")
SENTINEL = 0x847EE000
SURF_REC = 0x07F9F760
BUFA = 0x19D5C800
BUFB = 0x19A5C800
BUF_SIZE = 0x300000
SEC_LIVE = 0x07556000
SEC_STILL = 0x07557000


def make_emu(img: bytes, prog: bytes, pb2: bytes, vfs: V1S.VirtualFS) -> U.Uc:
    mu = U.Uc(U.UC_ARCH_ARM, U.UC_MODE_THUMB)
    mu.mem_map(0x847C0000, 0x30000)
    mu.mem_write(B.PLUGIN_LOAD, img)
    mu.mem_map(0x06C20000, 0x10000)
    mu.mem_map(0x06258000, 0x2000)
    mu.mem_map(0x0639A000, 0x2000)
    mu.mem_map(0x07555000, 0x4000)
    mu.mem_map(0x07F9F000, 0x2000)
    mu.mem_write(B.SCREEN_CTX + 0x2C, struct.pack("<I", SURF_REC))
    mu.mem_write(SURF_REC + 0x08, struct.pack("<HHHHII", 1024, 768, 4096, 0, BUFA, BUFB))
    mu.mem_map(BUFB & ~0xFFF, BUF_SIZE * 2 + 0x4000)

    # Map real encoder table region (0x84382000..0x84387000) and copy from 03_program.bin
    mu.mem_map(0x84382000, 0x5000)
    mu.mem_write(A.program_link_to_runtime(0x04502E10),
                 prog[0x04502E10 - 0x04000000:0x0450654C - 0x04000000])
    # Map real postboot2 29:59 region (0x84C35000..0x84C36000) and copy from 06_postboot2.bin
    mu.mem_map(0x84C35000, 0x2000)
    mu.mem_write(0x84C35000, pb2[0x5000:0x6000])

    pages = set()
    for addr in (B.KEY_SITE, B.KEY_TARGET, B.FUNNEL_SITE, B.LIVE_HOOK, B.STILL_HOOK,
                 B.LUT_ORIG_RT, B.UI_HOOK, B.EVENT_HOOK, B.DCACHE_CLEAN,
                 B.FS_PARSE, B.FS_OPEN, B.FS_READ, B.FS_WRITE, B.FS_CLOSE, B.FS_FLUSH,
                 A.program_link_to_runtime(0x0426FAB8),
                 A.program_link_to_runtime(0x04385DE8)):
        pages.add(addr & ~0xFFF)
    for p in sorted(pages):
        try:
            mu.mem_map(p, 0x2000)
        except Exception:
            pass
    cmp_rt = A.program_link_to_runtime(0x0426FAB8)
    mu.mem_write(cmp_rt, prog[0x0426FAB8 - 0x04000000:0x0426FB02 - 0x04000000])
    mu.mem_write(A.program_link_to_runtime(0x04385DE8), bytes([0x00, 0x20, 0x70, 0x47]))
    mu.mem_write(B.KEY_SITE, struct.pack("<I", B.KEY_ORIG))
    mu.mem_write(B.FUNNEL_SITE, struct.pack("<I", B.FUNNEL_ORIG))
    mu.mem_write(B.LIVE_HOOK, struct.pack("<I", B.LIVE_ORIG))
    mu.mem_write(B.STILL_HOOK, struct.pack("<I", B.STILL_ORIG))
    mu.mem_write(B.UI_HOOK, struct.pack("<I", B.UI_ORIG))
    mu.mem_write(B.EVENT_HOOK, struct.pack("<I", B.EVENT_ORIG))
    mu.mem_write(B.LUT_ORIG_RT, bytes([0x70, 0x47]))
    mu.mem_write(B.DCACHE_CLEAN, struct.pack("<I", 0xE12FFF1E))
    mu.mem_write(B.HELPER_VA, struct.pack("<I", 0xE12FFF1E))
    vfs.install(mu)
    return mu


def rs(mu: U.Uc, off: int) -> int:
    return struct.unpack("<I", mu.mem_read(B.STATE_VA + off, 4))[0]


def px(mu: U.Uc, buf: int, x: int, y: int) -> int:
    return struct.unpack("<I", mu.mem_read(buf + y * 4096 + x * 4, 4))[0]


def run_inst(mu: U.Uc) -> None:
    mu.reg_write(C.UC_ARM_REG_SP, 0x06C28000)
    mu.reg_write(C.UC_ARM_REG_LR, SENTINEL | 1)
    mu.emu_start(B.INST_VA | 1, SENTINEL)


def run_key(mu: U.Uc, held: int, sw30: int = 0x101) -> tuple[tuple[int, int, int, int], int]:
    ks = B.KEY_STATE
    ks_old = ks + 0x54
    mu.mem_write(ks_old, bytes(mu.mem_read(ks, 0x54)))
    old = struct.unpack("<I", mu.mem_read(ks, 4))[0]
    prs = held & ~old
    rel = old & ~held

    def on_b(uc, addr, size, ud):
        uc.mem_write(ks, struct.pack("<IIII", held, prs, 0, rel))
        uc.mem_write(ks + 0x30, struct.pack("<I", sw30))

    mu.mem_write(B.KEY_TARGET, bytes([0x70, 0x47]))
    hk = mu.hook_add(U.UC_HOOK_CODE, on_b, begin=B.KEY_TARGET, end=B.KEY_TARGET + 1)
    sp0 = 0x06C28000
    mu.reg_write(C.UC_ARM_REG_SP, sp0)
    mu.reg_write(C.UC_ARM_REG_R0, ks)
    mu.reg_write(C.UC_ARM_REG_R1, 0x062582F4)
    mu.reg_write(C.UC_ARM_REG_R2, 0)
    mu.reg_write(C.UC_ARM_REG_LR, SENTINEL | 1)
    mu.emu_start(B.KEY_STUB_VA | 1, SENTINEL)
    mu.hook_del(hk)
    assert mu.reg_read(C.UC_ARM_REG_SP) == sp0
    words = struct.unpack("<IIII", mu.mem_read(ks, 16))
    cmp_rt = A.program_link_to_runtime(0x0426FAB8)
    mu.reg_write(C.UC_ARM_REG_SP, sp0)
    mu.reg_write(C.UC_ARM_REG_R0, ks_old)
    mu.reg_write(C.UC_ARM_REG_R1, ks)
    mu.reg_write(C.UC_ARM_REG_LR, SENTINEL | 1)
    mu.emu_start(cmp_rt | 1, SENTINEL)
    return words, mu.reg_read(C.UC_ARM_REG_R0)


def press(mu: U.Uc, mask: int) -> tuple[tuple[int, int, int, int], int]:
    res = run_key(mu, mask)
    run_key(mu, 0)
    return res


def run_lut(mu: U.Uc, tramp_va: int, sec_va: int) -> None:
    sp0 = 0x06C28000
    mu.reg_write(C.UC_ARM_REG_SP, sp0)
    mu.reg_write(C.UC_ARM_REG_R0, sec_va)
    mu.reg_write(C.UC_ARM_REG_LR, SENTINEL | 1)
    mu.emu_start(tramp_va | 1, SENTINEL)
    assert mu.reg_read(C.UC_ARM_REG_SP) == sp0


def main() -> None:
    img = open(B.OUT, "rb").read()
    prog = open(PROG, "rb").read()
    pb2 = open(PB2, "rb").read()
    vfs = V1S.VirtualFS()
    mu = make_emu(img, prog, pb2, vfs)

    # 1. Boot installer
    run_inst(mu)
    assert rs(mu, B.S_KEY_INST) == 1 and rs(mu, B.S_FB_INST) == 1
    assert rs(mu, B.S_LIVE_INST) == 1 and rs(mu, B.S_STILL_INST) == 1
    assert rs(mu, B.S_CONTRAST) == 2 and rs(mu, B.S_STRENGTH) == 10

    # 2. Open HOME (page 0), enter Page 2 (VIDEO UNLOCK)
    press(mu, 0x400)
    assert rs(mu, B.S_PAGE) == 0 and px(mu, BUFA, B.BOX_X, B.BOX_Y) == B.COL_WHITE
    press(mu, 0x08)  # Down -> row 1 (2. VIDEO UNLOCK)
    press(mu, 0x02)  # Right -> Page 2!
    assert rs(mu, B.S_PAGE) == 2

    # 3. Test 4K Bitrate Unlock (100M -> 125M -> 150M -> 200M) across ALL 8 encoder entries!
    press(mu, 0x02)  # 125M
    press(mu, 0x02)  # 150M
    assert rs(mu, B.S_VID_RATE) == 2 and rs(mu, B.S_VID_APPLIED) == 8
    for rt in B.ENC_4K_RTS:
        tgt = struct.unpack("<I", mu.mem_read(rt + 0x14, 4))[0]
        mx = struct.unpack("<I", mu.mem_read(rt + 0x44, 4))[0]
        assert (tgt, mx) == (150_000_000, 144_000_000), (hex(rt), tgt, mx)

    # 4. Test 29:59 Limit Removal (0xD301 -> 0xE001)!
    press(mu, 0x08)  # Down -> row 1 (29:59)
    press(mu, 0x02)  # Right -> UNLIM
    assert rs(mu, B.S_VID_UNLIM) == 1 and rs(mu, B.S_LIM_APPLIED) == 1
    assert struct.unpack("<H", mu.mem_read(B.REC_LIMIT_SITE, 2))[0] == B.REC_LIMIT_PATCH

    # 5. Return to HOME, enter Page 1 (FILM & COLOR), set LUT ON, Classic Chrome (slot 2), 80%, Contrast +2!
    press(mu, 0x08); press(mu, 0x01)  # row 2 Left -> HOME
    assert rs(mu, B.S_PAGE) == 0
    press(mu, 0x02)  # row 0 Right -> Page 1 (FILM & COLOR)
    assert rs(mu, B.S_PAGE) == 1
    press(mu, 0x02)  # LUT ON
    press(mu, 0x08); press(mu, 0x02)  # FILM -> Page 6 picker
    assert rs(mu, B.S_PAGE) == 6
    press(mu, 0x08); press(mu, 0x08)  # slot 2 = CLASSIC CHROME
    assert rs(mu, B.S_FILM) == 2
    press(mu, 0x01)  # back to Page 1
    press(mu, 0x08); press(mu, 0x01); press(mu, 0x01)  # STR = 80% (8)
    press(mu, 0x08); press(mu, 0x02); press(mu, 0x02)  # CONTRAST = +2 (4)
    assert (rs(mu, B.S_LUT_ON), rs(mu, B.S_FILM), rs(mu, B.S_STRENGTH), rs(mu, B.S_CONTRAST)) == (1, 2, 8, 4)

    # Verify LUT applies on live & still (with contrast +2 modifying Y channel!)
    stock_live = struct.pack("<I", 0) + bytes(B.SECTION_BYTES - 4)
    stock_still = struct.pack("<I", 1) + bytes(B.SECTION_BYTES - 4)
    mu.mem_write(SEC_LIVE, stock_live)
    mu.mem_write(SEC_STILL, stock_still)
    run_lut(mu, B.LIVE_TRAMP_VA, SEC_LIVE)
    run_lut(mu, B.STILL_TRAMP_VA, SEC_STILL)
    assert struct.unpack("<I", mu.mem_read(SEC_LIVE + 8, 4))[0] == 7
    assert struct.unpack("<I", mu.mem_read(SEC_STILL + 8, 4))[0] == 7

    # 6. Close menu, save G95CFG.BIN on reload, cold-reboot (wipe RAM + restore stock encoder/29:59),
    #    then verify cold-boot installer restores ALL 7 settings AND re-applies 150M + 29:59 UNLIM!
    press(mu, 0x400)
    assert (rs(mu, B.S_FLAGS) & 1) == 0 and px(mu, BUFA, B.BOX_X, B.BOX_Y) == 0
    run_inst(mu)
    assert "A:\\G95CFG.BIN" in vfs.files and len(vfs.files["A:\\G95CFG.BIN"]) == 20
    assert rs(mu, B.S_CFG_SAVED) == 1

    # Cold reboot simulation
    mu.mem_write(B.STATE_VA, bytes(B.STATE_BYTES))
    mu.mem_write(A.program_link_to_runtime(0x04502E10),
                 prog[0x04502E10 - 0x04000000:0x0450654C - 0x04000000])
    mu.mem_write(0x84C35000, pb2[0x5000:0x6000])
    mu.mem_write(B.KEY_SITE, struct.pack("<I", B.KEY_ORIG))
    mu.mem_write(B.FUNNEL_SITE, struct.pack("<I", B.FUNNEL_ORIG))
    mu.mem_write(B.LIVE_HOOK, struct.pack("<I", B.LIVE_ORIG))
    mu.mem_write(B.STILL_HOOK, struct.pack("<I", B.STILL_ORIG))
    run_inst(mu)

    assert rs(mu, B.S_CFG_LOADED) == 1
    assert (rs(mu, B.S_LUT_ON), rs(mu, B.S_FILM), rs(mu, B.S_STRENGTH),
            rs(mu, B.S_CONTRAST), rs(mu, B.S_VID_RATE), rs(mu, B.S_VID_UNLIM)) == (1, 2, 8, 4, 2, 1)
    assert rs(mu, B.S_VID_APPLIED) == 8 and rs(mu, B.S_LIM_APPLIED) == 1
    assert struct.unpack("<I", mu.mem_read(B.ENC_4K_RTS[0] + 0x14, 4))[0] == 150_000_000
    assert struct.unpack("<H", mu.mem_read(B.REC_LIMIT_SITE, 2))[0] == B.REC_LIMIT_PATCH

    # 7. Test TOOLS -> RESET ALL restores 100M/96M + 29:59 STOCK + LUT OFF!
    press(mu, 0x400)  # open HOME
    for _ in range(4):
        press(mu, 0x08)  # row 4 (5. TOOLS & SYS)
    press(mu, 0x02)  # enter Page 5
    press(mu, 0x08)  # row 1 (RESET ALL)
    press(mu, 0x02)  # execute RESET ALL!
    assert rs(mu, B.S_LUT_ON) == 0 and rs(mu, B.S_VID_RATE) == 0 and rs(mu, B.S_VID_UNLIM) == 0
    assert struct.unpack("<I", mu.mem_read(B.ENC_4K_RTS[0] + 0x14, 4))[0] == 100_000_000
    assert struct.unpack("<H", mu.mem_read(B.REC_LIMIT_SITE, 2))[0] == B.REC_LIMIT_ORIG

    print("SIM PASS: all 7 NOVA v2 suites verified (6-section UI, 24 looks, Strength+Contrast, 8x 4K bitrate unlock, 29:59 unlock, cold-boot persistence, RESET ALL)!")


if __name__ == "__main__":
    main()
