#!/usr/bin/env python3
"""One service-mode session: dump a RAM range (READ-ONLY), then scan for the key.

Re-run after each physical power-cycle, passing the printed NEXT_START as
--start. The camera is never written to: only 0x5c block reads are issued,
with CMD_DELAY pacing between commands.

  python g95_hunt.py --start 0x84700000 --blocks 200 \
      --out dump.bin --firmware G95__V12.bin
  python g95_hunt.py --scan-only --start 0x84700000 \
      --out dump.bin --firmware G95__V12.bin
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import g95_native as n                                           # noqa: E402
import g95_keyscan as ks                                        # noqa: E402
import g95_keyscan_fast as fast                                 # noqa: E402

BLOCK = 1024


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--start", default="0x84700000",
                    help="service address of the first block (hex)")
    ap.add_argument("--blocks", type=int, default=200,
                    help="how many 1 KiB blocks to read this session")
    ap.add_argument("--out", required=True, help="dump output path")
    ap.add_argument("--firmware", required=True, help="official G95 UPD .bin")
    ap.add_argument("--scan-only", action="store_true",
                    help="skip USB, just scan an existing dump")
    ap.add_argument("--batch", type=int, default=1024,
                    help="candidate keys per numpy batch")
    a = ap.parse_args()

    base = int(a.start, 0)
    if a.scan_only:
        buf = open(a.out, "rb").read()
        print("scan-only: %d bytes from %s" % (len(buf), a.out))
    else:
        try:
            c = n.Native(enable=True)
        except Exception as exc:
            print("CANNOT OPEN DEVICE: %s: %s" % (type(exc).__name__, exc))
            print("-> re-enter service mode (DISP+AF/AE LOCK); driver is already bound")
            return 2
        buf = bytearray()
        ok = 0
        t0 = time.time()
        for i in range(a.blocks):
            addr = base + i * BLOCK
            try:
                b = c.read_block(addr)
                if len(b) != BLOCK:
                    raise RuntimeError("short block %d" % len(b))
                buf += b
                ok += 1
            except Exception as exc:
                print("FAILED at read #%d  addr %#x : %s: %s" %
                      (i + 1, addr, type(exc).__name__, exc))
                break
        open(a.out, "wb").write(buf)
        print("successful reads : %d / %d  (CMD_DELAY=%.2fs)" %
              (ok, a.blocks, n.CMD_DELAY))
        print("elapsed          : %.1f s" % (time.time() - t0))
        print("saved            : %s  (%d bytes)" % (a.out, len(buf)))
        print("sha256           : %s" % hashlib.sha256(buf).hexdigest())
        print("NEXT_START       : %#x" % (base + ok * BLOCK))
        if ok == 0:
            print("-> dispatcher stalled; physical battery pull (5 s) required")
            return 3

    oracle = ks.load_oracle(a.firmware)
    print("scanning %d bytes stride=1 batch=%d oracle=%s (%d B) ..." %
          (len(buf), a.batch, oracle["name"], len(oracle["cipher"])))
    hits = fast.scan_buffer(bytes(buf), oracle, stride=1,
                            batch=a.batch, base=base)
    print(json.dumps(hits, indent=2, ensure_ascii=False))
    if hits:
        key = bytes.fromhex(hits[0]["key"])
        print("KEY FOUND:", hits[0]["key"], "at", hits[0]["address"])
        result = ks.confirm_key(key, oracle, max_component=65536)
        print("confirm:", json.dumps(
            {k: v for k, v in result.items() if k != "details"},
            indent=2, ensure_ascii=False))
        return 0
    print("no key in this range")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
