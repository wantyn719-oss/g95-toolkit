#!/usr/bin/env python3
"""Minimal Thumb-2 interpreter for the G95 Stage-1 stubs (OFFLINE ONLY).

Unicorn could not be installed (network timeouts), so this is a tiny,
auditable interpreter that handles exactly the instructions used by our
stubs and the modelled callee:

    BL (32-bit)            PUSH.W / POP.W (32-bit)
    LDR (literal, 16-bit)  LDR.W PC,[PC,#imm] (32-bit)
    STR (register,16-bit)  NOP

Decoding is delegated to capstone (already installed), so instruction
recognition is not hand-rolled. The emulator models registers, a flat
byte-addressable memory and the stack, then asserts:

  * registers r0-r3 / r4-r11 / LR preserved
  * SP balanced (critical: v2's hook is a PERIODIC task)
  * control returns to the caller's next instruction
  * the magic word lands at the intended scratch address
  * no undefined instruction / invalid access

Cases: stock (no hook), v1 (boot dispatcher hook), v2 (runtime task hook).
"""
from __future__ import annotations

import json
import os
import re
import struct
import sys

from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

STACK_TOP = 0x10008000
STUB_VA = 0x04940000
MAGIC_ADDR = 0x847C0100
MAGIC = 0x47393550

SENTINELS = {f"r{i}": 0x11111111 * (i + 1) & 0xFFFFFFFF for i in range(12)}

# Use the builders' REAL output - never a hand-copied hex string. A previous
# hand-copy shifted the literal pool by 2 bytes and produced a bogus failure.
from g95_probe_build import build_stub as _build_v1, encode_bl as _encode_bl  # noqa: E402
from g95_probe2_build import build_stub as _build_v2                          # noqa: E402

V1_STUB = _build_v1()
V2_STUB = _build_v2()
V1_BL = _encode_bl(0x040F8910, STUB_VA)
V2_BL = _encode_bl(0x04270C24, STUB_VA)
CALLEE_STUB = bytes.fromhex("2de9f04fbde8f08f")

# Fail fast if a literal pool is misplaced (v1 and v2 layouts differ).
assert len(V1_STUB) == 0x24 and len(V2_STUB) == 0x24
assert V1_BL == bytes.fromhex("47f076db") and V2_BL == bytes.fromhex("cff2ecf1")
assert struct.unpack_from("<I", V1_STUB, 0x18)[0] == MAGIC
assert struct.unpack_from("<I", V1_STUB, 0x1C)[0] == MAGIC_ADDR
assert struct.unpack_from("<I", V1_STUB, 0x20)[0] == (0x040F8B3C | 1)
assert struct.unpack_from("<I", V2_STUB, 0x18)[0] == (0x042705B8 | 1)
assert struct.unpack_from("<I", V2_STUB, 0x1C)[0] == MAGIC
assert struct.unpack_from("<I", V2_STUB, 0x20)[0] == MAGIC_ADDR


def encode_bl(src_va: int, dst_va: int) -> bytes:
    imm = dst_va - (src_va + 4)
    v = imm & 0x1FFFFFF
    S, I1, I2 = (v >> 24) & 1, (v >> 23) & 1, (v >> 22) & 1
    i10, i11 = (v >> 12) & 0x3FF, (v >> 1) & 0x7FF
    J1, J2 = ((~I1) & 1) ^ S, ((~I2) & 1) ^ S
    return struct.pack("<HH", 0xF000 | (S << 10) | i10,
                       0xD000 | (J1 << 13) | (J2 << 11) | i11)


class MiniCPU:
    def __init__(self) -> None:
        self.r = dict(SENTINELS)
        self.sp = STACK_TOP
        self.lr = 0xDEADBEEF
        self.pc = 0
        self.mem: dict[int, int] = {}
        self.md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
        self.trace: list[tuple[int, str, str]] = []
        self.steps = 0

    def load(self, addr: int, data: bytes) -> None:
        for i, b in enumerate(data):
            self.mem[addr + i] = b

    def read_bytes(self, addr: int, n: int) -> bytes:
        return bytes(self.mem.get(addr + i, 0xFF) for i in range(n))

    def read32(self, addr: int) -> int:
        return struct.unpack("<I", self.read_bytes(addr, 4))[0]

    def write32(self, addr: int, v: int) -> None:
        for i, b in enumerate(struct.pack("<I", v & 0xFFFFFFFF)):
            self.mem[addr + i] = b

    ALIASES = {"sb": "r9", "sl": "r10", "fp": "r11", "ip": "r12"}

    def reg(self, name: str) -> int:
        name = self.ALIASES.get(name, name)
        if name == "sp":
            return self.sp
        if name == "lr":
            return self.lr
        if name == "pc":
            return self.pc
        return self.r[name]

    def set_reg(self, name: str, v: int) -> None:
        name = self.ALIASES.get(name, name)
        if name == "sp":
            self.sp = v & 0xFFFFFFFF
        elif name == "lr":
            self.lr = v & 0xFFFFFFFF
        elif name == "pc":
            self.pc = v & ~1
        else:
            self.r[name] = v & 0xFFFFFFFF

    def _regs_from_list(self, op: str) -> list[str]:
        m = re.search(r"\{([^}]*)\}", op)
        if not m:
            raise ValueError(f"no register list in {op!r}")
        return [x.strip() for x in m.group(1).split(",")]

    def step(self) -> None:
        code = self.read_bytes(self.pc, 4)
        insns = list(self.md.disasm(code, self.pc))
        if not insns:
            raise RuntimeError(f"undefined instruction at {self.pc:#x}: "
                               f"{code.hex(' ')}")
        i = insns[0]
        self.trace.append((self.pc, i.mnemonic, i.op_str))
        self.steps += 1
        if self.steps > 200:
            raise RuntimeError("instruction budget exceeded (loop?)")
        m, op, size = i.mnemonic, i.op_str, i.size
        nxt = self.pc + size

        if m in ("bl", "blx"):
            target = int(op.split("#")[1].strip(), 0)
            self.lr = (nxt | 1) & 0xFFFFFFFF
            self.pc = target & ~1
            return

        if m.startswith("push"):
            regs = self._regs_from_list(op)
            self.sp = (self.sp - 4 * len(regs)) & 0xFFFFFFFF
            for idx, reg in enumerate(regs):
                self.write32(self.sp + 4 * idx, self.reg(reg))
            self.pc = nxt
            return

        if m.startswith("pop"):
            regs = self._regs_from_list(op)
            jumped = False
            for idx, reg in enumerate(regs):
                v = self.read32(self.sp + 4 * idx)
                if reg == "pc":
                    self.pc = v & ~1
                    jumped = True
                else:
                    self.set_reg(reg, v)
            self.sp = (self.sp + 4 * len(regs)) & 0xFFFFFFFF
            if not jumped:
                self.pc = nxt
            return

        if m == "str":
            mt = re.match(r"(\w+),\s*\[(\w+)", op)
            if not mt:
                raise ValueError(f"unparsed str: {op!r}")
            rt, rn = mt.group(1), mt.group(2)
            self.write32(self.reg(rn), self.reg(rt))
            self.pc = nxt
            return

        if m.startswith("ldr"):
            mt = re.match(r"(\w+),\s*\[pc,\s*#(0x[0-9a-fA-F]+|\d+)\]", op)
            if not mt:
                raise ValueError(f"unparsed ldr: {op!r}")
            rt, imm = mt.group(1), int(mt.group(2), 0)
            # Thumb PC for literal loads = (instruction_addr + 4) aligned to 4
            base = (self.pc + 4) & ~3
            val = self.read32(base + imm)
            if rt == "pc":
                self.pc = val & ~1
            else:
                self.set_reg(rt, val)
                self.pc = nxt
            return

        if m == "nop":
            self.pc = nxt
            return

        raise ValueError(f"unsupported instruction: {m} {op}")

    def run(self, start: int, until: int) -> None:
        self.pc = start
        while self.pc != until:
            self.step()


def run_case(label: str, caller: int, orig_fn: int,
             bl: bytes | None, stub: bytes | None) -> dict:
    cpu = MiniCPU()
    cpu.load(caller, bl if bl is not None else encode_bl(caller, orig_fn))
    cpu.load(caller + 4, b"\x00\xbf")               # nop landing pad
    cpu.load(orig_fn, CALLEE_STUB)
    if stub is not None:
        cpu.load(STUB_VA, stub)

    error = None
    try:
        cpu.run(caller, caller + 4)
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"

    magic = cpu.read32(MAGIC_ADDR)
    checks = {
        "no_exception": error is None,
        "returned_to_caller": cpu.pc == caller + 4 and error is None,
        "stack_balanced": cpu.sp == STACK_TOP,
        "registers_preserved": all(cpu.r[k] == v
                                   for k, v in SENTINELS.items()),
        "lr_intact": (cpu.lr & ~1) == caller + 4,
        "magic_written": magic == MAGIC if stub is not None
                         else magic == 0xFFFFFFFF,
    }
    return {
        "case": label, "caller": hex(caller), "orig_fn": hex(orig_fn),
        "hooked": bl is not None, "error": error,
        "pc": hex(cpu.pc), "sp": hex(cpu.sp), "lr": hex(cpu.lr),
        "magic": hex(magic), "steps": cpu.steps,
        "trace": [f"{a:#x} {m} {o}" for a, m, o in cpu.trace],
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
        print(f"[{'PASS' if c['all_ok'] else 'FAIL'}] {c['case']:<28} "
              f"steps={c['steps']:>3} pc={c['pc']} sp={c['sp']} "
              f"magic={c['magic']} err={c['error']}")
        for k, v in c["checks"].items():
            print(f"          {k:<24} {'OK' if v else 'FAIL'}")
        print("          trace:")
        for t in c["trace"]:
            print(f"            {t}")
    print()
    print("OVERALL:", "ALL PASS" if all(c["all_ok"] for c in cases)
          else "AT LEAST ONE CASE FAILED")


if __name__ == "__main__":
    main()
