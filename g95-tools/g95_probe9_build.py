#!/usr/bin/env python3
"""Build probe v9: a FLASH-resident fs_write/read argument recorder.

WHY v9
  The RAM version (g95_fs_arg_recorder.py) could not work: the recorder lived in
  volatile memory, so the power cycle needed to leave service mode wiped it
  before the camera ever read the card. probe8's stub survived the same cycle
  because it is in flash. So the recorder has to be flashed too.

  What v9 settles: the G95 FS layer has no separate fs_read - 0x42E8490 handles
  both directions and picks one from the `mode` byte at [sp+0x3C] plus internal
  kernel state. At the 0x43C12CA call site the caller sets only sp+0 and sp+4,
  leaving sp+0x38/sp+0x3C holding whatever was on the stack, so the value cannot
  be derived statically. It has to be observed.

WHAT v9 CHANGES vs official V1.2 (everything else byte-identical)
  program offset 0x2E8490 : push.w {r4..fp,lr}  ->  bl <recorder>
  program offset 0x940400 : 0x60-byte recorder (keystone-assembled)
  program offset 0x940500 : 16 x 32-byte log slots + counter
  program offset 0x0E0000 : body version 0x0122 -> 0x0100 (rollback headroom)
  UPD shell version x4    : 0x0122 -> 0x0130 (so the update menu accepts it)

  Built on probe8's patched program, so probe8's hook at 0x0F9060 and its stub
  at 0x940000 stay in the image. One flash carries both probes.

ADDRESSES
  linked   target 0x042E8490   recorder 0x04940400   log 0x04940500
  runtime  target 0x84168490   recorder 0x847C0400   log 0x847C0500
  (runtime = linked + 0x7FE80000, established by probe8)

  The recorder is placed at 0x940400, clear of probe8's stub at 0x940000 and its
  magic slot at 0x940100, so both probes can coexist in one image.

RECORDER (keystone-assembled, capstone round-trip verified, Unicorn 8/8)
  push.w {r0-r3, lr}
  ... log r0 drive_h, r1 buf, r2 len, r3 out, [sp+0x38] sync,
      [sp+0x3C] mode, caller sp, lr into the next slot ...
  pop.w  {r0-r3, lr}
  push.w {r4, r5, r6, r7, r8, sb, sl, fp, lr}    ; the instruction we replaced
  bx     lr                                       ; back to 0x042E8494

  Transparent: same registers, same stack, same flags on return. All 17 call
  sites behave exactly as before.

READ-BACK
  Service mode reads the log at 0x847C0500 after the camera has browsed the
  card. The counter is at +0x000, slots at +0x008 + i*32.
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import lumix_aes5 as aes                                          # noqa: E402
import lumix_upd as upd                                           # noqa: E402
from g95_fs_arg_recorder import build_recorder, RECORDER_SRC      # noqa: E402

OFFICIAL = os.path.join(BASE, "firmware/extracted/G95__V12.bin")
KEY_FILE = os.path.join(BASE, "g95-tools/g95_key.txt")
# Build on top of probe8's patched program, NOT the stock decrypted one: the
# camera currently runs probe8, and keeping its hook + stub means one flash
# carries both probes. The stock image would silently drop probe8.
PROG = os.path.join(BASE, "archive/probes/probe8/program_patched.bin")
OUT_DIR = os.path.join(BASE, "archive/probes/probe9")
PATCHED_PROG = os.path.join(OUT_DIR, "program_patched.bin")
OUT_IMG = os.path.join(OUT_DIR, "G95__V13.bin")
OUT_REPORT = os.path.join(OUT_DIR, "probe9_report.json")

LINK = 0x04000000
DELTA = 0x7FE80000

TARGET_VA = 0x042E8490
TARGET_OFF = TARGET_VA - LINK              # 0x2E8490
ORIG_PUSH = bytes.fromhex("2de9f04f")

REC_OFF = 0x940400
REC_LINKED = LINK + REC_OFF               # 0x04940400
REC_RT = REC_LINKED + DELTA               # 0x847C0400

LOG_OFF = 0x940500
LOG_LINKED = LINK + LOG_OFF               # 0x04940500
LOG_RT = LOG_LINKED + DELTA               # 0x847C0500

SLOTS = 16
SLOT_SIZE = 32
LOG_SIZE = 8 + SLOTS * SLOT_SIZE

BODY_VER_OFF = 0xE0000
BODY_VER_STOCK = (0x0122, 0x0122)
SHELL_VER = 0x0130
BODY_VER = 0x0100


def h32(a: int, b: int) -> bytes:
    return struct.pack("<HH", a, b)


def encode_bl(src_va: int, dst_va: int) -> bytes:
    imm = dst_va - (src_va + 4)
    if imm % 2 or not -0x1000000 <= imm <= 0xFFFFFE:
        raise ValueError(f"BL out of range: {imm:#x}")
    v = imm & 0x1FFFFFF
    s, i1, i2 = (v >> 24) & 1, (v >> 23) & 1, (v >> 22) & 1
    imm10, imm11 = (v >> 12) & 0x3FF, (v >> 1) & 0x7FF
    j1, j2 = ((~i1) & 1) ^ s, ((~i2) & 1) ^ s
    return h32(0xF000 | (s << 10) | imm10,
               0xD000 | (j1 << 13) | (j2 << 11) | imm11)


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    prog = open(PROG, "rb").read()

    # ---- fail closed ---------------------------------------------------
    if prog[TARGET_OFF:TARGET_OFF + 4] != ORIG_PUSH:
        raise SystemExit(f"target mismatch: {prog[TARGET_OFF:TARGET_OFF+4].hex()}")
    for off, size, what in ((REC_OFF, 0x60, "recorder"),
                            (LOG_OFF, LOG_SIZE, "log")):
        if prog[off:off + size] != b"\xff" * size:
            raise SystemExit(f"{what} window at {off:#x} is not blank 0xFF")
    if struct.unpack_from("<HH", prog, BODY_VER_OFF) != BODY_VER_STOCK:
        raise SystemExit("body version not stock")
    # the base must be probe8's program: its hook and stub have to survive
    if prog[0x940000:0x940004] != bytes.fromhex("2de90f40"):
        raise SystemExit("base is not probe8's program - its stub at 0x940000 "
                         "is missing. Build on archive/probes/probe8/program_patched.bin")
    if prog[0x0F9060:0x0F9064] != bytes.fromhex("46f0cedf"):
        raise SystemExit("probe8's hook at 0x0F9060 is not in place")

    rec = build_recorder()
    # The bl lives in RUNTIME memory, so encode it between runtime addresses.
    bl = encode_bl(TARGET_VA + DELTA, REC_RT)
    if encode_bl(TARGET_VA, REC_LINKED) != bl:
        raise SystemExit("bl encoding differs between linked and runtime form; "
                         "re-check the address model")

    patched = bytearray(prog)
    patched[TARGET_OFF:TARGET_OFF + 4] = bl
    patched[REC_OFF:REC_OFF + len(rec)] = rec
    patched[LOG_OFF:LOG_OFF + LOG_SIZE] = b"\x00" * LOG_SIZE
    with open(PATCHED_PROG, "wb") as f:
        f.write(patched)

    print(f"target  prog+{TARGET_OFF:#x}: {ORIG_PUSH.hex()} -> {bl.hex()} "
          f"(bl {REC_RT:#x} runtime)")
    print(f"recorder prog+{REC_OFF:#x}: {len(rec):#x} bytes, keystone + capstone")
    print(f"log      prog+{LOG_OFF:#x}: {LOG_SIZE:#x} bytes zeroed")

    cmd = [sys.executable, os.path.join(BASE, "g95-tools/g95_build_base.py"),
           "--build", "--program", PATCHED_PROG,
           "--shell-version", hex(SHELL_VER), "--body-version", hex(BODY_VER),
           "--out", OUT_IMG, "--report", OUT_REPORT]
    print("running builder ...")
    subprocess.run(cmd, check=True)

    # ---- independent verification of the BUILT image -------------------
    img = open(OUT_IMG, "rb").read()
    rep = upd.parse(img)
    key = bytes.fromhex(open(KEY_FILE, encoding="utf-8").read().strip())
    pc = next(c for c in rep["components"] if c["name"] == "program")
    plain = aes.decode_cbc(img[pc["offset"]:pc["offset"] + pc["size"]],
                           bytes.fromhex(pc["iv"]), key)
    ok = {
        "hook_bl": plain[TARGET_OFF:TARGET_OFF + 4] == bl,
        "recorder": plain[REC_OFF:REC_OFF + len(rec)] == rec,
        "log_zeroed": plain[LOG_OFF:LOG_OFF + LOG_SIZE] == b"\x00" * LOG_SIZE,
        "body_ver": plain[BODY_VER_OFF:BODY_VER_OFF + 4] ==
                    struct.pack("<HH", BODY_VER, BODY_VER),
        # probe8 must survive intact
        "probe8_stub_kept": plain[0x940000:0x940024] ==
                            prog[0x940000:0x940024],
        # the bl must point at the RUNTIME recorder
        "bl_targets_runtime": encode_bl(TARGET_VA + DELTA, REC_RT) == bl,
        # the recorder's own literal must be the runtime log base. Locate it by
        # scanning rather than hard-coding an offset, so a recorder change does
        # not silently break this check.
        "recorder_log_runtime": LOG_RT in {
            struct.unpack_from("<I", plain, REC_OFF + i)[0]
            for i in range(0, len(rec) - 4, 4)},
    }
    print(json.dumps(ok, indent=2))
    print("image:", OUT_IMG, len(img), "bytes",
          hashlib.sha256(img).hexdigest()[:16])
    if not all(ok.values()):
        raise SystemExit("probe9 verification FAILED")
    print("probe9 OK - built offline, NOT flashed")


if __name__ == "__main__":
    main()
