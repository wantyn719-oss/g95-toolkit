#!/usr/bin/env python3
"""v13.12 bug2 installer sim — execute the REAL built hook block in Unicorn.

Does not re-assemble the hook: locates the `mm r4, BUG2_SITE` block inside the
built `G95LDR.BIN` installer, maps the plugin at its runtime address plus a
fake program page, and executes the block's actual machine code.

Checks:
  1. site word == BUG2_ORIG  -> block writes BUG2_BL at BUG2_SITE;
  2. site word != BUG2_ORIG  -> block leaves the site untouched (skip path);
  3. the written word decodes to `bl <bug2 stub at RESERVE_OFF>`.

Usage: python g95-tools/g95_bug2_installer_sim.py
"""
from __future__ import annotations

import os
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "g95-tools"))
import g95_lut_selector_build as S                                # noqa: E402
import g95_nova_v13_12_zh_build as V                              # noqa: E402
from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB               # noqa: E402
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE  # noqa: E402
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_SP)      # noqa: E402

MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)


def find_block(img: bytes) -> tuple[int, int]:
    """Return (plugin-relative offset, runtime VA) of the bug2 hook block."""
    inst = bytes(img[V.INST_OFF:V.INST_OFF + V.INST_MAX])
    pair = bytes(S.assemble(S.mm("r4", V.BUG2_SITE), 0, "pair"))
    rel = inst.find(pair)
    assert rel >= 0, "bug2 hook block not found in built installer"
    return V.INST_OFF + rel, V.PLUGIN_LOAD + V.INST_OFF + rel


def block_end(img: bytes, block_va: int) -> int:
    """First instruction after the block's final `str r1, [r4]`."""
    off = block_va - V.PLUGIN_LOAD
    for ins in MD.disasm(bytes(img[off:off + 0x40]), block_va):
        if ins.mnemonic == "str" and ins.op_str.startswith("r1, [r4"):
            return ins.address + ins.size
    raise AssertionError("bug2 block has no final str")


def run_block(img: bytes, block_va: int, end: int, site_word: int) -> int:
    """Execute the built block; return the final site word."""
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(V.PLUGIN_LOAD, 0x20000)
    uc.mem_write(V.PLUGIN_LOAD, img)
    uc.mem_map(V.BUG2_SITE & ~0xFFF, 0x3000)
    uc.mem_write(V.BUG2_SITE, struct.pack("<I", site_word))
    uc.mem_map(0x05F00000, 0x2000)
    uc.reg_write(UC_ARM_REG_SP, 0x05F01000)
    uc.reg_write(UC_ARM_REG_LR, 0x05F01000)
    hit_end = []

    def on_code(uc_, addr, _size, _):
        if addr == end:
            hit_end.append(addr)
            uc_.emu_stop()

    uc.hook_add(UC_HOOK_CODE, on_code)
    uc.emu_start(block_va | 1, 0, count=300)
    assert hit_end, "block did not fall through to 0x%08X" % end
    return struct.unpack("<I", uc.mem_read(V.BUG2_SITE, 4))[0]


def main() -> int:
    img = open(V.OUT, "rb").read()
    rel, va = find_block(img)
    end = block_end(img, va)
    print("block offset %#x  va %#x  end %#x  site %#x  stub %#x" %
          (rel, va, end, V.BUG2_SITE, V.BUG2_STUB_VA))
    ok = True

    def chk(cond, msg):
        nonlocal ok
        print("  [%s] %s" % ("PASS" if cond else "FAIL", msg))
        ok = ok and cond

    w = run_block(img, va, end, V.BUG2_ORIG)
    chk(w == V.BUG2_BL, "orig site -> BL written (got 0x%08X, want 0x%08X)" % (w, V.BUG2_BL))

    other = 0xDEADBEEF
    w2 = run_block(img, va, end, other)
    chk(w2 == other, "foreign site -> untouched (got 0x%08X)" % w2)

    ins = next(MD.disasm(struct.pack("<I", w), V.BUG2_SITE), None)
    chk(ins is not None and ins.mnemonic == "bl" and
        int(ins.op_str.lstrip("#"), 0) == V.BUG2_STUB_VA,
        "BL decodes to stub (%s %s)" % (ins.mnemonic, ins.op_str) if ins else "no decode")

    print("\nBUG2 INSTALLER SIM: %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
