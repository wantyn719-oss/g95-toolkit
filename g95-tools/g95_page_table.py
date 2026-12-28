#!/usr/bin/env python3
"""Resolve a virtual address to its physical address using the live page table.

WHY
  Everything hinged on a wrong assumption: "physical = virtual + 0x7FE80000".
  Live reads disproved it:

      service window 0x83E80000  -> program offset 0   (74 f0 9f e5)
      virtual       0x04000000   -> a0 42 f1 dc        (NOT program)

  probe7's stub was written at virtual 0x04940000, which turned out to be a
  data table (11 14 17 1a ...), so the stub never ran even though the hook at
  0x040F9060 did fire (shutter went black). The address model has to come from
  the page table itself, not from an offset guess.

WHAT WE ALREADY KNOW (from 02_loader3.bin, verified)
  0x4F8  mov  r1, #0
  0x4FC  mcr  p15,0,r1,c8,c7,0   ; TLBIALL
  0x500  mov  r1, r0
  0x504  mcr  p15,0,r1,c2,c0,0   ; TTBR0 = r0
  0x508  mvn  r1, #0
  0x50C  mcr  p15,0,r1,c3,c0,0   ; DACR = all domains
  0x510  bx   lr
  Callers pass r0 = 0x83E70000, so the live page table base is 0x83E70000 and
  a 1 KiB read there shows descriptors 0x00015C06, 0x00115C06, ...

  The table build loop at 0x514 writes, for each 1 MiB section:
      table[VA >> 20] = VA + attr
  i.e. an identity map with the attribute bits OR-ed in. But `attr` for the
  0x00000000 round is 0x15C06 and for 0x10000000 it is 0x11C02 - both have bit
  0x40000/0x10000 etc. set, and 0x15C06's low 20 bits are NOT a valid section
  base, so the physical base must be masked out of the descriptor.

USAGE (camera must be in service mode: dial single-shot, hold DISP + AF/AE
LOCK, power on, USB -> PC)
  python g95_page_table.py
  python g95_page_table.py --va 0x04000000 --va 0x04940000 --va 0x040F9060
"""
from __future__ import annotations

import argparse
import struct
import sys

sys.path.insert(0, __file__.rsplit("/", 1)[0])
import g95_native as native                                       # noqa: E402

TTBR0 = 0x83E70000
SECTION_SIZE = 0x100000


def decode(desc: int) -> dict:
    """Decode an ARMv7 short-descriptor 1 MiB section entry."""
    out = {"raw": f"{desc:#010x}"}
    if (desc & 0x3) != 0x2:
        out["type"] = "not a section (low bits %d)" % (desc & 0x3)
        return out
    out["type"] = "section"
    out["pa_base"] = desc & 0xFFF00000
    out["ap"] = (desc >> 10) & 7
    out["tex"] = (desc >> 12) & 7
    out["c"] = bool(desc & 0x4)
    out["b"] = bool(desc & 0x8)
    out["xn"] = bool(desc & 0x10)
    out["s"] = bool(desc & 0x8000)
    out["ng"] = bool(desc & 0x10000)
    out["ns"] = bool(desc & 0x40000)
    cached = out["c"] and out["tex"] in (1, 5)
    out["summary"] = ("Cached" if cached else "Uncached/Device") + \
                     (" XN" if out["xn"] else " XN-clear") + f" AP={out['ap']}"
    return out


def resolve(n, va: int) -> dict:
    idx = va >> 20
    entry_addr = TTBR0 + idx * 4
    blk = n.read_block(entry_addr & ~0x3FF)
    desc = struct.unpack_from("<I", blk, entry_addr & 0x3FF)[0]
    d = decode(desc)
    d["va"] = f"{va:#010x}"
    d["table_index"] = idx
    d["entry_addr"] = f"{entry_addr:#010x}"
    if d.get("type") == "section":
        d["pa"] = f"{(d['pa_base'] | (va & 0xFFFFF)):#010x}"
    return d


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--va", action="append", default=[],
                    help="virtual address to resolve (repeatable)")
    ap.add_argument("--dump", type=int, default=0,
                    help="dump the first N table entries")
    args = ap.parse_args()

    n = native.Native(enable=True)

    if args.dump:
        blk = n.read_block(TTBR0)
        print(f"page table @ {TTBR0:#x}, first {min(args.dump, 256)} entries:")
        for i in range(min(args.dump, 256)):
            desc = struct.unpack_from("<I", blk, i * 4)[0]
            d = decode(desc)
            pa = d.get("pa_base")
            print(f"  [{i:3}] VA {i * SECTION_SIZE:#010x} -> {desc:#010x}"
                  + (f"  PA {pa:#010x}  {d['summary']}" if pa is not None else
                     f"  {d['type']}"))
        print()

    vas = [int(x, 0) for x in args.va] or [
        0x04000000,   # program link base
        0x040F9060,   # probe7 hook site
        0x04940000,   # where the stub was placed
        0x04940100,   # where the magic was meant to land
        0x83E80000,   # service window that shows program
        0x847C0000,   # where the stub bytes really are
    ]
    print("virtual -> physical via the live page table:")
    for va in vas:
        d = resolve(n, va)
        pa = d.get("pa", "?")
        print(f"  {d['va']} -> {pa}   [{d['raw']}]  {d.get('summary', d.get('type'))}")
        print(f"      entry {d['entry_addr']} (index {d['table_index']})")


if __name__ == "__main__":
    main()
