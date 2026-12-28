#!/usr/bin/env python3
"""Build the minimal Stage-1 probe image for the G95 (offline only).

The probe does NOT read the SD card and does NOT change camera behaviour. It
only writes a 32-bit magic word into a RAM scratch address, then tail-jumps
back into the original boot function. Purpose: prove that

  * the TAIL window (program + 0x940000) is executable after boot, and
  * the detour at the earliest unconditional boot call site works.

Patch sites (file offsets inside `03_program.bin`):
  * 0x0F8910 (VA 0x040F8910): 4-byte `bl 0x040F8B3C` -> `bl 0x04940000`
  * 0x940000 (VA 0x04940000): 0x24-byte stub + literal pool

If the probe fails, recovery is channel-4 blind flash (verified on hardware)
or the official V1.2 package (body version downgraded to 1.0 by the builder).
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

PROG = os.path.join(BASE, "firmware/decoded/03_program.bin")
KEY = os.path.join(BASE, "g95-tools/g95_key.txt")
PROBE_DIR = os.path.join(BASE, "archive/probes/probe")
PATCHED_PROG = os.path.join(PROBE_DIR, "program_patched.bin")
OUT_IMG = os.path.join(PROBE_DIR, "G95__V13.bin")
OUT_REPORT = os.path.join(PROBE_DIR, "probe_report.json")

STUB_OFF = 0x940000
STUB_VA = 0x04940000
BL_VA = 0x040F8910
BL_OFF = BL_VA - 0x04000000
BL_EXPECT = bytes.fromhex("00f014f9")
ORIG_FN = 0x040F8B3C
MAGIC = 0x47393550          # "G95P"
MAGIC_ADDR = 0x847C0100     # uncached RAM scratch, inside the TAIL window
STUB_LEN = 0x24


def h16(hw: int) -> bytes:
    return struct.pack("<H", hw)


def h32(hw1: int, hw2: int) -> bytes:
    return struct.pack("<HH", hw1, hw2)


def build_stub() -> bytes:
    s = bytearray(STUB_LEN)
    s[0x00:0x04] = h32(0xE92D, 0x400F)   # push.w {r0-r3, lr}
    s[0x04:0x06] = h16(0x4804)           # ldr  r0,[pc,#0x10] -> +0x18
    s[0x06:0x08] = h16(0x4905)           # ldr  r1,[pc,#0x14] -> +0x1C
    s[0x08:0x0A] = h16(0x6008)           # str  r0,[r1]
    s[0x0A:0x0E] = h32(0xE8BD, 0x400F)  # pop.w {r0-r3, lr}
    s[0x0E:0x12] = h32(0xF8DF, 0xF010)  # ldr.w pc,[pc,#0x10] -> +0x20 (LR kept)
    s[0x18:0x1C] = struct.pack("<I", MAGIC)
    s[0x1C:0x20] = struct.pack("<I", MAGIC_ADDR)
    s[0x20:0x24] = struct.pack("<I", ORIG_FN | 1)   # Thumb target
    return bytes(s)


def encode_bl(src_va: int, dst_va: int) -> bytes:
    imm = dst_va - (src_va + 4)
    if imm % 2 or not -0x1000000 <= imm <= 0xFFFFFE:
        raise ValueError(f"BL target out of range: {imm:#x}")
    v = imm & 0x1FFFFFF
    S, I1, I2 = (v >> 24) & 1, (v >> 23) & 1, (v >> 22) & 1
    imm10, imm11 = (v >> 12) & 0x3FF, (v >> 1) & 0x7FF
    J1, J2 = ((~I1) & 1) ^ S, ((~I2) & 1) ^ S
    return h32(0xF000 | (S << 10) | imm10,
               0xD000 | (J1 << 13) | (J2 << 11) | imm11)


def main() -> None:
    os.makedirs(PROBE_DIR, exist_ok=True)
    prog = open(PROG, "rb").read()
    if prog[BL_OFF:BL_OFF + 4] != BL_EXPECT:
        raise SystemExit(f"BL site mismatch: {prog[BL_OFF:BL_OFF+4].hex()}")
    if set(prog[STUB_OFF:STUB_OFF + STUB_LEN]) != {0xFF}:
        raise SystemExit("stub window is not blank 0xFF")

    stub = build_stub()
    bl = encode_bl(BL_VA, STUB_VA)
    if encode_bl(BL_VA, ORIG_FN) != BL_EXPECT:
        raise SystemExit("BL encoder failed its known-answer control")
    print("stub:", stub.hex(" "))
    print("bl  :", bl.hex(" "))

    patched = bytearray(prog)
    patched[BL_OFF:BL_OFF + 4] = bl
    patched[STUB_OFF:STUB_OFF + STUB_LEN] = stub
    diffs = [i for i in range(len(prog)) if prog[i] != patched[i]]
    print("patched program diff bytes:", len(diffs),
          f"({hex(min(diffs))}..{hex(max(diffs))})")
    with open(PATCHED_PROG, "wb") as f:
        f.write(patched)

    cmd = [sys.executable, os.path.join(BASE, "g95-tools/g95_build_base.py"),
           "--build", "--program", PATCHED_PROG,
           "--shell-version", "0x0130", "--body-version", "0x0100",
           "--out", OUT_IMG, "--report", OUT_REPORT]
    print("running builder ...")
    subprocess.run(cmd, check=True)

    img = open(OUT_IMG, "rb").read()
    rep = upd.parse(img)
    key = bytes.fromhex(open(KEY, encoding="utf-8").read().strip())
    c = next(x for x in rep["components"] if x["name"] == "program")
    plain = aes.decode_cbc(img[c["offset"]:c["offset"] + c["size"]],
                           bytes.fromhex(c["iv"]), key)

    allowed = [(BL_OFF, BL_OFF + 4),
               (STUB_OFF, STUB_OFF + STUB_LEN),
               (0xE0000, 0xE0004)]
    a, b = bytearray(prog), bytearray(plain)
    for lo, hi in allowed:
        blank = b"\x00" * (hi - lo)
        a[lo:hi] = blank
        b[lo:hi] = blank

    checks = {
        "bl_patched": plain[BL_OFF:BL_OFF + 4] == bl,
        "stub_present": plain[STUB_OFF:STUB_OFF + STUB_LEN] == stub,
        "body_version_downgraded": plain[0xE0000:0xE0004] == b"\x00\x01\x00\x01",
        "magic_literal": struct.unpack_from("<I", plain, STUB_OFF + 0x18)[0] == MAGIC,
        "dest_literal": struct.unpack_from("<I", plain, STUB_OFF + 0x1C)[0] == MAGIC_ADDR,
        "jump_literal": struct.unpack_from("<I", plain, STUB_OFF + 0x20)[0] == (ORIG_FN | 1),
        "other_program_bytes_unchanged": a == b,
    }
    print(json.dumps(checks, indent=2))
    print("probe image:", OUT_IMG, len(img), "bytes",
          "sha256", hashlib.sha256(img).hexdigest()[:16])
    if not all(checks.values()):
        raise SystemExit("probe verification FAILED")


if __name__ == "__main__":
    main()
