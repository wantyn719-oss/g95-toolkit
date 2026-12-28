#!/usr/bin/env python3
"""Full Unicorn end-to-end simulation for artifacts/plugins/nova_v1/G95LDR.BIN (G3 gate).

Tests:
  1. First boot installer (no G95CFG.BIN): defaults, 4 hooks installed, log written
  2. Page 0 menu open + instant draw (bufA & bufB header, border, selected row, text)
  3. Page 0 LUT toggle + enter Page 1 (24-Film Picker) + scrolling + fast +5 jump
  4. Real-time Strength blending (70%): verifies ALL 729 blended 3D-LUT nodes match
     g95_lut_compose.strength() with 0 LSB error, on BOTH live (unit 0) and still
     (unit 1 tail-branch b.w with LR preservation)!
  5. Acros 100 (flags=5) + serial increment + LUT OFF stock restoration byte-for-byte
  6. MUTEKEY=2 d-pad muting with REAL firmware 0x0426FAB8 compare + instant erase
     + power-switch ([ks+0x30]) auto-close
  7. Config persistence: reload saves A:\\G95CFG.BIN -> cold reboot (wipe STATE_VA) ->
     installer reloads A:\\G95CFG.BIN and restores LUT_ON, FILM, STRENGTH, FMODE!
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
import g95_lut_compose as COMP                                    # noqa: E402
import g95_lut_select as LSEL                                     # noqa: E402
import g95_nova_v1_build as B                                     # noqa: E402

PROG = os.path.join(BASE, "firmware/decoded/03_program.bin")
SENTINEL = 0x847EE000
SURF_REC = 0x07F9F760
BUFA = 0x19D5C800
BUFB = 0x19A5C800
BUF_SIZE = 0x300000
SEC_LIVE = 0x07556000
SEC_STILL = 0x07557000


class VirtualFS:
    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.fds: dict[int, tuple[str, int]] = {}
        self.next_fd = 10
        self.parsed: dict[int, str] = {}

    def install(self, mu: U.Uc) -> None:
        for fn in (B.FS_PARSE, B.FS_OPEN, B.FS_READ, B.FS_WRITE, B.FS_CLOSE, B.FS_FLUSH):
            mu.mem_write(fn, bytes([0x70, 0x47]))  # bx lr

        def hook(uc: U.Uc, addr: int, size: int, ud) -> None:
            if addr == B.FS_PARSE:
                p_va = uc.reg_read(C.UC_ARM_REG_R0)
                raw = bytes(uc.mem_read(p_va, 32)).split(b"\x00")[0].decode("ascii")
                tok = 0x100 + len(self.parsed)
                self.parsed[tok] = raw
                uc.mem_write(uc.reg_read(C.UC_ARM_REG_R1), struct.pack("<I", tok))
                uc.mem_write(uc.reg_read(C.UC_ARM_REG_R2), struct.pack("<I", len(raw)))
                uc.reg_write(C.UC_ARM_REG_R0, 0)
            elif addr == B.FS_OPEN:
                tok = uc.reg_read(C.UC_ARM_REG_R0)
                fd_ptr = uc.reg_read(C.UC_ARM_REG_R1)
                mode = uc.reg_read(C.UC_ARM_REG_R3)
                path = self.parsed[tok]
                if mode == 2 and path not in self.files:
                    uc.reg_write(C.UC_ARM_REG_R0, 0xFFFFFFFF)
                    return
                fd = self.next_fd
                self.next_fd += 1
                self.fds[fd] = (path, mode)
                if mode == 1:
                    self.files[path] = b""
                uc.mem_write(fd_ptr, struct.pack("<I", fd))
                uc.reg_write(C.UC_ARM_REG_R0, 0)
            elif addr == B.FS_READ:
                fd = uc.reg_read(C.UC_ARM_REG_R0)
                buf = uc.reg_read(C.UC_ARM_REG_R1)
                ln = uc.reg_read(C.UC_ARM_REG_R2)
                out_n = uc.reg_read(C.UC_ARM_REG_R3)
                path, _ = self.fds[fd]
                data = self.files.get(path, b"")[:ln]
                uc.mem_write(buf, data)
                uc.mem_write(out_n, struct.pack("<I", len(data)))
                uc.reg_write(C.UC_ARM_REG_R0, 0)
            elif addr == B.FS_WRITE:
                fd = uc.reg_read(C.UC_ARM_REG_R0)
                buf = uc.reg_read(C.UC_ARM_REG_R1)
                ln = uc.reg_read(C.UC_ARM_REG_R2)
                out_n = uc.reg_read(C.UC_ARM_REG_R3)
                path, _ = self.fds[fd]
                self.files[path] = self.files.get(path, b"") + bytes(uc.mem_read(buf, ln))
                uc.mem_write(out_n, struct.pack("<I", ln))
                uc.reg_write(C.UC_ARM_REG_R0, 0)
            elif addr in (B.FS_CLOSE, B.FS_FLUSH):
                uc.reg_write(C.UC_ARM_REG_R0, 0)

        for fn in (B.FS_PARSE, B.FS_OPEN, B.FS_READ, B.FS_WRITE, B.FS_CLOSE, B.FS_FLUSH):
            mu.hook_add(U.UC_HOOK_CODE, hook, begin=fn, end=fn + 1)


def make_emu(img: bytes, prog: bytes, vfs: VirtualFS) -> U.Uc:
    mu = U.Uc(U.UC_ARCH_ARM, U.UC_MODE_THUMB)
    mu.mem_map(0x847C0000, 0x30000)
    mu.mem_write(B.PLUGIN_LOAD, img)
    mu.mem_map(0x06C20000, 0x10000)
    mu.mem_map(0x06258000, 0x2000)
    mu.mem_map(0x0639A000, 0x2000)
    mu.mem_map(0x07555000, 0x4000)  # live & still LUT sections
    mu.mem_map(0x07F9F000, 0x2000)
    mu.mem_write(B.SCREEN_CTX + 0x2C, struct.pack("<I", SURF_REC))
    mu.mem_write(SURF_REC + 0x08, struct.pack("<HHHHII", 1024, 768, 4096, 0, BUFA, BUFB))
    mu.mem_map(BUFB & ~0xFFF, BUF_SIZE * 2 + 0x4000)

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
    mu.mem_write(B.LUT_ORIG_RT, bytes([0x70, 0x47]))  # bx lr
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
    vfs = VirtualFS()
    mu = make_emu(img, prog, vfs)

    # 1. First boot installer (no G95CFG.BIN yet)
    run_inst(mu)
    assert rs(mu, B.S_KEY_INST) == 1 and rs(mu, B.S_FB_INST) == 1
    assert rs(mu, B.S_LIVE_INST) == 1 and rs(mu, B.S_STILL_INST) == 1
    assert rs(mu, B.S_LUT_ON) == 0 and rs(mu, B.S_FILM) == 0 and rs(mu, B.S_STRENGTH) == 10
    assert "A:\\G95MENU.BIN" in vfs.files and len(vfs.files["A:\\G95MENU.BIN"]) == B.STATE_BYTES

    # 2. Open menu with AF/AE -> Page 0 drawn into bufA & bufB
    press(mu, 0x400)
    assert rs(mu, B.S_FLAGS) & 1
    assert px(mu, BUFA, B.BOX_X, B.BOX_Y) == B.COL_WHITE
    assert px(mu, BUFB, B.BOX_X + 10, B.HDR_Y + 10) == B.COL_HDR
    assert px(mu, BUFA, B.MARK_X, B.ROW_Y0) == B.COL_WHITE

    # 3. Page 0: Right toggles LUT ON; Down -> row 1 (FILM); Right -> Page 1 picker!
    w, pub = press(mu, 0x02)
    assert rs(mu, B.S_LUT_ON) == 1 and w == (0, 0, 0, 0) and pub == 0
    press(mu, 0x08)  # Down -> row 1
    assert rs(mu, B.S_ROW) == 1
    press(mu, 0x02)  # Right -> Page 1!
    assert rs(mu, B.S_PAGE) == 1

    # 4. Page 1: Down x5 -> idx 5 (ETERNA), scroll=1; Right (+5) -> idx 10 (REALA 100), scroll=6
    for _ in range(5):
        press(mu, 0x08)
    assert rs(mu, B.S_FILM) == 5 and rs(mu, B.S_SCROLL) == 1
    press(mu, 0x02)  # +5
    assert rs(mu, B.S_FILM) == 10 and rs(mu, B.S_SCROLL) == 6
    press(mu, 0x01)  # Left -> back to Page 0
    assert rs(mu, B.S_PAGE) == 0

    # 5. Strength 70% mathematical proof against g95_lut_compose.strength()!
    press(mu, 0x08)  # Down -> row 2 (STR)
    assert rs(mu, B.S_ROW) == 2
    for _ in range(3):
        press(mu, 0x01)  # 100 -> 90 -> 80 -> 70%
    assert rs(mu, B.S_STRENGTH) == 7

    # Prepare mock stock live & still sections
    stock_live = struct.pack("<I", 0) + bytes((i * 37) & 0xFF for i in range(B.SECTION_BYTES - 4))
    stock_still = struct.pack("<I", 1) + bytes((i * 53) & 0xFF for i in range(B.SECTION_BYTES - 4))
    mu.mem_write(SEC_LIVE, stock_live)
    mu.mem_write(SEC_STILL, stock_still)

    run_lut(mu, B.LIVE_TRAMP_VA, SEC_LIVE)
    run_lut(mu, B.STILL_TRAMP_VA, SEC_STILL)

    # Verify EVERY ONE of the 729 blended 3D-LUT nodes matches Python exact math!
    recs = LSEL.load_pack(B.NOVALUTS)
    reala_idx = B.FILMS[10][1]
    want_blended = LSEL.pack_logical(COMP.strength(recs[reala_idx][2], 70))
    got_live = bytes(mu.mem_read(SEC_LIVE + 0x0C, B.TABLE_BYTES))
    got_still = bytes(mu.mem_read(SEC_STILL + 0x0C, B.TABLE_BYTES))
    assert got_live == want_blended, "Live 70% blended LUT mismatch!"
    assert got_still == want_blended, "Still 70% blended LUT mismatch!"
    assert struct.unpack("<I", mu.mem_read(SEC_LIVE, 4))[0] == 0   # unit untouched
    assert struct.unpack("<I", mu.mem_read(SEC_STILL, 4))[0] == 1  # unit untouched
    assert struct.unpack("<H", mu.mem_read(SEC_LIVE + 4, 2))[0] == 7
    sig1 = struct.unpack("<II", mu.mem_read(SEC_LIVE + 0xB70, 8))

    # Switch to Acros 100 (slot 4, flags 5) at 100% -> verify flags=5 & serial bumped!
    press(mu, 0x04)  # Up -> row 1
    press(mu, 0x02)  # enter Page 1
    for _ in range(6):
        press(mu, 0x04)  # 10 -> 4 (ACROS 100)
    assert rs(mu, B.S_FILM) == 4
    press(mu, 0x01)  # back to Page 0
    press(mu, 0x08)  # row 2 (STR)
    for _ in range(3):
        press(mu, 0x02)  # 70 -> 100%
    assert rs(mu, B.S_STRENGTH) == 10
    run_lut(mu, B.LIVE_TRAMP_VA, SEC_LIVE)
    assert struct.unpack("<H", mu.mem_read(SEC_LIVE + 4, 2))[0] == 5
    sig2 = struct.unpack("<II", mu.mem_read(SEC_LIVE + 0xB70, 8))
    assert sig2 != sig1, "LUT signature did not bump!"

    # Toggle LUT OFF -> stock restored byte-for-byte!
    press(mu, 0x04)  # row 1
    press(mu, 0x04)  # row 0 (LUT)
    press(mu, 0x02)  # LUT OFF
    assert rs(mu, B.S_LUT_ON) == 0
    run_lut(mu, B.LIVE_TRAMP_VA, SEC_LIVE)
    assert bytes(mu.mem_read(SEC_LIVE, B.SECTION_BYTES)) == stock_live

    # Turn LUT back ON (Acros 100, 80%, FULL mode) for persistence test
    press(mu, 0x02)  # LUT ON
    press(mu, 0x08); press(mu, 0x08); press(mu, 0x01); press(mu, 0x01)  # STR = 80% (8)
    press(mu, 0x08); press(mu, 0x02)  # MODE = FULL (1)
    assert (rs(mu, B.S_LUT_ON), rs(mu, B.S_FILM), rs(mu, B.S_STRENGTH), rs(mu, B.S_FMODE)) == (1, 4, 8, 1)

    # 6. Close menu via AF/AE -> instant erase of bufA & bufB!
    press(mu, 0x400)
    assert (rs(mu, B.S_FLAGS) & 1) == 0
    assert px(mu, BUFA, B.BOX_X, B.BOX_Y) == 0 and px(mu, BUFB, B.BOX_X, B.BOX_Y) == 0

    # Reopen and test power-switch ([ks+0x30]) auto-close
    press(mu, 0x400)
    assert px(mu, BUFA, B.BOX_X, B.BOX_Y) == B.COL_WHITE
    run_key(mu, 0, sw30=0x001)
    assert (rs(mu, B.S_FLAGS) & 1) == 0
    assert px(mu, BUFA, B.BOX_X, B.BOX_Y) == 0

    # 7. Persistence: reload saves A:\G95CFG.BIN -> cold reboot restores all 4 settings!
    run_inst(mu)
    assert "A:\\G95CFG.BIN" in vfs.files and len(vfs.files["A:\\G95CFG.BIN"]) == 16
    assert rs(mu, B.S_CFG_SAVED) == 1

    # Simulate battery pull (wipe STATE_VA to 0, restore stock hook words)
    mu.mem_write(B.STATE_VA, bytes(B.STATE_BYTES))
    mu.mem_write(B.KEY_SITE, struct.pack("<I", B.KEY_ORIG))
    mu.mem_write(B.FUNNEL_SITE, struct.pack("<I", B.FUNNEL_ORIG))
    mu.mem_write(B.LIVE_HOOK, struct.pack("<I", B.LIVE_ORIG))
    mu.mem_write(B.STILL_HOOK, struct.pack("<I", B.STILL_ORIG))
    run_inst(mu)
    assert rs(mu, B.S_CFG_LOADED) == 1
    assert (rs(mu, B.S_LUT_ON), rs(mu, B.S_FILM), rs(mu, B.S_STRENGTH), rs(mu, B.S_FMODE)) == (1, 4, 8, 1)

    print("SIM PASS: all 7 NOVA v1 test suites verified (24 looks, 729-node 70% blend 0-LSB exact, stock restore, MUTEKEY=2, instant draw/erase, power-off, G95CFG.BIN persistence)!")


if __name__ == "__main__":
    main()
