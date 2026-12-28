#!/usr/bin/env python3
"""Lint: hand-typed 4-character tag constants whose byte order is wrong.

WHY (two incidents of the same class in this project)
  2026-12-10  selector log label came out as `DRH:` instead of `HDR:` - a hand-typed
              tag had its movw/movt halves swapped (incident_2026-12-10_log_label_drh.json).
  2026-12-19  r10 font loader carried FONT_MAGIC = 0x46393547 for 'G95F' (correct LE value
              0x46353947).  Caught by the simulator (every install would have been refused on the
              camera).  Fixed by deriving the constant from the bytes.

RULES
  1. A module-level `NAME = 0xXXXXXXXX  # ... 'TAG4'` (or "TAG4") must equal the little-endian OR the
     big-endian packing of the quoted tag.  Anything else is a mistyped constant -> FAIL.
  2. File-facing tags (NAME contains `FONT` and `MAGIC`, i.e. compared against bytes read from the SD
     card or written to a log file) must be the LITTLE-ENDIAN packing, because ARM loads the first
     file byte into the low byte.  The historical RAM-only state magics keep their big-endian
     "hex reads like the tag" convention; both sides of those compares use the same constant.

Usage: python g95-tools/g95_tag_lint.py g95-tools/g95_nova_v10_0_zh_build_r10.py [more files...]
Exit 0 = clean, 1 = at least one suspicious constant.  Pure text check, nothing is imported or run.

Known legacy finding (left as is, the old builder stays untouched): g95_lut_probe2_build.py
MAGIC = 0x54324C55 for 'LUT2' - a RAM-only magic of the 2026-12-09 site probe that compares against
itself, so the order never mattered; it is not part of any later build chain.
"""
from __future__ import annotations

import re
import sys

LINE_TAG = re.compile(r"^(\w+)\s*=\s*0x([0-9A-Fa-f]{8})\b[^\n]*?#\s*[^\n]*?'([!-~]{4})'", re.M)
LINE_TAG_DQ = re.compile(r"^(\w+)\s*=\s*0x([0-9A-Fa-f]{8})\b[^\n]*?#\s*[^\n]*?\"([!-~]{4})\"", re.M)
DERIVED = re.compile(r"int\.from_bytes\(")


def scan(text: str, name: str) -> list[str]:
    out = []
    for pat in (LINE_TAG, LINE_TAG_DQ):
        for const, val, tag in pat.findall(text):
            v = int(val, 16)
            raw = tag.encode("ascii")
            le, be = int.from_bytes(raw, "little"), int.from_bytes(raw, "big")
            where = f"{name}: {const} = 0x{val.upper()}  tag '{tag}'"
            if v not in (le, be):
                out.append(f"MISTYPED (neither byte order) {where}  LE={le:#010x} BE={be:#010x}")
            elif "FONT" in const and "MAGIC" in const and v != le:
                out.append(f"FILE TAG NOT LITTLE-ENDIAN       {where}  LE={le:#010x}")
    return out


def main(argv: list[str]) -> int:
    files = argv[1:]
    if not files:
        print(__doc__)
        return 2
    bad: list[str] = []
    n = 0
    for f in files:
        text = open(f, encoding="utf-8", errors="replace").read()
        # a line that derives the value from bytes carries its tag in the derivation, not in a hex literal
        hits = scan("\n".join(l for l in text.split("\n") if not DERIVED.search(l)), f.replace("\\", "/").rsplit("/", 1)[-1])
        n += len(hits)
        bad += hits
    for b in bad:
        print("FAIL", b)
    print(f"{('TAG LINT FAIL: %d suspicious constant(s)' % len(bad)) if bad else 'TAG LINT PASS'} "
          f"({len(files)} file(s), {n} finding(s))")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
