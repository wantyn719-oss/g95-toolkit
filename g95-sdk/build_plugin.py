#!/usr/bin/env python3
"""Build a G95 loader-v2 plugin: assemble Thumb code, add header + CRC32."""
from __future__ import annotations
import argparse, hashlib, struct, zlib

def crc32(data: bytes) -> int:
    return zlib.crc32(data) & 0xFFFFFFFF

def build(code: bytes, flags: int = 0) -> bytes:
    size = 0x20 + len(code)
    hdr = bytearray(0x20)
    hdr[0:4] = b"G95P"
    struct.pack_into("<HHIIIIII", hdr, 4, 1, 0x20, size, 0x20,
                     0x847D0000, 0, 1, flags)
    blob = bytearray(bytes(hdr) + code)
    crc = crc32(bytes(blob))
    struct.pack_into("<I", blob, 0x14, crc)
    check = bytearray(blob)
    struct.pack_into("<I", check, 0x14, 0)
    assert crc32(bytes(check)) == crc
    return bytes(blob)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="G95LDR.BIN")
    ap.add_argument("--flags", type=lambda s: int(s, 0), default=0)
    ap.add_argument("--source", help="python file exposing PLUGIN_SRC list")
    a = ap.parse_args()
    if a.source:
        ns = {}
        exec(open(a.source, encoding="utf-8").read(), ns)
        src = ns["PLUGIN_SRC"]
    else:
        src = ["movw r0, #0x3557", "movt r0, #0x4739",
               "movw r1, #0x0D00", "movt r1, #0x847C",
               "str r0, [r1]", "movs r0, #7", "bx lr"]
    from keystone import Ks, KS_ARCH_ARM, KS_MODE_THUMB
    ks = Ks(KS_ARCH_ARM, KS_MODE_THUMB)
    enc, _ = ks.asm("\n".join(src), 0x847D0000)
    blob = build(bytes(enc), a.flags)
    open(a.out, "wb").write(blob)
    print(f"{a.out}: {len(blob)} B sha256 {hashlib.sha256(blob).hexdigest()}")

if __name__ == "__main__":
    main()
