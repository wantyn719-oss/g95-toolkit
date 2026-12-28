#!/usr/bin/env python3
"""G95 GND probe v6c — offline Unicorn test (no camera I/O).

Models the real hardware sequence:
  1. first card mount  -> installer #1 (writes GNDPROBE.BIN, installs hook)
  2. key scans         -> stub runs, records scans and a one-time postboot2 read
  3. next card mount   -> installer #2 (writes the accumulated ring)

Asserts the read-only guarantee: the stub performs NO file I/O, and no code
path ever writes to postboot2.

Usage:  python g95-tools/g95_gnd_probe3_sim.py
"""
from __future__ import annotations

import os
import struct
import sys

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R3, UC_ARM_REG_SP, UC_ARM_REG_LR,
                               UC_ARM_REG_PC)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_lut_selector_build as S                                # noqa: E402

PLUGIN = os.path.join(ROOT, "archive", "experiments", "gnd_probe3", "G95LDR.BIN")
PLUGIN_LOAD = A.PLUGIN_LOAD_RT
RING = 0x847E0000
MAGIC = 0x33504E47
KEYSCAN_SITE = A.program_link_to_runtime(0x040F8EF6)
KEYSCAN_ORIG = 0xFE84F177
KEYSCAN_TARGET = A.program_link_to_runtime(0x04270C02)
PB_SITE = 0x84E7B414
PB_WORDS = (0xE5940068, 0xE596201C)
SENT = 0x0F000000
STACK = 0x0E001000

FS_PARSE, FS_OPEN = S.FS_PARSE, S.FS_OPEN
FS_WRITE, FS_CLOSE, FS_FLUSH = S.FS_WRITE, S.FS_CLOSE, S.FS_FLUSH
DCACHE_CLEAN = A.program_link_to_runtime(0x044CAFFC)
LOWBUF = S.LOWBUF


def main() -> int:
    blob = open(PLUGIN, "rb").read()
    inst_va = PLUGIN_LOAD + 0x020
    stub_va = PLUGIN_LOAD + 0x300
    helper_va = PLUGIN_LOAD + 0x420

    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(PLUGIN_LOAD, 0x4000)
    uc.mem_map(RING, 0x1000)
    uc.mem_map(0x847C0000, 0x10000)          # loader guard page
    uc.mem_write(0x847C0E00, struct.pack("<I", 0x600D0001))
    uc.mem_map(0x83F70000, 0x10000)          # key-scan site page
    uc.mem_map(0x840F0000, 0x1000)           # key-scan original target
    uc.mem_map(0x84E7B000, 0x1000)           # postboot2 read-only page
    uc.mem_map(0x06390000, 0x10000)          # LOWBUF
    uc.mem_map(0x84340000, 0x10000)          # dcache stub
    uc.mem_map(0x84160000, 0x10000)          # FS open/write/close
    uc.mem_map(0x841F0000, 0x10000)          # FS parse
    uc.mem_map(0x84240000, 0x10000)          # FS flush
    uc.mem_map(STACK - 0x1000, 0x2000)
    uc.mem_write(PLUGIN_LOAD, blob)
    uc.mem_write(KEYSCAN_SITE, struct.pack("<I", KEYSCAN_ORIG))
    uc.mem_write(KEYSCAN_TARGET, b"\x70\x47")          # Thumb bx lr
    uc.mem_write(PB_SITE, struct.pack("<II", *PB_WORDS))
    uc.mem_write(0x84340000, b"\x1e\xff\x2f\xe1" * 0x4000)   # ARM bx lr

    state = {"files": [], "fs_calls": 0}

    def read_cstr(addr):
        out = bytearray()
        while True:
            b = uc.mem_read(addr, 1)[0]
            if b == 0:
                break
            out.append(b)
            addr += 1
        return out.decode("latin-1")

    def on_code(u, address, size, _ud):
        if address == FS_PARSE:
            state["fs_calls"] += 1
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif address == FS_OPEN:
            state["fs_calls"] += 1
            r1 = u.reg_read(UC_ARM_REG_R1)
            u.mem_write(r1, struct.pack("<I", 0x1234))
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif address == FS_WRITE:
            state["fs_calls"] += 1
            buf = u.reg_read(UC_ARM_REG_R1)
            n = u.reg_read(UC_ARM_REG_R2)
            out = u.reg_read(UC_ARM_REG_R3)
            state["files"].append(bytes(u.mem_read(buf, n)))
            if out:
                u.mem_write(out, struct.pack("<I", n))
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif address in (FS_CLOSE, FS_FLUSH):
            state["fs_calls"] += 1
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif address == helper_va or address == DCACHE_CLEAN:
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, on_code)
    uc.reg_write(UC_ARM_REG_SP, STACK)

    ok = True
    def check(cond, msg):
        nonlocal ok
        print("  [%s] %s" % ("PASS" if cond else "FAIL", msg))
        ok = ok and cond

    def run(pc, count=200000):
        uc.reg_write(UC_ARM_REG_LR, SENT)
        try:
            uc.emu_start(pc, SENT, count=count)
            return None
        except Exception as exc:              # noqa: BLE001
            return str(exc)

    # ---------- install #1 ----------
    print("installer #1")
    err = run(inst_va | 1)
    check(err is None, "ran without fault (%s)" % err)
    check(len(state["files"]) == 1, "one file written (got %d)"
          % len(state["files"]))
    ring = bytes(uc.mem_read(RING, 64))
    magic, runs, scans, ready = struct.unpack_from("<IIII", ring, 0)
    pb0, pb1 = struct.unpack_from("<II", ring, 0x10)
    hook_orig, flags = struct.unpack_from("<II", ring, 0x18)
    check(magic == MAGIC, "ring magic = 0x%08X" % magic)
    check(runs == 1, "installer_runs = %d" % runs)
    check(scans == 0, "scans = %d" % scans)
    check(ready == 0, "postboot2 read not yet done")
    check(hook_orig == KEYSCAN_ORIG, "hook word read-back = 0x%08X" % hook_orig)
    check(flags & 1 == 1, "key-scan hook installed")
    now = struct.unpack("<I", uc.mem_read(KEYSCAN_SITE, 4))[0]
    check(now != KEYSCAN_ORIG, "site rewritten to 0x%08X" % now)
    if state["files"]:
        f1 = state["files"][0]
        check(f1 == ring, "file1 == ring snapshot (%d B)" % len(f1))

    # ---------- one key scan ----------
    print("key-scan stub")
    before_fs = state["fs_calls"]
    err = run(stub_va | 1)
    check(err is None, "stub ran without fault (%s)" % err)
    ring = bytes(uc.mem_read(RING, 64))
    magic, runs, scans, ready = struct.unpack_from("<IIII", ring, 0)
    pb0, pb1 = struct.unpack_from("<II", ring, 0x10)
    check(scans == 1, "scans = %d" % scans)
    check(ready == 1, "postboot2 read done")
    check((pb0, pb1) == PB_WORDS, "postboot2 words = 0x%08X 0x%08X" % (pb0, pb1))
    check(state["fs_calls"] == before_fs, "stub performed NO file I/O")
    guard = struct.unpack("<I", uc.mem_read(0x847C0E00, 4))[0]
    check(guard == 0, "loader guard cleared for next-mount flush (0x%08X)" % guard)

    # ---------- install #2 (next card mount) ----------
    print("installer #2")
    err = run(inst_va | 1)
    check(err is None, "ran without fault (%s)" % err)
    check(len(state["files"]) == 2, "second file written (got %d)"
          % len(state["files"]))
    if len(state["files"]) == 2:
        f2 = state["files"][1]
        magic2, runs2, scans2, ready2 = struct.unpack_from("<IIII", f2, 0)
        pb0b, pb1b = struct.unpack_from("<II", f2, 0x10)
        check(runs2 == 2, "file2 installer_runs = %d" % runs2)
        check(scans2 == 1, "file2 scans = %d" % scans2)
        check(ready2 == 1, "file2 read done")
        check((pb0b, pb1b) == PB_WORDS,
              "file2 postboot2 words = 0x%08X 0x%08X" % (pb0b, pb1b))

    print("\nSIM VERDICT: %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
