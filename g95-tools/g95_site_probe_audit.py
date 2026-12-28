#!/usr/bin/env python3
"""G2 audit for the 8-site image-path counter probe."""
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
TABLE_OFF, TABLE_N, TABLE_ENT = 0x200, 8, 24
TRAMP_OFF, TRAMP_STRIDE = 0x300, 0x40
INST_OFF, INST_MAX = 0x020, 0x120
SYNC_OFF, SYNC_MAX = 0x140, 0xC0
PLUGIN_SIZE = 0x540
DCACHE_CLEAN = A.program_link_to_runtime(0x044CAFFC)


def internal(t: int) -> bool:
    return PLUGIN_LOAD <= t < PLUGIN_LOAD + PLUGIN_SIZE


def audit(code: bytes, base: int, name: str, extra: set[int]) -> list[str]:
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
                regs[ops[0].reg] = (regs.get(ops[0].reg, 0) & 0xFFFF) | ((ops[1].imm & 0xFFFF) << 16)
            except Exception:
                pass
        elif x.mnemonic.startswith(("ldr", "mov")) and ops:
            try:
                regs.pop(ops[0].reg, None)
            except Exception:
                pass
        elif x.mnemonic in ("bl", "b", "b.w") and ops and ops[0].type == ARM_OP_IMM:
            t = ops[0].imm & 0xFFFFFFFF
            ok = internal(t) or t in extra
            print(f"  {name} {x.address:08x}: {x.mnemonic} -> {t:#010x} {'OK' if ok else 'FAIL'}")
            if not ok:
                bad.append(f"{name} {x.address:#x} {x.mnemonic} -> {t:#x}")
        elif x.mnemonic == "blx" and ops and ops[0].type == ARM_OP_REG:
            v = regs.get(ops[0].reg)
            if v is None:
                continue
            ok = internal(v) or v in extra
            print(f"  {name} {x.address:08x}: blx -> {v:#010x} {'OK' if ok else 'FAIL'}")
            if not ok:
                bad.append(f"{name} {x.address:#x} blx -> {v:#x}")
    return bad


def main() -> None:
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(BASE, "archive/experiments/site_probe/G95LDR.BIN")
    blob = open(path, "rb").read()
    if blob[:4] != b"G95P":
        raise SystemExit("not G95P")
    ver, hsz, fsz, ent, load, crc, api, flags = struct.unpack_from("<HHIIIIII", blob, 4)
    if load != PLUGIN_LOAD or fsz != len(blob) or fsz != PLUGIN_SIZE:
        raise SystemExit(f"bad header {load:#x}/{fsz:#x}")
    extra = {DCACHE_CLEAN}
    for i in range(TABLE_N):
        e = TABLE_OFF + i * TABLE_ENT
        site, expected, new_bl, tramp, counter, orig = struct.unpack_from("<IIIIII", blob, e)
        extra.add(orig)
        print(f"site{i}: {site:#x} expected={expected:#x} new_bl={new_bl:#x} tramp={tramp:#x} counter={counter:#x} orig={orig:#x}")
    bad: list[str] = []
    bad += audit(blob[INST_OFF:INST_OFF + INST_MAX], PLUGIN_LOAD + INST_OFF, "inst", extra)
    bad += audit(blob[SYNC_OFF:SYNC_OFF + SYNC_MAX], PLUGIN_LOAD + SYNC_OFF, "sync", extra)
    for i in range(TABLE_N):
        base = PLUGIN_LOAD + TRAMP_OFF + i * TRAMP_STRIDE
        bad += audit(blob[TRAMP_OFF + i * TRAMP_STRIDE:TRAMP_OFF + (i + 1) * TRAMP_STRIDE],
                     base, f"tramp{i}", extra)
    if bad:
        print("SITE PROBE AUDIT FAIL")
        for b in bad:
            print(" ", b)
        sys.exit(1)
    print("SITE PROBE AUDIT PASS")


if __name__ == "__main__":
    main()
