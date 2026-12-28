#!/usr/bin/env python3
"""Write a payload block into RAM through the service USB (no flashing).

WHY THIS EXISTS
  Iterating by flashing a 103 MB image costs ~10 minutes per try. But the
  probe11/15 loader already does: write MAGIC1 -> call the firmware cache
  refresh (0x43C285E) -> jump to the payload slot at physical 0x847C0800.
  That means the payload can be replaced in RAM with ordinary 0x9C halfword
  writes and the next key press will run it — with caches flushed by the
  loader itself.

  This is the same idea as NOVA's `live/nova.py load`: the in-flash loader is
  a fixed "bridge", and development payloads are uploaded over USB.

SAFETY
  * Only the payload window is written: 0x847C0800 .. 0x847C0A40 (0x240 B,
    covering code + path + buffer).
  * Every halfword is read back after writing; the whole block is re-read with
    0x5C and SHA-256 compared against the source.
  * If anything goes wrong, a battery pull reloads the flash image (which
    still contains the last flashed payload), so the camera is never left with
    a corrupt payload.

USAGE (camera in service mode, USB connected)
  python g95_ram_payload.py write --image archive/probes/probe16/G95__V13.bin \
      --offset 0x940800 --size 0x240
  python g95_ram_payload.py verify --image ... --offset ... --size ...

  Then: unplug USB -> press any key (loader runs the RAM payload) ->
  power off -> service mode -> USB -> read the result slots.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g95_native as native                                       # noqa: E402
import g95_policy_probe as probe                                  # noqa: E402

PHYS_BASE = 0x83E80000
CONTROL_ADDR = 0x80208000
EXPECT_CONTROL = 0x2BFE


def raw_write(n, addr: int, value: int) -> None:
    r = probe.cmd(n, 0x9C, struct.pack("<IH", addr, value))
    if r[3] != 0x01 or any(r[4:14]):
        raise RuntimeError(f"0x9C rejected at {addr:#x}={value:#06x}: {r.hex()}")
    back = probe.read_halfword(n, addr)
    if back != value:
        raise RuntimeError(f"read-back mismatch {addr:#x}: "
                           f"wrote {value:#06x} got {back:#06x}")


def read_window(n, addr: int, size: int) -> bytes:
    out = bytearray()
    a = addr
    while len(out) < size:
        blk = n.read_block(a & ~0x3FF)
        off = a & 0x3FF
        take = min(0x400 - off, size - len(out))
        out += blk[off:off + take]
        a += take
    return bytes(out)


def extract(image: str, offset: int, size: int) -> bytes:
    """Payload bytes from the decrypted program inside the built image."""
    import lumix_aes5 as aes
    import lumix_upd as upd
    img = open(image, "rb").read()
    rep = upd.parse(img)
    pc = next(c for c in rep["components"] if c["name"] == "program")
    key = bytes.fromhex(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                          "g95_key.txt"), encoding="utf-8").read().strip())
    plain = aes.decode_cbc(img[pc["offset"]:pc["offset"] + pc["size"]],
                           bytes.fromhex(pc["iv"]), key)
    return plain[offset:offset + size]


def do_write(n, image: str, offset: int, size: int) -> None:
    c = probe.read_halfword(n, CONTROL_ADDR)
    print(f"control point : {c:#06x}")
    if c != EXPECT_CONTROL:
        raise SystemExit(f"control {c:#06x} != {EXPECT_CONTROL:#06x}; refusing")

    payload = extract(image, offset, size)
    addr = PHYS_BASE + offset
    print(f"payload       : {len(payload)} B  sha256={hashlib.sha256(payload).hexdigest()[:16]}")
    print(f"target RAM    : {addr:#x} .. {addr + size:#x}")

    before = read_window(n, addr, size)
    print(f"before        : sha256={hashlib.sha256(before).hexdigest()[:16]}")

    for i in range(0, size, 2):
        hw = struct.unpack_from("<H", payload, i)[0]
        raw_write(n, addr + i, hw)
        if (i // 2) % 64 == 0:
            print(f"  {i:#06x}/{size:#06x}", flush=True)

    after = read_window(n, addr, size)
    ok = after == payload
    print(f"after         : sha256={hashlib.sha256(after).hexdigest()[:16]}")
    print(f"match         : {'YES' if ok else 'NO'}")
    c2 = probe.read_halfword(n, CONTROL_ADDR)
    print(f"control point : {c2:#06x}")
    if not ok or c2 != EXPECT_CONTROL:
        raise SystemExit("PAYLOAD WRITE FAILED; do NOT press any key, power-cycle instead")
    print()
    print("RAM PAYLOAD READY. Next:")
    print("  1. unplug USB")
    print("  2. press any key  (the in-flash loader runs the RAM payload)")
    print("  3. power off, then enter service mode, USB -> PC")
    print("  4. read the result slots")


def do_verify(n, image: str, offset: int, size: int) -> None:
    payload = extract(image, offset, size)
    addr = PHYS_BASE + offset
    now = read_window(n, addr, size)
    print(f"payload sha : {hashlib.sha256(payload).hexdigest()[:16]}")
    print(f"ram sha     : {hashlib.sha256(now).hexdigest()[:16]}")
    print("match       :", "YES" if now == payload else "NO")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=("write", "verify"))
    ap.add_argument("--image", required=True)
    ap.add_argument("--offset", default="0x940800")
    ap.add_argument("--size", default="0x240")
    args = ap.parse_args()
    n = native.Native(enable=True)
    offset, size = int(args.offset, 0), int(args.size, 0)
    {"write": do_write, "verify": do_verify}[args.action](n, args.image, offset, size)


if __name__ == "__main__":
    main()
