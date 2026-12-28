#!/usr/bin/env python3
"""numpy-vectorised batch key scanner for G95 RAM dumps (offline, no USB).

For every 16-byte window in a dump, decode the smallest encrypted UPD
component (eep_act_a, 2048 B) with the 5-round AES-128-CBC codec and
compare the plaintext SHA-256 against the official directory digest.

All candidate keys AND all cipher blocks are decoded in one 3-D numpy
array (K keys x B blocks x 16 bytes), so a batch costs a handful of numpy
calls instead of one loop per key. This makes a full 9.4 MB program dump
scannable in reasonable time.

Usage:
  python g95_keyscan_fast.py --selftest
  python g95_keyscan_fast.py --dump FILE --firmware G95__V12.bin \
      --base 0x84700000 [--stride 1] [--batch 1024]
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


def _gmul(a: int, b: int) -> int:
    v = 0
    for _ in range(8):
        if b & 1:
            v ^= a
        a = ((a << 1) ^ (0x11B if a & 128 else 0)) & 0xFF
        b >>= 1
    return v


def _rot(a: int, n: int) -> int:
    return ((a << n) | (a >> (8 - n))) & 0xFF


def _sbox_entry(a: int) -> int:
    inv = 1 if a else 0
    for _ in range(254):
        inv = _gmul(inv, a)
    return inv ^ _rot(inv, 1) ^ _rot(inv, 2) ^ _rot(inv, 3) ^ _rot(inv, 4) ^ 0x63


SBOX = np.array([_sbox_entry(a) for a in range(256)], dtype=np.uint8)
INV = np.argsort(SBOX).astype(np.uint8)
MUL = {n: np.array([_gmul(a, n) for a in range(256)], dtype=np.uint8)
       for n in (9, 11, 13, 14)}
SHIFT = np.array([(i + 16 - 4 * (i % 4)) % 16 for i in range(16)])
SBOX_PY = SBOX.tolist()


def expand_one(key: bytes) -> np.ndarray:
    """5-round AES-128 key schedule -> (6, 16) uint8."""
    out = bytearray(96)
    out[:16] = key
    rc = 1
    for p in range(16, 96, 4):
        t = bytearray(out[p - 4:p])
        if p % 16 == 0:
            t = bytearray(SBOX_PY[t[(i + 1) % 4]] for i in range(4))
            t[0] ^= rc
            rc = _gmul(rc, 2)
        for i in range(4):
            out[p + i] = out[p - 16 + i] ^ t[i]
    return np.frombuffer(bytes(out), dtype=np.uint8).reshape(6, 16)


def batch_decode(cipher: bytes, iv: bytes, keys: np.ndarray) -> np.ndarray:
    """Decode `cipher` under every key in `keys` (K,16). Returns (K, len) uint8.

    Fully vectorised over keys and blocks: (K, B, 16) state arrays.
    """
    K = keys.shape[0]
    rks = np.stack([expand_one(bytes(k)) for k in keys])         # (K,6,16)
    blocks = np.frombuffer(cipher, dtype=np.uint8).reshape(1, -1, 16)
    B = blocks.shape[1]
    prev = np.vstack((np.frombuffer(iv, dtype=np.uint8),
                      blocks.reshape(-1, 16)[:-1])).reshape(1, B, 16)
    state = np.broadcast_to(blocks, (K, B, 16)).copy() ^ rks[:, 5, :][:, None, :]
    for r in range(4, -1, -1):
        temp = INV[state[:, :, SHIFT]] ^ rks[:, r, :][:, None, :]
        if r == 0:
            state = temp
        else:
            cols = temp.reshape(K, B, 4, 4)
            state = (MUL[14][cols]
                     ^ MUL[11][np.roll(cols, -1, axis=3)]
                     ^ MUL[13][np.roll(cols, -2, axis=3)]
                     ^ MUL[9][np.roll(cols, -3, axis=3)]).reshape(K, B, 16)
    return (state ^ prev).reshape(K, -1)


def scan_buffer(buf: bytes, oracle: dict, *, stride: int = 1,
                batch: int = 1024, base: int = 0, progress: bool = True) -> list[dict]:
    """Scan every 16-byte window; return hits with absolute addresses."""
    cipher, iv = oracle["cipher"], oracle["iv"]
    want = bytes.fromhex(oracle["sha256"])
    if len(buf) < 16:
        return []
    windows = np.lib.stride_tricks.sliding_window_view(
        np.frombuffer(buf, dtype=np.uint8), 16)[::stride]
    hits = []
    total = windows.shape[0]
    for start in range(0, total, batch):
        keys = np.ascontiguousarray(windows[start:start + batch])
        plains = batch_decode(cipher, iv, keys)
        for i in range(plains.shape[0]):
            if hashlib.sha256(plains[i].tobytes()).digest() == want:
                off = (start + i) * stride
                hits.append({"address": hex(base + off),
                             "file_offset": off,
                             "key": keys[i].tobytes().hex()})
        if progress and (start // batch) % 25 == 0:
            print("  scanned %d / %d candidates" % (start, total),
                  file=sys.stderr, flush=True)
        if hits:
            break
    return hits


def selftest() -> dict:
    """Plant the real public G9 key in noise; the scanner must find it."""
    import random
    g9 = ks.load_oracle(os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "firmware", "extracted", "G9___V27.bin"))
    key = bytes.fromhex("e30b70e1bdc61dacc7057545d85d0b1d")
    buf = bytearray(random.Random(7).randbytes(8192))
    at = 4321
    buf[at:at + 16] = key
    hits1 = scan_buffer(bytes(buf), g9, stride=1, batch=256,
                        base=0x1000, progress=False)
    ok = bool(hits1 and hits1[0]["key"] == key.hex()
              and hits1[0]["file_offset"] == at)
    return {"all_ok": ok, "planted_at": at, "stride1_hits": hits1}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--dump", help="binary RAM dump file to scan")
    ap.add_argument("--firmware", help="official G95 .bin UPD image")
    ap.add_argument("--base", default="0x0", help="service address of dump byte 0")
    ap.add_argument("--stride", type=int, default=1)
    ap.add_argument("--batch", type=int, default=1024)
    args = ap.parse_args()

    if args.selftest:
        print(json.dumps(selftest(), indent=2, ensure_ascii=False))
        return
    if not args.dump or not args.firmware:
        ap.error("--dump and --firmware are required (or use --selftest)")

    buf = open(args.dump, "rb").read()
    oracle = ks.load_oracle(args.firmware)
    base = int(args.base, 0)
    print("scanning %d bytes, stride=%d, batch=%d, oracle=%s (%d B)" %
          (len(buf), args.stride, args.batch, oracle["name"], len(oracle["cipher"])))
    hits = scan_buffer(buf, oracle, stride=args.stride,
                       batch=args.batch, base=base)
    print(json.dumps(hits, indent=2, ensure_ascii=False))
    if hits:
        print("KEY FOUND -- now run confirm_key() from g95_keyscan.py")


if __name__ == "__main__":
    main()
