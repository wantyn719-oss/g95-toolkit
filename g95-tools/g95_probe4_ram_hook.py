#!/usr/bin/env python3
"""RAM-only hook test for the SECOND SEPENV call site 0x042A832C (no flash).

WHY
  The v3 flash probe hooked 0x042A8320 and the sentinel experiment proved that
  site does NOT execute on a normal boot (sentinel 0x5A95 survived, no magic).
  Disassembly shows 0x042A780E (the SEPENV reader) has exactly TWO call sites:
      0x042A8320  bl 0x042A780E   <- hooked, never taken
      0x042A832C  bl 0x042A780E   <- the path a normal boot actually takes
  Both are reached from a switch; 0x042A831A branches straight to 0x042A832C.

  Also discovered: the sentinel at 0x847C0100 SURVIVED two power cycles, so
  this DRAM is not reloaded at boot -> we can test a hook by patching RAM only.
  Battery pull reverts everything (no flash write at all).

ADDRESS SPACES (important)
  CPU executes at VIRTUAL 0x04000000 + program_offset.
  Service-mode reads/writes use PHYSICAL 0x83E80000 + program_offset.
      virtual 0x042A832C  <-> physical 0x8412832C
      virtual 0x04940000  <-> physical 0x847C0000   (the 96-byte stub)
      virtual 0x04940100  <-> physical 0x847C0100   (magic write target)
  The flashed stub's dest literal is the PHYSICAL form 0x847C0100, which as a
  VIRTUAL address is almost certainly unmapped -> a faulting store. That may
  also explain the v1/v2 failures. We therefore also rewrite the literal to the
  VIRTUAL form 0x04940100 (same physical byte we read back in service mode).

WHAT THIS SCRIPT WRITES (3 halfwords, RAM only, all snapshotted)
  0x8412832C / 0x8412832E   BL 0x042A780E  ->  BL 0x04940000
  0x847C0022                dest literal high half 0x847C -> 0x0494
  Everything is read-back verified; `restore` puts the originals back.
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
from g95_probe3_build import encode_bl, build_stub                 # noqa: E402

PHYS_BASE = 0x83E80000
VIRT_BASE = 0x04000000
DELTA = PHYS_BASE - VIRT_BASE          # 0x7FE80000

HOOK_VA = 0x042A832C
STUB_VA = 0x04940000
MAGIC_VA = 0x04940100                  # virtual form of physical 0x847C0100
MAGIC_PHYS = 0x847C0100
MAGIC = 0x47393550

HOOK_PHYS = HOOK_VA + DELTA            # 0x8412832C
STUB_PHYS = STUB_VA + DELTA            # 0x847C0000
DEST_LIT_PHYS = STUB_PHYS + 0x20       # 0x847C0020 (dest literal)

ALLOWED = frozenset({HOOK_PHYS, HOOK_PHYS + 2, DEST_LIT_PHYS + 2})
CONTROL_ADDR = 0x80208000
EXPECT_CONTROL = 0x2BFE

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "research", "evidence", "probe4_ram_hook.json")


def raw_write(n, addr: int, value: int) -> None:
    if addr not in ALLOWED:
        raise PermissionError(f"{addr:#x} not whitelisted for this test")
    if addr & 1:
        raise ValueError("must be 2-byte aligned")
    r = probe.cmd(n, 0x9C, struct.pack("<IH", addr, value))
    if r[3] != 0x01 or any(r[4:14]):
        raise RuntimeError(f"0x9C rejected at {addr:#x}={value:#06x}: {r.hex()}")
    back = probe.read_halfword(n, addr)
    if back != value:
        raise RuntimeError(f"read-back mismatch {addr:#x}: wrote {value:#06x} got {back:#06x}")


def do_check(n) -> None:
    c = probe.read_halfword(n, CONTROL_ADDR)
    print(f"control point            : {c:#06x} (expect {EXPECT_CONTROL:#06x})")
    hookblk = n.read_block(HOOK_PHYS & ~0x3FF)
    off = HOOK_PHYS & 0x3FF
    cur = hookblk[off:off + 4]
    stubblk = n.read_block(STUB_PHYS)
    dest = int.from_bytes(stubblk[0x20:0x24], "little")
    magic_at = int.from_bytes(stubblk[0x100:0x104], "little")
    want_bl = encode_bl(HOOK_VA, STUB_VA)
    print(f"hook BL @ {HOOK_PHYS:#x}   : {cur.hex(' ')} (stock ff f7 6f fa)")
    print(f"new  BL (bl {STUB_VA:#x}) : {want_bl.hex(' ')}")
    print(f"stub first16 @ {STUB_PHYS:#x}: {stubblk[:16].hex(' ')}")
    print(f"stub dest literal       : {dest:#010x} (physical form; want virtual {MAGIC_VA:#x})")
    print(f"magic slot @ {MAGIC_PHYS:#x}: {magic_at:#010x} (sentinel 0x5a95 if untouched)")
    print()
    print("ready to apply" if cur == bytes.fromhex("fff76ffa") else
          "WARNING: hook site is NOT stock - inspect before applying")


def do_apply(n) -> None:
    c = probe.read_halfword(n, CONTROL_ADDR)
    if c != EXPECT_CONTROL:
        raise SystemExit(f"control point {c:#06x} != {EXPECT_CONTROL:#06x}; refusing")

    hookblk = n.read_block(HOOK_PHYS & ~0x3FF)
    off = HOOK_PHYS & 0x3FF
    cur = hookblk[off:off + 4]
    if cur != bytes.fromhex("fff76ffa"):
        raise SystemExit(f"hook site not stock ({cur.hex(' ')}); refusing")

    stubblk = n.read_block(STUB_PHYS)
    if stubblk[:16] != build_stub()[:16]:
        raise SystemExit("stub bytes not as built; refusing")

    before = {hex(a): probe.read_halfword(n, a) for a in sorted(ALLOWED)}
    new_bl = encode_bl(HOOK_VA, STUB_VA)
    hw = struct.unpack("<HH", new_bl)
    dest_hw = struct.unpack("<HH", struct.pack("<I", MAGIC_VA))
    plan = [(HOOK_PHYS, hw[0]), (HOOK_PHYS + 2, hw[1]), (DEST_LIT_PHYS + 2, dest_hw[1])]

    snap = {"control": hex(c), "before": before,
            "plan": [[hex(a), f"{v:#06x}"] for a, v in plan],
            "ts": time.strftime("%Y-%m-%d %H:%M:%S")}
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(snap, f, indent=2)

    for a, v in plan:
        raw_write(n, a, v)
        print(f"wrote {a:#x} = {v:#06x} (verified)")

    after = {hex(a): probe.read_halfword(n, a) for a in sorted(ALLOWED)}
    c2 = probe.read_halfword(n, CONTROL_ADDR)
    print(f"after = {after}, control = {c2:#06x}")
    if c2 != EXPECT_CONTROL:
        raise SystemExit("control point died; battery-pull to revert")
    print()
    print("RAM HOOK INSTALLED. Now: unplug USB -> NORMAL boot (no key combo)")
    print("-> then power off -> service mode (DISP+AF/AE LOCK) -> USB -> PC")
    print("Revert at any time: battery pull, or `restore`.")


def do_restore(n) -> None:
    with open(OUT, encoding="utf-8") as f:
        snap = json.load(f)
    for a_hex, v in snap["before"].items():
        a = int(a_hex, 16)
        cur = probe.read_halfword(n, a)
        if cur == v:
            print(f"{a:#x} already {v:#06x}")
            continue
        raw_write(n, a, v)
        print(f"restored {a:#x} -> {v:#06x}")
    c = probe.read_halfword(n, CONTROL_ADDR)
    print(f"control = {c:#06x}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action", choices=("check", "apply", "restore"))
    args = ap.parse_args()
    n = native.Native(enable=True)
    {"check": do_check, "apply": do_apply, "restore": do_restore}[args.action](n)


if __name__ == "__main__":
    main()
