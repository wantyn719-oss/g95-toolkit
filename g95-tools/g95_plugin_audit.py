#!/usr/bin/env python3
"""Audit a G95P plugin's call targets before it is written to the card.

The plugin's code is assembled at runtime addresses, but the trampoline is
copied to a different runtime address, so each code region is disassembled at
its real execution base. Every bl / movw+movt+blx target must be:
  * one of the known firmware functions (FS / raw cache / original callee), or
  * inside the plugin's own runtime range / the trampoline range.

Usage: python g95_plugin_audit.py archive/experiments/lut_probe2_v2/G95LDR.BIN
"""
from __future__ import annotations

import os
import struct
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_addr as A                                              # noqa: E402
from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB               # noqa: E402
from capstone.arm import ARM_OP_IMM, ARM_OP_REG                   # noqa: E402

PLUGIN_LOAD = A.PLUGIN_LOAD_RT
TRAMP_VA = A.LOADER_BRIDGE_RT + 0xF00
INST_OFF, INST_MAX = 0x020, 0x100
LOG_OFF, LOG_MAX = 0x120, 0x100
SYNC_OFF, SYNC_MAX = 0x1A0, 0x80
TRAMP_OFF, TRAMP_MAX = 0x220, 0x40
STUB_OFF, STUB_MAX = 0x260, 0x80
PLUGIN_SIZE = 0xF20

EXTERNAL = {
    A.program_link_to_runtime(0x0437F534): "fs_parse_path",
    A.program_link_to_runtime(0x042E8268): "fs_open",
    A.program_link_to_runtime(0x042E8552): "fs_write",
    A.program_link_to_runtime(0x042E839E): "fs_close",
    A.program_link_to_runtime(0x043C285E): "fs cache flush wrapper",
    A.program_link_to_runtime(0x044CAFFC): "dcache_clean(addr, len)",
    A.program_link_to_runtime(0x044CAF3C): "raw ARM dcache clean+invalidate",
    A.program_link_to_runtime(0x044CB110): "raw ARM icache invalidate all",
    A.program_link_to_runtime(0x04227558): "original image-engine callee",
    A.program_link_to_runtime(0x041DBB78): "original LUT commit",
}


def internal(tgt: int) -> bool:
    return (PLUGIN_LOAD <= tgt < PLUGIN_LOAD + PLUGIN_SIZE) or \
           (TRAMP_VA <= tgt < TRAMP_VA + TRAMP_MAX)


def audit_region(code: bytes, base: int, name: str) -> list[str]:
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    md.detail = True
    regs: dict[int, int] = {}
    bad: list[str] = []
    for x in md.disasm(code, base):
        try:
            ops = x.operands
        except Exception:
            continue
        if x.mnemonic in ("movw", "mov.w") and len(ops) == 2:
            try:
                regs[ops[0].reg] = ops[1].imm & 0xFFFF
            except Exception:
                pass
        elif x.mnemonic == "movt" and len(ops) == 2:
            try:
                regs[ops[0].reg] = (regs.get(ops[0].reg, 0) & 0xFFFF) | \
                                   ((ops[1].imm & 0xFFFF) << 16)
            except Exception:
                pass
        elif x.mnemonic.startswith(("ldr", "mov")) and ops:
            try:
                regs.pop(ops[0].reg, None)
            except Exception:
                pass
        elif x.mnemonic == "bl" and ops and ops[0].type == ARM_OP_IMM:
            tgt = ops[0].imm & 0xFFFFFFFF
            ok = tgt in EXTERNAL or internal(tgt)
            label = EXTERNAL.get(tgt, "internal" if internal(tgt) else "UNKNOWN")
            print(f"  {name} {x.address:08x}: bl -> {tgt:#010x} {'OK' if ok else 'FAIL'} {label}")
            if not ok:
                bad.append(f"{name} {x.address:#x} bl -> {tgt:#x}")
        elif x.mnemonic in ("b", "b.w") and ops and ops[0].type == ARM_OP_IMM:
            tgt = ops[0].imm & 0xFFFFFFFF
            ok = tgt in EXTERNAL or internal(tgt)
            label = EXTERNAL.get(tgt, "internal" if internal(tgt) else "UNKNOWN")
            print(f"  {name} {x.address:08x}: {x.mnemonic} -> {tgt:#010x} {'OK' if ok else 'FAIL'} {label}")
            if not ok:
                bad.append(f"{name} {x.address:#x} {x.mnemonic} -> {tgt:#x}")
        elif x.mnemonic == "blx" and ops and ops[0].type == ARM_OP_REG:
            val = regs.get(ops[0].reg)
            if val is None:
                continue
            ok = val in EXTERNAL or internal(val)
            label = EXTERNAL.get(val, "internal" if internal(val) else "UNKNOWN")
            print(f"  {name} {x.address:08x}: blx -> {val:#010x} {'OK' if ok else 'FAIL'} {label}")
            if not ok:
                bad.append(f"{name} {x.address:#x} blx -> {val:#x}")
    return bad


def main() -> None:
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        BASE, "archive/experiments/lut_probe2_v2/G95LDR.BIN")
    blob = open(path, "rb").read()
    if blob[:4] != b"G95P":
        raise SystemExit("not a G95P plugin")
    ver, hsz, fsz, entry, load, crc, api, flags = struct.unpack_from("<HHIIIIII", blob, 4)
    if load != PLUGIN_LOAD or fsz != len(blob):
        raise SystemExit(f"unexpected load/size: {load:#x}/{fsz:#x}")
    print(f"plugin {path}: size {fsz}, entry {entry:#x}, load {load:#x}, flags {flags}")
    bad: list[str] = []
    bad += audit_region(blob[INST_OFF:INST_OFF + INST_MAX], PLUGIN_LOAD + INST_OFF, "inst")
    bad += audit_region(blob[LOG_OFF:LOG_OFF + LOG_MAX], PLUGIN_LOAD + LOG_OFF, "log")
    bad += audit_region(blob[SYNC_OFF:SYNC_OFF + SYNC_MAX], PLUGIN_LOAD + SYNC_OFF, "sync")
    bad += audit_region(blob[TRAMP_OFF:TRAMP_OFF + TRAMP_MAX], TRAMP_VA, "tramp")
    bad += audit_region(blob[STUB_OFF:STUB_OFF + STUB_MAX], PLUGIN_LOAD + STUB_OFF, "stub")
    if bad:
        print("PLUGIN AUDIT FAIL")
        for b in bad:
            print("  ", b)
        sys.exit(1)
    print("PLUGIN AUDIT PASS")


if __name__ == "__main__":
    main()
