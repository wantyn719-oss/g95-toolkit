#!/usr/bin/env python3
"""G95 NOVA v13.7-zh — Clean Photo Style Boosted Test (0x06393CD0 BANNED!) + GYP1 v3 Signed 3-Axis Gyro (~18.3 s).

Strictly non-overwriting over v13.6-zh (`0b8d163c`), v13.5-zh (`189d121e`), and locked v13.1-zh (`482445da`, Rule 13).
Built straight from proven v13.6-zh hardware evidence:
  - `[0x06393CD0] |= 0x40` PROVEN to cause dark live view + neon green still JPGs (stuck at `0x0040`) -> PERMANENTLY REMOVED!
  - `DUAL 2` hardware proved `ptr58 + 0x434 / 0x438` holds real smooth signed ~91 Hz gyroscope waveforms
    (`[-4032, +3576]` and `[-8494, +5802]`), plus `+0x440/+0x444/+0x448` and `+0x494/+0x498/+0x49C`!

Changes vs v13.6-zh:
  1. `film_apply_v137`: removes `[0x06393CD0] |= 0x40` permanently (clean live view + clean JPG!), keeps `PS_FAM[0..4]`
     ONLY, keeps boosted `浓暖日落` (`HSL 4`: red/orange +55%/+18, blue/cyan -50%/-18) to prove definitively whether
     `PS_FAM[0]` refreshes naturally on still shots without `0x06393CD0`! Keeps `DB2M` lazy-init `DBG1 v3`.
  2. `gyro_tick_v137` (`GYP1 v3`): replaces Phase-2 `(f0_last, f1_last, rt874)` with true signed
     `(rt434[0..2], rt440[0..2], p494[0..2])` across `16` full + `1,650` compact 40 B samples (~18.3 s @ ~91 Hz!),
     same `40 B` record size, ready to export straight to Gyroflow `.gcsv`!
     (`BIS_SNAP` removed; lower pad leaves `5,056 B` untouched `0xFF` guard below `FONT_VA = 0x847B5800`!)
  3. Version label `NOVA V13.7` (zero new glyphs); `STATE_MAGIC = b"N13L"`.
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
import g95_lut_selector_build as S                                # noqa: E402
import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v3_zh_build as V3                                 # noqa: E402
import g95_nova_v8_2_zh_build as V82                              # noqa: E402
import g95_nova_v12_0_zh_build as V120                            # noqa: E402
import g95_nova_v12_3_zh_build as V123                            # noqa: E402
import g95_nova_v13_0_zh_build as V130                            # noqa: E402
import g95_nova_v13_0_2_zh_build as V1302                         # noqa: E402
import g95_nova_v13_1_zh_build as V131                            # noqa: E402
import g95_nova_v13_2_zh_build as V132                            # noqa: E402
import g95_nova_v13_3_zh_build as V133                            # noqa: E402
import g95_nova_v13_4_zh_build as V134                            # noqa: E402
import g95_nova_v13_5_zh_build as V135                            # noqa: E402
import g95_nova_v13_6_zh_build as V136                            # noqa: E402
from g95_nova_v13_6_zh_build import *                             # noqa: F401,F403,E402

OUT_DIR  = os.path.join(BASE, "artifacts/plugins/nova_v13_7_zh")
OUT      = os.path.join(OUT_DIR, "G95LDR.BIN")
OUT_FONT = os.path.join(OUT_DIR, "G95FONT.BIN")

STATE_MAGIC = int.from_bytes(b"N13L", "little")
DBG_VER     = 3

# Keep boosted HSL preset 4 (浓暖日落) WITHOUT [0x06393CD0]|=0x40!
HSL_PRESETS = list(V136.HSL_PRESETS)

# GYP1 v3: 16 full (432 B) + 1,650 compact (40 B signed rt434/rt440/p494) = 72,976 B (~18.3 s @ ~91 Hz!)
GYRO_VER       = 3
GYRO_FULL_MAX  = 16
GYRO_CMP_MAX   = 1650
GYRO_TOTAL_MAX = GYRO_HDR_SZ + GYRO_FULL_MAX * GYRO_FULL_SZ + GYRO_CMP_MAX * GYRO_CMP_SZ  # 72,976 B
GYRO_CLR_BYTES = 0x11E00                                          # 73,216 B -> ends 0x847B3F00
assert GYRO_TOTAL_MAX <= GYRO_CLR_BYTES

# Lower-pad DBG1 v3 (with DB2M lazy-init!)
DB_STAGE_VA = GYRO_BUF_VA + GYRO_CLR_BYTES + 0x100                # 0x847B4000..0x847B4400
DBG_BSS_VA  = DB_STAGE_VA + DBG_TOTAL_SZ                          # 0x847B4400..0x847B4440
DBG_PAD_END = DBG_BSS_VA + 0x40                                   # 0x847B4440 (5,056 B guard below FONT_VA 0x847B5800!)

# Reserve starts cleanly at V134.RESERVE_OFF (no BIS dump code needed!)
RESERVE_OFF = V134.RESERVE_OFF                                    # 0xD538
RESERVE_MAX = FILMS_OFF - RESERVE_OFF                             # 6,456 B free!

V137_STRINGS: dict[str, str] = {
    **V136.V136_STRINGS,
    "about_v": "NOVA V13.7",
    "ht4_0":   "NOVA V13.7",
}
V136_STRINGS = V137_STRINGS
V135_STRINGS = V137_STRINGS
V134_STRINGS = V137_STRINGS
V133_STRINGS = V137_STRINGS
V132_STRINGS = V137_STRINGS
V130_STRINGS = V137_STRINGS
V120_STRINGS = V137_STRINGS

FONT_SLOT_BYTES = FONT_VA = FONT_TAG_VA = FONT_BYTES = FONT_NGLYPHS = FONT_GLYPHS_OFF = FONT_CRC32 = FONT_FILE_BYTES = 0


def _exec_with_v137(fn):
    src_text = inspect.getsource(fn)
    ns = dict(globals())
    exec(src_text, ns)
    return ns[fn.__name__]


def build_film_apply_v137() -> bytes:
    """`film_apply_v136` with BANNED `[0x06393CD0] |= 0x40` PERMANENTLY REMOVED! (Clean live + still!)"""
    src = inspect.getsource(V134.build_film_apply_v134)
    old_pre = (
        '        # ---- PART 0: One-time pre-edit live RAM snapshot into DBG_BSS_VA ----\n'
        '        *S.mm("r0", DBG_BSS_VA),'
    )
    new_pre = (
        '        *S.mm("r0", FONT_TAG_VA), "ldr r0, [r0]", *S.mm("r1", FONT_TAG_MAGIC), "cmp r0, r1", "bne fa_snap_done",\n'
        '        *S.mm("r0", DBG_BSS_VA),\n'
        '        "ldr r1, [r0, #%d]" % DB_INIT_OFF, *S.mm("r2", DB_INIT_MAGIC), "cmp r1, r2", "beq fa_db_ok",\n'
        '        "movs r1, #0", "movs r3, #16", "mov r4, r0",\n'
        '        "fa_zb:", "str r1, [r4], #4", "subs r3, #1", "bne fa_zb",\n'
        '        "str r2, [r0, #%d]" % DB_INIT_OFF,\n'
        '        "fa_db_ok:",'
    )
    old_post = (
        '        # Record dirty_post & arm debounced A:\\G95DBG.BIN dump\n'
        '        *S.mm("r0", DBG_BSS_VA),'
    )
    new_post = (
        '        *S.mm("r0", FONT_TAG_VA), "ldr r0, [r0]", *S.mm("r1", FONT_TAG_MAGIC), "cmp r0, r1", "bne fa_done_ret",\n'
        '        *S.mm("r0", DBG_BSS_VA),'
    )
    old_ret = '        "add sp, #0x24", "pop {r0-r11, pc}",'
    new_ret = '        "fa_done_ret:",\n        "add sp, #0x24", "pop {r0-r11, pc}",'
    assert old_pre in src and old_post in src and old_ret in src
    assert "orr r1, r1, #0x40" not in src, "PS_DIRTY_SET |= 0x40 MUST NOT appear!"
    src = src.replace(old_pre, new_pre, 1).replace(old_post, new_post, 1).replace(old_ret, new_ret, 1)
    ns = dict(globals())
    exec(src, ns)
    return ns["build_film_apply_v134"]()


def build_gyro_tick_v137() -> bytes:
    """GYP1 v3: Phase 2 stores REAL signed `(rt434[0..2], rt440[0..2], p494[0..2])` across 1,650 samples (~18.3 s)!"""
    gsrc = inspect.getsource(V132.build_gyro_tick_v132)
    gsrc = gsrc.replace(
        '"str r0, [r4, #%d]" % GB_LAST_ERR,',
        '"str r0, [r4, #%d]" % GB_LAST_ERR,\n        "str r0, [r4, #%d]" % GB_RAW_PTR58,\n        "str r0, [r4, #%d]" % GB_RAW_PTR5C,', 1)
    gsrc = gsrc.replace(
        '"ldr r0, [r4, #%d]" % GB_FULL_N,\n        "cmp r0, #10", "bhs gt_to_wait",',
        '"ldr r0, [r4, #%d]" % GB_SEQ,\n        "cmp r0, #%d" % GYRO_MIN_FULL_TICKS, "bhs gt_to_wait",', 1)
    gsrc = gsrc.replace(
        '"ldr r7, [r0, #0x58]",                                    # r7 = bis_ptr (0 if invalid)',
        '"ldr r7, [r0, #0x58]", "str r7, [sp, #0x38]",\n'
        '        "ldr r1, [r4, #%d]" % GB_RAW_PTR58, "cmp r1, #0", "bne gt_rp58_ok", "str r7, [r4, #%d]" % GB_RAW_PTR58, "gt_rp58_ok:",\n'
        '        "ldr r1, [r0, #0x5C]", "ldr r2, [r4, #%d]" % GB_RAW_PTR5C, "cmp r2, #0", "bne gt_rp5c_ok", "str r1, [r4, #%d]" % GB_RAW_PTR5C, "gt_rp5c_ok:",', 1)
    gsrc = gsrc.replace(
        '*S.mm("r0", 0x80000000), "cmp r7, r0", "blo gt_bad_ptr",',
        '*S.mm("r0", BIS_HEAP_LO), "cmp r7, r0", "blo gt_bad_ptr",\n'
        '        *S.mm("r0", BIS_HEAP_HI), "cmp r7, r0", "blo gt_ptr_ok",\n'
        '        *S.mm("r0", 0x80000000), "cmp r7, r0", "blo gt_bad_ptr",', 1)
    gsrc = gsrc.replace(
        '"str r7, [r10, #0x08]",                                   # bis_ptr (0 if invalid)',
        '"ldr r0, [sp, #0x38]", "str r0, [r10, #0x08]",', 1)
    # Replace Phase-2 payload with signed (rt434[0..2], rt440[0..2], p494[0..2])!
    old_p2 = (
        '        # fifo0 newest sample per axis: [ptr+0x730], [ptr+0x770], [ptr+0x7B0]\n'
        '        "movw r0, #0x730", "ldr r0, [r7, r0]", "str r0, [r10, #0x04]",\n'
        '        "movw r0, #0x770", "ldr r0, [r7, r0]", "str r0, [r10, #0x08]",\n'
        '        "movw r0, #0x7b0", "ldr r0, [r7, r0]", "str r0, [r10, #0x0C]",\n'
        '        # fifo1 newest sample per axis: [ptr+0x7F0], [ptr+0x830], [ptr+0x870]\n'
        '        "movw r0, #0x7f0", "ldr r0, [r7, r0]", "str r0, [r10, #0x10]",\n'
        '        "movw r0, #0x830", "ldr r0, [r7, r0]", "str r0, [r10, #0x14]",\n'
        '        "movw r0, #0x870", "ldr r0, [r7, r0]", "str r0, [r10, #0x18]",\n'
        '        # rt874[0..2]\n'
        '        "movw r0, #0x874", "ldr r0, [r7, r0]", "str r0, [r10, #0x1C]",\n'
        '        "movw r0, #0x878", "ldr r0, [r7, r0]", "str r0, [r10, #0x20]",\n'
        '        "movw r0, #0x87c", "ldr r0, [r7, r0]", "str r0, [r10, #0x24]",'
    )
    new_p2 = (
        '        # GYP1 v3: rt434[0..2] (Pitch/Yaw gyro), rt440[0..2] (Z/Roll cand), p494[0..2] (3-axis vec)\n'
        '        "movw r0, #0x434", "ldr r0, [r7, r0]", "str r0, [r10, #0x04]",\n'
        '        "movw r0, #0x438", "ldr r0, [r7, r0]", "str r0, [r10, #0x08]",\n'
        '        "movw r0, #0x43c", "ldr r0, [r7, r0]", "str r0, [r10, #0x0C]",\n'
        '        "movw r0, #0x440", "ldr r0, [r7, r0]", "str r0, [r10, #0x10]",\n'
        '        "movw r0, #0x444", "ldr r0, [r7, r0]", "str r0, [r10, #0x14]",\n'
        '        "movw r0, #0x448", "ldr r0, [r7, r0]", "str r0, [r10, #0x18]",\n'
        '        "movw r0, #0x494", "ldr r0, [r7, r0]", "str r0, [r10, #0x1C]",\n'
        '        "movw r0, #0x498", "ldr r0, [r7, r0]", "str r0, [r10, #0x20]",\n'
        '        "movw r0, #0x49c", "ldr r0, [r7, r0]", "str r0, [r10, #0x24]",'
    )
    assert old_p2 in gsrc
    gsrc = gsrc.replace(old_p2, new_p2, 1)
    gsrc = gsrc.replace(
        '"movs r0, #0", "str r0, [r5, #0x38]", "str r0, [r5, #0x3C]",',
        '"ldr r0, [r4, #%d]" % GB_RAW_PTR58, "str r0, [r5, #0x38]",\n        "ldr r0, [r4, #%d]" % GB_RAW_PTR5C, "str r0, [r5, #0x3C]",', 1)
    ns = dict(globals())
    exec(gsrc, ns)
    return ns["build_gyro_tick_v132"]()


def main() -> None:
    global FONT_SLOT_BYTES, FONT_VA, FONT_TAG_VA, FONT_BYTES, FONT_NGLYPHS
    global FONT_GLYPHS_OFF, FONT_CRC32, FONT_FILE_BYTES
    os.makedirs(OUT_DIR, exist_ok=True)
    A.selftest()

    for mod in (V2, V3, V120, V123, V130, V1302, V131, V132, V133, V134, V135, V136):
        for name in ("DATA_OFF", "DATA_MAX", "DATA_VA", "RESERVE_OFF", "RESERVE_MAX"):
            if hasattr(mod, name):
                setattr(mod, name, globals()[name])

    widths_padded, glyph_bitmaps, data_sec, sym, n_glyphs, seen, rs, n_slots, glyphs_off = _exec_with_v137(V133.build_v133_strings_and_font)()
    font_file, font_payload, glyphs_off_chk, crc = V131.build_font_file_v2(widths_padded, glyph_bitmaps, n_slots)
    assert glyphs_off_chk == glyphs_off
    FONT_SLOT_BYTES, FONT_VA, FONT_TAG_VA = V131.compute_font_layout_v2(len(font_payload))
    FONT_BYTES, FONT_NGLYPHS, FONT_GLYPHS_OFF = len(font_payload), n_slots, glyphs_off
    FONT_CRC32, FONT_FILE_BYTES = crc, len(font_file)
    assert DBG_PAD_END <= FONT_VA - 0x500

    for _k in ("FONT_SLOT_BYTES", "FONT_VA", "FONT_TAG_VA", "FONT_BYTES", "FONT_NGLYPHS",
               "FONT_GLYPHS_OFF", "FONT_CRC32", "FONT_FILE_BYTES", "DATA_OFF", "DATA_MAX", "DATA_VA"):
        for mod in (V131, V132, V133, V134, V135, V136):
            setattr(mod, _k, globals()[_k])
    _exec_with_v137(V131._sync_vas)()

    _prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    fam_rom, desc_rom, uniq_recs = V133._extract_ps_tables()
    V133.HSL_PRESETS = HSL_PRESETS
    film_tab, max_ys, _ = V134._build_film_tables_v134(_prog, uniq_recs)

    def px_w(txt: str) -> int:
        return sum(widths_padded[seen[ch]] for ch in txt)
    max_card_px, max_card_k = 0, ""
    for k, v in rs.items():
        if k.startswith(("hh", "hf", "hv", "ho", "he", "ht", "hft", "f24_", "vm5h")) and k[-2:] in ("_0", "_1", "_2"):
            w = px_w(v)
            if w > max_card_px:
                max_card_px, max_card_k = w, f"{k}={v!r}"
            assert w <= 240

    new_key   = struct.unpack("<I", S.assemble([f"bl #{KEY_STUB_VA:#x}"],     KEY_SITE,      "k"))[0]
    new_fb    = struct.unpack("<I", S.assemble([f"b.w #{TRAMP_VA:#x}"],       FUNNEL_SITE,   "f"))[0]
    new_live  = struct.unpack("<I", S.assemble([f"bl #{LIVE_TRAMP_VA:#x}"],   LIVE_HOOK,     "l"))[0]
    new_still = struct.unpack("<I", S.assemble([f"b.w #{STILL_TRAMP_VA:#x}"], STILL_HOOK,    "s"))[0]
    new_vis   = struct.unpack("<I", S.assemble([f"bl #{VIS_HOOK_VA:#x}"],     VIS_SITE,      "v"))[0]
    new_touch = struct.unpack("<I", S.assemble([f"bl #{TOUCH_HOOK_VA:#x}"],   TOUCH_SITE,    "t"))[0]
    new_sscan = struct.unpack("<I", S.assemble([f"bl #{SSCAN_HOOK_VA:#x}"],   SSCAN_SITE,    "ss"))[0]
    new_fw4k  = struct.unpack("<I", S.assemble([f"bl #{FW4K_HOOK_VA:#x}"],    FW4K_SITE,     "fw"))[0]
    new_nat1  = struct.unpack("<I", S.assemble([f"bl #{NAT_VIS_HOOK_VA:#x}"], NAT_VIS1_SITE, "nv1"))[0]
    new_nat2  = struct.unpack("<I", S.assemble([f"bl #{NAT_VIS_HOOK_VA:#x}"], NAT_VIS2_SITE, "nv2"))[0]

    V130.build_livend_poll_v130 = V1302.build_livend_poll_v1302
    build_inst     = _exec_with_v137(V133.build_installer_v133)
    build_draw     = _exec_with_v137(V133.build_draw_v133)
    build_key      = _exec_with_v137(V133.build_key_stub_v133)
    build_dbg      = _exec_with_v137(V136.build_dbg_dump_v136)
    build_bg       = _exec_with_v137(V134.build_bg_task_v134)
    build_sync     = _exec_with_v137(V120.build_sync_v120)
    build_vid_app  = _exec_with_v137(V123.build_vid_apply_v123)
    build_fw4k     = _exec_with_v137(V123.build_fw4k_hook_v123)
    build_sscan    = _exec_with_v137(V120.build_sscan_hook_v120)
    build_nat_vis  = _exec_with_v137(V120.build_nat_vis_hook_v120)
    build_idgen    = _exec_with_v137(V120.build_idgen_v120)
    build_lut_read = _exec_with_v137(V120.build_lut_pack_read_v120)
    build_font_uh  = _exec_with_v137(V120.build_font_unhook_v120)
    build_font_rd  = _exec_with_v137(V131.build_font_read_v131)
    build_font_blk = lambda: build_font_rd().ljust(UNHOOK_OFF_IN_BLOCK, b"\x00") + build_font_uh()
    build_ta_tramp = _exec_with_v137(V131.build_text_aa_tramp_v131)
    build_ta_v131  = _exec_with_v137(V131.build_text_aa_v131)
    build_bg_tramp = _exec_with_v137(V132.build_bg_task_tramp_v132)

    parts = [
        ("installer_v137",    build_inst(new_key, new_fb, new_live, new_still, new_vis, new_touch, new_sscan, new_fw4k, new_nat1, new_nat2), INST_OFF, INST_MAX),
        ("fs_write",          V2.build_fs_write(),                 FS_WRITE_OFF,    FS_WRITE_MAX),
        ("cfg_read_v130",     V73.build_cfg_read_v73(),            CFG_READ_OFF,    CFG_READ_MAX),
        ("sync_v130",         build_sync(),                        SYNC_OFF,        SYNC_MAX),
        ("helper",            V2.build_helper(),                   HELPER_OFF,      HELPER_MAX),
        ("tramp",             V2.build_tramp(),                    TRAMP_OFF,       TRAMP_MAX),
        ("swap_v96",          V96.build_swap_v96(),                SWAP_OFF,        SWAP_MAX),
        ("text_aa_tramp",     build_ta_tramp(),                    TEXT_OFF,        TEXT_MAX),
        ("toggle",            V31.build_toggle_pill_30(),          TOGGLE_OFF,      TOGGLE_MAX),
        ("fmt_u32_v81",       V81.build_fmt_u32_v81(sym),          FMT_U32_OFF,     FMT_U32_MAX),
        ("draw_v137",         build_draw(sym),                     DRAW_OFF,        DRAW_MAX),
        ("bg_task_tramp",     build_bg_tramp(),                    BG_TASK_OFF,     BG_TASK_MAX),
        ("redraw_v42",        V42.build_redraw_v42(),              REDRAW_OFF,      REDRAW_MAX),
        ("erase",             V31.build_erase_v31(),               ERASE_OFF,       ERASE_MAX),
        ("vid_apply_v130",    build_vid_app(),                     VID_APPLY_OFF,   VID_APPLY_MAX),
        ("touch_hook_v96",    V96.build_touch_hook_v96(),          TOUCH_HOOK_OFF,  TOUCH_HOOK_MAX),
        ("sscan_hook_v130",   build_sscan(sym),                    SSCAN_HOOK_OFF,  SSCAN_HOOK_MAX),
        ("fw4k_hook_v130",    build_fw4k(),                        FW4K_HOOK_OFF,   FW4K_HOOK_MAX),
        ("nat_vis_v130",      build_nat_vis(),                     NAT_VIS_OFF,     NAT_VIS_MAX),
        ("idgen_v130",        build_idgen(sym),                    IDGEN_OFF,       IDGEN_MAX),
        ("ae_night_v84",      V84.build_ae_night_apply_v84(sym),   AE_NIGHT_OFF,    AE_NIGHT_MAX),
        ("live_tramp",        V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt137"),  LIVE_TRAMP_OFF,  LIVE_TRAMP_MAX),
        ("still_tramp",       V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st137"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub_v97",      V97.build_lut_stub_v97(sym),         LUT_STUB_OFF,    LUT_STUB_MAX),
        ("key_stub_v137",     build_key(sym),                      KEY_STUB_OFF,    KEY_STUB_MAX),
        ("vis_hook",          V35.build_vis_hook_v35(),            VIS_HOOK_OFF,    VIS_HOOK_MAX),
        ("vis_reap",          V41.build_vis_reapply_v41(),         VIS_REAP_OFF,    VIS_REAP_MAX),
        ("lut_read",          build_lut_read(sym),                 LUT_READ_OFF,    LUT_READ_MAX),
        ("widths_legacy_pad", b"",                                 WIDTH_OFF,       WIDTH_MAX),
        ("ps_fam_rom",        fam_rom,                             PS_FAM_ROM_OFF,  PS_FAM_PAD_BYTES),
        ("ps_desc_rom",       desc_rom,                            PS_DESC_ROM_OFF, PS_DESC_BYTES),
        ("ps_cbuf",           b"",                                 PS_CBUF_OFF,     PS_CBUF_BYTES),
        ("font_read_v131",    build_font_blk(),                    FONT_READ_OFF,   FONT_READ_MAX),
        ("livend_poll_v130",  V1302.build_livend_poll_v1302(),     LIVEND_OFF,      LIVEND_MAX),
        ("text_aa_v131",      build_ta_v131(FONT_VA, FONT_NGLYPHS, FONT_GLYPHS_OFF), TEXT_V131_OFF, TEXT_V131_MAX),
        ("bg_task_v137",      build_bg(),                          BG_V132_OFF,     BG_V132_MAX),
        ("gyro_tick_v137",    build_gyro_tick_v137(),              GYRO_TICK_OFF,   GYRO_TICK_MAX),
        ("data_v137",         data_sec,                            DATA_OFF,        DATA_MAX),
        ("film_apply_v137",   build_film_apply_v137(),             FILM_FN_OFF,     FILM_FN_MAX),
        ("film_tab_v137",     film_tab,                            FILM_TAB_OFF,    FILM_TAB_MAX),
        ("dbg_dump_v137",     build_dbg(),                         DBG_DUMP_OFF,    DBG_DUMP_MAX),
    ]

    img = bytearray(PLUGIN_SIZE)
    budget = {}
    over = [(n, len(c), m) for n, c, _, m in parts if len(c) > m]
    if over:
        raise AssertionError(f"Section overflow: {over}")
    for name, code, off, maxn in parts:
        if code:
            img[off:off + len(code)] = code
        budget[name] = {"off": hex(off), "len": len(code), "max": maxn, "free": maxn - len(code)}

    img[PATHS_OFF:PATHS_OFF + len(V110.V1.PATH_LOG)] = V110.V1.PATH_LOG
    img[PATHS_OFF + 0x18:PATHS_OFF + 0x18 + len(V110.V1.PATH_CFG)] = V110.V1.PATH_CFG
    img[PATHS_OFF + 0x30:PATHS_OFF + 0x30 + len(PATH_LUTS)] = PATH_LUTS
    img[PATH_FONT_VA - PLUGIN_LOAD:PATH_FONT_VA - PLUGIN_LOAD + len(PATH_FONT)] = PATH_FONT
    img[PATH_FONTLOG_VA - PLUGIN_LOAD:PATH_FONTLOG_VA - PLUGIN_LOAD + len(PATH_FONTLOG)] = PATH_FONTLOG
    img[GYRO_PATH_OFF:GYRO_PATH_OFF + len(PATH_GYRO)] = PATH_GYRO
    img[DBG_PATH_OFF:DBG_PATH_OFF + len(PATH_DBG)] = PATH_DBG
    assert not any(img[GYRO_BSS_OFF:GYRO_BSS_OFF + GYRO_BSS_MAX])
    assert not any(img[RESERVE_OFF:FILMS_OFF])

    recs = V110.LSEL.load_pack(V110.V1.NOVALUTS)
    for i, (_, idx, _) in enumerate(V110.ZH.FILMS_ZH):
        off = FILMS_OFF + i * TABLE_BYTES
        img[off:off + TABLE_BYTES] = V110.LSEL.pack_logical(recs[idx][2])

    struct.pack_into("<4sIIIIIII", img, 0, b"G95P", 0x00200001, PLUGIN_SIZE, 0x20, PLUGIN_LOAD, 0, 1, 1)
    struct.pack_into("<I", img, 0x14, zlib.crc32(img) & 0xFFFFFFFF)
    blob = bytes(img)
    sha = hashlib.sha256(blob).hexdigest()
    fsha = hashlib.sha256(font_file).hexdigest()
    open(OUT, "wb").write(blob)
    open(OUT_FONT, "wb").write(font_file)

    meta = {
        "version": "NOVA v13.7-zh", "path": OUT, "size": len(blob), "sha256": sha,
        "state_va": hex(STATE_VA), "state_magic": "N13L", "plugin_load": hex(PLUGIN_LOAD),
        "font": {
            "version": FONT_V2_VER, "path": OUT_FONT, "size": len(font_file), "sha256": fsha,
            "payload_bytes": FONT_BYTES, "n_slots": FONT_NGLYPHS, "n_glyphs": n_glyphs,
            "max_glyphs": FONT_V2_MAX_GLYPHS, "glyphs_off": FONT_GLYPHS_OFF,
            "payload_crc32": f"{FONT_CRC32:08x}", "va": hex(FONT_VA), "tag_va": hex(FONT_TAG_VA),
            "tag_magic": "NVF2", "slot_bytes": FONT_SLOT_BYTES,
        },
        "film_finetune": {
            "apply_va": hex(FILM_APPLY_VA), "ps_fam_edit_count": PS_FAM_EDIT_COUNT,
            "ps_dirty_set_written": False, "hsl4_boosted": HSL_PRESETS[4],
        },
        "dbg_dump": {
            "va": hex(DBG_DUMP_VA), "bss_va": hex(DBG_BSS_VA), "stage_va": hex(DB_STAGE_VA),
            "font_guard_bytes": FONT_VA - DBG_PAD_END, "ver": DBG_VER, "sd_path": "A:\\G95DBG.BIN",
        },
        "gyro_probe": {
            "ver": GYRO_VER, "full_max": GYRO_FULL_MAX, "cmp_max": GYRO_CMP_MAX,
            "buf_va": hex(GYRO_BUF_VA), "clr_bytes": GYRO_CLR_BYTES,
            "guard_hi_bytes": DB_STAGE_VA - (GYRO_BUF_VA + GYRO_CLR_BYTES),
            "sd_path": "A:\\G95GYRO.BIN",
        },
        "max_card_px": max_card_px, "reserve_free": RESERVE_MAX, "budget": budget,
    }
    json.dump(meta, open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    print(f"BUILT NOVA v13.7-zh: {OUT} ({len(blob)} B, sha256={sha[:12]}...)")
    print(f"  G95FONT.BIN v2 : {fsha[:12]}... ({n_glyphs}/{FONT_V2_MAX_GLYPHS} glyphs)")
    print(f"  gyro_tick_v137 : {budget['gyro_tick_v137']['len']}/{budget['gyro_tick_v137']['max']} B, GYP1 v{GYRO_VER} ({GYRO_FULL_MAX}+{GYRO_CMP_MAX}, ~18.3 s)")
    print(f"  film_apply_v137: {budget['film_apply_v137']['len']}/{budget['film_apply_v137']['max']} B, 0x06393CD0 BANNED, boosted HSL4")
    print(f"  font_guard     : {FONT_VA - DBG_PAD_END} B | reserve_free={RESERVE_MAX:,} B")


if __name__ == "__main__":
    main()
