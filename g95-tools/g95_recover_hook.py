#!/usr/bin/env python3
"""Recover the camera from probe9's broken prologue hook (RAM-only, reversible).

PROBLEM
  probe9 replaced the FIRST instruction of fs_write/read (0x42E8490) with
  `bl recorder`. That `bl` overwrites LR, destroying the caller's return
  address, so every fs call returns into the middle of the function and hangs.
  Because the official update flow itself reads the card, the playback-key
  rescue cannot run: it hangs on its own first file read.

  The hook is in FLASH (probe9 image), so every cold boot restores it. But the
  CPU executes the RAM copy, and a normal power cycle on this camera does NOT
  reload the program image (dram self-refresh; proven earlier: a sentinel word
  at 0x847C0100 survived two normal power cycles). So patching the RAM copy
  back to the original instruction fixes the running image, and the patch
  survives a NORMAL power off/on.

WHAT THIS DOES
  Runtime address 0x84168490 (= 0x83E80000 + program offset 0x2E8490):
      57 f2 b6 f7  (probe9: bl recorder)   ->   2d e9 f0 4f  (stock push.w)
  Two halfword writes via service op 0x9C, read-back verified.
  Nothing else is touched. Battery pull restores the flash image (hook returns),
  so AFTER this patch do a NORMAL power off/on, not a battery pull.

SEQUENCE
  1. camera in service mode, run: python g95_recover_hook.py apply
  2. unplug USB, NORMAL power off, NORMAL power on   (no battery pull)
  3. press playback -> official MC381.upd on the card should now be read and
     the update prompt appears -> confirm -> camera reflashes official
"""
from __future__ import annotations

import argparse
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g95_native as native                                       # noqa: E402
import g95_policy_probe as probe                                  # noqa: E402

TARGET_RT = 0x84168490            # runtime address of fs_write/read prologue
BROKEN = bytes.fromhex("57f2b6f7")   # probe9 hook: bl 0x847C0400
STOCK = bytes.fromhex("2de9f04f")    # push.w {r4,r5,r6,r7,r8,sb,sl,fp,lr}

CONTROL_ADDR = 0x80208000
EXPECT_CONTROL = 0x2BFE

ALLOWED = frozenset({TARGET_RT, TARGET_RT + 2})


def raw_write(n, addr: int, value: int) -> None:
    if addr not in ALLOWED:
        raise PermissionError(f"{addr:#x} not whitelisted")
    r = probe.cmd(n, 0x9C, struct.pack("<IH", addr, value))
    if r[3] != 0x01 or any(r[4:14]):
        raise RuntimeError(f"0x9C rejected at {addr:#x}={value:#06x}: {r.hex()}")
    back = probe.read_halfword(n, addr)
    if back != value:
        raise RuntimeError(f"read-back mismatch {addr:#x}: "
                           f"wrote {value:#06x} got {back:#06x}")


def read_hook(n) -> bytes:
    blk = n.read_block(TARGET_RT & ~0x3FF)
    off = TARGET_RT & 0x3FF
    return blk[off:off + 4]


def do_check(n) -> None:
    c = probe.read_halfword(n, CONTROL_ADDR)
    cur = read_hook(n)
    print(f"control point : {c:#06x} (expect {EXPECT_CONTROL:#06x})")
    print(f"hook {TARGET_RT:#x} : {cur.hex(' ')}")
    if cur == BROKEN:
        print("  -> probe9's broken hook is present (this is what hangs playback)")
    elif cur == STOCK:
        print("  -> stock instruction (already repaired)")
    else:
        print("  -> UNEXPECTED bytes; do not write")


def do_apply(n) -> None:
    c = probe.read_halfword(n, CONTROL_ADDR)
    if c != EXPECT_CONTROL:
        raise SystemExit(f"control {c:#06x} != {EXPECT_CONTROL:#06x}; refusing")
    cur = read_hook(n)
    if cur == STOCK:
        print("already stock - nothing to do")
        return
    if cur != BROKEN:
        raise SystemExit(f"target is neither probe9's hook nor stock: "
                         f"{cur.hex(' ')} - refusing to touch it")

    for i, hw in enumerate(struct.unpack("<HH", STOCK)):
        raw_write(n, TARGET_RT + i * 2, hw)
        print(f"wrote {TARGET_RT + i*2:#x} = {hw:#06x} (verified)")

    now = read_hook(n)
    c2 = probe.read_halfword(n, CONTROL_ADDR)
    print(f"\nhook now : {now.hex(' ')}  ({'stock ✓' if now == STOCK else 'MISMATCH'})")
    print(f"control  : {c2:#06x}")
    if now != STOCK or c2 != EXPECT_CONTROL:
        raise SystemExit("repair failed; do NOT power cycle, rerun apply")
    print()
    print("REPAIRED (RAM only). Next:")
    print("  1. unplug USB")
    print("  2. NORMAL power off, NORMAL power on   <- do NOT pull the battery,")
    print("     a battery pull reloads the flash image and the broken hook returns")
    print("  3. press playback -> the official MC381.upd should be read now")
    print("     -> confirm the update -> camera reflashes official firmware")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=("check", "apply"))
    args = ap.parse_args()
    n = native.Native(enable=True)
    {"check": do_check, "apply": do_apply}[args.action](n)


if __name__ == "__main__":
    main()
