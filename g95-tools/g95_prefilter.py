#!/usr/bin/env python3
"""Deterministic fast key prefilter using the KNOWN eep_act_a plaintext.

Verified fact: the G95 and G9 UPD directories record the SAME plaintext
SHA-256 for eep_act_a (59aa79d1...). So the plaintext is identical across the
two bodies and can be recovered offline with the public G9 key. Only the
per-model AES key and the per-component IV differ.

Therefore, for any candidate key k, decoding just the FIRST 16-byte cipher
block and comparing against the known plaintext prefix is a decisive test:
  P0 = AES5_dec(C0, k) XOR IV
  P0 == known_plain[:16]
A wrong key matching all 16 bytes has probability 2^-128. Every hit is then
confirmed with the full 2048-byte SHA-256 oracle.

Usage:
  python g95_prefilter.py --dump program_full.bin --base 0x83E80000
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np                                               # noqa: E402
import g95_keyscan as ks                                         # noqa: E402
import lumix_aes5 as aes                                        # noqa: E402
import g95_keyscan_fast as fast                                 # noqa: E402

G9_KEY = bytes.fromhex("e30b70e1bdc61dacc7057545d85d0b1d")
FW = r"C:/g95/firmware/extracted"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dump", required=True)
    ap.add_argument("--base", default="0x83E80000")
    ap.add_argument("--batch", type=int, default=4096)
    args = ap.parse_args()

    g95 = ks.load_oracle(os.path.join(FW, "G95__V12.bin"))
    g9 = ks.load_oracle(os.path.join(FW, "G9___V27.bin"))
    known = aes.decode_cbc(g9["cipher"], g9["iv"], G9_KEY)
    if hashlib.sha256(known).hexdigest() != g95["sha256"]:
        raise SystemExit("FATAL: G95 plaintext SHA differs from G9 -- assumption broken")
    expect = np.frombuffer(known[:16], dtype=np.uint8)
    print("known eep_act_a plaintext prefix :", known[:16].hex())
    print("G95 oracle SHA verified identical to G9 : True")

    buf = open(args.dump, "rb").read()
    base = int(args.base, 0)
    windows = np.lib.stride_tricks.sliding_window_view(
        np.frombuffer(buf, dtype=np.uint8), 16)
    total = windows.shape[0]
    print("scanning %d bytes / %d candidate keys, batch=%d" %
          (len(buf), total, args.batch))

    first_block = g95["cipher"][:16]
    hits = []
    for start in range(0, total, args.batch):
        keys = np.ascontiguousarray(windows[start:start + args.batch])
        plains = fast.batch_decode(first_block, g95["iv"], keys)   # (K,16)
        mask = np.all(plains == expect, axis=1)
        for i in np.flatnonzero(mask):
            key = keys[i].tobytes()
            ok = ks.check_key(key, g95["cipher"], g95["iv"], g95["sha256"])
            hits.append({"file_offset": int(start + i),
                         "address": hex(base + start + i),
                         "key": key.hex(),
                         "full_sha_verified": ok})
        if (start // args.batch) % 200 == 0:
            print("  %d / %d" % (start, total), file=sys.stderr, flush=True)
        if any(h["full_sha_verified"] for h in hits):
            break

    print(json.dumps(hits, indent=2, ensure_ascii=False))
    if hits and any(h["full_sha_verified"] for h in hits):
        print("KEY FOUND:", hits[0]["key"])
    else:
        print("no key in this dump")


if __name__ == "__main__":
    main()
