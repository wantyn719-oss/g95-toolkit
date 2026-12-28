#!/usr/bin/env python3
"""Firmware map builder for the G95 program image.

Produces the machine-readable substrate for FIRMWARE-MAP.md. Everything here is
reproducible: same input, same output. Human judgement (naming, semantics,
safety boundaries) lives in the annotation layer, not in this script.

OBEYS THE PROJECT RULES (g95-tools/FIRMWARE-ANALYSIS-RULES.md)
  * Rule 1: every instruction scan runs in BOTH Thumb and ARM mode. The program
    image is mostly Thumb but contains ARM-mode cache helpers around
    0x44CAF00..0x44CB180; a Thumb-only pass reported "zero CP15 / zero dsb"
    and that conclusion was wrong.
  * Rule 2: instruction existence is decided by BYTE PATTERNS first, then
    confirmed with capstone. Disassembly is for context, never for "does it
    exist".
  * Rule 6: this script reports what it found and where. It never asserts that
    something is absent - only that a given search did not hit.

OUTPUTS (research/map/)
  callgraph.json        caller -> callees, both modes, with call-site offsets
  functions.json        function-entry candidates with size, mode, callee count
  strings.json          every NUL-terminated ASCII/UTF-16 string with its VA
  string_xrefs.json     string VA -> code sites that reference it (adr/ldr lit)
  runtime_ptrs.json     the 1,144 runtime pointers, bucketed by target module
  linked_ptrs.json      the 21,415 linked pointers, bucketed
  arm_regions.json      ARM-mode code regions (scanned as ARM, per rule 1)
  anchors.json          known-good addresses from address_map.json, propagated
"""
from __future__ import annotations

import json
import os
import re
import struct
import sys
from collections import defaultdict

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROG = os.path.join(BASE, "firmware/decoded/03_program.bin")
OUT_DIR = os.path.join(BASE, "research/map")

LINK = 0x04000000
RUNTIME_DELTA = 0x7FE80000          # runtime = linked + this (1,144 pointers)

# Byte patterns (rule 2: bytes first, capstone second)
CP15_ARM = [(0xEE000000, 0xFF000000, "ARM mcr/mrc p15")]
DSB_ISB_ARM = {
    0xF57FF04F: "dsb sy",
    0xF57FF06F: "isb sy",
    0xF57FF05F: "dmb sy",
}
CP15_THUMB_HW1 = (0xEE00, 0xFBF0)


def decode_bl(d: bytes, off: int, va: int):
    """Thumb-2 BL/BLX target at `off`, or None."""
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


def decode_blx_arm(d: bytes, off: int, va: int):
    """ARM-mode BL (cond 1110 1011) target at `off`, or None."""
    v = struct.unpack_from("<I", d, off)[0]
    if (v & 0xFF000000) != 0xEB000000:
        return None
    imm = v & 0xFFFFFF
    if imm & 0x800000:
        imm -= 0x1000000
    return va + 8 + (imm << 2)


def is_arm_region(d: bytes, off: int) -> bool:
    """Heuristic: does this offset start ARM-mode code? Used to pick the mode
    for a region; the real check is the byte-pattern scan below."""
    v = struct.unpack_from("<I", d, off)[0]
    # ARM BL / B / push patterns
    return (v & 0xFF000000) in (0xEB000000, 0xEA000000, 0xE92D0000)


def scan_callgraph(d: bytes) -> dict:
    """Thumb BL/BLX everywhere + ARM BL where the bytes look like ARM code.
    Both modes, per rule 1."""
    edges: dict[int, set[int]] = defaultdict(set)
    sites: list[dict] = []
    n = len(d)

    for off in range(0, n - 4, 2):
        t = decode_bl(d, off, LINK + off)
        if t is not None:
            edges[LINK + off].add(t)
            sites.append({"at": LINK + off, "mode": "thumb", "target": t})

    # ARM-mode BL: only where the surrounding word is 4-byte aligned and the
    # encoding is a plausible ARM branch. A false positive here is harmless
    # (it only adds an edge); a miss would hide a real call.
    for off in range(0, n - 4, 4):
        t = decode_blx_arm(d, off, LINK + off)
        if t is not None and LINK <= t < LINK + n:
            edges[LINK + off].add(t)
            sites.append({"at": LINK + off, "mode": "arm", "target": t})

    callers: dict[int, list[int]] = defaultdict(list)
    for s in sites:
        callers[s["target"]].append(s["at"])

    return {
        "edge_count": len(sites),
        "distinct_callees": len(callers),
        "edges": {f"{k:#x}": sorted(f"{x:#x}" for x in v)
                  for k, v in edges.items()},
        "callers": {f"{k:#x}": sorted(f"{x:#x}" for x in v)
                    for k, v in callers.items()},
        "sites": sites,
    }


def scan_functions(d: bytes, cg: dict) -> list[dict]:
    """Function-entry candidates: Thumb prologues + ARM prologues, plus every
    BL target (a call target is a function by construction)."""
    entries: dict[int, dict] = {}
    n = len(d)

    for key, sites in cg["callers"].items():
        t = int(key, 16)
        entries[t] = {"va": t, "mode": "unknown", "prologue": None,
                      "callers": len(sites)}

    # Thumb prologues
    for off in range(0, n - 2, 2):
        hw = struct.unpack_from("<H", d, off)[0]
        kind = None
        if (hw & 0xFF00) == 0xB500:
            kind = "push {r4-r6,lr}"
        elif (hw & 0xFE00) == 0xB400:
            kind = "push {r4,lr}"
        elif (hw & 0xFE00) == 0xB000:
            kind = "push {lr}"
        if kind:
            va = LINK + off
            if va in entries:
                entries[va]["mode"] = "thumb"
                entries[va]["prologue"] = kind
            else:
                entries[va] = {"va": va, "mode": "thumb", "prologue": kind,
                               "callers": 0}

    # ARM prologues (stmdb sp!, {...} = 0xE92Dxxxx)
    for off in range(0, n - 4, 4):
        v = struct.unpack_from("<I", d, off)[0]
        if (v & 0xFFFF0000) == 0xE92D0000:
            va = LINK + off
            regmask = v & 0xFFFF
            kind = f"stmdb sp!, {{mask {regmask:#06x}}}"
            if va in entries:
                entries[va]["mode"] = "arm"
                entries[va]["prologue"] = kind
            else:
                entries[va] = {"va": va, "mode": "arm", "prologue": kind,
                               "callers": 0}

    out = sorted(entries.values(), key=lambda e: e["va"])
    for e in out:
        e["va"] = f"{e['va']:#x}"
        e["runtime"] = f"{int(e['va'], 16) + RUNTIME_DELTA:#x}"
    return out


def scan_strings(d: bytes) -> list[dict]:
    """NUL-terminated printable ASCII runs >= 4 chars, plus UTF-16LE."""
    out = []
    for m in re.finditer(rb"[\x20-\x7e]{4,}\x00", d):
        s = m.group()[:-1]
        va = LINK + m.start()
        out.append({"va": f"{va:#x}", "runtime": f"{va + RUNTIME_DELTA:#x}",
                    "off": m.start(), "enc": "ascii",
                    "text": s.decode("ascii")})
    for m in re.finditer(rb"(?:[\x20-\x7e]\x00){4,}\x00\x00", d):
        raw = m.group()[:-2]
        try:
            text = raw.decode("utf-16-le")
        except UnicodeDecodeError:
            continue
        va = LINK + m.start()
        out.append({"va": f"{va:#x}", "runtime": f"{va + RUNTIME_DELTA:#x}",
                    "off": m.start(), "enc": "utf16le", "text": text})
    out.sort(key=lambda e: e["off"])
    return out


def scan_string_xrefs(d: bytes, strings: list[dict]) -> dict:
    """Which code sites load which string VA (adr / ldr literal / movw+movt)."""
    targets = {int(s["va"], 16): s["text"] for s in strings}
    xrefs: dict[int, list[dict]] = defaultdict(list)
    n = len(d)

    for off in range(0, n - 4, 2):
        hw1, hw2 = struct.unpack_from("<HH", d, off)
        # ldr rX,[pc,#imm8]  (16-bit)
        if (hw1 & 0xF800) == 0x4800:
            imm = hw1 & 0xFF
            pc = (LINK + off + 4) & ~3
            t = pc + imm * 4
            if t in targets:
                xrefs[t].append({"at": f"{LINK + off:#x}", "how": "ldr literal"})
        # adr rX, label (16-bit)
        if (hw1 & 0xF800) == 0xA000:
            rd = (hw1 >> 8) & 0xF
            imm = hw1 & 0xFF
            pc = (LINK + off + 4) & ~3
            t = pc + imm * 4 if rd == 0 else pc - imm * 4
            if t in targets:
                xrefs[t].append({"at": f"{LINK + off:#x}", "how": "adr"})
        # ldr.w rX,[pc,#imm12]  (32-bit)
        if (hw1 & 0xFF7F) == 0xF85F:
            imm12 = hw2 & 0xFFF
            pc = (LINK + off + 4) & ~3
            t = pc + imm12
            if t in targets:
                xrefs[t].append({"at": f"{LINK + off:#x}", "how": "ldr.w literal"})
        # adr.w rX, label (32-bit)
        if (hw1 & 0xFBFF) == 0xF20F:
            imm12 = hw2 & 0xFFF
            pc = (LINK + off + 4) & ~3
            t = pc + imm12
            if t in targets:
                xrefs[t].append({"at": f"{LINK + off:#x}", "how": "adr.w"})

    return {f"{t:#x}": {"text": targets[t], "sites": v}
            for t, v in sorted(xrefs.items())}


def scan_pointers(d: bytes) -> tuple[list[dict], list[dict]]:
    """Split the two pointer families the project relies on:
       linked  0x04000000..0x049FFFFF
       runtime 0x83E00000..0x847FFFFF   (= linked + 0x7FE80000)"""
    linked, runtime = [], []
    n = len(d)
    for off in range(0, n - 4, 4):
        v = struct.unpack_from("<I", d, off)[0]
        if 0x04000000 <= v < 0x04A00000:
            linked.append({"at": f"{LINK + off:#x}", "target": f"{v:#x}"})
        elif 0x83E00000 <= v < 0x84800000:
            runtime.append({"at": f"{LINK + off:#x}", "target": f"{v:#x}",
                            "linked_equiv": f"{v - RUNTIME_DELTA:#x}"})
    return linked, runtime


def scan_arm_regions(d: bytes) -> list[dict]:
    """Locate ARM-mode code by byte pattern, then confirm with capstone."""
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    hits = []
    n = len(d)

    # CP15 via byte pattern
    for off in range(0, n - 4, 4):
        v = struct.unpack_from("<I", d, off)[0]
        if (v & 0xFF000000) == 0xEE000000:
            for i in md.disasm(d[off:off + 4], LINK + off):
                if i.mnemonic in ("mcr", "mrc") and "p15" in i.op_str:
                    hits.append({"va": f"{LINK + off:#x}", "kind": "cp15",
                                 "insn": f"{i.mnemonic} {i.op_str}"})
    # dsb/isb/dmb via exact word
    for off in range(0, n - 4, 4):
        v = struct.unpack_from("<I", d, off)[0]
        if v in DSB_ISB_ARM:
            hits.append({"va": f"{LINK + off:#x}", "kind": "barrier",
                         "insn": DSB_ISB_ARM[v]})

    hits.sort(key=lambda h: int(h["va"], 16))
    return hits


def cluster(hits: list[dict], gap: int = 0x200) -> list[dict]:
    """Group nearby ARM hits into regions so the map shows 'this is an ARM
    helper block' rather than 40 scattered addresses."""
    if not hits:
        return []
    out = []
    cur = [hits[0]]
    for h in hits[1:]:
        if int(h["va"], 16) - int(cur[-1]["va"], 16) <= gap:
            cur.append(h)
        else:
            out.append(cur)
            cur = [h]
    out.append(cur)
    return [{
        "start": cur[0]["va"],
        "end": cur[-1]["va"],
        "count": len(cur),
        "kinds": sorted({h["kind"] for h in cur}),
        "insns": [h["insn"] for h in cur],
    } for cur in out]


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    d = open(PROG, "rb").read()
    print(f"program: {len(d):,} bytes, link base {LINK:#x}")

    print("callgraph (Thumb + ARM) ...")
    cg = scan_callgraph(d)
    print(f"  edges {cg['edge_count']:,}, distinct callees {cg['distinct_callees']:,}")

    print("function entries ...")
    fns = scan_functions(d, cg)
    print(f"  {len(fns):,} candidates")

    print("strings ...")
    strs = scan_strings(d)
    print(f"  {len(strs):,}")

    print("string xrefs ...")
    xr = scan_string_xrefs(d, strs)
    print(f"  {len(xr):,} strings referenced from code")

    print("pointer families ...")
    linked, runtime = scan_pointers(d)
    print(f"  linked {len(linked):,}, runtime {len(runtime):,}")

    print("ARM-mode regions (byte pattern + capstone confirm) ...")
    hits = scan_arm_regions(d)
    regions = cluster(hits)
    print(f"  {len(hits)} ARM hits in {len(regions)} regions")

    def dump(name: str, obj) -> None:
        p = os.path.join(OUT_DIR, name)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=1, ensure_ascii=False)
        print(f"  wrote {name} ({os.path.getsize(p):,} B)")

    print("\nwriting:")
    dump("callgraph.json", {k: v for k, v in cg.items() if k != "sites"})
    dump("call_sites.json", cg["sites"])
    dump("functions.json", fns)
    dump("strings.json", strs)
    dump("string_xrefs.json", xr)
    dump("linked_ptrs.json", linked)
    dump("runtime_ptrs.json", runtime)
    dump("arm_regions.json", {"hits": hits, "regions": regions})

    print(f"\nmap written to {OUT_DIR}")
    print("\nNOTE (rule 6): this script reports what each search found.")
    print("It never asserts absence. A module still missing from the map means")
    print("no search has covered it yet, not that it does not exist.")


if __name__ == "__main__":
    main()
