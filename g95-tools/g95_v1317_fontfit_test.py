#!/usr/bin/env python3
"""v13.16 test: G95NAMES v2 names+descriptions, help card pointers, descender g."""
from __future__ import annotations

import json
import os
import struct
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
sys.path.insert(0, os.path.join(BASE, "g95-wizard"))

import g95_nova_v13_4_zh_verify as V134V
import g95_nova_v13_8_zh_verify as V138V
import g95_nova_v13_17_zh_fontfit_build as V
import luts

OUT = os.path.join(V.OUT_DIR, "wysiwyg")
os.makedirs(OUT, exist_ok=True)
meta = json.load(open(os.path.join(V.OUT_DIR, "build_meta.json"), encoding="utf-8"))
img = open(V.OUT, "rb").read()
font = open(V.OUT_FONT, "rb").read()
prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()

slots = [dict(s) for s in luts.read_pack(luts.default_pack())["slots"]]
slots[0]["name"] = "Agfa Vista 200"       # lowercase g: must not be clipped
slots[0]["style"] = "portrait"
slots[0]["desc"] = list(luts.STYLE_DESCRIPTIONS["portrait"])
slots[1]["name"] = "Kodak 2383"
buf = luts.names_blob(slots)

uc, st = V138V._make_v138_emu(img, font, prog, meta)
uc.mem_write(V.STATE_VA + V.V2.S_MAGIC, struct.pack("<I", V.STATE_MAGIC))
uc.mem_write(V.STATE_VA + V.V2.S_FLAGS, struct.pack("<I", 1))
uc.mem_write(V.STATE_VA + V.V2.S_OPEN, struct.pack("<I", 1))
uc.mem_write(V.STATE_VA + V.V2.S_LUT_ON, struct.pack("<I", 1))
uc.mem_write(V.STATE_VA + V.V2.S_PAGE, struct.pack("<I", 6))

# 1) no names file -> built-in names/descs remain
r = V134V._call_arm(uc, V.NAMES_READ_VA)
assert r == 0, r
assert bytes(uc.mem_read(V.DESC_VA, 32)).startswith(
    luts.encode_name(luts.STYLE_DESCRIPTIONS["landscape"][0])[:-1])
print("missing names -> built-in descriptions PASS")

# 2) v2 file -> names + descriptions replaced
st["files"]["A:\\G95NAMES.BIN"] = buf
r = V134V._call_arm(uc, V.NAMES_READ_VA)
assert r == 1, r
raw = bytes(uc.mem_read(V.NAMES_VA, 48)).split(b"\x00", 1)[0]
assert raw == luts.encode_name("Agfa Vista 200")[:-1], raw
want = luts.encode_name(luts.BUILTIN_DESCRIPTIONS[0][0])[:-1]
got = bytes(uc.mem_read(V.DESC_VA, 32)).split(b"\x00", 1)[0]
assert got == want, (got, want)
print("G95NAMES v2 names+descriptions PASS")

# 3) f24 pointer tables point at the per-slot description buffers
for line, table in enumerate(("f24_l0", "f24_l1", "f24_l2")):
    found = False
    for off in range(0, len(img) - 24 * 4, 4):
        vals = struct.unpack_from("<24I", img, off)
        if all(vals[i] == V.DESC_VA + i * V.DESC_LINES * V.DESC_STRIDE + line * V.DESC_STRIDE
               for i in range(24)):
            found = True
            break
    assert found, table
print("f24 help-card pointers redirected PASS")

# 4) render page 6: name + 3-line style description
uc.mem_write(V.STATE_VA + V.V2.S_FILM, struct.pack("<I", 0))
uc.mem_write(V.STATE_VA + V.V2.S_SCROLL, struct.pack("<I", 0))
V138V._render(uc, os.path.join(OUT, "page6_desc_g.png"))
print("rendered", os.path.join(OUT, "page6_desc_g.png"))
