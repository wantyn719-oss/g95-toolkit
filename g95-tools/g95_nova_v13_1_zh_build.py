#!/usr/bin/env python3
"""G95 NOVA v13.1-zh — Permanent Font v2 Architecture Expansion (16,511 IDs / 846 Full-AA Glyphs in 120 KiB Pad).

Built strictly non-overwriting over hardware-verified locked v13.0.2-zh (`bf736226`, Rule 13):
  - Single-variable change: PERMANENTLY lifts the 1-byte glyph ID / 254-glyph / 256-byte `widths` ceiling!
  - Exact same Live ND4-ND64 (clean-edge 2-stage shutter + smart retry), 4K 25/24p 1.12X, 3/3 native menu,
    AAC display fix, Bank-0/1 dials, 24 LUTs, and DISP peek as locked v13.0.2-zh.

Font v2 Specification (`A:\\G95FONT.BIN`, `G95F` v2):
  1. Variable-length NUL-free glyph string encoding (`encode_glyph_str` / `text_aa_v131`):
       - `0x00`                 : string terminator
       - `0x01..0x7F`           : 1-byte ID `1..127` (`'0'..'9'` pinned to `1..10`, top-117 most frequent chars
                                  assigned `11..127` -> `fmt_u32_v81` untouched & strings stay compact!)
       - `0x80..0xFF,0x80..0xFF`: 2-byte ID `128 + ((b0 & 0x7F) << 7 | (b1 & 0x7F))` -> `128..16,511`
                                  (zero embedded `0x00` bytes, zero MUL/UDIV, corrupt/truncated guard!)
     Out-of-range glyph ID (`id >= n_slots`) is safely skipped in `text_aa_v131` (never reads past slot!).
  2. Externalized `widths[]` table inside `G95FONT.BIN` v2 (NO 256 B plugin cap!):
       Header (32 B, `<4sIIIIII4x`):
         +0x00 magic         = b"G95F"
         +0x04 version       = 2   (fail-closed rejects legacy v1 font with reason 3)
         +0x08 payload_bytes = glyphs_off + n_slots * 144
         +0x0C n_slots       = n_glyphs + 1 (slot 0 empty; valid IDs 1..n_glyphs)
         +0x10 payload_crc32 = zlib.crc32(payload)
         +0x14 glyphs_off    = (n_slots + 3) & ~3  (4-byte aligned start of slot 0 bitmap)
         +0x18 widths_off    = 0
         +0x1C reserved      = 0
       Payload (loaded in `0x148 B` LOWBUF chunks into `FONT_VA`, hardware-proven HwFS rule):
         [0 .. glyphs_off-1]            : `widths[0..n_slots-1]` (u8 advance px, 0-padded to 4 B)
         [glyphs_off .. payload_bytes-1]: `n_slots * 144 B` (24x24 2-bit AA Microsoft YaHei bitmaps)
       Slot-tail tag (16 B at `FONT_TAG_VA = FONT_VA + payload_bytes <= PAD_HI_VA`):
         b"NVF2", payload_crc32, n_slots, glyphs_off
  3. Dynamic top-aligned slot inside the full verified 120 KiB unused lower pad (`0x847A2000..0x847C0000`,
     proven 0 firmware refs by `g95_pad_ref_scan.py`):
       - Supports up to `FONT_V2_MAX_GLYPHS = (122,880 - 16) // 145 = 847` (conservative `846` unique glyphs,
         3.33x the old 254 cap!) with full 24x24 2-bit AA quality.
       - `WIDTH_OFF` (`0x5B88`, 256 B) left zeroed (legacy unused) so ZERO locked section offsets shift!
       - `text_aa_v131` placed in `RESERVE` (`0x8848`, max 256 B); `TEXT_OFF` (`0x0A60`) becomes a 4-byte `b.w`.
       - `STATE_MAGIC = b"N13F"` forces clean cold reload over `v13.0.2-zh` (`N132`).
"""
from __future__ import annotations

import collections
import ctypes
import hashlib
import inspect
import json
import os
import struct
import sys
import zlib

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_addr as A                                              # noqa: E402
import g95_lut_selector_build as S                                # noqa: E402
import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v3_zh_build as V3                                 # noqa: E402
import g95_nova_v13_0_zh_build as V130                            # noqa: E402
import g95_nova_v13_0_2_zh_build as V1302                         # noqa: E402
from g95_nova_v13_0_2_zh_build import *                           # noqa: F401,F403,E402

OUT_DIR  = os.path.join(BASE, "artifacts/plugins/nova_v13_1_zh")
OUT      = os.path.join(OUT_DIR, "G95LDR.BIN")
OUT_FONT = os.path.join(OUT_DIR, "G95FONT.BIN")

STATE_MAGIC    = int.from_bytes(b"N13F", "little")                # clean cold reload over N132!
FONT_V2_VER    = 2
FONT_TAG_MAGIC = int.from_bytes(b"NVF2", "little")                # v2 slot-tail tag
FONT_HDR_BYTES = 0x20
FONT_TAG_BYTES = 0x10
FONT_GLYPH_SZ  = 144

# Single Source of Truth pad budget: [PAD_LO_VA, PAD_HI_VA) = [0x847A2000, 0x847C0000) = 120 KiB
PAD_TOTAL_BYTES    = PAD_HI_VA - PAD_LO_VA                        # 0x1E000 = 122,880 B
FONT_V2_MAX_SLOTS  = (PAD_TOTAL_BYTES - FONT_TAG_BYTES - 4) // (FONT_GLYPH_SZ + 1)  # 847 slots (slot 0 empty)
FONT_V2_MAX_GLYPHS = FONT_V2_MAX_SLOTS - 1                        # 846 unique glyphs (3.33x old 254 cap!)
FONT_MAX_ID        = 128 + 128 * 128 - 1                          # 16,511 encodable glyph IDs

# Allocate text_aa_v131 right after livend_poll_v130 in RESERVE (zero shift to any locked section!)
TEXT_V131_OFF = V1302.RESERVE_OFF                                 # 0x8848
TEXT_V131_MAX = 0x0100                                            # 256 B
TEXT_V131_VA  = PLUGIN_LOAD + TEXT_V131_OFF
RESERVE_OFF   = TEXT_V131_OFF + TEXT_V131_MAX                     # 0x8948
RESERVE_MAX   = FILMS_OFF - RESERVE_OFF                           # 25,896 B free in reserve!
assert RESERVE_OFF <= FILMS_OFF

# Dynamic font v2 globals populated in main() (SSOT for font_read_v131, text_aa_v131, verify!)
FONT_SLOT_BYTES = 0
FONT_VA         = 0
FONT_TAG_VA     = 0
FONT_BYTES      = 0
FONT_NGLYPHS    = 0                                               # n_slots = n_glyphs + 1
FONT_GLYPHS_OFF = 0
FONT_CRC32      = 0
FONT_FILE_BYTES = 0


def encode_glyph_str(text: str, seen: dict[str, int]) -> bytes:
    """Encode string into NUL-terminated variable-length glyph IDs (1B: 1..127, 2B: 128..16511, NO 0x00 inside)."""
    out = bytearray()
    for ch in text:
        gid = seen[ch]
        if 1 <= gid <= 127:
            out.append(gid)
        elif 128 <= gid <= FONT_MAX_ID:
            u = gid - 128
            out.append(0x80 | (u >> 7))
            out.append(0x80 | (u & 0x7F))
        else:
            raise ValueError(f"Glyph ID out of encodable range: {ch!r} -> {gid}")
    out.append(0)
    return bytes(out)


def decode_glyph_str(buf: bytes, max_slots: int | None = None) -> list[int]:
    """Reference decoder matching text_aa_v131 ARM assembly bit-for-bit."""
    ids: list[int] = []
    i = 0
    while i < len(buf):
        b0 = buf[i]
        i += 1
        if b0 == 0:
            break
        if b0 < 0x80:
            gid = b0
        else:
            if i >= len(buf) or buf[i] < 0x80:
                break
            b1 = buf[i]
            i += 1
            gid = 128 + (((b0 & 0x7F) << 7) | (b1 & 0x7F))
        if max_slots is not None and gid >= max_slots:
            continue
        ids.append(gid)
    return ids


def assign_glyph_ids_v2(raw_strings: dict[str, str]) -> tuple[dict[str, int], list[str]]:
    """Pin digits '0'..'9' to 1-byte slots 1..10; assign top-117 most frequent chars to 1-byte 11..127; rest 128.."""
    freq: collections.Counter[str] = collections.Counter()
    order: list[str] = []
    in_order: set[str] = set()
    for text in raw_strings.values():
        for ch in text:
            freq[ch] += 1
            if ch not in in_order:
                in_order.add(ch)
                order.append(ch)
    for d in "0123456789":
        if d not in in_order:
            in_order.add(d)
            order.append(d)

    digits = [str(d) for d in range(10)]
    non_digits = [ch for ch in order if ch not in set(digits)]
    # Sort descending by frequency (stable tie-break by encounter order) -> minimizes DATA_SEC byte usage!
    non_digits.sort(key=lambda ch: (-freq[ch], order.index(ch)))
    chars = digits + non_digits
    assert len(chars) <= FONT_V2_MAX_GLYPHS, (
        f"Glyph budget exceeded: {len(chars)} > {FONT_V2_MAX_GLYPHS} (120 KiB lower pad limit)"
    )
    seen = {ch: idx for idx, ch in enumerate(chars, start=1)}
    assert all(1 <= seen[str(d)] <= 127 for d in range(10))
    return seen, chars


def render_yahei_24_aa_v2(chars: list[str]) -> tuple[bytes, bytes, int, int]:
    """Render arbitrary count (<= FONT_V2_MAX_GLYPHS) of 24x24 2-bit AA Microsoft YaHei glyphs.
    Returns (widths_padded, glyph_bitmaps, n_slots, glyphs_off)."""
    n_slots = len(chars) + 1
    assert n_slots <= FONT_V2_MAX_SLOTS, f"n_slots={n_slots} > {FONT_V2_MAX_SLOTS}"
    widths_padded_len = (n_slots + 3) & ~3
    widths = bytearray(widths_padded_len)
    glyphs = bytearray(n_slots * FONT_GLYPH_SZ)

    gdi32 = ctypes.windll.gdi32
    hdc = gdi32.CreateCompatibleDC(0)
    hfont = gdi32.CreateFontW(-24, 0, 0, 0, 500, 0, 0, 0, 134, 0, 0, 4, 0, "Microsoft YaHei")
    gdi32.SelectObject(hdc, hfont)
    mat = V3._MAT2(0x10000, 0, 0, 0x10000)

    for idx, ch in enumerate(chars, start=1):
        gm = V3._GLYPHMETRICS()
        sz = gdi32.GetGlyphOutlineW(hdc, ord(ch), 5, ctypes.byref(gm), 0, None, ctypes.byref(mat))
        adv = max(6, min(24, gm.gmCellIncX)) if gm.gmCellIncX > 0 else (24 if ord(ch) > 0x7F else 10)
        widths[idx] = adv
        if ch == " " or sz <= 0 or sz > 2048:
            continue
        buf = (ctypes.c_ubyte * sz)()
        gdi32.GetGlyphOutlineW(hdc, ord(ch), 5, ctypes.byref(gm), sz, buf, ctypes.byref(mat))
        stride = (gm.gmBlackBoxX + 3) & ~3
        y0 = 20 - gm.gmptGlyphOriginY
        x0 = gm.gmptGlyphOriginX
        base = idx * FONT_GLYPH_SZ
        for r in range(gm.gmBlackBoxY):
            yy = y0 + r
            if 0 <= yy < 24:
                row_off = base + yy * 6
                for c in range(gm.gmBlackBoxX):
                    xx = x0 + c
                    if 0 <= xx < 24:
                        g = buf[r * stride + c]
                        lvl = 0 if g <= 2 else (1 if g <= 7 else (2 if g <= 12 else 3))
                        if lvl:
                            byte_i = xx >> 2
                            shift = (3 - (xx & 3)) * 2
                            glyphs[row_off + byte_i] |= (lvl << shift)

    gdi32.DeleteObject(hfont)
    gdi32.DeleteDC(hdc)
    return bytes(widths), bytes(glyphs), n_slots, widths_padded_len


def build_font_file_v2(widths_padded: bytes, glyph_bitmaps: bytes, n_slots: int) -> tuple[bytes, bytes, int, int]:
    """Assemble A:\\G95FONT.BIN v2 = 32 B header + widths_padded + glyph_bitmaps.
    Returns (font_file, payload, glyphs_off, crc32)."""
    glyphs_off = (n_slots + 3) & ~3
    assert len(widths_padded) == glyphs_off
    assert len(glyph_bitmaps) == n_slots * FONT_GLYPH_SZ
    payload = widths_padded + glyph_bitmaps
    assert len(payload) + FONT_TAG_BYTES <= PAD_TOTAL_BYTES, (
        f"Font payload {len(payload)} + tag {FONT_TAG_BYTES} > {PAD_TOTAL_BYTES} B"
    )
    crc = zlib.crc32(payload) & 0xFFFFFFFF
    hdr = struct.pack("<4sIIIIII4x", b"G95F", FONT_V2_VER, len(payload), n_slots, crc, glyphs_off, 0)
    assert len(hdr) == FONT_HDR_BYTES
    return hdr + payload, payload, glyphs_off, crc


def compute_font_layout_v2(payload_len: int) -> tuple[int, int, int]:
    """Return (font_slot_bytes, font_va, font_tag_va), top-aligned inside [PAD_LO_VA, PAD_HI_VA)."""
    slot_bytes = (payload_len + FONT_TAG_BYTES + 0xFF) & ~0xFF
    font_va = PAD_HI_VA - slot_bytes
    font_tag_va = font_va + payload_len
    assert PAD_LO_VA <= font_va, f"FONT_VA {font_va:#x} < PAD_LO_VA {PAD_LO_VA:#x}"
    assert font_tag_va + FONT_TAG_BYTES <= PAD_HI_VA
    assert (font_va & 0xFF) == 0
    return slot_bytes, font_va, font_tag_va


def build_v131_strings_and_font():
    """Build v13.1 strings with 2-byte glyph ID encoding + G95FONT.BIN v2 (no 254 cap, no 256B widths cap!)."""
    V130.V120_STRINGS["about_v"] = "NOVA V13.1"
    V130.V120_STRINGS["ht4_0"]   = "NOVA V13.1"

    # Pull raw strings & symbol table builder logic from V120/V130 via source transform (exact parity!)
    src = inspect.getsource(V120.build_v120_strings_and_font)

    # Apply V130 Sub-Picker 7 injections
    old_ptr = '+ \'"hv3_0","hv3_1","hv3_2"])\','
    new_ptr = (
        '+ \'"hv3_0","hv3_1","hv3_2", "he0_0","he0_1","he0_2"])\'\n'
        '        + \'\\n    add_ptrs("nd_ptrs", [f"nd_{i}" for i in range(6)])\','
    )
    assert old_ptr in src
    src = src.replace(old_ptr, new_ptr, 1)

    old_sp = '        \'        (sym["v3"], sym["rate_ptrs"],  sym["cnt4_ptrs"],  4,           S_FHD_MODE_B,  1),\\n\''
    new_sp = (
        old_sp + '\n'
        '        \'        (sym["e0"], sym["nd_ptrs"],    sym["cnt6_ptrs"],  6,           S_LIVEND_B,    0),\\n\''
    )
    assert old_sp in src
    src = src.replace(old_sp, new_sp, 1)

    # Patch the inner V81 string loop BEFORE `exec(str_src, ns)` so v2 IDs, widths, and 1B/2B encoding actually run!
    old_exec = '    exec(str_src, ns)\n    widths, font_bytes, data_sec, sym, n_glyphs = ns["build_v81_strings_and_font"]()'
    new_exec = (
        '    _o_seen = "    seen: dict[str, int] = {}"\n'
        '    _o_chk  = "    assert len(chars) <= max_glyphs, f\\"Glyph budget exceeded: {len(chars)} > {max_glyphs}\\""\n'
        '    _o_ren  = "    V3.FONT_MAX = FONT_MAX\\n    widths, font_bytes = V3.render_yahei_24_aa(chars)"\n'
        '    _o_enc  = "        buf.extend(bytes(seen[ch] for ch in text) + b\\"\\\\x00\\")"\n'
        '    assert _o_seen in str_src and _o_chk in str_src and _o_ren in str_src and _o_enc in str_src\n'
        '    _i0 = str_src.index(_o_seen)\n'
        '    _i1 = str_src.index(_o_ren) + len(_o_ren)\n'
        '    str_src = (\n'
        '        str_src[:_i0]\n'
        '        + "    seen, chars = assign_glyph_ids_v2(raw_strings)\\n"\n'
        '        + "    widths, font_bytes, _nslots, _goff = render_yahei_24_aa_v2(chars)\\n"\n'
        '        + "    _cap[\\"n_slots\\"], _cap[\\"glyphs_off\\"] = _nslots, _goff\\n"\n'
        '        + str_src[_i1:]\n'
        '    )\n'
        '    str_src = str_src.replace(_o_enc, "        buf.extend(encode_glyph_str(text, seen))", 1)\n'
        '    exec(str_src, ns)\n'
        '    widths, font_bytes, data_sec, sym, n_glyphs = ns["build_v81_strings_and_font"]()'
    )
    assert old_exec in src, "Missing inner exec anchor"
    src = src.replace(old_exec, new_exec, 1)

    # Drop the legacy 254 assertion inside V120 wrapper (replaced by FONT_V2_MAX_GLYPHS in assign_glyph_ids_v2!)
    old_254 = '    assert n_glyphs <= 254, f"Glyph budget exceeded: {n_glyphs} > 254"'
    assert old_254 in src
    src = src.replace(old_254, '    assert n_glyphs <= FONT_V2_MAX_GLYPHS', 1)

    # Pass cap['n_slots'] / cap['glyphs_off'] out cleanly
    old_ret = '    return widths, font_bytes, data_sec, sym, n_glyphs, cap["seen"], cap["rs"]'
    assert old_ret in src
    src = src.replace(old_ret, '    return widths, font_bytes, data_sec, sym, n_glyphs, cap["seen"], cap["rs"], cap["n_slots"], cap["glyphs_off"]', 1)

    ns = dict(globals())
    exec(src, ns)
    return ns["build_v120_strings_and_font"]()


def build_text_aa_tramp_v131() -> bytes:
    """4-byte Thumb-2 `b.w text_aa_v131` trampoline at legacy TEXT_VA (preserves caller LR!)."""
    code = S.assemble([f"b.w #{TEXT_V131_VA:#x}"], TEXT_VA, "text_aa_tramp_v131")
    assert len(code) == 4
    return code


def build_text_aa_v131(font_va: int, n_slots: int, glyphs_off: int) -> bytes:
    """Variable-length (1B: 1..127, 2B: 128..16,511) proportional 24x24 2-bit AA renderer.
    Reads widths[] from `font_va + 0` and bitmaps from `font_va + glyphs_off + id*144`.
    Exact ABI match to `text_aa_v73`: r0=dst, r1=stride, r2=str_ptr, r3=pal_ptr -> r0=end_dst.
    Preserves r4-r11, lr. Cortex-A9-safe Thumb-2, zero UDIV/SDIV, zero external BLs.
    """
    src = [
        "push {r4-r11, lr}",
        "mov r5, r0",                                             # cell dst
        "mov r6, r1",                                             # stride
        "mov r4, r2",                                             # str ptr
        "mov r8, r3",                                             # 4-color AA palette ptr
        *S.mm("r9", font_va),                                     # widths[] base at font_va + 0
        "ta_ch:",
        "ldrb r0, [r4], #1",
        "cmp r0, #0", "beq ta_done",                              # NUL terminator
        "cmp r0, #0x80", "blo ta_id_ok",                          # 0x01..0x7F -> 1-byte ID 1..127
        "ldrb r1, [r4], #1",
        "cmp r1, #0x80", "blo ta_done",                           # truncated/corrupt 2-byte seq -> stop safely
        "and r0, r0, #0x7f",
        "and r1, r1, #0x7f",
        "orr r0, r1, r0, lsl #7",
        "adds r0, r0, #128",                                      # 128..16,511
        "ta_id_ok:",
        *S.mm("r1", n_slots),
        "cmp r0, r1", "bhs ta_ch",                                # out-of-range ID -> skip safely!
        "ldrb r1, [r9, r0]",                                      # advance width = widths[id]
        "push {r1}",
        *S.mm("r7", font_va + glyphs_off),
        "movs r1, #144", "mul r0, r1", "add r7, r7, r0",          # glyph bitmap ptr
        "mov r11, r5", "movs r14, #24",
        "ta_row:",
        "mov r3, r11", "movs r1, #6",
        "ta_b:",
        "ldrb r2, [r7], #1",
        "cmp r2, #0", "bne ta_px",
        "adds r3, #16", "b ta_nb",
        "ta_px:", "movs r0, #4",
        "ta_p:",
        "lsrs r12, r2, #6", "and r12, r12, #3",
        "cmp r12, #0", "beq ta_sk",
        "ldr r10, [r8, r12, lsl #2]", "str r10, [r3]",
        "ta_sk:",
        "adds r3, #4", "lsls r2, r2, #2", "subs r0, #1", "bne ta_p",
        "ta_nb:", "subs r1, #1", "bne ta_b",
        "add r11, r11, r6", "subs r14, #1", "bne ta_row",
        "pop {r0}", "add r5, r5, r0, lsl #2",
        "b ta_ch",
        "ta_done:",
        "mov r0, r5",
        "pop {r4-r11, pc}",
    ]
    code = S.assemble(src, TEXT_V131_VA, "text_aa_v131")
    assert len(code) <= TEXT_V131_MAX, (len(code), TEXT_V131_MAX)
    return code


def build_font_read_v131() -> bytes:
    """v2 font loader (0x148 B LOWBUF bounce chunks -> FONT_VA): checks magic/v2/len/n_slots/glyphs_off/widths_off/CRC32.
    Writes 16 B slot-tail tag ('NVF2', crc, n_slots, glyphs_off) at FONT_TAG_VA. Fail-closed + A:\\G95FONT.LOG."""
    assert FONT_BYTES and FONT_NGLYPHS and FONT_CRC32 and FONT_FILE_BYTES and FONT_GLYPHS_OFF
    assert FONT_BYTES + FONT_TAG_BYTES <= FONT_SLOT_BYTES and FONT_VA + FONT_SLOT_BYTES == PAD_HI_VA
    assert PAD_LO_VA <= FONT_VA and FONT_TAG_VA + FONT_TAG_BYTES <= PAD_HI_VA
    src = [
        "push {r4-r8, lr}", "sub sp, #0x40",
        # (1) lower unused pad [PAD_LO_VA, FONT_VA) must still be untouched 0xFF
        *S.mm("r4", PAD_LO_VA), *S.mm("r5", FONT_VA),
        "fr_pad:", "cmp r4, r5", "bhs fr_pad_ok",
        "ldr r0, [r4], #4", "cmn r0, #1", "bne fr_e_pad", "b fr_pad",
        "fr_pad_ok:",
        # (2) open A:\G95FONT.BIN
        *S.mm("r0", PATH_FONT_VA), "add r1, sp, #0x20", "add r2, sp, #0x24",
        f"bl #{FS_PARSE:#x}", "cmp r0, #0", "bne fr_e_open",
        "movs r0, #2", "str r0, [sp]", "movs r0, #0", "str r0, [sp, #4]",
        "ldr r0, [sp, #0x20]", "add r1, sp, #0x08", "ldr r2, [sp, #0x24]", "movs r3, #2",
        f"bl #{FS_OPEN:#x}", "cmp r0, #0", "bne fr_e_open",
        # (3) 32 B v2 header into LOWBUF
        "movs r0, #0", "str r0, [sp]", "str r0, [sp, #4]",
        "ldr r0, [sp, #0x08]", *S.mm("r1", LOWBUF), "movs r2, #%d" % FONT_HDR_BYTES, "add r3, sp, #0x0c",
        f"bl #{FS_READ:#x}", "cmp r0, #0", "bne fr_e_hdr",
        "ldr r0, [sp, #0x0c]", "cmp r0, #%d" % FONT_HDR_BYTES, "bne fr_e_hdr",
        *S.mm("r4", LOWBUF),
        "ldr r0, [r4, #0]",  *S.mm("r1", FONT_MAGIC),      "cmp r0, r1", "bne fr_e_hdr",
        "ldr r0, [r4, #4]",  "cmp r0, #%d" % FONT_V2_VER,  "bne fr_e_hdr",
        "ldr r0, [r4, #8]",  *S.mm("r1", FONT_BYTES),      "cmp r0, r1", "bne fr_e_hdr",
        "ldr r0, [r4, #12]", *S.mm("r1", FONT_NGLYPHS),    "cmp r0, r1", "bne fr_e_hdr",
        "ldr r7, [r4, #16]",                                      # claimed CRC32
        "ldr r0, [r4, #20]", *S.mm("r1", FONT_GLYPHS_OFF), "cmp r0, r1", "bne fr_e_hdr",
        "ldr r0, [r4, #24]", "cmp r0, #0",                 "bne fr_e_hdr",
        # (4) payload: 0x148 B chunks -> LOWBUF -> CPU copy into FONT_VA
        "ldr r6, [sp, #0x08]",
        *S.mm("r4", FONT_VA), *S.mm("r5", FONT_BYTES), "movs r8, #0",
        "fr_rloop:", "cmp r5, #0", "beq fr_rdone",
        "movw r2, #0x148", "cmp r5, r2", "bhs fr_chunk",
        "mov r2, r5",
        "fr_chunk:",
        "movs r0, #0", "str r0, [sp]", "str r0, [sp, #4]",
        "mov r0, r6", *S.mm("r1", LOWBUF), "add r3, sp, #0x0c",
        f"bl #{FS_READ:#x}", "mov r8, r0", "cmp r8, #0", "bne fr_e_read",
        "ldr r3, [sp, #0x0c]",
        "cmp r3, #0", "beq fr_e_read",
        "cmp r3, r5", "bhi fr_e_read",
        "subs r5, r5, r3",
        *S.mm("r0", LOWBUF),
        "fr_cp:", "ldrb r1, [r0], #1", "strb r1, [r4], #1", "subs r3, #1", "bne fr_cp",
        "b fr_rloop",
        "fr_rdone:",
        "ldr r0, [sp, #0x08]", "movs r1, #0", f"bl #{FS_CLOSE:#x}",
        # (5) bitwise CRC32 over FONT_VA..+FONT_BYTES
        *S.mm("r4", FONT_VA), *S.mm("r5", FONT_BYTES), "add r5, r4",
        "mvn r6, #0", *S.mm("r8", 0xEDB88320),
        "fr_crc:", "ldrb r0, [r4], #1", "eor.w r6, r6, r0", "movs r1, #8",
        "fr_bit:", "lsrs r2, r6, #1", "bcc fr_bit0", "eor.w r6, r2, r8", "b fr_bitn",
        "fr_bit0:", "mov r6, r2",
        "fr_bitn:", "subs r1, #1", "bne fr_bit",
        "cmp r4, r5", "blo fr_crc",
        "mvn r6, r6", "cmp r6, r7", "bne fr_e_crc",
        # (6) success: write 16 B v2 tag ('NVF2', crc, n_slots, glyphs_off)
        *S.mm("r4", FONT_TAG_VA),
        *S.mm("r0", FONT_TAG_MAGIC),  "str r0, [r4, #0]",
        "str r6, [r4, #4]",
        *S.mm("r0", FONT_NGLYPHS),    "str r0, [r4, #8]",
        *S.mm("r0", FONT_GLYPHS_OFF), "str r0, [r4, #12]",
        "movs r0, #1", "b fr_done",
        # ---- failure paths ----
        "fr_e_pad:",  "mov r6, r0", "subs r5, r4, #4", "movs r0, #1", "b fr_log",
        "fr_e_open:", "movs r0, #2", "movs r5, #0", "movs r6, #0", "b fr_log",
        "fr_e_hdr:",  "ldr r0, [sp, #0x08]", "movs r1, #0", f"bl #{FS_CLOSE:#x}",
        "movs r0, #3", *S.mm("r5", LOWBUF), "ldr r6, [r5]", "b fr_log",
        "fr_e_read:", "ldr r0, [sp, #0x08]", "movs r1, #0", f"bl #{FS_CLOSE:#x}",
        "ldr r5, [sp, #0x0c]", "mov r6, r8", "movs r0, #4", "b fr_log",
        "fr_e_crc:",  "mov r5, r7", "movs r0, #5", "b fr_log",
        "fr_log:",
        *S.mm("r4", LOWBUF), *S.mm("r1", FONT_LOG_MAGIC), "str r1, [r4]",
        "str r0, [r4, #4]", "str r5, [r4, #8]", "str r6, [r4, #12]",
        *S.mm("r1", PAD_LO_VA), "ldr r1, [r1]", "str r1, [r4, #16]",
        *S.mm("r1", FONT_VA - 4), "ldr r1, [r1]", "str r1, [r4, #20]",
        *S.mm("r1", FONT_TAG_VA), "ldr r1, [r1]", "str r1, [r4, #24]",
        "movs r1, #0", "str r1, [r4, #28]",
        "mov r0, r4", "movs r1, #32", *S.mm("r2", PATH_FONTLOG_VA), f"bl #{FS_WRITE_VA:#x}",
        "movs r0, #0",
        "fr_done:", "add sp, #0x40", "pop {r4-r8, pc}",
    ]
    code = S.fix_external_bls(
        S.assemble(src, FONT_READ_VA, "font_read_v131"), FONT_READ_VA,
        [FS_PARSE, FS_OPEN, FS_READ, FS_READ, FS_CLOSE, FS_CLOSE, FS_CLOSE, FS_WRITE_VA])
    assert len(code) <= UNHOOK_OFF_IN_BLOCK, (len(code), UNHOOK_OFF_IN_BLOCK)
    return code


def _exec_with_v131(fn):
    """Run an inherited builder function in v13.1's globals namespace."""
    src_text = inspect.getsource(fn)
    ns = dict(globals())
    exec(src_text, ns)
    return ns[fn.__name__]


def _sync_vas() -> None:
    V1302._sync_vas()
    for name in (
        "STATE_MAGIC", "FONT_TAG_MAGIC", "FONT_SLOT_BYTES", "FONT_VA", "FONT_TAG_VA",
        "FONT_BYTES", "FONT_NGLYPHS", "FONT_GLYPHS_OFF", "FONT_CRC32", "FONT_FILE_BYTES",
        "RESERVE_OFF", "RESERVE_MAX",
    ):
        for mod in (
            V2, V3, V31, V34, V35, V40, V41, V42, V50, V60, V61, V70, V73, V80, V81, V82,
            V83, V84, V85, V86, V87, V88, V89, V90, V91, V92, V93, V94, V95, V96, V97, V98,
            V99, R12, V110, V111, V120, V121, V122, V123, V130, V1302,
        ):
            if hasattr(mod, name):
                setattr(mod, name, globals()[name])


def main() -> None:
    global FONT_SLOT_BYTES, FONT_VA, FONT_TAG_VA, FONT_BYTES, FONT_NGLYPHS
    global FONT_GLYPHS_OFF, FONT_CRC32, FONT_FILE_BYTES

    os.makedirs(OUT_DIR, exist_ok=True)
    _sync_vas()
    (
        widths_padded, glyph_bitmaps, data_sec, sym, n_glyphs, seen, rs, n_slots, glyphs_off
    ) = build_v131_strings_and_font()

    font_file, payload, glyphs_off_chk, crc = build_font_file_v2(widths_padded, glyph_bitmaps, n_slots)
    assert glyphs_off_chk == glyphs_off
    FONT_SLOT_BYTES, FONT_VA, FONT_TAG_VA = compute_font_layout_v2(len(payload))
    FONT_BYTES, FONT_NGLYPHS, FONT_GLYPHS_OFF = len(payload), n_slots, glyphs_off
    FONT_CRC32, FONT_FILE_BYTES = crc, len(font_file)
    _sync_vas()

    # Verify pixel widths using externalized widths[] + 2-byte glyph encoder roundtrip
    for k, v in rs.items():
        enc = encode_glyph_str(v, seen)
        assert decode_glyph_str(enc, max_slots=n_slots) == [seen[ch] for ch in v], f"Roundtrip failed: {k}"

    def px_w(txt: str) -> int:
        return sum(widths_padded[seen[ch]] for ch in txt)

    max_card_px, max_card_k = 0, ""
    for k, v in rs.items():
        if k.startswith(("hh", "hf", "hv", "ho", "he", "ht", "f24_", "vm5h")) and k[-2:] in ("_0", "_1", "_2"):
            w = px_w(v)
            if w > max_card_px:
                max_card_px, max_card_k = w, f"{k}={v!r}"
            assert w <= 240, f"Right-card overflow ({w} > 240 px): {k}={v!r}"
    for fk in ("ftr_home", "ftr_sub", "ftr_pick", "ftr_pre", "ftr_pres", "ftr_sp"):
        assert px_w(rs[fk]) <= 676, f"Footer overlap ({px_w(rs[fk])} > 676 px): {fk}={rs[fk]!r}"
    for pk in ("pk_ftr_ss", "pk_ftr_sub", "pk_hint_lut"):
        assert px_w(rs[pk]) <= 816, f"Peek footer overflow ({px_w(rs[pk])} > 816 px): {pk}={rs[pk]!r}"

    # Verify firmware anchors match locked v13.0.2-zh
    _prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    _pb   = open(os.path.join(BASE, "firmware/decoded/05_postboot1.bin"), "rb").read()
    assert all(b == 0xFF for b in _prog[PAD_FILE_OFF:A.PROGRAM_TAIL_FILE_OFF])
    assert struct.unpack_from("<I", _prog, 0x31C78C)[0] == ST_S2_VA
    assert struct.unpack_from("<I", _prog, 0x31C7A8)[0] == ME_PROMPT_VA
    assert struct.unpack_from("<I", _prog, 0x31C7B0)[0] + 0x41B == ME_LIMIT_VA
    assert struct.unpack_from("<I", _prog, 0x31C8E0)[0] == ME_SEL_VA
    assert struct.unpack_from("<HH", _prog, 0x38B578) == (0xFBB0, 0xF0F1)
    assert struct.unpack_from("<2I", _pb, NAT_LPCM_STR_OFF) == (NAT_LPCM_ORIG_W0, NAT_LPCM_ORIG_W1)

    new_key   = struct.unpack("<I", S.assemble([f"bl #{KEY_STUB_VA:#x}"],     KEY_SITE,      "k"))[0]
    new_fb    = struct.unpack("<I", S.assemble([f"b.w #{TRAMP_VA:#x}"],       FUNNEL_SITE,   "f"))[0]
    new_live  = struct.unpack("<I", S.assemble([f"bl #{LIVE_TRAMP_VA:#x}"],   LIVE_HOOK,     "l"))[0]
    new_still = struct.unpack("<I", S.assemble([f"b.w #{STILL_TRAMP_VA:#x}"], STILL_HOOK,    "s"))[0]
    new_vis   = struct.unpack("<I", S.assemble([f"bl #{VIS_HOOK_VA:#x}"],     VIS_SITE,      "v"))[0]
    new_touch = struct.unpack("<I", S.assemble([f"bl #{TOUCH_HOOK_VA:#x}"],   TOUCH_SITE,    "t"))[0]
    new_sscan = struct.unpack("<I", S.assemble([f"bl #{SSCAN_HOOK_VA:#x}"],   SSCAN_SITE,    "ss"))[0]
    new_fw4k  = struct.unpack("<I", S.assemble([f"bl #{FW4K_HOOK_VA:#x}"],    FW4K_SITE,     "fw"))[0]
    new_nat1  = struct.unpack("<I", S.assemble([f"bl #{NAT_VIS_HOOK_VA:#x}"], NAT_VIS1_SITE, "nv1"))[0]
    new_nat2  = struct.unpack("<I", S.assemble([f"bl #{NAT_VIS_HOOK_VA:#x}"], NAT_VIS2_SITE, "nv2"))[0]

    V130.build_livend_poll_v130 = V1302.build_livend_poll_v1302
    build_sync     = _exec_with_v131(V120.build_sync_v120)
    build_bg_task  = _exec_with_v131(V120.build_bg_task_v120)
    build_vid_app  = _exec_with_v131(V123.build_vid_apply_v123)
    build_fw4k     = _exec_with_v131(V123.build_fw4k_hook_v123)
    build_sscan    = _exec_with_v131(V120.build_sscan_hook_v120)
    build_nat_vis  = _exec_with_v131(V120.build_nat_vis_hook_v120)
    build_idgen    = _exec_with_v131(V120.build_idgen_v120)
    build_lut_read = _exec_with_v131(V120.build_lut_pack_read_v120)
    build_font_uh  = _exec_with_v131(V120.build_font_unhook_v120)
    build_font_blk = lambda: build_font_read_v131().ljust(UNHOOK_OFF_IN_BLOCK, b"\x00") + build_font_uh()

    parts = [
        ("installer_v130",    build_installer_v130(new_key, new_fb, new_live, new_still, new_vis, new_touch, new_sscan, new_fw4k, new_nat1, new_nat2), INST_OFF, INST_MAX),
        ("fs_write",          V2.build_fs_write(),                 FS_WRITE_OFF,    FS_WRITE_MAX),
        ("cfg_read_v130",     V73.build_cfg_read_v73(),            CFG_READ_OFF,    CFG_READ_MAX),
        ("sync_v130",         build_sync(),                        SYNC_OFF,        SYNC_MAX),
        ("helper",            V2.build_helper(),                   HELPER_OFF,      HELPER_MAX),
        ("tramp",             V2.build_tramp(),                    TRAMP_OFF,       TRAMP_MAX),
        ("swap_v96",          V96.build_swap_v96(),                SWAP_OFF,        SWAP_MAX),
        ("text_aa_tramp",     build_text_aa_tramp_v131(),          TEXT_OFF,        TEXT_MAX),
        ("toggle",            V31.build_toggle_pill_30(),          TOGGLE_OFF,      TOGGLE_MAX),
        ("fmt_u32_v81",       V81.build_fmt_u32_v81(sym),          FMT_U32_OFF,     FMT_U32_MAX),
        ("draw_v130",         build_draw_v130(sym),                DRAW_OFF,        DRAW_MAX),
        ("bg_task_v130",      build_bg_task(),                     BG_TASK_OFF,     BG_TASK_MAX),
        ("redraw_v42",        V42.build_redraw_v42(),              REDRAW_OFF,      REDRAW_MAX),
        ("erase",             V31.build_erase_v31(),               ERASE_OFF,       ERASE_MAX),
        ("vid_apply_v130",    build_vid_app(),                     VID_APPLY_OFF,   VID_APPLY_MAX),
        ("touch_hook_v96",    V96.build_touch_hook_v96(),          TOUCH_HOOK_OFF,  TOUCH_HOOK_MAX),
        ("sscan_hook_v130",   build_sscan(sym),                    SSCAN_HOOK_OFF,  SSCAN_HOOK_MAX),
        ("fw4k_hook_v130",    build_fw4k(),                        FW4K_HOOK_OFF,   FW4K_HOOK_MAX),
        ("nat_vis_v130",      build_nat_vis(),                     NAT_VIS_OFF,     NAT_VIS_MAX),
        ("idgen_v130",        build_idgen(sym),                    IDGEN_OFF,       IDGEN_MAX),
        ("ae_night_v84",      V84.build_ae_night_apply_v84(sym),   AE_NIGHT_OFF,    AE_NIGHT_MAX),
        ("live_tramp",        V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt131"),  LIVE_TRAMP_OFF,  LIVE_TRAMP_MAX),
        ("still_tramp",       V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st131"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub_v97",      V97.build_lut_stub_v97(sym),         LUT_STUB_OFF,    LUT_STUB_MAX),
        ("key_stub_v130",     build_key_stub_v130(sym),            KEY_STUB_OFF,    KEY_STUB_MAX),
        ("vis_hook",          V35.build_vis_hook_v35(),            VIS_HOOK_OFF,    VIS_HOOK_MAX),
        ("vis_reap",          V41.build_vis_reapply_v41(),         VIS_REAP_OFF,    VIS_REAP_MAX),
        ("lut_read",          build_lut_read(sym),                 LUT_READ_OFF,    LUT_READ_MAX),
        ("widths_legacy_pad", b"",                                 WIDTH_OFF,       WIDTH_MAX),
        ("data",              data_sec,                            DATA_OFF,        DATA_MAX),
        ("font_read_v131",    build_font_blk(),                    FONT_READ_OFF,   FONT_READ_MAX),
        ("livend_poll_v130",  V1302.build_livend_poll_v1302(),     LIVEND_OFF,      LIVEND_MAX),
        ("text_aa_v131",      build_text_aa_v131(FONT_VA, FONT_NGLYPHS, FONT_GLYPHS_OFF), TEXT_V131_OFF, TEXT_V131_MAX),
    ]

    img = bytearray(PLUGIN_SIZE)
    budget = {}
    over = [(n, len(c), m) for n, c, _, m in parts if len(c) > m]
    if over:
        for n, c, _, m in parts:
            print(f"  {n:18s}: {len(c):5d} / {m:5d} (free {m - len(c):5d})")
        raise AssertionError(f"Section overflow: {over}")
    for name, code, off, maxn in parts:
        if code:
            img[off:off + len(code)] = code
        budget[name] = {"off": hex(off), "len": len(code), "max": maxn, "free": maxn - len(code)}

    img[PATHS_OFF:PATHS_OFF + len(V110.V1.PATH_LOG)] = V110.V1.PATH_LOG
    img[PATHS_OFF + 0x18:PATHS_OFF + 0x18 + len(V110.V1.PATH_CFG)] = V110.V1.PATH_CFG
    img[PATHS_OFF + 0x30:PATHS_OFF + 0x30 + len(PATH_LUTS)] = PATH_LUTS
    assert budget["font_read_v131"]["len"] <= FONT_CODE_MAX
    img[PATH_FONT_VA - PLUGIN_LOAD:PATH_FONT_VA - PLUGIN_LOAD + len(PATH_FONT)] = PATH_FONT
    img[PATH_FONTLOG_VA - PLUGIN_LOAD:PATH_FONTLOG_VA - PLUGIN_LOAD + len(PATH_FONTLOG)] = PATH_FONTLOG
    assert not any(img[RESERVE_OFF:FILMS_OFF]), "v13.1 reserve must stay zero"
    assert not any(img[WIDTH_OFF:WIDTH_OFF + WIDTH_MAX]), "legacy widths slot must stay zero"

    recs = V110.LSEL.load_pack(V110.V1.NOVALUTS)
    for i, (_, idx, _) in enumerate(V110.ZH.FILMS_ZH):
        off = FILMS_OFF + i * TABLE_BYTES
        img[off:off + TABLE_BYTES] = V110.LSEL.pack_logical(recs[idx][2])

    struct.pack_into("<4sIIIIIII", img, 0, b"G95P", 0x00200001, PLUGIN_SIZE, 0x20, PLUGIN_LOAD, 0, 1, 1)
    struct.pack_into("<I", img, 0x14, zlib.crc32(img) & 0xFFFFFFFF)
    blob = bytes(img)
    sha = hashlib.sha256(blob).hexdigest()
    fsha = hashlib.sha256(font_file).hexdigest()
    with open(OUT, "wb") as fp:
        fp.write(blob)
    with open(OUT_FONT, "wb") as fp:
        fp.write(font_file)

    one_byte = sum(1 for gid in seen.values() if gid <= 127)
    two_byte = sum(1 for gid in seen.values() if gid >= 128)
    meta = {
        "version": "NOVA v13.1-zh",
        "path": OUT,
        "size": len(blob),
        "free_128k": 0x20000 - len(blob),
        "free_for_new_code": RESERVE_MAX + sum(b["free"] for k, b in budget.items() if k != "data"),
        "font": {
            "version": FONT_V2_VER,
            "path": OUT_FONT,
            "size": len(font_file),
            "sha256": fsha,
            "payload_bytes": FONT_BYTES,
            "n_slots": FONT_NGLYPHS,
            "n_glyphs": n_glyphs,
            "max_glyphs": FONT_V2_MAX_GLYPHS,
            "max_encodable_ids": FONT_MAX_ID,
            "glyphs_off": FONT_GLYPHS_OFF,
            "widths_off": 0,
            "payload_crc32": f"{FONT_CRC32:08x}",
            "va": hex(FONT_VA),
            "tag_va": hex(FONT_TAG_VA),
            "tag_magic": "NVF2",
            "slot_bytes": FONT_SLOT_BYTES,
            "pad_lo_va": hex(PAD_LO_VA),
            "pad_hi_va": hex(PAD_HI_VA),
            "free_pad_bytes": FONT_VA - PAD_LO_VA,
            "free_pad_glyphs": (FONT_VA - PAD_LO_VA) // (FONT_GLYPH_SZ + 1),
            "ids_1byte": one_byte,
            "ids_2byte": two_byte,
            "sd_path": "A:\\G95FONT.BIN",
        },
        "sha256": sha,
        "plugin_load": hex(PLUGIN_LOAD),
        "state_va": hex(STATE_VA),
        "state_magic": "N13F",
        "id_lut_va": hex(ID_LUT_VA),
        "text_aa_v131_va": hex(TEXT_V131_VA),
        "livend": {
            "poll_va": hex(LIVEND_VA),
            "me_active_va": hex(ME_ACTIVE_VA), "me_count_va": hex(ME_COUNT_VA),
            "me_prompt_va": hex(ME_PROMPT_VA), "me_limit_va": hex(ME_LIMIT_VA),
            "me_sel_va": hex(ME_SEL_VA),
        },
        "fw4k_site": hex(FW4K_SITE), "fw4k_hook_va": hex(FW4K_HOOK_VA),
        "nat_vis1_site": hex(NAT_VIS1_SITE), "nat_vis2_site": hex(NAT_VIS2_SITE),
        "nat_vis_hook_va": hex(NAT_VIS_HOOK_VA), "nat_menu_va": hex(NAT_MENU_VA),
        "nat_wl_ntsc_va": hex(NAT_WL_NTSC_VA), "nat_wl_pal_va": hex(NAT_WL_PAL_VA),
        "nat_unlock_qids": [hex(q) for q in NAT_UNLOCK_QIDS],
        "nat_qid_w7_vas": [hex(a) for a in NAT_QID_W7_VAS],
        "nat_lpcm_str_va": hex(NAT_LPCM_STR_VA),
        "glyphs": n_glyphs,
        "max_card_px": max_card_px,
        "max_card_key": max_card_k,
        "budget": budget,
    }
    with open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8") as fp:
        json.dump(meta, fp, indent=2, ensure_ascii=False)

    print(f"BUILT NOVA v13.1-zh (Font v2): {OUT} ({len(blob)} B, sha256={sha[:12]}...)")
    print(f"  G95FONT.BIN v2: {OUT_FONT} ({len(font_file)} B, sha256={fsha[:12]}...)")
    print(f"  glyphs: {n_glyphs}/{FONT_V2_MAX_GLYPHS} (1B={one_byte}, 2B={two_byte}, enc_max={FONT_MAX_ID})")
    print(f"  font slot: {FONT_VA:#x}..{FONT_VA + FONT_SLOT_BYTES:#x} ({FONT_SLOT_BYTES} B), lower pad free: {FONT_VA - PAD_LO_VA:,} B (~{(FONT_VA - PAD_LO_VA) // 145} more glyphs)")
    print(f"  data: {budget['data']['len']}/{budget['data']['max']} (free {budget['data']['free']})")
    print(f"  font_read_v131: {budget['font_read_v131']['len']}/{budget['font_read_v131']['max']} (free {budget['font_read_v131']['free']})")
    print(f"  text_aa_v131  : {budget['text_aa_v131']['len']}/{budget['text_aa_v131']['max']} (free {budget['text_aa_v131']['free']})")
    print(f"  reserve free  : {RESERVE_MAX:,} B  |  max_card={max_card_px}/240px ({max_card_k})")


if __name__ == "__main__":
    main()
