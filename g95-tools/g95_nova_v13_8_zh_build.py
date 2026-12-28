#!/usr/bin/env python3
"""G95 NOVA v13.8-zh — Scheme 1: Per-LUT Independent Fine-Tune Recipes (`A:\\G95REC.BIN`) + 7 Polished HSL Presets.

Strictly non-overwriting over v13.7-zh (`15b84277`), v13.6-zh (`0b8d163c`), and locked v13.1-zh (`482445da`, Rule 13).
Built directly on v13.7-zh's hardware-proven foundations:
  - `[0x06393CD0] |= 0x40` stays PERMANENTLY BANNED (clean live view + clean JPGs proven on P1104638/39/40!).
  - Keeps `GYP1 v3` signed 3-axis gyro probe (~18.3 s) and `DBG1 v3` lower-pad snapshot untouched.

What's new in v13.8-zh (Scheme 1):
  1. 25 independent recipe slots (`REC_TAB[25][5]` inside `STATE_VA+0x220`, zero overlap with `S_FT_*` or `ID_LUT_VA`):
     - Slot `0`    = Stock / LUT OFF
     - Slots `1..24` = Film LUT 1..24
     - Each slot stores its own `(cont, hi, shad, sat, hsl)` (default `(3, 3, 3, 3, 0)` = neutral stock!).
  2. Automatic, zero-config persistence in `A:\\G95REC.BIN` (`144 B`, magic `RCP1`, ver `1`, IEEE CRC-32):
     - Leaves `G95CFG.BIN` (`120 B`) 100% untouched for clean backwards/rollback compatibility!
     - Single `LOWBUF` (`0x0639A140`, `< 0x10000000`) read/write chunk (`144 <= 328 B`).
     - Lazy-loaded on first idle tick (`REC_STATE == 0 && card_present == 1 && NVF2`).
     - Debounced silent save (`200 ms`) ONLY when user edits a recipe and NOT in recording / Peek sandbox.
     - `DISP` Peek sandbox previews each LUT's own recipe live without overwriting or dirtying `REC_TAB`!
     - Reset All resets all 25 recipe slots to neutral `(3,3,3,3,0)` and saves cleanly.
  3. 7 polished 8-channel HSL presets (`HSL_TAB_VA`, carved from `RESERVE`, keeping `FILM_TAB` intact):
     - `0 原厂色彩` / `1 暖肤柔青` / `2 复古青橙` (boosted!) / `3 鲜翠风光` (boosted!)
     - `4 浓暖日落` (exact v13.7 hardware-proven preset!) / `5 清冷电影` (boosted!)
     - `6 金橙翠绿` (NEW: warm golden-orange sunset + lush green trees/grass!)
  4. Clear UX labels (`NOVA V13.8`, `每款LUT独立记忆`, `7套8通道分色预设`, `含金橙翠绿与浓日落`).
  5. `STATE_MAGIC = b"N13M"` forces clean cold reload over `N13L`.
"""
from __future__ import annotations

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
import g95_nova_v8_2_zh_build as V82                              # noqa: E402
import g95_nova_v12_0_zh_build as V120                            # noqa: E402
import g95_nova_v12_3_zh_build as V123                            # noqa: E402
import g95_nova_v13_0_zh_build as V130                            # noqa: E402
import g95_nova_v13_0_2_zh_build as V1302                         # noqa: E402
import g95_nova_v13_1_zh_build as V131                            # noqa: E402
import g95_nova_v13_2_zh_build as V132                            # noqa: E402
import g95_nova_v13_3_zh_build as V133                            # noqa: E402
import g95_nova_v13_4_zh_build as V134                            # noqa: E402
import g95_nova_v13_5_zh_build as V135                            # noqa: E402
import g95_nova_v13_6_zh_build as V136                            # noqa: E402
import g95_nova_v13_7_zh_build as V137                            # noqa: E402
from g95_nova_v13_7_zh_build import *                             # noqa: F401,F403,E402

OUT_DIR  = os.path.join(BASE, "artifacts/plugins/nova_v13_8_zh")
OUT      = os.path.join(OUT_DIR, "G95LDR.BIN")
OUT_FONT = os.path.join(OUT_DIR, "G95FONT.BIN")

STATE_MAGIC = int.from_bytes(b"N13M", "little")                   # clean cold reload over N13L

# ---- 7 Polished 8-Channel HSL Presets (bands 0..7) ----
# Band order matches v13.7 hardware proof on P1104639 (浓暖日落):
#   0=Red, 1=Orange/Yellow, 2=Yellow-Green, 3=Green, 4=Cyan, 5=Blue, 6=Purple, 7=Magenta
HSL_COUNT = 7
HSL_PRESETS = [
    ([0, 0, 0, 0, 0, 0, 0, 0],             [0, 0, 0, 0, 0, 0, 0, 0]),             # 0 原厂色彩
    ([-6, 18, -10, -14, -18, -12, -8, -6], [0, 8, -4, -6, -8, -6, 0, 0]),         # 1 暖肤柔青 (Portra)
    ([38, 45, -18, -32, 32, 28, -20, -15], [10, 12, -10, -14, -10, -12, 4, 6]),   # 2 复古青橙 (boosted!)
    ([24, 18, 28, 42, 22, 36, 14, 10],     [0, 2, 4, -4, -2, -4, 0, 0]),          # 3 鲜翠风光 (Velvia+)
    ([55, 50, 45, -25, -45, -50, 15, 25],  [14, 16, 18, -12, -16, -18, 8, 12]),   # 4 浓暖日落 (v13.7 HW proven!)
    ([-22, -16, -24, -14, 24, 34, 10, -12],[-4, -2, -6, -6, -8, -8, -2, -4]),     # 5 清冷电影 (Fuji Cool+)
    ([50, 46, 22, 38, -20, -30, 8, 16],    [12, 14, 6, -4, -8, -10, 4, 8]),       # 6 金橙翠绿 (Sunset + Green!)
]
assert len(HSL_PRESETS) == HSL_COUNT

# ---- Per-LUT Recipe RAM BSS (STATE_VA + 0x220..0x2BF = 0x847C0F20..0x847C0FBF, 160 B) ----
REC_SLOTS      = 25                                               # 0=stock/OFF, 1..24=LUT 1..24
REC_BYTES      = 5                                                # cont, hi, shad, sat, hsl
REC_FILE_SZ    = 144                                              # 16B hdr + 125B data + 3B pad + 4B crc32 = 148? Wait: exact 144 B!
# Exact 144 B layout:
#   +0x00: b"RCP1" (4 B)
#   +0x04: u32 ver = 1 (4 B)
#   +0x08: u32 n_slots = 25 (4 B)
#   +0x0C: u32 rec_bytes = 5 (4 B)
#   +0x10..+0x8C: REC_TAB[25][5] (125 B -> ends 0x8D) + 3 B pad -> ends 0x90? Wait: 0x8D+3=0x90 (144) leaving NO room for crc32!
#   Make it 148 B (0x94) -> still well under LOWBUF safe limit (328 B)!
REC_FILE_SZ    = 148                                              # 0x94 B (<= 0x148 B single LOWBUF chunk!)
REC_CRC_OFF    = 144                                              # u32 IEEE CRC-32 of [0..144)
REC_MAGIC      = int.from_bytes(b"RCP1", "little")
REC_INIT_MAGIC = int.from_bytes(b"RC1M", "little")
REC_VER        = 1
REC_WAIT_TICKS = 4                                                # 4 x 50 ms = 200 ms debounce
PATH_REC       = b"A:\\G95REC.BIN\x00"

REC_BSS_OFF    = 0x220
REC_BSS_VA     = STATE_VA + REC_BSS_OFF                           # 0x847C0F20..0x847C0FBF (160 B)
REC_BSS_SZ     = 0xA0
assert STATE_VA + S_FT_HSL_B < REC_BSS_VA and REC_BSS_VA + REC_BSS_SZ < ID_LUT_VA

# Offsets inside REC_BSS_VA
RC_MAGIC       = 0x00   # u32 b"RC1M"
RC_LOADED      = 0x04   # u8 (0=not yet loaded from SD, 1=ready)
RC_DIRTY       = 0x05   # u8 (0=clean, 1=needs write)
RC_LAST_SLOT   = 0x06   # u8 (0..24, 0xFF=force reload)
RC_WAIT        = 0x07   # u8 debounce counter
RC_SAVE_CNT    = 0x08   # u32 telemetry
RC_LOAD_OK     = 0x0C   # u32 (1 if valid RCP1 read from SD)
RC_LAST_ERR    = 0x10   # u32
RC_TAB         = 0x18   # 25 * 5 = 125 B (0x18..0x95 <= 0xA0)
assert RC_TAB + REC_SLOTS * REC_BYTES <= REC_BSS_SZ

# ---- Carve v13.8 tables & code out of RESERVE (0xD538..0xEE70 = 6,456 B free!) ----
HSL_TAB_OFF    = V137.RESERVE_OFF                                 # 0xD538
HSL_TAB_MAX    = 0x0080                                           # 128 B (ms[7][8]=56B @ +0x00, mh[7][8]=56B @ +0x38)
HSL_TAB_VA     = PLUGIN_LOAD + HSL_TAB_OFF
HSL_MH_OFF     = HSL_COUNT * 8                                    # 56 (0x38)

REC_PATH_OFF   = HSL_TAB_OFF + HSL_TAB_MAX                        # 0xD5B8
REC_PATH_MAX   = 0x0018                                           # 24 B
REC_PATH_VA    = PLUGIN_LOAD + REC_PATH_OFF

REC_SYNC_OFF   = REC_PATH_OFF + REC_PATH_MAX                      # 0xD5D0
REC_SYNC_MAX   = 0x0100                                           # 256 B
REC_SYNC_VA    = PLUGIN_LOAD + REC_SYNC_OFF

REC_SAVE_OFF   = REC_SYNC_OFF + REC_SYNC_MAX                      # 0xD6D0
REC_SAVE_MAX   = 0x0100                                           # 256 B
REC_SAVE_VA    = PLUGIN_LOAD + REC_SAVE_OFF

REC_RESET_OFF  = REC_SAVE_OFF + REC_SAVE_MAX                      # 0xD7D0
REC_RESET_MAX  = 0x00C0                                           # 192 B
REC_RESET_VA   = PLUGIN_LOAD + REC_RESET_OFF

REC_IO_OFF     = REC_RESET_OFF + REC_RESET_MAX                    # 0xD890
REC_IO_MAX     = 0x0380                                           # 896 B
REC_IO_VA      = PLUGIN_LOAD + REC_IO_OFF

RESERVE_OFF    = REC_IO_OFF + REC_IO_MAX                          # 0xDC10
RESERVE_MAX    = FILMS_OFF - RESERVE_OFF                          # 4,704 B still free!
assert RESERVE_OFF <= FILMS_OFF

V138_STRINGS: dict[str, str] = {
    **V137.V137_STRINGS,
    "about_v": "NOVA V13.8",
    "ht4_0":   "NOVA V13.8",
    "hf5_0":   "每款LUT独立记忆",
    "hf5_1":   "反差高光阴影曲线",
    "hf5_2":   "饱和与7套分色预设",
    "hft0_2":  "随当前LUT独立记忆",
    "hft1_2":  "随当前LUT独立记忆",
    "hft2_2":  "随当前LUT独立记忆",
    "hft3_2":  "随当前LUT独立记忆",
    "hft4_0":  "7套8通道分色预设",
    "hft4_1":  "随当前LUT独立记忆",
    "hft4_2":  "含金橙翠绿与浓日落",
    "hsl_6":   "金橙翠绿",
}
V137_STRINGS = V138_STRINGS
V136_STRINGS = V138_STRINGS
V135_STRINGS = V138_STRINGS
V134_STRINGS = V138_STRINGS
V133_STRINGS = V138_STRINGS
V132_STRINGS = V138_STRINGS
V130_STRINGS = V138_STRINGS
V120_STRINGS = V138_STRINGS

FONT_SLOT_BYTES = FONT_VA = FONT_TAG_VA = FONT_BYTES = FONT_NGLYPHS = FONT_GLYPHS_OFF = FONT_CRC32 = FONT_FILE_BYTES = 0


def _exec_with_v138(fn):
    src_text = inspect.getsource(fn)
    ns = dict(globals())
    exec(src_text, ns)
    return ns[fn.__name__]


def _pack_hsl_tab() -> bytes:
    """Pack 7x8 sat% (`+0x00`) + 7x8 hue (`+0x38`) signed i8 table (112 B, padded to 128 B)."""
    buf = bytearray(HSL_TAB_MAX)
    for p_i, (ms, mh) in enumerate(HSL_PRESETS):
        for b in range(8):
            struct.pack_into("<b", buf, p_i * 8 + b, ms[b])
            struct.pack_into("<b", buf, HSL_MH_OFF + p_i * 8 + b, mh[b])
    return bytes(buf)


def build_v138_strings_and_font():
    """Extend v13.3 Font v2 string builder: `hsl_0..6` (7 items) + `cnt7_ptrs` row 12."""
    src = inspect.getsource(V133.build_v133_strings_and_font)
    old_h = 'add_ptrs("hsl_ptrs", [f"hsl_{i}" for i in range(6)])'
    new_h = 'add_ptrs("hsl_ptrs", [f"hsl_{i}" for i in range(7)])'
    old_r = '(sym["ft4"], sym["hsl_ptrs"],  sym["cnt6_ptrs"],  6,           S_FT_HSL_B,    8),'
    new_r = '(sym["ft4"], sym["hsl_ptrs"],  sym["cnt7_ptrs"],  7,           S_FT_HSL_B,    8),'
    assert old_h in src and old_r in src, "Missing hsl_ptrs / row 12 anchor in V133"
    src = src.replace(old_h, new_h, 1).replace(old_r, new_r, 1)
    ns = dict(globals())
    exec(src, ns)
    return ns["build_v133_strings_and_font"]()


def build_film_apply_v138() -> bytes:
    """`film_apply_v137` (0x06393CD0 BANNED!) extended to 7 HSL presets read from `HSL_TAB_VA`."""
    src = inspect.getsource(V134.build_film_apply_v134)
    old_pre = (
        '        # ---- PART 0: One-time pre-edit live RAM snapshot into DBG_BSS_VA ----\n'
        '        *S.mm("r0", DBG_BSS_VA),'
    )
    new_pre = (
        '        *S.mm("r0", FONT_TAG_VA), "ldr r0, [r0]", *S.mm("r1", FONT_TAG_MAGIC), "cmp r0, r1", "bne fa_snap_done",\n'
        '        *S.mm("r0", DBG_BSS_VA),\n'
        '        "ldr r1, [r0, #%d]" % DB_INIT_OFF, *S.mm("r2", DB_INIT_MAGIC), "cmp r1, r2", "beq fa_db_ok",\n'
        '        "movs r1, #0", "movs r3, #16", "mov r4, r0",\n'
        '        "fa_zb:", "str r1, [r4], #4", "subs r3, #1", "bne fa_zb",\n'
        '        "str r2, [r0, #%d]" % DB_INIT_OFF,\n'
        '        "fa_db_ok:",'
    )
    old_post = (
        '        # Record dirty_post & arm debounced A:\\G95DBG.BIN dump\n'
        '        *S.mm("r0", DBG_BSS_VA),'
    )
    new_post = (
        '        *S.mm("r0", FONT_TAG_VA), "ldr r0, [r0]", *S.mm("r1", FONT_TAG_MAGIC), "cmp r0, r1", "bne fa_done_ret",\n'
        '        *S.mm("r0", DBG_BSS_VA),'
    )
    old_ret = '        "add sp, #0x24", "pop {r0-r11, pc}",'
    new_ret = '        "fa_done_ret:",\n        "add sp, #0x24", "pop {r0-r11, pc}",'
    old_hsl = (
        '        "cmp r0, #5", "bhi fa_tone",\n'
        '        "lsls r0, r0, #3",\n'
        '        "add r1, r10, #%d" % FT_MS_OFF, "add r8, r1, r0",\n'
        '        "add r1, r10, #%d" % FT_MH_OFF, "add r9, r1, r0",'
    )
    new_hsl = (
        f'        "cmp r0, #{HSL_COUNT - 1}", "bhi fa_tone",\n'
        '        "lsls r0, r0, #3",\n'
        f'        *S.mm("r1", {HSL_TAB_VA:#x}), "add r8, r1, r0",\n'
        f'        *S.mm("r1", {HSL_TAB_VA + HSL_MH_OFF:#x}), "add r9, r1, r0",'
    )
    assert old_pre in src and old_post in src and old_ret in src and old_hsl in src
    assert "orr r1, r1, #0x40" not in src, "PS_DIRTY_SET |= 0x40 MUST NOT appear!"
    src = (src
           .replace(old_pre, new_pre, 1)
           .replace(old_post, new_post, 1)
           .replace(old_ret, new_ret, 1)
           .replace(old_hsl, new_hsl, 1))
    ns = dict(globals())
    exec(src, ns)
    return ns["build_film_apply_v134"]()


def _rec_init_asm(prefix: str) -> list[str]:
    """Ensure `REC_BSS_VA` is lazy-initialized to neutral `(3,3,3,3,0)` for all 25 slots. Clobbers r0-r3, r4=REC_BSS_VA."""
    return [
        *S.mm("r4", REC_BSS_VA),
        f"ldr r0, [r4, #{RC_MAGIC}]",
        *S.mm("r1", REC_INIT_MAGIC),
        "cmp r0, r1", f"beq {prefix}_ok",
        "movs r0, #0", "movs r2, #40", "mov r3, r4",              # 40 x 4 = 160 B zeroed
        f"{prefix}_z:", "str r0, [r3], #4", "subs r2, #1", f"bne {prefix}_z",
        f"str r1, [r4, #{RC_MAGIC}]",
        f"movs r0, #0xFF", f"strb r0, [r4, #{RC_LAST_SLOT}]",
        f"add r3, r4, #{RC_TAB}",
        f"movs r2, #{REC_SLOTS}",
        f"{prefix}_n:",
        "movs r0, #3",
        "strb r0, [r3, #0]", "strb r0, [r3, #1]", "strb r0, [r3, #2]", "strb r0, [r3, #3]",
        "movs r0, #0", "strb r0, [r3, #4]",
        "adds r3, #5", "subs r2, #1", f"bne {prefix}_n",
        f"{prefix}_ok:",
    ]


def _rec_slot_asm() -> list[str]:
    """Compute `r0 = active_slot` (`0` if `S_LUT_ON == 0` else `1 + min(S_FILM, 23)`). Uses r11=STATE_VA; clobbers r0, r1."""
    return [
        f"ldr r0, [r11, #{V2.S_LUT_ON}]",
        "cmp r0, #0", "beq rs_s0",
        f"ldr r0, [r11, #{V2.S_FILM}]",
        "cmp r0, #23", "bls rs_s1", "movs r0, #0",
        "rs_s1:", "adds r0, r0, #1", "b rs_sd",
        "rs_s0:", "movs r0, #0",
        "rs_sd:",
    ]


def build_rec_sync_v138() -> bytes:
    """Sync active LUT's saved recipe into `S_FT_*` and call `film_apply_v138` ONLY when `active_slot != RC_LAST_SLOT`.
    Safe inside menu, `DISP` Peek preview, and closed-menu idle tick; NEVER mutates `REC_TAB` or marks dirty!
    Preserves `{r0-r11, lr}` (AAPCS 8-byte aligned).
    """
    src = [
        "push {r0-r11, lr}",
        *S.mm("r11", STATE_VA),
        *_rec_init_asm("rsy"),
        *_rec_slot_asm(),                                         # r0 = 0..24
        f"ldrb r1, [r4, #{RC_LAST_SLOT}]",
        "cmp r0, r1", "beq rsy_ret",
        f"strb r0, [r4, #{RC_LAST_SLOT}]",
        "movs r1, #5", "mul r0, r1",
        f"add r2, r4, #{RC_TAB}", "add r2, r2, r0",
        "ldrb r0, [r2, #0]", f"strb r0, [r11, #{S_FT_CONT_B}]",
        "ldrb r0, [r2, #1]", f"strb r0, [r11, #{S_FT_HI_B}]",
        "ldrb r0, [r2, #2]", f"strb r0, [r11, #{S_FT_SHAD_B}]",
        "ldrb r0, [r2, #3]", f"strb r0, [r11, #{S_FT_SAT_B}]",
        "ldrb r0, [r2, #4]", f"strb r0, [r11, #{S_FT_HSL_B}]",
        f"bl #{FILM_APPLY_VA:#x}",
        "rsy_ret:",
        "pop {r0-r11, pc}",
    ]
    code = S.fix_external_bls(S.assemble(src, REC_SYNC_VA, "rec_sync_v138"), REC_SYNC_VA, [FILM_APPLY_VA])
    assert len(code) <= REC_SYNC_MAX, (len(code), REC_SYNC_MAX)
    return code


def build_rec_save_v138() -> bytes:
    """Called on Sub-Picker 8..12 edit (`ksp_a3`): stores current `S_FT_*` into `REC_TAB[active_slot]`,
    marks `RC_DIRTY=1`, `RC_LOADED=1`, `RC_WAIT=0`, `RC_LAST_SLOT=active_slot` (skipped if `S_PEEK_B != 0`),
    then calls `film_apply_v138`! Preserves `{r0-r11, lr}`.
    """
    src = [
        "push {r0-r11, lr}",
        *S.mm("r11", STATE_VA),
        *_rec_init_asm("rsv"),
        f"ldrb r0, [r11, #{S_PEEK_B}]",
        "cmp r0, #0", "bne rsv_app",                              # Peek sandbox never saves!
        *_rec_slot_asm(),                                         # r0 = 0..24
        f"strb r0, [r4, #{RC_LAST_SLOT}]",
        "movs r1, #5", "mul r0, r1",
        f"add r2, r4, #{RC_TAB}", "add r2, r2, r0",
        f"ldrb r0, [r11, #{S_FT_CONT_B}]", "strb r0, [r2, #0]",
        f"ldrb r0, [r11, #{S_FT_HI_B}]",   "strb r0, [r2, #1]",
        f"ldrb r0, [r11, #{S_FT_SHAD_B}]", "strb r0, [r2, #2]",
        f"ldrb r0, [r11, #{S_FT_SAT_B}]",  "strb r0, [r2, #3]",
        f"ldrb r0, [r11, #{S_FT_HSL_B}]",  "strb r0, [r2, #4]",
        "movs r0, #1",
        f"strb r0, [r4, #{RC_LOADED}]",
        f"strb r0, [r4, #{RC_DIRTY}]",
        "movs r0, #0",
        f"strb r0, [r4, #{RC_WAIT}]",
        "rsv_app:",
        f"bl #{FILM_APPLY_VA:#x}",
        "pop {r0-r11, pc}",
    ]
    code = S.fix_external_bls(S.assemble(src, REC_SAVE_VA, "rec_save_v138"), REC_SAVE_VA, [FILM_APPLY_VA])
    assert len(code) <= REC_SAVE_MAX, (len(code), REC_SAVE_MAX)
    return code


def build_rec_reset_v138() -> bytes:
    """Called on Reset All (`kt_rst`): resets ALL 25 recipe slots to neutral `(3,3,3,3,0)`,
    marks `RC_LOADED=1`, `RC_DIRTY=1`, `RC_WAIT=0`, `RC_LAST_SLOT=0`, applies `film_apply_v138`!
    Preserves `{r0-r11, lr}`.
    """
    src = [
        "push {r0-r11, lr}",
        *S.mm("r11", STATE_VA),
        *_rec_init_asm("rrs"),
        f"add r3, r4, #{RC_TAB}",
        f"movs r2, #{REC_SLOTS}",
        "rrs_lp:",
        "movs r0, #3",
        "strb r0, [r3, #0]", "strb r0, [r3, #1]", "strb r0, [r3, #2]", "strb r0, [r3, #3]",
        "movs r0, #0", "strb r0, [r3, #4]",
        "adds r3, #5", "subs r2, #1", "bne rrs_lp",
        "movs r0, #1",
        f"strb r0, [r4, #{RC_LOADED}]",
        f"strb r0, [r4, #{RC_DIRTY}]",
        "movs r0, #0",
        f"strb r0, [r4, #{RC_WAIT}]",
        "movs r0, #0xFF",
        f"strb r0, [r4, #{RC_LAST_SLOT}]",
        f"bl #{FILM_APPLY_VA:#x}",
        "pop {r0-r11, pc}",
    ]
    code = S.fix_external_bls(S.assemble(src, REC_RESET_VA, "rec_reset_v138"), REC_RESET_VA, [FILM_APPLY_VA])
    assert len(code) <= REC_RESET_MAX, (len(code), REC_RESET_MAX)
    return code


def build_rec_io_v138() -> bytes:
    """Idle-only SD loader/saver for `A:\\G95REC.BIN` (`148 B`, single `LOWBUF` chunk `< 0x10000000`).
    Called from `bg_task_v138` ONLY when `gyro_tick_v137` returns `50` (idle).
    - First call (`RC_LOADED == 0`): reads `A:\\G95REC.BIN`, verifies `RCP1` + ver `1` + IEEE CRC-32,
      clamps each byte (`0..6`), copies into `REC_TAB`, sets `RC_LAST_SLOT = 0xFF` & `RC_LOADED = 1`.
    - Dirty call (`RC_DIRTY != 0 && S_PEEK_B == 0`): debounces `REC_WAIT_TICKS` (200 ms), packs `148 B`
      + IEEE CRC-32 into `LOWBUF`, cleans D-cache, writes + flushes, clears `RC_DIRTY`.
    Preserves `{r0-r11, lr}` (AAPCS 8-byte aligned).
    """
    src = [
        "push {r0-r11, lr}",
        "sub sp, #0x44",                                          # 52 + 68 = 120 (8-byte aligned!)

        *S.mm("r11", STATE_VA),
        f"ldr r0, [r11, #{V2.S_MAGIC}]",
        *S.mm("r1", STATE_MAGIC),
        "cmp r0, r1", "bne rio_ret",

        *S.mm("r0", REC_STATE_VA), "ldr r0, [r0]",
        "cmp r0, #0", "bne rio_ret",                              # NEVER touch SD during recording!

        *S.mm("r0", FONT_TAG_VA), "ldr r0, [r0]",
        *S.mm("r1", FONT_TAG_MAGIC), "cmp r0, r1", "bne rio_ret",

        *S.mm("r0", S_PEEK_B), "add r0, r11, r0", "ldrb r0, [r0]",
        "cmp r0, #0", "bne rio_ret",                              # Wait until outside Peek sandbox

        *_rec_init_asm("rio"),

        # Branch: load once if RC_LOADED == 0
        f"ldrb r0, [r4, #{RC_LOADED}]",
        "cmp r0, #0", "bne rio_chk_save",

        "movs r0, #0", *S.mm("r12", CARD_PRESENT_FN), "blx r12",
        "cmp r0, #1", "bne rio_ret",

        # Mark loaded now (if file missing/corrupt, keep neutral and stop retrying every 50 ms!)
        "movs r0, #1", f"strb r0, [r4, #{RC_LOADED}]",

        *S.mm("r0", REC_PATH_VA), "add r1, sp, #0x20", "add r2, sp, #0x24",
        f"bl #{FS_PARSE:#x}", "cmp r0, #0", "bne rio_ret",
        "movs r0, #2", "str r0, [sp]", "movs r0, #0", "str r0, [sp, #4]",
        "ldr r0, [sp, #0x20]", "add r1, sp, #0x10", "ldr r2, [sp, #0x24]", "movs r3, #2",
        f"bl #{FS_OPEN:#x}", "cmp r0, #0", "bne rio_ret",
        "movs r0, #0", "str r0, [sp]", "str r0, [sp, #4]",
        "ldr r0, [sp, #0x10]", *S.mm("r1", LOWBUF), f"movs r2, #{REC_FILE_SZ}", "add r3, sp, #0x14",
        f"bl #{FS_READ:#x}", "mov r6, r0",
        "ldr r0, [sp, #0x10]", "movs r1, #0", f"bl #{FS_CLOSE:#x}",
        "cmp r6, #0", "bne rio_ret",
        "ldr r0, [sp, #0x14]", f"cmp r0, #{REC_FILE_SZ}", "bne rio_ret",

        *S.mm("r12", DCACHE_CLEAN_INV), *S.mm("r0", LOWBUF & ~0x3F), *S.mm("r1", 0x100), "blx r12",

        # Verify magic, ver, n_slots, rec_bytes, IEEE CRC-32
        *S.mm("r5", LOWBUF),
        "ldr r0, [r5, #0x00]", *S.mm("r1", REC_MAGIC), "cmp r0, r1", "bne rio_ret",
        "ldr r0, [r5, #0x04]", f"cmp r0, #{REC_VER}", "bne rio_ret",
        "ldr r0, [r5, #0x08]", f"cmp r0, #{REC_SLOTS}", "bne rio_ret",
        "ldr r0, [r5, #0x0C]", f"cmp r0, #{REC_BYTES}", "bne rio_ret",
        "mov r0, r5", f"movs r1, #{REC_CRC_OFF}", "bl rio_crc32",
        f"ldr r1, [r5, #{REC_CRC_OFF}]", "cmp r0, r1", "bne rio_ret",

        # Copy + clamp 25 x 5 B into REC_TAB
        "add r5, r5, #0x10",
        f"add r6, r4, #{RC_TAB}",
        f"movs r7, #{REC_SLOTS}",
        "rio_cp:",
        "movs r8, #0",
        "rio_cb:",
        "ldrb r0, [r5, r8]",
        "cmp r8, #4", "beq rio_c_hsl",
        "cmp r0, #6", "bls rio_c_ok", "movs r0, #3", "b rio_c_ok",
        "rio_c_hsl:",
        f"cmp r0, #{HSL_COUNT - 1}", "bls rio_c_ok", "movs r0, #0",
        "rio_c_ok:",
        "strb r0, [r6, r8]",
        "adds r8, #1", "cmp r8, #5", "blo rio_cb",
        "adds r5, #5", "adds r6, #5", "subs r7, #1", "bne rio_cp",

        "movs r0, #1", f"str r0, [r4, #{RC_LOAD_OK}]",
        "movs r0, #0xFF", f"strb r0, [r4, #{RC_LAST_SLOT}]",
        "b rio_ret",

        # ---- Dirty debounced save ----
        "rio_chk_save:",
        f"ldrb r0, [r4, #{RC_DIRTY}]",
        "cmp r0, #0", "beq rio_ret",
        f"ldrb r0, [r4, #{RC_WAIT}]",
        "adds r0, r0, #1",
        f"strb r0, [r4, #{RC_WAIT}]",
        f"cmp r0, #{REC_WAIT_TICKS}", "blo rio_ret",

        "movs r0, #0", *S.mm("r12", CARD_PRESENT_FN), "blx r12",
        "cmp r0, #1", "bne rio_ret",

        # Pack 148 B into LOWBUF (zero whole 148 B first)
        *S.mm("r5", LOWBUF),
        "movs r0, #0", "movs r2, #37", "mov r3, r5",              # 37 x 4 = 148 B
        "rio_zl:", "str r0, [r3], #4", "subs r2, #1", "bne rio_zl",
        *S.mm("r0", REC_MAGIC), "str r0, [r5, #0x00]",
        f"movs r0, #{REC_VER}", "str r0, [r5, #0x04]",
        f"movs r0, #{REC_SLOTS}", "str r0, [r5, #0x08]",
        f"movs r0, #{REC_BYTES}", "str r0, [r5, #0x0C]",
        f"add r1, r4, #{RC_TAB}", "add r2, r5, #0x10", f"movs r3, #{REC_SLOTS * REC_BYTES}",
        "rio_pk:", "ldrb r0, [r1], #1", "strb r0, [r2], #1", "subs r3, #1", "bne rio_pk",
        "mov r0, r5", f"movs r1, #{REC_CRC_OFF}", "bl rio_crc32",
        f"str r0, [r5, #{REC_CRC_OFF}]",

        *S.mm("r12", DCACHE_CLEAN), *S.mm("r0", LOWBUF & ~0x3F), *S.mm("r1", 0x100), "blx r12",

        *S.mm("r0", REC_PATH_VA), "add r1, sp, #0x20", "add r2, sp, #0x24",
        f"bl #{FS_PARSE:#x}", "cmp r0, #0", "bne rio_werr",
        "movs r0, #1", "str r0, [sp]", "movs r0, #0", "str r0, [sp, #4]",
        "ldr r0, [sp, #0x20]", "add r1, sp, #0x10", "ldr r2, [sp, #0x24]", "movs r3, #1",
        f"bl #{FS_OPEN:#x}", "cmp r0, #0", "bne rio_werr",
        "movs r0, #0", "str r0, [sp]", "str r0, [sp, #4]",
        "ldr r0, [sp, #0x10]", *S.mm("r1", LOWBUF), f"movs r2, #{REC_FILE_SZ}", "add r3, sp, #0x14",
        f"bl #{FS_WRITE:#x}", "mov r6, r0",
        "ldr r0, [sp, #0x10]", "movs r1, #0", f"bl #{FS_CLOSE:#x}",
        f"bl #{FS_FLUSH:#x}",
        "cmp r6, #0", "bne rio_werr_r6",
        "ldr r0, [sp, #0x14]", f"cmp r0, #{REC_FILE_SZ}", "bne rio_werr",

        "movs r0, #0", f"strb r0, [r4, #{RC_DIRTY}]", f"strb r0, [r4, #{RC_WAIT}]",
        f"ldr r0, [r4, #{RC_SAVE_CNT}]", "adds r0, r0, #1", f"str r0, [r4, #{RC_SAVE_CNT}]",
        "b rio_ret",

        "rio_werr_r6:", "mov r0, r6",
        "rio_werr:", f"str r0, [r4, #{RC_LAST_ERR}]",
        "rio_ret:",
        "add sp, #0x44", "pop {r0-r11, pc}",

        # Bitwise IEEE CRC-32 (r0 = ptr, r1 = len -> r0 = crc; clobbers r0-r3, ip)
        "rio_crc32:",
        "mov r2, r0",
        "mov r3, r1",
        "mvn r0, #0",
        *S.mm("ip", 0xEDB88320),
        "rc_by:",
        "cmp r3, #0", "beq rc_dn",
        "ldrb r1, [r2], #1",
        "eors r0, r0, r1",
        "movs r1, #8",
        "rc_bt:",
        "lsrs r0, r0, #1",
        "bcc rc_nx",
        "eor r0, r0, ip",
        "rc_nx:",
        "subs r1, #1", "bne rc_bt",
        "subs r3, #1", "b rc_by",
        "rc_dn:",
        "mvn r0, r0",
        "bx lr",
    ]
    code = S.fix_external_bls(
        S.assemble(src, REC_IO_VA, "rec_io_v138"),
        REC_IO_VA, [FS_PARSE, FS_OPEN, FS_READ, FS_CLOSE, FS_PARSE, FS_OPEN, FS_WRITE, FS_CLOSE, FS_FLUSH],
    )
    assert len(code) <= REC_IO_MAX, (len(code), REC_IO_MAX)
    return code


def build_bg_task_v138() -> bytes:
    """`bg_task_v134` + idle-only `bl REC_IO_VA` right after `bl DBG_DUMP_VA`."""
    src_text = inspect.getsource(V82.build_bg_task_v82)
    src_text = src_text.replace('"cmp r0, #5", "beq bg_loop", "cmp r0, #6", "beq bg_loop",', '"cmp r0, #0", "bne bg_loop",', 1)
    src_text = src_text.replace(
        '"cmp r8, r1", "beq bg_loop",\n',
        '"cmp r8, r1", "beq bg_loop",\n        "ldrb r0, [r5, #%d]" % S_PEEK_B, "cmp r0, #0", "bne bg_loop",\n', 1)
    src_text = src_text.replace(
        '"movs r0, #50", *S.mm("r12", DLY_TSK), "blx r12",',
        f'"bl #{GYRO_TICK_VA:#x}", "cmp r0, #50", "bne bg_slp_go", '
        f'"bl #{DBG_DUMP_VA:#x}", "bl #{REC_IO_VA:#x}", "bg_slp_go:", *S.mm("r12", DLY_TSK), "blx r12",', 1)
    src_text = src_text.replace(
        'S.fix_external_bls(S.assemble(src, BG_TASK_VA, "bg_task_v82"), BG_TASK_VA, [FS_WRITE_VA])',
        'S.fix_external_bls(S.assemble(src, BG_V132_VA, "bg_task_v138"), BG_V132_VA, [GYRO_TICK_VA, DBG_DUMP_VA, REC_IO_VA, FS_WRITE_VA])', 1)
    ns = dict(globals())
    exec(src_text, ns)
    code = ns["build_bg_task_v82"]()
    assert len(code) <= BG_V132_MAX, (len(code), BG_V132_MAX)
    return code


def build_key_stub_v138(sym: dict[str, int]) -> bytes:
    """Wire Scheme 1 into `key_stub_v133`:
      1. `cl_replay:` (`S_REPLAY == 0`): `bl REC_SYNC_VA` (cold-boot apply & Peek-exit restore!).
      2. `do_rd:` (right before `REDRAW_VA`): `bl REC_SYNC_VA` (instant per-LUT recipe switch in menu & Peek!).
      3. `ksp_a3:` (Sub-Picker 8..12 edit): `bl REC_SAVE_VA` (saves to active LUT slot, marks dirty, applies!).
      4. `kt_rst:` (Reset All): `bl REC_RESET_VA` (neutralizes ALL 25 slots, marks dirty, applies!).
    """
    src = inspect.getsource(V133.build_key_stub_v133)
    # 1) Update external BL list in exact source order!
    old_r = (
        '    new_rep = (\n'
        '        \'.replace(old_b2, new_b2, 1).replace(\'\n'
        '        \'"VID_APPLY_VA, VID_APPLY_VA, VID_APPLY_VA, AE_NIGHT_VA, VID_APPLY_VA,", \'\n'
        '        \'"VID_APPLY_VA, VID_APPLY_VA, VID_APPLY_VA, AE_NIGHT_VA, FILM_APPLY_VA, VID_APPLY_VA,", 1)\'\n'
        '    )'
    )
    new_r = (
        '    new_rep = (\n'
        '        \'.replace(old_b2, new_b2, 1).replace(\'\n'
        '        \'"KEY_TARGET, ERASE_VA, VIS_REAP_VA, REDRAW_VA, LIVEND_VA, REDRAW_VA,", \'\n'
        '        \'"KEY_TARGET, ERASE_VA, VIS_REAP_VA, REDRAW_VA, LIVEND_VA, REC_SYNC_VA, REDRAW_VA,", 1).replace(\'\n'
        '        \'"VID_APPLY_VA, VID_APPLY_VA, VID_APPLY_VA, AE_NIGHT_VA, VID_APPLY_VA,", \'\n'
        '        \'"VID_APPLY_VA, VID_APPLY_VA, VID_APPLY_VA, AE_NIGHT_VA, REC_SAVE_VA, VID_APPLY_VA,", 1)\'\n'
        '    )'
    )
    assert old_r in src, "Missing new_rep in V133"
    src = src.replace(old_r, new_r, 1)
    src = src.replace(
        'new_b2 = "         LIVEND_VA, FILM_APPLY_VA, VID_APPLY_VA, AE_NIGHT_VA, REDRAW_VA, ERASE_VA, VIS_REAP_VA]"',
        'new_b2 = "         LIVEND_VA, REC_RESET_VA, VID_APPLY_VA, AE_NIGHT_VA, REC_SYNC_VA, REDRAW_VA, ERASE_VA, VIS_REAP_VA]"', 1
    )
    # 2) Patch actual BL instructions right before `return s` inside V133's `inject` string!
    old_ret = '        + old_ret\n'
    new_ret = (
        f'        + \'        # v13.8 Scheme 1 hooks\\n\'\n'
        f'        + \'        _ocl = \\\'f"bl #{{LIVEND_VA:#x}}", "b ks_done",\\\'\\n\'\n'
        f'        + \'        _ncl = \\\'f"bl #{{LIVEND_VA:#x}}", "bl #{REC_SYNC_VA:#x}", "b ks_done",\\\'\\n\'\n'
        f'        + \'        assert _ocl in s, "Missing cl_replay LIVEND_VA anchor"\\n\'\n'
        f'        + \'        s = s.replace(_ocl, _ncl, 1)\\n\'\n'
        f'        + \'        _osa = \\\'beq ksp_a3", f"bl #{{AE_NIGHT_VA:#x}}",\\\\n        "ksp_a3:", "tst r7, #8", "beq ksp_back", "bl #{FILM_APPLY_VA:#x}",\\\'\\n\'\n'
        f'        + \'        _nsa = \\\'beq ksp_a3", f"bl #{{AE_NIGHT_VA:#x}}",\\\\n        "ksp_a3:", "tst r7, #8", "beq ksp_back", "bl #{REC_SAVE_VA:#x}",\\\'\\n\'\n'
        f'        + \'        assert _osa in s, "Missing ksp_a3 FILM_APPLY_VA anchor"\\n\'\n'
        f'        + \'        s = s.replace(_osa, _nsa, 1)\\n\'\n'
        f'        + \'        _orr = \\\'"strb r2, [r3, #{S_FT_HSL_B}]", "bl #{FILM_APPLY_VA:#x}",\\\'\\n\'\n'
        f'        + \'        _nrr = \\\'"strb r2, [r3, #{S_FT_HSL_B}]", "bl #{REC_RESET_VA:#x}",\\\'\\n\'\n'
        f'        + \'        assert _orr in s, "Missing kt_rst FILM_APPLY_VA anchor"\\n\'\n'
        f'        + \'        s = s.replace(_orr, _nrr, 1)\\n\'\n'
        f'        + \'        _odr = \\\'"do_rd:", "movs r0, #0", f"bl #{{REDRAW_VA:#x}}", "b do_mt",\\\'\\n\'\n'
        f'        + \'        _ndr = \\\'"do_rd:", "bl #{REC_SYNC_VA:#x}", "movs r0, #0", f"bl #{{REDRAW_VA:#x}}", "b do_mt",\\\'\\n\'\n'
        f'        + \'        assert _odr in s, "Missing do_rd anchor"\\n\'\n'
        f'        + \'        s = s.replace(_odr, _ndr, 1)\\n\'\n'
        + old_ret
    )
    assert old_ret in src, "Missing `+ old_ret` anchor in V133"
    src = src.replace(old_ret, new_ret, 1)
    ns = dict(globals())
    exec(src, ns)
    return ns["build_key_stub_v133"](sym)


def main() -> None:
    global FONT_SLOT_BYTES, FONT_VA, FONT_TAG_VA, FONT_BYTES, FONT_NGLYPHS
    global FONT_GLYPHS_OFF, FONT_CRC32, FONT_FILE_BYTES
    os.makedirs(OUT_DIR, exist_ok=True)
    A.selftest()

    for mod in (V2, V3, V120, V123, V130, V1302, V131, V132, V133, V134, V135, V136, V137):
        for name in ("DATA_OFF", "DATA_MAX", "DATA_VA", "RESERVE_OFF", "RESERVE_MAX"):
            if hasattr(mod, name):
                setattr(mod, name, globals()[name])

    widths_padded, glyph_bitmaps, data_sec, sym, n_glyphs, seen, rs, n_slots, glyphs_off = build_v138_strings_and_font()
    font_file, font_payload, glyphs_off_chk, crc = V131.build_font_file_v2(widths_padded, glyph_bitmaps, n_slots)
    assert glyphs_off_chk == glyphs_off
    FONT_SLOT_BYTES, FONT_VA, FONT_TAG_VA = V131.compute_font_layout_v2(len(font_payload))
    FONT_BYTES, FONT_NGLYPHS, FONT_GLYPHS_OFF = len(font_payload), n_slots, glyphs_off
    FONT_CRC32, FONT_FILE_BYTES = crc, len(font_file)
    assert DBG_PAD_END <= FONT_VA - 0x500, f"font guard too small: {FONT_VA - DBG_PAD_END}"

    for _k in ("FONT_SLOT_BYTES", "FONT_VA", "FONT_TAG_VA", "FONT_BYTES", "FONT_NGLYPHS",
               "FONT_GLYPHS_OFF", "FONT_CRC32", "FONT_FILE_BYTES", "DATA_OFF", "DATA_MAX", "DATA_VA"):
        for mod in (V131, V132, V133, V134, V135, V136, V137):
            setattr(mod, _k, globals()[_k])
    _exec_with_v138(V131._sync_vas)()

    _prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    fam_rom, desc_rom, uniq_recs = V133._extract_ps_tables()
    film_tab, _, _ = V134._build_film_tables_v134(_prog, uniq_recs)
    hsl_tab = _pack_hsl_tab()

    def px_w(txt: str) -> int:
        return sum(widths_padded[seen[ch]] for ch in txt)
    max_card_px, max_card_k = 0, ""
    for k, v in rs.items():
        if k.startswith(("hh", "hf", "hv", "ho", "he", "ht", "hft", "f24_", "vm5h")) and k[-2:] in ("_0", "_1", "_2"):
            w = px_w(v)
            if w > max_card_px:
                max_card_px, max_card_k = w, f"{k}={v!r}"
            assert w <= 240, f"Right-card overflow ({w} > 240 px): {k}={v!r}"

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
    build_inst     = _exec_with_v138(V133.build_installer_v133)
    build_draw     = _exec_with_v138(V133.build_draw_v133)
    build_dbg      = _exec_with_v138(V136.build_dbg_dump_v136)
    build_sync     = _exec_with_v138(V120.build_sync_v120)
    build_vid_app  = _exec_with_v138(V123.build_vid_apply_v123)
    build_fw4k     = _exec_with_v138(V123.build_fw4k_hook_v123)
    build_sscan    = _exec_with_v138(V120.build_sscan_hook_v120)
    build_nat_vis  = _exec_with_v138(V120.build_nat_vis_hook_v120)
    build_idgen    = _exec_with_v138(V120.build_idgen_v120)
    build_lut_read = _exec_with_v138(V120.build_lut_pack_read_v120)
    build_font_uh  = _exec_with_v138(V120.build_font_unhook_v120)
    build_font_rd  = _exec_with_v138(V131.build_font_read_v131)
    build_font_blk = lambda: build_font_rd().ljust(UNHOOK_OFF_IN_BLOCK, b"\x00") + build_font_uh()
    build_ta_tramp = _exec_with_v138(V131.build_text_aa_tramp_v131)
    build_ta_v131  = _exec_with_v138(V131.build_text_aa_v131)
    build_bg_tramp = _exec_with_v138(V132.build_bg_task_tramp_v132)
    build_gyro_tk  = _exec_with_v138(V137.build_gyro_tick_v137)

    parts = [
        ("installer_v138",    build_inst(new_key, new_fb, new_live, new_still, new_vis, new_touch, new_sscan, new_fw4k, new_nat1, new_nat2), INST_OFF, INST_MAX),
        ("fs_write",          V2.build_fs_write(),                 FS_WRITE_OFF,    FS_WRITE_MAX),
        ("cfg_read_v130",     V73.build_cfg_read_v73(),            CFG_READ_OFF,    CFG_READ_MAX),
        ("sync_v130",         build_sync(),                        SYNC_OFF,        SYNC_MAX),
        ("helper",            V2.build_helper(),                   HELPER_OFF,      HELPER_MAX),
        ("tramp",             V2.build_tramp(),                    TRAMP_OFF,       TRAMP_MAX),
        ("swap_v96",          V96.build_swap_v96(),                SWAP_OFF,        SWAP_MAX),
        ("text_aa_tramp",     build_ta_tramp(),                    TEXT_OFF,        TEXT_MAX),
        ("toggle",            V31.build_toggle_pill_30(),          TOGGLE_OFF,      TOGGLE_MAX),
        ("fmt_u32_v81",       V81.build_fmt_u32_v81(sym),          FMT_U32_OFF,     FMT_U32_MAX),
        ("draw_v138",         build_draw(sym),                     DRAW_OFF,        DRAW_MAX),
        ("bg_task_tramp",     build_bg_tramp(),                    BG_TASK_OFF,     BG_TASK_MAX),
        ("redraw_v42",        V42.build_redraw_v42(),              REDRAW_OFF,      REDRAW_MAX),
        ("erase",             V31.build_erase_v31(),               ERASE_OFF,       ERASE_MAX),
        ("vid_apply_v130",    build_vid_app(),                     VID_APPLY_OFF,   VID_APPLY_MAX),
        ("touch_hook_v96",    V96.build_touch_hook_v96(),          TOUCH_HOOK_OFF,  TOUCH_HOOK_MAX),
        ("sscan_hook_v130",   build_sscan(sym),                    SSCAN_HOOK_OFF,  SSCAN_HOOK_MAX),
        ("fw4k_hook_v130",    build_fw4k(),                        FW4K_HOOK_OFF,   FW4K_HOOK_MAX),
        ("nat_vis_v130",      build_nat_vis(),                     NAT_VIS_OFF,     NAT_VIS_MAX),
        ("idgen_v130",        build_idgen(sym),                    IDGEN_OFF,       IDGEN_MAX),
        ("ae_night_v84",      V84.build_ae_night_apply_v84(sym),   AE_NIGHT_OFF,    AE_NIGHT_MAX),
        ("live_tramp",        V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt138"),  LIVE_TRAMP_OFF,  LIVE_TRAMP_MAX),
        ("still_tramp",       V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st138"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub_v97",      V97.build_lut_stub_v97(sym),         LUT_STUB_OFF,    LUT_STUB_MAX),
        ("key_stub_v138",     build_key_stub_v138(sym),            KEY_STUB_OFF,    KEY_STUB_MAX),
        ("vis_hook",          V35.build_vis_hook_v35(),            VIS_HOOK_OFF,    VIS_HOOK_MAX),
        ("vis_reap",          V41.build_vis_reapply_v41(),         VIS_REAP_OFF,    VIS_REAP_MAX),
        ("lut_read",          build_lut_read(sym),                 LUT_READ_OFF,    LUT_READ_MAX),
        ("widths_legacy_pad", b"",                                 WIDTH_OFF,       WIDTH_MAX),
        ("ps_fam_rom",        fam_rom,                             PS_FAM_ROM_OFF,  PS_FAM_PAD_BYTES),
        ("ps_desc_rom",       desc_rom,                            PS_DESC_ROM_OFF, PS_DESC_BYTES),
        ("ps_cbuf",           b"",                                 PS_CBUF_OFF,     PS_CBUF_BYTES),
        ("font_read_v131",    build_font_blk(),                    FONT_READ_OFF,   FONT_READ_MAX),
        ("livend_poll_v130",  V1302.build_livend_poll_v1302(),     LIVEND_OFF,      LIVEND_MAX),
        ("text_aa_v131",      build_ta_v131(FONT_VA, FONT_NGLYPHS, FONT_GLYPHS_OFF), TEXT_V131_OFF, TEXT_V131_MAX),
        ("bg_task_v138",      build_bg_task_v138(),                BG_V132_OFF,     BG_V132_MAX),
        ("gyro_tick_v137",    build_gyro_tk(),                     GYRO_TICK_OFF,   GYRO_TICK_MAX),
        ("data_v138",         data_sec,                            DATA_OFF,        DATA_MAX),
        ("film_apply_v138",   build_film_apply_v138(),             FILM_FN_OFF,     FILM_FN_MAX),
        ("film_tab_v138",     film_tab,                            FILM_TAB_OFF,    FILM_TAB_MAX),
        ("dbg_dump_v138",     build_dbg(),                         DBG_DUMP_OFF,    DBG_DUMP_MAX),
        ("hsl_tab_v138",      hsl_tab,                             HSL_TAB_OFF,     HSL_TAB_MAX),
        ("rec_sync_v138",     build_rec_sync_v138(),               REC_SYNC_OFF,    REC_SYNC_MAX),
        ("rec_save_v138",     build_rec_save_v138(),               REC_SAVE_OFF,    REC_SAVE_MAX),
        ("rec_reset_v138",    build_rec_reset_v138(),              REC_RESET_OFF,   REC_RESET_MAX),
        ("rec_io_v138",       build_rec_io_v138(),                 REC_IO_OFF,      REC_IO_MAX),
    ]

    img = bytearray(PLUGIN_SIZE)
    budget = {}
    over = [(n, len(c), m) for n, c, _, m in parts if len(c) > m]
    if over:
        raise AssertionError(f"Section overflow: {over}")
    for name, code, off, maxn in parts:
        if code:
            img[off:off + len(code)] = code
        budget[name] = {"off": hex(off), "len": len(code), "max": maxn, "free": maxn - len(code)}

    img[PATHS_OFF:PATHS_OFF + len(V110.V1.PATH_LOG)] = V110.V1.PATH_LOG
    img[PATHS_OFF + 0x18:PATHS_OFF + 0x18 + len(V110.V1.PATH_CFG)] = V110.V1.PATH_CFG
    img[PATHS_OFF + 0x30:PATHS_OFF + 0x30 + len(PATH_LUTS)] = PATH_LUTS
    img[PATH_FONT_VA - PLUGIN_LOAD:PATH_FONT_VA - PLUGIN_LOAD + len(PATH_FONT)] = PATH_FONT
    img[PATH_FONTLOG_VA - PLUGIN_LOAD:PATH_FONTLOG_VA - PLUGIN_LOAD + len(PATH_FONTLOG)] = PATH_FONTLOG
    img[GYRO_PATH_OFF:GYRO_PATH_OFF + len(PATH_GYRO)] = PATH_GYRO
    img[DBG_PATH_OFF:DBG_PATH_OFF + len(PATH_DBG)] = PATH_DBG
    img[REC_PATH_OFF:REC_PATH_OFF + len(PATH_REC)] = PATH_REC
    assert not any(img[GYRO_BSS_OFF:GYRO_BSS_OFF + GYRO_BSS_MAX])
    assert not any(img[RESERVE_OFF:FILMS_OFF])

    recs = V110.LSEL.load_pack(V110.V1.NOVALUTS)
    for i, (_, idx, _) in enumerate(V110.ZH.FILMS_ZH):
        off = FILMS_OFF + i * TABLE_BYTES
        img[off:off + TABLE_BYTES] = V110.LSEL.pack_logical(recs[idx][2])

    struct.pack_into("<4sIIIIIII", img, 0, b"G95P", 0x00200001, PLUGIN_SIZE, 0x20, PLUGIN_LOAD, 0, 1, 1)
    struct.pack_into("<I", img, 0x14, zlib.crc32(img) & 0xFFFFFFFF)
    blob = bytes(img)
    sha = hashlib.sha256(blob).hexdigest()
    fsha = hashlib.sha256(font_file).hexdigest()
    open(OUT, "wb").write(blob)
    open(OUT_FONT, "wb").write(font_file)

    meta = {
        "version": "NOVA v13.8-zh", "path": OUT, "size": len(blob), "sha256": sha,
        "state_va": hex(STATE_VA), "state_magic": "N13M", "plugin_load": hex(PLUGIN_LOAD),
        "font": {
            "version": FONT_V2_VER, "path": OUT_FONT, "size": len(font_file), "sha256": fsha,
            "payload_bytes": FONT_BYTES, "n_slots": FONT_NGLYPHS, "n_glyphs": n_glyphs,
            "max_glyphs": FONT_V2_MAX_GLYPHS, "glyphs_off": FONT_GLYPHS_OFF,
            "payload_crc32": f"{FONT_CRC32:08x}", "va": hex(FONT_VA), "tag_va": hex(FONT_TAG_VA),
            "tag_magic": "NVF2", "slot_bytes": FONT_SLOT_BYTES,
        },
        "scheme1_recipes": {
            "sd_path": "A:\\G95REC.BIN", "file_bytes": REC_FILE_SZ, "magic": "RCP1",
            "slots": REC_SLOTS, "rec_bytes": REC_BYTES, "bss_va": hex(REC_BSS_VA),
            "sync_va": hex(REC_SYNC_VA), "save_va": hex(REC_SAVE_VA),
            "reset_va": hex(REC_RESET_VA), "io_va": hex(REC_IO_VA),
            "hsl_tab_va": hex(HSL_TAB_VA), "hsl_count": HSL_COUNT,
            "hsl_presets": {V138_STRINGS[f"hsl_{i}"]: HSL_PRESETS[i] for i in range(HSL_COUNT)},
        },
        "film_finetune": {
            "apply_va": hex(FILM_APPLY_VA), "ps_fam_edit_count": PS_FAM_EDIT_COUNT,
            "ps_dirty_set_written": False,
        },
        "dbg_dump": {
            "va": hex(DBG_DUMP_VA), "bss_va": hex(DBG_BSS_VA), "stage_va": hex(DB_STAGE_VA),
            "font_guard_bytes": FONT_VA - DBG_PAD_END, "ver": DBG_VER, "sd_path": "A:\\G95DBG.BIN",
        },
        "gyro_probe": {
            "ver": GYRO_VER, "full_max": GYRO_FULL_MAX, "cmp_max": GYRO_CMP_MAX,
            "buf_va": hex(GYRO_BUF_VA), "clr_bytes": GYRO_CLR_BYTES,
            "guard_hi_bytes": DB_STAGE_VA - (GYRO_BUF_VA + GYRO_CLR_BYTES),
            "sd_path": "A:\\G95GYRO.BIN",
        },
        "max_card_px": max_card_px, "max_card_key": max_card_k,
        "reserve_free": RESERVE_MAX, "budget": budget,
    }
    json.dump(meta, open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    print(f"BUILT NOVA v13.8-zh: {OUT} ({len(blob)} B, sha256={sha[:12]}...)")
    print(f"  G95FONT.BIN v2 : {fsha[:12]}... ({n_glyphs}/{FONT_V2_MAX_GLYPHS} glyphs)")
    print(f"  Scheme 1 REC   : {REC_SLOTS} slots x {REC_BYTES} B -> A:\\G95REC.BIN ({REC_FILE_SZ} B, RCP1 + CRC32)")
    print(f"  HSL presets    : {HSL_COUNT} @ {HSL_TAB_VA:#x} (incl. 金橙翠绿)")
    print(f"  key_stub_v138  : {budget['key_stub_v138']['len']}/{budget['key_stub_v138']['max']} B")
    print(f"  rec_sync/save/reset/io: {budget['rec_sync_v138']['len']}/{budget['rec_save_v138']['len']}/{budget['rec_reset_v138']['len']}/{budget['rec_io_v138']['len']} B")
    print(f"  font_guard     : {FONT_VA - DBG_PAD_END} B | reserve_free={RESERVE_MAX:,} B | max_card={max_card_px}/240px ({max_card_k})")


if __name__ == "__main__":
    main()
