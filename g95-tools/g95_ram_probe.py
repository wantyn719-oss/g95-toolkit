#!/usr/bin/env python3
"""Reversible RAM write probe for candidate loader-blob regions.

For each whitelisted, 2-byte-aligned address:
    read original -> write a test halfword -> read back -> restore original
    -> verify restore -> verify the control point is still alive.

This answers a question static analysis could NOT: is a given runtime
address actually WRITABLE RAM, or just readable (e.g. XIP flash / padding)?
TAIL 0x847C0100 looked perfect on paper (zero xrefs, static == RAM dump,
all 0xFF) yet both Stage-1 probes failed there, so it must be tested.

SAFETY CONTRACT
  * Only the 5 explicitly whitelisted addresses below are ever written.
    No policy halfword, no version field, no calibration area.
  * Every write is undone in a try/finally; restored value is read back.
  * All writes are volatile RAM (service-mode opcode 0x9c); a power cycle
    clears them anyway.
  * Does NOT flash anything, does NOT write Flash/EEPROM, does NOT touch
    the SD card.
  * The control point 0x80208000 must read 0x2BFE before and after.
"""
from __future__ import annotations

import argparse
import json
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g95_native as native                                       # noqa: E402
import g95_policy_probe as probe                                  # noqa: E402

CONTROL_ADDR = 0x80208000
EXPECT_CONTROL = 0x2BFE
OUT = r"C:/g95/research/evidence/ram_probe_report.json"

# Runtime uncached addresses = 0x83E80000 + program file offset.
CANDIDATES = [
    ("TAIL 0x922000 (v1/v2 magic scratch)", 0x847C0100),
    ("0x5CE000 zero-run start",             0x8444E000),
    ("0x59D000 zero-run start",             0x8441D000),
    ("0x75A000 zero-run start",             0x845DA000),
    ("0xD1000 FF-run start",                0x83F51000),
]
ALLOWED = frozenset(a for _, a in CANDIDATES)
TEST_VALUE = 0x5A95


def raw_write(n, addr: int, value: int) -> bytes:
    if addr not in ALLOWED:
        raise PermissionError(f"address {addr:#x} not whitelisted")
    if addr & 1:
        raise ValueError("address must be 2-byte aligned")
    if not 0 <= value <= 0xFFFF:
        raise ValueError("value out of u16 range")
    r = probe.cmd(n, 0x9C, struct.pack("<IH", addr, value))
    if r[3] != 0x01 or any(r[4:14]):
        raise RuntimeError(f"0x9C rejected at {addr:#x}: {r.hex()}")
    return r


def probe_one(n, addr: int, label: str) -> dict:
    c0 = probe.read_halfword(n, CONTROL_ADDR)
    if c0 != EXPECT_CONTROL:
        raise RuntimeError(f"control point {c0:#06x} != {EXPECT_CONTROL:#06x}")
    orig = probe.read_halfword(n, addr)
    test = TEST_VALUE if TEST_VALUE != orig else 0xA55A
    out = {"label": label, "addr": hex(addr), "original": f"{orig:#06x}",
           "test_value": f"{test:#06x}", "control_before": f"{c0:#06x}"}
    error = None
    try:
        raw_write(n, addr, test)
        after = probe.read_halfword(n, addr)
        out["readback"] = f"{after:#06x}"
        out["writable"] = after == test
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        out["readback"] = "n/a"
        out["writable"] = False
    finally:
        # Always put the original value back, even if the write failed.
        try:
            raw_write(n, addr, orig)
            back = probe.read_halfword(n, addr)
            out["restored_value"] = f"{back:#06x}"
            out["restored"] = back == orig
        except Exception as exc:
            out["restored_value"] = "n/a"
            out["restored"] = False
            out["restore_error"] = f"{type(exc).__name__}: {exc}"
        c1 = probe.read_halfword(n, CONTROL_ADDR)
        out["control_after"] = f"{c1:#06x}"
        out["control_ok"] = c1 == EXPECT_CONTROL
    out["error"] = error
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--list", action="store_true",
                    help="print whitelisted addresses and exit (no USB)")
    args = ap.parse_args()
    if args.list:
        for label, addr in CANDIDATES:
            print(f"  {addr:#010x}  {label}")
        print(f"total {len(CANDIDATES)} addresses, all 2-byte aligned:",
              all(a % 2 == 0 for _, a in CANDIDATES))
        return

    n = native.Native(enable=True)
    results = []
    for label, addr in CANDIDATES:
        print(f"probing {addr:#010x}  {label} ...", flush=True)
        try:
            res = probe_one(n, addr, label)
        except Exception as exc:
            res = {"label": label, "addr": hex(addr),
                   "error": f"{type(exc).__name__}: {exc}",
                   "writable": False, "restored": False}
        results.append(res)
        print(f"  original={res.get('original')} readback={res.get('readback')} "
              f"writable={res.get('writable')} restored={res.get('restored')} "
              f"control_ok={res.get('control_ok')} err={res.get('error')}",
              flush=True)

    report = {
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "test_value": f"{TEST_VALUE:#06x}",
        "candidates": [{"label": l, "addr": hex(a)} for l, a in CANDIDATES],
        "results": results,
        "writable_addresses": [r["addr"] for r in results if r.get("writable")],
        "all_restored": all(r.get("restored") for r in results),
        "all_control_ok": all(r.get("control_ok") for r in results),
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)
    print()
    print("WRITABLE:", report["writable_addresses"] or "NONE")
    print("all restored:", report["all_restored"],
          "| all control OK:", report["all_control_ok"])
    print("report:", OUT)


if __name__ == "__main__":
    main()
