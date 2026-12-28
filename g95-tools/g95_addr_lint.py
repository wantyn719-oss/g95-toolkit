#!/usr/bin/env python3
"""Fail on hand-typed program runtime addresses in builder scripts.

Program runtime is link + 0x7FE80000 (0x83E80000 base). A literal such as
0x842D11C8 is the *common* runtime (+0x80000000), not the program runtime;
using it silently reads a different code location. Builders must call
g95_addr.program_link_to_runtime() instead of writing the runtime value.

Scans g95-tools/*_build.py by default; --all scans every g95_*.py.
The loader/plugin/state tail 0x847C0000..0x847F0000 is allowed because those
are the project's own RAM addresses, not program code.
"""
from __future__ import annotations

import argparse
import ast
import glob
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(BASE, "g95-tools")

PROGRAM_RT_LO = 0x83E80000
PROGRAM_RT_HI = 0x847C0000          # loader/plugin/state tail starts here

def scan(path: str) -> list[tuple[int, str, int]]:
    """Only integer constants in code; comments and docstrings are ignored."""
    source = open(path, "r", encoding="utf-8", errors="replace").read()
    tree = ast.parse(source, filename=path)
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, int):
            val = node.value
            if PROGRAM_RT_LO <= val < PROGRAM_RT_HI:
                hits.append((node.lineno, f"{val:#010x}", val))
    return hits


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*")
    ap.add_argument("--all", action="store_true",
                    help="scan every g95_*.py, not only *_build.py")
    args = ap.parse_args()

    if args.files:
        files = args.files
    elif args.all:
        files = sorted(glob.glob(os.path.join(TOOLS, "g95_*.py")))
    else:
        files = sorted(glob.glob(os.path.join(TOOLS, "g95_*_build.py")))

    bad = 0
    for path in files:
        hits = scan(path)
        if not hits:
            continue
        bad += len(hits)
        print(f"{os.path.basename(path)}:")
        for lineno, text, val in hits:
            print(f"  line {lineno}: {text}  (program runtime range)")
    if bad:
        print(f"\nADDRESS LINT FAIL: {bad} hand-typed program runtime literal(s)")
        print("use g95_addr.program_link_to_runtime(link) instead; "
              "see: python g95_addr.py --resolve <link>")
        return 1
    print(f"ADDRESS LINT PASS: {len(files)} file(s), no hand-typed program runtime literals")
    return 0


if __name__ == "__main__":
    sys.exit(main())
