#!/usr/bin/env python3
"""RAM-only probe: does the SD card-init BL at 0x0449D59A run on a normal boot?

Hook site (link): 0x0449D59A   original `fa f5 a7 fe` = bl 0x42982EC
  inside Sdd_IocCardInit (0x449D204), the IOC dispatcher; opcode r1=1 is
  "card init".  This runs when the card is initialized (boot / insertion),
  after the program is loaded -- a much colder and later path than the
  message receive 0x040F9018 that bricked rxprobe.

Mechanism (all RAM, no flash):
  hook 0x8431D59A -> bl 0x04940000 (bridge at physical 0x847C0000)
  bridge writes MAGIC1, flushes, jumps to payload at 0x847C0800
  payload writes MAGIC3 to 0x847C0108, then tail-jumps 0x841182ED
  (original callee 0x42982EC | 1).
  If the camera boots normally and MAGIC3 is readable afterwards, the
  hook fires on the normal-boot card-init path.

Revert: battery pull 5-10 s. `--restore` writes the original hook back.

Usage:
  python g95_sdinit_probe.py --selftest
  python g95_sdinit_probe.py --install --confirm
  python g95_sdinit_probe.py --restore
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_probe31_build as P31                                   # noqa: E402
import g95_e003_probe as E003                                     # noqa: E402

HOOK_VA = 0x0449D59A
HOOK_PHYS = HOOK_VA + 0x7FE80000          # 0x8431D59A
HOOK_ORIG = bytes.fromhex("faf5a7fe")     # bl 0x42982EC
CALLEE_VA = 0x042982EC
CALLEE_RT = CALLEE_VA + 0x7FE80000        # 0x841182EC
BRIDGE_PHYS = 0x847C0000
BRIDGE_SIZE = 0x60
PAYLOAD_PHYS = 0x847C0800
PAYLOAD_SIZE = 0x40
CONTROL = 0x80208000
EXPECT_CONTROL = 0x2BFE
OUT_DIR = os.path.join(BASE, "archive/experiments/sdinit_probe")
REPORT = os.path.join(OUT_DIR, "sdinit_probe_report.json")
SNAPSHOT = os.path.join(OUT_DIR, "sdinit_probe_snapshot.json")

PAYLOAD_SRC = [
    "push {r0, r1, r2, r3, lr}",
    "movw r0, #0x3552", "movt r0, #0x4739",
    "movw r1, #0x0108", "movt r1, #0x847C",
    "str r0, [r1]",
    "pop {r0, r1, r2, r3, lr}",
    f"movw r12, #{(CALLEE_RT | 1) & 0xffff:#x}",
    f"movt r12, #{((CALLEE_RT | 1) >> 16) & 0xffff:#x}",
    "bx r12",
]


def build() -> dict:
    bridge, blen = P31.assemble(list(P31.BRIDGE_SRC), 0x047C0000,
                                BRIDGE_SIZE, "bridge")
    payload, plen = P31.assemble(PAYLOAD_SRC, 0x047C0800, PAYLOAD_SIZE,
                                 "payload")
    hook = P31.encode_bl(HOOK_VA, 0x04940000)
    assert len(hook) == 4
    return {"bridge": bytes(bridge), "payload": bytes(payload),
            "hook": hook, "bridge_len": blen, "payload_len": plen}


def report(b: dict) -> dict:
    return {
        "hook_va": hex(HOOK_VA),
        "hook_phys": hex(HOOK_PHYS),
        "hook_orig": HOOK_ORIG.hex(),
        "hook_new": b["hook"].hex(),
        "callee": hex(CALLEE_VA),
        "tail_jump": hex(CALLEE_RT | 1),
        "bridge_phys": hex(BRIDGE_PHYS),
        "bridge_sha256": hashlib.sha256(b["bridge"]).hexdigest(),
        "payload_phys": hex(PAYLOAD_PHYS),
        "payload_sha256": hashlib.sha256(b["payload"]).hexdigest(),
        "payload_len": b["payload_len"],
    }


def selftest() -> int:
    b = build()
    print(json.dumps(report(b), indent=2))
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
    ins = list(Cs(CS_ARCH_ARM, CS_MODE_THUMB).disasm(
        b["payload"][:b["payload_len"]], 0x847C0800))
    last = [(i.mnemonic, i.op_str) for i in ins[-3:]]
    print("last:", last)
    assert any(m == "movw" and "0x82ed" in o for m, o in last), last
    assert any(m == "movt" and "0x8411" in o for m, o in last), last
    assert any(m == "bx" and o in ("r12", "ip") for m, o in last), last
    print("SELFTEST PASS")
    return 0


def install() -> int:
    import g95_native as native
    import g95_policy_probe as probe
    b = build()
    os.makedirs(OUT_DIR, exist_ok=True)
    n = native.Native(enable=True)
    ctl = struct.unpack("<H", n.read_block(CONTROL)[:2])[0]
    print(f"control 0x80208000 = {ctl:#06x}")
    if ctl != EXPECT_CONTROL:
        raise SystemExit("not in service mode / wrong control point")
    hook_block = n.read_block(HOOK_PHYS & ~0x3FF)
    hook_off = HOOK_PHYS & 0x3FF
    hook_before = hook_block[hook_off:hook_off + 4]
    snap = {"hook_phys": hex(HOOK_PHYS), "hook_before": hook_before.hex()}
    with open(SNAPSHOT, "w", encoding="utf-8") as f:
        json.dump(snap, f, indent=2)
    if hook_before != HOOK_ORIG:
        raise SystemExit(f"hook bytes changed: {hook_before.hex()} != {HOOK_ORIG.hex()}")
    print(f"hook before = {hook_before.hex()} (expected {HOOK_ORIG.hex()})")
    E003._write_block(n, probe, BRIDGE_PHYS, b["bridge"], "bridge")
    E003._write_block(n, probe, PAYLOAD_PHYS, b["payload"], "payload")
    h0, h1 = struct.unpack("<HH", b["hook"])
    E003._write_halfword(n, probe, HOOK_PHYS + 2, h1)
    E003._write_halfword(n, probe, HOOK_PHYS, h0)
    # clear the diagnostic slots so the normal-boot run is unambiguous
    for slot in (0x847C0100, 0x847C0108):
        E003._write_halfword(n, probe, slot, 0xFFFF)
        E003._write_halfword(n, probe, slot + 2, 0xFFFF)
    bridge_after = n.read_block(BRIDGE_PHYS)[:BRIDGE_SIZE]
    payload_after = n.read_block(PAYLOAD_PHYS)[:PAYLOAD_SIZE]
    hook_after = n.read_block(HOOK_PHYS & ~0x3FF)[hook_off:hook_off + 4]
    ok = (bridge_after == b["bridge"] and payload_after == b["payload"]
          and hook_after == b["hook"])
    ctl2 = struct.unpack("<H", n.read_block(CONTROL)[:2])[0]
    rep = report(b)
    rep.update({"installed": ok, "hook_after": hook_after.hex(),
                "control_after": hex(ctl2)})
    with open(REPORT, "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=2)
    print(json.dumps(rep, indent=2))
    if not ok:
        raise SystemExit("verification FAILED")
    print("\nINSTALLED (RAM only).")
    print("Next: unplug USB, power OFF normally, power ON normally (card in).")
    print("Wait for the camera to boot, power OFF.")
    print("Re-enter service mode (DISP+AF/AE LOCK), connect USB; then read")
    print("0x847C0100 (MAGIC1) and 0x847C0108 (MAGIC3).")
    print("Finally pull the battery 5-10 s to clear the RAM patch.")
    return 0


def restore() -> int:
    import g95_native as native
    import g95_policy_probe as probe
    snap = json.load(open(SNAPSHOT, encoding="utf-8"))
    n = native.Native(enable=True)
    if struct.unpack("<H", n.read_block(CONTROL)[:2])[0] != EXPECT_CONTROL:
        raise SystemExit("not in service mode")
    h = bytes.fromhex(snap["hook_before"])
    h0, h1 = struct.unpack("<HH", h)
    E003._write_halfword(n, probe, HOOK_PHYS + 2, h1)
    E003._write_halfword(n, probe, HOOK_PHYS, h0)
    back = n.read_block(HOOK_PHYS & ~0x3FF)[HOOK_PHYS & 0x3FF:][:4]
    print(f"hook restored: {back.hex()} (expected {h.hex()})")
    if back != h:
        raise SystemExit("restore verification FAILED")
    print("RESTORED.")
    return 0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--install", action="store_true")
    ap.add_argument("--restore", action="store_true")
    ap.add_argument("--confirm", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        sys.exit(selftest())
    if a.restore:
        sys.exit(restore())
    if a.install:
        if not a.confirm:
            raise SystemExit("pass --confirm to write RAM")
        sys.exit(install())
    raise SystemExit("choose --selftest / --install --confirm / --restore")


if __name__ == "__main__":
    main()
