#!/usr/bin/env python3
"""v13.13 bug2 v2 gate — key-scan Playback swallow while the NOVA menu is open.

Checks:
  1. the built key_stub contains the exact swallow block:
     `S_FLAGS & 1` -> IRQ-off -> `ks[3] &= ~0x20` -> restore IRQ;
  2. Unicorn executes the REAL built block: menu open clears the bit,
     menu closed preserves it, no-bit path is a no-op;
  3. the installer still patches the 0xEC001 message site (v13.12 filter)
     and records the observed site word (0xFD flag / 0xFE low byte);
  4. the firmware's original word at the message site matches BUG2_ORIG.

Usage: python g95-tools/g95_bug2_gate_v1313.py
"""
from __future__ import annotations

import json
import os
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "g95-tools"))
import g95_lut_selector_build as S                                # noqa: E402
import g95_nova_v13_13_zh_build as V                              # noqa: E402
from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB               # noqa: E402
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE  # noqa: E402
from unicorn.arm_const import (UC_ARM_REG_R1, UC_ARM_REG_R3,      # noqa: E402
                               UC_ARM_REG_R4, UC_ARM_REG_SP)

MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)


def mm_pair(reg: str, val: int) -> bytes:
    return bytes(S.assemble(S.mm(reg, val), 0, "pair"))


def find_swallow(img: bytes) -> tuple[int, int, int]:
    meta = json.load(open(os.path.join(V.OUT_DIR, "build_meta.json"), encoding="utf-8"))
    b = meta["budget"]["key_stub_v139"]
    off, va = int(b["off"], 16), V.PLUGIN_LOAD + int(b["off"], 16)
    ins = list(MD.disasm(img[off:off + b["len"]], va))
    for i, x in enumerate(ins):
        if x.mnemonic == "ldr" and x.op_str == "r1, [r3, #0xc]":
            start = x.address
            for y in ins[i:]:
                if y.mnemonic == "msr" and y.op_str == "cpsr_c, r6":
                    end = y.address + y.size
                    return off, start, end
    raise AssertionError("key_stub swallow block not found")


def run_block(img: bytes, start: int, end: int, flags: int, w3: int) -> tuple[int, bool]:
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(0x847C0000, 0x30000)
    uc.mem_write(V.PLUGIN_LOAD, img)
    uc.mem_map(0x06258000, 0x1000)
    uc.mem_write(V.STATE_VA + 0xC, bytes([flags]))
    uc.mem_write(V.KEY_STATE + 0xC, struct.pack("<I", w3))
    uc.reg_write(UC_ARM_REG_R1, flags)
    uc.reg_write(UC_ARM_REG_R3, V.STATE_VA)
    uc.reg_write(UC_ARM_REG_R4, V.KEY_STATE)
    uc.reg_write(UC_ARM_REG_SP, 0x06258F00)
    hit = []

    def on_code(uc_, addr, _size, _):
        if addr == end:
            hit.append(addr)
            uc_.emu_stop()

    uc.hook_add(UC_HOOK_CODE, on_code)
    uc.emu_start(start | 1, 0, count=100)
    assert hit, "swallow block did not reach 0x%08X" % end
    return struct.unpack("<I", uc.mem_read(V.KEY_STATE + 0xC, 4))[0], True


def main() -> int:
    img = open(V.OUT, "rb").read()
    ok = True

    def chk(cond, msg):
        nonlocal ok
        print("  [%s] %s" % ("PASS" if cond else "FAIL", msg))
        ok = ok and cond

    off, start, end = find_swallow(img)
    print("key_stub swallow %#x..%#x (plugin off %#x)" % (start, end, off))
    chk(end - start == 0x20, "swallow block size 0x20 (got %#x)" % (end - start))

    w, _ = run_block(img, start, end, 1, 0x20)
    chk(w == 0, "menu open: ks[3]=0x%08X (want 0x00000000)" % w)
    w, _ = run_block(img, start, end, 0, 0x20)
    chk(w == 0x20, "menu closed: ks[3]=0x%08X (want 0x00000020)" % w)
    w, _ = run_block(img, start, end, 1, 0)
    chk(w == 0, "no Playback bit: ks[3]=0x%08X (want 0x00000000)" % w)

    inst = bytes(img[V.INST_OFF:V.INST_OFF + V.INST_MAX])
    chk(mm_pair("r4", V.BUG2_SITE) in inst, "installer references BUG2_SITE (r4)")
    chk(mm_pair("r1", V.BUG2_ORIG) in inst, "installer references BUG2_ORIG (r1)")
    chk(mm_pair("r1", V.BUG2_BL) in inst, "installer references BUG2_BL (r1)")
    chk(mm_pair("r6", V.STATE_VA) in inst, "installer references STATE_VA (r6, diagnostics)")

    prog = open(os.path.join(ROOT, "firmware/decoded/03_program.bin"), "rb").read()
    fw = struct.unpack_from("<I", prog, V.BUG2_SITE_LINK - 0x04000000)[0]
    chk(fw == V.BUG2_ORIG, "firmware word @%#x = %#010x" % (V.BUG2_SITE_LINK, fw))

    print("\nBUG2 v13.13 GATE: %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
