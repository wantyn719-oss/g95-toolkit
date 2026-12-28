#!/usr/bin/env python3
"""Verify the v3 min-probe on hardware (READ-ONLY).

Reads three locations after the v3 probe was flashed and the camera re-entered
service mode:
  * 0x847C0100           - the magic WRITE target of the stub (0x47393550 if
                           the stub actually RAN -> hook site reached)
  * 0x847C0000 + 0x18/0x1C - the stub's literal pool (jump target + magic);
                           present => the stub bytes are in the program RAM
                           image at all
  * 0x8412A320           - the hooked BL (should be 97 f2 6e f6 instead of
                           stock ff f7 75 fa); proves the patched program
                           was what got flashed

No writes, no USB commands that change anything. One connection, three reads.
"""
from __future__ import annotations

import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g95_native as native                                       # noqa: E402

STUB_RAM = 0x847C0000          # program offset 0x940000 -> uncached RAM
MAGIC_WRITE = 0x847C0100       # where the stub writes 0x47393550
HOOK_RAM = 0x84128320          # program offset 0x2A8320 -> uncached RAM
MAGIC = 0x47393550
JUMP = 0x042A780F
HOOK = bytes.fromhex("97f26ef6")     # bl 0x04940000 (v3)
STOCK_HOOK = bytes.fromhex("fff775fa")


def main() -> None:
    n = native.Native(enable=True)
    found = {}

    blk = n.read_block(STUB_RAM)                      # 1024 bytes
    stub_win = blk[0:0x24]
    pool_jump = int.from_bytes(blk[0x18:0x1C], "little")
    pool_magic = int.from_bytes(blk[0x1C:0x20], "little")
    magic_at = int.from_bytes(blk[0x100:0x104], "little")

    hblk = n.read_block(HOOK_RAM)                      # 1024 bytes @ hook
    hook_bytes = hblk[0:4]

    found["stub_window_first16"] = stub_win[:16].hex(" ")
    found["stub_literal_jump"] = hex(pool_jump)
    found["stub_literal_magic"] = hex(pool_magic)
    found["magic_write_target"] = hex(magic_at)
    found["hook_bytes"] = hook_bytes.hex(" ")

    checks = {
        "stub_loaded_in_ram": pool_jump == JUMP and pool_magic == MAGIC,
        "stub_ran (magic written)": magic_at == MAGIC,
        "hook_bl_installed": hook_bytes == HOOK,
        "hook_not_stock": hook_bytes != STOCK_HOOK,
    }
    found["checks"] = checks
    with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "research", "evidence", "probe3_hardware_check.json"), "w", encoding="utf-8") as f:
        json.dump({"ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                   "reads": found, "checks": checks}, f, indent=2)

    print(f"stub window @0x847C0000 first16 : {found['stub_window_first16']}")
    print(f"stub literal jump  @0x847C0018 : {found['stub_literal_jump']} (want {JUMP:#x})")
    print(f"stub literal magic @0x847C001C : {found['stub_literal_magic']} (want {MAGIC:#x})")
    print(f"magic write target @0x847C0100 : {found['magic_write_target']} (want {MAGIC:#x})")
    print(f"hooked BL @0x8412A320          : {found['hook_bytes']} (want {HOOK.hex()})")
    print()
    for k, v in checks.items():
        print(f"  {k:<34}: {'PASS' if v else 'FAIL'}")


if __name__ == "__main__":
    main()
