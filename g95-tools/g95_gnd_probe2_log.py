#!/usr/bin/env python3
"""G95 GND probe v6a — parse A:\\GNDPROBE.BIN / A:\\GNDPROBE2.BIN (64 B).

Record layout (little endian):
  0x00 u32 magic 'GNP2' (0x47504E32)
  0x04 u32 installer state (1 = installer finished)
  0x08 u32 hook word read at install time (expect 0xFC51F7FF)
  0x0C u32 flags (bit0 = hook installed)
  0x10 u32 hook call count
  0x14 u32 read_state (1 = file1 written, 2 = postboot2 read done)
  0x18 u32 postboot2 0x84E7B414
  0x1C u32 postboot2 0x84E7B418
  0x20 u32 hook site re-read at UI time

Usage:  python g95-tools/g95_gnd_probe2_log.py [path]
"""
from __future__ import annotations

import os
import struct
import sys

DEFAULT = "F:/GNDPROBE2.BIN"
MAGIC = 0x47504E32
HOOK_ORIG = 0xFC51F7FF
PB_EXPECT = (0xE5940068, 0xE596201C)


def main() -> int:
    path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT
    if not os.path.exists(path):
        print("not found: %s" % path)
        return 2
    data = open(path, "rb").read()
    print("file   : %s (%d bytes)" % (path, len(data)))
    if len(data) < 0x24:
        print("too short for a GNP2 record")
        return 1
    (magic, state, hook_orig, flags, calls, rs,
     pb0, pb1, hook_now) = struct.unpack_from("<IIIIIIIII", data, 0)
    print("magic      : 0x%08X %s" % (magic, "OK 'GNP2'" if magic == MAGIC else "UNEXPECTED"))
    print("installer  : state=%d flags=0x%X hook_orig=0x%08X"
          % (state, flags, hook_orig))
    print("hook calls : %d" % calls)
    print("read_state : %d %s" % (rs, "(file1 only)" if rs == 1 else
                                  "(read done)" if rs == 2 else ""))
    print("postboot2  : 0x%08X 0x%08X" % (pb0, pb1))
    print("hook site  : 0x%08X (now)" % hook_now)

    ok = True
    def chk(cond, msg):
        nonlocal ok
        print("  [%s] %s" % ("PASS" if cond else "FAIL", msg))
        ok = ok and cond

    print()
    chk(magic == MAGIC, "record magic")
    chk(state == 1, "installer finished")
    chk(hook_orig == HOOK_ORIG, "hook original word matches firmware")
    chk(flags & 1 == 1, "hook installed")
    if rs == 2:
        chk((pb0, pb1) == PB_EXPECT, "postboot2 probe-site words match")
        chk(hook_now not in (0, HOOK_ORIG), "hook site was rewritten")
    print("\nVERDICT: %s" % ("read-only probe SUCCESS" if ok and rs == 2
                             else "install/hook OK but postboot2 read missing"
                             if ok else "FAIL"))
    return 0 if ok and rs == 2 else 1


if __name__ == "__main__":
    sys.exit(main())
