#!/usr/bin/env python3
"""RAM-only probe: does the 0xE003 key-value handler run in NORMAL mode?

Hook site (link): 0x040F9040   original `77 f1 5b fe` = bl 0x4270CFA
  message loop: 0x040F903A cmp r0,#3 -> 0x040F903E ldr r0,[r4,#0xC]
                0x040F9040 bl 0x4270CFA   (key value -> action table)
This is a cold path (only on a key event), unlike the early receive call
0x040F9018 that bricked the rxprobe image.

Mechanism (all RAM, no flash):
  hook 0x83F79040 -> bl 0x04940000 (bridge at physical 0x847C0000)
  bridge writes MAGIC1, flushes, jumps to payload at 0x847C0800
  payload = probe31's hardware-verified FS write sequence, retargeted:
      parse A:\\G95W.TXT -> open-write (r3=1,[sp]=1) -> write 32 bytes
      -> close -> open-read -> read back -> close -> flush
      -> tail-jump 0x840F0CFB (original callee 0x4270CFA | 1)
  The 32-byte record is `E003PROBE...`; if the file changes after a normal
  boot + key press, the 0xE003 handler runs in normal mode.

Revert: battery pull 5-10 s (RAM only). `--restore` writes the original hook
halfwords back; the bridge/payload are inert without the hook.

Usage:
  python g95_e003_probe.py --selftest
  python g95_e003_probe.py --install --confirm   # camera in service mode
  python g95_e003_probe.py --restore             # optional, before battery pull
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

HOOK_VA = 0x040F9040
HOOK_PHYS = HOOK_VA + 0x7FE80000          # 0x83F79040
HOOK_ORIG = bytes.fromhex("77f15bfe")     # bl 0x4270CFA
CALLEE_VA = 0x04270CFA
CALLEE_RT = CALLEE_VA + 0x7FE80000        # 0x840F0CFA
BRIDGE_PHYS = 0x847C0000
BRIDGE_SIZE = 0x60
PAYLOAD_PHYS = 0x847C0800
PAYLOAD_SIZE = 0x400
PATH_REL = 0x200
WRITE_REL = 0x240
RECORD = b"E003PROBE" + b"\x00" * 23     # 32 bytes
CONTROL = 0x80208000
EXPECT_CONTROL = 0x2BFE
OUT_DIR = os.path.join(BASE, "archive/experiments/e003_probe")
REPORT = os.path.join(OUT_DIR, "e003_probe_report.json")
SNAPSHOT = os.path.join(OUT_DIR, "e003_probe_snapshot.json")


def build() -> dict:
    bridge, blen = P31.assemble(list(P31.BRIDGE_SRC), 0x047C0000,
                                BRIDGE_SIZE, "bridge")
    src = list(P31.PAYLOAD_SRC)
    if "movw r12, #0x0C03" not in src:
        raise SystemExit("payload tail-jump line not found")
    src[src.index("movw r12, #0x0C03")] = "movw r12, #0x0CFB"
    payload, plen = P31.assemble(src, 0x047C0800, PAYLOAD_SIZE, "payload")
    if plen > PATH_REL:
        raise SystemExit(f"payload code {plen:#x} overlaps path {PATH_REL:#x}")
    payload = bytearray(payload)
    path = P31.PATH_BYTES
    if PATH_REL + len(path) > WRITE_REL:
        raise SystemExit("path overlaps record")
    payload[PATH_REL:PATH_REL + len(path)] = path
    if WRITE_REL + len(RECORD) > PAYLOAD_SIZE:
        raise SystemExit("record overruns payload")
    payload[WRITE_REL:WRITE_REL + len(RECORD)] = RECORD
    if payload[:plen] != payload[:plen]:
        raise SystemExit("code region changed by data")
    hook = P31.encode_bl(HOOK_VA, 0x04940000)
    assert len(hook) == 4
    return {
        "bridge": bytes(bridge),
        "payload": bytes(payload),
        "hook": hook,
        "bridge_len": blen,
        "payload_len": plen,
        "path": path.decode("latin1"),
        "record": RECORD.decode("latin1"),
    }


def report(b: dict) -> dict:
    return {
        "hook_va": hex(HOOK_VA),
        "hook_phys": hex(HOOK_PHYS),
        "hook_orig": HOOK_ORIG.hex(),
        "hook_new": b["hook"].hex(),
        "callee": hex(CALLEE_VA),
        "tail_jump": hex(CALLEE_RT | 1),
        "bridge_phys": hex(BRIDGE_PHYS),
        "bridge_len": b["bridge_len"],
        "bridge_sha256": hashlib.sha256(b["bridge"]).hexdigest(),
        "payload_phys": hex(PAYLOAD_PHYS),
        "payload_len": b["payload_len"],
        "payload_sha256": hashlib.sha256(b["payload"]).hexdigest(),
        "path": b["path"],
        "record": b["record"],
    }


def selftest() -> int:
    b = build()
    r = report(b)
    print(json.dumps(r, indent=2))
    # tail-jump instruction check
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
    code = b["payload"][:b["payload_len"]]
    ins = list(Cs(CS_ARCH_ARM, CS_MODE_THUMB).disasm(code, 0x847C0800))
    last = [(i.mnemonic, i.op_str) for i in ins[-4:]]
    print("last instructions:", last)
    assert any(m == "movw" and "0xcfb" in o for m, o in last), last
    assert any(m == "movt" and "0x840f" in o for m, o in last), last
    assert any(m == "bx" and o in ("r12", "ip") for m, o in last), last
    print("SELFTEST PASS")
    return 0


def _write_halfword(n, probe, addr: int, value: int) -> None:
    r = probe.cmd(n, 0x9C, struct.pack("<IH", addr, value))
    if r[3] != 0x01 or any(r[4:14]):
        raise RuntimeError(f"0x9C rejected at {addr:#x}={value:#06x}: {r.hex()}")
    back = probe.read_halfword(n, addr)
    if back != value:
        raise RuntimeError(f"read-back mismatch {addr:#x}: {value:#06x} != {back:#06x}")


def _write_block(n, probe, phys: int, data: bytes, label: str) -> None:
    if phys & 1:
        raise SystemExit(f"{label}: unaligned address")
    for off in range(0, len(data), 2):
        value = struct.unpack_from("<H", data, off)[0]
        _write_halfword(n, probe, phys + off, value)
    print(f"wrote {label}: {len(data)} B at {phys:#x}")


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
    # snapshot hook + bridge/payload area
    hook_block = n.read_block(HOOK_PHYS & ~0x3FF)
    hook_off = HOOK_PHYS & 0x3FF
    hook_before = hook_block[hook_off:hook_off + 4]
    bridge_before = n.read_block(BRIDGE_PHYS)[:BRIDGE_SIZE]
    payload_before = n.read_block(PAYLOAD_PHYS)[:PAYLOAD_SIZE]
    snap = {
        "hook_phys": hex(HOOK_PHYS),
        "hook_before": hook_before.hex(),
        "bridge_before": bridge_before.hex(),
        "payload_before_sha256": hashlib.sha256(payload_before).hexdigest(),
    }
    with open(SNAPSHOT, "w", encoding="utf-8") as f:
        json.dump(snap, f, indent=2)
    if hook_before != HOOK_ORIG:
        raise SystemExit(f"hook bytes changed: {hook_before.hex()} != {HOOK_ORIG.hex()}")
    print(f"hook before = {hook_before.hex()} (expected {HOOK_ORIG.hex()})")
    # write bridge + payload, then the hook (second halfword first)
    _write_block(n, probe, BRIDGE_PHYS, b["bridge"], "bridge")
    _write_block(n, probe, PAYLOAD_PHYS, b["payload"], "payload")
    new_hook = b["hook"]
    h0, h1 = struct.unpack("<HH", new_hook)
    _write_halfword(n, probe, HOOK_PHYS + 2, h1)
    _write_halfword(n, probe, HOOK_PHYS, h0)
    # verify
    bridge_after = n.read_block(BRIDGE_PHYS)[:BRIDGE_SIZE]
    payload_after = n.read_block(PAYLOAD_PHYS)[:PAYLOAD_SIZE]
    hook_block2 = n.read_block(HOOK_PHYS & ~0x3FF)
    hook_after = hook_block2[hook_off:hook_off + 4]
    ok = (bridge_after == b["bridge"] and payload_after == b["payload"]
          and hook_after == new_hook)
    ctl2 = struct.unpack("<H", n.read_block(CONTROL)[:2])[0]
    rep = report(b)
    rep.update({
        "installed": ok,
        "hook_after": hook_after.hex(),
        "control_after": hex(ctl2),
        "bridge_after_sha256": hashlib.sha256(bridge_after).hexdigest(),
        "payload_after_sha256": hashlib.sha256(payload_after).hexdigest(),
    })
    with open(REPORT, "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=2)
    print(json.dumps(rep, indent=2))
    if not ok:
        raise SystemExit("verification FAILED")
    print("\nINSTALLED (RAM only).")
    print("Next: unplug USB, power OFF normally, power ON normally,")
    print("press the shutter / a few keys, power OFF, move the card to the PC.")
    print("Then read A:\\G95W.TXT (expect E003PROBE at offset 0).")
    print("Finally pull the battery 5-10 s to clear the RAM patch.")
    return 0


def restore() -> int:
    import g95_native as native
    import g95_policy_probe as probe
    snap = json.load(open(SNAPSHOT, encoding="utf-8"))
    n = native.Native(enable=True)
    ctl = struct.unpack("<H", n.read_block(CONTROL)[:2])[0]
    if ctl != EXPECT_CONTROL:
        raise SystemExit("not in service mode")
    h = bytes.fromhex(snap["hook_before"])
    h0, h1 = struct.unpack("<HH", h)
    _write_halfword(n, probe, HOOK_PHYS + 2, h1)
    _write_halfword(n, probe, HOOK_PHYS, h0)
    back = n.read_block(HOOK_PHYS & ~0x3FF)[HOOK_PHYS & 0x3FF:][:4]
    print(f"hook restored: {back.hex()} (expected {h.hex()})")
    if back != h:
        raise SystemExit("restore verification FAILED")
    print("RESTORED. The bridge/payload are inert without the hook; "
          "a battery pull clears them too.")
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
