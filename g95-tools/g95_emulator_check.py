#!/usr/bin/env python3
"""Offline Unicorn emulation of the G95 Stage-1 stubs (NO camera I/O).

Purpose: before ever flashing another modified `program`, run the injected
stub plus a minimal model of its call chain in a CPU emulator and assert:

  * registers r0-r3 and r4-r11 are preserved
  * the stack pointer is balanced (no leak on a periodic task)
  * control returns to the caller's next instruction with LR intact
  * the magic word lands exactly at the intended scratch address
  * no invalid memory access / undefined instruction

Three cases:
  stock   - original `bl <orig_fn>`, no hook (control for the harness itself)
  v1      - hook at 0x040F8910 (boot dispatcher)  -> stub -> 0x040F8B3C
  v2      - hook at 0x04270C24 (runtime task)     -> stub -> 0x042705B8

The callee is modelled by a minimal `push.w {r4-r11,lr}` / `pop.w
{r4-r11,pc}` pair. That is enough to check the stub's interaction with the
call convention; it does NOT model the real function body.
"""
from __future__ import annotations

import json
import os
import struct
import sys

try:
    from unicorn import (Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE,
                         UcError)
    from unicorn.arm_const import (UC_ARM_REG_SP, UC_ARM_REG_LR,
                                  UC_ARM_REG_PC, UC_ARM_REG_CPSR,
                                  UC_ARM_REG_R0, UC_ARM_REG_R1,
                                  UC_ARM_REG_R2, UC_ARM_REG_R3,
                                  UC_ARM_REG_R4, UC_ARM_REG_R5,
                                  UC_ARM_REG_R6, UC_ARM_REG_R7,
                                  UC_ARM_REG_R8, UC_ARM_REG_R9,
                                  UC_ARM_REG_R10, UC_ARM_REG_R11)
except ImportError as exc:
    raise SystemExit(f"unicorn is required: {exc}")

CODE_BASE = 0x04000000
CODE_SIZE = 0x01000000          # 0x04000000 .. 0x05000000
RAM_BASE = 0x847C0000
RAM_SIZE = 0x00010000
STACK_BASE = 0x10000000
STACK_SIZE = 0x00010000
STACK_TOP = 0x10008000
STUB_VA = 0x04940000
MAGIC_ADDR = 0x847C0100
MAGIC = 0x47393550

SENTINELS = {
    UC_ARM_REG_R0: 0x11111111, UC_ARM_REG_R1: 0x22222222,
    UC_ARM_REG_R2: 0x33333333, UC_ARM_REG_R3: 0x44444444,
    UC_ARM_REG_R4: 0x55555555, UC_ARM_REG_R5: 0x66666666,
    UC_ARM_REG_R6: 0x77777777, UC_ARM_REG_R7: 0x88888888,
    UC_ARM_REG_R8: 0x99999999, UC_ARM_REG_R9: 0xAAAAAAAA,
    UC_ARM_REG_R10: 0xBBBBBBBB, UC_ARM_REG_R11: 0xCCCCCCCC,
}

# Builders' real output. A hand-copied hex string once shifted the literal
# pool by two bytes and produced a bogus "unmapped write" failure.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from g95_probe_build import build_stub as _build_v1, encode_bl as _encode_bl  # noqa: E402
from g95_probe2_build import build_stub as _build_v2                          # noqa: E402

V1_STUB, V2_STUB = _build_v1(), _build_v2()
V1_BL = _encode_bl(0x040F8910, STUB_VA)
V2_BL = _encode_bl(0x04270C24, STUB_VA)
assert len(V1_STUB) == len(V2_STUB) == 0x24
assert V1_BL == bytes.fromhex("47f076db")
assert V2_BL == bytes.fromhex("cff2ecf1")

# Minimal callee: push.w {r4-r11,lr} ; pop.w {r4-r11,pc}
CALLEE_STUB = bytes.fromhex("2de9f04fbde8f08f")


def encode_bl(src_va: int, dst_va: int) -> bytes:
    imm = dst_va - (src_va + 4)
    v = imm & 0x1FFFFFF
    S, I1, I2 = (v >> 24) & 1, (v >> 23) & 1, (v >> 22) & 1
    i10, i11 = (v >> 12) & 0x3FF, (v >> 1) & 0x7FF
    J1, J2 = ((~I1) & 1) ^ S, ((~I2) & 1) ^ S
    return struct.pack("<HH", 0xF000 | (S << 10) | i10,
                       0xD000 | (J1 << 13) | (J2 << 11) | i11)


def run_case(label: str, caller: int, orig_fn: int, bl: bytes | None,
             stub: bytes | None) -> dict:
    mu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    mu.mem_map(CODE_BASE, CODE_SIZE)
    mu.mem_map(RAM_BASE, RAM_SIZE)
    mu.mem_map(STACK_BASE, STACK_SIZE)

    # caller: BL (patched or original) followed by a NOP landing pad
    mu.mem_write(caller, bl if bl is not None else encode_bl(caller, orig_fn))
    mu.mem_write(caller + 4, b"\x00\xbf")               # nop (Thumb)
    # callee stub
    mu.mem_write(orig_fn, CALLEE_STUB)
    if stub is not None:
        mu.mem_write(STUB_VA, stub)
    # scratch RAM starts blank
    mu.mem_write(RAM_BASE, b"\xff" * RAM_SIZE)

    mu.reg_write(UC_ARM_REG_SP, STACK_TOP)
    mu.reg_write(UC_ARM_REG_LR, 0xDEADBEEF)
    for reg, val in SENTINELS.items():
        mu.reg_write(reg, val)

    trace: list[int] = []
    mu.hook_add(UC_HOOK_CODE,
                lambda uc, addr, size, _: trace.append(addr))

    error = None
    try:
        # Unicorn selects Thumb state from bit 0 of the start address.
        mu.emu_start(caller | 1, caller + 4, timeout=2_000_000, count=200)
    except UcError as exc:
        error = f"{type(exc).__name__}: {exc}"

    pc = mu.reg_read(UC_ARM_REG_PC) & ~1
    sp = mu.reg_read(UC_ARM_REG_SP)
    lr = mu.reg_read(UC_ARM_REG_LR)
    regs = {f"r{i}": mu.reg_read(r)
            for i, r in enumerate([UC_ARM_REG_R0, UC_ARM_REG_R1,
                                   UC_ARM_REG_R2, UC_ARM_REG_R3,
                                   UC_ARM_REG_R4, UC_ARM_REG_R5,
                                   UC_ARM_REG_R6, UC_ARM_REG_R7,
                                   UC_ARM_REG_R8, UC_ARM_REG_R9,
                                   UC_ARM_REG_R10, UC_ARM_REG_R11])}
    magic = struct.unpack("<I", bytes(mu.mem_read(MAGIC_ADDR, 4)))[0]

    checks = {
        "no_exception": error is None,
        "returned_to_caller": pc == caller + 4 and error is None,
        "stack_balanced": sp == STACK_TOP,
        "registers_preserved": all(regs[f"r{i}"] == v
                                   for i, (_, v) in enumerate(SENTINELS.items())),
        "lr_intact": (lr & ~1) == (caller + 4),
        "magic_written": magic == MAGIC if stub is not None else magic == 0xFFFFFFFF,
    }
    return {
        "case": label, "caller": hex(caller), "orig_fn": hex(orig_fn),
        "hooked": bl is not None, "error": error,
        "pc": hex(pc), "sp": hex(sp), "lr": hex(lr),
        "magic": hex(magic), "regs": {k: hex(v) for k, v in regs.items()},
        "instructions_executed": len(trace),
        "trace": [hex(a) for a in trace[:12]],
        "checks": checks, "all_ok": all(checks.values()),
    }


def main() -> None:
    cases = [
        run_case("stock (no hook)", 0x040F8910, 0x040F8B3C, None, None),
        run_case("v1 boot-dispatcher hook", 0x040F8910, 0x040F8B3C,
                 V1_BL, V1_STUB),
        run_case("v2 runtime-task hook", 0x04270C24, 0x042705B8,
                 V2_BL, V2_STUB),
    ]
    print(json.dumps(cases, indent=2))
    print()
    for c in cases:
        status = "PASS" if c["all_ok"] else "FAIL"
        print(f"[{status}] {c['case']:<28} instrs={c['instructions_executed']:>3} "
              f"pc={c['pc']} sp={c['sp']} magic={c['magic']} "
              f"err={c['error']}")
        for k, v in c["checks"].items():
            print(f"          {k:<24} {'OK' if v else 'FAIL'}")
    print()
    print("OVERALL:", "ALL PASS" if all(c["all_ok"] for c in cases)
          else "AT LEAST ONE CASE FAILED")


if __name__ == "__main__":
    main()
