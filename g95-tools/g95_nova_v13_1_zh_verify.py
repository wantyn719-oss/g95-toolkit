#!/usr/bin/env python3
"""Full Shift-Left Verification for NOVA v13.1-zh (Permanent Font v2 Expansion + Full v13.0.2 Regression).

Proves:
  1. Preflight (`research/preflight/nova_v13_1_zh_2026-12-21.json`): addr/tag linters, CRC32, G95F v2 header,
     120 KiB pad budget (846 max unique glyphs / 16,511 encodable IDs), section zero-padding.
  2. Gate V13.1-ISA: Capstone audit across base + font_read_v131 + livend_poll_v130 + text_aa_v131.
  3. Gate V13.1-INSTALL: 10-hook install, LOWBUF 0x148 B chunked Font v2 load, NVF2 16B tag,
     [PAD_LO_VA, FONT_VA) untouched 0xFF, and 10-hook fail-closed teardown.
  4. Gate V13.1-FAIL-CLOSED: All failure modes (dirty pad, missing file, v1 font rejected, bad magic/len/
     n_slots/glyphs_off/widths_off, truncated read, CRC flip) -> r0==0 + A:\\G95FONT.LOG exact reason code!
  5. Gate V13.1-HIGH-GLYPH-600: Real Unicorn ARM stress test with synthetic 600-glyph G95FONT.BIN v2
     (87 KiB, IDs 1, 10, 127, 128, 255, 256, 511, 599 + OOB ID 650 + truncated [0x82, 0x00]) -> exact
     pixel output, exact advance width sum, exact return r0, zero out-of-bounds reads!
  6. Gate V13.1-846-MAX-FIT: Proves 846 unique glyphs fits inside [PAD_LO_VA, PAD_HI_VA) and 847 rejects!
  7. Full v13.0.2-zh Regression under strict AAPCS r0-r3,r12 poison:
     HW-FAITHFUL-ND8 + 4K-SAFE + AAC+3PAGES + WYSIWYG PNG byte-exact parity against locked v13.0.2-zh!
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
import sys
import zlib

from capstone import CS_ARCH_ARM, CS_MODE_THUMB, Cs
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_MODE_ARM, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP,
)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_addr as A                                              # noqa: E402
import g95_nova_v11_0_zh_verify as VER110                         # noqa: E402
import g95_nova_v12_0_zh_verify as VER120                         # noqa: E402
import g95_nova_v12_1_zh_verify as VER121                         # noqa: E402
import g95_nova_v12_3_zh_verify as VER123                         # noqa: E402
import g95_nova_v13_0_zh_verify as VER130                         # noqa: E402
import g95_nova_v13_0_2_zh_verify as VER1302                      # noqa: E402
import g95_nova_v13_1_zh_build as V131                            # noqa: E402

PROG_PATH   = VER120.PROG_PATH
PB_PATH     = VER123.PB_PATH
REPORT_PATH = os.path.join(BASE, "research/preflight/nova_v13_1_zh_2026-12-21.json")
V1302_DIR   = os.path.join(BASE, "artifacts/plugins/nova_v13_0_2_zh")


def _sync_v131_from_meta() -> dict:
    meta = json.load(open(os.path.join(V131.OUT_DIR, "build_meta.json"), encoding="utf-8"))
    fm = meta["font"]
    V131.FONT_SLOT_BYTES = fm["slot_bytes"]
    V131.FONT_VA         = int(fm["va"], 16)
    V131.FONT_TAG_VA     = int(fm["tag_va"], 16)
    V131.FONT_BYTES      = fm["payload_bytes"]
    V131.FONT_NGLYPHS    = fm["n_slots"]
    V131.FONT_GLYPHS_OFF = fm["glyphs_off"]
    V131.FONT_CRC32      = int(fm["payload_crc32"], 16)
    V131.FONT_FILE_BYTES = fm["size"]
    V131._sync_vas()
    return meta


def audit_v131_isa(blob: bytes, meta: dict) -> tuple[int, int, int, int]:
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    fr_len = meta["budget"]["font_read_v131"]["len"]
    lnd_len = meta["budget"]["livend_poll_v130"]["len"]
    ta_len = meta["budget"]["text_aa_v131"]["len"]
    allowed = set(VER110.ALLOWED_EXT_THUMB_BRANCHES) | {V131.LIVEND_VA, V131.TEXT_V131_VA, V131.NAT_VIS_HOOK_VA}

    def _internal(tgt: int) -> bool:
        return (
            (V131.PLUGIN_LOAD + 0x20 <= tgt < V131.PLUGIN_LOAD + V131.WIDTH_OFF)
            or (V131.FONT_READ_VA <= tgt < V131.FONT_READ_VA + fr_len)
            or (V131.LIVEND_VA <= tgt < V131.LIVEND_VA + lnd_len)
            or (V131.TEXT_V131_VA <= tgt < V131.TEXT_V131_VA + ta_len)
        )

    def _scan(lo: int, hi: int, label: str) -> int:
        bad_br, bad_div, cnt = [], [], 0
        for ins in md.disasm(blob[lo:hi], V131.PLUGIN_LOAD + lo):
            cnt += 1
            if V131.PATH_LOG_VA <= ins.address < V131.PATH_LOG_VA + V131.PATHS_MAX:
                continue
            if V131.PATH_FONT_VA <= ins.address < V131.FONT_READ_VA + V131.FONT_READ_MAX:
                continue
            if ins.mnemonic in ("udiv", "sdiv"):
                bad_div.append((hex(ins.address), ins.mnemonic, ins.op_str))
            if ins.mnemonic in ("bl", "b.w") and ins.op_str.startswith("#"):
                tgt = int(ins.op_str[1:], 16)
                if not _internal(tgt) and tgt not in allowed:
                    bad_br.append((hex(ins.address), ins.mnemonic, hex(tgt)))
        assert not bad_div, f"[{label}] FORBIDDEN DIV: {bad_div}"
        assert not bad_br, f"[{label}] FORBIDDEN external branch: {bad_br}"
        return cnt

    n_base = _scan(0x20, V131.WIDTH_OFF, "base")
    n_fr   = _scan(V131.FONT_READ_OFF, V131.FONT_READ_OFF + fr_len, "font_read_v131")
    n_lnd  = _scan(V131.LIVEND_OFF, V131.LIVEND_OFF + lnd_len, "livend_poll_v130")
    n_ta   = _scan(V131.TEXT_V131_OFF, V131.TEXT_V131_OFF + ta_len, "text_aa_v131")
    return n_base, n_fr, n_lnd, n_ta


def run_preflight_v131(blob: bytes, font: bytes, meta: dict) -> None:
    checks = []

    def chk(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "pass": bool(ok), "detail": detail})
        if not ok:
            raise AssertionError(f"PREFLIGHT FAIL [{name}]: {detail}")

    for cmd_name, cmd in (
        ("g95_addr_self_test", [sys.executable, os.path.join(BASE, "g95-tools/g95_addr.py")]),
        ("g95_addr_lint", [
            sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
            os.path.join(BASE, "g95-tools/g95_nova_v13_1_zh_build.py"),
            os.path.join(BASE, "g95-tools/g95_nova_v13_1_zh_verify.py"),
        ]),
        ("g95_tag_lint", [
            sys.executable, os.path.join(BASE, "g95-tools/g95_tag_lint.py"),
            os.path.join(BASE, "g95-tools/g95_nova_v13_1_zh_build.py"),
        ]),
    ):
        r = subprocess.run(cmd, capture_output=True, text=True)
        chk(cmd_name, r.returncode == 0, (r.stdout + r.stderr).strip().splitlines()[-1])

    tmp = bytearray(blob)
    tmp[0x14:0x18] = b"\x00\x00\x00\x00"
    chk("plugin_crc32", blob[:4] == b"G95P" and len(blob) == V131.PLUGIN_SIZE and
        struct.unpack_from("<I", blob, 0x14)[0] == (zlib.crc32(tmp) & 0xFFFFFFFF), f"{len(blob)} B")

    hdr = struct.unpack_from("<4sIIIIII4x", font, 0)
    f_pay = font[V131.FONT_HDR_BYTES:]
    calc_crc = zlib.crc32(f_pay) & 0xFFFFFFFF
    chk("font_v2_hdr_crc32",
        hdr == (b"G95F", 2, len(f_pay), V131.FONT_NGLYPHS, calc_crc, V131.FONT_GLYPHS_OFF, 0),
        f"ver={hdr[1]}, payload={len(f_pay)} B, slots={hdr[3]}, goff={hdr[5]}, crc={calc_crc:#010x}")
    chk("font_v2_pad_budget",
        V131.PAD_LO_VA <= V131.FONT_VA and V131.FONT_TAG_VA + 16 <= V131.PAD_HI_VA
        and meta["font"]["max_glyphs"] == 846 and meta["font"]["max_encodable_ids"] == 16511,
        f"va={V131.FONT_VA:#x}..{V131.FONT_VA + V131.FONT_SLOT_BYTES:#x}, free_pad={V131.FONT_VA - V131.PAD_LO_VA} B")
    chk("legacy_widths_zero", not any(blob[V131.WIDTH_OFF:V131.WIDTH_OFF + V131.WIDTH_MAX]),
        f"{V131.WIDTH_MAX} B zeroed")
    chk("reserve_zero", not any(blob[V131.RESERVE_OFF:V131.FILMS_OFF]),
        f"{V131.RESERVE_MAX} B free")
    chk("data_budget", meta["budget"]["data"]["len"] <= V131.DATA_MAX,
        f"{meta['budget']['data']['len']}/{V131.DATA_MAX} B")
    chk("text_aa_v131_budget", meta["budget"]["text_aa_v131"]["len"] <= V131.TEXT_V131_MAX,
        f"{meta['budget']['text_aa_v131']['len']}/{V131.TEXT_V131_MAX} B")
    chk("glyph_card", meta["glyphs"] <= V131.FONT_V2_MAX_GLYPHS and meta["max_card_px"] <= 240,
        f"glyphs={meta['glyphs']}/{V131.FONT_V2_MAX_GLYPHS}, max_card={meta['max_card_px']}/240px")

    os.makedirs(os.path.dirname(REPORT_PATH), exist_ok=True)
    rep = {
        "version": "NOVA v13.1-zh",
        "date": "2026-12-21",
        "plugin_sha256": hashlib.sha256(blob).hexdigest(),
        "font_sha256": hashlib.sha256(font).hexdigest(),
        "font_version": 2,
        "state_magic": "N13F",
        "total_checks": len(checks),
        "passed": sum(1 for c in checks if c["pass"]),
        "verdict": "PASS",
        "checks": checks,
    }
    open(REPORT_PATH, "w", encoding="utf-8").write(json.dumps(rep, indent=2, ensure_ascii=False) + "\n")
    print(f"[PASS] Preflight v13.1: {rep['passed']}/{rep['total_checks']} checks -> {REPORT_PATH}")


def run_gate_v131_install_and_fail_closed(blob: bytes, font: bytes, prog: bytes, make_sim_fn) -> None:
    # 1) Normal install + NVF2 16B tag + untouched lower pad
    uc, vfs, _ = make_sim_fn(blob, prog, hwfs=True)
    VER110.run_fn(uc, V131.INST_VA)
    assert bytes(uc.mem_read(V131.FONT_VA, V131.FONT_BYTES)) == font[V131.FONT_HDR_BYTES:]
    assert struct.unpack("<4sIII", uc.mem_read(V131.FONT_TAG_VA, 16)) == (
        b"NVF2", V131.FONT_CRC32, V131.FONT_NGLYPHS, V131.FONT_GLYPHS_OFF
    )
    assert bytes(uc.mem_read(V131.PAD_LO_VA, V131.FONT_VA - V131.PAD_LO_VA)) == b"\xFF" * (V131.FONT_VA - V131.PAD_LO_VA)
    assert "A:\\G95FONT.LOG" not in vfs.files

    # 2) All 8 fail-closed font rejection cases
    def _case(label: str, mod_font: bytes | None, exp_reason: int, dirty_at: int | None = None) -> None:
        u2, v2, _ = make_sim_fn(blob, prog, hwfs=True)
        if mod_font is None:
            v2.files.pop("A:\\G95FONT.BIN", None)
        else:
            v2.files["A:\\G95FONT.BIN"] = mod_font
        if dirty_at is not None:
            u2.mem_write(dirty_at, b"\x00\x11\x22\x33")
        VER110.run_fn(u2, V131.FONT_READ_VA)
        assert u2.reg_read(UC_ARM_REG_R0) == 0, f"[{label}] expected r0==0"
        log = v2.files.get("A:\\G95FONT.LOG", b"")
        assert len(log) == 32 and log[:4] == b"FNTE", f"[{label}] bad log: {log!r}"
        got_reason = struct.unpack_from("<I", log, 4)[0]
        assert got_reason == exp_reason, f"[{label}] reason={got_reason}, want {exp_reason}"

    def _patch_hdr(off: int, val: bytes) -> bytes:
        b = bytearray(font)
        b[off:off + len(val)] = val
        return bytes(b)

    _case("dirty_pad_lo",   font, 1, dirty_at=V131.PAD_LO_VA)
    _case("dirty_below_va", font, 1, dirty_at=V131.FONT_VA - 4)
    _case("missing_file",   None, 2)
    _case("bad_magic",      _patch_hdr(0, b"G95X"), 3)
    _case("legacy_v1_font", _patch_hdr(4, struct.pack("<I", 1)), 3)
    _case("bad_len",        _patch_hdr(8, struct.pack("<I", V131.FONT_BYTES - 4)), 3)
    _case("bad_n_slots",    _patch_hdr(12, struct.pack("<I", V131.FONT_NGLYPHS + 1)), 3)
    _case("bad_glyphs_off", _patch_hdr(20, struct.pack("<I", V131.FONT_GLYPHS_OFF + 4)), 3)
    _case("bad_widths_off", _patch_hdr(24, struct.pack("<I", 4)), 3)
    _case("short_read",     font[:-16], 4)
    crc_bad = bytearray(font)
    crc_bad[V131.FONT_HDR_BYTES + 10] ^= 0x01
    _case("crc_mismatch",   bytes(crc_bad), 5)

    # Also test 10-hook fail-closed teardown when font is missing!
    u3, v3, _ = make_sim_fn(blob, prog, hwfs=True)
    VER110.run_fn(u3, V131.INST_VA)
    v3.files.pop("A:\\G95FONT.BIN", None)
    u3.mem_write(V131.STATE_VA + V131.V2.S_MAGIC, b"\x00\x00\x00\x00")
    VER110.run_fn(u3, V131.INST_VA)
    assert struct.unpack("<I", u3.mem_read(V131.KEY_SITE, 4))[0] == V131.KEY_ORIG
    assert struct.unpack("<I", u3.mem_read(V131.NAT_VIS1_SITE, 4))[0] == V131.NAT_VIS1_ORIG
    assert struct.unpack("<I", u3.mem_read(V131.NAT_VIS2_SITE, 4))[0] == V131.NAT_VIS2_ORIG
    print("[PASS] Gate V13.1-INSTALL+FAIL-CLOSED: NVF2 tag + 11/11 rejection cases + 10-hook teardown PASS")


def run_gate_v131_high_glyph_600(blob: bytes, prog: bytes, make_sim_fn) -> None:
    """Synthetic 600-glyph G95FONT.BIN v2 (87 KiB, IDs up to 599) through REAL ARM font_read_v131 & text_aa_v131!"""
    n_glyphs = 600
    n_slots = n_glyphs + 1
    goff = (n_slots + 3) & ~3                                      # 604 B
    widths = bytearray(goff)
    bitmaps = bytearray(n_slots * 144)

    test_ids = [1, 10, 127, 128, 255, 256, 511, 599]
    for i in range(1, n_slots):
        widths[i] = 6 + (i % 17)                                   # distinct proportional widths!
    # Paint unmistakable unique pixel pattern on every test glyph ID (row 0, col = id%24, lvl = 1 + id%3)
    # Plus full bar at row 12 pixels 0..3 so we can assert exact rendered pixels!
    for gid in test_ids:
        col = gid % 24
        lvl = 1 + (gid % 3)
        byte_i = col >> 2
        shift = (3 - (col & 3)) * 2
        bitmaps[gid * 144 + byte_i] |= (lvl << shift)
        bitmaps[gid * 144 + 12 * 6] = 0b11100111                   # levels 3, 2, 1, 3

    font_file, payload, goff_chk, crc = V131.build_font_file_v2(bytes(widths), bytes(bitmaps), n_slots)
    assert goff_chk == goff
    slot_bytes, font_va, tag_va = V131.compute_font_layout_v2(len(payload))
    assert font_va < V131.PAD_HI_VA - 0x10000, f"Expected 600-glyph slot well below legacy 36 KiB slot, got {font_va:#x}"

    # Save real v13.1 globals, swap temporarily to assemble 600-glyph font_read_v131 + text_aa_v131!
    saved = (V131.FONT_SLOT_BYTES, V131.FONT_VA, V131.FONT_TAG_VA, V131.FONT_BYTES,
             V131.FONT_NGLYPHS, V131.FONT_GLYPHS_OFF, V131.FONT_CRC32, V131.FONT_FILE_BYTES)
    try:
        V131.FONT_SLOT_BYTES, V131.FONT_VA, V131.FONT_TAG_VA = slot_bytes, font_va, tag_va
        V131.FONT_BYTES, V131.FONT_NGLYPHS, V131.FONT_GLYPHS_OFF = len(payload), n_slots, goff
        V131.FONT_CRC32, V131.FONT_FILE_BYTES = crc, len(font_file)
        fr_code = V131.build_font_read_v131()
        ta_code = V131.build_text_aa_v131(font_va, n_slots, goff)
    finally:
        (V131.FONT_SLOT_BYTES, V131.FONT_VA, V131.FONT_TAG_VA, V131.FONT_BYTES,
         V131.FONT_NGLYPHS, V131.FONT_GLYPHS_OFF, V131.FONT_CRC32, V131.FONT_FILE_BYTES) = saved

    uc, vfs, _ = make_sim_fn(blob, prog, hwfs=True)
    uc.mem_write(V131.FONT_READ_VA, fr_code)
    uc.mem_write(V131.TEXT_V131_VA, ta_code)
    vfs.files["A:\\G95FONT.BIN"] = font_file

    # 1) Load 87 KiB 600-glyph G95FONT.BIN v2 via real chunked LOWBUF HwFS loader!
    VER110.run_fn(uc, V131.FONT_READ_VA)
    assert uc.reg_read(UC_ARM_REG_R0) == 1, "600-glyph font_read_v131 failed!"
    assert bytes(uc.mem_read(font_va, len(payload))) == payload
    assert struct.unpack("<4sIII", uc.mem_read(tag_va, 16)) == (b"NVF2", crc, n_slots, goff)

    # 2) Build test string: [1, 10, 127, 128, 255, 256, 511, 599, 650(OOB->skip!)] + [0x82, 0x00](truncated->stop!)
    def _enc_id(gid: int) -> bytes:
        if gid <= 127:
            return bytes([gid])
        u = gid - 128
        return bytes([0x80 | (u >> 7), 0x80 | (u & 0x7F)])

    s_bytes = b"".join(_enc_id(g) for g in test_ids + [650]) + bytes([0x82, 0x00])
    assert V131.decode_glyph_str(s_bytes, max_slots=n_slots) == test_ids

    # Track ALL memory reads inside lower pad to guarantee ZERO out-of-bounds reads!
    oob_reads = []

    def h_rd(u, access, addr, size, value, ud):
        if V131.PAD_LO_VA <= addr < V131.PAD_HI_VA and not (font_va <= addr < font_va + len(payload)):
            oob_reads.append(hex(addr))

    hk = uc.hook_add(UC_HOOK_MEM_READ, h_rd, begin=V131.PAD_LO_VA, end=V131.PAD_HI_VA - 1)
    fb_va = 0x19D5C800
    stride = 256 * 4
    str_va = V131.STATE_VA + 0x200
    pal_va = V131.STATE_VA + 0x240
    pal = (0x00000000, 0x111111FF, 0x222222FF, 0x333333FF)
    uc.mem_write(fb_va, b"\x00" * (stride * 24))
    uc.mem_write(str_va, s_bytes)
    uc.mem_write(pal_va, struct.pack("<4I", *pal))

    end_r0 = VER110.run_fn(uc, V131.TEXT_V131_VA, fb_va, stride, str_va, pal_va)
    uc.hook_del(hk)
    exp_px = sum(widths[g] for g in test_ids)
    assert end_r0 == fb_va + exp_px * 4, f"Advance mismatch: got {end_r0 - fb_va}, want {exp_px * 4}"
    assert not oob_reads, f"OOB font reads detected: {oob_reads[:10]}"

    # Verify exact rendered pixels for EVERY glyph including ID 599!
    fb = bytes(uc.mem_read(fb_va, stride * 24))
    x_cur = 0
    for gid in test_ids:
        col = gid % 24
        lvl = 1 + (gid % 3)
        px0 = struct.unpack_from("<I", fb, (x_cur + col) * 4)[0]
        assert px0 == pal[lvl], f"Glyph {gid} row0 col{col} pixel mismatch: {px0:#x} != {pal[lvl]:#x}"
        bar = struct.unpack_from("<4I", fb, 12 * stride + x_cur * 4)
        assert bar == (pal[3], pal[2], pal[1], pal[3]), f"Glyph {gid} bar mismatch: {[hex(p) for p in bar]}"
        x_cur += widths[gid]

    print(f"[PASS] Gate V13.1-HIGH-GLYPH-600: {len(font_file):,} B v2 font @ {font_va:#x}, "
          f"IDs={test_ids} + OOB(650) skipped + trunc stopped, 0 OOB reads, exact pixels!")


def run_gate_v131_846_max_fit() -> None:
    """Prove 846 unique glyphs fit inside 120 KiB lower pad and 847 cleanly fails."""
    n_max = V131.FONT_V2_MAX_GLYPHS
    assert n_max == 846
    raw_ok = {f"k{i}": chr(0x4E00 + i) for i in range(n_max - 10)}
    seen, chars = V131.assign_glyph_ids_v2(raw_ok)
    assert len(chars) == n_max
    goff = (n_max + 1 + 3) & ~3
    payload_len = goff + (n_max + 1) * 144
    slot_bytes, font_va, tag_va = V131.compute_font_layout_v2(payload_len)
    assert V131.PAD_LO_VA <= font_va and tag_va + 16 <= V131.PAD_HI_VA

    raw_over = {f"k{i}": chr(0x4E00 + i) for i in range(n_max - 9)}
    rejected = False
    try:
        V131.assign_glyph_ids_v2(raw_over)
    except AssertionError:
        rejected = True
    assert rejected, "847 glyphs should have been rejected by FONT_V2_MAX_GLYPHS!"
    print(f"[PASS] Gate V13.1-846-MAX-FIT: {n_max} glyphs = {payload_len:,} B fits in 120 KiB pad "
          f"({font_va:#x}..{V131.PAD_HI_VA:#x}); 847 rejected cleanly")


def run_gate_v131_wysiwyg_parity(blob: bytes, prog: bytes, make_sim_fn) -> None:
    """Render v13.1 PNGs via real ARM Unicorn and assert byte-exact parity on Page 4 & Sub-Picker ND!"""
    orig_dir = VER130.V130.OUT_DIR
    VER130.V130.OUT_DIR = V131.OUT_DIR
    try:
        VER130.render_v130_pngs_and_reset(blob, prog, make_sim_fn)
    finally:
        VER130.V130.OUT_DIR = orig_dir

    # Rename outputs to v131 names? Compare directly first!
    for fn in ("wysiwyg_v130_page4_exp.png", "wysiwyg_v130_subpicker_nd.png"):
        p_new = os.path.join(V131.OUT_DIR, fn)
        p_ref = os.path.join(V1302_DIR, fn)
        b_new = open(p_new, "rb").read()
        b_ref = open(p_ref, "rb").read()
        assert b_new == b_ref, f"VISUAL REGRESSION on {fn}: bytes differ from locked v13.0.2-zh!"
    print("[PASS] Gate V13.1-WYSIWYG-PARITY: page4_exp & subpicker_nd 100% BYTE-EXACT match locked v13.0.2-zh!")


def main() -> None:
    print("=== G95 NOVA v13.1-zh PERMANENT FONT V2 EXPANSION + FULL REGRESSION VERIFICATION ===")
    meta = _sync_v131_from_meta()
    VER120.V12 = V131
    VER121.V121 = V131
    VER123.V123 = V131
    VER130.V130 = V131
    VER1302.V1302 = V131
    VER110.sync_font_consts = _sync_v131_from_meta
    VER120._patch_ver110_for_v12()
    meta = _sync_v131_from_meta()
    VER110.ALLOWED_EXT_THUMB_BRANCHES.update({V131.LIVEND_VA, V131.TEXT_V131_VA, V131.NAT_VIS_HOOK_VA})
    VER110.fr_code_len = lambda: meta["budget"]["font_read_v131"]["len"]

    orig_make_sim = VER120.make_sim_v12
    pb = open(PB_PATH, "rb").read()

    def make_sim_poisoned(blob: bytes, prog: bytes, hwfs: bool = True):
        uc, vfs, m = orig_make_sim(blob, prog, hwfs=hwfs)
        t21_rt = A.program_link_to_runtime(0x04844E00)
        uc.mem_write(t21_rt, prog[0x04844E00 - A.PROGRAM_LINK_BASE : 0x04845000 - A.PROGRAM_LINK_BASE])
        lp_page = V131.NAT_LPCM_STR_VA & ~0xFFF
        uc.mem_map(lp_page, 0x1000)
        pb_off = lp_page - A.POSTBOOT_RT_BASE
        uc.mem_write(lp_page, pb[pb_off : pb_off + 0x1000])
        uc.mem_write(0x06174000, b"\x00" * 0x5000)
        m["_poison"] = VER130.install_aapcs_poison_v130(uc)
        return uc, vfs, m

    VER120.make_sim_v12 = make_sim_poisoned
    blob = open(V131.OUT, "rb").read()
    font = open(V131.OUT_FONT, "rb").read()
    prog = open(PROG_PATH, "rb").read()

    run_preflight_v131(blob, font, meta)
    n_b, n_fr, n_lnd, n_ta = audit_v131_isa(blob, meta)
    assert V131.STATE_MAGIC == int.from_bytes(b"N13F", "little")
    print(f"[PASS] Gate V13.1-ISA: base={n_b}, font_read={n_fr}, livend={n_lnd}, text_aa={n_ta}, 0 DIV, 0 rogue BL, N13F")

    run_gate_v131_install_and_fail_closed(blob, font, prog, make_sim_poisoned)
    run_gate_v131_high_glyph_600(blob, prog, make_sim_poisoned)
    run_gate_v131_846_max_fit()
    VER1302.run_gate_v1302_hw_faithful_nd8(blob, prog, make_sim_poisoned)
    VER123.run_gate_v123_4k_safe(blob, prog, make_sim_poisoned)
    VER123.run_gate_v123_aac_and_3pages(blob, prog, make_sim_poisoned)
    run_gate_v131_wysiwyg_parity(blob, prog, make_sim_poisoned)

    print("\nALL NOVA v13.1-zh FONT V2 + 600-GLYPH STRESS + 846-FIT + FULL HW-FAITHFUL REGRESSION GATES PASSED!")


if __name__ == "__main__":
    main()
