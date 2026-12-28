#!/usr/bin/env python3
"""G95 NOVA v4.2 — Firmware-Verified Power Switch Mask (0xFFFF) + Instant In-Place Dual-Buffer Redraw.

Two exact root-cause fixes vs v4.1 (5b8c6dd5):
  1. Instant On-Screen Up/Down Update (fixes hidden-back-buffer redraw):
     - On G95, [r7, #0x0e] polarity drew to the hidden back buffer when only 1 buffer was updated.
     - redraw_v42() now updates BOTH bufA and bufB + DCACHE_CLEAN using in-place per-row repaint
       (r2=0: NO full-screen black wipe -> instant visible update + zero full-screen blink!).
  2. Exact Power-Switch Detection (fixes Power-OFF hang / no-boot):
     - Disassembly of 0x0426FCE4 (0x0426fcf8..0x0426fd1a & 0x0426fe46..0x0426fe88) proved:
         * Power Switch & physical switches live in the LOW 16 bits (bit 0 = Power Switch,
           bits 1..3 = switches, bits 4..7 = Mode Dial, bits 8..10 = Power/Boot, bits 13..15 = Drive).
         * EVF Eye Sensor & its 1-second timer live in the UPPER bits (bit 21 = 0x00200000, bit 28 = 0x10000000).
     - SW30_MASK = 0x0000FFFF detects Power-OFF immediately so NOVA closes, erases, and unfreezes
       swap_v41 BEFORE shutdown, while remaining 100% immune to the EVF eye sensor!
  3. Retains 100% of v4.1: 6-Slot "我的预设" (save/load/persist), HOME Cursor Memory, 32-bit swap,
     out=0 VIS_REAPPLY, VIS_SITE LCD v[8] overlay hiding, S_PREV_RAW debounce, 24 Fuji LUTs, 4K, 29:59.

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

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v4_2_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "nova_v4_2_zh_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT

KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = (
    V41.KEY_SITE, V41.KEY_ORIG, V41.KEY_TARGET, V41.KEY_STATE)
MUTE_MASK, HOLD_SCANS = V41.MUTE_MASK, V41.HOLD_SCANS
SW30_MASK = 0x0000FFFF                         # Low 16 bits: Power Switch (bit 0) + Mode/Drive dials; ignores EVF bits 21/28!
FUNNEL_SITE, FUNNEL_ORIG, FUNNEL_CONT, SCREEN_CTX, EGL_WAIT_CLIENT = (
    V41.FUNNEL_SITE, V41.FUNNEL_ORIG, V41.FUNNEL_CONT, V41.SCREEN_CTX, V41.EGL_WAIT_CLIENT)
LIVE_HOOK, LIVE_ORIG, LIVE_STALE = V41.LIVE_HOOK, V41.LIVE_ORIG, V41.LIVE_STALE
STILL_HOOK, STILL_ORIG, STILL_STALE, LUT_ORIG_RT = (
    V41.STILL_HOOK, V41.STILL_ORIG, V41.STILL_STALE, V41.LUT_ORIG_RT)
UI_HOOK, UI_ORIG, UI_STALE = V41.UI_HOOK, V41.UI_ORIG, V41.UI_STALE
EVENT_HOOK, EVENT_ORIG, EVENT_STALE = V41.EVENT_HOOK, V41.EVENT_ORIG, V41.EVENT_STALE
VIS_SITE, VIS_ORIG, VIS_APPLY, VIS_REAPPLY, LOCK13_ACQ, LOCK13_REL = (
    V41.VIS_SITE, V41.VIS_ORIG, V41.VIS_APPLY, V41.VIS_REAPPLY, V41.LOCK13_ACQ, V41.LOCK13_REL)
ENC_4K_LINKS, ENC_4K_RTS = V41.ENC_4K_LINKS, V41.ENC_4K_RTS
REC_LIMIT_SITE, REC_LIMIT_ORIG, REC_LIMIT_PATCH = (
    V41.REC_LIMIT_SITE, V41.REC_LIMIT_ORIG, V41.REC_LIMIT_PATCH)
FS_PARSE, FS_OPEN, FS_READ, FS_WRITE, FS_CLOSE, FS_FLUSH, DCACHE_CLEAN = (
    V41.FS_PARSE, V41.FS_OPEN, V41.FS_READ, V41.FS_WRITE, V41.FS_CLOSE, V41.FS_FLUSH, V41.DCACHE_CLEAN)
LOWBUF, GUARD_VA, STATE_VA = V41.LOWBUF, V41.GUARD_VA, V41.STATE_VA
STATE_MAGIC = 0x4E563432                       # 'NV42'
CFG_MAGIC, CFG_XOR, CFG_BYTES, STATE_BYTES = V41.CFG_MAGIC, V41.CFG_XOR, V41.CFG_BYTES, V41.STATE_BYTES

S_TRIG, S_HOLD, S_REPLAY, S_REPLAY_KEY, S_PREV_RAW, S_VIS_HITS, S_HOME_ROW, S_PRESETS = (
    V41.S_TRIG, V41.S_HOLD, V41.S_REPLAY, V41.S_REPLAY_KEY, V41.S_PREV_RAW,
    V41.S_VIS_HITS, V41.S_HOME_ROW, V41.S_PRESETS)

# Exact v4.1 layout
INST_OFF, INST_MAX = V41.INST_OFF, V41.INST_MAX
FS_WRITE_OFF, FS_WRITE_MAX = V41.FS_WRITE_OFF, V41.FS_WRITE_MAX
CFG_READ_OFF, CFG_READ_MAX = V41.CFG_READ_OFF, V41.CFG_READ_MAX
SYNC_OFF, SYNC_MAX = V41.SYNC_OFF, V41.SYNC_MAX
HELPER_OFF, HELPER_MAX = V41.HELPER_OFF, V41.HELPER_MAX
PATHS_OFF, PATHS_MAX = V41.PATHS_OFF, V41.PATHS_MAX
TRAMP_OFF, TRAMP_MAX = V41.TRAMP_OFF, V41.TRAMP_MAX
SWAP_OFF, SWAP_MAX = V41.SWAP_OFF, V41.SWAP_MAX
TEXT_OFF, TEXT_MAX = V41.TEXT_OFF, V41.TEXT_MAX
TOGGLE_OFF, TOGGLE_MAX = V41.TOGGLE_OFF, V41.TOGGLE_MAX
DRAW_OFF, DRAW_MAX = V41.DRAW_OFF, V41.DRAW_MAX
REDRAW_OFF, REDRAW_MAX = V41.REDRAW_OFF, V41.REDRAW_MAX
ERASE_OFF, ERASE_MAX = V41.ERASE_OFF, V41.ERASE_MAX
VID_APPLY_OFF, VID_APPLY_MAX = V41.VID_APPLY_OFF, V41.VID_APPLY_MAX
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = V41.LIVE_TRAMP_OFF, V41.LIVE_TRAMP_MAX
STILL_TRAMP_OFF, STILL_TRAMP_MAX = V41.STILL_TRAMP_OFF, V41.STILL_TRAMP_MAX
LUT_STUB_OFF, LUT_STUB_MAX = V41.LUT_STUB_OFF, V41.LUT_STUB_MAX
KEY_STUB_OFF, KEY_STUB_MAX = V41.KEY_STUB_OFF, V41.KEY_STUB_MAX
VIS_HOOK_OFF, VIS_HOOK_MAX = V41.VIS_HOOK_OFF, V41.VIS_HOOK_MAX
VIS_REAP_OFF, VIS_REAP_MAX = V41.VIS_REAP_OFF, V41.VIS_REAP_MAX
WIDTH_OFF, WIDTH_MAX = V41.WIDTH_OFF, V41.WIDTH_MAX
DATA_OFF, DATA_MAX = V41.DATA_OFF, V41.DATA_MAX
FONT_OFF, FONT_MAX = V41.FONT_OFF, V41.FONT_MAX
ID_LUT_OFF, TABLE_BYTES, FILM_COUNT, FILMS_OFF, PLUGIN_SIZE = (
    V41.ID_LUT_OFF, V41.TABLE_BYTES, V41.FILM_COUNT, V41.FILMS_OFF, V41.PLUGIN_SIZE)
WORK_LUT_VA, STOCK_BUF_VA, SECTION_BYTES = V41.WORK_LUT_VA, V41.STOCK_BUF_VA, V41.SECTION_BYTES

INST_VA, FS_WRITE_VA, CFG_READ_VA, SYNC_VA = V41.INST_VA, V41.FS_WRITE_VA, V41.CFG_READ_VA, V41.SYNC_VA
HELPER_VA, PATH_LOG_VA, PATH_CFG_VA = V41.HELPER_VA, V41.PATH_LOG_VA, V41.PATH_CFG_VA
TRAMP_VA, SWAP_VA, TEXT_VA, TOGGLE_VA = V41.TRAMP_VA, V41.SWAP_VA, V41.TEXT_VA, V41.TOGGLE_VA
DRAW_VA, REDRAW_VA, ERASE_VA, VID_APPLY_VA = V41.DRAW_VA, V41.REDRAW_VA, V41.ERASE_VA, V41.VID_APPLY_VA
LIVE_TRAMP_VA, STILL_TRAMP_VA, LUT_STUB_VA, KEY_STUB_VA = (
    V41.LIVE_TRAMP_VA, V41.STILL_TRAMP_VA, V41.LUT_STUB_VA, V41.KEY_STUB_VA)
VIS_HOOK_VA, VIS_REAP_VA = V41.VIS_HOOK_VA, V41.VIS_REAP_VA
WIDTH_VA, DATA_VA, FONT_VA, ID_LUT_VA, FILMS_VA = (
    V41.WIDTH_VA, V41.DATA_VA, V41.FONT_VA, V41.ID_LUT_VA, V41.FILMS_VA)
VIEW_W, VIEW_H, PANEL_STRIDE, ERASE_BYTES, FTR_TXT_Y = (
    V41.VIEW_W, V41.VIEW_H, V41.PANEL_STRIDE, V41.ERASE_BYTES, V41.FTR_TXT_Y)


def build_redraw_v42() -> bytes:
    """Instant dual-buffer in-place redraw: r0=full_clear (1 on Open, 0 on Keypress).
       Always paints BOTH bufA and bufB + DCACHE_CLEAN so updates appear instantaneously on screen
       regardless of [r7, #0x0e] polarity, while r2=0 skips full-screen black wipe (zero blink!).
    """
    src = [
        "push {r0-r11, lr}", "mov r8, r0",
        *V2._val_surf("rd_done"), *S.mm("r6", STATE_VA),
        "mov r0, r10", "mov r1, r9", "mov r2, r8", f"bl #{DRAW_VA:#x}",
        "mov r0, r10", *S.mm("r1", ERASE_BYTES), *S.mm("r12", DCACHE_CLEAN), "blx r12",
        "mov r0, r11", "mov r1, r9", "mov r2, r8", f"bl #{DRAW_VA:#x}",
        "mov r0, r11", *S.mm("r1", ERASE_BYTES), *S.mm("r12", DCACHE_CLEAN), "blx r12",
        "ldr r0, [r6, #%d]" % V2.S_DRAWS, "adds r0, #1", "str r0, [r6, #%d]" % V2.S_DRAWS,
        "rd_done:", "pop {r0-r11, pc}",
    ]
    return S.fix_external_bls(S.assemble(src, REDRAW_VA, "redraw_v42"),
                              REDRAW_VA, [DRAW_VA, DRAW_VA])


def _sync_vas() -> None:
    V41._sync_vas()
    V41.STATE_MAGIC = STATE_MAGIC
    V41.SW30_MASK = SW30_MASK
    V2.STATE_MAGIC = STATE_MAGIC
    V34.STATE_MAGIC = STATE_MAGIC
    V35.STATE_MAGIC = STATE_MAGIC
    V40.STATE_MAGIC = STATE_MAGIC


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

    widths, font_bytes, data_sec, sym, n_glyphs = V41.build_v41_strings_and_font()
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
        ("draw_v41", V41.build_draw_v41(sym), DRAW_OFF, DRAW_MAX),
        ("redraw_v42", build_redraw_v42(), REDRAW_OFF, REDRAW_MAX),
        ("erase", V31.build_erase_v31(), ERASE_OFF, ERASE_MAX),
        ("vid_apply", V2.build_vid_apply(sym), VID_APPLY_OFF, VID_APPLY_MAX),
        ("live_tramp", V2.build_lut_tramp(LIVE_TRAMP_VA, "lt"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V2.build_lut_tramp(STILL_TRAMP_VA, "st"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub", V2.build_lut_stub(sym), LUT_STUB_OFF, LUT_STUB_MAX),
        ("key_stub", V41.build_key_stub_v41(), KEY_STUB_OFF, KEY_STUB_MAX),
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
    print(f"BUILT NOVA v4.2 ZH (0xFFFF Power + Dual-Buf In-Place): {OUT} ({PLUGIN_SIZE} B) sha256={sha}")


if __name__ == "__main__":
    main()
