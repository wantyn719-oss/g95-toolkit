#!/usr/bin/env python3
"""G95 NOVA v13.16-zh — per-slot names + 3-line help descriptions + descender glyph fix.

Adds a small names file reader + wrapper around LUT_READ; the 24 film-name pointers
are redirected to writable 48-byte name buffers. If G95NAMES.BIN is absent/invalid,
G95NAMES.BIN v2 adds 24x3 short descriptions used by the Page-6 help card; v1 remains readable.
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
import g95_nova_v3_1_zh_build as V31                              # noqa: E402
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
import g95_nova_v13_8_zh_build as V138                            # noqa: E402
from g95_nova_v13_8_zh_build import *                             # noqa: F401,F403,E402
_rec_slot_asm = V138._rec_slot_asm

OUT_DIR  = os.path.join(BASE, "artifacts/plugins/nova_v13_16_zh_desc")
OUT      = os.path.join(OUT_DIR, "G95LDR.BIN")
OUT_FONT = os.path.join(OUT_DIR, "G95FONT.BIN")

STATE_MAGIC = int.from_bytes(b"N13N", "little")                   # clean cold reload over N13M

# ---- RCP2 v2 (`A:\G95REC.BIN`, 208 B single LOWBUF chunk; backwards-loads 148 B RCP1 v1!) ----
PRE_SLOTS        = 12
REC_FILE_SZ_V1   = 148
REC_CRC_OFF_V1   = 144
REC_MAGIC_V1     = int.from_bytes(b"RCP1", "little")

REC_FILE_SZ      = 208                                            # 16 + 125 + 60 + 3 pad + 4 crc32 (<= 328 B!)
REC_CRC_OFF      = 204
REC_MAGIC        = int.from_bytes(b"RCP2", "little")
REC_INIT_MAGIC   = int.from_bytes(b"RC2M", "little")
REC_VER          = 2

REC_BSS_SZ       = 0xE0                                           # 224 B (0x847C0F20..0x847C0FFF)
RC_PRE_TAB       = 0x98                                           # 12 * 5 = 60 B (0x98..0xD4 <= 0xE0)
assert STATE_VA + S_FT_HSL_B < REC_BSS_VA and REC_BSS_VA + REC_BSS_SZ < ID_LUT_VA
assert RC_TAB + REC_SLOTS * REC_BYTES <= RC_PRE_TAB and RC_PRE_TAB + PRE_SLOTS * REC_BYTES <= REC_BSS_SZ

# ---- Carve expanded REC_IO + REC_PRE_SAVE + REC_PRE_LOAD from RESERVE ----
REC_IO_OFF       = V138.REC_IO_OFF                                # 0xD890
REC_IO_MAX       = 0x0480                                         # 1,152 B (RCP2 + RCP1 migration!)
REC_IO_VA        = PLUGIN_LOAD + REC_IO_OFF

REC_PRE_SAVE_OFF = REC_IO_OFF + REC_IO_MAX                        # 0xDD10
REC_PRE_SAVE_MAX = 0x00C0                                         # 192 B
REC_PRE_SAVE_VA  = PLUGIN_LOAD + REC_PRE_SAVE_OFF

REC_PRE_LOAD_OFF = REC_PRE_SAVE_OFF + REC_PRE_SAVE_MAX            # 0xDDD0
REC_PRE_LOAD_MAX = 0x0100                                         # 256 B
REC_PRE_LOAD_VA  = PLUGIN_LOAD + REC_PRE_LOAD_OFF

RESERVE_OFF      = REC_PRE_LOAD_OFF + REC_PRE_LOAD_MAX            # 0xDED0
RESERVE_MAX      = FILMS_OFF - RESERVE_OFF                        # 3,992 B free!
assert RESERVE_OFF <= FILMS_OFF

# ---- v13.16 per-slot names + 3-line descriptions (G95NAMES.BIN v2) ----
NAMES_STRIDE     = 48
NAMES_BYTES      = 24 * NAMES_STRIDE                              # 1,152 B
DESC_LINES       = 3
DESC_STRIDE      = 32
DESC_BYTES       = 24 * DESC_LINES * DESC_STRIDE                  # 2,304 B
NAMES_OFF        = RESERVE_OFF
NAMES_VA         = PLUGIN_LOAD + NAMES_OFF
DESC_OFF         = NAMES_OFF + NAMES_BYTES                        # 0xE350
DESC_VA          = PLUGIN_LOAD + DESC_OFF
NAMES_READ_OFF   = DESC_OFF + DESC_BYTES                          # 0xEC50
NAMES_READ_MAX   = 0x01C0
NAMES_READ_VA    = PLUGIN_LOAD + NAMES_READ_OFF
NAMES_PATH_OFF   = NAMES_READ_OFF + NAMES_READ_MAX                # 0xEE10
NAMES_PATH_VA    = PLUGIN_LOAD + NAMES_PATH_OFF
NAMES_WRAP_OFF   = NAMES_PATH_OFF + 0x20                          # 0xEE30
NAMES_WRAP_VA    = PLUGIN_LOAD + NAMES_WRAP_OFF
NAMES_WRAP_MAX   = 0x0020
NAMES_MAGIC      = int.from_bytes(b"G95N", "little")
NAMES_PATH       = b"A:\\G95NAMES.BIN\x00"
assert NAMES_WRAP_OFF + NAMES_WRAP_MAX <= FILMS_OFF, "names block overflows reserve"
assert len(NAMES_PATH) <= 0x20

STYLE_DESCS = {
    "portrait":  ("肤色柔和自然", "低反差人像", "适合日常与人像"),
    "landscape": ("高饱和高反差", "色彩浓", "适合风光与自然"),
    "street":    ("高反差冷调", "色彩浓", "适合街拍与日常"),
    "night":     ("暗部偏青", "高反差", "适合夜景与街拍"),
    "bw":        ("黑白对比", "高反差层次", "适合街拍与人像"),
    "cinema":    ("电影胶片感", "高光柔和", "适合人像与电影"),
    "vintage":   ("暖调复古", "低反差柔和", "适合日常与街拍"),
    "instant":   ("复古低反差", "暖调柔和", "适合人像与日常"),
    "neutral":   ("色彩自然柔和", "低反差柔和", "适合日常与人像"),
}
BUILTIN_STYLES = [
    "landscape", "neutral", "street", "vintage", "bw", "cinema", "portrait",
    "portrait", "portrait", "night", "neutral", "street", "street", "street",
    "night", "night", "night", "landscape", "neutral", "neutral", "neutral",
    "bw", "cinema", "street",
]

V1311_STRINGS: dict[str, str] = {
    **V138.V138_STRINGS,
    "about_v":    "NOVA V13.9",
    "ht4_0":      "NOVA V13.9",
    "add_slot_s": "+ 存为新预设",
    "pi_adds1":   "新增并保存此槽",
    "pi_adds3":   "右/SET 一键保存",
    "pi_ft_def":  "微调: 原厂默认",
    "pi_fc":      "曲",
    "pi_fh":      "高",
    "pi_fs":      "影",
    "pi_fa":      "饱",
    "pi_fsp":     " ",
    "pi_hsl_hdr": "分色: ",
}
V138_STRINGS = V1311_STRINGS
V137_STRINGS = V1311_STRINGS
V136_STRINGS = V1311_STRINGS
V135_STRINGS = V1311_STRINGS
V134_STRINGS = V1311_STRINGS
V133_STRINGS = V1311_STRINGS
V132_STRINGS = V1311_STRINGS
V130_STRINGS = V1311_STRINGS
V120_STRINGS = V1311_STRINGS

V1311_STRINGS.update({
    'about_v': 'NOVA V13.11',
    'ftr_home': '上下选 / 右/SET 进 / DISP 预览 / 左键关',
    'ftr_pick': '上下切换 / DISP 预览 / 左键返回 / 快门关',
    'ftr_sp': '上下/拨轮切换 / SET 选择 / 左键返回',
    'ftr_sub': '上下/拨轮 / SET 进入 / DISP 预览 / 左键返回',
    'hf5_0': '每款胶片独立记忆',
    'hft0_0': '原生 28 段 S 曲线',
    'hft0_2': '随当前胶片独立记忆',
    'hft1_1': '负值压高光防过曝',
    'hft1_2': '随当前胶片独立记忆',
    'hft2_2': '随当前胶片独立记忆',
    'hft3_1': '比胶片调整更细腻',
    'hft3_2': '随当前胶片独立记忆',
    'hft4_0': '7 套 8 通道分色预设',
    'hft4_1': '随当前胶片独立记忆',
    'hft4_2': '含金橙翠绿/浓暖日落',
    'hh2_1': '4K 画幅/无裁切',
    'ht4_0': 'NOVA V13.11',
    'hv0_1': '加 FHD 24-60p AAC',
    'hv2_0': '原厂/无裁切 1.12X',
    'pk_ftr_ss': '上下/右键微调 / DISP/左键返回菜单 / 快门关',
    'pk_ftr_sub': '上下选择 / 右/SET 调节 / DISP/左键返回菜单',
    'pk_hint_lut': 'MENU 切换 / 上下换胶片 / 右调强度 / 左/DISP 返回',
    'vm5_1': '无裁切 1.12X',
    'vm5h0_1': '1.26X 默认裁切',
})

V1311_STRINGS.update({
    # footer: no slash separators (user feedback: too noisy)
    "ftr_home": "上下 选择   右 进入   左 关闭",
    "ftr_sub":  "上下 选择   左右 调节   左 返回",
    "ftr_pick": "上下选 MENU翻页 左返回",
    "ftr_sp":   "上下/拨轮 切换   SET 选择   左 返回",
    "pk_ftr_ss": "上下/右 微调   左 返回菜单",
    "pk_ftr_sub": "上下 选择   右/SET 调节   左 返回菜单",
    "pk_hint_lut": "MENU 切换   上下 换胶片   右 调强度   左/DISP 返回",
    # preset card: drop the recording-status line and the duplicate key hint
    "pi_vu1": "",
    "pi_vu0": "",
    "pi_go_l": "",
    "pi_go_s": "",
    # clarify unlock vs FHD rate
    "v0": "解锁原厂画质菜单",
    "hh2_0": "解锁原厂画质菜单",
    "hv3_2": "原厂解锁开时不用",
    # back rows: one line is enough
    "ho4_1": "", "ho4_2": "",
    "he4_1": "", "he4_2": "",
    "ht5_1": "", "ht5_2": "",
    # about row: plain wording
    "ht4_1": "拔卡回原厂",
    "ht4_2": "安全无感卡加载",
})
# v13.15: lowercase ASCII + light punctuation for arbitrary English LUT names.
V1311_STRINGS["glyph_seed"] = (
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -+./:()"
)
V1311_STRINGS["about_v"] = "NOVA V13.16"
V1311_STRINGS["ht4_0"] = "NOVA V13.16"


FONT_SLOT_BYTES = FONT_VA = FONT_TAG_VA = FONT_BYTES = FONT_NGLYPHS = FONT_GLYPHS_OFF = FONT_CRC32 = FONT_FILE_BYTES = 0


def _exec_with_v139(fn):
    src_text = inspect.getsource(fn)
    ns = dict(globals())
    exec(src_text, ns)
    return ns[fn.__name__]


def _rec_init_asm_v139(prefix: str) -> list[str]:
    """Lazy-init `REC_BSS_VA` (`0xE0` B = 56 words) with neutral `(3,3,3,3,0)` in all 25+12 slots."""
    return [
        *S.mm("r4", REC_BSS_VA),
        f"ldr r0, [r4, #{RC_MAGIC}]",
        *S.mm("r1", REC_INIT_MAGIC),
        "cmp r0, r1", f"beq {prefix}_ok",
        "movs r0, #0", "movs r2, #56", "mov r3, r4",
        f"{prefix}_z:", "str r0, [r3], #4", "subs r2, #1", f"bne {prefix}_z",
        f"str r1, [r4, #{RC_MAGIC}]",
        "movs r0, #0xFF", f"strb r0, [r4, #{RC_LAST_SLOT}]",
        f"add r3, r4, #{RC_TAB}",
        f"movs r2, #{REC_SLOTS}",
        f"{prefix}_n1:",
        "movs r0, #3",
        "strb r0, [r3, #0]", "strb r0, [r3, #1]", "strb r0, [r3, #2]", "strb r0, [r3, #3]",
        "movs r0, #0", "strb r0, [r3, #4]",
        "adds r3, #5", "subs r2, #1", f"bne {prefix}_n1",
        f"add r3, r4, #{RC_PRE_TAB}",
        f"movs r2, #{PRE_SLOTS}",
        f"{prefix}_n2:",
        "movs r0, #3",
        "strb r0, [r3, #0]", "strb r0, [r3, #1]", "strb r0, [r3, #2]", "strb r0, [r3, #3]",
        "movs r0, #0", "strb r0, [r3, #4]",
        "adds r3, #5", "subs r2, #1", f"bne {prefix}_n2",
        f"{prefix}_ok:",
    ]


def build_rec_sync_v139() -> bytes:
    src = inspect.getsource(V138.build_rec_sync_v138).replace("_rec_init_asm(", "_rec_init_asm_v139(", 1)
    ns = dict(globals())
    exec(src, ns)
    return ns["build_rec_sync_v138"]()


def build_rec_save_v139() -> bytes:
    src = inspect.getsource(V138.build_rec_save_v138).replace("_rec_init_asm(", "_rec_init_asm_v139(", 1)
    ns = dict(globals())
    exec(src, ns)
    return ns["build_rec_save_v138"]()


def build_rec_reset_v139() -> bytes:
    """Reset ALL 25 `REC_TAB` slots AND ALL 12 `PRE_REC` slots to neutral `(3,3,3,3,0)`."""
    src = [
        "push {r0-r11, lr}",
        *S.mm("r11", STATE_VA),
        *_rec_init_asm_v139("rrs"),
        f"add r3, r4, #{RC_TAB}",
        f"movs r2, #{REC_SLOTS}",
        "rrs_lp1:",
        "movs r0, #3",
        "strb r0, [r3, #0]", "strb r0, [r3, #1]", "strb r0, [r3, #2]", "strb r0, [r3, #3]",
        "movs r0, #0", "strb r0, [r3, #4]",
        "adds r3, #5", "subs r2, #1", "bne rrs_lp1",
        f"add r3, r4, #{RC_PRE_TAB}",
        f"movs r2, #{PRE_SLOTS}",
        "rrs_lp2:",
        "movs r0, #3",
        "strb r0, [r3, #0]", "strb r0, [r3, #1]", "strb r0, [r3, #2]", "strb r0, [r3, #3]",
        "movs r0, #0", "strb r0, [r3, #4]",
        "adds r3, #5", "subs r2, #1", "bne rrs_lp2",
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
    code = S.fix_external_bls(S.assemble(src, REC_RESET_VA, "rec_reset_v139"), REC_RESET_VA, [FILM_APPLY_VA])
    assert len(code) <= REC_RESET_MAX, (len(code), REC_RESET_MAX)
    return code


def build_rec_pre_save_v139() -> bytes:
    """Snapshot current `S_FT_*` into `PRE_REC[PRE_SEL_VA]` (0..11) and mark `RC_DIRTY=1`, `RC_LOADED=1`.
    Preserves `{r0-r11, lr}`!"""
    src = [
        "push {r0-r11, lr}",
        *S.mm("r11", STATE_VA),
        *_rec_init_asm_v139("rps"),
        *S.mm("r0", PRE_SEL_VA), "ldr r0, [r0]",
        f"cmp r0, #{PRE_SLOTS}", "bhs rps_ret",
        "movs r1, #5", "mul r0, r1",
        f"add r2, r4, #{RC_PRE_TAB}", "add r2, r2, r0",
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
        "rps_ret:",
        "pop {r0-r11, pc}",
    ]
    code = S.assemble(src, REC_PRE_SAVE_VA, "rec_pre_save_v139")
    assert len(code) <= REC_PRE_SAVE_MAX, (len(code), REC_PRE_SAVE_MAX)
    return code


def build_rec_pre_load_v139() -> bytes:
    """Restore `PRE_REC[PRE_SEL_VA]` (0..11) onto `S_FT_*` AND `REC_TAB[active_slot]`, set `RC_LAST_SLOT`,
    and apply `film_apply_v138`! Preserves `{r0-r11, lr}`!"""
    src = [
        "push {r0-r11, lr}",
        *S.mm("r11", STATE_VA),
        *_rec_init_asm_v139("rpl"),
        *S.mm("r0", PRE_SEL_VA), "ldr r0, [r0]",
        f"cmp r0, #{PRE_SLOTS}", "bhs rpl_ret",
        "movs r1, #5", "mul r0, r1",
        f"add r5, r4, #{RC_PRE_TAB}", "add r5, r5, r0",           # r5 = &PRE_REC[sel]
        *_rec_slot_asm(),                                         # r0 = active_slot (0..24)
        f"strb r0, [r4, #{RC_LAST_SLOT}]",
        "movs r1, #5", "mul r0, r1",
        f"add r6, r4, #{RC_TAB}", "add r6, r6, r0",               # r6 = &REC_TAB[active_slot]
        "ldrb r0, [r5, #0]", f"strb r0, [r11, #{S_FT_CONT_B}]", "strb r0, [r6, #0]",
        "ldrb r0, [r5, #1]", f"strb r0, [r11, #{S_FT_HI_B}]",   "strb r0, [r6, #1]",
        "ldrb r0, [r5, #2]", f"strb r0, [r11, #{S_FT_SHAD_B}]", "strb r0, [r6, #2]",
        "ldrb r0, [r5, #3]", f"strb r0, [r11, #{S_FT_SAT_B}]",  "strb r0, [r6, #3]",
        "ldrb r0, [r5, #4]", f"strb r0, [r11, #{S_FT_HSL_B}]",  "strb r0, [r6, #4]",
        f"bl #{FILM_APPLY_VA:#x}",
        "rpl_ret:",
        "pop {r0-r11, pc}",
    ]
    code = S.fix_external_bls(S.assemble(src, REC_PRE_LOAD_VA, "rec_pre_load_v139"), REC_PRE_LOAD_VA, [FILM_APPLY_VA])
    assert len(code) <= REC_PRE_LOAD_MAX, (len(code), REC_PRE_LOAD_MAX)
    return code


def build_rec_io_v139() -> bytes:
    """Idle-only `A:\\G95REC.BIN` (`RCP2` `208 B`, ver `2`, single `LOWBUF` chunk) with seamless `RCP1` (`148 B`) migration!"""
    src = [
        "push {r0-r11, lr}",
        "sub sp, #0x44",

        *S.mm("r11", STATE_VA),
        f"ldr r0, [r11, #{V2.S_MAGIC}]",
        *S.mm("r1", STATE_MAGIC),
        "cmp r0, r1", "bne rio_ret",

        *S.mm("r0", REC_STATE_VA), "ldr r0, [r0]",
        "cmp r0, #0", "bne rio_ret",

        *S.mm("r0", FONT_TAG_VA), "ldr r0, [r0]",
        *S.mm("r1", FONT_TAG_MAGIC), "cmp r0, r1", "bne rio_ret",

        *S.mm("r0", S_PEEK_B), "add r0, r11, r0", "ldrb r0, [r0]",
        "cmp r0, #0", "bne rio_ret",

        *_rec_init_asm_v139("rio"),

        f"ldrb r0, [r4, #{RC_LOADED}]",
        "cmp r0, #0", "bne rio_chk_save",

        "movs r0, #0", *S.mm("r12", CARD_PRESENT_FN), "blx r12",
        "cmp r0, #1", "bne rio_ret",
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

        *S.mm("r12", DCACHE_CLEAN_INV), *S.mm("r0", LOWBUF & ~0x3F), *S.mm("r1", 0x140), "blx r12",

        *S.mm("r5", LOWBUF),
        "ldr r8, [sp, #0x14]",                                    # r8 = bytes_read
        "ldr r0, [r5, #0x00]",
        *S.mm("r1", REC_MAGIC), "cmp r0, r1", "beq rio_v2",
        *S.mm("r1", REC_MAGIC_V1), "cmp r0, r1", "beq rio_v1",
        "b rio_ret",

        # ---- RCP2 v2 (208 B) ----
        "rio_v2:",
        f"cmp r8, #{REC_FILE_SZ}", "bne rio_ret",
        "ldr r0, [r5, #0x04]", f"cmp r0, #{REC_VER}", "bne rio_ret",
        "ldr r0, [r5, #0x08]", f"cmp r0, #{REC_SLOTS}", "bne rio_ret",
        "ldr r0, [r5, #0x0C]", f"cmp r0, #{PRE_SLOTS}", "bne rio_ret",
        "mov r0, r5", f"movs r1, #{REC_CRC_OFF}", "bl rio_crc32",
        f"ldr r1, [r5, #{REC_CRC_OFF}]", "cmp r0, r1", "bne rio_ret",
        "add r5, r5, #0x10",
        f"add r6, r4, #{RC_TAB}",
        f"movs r7, #{REC_SLOTS}",
        "bl rio_cp_n",
        f"add r6, r4, #{RC_PRE_TAB}",
        f"movs r7, #{PRE_SLOTS}",
        "bl rio_cp_n",
        "movs r0, #2", f"str r0, [r4, #{RC_LOAD_OK}]",
        "movs r0, #0xFF", f"strb r0, [r4, #{RC_LAST_SLOT}]",
        "b rio_ret",

        # ---- Seamless RCP1 v1 (148 B) migration ----
        "rio_v1:",
        f"cmp r8, #{REC_FILE_SZ_V1}", "bne rio_ret",
        "ldr r0, [r5, #0x04]", "cmp r0, #1", "bne rio_ret",
        "ldr r0, [r5, #0x08]", f"cmp r0, #{REC_SLOTS}", "bne rio_ret",
        "ldr r0, [r5, #0x0C]", f"cmp r0, #{REC_BYTES}", "bne rio_ret",
        "mov r0, r5", f"movs r1, #{REC_CRC_OFF_V1}", "bl rio_crc32",
        f"ldr r1, [r5, #{REC_CRC_OFF_V1}]", "cmp r0, r1", "bne rio_ret",
        "add r5, r5, #0x10",
        f"add r6, r4, #{RC_TAB}",
        f"movs r7, #{REC_SLOTS}",
        "bl rio_cp_n",
        # Seed PRE_REC[0..11] from each occupied preset's active LUT recipe!
        *S.mm("r5", PRESETS_VA),
        f"add r6, r4, #{RC_PRE_TAB}",
        "movs r7, #0",
        "rio_mig:",
        "ldr r0, [r5, #4]", "tst r0, #0x01000000", "beq rio_mig_nx",
        "ldr r0, [r5, #0]",
        "tst r0, #1", "beq rio_mig_s0",
        "ubfx r1, r0, #8, #8", "cmp r1, #23", "bls rio_mig_s1", "movs r1, #0",
        "rio_mig_s1:", "adds r1, #1", "b rio_mig_cp",
        "rio_mig_s0:", "movs r1, #0",
        "rio_mig_cp:",
        "movs r2, #5", "mul r1, r2", f"add r2, r4, #{RC_TAB}", "add r2, r2, r1",
        "ldrb r0, [r2, #0]", "strb r0, [r6, #0]",
        "ldrb r0, [r2, #1]", "strb r0, [r6, #1]",
        "ldrb r0, [r2, #2]", "strb r0, [r6, #2]",
        "ldrb r0, [r2, #3]", "strb r0, [r6, #3]",
        "ldrb r0, [r2, #4]", "strb r0, [r6, #4]",
        "rio_mig_nx:",
        "adds r5, #8", "adds r6, #5", "adds r7, #1", f"cmp r7, #{PRE_SLOTS}", "blo rio_mig",
        "movs r0, #1", f"str r0, [r4, #{RC_LOAD_OK}]",
        f"strb r0, [r4, #{RC_DIRTY}]",                           # upgrade card file to RCP2 when idle!
        "movs r0, #0xFF", f"strb r0, [r4, #{RC_LAST_SLOT}]",
        "b rio_ret",

        # ---- Dirty debounced save (RCP2, 208 B) ----
        "rio_chk_save:",
        f"ldrb r0, [r4, #{RC_DIRTY}]", "cmp r0, #0", "beq rio_ret",
        f"ldrb r0, [r4, #{RC_WAIT}]", "adds r0, r0, #1", f"strb r0, [r4, #{RC_WAIT}]",
        f"cmp r0, #{REC_WAIT_TICKS}", "blo rio_ret",
        "movs r0, #0", *S.mm("r12", CARD_PRESENT_FN), "blx r12",
        "cmp r0, #1", "bne rio_ret",

        *S.mm("r5", LOWBUF),
        "movs r0, #0", "movs r2, #52", "mov r3, r5",              # 52 x 4 = 208 B zeroed
        "rio_zl:", "str r0, [r3], #4", "subs r2, #1", "bne rio_zl",
        *S.mm("r0", REC_MAGIC), "str r0, [r5, #0x00]",
        f"movs r0, #{REC_VER}", "str r0, [r5, #0x04]",
        f"movs r0, #{REC_SLOTS}", "str r0, [r5, #0x08]",
        f"movs r0, #{PRE_SLOTS}", "str r0, [r5, #0x0C]",
        f"add r1, r4, #{RC_TAB}", "add r2, r5, #0x10", f"movs r3, #{REC_SLOTS * REC_BYTES}",
        "rio_pk1:", "ldrb r0, [r1], #1", "strb r0, [r2], #1", "subs r3, #1", "bne rio_pk1",
        f"add r1, r4, #{RC_PRE_TAB}", f"movs r3, #{PRE_SLOTS * REC_BYTES}",
        "rio_pk2:", "ldrb r0, [r1], #1", "strb r0, [r2], #1", "subs r3, #1", "bne rio_pk2",
        "mov r0, r5", f"movs r1, #{REC_CRC_OFF}", "bl rio_crc32",
        f"str r0, [r5, #{REC_CRC_OFF}]",

        *S.mm("r12", DCACHE_CLEAN), *S.mm("r0", LOWBUF & ~0x3F), *S.mm("r1", 0x140), "blx r12",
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

        # Helper: copy + clamp r7 x 5 B from r5 -> r6 (advances r5, r6)
        "rio_cp_n:",
        "movs r8, #0",
        "rcn_b:",
        "ldrb r0, [r5, r8]",
        "cmp r8, #4", "beq rcn_h",
        "cmp r0, #6", "bls rcn_ok", "movs r0, #3", "b rcn_ok",
        "rcn_h:", f"cmp r0, #{HSL_COUNT - 1}", "bls rcn_ok", "movs r0, #0",
        "rcn_ok:", "strb r0, [r6, r8]",
        "adds r8, #1", "cmp r8, #5", "blo rcn_b",
        "adds r5, #5", "adds r6, #5", "subs r7, #1", "bne rio_cp_n",
        "bx lr",

        # Bitwise IEEE CRC-32 (r0=ptr, r1=len -> r0=crc)
        "rio_crc32:",
        "mov r2, r0", "mov r3, r1", "mvn r0, #0", *S.mm("ip", 0xEDB88320),
        "rc_by:", "cmp r3, #0", "beq rc_dn", "ldrb r1, [r2], #1", "eors r0, r0, r1", "movs r1, #8",
        "rc_bt:", "lsrs r0, r0, #1", "bcc rc_nx", "eor r0, r0, ip",
        "rc_nx:", "subs r1, #1", "bne rc_bt", "subs r3, #1", "b rc_by",
        "rc_dn:", "mvn r0, r0", "bx lr",
    ]
    code = S.fix_external_bls(
        S.assemble(src, REC_IO_VA, "rec_io_v139"),
        REC_IO_VA, [FS_PARSE, FS_OPEN, FS_READ, FS_CLOSE, FS_PARSE, FS_OPEN, FS_WRITE, FS_CLOSE, FS_FLUSH],
    )
    assert len(code) <= REC_IO_MAX, (len(code), REC_IO_MAX)
    return code


def build_gyro_tick_v139() -> bytes:
    """`gyro_tick_v137` + multi-clip re-arming: when `state == 3` (`DONE`) and `REC_STATE_VA != 0`,
    cleanly restart capture so `A:\\G95GYRO.BIN` always holds the LATEST video clip!"""
    src = inspect.getsource(V137.build_gyro_tick_v137)
    old_line = '    gsrc = gsrc.replace(\n        \'"str r0, [r4, #%d]" % GB_LAST_ERR,\','
    new_line = (
        '    gsrc = gsrc.replace(\n'
        '        \'"cmp r5, #3", "beq gt_idle50",\',\n'
        '        \'"cmp r5, #3", "bne gt_not_done",\\n\'\n'
        '        \'        *S.mm("r0", REC_STATE_VA), "ldr r0, [r0]", "cmp r0, #0", "beq gt_idle50",\\n\'\n'
        '        \'        "b gt_start_cap",\\n\'\n'
        '        \'        "gt_not_done:",\', 1)\n'
        '    gsrc = gsrc.replace(\n'
        '        \'# Transition 0 -> 1 (START capture)\\n        "movs r0, #1",\',\n'
        '        \'# Transition 0/3 -> 1 (START capture)\\n        "gt_start_cap:",\\n        "movs r0, #1",\', 1)\n'
        + old_line
    )
    assert old_line in src
    src = src.replace(old_line, new_line, 1)
    ns = dict(globals())
    exec(src, ns)
    return ns["build_gyro_tick_v137"]()


def build_draw_v139(sym: dict[str, int]) -> bytes:
    """`draw_v138` + Page 7 right-card fine-tune inspector (`曲/高/影/饱` + `分色:`) + Save-mode `+ 存为新预设`!"""
    src = inspect.getsource(V133.build_draw_v133)
    # Inject our V139 Page 7 patches right after V133's _V133_DRAW_P9 loop inside V130 draw!
    old_loop = '        _p8_end + "\\\\n    for _o9, _n9 in _V133_DRAW_P9:\\\\n        assert _o9 in src_text, f\\\\"Missing P9 draw: {_o9}\\\\"\\\\n        src_text = src_text.replace(_o9, _n9, 1)",'
    new_loop = (
        '        _p8_end + "\\\\n    for _o9, _n9 in _V133_DRAW_P9:\\\\n        assert _o9 in src_text, f\\\\"Missing P9 draw: {_o9}\\\\"\\\\n        src_text = src_text.replace(_o9, _n9, 1)'
        '\\\\n    for _o139, _n139 in _V139_DRAW_P7:\\\\n        assert _o139 in src_text, f\\\\"Missing P7 v139 draw: {_o139}\\\\"\\\\n        src_text = src_text.replace(_o139, _n139, 1)",'
    )
    assert old_loop in src, "Missing V133 draw loop anchor"
    src = src.replace(old_loop, new_loop, 1)
    src = src.replace('    ns["_V133_DRAW_P9"] = _V133_DRAW_P9', '    ns["_V133_DRAW_P9"] = _V133_DRAW_P9\\n    ns["_V139_DRAW_P7"] = _V139_DRAW_P7', 1)
    # Tighten vertical spacing of Page 7 right card (`rc_preset:`) & add compact fine-tune + HSL rows!
    p7_patches = [
        # Save-mode left-list label `+ 存为新预设`
        ('*S.mm("r2", sym["add_slot"]), *S.mm("r1", PRE_SEL_VA),',
         '"ldrb r1, [r11, #%d]" % S_PRE_RET_B, "cmp r1, #0", "bne lp7_adds", '
         '*S.mm("r2", sym["add_slot"]), "b lp7_addk", '
         '"lp7_adds:", *S.mm("r2", sym["add_slot_s"]), '
         '"lp7_addk:", *S.mm("r1", PRE_SEL_VA),'),
        # Save-mode `+ 存为新预设` right card
        ('*S.mm("r0", 132), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),\n        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r2", sym["pi_add1"]), *S.mm("r3", sym["pal_white_crd"]), call_text(),\n        *S.mm("r0", 174), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),\n        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r2", sym["pi_add2"]), *S.mm("r3", sym["pal_gray_crd"]), call_text(),\n        *S.mm("r0", 216), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),\n        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r2", sym["pi_add3"]), *S.mm("r3", sym["pal_amber_crd"]), call_text(), "b rc_done",',
         '"ldrb r0, [r11, #%d]" % S_PRE_RET_B, "cmp r0, #0", "bne rcpa_s", '
         '*S.mm("r4", sym["pi_add1"]), *S.mm("r5", sym["pi_add3"]), "b rcpa_d", '
         '"rcpa_s:", *S.mm("r4", sym["pi_adds1"]), *S.mm("r5", sym["pi_adds3"]), '
         '"rcpa_d:", '
         '*S.mm("r0", 132), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4), "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", "mov r2, r4", *S.mm("r3", sym["pal_white_crd"]), call_text(), '
         '*S.mm("r0", 174), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4), "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r2", sym["pi_add2"]), *S.mm("r3", sym["pal_gray_crd"]), call_text(), '
         '*S.mm("r0", 216), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4), "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", "mov r2, r5", *S.mm("r3", sym["pal_amber_crd"]), call_text(), "b rc_done",'),
        # Tighten occupied preset card Y rows (116/146/182/212/246) and add Fine-Tune (278/310) + Action (348)!
        ('*S.mm("r0", 124), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),\n        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_amber_crd"]), call_text(),\n        *S.mm("r0", 156),',
         '*S.mm("r0", 116), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),\n        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_amber_crd"]), call_text(),\n        *S.mm("r0", 146),'),
        ('*S.mm("r0", 156), "mul r0, r10", *S.mm("r1", (V31.CARD_TX + 96) * 4),',
         '*S.mm("r0", 146), "mul r0, r10", *S.mm("r1", (V31.CARD_TX + 96) * 4),'),
        ('*S.mm("r0", 124), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),\n        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r2", sym["pi_off"]),',
         '*S.mm("r0", 116), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),\n        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r2", sym["pi_off"]),'),
        ('*S.mm("r0", 204), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),\n        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_amber_crd"]), call_text(),\n        *S.mm("r0", 236),',
         '*S.mm("r0", 182), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),\n        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_amber_crd"]), call_text(),\n        *S.mm("r0", 212),'),
        ('*S.mm("r0", 236), "mul r0, r10", *S.mm("r1", (V31.CARD_TX + 120) * 4),',
         '*S.mm("r0", 212), "mul r0, r10", *S.mm("r1", (V31.CARD_TX + 120) * 4),'),
        ('*S.mm("r0", 204), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),\n        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r2", sym["pi_l2off"]),',
         '*S.mm("r0", 182), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),\n        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r2", sym["pi_l2off"]),'),
        # Replace rcp_vd -> y=246 + Fine-Tune rows (y=278 & y=310) + Action (y=348)!
        ('"rcp_vd:",\n        *S.mm("r0", 288), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4),\n        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_white_crd"]), call_text(),\n        "ldrb r0, [r11, #%d]" % S_PRE_RET_B, "cmp r0, #0", "bne rcp_gs", *S.mm("r2", sym["pi_go_l"]), "b rcp_gd",\n        "rcp_gs:", *S.mm("r2", sym["pi_go_s"]),\n        "rcp_gd:",\n        *S.mm("r0", 336),',
         '"rcp_vd:",\n        '
         '*S.mm("r0", 246), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4), "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_white_crd"]), call_text(),\n        '
         # Read PRE_REC[PRE_SEL_VA] safely (check RC_INIT_MAGIC!)
         f'*S.mm("r4", REC_BSS_VA), "ldr r0, [r4, #{RC_MAGIC}]", *S.mm("r1", REC_INIT_MAGIC), "cmp r0, r1", "bne rcp_ft_def",\n        '
         f'*S.mm("r0", PRE_SEL_VA), "ldr r0, [r0]", "cmp r0, #{PRE_SLOTS}", "bhs rcp_ft_def",\n        '
         f'"movs r1, #5", "mul r0, r1", "add r4, r4, #{RC_PRE_TAB}", "add r4, r4, r0",\n        '
         # Check if neutral (3,3,3,3,0)
         '"ldrb r0, [r4, #0]", "cmp r0, #3", "bne rcp_ft_cus", '
         '"ldrb r0, [r4, #1]", "cmp r0, #3", "bne rcp_ft_cus", '
         '"ldrb r0, [r4, #2]", "cmp r0, #3", "bne rcp_ft_cus", '
         '"ldrb r0, [r4, #3]", "cmp r0, #3", "bne rcp_ft_cus", '
         '"ldrb r0, [r4, #4]", "cmp r0, #0", "bne rcp_ft_cus",\n        '
         '"rcp_ft_def:",\n        '
         '*S.mm("r0", 246), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4), "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r2", sym["pi_ft_def"]), *S.mm("r3", sym["pal_gray_crd"]), call_text(),\n        '
         '"b rcp_act",\n        '
         '"rcp_ft_cus:",\n        '
         # Chain `曲<c> 高<h> 影<sh> 饱<sat>` at y=280 using text_aa_v131 return ptr r0!
         '*S.mm("r0", 246), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4), "add r0, r0, r1", "add r0, r9, r0",\n        '
         'f"mov r1, r10", *S.mm("r2", sym["pi_fc"]), *S.mm("r3", sym["pal_white_crd"]), call_text(),\n        '
         '"ldrb r5, [r4, #0]", "cmp r5, #6", "bls rfc0", "movs r5, #3", "rfc0:", *S.mm("r6", sym["t7_ptrs"]), "ldr.w r2, [r6, r5, lsl #2]", "mov r1, r10", "cmp r5, #3", "beq rfc0g", *S.mm("r3", sym["pal_amber_crd"]), "b rfc0d", "rfc0g:", *S.mm("r3", sym["pal_gray_crd"]), "rfc0d:", call_text(),\n        '
         '"mov r1, r10", *S.mm("r2", sym["pi_fh"]), *S.mm("r3", sym["pal_white_crd"]), call_text(),\n        '
         '"ldrb r5, [r4, #1]", "cmp r5, #6", "bls rfc1", "movs r5, #3", "rfc1:", "ldr.w r2, [r6, r5, lsl #2]", "mov r1, r10", "cmp r5, #3", "beq rfc1g", *S.mm("r3", sym["pal_amber_crd"]), "b rfc1d", "rfc1g:", *S.mm("r3", sym["pal_gray_crd"]), "rfc1d:", call_text(),\n        '
         '"mov r1, r10", *S.mm("r2", sym["pi_fs"]), *S.mm("r3", sym["pal_white_crd"]), call_text(),\n        '
         '"ldrb r5, [r4, #2]", "cmp r5, #6", "bls rfc2", "movs r5, #3", "rfc2:", "ldr.w r2, [r6, r5, lsl #2]", "mov r1, r10", "cmp r5, #3", "beq rfc2g", *S.mm("r3", sym["pal_amber_crd"]), "b rfc2d", "rfc2g:", *S.mm("r3", sym["pal_gray_crd"]), "rfc2d:", call_text(),\n        '
         '"mov r1, r10", *S.mm("r2", sym["pi_fa"]), *S.mm("r3", sym["pal_white_crd"]), call_text(),\n        '
         '"ldrb r5, [r4, #3]", "cmp r5, #6", "bls rfc3", "movs r5, #3", "rfc3:", "ldr.w r2, [r6, r5, lsl #2]", "mov r1, r10", "cmp r5, #3", "beq rfc3g", *S.mm("r3", sym["pal_amber_crd"]), "b rfc3d", "rfc3g:", *S.mm("r3", sym["pal_gray_crd"]), "rfc3d:", call_text(),\n        '
         # Row y=312: `分色: <name>`
         '*S.mm("r0", 280), "mul r0, r10", *S.mm("r1", V31.CARD_TX * 4), "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r2", sym["pi_hsl_hdr"]), *S.mm("r3", sym["pal_gray_crd"]), call_text(),\n        '
         f'"ldrb r5, [r4, #4]", "cmp r5, #{HSL_COUNT - 1}", "bls rfh0", "movs r5, #0", "rfh0:", *S.mm("r6", sym["hsl_ptrs"]), "ldr.w r2, [r6, r5, lsl #2]", "mov r1, r10", "cmp r5, #0", "beq rfh0g", *S.mm("r3", sym["pal_amber_crd"]), "b rfh0d", "rfh0g:", *S.mm("r3", sym["pal_gray_crd"]), "rfh0d:", call_text(),\n        '
         '"rcp_act:",\n        "ldrb r0, [r11, #%d]" % S_PRE_RET_B, "cmp r0, #0", "bne rcp_gs", *S.mm("r2", sym["pi_go_l"]), "b rcp_gd",\n        "rcp_gs:", *S.mm("r2", sym["pi_go_s"]),\n        "rcp_gd:",\n        *S.mm("r0", 352),'),
    ]
    ns = dict(globals())
    ns["_V139_DRAW_P7"] = p7_patches
    exec(src, ns)
    return ns["build_draw_v133"](sym)


def _apply_v139_key_patches(s: str) -> str:
    # 1) Save-mode `+ 存为新预设`: expand PRE_CAP += 1 AND fall straight into kp_save_idx!
    oexp = '"adds r1, #1", "str r1, [r7]", *bump_cfg_gen(), "b do_rd",'
    nexp = (
        '"adds r0, r1, #1", "str r0, [r7]", *bump_cfg_gen(), '
        '"ldrb r0, [r3, #%d]" % S_PRE_RET_B, "cmp r0, #0", "beq do_rd", '
        '"mov r2, r1", "str r2, [r6]", "b kp_save_idx",'
    )
    assert oexp in s, "Missing PRE_CAP expand anchor"
    s = s.replace(oexp, nexp, 1)
    okp = '"kp_slot:",'
    nkp = '"kp_save_idx:", "lsls r2, r2, #3", *S.mm("r6", PRESETS_VA), "add r6, r6, r2", "b kp_save", "kp_slot:",'
    assert okp in s, "Missing kp_slot anchor"
    s = s.replace(okp, nkp, 1)
    # 2) kp_slot recall: restore preset fine-tune snapshot via REC_PRE_LOAD_VA
    olr = 'f"bl #{VID_APPLY_VA:#x}", "b dirty_lut",'
    nlr = f'f"bl #{{VID_APPLY_VA:#x}}", "bl #{REC_PRE_LOAD_VA:#x}", "b dirty_lut",'
    assert olr in s, "Missing kp_slot recall VID_APPLY_VA anchor"
    s = s.replace(olr, nlr, 1)
    # 3) kp_save save: snapshot current fine-tune into PRE_REC[slot] via REC_PRE_SAVE_VA
    osv = '"orr r0, r0, #0x01000000", "str r0, [r6, #4]",\n        *bump_cfg_gen(),'
    nsv = f'"orr r0, r0, #0x01000000", "str r0, [r6, #4]", "bl #{REC_PRE_SAVE_VA:#x}",\n        *bump_cfg_gen(),'
    if osv not in s:
        osv = '"orr r0, r0, #0x01000000", "str r0, [r6, #4]",\n        *bump_cfg_gen(),'
        osv2 = '"orr r0, r0, #0x01000000", "str r0, [r6, #4]",'
        assert osv2 in s, "Missing kp_save anchor"
        s = s.replace(osv2, f'"orr r0, r0, #0x01000000", "str r0, [r6, #4]", "bl #{REC_PRE_SAVE_VA:#x}",', 1)
    else:
        s = s.replace(osv, nsv, 1)
    return s


def build_key_stub_v139(sym: dict[str, int]) -> bytes:
    """Wire v13.9 fixes into `key_stub_v138` cleanly via `_apply_v139_key_patches(s)`."""
    src = inspect.getsource(V138.build_key_stub_v138)
    old_rep_list = '"VID_APPLY_VA, VID_APPLY_VA, VID_APPLY_VA, AE_NIGHT_VA, REC_SAVE_VA, VID_APPLY_VA,"'
    new_rep_list = '"VID_APPLY_VA, REC_PRE_LOAD_VA, REC_PRE_SAVE_VA, VID_APPLY_VA, VID_APPLY_VA, AE_NIGHT_VA, REC_SAVE_VA, VID_APPLY_VA,"'
    assert old_rep_list in src
    src = src.replace(old_rep_list, new_rep_list, 1)
    _t = 's = s.replace(_odr, _ndr, 1)'
    assert _t in src, "Missing _odr replace anchor in V138"
    src = src.replace(_t, 's = s.replace(_odr, _ndr, 1); s = _apply_v139_key_patches(s)', 1)
    ns = dict(globals())
    exec(src, ns)
    return ns["build_key_stub_v138"](sym)


def build_names_read_v1315() -> bytes:
    """Read A:\\G95NAMES.BIN (16 B header + 24*48 B glyph-id names) into NAMES_VA.

    Returns r0=1 on success, 0 on any failure (built-in names remain). Uses LOWBUF
    bounce chunks because the destination is above 0x10000000.
    """
    src = [
        "push {r4-r8, lr}", "sub sp, #0x40",
        *S.mm("r0", NAMES_PATH_VA), "add r1, sp, #0x20", "add r2, sp, #0x24",
        f"bl #{FS_PARSE:#x}", "cmp r0, #0", "bne nr_fail",
        "movs r0, #2", "str r0, [sp]", "movs r0, #0", "str r0, [sp, #4]",
        "ldr r0, [sp, #0x20]", "add r1, sp, #0x08", "ldr r2, [sp, #0x24]", "movs r3, #2",
        f"bl #{FS_OPEN:#x}", "cmp r0, #0", "bne nr_fail",
        # 16 B header into LOWBUF
        "movs r0, #0", "str r0, [sp]", "str r0, [sp, #4]",
        "ldr r0, [sp, #0x08]", *S.mm("r1", LOWBUF), "movs r2, #16", "add r3, sp, #0x0c",
        f"bl #{FS_READ:#x}", "cmp r0, #0", "bne nr_close_fail",
        "ldr r0, [sp, #0x0c]", "cmp r0, #16", "bne nr_close_fail",
        *S.mm("r4", LOWBUF),
        "ldr r0, [r4, #0]", *S.mm("r1", NAMES_MAGIC), "cmp r0, r1", "bne nr_close_fail",
        "ldr r0, [r4, #4]", "cmp r0, #1", "beq nr_v1",
        "cmp r0, #2", "bne nr_close_fail",
        *S.mm("r5", NAMES_BYTES + DESC_BYTES),
        "b nr_go",
        "nr_v1:", *S.mm("r5", NAMES_BYTES),
        "nr_go:",
        "ldr r0, [r4, #8]", "cmp r0, #24", "bne nr_close_fail",
        "ldr r0, [r4, #12]", "cmp r0, #48", "bne nr_close_fail",
        # v1: names only; v2: names + descriptions (contiguous)
        "ldr r6, [sp, #0x08]",
        *S.mm("r4", NAMES_VA), "movs r8, #0",
        "nr_loop:", "cmp r5, #0", "beq nr_rdone",
        "movw r2, #0x148", "cmp r5, r2", "bhs nr_chunk",
        "mov r2, r5",
        "nr_chunk:",
        "movs r0, #0", "str r0, [sp]", "str r0, [sp, #4]",
        "mov r0, r6", *S.mm("r1", LOWBUF), "add r3, sp, #0x0c",
        f"bl #{FS_READ:#x}", "mov r8, r0", "cmp r8, #0", "bne nr_close_fail",
        "ldr r3, [sp, #0x0c]",
        "cmp r3, #0", "beq nr_close_fail",
        "cmp r3, r5", "bhi nr_close_fail",
        "subs r5, r5, r3",
        *S.mm("r0", LOWBUF),
        "nr_cp:", "ldrb r1, [r0], #1", "strb r1, [r4], #1", "subs r3, #1", "bne nr_cp",
        "b nr_loop",
        "nr_rdone:",
        "ldr r0, [sp, #0x08]", "movs r1, #0", f"bl #{FS_CLOSE:#x}",
        "movs r0, #1", "b nr_done",
        "nr_close_fail:",
        "ldr r0, [sp, #0x08]", "movs r1, #0", f"bl #{FS_CLOSE:#x}",
        "nr_fail:", "movs r0, #0",
        "nr_done:", "add sp, #0x40", "pop {r4-r8, pc}",
    ]
    code = S.fix_external_bls(
        S.assemble(src, NAMES_READ_VA, "names_read_v1315"),
        NAMES_READ_VA, [FS_PARSE, FS_OPEN, FS_READ, FS_READ, FS_CLOSE, FS_CLOSE])
    assert len(code) <= NAMES_READ_MAX, (len(code), NAMES_READ_MAX)
    return code


def build_names_wrap_v1315() -> bytes:
    """Call LUT_READ, then NAMES_READ; preserve LUT_READ's r0 return value."""
    src = [
        "push {r4, lr}",
        f"bl #{LUT_READ_VA:#x}",
        "mov r4, r0",
        f"bl #{NAMES_READ_VA:#x}",
        "mov r0, r4",
        "pop {r4, pc}",
    ]
    code = S.assemble(src, NAMES_WRAP_VA, "names_wrap_v1315")
    assert len(code) <= NAMES_WRAP_MAX, (len(code), NAMES_WRAP_MAX)
    return code


def patch_descenders_v1316(widths: bytes, glyphs: bytes, seen: dict) -> tuple[bytes, bytes]:
    """Shift g/p/y glyph rows up 2 px; map j to J (25-row descender cannot fit)."""
    w = bytearray(widths)
    g = bytearray(glyphs)
    for ch in "gpy":
        gid = seen.get(ch)
        if not gid:
            continue
        base = gid * 144
        for row in range(2, 24):
            dst = base + (row - 2) * 6
            src = base + row * 6
            g[dst:dst + 6] = g[src:src + 6]
        g[base + 22 * 6:base + 24 * 6] = b"\x00" * 12
    gj, gJ = seen.get("j"), seen.get("J")
    if gj and gJ:
        w[gj] = w[gJ]
        g[gj * 144:(gj + 1) * 144] = g[gJ * 144:(gJ + 1) * 144]
    return bytes(w), bytes(g)


def patch_page6_key_v1315(code: bytes) -> tuple[bytes, dict]:
    """Fix Page-6 MENU paging: page = next 6, preserve row within the page.

    The stock v7.3 code does `idx += 6` then syncs the scroll window with the
    selected index at the last row, so pressing MENU from row 0 lands on the
    previous page's slot 1..5 list. This patch replaces the main-film Page-6
    branch with a page-aligned jump (row 0 -> next page row 0, etc.).
    """
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    ins = list(md.disasm(code, KEY_STUB_VA))
    pick = None
    cands = []
    for i, x in enumerate(ins):
        if x.mnemonic.startswith("add") and "r2" in x.op_str and "#6" in x.op_str:
            nxt = ins[i + 1] if i + 1 < len(ins) else None
            cands.append((hex(x.address), x.mnemonic, x.op_str,
                          nxt.mnemonic if nxt else "", nxt.op_str if nxt else ""))
            if nxt and nxt.mnemonic == "cmp" and ("#0x18" in nxt.op_str or "#24" in nxt.op_str):
                pick = i
                break
    assert pick is not None, f"Page-6 adds r2,#6 pattern not found: {cands}"
    adds = ins[pick]
    beq = ins[pick - 1]
    assert beq.mnemonic == "beq", beq.mnemonic
    do_mt_va = int(beq.op_str.lstrip("#"), 0)
    subs = ins[pick + 3]
    kp_set_va = subs.address + subs.size
    append_va = KEY_STUB_VA + len(code)
    src = [
        "ldrb.w r1, [r3, #%d]" % S_PICK_TGT_B,
        "cmp r1, #0", "bne p6_stack",
        # main film picker: base = current page, then next page (wrap)
        "movs r1, #0",
        "cmp r2, #6", "blo p6_base",
        "movs r1, #6",
        "cmp r2, #12", "blo p6_base",
        "movs r1, #12",
        "cmp r2, #18", "blo p6_base",
        "movs r1, #18",
        "p6_base:",
        "sub r6, r2, r1",
        "adds r1, #6",
        "cmp r1, #24", "blo p6_ok",
        "movs r1, #0",
        "p6_ok:",
        "add r2, r1, r6",
        "str r1, [r3, #%d]" % V2.S_SCROLL,
        f"b #{kp_set_va:#x}",
        # stack LUT picker (25 items): keep old behavior
        "p6_stack:",
        "adds r2, #6", "cmp r2, r7", "blo p6_set", "subs r2, r2, r7",
        "p6_set:", f"b #{kp_set_va:#x}",
    ]
    new = S.assemble(src, append_va, "p6_page")
    patched = bytearray(code)
    br = S.assemble([f"b.w #{append_va:#x}"], adds.address, "p6_br")
    off = adds.address - KEY_STUB_VA
    patched[off:off + 4] = br
    patched.extend(new)
    assert len(patched) <= KEY_STUB_MAX, (len(patched), KEY_STUB_MAX)
    return bytes(patched), {
        "page6_patch": hex(adds.address), "page6_new": hex(append_va),
        "kp_set": hex(kp_set_va), "do_mt": hex(do_mt_va),
        "added": len(new),
    }


def main() -> None:
    global FONT_SLOT_BYTES, FONT_VA, FONT_TAG_VA, FONT_BYTES, FONT_NGLYPHS
    global FONT_GLYPHS_OFF, FONT_CRC32, FONT_FILE_BYTES
    os.makedirs(OUT_DIR, exist_ok=True)
    A.selftest()

    for mod in (V2, V3, V120, V123, V130, V1302, V131, V132, V133, V134, V135, V136, V137, V138):
        for name in ("DATA_OFF", "DATA_MAX", "DATA_VA", "RESERVE_OFF", "RESERVE_MAX"):
            if hasattr(mod, name):
                setattr(mod, name, globals()[name])

    widths_padded, glyph_bitmaps, data_sec, sym, n_glyphs, seen, rs, n_slots, glyphs_off = _exec_with_v139(V138.build_v138_strings_and_font)()
    widths_padded, glyph_bitmaps = patch_descenders_v1316(widths_padded, glyph_bitmaps, seen)
    font_file, font_payload, glyphs_off_chk, crc = V131.build_font_file_v2(widths_padded, glyph_bitmaps, n_slots)
    assert glyphs_off_chk == glyphs_off
    FONT_SLOT_BYTES, FONT_VA, FONT_TAG_VA = V131.compute_font_layout_v2(len(font_payload))
    FONT_BYTES, FONT_NGLYPHS, FONT_GLYPHS_OFF = len(font_payload), n_slots, glyphs_off
    FONT_CRC32, FONT_FILE_BYTES = crc, len(font_file)
    assert DBG_PAD_END <= FONT_VA - 0x500, f"font guard too small: {FONT_VA - DBG_PAD_END}"

    for _k in ("FONT_SLOT_BYTES", "FONT_VA", "FONT_TAG_VA", "FONT_BYTES", "FONT_NGLYPHS",
               "FONT_GLYPHS_OFF", "FONT_CRC32", "FONT_FILE_BYTES", "DATA_OFF", "DATA_MAX", "DATA_VA"):
        for mod in (V131, V132, V133, V134, V135, V136, V137, V138):
            setattr(mod, _k, globals()[_k])
    _exec_with_v139(V131._sync_vas)()

    _prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    fam_rom, desc_rom, uniq_recs = V133._extract_ps_tables()
    film_tab, _, _ = V134._build_film_tables_v134(_prog, uniq_recs)
    hsl_tab = _exec_with_v139(V138._pack_hsl_tab)()

    def px_w(txt: str) -> int:
        return sum(widths_padded[seen[ch]] for ch in txt)
    ft_worst_px = px_w("曲-3高-3影-3饱-3")
    assert ft_worst_px <= 240, f"Fine-tune line too wide: {ft_worst_px}"
    max_card_px, max_card_k = 0, ""
    for k, v in rs.items():
        if k.startswith(("hh", "hf", "hv", "ho", "he", "ht", "hft", "f24_", "vm5h")) and k[-2:] in ("_0", "_1", "_2"):
            w = px_w(v)
            if w > max_card_px:
                max_card_px, max_card_k = w, f"{k}={v!r}"
            assert w <= 240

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
    build_inst     = _exec_with_v139(V133.build_installer_v133)
    build_dbg      = _exec_with_v139(V136.build_dbg_dump_v136)
    build_sync     = _exec_with_v139(V120.build_sync_v120)
    build_vid_app  = _exec_with_v139(V123.build_vid_apply_v123)
    build_fw4k     = _exec_with_v139(V123.build_fw4k_hook_v123)
    build_sscan    = _exec_with_v139(V120.build_sscan_hook_v120)
    build_nat_vis  = _exec_with_v139(V120.build_nat_vis_hook_v120)
    build_idgen    = _exec_with_v139(V120.build_idgen_v120)
    build_lut_read = _exec_with_v139(V120.build_lut_pack_read_v120)
    build_font_uh  = _exec_with_v139(V120.build_font_unhook_v120)
    build_font_rd  = _exec_with_v139(V131.build_font_read_v131)
    build_font_blk = lambda: build_font_rd().ljust(UNHOOK_OFF_IN_BLOCK, b"\x00") + build_font_uh()
    build_ta_tramp = _exec_with_v139(V131.build_text_aa_tramp_v131)
    build_ta_v131  = _exec_with_v139(V131.build_text_aa_v131)
    build_bg_tramp = _exec_with_v139(V132.build_bg_task_tramp_v132)
    build_bg_v139  = _exec_with_v139(V138.build_bg_task_v138)
    build_film_v139 = _exec_with_v139(V138.build_film_apply_v138)

    key_code, page6_meta = patch_page6_key_v1315(build_key_stub_v139(sym))

    parts = [
        ("installer_v139",    build_inst(new_key, new_fb, new_live, new_still, new_vis, new_touch, new_sscan, new_fw4k, new_nat1, new_nat2), INST_OFF, INST_MAX),
        ("fs_write",          V2.build_fs_write(),                 FS_WRITE_OFF,    FS_WRITE_MAX),
        ("cfg_read_v130",     V73.build_cfg_read_v73(),            CFG_READ_OFF,    CFG_READ_MAX),
        ("sync_v130",         build_sync(),                        SYNC_OFF,        SYNC_MAX),
        ("helper",            V2.build_helper(),                   HELPER_OFF,      HELPER_MAX),
        ("tramp",             V2.build_tramp(),                    TRAMP_OFF,       TRAMP_MAX),
        ("swap_v96",          V96.build_swap_v96(),                SWAP_OFF,        SWAP_MAX),
        ("text_aa_tramp",     build_ta_tramp(),                    TEXT_OFF,        TEXT_MAX),
        ("toggle",            V31.build_toggle_pill_30(),          TOGGLE_OFF,      TOGGLE_MAX),
        ("fmt_u32_v81",       V81.build_fmt_u32_v81(sym),          FMT_U32_OFF,     FMT_U32_MAX),
        ("draw_v139",         build_draw_v139(sym),                DRAW_OFF,        DRAW_MAX),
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
        ("live_tramp",        V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt139"),  LIVE_TRAMP_OFF,  LIVE_TRAMP_MAX),
        ("still_tramp",       V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st139"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub_v97",      V97.build_lut_stub_v97(sym),         LUT_STUB_OFF,    LUT_STUB_MAX),
        ("key_stub_v139",     key_code,                            KEY_STUB_OFF,    KEY_STUB_MAX),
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
        ("bg_task_v139",      build_bg_v139(),                     BG_V132_OFF,     BG_V132_MAX),
        ("gyro_tick_v139",    build_gyro_tick_v139(),              GYRO_TICK_OFF,   GYRO_TICK_MAX),
        ("data_v139",         data_sec,                            DATA_OFF,        DATA_MAX),
        ("film_apply_v139",   build_film_v139(),                   FILM_FN_OFF,     FILM_FN_MAX),
        ("film_tab_v139",     film_tab,                            FILM_TAB_OFF,    FILM_TAB_MAX),
        ("dbg_dump_v139",     build_dbg(),                         DBG_DUMP_OFF,    DBG_DUMP_MAX),
        ("hsl_tab_v139",      hsl_tab,                             HSL_TAB_OFF,     HSL_TAB_MAX),
        ("rec_sync_v139",     build_rec_sync_v139(),               REC_SYNC_OFF,    REC_SYNC_MAX),
        ("rec_save_v139",     build_rec_save_v139(),               REC_SAVE_OFF,    REC_SAVE_MAX),
        ("rec_reset_v139",    build_rec_reset_v139(),              REC_RESET_OFF,   REC_RESET_MAX),
        ("rec_io_v139",       build_rec_io_v139(),                 REC_IO_OFF,      REC_IO_MAX),
        ("rec_pre_save_v139", build_rec_pre_save_v139(),           REC_PRE_SAVE_OFF, REC_PRE_SAVE_MAX),
        ("rec_pre_load_v139", build_rec_pre_load_v139(),           REC_PRE_LOAD_OFF, REC_PRE_LOAD_MAX),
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
    assert not any(img[RESERVE_OFF:NAMES_OFF])

    recs = V110.LSEL.load_pack(V110.V1.NOVALUTS)
    for i, (_, idx, _) in enumerate(V110.ZH.FILMS_ZH):
        off = FILMS_OFF + i * TABLE_BYTES
        img[off:off + TABLE_BYTES] = V110.LSEL.pack_logical(recs[idx][2])

    # ---- v13.16: default names/descriptions -> writable buffers; redirect pointers ----
    for i, (name, _, _) in enumerate(V110.ZH.FILMS_ZH):
        enc = V131.encode_glyph_str(name, seen)
        assert len(enc) <= NAMES_STRIDE, (name, len(enc))
        off = NAMES_OFF + i * NAMES_STRIDE
        img[off:off + len(enc)] = enc
    for i, style in enumerate(BUILTIN_STYLES):
        for line, text in enumerate(STYLE_DESCS[style]):
            enc = V131.encode_glyph_str(text, seen)
            assert len(enc) <= DESC_STRIDE, (text, len(enc))
            off = DESC_OFF + i * DESC_LINES * DESC_STRIDE + line * DESC_STRIDE
            img[off:off + len(enc)] = enc
    ptr_off = sym["film_ptrs"] - PLUGIN_LOAD
    assert 0 <= ptr_off <= len(img) - 24 * 4, hex(ptr_off)
    for i in range(24):
        struct.pack_into("<I", img, ptr_off + i * 4, NAMES_VA + i * NAMES_STRIDE)
    for line, key in enumerate(("f24_l0", "f24_l1", "f24_l2")):
        p_off = sym[key] - PLUGIN_LOAD
        assert 0 <= p_off <= len(img) - 24 * 4, (key, hex(p_off))
        for i in range(24):
            struct.pack_into("<I", img, p_off + i * 4,
                             DESC_VA + i * DESC_LINES * DESC_STRIDE + line * DESC_STRIDE)

    # Names reader + wrapper (reserve region) and path string.
    nr_code = build_names_read_v1315()
    nw_code = build_names_wrap_v1315()
    assert len(nr_code) <= NAMES_READ_MAX and len(nw_code) <= NAMES_WRAP_MAX
    img[NAMES_READ_OFF:NAMES_READ_OFF + len(nr_code)] = nr_code
    img[NAMES_PATH_OFF:NAMES_PATH_OFF + len(NAMES_PATH)] = NAMES_PATH
    img[NAMES_WRAP_OFF:NAMES_WRAP_OFF + len(nw_code)] = nw_code

    # Patch the installer's single `bl LUT_READ_VA` to the wrapper.
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
    _inst_off = INST_OFF
    _inst_len = budget["installer_v139"]["len"]
    _inst_va = PLUGIN_LOAD + _inst_off
    _md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    _calls = []
    for _ins in _md.disasm(img[_inst_off:_inst_off + _inst_len], _inst_va):
        if _ins.mnemonic == "bl":
            try:
                _tgt = int(_ins.op_str.replace("#", ""), 0)
            except ValueError:
                continue
            if _tgt == LUT_READ_VA:
                _calls.append(_ins.address)
    assert len(_calls) == 1, f"expected one installer bl LUT_READ, got {_calls}"
    _call_va = _calls[0]
    _new_call = S.assemble([f"bl #{NAMES_WRAP_VA:#x}"], _call_va, "names_wrap_call")
    _call_off = _call_va - PLUGIN_LOAD
    img[_call_off:_call_off + 4] = _new_call

    struct.pack_into("<4sIIIIIII", img, 0, b"G95P", 0x00200001, PLUGIN_SIZE, 0x20, PLUGIN_LOAD, 0, 1, 1)
    struct.pack_into("<I", img, 0x14, zlib.crc32(img) & 0xFFFFFFFF)
    blob = bytes(img)
    sha = hashlib.sha256(blob).hexdigest()
    fsha = hashlib.sha256(font_file).hexdigest()
    open(OUT, "wb").write(blob)
    open(OUT_FONT, "wb").write(font_file)

    meta = {
        "version": "NOVA v13.16-zh names+desc", "path": OUT, "size": len(blob), "sha256": sha,
        "page6_key": page6_meta,
        "state_va": hex(STATE_VA), "state_magic": "N13N", "plugin_load": hex(PLUGIN_LOAD),
        "font": {
            "version": FONT_V2_VER, "path": OUT_FONT, "size": len(font_file), "sha256": fsha,
            "payload_bytes": FONT_BYTES, "n_slots": FONT_NGLYPHS, "n_glyphs": n_glyphs,
            "max_glyphs": FONT_V2_MAX_GLYPHS, "glyphs_off": FONT_GLYPHS_OFF,
            "payload_crc32": f"{FONT_CRC32:08x}", "va": hex(FONT_VA), "tag_va": hex(FONT_TAG_VA),
            "tag_magic": "NVF2", "slot_bytes": FONT_SLOT_BYTES,
        },
        "scheme1_recipes": {
            "sd_path": "A:\\G95REC.BIN", "file_bytes": REC_FILE_SZ, "magic": "RCP2", "ver": REC_VER,
            "migrates_from": "RCP1 (148 B)", "slots": REC_SLOTS, "pre_slots": PRE_SLOTS,
            "bss_va": hex(REC_BSS_VA), "bss_sz": REC_BSS_SZ,
            "pre_save_va": hex(REC_PRE_SAVE_VA), "pre_load_va": hex(REC_PRE_LOAD_VA),
            "io_va": hex(REC_IO_VA), "ft_worst_px": ft_worst_px,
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
            "ver": GYRO_VER, "multi_clip": True, "full_max": GYRO_FULL_MAX, "cmp_max": GYRO_CMP_MAX,
            "buf_va": hex(GYRO_BUF_VA), "clr_bytes": GYRO_CLR_BYTES,
            "guard_hi_bytes": DB_STAGE_VA - (GYRO_BUF_VA + GYRO_CLR_BYTES),
            "sd_path": "A:\\G95GYRO.BIN",
        },
        "max_card_px": max_card_px, "max_card_key": max_card_k,
        "reserve_free": RESERVE_MAX, "budget": budget,
    }
    json.dump(meta, open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    json.dump({
        "version": "v13.16-names+desc",
        "font_sha256": fsha,
        "glyphs": seen,
        "names": [n for n, _, _ in V110.ZH.FILMS_ZH],
    }, open(os.path.join(OUT_DIR, "glyph_map.json"), "w", encoding="utf-8"),
        indent=2, ensure_ascii=False)
    print(f"BUILT NOVA v13.11-zh: {OUT} ({len(blob)} B, sha256={sha[:12]}...)")
    print(f"  G95FONT.BIN v2 : {fsha[:12]}... ({n_glyphs}/{FONT_V2_MAX_GLYPHS} glyphs)")
    print(f"  RCP2 (208 B)   : REC_TAB[25] + PRE_REC[12] (migrates RCP1 148 B!), ft_worst={ft_worst_px}/240 px")
    print(f"  draw/key_stub  : {budget['draw_v139']['len']}/{budget['draw_v139']['max']} B | {budget['key_stub_v139']['len']}/{budget['key_stub_v139']['max']} B")
    print(f"  rec_io/preS/L  : {budget['rec_io_v139']['len']}/{budget['rec_pre_save_v139']['len']}/{budget['rec_pre_load_v139']['len']} B")
    print(f"  gyro_tick_v139 : {budget['gyro_tick_v139']['len']}/{budget['gyro_tick_v139']['max']} B (multi-clip re-arm!)")
    print(f"  font_guard     : {FONT_VA - DBG_PAD_END} B | reserve_free={RESERVE_MAX:,} B")


if __name__ == "__main__":
    main()
