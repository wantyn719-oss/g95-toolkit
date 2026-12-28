#!/usr/bin/env python3
"""Read back the Stage-1 probe magic word over service USB (read-only).

Run after the probe image has been flashed and the camera is back in service
mode. It reads two halfwords at 0x847C0100 and reassembles the 32-bit magic
0x47393550 ("G95P") that the stub writes during boot.

This script never writes to the camera.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g95_native as native                                       # noqa: E402
import g95_policy_probe as probe                                  # noqa: E402

MAGIC_ADDR = 0x847C0100
MAGIC = 0x47393550


def main() -> None:
    n = native.Native(enable=True)
    control = probe.read_halfword(n, probe.CONTROL_ADDR)
    lo = probe.read_halfword(n, MAGIC_ADDR)
    hi = probe.read_halfword(n, MAGIC_ADDR + 2)
    got = lo | (hi << 16)
    print(f"control            = {control:#06x} "
          f"({'OK' if control == probe.EXPECT_CONTROL else 'WARN'})")
    print(f"magic @ {MAGIC_ADDR:#x} = {got:#010x}")
    print("PROBE RAN OK" if got == MAGIC else "MAGIC NOT FOUND")


if __name__ == "__main__":
    main()
