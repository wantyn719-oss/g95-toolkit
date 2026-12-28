#!/usr/bin/env python3
"""G95 GND probe v6b — parse A:\\GNDPROBE.BIN (128 B, magic 'GNP4').

Layout:
  0x00 magic 'GNP4' (0x34504E47)
  0x04 installer_runs
  0x08 key scans
  0x0C probe hits
  0x10 patch_state (1 = trampoline written)
  0x14 site word 0 (0x84E7B414)
  0x18 site word 1 (0x84E7B418)
  0x1C flags (bit0 key-scan hook, bit1 patch)
  0x20 [r6+0x1C] captured pointer
  0x24 [r6+0xC]  captured length
  0x28 key-scan site word read at install
  0x2C reserved
  0x30..0x6F 64 bytes copied from the pointer (when in RAM)

Usage:  python g95-tools/g95_gnd_probe4_log.py [path]
"""
from __future__ import annotations

import os
import struct
import sys

DEFAULT = "F:/GNDPROBE.BIN"
MAGIC = 0x34504E47
SITE = (0xE5940068, 0xE596201C)
TRAMP = 0xE51FF004


def main() -> int:
    path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT
    if not os.path.exists(path):
        print("not found: %s" % path)
        return 2
    data = open(path, "rb").read()
    print("file   : %s (%d bytes)" % (path, len(data)))
    if len(data) < 0x70:
        print("too short for a GNP4 record")
        return 1
    (magic, runs, scans, hits, pstate, s0, s1, flags,
     ptr, ln, hookw) = struct.unpack_from("<IIIIIIIIIII", data, 0)
    blob = data[0x30:0x70]
    print("magic      : 0x%08X %s" % (magic, "OK 'GNP4'" if magic == MAGIC else "UNEXPECTED"))
    print("mounts     : %d" % runs)
    print("key scans  : %d" % scans)
    print("probe hits : %d" % hits)
    print("patch      : state=%d flags=0x%X site=0x%08X 0x%08X"
          % (pstate, flags, s0, s1))
    print("pointer    : 0x%08X" % ptr)
    print("length     : 0x%08X (%d)" % (ln, ln))
    print("hook word  : 0x%08X" % hookw)
    print("payload    : %s" % " ".join("%02X" % b for b in blob[:32]))

    ok = True
    def chk(cond, msg):
        nonlocal ok
        print("  [%s] %s" % ("PASS" if cond else "FAIL", msg))
        ok = ok and cond

    print()
    chk(magic == MAGIC, "record magic")
    chk(pstate == 1, "trampoline applied")
    chk((s0, s1) in (SITE, (TRAMP, 0x847D0500)), "site words plausible")
    chk(hits > 0, "still-encode stub hit")
    if hits:
        in_ram = 0x04000000 <= ptr <= 0x0FFFFFFF
        print("  pointer in cacheable RAM : %s" % ("YES" if in_ram else "NO"))
        print("  pointer 4-byte aligned   : %s" % ("YES" if ptr % 4 == 0 else "NO"))
        if ln:
            for w in (4608, 4096, 3328, 1920):
                if ln % w == 0:
                    print("  len / %d = %d rows" % (w, ln // w))
    print("\nVERDICT: %s" % (
        "CAPTURED frame pointer" if hits and 0x04000000 <= ptr <= 0x0FFFFFFF
        else "stub hit but pointer outside RAM" if hits
        else "stub not hit (still path not reached)" if ok
        else "FAIL"))
    return 0 if ok and hits else 1


if __name__ == "__main__":
    sys.exit(main())
