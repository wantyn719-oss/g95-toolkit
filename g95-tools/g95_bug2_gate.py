#!/usr/bin/env python3
"""v13.12 bug2 gate — verify the Playback-message filter offline.

Checks:
  1. the bug2 stub bytes at RESERVE_OFF match the builder output;
  2. the installer contains the (BUG2_SITE, BUG2_ORIG, BUG2_BL) movw/movt pairs;
  3. the font unhook block contains the BUG2_SITE restore pair;
  4. Unicorn: with menu-open the 0xEC001 payload Playback bit is cleared;
     with menu-closed it is preserved.

Usage: python g95-tools/g95_bug2_gate.py
"""
from __future__ import annotations

import os
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "g95-tools"))
import g95_nova_v13_12_zh_build as V                              # noqa: E402
import g95_lut_selector_build as S                                # noqa: E402
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_SP,
                               UC_ARM_REG_LR, UC_ARM_REG_PC)


def mm_pair(reg: str, val: int) -> bytes:
    return bytes(S.assemble(S.mm(reg, val), 0, "pair"))


def main() -> int:
    img = open(V.OUT, "rb").read()
    ok = True

    def chk(cond, msg):
        nonlocal ok
        print("  [%s] %s" % ("PASS" if cond else "FAIL", msg))
        ok = ok and cond

    stub = V.build_bug2_stub()
    print("stub len", len(stub), "site", hex(V.BUG2_SITE), "orig", hex(V.BUG2_ORIG),
          "bl", hex(V.BUG2_BL))
    chk(len(stub) <= 0x40, "stub fits reserve slot")
    chk(img[V.RESERVE_OFF:V.RESERVE_OFF + len(stub)] == stub, "stub bytes at RESERVE_OFF")

    inst = bytes(img[V.INST_OFF:V.INST_OFF + V.INST_MAX])
    chk(mm_pair("r4", V.BUG2_SITE) in inst, "installer references BUG2_SITE (r4)")
    chk(mm_pair("r1", V.BUG2_ORIG) in inst, "installer references BUG2_ORIG (r1)")
    chk(mm_pair("r1", V.BUG2_BL) in inst, "installer references BUG2_BL (r1)")

    # SSOT: the hook site's original word must come from the firmware itself.
    prog = open(os.path.join(ROOT, "firmware/decoded/03_program.bin"), "rb").read()
    fw_word = struct.unpack_from("<I", prog, V.BUG2_SITE_LINK - 0x04000000)[0]
    chk(fw_word == V.BUG2_ORIG,
        "firmware word @%#x = %#010x (want %#010x)" % (V.BUG2_SITE_LINK, fw_word, V.BUG2_ORIG))
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB          # noqa: PLC0415
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    ins = list(md.disasm(prog[V.BUG2_SITE_LINK - 0x04000000:
                              V.BUG2_SITE_LINK - 0x04000000 + 4], V.BUG2_SITE_LINK))
    chk([i.mnemonic for i in ins] == ["ldr", "subs"] and
        ins[0].op_str.startswith("r0, [pc,") and ins[1].op_str == "r3, r4, #1",
        "hook site prologue: " + " ; ".join(f"{i.mnemonic} {i.op_str}" for i in ins))
    # The stub reads the payload pointer from [sp_orig+0x10]; lock that layout.
    nxt = list(md.disasm(prog[V.BUG2_SITE_LINK - 0x04000000 + 4:
                             V.BUG2_SITE_LINK - 0x04000000 + 6], V.BUG2_SITE_LINK + 4))
    chk(len(nxt) == 1 and nxt[0].mnemonic == "ldr" and nxt[0].op_str == "r1, [sp, #0x10]",
        "payload slot follows site: " + " ; ".join(f"{i.mnemonic} {i.op_str}" for i in nxt))

    font_blk = bytes(img[V.FONT_READ_OFF:V.FONT_READ_OFF + V.FONT_READ_MAX])
    chk(mm_pair("r4", V.BUG2_SITE) in font_blk, "unhook references BUG2_SITE (r4)")
    chk(mm_pair("r1", V.BUG2_ORIG) in font_blk, "unhook references BUG2_ORIG (r1)")

    # Unicorn: run the stub with a forged stack/payload
    for flags, want, label in ((1, 0x00000000, "menu open"), (0, 0x00000020, "menu closed")):
        uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        uc.mem_map(V.RESERVE_OFF & ~0xFFF, 0x2000)
        uc.mem_map(V.STATE_VA & ~0xFFF, 0x2000)
        uc.mem_map(0x05F00000, 0x2000)
        uc.mem_write(V.RESERVE_OFF, stub)
        uc.mem_write(V.STATE_VA + 0x0C, bytes([flags]))
        payload = 0x05F00000
        uc.mem_write(payload, struct.pack("<IIII", 0, 0, 0, 0x20) + b"\x00" * 0x44)
        sp = 0x05F01000
        uc.mem_write(sp + 0x10, struct.pack("<I", payload))
        uc.reg_write(UC_ARM_REG_R4, 0)
        uc.reg_write(UC_ARM_REG_SP, sp)
        uc.reg_write(UC_ARM_REG_LR, 0x05F01000)
        try:
            uc.emu_start(V.RESERVE_OFF | 1, 0x05F01000, count=2000)
            err = None
        except Exception as exc:              # noqa: BLE001
            err = str(exc)
        w3 = struct.unpack("<I", uc.mem_read(payload + 0xC, 4))[0]
        chk(err is None and w3 == want,
            "%s: word3=0x%08X (want 0x%08X) %s" % (label, w3, want, err or ""))

    print("\nBUG2 GATE: %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
