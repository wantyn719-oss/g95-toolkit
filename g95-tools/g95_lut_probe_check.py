#!/usr/bin/env python3
"""Read G95 LUT-probe results (read-only, camera in service mode).

Slots written by the plugin installer:
  0x847C0D80  magic 0x54314C55 ("UL1T")
  0x847C0D84  status: 0xA5 installed, 0xA6 already installed, 0xEE mismatch
  0x847C0D88  image-job counter (incremented by the edit stub)
  0x847C0D8C  unit byte seen at section+0 (0 = live view/movie, 1 = stills)

Also reads:
  0x840A7B2E  hook instruction (expect 19 f3 e7 f1 = bl trampoline)
  0x87555E9C  LUT section alias (flags/mode/signature/nodes)
"""
from __future__ import annotations

import struct
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g95_native as N                                            # noqa: E402

MAGIC = 0x54314C55
HOOK = 0x840A7B2E
HOOK_NEW = bytes.fromhex("19f3e7f1")
SECTION_ALIAS = 0x07555E9C + 0x80000000
SLOTS = 0x847C0D80


def main() -> None:
    n = N.Native(enable=True)
    m = n.read_block(SLOTS)
    magic, status, count, unit = struct.unpack_from("<IIII", m, 0)
    print(f"magic  0x847C0D80 = {magic:#010x} "
          f"({'OK' if magic == MAGIC else 'missing'})")
    st = {0xA5: "installed", 0xA6: "already installed", 0xEE: "hook mismatch"}.get(
        status, f"unknown {status:#x}")
    print(f"status 0x847C0D84 = {status:#04x} ({st})")
    print(f"counter 0x847C0D88 = {count}  (image jobs that ran the stub)")
    print(f"unit   0x847C0D8C = {unit}  (0=live view/movie, 1=stills)")

    h = bytes(n.read_block(HOOK & ~0x3FF))[(HOOK & 0x3FF):(HOOK & 0x3FF) + 4]
    print(f"hook   {HOOK:#010x} = {h.hex()} "
          f"({'patched' if h == HOOK_NEW else 'stock/other'})")

    sec = n.read_block(SECTION_ALIAS)
    flags = sec[4]
    u16 = struct.unpack_from("<H", sec, 6)[0]
    mode = struct.unpack_from("<I", sec, 8)[0]
    sig = sec[0xB70:0xB78].hex()
    nodes = sec[0xC:0x18].hex()
    print(f"section {SECTION_ALIAS:#010x}: flags={flags} u16={u16} mode={mode} "
          f"sig={sig}")
    print(f"nodes[0..2] = {nodes}")
    ok = (magic == MAGIC and status in (0xA5, 0xA6) and count > 0)
    print("\nverdict:", "PASS — hook installed and ran" if ok else
          "CHECK — see slots above")


if __name__ == "__main__":
    main()
