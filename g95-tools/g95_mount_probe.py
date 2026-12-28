#!/usr/bin/env python3
"""RAM-only mount probe: does the FS-server mount BL run on a normal boot?

Hook site (link): 0x42E806A   original `ff f7 b1 fe` = bl 0x42E7DD0
  inside the FS-server mount handler (0x42E8006): it checks the drive state
  and calls the drive registration/mount function 0x42E7DD0.  This runs in
  the FS server, after the card is mounted -- the FS is usable here.

Mechanism (all RAM, no flash):
  hook 0x8416806A -> bl 0x04940000 (bridge 0x847C0000)
  bridge -> payload 0x847C0800:
      counter = [0x847C0110] + 1
      [0x847C0110] = counter ; [0x847C0108] = counter
      flush caches
      call original mount 0x42E7DD0 (r0/r1 preserved)
      return to the handler (bx lr)
  Counter semantics:
      1 after a normal boot + service-mode re-entry = only the service-mode
        boot mounted (normal boot did not reach the hook)
      2+ = the normal boot mounted through the hook, then the service-mode
        boot mounted again -> the hook fires on normal card mount
  The counter is cleared after install, so the service-mode boot that did
  the install does not count.

Revert: `--restore` writes the original hook; battery pull clears RAM.

Usage:
  python g95_mount_probe.py --selftest
  python g95_mount_probe.py --install --confirm
  python g95_mount_probe.py --restore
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

HOOK_VA = 0x42E806A
HOOK_PHYS = HOOK_VA + 0x7FE80000          # 0x8416806A
HOOK_ORIG = bytes.fromhex("fff7b1fe")     # bl 0x42E7DD0
CALLEE_VA = 0x42E7DD0
CALLEE_RT = CALLEE_VA + 0x7FE80000        # 0x84167DD0
BRIDGE_PHYS = 0x847C0000
BRIDGE_SIZE = 0x60
PAYLOAD_PHYS = 0x847C0800
PAYLOAD_SIZE = 0x80
COUNTER = 0x847C0110
MAGIC_SLOT = 0x847C0114
CONTROL = 0x80208000
EXPECT_CONTROL = 0x2BFE
OUT_DIR = os.path.join(BASE, "archive/experiments/mount_probe")
REPORT = os.path.join(OUT_DIR, "mount_probe_report.json")
SNAPSHOT = os.path.join(OUT_DIR, "mount_probe_snapshot.json")

PAYLOAD_SRC = [
    "push {r4, r5, r6, r7, r8, r9, r10, r11, lr}",
    "sub sp, #4",
    "mov r4, r0",
    "mov r5, r1",
    # counter++
    f"movw r0, #{COUNTER & 0xffff:#x}",
    f"movt r0, #{(COUNTER >> 16) & 0xffff:#x}",
    "ldr r1, [r0]",
    "adds r1, #1",
    "str r1, [r0]",
    "str r1, [r0, #4]",
    # flush current core's caches so the service read sees the counter
    "bl #0x0424285E",
    # call the original mount function with the original args
    "mov r0, r4",
    "mov r1, r5",
    f"movw r12, #{CALLEE_RT & 0xffff:#x}",
    f"movt r12, #{(CALLEE_RT >> 16) & 0xffff:#x}",
    "blx r12",
    # return to the handler (LR = instruction after the hook)
    "add sp, #4",
    "pop {r4, r5, r6, r7, r8, r9, r10, r11, pc}",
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
        "callee_runtime": hex(CALLEE_RT),
        "counter": hex(COUNTER),
        "magic_slot": hex(MAGIC_SLOT),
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
    print("last:", [(i.mnemonic, i.op_str) for i in ins[-3:]])
    # the payload must end with pop {..., pc}
    assert ins[-1].mnemonic in ("pop", "pop.w") and "pc" in ins[-1].op_str, ins[-1]
    # and contain the call to the original mount (blx to the runtime address)
    assert any(i.mnemonic == "movw" and "0x7dd0" in i.op_str for i in ins), \
        [(i.mnemonic, i.op_str) for i in ins]
    assert any(i.mnemonic == "movt" and "0x8416" in i.op_str for i in ins), \
        [(i.mnemonic, i.op_str) for i in ins]
    assert any(i.mnemonic == "blx" and i.op_str in ("r12", "ip") for i in ins), \
        [(i.mnemonic, i.op_str) for i in ins]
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
    # clear counter + magic slots AFTER installing the hook
    for slot in (0x847C0100, MAGIC_SLOT):
        E003._write_halfword(n, probe, slot, 0xFFFF)
        E003._write_halfword(n, probe, slot + 2, 0xFFFF)
    E003._write_halfword(n, probe, COUNTER, 0)
    E003._write_halfword(n, probe, COUNTER + 2, 0)
    bridge_after = n.read_block(BRIDGE_PHYS)[:BRIDGE_SIZE]
    payload_after = n.read_block(PAYLOAD_PHYS)[:PAYLOAD_SIZE]
    hook_after = n.read_block(HOOK_PHYS & ~0x3FF)[hook_off:hook_off + 4]
    ctl2 = struct.unpack("<H", n.read_block(CONTROL)[:2])[0]
    ok = (bridge_after == b["bridge"] and payload_after == b["payload"]
          and hook_after == b["hook"])
    rep = report(b)
    rep.update({"installed": ok, "hook_after": hook_after.hex(),
                "control_after": hex(ctl2),
                "counter_after_install": struct.unpack(
                    "<I", n.read_block(COUNTER & ~0x3FF)[COUNTER & 0x3FF:][:4])[0]})
    with open(REPORT, "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=2)
    print(json.dumps(rep, indent=2))
    if not ok:
        raise SystemExit("verification FAILED")
    print("\nINSTALLED (RAM only).")
    print("Next: unplug USB, power OFF normally, power ON normally (card in),")
    print("wait for boot, power OFF.")
    print("Re-enter service mode (DISP+AF/AE LOCK), connect USB; read")
    print(f"  counter {COUNTER:#x} and magic {MAGIC_SLOT:#x}.")
    print("  1 = only the service-mode boot mounted (normal boot missed)")
    print("  2+ = the normal boot mounted through the hook")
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
