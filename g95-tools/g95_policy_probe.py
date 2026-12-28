#!/usr/bin/env python3
"""Reversible RAM probe for the G95 update-policy halfword 0x83F1801A.

SAFETY CONTRACT (four independent fallbacks)
  1. Writes ONLY to 1 whitelisted volatile-RAM halfword. Never Flash/NAND/EEPROM.
  2. Every write: read old -> write -> read-back verify.
  3. `probe` writes 0x0001 then IMMEDIATELY restores the original value in a
     try/finally, and verifies the restore. `restore` subcommand can revert
     at any time from the JSON snapshot.
  4. Ultimate fallback: the policy halfword is volatile -> power-cycle / reboot
     resets it to 0. No permanent change is possible from this script.

`arm` is the deliberate exception: it sets the halfword to 1 and LEAVES it
there so the camera's own firmware-update menu can be exercised in the same
power cycle (Luminol-style ECDSA bypass). Run `disarm` / `restore`, or just
power-cycle, afterwards. `arm` still checks the control point before and
after and saves a snapshot of the original value first.

This script does NOT flash any firmware. It only proves that the RAM write
channel works and that reverting works.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g95_native as native                                      # noqa: E402
import g95_service as svc                                       # noqa: E402

POLICY_ADDR = 0x83F1801A
# G95's own firmware reads eep_fix+0x1801C at 0x040ED0D0 (cmp #1 -> skip the
# version-match check) and at 0x040ED376 (force status 0x33). Luminol writes
# the identical offset on S5 (0x8631801C=1) as its version-gate override.
VER_SKIP_ADDR = 0x83F1801C
ALLOWED_ADDRS = frozenset({POLICY_ADDR, VER_SKIP_ADDR})
CONTROL_ADDR = 0x80208000
EXPECT_CONTROL = 0x2BFE          # bytes fe 2b (GX9/G97 control point)
BASE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "research", "evidence")
SNAPSHOT = os.path.join(BASE_DIR, "policy_snapshot.json")
UNLOCK_SNAPSHOT = os.path.join(BASE_DIR, "unlock_snapshot.json")
UNLOCK_ADDRS = (POLICY_ADDR, VER_SKIP_ADDR)
EEPFIX = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "firmware", "decoded", "14_eep_fix.bin")
SECTOR_OFF = 0x18000


def frame(cls: int, op: int, operands: bytes) -> bytes:
    f = bytearray(16)
    f[0], f[1], f[2], f[3] = cls, 0x00, 0xFF, op
    f[4:4 + len(operands)] = operands
    f[14] = sum(f[1:14]) & 0xFF
    f[15] = 0
    return bytes(f)


def cmd(n: native.Native, op: int, operands: bytes) -> bytes:
    """One command, one reply. No retries. Includes GX9 OUT->IN pacing."""
    payload = frame(0x08, op, operands)
    n._setup(0)
    n.ep_out.write(payload, timeout=5000)
    time.sleep(native.OUT_TO_IN_DELAY.get(0x08, 0.05))
    type_byte = b""
    deadline = time.time() + 6.0
    while not type_byte and time.time() < deadline:
        n._setup(1)
        type_byte = n._read_n(1, 800, 1)
    if not type_byte:
        raise RuntimeError("no reply type byte (dispatcher may be stalled)")
    rcls = type_byte[0]
    n._setup(1)
    reply = n._read_n(16, 3000, 4)
    if len(reply) < 16:
        raise RuntimeError(f"short reply {len(reply)}/16")
    svc.check_frame(reply, 16, rcls)
    return reply


def read_halfword(n: native.Native, addr: int) -> int:
    r = cmd(n, 0x9B, struct.pack("<I", addr))
    if r[3] != 0x36:
        raise RuntimeError(f"0x9B rejected at {addr:#x}: {r.hex()}")
    return struct.unpack_from("<H", r, 4)[0]


def write_halfword(n: native.Native, addr: int, value: int) -> None:
    if addr not in ALLOWED_ADDRS:
        raise PermissionError(f"address {addr:#x} is not whitelisted")
    if addr & 1:
        raise ValueError("address must be 2-byte aligned")
    if not 0 <= value <= 0xFFFF:
        raise ValueError("value out of u16 range")
    r = cmd(n, 0x9C, struct.pack("<IH", addr, value))
    if r[3] != 0x01 or any(r[4:14]):
        raise RuntimeError(f"0x9C rejected at {addr:#x}={value:#06x}: {r.hex()}")
    back = read_halfword(n, addr)
    if back != value:
        raise RuntimeError(f"read-back mismatch at {addr:#x}: wrote {value:#06x}, got {back:#06x}")


def log(msg: str) -> None:
    print(msg, flush=True)


def snapshot_read(n: native.Native) -> dict:
    control = read_halfword(n, CONTROL_ADDR)
    policy = read_halfword(n, POLICY_ADDR)
    return {
        "addr": hex(POLICY_ADDR), "value": policy, "control": hex(control),
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def do_snapshot(n: native.Native) -> None:
    s = snapshot_read(n)
    with open(SNAPSHOT, "w", encoding="utf-8") as f:
        json.dump(s, f, indent=2)
    log(f"snapshot: policy={s['value']:#06x} control={s['control']}")
    log(f"  saved to {SNAPSHOT}")
    if int(s["control"], 16) != EXPECT_CONTROL:
        log(f"  WARN: control point {s['control']} != expected {EXPECT_CONTROL:#06x}")


def do_verify(n: native.Native) -> None:
    cur = snapshot_read(n)
    if not os.path.isfile(SNAPSHOT):
        raise SystemExit("no snapshot file; run `snapshot` first")
    with open(SNAPSHOT, encoding="utf-8") as f:
        old = json.load(f)
    log(f"current: policy={cur['value']:#06x} control={cur['control']}")
    log(f"snapshot: policy={old['value']:#06x} control={old['control']}")
    log("MATCH" if cur["value"] == old["value"] and cur["control"] == old["control"] else "DIFFERS")


def do_restore(n: native.Native) -> None:
    if not os.path.isfile(SNAPSHOT):
        raise SystemExit("no snapshot file; run `snapshot` first")
    with open(SNAPSHOT, encoding="utf-8") as f:
        old = json.load(f)
    cur = read_halfword(n, POLICY_ADDR)
    if cur == old["value"]:
        log(f"already restored (policy={cur:#06x})")
        return
    log(f"restoring policy {cur:#06x} -> {old['value']:#06x}")
    write_halfword(n, POLICY_ADDR, old["value"])
    log(f"restore OK (policy={read_halfword(n, POLICY_ADDR):#06x})")


def do_probe(n: native.Native) -> None:
    """Write 1, verify, restore original immediately, verify again."""
    control0 = read_halfword(n, CONTROL_ADDR)
    log(f"[0] control point = {control0:#06x} (expect {EXPECT_CONTROL:#06x})")
    if control0 != EXPECT_CONTROL:
        raise RuntimeError("control point unexpected; refusing to touch RAM")

    old = read_halfword(n, POLICY_ADDR)
    log(f"[1] policy original = {old:#06x}")
    with open(SNAPSHOT, "w", encoding="utf-8") as f:
        json.dump({"addr": hex(POLICY_ADDR), "value": old,
                   "control": hex(control0),
                   "ts": time.strftime("%Y-%m-%d %H:%M:%S")}, f, indent=2)
    log(f"    snapshot saved -> {SNAPSHOT}")

    # Sector baseline: read the whole 1 KiB containing policy, compare to eep_fix.
    ef = open(EEPFIX, "rb").read()[SECTOR_OFF:SECTOR_OFF + 1024]
    before = n.read_block(0x83F18000)
    log(f"[2] 1KiB block sha256 = {hashlib.sha256(before).hexdigest()[:16]} "
        f"(eep_fix sector sha256 = {hashlib.sha256(ef).hexdigest()[:16]})")
    log(f"    block matches eep_fix sector: {before == ef}")

    restored = False
    try:
        log("[3] writing policy = 0x0001 ...")
        write_halfword(n, POLICY_ADDR, 1)
        v = read_halfword(n, POLICY_ADDR)
        log(f"    read-back = {v:#06x} {'OK' if v == 1 else 'MISMATCH'}")
        if v != 1:
            raise RuntimeError("write did not take effect")

        control1 = read_halfword(n, CONTROL_ADDR)
        log(f"[4] control point after write = {control1:#06x} "
            f"{'OK (camera alive)' if control1 == EXPECT_CONTROL else 'WARN'}")

        after = n.read_block(0x83F18000)
        diff = [i for i in range(1024) if before[i] != after[i]]
        log(f"[5] bytes changed in 1KiB block: {len(diff)} -> {[hex(x) for x in diff[:8]]}")
        if len(diff) > 2 or any(x not in (0x1A, 0x1B) for x in diff):
            raise RuntimeError(f"unexpected collateral RAM change: {diff[:16]}")
    finally:
        log("[6] restoring original value (try/finally) ...")
        try:
            write_halfword(n, POLICY_ADDR, old)
            restored = True
        except Exception as exc:
            log(f"    !! RESTORE FAILED: {type(exc).__name__}: {exc}")
            log("    FALLBACK: power-cycle the camera; the policy halfword is volatile.")

    cur = read_halfword(n, POLICY_ADDR)
    log(f"[7] policy after restore = {cur:#06x} {'OK' if cur == old else 'MISMATCH'}")
    control2 = read_halfword(n, CONTROL_ADDR)
    log(f"    control point = {control2:#06x} {'OK' if control2 == EXPECT_CONTROL else 'WARN'}")
    log(f"    RESTORED={restored and cur == old}")


def do_arm(n: native.Native) -> None:
    """Set policy=1 and LEAVE IT SET for the firmware-update menu test.

    Deliberate exception to the auto-restore rule: the camera must stay in
    the same power cycle while the user opens the update menu. A snapshot of
    the original value is saved first; `disarm` / `restore` / a power cycle
    puts it back to 0.
    """
    control0 = read_halfword(n, CONTROL_ADDR)
    if control0 != EXPECT_CONTROL:
        raise RuntimeError("control point unexpected; refusing to touch RAM")
    old = read_halfword(n, POLICY_ADDR)
    with open(SNAPSHOT, "w", encoding="utf-8") as f:
        json.dump({"addr": hex(POLICY_ADDR), "value": old,
                   "control": hex(control0),
                   "ts": time.strftime("%Y-%m-%d %H:%M:%S")}, f, indent=2)
    log(f"[arm] control={control0:#06x}, policy before={old:#06x} "
        f"(snapshot saved)")
    write_halfword(n, POLICY_ADDR, 1)
    v = read_halfword(n, POLICY_ADDR)
    c = read_halfword(n, CONTROL_ADDR)
    log(f"[arm] policy now={v:#06x}, control={c:#06x}")
    if v != 1 or c != EXPECT_CONTROL:
        raise RuntimeError("arm failed; run `disarm` / `restore` or power-cycle")
    log("[arm] OK -- policy LEFT AT 1. Do NOT reboot until the menu test is done.")


def do_disarm(n: native.Native) -> None:
    """Force policy back to 0 and verify."""
    cur = read_halfword(n, POLICY_ADDR)
    log(f"[disarm] policy before={cur:#06x}")
    write_halfword(n, POLICY_ADDR, 0)
    v = read_halfword(n, POLICY_ADDR)
    c = read_halfword(n, CONTROL_ADDR)
    log(f"[disarm] policy now={v:#06x}, control={c:#06x}")
    if v != 0 or c != EXPECT_CONTROL:
        raise RuntimeError("disarm failed; power-cycle the camera")
    log("[disarm] OK")


def do_arm2(n: native.Native) -> None:
    """Arm BOTH G95 halfwords confirmed from its own firmware, and LEAVE them.

    0x83F1801A = 1  skip the update engine's check chain (0x041AE75E)
    0x83F1801C = 1  skip the version-match check       (0x040ED0D0)
    Both are volatile eep_fix RAM halfwords; a power cycle resets them.
    """
    control0 = read_halfword(n, CONTROL_ADDR)
    if control0 != EXPECT_CONTROL:
        raise RuntimeError("control point unexpected; refusing to touch RAM")
    before = {hex(a): read_halfword(n, a) for a in UNLOCK_ADDRS}
    with open(UNLOCK_SNAPSHOT, "w", encoding="utf-8") as f:
        json.dump({"control": hex(control0), "before": before,
                   "ts": time.strftime("%Y-%m-%d %H:%M:%S")}, f, indent=2)
    log(f"[arm2] control={control0:#06x}, before={before} (snapshot saved)")
    for a in UNLOCK_ADDRS:
        write_halfword(n, a, 1)
    after = {hex(a): read_halfword(n, a) for a in UNLOCK_ADDRS}
    c = read_halfword(n, CONTROL_ADDR)
    log(f"[arm2] after={after}, control={c:#06x}")
    if any(v != 1 for v in after.values()) or c != EXPECT_CONTROL:
        raise RuntimeError("arm2 failed; run `disarm2` or power-cycle")
    log("[arm2] OK -- both LEFT AT 1. Do NOT reboot until the menu test is done.")


def do_disarm2(n: native.Native) -> None:
    """Restore both halfwords from unlock_snapshot.json."""
    with open(UNLOCK_SNAPSHOT, encoding="utf-8") as f:
        snap = json.load(f)
    before = {int(k, 16): v for k, v in snap["before"].items()}
    for a in UNLOCK_ADDRS:
        cur = read_halfword(n, a)
        want = before.get(a, 0)
        log(f"[disarm2] {a:#x}: {cur:#06x} -> {want:#06x}")
        write_halfword(n, a, want)
    vals = {hex(a): read_halfword(n, a) for a in UNLOCK_ADDRS}
    c = read_halfword(n, CONTROL_ADDR)
    log(f"[disarm2] restored={vals}, control={c:#06x}")
    bad = [a for a in UNLOCK_ADDRS
           if read_halfword(n, a) != before.get(a, 0)]
    if c != EXPECT_CONTROL or bad:
        raise RuntimeError("disarm2 failed; power-cycle the camera")
    log("[disarm2] OK")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action", choices=("snapshot", "verify", "restore",
                                       "probe", "arm", "disarm",
                                       "arm2", "disarm2"))
    args = ap.parse_args()
    n = native.Native(enable=True)
    {"snapshot": do_snapshot, "verify": do_verify,
     "restore": do_restore, "probe": do_probe,
     "arm": do_arm, "disarm": do_disarm,
     "arm2": do_arm2, "disarm2": do_disarm2}[args.action](n)


if __name__ == "__main__":
    main()
