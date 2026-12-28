#!/usr/bin/env python3
"""G95 NOVA v11.1-zh — Uncropped 4K 24p [sp,#0x2c] Fix + Full-Function Unicorn Gate.

Fixes the single root cause observed in v11.0-zh hardware UAT (2026-12-20):
  - Mode 4 (5280x3044 10-bit @ 23.976p, LVM 33, dead Row 6, NEWSUB +0x2A=0x0180 preserved)
    already ran 44s straight on real hardware (P1104548/49/50) with ZERO flicker/glitches!
  - Open Gate 3:2 (P1104544: 3504x2336 23.976p 95.0M), 4:3 (P1104545), C4K (P1104546),
    and FHD 30p 100M (P1104541: 72.7M vs 18.9M stock) ALL passed on real hardware!
  - FOV did not widen in v11.0 ONLY because 0x041B5002 overwrites `sl` (r10) at 0x041B50F6
    with 0 before reaching FW4K_SITE (0x041B51EA), whereas the original `r0` (readout struct
    pointer with [orig_r0 + 0x24] == LVM ID, verified by 0x04303cd4) is preserved untouched
    on the stack at `[sp, #0x2c]`.

Changes in v11.1-zh (non-overwriting; locked v11.0 & r12 files untouched):
  1. `fw4k_hook_v111`: loads original readout struct pointer from `[sp, #0x2c]` (before any push),
     verifies `[orig_r0 + 0x24] == 33`, records telemetry (`S_FW4K_HITS_B=0xE5`, `S_FW4K_LAST_LVM=0xE6`),
     applies 1.12X (4608x2592) / 1.08X (4800x2700) / 1.00X (5184x2920), restores exact `cmp r5, #6`.
  2. `hv0_0` help text updated to `"FHD 60/30p MP4"` (accurate for G95 native MP4 menu).
  3. `about_v` / `ht4_0` -> `"NOVA V11.1"`, `STATE_MAGIC` -> `'N111'` (clean cold reload over v11.0).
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
import g95_nova_v9_6_zh_build as V96                              # noqa: E402
import g95_nova_v9_7_zh_build as V97                              # noqa: E402
import g95_nova_v9_8_zh_build as V98                              # noqa: E402
import g95_nova_v9_9_zh_build as V99                              # noqa: E402
import g95_nova_v10_0_zh_build_r12 as R12                         # noqa: E402
import g95_nova_v11_0_zh_build as V110                            # noqa: E402
import g95_pad_ref_scan as PADS                                   # noqa: E402

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v11_1_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
OUT_FONT = os.path.join(OUT_DIR, "G95FONT.BIN")

# Re-export v11.0 layout & constants verbatim
for _k, _v in vars(V110).items():
    if _k.isupper() and _k not in ("OUT_DIR", "OUT", "OUT_FONT", "STATE_MAGIC", "V110_STRINGS", "FONT_BYTES", "FONT_NGLYPHS", "FONT_CRC32", "FONT_FILE_BYTES"):
        globals()[_k] = _v

STATE_MAGIC = int.from_bytes(b"N111", "little")                   # 'N111' (clean cold reload over v11.0!)
S_FW4K_HITS_B = 0xE5                                              # u8 saturating override hit counter (telemetry)
S_FW4K_LAST_LVM = 0xE6                                            # u8 last LVM ID seen at 0x041B51EA (telemetry)
FONT_BYTES = FONT_NGLYPHS = FONT_CRC32 = FONT_FILE_BYTES = 0

_STATE_BYTES_V111 = {
    **V110._STATE_BYTES_V110,
    "S_FW4K_HITS_B": S_FW4K_HITS_B,
    "S_FW4K_LAST_LVM": S_FW4K_LAST_LVM,
}
assert len(set(_STATE_BYTES_V111.values())) == len(_STATE_BYTES_V111), _STATE_BYTES_V111
assert all(0 <= v < STATE_BYTES for v in _STATE_BYTES_V111.values()), _STATE_BYTES_V111

V110_STRINGS: dict[str, str] = {
    **V110.V110_STRINGS,
    "about_v": "NOVA V11.1",
    "ht4_0":   "NOVA V11.1",
    "hv0_0":   "FHD 60/30p MP4",
}


def build_fw4k_hook_v111() -> bytes:
    """8th hook at FW4K_SITE (0x041B51EA -> rt 0x840351EA: movw r2,#0x1020; movw r1,#0x912).
    FIXED vs v11.0: reads original `r0` (readout struct ptr) from `[sp, #0x2c]` BEFORE any push,
    because 0x041B5002 overwrites `sl` with 0 at 0x041B50F6 while preserving `r0` at `[sp, #0x2c]`.
    Records last LVM ID in S_FW4K_LAST_LVM (0xE6) and override hit count in S_FW4K_HITS_B (0xE5).
    Preserves r0, r4..r11 and restores exact APSR flags via `cmp r5, #6` for 0x041B51F2: beq."""
    src = [
        "movw r2, #0x1020",
        "movw r1, #0x0912",
        "ldr r12, [sp, #0x2c]",                                   # original r0 saved by 0x041B5002 prologue!
        "cmp r12, #0", "beq fw_ret",
        "ldr.w r12, [r12, #0x24]",                                # exact LVM ID (0x04303cd4: ldr r0,[r0,#0x24])
        *S.mm("r3", STATE_VA),
        "push {r0}",
        "ldr r0, [r3, #%d]" % V2.S_MAGIC,
        "push {r1}",
        *S.mm("r1", STATE_MAGIC),
        "cmp r0, r1",
        "pop {r1}",
        "pop {r0}",
        "bne fw_ret",
        "strb r12, [r3, #%d]" % S_FW4K_LAST_LVM,                  # telemetry: last LVM ID seen at 0x041B51EA
        "cmp r12, #33", "bne fw_ret",                             # ONLY our Mode-4 24p LVM 33!
        "ldrb r12, [r3, #%d]" % S_VID_MODE_B,
        "cmp r12, #0", "bne fw_ret",                              # mutually exclusive with 4:3 / 3:2 / C4K
        "ldrb r12, [r3, #%d]" % S_FW4K_B,
        "cmp r12, #0", "beq fw_ret",
        "cmp r12, #4", "bhs fw_ret",
        # Saturating telemetry hit counter in S_FW4K_HITS_B
        "push {r0}",
        "ldrb r0, [r3, #%d]" % S_FW4K_HITS_B,
        "cmp r0, #255", "bhs fw_nocnt",
        "adds r0, #1",
        "strb r0, [r3, #%d]" % S_FW4K_HITS_B,
        "fw_nocnt:",
        "pop {r0}",
        "cmp r12, #1", "beq fw_112",
        "cmp r12, #2", "beq fw_108",
        # S_FW4K_B == 3 -> 1.00X (5184 x 2920, 362.9 Mpx/s)
        "movw r2, #0x1440",
        "movw r1, #0x0b68",
        "b fw_ret",
        "fw_112:",                                                # 1.125X (4608 x 2592, 286.4 Mpx/s)
        "movw r2, #0x1200",
        "movw r1, #0x0a20",
        "b fw_ret",
        "fw_108:",                                                # 1.080X (4800 x 2700, 310.7 Mpx/s)
        "movw r2, #0x12c0",
        "movw r1, #0x0a8c",
        "fw_ret:",
        "cmp r5, #6",                                             # exact APSR restore for 0x041B51F2: beq!
        "bx lr",
    ]
    return S.assemble(src, FW4K_HOOK_VA, "fw4k_hook_v111")


def _sync_vas() -> None:
    V110._sync_vas()
    for name in (
        "STATE_MAGIC", "V110_STRINGS", "FONT_BYTES", "FONT_NGLYPHS", "FONT_CRC32", "FONT_FILE_BYTES",
    ):
        for mod in (
            V2, V3, V31, V34, V35, V40, V41, V42, V50, V60, V61, V70, V73, V80, V81, V82,
            V83, V84, V85, V86, V87, V88, V89, V90, V91, V92, V93, V94, V95, V96, V97, V98, V99, R12, V110,
        ):
            if hasattr(mod, name):
                setattr(mod, name, globals()[name])


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    _sync_vas()
    assert PLUGIN_LOAD + PLUGIN_SIZE <= 0x847F0000

    new_key   = struct.unpack("<I", S.assemble([f"bl #{KEY_STUB_VA:#x}"],    KEY_SITE,    "k"))[0]
    new_fb    = struct.unpack("<I", S.assemble([f"b.w #{TRAMP_VA:#x}"],      FUNNEL_SITE, "f"))[0]
    new_live  = struct.unpack("<I", S.assemble([f"bl #{LIVE_TRAMP_VA:#x}"],  LIVE_HOOK,   "l"))[0]
    new_still = struct.unpack("<I", S.assemble([f"b.w #{STILL_TRAMP_VA:#x}"], STILL_HOOK, "s"))[0]
    new_vis   = struct.unpack("<I", S.assemble([f"bl #{VIS_HOOK_VA:#x}"],    VIS_SITE,    "v"))[0]
    new_touch = struct.unpack("<I", S.assemble([f"bl #{TOUCH_HOOK_VA:#x}"],  TOUCH_SITE,  "t"))[0]
    new_sscan = struct.unpack("<I", S.assemble([f"bl #{SSCAN_HOOK_VA:#x}"],  SSCAN_SITE,  "ss"))[0]
    new_fw4k  = struct.unpack("<I", S.assemble([f"bl #{FW4K_HOOK_VA:#x}"],   FW4K_SITE,   "fw"))[0]

    widths, font_bytes, data_sec, sym, n_glyphs, seen, rs = V110.build_v110_strings_and_font()
    global FONT_BYTES, FONT_NGLYPHS, FONT_CRC32, FONT_FILE_BYTES
    font_bytes = font_bytes[:(n_glyphs + 1) * 144]
    FONT_NGLYPHS, FONT_BYTES = len(font_bytes) // 144, len(font_bytes)
    assert FONT_BYTES == (n_glyphs + 1) * 144 and FONT_NGLYPHS == n_glyphs + 1 and FONT_BYTES + 0x10 <= FONT_MAX
    FONT_CRC32 = zlib.crc32(font_bytes) & 0xFFFFFFFF
    font_file = R12.build_font_file_v110(font_bytes)
    FONT_FILE_BYTES = len(font_file)
    _sync_vas()

    _prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    assert PADS.pad_start(_prog) == PAD_FILE_OFF
    assert all(b == 0xFF for b in _prog[PAD_FILE_OFF:A.PROGRAM_TAIL_FILE_OFF])
    assert struct.unpack_from("<2I", _prog, FW4K_SITE_LINK - A.PROGRAM_LINK_BASE) == (FW4K_ORIG0, FW4K_ORIG1)

    def px_w(txt: str) -> int:
        return sum(widths[seen[ch]] for ch in txt)

    max_w, max_k = 0, ""
    for k, v in rs.items():
        if k.startswith(("hh", "hf", "hv", "ho", "he", "ht")):
            w = px_w(v)
            assert w <= 240, f"Right card overflow: {k}={v!r} is {w}px > 240px"
            if w > max_w:
                max_w, max_k = w, f"{k}={v!r}"

    sections = [
        ("installer_v110",  V110.build_installer_v110(new_key, new_fb, new_live, new_still, new_vis, new_touch, new_sscan, new_fw4k), INST_OFF, INST_MAX),
        ("fs_write",        V2.build_fs_write(),                 FS_WRITE_OFF,    FS_WRITE_MAX),
        ("cfg_read_v110",   V73.build_cfg_read_v73(),            CFG_READ_OFF,    CFG_READ_MAX),
        ("sync_v110",       V110.build_sync_v110(),              SYNC_OFF,        SYNC_MAX),
        ("helper",          V2.build_helper(),                   HELPER_OFF,      HELPER_MAX),
        ("tramp",           V2.build_tramp(),                    TRAMP_OFF,       TRAMP_MAX),
        ("swap_v96",        V96.build_swap_v96(),                SWAP_OFF,        SWAP_MAX),
        ("text_aa_v73",     V73.build_text_aa_v73(),             TEXT_OFF,        TEXT_MAX),
        ("toggle",          V31.build_toggle_pill_30(),          TOGGLE_OFF,      TOGGLE_MAX),
        ("fmt_u32_v81",     V81.build_fmt_u32_v81(sym),          FMT_U32_OFF,     FMT_U32_MAX),
        ("draw_v110",       V110.build_draw_v110(sym),           DRAW_OFF,        DRAW_MAX),
        ("bg_task_v110",    V110.build_bg_task_v110(),           BG_TASK_OFF,     BG_TASK_MAX),
        ("redraw_v42",      V42.build_redraw_v42(),              REDRAW_OFF,      REDRAW_MAX),
        ("erase",           V31.build_erase_v31(),               ERASE_OFF,       ERASE_MAX),
        ("vid_apply_v110",  V110.build_vid_apply_v110(),         VID_APPLY_OFF,   VID_APPLY_MAX),
        ("touch_hook_v96",  V96.build_touch_hook_v96(),          TOUCH_HOOK_OFF,  TOUCH_HOOK_MAX),
        ("sscan_hook_v110", V110.build_sscan_hook_v110(sym),     SSCAN_HOOK_OFF,  SSCAN_HOOK_MAX),
        ("fw4k_hook_v111",  build_fw4k_hook_v111(),              FW4K_HOOK_OFF,   FW4K_HOOK_MAX),
        ("idgen_v110",      V110.build_idgen_v110(sym),          IDGEN_OFF,       IDGEN_MAX),
        ("ae_night_v84",    V84.build_ae_night_apply_v84(sym),   AE_NIGHT_OFF,    AE_NIGHT_MAX),
        ("live_tramp",      V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt111"),  LIVE_TRAMP_OFF,  LIVE_TRAMP_MAX),
        ("still_tramp",     V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st111"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub_v97",    V97.build_lut_stub_v97(sym),         LUT_STUB_OFF,    LUT_STUB_MAX),
        ("key_stub_v110",   V110.build_key_stub_v110(),          KEY_STUB_OFF,    KEY_STUB_MAX),
        ("vis_hook",        V35.build_vis_hook_v35(),            VIS_HOOK_OFF,    VIS_HOOK_MAX),
        ("vis_reap",        V41.build_vis_reapply_v41(),         VIS_REAP_OFF,    VIS_REAP_MAX),
        ("lut_read",        V110.build_lut_pack_read_v110(sym),  LUT_READ_OFF,    LUT_READ_MAX),
        ("widths",          widths,                              WIDTH_OFF,       WIDTH_MAX),
        ("data",            data_sec,                            DATA_OFF,        DATA_MAX),
        ("font_read_v110",  V110.build_font_block_v110(),        FONT_READ_OFF,   FONT_READ_MAX),
    ]

    img = bytearray(PLUGIN_SIZE)
    budget = {}
    for name, sec, off, mx in sections:
        assert len(sec) <= mx, f"{name} overflow: {len(sec)} > {mx}"
        img[off:off + len(sec)] = sec
        budget[name] = {"off": hex(off), "len": len(sec), "max": mx, "free": mx - len(sec)}
    img[PATHS_OFF:PATHS_OFF + len(V110.V1.PATH_LOG)] = V110.V1.PATH_LOG
    img[PATHS_OFF + 0x18:PATHS_OFF + 0x18 + len(V110.V1.PATH_CFG)] = V110.V1.PATH_CFG
    img[PATHS_OFF + 0x30:PATHS_OFF + 0x30 + len(PATH_LUTS)] = PATH_LUTS
    assert budget["font_read_v110"]["len"] <= FONT_CODE_MAX
    img[PATH_FONT_VA - PLUGIN_LOAD:PATH_FONT_VA - PLUGIN_LOAD + len(PATH_FONT)] = PATH_FONT
    img[PATH_FONTLOG_VA - PLUGIN_LOAD:PATH_FONTLOG_VA - PLUGIN_LOAD + len(PATH_FONTLOG)] = PATH_FONTLOG
    assert not any(img[RESERVE_OFF:FILMS_OFF]), "v11.1 reserve must stay zero"

    recs = V110.LSEL.load_pack(V110.V1.NOVALUTS)
    for i, (_, idx, _) in enumerate(V110.ZH.FILMS_ZH):
        off = FILMS_OFF + i * TABLE_BYTES
        img[off:off + TABLE_BYTES] = V110.LSEL.pack_logical(recs[idx][2])

    struct.pack_into("<4sIIIIIII", img, 0, b"G95P", 0x00200001, PLUGIN_SIZE, 0x20, PLUGIN_LOAD, 0, 1, 1)
    struct.pack_into("<I", img, 0x14, zlib.crc32(img) & 0xFFFFFFFF)
    blob = bytes(img)
    sha = hashlib.sha256(blob).hexdigest()
    fsha = hashlib.sha256(font_file).hexdigest()
    with open(OUT, "wb") as fp:
        fp.write(blob)
    with open(OUT_FONT, "wb") as fp:
        fp.write(font_file)

    meta = {
        "version": "v11.1-zh",
        "path": OUT, "size": len(blob), "free_128k": 0x20000 - len(blob),
        "free_for_new_code": RESERVE_MAX + sum(b["free"] for k, b in budget.items() if k != "widths"),
        "font": {
            "path": OUT_FONT, "size": len(font_file), "sha256": fsha,
            "payload_bytes": FONT_BYTES, "payload_crc32": f"{FONT_CRC32:08x}",
            "va": hex(FONT_VA), "slot_bytes": FONT_SLOT_BYTES,
            "pad_lo_va": hex(PAD_LO_VA), "pad_hi_va": hex(PAD_HI_VA), "sd_path": "A:\\G95FONT.BIN",
        },
        "sha256": sha, "plugin_load": hex(PLUGIN_LOAD), "state_va": hex(STATE_VA),
        "state_magic": hex(STATE_MAGIC), "id_lut_va": hex(ID_LUT_VA),
        "fw4k_site": hex(FW4K_SITE), "fw4k_hook_va": hex(FW4K_HOOK_VA),
        "newrec_va": hex(NEWREC_VA), "newsub_va": hex(NEWSUB_VA),
        "m60_row_va": hex(M60_ROW_VA), "fhd30_row_va": hex(FHD30_ROW_VA), "fhd24_row_va": hex(FHD24_ROW_VA),
        "sscan_site": hex(SSCAN_SITE), "sscan_target": hex(SSCAN_TARGET), "cap_rec_va": hex(CAP_REC_VA),
        "glyphs": n_glyphs, "max_card_px": max_w, "max_card_key": max_k, "budget": budget,
    }
    with open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8") as fp:
        json.dump(meta, fp, indent=2, ensure_ascii=False)
    print(f"BUILT NOVA v11.1 ZH: {OUT} ({len(blob)} B) + {OUT_FONT} ({len(font_file)} B, sha256={fsha})")
    print(f"  plugin sha256={sha}  glyphs={n_glyphs}/254  max_card={max_w}/240px ({max_k})  reserve={RESERVE_MAX} B")
    for k in ("installer_v110", "sync_v110", "draw_v110", "vid_apply_v110", "fw4k_hook_v111", "key_stub_v110", "data", "font_read_v110"):
        b = budget[k]
        print(f"  {k:16s}: {b['len']:5d}/{b['max']:5d} (free {b['free']:5d})")


if __name__ == "__main__":
    main()
