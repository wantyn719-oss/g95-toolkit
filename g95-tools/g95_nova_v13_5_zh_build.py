#!/usr/bin/env python3
"""G95 NOVA v13.5-zh — Unlock Real 0x7Cxxxxxx BIS Gyro FIFO + Lower-Pad DBG1 v2 Fix.

Strictly non-overwriting over v13.4-zh (`73f09015`), v13.3-zh (`693e1a73`), and locked v13.1-zh (`482445da`, Rule 13).
Based directly on real DC-G95 hardware evidence from v13.4-zh (`2026-12-21`):
  - Green cast & dark live view FIXED on hardware (`P1104619/P1104620.JPG` clean natural white, RGB ~150/161/163).
  - Real `G95GYRO.BIN` (`60,512 B`, 10.075 s, `P1104621.MP4`) proved G95's BIS heap pointer lives at
    `raw_ptr58 = 0x7C1C5944` (`raw_ptr5c = 0x7C1C0710`), which v13.4-zh's `gt_bad_ptr` range filter rejected!
  - Real `G95DBG.BIN` (`1,024 B`, all zeros) showed `DB_STAGE_VA = 0x847DD0E0` inside plugin tail failed to land
    live bytes, while lower-pad `GYRO_BUF_VA = 0x847A2100` dumped `60,512 B` flawlessly.

Changes vs v13.4-zh (minimal, surgical):
  1. `gyro_tick_v135`: accept confirmed BIS heap range `[0x7C000000, 0x7E000000)` in addition to
     `[0x00100000, 0x20000000)` and `[0x80000000, 0x90000000)` (4-byte alignment still enforced!).
  2. `dbg_dump_v135` + `film_apply_v135`: move BOTH `DB_STAGE_VA` (`0x847B4A00`, 1,024 B) and `DBG_BSS_VA`
     (`0x847B4E00`, 64 B) into proven-working lower pad (256 B guard above `GYRO_BUF_VA+GYRO_CLR_BYTES`,
     2,496 B guard below `FONT_VA = 0x847B5800`!), guard with `NVF2` before any write, clean D-cache on
     `LOWBUF` (`0x0639A140`, `0x140` B) before every `FS_WRITE`, and preserve `r2` across `TICK_NOW_VA`.
  3. Version label `NOVA V13.5` (ZERO new glyphs; 295/846 Font v2); `STATE_MAGIC = b"N13J"`.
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
from g95_nova_v13_4_zh_build import *                             # noqa: F401,F403,E402

OUT_DIR  = os.path.join(BASE, "artifacts/plugins/nova_v13_5_zh")
OUT      = os.path.join(OUT_DIR, "G95LDR.BIN")
OUT_FONT = os.path.join(OUT_DIR, "G95FONT.BIN")

STATE_MAGIC = int.from_bytes(b"N13J", "little")                   # clean cold reload over N13I
DBG_VER     = 2

# Confirmed G95 BIS heap window (`raw_ptr58=0x7C1C5944`, `raw_ptr5c=0x7C1C0710` on real HW!)
BIS_HEAP_LO = 0x7C000000
BIS_HEAP_HI = 0x7E000000

# Move DBG1 staging & control state into proven-working lower pad (`GYRO_BUF_VA+GYRO_CLR_BYTES = 0x847B4900`)
DB_STAGE_VA = GYRO_BUF_VA + GYRO_CLR_BYTES + 0x100                # 0x847B4A00 (256 B guard above gyro buf)
DBG_BSS_VA  = DB_STAGE_VA + DBG_TOTAL_SZ                          # 0x847B4E00 (64 B ctrl; ends 0x847B4E40)
DBG_PAD_END = DBG_BSS_VA + 0x40                                   # 0x847B4E40 (>= 2,496 B below FONT_VA 0x847B5800!)

V135_STRINGS: dict[str, str] = {
    **V134.V134_STRINGS,
    "about_v": "NOVA V13.5",
    "ht4_0":   "NOVA V13.5",
}
V134_STRINGS = V135_STRINGS
V133_STRINGS = V135_STRINGS
V132_STRINGS = V135_STRINGS
V130_STRINGS = V135_STRINGS
V120_STRINGS = V135_STRINGS

FONT_SLOT_BYTES = FONT_VA = FONT_TAG_VA = FONT_BYTES = FONT_NGLYPHS = FONT_GLYPHS_OFF = FONT_CRC32 = FONT_FILE_BYTES = 0


def _exec_with_v135(fn):
    src_text = inspect.getsource(fn)
    ns = dict(globals())
    exec(src_text, ns)
    return ns[fn.__name__]


def build_gyro_tick_v135() -> bytes:
    """`gyro_tick_v134` + confirmed G95 BIS heap range `[0x7C000000, 0x7E000000)`."""
    src = inspect.getsource(V134.build_gyro_tick_v134)
    old_chk = (
        '        *S.mm("r0", 0x80000000), "cmp r7, r0", "blo gt_bad_ptr",\n'
        '        *S.mm("r0", 0x90000000), "cmp r7, r0", "bhs gt_bad_ptr",'
    )
    # Wait: V134.build_gyro_tick_v134 patches V132's source string via replace(); inject into `src` right after exec patch!
    anchor = '    ns = dict(globals())\n    exec(src, ns)'
    inject = (
        '    _o_rng = \'*S.mm("r0", 0x80000000), "cmp r7, r0", "blo gt_bad_ptr",\'\n'
        '    _n_rng = (\n'
        '        \'*S.mm("r0", BIS_HEAP_LO), "cmp r7, r0", "blo gt_bad_ptr",\\n\'\n'
        '        \'        *S.mm("r0", BIS_HEAP_HI), "cmp r7, r0", "blo gt_ptr_ok",\\n\'\n'
        '        \'        *S.mm("r0", 0x80000000), "cmp r7, r0", "blo gt_bad_ptr",\'\n'
        '    )\n'
        '    assert _o_rng in src, "Missing BIS range anchor"\n'
        '    src = src.replace(_o_rng, _n_rng, 1)\n'
        '    ns = dict(globals())\n'
        '    exec(src, ns)'
    )
    assert anchor in src, "Missing exec anchor in V134.build_gyro_tick_v134"
    src = src.replace(anchor, inject, 1)
    ns = dict(globals())
    exec(src, ns)
    return ns["build_gyro_tick_v134"]()


def build_film_apply_v135() -> bytes:
    """`film_apply_v134` with `NVF2` fail-closed guard before writing lower-pad `DB_STAGE_VA`/`DBG_BSS_VA`."""
    src = inspect.getsource(V134.build_film_apply_v134)
    old_pre = (
        '        # ---- PART 0: One-time pre-edit live RAM snapshot into DBG_BSS_VA ----\n'
        '        *S.mm("r0", DBG_BSS_VA),'
    )
    new_pre = (
        '        # ---- PART 0: Fail-closed NVF2 check + one-time pre-edit live RAM snapshot into lower-pad DBG ----\n'
        '        *S.mm("r0", FONT_TAG_VA), "ldr r0, [r0]", *S.mm("r1", FONT_TAG_MAGIC), "cmp r0, r1", "bne fa_snap_done",\n'
        '        *S.mm("r0", DBG_BSS_VA),'
    )
    old_post = (
        '        # Record dirty_post & arm debounced A:\\G95DBG.BIN dump\n'
        '        *S.mm("r0", DBG_BSS_VA),'
    )
    new_post = (
        '        # Fail-closed NVF2 check before recording dirty_post & arming A:\\G95DBG.BIN dump\n'
        '        *S.mm("r0", FONT_TAG_VA), "ldr r0, [r0]", *S.mm("r1", FONT_TAG_MAGIC), "cmp r0, r1", "bne fa_done_ret",\n'
        '        *S.mm("r0", DBG_BSS_VA),'
    )
    old_ret = '        "add sp, #0x24", "pop {r0-r11, pc}",'
    new_ret = '        "fa_done_ret:",\n        "add sp, #0x24", "pop {r0-r11, pc}",'
    assert old_pre in src and old_post in src and old_ret in src
    src = src.replace(old_pre, new_pre, 1).replace(old_post, new_post, 1).replace(old_ret, new_ret, 1)
    ns = dict(globals())
    exec(src, ns)
    return ns["build_film_apply_v134"]()


def build_dbg_dump_v135() -> bytes:
    """`dbg_dump_v134` with lower-pad `DB_STAGE_VA`/`DBG_BSS_VA`, `r2` preserved across `TICK_NOW_VA`,
    and `DCACHE_CLEAN(LOWBUF, 0x140)` before every `FS_WRITE`."""
    src = inspect.getsource(V134.build_dbg_dump_v134)
    old_tk = '*S.mm("r12", TICK_NOW_VA | 1), "blx r12", "str r0, [r2, #0x18]",'
    new_tk = (
        '"mov r9, r2", *S.mm("r12", TICK_NOW_VA | 1), "blx r12", '
        '"mov r2, r9", "str r0, [r2, #0x18]",'
    )
    old_wr = (
        '        "movs r0, #0", "str r0, [sp]", "str r0, [sp, #4]",\n'
        '        "ldr r0, [sp, #0x24]", *S.mm("r1", LOWBUF), "mov r2, r8", "add r3, sp, #0x20",\n'
        '        f"bl #{FS_WRITE:#x}",'
    )
    new_wr = (
        '        *S.mm("r12", DCACHE_CLEAN), *S.mm("r0", LOWBUF & ~0x3F), *S.mm("r1", 0x180), "blx r12",\n'
        '        "movs r0, #0", "str r0, [sp]", "str r0, [sp, #4]",\n'
        '        "ldr r0, [sp, #0x24]", *S.mm("r1", LOWBUF), "mov r2, r8", "add r3, sp, #0x20",\n'
        '        f"bl #{FS_WRITE:#x}",'
    )
    assert old_tk in src and old_wr in src
    src = src.replace(old_tk, new_tk, 1).replace(old_wr, new_wr, 1)
    ns = dict(globals())
    exec(src, ns)
    return ns["build_dbg_dump_v134"]()


def main() -> None:
    global FONT_SLOT_BYTES, FONT_VA, FONT_TAG_VA, FONT_BYTES, FONT_NGLYPHS
    global FONT_GLYPHS_OFF, FONT_CRC32, FONT_FILE_BYTES
    os.makedirs(OUT_DIR, exist_ok=True)
    A.selftest()

    for mod in (V2, V3, V120, V123, V130, V1302, V131, V132, V133, V134):
        for name in ("DATA_OFF", "DATA_MAX", "DATA_VA", "RESERVE_OFF", "RESERVE_MAX"):
            if hasattr(mod, name):
                setattr(mod, name, globals()[name])

    widths_padded, glyph_bitmaps, data_sec, sym, n_glyphs, seen, rs, n_slots, glyphs_off = _exec_with_v135(V133.build_v133_strings_and_font)()
    font_file, font_payload, glyphs_off_chk, crc = V131.build_font_file_v2(widths_padded, glyph_bitmaps, n_slots)
    assert glyphs_off_chk == glyphs_off
    FONT_SLOT_BYTES, FONT_VA, FONT_TAG_VA = V131.compute_font_layout_v2(len(font_payload))
    FONT_BYTES, FONT_NGLYPHS, FONT_GLYPHS_OFF = len(font_payload), n_slots, glyphs_off
    FONT_CRC32, FONT_FILE_BYTES = crc, len(font_file)
    assert DBG_PAD_END <= FONT_VA - 0x500, f"Lower-pad DBG overlaps guard: {DBG_PAD_END:#x} vs {FONT_VA:#x}"

    for _k in ("FONT_SLOT_BYTES", "FONT_VA", "FONT_TAG_VA", "FONT_BYTES", "FONT_NGLYPHS",
               "FONT_GLYPHS_OFF", "FONT_CRC32", "FONT_FILE_BYTES", "DATA_OFF", "DATA_MAX", "DATA_VA"):
        setattr(V131, _k, globals()[_k])
        setattr(V132, _k, globals()[_k])
        setattr(V133, _k, globals()[_k])
        setattr(V134, _k, globals()[_k])
    _exec_with_v135(V131._sync_vas)()

    _prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    _pb   = open(os.path.join(BASE, "firmware/decoded/05_postboot1.bin"), "rb").read()
    fam_rom, desc_rom, uniq_recs = V133._extract_ps_tables()
    film_tab, max_ys, _ = V134._build_film_tables_v134(_prog, uniq_recs)

    def px_w(txt: str) -> int:
        return sum(widths_padded[seen[ch]] for ch in txt)
    max_card_px, max_card_k = 0, ""
    for k, v in rs.items():
        if k.startswith(("hh", "hf", "hv", "ho", "he", "ht", "hft", "f24_", "vm5h")) and k[-2:] in ("_0", "_1", "_2"):
            w = px_w(v)
            if w > max_card_px:
                max_card_px, max_card_k = w, f"{k}={v!r}"
            assert w <= 240, f"Right-card overflow ({w} > 240 px): {k}={v!r}"

    # Verify firmware anchors
    assert all(b == 0xFF for b in _prog[PAD_FILE_OFF:A.PROGRAM_TAIL_FILE_OFF])
    assert struct.unpack_from("<I", _prog, 0x31C78C)[0] == ST_S2_VA
    assert struct.unpack_from("<I", _prog, 0x31C7A8)[0] == ME_PROMPT_VA
    assert struct.unpack_from("<I", _prog, 0x31C7B0)[0] + 0x41B == ME_LIMIT_VA
    assert struct.unpack_from("<I", _prog, 0x31C8E0)[0] == ME_SEL_VA
    assert struct.unpack_from("<HH", _prog, 0x38B578) == (0xFBB0, 0xF0F1)
    assert struct.unpack_from("<2I", _pb, NAT_LPCM_STR_OFF) == (NAT_LPCM_ORIG_W0, NAT_LPCM_ORIG_W1)
    assert struct.unpack_from("<I", _prog, 0x2C4164)[0] == BIS_PTR_BASE_VA
    assert struct.unpack_from("<I", _prog, 0x3D8398)[0] == BIS_FLAG_A_VA
    assert struct.unpack_from("<I", _prog, 0x25A2CC)[0] == BIS_FLAG_B_VA
    assert struct.unpack_from("<I", _prog, 0x185C50)[0] == PS_DESC_COMM_VA
    assert struct.unpack_from("<I", _prog, 0x33C910)[0] == PS_FAM_COMM_VA
    assert struct.unpack_from("<I", _prog, 0x33C914)[0] == PS_OVR_FLAG_VA
    assert struct.unpack_from("<I", _prog, 0x347020)[0] == 0x06392DA8
    assert struct.unpack_from("<I", _prog, 0x347034)[0] == 0x03EA0000

    # Assemble 10 hooks (ZERO new firmware hooks!)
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
    build_inst     = _exec_with_v135(V133.build_installer_v133)
    build_draw     = _exec_with_v135(V133.build_draw_v133)
    build_key      = _exec_with_v135(V133.build_key_stub_v133)
    build_sync     = _exec_with_v135(V120.build_sync_v120)
    build_vid_app  = _exec_with_v135(V123.build_vid_apply_v123)
    build_fw4k     = _exec_with_v135(V123.build_fw4k_hook_v123)
    build_sscan    = _exec_with_v135(V120.build_sscan_hook_v120)
    build_nat_vis  = _exec_with_v135(V120.build_nat_vis_hook_v120)
    build_idgen    = _exec_with_v135(V120.build_idgen_v120)
    build_lut_read = _exec_with_v135(V120.build_lut_pack_read_v120)
    build_font_uh  = _exec_with_v135(V120.build_font_unhook_v120)
    build_font_rd  = _exec_with_v135(V131.build_font_read_v131)
    build_font_blk = lambda: build_font_rd().ljust(UNHOOK_OFF_IN_BLOCK, b"\x00") + build_font_uh()
    build_ta_tramp = _exec_with_v135(V131.build_text_aa_tramp_v131)
    build_ta_v131  = _exec_with_v135(V131.build_text_aa_v131)
    build_bg_tramp = _exec_with_v135(V132.build_bg_task_tramp_v132)
    build_bg_v135  = _exec_with_v135(V134.build_bg_task_v134)

    parts = [
        ("installer_v135",    build_inst(new_key, new_fb, new_live, new_still, new_vis, new_touch, new_sscan, new_fw4k, new_nat1, new_nat2), INST_OFF, INST_MAX),
        ("fs_write",          V2.build_fs_write(),                 FS_WRITE_OFF,    FS_WRITE_MAX),
        ("cfg_read_v130",     V73.build_cfg_read_v73(),            CFG_READ_OFF,    CFG_READ_MAX),
        ("sync_v130",         build_sync(),                        SYNC_OFF,        SYNC_MAX),
        ("helper",            V2.build_helper(),                   HELPER_OFF,      HELPER_MAX),
        ("tramp",             V2.build_tramp(),                    TRAMP_OFF,       TRAMP_MAX),
        ("swap_v96",          V96.build_swap_v96(),                SWAP_OFF,        SWAP_MAX),
        ("text_aa_tramp",     build_ta_tramp(),                    TEXT_OFF,        TEXT_MAX),
        ("toggle",            V31.build_toggle_pill_30(),          TOGGLE_OFF,      TOGGLE_MAX),
        ("fmt_u32_v81",       V81.build_fmt_u32_v81(sym),          FMT_U32_OFF,     FMT_U32_MAX),
        ("draw_v135",         build_draw(sym),                     DRAW_OFF,        DRAW_MAX),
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
        ("live_tramp",        V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt135"),  LIVE_TRAMP_OFF,  LIVE_TRAMP_MAX),
        ("still_tramp",       V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st135"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub_v97",      V97.build_lut_stub_v97(sym),         LUT_STUB_OFF,    LUT_STUB_MAX),
        ("key_stub_v135",     build_key(sym),                      KEY_STUB_OFF,    KEY_STUB_MAX),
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
        ("bg_task_v135",      build_bg_v135(),                     BG_V132_OFF,     BG_V132_MAX),
        ("gyro_tick_v135",    build_gyro_tick_v135(),              GYRO_TICK_OFF,   GYRO_TICK_MAX),
        ("data_v135",         data_sec,                            DATA_OFF,        DATA_MAX),
        ("film_apply_v135",   build_film_apply_v135(),             FILM_FN_OFF,     FILM_FN_MAX),
        ("film_tab_v135",     film_tab,                            FILM_TAB_OFF,    FILM_TAB_MAX),
        ("dbg_dump_v135",     build_dbg_dump_v135(),               DBG_DUMP_OFF,    DBG_DUMP_MAX),
    ]

    img = bytearray(PLUGIN_SIZE)
    budget = {}
    over = [(n, len(c), m) for n, c, _, m in parts if len(c) > m]
    if over:
        for n, c, _, m in parts:
            print(f"  {n:18s}: {len(c):5d} / {m:5d} (free {m - len(c):5d})")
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
    assert not any(img[DBG_BSS_OFF:DBG_BSS_OFF + DBG_BSS_MAX])
    assert not any(img[RESERVE_OFF:FILMS_OFF])
    assert not any(img[WIDTH_OFF:WIDTH_OFF + WIDTH_MAX])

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

    scaled_recs = sum(1 for x in max_ys if x > 0)
    meta = {
        "version": "NOVA v13.5-zh",
        "path": OUT,
        "size": len(blob),
        "sha256": sha,
        "state_va": hex(STATE_VA),
        "state_magic": "N13J",
        "plugin_load": hex(PLUGIN_LOAD),
        "font": {
            "version": FONT_V2_VER, "path": OUT_FONT, "size": len(font_file), "sha256": fsha,
            "payload_bytes": FONT_BYTES, "n_slots": FONT_NGLYPHS, "n_glyphs": n_glyphs,
            "max_glyphs": FONT_V2_MAX_GLYPHS, "glyphs_off": FONT_GLYPHS_OFF,
            "payload_crc32": f"{FONT_CRC32:08x}", "va": hex(FONT_VA), "tag_va": hex(FONT_TAG_VA),
            "tag_magic": "NVF2", "slot_bytes": FONT_SLOT_BYTES,
            "free_pad_bytes": FONT_VA - PAD_LO_VA,
            "free_pad_glyphs": (FONT_VA - PAD_LO_VA) // (FONT_GLYPH_SZ + 1),
        },
        "film_finetune": {
            "apply_va": hex(FILM_APPLY_VA), "tab_va": hex(FILM_TAB_VA),
            "ps_fam_rom_va": hex(PS_FAM_ROM_VA), "ps_desc_rom_va": hex(PS_DESC_ROM_VA),
            "ps_cbuf_va": hex(PS_CBUF_VA), "ps_cbuf_cm": hex(PS_CBUF_CM),
            "ps_desc_rt_va": hex(PS_DESC_RT_VA), "ps_fam_rt_va": hex(PS_FAM_RT_VA),
            "ps_fam_edit_count": PS_FAM_EDIT_COUNT,
            "ps_dirty_set_va": hex(PS_DIRTY_SET_VA), "ps_dirty_set_written": False,
            "ps_dirty_req_va": hex(PS_DIRTY_REQ_VA), "ps_ovr_flag_va": hex(PS_OVR_FLAG_VA),
            "s_cont_b": S_FT_CONT_B, "s_hi_b": S_FT_HI_B, "s_shad_b": S_FT_SHAD_B,
            "s_sat_b": S_FT_SAT_B, "s_hsl_b": S_FT_HSL_B,
            "uniq_tone_recs": len(uniq_recs), "scaled_tone_recs": scaled_recs,
            "max_sum_y": max(max_ys),
        },
        "dbg_dump": {
            "va": hex(DBG_DUMP_VA), "bss_va": hex(DBG_BSS_VA),
            "stage_va": hex(DB_STAGE_VA), "pad_end": hex(DBG_PAD_END),
            "guard_gyro_bytes": DB_STAGE_VA - (GYRO_BUF_VA + GYRO_CLR_BYTES),
            "guard_font_bytes": FONT_VA - DBG_PAD_END,
            "path_va": hex(DBG_PATH_VA),
            "total_bytes": DBG_TOTAL_SZ, "chunk_bytes": DBG_CHUNK_SZ,
            "sd_path": "A:\\G95DBG.BIN", "magic": "DBG1", "ver": DBG_VER,
        },
        "gyro_probe": {
            "ver": GYRO_VER, "min_full_ticks": GYRO_MIN_FULL_TICKS,
            "bis_heap_lo": hex(BIS_HEAP_LO), "bis_heap_hi": hex(BIS_HEAP_HI),
            "bg_v135_va": hex(BG_V132_VA), "tick_va": hex(GYRO_TICK_VA),
            "path_va": hex(GYRO_PATH_VA), "bss_va": hex(GYRO_BSS_VA),
            "buf_va": hex(GYRO_BUF_VA), "clr_bytes": GYRO_CLR_BYTES,
            "guard_lo_bytes": GYRO_BUF_VA - PAD_LO_VA,
            "guard_hi_bytes": DB_STAGE_VA - (GYRO_BUF_VA + GYRO_CLR_BYTES),
            "sd_path": "A:\\G95GYRO.BIN",
        },
        "max_card_px": max_card_px, "max_card_key": max_card_k,
        "data_relocated": {"off": hex(DATA_OFF), "len": len(data_sec), "max": DATA_MAX, "free": DATA_MAX - len(data_sec)},
        "reserve_free": RESERVE_MAX,
        "budget": budget,
    }
    json.dump(meta, open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8"), indent=2, ensure_ascii=False)

    print(f"BUILT NOVA v13.5-zh: {OUT} ({len(blob)} B, sha256={sha[:12]}...)")
    print(f"  G95FONT.BIN v2 : {OUT_FONT} ({len(font_file)} B, sha256={fsha[:12]}..., {n_glyphs}/{FONT_V2_MAX_GLYPHS} glyphs)")
    print(f"  gyro_tick_v135 : {budget['gyro_tick_v135']['len']}/{budget['gyro_tick_v135']['max']} B (free {budget['gyro_tick_v135']['free']}), BIS 0x7C=[{BIS_HEAP_LO:#x},{BIS_HEAP_HI:#x})")
    print(f"  dbg_dump_v135  : {budget['dbg_dump_v135']['len']}/{budget['dbg_dump_v135']['max']} B (free {budget['dbg_dump_v135']['free']}), lower-pad {DB_STAGE_VA:#x}..{DBG_PAD_END:#x}, font_guard={FONT_VA - DBG_PAD_END} B")
    print(f"  film_apply_v135: {budget['film_apply_v135']['len']}/{budget['film_apply_v135']['max']} B (free {budget['film_apply_v135']['free']})")
    print(f"  reserve free   : {RESERVE_MAX:,} B | max_card={max_card_px}/240px ({max_card_k})")


if __name__ == "__main__":
    main()
