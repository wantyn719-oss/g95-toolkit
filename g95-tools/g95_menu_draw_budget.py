#!/usr/bin/env python3
"""Memory budget for the 24-look menu plugin (numbers only from the build).

Layout of the built plugin (PLUGIN_LOAD = 0x847D0000):

  code/state prefix      0x0000 .. LOOKTAB_OFF   (installer, key stub, swap,
                                                 draw, text renderer, LUT stub,
                                                 consumer, scratch)
  look table             25 x 16 B              (string ptr, table ptr, flags)
  strings                NUL-terminated labels
  font                   96-byte map + 7 B/glyph (1 bit per pixel)
  24 packed LUT tables   24 x 2916 B

The script also evaluates the rejected label schemes (pre-rendered 32-bit
bitmaps, 1-bit masks, 2-bit masks) against the same window, so the choice is
reproducible instead of stated by hand.
"""
from __future__ import annotations

import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_menu_draw_build as B                                  # noqa: E402

# Plugin window: STOCK_BUF at PLUGIN_LOAD+0x18000; postboot1 at +0x20000.
LIMIT_STOCK = B.STOCK_OFF
LIMIT_WINDOW = B.PLUGIN_WINDOW
TABLES = B.TABLE_COUNT * B.TABLE_BYTES


def bitmap_rows(text: str) -> tuple[int, int]:
    width = len(text) * B.CELL_W - B.SCALE
    height = B.GLYPH_H * B.SCALE
    return width, height


def bitmap_bytes(text: str, bits: int, aligned: bool) -> int:
    width, height = bitmap_rows(text)
    if aligned:
        row = ((width * bits + 31) // 32) * 4
        return row * height
    return (width * height * bits + 7) // 8


def main() -> None:
    rows = [
        ("code+state prefix (0x0000..LOOKTAB_OFF)", B.LOOKTAB_OFF),
        ("look table (25 x 16 B)", B.LOOK_COUNT * B.LOOK_ENT),
        ("string table (25 NUL-terminated labels)", B.STRING_BYTES),
        ("font map (96 bytes, 0x20..0x7f)", B.FONT_MAP_BYTES),
        ("glyph bytes (%d glyphs x 7 B)" % len(B.GLYPH_SLOTS), B.GLYPH_BYTES),
        ("24 packed LUT tables (24 x 2916 B)", TABLES),
    ]
    total = sum(v for _, v in rows)
    pad = B.PLUGIN_SIZE - total
    print(f"{'region':52s} {'bytes':>8s} {'hex':>9s}")
    print("-" * 72)
    for name, value in rows:
        print(f"{name:52s} {value:8d} {value:#9x}")
    print("-" * 72)
    print(f"{'accounted total':52s} {total:8d} {total:#9x}")
    print(f"{'alignment padding (file size - accounted)':52s} {pad:8d} {pad:#9x}")
    print(f"{'PLUGIN_SIZE (header fsize)':52s} {B.PLUGIN_SIZE:8d} {B.PLUGIN_SIZE:#9x}")
    print(f"{'headroom to STOCK_BUF (0x18000)':52s} "
          f"{LIMIT_STOCK - B.PLUGIN_SIZE:8d} {LIMIT_STOCK - B.PLUGIN_SIZE:#9x}")
    print(f"{'headroom to window end (0x20000)':52s} "
          f"{LIMIT_WINDOW - B.PLUGIN_SIZE:8d} {LIMIT_WINDOW - B.PLUGIN_SIZE:#9x}")
    assert total == B.PLUGIN_SIZE - pad
    assert B.PLUGIN_SIZE <= LIMIT_STOCK <= LIMIT_WINDOW

    print()
    print("rejected label schemes (same 25 texts, scale 4, 28 px rows):")
    scheme = [
        ("32-bit white-on-transparent (old LABEL_STRIDE style)",
         sum(bitmap_bytes(t, 32, True) for t in B.LOOK_TEXTS)),
        ("1-bit mask, rows padded to 32 bits",
         sum(bitmap_bytes(t, 1, True) for t in B.LOOK_TEXTS)),
        ("2-bit mask, bit-packed rows",
         sum(bitmap_bytes(t, 2, False) for t in B.LOOK_TEXTS)),
        ("chosen: shared 1-bit font + strings + look table",
         B.FONT_MAP_BYTES + B.GLYPH_BYTES + B.STRING_BYTES + B.LOOK_COUNT * B.LOOK_ENT),
    ]
    code = B.LOOKTAB_OFF
    print(f"{'scheme':52s} {'bytes':>8s} {'+tables+code':>13s} {'0x18000':>9s} {'0x20000':>9s}")
    for name, value in scheme:
        tot = value + TABLES + code
        print(f"{name:52s} {value:8d} {tot:13d} "
              f"{'PASS' if tot <= LIMIT_STOCK else 'FAIL':>9s} "
              f"{'PASS' if tot <= LIMIT_WINDOW else 'FAIL':>9s}")
    font_total = B.FONT_MAP_BYTES + B.GLYPH_BYTES + B.STRING_BYTES + B.LOOK_COUNT * B.LOOK_ENT
    assert font_total + TABLES + code <= LIMIT_STOCK
    old = sum(bitmap_bytes(t, 32, True) for t in B.LOOK_TEXTS)
    assert old + TABLES + code > LIMIT_WINDOW, "old bitmap scheme must not fit"
    print()
    print(f"BUDGET PASS: plugin {B.PLUGIN_SIZE} B, "
          f"{LIMIT_STOCK - B.PLUGIN_SIZE} B below STOCK_BUF; "
          f"font+strings {B.FONT_MAP_BYTES + B.GLYPH_BYTES + B.STRING_BYTES} B")


if __name__ == "__main__":
    main()
