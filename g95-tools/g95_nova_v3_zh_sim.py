#!/usr/bin/env python3
"""Full Unicorn end-to-end simulation + real 1024x768 PNG preview dump for NOVA v3 ZH."""
from __future__ import annotations

import os
import struct
import sys
import zlib

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_nova_v1_sim as V1S                                     # noqa: E402
import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v2_sim as V2S                                     # noqa: E402
import g95_nova_v3_zh_build as B                                  # noqa: E402


def save_fb_png(fb: bytes, w: int, h: int, path: str) -> None:
    """Convert camera 0xRRGGBBAA u32 LE framebuffer to standard RGB PNG."""
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        off = y * w * 4
        # Little-endian 0xRRGGBBAA -> bytes are [AA, BB, GG, RR] -> RGB = [b3, b2, b1]
        row = fb[off:off + w * 4]
        out_row = bytearray(w * 3)
        out_row[0::3] = row[3::4]
        out_row[1::3] = row[2::4]
        out_row[2::3] = row[1::4]
        raw.extend(out_row)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
           + chunk(b"IEND", b""))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(png)


def main() -> None:
    B._sync_vas()
    V2.OUT = B.OUT
    V2.REPORT = B.REPORT
    # Patch V2S pixel checks for v3 full-screen layout (no retro white border at BOX_X)
    V2.BOX_X, V2.BOX_Y, V2.COL_WHITE = B.HDR_ACC_X, B.HDR_ACC_Y, B.COL_AMBER
    V2S.main()

    # Dump real Unicorn-rendered screenshots to scratch for visual inspection!
    img = open(B.OUT, "rb").read()
    prog = open(V2S.PROG, "rb").read()
    pb2 = open(V2S.PB2, "rb").read()
    vfs = V1S.VirtualFS()
    mu = V2S.make_emu(img, prog, pb2, vfs)
    V2S.run_inst(mu)

    preview_dir = os.path.join(BASE, "artifacts/plugins/nova_v3_zh/previews")
    # 1. HOME page
    V2S.press(mu, 0x400)
    save_fb_png(bytes(mu.mem_read(V2S.BUFA, 1024 * 768 * 4)), 1024, 768,
                os.path.join(preview_dir, "01_home.png"))
    # 2. Film & Color page (with LUT ON + Acros 100 + 80% + 150M)
    V2S.press(mu, 0x02)  # enter Page 1 (Film)
    V2S.press(mu, 0x02)  # LUT ON (amber toggle!)
    save_fb_png(bytes(mu.mem_read(V2S.BUFA, 1024 * 768 * 4)), 1024, 768,
                os.path.join(preview_dir, "02_film.png"))
    # 3. 24-Film Picker page (scrolled to item 5/24)
    V2S.press(mu, 0x08)  # row 1
    V2S.press(mu, 0x02)  # enter Page 6
    for _ in range(4):
        V2S.press(mu, 0x08)  # ACROS 100 (05/24)
    save_fb_png(bytes(mu.mem_read(V2S.BUFA, 1024 * 768 * 4)), 1024, 768,
                os.path.join(preview_dir, "03_films24.png"))

    print("V3 SIM + PNG PREVIEWS PASS:", preview_dir)


if __name__ == "__main__":
    main()
