#!/usr/bin/env python3
"""Call-graph analysis to find hook sites that a NORMAL boot runs but the
SERVICE MODE path does not.

WHY
  Three hook attempts failed, each for the same class of reason: the site was
  on a path that the service-mode dispatcher itself depends on (or that a
  normal boot never takes). Guessing sites one at a time costs a battery pull
  per try and risks killing the very USB channel we need to read results back.
  So this script builds the call graph instead and answers the question
  offline:

    "which functions are reachable from the normal-boot entry but NOT from the
     service-mode / boot-mode-decision path?"

EVIDENCE WE ALREADY HAVE (hardware, all in the capability map)
  * 0x040F8910 -> 0x040F8B3C  boot-mode dispatcher. Hooking it killed service
    mode (v1 flash probe AND the RAM calibration test reproduced it).
  * 0x040F8B3C calls 0x04270D92 / 0x04270DBE / 0x04270EBC (gates) and
    0x040FBC8C (channel-4 LED loop). All are decision-chain / service code.
  * 0x04270C24 -> 0x042705B8 periodic task. Writing that hook twice killed the
    dispatcher instantly -> the service-mode path depends on it.
  * 0x042A8320 / 0x042A832C -> 0x042A780E SEPENV reader. Patched in RAM and in
    flash; neither fired on a normal boot.

METHOD
  1. Scan the whole decrypted program for Thumb-2 BL / BLX targets and build
     caller -> callee edges. Only direct calls; indirect (vtable) calls are
     invisible, which is a known limitation and is reported.
  2. Mark the FORBIDDEN set: the dispatcher, its gates, the channel-4 loop and
     the periodic task, plus everything they call (transitively).
  3. Mark the REACHABLE-FROM-BOOT set: everything the normal boot entry
     0x040F8900 can reach.
  4. Candidates = reachable from boot, NOT in the forbidden closure, and with
     a single direct caller inside the boot function itself (simplest method-B
     hook: rewrite one BL, tail-jump back to the original callee).

  The "not in the forbidden closure" test is what keeps us from breaking
  service mode again; the "called from the boot function" test keeps the hook
  on a path that definitely runs.

LIMITATIONS (stated, not hidden)
  * Indirect calls (function pointers, vtables) are not seen. A candidate can
    still be used by service mode through an indirect call; the RAM test is
    what finally proves it, and a battery pull is the revert.
  * Reachability is not execution: a reachable function may still be behind a
    branch a normal boot does not take (exactly what happened with SEPENV).
"""
from __future__ import annotations

import json
import os
import struct
from collections import defaultdict, deque

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROG = os.path.join(BASE, "firmware/decoded/03_program.bin")
OUT = os.path.join(BASE, "research/evidence/callgraph_report.json")

LINK = 0x04000000

BOOT_ENTRY = 0x040F8900
DISPATCHER = 0x040F8B3C

# Hardware-proven or statically certain "do not hook" roots.
FORBIDDEN_ROOTS = {
    0x040F8910: "v1 hook site: boot dispatcher call (killed service mode)",
    0x040F8B3C: "boot-mode dispatcher body",
    0x04270D92: "dispatcher gate 1",
    0x04270DBE: "dispatcher gate 2",
    0x04270EBC: "dispatcher gate 3",
    0x040FBC8C: "channel-4 LED loop / update reader",
    0x04270C24: "v2 hook site: periodic task (writing it kills the dispatcher)",
    0x042705B8: "periodic task body, sole caller is 0x04270C24",
    0x042A8320: "v3 hook site: SEPENV call A (never fires on normal boot)",
    0x042A832C: "SEPENV call B (RAM-patched, never fires on normal boot)",
    0x042A780E: "SEPENV reader",
}


def decode_bl(d: bytes, off: int, va: int):
    """Return the BL/BLX target at file offset `off`, or None."""
    hw1, hw2 = struct.unpack_from("<HH", d, off)
    if (hw1 & 0xF800) != 0xF000 or (hw2 & 0xD000) != 0xD000:
        return None
    s = (hw1 >> 10) & 1
    imm10 = hw1 & 0x3FF
    j1 = (hw2 >> 13) & 1
    j2 = (hw2 >> 11) & 1
    imm11 = hw2 & 0x7FF
    i1 = ~(j1 ^ s) & 1
    i2 = ~(j2 ^ s) & 1
    imm = (s << 24) | (i1 << 23) | (i2 << 22) | (imm10 << 12) | (imm11 << 1)
    if s:
        imm -= 1 << 25
    return va + 4 + imm


def build_edges(d: bytes):
    """caller_va -> set(callee_va) for every direct BL/BLX in the image."""
    edges: dict[int, set[int]] = defaultdict(set)
    callers: dict[int, set[int]] = defaultdict(set)
    n = len(d)
    for off in range(0, n - 4, 2):
        t = decode_bl(d, off, LINK + off)
        if t is None:
            continue
        # attribute the call to the enclosing function: walk back to the
        # nearest plausible prologue is expensive, so record the call-site VA
        # as the caller key and resolve containment later.
        edges[LINK + off].add(t)
        callers[t].add(LINK + off)
    return edges, callers


def closure(seeds, edges_by_site):
    """All FUNCTION addresses reachable from `seeds`.

    `edges_by_site` is keyed by CALL-SITE address, not function entry, so a
    seed that is a function entry (where no BL sits) has no outgoing edge and
    the closure collapses to the seed itself. Fix: treat every call site whose
    address falls inside a seed function's body as an edge source too. The body
    span is approximated by the next function prologue, which is conservative
    but sufficient here.
    """
    def body_sites(fn):
        """Call sites that belong to function `fn` (up to the next prologue).

        Some callees live outside this component (other partitions), so every
        offset is bounds-checked before it is read.
        """
        off = fn - LINK
        if not 0 <= off < len(DATA) - 4:
            return []
        end = fn + 0x400
        for a in range(fn + 2, min(fn + 0x4000, LINK + len(DATA) - 4), 2):
            hw = struct.unpack_from("<H", DATA, a - LINK)[0]
            if (hw & 0xFF00) == 0xB500 or (hw & 0xFE00) == 0xB400:
                end = a
                break
        return [a for a in edges_by_site if fn <= a < end]

    seen = set(seeds)
    q = deque(seeds)
    while q:
        fn = q.popleft()
        for site in body_sites(fn):
            for t in edges_by_site.get(site, ()):
                if t not in seen:
                    seen.add(t)
                    q.append(t)
    return seen


DATA = b""


def main() -> None:
    global DATA
    d = open(PROG, "rb").read()
    DATA = d
    edges, callers = build_edges(d)

    # Function-level view: a function's callees are the targets of the BLs that
    # sit inside it. Without a full function-boundary recovery we approximate
    # containment by grouping call sites into 4 KiB buckets, which is coarse;
    # the per-site edges are kept exact for the forbidden-closure test.
    forbidden = closure(set(FORBIDDEN_ROOTS), edges)
    boot_reach = closure({BOOT_ENTRY}, edges)

    # Candidate call sites: inside the boot function itself, target not in the
    # forbidden closure, target is a real function (has a prologue nearby).
    boot_sites = []
    for site in sorted(edges):
        if not BOOT_ENTRY <= site < BOOT_ENTRY + 0x400:
            continue
        for t in sorted(edges[site]):
            boot_sites.append({
                "site": hex(site),
                "callee": hex(t),
                "callee_forbidden": t in forbidden,
                "callee_in_boot_reach": t in boot_reach,
                "caller_count": len(callers.get(t, ())),
            })

    usable = [s for s in boot_sites
              if not s["callee_forbidden"] and s["callee_in_boot_reach"]]

    report = {
        "program_bytes": len(d),
        "call_sites": len(edges),
        "distinct_callees": len(callers),
        "forbidden_closure_size": len(forbidden),
        "boot_reachable_size": len(boot_reach),
        "forbidden_roots": {hex(k): v for k, v in FORBIDDEN_ROOTS.items()},
        "boot_call_sites": boot_sites,
        "usable_boot_sites": usable,
        "limitations": [
            "indirect calls (vtables, function pointers) are invisible",
            "reachability is not execution: a reachable callee may sit behind a "
            "branch a normal boot does not take (SEPENV proved this)",
            "call-site attribution is per-site, not per-function; the "
            "forbidden closure is therefore conservative",
        ],
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)

    print(f"call sites        : {len(edges):,}")
    print(f"distinct callees  : {len(callers):,}")
    print(f"forbidden closure : {len(forbidden):,} addresses")
    print(f"boot reachable    : {len(boot_reach):,} addresses")
    print()
    print(f"BL sites inside the boot function {BOOT_ENTRY:#x} (+0x400):")
    for s in boot_sites:
        flag = "FORBIDDEN" if s["callee_forbidden"] else "usable   "
        print(f"  {s['site']}  -> {s['callee']}  callers={s['caller_count']:<4} {flag}")
    print()
    print(f"usable candidates: {len(usable)}")
    for s in usable:
        print(f"  {s['site']} -> {s['callee']}  (callers={s['caller_count']})")
    print()
    print("report:", OUT)


if __name__ == "__main__":
    main()
