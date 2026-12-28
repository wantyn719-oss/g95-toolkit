#!/usr/bin/env python3
"""Single source of truth for G95 address spaces. NEVER hand-calculate.

Three spaces exist and mixing them caused every brick so far:

  program link      0x04000000 + off   (component-internal addresses)
  program runtime   0x83E80000 + off   (= link + 0x7FE80000)
  common / postboot 0x04xxxxxx         (PC-relative BL targets; runtime = +0x80000000)

Use these functions everywhere; do not add constants in build scripts.
Run `python g95_addr.py` for the self-test.
"""
from __future__ import annotations

import argparse
import json
import sys

PROGRAM_LINK_BASE = 0x04000000
PROGRAM_RT_BASE = 0x83E80000
PROGRAM_RT_OFFSET = 0x7FE80000

POSTBOOT_LINK_BASE = 0x04000000 + 0x7F0000      # 0x047F0000 (postboot1)
POSTBOOT_RT_BASE = 0x847F0000
POSTBOOT_RT_OFFSET = 0x80000000                  # runtime = common + 0x80000000

LOADER_BRIDGE_RT = 0x847C0000
LOADER_PAYLOAD_RT = 0x847C0800
PLUGIN_LOAD_RT = 0x847D0000
PROGRAM_TAIL_FILE_OFF = 0x940000                 # bridge file offset
PAYLOAD_FILE_OFF = 0x940800


def program_link_to_runtime(link: int) -> int:
    return (link + PROGRAM_RT_OFFSET) & 0xFFFFFFFF


def runtime_to_program_link(rt: int) -> int:
    return (rt - PROGRAM_RT_OFFSET) & 0xFFFFFFFF


def program_common_to_runtime(common: int) -> int:
    """For BL targets assembled in the program's common (0x04xxxxxx) space."""
    return (common + 0x80000000) & 0xFFFFFFFF


def runtime_to_program_common(rt: int) -> int:
    return (rt - 0x80000000) & 0xFFFFFFFF


def postboot_common_to_runtime(common: int) -> int:
    return (common + POSTBOOT_RT_OFFSET) & 0xFFFFFFFF


def runtime_to_postboot_common(rt: int) -> int:
    return (rt - POSTBOOT_RT_OFFSET) & 0xFFFFFFFF


def selftest() -> None:
    # Known-good values from AGENTS.md / hardware probes.
    cases = [
        ("program link->runtime hook", program_link_to_runtime(0x040F9060), 0x83F79060),
        ("program link->runtime fs_mount", program_link_to_runtime(0x042E986E), 0x8416986E),
        ("program link->runtime dcache", program_link_to_runtime(0x044CAF3C), 0x8434AF3C),
        ("program link->runtime icache", program_link_to_runtime(0x044CB110), 0x8434B110),
        ("program link->runtime flush", program_link_to_runtime(0x043C285E), 0x8424285E),
        ("program common->runtime parse", program_common_to_runtime(0x041FF534), 0x841FF534),
        ("program common->runtime open", program_common_to_runtime(0x04168268), 0x84168268),
        ("postboot1 common->runtime bridge", postboot_common_to_runtime(0x047C0000), 0x847C0000),
        ("postboot1 common->runtime old bug", postboot_common_to_runtime(0x04940000), 0x84940000),
        ("program runtime->link roundtrip", runtime_to_program_link(0x8434B110), 0x044CB110),
        ("program common roundtrip", runtime_to_program_common(0x841FF534), 0x041FF534),
        ("postboot common roundtrip", runtime_to_postboot_common(0x847C0000), 0x047C0000),
    ]
    bad = 0
    for name, got, want in cases:
        ok = got == want
        print(f"{'OK  ' if ok else 'FAIL'} {name}: got {got:#010x}, want {want:#010x}")
        bad += 0 if ok else 1
    if bad:
        raise SystemExit(f"{bad} address-model self-test failure(s)")
    print("g95_addr self-test PASS")


def resolve(link: int) -> dict:
    """Return every relevant view of a program link address."""
    rt = program_link_to_runtime(link)
    return {
        "link": f"{link:#010x}",
        "program_runtime": f"{rt:#010x}",
        "program_common_runtime": f"{program_common_to_runtime(link):#010x}",
        "file_offset": f"{(link - PROGRAM_LINK_BASE) & 0xFFFFFFFF:#x}",
        "reverse_link": f"{runtime_to_program_link(rt):#010x}",
    }


def resolve_main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        prog="g95_addr.py --resolve",
        description="Resolve program link addresses with the project address model")
    ap.add_argument("addresses", nargs="+", help="link address, e.g. 0x042D11C8")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    out = []
    for s in args.addresses:
        link = int(s, 0)
        rec = resolve(link)
        out.append(rec)
        if not args.json:
            print(f"input link            {rec['link']}")
            print(f"  program runtime     {rec['program_runtime']}  (link + 0x7FE80000)")
            print(f"  common runtime      {rec['program_common_runtime']}  (link + 0x80000000, BL-target space)")
            print(f"  program file offset {rec['file_offset']}")
            print(f"  reverse link        {rec['reverse_link']}")
    if args.json:
        print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--resolve":
        raise SystemExit(resolve_main(sys.argv[2:]))
    selftest()
