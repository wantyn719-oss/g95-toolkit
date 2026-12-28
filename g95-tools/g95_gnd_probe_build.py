#!/usr/bin/env python3
"""G95 GND — read-only probe: what is `[r6+0x1C]` at postboot2 0x04E7B414?

Design (offline build + Unicorn self-test; the camera run is the user's step):

  * Patch site 0x04E7B414 (postboot2, ARM mode) currently holds
        0x04E7B414  ldr r0,[r4,#0x68]
        0x04E7B418  ldr r2,[r6,#0x1c]
    We replace those 8 bytes with
        ldr pc,[pc,#-4]      ; E51FF004
        .word <stub_va>      ; even -> ARM state
  * The stub re-executes the two original instructions, then records into a
    fixed RAM ring:
        [0] magic 'GNP1'
        [4] count
        [8]  last r2  (the input pointer)
        [12] last r3  ([r6+0xC], the length)
        [16] first 64 bytes of *r2 (only if r2 looks like RAM)
    and jumps back to 0x04E7B41C.

Everything is read-only with respect to the camera state: no register is
changed across the trampoline (r0/r2/r3 are recomputed by the original
instructions; r4/r6 are untouched), and the patch lives in RAM only.

Usage:
  python g95-tools/g95_gnd_probe_build.py            # build + simulate
  python g95-tools/g95_gnd_probe_build.py --write    # also emit the BIN
"""
from __future__ import annotations

import argparse
import json
import os
import struct
import sys

from keystone import Ks, KS_ARCH_ARM, KS_MODE_ARM
from unicorn import (Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE)
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R2, UC_ARM_REG_R3,
                               UC_ARM_REG_R4, UC_ARM_REG_R6, UC_ARM_REG_R12,
                               UC_ARM_REG_PC, UC_ARM_REG_LR)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTDIR = os.path.join(ROOT, "archive", "experiments", "gnd_probe")

PATCH_SITE = 0x04E7B414          # postboot2 VA (ARM)
RESUME = 0x04E7B41C              # next instruction after the two we replace
STUB_VA = 0x847D4000             # inside the plugin/reserved RAM window
RING = 0x847D1000                # probe ring (plugin RAM)
MAGIC = 0x47504E31               # 'GNP1'

# ARM stub: replicate the two patched instructions, record, resume.
STUB = f"""
    ldr r0, [r4, #0x68]
    ldr r2, [r6, #0x1c]
    ldr r3, [r6, #0x0c]
    ldr r12, ={RING}
    ldr r0, [r12, #4]
    add r0, r0, #1
    str r0, [r12, #4]
    str r2, [r12, #8]
    str r3, [r12, #12]
    ldr r0, ={MAGIC}
    str r0, [r12, #0]
    ldr r0, =0x0FFFFFFF
    cmp r2, r0
    bhi probe_done
    cmp r2, #0x04000000
    blo probe_done
    mov r0, #0
probe_copy:
    cmp r0, #64
    bhs probe_done
    ldrb r3, [r2, r0]
    add r1, r12, r0
    strb r3, [r1, #16]
    add r0, r0, #1
    b probe_copy
probe_done:
    ldr r0, [r4, #0x68]
    ldr r2, [r6, #0x1c]
    ldr pc, ={RESUME}
"""


def build() -> tuple[bytes, dict]:
    ks = Ks(KS_ARCH_ARM, KS_MODE_ARM)
    enc, cnt = ks.asm(STUB)
    if enc is None:
        raise RuntimeError("keystone failed")
    stub = bytes(enc)
    patch = struct.pack("<II", 0xE51FF004, STUB_VA)   # ldr pc,[pc,#-4] ; .word stub
    meta = {
        "patch_site": hex(PATCH_SITE),
        "patch_bytes": patch.hex(),
        "resume": hex(RESUME),
        "stub_va": hex(STUB_VA),
        "stub_size": len(stub),
        "ring_va": hex(RING),
        "ring_magic": hex(MAGIC),
        "instrs": cnt,
    }
    return stub, meta


def simulate(stub: bytes) -> int:
    """Run the stub with a fake frame buffer and check the ring contents."""
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    # one region covers both the stub and the ring (they live in the same 128K window)
    uc.mem_map(0x847D0000, 0x20000)
    uc.mem_map(0x05000000, 0x10000)
    uc.mem_map(0x06000000, 0x20000)
    uc.mem_write(STUB_VA, stub)
    uc.mem_write(RING, struct.pack("<II", 0, 0) + b"\x00" * 128)
    # fake objects: r4 -> this, r6 -> info-derived object
    THIS = 0x05000000
    INFO = 0x06000000
    FRAME = 0x06010000
    uc.mem_write(THIS + 0x68, struct.pack("<I", 0xDEADBEEF))
    uc.mem_write(INFO + 0x1C, struct.pack("<I", FRAME))
    uc.mem_write(INFO + 0x0C, struct.pack("<I", 1234))
    uc.mem_write(FRAME, bytes(range(64)))
    uc.reg_write(UC_ARM_REG_R4, THIS)
    uc.reg_write(UC_ARM_REG_R6, INFO)
    uc.reg_write(UC_ARM_REG_LR, 0x06020000)     # shouldn't be used
    # map the postboot2 page so the trampoline's return target exists, and stop there
    uc.mem_map(0x04E7B000, 0x1000)
    uc.mem_write(RESUME, struct.pack("<I", 0xEAFFFFFE))   # b .
    uc.emu_start(STUB_VA, RESUME, count=10000)
    ring = uc.mem_read(RING, 0x60)
    magic, count, ptr, length = struct.unpack("<IIII", ring[:16])
    payload = bytes(ring[16:80])
    ok = (magic == MAGIC and count == 1 and ptr == FRAME and length == 1234
          and payload == bytes(range(64)))
    print("ring: magic=0x%08X count=%d ptr=0x%08X len=%d" %
          (magic, count, ptr, length))
    print("payload[0:8] =", payload[:8].hex())
    print("SIM %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    stub, meta = build()
    print("stub: %d instructions, %d bytes" % (meta["instrs"], len(stub)))
    print("patch at 0x%08X: %s" % (PATCH_SITE, meta["patch_bytes"]))
    rc = simulate(stub)
    if a.write:
        os.makedirs(OUTDIR, exist_ok=True)
        with open(os.path.join(OUTDIR, "gnd_probe_stub.bin"), "wb") as f:
            f.write(stub)
        with open(os.path.join(OUTDIR, "gnd_probe_meta.json"), "w",
                  encoding="utf-8") as f:
            json.dump(meta, f, indent=1)
        print("wrote %s" % OUTDIR)
    return rc


if __name__ == "__main__":
    sys.exit(main())
