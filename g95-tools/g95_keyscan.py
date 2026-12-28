#!/usr/bin/env python3
"""Scan a physical RAM dump for the per-model 16-byte UPD key.

Oracle: the smallest encrypted component's directory SHA-256. The first
candidate that decodes the oracle is then confirmed against the other small
encrypted components. Offline only -- never opens a camera or USB device.

GX9 reference (flickering-star docs/gx9-firmware-decryption.md): its
9,895,936-byte ARM image at service 0x83E80000 held the key at image offset
0x8D0284 (service 0x84750284). The G95 'program' component has exactly the
same length, so that offset is the default hint. It is a hint, not a fact
about the G95 -- use --full for an exhaustive (slow) scan.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lumix_aes5 import decode_cbc                                    # noqa: E402
from lumix_upd import parse, encrypted, oracle_component            # noqa: E402

DEFAULT_HINT = 0x8D0284
DEFAULT_WINDOW = 0x1000
DEFAULT_STRIDE = 4
DEFAULT_MAX_COMPONENT = 65536   # pure-Python codec: skip huge components by default


def load_oracle(image_path: str, component: str | None = None) -> dict:
    data = open(image_path, "rb").read()
    report = parse(data)
    c = oracle_component(report, component)
    return {
        "model": report["model"],
        "name": c["name"],
        "cipher": data[c["offset"]:c["offset"] + c["size"]],
        "iv": bytes.fromhex(c["iv"]),
        "sha256": c["plaintext_sha256"],
        "all_components": [
            (x["name"], x["plaintext_sha256"],
             data[x["offset"]:x["offset"] + x["size"]], bytes.fromhex(x["iv"]))
            for x in encrypted(report)
        ],
        "report": report,
    }


def check_key(key: bytes, cipher: bytes, iv: bytes, sha256_hex: str) -> bool:
    if len(key) != 16:
        return False
    try:
        plain = decode_cbc(cipher, iv, key)
    except Exception:
        return False
    return hashlib.sha256(plain).hexdigest() == sha256_hex


def confirm_key(key: bytes, oracle: dict,
                max_component: int = DEFAULT_MAX_COMPONENT) -> dict:
    """Decode every encrypted component up to `max_component` bytes.

    Set max_component=0 for a full check (slow: G95 has a 33.5 MB component).
    Skipped components are reported explicitly; never silently dropped.
    """
    results = []
    for name, sha, cipher, iv in oracle["all_components"]:
        if max_component and len(cipher) > max_component:
            results.append({"name": name, "bytes": len(cipher), "skipped": True})
            continue
        ok = check_key(key, cipher, iv, sha)
        results.append({"name": name, "bytes": len(cipher), "ok": ok})
        if not ok:
            break
    checked = [r for r in results if not r.get("skipped")]
    return {"key": key.hex(), "checked": len(checked),
            "skipped": sum(1 for r in results if r.get("skipped")),
            "total": len(oracle["all_components"]),
            "all_ok": bool(checked) and all(r["ok"] for r in checked),
            "details": results}


def scan(dump: bytes, oracle: dict, hint: int, window: int, stride: int,
         base_address: int | None = None,
         max_component: int = DEFAULT_MAX_COMPONENT) -> dict:
    lo = max(0, hint - window)
    hi = min(len(dump) - 16, hint + window)
    tested = 0
    t0 = time.time()
    for off in range(lo, hi + 1, stride):
        key = dump[off:off + 16]
        tested += 1
        if check_key(key, oracle["cipher"], oracle["iv"], oracle["sha256"]):
            result = confirm_key(key, oracle, max_component)
            result.update({
                "found": True,
                "oracle": oracle["name"],
                "file_offset": off, "offset_hex": hex(off),
                "service_address": (hex(base_address + off)
                                    if base_address is not None else None),
                "candidates_tested": tested,
                "elapsed_seconds": round(time.time() - t0, 2),
            })
            return result
    return {"found": False, "oracle": oracle["name"],
            "candidates_tested": tested,
            "elapsed_seconds": round(time.time() - t0, 2),
            "range": [hex(lo), hex(hi)], "stride": stride}


def build_synthetic_dump(key: bytes, hint: int, size: int | None = None,
                         seed: int = 0x5A) -> bytes:
    """Deterministic pseudo-random dump with `key` planted at `hint`.

    Used by the self-test to prove the scanner finds a real key in a
    realistically noisy RAM image. Defaults to a dump large enough to hold
    the hint offset (the GX9 hint is ~9.44 MB, not 1 MiB).
    """
    if size is None:
        size = hint + 0x1000
    if size < hint + 16:
        raise ValueError("hint outside synthetic dump")
    buf = bytearray(random.Random(seed).randbytes(size))
    buf[hint:hint + 16] = key
    return bytes(buf)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--firmware", required=True, help="official .bin UPD image")
    ap.add_argument("--dump", help="captured camera RAM image (binary)")
    ap.add_argument("--key-at", help="verify the 16 bytes at this file offset (hex ok)")
    ap.add_argument("--known-key", help="verify an explicit 32-hex-digit key")
    ap.add_argument("--hint-offset", default=hex(DEFAULT_HINT))
    ap.add_argument("--window", default=hex(DEFAULT_WINDOW))
    ap.add_argument("--stride", type=int, default=DEFAULT_STRIDE)
    ap.add_argument("--full", action="store_true",
                    help="scan the whole dump (slow in pure Python)")
    ap.add_argument("--base-address", help="service base for offset->address (hex)")
    ap.add_argument("--component", help="override the oracle component name")
    ap.add_argument("--max-component", default=hex(DEFAULT_MAX_COMPONENT),
                    help="skip components larger than this; 0 = decode all")
    ap.add_argument("--json-out")
    args = ap.parse_args()

    num = lambda s: int(s, 0)
    oracle = load_oracle(args.firmware, args.component)
    print(f"oracle: {oracle['model']} / {oracle['name']} "
          f"({len(oracle['cipher'])} bytes), "
          f"{len(oracle['all_components'])} encrypted components")

    result = None
    if args.known_key:
        key = bytes.fromhex(args.known_key)
        result = confirm_key(key, oracle, num(args.max_component))
        result["found"] = result["all_ok"]
    elif args.key_at:
        if not args.dump:
            ap.error("--key-at requires --dump")
        off = num(args.key_at)
        dump = open(args.dump, "rb").read()
        key = dump[off:off + 16]
        result = confirm_key(key, oracle, num(args.max_component))
        result.update({"found": result["all_ok"], "file_offset": off,
                       "offset_hex": hex(off)})
    elif args.dump:
        dump = open(args.dump, "rb").read()
        hint = num(args.hint_offset)
        window = len(dump) if args.full else num(args.window)
        base = num(args.base_address) if args.base_address else None
        print(f"scanning {len(dump):,} bytes around {hex(hint)} "
              f"(window {hex(window)}, stride {args.stride}) ...")
        result = scan(dump, oracle, hint, window, args.stride, base,
                      num(args.max_component))
    else:
        ap.error("provide --known-key, --key-at, or --dump")

    print(json.dumps({k: v for k, v in result.items() if k != "details"},
                     indent=2, ensure_ascii=False))
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(result, f, indent=2, ensure_ascii=False)
        print("wrote", args.json_out)


if __name__ == "__main__":
    main()
