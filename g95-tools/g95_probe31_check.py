#!/usr/bin/env python3
"""Read probe31 result slots (read-only). Camera must be in service mode.

probe31 = write-to-existing-file test: parse A:\\G95W.TXT -> open r3=1 [sp]=1
-> fs_write 32 bytes -> close -> open-for-read -> fs_read -> copy 32 bytes
to 0x847C0C00 -> close.

Slots (all written by the payload; 0xFFFFFFFF = not reached):
  0x847C0110 open-for-write rc        0x847C0114 fs_write rc
  0x847C0118 bytes written            0x847C011C open-for-read rc
  0x847C0120 fs_read rc               0x847C0124 bytes read
  0x847C0128 parse rc                 0x847C012C close(write) rc
  0x847C0130 close(read) rc           0x847C0140 MAGIC4 copy done
  0x847C0144 writable handle          0x847C0100 MAGIC1 loader ran
  0x847C0108 MAGIC3 payload ran       0x847C0E00 guard
  0x847C0C00 32 bytes read back (expect G95WRITE0123456789ABCDEFGHIJKLMN)
"""
from __future__ import annotations

import struct
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g95_native as N                                            # noqa: E402

EXPECT = b"G95WRITE0123456789ABCDEFGHIJKLMN"


def main() -> None:
    n = N.Native(enable=True)
    m = n.read_block(0x847C0100)
    h = {0x100: "MAGIC1 loader ran", 0x108: "MAGIC3 payload ran",
         0x110: "open-for-write rc", 0x114: "fs_write rc",
         0x118: "bytes written", 0x11C: "open-for-read rc",
         0x120: "fs_read rc", 0x124: "bytes read",
         0x128: "parse rc", 0x12C: "close(write) rc",
         0x130: "close(read) rc", 0x140: "MAGIC4 copy done",
         0x144: "writable handle"}
    for off in sorted(h):
        v = struct.unpack_from("<I", m, off - 0x100)[0]
        print(f"  0x{0x847C0000 + off - 0x100:08X}  {v:08X}  {h[off]}")

    c = n.read_block(0x847C0C00)
    data = c[:32]
    print(f"\n  read-back @0x847C0C00: {data!r}")
    print(f"  expected             : {EXPECT!r}")
    guard = struct.unpack_from("<I", c, 0x200)[0]
    print(f"  guard 0x847C0E00     : {guard:08X}")

    ok = (data == EXPECT
          and struct.unpack_from("<I", m, 0x110 - 0x100)[0] == 0
          and struct.unpack_from("<I", m, 0x114 - 0x100)[0] == 0)
    print("\n  verdict:", "PASS — FS write works" if ok else "see slots above")


if __name__ == "__main__":
    main()
