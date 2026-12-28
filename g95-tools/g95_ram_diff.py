#!/usr/bin/env python3
"""Diff two G95 RAM snapshot files (G95RAM<N>.BIN).

Snapshot format (g95_ram_snapshot_build.py):
  0x00 'G95R' 0x04 seq 0x08 count 0x0C header_size
  0x10 count x {u32 addr, u32 size}; data follows at header_size.
"""
from __future__ import annotations

import argparse
import struct
import sys


def load(path: str):
    raw = open(path, "rb").read()
    if len(raw) < 0x10 or raw[:4] != b"G95R":
        raise SystemExit(f"{path}: not a G95R snapshot")
    seq, count, hsize = struct.unpack_from("<III", raw, 4)
    if count > 8 or hsize < 0x10 + count * 8 or hsize > len(raw):
        raise SystemExit(f"{path}: bad header")
    regs = [struct.unpack_from("<II", raw, 0x10 + i * 8) for i in range(count)]
    total = sum(sz for _, sz in regs)
    if len(raw) != hsize + total:
        raise SystemExit(f"{path}: size {len(raw)} != {hsize + total}")
    data = raw[hsize:]
    return seq, regs, data


def addr_of(regs, off: int):
    for addr, size in regs:
        if off < size:
            return addr + off
        off -= size
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--max", type=int, default=40)
    ap.add_argument("--hist", action="store_true")
    args = ap.parse_args()
    sa, ra, da = load(args.a)
    sb, rb, db = load(args.b)
    if ra != rb:
        raise SystemExit("snapshot region tables differ")
    if len(da) != len(db):
        raise SystemExit("snapshot data sizes differ")

    if args.hist:
        from collections import Counter
        pages = Counter()
        for i, (x, y) in enumerate(zip(da, db)):
            if x != y:
                a = addr_of(ra, i)
                if a is not None:
                    pages[a & ~0xFFF] += 1
        print(f"{args.a} seq={sa}  {args.b} seq={sb}")
        print(f"changed bytes: {sum(pages.values())} in {len(pages)} pages")
        for page, count in pages.most_common(args.max):
            print(f"  {page:#010x}  {count} bytes")
        return 0

    ranges = []
    start = None
    for i, (x, y) in enumerate(zip(da, db)):
        if x != y:
            if start is None:
                start = i
        elif start is not None:
            ranges.append((start, i))
            start = None
    if start is not None:
        ranges.append((start, len(da)))

    changed = sum(e - s for s, e in ranges)
    print(f"{args.a} seq={sa}  {args.b} seq={sb}")
    print(f"changed bytes: {changed} in {len(ranges)} range(s)")
    for s, e in ranges[:args.max]:
        a = addr_of(ra, s)
        old = da[s:min(e, s + 16)].hex()
        new = db[s:min(e, s + 16)].hex()
        print(f"  {a:#010x} +{e - s:#x}  {old} -> {new}")
    if len(ranges) > args.max:
        print(f"  ... {len(ranges) - args.max} more range(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
