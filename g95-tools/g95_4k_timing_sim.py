#!/usr/bin/env python3
"""Minimal Unicorn harness for the G95 'no-crop 4K' timing path (offline).

Runs real 03_program.bin code and watches:
  * writes to the two s16 globals at 0x05ECEF0C / 0x05ECEF0E
  * reads of the copied window fields 0x7C03A50A / 0x7C03A50C

Self-test scenarios:
  A. call 0x041D1868 (readout request helper): reads 0x05ECEF0C/0E, divides by
     r0/r1, writes two u16 outputs.
  B. call 0x041F87F2 with a copy of the mode-11 subtable: copies u16 fields
     into 0x7C03A500.. ; verify window w/h land at 0x7C03A50A / 0x7C03A50C.

No camera I/O, read-only on the firmware file.
"""
from __future__ import annotations

import os
import struct
import sys

from unicorn import (Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE,
                     UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE)
from unicorn.arm_const import (
    UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
    UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROGRAM = os.path.join(ROOT, "firmware", "decoded", "03_program.bin")

PROG_BASE = 0x04000000
SUBTABLE_V11 = 0x0484AA88          # link address inside program
GLOBAL_16 = 0x05ECEF0C             # two s16 readout totals
WORK = 0x07C03A500                 # global workspace copy of the subtable
SENTINEL = 0x0F000000
STACK_TOP = 0x20080000
SRC_SCRATCH = 0x05000000


class Sim:
    def __init__(self, program: bytes):
        self.uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        uc = self.uc
        uc.mem_map(PROG_BASE, 0xA00000)
        uc.mem_write(PROG_BASE, program)
        uc.mem_map(0x05EC0000, 0x20000)
        uc.mem_map(0x7C000000, 0x40000)
        uc.mem_map(SRC_SCRATCH, 0x10000)
        uc.mem_map(STACK_TOP - 0x20000, 0x20000)
        uc.mem_map(0x0F000000, 0x1000)
        self.events = []
        self.uc.hook_add(UC_HOOK_MEM_WRITE, self._on_write,
                         begin=GLOBAL_16, end=GLOBAL_16 + 3)
        self.uc.hook_add(UC_HOOK_MEM_READ, self._on_gread,
                         begin=GLOBAL_16, end=GLOBAL_16 + 3)
        self.uc.hook_add(UC_HOOK_MEM_READ, self._on_read,
                         begin=WORK + 0x0A, end=WORK + 0x0D)
        self.uc.hook_add(UC_HOOK_MEM_WRITE, self._on_work_write,
                         begin=WORK, end=WORK + 0x150)

    def _on_write(self, uc, access, address, size, value, user_data):
        self.events.append(("W", uc.reg_read(UC_ARM_REG_PC), address, size, value))

    def _on_read(self, uc, access, address, size, value, user_data):
        self.events.append(("R", uc.reg_read(UC_ARM_REG_PC), address, size, 0))

    def _on_gread(self, uc, access, address, size, value, user_data):
        self.events.append(("G", uc.reg_read(UC_ARM_REG_PC), address, size, 0))

    def _on_work_write(self, uc, access, address, size, value, user_data):
        self.events.append(("WW", uc.reg_read(UC_ARM_REG_PC), address, size, value))

    def call(self, entry: int, r0=0, r1=0, r2=0, r3=0, count=200000):
        uc = self.uc
        self.events.clear()
        uc.reg_write(UC_ARM_REG_R0, r0)
        uc.reg_write(UC_ARM_REG_R1, r1)
        uc.reg_write(UC_ARM_REG_R2, r2)
        uc.reg_write(UC_ARM_REG_R3, r3)
        uc.reg_write(UC_ARM_REG_SP, STACK_TOP - 0x100)
        uc.reg_write(UC_ARM_REG_LR, SENTINEL | 1)
        try:
            uc.emu_start(entry | 1 if entry & 1 == 0 else entry,
                         SENTINEL, count=count)
        except Exception as exc:                      # noqa: BLE001
            return {"error": str(exc), "pc": uc.reg_read(UC_ARM_REG_PC),
                    "events": list(self.events)}
        return {"error": None, "pc": uc.reg_read(UC_ARM_REG_PC),
                "events": list(self.events)}


def main() -> int:
    program = open(PROGRAM, "rb").read()
    sim = Sim(program)

    # ---- A: 0x041D1868(r0, r1, &out1, &out2) --------------------------------
    sim.uc.mem_write(GLOBAL_16, struct.pack("<hh", 5280, 2400))
    out1, out2 = 0x05ECF100, 0x05ECF104
    r = sim.call(0x041D1868, 1, 1, out1, out2)
    got = (struct.unpack("<H", sim.uc.mem_read(out1, 2))[0],
           struct.unpack("<H", sim.uc.mem_read(out2, 2))[0])
    print("A 0x041D1868:", "err=", r["error"], "pc=", hex(r["pc"]))
    print("   out=", got, " (expect 5280 2400)")
    print("   watched events:", [(e[0], hex(e[1]), hex(e[2]), e[4]) for e in r["events"]])

    # ---- B: 0x041F87F2(r0=subtable) copy into 0x07C03A500 ------------------
    sub = program[SUBTABLE_V11 - PROG_BASE:SUBTABLE_V11 - PROG_BASE + 0x154]
    sim.uc.mem_write(SRC_SCRATCH, sub)
    r2 = sim.call(0x041F87F2, SRC_SCRATCH, 0, 0, 0, count=2_000_000)
    w = struct.unpack("<HH", sim.uc.mem_read(WORK + 0x0A, 4))
    print("B 0x041F87F2:", "err=", r2["error"], "pc=", hex(r2["pc"]))
    print("   workspace window w/h at 0x7C03A50A/50C =", w, " (expect 4204 2366)")
    ev = r2["events"]
    nww = sum(1 for e in ev if e[0] == "WW")
    reads = [e for e in ev if e[0] == "R"]
    print("   workspace writes seen:", nww, " window-field reads seen:", len(reads))
    for e in reads[:10]:
        print("   R", hex(e[1]), hex(e[2]), e[3])
    return 0


if __name__ == "__main__":
    sys.exit(main())
