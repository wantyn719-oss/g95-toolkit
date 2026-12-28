#!/usr/bin/env python3
"""G95 NOVA Menu v1 — full standalone SD-card plugin (24 Fuji looks, Strength 10-100%,
2-page NOVA-style menu, upstream MUTEKEY=2 key filter, instant draw/erase,
power-switch auto-close, and safe A:\\G95CFG.BIN persistence).

New file (AGENTS rule 13: never overwrite verified builders/snapshots).
Hardware-verified foundations reused directly:
  * Upstream key hook 0x04270C3E (bl 0x0426FCE4, verified PASS in 2e2a6bf1)
  * Instant framebuffer redraw/erase + DCACHE_CLEAN + [ks+0x30] power-off safety (2e2a6bf1)
  * Display swap funnel 0x848DE420 + eglWaitClient 0x8490F872 (92e8ad7a / 2e2a6bf1)
  * Live BL 0x041DC506 + Still tail b.w 0x041DC99E -> 0x041DBB78 + per-unit stock +
    monotonic sec+0xB70 signature serial (92e8ad7a)
  * FS_PARSE/OPEN/READ/WRITE/CLOSE/FLUSH ABI in UI installer context (7df4e71a / 92e8ad7a)

prior-art:
  * third_party/repos/nova/developer/src/lutc.c (9x9x9 6-bit Y/Cb/Cr Strength blend toward identity)
  * third_party/repos/nova/developer/src/menu.c (multi-page rows: toggle, picker, numeric, exit)
  * third_party/repos/nova/developer/src/fw.c (key_after + wait_release)
  * third_party/repos/gx9-nova-menu/port/gx9/navv9/mute_key2.h (selective upstream key mute)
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
import g95_lut_compose as COMP                                    # noqa: E402
import g95_lut_select as LSEL                                     # noqa: E402
import g95_lut_selector_build as S                                # noqa: E402
import g95_menu_text_egl as EGL                                   # noqa: E402

NOVALUTS = os.path.join(BASE, "third_party/repos/nova_dl/extracted/NOVALUTS.BIN")
PB1 = os.path.join(BASE, "firmware/decoded/05_postboot1.bin")
OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v1")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "nova_v1_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT
HDR = 0x20

# ---- Firmware runtime addresses (all derived via g95_addr / EGL export table) ----
KEY_SITE = A.program_link_to_runtime(0x04270C3E)
KEY_ORIG = 0xF851F7FF                          # bl 0x0426FCE4
KEY_TARGET = A.program_link_to_runtime(0x0426FCE4)
KEY_STATE = 0x06258348
MUTE_MASK = 0x0F                               # Left|Right|Up|Down

FUNNEL_SITE = A.postboot_common_to_runtime(0x048DE420)
FUNNEL_ORIG = 0x3A14B570                       # push {r4-r6,lr}; subs r2,#0x14
FUNNEL_CONT = A.postboot_common_to_runtime(0x048DE424)
SCREEN_CTX = 0x07F9F810
EGL.POSTBOOT1 = PB1
EGL_WAIT_CLIENT = EGL.runtime("eglWaitClient")

LIVE_HOOK = A.program_link_to_runtime(0x041DC506)
LIVE_ORIG = 0xFB37F7FF                         # bl 0x041DBB78
LIVE_STALE = 0xF4FBF364
STILL_HOOK = A.program_link_to_runtime(0x041DC99E)
STILL_ORIG = 0xB8EBF7FF                        # b.w 0x041DBB78 (tail branch!)
STILL_STALE = 0xB2CFF364
LUT_ORIG_RT = A.program_link_to_runtime(0x041DBB78)

UI_HOOK = 0x847F0034
UI_ORIG = 0x22149905
UI_STALE = (0xFFA4F7D0, 0xFF64F7D0)
EVENT_HOOK = A.program_link_to_runtime(0x0445AF82)
EVENT_ORIG = 0xFC51F7FF
EVENT_STALE = (0xF28DF0F5, 0xF2BDF0F5)

FS_PARSE = A.program_link_to_runtime(0x0437F534)
FS_OPEN = A.program_link_to_runtime(0x042E8268)
FS_READ = A.program_link_to_runtime(0x042E8490)
FS_WRITE = A.program_link_to_runtime(0x042E8552)
FS_CLOSE = A.program_link_to_runtime(0x042E839E)
FS_FLUSH = A.program_link_to_runtime(0x043C285E)
DCACHE_CLEAN = A.program_link_to_runtime(0x044CAFFC)

LOWBUF = 0x0639A140
GUARD_VA = 0x847C0E00
STATE_VA = 0x847C0D00
STATE_MAGIC = 0x4E4F5641                       # 'NOVA'
CFG_MAGIC = 0x43353947                         # 'G95C'
CFG_XOR = 0xA55A5AA5
STATE_BYTES = 0x90

# State layout (all u32, fits in 0x847C0D00..0x847C0D90 < GUARD_VA 0x847C0E00)
S_MAGIC = 0x00
S_OPEN = 0x04
S_CLOSE = 0x08
S_FLAGS = 0x0C       # bit0=open, bit1=in_playback, bit2=wait_release, bit3=cfg_dirty
S_PAGE = 0x10        # 0=main menu, 1=24-film picker
S_ROW = 0x14         # 0..4 on page 0
S_SCROLL = 0x18      # 0..19 top index on page 1
S_LUT_ON = 0x1C      # 0=OFF, 1=ON
S_FILM = 0x20        # 0..23
S_STRENGTH = 0x24    # 1..10 (10%..100%)
S_FMODE = 0x28       # 0=AUTO, 1=FULL(7), 2=CHROMA(5)
S_LUT_VER = 0x2C     # bumped on any LUT setting change
S_APPLIED_VER = 0x30 # last LUT_VER blended into WORK_LUT_VA
S_SERIAL = 0x34      # monotonic LUT signature serial
S_DIRTY = 0x38       # bit0 unit0, bit1 unit1
S_STOCKED = 0x3C     # bit0 unit0, bit1 unit1
S_PREV_KEY = 0x40
S_PREV_PLAY = 0x44
S_SW30 = 0x48        # [ks+0x30] hardware switch snapshot
S_MUTED = 0x4C       # muted scan count
S_SCANS = 0x50
S_DRAWS = 0x54
S_CFG_LOADED = 0x58
S_CFG_SAVED = 0x5C
S_KEY_SITE = 0x60
S_KEY_INST = 0x64
S_FB_SITE = 0x68
S_FB_INST = 0x6C
S_LIVE_SITE = 0x70
S_LIVE_INST = 0x74
S_STILL_SITE = 0x78
S_STILL_INST = 0x7C
S_LAST_FLAGS = 0x80
S_LAST_UNIT = 0x84
S_S = 0x88
S_BUFB = 0x8C

# ---- Plugin binary layout (total file 0x13CC4 = 81,092 B <= 128 KiB) ----
INST_OFF, INST_MAX = 0x0020, 0x0360
FS_WRITE_OFF, FS_WRITE_MAX = 0x0380, 0x00C0
CFG_READ_OFF, CFG_READ_MAX = 0x0440, 0x00C0
SYNC_OFF, SYNC_MAX = 0x0500, 0x0100
HELPER_OFF, HELPER_MAX = 0x0600, 0x0020
PATHS_OFF, PATHS_MAX = 0x0620, 0x0040
TRAMP_OFF, TRAMP_MAX = 0x0660, 0x0040
SWAP_OFF, SWAP_MAX = 0x06A0, 0x0120
TEXT_OFF, TEXT_MAX = 0x07C0, 0x0140
DRAW_OFF, DRAW_MAX = 0x0900, 0x0440
REDRAW_OFF, REDRAW_MAX = 0x0D40, 0x0120
ERASE_OFF, ERASE_MAX = 0x0E60, 0x0120
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = 0x0F80, 0x0030
STILL_TRAMP_OFF, STILL_TRAMP_MAX = 0x0FB0, 0x0030
LUT_STUB_OFF, LUT_STUB_MAX = 0x0FE0, 0x02A0
KEY_STUB_OFF, KEY_STUB_MAX = 0x1280, 0x0480
FONT_OFF, FONT_MAX = 0x1700, 0x0200
DATA_OFF, DATA_MAX = 0x1900, 0x0700
ID_LUT_OFF = 0x2000
TABLE_BYTES = 2916
FILM_COUNT = 24
FILMS_OFF = ID_LUT_OFF + TABLE_BYTES           # 0x2B64
PLUGIN_SIZE = FILMS_OFF + FILM_COUNT * TABLE_BYTES  # 0x13CC4 (81,092 B)

# Runtime RAM buffers (outside file, inside 0x847D0000..0x847F0000)
WORK_LUT_VA = PLUGIN_LOAD + 0x14000            # 0x847E4000 (2916 B)
STOCK_BUF_VA = PLUGIN_LOAD + 0x15000           # 0x847E5000 (2 * 0xB78 = 5872 B)
SECTION_BYTES = 0xB78
SECTION_WORDS = SECTION_BYTES // 4

# VAs
INST_VA = PLUGIN_LOAD + INST_OFF
FS_WRITE_VA = PLUGIN_LOAD + FS_WRITE_OFF
CFG_READ_VA = PLUGIN_LOAD + CFG_READ_OFF
SYNC_VA = PLUGIN_LOAD + SYNC_OFF
HELPER_VA = PLUGIN_LOAD + HELPER_OFF
PATH_LOG_VA = PLUGIN_LOAD + PATHS_OFF
PATH_CFG_VA = PLUGIN_LOAD + PATHS_OFF + 0x18
TRAMP_VA = PLUGIN_LOAD + TRAMP_OFF
SWAP_VA = PLUGIN_LOAD + SWAP_OFF
TEXT_VA = PLUGIN_LOAD + TEXT_OFF
DRAW_VA = PLUGIN_LOAD + DRAW_OFF
REDRAW_VA = PLUGIN_LOAD + REDRAW_OFF
ERASE_VA = PLUGIN_LOAD + ERASE_OFF
LIVE_TRAMP_VA = PLUGIN_LOAD + LIVE_TRAMP_OFF
STILL_TRAMP_VA = PLUGIN_LOAD + STILL_TRAMP_OFF
LUT_STUB_VA = PLUGIN_LOAD + LUT_STUB_OFF
KEY_STUB_VA = PLUGIN_LOAD + KEY_STUB_OFF
FONT_VA = PLUGIN_LOAD + FONT_OFF
DATA_VA = PLUGIN_LOAD + DATA_OFF
ID_LUT_VA = PLUGIN_LOAD + ID_LUT_OFF
FILMS_VA = PLUGIN_LOAD + FILMS_OFF

PATH_LOG = b"A:\\G95MENU.BIN\x00"
PATH_CFG = b"A:\\G95CFG.BIN\x00"

# ---- Screen geometry (1024x768 32bpp RGBA) ----
PANEL_W, PANEL_H, PANEL_STRIDE = 1024, 768, 4096
BOX_X, BOX_Y, BOX_W, BOX_H = 192, 160, 640, 448
BORDER = 4
HDR_Y, HDR_H = 164, 52
ROW_X, ROW_Y0, ROW_W, ROW_H, ROW_DY = 216, 228, 592, 54, 66
MARK_X, MARK_W = 216, 6
TEXT_X, VAL_X = 236, 420
FOOTER_X, FOOTER_Y = 216, 568
BOX_BYTE_OFF = BOX_Y * PANEL_STRIDE
BOX_BYTE_LEN = BOX_H * PANEL_STRIDE

COL_BG = 0x101420FF
COL_HDR = 0x1A2B4CFF
COL_WHITE = 0xFFFFFFFF
COL_BAR = 0x202430FF
COL_BAR_SEL = 0x385888FF

# ---- 24 Curated Fuji Looks (from g95-fuji-look-catalog.md) ----
FILMS = [
    ("VELVIA 50",      122, 7),
    ("PROVIA 100F",    116, 7),
    ("CLASSIC CHROME", 276, 7),
    ("CLASSIC NEG",    313, 7),
    ("ACROS 100",      289, 5),
    ("ETERNA",         318, 7),
    ("ASTIA 100F",     113, 7),
    ("PRO 400H",        32, 7),
    ("PRO 160C",        28, 7),
    ("PRO 800Z",        36, 7),
    ("REALA 100",       19, 7),
    ("SUPERIA 100",     71, 7),
    ("SUPERIA 200",     17, 7),
    ("SUPERIA 400",     79, 7),
    ("SUPERIA 800",     83, 7),
    ("SUPERIA 1600",    18, 7),
    ("X-TRA 800",       20, 7),
    ("VELVIA 100",     324, 7),
    ("PROVIA 400F",    117, 7),
    ("PROVIA 400X",    118, 7),
    ("SENSIA 100",     119, 7),
    ("NEOPAN 1600",    288, 5),
    ("FUJI 3513",      141, 7),
    ("X-PRO 200S",     120, 7),
]
assert len(FILMS) == FILM_COUNT

# ---- Standard 5x7 ASCII Font (0x20..0x5F, bit7 = leftmost pixel) ----
FONT_5X7 = {
    ' ': (0x00,0x00,0x00,0x00,0x00,0x00,0x00),
    '!': (0x20,0x20,0x20,0x20,0x20,0x00,0x20),
    '%': (0xC8,0xC8,0x10,0x20,0x40,0x98,0x98),
    '(': (0x10,0x20,0x40,0x40,0x40,0x20,0x10),
    ')': (0x40,0x20,0x10,0x10,0x10,0x20,0x40),
    '+': (0x00,0x20,0x20,0xF8,0x20,0x20,0x00),
    '-': (0x00,0x00,0x00,0xF8,0x00,0x00,0x00),
    '.': (0x00,0x00,0x00,0x00,0x00,0x60,0x60),
    '/': (0x08,0x10,0x10,0x20,0x40,0x40,0x80),
    '0': (0x70,0x88,0x98,0xA8,0xC8,0x88,0x70),
    '1': (0x20,0x60,0x20,0x20,0x20,0x20,0x70),
    '2': (0x70,0x88,0x08,0x10,0x20,0x40,0xF8),
    '3': (0xF8,0x10,0x20,0x10,0x08,0x88,0x70),
    '4': (0x10,0x30,0x50,0x90,0xF8,0x10,0x10),
    '5': (0xF8,0x80,0xF0,0x08,0x08,0x88,0x70),
    '6': (0x30,0x40,0x80,0xF0,0x88,0x88,0x70),
    '7': (0xF8,0x08,0x10,0x20,0x40,0x40,0x40),
    '8': (0x70,0x88,0x88,0x70,0x88,0x88,0x70),
    '9': (0x70,0x88,0x88,0x78,0x08,0x10,0x60),
    ':': (0x00,0x60,0x60,0x00,0x60,0x60,0x00),
    '<': (0x10,0x20,0x40,0x80,0x40,0x20,0x10),
    '>': (0x40,0x20,0x10,0x08,0x10,0x20,0x40),
    'A': (0x70,0x88,0x88,0xF8,0x88,0x88,0x88),
    'B': (0xF0,0x88,0x88,0xF0,0x88,0x88,0xF0),
    'C': (0x70,0x88,0x80,0x80,0x80,0x88,0x70),
    'D': (0xE0,0x90,0x88,0x88,0x88,0x90,0xE0),
    'E': (0xF8,0x80,0x80,0xF0,0x80,0x80,0xF8),
    'F': (0xF8,0x80,0x80,0xF0,0x80,0x80,0x80),
    'G': (0x70,0x88,0x80,0xB8,0x88,0x88,0x78),
    'H': (0x88,0x88,0x88,0xF8,0x88,0x88,0x88),
    'I': (0x70,0x20,0x20,0x20,0x20,0x20,0x70),
    'J': (0x38,0x10,0x10,0x10,0x90,0x90,0x60),
    'K': (0x88,0x90,0xA0,0xC0,0xA0,0x90,0x88),
    'L': (0x80,0x80,0x80,0x80,0x80,0x80,0xF8),
    'M': (0x88,0xD8,0xA8,0xA8,0x88,0x88,0x88),
    'N': (0x88,0xC8,0xA8,0x98,0x88,0x88,0x88),
    'O': (0x70,0x88,0x88,0x88,0x88,0x88,0x70),
    'P': (0xF0,0x88,0x88,0xF0,0x80,0x80,0x80),
    'Q': (0x70,0x88,0x88,0x88,0xA8,0x90,0x68),
    'R': (0xF0,0x88,0x88,0xF0,0xA0,0x90,0x88),
    'S': (0x78,0x80,0x80,0x70,0x08,0x08,0xF0),
    'T': (0xF8,0x20,0x20,0x20,0x20,0x20,0x20),
    'U': (0x88,0x88,0x88,0x88,0x88,0x88,0x70),
    'V': (0x88,0x88,0x88,0x88,0x88,0x50,0x20),
    'W': (0x88,0x88,0x88,0xA8,0xA8,0xD8,0x88),
    'X': (0x88,0x88,0x50,0x20,0x50,0x88,0x88),
    'Y': (0x88,0x88,0x50,0x20,0x20,0x20,0x20),
    'Z': (0xF8,0x08,0x10,0x20,0x40,0x80,0xF8),
    '[': (0x70,0x40,0x40,0x40,0x40,0x40,0x70),
    ']': (0x70,0x10,0x10,0x10,0x10,0x10,0x70),
}


def build_font() -> bytes:
    out = bytearray(64 * 7)
    for code in range(0x20, 0x60):
        ch = chr(code)
        rows = FONT_5X7.get(ch, FONT_5X7[' '])
        base = (code - 0x20) * 7
        for i, b in enumerate(rows):
            out[base + i] = b
    return bytes(out)


def build_data_section() -> tuple[bytes, dict[str, int]]:
    """Pack pointer tables, flags byte array, and all ASCII strings into DATA_VA."""
    buf = bytearray()
    sym: dict[str, int] = {}

    def add_str(key: str, text: str) -> int:
        va = DATA_VA + len(buf)
        sym[key] = va
        buf.extend(text.encode("ascii") + b"\x00")
        return va

    def align4() -> None:
        while len(buf) & 3:
            buf.append(0)

    # 1. Fixed UI strings
    add_str("hdr_p0", "G95 NOVA  [MENU]")
    add_str("hdr_p1", "FILM LOOK  (24)")
    add_str("ftr_p0", "U/D:MOVE  L/R:SET  AFAE:EXIT")
    add_str("ftr_p1", "U/D:FILM  R:+5  L:BACK  AFAE:EXIT")
    add_str("row0", "LUT    :")
    add_str("row1", "FILM   :")
    add_str("row2", "STR    :")
    add_str("row3", "MODE   :")
    add_str("row4", "EXIT MENU")
    add_str("off", "OFF")
    add_str("on", "ON")
    add_str("gt", ">")
    add_str("m_auto", "AUTO")
    add_str("m_full", "FULL")
    add_str("m_chr", "CHROMA")

    # Strength strings "10%".."100%" (index 0..10, 0 unused)
    str_vas = [add_str(f"str_{k}", f"{k * 10}%") for k in range(11)]
    film_vas = [add_str(f"film_{i}", name) for i, (name, _, _) in enumerate(FILMS)]

    align4()
    sym["row_ptrs"] = DATA_VA + len(buf)
    for k in ("row0", "row1", "row2", "row3", "row4"):
        buf.extend(struct.pack("<I", sym[k]))

    sym["mode_ptrs"] = DATA_VA + len(buf)
    for k in ("m_auto", "m_full", "m_chr"):
        buf.extend(struct.pack("<I", sym[k]))

    sym["str_ptrs"] = DATA_VA + len(buf)
    for va in str_vas:
        buf.extend(struct.pack("<I", va))

    sym["film_ptrs"] = DATA_VA + len(buf)
    for va in film_vas:
        buf.extend(struct.pack("<I", va))

    sym["film_flags"] = DATA_VA + len(buf)
    for _, _, fl in FILMS:
        buf.append(fl)
    align4()

    assert len(buf) <= DATA_MAX, (len(buf), DATA_MAX)
    return bytes(buf), sym


def build_fs_write() -> bytes:
    """r0=buf (<0x10000000), r1=len, r2=path -> writes file and flushes."""
    src = [
        "push {r4-r7, lr}",
        "sub sp, #0x40",
        "mov r7, r0", "mov r6, r1", "mov r5, r2",
        "mov r0, r5", "add r1, sp, #0x2c", "add r2, sp, #0x30",
        f"bl #{FS_PARSE:#x}",
        "movs r0, #1", "str r0, [sp]",
        "movs r0, #0", "str r0, [sp, #4]",
        "ldr r0, [sp, #0x2c]", "add r1, sp, #0x24",
        "ldr r2, [sp, #0x30]", "movs r3, #1",
        f"bl #{FS_OPEN:#x}",
        "cmp r0, #0", "bne fw_done",
        "movs r0, #0", "str r0, [sp]", "str r0, [sp, #4]",
        "ldr r0, [sp, #0x24]", "mov r1, r7", "mov r2, r6",
        "add r3, sp, #0x20",
        f"bl #{FS_WRITE:#x}",
        "ldr r0, [sp, #0x24]", "movs r1, #0",
        f"bl #{FS_CLOSE:#x}",
        f"bl #{FS_FLUSH:#x}",
        "fw_done:",
        "add sp, #0x40",
        "pop {r4-r7, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, FS_WRITE_VA, "fs_write"),
        FS_WRITE_VA, [FS_PARSE, FS_OPEN, FS_WRITE, FS_CLOSE, FS_FLUSH])


def build_cfg_read() -> bytes:
    """Read 16 B A:\\G95CFG.BIN into LOWBUF. Returns r0=1 if valid, else 0."""
    src = [
        "push {r4-r7, lr}",
        "sub sp, #0x40",
        *S.mm("r0", PATH_CFG_VA),
        "add r1, sp, #0x20", "add r2, sp, #0x24",
        f"bl #{FS_PARSE:#x}",
        "cmp r0, #0", "bne cr_fail",
        "movs r0, #2", "str r0, [sp]",
        "movs r0, #0", "str r0, [sp, #4]",
        "ldr r0, [sp, #0x20]", "add r1, sp, #0x08",
        "ldr r2, [sp, #0x24]", "movs r3, #2",
        f"bl #{FS_OPEN:#x}",
        "cmp r0, #0", "bne cr_fail",
        "movs r0, #0", "str r0, [sp]", "str r0, [sp, #4]",
        "ldr r0, [sp, #0x08]", *S.mm("r1", LOWBUF),
        "movs r2, #16", "add r3, sp, #0x0c",
        f"bl #{FS_READ:#x}",
        "mov r4, r0",
        "ldr r0, [sp, #0x08]", "movs r1, #0",
        f"bl #{FS_CLOSE:#x}",
        "cmp r4, #0", "bne cr_fail",
        "ldr r0, [sp, #0x0c]", "cmp r0, #16", "bne cr_fail",
        *S.mm("r4", LOWBUF),
        "ldr r0, [r4]", *S.mm("r1", CFG_MAGIC), "cmp r0, r1", "bne cr_fail",
        "ldr r0, [r4, #4]", "ldr r1, [r4, #8]",
        *S.mm("r2", CFG_XOR), "eor r0, r0, r2", "cmp r0, r1", "bne cr_fail",
        "movs r0, #1",
        "b cr_done",
        "cr_fail:",
        "movs r0, #0",
        "cr_done:",
        "add sp, #0x40",
        "pop {r4-r7, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, CFG_READ_VA, "cfg_read"),
        CFG_READ_VA, [FS_PARSE, FS_OPEN, FS_READ, FS_CLOSE])


def build_helper() -> bytes:
    src = """
        mov r0, #0
        mcr p15, 0, r0, c7, c1, 0
        mcr p15, 0, r0, c7, c1, 6
        mcr p15, 0, r0, c7, c10, 4
        mcr p15, 0, r0, c7, c5, 4
        bx lr
    """
    return S.assemble_arm(src, HELPER_VA, "icache helper")


def build_sync() -> bytes:
    src = ["push {r4-r7, lr}"]
    for addr, size in ((PLUGIN_LOAD, PLUGIN_SIZE),
                       (KEY_SITE & ~0x3F, 0x80),
                       (FUNNEL_SITE & ~0x3F, 0x80),
                       (LIVE_HOOK & ~0x3F, 0x80),
                       (STILL_HOOK & ~0x3F, 0x80),
                       (UI_HOOK & ~0x3F, 0x80),
                       (EVENT_HOOK & ~0x3F, 0x80),
                       (STATE_VA, STATE_BYTES)):
        src += [*S.mm("r0", addr), *S.mm("r1", size),
                *S.mm("r12", DCACHE_CLEAN), "blx r12"]
    src += [*S.mm("r12", HELPER_VA), "blx r12", "pop {r4-r7, pc}"]
    return S.assemble(src, SYNC_VA, "sync")


def build_tramp() -> bytes:
    """Swap funnel trampoline at 0x848DE420 (replays push {r4-r6,lr}; subs r2,#0x14)."""
    src = [
        "push {r0-r3, lr}",
        f"bl #{SWAP_VA:#x}",
        "cmp r0, #0",
        "beq tr_pass",
        "pop {r0-r3, lr}",
        "movs r0, #1",
        "bx lr",
        "tr_pass:",
        "pop {r0-r3, lr}",
        "push {r4, r5, r6, lr}",
        "subs r2, #0x14",
        f"b.w #{FUNNEL_CONT:#x}",
    ]
    return S.fix_external_bls(
        S.assemble(src, TRAMP_VA, "swap tramp"), TRAMP_VA, [SWAP_VA])


def _validate_surface(fail: str) -> list[str]:
    return [
        *S.mm("r7", SCREEN_CTX),
        "ldr r7, [r7, #0x2c]",
        *S.mm("r0", 0x04000000), "cmp r7, r0", f"blo {fail}",
        *S.mm("r0", 0x08000000), "cmp r7, r0", f"bhs {fail}",
        "tst r7, #3", f"bne {fail}",
        "ldrh r0, [r7, #0x08]", *S.mm("r1", PANEL_W), "cmp r0, r1", f"bne {fail}",
        "ldrh r0, [r7, #0x0a]", *S.mm("r1", PANEL_H), "cmp r0, r1", f"bne {fail}",
        "ldrh r9, [r7, #0x0c]", *S.mm("r1", PANEL_STRIDE), "cmp r9, r1", f"bne {fail}",
        "ldr r10, [r7, #0x10]",
        "cmp r10, #0", f"beq {fail}", "tst r10, #3", f"bne {fail}",
        "ldr r11, [r7, #0x14]",
        "cmp r11, #0", f"beq {fail}", "tst r11, #3", f"bne {fail}",
    ]


def build_swap() -> bytes:
    """r0=surface, r1=idxp -> 1=suppressed (drew), 0=passthrough."""
    src = [
        "push {r4-r11, lr}",
        "mov r5, r1",
        *S.mm("r6", STATE_VA),
        "ldr r0, [r6, #%d]" % S_FLAGS,
        "tst r0, #1",
        "beq sw_no",
        *_validate_surface("sw_no"),
        *S.mm("r0", S_S), "add r0, r6, r0", "str r7, [r0]",
        *S.mm("r0", S_BUFB), "add r0, r6, r0", "str r11, [r0]",
        "ldrh r8, [r7, #0x0e]",
        "mov r0, r10", "mov r1, r9", f"bl #{DRAW_VA:#x}",
        "mov r0, r11", "mov r1, r9", f"bl #{DRAW_VA:#x}",
        "strh r8, [r5]",
        f"bl #{EGL_WAIT_CLIENT:#x}",
        "ldr r0, [r6, #%d]" % S_DRAWS,
        "adds r0, #1",
        "str r0, [r6, #%d]" % S_DRAWS,
        "movs r0, #1",
        "pop {r4-r11, pc}",
        "sw_no:",
        "movs r0, #0",
        "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, SWAP_VA, "swap body"),
        SWAP_VA, [DRAW_VA, DRAW_VA, EGL_WAIT_CLIENT])


def build_text() -> bytes:
    """5x7 ASCII font renderer: r0=dst, r1=stride, r2=str, r3=scale (2 or 3)."""
    src = [
        "push {r4-r11, lr}",
        "mov r5, r0",                      # cell dst
        "mov r6, r1",                      # stride
        "mov r4, r2",                      # str ptr
        "mov r8, r3",                      # scale
        *S.mm("r9", FONT_VA),
        "movs r10, #0", "subs r10, #1",    # 0xFFFFFFFF white
        "tx_char:",
        "ldrb r0, [r4], #1",
        "cmp r0, #0", "beq tx_done",
        "cmp r0, #0x20", "bhs tx_hi", "movs r0, #0x20",
        "tx_hi:",
        "cmp r0, #0x5f", "bls tx_lo", "movs r0, #0x20",
        "tx_lo:",
        "subs r0, #0x20",
        "movs r1, #7", "mul r0, r1",
        "add r7, r9, r0",                  # glyph ptr
        "mov r11, r5",                     # scanline ptr
        "movs r14, #7",                    # 7 rows
        "tx_row:",
        "ldrb r12, [r7], #1",
        "mov r1, r8",                      # dy = scale
        "tx_dy:",
        "lsls r2, r12, #24",
        "mov r3, r11",
        "movs r0, #5",                     # 5 columns
        "tx_dx:",
        "lsls r2, r2, #1",
        "bcc tx_skip",
        # write `scale` pixels horizontally
        "push {r0, r1}",
        "mov r1, r8",
        "tx_px:",
        "str r10, [r3], #4",
        "subs r1, #1", "bne tx_px",
        "pop {r0, r1}",
        "b tx_next_col",
        "tx_skip:",
        "add r3, r3, r8, lsl #2",
        "tx_next_col:",
        "subs r0, #1", "bne tx_dx",
        "add r11, r11, r6",
        "subs r1, #1", "bne tx_dy",
        "subs r14, #1", "bne tx_row",
        # advance cell by 6 * scale * 4 bytes
        "movs r0, #24", "mul r0, r8",
        "add r5, r5, r0",
        "b tx_char",
        "tx_done:",
        "pop {r4-r11, pc}",
    ]
    return S.assemble(src, TEXT_VA, "text renderer")


def build_draw(sym: dict[str, int]) -> bytes:
    """Draw full 2-page NOVA menu into framebuffer: r0=buf, r1=stride."""
    n = [0]

    def rect(x: int, y: int, w: int, h: int, col: int) -> list[str]:
        n[0] += 1
        k = n[0]
        return [
            *S.mm("r0", y), "mul r0, r10",
            *S.mm("r1", x * 4), "add r0, r0, r1", "add r5, r9, r0",
            *S.mm("r4", col), *S.mm("r7", h),
            f"rr{k}:",
            *S.mm("r6", w), "mov r0, r5",
            f"rc{k}:",
            "str r4, [r0], #4", "subs r6, #1", f"bne rc{k}",
            "add r5, r5, r10", "subs r7, #1", f"bne rr{k}",
        ]

    def band(lbl: str, w: int) -> list[str]:
        return [
            f"{lbl}:",
            *S.mm("r6", w), "mov r0, r5",
            f"{lbl}c:",
            "str r4, [r0], #4", "subs r6, #1", f"bne {lbl}c",
            "add r5, r5, r10", "subs r7, #1", f"bne {lbl}",
        ]

    src = [
        "push {r4-r11, lr}",
        "mov r9, r0",                      # buf
        "mov r10, r1",                     # stride
        *S.mm("r11", STATE_VA),
    ]
    # Background, header bar, 4 borders
    src += rect(BOX_X, BOX_Y, BOX_W, BOX_H, COL_BG)
    src += rect(BOX_X + BORDER, HDR_Y, BOX_W - 2 * BORDER, HDR_H, COL_HDR)
    src += rect(BOX_X, BOX_Y, BOX_W, BORDER, COL_WHITE)
    src += rect(BOX_X, BOX_Y + BOX_H - BORDER, BOX_W, BORDER, COL_WHITE)
    src += rect(BOX_X, BOX_Y, BORDER, BOX_H, COL_WHITE)
    src += rect(BOX_X + BOX_W - BORDER, BOX_Y, BORDER, BOX_H, COL_WHITE)

    # Header text & footer text depend on S_PAGE
    src += [
        "ldr r0, [r11, #%d]" % S_PAGE,
        "cmp r0, #0", "bne hdr_p1",
        *S.mm("r2", sym["hdr_p0"]), "b hdr_go",
        "hdr_p1:", *S.mm("r2", sym["hdr_p1"]),
        "hdr_go:",
        *S.mm("r0", HDR_Y + 15), "mul r0, r10",
        *S.mm("r1", TEXT_X * 4), "add r0, r0, r1", "add r0, r9, r0",
        "mov r1, r10", "movs r3, #3",
        f"bl #{TEXT_VA:#x}",
        "ldr r0, [r11, #%d]" % S_PAGE,
        "cmp r0, #0", "bne ftr_p1",
        *S.mm("r2", sym["ftr_p0"]), "b ftr_go",
        "ftr_p1:", *S.mm("r2", sym["ftr_p1"]),
        "ftr_go:",
        *S.mm("r0", FOOTER_Y), "mul r0, r10",
        *S.mm("r1", FOOTER_X * 4), "add r0, r0, r1", "add r0, r9, r0",
        "mov r1, r10", "movs r3, #2",
        f"bl #{TEXT_VA:#x}",
        # ---- Loop 5 rows (r8 = 0..4) ----
        "movs r8, #0",
        "row_loop:",
        # Compute selected check: page0 -> r8 == S_ROW; page1 -> (S_SCROLL + r8) == S_FILM
        "ldr r0, [r11, #%d]" % S_PAGE,
        "cmp r0, #0", "bne sel_p1",
        "ldr r1, [r11, #%d]" % S_ROW,
        "cmp r8, r1", "b sel_cmp",
        "sel_p1:",
        "ldr r0, [r11, #%d]" % S_SCROLL,
        "add r0, r0, r8",
        "ldr r1, [r11, #%d]" % S_FILM,
        "cmp r0, r1",
        "sel_cmp:",
        "bne bar_unsel",
        *S.mm("r4", COL_BAR_SEL), "b bar_draw",
        "bar_unsel:",
        *S.mm("r4", COL_BAR),
        "bar_draw:",
        "mov r0, r8", "movs r1, #%d" % ROW_DY, "mul r0, r1",
        "adds r0, #%d" % ROW_Y0, "mul r0, r10",
        *S.mm("r1", ROW_X * 4), "add r0, r0, r1", "add r5, r9, r0",
        *S.mm("r7", ROW_H),
    ]
    src += band("dr_bar", ROW_W)
    # Draw white left marker if selected
    src += [
        "ldr r0, [r11, #%d]" % S_PAGE,
        "cmp r0, #0", "bne mk_p1",
        "ldr r1, [r11, #%d]" % S_ROW, "cmp r8, r1", "bne row_txt",
        "b mk_go",
        "mk_p1:",
        "ldr r0, [r11, #%d]" % S_SCROLL, "add r0, r0, r8",
        "ldr r1, [r11, #%d]" % S_FILM, "cmp r0, r1", "bne row_txt",
        "mk_go:",
        "mov r0, r8", "movs r1, #%d" % ROW_DY, "mul r0, r1",
        "adds r0, #%d" % ROW_Y0, "mul r0, r10",
        *S.mm("r1", MARK_X * 4), "add r0, r0, r1", "add r5, r9, r0",
        *S.mm("r4", COL_WHITE), *S.mm("r7", ROW_H),
    ]
    src += band("dr_mk", MARK_W)
    # Draw row text
    src += [
        "row_txt:",
        "mov r0, r8", "movs r1, #%d" % ROW_DY, "mul r0, r1",
        "adds r0, #%d" % (ROW_Y0 + 16), "mul r0, r10",
        "mov r6, r0",                      # save y_off in r6
        "ldr r0, [r11, #%d]" % S_PAGE,
        "cmp r0, #0", "bne txt_p1",
        # Page 0: label from row_ptrs[r8]
        *S.mm("r2", sym["row_ptrs"]),
        "lsls r1, r8, #2", "ldr r2, [r2, r1]",
        *S.mm("r1", TEXT_X * 4), "add r0, r6, r1", "add r0, r9, r0",
        "mov r1, r10", "movs r3, #3",
        f"bl #{TEXT_VA:#x}",
        # Page 0 value string (rows 0..3)
        "cmp r8, #0", "beq val_r0",
        "cmp r8, #1", "beq val_r1",
        "cmp r8, #2", "beq val_r2",
        "cmp r8, #3", "beq val_r3",
        "b next_row",
        "val_r0:",
        "ldr r0, [r11, #%d]" % S_LUT_ON,
        "cmp r0, #0", "bne v_on",
        *S.mm("r2", sym["off"]), "b draw_val",
        "v_on:", *S.mm("r2", sym["on"]), "b draw_val",
        "val_r1:",
        "ldr r0, [r11, #%d]" % S_FILM,
        *S.mm("r2", sym["film_ptrs"]),
        "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        "b draw_val",
        "val_r2:",
        "ldr r0, [r11, #%d]" % S_STRENGTH,
        *S.mm("r2", sym["str_ptrs"]),
        "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        "b draw_val",
        "val_r3:",
        "ldr r0, [r11, #%d]" % S_FMODE,
        *S.mm("r2", sym["mode_ptrs"]),
        "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        "draw_val:",
        *S.mm("r1", VAL_X * 4), "add r0, r6, r1", "add r0, r9, r0",
        "mov r1, r10", "movs r3, #3",
        f"bl #{TEXT_VA:#x}",
        "b next_row",
        # Page 1: film_ptrs[S_SCROLL + r8]
        "txt_p1:",
        "ldr r0, [r11, #%d]" % S_SCROLL, "add r0, r0, r8",
        *S.mm("r2", sym["film_ptrs"]),
        "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        *S.mm("r1", TEXT_X * 4), "add r0, r6, r1", "add r0, r9, r0",
        "mov r1, r10", "movs r3, #3",
        f"bl #{TEXT_VA:#x}",
        "next_row:",
        "adds r8, #1",
        "cmp r8, #5",
        "blt row_loop",
        "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, DRAW_VA, "draw_menu"),
        DRAW_VA, [TEXT_VA, TEXT_VA, TEXT_VA, TEXT_VA, TEXT_VA])


def build_redraw_now() -> bytes:
    src = [
        "push {r0-r11, lr}",
        *_validate_surface("rd_done"),
        *S.mm("r6", STATE_VA),
        "mov r0, r10", "mov r1, r9", f"bl #{DRAW_VA:#x}",
        *S.mm("r0", BOX_BYTE_OFF), "add r0, r10, r0",
        *S.mm("r1", BOX_BYTE_LEN), *S.mm("r12", DCACHE_CLEAN), "blx r12",
        "mov r0, r11", "mov r1, r9", f"bl #{DRAW_VA:#x}",
        *S.mm("r0", BOX_BYTE_OFF), "add r0, r11, r0",
        *S.mm("r1", BOX_BYTE_LEN), *S.mm("r12", DCACHE_CLEAN), "blx r12",
        "ldr r0, [r6, #%d]" % S_DRAWS, "adds r0, #1", "str r0, [r6, #%d]" % S_DRAWS,
        "rd_done:",
        "pop {r0-r11, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, REDRAW_VA, "redraw_now"),
        REDRAW_VA, [DRAW_VA, DRAW_VA])


def build_erase_now() -> bytes:
    def clr(reg: str, tag: str) -> list[str]:
        return [
            *S.mm("r0", BOX_BYTE_OFF + BOX_X * 4), f"add r5, {reg}, r0",
            "movs r4, #0", *S.mm("r7", BOX_H),
            f"er_{tag}:",
            *S.mm("r6", BOX_W), "mov r0, r5",
            f"ec_{tag}:",
            "str r4, [r0], #4", "subs r6, #1", f"bne ec_{tag}",
            "add r5, r5, r9", "subs r7, #1", f"bne er_{tag}",
            *S.mm("r0", BOX_BYTE_OFF), f"add r0, {reg}, r0",
            *S.mm("r1", BOX_BYTE_LEN), *S.mm("r12", DCACHE_CLEAN), "blx r12",
        ]
    src = ["push {r0-r11, lr}", *_validate_surface("er_done"),
           *clr("r10", "a"), *clr("r11", "b"), "er_done:", "pop {r0-r11, pc}"]
    return S.assemble(src, ERASE_VA, "erase_now")


def build_lut_tramp(va: int, name: str) -> bytes:
    src = [
        "push {r0-r3, lr}",
        *S.mm("r12", LUT_STUB_VA + 1),
        "blx r12",
        "pop {r0-r3, lr}",
        f"b.w #{LUT_ORIG_RT:#x}",
    ]
    return S.assemble(src, va, name)


def build_lut_stub(sym: dict[str, int]) -> bytes:
    """Shared live/still LUT stub with real-time Strength blending (10%..100%)
    and AUTO/FULL/CHROMA flags. r0 = active LUT section (image + 0x14E4)."""
    src = [
        "push {r0-r11, lr}",
        "mov r4, r0",                      # sec
        *S.mm("r5", STATE_VA),
        "ldr r0, [r5, #%d]" % S_MAGIC,
        *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "bne lut_done",
        # unit = sec+0x00 (0 live, 1 still); NEVER write sec+0x00
        "ldr r6, [r4]",
        "cmp r6, #2", "bhs lut_done",
        *S.mm("r0", S_LAST_UNIT), "str r6, [r5, r0]",
        # capture stock once per unit
        "movs r7, #1", "lsls r7, r7, r6",  # unit_bit
        "ldr r0, [r5, #%d]" % S_STOCKED,
        "tst r0, r7", "bne stock_ok",
        "orr r0, r0, r7", "str r0, [r5, #%d]" % S_STOCKED,
        *S.mm("r1", SECTION_BYTES), "mul r1, r6",
        *S.mm("r2", STOCK_BUF_VA), "add r2, r2, r1",
        "mov r0, r4", "movw r3, #%d" % SECTION_WORDS,
        "cap_lp:",
        "ldr r1, [r0], #4", "str r1, [r2], #4",
        "subs r3, #1", "bne cap_lp",
        "stock_ok:",
        # Check LUT ON vs OFF
        "ldr r0, [r5, #%d]" % S_LUT_ON,
        "cmp r0, #0", "beq lut_off",
        # ---- LUT ON: check if WORK_LUT_VA needs rebuild (ver changed) ----
        "ldr r0, [r5, #%d]" % S_LUT_VER,
        "ldr r1, [r5, #%d]" % S_APPLIED_VER,
        "cmp r0, r1", "beq work_ready",
        "str r0, [r5, #%d]" % S_APPLIED_VER,
        # Bump serial & mark both units dirty
        "ldr r0, [r5, #%d]" % S_SERIAL, "adds r0, #1", "str r0, [r5, #%d]" % S_SERIAL,
        "movs r0, #3", "str r0, [r5, #%d]" % S_DIRTY,
        # Compute src = FILMS_VA + S_FILM * 2916
        "ldr r0, [r5, #%d]" % S_FILM,
        "movw r1, #%d" % TABLE_BYTES, "mul r0, r1",
        *S.mm("r8", FILMS_VA), "add r8, r8, r0",     # r8 = src
        *S.mm("r9", WORK_LUT_VA),                    # r9 = dst
        "ldr r10, [r5, #%d]" % S_STRENGTH,           # r10 = k (1..10)
        "cmp r10, #10", "bne do_blend",
        # Fast path 100%: copy 729 words
        "movw r3, #729",
        "cp100:",
        "ldr r0, [r8], #4", "str r0, [r9], #4",
        "subs r3, #1", "bne cp100",
        "b work_ready",
        # Real-time 6-bit Y/Cr/Cb linear blend toward identity (NOVA lutc.c)
        "do_blend:",
        *S.mm("r11", ID_LUT_VA),
        "movs r12, #10", "sub r12, r12, r10",        # r12 = 10 - k
        "movw r3, #729",
        "bl_lp:",
        "ldr r0, [r11], #4",                         # id_w
        "ldr r1, [r8], #4",                          # src_w
        # Channel Y (bits 0..5)
        "and r2, r0, #0x3f", "mul r2, r12",
        "and r14, r1, #0x3f", "mla r2, r14, r10, r2",
        "adds r2, #5", "movw r14, #0xcccd", "mul r2, r14", "lsrs r2, r2, #19",
        "push {r2}",                                 # save out_y
        # Channel Cr (bits 16..21)
        "ubfx r2, r0, #16, #6", "mul r2, r12",
        "ubfx r14, r1, #16, #6", "mla r2, r14, r10, r2",
        "adds r2, #5", "movw r14, #0xcccd", "mul r2, r14", "lsrs r2, r2, #19",
        "lsls r2, r2, #16",
        "pop {r14}", "orr r2, r2, r14",
        "push {r2}",                                 # save out_y | (out_cr<<16)
        # Channel Cb (bits 22..27)
        "ubfx r2, r0, #22, #6", "mul r2, r12",
        "ubfx r14, r1, #22, #6", "mla r2, r14, r10, r2",
        "adds r2, #5", "movw r14, #0xcccd", "mul r2, r14", "lsrs r2, r2, #19",
        "lsls r2, r2, #22",
        "pop {r14}", "orr r2, r2, r14",
        "str r2, [r9], #4",
        "subs r3, #1", "bne bl_lp",
        "work_ready:",
        # Apply WORK_LUT_VA to active section (unit +0x00 untouched)
        "ldr r0, [r5, #%d]" % S_FMODE,
        "cmp r0, #1", "beq fl_7",
        "cmp r0, #2", "beq fl_5",
        "ldr r1, [r5, #%d]" % S_FILM,
        *S.mm("r2", sym["film_flags"]),
        "ldrb r0, [r2, r1]", "b fl_ok",
        "fl_7:", "movs r0, #7", "b fl_ok",
        "fl_5:", "movs r0, #5",
        "fl_ok:",
        *S.mm("r1", S_LAST_FLAGS), "str r0, [r5, r1]",
        "strh r0, [r4, #4]",
        "movs r0, #0", "strh r0, [r4, #6]",
        "movs r0, #7", "str r0, [r4, #8]",
        *S.mm("r1", WORK_LUT_VA),
        "add r0, r4, #0xc",
        "movw r2, #729",
        "ap_lp:",
        "ldr r3, [r1], #4", "str r3, [r0], #4",
        "subs r2, #1", "bne ap_lp",
        # Monotonic 8-byte signature at +0xB70
        "ldr r0, [r5, #%d]" % S_SERIAL,
        *S.mm("r1", 0x00FFFFFF), "and r2, r0, r1",
        *S.mm("r1", 0x4C000000), "orr r2, r2, r1",
        "str r2, [r4, #0xb70]",
        "lsrs r2, r0, #24",
        *S.mm("r1", 0x4C335800), "orr r2, r2, r1",
        "str r2, [r4, #0xb74]",
        # Mark this unit dirty so LUT OFF knows to restore stock
        "ldr r0, [r5, #%d]" % S_DIRTY, "orr r0, r0, r7", "str r0, [r5, #%d]" % S_DIRTY,
        "b lut_done",
        # ---- LUT OFF: restore stock if this unit was dirtied ----
        "lut_off:",
        "ldr r0, [r5, #%d]" % S_DIRTY,
        "tst r0, r7", "beq lut_done",
        "bic r0, r0, r7", "str r0, [r5, #%d]" % S_DIRTY,
        *S.mm("r1", SECTION_BYTES), "mul r1, r6",
        *S.mm("r2", STOCK_BUF_VA), "add r2, r2, r1",
        "mov r0, r4", "movw r3, #%d" % SECTION_WORDS,
        "rst_lp:",
        "ldr r1, [r2], #4", "str r1, [r0], #4",
        "subs r3, #1", "bne rst_lp",
        "lut_done:",
        "pop {r0-r11, pc}",
    ]
    return S.assemble(src, LUT_STUB_VA, "nova lut stub")


def build_key_stub() -> bytes:
    """Upstream MUTEKEY=2 hook at 0x04270C3E: original first, 2-page NOVA menu,
    instant redraw/erase, power-switch auto-close, IRQ-locked d-pad 0x0F mute."""
    src = [
        "push {r0-r6, lr}",
        f"bl #{KEY_TARGET:#x}",            # call original 0x0426FCE4 FIRST
        *S.mm("r3", STATE_VA),
        "ldr r0, [r3, #%d]" % S_MAGIC,
        *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "bne ks_done",
        "ldr r0, [r3, #%d]" % S_SCANS, "adds r0, #1", "str r0, [r3, #%d]" % S_SCANS,
        *S.mm("r4", KEY_STATE),
        "ldr r0, [r4]",                    # bank 0 held
        "ldr r6, [r3, #%d]" % S_PREV_KEY,
        "str r0, [r3, #%d]" % S_PREV_KEY,
        "ldr r2, [r4, #0xc]",              # bank 0 released (Playback 0x20)
        "ldr r5, [r3, #%d]" % S_PREV_PLAY,
        "str r2, [r3, #%d]" % S_PREV_PLAY,
        # ---- Playback toggle / exit ----
        "tst r2, #0x20", "beq play_ok",
        "tst r5, #0x20", "bne play_ok",
        "ldr r1, [r3, #%d]" % S_FLAGS,
        "eor r1, r1, #2",
        "str r1, [r3, #%d]" % S_FLAGS,
        "tst r1, #2", "bne play_ok",
        "tst r1, #1", "beq play_ok",
        "bic r1, r1, #1", "orr r1, r1, #4",
        "str r1, [r3, #%d]" % S_FLAGS,
        "ldr r5, [r3, #%d]" % S_CLOSE, "adds r5, #1", "str r5, [r3, #%d]" % S_CLOSE,
        *S.mm("r5", GUARD_VA), "movs r2, #0", "str r2, [r5]",
        f"bl #{ERASE_VA:#x}",
        "play_ok:",
        # ---- Power switch / mode dial safety while open ----
        "ldr r1, [r3, #%d]" % S_FLAGS,
        "tst r1, #1", "beq sw_ok",
        "ldr r2, [r4, #0x30]", "ldr r5, [r3, #%d]" % S_SW30,
        "cmp r2, r5", "beq sw_ok",
        "bic r1, r1, #5", "str r1, [r3, #%d]" % S_FLAGS,
        "ldr r2, [r3, #%d]" % S_CLOSE, "adds r2, #1", "str r2, [r3, #%d]" % S_CLOSE,
        *S.mm("r5", GUARD_VA), "movs r2, #0", "str r2, [r5]",
        f"bl #{ERASE_VA:#x}",
        "b ks_done",
        "sw_ok:",
        # ---- Rising edges r5 = raw & ~prev ----
        "bic r5, r0, r6",
        "ldr r1, [r3, #%d]" % S_FLAGS,
        "tst r1, #1", "bne is_open",
        # Closed: AF/AE (0x400) in playback opens menu
        "tst r5, #0x400", "beq chk_mute",
        "tst r1, #2", "beq chk_mute",
        "orr r1, r1, #1", "str r1, [r3, #%d]" % S_FLAGS,
        "ldr r2, [r4, #0x30]", "str r2, [r3, #%d]" % S_SW30,
        "ldr r2, [r3, #%d]" % S_OPEN, "adds r2, #1", "str r2, [r3, #%d]" % S_OPEN,
        f"bl #{REDRAW_VA:#x}",
        "b chk_mute",
        # ---- Menu open: AF/AE or MENU closes immediately from any page ----
        "is_open:",
        *S.mm("r2", 0x410),                # AF/AE(0x400) | MENU(0x10)
        "tst r5, r2", "bne do_close",
        "ldr r2, [r3, #%d]" % S_PAGE,
        "cmp r2, #0", "bne page1_keys",
        # ---- PAGE 0 (Main Menu: 5 rows) ----
        "tst r5, #0x4", "beq p0_down",     # Up
        "ldr r2, [r3, #%d]" % S_ROW, "subs r2, #1", "bge p0_row_ok", "movs r2, #4",
        "p0_row_ok:", "str r2, [r3, #%d]" % S_ROW, "b do_redraw",
        "p0_down:",
        "tst r5, #0x8", "beq p0_lr",       # Down
        "ldr r2, [r3, #%d]" % S_ROW, "adds r2, #1", "cmp r2, #5", "blo p0_row_ok",
        "movs r2, #0", "b p0_row_ok",
        "p0_lr:",
        "tst r5, #0x3", "beq chk_mute",    # Left(1) or Right(2)
        "ldr r2, [r3, #%d]" % S_ROW,
        "cmp r2, #0", "beq p0_lut",
        "cmp r2, #1", "beq p0_film",
        "cmp r2, #2", "beq p0_str",
        "cmp r2, #3", "beq p0_mode",
        "b do_close",                      # Row 4: EXIT MENU
        # Row 0: toggle LUT ON/OFF
        "p0_lut:",
        "ldr r2, [r3, #%d]" % S_LUT_ON, "eor r2, r2, #1", "str r2, [r3, #%d]" % S_LUT_ON,
        "b mark_lut_dirty",
        # Row 1: Right -> open Page 1 picker; Left -> prev film
        "p0_film:",
        "tst r5, #0x2", "beq p0_film_prev",
        "movs r2, #1", "str r2, [r3, #%d]" % S_PAGE,
        "b sync_scroll",
        "p0_film_prev:",
        "ldr r2, [r3, #%d]" % S_FILM, "subs r2, #1", "bge p0_fok", "movs r2, #23",
        "p0_fok:", "str r2, [r3, #%d]" % S_FILM,
        "movs r2, #1", "str r2, [r3, #%d]" % S_LUT_ON,
        "b mark_lut_dirty",
        # Row 2: Strength 1..10 (Left -1, Right +1)
        "p0_str:",
        "ldr r2, [r3, #%d]" % S_STRENGTH,
        "tst r5, #0x2", "bne p0_str_inc",
        "subs r2, #1", "cmp r2, #1", "bge p0_sok", "movs r2, #10", "b p0_sok",
        "p0_str_inc:",
        "adds r2, #1", "cmp r2, #10", "ble p0_sok", "movs r2, #1",
        "p0_sok:", "str r2, [r3, #%d]" % S_STRENGTH,
        "b mark_lut_dirty",
        # Row 3: Mode 0..2 (AUTO/FULL/CHROMA)
        "p0_mode:",
        "ldr r2, [r3, #%d]" % S_FMODE,
        "tst r5, #0x2", "bne p0_m_inc",
        "subs r2, #1", "bge p0_mok", "movs r2, #2", "b p0_mok",
        "p0_m_inc:",
        "adds r2, #1", "cmp r2, #3", "blo p0_mok", "movs r2, #0",
        "p0_mok:", "str r2, [r3, #%d]" % S_FMODE,
        "b mark_lut_dirty",
        # ---- PAGE 1 (24-Film Picker) ----
        "page1_keys:",
        "tst r5, #0x1", "beq p1_up",       # Left -> back to Page 0
        "movs r2, #0", "str r2, [r3, #%d]" % S_PAGE,
        "b do_redraw",
        "p1_up:",
        "tst r5, #0x4", "beq p1_down",
        "ldr r2, [r3, #%d]" % S_FILM, "subs r2, #1", "bge p1_set", "movs r2, #23",
        "b p1_set",
        "p1_down:",
        "tst r5, #0x8", "beq p1_pgdn",
        "ldr r2, [r3, #%d]" % S_FILM, "adds r2, #1", "cmp r2, #24", "blo p1_set",
        "movs r2, #0", "b p1_set",
        "p1_pgdn:",
        "tst r5, #0x2", "beq chk_mute",    # Right -> +5 fast page
        "ldr r2, [r3, #%d]" % S_FILM, "adds r2, #5", "cmp r2, #24", "blo p1_set",
        "subs r2, #24",
        "p1_set:",
        "str r2, [r3, #%d]" % S_FILM,
        "movs r2, #1", "str r2, [r3, #%d]" % S_LUT_ON,
        # Keep scroll window [S_SCROLL .. S_SCROLL+4] covering S_FILM
        "sync_scroll:",
        "ldr r2, [r3, #%d]" % S_FILM,
        "ldr r1, [r3, #%d]" % S_SCROLL,
        "cmp r2, r1", "bge sc_hi",
        "mov r1, r2", "b sc_save",
        "sc_hi:",
        "adds r5, r1, #4", "cmp r2, r5", "ble sc_save",
        "subs r1, r2, #4",
        "sc_save:",
        "str r1, [r3, #%d]" % S_SCROLL,
        # Mark LUT version & cfg_dirty
        "mark_lut_dirty:",
        "ldr r2, [r3, #%d]" % S_LUT_VER, "adds r2, #1", "str r2, [r3, #%d]" % S_LUT_VER,
        "ldr r1, [r3, #%d]" % S_FLAGS, "orr r1, r1, #8", "str r1, [r3, #%d]" % S_FLAGS,
        "do_redraw:",
        f"bl #{REDRAW_VA:#x}",
        "b chk_mute",
        # Close menu + wait_release + instant erase
        "do_close:",
        "ldr r1, [r3, #%d]" % S_FLAGS,
        "bic r1, r1, #1", "orr r1, r1, #4",
        "str r1, [r3, #%d]" % S_FLAGS,
        "ldr r2, [r3, #%d]" % S_CLOSE, "adds r2, #1", "str r2, [r3, #%d]" % S_CLOSE,
        *S.mm("r5", GUARD_VA), "movs r2, #0", "str r2, [r5]",
        f"bl #{ERASE_VA:#x}",
        # ---- MUTEKEY=2: IRQ-locked clear of d-pad 0x0F in ks[0..3] ----
        "chk_mute:",
        "ldr r1, [r3, #%d]" % S_FLAGS,
        "tst r1, #5", "beq ks_done",
        "tst r1, #1", "bne do_mute",
        "tst r0, #%d" % MUTE_MASK, "bne do_mute",
        "bic r1, r1, #4", "str r1, [r3, #%d]" % S_FLAGS,
        "b ks_done",
        "do_mute:",
        "mrs r5, cpsr",
        "cpsid i",
        "movs r1, #4",
        "mt_lp:",
        "ldr r2, [r4]", "bic r2, r2, #%d" % MUTE_MASK, "str r2, [r4], #4",
        "subs r1, #1", "bne mt_lp",
        "msr cpsr_c, r5",
        "ldr r2, [r3, #%d]" % S_MUTED, "adds r2, #1", "str r2, [r3, #%d]" % S_MUTED,
        "ks_done:",
        "pop {r0-r6, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, KEY_STUB_VA, "nova key stub"),
        KEY_STUB_VA, [KEY_TARGET, ERASE_VA, ERASE_VA, REDRAW_VA, REDRAW_VA, ERASE_VA])


def build_installer(new_key: int, new_fb: int, new_live: int, new_still: int) -> bytes:
    src = [
        "push {r4-r11, lr}",
        "sub sp, #0x20",
        # Restore stale old-plugin hooks if present
        *S.mm("r4", LIVE_HOOK), "ldr r0, [r4]",
        *S.mm("r1", LIVE_STALE), "cmp r0, r1", "bne r_still",
        *S.mm("r1", LIVE_ORIG), "str r1, [r4]",
        "r_still:",
        *S.mm("r4", STILL_HOOK), "ldr r0, [r4]",
        *S.mm("r1", STILL_STALE), "cmp r0, r1", "bne r_ui",
        *S.mm("r1", STILL_ORIG), "str r1, [r4]",
        "r_ui:",
        *S.mm("r4", UI_HOOK), "ldr r0, [r4]",
        *S.mm("r1", UI_STALE[0]), "cmp r0, r1", "beq r_ui_hit",
        *S.mm("r1", UI_STALE[1]), "cmp r0, r1", "bne r_ev",
        "r_ui_hit:", *S.mm("r1", UI_ORIG), "str r1, [r4]",
        "r_ev:",
        *S.mm("r4", EVENT_HOOK), "ldr r0, [r4]",
        *S.mm("r1", EVENT_STALE[0]), "cmp r0, r1", "beq r_ev_hit",
        *S.mm("r1", EVENT_STALE[1]), "cmp r0, r1", "bne st_chk",
        "r_ev_hit:", *S.mm("r1", EVENT_ORIG), "str r1, [r4]",
        # ---- State init on first boot load vs reload save ----
        "st_chk:",
        *S.mm("r5", STATE_VA),
        "ldr r0, [r5, #%d]" % S_MAGIC,
        *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "beq st_reload",
        # First boot: zero state, set defaults, try reading A:\G95CFG.BIN
        "str r1, [r5]",
        "add r4, r5, #4", "movs r0, #0", "movs r1, #%d" % (STATE_BYTES // 4 - 1),
        "z_lp:", "str r0, [r4], #4", "subs r1, #1", "bne z_lp",
        "movs r0, #2", "str r0, [r5, #%d]" % S_FLAGS,      # in_playback=1
        "movs r0, #10", "str r0, [r5, #%d]" % S_STRENGTH,  # default 100%
        "movs r0, #1", "str r0, [r5, #%d]" % S_LUT_VER,
        f"bl #{CFG_READ_VA:#x}",
        "cmp r0, #0", "beq st_ready",
        # Valid G95CFG.BIN in LOWBUF! Unpack packed word at LOWBUF+4
        *S.mm("r4", LOWBUF), "ldr r0, [r4, #4]",
        "and r1, r0, #1", "str r1, [r5, #%d]" % S_LUT_ON,
        "ubfx r1, r0, #8, #8", "cmp r1, #24", "bhs cf_f_skip",
        "str r1, [r5, #%d]" % S_FILM,
        "cf_f_skip:",
        "ubfx r1, r0, #16, #8", "cmp r1, #1", "blo cf_s_skip",
        "cmp r1, #10", "bhi cf_s_skip",
        "str r1, [r5, #%d]" % S_STRENGTH,
        "cf_s_skip:",
        "ubfx r1, r0, #24, #8", "cmp r1, #3", "bhs cf_m_skip",
        "str r1, [r5, #%d]" % S_FMODE,
        "cf_m_skip:",
        "movs r1, #1", "str r1, [r5, #%d]" % S_CFG_LOADED,
        "b st_ready",
        # Reload: if cfg_dirty (bit3), save A:\G95CFG.BIN safely in UI task!
        "st_reload:",
        "ldr r1, [r5, #%d]" % S_FLAGS,
        "tst r1, #8", "beq st_ready",
        "bic r1, r1, #8", "str r1, [r5, #%d]" % S_FLAGS,
        "ldr r0, [r5, #%d]" % S_LUT_ON,
        "ldr r1, [r5, #%d]" % S_FILM, "orr r0, r0, r1, lsl #8",
        "ldr r1, [r5, #%d]" % S_STRENGTH, "orr r0, r0, r1, lsl #16",
        "ldr r1, [r5, #%d]" % S_FMODE, "orr r0, r0, r1, lsl #24",
        *S.mm("r4", LOWBUF),
        *S.mm("r1", CFG_MAGIC), "str r1, [r4, #0]",
        "str r0, [r4, #4]",
        *S.mm("r1", CFG_XOR), "eor r0, r0, r1", "str r0, [r4, #8]",
        "movs r0, #1", "str r0, [r4, #12]",
        "mov r0, r4", "movs r1, #16", *S.mm("r2", PATH_CFG_VA),
        f"bl #{FS_WRITE_VA:#x}",
        "ldr r0, [r5, #%d]" % S_CFG_SAVED, "adds r0, #1", "str r0, [r5, #%d]" % S_CFG_SAVED,
        "st_ready:",
        # Bump serial on every load
        "ldr r0, [r5, #%d]" % S_SERIAL, "adds r0, #1", "str r0, [r5, #%d]" % S_SERIAL,
        # ---- Install 4 hooks (fail-closed: only patch orig or our own word) ----
        # 1. Key hook 0x840F0C3E
        *S.mm("r4", KEY_SITE), "ldr r8, [r4]", "str r8, [r5, #%d]" % S_KEY_SITE,
        "movs r7, #0",
        *S.mm("r1", KEY_ORIG), "cmp r8, r1", "bne hk_key_done",
        *S.mm("r1", new_key), "str r1, [r4]", "movs r7, #1",
        "hk_key_done:", "str r7, [r5, #%d]" % S_KEY_INST,
        # 2. Display swap funnel 0x848DE420
        *S.mm("r4", FUNNEL_SITE), "ldr r8, [r4]", "str r8, [r5, #%d]" % S_FB_SITE,
        "movs r7, #0",
        *S.mm("r1", FUNNEL_ORIG), "cmp r8, r1", "bne hk_fb_done",
        *S.mm("r1", new_fb), "str r1, [r4]", "movs r7, #1",
        "hk_fb_done:", "str r7, [r5, #%d]" % S_FB_INST,
        # 3. Live LUT hook 0x8405C506 (BL)
        *S.mm("r4", LIVE_HOOK), "ldr r8, [r4]", "str r8, [r5, #%d]" % S_LIVE_SITE,
        "movs r7, #0",
        *S.mm("r1", LIVE_ORIG), "cmp r8, r1", "bne hk_live_done",
        *S.mm("r1", new_live), "str r1, [r4]", "movs r7, #1",
        "hk_live_done:", "str r7, [r5, #%d]" % S_LIVE_INST,
        # 4. Still LUT hook 0x8405C99E (tail b.w)
        *S.mm("r4", STILL_HOOK), "ldr r8, [r4]", "str r8, [r5, #%d]" % S_STILL_SITE,
        "movs r7, #0",
        *S.mm("r1", STILL_ORIG), "cmp r8, r1", "bne hk_still_done",
        *S.mm("r1", new_still), "str r1, [r4]", "movs r7, #1",
        "hk_still_done:", "str r7, [r5, #%d]" % S_STILL_INST,
        # Write diagnostic state log A:\G95MENU.BIN + sync caches
        *S.mm("r4", LOWBUF), "mov r6, r5", "mov r7, r4",
        "movs r0, #%d" % (STATE_BYTES // 4),
        "cp_st:", "ldr r1, [r6], #4", "str r1, [r7], #4", "subs r0, #1", "bne cp_st",
        "mov r0, r4", "movs r1, #%d" % STATE_BYTES, *S.mm("r2", PATH_LOG_VA),
        f"bl #{FS_WRITE_VA:#x}",
        f"bl #{SYNC_VA:#x}",
        "add sp, #0x20",
        "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, INST_VA, "nova installer"),
        INST_VA, [CFG_READ_VA, FS_WRITE_VA, FS_WRITE_VA, SYNC_VA])


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    assert PLUGIN_LOAD + PLUGIN_SIZE <= WORK_LUT_VA
    assert WORK_LUT_VA + TABLE_BYTES <= STOCK_BUF_VA
    assert STOCK_BUF_VA + 2 * SECTION_BYTES <= 0x847F0000
    assert STATE_VA + STATE_BYTES <= GUARD_VA

    new_key = struct.unpack("<I", S.assemble([f"bl #{KEY_STUB_VA:#x}"], KEY_SITE, "key bl"))[0]
    new_fb = struct.unpack("<I", S.assemble([f"b.w #{TRAMP_VA:#x}"], FUNNEL_SITE, "fb bw"))[0]
    new_live = struct.unpack("<I", S.assemble([f"bl #{LIVE_TRAMP_VA:#x}"], LIVE_HOOK, "live bl"))[0]
    new_still = struct.unpack("<I", S.assemble([f"b.w #{STILL_TRAMP_VA:#x}"], STILL_HOOK, "still bw"))[0]

    font = build_font()
    data_sec, sym = build_data_section()
    inst = build_installer(new_key, new_fb, new_live, new_still)
    fsw = build_fs_write()
    cfgr = build_cfg_read()
    sync = build_sync()
    hlp = build_helper()
    tramp = build_tramp()
    swap = build_swap()
    text = build_text()
    draw = build_draw(sym)
    redraw = build_redraw_now()
    erase = build_erase_now()
    live_t = build_lut_tramp(LIVE_TRAMP_VA, "live tramp")
    still_t = build_lut_tramp(STILL_TRAMP_VA, "still tramp")
    lut_st = build_lut_stub(sym)
    key_st = build_key_stub()

    parts = [
        ("installer", inst, INST_OFF, INST_MAX),
        ("fs_write", fsw, FS_WRITE_OFF, FS_WRITE_MAX),
        ("cfg_read", cfgr, CFG_READ_OFF, CFG_READ_MAX),
        ("sync", sync, SYNC_OFF, SYNC_MAX),
        ("helper", hlp, HELPER_OFF, HELPER_MAX),
        ("tramp", tramp, TRAMP_OFF, TRAMP_MAX),
        ("swap", swap, SWAP_OFF, SWAP_MAX),
        ("text", text, TEXT_OFF, TEXT_MAX),
        ("draw", draw, DRAW_OFF, DRAW_MAX),
        ("redraw", redraw, REDRAW_OFF, REDRAW_MAX),
        ("erase", erase, ERASE_OFF, ERASE_MAX),
        ("live_tramp", live_t, LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", still_t, STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub", lut_st, LUT_STUB_OFF, LUT_STUB_MAX),
        ("key_stub", key_st, KEY_STUB_OFF, KEY_STUB_MAX),
        ("font", font, FONT_OFF, FONT_MAX),
        ("data", data_sec, DATA_OFF, DATA_MAX),
    ]
    budget = {}
    blob = bytearray(PLUGIN_SIZE)
    for name, code, off, maxn in parts:
        assert len(code) <= maxn, (name, len(code), maxn)
        blob[off:off + len(code)] = code
        budget[name] = {"off": hex(off), "len": len(code), "max": maxn, "free": maxn - len(code)}

    blob[PATHS_OFF:PATHS_OFF + len(PATH_LOG)] = PATH_LOG
    blob[PATHS_OFF + 0x18:PATHS_OFF + 0x18 + len(PATH_CFG)] = PATH_CFG

    # Embed packed identity LUT + 24 Fuji film LUTs
    id_packed = LSEL.pack_logical(COMP.identity())
    assert len(id_packed) == TABLE_BYTES
    blob[ID_LUT_OFF:ID_LUT_OFF + TABLE_BYTES] = id_packed

    recs = LSEL.load_pack(NOVALUTS)
    film_meta = []
    for i, (label, idx, fl) in enumerate(FILMS):
        packed = LSEL.pack_logical(recs[idx][2])
        assert len(packed) == TABLE_BYTES
        off = FILMS_OFF + i * TABLE_BYTES
        blob[off:off + TABLE_BYTES] = packed
        film_meta.append({
            "slot": i, "label": label, "nova_index": idx, "nova_name": recs[idx][0],
            "default_flags": fl, "va": hex(PLUGIN_LOAD + off),
            "crc32": f"{zlib.crc32(packed) & 0xFFFFFFFF:08x}",
        })

    # G95P header (32 B)
    struct.pack_into("<4sIIIIIII", blob, 0,
                     b"G95P", 0x00200001, PLUGIN_SIZE, 0x20, PLUGIN_LOAD, 0, 1, 1)
    crc = zlib.crc32(blob) & 0xFFFFFFFF
    struct.pack_into("<I", blob, 0x14, crc)

    with open(OUT, "wb") as f:
        f.write(blob)
    sha = hashlib.sha256(blob).hexdigest()

    rep = {
        "plugin": OUT,
        "size": PLUGIN_SIZE,
        "sha256": sha,
        "crc32": f"{crc:08x}",
        "hooks": {
            "key": {"site": hex(KEY_SITE), "orig": hex(KEY_ORIG), "new": hex(new_key), "stub": hex(KEY_STUB_VA)},
            "funnel": {"site": hex(FUNNEL_SITE), "orig": hex(FUNNEL_ORIG), "new": hex(new_fb), "tramp": hex(TRAMP_VA)},
            "live": {"site": hex(LIVE_HOOK), "orig": hex(LIVE_ORIG), "new": hex(new_live), "tramp": hex(LIVE_TRAMP_VA)},
            "still": {"site": hex(STILL_HOOK), "orig": hex(STILL_ORIG), "new": hex(new_still), "tramp": hex(STILL_TRAMP_VA)},
        },
        "window": {
            "load": hex(PLUGIN_LOAD), "file_end": hex(PLUGIN_LOAD + PLUGIN_SIZE),
            "work_lut": hex(WORK_LUT_VA), "stock_buf": hex(STOCK_BUF_VA),
            "ram_end": hex(STOCK_BUF_VA + 2 * SECTION_BYTES), "limit": "0x847f0000",
        },
        "budget": budget,
        "films": film_meta,
    }
    with open(REPORT, "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=2)
    print(f"BUILT NOVA v1: {OUT} ({PLUGIN_SIZE} B) sha256={sha}")
    for k, v in budget.items():
        print(f"  {k:<12}: {v['len']:4d} / {v['max']:4d} B (free {v['free']})")


if __name__ == "__main__":
    main()
