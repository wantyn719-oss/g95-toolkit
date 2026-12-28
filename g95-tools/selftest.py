#!/usr/bin/env python3
"""One-shot offline self-test for the whole G95 research toolchain.

No camera, no USB, no network. Every assertion runs against either the
official firmware images or published known-answer vectors.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import g95_keyscan as ks                    # noqa: E402
import g95_service as svc                   # noqa: E402
import lumix_aes5 as aes                    # noqa: E402
import lumix_upd as upd                     # noqa: E402

# flwrgirl/lumix-g9-firmware tools/decode_g9_v27.py (MIT) -- public G9 key.
G9_KEY = bytes.fromhex("e30b70e1bdc61dacc7057545d85d0b1d")

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_FW = os.path.join(HERE, "..", "firmware", "extracted")


def run(g95_path: str, g9_path: str) -> dict:
    report = {"usb_enabled": svc.USB_ENABLED, "allow_writes": svc.ALLOW_WRITES}

    # 1. Cipher: published FIPS-197 (10-round) and Panasonic (5-round) vectors.
    report["aes_vectors"] = aes.selftest()

    # 2. Container parsing against both real official images.
    for label, path in (("g95", g95_path), ("g9", g9_path)):
        data = open(path, "rb").read()
        parsed = upd.parse(data)
        clear = upd.verify_clear(data, parsed)
        report[label] = {
            "model": parsed["model"],
            "image_bytes": parsed["image_bytes"],
            "image_sha256": parsed["image_sha256"],
            "outer_crc32_ok": parsed["outer_crc32_ok"],
            "component_count": parsed["component_count"],
            "encrypted_count": len(upd.encrypted(parsed)),
            "oracle": upd.oracle_component(parsed)["name"],
            "clear_components_verified": clear["checked"],
            "clear_all_ok": clear["all_ok"],
        }

    # 3. End-to-end: the public G9 key must decode the real G9 oracle component
    #    to its directory SHA-256, and every other small encrypted component too.
    g9 = ks.load_oracle(g9_path)
    hit = ks.check_key(G9_KEY, g9["cipher"], g9["iv"], g9["sha256"])
    confirmed = ks.confirm_key(G9_KEY, g9, max_component=65536)
    report["g9_end_to_end"] = {
        "key": G9_KEY.hex(),
        "oracle": g9["name"],
        "oracle_sha256_match": hit,
        "small_components_checked": confirmed["checked"],
        "large_components_skipped": confirmed["skipped"],
        "all_checked_ok": confirmed["all_ok"],
    }

    # 4. Scanner: plant the real key at the GX9-analogue offset in a noisy
    #    synthetic RAM dump and make sure the scanner recovers it.
    dump = ks.build_synthetic_dump(G9_KEY, ks.DEFAULT_HINT)
    found = ks.scan(dump, g9, ks.DEFAULT_HINT, window=0x100, stride=4,
                    max_component=4096)
    report["key_scanner"] = {
        "synthetic_dump_bytes": len(dump),
        "planted_at": hex(ks.DEFAULT_HINT),
        "found": found.get("found", False),
        "recovered_key": found.get("key"),
        "recovered_at": found.get("offset_hex"),
        "candidates_tested": found.get("candidates_tested"),
        "key_matches": found.get("key") == G9_KEY.hex(),
    }

    # 5. Protocol frame layer and safety gates.
    report["service_frame_layer"] = svc.selftest()

    # 6. Codec round-trip: real G95 encrypted components must survive a
    #    decode -> encode cycle back to the exact official ciphertext.
    g95_data = open(g95_path, "rb").read()
    g95_parsed = upd.parse(g95_data)
    with open(os.path.join(HERE, "g95_key.txt"), encoding="utf-8") as f:
        g95_key = bytes.fromhex(f.read().strip())
    rt = []
    for c in sorted(upd.encrypted(g95_parsed), key=lambda x: x["size"])[:4]:
        cipher = g95_data[c["offset"]:c["offset"] + c["size"]]
        iv = bytes.fromhex(c["iv"])
        plain = aes.decode_cbc(cipher, iv, g95_key)
        rt.append({
            "name": c["name"],
            "plaintext_sha256_ok":
                hashlib.sha256(plain).hexdigest() == c["plaintext_sha256"],
            "reencrypt_identical": aes.encode_cbc(plain, iv, g95_key) == cipher,
        })
    report["codec_roundtrip"] = {
        "checked": len(rt),
        "all_ok": all(x["plaintext_sha256_ok"] and x["reencrypt_identical"]
                      for x in rt),
        "details": rt,
    }

    checks = [
        report["aes_vectors"]["all_ok"],
        report["g95"]["outer_crc32_ok"],
        report["g95"]["clear_all_ok"],
        report["g95"]["component_count"] == 38,
        report["g95"]["encrypted_count"] == 29,
        report["g9"]["outer_crc32_ok"],
        report["g9"]["clear_all_ok"],
        report["g9_end_to_end"]["oracle_sha256_match"],
        report["g9_end_to_end"]["all_checked_ok"],
        report["key_scanner"]["found"],
        report["key_scanner"]["key_matches"],
        report["service_frame_layer"]["all_ok"],
        report["codec_roundtrip"]["all_ok"],
        svc.USB_ENABLED is False,
        svc.ALLOW_WRITES is False,
    ]
    report["all_ok"] = all(checks)
    report["checks_passed"] = sum(1 for c in checks if c)
    report["checks_total"] = len(checks)
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--g95", default=os.path.join(DEFAULT_FW, "G95__V12.bin"))
    ap.add_argument("--g9", default=os.path.join(DEFAULT_FW, "G9___V27.bin"))
    ap.add_argument("--json-out")
    args = ap.parse_args()
    report = run(args.g95, args.g9)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2, ensure_ascii=False)
        print("wrote", args.json_out)
    sys.exit(0 if report["all_ok"] else 1)


if __name__ == "__main__":
    main()
