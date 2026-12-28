#!/usr/bin/env python3
"""RAM-only hook test, parameterised by hook site (no flash write at all).

WHY THIS EXISTS
  Calibration (g95_probe5_calib.py) proved two things:
    1. the 0x83E80000 DRAM copy IS what the CPU executes (hooking
       0x040F8910 broke service mode until the battery was pulled)
    2. the stub's store destination must be the VIRTUAL 0x04940100, not the
       physical 0x847C0100 that the flashed v1/v2/v3 stubs used
  So v1 (boot dispatcher) and v2 (periodic task) most likely BOTH failed
  because of the address bug, not because the sites were unusable:
    v1 = dispatcher, runs before the mode decision -> service mode dies
        (exactly what calibration reproduced)
    v2 = periodic task 0x04270C24, runs often -> a faulting store there gives
        black screen + repeating lens/motor retries

  This script re-tests a site with the FIXED stub. RAM only: a battery pull
  reverts everything, no flash byte is touched.

SITES (whitelist)
  0x04270C24  periodic task, original `ff f7 c8 fc` = bl 0x042705B8  (v2 retest)
  0x040F8914  first call AFTER the boot-mode dispatcher returns,
              original `ff f7 70 fb` = bl 0x040F7FF8

ADDRESS SPACES
  virtual 0x04000000 + off  <->  physical 0x83E80000 + off   (DELTA 0x7FE80000)
  stub   0x04940000 <-> 0x847C0000
  magic  0x04940100 <-> 0x847C0100   (virtual form in the stub, read back
                                      through the physical window)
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

DELTA = 0x83E80000 - 0x04000000
STUB_VA = 0x04940000
MAGIC_VA = 0x04940100
MAGIC = 0x47393550
STUB_LEN = 0x24
STUB_PHYS = STUB_VA + DELTA          # 0x847C0000
MAGIC_PHYS = MAGIC_VA + DELTA        # 0x847C0100

SITES = {
    # ABANDONED - writing this hook kills the service-mode dispatcher twice in
    # a row: the periodic task is on the service path itself.
    "periodic": (0x04270C24, bytes.fromhex("fff7c8fc"), 0x042705B8),
    # ABANDONED - inside the boot-mode dispatcher body.
    "postdisp": (0x040F8914, bytes.fromhex("fff770fb"), 0x040F7FF8),
    # CANDIDATE (call-graph screened): the ONLY caller in the whole image is
    # the boot function 0x040F8900, it sits AFTER the mode dispatcher, and its
    # body just reads a value via 0x4328A86 and compares it to 0x124 - no
    # stores, no filesystem, no global state. Best odds of "normal boot runs
    # it, service mode does not".
    "bootcheck": (0x040F8946, bytes.fromhex("98f015f8"), 0x04190974),
}

CONTROL_ADDR = 0x80208000
EXPECT_CONTROL = 0x2BFE
OUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "research", "evidence")


def h16(v: int) -> bytes:
    return struct.pack("<H", v)


def h32(a: int, b: int) -> bytes:
    return struct.pack("<HH", a, b)


def build_stub(jump: int, mode: str = "magic") -> bytes:
    """Transparent wrapper.

    mode="magic": save r0-r3+lr, store MAGIC to the VIRTUAL 0x04940100,
                  restore, tail-jump. This is the probe that tells us whether
                  the hook fires at all.
    mode="null" : save r0-r3+lr, restore, tail-jump. NO memory access of any
                  kind. Used to separate "this site is too early / fragile"
                  from "our store faulted": if the null stub boots fine, the
                  site itself is safe and only the store was the problem
                  (the last bootcheck run went black, and the leading suspect
                  is that 0x04940100 is not mapped yet at that point in boot).
    """
    s = bytearray(STUB_LEN)
    s[0x00:0x04] = h32(0xE92D, 0x400F)   # push.w {r0-r3, lr}
    if mode == "magic":
        s[0x04:0x06] = h16(0x4805)       # ldr r0,[pc,#0x14] -> +0x1C magic
        s[0x06:0x08] = h16(0x4906)       # ldr r1,[pc,#0x18] -> +0x20 dest
        s[0x08:0x0A] = h16(0x6008)       # str r0,[r1]
        s[0x0A:0x0E] = h32(0xE8BD, 0x400F)   # pop.w {r0-r3, lr}
        s[0x0E:0x12] = h32(0xF8DF, 0xF008)   # ldr.w pc,[pc,#8] -> +0x18
        s[0x18:0x1C] = struct.pack("<I", jump)
        s[0x1C:0x20] = struct.pack("<I", MAGIC)
        s[0x20:0x24] = struct.pack("<I", MAGIC_VA)
    else:                                 # "null": no store at all
        s[0x04:0x08] = h32(0xE8BD, 0x400F)   # pop.w {r0-r3, lr}
        s[0x08:0x0C] = h32(0xF8DF, 0xF008)   # ldr.w pc,[pc,#8] -> +0x14
        s[0x14:0x18] = struct.pack("<I", jump)
    return bytes(s)


def raw_write(n, addr: int, value: int, allowed: frozenset) -> None:
    if addr not in allowed:
        raise PermissionError(f"{addr:#x} not whitelisted")
    r = probe.cmd(n, 0x9C, struct.pack("<IH", addr, value))
    if r[3] != 0x01 or any(r[4:14]):
        raise RuntimeError(f"0x9C rejected at {addr:#x}={value:#06x}: {r.hex()}")
    back = probe.read_halfword(n, addr)
    if back != value:
        raise RuntimeError(f"read-back mismatch {addr:#x}: wrote {value:#06x} got {back:#06x}")


def plan_for(site: str, mode: str = "magic"):
    hook_va, orig, callee = SITES[site]
    hook_phys = hook_va + DELTA
    new_bl = encode_bl(hook_va, STUB_VA)
    stub = build_stub(callee | 1, mode)
    writes = [(hook_phys, struct.unpack_from("<H", new_bl, 0)[0]),
              (hook_phys + 2, struct.unpack_from("<H", new_bl, 2)[0])]
    for i in range(0, STUB_LEN, 2):
        writes.append((STUB_PHYS + i, struct.unpack_from("<H", stub, i)[0]))
    allowed = frozenset(a for a, _ in writes)
    return hook_va, hook_phys, orig, new_bl, stub, writes, allowed


def do_check(n, site: str, mode: str = "magic") -> None:
    hook_va, hook_phys, orig, new_bl, stub, writes, _ = plan_for(site, mode)
    c = probe.read_halfword(n, CONTROL_ADDR)
    print(f"site '{site}'  mode {mode}  hook VA {hook_va:#x}  phys {hook_phys:#x}")
    print(f"control point : {c:#06x} (expect {EXPECT_CONTROL:#06x})")
    hb = n.read_block(hook_phys & ~0x3FF)
    off = hook_phys & 0x3FF
    cur = hb[off:off + 4]
    print(f"hook bytes    : {cur.hex(' ')} (stock {orig.hex(' ')})")
    print(f"new BL        : {new_bl.hex(' ')}  -> bl {STUB_VA:#x}")
    print(f"stub to write : {stub.hex(' ')}")
    print(f"tail-jump     : {SITES[site][2] | 1:#x}")
    sb = n.read_block(STUB_PHYS)
    print(f"magic slot    : {int.from_bytes(sb[0x100:0x104], 'little'):#010x}"
          f"  (0x47393550 = stub ran)")
    print()
    print("ready to apply" if cur == orig else
          "WARNING: hook site is NOT stock - inspect before applying")


def do_apply(n, site: str, mode: str = "magic") -> None:
    hook_va, hook_phys, orig, new_bl, stub, writes, allowed = plan_for(site, mode)
    c = probe.read_halfword(n, CONTROL_ADDR)
    if c != EXPECT_CONTROL:
        raise SystemExit(f"control {c:#06x} != {EXPECT_CONTROL:#06x}; refusing")
    hb = n.read_block(hook_phys & ~0x3FF)
    off = hook_phys & 0x3FF
    if hb[off:off + 4] != orig:
        raise SystemExit(f"hook site not stock ({hb[off:off+4].hex(' ')}); refusing")

    before = {hex(a): probe.read_halfword(n, a) for a, _ in writes}
    out = os.path.join(OUT_DIR, f"probe6_{site}_{mode}.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"site": site, "mode": mode, "hook_va": hex(hook_va),
                   "control": hex(c), "before": before,
                   "ts": time.strftime("%Y-%m-%d %H:%M:%S")}, f, indent=2)

    for a, v in writes:
        raw_write(n, a, v, allowed)
    print(f"wrote {len(writes)} halfwords, all read-back verified")

    hb2 = n.read_block(hook_phys & ~0x3FF)
    sb2 = n.read_block(STUB_PHYS)
    print(f"  hook now : {hb2[off:off + 4].hex(' ')}")
    print(f"  stub now : {sb2[:16].hex(' ')}")
    print(f"  dest lit : {int.from_bytes(sb2[0x20:0x24], 'little'):#010x} (virtual)")
    c2 = probe.read_halfword(n, CONTROL_ADDR)
    print(f"  control  : {c2:#06x}")
    if c2 != EXPECT_CONTROL:
        raise SystemExit("control point died; battery-pull to revert")
    print()
    print(f"HOOK '{site}' ({mode}) INSTALLED IN RAM. snapshot -> {out}")
    print("Next: unplug USB -> NORMAL power off -> NORMAL power on -> watch camera")
    print("      -> power off -> service mode (DISP+AF/AE LOCK) -> USB -> PC")
    print("Anything wrong: BATTERY PULL (wait 5-10 s). Reverts everything.")


def do_restore(n, site: str, mode: str = "magic") -> None:
    out = os.path.join(OUT_DIR, f"probe6_{site}_{mode}.json")
    with open(out, encoding="utf-8") as f:
        snap = json.load(f)
    allowed = frozenset(int(k, 16) for k in snap["before"])
    for a_hex, v in snap["before"].items():
        a = int(a_hex, 16)
        if probe.read_halfword(n, a) == v:
            continue
        raw_write(n, a, v, allowed)
        print(f"restored {a:#x} -> {v:#06x}")
    print(f"control = {probe.read_halfword(n, CONTROL_ADDR):#06x}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action", choices=("check", "apply", "restore"))
    ap.add_argument("--site", default="periodic", choices=sorted(SITES))
    ap.add_argument("--mode", default="magic", choices=("magic", "null"),
                    help="null = save/restore + tail-jump only, no memory write")
    args = ap.parse_args()
    n = native.Native(enable=True)
    {"check": do_check, "apply": do_apply, "restore": do_restore}[args.action](
        n, args.site, args.mode)


if __name__ == "__main__":
    main()
