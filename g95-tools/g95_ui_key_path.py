#!/usr/bin/env python3
"""G95 postboot1 UI event loop / hook point static check (read-only).

Why: the minimal in-camera LUT toggle needs a UI hook. This tool locks the
static facts so a later build cannot silently patch the wrong bytes:

  - UI loop at 0x47F002C: r0=0x79, r1=&event, bl 0x41F3850
  - event struct is 0x14 bytes; type at +8
  - hook point 0x47F0034 original bytes 05 99 14 22
  - dispatcher 0x47F9C5C and its tbb table
  - event type literal 0x6D106 (NOT a confirmed Playback key)

Run: python g95-tools/g95_ui_key_path.py
No camera, no SD card, no writes.
"""
from __future__ import annotations

import os
import struct
import sys

from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB

from g95_addr import PROGRAM_LINK_BASE, POSTBOOT_LINK_BASE

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FW = os.path.join(BASE, "firmware", "decoded")
POST = os.path.join(FW, "05_postboot1.bin")
PROG = os.path.join(FW, "03_program.bin")

MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)


def _read_at(data: bytes, base: int, addr: int, n: int) -> bytes:
    off = addr - base
    if off < 0 or off + n > len(data):
        raise ValueError(f"address out of range: {addr:#x} (+{n})")
    return data[off:off + n]


def _expect(name: str, got, want, fails: list[str]) -> None:
    ok = got == want
    print(f"{'PASS' if ok else 'FAIL'} {name}: {got!r}" + ("" if ok else f" != {want!r}"))
    if not ok:
        fails.append(name)


def _disasm(data: bytes, base: int, addr: int, n: int = 8):
    off = addr - base
    return list(MD.disasm(data[off:off + n], addr))


def _insn_text(ins) -> str:
    return f"{ins.mnemonic} {ins.op_str}".strip()


def main() -> int:
    fails: list[str] = []

    post = open(POST, "rb").read()
    prog = open(PROG, "rb").read()

    # 1) UI loop: getter call and the 4-byte hook window.
    _expect("loop r0=0x79", _read_at(post, POSTBOOT_LINK_BASE, 0x047F002C, 2),
            bytes.fromhex("7920"), fails)
    _expect("loop r1=sp+0x14", _read_at(post, POSTBOOT_LINK_BASE, 0x047F002E, 2),
            bytes.fromhex("05a9"), fails)
    ins = _disasm(post, POSTBOOT_LINK_BASE, 0x047F0030)
    _expect("loop bl getter", _insn_text(ins[0]) if ins else "?", "bl #0x41f3850", fails)
    _expect("getter entry bytes", _read_at(prog, PROGRAM_LINK_BASE, 0x041F3850, 4),
            bytes.fromhex("ba00b8f1"), fails)
    _expect("hook point original", _read_at(post, POSTBOOT_LINK_BASE, 0x047F0034, 4),
            bytes.fromhex("05991422"), fails)
    _expect("loop mov r5,r0", _read_at(post, POSTBOOT_LINK_BASE, 0x047F0038, 2),
            bytes.fromhex("0546"), fails)
    _expect("loop mov r0,sp", _read_at(post, POSTBOOT_LINK_BASE, 0x047F003A, 2),
            bytes.fromhex("6846"), fails)
    ins = _disasm(post, POSTBOOT_LINK_BASE, 0x047F003C)
    _expect("loop memcpy call", _insn_text(ins[0]) if ins else "?",
            "blx #0x41a91f4", fails)

    # 2) Event type literal and dispatcher subtraction base.
    _expect("type literal 0x6D106",
            struct.unpack("<I", _read_at(post, POSTBOOT_LINK_BASE, 0x047F00D8, 4))[0],
            0x6D106, fails)
    _expect("type base -0x6D101",
            struct.unpack("<I", _read_at(post, POSTBOOT_LINK_BASE, 0x047F00DC, 4))[0],
            0xFFF92EFF, fails)

    # 3) Dispatcher and tbb table.
    _expect("dispatcher head", _read_at(post, POSTBOOT_LINK_BASE, 0x047F9C5C, 4),
            bytes.fromhex("494a8168"), fails)
    _expect("tbb opcode", _read_at(post, POSTBOOT_LINK_BASE, 0x047F9C66, 4),
            bytes.fromhex("dfe801f0"), fails)
    table = _read_at(post, POSTBOOT_LINK_BASE, 0x047F9C6A, 8)
    _expect("tbb table", table, bytes.fromhex("04070a13130d1000"), fails)

    # 4) Decode the table targets. The first two instructions at each target are
    #    normally `ldr r0,[r0,#0xc]` + `b.w handler`; index 3/4 are `bx lr`.
    print("\nevent type -> handler (static):")
    for idx, delta in enumerate(table):
        typ = 0x6D101 + idx
        target = 0x047F9C6A + 2 * delta
        insns = _disasm(post, POSTBOOT_LINK_BASE, target)
        if insns and insns[0].mnemonic == "bx" and insns[0].op_str == "lr":
            desc = "no-op (bx lr)"
        elif (len(insns) >= 2 and insns[0].mnemonic == "ldr"
              and insns[1].mnemonic in ("b.w", "b")):
            desc = insns[1].op_str.lstrip("#")
        else:
            desc = f"invalid/unexpected ({_insn_text(insns[0]) if insns else '?'})"
        print(f"  {typ:#08x} idx{idx} -> {desc}")

    print("\nNOTE: 0x6D106 is NOT a confirmed Playback key;")
    print("      see research/map/g95-ui-key-path.md before using it as a trigger.")

    if fails:
        print(f"\nFAIL: {len(fails)} check(s): {', '.join(fails)}")
        return 1
    print("\ng95_ui_key_path: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
