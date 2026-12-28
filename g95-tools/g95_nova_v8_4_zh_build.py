#!/usr/bin/env python3
"""G95 NOVA v8.4 — Fix ARM/Thumb ISA Mismatch on DCACHE_CLEAN + Cold-Boot Zero-Write Hardening.

Fixes P0 reboot from v8.3 (incident_2026-12-16_v83_playback_reboot.json):
  1. DCACHE_CLEAN (0x8434AFFC) is an ARM-mode function (e92d4030: push {r4, r5, lr}).
     Replaced all 4 Thumb 'bl #0x8434affc' sites (swap, vid_apply x2, ae_night) with
     ARM-interworking 'movw/movt r12, #0x8434affc; blx r12' (matching hardware-verified sync_v40).
  2. Cold-boot zero-write hardening:
     - vid_apply_v84 skips writing REC_LIMIT_SITE / VID_QID_SITE (and skips DCACHE_CLEAN/SYNC_VA)
       whenever the site already holds the target halfword.
     - ae_night_apply_v84 verifies the G95 AE table self-pointer ([AE_ENTRY_VA+8] == 0x04394868)
       and skips writing + DCACHE_CLEAN whenever Tv/Sv_lo/Sv_hi already match.
  3. Retains 100% of v8.3 features (Open Gate 4:3, Cinema 4K, Rec Tally Red Frame, Recording-Safe
     Auto-Save Guard, Real Shutter/Power Count, Night Red Screen 1-5, Min Shutter, Auto-ISO Limits,
     Silent Auto-Save Footer, 6..12 Expandable Presets, Nullable Stack LUT, 24-Film Style Cards).

New file (AGENTS rule 13: never overwrite previous builders/snapshots).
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
import g95_lut_compose as COMP                                    # noqa: E402
import g95_lut_select as LSEL                                     # noqa: E402
import g95_lut_selector_build as S                                # noqa: E402
import g95_nova_v1_build as V1                                    # noqa: E402
import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v2_zh_build as ZH                                 # noqa: E402
import g95_nova_v3_zh_build as V3                                 # noqa: E402
import g95_nova_v3_1_zh_build as V31                              # noqa: E402
import g95_nova_v3_4_zh_build as V34                              # noqa: E402
import g95_nova_v3_5_zh_build as V35                              # noqa: E402
import g95_nova_v4_0_zh_build as V40                              # noqa: E402
import g95_nova_v4_1_zh_build as V41                              # noqa: E402
import g95_nova_v4_2_zh_build as V42                              # noqa: E402
import g95_nova_v5_0_zh_build as V50                              # noqa: E402
import g95_nova_v6_0_zh_build as V60                              # noqa: E402
import g95_nova_v6_1_zh_build as V61                              # noqa: E402
import g95_nova_v7_0_zh_build as V70                              # noqa: E402
import g95_nova_v7_3_zh_build as V73                              # noqa: E402
import g95_nova_v8_0_zh_build as V80                              # noqa: E402
import g95_nova_v8_1_zh_build as V81                              # noqa: E402
import g95_nova_v8_2_zh_build as V82                              # noqa: E402
import g95_nova_v8_3_zh_build as V83                              # noqa: E402

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v8_4_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
PLUGIN_LOAD = V83.PLUGIN_LOAD
HOLD_SCANS, SW30_MASK, MUTE_MASK = V83.HOLD_SCANS, V83.SW30_MASK, V83.MUTE_MASK

VID_QID_SITE, VID_QID_ORIG, VID_QID_OG43, VID_QID_C4K = (
    V83.VID_QID_SITE, V83.VID_QID_ORIG, V83.VID_QID_OG43, V83.VID_QID_C4K)
AE_SELF_PTR = A.runtime_to_program_common(V83.AE_ENTRY_VA)        # 0x04394868 (verified at AE_ENTRY_VA + 8!)

REC_STATE_VA, COL_REC_RED = V83.REC_STATE_VA, V83.COL_REC_RED
CAMINFO_NVRAM_VA, SHUTTER_BUF_VA = V83.CAMINFO_NVRAM_VA, V83.SHUTTER_BUF_VA
ACRE_TSK, DLY_TSK, CARD_PRESENT_FN = V83.ACRE_TSK, V83.DLY_TSK, V83.CARD_PRESENT_FN
TASK_PTR_ARR, THRD_MAGIC = V83.TASK_PTR_ARR, V83.THRD_MAGIC
MTX_STATE_VA, MTX_TABLE_A_VA, MTX_TABLE_B_VA = V83.MTX_STATE_VA, V83.MTX_TABLE_A_VA, V83.MTX_TABLE_B_VA
NIGHT_ORIG_VA, NIGHT_SAVED_VA = V83.NIGHT_ORIG_VA, V83.NIGHT_SAVED_VA
AE_ENTRY_VA, AE_FLASH1_VA, AE_FLASH2_VA = V83.AE_ENTRY_VA, V83.AE_FLASH1_VA, V83.AE_FLASH2_VA
PRESETS_VA, PRE_CAP_VA, PRE_SCROLL_VA, PRE_SEL_VA = (
    V83.PRESETS_VA, V83.PRE_CAP_VA, V83.PRE_SCROLL_VA, V83.PRE_SEL_VA)
MAX_PRESETS, CFG_BYTES, CFG_VER = V83.MAX_PRESETS, V83.CFG_BYTES, V83.CFG_VER
BG_CTSK_VA, BG_TASK_ID_VA, BG_SAVES_VA, BG_LAST_KEY_VA = (
    V83.BG_CTSK_VA, V83.BG_TASK_ID_VA, V83.BG_SAVES_VA, V83.BG_LAST_KEY_VA)
BG_CFG_GEN_VA, BG_SAVED_GEN_VA, BG_UI_REQ_GEN_VA, BG_UI_SEEN_GEN_VA = (
    V83.BG_CFG_GEN_VA, V83.BG_SAVED_GEN_VA, V83.BG_UI_REQ_GEN_VA, V83.BG_UI_SEEN_GEN_VA)
BG_SESSION_DIRTY_VA = V83.BG_SESSION_DIRTY_VA
BG_STACK_VA, BG_STACK_SIZE = V83.BG_STACK_VA, V83.BG_STACK_SIZE
WORK_LUT_VA, LUT2_TMP_VA, STOCK_BUF_VA = V83.WORK_LUT_VA, V83.LUT2_TMP_VA, V83.STOCK_BUF_VA
S_BG_TID, S_BG_TICKS, S_BG_SAVES = V83.S_BG_TID, V83.S_BG_TICKS, V83.S_BG_SAVES
KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = V83.KEY_SITE, V83.KEY_ORIG, V83.KEY_TARGET, V83.KEY_STATE
FUNNEL_SITE, FUNNEL_ORIG, FUNNEL_CONT, SCREEN_CTX, EGL_WAIT_CLIENT = (
    V83.FUNNEL_SITE, V83.FUNNEL_ORIG, V83.FUNNEL_CONT, V83.SCREEN_CTX, V83.EGL_WAIT_CLIENT)
LIVE_HOOK, LIVE_ORIG, LIVE_STALE = V83.LIVE_HOOK, V83.LIVE_ORIG, V83.LIVE_STALE
STILL_HOOK, STILL_ORIG, STILL_STALE, LUT_ORIG_RT = (
    V83.STILL_HOOK, V83.STILL_ORIG, V83.STILL_STALE, V83.LUT_ORIG_RT)
VIS_SITE, VIS_ORIG, VIS_APPLY, VIS_REAPPLY, LOCK13_ACQ, LOCK13_REL = (
    V83.VIS_SITE, V83.VIS_ORIG, V83.VIS_APPLY, V83.VIS_REAPPLY, V83.LOCK13_ACQ, V83.LOCK13_REL)
REC_LIMIT_SITE, REC_LIMIT_ORIG, REC_LIMIT_PATCH = (
    V83.REC_LIMIT_SITE, V83.REC_LIMIT_ORIG, V83.REC_LIMIT_PATCH)
FS_PARSE, FS_OPEN, FS_READ, FS_WRITE, FS_CLOSE, FS_FLUSH, DCACHE_CLEAN = (
    V83.FS_PARSE, V83.FS_OPEN, V83.FS_READ, V83.FS_WRITE, V83.FS_CLOSE, V83.FS_FLUSH, V83.DCACHE_CLEAN)
LOWBUF, GUARD_VA, STATE_VA = V83.LOWBUF, V83.GUARD_VA, V83.STATE_VA
STATE_MAGIC = 0x4E563834                                          # 'NV84'
CFG_MAGIC, CFG_XOR, STATE_BYTES, PATH_LUTS = V83.CFG_MAGIC, V83.CFG_XOR, V83.STATE_BYTES, V83.PATH_LUTS
S_TRIG, S_HOLD, S_REPLAY, S_REPLAY_KEY, S_PREV_RAW, S_VIS_HITS, S_HOME_ROW = (
    V83.S_TRIG, V83.S_HOLD, V83.S_REPLAY, V83.S_REPLAY_KEY, V83.S_PREV_RAW,
    V83.S_VIS_HITS, V83.S_HOME_ROW)
S_PRE_RET_B, S_TEST_STEP_B, S_TEST_TAKEN_B, S_EXT_LUTS_B = (
    V83.S_PRE_RET_B, V83.S_TEST_STEP_B, V83.S_TEST_TAKEN_B, V83.S_EXT_LUTS_B)
S_LUT2_FILM_B, S_LUT2_STR_B, S_PICK_TGT_B, S_OVL_GUIDE_B, S_OVL_SAFE_B = (
    V83.S_LUT2_FILM_B, V83.S_LUT2_STR_B, V83.S_PICK_TGT_B, V83.S_OVL_GUIDE_B, V83.S_OVL_SAFE_B)
S_NIGHT_LVL_B, S_AE_MINSS_B, S_AE_ISO_B, S_OVL_REC_B, S_VID_MODE_B = (
    V83.S_NIGHT_LVL_B, V83.S_AE_MINSS_B, V83.S_AE_ISO_B, V83.S_OVL_REC_B, V83.S_VID_MODE_B)

# ---- v8.4 Section Layout (identical to v8.3, within 128 KiB: 0x847D0000..0x847EFFFF) ----
INST_OFF, INST_MAX = V83.INST_OFF, V83.INST_MAX
FS_WRITE_OFF, FS_WRITE_MAX = V83.FS_WRITE_OFF, V83.FS_WRITE_MAX
CFG_READ_OFF, CFG_READ_MAX = V83.CFG_READ_OFF, V83.CFG_READ_MAX
SYNC_OFF, SYNC_MAX = V83.SYNC_OFF, V83.SYNC_MAX
HELPER_OFF, HELPER_MAX = V83.HELPER_OFF, V83.HELPER_MAX
PATHS_OFF, PATHS_MAX = V83.PATHS_OFF, V83.PATHS_MAX
TRAMP_OFF, TRAMP_MAX = V83.TRAMP_OFF, V83.TRAMP_MAX
SWAP_OFF, SWAP_MAX = V83.SWAP_OFF, V83.SWAP_MAX
TEXT_OFF, TEXT_MAX = V83.TEXT_OFF, V83.TEXT_MAX
TOGGLE_OFF, TOGGLE_MAX = V83.TOGGLE_OFF, V83.TOGGLE_MAX
FMT_U32_OFF, FMT_U32_MAX = V83.FMT_U32_OFF, V83.FMT_U32_MAX
DRAW_OFF, DRAW_MAX = V83.DRAW_OFF, V83.DRAW_MAX
BG_TASK_OFF, BG_TASK_MAX = V83.BG_TASK_OFF, V83.BG_TASK_MAX
REDRAW_OFF, REDRAW_MAX = V83.REDRAW_OFF, V83.REDRAW_MAX
ERASE_OFF, ERASE_MAX = V83.ERASE_OFF, V83.ERASE_MAX
VID_APPLY_OFF, VID_APPLY_MAX = V83.VID_APPLY_OFF, 0x0110
AE_NIGHT_OFF, AE_NIGHT_MAX = 0x25F0, 0x01B0
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = V83.LIVE_TRAMP_OFF, V83.LIVE_TRAMP_MAX
STILL_TRAMP_OFF, STILL_TRAMP_MAX = V83.STILL_TRAMP_OFF, V83.STILL_TRAMP_MAX
LUT_STUB_OFF, LUT_STUB_MAX = V83.LUT_STUB_OFF, V83.LUT_STUB_MAX
KEY_STUB_OFF, KEY_STUB_MAX = V83.KEY_STUB_OFF, V83.KEY_STUB_MAX
VIS_HOOK_OFF, VIS_HOOK_MAX = V83.VIS_HOOK_OFF, V83.VIS_HOOK_MAX
VIS_REAP_OFF, VIS_REAP_MAX = V83.VIS_REAP_OFF, V83.VIS_REAP_MAX
LUT_READ_OFF, LUT_READ_MAX = V83.LUT_READ_OFF, V83.LUT_READ_MAX
WIDTH_OFF, WIDTH_MAX = V83.WIDTH_OFF, V83.WIDTH_MAX
DATA_OFF, DATA_MAX = V83.DATA_OFF, V83.DATA_MAX
FONT_OFF, FONT_MAX = V83.FONT_OFF, V83.FONT_MAX
ID_LUT_OFF = V83.ID_LUT_OFF
TABLE_BYTES, FILM_COUNT, FILMS_OFF, PLUGIN_SIZE, SECTION_BYTES = (
    V83.TABLE_BYTES, V83.FILM_COUNT, V83.FILMS_OFF, V83.PLUGIN_SIZE, V83.SECTION_BYTES)

INST_VA, FS_WRITE_VA, CFG_READ_VA, SYNC_VA = V83.INST_VA, V83.FS_WRITE_VA, V83.CFG_READ_VA, V83.SYNC_VA
HELPER_VA, PATH_LOG_VA, PATH_CFG_VA, PATH_LUTS_VA = (
    V83.HELPER_VA, V83.PATH_LOG_VA, V83.PATH_CFG_VA, V83.PATH_LUTS_VA)
TRAMP_VA, SWAP_VA, TEXT_VA, TOGGLE_VA, FMT_U32_VA = (
    V83.TRAMP_VA, V83.SWAP_VA, V83.TEXT_VA, V83.TOGGLE_VA, V83.FMT_U32_VA)
DRAW_VA, BG_TASK_VA, REDRAW_VA, ERASE_VA = V83.DRAW_VA, V83.BG_TASK_VA, V83.REDRAW_VA, V83.ERASE_VA
VID_APPLY_VA, AE_NIGHT_VA = PLUGIN_LOAD + VID_APPLY_OFF, PLUGIN_LOAD + AE_NIGHT_OFF
LIVE_TRAMP_VA, STILL_TRAMP_VA, LUT_STUB_VA, KEY_STUB_VA = (
    V83.LIVE_TRAMP_VA, V83.STILL_TRAMP_VA, V83.LUT_STUB_VA, V83.KEY_STUB_VA)
VIS_HOOK_VA, VIS_REAP_VA, LUT_READ_VA = V83.VIS_HOOK_VA, V83.VIS_REAP_VA, V83.LUT_READ_VA
WIDTH_VA, DATA_VA, FONT_VA, ID_LUT_VA, FILMS_VA = (
    V83.WIDTH_VA, V83.DATA_VA, V83.FONT_VA, V83.ID_LUT_VA, V83.FILMS_VA)
VIEW_W, VIEW_H, PANEL_STRIDE, ERASE_BYTES, FTR_TXT_Y = (
    V83.VIEW_W, V83.VIEW_H, V83.PANEL_STRIDE, V83.ERASE_BYTES, V83.FTR_TXT_Y)


def build_swap_v84() -> bytes:
    """v8.4 Swap Hook: uses ARM-interworking 'blx r12' for ARM-mode DCACHE_CLEAN (0x8434AFFC)!"""
    src_text = inspect.getsource(V82.build_swap_v82)
    src_text = src_text.replace(
        '"mov r0, r9", *S.mm("r1", ERASE_BYTES), f"bl #{DCACHE_CLEAN:#x}",',
        '"mov r0, r9", *S.mm("r1", ERASE_BYTES), *S.mm("r12", DCACHE_CLEAN), "blx r12",'
    ).replace(
        'return S.fix_external_bls(S.assemble(src, SWAP_VA, "swap_v82"), SWAP_VA, [DCACHE_CLEAN])',
        'return S.assemble(src, SWAP_VA, "swap_v84")'
    )
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_swap_v82"]()


def build_vid_apply_v84() -> bytes:
    """v8.4 Fail-closed Video Apply:
    - Uses ARM-interworking 'blx r12' for ARM-mode DCACHE_CLEAN (0x8434AFFC)!
    - Zero-write skip: skips strh / DCACHE_CLEAN / SYNC_VA whenever target halfword already matches!
    """
    src = [
        "push {r3-r6, lr}",
        *S.mm("r5", STATE_VA),
        # ---- 1. 29:59 recording limit ----
        *S.mm("r4", REC_LIMIT_SITE),
        "ldrh r0, [r4]",
        *S.mm("r1", REC_LIMIT_ORIG), "cmp r0, r1", "beq lim_ok",
        *S.mm("r2", REC_LIMIT_PATCH), "cmp r0, r2", "bne lim_skip",
        "lim_ok:",
        "ldr r3, [r5, #%d]" % V2.S_VID_UNLIM, "cmp r3, #0", "beq lim_orig",
        *S.mm("r2", REC_LIMIT_PATCH), "b lim_chk",
        "lim_orig:",
        *S.mm("r2", REC_LIMIT_ORIG),
        "lim_chk:",
        "cmp r0, r2", "beq lim_skip",                             # Zero-write skip if already matching!
        "strh r2, [r4]",
        "mov r0, r4", "movs r1, #0x40", *S.mm("r12", DCACHE_CLEAN), "blx r12",
        "lim_skip:",

        # ---- 2. Open Gate 4:3 (0x207E) & Cinema 4K (0x2080) at 0x841F0D8A ----
        *S.mm("r0", REC_STATE_VA), "ldr r0, [r0]",
        "cmp r0, #5", "beq qid_skip", "cmp r0, #6", "beq qid_skip",
        *S.mm("r4", VID_QID_SITE),
        "ldrh r0, [r4]",
        *S.mm("r1", VID_QID_ORIG), "cmp r0, r1", "beq qid_valid",
        *S.mm("r1", VID_QID_OG43), "cmp r0, r1", "beq qid_valid",
        *S.mm("r1", VID_QID_C4K),  "cmp r0, r1", "bne qid_skip",
        "qid_valid:",
        "ldrb r3, [r5, #%d]" % S_VID_MODE_B,
        "cmp r3, #1", "beq qid_og",
        "cmp r3, #2", "beq qid_c4k",
        *S.mm("r2", VID_QID_ORIG), "b qid_chk",
        "qid_og:", *S.mm("r2", VID_QID_OG43), "b qid_chk",
        "qid_c4k:", *S.mm("r2", VID_QID_C4K),
        "qid_chk:",
        "cmp r0, r2", "beq qid_skip",                             # Zero-write skip if already matching!
        "strh r2, [r4]",
        "mov r0, r4", "movs r1, #0x40", *S.mm("r12", DCACHE_CLEAN), "blx r12",
        f"bl #{SYNC_VA:#x}",
        "qid_skip:",
        "pop {r3-r6, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, VID_APPLY_VA, "vid_apply_v84"), VID_APPLY_VA, [SYNC_VA])


def build_ae_night_apply_v84(sym: dict[str, int]) -> bytes:
    """v8.4 AE Min Shutter + Auto-ISO + Night Red Screen:
    - Uses ARM-interworking 'blx r12' for ARM-mode DCACHE_CLEAN (0x8434AFFC)!
    - Fail-closed self-pointer check ([AE_ENTRY_VA + 8] == 0x04394868).
    - Zero-write skip when AE table already holds desired (Tv, Sv_lo, Sv_hi).
    """
    src_text = inspect.getsource(V80.build_ae_night_apply_v80)
    src_text = src_text.replace(
        '*S.mm("r2", AE_ENTRY_VA),\n'
        '        "strh r4, [r2, #0]", "strh r6, [r2, #2]", "strh r7, [r2, #4]",\n'
        '        *S.mm("r2", AE_FLASH1_VA), "strh r4, [r2, #0]",\n'
        '        *S.mm("r2", AE_FLASH2_VA), "strh r4, [r2, #0]",\n'
        '        *S.mm("r0", AE_ENTRY_VA), "movs r1, #0x80", f"bl #{DCACHE_CLEAN:#x}",',
        '*S.mm("r2", AE_ENTRY_VA),\n'
        '        "ldr r0, [r2, #8]", *S.mm("r1", AE_SELF_PTR), "cmp r0, r1", "bne ae_skip",\n'
        '        "ldrh r0, [r2, #0]", "cmp r0, r4", "bne ae_wr",\n'
        '        "ldrh r0, [r2, #2]", "cmp r0, r6", "bne ae_wr",\n'
        '        "ldrh r0, [r2, #4]", "cmp r0, r7", "beq ae_skip",\n'
        '        "ae_wr:",\n'
        '        "strh r4, [r2, #0]", "strh r6, [r2, #2]", "strh r7, [r2, #4]",\n'
        '        *S.mm("r2", AE_FLASH1_VA), "strh r4, [r2, #0]",\n'
        '        *S.mm("r2", AE_FLASH2_VA), "strh r4, [r2, #0]",\n'
        '        *S.mm("r0", AE_ENTRY_VA), "movs r1, #0x80", *S.mm("r12", DCACHE_CLEAN), "blx r12",\n'
        '        "ae_skip:",'
    ).replace(
        'return S.fix_external_bls(S.assemble(src, AE_NIGHT_VA, "ae_night_apply_v80"), AE_NIGHT_VA, [DCACHE_CLEAN])',
        'return S.assemble(src, AE_NIGHT_VA, "ae_night_apply_v84")'
    )
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_ae_night_apply_v80"](sym)


def _sync_vas() -> None:
    V83._sync_vas()
    for name in ("INST_VA", "FS_WRITE_VA", "CFG_READ_VA", "SYNC_VA", "HELPER_VA",
                 "PATH_LOG_VA", "PATH_CFG_VA", "PATH_LUTS_VA", "TRAMP_VA", "SWAP_VA", "TEXT_VA",
                 "TOGGLE_VA", "FMT_U32_VA", "DRAW_VA", "BG_TASK_VA", "REDRAW_VA", "ERASE_VA",
                 "VID_APPLY_VA", "AE_NIGHT_VA", "LIVE_TRAMP_VA", "STILL_TRAMP_VA", "LUT_STUB_VA",
                 "KEY_STUB_VA", "VIS_HOOK_VA", "VIS_REAP_VA", "LUT_READ_VA", "WIDTH_VA", "DATA_VA",
                 "FONT_VA", "ID_LUT_VA", "FILMS_VA", "WORK_LUT_VA", "STOCK_BUF_VA", "PLUGIN_SIZE",
                 "STATE_MAGIC", "STATE_BYTES", "CFG_MAGIC", "SW30_MASK", "DATA_MAX", "FONT_MAX"):
        for mod in (V2, V3, V31, V34, V35, V40, V41, V42, V50, V60, V61, V70, V73, V80, V81, V82, V83):
            if hasattr(mod, name):
                setattr(mod, name, globals()[name])


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    _sync_vas()
    assert V3.WIDTH_VA == WIDTH_VA and V3.FONT_VA == FONT_VA
    assert PLUGIN_LOAD + PLUGIN_SIZE <= 0x847F0000

    new_key = struct.unpack("<I", S.assemble([f"bl #{KEY_STUB_VA:#x}"], KEY_SITE, "k"))[0]
    new_fb = struct.unpack("<I", S.assemble([f"b.w #{TRAMP_VA:#x}"], FUNNEL_SITE, "f"))[0]
    new_live = struct.unpack("<I", S.assemble([f"bl #{LIVE_TRAMP_VA:#x}"], LIVE_HOOK, "l"))[0]
    new_still = struct.unpack("<I", S.assemble([f"b.w #{STILL_TRAMP_VA:#x}"], STILL_HOOK, "s"))[0]
    new_vis = struct.unpack("<I", S.assemble([f"bl #{VIS_HOOK_VA:#x}"], VIS_SITE, "v"))[0]

    str_src = inspect.getsource(V81.build_v81_strings_and_font)
    str_src = str_src.replace('"about_v": "NOVA V8.1"', '"about_v": "NOVA V8.4"')
    str_src = str_src.replace('"ht4_0": "NOVA V8.1"', '"ht4_0": "NOVA V8.4"')
    str_src = str_src.replace('"ho2_2": "待开发后续开启"', '"ho2_2": "取景参考显示"')
    str_src = str_src.replace('"hv2_0": "4:3 全画幅录制", "hv2_1": "无 4K 画幅限制", "hv2_2": "待开发后续开启"',
                              '"hv2_0": "4:3 3328 24p 录制", "hv2_1": "选 4K 24p MP4 开启", "hv2_2": "与隐藏画质二选一"')
    str_src = str_src.replace('"hv3_0": "解锁隐藏高画质", "hv3_1": "隐藏画质设置", "hv3_2": "待开发后续开启"',
                              '"hv3_0": "C4K 4096 24p 100M", "hv3_1": "选 4K 24p MP4 开启", "hv3_2": "与 4:3 画幅二选一"')
    str_ns = dict(globals())
    exec(str_src, str_ns)
    widths, font_bytes, data_sec, sym, n_glyphs = str_ns["build_v81_strings_and_font"]()

    parts = [
        ("installer_v82", V82.build_installer_v82(new_key, new_fb, new_live, new_still, new_vis), INST_OFF, INST_MAX),
        ("fs_write", V2.build_fs_write(), FS_WRITE_OFF, FS_WRITE_MAX),
        ("cfg_read_v84", V73.build_cfg_read_v73(), CFG_READ_OFF, CFG_READ_MAX),
        ("sync_v40", V40.build_sync_v40(), SYNC_OFF, SYNC_MAX),
        ("helper", V2.build_helper(), HELPER_OFF, HELPER_MAX),
        ("tramp", V2.build_tramp(), TRAMP_OFF, TRAMP_MAX),
        ("swap_v84", build_swap_v84(), SWAP_OFF, SWAP_MAX),
        ("text_aa_v73", V73.build_text_aa_v73(), TEXT_OFF, TEXT_MAX),
        ("toggle", V31.build_toggle_pill_30(), TOGGLE_OFF, TOGGLE_MAX),
        ("fmt_u32_v81", V81.build_fmt_u32_v81(sym), FMT_U32_OFF, FMT_U32_MAX),
        ("draw_v83", V83.build_draw_v83(sym), DRAW_OFF, DRAW_MAX),
        ("bg_task_v82", V82.build_bg_task_v82(), BG_TASK_OFF, BG_TASK_MAX),
        ("redraw_v42", V42.build_redraw_v42(), REDRAW_OFF, REDRAW_MAX),
        ("erase", V31.build_erase_v31(), ERASE_OFF, ERASE_MAX),
        ("vid_apply_v84", build_vid_apply_v84(), VID_APPLY_OFF, VID_APPLY_MAX),
        ("ae_night_v84", build_ae_night_apply_v84(sym), AE_NIGHT_OFF, AE_NIGHT_MAX),
        ("live_tramp", V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt84"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st84"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub_v70", V70.build_lut_stub_v70(sym), LUT_STUB_OFF, LUT_STUB_MAX),
        ("key_stub_v83", V83.build_key_stub_v83(), KEY_STUB_OFF, KEY_STUB_MAX),
        ("vis_hook", V35.build_vis_hook_v35(), VIS_HOOK_OFF, VIS_HOOK_MAX),
        ("vis_reap", V41.build_vis_reapply_v41(), VIS_REAP_OFF, VIS_REAP_MAX),
        ("lut_read", V50.build_lut_pack_read_v50(sym), LUT_READ_OFF, LUT_READ_MAX),
        ("widths", widths, WIDTH_OFF, WIDTH_MAX),
        ("data", data_sec, DATA_OFF, DATA_MAX),
        ("font", font_bytes, FONT_OFF, FONT_MAX),
    ]

    img = bytearray(PLUGIN_SIZE)
    budget = {}
    for name, code, off, maxn in parts:
        assert len(code) <= maxn, (name, len(code), maxn)
        img[off:off + len(code)] = code
        budget[name] = {"off": hex(off), "len": len(code), "max": maxn, "free": maxn - len(code)}

    img[PATHS_OFF:PATHS_OFF + len(V1.PATH_LOG)] = V1.PATH_LOG
    img[PATHS_OFF + 0x18:PATHS_OFF + 0x18 + len(V1.PATH_CFG)] = V1.PATH_CFG
    img[PATHS_OFF + 0x30:PATHS_OFF + 0x30 + len(PATH_LUTS)] = PATH_LUTS
    img[ID_LUT_OFF:ID_LUT_OFF + TABLE_BYTES] = LSEL.pack_logical(COMP.identity())
    recs = LSEL.load_pack(V1.NOVALUTS)
    for i, (_, idx, _) in enumerate(ZH.FILMS_ZH):
        off = FILMS_OFF + i * TABLE_BYTES
        img[off:off + TABLE_BYTES] = LSEL.pack_logical(recs[idx][2])

    struct.pack_into("<4sIIIIIII", img, 0, b"G95P", 0x00200001, PLUGIN_SIZE, 0x20, PLUGIN_LOAD, 0, 1, 1)
    struct.pack_into("<I", img, 0x14, zlib.crc32(img) & 0xFFFFFFFF)
    with open(OUT, "wb") as f:
        f.write(img)

    sha = hashlib.sha256(img).hexdigest()
    meta = {
        "version": "v8.4-zh", "path": OUT, "size": len(img), "sha256": sha, "glyphs": n_glyphs,
        "vid_qid_site": hex(VID_QID_SITE), "ae_self_ptr": hex(AE_SELF_PTR),
        "dcache_clean_mode": "ARM_BLX_R12", "budget": budget,
    }
    with open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2, ensure_ascii=False)
    print(f"BUILT NOVA v8.4 ZH (ARM/Thumb Fix + Zero-Write Hardening): "
          f"{OUT} ({len(img)} B) glyphs={n_glyphs} sha256={sha}")
    for n, c, _, mx in parts:
        print(f"  {n:14s}: {len(c):5d} / {mx:5d} B")


if __name__ == "__main__":
    main()
