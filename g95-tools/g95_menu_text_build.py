#!/usr/bin/env python3
"""G95 playback text menu: b748ec5b key state machine + a text display hook.

Start point: archive/snapshots/2026-12-13_b748ec5b_menu_playback_verified/
(b748ec5b..., hardware PASS on 2026-12-12).  The key half is copied from that
builder without a logic change:

  * hook 0x83F78EF6, call the original key scan FIRST (NOVA order), then read
    `ks` at 0x06258348 and never write it;
  * Playback edge toggles the playback-mode flag; the first AF/AE edge in
    playback opens the menu, later AF/AE edges cycle sel 0..2;
  * leaving playback closes the menu and clears the load guard, so the next
    Playback reloads the plugin and the installer writes A:\\G95MENU.BIN.

The one substantive addition is the display half (hardware PASS on 2026-12-12,
research/evidence/menu_draw_hw_2026-12-12.json + menu_text_lut_hw_2026-12-12.json):

  * swap funnel patch 0x848DE420 (postboot1, Thumb): the 4-byte original
    `push {r4,r5,r6,lr} / subs r2,#0x14` (word 0x3A14B570) is replaced by
    `b.w trampoline`; the trampoline replays the prologue and continues at
    0x848DE424 when it does not suppress;
  * while the menu bit is set the trampoline draws three text rows into both
    scanout buffers (S = [0x07F9F810+0x2C], w/h/stride/bufA/bufB from the
    surface record), writes the current front index back to *idxp, calls
    eglWaitClient and returns 1;
  * eglWaitClient comes from the firmware's own EGL export table
    (g95_menu_text_egl.py): 0x8490F872, not eglWaitGL 0x84911102 (the drain
    bug that hung the camera historically).

Deliberately NOT here (none of it existed in the hardware-verified
2026-12-12 build; it was all added for "auto open", which never worked):
60-frame settle window, drawn gate, armed release window, key sanitiser,
close-time log write, 24 looks / scrolling window, per-look serial, serial
numbers, LUT hooks.  The LUT layer is a later step on top of this image.

Layout (plugin load 0x847D0000):

  0x0020 installer                0x02E0 debug log
  0x03A0 cache sync               0x04C0 key stub
  0x0640 log path                 0x0660 ARM cache helper
  0x0680 swap trampoline          0x06C0 swap body
  0x0800 draw                     0x0900 text renderer
  0x0A20 font map (96 B) + glyphs 0x0B20 row string pointers
  0x0B40 strings
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import sys
import zlib

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_lut_selector_build as S                                # noqa: E402
import g95_menu_text_egl as EGL                                  # noqa: E402

OUT_DIR = os.environ.get("G95_MENU_TEXT_OUTDIR",
                         os.path.join(BASE, "archive/experiments/menu_text"))
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "menu_text_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT
HDR = 0x20
INST_OFF = 0x020
INST_MAX = 0x2C0
LOG_OFF = 0x2E0
LOG_MAX = 0xC0
SYNC_OFF = 0x3A0
SYNC_MAX = 0x120
STUB_OFF = 0x4C0
STUB_MAX = 0x140
PATH_OFF = 0x600
HELPER_OFF = 0x620
HELPER_MAX = 0x20
TRAMP_OFF = 0x640
TRAMP_MAX = 0x40
SWAP_OFF = 0x680
SWAP_MAX = 0x120
DRAW_OFF = 0x7A0
DRAW_MAX = 0x280
TEXT_OFF = 0xA20
TEXT_MAX = 0x120
FONT_OFF = 0xB40
FONT_MAP = 0x60                   # 0x20..0x7F -> glyph slot
GLYPH_H = 7
GLYPH_SLOTS = 16
GLYPH_OFF = FONT_OFF + FONT_MAP
FONT_END = GLYPH_OFF + GLYPH_SLOTS * GLYPH_H
POINT_OFF = 0xC20                 # 3 row string pointers
STR_OFF = 0xC40
PLUGIN_SIZE = 0xD00

INST_VA = PLUGIN_LOAD + INST_OFF
LOG_VA = PLUGIN_LOAD + LOG_OFF
SYNC_VA = PLUGIN_LOAD + SYNC_OFF
STUB_VA = PLUGIN_LOAD + STUB_OFF
HELPER_VA = PLUGIN_LOAD + HELPER_OFF
TRAMP_VA = PLUGIN_LOAD + TRAMP_OFF
SWAP_VA = PLUGIN_LOAD + SWAP_OFF
DRAW_VA = PLUGIN_LOAD + DRAW_OFF
TEXT_VA = PLUGIN_LOAD + TEXT_OFF
FONT_MAP_VA = PLUGIN_LOAD + FONT_OFF
GLYPH_VA = PLUGIN_LOAD + GLYPH_OFF
POINT_VA = PLUGIN_LOAD + POINT_OFF
STR_VA = PLUGIN_LOAD + STR_OFF

# ---- key half: unchanged from b748ec5b --------------------------------
KEYSCAN_SITE = A.program_link_to_runtime(0x040F8EF6)
KEYSCAN_ORIG = 0xFE84F177
KEYSCAN_TARGET = A.program_link_to_runtime(0x04270C02)
KEY_STATE = 0x06258348
KEY_STATE_PREV = 0x0625839C

EVENT_HOOK = A.program_link_to_runtime(0x0445AF82)
EVENT_ORIG_WORD = 0xFC51F7FF
EVENT_OLD_WORDS = (0xF28DF0F5, 0xF2BDF0F5)
LIVE_HOOK = A.program_link_to_runtime(0x041DC506)
LIVE_ORIG_WORD = 0xFB37F7FF
LIVE_STALE_WORD = 0xF4FBF364
STILL_HOOK = A.program_link_to_runtime(0x041DC99E)
STILL_ORIG_WORD = 0xB8EBF7FF
STILL_STALE_WORD = 0xB2CFF364
UI_HOOK = 0x847F0034
UI_ORIG_WORD = 0x22149905
UI_STALE_WORDS = (0xFFA4F7D0, 0xFF64F7D0)

STATE_VA = 0x847C0D00
STATE_MAGIC = 0x554E454D                   # 'MENU'
STATE_BYTES = 0x80
LOWBUF = 0x0639A140
GUARD_VA = 0x847C0E00
PATH_ACT = b"A:" + bytes([92]) + b"G95MENU.BIN" + bytes([0])

# State layout (all u32).  0x00..0x40 are the b748ec5b fields, unchanged;
# the display hook appends at 0x44.. so a 128 B log keeps its old meaning.
S_MAGIC = 0x00
S_OPEN = 0x04
S_CLOSE = 0x08
S_SEL = 0x0C
S_DPOS = 0x10
S_DNEG = 0x14
S_HOLD = 0x18
S_FLAGS = 0x1C       # bit0 menu_open, bit1 fired
S_W3 = 0x20
S_SCANS = 0x24
S_LASTDIAL = 0x28
S_SITE = 0x2C
S_INSTALL = 0x30
S_HITS = 0x34
S_SEEN = 0x38
S_PREV_AF = 0x3C
S_PREV_PLAY = 0x40
S_DRAWS = 0x44       # NEW: swap entries that drew the menu (+1 each)
S_S = 0x48           # NEW: surface record S seen on the last draw attempt
S_FRONT = 0x4C       # NEW: front buffer index kept on the last draw
S_FSITE = 0x50       # NEW: funnel site word read before the patch
S_FINST = 0x54       # NEW: 1 = funnel patched by this install
S_EGLW = 0x58        # NEW: eglWaitClient entry this image calls
S_BUFB = 0x5C        # NEW: bufB used for the second draw (diagnostics)

# ---- display half: swap funnel (postboot1, Thumb) --------------------
FUNNEL_SITE = A.postboot_common_to_runtime(0x048DE420)
FUNNEL_ORIG = 0x3A14B570                   # push {r4,r5,r6,lr} / subs r2,#0x14
FUNNEL_CONT = A.postboot_common_to_runtime(0x048DE424)
SCREEN_CTX = 0x07F9F810                    # screen context; +0x2C -> surface S
EGL_WAIT_CLIENT_COMMON, _, _ = EGL.func("eglWaitClient")
EGL_WAIT_CLIENT = A.postboot_common_to_runtime(EGL_WAIT_CLIENT_COMMON)
assert EGL_WAIT_CLIENT == 0x8490F872, hex(EGL_WAIT_CLIENT)
assert EGL.func("eglWaitGL")[0] == 0x04911102, "eglWaitGL moved"

# ---- drawing geometry (same panel numbers as the verified build) ------
SCALE = 4
GLYPH_W = 5
CELL_W = (GLYPH_W + 1) * SCALE             # 24 px per character cell
BOX_Y, BOX_X, BOX_W, BOX_H = 192, 256, 512, 288
BORDER = 4
BAR_Y0, BAR_X, BAR_W, BAR_H = 224, 288, 448, 48
BAR_DY = 80
TEXT_X = 320
TEXT_DY0 = 10                              # y = bar_y + 10 = 234
MARK_X, MARK_W = 288, 6
COL_BG = 0x101020FF
COL_WHITE = 0xFFFFFFFF
COL_BAR = 0x202020FF
COL_BAR_SEL = 0x606060FF
ROWS = 3
LABELS = ("LUT OFF", "VELVIA 50", "ACROS")
PANEL_W, PANEL_H, PANEL_STRIDE = 1024, 768, 4096

assert BOX_X >= 0 and BOX_X + BOX_W <= PANEL_W
assert BOX_Y >= 0 and BOX_Y + BOX_H <= PANEL_H
assert BAR_X >= BOX_X and BAR_X + BAR_W <= BOX_X + BOX_W
assert BAR_Y0 >= BOX_Y and BAR_Y0 + BAR_DY * (ROWS - 1) + BAR_H <= BOX_Y + BOX_H
assert TEXT_X + max(len(s) for s in LABELS) * CELL_W <= BAR_X + BAR_W
assert MARK_X >= BAR_X and MARK_X + MARK_W <= TEXT_X
assert TEXT_DY0 + GLYPH_H * SCALE <= BAR_H

FS_PARSE = A.program_link_to_runtime(0x0437F534)
FS_OPEN = A.program_link_to_runtime(0x042E8268)
FS_WRITE = A.program_link_to_runtime(0x042E8552)
FS_CLOSE = A.program_link_to_runtime(0x042E839E)
FS_FLUSH = A.program_link_to_runtime(0x043C285E)
DCACHE_CLEAN = A.program_link_to_runtime(0x044CAFFC)

# 5x7 glyphs, bit7 = leftmost column (5 bits live in 7..3).
GLYPHS = {
    "A": (0x70, 0x88, 0x88, 0xF8, 0x88, 0x88, 0x88),
    "C": (0x70, 0x88, 0x80, 0x80, 0x80, 0x88, 0x70),
    "E": (0xF8, 0x80, 0x80, 0xF0, 0x80, 0x80, 0xF8),
    "F": (0xF8, 0x80, 0x80, 0xF0, 0x80, 0x80, 0x80),
    "I": (0xF8, 0x20, 0x20, 0x20, 0x20, 0x20, 0xF8),
    "L": (0x80, 0x80, 0x80, 0x80, 0x80, 0x80, 0xF8),
    "O": (0x70, 0x88, 0x88, 0x88, 0x88, 0x88, 0x70),
    "R": (0xF0, 0x88, 0x88, 0xF0, 0xA0, 0x90, 0x88),
    "S": (0x78, 0x80, 0x80, 0x70, 0x08, 0x08, 0xF0),
    "T": (0xF8, 0x20, 0x20, 0x20, 0x20, 0x20, 0x20),
    "U": (0x88, 0x88, 0x88, 0x88, 0x88, 0x88, 0x70),
    "V": (0x88, 0x88, 0x88, 0x88, 0x88, 0x50, 0x20),
    "5": (0xF8, 0x80, 0xF0, 0x08, 0x08, 0x88, 0x70),
    "0": (0x70, 0x88, 0x98, 0xA8, 0xC8, 0x88, 0x70),
}
SLOT_BLANK = len(GLYPHS)                   # 14
SLOT_SPARE = 15
SLOT = {ch: i for i, ch in enumerate(GLYPHS)}


def font_map() -> bytes:
    """96 B map: ASCII 0x20..0x7F -> glyph slot (unknown -> blank)."""
    out = bytearray([SLOT_BLANK] * 96)
    for ch, slot in SLOT.items():
        out[ord(ch) - 0x20] = slot
        if ch.isalpha():
            out[ord(ch.lower()) - 0x20] = slot
    return bytes(out)


def glyphs() -> bytes:
    out = bytearray()
    for ch in GLYPHS:
        assert len(GLYPHS[ch]) == GLYPH_H
        out += bytes(GLYPHS[ch])
    out += bytes(GLYPH_H)                  # blank slot
    out += b"\0" * (GLYPH_H * (SLOT_SPARE - SLOT_BLANK))   # spare slot
    assert len(out) == GLYPH_SLOTS * GLYPH_H
    return bytes(out)


def strings() -> tuple[bytes, dict[str, int]]:
    blob, offs = bytearray(), {}
    for lab in LABELS:
        offs[lab] = len(blob)
        blob += lab.encode("ascii") + b"\0"
    blob += b"\0" * (-len(blob) % 4)
    return bytes(blob), offs


def build_stub() -> bytes:
    """Key half, verbatim from b748ec5b (no logic change)."""
    src = [
        "push {r0-r7, lr}",
        f"bl #{KEYSCAN_TARGET:#x}",          # NOVA: original scan first
        *S.mm("r3", STATE_VA),
        "ldr r0, [r3, #%d]" % S_HITS,
        "adds r0, #1",
        "str r0, [r3, #%d]" % S_HITS,
        "ldr r12, [r3]",
        "str r12, [r3, #%d]" % S_SEEN,
        *S.mm("r0", STATE_MAGIC),
        "cmp r12, r0",
        "bne ks_done",
        "ldr r0, [r3, #%d]" % S_SCANS,
        "adds r0, #1",
        "str r0, [r3, #%d]" % S_SCANS,
        *S.mm("r4", KEY_STATE),
        "ldr r0, [r4]",                      # word0: AF/AE 0x400
        "ldr r6, [r3, #%d]" % S_PREV_AF,
        "str r0, [r3, #%d]" % S_PREV_AF,
        "ldr r2, [r4, #0xc]",                # word3: Playback 0x20
        "ldr r7, [r3, #%d]" % S_PREV_PLAY,
        "str r2, [r3, #%d]" % S_PREV_PLAY,
        "str r2, [r3, #%d]" % S_W3,
        # Playback rising edge toggles the playback-mode flag (bit1).
        "tst r2, #0x20",
        "beq play_done",
        "tst r7, #0x20",
        "bne play_done",
        "ldr r1, [r3, #%d]" % S_FLAGS,
        "eor r1, r1, #2",
        "str r1, [r3, #%d]" % S_FLAGS,
        "tst r1, #2",
        "bne play_done",
        # Leaving playback: close the menu if it was open.
        "tst r1, #1",
        "beq play_done",
        "bic r1, r1, #1",
        "str r1, [r3, #%d]" % S_FLAGS,
        "ldr r0, [r3, #%d]" % S_CLOSE,
        "adds r0, #1",
        "str r0, [r3, #%d]" % S_CLOSE,
        # Clear the load guard on close only: the next Playback press reloads
        # and writes the final state (open/steps/close/draws) to the log.
        *S.mm("r5", GUARD_VA),
        "movs r0, #0",
        "str r0, [r5]",
        "b play_done",
        "play_done:",
        # AF/AE rising edge while in playback: first press opens the menu,
        # later presses cycle the selection 0..2. Playback exit closes it.
        "tst r0, #0x400",
        "beq af_done",
        "tst r6, #0x400",
        "bne af_done",
        "ldr r1, [r3, #%d]" % S_FLAGS,
        "tst r1, #2",
        "beq af_done",
        "tst r1, #1",
        "beq af_open",
        # Menu open: sel = (sel + 1) % 3.
        "ldr r0, [r3, #%d]" % S_SEL,
        "adds r0, #1",
        "cmp r0, #3",
        "blo af_sel_ok",
        "movs r0, #0",
        "af_sel_ok:",
        "str r0, [r3, #%d]" % S_SEL,
        "ldr r0, [r3, #%d]" % S_DPOS,   # selection-step counter
        "adds r0, #1",
        "str r0, [r3, #%d]" % S_DPOS,
        "b af_done",
        "af_open:",
        "orr r1, r1, #1",
        "str r1, [r3, #%d]" % S_FLAGS,
        "ldr r0, [r3, #%d]" % S_OPEN,
        "adds r0, #1",
        "str r0, [r3, #%d]" % S_OPEN,
        "movs r0, #0",
        "str r0, [r3, #%d]" % S_SEL,
        "af_done:",
        "ks_done:",
        "pop {r0-r7, lr}",
        "bx lr",
    ]
    return S.fix_external_bls(S.assemble(src, STUB_VA, "menu text stub"),
                              STUB_VA, [KEYSCAN_TARGET])


def build_log() -> bytes:
    """Debug log (b748ec5b, unchanged)."""
    src = [
        "push {r4-r7, lr}",
        "sub sp, #0x40",
        "mov r7, r0",
        "mov r6, r1",
        "mov r5, r2",
        "mov r0, r5",
        "add r1, sp, #0x2c",
        "add r2, sp, #0x30",
        f"bl #{FS_PARSE:#x}",
        "movs r0, #1",
        "str r0, [sp]",
        "movs r0, #0",
        "str r0, [sp, #4]",
        "ldr r0, [sp, #0x2c]",
        "add r1, sp, #0x24",
        "ldr r2, [sp, #0x30]",
        "movs r3, #1",
        f"bl #{FS_OPEN:#x}",
        "cmp r0, #0",
        "bne log_done",
        "movs r0, #0",
        "str r0, [sp]",
        "str r0, [sp, #4]",
        "ldr r0, [sp, #0x24]",
        "mov r1, r7",
        "mov r2, r6",
        "add r3, sp, #0x20",
        f"bl #{FS_WRITE:#x}",
        "ldr r0, [sp, #0x24]",
        "movs r1, #0",
        f"bl #{FS_CLOSE:#x}",
        f"bl #{FS_FLUSH:#x}",
        "log_done:",
        "add sp, #0x40",
        "pop {r4-r7, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, LOG_VA, "debug log"), LOG_VA,
        [FS_PARSE, FS_OPEN, FS_WRITE, FS_CLOSE, FS_FLUSH])


def build_sync() -> bytes:
    """Cache sync: plugin, every patched site page, state."""
    src = ["push {r4-r7, lr}"]
    for addr, size in ((PLUGIN_LOAD, PLUGIN_SIZE),
                       (KEYSCAN_SITE & ~0x3F, 0x80),
                       (FUNNEL_SITE & ~0x3F, 0x80),
                       (EVENT_HOOK & ~0x3F, 0x80),
                       (LIVE_HOOK & ~0x3F, 0x80),
                       (STILL_HOOK & ~0x3F, 0x80),
                       (UI_HOOK & ~0x3F, 0x80),
                       (STATE_VA, STATE_BYTES)):
        src += [*S.mm("r0", addr), *S.mm("r1", size),
                *S.mm("r12", DCACHE_CLEAN), "blx r12"]
    src += [*S.mm("r12", HELPER_VA), "blx r12", "pop {r4-r7, pc}"]
    return S.assemble(src, SYNC_VA, "menu text sync")


def build_helper() -> bytes:
    src = """
        mov r0, #0
        mcr p15, 0, r0, c7, c1, 0
        mcr p15, 0, r0, c7, c1, 6
        mcr p15, 0, r0, c7, c10, 4
        mcr p15, 0, r0, c7, c5, 4
        bx lr
    """
    return S.assemble_arm(src, HELPER_VA, "menu text helper")


def build_text() -> bytes:
    """5x7 glyph -> 32 bpp pixels. r0=dst, r1=stride, r2=string."""
    src = [
        "push {r4-r11, lr}",
        "mov r4, r2",                      # string
        "mov r5, r0",                      # current character cell
        "mov r6, r1",                      # stride
        *S.mm("r8", FONT_MAP_VA),
        *S.mm("r9", GLYPH_VA),
        "movs r10, #0",
        "subs r10, #1",                    # 0xFFFFFFFF
        "text_char:",
        "ldrb r0, [r4], #1",
        "cmp r0, #0",
        "beq text_done",
        "cmp r0, #0x20",
        "bhs text_hi",
        "movs r0, #0x20",
        "text_hi:",
        "cmp r0, #0x7f",
        "bls text_lo",
        "movs r0, #0x20",
        "text_lo:",
        "subs r0, #0x20",
        "ldrb r7, [r8, r0]",               # glyph slot
        "movs r0, #%d" % GLYPH_H,
        "mul r7, r0",                      # slot * 7
        "add r7, r9",                      # glyph bytes
        "mov r11, r5",                     # current scanline
        "movs r14, #%d" % GLYPH_H,         # 7 glyph rows (lr is saved)
        "text_row:",
        "ldrb r12, [r7], #1",
        "movs r1, #%d" % SCALE,            # vertical scale
        "text_dy:",
        "mov r2, r12",
        "lsls r2, r2, #24",                # bit7 = leftmost column
        "mov r3, r11",
        "movs r0, #%d" % GLYPH_W,
        "text_dx:",
        "lsls r2, r2, #1",
        "bcc text_skip",
        "str r10, [r3]",
        "str r10, [r3, #4]",
        "str r10, [r3, #8]",
        "str r10, [r3, #12]",
        "text_skip:",
        "adds r3, #%d" % (SCALE * 4),
        "subs r0, #1",
        "bne text_dx",
        "add r11, r11, r6",
        "subs r1, #1",
        "bne text_dy",
        "subs r14, #1",
        "bne text_row",
        "adds r5, #%d" % (CELL_W * 4),
        "b text_char",
        "text_done:",
        "pop {r4-r11, pc}",
    ]
    return S.assemble(src, TEXT_VA, "menu text renderer")


def build_draw() -> bytes:
    """r0=buf, r1=stride, r2=sel -> box, 3 bars, highlight, text."""
    src = ["push {r4-r11, lr}", "mov r9, r0", "mov r10, r1", "mov r11, r2"]
    n = [0]

    def rect(y, x, w, h, colour):
        """Static rectangle; r5 walks the rows at the stride pitch."""
        n[0] += 1
        k = n[0]
        return [
            *S.mm("r0", y), "mul r0, r10",
            *S.mm("r1", x * 4), "add r0, r0, r1",
            "add r5, r9, r0",
            *S.mm("r4", colour), *S.mm("r7", h),
            f"rrow{k}:",
            *S.mm("r6", w), "mov r0, r5",
            f"rcol{k}:",
            "str r4, [r0]",
            "adds r0, #4",
            "subs r6, #1", f"bne rcol{k}",
            "add r5, r5, r10",
            "subs r7, #1", f"bne rrow{k}",
        ]

    def band(label, width):
        """Bar/marker rows: r5 = row start, colour r4, h in r7.

        The width counter is reloaded *inside* the label, because the row
        advance jumps back to the label (a counter loaded before it would be
        consumed only once and the next row would run 2^32 times).
        """
        return [
            f"{label}:",
            *S.mm("r6", width), "mov r0, r5",
            f"{label}c:",
            "str r4, [r0]",
            "adds r0, #4",
            "subs r6, #1", f"bne {label}c",
            "add r5, r5, r10",
            "subs r7, #1", f"bne {label}",
        ]

    src += rect(BOX_Y, BOX_X, BOX_W, BOX_H, COL_BG)
    src += rect(BOX_Y, BOX_X, BOX_W, BORDER, COL_WHITE)
    src += rect(BOX_Y + BOX_H - BORDER, BOX_X, BOX_W, BORDER, COL_WHITE)
    src += rect(BOX_Y, BOX_X, BORDER, BOX_H, COL_WHITE)
    src += rect(BOX_Y, BOX_X + BOX_W - BORDER, BORDER, BOX_H, COL_WHITE)
    src += [
        "movs r8, #0",                     # row 0..2
        "draw_row:",
        "mov r0, r8", "movs r1, #%d" % BAR_DY, "mul r0, r1",
        "adds r0, #%d" % BAR_Y0,
        "mul r0, r10",
        *S.mm("r1", BAR_X * 4), "add r0, r0, r1", "add r5, r9, r0",
        *S.mm("r4", COL_BAR),
        "cmp r8, r11",
        "bne draw_bg_ok",
        *S.mm("r4", COL_BAR_SEL),
        "draw_bg_ok:",
        *S.mm("r7", BAR_H),
    ]
    src += band("draw_bar", BAR_W)
    src += [
        "cmp r8, r11",
        "bne draw_text",
        # selected-row marker: white block at the bar's left edge
        "mov r0, r8", "movs r1, #%d" % BAR_DY, "mul r0, r1",
        "adds r0, #%d" % BAR_Y0, "mul r0, r10",
        *S.mm("r1", MARK_X * 4), "add r0, r0, r1", "add r5, r9, r0",
        *S.mm("r4", COL_WHITE), *S.mm("r7", BAR_H),
    ]
    src += band("draw_mark", MARK_W)
    src += [
        "draw_text:",
        "mov r0, r8", "movs r1, #%d" % BAR_DY, "mul r0, r1",
        "adds r0, #%d" % (BAR_Y0 + TEXT_DY0),
        "mul r0, r10",
        *S.mm("r1", TEXT_X * 4), "add r0, r0, r1", "add r0, r9, r0",
        *S.mm("r2", POINT_VA),
        "lsls r1, r8, #2",
        "ldr r2, [r2, r1]",
        "mov r1, r10",
        f"bl #{TEXT_VA:#x}",
        "adds r8, #1",
        "cmp r8, #%d" % ROWS,
        "blt draw_row",
        "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(S.assemble(src, DRAW_VA, "menu text draw"),
                              DRAW_VA, [TEXT_VA])


def build_swap() -> bytes:
    """r0=surface, r1=idxp -> 1 = suppressed (drew), 0 = let the swap run."""
    src = [
        "push {r4-r11, lr}",
        "mov r5, r1",                      # idxp
        *S.mm("r6", STATE_VA),
        "ldr r0, [r6, #%d]" % S_FLAGS,
        "tst r0, #1",
        "beq swap_no",
        *S.mm("r7", SCREEN_CTX),
        "ldr r7, [r7, #0x2c]",             # surface record S
        *S.mm("r0", S_S), "add r0, r6, r0",
        "str r7, [r0]",                    # diagnostics: S as seen
        *S.mm("r0", 0x04000000), "cmp r7, r0", "blo swap_no",
        *S.mm("r0", 0x08000000), "cmp r7, r0", "bhs swap_no",
        "tst r7, #3", "bne swap_no",
        # Only the hardware-verified panel layout is drawn: 1024x768, stride
        # 4096, 32 bpp.  Anything else falls through to the real swap.
        "ldrh r0, [r7, #0x08]", *S.mm("r1", PANEL_W), "cmp r0, r1", "bne swap_no",
        "ldrh r0, [r7, #0x0a]", *S.mm("r1", PANEL_H), "cmp r0, r1", "bne swap_no",
        "ldrh r9, [r7, #0x0c]", *S.mm("r1", PANEL_STRIDE), "cmp r9, r1",
        "bne swap_no",
        "ldrh r8, [r7, #0x0e]",            # front index
        *S.mm("r0", S_FRONT), "add r0, r6, r0",
        "strh r8, [r0]",                   # diagnostics: front index
        "ldr r10, [r7, #0x10]",            # bufA
        "cmp r10, #0", "beq swap_no",      # CBZ is low-register only
        "tst r10, #3", "bne swap_no",
        "ldr r0, [r7, #0x14]",             # bufB
        "cmp r0, #0", "beq swap_no",
        "tst r0, #3", "bne swap_no",
        "str r0, [r6, #%d]" % S_BUFB,
        "mov r0, r10", "mov r1, r9",
        "ldr r2, [r6, #%d]" % S_SEL,
        f"bl #{DRAW_VA:#x}",
        "ldr r0, [r6, #%d]" % S_BUFB,
        "mov r1, r9",
        "ldr r2, [r6, #%d]" % S_SEL,
        f"bl #{DRAW_VA:#x}",
        "strh r8, [r5]",                   # keep the frozen front index
        f"bl #{EGL_WAIT_CLIENT:#x}",       # drain the queue; NOT eglWaitGL
        "ldr r0, [r6, #%d]" % S_DRAWS,
        "adds r0, #1",
        "str r0, [r6, #%d]" % S_DRAWS,
        "movs r0, #1",
        "b swap_done",
        "swap_no:",
        "movs r0, #0",
        "swap_done:",
        "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, SWAP_VA, "menu text swap"), SWAP_VA,
        [DRAW_VA, DRAW_VA, EGL_WAIT_CLIENT])


def build_tramp() -> bytes:
    src = [
        "push {r0-r3, r12, lr}",
        f"bl #{SWAP_VA:#x}",
        "cmp r0, #1", "beq suppress",
        "pop {r0-r3, r12, lr}",
        "push {r4, r5, r6, lr}",           # replay the patched prologue
        "subs r2, #0x14",
        f"b.w #{FUNNEL_CONT:#x}",
        "suppress:",
        "pop {r0-r3, r12, lr}",
        "movs r0, #1",
        "bx lr",
    ]
    return S.fix_external_bls(S.assemble(src, TRAMP_VA, "menu text tramp"),
                              TRAMP_VA, [SWAP_VA])


def build_installer(new_bl: int, new_fb: int) -> bytes:
    src = [
        "push {r4-r11, lr}",
        "sub sp, #0x20",
        # Restore the LUT/UI hooks of the older diagnostic builds (b748ec5b).
        *S.mm("r4", LIVE_HOOK), "ldr r0, [r4]",
        *S.mm("r1", LIVE_STALE_WORD), "cmp r0, r1", "bne cl_live",
        *S.mm("r1", LIVE_ORIG_WORD), "str r1, [r4]",
        "cl_live:",
        *S.mm("r4", STILL_HOOK), "ldr r0, [r4]",
        *S.mm("r1", STILL_STALE_WORD), "cmp r0, r1", "bne cl_still",
        *S.mm("r1", STILL_ORIG_WORD), "str r1, [r4]",
        "cl_still:",
        *S.mm("r4", UI_HOOK), "ldr r0, [r4]",
        *S.mm("r1", UI_STALE_WORDS[0]), "cmp r0, r1", "beq cl_ui",
        *S.mm("r1", UI_STALE_WORDS[1]), "cmp r0, r1", "bne cl_ui_done",
        "cl_ui:", *S.mm("r1", UI_ORIG_WORD), "str r1, [r4]",
        "cl_ui_done:",
        *S.mm("r4", EVENT_HOOK), "ldr r0, [r4]",
        *S.mm("r1", EVENT_OLD_WORDS[0]), "cmp r0, r1", "beq cl_ev",
        *S.mm("r1", EVENT_OLD_WORDS[1]), "cmp r0, r1", "bne cl_ev_done",
        "cl_ev:", *S.mm("r1", EVENT_ORIG_WORD), "str r1, [r4]",
        "cl_ev_done:",
        # State init: magic + zero the rest on the first load.
        *S.mm("r4", STATE_VA), "ldr r0, [r4]",
        *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "beq state_ok",
        "str r1, [r4]",
        "mov r5, r4", "adds r5, #4", "movs r0, #0", "movs r1, #31",
        "clear_state:",
        "str r0, [r5], #4", "subs r1, #1", "bne clear_state",
        # First load only: start in playback mode.  The menu bit (bit0) stays
        # clear until the user presses AF/AE in playback; that is also the
        # first-frame guard of the display hook (no draw before a swap has
        # been seen by the playback UI).
        "movs r0, #2",
        "str r0, [r4, #%d]" % S_FLAGS,
        "state_ok:",
        # Key-scan hook (read-only stub); report the pre-write site word.
        *S.mm("r4", KEYSCAN_SITE), "ldr r8, [r4]",
        *S.mm("r5", STATE_VA), "str r8, [r5, #%d]" % S_SITE,
        "movs r7, #0",
        *S.mm("r1", KEYSCAN_ORIG), "cmp r8, r1", "bne ks_done",
        *S.mm("r1", new_bl), "str r1, [r4]", "orr r7, r7, #1",
        "ks_done:",
        *S.mm("r5", STATE_VA), "str r7, [r5, #%d]" % S_INSTALL,
        # Swap-funnel hook: patch the 4-byte prologue.  Idempotent: a reload
        # that already finds our own b.w rewrites the same word, and
        # install=1 is only reported when the original word was there.
        *S.mm("r4", FUNNEL_SITE), "ldr r8, [r4]",
        "str r8, [r5, #%d]" % S_FSITE,
        "movs r7, #0",
        *S.mm("r1", FUNNEL_ORIG), "cmp r8, r1", "beq fb_patch",
        *S.mm("r1", new_fb), "cmp r8, r1", "bne fb_done",
        "fb_patch:",
        *S.mm("r1", new_fb), "str r1, [r4]",
        *S.mm("r1", FUNNEL_ORIG), "cmp r8, r1", "bne fb_done",
        "movs r7, #1",
        "fb_done:",
        "str r7, [r5, #%d]" % S_FINST,
        *S.mm("r1", EGL_WAIT_CLIENT), "str r1, [r5, #%d]" % S_EGLW,
        # Copy the persistent state to the low buffer and log it.
        *S.mm("r5", LOWBUF), *S.mm("r6", STATE_VA), "mov r7, r5",
        "movw r0, #%d" % (STATE_BYTES // 4),
        "copy_state:",
        "ldr r1, [r6], #4", "str r1, [r7], #4",
        "subs r0, #1", "bne copy_state",
        "mov r0, r5", "movw r1, #%d" % STATE_BYTES,
        *S.mm("r2", PLUGIN_LOAD + PATH_OFF),
        f"bl #{LOG_VA:#x}",
        f"bl #{SYNC_VA:#x}",
        "add sp, #0x20",
        "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, INST_VA, "menu text installer"), INST_VA,
        [LOG_VA, SYNC_VA])


def sections() -> dict[str, tuple[bytes, int, int]]:
    """name -> (code, section offset, max size) for the budget table."""
    return {
        "installer": (b"", INST_OFF, INST_MAX),     # filled by main()
        "log": (build_log(), LOG_OFF, LOG_MAX),
        "sync": (build_sync(), SYNC_OFF, SYNC_MAX),
        "stub": (build_stub(), STUB_OFF, STUB_MAX),
        "helper": (build_helper(), HELPER_OFF, HELPER_MAX),
        "tramp": (build_tramp(), TRAMP_OFF, TRAMP_MAX),
        "swap": (build_swap(), SWAP_OFF, SWAP_MAX),
        "draw": (build_draw(), DRAW_OFF, DRAW_MAX),
        "text": (build_text(), TEXT_OFF, TEXT_MAX),
        "font": (font_map() + glyphs(), FONT_OFF, POINT_OFF - FONT_OFF),
        "strings": (strings()[0], STR_OFF, PLUGIN_SIZE - STR_OFF),
    }


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    assert STATE_VA == 0x847C0D00
    assert STATE_VA + STATE_BYTES <= 0x847C0E00
    assert S_BUFB + 4 <= STATE_BYTES
    assert FONT_END <= POINT_OFF
    assert POINT_OFF + 4 * ROWS <= STR_OFF
    new_bl = struct.unpack(
        "<I", S.assemble([f"bl #{STUB_VA:#x}"], KEYSCAN_SITE, "ks hook"))[0]
    new_fb = struct.unpack(
        "<I", S.assemble([f"b.w #{TRAMP_VA:#x}"], FUNNEL_SITE, "fb hook"))[0]
    stub, logfn, sync = build_stub(), build_log(), build_sync()
    helper, inst = build_helper(), build_installer(new_bl, new_fb)
    tramp, swap, draw, text = (build_tramp(), build_swap(), build_draw(),
                               build_text())
    fmap, gly = font_map(), glyphs()
    strs, offs = strings()
    for name, code, maxn in (("stub", stub, STUB_MAX), ("log", logfn, LOG_MAX),
                             ("sync", sync, SYNC_MAX),
                             ("helper", helper, HELPER_MAX),
                             ("tramp", tramp, TRAMP_MAX), ("swap", swap, SWAP_MAX),
                             ("draw", draw, DRAW_MAX), ("text", text, TEXT_MAX),
                             ("installer", inst, INST_MAX)):
        assert len(code) <= maxn, (name, len(code), maxn)

    blob = bytearray(PLUGIN_SIZE)
    blob[INST_OFF:INST_OFF + len(inst)] = inst
    blob[LOG_OFF:LOG_OFF + len(logfn)] = logfn
    blob[SYNC_OFF:SYNC_OFF + len(sync)] = sync
    blob[STUB_OFF:STUB_OFF + len(stub)] = stub
    blob[PATH_OFF:PATH_OFF + len(PATH_ACT)] = PATH_ACT
    blob[HELPER_OFF:HELPER_OFF + len(helper)] = helper
    blob[TRAMP_OFF:TRAMP_OFF + len(tramp)] = tramp
    blob[SWAP_OFF:SWAP_OFF + len(swap)] = swap
    blob[DRAW_OFF:DRAW_OFF + len(draw)] = draw
    blob[TEXT_OFF:TEXT_OFF + len(text)] = text
    blob[FONT_OFF:FONT_OFF + len(fmap)] = fmap
    blob[GLYPH_OFF:GLYPH_OFF + len(gly)] = gly
    blob[STR_OFF:STR_OFF + len(strs)] = strs
    for i, lab in enumerate(LABELS):
        struct.pack_into("<I", blob, POINT_OFF + 4 * i, STR_VA + offs[lab])
    assert len(fmap) == FONT_MAP and len(gly) == GLYPH_SLOTS * GLYPH_H
    assert FONT_END <= POINT_OFF and POINT_OFF + 4 * ROWS <= STR_OFF
    assert STR_OFF + len(strs) <= PLUGIN_SIZE
    assert INST_OFF + len(inst) <= LOG_OFF
    assert LOG_OFF + len(logfn) <= SYNC_OFF
    assert SYNC_OFF + len(sync) <= STUB_OFF
    assert STUB_OFF + len(stub) <= PATH_OFF
    assert PATH_OFF + len(PATH_ACT) <= HELPER_OFF
    assert HELPER_OFF + len(helper) <= TRAMP_OFF
    assert TRAMP_OFF + len(tramp) <= SWAP_OFF
    assert SWAP_OFF + len(swap) <= DRAW_OFF
    assert DRAW_OFF + len(draw) <= TEXT_OFF
    assert TEXT_OFF + len(text) <= FONT_OFF

    hdr = bytearray(HDR)
    hdr[0:4] = b"G95P"
    struct.pack_into("<HHIIIIII", hdr, 4, 1, HDR, PLUGIN_SIZE, HDR,
                     PLUGIN_LOAD, 0, 1, 1)
    blob[0:HDR] = hdr
    crc = S.crc32_bitwise(bytes(blob))
    assert crc == (zlib.crc32(bytes(blob)) & 0xFFFFFFFF)
    struct.pack_into("<I", blob, 0x14, crc)
    check = bytearray(blob)
    struct.pack_into("<I", check, 0x14, 0)
    assert S.crc32_bitwise(bytes(check)) == crc
    open(OUT, "wb").write(bytes(blob))

    sizes = {
        "installer": (len(inst), INST_OFF, INST_MAX),
        "log": (len(logfn), LOG_OFF, LOG_MAX),
        "sync": (len(sync), SYNC_OFF, SYNC_MAX),
        "stub": (len(stub), STUB_OFF, STUB_MAX),
        "helper": (len(helper), HELPER_OFF, HELPER_MAX),
        "tramp": (len(tramp), TRAMP_OFF, TRAMP_MAX),
        "swap": (len(swap), SWAP_OFF, SWAP_MAX),
        "draw": (len(draw), DRAW_OFF, DRAW_MAX),
        "text": (len(text), TEXT_OFF, TEXT_MAX),
        "font": (len(fmap) + len(gly), FONT_OFF, POINT_OFF - FONT_OFF),
        "strings": (len(strs), STR_OFF, PLUGIN_SIZE - STR_OFF),
    }
    report = {
        "plugin": OUT, "size": PLUGIN_SIZE,
        "sha256": hashlib.sha256(bytes(blob)).hexdigest(),
        "keyscan_site": hex(KEYSCAN_SITE), "keyscan_orig": hex(KEYSCAN_ORIG),
        "keyscan_target": hex(KEYSCAN_TARGET), "new_bl": hex(new_bl),
        "stub": hex(STUB_VA), "key_state": hex(KEY_STATE),
        "state_va": hex(STATE_VA), "state_magic": hex(STATE_MAGIC),
        "state_bytes": STATE_BYTES, "path": PATH_ACT.decode("latin1"),
        "funnel_site": hex(FUNNEL_SITE), "funnel_orig": hex(FUNNEL_ORIG),
        "funnel_cont": hex(FUNNEL_CONT), "new_fb": hex(new_fb),
        "tramp": hex(TRAMP_VA), "swap": hex(SWAP_VA), "draw": hex(DRAW_VA),
        "text": hex(TEXT_VA), "screen_ctx": hex(SCREEN_CTX),
        "egl_wait_client": hex(EGL_WAIT_CLIENT),
        "egl_wait_client_source": {
            "export_table": hex(EGL.EXPORT_TABLE),
            "name_addr": hex(EGL.func("eglWaitClient")[2]),
            "func_word": hex(EGL.func("eglWaitClient")[1]),
        },
        "egl_wait_gl_not_used": hex(
            A.postboot_common_to_runtime(EGL.func("eglWaitGL")[0])),
        "labels": list(LABELS), "rows": ROWS,
        "budget": {k: {"used": v[0], "offset": hex(v[1]), "max": v[2],
                       "free": v[2] - v[0]} for k, v in sizes.items()},
        "installer_len": len(inst), "log_len": len(logfn),
        "sync_len": len(sync), "stub_len": len(stub),
        "tramp_len": len(tramp), "swap_len": len(swap),
        "draw_len": len(draw), "text_len": len(text),
        "font_len": len(fmap) + len(gly), "strings_len": len(strs),
    }
    open(REPORT, "w", encoding="utf-8").write(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    print("built", OUT)


if __name__ == "__main__":
    main()
