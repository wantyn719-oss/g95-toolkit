#!/usr/bin/env python3
"""CALIBRATION: is the 0x83E80000 DRAM image what the CPU actually executes?

WHY THIS TEST EXISTS
  Two RAM-hook tests came back negative (0x042A8320 flashed, 0x042A832C patched
  in RAM) yet the patched bytes SURVIVED a normal power cycle. That leaves two
  incompatible explanations:

    (a) the CPU really executes this DRAM copy, and both call sites simply are
        not taken on a normal boot  -> hook site is wrong, keep hunting
    (b) the DRAM copy is only a leftover image and the CPU executes from flash
        -> EVERY RAM-based test so far was meaningless

  This test separates them by hooking a site that MUST run on every boot:
  0x040F8910 (the boot-dispatcher BL). It also fixes a second suspected bug:
  the flashed stub stores the magic to the PHYSICAL address 0x847C0100, but
  the CPU executes at VIRTUAL 0x04940100 -- a virtual access to a physical
  address almost certainly faults (likely the real cause of the v1/v2 black
  screens). Here the stub is rebuilt from scratch with the VIRTUAL destination.

ADDRESS SPACES
  virtual  0x04000000 + off  <->  physical 0x83E80000 + off
  hook     0x040F8910        <->  0x83F78910
  stub     0x04940000        <->  0x847C0000
  magic    0x04940100        <->  0x847C0100   (same byte we read back)

WRITES (RAM only, snapshotted, battery pull reverts everything)
  0x83F78910 / 0x83F78912   BL 0x040F8B3C -> BL 0x04940000
  0x847C0000 .. 0x847C0023  a freshly built 96-byte stub (virtual dest)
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
from g95_probe3_build import encode_bl                             # noqa: E402

PHYS_BASE = 0x83E80000
VIRT_BASE = 0x04000000
DELTA = PHYS_BASE - VIRT_BASE

HOOK_VA = 0x040F8910              # boot dispatcher call - runs on EVERY boot
HOOK_ORIG = bytes.fromhex("00f014f9")     # bl 0x040F8B3C (stock)
STUB_VA = 0x04940000
MAGIC_VA = 0x04940100             # VIRTUAL form - the fix
MAGIC = 0x47393550
JUMP = 0x040F8B3D                 # original callee | 1 (Thumb), tail-jump

HOOK_PHYS = HOOK_VA + DELTA       # 0x83F78910
STUB_PHYS = STUB_VA + DELTA       # 0x847C0000
STUB_LEN = 0x24
MAGIC_PHYS = MAGIC_VA + DELTA     # 0x847C0100

CONTROL_ADDR = 0x80208000
EXPECT_CONTROL = 0x2BFE

ALLOWED = frozenset(
    {HOOK_PHYS, HOOK_PHYS + 2} | {STUB_PHYS + i for i in range(0, STUB_LEN, 2)})

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "research", "evidence", "probe5_calib.json")


def h16(v: int) -> bytes:
    return struct.pack("<H", v)


def h32(a: int, b: int) -> bytes:
    return struct.pack("<HH", a, b)


def build_stub_virt() -> bytes:
    """Same shape as the v3 stub but the store destination is VIRTUAL."""
    s = bytearray(STUB_LEN)
    s[0x00:0x04] = h32(0xE92D, 0x400F)   # push.w {r0-r3, lr}
    s[0x04:0x06] = h16(0x4805)           # ldr r0,[pc,#0x14] -> +0x1C magic
    s[0x06:0x08] = h16(0x4906)           # ldr r1,[pc,#0x18] -> +0x20 dest
    s[0x08:0x0A] = h16(0x6008)           # str r0,[r1]
    s[0x0A:0x0E] = h32(0xE8BD, 0x400F)   # pop.w {r0-r3, lr}
    s[0x0E:0x12] = h32(0xF8DF, 0xF008)   # ldr.w pc,[pc,#8] -> +0x18 jump
    s[0x18:0x1C] = struct.pack("<I", JUMP)
    s[0x1C:0x20] = struct.pack("<I", MAGIC)
    s[0x20:0x24] = struct.pack("<I", MAGIC_VA)     # <-- VIRTUAL, the fix
    return bytes(s)


def raw_write(n, addr: int, value: int) -> None:
    if addr not in ALLOWED:
        raise PermissionError(f"{addr:#x} not whitelisted")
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
    print(f"control point             : {c:#06x} (expect {EXPECT_CONTROL:#06x})")
    hb = n.read_block(HOOK_PHYS & ~0x3FF)
    off = HOOK_PHYS & 0x3FF
    cur = hb[off:off + 4]
    new_bl = encode_bl(HOOK_VA, STUB_VA)
    print(f"hook @ {HOOK_PHYS:#x}        : {cur.hex(' ')} (stock {HOOK_ORIG.hex(' ')})")
    print(f"new  BL (bl {STUB_VA:#x})  : {new_bl.hex(' ')}")
    sb = n.read_block(STUB_PHYS)
    print(f"stub @ {STUB_PHYS:#x} first16: {sb[:16].hex(' ')}")
    print(f"current dest literal      : {int.from_bytes(sb[0x20:0x24], 'little'):#010x}")
    print(f"magic slot @ {MAGIC_PHYS:#x}: {int.from_bytes(sb[0x100:0x104], 'little'):#010x}")
    print()
    if cur != HOOK_ORIG:
        print("WARNING: hook site is NOT stock - inspect before applying")
    else:
        print("ready to apply")


def do_apply(n) -> None:
    c = probe.read_halfword(n, CONTROL_ADDR)
    if c != EXPECT_CONTROL:
        raise SystemExit(f"control {c:#06x} != {EXPECT_CONTROL:#06x}; refusing")

    hb = n.read_block(HOOK_PHYS & ~0x3FF)
    off = HOOK_PHYS & 0x3FF
    cur = hb[off:off + 4]
    if cur != HOOK_ORIG:
        raise SystemExit(f"hook site not stock ({cur.hex(' ')}); refusing")

    stub = build_stub_virt()
    new_bl = encode_bl(HOOK_VA, STUB_VA)
    plan: list[tuple[int, int]] = []
    for i in range(0, STUB_LEN, 2):
        plan.append((STUB_PHYS + i, struct.unpack_from("<H", stub, i)[0]))
    hw = struct.unpack("<HH", new_bl)
    plan.insert(0, (HOOK_PHYS + 2, hw[1]))
    plan.insert(0, (HOOK_PHYS, hw[0]))

    before = {hex(a): probe.read_halfword(n, a) for a, _ in plan}
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"control": hex(c), "before": before,
                   "ts": time.strftime("%Y-%m-%d %H:%M:%S")}, f, indent=2)

    for a, v in plan:
        raw_write(n, a, v)
    print(f"wrote {len(plan)} halfwords (hook BL + 96 B stub), all read-back verified")

    sb = n.read_block(STUB_PHYS)
    hb2 = n.read_block(HOOK_PHYS & ~0x3FF)
    print(f"  hook now : {hb2[off:off + 4].hex(' ')}")
    print(f"  stub now : {sb[:16].hex(' ')}")
    print(f"  dest lit : {int.from_bytes(sb[0x20:0x24], 'little'):#010x} (virtual)")
    c2 = probe.read_halfword(n, CONTROL_ADDR)
    print(f"  control  : {c2:#06x}")
    if c2 != EXPECT_CONTROL:
        raise SystemExit("control point died; battery-pull to revert")
    print()
    print("CALIBRATION HOOK INSTALLED.")
    print("Next: unplug USB -> NORMAL boot (no key combo) -> watch the camera")
    print("      -> power off -> service mode -> USB -> PC -> report back")
    print("If anything looks wrong: BATTERY PULL (wait 5 s). Reverts everything.")


def do_restore(n) -> None:
    with open(OUT, encoding="utf-8") as f:
        snap = json.load(f)
    for a_hex, v in snap["before"].items():
        a = int(a_hex, 16)
        cur = probe.read_halfword(n, a)
        if cur == v:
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
