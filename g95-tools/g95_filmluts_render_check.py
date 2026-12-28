#!/usr/bin/env python3
"""Render the Film-Luts edition menu pages to PNG for visual regression."""
from __future__ import annotations

import json
import os
import struct
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_nova_v13_8_zh_verify as V138V          # emulator/render helpers
import g95_nova_v13_14_zh_filmluts_build as V     # new plugin constants

OUT = os.path.join(V.OUT_DIR, "wysiwyg")
os.makedirs(OUT, exist_ok=True)
meta = json.load(open(os.path.join(V.OUT_DIR, "build_meta.json"), encoding="utf-8"))
img = open(V.OUT, "rb").read()
font = open(V.OUT_FONT, "rb").read()
prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()

uc, st = V138V._make_v138_emu(img, font, prog, meta)
uc.mem_write(V.STATE_VA + V.V2.S_MAGIC, struct.pack("<I", V.STATE_MAGIC))
uc.mem_write(V.STATE_VA + V.V2.S_FLAGS, struct.pack("<I", 0x01))
uc.mem_write(V.STATE_VA + V.V2.S_OPEN, struct.pack("<I", 1))
uc.mem_write(V.STATE_VA + V.V2.S_LUT_ON, struct.pack("<I", 1))
uc.mem_write(V.STATE_VA + V.V2.S_FILM, struct.pack("<I", 0))
uc.mem_write(V.STATE_VA + V.V2.S_PAGE, struct.pack("<I", 6))
for start in (0, 6, 12, 18):
    uc.mem_write(V.STATE_VA + V.V2.S_FILM, struct.pack("<I", start))
    uc.mem_write(V.STATE_VA + V.V2.S_SCROLL, struct.pack("<I", start))
    V138V._render(uc, os.path.join(OUT, f"page6_film_{start:02d}.png"))
uc.mem_write(V.STATE_VA + V.V2.S_PAGE, struct.pack("<I", 0))
V138V._render(uc, os.path.join(OUT, "page0_main.png"))
print("rendered page6_film_picker.png / page0_main.png")
