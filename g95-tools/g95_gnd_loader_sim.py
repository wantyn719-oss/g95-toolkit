#!/usr/bin/env python3
"""G95 GND probe — run the REAL SD loader payload against our plugin file.

Simulates loader-v2 (built from g95_loader_v2_build.PAYLOAD_SRC) in Unicorn
with a fake file system that returns `archive/experiments/gnd_probe/G95LDR.BIN`, and checks
whether the payload accepts it (reaches "execute plugin") or bails at one of
its header/CRC checks.

No camera I/O.

Usage:  python g95-tools/g95_gnd_loader_sim.py [plugin.bin]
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
import g95_loader_v2_build as L2                                  # noqa: E402

PAYLOAD_CPU = A.runtime_to_postboot_common(A.LOADER_PAYLOAD_RT)  # 0x047C0800
PLUGIN_LOAD = A.PLUGIN_LOAD_RT                                   # 0x847D0000
LOWBUF = 0x0639A140
GUARD = 0x847C0E00
SENT = 0x0F000000
STACK = 0x0E001000

FS_PARSE = 0x041FF534
FS_OPEN = 0x04168268
FS_GETSIZE = 0x041693F2
FS_READ = 0x04168490
FS_CLOSE = 0x0416839E
DCACHE = A.program_link_to_runtime(0x044CAF3C)
ICACHE = A.program_link_to_runtime(0x044CB110)


def main() -> int:
    plugin_path = (sys.argv[1] if len(sys.argv) > 1
                   else os.path.join(ROOT, "archive", "experiments", "gnd_probe", "G95LDR.BIN"))
    plugin = open(plugin_path, "rb").read()
    print("plugin : %s (%d bytes)" % (plugin_path, len(plugin)))

    code, clen = L2.assemble(L2.PAYLOAD_SRC, PAYLOAD_CPU, 0x400, "payload")
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(0x047C0000, 0x10000)          # payload + data window
    uc.mem_write(PAYLOAD_CPU, code)
    uc.mem_map(0x06390000, 0x10000)          # LOWBUF
    uc.mem_map(0x847C0000, 0x40000)          # guard / tables / plugin target
    uc.mem_map(0x04160000, 0xA0000)          # FS API stubs (low/common VA)
    uc.mem_map(0x04240000, 0x10000)          # flush helper stub
    uc.mem_write(0x04160000, bytes([0x70, 0x47]) * 0x28000)
    uc.mem_write(0x04240000, bytes([0x70, 0x47]) * 0x4000)
    uc.mem_map(0x84340000, 0x10000)          # cache helper stubs
    uc.mem_map(0x842D0000, 0x10000)          # program dispatcher page
    uc.mem_write(0x842DAF82, struct.pack("<I", 0xFC51F7FF))
    uc.mem_map(STACK - 0x1000, 0x2000)
    uc.mem_map(SENT, 0x1000)
    uc.mem_write(GUARD, struct.pack("<I", 0))
    # stub the two raw cache helpers with ARM `bx lr`
    for a in (DCACHE, ICACHE):
        uc.mem_write(a & ~0xFFF, b"\x1e\xff\x2f\xe1" * 0x400)

    state = {"pos": 0, "handle": 0x1234, "reads": 0}

    def on_code(u, address, size, _ud):
        if address == FS_PARSE:
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif address == FS_OPEN:
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif address == FS_GETSIZE:
            r1 = u.reg_read(UC_ARM_REG_R1)
            u.mem_write(r1, struct.pack("<II", len(plugin), 0))
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif address == FS_READ:
            dst = u.reg_read(UC_ARM_REG_R1)
            want = u.reg_read(UC_ARM_REG_R2)
            out = u.reg_read(UC_ARM_REG_R3)
            chunk = plugin[state["pos"]:state["pos"] + want]
            u.mem_write(dst, chunk)
            state["pos"] += len(chunk)
            state["reads"] += 1
            if out:
                u.mem_write(out, struct.pack("<I", len(chunk)))
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif address == FS_CLOSE:
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, on_code)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_LR, SENT | 1)

    trace = []
    try:
        uc.emu_start(PAYLOAD_CPU | 1, SENT, count=2_000_000)
        err = None
    except Exception as exc:                      # noqa: BLE001
        err = str(exc)
    pc = uc.reg_read(UC_ARM_REG_PC)
    guard = struct.unpack("<I", uc.mem_read(GUARD, 4))[0]
    first = struct.unpack("<I", uc.mem_read(PLUGIN_LOAD, 4))[0]
    print("err    : %s" % err)
    print("pc     : 0x%08X" % pc)
    print("guard  : 0x%08X  (0x600D0001 = attempted/loaded, 0xBAD0xxxx = fail)" % guard)
    print("plugin[0] at 0x847D0000: 0x%08X" % first)
    print("fs reads: %d, bytes served: %d" % (state["reads"], state["pos"]))
    ring = bytes(uc.mem_read(0x847E0000, 64))
    rmagic, rstate, rhook, rflags = struct.unpack_from("<IIII", ring, 0)
    hook_now = struct.unpack("<I", uc.mem_read(0x842DAF82, 4))[0]
    print("ring   : magic=0x%08X state=%d hook_orig=0x%08X flags=0x%X"
          % (rmagic, rstate, rhook, rflags))
    print("hook   : 0x%08X -> 0x%08X" % (0xFC51F7FF, hook_now))
    ran = (rmagic == 0x47504E32 and rstate == 1 and (rflags & 1)
           and hook_now != 0xFC51F7FF)
    ok = (guard == 0x600D0001 and first == struct.unpack("<I", plugin[:4])[0]
          and ran)
    print("\nLOADER VERDICT: %s"
          % ("ACCEPTS the plugin and the installer completed" if ok
             else "REJECTED / stopped early"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
