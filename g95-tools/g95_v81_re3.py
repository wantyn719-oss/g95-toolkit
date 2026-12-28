#!/usr/bin/env python3
"""Check G95 qid->key switch (0x04370D00..0x04370EA0) and find p_recording() via 0x05EC4EB8 / REC_START."""
from __future__ import annotations

import os
import re
import struct
import sys

from capstone import CS_ARCH_ARM, CS_MODE_THUMB, Cs

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE_DIR, "g95-tools"))
import g95_addr as A                                              # noqa: E402

PROG = open(os.path.join(BASE_DIR, "firmware/decoded/03_program.bin"), "rb").read()
BASE = A.PROGRAM_LINK_BASE
MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)


def dis(va: int, n: int = 80) -> None:
    off = va - BASE
    for ins in MD.disasm(PROG[off:off + n], va):
        print(f"  {ins.address:#010x}: {ins.bytes.hex():<10} {ins.mnemonic} {ins.op_str}")


def main() -> None:
    print("=== 1. G95 qid->key SWITCH AROUND 0x04370D80..0x04370EA0 ===")
    dis(0x04370E60, 0x50)

    print("\n=== 2. FIND p_recording() VIA GX80-LIKE GETTER OR REC_STATE ===")
    # Check 0x05EC4EB8 xrefs (read by 0x04334084 next to current_movie)
    pat = struct.pack("<I", 0x05EC4EB8)
    print("  refs to 0x05ec4eb8:", [hex(BASE + m.start()) for m in re.finditer(re.escape(pat), PROG)])
    # Also check 0x043340e1 ('lcdevf_venus_LCDIF(s_before_movie:%d->current_movie:%d)') code right before it!
    # Search for string 'AVIO_AUDIO_Rec_S' or 'movie_rec_start' or 'IsMovieRec'
    for m in re.finditer(b"movie_rec|MovieRec|is_movie|IsMovie|rec_now|RecNow", PROG, re.I):
        a = BASE + m.start()
        s = PROG[m.start():m.start() + 48].split(b"\x00")[0]
        print(f"  {a:#010x}: {s!r}")

    print("\n=== 3. CHECK 0x04334010..0x04334084 (caller/setter of s_before_movie/current_movie) ===")
    dis(0x04334020, 0x64)


if __name__ == "__main__":
    main()
