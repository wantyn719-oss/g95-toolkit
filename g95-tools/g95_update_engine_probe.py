#!/usr/bin/env python3
"""EXPERIMENTAL / DO NOT RUN (2026-12-10): calling the engine from the key
message loop deadlocked before any flash write (incident_2026-12-10_engine_from_keyloop_hang.json).
Kept for reference; use the official Playback/menu path.

Call the G95 firmware update engine from the normal-mode key hook (RAM only).

Why: the Playback update prompt is documented as unreliable. The update engine
0x0419ACC6 is the same code the menu/blind-flash paths use; it takes TWO
arguments (r0=block, r1=callback context):
  r0 +0x00 = path string pointer
  r0 +0x0C = mode (2 = normal update, protects eep_adj; 3 = dangerous, never use)
  r0 +0x24/+0x28 = 0 (use engine defaults)
  r1 = callback struct {arg, fn}; NULL is explicitly handled and skips the
       progress callback (verified at 0x0419ADEC: cbz r0 -> no callback).
We hook 0x040F9060 (stock bl 0x04270C02; fires in normal mode, proven by
probe8) to a RAM stub at 0x847C0000 that builds the block, calls the engine,
stores the return code at 0x847C0D80, sets a one-shot guard at 0x847C0D84, and
tail-jumps to the original key scan.

Procedure (the policy is volatile and must stay in the SAME power session):
  1. camera in service mode, USB connected; run `arm2` (policy=1)
  2. `apply` here (installs the RAM stub/hook)
  3. unplug USB -> camera exits service mode into the normal UI (no power off)
  4. half-press the shutter -> hook fires -> engine flashes A:\\G95__V13.bin
  5. the camera reboots into the new base; do not power off during the flash
RAM only: a battery pull reverts; the official rescue stays on the PC.

Usage (camera in service mode, USB connected):
  python g95_update_engine_probe.py check
  python g95_update_engine_probe.py apply
  # unplug USB, half-press shutter; the engine runs (may reboot)
  python g95_update_engine_probe.py status
  python g95_update_engine_probe.py restore
"""
from __future__ import annotations

import argparse
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g95_native as native                                       # noqa: E402
import g95_policy_probe as probe                                  # noqa: E402
from g95_probe3_build import encode_bl                             # noqa: E402

DELTA = 0x83E80000 - 0x04000000
HOOK_VA = 0x040F9060
HOOK_PHYS = HOOK_VA + DELTA                  # 0x83F79060
HOOK_STOCK = bytes.fromhex("77f1cffd")       # bl 0x04270C02
STUB_VA = 0x04940000                         # CPU virtual / link
STUB_PHYS = STUB_VA + DELTA                  # 0x847C0000
STUB_SIZE = 0x100
PATH_VA = 0x04940E80                         # CPU virtual
PATH_PHYS = PATH_VA + DELTA                  # 0x847C0E80
PATH = b"A:" + bytes([92]) + b"G95__V13.bin" + bytes([0])
STATUS_VA = 0x04940D80
STATUS_PHYS = STATUS_VA + DELTA              # 0x847C0D80
GUARD_PHYS = STATUS_PHYS + 4                 # 0x847C0D84 one-shot
ENGINE_RT = 0x0419ACC6 + 0x7FE80000          # 0x8401ACC6
KEY_RT = 0x04270C02 + 0x7FE80000             # 0x840F0C02
CONTROL_ADDR = 0x80208000
EXPECT_CONTROL = 0x2BFE


def asm(src: list[str], addr: int) -> bytes:
    from keystone import Ks, KS_ARCH_ARM, KS_MODE_THUMB
    enc, _ = Ks(KS_ARCH_ARM, KS_MODE_THUMB).asm("\n".join(src), addr)
    if enc is None:
        raise SystemExit("assembly failed")
    return bytes(enc)


def mm(reg: str, value: int) -> list[str]:
    return [f"movw {reg}, #0x{value & 0xFFFF:04x}",
            f"movt {reg}, #0x{(value >> 16) & 0xFFFF:04x}"]


def build_stub() -> bytes:
    src = [
        # 6 words = 24 B; with the 0x40 block the engine entry stays 8-byte
        # aligned (AAPCS public interface).
        "push {r0-r4, lr}",
        "sub sp, #0x40",
        # zero the 0x2c parameter block
        "mov r0, sp",
        "movs r1, #0x2c",
        "movs r2, #0",
        "zero:",
        "strb r2, [r0]",
        "adds r0, #1",
        "subs r1, #1",
        "bne zero",
        # [0] = path pointer
        *mm("r0", PATH_PHYS),
        "str r0, [sp]",
        # [0x0C] = mode 2 (normal update; never 3)
        "movs r0, #2",
        "str r0, [sp, #0xC]",
        # blind-flash caller at 0x040FBC8C sets r5=1 and stores it at +0x10
        # and +0x14; match those flags.
        "movs r0, #1",
        "str r0, [sp, #0x10]",
        "str r0, [sp, #0x14]",
        # one-shot guard: a second key must not re-enter the engine
        *mm("r3", GUARD_PHYS),
        "ldr r2, [r3]",
        "cmp r2, #0",
        "bne skip",
        "movs r2, #1",
        "str r2, [r3]",
        # call engine(block, NULL): the callback context is optional and the
        # engine explicitly skips it when r1 == 0 (0x0419ADEC cbz).
        "mov r0, sp",
        "movs r1, #0",
        *mm("r12", ENGINE_RT | 1),
        "blx r12",
        # status = engine return code
        *mm("r1", STATUS_PHYS),
        "str r0, [r1]",
        # on a negative return allow a retry; on success keep the one-shot
        "cmp r0, #0",
        "bge skip",
        "movs r2, #0",
        "str r2, [r3]",
        "skip:",
        "add sp, #0x40",
        "pop {r0-r4, lr}",
        *mm("r12", KEY_RT | 1),
        "bx r12",
    ]
    code = asm(src, STUB_VA)
    if len(code) > STUB_SIZE:
        raise SystemExit(f"stub too big {len(code):#x}")
    return code


def hw(code: bytes) -> list[int]:
    if len(code) & 1:
        code += b"\0"
    return [struct.unpack_from("<H", code, i)[0] for i in range(0, len(code), 2)]


def raw_write(n, addr: int, value: int) -> None:
    r = probe.cmd(n, 0x9C, struct.pack("<IH", addr, value))
    if r[3] != 0x01 or any(r[4:14]):
        raise RuntimeError(f"0x9C rejected at {addr:#x}={value:#06x}: {r.hex()}")
    back = probe.read_halfword(n, addr)
    if back != value:
        raise RuntimeError(f"read-back mismatch {addr:#x}: {value:#06x} != {back:#06x}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=("check", "apply", "status", "restore"))
    a = ap.parse_args()
    n = native.Native(enable=True)
    c = probe.read_halfword(n, CONTROL_ADDR)
    print(f"control {c:#06x} (expect {EXPECT_CONTROL:#06x})")
    if c != EXPECT_CONTROL:
        raise SystemExit("not in service mode")
    blk = n.read_block(HOOK_PHYS & ~0x3FF)
    off = HOOK_PHYS & 0x3FF
    cur = blk[off:off + 4]
    print(f"hook now  : {cur.hex(' ')}")
    print(f"hook stock: {HOOK_STOCK.hex(' ')}")
    st = struct.unpack("<I", bytes(n.read_block(STATUS_PHYS & ~0x3FF))[STATUS_PHYS & 0x3FF:][:4])[0] \
        if False else None
    if a.action == "check":
        stub = build_stub()
        print(f"stub len  : {len(stub):#x}")
        print(f"engine    : {ENGINE_RT:#x}  key tail {KEY_RT:#x}")
        print(f"path      : {PATH!r} @ {PATH_PHYS:#x}")
        return
    if a.action == "status":
        d = n.read_block(STATUS_PHYS & ~0x3FF)
        print(f"engine status: {struct.unpack_from('<I', d, STATUS_PHYS & 0x3FF)[0]:#010x}")
        return
    if a.action == "restore":
        for i, v in enumerate(hw(HOOK_STOCK)):
            raw_write(n, HOOK_PHYS + i * 2, v)
        print("hook restored")
        return
    # apply
    if cur != HOOK_STOCK:
        raise SystemExit("hook not stock; refusing")
    stub = build_stub()
    for i, v in enumerate(hw(stub)):
        raw_write(n, STUB_PHYS + i * 2, v)
    for i, v in enumerate(hw(PATH)):
        raw_write(n, PATH_PHYS + i * 2, v)
    raw_write(n, STATUS_PHYS, 0)
    raw_write(n, STATUS_PHYS + 2, 0)
    raw_write(n, GUARD_PHYS, 0)
    raw_write(n, GUARD_PHYS + 2, 0)
    new_bl = encode_bl(HOOK_VA, STUB_VA)
    for i, v in enumerate(hw(new_bl)):
        raw_write(n, HOOK_PHYS + i * 2, v)
    print("applied; now UNPLUG USB -> camera enters the normal UI (no power off)")
    print("then half-press the shutter; the engine flashes A:\\G95__V13.bin")
    print(f"new hook: {new_bl.hex(' ')}  status slot {STATUS_PHYS:#x}")


if __name__ == "__main__":
    main()
