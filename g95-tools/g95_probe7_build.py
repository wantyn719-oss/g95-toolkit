#!/usr/bin/env python3
"""Build probe v7: the FIRST runtime-hook flash image for the G95.

WHY v7 (and why v1-v6 all failed)
  * v1 (0x040F8910 boot dispatcher)      -> service mode died: it sits on the
    boot-mode decision chain.
  * v2 (0x04270C24 periodic task)        -> writing the hook killed the USB
    dispatcher twice: the service path itself uses that task.
  * v3 (0x042A8320 SEPENV reader)        -> flashed fine, camera healthy, but
    the site never fires on a normal boot.
  * v4-v6 (RAM patches incl. calibration)-> black screen. Root cause found on
    2026-12-06: the G95 `program` image contains ZERO CP15 instructions and
    ZERO dsb/isb/dmb. It has no way to do cache maintenance, so a RAM code
    patch is invisible to the I-cache. Flash is different: the whole image is
    reloaded at boot, so the caches are coherent by construction.

  So v7 hooks a RUNTIME site that does not run at boot:
      0x040F9060   bl 0x04270C02     inside the RTOS message loop
      reached only when message 0xE001 arrives (key-scan trigger)
  Worst case if anything is wrong: the key scan does not run. The camera still
  boots, still shows the menu, still flashes back to stock.

WHAT v7 CHANGES vs official V1.2 (everything else is byte-identical)
  program offset 0x0F9060 : `77 f1 cf fd` (bl 0x04270C02)
                         -> `bl 0x04940000`
  program offset 0x940000 : 36-byte transparent stub (magic write + tail-jump)
  program offset 0x0E0000 : body version 0x0122 -> 0x0100 (rollback headroom)
  UPD shell version x4    : 0x0122 -> 0x0130 (so the update menu accepts it)

STUB
  push.w {r0-r3, lr}
  ldr   r0, [pc, #..]   -> magic 0x47393550
  ldr   r1, [pc, #..]   -> 0x04940100   (virtual == physical, Bank 0 identity)
  str   r0, [r1]
  pop.w {r0-r3, lr}
  ldr.w pc, [pc, #..]   -> 0x04270C03   (original callee | 1, LR preserved)

  No cache maintenance: not needed for a flash image, and the program has no
  privilege to do it anyway.

READ-BACK
  Service mode reads the magic slot at 0x847C0100 (= 0x83E80000 + 0x940100).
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
OUT_DIR = os.path.join(BASE, "archive/probes/probe7")
PATCHED_PROG = os.path.join(OUT_DIR, "program_patched.bin")
OUT_IMG = os.path.join(OUT_DIR, "G95__V13.bin")
OUT_REPORT = os.path.join(OUT_DIR, "probe7_report.json")

LINK = 0x04000000
HOOK_VA = 0x040F9060
HOOK_OFF = HOOK_VA - LINK                  # 0x0F9060
ORIG_BL = bytes.fromhex("77f1cffd")        # bl 0x04270C02
ORIG_CALLEE = 0x04270C02
STUB_VA = 0x04940000
STUB_OFF = 0x940000
STUB_LEN = 0x24
MAGIC = 0x47393550
DEST = 0x04940100                          # virtual == physical (identity map)
JUMP = ORIG_CALLEE | 1                     # 0x04270C03

BODY_VER_OFF = 0xE0000
BODY_VER_STOCK = (0x0122, 0x0122)
SHELL_VER = 0x0130
BODY_VER = 0x0100


def h16(v: int) -> bytes:
    return struct.pack("<H", v)


def h32(a: int, b: int) -> bytes:
    return struct.pack("<HH", a, b)


def encode_bl(src_va: int, dst_va: int) -> bytes:
    """Thumb-2 BL (T1). Known-answer checked against the stock encoding."""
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
    s = bytearray(STUB_LEN)
    s[0x00:0x04] = h32(0xE92D, 0x400F)   # push.w {r0-r3, lr}
    s[0x04:0x06] = h16(0x4805)           # ldr r0,[pc,#0x14] -> +0x1C magic
    s[0x06:0x08] = h16(0x4906)           # ldr r1,[pc,#0x18] -> +0x20 dest
    s[0x08:0x0A] = h16(0x6008)           # str r0,[r1]
    s[0x0A:0x0E] = h32(0xE8BD, 0x400F)   # pop.w {r0-r3, lr}
    s[0x0E:0x12] = h32(0xF8DF, 0xF008)   # ldr.w pc,[pc,#8] -> +0x18 jump
    s[0x18:0x1C] = struct.pack("<I", JUMP)
    s[0x1C:0x20] = struct.pack("<I", MAGIC)
    s[0x20:0x24] = struct.pack("<I", DEST)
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

    bl = encode_bl(HOOK_VA, STUB_VA)
    stub = build_stub()

    patched = bytearray(prog)
    patched[HOOK_OFF:HOOK_OFF + 4] = bl
    patched[STUB_OFF:STUB_OFF + STUB_LEN] = stub
    with open(PATCHED_PROG, "wb") as f:
        f.write(patched)

    print(f"hook  {HOOK_VA:#x}: {ORIG_BL.hex()} -> {bl.hex()} (bl {STUB_VA:#x})")
    print(f"stub  {STUB_OFF:#x}: {stub.hex()}")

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
        "jump": struct.unpack_from("<I", plain, STUB_OFF + 0x18)[0] == JUMP,
        "magic": struct.unpack_from("<I", plain, STUB_OFF + 0x1C)[0] == MAGIC,
        "dest": struct.unpack_from("<I", plain, STUB_OFF + 0x20)[0] == DEST,
        "body_ver": plain[BODY_VER_OFF:BODY_VER_OFF + 4] ==
                    struct.pack("<HH", BODY_VER, BODY_VER),
    }
    print(json.dumps(ok, indent=2))
    print("image:", OUT_IMG, len(img), "bytes",
          hashlib.sha256(img).hexdigest()[:16])
    if not all(ok.values()):
        raise SystemExit("probe7 verification FAILED")
    print("probe7 OK - built offline, NOT flashed")


if __name__ == "__main__":
    main()
