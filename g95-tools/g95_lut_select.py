#!/usr/bin/env python3
"""Select a NOVA film LUT and build A:/G95LUT.BIN for the G95 selector plugin.

v1 split: the PC reads NOVALUTS.BIN and packs the chosen film with NOVA's
lut3d_pack; the G95 plugin only reads the small selected-table file (2948 B),
verifies its CRC, applies it and writes a log. This keeps the camera-side
plugin free of the 721 KB pack parser and keeps the tests to one boot.

G95LUT.BIN:
  0x00 'LUT0'
  0x04 u16 version = 1
  0x06 u16 flags   (bit0 = off)
  0x08 u16 film index (0xFFFF = off)
  0x0A u16 name length
  0x0C u32 CRC32 of the 2916-byte packed table
  0x10 char name[16]
  0x20 2916-byte packed table (729 x {u16 a, u16 bc})
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import zlib

import g95_lut_compose as C

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOVALUTS = os.path.join(BASE, "third_party/repos/nova_dl/extracted/NOVALUTS.BIN")
OUT_DIR = os.path.join(BASE, "archive/experiments/lut_select")
OUT = os.path.join(OUT_DIR, "G95LUT.BIN")
LIST = os.path.join(OUT_DIR, "G95LUTS.TXT")
REPORT = os.path.join(OUT_DIR, "lut_select_report.json")

HDR = 0x20
TABLE_BYTES = 729 * 4
FILE_BYTES = HDR + TABLE_BYTES


def load_pack(path: str):
    d = open(path, "rb").read()
    if d[:4] != b"NLUT":
        raise SystemExit("NOVALUTS.BIN magic mismatch")
    n, rs = struct.unpack_from("<HH", d, 4)
    recs = []
    for i in range(n):
        off = 8 + i * rs
        name = d[off:off + 20].split(b"\0")[0].decode("ascii", "replace")
        group = d[off + 20]
        table = d[off + 24:off + 24 + 2187]
        if len(table) != 2187:
            raise SystemExit(f"record {i} short")
        recs.append((name, group, table))
    return recs


def pack_logical(lut: bytes) -> bytes:
    """NOVA lut3d_pack (lut3d.c): logical (iy*9+icb)*9+icr -> 8 sub-lattices."""
    if len(lut) != 2187:
        raise SystemExit("logical table must be 2187 bytes")
    grp_order = (0, 4, 1, 2, 5, 6, 3, 7)
    packed = bytearray(TABLE_BYTES)
    n = 0
    for d in range(8):
        pb, pc, pa = d & 1, (d >> 1) & 1, (d >> 2) & 1
        for g in range(8):
            want = grp_order[g]
            for i in range(pa, 9, 2):
                for k in range(pc, 9, 2):
                    for j in range(pb, 9, 2):
                        m = ((i == 8) << 2) | ((j == 8) << 1) | (k == 8)
                        if m != want:
                            continue
                        e = ((i * 9 + k) * 9 + j) * 3
                        a = lut[e] & 63
                        bc = (lut[e + 2] & 63) | ((lut[e + 1] & 63) << 6)
                        struct.pack_into("<HH", packed, 4 * n, a, bc)
                        n += 1
    assert n == 729, n
    return bytes(packed)


def build(recs, index: int | None, name: str | None, off: bool,
          strength: int = 100):
    strength = max(0, min(100, strength))
    if off:
        table = bytes(TABLE_BYTES)
        idx = 0xFFFF
        film_name = "OFF"
        flags = 1
    else:
        if index is None and name is None:
            raise SystemExit("choose --film INDEX|NAME or --off")
        if name is not None:
            hits = [i for i, r in enumerate(recs) if name.lower() in r[0].lower()]
            if not hits:
                raise SystemExit(f"no film matches {name!r}")
            index = hits[0]
        if not 0 <= index < len(recs):
            raise SystemExit(f"index {index} out of range 0..{len(recs)-1}")
        film_name, group, logical = recs[index]
        if strength < 100:
            logical = C.strength(logical, strength)
        table = pack_logical(logical)
        flags = 0
        idx = index
    crc = zlib.crc32(table) & 0xFFFFFFFF
    nb = film_name.encode("ascii", "replace")[:16]
    hdr = struct.pack("<4sHHHH I 16s".replace(" ", ""), b"LUT0", 1, flags, idx,
                      len(nb), crc, nb.ljust(16, b"\0"))
    assert len(hdr) == HDR
    out = hdr + table
    assert len(out) == FILE_BYTES
    os.makedirs(OUT_DIR, exist_ok=True)
    open(OUT, "wb").write(out)
    report = {
        "file": OUT, "size": len(out), "sha256": hashlib.sha256(out).hexdigest(),
        "film": film_name, "index": idx, "flags": flags, "strength": strength,
        "table_crc32": f"{crc:#010x}", "table_sha256": hashlib.sha256(table).hexdigest(),
    }
    open(REPORT, "w", encoding="utf-8").write(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    return report


def write_list(recs):
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(LIST, "w", encoding="utf-8") as f:
        f.write("# index  name  group\n")
        for i, (name, group, _) in enumerate(recs):
            f.write(f"{i:3d}  {name}\n")
    print("wrote", LIST)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--film", help="index or name substring")
    ap.add_argument("--off", action="store_true")
    ap.add_argument("--strength", type=int, default=100,
                    help="0..100, blend the film table toward identity")
    a = ap.parse_args()
    recs = load_pack(NOVALUTS)
    if a.list:
        for i, (name, group, _) in enumerate(recs):
            print(f"{i:3d}  {name}")
        write_list(recs)
        return
    idx = None; name = None
    if a.film:
        try:
            idx = int(a.film, 0)
        except ValueError:
            name = a.film
    build(recs, idx, name, a.off, a.strength)


if __name__ == "__main__":
    main()
