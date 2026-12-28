#!/usr/bin/env python3
"""Record fs_write/read (0x42E8490) call arguments from RAM. Fully reversible.

WHY
  The G95 FS layer has no separate fs_read: 0x42E8490 handles both directions
  and picks one from the `mode` byte at [sp+0x3C] plus internal kernel state.
  Static analysis cannot settle which mode value means "read" because that
  slot is NOT written by every caller - at the 0x43C12CA call site the caller
  sets only sp+0 and sp+4, leaving sp+0x38/sp+0x3C holding whatever was on the
  stack. So the value has to be observed on hardware.

DESIGN
  Patch the FIRST instruction of 0x42E8490 (a 4-byte push.w {r4..fp,lr}) into
  bl <recorder>. The recorder saves r0-r3 and lr, copies six values into a
  fixed log block, restores everything, re-executes the original push.w, and
  returns - so the CPU lands at 0x42E8494 exactly as if nothing happened.
  All 17 call sites see identical behaviour.

  The recorder is assembled with keystone-engine, never hand-written. The first
  draft was hand-written hex and had six wrong encodings, caught only by a
  capstone round-trip. Every build is verified by disassembling the result and
  comparing it against the source.

ADDRESSES (runtime = linked + 0x7FE80000)
  target    0x42E8490 -> 0x84168490   first insn: 2d e9 f0 4f
  recorder  program offset 0x940400 -> 0x847C0400  (clear of probe8's stub at 0x940000)
  log       program offset 0x940500 -> 0x847C0500
  tail      0x42E8494 -> 0x84168494   where the patched bl returns

LOG SLOT (32 bytes, 16 slots, counter at +0x000)
  +0x00 r0 drive_h   +0x04 r1 buf    +0x08 r2 len   +0x0C r3 out
  +0x10 [sp+0x38] sync   +0x14 [sp+0x3C] mode   <-- the unknown we want
  +0x18 caller sp   +0x1C lr

REVERT
  battery pull (5-10 s), or `restore` which writes the original bytes back.
"""
from __future__ import annotations

import argparse
import json
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g95_native as native                                       # noqa: E402
import g95_policy_probe as probe                                  # noqa: E402
from g95_probe3_build import encode_bl                             # noqa: E402

LINK = 0x04000000
DELTA = 0x7FE80000


def rt(va: int) -> int:
    return va + DELTA


TARGET_VA = 0x042E8490
TARGET_RT = rt(TARGET_VA)                 # 0x84168490
ORIG_PUSH = bytes.fromhex("2de9f04f")     # push.w {r4..fp,lr}

REC_OFF = 0x940400
REC_LINKED = LINK + REC_OFF               # 0x04940100
REC_RT = rt(REC_LINKED)                   # 0x847C0100

LOG_OFF = 0x940500
LOG_LINKED = LINK + LOG_OFF               # 0x04940200
LOG_RT = rt(LOG_LINKED)                   # 0x847C0200

SLOTS = 16
SLOT_SIZE = 32
REC_SIZE = 0x60

CONTROL_ADDR = 0x80208000
EXPECT_CONTROL = 0x2BFE

OUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "research", "evidence")
SNAP = os.path.join(OUT_DIR, "fs_arg_recorder.json")

# Every halfword the script may write, all inside the two blank windows.
ALLOWED = frozenset(
    {TARGET_RT, TARGET_RT + 2} |
    {REC_RT + i for i in range(0, REC_SIZE, 2)} |
    {LOG_RT + i for i in range(0, 8 + SLOTS * SLOT_SIZE, 2)})

RECORDER_SRC = [
    "push.w {r0, r1, r2, r3, lr}",
    "ldr r0, [pc, #LIT]",              # -> LOG_RT, patched after assembly
    "ldr r1, [r0]",                    # counter
    "adds r2, r1, #1",
    "str r2, [r0]",
    "ands r2, r1, #0xf",               # slot index
    "lsls r3, r2, #5",                 # * 32
    "adds r0, r0, r3",
    "adds r0, r0, #8",                 # skip the counter
    "ldr r2, [sp, #0]",                # saved r0 = drive_h
    "str r2, [r0, #0]",
    "ldr r2, [sp, #4]",                # saved r1 = buf
    "str r2, [r0, #4]",
    "ldr r2, [sp, #8]",                # saved r2 = len
    "str r2, [r0, #8]",
    "ldr r2, [sp, #0xc]",              # saved r3 = out
    "str r2, [r0, #0xc]",
    "add r1, sp, #0x14",               # caller sp (5 regs pushed)
    "ldr r2, [r1, #0x38]",             # sync
    "str r2, [r0, #0x10]",
    "add r1, sp, #0x14",
    "ldr r2, [r1, #0x3c]",             # mode  <-- the unknown
    "str r2, [r0, #0x14]",
    "add r1, sp, #0x14",
    "str r1, [r0, #0x18]",             # caller sp
    "ldr r2, [sp, #0x10]",             # saved lr
    "str r2, [r0, #0x1c]",
    "pop.w {r0, r1, r2, r3, lr}",
    "push.w {r4, r5, r6, r7, r8, sb, sl, fp, lr}",   # the replaced insn
    "bx lr",
]


def build_recorder() -> bytes:
    """Assemble the recorder with keystone, patch the literal, verify with
    capstone. Returns exactly REC_SIZE bytes."""
    from keystone import Ks, KS_ARCH_ARM, KS_MODE_THUMB
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB

    ks = Ks(KS_ARCH_ARM, KS_MODE_THUMB)
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)

    enc, _ = ks.asm("\n".join(RECORDER_SRC).replace("#LIT", "#0"), REC_RT)
    code = bytearray(enc)

    while len(code) % 4:
        code.append(0)
    lit_off = len(code)
    code += struct.pack("<I", LOG_RT)

    patched = False
    for i in range(0, len(code) - 2, 2):
        hw = struct.unpack_from("<H", code, i)[0]
        if (hw & 0xF800) == 0x4800:            # ldr rX,[pc,#imm8]
            pc = (REC_RT + i + 4) & ~3
            delta = (REC_RT + lit_off) - pc
            if not (0 <= delta < 1024 and delta % 4 == 0):
                raise SystemExit(f"LOG literal out of range: {delta}")
            struct.pack_into("<H", code, i, 0x4800 | (delta // 4))
            patched = True
            break
    if not patched:
        raise SystemExit("could not find ldr r0,[pc,#imm] to patch")

    if len(code) > REC_SIZE:
        raise SystemExit(f"recorder too large: {len(code):#x} > {REC_SIZE:#x}")
    out = bytes(code) + bytes(REC_SIZE - len(code))

    def norm(s: str) -> str:
        """capstone drops redundant forms: `[r0,#0]` -> `[r0]`, `#0x8` -> `#8`,
        and `adds r0,r0,#8` -> `adds r0,#8`. Normalise both sides so the
        round-trip compares meaning, not spelling."""
        t = s.replace(" ", "").replace("#0x", "#").lower()
        return t.replace(",#0]", "]")

    def canonical(s: str) -> str:
        t = norm(s)
        for r in "0123456789":
            t = t.replace(f"addsr{r},#{r},", f"addsr{r},")
            t = t.replace(f"subsr{r},#{r},", f"subsr{r},")
        return t

    got = {canonical(f"{i.mnemonic} {i.op_str}")
           for i in md.disasm(out, REC_RT)}
    missing = []
    for ln in RECORDER_SRC:
        want = canonical(ln.replace("#LIT", "#0"))
        if want in got:
            continue
        # `ldr r0,[pc,#LIT]` is patched to a real offset after assembly, so the
        # literal value differs by design. norm() also folds `[pc,#0]` to
        # `[pc]`, so match on the `ldrr0,[pc` prefix rather than a value.
        if want.startswith("ldrr0,[pc") and any(
                g.startswith("ldrr0,[pc") for g in got):
            continue
        # `adds r0,r0,#8` may come back as `adds r0,#8`; canonical() should have
        # folded that, but accept the bare form too.
        if want.startswith("addsr0,r0,#") and f"addsr0,#{want.split('#')[-1]}" in got:
            continue
        missing.append(ln)
    if missing:
        raise SystemExit(f"round-trip verification failed for: {missing}; "
                         f"got {sorted(got)}")
    return out


def raw_write(n, addr: int, value: int) -> None:
    if addr not in ALLOWED:
        raise PermissionError(f"{addr:#x} not whitelisted")
    r = probe.cmd(n, 0x9C, struct.pack("<IH", addr, value))
    if r[3] != 0x01 or any(r[4:14]):
        raise RuntimeError(f"0x9C rejected at {addr:#x}={value:#06x}: {r.hex()}")
    back = probe.read_halfword(n, addr)
    if back != value:
        raise RuntimeError(f"read-back mismatch {addr:#x}: "
                           f"wrote {value:#06x} got {back:#06x}")


def do_check(n) -> None:
    c = probe.read_halfword(n, CONTROL_ADDR)
    print(f"control point : {c:#06x} (expect {EXPECT_CONTROL:#06x})")
    blk = n.read_block(TARGET_RT & ~0x3FF)
    off = TARGET_RT & 0x3FF
    cur = blk[off:off + 4]
    print(f"target {TARGET_RT:#x} : {cur.hex(' ')} "
          f"(stock {ORIG_PUSH.hex(' ')})")
    rb = n.read_block(REC_RT & ~0x3FF)
    roff = REC_RT & 0x3FF
    print(f"recorder first16  : {rb[roff:roff + 16].hex(' ')}")
    lb = n.read_block(LOG_RT & ~0x3FF)
    print(f"log counter       : "
          f"{struct.unpack_from('<I', lb, LOG_RT & 0x3FF)[0]:#010x}")
    print()
    print("ready to apply" if cur == ORIG_PUSH else
          "WARNING: target is NOT stock - inspect before applying")


def do_apply(n) -> None:
    c = probe.read_halfword(n, CONTROL_ADDR)
    if c != EXPECT_CONTROL:
        raise SystemExit(f"control {c:#06x} != {EXPECT_CONTROL:#06x}; refusing")
    blk = n.read_block(TARGET_RT & ~0x3FF)
    off = TARGET_RT & 0x3FF
    if blk[off:off + 4] != ORIG_PUSH:
        raise SystemExit(f"target not stock ({blk[off:off+4].hex(' ')}); refusing")

    rec = build_recorder()
    # The patched `bl` lives in RUNTIME memory, so its PC-relative offset must
    # be computed between runtime addresses. Encoding it from the linked
    # addresses gives the same bytes here by coincidence (both differ by the
    # same 0x7FE80000), but relying on that is how probe7 went wrong - state
    # the runtime form explicitly.
    bl = encode_bl(TARGET_RT, REC_RT)
    hw = struct.unpack("<HH", bl)

    writes: list[tuple[int, int]] = []
    for i in range(0, len(rec), 2):
        writes.append((REC_RT + i, struct.unpack_from("<H", rec, i)[0]))
    writes.append((TARGET_RT, hw[0]))
    writes.append((TARGET_RT + 2, hw[1]))
    for i in range(0, 8 + SLOTS * SLOT_SIZE, 2):
        writes.append((LOG_RT + i, 0))

    before = {hex(a): probe.read_halfword(n, a) for a, _ in writes}
    with open(SNAP, "w", encoding="utf-8") as f:
        json.dump({"ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                   "target": hex(TARGET_RT), "recorder": hex(REC_RT),
                   "log": hex(LOG_RT), "before": before}, f, indent=2)

    for a, v in writes:
        raw_write(n, a, v)
    print(f"wrote {len(writes)} halfwords (recorder + hook + log clear)")

    rb = n.read_block(REC_RT & ~0x3FF)
    roff = REC_RT & 0x3FF
    blk2 = n.read_block(TARGET_RT & ~0x3FF)
    print(f"  hook now : {blk2[off:off + 4].hex(' ')}")
    print(f"  recorder : {rb[roff:roff + 16].hex(' ')}")
    c2 = probe.read_halfword(n, CONTROL_ADDR)
    print(f"  control  : {c2:#06x}")
    if c2 != EXPECT_CONTROL:
        raise SystemExit("control point died; battery-pull to revert")
    print()
    print("RECORDER INSTALLED. Make the camera touch the SD card:")
    print("  unplug USB -> normal power off -> power on -> browse photos /")
    print("  take a picture -> power off -> service mode -> USB -> PC")
    print("Then: python g95_fs_arg_recorder.py dump")
    print("Anything wrong: BATTERY PULL (5-10 s). Reverts everything.")


def do_dump(n) -> None:
    c = probe.read_halfword(n, CONTROL_ADDR)
    print(f"control: {c:#06x}")
    lb = n.read_block(LOG_RT & ~0x3FF)
    base = LOG_RT & 0x3FF
    counter = struct.unpack_from("<I", lb, base)[0]
    print(f"call count: {counter}")
    print()
    if counter == 0:
        print("no calls recorded - the camera never reached fs_write/read")
        return
    print(f"{'#':>3} {'drive_h':>10} {'buf':>10} {'len':>10} {'out':>10} "
          f"{'sync':>10} {'mode':>8} {'caller_sp':>10} {'lr':>10}")
    modes = set()
    for i in range(min(counter, SLOTS)):
        off = base + 8 + i * SLOT_SIZE
        if off + SLOT_SIZE > len(lb):
            break
        v = struct.unpack_from("<IIIIIIII", lb, off)
        print(f"{i:>3} {v[0]:#010x} {v[1]:#010x} {v[2]:#010x} {v[3]:#010x} "
              f"{v[4]:#010x} {v[5]:#08x} {v[6]:#010x} {v[7]:#010x}")
        modes.add(v[5])
    print()
    print("mode values seen:", sorted(f"{m:#x}" for m in modes))


def do_restore(n) -> None:
    with open(SNAP, encoding="utf-8") as f:
        s = json.load(f)
    for a_hex, v in s["before"].items():
        a = int(a_hex, 16)
        if probe.read_halfword(n, a) == v:
            continue
        raw_write(n, a, v)
    print("restored from snapshot")
    print(f"control = {probe.read_halfword(n, CONTROL_ADDR):#06x}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=("check", "apply", "dump", "restore"))
    args = ap.parse_args()
    n = native.Native(enable=True)
    {"check": do_check, "apply": do_apply,
     "dump": do_dump, "restore": do_restore}[args.action](n)


if __name__ == "__main__":
    main()
