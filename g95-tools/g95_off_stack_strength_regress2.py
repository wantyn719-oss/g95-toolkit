#!/usr/bin/env python3
"""Focused regression check for the 'stack LUT OFF + RIGHT' bug (normal menu + Peek dual tab), v2.

Runs the REAL installer and the REAL key stub of a built plugin in Unicorn:
  0. The installer must actually install (7 hooks) - a refused install may never look like a "pass".
  1. Normal NOVA menu Page 1 Row 4 (胶片与色彩 -> 叠加强度): S_LUT2_STR_B=0, press RIGHT / SET
     must be a strict no-op (strength, stack film, LUT_ON, LUT_VER and the auto-save generation unchanged).
  2. Same row with the stack ON: RIGHT steps +10 %, 100 % -> OFF, film kept, LUT_VER and cfg-gen bumped.
  3. Peek dual-tab stack strength: same no-op when S_LUT2_STR_B=0.

Differences from g95_off_stack_strength_regress.py (kept unchanged as the r9 evidence):
  - supports the r10+ external font (puts G95FONT.BIN on the virtual SD before building the sim);
  - asserts that the installer really installed the hooks (the v1 tool could pass on a stock camera);
  - adds the stack-ON stepping checks and the auto-save generation counter.

Usage: python g95-tools/g95_off_stack_strength_regress2.py [suffix]   # default r10
Exit 0 only if every check passes.  Expected: r9 FAIL (hardware bug3), r10 PASS.
"""
from __future__ import annotations

import importlib
import os
import struct
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))


def main() -> int:
    suffix = sys.argv[1] if len(sys.argv) > 1 else "r10"
    B = importlib.import_module(f"g95_nova_v10_0_zh_build_{suffix}")
    V = importlib.import_module(f"g95_nova_v10_0_zh_verify_{suffix}")
    if hasattr(B, "OUT_FONT"):                                   # r10+: second SD file = the font
        V.FONT_FILE = open(B.OUT_FONT, "rb").read()
    blob = open(B.OUT, "rb").read()
    prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    uc, vfs, meta = V.make_sim(blob, prog)
    V.run_fn(uc, B.INST_VA)
    failures = []
    key_word = struct.unpack("<I", uc.mem_read(B.KEY_SITE, 4))[0]
    installed = V.decode_thumb_bl(B.KEY_SITE, key_word) == B.KEY_STUB_VA
    print(f"[{suffix}] installer installed key hook: {installed}")
    if not installed:
        print("FAIL: installer did not install - nothing below is a valid test")
        return 1

    def u32(va: int) -> int:
        return struct.unpack("<I", uc.mem_read(va, 4))[0]

    def st_u32(off: int) -> int:
        return u32(B.STATE_VA + off)

    def st_b(off: int) -> int:
        return uc.mem_read(B.STATE_VA + off, 1)[0]

    def menu(peek: int, tab: int, row: int) -> None:
        uc.mem_write(B.STATE_VA + B.V2.S_SW30, struct.pack("<I", 0x100 & B.SW30_MASK))
        meta["sw30"] = 0x100
        uc.mem_write(B.STATE_VA + B.V2.S_FLAGS, struct.pack("<I", 1))
        uc.mem_write(B.STATE_VA + B.V2.S_PAGE, struct.pack("<I", 1))
        uc.mem_write(B.STATE_VA + B.V2.S_ROW, struct.pack("<I", row))
        uc.mem_write(B.STATE_VA + B.S_PEEK_B, bytes([peek]))
        uc.mem_write(B.STATE_VA + B.S_LUT_TAB_B, bytes([tab]))
        uc.mem_write(B.STATE_VA + B.V2.S_LUT_ON, struct.pack("<I", 1))
        uc.mem_write(B.STATE_VA + B.V2.S_LUT_VER, struct.pack("<I", 500))
        uc.mem_write(B.BG_CFG_GEN_VA, struct.pack("<I", 100))

    def snap() -> tuple:
        return (st_b(B.S_LUT2_STR_B), st_b(B.S_LUT2_FILM_B), st_u32(B.V2.S_LUT_ON), st_u32(B.V2.S_LUT_VER),
                u32(B.BG_CFG_GEN_VA))

    # 1) Normal menu, Row 4, stack OFF: RIGHT x3 + SET must be strict no-ops (film 0 and film 7).
    for film in (0, 7):
        menu(0, 0, 4)
        uc.mem_write(B.STATE_VA + B.S_LUT2_FILM_B, bytes([film]))
        uc.mem_write(B.STATE_VA + B.S_LUT2_STR_B, b"\x00")
        before = snap()
        for key in (0x02, 0x02, 0x02, 0x10):
            V.press_key(uc, meta, key)
        got, want = snap(), before
        print(f"normal_menu_row4 off(film {film})+RIGHTx3,SET: got (str,film,on,ver,gen)={got} want={want}")
        if got != want:
            failures.append(f"normal menu Row4 stack OFF (film {film}) + RIGHT/SET changed state: {got} != {want}")

    # 2) Normal menu, Row 4, stack ON: RIGHT 10->20->30, then 100 -> OFF (film kept), each one dirty.
    menu(0, 0, 4)
    uc.mem_write(B.STATE_VA + B.S_LUT2_FILM_B, bytes([3]))
    uc.mem_write(B.STATE_VA + B.S_LUT2_STR_B, bytes([1]))
    before = snap()
    for key in (0x02, 0x02):
        V.press_key(uc, meta, key)
    got = snap()
    want = (3, 3, 1, before[3] + 2, before[4] + 2)
    print(f"normal_menu_row4 10%+RIGHTx2:            got (str,film,on,ver,gen)={got} want={want}")
    if got != want:
        failures.append(f"normal menu Row4 stack ON + RIGHT stepped wrongly: {got} != {want}")
    uc.mem_write(B.STATE_VA + B.S_LUT2_STR_B, bytes([10]))
    before = snap()
    V.press_key(uc, meta, 0x02)
    got, want = snap(), (0, 3, 1, before[3] + 1, before[4] + 1)
    print(f"normal_menu_row4 100%+RIGHT -> OFF:      got (str,film,on,ver,gen)={got} want={want}")
    if got != want:
        failures.append(f"normal menu Row4 100 % + RIGHT must switch the stack OFF and keep the film: {got} != {want}")

    # 3) Peek dual tab, stack OFF: RIGHT must be a strict no-op.
    menu(1, 1, 1)
    uc.mem_write(B.STATE_VA + B.S_LUT2_FILM_B, bytes([0]))
    uc.mem_write(B.STATE_VA + B.S_LUT2_STR_B, b"\x00")
    before = snap()
    for key in (0x02, 0x02, 0x10):
        V.press_key(uc, meta, key)
    got, want = snap(), before
    print(f"peek_dual_tab off+RIGHTx2,SET:           got (str,film,on,ver,gen)={got} want={want}")
    if got != want:
        failures.append(f"Peek dual tab stack OFF + RIGHT/SET changed state: {got} != {want}")

    if failures:
        for f in failures:
            print("FAIL:", f)
        return 1
    print(f"PASS: [{suffix}] normal menu Row4 and Peek dual-tab stack OFF+RIGHT/SET are strict no-ops; ON steps correctly")
    return 0


if __name__ == "__main__":
    sys.exit(main())
