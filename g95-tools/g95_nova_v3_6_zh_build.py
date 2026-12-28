#!/usr/bin/env python3
"""G95 NOVA v3.6 — Zero-Flicker Frozen Swap (Eliminates 30 Hz Horizontal Tearing & GUI Starvation).

Root-cause fix vs v3.5 (b0b79aef):
  * Previously, build_swap() (hooked at 0x048DE420, called at 30 Hz in live view) called DRAW_VA
    TWICE (bufA + bufB = 830k pixels, ~100 MB/s!) on EVERY 30 Hz live-view frame directly into
    the active front buffer while the LCD was scanning it out — causing horizontal tearing/flicker
    bands AND pegging the GUI task CPU!
  * Fix: while NOVA is open, REDRAW_VA already paints our menu cleanly with DCACHE_CLEAN on Open
    and on each keypress. build_swap_v36() now ONLY drains the GPU (EGL_WAIT_CLIENT) and pins the
    current front-buffer index ([r7, #0x0e]) so the GPU's back-buffer HUD never flips onto screen.
    Zero front-buffer writes at 30 Hz -> 0% flicker, ~0% idle CPU load!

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

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v3_6_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "nova_v3_6_zh_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT

KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = (
    V35.KEY_SITE, V35.KEY_ORIG, V35.KEY_TARGET, V35.KEY_STATE)
MUTE_MASK, HOLD_SCANS, SW30_MASK = V35.MUTE_MASK, V35.HOLD_SCANS, V35.SW30_MASK
FUNNEL_SITE, FUNNEL_ORIG, FUNNEL_CONT, SCREEN_CTX, EGL_WAIT_CLIENT = (
    V35.FUNNEL_SITE, V35.FUNNEL_ORIG, V35.FUNNEL_CONT, V35.SCREEN_CTX, V35.EGL_WAIT_CLIENT)
LIVE_HOOK, LIVE_ORIG, LIVE_STALE = V35.LIVE_HOOK, V35.LIVE_ORIG, V35.LIVE_STALE
STILL_HOOK, STILL_ORIG, STILL_STALE, LUT_ORIG_RT = (
    V35.STILL_HOOK, V35.STILL_ORIG, V35.STILL_STALE, V35.LUT_ORIG_RT)
UI_HOOK, UI_ORIG, UI_STALE = V35.UI_HOOK, V35.UI_ORIG, V35.UI_STALE
EVENT_HOOK, EVENT_ORIG, EVENT_STALE = V35.EVENT_HOOK, V35.EVENT_ORIG, V35.EVENT_STALE
VIS_SITE, VIS_ORIG, VIS_APPLY, VIS_REAPPLY, LOCK13_ACQ, LOCK13_REL = (
    V35.VIS_SITE, V35.VIS_ORIG, V35.VIS_APPLY, V35.VIS_REAPPLY, V35.LOCK13_ACQ, V35.LOCK13_REL)
ENC_4K_LINKS, ENC_4K_RTS = V35.ENC_4K_LINKS, V35.ENC_4K_RTS
REC_LIMIT_SITE, REC_LIMIT_ORIG, REC_LIMIT_PATCH = (
    V35.REC_LIMIT_SITE, V35.REC_LIMIT_ORIG, V35.REC_LIMIT_PATCH)
FS_PARSE, FS_OPEN, FS_READ, FS_WRITE, FS_CLOSE, FS_FLUSH, DCACHE_CLEAN = (
    V35.FS_PARSE, V35.FS_OPEN, V35.FS_READ, V35.FS_WRITE, V35.FS_CLOSE, V35.FS_FLUSH, V35.DCACHE_CLEAN)
LOWBUF, GUARD_VA, STATE_VA = V35.LOWBUF, V35.GUARD_VA, V35.STATE_VA
STATE_MAGIC = 0x4E4F5641                       # 'NOVA' (clean init for v3.6)
CFG_MAGIC, CFG_XOR, STATE_BYTES = V35.CFG_MAGIC, V35.CFG_XOR, V35.STATE_BYTES

S_TRIG, S_HOLD, S_REPLAY, S_REPLAY_KEY, S_PREV_RAW, S_VIS_HITS = (
    V35.S_TRIG, V35.S_HOLD, V35.S_REPLAY, V35.S_REPLAY_KEY, V35.S_PREV_RAW, V35.S_VIS_HITS)

INST_OFF, INST_MAX = V35.INST_OFF, V35.INST_MAX
FS_WRITE_OFF, FS_WRITE_MAX = V35.FS_WRITE_OFF, V35.FS_WRITE_MAX
CFG_READ_OFF, CFG_READ_MAX = V35.CFG_READ_OFF, V35.CFG_READ_MAX
SYNC_OFF, SYNC_MAX = V35.SYNC_OFF, V35.SYNC_MAX
HELPER_OFF, HELPER_MAX = V35.HELPER_OFF, V35.HELPER_MAX
PATHS_OFF, PATHS_MAX = V35.PATHS_OFF, V35.PATHS_MAX
TRAMP_OFF, TRAMP_MAX = V35.TRAMP_OFF, V35.TRAMP_MAX
SWAP_OFF, SWAP_MAX = V35.SWAP_OFF, V35.SWAP_MAX
TEXT_OFF, TEXT_MAX = V35.TEXT_OFF, V35.TEXT_MAX
TOGGLE_OFF, TOGGLE_MAX = V35.TOGGLE_OFF, V35.TOGGLE_MAX
DRAW_OFF, DRAW_MAX = V35.DRAW_OFF, V35.DRAW_MAX
REDRAW_OFF, REDRAW_MAX = V35.REDRAW_OFF, V35.REDRAW_MAX
ERASE_OFF, ERASE_MAX = V35.ERASE_OFF, V35.ERASE_MAX
VID_APPLY_OFF, VID_APPLY_MAX = V35.VID_APPLY_OFF, V35.VID_APPLY_MAX
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = V35.LIVE_TRAMP_OFF, V35.LIVE_TRAMP_MAX
STILL_TRAMP_OFF, STILL_TRAMP_MAX = V35.STILL_TRAMP_OFF, V35.STILL_TRAMP_MAX
LUT_STUB_OFF, LUT_STUB_MAX = V35.LUT_STUB_OFF, V35.LUT_STUB_MAX
KEY_STUB_OFF, KEY_STUB_MAX = V35.KEY_STUB_OFF, V35.KEY_STUB_MAX
VIS_HOOK_OFF, VIS_HOOK_MAX = V35.VIS_HOOK_OFF, V35.VIS_HOOK_MAX
VIS_REAP_OFF, VIS_REAP_MAX = V35.VIS_REAP_OFF, V35.VIS_REAP_MAX
WIDTH_OFF, WIDTH_MAX = V35.WIDTH_OFF, V35.WIDTH_MAX
DATA_OFF, DATA_MAX = V35.DATA_OFF, V35.DATA_MAX
FONT_OFF, FONT_MAX = V35.FONT_OFF, V35.FONT_MAX
ID_LUT_OFF, TABLE_BYTES, FILM_COUNT, FILMS_OFF, PLUGIN_SIZE = (
    V35.ID_LUT_OFF, V35.TABLE_BYTES, V35.FILM_COUNT, V35.FILMS_OFF, V35.PLUGIN_SIZE)
WORK_LUT_VA, STOCK_BUF_VA, SECTION_BYTES = V35.WORK_LUT_VA, V35.STOCK_BUF_VA, V35.SECTION_BYTES

INST_VA, FS_WRITE_VA, CFG_READ_VA, SYNC_VA = V35.INST_VA, V35.FS_WRITE_VA, V35.CFG_READ_VA, V35.SYNC_VA
HELPER_VA, PATH_LOG_VA, PATH_CFG_VA = V35.HELPER_VA, V35.PATH_LOG_VA, V35.PATH_CFG_VA
TRAMP_VA, SWAP_VA, TEXT_VA, TOGGLE_VA = V35.TRAMP_VA, V35.SWAP_VA, V35.TEXT_VA, V35.TOGGLE_VA
DRAW_VA, REDRAW_VA, ERASE_VA, VID_APPLY_VA = V35.DRAW_VA, V35.REDRAW_VA, V35.ERASE_VA, V35.VID_APPLY_VA
LIVE_TRAMP_VA, STILL_TRAMP_VA, LUT_STUB_VA, KEY_STUB_VA = (
    V35.LIVE_TRAMP_VA, V35.STILL_TRAMP_VA, V35.LUT_STUB_VA, V35.KEY_STUB_VA)
VIS_HOOK_VA, VIS_REAP_VA = V35.VIS_HOOK_VA, V35.VIS_REAP_VA
WIDTH_VA, DATA_VA, FONT_VA, ID_LUT_VA, FILMS_VA = (
    V35.WIDTH_VA, V35.DATA_VA, V35.FONT_VA, V35.ID_LUT_VA, V35.FILMS_VA)
VIEW_W, VIEW_H, PANEL_STRIDE, ERASE_BYTES, FTR_TXT_Y = (
    V35.VIEW_W, V35.VIEW_H, V35.PANEL_STRIDE, V35.ERASE_BYTES, V35.FTR_TXT_Y)


def build_swap_v36() -> bytes:
    """Zero-flicker frozen swap: drain GPU (EGL_WAIT_CLIENT) and pin front-buffer index [r7, #0x0e]
       WITHOUT redrawing the front buffer at 30 Hz!
    """
    src = [
        "push {r4-r11, lr}", "mov r5, r1", *S.mm("r6", STATE_VA),
        "ldr r0, [r6, #%d]" % V2.S_FLAGS, "tst r0, #1", "beq sw_no",
        *V2._val_surf("sw_no"),
        *S.mm("r0", V2.S_S), "str r7, [r6, r0]",
        *S.mm("r0", V2.S_BUFB), "str r11, [r6, r0]",
        "ldrh r8, [r7, #0x0e]",
        f"bl #{EGL_WAIT_CLIENT:#x}",
        "strh r8, [r5]",
        "movs r0, #1", "pop {r4-r11, pc}",
        "sw_no:", "movs r0, #0", "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(S.assemble(src, SWAP_VA, "swap_v36"), SWAP_VA, [EGL_WAIT_CLIENT])


def _sync_vas() -> None:
    V35._sync_vas()
    V2.STATE_MAGIC = STATE_MAGIC
    V34.STATE_MAGIC = STATE_MAGIC
    V35.STATE_MAGIC = STATE_MAGIC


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
        ("installer", V34.build_installer_v34(new_key, new_fb, new_live, new_still, new_vis), INST_OFF, INST_MAX),
        ("fs_write", V2.build_fs_write(), FS_WRITE_OFF, FS_WRITE_MAX),
        ("cfg_read", V2.build_cfg_read(), CFG_READ_OFF, CFG_READ_MAX),
        ("sync", V2.build_sync(), SYNC_OFF, SYNC_MAX),
        ("helper", V2.build_helper(), HELPER_OFF, HELPER_MAX),
        ("tramp", V2.build_tramp(), TRAMP_OFF, TRAMP_MAX),
        ("swap_v36", build_swap_v36(), SWAP_OFF, SWAP_MAX),
        ("text_aa", V3.build_text_aa(), TEXT_OFF, TEXT_MAX),
        ("toggle", V31.build_toggle_pill_30(), TOGGLE_OFF, TOGGLE_MAX),
        ("draw_v33", V33.build_draw_v33(sym), DRAW_OFF, DRAW_MAX),
        ("redraw", V31.build_redraw_v31(), REDRAW_OFF, REDRAW_MAX),
        ("erase", V31.build_erase_v31(), ERASE_OFF, ERASE_MAX),
        ("vid_apply", V2.build_vid_apply(sym), VID_APPLY_OFF, VID_APPLY_MAX),
        ("live_tramp", V2.build_lut_tramp(LIVE_TRAMP_VA, "lt"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V2.build_lut_tramp(STILL_TRAMP_VA, "st"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub", V2.build_lut_stub(sym), LUT_STUB_OFF, LUT_STUB_MAX),
        ("key_stub", V35.build_key_stub_v35(), KEY_STUB_OFF, KEY_STUB_MAX),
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
    print(f"BUILT NOVA v3.6 ZH (Zero-Flicker Frozen Swap): {OUT} ({PLUGIN_SIZE} B) sha256={sha}")


if __name__ == "__main__":
    main()
