#!/usr/bin/env python3
"""Unicorn check of the text menu + LUT layer.

Part 1 runs the real installer image (with FS/cache stubs), so the key site,
the swap funnel, the live and the still LUT sites are patched exactly as on
the card, and the state is initialised.

Part 2 replays the frozen b748ec5b key scenarios (open, cycle, close).

Part 3 exercises the LUT layer through the *real patched sites*:

  * live 0x8405C506 is entered with a BL, so the commit must return to
    site+4 (the firmware continuation); the simulator puts a 6-byte
    "return to sentinel" stub there and asserts that path;
  * still 0x8405C99E is a tail branch, so the commit must return to the
    *caller* LR; the simulator enters with LR = sentinel and asserts that;
  * unit 0 and unit 1 are two different sections with two different stock
    patterns; stock is captured per unit, LUT OFF restores byte for byte;
  * flags are per look (Velvia 7, Acros 5), mode is 7, unit +0x00 is never
    written, the 729 nodes are the documented tables and the signature serial
    increases on every look change and on every installer load.

Part 4 keeps the frozen display checks (freeze, pixels, pass-through).

Part 5 checks the write set: only state, the two sections, the two stock
buffers, the scanout buffers and the stack.

Part 6 reloads the installer: hooks stay correct, serial bumps, the same look
gets a new signature.
"""
from __future__ import annotations

import hashlib
import os
import struct
import sys

from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_MEM_WRITE, UC_MODE_THUMB, UC_PROT_ALL
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1,
                               UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP)

from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_lut_select as L                                        # noqa: E402
import g95_lut_selector_build as S                                # noqa: E402
import g95_menu_text_lut_build as B                               # noqa: E402

POSTBOOT1 = os.path.join(BASE, "firmware/decoded/05_postboot1.bin")
STACK = 0x90000800
SENT = 0x90000010
COUNTERS = 0x90001000              # [0] eglWaitClient, [1] eglSwapBuffers,
                                   # [2] eglWaitGL (must stay 0),
                                   # [3] commit calls, [4] last commit r0
SURF_A = 0x19D5C800
SURF_B = 0x19A5C800
STRIDE = 0x1000
SCREEN_CTX = B.T.SCREEN_CTX
S_RECORD = 0x07F9F760
DISP_STATE = 0x07DF5BA8
SEC0 = 0x073F0000                  # unit 0 (live) section
SEC1 = 0x07410000                  # unit 1 (still) section
MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)


def stub(code: str, addr: int) -> bytes:
    return S.assemble(code.split("\n"), addr, "stub")


def counter_stub(addr: int, slot: int) -> bytes:
    return S.assemble([
        "push {r0, r1}",
        *S.mm("r1", COUNTERS + slot * 4),
        "ldr r0, [r1]", "adds r0, #1", "str r0, [r1]",
        "pop {r0, r1}",
        "bx lr",
    ], addr, "counter stub")


def commit_stub(addr: int) -> bytes:
    """Stands in for 0x841DBB78: records r0 and how often it was called."""
    return S.assemble([
        "push {r0, r1, r2}",
        *S.mm("r1", COUNTERS + 3 * 4),
        "ldr r2, [r1]", "adds r2, #1", "str r2, [r1]",
        *S.mm("r1", COUNTERS + 4 * 4),
        "str r0, [r1]",                    # r0 = section handed to the commit
        "pop {r0, r1, r2}",
        "bx lr",
    ], addr, "commit stub")


def stock_pattern(unit: int) -> bytes:
    """Deterministic 'camera stock' section: prototype + random-ish bytes."""
    out = bytearray((i * 7 + unit * 0x13) & 0xFF for i in range(B.SECTION_BYTES))
    struct.pack_into("<I", out, 0, unit)          # unit word
    out[4] = 0xA5                                 # stock flags sentinel
    out[6] = 0x5A
    struct.pack_into("<I", out, 8, 0)             # stock mode 0
    out[0xB70:0xB78] = bytes.fromhex("11223344deadbeef")
    return bytes(out)


def make_uc() -> Uc:
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((0x83F00000, 0x100000),       # key-scan site (program)
                       (0x84000000, 0x7C0000),       # program runtime + stubs
                       (0x847C0000, 0x1000),         # state + guard
                       (0x847D0000, 0x20000),        # plugin + tables + stock
                       (0x847F0000, 0x1000),         # UI hook word
                       (0x06250000, 0x10000),        # key state
                       (0x06390000, 0x10000),        # LOWBUF
                       (0x07300000, 0x200000),       # LUT sections (units 0/1)
                       (0x90000000, 0x2000),         # stack + counters
                       (0x848D0000, 0x10000),        # funnel + its helpers
                       (0x84900000, 0x20000),        # EGL
                       (0x07D00000, 0x100000),       # display state
                       (0x07F9F000, 0x1000),         # screen context
                       (0x19A00000, 0x800000)):      # both scanout buffers
        uc.mem_map(base, size, UC_PROT_ALL)
    uc.mem_write(B.PLUGIN_LOAD, open(B.OUT, "rb").read())
    pb = open(POSTBOOT1, "rb").read()
    uc.mem_write(0x848DE424,
                 pb[0x048DE424 - 0x047F0000:0x048DE43C - 0x047F0000])
    uc.mem_write(B.KEYSCAN_SITE, struct.pack("<I", B.KEYSCAN_ORIG))
    uc.mem_write(B.FUNNEL_SITE, struct.pack("<I", B.FUNNEL_ORIG))
    uc.mem_write(B.LIVE_HOOK, struct.pack("<I", B.LIVE_ORIG_WORD))
    uc.mem_write(B.STILL_HOOK, struct.pack("<I", B.STILL_ORIG_WORD))
    # stubs for everything the plugin may call out to
    uc.mem_write(B.T.KEYSCAN_TARGET, stub("bx lr", B.T.KEYSCAN_TARGET))
    for fn in (B.T.FS_PARSE, B.T.FS_OPEN, B.T.FS_WRITE, B.T.FS_CLOSE,
               B.T.FS_FLUSH):
        uc.mem_write(fn, stub("movs r0, #1\nbx lr", fn))
    arm_bx_lr = struct.pack("<I", 0xE12FFF1E)
    uc.mem_write(B.T.DCACHE_CLEAN, arm_bx_lr)
    uc.mem_write(B.HELPER_VA, arm_bx_lr)                    # no mcr in the sim
    uc.mem_write(B.EGL_WAIT_CLIENT, counter_stub(B.EGL_WAIT_CLIENT, 0))
    uc.mem_write(0x849111AA, counter_stub(0x849111AA, 1))  # eglSwapBuffers
    uc.mem_write(0x84911102, counter_stub(0x84911102, 2))  # eglWaitGL trap
    uc.mem_write(0x848DDEEC, stub("movs r0, #0\nbx lr", 0x848DDEEC))
    uc.mem_write(COUNTERS, b"\0" * 32)
    # display record + screen context, as measured on hardware 2026-12-12
    uc.mem_write(SCREEN_CTX + 0x2C, struct.pack("<I", S_RECORD))
    uc.mem_write(S_RECORD, struct.pack(
        "<IIHHHHII", 0x00000000, 0x097AA200, B.T.PANEL_W, B.T.PANEL_H, STRIDE,
        0, SURF_A, SURF_B))
    uc.mem_write(DISP_STATE + 4, struct.pack("<I", 0x097AA200))
    # LUT sections: two stock sections with different contents and units.
    for sec, unit in ((SEC0, 0), (SEC1, 1)):
        uc.mem_write(sec, stock_pattern(unit))
    # LUT commit entry: stands in for the firmware's 0x841DBB78.
    uc.mem_write(B.LUT_ORIG_RT, commit_stub(B.LUT_ORIG_RT))
    # The live hook is a BL: the commit returns to site+4, so put a tiny
    # "return to the sentinel" continuation there (never used by the still
    # path, which returns straight to the caller LR).
    cont = S.assemble(["movw lr, #%d" % (SENT & 0xFFFF),
                       "movt lr, #%d" % (SENT >> 16), "bx lr"],
                      B.LIVE_HOOK + 4, "live continuation")
    uc.mem_write(B.LIVE_HOOK + 4, cont)
    # Same for the key site: the real program continues there; the sim needs a
    # clean return to the sentinel so execution never walks into the
    # zero-filled program region (the commit stub lives further up).
    kcont = S.assemble(["movw lr, #%d" % (SENT & 0xFFFF),
                        "movt lr, #%d" % (SENT >> 16), "bx lr"],
                       B.KEYSCAN_SITE + 4, "key continuation")
    uc.mem_write(B.KEYSCAN_SITE + 4, kcont)
    return uc


def run(uc: Uc, start: int, r0=None, r1=None, r2=None, r3=None) -> None:
    uc.reg_write(UC_ARM_REG_LR, SENT | 1)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    if r0 is not None:
        uc.reg_write(UC_ARM_REG_R0, r0)
    if r1 is not None:
        uc.reg_write(UC_ARM_REG_R1, r1)
    if r2 is not None:
        uc.reg_write(UC_ARM_REG_R2, r2)
    if r3 is not None:
        uc.reg_write(UC_ARM_REG_R3, r3)
    uc.emu_start(start | 1, SENT, timeout=5_000_000, count=2_000_000)


def u32(uc: Uc, addr: int) -> int:
    return struct.unpack("<I", bytes(uc.mem_read(addr, 4)))[0]


def st(uc: Uc, off: int) -> int:
    return u32(uc, B.STATE_VA + off)


def counter(uc: Uc, slot: int) -> int:
    return u32(uc, COUNTERS + slot * 4)


def set_word0(uc: Uc, val: int) -> None:
    uc.mem_write(B.T.KEY_STATE, struct.pack("<I", val))


def set_word3(uc: Uc, val: int) -> None:
    uc.mem_write(B.T.KEY_STATE + 0x0C, struct.pack("<I", val))


def press_afae(uc: Uc) -> None:
    set_word0(uc, 0x400)
    run(uc, B.KEYSCAN_SITE)
    set_word0(uc, 0)
    run(uc, B.KEYSCAN_SITE)


def press_playback(uc: Uc) -> None:
    set_word3(uc, 0x20)
    run(uc, B.KEYSCAN_SITE)
    set_word3(uc, 0)
    run(uc, B.KEYSCAN_SITE)


def px(uc: Uc, buf: int, x: int, y: int) -> int:
    return u32(uc, buf + y * STRIDE + x * 4)


def window_white(uc: Uc, buf: int, x0: int, y0: int, w: int, h: int) -> int:
    n = 0
    for y in range(y0, y0 + h):
        row = bytes(uc.mem_read(buf + y * STRIDE + x0 * 4, w * 4))
        for i in range(0, len(row), 4):
            if struct.unpack_from("<I", row, i)[0] == B.T.COL_WHITE:
                n += 1
    return n


def funnel(uc: Uc, idx: int = 1) -> int:
    uc.mem_write(S_RECORD + 0x0E, struct.pack("<H", idx))
    uc.mem_write(0x90000000, struct.pack("<I", 0))
    run(uc, B.FUNNEL_SITE, r0=0x097AA200, r1=0x90000000, r2=0x07DF5BBC)
    return u32(uc, 0x90000000)


def sec_bytes(uc: Uc, sec: int) -> bytes:
    return bytes(uc.mem_read(sec, B.SECTION_BYTES))


def call_live(uc: Uc, sec: int) -> None:
    """Enter the patched live site exactly like the firmware BL does."""
    run(uc, B.LIVE_HOOK, r0=sec, r1=0x11111111, r2=0x22222222, r3=0x33333333)


def call_still(uc: Uc, sec: int) -> None:
    """Enter the patched still site: a tail branch, LR is the caller."""
    run(uc, B.STILL_HOOK, r0=sec, r1=0x11111111, r2=0x22222222, r3=0x33333333)


def set_sel(uc: Uc, sel: int) -> None:
    uc.mem_write(B.STATE_VA + B.S_SEL, struct.pack("<I", sel))


def lut_table(idx: int) -> bytes:
    recs = L.load_pack(L.NOVALUTS)
    return L.pack_logical(recs[B.LOOKS[idx]["index"]][2])


def check_applied(uc: Uc, sec: int, idx: int, flags: int, serial: int) -> None:
    raw = sec_bytes(uc, sec)
    assert struct.unpack_from("<I", raw, 0)[0] in (0, 1)     # unit untouched
    assert raw[4] == flags, (hex(raw[4]), flags)
    assert struct.unpack_from("<H", raw, 6)[0] == 0
    assert struct.unpack_from("<I", raw, 8)[0] == 7
    assert raw[0x0C:0x0C + 729 * 4] == lut_table(idx)
    w0 = struct.unpack_from("<I", raw, 0xB70)[0]
    w1 = struct.unpack_from("<I", raw, 0xB74)[0]
    assert w0 == ((serial & 0xFFFFFF) | 0x4C000000), (hex(w0), serial)
    assert w1 == ((serial >> 24) | 0x4C335800), (hex(w1), serial)
    assert raw[0xB78:] == b""                                # nothing beyond


def main() -> None:
    uc = make_uc()
    ks_before = bytes(uc.mem_read(B.T.KEY_STATE, 0x54))
    stock0, stock1 = stock_pattern(0), stock_pattern(1)

    # ---- part 1: installer patches the real sites ----------------------
    run(uc, B.INST_VA)
    rep = build_report()
    assert u32(uc, B.KEYSCAN_SITE) == int(rep["new_bl"], 16)
    assert u32(uc, B.FUNNEL_SITE) == int(rep["new_fb"], 16)
    assert u32(uc, B.LIVE_HOOK) == int(rep["live"]["new_word"], 16)
    assert u32(uc, B.STILL_HOOK) == int(rep["still"]["new_word"], 16)
    assert st(uc, B.S_SITE) == B.KEYSCAN_ORIG
    assert st(uc, B.S_INSTALL) == 1
    assert st(uc, B.S_FSITE) == B.FUNNEL_ORIG
    assert st(uc, B.S_FINST) == 1
    assert st(uc, B.S_LUTSITE) == B.LIVE_ORIG_WORD
    assert st(uc, B.S_LUTINST) == 1
    assert st(uc, B.S_STILLSITE) == B.STILL_ORIG_WORD
    assert st(uc, B.S_STILLINST) == 1
    assert st(uc, B.S_FLAGS) == 2
    assert st(uc, B.S_MAGIC) == B.STATE_MAGIC
    assert st(uc, B.S_SERIAL) == 1                 # first load -> serial 1
    assert st(uc, B.S_STOCKED) == 0 and st(uc, B.S_DIRTY) == 0
    assert st(uc, B.S_LASTPTR) == 0
    assert u32(uc, B.GUARD_VA) == 0
    print("installer: key bl, funnel b.w, live bl, still b.w; LUT/STILL install=1;"
          " state cleared 0x88 B, serial=1, stock/dirty clear")

    # ---- part 1b: key half (frozen b748ec5b scenarios) -----------------
    run(uc, B.KEYSCAN_SITE)
    press_afae(uc)
    assert st(uc, B.S_OPEN) == 1 and st(uc, B.S_SEL) == 0
    assert st(uc, B.S_FLAGS) & 1 == 1
    assert u32(uc, B.GUARD_VA) == 0
    for want in (1, 2, 0, 1):
        press_afae(uc)
        assert st(uc, B.S_SEL) == want, (want, st(uc, B.S_SEL))
    assert st(uc, B.S_DPOS) == 4
    print("key half: menu opens in playback, AF/AE cycles 1,2,0,1, guard kept")

    # ---- part 2: LUT layer through the real sites ----------------------
    set_sel(uc, 0)
    call_live(uc, SEC0)
    assert sec_bytes(uc, SEC0) == stock0, "LUT OFF must not touch the section"
    assert st(uc, B.S_STOCKED) == 1
    assert st(uc, B.S_DIRTY) == 0
    assert st(uc, B.S_SERIAL) == 1
    assert counter(uc, 3) == 1 and counter(uc, 4) == SEC0   # commit got r0
    print("LUT OFF at load: unit-0 stock captured, section byte-identical, "
          "serial stays 1, commit still called with the section")

    set_sel(uc, 1)                                  # Velvia 50, flags 7
    call_live(uc, SEC0)
    check_applied(uc, SEC0, 0, 7, 2)
    assert st(uc, B.S_LOOKFLAGS) == 7
    assert st(uc, B.S_LASTPTR) == B.TABLE_VA
    assert st(uc, B.S_DIRTY) == 0b01 and st(uc, B.S_SERIAL) == 2
    assert st(uc, B.S_STOCKED) == 1
    # r0-r3 preserved by trampoline + stub
    for reg, want in ((UC_ARM_REG_R0, SEC0), (UC_ARM_REG_R1, 0x11111111),
                      (UC_ARM_REG_R2, 0x22222222),
                      (UC_ARM_REG_R3, 0x33333333)):
        assert uc.reg_read(reg) == want, (reg, hex(uc.reg_read(reg)))
    print("sel=1: Velvia table, flags 7, mode 7, signature serial 2, "
          "unit untouched, r0-r3 preserved")

    before = sec_bytes(uc, SEC0)
    call_live(uc, SEC0)
    assert sec_bytes(uc, SEC0) == before
    assert st(uc, B.S_SERIAL) == 2, "same look must not bump the serial"
    print("same look again: identical section, serial not bumped")

    set_sel(uc, 2)                                  # Acros 100, flags 5
    call_live(uc, SEC0)
    check_applied(uc, SEC0, 1, 5, 3)
    assert st(uc, B.S_LOOKFLAGS) == 5
    assert st(uc, B.S_SERIAL) == 3
    print("sel=2: Acros table, flags 5 (data driven), signature serial 3")

    # still path on the other unit: same table, unit 1's own stock/section.
    sec0_snapshot = sec_bytes(uc, SEC0)
    call_still(uc, SEC1)
    check_applied(uc, SEC1, 1, 5, 3)
    assert st(uc, B.S_STOCKED) == 0b11, bin(st(uc, B.S_STOCKED))
    assert st(uc, B.S_SERIAL) == 3, "same look on the still unit: no bump"
    assert sec_bytes(uc, SEC0) == sec0_snapshot, "live section touched by still"
    assert st(uc, B.S_UNIT) == 1
    print("still path: b.w site, unit-1 stock captured separately, Acros on the "
          "still section, live section untouched")

    # LUT OFF restores each unit from its own stock copy.
    set_sel(uc, 0)
    call_live(uc, SEC0)
    assert sec_bytes(uc, SEC0) == stock0, "unit 0 not restored byte for byte"
    assert st(uc, B.S_DIRTY) == 0b10, "only unit 1 is still dirty"
    assert st(uc, B.S_SERIAL) == 4
    assert st(uc, B.S_LASTPTR) == 0
    call_still(uc, SEC1)
    assert sec_bytes(uc, SEC1) == stock1, "unit 1 not restored byte for byte"
    assert st(uc, B.S_DIRTY) == 0
    assert st(uc, B.S_SERIAL) == 4
    call_live(uc, SEC0)
    assert sec_bytes(uc, SEC0) == stock0 and st(uc, B.S_SERIAL) == 4
    print("LUT OFF: both units restored byte for byte from their own stock "
          "copy, second OFF is a no-op")

    # ---- part 3: reload (guard cleared by Playback exit) ---------------
    uc.mem_write(B.GUARD_VA, struct.pack("<I", 0x600D0001))
    press_playback(uc)
    assert st(uc, B.S_FLAGS) & 1 == 0 and st(uc, B.S_CLOSE) == 1
    assert u32(uc, B.GUARD_VA) == 0
    run(uc, B.INST_VA)                              # reload, same boot
    assert st(uc, B.S_SERIAL) == 5, st(uc, B.S_SERIAL)
    assert st(uc, B.S_LUTINST) == 0 and st(uc, B.S_STILLINST) == 0, \
        "own hook words must be recognised, not counted as fresh installs"
    assert st(uc, B.S_STOCKED) == 0b11, "stock must survive a reload"
    assert u32(uc, B.LIVE_HOOK) == int(rep["live"]["new_word"], 16)
    assert u32(uc, B.STILL_HOOK) == int(rep["still"]["new_word"], 16)
    set_sel(uc, 1)
    call_live(uc, SEC0)
    check_applied(uc, SEC0, 0, 7, 6)     # load bump 5, look change bump 6
    print("reload: hooks idempotent, load bump 5 then look bump 6, stock kept, "
          "Velvia re-uploaded with a new signature")

    # ---- part 4: display half (frozen f1b1c80f checks) -----------------
    set_sel(uc, 1)
    uc.mem_write(B.STATE_VA + B.S_FLAGS, struct.pack("<I", 3))
    idx = funnel(uc, idx=1)
    assert idx == 1
    assert counter(uc, 0) >= 1 and counter(uc, 2) == 0
    assert counter(uc, 1) == 0, "eglSwapBuffers ran while suppressing"
    assert st(uc, B.S_DRAWS) >= 1
    for buf in (SURF_A, SURF_B):
        assert px(uc, buf, B.T.BOX_X + 10, B.T.BOX_Y + 10) == B.T.COL_BG
        assert px(uc, buf, B.T.BOX_X + 1, B.T.BOX_Y + 1) == B.T.COL_WHITE
        assert px(uc, buf, B.T.BAR_X + 20, B.T.BAR_Y0 + 10) == B.T.COL_BAR
        assert px(uc, buf, B.T.BAR_X + 20,
                  B.T.BAR_Y0 + B.T.BAR_DY + 10) == B.T.COL_BAR_SEL
        assert px(uc, buf, B.T.BAR_X + 2,
                  B.T.BAR_Y0 + B.T.BAR_DY + 10) == B.T.COL_WHITE
    white, hashes = [], []
    for row in range(B.T.ROWS):
        y = B.T.BAR_Y0 + row * B.T.BAR_DY + B.T.TEXT_DY0
        white.append(window_white(uc, SURF_A, B.T.TEXT_X, y, 168,
                                  B.T.GLYPH_H * B.T.SCALE))
        crop = bytes(uc.mem_read(SURF_A + y * STRIDE + B.T.TEXT_X * 4, 168 * 4))
        hashes.append(hashlib.sha256(crop).hexdigest())
    assert all(n > 0 for n in white), white
    assert len(set(hashes)) == 3, hashes
    print(f"display: freeze, index kept, eglWaitClient only, pixels OK, "
          f"white per row {white}, three distinct labels")

    # menu closed / wrong layout: pass through
    uc.mem_write(B.STATE_VA + B.S_FLAGS, struct.pack("<I", 2))
    before_draws = st(uc, B.S_DRAWS)
    assert funnel(uc) == 0
    assert counter(uc, 1) == 1 and st(uc, B.S_DRAWS) == before_draws
    uc.mem_write(B.STATE_VA + B.S_FLAGS, struct.pack("<I", 3))
    uc.mem_write(S_RECORD + 0x08, struct.pack("<H", 720))
    assert funnel(uc) == 0
    uc.mem_write(S_RECORD + 0x08, struct.pack("<H", B.T.PANEL_W))
    print("display gates: menu closed and width!=1024 pass the swap through")

    # ---- part 5: write set ---------------------------------------------
    writes: list[int] = []

    def on_write(uc_, access, address, size, value, user):
        writes.append(address)

    uc2 = make_uc()
    run(uc2, B.INST_VA)
    uc2.hook_add(UC_HOOK_MEM_WRITE, on_write)
    for sel, sec in ((1, SEC0), (2, SEC0), (2, SEC1), (0, SEC0), (0, SEC1)):
        set_sel(uc2, sel)
        if sec == SEC0:
            call_live(uc2, sec)
        else:
            call_still(uc2, sec)
    allowed = [(B.STATE_VA, B.STATE_VA + B.STATE_BYTES),
               (SEC0, SEC0 + B.SECTION_BYTES),
               (SEC1, SEC1 + B.SECTION_BYTES),
               (B.STOCK_BUF, B.STOCK_BUF + 2 * B.SECTION_BYTES),
               (COUNTERS, COUNTERS + 32),          # sim instrumentation
               (STACK - 0x400, STACK + 0x100)]
    for a in writes:
        assert any(lo <= a < hi for lo, hi in allowed), hex(a)
    print(f"write set: {len(writes)} stores, all inside state/sections/stock/"
          "stack")

    # ---- part 6: ks untouched ------------------------------------------
    ks_after = bytes(uc.mem_read(B.T.KEY_STATE, 0x54))
    for i, (a, b) in enumerate(zip(ks_before, ks_after)):
        if i in (0, 1, 2, 3, 0x0C, 0x0D, 0x0E, 0x0F):
            continue
        assert a == b, (hex(i), a, b)
    print("ks: no writes outside the key words the test itself set")

    print("MENU TEXT LUT SIM PASS")


def build_report() -> dict:
    import json
    return json.load(open(B.REPORT, encoding="utf-8"))


if __name__ == "__main__":
    main()
