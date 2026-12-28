#!/usr/bin/env python3
"""G95 GND probe v6b — offline Unicorn test (no camera I/O).

Phase A (Thumb): installer #1 -> ring, PRE file, byte-checked patch, key-scan
                 hook, cache sync, FINAL file.
Phase B (ARM)  : the postboot2-side stub runs with forged r4/r6 and records
                 [r6+0x1C], [r6+0xC] and 64 bytes at the pointer.
Phase C (Thumb): key-scan stub clears the guard; installer #2 flushes the
                 record (hits/ptr/len/data) and leaves the patch untouched.

Usage:  python g95-tools/g95_gnd_probe4_sim.py
"""
from __future__ import annotations

import os
import struct
import sys

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_MODE_THUMB, UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R6,
                               UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_PC)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_lut_selector_build as S                                # noqa: E402

PLUGIN = os.path.join(ROOT, "archive", "experiments", "gnd_probe4", "G95LDR.BIN")
PLUGIN_LOAD = A.PLUGIN_LOAD_RT
INST_VA = PLUGIN_LOAD + 0x020
LOG_VA = PLUGIN_LOAD + 0x200
KSTUB_VA = PLUGIN_LOAD + 0x300
HELPER_VA = PLUGIN_LOAD + 0x420
PSTUB_VA = PLUGIN_LOAD + 0x500
RING = 0x847E0000
MAGIC = 0x34504E47
GUARD = 0x847C0E00
KEYSCAN_SITE = A.program_link_to_runtime(0x040F8EF6)
KEYSCAN_ORIG = 0xFE84F177
KEYSCAN_TARGET = A.program_link_to_runtime(0x04270C02)
PROBE_SITE = A.postboot_common_to_runtime(0x04E7B414)
PROBE_PAGE = PROBE_SITE & ~0xFFF
RESUME = PROBE_SITE + 8
SITE_W0, SITE_W1 = 0xE5940068, 0xE596201C
TRAMP0 = 0xE51FF004
FRAME = 0x06010000
SENT = 0x0F000000
STACK = 0x0E001000

FS_PARSE, FS_OPEN = S.FS_PARSE, S.FS_OPEN
FS_WRITE, FS_CLOSE, FS_FLUSH = S.FS_WRITE, S.FS_CLOSE, S.FS_FLUSH
DCACHE_CLEAN = A.program_link_to_runtime(0x044CAFFC)
LOWBUF = S.LOWBUF
HI_FS = (A.program_link_to_runtime(0x0437F534), A.program_link_to_runtime(0x042E8268),
         A.program_link_to_runtime(0x042E8552), A.program_link_to_runtime(0x042E839E),
         A.program_link_to_runtime(0x043C285E))


def make_thumb_env(blob):
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(PLUGIN_LOAD, 0x4000)
    uc.mem_map(RING, 0x1000)
    uc.mem_map(0x847C0000, 0x10000)
    uc.mem_map(0x83F70000, 0x10000)
    uc.mem_map(0x840F0000, 0x1000)
    uc.mem_map(PROBE_PAGE, 0x2000)
    uc.mem_map(0x06000000, 0x20000)
    uc.mem_map(0x06390000, 0x10000)
    uc.mem_map(0x84340000, 0x10000)
    uc.mem_map(0x84160000, 0x10000)
    uc.mem_map(0x841F0000, 0x10000)
    uc.mem_map(0x84240000, 0x10000)
    uc.mem_map(0x0F000000, 0x1000)
    uc.mem_map(STACK - 0x1000, 0x2000)
    uc.mem_write(PLUGIN_LOAD, blob)
    uc.mem_write(0x847C0E00, struct.pack("<I", 0x600D0001))
    uc.mem_write(KEYSCAN_SITE, struct.pack("<I", KEYSCAN_ORIG))
    uc.mem_write(KEYSCAN_TARGET, b"\x70\x47")
    uc.mem_write(PROBE_SITE, struct.pack("<II", SITE_W0, SITE_W1))
    uc.mem_write(0x84340000, b"\x1e\xff\x2f\xe1" * 0x4000)
    return uc


def main() -> int:
    blob = open(PLUGIN, "rb").read()
    files = []
    fs_calls = {"n": 0}

    uc = make_thumb_env(blob)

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
        if address in (FS_PARSE, HI_FS[0]):
            fs_calls["n"] += 1
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif address in (FS_OPEN, HI_FS[1]):
            fs_calls["n"] += 1
            r1 = u.reg_read(UC_ARM_REG_R1)
            u.mem_write(r1, struct.pack("<I", 0x1234))
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif address in (FS_WRITE, HI_FS[2]):
            fs_calls["n"] += 1
            buf = u.reg_read(UC_ARM_REG_R1)
            n = u.reg_read(UC_ARM_REG_R2)
            out = u.reg_read(UC_ARM_REG_R3)
            files.append(bytes(u.mem_read(buf, n)))
            if out:
                u.mem_write(out, struct.pack("<I", n))
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif address in (FS_CLOSE, FS_FLUSH, HI_FS[3], HI_FS[4]):
            fs_calls["n"] += 1
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif address in (HELPER_VA, DCACHE_CLEAN):
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, on_code)
    uc.reg_write(UC_ARM_REG_SP, STACK)

    ok = True
    def check(cond, msg):
        nonlocal ok
        print("  [%s] %s" % ("PASS" if cond else "FAIL", msg))
        ok = ok and cond

    def run(pc, count=300000):
        uc.reg_write(UC_ARM_REG_LR, SENT)
        try:
            uc.emu_start(pc, SENT, count=count)
            return None
        except Exception as exc:              # noqa: BLE001
            print("    fault pc=0x%08X" % uc.reg_read(UC_ARM_REG_PC))
            return str(exc)

    # ---------- Phase A: installer #1 ----------
    print("Phase A: installer #1")
    err = run(INST_VA | 1)
    check(err is None, "installer ran without fault (%s)" % err)
    check(len(files) == 2, "pre-patch and final files written (got %d)" % len(files))
    ring = bytes(uc.mem_read(RING, 128))
    magic, runs, scans, hits, pstate = struct.unpack_from("<IIIII", ring, 0)
    site0, site1, flags = struct.unpack_from("<III", ring, 0x14)
    check(magic == MAGIC, "ring magic")
    check(runs == 1, "installer_runs = %d" % runs)
    check(pstate == 1, "patch_state = %d" % pstate)
    check((site0, site1) == (SITE_W0, SITE_W1),
          "site words read back = 0x%08X 0x%08X" % (site0, site1))
    check(flags & 1 == 1, "key-scan hook flag")
    check(flags & 2 == 2, "patch flag")
    now0, now1 = struct.unpack("<II", uc.mem_read(PROBE_SITE, 8))
    check(now0 == TRAMP0 and now1 == PSTUB_VA,
          "site patched to 0x%08X 0x%08X" % (now0, now1))
    if len(files) == 2:
        pre, final = files
        p0 = struct.unpack_from("<I", pre, 0x10)[0]
        p1 = struct.unpack_from("<I", final, 0x10)[0]
        check(p0 == 0, "pre-patch file has patch_state=0")
        check(p1 == 1, "final file has patch_state=1")

    # ---------- Phase B: ARM stub with forged context ----------
    print("Phase B: postboot2 ARM stub")
    frame = bytes(range(64))
    arm = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    arm.mem_map(PLUGIN_LOAD, 0x4000)
    arm.mem_map(RING, 0x1000)
    arm.mem_map(0x06000000, 0x20000)
    arm.mem_map(0x847C0000, 0x10000)
    arm.mem_map(PROBE_PAGE, 0x1000)
    arm.mem_map(0x0F000000, 0x1000)
    arm.mem_write(PLUGIN_LOAD, blob)
    arm.mem_write(FRAME, frame)
    arm.mem_write(0x06001000, struct.pack("<I", 0xDEADBEEF))   # [r4+0x68]
    info = bytearray(0x20)
    struct.pack_into("<I", info, 0x0C, 0x1234)
    struct.pack_into("<I", info, 0x1C, FRAME)
    arm.mem_write(0x06002000, bytes(info))
    # copy the ring from phase A
    arm.mem_write(RING, ring)

    stop = {"resume": 0}
    def on_arm(u, address, size, _ud):
        if address == RESUME:
            stop["resume"] += 1
            u.reg_write(UC_ARM_REG_PC, SENT)
    arm.hook_add(UC_HOOK_CODE, on_arm)
    arm.reg_write(UC_ARM_REG_R4, 0x06001000)
    arm.reg_write(UC_ARM_REG_R6, 0x06002000)
    try:
        arm.emu_start(PSTUB_VA, SENT, count=20000)
        err = None
    except Exception as exc:                  # noqa: BLE001
        err = str(exc)
    check(err is None, "ARM stub ran without fault (%s)" % err)
    check(stop["resume"] == 1, "stub resumed at 0x%08X" % RESUME)
    ring2 = bytes(arm.mem_read(RING, 128))
    hits2 = struct.unpack_from("<I", ring2, 12)[0]
    ptr, ln = struct.unpack_from("<II", ring2, 0x20)
    data = ring2[0x30:0x70]
    check(hits2 == 1, "probe hits = %d" % hits2)
    check(ptr == FRAME, "captured pointer = 0x%08X" % ptr)
    check(ln == 0x1234, "captured length = 0x%X" % ln)
    check(data == frame, "64-byte payload copied")

    # out-of-range pointer must not be dereferenced
    arm.mem_write(0x06002000 + 0x1C, struct.pack("<I", 0x40000000))
    try:
        arm.emu_start(PSTUB_VA, SENT, count=20000)
        err = None
    except Exception as exc:                  # noqa: BLE001
        err = str(exc)
    check(err is None, "out-of-range pointer does not fault (%s)" % err)
    ring3 = bytes(arm.mem_read(RING, 128))
    check(struct.unpack_from("<I", ring3, 12)[0] == 2, "hits = 2")
    check(ring3[0x30:0x70] == frame, "payload left unchanged for bad pointer")

    # ---------- Phase C: guard clear + flush ----------
    print("Phase C: flush")
    uc.mem_write(RING, ring3)
    err = run(KSTUB_VA | 1)
    check(err is None, "key-scan stub ran (%s)" % err)
    guard = struct.unpack("<I", uc.mem_read(GUARD, 4))[0]
    check(guard == 0, "guard cleared (0x%08X)" % guard)
    before = len(files)
    err = run(INST_VA | 1)
    check(err is None, "installer #2 ran (%s)" % err)
    check(len(files) == before + 2, "flush wrote pre+final files")
    final2 = files[-1]
    runs2 = struct.unpack_from("<I", final2, 4)[0]
    hits2b = struct.unpack_from("<I", final2, 12)[0]
    ptr2, ln2 = struct.unpack_from("<II", final2, 0x20)
    check(runs2 == 2, "flush installer_runs = %d" % runs2)
    check(hits2b == 2, "flush hits = %d" % hits2b)
    check((ptr2, ln2) == (0x40000000, 0x1234),
          "flush pointer/len = 0x%08X/0x%X" % (ptr2, ln2))
    site_after = struct.unpack("<II", uc.mem_read(PROBE_SITE, 8))
    check(site_after == (TRAMP0, PSTUB_VA), "patch untouched by flush install")

    print("\nSIM VERDICT: %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
