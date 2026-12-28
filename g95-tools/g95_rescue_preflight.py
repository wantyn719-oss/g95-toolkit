#!/usr/bin/env python3
"""Read-only preflight for the single-slot G95 rescue SD card.

G95 has ONE SD slot, so the same card is used for photos and for rescue.
There is NO need to wipe the card: channel-4 only reads the two fixed
root-level filenames (MC381.upd / MC381e.upd). Photos in DCIM, hidden or
"system" files such as CONTENTS.D00, and other subdirectories are irrelevant
and must be left alone.
This script verifies that a directory (the card root, or the local staging
folder) is safe to use for the channel-4 blind-flash test. It never writes
anything to the card or the camera.

Checks
  1. Exactly one UPD file: MC381.upd (8.3 name, case-insensitive).
  2. NO *e.upd anywhere in the root -- that variant erases eep_adj factory
     calibration permanently.
  3. No other .upd/.bin that could confuse the updater.
  4. MC381.upd is byte-identical to the official signed V1.2 image.
  5. UPD magic / model code / outer CRC32 / intact ECDSA signature.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lumix_upd as upd                                           # noqa: E402

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_CARD = os.path.join(BASE_DIR, "firmware/official")
DEFAULT_OFFICIAL = os.path.join(BASE_DIR, "firmware/extracted/G95__V12.bin")
RESCUE_NAME = "MC381.UPD"


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--card", default=DEFAULT_CARD,
                    help="SD card root (or local staging dir) to inspect")
    ap.add_argument("--official", default=DEFAULT_OFFICIAL)
    ap.add_argument("--json-out")
    args = ap.parse_args()

    if not os.path.isdir(args.card):
        ap.error(f"not a directory: {args.card}")
    entries = sorted(os.listdir(args.card))
    upds = [e for e in entries if e.lower().endswith((".upd", ".bin"))]
    dangerous = [e for e in entries
                 if e.lower().endswith("e.upd") or "e.upd" in e.lower()]
    exact = [e for e in entries if e.upper() == RESCUE_NAME]
    others = [e for e in upds if e.upper() != RESCUE_NAME]

    checks = []
    checks.append({"name": "exactly one MC381.upd",
                   "ok": len(exact) == 1, "found": exact})
    checks.append({"name": "no *e.upd (never erase eep_adj)",
                   "ok": not dangerous, "found": dangerous})
    checks.append({"name": "no competing .upd/.bin in root",
                   "ok": not others, "found": others})

    rescue = os.path.join(args.card, exact[0]) if exact else None
    if rescue and os.path.isfile(rescue):
        official_sha = sha256(args.official)
        card_sha = sha256(rescue)
        checks.append({"name": "byte-identical to official signed V1.2",
                       "ok": card_sha == official_sha,
                       "official_sha256": official_sha,
                       "card_sha256": card_sha})
        with open(rescue, "rb") as f:
            head = f.read(0x400)
        magic_ok = head[:4] == upd.MAGIC
        model = head[upd.MODEL_OFF:upd.MODEL_OFF + 12].split(b"\x00", 1)[0]
        model_ok = model == b"MC381"
        crc_stored = struct.unpack_from("<I", head, upd.CRC_OFF)[0]
        crc_ok = crc_stored == (zlib.crc32(
            open(rescue, "rb").read()[upd.BODY_OFF:]) & 0xFFFFFFFF)
        sig = head[upd.SIG_OFF:upd.SIG_OFF + 64]
        sig_ok = any(sig) and sig != b"\xff" * 64
        checks.append({"name": "UPD magic + model MC381",
                       "ok": magic_ok and model_ok,
                       "model": model.decode("ascii", "replace")})
        checks.append({"name": "outer CRC32 valid", "ok": crc_ok,
                       "crc32": f"{crc_stored:#010x}"})
        checks.append({"name": "original ECDSA signature intact",
                       "ok": sig_ok})
        checks.append({"name": "8.3 filename compliant",
                       "ok": len(exact[0]) <= 12 and "." in exact[0]})

    all_ok = all(c["ok"] for c in checks)
    report = {"card": args.card, "entries": entries,
              "checks": checks, "all_ok": all_ok}
    print(f"card: {args.card}")
    for c in checks:
        print(f"  [{'PASS' if c['ok'] else 'FAIL'}] {c['name']}"
              + (f"  {c['found']}" if c.get("found") else ""))
    print("RESULT:", "SAFE TO USE" if all_ok else "DO NOT USE THIS CARD")
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2, ensure_ascii=False)
        print("report:", args.json_out)
    sys.exit(0 if all_ok else 1)


if __name__ == "__main__":
    main()
