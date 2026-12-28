#!/usr/bin/env python3
"""Build the v3 minimal probe for the NEW hook site 0x042A8320 (OFFLINE).

This is the FIRST real-modified-program image for the new site. It is a MIN
probe: the 96-byte stub does NOT touch the SD card, it only writes a magic
halfword word (0x47393550) to 0x847C0100 (TAIL, hardware-proven writable
volatile RAM) and tail-jumps back to the original callee 0x042A780F with LR
kept. Purpose: on hardware, after flashing and re-entering service mode, read
0x847C0100 back: magic present => "every card-mount path really reaches our
stub" => the hook site is CORRECT. Missing/camera-broken => site wrong,
revert via official package / channel 4 (both hardware-proven).

Changes vs the official program (everything else stays byte-identical):
  * program file offset 0x2A8320: `ff f7 75 fa` (bl 0x042A780E)
        -> `97 f2 6e f6` (bl 0x04940000)
  * program file offset 0x940000: 96-byte stub + literal pool
  * body version @0xE0000: 0x0122 -> 0x0100 (downgraded, so official V1.2
    can always be re-flashed: 1.2 > 1.0)
  * shell (advertised) version @0x1C/0x1E/0x2BC/0x2BE: 0x0122 -> 0x0130
    (so the camera's update menu accepts the package; does NOT affect the
    displayed body version, which lives inside `program` and stays 1.0)
  * outer CRC32 @0x40 recomputed over [0x200:]

The image is UNSIGNED (ECDSA cannot be forged). It requires the volatile
policy halfword 0x83F1801A = 1 during installation (hardware-proven to skip
ECDSA). A power cycle resets it to 0. Install via the camera's OWN update
flow (PLAYBACK key -> "Start version update?" -> Yes) with a full battery;
THE ONLY RISK IS CUTTING POWER MID-FLASH. Revert: official package (menu
update) or channel-4 blind flash (dial SELF-TIMER + DISP+AF/AE LOCK power
on) - both hardware-proven.
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import lumix_aes5 as aes                                          # noqa: E402
import lumix_upd as upd                                           # noqa: E402

OFFICIAL = os.path.join(BASE, "firmware/extracted/G95__V12.bin")
KEY_FILE = os.path.join(BASE, "g95-tools/g95_key.txt")
PROG = os.path.join(BASE, "firmware/decoded/03_program.bin")
OUT_DIR = os.path.join(BASE, "archive/probes/probe3")
PATCHED_PROG = os.path.join(OUT_DIR, "program_patched.bin")
OUT_IMG = os.path.join(OUT_DIR, "G95__V13.bin")
OUT_REPORT = os.path.join(OUT_DIR, "probe3_report.json")

# ---- hook site (v3, NEW) ----
HOOK_VA = 0x042A8320
HOOK_OFF = HOOK_VA - 0x04000000
ORIG_BL = bytes.fromhex("fff775fa")    # bl 0x042A780E  (verified against image)
ORIG_CALLEE = 0x042A780E
STUB_VA = 0x04940000
STUB_OFF = 0x940000
STUB_LEN = 0x24                         # 36 bytes used; 96-byte window OK
MAGIC = 0x47393550
DEST = 0x847C0100                       # TAIL, hardware-proven writable RAM
JUMP = ORIG_CALLEE | 1                  # tail-jump target (Thumb, LR kept)

BODY_VER_OFF = 0xE0000
BODY_VER_STOCK = (0x0122, 0x0122)
SHELL_VER_OFFS = (0x01C, 0x01E, 0x2BC, 0x2BE)
SHELL_VER = 0x0130
BODY_VER = 0x0100


def h16(v: int) -> bytes:
    return struct.pack("<H", v)


def h32(a: int, b: int) -> bytes:
    return struct.pack("<HH", a, b)


def encode_bl(src_va: int, dst_va: int) -> bytes:
    """Thumb-2 BL (T1): 4 bytes, PC-relative. Known-answer verified."""
    imm = dst_va - (src_va + 4)
    if imm % 2 or not -0x1000000 <= imm <= 0xFFFFFE:
        raise ValueError(f"BL out of range: {imm:#x}")
    v = imm & 0x1FFFFFF
    S, I1, I2 = (v >> 24) & 1, (v >> 23) & 1, (v >> 22) & 1
    imm10, imm11 = (v >> 12) & 0x3FF, (v >> 1) & 0x7FF
    J1, J2 = ((~I1) & 1) ^ S, ((~I2) & 1) ^ S
    return h32(0xF000 | (S << 10) | imm10,
               0xD000 | (J1 << 13) | (J2 << 11) | imm11)


def build_stub() -> bytes:
    """96-byte window; used bytes 0..0x23; literal pool at 0x18..0x23."""
    s = bytearray(STUB_LEN)
    s[0x00:0x04] = h32(0xE92D, 0x400F)   # push.w {r0-r3, lr}
    s[0x04:0x06] = h16(0x4805)           # ldr r0,[pc,#0x14] -> +0x1C magic
    s[0x06:0x08] = h16(0x4906)           # ldr r1,[pc,#0x18] -> +0x20 dest
    s[0x08:0x0A] = h16(0x6008)           # str r0,[r1]
    s[0x0A:0x0E] = h32(0xE8BD, 0x400F)  # pop.w {r0-r3, lr}
    s[0x0E:0x12] = h32(0xF8DF, 0xF008)  # ldr.w pc,[pc,#8] -> +0x18 jump
    s[0x18:0x1C] = struct.pack("<I", JUMP)
    s[0x1C:0x20] = struct.pack("<I", MAGIC)
    s[0x20:0x24] = struct.pack("<I", DEST)
    return bytes(s)


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    prog = open(PROG, "rb").read()

    # fail closed on the site
    if prog[HOOK_OFF:HOOK_OFF + 4] != ORIG_BL:
        raise SystemExit(f"hook site mismatch: {prog[HOOK_OFF:HOOK_OFF+4].hex()}")
    if prog[STUB_OFF:STUB_OFF + STUB_LEN] != b"\xff" * STUB_LEN:
        raise SystemExit("stub window is not blank 0xFF")
    cur = struct.unpack_from("<HH", prog, BODY_VER_OFF)
    if cur != BODY_VER_STOCK:
        raise SystemExit(f"body version not stock: {cur}")

    bl = encode_bl(HOOK_VA, STUB_VA)
    stub = build_stub()
    if encode_bl(HOOK_VA, ORIG_CALLEE) != ORIG_BL:
        raise SystemExit("BL encoder failed known-answer check")

    patched = bytearray(prog)
    patched[HOOK_OFF:HOOK_OFF + 4] = bl
    patched[STUB_OFF:STUB_OFF + STUB_LEN] = stub
    with open(PATCHED_PROG, "wb") as f:
        f.write(patched)

    cmd = [sys.executable, os.path.join(BASE, "g95-tools/g95_build_base.py"),
           "--build", "--program", PATCHED_PROG,
           "--shell-version", hex(SHELL_VER), "--body-version", hex(BODY_VER),
           "--out", OUT_IMG, "--report", OUT_REPORT]
    print(f"bl  : {bl.hex()} (stock {ORIG_BL.hex()}, expect new {encode_bl(HOOK_VA, STUB_VA).hex()})")
    print("stub:", stub.hex())
    print("running builder...")
    subprocess.run(cmd, check=True)

    # independent verification of the BUILT image
    img = open(OUT_IMG, "rb").read()
    rep = upd.parse(img)
    key = bytes.fromhex(open(KEY_FILE, encoding="utf-8").read().strip())
    prog_c = next(c for c in rep["components"] if c["name"] == "program")
    plain = aes.decode_cbc(img[prog_c["offset"]:prog_c["offset"] + prog_c["size"]],
                           bytes.fromhex(prog_c["iv"]), key)
    ok = {
        "hook_bl": plain[HOOK_OFF:HOOK_OFF + 4] == bl,
        "stub": plain[STUB_OFF:STUB_OFF + STUB_LEN] == stub,
        "jump": struct.unpack_from("<I", plain, STUB_OFF + 0x18)[0] == JUMP,
        "magic": struct.unpack_from("<I", plain, STUB_OFF + 0x1C)[0] == MAGIC,
        "dest": struct.unpack_from("<I", plain, STUB_OFF + 0x20)[0] == DEST,
        "body_ver": plain[BODY_VER_OFF:BODY_VER_OFF + 4] == \
            struct.pack("<HH", BODY_VER, BODY_VER),
    }
    print(json.dumps(ok, indent=2))
    print("image:", OUT_IMG, len(img), "bytes",
          hashlib.sha256(img).hexdigest()[:16])
    if not all(ok.values()):
        raise SystemExit("probe3 verification FAILED")
    print("probe3 OK - built offline, NOT flashed")


if __name__ == "__main__":
    main()
