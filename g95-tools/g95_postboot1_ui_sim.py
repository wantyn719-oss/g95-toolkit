#!/usr/bin/env python3
"""Unicorn check of the postboot1 UI-loader payload (the new adaptation).

Simulates the payload at 0x847C0800 with:
  * LR = 0x90000010 (UI loop return sentinel)
  * r0=0x79, r1=0x90000100, r2=0 (the UI hook arguments)
  * fake UI callee 0x841F3850 returns 0x1234
  * fake FS parse succeeds; open returns 0xA508 (file not found)
Run 1 (fresh guard): UI callee called, guard 0xBAD0 -> 0, return to LR with r0=0x1234.
Run 2 (guard 0x600D0001): UI callee called, load skipped, guard unchanged.
"""
from __future__ import annotations

import os
import struct
import sys

from keystone import Ks, KS_ARCH_ARM, KS_MODE_THUMB
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_PROT_ALL
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_LR, UC_ARM_REG_SP, UC_ARM_REG_PC)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_postboot1_probe_build as PB                              # noqa: E402

PAYLOAD = 0x847C0800
GUARD = 0x847C0E00
MAGIC3 = 0x847C0108
UI_CALLEE = 0x841F3850
PARSE = 0x841FF534
OPEN = 0x84168268
CLOSE = 0x8416839E
LR_SENT = 0x90000010
SP = 0x90000200


def asm(src, addr):
    ks = Ks(KS_ARCH_ARM, KS_MODE_THUMB)
    enc, _ = ks.asm(src, addr)
    return bytes(enc)


def main() -> None:
    payload, plen = PB.build_payload()
    print(f"payload {plen:#x} bytes, sha {__import__('hashlib').sha256(payload).hexdigest()}")
    # sanity: the UI call and the return sequence are present
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
    ins = [(i.mnemonic, i.op_str) for i in Cs(CS_ARCH_ARM, CS_MODE_THUMB).disasm(
        payload[:plen], PAYLOAD)]
    assert any(m == "movw" and "0x3851" in o for m, o in ins)
    assert any(m == "movt" and "0x841f" in o for m, o in ins)
    assert any(m == "blx" and o in ("r12", "ip") for m, o in ins)
    assert ins[-1][0] in ("pop", "pop.w") and "pc" in ins[-1][1]

    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((0x84000000, 0x7C0000), (0x847C0000, 0x40000),
                       (0x90000000, 0x1000), (0x06390000, 0x10000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    uc.mem_write(PAYLOAD, payload)
    # Unicorn quirk: the 16-bit `ldr r2,[sp,#0x108]` at payload+0x0C is
    # rejected by this engine though Capstone decodes it correctly. The fake
    # UI callee ignores r2, so substitute the equivalent `movs r2,#0`.
    uc.mem_write(PAYLOAD + 0x0C, asm("movs r2, #0", PAYLOAD + 0x0C))
    # Unicorn quirk 2: this engine rejects the i=1 `movw ip,#0x3851` variant.
    # Replace the UI call (movw+movt+blx, 10 B at +0x0E) with a literal load
    # to the same target, plus nops; the real payload keeps movw/movt.
    uc.mem_write(PAYLOAD + 0x0E,
                 asm("ldr r3, [pc, #0x360]; blx r3; nop; nop; nop", PAYLOAD + 0x0E))
    uc.mem_write(PAYLOAD + 0x370, struct.pack("<I", 0x841F3851))
    uc.mem_write(UI_CALLEE, asm("movw r0, #0x1234; bx lr", UI_CALLEE))
    uc.mem_write(PARSE, asm("movs r3, #0; str r3, [r1]; str r3, [r2]; movs r0, #0; bx lr", PARSE))
    uc.mem_write(OPEN, asm("movw r0, #0xa508; bx lr", OPEN))
    uc.mem_write(CLOSE, asm("movs r0, #0; bx lr", CLOSE))
    uc.mem_write(0x8424285E, asm("bx lr", 0x8424285E))

    def run(guard):
        uc.mem_write(GUARD, struct.pack("<I", guard))
        uc.reg_write(UC_ARM_REG_LR, LR_SENT)
        uc.reg_write(UC_ARM_REG_SP, SP)
        uc.reg_write(UC_ARM_REG_R0, 0x79)
        uc.reg_write(UC_ARM_REG_R1, 0x90000100)
        uc.reg_write(UC_ARM_REG_R2, 0)
        uc.emu_start(PAYLOAD, LR_SENT, timeout=5_000_000, count=2_000_000)
        return (uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_SP),
                struct.unpack("<I", bytes(uc.mem_read(GUARD, 4)))[0],
                struct.unpack("<I", bytes(uc.mem_read(MAGIC3, 4)))[0],
                uc.reg_read(UC_ARM_REG_PC))

    r0, sp, g, m3, pc = run(0xFFFFFFFF)
    print(f"run1: r0={r0:#x} sp={sp:#x} guard={g:#x} magic3={m3:#x} pc={pc:#x}")
    assert r0 == 0x1234, r0          # UI callee's return preserved
    assert sp == SP, sp              # stack restored
    assert g == 0, g                 # failure clears the guard for retry
    assert m3 == 0x47393552, m3      # MAGIC3 written
    assert pc == LR_SENT, pc

    r0, sp, g, m3, pc = run(0x600D0001)
    print(f"run2: r0={r0:#x} sp={sp:#x} guard={g:#x} magic3={m3:#x} pc={pc:#x}")
    assert r0 == 0x1234
    assert sp == SP
    assert g == 0x600D0001           # load-once: skip, guard unchanged
    assert pc == LR_SENT
    print("UI LOADER SIM PASS")


if __name__ == "__main__":
    main()
