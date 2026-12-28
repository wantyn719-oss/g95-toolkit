#!/usr/bin/env python3
"""Locate a SAFE hook site for the G95 Stage-2 loader (offline).

Criteria derived from NOVA (frxncyyy/nova) and our two failed probes:

  * NOT the boot mode dispatcher call at 0x040F8910 (v1 broke service mode
    and channel-4 blind flash)
  * NOT a periodic / high-frequency task such as 0x04270C24 (v2 caused a
    black screen with repeating lens/motor noise)
  * runs ONCE, AFTER the dispatcher, during the early init sequence
  * hook via method B: rewrite ONE BL, stub tail-jumps back to the original
    callee with LR preserved -> the callee itself is untouched

Both independent emulators (g95_mini_emu.py, g95_emulator_check.py) already
proved the stub logic is correct; TAIL 0x940000 is writable RAM (proved by
g95_ram_probe.py). The only remaining unknown is WHICH function to hook.
"""
from __future__ import annotations

import json
import os

from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROG = os.path.join(BASE, "firmware/decoded/03_program.bin")
OUT = os.path.join(BASE, "research/evidence/hook_candidates.json")

LINK = 0x04000000
BOOT_ENTRY = 0x040F8910
DISPATCHER = 0x040F8B3C
SCAN_LEN = 0x1000

# Sites that must never be hooked again (hardware-verified failures).
FORBIDDEN_CALLS = {
    0x040F8910: "boot dispatcher call site (v1: broke service mode + channel 4)",
    0x04270C24: "periodic task (v2: black screen + lens/motor retries)",
    0x042705B8: "runtime GPIO poll function body",
    0x040F8B3C: "boot mode dispatcher body",
}
# Boot-mode decision chain - keep the hook OUT of this subtree.
BOOT_CHAIN = {
    0x04270DBE, 0x04270E30, 0x04270E60, 0x0435B530,
    0x040FBC8C, 0x0419ACC6,
}


def main() -> None:
    d = open(PROG, "rb").read()
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    off = BOOT_ENTRY - LINK
    insns = list(md.disasm(d[off:off + SCAN_LEN], BOOT_ENTRY))

    calls = []
    for i in insns:
        if i.mnemonic in ("bl", "blx") and "#" in i.op_str:
            try:
                target = int(i.op_str.split("#")[1].strip(), 0)
            except ValueError:
                continue
            calls.append({
                "at": i.address, "bytes": i.bytes.hex(" "),
                "size": i.size, "target": target,
                "is_dispatcher": target == DISPATCHER,
            })

    disp_idx = next((k for k, c in enumerate(calls) if c["is_dispatcher"]), None)
    if disp_idx is None:
        raise SystemExit("dispatcher BL not found in scan window")

    before = calls[:disp_idx + 1]
    after = calls[disp_idx + 1:]

    candidates = []
    for rank, c in enumerate(after, start=1):
        t = c["target"]
        notes = []
        if t in BOOT_CHAIN:
            notes.append("inside boot-mode decision chain - avoid")
        if c["at"] in FORBIDDEN_CALLS:
            notes.append(FORBIDDEN_CALLS[c["at"]])
        if t == DISPATCHER:
            notes.append("dispatcher")
        usable = not notes
        candidates.append({
            "rank": rank,
            "hook_at": hex(c["at"]),
            "original_bl": c["bytes"],
            "callee": hex(t),
            "callee_file_off": hex(t - LINK),
            "notes": notes,
            "usable": usable,
            "method": "B: rewrite this BL to 'bl stub'; stub tail-jumps to callee",
        })

    report = {
        "program_sha256": __import__("hashlib").sha256(d).hexdigest(),
        "boot_entry": hex(BOOT_ENTRY),
        "dispatcher": hex(DISPATCHER),
        "scan_len": hex(SCAN_LEN),
        "calls_before_and_including_dispatcher": [
            {"at": hex(c["at"]), "target": hex(c["target"]),
             "bytes": c["bytes"]} for c in before],
        "calls_after_dispatcher_count": len(after),
        "candidates": candidates,
        "usable_count": sum(1 for c in candidates if c["usable"]),
        "criteria": [
            "runs once at boot, AFTER the boot mode dispatcher",
            "outside the boot-mode decision chain",
            "not a periodic / high-frequency task",
            "method B: only one 4-byte BL is rewritten, callee untouched",
            "loader itself must wait until the system is stable (NOVA: UI app 1 / live-view 0x18 / postboot1 / 0.6 s)",
            "crash-loop breaker + hold-DISP-to-skip + no-card zero-side-effect return",
        ],
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)

    print("dispatcher BL at:", hex(before[-1]["at"]) if before else "n/a")
    print("calls AFTER dispatcher:", len(after),
          "| usable candidates:", report["usable_count"])
    print()
    for c in candidates[:20]:
        print(f"  #{c['rank']:<2} hook {c['hook_at']}  bl {c['original_bl']}  "
              f"-> callee {c['callee']} (file {c['callee_file_off']})  "
              f"usable={c['usable']}"
              + (f"  notes={c['notes']}" if c["notes"] else ""))
    print()
    print("report:", OUT)


if __name__ == "__main__":
    main()
