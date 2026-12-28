#!/usr/bin/env python3
"""Extract a file from G95 rootfs1 (squashfs/LZO) offline.

PySquashfsImage needs the `lzo` C module; this tool supplies a pure-Python
LZO1X decoder instead and ignores the last-block expected size (the library
passes block_size even for a short final block).

Examples:
  python g95-tools/g95_rootfs1_extract.py
  python g95-tools/g95_rootfs1_extract.py --path /etc/hostname --out archive/analysis_tmp/hostname
"""
from __future__ import annotations

import argparse
import hashlib
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import lzo1x_py                                                   # noqa: E402
import PySquashfsImage                                            # noqa: E402
from PySquashfsImage import compressor, const                     # noqa: E402

DEFAULT_IMG = os.path.join(BASE, "firmware/decoded/32_rootfs1.bin")
DEFAULT_PATH = "/etc/menuxml/MC381_allmenu.xml"
DEFAULT_OUT = os.path.join(BASE, "archive/analysis_tmp/MC381_allmenu.xml")


class PyLZO(compressor.Compressor):
    name = "lzo"

    def uncompress(self, src, size, outsize):
        # The last squashfs block is shorter than block_size; do not enforce it.
        return lzo1x_py.decompress(src, None)


def find_entry(root, path: str):
    cur = root
    for part in [p for p in path.split("/") if p]:
        cur = cur.find(part)
    return cur


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--img", default=DEFAULT_IMG)
    ap.add_argument("--path", default=DEFAULT_PATH)
    ap.add_argument("--out", default=DEFAULT_OUT)
    args = ap.parse_args()

    compressor.compressors[const.Compression.LZO] = PyLZO
    with open(args.img, "rb") as f:
        img = PySquashfsImage.SquashFsImage(f)
        ent = find_entry(img.root, args.path)
        data = ent.read_bytes()
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    open(args.out, "wb").write(data)
    print(f"{args.path}: {len(data)} bytes sha256={hashlib.sha256(data).hexdigest()}")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
