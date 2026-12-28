#!/usr/bin/env python3
"""Disassemble the function containing an address (offline helper).

usage: g95_func_disasm.py <file> <base> --at <addr> [--back 0x800] [--after 0x80]
                         [--arm] [--skip a-b]... [--start addr]

The function start is taken from BL/BLX/B.W targets found in the window
[at-back, at] (nearest target at or before --at).  Pool words (--skip ranges)
are printed as data and the sweep resumes after them.  The listing stops at
the first return instruction located after --at.

Read-only helper for the G95 vs G9 codec-register comparison.
"""
from __future__ import annotations

import argparse
import struct
import sys

from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM, CS_MODE_THUMB
from capstone.arm import ARM_OP_IMM


def branch_targets(md, data, base, lo, hi):
    out = {}
    for ins in md.disasm(data[lo - base:hi - base], lo):
        if ins.mnemonic in ("bl", "blx", "b.w", "b") and ins.operands:
            op = ins.operands[0]
            if op.type == ARM_OP_IMM:
                t = op.imm & ~1
                out[t] = out.get(t, 0) + 1
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("base", type=lambda x: int(x, 0))
    ap.add_argument("--at", type=lambda x: int(x, 0), required=True)
    ap.add_argument("--arm", action="store_true")
    ap.add_argument("--back", type=lambda x: int(x, 0), default=0x800)
    ap.add_argument("--after", type=lambda x: int(x, 0), default=0x100)
    ap.add_argument("--skip", action="append", default=[])
    ap.add_argument("--start", type=lambda x: int(x, 0), default=0)
    ap.add_argument("--to", type=lambda x: int(x, 0), default=0,
                    help="linear sweep up to this address (no stop at returns)")
    args = ap.parse_args()
    data = open(args.file, "rb").read()
    base = args.base
    mode = CS_MODE_ARM if args.arm else CS_MODE_THUMB
    md = Cs(CS_ARCH_ARM, mode)
    md.detail = True
    md.skipdata = True
    skips = []
    for s in args.skip:
        a, b = s.split("-")
        skips.append((int(a, 0), int(b, 0)))
    at = args.at
    lo = max(base, at - args.back)
    tg = branch_targets(md, data, base, lo, at + 0x20)
    cands = sorted(t for t in tg if lo <= t <= at)
    start = args.start or (cands[-1] if cands else 0)
    if not start:
        print("no branch target in [0x%08X, 0x%08X]" % (lo, at))
        return 2
    print("; %s  start 0x%08X (x%d)  at 0x%08X  near starts: %s" % (
        args.file, start, tg.get(start, 0), at,
        " ".join("0x%08X*%d" % (c, tg[c]) for c in cands[-5:])))
    pc = start
    end = min(at + args.after, base + len(data))
    if args.to:
        end = args.to
        at = args.to - 2          # never passes --at, so no early stop
        if not args.start:
            print("--to requires the sweep to start at a known instruction; using --start or branch target")
    n = 0
    passed = False
    while pc < end and n < 3000:
        skipped = False
        for a, b in skips:
            if a <= pc <= b:
                if pc == a:
                    k = a
                    while k <= b:
                        (v,) = struct.unpack_from("<I", data, k - base)
                        print("  %08X  .word    0x%08X" % (k, v))
                        k += 4
                pc = b + 1
                skipped = True
                break
        if skipped:
            continue
        ins = next(md.disasm(data[pc - base:pc - base + 4], pc, count=1), None)
        if ins is None:
            break
        note = ""
        txt = ins.op_str
        if ins.mnemonic.startswith("ldr") and "[pc" in txt:
            try:
                imm = int(txt.split("#")[1].rstrip("]"), 0)
                addr = ((pc + 4) & ~3) + imm
                if base <= addr and addr + 4 <= base + len(data):
                    (v,) = struct.unpack_from("<I", data, addr - base)
                    note = "   ; [=0x%08X] = 0x%08X" % (addr, v)
            except Exception:                     # noqa: BLE001
                pass
        mark = " <==" if pc == at else ""
        print("  %08X  %-8s %s%s%s" % (pc, ins.mnemonic, txt, note, mark))
        pc += ins.size
        n += 1
        if pc > at:
            passed = True
            if ins.mnemonic in ("pop", "bx") and "pc" in txt:
                break
    return 0


if __name__ == "__main__":
    sys.exit(main())
