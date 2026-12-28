#!/usr/bin/env python3
"""Determine what address the service-mode 0x9C/0x5C ops actually address.

WHY
  Three facts do not fit together:
    * program links at 0x04000000 (triple-checked: 21,415 absolute pointers in
      0x04000000..0x049FFFF5, and the pointer at file 0x168881 is exactly
      0x041D1320 = the "A:\\DCIM\\G_DW.TXT" string).
    * the live page table at 0x83E70000 is a 1:1 identity map, so virtual
      0x04000000 == physical 0x04000000.
    * yet service mode reads program at 0x83E80000 and reads something else
      entirely at 0x04000000, and a 4 KiB scan of 0x00000000..0x90000000 never
      finds the program header.

  Static analysis cannot settle this. The cheapest decisive experiment is a
  WRITE: put a unique marker at one address through the service window, then
  read it back through every candidate window. Whichever windows return the
  marker are aliases of the same memory; whichever do not are different
  memory. That is one write plus a handful of reads, fully reversible.

WHAT IT WRITES
  One 4-byte marker (0xA5C3F00D) at ONE address, chosen by --addr. Nothing
  else. The address must be in the script's whitelist below, which covers
  only places already proven to be blank 0xFF in every dump:
      0x847C0100   program offset 0x940100 via the service window
      0x04940100   the same offset addressed as a virtual address
      0x83F70100   page-table-adjacent scratch
  The script refuses anything else, snapshots the original value first, and
  `restore` puts it back. A power cycle clears it regardless.

USAGE (camera in service mode: dial single-shot, hold DISP + AF/AE LOCK,
power on, USB -> PC)
  python g95_addr_alias_probe.py probe --addr 0x847C0100
  python g95_addr_alias_probe.py restore --addr 0x847C0100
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

MARKER = 0xA5C3F00D
CONTROL_ADDR = 0x80208000
EXPECT_CONTROL = 0x2BFE

# Only addresses that were blank 0xFF in every dump we have.
ALLOWED = {
    0x847C0100: "program offset 0x940100 via the service window",
    0x04940100: "the same offset addressed as a virtual address",
    0x83F70100: "page-table-adjacent scratch",
}

# Windows to read the marker back through.
READ_WINDOWS = [
    0x847C0100, 0x84940100, 0x04940100, 0x83E80100,
    0x84000100, 0x83F70100, 0x047C0100,
]

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "research", "evidence", "addr_alias_probe.json")


def write32(n, addr: int, value: int) -> None:
    """Two halfword writes (op 0x9C is a 16-bit write)."""
    if addr not in ALLOWED:
        raise PermissionError(f"{addr:#x} not whitelisted")
    for i, hw in enumerate(struct.pack("<I", value)):
        a = addr + i * 2
        r = probe.cmd(n, 0x9C, struct.pack("<IH", a, hw))
        if r[3] != 0x01 or any(r[4:14]):
            raise RuntimeError(f"0x9C rejected at {a:#x}={hw:#06x}: {r.hex()}")


def read32(n, addr: int) -> int:
    b = n.read_block(addr & ~0x3FF)
    return struct.unpack_from("<I", b, addr & 0x3FF)[0]


def cmd_probe(n, addr: int) -> None:
    c = probe.read_halfword(n, CONTROL_ADDR)
    print(f"control point : {c:#06x}")
    if c != EXPECT_CONTROL:
        raise SystemExit(f"control {c:#06x} != {EXPECT_CONTROL:#06x}; refusing")

    print(f"target        : {addr:#x}  ({ALLOWED[addr]})")
    before = {hex(w): f"{read32(n, w):#010x}" for w in READ_WINDOWS}
    print("before:")
    for k, v in before.items():
        print(f"  {k} = {v}")

    orig = read32(n, addr)
    print(f"\noriginal at {addr:#x} = {orig:#010x}")
    if orig not in (0xFFFFFFFF, 0):
        print("WARNING: target is not blank; not writing")
        raise SystemExit(1)

    write32(n, addr, MARKER)
    c2 = probe.read_halfword(n, CONTROL_ADDR)
    print(f"wrote {MARKER:#010x}, control = {c2:#06x}")
    if c2 != EXPECT_CONTROL:
        raise SystemExit("control point died; battery-pull to revert")

    after = {hex(w): read32(n, w) for w in READ_WINDOWS}
    print("\nafter:")
    aliases = []
    for w in READ_WINDOWS:
        v = after[hex(w)]
        tag = "  <== ALIAS (same memory)" if v == MARKER else ""
        print(f"  {w:#x} = {v:#010x}{tag}")
        if v == MARKER:
            aliases.append(hex(w))

    snap = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            "marker": f"{MARKER:#010x}", "target": hex(addr),
            "original": f"{orig:#010x}", "before": before,
            "after": {k: f"{v:#010x}" for k, v in after.items()},
            "aliases": aliases}
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(snap, f, indent=2)

    print(f"\naliases of {addr:#x}: {aliases or 'NONE'}")
    print(f"snapshot -> {OUT}")
    print("\nRevert: python g95_addr_alias_probe.py restore --addr "
          f"{addr:#x}   (or pull the battery)")


def cmd_restore(n, addr: int) -> None:
    if not os.path.isfile(OUT):
        raise SystemExit(f"no snapshot at {OUT}")
    with open(OUT, encoding="utf-8") as f:
        snap = json.load(f)
    orig = int(snap["original"], 16)
    cur = read32(n, addr)
    print(f"{addr:#x}: {cur:#010x} -> {orig:#010x}")
    if cur != orig:
        write32(n, addr, orig)
        print("restored")
    print(f"control = {probe.read_halfword(n, CONTROL_ADDR):#06x}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=("probe", "restore"))
    ap.add_argument("--addr", required=True,
                    help="one of " + ", ".join(hex(a) for a in ALLOWED))
    args = ap.parse_args()
    addr = int(args.addr, 0)
    if addr not in ALLOWED:
        raise SystemExit(f"{addr:#x} not whitelisted; allowed: "
                         + ", ".join(hex(a) for a in ALLOWED))
    n = native.Native(enable=True)
    {"probe": cmd_probe, "restore": cmd_restore}[args.action](n, addr)


if __name__ == "__main__":
    main()
