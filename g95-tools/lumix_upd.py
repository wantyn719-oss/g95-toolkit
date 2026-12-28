#!/usr/bin/env python3
"""Panasonic UPD-v2 firmware container parser (G95 / G9 / GX9 generation).

Layout verified against the official DC-G95 V1.2 (MC381) and DC-G9 V2.7
(MC471) images:
  magic @0x000, model @0x00C, ECDSA P-256 signature @0x220,
  outer CRC32 @0x040 over [0x200:], inner marker 'panasonic' @0x200,
  component count @0x2E8, 0x5C-byte directory records from 0x2EC.

Offline only. Never modifies the image.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
import zlib

MAGIC = b"UPD\x00"
MODEL_OFF = 0x00C
SIG_OFF = 0x220
CRC_OFF = 0x040
BODY_OFF = 0x200
COUNT_OFF = 0x2E8
DIR_OFF = 0x2EC
REC_SIZE = 0x5C

FLAG_CLEAR = 2
FLAG_ENCRYPTED = 3


def parse(data: bytes, strict: bool = True) -> dict:
    if data[:4] != MAGIC:
        raise ValueError("not a UPD image")
    model = data[MODEL_OFF:MODEL_OFF + 12].split(b"\x00", 1)[0].decode("ascii", "replace")
    crc_stored = struct.unpack_from("<I", data, CRC_OFF)[0]
    crc_calc = zlib.crc32(data[BODY_OFF:]) & 0xFFFFFFFF
    if strict and crc_stored != crc_calc:
        raise ValueError(f"outer CRC32 mismatch: {crc_stored:#x} vs {crc_calc:#x}")
    if strict and data[BODY_OFF:BODY_OFF + 9] != b"panasonic":
        raise ValueError("inner 'panasonic' marker missing")
    count = struct.unpack_from("<I", data, COUNT_OFF)[0]
    if not 1 <= count <= 128:
        raise ValueError(f"implausible component count {count}")
    components = []
    for i in range(count):
        e = DIR_OFF + i * REC_SIZE
        if e + REC_SIZE > len(data):
            raise ValueError("truncated component directory")
        name = data[e:e + 12].rstrip(b"\x00").decode("ascii", "replace")
        rel, size, dest, flags = struct.unpack_from("<IIII", data, e + 12)
        off = rel + BODY_OFF
        sha = data[e + 0x1C:e + 0x3C]
        iv = data[e + 0x3C:e + 0x4C]
        if not name or any(not (32 <= ord(c) < 127) for c in name):
            raise ValueError(f"invalid component name at index {i}")
        if flags not in (FLAG_CLEAR, FLAG_ENCRYPTED):
            raise ValueError(f"unknown flags {flags} for {name}")
        if off + size > len(data):
            raise ValueError(f"component {name} extends past end of image")
        components.append({
            "index": i, "name": name, "offset": off, "size": size,
            "destination": dest, "flags": flags,
            "plaintext_sha256": sha.hex(), "iv": iv.hex(),
        })
    return {
        "model": model,
        "image_bytes": len(data),
        "image_sha256": hashlib.sha256(data).hexdigest(),
        "outer_crc32": f"{crc_stored:#010x}",
        "outer_crc32_ok": crc_stored == crc_calc,
        "signature_offset": SIG_OFF,
        "component_count": count,
        "components": components,
    }


def verify_clear(data: bytes, report: dict) -> dict:
    checked = []
    for c in report["components"]:
        if c["flags"] == FLAG_CLEAR and c["size"]:
            raw = data[c["offset"]:c["offset"] + c["size"]]
            ok = hashlib.sha256(raw).hexdigest() == c["plaintext_sha256"]
            checked.append({"name": c["name"], "ok": ok})
            if not ok:
                raise ValueError(f"clear component {c['name']} SHA mismatch")
    return {"checked": len(checked), "all_ok": all(x["ok"] for x in checked),
            "details": checked}


def encrypted(report: dict) -> list[dict]:
    return [c for c in report["components"]
            if c["flags"] == FLAG_ENCRYPTED and c["size"]]


def oracle_component(report: dict, name: str | None = None) -> dict:
    """Smallest encrypted component = cheapest SHA-256 oracle for a key scan."""
    candidates = encrypted(report)
    if name:
        candidates = [c for c in candidates if c["name"] == name]
    if not candidates:
        raise ValueError("no encrypted component available as oracle")
    return min(candidates, key=lambda c: c["size"])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("image", help="official .bin firmware image")
    ap.add_argument("--json-out", help="write the full component manifest here")
    ap.add_argument("--no-strict", action="store_true")
    args = ap.parse_args()
    data = open(args.image, "rb").read()
    report = parse(data, strict=not args.no_strict)
    report["clear_verification"] = verify_clear(data, report)
    report["encrypted_count"] = len(encrypted(report))
    report["oracle"] = oracle_component(report)["name"]
    print(f"{report['model']}: {report['image_bytes']:,} bytes, "
          f"{report['component_count']} components, "
          f"{report['encrypted_count']} encrypted, oracle={report['oracle']}")
    print(f"  CRC32 {report['outer_crc32']} ok={report['outer_crc32_ok']}, "
          f"clear components verified={report['clear_verification']['checked']}")
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2, ensure_ascii=False)
        print("  wrote", args.json_out)


if __name__ == "__main__":
    main()
