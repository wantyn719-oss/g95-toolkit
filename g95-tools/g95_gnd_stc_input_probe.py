#!/usr/bin/env python3
"""G95 GND — read-only Unicorn probe of postboot2's still inputStream entry.

Runs the REAL 06_postboot2.bin code at 0x04E7AA3C with forged objects and
records every memory access to the page that `StcInputInfo+0x10` points at.

Goal: decide whether the function treats `StcInputInfo+0x10` as pixel data
(dereference / copy) or merely as an opaque pointer (null check only).

Everything is offline; nothing touches the camera.

Usage:  python g95-tools/g95_gnd_stc_input_probe.py
"""
from __future__ import annotations

import os
import struct
import sys

from unicorn import (Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_MEM_READ,
                     UC_HOOK_MEM_WRITE, UC_HOOK_CODE)
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R3, UC_ARM_REG_SP, UC_ARM_REG_LR,
                               UC_ARM_REG_PC)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PB2 = os.path.join(ROOT, "firmware", "decoded", "06_postboot2.bin")
PB2_BASE = 0x04C30000

THIS = 0x06000000          # forged controller object
INFO = 0x06010000          # forged StcInputInfo
BUFI = 0x06020000          # forged STC_BuffInfo
FRAME = 0x06040000         # page that info+0x10 points at
STACK = 0x06060000
SENT = 0x06070000


def main() -> int:
    code = open(PB2, "rb").read()
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    size = (len(code) + 0xFFF) & ~0xFFF
    uc.mem_map(PB2_BASE, size)
    uc.mem_write(PB2_BASE, code)
    for base, sz in ((THIS, 0x1000), (INFO, 0x1000), (BUFI, 0x1000),
                     (FRAME, 0x4000), (STACK, 0x4000), (SENT, 0x1000)):
        uc.mem_map(base, sz)

    # forge the controller object: state=2, flags 0x7C=1,0x7D=0,0x7E=0,0x7F=0
    uc.mem_write(THIS + 0x64, struct.pack("<I", 2))
    uc.mem_write(THIS + 0x7C, bytes([1, 0, 0, 0]))
    uc.mem_write(THIS + 0x88, struct.pack("<I", 0))     # skip the sub-call
    # forge StcInputInfo: +0x10 = FRAME, +0x84 = 0
    uc.mem_write(INFO + 0x10, struct.pack("<I", FRAME))
    uc.mem_write(INFO + 0x84, struct.pack("<I", 0))
    # forge BuffInfo: +0x20 = 0 (continue)
    uc.mem_write(BUFI + 0x20, b"\x00")

    accesses = []
    codes = []

    def on_mem(uc, access, address, size_, value, _ud):
        if FRAME <= address < FRAME + 0x4000:
            accesses.append((hex(uc.reg_read(UC_ARM_REG_PC)), access,
                             hex(address), size_))

    def on_code(uc, address, size_, _ud):
        codes.append(address)

    uc.hook_add(UC_HOOK_MEM_READ, on_mem, begin=FRAME, end=FRAME + 0x3FFF)
    uc.hook_add(UC_HOOK_MEM_WRITE, on_mem, begin=FRAME, end=FRAME + 0x3FFF)
    uc.hook_add(UC_HOOK_CODE, on_code)

    uc.reg_write(UC_ARM_REG_R0, THIS)
    uc.reg_write(UC_ARM_REG_R1, INFO)
    uc.reg_write(UC_ARM_REG_R2, BUFI)
    uc.reg_write(UC_ARM_REG_R3, 0)
    uc.reg_write(UC_ARM_REG_SP, STACK + 0x2000)
    uc.reg_write(UC_ARM_REG_LR, SENT | 1)

    entry = PB2_BASE + (0x04E7AA3C - PB2_BASE)
    print("entry 0x%08X (real postboot2 code)" % entry)
    try:
        uc.emu_start(entry, SENT, count=200000)
        err = None
    except Exception as exc:                      # noqa: BLE001
        err = str(exc)
    print("err=%s  pc=0x%08X  return r0=%d"
          % (err, uc.reg_read(UC_ARM_REG_PC), uc.reg_read(UC_ARM_REG_R0)))
    print("executed %d instructions" % len(codes))
    print("accesses to the info+0x10 frame page: %d" % len(accesses))
    for a in accesses[:20]:
        print("   pc=%s %s %s size=%d" % a)
    print()
    if not accesses:
        print("RESULT: StcInputInfo+0x10 is NOT dereferenced here "
              "(null-check only) -> it is an opaque handle/pointer passed on, "
              "not pixel data consumed by this function.")
    else:
        print("RESULT: StcInputInfo+0x10 IS dereferenced here "
              "-> it is consumed as data by this function.")
    # dump the last few PCs for context
    print("\nfirst 12 PCs:", " ".join("0x%08X" % p for p in codes[:12]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
