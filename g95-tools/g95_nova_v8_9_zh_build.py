#!/usr/bin/env python3
"""G95 NOVA v8.9 — Fix osd_back() Buffer Selection (Zero-Flicker Overlays) + Revert Unstable Mode-4 Sensor Overwrite.

Fixes both issues reported on v8.8:
  1. Zero-Flicker Overlays (swap_v89):
     - Verified against GX80 NOVA hud.c line 65: osd_back() = ([s+0xe] == 1 ? bufB : bufA) = (r2 == 0 ? r10 : r11)!
     - v8.6-v8.8 had 'bne sw_b0' (drawing onto osd_front instead of osd_back!), causing overlays to flicker.
     - Fixed to 'beq sw_b0' WITH EGL_WAIT_CLIENT synchronization before drawing!
  2. Reverted Experimental Mode-4 Sensor Overwrite (vid_apply_v89):
     - Feeding 29.97p 4K-Photo drive_id 0x40000024 with 23.98p VD=4090 caused intermittent glitching during recording.
     - Cleanly reverted LVM[12]/TIMING_ROW_B23 back to stock while retaining clean, glitch-free Q23 Open Gate 4:3
       (3328x2496) & Cinema 4K (4096x2160) + 29:59 unlimited recording.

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

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v8_9_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
PLUGIN_LOAD = V88.PLUGIN_LOAD
HOLD_SCANS, SW30_MASK, MUTE_MASK = V88.HOLD_SCANS, V88.SW30_MASK, V88.MUTE_MASK

MENU_ON_VA = V88.MENU_ON_VA
Q23_ROW_VA, Q23_TAG_U32 = V88.Q23_ROW_VA, V88.Q23_TAG_U32
Q23_CLS_STOCK, Q23_ENG_STOCK = V88.Q23_CLS_STOCK, V88.Q23_ENG_STOCK
Q23_CLS_OG43, Q23_ENG_OG43 = V88.Q23_CLS_OG43, V88.Q23_ENG_OG43
Q23_CLS_C4K, Q23_ENG_C4K = V88.Q23_CLS_C4K, V88.Q23_ENG_C4K
AE_SELF_PTR, REC_STATE_VA, COL_REC_RED = V88.AE_SELF_PTR, V88.REC_STATE_VA, V88.COL_REC_RED
CAMINFO_NVRAM_VA, SHUTTER_BUF_VA = V88.CAMINFO_NVRAM_VA, V88.SHUTTER_BUF_VA
ACRE_TSK, DLY_TSK, CARD_PRESENT_FN = V88.ACRE_TSK, V88.DLY_TSK, V88.CARD_PRESENT_FN
TASK_PTR_ARR, THRD_MAGIC = V88.TASK_PTR_ARR, V88.THRD_MAGIC
MTX_STATE_VA, MTX_TABLE_A_VA, MTX_TABLE_B_VA = V88.MTX_STATE_VA, V88.MTX_TABLE_A_VA, V88.MTX_TABLE_B_VA
NIGHT_ORIG_VA, NIGHT_SAVED_VA = V88.NIGHT_ORIG_VA, V88.NIGHT_SAVED_VA
AE_ENTRY_VA, AE_FLASH1_VA, AE_FLASH2_VA = V88.AE_ENTRY_VA, V88.AE_FLASH1_VA, V88.AE_FLASH2_VA
PRESETS_VA, PRE_CAP_VA, PRE_SCROLL_VA, PRE_SEL_VA = (
    V88.PRESETS_VA, V88.PRE_CAP_VA, V88.PRE_SCROLL_VA, V88.PRE_SEL_VA)
MAX_PRESETS, CFG_BYTES, CFG_VER = V88.MAX_PRESETS, V88.CFG_BYTES, V88.CFG_VER
BG_CTSK_VA, BG_TASK_ID_VA, BG_SAVES_VA, BG_LAST_KEY_VA = (
    V88.BG_CTSK_VA, V88.BG_TASK_ID_VA, V88.BG_SAVES_VA, V88.BG_LAST_KEY_VA)
BG_CFG_GEN_VA, BG_SAVED_GEN_VA, BG_UI_REQ_GEN_VA, BG_UI_SEEN_GEN_VA = (
    V88.BG_CFG_GEN_VA, V88.BG_SAVED_GEN_VA, V88.BG_UI_REQ_GEN_VA, V88.BG_UI_SEEN_GEN_VA)
BG_SESSION_DIRTY_VA = V88.BG_SESSION_DIRTY_VA
BG_STACK_VA, BG_STACK_SIZE = V88.BG_STACK_VA, V88.BG_STACK_SIZE
WORK_LUT_VA, LUT2_TMP_VA, STOCK_BUF_VA = V88.WORK_LUT_VA, V88.LUT2_TMP_VA, V88.STOCK_BUF_VA
S_BG_TID, S_BG_TICKS, S_BG_SAVES = V88.S_BG_TID, V88.S_BG_TICKS, V88.S_BG_SAVES
KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = V88.KEY_SITE, V88.KEY_ORIG, V88.KEY_TARGET, V88.KEY_STATE
FUNNEL_SITE, FUNNEL_ORIG, FUNNEL_CONT, SCREEN_CTX, EGL_WAIT_CLIENT = (
    V88.FUNNEL_SITE, V88.FUNNEL_ORIG, V88.FUNNEL_CONT, V88.SCREEN_CTX, V88.EGL_WAIT_CLIENT)
LIVE_HOOK, LIVE_ORIG, LIVE_STALE = V88.LIVE_HOOK, V88.LIVE_ORIG, V88.LIVE_STALE
STILL_HOOK, STILL_ORIG, STILL_STALE, LUT_ORIG_RT = (
    V88.STILL_HOOK, V88.STILL_ORIG, V88.STILL_STALE, V88.LUT_ORIG_RT)
VIS_SITE, VIS_ORIG, VIS_APPLY, VIS_REAPPLY, LOCK13_ACQ, LOCK13_REL = (
    V88.VIS_SITE, V88.VIS_ORIG, V88.VIS_APPLY, V88.VIS_REAPPLY, V88.LOCK13_ACQ, V88.LOCK13_REL)
REC_LIMIT_SITE, REC_LIMIT_ORIG, REC_LIMIT_PATCH = (
    V88.REC_LIMIT_SITE, V88.REC_LIMIT_ORIG, V88.REC_LIMIT_PATCH)
FS_PARSE, FS_OPEN, FS_READ, FS_WRITE, FS_CLOSE, FS_FLUSH, DCACHE_CLEAN = (
    V88.FS_PARSE, V88.FS_OPEN, V88.FS_READ, V88.FS_WRITE, V88.FS_CLOSE, V88.FS_FLUSH, V88.DCACHE_CLEAN)
LOWBUF, GUARD_VA, STATE_VA = V88.LOWBUF, V88.GUARD_VA, V88.STATE_VA
STATE_MAGIC = 0x4E563839                                          # 'NV89'
CFG_MAGIC, CFG_XOR, STATE_BYTES, PATH_LUTS = V88.CFG_MAGIC, V88.CFG_XOR, V88.STATE_BYTES, V88.PATH_LUTS
S_TRIG, S_HOLD, S_REPLAY, S_REPLAY_KEY, S_PREV_RAW, S_VIS_HITS, S_HOME_ROW = (
    V88.S_TRIG, V88.S_HOLD, V88.S_REPLAY, V88.S_REPLAY_KEY, V88.S_PREV_RAW,
    V88.S_VIS_HITS, V88.S_HOME_ROW)
S_PRE_RET_B, S_TEST_STEP_B, S_TEST_TAKEN_B, S_EXT_LUTS_B = (
    V88.S_PRE_RET_B, V88.S_TEST_STEP_B, V88.S_TEST_TAKEN_B, V88.S_EXT_LUTS_B)
S_LUT2_FILM_B, S_LUT2_STR_B, S_PICK_TGT_B, S_OVL_GUIDE_B, S_OVL_SAFE_B = (
    V88.S_LUT2_FILM_B, V88.S_LUT2_STR_B, V88.S_PICK_TGT_B, V88.S_OVL_GUIDE_B, V88.S_OVL_SAFE_B)
S_NIGHT_LVL_B, S_AE_MINSS_B, S_AE_ISO_B, S_OVL_REC_B, S_VID_MODE_B = (
    V88.S_NIGHT_LVL_B, V88.S_AE_MINSS_B, V88.S_AE_ISO_B, V88.S_OVL_REC_B, V88.S_VID_MODE_B)

INST_OFF, INST_MAX = V88.INST_OFF, V88.INST_MAX
FS_WRITE_OFF, FS_WRITE_MAX = V88.FS_WRITE_OFF, V88.FS_WRITE_MAX
CFG_READ_OFF, CFG_READ_MAX = V88.CFG_READ_OFF, V88.CFG_READ_MAX
SYNC_OFF, SYNC_MAX = V88.SYNC_OFF, V88.SYNC_MAX
HELPER_OFF, HELPER_MAX = V88.HELPER_OFF, V88.HELPER_MAX
PATHS_OFF, PATHS_MAX = V88.PATHS_OFF, V88.PATHS_MAX
TRAMP_OFF, TRAMP_MAX = V88.TRAMP_OFF, V88.TRAMP_MAX
SWAP_OFF, SWAP_MAX = V88.SWAP_OFF, V88.SWAP_MAX
TEXT_OFF, TEXT_MAX = V88.TEXT_OFF, V88.TEXT_MAX
TOGGLE_OFF, TOGGLE_MAX = V88.TOGGLE_OFF, V88.TOGGLE_MAX
FMT_U32_OFF, FMT_U32_MAX = V88.FMT_U32_OFF, V88.FMT_U32_MAX
DRAW_OFF, DRAW_MAX = V88.DRAW_OFF, V88.DRAW_MAX
BG_TASK_OFF, BG_TASK_MAX = V88.BG_TASK_OFF, V88.BG_TASK_MAX
REDRAW_OFF, REDRAW_MAX = V88.REDRAW_OFF, V88.REDRAW_MAX
ERASE_OFF, ERASE_MAX = V88.ERASE_OFF, V88.ERASE_MAX
VID_APPLY_OFF, VID_APPLY_MAX = V88.VID_APPLY_OFF, V88.VID_APPLY_MAX
AE_NIGHT_OFF, AE_NIGHT_MAX = V88.AE_NIGHT_OFF, V88.AE_NIGHT_MAX
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = V88.LIVE_TRAMP_OFF, V88.LIVE_TRAMP_MAX
STILL_TRAMP_OFF, STILL_TRAMP_MAX = V88.STILL_TRAMP_OFF, V88.STILL_TRAMP_MAX
LUT_STUB_OFF, LUT_STUB_MAX = V88.LUT_STUB_OFF, V88.LUT_STUB_MAX
KEY_STUB_OFF, KEY_STUB_MAX = V88.KEY_STUB_OFF, V88.KEY_STUB_MAX
VIS_HOOK_OFF, VIS_HOOK_MAX = V88.VIS_HOOK_OFF, V88.VIS_HOOK_MAX
VIS_REAP_OFF, VIS_REAP_MAX = V88.VIS_REAP_OFF, V88.VIS_REAP_MAX
LUT_READ_OFF, LUT_READ_MAX = V88.LUT_READ_OFF, V88.LUT_READ_MAX
WIDTH_OFF, WIDTH_MAX = V88.WIDTH_OFF, V88.WIDTH_MAX
DATA_OFF, DATA_MAX = V88.DATA_OFF, V88.DATA_MAX
FONT_OFF, FONT_MAX = V88.FONT_OFF, V88.FONT_MAX
ID_LUT_OFF = V88.ID_LUT_OFF
TABLE_BYTES, FILM_COUNT, FILMS_OFF, PLUGIN_SIZE, SECTION_BYTES = (
    V88.TABLE_BYTES, V88.FILM_COUNT, V88.FILMS_OFF, V88.PLUGIN_SIZE, V88.SECTION_BYTES)

INST_VA, FS_WRITE_VA, CFG_READ_VA, SYNC_VA = V88.INST_VA, V88.FS_WRITE_VA, V88.CFG_READ_VA, V88.SYNC_VA
HELPER_VA, PATH_LOG_VA, PATH_CFG_VA, PATH_LUTS_VA = (
    V88.HELPER_VA, V88.PATH_LOG_VA, V88.PATH_CFG_VA, V88.PATH_LUTS_VA)
TRAMP_VA, SWAP_VA, TEXT_VA, TOGGLE_VA, FMT_U32_VA = (
    V88.TRAMP_VA, V88.SWAP_VA, V88.TEXT_VA, V88.TOGGLE_VA, V88.FMT_U32_VA)
DRAW_VA, BG_TASK_VA, REDRAW_VA, ERASE_VA = V88.DRAW_VA, V88.BG_TASK_VA, V88.REDRAW_VA, V88.ERASE_VA
VID_APPLY_VA, AE_NIGHT_VA = V88.VID_APPLY_VA, V88.AE_NIGHT_VA
LIVE_TRAMP_VA, STILL_TRAMP_VA, LUT_STUB_VA, KEY_STUB_VA = (
    V88.LIVE_TRAMP_VA, V88.STILL_TRAMP_VA, V88.LUT_STUB_VA, V88.KEY_STUB_VA)
VIS_HOOK_VA, VIS_REAP_VA, LUT_READ_VA = V88.VIS_HOOK_VA, V88.VIS_REAP_VA, V88.LUT_READ_VA
WIDTH_VA, DATA_VA, FONT_VA, ID_LUT_VA, FILMS_VA = (
    V88.WIDTH_VA, V88.DATA_VA, V88.FONT_VA, V88.ID_LUT_VA, V88.FILMS_VA)
VIEW_W, VIEW_H, PANEL_STRIDE, ERASE_BYTES, FTR_TXT_Y = (
    V88.VIEW_W, V88.VIEW_H, V88.PANEL_STRIDE, V88.ERASE_BYTES, V88.FTR_TXT_Y)


def build_swap_v89() -> bytes:
    """v8.9 Swap Hook: fixes osd_back() = ([s+0xe] == 1 ? bufB : bufA) WITH EGL_WAIT_CLIENT -> zero flicker!"""
    src_text = inspect.getsource(V85.build_swap_v85)
    src_text = src_text.replace(
        '"ldrh r2, [r7, #0x0e]", "cmp r2, #0", "beq sw_b0", "mov r8, r11", "b sw_b1",',
        'f"bl #{EGL_WAIT_CLIENT:#x}",\n'
        '        "ldrh r2, [r7, #0x0e]", "cmp r2, #0", "beq sw_b0", "mov r8, r11", "b sw_b1",'
    ).replace(
        'return S.fix_external_bls(S.assemble(src, SWAP_VA, "swap_v85"), SWAP_VA, [EGL_WAIT_CLIENT])',
        'return S.fix_external_bls(S.assemble(src, SWAP_VA, "swap_v89"), SWAP_VA, [EGL_WAIT_CLIENT, EGL_WAIT_CLIENT])'
    )
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_swap_v85"]()


def _sync_vas() -> None:
    V88._sync_vas()
    for name in ("INST_VA", "FS_WRITE_VA", "CFG_READ_VA", "SYNC_VA", "HELPER_VA",
                 "PATH_LOG_VA", "PATH_CFG_VA", "PATH_LUTS_VA", "TRAMP_VA", "SWAP_VA", "TEXT_VA",
                 "TOGGLE_VA", "FMT_U32_VA", "DRAW_VA", "BG_TASK_VA", "REDRAW_VA", "ERASE_VA",
                 "VID_APPLY_VA", "AE_NIGHT_VA", "LIVE_TRAMP_VA", "STILL_TRAMP_VA", "LUT_STUB_VA",
                 "KEY_STUB_VA", "VIS_HOOK_VA", "VIS_REAP_VA", "LUT_READ_VA", "WIDTH_VA", "DATA_VA",
                 "FONT_VA", "ID_LUT_VA", "FILMS_VA", "WORK_LUT_VA", "STOCK_BUF_VA", "PLUGIN_SIZE",
                 "STATE_MAGIC", "STATE_BYTES", "CFG_MAGIC", "SW30_MASK", "DATA_MAX", "FONT_MAX",
                 "S_OVL_REC_B", "S_VID_MODE_B", "BG_SESSION_DIRTY_VA"):
        for mod in (V2, V3, V31, V34, V35, V40, V41, V42, V50, V60, V61, V70, V73, V80, V81, V82, V83, V84, V85, V86, V87, V88):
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

    str_src = inspect.getsource(V81.build_v81_strings_and_font)
    str_src = str_src.replace('"about_v": "NOVA V8.1"', '"about_v": "NOVA V8.9"')
    str_src = str_src.replace('"ht4_0": "NOVA V8.1"', '"ht4_0": "NOVA V8.9"')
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
        ("cfg_read_v89", V73.build_cfg_read_v73(), CFG_READ_OFF, CFG_READ_MAX),
        ("sync_v40", V40.build_sync_v40(), SYNC_OFF, SYNC_MAX),
        ("helper", V2.build_helper(), HELPER_OFF, HELPER_MAX),
        ("tramp", V2.build_tramp(), TRAMP_OFF, TRAMP_MAX),
        ("swap_v89", build_swap_v89(), SWAP_OFF, SWAP_MAX),
        ("text_aa_v73", V73.build_text_aa_v73(), TEXT_OFF, TEXT_MAX),
        ("toggle", V31.build_toggle_pill_30(), TOGGLE_OFF, TOGGLE_MAX),
        ("fmt_u32_v81", V81.build_fmt_u32_v81(sym), FMT_U32_OFF, FMT_U32_MAX),
        ("draw_v83", V83.build_draw_v83(sym), DRAW_OFF, DRAW_MAX),
        ("bg_task_v82", V82.build_bg_task_v82(), BG_TASK_OFF, BG_TASK_MAX),
        ("redraw_v42", V42.build_redraw_v42(), REDRAW_OFF, REDRAW_MAX),
        ("erase", V31.build_erase_v31(), ERASE_OFF, ERASE_MAX),
        ("vid_apply_v86", V86.build_vid_apply_v86(), VID_APPLY_OFF, VID_APPLY_MAX),
        ("ae_night_v84", V84.build_ae_night_apply_v84(sym), AE_NIGHT_OFF, AE_NIGHT_MAX),
        ("live_tramp", V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt89"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st89"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub_v70", V70.build_lut_stub_v70(sym), LUT_STUB_OFF, LUT_STUB_MAX),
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
    with open(OUT, "wb") as f:
        f.write(img)

    sha = hashlib.sha256(img).hexdigest()
    meta = {"version": "v8.9-zh", "path": OUT, "size": len(img), "sha256": sha, "glyphs": n_glyphs, "budget": budget}
    with open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2, ensure_ascii=False)
    print(f"BUILT NOVA v8.9 ZH (osd_back Zero-Flicker Overlays + Clean Glitch-Free Video): "
          f"{OUT} ({len(img)} B) glyphs={n_glyphs} sha256={sha}")


if __name__ == "__main__":
    main()
