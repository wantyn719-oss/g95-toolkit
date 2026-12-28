#!/usr/bin/env python3
"""Parse A:\\G95EVT.BIN from the UI-event diagnostic plugin.

File layout (72 bytes):
  0x00 'EVT1'  0x04 u32 count (0..16)  0x08 16 x u32 event type

The plugin writes this file from the RAM ring; the ring is filled by the
postboot1 0x847F0034 hook. The log is a *sequence*: press one key at a time
and note the order, then match it to the printed list.
"""
from __future__ import annotations

import argparse
import struct
import sys

MAGIC = 0x31545645
HANDLERS = {
    0x6D101: "0x48032A0",
    0x6D102: "0x4803B68",
    0x6D103: "0x48033DC",
    0x6D104: "no-op (bx lr)",
    0x6D105: "no-op (bx lr)",
    0x6D106: "0x480396A (NOT proven Playback)",
    0x6D107: "0x4803B5E (NOT proven Playback release)",
    0x6D108: "no valid handler",
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("file", nargs="?", default="G95EVT.BIN")
    args = ap.parse_args()
    raw = open(args.file, "rb").read()
    if len(raw) < 8:
        print(f"FAIL: {args.file} is {len(raw)} bytes, need at least 8")
        return 1
    magic, count = struct.unpack_from("<II", raw, 0)
    if magic != MAGIC:
        print(f"FAIL: magic {magic:#010x}, expected {MAGIC:#010x} ('EVT1')")
        return 1
    if count > 16:
        print(f"FAIL: count {count} > 16")
        return 1
    if len(raw) < 8 + count * 4:
        print(f"FAIL: {len(raw)} bytes, count {count} needs {8 + count * 4}")
        return 1
    evs = list(struct.unpack_from(f"<{count}I", raw, 8)) if count else []
    print(f"{args.file}: EVT1 count={count}")
    for i, ev in enumerate(evs):
        note = HANDLERS.get(ev, "unknown")
        print(f"  {i:2d}: {ev:#08x}  {note}")
    if count == 0:
        print("  (no events recorded yet; first load initializes the ring)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
