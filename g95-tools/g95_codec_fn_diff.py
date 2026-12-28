#!/usr/bin/env python3
"""Normalised line diff of one function in two firmware images (offline helper).

  g95_codec_fn_diff.py <file_a> <base_a> <start_a> <end_a> <file_b> <base_b> <start_b> <end_b>
                      [--reg_a 0x7C342000] [--reg_b 0x7C30A000] [--context 2]

Linear Thumb-2 sweep of [start, end) in both images; literal-pool words
(pointer-looking values) and TBB/TBH tables are skipped as data.  Addresses are
normalised (codec registers -> R+off, other pointers -> PTR, branch targets ->
relative displacement) so the diff only shows real code differences.

Used to compare the G95 and G9 codec parameter functions.
"""
from __future__ import annotations

import argparse
import difflib
import struct
import sys

from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
from capstone.arm import ARM_OP_IMM, ARM_OP_MEM, ARM_REG_PC


def looks_like_data(data, base, pc):
    if pc & 3:
        return False
    (w,) = struct.unpack_from("<I", data, pc - base)
    return (0x04000000 <= w < 0x08000000) or (0x7C000000 <= w < 0x80000000) or \
        (0x05000000 <= w < 0x0C000000 and (w & 0xFFFF) == 0) or w in (0, 0xFFFFFFFF)


def norm_reg(v, reg):
    if reg <= v < reg + 0x10000:
        return "R+0x%03X" % (v - reg)
    return None


def listing(data, base, start, end, reg):
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    md.detail = True
    out = []
    pc = start
    while pc < end:
        if looks_like_data(data, base, pc):
            pc += 4
            continue
        ins = next(md.disasm(data[pc - base:pc - base + 4], pc, count=1), None)
        if ins is None:
            out.append(".word ?")
            pc += 2
            continue
        txt = ins.op_str
        m = ins.mnemonic
        if m.startswith("ldr") and "[pc" in txt:
            try:
                imm = int(txt.split("#")[1].rstrip("]"), 0)
                a = ((pc + 4) & ~3) + imm
                (v,) = struct.unpack_from("<I", data, a - base)
                r = norm_reg(v, reg)
                txt = txt.split(", [pc")[0] + ", =" + (r or ("PTR" if 0x04000000 <= v < 0x80000000
                                                           else "0x%X" % v))
            except Exception:                     # noqa: BLE001
                pass
        elif ins.operands and ins.operands[0].type == ARM_OP_IMM and (
                m.startswith("b") or m in ("cbz", "cbnz") or m.startswith("bl")):
            t = ins.operands[0].imm
            ops = txt.split(", ")
            ops[0] = "%+d" % (t - pc)
            txt = ", ".join(ops)
        else:
            for op in ins.operands:
                if op.type == ARM_OP_MEM and op.mem.base not in (ARM_REG_PC,) and op.mem.disp >= 0x4000000:
                    r = norm_reg(op.mem.disp, reg)
                    if r:
                        txt = txt.replace("#0x%X" % op.mem.disp, "#" + r)
        out.append("%-8s %s" % (m, txt))
        if m in ("tbb", "tbh"):
            pc += 18 if m == "tbb" else 34
            continue
        pc += ins.size
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    for a in ("file_a", "base_a", "start_a", "end_a", "file_b", "base_b", "start_b", "end_b"):
        ap.add_argument(a, type=(None if a.startswith("file") else (lambda x: int(x, 0))))
    ap.add_argument("--reg_a", type=lambda x: int(x, 0), default=0x7C342000)
    ap.add_argument("--reg_b", type=lambda x: int(x, 0), default=0x7C30A000)
    ap.add_argument("--context", type=int, default=2)
    ap.add_argument("--full", action="store_true", help="print both listings instead of a diff")
    args = ap.parse_args()
    ia = vars(args)
    da = open(args.file_a, "rb").read()
    db = open(args.file_b, "rb").read()
    la = listing(da, args.base_a, args.start_a, args.end_a, args.reg_a)
    lb = listing(db, args.base_b, args.start_b, args.end_b, args.reg_b)
    if args.full:
        print("===== A =====")
        print("\n".join(la))
        print("===== B =====")
        print("\n".join(lb))
        return 0
    sm = difflib.SequenceMatcher(None, la, lb, autojunk=False)
    print("lines A=%d B=%d  similarity=%.3f" % (len(la), len(lb), sm.ratio()))
    for line in difflib.unified_diff(la, lb, "A", "B", lineterm="", n=args.context):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
