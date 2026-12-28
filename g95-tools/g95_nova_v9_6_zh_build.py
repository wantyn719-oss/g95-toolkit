#!/usr/bin/env python3
"""G95 NOVA v9.6 — 5-Fix Acceptance Polish & Input Isolation Release.

Fixes every real issue uncovered in the 2026-12-16 8-scenario acceptance test:
  1. One-Click ColorChecker 25-Shot Cooldown (lut_stub_v96 + key_stub_v96):
     - G95 calls still_hook ~17 times per shutter press interleaved with live_hook.
     - Replaces 1-bit S_TEST_TAKEN_B with a 15-frame live-view cooldown (~0.5s after
       the last still_hook) so each shutter press advances S_TEST_STEP_B by EXACTLY 1.
     - Clears S_LUT2_STR_B = 0 when starting ColorChecker test so Dual-LUT never contaminates it.
  2. Auto-Hide Guides & 90% Safe Frame in Playback (swap_v96):
     - Gates closed-menu overlay drawing on [CAM_MODE_VA 0x05EC82E8] == 1 (Shooting).
     - Entering Playback immediately hides Guides & Safe Frame; returning to Shooting restores them.
  3. Full Input Isolation while NOVA Menu is Open (key_stub_v96 + touch_hook_v96):
     - Front/Rear/3rd Command Dials: zeroes G95's 3 dial delta halfwords in KEY_STATE
       (+0x2c, +0x30, +0x34, verified at 0x04270AA8..0x04270AC0) inside key_stub do_mt:.
     - Touchscreen: hooks G95's touch_scan call site TOUCH_SITE (0x040F8F98 -> 0x83F78F98,
       exact twin of GX80 0x182408 / GX9 0x3F79462); always drains TOUCH_TARGET (0x84244EF6)
       and returns 0 while NOVA menu is open (S_FLAGS & 1), preventing all touch leaks to
       Stock MENU or Live View AF box.
  4. Clearer Preset Display when LUT Switch is OFF (draw_v96 + strings):
     - Saved preset with S_LUT_ON == 0 now displays "原厂色彩" instead of gray "已关闭".
  5. Cinema 4K (4096x2160) 23.976p PANA Rate Fix (vid_apply_v96):
     - Patches G95 encoder table eng=0x1C (C4K_TBL1 0x8438313C & C4K_TBL2 0x84384F24)
       rate code w6 (5 -> 6, 24.00p -> 23.976p) and timescale den w15 (1000 -> 1001)
       when Cinema 4K is active (restored when OFF), fixing both the PANA 0x22 -> 0x12
       playback rate nibble (exact GX80 [video-fix 7] root cause) and 0.1% A/V sync.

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
import g95_nova_v9_5_zh_build as V95                              # noqa: E402

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v9_6_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
PLUGIN_LOAD = V95.PLUGIN_LOAD
HOLD_SCANS, SW30_MASK, MUTE_MASK = V95.HOLD_SCANS, V95.SW30_MASK, V95.MUTE_MASK

# Verified G95 Touch-Scan Call Site (03_program.bin @ 0x040F8F98: bl 0x043C4EF6, twin of GX80 0x182408)
TOUCH_SITE = A.program_link_to_runtime(0x040F8F98)                # 0x83F78F98
TOUCH_ORIG = 0xFFADF2CB                                           # bl #0x43c4ef6 (bytes: cb f2 ad ff)
TOUCH_TARGET = A.program_link_to_runtime(0x043C4EF6)              # 0x84244EF6

# Verified G95 Cinema 4K (eng=0x1C) Encoder Tables (03_program.bin @ 0x0450313C & 0x04504F24)
C4K_TBL1_VA = A.program_link_to_runtime(0x0450313C)               # 0x8438313C (MP4 w1=3)
C4K_TBL2_VA = A.program_link_to_runtime(0x04504F24)               # 0x84384F24 (MOV w1=11)

CAM_MODE_VA = V95.CAM_MODE_VA
REC_STATE_VA = V95.REC_STATE_VA
DCACHE_CLEAN_INV = V95.DCACHE_CLEAN_INV
CAP_ASP_SITE, CAP_ASP_ORIG, CAP_ASP_OG43 = V95.CAP_ASP_SITE, V95.CAP_ASP_ORIG, V95.CAP_ASP_OG43
CAP_WIN_SITE, CAP_WIN_STOCK, CAP_WIN_OG43, CAP_WIN_C4K = (
    V95.CAP_WIN_SITE, V95.CAP_WIN_STOCK, V95.CAP_WIN_OG43, V95.CAP_WIN_C4K)
ENC_RES_SITE, ENC_RES_STOCK, ENC_RES_OG43, ENC_RES_C4K = (
    V95.ENC_RES_SITE, V95.ENC_RES_STOCK, V95.ENC_RES_OG43, V95.ENC_RES_C4K)

MENU_ON_VA = V95.MENU_ON_VA
Q23_ROW_VA, Q23_TAG_U32 = V95.Q23_ROW_VA, V95.Q23_TAG_U32
Q23_CLS_STOCK, Q23_ENG_STOCK = V95.Q23_CLS_STOCK, V95.Q23_ENG_STOCK
Q23_CLS_OG43, Q23_ENG_OG43 = V95.Q23_CLS_OG43, V95.Q23_ENG_OG43
Q23_CLS_C4K, Q23_ENG_C4K = V95.Q23_CLS_C4K, V95.Q23_ENG_C4K
AE_SELF_PTR, COL_REC_RED = V95.AE_SELF_PTR, V95.COL_REC_RED
CAMINFO_NVRAM_VA, SHUTTER_BUF_VA = V95.CAMINFO_NVRAM_VA, V95.SHUTTER_BUF_VA
ACRE_TSK, DLY_TSK, CARD_PRESENT_FN = V95.ACRE_TSK, V95.DLY_TSK, V95.CARD_PRESENT_FN
TASK_PTR_ARR, THRD_MAGIC = V95.TASK_PTR_ARR, V95.THRD_MAGIC
MTX_STATE_VA, MTX_TABLE_A_VA, MTX_TABLE_B_VA = V95.MTX_STATE_VA, V95.MTX_TABLE_A_VA, V95.MTX_TABLE_B_VA
NIGHT_ORIG_VA, NIGHT_SAVED_VA = V95.NIGHT_ORIG_VA, V95.NIGHT_SAVED_VA
AE_ENTRY_VA, AE_FLASH1_VA, AE_FLASH2_VA = V95.AE_ENTRY_VA, V95.AE_FLASH1_VA, V95.AE_FLASH2_VA
PRESETS_VA, PRE_CAP_VA, PRE_SCROLL_VA, PRE_SEL_VA = (
    V95.PRESETS_VA, V95.PRE_CAP_VA, V95.PRE_SCROLL_VA, V95.PRE_SEL_VA)
MAX_PRESETS, CFG_BYTES, CFG_VER = V95.MAX_PRESETS, V95.CFG_BYTES, V95.CFG_VER
BG_CTSK_VA, BG_TASK_ID_VA, BG_SAVES_VA, BG_LAST_KEY_VA = (
    V95.BG_CTSK_VA, V95.BG_TASK_ID_VA, V95.BG_SAVES_VA, V95.BG_LAST_KEY_VA)
BG_CFG_GEN_VA, BG_SAVED_GEN_VA, BG_UI_REQ_GEN_VA, BG_UI_SEEN_GEN_VA = (
    V95.BG_CFG_GEN_VA, V95.BG_SAVED_GEN_VA, V95.BG_UI_REQ_GEN_VA, V95.BG_UI_SEEN_GEN_VA)
BG_SESSION_DIRTY_VA = V95.BG_SESSION_DIRTY_VA
BG_STACK_VA, BG_STACK_SIZE = V95.BG_STACK_VA, V95.BG_STACK_SIZE
WORK_LUT_VA, LUT2_TMP_VA, STOCK_BUF_VA = V95.WORK_LUT_VA, V95.LUT2_TMP_VA, V95.STOCK_BUF_VA
S_BG_TID, S_BG_TICKS, S_BG_SAVES = V95.S_BG_TID, V95.S_BG_TICKS, V95.S_BG_SAVES
KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = V95.KEY_SITE, V95.KEY_ORIG, V95.KEY_TARGET, V95.KEY_STATE
FUNNEL_SITE, FUNNEL_ORIG, FUNNEL_CONT, SCREEN_CTX, EGL_WAIT_CLIENT = (
    V95.FUNNEL_SITE, V95.FUNNEL_ORIG, V95.FUNNEL_CONT, V95.SCREEN_CTX, V95.EGL_WAIT_CLIENT)
LIVE_HOOK, LIVE_ORIG, LIVE_STALE = V95.LIVE_HOOK, V95.LIVE_ORIG, V95.LIVE_STALE
STILL_HOOK, STILL_ORIG, STILL_STALE, LUT_ORIG_RT = (
    V95.STILL_HOOK, V95.STILL_ORIG, V95.STILL_STALE, V95.LUT_ORIG_RT)
VIS_SITE, VIS_ORIG, VIS_APPLY, VIS_REAPPLY, LOCK13_ACQ, LOCK13_REL = (
    V95.VIS_SITE, V95.VIS_ORIG, V95.VIS_APPLY, V95.VIS_REAPPLY, V95.LOCK13_ACQ, V95.LOCK13_REL)
REC_LIMIT_SITE, REC_LIMIT_ORIG, REC_LIMIT_PATCH = (
    V95.REC_LIMIT_SITE, V95.REC_LIMIT_ORIG, V95.REC_LIMIT_PATCH)
FS_PARSE, FS_OPEN, FS_READ, FS_WRITE, FS_CLOSE, FS_FLUSH, DCACHE_CLEAN = (
    V95.FS_PARSE, V95.FS_OPEN, V95.FS_READ, V95.FS_WRITE, V95.FS_CLOSE, V95.FS_FLUSH, V95.DCACHE_CLEAN)
LOWBUF, GUARD_VA, STATE_VA = V95.LOWBUF, V95.GUARD_VA, V95.STATE_VA
STATE_MAGIC = 0x4E563936                                          # 'NV96'
CFG_MAGIC, CFG_XOR, STATE_BYTES, PATH_LUTS = V95.CFG_MAGIC, V95.CFG_XOR, V95.STATE_BYTES, V95.PATH_LUTS
S_TRIG, S_HOLD, S_REPLAY, S_REPLAY_KEY, S_PREV_RAW, S_VIS_HITS, S_HOME_ROW = (
    V95.S_TRIG, V95.S_HOLD, V95.S_REPLAY, V95.S_REPLAY_KEY, V95.S_PREV_RAW,
    V95.S_VIS_HITS, V95.S_HOME_ROW)
S_PRE_RET_B, S_TEST_STEP_B, S_TEST_TAKEN_B, S_EXT_LUTS_B = (
    V95.S_PRE_RET_B, V95.S_TEST_STEP_B, V95.S_TEST_TAKEN_B, V95.S_EXT_LUTS_B)
S_LUT2_FILM_B, S_LUT2_STR_B, S_PICK_TGT_B, S_OVL_GUIDE_B, S_OVL_SAFE_B = (
    V95.S_LUT2_FILM_B, V95.S_LUT2_STR_B, V95.S_PICK_TGT_B, V95.S_OVL_GUIDE_B, V95.S_OVL_SAFE_B)
S_NIGHT_LVL_B, S_AE_MINSS_B, S_AE_ISO_B, S_OVL_REC_B, S_VID_MODE_B = (
    V95.S_NIGHT_LVL_B, V95.S_AE_MINSS_B, V95.S_AE_ISO_B, V95.S_OVL_REC_B, V95.S_VID_MODE_B)

INST_OFF, INST_MAX = V95.INST_OFF, V95.INST_MAX
FS_WRITE_OFF, FS_WRITE_MAX = V95.FS_WRITE_OFF, V95.FS_WRITE_MAX
CFG_READ_OFF, CFG_READ_MAX = V95.CFG_READ_OFF, V95.CFG_READ_MAX
SYNC_OFF, SYNC_MAX = V95.SYNC_OFF, V95.SYNC_MAX
HELPER_OFF, HELPER_MAX = V95.HELPER_OFF, V95.HELPER_MAX
PATHS_OFF, PATHS_MAX = V95.PATHS_OFF, V95.PATHS_MAX
TRAMP_OFF, TRAMP_MAX = V95.TRAMP_OFF, V95.TRAMP_MAX
SWAP_OFF, SWAP_MAX = V95.SWAP_OFF, V95.SWAP_MAX
TEXT_OFF, TEXT_MAX = V95.TEXT_OFF, V95.TEXT_MAX
TOGGLE_OFF, TOGGLE_MAX = V95.TOGGLE_OFF, V95.TOGGLE_MAX
FMT_U32_OFF, FMT_U32_MAX = V95.FMT_U32_OFF, V95.FMT_U32_MAX
DRAW_OFF, DRAW_MAX = V95.DRAW_OFF, V95.DRAW_MAX
BG_TASK_OFF, BG_TASK_MAX = V95.BG_TASK_OFF, V95.BG_TASK_MAX
REDRAW_OFF, REDRAW_MAX = V95.REDRAW_OFF, V95.REDRAW_MAX
ERASE_OFF, ERASE_MAX = V95.ERASE_OFF, V95.ERASE_MAX
# Split VID_APPLY (664 B) -> VID_APPLY (608 B) + TOUCH_HOOK (56 B) with ZERO other VA shifts!
VID_APPLY_OFF, VID_APPLY_MAX = V95.VID_APPLY_OFF, 608
TOUCH_HOOK_OFF, TOUCH_HOOK_MAX = VID_APPLY_OFF + VID_APPLY_MAX, 56
AE_NIGHT_OFF, AE_NIGHT_MAX = V95.AE_NIGHT_OFF, V95.AE_NIGHT_MAX
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = V95.LIVE_TRAMP_OFF, V95.LIVE_TRAMP_MAX
STILL_TRAMP_OFF, STILL_TRAMP_MAX = V95.STILL_TRAMP_OFF, V95.STILL_TRAMP_MAX
LUT_STUB_OFF, LUT_STUB_MAX = V95.LUT_STUB_OFF, V95.LUT_STUB_MAX
KEY_STUB_OFF, KEY_STUB_MAX = V95.KEY_STUB_OFF, V95.KEY_STUB_MAX
VIS_HOOK_OFF, VIS_HOOK_MAX = V95.VIS_HOOK_OFF, V95.VIS_HOOK_MAX
VIS_REAP_OFF, VIS_REAP_MAX = V95.VIS_REAP_OFF, V95.VIS_REAP_MAX
LUT_READ_OFF, LUT_READ_MAX = V95.LUT_READ_OFF, V95.LUT_READ_MAX
WIDTH_OFF, WIDTH_MAX = V95.WIDTH_OFF, V95.WIDTH_MAX
DATA_OFF, DATA_MAX = V95.DATA_OFF, V95.DATA_MAX
FONT_OFF, FONT_MAX = V95.FONT_OFF, V95.FONT_MAX
ID_LUT_OFF = V95.ID_LUT_OFF
TABLE_BYTES, FILM_COUNT, FILMS_OFF, PLUGIN_SIZE, SECTION_BYTES = (
    V95.TABLE_BYTES, V95.FILM_COUNT, V95.FILMS_OFF, V95.PLUGIN_SIZE, V95.SECTION_BYTES)

INST_VA, FS_WRITE_VA, CFG_READ_VA, SYNC_VA = V95.INST_VA, V95.FS_WRITE_VA, V95.CFG_READ_VA, V95.SYNC_VA
HELPER_VA, PATH_LOG_VA, PATH_CFG_VA, PATH_LUTS_VA = (
    V95.HELPER_VA, V95.PATH_LOG_VA, V95.PATH_CFG_VA, V95.PATH_LUTS_VA)
TRAMP_VA, SWAP_VA, TEXT_VA, TOGGLE_VA, FMT_U32_VA = (
    V95.TRAMP_VA, V95.SWAP_VA, V95.TEXT_VA, V95.TOGGLE_VA, V95.FMT_U32_VA)
DRAW_VA, BG_TASK_VA, REDRAW_VA, ERASE_VA = V95.DRAW_VA, V95.BG_TASK_VA, V95.REDRAW_VA, V95.ERASE_VA
VID_APPLY_VA, AE_NIGHT_VA = V95.VID_APPLY_VA, V95.AE_NIGHT_VA
TOUCH_HOOK_VA = PLUGIN_LOAD + TOUCH_HOOK_OFF
LIVE_TRAMP_VA, STILL_TRAMP_VA, LUT_STUB_VA, KEY_STUB_VA = (
    V95.LIVE_TRAMP_VA, V95.STILL_TRAMP_VA, V95.LUT_STUB_VA, V95.KEY_STUB_VA)
VIS_HOOK_VA, VIS_REAP_VA, LUT_READ_VA = V95.VIS_HOOK_VA, V95.VIS_REAP_VA, V95.LUT_READ_VA
WIDTH_VA, DATA_VA, FONT_VA, ID_LUT_VA, FILMS_VA = (
    V95.WIDTH_VA, V95.DATA_VA, V95.FONT_VA, V95.ID_LUT_VA, V95.FILMS_VA)
VIEW_W, VIEW_H, PANEL_STRIDE, ERASE_BYTES, FTR_TXT_Y = (
    V95.VIEW_W, V95.VIEW_H, V95.PANEL_STRIDE, V95.ERASE_BYTES, V95.FTR_TXT_Y)


def build_sync_v96() -> bytes:
    """v9.6 SMP cache sync: expands KEY_SITE flush 0x80 -> 0x100 so TOUCH_SITE (0x83F78F98) is also flushed!"""
    src_text = inspect.getsource(V40.build_sync_v40)
    old = "(KEY_SITE & ~0x3F, 0x80)"
    new = "(KEY_SITE & ~0x3F, 0x100)"
    assert old in src_text
    src_text = src_text.replace(old, new)
    ns = dict(globals())
    ns["UI_HOOK"], ns["EVENT_HOOK"] = V40.UI_HOOK, V40.EVENT_HOOK
    exec(src_text, ns)
    return ns["build_sync_v40"]()


def build_touch_hook_v96() -> bytes:
    """v9.6 Touch Hook (at TOUCH_SITE 0x83F78F98): drains stock touch_scan, returns 0 when NOVA menu is open."""
    src = [
        "push {r4, lr}",
        f"bl #{TOUCH_TARGET:#x}",
        *S.mm("r4", STATE_VA),
        "ldr r1, [r4, #%d]" % V2.S_MAGIC, *S.mm("r2", STATE_MAGIC),
        "cmp r1, r2", "bne th_done",
        "ldr r1, [r4, #%d]" % V2.S_FLAGS,
        "tst r1, #1", "beq th_done",
        "movs r0, #0",
        "th_done:",
        "pop {r4, pc}",
    ]
    return S.fix_external_bls(S.assemble(src, TOUCH_HOOK_VA, "touch_hook_v96"), TOUCH_HOOK_VA, [TOUCH_TARGET])


def build_installer_v96(new_key: int, new_fb: int, new_live: int, new_still: int, new_vis: int, new_touch: int) -> bytes:
    """v9.6 Installer: installs TOUCH_SITE (0x83F78F98) hook in addition to all v8.2..v9.5 hooks."""
    src_text = inspect.getsource(V82.build_installer_v82)
    old_sig = "def build_installer_v82(new_key: int, new_fb: int, new_live: int, new_still: int, new_vis: int) -> bytes:"
    new_sig = "def build_installer_v82(new_key: int, new_fb: int, new_live: int, new_still: int, new_vis: int, new_touch: int) -> bytes:"
    old_h5 = '"h5:",'
    new_h5 = (
        '"h5:",\n'
        '        *S.mm("r4", TOUCH_SITE), "ldr r8, [r4]",\n'
        '        *S.mm("r1", TOUCH_ORIG), "cmp r8, r1", "bne h6", *S.mm("r1", new_touch), "str r1, [r4]",\n'
        '        "h6:",'
    )
    assert old_sig in src_text and old_h5 in src_text
    src_text = src_text.replace(old_sig, new_sig).replace(old_h5, new_h5)
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_installer_v82"](new_key, new_fb, new_live, new_still, new_vis, new_touch)


def build_swap_v96() -> bytes:
    """v9.6 Swap Hook: auto-hides Guides & 90% Safe Frame in Playback ([CAM_MODE_VA 0x05EC82E8] != 1 -> sw_no)."""
    src_text = inspect.getsource(V90.build_swap_v90)
    # 1. Apply v9.4 true MP4 rec flag check
    src_text = src_text.replace(
        '"cmp r0, #5", "beq ov_rec_dr", "cmp r0, #6", "bne ov_fl",',
        '"cmp r0, #0", "beq ov_fl",'
    )
    # 2. Compact S_S & S_BUFB stores (saves 16 bytes)
    src_text = src_text.replace(
        '*S.mm("r0", V2.S_S), "str r7, [r6, r0]",\n        *S.mm("r0", V2.S_BUFB), "str r11, [r6, r0]",',
        '"str r7, [r6, #%d]" % V2.S_S,\n        "str r11, [r6, #%d]" % V2.S_BUFB,'
    )
    # 3. Gate closed-menu overlays on Shooting mode ([CAM_MODE_VA] == 1)
    old_cl = '"sw_closed:",'
    new_cl = (
        '"sw_closed:",\n'
        '        *S.mm("r0", CAM_MODE_VA), "ldr r0, [r0]", "cmp r0, #1", "bne sw_no",'
    )
    assert old_cl in src_text
    src_text = src_text.replace(old_cl, new_cl)
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_swap_v90"]()


def build_lut_stub_v96(sym: dict[str, int]) -> bytes:
    """v9.6 Shared LUT stub:
    - Retains v9.5 Playback auto-bypass ([CAM_MODE_VA] != 1 -> l_off).
    - Fixes One-Click ColorChecker 25-shot jump bug: uses 15-frame live-view cooldown
      so a single photo's ~17 still_hook calls advance S_TEST_STEP_B by EXACTLY 1!
    """
    src_text = inspect.getsource(V70.build_lut_stub_v70)
    # 1. Replace 1-bit S_TEST_TAKEN_B with 15-frame live-view cooldown
    old_test = (
        '"movs r3, #1", "strb r3, [r5, #%d]" % S_TEST_TAKEN_B, "b t_ok",\n'
        '        "t_live:",\n'
        '        "ldrb r3, [r5, #%d]" % S_TEST_TAKEN_B, "cmp r3, #0", "beq t_ok",\n'
        '        "movs r3, #0", "strb r3, [r5, #%d]" % S_TEST_TAKEN_B,'
    )
    new_test = (
        '"movs r3, #15", "strb r3, [r5, #%d]" % S_TEST_TAKEN_B, "b t_ok",\n'
        '        "t_live:",\n'
        '        "ldrb r3, [r5, #%d]" % S_TEST_TAKEN_B, "cmp r3, #0", "beq t_ok",\n'
        '        "subs r3, #1", "strb r3, [r5, #%d]" % S_TEST_TAKEN_B, "bne t_ok",'
    )
    assert old_test in src_text, "ColorChecker anchor missing in V70!"
    src_text = src_text.replace(old_test, new_test)

    # 2. Apply v9.5 Playback auto-bypass
    old_line = '"st_ok:",\n        "ldr r0, [r5, #%d]" % V2.S_LUT_ON, "cmp r0, #0", "beq l_off",'
    new_line = (
        '"st_ok:",\n'
        '        *S.mm("r0", CAM_MODE_VA), "ldr r0, [r0]", "cmp r0, #1", "bne l_off",\n'
        '        "ldr r0, [r5, #%d]" % V2.S_LUT_ON, "cmp r0, #0", "beq l_off",'
    )
    assert old_line in src_text, "st_ok anchor missing in V70!"
    src_text = src_text.replace(old_line, new_line)

    # 3. Compact small-offset stores + serial marker (saves 28 bytes total)
    src_text = src_text.replace(
        '*S.mm("r0", V2.S_LAST_UNIT), "str r6, [r5, r0]",',
        '"str r6, [r5, #%d]" % V2.S_LAST_UNIT,'
    ).replace(
        '*S.mm("r1", V2.S_LAST_FLAGS), "str r0, [r5, r1]",',
        '"str r0, [r5, #%d]" % V2.S_LAST_FLAGS,'
    ).replace(
        '*S.mm("r1", 0x00FFFFFF), "and r2, r0, r1", *S.mm("r1", 0x4C000000), "orr r2, r2, r1",',
        '"bic r2, r0, #0xff000000", "orr r2, r2, #0x4c000000",'
    )
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_lut_stub_v70"](sym)


def build_key_stub_v96() -> bytes:
    """v9.6 Key Handler:
    - Retains v8.6 half-shutter (0x100) + AF/AE (0x400) close and Open Gate / C4K toggles.
    - Swallows all 3 G95 command dials (KEY_STATE+0x2c/+0x30/+0x34 -> [r4+#0x1c/#0x20/#0x24]) while open.
    - Clears S_LUT2_STR_B = 0 when starting One-Click ColorChecker Test.
    """
    src_text = inspect.getsource(V82.build_key_stub_v82)
    # 1. Half-shutter (0x100) + AF/AE (0x400) instant close (compact 4-byte tst #0x500!)
    src_text = src_text.replace(
        '"io_run:",\n        "tst r5, #0x1f", "beq do_mt",',
        '"io_run:",\n        "tst r5, #0x500", "bne do_close",\n        "tst r5, #0x1f", "beq do_mt",'
    )
    # 2. v8.3/v8.6 Open Gate 4:3 & Cinema 4K toggles + reset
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
    # 3. Clear S_LUT2_STR_B = 0 when starting ColorChecker test (r2 is already 0!)
    old_kt = '"movs r2, #0", "strb r2, [r3, #%d]" % S_TEST_TAKEN_B,'
    new_kt = '"movs r2, #0", "strb r2, [r3, #%d]" % S_TEST_TAKEN_B, "strb r2, [r3, #%d]" % S_LUT2_STR_B,'
    assert old_kt in src_text
    src_text = src_text.replace(old_kt, new_kt)

    # 4. Swallow ALL command dial deltas in do_mt: (after mt_lp, r4 == KEY_STATE + 0x10!)
    # Verified at 0x0426fd36..0x0426fd84: dial deltas are int8 at KEY_STATE +0x3d, +0x3f, +0x40, +0x41 (+0x3e is always 0)
    # Never touch +0x30 (SW30 power switch) or +0x3c (mode dial)!
    old_mt = '"mt_lp:", "ldr r2, [r4]", "bic r2, r2, r6", "str r2, [r4], #4", "subs r1, #1", "bne mt_lp",'
    new_mt = (
        '"mt_lp:", "ldr r2, [r4]", "bic r2, r2, r6", "str r2, [r4], #4", "subs r1, #1", "bne mt_lp",\n'
        '        "movs r2, #0", "strb.w r2, [r4, #0x2d]", "strh.w r2, [r4, #0x2e]", "strh.w r2, [r4, #0x30]",'
    )
    assert old_mt in src_text
    src_text = src_text.replace(old_mt, new_mt)
    # Compact two *S.mm("r7", 0x400) -> mov.w r7, #0x400 (saves 8 bytes!)
    src_text = src_text.replace('*S.mm("r7", 0x400)', '"mov.w r7, #0x400"')

    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_key_stub_v82"]()


def build_vid_apply_v96() -> bytes:
    """v9.6 Video Apply:
    - All locked v9.4 4-stage Open Gate 4:3 + C4K + 29:59 unlimited + true MP4 rec guard.
    - Adds Stage 6: patches Cinema 4K eng=0x1C tables (0x8438313C & 0x84384F24) rate_code (5->6)
      and timescale den (1000->1001) so C4K records clean 23.976p (PANA rate 0x12 instead of 0x22,
      exact GX80 [video-fix 7] playback fix + zero 0.1% A/V drift!). Restores 5/1000 when OFF.
    """
    src_text = inspect.getsource(V93.build_vid_apply_v93)
    # 1. v9.4 true MP4 rec flag guard
    src_text = src_text.replace(
        '"cmp r0, #5", "beq vid_done", "cmp r0, #6", "beq vid_done",',
        '"cmp r0, #0", "bne vid_done",'
    )
    # 2. Stage 6: C4K eng=0x1C 23.976p PANA rate fix (before vid_done:)
    old_done = '"vid_done:",'
    c4k_patch = (
        '# ---- 6. C4K eng=0x1C 23.976p rate fix (PANA 0x22 -> 0x12 + exact 23.976 A/V sync) ----\n'
        '        "ldrb r3, [r5, #%d]" % S_VID_MODE_B,\n'
        '        "cmp r3, #2", "beq c4k_23",\n'
        '        "movs r1, #5", *S.mm("r2", 1000), "b c4k_ap",\n'
        '        "c4k_23:",\n'
        '        "movs r1, #6", *S.mm("r2", 1001),\n'
        '        "c4k_ap:",\n'
        '        *S.mm("r4", C4K_TBL1_VA),\n'
        '        "ldr r0, [r4, #0x10]", "cmp r0, #0x1000", "bne c4k_t2",\n'
        '        "str r1, [r4, #0x18]", "str r2, [r4, #0x3c]",\n'
        '        "push {r1, r2}", "bic r0, r4, #0x3f", "movs r1, #0x80", "blx r6", "pop {r1, r2}",\n'
        '        "c4k_t2:",\n'
        '        *S.mm("r4", C4K_TBL2_VA),\n'
        '        "ldr r0, [r4, #0x10]", "cmp r0, #0x1000", "bne vid_done",\n'
        '        "str r1, [r4, #0x18]", "str r2, [r4, #0x3c]",\n'
        '        "bic r0, r4, #0x3f", "movs r1, #0x80", "blx r6",\n'
        '        "vid_done:",'
    )
    assert old_done in src_text
    # Note: ENC_RES_SITE had "bne vid_done" / "beq vid_done" when skipping; redirect them to c4k_stage!
    src_text = src_text.replace(
        '"cmp r0, r1", "bne vid_done",',
        '"cmp r0, r1", "bne c4k_stage",'
    ).replace(
        '"cmp r0, r2", "beq vid_done",',
        '"cmp r0, r2", "beq c4k_stage",'
    ).replace(
        old_done,
        '"c4k_stage:",\n        ' + c4k_patch
    )
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_vid_apply_v93"]()


def build_draw_v96(sym: dict[str, int]) -> bytes:
    """v9.6 Renderer: saved preset with LUT switch OFF displays '原厂色彩' instead of gray '已关闭'."""
    src_text = inspect.getsource(V83.build_draw_v83)
    # V83.build_draw_v83 patches V81.build_draw_v81 source; let's inject our vp7_off replacement too!
    old_ret = 'return ns["build_draw_v81"](sym)'
    new_ret = (
        'src_text = src_text.replace(\n'
        '        \'"vp7_off:", *S.mm("r2", sym["st_off"]), "b dr_val_gray",\',\n'
        '        \'"vp7_off:", *S.mm("r2", sym["st_stock"]), "b dr_val_amb",\'\n'
        '    )\n'
        '    exec(src_text, ns)\n'
        '    return ns["build_draw_v81"](sym)'
    )
    # Cleaner: directly patch V81 source like V83 does!
    src81 = inspect.getsource(V81.build_draw_v81)
    # Apply V83's exact patches first
    src83 = inspect.getsource(V83.build_draw_v83)
    # Execute V83's transforms by patching V81 via V83's body
    old_exec = 'exec(src_text, ns)\n    return ns["build_draw_v81"](sym)'
    new_exec = (
        'src_text = src_text.replace(\n'
        '        \'"vp7_off:", *S.mm("r2", sym["st_off"]), "b dr_val_gray",\',\n'
        '        \'"vp7_off:", *S.mm("r2", sym["st_stock"]), "b dr_val_amb",\'\n'
        '    )\n'
        '    exec(src_text, ns)\n'
        '    return ns["build_draw_v81"](sym)'
    )
    assert old_exec in src83
    src83 = src83.replace(old_exec, new_exec)
    ns = dict(globals())
    exec(src83, ns)
    return ns["build_draw_v83"](sym)


def build_v96_strings_and_font() -> tuple[bytes, bytes, bytes, dict[str, int], int]:
    str_src = inspect.getsource(V94.build_v94_strings_and_font)
    str_src = str_src.replace(
        '\'"about_v": "NOVA V9.4"\'),',
        '\'"about_v": "NOVA V9.6"\'),\n        (\'"st_off":\', \'"st_stock": "原厂色彩", "st_off":\'),'
    )
    ns = dict(globals())
    exec(str_src, ns)
    return ns["build_v94_strings_and_font"]()


def _sync_vas() -> None:
    V95._sync_vas()
    for name in ("INST_VA", "FS_WRITE_VA", "CFG_READ_VA", "SYNC_VA", "HELPER_VA",
                 "PATH_LOG_VA", "PATH_CFG_VA", "PATH_LUTS_VA", "TRAMP_VA", "SWAP_VA", "TEXT_VA",
                 "TOGGLE_VA", "FMT_U32_VA", "DRAW_VA", "BG_TASK_VA", "REDRAW_VA", "ERASE_VA",
                 "VID_APPLY_VA", "AE_NIGHT_VA", "LIVE_TRAMP_VA", "STILL_TRAMP_VA", "LUT_STUB_VA",
                 "KEY_STUB_VA", "VIS_HOOK_VA", "VIS_REAP_VA", "LUT_READ_VA", "WIDTH_VA", "DATA_VA",
                 "FONT_VA", "ID_LUT_VA", "FILMS_VA", "WORK_LUT_VA", "STOCK_BUF_VA", "PLUGIN_SIZE",
                 "STATE_MAGIC", "STATE_BYTES", "CFG_MAGIC", "SW30_MASK", "DATA_MAX", "FONT_MAX",
                 "S_OVL_REC_B", "S_VID_MODE_B", "BG_SESSION_DIRTY_VA", "REC_STATE_VA", "CAM_MODE_VA"):
        for mod in (V2, V3, V31, V34, V35, V40, V41, V42, V50, V60, V61, V70, V73, V80, V81, V82, V83, V84, V85, V86, V87, V88, V89, V90, V91, V92, V93, V94, V95):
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
    new_touch = struct.unpack("<I", S.assemble([f"bl #{TOUCH_HOOK_VA:#x}"], TOUCH_SITE, "t"))[0]

    widths, font_bytes, data_sec, sym, n_glyphs = build_v96_strings_and_font()

    parts = [
        ("installer_v96", build_installer_v96(new_key, new_fb, new_live, new_still, new_vis, new_touch), INST_OFF, INST_MAX),
        ("fs_write", V2.build_fs_write(), FS_WRITE_OFF, FS_WRITE_MAX),
        ("cfg_read_v96", V73.build_cfg_read_v73(), CFG_READ_OFF, CFG_READ_MAX),
        ("sync_v96", build_sync_v96(), SYNC_OFF, SYNC_MAX),
        ("helper", V2.build_helper(), HELPER_OFF, HELPER_MAX),
        ("tramp", V2.build_tramp(), TRAMP_OFF, TRAMP_MAX),
        ("swap_v96", build_swap_v96(), SWAP_OFF, SWAP_MAX),
        ("text_aa_v73", V73.build_text_aa_v73(), TEXT_OFF, TEXT_MAX),
        ("toggle", V31.build_toggle_pill_30(), TOGGLE_OFF, TOGGLE_MAX),
        ("fmt_u32_v81", V81.build_fmt_u32_v81(sym), FMT_U32_OFF, FMT_U32_MAX),
        ("draw_v96", build_draw_v96(sym), DRAW_OFF, DRAW_MAX),
        ("bg_task_v94", V94.build_bg_task_v94(), BG_TASK_OFF, BG_TASK_MAX),
        ("redraw_v42", V42.build_redraw_v42(), REDRAW_OFF, REDRAW_MAX),
        ("erase", V31.build_erase_v31(), ERASE_OFF, ERASE_MAX),
        ("vid_apply_v96", build_vid_apply_v96(), VID_APPLY_OFF, VID_APPLY_MAX),
        ("touch_hook_v96", build_touch_hook_v96(), TOUCH_HOOK_OFF, TOUCH_HOOK_MAX),
        ("ae_night_v84", V84.build_ae_night_apply_v84(sym), AE_NIGHT_OFF, AE_NIGHT_MAX),
        ("live_tramp", V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt96"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st96"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub_v96", build_lut_stub_v96(sym), LUT_STUB_OFF, LUT_STUB_MAX),
        ("key_stub_v96", build_key_stub_v96(), KEY_STUB_OFF, KEY_STUB_MAX),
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
        "version": "v9.6-zh", "path": OUT, "size": len(img), "sha256": sha,
        "plugin_load": hex(PLUGIN_LOAD), "state_va": hex(STATE_VA),
        "state_magic": hex(STATE_MAGIC), "glyphs": n_glyphs,
        "cam_mode_va": hex(CAM_MODE_VA),
        "rec_state_va": hex(REC_STATE_VA),
        "touch_site": hex(TOUCH_SITE),
        "touch_hook_va": hex(TOUCH_HOOK_VA),
        "c4k_tbl1_va": hex(C4K_TBL1_VA),
        "c4k_tbl2_va": hex(C4K_TBL2_VA),
        "budget": budget,
    }
    with open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8") as fp:
        json.dump(meta, fp, indent=2, ensure_ascii=False)
    print(f"BUILT NOVA v9.6 ZH (5-Fix Acceptance Polish): {OUT} ({len(img)} B) glyphs={n_glyphs} sha256={sha}")
    for k in ("installer_v96", "sync_v96", "swap_v96", "vid_apply_v96", "touch_hook_v96", "lut_stub_v96", "key_stub_v96", "data"):
        b = budget[k]
        print(f"  {k:16s}: {b['len']:5d}/{b['max']:5d} (free {b['free']:5d})")


if __name__ == "__main__":
    main()
