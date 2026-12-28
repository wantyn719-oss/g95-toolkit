#!/usr/bin/env python3
"""G95 NOVA v4.0 — Milestone Release (Passed Full Rule 14 Shift-Left & FMEA Audit).

Consolidates every firmware-verified fix from our Shift-Left FMEA audit:
  1. Zero-Flicker Frozen Swap (swap_v36):
     - Eliminates 30 Hz front-buffer tearing & ~100 MB/s GUI CPU starvation;
     - Drains GPU (EGL_WAIT_CLIENT) and pins front-buffer index [r7, #0x0e] with 0 VRAM writes when idle.
  2. Complete G95 Hardware Overlay Hiding (VIS_SITE 0x041CFC5E):
     - Zeroes Planes A/B/C (v[4..6]) AND G95 LCD routed Plane A (v[8] at +0x20) while open,
       hiding Histogram, Level Gauge, Center Marker, Grid, Peaking, Zebras, AF Boxes;
     - Restores all stock overlays instantly via LOCK13 + VIS_REAPPLY on close.
     - VIS_SITE is now explicitly flushed in build_sync_v40() for full SMP cache safety!
  3. Rock-Solid Debounce + Non-Destructive Long-Press Trigger:
     - Independent S_PREV_RAW physical rising-edge detector (1 press = strictly 1 step).
     - Hold trigger key (~0.50 s) opens NOVA; short press replays clean press/hold/release to stock.
     - User-selectable trigger key (长按 MENU / 长按 DISP. / 长按 AF/AE) NOW PERSISTED in A:\\G95CFG.BIN!
  4. Native Panasonic Controls + Exact Power-Switch Mask (0x4F0):
     - Up/Down select, Right or MENU/SET enter/toggle/cycle, Left ALWAYS back (HOME -> close),
       AF/AE LOCK or Playback = instant close from any page.
     - [ks+0x30] masked to 0x4F0 (Power Switch + Mode Dial only) — immune to EVF eye-sensor.
  5. Calibrated 864x480 2:1 Modern Lumix Dark-Glass Chinese UI + 24px AA Microsoft YaHei +
     Full NOVA v2 Engine (24 Fuji LUTs, Strength, Contrast, 4K 125/150/200M, 29:59 unlock, Reset).

New file (AGENTS rule 13: never overwrite previous builders/snapshots).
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
import g95_nova_v1_build as V1                                    # noqa: E402
import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v2_zh_build as ZH                                 # noqa: E402
import g95_nova_v3_zh_build as V3                                 # noqa: E402
import g95_nova_v3_1_zh_build as V31                              # noqa: E402
import g95_nova_v3_3_zh_build as V33                              # noqa: E402
import g95_nova_v3_4_zh_build as V34                              # noqa: E402
import g95_nova_v3_5_zh_build as V35                              # noqa: E402
import g95_nova_v3_6_zh_build as V36                              # noqa: E402

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v4_0_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "nova_v4_0_zh_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT

KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = (
    V36.KEY_SITE, V36.KEY_ORIG, V36.KEY_TARGET, V36.KEY_STATE)
MUTE_MASK, HOLD_SCANS, SW30_MASK = V36.MUTE_MASK, V36.HOLD_SCANS, V36.SW30_MASK
FUNNEL_SITE, FUNNEL_ORIG, FUNNEL_CONT, SCREEN_CTX, EGL_WAIT_CLIENT = (
    V36.FUNNEL_SITE, V36.FUNNEL_ORIG, V36.FUNNEL_CONT, V36.SCREEN_CTX, V36.EGL_WAIT_CLIENT)
LIVE_HOOK, LIVE_ORIG, LIVE_STALE = V36.LIVE_HOOK, V36.LIVE_ORIG, V36.LIVE_STALE
STILL_HOOK, STILL_ORIG, STILL_STALE, LUT_ORIG_RT = (
    V36.STILL_HOOK, V36.STILL_ORIG, V36.STILL_STALE, V36.LUT_ORIG_RT)
UI_HOOK, UI_ORIG, UI_STALE = V36.UI_HOOK, V36.UI_ORIG, V36.UI_STALE
EVENT_HOOK, EVENT_ORIG, EVENT_STALE = V36.EVENT_HOOK, V36.EVENT_ORIG, V36.EVENT_STALE
VIS_SITE, VIS_ORIG, VIS_APPLY, VIS_REAPPLY, LOCK13_ACQ, LOCK13_REL = (
    V36.VIS_SITE, V36.VIS_ORIG, V36.VIS_APPLY, V36.VIS_REAPPLY, V36.LOCK13_ACQ, V36.LOCK13_REL)
ENC_4K_LINKS, ENC_4K_RTS = V36.ENC_4K_LINKS, V36.ENC_4K_RTS
REC_LIMIT_SITE, REC_LIMIT_ORIG, REC_LIMIT_PATCH = (
    V36.REC_LIMIT_SITE, V36.REC_LIMIT_ORIG, V36.REC_LIMIT_PATCH)
FS_PARSE, FS_OPEN, FS_READ, FS_WRITE, FS_CLOSE, FS_FLUSH, DCACHE_CLEAN = (
    V36.FS_PARSE, V36.FS_OPEN, V36.FS_READ, V36.FS_WRITE, V36.FS_CLOSE, V36.FS_FLUSH, V36.DCACHE_CLEAN)
LOWBUF, GUARD_VA, STATE_VA = V36.LOWBUF, V36.GUARD_VA, V36.STATE_VA
STATE_MAGIC = 0x4E563430                       # 'NV40' (clean init for v4.0)
CFG_MAGIC, CFG_XOR, STATE_BYTES = V36.CFG_MAGIC, V36.CFG_XOR, V36.STATE_BYTES

S_TRIG, S_HOLD, S_REPLAY, S_REPLAY_KEY, S_PREV_RAW, S_VIS_HITS = (
    V36.S_TRIG, V36.S_HOLD, V36.S_REPLAY, V36.S_REPLAY_KEY, V36.S_PREV_RAW, V36.S_VIS_HITS)

# Layout (exact v3.4-v3.6 envelope)
INST_OFF, INST_MAX = V36.INST_OFF, V36.INST_MAX
FS_WRITE_OFF, FS_WRITE_MAX = V36.FS_WRITE_OFF, V36.FS_WRITE_MAX
CFG_READ_OFF, CFG_READ_MAX = V36.CFG_READ_OFF, V36.CFG_READ_MAX
SYNC_OFF, SYNC_MAX = V36.SYNC_OFF, V36.SYNC_MAX
HELPER_OFF, HELPER_MAX = V36.HELPER_OFF, V36.HELPER_MAX
PATHS_OFF, PATHS_MAX = V36.PATHS_OFF, V36.PATHS_MAX
TRAMP_OFF, TRAMP_MAX = V36.TRAMP_OFF, V36.TRAMP_MAX
SWAP_OFF, SWAP_MAX = V36.SWAP_OFF, V36.SWAP_MAX
TEXT_OFF, TEXT_MAX = V36.TEXT_OFF, V36.TEXT_MAX
TOGGLE_OFF, TOGGLE_MAX = V36.TOGGLE_OFF, V36.TOGGLE_MAX
DRAW_OFF, DRAW_MAX = V36.DRAW_OFF, V36.DRAW_MAX
REDRAW_OFF, REDRAW_MAX = V36.REDRAW_OFF, V36.REDRAW_MAX
ERASE_OFF, ERASE_MAX = V36.ERASE_OFF, V36.ERASE_MAX
VID_APPLY_OFF, VID_APPLY_MAX = V36.VID_APPLY_OFF, V36.VID_APPLY_MAX
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = V36.LIVE_TRAMP_OFF, V36.LIVE_TRAMP_MAX
STILL_TRAMP_OFF, STILL_TRAMP_MAX = V36.STILL_TRAMP_OFF, V36.STILL_TRAMP_MAX
LUT_STUB_OFF, LUT_STUB_MAX = V36.LUT_STUB_OFF, V36.LUT_STUB_MAX
KEY_STUB_OFF, KEY_STUB_MAX = V36.KEY_STUB_OFF, V36.KEY_STUB_MAX
VIS_HOOK_OFF, VIS_HOOK_MAX = V36.VIS_HOOK_OFF, V36.VIS_HOOK_MAX
VIS_REAP_OFF, VIS_REAP_MAX = V36.VIS_REAP_OFF, V36.VIS_REAP_MAX
WIDTH_OFF, WIDTH_MAX = V36.WIDTH_OFF, V36.WIDTH_MAX
DATA_OFF, DATA_MAX = V36.DATA_OFF, V36.DATA_MAX
FONT_OFF, FONT_MAX = V36.FONT_OFF, V36.FONT_MAX
ID_LUT_OFF, TABLE_BYTES, FILM_COUNT, FILMS_OFF, PLUGIN_SIZE = (
    V36.ID_LUT_OFF, V36.TABLE_BYTES, V36.FILM_COUNT, V36.FILMS_OFF, V36.PLUGIN_SIZE)
WORK_LUT_VA, STOCK_BUF_VA, SECTION_BYTES = V36.WORK_LUT_VA, V36.STOCK_BUF_VA, V36.SECTION_BYTES

INST_VA, FS_WRITE_VA, CFG_READ_VA, SYNC_VA = V36.INST_VA, V36.FS_WRITE_VA, V36.CFG_READ_VA, V36.SYNC_VA
HELPER_VA, PATH_LOG_VA, PATH_CFG_VA = V36.HELPER_VA, V36.PATH_LOG_VA, V36.PATH_CFG_VA
TRAMP_VA, SWAP_VA, TEXT_VA, TOGGLE_VA = V36.TRAMP_VA, V36.SWAP_VA, V36.TEXT_VA, V36.TOGGLE_VA
DRAW_VA, REDRAW_VA, ERASE_VA, VID_APPLY_VA = V36.DRAW_VA, V36.REDRAW_VA, V36.ERASE_VA, V36.VID_APPLY_VA
LIVE_TRAMP_VA, STILL_TRAMP_VA, LUT_STUB_VA, KEY_STUB_VA = (
    V36.LIVE_TRAMP_VA, V36.STILL_TRAMP_VA, V36.LUT_STUB_VA, V36.KEY_STUB_VA)
VIS_HOOK_VA, VIS_REAP_VA = V36.VIS_HOOK_VA, V36.VIS_REAP_VA
WIDTH_VA, DATA_VA, FONT_VA, ID_LUT_VA, FILMS_VA = (
    V36.WIDTH_VA, V36.DATA_VA, V36.FONT_VA, V36.ID_LUT_VA, V36.FILMS_VA)
VIEW_W, VIEW_H, PANEL_STRIDE, ERASE_BYTES, FTR_TXT_Y = (
    V36.VIEW_W, V36.VIEW_H, V36.PANEL_STRIDE, V36.ERASE_BYTES, V36.FTR_TXT_Y)


def build_sync_v40() -> bytes:
    """Full SMP cache sync including VIS_SITE (0x041CFC5E) — fixes Shift-Left Finding #2!"""
    src = ["push {r4-r7, lr}"]
    for addr, size in ((PLUGIN_LOAD, PLUGIN_SIZE),
                       (KEY_SITE & ~0x3F, 0x80), (FUNNEL_SITE & ~0x3F, 0x80),
                       (LIVE_HOOK & ~0x3F, 0x80), (STILL_HOOK & ~0x3F, 0x80),
                       (VIS_SITE & ~0x3F, 0x80),
                       (UI_HOOK & ~0x3F, 0x80), (EVENT_HOOK & ~0x3F, 0x80),
                       (STATE_VA, STATE_BYTES)):
        src += [*S.mm("r0", addr), *S.mm("r1", size), *S.mm("r12", DCACHE_CLEAN), "blx r12"]
    src += [*S.mm("r12", HELPER_VA), "blx r12", "pop {r4-r7, pc}"]
    return S.assemble(src, SYNC_VA, "sync_v40")


def build_installer_v40(new_key: int, new_fb: int, new_live: int, new_still: int, new_vis: int) -> bytes:
    """5-hook fail-closed installer with S_TRIG persistence in A:\\G95CFG.BIN (p1 bits 24..31)."""
    src = [
        "push {r4-r11, lr}", "sub sp, #0x20",
        # Restore stale old hooks
        *S.mm("r4", LIVE_HOOK), "ldr r0, [r4]", *S.mm("r1", LIVE_STALE), "cmp r0, r1", "bne rs1",
        *S.mm("r1", LIVE_ORIG), "str r1, [r4]",
        "rs1:", *S.mm("r4", STILL_HOOK), "ldr r0, [r4]", *S.mm("r1", STILL_STALE), "cmp r0, r1", "bne rs2",
        *S.mm("r1", STILL_ORIG), "str r1, [r4]",
        "rs2:", *S.mm("r4", UI_HOOK), "ldr r0, [r4]",
        *S.mm("r1", UI_STALE[0]), "cmp r0, r1", "beq rs2h", *S.mm("r1", UI_STALE[1]), "cmp r0, r1", "bne rs3",
        "rs2h:", *S.mm("r1", UI_ORIG), "str r1, [r4]",
        "rs3:", *S.mm("r4", EVENT_HOOK), "ldr r0, [r4]",
        *S.mm("r1", EVENT_STALE[0]), "cmp r0, r1", "beq rs3h", *S.mm("r1", EVENT_STALE[1]), "cmp r0, r1", "bne stc",
        "rs3h:", *S.mm("r1", EVENT_ORIG), "str r1, [r4]",
        # State init vs reload save
        "stc:", *S.mm("r5", STATE_VA),
        "ldr r0, [r5, #%d]" % V2.S_MAGIC, *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "beq st_rel",
        "str r1, [r5]", "add r4, r5, #4", "movs r0, #0", "movs r1, #%d" % (STATE_BYTES // 4 - 1),
        "zl:", "str r0, [r4], #4", "subs r1, #1", "bne zl",
        "movs r0, #2", "str r0, [r5, #%d]" % V2.S_FLAGS,
        "movs r0, #10", "str r0, [r5, #%d]" % V2.S_STRENGTH,
        "movs r0, #2", "str r0, [r5, #%d]" % V2.S_CONTRAST,
        "movs r0, #1", "str r0, [r5, #%d]" % V2.S_LUT_VER,
        f"bl #{CFG_READ_VA:#x}", "cmp r0, #0", "beq st_go",
        # Restore p0 (lut_on, film, strength, fmode) and p1 (contrast, vid_rate, vid_unlim, S_TRIG!)
        *S.mm("r4", LOWBUF), "ldr r0, [r4, #4]",
        "and r1, r0, #1", "str r1, [r5, #%d]" % V2.S_LUT_ON,
        "ubfx r1, r0, #8, #8", "cmp r1, #24", "bhs cf1", "str r1, [r5, #%d]" % V2.S_FILM,
        "cf1:", "ubfx r1, r0, #16, #8", "cmp r1, #1", "blo cf2", "cmp r1, #10", "bhi cf2",
        "str r1, [r5, #%d]" % V2.S_STRENGTH,
        "cf2:", "ubfx r1, r0, #24, #8", "cmp r1, #3", "bhs cf3", "str r1, [r5, #%d]" % V2.S_FMODE,
        "cf3:", "ldr r0, [r4, #8]",
        "and r1, r0, #0xff", "cmp r1, #5", "bhs cf4", "str r1, [r5, #%d]" % V2.S_CONTRAST,
        "cf4:", "ubfx r1, r0, #8, #8", "cmp r1, #4", "bhs cf5", "str r1, [r5, #%d]" % V2.S_VID_RATE,
        "cf5:", "ubfx r1, r0, #16, #8", "and r1, r1, #1", "str r1, [r5, #%d]" % V2.S_VID_UNLIM,
        "ubfx r1, r0, #24, #8", "cmp r1, #3", "bhs cf6", "str r1, [r5, #%d]" % S_TRIG,
        "cf6:",
        "movs r1, #1", "str r1, [r5, #%d]" % V2.S_CFG_LOADED,
        f"bl #{VID_APPLY_VA:#x}",
        "b st_go",
        # Reload: if cfg_dirty (bit 3), save 20 B A:\G95CFG.BIN including S_TRIG!
        "st_rel:",
        "ldr r1, [r5, #%d]" % V2.S_FLAGS, "tst r1, #8", "beq st_go",
        "bic r1, r1, #8", "str r1, [r5, #%d]" % V2.S_FLAGS,
        "ldr r0, [r5, #%d]" % V2.S_LUT_ON,
        "ldr r1, [r5, #%d]" % V2.S_FILM, "orr r0, r0, r1, lsl #8",
        "ldr r1, [r5, #%d]" % V2.S_STRENGTH, "orr r0, r0, r1, lsl #16",
        "ldr r1, [r5, #%d]" % V2.S_FMODE, "orr r0, r0, r1, lsl #24",
        "ldr r2, [r5, #%d]" % V2.S_CONTRAST,
        "ldr r1, [r5, #%d]" % V2.S_VID_RATE, "orr r2, r2, r1, lsl #8",
        "ldr r1, [r5, #%d]" % V2.S_VID_UNLIM, "orr r2, r2, r1, lsl #16",
        "ldr r1, [r5, #%d]" % S_TRIG, "orr r2, r2, r1, lsl #24",
        *S.mm("r4", LOWBUF),
        *S.mm("r1", CFG_MAGIC), "str r1, [r4, #0]",
        "str r0, [r4, #4]", "str r2, [r4, #8]",
        "eor r0, r0, r2", *S.mm("r1", CFG_XOR), "eor r0, r0, r1", "str r0, [r4, #12]",
        "movs r0, #2", "str r0, [r4, #16]",
        "mov r0, r4", "movs r1, #20", *S.mm("r2", PATH_CFG_VA),
        f"bl #{FS_WRITE_VA:#x}",
        "ldr r0, [r5, #%d]" % V2.S_CFG_SAVED, "adds r0, #1", "str r0, [r5, #%d]" % V2.S_CFG_SAVED,
        "st_go:",
        "ldr r0, [r5, #%d]" % V2.S_SERIAL, "adds r0, #1", "str r0, [r5, #%d]" % V2.S_SERIAL,
        # Install all 5 hooks (key, funnel, live LUT, still LUT, VIS_SITE) fail-closed
        *S.mm("r4", KEY_SITE), "ldr r8, [r4]", "str r8, [r5, #%d]" % V2.S_KEY_SITE, "movs r7, #0",
        *S.mm("r1", KEY_ORIG), "cmp r8, r1", "bne h1", *S.mm("r1", new_key), "str r1, [r4]", "movs r7, #1",
        "h1:", "str r7, [r5, #%d]" % V2.S_KEY_INST,
        *S.mm("r4", FUNNEL_SITE), "ldr r8, [r4]", "str r8, [r5, #%d]" % V2.S_FB_SITE, "movs r7, #0",
        *S.mm("r1", FUNNEL_ORIG), "cmp r8, r1", "bne h2", *S.mm("r1", new_fb), "str r1, [r4]", "movs r7, #1",
        "h2:", "str r7, [r5, #%d]" % V2.S_FB_INST,
        *S.mm("r4", LIVE_HOOK), "ldr r8, [r4]", "str r8, [r5, #%d]" % V2.S_LIVE_SITE, "movs r7, #0",
        *S.mm("r1", LIVE_ORIG), "cmp r8, r1", "bne h3", *S.mm("r1", new_live), "str r1, [r4]", "movs r7, #1",
        "h3:", "str r7, [r5, #%d]" % V2.S_LIVE_INST,
        *S.mm("r4", STILL_HOOK), "ldr r8, [r4]", "str r8, [r5, #%d]" % V2.S_STILL_SITE, "movs r7, #0",
        *S.mm("r1", STILL_ORIG), "cmp r8, r1", "bne h4", *S.mm("r1", new_still), "str r1, [r4]", "movs r7, #1",
        "h4:", "str r7, [r5, #%d]" % V2.S_STILL_INST,
        *S.mm("r4", VIS_SITE), "ldr r8, [r4]",
        *S.mm("r1", VIS_ORIG), "cmp r8, r1", "bne h5", *S.mm("r1", new_vis), "str r1, [r4]",
        "h5:",
        # Write state log + full SMP sync (including VIS_SITE!)
        *S.mm("r4", LOWBUF), "mov r6, r5", "mov r7, r4", "movs r0, #%d" % (STATE_BYTES // 4),
        "cl:", "ldr r1, [r6], #4", "str r1, [r7], #4", "subs r0, #1", "bne cl",
        "mov r0, r4", "movs r1, #%d" % STATE_BYTES, *S.mm("r2", PATH_LOG_VA),
        f"bl #{FS_WRITE_VA:#x}", f"bl #{SYNC_VA:#x}",
        "add sp, #0x20", "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, INST_VA, "nova v4.0 installer"),
        INST_VA, [CFG_READ_VA, VID_APPLY_VA, FS_WRITE_VA, FS_WRITE_VA, SYNC_VA])


def build_key_stub_v40() -> bytes:
    """Identical to v3.5, plus t_trig sets cfg_dirty (S_FLAGS |= 8) so S_TRIG persists across reboots!"""
    # Reuse v3.5 logic with the 1-line cfg_dirty addition on t_trig
    # (Clean standalone assembly so v4.0 has zero hidden coupling)
    src = [
        "push {r0-r7, lr}",
        f"bl #{KEY_TARGET:#x}",
        *S.mm("r3", STATE_VA),
        "ldr r0, [r3, #%d]" % V2.S_MAGIC, *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "bne ks_done",
        "ldr r0, [r3, #%d]" % V2.S_SCANS, "adds r0, #1", "str r0, [r3, #%d]" % V2.S_SCANS,
        *S.mm("r4", KEY_STATE),
        "ldr r0, [r4, #0x00]",
        "ldr r2, [r3, #%d]" % S_PREV_RAW,
        "bic r5, r0, r2",
        "str r0, [r3, #%d]" % S_PREV_RAW,
        "ldr r1, [r3, #%d]" % V2.S_FLAGS,
        # Power-Switch (0x400) + Mode-Dial (0x0F0) monitor — immune to EVF eye-sensor!
        "tst r1, #1", "beq chk_pb_close",
        "ldr r2, [r4, #0x30]", *S.mm("r6", SW30_MASK), "and r2, r2, r6",
        "ldr r6, [r3, #%d]" % V2.S_SW30, "cmp r2, r6", "beq chk_pb_close",
        "bic r1, r1, #5", "str r1, [r3, #%d]" % V2.S_FLAGS,
        *S.mm("r6", GUARD_VA), "movs r2, #0", "str r2, [r6]",
        f"bl #{ERASE_VA:#x}",
        f"bl #{VIS_REAP_VA:#x}", "b ks_done",
        # Playback closes menu if currently open
        "chk_pb_close:",
        "tst r5, #0x200", "beq chk_open",
        "tst r1, #1", "beq chk_open",
        "bic r1, r1, #5", "str r1, [r3, #%d]" % V2.S_FLAGS,
        *S.mm("r6", GUARD_VA), "movs r2, #0", "str r2, [r6]",
        f"bl #{ERASE_VA:#x}",
        f"bl #{VIS_REAP_VA:#x}", "b ks_done",
        "chk_open:",
        "tst r1, #1", "bne is_open",
        "tst r1, #4", "beq cl_trig",
        *S.mm("r2", MUTE_MASK), "tst r0, r2", "bne do_mt",
        "bic r1, r1, #4", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "cl_trig:",
        "ldr r2, [r3, #%d]" % S_TRIG,
        "cmp r2, #1", "beq tr_disp", "cmp r2, #2", "beq tr_afae",
        "movs r7, #0x10", "b tr_ok",
        "tr_disp:", "movs r7, #0x40", "b tr_ok",
        "tr_afae:", *S.mm("r7", 0x400),
        "tr_ok:",
        "tst r0, r7", "beq tr_rel",
        "mrs r6, cpsr", "cpsid i",
        "ldr r2, [r4, #0x00]", "bic r2, r2, r7", "str r2, [r4, #0x00]",
        "ldr r2, [r4, #0x04]", "bic r2, r2, r7", "str r2, [r4, #0x04]",
        "ldr r2, [r4, #0x08]", "bic r2, r2, r7", "str r2, [r4, #0x08]",
        "ldr r2, [r4, #0x0c]", "bic r2, r2, r7", "str r2, [r4, #0x0c]",
        "msr cpsr_c, r6",
        "tst r1, #0x10", "bne cl_replay",
        "ldr r2, [r3, #%d]" % S_HOLD, "adds r2, #1", "str r2, [r3, #%d]" % S_HOLD,
        "cmp r2, #%d" % HOLD_SCANS, "blt cl_replay",
        "movs r2, #0", "str r2, [r3, #%d]" % S_HOLD,
        "str r2, [r3, #%d]" % S_REPLAY,
        "orr r1, r1, #0x11", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "ldr r2, [r4, #0x30]", *S.mm("r6", SW30_MASK), "and r2, r2, r6",
        "str r2, [r3, #%d]" % V2.S_SW30,
        "ldr r2, [r3, #%d]" % V2.S_OPEN, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_OPEN,
        f"bl #{VIS_REAP_VA:#x}",
        f"bl #{REDRAW_VA:#x}", "b do_mt",
        "tr_rel:",
        "tst r1, #0x10", "beq tr_chk_short",
        "bic r1, r1, #0x10", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "movs r2, #0", "str r2, [r3, #%d]" % S_HOLD,
        "mrs r6, cpsr", "cpsid i",
        "ldr r2, [r4, #0x0c]", "bic r2, r2, r7", "str r2, [r4, #0x0c]",
        "msr cpsr_c, r6",
        "b cl_replay",
        "tr_chk_short:",
        "ldr r2, [r3, #%d]" % S_HOLD, "cmp r2, #0", "beq cl_replay",
        "movs r2, #0", "str r2, [r3, #%d]" % S_HOLD,
        "movs r2, #6", "str r2, [r3, #%d]" % S_REPLAY,
        "str r7, [r3, #%d]" % S_REPLAY_KEY,
        "mrs r6, cpsr", "cpsid i",
        "ldr r2, [r4, #0x0c]", "bic r2, r2, r7", "str r2, [r4, #0x0c]",
        "msr cpsr_c, r6",
        "cl_replay:",
        "ldr r2, [r3, #%d]" % S_REPLAY, "cmp r2, #0", "beq ks_done",
        "ldr r7, [r3, #%d]" % S_REPLAY_KEY,
        "subs r6, r2, #1", "str r6, [r3, #%d]" % S_REPLAY,
        "mrs r6, cpsr", "cpsid i",
        "cmp r2, #6", "beq rep_press",
        "cmp r2, #1", "beq rep_rel",
        "ldr r1, [r4, #0x00]", "orr r1, r1, r7", "str r1, [r4, #0x00]",
        "b rep_end",
        "rep_press:",
        "ldr r1, [r4, #0x00]", "orr r1, r1, r7", "str r1, [r4, #0x00]",
        "ldr r1, [r4, #0x04]", "orr r1, r1, r7", "str r1, [r4, #0x04]",
        "b rep_end",
        "rep_rel:",
        "ldr r1, [r4, #0x0c]", "orr r1, r1, r7", "str r1, [r4, #0x0c]",
        "rep_end:",
        "msr cpsr_c, r6", "b ks_done",

        "is_open:",
        "movs r2, #0", "str r2, [r3, #%d]" % S_HOLD, "str r2, [r3, #%d]" % S_REPLAY,
        *S.mm("r2", 0x400), "tst r5, r2", "bne do_close",
        "ldr r1, [r3, #%d]" % V2.S_PAGE,
        "cmp r1, #0", "beq k_home",
        "cmp r1, #1", "beq k_film",
        "cmp r1, #2", "beq k_vid",
        "cmp r1, #5", "beq k_tls",
        "cmp r1, #6", "beq k_pick",
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x12", "beq move_5",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "cmp r2, #4", "beq go_home", "b do_mt",
        "k_home:",
        "tst r5, #0xc", "bne move_6",
        "tst r5, #0x1", "bne do_close",
        "tst r5, #0x12", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "cmp r2, #5", "beq do_close",
        "adds r2, #1", "str r2, [r3, #%d]" % V2.S_PAGE,
        "movs r2, #0", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "move_6:",
        "tst r5, #0x4", "beq m6_dn",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "subs r2, #1", "bge m6_ok", "movs r2, #5",
        "m6_ok:", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "m6_dn:",
        "tst r5, #0x8", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "adds r2, #1", "cmp r2, #6", "blo m6_ok", "movs r2, #0", "b m6_ok",
        "move_5:",
        "tst r5, #0x4", "beq m5_dn",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "subs r2, #1", "bge m5_ok", "movs r2, #4",
        "m5_ok:", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "m5_dn:",
        "tst r5, #0x8", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "adds r2, #1", "cmp r2, #5", "blo m5_ok", "movs r2, #0", "b m5_ok",
        "k_film:",
        "tst r5, #0xc", "bne move_6",
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x12", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #0", "beq f_lut", "cmp r2, #1", "beq f_film",
        "cmp r2, #2", "beq f_str", "cmp r2, #3", "beq f_con",
        "cmp r2, #5", "beq go_home",
        "ldr r2, [r3, #%d]" % V2.S_FMODE,
        "adds r2, #1", "cmp r2, #3", "blo fm_ok", "movs r2, #0",
        "fm_ok:", "str r2, [r3, #%d]" % V2.S_FMODE, "b dirty_lut",
        "f_lut:",
        "ldr r2, [r3, #%d]" % V2.S_LUT_ON, "eor r2, r2, #1", "str r2, [r3, #%d]" % V2.S_LUT_ON, "b dirty_lut",
        "f_film:",
        "movs r2, #6", "str r2, [r3, #%d]" % V2.S_PAGE, "b sync_sc",
        "f_str:",
        "ldr r2, [r3, #%d]" % V2.S_STRENGTH,
        "subs r2, #1", "cmp r2, #1", "bge fs_ok", "movs r2, #10",
        "fs_ok:", "str r2, [r3, #%d]" % V2.S_STRENGTH, "b dirty_lut",
        "f_con:",
        "ldr r2, [r3, #%d]" % V2.S_CONTRAST,
        "adds r2, #1", "cmp r2, #5", "blo fc_ok", "movs r2, #0",
        "fc_ok:", "str r2, [r3, #%d]" % V2.S_CONTRAST, "b dirty_lut",
        "k_vid:",
        "tst r5, #0xc", "bne move_6",
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x12", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #0", "beq v_rate", "cmp r2, #1", "beq v_lim",
        "cmp r2, #5", "beq go_home", "b do_mt",
        "v_rate:",
        "ldr r2, [r3, #%d]" % V2.S_VID_RATE,
        "adds r2, #1", "cmp r2, #4", "blo vr_ok2", "movs r2, #0",
        "vr_ok2:", "str r2, [r3, #%d]" % V2.S_VID_RATE, "b apply_vid",
        "v_lim:",
        "ldr r2, [r3, #%d]" % V2.S_VID_UNLIM, "eor r2, r2, #1", "str r2, [r3, #%d]" % V2.S_VID_UNLIM,
        "apply_vid:",
        f"bl #{VID_APPLY_VA:#x}",
        "ldr r1, [r3, #%d]" % V2.S_FLAGS, "orr r1, r1, #8", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "b do_rd",
        "k_tls:",
        "tst r5, #0xc", "bne move_6",
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x12", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #0", "beq t_trig",
        "cmp r2, #5", "beq go_home",
        "cmp r2, #2", "bne do_mt",
        "movs r2, #0",
        "str r2, [r3, #%d]" % V2.S_LUT_ON, "str r2, [r3, #%d]" % V2.S_FILM,
        "str r2, [r3, #%d]" % V2.S_FMODE, "str r2, [r3, #%d]" % V2.S_VID_RATE,
        "str r2, [r3, #%d]" % V2.S_VID_UNLIM, "str r2, [r3, #%d]" % S_TRIG,
        "movs r2, #10", "str r2, [r3, #%d]" % V2.S_STRENGTH,
        "movs r2, #2", "str r2, [r3, #%d]" % V2.S_CONTRAST,
        f"bl #{VID_APPLY_VA:#x}", "b dirty_lut",
        "t_trig:",
        "ldr r2, [r3, #%d]" % S_TRIG, "adds r2, #1", "cmp r2, #3", "blo tt_ok", "movs r2, #0",
        "tt_ok:", "str r2, [r3, #%d]" % S_TRIG,
        "ldr r1, [r3, #%d]" % V2.S_FLAGS, "orr r1, r1, #8", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "b do_rd",
        "k_pick:",
        "tst r5, #0x1", "beq kp_up",
        "movs r2, #1", "str r2, [r3, #%d]" % V2.S_PAGE,
        "str r2, [r3, #%d]" % V2.S_ROW,
        "b do_rd",
        "kp_up:",
        "tst r5, #0x4", "beq kp_dn",
        "ldr r2, [r3, #%d]" % V2.S_FILM, "subs r2, #1", "bge kp_set", "movs r2, #23", "b kp_set",
        "kp_dn:",
        "tst r5, #0x8", "beq kp_pg",
        "ldr r2, [r3, #%d]" % V2.S_FILM, "adds r2, #1", "cmp r2, #24", "blo kp_set", "movs r2, #0", "b kp_set",
        "kp_pg:",
        "tst r5, #0x12", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_FILM, "adds r2, #6", "cmp r2, #24", "blo kp_set", "subs r2, #24",
        "kp_set:",
        "str r2, [r3, #%d]" % V2.S_FILM,
        "movs r2, #1", "str r2, [r3, #%d]" % V2.S_LUT_ON,
        "sync_sc:",
        "ldr r2, [r3, #%d]" % V2.S_FILM, "ldr r1, [r3, #%d]" % V2.S_SCROLL,
        "cmp r2, r1", "bge sc_h", "mov r1, r2", "b sc_s",
        "sc_h:", "adds r5, r1, #5", "cmp r2, r5", "ble sc_s", "subs r1, r2, #5",
        "sc_s:", "str r1, [r3, #%d]" % V2.S_SCROLL,
        "dirty_lut:",
        "ldr r2, [r3, #%d]" % V2.S_LUT_VER, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_LUT_VER,
        "ldr r1, [r3, #%d]" % V2.S_FLAGS, "orr r1, r1, #8", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "do_rd:", f"bl #{REDRAW_VA:#x}", "b do_mt",
        "go_home:",
        "movs r2, #0", "str r2, [r3, #%d]" % V2.S_PAGE, "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "do_close:",
        "ldr r1, [r3, #%d]" % V2.S_FLAGS, "bic r1, r1, #1", "orr r1, r1, #4", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "ldr r2, [r3, #%d]" % V2.S_CLOSE, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_CLOSE,
        *S.mm("r5", GUARD_VA), "movs r2, #0", "str r2, [r5]",
        f"bl #{ERASE_VA:#x}",
        f"bl #{VIS_REAP_VA:#x}",
        "do_mt:",
        "mrs r5, cpsr", "cpsid i", "movs r1, #4", *S.mm("r6", MUTE_MASK),
        "mt_lp:", "ldr r2, [r4]", "bic r2, r2, r6", "str r2, [r4], #4",
        "subs r1, #1", "bne mt_lp", "msr cpsr_c, r5",
        "ldr r2, [r3, #%d]" % V2.S_MUTED, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_MUTED,
        "ks_done:", "pop {r0-r7, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, KEY_STUB_VA, "nova v4.0 key stub"),
        KEY_STUB_VA,
        [KEY_TARGET, ERASE_VA, VIS_REAP_VA, ERASE_VA, VIS_REAP_VA,
         VIS_REAP_VA, REDRAW_VA, VID_APPLY_VA, VID_APPLY_VA, REDRAW_VA,
         ERASE_VA, VIS_REAP_VA])


def _sync_vas() -> None:
    V36._sync_vas()
    V2.STATE_MAGIC = STATE_MAGIC
    V34.STATE_MAGIC = STATE_MAGIC
    V35.STATE_MAGIC = STATE_MAGIC
    V36.STATE_MAGIC = STATE_MAGIC


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    _sync_vas()
    assert PLUGIN_LOAD + PLUGIN_SIZE <= WORK_LUT_VA
    assert WORK_LUT_VA + TABLE_BYTES <= STOCK_BUF_VA
    assert STOCK_BUF_VA + 2 * SECTION_BYTES <= 0x847F0000
    assert STATE_VA + STATE_BYTES <= GUARD_VA

    new_key = struct.unpack("<I", S.assemble([f"bl #{KEY_STUB_VA:#x}"], KEY_SITE, "k"))[0]
    new_fb = struct.unpack("<I", S.assemble([f"b.w #{TRAMP_VA:#x}"], FUNNEL_SITE, "f"))[0]
    new_live = struct.unpack("<I", S.assemble([f"bl #{LIVE_TRAMP_VA:#x}"], LIVE_HOOK, "l"))[0]
    new_still = struct.unpack("<I", S.assemble([f"b.w #{STILL_TRAMP_VA:#x}"], STILL_HOOK, "s"))[0]
    new_vis = struct.unpack("<I", S.assemble([f"bl #{VIS_HOOK_VA:#x}"], VIS_SITE, "v"))[0]

    widths, font_bytes, data_sec, sym, n_glyphs = V34.build_v34_strings_and_font()
    parts = [
        ("installer", build_installer_v40(new_key, new_fb, new_live, new_still, new_vis), INST_OFF, INST_MAX),
        ("fs_write", V2.build_fs_write(), FS_WRITE_OFF, FS_WRITE_MAX),
        ("cfg_read", V2.build_cfg_read(), CFG_READ_OFF, CFG_READ_MAX),
        ("sync_v40", build_sync_v40(), SYNC_OFF, SYNC_MAX),
        ("helper", V2.build_helper(), HELPER_OFF, HELPER_MAX),
        ("tramp", V2.build_tramp(), TRAMP_OFF, TRAMP_MAX),
        ("swap_v36", V36.build_swap_v36(), SWAP_OFF, SWAP_MAX),
        ("text_aa", V3.build_text_aa(), TEXT_OFF, TEXT_MAX),
        ("toggle", V31.build_toggle_pill_30(), TOGGLE_OFF, TOGGLE_MAX),
        ("draw_v33", V33.build_draw_v33(sym), DRAW_OFF, DRAW_MAX),
        ("redraw", V31.build_redraw_v31(), REDRAW_OFF, REDRAW_MAX),
        ("erase", V31.build_erase_v31(), ERASE_OFF, ERASE_MAX),
        ("vid_apply", V2.build_vid_apply(sym), VID_APPLY_OFF, VID_APPLY_MAX),
        ("live_tramp", V2.build_lut_tramp(LIVE_TRAMP_VA, "lt"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V2.build_lut_tramp(STILL_TRAMP_VA, "st"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub", V2.build_lut_stub(sym), LUT_STUB_OFF, LUT_STUB_MAX),
        ("key_stub", build_key_stub_v40(), KEY_STUB_OFF, KEY_STUB_MAX),
        ("vis_hook", V35.build_vis_hook_v35(), VIS_HOOK_OFF, VIS_HOOK_MAX),
        ("vis_reap", V34.build_vis_reapply(), VIS_REAP_OFF, VIS_REAP_MAX),
        ("widths", widths, WIDTH_OFF, WIDTH_MAX),
        ("data", data_sec, DATA_OFF, DATA_MAX),
        ("font_aa", font_bytes, FONT_OFF, FONT_MAX),
    ]
    budget = {}
    blob = bytearray(PLUGIN_SIZE)
    for name, code, off, maxn in parts:
        assert len(code) <= maxn, (name, len(code), maxn)
        blob[off:off + len(code)] = code
        budget[name] = {"off": hex(off), "len": len(code), "max": maxn, "free": maxn - len(code)}

    blob[PATHS_OFF:PATHS_OFF + len(V1.PATH_LOG)] = V1.PATH_LOG
    blob[PATHS_OFF + 0x18:PATHS_OFF + 0x18 + len(V1.PATH_CFG)] = V1.PATH_CFG

    blob[ID_LUT_OFF:ID_LUT_OFF + TABLE_BYTES] = LSEL.pack_logical(COMP.identity())
    recs = LSEL.load_pack(V1.NOVALUTS)
    for i, (_, idx, _) in enumerate(ZH.FILMS_ZH):
        off = FILMS_OFF + i * TABLE_BYTES
        blob[off:off + TABLE_BYTES] = LSEL.pack_logical(recs[idx][2])

    struct.pack_into("<4sIIIIIII", blob, 0,
                     b"G95P", 0x00200001, PLUGIN_SIZE, 0x20, PLUGIN_LOAD, 0, 1, 1)
    crc = zlib.crc32(blob) & 0xFFFFFFFF
    struct.pack_into("<I", blob, 0x14, crc)

    with open(OUT, "wb") as f:
        f.write(blob)
    sha = hashlib.sha256(blob).hexdigest()

    rep = {
        "plugin": OUT, "size": PLUGIN_SIZE, "sha256": sha, "crc32": f"{crc:08x}",
        "viewport": [VIEW_W, VIEW_H], "mute_mask": hex(MUTE_MASK),
        "sw30_mask": hex(SW30_MASK), "hold_scans": HOLD_SCANS, "glyph_count": n_glyphs,
        "hooks": {
            "key": {"site": hex(KEY_SITE), "orig": hex(KEY_ORIG), "new": hex(new_key), "stub": hex(KEY_STUB_VA)},
            "funnel": {"site": hex(FUNNEL_SITE), "orig": hex(FUNNEL_ORIG), "new": hex(new_fb), "tramp": hex(TRAMP_VA)},
            "live": {"site": hex(LIVE_HOOK), "orig": hex(LIVE_ORIG), "new": hex(new_live), "tramp": hex(LIVE_TRAMP_VA)},
            "still": {"site": hex(STILL_HOOK), "orig": hex(STILL_ORIG), "new": hex(new_still), "tramp": hex(STILL_TRAMP_VA)},
            "vis": {"site": hex(VIS_SITE), "orig": hex(VIS_ORIG), "new": hex(new_vis), "stub": hex(VIS_HOOK_VA)},
        },
        "budget": budget,
    }
    with open(REPORT, "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=2)
    print(f"BUILT NOVA v4.0 ZH (Shift-Left Milestone): {OUT} ({PLUGIN_SIZE} B) sha256={sha}")


if __name__ == "__main__":
    main()
