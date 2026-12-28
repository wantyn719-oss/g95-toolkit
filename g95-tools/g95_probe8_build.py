#!/usr/bin/env python3
"""Build probe v8: probe7's hook with the CORRECT runtime stub address.

WHY v8
  probe7 hooked 0x040F9060 (RTOS message loop, message 0xE001) and the hook
  provably FIRED - the shutter went black and capture failed - yet the stub
  never ran: the magic slot stayed 0xFFFFFFFF.

  The cause is now known. The G95 program image carries TWO pointer families:

      21,415 values in 0x04000000..0x049FFFFF   linked addresses
       1,144 values in 0x83E00000..0x847FFFFF   RUNTIME addresses

  and the runtime ones are exactly linked + 0x7FE80000 (checked: 0x842EFA36 -
  0x7FE80000 = 0x446FA36, inside the program; same for 0x83F0E8BD -> 0x408E8BD).
  The service-mode window 0x83E80000 also reads program offset 0 byte-for-byte,
  so service = 0x83E80000 + file_offset.

  probe7's stub was placed at program offset 0x940000 but jumped to the LINKED
  address 0x04940000. At runtime that address is a data table (11 14 17 1a ...),
  so the CPU executed garbage - the black screen. The fix is to use the RUNTIME
  addresses inside the stub, exactly as the firmware's own 1,144 pointers do.

WHAT v8 CHANGES vs official V1.2 (everything else byte-identical)
  program offset 0x0F9060 : bl 0x04270C02  ->  bl 0x04940000   (unchanged from v7)
  program offset 0x940000 : 36-byte stub, now with RUNTIME addresses
  program offset 0x0E0000 : body version 0x0122 -> 0x0100 (rollback headroom)
  UPD shell version x4    : 0x0122 -> 0x0130 (so the update menu accepts it)

STUB (all absolute targets are RUNTIME addresses = linked + 0x7FE80000)
  push.w {r0-r3, lr}
  ldr   r0, [pc, #..]   -> magic 0x47393550
  ldr   r1, [pc, #..]   -> 0x847C0100   magic slot (runtime)
  str   r0, [r1]
  pop.w {r0-r3, lr}
  ldr.w pc, [pc, #..]   -> 0x84270C03   original callee | 1 (runtime)

READ-BACK
  Service mode reads the magic at 0x847C0100 (runtime slot, same as the stub's
  store target), so a successful run is directly observable.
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

OFFICIAL = os.path.join(BASE, "firmware/extracted/G95__V12.bin")
KEY_FILE = os.path.join(BASE, "g95-tools/g95_key.txt")
PROG = os.path.join(BASE, "firmware/decoded/03_program.bin")
OUT_DIR = os.path.join(BASE, "archive/probes/probe8")
PATCHED_PROG = os.path.join(OUT_DIR, "program_patched.bin")
OUT_IMG = os.path.join(OUT_DIR, "G95__V13.bin")
OUT_REPORT = os.path.join(OUT_DIR, "probe8_report.json")

LINK = 0x04000000
RUNTIME_DELTA = 0x7FE80000          # runtime = linked + this (1,144 pointers)

HOOK_VA = 0x040F9060                # RTOS message loop, message 0xE001
HOOK_OFF = HOOK_VA - LINK           # 0x0F9060
ORIG_BL = bytes.fromhex("77f1cffd")  # bl 0x04270C02
ORIG_CALLEE = 0x04270C02

STUB_OFF = 0x940000                 # blank 0xFF tail of the program image
STUB_LINKED = LINK + STUB_OFF       # 0x04940000
STUB_RUNTIME = STUB_LINKED + RUNTIME_DELTA   # 0x847C0000
STUB_LEN = 0x24

MAGIC = 0x47393550
MAGIC_SLOT_RUNTIME = STUB_RUNTIME + 0x100      # 0x847C0100
JUMP_RUNTIME = (ORIG_CALLEE + RUNTIME_DELTA) | 1  # 0x84270C03

BODY_VER_OFF = 0xE0000
BODY_VER_STOCK = (0x0122, 0x0122)
SHELL_VER = 0x0130
BODY_VER = 0x0100


def h16(v: int) -> bytes:
    return struct.pack("<H", v)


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


def build_stub() -> bytes:
    """Same shape as v7 but every absolute target is a RUNTIME address."""
    s = bytearray(STUB_LEN)
    s[0x00:0x04] = h32(0xE92D, 0x400F)   # push.w {r0-r3, lr}
    s[0x04:0x06] = h16(0x4805)           # ldr r0,[pc,#0x14] -> +0x1C magic
    s[0x06:0x08] = h16(0x4906)           # ldr r1,[pc,#0x18] -> +0x20 dest
    s[0x08:0x0A] = h16(0x6008)           # str r0,[r1]
    s[0x0A:0x0E] = h32(0xE8BD, 0x400F)   # pop.w {r0-r3, lr}
    s[0x0E:0x12] = h32(0xF8DF, 0xF008)   # ldr.w pc,[pc,#8] -> +0x18 jump
    s[0x18:0x1C] = struct.pack("<I", JUMP_RUNTIME)
    s[0x1C:0x20] = struct.pack("<I", MAGIC)
    s[0x20:0x24] = struct.pack("<I", MAGIC_SLOT_RUNTIME)
    return bytes(s)


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    prog = open(PROG, "rb").read()

    # ---- fail closed on every assumption -------------------------------
    if prog[HOOK_OFF:HOOK_OFF + 4] != ORIG_BL:
        raise SystemExit(f"hook site mismatch: {prog[HOOK_OFF:HOOK_OFF+4].hex()}")
    if prog[STUB_OFF:STUB_OFF + STUB_LEN] != b"\xff" * STUB_LEN:
        raise SystemExit("stub window is not blank 0xFF")
    if struct.unpack_from("<HH", prog, BODY_VER_OFF) != BODY_VER_STOCK:
        raise SystemExit("body version not stock")
    if encode_bl(HOOK_VA, ORIG_CALLEE) != ORIG_BL:
        raise SystemExit("BL encoder failed the known-answer check")

    # the runtime delta must be self-consistent with the firmware's own pointers
    if STUB_RUNTIME - STUB_LINKED != RUNTIME_DELTA:
        raise SystemExit("runtime delta inconsistent")
    if (ORIG_CALLEE + RUNTIME_DELTA) != 0x840F0C02:
        raise SystemExit("callee runtime address unexpected")

    bl = encode_bl(HOOK_VA, STUB_LINKED)
    stub = build_stub()

    patched = bytearray(prog)
    patched[HOOK_OFF:HOOK_OFF + 4] = bl
    patched[STUB_OFF:STUB_OFF + STUB_LEN] = stub
    with open(PATCHED_PROG, "wb") as f:
        f.write(patched)

    print(f"hook    {HOOK_VA:#x}: {ORIG_BL.hex()} -> {bl.hex()} "
          f"(bl {STUB_LINKED:#x} linked)")
    print(f"stub    prog+{STUB_OFF:#x}: {stub.hex()}")
    print(f"  magic slot (runtime) : {MAGIC_SLOT_RUNTIME:#x}")
    print(f"  tail-jump  (runtime) : {JUMP_RUNTIME:#x}")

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
        "hook_bl": plain[HOOK_OFF:HOOK_OFF + 4] == bl,
        "stub": plain[STUB_OFF:STUB_OFF + STUB_LEN] == stub,
        "jump_runtime": struct.unpack_from("<I", plain, STUB_OFF + 0x18)[0]
                        == JUMP_RUNTIME,
        "magic": struct.unpack_from("<I", plain, STUB_OFF + 0x1C)[0] == MAGIC,
        "dest_runtime": struct.unpack_from("<I", plain, STUB_OFF + 0x20)[0]
                        == MAGIC_SLOT_RUNTIME,
        "body_ver": plain[BODY_VER_OFF:BODY_VER_OFF + 4] ==
                    struct.pack("<HH", BODY_VER, BODY_VER),
        # the bug that killed v7 must not come back
        "dest_is_runtime": struct.unpack_from("<I", plain, STUB_OFF + 0x20)[0]
                           >= 0x80000000,
        "jump_is_runtime": struct.unpack_from("<I", plain, STUB_OFF + 0x18)[0]
                           >= 0x80000000,
    }
    print(json.dumps(ok, indent=2))
    print("image:", OUT_IMG, len(img), "bytes",
          hashlib.sha256(img).hexdigest()[:16])
    if not all(ok.values()):
        raise SystemExit("probe8 verification FAILED")
    print("probe8 OK - built offline, NOT flashed")


if __name__ == "__main__":
    main()
