#!/usr/bin/env python3
"""G95 NOVA v4.5 — Fix V3.WIDTH_VA Sync Bug (Garbled Text Spacing) + Keep Native Sleep-Timer Keepalive.

Root Cause of v4.4 Garbled Text Spacing:
  - v4.4 shifted WIDTH_OFF from 0x2400 to 0x24A0 to give key_stub +256 B, but _sync_vas()
    omitted module V3 (which owns build_text_aa()). As a result, text_aa read glyph advance
    widths from the old 0x2400 (which held vis_hook machine code!), producing random spacing.
  - v4.5 adds V3 & V31 to _sync_vas(), keeps all v4.4 Native Sleep-Timer Keepalive + v4.3
    Save-from-LUT/Video + Half-Press Shutter + Zero Row-5 residue fixes, and adds mandatory
    WYSIWYG 864x480 framebuffer visual verification in sim + WIDTH_VA/FONT_VA check in audit.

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
import g95_nova_v3_4_zh_build as V34                              # noqa: E402
import g95_nova_v3_5_zh_build as V35                              # noqa: E402
import g95_nova_v4_0_zh_build as V40                              # noqa: E402
import g95_nova_v4_1_zh_build as V41                              # noqa: E402
import g95_nova_v4_2_zh_build as V42                              # noqa: E402
import g95_nova_v4_3_zh_build as V43                              # noqa: E402
import g95_nova_v4_4_zh_build as V44                              # noqa: E402

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v4_5_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "nova_v4_5_zh_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT

KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = (
    V44.KEY_SITE, V44.KEY_ORIG, V44.KEY_TARGET, V44.KEY_STATE)
MUTE_MASK, HOLD_SCANS, SW30_MASK, K_HALF, KA_BIT = (
    V44.MUTE_MASK, V44.HOLD_SCANS, V44.SW30_MASK, V44.K_HALF, V44.KA_BIT)
FUNNEL_SITE, FUNNEL_ORIG, FUNNEL_CONT, SCREEN_CTX, EGL_WAIT_CLIENT = (
    V44.FUNNEL_SITE, V44.FUNNEL_ORIG, V44.FUNNEL_CONT, V44.SCREEN_CTX, V44.EGL_WAIT_CLIENT)
LIVE_HOOK, LIVE_ORIG, LIVE_STALE = V44.LIVE_HOOK, V44.LIVE_ORIG, V44.LIVE_STALE
STILL_HOOK, STILL_ORIG, STILL_STALE, LUT_ORIG_RT = (
    V44.STILL_HOOK, V44.STILL_ORIG, V44.STILL_STALE, V44.LUT_ORIG_RT)
UI_HOOK, UI_ORIG, UI_STALE = V44.UI_HOOK, V44.UI_ORIG, V44.UI_STALE
EVENT_HOOK, EVENT_ORIG, EVENT_STALE = V44.EVENT_HOOK, V44.EVENT_ORIG, V44.EVENT_STALE
VIS_SITE, VIS_ORIG, VIS_APPLY, VIS_REAPPLY, LOCK13_ACQ, LOCK13_REL = (
    V44.VIS_SITE, V44.VIS_ORIG, V44.VIS_APPLY, V44.VIS_REAPPLY, V44.LOCK13_ACQ, V44.LOCK13_REL)
ENC_4K_LINKS, ENC_4K_RTS = V44.ENC_4K_LINKS, V44.ENC_4K_RTS
REC_LIMIT_SITE, REC_LIMIT_ORIG, REC_LIMIT_PATCH = (
    V44.REC_LIMIT_SITE, V44.REC_LIMIT_ORIG, V44.REC_LIMIT_PATCH)
FS_PARSE, FS_OPEN, FS_READ, FS_WRITE, FS_CLOSE, FS_FLUSH, DCACHE_CLEAN = (
    V44.FS_PARSE, V44.FS_OPEN, V44.FS_READ, V44.FS_WRITE, V44.FS_CLOSE, V44.FS_FLUSH, V44.DCACHE_CLEAN)
LOWBUF, GUARD_VA, STATE_VA = V44.LOWBUF, V44.GUARD_VA, V44.STATE_VA
STATE_MAGIC = 0x4E563435                       # 'NV45'
CFG_MAGIC, CFG_XOR, CFG_BYTES = V44.CFG_MAGIC, V44.CFG_XOR, V44.CFG_BYTES
STATE_BYTES = V44.STATE_BYTES

S_TRIG, S_HOLD, S_REPLAY, S_REPLAY_KEY, S_PREV_RAW, S_VIS_HITS, S_HOME_ROW, S_PRESETS, S_PRE_RET = (
    V44.S_TRIG, V44.S_HOLD, V44.S_REPLAY, V44.S_REPLAY_KEY, V44.S_PREV_RAW,
    V44.S_VIS_HITS, V44.S_HOME_ROW, V44.S_PRESETS, V44.S_PRE_RET)

INST_OFF, INST_MAX = V44.INST_OFF, V44.INST_MAX
FS_WRITE_OFF, FS_WRITE_MAX = V44.FS_WRITE_OFF, V44.FS_WRITE_MAX
CFG_READ_OFF, CFG_READ_MAX = V44.CFG_READ_OFF, V44.CFG_READ_MAX
SYNC_OFF, SYNC_MAX = V44.SYNC_OFF, V44.SYNC_MAX
HELPER_OFF, HELPER_MAX = V44.HELPER_OFF, V44.HELPER_MAX
PATHS_OFF, PATHS_MAX = V44.PATHS_OFF, V44.PATHS_MAX
TRAMP_OFF, TRAMP_MAX = V44.TRAMP_OFF, V44.TRAMP_MAX
SWAP_OFF, SWAP_MAX = V44.SWAP_OFF, V44.SWAP_MAX
TEXT_OFF, TEXT_MAX = V44.TEXT_OFF, V44.TEXT_MAX
TOGGLE_OFF, TOGGLE_MAX = V44.TOGGLE_OFF, V44.TOGGLE_MAX
DRAW_OFF, DRAW_MAX = V44.DRAW_OFF, V44.DRAW_MAX
REDRAW_OFF, REDRAW_MAX = V44.REDRAW_OFF, V44.REDRAW_MAX
ERASE_OFF, ERASE_MAX = V44.ERASE_OFF, V44.ERASE_MAX
VID_APPLY_OFF, VID_APPLY_MAX = V44.VID_APPLY_OFF, V44.VID_APPLY_MAX
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = V44.LIVE_TRAMP_OFF, V44.LIVE_TRAMP_MAX
STILL_TRAMP_OFF, STILL_TRAMP_MAX = V44.STILL_TRAMP_OFF, V44.STILL_TRAMP_MAX
LUT_STUB_OFF, LUT_STUB_MAX = V44.LUT_STUB_OFF, V44.LUT_STUB_MAX
KEY_STUB_OFF, KEY_STUB_MAX = V44.KEY_STUB_OFF, V44.KEY_STUB_MAX
VIS_HOOK_OFF, VIS_HOOK_MAX = V44.VIS_HOOK_OFF, V44.VIS_HOOK_MAX
VIS_REAP_OFF, VIS_REAP_MAX = V44.VIS_REAP_OFF, V44.VIS_REAP_MAX
WIDTH_OFF, WIDTH_MAX = V44.WIDTH_OFF, V44.WIDTH_MAX
DATA_OFF, DATA_MAX = V44.DATA_OFF, V44.DATA_MAX
FONT_OFF, FONT_MAX = V44.FONT_OFF, V44.FONT_MAX
ID_LUT_OFF, TABLE_BYTES, FILM_COUNT, FILMS_OFF, PLUGIN_SIZE = (
    V44.ID_LUT_OFF, V44.TABLE_BYTES, V44.FILM_COUNT, V44.FILMS_OFF, V44.PLUGIN_SIZE)
WORK_LUT_VA, STOCK_BUF_VA, SECTION_BYTES = V44.WORK_LUT_VA, V44.STOCK_BUF_VA, V44.SECTION_BYTES

INST_VA = PLUGIN_LOAD + INST_OFF
FS_WRITE_VA = PLUGIN_LOAD + FS_WRITE_OFF
CFG_READ_VA = PLUGIN_LOAD + CFG_READ_OFF
SYNC_VA = PLUGIN_LOAD + SYNC_OFF
HELPER_VA = PLUGIN_LOAD + HELPER_OFF
PATH_LOG_VA = PLUGIN_LOAD + PATHS_OFF
PATH_CFG_VA = PLUGIN_LOAD + PATHS_OFF + 0x18
TRAMP_VA = PLUGIN_LOAD + TRAMP_OFF
SWAP_VA = PLUGIN_LOAD + SWAP_OFF
TEXT_VA = PLUGIN_LOAD + TEXT_OFF
TOGGLE_VA = PLUGIN_LOAD + TOGGLE_OFF
DRAW_VA = PLUGIN_LOAD + DRAW_OFF
REDRAW_VA = PLUGIN_LOAD + REDRAW_OFF
ERASE_VA = PLUGIN_LOAD + ERASE_OFF
VID_APPLY_VA = PLUGIN_LOAD + VID_APPLY_OFF
LIVE_TRAMP_VA = PLUGIN_LOAD + LIVE_TRAMP_OFF
STILL_TRAMP_VA = PLUGIN_LOAD + STILL_TRAMP_OFF
LUT_STUB_VA = PLUGIN_LOAD + LUT_STUB_OFF
KEY_STUB_VA = PLUGIN_LOAD + KEY_STUB_OFF
VIS_HOOK_VA = PLUGIN_LOAD + VIS_HOOK_OFF
VIS_REAP_VA = PLUGIN_LOAD + VIS_REAP_OFF
WIDTH_VA = PLUGIN_LOAD + WIDTH_OFF
DATA_VA = PLUGIN_LOAD + DATA_OFF
FONT_VA = PLUGIN_LOAD + FONT_OFF
ID_LUT_VA = PLUGIN_LOAD + ID_LUT_OFF
FILMS_VA = PLUGIN_LOAD + FILMS_OFF
VIEW_W, VIEW_H, PANEL_STRIDE, ERASE_BYTES, FTR_TXT_Y = (
    V44.VIEW_W, V44.VIEW_H, V44.PANEL_STRIDE, V44.ERASE_BYTES, V44.FTR_TXT_Y)


def _sync_vas() -> None:
    """Sync ALL layout/state VAs across EVERY imported builder module (including V3 & V31!)."""
    V44._sync_vas()
    for name in ("INST_VA", "FS_WRITE_VA", "CFG_READ_VA", "SYNC_VA", "HELPER_VA",
                 "PATH_LOG_VA", "PATH_CFG_VA", "TRAMP_VA", "SWAP_VA", "TEXT_VA",
                 "TOGGLE_VA", "DRAW_VA", "REDRAW_VA", "ERASE_VA", "VID_APPLY_VA",
                 "LIVE_TRAMP_VA", "STILL_TRAMP_VA", "LUT_STUB_VA", "KEY_STUB_VA",
                 "VIS_HOOK_VA", "VIS_REAP_VA", "WIDTH_VA", "DATA_VA", "FONT_VA",
                 "ID_LUT_VA", "FILMS_VA", "WORK_LUT_VA", "STOCK_BUF_VA", "PLUGIN_SIZE",
                 "STATE_MAGIC", "STATE_BYTES", "CFG_MAGIC", "SW30_MASK", "DATA_MAX"):
        for mod in (V2, V3, V31, V34, V35, V40, V41, V42, V43, V44):
            if hasattr(mod, name):
                setattr(mod, name, globals()[name])


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    _sync_vas()
    assert V3.WIDTH_VA == WIDTH_VA and V3.FONT_VA == FONT_VA, (hex(V3.WIDTH_VA), hex(WIDTH_VA))
    assert PLUGIN_LOAD + PLUGIN_SIZE <= WORK_LUT_VA
    assert WORK_LUT_VA + TABLE_BYTES <= STOCK_BUF_VA
    assert STOCK_BUF_VA + 2 * SECTION_BYTES <= 0x847F0000
    assert STATE_VA + STATE_BYTES <= GUARD_VA

    new_key = struct.unpack("<I", S.assemble([f"bl #{KEY_STUB_VA:#x}"], KEY_SITE, "k"))[0]
    new_fb = struct.unpack("<I", S.assemble([f"b.w #{TRAMP_VA:#x}"], FUNNEL_SITE, "f"))[0]
    new_live = struct.unpack("<I", S.assemble([f"bl #{LIVE_TRAMP_VA:#x}"], LIVE_HOOK, "l"))[0]
    new_still = struct.unpack("<I", S.assemble([f"b.w #{STILL_TRAMP_VA:#x}"], STILL_HOOK, "s"))[0]
    new_vis = struct.unpack("<I", S.assemble([f"bl #{VIS_HOOK_VA:#x}"], VIS_SITE, "v"))[0]

    widths, font_bytes, data_sec, sym, n_glyphs = V43.build_v43_strings_and_font()
    parts = [
        ("installer", V41.build_installer_v41(new_key, new_fb, new_live, new_still, new_vis), INST_OFF, INST_MAX),
        ("fs_write", V2.build_fs_write(), FS_WRITE_OFF, FS_WRITE_MAX),
        ("cfg_read", V41.build_cfg_read_v41(), CFG_READ_OFF, CFG_READ_MAX),
        ("sync_v40", V40.build_sync_v40(), SYNC_OFF, SYNC_MAX),
        ("helper", V2.build_helper(), HELPER_OFF, HELPER_MAX),
        ("tramp", V2.build_tramp(), TRAMP_OFF, TRAMP_MAX),
        ("swap_v41", V41.build_swap_v41(), SWAP_OFF, SWAP_MAX),
        ("text_aa", V3.build_text_aa(), TEXT_OFF, TEXT_MAX),
        ("toggle", V31.build_toggle_pill_30(), TOGGLE_OFF, TOGGLE_MAX),
        ("draw_v43", V43.build_draw_v43(sym), DRAW_OFF, DRAW_MAX),
        ("redraw_v42", V42.build_redraw_v42(), REDRAW_OFF, REDRAW_MAX),
        ("erase", V31.build_erase_v31(), ERASE_OFF, ERASE_MAX),
        ("vid_apply", V2.build_vid_apply(sym), VID_APPLY_OFF, VID_APPLY_MAX),
        ("live_tramp", V2.build_lut_tramp(LIVE_TRAMP_VA, "lt"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V2.build_lut_tramp(STILL_TRAMP_VA, "st"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub", V2.build_lut_stub(sym), LUT_STUB_OFF, LUT_STUB_MAX),
        ("key_stub", V44.build_key_stub_v44(), KEY_STUB_OFF, KEY_STUB_MAX),
        ("vis_hook", V35.build_vis_hook_v35(), VIS_HOOK_OFF, VIS_HOOK_MAX),
        ("vis_reap", V41.build_vis_reapply_v41(), VIS_REAP_OFF, VIS_REAP_MAX),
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
        "sw30_mask": hex(SW30_MASK), "k_half": hex(K_HALF), "ka_bit": hex(KA_BIT),
        "width_va": hex(WIDTH_VA), "font_va": hex(FONT_VA),
        "hold_scans": HOLD_SCANS, "glyph_count": n_glyphs,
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
    print(f"BUILT NOVA v4.5 ZH (WIDTH_VA Sync Fix + Sleep Keepalive): {OUT} ({PLUGIN_SIZE} B) glyphs={n_glyphs} sha256={sha}")


if __name__ == "__main__":
    main()
