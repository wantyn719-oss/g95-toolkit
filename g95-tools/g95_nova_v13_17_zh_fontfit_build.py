#!/usr/bin/env python3
"""G95 NOVA v13.17-zh — full descender glyphs g/p/q/y/j.

v13.16 shifted the already-clipped g/p/y bitmaps up 2 px, but GDI had already
lost their bottom 2 rows at raster time (black box rows 7..25 in a 24-row
cell).  This build re-rasterizes the five overflowing glyphs (g p q y j)
with a full capture and places them inside 24 rows:

  * g/p/q/y: 19-row black box at y0=5 (bottom row 23)
  * j:       25-row black box minus one blank gap row -> 24 rows at y0=0

Everything else is v13.16 (per-LUT names/descriptions, Page-6 page fix).
"""
from __future__ import annotations

import ctypes
import os
import sys
from ctypes import wintypes

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_nova_v13_16_zh_desc_build as V
import g95_nova_v3_zh_build as V3

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v13_17_zh_fontfit")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
OUT_FONT = os.path.join(OUT_DIR, "G95FONT.BIN")

_gdi = ctypes.WinDLL("gdi32")
_gdi.CreateCompatibleDC.argtypes = [wintypes.HDC]
_gdi.CreateCompatibleDC.restype = wintypes.HDC
_gdi.CreateFontW.argtypes = [ctypes.c_int] * 4 + [ctypes.c_int] + [wintypes.DWORD] * 8 + [wintypes.LPCWSTR]
_gdi.CreateFontW.restype = wintypes.HFONT
_gdi.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
_gdi.SelectObject.restype = wintypes.HGDIOBJ
_gdi.GetGlyphOutlineW.argtypes = [wintypes.HDC, wintypes.UINT, wintypes.UINT,
                                  ctypes.POINTER(V3._GLYPHMETRICS), wintypes.DWORD,
                                  ctypes.c_void_p, ctypes.POINTER(V3._MAT2)]
_gdi.GetGlyphOutlineW.restype = wintypes.DWORD


def _render_rows(ch: str) -> tuple[bytes, int, int, int, int]:
    """Return (2-bit AA rows, stride, bbx, x0, y0) with full descender capture."""
    gm = V3._GLYPHMETRICS()
    sz = _gdi.GetGlyphOutlineW(_HDC, ord(ch), 5, ctypes.byref(gm), 0, None, ctypes.byref(_MAT))
    if sz <= 0:
        raise RuntimeError(f"GetGlyphOutline failed for {ch!r}: {sz}")
    buf = (ctypes.c_ubyte * sz)()
    _gdi.GetGlyphOutlineW(_HDC, ord(ch), 5, ctypes.byref(gm), sz, buf, ctypes.byref(_MAT))
    stride = (gm.gmBlackBoxX + 3) & ~3
    rows = bytearray(gm.gmBlackBoxY * stride)
    for r in range(gm.gmBlackBoxY):
        rows[r * stride:(r + 1) * stride] = bytes(buf[r * stride:(r + 1) * stride])
    if ch == "j":
        # 25 rows: drop the first blank gap row after the dot (rows 3,4,5 are blank).
        rows = rows[:3 * stride] + rows[4 * stride:]
        return bytes(rows), stride, gm.gmBlackBoxX, gm.gmptGlyphOriginX, 0
    # g/p/q/y: 19 rows, place at y0=5 so the tail ends at row 23.
    return bytes(rows), stride, gm.gmBlackBoxX, gm.gmptGlyphOriginX, 5


_HDC = _gdi.CreateCompatibleDC(None)
_HFONT = _gdi.CreateFontW(-24, 0, 0, 0, 500, 0, 0, 0, 134, 0, 0, 4, 0, "Microsoft YaHei")
_gdi.SelectObject(_HDC, _HFONT)
_MAT = V3._MAT2(0x10000, 0, 0, 0x10000)


def patch_descenders_v1317(widths: bytes, glyphs: bytes, seen: dict) -> tuple[bytes, bytes]:
    """Re-rasterize g/p/q/y/j with full descenders; leave all other glyphs alone."""
    w = bytearray(widths)
    g = bytearray(glyphs)
    for ch in "gpqyj":
        gid = seen.get(ch)
        if not gid:
            continue
        rows, stride, bbx, x0, y0 = _render_rows(ch)
        base = gid * V.FONT_GLYPH_SZ
        g[base:base + V.FONT_GLYPH_SZ] = b"\x00" * V.FONT_GLYPH_SZ
        h = len(rows) // stride
        for r in range(h):
            yy = y0 + r
            if not 0 <= yy < 24:
                continue
            for c in range(bbx):
                xx = x0 + c
                if not 0 <= xx < 24:
                    continue
                v = rows[r * stride + c]
                lvl = 0 if v <= 2 else (1 if v <= 7 else (2 if v <= 12 else 3))
                if lvl:
                    g[base + yy * 6 + (xx >> 2)] |= lvl << ((3 - (xx & 3)) * 2)
    return bytes(w), bytes(g)


V.patch_descenders_v1316 = patch_descenders_v1317
V.OUT_DIR = OUT_DIR
V.OUT = OUT
V.OUT_FONT = OUT_FONT

# Re-export constants for the verifier/test modules (V.STATE_VA etc.).
for _k, _v in vars(V).items():
    if not _k.startswith("__"):
        globals().setdefault(_k, _v)

V.main()
