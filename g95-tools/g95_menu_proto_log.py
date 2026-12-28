#!/usr/bin/env python3
"""Parse the B4a menu state log (`A:\\G95MENU.BIN`, 128 B)."""
from __future__ import annotations

import argparse
import struct
import sys

MAGIC = 0x554E454D
SIZE = 0x80
FIELDS = [
    (0x00, "magic"),
    (0x04, "open_count"),
    (0x08, "close_count"),
    (0x0C, "sel"),
    (0x10, "dial_pos"),
    (0x14, "dial_neg"),
    (0x18, "hold_count"),
    (0x1C, "flags"),
    (0x20, "last_word3"),
    (0x24, "scans"),
    (0x28, "last_dial"),
    (0x2C, "key_site_word"),
    (0x30, "install_status"),
    (0x34, "stub_hits"),
    (0x38, "seen_magic"),
]


def parse(blob: bytes) -> dict:
    if len(blob) != SIZE:
        raise ValueError(f"expected {SIZE} B, got {len(blob)}")
    vals = {name: struct.unpack_from("<I", blob, off)[0]
            for off, name in FIELDS}
    if vals["magic"] != MAGIC:
        raise ValueError(f"bad magic {vals['magic']:#010x}, want MENU")
    return vals


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True)
    args = ap.parse_args()
    vals = parse(open(args.file, "rb").read())
    for _, name in FIELDS:
        v = vals[name]
        print(f"{name:14s} = {v:#010x} ({v})")
    print(f"menu_open      = {'yes' if vals['flags'] & 1 else 'no'}")
    print(f"fired          = {'yes' if vals['flags'] & 2 else 'no'}")
    print(f"installed      = {'yes' if vals['install_status'] else 'no'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
