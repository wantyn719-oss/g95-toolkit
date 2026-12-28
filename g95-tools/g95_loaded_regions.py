#!/usr/bin/env python3
"""Find program regions that are PROVABLY loaded and invariant at runtime.

Method borrowed from the NOVA project (frxncyyy/nova) `targets.json` samples:
compare the decrypted static image with a live RAM dump of the same component,
block by block. Only blocks that are byte-identical in both are candidates for
housing a loader blob. Blocks that differ belong to runtime .data and must be
excluded, as must version / calibration data and the abandoned hook sites.

This is pure offline analysis. It never touches the camera.
"""
from __future__ import annotations

import hashlib
import json
import os
import struct

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(BASE, "firmware/decoded/03_program.bin")
RAM = os.path.join(BASE, "firmware/program_full.bin")
OUT = os.path.join(BASE, "research/map/loaded_regions.json")

LINK_BASE = 0x04000000
RUNTIME_UNCACHED = 0x83E80000
BLOCK = 0x1000

# Regions that must never be overwritten, with the reason.
FORBIDDEN = [
    (0x0E0000, 0x0E0004, "body version (2x u16 BCD)"),
    (0x0981E2, 0x0981E6, "embedded eep_fix version record"),
    (0x0F8910, 0x0F8914, "v1 failed hook site (boot dispatcher)"),
    (0x270C24, 0x270C28, "v2 failed hook site (periodic task)"),
    (0xA0000, 0xD0400, "runtime .data, overwritten at boot"),
]

# NOVA (GX80) puts its loader blob at program offset 0x3F000 and hooks ONE
# BL at 0x1A7C00. Note these are GX80 addresses, not G95 - only the principle
# (early loaded region, one safe BL) transfers.
NOVA_BLOB_OFF = 0x3F000
NOVA_HOOK_OFF = 0x1A7C00


def classify(b: bytes) -> str:
    if all(x == 0xFF for x in b):
        return "ff_padding"
    if all(x == 0x00 for x in b):
        return "zero"
    if len(set(b)) <= 4:
        return "low_entropy"
    return "code_or_data"


def forbidden_hit(off: int, size: int) -> str | None:
    for lo, hi, why in FORBIDDEN:
        if off < hi and off + size > lo:
            return why
    return None


def main() -> None:
    s = open(STATIC, "rb").read()
    r = open(RAM, "rb").read()
    if len(s) != len(r):
        raise SystemExit(f"size mismatch: static {len(s)} vs RAM {len(r)}")

    n = len(s) // BLOCK
    identical = 0
    diff_ranges: list[list[int]] = []
    blocks = []
    for i in range(n):
        off = i * BLOCK
        a, b = s[off:off + BLOCK], r[off:off + BLOCK]
        same = a == b
        if same:
            identical += 1
        elif diff_ranges and off == diff_ranges[-1][1]:
            diff_ranges[-1][1] = off + BLOCK
        else:
            diff_ranges.append([off, off + BLOCK])
        blocks.append({
            "off": off, "va": LINK_BASE + off,
            "runtime": RUNTIME_UNCACHED + off,
            "same": same, "kind": classify(a),
            "sha256": hashlib.sha256(a).hexdigest()[:16],
            "forbidden": forbidden_hit(off, BLOCK),
        })

    # Contiguous runs inside the identical region that are blank (FF/zero).
    runs: list[dict] = []
    cur: dict | None = None
    for blk in blocks:
        blank = blk["same"] and blk["kind"] in ("ff_padding", "zero")
        if blank and cur is None:
            cur = {"start": blk["off"], "end": blk["off"] + BLOCK,
                   "kind": blk["kind"]}
        elif blank and cur and blk["kind"] == cur["kind"] and blk["off"] == cur["end"]:
            cur["end"] = blk["off"] + BLOCK
        elif blank and cur:
            runs.append(cur)
            cur = {"start": blk["off"], "kind": blk["kind"], "end": blk["off"] + BLOCK}
        elif not blank and cur:
            runs.append(cur)
            cur = None
    if cur:
        runs.append(cur)
    for run in runs:
        run["size"] = run["end"] - run["start"]
        run["va"] = hex(LINK_BASE + run["start"])
        run["runtime"] = hex(RUNTIME_UNCACHED + run["start"])
        run["start"] = hex(run["start"])
        run["end"] = hex(run["end"])
        run["forbidden"] = None

    # Candidate blank runs >= 4 KiB, sorted by size, with forbidden overlap.
    candidates = []
    for run in runs:
        lo = int(run["start"], 16)
        size = run["size"]
        if size < BLOCK:
            continue
        hit = forbidden_hit(lo, size)
        candidates.append({**run, "forbidden": hit,
                           "usable": hit is None and lo >= 0xD0400})

    report = {
        "static_sha256": hashlib.sha256(s).hexdigest(),
        "ram_sha256": hashlib.sha256(r).hexdigest(),
        "size": len(s), "block_size": BLOCK, "blocks": n,
        "identical_blocks": identical,
        "differing_blocks": n - identical,
        "differing_ranges": [{"start": hex(a), "end": hex(b)} for a, b in diff_ranges],
        "blank_runs_in_identical_region": runs,
        "candidates": sorted(candidates, key=lambda x: -x["size"])[:24],
        "nova_comparison": {
            "nova_blob_off": hex(NOVA_BLOB_OFF),
            "nova_hook_off": hex(NOVA_HOOK_OFF),
            "note": "GX80 addresses, principle only. NOVA proves the blob "
                    "region is loaded by hashing official / modified / RAM "
                    "images; our TAIL 0x940000 was never proven loaded.",
        },
        "excluded_by_policy": [{"start": hex(a), "end": hex(b), "why": w}
                               for a, b, w in FORBIDDEN],
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)

    print(f"static : {len(s):,} bytes  sha {report['static_sha256'][:16]}")
    print(f"RAM    : {len(r):,} bytes  sha {report['ram_sha256'][:16]}")
    print(f"blocks : {n}, identical {identical}, differing {n - identical}")
    print("differing ranges:", [f"{hex(a)}..{hex(b)}" for a, b in diff_ranges])
    print()
    print("blank runs inside identical region (>=4 KiB), largest first:")
    for c in report["candidates"][:12]:
        print(f"  {c['start']}..{c['end']}  {c['size']:>9,} B  {c['kind']:<12} "
              f"runtime {c['runtime']}  forbidden={c['forbidden']} "
              f"usable={c['usable']}")
    print()
    print("report:", OUT)


if __name__ == "__main__":
    main()
