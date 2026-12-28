#!/usr/bin/env python3
"""Unicorn check of the playback text menu: keys (b748ec5b) + display.

Part 1 runs the real installer image (with FS/cache stubs), so the key site
and the swap funnel are patched exactly as on the card, then drives the key
half through the b748ec5b scenarios.

Part 2 runs the funnel entry at its real address (0x848DE420), with the real
firmware bytes of the continuation 0x848DE424..0x848DE43C copied in, so the
"do not suppress" path really replays the prologue and returns through the
firmware's own `pop {r4,r5,r6,pc}`.  The "suppress" path is checked for the
frozen index, the eglWaitClient drain (eglWaitGL is trapped), the draws
counter, and the pixels written into both scanout buffers.
"""
from __future__ import annotations

import os
import struct
import sys

from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_MEM_WRITE, UC_MODE_THUMB, UC_PROT_ALL
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1,
                               UC_ARM_REG_R2, UC_ARM_REG_SP)

from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_menu_text_build as B                                   # noqa: E402
import g95_lut_selector_build as S                                # noqa: E402

POSTBOOT1 = os.path.join(BASE, "firmware/decoded/05_postboot1.bin")
STACK = 0x90000800
SENT = 0x90000010
COUNTERS = 0x90001000              # [0] eglWaitClient, [1] eglSwapBuffers,
                                   # [2] eglWaitGL (must stay 0)
SURF_A = 0x19D5C800
SURF_B = 0x19A5C800
STRIDE = 0x1000
SCREEN_CTX = B.SCREEN_CTX
S_RECORD = 0x07F9F760              # what the camera reported in 2026-12-12
DISP_STATE = 0x07DF5BA8            # funnel's display state (literal -0x14)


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


def make_uc() -> Uc:
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((0x83F00000, 0x100000),       # key-scan site (program)
                       (0x84000000, 0x7C0000),       # program runtime + stubs
                       (0x847C0000, 0x1000),         # state + guard
                       (0x847D0000, 0x2000),         # plugin
                       (0x847F0000, 0x1000),         # UI hook word
                       (0x06250000, 0x10000),        # key state
                       (0x06390000, 0x10000),        # LOWBUF
                       (0x90000000, 0x2000),         # stack + counters
                       (0x848D0000, 0x10000),        # funnel + its helpers
                       (0x84900000, 0x20000),        # EGL
                       (0x07D00000, 0x100000),       # display state
                       (0x07F9F000, 0x1000),         # screen context
                       (0x19A00000, 0x800000)):      # both scanout buffers
        uc.mem_map(base, size, UC_PROT_ALL)
    uc.mem_write(B.PLUGIN_LOAD, open(B.OUT, "rb").read())
    # firmware under test: real funnel continuation bytes
    pb = open(POSTBOOT1, "rb").read()
    uc.mem_write(0x848DE424,
                 pb[0x048DE424 - 0x047F0000:0x048DE43C - 0x047F0000])
    uc.mem_write(B.KEYSCAN_SITE, struct.pack("<I", B.KEYSCAN_ORIG))
    uc.mem_write(B.FUNNEL_SITE, struct.pack("<I", B.FUNNEL_ORIG))
    # stubs for everything the plugin may call out to
    uc.mem_write(B.KEYSCAN_TARGET, stub("bx lr", B.KEYSCAN_TARGET))
    for fn in (B.FS_PARSE, B.FS_OPEN, B.FS_WRITE, B.FS_CLOSE, B.FS_FLUSH):
        uc.mem_write(fn, stub("movs r0, #1\nbx lr", fn))
    # These two are ARM functions (called with `blx` to an even address):
    # a Thumb stub there would be decoded as ARM garbage.
    arm_bx_lr = struct.pack("<I", 0xE12FFF1E)
    uc.mem_write(B.DCACHE_CLEAN, arm_bx_lr)
    uc.mem_write(B.HELPER_VA, arm_bx_lr)                    # no mcr in the sim
    uc.mem_write(B.EGL_WAIT_CLIENT, counter_stub(B.EGL_WAIT_CLIENT, 0))
    uc.mem_write(0x849111AA, counter_stub(0x849111AA, 1))  # eglSwapBuffers
    uc.mem_write(0x84911102, counter_stub(0x84911102, 2))  # eglWaitGL trap
    uc.mem_write(0x848DDEEC, stub("movs r0, #0\nbx lr", 0x848DDEEC))
    uc.mem_write(COUNTERS, b"\0" * 16)
    # display record + screen context, as measured on hardware 2026-12-12
    uc.mem_write(SCREEN_CTX + 0x2C, struct.pack("<I", S_RECORD))
    # S record: +0 unknown, +4 EGLSurface, +8 w, +0x0A h, +0x0C stride,
    # +0x0E front index, +0x10 bufA, +0x14 bufB.
    uc.mem_write(S_RECORD, struct.pack(
        "<IIHHHHII", 0x00000000, 0x097AA200, B.PANEL_W, B.PANEL_H, STRIDE,
        0, SURF_A, SURF_B))
    uc.mem_write(DISP_STATE + 4, struct.pack("<I", 0x097AA200))
    return uc


def run(uc: Uc, start: int, r0=None, r1=None, r2=None) -> None:
    uc.reg_write(UC_ARM_REG_LR, SENT | 1)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    if r0 is not None:
        uc.reg_write(UC_ARM_REG_R0, r0)
    if r1 is not None:
        uc.reg_write(UC_ARM_REG_R1, r1)
    if r2 is not None:
        uc.reg_write(UC_ARM_REG_R2, r2)
    uc.emu_start(start | 1, SENT, timeout=5_000_000, count=2_000_000)


def u32(uc: Uc, addr: int) -> int:
    return struct.unpack("<I", bytes(uc.mem_read(addr, 4)))[0]


def st(uc: Uc, off: int) -> int:
    return u32(uc, B.STATE_VA + off)


def counter(uc: Uc, slot: int) -> int:
    return u32(uc, COUNTERS + slot * 4)


def set_word0(uc: Uc, val: int) -> None:
    uc.mem_write(B.KEY_STATE, struct.pack("<I", val))


def set_word3(uc: Uc, val: int) -> None:
    uc.mem_write(B.KEY_STATE + 0x0C, struct.pack("<I", val))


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
            if struct.unpack_from("<I", row, i)[0] == B.COL_WHITE:
                n += 1
    return n


def funnel(uc: Uc, idx: int = 1) -> int:
    """Enter the patched funnel like the playback UI caller does."""
    uc.mem_write(S_RECORD + 0x0E, struct.pack("<H", idx))
    uc.mem_write(0x90000000, struct.pack("<I", 0))   # caller zeroes [sp]
    run(uc, B.FUNNEL_SITE, r0=0x097AA200, r1=0x90000000, r2=0x07DF5BBC)
    return u32(uc, 0x90000000)


def main() -> None:
    uc = make_uc()
    ks_before = bytes(uc.mem_read(B.KEY_STATE, 0x54))

    # ---- part 1: installer patches the real sites ----------------------
    run(uc, B.INST_VA)
    site = u32(uc, B.KEYSCAN_SITE)
    assert site == int(build_report()["new_bl"], 16), hex(site)
    assert u32(uc, B.FUNNEL_SITE) == int(build_report()["new_fb"], 16)
    assert st(uc, B.S_SITE) == B.KEYSCAN_ORIG, hex(st(uc, B.S_SITE))
    assert st(uc, B.S_INSTALL) == 1
    assert st(uc, B.S_FSITE) == B.FUNNEL_ORIG, hex(st(uc, B.S_FSITE))
    assert st(uc, B.S_FINST) == 1
    assert st(uc, B.S_EGLW) == B.EGL_WAIT_CLIENT
    assert st(uc, B.S_FLAGS) == 2, st(uc, B.S_FLAGS)
    assert st(uc, B.S_MAGIC) == B.STATE_MAGIC
    assert u32(uc, B.GUARD_VA) == 0
    print("installer: key site bl, funnel b.w, S_FSITE/S_FINST=1, "
          "S_EGLW=0x8490f872, S_FLAGS=2 (menu closed)")

    # ---- part 1b: key half (b748ec5b scenarios) ------------------------
    run(uc, B.KEYSCAN_SITE)
    assert st(uc, B.S_OPEN) == 0
    press_afae(uc)
    assert st(uc, B.S_OPEN) == 1 and st(uc, B.S_SEL) == 0
    assert st(uc, B.S_FLAGS) & 1 == 1
    assert u32(uc, B.GUARD_VA) == 0, "open must not clear the guard"
    print("AF/AE in playback: open=1, sel=0, guard preserved")

    for want in (1, 2, 0, 1):
        press_afae(uc)
        assert st(uc, B.S_SEL) == want, (want, st(uc, B.S_SEL))
    assert st(uc, B.S_DPOS) == 4
    print("AF/AE cycles sel 1,2,0,1 (steps=4)")

    # ---- part 2: display hook -----------------------------------------
    # menu open + sel=1: the next funnel entry must freeze and draw.
    assert st(uc, B.S_FLAGS) & 1 == 1
    uc.mem_write(B.STATE_VA + B.S_SEL, struct.pack("<I", 1))
    idx = funnel(uc, idx=1)
    assert idx == 1, hex(idx)                       # front index kept
    assert counter(uc, 0) == 1, counter(uc, 0)      # eglWaitClient once
    assert counter(uc, 2) == 0, "eglWaitGL called!"
    assert counter(uc, 1) == 0, "eglSwapBuffers must not run when suppressing"
    assert st(uc, B.S_DRAWS) == 1, st(uc, B.S_DRAWS)
    assert st(uc, B.S_S) == S_RECORD, hex(st(uc, B.S_S))
    assert st(uc, B.S_FRONT) == 1
    assert st(uc, B.S_BUFB) == SURF_B
    for buf in (SURF_A, SURF_B):
        assert px(uc, buf, B.BOX_X + 10, B.BOX_Y + 10) == B.COL_BG
        assert px(uc, buf, B.BOX_X + 1, B.BOX_Y + 1) == B.COL_WHITE
        assert px(uc, buf, B.BOX_X + 1, B.BOX_Y + B.BOX_H - 2) == B.COL_WHITE
        # row 0 unselected, row 1 selected (sel=1)
        assert px(uc, buf, B.BAR_X + 20, B.BAR_Y0 + 10) == B.COL_BAR
        assert px(uc, buf, B.BAR_X + 20, B.BAR_Y0 + B.BAR_DY + 10) \
            == B.COL_BAR_SEL
        assert px(uc, buf, B.BAR_X + 2, B.BAR_Y0 + 10) == B.COL_BAR
        assert px(uc, buf, B.BAR_X + 2, B.BAR_Y0 + B.BAR_DY + 10) \
            == B.COL_WHITE                       # marker on the selected row
    print("funnel: freeze, index kept, eglWaitClient=1, eglWaitGL=0, "
          "draws=1, box/borders/bars/marker pixels OK in both buffers")

    import hashlib
    white, hashes = [], []
    for row in range(B.ROWS):
        y = B.BAR_Y0 + row * B.BAR_DY + B.TEXT_DY0
        white.append(window_white(uc, SURF_A, B.TEXT_X, y, 168,
                                  B.GLYPH_H * B.SCALE))
        crop = bytes(uc.mem_read(SURF_A + y * STRIDE + B.TEXT_X * 4, 168 * 4))
        hashes.append(hashlib.sha256(crop).hexdigest())
    assert all(n > 0 for n in white), white
    assert len(set(hashes)) == 3, hashes            # three different labels
    assert window_white(uc, SURF_A, 600, B.BAR_Y0 + B.TEXT_DY0, 20, 20) == 0
    print(f"text: white pixels per row {white}, distinct bitmaps, "
          "control area empty")

    # second entry with the same selection: idempotent, draws increments
    img_a = bytes(uc.mem_read(SURF_A, STRIDE * B.PANEL_H))
    idx = funnel(uc, idx=0)
    assert idx == 0
    assert st(uc, B.S_DRAWS) == 2
    assert bytes(uc.mem_read(SURF_A, STRIDE * B.PANEL_H)) == img_a
    print("second entry: same pixels (idempotent), draws=2, index 0 kept")

    # selection change moves the highlight
    uc.mem_write(B.STATE_VA + B.S_SEL, struct.pack("<I", 2))
    funnel(uc)
    for buf in (SURF_A, SURF_B):
        assert px(uc, buf, B.BAR_X + 20, B.BAR_Y0 + 10) == B.COL_BAR
        assert px(uc, buf, B.BAR_X + 20, B.BAR_Y0 + 2 * B.BAR_DY + 10) \
            == B.COL_BAR_SEL
    assert st(uc, B.S_DRAWS) == 3
    print("sel=2: highlight moved to row 2")

    # ---- part 3: pass-through paths -----------------------------------
    # (a) menu closed: the real firmware body must run and the index update.
    uc.mem_write(B.STATE_VA + B.S_FLAGS, struct.pack("<I", 2))
    before = counter(uc, 0)
    uc.mem_write(0x90000000, struct.pack("<I", 0))   # caller zeroes [sp]
    run(uc, B.FUNNEL_SITE, r0=0x097AA200, r1=0x90000000, r2=0x07DF5BBC)
    assert counter(uc, 1) == 1, "real funnel did not run"
    assert u32(uc, 0x90000000) == 0, "funnel index not written"
    assert counter(uc, 0) == before, "must not drain with the menu closed"
    assert st(uc, B.S_DRAWS) == 3
    print("menu closed: real funnel body runs (eglSwapBuffers=1, idx=0), "
          "no drain, draws unchanged")

    # (b) unverified layout (wrong width): pass through, no draw.
    uc.mem_write(B.STATE_VA + B.S_FLAGS, struct.pack("<I", 3))
    uc.mem_write(S_RECORD + 0x08, struct.pack("<H", 720))
    assert funnel(uc) == 0
    assert counter(uc, 1) == 2 and counter(uc, 0) == before
    assert st(uc, B.S_DRAWS) == 3
    uc.mem_write(S_RECORD + 0x08, struct.pack("<H", B.PANEL_W))
    print("layout gate: width 720 -> pass-through, no draw")

    # (c) misaligned surface pointer: pass through, no draw.
    uc.mem_write(SCREEN_CTX + 0x2C, struct.pack("<I", S_RECORD + 2))
    assert funnel(uc) == 0
    assert st(uc, B.S_DRAWS) == 3
    uc.mem_write(SCREEN_CTX + 0x2C, struct.pack("<I", S_RECORD))
    print("surface gate: misaligned S -> pass-through, no draw")

    # ---- part 4: close, reload, ks untouched --------------------------
    uc.mem_write(B.GUARD_VA, struct.pack("<I", 0x600D0001))
    press_playback(uc)
    assert st(uc, B.S_FLAGS) & 1 == 0 and st(uc, B.S_CLOSE) == 1
    assert u32(uc, B.GUARD_VA) == 0
    print("playback exit: menu closed, close=1, guard cleared (reload next)")

    ks_after = bytes(uc.mem_read(B.KEY_STATE, 0x54))
    for i, (a, b) in enumerate(zip(ks_before, ks_after)):
        if i in (0, 1, 2, 3, 0x0C, 0x0D, 0x0E, 0x0F):
            continue                       # words the test itself drives
        assert a == b, (hex(i), a, b)
    print("ks writes: none outside the key words the test itself set")

    # ---- part 5: memory writes stay inside RAM the project owns --------
    writes: list[int] = []

    def on_write(uc_, access, address, size, value, user):
        writes.append(address)

    uc2 = make_uc()
    run(uc2, B.INST_VA)                  # patch the sites first
    uc2.hook_add(UC_HOOK_MEM_WRITE, on_write)
    uc2.mem_write(B.STATE_VA + B.S_FLAGS, struct.pack("<I", 3))
    uc2.mem_write(B.STATE_VA + B.S_SEL, struct.pack("<I", 0))
    uc2.mem_write(S_RECORD + 0x0E, struct.pack("<H", 1))
    run(uc2, B.FUNNEL_SITE, r0=0x097AA200, r1=0x90000000, r2=0x07DF5BBC)
    allowed = [(B.STATE_VA, B.STATE_VA + 0x80), (SURF_A, SURF_A + STRIDE * B.PANEL_H),
               (SURF_B, SURF_B + STRIDE * B.PANEL_H), (0x90000000, 0x90000004),
               (COUNTERS, COUNTERS + 4), (STACK - 0x400, STACK + 0x100),
               (DISP_STATE, DISP_STATE + 8)]
    for a in writes:
        assert any(lo <= a < hi for lo, hi in allowed), hex(a)
    print(f"write set: {len(writes)} stores, all inside state/scanout/stack/"
          "funnel bookkeeping")

    print("MENU TEXT STUB+SWAP SIM PASS")


def build_report() -> dict:
    import json
    return json.load(open(B.REPORT, encoding="utf-8"))


if __name__ == "__main__":
    main()
