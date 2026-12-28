#!/usr/bin/env python3
"""Parse the KSN3 key-scan probe log (`A:\\G95ACT.BIN`).

KSN3 layout (144 B):
  +0x00 u32 magic  = 0x334E534B ("KSN3")
  +0x04 u32 count  = used 8-byte slots
  +0x08 u32 scans  = key-scan calls since install
  +0x0C u32 captured = 1 if a change was latched
  +0x10 ... 16 slots of {u32 id, u32 value}
      id 0x300+n = new  ks word n
      id 0x320+n = prev ks word n

The probe records only words that changed; each changed word uses a
new/prev pair. This tool prints the header, the slots, and a per-word diff.

Usage:
  python g95-tools/g95_keyscan_map_log.py --file G95ACT.BIN
  python g95-tools/g95_keyscan_map_log.py --selftest
"""
from __future__ import annotations

import argparse
import struct
import sys

MAGIC3 = 0x334E534B   # KSN3 first-change
MAGIC5 = 0x354E534B   # KSN5 last-change
MAGICS = {MAGIC3: "KSN3", MAGIC5: "KSN5"}
HDR = 0x10
SLOTS = 16
SLOT = 8


def parse(blob: bytes) -> dict:
    if len(blob) != HDR + SLOTS * SLOT:
        raise ValueError(f"expected {HDR + SLOTS * SLOT} B, got {len(blob)}")
    magic, count, scans, captured = struct.unpack_from("<IIII", blob, 0)
    if magic not in MAGICS:
        raise ValueError(f"bad magic {magic:#010x}, want KSN3/KSN5")
    if count > SLOTS:
        raise ValueError(f"count {count} > {SLOTS}")
    slots = []
    for i in range(SLOTS):
        sid, val = struct.unpack_from("<II", blob, HDR + i * SLOT)
        if sid == 0xFFFFFFFF:          # empty slot marker in the real log
            break
        if sid == 0 and val == 0:
            continue
        slots.append((sid, val))
    # Hardware logs can leave the +4 field at 0 while slots are populated;
    # trust the slot contents, not the header count.
    return {"magic": magic, "name": MAGICS[magic], "count": len(slots),
            "scans": scans, "captured": captured, "slots": slots}


def report(rec: dict) -> None:
    print(f"magic={rec['name']} scans={rec['scans']} "
          f"captured={rec['captured']} count={rec['count']}")
    if rec["name"] == "KSN5":
        print("  (KSN5 = last change before reload; words may include UI state/pointers)")
    used = rec["slots"][:rec["count"]]
    for i, (sid, val) in enumerate(used):
        kind = "new " if 0x300 <= sid < 0x320 else (
            "prev" if 0x320 <= sid < 0x340 else "?   ")
        word = sid & 0x1F
        print(f"  slot {i:2d}: {kind} word {word:2d} = {val:#010x}")
    new = {sid & 0x1F: val for sid, val in used if 0x300 <= sid < 0x320}
    prev = {sid & 0x1F: val for sid, val in used if 0x320 <= sid < 0x340}
    if not new and not prev:
        print("  (no changed words recorded)")
        return
    print("per-word diff:")
    for w in sorted(set(new) | set(prev)):
        a = prev.get(w, 0)
        b = new.get(w, 0)
        if a == b:
            continue
        print(f"  word {w:2d}: {a:#010x} -> {b:#010x}  "
              f"set={b & ~a:#010x} cleared={a & ~b:#010x}")


def selftest() -> int:
    # Synthetic MENU record from keyscan_menu_bit_hw_2026-12-11.json.
    blob = bytearray(HDR + SLOTS * SLOT)
    struct.pack_into("<IIII", blob, 0, MAGIC, 4, 628, 1)
    for i, (sid, val) in enumerate([(0x300, 0x10), (0x320, 0),
                                    (0x301, 0x10), (0x321, 0)]):
        struct.pack_into("<II", blob, HDR + i * SLOT, sid, val)
    rec = parse(bytes(blob))
    assert rec["scans"] == 628 and rec["captured"] == 1
    report(rec)
    print("SELFTEST PASS")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if not args.file:
        ap.error("--file or --selftest required")
    blob = open(args.file, "rb").read()
    report(parse(blob))
    return 0


if __name__ == "__main__":
    sys.exit(main())
