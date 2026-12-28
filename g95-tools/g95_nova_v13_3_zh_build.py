#!/usr/bin/env python3
"""G95 NOVA v13.3-zh — Combined Test Build: DATA_OFF Relocation + Native Film Fine-Tune (Tone + Sat + 8-Band HSL) + Gyroflow Probe.

Built strictly non-overwriting over v13.2-zh (`8926788d`) / locked v13.1-zh (`482445da`, Rule 13):
  1. Keeps 100% of v13.2-zh Gyroflow read-only 15 s probe (`A:\\G95GYRO.BIN`) intact for ONE combined card test!
  2. Permanent `DATA_OFF` relocation into `RESERVE` (`0x5C88` 8,704 B / 288 B free -> `0x9020` 12,288 B!):
     - Frees the entire old `DATA_OFF` hole (`0x5C88..0x7E88`, 8,704 B) to hold `PS_FAM_ROM` (3,498 B),
       `PS_DESC_ROM` (1,080 B), and double-buffered `cbuf[2][43][44]` (3,784 B) with 336 B spare!
     - `RESERVE` still keeps > 9 KiB free after relocating `DATA_OFF` + `film_apply_v133` code!
  3. Zero-new-hook Native Film Fine-Tune Engine (Live View + JPEG + 4K Video, works alongside all 24 LUTs!):
     - `反差曲线` (Contrast: -3..+3, Sub-Picker 8)  -> G95 `PS_DESC_TABLE` (`0x844F3C50`, Q14 S-curve pivot 0.45)
     - `高光调整` (Highlights: -3..+3, Sub-Picker 9) -> G95 `PS_DESC_TABLE` (Q14 y^3(1-y))
     - `阴影调整` (Shadows: -3..+3, Sub-Picker 10)   -> G95 `PS_DESC_TABLE` (Q14 y(1-y)^3)
     - `色彩饱和` (Saturation: -30%..+30%, SP 11)   -> G95 `PS_FAMILY_TABLE` (`0x844F41D8`, +0x10..+0x1F u16[8])
     - `8色风格微调` (8-Band HSL Preset, SP 12)      -> G95 `PS_FAMILY_TABLE` (+0x40..+0xBF 16-sector sat/hue!)
     - Exact factory ROM restore embedded straight from `03_program.bin` (100% lossless even on warm reload!).
     - Double-buffered `cbuf` pointer flip bypasses `0x8413DDA0` cache check; sets exact G95 dirty words
       `[0x06393CD0] |= 0x40` and `[0x03EA05F6] |= 1` (verified at `0x04346EA4` / `0x04346ECC`).
     - Clean UX: Page 1 (`胶片与色彩`) Row 5 becomes `微调与预设 >` -> Page 9 (6 rows: 5 fine-tune controls + `保存预设`!).
  4. Font v2 automatically adds the handful of new Chinese chars (still ~570+ free glyphs left in 120 KiB pad!).
     `STATE_MAGIC = b"N13H"` forces clean cold reload over `N13G`.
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
import g95_nova_v12_0_zh_build as V120                            # noqa: E402
import g95_nova_v12_3_zh_build as V123                            # noqa: E402
import g95_nova_v13_0_zh_build as V130                            # noqa: E402
import g95_nova_v13_0_2_zh_build as V1302                         # noqa: E402
import g95_nova_v13_1_zh_build as V131                            # noqa: E402
import g95_nova_v13_2_zh_build as V132                            # noqa: E402
from g95_nova_v13_2_zh_build import *                             # noqa: F401,F403,E402

OUT_DIR  = os.path.join(BASE, "artifacts/plugins/nova_v13_3_zh")
OUT      = os.path.join(OUT_DIR, "G95LDR.BIN")
OUT_FONT = os.path.join(OUT_DIR, "G95FONT.BIN")

STATE_MAGIC = int.from_bytes(b"N13H", "little")                   # clean cold reload over N13G

# Trim Gyroflow Phase-2 compact buffer slightly for larger v13.3 Font v2 (301/846 glyphs -> FONT_VA 0x847B5400)
# 64 full (0.64 s) + 1200 compact (12.0 s) = 75,712 B -> 2,816 B untouched 0xFF guard below FONT_VA!
GYRO_CMP_MAX    = 1200
GYRO_TOTAL_MAX  = GYRO_HDR_SZ + GYRO_FULL_MAX * GYRO_FULL_SZ + GYRO_CMP_MAX * GYRO_CMP_SZ  # 75,712 B
GYRO_CLR_BYTES  = 0x12800                                         # 75,776 B (multiple of 4)
assert GYRO_TOTAL_MAX <= GYRO_CLR_BYTES

# ---- Verified G95 Photo Style Engine Addresses (g95-film-finetune-static.md via g95_addr.py) ----
PS_DESC_LINK_VA   = 0x04673C50
PS_DESC_COMM_VA   = 0x044F3C50
PS_DESC_RT_VA     = A.program_link_to_runtime(PS_DESC_LINK_VA)    # 0x844F3C50
PS_DESC_ROWS      = 45
PS_DESC_BYTES     = PS_DESC_ROWS * 0x18                           # 1,080 B

PS_FAM_LINK_VA    = 0x046741D8
PS_FAM_COMM_VA    = 0x044F41D8
PS_FAM_RT_VA      = A.program_link_to_runtime(PS_FAM_LINK_VA)     # 0x844F41D8
PS_FAM_COUNT      = 11
PS_FAM_SIZE       = 0x13E                                         # 318 B
PS_FAM_BYTES      = PS_FAM_COUNT * PS_FAM_SIZE                    # 3,498 B
PS_FAM_PAD_BYTES  = (PS_FAM_BYTES + 3) & ~3                       # 3,500 B

# Exact G95 refresh dirty words (verified at 0x04346EA0..0x04346ECC)
PS_DIRTY_SET_VA   = 0x06392DA8 + 0xF28                            # u16 |= 0x40
PS_DIRTY_REQ_VA   = 0x03EA0000 + 0x5F6                            # u16 |= 0x01

# Tone record double-buffer sizing (43 unique 42 B records referenced by rows 0..44)
PS_REC_COUNT      = 43
PS_REC_SLOT_SZ    = 44                                            # 4-byte aligned 42 B record
PS_CBUF_BYTES     = 2 * PS_REC_COUNT * PS_REC_SLOT_SZ             # 3,784 B

# ---- Memory Layout: Relocate DATA_OFF into RESERVE & reclaim old 8,704 B DATA hole! ----
OLD_DATA_OFF      = V132.DATA_OFF                                 # 0x5C88
OLD_DATA_MAX      = V132.DATA_MAX                                 # 0x2200 = 8,704 B

PS_FAM_ROM_OFF    = OLD_DATA_OFF                                  # 0x5C88 (3,500 B)
PS_FAM_ROM_VA     = PLUGIN_LOAD + PS_FAM_ROM_OFF
PS_DESC_ROM_OFF   = PS_FAM_ROM_OFF + PS_FAM_PAD_BYTES             # 0x6A34 (1,080 B)
PS_DESC_ROM_VA    = PLUGIN_LOAD + PS_DESC_ROM_OFF
PS_CBUF_OFF       = PS_DESC_ROM_OFF + PS_DESC_BYTES               # 0x6E6C (3,784 B)
PS_CBUF_VA        = PLUGIN_LOAD + PS_CBUF_OFF
PS_CBUF_CM        = A.runtime_to_program_common(PS_CBUF_VA)       # 0x047D6E6C (G95 PS_DESC stores common VAs!)
assert PS_CBUF_OFF + PS_CBUF_BYTES <= OLD_DATA_OFF + OLD_DATA_MAX, "ROM hole overflow!"

# Relocated permanent DATA section inside RESERVE (12,288 B!)
DATA_OFF          = V132.RESERVE_OFF                              # 0x9020
DATA_MAX          = 0x3000                                        # 12,288 B (was 8,704 B!)
DATA_VA           = PLUGIN_LOAD + DATA_OFF

# Film Fine-Tune ARM code + metadata tables right after relocated DATA
FILM_FN_OFF       = DATA_OFF + DATA_MAX                           # 0xC020
FILM_FN_MAX       = 0x0A00                                        # 2,560 B
FILM_APPLY_VA     = PLUGIN_LOAD + FILM_FN_OFF

FILM_TAB_OFF      = FILM_FN_OFF + FILM_FN_MAX                     # 0xCA20
FILM_TAB_MAX      = 0x0200                                        # 512 B (43 x 4B src_rt + 6x16B HSL + 16x1B BAND + 4B flip)
FILM_TAB_VA       = PLUGIN_LOAD + FILM_TAB_OFF

RESERVE_OFF       = FILM_TAB_OFF + FILM_TAB_MAX                   # 0xCC20
RESERVE_MAX       = FILMS_OFF - RESERVE_OFF                       # 8,768 B still free!
assert RESERVE_OFF <= FILMS_OFF

# ---- Film Fine-Tune State Slots (dedicated unused RAM window STATE_VA+0x200..0x204 = 0x847C0F00..0x847C0F04) ----
# Note: STATE_VA+0x00..0xFF is completely packed (0xB0=S_TRIG u32, 0xB4=S_HOLD u32!);
#       GUARD_VA=0x847C0E00, ID_LUT_VA=0x847C2000; 0x847C0E04..0x847C1FFF has zero refs across v2..v13.2.
S_FT_CONT_B       = 0x200  # u8 0..6 -> -3..+3 (default 3 = neutral 0)
S_FT_HI_B         = 0x201  # u8 0..6 -> -3..+3 (default 3)
S_FT_SHAD_B       = 0x202  # u8 0..6 -> -3..+3 (default 3)
S_FT_SAT_B        = 0x203  # u8 0..6 -> -30%..+30% (default 3)
S_FT_HSL_B        = 0x204  # u8 0..5 -> 6 curated 8-band HSL looks (default 0 = stock)
assert STATE_VA + S_FT_CONT_B > GUARD_VA and STATE_VA + S_FT_HSL_B < ID_LUT_VA

# 8-Band HSL Sector -> Band map (exact match to GX80 feat.c:124)
HSL_BAND_MAP = bytes([5, 6, 7, 0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 5])
# Curated 8-Band HSL presets: (ms[8] sat% delta, mh[8] hue signed delta)
HSL_PRESETS = [
    ([0, 0, 0, 0, 0, 0, 0, 0],         [0, 0, 0, 0, 0, 0, 0, 0]),          # 0 原厂色彩
    ([-5, -8, -10, -5, 8, 10, 0, -5],  [0, 2, 0, -2, -4, -3, 0, 0]),       # 1 暖肤柔青 (Portra)
    ([12, 10, -15, -20, 18, 22, -10, -15], [4, 2, -6, -10, 6, 8, 2, 4]),   # 2 复古青橙 (Teal/Orange)
    ([15, 8, 10, 25, 12, 22, 10, 8],   [0, 0, 2, -2, 0, -2, 0, 0]),        # 3 鲜翠风光 (Velvia)
    ([20, 18, 16, -8, -10, -12, 8, 10], [2, 3, 3, -4, -4, -4, 0, 2]),      # 4 浓暖日落 (Gold)
    ([-12, -10, -14, -8, 8, 14, 6, -6], [-2, -2, -4, 4, 4, 4, -2, -2]),    # 5 清冷电影 (Fuji Cool)
]

# ---- v13.3 Strings (Font v2 handles all new glyphs with ~570+ slots to spare!) ----
V133_STRINGS: dict[str, str] = {
    **V132.V132_STRINGS,
    "about_v": "NOVA V13.3",
    "ht4_0":   "NOVA V13.3",
    # Page 1 Row 5 -> enters Page 9 (微调与预设)
    "f5":      "微调与预设",
    "hf5_0":   "反差高光阴影曲线",
    "hf5_1":   "饱和与8色微调",
    "hf5_2":   "内含保存预设",
    # Page 9 Header & 6 rows
    "hdr_ft":  "微调与预设",
    "ft0":     "反差曲线",
    "ft1":     "高光调整",
    "ft2":     "阴影调整",
    "ft3":     "色彩饱和",
    "ft4":     "8色微调",
    "ft5":     "保存预设",
    # Page 9 right-card help (3 lines x 6 rows)
    "hft0_0":  "原生28段S曲线",
    "hft0_1":  "实时照片视频生效",
    "hft0_2":  "0为原厂反差",
    "hft1_0":  "原生高光滚降曲线",
    "hft1_1":  "负值压亮防过曝",
    "hft1_2":  "正值提亮更通透",
    "hft2_0":  "原生阴影提拉曲线",
    "hft2_1":  "正值保留暗部细节",
    "hft2_2":  "负值压实黑位",
    "hft3_0":  "原生色彩家族增益",
    "hft3_1":  "比LUT调整更细腻",
    "hft3_2":  "可与24款LUT叠加",
    "hft4_0":  "16扇区8通道HSL",
    "hft4_1":  "独立偏移色相饱和",
    "hft4_2":  "实时照片视频生效",
    "hft5_0":  "保存当前胶片参数",
    "hft5_1":  "写入12槽预设库",
    "hft5_2":  "随时一键召回",
    # Sub-Picker 8/9/10 labels: -3..+3 (7 items)
    "t7_0": "-3", "t7_1": "-2", "t7_2": "-1", "t7_3": "0",
    "t7_4": "+1", "t7_5": "+2", "t7_6": "+3",
    # Sub-Picker 11 labels: Saturation -30%..+30% (7 items)
    "sat_0": "-30%", "sat_1": "-20%", "sat_2": "-10%", "sat_3": "0%",
    "sat_4": "+10%", "sat_5": "+20%", "sat_6": "+30%",
    # Sub-Picker 12 labels: 8-Band HSL looks (6 items)
    "hsl_0": "原厂色彩",
    "hsl_1": "暖肤柔青",
    "hsl_2": "复古青橙",
    "hsl_3": "鲜翠风光",
    "hsl_4": "浓暖日落",
    "hsl_5": "清冷电影",
}
V132_STRINGS = V133_STRINGS
V130_STRINGS = V133_STRINGS
V120_STRINGS = V133_STRINGS

FONT_SLOT_BYTES = FONT_VA = FONT_TAG_VA = FONT_BYTES = FONT_NGLYPHS = FONT_GLYPHS_OFF = FONT_CRC32 = FONT_FILE_BYTES = 0


def _exec_with_v133(fn):
    src_text = inspect.getsource(fn)
    ns = dict(globals())
    exec(src_text, ns)
    return ns[fn.__name__]


def _extract_ps_tables() -> tuple[bytes, bytes, list[int]]:
    """Extract factory PS_FAM_ROM, PS_DESC_ROM, and sorted 43 unique tone-rec common VAs from 03_program.bin."""
    prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    fam_rom = prog[PS_FAM_LINK_VA - 0x04000000 : PS_FAM_LINK_VA - 0x04000000 + PS_FAM_BYTES].ljust(PS_FAM_PAD_BYTES, b"\x00")
    desc_rom = prog[PS_DESC_LINK_VA - 0x04000000 : PS_DESC_LINK_VA - 0x04000000 + PS_DESC_BYTES]
    uniq = sorted({
        ptr for r in range(PS_DESC_ROWS)
        for ptr in struct.unpack_from("<4I", desc_rom, r * 0x18 + 4)
        if ptr
    })
    assert len(uniq) == PS_REC_COUNT, f"Expected {PS_REC_COUNT} unique tone recs, got {len(uniq)}"
    # Validate all 45 row IDs match index
    for r in range(PS_DESC_ROWS):
        assert struct.unpack_from("<I", desc_rom, r * 0x18)[0] == r
    return fam_rom, desc_rom, uniq


def _build_film_tables(uniq_recs: list[int]) -> bytes:
    """Pack FILM_TAB metadata (512 B max):
      +0x000: u32 src_cm[43]     (172 B, common VAs matching PS_DESC_TABLE; |0x80000000 -> rt)
      +0x0AC: i8  hsl_ms[6][8]   (48 B)
      +0x0DC: i8  hsl_mh[6][8]   (48 B)
      +0x10C: u8  band_map[16]   (16 B)
      +0x11C: u32 flip           (4 B, ping-pong 0/1)
    """
    buf = bytearray(FILM_TAB_MAX)
    for i, comm_va in enumerate(uniq_recs):
        struct.pack_into("<I", buf, 4 * i, comm_va)
    for p_i, (ms, mh) in enumerate(HSL_PRESETS):
        for b in range(8):
            struct.pack_into("<b", buf, 0xAC + p_i * 8 + b, ms[b])
            struct.pack_into("<b", buf, 0xDC + p_i * 8 + b, mh[b])
    buf[0x10C:0x11C] = HSL_BAND_MAP
    return bytes(buf)


def build_v133_strings_and_font():
    """Extend v13.1 Font v2 string builder with Page 9 + Sub-Pickers 8..12 + relocated DATA_VA."""
    src = inspect.getsource(V131.build_v131_strings_and_font)
    # 1) Add new pointer tables, hft_l0..2 help arrays, and sp_desc_tab rows 8..12 right after nd_ptrs / row 7
    old_ptr = '\'        + \\\'\\\\n    add_ptrs("nd_ptrs", [f"nd_{i}" for i in range(6)])\\\',\''
    new_ptr = (
        '\'        + \\\'\\\\n    add_ptrs("nd_ptrs", [f"nd_{i}" for i in range(6)])\\\'\'\n'
        '        \'        + \\\'\\\\n    add_ptrs("t7_ptrs", [f"t7_{i}" for i in range(7)])\\\'\'\n'
        '        \'        + \\\'\\\\n    add_ptrs("sat_ptrs", [f"sat_{i}" for i in range(7)])\\\'\'\n'
        '        \'        + \\\'\\\\n    add_ptrs("hsl_ptrs", [f"hsl_{i}" for i in range(6)])\\\'\'\n'
        '        \'        + \\\'\\\\n    add_ptrs("hft_l0", [f"hft{r}_0" for r in range(6)])\\\'\'\n'
        '        \'        + \\\'\\\\n    add_ptrs("hft_l1", [f"hft{r}_1" for r in range(6)])\\\'\'\n'
        '        \'        + \\\'\\\\n    add_ptrs("hft_l2", [f"hft{r}_2" for r in range(6)])\\\',\''
    )
    assert old_ptr in src, "Missing nd_ptrs anchor"
    src = src.replace(old_ptr, new_ptr, 1)

    old_hp = '+ \\\'"hv3_0","hv3_1","hv3_2", "he0_0","he0_1","he0_2"])\\\''
    new_hp = (
        '+ \\\'"hv3_0","hv3_1","hv3_2", "he0_0","he0_1","he0_2", '
        '"hft0_0","hft0_1","hft0_2", "hft1_0","hft1_1","hft1_2", '
        '"hft2_0","hft2_1","hft2_2", "hft3_0","hft3_1","hft3_2", '
        '"hft4_0","hft4_1","hft4_2"])\\\''
    )
    assert old_hp in src, "Missing sp_help_ptrs anchor"
    src = src.replace(old_hp, new_hp, 1)

    old_sp = '        \'        \\\'        (sym["e0"], sym["nd_ptrs"],    sym["cnt6_ptrs"],  6,           S_LIVEND_B,    0),\\\\n\\\'\''
    new_sp = (
        old_sp + '\n'
        '        \'        \\\'        (sym["ft0"], sym["t7_ptrs"],   sym["cnt7_ptrs"],  7,           S_FT_CONT_B,   8),\\\\n\\\'\'\n'
        '        \'        \\\'        (sym["ft1"], sym["t7_ptrs"],   sym["cnt7_ptrs"],  7,           S_FT_HI_B,     8),\\\\n\\\'\'\n'
        '        \'        \\\'        (sym["ft2"], sym["t7_ptrs"],   sym["cnt7_ptrs"],  7,           S_FT_SHAD_B,   8),\\\\n\\\'\'\n'
        '        \'        \\\'        (sym["ft3"], sym["sat_ptrs"],  sym["cnt7_ptrs"],  7,           S_FT_SAT_B,    8),\\\\n\\\'\'\n'
        '        \'        \\\'        (sym["ft4"], sym["hsl_ptrs"],  sym["cnt6_ptrs"],  6,           S_FT_HSL_B,    8),\\\\n\\\'\''
    )
    assert old_sp in src, "Missing sp_desc_tab row 7 anchor"
    src = src.replace(old_sp, new_sp, 1)

    ns = dict(globals())
    exec(src, ns)
    return ns["build_v131_strings_and_font"]()


def build_film_apply_v133() -> bytes:
    """Pure ARM Thumb-2 Native Film Fine-Tune Engine (0 DIV, 0 external BLs except optional DCACHE_CLEAN!).

    Reads S_FT_CONT_B, S_FT_HI_B, S_FT_SHAD_B, S_FT_SAT_B, S_FT_HSL_B from STATE_VA:
      1. Restores PS_FAM_RT_VA (11 x 0x13E B) from embedded PS_FAM_ROM_VA; applies sat% (`+0x10..+0x1F`)
         and 8-band HSL (`+0x40..+0xBF`) across all 11 families using exact fixed-point multiply `(x*5243)>>19`.
      2. If tone sliders all neutral (3,3,3): restores PS_DESC_RT_VA (45 x 24 B) from PS_DESC_ROM_VA.
         Else: flips ping-pong slot `flip ^= 1`, computes exact GX80 `feat.c` Q14 `tune()` curve for all 43
         unique 42 B tone records into `PS_CBUF_VA`, and updates non-zero A/B/C/D pointers in PS_DESC_RT_VA.
      3. Triggers safe live refresh via G95 dirty words `[0x06393CD0] |= 0x40` and `[0x03EA05F6] |= 0x01`.
    Preserves `{r4-r11, lr}` (AAPCS, 8-byte aligned stack).
    """
    src_rt_off  = 0x000
    ms_off      = 0x0AC
    mh_off      = 0x0DC
    bmap_off    = 0x10C
    flip_off    = 0x11C
    # Stack frame: [sp+0x00..0x73] = int x[29] (not needed: single running x!), [sp+0x00..0x73] = y[29] or streaming!
    # Wait: each segment i=0..27 only needs running x and running acc! ZERO stack arrays needed!
    src = [
        "push {r0-r11, lr}",                                       # preserve caller's r0-r3 (key_stub keeps r3=STATE_VA!)
        "sub sp, #0x24",                                          # keep SP 8-byte aligned (13*4 + 36 = 88)

        *S.mm("r11", STATE_VA),
        *S.mm("r10", FILM_TAB_VA),

        # ---- PART 1: Restore PS_FAM_RT_VA (11 x 0x13E = 3,498 B) from PS_FAM_ROM_VA ----
        *S.mm("r1", PS_FAM_ROM_VA),
        *S.mm("r2", PS_FAM_RT_VA),
        *S.mm("r3", PS_FAM_BYTES // 2),
        "fa_fcp:", "ldrh r0, [r1], #2", "strh r0, [r2], #2", "subs r3, #1", "bne fa_fcp",

        # Global Saturation: sat_idx = [r11 + S_FT_SAT_B] (0..6, default 3 -> 100%)
        "ldrb r0, [r11, #%d]" % S_FT_SAT_B,
        "cmp r0, #6", "bls fa_sat_c", "movs r0, #3",
        "fa_sat_c:",
        "cmp r0, #3", "beq fa_hsl",
        "subs r0, #3", "movs r1, #10", "mul r0, r1", "adds r4, r0, #100",  # r4 = 70..130
        *S.mm("r5", PS_FAM_RT_VA),
        "movs r6, #%d" % PS_FAM_COUNT,
        "fa_sf_lp:",
        "add r7, r5, #0x10", "movs r8, #8",
        "fa_si_lp:",
        "ldrh r0, [r7]", "mul r0, r4",
        "movw r1, #5243", "mul r0, r1", "lsrs r0, r0, #19",       # round(x/100): exact for x<=33150!
        "cmp r0, #255", "bls fa_si_ok", "movs r0, #255",
        "fa_si_ok:", "strh r0, [r7], #2",
        "subs r8, #1", "bne fa_si_lp",
        "movw r1, #%d" % PS_FAM_SIZE, "add r5, r5, r1",
        "subs r6, #1", "bne fa_sf_lp",

        # 8-Band HSL (16 sectors x 2 tables each for sat & hue!)
        "fa_hsl:",
        "ldrb r0, [r11, #%d]" % S_FT_HSL_B,
        "cmp r0, #0", "beq fa_tone",
        "cmp r0, #5", "bhi fa_tone",
        "lsls r0, r0, #3",                                        # r0 = preset * 8
        "add r1, r10, #%d" % ms_off, "add r8, r1, r0",            # r8 = &hsl_ms[preset][0]
        "add r1, r10, #%d" % mh_off, "add r9, r1, r0",            # r9 = &hsl_mh[preset][0]
        *S.mm("r1", FILM_TAB_VA + bmap_off), "str r1, [sp, #0x00]",  # saved band_map ptr
        *S.mm("r5", PS_FAM_RT_VA),
        "movs r6, #%d" % PS_FAM_COUNT,
        "fa_hf_lp:",
        "movs r4, #0",                                            # sector i = 0..15
        "fa_hs_lp:",
        "ldr r1, [sp, #0x00]", "ldrb r2, [r1, r4]",               # r2 = band 0..7
        "ldrsb r3, [r8, r2]", "adds r3, r3, #100",                # r3 = 100 + ms[band]
        "ldrsb r7, [r9, r2]",                                     # r7 = mh[band]
        # Sat table A (+0x40) & B (+0x60), 2 bytes each (use r4<<1 directly; helpers clobber r1!)
        "add r0, r5, #0x40", "add.w r0, r0, r4, lsl #1",
        "bl fa_sat_pair",
        "add r0, r5, #0x60", "add.w r0, r0, r4, lsl #1",
        "bl fa_sat_pair",
        # Hue table A (+0x80) & B (+0xA0), 2 bytes each
        "add r0, r5, #0x80", "add.w r0, r0, r4, lsl #1",
        "bl fa_hue_pair",
        "add r0, r5, #0xA0", "add.w r0, r0, r4, lsl #1",
        "bl fa_hue_pair",
        "adds r4, #1", "cmp r4, #16", "blo fa_hs_lp",
        "movw r1, #%d" % PS_FAM_SIZE, "add r5, r5, r1",
        "subs r6, #1", "bne fa_hf_lp",

        # ---- PART 2: Tone Curve Descriptor Table (PS_DESC_RT_VA) ----
        "fa_tone:",
        "ldrb r4, [r11, #%d]" % S_FT_CONT_B,
        "cmp r4, #6", "bls fa_c_ok", "movs r4, #3",
        "fa_c_ok:", "subs r4, #3", "movs r0, #14", "mul r4, r0",  # r4 = c (-42..+42)
        "ldrb r5, [r11, #%d]" % S_FT_HI_B,
        "cmp r5, #6", "bls fa_h_ok", "movs r5, #3",
        "fa_h_ok:", "subs r5, #3", "mul r5, r0",                  # r5 = h (-42..+42)
        "ldrb r6, [r11, #%d]" % S_FT_SHAD_B,
        "cmp r6, #6", "bls fa_s_ok", "movs r6, #3",
        "fa_s_ok:", "subs r6, #3", "mul r6, r0",                  # r6 = sh (-42..+42)

        "orr r0, r4, r5", "orr r0, r0, r6",
        "cmp r0, #0", "bne fa_t_custom",
        # All neutral -> exact ROM restore of PS_DESC_RT_VA
        *S.mm("r1", PS_DESC_ROM_VA),
        *S.mm("r2", PS_DESC_RT_VA),
        *S.mm("r3", PS_DESC_BYTES // 4),
        "fa_drst:", "ldr r0, [r1], #4", "str r0, [r2], #4", "subs r3, #1", "bne fa_drst",
        "b fa_refresh",

        "fa_t_custom:",
        "str r4, [sp, #0x04]", "str r5, [sp, #0x08]", "str r6, [sp, #0x0C]",
        # Flip ping-pong buffer 0 <-> 1 to defeat 0x8413DDA0 pointer-equality cache!
        "ldr r0, [r10, #%d]" % flip_off,
        "eor r0, r0, #1", "str r0, [r10, #%d]" % flip_off,
        *S.mm("r1", PS_REC_COUNT * PS_REC_SLOT_SZ),
        "mul r0, r1",
        *S.mm("r1", PS_CBUF_VA),
        "add r8, r1, r0",                                         # r8 = cbuf[flip][0]
        "str r8, [sp, #0x10]",

        # Build all 43 custom 42 B tone records from ROM originals
        "movs r9, #0",                                            # r9 = rec_idx 0..42
        "fa_rec_lp:",
        "lsls r0, r9, #2", "ldr r4, [r10, r0]",                   # r4 = src ROM rec common VA (0x044Fxxxx)
        "orr r4, r4, #0x80000000",                                # r4 = runtime VA (0x844Fxxxx)
        "movs r0, #%d" % PS_REC_SLOT_SZ, "mul r0, r9, r0",
        "ldr r1, [sp, #0x10]", "add r5, r1, r0",                  # r5 = dst cbuf slot
        # Copy exact nibble layout bytes [0..13] (14 B)
        "movs r2, #0",
        "fa_hdr_cp:", "ldrb r0, [r4, r2]", "strb r0, [r5, r2]", "adds r2, #1", "cmp r2, #14", "blo fa_hdr_cp",
        # Stream 28 knots i = 0..27 (r6 = raw_y Q14, r7 = acc 0..255)
        "movs r6, #0", "movs r7, #0", "movs r2, #0",
        "fa_k_lp:",
        "add r3, r4, #14", "ldrb r0, [r3, r2]",
        "add r6, r6, r0, lsl #5",                                 # raw_y += 32 * r[14+i] (Q14)
        "mov r0, r6",
        "bl fa_tune_q14",                                         # r0 = tuned_y (0..16384)
        "adds r0, r0, #16", "lsrs r0, r0, #5",                    # t = (y + 16) >> 5
        "subs r1, r0, r7",                                        # d = t - acc
        "cmp r1, #0", "bge fa_d0", "movs r1, #0",
        "fa_d0:", "cmp r1, #255", "ble fa_d1", "movs r1, #255",
        "fa_d1:",
        "add r3, r5, #14", "strb r1, [r3, r2]",
        "add r7, r7, r1",                                         # acc += d
        "adds r2, #1", "cmp r2, #28", "blo fa_k_lp",
        "adds r9, #1", "cmp r9, #%d" % PS_REC_COUNT, "blo fa_rec_lp",

        # Update PS_DESC_RT_VA rows 0..44 (replace non-zero A/B/C/D with cbuf[flip][idx] common VA!)
        *S.mm("r4", PS_DESC_ROM_VA),
        *S.mm("r5", PS_DESC_RT_VA),
        "movs r6, #%d" % PS_DESC_ROWS,
        "fa_dw_lp:",
        "ldr r0, [r4, #0]", "str r0, [r5, #0]",                   # row id
        "ldr r0, [r4, #20]", "str r0, [r5, #20]",                 # ev-word
        "movs r7, #4",
        "fa_dp_lp:",
        "ldr r0, [r4, r7]",                                       # common VA (0x044Fxxxx)
        "cmp r0, #0", "beq fa_dp_st",
        "movs r2, #0",
        "fa_lu:",
        "lsls r3, r2, #2", "ldr r1, [r10, r3]",
        "cmp r1, r0", "beq fa_lu_ok",
        "adds r2, #1", "cmp r2, #%d" % PS_REC_COUNT, "blo fa_lu",
        "b fa_dp_st",                                             # miss -> keep original common VA
        "fa_lu_ok:",
        "movs r1, #%d" % PS_REC_SLOT_SZ, "mul r0, r2, r1",
        "ldr r1, [sp, #0x10]", "add r0, r1, r0",
        "bic r0, r0, #0x80000000",                                # runtime -> common VA (0x047Dxxxx)
        "fa_dp_st:", "str r0, [r5, r7]",
        "adds r7, #4", "cmp r7, #20", "blo fa_dp_lp",
        "adds r4, #24", "adds r5, #24",
        "subs r6, #1", "bne fa_dw_lp",

        # ---- PART 3: Clean D-cache (SMP + 0x04/0x84 alias coherency) + G95 dirty words ----
        "fa_refresh:",
        *S.mm("r12", DCACHE_CLEAN),
        *S.mm("r0", PS_FAM_RT_VA & ~0x3F),
        *S.mm("r1", ((PS_FAM_RT_VA + PS_FAM_BYTES + 0x3F) & ~0x3F) - (PS_FAM_RT_VA & ~0x3F)),
        "blx r12",
        *S.mm("r12", DCACHE_CLEAN),
        *S.mm("r0", PS_CBUF_VA & ~0x3F),
        *S.mm("r1", ((PS_CBUF_VA + PS_CBUF_BYTES + 0x3F) & ~0x3F) - (PS_CBUF_VA & ~0x3F)),
        "blx r12",
        *S.mm("r12", DCACHE_CLEAN),
        *S.mm("r0", PS_DESC_RT_VA & ~0x3F),
        *S.mm("r1", ((PS_DESC_RT_VA + PS_DESC_BYTES + 0x3F) & ~0x3F) - (PS_DESC_RT_VA & ~0x3F)),
        "blx r12",
        *S.mm("r0", PS_DIRTY_SET_VA), "ldrh r1, [r0]", "orr r1, r1, #0x40", "strh r1, [r0]",
        *S.mm("r0", PS_DIRTY_REQ_VA), "ldrh r1, [r0]", "orr r1, r1, #0x01", "strh r1, [r0]",
        "add sp, #0x24", "pop {r0-r11, pc}",

        # ---- Helper: scale 2 bytes at [r0] by r3 (70..130) / 100, clamp 0..255 (clobbers r0, r1, r2) ----
        "fa_sat_pair:",
        "ldrb r1, [r0]", "mul r1, r3", "movw r2, #5243", "mul r1, r2", "lsrs r1, r1, #19",
        "cmp r1, #255", "bls fsp1", "movs r1, #255",
        "fsp1:", "strb r1, [r0]",
        "ldrb r1, [r0, #1]", "mul r1, r3", "mul r1, r2", "lsrs r1, r1, #19",
        "cmp r1, #255", "bls fsp2", "movs r1, #255",
        "fsp2:", "strb r1, [r0, #1]",
        "bx lr",

        # ---- Helper: add signed r7 to 2 signed bytes at [r0], clamp -128..127 ----
        "fa_hue_pair:",
        "ldrsb r1, [r0]", "add r1, r1, r7",
        "cmp r1, #127", "ble fhp1a", "movs r1, #127",
        "fhp1a:", "cmn r1, #128", "bge fhp1b", "mvn r1, #127",
        "fhp1b:", "strb r1, [r0]",
        "ldrsb r1, [r0, #1]", "add r1, r1, r7",
        "cmp r1, #127", "ble fhp2a", "movs r1, #127",
        "fhp2a:", "cmn r1, #128", "bge fhp2b", "mvn r1, #127",
        "fhp2b:", "strb r1, [r0, #1]",
        "bx lr",

        # ---- Helper: exact GX80 feat.c Q14 tune(y) (r0 = y 0..16384; [sp+4..0xC]=c,h,sh; preserves r2..r11!) ----
        "fa_tune_q14:",
        "push {r2, r3, r4, r5, lr}",
        "cmp r0, #0", "bge ftq_lo", "movs r0, #0",
        "ftq_lo:", "movw r1, #16384", "cmp r0, r1", "ble ftq_c", "mov r0, r1",
        # Contrast: pivot 7373, s = ((((y-7373)*y)>>14)*(16384-y))>>14; y += (s*c*2*1311)>>16
        "ftq_c:",
        "ldr r4, [sp, #0x18]",                                    # [orig sp+0x04] (+20 B push)
        "cmp r4, #0", "beq ftq_sh",
        "movw r2, #7373", "subs r3, r0, r2", "mul r3, r0", "asrs r3, r3, #14",
        "subs r2, r1, r0", "mul r3, r2", "asrs r3, r3, #14",
        "mul r3, r4", "lsls r3, r3, #1", "movw r2, #1311", "mul r3, r2", "asrs r3, r3, #16",
        "add r0, r0, r3",
        "cmp r0, #0", "bge ftq_c1", "movs r0, #0",
        "ftq_c1:", "cmp r0, r1", "ble ftq_sh", "mov r0, r1",
        # Shadows: s = (((((y*n)>>14)*n)>>14)*n)>>14; y += (s*sh*3*1311)>>16
        "ftq_sh:",
        "ldr r4, [sp, #0x20]",                                    # [orig sp+0x0C]
        "cmp r4, #0", "beq ftq_hi",
        "subs r2, r1, r0",                                        # n
        "mul r3, r0, r2", "lsrs r3, r3, #14",
        "mul r3, r2", "lsrs r3, r3, #14",
        "mul r3, r2", "lsrs r3, r3, #14",
        "movs r2, #3", "mul r3, r4", "mul r3, r2", "movw r2, #1311", "mul r3, r2", "asrs r3, r3, #16",
        "add r0, r0, r3",
        "cmp r0, #0", "bge ftq_s1", "movs r0, #0",
        "ftq_s1:", "cmp r0, r1", "ble ftq_hi", "mov r0, r1",
        # Highlights: s = (((((y*y)>>14)*y)>>14)*n)>>14; y += (s*h*3*1311)>>16
        "ftq_hi:",
        "ldr r4, [sp, #0x1C]",                                    # [orig sp+0x08]
        "cmp r4, #0", "beq ftq_done",
        "subs r2, r1, r0",                                        # n
        "mul r3, r0, r0", "lsrs r3, r3, #14",
        "mul r3, r0", "lsrs r3, r3, #14",
        "mul r3, r2", "lsrs r3, r3, #14",
        "movs r2, #3", "mul r3, r4", "mul r3, r2", "movw r2, #1311", "mul r3, r2", "asrs r3, r3, #16",
        "add r0, r0, r3",
        "cmp r0, #0", "bge ftq_h1", "movs r0, #0",
        "ftq_h1:", "cmp r0, r1", "ble ftq_done", "mov r0, r1",
        "ftq_done:",
        "pop {r2, r3, r4, r5, pc}",
    ]
    code = S.assemble(src, FILM_APPLY_VA, "film_apply_v133")
    assert len(code) <= FILM_FN_MAX, (len(code), FILM_FN_MAX)
    return code


def build_installer_v133(*args) -> bytes:
    """Init cold-boot Film Fine-Tune neutral defaults (Cont/Hi/Shad/Sat=3, HSL=0) + v13.0 S_ND_AUTO_B=1."""
    src_text = inspect.getsource(V130.build_installer_v130)
    old_n = 'f\'    _n = _o + \\\' "strb r0, [r5, #{S_ND_AUTO_B}]",\\\'\''
    new_n = (
        'f\'    _n = _o + \\\' "strb r0, [r5, #{S_ND_AUTO_B}]", '
        '"movs r0, #3", "strb r0, [r5, #{S_FT_CONT_B}]", "strb r0, [r5, #{S_FT_HI_B}]", '
        '"strb r0, [r5, #{S_FT_SHAD_B}]", "strb r0, [r5, #{S_FT_SAT_B}]", '
        '"movs r0, #0", "strb r0, [r5, #{S_FT_HSL_B}]",\\\'\\n\''
    )
    # Match exact line in V130.build_installer_v130 source!
    old_n = 'f\'    _n = _o + \\\' "strb r0, [r5, #{S_ND_AUTO_B}]",\\\'\\n\''
    assert old_n in src_text, "Missing installer_v130 anchor"
    src_text = src_text.replace(old_n, new_n + "\n", 1)
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_installer_v130"](*args)


def build_draw_v133(sym: dict[str, int]) -> bytes:
    """Add Page 9 (微调与预设, 6 rows) cleanly right after Page 8 patches inside draw_v120."""
    src_text = inspect.getsource(V130.build_draw_v130)
    # Inject right after Page 8's `for _o, _n in _p8_patches:` loop (so all V81/V120/V130 labels exist!)
    old_p8_loop = (
        '        \'    for _o, _n in _p8_patches:\\n\'\n'
        '        \'        assert _o in src_text, f"Missing Page 8 draw anchor: {_o}"\\n\'\n'
        '        \'        src_text = src_text.replace(_o, _n, 1)\''
    )
    # Actually V130.build_draw_v130 modifies V120.build_draw_v120's source string directly;
    # patch at `src_text.replace('    ns = dict(globals())\n    exec(src_text, ns)', ...)`!
    old_anchor = '    ns = dict(globals())\n    ns["_V130_OLD_P4"] = old_r12_p4'
    new_anchor = (
        '    _p8_end = "    for _o, _n in _p8_patches:\\n        assert _o in src_text, f\\"Missing Page 8 draw anchor: {_o}\\"\\n        src_text = src_text.replace(_o, _n, 1)"\n'
        '    assert _p8_end in src_text, "Missing Page 8 loop anchor in V120 draw"\n'
        '    src_text = src_text.replace(\n'
        '        _p8_end,\n'
        '        _p8_end + "\\n    for _o9, _n9 in _V133_DRAW_P9:\\n        assert _o9 in src_text, f\\"Missing P9 draw: {_o9}\\"\\n        src_text = src_text.replace(_o9, _n9, 1)",\n'
        '        1,\n'
        '    )\n'
        '    ns = dict(globals())\n'
        '    ns["_V133_DRAW_P9"] = _V133_DRAW_P9\n'
        '    ns["_V130_OLD_P4"] = old_r12_p4'
    )
    assert old_anchor in src_text, "Missing V130 draw ns anchor"
    src_text = src_text.replace(old_anchor, new_anchor, 1)

    # Minimal clean Page 9 patches (scrollbar, counter, footer, cs, ac, lp, dva, dvg, rlp all reuse V81's 6-row defaults!)
    p9_list = [
        # 1. Header -> hdr_ft
        ('"cmp r0, #8", "beq hdr_p8",',
         '"cmp r0, #9", "beq hdr_p9", "cmp r0, #8", "beq hdr_p8",'),
        ('"hdr_p8:",',
         '"hdr_p9:", *S.mm("r2", sym["hdr_ft"]), "b hdr_go",\n        "hdr_p8:",'),
        # 2. Right help card -> hft_l0/l1/l2 (reuses V81's exact h_dr:!)
        ('"cmp r0, #3", "beq h_p3", "cmp r0, #4", "beq h_p4", "b h_p5",',
         '"cmp r0, #3", "beq h_p3", "cmp r0, #4", "beq h_p4", "cmp r0, #9", "beq h_p9", "b h_p5",'),
        ('"h_p5:",',
         '"h_p9:", *S.mm("r4", sym["hft_l0"]), *S.mm("r5", sym["hft_l1"]), *S.mm("r6", sym["hft_l2"]), "b h_dr",\n        "h_p5:",'),
        # 3. Row labels -> ft0..ft5
        ('"cmp r0, #8", "beq lbl_p8",',
         '"cmp r0, #8", "beq lbl_p8", "cmp r0, #9", "beq lbl_p9",'),
        ('"lbl_p8:",',
         '"lbl_p9:", '
         '"cmp r8, #0", "beq lft0", "cmp r8, #1", "beq lft1", "cmp r8, #2", "beq lft2", '
         '"cmp r8, #3", "beq lft3", "cmp r8, #4", "beq lft4", *S.mm("r2", sym["ft5"]), "b lbl_pal",\n        '
         '"lft0:", *S.mm("r2", sym["ft0"]), "b lbl_pal",\n        '
         '"lft1:", *S.mm("r2", sym["ft1"]), "b lbl_pal",\n        '
         '"lft2:", *S.mm("r2", sym["ft2"]), "b lbl_pal",\n        '
         '"lft3:", *S.mm("r2", sym["ft3"]), "b lbl_pal",\n        '
         '"lft4:", *S.mm("r2", sym["ft4"]), "b lbl_pal",\n        '
         '"lbl_p8:",'),
        # 4. Row values -> t7_ptrs / sat_ptrs / hsl_ptrs / dr_chev
        ('"cmp r0, #8", "beq val_p8",',
         '"cmp r0, #8", "beq val_p8", "cmp r0, #9", "beq val_p9",'),
        ('"val_p8:",',
         '"val_p9:", '
         '"cmp r8, #0", "beq vft_c", "cmp r8, #1", "beq vft_h", "cmp r8, #2", "beq vft_s", '
         '"cmp r8, #3", "beq vft_sat", "cmp r8, #4", "beq vft_hsl", "b dr_chev",\n        '
         f'"vft_c:", "ldrb r0, [r11, #{S_FT_CONT_B}]", *S.mm("r2", sym["t7_ptrs"]), "ldr.w r2, [r2, r0, lsl #2]", "cmp r0, #3", "bne dr_val_amb", "b dr_val_gray",\n        '
         f'"vft_h:", "ldrb r0, [r11, #{S_FT_HI_B}]", *S.mm("r2", sym["t7_ptrs"]), "ldr.w r2, [r2, r0, lsl #2]", "cmp r0, #3", "bne dr_val_amb", "b dr_val_gray",\n        '
         f'"vft_s:", "ldrb r0, [r11, #{S_FT_SHAD_B}]", *S.mm("r2", sym["t7_ptrs"]), "ldr.w r2, [r2, r0, lsl #2]", "cmp r0, #3", "bne dr_val_amb", "b dr_val_gray",\n        '
         f'"vft_sat:", "ldrb r0, [r11, #{S_FT_SAT_B}]", *S.mm("r2", sym["sat_ptrs"]), "ldr.w r2, [r2, r0, lsl #2]", "cmp r0, #3", "bne dr_val_amb", "b dr_val_gray",\n        '
         f'"vft_hsl:", "ldrb r0, [r11, #{S_FT_HSL_B}]", *S.mm("r2", sym["hsl_ptrs"]), "ldr.w r2, [r2, r0, lsl #2]", "cmp r0, #0", "bne dr_val_amb", "b dr_val_gray",\n        '
         '"val_p8:",'),
    ]
    ns = dict(globals())
    ns["_V133_DRAW_P9"] = p9_list
    exec(src_text, ns)
    return ns["build_draw_v130"](sym)


def build_key_stub_v133(sym: dict[str, int]) -> bytes:
    """Wire Page 1 Row 5 -> Page 9 (微调与预设), Page 9 Rows 0..4 -> SP 8..12, Row 5 -> save preset,
    Sub-Picker flag bit 3 (0x08) -> `bl FILM_APPLY_VA`, and Reset All -> restore neutral + `bl FILM_APPLY_VA`."""
    src = inspect.getsource(V130.build_key_stub_v130)
    # 1) Exact source-order BL list update (+FILM_APPLY_VA at ksp_a3 and +FILM_APPLY_VA at kt_rst)!
    old_rep = '.replace(old_b2, new_b2, 1)'
    new_rep = (
        '.replace(old_b2, new_b2, 1).replace('
        '"VID_APPLY_VA, VID_APPLY_VA, VID_APPLY_VA, AE_NIGHT_VA, VID_APPLY_VA,", '
        '"VID_APPLY_VA, VID_APPLY_VA, VID_APPLY_VA, AE_NIGHT_VA, FILM_APPLY_VA, VID_APPLY_VA,", 1)'
    )
    old_b2 = 'new_b2 = "         LIVEND_VA, VID_APPLY_VA, AE_NIGHT_VA, REDRAW_VA, ERASE_VA, VIS_REAP_VA]"'
    new_b2 = 'new_b2 = "         LIVEND_VA, FILM_APPLY_VA, VID_APPLY_VA, AE_NIGHT_VA, REDRAW_VA, ERASE_VA, VIS_REAP_VA]"'
    assert old_rep in src and old_b2 in src, "Missing BL list anchor in V130.build_key_stub_v130"
    src = src.replace(old_rep, new_rep, 1).replace(old_b2, new_b2, 1)

    # 2) Inject our key patches inside `_apply_v130_key_patches` right before `return s`
    old_ret = "        return s\n"
    inject = (
        '        # v13.3: Page 9 dispatch\n'
        '        _od = \'"ldr r2, [r3, #%d]" % V2.S_PAGE, "cmp r2, #8", "beq k_sp",\'\n'
        '        _nd = \'"ldr r2, [r3, #%d]" % V2.S_PAGE, "cmp r2, #8", "beq k_sp", "cmp r2, #9", "beq k_ft",\'\n'
        '        assert _od in s, "Missing Page 8 dispatch anchor"\n'
        '        s = s.replace(_od, _nd, 1)\n'
        '        # v13.3: Page 1 Row 5 (`kf_sav:`) -> open Page 9 (`微调与预设`, Row 0)\n'
        '        _okf = (\n'
        '            \'"kf_sav:",\\n\'\n'
        '            \'        "movs r2, #1", "strb r2, [r3, #%d]" % S_PRE_RET_B, "movs r2, #7", "str r2, [r3, #%d]" % V2.S_PAGE,\\n\'\n'
        '            \'        "movs r2, #0", *S.mm("r6", PRE_SEL_VA), "str r2, [r6]", *S.mm("r6", PRE_SCROLL_VA), "str r2, [r6]", "b do_rd",\'\n'
        '        )\n'
        '        _nkf = (\n'
        '            \'"kf_sav:",\\n\'\n'
        '            \'        "movs r2, #9", "str r2, [r3, #%d]" % V2.S_PAGE,\\n\'\n'
        '            \'        "movs r2, #0", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",\\n\'\n'
        '            \'        "k_ft:",\\n\'\n'
        '            \'        "tst r5, #0x1", "bne kft_bk",\\n\'\n'
        '            \'        "tst r5, #0x12", "beq move_6",\\n\'\n'
        '            \'        "ldr r2, [r3, #%d]" % V2.S_ROW,\\n\'\n'
        '            \'        "cmp r2, #0", "beq kft_0", "cmp r2, #1", "beq kft_1", "cmp r2, #2", "beq kft_2",\\n\'\n'
        '            \'        "cmp r2, #3", "beq kft_3", "cmp r2, #4", "beq kft_4", "b kft_sav",\\n\'\n'
        '            \'        "kft_0:", "movs r0, #8", "b open_sp",\\n\'\n'
        '            \'        "kft_1:", "movs r0, #9", "b open_sp",\\n\'\n'
        '            \'        "kft_2:", "movs r0, #10", "b open_sp",\\n\'\n'
        '            \'        "kft_3:", "movs r0, #11", "b open_sp",\\n\'\n'
        '            \'        "kft_4:", "movs r0, #12", "b open_sp",\\n\'\n'
        '            \'        "kft_sav:",\\n\'\n'
        '            \'        "movs r2, #1", "strb r2, [r3, #%d]" % S_PRE_RET_B, "movs r2, #7", "str r2, [r3, #%d]" % V2.S_PAGE,\\n\'\n'
        '            \'        "movs r2, #0", *S.mm("r6", PRE_SEL_VA), "str r2, [r6]", *S.mm("r6", PRE_SCROLL_VA), "str r2, [r6]", "b do_rd",\\n\'\n'
        '            \'        "kft_bk:", "movs r2, #1", "str r2, [r3, #%d]" % V2.S_PAGE,\\n\'\n'
        '            \'        "movs r2, #5", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",\'\n'
        '        )\n'
        '        assert _okf in s, "Missing kf_sav anchor in key_stub"\n'
        '        s = s.replace(_okf, _nkf, 1)\n'
        '        # v13.3: Sub-Picker flag bit 3 (0x08) -> bl FILM_APPLY_VA (fix beq ksp_a3!)\n'
        '        _oa2 = \'"ksp_a2:", "tst r7, #2", "beq ksp_back", f"bl #{AE_NIGHT_VA:#x}",\'\n'
        f'        _na2 = \'"ksp_a2:", "tst r7, #2", "beq ksp_a3", f"bl #{{AE_NIGHT_VA:#x}}",\\n        "ksp_a3:", "tst r7, #8", "beq ksp_back", "bl #{FILM_APPLY_VA:#x}",\'\n'
        '        assert _oa2 in s, "Missing ksp_a2 anchor"\n'
        '        s = s.replace(_oa2, _na2, 1)\n'
        '        # v13.3: Reset All -> restore Film Fine-Tune neutral + call FILM_APPLY_VA\n'
        '        _orst = f\'"movs r0, #0", "bl #{LIVEND_VA:#x}",\'\n'
        f'        _nrst = _orst + \'\\n        "movs r2, #3", "strb r2, [r3, #{S_FT_CONT_B}]", "strb r2, [r3, #{S_FT_HI_B}]", "strb r2, [r3, #{S_FT_SHAD_B}]", "strb r2, [r3, #{S_FT_SAT_B}]", "movs r2, #0", "strb r2, [r3, #{S_FT_HSL_B}]", "bl #{FILM_APPLY_VA:#x}",\'\n'
        '        assert _orst in s, "Missing LIVEND_VA reset anchor"\n'
        '        _idx = s.rfind(_orst)\n'
        '        s = s[:_idx] + _nrst + s[_idx + len(_orst):]\n'
        + old_ret
    )
    assert old_ret in src, "Missing return s anchor in V130.build_key_stub_v130"
    src = src.replace(old_ret, inject, 1)
    ns = dict(globals())
    exec(src, ns)
    return ns["build_key_stub_v130"](sym)


def main() -> None:
    global FONT_SLOT_BYTES, FONT_VA, FONT_TAG_VA, FONT_BYTES, FONT_NGLYPHS
    global FONT_GLYPHS_OFF, FONT_CRC32, FONT_FILE_BYTES
    os.makedirs(OUT_DIR, exist_ok=True)
    A.selftest()

    # Sync relocated DATA_OFF/DATA_MAX/DATA_VA into inherited modules BEFORE building strings!
    for mod in (V2, V3, V120, V123, V130, V1302, V131, V132):
        for name in ("DATA_OFF", "DATA_MAX", "DATA_VA", "RESERVE_OFF", "RESERVE_MAX"):
            if hasattr(mod, name):
                setattr(mod, name, globals()[name])

    # Build Font v2 strings & bitmaps (with expanded 12,288 B DATA section!)
    widths_padded, glyph_bitmaps, data_sec, sym, n_glyphs, seen, rs, n_slots, glyphs_off = build_v133_strings_and_font()
    font_file, font_payload, glyphs_off_chk, crc = V131.build_font_file_v2(widths_padded, glyph_bitmaps, n_slots)
    assert glyphs_off_chk == glyphs_off
    FONT_SLOT_BYTES, FONT_VA, FONT_TAG_VA = V131.compute_font_layout_v2(len(font_payload))
    FONT_BYTES, FONT_NGLYPHS, FONT_GLYPHS_OFF = len(font_payload), n_slots, glyphs_off
    FONT_CRC32, FONT_FILE_BYTES = crc, len(font_file)
    assert GYRO_BUF_VA + GYRO_CLR_BYTES <= FONT_VA - 0x500, "Gyro buffer must keep >= 1.25 KiB guard below FONT_VA"

    # Re-sync font constants into V131/V132 for inherited builders
    for _k in ("FONT_SLOT_BYTES", "FONT_VA", "FONT_TAG_VA", "FONT_BYTES", "FONT_NGLYPHS",
               "FONT_GLYPHS_OFF", "FONT_CRC32", "FONT_FILE_BYTES", "DATA_OFF", "DATA_MAX", "DATA_VA"):
        setattr(V131, _k, globals()[_k])
        setattr(V132, _k, globals()[_k])
    _exec_with_v133(V131._sync_vas)()

    # Extract factory PS_FAM_ROM, PS_DESC_ROM, and 43 unique tone recs from 03_program.bin
    fam_rom, desc_rom, uniq_recs = _extract_ps_tables()
    film_tab = _build_film_tables(uniq_recs)

    # Verify card/help width budgets using externalized widths[]
    def px_w(txt: str) -> int:
        return sum(widths_padded[seen[ch]] for ch in txt)
    max_card_px, max_card_k = 0, ""
    for k, v in rs.items():
        if k.startswith(("hh", "hf", "hv", "ho", "he", "ht", "hft", "f24_", "vm5h")) and k[-2:] in ("_0", "_1", "_2"):
            w = px_w(v)
            if w > max_card_px:
                max_card_px, max_card_k = w, f"{k}={v!r}"
            assert w <= 240, f"Right-card overflow ({w} > 240 px): {k}={v!r}"

    # Verify firmware anchors
    _prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    _pb   = open(os.path.join(BASE, "firmware/decoded/05_postboot1.bin"), "rb").read()
    assert all(b == 0xFF for b in _prog[PAD_FILE_OFF:A.PROGRAM_TAIL_FILE_OFF])
    assert struct.unpack_from("<I", _prog, 0x31C78C)[0] == ST_S2_VA
    assert struct.unpack_from("<I", _prog, 0x31C7A8)[0] == ME_PROMPT_VA
    assert struct.unpack_from("<I", _prog, 0x31C7B0)[0] + 0x41B == ME_LIMIT_VA
    assert struct.unpack_from("<I", _prog, 0x31C8E0)[0] == ME_SEL_VA
    assert struct.unpack_from("<HH", _prog, 0x38B578) == (0xFBB0, 0xF0F1)
    assert struct.unpack_from("<2I", _pb, NAT_LPCM_STR_OFF) == (NAT_LPCM_ORIG_W0, NAT_LPCM_ORIG_W1)
    assert struct.unpack_from("<I", _prog, 0x2C4164)[0] == BIS_PTR_BASE_VA
    assert struct.unpack_from("<I", _prog, 0x3D8398)[0] == BIS_FLAG_A_VA
    assert struct.unpack_from("<I", _prog, 0x25A2CC)[0] == BIS_FLAG_B_VA
    assert struct.unpack_from("<I", _prog, 0x185C50)[0] == PS_DESC_COMM_VA
    assert struct.unpack_from("<I", _prog, 0x33C910)[0] == PS_FAM_COMM_VA
    assert struct.unpack_from("<I", _prog, 0x347020)[0] == 0x06392DA8
    assert struct.unpack_from("<I", _prog, 0x347034)[0] == 0x03EA0000

    # Assemble 10 hooks (ZERO new firmware hooks!)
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
    build_sync     = _exec_with_v133(V120.build_sync_v120)
    build_vid_app  = _exec_with_v133(V123.build_vid_apply_v123)
    build_fw4k     = _exec_with_v133(V123.build_fw4k_hook_v123)
    build_sscan    = _exec_with_v133(V120.build_sscan_hook_v120)
    build_nat_vis  = _exec_with_v133(V120.build_nat_vis_hook_v120)
    build_idgen    = _exec_with_v133(V120.build_idgen_v120)
    build_lut_read = _exec_with_v133(V120.build_lut_pack_read_v120)
    build_font_uh  = _exec_with_v133(V120.build_font_unhook_v120)
    build_font_rd  = _exec_with_v133(V131.build_font_read_v131)
    build_font_blk = lambda: build_font_rd().ljust(UNHOOK_OFF_IN_BLOCK, b"\x00") + build_font_uh()
    build_ta_tramp = _exec_with_v133(V131.build_text_aa_tramp_v131)
    build_ta_v131  = _exec_with_v133(V131.build_text_aa_v131)
    build_bg_tramp = _exec_with_v133(V132.build_bg_task_tramp_v132)
    build_bg_v132  = _exec_with_v133(V132.build_bg_task_v132)
    build_gyro_tk  = _exec_with_v133(V132.build_gyro_tick_v132)

    parts = [
        ("installer_v133",    build_installer_v133(new_key, new_fb, new_live, new_still, new_vis, new_touch, new_sscan, new_fw4k, new_nat1, new_nat2), INST_OFF, INST_MAX),
        ("fs_write",          V2.build_fs_write(),                 FS_WRITE_OFF,    FS_WRITE_MAX),
        ("cfg_read_v130",     V73.build_cfg_read_v73(),            CFG_READ_OFF,    CFG_READ_MAX),
        ("sync_v130",         build_sync(),                        SYNC_OFF,        SYNC_MAX),
        ("helper",            V2.build_helper(),                   HELPER_OFF,      HELPER_MAX),
        ("tramp",             V2.build_tramp(),                    TRAMP_OFF,       TRAMP_MAX),
        ("swap_v96",          V96.build_swap_v96(),                SWAP_OFF,        SWAP_MAX),
        ("text_aa_tramp",     build_ta_tramp(),                    TEXT_OFF,        TEXT_MAX),
        ("toggle",            V31.build_toggle_pill_30(),          TOGGLE_OFF,      TOGGLE_MAX),
        ("fmt_u32_v81",       V81.build_fmt_u32_v81(sym),          FMT_U32_OFF,     FMT_U32_MAX),
        ("draw_v133",         build_draw_v133(sym),                DRAW_OFF,        DRAW_MAX),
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
        ("live_tramp",        V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt133"),  LIVE_TRAMP_OFF,  LIVE_TRAMP_MAX),
        ("still_tramp",       V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st133"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub_v97",      V97.build_lut_stub_v97(sym),         LUT_STUB_OFF,    LUT_STUB_MAX),
        ("key_stub_v133",     build_key_stub_v133(sym),            KEY_STUB_OFF,    KEY_STUB_MAX),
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
        ("bg_task_v132",      build_bg_v132(),                     BG_V132_OFF,     BG_V132_MAX),
        ("gyro_tick_v132",    build_gyro_tk(),                     GYRO_TICK_OFF,   GYRO_TICK_MAX),
        ("data_v133",         data_sec,                            DATA_OFF,        DATA_MAX),
        ("film_apply_v133",   build_film_apply_v133(),             FILM_FN_OFF,     FILM_FN_MAX),
        ("film_tab_v133",     film_tab,                            FILM_TAB_OFF,    FILM_TAB_MAX),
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
    img[PATH_FONT_VA - PLUGIN_LOAD:PATH_FONT_VA - PLUGIN_LOAD + len(PATH_FONT)] = PATH_FONT
    img[PATH_FONTLOG_VA - PLUGIN_LOAD:PATH_FONTLOG_VA - PLUGIN_LOAD + len(PATH_FONTLOG)] = PATH_FONTLOG
    img[GYRO_PATH_OFF:GYRO_PATH_OFF + len(PATH_GYRO)] = PATH_GYRO
    assert not any(img[GYRO_BSS_OFF:GYRO_BSS_OFF + GYRO_BSS_MAX])
    assert not any(img[RESERVE_OFF:FILMS_OFF])
    assert not any(img[WIDTH_OFF:WIDTH_OFF + WIDTH_MAX])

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
        "version": "NOVA v13.3-zh",
        "path": OUT,
        "size": len(blob),
        "sha256": sha,
        "state_va": hex(STATE_VA),
        "state_magic": "N13H",
        "plugin_load": hex(PLUGIN_LOAD),
        "font": {
            "version": FONT_V2_VER, "path": OUT_FONT, "size": len(font_file), "sha256": fsha,
            "payload_bytes": FONT_BYTES, "n_slots": FONT_NGLYPHS, "n_glyphs": n_glyphs,
            "max_glyphs": FONT_V2_MAX_GLYPHS, "glyphs_off": FONT_GLYPHS_OFF,
            "payload_crc32": f"{FONT_CRC32:08x}", "va": hex(FONT_VA), "tag_va": hex(FONT_TAG_VA),
            "tag_magic": "NVF2", "slot_bytes": FONT_SLOT_BYTES,
            "free_pad_bytes": FONT_VA - PAD_LO_VA,
            "free_pad_glyphs": (FONT_VA - PAD_LO_VA) // (FONT_GLYPH_SZ + 1),
        },
        "film_finetune": {
            "apply_va": hex(FILM_APPLY_VA),
            "tab_va": hex(FILM_TAB_VA),
            "ps_fam_rom_va": hex(PS_FAM_ROM_VA),
            "ps_desc_rom_va": hex(PS_DESC_ROM_VA),
            "ps_cbuf_va": hex(PS_CBUF_VA),
            "ps_cbuf_cm": hex(PS_CBUF_CM),
            "ps_desc_rt_va": hex(PS_DESC_RT_VA),
            "ps_fam_rt_va": hex(PS_FAM_RT_VA),
            "ps_dirty_set_va": hex(PS_DIRTY_SET_VA),
            "ps_dirty_req_va": hex(PS_DIRTY_REQ_VA),
            "s_cont_b": S_FT_CONT_B, "s_hi_b": S_FT_HI_B, "s_shad_b": S_FT_SHAD_B,
            "s_sat_b": S_FT_SAT_B, "s_hsl_b": S_FT_HSL_B,
            "uniq_tone_recs": len(uniq_recs),
        },
        "gyro_probe": {
            "bg_v132_va": hex(BG_V132_VA), "tick_va": hex(GYRO_TICK_VA),
            "path_va": hex(GYRO_PATH_VA), "bss_va": hex(GYRO_BSS_VA),
            "buf_va": hex(GYRO_BUF_VA), "clr_bytes": GYRO_CLR_BYTES,
            "guard_lo_bytes": GYRO_BUF_VA - PAD_LO_VA,
            "guard_hi_bytes": FONT_VA - (GYRO_BUF_VA + GYRO_CLR_BYTES),
            "sd_path": "A:\\G95GYRO.BIN",
        },
        "max_card_px": max_card_px, "max_card_key": max_card_k,
        "data_relocated": {"off": hex(DATA_OFF), "len": len(data_sec), "max": DATA_MAX, "free": DATA_MAX - len(data_sec)},
        "reserve_free": RESERVE_MAX,
        "budget": budget,
    }
    json.dump(meta, open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8"), indent=2, ensure_ascii=False)

    print(f"BUILT NOVA v13.3-zh: {OUT} ({len(blob)} B, sha256={sha[:12]}...)")
    print(f"  G95FONT.BIN v2 : {OUT_FONT} ({len(font_file)} B, sha256={fsha[:12]}..., {n_glyphs}/{FONT_V2_MAX_GLYPHS} glyphs)")
    print(f"  DATA relocated : {DATA_OFF:#x} -> {len(data_sec)}/{DATA_MAX} B (free {DATA_MAX - len(data_sec):,} B!)")
    print(f"  film_apply_v133: {budget['film_apply_v133']['len']}/{budget['film_apply_v133']['max']} B (free {budget['film_apply_v133']['free']})")
    print(f"  draw_v133      : {budget['draw_v133']['len']}/{budget['draw_v133']['max']} B (free {budget['draw_v133']['free']})")
    print(f"  key_stub_v133  : {budget['key_stub_v133']['len']}/{budget['key_stub_v133']['max']} B (free {budget['key_stub_v133']['free']})")
    print(f"  gyro guard     : lo={GYRO_BUF_VA - PAD_LO_VA} B, hi={FONT_VA - (GYRO_BUF_VA + GYRO_CLR_BYTES)} B")
    print(f"  reserve free   : {RESERVE_MAX:,} B | max_card={max_card_px}/240px ({max_card_k})")


if __name__ == "__main__":
    main()
