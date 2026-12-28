#!/usr/bin/env python3
"""G95 NOVA v9.5 — Auto-Bypass Active LUT in Playback Mode (CAM_MODE_VA 0x05EC82E8 != 1 -> Stock LUT Restore).

Fixes the bug where an active LUT (e.g. B&W Acros) was also applied to the Playback display pipe,
making previously shot color photos appear B&W in Playback:
  - Uses G95's firmware-proven 130-caller st_cam_mode() RAM word:
      CAM_MODE_VA = 0x05EC82E8 ([0x05EC82E0 + 8], from 0x04324DA6, exact twin of GX80 0x2b04c8):
        1 = Shooting / Recording mode (Live View + Still + Video -> apply active LUT)
        != 1 (e.g. 2) = Playback / USB mode -> branch to l_off (restore stock LUT, show true photo colors!)
  - Returning from Playback to Shooting mode ([0x05EC82E8] == 1) immediately re-applies WORK_LUT_VA.
  - Preserves 100% of locked v9.4 hardware-verified features (True MP4 Rec Tally 0x05ECAD00,
    4-Stage clean Open Gate 4:3, DCI C4K, 29:59 unlimited, 3-point alpha menu auto-hide,
    half-shutter close, Night Red Screen, Shutter/Power Count, Auto-ISO, Dual-LUT, polished help texts).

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
import g95_nova_v8_5_zh_build as V85                              # noqa: E402
import g95_nova_v8_6_zh_build as V86                              # noqa: E402
import g95_nova_v8_7_zh_build as V87                              # noqa: E402
import g95_nova_v8_8_zh_build as V88                              # noqa: E402
import g95_nova_v8_9_zh_build as V89                              # noqa: E402
import g95_nova_v9_0_zh_build as V90                              # noqa: E402
import g95_nova_v9_1_zh_build as V91                              # noqa: E402
import g95_nova_v9_2_zh_build as V92                              # noqa: E402
import g95_nova_v9_3_zh_build as V93                              # noqa: E402
import g95_nova_v9_4_zh_build as V94                              # noqa: E402

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v9_5_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
PLUGIN_LOAD = V94.PLUGIN_LOAD
HOLD_SCANS, SW30_MASK, MUTE_MASK = V94.HOLD_SCANS, V94.SW30_MASK, V94.MUTE_MASK

# Verified G95 Camera Mode (03_program.bin @ 0x04324DA6, 130 callers): 1 = Shooting, != 1 = Playback/USB
CAM_MODE_VA = 0x05EC82E8
REC_STATE_VA = V94.REC_STATE_VA

DCACHE_CLEAN_INV = V94.DCACHE_CLEAN_INV
CAP_ASP_SITE, CAP_ASP_ORIG, CAP_ASP_OG43 = V94.CAP_ASP_SITE, V94.CAP_ASP_ORIG, V94.CAP_ASP_OG43
CAP_WIN_SITE, CAP_WIN_STOCK, CAP_WIN_OG43, CAP_WIN_C4K = (
    V94.CAP_WIN_SITE, V94.CAP_WIN_STOCK, V94.CAP_WIN_OG43, V94.CAP_WIN_C4K)
ENC_RES_SITE, ENC_RES_STOCK, ENC_RES_OG43, ENC_RES_C4K = (
    V94.ENC_RES_SITE, V94.ENC_RES_STOCK, V94.ENC_RES_OG43, V94.ENC_RES_C4K)

MENU_ON_VA = V94.MENU_ON_VA
Q23_ROW_VA, Q23_TAG_U32 = V94.Q23_ROW_VA, V94.Q23_TAG_U32
Q23_CLS_STOCK, Q23_ENG_STOCK = V94.Q23_CLS_STOCK, V94.Q23_ENG_STOCK
Q23_CLS_OG43, Q23_ENG_OG43 = V94.Q23_CLS_OG43, V94.Q23_ENG_OG43
Q23_CLS_C4K, Q23_ENG_C4K = V94.Q23_CLS_C4K, V94.Q23_ENG_C4K
AE_SELF_PTR, COL_REC_RED = V94.AE_SELF_PTR, V94.COL_REC_RED
CAMINFO_NVRAM_VA, SHUTTER_BUF_VA = V94.CAMINFO_NVRAM_VA, V94.SHUTTER_BUF_VA
ACRE_TSK, DLY_TSK, CARD_PRESENT_FN = V94.ACRE_TSK, V94.DLY_TSK, V94.CARD_PRESENT_FN
TASK_PTR_ARR, THRD_MAGIC = V94.TASK_PTR_ARR, V94.THRD_MAGIC
MTX_STATE_VA, MTX_TABLE_A_VA, MTX_TABLE_B_VA = V94.MTX_STATE_VA, V94.MTX_TABLE_A_VA, V94.MTX_TABLE_B_VA
NIGHT_ORIG_VA, NIGHT_SAVED_VA = V94.NIGHT_ORIG_VA, V94.NIGHT_SAVED_VA
AE_ENTRY_VA, AE_FLASH1_VA, AE_FLASH2_VA = V94.AE_ENTRY_VA, V94.AE_FLASH1_VA, V94.AE_FLASH2_VA
PRESETS_VA, PRE_CAP_VA, PRE_SCROLL_VA, PRE_SEL_VA = (
    V94.PRESETS_VA, V94.PRE_CAP_VA, V94.PRE_SCROLL_VA, V94.PRE_SEL_VA)
MAX_PRESETS, CFG_BYTES, CFG_VER = V94.MAX_PRESETS, V94.CFG_BYTES, V94.CFG_VER
BG_CTSK_VA, BG_TASK_ID_VA, BG_SAVES_VA, BG_LAST_KEY_VA = (
    V94.BG_CTSK_VA, V94.BG_TASK_ID_VA, V94.BG_SAVES_VA, V94.BG_LAST_KEY_VA)
BG_CFG_GEN_VA, BG_SAVED_GEN_VA, BG_UI_REQ_GEN_VA, BG_UI_SEEN_GEN_VA = (
    V94.BG_CFG_GEN_VA, V94.BG_SAVED_GEN_VA, V94.BG_UI_REQ_GEN_VA, V94.BG_UI_SEEN_GEN_VA)
BG_SESSION_DIRTY_VA = V94.BG_SESSION_DIRTY_VA
BG_STACK_VA, BG_STACK_SIZE = V94.BG_STACK_VA, V94.BG_STACK_SIZE
WORK_LUT_VA, LUT2_TMP_VA, STOCK_BUF_VA = V94.WORK_LUT_VA, V94.LUT2_TMP_VA, V94.STOCK_BUF_VA
S_BG_TID, S_BG_TICKS, S_BG_SAVES = V94.S_BG_TID, V94.S_BG_TICKS, V94.S_BG_SAVES
KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = V94.KEY_SITE, V94.KEY_ORIG, V94.KEY_TARGET, V94.KEY_STATE
FUNNEL_SITE, FUNNEL_ORIG, FUNNEL_CONT, SCREEN_CTX, EGL_WAIT_CLIENT = (
    V94.FUNNEL_SITE, V94.FUNNEL_ORIG, V94.FUNNEL_CONT, V94.SCREEN_CTX, V94.EGL_WAIT_CLIENT)
LIVE_HOOK, LIVE_ORIG, LIVE_STALE = V94.LIVE_HOOK, V94.LIVE_ORIG, V94.LIVE_STALE
STILL_HOOK, STILL_ORIG, STILL_STALE, LUT_ORIG_RT = (
    V94.STILL_HOOK, V94.STILL_ORIG, V94.STILL_STALE, V94.LUT_ORIG_RT)
VIS_SITE, VIS_ORIG, VIS_APPLY, VIS_REAPPLY, LOCK13_ACQ, LOCK13_REL = (
    V94.VIS_SITE, V94.VIS_ORIG, V94.VIS_APPLY, V94.VIS_REAPPLY, V94.LOCK13_ACQ, V94.LOCK13_REL)
REC_LIMIT_SITE, REC_LIMIT_ORIG, REC_LIMIT_PATCH = (
    V94.REC_LIMIT_SITE, V94.REC_LIMIT_ORIG, V94.REC_LIMIT_PATCH)
FS_PARSE, FS_OPEN, FS_READ, FS_WRITE, FS_CLOSE, FS_FLUSH, DCACHE_CLEAN = (
    V94.FS_PARSE, V94.FS_OPEN, V94.FS_READ, V94.FS_WRITE, V94.FS_CLOSE, V94.FS_FLUSH, V94.DCACHE_CLEAN)
LOWBUF, GUARD_VA, STATE_VA = V94.LOWBUF, V94.GUARD_VA, V94.STATE_VA
STATE_MAGIC = 0x4E563935                                          # 'NV95'
CFG_MAGIC, CFG_XOR, STATE_BYTES, PATH_LUTS = V94.CFG_MAGIC, V94.CFG_XOR, V94.STATE_BYTES, V94.PATH_LUTS
S_TRIG, S_HOLD, S_REPLAY, S_REPLAY_KEY, S_PREV_RAW, S_VIS_HITS, S_HOME_ROW = (
    V94.S_TRIG, V94.S_HOLD, V94.S_REPLAY, V94.S_REPLAY_KEY, V94.S_PREV_RAW,
    V94.S_VIS_HITS, V94.S_HOME_ROW)
S_PRE_RET_B, S_TEST_STEP_B, S_TEST_TAKEN_B, S_EXT_LUTS_B = (
    V94.S_PRE_RET_B, V94.S_TEST_STEP_B, V94.S_TEST_TAKEN_B, V94.S_EXT_LUTS_B)
S_LUT2_FILM_B, S_LUT2_STR_B, S_PICK_TGT_B, S_OVL_GUIDE_B, S_OVL_SAFE_B = (
    V94.S_LUT2_FILM_B, V94.S_LUT2_STR_B, V94.S_PICK_TGT_B, V94.S_OVL_GUIDE_B, V94.S_OVL_SAFE_B)
S_NIGHT_LVL_B, S_AE_MINSS_B, S_AE_ISO_B, S_OVL_REC_B, S_VID_MODE_B = (
    V94.S_NIGHT_LVL_B, V94.S_AE_MINSS_B, V94.S_AE_ISO_B, V94.S_OVL_REC_B, V94.S_VID_MODE_B)

INST_OFF, INST_MAX = V94.INST_OFF, V94.INST_MAX
FS_WRITE_OFF, FS_WRITE_MAX = V94.FS_WRITE_OFF, V94.FS_WRITE_MAX
CFG_READ_OFF, CFG_READ_MAX = V94.CFG_READ_OFF, V94.CFG_READ_MAX
SYNC_OFF, SYNC_MAX = V94.SYNC_OFF, V94.SYNC_MAX
HELPER_OFF, HELPER_MAX = V94.HELPER_OFF, V94.HELPER_MAX
PATHS_OFF, PATHS_MAX = V94.PATHS_OFF, V94.PATHS_MAX
TRAMP_OFF, TRAMP_MAX = V94.TRAMP_OFF, V94.TRAMP_MAX
SWAP_OFF, SWAP_MAX = V94.SWAP_OFF, V94.SWAP_MAX
TEXT_OFF, TEXT_MAX = V94.TEXT_OFF, V94.TEXT_MAX
TOGGLE_OFF, TOGGLE_MAX = V94.TOGGLE_OFF, V94.TOGGLE_MAX
FMT_U32_OFF, FMT_U32_MAX = V94.FMT_U32_OFF, V94.FMT_U32_MAX
DRAW_OFF, DRAW_MAX = V94.DRAW_OFF, V94.DRAW_MAX
BG_TASK_OFF, BG_TASK_MAX = V94.BG_TASK_OFF, V94.BG_TASK_MAX
REDRAW_OFF, REDRAW_MAX = V94.REDRAW_OFF, V94.REDRAW_MAX
ERASE_OFF, ERASE_MAX = V94.ERASE_OFF, V94.ERASE_MAX
VID_APPLY_OFF, VID_APPLY_MAX = V94.VID_APPLY_OFF, V94.VID_APPLY_MAX
AE_NIGHT_OFF, AE_NIGHT_MAX = V94.AE_NIGHT_OFF, V94.AE_NIGHT_MAX
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = V94.LIVE_TRAMP_OFF, V94.LIVE_TRAMP_MAX
STILL_TRAMP_OFF, STILL_TRAMP_MAX = V94.STILL_TRAMP_OFF, V94.STILL_TRAMP_MAX
LUT_STUB_OFF, LUT_STUB_MAX = V94.LUT_STUB_OFF, V94.LUT_STUB_MAX
KEY_STUB_OFF, KEY_STUB_MAX = V94.KEY_STUB_OFF, V94.KEY_STUB_MAX
VIS_HOOK_OFF, VIS_HOOK_MAX = V94.VIS_HOOK_OFF, V94.VIS_HOOK_MAX
VIS_REAP_OFF, VIS_REAP_MAX = V94.VIS_REAP_OFF, V94.VIS_REAP_MAX
LUT_READ_OFF, LUT_READ_MAX = V94.LUT_READ_OFF, V94.LUT_READ_MAX
WIDTH_OFF, WIDTH_MAX = V94.WIDTH_OFF, V94.WIDTH_MAX
DATA_OFF, DATA_MAX = V94.DATA_OFF, V94.DATA_MAX
FONT_OFF, FONT_MAX = V94.FONT_OFF, V94.FONT_MAX
ID_LUT_OFF = V94.ID_LUT_OFF
TABLE_BYTES, FILM_COUNT, FILMS_OFF, PLUGIN_SIZE, SECTION_BYTES = (
    V94.TABLE_BYTES, V94.FILM_COUNT, V94.FILMS_OFF, V94.PLUGIN_SIZE, V94.SECTION_BYTES)

INST_VA, FS_WRITE_VA, CFG_READ_VA, SYNC_VA = V94.INST_VA, V94.FS_WRITE_VA, V94.CFG_READ_VA, V94.SYNC_VA
HELPER_VA, PATH_LOG_VA, PATH_CFG_VA, PATH_LUTS_VA = (
    V94.HELPER_VA, V94.PATH_LOG_VA, V94.PATH_CFG_VA, V94.PATH_LUTS_VA)
TRAMP_VA, SWAP_VA, TEXT_VA, TOGGLE_VA, FMT_U32_VA = (
    V94.TRAMP_VA, V94.SWAP_VA, V94.TEXT_VA, V94.TOGGLE_VA, V94.FMT_U32_VA)
DRAW_VA, BG_TASK_VA, REDRAW_VA, ERASE_VA = V94.DRAW_VA, V94.BG_TASK_VA, V94.REDRAW_VA, V94.ERASE_VA
VID_APPLY_VA, AE_NIGHT_VA = V94.VID_APPLY_VA, V94.AE_NIGHT_VA
LIVE_TRAMP_VA, STILL_TRAMP_VA, LUT_STUB_VA, KEY_STUB_VA = (
    V94.LIVE_TRAMP_VA, V94.STILL_TRAMP_VA, V94.LUT_STUB_VA, V94.KEY_STUB_VA)
VIS_HOOK_VA, VIS_REAP_VA, LUT_READ_VA = V94.VIS_HOOK_VA, V94.VIS_REAP_VA, V94.LUT_READ_VA
WIDTH_VA, DATA_VA, FONT_VA, ID_LUT_VA, FILMS_VA = (
    V94.WIDTH_VA, V94.DATA_VA, V94.FONT_VA, V94.ID_LUT_VA, V94.FILMS_VA)
VIEW_W, VIEW_H, PANEL_STRIDE, ERASE_BYTES, FTR_TXT_Y = (
    V94.VIEW_W, V94.VIEW_H, V94.PANEL_STRIDE, V94.ERASE_BYTES, V94.FTR_TXT_Y)


def build_lut_stub_v95(sym: dict[str, int]) -> bytes:
    """v9.5 Shared LUT stub: auto-bypasses active LUT in Playback ([CAM_MODE_VA 0x05EC82E8] != 1 -> l_off)!"""
    src_text = inspect.getsource(V70.build_lut_stub_v70)
    old_line = '"st_ok:",\n        "ldr r0, [r5, #%d]" % V2.S_LUT_ON, "cmp r0, #0", "beq l_off",'
    new_line = (
        '"st_ok:",\n'
        '        *S.mm("r0", CAM_MODE_VA), "ldr r0, [r0]", "cmp r0, #1", "bne l_off",\n'
        '        "ldr r0, [r5, #%d]" % V2.S_LUT_ON, "cmp r0, #0", "beq l_off",'
    )
    assert old_line in src_text, "Anchor missing in build_lut_stub_v70!"
    src_text = src_text.replace(old_line, new_line)
    # Compact two small-offset stores (saves 16 bytes so lut_stub_v95 fits cleanly inside LUT_STUB_MAX=1120!)
    src_text = src_text.replace(
        '*S.mm("r0", V2.S_LAST_UNIT), "str r6, [r5, r0]",',
        '"str r6, [r5, #%d]" % V2.S_LAST_UNIT,'
    ).replace(
        '*S.mm("r1", V2.S_LAST_FLAGS), "str r0, [r5, r1]",',
        '"str r0, [r5, #%d]" % V2.S_LAST_FLAGS,'
    )
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_lut_stub_v70"](sym)


def build_v95_strings_and_font() -> tuple[bytes, bytes, bytes, dict[str, int], int]:
    str_src = inspect.getsource(V94.build_v94_strings_and_font)
    str_src = str_src.replace('"NOVA V9.4"', '"NOVA V9.5"')
    ns = dict(globals())
    exec(str_src, ns)
    return ns["build_v94_strings_and_font"]()


def _sync_vas() -> None:
    V94._sync_vas()
    for name in ("INST_VA", "FS_WRITE_VA", "CFG_READ_VA", "SYNC_VA", "HELPER_VA",
                 "PATH_LOG_VA", "PATH_CFG_VA", "PATH_LUTS_VA", "TRAMP_VA", "SWAP_VA", "TEXT_VA",
                 "TOGGLE_VA", "FMT_U32_VA", "DRAW_VA", "BG_TASK_VA", "REDRAW_VA", "ERASE_VA",
                 "VID_APPLY_VA", "AE_NIGHT_VA", "LIVE_TRAMP_VA", "STILL_TRAMP_VA", "LUT_STUB_VA",
                 "KEY_STUB_VA", "VIS_HOOK_VA", "VIS_REAP_VA", "LUT_READ_VA", "WIDTH_VA", "DATA_VA",
                 "FONT_VA", "ID_LUT_VA", "FILMS_VA", "WORK_LUT_VA", "STOCK_BUF_VA", "PLUGIN_SIZE",
                 "STATE_MAGIC", "STATE_BYTES", "CFG_MAGIC", "SW30_MASK", "DATA_MAX", "FONT_MAX",
                 "S_OVL_REC_B", "S_VID_MODE_B", "BG_SESSION_DIRTY_VA", "REC_STATE_VA"):
        for mod in (V2, V3, V31, V34, V35, V40, V41, V42, V50, V60, V61, V70, V73, V80, V81, V82, V83, V84, V85, V86, V87, V88, V89, V90, V91, V92, V93, V94):
            if hasattr(mod, name):
                setattr(mod, name, globals()[name])


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    _sync_vas()
    assert PLUGIN_LOAD + PLUGIN_SIZE <= 0x847F0000

    new_key = struct.unpack("<I", S.assemble([f"bl #{KEY_STUB_VA:#x}"], KEY_SITE, "k"))[0]
    new_fb = struct.unpack("<I", S.assemble([f"b.w #{TRAMP_VA:#x}"], FUNNEL_SITE, "f"))[0]
    new_live = struct.unpack("<I", S.assemble([f"bl #{LIVE_TRAMP_VA:#x}"], LIVE_HOOK, "l"))[0]
    new_still = struct.unpack("<I", S.assemble([f"b.w #{STILL_TRAMP_VA:#x}"], STILL_HOOK, "s"))[0]
    new_vis = struct.unpack("<I", S.assemble([f"bl #{VIS_HOOK_VA:#x}"], VIS_SITE, "v"))[0]

    widths, font_bytes, data_sec, sym, n_glyphs = build_v95_strings_and_font()

    parts = [
        ("installer_v82", V82.build_installer_v82(new_key, new_fb, new_live, new_still, new_vis), INST_OFF, INST_MAX),
        ("fs_write", V2.build_fs_write(), FS_WRITE_OFF, FS_WRITE_MAX),
        ("cfg_read_v95", V73.build_cfg_read_v73(), CFG_READ_OFF, CFG_READ_MAX),
        ("sync_v40", V40.build_sync_v40(), SYNC_OFF, SYNC_MAX),
        ("helper", V2.build_helper(), HELPER_OFF, HELPER_MAX),
        ("tramp", V2.build_tramp(), TRAMP_OFF, TRAMP_MAX),
        ("swap_v94", V94.build_swap_v94(), SWAP_OFF, SWAP_MAX),
        ("text_aa_v73", V73.build_text_aa_v73(), TEXT_OFF, TEXT_MAX),
        ("toggle", V31.build_toggle_pill_30(), TOGGLE_OFF, TOGGLE_MAX),
        ("fmt_u32_v81", V81.build_fmt_u32_v81(sym), FMT_U32_OFF, FMT_U32_MAX),
        ("draw_v83", V83.build_draw_v83(sym), DRAW_OFF, DRAW_MAX),
        ("bg_task_v94", V94.build_bg_task_v94(), BG_TASK_OFF, BG_TASK_MAX),
        ("redraw_v42", V42.build_redraw_v42(), REDRAW_OFF, REDRAW_MAX),
        ("erase", V31.build_erase_v31(), ERASE_OFF, ERASE_MAX),
        ("vid_apply_v94", V94.build_vid_apply_v94(), VID_APPLY_OFF, VID_APPLY_MAX),
        ("ae_night_v84", V84.build_ae_night_apply_v84(sym), AE_NIGHT_OFF, AE_NIGHT_MAX),
        ("live_tramp", V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt95"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st95"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub_v95", build_lut_stub_v95(sym), LUT_STUB_OFF, LUT_STUB_MAX),
        ("key_stub_v86", V86.build_key_stub_v86(), KEY_STUB_OFF, KEY_STUB_MAX),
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
    with open(OUT, "wb") as fp:
        fp.write(img)

    sha = hashlib.sha256(img).hexdigest()
    meta = {
        "version": "v9.5-zh", "path": OUT, "size": len(img), "sha256": sha,
        "plugin_load": hex(PLUGIN_LOAD), "state_va": hex(STATE_VA),
        "state_magic": hex(STATE_MAGIC), "glyphs": n_glyphs,
        "cam_mode_va": hex(CAM_MODE_VA),
        "rec_state_va": hex(REC_STATE_VA),
        "budget": budget,
    }
    with open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8") as fp:
        json.dump(meta, fp, indent=2, ensure_ascii=False)
    print(f"BUILT NOVA v9.5 ZH (Playback LUT Auto-Bypass CAM_MODE_VA=0x05EC82E8): "
          f"{OUT} ({len(img)} B) glyphs={n_glyphs} sha256={sha}")
    b = budget["lut_stub_v95"]
    print(f"  lut_stub_v95    : {b['len']:5d}/{b['max']:5d} (free {b['free']:5d})")


if __name__ == "__main__":
    main()
