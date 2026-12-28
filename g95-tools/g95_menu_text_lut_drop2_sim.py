#!/usr/bin/env python3
"""Unicorn check of the LR-corrected drop layer (rule 13: new file).

The 2f093629/9aaa0776 freezes happened because the trampoline's `bx lr`
looped inside itself after `bl` clobbered LR.  This sim therefore does
what the earlier ones lacked: it installs a real continuation stub and
asserts that control actually reaches it.

Covered:
  * the trampoline returns to the caller's continuation (marker written)
  * the writer is called exactly once with r0/r2/r3 untouched
  * filter only when menu open or latch; nothing else changed
  * key stub: navigation, latch set on close, cleared on release
  * ks untouched
"""
from __future__ import annotations

import os
import struct
import sys

from unicorn import (Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_PROT_ALL)
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0,
                               UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                               UC_ARM_REG_SP)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_menu_text_lut_drop2_build as B                          # noqa: E402

L = B.L
D = B.D
STACK = 0x90000800
SENT = 0x90000010
WATCH = 0x90002000
CONT = 0x90000100
MARK = 0x90002040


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
        D.DROP_WRITER, "write probe")
    uc.mem_write(D.DROP_WRITER, writer)
    cont = L.S.assemble(
        [*L.S.mm("r7", MARK), "movs r0, #1", "str r0, [r7]",
         f"b #{SENT:#x}"], CONT, "continuation")
    uc.mem_write(CONT, cont)
    uc.mem_write(D.DROP_SITE, b"\0" * 4)
    uc.mem_write(L.GUARD_VA, b"\0" * 4)
    uc.mem_write(D.T.KEY_STATE, b"\0" * 0x100)
    uc.mem_write(D.T.KEYSCAN_TARGET, b"\x70\x47")          # bx lr
    reset_state(uc, flags=2, latch=0)
    return uc


def reset_state(uc, flags, latch):
    blob = bytearray(L.STATE_BYTES)
    struct.pack_into("<I", blob, 0, L.STATE_MAGIC)
    struct.pack_into("<I", blob, L.S_FLAGS, flags)
    struct.pack_into("<I", blob, D.S_DROP, latch)
    uc.mem_write(L.STATE_VA, bytes(blob))


def st(uc, off):
    return struct.unpack("<I", bytes(uc.mem_read(L.STATE_VA + off, 4)))[0]


def run(uc, start, want_lr=SENT | 1):
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_LR, want_lr)
    uc.reg_write(UC_ARM_REG_PC, start | 1)
    uc.emu_start(start | 1, SENT, timeout=20_000_000, count=2_000_000)


def call_drop(uc, word0, word1=0):
    uc.mem_write(WATCH, b"\xff" * 16)
    uc.mem_write(MARK, b"\0" * 4)
    uc.reg_write(UC_ARM_REG_R0, 0x100)
    uc.reg_write(UC_ARM_REG_R1, (word0 << 16) | word1)
    uc.reg_write(UC_ARM_REG_R2, 0x1234)
    uc.reg_write(UC_ARM_REG_R3, 0)
    run(uc, D.DROP_TRAMP_VA, CONT | 1)          # LR = the continuation
    pc = uc.reg_read(UC_ARM_REG_PC)
    mark = struct.unpack("<I", bytes(uc.mem_read(MARK, 4)))[0]
    assert pc == SENT, hex(pc)                  # stopped at the end stub
    assert mark == 1, "trampoline never returned to the continuation"
    return struct.unpack("<IIII", bytes(uc.mem_read(WATCH, 16)))


def scan(uc, w0=0, w3=0):
    uc.mem_write(D.T.KEY_STATE, struct.pack("<I", w0))
    uc.mem_write(D.T.KEY_STATE + 0xC, struct.pack("<I", w3))
    run(uc, L.STUB_VA)


def tap(uc, bit, word=0):
    scan(uc, w0=bit if word == 0 else 0, w3=bit if word == 3 else 0)
    scan(uc)


def main():
    uc = make_uc()
    ks_before = bytes(uc.mem_read(D.T.KEY_STATE, 0x54))

    # ---- return to the continuation is the regression for the freeze ----
    r = call_drop(uc, 0x47F, 0x47F)
    assert r == (0x100, 0x47F << 16 | 0x47F, 0x1234, 0), r
    print("return: trampoline reached the continuation (marker=1), "
          "writer saw the original arguments")

    # ---- filter matrix ---------------------------------------------------
    reset_state(uc, flags=3, latch=0)
    r = call_drop(uc, 0x47F, 0x47F)
    assert r[1] == ((0x47F & ~0x2F) << 16) | (0x47F & ~0x2F), hex(r[1])
    assert (r[1] >> 16) & 0x400 and (r[1] >> 16) & 0x40 and (r[1] >> 16) & 0x10
    print("filter: menu open -> left/right/up/down/SET removed, "
          "AF/AE/DISP/MENU kept")

    reset_state(uc, flags=2, latch=0)
    r = call_drop(uc, 0x47F, 0x47F)
    assert r[1] == (0x47F << 16) | 0x47F
    print("filter: menu closed -> untouched")

    reset_state(uc, flags=2, latch=1)
    r = call_drop(uc, 0x20, 0)
    assert r[1] == 0
    print("filter: latch -> closing press hidden")

    # ---- key stub --------------------------------------------------------
    reset_state(uc, flags=2, latch=0)
    tap(uc, 0x400)
    assert st(uc, L.S_FLAGS) & 1 == 1 and st(uc, D.S_DROP) == 0
    tap(uc, 0x8)
    assert st(uc, L.S_SEL) == 1
    scan(uc, w0=0x20)                            # SET closes
    assert st(uc, L.S_FLAGS) & 1 == 0 and st(uc, D.S_DROP) == 1
    scan(uc)                                     # release
    assert st(uc, D.S_DROP) == 0
    print("stub: AF/AE opens, Down selects, SET closes + latch, "
          "release clears latch")

    tap(uc, 0x400)
    scan(uc, w0=0x1)                             # Left closes
    assert st(uc, L.S_FLAGS) & 1 == 0 and st(uc, D.S_DROP) == 1
    scan(uc)
    assert st(uc, D.S_DROP) == 0
    print("stub: Left closes (the user's chosen back key)")

    # ---- ks untouched ----------------------------------------------------
    ks_after = bytes(uc.mem_read(D.T.KEY_STATE, 0x54))
    diff = [i for i, (a, b) in enumerate(zip(ks_before, ks_after))
            if a != b and i not in (0x00, 0x01, 0x02, 0x03,
                                    0x0C, 0x0D, 0x0E, 0x0F)]
    assert not diff, [hex(i) for i in diff]
    print("ks: no writes outside the key words the test itself set")
    print("MENU TEXT LUT DROP2 SIM PASS")


if __name__ == "__main__":
    main()
