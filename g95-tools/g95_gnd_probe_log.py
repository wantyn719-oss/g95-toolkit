#!/usr/bin/env python3
"""G95 GND probe — parse and interpret A:\\GNDPROBE.BIN.

The probe plugin (archive/experiments/gnd_probe/G95LDR.BIN) records, at postboot2
0x04E7B414 (still-encode input path):

    [0x00] u32 magic 'GNP1' (0x47504E31)
    [0x04] u32 hit count
    [0x08] u32 [r6+0x1C]  <- input pointer handed to the codec
    [0x0C] u32 [r6+0x0C]  <- associated length
    [0x10] 64 bytes copied from the pointer (if it looked like RAM)

This tool prints the raw fields plus a heuristic verdict:
  * pointer plausibility (RAM range, alignment)
  * whether the 64-byte payload looks like pixels or like a struct
  * whether `length` matches known G95 frame geometries (tight packing)

Usage:  python g95-tools/g95_gnd_probe_log.py [path]
"""
from __future__ import annotations

import os
import struct
import sys

DEFAULT = "F:/GNDPROBE.BIN"
MAGIC = 0x47504E31

# known still/video geometries (w, h) -> bytes for 8-bit YUV420
GEOM = [
    ("4K/16:9 4608x2592", 4608, 2592),
    ("4K/4:3  4608x3456", 4608, 3456),
    ("C4K     4096x2160", 4096, 2160),
    ("OG 4:3  3328x2496", 3328, 2496),
    ("FHD     1920x1080", 1920, 1080),
]


def entropy_like(b: bytes) -> str:
    """Very rough 'does this look like a smooth image or a struct?' check."""
    nz = sum(1 for x in b if x)
    if nz == 0:
        return "all zero"
    # count of byte-value changes between neighbours (smooth image -> few)
    changes = sum(1 for i in range(1, len(b)) if b[i] != b[i - 1])
    if changes <= 8:
        return "very smooth (image-like)"
    if changes >= 40:
        return "high local variation (could be noise/texture)"
    return "moderate variation"


def main() -> int:
    path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT
    if not os.path.exists(path):
        print("not found: %s" % path)
        print("run the 4 camera steps from archive/experiments/gnd_probe/RESTORE.md first")
        return 2
    data = open(path, "rb").read()
    print("file   : %s (%d bytes)" % (path, len(data)))
    if len(data) < 0x50:
        print("too short for the probe record")
        return 1
    magic, count, ptr, length = struct.unpack_from("<IIII", data, 0)
    payload = data[0x10:0x50]
    print("magic  : 0x%08X %s" % (magic, "OK 'GNP1'" if magic == MAGIC else "UNEXPECTED"))
    print("hits   : %d" % count)
    print("ptr    : 0x%08X" % ptr)
    print("length : 0x%08X (%d)" % (length, length))
    print("payload: %s" % " ".join("%02X" % b for b in payload[:32]))
    print("         %s" % entropy_like(payload))

    # diagnostic markers written by the installer (valid while count == 0)
    m_patch = data[0x14]
    m_hook = data[0x15]
    if count == 0:
        print("markers: installer-ran=YES  patch-step=%s  hook-step=%s" %
              ("YES" if m_patch else "NO", "YES" if m_hook else "NO"))
        print("         -> plugin LOADED; probe point not hit (no still encode passed it)")
    else:
        print("markers: overwritten by the captured payload (stub ran)")

    print()
    in_ram = 0x04000000 <= ptr <= 0x0FFFFFFF
    print("pointer in RAM window 0x04000000-0x0FFFFFFF : %s" % ("YES" if in_ram else "NO"))
    print("pointer 4-byte aligned                      : %s" % ("YES" if ptr % 4 == 0 else "NO"))
    print("pointer 16-byte aligned                     : %s" % ("YES" if ptr % 16 == 0 else "NO"))

    print()
    print("length vs known geometries (tightly packed YUV420 = w*h*3/2):")
    matched = False
    for name, w, h in GEOM:
        for tag, size in (("Y", w * h), ("YUV420", w * h * 3 // 2),
                          ("YUV422", w * h * 2)):
            if length == size:
                print("   MATCH  %s %s = %d" % (name, tag, size))
                matched = True
        if length % w == 0:
            rows = length // w
            print("   %s: length / width(=%d) = %d rows" % (name, w, rows))
    if not matched:
        print("   (no exact match; see the division hints above)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
