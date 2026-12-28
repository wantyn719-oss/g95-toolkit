#!/usr/bin/env python3
"""Unicorn check of the key-consumption layer (rule 13: new file).

Two halves, both against the real image:

  * the drop trampoline (site 0x042D11C8): filters word0/1 0x2F only when
    the menu is open (flags bit0) or the one-shot latch is set; calls the
    original ring writer exactly once with r0/r2/r3 untouched;
  * the key stub: latch set on the closing press, cleared on the first
    scan with no 0x2F bits, navigation unchanged, ks read-only.
"""
from __future__ import annotations

import os
import struct
import sys

from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_MEM_WRITE, UC_MODE_THUMB,
                     UC_PROT_ALL)
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                               UC_ARM_REG_SP)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_menu_text_lut_drop_build as B                          # noqa: E402

L = B.L
STACK = 0x90000800
SENT = 0x90000010
WATCH = 0x90002000


def make_uc():
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((0x84000000, 0x200000), (0x847C0000, 0x2000),
                       (0x847D0000, 0x20000), (0x06250000, 0x10000),
                       (0x06390000, 0x10000), (0x90000000, 0x3000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    uc.mem_write(L.PLUGIN_LOAD, open(L.OUT, "rb").read())
    writer = L.S.assemble(
        ["push {r0-r7, lr}", *L.S.mm("r7", WATCH),
         "str r0, [r7]", "str r1, [r7, #4]", "str r2, [r7, #8]",
         "str r3, [r7, #12]", "pop {r0-r7, pc}"],
        B.DROP_WRITER, "write probe")
    uc.mem_write(B.DROP_WRITER, writer)
    uc.mem_write(B.DROP_SITE, b"\0" * 4)
    uc.mem_write(L.GUARD_VA, b"\0" * 4)
    uc.mem_write(B.T.KEY_STATE, b"\0" * 0x100)
    uc.mem_write(B.T.KEYSCAN_TARGET, b"\x70\x47")          # bx lr
    reset_state(uc, flags=2, latch=0)
    return uc


def reset_state(uc, flags, latch):
    blob = bytearray(L.STATE_BYTES)
    struct.pack_into("<I", blob, 0, L.STATE_MAGIC)
    struct.pack_into("<I", blob, L.S_FLAGS, flags)
    struct.pack_into("<I", blob, B.S_DROP, latch)
    uc.mem_write(L.STATE_VA, bytes(blob))


def st(uc, off):
    return struct.unpack("<I", bytes(uc.mem_read(L.STATE_VA + off, 4)))[0]


def run(uc, start, want_lr=SENT | 1):
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_LR, want_lr)
    uc.reg_write(UC_ARM_REG_PC, start | 1)
    uc.emu_start(start | 1, SENT, timeout=20_000_000, count=2_000_000)


def call_drop(uc, word0, word1=0):
    """Run the trampoline once; return (r0,r1,r2,r3) the writer saw."""
    uc.mem_write(WATCH, b"\xff" * 16)
    uc.reg_write(UC_ARM_REG_R0, 0x100)
    uc.reg_write(UC_ARM_REG_R1, (word0 << 16) | word1)
    uc.reg_write(UC_ARM_REG_R2, 0x1234)
    uc.reg_write(UC_ARM_REG_R3, 0)
    run(uc, B.DROP_TRAMP_VA, 0x42D11CC)
    return struct.unpack("<IIII", bytes(uc.mem_read(WATCH, 16)))


def scan(uc, w0=0, w3=0):
    uc.mem_write(B.T.KEY_STATE, struct.pack("<I", w0))
    uc.mem_write(B.T.KEY_STATE + 0xC, struct.pack("<I", w3))
    run(uc, L.STUB_VA)


def tap(uc, bit, word=0):
    scan(uc, w0=bit if word == 0 else 0, w3=bit if word == 3 else 0)
    scan(uc)


def main():
    uc = make_uc()
    ks_before = bytes(uc.mem_read(B.T.KEY_STATE, 0x54))

    # ---- trampoline: uninitialised state passes everything -------------
    uc.mem_write(L.STATE_VA, b"\0" * L.STATE_BYTES)
    r = call_drop(uc, 0x43F)                    # 0x400|0x20|0x10|0x8|0x4|0x2|0x1
    assert r[1] == (0x43F << 16), hex(r[1])
    print("drop: bad magic -> key event passes untouched")

    # ---- menu closed, no latch: passes ---------------------------------
    reset_state(uc, flags=2, latch=0)
    r = call_drop(uc, 0x43F)
    assert r[1] == (0x43F << 16) and r[0] == 0x100 and r[2] == 0x1234 and r[3] == 0
    print("drop: menu closed -> d-pad passes to the stock UI")

    # ---- menu open: 0x2F removed from both halves ----------------------
    reset_state(uc, flags=3, latch=0)
    r = call_drop(uc, 0x47F, 0x47F)             # + DISP 0x40
    assert r[1] == ((0x47F & ~0x2F) << 16) | (0x47F & ~0x2F), hex(r[1])
    assert (r[1] >> 16) & 0x400 and (r[1] >> 16) & 0x40 and (r[1] >> 16) & 0x10
    assert r[0] == 0x100 and r[2] == 0x1234 and r[3] == 0
    print("drop: menu open -> left/right/up/down/SET hidden, "
          "AF/AE, DISP, MENU kept")

    # ---- latch after close: same press hidden --------------------------
    reset_state(uc, flags=2, latch=1)
    r = call_drop(uc, 0x20)                     # the closing SET press
    assert r[1] == 0, hex(r[1])
    reset_state(uc, flags=2, latch=0)
    r = call_drop(uc, 0x0)                      # released
    assert r[1] == 0
    print("drop: one-shot latch hides the closing press, then stops")

    # ---- key stub: latch set on close, cleared on release --------------
    reset_state(uc, flags=2, latch=0)
    tap(uc, 0x400)                              # AF/AE opens
    assert st(uc, L.S_FLAGS) & 1 == 1
    assert st(uc, B.S_DROP) == 0
    tap(uc, 0x8)                                # Down -> sel 1
    assert st(uc, L.S_SEL) == 1
    assert st(uc, B.S_DROP) == 0                # open alone hides the key
    scan(uc, w0=0x20)                           # SET press scan
    assert st(uc, L.S_FLAGS) & 1 == 0
    assert st(uc, B.S_DROP) == 1, "closing press must be latched"
    scan(uc)                                    # release scan
    assert st(uc, B.S_DROP) == 0, "latch must clear on release"
    print("stub: SET closes -> latch=1; release scan -> latch=0")

    # ---- Left closes too, and is filtered ------------------------------
    tap(uc, 0x400)
    scan(uc, w0=0x1)                            # Left press scan
    assert st(uc, L.S_FLAGS) & 1 == 0
    assert st(uc, B.S_DROP) == 1
    scan(uc)
    assert st(uc, B.S_DROP) == 0
    r = call_drop(uc, 0x1)                      # left with latch 0 -> passes
    assert r[1] == (0x1 << 16)
    print("stub: Left closes as well; with latch 0 the stock UI sees it")

    # ---- Playback exit closes, latch stays clear -----------------------
    tap(uc, 0x400)
    tap(uc, 0x20, word=3)
    assert st(uc, L.S_FLAGS) == 0
    assert st(uc, B.S_DROP) == 0
    print("stub: Playback exit closes, no latch needed")

    # ---- ks untouched ---------------------------------------------------
    ks_after = bytes(uc.mem_read(B.T.KEY_STATE, 0x54))
    diff = [i for i, (a, b) in enumerate(zip(ks_before, ks_after))
            if a != b and i not in (0x00, 0x01, 0x02, 0x03,
                                    0x0C, 0x0D, 0x0E, 0x0F)]
    assert not diff, [hex(i) for i in diff]
    print("ks: no writes outside the key words the test itself set")
    print("MENU TEXT LUT DROP SIM PASS")


if __name__ == "__main__":
    main()
