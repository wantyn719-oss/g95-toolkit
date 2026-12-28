#!/usr/bin/env python3
"""Unicorn check of the 24-look menu: key stub, scroll window, font draw."""
from __future__ import annotations

import os
import struct
import sys

from unicorn import (Uc, UC_ARCH_ARM, UC_MODE_THUMB,
                     UC_PROT_ALL, UC_HOOK_CODE)
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                               UC_ARM_REG_SP)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_menu_draw_build as B                                  # noqa: E402

STACK = 0x90000800
SENT = 0x90000010
S_REC = 0x0639B000
EGL_CALLS = []
LOG_CALLS = []
SURFACE = 0x11223344
IDXP = 0x90000700
FB_B = 0xD0100000
FB_A = 0xD0000000
SCALE = 4
CELL_W = 24
ROW_X = 288
ROW_Y0 = 224
ROW_W = 448
ROW_H = 48
TEXT_X = 320
TEXT_DY = 10


def make_uc():
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((B.KEYSCAN_SITE & ~0xFFFF, 0x10000), (0x84000000, 0x100000),
                       (B.DCACHE_FLUSH & ~0xFFFF, 0x10000),
                       (0x84150000, 0x3000), (B.EVENT_HOOK & ~0xFFFF, 0x10000),
                       (0x847C0000, 0x2000), (0x847D0000, 0x20000),
                       (B.UI_HOOK & ~0xFFFF, 0x10000), (0x848DE000, 0x1000),
                       (0x8490F000, 0x1000), (0x06250000, 0x10000),
                       (0x06390000, 0x10000), (0x07F9F000, 0x1000),
                       (0xD0000000, 0x600000), (0x90000000, 0x1000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    uc.mem_write(B.PLUGIN_LOAD, open(B.OUT, "rb").read())
    blob = bytearray(B.STATE_BYTES)
    struct.pack_into("<II", blob, 0, B.STATE_MAGIC, 0)
    # First load default (auto-open off): playback mode only, no menu bit.
    struct.pack_into("<I", blob, B.S_FLAGS, 2)
    uc.mem_write(B.STATE_VA, bytes(blob))
    uc.mem_write(B.GUARD_VA, b"\0" * 4)
    uc.mem_write(B.KEY_STATE, b"\0" * 0x100)
    uc.mem_write(B.KEYSCAN_TARGET, b"\x70\x47")
    # Installer verification calls the firmware's raw cache helpers (ARM code,
    # entered with blx): a bare `bx lr` keeps the sim on the state logic.
    uc.mem_write(B.DCACHE_FLUSH, b"\x1e\xff\x2f\xe1")
    uc.mem_write(B.ICACHE_INV, b"\x1e\xff\x2f\xe1")
    # FS log call: record (src, len, path) and return without touching FS.
    LOG_CALLS.clear()
    uc.mem_write(B.LOG_VA, b"pG")
    uc.hook_add(UC_HOOK_CODE,
                lambda u, a, _s, _d: LOG_CALLS.append(
                    (u.reg_read(UC_ARM_REG_R0), u.reg_read(UC_ARM_REG_R1),
                     u.reg_read(UC_ARM_REG_R2))),
                begin=B.LOG_VA, end=B.LOG_VA)
    # surface record: idx 0, stride 4096, bufA/bufB
    rec = bytearray(0x40)
    struct.pack_into("<I", rec, 0x04, SURFACE)
    struct.pack_into("<HHH", rec, 0x08, 1024, 768, 4096)
    struct.pack_into("<H", rec, 0x0E, 0)
    struct.pack_into("<II", rec, 0x10, FB_A, FB_B)
    uc.mem_write(S_REC, bytes(rec))
    uc.mem_write(B.SCREEN_CTX + 0x2C, struct.pack("<I", S_REC))
    uc.mem_write(IDXP, struct.pack("<H", 0))
    uc.mem_write(B.FUNNEL_CONT, b"\x70\xbd")          # pop {r4,r5,r6,pc}
    uc.mem_write(B.EGL_WAIT_CLIENT, b"pG")  # Thumb bx lr
    uc.hook_add(UC_HOOK_CODE,
                lambda _u, a, _s, _d: EGL_CALLS.append(a),
                begin=B.EGL_WAIT_CLIENT, end=B.EGL_WAIT_CLIENT)
    return uc


def st(uc, off):
    return struct.unpack("<I", bytes(uc.mem_read(B.STATE_VA + off, 4)))[0]


def wr(uc, off, value):
    uc.mem_write(B.STATE_VA + off, struct.pack("<I", value))


def run(uc, start, r0=0, r1=0, r2=0, r3=0):
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_LR, SENT | 1)
    uc.reg_write(UC_ARM_REG_R0, r0)
    uc.reg_write(UC_ARM_REG_R1, r1)
    uc.reg_write(UC_ARM_REG_R2, r2)
    uc.reg_write(UC_ARM_REG_R3, r3)
    uc.reg_write(UC_ARM_REG_PC, start | 1)
    uc.emu_start(start | 1, SENT, timeout=20_000_000, count=8_000_000)
    return uc.reg_read(UC_ARM_REG_PC)


def key(uc, w0, w3):
    uc.mem_write(B.KEY_STATE, struct.pack("<I", w0))
    uc.mem_write(B.KEY_STATE + 0xC, struct.pack("<I", w3))
    return run(uc, B.STUB_VA)


def look_ptr(i):
    return 0 if i == 0 else B.look_table_va(i)


def prime_installer(uc):
    """Firmware hook sites with their original words + a SYNC stub.

    The installer walks the normal patch path (not the stale-hook restore) and
    its cache sync is stubbed: the sim checks the installer's state/log logic,
    not the coprocessor sequence.
    """
    uc.mem_write(B.KEYSCAN_SITE, struct.pack("<I", B.KEYSCAN_ORIG))
    uc.mem_write(B.FUNNEL_SITE, struct.pack("<I", B.FUNNEL_ORIG))
    uc.mem_write(B.CONSUMER_HOOK, struct.pack("<I", B.CONSUMER_ORIG))
    uc.mem_write(B.LIVE_HOOK, struct.pack("<I", B.LIVE_ORIG))
    uc.mem_write(B.STILL_HOOK, struct.pack("<I", B.STILL_ORIG))
    uc.mem_write(B.UI_HOOK, struct.pack("<I", B.UI_ORIG_WORD))
    uc.mem_write(B.EVENT_HOOK, struct.pack("<I", B.EVENT_ORIG_WORD))
    uc.mem_write(B.SYNC_VA, b"pG")          # bx lr


def check_look(uc, sel, serial):
    assert st(uc, B.S_SEL) == sel, (sel, st(uc, B.S_SEL))
    assert st(uc, B.S_LOOKPTR) == look_ptr(sel)
    assert st(uc, B.S_LOOKFLAGS) == B.LOOK_FLAGS[sel]
    assert st(uc, B.S_SERIAL) == serial, (serial, st(uc, B.S_SERIAL))
    assert st(uc, B.S_DIRTY) == 1
    win = st(uc, B.S_WIN)
    assert 0 <= win <= B.LOOK_COUNT - 3, win
    assert sel - 2 <= win <= sel, (sel, win)


def ref_white(text):
    """(x,y) offsets of the white font pixels at scale 4."""
    out = []
    for ci, ch in enumerate(text):
        if ch.islower():
            ch = ch.upper()
        if ch not in B.FONT5X7:
            ch = " "
        for gy, row in enumerate(B.FONT5X7[ch]):
            bits = int(row, 2)
            for gx in range(5):
                if bits & (1 << (4 - gx)):
                    out.append((ci * CELL_W + gx * SCALE, gy * SCALE))
    return out


def px(fb, x, y):
    return struct.unpack("<I", bytes(
        uc0.mem_read(fb + y * 4096 + x * 4, 4)))[0]


uc0 = None


def check_row(fb, row, item, bg, x0=TEXT_X):
    text = B.LOOK_TEXTS[item]
    y0 = ROW_Y0 + row * 80 + TEXT_DY
    white = ref_white(text)
    assert white
    for (wx, wy) in (white[0], white[len(white) // 2], white[-1]):
        for dx, dy in ((0, 0), (SCALE - 1, 0), (0, SCALE - 1), (SCALE - 1, SCALE - 1)):
            assert px(fb, x0 + wx + dx, y0 + wy + dy) == 0xFFFFFFFF, \
                (hex(fb), text, wx, wy, dx, dy)
    white_set = set(white)
    # A glyph pixel that is clear in the font keeps the background, whole
    # SCALE x SCALE block included.
    for tx in range(0, len(text) * CELL_W, SCALE):
        if (tx, 0) not in white_set:
            for dx in range(SCALE):
                assert px(fb, x0 + tx + dx, y0) == bg, (hex(fb), text, tx, dx)
            break
    else:
        raise AssertionError(("no transparent pixel", text))


def main():
    global uc0
    uc = make_uc()
    uc0 = uc
    key(uc, 0, 0)
    assert st(uc, B.S_OPEN) == 0
    key(uc, 0x400, 0)                      # AF/AE opens only
    assert st(uc, B.S_OPEN) == 1 and st(uc, B.S_DIRTY) == 1
    assert st(uc, B.S_SEL) == 0 and st(uc, B.S_WIN) == 0
    assert st(uc, B.S_LOOKPTR) == 0
    key(uc, 0, 0)
    key(uc, 0x8, 0)                        # Down: 0 -> 1 (Acros, flags=5)
    check_look(uc, 1, 1)
    assert st(uc, B.S_LOOKFLAGS) == 5
    key(uc, 0, 0)
    key(uc, 0x8, 0)                        # Down: 1 -> 2 (Velvia, flags=7)
    check_look(uc, 2, 2)
    assert st(uc, B.S_LOOKFLAGS) == 7
    key(uc, 0, 0)
    key(uc, 0x8, 0)                        # Down: 2 -> 3, window scrolls
    check_look(uc, 3, 3)
    assert st(uc, B.S_WIN) == 1
    key(uc, 0, 0)
    key(uc, 0x4, 0)                        # Up: 3 -> 2
    check_look(uc, 2, 4)
    assert st(uc, B.S_WIN) == 1
    print("key stub: AF/AE opens, 25-item Up/Down, window scroll")

    # Wrap up from item 0 to the last item; the window follows.
    wr(uc, B.S_SEL, 0)
    wr(uc, B.S_WIN, 0)
    key(uc, 0, 0)
    key(uc, 0x4, 0)
    check_look(uc, B.LOOK_COUNT - 1, 5)
    assert st(uc, B.S_WIN) == B.LOOK_COUNT - 3
    key(uc, 0, 0)
    key(uc, 0x8, 0)                        # Wrap down to 0
    check_look(uc, 0, 6)
    assert st(uc, B.S_WIN) == 0
    print("key stub: selection wraps 0 -> 24 -> 0, window stays visible")

    # Full 25-step cycle: no look is skipped, serial is monotonic.
    wr(uc, B.S_SEL, 0)
    wr(uc, B.S_WIN, 0)
    wr(uc, B.S_SERIAL, 0)
    key(uc, 0, 0)
    for i in range(1, B.LOOK_COUNT):
        key(uc, 0x8, 0)
        key(uc, 0, 0)
        check_look(uc, i, i)
    key(uc, 0x8, 0)
    key(uc, 0, 0)
    check_look(uc, 0, B.LOOK_COUNT)
    print("key stub: 25 steps cover every look, serial monotonic")

    uc.mem_write(B.GUARD_VA, struct.pack("<I", 0x600D0001))
    settle_before = st(uc, B.S_SETTLE)
    LOG_CALLS.clear()
    key(uc, 0x20, 0)                       # SET closes
    assert st(uc, B.S_FLAGS) & 1 == 0
    assert st(uc, B.S_CLOSE) == 1
    assert struct.unpack("<I", bytes(uc.mem_read(B.GUARD_VA, 4)))[0] == 0
    # Close reporter: snapshot before the menu bit is cleared, RAM only.  No
    # FS write happens in the key-scan context; the installer logs it later.
    assert st(uc, B.S_CREASON) == 2
    assert st(uc, B.S_CFLAGS) == 3 and st(uc, B.S_CFLAGS) & 1 == 1
    assert st(uc, B.S_CDIRTY) == 1 and st(uc, B.S_DIRTY) == 0
    assert st(uc, B.S_CARMED) == 0 and st(uc, B.S_CDRAWN) == 0
    assert st(uc, B.S_CW0) == 0x20 and st(uc, B.S_CW3) == 0
    assert st(uc, B.S_CSETTLE) == settle_before
    assert st(uc, B.S_LOGKIND) == 2 and st(uc, B.S_CLOSELOG) == 1
    assert LOG_CALLS == [], LOG_CALLS
    assert bytes(uc.mem_read(B.LOWBUF, B.STATE_BYTES)) == b"\0" * B.STATE_BYTES
    print("key stub: SET closes and clears the load guard")
    print("close log: SET close snapshots keys/settle/flags in RAM only")

    # settle window: first 60 swaps pass through, no eglWaitClient
    EGL_CALLS.clear()
    wr(uc, B.S_FLAGS, 3)
    wr(uc, B.S_DIRTY, 1)
    wr(uc, B.S_DRAWN, 0)
    wr(uc, B.S_SETTLE, 0)
    wr(uc, B.S_SWAPS, 0)
    for i in range(60):
        assert run(uc, B.SWAP_VA, SURFACE, IDXP) == SENT
        assert uc.reg_read(UC_ARM_REG_R0) == 0, i
    assert st(uc, B.S_SETTLE) == 60
    assert st(uc, B.S_SWAPS) == 60
    assert EGL_CALLS == [], EGL_CALLS
    assert run(uc, B.SWAP_VA, SURFACE, IDXP) == SENT
    assert uc.reg_read(UC_ARM_REG_R0) == 1
    assert st(uc, B.S_SWAPS) == 61 and st(uc, B.S_SETTLE) == 60
    assert len(EGL_CALLS) == 1, EGL_CALLS
    print("settle: 60 passes, no EGL; 61st suppresses and waits")
    print("swap counter: entry count advances independently of settle")

    # swap with menu open: freeze + draw into both buffers (idx 0)
    wr(uc, B.S_SETTLE, 60)
    wr(uc, B.S_DRAWN, 0)
    wr(uc, B.S_DRAWS, 0)
    wr(uc, B.S_FLAGS, 3)
    wr(uc, B.S_SEL, 2)
    wr(uc, B.S_WIN, 0)
    wr(uc, B.S_DIRTY, 1)
    assert run(uc, B.SWAP_VA, SURFACE, IDXP) == SENT
    assert uc.reg_read(UC_ARM_REG_R0) == 1
    assert struct.unpack("<H", bytes(uc.mem_read(IDXP, 2)))[0] == 0
    assert st(uc, B.S_DIRTY) == 0 and st(uc, B.S_DRAWS) == 1
    for fb in (FB_A, FB_B):
        assert px(fb, 300, 200) == 0x101020FF
        assert px(fb, 300, 192) == 0xFFFFFFFF
        bgs = [0x303030FF, 0x303030FF, 0x204080FF]
        for i in range(3):
            assert px(fb, 300, ROW_Y0 + 2 + i * 80) == bgs[i]
            check_row(fb, i, i, bgs[i])
    print("swap: frozen, both buffers hold 3 rows of font-rendered strings")

    # Scrolled window: items 3..5, bottom row selected.
    wr(uc, B.S_SEL, 5)
    wr(uc, B.S_WIN, 3)
    wr(uc, B.S_DIRTY, 1)
    wr(uc, B.S_DRAWN, 0)
    assert run(uc, B.SWAP_VA, SURFACE, IDXP) == SENT
    for fb in (FB_A, FB_B):
        for i in range(3):
            bg = 0x204080FF if i == 2 else 0x303030FF
            assert px(fb, 300, ROW_Y0 + 2 + i * 80) == bg
            check_row(fb, i, 3 + i, bg)
    print("swap: scrolled window shows items 3..5 with item 5 highlighted")

    # Hold the menu open: eglWaitClient is called every frame; after the
    # safety cap the hook releases the swap and closes the menu.
    wr(uc, B.S_HOLD, 0)
    rets = []
    for i in range(B.HOLD_FRAMES + 2):
        assert run(uc, B.SWAP_VA, SURFACE, IDXP) == SENT
        rets.append(uc.reg_read(UC_ARM_REG_R0))
    assert rets[0] == 1 and rets[B.HOLD_FRAMES - 1] == 1
    assert rets[-1] == 0, rets[-3:]
    assert st(uc, B.S_FLAGS) & 1 == 0
    assert st(uc, B.S_CREASON) == 3
    print("swap hold: eglWaitClient each frame; cap releases the swap")
    print("swap hold: cap records reason 3")

    # menu closed: return 0, no draw
    wr(uc, B.S_FLAGS, 2)
    assert run(uc, B.SWAP_VA, SURFACE, IDXP) == SENT
    assert uc.reg_read(UC_ARM_REG_R0) == 0
    print("swap: menu closed returns 0")

    # trampoline, closed: replays prologue and reaches the funnel continuation
    assert run(uc, B.TRAMP_VA, SURFACE, IDXP) == SENT
    print("trampoline: closed path replays prologue and returns")

    # LUT stub: table pointer in state -> 729 words + flags/mode/signature
    section = 0x0639C000
    table = B.look_table_va(2)              # Velvia 50
    uc.mem_write(section, bytes((0xAA,)) * 0x1000)
    wr(uc, B.S_LOOKPTR, table)
    wr(uc, B.S_LOOKFLAGS, 7)
    wr(uc, B.S_SERIAL, 0x00123456)
    assert run(uc, B.LUT_STUB_VA, section, 0) == SENT
    assert uc.mem_read(section + 4, 1)[0] == 7
    assert uc.mem_read(section + 8, 4) == struct.pack("<I", 7)
    assert bytes(uc.mem_read(section + 0xC, 2916)) == bytes(uc.mem_read(table, 2916))
    assert struct.unpack("<I", bytes(uc.mem_read(section + 0xC + 2916, 4)))[0] == 0x4C123456
    assert struct.unpack("<I", bytes(uc.mem_read(section + 0xC + 2916 + 4, 4)))[0] == 0x4C335800
    print("LUT stub: flags=7, mode=7, 729 words copied, serial signature 0x4C123456/0x4C335800")

    wr(uc, B.S_LOOKPTR, B.look_table_va(1))  # Acros 100
    wr(uc, B.S_LOOKFLAGS, 5)
    wr(uc, B.S_SERIAL, 0x00123457)
    assert run(uc, B.LUT_STUB_VA, section, 0) == SENT
    assert uc.mem_read(section + 4, 1)[0] == 5
    assert bytes(uc.mem_read(section + 0xC, 2916)) == bytes(
        uc.mem_read(B.look_table_va(1), 2916))
    assert struct.unpack("<I", bytes(uc.mem_read(section + 0xC + 2916, 4)))[0] == 0x4C123457
    assert struct.unpack("<I", bytes(uc.mem_read(section + 0xC + 2916 + 4, 4)))[0] == 0x4C335800
    print("LUT stub: Acros uses flags=5, its table, and a new signature serial")
    assert bytes(uc.mem_read(B.STOCK_BUF, 0x100)) == bytes((0xAA,)) * 0x100
    uc.mem_write(section, bytes((0xBB,)) * 0x1000)
    wr(uc, B.S_LOOKPTR, 0)
    assert run(uc, B.LUT_STUB_VA, section, 0) == SENT
    assert bytes(uc.mem_read(section, 0x100)) == bytes((0xAA,)) * 0x100
    print("LUT stub: NULL pointer restores the saved stock section")

    # Consumer sanitizer: menu open -> scratch copy with 0x2f cleared;
    # the persistent state (serial) must not be touched.
    from keystone import Ks, KS_ARCH_ARM, KS_MODE_THUMB
    ks = Ks(KS_ARCH_ARM, KS_MODE_THUMB)
    cont, _ = ks.asm(
        "movw r12,#0x0780; movt r12,#0x9000; str r0,[r12]; "
        "pop {r4,r5,r6,r7,r8,pc}", 0x84151152)
    uc.mem_write(0x84151152, bytes(cont))
    source = 0x0639B100
    payload = bytes((i * 7) & 0xFF for i in range(0x54))
    uc.mem_write(source, payload)
    uc.mem_write(source, struct.pack("<II", 0x24, 0x24))
    wr(uc, B.S_FLAGS, 1)
    wr(uc, B.S_DRAWN, 1)
    wr(uc, B.S_SERIAL, 0x0000BEEF)
    assert run(uc, B.CONSUMER_VA, source, 0) == SENT
    passed = struct.unpack("<I", bytes(uc.mem_read(0x90000780, 4)))[0]
    assert passed == B.SCRATCH, hex(passed)
    scratch = bytes(uc.mem_read(B.SCRATCH, 0x54))
    assert struct.unpack_from("<II", scratch, 0) == (0, 0)
    assert struct.unpack_from("<II", bytes(uc.mem_read(source, 8)), 0) == (0x24, 0x24)
    assert scratch[8:] == payload[8:]
    assert st(uc, B.S_SERIAL) == 0x0000BEEF, hex(st(uc, B.S_SERIAL))
    print("consumer: menu open strips 0x2f from the copy, state/serial untouched")

    wr(uc, B.S_FLAGS, 0)
    uc.mem_write(source, struct.pack("<II", 0x24, 0x24))
    assert run(uc, B.CONSUMER_VA, source, 0) == SENT
    passed = struct.unpack("<I", bytes(uc.mem_read(0x90000780, 4)))[0]
    assert passed == source
    print("consumer: menu closed passes the original state pointer")

    load_release_test()
    auto_open_off_test()
    incident_set_close_test()
    installer_test()
    print("MENU DRAW SIM PASS")


def load_release_test():
    """Load-time release window: the Playback press that loaded the plugin
    must not be read as a fresh rising edge (NOVA wait_release)."""
    global uc0
    # Negative control: without the load window this is the 2026-12-13
    # incident (prev=0, armed=0 -> the held Playback reads as a rising edge).
    uc = make_uc()
    uc0 = uc
    wr(uc, B.S_FLAGS, 3)
    wr(uc, B.S_DIRTY, 1)
    wr(uc, B.S_ARMED, 0)
    key(uc, 0, 0x20)
    assert st(uc, B.S_FLAGS) == 0 and st(uc, B.S_CLOSE) == 1
    assert st(uc, B.S_CREASON) == 1 and st(uc, B.S_CDIRTY) == 1
    print("load window control: unmasked load press closes the menu (incident)")

    # State exactly as the installer leaves it on the first load: playback
    # mode + menu open, dirty, prev seeded from the live ks (Playback down),
    # release window armed.
    uc = make_uc()
    uc0 = uc
    wr(uc, B.S_FLAGS, 3)
    wr(uc, B.S_DIRTY, 1)
    wr(uc, B.S_CLOSE, 0)
    wr(uc, B.S_PREV_AF, 0)
    wr(uc, B.S_PREV_PLAY, 0x20)
    wr(uc, B.S_ARMED, 1)
    key(uc, 0, 0x20)                       # first scan after install, held
    assert st(uc, B.S_ARMED) == 1
    assert st(uc, B.S_FLAGS) & 1 == 1, hex(st(uc, B.S_FLAGS))
    assert st(uc, B.S_CLOSE) == 0
    assert st(uc, B.S_DIRTY) == 1
    key(uc, 0, 0x20)                       # still held: still masked
    assert st(uc, B.S_ARMED) == 1
    assert st(uc, B.S_FLAGS) == 3 and st(uc, B.S_CLOSE) == 0
    key(uc, 0x8, 0x20)                     # d-pad during the window: ignored
    assert st(uc, B.S_ARMED) == 1 and st(uc, B.S_SEL) == 0
    key(uc, 0, 0)                          # physically released
    assert st(uc, B.S_ARMED) == 0
    assert st(uc, B.S_FLAGS) == 3, hex(st(uc, B.S_FLAGS))
    assert st(uc, B.S_CLOSE) == 0 and st(uc, B.S_DIRTY) == 1
    # Only the next Playback press leaves playback and closes the menu.
    key(uc, 0, 0x20)
    assert st(uc, B.S_FLAGS) & 1 == 0
    assert st(uc, B.S_CLOSE) == 1
    # Playback close: reason 1, snapshot keeps DIRTY (only SET clears it).
    # S_CFLAGS is taken after the Playback toggle, so only bit0 remains.
    assert st(uc, B.S_CREASON) == 1
    assert st(uc, B.S_CFLAGS) == 1
    assert st(uc, B.S_CDIRTY) == 1 and st(uc, B.S_DIRTY) == 1
    assert st(uc, B.S_CW3) == 0x20 and st(uc, B.S_CW0) == 0
    assert st(uc, B.S_LOGKIND) == 2 and st(uc, B.S_CLOSELOG) == 1
    print("load window: held Playback masked, menu stays open, next press closes")
    print("close log: Playback close keeps DIRTY, records reason 1")

    # Same window with AF/AE held across the load: it must not open the menu.
    uc = make_uc()
    uc0 = uc
    wr(uc, B.S_FLAGS, 2)
    wr(uc, B.S_OPEN, 0)
    wr(uc, B.S_PREV_AF, 0x400)
    wr(uc, B.S_ARMED, 1)
    key(uc, 0x400, 0)
    assert st(uc, B.S_ARMED) == 1 and st(uc, B.S_OPEN) == 0
    assert st(uc, B.S_FLAGS) == 2
    key(uc, 0, 0)
    assert st(uc, B.S_ARMED) == 0 and st(uc, B.S_OPEN) == 0
    key(uc, 0x400, 0)                      # a real press still opens
    assert st(uc, B.S_OPEN) == 1 and st(uc, B.S_FLAGS) & 1 == 1
    print("load window: AF/AE held at load cannot open, next press opens")

    # One-shot post-install verification reload: the disarm scan proves the
    # patched site executes (S_HITS was bumped at stub entry), so it asks for a
    # single reload by clearing the guard -- and never a second time.
    uc = make_uc()
    uc0 = uc
    uc.mem_write(B.GUARD_VA, struct.pack("<I", 0x600D0001))
    wr(uc, B.S_ARMED, 1)
    wr(uc, B.S_RELOG, 0)
    wr(uc, B.S_PREV_AF, 0)
    wr(uc, B.S_PREV_PLAY, 0)
    key(uc, 0, 0)
    assert st(uc, B.S_ARMED) == 0 and st(uc, B.S_RELOG) == 1
    assert st(uc, B.S_HITS) == 1
    assert struct.unpack("<I", bytes(uc.mem_read(B.GUARD_VA, 4)))[0] == 0
    uc.mem_write(B.GUARD_VA, struct.pack("<I", 0x600D0001))
    wr(uc, B.S_ARMED, 1)                   # the reload re-arms the window
    key(uc, 0, 0)
    assert st(uc, B.S_ARMED) == 0 and st(uc, B.S_RELOG) == 1
    assert struct.unpack("<I", bytes(uc.mem_read(B.GUARD_VA, 4)))[0] == 0x600D0001
    print("verify reload: disarming asks for one reload, never a second")


def auto_open_off_test():
    """2026-12-13 second incident: with the verified trigger path the first
    load only enters playback mode, so a word0 0x20 rise at load cannot
    close anything."""
    uc = make_uc()
    assert st(uc, B.S_FLAGS) == 2
    key(uc, 0x20, 0)
    assert st(uc, B.S_FLAGS) == 2 and st(uc, B.S_CLOSE) == 0
    assert st(uc, B.S_CREASON) == 0 and st(uc, B.S_LOGKIND) == 0
    key(uc, 0, 0)
    key(uc, 0x20, 0)                       # menu still closed: still no-op
    assert st(uc, B.S_FLAGS) == 2 and st(uc, B.S_CLOSE) == 0
    print("auto-open off: stray SET at load cannot close")


def incident_set_close_test():
    """Reproduce the e682c067 log signature (S_CLOSE=1, S_DIRTY=0, S_FLAGS=0,
    no draw).  Code-level reconstruction of that log: a word0 0x20 rising
    edge closes the auto-opened menu (SET branch -> DIRTY=0, FLAGS=2), then a
    Playback rising edge toggles bit1 off without a second close (FLAGS=0).
    The new fields must name the branch and keep the pre-close values."""
    uc = make_uc()
    wr(uc, B.S_FLAGS, 3)                   # old auto-open preset
    wr(uc, B.S_DIRTY, 1)
    wr(uc, B.S_SETTLE, 42)                 # settle had not reached 60 yet
    wr(uc, B.S_PREV_AF, 0)
    LOG_CALLS.clear()
    key(uc, 0x20, 0)                       # word0 0x20 rising
    assert st(uc, B.S_FLAGS) == 2 and st(uc, B.S_CLOSE) == 1
    assert st(uc, B.S_DIRTY) == 0          # the log's decisive signature
    assert st(uc, B.S_CREASON) == 2
    assert st(uc, B.S_CFLAGS) == 3 and st(uc, B.S_CSETTLE) == 42
    assert st(uc, B.S_CDIRTY) == 1 and st(uc, B.S_CDRAWN) == 0
    assert st(uc, B.S_CW0) == 0x20 and st(uc, B.S_CW3) == 0
    assert LOG_CALLS == [], LOG_CALLS
    key(uc, 0, 0)
    key(uc, 0, 0x20)                       # Playback edge, menu already closed
    assert st(uc, B.S_FLAGS) == 0 and st(uc, B.S_CLOSE) == 1
    assert st(uc, B.S_DIRTY) == 0
    print("incident replay: SET-close signature CLOSE=1 DIRTY=0")


def installer_test():
    """The installer (postboot1 UI context) is the only writer.

    The close reporter leaves the snapshot in RAM; the reload that the guard
    clear triggers runs the installer, which copies the state -- snapshot
    fields included -- into the low FS buffer and logs it with S_LOGKIND=2.
    """
    global uc0
    # 1) Plain install: no close yet -> kind 1.
    uc = make_uc()
    uc0 = uc
    prime_installer(uc)
    LOG_CALLS.clear()
    assert run(uc, B.INST_VA) == SENT
    assert st(uc, B.S_INSTALL) == 1 and st(uc, B.S_DMAGIC) == B.TAIL_MAGIC
    # Verified, not assumed: the pre-write reads stay in S_*SITE, and both the
    # post-sync and the post-D-cache-flush reads hold our hook words.
    assert st(uc, B.S_SITE) == B.KEYSCAN_ORIG
    assert st(uc, B.S_FSITE) == B.FUNNEL_ORIG
    assert st(uc, B.S_CSITE) == B.CONSUMER_ORIG
    for off, va in ((B.S_KSW, B.KEYSCAN_SITE), (B.S_FSW, B.FUNNEL_SITE),
                    (B.S_CSW, B.CONSUMER_HOOK),
                    (B.S_KMEM, B.KEYSCAN_SITE), (B.S_FMEM, B.FUNNEL_SITE),
                    (B.S_CMEM, B.CONSUMER_HOOK)):
        assert st(uc, off) == struct.unpack(
            "<I", bytes(uc.mem_read(va, 4)))[0], (hex(off), hex(va))
    assert st(uc, B.S_KMEM) == struct.unpack(
        "<I", bytes(uc.mem_read(B.KEYSCAN_SITE, 4)))[0] == 0xDBE3F057
    assert st(uc, B.S_FMEM) == 0xBAAEF6F2 and st(uc, B.S_CMEM) == 0xB7D7F27F
    assert st(uc, B.S_FINST) == 1 and st(uc, B.S_CINST) == 1
    assert st(uc, B.S_LOGKIND) == 1 and st(uc, B.S_CLOSELOG) == 0
    assert LOG_CALLS == [(B.LOWBUF, B.STATE_BYTES,
                          B.PLUGIN_LOAD + B.PATH_OFF)], LOG_CALLS
    # The logged copy carries the verified words, not the pre-write reads.
    snap = bytes(uc.mem_read(B.LOWBUF, B.STATE_BYTES))
    assert struct.unpack_from("<I", snap, B.S_KMEM)[0] == 0xDBE3F057
    assert struct.unpack_from("<I", snap, B.S_SITE)[0] == B.KEYSCAN_ORIG
    assert bytes(uc.mem_read(B.LOWBUF, B.STATE_BYTES)) == \
        bytes(uc.mem_read(B.STATE_VA, B.STATE_BYTES))
    print("installer: plain install logs kind 1")

    # 1b) Negative control: a site that cannot be patched (a foreign word) must
    # report install=0 -- the flag follows the read-back, not the branch.
    uc = make_uc()
    uc0 = uc
    prime_installer(uc)
    uc.mem_write(B.FUNNEL_SITE, struct.pack("<I", 0xDEADBEEF))
    LOG_CALLS.clear()
    assert run(uc, B.INST_VA) == SENT
    assert st(uc, B.S_FSITE) == 0xDEADBEEF and st(uc, B.S_FMEM) == 0xDEADBEEF
    assert st(uc, B.S_FINST) == 0 and st(uc, B.S_INSTALL) == 1
    assert struct.unpack(
        "<I", bytes(uc.mem_read(B.FUNNEL_SITE, 4)))[0] == 0xDEADBEEF
    print("installer: unpatched site reports install 0 from the read-back")

    # 2) Close from the key-scan context, then the reload writes the snapshot.
    wr(uc, B.S_FLAGS, 3)
    wr(uc, B.S_DIRTY, 1)
    wr(uc, B.S_SETTLE, 45)
    wr(uc, B.S_SWAPS, 77)
    wr(uc, B.S_ARMED, 0)
    LOG_CALLS.clear()
    key(uc, 0x20, 0)                       # SET closes: RAM only
    assert LOG_CALLS == [], LOG_CALLS
    assert st(uc, B.S_CREASON) == 2 and st(uc, B.S_CLOSELOG) == 1
    assert st(uc, B.S_CSETTLE) == 45 and st(uc, B.S_CW0) == 0x20
    assert struct.unpack("<I", bytes(uc.mem_read(B.GUARD_VA, 4)))[0] == 0
    LOG_CALLS.clear()
    assert run(uc, B.INST_VA) == SENT
    assert st(uc, B.S_LOGKIND) == 2, st(uc, B.S_LOGKIND)
    assert LOG_CALLS == [(B.LOWBUF, B.STATE_BYTES,
                          B.PLUGIN_LOAD + B.PATH_OFF)], LOG_CALLS
    snap = bytes(uc.mem_read(B.LOWBUF, B.STATE_BYTES))
    assert struct.unpack_from("<I", snap, B.S_LOGKIND)[0] == 2
    assert struct.unpack_from("<I", snap, B.S_CLOSELOG)[0] == 1
    assert struct.unpack_from("<I", snap, B.S_CSETTLE)[0] == 45
    assert struct.unpack_from("<I", snap, B.S_CREASON)[0] == 2
    assert struct.unpack_from("<I", snap, B.S_CW0)[0] == 0x20
    assert struct.unpack_from("<I", snap, B.S_SWAPS)[0] == 77
    # The reload resets the per-load fields only; the snapshot survives it.
    assert st(uc, B.S_SETTLE) == 0 and st(uc, B.S_DRAWN) == 0
    assert st(uc, B.S_SWAPS) == 77 and st(uc, B.S_CLOSELOG) == 1
    assert st(uc, B.S_CSETTLE) == 45 and st(uc, B.S_CFLAGS) == 3
    print("installer: close snapshot logged from the UI context, kind 2")

    # 3) Body init does not reach the diagnostic tail: the tail magic keeps it
    # even when the state magic is gone.
    uc = make_uc()
    uc0 = uc
    prime_installer(uc)
    uc.mem_write(B.STATE_VA, struct.pack("<I", 0))
    wr(uc, B.S_DMAGIC, B.TAIL_MAGIC)
    wr(uc, B.S_SWAPS, 7)
    wr(uc, B.S_CLOSELOG, 1)
    wr(uc, B.S_CSETTLE, 33)
    wr(uc, B.S_CREASON, 1)
    LOG_CALLS.clear()
    assert run(uc, B.INST_VA) == SENT
    assert st(uc, B.S_CLOSE) == 0 and st(uc, B.S_FLAGS) == 2   # body re-inited
    assert st(uc, B.S_SWAPS) == 7 and st(uc, B.S_CLOSELOG) == 1
    assert st(uc, B.S_CSETTLE) == 33 and st(uc, B.S_CREASON) == 1
    assert st(uc, B.S_LOGKIND) == 2
    print("installer: body init keeps the diagnostic tail")

    # 4) A tail that is not ours is zeroed: leftover bytes cannot pose as a
    # close snapshot.
    uc = make_uc()
    uc0 = uc
    prime_installer(uc)
    wr(uc, B.S_SWAPS, 99)
    wr(uc, B.S_CLOSELOG, 1)
    wr(uc, B.S_CW0, 0x400)
    LOG_CALLS.clear()
    assert run(uc, B.INST_VA) == SENT
    assert st(uc, B.S_SWAPS) == 0 and st(uc, B.S_CLOSELOG) == 0
    assert st(uc, B.S_CW0) == 0 and st(uc, B.S_CREASON) == 0
    assert st(uc, B.S_RELOG) == 0
    assert st(uc, B.S_DMAGIC) == B.TAIL_MAGIC
    assert st(uc, B.S_LOGKIND) == 1
    print("installer: foreign tail magic is zeroed")


if __name__ == "__main__":
    main()
