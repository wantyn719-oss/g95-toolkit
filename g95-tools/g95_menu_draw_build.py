#!/usr/bin/env python3
"""G95 playback menu: LUT OFF + 24 looks in a 3-row scrolling window.

Input:
  * key scan hook 0x83F78EF6 (original scan first): AF/AE opens the menu,
    d-pad moves the selection, SET closes, Playback exit closes.  The first
    load only enters playback mode (S_FLAGS=2); the menu bit (bit0) is left
    to the AF/AE rising edge, the only path proven on hardware
    (menu_text_lut_hw_2026-12-12.json).  G95_MENU_AUTO_OPEN=1 restores the
    old first-load S_FLAGS=3 (never verified on hardware).
  * swap funnel 0x848DE420: after a 60-frame settle the playback swap is
    suppressed, both scanout buffers are drawn (1024x768, stride 4096,
    32 bpp, S=[0x07F9F810+0x2C]) and the front index is kept.  Every funnel
    entry also bumps an independent S_SWAPS counter so the card distinguishes
    "swap never entered", "settle not reached" and "menu bit cleared before
    the draw".
  * close (key paths) is RAM-only: the close reporter snapshots word0/word3/
    settle/flags/drawn/reason into the state block and sets S_CLOSELOG, then
    clears the load guard.  It calls no FS/cache helper (a key-scan context
    doing FS hung the camera: incident_2026-12-10_engine_from_keyloop_hang).
    The guard clear makes the payload reinstall on the next postboot1 UI
    iteration; that installer already does FS there and writes the state --
    close snapshot included -- to A:\\G95DRAW.BIN with S_LOGKIND=2.
  * consumer 0x8415114E: only the copy handed to the stock UI gets the
    d-pad/SET bits (0x2F) stripped while the menu is open and drawn; ks is
    never modified.
  * live/still LUT commits 0x8405C506 / 0x8405C99E (b.w) apply the selected
    2916-byte table with a per-look monotonic signature serial.

Menu data is one 25-entry table (LUT OFF + the 24 NOVA Fuji looks):
    +0x00 const char *label      +0x04 u32 2916-byte table (0 = OFF)
    +0x08 u32 flags             +0x0C u32 reserved
Rows show win..win+2 and the selection stays visible; labels are rendered at
runtime from a 1-bit 5x7 ASCII font (scale 4) so text costs a few hundred
bytes instead of a pre-rendered bitmap per label.

Layout (plugin load 0x847D0000):
  0x0020 installer            0x0440 debug log
  0x0500 cache sync           0x06C0 key stub
  0x0900 log path             0x0940 ARM cache helper
  0x0980 funnel trampoline    0x09C0 swap
  0x0AA0 draw                 0x0C80 close report
  0x0F00 text renderer (1-bit font -> 32 bpp)
  0x0FC0 LUT stub             0x1080 live trampoline
  0x10C0 still trampoline     0x1100 consumer sanitizer
  0x11C0 consumer scratch     0x1240 25 x look entry (16 B)
  0x1400 strings              0x1520 font map + glyphs
  TABLE_OFF                    24 x 2916-byte packed tables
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
import g95_lut_select as L                                        # noqa: E402
import g95_lut_multilook_build as ML                              # noqa: E402

OUT_DIR = os.environ.get("G95_MENU_DRAW_OUTDIR",
                         os.path.join(BASE, "archive/experiments/menu_draw"))
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "menu_draw_report.json")
MULTILOOK2 = os.path.join(BASE, "archive/experiments/lut_multilook2/G95LDR.BIN")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT
HDR = 0x20
INST_OFF = 0x020
LOG_OFF = 0x440
# Hard bound: the installer may not run into the log function.  Derived from
# the layout instead of a round number, because the post-sync read-back adds
# the write verification (2026-12-13).
INST_MAX = LOG_OFF - INST_OFF
LOG_MAX = 0xB0
SYNC_OFF = 0x500
SYNC_MAX = 0x1C0
STUB_OFF = 0x6C0
STUB_MAX = 0x240
PATH_OFF = 0x900
HELPER_OFF = 0x940
TRAMP_OFF = 0x980
SWAP_OFF = 0x9C0
DRAW_OFF = 0xAA0
DRAW_MAX = 0x480
CLOSE_OFF = 0xC80
CLOSE_MAX = 0x280
TEXT_OFF = 0xF00
TEXT_MAX = 0x100
LUT_STUB_OFF = 0xFC0
LUT_STUB_MAX = 0xC0
LIVE_TRAMP_OFF = 0x1080
STILL_TRAMP_OFF = 0x10C0
CONSUMER_OFF = 0x1100
CONSUMER_MAX = 0x80
SCRATCH_OFF = 0x11C0
LOOKTAB_OFF = 0x1240
LOOK_ENT = 0x10
LOOK_COUNT = 25
STRING_OFF = 0x1400
FONT_OFF = 0x1520            # map (96 B) then glyphs (7 B each)
GLYPH_OFF = FONT_OFF + 0x60
TABLE_BYTES = 2916
TABLE_COUNT = 24
TABLE_OFF = 0x1700
STOCK_OFF = 0x18000          # STOCK_BUF at PLUGIN_LOAD+0x18000
PLUGIN_WINDOW = 0x20000      # postboot1 loads at PLUGIN_LOAD+0x20000

SCALE = 4
GLYPH_W = 5
GLYPH_H = 7
CELL_W = (GLYPH_W + 1) * SCALE
FONT_MAP_FIRST = 0x20
FONT_MAP_LAST = 0x7F

# 5x7 uppercase/digits/punctuation glyphs (1 bit per pixel, rows top-down).
FONT5X7 = {
    " ": ("00000",) * 7,
    "-": ("00000", "00000", "00000", "11111", "00000", "00000", "00000"),
    ".": ("00000", "00000", "00000", "00000", "00000", "01100", "01100"),
    "/": ("00001", "00001", "00010", "00100", "01000", "10000", "10000"),
    ":": ("00000", "01100", "01100", "00000", "01100", "01100", "00000"),
    ",": ("00000", "00000", "00000", "00000", "01100", "00100", "01000"),
    "+": ("00000", "00100", "00100", "11111", "00100", "00100", "00000"),
    "(": ("00010", "00100", "01000", "01000", "01000", "00100", "00010"),
    ")": ("01000", "00100", "00010", "00010", "00010", "00100", "01000"),
    "%": ("11001", "11010", "00010", "00100", "01000", "01011", "10011"),
    "?": ("01110", "10001", "00001", "00010", "00100", "00000", "00100"),
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "B": ("11110", "10001", "10001", "11110", "10001", "10001", "11110"),
    "C": ("01110", "10001", "10000", "10000", "10000", "10001", "01110"),
    "D": ("11110", "10001", "10001", "10001", "10001", "10001", "11110"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    "G": ("01110", "10001", "10000", "10111", "10001", "10001", "01111"),
    "H": ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    "I": ("11111", "00100", "00100", "00100", "00100", "00100", "11111"),
    "J": ("00111", "00010", "00010", "00010", "00010", "10010", "01100"),
    "K": ("10001", "10010", "10100", "11000", "10100", "10010", "10001"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "M": ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "Q": ("01110", "10001", "10001", "10001", "10101", "10010", "01101"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "U": ("10001", "10001", "10001", "10001", "10001", "10001", "01110"),
    "V": ("10001", "10001", "10001", "10001", "10001", "01010", "00100"),
    "W": ("10001", "10001", "10001", "10101", "10101", "11011", "10001"),
    "X": ("10001", "10001", "01010", "00100", "01010", "10001", "10001"),
    "Y": ("10001", "10001", "01010", "00100", "00100", "00100", "00100"),
    "Z": ("11111", "00001", "00010", "00100", "01000", "10000", "11111"),
    "0": ("01110", "10001", "10011", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00010", "00100", "01000", "11111"),
    "3": ("11111", "00010", "00100", "00010", "00001", "10001", "01110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "10000", "11110", "00001", "00001", "11110"),
    "6": ("00110", "01000", "10000", "11110", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00010", "01100"),
}
GLYPH_SLOTS = list(FONT5X7)          # slot 0 = blank space
GLYPH_INDEX = {ch: i for i, ch in enumerate(GLYPH_SLOTS)}
BLANK_SLOT = 0


def glyph_bytes(ch: str) -> bytes:
    return bytes(int(row, 2) << 3 for row in FONT5X7[ch])


def build_font() -> tuple[bytes, bytes]:
    """1-bit font: 96-entry map (0x20..0x7F) + 7 bytes per glyph slot."""
    fmap = bytearray([BLANK_SLOT]) * (FONT_MAP_LAST - FONT_MAP_FIRST + 1)
    for i in range(FONT_MAP_LAST - FONT_MAP_FIRST + 1):
        ch = chr(FONT_MAP_FIRST + i)
        fmap[i] = GLYPH_INDEX.get(ch, BLANK_SLOT)
    glyphs = b"".join(glyph_bytes(ch) for ch in GLYPH_SLOTS)
    return bytes(fmap), glyphs


LOOK_TEXTS = ["LUT OFF"] + [name.upper() for name, _ in ML.LOOKS]
assert len(LOOK_TEXTS) == LOOK_COUNT
# Per-look flags: OFF = 0, the tested Acros entry keeps flags=5 (chroma only),
# the other Fuji looks use NOVA's production value 7.
LOOK_FLAGS = [0] + [5 if name == "Acros 100" else 7 for name, _ in ML.LOOKS]


def build_strings() -> tuple[list[int], bytes]:
    offs, blob = [], bytearray()
    for text in LOOK_TEXTS:
        offs.append(len(blob))
        blob += text.encode("ascii") + b"\0"
    return offs, bytes(blob)


STRING_OFFS, STRING_BLOB = build_strings()
STRING_BYTES = len(STRING_BLOB)
FONT_MAP, GLYPH_BLOB = build_font()
FONT_MAP_BYTES = len(FONT_MAP)
GLYPH_BYTES = len(GLYPH_BLOB)
assert GLYPH_OFF == FONT_OFF + FONT_MAP_BYTES

TABLE_OFF = (GLYPH_OFF + GLYPH_BYTES + 0x3F) & ~0x3F
PLUGIN_SIZE = (TABLE_OFF + TABLE_COUNT * TABLE_BYTES + 0xFF) & ~0xFF

INST_VA = PLUGIN_LOAD + INST_OFF
LOG_VA = PLUGIN_LOAD + LOG_OFF
SYNC_VA = PLUGIN_LOAD + SYNC_OFF
STUB_VA = PLUGIN_LOAD + STUB_OFF
HELPER_VA = PLUGIN_LOAD + HELPER_OFF
TRAMP_VA = PLUGIN_LOAD + TRAMP_OFF
SWAP_VA = PLUGIN_LOAD + SWAP_OFF
DRAW_VA = PLUGIN_LOAD + DRAW_OFF
CLOSE_VA = PLUGIN_LOAD + CLOSE_OFF
TEXT_VA = PLUGIN_LOAD + TEXT_OFF
LUT_STUB_VA = PLUGIN_LOAD + LUT_STUB_OFF
CONSUMER_VA = PLUGIN_LOAD + CONSUMER_OFF
SCRATCH = PLUGIN_LOAD + SCRATCH_OFF
LOOKTAB_VA = PLUGIN_LOAD + LOOKTAB_OFF
STRING_VA = PLUGIN_LOAD + STRING_OFF
FONT_MAP_VA = PLUGIN_LOAD + FONT_OFF
GLYPH_VA = PLUGIN_LOAD + GLYPH_OFF
LIVE_TRAMP_VA = 0x847C0F00
STILL_TRAMP_VA = 0x847C0F40
LIVE_HOOK = A.program_link_to_runtime(0x041DC506)   # 0x8405C506
LIVE_ORIG = 0xFB37F7FF
STILL_HOOK = A.program_link_to_runtime(0x041DC99E)  # 0x8405C99E
STILL_ORIG = 0xB8EBF7FF
LUT_ORIG_RT = A.program_link_to_runtime(0x041DBB78) # 0x8405BB78


def look_table_va(item: int) -> int:
    """Runtime address of the packed table for item 1..24 (0 = LUT OFF)."""
    assert 1 <= item < LOOK_COUNT
    return PLUGIN_LOAD + TABLE_OFF + (item - 1) * TABLE_BYTES


def look_string_va(item: int) -> int:
    return STRING_VA + STRING_OFFS[item]


LUT_TABLE_VELVIA = look_table_va(2)   # item 2 = Velvia 50 (LOOKS[1])
LUT_TABLE_ACROS = look_table_va(1)    # item 1 = Acros 100 (LOOKS[0])
STOCK_BUF = 0x847E8000
assert STOCK_BUF == PLUGIN_LOAD + STOCK_OFF
CONSUMER_HOOK = A.program_link_to_runtime(0x042D114E)  # 0x8415114E
CONSUMER_ORIG = 0x41F0E92D
CONSUMER_CONT = A.program_link_to_runtime(0x042D1152)
EGL_WAIT_CLIENT = A.postboot_common_to_runtime(0x0490F872)  # eglWaitClient
HOLD_FRAMES = 1200
STOCK_WORDS = 0xB78 // 4

KEYSCAN_SITE = A.program_link_to_runtime(0x040F8EF6)
KEYSCAN_ORIG = 0xFE84F177
KEYSCAN_TARGET = A.program_link_to_runtime(0x04270C02)
KEY_STATE = 0x06258348
# Release mask for the load window, limited to bits observed on hardware
# (research/map/g95-key-bits.md): word0 = AF/AE 0x400, up 0x4, down 0x8;
# word3 = Playback 0x20.  SET 0x20 in word0 is inferred, never observed; a
# sticky high bit would keep the window armed forever (menu dead), so it is
# not part of the *level* wait.  Edges are still suppressed while armed
# because the stub refreshes S_PREV_* on every armed scan.
KEY_MASK0 = 0x400 | 0x4 | 0x8               # 0x40C
KEY_MASK3 = 0x20                            # Playback

EVENT_HOOK = A.program_link_to_runtime(0x0445AF82)
EVENT_ORIG_WORD = 0xFC51F7FF
EVENT_OLD_WORDS = (0xF28DF0F5, 0xF2BDF0F5)
LIVE_ORIG_WORD = 0xFB37F7FF
LIVE_STALE_WORD = 0xF4FBF364
STILL_ORIG_WORD = 0xB8EBF7FF
STILL_STALE_WORD = 0xB2CFF364
UI_HOOK = 0x847F0034
UI_ORIG_WORD = 0x22149905
UI_STALE_WORDS = (0xFFA4F7D0, 0xFF64F7D0)

STATE_VA = 0x847C0D00
STATE_MAGIC = 0x324E554D                   # 'MNU2'
STATE_BYTES = 0xE0
TAIL_MAGIC = 0x31444E4D                    # 'MND1' diagnostic-tail magic
LOWBUF = 0x0639A140
GUARD_VA = 0x847C0E00
PATH_ACT = b"A:" + bytes([92]) + b"G95DRAW.BIN" + bytes([0])
# The hardware-verified menu flow is "load -> AF/AE rising edge opens"
# (menu_text_lut_hw_2026-12-12.json).  Pre-setting the menu bit at install
# was never verified and lost the 2026-12-13 tests to a close before the first
# draw.  Keep it behind an explicit build switch, default off.
AUTO_OPEN = os.environ.get("G95_MENU_AUTO_OPEN", "0") == "1"
# 2026-12-13: the only thing the card log could not answer was "did the hook
# ever run after the install".  The installer writes the log at install time,
# before any hook can execute, and a second log only exists after a close --
# which itself needs the key hook.  With this switch the key stub requests
# exactly one reload when the load window disarms (the first post-install key
# scan): the installer then logs S_HITS/S_SCANS >= 1 if the patched site really
# executes.  Pure RAM work in the key context (a guard store, like the close).
VERIFY_RELOAD = os.environ.get("G95_MENU_VERIFY_RELOAD", "1") == "1"

FUNNEL_SITE = A.postboot_common_to_runtime(0x048DE420)   # 0x848DE420
FUNNEL_ORIG = 0x3A14B570
FUNNEL_CONT = A.postboot_common_to_runtime(0x048DE424)
SCREEN_CTX = 0x07F9F810

# State layout (all u32)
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
S_DIRTY = 0x44
S_DRAWS = 0x48
S_S = 0x4C
S_FRONT = 0x50
S_SURF = 0x54
S_FSITE = 0x58
S_FINST = 0x5C
S_LOOKPTR = 0x60
S_LUTINST = 0x64
S_LUTSAVED = 0x68
S_LOOKFLAGS = 0x6C
S_CSITE = 0x70
S_CINST = 0x74
S_SETTLE = 0x78
S_DRAWN = 0x7C
S_SERIAL = 0x80      # monotonic LUT signature serial (GX9 spec sec+0xB70)
S_WIN = 0x84         # first visible row (0..LOOK_COUNT-3)
S_ARMED = 0x88       # 1 = load-release window (NOVA wait_release): every menu
                     # action is skipped until KEY_MASK0/KEY_MASK3 are up
# 2026-12-13 diagnostics.  Everything from S_SWAPS on is one block with its own
# magic (S_DMAGIC): a reload keeps it, so a close snapshot survives the
# installer that writes it.  A block without that magic (fresh boot: the state
# area holds program-image bytes, not a snapshot) is zeroed.
S_SWAPS = 0x8C       # swap-hook entry count (independent of S_SETTLE)
S_PRESETTLE = 0x90   # S_SETTLE captured just before an install resets it
S_CW0 = 0x94         # close snapshot: word0 (ks+0x00)
S_CW3 = 0x98         # close snapshot: word3 (ks+0x0C)
S_CSETTLE = 0x9C     # close snapshot: S_SETTLE
S_CFLAGS = 0xA0      # close snapshot: S_FLAGS before the menu bit is cleared
S_CARMED = 0xA4      # close snapshot: S_ARMED
S_CDRAWN = 0xA8      # close snapshot: S_DRAWN
S_CDIRTY = 0xAC      # close snapshot: S_DIRTY
S_CREASON = 0xB0     # 1 = playback exit, 2 = SET, 3 = swap hold cap
S_LOGKIND = 0xB4     # 1 = install log, 2 = log carrying a close snapshot
S_CLOSELOG = 0xB8    # 1 = the state holds a close snapshot to be logged
S_RELARM = 0xBC      # S_SWAPS at the moment the load window disarms
# 2026-12-13b: the installer reports a hook as installed only when the site
# word reads back as ours.  S_*SITE above is the *pre*-write read (that is what
# the 2026-12-13 log showed next to install=1 and made it look contradictory),
# S_*SW is the read right after the sync (D-side view) and S_*MEM the read after
# a full D-cache clean+invalidate done by the firmware's own raw helper, i.e.
# the value that can only come from memory.  S_INSTALL/S_FINST/S_CINST are
# derived from S_*MEM.
S_KSW = 0xC0         # key site word, read after the cache sync
S_KMEM = 0xC4        # key site word, read from memory (after the D-cache flush)
S_FSW = 0xC8         # funnel site word, after the sync
S_FMEM = 0xCC        # funnel site word, from memory
S_CSW = 0xD0         # consumer site word, after the sync
S_CMEM = 0xD4        # consumer site word, from memory
S_RELOG = 0xD8       # 1 = the one-shot post-install verification reload ran
S_DMAGIC = 0xDC      # 'MND1' = the diagnostic block above is ours

FS_PARSE = A.program_link_to_runtime(0x0437F534)
FS_OPEN = A.program_link_to_runtime(0x042E8268)
FS_WRITE = A.program_link_to_runtime(0x042E8552)
FS_CLOSE = A.program_link_to_runtime(0x042E839E)
FS_FLUSH = A.program_link_to_runtime(0x043C285E)
DCACHE_CLEAN = A.program_link_to_runtime(0x044CAFFC)
# Raw firmware cache helpers used by the loader itself (AGENTS 3.1): the full
# data-cache clean+invalidate (link 0x044CAF3C, ARM: push {r4-r8,sb,lr} ... mcr
# c7,c14,2 per set/way) and the instruction-cache invalidate (link 0x044CB110,
# ARM: str lr,[sp,#-4]! ... mcr c7,c5,0 / c7,c5,6 + dsb/isb).  The plugin calls
# them instead of only its own stub so that "the word reached memory" and "the
# I-side was flushed" rest on the same code the loader uses to make freshly
# written plugin code execute.
DCACHE_FLUSH = A.program_link_to_runtime(0x044CAF3C)
ICACHE_INV = A.program_link_to_runtime(0x044CB110)


def build_stub() -> bytes:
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
        # Load-release window (NOVA wait_release, fw.c:219): while the keys
        # that triggered the load are still down, only refresh the previous
        # state.  No Playback toggle, no AF/AE open, no close.  Disarm on the
        # first scan where every masked key is physically up; that scan is
        # still skipped so the release can never form an edge either.
        "ldr r1, [r3, #%d]" % S_ARMED,
        "cbz r1, arm_done",
        *S.mm("r5", KEY_MASK0),
        "tst r0, r5",
        "bne stub_done",
        *S.mm("r5", KEY_MASK3),
        "tst r2, r5",
        "bne stub_done",
        # Armed-release snapshot: how many funnel entries happened while the
        # load key was still down.
        "ldr r1, [r3, #%d]" % S_SWAPS,
        "str r1, [r3, #%d]" % S_RELARM,
        "movs r1, #0",
        "str r1, [r3, #%d]" % S_ARMED,
        # One-shot post-install verification reload: this scan proves the
        # patched site executed (S_HITS was bumped at stub entry), so asking
        # the payload for one reload makes the installer write that count to
        # the card.  S_RELOG lives in the preserved tail, so only the first
        # release of a session does it.  RAM only: the close path already
        # clears the same guard from this context.
        "ldr r1, [r3, #%d]" % S_RELOG,
        "cbnz r1, relog_done",
        "movs r1, #1",
        "str r1, [r3, #%d]" % S_RELOG,
        *S.mm("r1", GUARD_VA), "movs r0, #0", "str r0, [r1]",
        "relog_done:",
        "b stub_done",
        "arm_done:",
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
        # Leaving playback: close the menu if it was open.  The close reporter
        # snapshots word0/word3/settle/flags/drawn, clears the load guard and
        # writes the log itself (reason 1).  S_PREV_AF/S_W3 already hold this
        # scan's words (stored at the top of the stub), so no register contract.
        "tst r1, #1",
        "beq play_done",
        "movs r0, #1",
        f"bl #{CLOSE_VA:#x}",
        "b play_done",
        "play_done:",
        # AF/AE rising edge opens the menu; it no longer cycles items.
        "tst r0, #0x400",
        "beq dpad",
        "tst r6, #0x400",
        "bne dpad",
        "ldr r1, [r3, #%d]" % S_FLAGS,
        "tst r1, #2",
        "beq dpad",
        "tst r1, #1",
        "bne dpad",
        "orr r1, r1, #1",
        "str r1, [r3, #%d]" % S_FLAGS,
        "ldr r1, [r3, #%d]" % S_OPEN,
        "adds r1, #1",
        "str r1, [r3, #%d]" % S_OPEN,
        "movs r1, #1",
        "str r1, [r3, #%d]" % S_DIRTY,
        "movs r1, #0",
        "str r1, [r3, #%d]" % S_HOLD,
        "str r1, [r3, #%d]" % S_DRAWN,
        "b dpad",
        "dpad:",
        "ldr r1, [r3, #%d]" % S_FLAGS,
        "tst r1, #1",
        "beq stub_done",
        # Up: sel = (sel + 24) mod 25; scroll the window to keep sel visible.
        "tst r0, #0x4",
        "beq dpad_down",
        "tst r6, #0x4",
        "bne dpad_down",
        "ldr r1, [r3, #%d]" % S_SEL,
        "subs r1, #1",
        "bge up_nowrap",
        "movs r1, #%d" % (LOOK_COUNT - 1),
        "movs r2, #%d" % (LOOK_COUNT - 3),
        "str r2, [r3, #%d]" % S_WIN,
        "b up_store",
        "up_nowrap:",
        "ldr r2, [r3, #%d]" % S_WIN,
        "cmp r1, r2",
        "bge up_store",
        "str r1, [r3, #%d]" % S_WIN,
        "up_store:",
        "str r1, [r3, #%d]" % S_SEL,
        "b sel_changed",
        # Down: sel = (sel + 1) mod 25; scroll when sel leaves the window.
        "dpad_down:",
        "tst r0, #0x8",
        "beq dpad_set",
        "tst r6, #0x8",
        "bne dpad_set",
        "ldr r1, [r3, #%d]" % S_SEL,
        "adds r1, #1",
        "cmp r1, #%d" % LOOK_COUNT,
        "blo down_nowrap",
        "movs r1, #0",
        "movs r2, #0",
        "str r2, [r3, #%d]" % S_WIN,
        "b down_store",
        "down_nowrap:",
        "ldr r2, [r3, #%d]" % S_WIN,
        "adds r2, #3",
        "cmp r1, r2",
        "blt down_store",
        "subs r2, #2",
        "str r2, [r3, #%d]" % S_WIN,
        "down_store:",
        "str r1, [r3, #%d]" % S_SEL,
        "b sel_changed",
        # SET: confirm/close the menu (close reporter reason 2)
        "dpad_set:",
        "tst r0, #0x20",
        "beq stub_done",
        "tst r6, #0x20",
        "bne stub_done",
        "movs r0, #2",
        f"bl #{CLOSE_VA:#x}",
        "b stub_done",
        "sel_changed:",
        "movs r0, #1",
        "str r0, [r3, #%d]" % S_DIRTY,
        # New look -> new signature, or the stills unit keeps the old table.
        "ldr r2, [r3, #%d]" % S_SERIAL,
        "adds r2, #1",
        "str r2, [r3, #%d]" % S_SERIAL,
        # Look table: pointer/flags come from the selected entry, no branches.
        "ldr r0, [r3, #%d]" % S_SEL,
        "lsls r0, r0, #4",
        *S.mm("r1", LOOKTAB_VA),
        "add r0, r0, r1",
        "ldr r1, [r0, #4]",
        "ldr r2, [r0, #8]",
        "str r1, [r3, #%d]" % S_LOOKPTR,
        "str r2, [r3, #%d]" % S_LOOKFLAGS,
        "ldr r0, [r3, #%d]" % S_DPOS,
        "adds r0, #1",
        "str r0, [r3, #%d]" % S_DPOS,
        "stub_done:",
        "ks_done:",
        "pop {r0-r7, lr}",
        "bx lr",
    ]
    return S.fix_external_bls(S.assemble(src, STUB_VA, "menu playback stub"),
                              STUB_VA, [KEYSCAN_TARGET, CLOSE_VA, CLOSE_VA])


def build_close() -> bytes:
    """Close reporter: RAM-only snapshot + bookkeeping (no FS, no cache work).

    Called from the key stub with r0 = reason (1 playback exit, 2 SET).  This
    runs inside the key-scan context, where synchronous FS work deadlocks
    (incident_2026-12-10_engine_from_keyloop_hang.json): it must stay a leaf.
    The whole block therefore only touches STATE_VA and the load guard; the
    installer -- which already runs FS in the postboot1 UI context -- writes
    the state (close snapshot included) to A:\\G95DRAW.BIN afterwards.

    The stub stores this scan's ks word0/word3 into S_PREV_AF/S_W3 before any
    branch, so the snapshot reads them instead of carrying a register contract.
    """
    src = [
        "push {r4, lr}",
        "mov r4, r0",                      # reason
        *S.mm("r3", STATE_VA),
        # Snapshot before the menu bit is cleared (S_CFLAGS must show bit0).
        "ldr r0, [r3, #%d]" % S_PREV_AF, "str r0, [r3, #%d]" % S_CW0,
        "ldr r0, [r3, #%d]" % S_W3, "str r0, [r3, #%d]" % S_CW3,
        "ldr r0, [r3, #%d]" % S_SETTLE, "str r0, [r3, #%d]" % S_CSETTLE,
        "ldr r0, [r3, #%d]" % S_FLAGS, "str r0, [r3, #%d]" % S_CFLAGS,
        "ldr r0, [r3, #%d]" % S_ARMED, "str r0, [r3, #%d]" % S_CARMED,
        "ldr r0, [r3, #%d]" % S_DRAWN, "str r0, [r3, #%d]" % S_CDRAWN,
        "ldr r0, [r3, #%d]" % S_DIRTY, "str r0, [r3, #%d]" % S_CDIRTY,
        "str r4, [r3, #%d]" % S_CREASON,
        # Close: clear the menu bit and count it; SET also drops the redraw
        # flag (playback exit keeps it, same as before this change).
        "ldr r0, [r3, #%d]" % S_FLAGS, "bic r0, r0, #1",
        "str r0, [r3, #%d]" % S_FLAGS,
        "ldr r0, [r3, #%d]" % S_CLOSE, "adds r0, #1",
        "str r0, [r3, #%d]" % S_CLOSE,
        "cmp r4, #2", "bne close_guard",
        "movs r0, #0", "str r0, [r3, #%d]" % S_DIRTY,
        "close_guard:",
        # The log this close produces is written by the installer: it names the
        # payload (kind 2) and knows a snapshot is waiting (S_CLOSELOG).
        "movs r0, #2", "str r0, [r3, #%d]" % S_LOGKIND,
        "movs r0, #1", "str r0, [r3, #%d]" % S_CLOSELOG,
        # One RAM store: the next postboot1 UI iteration reloads the plugin and
        # the installer logs the state.  Nothing else happens here.
        *S.mm("r5", GUARD_VA), "movs r0, #0", "str r0, [r5]",
        "pop {r4, pc}",
    ]
    return S.fix_external_bls(S.assemble(src, CLOSE_VA, "close report"),
                              CLOSE_VA, [])


def build_text() -> bytes:
    """1-bit 5x7 glyph -> 32-bit pixels, integer SCALE, transparent zeros."""
    src = [
        "push {r4-r11, lr}",
        # r0=base r1=stride r2=x r3=y r4=string r5=font map
        "mov r9, r0",
        "mov r10, r1",
        "mov r7, r5",                      # font map base (r5 is reused)
        "mul r3, r10, r3",
        "add r9, r9, r3",
        "lsls r2, r2, #2",
        "add r9, r9, r2",
        "movs r11, #0",
        "subs r11, #1",                    # 0xFFFFFFFF
        "text_char:",
        "ldrb r0, [r4], #1",
        "cmp r0, #0",
        "beq text_done",
        # Fold lowercase onto the uppercase glyphs; other bytes -> space.
        "cmp r0, #0x61",
        "blo text_hi",
        "cmp r0, #0x7a",
        "bhi text_hi",
        "subs r0, #0x20",
        "text_hi:",
        "cmp r0, #0x20",
        "bhs text_lo",
        "movs r0, #0x20",
        "text_lo:",
        "cmp r0, #0x%02x" % FONT_MAP_LAST,
        "bls text_idx",
        "movs r0, #0x20",
        "text_idx:",
        "subs r0, #0x%02x" % FONT_MAP_FIRST,
        "ldrb r6, [r7, r0]",               # glyph slot
        "movs r1, #7",
        "mul r6, r6, r1",                  # slot * 7
        *S.mm("r1", GLYPH_VA),
        "add r6, r6, r1",                  # glyph bytes
        "mov r2, r9",                      # current device row
        "movs r5, #7",                     # glyph rows
        "text_row:",
        "ldrb r12, [r6], #1",              # 5 bits in 7..3
        "movs r1, #%d" % SCALE,            # vertical scale
        "text_dy:",
        "mov r8, r12",
        "lsls r8, r8, #24",                # 5 glyph bits -> bits 31..27
        "mov r0, r2",
        "movs r3, #%d" % GLYPH_W,          # horizontal glyph pixels
        "text_dx:",
        "lsls r8, r8, #1",
        "bcc text_skip",
        "str r11, [r0]",
        "str r11, [r0, #4]",
        "str r11, [r0, #8]",
        "str r11, [r0, #12]",
        "text_skip:",
        "adds r0, #%d" % (SCALE * 4),
        "subs r3, #1",
        "bne text_dx",
        "add r2, r2, r10",
        "subs r1, #1",
        "bne text_dy",
        "subs r5, #1",
        "bne text_row",
        "adds r9, #%d" % (CELL_W * 4),
        "b text_char",
        "text_done:",
        "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(S.assemble(src, TEXT_VA, "menu text renderer"),
                              TEXT_VA, [])


def build_draw() -> bytes:
    src = ["push {r4-r11, lr}", "mov r9, r0", "mov r10, r1", "mov r11, r2",
           "mov r8, r3"]
    counter = [0]

    def rect(y, x, w, h, colour):
        counter[0] += 1
        n = counter[0]
        return [
            *S.mm("r0", y * 4096 + x * 4), "add r0, r9, r0",
            "mov r5, r0", *S.mm("r6", w), *S.mm("r7", h), *S.mm("r4", colour),
            f"brow{n}:", "mov r0, r5", "mov r1, r6",
            f"bcol{n}:", "str r4, [r0], #4",
            "subs r1, #1", f"bne bcol{n}",
            "add r5, r5, r10", "subs r7, #1", f"bne brow{n}",
        ]

    src += rect(192, 256, 512, 288, 0x101020FF)
    src += rect(192, 256, 512, 4, 0xFFFFFFFF)
    src += rect(476, 256, 512, 4, 0xFFFFFFFF)
    src += rect(192, 256, 4, 288, 0xFFFFFFFF)
    src += rect(192, 764, 4, 288, 0xFFFFFFFF)
    src += [
        "movs r7, #0",                      # visible row 0..2
        "row_loop:",
        "mov r2, r8",
        "add r2, r7",                       # item = win + row (win <= 22)
        *S.mm("r1", 0x303030FF),
        "cmp r2, r11",
        "bne row_bg_ok",
        *S.mm("r1", 0x204080FF),
        "row_bg_ok:",
        # background bar: y = 224 + row*80, x = 288, 448x48
        "movs r0, #80",
        "mul r3, r7, r0",
        "adds r3, #224",
        "movs r0, #16",
        "lsls r0, r0, #8",                  # 4096 (stride constant, panel)
        "mul r3, r3, r0",
        *S.mm("r0", 288 * 4),
        "add r3, r3, r0",
        "add r5, r9, r3",
        "mov r0, r5",
        *S.mm("r6", 448),
        "movs r3, #48",
        "rrow:",
        "mov r4, r6",
        "rcol:",
        "str r1, [r0], #4",
        "subs r4, #1",
        "bne rcol",
        "add r5, r5, r10",
        "mov r0, r5",
        "subs r3, #1",
        "bne rrow",
        # label: entry = look table + item*16
        "lsls r6, r2, #4",
        *S.mm("r4", LOOKTAB_VA),
        "add r6, r6, r4",
        "ldr r4, [r6]",
        "mov r0, r9",
        "mov r1, r10",
        *S.mm("r2", 320),
        "movs r3, #80",
        "mul r3, r7, r3",
        "adds r3, #234",
        *S.mm("r5", FONT_MAP_VA),
        *S.mm("r12", TEXT_VA + 1),
        "blx r12",
        "adds r7, #1",
        "cmp r7, #3",
        "blt row_loop",
        "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(S.assemble(src, DRAW_VA, "menu draw"),
                              DRAW_VA, [])


def build_swap() -> bytes:
    src = [
        "push {r4-r11, lr}",
        "mov r4, r0",                      # surface
        "mov r5, r1",                      # idxp
        *S.mm("r6", STATE_VA),
        # Entry counter, independent of the settle progress and never reset by
        # an install: a log with S_SWAPS == 0 proves the funnel never ran;
        # S_SWAPS > 0 with S_SETTLE < 60 proves the settle window was the gate.
        "ldr r0, [r6, #%d]" % S_SWAPS,
        "adds r0, #1",
        "str r0, [r6, #%d]" % S_SWAPS,
        # Settle window: the first 60 playback swaps pass through untouched.
        "ldr r0, [r6, #%d]" % S_SETTLE,
        "cmp r0, #60",
        "bhs settle_done",
        "adds r0, #1",
        "str r0, [r6, #%d]" % S_SETTLE,
        "movs r0, #0",
        "b swap_done",
        "settle_done:",
        "ldr r0, [r6, #%d]" % S_FLAGS,
        "tst r0, #1",
        "beq swap_no",
        *S.mm("r7", SCREEN_CTX),
        "ldr r7, [r7, #0x2c]",             # surface record S
        *S.mm("r8", 0x04000000), "cmp r7, r8", "blo swap_no",
        *S.mm("r8", 0x08000000), "cmp r7, r8", "bhs swap_no",
        "tst r7, #3", "bne swap_no",
        "ldrh r8, [r7, #0x0e]",            # front index
        "ldrh r9, [r7, #0x0c]",            # stride
        "ldr r0, [r6, #%d]" % S_DIRTY,
        "cbz r0, no_draw",
        # Draw both buffers: the front convention is then irrelevant.
        "ldr r10, [r7, #0x10]",
        "mov r0, r10", "mov r1, r9",
        "ldr r2, [r6, #%d]" % S_SEL,
        "ldr r3, [r6, #%d]" % S_WIN,
        f"bl #{DRAW_VA:#x}",
        "ldr r10, [r7, #0x14]",
        "mov r0, r10", "mov r1, r9",
        "ldr r2, [r6, #%d]" % S_SEL,
        "ldr r3, [r6, #%d]" % S_WIN,
        f"bl #{DRAW_VA:#x}",
        "movs r0, #1",
        "str r0, [r6, #%d]" % S_DRAWN,
        "movs r0, #0",
        "str r0, [r6, #%d]" % S_DIRTY,
        "no_draw:",
        "ldr r0, [r6, #%d]" % S_DRAWN,
        "cbz r0, swap_no",
        "strh r8, [r5]",                   # keep the current front index
        # GX9 hook_swap: drain the GPU queue instead of swapping.
        f"bl #{EGL_WAIT_CLIENT:#x}",
        "ldr r0, [r6, #%d]" % S_HOLD, "adds r0, #1",
        "str r0, [r6, #%d]" % S_HOLD,
        "cmp r0, #%d" % HOLD_FRAMES, "bls hold_ok",
        "ldr r1, [r6, #%d]" % S_FLAGS, "bic r1, r1, #1",
        "str r1, [r6, #%d]" % S_FLAGS,
        # Safety release is a third close reason; no FS write from the swap
        # (display/EGL) path -- the next install/close log carries it.
        "movs r0, #3",
        "str r0, [r6, #%d]" % S_CREASON,
        "movs r0, #0", "b swap_done",
        "hold_ok:",
        "ldr r0, [r6, #%d]" % S_DRAWS, "adds r0, #1",
        "str r0, [r6, #%d]" % S_DRAWS,
        "movs r0, #1", "b swap_done",
        "swap_no:", "movs r0, #0",
        "swap_done:", "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(S.assemble(src, SWAP_VA, "menu swap"),
                              SWAP_VA, [DRAW_VA, DRAW_VA, EGL_WAIT_CLIENT])


def build_tramp() -> bytes:
    src = [
        "push {r0-r3, r12, lr}",
        f"bl #{SWAP_VA:#x}",
        "cmp r0, #1", "beq suppress",
        "pop {r0-r3, r12, lr}",
        "push {r4, r5, r6, lr}",
        "subs r2, #0x14",
        f"b.w #{FUNNEL_CONT:#x}",
        "suppress:",
        "pop {r0-r3, r12, lr}",
        "movs r0, #1",
        "bx lr",
    ]
    return S.fix_external_bls(S.assemble(src, TRAMP_VA, "menu tramp"),
                              TRAMP_VA, [SWAP_VA])


def build_consumer() -> bytes:
    src = [
        "push {r0-r3, lr}",
        *S.mm("r3", STATE_VA),
        "ldr r3, [r3, #%d]" % S_FLAGS,
        "tst r3, #1",
        "beq cons_orig",
        *S.mm("r3", STATE_VA), "ldr r3, [r3, #%d]" % S_DRAWN,
        "cbz r3, cons_orig",
        "mov r1, r0",
        *S.mm("r0", SCRATCH),
        "movs r2, #21",
        "cons_copy:",
        "ldr r3, [r1], #4",
        "str r3, [r0], #4",
        "subs r2, #1",
        "bne cons_copy",
        *S.mm("r0", SCRATCH),
        "ldr r1, [r0]",
        *S.mm("r2", 0x2F),
        "bic r1, r1, r2",
        "str r1, [r0]",
        "ldr r1, [r0, #4]",
        "bic r1, r1, r2",
        "str r1, [r0, #4]",
        "cons_orig:",
        "mov r12, r0",
        "pop {r0-r3, lr}",
        "mov r0, r12",
        "push.w {r4, r5, r6, r7, r8, lr}",
        f"b.w #{CONSUMER_CONT:#x}",
    ]
    return S.assemble(src, CONSUMER_VA, "consumer sanitizer")


def build_lut_stub() -> bytes:

    src = [
        "push {r0-r7, lr}",
        "mov r4, r0",
        *S.mm("r5", STATE_VA),
        "ldr r6, [r5, #%d]" % S_LUTSAVED,
        "cbnz r6, lut_have_stock",
        # First call: capture the camera's stock LUT section.
        *S.mm("r1", STOCK_BUF),
        "mov r0, r4",
        "movw r2, #%d" % STOCK_WORDS,
        "lut_save:",
        "ldr r3, [r0], #4",
        "str r3, [r1], #4",
        "subs r2, #1",
        "bne lut_save",
        "movs r6, #1",
        "str r6, [r5, #%d]" % S_LUTSAVED,
        "lut_have_stock:",
        "ldr r1, [r5, #%d]" % S_LOOKPTR,
        "cbz r1, lut_restore",
        "ldr r2, [r5, #%d]" % S_LOOKFLAGS,
        "strb r2, [r4, #4]",
        "movs r2, #0",
        "strh r2, [r4, #6]",
        "movs r2, #7",
        "str r2, [r4, #8]",
        "adds r0, r4, #0xc",
        "movw r2, #729",
        "lut_copy:",
        "ldr r3, [r1], #4",
        "str r3, [r0], #4",
        "subs r2, #1",
        "bne lut_copy",
        # GX9 spec: the committer only uploads a unit when its 8-byte
        # signature changes.  serial[23:0] | 'L' in word0; serial[31:24] |
        # 0x5800 in word1 low byte; 0x4c33 magic in word1 high half.
        "ldr r6, [r5, #%d]" % S_SERIAL,
        "mov r3, r6",
        *S.mm("r2", 0x00FFFFFF),
        "and r3, r3, r2",
        *S.mm("r2", 0x4C000000),
        "orr r3, r3, r2",
        "str r3, [r0]",
        "lsrs r3, r6, #24",
        *S.mm("r2", 0x4C335800),
        "orr r3, r3, r2",
        "str r3, [r0, #4]",
        "b lut_done",
        "lut_restore:",
        *S.mm("r1", STOCK_BUF),
        "mov r0, r4",
        "movw r2, #%d" % STOCK_WORDS,
        "lut_restore_loop:",
        "ldr r3, [r1], #4",
        "str r3, [r0], #4",
        "subs r2, #1",
        "bne lut_restore_loop",
        "lut_done:",
        "pop {r0-r7, pc}",
    ]
    return S.assemble(src, LUT_STUB_VA, "lut stub")


def build_live_tramp() -> bytes:
    src = [
        "push {r0-r3, lr}",
        *S.mm("r12", LUT_STUB_VA + 1),
        "blx r12",
        "pop {r0-r3, lr}",
        f"b.w #{LUT_ORIG_RT:#x}",
    ]
    return S.assemble(src, LIVE_TRAMP_VA, "live tramp")


def build_still_tramp() -> bytes:
    src = [
        "push {r0-r3, lr}",
        *S.mm("r12", LUT_STUB_VA + 1),
        "blx r12",
        "pop {r0-r3, lr}",
        f"b.w #{LUT_ORIG_RT:#x}",
    ]
    return S.assemble(src, STILL_TRAMP_VA, "still tramp")


def build_log() -> bytes:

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
    src = ["push {r4-r7, lr}"]
    for addr, size in ((PLUGIN_LOAD, PLUGIN_SIZE),
                       (KEYSCAN_SITE & ~0x3F, 0x80),
                       (FUNNEL_SITE & ~0x3F, 0x80),
                       (CONSUMER_HOOK & ~0x3F, 0x80),
                       (LIVE_HOOK & ~0x3F, 0x80),
                       (STILL_HOOK & ~0x3F, 0x80),
                       (LIVE_TRAMP_VA, 0x80),
                       (EVENT_HOOK & ~0x3F, 0x80),
                       (LIVE_HOOK & ~0x3F, 0x80),
                       (STILL_HOOK & ~0x3F, 0x80),
                       (UI_HOOK & ~0x3F, 0x80),
                       (STATE_VA, STATE_BYTES)):
        src += [*S.mm("r0", addr), *S.mm("r1", size),
                *S.mm("r12", DCACHE_CLEAN), "blx r12"]
    src += [*S.mm("r12", HELPER_VA), "blx r12",
            # The NOVA-derived helper above is ARM code of our own; the
            # firmware's own raw icache invalidate (c7,c5,0 + c7,c5,6 with
            # dsb/isb) is the one the loader uses before it jumps into freshly
            # written plugin code.  Run both: the I-side flush is the single
            # step of the patch path that software cannot observe, so it gets
            # the proven implementation as well.
            *S.mm("r12", ICACHE_INV), "blx r12",
            "pop {r4-r7, pc}"]
    return S.assemble(src, SYNC_VA, "keyscan sync")


def build_helper() -> bytes:
    src = """
        mov r0, #0
        mcr p15, 0, r0, c7, c1, 0
        mcr p15, 0, r0, c7, c1, 6
        mcr p15, 0, r0, c7, c10, 4
        mcr p15, 0, r0, c7, c5, 4
        bx lr
    """
    return S.assemble_arm(src, HELPER_VA, "keyscan helper")


def build_installer(new_bl: int, new_fb: int, live_bl: int, still_bw: int, new_cons: int) -> bytes:
    src = [
        "push {r4-r11, lr}",
        "sub sp, #0x20",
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
        # State init: magic + zero the body on the first load.  The loop stops
        # at S_SWAPS: the diagnostic tail (S_SWAPS .. S_DMAGIC-1) is never
        # cleared here, so a close snapshot survives a reload.
        *S.mm("r4", STATE_VA), "ldr r0, [r4]",
        *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "beq state_ok",
        "str r1, [r4]",
        "mov r5, r4", "adds r5, #4", "movs r0, #0",
        "movs r1, #%d" % (S_SWAPS // 4 - 1),
        "clear_state:",
        "str r0, [r5], #4", "subs r1, #1", "bne clear_state",
        # First load only: enter playback mode.  The menu bit (bit0) is left
        # to the AF/AE rising edge -- the only path verified on hardware.  The
        # old auto-open (S_FLAGS=3) is behind G95_MENU_AUTO_OPEN=1.
        "movs r0, #%d" % (3 if AUTO_OPEN else 2),
        "str r0, [r4, #%d]" % S_FLAGS,
        "state_ok:",
        # Diagnostic tail init, guarded by its own magic.  A reload keeps it;
        # a block that is not ours (fresh boot: this RAM holds program-image
        # bytes, not a snapshot) is zeroed so leftovers cannot pose as one.
        "ldr r0, [r4, #%d]" % S_DMAGIC,
        *S.mm("r1", TAIL_MAGIC), "cmp r0, r1", "beq diag_ok",
        "str r1, [r4, #%d]" % S_DMAGIC,
        *S.mm("r5", STATE_VA + S_SWAPS), "movs r0, #0",
        "movs r1, #%d" % ((S_DMAGIC - S_SWAPS) // 4),
        "clear_diag:",
        "str r0, [r5], #4", "subs r1, #1", "bne clear_diag",
        "diag_ok:",
        # G95_MENU_VERIFY_RELOAD=0: park the one-shot flag so the stub never
        # asks for the post-install verification reload.  The stub code itself
        # is identical in both builds (one code shape, one set of checks).
        *(("movs r0, #1", "str r0, [r4, #%d]" % S_RELOG) if not VERIFY_RELOAD else ()),
        # Load-release window, every load (not only the first): the key press
        # that triggered this load is still physically down, so seed the
        # previous state from the live ks and stay armed until it is up.
        # Prior art: NOVA key_after does wait_release + prev_raw=raw before
        # it looks at any edge (fw.c:213-224).
        *S.mm("r6", KEY_STATE),
        "ldr r0, [r6]",                # word0: AF/AE, up, down, SET
        "ldr r1, [r6, #0xc]",          # word3: Playback
        "str r0, [r4, #%d]" % S_PREV_AF,
        "str r1, [r4, #%d]" % S_PREV_PLAY,
        "movs r0, #1",
        "str r0, [r4, #%d]" % S_ARMED,
        # Every load and every look change advances the LUT signature serial;
        # a constant signature freezes the stills unit on the first look.
        "ldr r0, [r4, #%d]" % S_SERIAL,
        "adds r0, #1",
        "str r0, [r4, #%d]" % S_SERIAL,
        # Record how far the settle window got before this load resets it;
        # the install log would otherwise lose the pre-reload progress.
        "ldr r0, [r4, #%d]" % S_SETTLE,
        "str r0, [r4, #%d]" % S_PRESETTLE,
        "movs r0, #0",                 # every load: first 60 swaps pass through
        "str r0, [r4, #%d]" % S_SETTLE,
        "str r0, [r4, #%d]" % S_DRAWN,
        "ldr r0, [r4, #%d]" % S_FLAGS,
        "tst r0, #1",
        "beq state_ready",
        "movs r0, #1",
        "str r0, [r4, #%d]" % S_DIRTY,
        "state_ready:",
        # Install the read-only key-scan hook; log the site word and status.
        *S.mm("r4", KEYSCAN_SITE), "ldr r8, [r4]",
        *S.mm("r5", STATE_VA), "str r8, [r5, #%d]" % S_SITE,
        "movs r7, #0",
        *S.mm("r1", KEYSCAN_ORIG), "cmp r8, r1", "beq ks_patch",
        *S.mm("r1", 0xDAE3F057), "cmp r8, r1", "beq ks_patch",
        *S.mm("r1", 0xDB03F057), "cmp r8, r1", "beq ks_patch",
        # Our own hook (second load without a power cycle): still "installed".
        *S.mm("r1", new_bl), "cmp r8, r1", "beq ks_patch",
        "b ks_done",
        "ks_patch:",
        *S.mm("r1", new_bl), "str r1, [r4]", "orr r7, r7, #1",
        "ks_done:",
        *S.mm("r5", STATE_VA), "str r7, [r5, #%d]" % S_INSTALL,
        # Funnel hook: original or already our b.w.
        *S.mm("r4", FUNNEL_SITE), "ldr r8, [r4]",
        *S.mm("r5", STATE_VA), "str r8, [r5, #%d]" % S_FSITE,
        "movs r9, #0",
        *S.mm("r1", FUNNEL_ORIG), "cmp r8, r1", "beq funnel_patch",
        *S.mm("r1", new_fb), "cmp r8, r1", "bne funnel_done",
        "funnel_patch:",
        *S.mm("r1", new_fb), "str r1, [r4]", "movs r9, #1",
        "funnel_done:",
        *S.mm("r5", STATE_VA), "str r9, [r5, #%d]" % S_FINST,
        # Key consumer sanitizer: strip d-pad/SET from the stock event while
        # the menu is open. Never touches ks.
        *S.mm("r4", CONSUMER_HOOK), "ldr r8, [r4]",
        *S.mm("r5", STATE_VA), "str r8, [r5, #%d]" % S_CSITE,
        "movs r9, #0",
        *S.mm("r1", CONSUMER_ORIG), "cmp r8, r1", "beq cons_patch",
        *S.mm("r1", new_cons), "cmp r8, r1", "bne cons_done",
        "cons_patch:",
        *S.mm("r1", new_cons), "str r1, [r4]", "movs r9, #1",
        "cons_done:",
        *S.mm("r5", STATE_VA), "str r9, [r5, #%d]" % S_CINST,
        # Always install the live/still LUT hooks; the stub restores stock
        # when the table pointer is 0 (LUT OFF). No reload needed to apply.
        *S.mm("r4", STATE_VA),
        "ldr r9, [r4, #%d]" % S_SEL,
        "lsls r9, r9, #4",
        *S.mm("r1", LOOKTAB_VA),
        "add r9, r9, r1",
        "ldr r1, [r9, #4]",
        "ldr r2, [r9, #8]",
        "str r1, [r4, #%d]" % S_LOOKPTR,
        "str r2, [r4, #%d]" % S_LOOKFLAGS,
        # copy live trampoline
        *S.mm("r5", LIVE_TRAMP_VA),
        *S.mm("r6", PLUGIN_LOAD + LIVE_TRAMP_OFF),
        "movs r0, #8",
        "cp_lt:", "ldr r1, [r6], #4", "str r1, [r5], #4",
        "subs r0, #1", "bne cp_lt",
        # copy still trampoline
        *S.mm("r5", STILL_TRAMP_VA),
        *S.mm("r6", PLUGIN_LOAD + STILL_TRAMP_OFF),
        "movs r0, #8",
        "cp_st:", "ldr r1, [r6], #4", "str r1, [r5], #4",
        "subs r0, #1", "bne cp_st",
        # live hook
        *S.mm("r5", LIVE_HOOK), "ldr r0, [r5]",
        *S.mm("r1", LIVE_ORIG), "cmp r0, r1", "beq live_patch",
        *S.mm("r1", live_bl), "cmp r0, r1", "beq live_done",
        "b live_done",
        "live_patch:", *S.mm("r1", live_bl), "str r1, [r5]",
        "live_done:",
        # still hook
        *S.mm("r5", STILL_HOOK), "ldr r0, [r5]",
        *S.mm("r1", STILL_ORIG), "cmp r0, r1", "beq still_patch",
        *S.mm("r1", still_bw), "cmp r0, r1", "beq still_done",
        "b still_done",
        "still_patch:", *S.mm("r1", still_bw), "str r1, [r5]",
        "still_done:",
        "movs r0, #1",
        "str r0, [r4, #%d]" % S_LUTINST,
        # Cache sync first, then verify: the log has to carry the *verified*
        # site words, not the pre-write read (2026-12-13: install=1 sat next to
        # the original word because S_SITE is copied before the store).
        f"bl #{SYNC_VA:#x}",
        *S.mm("r5", STATE_VA),
        *S.mm("r4", KEYSCAN_SITE), "ldr r0, [r4]",
        "str.w r0, [r5, #%d]" % S_KSW,
        *S.mm("r4", FUNNEL_SITE), "ldr r0, [r4]",
        "str.w r0, [r5, #%d]" % S_FSW,
        *S.mm("r4", CONSUMER_HOOK), "ldr r0, [r4]",
        "str.w r0, [r5, #%d]" % S_CSW,
        # Drop the D-cache with the firmware's own raw helper, so the reads
        # below cannot be served by a dirty line: they come from memory.
        *S.mm("r12", DCACHE_FLUSH), "blx r12",
        *S.mm("r4", KEYSCAN_SITE), "ldr r0, [r4]",
        "str.w r0, [r5, #%d]" % S_KMEM,
        *S.mm("r1", new_bl), "cmp r0, r1", "bne ks_ver_bad",
        "movs r0, #1", "b ks_ver_store",
        "ks_ver_bad:", "movs r0, #0",
        "ks_ver_store:", "str r0, [r5, #%d]" % S_INSTALL,
        *S.mm("r4", FUNNEL_SITE), "ldr r0, [r4]",
        "str.w r0, [r5, #%d]" % S_FMEM,
        *S.mm("r1", new_fb), "cmp r0, r1", "bne fn_ver_bad",
        "movs r0, #1", "b fn_ver_store",
        "fn_ver_bad:", "movs r0, #0",
        "fn_ver_store:", "str r0, [r5, #%d]" % S_FINST,
        *S.mm("r4", CONSUMER_HOOK), "ldr r0, [r4]",
        "str.w r0, [r5, #%d]" % S_CMEM,
        *S.mm("r1", new_cons), "cmp r0, r1", "bne cs_ver_bad",
        "movs r0, #1", "b cs_ver_store",
        "cs_ver_bad:", "movs r0, #0",
        "cs_ver_store:", "str r0, [r5, #%d]" % S_CINST,
        # The close reporter only writes RAM; this install log is what carries
        # the close snapshot to the card.  S_LOGKIND names the payload: 2 when
        # the state holds a close snapshot, 1 for a plain install.  The write
        # itself is where and when it always was (installer/UI context).
        *S.mm("r4", STATE_VA),
        "ldr r0, [r4, #%d]" % S_CLOSELOG,
        "movs r1, #1",
        "cmp r0, #0",
        "beq inst_kind",
        "movs r1, #2",
        "inst_kind:",
        "str r1, [r4, #%d]" % S_LOGKIND,
        # Copy the persistent state to the low buffer and log it.
        *S.mm("r5", LOWBUF), *S.mm("r6", STATE_VA), "mov r7, r5",
        "movw r0, #%d" % (STATE_BYTES // 4),
        "copy_state:",
        "ldr r1, [r6], #4", "str r1, [r7], #4",
        "subs r0, #1", "bne copy_state",
        "mov r0, r5", "movw r1, #%d" % STATE_BYTES,
        *S.mm("r2", PLUGIN_LOAD + PATH_OFF),
        f"bl #{LOG_VA:#x}",
        "add sp, #0x20",
        "pop {r4-r11, pc}",
    ]
    # The sync now runs *before* the log: the file has to carry the verified
    # site words, not the pre-write read.
    return S.fix_external_bls(
        S.assemble(src, INST_VA, "menu installer"), INST_VA,
        [SYNC_VA, LOG_VA])


def build_looktab() -> bytes:
    blob = bytearray(LOOK_COUNT * LOOK_ENT)
    for i in range(LOOK_COUNT):
        struct.pack_into("<IIII", blob, i * LOOK_ENT,
                         look_string_va(i),
                         look_table_va(i) if i else 0,
                         LOOK_FLAGS[i], 0)
    return bytes(blob)


def bitmap_label_bytes(text: str) -> int:
    """Old scheme size: 32-bit white-on-transparent scaled label."""
    width = len(text) * CELL_W - SCALE
    return width * 4 * GLYPH_H * SCALE


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    assert STATE_VA == 0x847C0D00
    assert STATE_VA + STATE_BYTES <= 0x847C0E00
    assert S_ARMED + 4 <= STATE_BYTES, hex(S_ARMED)
    assert S_RELARM + 4 <= STATE_BYTES, hex(S_RELARM)
    assert S_DMAGIC + 4 == STATE_BYTES, hex(S_DMAGIC)
    # The diagnostic tail is one contiguous block behind its own magic.
    assert S_SWAPS < S_PRESETTLE < S_CW0 < S_CW3 < S_CSETTLE < S_CFLAGS < \
        S_CARMED < S_CDRAWN < S_CDIRTY < S_CREASON < S_LOGKIND < S_CLOSELOG < \
        S_RELARM < S_KSW < S_KMEM < S_FSW < S_FMEM < S_CSW < S_CMEM < \
        S_RELOG < S_DMAGIC
    # The first-load clear loop must stop at the tail (S_SWAPS).
    assert (S_SWAPS // 4 - 1) * 4 + 4 == S_SWAPS
    assert (S_DMAGIC - S_SWAPS) % 4 == 0
    # The state block must stay clear of the consumer scratch, the look table
    # and the stock-LUT shadow copy.
    assert STATE_VA + STATE_BYTES <= SCRATCH, hex(SCRATCH)
    assert STATE_VA + STATE_BYTES <= LOOKTAB_VA, hex(LOOKTAB_VA)
    assert STATE_VA + STATE_BYTES <= STOCK_BUF, hex(STOCK_BUF)
    assert SCRATCH + 0x54 <= LOOKTAB_VA, hex(SCRATCH)
    assert LOOKTAB_OFF + LOOK_COUNT * LOOK_ENT <= STRING_OFF
    assert STRING_OFF + STRING_BYTES <= FONT_OFF
    assert FONT_OFF + FONT_MAP_BYTES == GLYPH_OFF
    assert GLYPH_OFF + GLYPH_BYTES <= TABLE_OFF
    assert TABLE_OFF + TABLE_COUNT * TABLE_BYTES <= PLUGIN_SIZE
    assert PLUGIN_SIZE <= STOCK_OFF, hex(PLUGIN_SIZE)
    assert PLUGIN_SIZE <= PLUGIN_WINDOW
    # Labels are rendered at x=320 into a 448 px row starting at x=288.
    widest = max(len(t) for t in LOOK_TEXTS) * CELL_W - SCALE
    assert 320 + widest <= 288 + 448, widest

    new_bl = struct.unpack(
        "<I", S.assemble([f"bl #{STUB_VA:#x}"], KEYSCAN_SITE, "ks hook"))[0]
    new_fb = struct.unpack(
        "<I", S.assemble([f"b.w #{TRAMP_VA:#x}"], FUNNEL_SITE, "funnel hook"))[0]
    live_bl = struct.unpack(
        "<I", S.assemble([f"bl #{LIVE_TRAMP_VA:#x}"], LIVE_HOOK, "live hook"))[0]
    still_bw = struct.unpack(
        "<I", S.assemble([f"b.w #{STILL_TRAMP_VA:#x}"], STILL_HOOK, "still hook"))[0]
    new_cons = struct.unpack(
        "<I", S.assemble([f"b.w #{CONSUMER_VA:#x}"], CONSUMER_HOOK, "consumer hook"))[0]
    stub = build_stub()
    logfn = build_log()
    sync = build_sync()
    helper = build_helper()
    tramp = build_tramp()
    swap = build_swap()
    text = build_text()
    consumer = build_consumer()
    lut_stub = build_lut_stub()
    live_tramp = build_live_tramp()
    still_tramp = build_still_tramp()
    draw = build_draw()
    close = build_close()
    inst = build_installer(new_bl, new_fb, live_bl, still_bw, new_cons)
    looktab = build_looktab()
    assert len(stub) <= STUB_MAX and len(logfn) <= LOG_MAX
    assert len(sync) <= SYNC_MAX and len(helper) <= 0x40
    assert len(tramp) <= 0x40 and len(swap) <= 0x100
    assert len(draw) <= DRAW_MAX
    assert len(close) <= CLOSE_MAX
    assert len(text) <= TEXT_MAX
    assert len(lut_stub) <= LUT_STUB_MAX
    assert len(consumer) <= CONSUMER_MAX
    assert len(live_tramp) <= 0x20 and len(still_tramp) <= 0x20
    assert len(inst) <= INST_MAX
    assert len(looktab) == LOOK_COUNT * LOOK_ENT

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
    blob[CLOSE_OFF:CLOSE_OFF + len(close)] = close
    blob[TEXT_OFF:TEXT_OFF + len(text)] = text
    blob[LUT_STUB_OFF:LUT_STUB_OFF + len(lut_stub)] = lut_stub
    blob[CONSUMER_OFF:CONSUMER_OFF + len(consumer)] = consumer
    blob[LIVE_TRAMP_OFF:LIVE_TRAMP_OFF + len(live_tramp)] = live_tramp
    blob[STILL_TRAMP_OFF:STILL_TRAMP_OFF + len(still_tramp)] = still_tramp
    blob[SCRATCH_OFF:SCRATCH_OFF + 0x54] = b"\0" * 0x54
    blob[LOOKTAB_OFF:LOOKTAB_OFF + len(looktab)] = looktab
    blob[STRING_OFF:STRING_OFF + STRING_BYTES] = STRING_BLOB
    blob[FONT_OFF:FONT_OFF + FONT_MAP_BYTES] = FONT_MAP
    blob[GLYPH_OFF:GLYPH_OFF + GLYPH_BYTES] = GLYPH_BLOB

    recs = L.load_pack(L.NOVALUTS)
    tables = []
    for name, idx in ML.LOOKS:
        if idx < 0 or idx >= len(recs):
            raise SystemExit(f"look {name}: index {idx} out of range")
        packed = L.pack_logical(recs[idx][2])
        assert len(packed) == TABLE_BYTES, (name, len(packed))
        tables.append(packed)
    # Same source as the 24-in-1 plugin: byte-identical embedded tables.
    probe = open(MULTILOOK2, "rb").read()
    for i, table in enumerate(tables):
        off = 0x2000 + i * TABLE_BYTES
        assert probe[off:off + TABLE_BYTES] == table, (i, ML.LOOKS[i])
        blob[TABLE_OFF + i * TABLE_BYTES:TABLE_OFF + (i + 1) * TABLE_BYTES] = table

    assert INST_OFF + len(inst) <= LOG_OFF
    assert LOG_OFF + len(logfn) <= SYNC_OFF
    assert SYNC_OFF + len(sync) <= STUB_OFF
    assert STUB_OFF + len(stub) <= PATH_OFF
    assert PATH_OFF + len(PATH_ACT) <= HELPER_OFF
    assert HELPER_OFF + len(helper) <= TRAMP_OFF
    assert TRAMP_OFF + len(tramp) <= SWAP_OFF
    assert SWAP_OFF + len(swap) <= DRAW_OFF
    assert DRAW_OFF + len(draw) <= CLOSE_OFF
    assert CLOSE_OFF + len(close) <= TEXT_OFF
    assert TEXT_OFF + len(text) <= LUT_STUB_OFF
    assert LUT_STUB_OFF + len(lut_stub) <= LIVE_TRAMP_OFF
    assert CONSUMER_OFF + len(consumer) <= SCRATCH_OFF
    assert LIVE_TRAMP_OFF + len(live_tramp) <= STILL_TRAMP_OFF
    assert STILL_TRAMP_OFF + len(still_tramp) <= CONSUMER_OFF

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

    budget = {
        "font_map_bytes": FONT_MAP_BYTES,
        "glyph_bytes": GLYPH_BYTES,
        "font_total_bytes": FONT_MAP_BYTES + GLYPH_BYTES,
        "glyph_count": len(GLYPH_SLOTS),
        "string_table_bytes": STRING_BYTES,
        "look_table_bytes": LOOK_COUNT * LOOK_ENT,
        "lut_tables_bytes": TABLE_COUNT * TABLE_BYTES,
        "code_state_bytes": LOOKTAB_OFF,
        "scratch_bytes": 0x54,
        "plugin_size": PLUGIN_SIZE,
        "headroom_to_stock_buffer": STOCK_OFF - PLUGIN_SIZE,
        "headroom_to_window": PLUGIN_WINDOW - PLUGIN_SIZE,
        "old_bitmap_scheme_bytes": sum(bitmap_label_bytes(t) for t in LOOK_TEXTS),
    }
    report = {
        "plugin": OUT, "size": PLUGIN_SIZE,
        "sha256": hashlib.sha256(bytes(blob)).hexdigest(),
        "keyscan_site": hex(KEYSCAN_SITE), "keyscan_orig": hex(KEYSCAN_ORIG),
        "keyscan_target": hex(KEYSCAN_TARGET), "new_bl": hex(new_bl),
        "funnel_site": hex(FUNNEL_SITE), "funnel_orig": hex(FUNNEL_ORIG),
        "live_hook": hex(LIVE_HOOK), "live_orig": hex(LIVE_ORIG),
        "still_hook": hex(STILL_HOOK), "still_orig": hex(STILL_ORIG),
        "live_bl": hex(live_bl), "still_bw": hex(still_bw),
        "lut_stub": hex(LUT_STUB_VA), "live_tramp": hex(LIVE_TRAMP_VA),
        "still_tramp": hex(STILL_TRAMP_VA),
        "consumer_hook": hex(CONSUMER_HOOK), "consumer_orig": hex(CONSUMER_ORIG),
        "consumer": hex(CONSUMER_VA), "new_cons": hex(new_cons),
        "table_off": hex(TABLE_OFF), "table_count": TABLE_COUNT,
        "velvia_va": hex(LUT_TABLE_VELVIA), "acros_va": hex(LUT_TABLE_ACROS),
        "new_fb": hex(new_fb), "tramp": hex(TRAMP_VA), "swap": hex(SWAP_VA),
        "draw": hex(DRAW_VA), "text": hex(TEXT_VA),
        "looktab": hex(LOOKTAB_VA), "strings": hex(STRING_VA),
        "font_map": hex(FONT_MAP_VA), "glyphs": hex(GLYPH_VA),
        "close": hex(CLOSE_VA), "close_len": len(close),
        "auto_open": AUTO_OPEN,
        "stub": hex(STUB_VA), "key_state": hex(KEY_STATE),
        "state_va": hex(STATE_VA), "state_magic": hex(STATE_MAGIC),
        "state_bytes": STATE_BYTES, "diag_magic": hex(TAIL_MAGIC),
        "verify_reload": VERIFY_RELOAD,
        "verify_fields": {
            "ksw": hex(S_KSW), "kmem": hex(S_KMEM), "fsw": hex(S_FSW),
            "fmem": hex(S_FMEM), "csw": hex(S_CSW), "cmem": hex(S_CMEM),
            "relog": hex(S_RELOG), "install": hex(S_INSTALL),
            "finst": hex(S_FINST), "cinst": hex(S_CINST)},
        "dcache_flush": hex(DCACHE_FLUSH), "icache_inv": hex(ICACHE_INV),
        "path": PATH_ACT.decode("latin1"),
        "look_texts": LOOK_TEXTS, "look_flags": LOOK_FLAGS,
        "installer_len": len(inst), "log_len": len(logfn),
        "sync_len": len(sync), "stub_len": len(stub),
        "draw_len": len(draw), "text_len": len(text),
        "lut_stub_len": len(lut_stub), "consumer_len": len(consumer),
        "budget": budget,
    }
    open(REPORT, "w", encoding="utf-8").write(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    print("built", OUT)


if __name__ == "__main__":
    main()
