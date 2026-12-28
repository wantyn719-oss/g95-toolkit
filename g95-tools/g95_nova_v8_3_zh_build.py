#!/usr/bin/env python3
"""G95 NOVA v8.3 — Open Gate 4:3 (3328x2496) + Hidden Cinema 4K (4096x2160) + Complete v8.2 Feature Set.

Upgrades over v8.2 (AGENTS Rules 0, 13, 14, 15):
  1. Open Gate 4:3 (Page 2 Row 2: 视频性能解锁 -> Open Gate 4:3) & Hidden Cinema 4K (Page 2 Row 3: 隐藏画质):
     - Discovered G95's 207-entry Master Video Quality Table at 0x045EE49C (0x0427E5F0) and the exact
       menu_qid -> movie_key switch at link 0x04370D8A (runtime 0x841F0D8A, orig u16 = 0x2079 = 'Q23' 4K 24p MP4).
     - Fail-closed, recording-guarded RAM-only patch of 0x841F0D8A:
       - Stock (S_VID_MODE_B == 0): 0x2079 (4K 3840x2160 23.976p 100M MP4)
       - Open Gate 4:3 (S_VID_MODE_B == 1): 0x207E ('QS3' 3328x2496 4:3 23.976p 100M MP4, AAC audio)
       - Hidden C4K (S_VID_MODE_B == 2): 0x2080 ('424' 4096x2160 Cinema 4K 24.00p 100M MP4, AAC audio)
     - Mutually exclusive; always boots clean to stock 0x2079 (matching GX80 NOVA feat_vq_boot_check safety rule);
       never patches while [0x08030738] == 5 or 6 (recording active); verified + cache-synced via DCACHE_CLEAN.
  2. Retains all v8.2 features: Live 4px Rec Tally Red Frame, Recording-Safe Auto-Save Guard, Real Shutter/Power Count,
     Hardware Night Red Screen (1-5), Min Shutter Speed (8), Auto-ISO Limits (7), Silent Auto-Save Footer,
     6..12 Expandable Presets, Nullable Stack LUT, 24-Film Style Cards.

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

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v8_3_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
PLUGIN_LOAD = V82.PLUGIN_LOAD
HOLD_SCANS, SW30_MASK, MUTE_MASK = V82.HOLD_SCANS, V82.SW30_MASK, V82.MUTE_MASK

# Verified G95 Movie Quality Switch Site (03_program.bin link 0x04370D8A -> runtime 0x841F0D8A!)
VID_QID_SITE = A.program_link_to_runtime(0x04370D8A)              # 0x841F0D8A
VID_QID_ORIG = 0x2079                                             # movs r0, #0x79 ('Q23' 4K 23.976p 100M MP4)
VID_QID_OG43 = 0x207E                                             # movs r0, #0x7E ('QS3' 3328x2496 4:3 Open Gate 23.976p MP4)
VID_QID_C4K = 0x2080                                              # movs r0, #0x80 ('424' 4096x2160 Cinema 4K 24.00p MP4)

# Inherit all verified v8.2 addresses
REC_STATE_VA, COL_REC_RED = V82.REC_STATE_VA, V82.COL_REC_RED
CAMINFO_NVRAM_VA, SHUTTER_BUF_VA = V82.CAMINFO_NVRAM_VA, V82.SHUTTER_BUF_VA
ACRE_TSK, DLY_TSK, CARD_PRESENT_FN = V82.ACRE_TSK, V82.DLY_TSK, V82.CARD_PRESENT_FN
TASK_PTR_ARR, THRD_MAGIC = V82.TASK_PTR_ARR, V82.THRD_MAGIC
MTX_STATE_VA, MTX_TABLE_A_VA, MTX_TABLE_B_VA = V82.MTX_STATE_VA, V82.MTX_TABLE_A_VA, V82.MTX_TABLE_B_VA
NIGHT_ORIG_VA, NIGHT_SAVED_VA = V82.NIGHT_ORIG_VA, V82.NIGHT_SAVED_VA
AE_ENTRY_VA, AE_FLASH1_VA, AE_FLASH2_VA = V82.AE_ENTRY_VA, V82.AE_FLASH1_VA, V82.AE_FLASH2_VA
PRESETS_VA, PRE_CAP_VA, PRE_SCROLL_VA, PRE_SEL_VA = (
    V82.PRESETS_VA, V82.PRE_CAP_VA, V82.PRE_SCROLL_VA, V82.PRE_SEL_VA)
MAX_PRESETS, CFG_BYTES, CFG_VER = V82.MAX_PRESETS, V82.CFG_BYTES, V82.CFG_VER
BG_CTSK_VA, BG_TASK_ID_VA, BG_SAVES_VA, BG_LAST_KEY_VA = (
    V82.BG_CTSK_VA, V82.BG_TASK_ID_VA, V82.BG_SAVES_VA, V82.BG_LAST_KEY_VA)
BG_CFG_GEN_VA, BG_SAVED_GEN_VA, BG_UI_REQ_GEN_VA, BG_UI_SEEN_GEN_VA = (
    V82.BG_CFG_GEN_VA, V82.BG_SAVED_GEN_VA, V82.BG_UI_REQ_GEN_VA, V82.BG_UI_SEEN_GEN_VA)
BG_SESSION_DIRTY_VA = V82.BG_SESSION_DIRTY_VA
BG_STACK_VA, BG_STACK_SIZE = V82.BG_STACK_VA, V82.BG_STACK_SIZE
WORK_LUT_VA, LUT2_TMP_VA, STOCK_BUF_VA = V82.WORK_LUT_VA, V82.LUT2_TMP_VA, V82.STOCK_BUF_VA
S_BG_TID, S_BG_TICKS, S_BG_SAVES = V82.S_BG_TID, V82.S_BG_TICKS, V82.S_BG_SAVES
KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = V82.KEY_SITE, V82.KEY_ORIG, V82.KEY_TARGET, V82.KEY_STATE
FUNNEL_SITE, FUNNEL_ORIG, FUNNEL_CONT, SCREEN_CTX, EGL_WAIT_CLIENT = (
    V82.FUNNEL_SITE, V82.FUNNEL_ORIG, V82.FUNNEL_CONT, V82.SCREEN_CTX, V82.EGL_WAIT_CLIENT)
LIVE_HOOK, LIVE_ORIG, LIVE_STALE = V82.LIVE_HOOK, V82.LIVE_ORIG, V82.LIVE_STALE
STILL_HOOK, STILL_ORIG, STILL_STALE, LUT_ORIG_RT = (
    V82.STILL_HOOK, V82.STILL_ORIG, V82.STILL_STALE, V82.LUT_ORIG_RT)
VIS_SITE, VIS_ORIG, VIS_APPLY, VIS_REAPPLY, LOCK13_ACQ, LOCK13_REL = (
    V82.VIS_SITE, V82.VIS_ORIG, V82.VIS_APPLY, V82.VIS_REAPPLY, V82.LOCK13_ACQ, V82.LOCK13_REL)
REC_LIMIT_SITE, REC_LIMIT_ORIG, REC_LIMIT_PATCH = (
    V82.REC_LIMIT_SITE, V82.REC_LIMIT_ORIG, V82.REC_LIMIT_PATCH)
FS_PARSE, FS_OPEN, FS_READ, FS_WRITE, FS_CLOSE, FS_FLUSH, DCACHE_CLEAN = (
    V82.FS_PARSE, V82.FS_OPEN, V82.FS_READ, V82.FS_WRITE, V82.FS_CLOSE, V82.FS_FLUSH, V82.DCACHE_CLEAN)
LOWBUF, GUARD_VA, STATE_VA = V82.LOWBUF, V82.GUARD_VA, V82.STATE_VA
STATE_MAGIC = 0x4E563833                                          # 'NV83'
CFG_MAGIC, CFG_XOR, STATE_BYTES, PATH_LUTS = V82.CFG_MAGIC, V82.CFG_XOR, V82.STATE_BYTES, V82.PATH_LUTS
S_TRIG, S_HOLD, S_REPLAY, S_REPLAY_KEY, S_PREV_RAW, S_VIS_HITS, S_HOME_ROW = (
    V82.S_TRIG, V82.S_HOLD, V82.S_REPLAY, V82.S_REPLAY_KEY, V82.S_PREV_RAW,
    V82.S_VIS_HITS, V82.S_HOME_ROW)
S_PRE_RET_B, S_TEST_STEP_B, S_TEST_TAKEN_B, S_EXT_LUTS_B = (
    V82.S_PRE_RET_B, V82.S_TEST_STEP_B, V82.S_TEST_TAKEN_B, V82.S_EXT_LUTS_B)
S_LUT2_FILM_B, S_LUT2_STR_B, S_PICK_TGT_B, S_OVL_GUIDE_B, S_OVL_SAFE_B = (
    V82.S_LUT2_FILM_B, V82.S_LUT2_STR_B, V82.S_PICK_TGT_B, V82.S_OVL_GUIDE_B, V82.S_OVL_SAFE_B)
S_NIGHT_LVL_B, S_AE_MINSS_B, S_AE_ISO_B, S_OVL_REC_B = (
    V82.S_NIGHT_LVL_B, V82.S_AE_MINSS_B, V82.S_AE_ISO_B, V82.S_OVL_REC_B)
S_VID_MODE_B = 0xFD                                               # 0=stock 4K, 1=Open Gate 4:3, 2=Cinema 4K (RAM-only safe!)

# ---- v8.3 Section Layout (within 128 KiB: 0x847D0000..0x847EFFFF!) ----
INST_OFF, INST_MAX = 0x0020, 0x03C0
FS_WRITE_OFF, FS_WRITE_MAX = 0x03E0, 0x0060
CFG_READ_OFF, CFG_READ_MAX = 0x0440, 0x0080
SYNC_OFF, SYNC_MAX = 0x04C0, 0x0110
HELPER_OFF, HELPER_MAX = 0x05D0, 0x0020
PATHS_OFF, PATHS_MAX = 0x05F0, 0x0040
TRAMP_OFF, TRAMP_MAX = 0x0630, 0x0030
SWAP_OFF, SWAP_MAX = 0x0660, 0x04D0
TEXT_OFF, TEXT_MAX = 0x0B30, 0x00A0
TOGGLE_OFF, TOGGLE_MAX = 0x0BD0, 0x0080
FMT_U32_OFF, FMT_U32_MAX = 0x0C50, 0x0080
DRAW_OFF, DRAW_MAX = 0x0CD0, 0x14C0
BG_TASK_OFF, BG_TASK_MAX = 0x2190, 0x0190
REDRAW_OFF, REDRAW_MAX = 0x2320, 0x00E0
ERASE_OFF, ERASE_MAX = 0x2400, 0x00E0
VID_APPLY_OFF, VID_APPLY_MAX = 0x24E0, 0x0120                     # +112 B for fail-closed Open Gate 4:3 & Cinema 4K!
AE_NIGHT_OFF, AE_NIGHT_MAX = 0x2600, 0x01A0
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = 0x27A0, 0x0030
STILL_TRAMP_OFF, STILL_TRAMP_MAX = 0x27D0, 0x0030
LUT_STUB_OFF, LUT_STUB_MAX = 0x2800, 0x0540
KEY_STUB_OFF, KEY_STUB_MAX = 0x2D40, 0x09A0
VIS_HOOK_OFF, VIS_HOOK_MAX = 0x36E0, 0x0050
VIS_REAP_OFF, VIS_REAP_MAX = 0x3730, 0x0050
LUT_READ_OFF, LUT_READ_MAX = 0x3780, 0x0110
WIDTH_OFF, WIDTH_MAX = 0x3890, 0x0100
DATA_OFF, DATA_MAX = 0x3990, 0x19F0                               # 6,640 B!
FONT_OFF, FONT_MAX = 0x5380, 0x8F80                               # ends at 0xE300
ID_LUT_OFF = 0xE300
TABLE_BYTES, FILM_COUNT = V2.TABLE_BYTES, V2.FILM_COUNT
FILMS_OFF = ID_LUT_OFF + TABLE_BYTES
PLUGIN_SIZE = FILMS_OFF + FILM_COUNT * TABLE_BYTES                # 131,012 B <= 131,072 B!
SECTION_BYTES = V2.SECTION_BYTES

INST_VA = PLUGIN_LOAD + INST_OFF
FS_WRITE_VA = PLUGIN_LOAD + FS_WRITE_OFF
CFG_READ_VA = PLUGIN_LOAD + CFG_READ_OFF
SYNC_VA = PLUGIN_LOAD + SYNC_OFF
HELPER_VA = PLUGIN_LOAD + HELPER_OFF
PATH_LOG_VA = PLUGIN_LOAD + PATHS_OFF
PATH_CFG_VA = PLUGIN_LOAD + PATHS_OFF + 0x18
PATH_LUTS_VA = PLUGIN_LOAD + PATHS_OFF + 0x30
TRAMP_VA = PLUGIN_LOAD + TRAMP_OFF
SWAP_VA = PLUGIN_LOAD + SWAP_OFF
TEXT_VA = PLUGIN_LOAD + TEXT_OFF
TOGGLE_VA = PLUGIN_LOAD + TOGGLE_OFF
FMT_U32_VA = PLUGIN_LOAD + FMT_U32_OFF
DRAW_VA = PLUGIN_LOAD + DRAW_OFF
BG_TASK_VA = PLUGIN_LOAD + BG_TASK_OFF
REDRAW_VA = PLUGIN_LOAD + REDRAW_OFF
ERASE_VA = PLUGIN_LOAD + ERASE_OFF
VID_APPLY_VA = PLUGIN_LOAD + VID_APPLY_OFF
AE_NIGHT_VA = PLUGIN_LOAD + AE_NIGHT_OFF
LIVE_TRAMP_VA = PLUGIN_LOAD + LIVE_TRAMP_OFF
STILL_TRAMP_VA = PLUGIN_LOAD + STILL_TRAMP_OFF
LUT_STUB_VA = PLUGIN_LOAD + LUT_STUB_OFF
KEY_STUB_VA = PLUGIN_LOAD + KEY_STUB_OFF
VIS_HOOK_VA = PLUGIN_LOAD + VIS_HOOK_OFF
VIS_REAP_VA = PLUGIN_LOAD + VIS_REAP_OFF
LUT_READ_VA = PLUGIN_LOAD + LUT_READ_OFF
WIDTH_VA = PLUGIN_LOAD + WIDTH_OFF
DATA_VA = PLUGIN_LOAD + DATA_OFF
FONT_VA = PLUGIN_LOAD + FONT_OFF
ID_LUT_VA = PLUGIN_LOAD + ID_LUT_OFF
FILMS_VA = PLUGIN_LOAD + FILMS_OFF
VIEW_W, VIEW_H, PANEL_STRIDE, ERASE_BYTES, FTR_TXT_Y = (
    V82.VIEW_W, V82.VIEW_H, V82.PANEL_STRIDE, V82.ERASE_BYTES, V82.FTR_TXT_Y)


def build_vid_apply_v83() -> bytes:
    """Fail-closed Video Apply (v8.3):
    1. 29:59 recording timer (0x84C35A8C: 0xD301 <-> 0xE001).
    2. Open Gate 4:3 / Cinema 4K movie_qid switch (0x841F0D8A: 0x2079 <-> 0x207E / 0x2080),
       ONLY when NOT recording ([0x08030738] != 5 && != 6), fail-closed byte check + SYNC_VA!
    3. Never touches 0x0424C2B6 4K bitrate clamp (4K_CLAMP_UNTOUCHED=OK).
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
        *S.mm("r2", REC_LIMIT_PATCH), "strh r2, [r4]", "b lim_fl",
        "lim_orig:",
        *S.mm("r1", REC_LIMIT_ORIG), "strh r1, [r4]",
        "lim_fl:",
        "mov r0, r4", "movs r1, #0x40", f"bl #{DCACHE_CLEAN:#x}",
        "lim_skip:",

        # ---- 2. Open Gate 4:3 (0x207E) & Cinema 4K (0x2080) at 0x841F0D8A ----
        # Never patch while recording!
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
        *S.mm("r2", VID_QID_ORIG), "b qid_wr",
        "qid_og:", *S.mm("r2", VID_QID_OG43), "b qid_wr",
        "qid_c4k:", *S.mm("r2", VID_QID_C4K),
        "qid_wr:",
        "strh r2, [r4]",
        "mov r0, r4", "movs r1, #0x40", f"bl #{DCACHE_CLEAN:#x}",
        f"bl #{SYNC_VA:#x}",
        "qid_skip:",
        "pop {r3-r6, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, VID_APPLY_VA, "vid_apply_v83"), VID_APPLY_VA,
        [DCACHE_CLEAN, DCACHE_CLEAN, SYNC_VA])


def build_key_stub_v83() -> bytes:
    """v8.3 Key Handler: adds Page 2 Row 2 (Open Gate 4:3) & Row 3 (Cinema 4K) toggles (mutually exclusive!)."""
    src_text = inspect.getsource(V82.build_key_stub_v82)
    src_text = src_text.replace(
        '"k_vid:",\n        "tst r5, #0x1", "bne go_home", "tst r5, #0x12", "beq move_6",\n'
        '        "ldr r2, [r3, #%d]" % V2.S_ROW,\n'
        '        "cmp r2, #1", "beq kv_l", "cmp r2, #5", "beq kv_sav", "b do_mt",',
        '"k_vid:",\n        "tst r5, #0x1", "bne go_home", "tst r5, #0x12", "beq move_6",\n'
        '        "ldr r2, [r3, #%d]" % V2.S_ROW,\n'
        '        "cmp r2, #1", "beq kv_l", "cmp r2, #2", "beq kv_og", "cmp r2, #3", "beq kv_c4k", "cmp r2, #5", "beq kv_sav", "b do_mt",\n'
        '        "kv_og:",\n'
        '        "ldrb r2, [r3, #%d]" % S_VID_MODE_B, "cmp r2, #1", "beq kv_m0", "movs r2, #1", "b kv_ms",\n'
        '        "kv_c4k:",\n'
        '        "ldrb r2, [r3, #%d]" % S_VID_MODE_B, "cmp r2, #2", "beq kv_m0", "movs r2, #2", "b kv_ms",\n'
        '        "kv_m0:", "movs r2, #0",\n'
        '        "kv_ms:", "strb r2, [r3, #%d]" % S_VID_MODE_B, f"bl #{VID_APPLY_VA:#x}", "b do_rd",'
    ).replace(
        '"strb r2, [r3, #%d]" % S_OVL_REC_B,',
        '"strb r2, [r3, #%d]" % S_OVL_REC_B, "strb r2, [r3, #%d]" % S_VID_MODE_B,'
    ).replace(
        '[KEY_TARGET, ERASE_VA, ERASE_VA, VIS_REAP_VA, VIS_REAP_VA, REDRAW_VA, REDRAW_VA,\n'
        '         AE_NIGHT_VA, AE_NIGHT_VA, AE_NIGHT_VA, VID_APPLY_VA, VID_APPLY_VA, VID_APPLY_VA,\n'
        '         AE_NIGHT_VA, REDRAW_VA, ERASE_VA, VIS_REAP_VA]',
        '[KEY_TARGET, ERASE_VA, ERASE_VA, VIS_REAP_VA, VIS_REAP_VA, REDRAW_VA, REDRAW_VA,\n'
        '         AE_NIGHT_VA, AE_NIGHT_VA, AE_NIGHT_VA, VID_APPLY_VA, VID_APPLY_VA, VID_APPLY_VA, VID_APPLY_VA,\n'
        '         AE_NIGHT_VA, REDRAW_VA, ERASE_VA, VIS_REAP_VA]'
    )
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_key_stub_v82"]()


def build_draw_v83(sym: dict[str, int]) -> bytes:
    """v8.3 Renderer: enables Toggle Pills for Page 2 Row 2 (Open Gate 4:3) & Row 3 (Cinema 4K)!"""
    src_text = inspect.getsource(V81.build_draw_v81)
    src_text = src_text.replace(
        '"val_o:", "cmp r8, #0", "beq vo_g", "cmp r8, #1", "beq vo_s", "cmp r8, #3", "beq vo_ng", "cmp r8, #4", "beq nr", "b dr_soon",',
        '"val_o:", "cmp r8, #0", "beq vo_g", "cmp r8, #1", "beq vo_s", "cmp r8, #2", "beq vo_r", "cmp r8, #3", "beq vo_ng", "b nr",'
    ).replace(
        '"vo_s:", "ldrb r2, [r11, #%d]" % S_OVL_SAFE_B, "b dr_tog",',
        '"vo_s:", "ldrb r2, [r11, #%d]" % S_OVL_SAFE_B, "b dr_tog",\n        "vo_r:", "ldrb r2, [r11, #%d]" % S_OVL_REC_B, "b dr_tog",'
    ).replace(
        '"val_v:", "cmp r8, #0", "beq vv_r", "cmp r8, #1", "beq vv_l", "cmp r8, #5", "beq dr_chev", "b dr_soon",',
        '"val_v:", "cmp r8, #0", "beq vv_r", "cmp r8, #1", "beq vv_l", "cmp r8, #2", "beq vv_og", "cmp r8, #3", "beq vv_c4k", "cmp r8, #5", "beq dr_chev", "b dr_soon",'
    ).replace(
        '"vv_l:", "ldr r2, [r11, #%d]" % V2.S_VID_UNLIM, "b dr_tog",',
        '"vv_l:", "ldr r2, [r11, #%d]" % V2.S_VID_UNLIM, "b dr_tog",\n'
        '        "vv_og:", "ldrb r0, [r11, #%d]" % S_VID_MODE_B, "movs r2, #0", "cmp r0, #1", "bne dr_tog", "movs r2, #1", "b dr_tog",\n'
        '        "vv_c4k:", "ldrb r0, [r11, #%d]" % S_VID_MODE_B, "movs r2, #0", "cmp r0, #2", "bne dr_tog", "movs r2, #1", "b dr_tog",'
    )
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_draw_v81"](sym)


def _sync_vas() -> None:
    V82._sync_vas()
    for name in ("INST_VA", "FS_WRITE_VA", "CFG_READ_VA", "SYNC_VA", "HELPER_VA",
                 "PATH_LOG_VA", "PATH_CFG_VA", "PATH_LUTS_VA", "TRAMP_VA", "SWAP_VA", "TEXT_VA",
                 "TOGGLE_VA", "FMT_U32_VA", "DRAW_VA", "BG_TASK_VA", "REDRAW_VA", "ERASE_VA",
                 "VID_APPLY_VA", "AE_NIGHT_VA", "LIVE_TRAMP_VA", "STILL_TRAMP_VA", "LUT_STUB_VA",
                 "KEY_STUB_VA", "VIS_HOOK_VA", "VIS_REAP_VA", "LUT_READ_VA", "WIDTH_VA", "DATA_VA",
                 "FONT_VA", "ID_LUT_VA", "FILMS_VA", "WORK_LUT_VA", "STOCK_BUF_VA", "PLUGIN_SIZE",
                 "STATE_MAGIC", "STATE_BYTES", "CFG_MAGIC", "SW30_MASK", "DATA_MAX", "FONT_MAX"):
        for mod in (V2, V3, V31, V34, V35, V40, V41, V42, V50, V60, V61, V70, V73, V80, V81, V82):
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
    str_src = str_src.replace('"about_v": "NOVA V8.1"', '"about_v": "NOVA V8.3"')
    str_src = str_src.replace('"ht4_0": "NOVA V8.1"', '"ht4_0": "NOVA V8.3"')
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
        ("cfg_read_v83", V73.build_cfg_read_v73(), CFG_READ_OFF, CFG_READ_MAX),
        ("sync_v40", V40.build_sync_v40(), SYNC_OFF, SYNC_MAX),
        ("helper", V2.build_helper(), HELPER_OFF, HELPER_MAX),
        ("tramp", V2.build_tramp(), TRAMP_OFF, TRAMP_MAX),
        ("swap_v82", V82.build_swap_v82(), SWAP_OFF, SWAP_MAX),
        ("text_aa_v73", V73.build_text_aa_v73(), TEXT_OFF, TEXT_MAX),
        ("toggle", V31.build_toggle_pill_30(), TOGGLE_OFF, TOGGLE_MAX),
        ("fmt_u32_v81", V81.build_fmt_u32_v81(sym), FMT_U32_OFF, FMT_U32_MAX),
        ("draw_v83", build_draw_v83(sym), DRAW_OFF, DRAW_MAX),
        ("bg_task_v82", V82.build_bg_task_v82(), BG_TASK_OFF, BG_TASK_MAX),
        ("redraw_v42", V42.build_redraw_v42(), REDRAW_OFF, REDRAW_MAX),
        ("erase", V31.build_erase_v31(), ERASE_OFF, ERASE_MAX),
        ("vid_apply_v83", build_vid_apply_v83(), VID_APPLY_OFF, VID_APPLY_MAX),
        ("ae_night_v80", V80.build_ae_night_apply_v80(sym), AE_NIGHT_OFF, AE_NIGHT_MAX),
        ("live_tramp", V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt83"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st83"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub_v70", V70.build_lut_stub_v70(sym), LUT_STUB_OFF, LUT_STUB_MAX),
        ("key_stub_v83", build_key_stub_v83(), KEY_STUB_OFF, KEY_STUB_MAX),
        ("vis_hook", V35.build_vis_hook_v35(), VIS_HOOK_OFF, VIS_HOOK_MAX),
        ("vis_reap", V41.build_vis_reapply_v41(), VIS_REAP_OFF, VIS_REAP_MAX),
        ("lut_read", V50.build_lut_pack_read_v50(sym), LUT_READ_OFF, LUT_READ_MAX),
        ("widths", widths, WIDTH_OFF, WIDTH_MAX),
        ("data", data_sec, DATA_OFF, DATA_MAX),
        ("font_aa", font_bytes, FONT_OFF, FONT_MAX),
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
        "version": "v8.3-zh", "path": OUT, "size": len(img), "sha256": sha, "glyphs": n_glyphs,
        "vid_qid_site": hex(VID_QID_SITE), "budget": budget,
    }
    with open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2, ensure_ascii=False)
    print(f"BUILT NOVA v8.3 ZH (Open Gate 4:3 + Cinema 4K + Rec Tally + Shutter/Power + Night Red + AE): "
          f"{OUT} ({len(img)} B) glyphs={n_glyphs} sha256={sha}")


if __name__ == "__main__":
    main()
