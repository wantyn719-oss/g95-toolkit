#!/usr/bin/env python3
"""Emulate v13.15 G95NAMES.BIN reader + draw custom names."""
from __future__ import annotations

import json
import os
import struct
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_nova_v13_4_zh_verify as V134V
import g95_nova_v13_8_zh_verify as V138V
import g95_nova_v13_15_zh_names_build as V
import g95_nova_v13_1_zh_build as V131
sys.path.insert(0, os.path.join(BASE, "g95-wizard"))
import luts

OUT = os.path.join(V.OUT_DIR, "wysiwyg")
os.makedirs(OUT, exist_ok=True)
meta = json.load(open(os.path.join(V.OUT_DIR, "build_meta.json"), encoding="utf-8"))
gm = json.load(open(os.path.join(V.OUT_DIR, "glyph_map.json"), encoding="utf-8"))
seen = gm["glyphs"]
img = open(V.OUT, "rb").read()
font = open(V.OUT_FONT, "rb").read()
prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()

gslots = [dict(s) for s in luts.read_pack(luts.default_pack())["slots"]]
names = ["Custom 0", "Kodak 2383", "Fuji Velvia 50", "Portra 400"] + [f"LUT {i}" for i in range(4, 24)]
for i, n in enumerate(names):
    gslots[i]["name"] = n
# Use the exact writer the desktop tool uses.
buf = luts.names_blob(gslots)

uc, st = V138V._make_v138_emu(img, font, prog, meta)
uc.mem_write(V.STATE_VA + V.V2.S_MAGIC, struct.pack("<I", V.STATE_MAGIC))
uc.mem_write(V.STATE_VA + V.V2.S_FLAGS, struct.pack("<I", 1))
uc.mem_write(V.STATE_VA + V.V2.S_OPEN, struct.pack("<I", 1))
uc.mem_write(V.STATE_VA + V.V2.S_LUT_ON, struct.pack("<I", 1))
uc.mem_write(V.STATE_VA + V.V2.S_FILM, struct.pack("<I", 1))
uc.mem_write(V.STATE_VA + V.V2.S_PAGE, struct.pack("<I", 6))

# 1) missing file -> fail, defaults remain
r = V134V._call_arm(uc, V.NAMES_READ_VA)
assert r == 0, r
default0 = bytes(uc.mem_read(V.NAMES_VA, V.NAMES_STRIDE))
assert default0.startswith(V131.encode_glyph_str("富士 Velvia 50", seen)[:-1])
print("missing names file -> defaults PASS")

# 2) present file -> success, buffers replaced
st["files"]["A:\\G95NAMES.BIN"] = bytes(buf)
r = V134V._call_arm(uc, V.NAMES_READ_VA)
assert r == 1, r
for i, n in enumerate(names):
    raw = bytes(uc.mem_read(V.NAMES_VA + i * V.NAMES_STRIDE, V.NAMES_STRIDE))
    assert raw.startswith(V131.encode_glyph_str(n, seen)), (i, raw[:16])
print("G95NAMES.BIN reader PASS")

# 3) pointer table points at writable buffers
ptr = V.PLUGIN_LOAD + (0)  # actual table is patched at build; read from image below
# Find the patched film_ptrs table via the first 4 entries in the image at sym not exposed;
# scan for 24 consecutive pointers into NAMES_VA.
found = None
for off in range(0, len(img) - 24 * 4, 4):
    vals = struct.unpack_from("<24I", img, off)
    if all(vals[i] == V.NAMES_VA + i * V.NAMES_STRIDE for i in range(24)):
        found = off
        break
assert found is not None
print("film_ptrs redirected PASS at", hex(found))

# 4) MENU page-flip: row 0 -> next page row 0 (slot 6, scroll 6), then 12/18/0.
def press_menu():
    uc.mem_write(V.STATE_VA + V.S_PREV_RAW, struct.pack("<I", 0))
    uc.mem_write(V.KEY_STATE, struct.pack("<I", 0x10))
    V134V._call_arm(uc, V.KEY_STUB_VA)
    uc.mem_write(V.KEY_STATE, struct.pack("<I", 0))

uc.mem_write(V.STATE_VA + V.V2.S_PAGE, struct.pack("<I", 6))
uc.mem_write(V.STATE_VA + V.S_PICK_TGT_B, bytes([0]))
uc.mem_write(V.STATE_VA + V.V2.S_FILM, struct.pack("<I", 0))
uc.mem_write(V.STATE_VA + V.V2.S_SCROLL, struct.pack("<I", 0))
for want in ((6, 6), (12, 12), (18, 18), (0, 0)):
    press_menu()
    film = struct.unpack("<I", uc.mem_read(V.STATE_VA + V.V2.S_FILM, 4))[0]
    scroll = struct.unpack("<I", uc.mem_read(V.STATE_VA + V.V2.S_SCROLL, 4))[0]
    assert (film, scroll) == want, (film, scroll, want)
print("MENU page-flip row-preserving PASS")

# 5) render page 6: header/current should be "Kodak 2383" (slot 1)
uc.mem_write(V.STATE_VA + V.V2.S_FILM, struct.pack("<I", 1))
uc.mem_write(V.STATE_VA + V.V2.S_SCROLL, struct.pack("<I", 0))
V138V._render(uc, os.path.join(OUT, "page6_custom_names.png"))
print("rendered", os.path.join(OUT, "page6_custom_names.png"))
