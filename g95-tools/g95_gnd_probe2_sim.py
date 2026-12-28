#!/usr/bin/env python3
"""G95 GND probe v6a — offline Unicorn test (no camera I/O).

Runs the plugin's installer, then the program-side hook, against a fault-
modelled memory map:
  * the program dispatcher page contains the real original BL word
  * the postboot2 page contains the two expected probe-site words
  * every FS call is intercepted and the written bytes are captured
  * every cache call is a no-op stub

Asserts:
  installer : ring magic, recorded hook word, hook installed, NO FS calls
  hook      : file1 written BEFORE the postboot2 read (read_state=1)
              file2 contains the read-back postboot2 words and new BL
  tail call : the original dispatcher target is reached

Usage:  python g95-tools/g95_gnd_probe2_sim.py
"""
from __future__ import annotations

import os
import struct
import sys

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R3, UC_ARM_REG_R12, UC_ARM_REG_SP,
                               UC_ARM_REG_LR, UC_ARM_REG_PC)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_lut_selector_build as S                                # noqa: E402

PLUGIN = os.path.join(ROOT, "archive", "experiments", "gnd_probe2", "G95LDR.BIN")
PLUGIN_LOAD = A.PLUGIN_LOAD_RT
RING = 0x847E0000
MAGIC = 0x47504E32
EVENT_HOOK = A.program_link_to_runtime(0x0445AF82)
EVENT_TARGET = A.program_link_to_runtime(0x0445A828)
EVENT_ORIG = 0xFC51F7FF
PB_SITE = 0x84E7B414
PB_WORDS = (0xE5940068, 0xE596201C)
SENT = 0x0F000000
STACK = 0x0E001000

FS_PARSE, FS_OPEN = S.FS_PARSE, S.FS_OPEN
FS_WRITE, FS_CLOSE, FS_FLUSH = S.FS_WRITE, S.FS_CLOSE, S.FS_FLUSH
DCACHE, ICACHE = S.DCACHE, S.ICACHE
LOWBUF = S.LOWBUF


def main() -> int:
    blob = open(PLUGIN, "rb").read()
    inst_va = PLUGIN_LOAD + 0x020
    hook_va = PLUGIN_LOAD + 0x100
    exp_bl = None

    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(PLUGIN_LOAD, 0x4000)           # plugin image + slack
    uc.mem_map(RING, 0x1000)                 # ring
    uc.mem_map(0x842D0000, 0x10000)          # program dispatcher page
    uc.mem_map(0x84E7B000, 0x1000)           # postboot2 read-only page
    uc.mem_map(0x06390000, 0x10000)          # LOWBUF
    uc.mem_map(0x84340000, 0x10000)          # cache helper stubs
    uc.mem_map(0x84160000, 0x10000)         # FS open/write/close
    uc.mem_map(0x841F0000, 0x10000)         # FS parse
    uc.mem_map(0x84240000, 0x10000)         # FS flush
    uc.mem_map(STACK - 0x1000, 0x2000)
    uc.mem_write(PLUGIN_LOAD, blob)
    uc.mem_write(EVENT_HOOK, struct.pack("<I", EVENT_ORIG))
    uc.mem_write(PB_SITE, struct.pack("<II", *PB_WORDS))
    uc.mem_write(0x84340000, b"\x1e\xff\x2f\xe1" * 0x4000)   # ARM bx lr

    state = {"path": None, "files": {}, "fs_calls": 0,
             "tail": 0, "after_tail_pc": None}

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
        r0 = u.reg_read(UC_ARM_REG_R0)
        if address == FS_PARSE:
            state["fs_calls"] += 1
            state["path"] = read_cstr(r0)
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
            data = bytes(u.mem_read(buf, n))
            state["files"][state["path"]] = data
            if out:
                u.mem_write(out, struct.pack("<I", n))
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif address in (FS_CLOSE, FS_FLUSH):
            state["fs_calls"] += 1
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif address == EVENT_TARGET:
            state["tail"] += 1
            u.reg_write(UC_ARM_REG_PC, SENT)

    uc.hook_add(UC_HOOK_CODE, on_code)
    uc.reg_write(UC_ARM_REG_SP, STACK)

    ok = True

    def check(cond, msg):
        nonlocal ok
        print("  [%s] %s" % ("PASS" if cond else "FAIL", msg))
        ok = ok and cond

    # ---------- installer ----------
    print("installer @0x%08X" % inst_va)
    uc.reg_write(UC_ARM_REG_LR, SENT)
    try:
        uc.emu_start(inst_va | 1, SENT, count=20000)
        err = None
    except Exception as exc:                  # noqa: BLE001
        err = str(exc)
    check(err is None, "installer ran without fault (%s)" % err)
    ring = bytes(uc.mem_read(RING, 64))
    magic, st, hook_orig, flags = struct.unpack_from("<IIII", ring, 0)
    check(magic == MAGIC, "ring magic = 0x%08X" % magic)
    check(st == 1, "installer done marker = %d" % st)
    check(hook_orig == EVENT_ORIG, "recorded hook word = 0x%08X" % hook_orig)
    check(flags & 1 == 1, "hook-installed flag = %d" % (flags & 1))
    now = struct.unpack("<I", uc.mem_read(EVENT_HOOK, 4))[0]
    exp_bl = struct.unpack("<I", S.assemble(["bl #0x%08X" % hook_va],
                                            EVENT_HOOK, "x"))[0]
    check(now == exp_bl, "hook site = 0x%08X (expected 0x%08X)" % (now, exp_bl))
    check(state["fs_calls"] == 0, "NO file I/O during install (calls=%d)"
          % state["fs_calls"])
    check(not state["files"], "no files written during install")

    # ---------- hook (first UI action) ----------
    print("hook @0x%08X" % hook_va)
    uc.reg_write(UC_ARM_REG_R0, 0x44)
    uc.reg_write(UC_ARM_REG_R1, 0)
    uc.reg_write(UC_ARM_REG_R2, 0)
    uc.reg_write(UC_ARM_REG_R3, 0)
    uc.reg_write(UC_ARM_REG_LR, SENT)
    try:
        uc.emu_start(hook_va | 1, SENT, count=200000)
        err = None
    except Exception as exc:                  # noqa: BLE001
        err = str(exc)
    check(err is None, "hook ran without fault (%s)" % err)
    check(state["tail"] == 1, "tail call to original dispatcher reached")

    f1 = state["files"].get("A:\\GNDPROBE.BIN")
    f2 = state["files"].get("A:\\GNDPROBE2.BIN")
    check(f1 is not None and len(f1) == 64, "file1 written before read")
    check(f2 is not None and len(f2) == 64, "file2 written after read")
    if f1:
        st1 = struct.unpack_from("<I", f1, 0x14)[0]
        pb1 = struct.unpack_from("<I", f1, 0x18)[0]
        check(st1 == 1, "file1 read_state = %d (must be 1)" % st1)
        check(pb1 == 0, "file1 postboot2 word not yet read = 0x%08X" % pb1)
    if f2:
        magic2, st2, hook_orig2, flags2, calls, rs = struct.unpack_from(
            "<IIIIII", f2, 0)
        pb0, pb1 = struct.unpack_from("<II", f2, 0x18)
        hook_now = struct.unpack_from("<I", f2, 0x20)[0]
        check(magic2 == MAGIC, "file2 magic ok")
        check(calls == 1, "file2 hook_calls = %d" % calls)
        check(rs == 2, "file2 read_state = %d" % rs)
        check((pb0, pb1) == PB_WORDS,
              "file2 postboot2 words = 0x%08X 0x%08X" % (pb0, pb1))
        check(hook_now == exp_bl, "file2 hook site read-back = 0x%08X" % hook_now)

    # ---------- second UI action must not rewrite ----------
    before = dict(state["files"])
    uc.reg_write(UC_ARM_REG_R0, 0x45)
    uc.reg_write(UC_ARM_REG_LR, SENT)
    try:
        uc.emu_start(hook_va | 1, SENT, count=200000)
        err = None
    except Exception as exc:                  # noqa: BLE001
        err = str(exc)
    check(err is None, "second hook ran without fault (%s)" % err)
    check(state["files"] == before, "second UI action does not rewrite files")
    check(state["tail"] == 2, "second tail call reached")

    print("\nSIM VERDICT: %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
