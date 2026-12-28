#!/usr/bin/env python3
"""Verifier for NOVA v13.11-zh (One-Click Save Preset #8..12 + RCP2 Fine-Tune Snapshot & Inspector + Multi-Clip Gyro)."""
from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
import sys
import tempfile
import zlib
from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_R0

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_gyro_probe_parse as GP                                 # noqa: E402
import g95_nova_v13_4_zh_verify as V134V                          # noqa: E402
import g95_nova_v13_8_zh_verify as V138V                          # noqa: E402
import g95_nova_v13_17_zh_fontfit_build as V139                            # noqa: E402

IMG_PATH  = V139.OUT
FONT_PATH = V139.OUT_FONT
META_PATH = os.path.join(V139.OUT_DIR, "build_meta.json")
PROG_PATH = os.path.join(BASE, "firmware/decoded/03_program.bin")
PREFLIGHT = os.path.join(BASE, "research/preflight/nova_v13_17_zh_fontfit_2026-12-23.json")
WYS_DIR   = os.path.join(V139.OUT_DIR, "wysiwyg")
REAL_REC1 = os.path.join(BASE, "firmware/dumps/hwlogs/G95REC_2026-12-21_v138_e411b374.BIN")
REAL_CFG  = os.path.join(BASE, "firmware/dumps/hwlogs/G95CFG_2026-12-21_v138_ed01b192.BIN")


def _sha(p: str) -> str:
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def _read_pre(uc, idx: int) -> tuple[int, ...]:
    return tuple(uc.mem_read(V139.REC_BSS_VA + V139.RC_PRE_TAB + idx * 5, 5))


def _read_rec(uc, idx: int) -> tuple[int, ...]:
    return tuple(uc.mem_read(V139.REC_BSS_VA + V139.RC_TAB + idx * 5, 5))


def _read_ft(uc) -> tuple[int, ...]:
    return tuple(uc.mem_read(V139.STATE_VA + V139.S_FT_CONT_B, 5))


def _write_ft(uc, vals: tuple[int, ...]) -> None:
    uc.mem_write(V139.STATE_VA + V139.S_FT_CONT_B, bytes(vals))


def _press_key(uc, ks_mask: int) -> None:
    """Invoke `key_stub_v139` with one rising edge press on `ks[0]` (`0x02`=Right, `0x10`=SET)."""
    uc.mem_write(V139.STATE_VA + V139.S_PREV_RAW, struct.pack("<I", 0))
    uc.mem_write(V139.KEY_STATE, struct.pack("<I", ks_mask))
    V134V._call_arm(uc, V139.KEY_STUB_VA)
    uc.mem_write(V139.KEY_STATE, struct.pack("<I", 0))


def main() -> None:
    meta = json.load(open(META_PATH, encoding="utf-8"))
    _seen = json.load(open(os.path.join(V139.OUT_DIR, "glyph_map.json"), encoding="utf-8"))["glyphs"]
    img, font, prog = open(IMG_PATH, "rb").read(), open(FONT_PATH, "rb").read(), open(PROG_PATH, "rb").read()
    checks = []

    def chk(n: str, ok: bool, d: str = "") -> None:
        checks.append({"name": n, "pass": bool(ok), "detail": d})
        print(f"  [{'PASS' if ok else 'FAIL'}] {n}" + (f" ({d})" if d else ""))
        if not ok:
            raise AssertionError(f"{n}: {d}")

    # ---- 1. Preflight 9/9 ----
    chk("g95_addr", subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_addr.py")], capture_output=True).returncode == 0)
    chk("g95_addr_lint", subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"), os.path.join(BASE, "g95-tools/g95_nova_v13_9_zh_build.py")], capture_output=True).returncode == 0)
    chk("g95_tag_lint", subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_tag_lint.py"), os.path.join(BASE, "g95-tools/g95_nova_v13_9_zh_build.py")], capture_output=True).returncode == 0)
    z = bytearray(img); struct.pack_into("<I", z, 0x14, 0)
    chk("plugin_hdr_crc32", img[:4] == b"G95P" and len(img) == 131024 and (zlib.crc32(z) & 0xFFFFFFFF) == struct.unpack_from("<I", img, 0x14)[0])
    chk("font_guard", meta["dbg_dump"]["font_guard_bytes"] >= 0x500, f"{meta['dbg_dump']['font_guard_bytes']} B")
    chk("dirty_set_banned", meta["film_finetune"]["ps_dirty_set_written"] is False)
    chk("names_defaults", all(
        bytes(img[V139.NAMES_OFF + i * V139.NAMES_STRIDE:
                  V139.NAMES_OFF + i * V139.NAMES_STRIDE + len(V139.V131.encode_glyph_str(n, _seen)) - 1])
        == V139.V131.encode_glyph_str(n, _seen)[:-1]
        for i, (n, _, _) in enumerate(V139.V110.ZH.FILMS_ZH)), "24 default name buffers")
    chk("film_ptrs_redirect", any(
        struct.unpack_from("<24I", img, off) == tuple(V139.NAMES_VA + i * V139.NAMES_STRIDE for i in range(24))
        for off in range(0, len(img) - 24 * 4, 4)), "film_ptrs -> NAMES_VA")
    chk("names_reader_present", any(img[V139.NAMES_READ_OFF:V139.NAMES_READ_OFF + V139.NAMES_READ_MAX]), "reader code")
    chk("names_wrap_present", any(img[V139.NAMES_WRAP_OFF:V139.NAMES_WRAP_OFF + V139.NAMES_WRAP_MAX]), "wrapper code")
    chk("rec_no_overlap", V139.STATE_VA + V139.S_FT_HSL_B < V139.REC_BSS_VA and V139.REC_BSS_VA + V139.REC_BSS_SZ < V139.ID_LUT_VA)
    chk("ft_worst_px", meta["scheme1_recipes"]["ft_worst_px"] <= 240, f"{meta['scheme1_recipes']['ft_worst_px']}/240 px")
    open(PREFLIGHT, "w", encoding="utf-8").write(
        json.dumps({"version": "NOVA v13.16-zh names+desc", "sha256": _sha(IMG_PATH), "font_sha256": _sha(FONT_PATH),
                    "passed": len(checks), "total": len(checks), "checks": checks}, indent=2) + "\n"
    )
    print(f"Preflight v13.16: {len(checks)}/{len(checks)} PASS")

    # ---- 2. ISA & exact 25/25 key_stub_v139 BL-order audit ----
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    allowed_bls = {
        V139.FS_PARSE, V139.FS_OPEN, V139.FS_READ, V139.FS_WRITE, V139.FS_CLOSE, V139.FS_FLUSH,
        V139.FS_WRITE_VA, V139.GYRO_TICK_VA, V139.DBG_DUMP_VA, V139.BG_V132_VA,
        V139.FILM_APPLY_VA, V139.LIVEND_VA, V139.VID_APPLY_VA, V139.AE_NIGHT_VA,
        V139.REDRAW_VA, V139.ERASE_VA, V139.VIS_REAP_VA, V139.KEY_TARGET,
        V139.TEXT_VA, V139.TEXT_V131_VA, V139.TOGGLE_VA, V139.FMT_U32_VA,
        V139.REC_SYNC_VA, V139.REC_SAVE_VA, V139.REC_RESET_VA, V139.REC_IO_VA,
        V139.REC_PRE_SAVE_VA, V139.REC_PRE_LOAD_VA,
        V139.NAMES_WRAP_VA, V139.NAMES_READ_VA, V139.LUT_READ_VA,
    }
    key_bls = []
    audited = ("bg_task_v139", "gyro_tick_v139", "film_apply_v139", "dbg_dump_v139",
               "rec_sync_v139", "rec_save_v139", "rec_reset_v139", "rec_io_v139",
               "rec_pre_save_v139", "rec_pre_load_v139", "draw_v139", "key_stub_v139")
    for name in audited:
        b = meta["budget"][name]; off = int(b["off"], 16); va = V139.PLUGIN_LOAD + off
        for ins in md.disasm(img[off : off + b["len"]], va):
            assert ins.mnemonic not in ("udiv", "sdiv"), f"DIV in {name} @ {ins.address:#x}"
            if ins.mnemonic in ("bl", "b.w"):
                tgt = int(ins.op_str.lstrip("#"), 0)
                if not (va <= tgt < va + b["len"]):
                    assert tgt in allowed_bls, f"Rogue {ins.mnemonic} in {name} @ {ins.address:#x}: {tgt:#x}"
                if name == "key_stub_v139" and ins.mnemonic == "bl":
                    key_bls.append(tgt)
    want_key_bls = [
        V139.KEY_TARGET, V139.ERASE_VA, V139.VIS_REAP_VA, V139.REDRAW_VA,
        V139.LIVEND_VA, V139.REC_SYNC_VA,
        V139.REDRAW_VA, V139.ERASE_VA, V139.REDRAW_VA,
        V139.VID_APPLY_VA, V139.REC_PRE_LOAD_VA, V139.REC_PRE_SAVE_VA,
        V139.VID_APPLY_VA, V139.VID_APPLY_VA, V139.AE_NIGHT_VA,
        V139.REC_SAVE_VA,
        V139.VID_APPLY_VA, V139.LIVEND_VA,
        V139.REC_RESET_VA,
        V139.VID_APPLY_VA, V139.AE_NIGHT_VA,
        V139.REC_SYNC_VA, V139.REDRAW_VA, V139.ERASE_VA, V139.VIS_REAP_VA,
    ]
    assert key_bls == want_key_bls, f"key_stub BL mismatch:\n  got ={[hex(x) for x in key_bls]}\n  want={[hex(x) for x in want_key_bls]}"
    _names_allowed = {V139.FS_PARSE, V139.FS_OPEN, V139.FS_READ, V139.FS_CLOSE,
                      V139.LUT_READ_VA, V139.NAMES_READ_VA}
    for _label, _off, _va, _max in (
        ("names_read", V139.NAMES_READ_OFF, V139.NAMES_READ_VA, V139.NAMES_READ_MAX),
        ("names_wrap", V139.NAMES_WRAP_OFF, V139.NAMES_WRAP_VA, V139.NAMES_WRAP_MAX),
    ):
        for _ins in md.disasm(img[_off:_off + _max], _va):
            assert _ins.mnemonic not in ("udiv", "sdiv"), f"DIV in {_label} @ {_ins.address:#x}"
            if _ins.mnemonic in ("bl", "b.w"):
                _tgt = int(_ins.op_str.replace("#", ""), 0)
                assert _tgt in _names_allowed, f"Rogue {_ins.mnemonic} in {_label}: {_tgt:#x}"
    print(f"Gate V13.16-ISA: PASS ({len(audited)} sections, 0 DIV, 0 rogue BL, exact 25/25 key_stub BLs, N13N)")

    # ---- 3. Full Unicorn E2E (T1..T7) ----
    uc, st = V138V._make_v138_emu(img, font, prog, meta)
    uc.mem_write(V139.STATE_VA + V139.V2.S_MAGIC, struct.pack("<I", V139.STATE_MAGIC))
    uc.mem_write(V139.STATE_VA + V139.V2.S_FLAGS, struct.pack("<I", 0x01))
    uc.mem_write(V139.STATE_VA + V139.V2.S_SW30, struct.pack("<I", 0))
    uc.mem_write(V139.STATE_VA + V139.V2.S_OPEN, struct.pack("<I", 1))
    uc.mem_write(V139.STATE_VA + V139.V2.S_PAGE, struct.pack("<I", 7))
    uc.mem_write(V139.REC_STATE_VA, struct.pack("<I", 0))
    uc.mem_write(V139.STATE_VA + V139.S_PEEK_B, bytes([0]))
    uc.mem_write(V139.PS_DIRTY_SET_VA, struct.pack("<H", 0x0002))

    # T1: Real RCP1 -> RCP2 migration from user's actual SD files!
    real_cfg = open(REAL_CFG, "rb").read()
    uc.mem_write(V139.PRESETS_VA, real_cfg[24:120])
    uc.mem_write(V139.PRE_CAP_VA, struct.pack("<I", 7))
    st["files"]["A:\\G95REC.BIN"] = open(REAL_REC1, "rb").read()
    V134V._call_arm(uc, V139.REC_IO_VA)
    assert struct.unpack("<I", uc.mem_read(V139.REC_BSS_VA + V139.RC_LOAD_OK, 4))[0] == 1, "RCP1 migration flag must be 1"
    assert _read_rec(uc, 1) == (4, 1, 5, 3, 6), f"LUT#1 lost! {_read_rec(uc, 1)}"
    assert _read_rec(uc, 17) == (3, 3, 3, 3, 2), f"LUT#17 lost! {_read_rec(uc, 17)}"
    assert _read_pre(uc, 0) == (4, 1, 5, 3, 6), f"Preset 0 should inherit LUT#1 recipe! {_read_pre(uc, 0)}"
    assert uc.mem_read(V139.REC_BSS_VA + V139.RC_DIRTY, 1)[0] == 1
    for _ in range(4):
        V134V._call_arm(uc, V139.REC_IO_VA)
    rcp2 = st["files"]["A:\\G95REC.BIN"]
    assert len(rcp2) == 208 and rcp2[:4] == b"RCP2"
    assert (zlib.crc32(rcp2[:204]) & 0xFFFFFFFF) == struct.unpack_from("<I", rcp2, 204)[0]

    # T2: Save-mode one-click `+ 存为新预设` (creates slot #8 AND saves fine-tune!)
    uc.mem_write(V139.PRE_CAP_VA, struct.pack("<I", 7))
    uc.mem_write(V139.PRE_SEL_VA, struct.pack("<I", 7))
    uc.mem_write(V139.STATE_VA + V139.S_PRE_RET_B, bytes([1]))
    uc.mem_write(V139.STATE_VA + V139.V2.S_LUT_ON, struct.pack("<I", 1))
    uc.mem_write(V139.STATE_VA + V139.V2.S_FILM, struct.pack("<I", 0))
    _write_ft(uc, (5, 2, 4, 4, 6))                                    # distinctive recipe!
    _press_key(uc, 0x02)                                               # Right/SET (bit 1 = Right, 0x10 = SET!)
    new_cap = struct.unpack("<I", uc.mem_read(V139.PRE_CAP_VA, 4))[0]
    assert new_cap == 8, f"Expected PRE_CAP=8 after one-click save, got {new_cap}"
    w1 = struct.unpack("<I", uc.mem_read(V139.PRESETS_VA + 7 * 8 + 4, 4))[0]
    assert (w1 & 0x01000000) != 0, "Slot 8 MUST be marked valid in ONE click!"
    assert _read_pre(uc, 7) == (5, 2, 4, 4, 6), f"PRE_REC[7] mismatch: {_read_pre(uc, 7)}"

    # T3: Browse-mode `+ 新增预设槽` stays expand-only!
    uc.mem_write(V139.STATE_VA + V139.V2.S_PAGE, struct.pack("<I", 7))
    uc.mem_write(V139.STATE_VA + V139.S_PRE_RET_B, bytes([0]))
    uc.mem_write(V139.PRE_SEL_VA, struct.pack("<I", 8))
    _press_key(uc, 0x02)
    assert struct.unpack("<I", uc.mem_read(V139.PRE_CAP_VA, 4))[0] == 9
    w1_8 = struct.unpack("<I", uc.mem_read(V139.PRESETS_VA + 8 * 8 + 4, 4))[0]
    assert (w1_8 & 0x01000000) == 0, "Browse-mode expand MUST stay empty!"

    # T4: Preset Recall restores saved fine-tune via key_stub_v139!
    uc.mem_write(V139.STATE_VA + V139.V2.S_FILM, struct.pack("<I", 5))
    _write_ft(uc, (3, 3, 3, 3, 0))
    uc.mem_write(V139.PRE_SEL_VA, struct.pack("<I", 7))
    _press_key(uc, 0x02)
    assert _read_ft(uc) == (5, 2, 4, 4, 6), f"Recall failed to restore fine-tune: {_read_ft(uc)}"
    assert struct.unpack("<H", uc.mem_read(V139.PS_DIRTY_SET_VA, 2))[0] == 0x0002

    # T5: Flush RCP2 & Cold-reboot reload
    for _ in range(4):
        V134V._call_arm(uc, V139.REC_IO_VA)
    rcp2_b = st["files"]["A:\\G95REC.BIN"]
    uc.mem_write(V139.REC_BSS_VA, b"\xFF" * V139.REC_BSS_SZ)
    V134V._call_arm(uc, V139.REC_IO_VA)
    assert struct.unpack("<I", uc.mem_read(V139.REC_BSS_VA + V139.RC_LOAD_OK, 4))[0] == 2
    assert _read_pre(uc, 7) == (5, 2, 4, 4, 6)

    # T6: Reset All clears all 25 + 12 slots!
    V134V._call_arm(uc, V139.REC_RESET_VA)
    assert all(_read_rec(uc, i) == (3, 3, 3, 3, 0) for i in range(25))
    assert all(_read_pre(uc, i) == (3, 3, 3, 3, 0) for i in range(12))

    # T7: Multi-Clip GYP1 v3 Gyroflow re-arm!
    bis = 0x7C1C5944
    uc.mem_write(V139.BIS_PTR_BASE_VA + 0x58, struct.pack("<I", bis))
    # Clip 1 (110 ticks -> 16+94)
    uc.mem_write(V139.REC_STATE_VA, struct.pack("<I", 1))
    for i in range(110):
        uc.mem_write(bis + 0x440, struct.pack("<3i", 111, 222, 333))
        assert V134V._call_arm(uc, V139.GYRO_TICK_VA) == 10
        st["tick"] = (st["tick"] - 18524) & 0xFFFFFFFF
    uc.mem_write(V139.REC_STATE_VA, struct.pack("<I", 0))
    for _ in range(11):
        V134V._call_arm(uc, V139.GYRO_TICK_VA)
    g1 = st["files"]["A:\\G95GYRO.BIN"]
    assert len(g1) == 64 + 16 * 432 + 94 * 40
    # Clip 2 (130 ticks -> MUST re-arm and overwrite G95GYRO.BIN with NEW data!)
    uc.mem_write(V139.REC_STATE_VA, struct.pack("<I", 1))
    for i in range(130):
        uc.mem_write(bis + 0x440, struct.pack("<3i", -777, 888, -999))
        assert V134V._call_arm(uc, V139.GYRO_TICK_VA) == 10
        st["tick"] = (st["tick"] - 18524) & 0xFFFFFFFF
    uc.mem_write(V139.REC_STATE_VA, struct.pack("<I", 0))
    for _ in range(11):
        V134V._call_arm(uc, V139.GYRO_TICK_VA)
    g2 = st["files"]["A:\\G95GYRO.BIN"]
    assert len(g2) == 64 + 16 * 432 + 114 * 40
    with tempfile.TemporaryDirectory() as td:
        pb = os.path.join(td, "G95GYRO.BIN")
        open(pb, "wb").write(g2)
        p = GP.parse_gyro_bin(pb)
        assert p["ver"] == 3 and len(p["full"]) == 16 and len(p["cmp"]) == 114
        assert p["cmp"][113]["rt440"] == (-777, 888, -999), "Must hold Clip 2 (latest clip)!"
    print("Gate V13.16-E2E: PASS (T1..T7: real RCP1->RCP2 migration + 1-click Save #8 + Browse expand-only + Recall FT + Cold RCP2 + Reset 25+12 + Multi-clip GYP1 v3)")

    # ---- 4. WYSIWYG Visual Renders (5 PNGs) ----
    os.makedirs(WYS_DIR, exist_ok=True)
    # Seed RCP2 back for visual inspection of Page 7!
    st["files"]["A:\\G95REC.BIN"] = rcp2_b
    uc.mem_write(V139.REC_BSS_VA, b"\xFF" * V139.REC_BSS_SZ)
    V134V._call_arm(uc, V139.REC_IO_VA)
    uc.mem_write(V139.PRESETS_VA, real_cfg[24:120])
    # Mark slot 7 valid for preview
    uc.mem_write(V139.PRESETS_VA + 7 * 8, struct.pack("<II", 1 | (0 << 8) | (10 << 16), 0x01010000))
    uc.mem_write(V139.PRE_CAP_VA, struct.pack("<I", 8))

    uc.mem_write(V139.STATE_VA + V139.V2.S_PAGE, struct.pack("<I", 5))
    uc.mem_write(V139.STATE_VA + V139.V2.S_ROW, struct.pack("<I", 4))
    V138V._render(uc, os.path.join(WYS_DIR, "page5_about.png"))

    # Page 7 Browse, Preset #8 (custom fine-tune!)
    uc.mem_write(V139.STATE_VA + V139.V2.S_PAGE, struct.pack("<I", 7))
    uc.mem_write(V139.STATE_VA + V139.S_PRE_RET_B, bytes([0]))
    uc.mem_write(V139.PRE_SCROLL_VA, struct.pack("<I", 3))
    uc.mem_write(V139.PRE_SEL_VA, struct.pack("<I", 7))
    V138V._render(uc, os.path.join(WYS_DIR, "page7_browse_ft.png"))

    # Page 7 Browse, Preset #2 (default neutral fine-tune!)
    uc.mem_write(V139.REC_BSS_VA + V139.RC_PRE_TAB + 1 * 5, bytes([3, 3, 3, 3, 0]))
    uc.mem_write(V139.PRE_SCROLL_VA, struct.pack("<I", 0))
    uc.mem_write(V139.PRE_SEL_VA, struct.pack("<I", 1))
    V138V._render(uc, os.path.join(WYS_DIR, "page7_browse_def.png"))

    # Page 7 Save mode, `+ 存为新预设`
    uc.mem_write(V139.STATE_VA + V139.S_PRE_RET_B, bytes([1]))
    uc.mem_write(V139.PRE_SCROLL_VA, struct.pack("<I", 3))
    uc.mem_write(V139.PRE_SEL_VA, struct.pack("<I", 8))
    V138V._render(uc, os.path.join(WYS_DIR, "page7_save_add.png"))

    # Page 7 Browse mode, `+ 新增预设槽`
    uc.mem_write(V139.STATE_VA + V139.S_PRE_RET_B, bytes([0]))
    V138V._render(uc, os.path.join(WYS_DIR, "page7_browse_add.png"))

    print("WYSIWYG: rendered 5 PNGs in", WYS_DIR)
    print("ALL NOVA v13.16-zh names+desc VERIFICATION GATES PASS")


if __name__ == "__main__":
    main()
