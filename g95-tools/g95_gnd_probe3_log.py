#!/usr/bin/env python3
"""G95 GND probe v6c — parse A:\\GNDPROBE.BIN (64 B, magic 'GNP3').

Layout:
  0x00 u32 magic 'GNP3' (0x33504E47)
  0x04 u32 installer_runs (1 = first mount, 2 = flush after key scans)
  0x08 u32 scans (key-scan stub calls)
  0x0C u32 ready (1 = postboot2 words captured)
  0x10 u32 postboot2 0x84E7B414
  0x14 u32 postboot2 0x84E7B418
  0x18 u32 key-scan site word read at install (expect 0xFE84F177)
  0x1C u32 flags (bit0 = key-scan hook installed)

Usage:  python g95-tools/g95_gnd_probe3_log.py [path]
"""
from __future__ import annotations

import os
import struct
import sys

DEFAULT = "F:/GNDPROBE.BIN"
MAGIC = 0x33504E47
KEYSCAN_ORIG = 0xFE84F177
PB_EXPECT = (0xE5940068, 0xE596201C)


def main() -> int:
    path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT
    if not os.path.exists(path):
        print("not found: %s" % path)
        return 2
    data = open(path, "rb").read()
    print("file   : %s (%d bytes)" % (path, len(data)))
    if len(data) < 0x20:
        print("too short for a GNP3 record")
        return 1
    magic, runs, scans, ready, pb0, pb1, hook_orig, flags = \
        struct.unpack_from("<IIIIIIII", data, 0)
    print("magic      : 0x%08X %s" % (magic, "OK 'GNP3'" if magic == MAGIC else "UNEXPECTED"))
    print("mounts     : %d (1 = first load marker, 2 = flush pass)" % runs)
    print("key scans  : %d" % scans)
    print("read ready : %d" % ready)
    print("postboot2  : 0x%08X 0x%08X" % (pb0, pb1))
    print("hook orig  : 0x%08X" % hook_orig)
    print("flags      : 0x%X" % flags)

    ok = True
    def chk(cond, msg):
        nonlocal ok
        print("  [%s] %s" % ("PASS" if cond else "FAIL", msg))
        ok = ok and cond

    print()
    chk(magic == MAGIC, "record magic")
    chk(runs >= 1, "installer ran")
    chk(hook_orig == KEYSCAN_ORIG, "key-scan site word matches firmware")
    chk(flags & 1 == 1, "key-scan hook installed")
    chk(scans > 0, "key-scan stub actually ran")
    if ready:
        chk((pb0, pb1) == PB_EXPECT, "postboot2 probe-site words match")
    print("\nVERDICT: %s" % (
        "REACHED postboot2 (words OK)" if ok and ready and (pb0, pb1) == PB_EXPECT
        else "hook works, postboot2 read missing" if ok
        else "FAIL"))
    return 0 if ok and ready and (pb0, pb1) == PB_EXPECT else 1


if __name__ == "__main__":
    sys.exit(main())
