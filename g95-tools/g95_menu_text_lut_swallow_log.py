#!/usr/bin/env python3
"""Decode A:\\G95MENU.BIN for the 4f62289d swallow build.

Layout (1192 B):
  0x00..0x97  state (0x98)
  0x98..      ring: magic 'ACT5' (u32), count (u32), then 64 x
              {id, arg, ks_word0, ks_word3} (16 B each)

Older builds wrote 136/144 B (state only); this tool detects that and
falls back to the state dump.
"""
from __future__ import annotations

import struct
import sys

STATE_NAMES = {
    0x00: "MAGIC", 0x04: "OPEN", 0x08: "CLOSE", 0x0c: "SEL",
    0x10: "DPOS", 0x14: "DNEG", 0x18: "HOLD", 0x1c: "FLAGS",
    0x20: "W3", 0x24: "SCANS", 0x28: "LASTDIAL", 0x2c: "SITE",
    0x30: "INSTALL", 0x34: "HITS", 0x38: "SEEN", 0x3c: "PREV_AF",
    0x40: "PREV_PLAY", 0x44: "DRAWS", 0x48: "S_FRONT?", 0x4c: "FRONT",
    0x50: "FSITE", 0x54: "FINST", 0x58: "EGLW", 0x5c: "BUFB",
    0x60: "LUTSITE", 0x64: "LUTINST", 0x68: "STILLSITE",
    0x6c: "STILLINST", 0x70: "LASTPTR", 0x74: "LOOKFLAGS",
    0x78: "SERIAL", 0x7c: "DIRTY", 0x80: "STOCKED", 0x84: "UNIT",
    0x88: "DROP", 0x8c: "DINST", 0x90: "EVSITE", 0x94: "EVINST",
}

W0_KEYS = [(0x1, "LEFT"), (0x2, "RIGHT"), (0x4, "UP"), (0x8, "DOWN"),
           (0x10, "MENU"), (0x20, "SET"), (0x40, "DISP"), (0x400, "AF/AE")]
W3_KEYS = [(0x1, "LEFT"), (0x2, "RIGHT"), (0x4, "UP"), (0x8, "DOWN"),
           (0x20, "PLAYBACK")]


def names(v, table):
    out = [n for bit, n in table if v & bit]
    rest = v & ~sum(bit for bit, _ in table)
    if rest:
        out.append("+" + hex(rest))
    return ",".join(out) if out else "-"


def main(path):
    b = open(path, "rb").read()
    print(f"file: {path}  size={len(b)}")
    state_bytes = 0x98 if len(b) >= 0x98 + 16 else len(b)
    for off in range(0, min(state_bytes, len(b)) - 3, 4):
        v = struct.unpack_from("<I", b, off)[0]
        print(f"  {STATE_NAMES.get(off, '?'):10s} +0x{off:02x} = "
              f"0x{v:08x} ({v})")
    if len(b) < 0x98 + 16:
        print("old format: state only, no action ring")
        return
    magic, count = struct.unpack_from("<II", b, 0x98)
    print(f"ring: magic=0x{magic:08x} count={count}")
    if magic != 0x35544341:
        print("!! ring magic is not ACT5")
        return
    print("  idx  id     arg        ks_word0 (keys)                ks_word3")
    for i in range(min(count, 64)):
        o = 0x98 + 16 + i * 16
        if o + 16 > len(b):
            print("  truncated")
            break
        eid, arg, w0, w3 = struct.unpack_from("<IIII", b, o)
        print(f"  {i:3d}  0x{eid:02x}  0x{arg:08x}  "
              f"0x{w0:08x} {names(w0, W0_KEYS):26s} "
              f"0x{w3:08x} {names(w3, W3_KEYS)}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else r"F:/G95MENU.BIN")
