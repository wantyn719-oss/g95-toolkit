#!/usr/bin/env python3
"""Read-only probes for the G95 "4K 10-bit 4:2:2" re-check (offline, 2026-12-20).

Subcommands
  strings  <file> [<file> ...] [--utf16] [--max N]
      List printable-string contexts of the fixed pattern list in each file.
  mmio     <file> [--min 0x60000000] [--top 40] [--focus 0x7C34]
      Histogram of peripheral-looking constants in a firmware image:
      32-bit little-endian literals (4 alignment classes) + Thumb-2
      MOVW/MOVT pairs.  Grouped by 64 KiB block (value >> 16); with
      --focus, list every distinct value of that block with counts and
      the first offsets where it occurs.

No camera I/O; the firmware files are only read.
"""
from __future__ import annotations

import argparse
import os
import re
import struct
import sys

PATTERNS = [
    b"10bit", b"10Bit", b"10-bit", b"8bit", b"4:2:2", b"4:2:0", b"4:4:4",
    b"BitDepth", b"bit_depth", b"ColorDepth", b"ColorSampling",
    b"chroma_format", b"Bit Mode", b"BitMode", b"GAIA", b"Gaia",
    b"HDMI", b"High10", b"High 4:2:2", b"ProfileIDC", b"profile_idc",
]
PRINT = set(range(0x20, 0x7F))


def _ctx(data: bytes, off: int, plen: int, span: int = 70) -> str:
    lo = max(0, off - span)
    hi = min(len(data), off + plen + span)
    return "".join(chr(b) if b in PRINT else "." for b in data[lo:hi])


def cmd_strings(args: argparse.Namespace) -> int:
    for path in args.files:
        data = open(path, "rb").read()
        if args.utf16:
            pats = [(p.decode("ascii").encode("utf-16-le"), p.decode("ascii") + "[u16]")
                    for p in PATTERNS]
        else:
            pats = [(p, p.decode("ascii")) for p in PATTERNS]
        total = 0
        for pat, label in pats:
            hits = []
            start = 0
            while True:
                i = data.find(pat, start)
                if i < 0:
                    break
                hits.append(i)
                start = i + 1
            if hits:
                print("%s  %-16s x%d (showing %d)" % (
                    os.path.basename(path), label, len(hits), min(len(hits), args.max)))
                for i in hits[:args.max]:
                    print("    +0x%06X  %s" % (i, _ctx(data, i, len(pat))))
                total += len(hits)
        print("%s  TOTAL hits: %d" % (os.path.basename(path), total))
    return 0


def _movwt(data: bytes):
    """Return [(offset, value, kind)] for MOVW/MOVT register pairs.

    kind "movT" = Thumb-2 encoding, "movA" = ARM (A32) encoding.  The G95
    postboot2 movie stack is A32 code, program is Thumb-2, so both are scanned.
    """
    import numpy as np
    res = []
    # ---- Thumb-2 ----
    n = len(data) // 2
    hw = np.frombuffer(data[:n * 2], dtype="<u2").astype(np.int64)
    is_movt = (hw & 0xFBF0) == 0xF2C0
    idx = np.nonzero(is_movt)[0]
    idx = idx[idx + 1 < n]
    if len(idx):
        h1 = hw[idx]
        h2 = hw[idx + 1]
        ok = (h2 & 0x8000) == 0
        idx, h1, h2 = idx[ok], h1[ok], h2[ok]
        if len(idx):
            imm = (((h1 & 0xF) << 12) | (((h1 >> 10) & 1) << 11)
                   | (((h2 >> 12) & 0x7) << 8) | (h2 & 0xFF))
            rd = (h2 >> 8) & 0xF
            low = np.zeros(len(idx), dtype=np.int64)
            for back in (1, 2, 3):
                j = idx - back - 1
                v = j >= 0
                jj = np.where(v, j, 0)
                w1 = hw[jj]
                w2 = hw[jj + 1]
                m = (v & ((w1 & 0xFBF0) == 0xF240) & (((w2 >> 8) & 0xF) == rd)
                     & ((w2 & 0x8000) == 0))
                val = (((w1 & 0xF) << 12) | (((w1 >> 10) & 1) << 11)
                       | (((w2 >> 12) & 0x7) << 8) | (w2 & 0xFF))
                low = np.where(m & (low == 0), val, low)
            for o, hi16, lo16 in zip(idx, imm, low):
                res.append((int(o) * 2, (int(hi16) << 16) | int(lo16), "movT"))
    # ---- ARM A32 ----
    n = len(data) // 4
    w = np.frombuffer(data[:n * 4], dtype="<u4").astype(np.int64)
    op = w & 0x0FF00000
    is_movt = op == 0x03400000
    is_movw = op == 0x03000000
    imm = ((w >> 4) & 0xF000) | (w & 0xFFF)
    rd = (w >> 12) & 0xF
    idx = np.nonzero(is_movt)[0]
    for k in idx:
        base = int(imm[k]) << 16
        for back in range(1, 6):
            j = int(k) - back
            if j < 0:
                break
            if is_movw[j] and rd[j] == rd[k]:
                res.append((j * 4, base | int(imm[j]), "movA"))
                break
    return res


def cmd_mmio(args: argparse.Namespace) -> int:
    data = open(args.file, "rb").read()
    lo, hi = args.lo, args.hi
    hits = []            # (value, offset, kind)
    if "lit" in args.kinds:
        import numpy as np
        seg = data[:len(data) // 4 * 4]
        w = np.frombuffer(seg, dtype="<u4").astype(np.int64)
        sel = np.nonzero((w >= lo) & (w < hi))[0]
        for k in sel:
            hits.append((int(w[k]), int(k) * 4, "lit"))
    for o, v, k in _movwt(data):
        if lo <= v < hi:
            hits.append((v, o, k))
    print("file=%s size=%d  constants in [0x%08X,0x%08X): %d"
          % (os.path.basename(args.file), len(data), lo, hi, len(hits)))
    blocks = {}
    first = {}
    for v, o, k in hits:
        b = v >> 16
        blocks.setdefault(b, {}).setdefault(v, [0, o, k])[0] += 1
    rows = sorted(blocks.items(), key=lambda kv: -sum(x[0] for x in kv[1].values()))
    shown = 0
    for blk, vals in rows:
        tot = sum(x[0] for x in vals.values())
        if tot < args.minhits:
            continue
        print("  block 0x%04XXXXX  hits=%d distinct=%d" % (blk, tot, len(vals)))
        for v, (c, o, k) in sorted(vals.items())[:args.per]:
            print("      0x%08X x%-3d first@+0x%06X (%s)" % (v, c, o, k))
        shown += 1
        if shown >= args.top:
            break
    print("  blocks shown: %d of %d with >= %d hits" % (
        shown, sum(1 for b in rows if sum(x[0] for x in b[1].values()) >= args.minhits),
        args.minhits))
    return 0


def cmd_tags(args: argparse.Namespace) -> int:
    """List <item id="..."> tags in a file (optionally filtered by regex)."""
    data = open(args.file, "rb").read()
    tags = [t.decode("ascii") for t in re.findall(rb'<item id="([^"]+)"', data)]
    if args.match:
        rx = re.compile(args.match)
        tags = [t for t in tags if rx.search(t)]
    print("%s: %d tags" % (os.path.basename(args.file), len(tags)))
    for t in tags:
        print("   ", t)
    return 0


def cmd_xrefs(args: argparse.Namespace) -> int:
    """Find pc-relative literal loads (ldr rX,[pc,#imm]) that read each address."""
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
    data = open(args.file, "rb").read()
    base = args.base
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    md.detail = True
    from capstone.arm import ARM_OP_MEM, ARM_REG_PC
    want = set(args.addrs)
    found = {}
    lo = max(0, min(want) - base - 0x1000) & ~1
    hi = min(len(data), max(want) - base + 0x1000)
    for off in range(lo, hi, 2):
        for ins in md.disasm(data[off:off + 4], base + off, count=1):
            if not ins.mnemonic.startswith("ldr") or not ins.mnemonic.endswith("w") and len(
                    ins.mnemonic) != 3:
                continue
            for op in ins.operands:
                if op.type == ARM_OP_MEM and op.mem.base == ARM_REG_PC and op.mem.index == 0:
                    tgt = ((ins.address + 4) & ~3) + op.mem.disp
                    if tgt in want:
                        found.setdefault(tgt, []).append(ins.address)
    for a in sorted(want):
        print("0x%08X: %s" % (a, " ".join("0x%08X" % x for x in found.get(a, [])) or "-"))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    x = sub.add_parser("xrefs")
    x.add_argument("file")
    x.add_argument("--base", type=lambda x: int(x, 0), required=True)
    x.add_argument("addrs", nargs="+", type=lambda x: int(x, 0))
    x.set_defaults(fn=cmd_xrefs)
    s = sub.add_parser("strings")
    s.add_argument("files", nargs="+")
    s.add_argument("--max", type=int, default=12)
    s.add_argument("--utf16", action="store_true")
    s.set_defaults(fn=cmd_strings)
    m = sub.add_parser("mmio")
    m.add_argument("file")
    m.add_argument("--lo", type=lambda x: int(x, 0), default=0x7C000000)
    m.add_argument("--hi", type=lambda x: int(x, 0), default=0x7D000000)
    m.add_argument("--top", type=int, default=60)
    m.add_argument("--minhits", type=int, default=2)
    m.add_argument("--per", type=int, default=16)
    m.add_argument("--kinds", default="lit,movA,movT")
    m.set_defaults(fn=cmd_mmio)
    t = sub.add_parser("tags")
    t.add_argument("file")
    t.add_argument("--match", default="")
    t.set_defaults(fn=cmd_tags)
    args = ap.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
