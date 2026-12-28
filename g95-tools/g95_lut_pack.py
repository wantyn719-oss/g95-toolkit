#!/usr/bin/env python3
"""G95 NOVA v5.0 PC Tool — Convert .cube 3D LUTs & build external SD-card pack A:\\G95LUTS.BIN.

Implements the exact NOVA BT.601 full-range YCbCr 9x9x9 conversion (third_party/repos/nova/developer/src/cube.c):
  - Supports 17^3, 33^3, 65^3 (or any N^3) Adobe .cube 3D LUTs, DOMAIN_MIN/DOMAIN_MAX, TITLE.
  - Delta mode (default) preserves out-of-gamut YCbCr lattice corners without clipping.
  - Optional --vlog-lift for real V-Log .cube LUTs applied on V-Log L.

Binary format of A:\\G95LUTS.BIN (70,048 B binary body + optional trailing JSON manifest):
  Header (64 B):
    +0x00: magic   "G95L" (0x4C353947)
    +0x04: version 1 (u32)
    +0x08: count   24 (u32)
    +0x0C: crc32   CRC32 of the 69,984 B table payload (u32)
    +0x10: flags   24 bytes (each 5=chroma-only or 7=full luma+chroma)
    +0x28: reserved 24 bytes (zeros)
  Payload (69,984 B):
    24 * 2,916 B packed G95 Venus Engine 9x9x9 LUT sections (ready for direct FS_READ into FILMS_VA!)
  Optional trailing JSON manifest (ignored by camera, read by PC tools & verifier).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import struct
import sys
import zlib

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_lut_compose as COMP                                    # noqa: E402
import g95_lut_select as LSEL                                     # noqa: E402
import g95_nova_v1_build as V1                                    # noqa: E402
import g95_nova_v2_zh_build as ZH                                 # noqa: E402

MAGIC = b"G95L"
VERSION = 1
SLOTS = 24
HEADER_BYTES = 64
TABLE_BYTES = 2916
PAYLOAD_BYTES = SLOTS * TABLE_BYTES


def parse_cube(path: str) -> tuple[str, int, list[float], list[float], list[tuple[float, float, float]]]:
    title = os.path.splitext(os.path.basename(path))[0]
    size = 0
    dmin = [0.0, 0.0, 0.0]
    dmax = [1.0, 1.0, 1.0]
    data: list[tuple[float, float, float]] = []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for raw in f:
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            up = line.upper()
            if up.startswith("TITLE"):
                rest = line[5:].strip().strip('"').strip("'")
                if rest:
                    title = rest
                continue
            if up.startswith("LUT_3D_SIZE"):
                size = int(line.split()[1])
                continue
            if up.startswith("DOMAIN_MIN"):
                dmin = [float(x) for x in line.split()[1:4]]
                continue
            if up.startswith("DOMAIN_MAX"):
                dmax = [float(x) for x in line.split()[1:4]]
                continue
            if up.startswith(("LUT_1D_SIZE", "LUT_1D_INPUT_RANGE", "LUT_3D_INPUT_RANGE")):
                continue
            parts = line.split()
            if len(parts) >= 3:
                data.append((float(parts[0]), float(parts[1]), float(parts[2])))
    if size < 2 or len(data) != size ** 3:
        raise ValueError(f"Invalid .cube {path}: size={size}, entries={len(data)} (want {size**3})")
    return title, size, dmin, dmax, data


def cube_to_logical(size: int, dmin: list[float], dmax: list[float],
                    data: list[tuple[float, float, float]],
                    *, clip: bool = False, vlog_lift: bool = False) -> bytes:
    """Convert parsed RGB .cube into 2,187-byte G95 9x9x9 YCbCr logical table (6-bit 0..63)."""
    out = bytearray(729 * 3)
    idx = 0
    for iy in range(9):
        for icb in range(9):
            for icr in range(9):
                y = min(255, iy * 32)
                cb = min(255, icb * 32) - 128
                cr = min(255, icr * 32) - 128
                if vlog_lift:
                    y = 32.0 + 0.875 * y
                    cb = 0.875 * cb
                    cr = 0.875 * cr
                r = y + 1.402 * cr
                g = y - 0.344136 * cb - 0.714136 * cr
                b = y + 1.772 * cb
                rgb = (r, g, b)
                rgbc = [max(0.0, min(255.0, c)) for c in rgb]

                # Trilinear lookup (R fastest, then G, then B)
                i0 = [0, 0, 0]
                fr = [0.0, 0.0, 0.0]
                for c in range(3):
                    u = (rgbc[c] / 255.0 - dmin[c]) / max(1e-9, dmax[c] - dmin[c])
                    u = max(0.0, min(1.0, u)) * (size - 1)
                    k = min(size - 2, int(math.floor(u)))
                    i0[c] = k
                    fr[c] = u - k

                def sample_ch(ch: int) -> float:
                    acc = 0.0
                    for db in (0, 1):
                        wb = fr[2] if db else (1.0 - fr[2])
                        for dg in (0, 1):
                            wg = fr[1] if dg else (1.0 - fr[1])
                            for dr in (0, 1):
                                wr = fr[0] if dr else (1.0 - fr[0])
                                e = data[((i0[2] + db) * size + (i0[1] + dg)) * size + (i0[0] + dr)]
                                acc += wb * wg * wr * e[ch]
                    return acc * 255.0

                o = [0.0, 0.0, 0.0]
                for c in range(3):
                    v8 = sample_ch(c)
                    o[c] = v8 if clip else (rgb[c] + (v8 - rgbc[c]))

                yo = 0.299 * o[0] + 0.587 * o[1] + 0.114 * o[2]
                cbo = 128.0 + (o[2] - yo) / 1.772
                cro = 128.0 + (o[0] - yo) / 1.402
                for c, val in enumerate((yo, cbo, cro)):
                    q = int(math.floor(val / 4.0 + 0.5))
                    out[idx + c] = 0 if q < 0 else 63 if q > 63 else q
                idx += 3
    return bytes(out)


def default_slots() -> list[dict]:
    recs = LSEL.load_pack(V1.NOVALUTS)
    slots = []
    for i, (name, idx, fl) in enumerate(ZH.FILMS_ZH):
        logical = recs[idx][2]
        slots.append({"slot": i, "name": name, "flags": fl, "source": f"novaluts[{idx}]", "logical": logical})
    return slots


def write_pack(out_path: str, slots: list[dict]) -> dict:
    assert len(slots) == SLOTS, f"Expected {SLOTS} slots, got {len(slots)}"
    payload = bytearray()
    flags_arr = bytearray(SLOTS)
    manifest = []
    for i, s in enumerate(slots):
        flags_arr[i] = int(s["flags"]) & 0xFF
        packed = LSEL.pack_logical(s["logical"])
        assert len(packed) == TABLE_BYTES
        payload.extend(packed)
        manifest.append({"slot": i, "name": s["name"], "flags": int(s["flags"]), "source": s["source"]})
    crc = zlib.crc32(payload) & 0xFFFFFFFF
    hdr = struct.pack("<4sIII24s24s", MAGIC, VERSION, SLOTS, crc, bytes(flags_arr), b"\x00" * 24)
    assert len(hdr) == HEADER_BYTES
    meta = json.dumps({"version": VERSION, "slots": manifest}, ensure_ascii=False, indent=2).encode("utf-8")
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "wb") as f:
        f.write(hdr)
        f.write(payload)
        f.write(meta)
    return {"path": out_path, "size": HEADER_BYTES + len(payload) + len(meta), "crc32": f"{crc:08x}", "slots": manifest}


def read_pack(path: str) -> dict:
    raw = open(path, "rb").read()
    if len(raw) < HEADER_BYTES + PAYLOAD_BYTES:
        raise ValueError(f"Pack too small: {len(raw)} B")
    magic, ver, cnt, crc, fl, _ = struct.unpack_from("<4sIII24s24s", raw, 0)
    if magic != MAGIC or ver != VERSION or cnt != SLOTS:
        raise ValueError(f"Bad header: magic={magic!r} ver={ver} cnt={cnt}")
    payload = raw[HEADER_BYTES:HEADER_BYTES + PAYLOAD_BYTES]
    actual_crc = zlib.crc32(payload) & 0xFFFFFFFF
    if actual_crc != crc:
        raise ValueError(f"CRC mismatch: header={crc:08x} actual={actual_crc:08x}")
    meta = {}
    tail = raw[HEADER_BYTES + PAYLOAD_BYTES:]
    if tail:
        meta = json.loads(tail.decode("utf-8"))
    return {"version": ver, "count": cnt, "crc32": f"{crc:08x}", "flags": list(fl),
            "tables_packed": [payload[i * TABLE_BYTES:(i + 1) * TABLE_BYTES] for i in range(SLOTS)],
            "manifest": meta.get("slots", [])}


def selftest() -> None:
    # 1. Identity 5x5x5 .cube -> exact G95 identity table
    n = 5
    ident_data = []
    for b in range(n):
        for g in range(n):
            for r in range(n):
                ident_data.append((r / (n - 1), g / (n - 1), b / (n - 1)))
    log_id = cube_to_logical(n, [0.0, 0.0, 0.0], [1.0, 1.0, 1.0], ident_data)
    ref_id = bytes(COMP.identity())
    max_err = max(abs(a - b) for a, b in zip(log_id, ref_id))
    assert max_err <= 1, f"Identity .cube conversion error too high: max_err={max_err}"

    # 2. Pure B&W .cube -> Cb and Cr collapse to neutral 32 (128/4)!
    bw_data = []
    for b in range(n):
        for g in range(n):
            for r in range(n):
                y = 0.299 * r / (n - 1) + 0.587 * g / (n - 1) + 0.114 * b / (n - 1)
                bw_data.append((y, y, y))
    log_bw = cube_to_logical(n, [0.0, 0.0, 0.0], [1.0, 1.0, 1.0], bw_data, clip=True)
    # Check neutral gray ramp nodes (icb=4, icr=4) have Cb=32, Cr=32
    for iy in range(9):
        off = ((iy * 9 + 4) * 9 + 4) * 3
        assert abs(log_bw[off + 1] - 32) <= 1 and abs(log_bw[off + 2] - 32) <= 1
    print(f"g95_lut_pack selftest PASS (identity max_err={max_err} LSB, B&W neutral PASS)")


def main() -> None:
    ap = argparse.ArgumentParser(description="Build/inspect G95 NOVA external LUT pack (G95LUTS.BIN)")
    ap.add_argument("--selftest", action="store_true", help="Run built-in math self-test")
    ap.add_argument("--out", default=os.path.join(BASE, "archive/old-builds/nova_v5_0_zh/G95LUTS.BIN"), help="Output G95LUTS.BIN path")
    ap.add_argument("--replace", action="append", default=[],
                    help="Replace slot with .cube: SLOT=path/to/lut.cube[:Name[:flags]] (SLOT 0..23)")
    ap.add_argument("--vlog-lift", action="store_true", help="Apply V-Log lift when converting .cube")
    ap.add_argument("--clip", action="store_true", help="Use clip mode instead of NOVA delta mode")
    ap.add_argument("--inspect", help="Inspect an existing G95LUTS.BIN")
    args = ap.parse_args()

    if args.selftest:
        selftest()
        return
    if args.inspect:
        info = read_pack(args.inspect)
        print(f"G95LUTS.BIN v{info['version']} slots={info['count']} crc32={info['crc32']}")
        for m in info["manifest"]:
            print(f"  [{m['slot']:02d}] flags={m['flags']}  {m['name']}  ({m['source']})")
        return

    slots = default_slots()
    for spec in args.replace:
        slot_s, rest = spec.split("=", 1)
        slot_i = int(slot_s)
        parts = rest.split(":")
        # Handle Windows drive letter like C:\foo.cube
        if len(parts) >= 2 and len(parts[0]) == 1 and parts[0].isalpha():
            cube_path = parts[0] + ":" + parts[1]
            extra = parts[2:]
        else:
            cube_path = parts[0]
            extra = parts[1:]
        title, sz, dmin, dmax, data = parse_cube(cube_path)
        name = extra[0] if len(extra) >= 1 and extra[0] else title
        fl = int(extra[1]) if len(extra) >= 2 and extra[1] else 7
        logical = cube_to_logical(sz, dmin, dmax, data, clip=args.clip, vlog_lift=args.vlog_lift)
        slots[slot_i] = {"slot": slot_i, "name": name, "flags": fl, "source": os.path.basename(cube_path), "logical": logical}
        print(f"  Replaced slot {slot_i:02d}: {name} (flags={fl}, {sz}^3 .cube)")

    res = write_pack(args.out, slots)
    print(f"BUILT EXTERNAL LUT PACK: {res['path']} ({res['size']} B, crc32={res['crc32']})")


if __name__ == "__main__":
    main()
