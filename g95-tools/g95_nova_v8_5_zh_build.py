#!/usr/bin/env python3
"""G95 NOVA v8.5 — Restore Hardware-Verified v7.3 Swap/EGL Contract + Fix STATE_VA Byte Overlaps.

Fixes both issues from v8.4 full regression audit (incident_2026-12-16_v84_swap_regression.json):
  1. Swap / FUNNEL_SITE (0x848DE41E) Contract Restored to Hardware-Verified v7.3 (swap_v60):
     - Open menu: validates SURF_REC via V2._val_surf, calls EGL_WAIT_CLIENT (0x8490F872),
       writes frozen buffer index to *r1 ('str r8, [r5]'), returns 1 (zero flash, zero icon flicker!).
     - Closed menu: validates SURF_REC via V2._val_surf (never dereferences r0!), draws Guides +
       90% Safe Frame + 4px Red Rec Tally ([0x08030738] == 5/6), flushes via ARM 'blx r12' DCACHE_CLEAN.
  2. Eliminated STATE_VA Byte Overlaps:
     - Relocated S_OVL_REC_B from +0xFC (which overlapped S_PRE_RET_B!) to +0xEB.
     - Relocated S_VID_MODE_B from +0xFD (which overlapped S_TEST_STEP_B!) to +0xEC.
  3. Retains all v8.4 fixes (ARM 'blx r12' DCACHE_CLEAN everywhere, cold-boot zero-write hardening)
     and all v8.0-v8.3 features (Open Gate 4:3, Cinema 4K, Rec Tally, Real Shutter/Power Count,
     Night Red Screen 1-5, Min Shutter, Auto-ISO Limits, Silent Footer, 6..12 Presets, Nullable Stack LUT).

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
import g95_nova_v8_4_zh_build as V84                              # noqa: E402

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v8_5_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
PLUGIN_LOAD = V84.PLUGIN_LOAD
HOLD_SCANS, SW30_MASK, MUTE_MASK = V84.HOLD_SCANS, V84.SW30_MASK, V84.MUTE_MASK

VID_QID_SITE, VID_QID_ORIG, VID_QID_OG43, VID_QID_C4K = (
    V84.VID_QID_SITE, V84.VID_QID_ORIG, V84.VID_QID_OG43, V84.VID_QID_C4K)
AE_SELF_PTR = V84.AE_SELF_PTR
REC_STATE_VA, COL_REC_RED = V84.REC_STATE_VA, V84.COL_REC_RED
CAMINFO_NVRAM_VA, SHUTTER_BUF_VA = V84.CAMINFO_NVRAM_VA, V84.SHUTTER_BUF_VA
ACRE_TSK, DLY_TSK, CARD_PRESENT_FN = V84.ACRE_TSK, V84.DLY_TSK, V84.CARD_PRESENT_FN
TASK_PTR_ARR, THRD_MAGIC = V84.TASK_PTR_ARR, V84.THRD_MAGIC
MTX_STATE_VA, MTX_TABLE_A_VA, MTX_TABLE_B_VA = V84.MTX_STATE_VA, V84.MTX_TABLE_A_VA, V84.MTX_TABLE_B_VA
NIGHT_ORIG_VA, NIGHT_SAVED_VA = V84.NIGHT_ORIG_VA, V84.NIGHT_SAVED_VA
AE_ENTRY_VA, AE_FLASH1_VA, AE_FLASH2_VA = V84.AE_ENTRY_VA, V84.AE_FLASH1_VA, V84.AE_FLASH2_VA
PRESETS_VA, PRE_CAP_VA, PRE_SCROLL_VA, PRE_SEL_VA = (
    V84.PRESETS_VA, V84.PRE_CAP_VA, V84.PRE_SCROLL_VA, V84.PRE_SEL_VA)
MAX_PRESETS, CFG_BYTES, CFG_VER = V84.MAX_PRESETS, V84.CFG_BYTES, V84.CFG_VER
BG_CTSK_VA, BG_TASK_ID_VA, BG_SAVES_VA, BG_LAST_KEY_VA = (
    V84.BG_CTSK_VA, V84.BG_TASK_ID_VA, V84.BG_SAVES_VA, V84.BG_LAST_KEY_VA)
BG_CFG_GEN_VA, BG_SAVED_GEN_VA, BG_UI_REQ_GEN_VA, BG_UI_SEEN_GEN_VA = (
    V84.BG_CFG_GEN_VA, V84.BG_SAVED_GEN_VA, V84.BG_UI_REQ_GEN_VA, V84.BG_UI_SEEN_GEN_VA)
BG_SESSION_DIRTY_VA = V84.BG_SESSION_DIRTY_VA
BG_STACK_VA, BG_STACK_SIZE = V84.BG_STACK_VA, V84.BG_STACK_SIZE
WORK_LUT_VA, LUT2_TMP_VA, STOCK_BUF_VA = V84.WORK_LUT_VA, V84.LUT2_TMP_VA, V84.STOCK_BUF_VA
S_BG_TID, S_BG_TICKS, S_BG_SAVES = V84.S_BG_TID, V84.S_BG_TICKS, V84.S_BG_SAVES
KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = V84.KEY_SITE, V84.KEY_ORIG, V84.KEY_TARGET, V84.KEY_STATE
FUNNEL_SITE, FUNNEL_ORIG, FUNNEL_CONT, SCREEN_CTX, EGL_WAIT_CLIENT = (
    V84.FUNNEL_SITE, V84.FUNNEL_ORIG, V84.FUNNEL_CONT, V84.SCREEN_CTX, V84.EGL_WAIT_CLIENT)
LIVE_HOOK, LIVE_ORIG, LIVE_STALE = V84.LIVE_HOOK, V84.LIVE_ORIG, V84.LIVE_STALE
STILL_HOOK, STILL_ORIG, STILL_STALE, LUT_ORIG_RT = (
    V84.STILL_HOOK, V84.STILL_ORIG, V84.STILL_STALE, V84.LUT_ORIG_RT)
VIS_SITE, VIS_ORIG, VIS_APPLY, VIS_REAPPLY, LOCK13_ACQ, LOCK13_REL = (
    V84.VIS_SITE, V84.VIS_ORIG, V84.VIS_APPLY, V84.VIS_REAPPLY, V84.LOCK13_ACQ, V84.LOCK13_REL)
REC_LIMIT_SITE, REC_LIMIT_ORIG, REC_LIMIT_PATCH = (
    V84.REC_LIMIT_SITE, V84.REC_LIMIT_ORIG, V84.REC_LIMIT_PATCH)
FS_PARSE, FS_OPEN, FS_READ, FS_WRITE, FS_CLOSE, FS_FLUSH, DCACHE_CLEAN = (
    V84.FS_PARSE, V84.FS_OPEN, V84.FS_READ, V84.FS_WRITE, V84.FS_CLOSE, V84.FS_FLUSH, V84.DCACHE_CLEAN)
LOWBUF, GUARD_VA, STATE_VA = V84.LOWBUF, V84.GUARD_VA, V84.STATE_VA
STATE_MAGIC = 0x4E563835                                          # 'NV85'
CFG_MAGIC, CFG_XOR, STATE_BYTES, PATH_LUTS = V84.CFG_MAGIC, V84.CFG_XOR, V84.STATE_BYTES, V84.PATH_LUTS
S_TRIG, S_HOLD, S_REPLAY, S_REPLAY_KEY, S_PREV_RAW, S_VIS_HITS, S_HOME_ROW = (
    V84.S_TRIG, V84.S_HOLD, V84.S_REPLAY, V84.S_REPLAY_KEY, V84.S_PREV_RAW,
    V84.S_VIS_HITS, V84.S_HOME_ROW)
S_PRE_RET_B, S_TEST_STEP_B, S_TEST_TAKEN_B, S_EXT_LUTS_B = (
    V84.S_PRE_RET_B, V84.S_TEST_STEP_B, V84.S_TEST_TAKEN_B, V84.S_EXT_LUTS_B)
S_LUT2_FILM_B, S_LUT2_STR_B, S_PICK_TGT_B, S_OVL_GUIDE_B, S_OVL_SAFE_B = (
    V84.S_LUT2_FILM_B, V84.S_LUT2_STR_B, V84.S_PICK_TGT_B, V84.S_OVL_GUIDE_B, V84.S_OVL_SAFE_B)
S_NIGHT_LVL_B, S_AE_MINSS_B, S_AE_ISO_B = V84.S_NIGHT_LVL_B, V84.S_AE_MINSS_B, V84.S_AE_ISO_B
# Relocated to guaranteed-free STATE_VA bytes (0x0CC..0x0EC is unused; zero overlap with 0xFC/0xFD!)
S_OVL_REC_B = 0xEB
S_VID_MODE_B = 0xEC

# ---- v8.5 Section Layout (within 128 KiB: 0x847D0000..0x847EFFFF) ----
INST_OFF, INST_MAX = V84.INST_OFF, V84.INST_MAX
FS_WRITE_OFF, FS_WRITE_MAX = V84.FS_WRITE_OFF, V84.FS_WRITE_MAX
CFG_READ_OFF, CFG_READ_MAX = V84.CFG_READ_OFF, V84.CFG_READ_MAX
SYNC_OFF, SYNC_MAX = V84.SYNC_OFF, V84.SYNC_MAX
HELPER_OFF, HELPER_MAX = V84.HELPER_OFF, V84.HELPER_MAX
PATHS_OFF, PATHS_MAX = V84.PATHS_OFF, V84.PATHS_MAX
TRAMP_OFF, TRAMP_MAX = V84.TRAMP_OFF, V84.TRAMP_MAX
SWAP_OFF, SWAP_MAX = V84.SWAP_OFF, V84.SWAP_MAX
TEXT_OFF, TEXT_MAX = V84.TEXT_OFF, V84.TEXT_MAX
TOGGLE_OFF, TOGGLE_MAX = V84.TOGGLE_OFF, V84.TOGGLE_MAX
FMT_U32_OFF, FMT_U32_MAX = V84.FMT_U32_OFF, V84.FMT_U32_MAX
DRAW_OFF, DRAW_MAX = V84.DRAW_OFF, V84.DRAW_MAX
BG_TASK_OFF, BG_TASK_MAX = V84.BG_TASK_OFF, V84.BG_TASK_MAX
REDRAW_OFF, REDRAW_MAX = V84.REDRAW_OFF, V84.REDRAW_MAX
ERASE_OFF, ERASE_MAX = V84.ERASE_OFF, V84.ERASE_MAX
VID_APPLY_OFF, VID_APPLY_MAX = V84.VID_APPLY_OFF, V84.VID_APPLY_MAX
AE_NIGHT_OFF, AE_NIGHT_MAX = V84.AE_NIGHT_OFF, V84.AE_NIGHT_MAX
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = V84.LIVE_TRAMP_OFF, V84.LIVE_TRAMP_MAX
STILL_TRAMP_OFF, STILL_TRAMP_MAX = V84.STILL_TRAMP_OFF, V84.STILL_TRAMP_MAX
LUT_STUB_OFF, LUT_STUB_MAX = V84.LUT_STUB_OFF, V84.LUT_STUB_MAX
KEY_STUB_OFF, KEY_STUB_MAX = V84.KEY_STUB_OFF, V84.KEY_STUB_MAX
VIS_HOOK_OFF, VIS_HOOK_MAX = V84.VIS_HOOK_OFF, V84.VIS_HOOK_MAX
VIS_REAP_OFF, VIS_REAP_MAX = V84.VIS_REAP_OFF, V84.VIS_REAP_MAX
LUT_READ_OFF, LUT_READ_MAX = V84.LUT_READ_OFF, V84.LUT_READ_MAX
WIDTH_OFF, WIDTH_MAX = V84.WIDTH_OFF, V84.WIDTH_MAX
DATA_OFF, DATA_MAX = V84.DATA_OFF, V84.DATA_MAX
FONT_OFF, FONT_MAX = V84.FONT_OFF, V84.FONT_MAX
ID_LUT_OFF = V84.ID_LUT_OFF
TABLE_BYTES, FILM_COUNT, FILMS_OFF, PLUGIN_SIZE, SECTION_BYTES = (
    V84.TABLE_BYTES, V84.FILM_COUNT, V84.FILMS_OFF, V84.PLUGIN_SIZE, V84.SECTION_BYTES)

INST_VA, FS_WRITE_VA, CFG_READ_VA, SYNC_VA = V84.INST_VA, V84.FS_WRITE_VA, V84.CFG_READ_VA, V84.SYNC_VA
HELPER_VA, PATH_LOG_VA, PATH_CFG_VA, PATH_LUTS_VA = (
    V84.HELPER_VA, V84.PATH_LOG_VA, V84.PATH_CFG_VA, V84.PATH_LUTS_VA)
TRAMP_VA, SWAP_VA, TEXT_VA, TOGGLE_VA, FMT_U32_VA = (
    V84.TRAMP_VA, V84.SWAP_VA, V84.TEXT_VA, V84.TOGGLE_VA, V84.FMT_U32_VA)
DRAW_VA, BG_TASK_VA, REDRAW_VA, ERASE_VA = V84.DRAW_VA, V84.BG_TASK_VA, V84.REDRAW_VA, V84.ERASE_VA
VID_APPLY_VA, AE_NIGHT_VA = V84.VID_APPLY_VA, V84.AE_NIGHT_VA
LIVE_TRAMP_VA, STILL_TRAMP_VA, LUT_STUB_VA, KEY_STUB_VA = (
    V84.LIVE_TRAMP_VA, V84.STILL_TRAMP_VA, V84.LUT_STUB_VA, V84.KEY_STUB_VA)
VIS_HOOK_VA, VIS_REAP_VA, LUT_READ_VA = V84.VIS_HOOK_VA, V84.VIS_REAP_VA, V84.LUT_READ_VA
WIDTH_VA, DATA_VA, FONT_VA, ID_LUT_VA, FILMS_VA = (
    V84.WIDTH_VA, V84.DATA_VA, V84.FONT_VA, V84.ID_LUT_VA, V84.FILMS_VA)
VIEW_W, VIEW_H, PANEL_STRIDE, ERASE_BYTES, FTR_TXT_Y = (
    V84.VIEW_W, V84.VIEW_H, V84.PANEL_STRIDE, V84.ERASE_BYTES, V84.FTR_TXT_Y)


def build_swap_v85() -> bytes:
    """v8.5 Swap Hook — Built DIRECTLY on hardware-verified v7.3 build_swap_v60()!
    - Menu OPEN: identical to v7.3 (V2._val_surf -> EGL_WAIT_CLIENT -> str r8, [r5] -> return 1).
    - Menu CLOSED: validates SURF_REC via V2._val_surf, draws Guides + 90% Safe Frame + 4px Red Rec Tally
      (when S_OVL_REC_B != 0 and [REC_STATE_VA] == 5 or 6), flushes via ARM 'blx r12' DCACHE_CLEAN.
    """
    COL_GUIDE = 0xFFFFFFCC
    COL_SAFE = 0xF5A623AA
    n = [0]

    def hline(x: int, y: int, w: int) -> list[str]:
        n[0] += 1
        k = n[0]
        return [
            *S.mm("r0", y), "mul r0, r9", *S.mm("r1", x * 4), "add r0, r0, r1", "add r0, r8, r0",
            *S.mm("r3", w),
            f"hl{k}:", "str r2, [r0], #4", "subs r3, #1", f"bne hl{k}",
        ]

    def vline(x: int, y: int, h: int) -> list[str]:
        n[0] += 1
        k = n[0]
        return [
            *S.mm("r0", y), "mul r0, r9", *S.mm("r1", x * 4), "add r0, r0, r1", "add r0, r8, r0",
            *S.mm("r3", h),
            f"vl{k}:", "str r2, [r0]", "add r0, r0, r9", "subs r3, #1", f"bne vl{k}",
        ]

    def rect_bar(x: int, y: int, w: int, h: int) -> list[str]:
        n[0] += 1
        k = n[0]
        return [
            *S.mm("r0", y), "mul r0, r9", *S.mm("r1", x * 4), "add r0, r0, r1", "add r4, r8, r0",
            *S.mm("r1", h),
            f"rr{k}:", *S.mm("r3", w), "mov r0, r4",
            f"rc{k}:", "str r2, [r0], #4", "subs r3, #1", f"bne rc{k}",
            "add r4, r4, r9", "subs r1, #1", f"bne rr{k}",
        ]

    src = [
        # ==== Menu OPEN path: 100% identical to hardware-verified v7.3 (swap_v60)! ====
        "push {r4-r11, lr}", "mov r5, r1", *S.mm("r6", STATE_VA),
        "ldr r0, [r6, #%d]" % V2.S_FLAGS, "tst r0, #1", "beq sw_closed",
        *V2._val_surf("sw_no"),
        *S.mm("r0", V2.S_S), "str r7, [r6, r0]",
        *S.mm("r0", V2.S_BUFB), "str r11, [r6, r0]",
        "ldrh r8, [r7, #0x0e]",
        f"bl #{EGL_WAIT_CLIENT:#x}",
        "str r8, [r5]",
        "movs r0, #1", "pop {r4-r11, pc}",

        # ==== Menu CLOSED path: Guides + 90% Safe Frame + 4px Red Rec Tally ====
        "sw_closed:",
        "ldrb r0, [r6, #%d]" % S_OVL_GUIDE_B,
        "ldrb r1, [r6, #%d]" % S_OVL_SAFE_B, "orr r0, r0, r1",
        "ldrb r1, [r6, #%d]" % S_OVL_REC_B, "orr r0, r0, r1",
        "cmp r0, #0", "beq sw_no",
        *V2._val_surf("sw_no"),
        "ldrh r2, [r7, #0x0e]", "cmp r2, #0", "beq sw_b0", "mov r8, r11", "b sw_b1",
        "sw_b0:", "mov r8, r10",
        "sw_b1:",
        # 1. Guides
        "ldrb r4, [r6, #%d]" % S_OVL_GUIDE_B,
        *S.mm("r2", COL_GUIDE),
        "cmp r4, #1", "beq ov_239", "cmp r4, #2", "beq ov_45", "cmp r4, #3", "beq ov_3rd",
        "b ov_safe",
        "ov_239:", *hline(0, 59, VIEW_W), *hline(0, 421, VIEW_W), "b ov_safe",
        "ov_45:", *vline(240, 0, VIEW_H), *vline(624, 0, VIEW_H), "b ov_safe",
        "ov_3rd:",
        *hline(0, 160, VIEW_W), *hline(0, 320, VIEW_W),
        *vline(288, 0, VIEW_H), *vline(576, 0, VIEW_H),
        # 2. Safe Frame (90%)
        "ov_safe:",
        "ldrb r4, [r6, #%d]" % S_OVL_SAFE_B, "cmp r4, #0", "beq ov_rec",
        *S.mm("r2", COL_SAFE),
        *hline(43, 24, 778), *hline(43, 456, 778),
        *vline(43, 24, 432), *vline(821, 24, 432),
        # 3. 4px Bright Red Rec Tally Border (when [REC_STATE_VA] == 5 or 6)
        "ov_rec:",
        "ldrb r4, [r6, #%d]" % S_OVL_REC_B, "cmp r4, #0", "beq ov_fl",
        *S.mm("r0", REC_STATE_VA), "ldr r0, [r0]",
        "cmp r0, #5", "beq ov_rec_dr", "cmp r0, #6", "bne ov_fl",
        "ov_rec_dr:",
        *S.mm("r2", COL_REC_RED),
        *rect_bar(0, 0, VIEW_W, 4),
        *rect_bar(0, VIEW_H - 4, VIEW_W, 4),
        *rect_bar(0, 4, 4, VIEW_H - 8),
        *rect_bar(VIEW_W - 4, 4, 4, VIEW_H - 8),
        "ov_fl:",
        "mov r0, r8", *S.mm("r1", ERASE_BYTES), *S.mm("r12", DCACHE_CLEAN), "blx r12",
        "sw_no:", "movs r0, #0", "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(S.assemble(src, SWAP_VA, "swap_v85"), SWAP_VA, [EGL_WAIT_CLIENT])


def _sync_vas() -> None:
    V84._sync_vas()
    for name in ("INST_VA", "FS_WRITE_VA", "CFG_READ_VA", "SYNC_VA", "HELPER_VA",
                 "PATH_LOG_VA", "PATH_CFG_VA", "PATH_LUTS_VA", "TRAMP_VA", "SWAP_VA", "TEXT_VA",
                 "TOGGLE_VA", "FMT_U32_VA", "DRAW_VA", "BG_TASK_VA", "REDRAW_VA", "ERASE_VA",
                 "VID_APPLY_VA", "AE_NIGHT_VA", "LIVE_TRAMP_VA", "STILL_TRAMP_VA", "LUT_STUB_VA",
                 "KEY_STUB_VA", "VIS_HOOK_VA", "VIS_REAP_VA", "LUT_READ_VA", "WIDTH_VA", "DATA_VA",
                 "FONT_VA", "ID_LUT_VA", "FILMS_VA", "WORK_LUT_VA", "STOCK_BUF_VA", "PLUGIN_SIZE",
                 "STATE_MAGIC", "STATE_BYTES", "CFG_MAGIC", "SW30_MASK", "DATA_MAX", "FONT_MAX",
                 "S_OVL_REC_B", "S_VID_MODE_B"):
        for mod in (V2, V3, V31, V34, V35, V40, V41, V42, V50, V60, V61, V70, V73, V80, V81, V82, V83, V84):
            if hasattr(mod, name):
                setattr(mod, name, globals()[name])


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    _sync_vas()
    assert V82.S_OVL_REC_B == S_OVL_REC_B == 0xEB
    assert V83.S_VID_MODE_B == S_VID_MODE_B == 0xEC
    assert V84.S_VID_MODE_B == S_VID_MODE_B == 0xEC
    assert PLUGIN_LOAD + PLUGIN_SIZE <= 0x847F0000

    new_key = struct.unpack("<I", S.assemble([f"bl #{KEY_STUB_VA:#x}"], KEY_SITE, "k"))[0]
    new_fb = struct.unpack("<I", S.assemble([f"b.w #{TRAMP_VA:#x}"], FUNNEL_SITE, "f"))[0]
    new_live = struct.unpack("<I", S.assemble([f"bl #{LIVE_TRAMP_VA:#x}"], LIVE_HOOK, "l"))[0]
    new_still = struct.unpack("<I", S.assemble([f"b.w #{STILL_TRAMP_VA:#x}"], STILL_HOOK, "s"))[0]
    new_vis = struct.unpack("<I", S.assemble([f"bl #{VIS_HOOK_VA:#x}"], VIS_SITE, "v"))[0]

    str_src = inspect.getsource(V81.build_v81_strings_and_font)
    str_src = str_src.replace('"about_v": "NOVA V8.1"', '"about_v": "NOVA V8.5"')
    str_src = str_src.replace('"ht4_0": "NOVA V8.1"', '"ht4_0": "NOVA V8.5"')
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
        ("cfg_read_v85", V73.build_cfg_read_v73(), CFG_READ_OFF, CFG_READ_MAX),
        ("sync_v40", V40.build_sync_v40(), SYNC_OFF, SYNC_MAX),
        ("helper", V2.build_helper(), HELPER_OFF, HELPER_MAX),
        ("tramp", V2.build_tramp(), TRAMP_OFF, TRAMP_MAX),
        ("swap_v85", build_swap_v85(), SWAP_OFF, SWAP_MAX),
        ("text_aa_v73", V73.build_text_aa_v73(), TEXT_OFF, TEXT_MAX),
        ("toggle", V31.build_toggle_pill_30(), TOGGLE_OFF, TOGGLE_MAX),
        ("fmt_u32_v81", V81.build_fmt_u32_v81(sym), FMT_U32_OFF, FMT_U32_MAX),
        ("draw_v83", V83.build_draw_v83(sym), DRAW_OFF, DRAW_MAX),
        ("bg_task_v82", V82.build_bg_task_v82(), BG_TASK_OFF, BG_TASK_MAX),
        ("redraw_v42", V42.build_redraw_v42(), REDRAW_OFF, REDRAW_MAX),
        ("erase", V31.build_erase_v31(), ERASE_OFF, ERASE_MAX),
        ("vid_apply_v84", V84.build_vid_apply_v84(), VID_APPLY_OFF, VID_APPLY_MAX),
        ("ae_night_v84", V84.build_ae_night_apply_v84(sym), AE_NIGHT_OFF, AE_NIGHT_MAX),
        ("live_tramp", V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt85"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st85"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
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
        "version": "v8.5-zh", "path": OUT, "size": len(img), "sha256": sha, "glyphs": n_glyphs,
        "s_ovl_rec_b": hex(S_OVL_REC_B), "s_vid_mode_b": hex(S_VID_MODE_B),
        "swap_base": "v7.3_swap_v60_contract", "dcache_clean_mode": "ARM_BLX_R12", "budget": budget,
    }
    with open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2, ensure_ascii=False)
    print(f"BUILT NOVA v8.5 ZH (v7.3 Swap Contract + Zero-Overlap STATE_VA + ARM/Thumb Fix): "
          f"{OUT} ({len(img)} B) glyphs={n_glyphs} sha256={sha}")
    for n, c, _, mx in parts:
        print(f"  {n:14s}: {len(c):5d} / {mx:5d} B")


if __name__ == "__main__":
    main()
