#!/usr/bin/env python3
"""Unicorn simulation + exact 864x480 LCD WYSIWYG PNG preview dump for G95 NOVA v3.1 ZH."""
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
import g95_nova_v3_1_zh_build as B                                # noqa: E402

PREVIEW_DIR = os.path.join(BASE, "artifacts/plugins/nova_v3_1_zh/previews")


def _dump_864x480_png(raw: bytes, out_path: str) -> None:
    """Crop the exact 864x480 G95 LCD viewport from BUFA (stride=4096, 0xRRGGBBAA)."""
    w, h, stride = B.VIEW_W, B.VIEW_H, B.PANEL_STRIDE
    rows = bytearray()
    for y in range(h):
        rows.append(0)
        off = y * stride
        row = raw[off:off + w * 4]
        out_row = bytearray(w * 3)
        out_row[0::3] = row[3::4]
        out_row[1::3] = row[2::4]
        out_row[2::3] = row[1::4]
        rows.extend(out_row)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(bytes(rows), 6))
           + chunk(b"IEND", b""))
    with open(out_path, "wb") as f:
        f.write(png)


def r32(mu, addr: int) -> int:
    return struct.unpack("<I", mu.mem_read(addr, 4))[0]


def run_v31_tests_and_previews() -> None:
    B._sync_vas()
    V2.OUT = B.OUT
    V2.REPORT = B.REPORT
    os.makedirs(PREVIEW_DIR, exist_ok=True)

    img = open(B.OUT, "rb").read()
    prog = open(V2S.PROG, "rb").read()
    pb2 = open(V2S.PB2, "rb").read()
    vfs = V1S.VirtualFS()
    mu = V2S.make_emu(img, prog, pb2, vfs)
    V2S.run_inst(mu)

    # 1. Open HOME via AF/AE LOCK (no playback needed!) and verify AF/AE mute
    V2S.press(mu, 0x400)
    assert r32(mu, V2.STATE_VA + V2.S_FLAGS) & 1 == 1
    assert r32(mu, V2.KEY_STATE + 0x00) & 0x40F == 0, "AF/AE not muted"
    _dump_864x480_png(bytes(mu.mem_read(V2S.BUFA, B.ERASE_BYTES)),
                      os.path.join(PREVIEW_DIR, "01_home.png"))

    # 2. Enter Page 1 (胶片与色彩), toggle ON, dump preview
    V2S.press(mu, 0x02)  # enter Page 1
    assert r32(mu, V2.STATE_VA + V2.S_PAGE) == 1
    V2S.press(mu, 0x02)  # toggle LUT ON
    assert r32(mu, V2.STATE_VA + V2.S_LUT_ON) == 1
    _dump_864x480_png(bytes(mu.mem_read(V2S.BUFA, B.ERASE_BYTES)),
                      os.path.join(PREVIEW_DIR, "02_film.png"))

    # 3. Enter Page 6 (选择胶片), press Down 5 times -> film 5 (6th visible row, scroll=0), then Down -> scroll=1
    V2S.press(mu, 0x08)  # row 1 (选择胶片)
    V2S.press(mu, 0x02)  # enter Page 6
    assert r32(mu, V2.STATE_VA + V2.S_PAGE) == 6
    for _ in range(5):
        V2S.press(mu, 0x08)
    assert r32(mu, V2.STATE_VA + V2.S_FILM) == 5
    assert r32(mu, V2.STATE_VA + V2.S_SCROLL) == 0, "6 rows fit cleanly at scroll=0!"
    _dump_864x480_png(bytes(mu.mem_read(V2S.BUFA, B.ERASE_BYTES)),
                      os.path.join(PREVIEW_DIR, "03_films24_row5.png"))
    V2S.press(mu, 0x08)
    assert r32(mu, V2.STATE_VA + V2.S_FILM) == 6
    assert r32(mu, V2.STATE_VA + V2.S_SCROLL) == 1, "7th film scrolls cleanly to 1!"
    # Page jump +6 via Right
    V2S.press(mu, 0x02)
    assert r32(mu, V2.STATE_VA + V2.S_FILM) == 12
    assert r32(mu, V2.STATE_VA + V2.S_SCROLL) == 7

    # 4. Left on Page 6 -> Page 1 (row 1), second Left -> HOME!
    V2S.press(mu, 0x01)
    assert r32(mu, V2.STATE_VA + V2.S_PAGE) == 1
    assert r32(mu, V2.STATE_VA + V2.S_ROW) == 1
    V2S.press(mu, 0x01)
    assert r32(mu, V2.STATE_VA + V2.S_PAGE) == 0, "Double Left from Picker must return to HOME!"

    # 5. Re-enter Page 1, Up wraps to row 5 ("< 返回主菜单"), Right returns to HOME!
    V2S.press(mu, 0x02)
    assert r32(mu, V2.STATE_VA + V2.S_PAGE) == 1
    V2S.press(mu, 0x04)  # Up wraps 0 -> 5 ("< 返回主菜单")
    assert r32(mu, V2.STATE_VA + V2.S_ROW) == 5
    V2S.press(mu, 0x02)  # Right -> HOME
    assert r32(mu, V2.STATE_VA + V2.S_PAGE) == 0, "Row 5 Back must return to HOME!"

    # 6. Enter Page 2 (视频性能解锁), set 150M + unlimited, dump preview, test row 5 Back
    V2S.press(mu, 0x08)  # HOME row 1 (视频性能解锁)
    V2S.press(mu, 0x02)  # enter Page 2
    assert r32(mu, V2.STATE_VA + V2.S_PAGE) == 2
    V2S.press(mu, 0x02)  # 125M
    V2S.press(mu, 0x02)  # 150M
    V2S.press(mu, 0x08)  # row 1 (无限录制时长)
    V2S.press(mu, 0x02)  # ON
    assert r32(mu, V2.ENC_4K_RTS[0] + 0x14) == 150_000_000
    assert struct.unpack("<H", mu.mem_read(B.REC_LIMIT_SITE, 2))[0] == B.REC_LIMIT_PATCH
    _dump_864x480_png(bytes(mu.mem_read(V2S.BUFA, B.ERASE_BYTES)),
                      os.path.join(PREVIEW_DIR, "04_video.png"))
    V2S.press(mu, 0x04)  # row 0
    V2S.press(mu, 0x04)  # wraps to row 5 ("< 返回主菜单")
    assert r32(mu, V2.STATE_VA + V2.S_ROW) == 5
    V2S.press(mu, 0x02)  # Right -> HOME
    assert r32(mu, V2.STATE_VA + V2.S_PAGE) == 0

    # 7. Close via AF/AE LOCK -> bufA 480 lines cleanly zeroed (transparent)
    V2S.press(mu, 0x400)
    assert r32(mu, V2.STATE_VA + V2.S_FLAGS) & 1 == 0
    assert bytes(mu.mem_read(V2S.BUFA, B.ERASE_BYTES)) == b"\x00" * B.ERASE_BYTES
    print("SIM PASS: v3.1 864x480 UI + 6-row scroll + double-Left & Row-5 Back + 4K/29:59 + erase + 4 PNGs")


if __name__ == "__main__":
    run_v31_tests_and_previews()
