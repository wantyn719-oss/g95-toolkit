#!/usr/bin/env python3
"""Function-level normalised diff of two firmware regions (offline helper).

Used to compare the G95 and G9 codec register drivers (main program), e.g.

  g95_codec_driver_diff.py firmware/decoded/03_program.bin 0x04000000 0x04266400 0x04267800 \
                          %TEMP%/g9_fw/decoded/program.bin 0x060A0000 0x062CDD00 0x062CF300 \
                          --reg 0x7C342000 --reg 0x7C30A000

Functions are enumerated from BL/BLX/B.W targets inside the region and
disassembled to the first return.  Addresses are normalised (register
addresses -> R+off, other pointers -> PTR, branch targets -> relative) so that
only real code differences remain.  Functions are aligned by order of their
first normalised "shape".  Read-only.
"""
from __future__ import annotations

import argparse
import difflib
import struct
import sys

from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
from capstone.arm import ARM_OP_IMM, ARM_OP_MEM, ARM_REG_PC


def norm_val(v: int, regs, lo: int) -> str:
    for base in regs:
        if base <= v < base + 0x10000:
            return "R+0x%03X" % (v - base)
    if v >= lo:
        return "PTR"
    return "0x%X" % v


def branch_targets_whole(data: bytes, base: int):
    """Vectorised scan of Thumb-2 BL / B.W targets over the whole image."""
    import numpy as np
    n = len(data) // 2
    hw = np.frombuffer(data[:n * 2], dtype="<u2").astype(np.int64)
    h1 = hw[:-1]
    h2 = hw[1:]
    k = np.arange(len(h1))
    out = {}
    for tag, m2 in (("bl", 0xD000), ):
        m = ((h1 & 0xF800) == 0xF000) & ((h2 & 0xD000) == m2)
        idx = k[m]
        a1, a2 = h1[m], h2[m]
        S = (a1 >> 10) & 1
        imm10 = a1 & 0x3FF
        J1 = (a2 >> 13) & 1
        J2 = (a2 >> 11) & 1
        imm11 = a2 & 0x7FF
        I1 = 1 - (J1 ^ S)
        I2 = 1 - (J2 ^ S)
        imm = (S << 24) | (I1 << 23) | (I2 << 22) | (imm10 << 12) | (imm11 << 1)
        imm = np.where(S == 1, imm - (1 << 25), imm)
        tgt = base + idx * 2 + 4 + imm
        for t in tgt:
            out.setdefault(int(t), [0, 0])[0 if tag == "bl" else 1] += 1
    return out


def func_list(data: bytes, base: int, lo: int, hi: int, regs, targets):
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    md.detail = True
    md.skipdata = True
    starts = sorted(t for t in targets if lo <= t < hi and targets[t][0] > 0)
    out = {}
    for s in starts:
        lines = []
        pc = s
        n = 0
        while pc < hi and n < 400:
            ins = next(md.disasm(data[pc - base:pc - base + 4], pc, count=1), None)
            if ins is None or ins.mnemonic == ".byte":
                break
            txt = ins.op_str
            if ins.mnemonic.startswith("ldr") and "[pc" in txt:
                try:
                    imm = int(txt.split("#")[1].rstrip("]"), 0)
                    a = ((pc + 4) & ~3) + imm
                    if base <= a and a + 4 <= base + len(data):
                        (v,) = struct.unpack_from("<I", data, a - base)
                        txt = txt.split(", [pc")[0] + ", =" + norm_val(v, regs, base)
                except Exception:                     # noqa: BLE001
                    pass
            elif ins.mnemonic in ("bl", "blx", "b", "b.w", "b.n", "cbz", "cbnz") and \
                    ins.operands and ins.operands[0].type == ARM_OP_IMM:
                t = ins.operands[0].imm
                ops = txt.split(", ")
                ops[0] = "%+d" % (((t & ~1) - pc) if ins.mnemonic not in ("cbz", "cbnz")
                                  else (t - pc))
                txt = ", ".join(ops)
            else:
                for op in ins.operands:
                    if op.type == ARM_OP_MEM and op.mem.base != ARM_REG_PC and \
                            op.mem.disp >= 0x04000000:
                        txt = txt.replace("#0x%X" % op.mem.disp, "#" + norm_val(
                            op.mem.disp, regs, base))
            lines.append("%-8s %s" % (ins.mnemonic, txt))
            pc += ins.size
            n += 1
            if ins.mnemonic in ("pop", "bx") and "pc" in ins.op_str:
                break
        out[s] = lines
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("file_a")
    ap.add_argument("base_a", type=lambda x: int(x, 0))
    ap.add_argument("lo_a", type=lambda x: int(x, 0))
    ap.add_argument("hi_a", type=lambda x: int(x, 0))
    ap.add_argument("file_b")
    ap.add_argument("base_b", type=lambda x: int(x, 0))
    ap.add_argument("lo_b", type=lambda x: int(x, 0))
    ap.add_argument("hi_b", type=lambda x: int(x, 0))
    ap.add_argument("--reg", action="append", type=lambda x: int(x, 0), default=[])
    ap.add_argument("--maxlines", type=int, default=400)
    ap.add_argument("--list", action="store_true", help="only list function starts")
    args = ap.parse_args()
    da = open(args.file_a, "rb").read()
    db = open(args.file_b, "rb").read()
    regs = args.reg or [0x7C342000, 0x7C30A000]
    ta = branch_targets_whole(da, args.base_a)
    tb = branch_targets_whole(db, args.base_b)
    fa = func_list(da, args.base_a, args.lo_a, args.hi_a, regs, ta)
    fb = func_list(db, args.base_b, args.lo_b, args.hi_b, regs, tb)
    print("functions: A=%d B=%d" % (len(fa), len(fb)))
    if args.list:
        for name, f, tg in (("A", fa, ta), ("B", fb, tb)):
            for s, lines in f.items():
                regs = [x for x in lines if "R+0x" in x]
                print("  %s 0x%08X  callers=%d  instr=%d  reg-refs=%d" % (
                    name, s, tg[s][0], len(lines), len(regs)))
        return 0
    used_b = set()
    shown = 0
    for sa, la in fa.items():
        best, ratio = None, 0.0
        for sb, lb in fb.items():
            if sb in used_b:
                continue
            r = difflib.SequenceMatcher(None, la, lb, autojunk=False).ratio()
            if r > ratio:
                best, ratio = sb, r
        if best is None:
            print("A 0x%08X (%d lines): no counterpart" % (sa, len(la)))
            continue
        used_b.add(best)
        tag = "SAME" if ratio == 1.0 else ("NEAR" if ratio > 0.9 else "DIFF")
        print("A 0x%08X <-> B 0x%08X  lines %d/%d  ratio %.3f %s" % (
            sa, best, len(la), len(fb[best]), ratio, tag))
        if ratio < 1.0 and shown < args.maxlines:
            for line in difflib.unified_diff(la, fb[best], "A_0x%08X" % sa,
                                             "B_0x%08X" % best, lineterm="", n=2):
                print("    " + line)
                shown += 1
    for sb in fb:
        if sb not in used_b:
            print("B 0x%08X (%d lines): no counterpart in A" % (sb, len(fb[sb])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
