#!/usr/bin/env python3
"""Build a synthetic vivid 3D LUT for the G95 selector.

The NOVALUTS "Fuji Velvia 50" record measured muted on the G95 (the A/B showed
lower saturation on static regions). This tool builds a direct saturation /
contrast table instead, still in the selector's standard G95LUT.BIN format, so
the camera-side plugin does not change.

Logical table: axes (Y, Cb, Cr), stored tuple (Y, Cb, Cr), values 0..63, neutral
Cb/Cr = 32. Output: Cb/Cr expanded around neutral by --sat, Y by --contrast.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import sys
import zlib

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_lut_select as S                                         # noqa: E402
import g95_lut_compose as C                                        # noqa: E402

OUT_DIR = os.path.join(BASE, "archive/experiments/lut_vivid")
OUT = os.path.join(OUT_DIR, "G95LUT.BIN")
REPORT = os.path.join(OUT_DIR, "lut_vivid_report.json")
NEUTRAL = 32


def clip6(v: float) -> int:
    return max(0, min(63, int(round(v))))


def build_logical(sat: float = 1.35, contrast: float = 1.05) -> bytes:
    logical = bytearray(2187)
    for iy in range(9):
        for icb in range(9):
            for icr in range(9):
                y = min(iy * 8, 63)
                cb = min(icb * 8, 63)
                cr = min(icr * 8, 63)
                yo = clip6(NEUTRAL + (y - NEUTRAL) * contrast)
                cbo = clip6(NEUTRAL + (cb - NEUTRAL) * sat)
                cro = clip6(NEUTRAL + (cr - NEUTRAL) * sat)
                e = ((iy * 9 + icb) * 9 + icr) * 3
                logical[e] = yo
                logical[e + 1] = cbo
                logical[e + 2] = cro
    return bytes(logical)


def build(sat: float = 1.35, contrast: float = 1.05,
          name: str = "Velvia Vivid", index: int = 0x0100,
          strength: int = 100):
    strength = max(0, min(100, strength))
    logical = build_logical(sat, contrast)
    if strength < 100:
        logical = C.strength(logical, strength)
    table = S.pack_logical(logical)
    crc = zlib.crc32(table) & 0xFFFFFFFF
    nb = name.encode("ascii", "replace")[:16]
    hdr = struct.pack("<4sHHHH I 16s".replace(" ", ""), b"LUT0", 1, 0, index,
                      len(nb), crc, nb.ljust(16, b"\0"))
    assert len(hdr) == 0x20
    out = hdr + table
    assert len(out) == 0xB84
    os.makedirs(OUT_DIR, exist_ok=True)
    open(OUT, "wb").write(out)
    report = {
        "file": OUT, "size": len(out),
        "sha256": hashlib.sha256(out).hexdigest(),
        "name": name, "index": f"{index:#06x}",
        "sat": sat, "contrast": contrast, "strength": strength,
        "table_crc32": f"{crc:#010x}",
        "table_sha256": hashlib.sha256(table).hexdigest(),
    }
    open(REPORT, "w", encoding="utf-8").write(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    return out, logical, report


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sat", type=float, default=1.35)
    ap.add_argument("--contrast", type=float, default=1.05)
    ap.add_argument("--name", default="Velvia Vivid")
    ap.add_argument("--index", type=lambda s: int(s, 0), default=0x0100)
    ap.add_argument("--strength", type=int, default=100,
                    help="0..100, blend toward identity")
    a = ap.parse_args()
    build(a.sat, a.contrast, a.name, a.index, a.strength)


if __name__ == "__main__":
    main()
