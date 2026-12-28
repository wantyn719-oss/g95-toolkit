#!/usr/bin/env python3
"""Comprehensive Verifier for NOVA v13.4-zh (GX80 fam 0..4 + req-bit-only + scaled tone + DBG1 + GYP1 v2).

Rules 13, 14, 15:
  - Preflight v13.4 (addr/addr_lint/tag_lint, CRC32, Font v2, ROM parity, guard bands, zeroed reserves)
  - Gate V13.4-ISA (Capstone audit: 0 DIV, 0 rogue BL, exact 21/21 key_stub BL order, N13I)
  - Gate V13.4-FILM-APPLY-E2E (Real ARM film_apply_v134 in Unicorn w/ AAPCS poison: fam 0..4 edited & 5..10 ROM,
      PS_DIRTY_SET untouched & PS_DIRTY_REQ|=1, ALL 43 tone recs incl. rec[0] sum_y=29568 bit-exact & lossless!)
  - Gate V13.4-DBG-DUMP-E2E (Real ARM dbg_dump_v134 w/ HwFS LOWBUF: boot snapshot + post-apply overwrite,
      REC_STATE!=0 pause, exact pre/post PS_FAM[0]/PS_DESC/dirty/BIS/fa/fb layout!)
  - Gate V13.4-KEY-NAV (Real ARM key_stub_v134 + real film_apply_v134 across P1R5->P9->SP8/12->Save->LEFT->Reset)
  - Gate V13.4-GYRO-E2E (Real ARM gyro_tick_v134: 16-tick still rejected & 0xFF restored; >=100-tick captured as
      GYP1 v2; unfiltered raw_ptr58=0x7C015000 & raw_ptr5c logged without dereferencing; valid ptr + .gcsv parse!)
  - Gate V13.4-WYSIWYG (Real ARM draw_v134 + text_aa_v131 PNG renders for visual inspection)
"""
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
from PIL import Image
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
    UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8,
    UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11, UC_ARM_REG_R12, UC_ARM_REG_SP,
)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_addr as A                                              # noqa: E402
import g95_gyro_probe_parse as GP                                 # noqa: E402
import g95_nova_v13_4_zh_build as V134                            # noqa: E402

IMG_PATH  = V134.OUT
FONT_PATH = V134.OUT_FONT
META_PATH = os.path.join(V134.OUT_DIR, "build_meta.json")
PROG_PATH = os.path.join(BASE, "firmware/decoded/03_program.bin")
WYS_DIR   = os.path.join(V134.OUT_DIR, "wysiwyg")
PREFLIGHT = os.path.join(BASE, "research/preflight/nova_v13_4_zh_2026-12-21.json")

STOP_VA = 0x09000000
SP_INIT = 0x08F00000
FB_VA   = 0x19D5C800
STRIDE  = V134.PANEL_STRIDE


def _sha(p: str) -> str:
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def run_preflight(meta: dict, img: bytes, font: bytes, prog: bytes) -> dict:
    checks = []

    def chk(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "pass": bool(ok), "detail": detail})
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" ({detail})" if detail else ""))
        if not ok:
            raise AssertionError(f"Preflight FAIL: {name}: {detail}")

    r_addr = subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_addr.py")], capture_output=True, text=True)
    chk("g95_addr", r_addr.returncode == 0, "self-test PASS")
    r_lint = subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
                             os.path.join(BASE, "g95-tools/g95_nova_v13_4_zh_build.py")], capture_output=True, text=True)
    chk("g95_addr_lint", r_lint.returncode == 0, (r_lint.stdout + r_lint.stderr).strip()[:120])
    r_tag = subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_tag_lint.py"),
                            os.path.join(BASE, "g95-tools/g95_nova_v13_4_zh_build.py")], capture_output=True, text=True)
    chk("g95_tag_lint", r_tag.returncode == 0, (r_tag.stdout + r_tag.stderr).strip()[:120])

    magic, ver, sz, entry, load_va, stored_crc, f1, f2 = struct.unpack_from("<4sIIIIIII", img, 0)
    z = bytearray(img)
    struct.pack_into("<I", z, 0x14, 0)
    calc_crc = zlib.crc32(z) & 0xFFFFFFFF
    chk("plugin_hdr_crc32",
        magic == b"G95P" and sz == len(img) == 131024 and load_va == V134.PLUGIN_LOAD and calc_crc == stored_crc,
        f"crc={stored_crc:08x}")

    fm, fv, fpay_len, fnslots, fcrc, fgoff, fwoff = struct.unpack_from("<4sIIIIII", font, 0)
    fpay = font[0x20:]
    chk("font_v2_hdr_crc32",
        fm == b"G95F" and fv == 2 and fpay_len == len(fpay) and (zlib.crc32(fpay) & 0xFFFFFFFF) == fcrc
        and fwoff == 0 and fnslots <= V134.FONT_V2_MAX_SLOTS,
        f"{fnslots - 1}/{V134.FONT_V2_MAX_GLYPHS} glyphs, crc={fcrc:08x}")

    fam_prog = prog[V134.PS_FAM_LINK_VA - 0x04000000 : V134.PS_FAM_LINK_VA - 0x04000000 + V134.PS_FAM_BYTES]
    desc_prog = prog[V134.PS_DESC_LINK_VA - 0x04000000 : V134.PS_DESC_LINK_VA - 0x04000000 + V134.PS_DESC_BYTES]
    chk("ps_fam_rom_exact", img[V134.PS_FAM_ROM_OFF : V134.PS_FAM_ROM_OFF + V134.PS_FAM_BYTES] == fam_prog)
    chk("ps_desc_rom_exact", img[V134.PS_DESC_ROM_OFF : V134.PS_DESC_ROM_OFF + V134.PS_DESC_BYTES] == desc_prog)
    chk("ps_fam_edit_count_5", V134.PS_FAM_EDIT_COUNT == 5 and meta["film_finetune"]["ps_dirty_set_written"] is False)
    chk("film_tab_scaled_37", meta["film_finetune"]["scaled_tone_recs"] == 37, f"max_sum_y={meta['film_finetune']['max_sum_y']}")

    gp = meta["gyro_probe"]
    font_va = int(meta["font"]["va"], 16)
    buf_va = int(gp["buf_va"], 16)
    clr = int(gp["clr_bytes"])
    chk("gyro_buf_guards",
        buf_va >= V134.PAD_LO_VA + 256 and buf_va + clr <= font_va - 0x800 and clr >= V134.GYRO_TOTAL_MAX,
        f"lo={buf_va - V134.PAD_LO_VA} B, hi={font_va - (buf_va + clr)} B, min_ticks={V134.GYRO_MIN_FULL_TICKS}")
    chk("gyro_bss_zeroed", not any(img[V134.GYRO_BSS_OFF : V134.GYRO_BSS_OFF + V134.GYRO_BSS_MAX]))
    chk("dbg_bss_zeroed", not any(img[V134.DBG_BSS_OFF : V134.DBG_BSS_OFF + V134.DBG_BSS_MAX]))
    chk("ps_cbuf_zeroed", not any(img[V134.PS_CBUF_OFF : V134.PS_CBUF_OFF + V134.PS_CBUF_BYTES]))
    chk("reserve_zeroed", not any(img[V134.RESERVE_OFF : V134.FILMS_OFF]), f"free={meta['reserve_free']} B")
    chk("gyro_dbg_paths_nul",
        img[V134.GYRO_PATH_OFF : V134.GYRO_PATH_OFF + len(V134.PATH_GYRO)] == V134.PATH_GYRO
        and img[V134.DBG_PATH_OFF : V134.DBG_PATH_OFF + len(V134.PATH_DBG)] == V134.PATH_DBG)
    chk("max_card_px", meta["max_card_px"] <= 240, f"{meta['max_card_px']}/240 ({meta['max_card_key']})")

    rep = {"version": "NOVA v13.4-zh", "date": "2026-12-21", "sha256": _sha(IMG_PATH),
           "font_sha256": _sha(FONT_PATH), "passed": len(checks), "total": len(checks), "checks": checks}
    os.makedirs(os.path.dirname(PREFLIGHT), exist_ok=True)
    open(PREFLIGHT, "w", encoding="utf-8").write(json.dumps(rep, indent=2, ensure_ascii=False) + "\n")
    print(f"Preflight v13.4: {len(checks)}/{len(checks)} PASS -> {PREFLIGHT}")
    return rep


def run_isa_audit(img: bytes, meta: dict) -> None:
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    allowed_bls = {
        V134.FS_PARSE, V134.FS_OPEN, V134.FS_WRITE, V134.FS_CLOSE, V134.FS_FLUSH,
        V134.FS_WRITE_VA, V134.GYRO_TICK_VA, V134.DBG_DUMP_VA, V134.BG_V132_VA,
        V134.FILM_APPLY_VA, V134.LIVEND_VA, V134.VID_APPLY_VA, V134.AE_NIGHT_VA,
        V134.REDRAW_VA, V134.ERASE_VA, V134.VIS_REAP_VA, V134.KEY_TARGET,
        V134.TEXT_VA, V134.TEXT_V131_VA, V134.TOGGLE_VA, V134.FMT_U32_VA,
    }
    key_bls = []
    for name in ("bg_task_tramp", "bg_task_v134", "gyro_tick_v134", "dbg_dump_v134", "film_apply_v134", "draw_v134", "key_stub_v134"):
        b = meta["budget"][name]
        off = int(b["off"], 16)
        va = V134.PLUGIN_LOAD + off
        code = img[off : off + b["len"]]
        insns = list(md.disasm(code, va))
        assert len(insns) > 0, f"Empty disasm for {name}"
        for ins in insns:
            assert ins.mnemonic not in ("udiv", "sdiv"), f"Forbidden DIV in {name} @ {ins.address:#x}"
            if ins.mnemonic in ("bl", "b.w"):
                tgt = int(ins.op_str.lstrip("#"), 0)
                if not (va <= tgt < va + b["len"]):
                    assert tgt in allowed_bls, f"Rogue {ins.mnemonic} in {name} @ {ins.address:#x}: {tgt:#x}"
                if name == "key_stub_v134" and ins.mnemonic == "bl":
                    key_bls.append(tgt)
    expected_key_bls = [
        V134.KEY_TARGET, V134.ERASE_VA, V134.VIS_REAP_VA, V134.REDRAW_VA, V134.LIVEND_VA,
        V134.REDRAW_VA, V134.ERASE_VA, V134.REDRAW_VA,
        V134.VID_APPLY_VA, V134.VID_APPLY_VA, V134.VID_APPLY_VA, V134.AE_NIGHT_VA, V134.FILM_APPLY_VA,
        V134.VID_APPLY_VA, V134.LIVEND_VA, V134.FILM_APPLY_VA, V134.VID_APPLY_VA, V134.AE_NIGHT_VA,
        V134.REDRAW_VA, V134.ERASE_VA, V134.VIS_REAP_VA,
    ]
    assert key_bls == expected_key_bls, f"key_stub BL mismatch:\n  got ={[hex(x) for x in key_bls]}\n  want={[hex(x) for x in expected_key_bls]}"
    print("Gate V13.4-ISA: PASS (7 sections, 0 DIV, 0 rogue BL, exact 21/21 key_stub BL order, N13I)")


def _py_tune_q14(y: int, c: int, h: int, sh: int) -> int:
    if y < 0: y = 0
    if y > 16384: y = 16384
    if c:
        s = ((((y - 7373) * y) >> 14) * (16384 - y)) >> 14
        y += ((s * c * 2) * 1311) >> 16
        y = max(0, min(16384, y))
    if sh:
        n = 16384 - y
        s = (((((y * n) >> 14) * n) >> 14) * n) >> 14
        y += ((s * sh * 3) * 1311) >> 16
        y = max(0, min(16384, y))
    if h:
        n = 16384 - y
        s = (((((y * y) >> 14) * y) >> 14) * n) >> 14
        y += ((s * h * 3) * 1311) >> 16
        y = max(0, min(16384, y))
    return y


def _py_expected_ps_v134(prog: bytes, cont_idx: int, hi_idx: int, shad_idx: int, sat_idx: int, hsl_idx: int):
    fam = bytearray(prog[V134.PS_FAM_LINK_VA - 0x04000000 : V134.PS_FAM_LINK_VA - 0x04000000 + V134.PS_FAM_BYTES])
    if sat_idx != 3:
        pct = 100 + (sat_idx - 3) * 10
        for f in range(V134.PS_FAM_EDIT_COUNT):
            base = f * V134.PS_FAM_SIZE
            for i in range(8):
                v = struct.unpack_from("<H", fam, base + 0x10 + 2 * i)[0]
                nv = min(255, ((v * pct) * 5243) >> 19)
                struct.pack_into("<H", fam, base + 0x10 + 2 * i, nv)
    if 1 <= hsl_idx <= 5:
        ms, mh = V134.HSL_PRESETS[hsl_idx]
        for f in range(V134.PS_FAM_EDIT_COUNT):
            base = f * V134.PS_FAM_SIZE
            for sec in range(16):
                b = V134.HSL_BAND_MAP[sec]
                sc = 100 + ms[b]
                dh = mh[b]
                for tbl in (0x40, 0x60):
                    for k in range(2):
                        idx = base + tbl + 2 * sec + k
                        fam[idx] = min(255, ((fam[idx] * sc) * 5243) >> 19)
                for tbl in (0x80, 0xA0):
                    for k in range(2):
                        idx = base + tbl + 2 * sec + k
                        sv = fam[idx] - 256 if fam[idx] >= 128 else fam[idx]
                        fam[idx] = max(-128, min(127, sv + dh)) & 0xFF

    desc = prog[V134.PS_DESC_LINK_VA - 0x04000000 : V134.PS_DESC_LINK_VA - 0x04000000 + V134.PS_DESC_BYTES]
    uniq = sorted({p for r in range(V134.PS_DESC_ROWS) for p in struct.unpack_from("<4I", desc, r * 24 + 4) if p})
    c, h, sh = (cont_idx - 3) * 14, (hi_idx - 3) * 14, (shad_idx - 3) * 14
    recs = {}
    if c or h or sh:
        for idx, comm in enumerate(uniq):
            link_off = A.program_common_to_runtime(comm) - 0x7FE80000 - 0x04000000
            raw = prog[link_off : link_off + 42]
            sum_y = sum(raw[14 + k] << 5 for k in range(28))
            my_val = sum_y if sum_y > 16384 else 0
            inv_q14 = (16384 << 14) // sum_y if my_val else 16384
            out = bytearray(42)
            out[:14] = raw[:14]
            ry = 0
            acc = 0
            for i in range(28):
                ry += raw[14 + i] << 5
                u = ((ry * inv_q14 + 8192) >> 14) if my_val else ry
                tu = _py_tune_q14(u, c, h, sh)
                ty = ((tu * my_val + 8192) >> 14) if my_val else tu
                t = (ty + 16) >> 5
                d = max(0, min(255, t - acc))
                out[14 + i] = d
                acc += d
            recs[idx] = bytes(out)
    return bytes(fam), desc, uniq, recs


def _make_full_emu(img: bytes, font: bytes, prog: bytes, meta: dict) -> tuple[Uc, dict]:
    font_va = int(meta["font"]["va"], 16)
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(0x847A0000, 0x60000)
    uc.mem_write(0x847A0000, b"\xFF" * 0x20000)
    uc.mem_write(V134.PLUGIN_LOAD, img)
    uc.mem_write(font_va, font[0x20:])
    uc.mem_write(int(meta["font"]["tag_va"], 16), b"NVF2")

    uc.mem_map(0x844F0000, 0x10000)
    uc.mem_write(0x844F0000, prog[0x00670000 : 0x00680000])

    uc.mem_map(0x84340000, 0x10000)
    uc.mem_map(0x84160000, 0x10000)
    uc.mem_map(0x841F0000, 0x10000)
    uc.mem_map(0x84240000, 0x10000)
    uc.mem_map(0x03EA0000, 0x20000)
    uc.mem_map(0x03F10000, 0x10000)                               # PS_OVR_FLAG_VA (0x03F155CC)
    uc.mem_map(0x05EC0000, 0x10000)
    uc.mem_map(0x05F90000, 0x20000)
    uc.mem_map(0x06250000, 0x10000)
    uc.mem_map(0x06390000, 0x10000)
    uc.mem_map(0x07000000, 0x10000)
    uc.mem_map(0x07F90000, 0x10000)
    uc.mem_map(0x08E00000, 0x210000)
    uc.mem_map(FB_VA, 0x400000)
    uc.mem_map(V134.CARD_PRESENT_FN & ~0xFFF, 0x1000)
    uc.mem_map(V134.KEY_TARGET & ~0xFFF, 0x1000)
    uc.mem_map(0x84780000, 0x20000)

    uc.mem_write(V134.DCACHE_CLEAN, b"\x1e\xff\x2f\xe1")
    thumb_bx = b"\x70\x47"
    stubs = {
        V134.DCACHE_CLEAN: "dcache",
        V134.TICK_NOW_VA: "tick",
        V134.CARD_PRESENT_FN & ~1: "card",
        V134.FS_PARSE: "parse",
        V134.FS_OPEN: "open",
        V134.FS_WRITE: "write",
        V134.FS_CLOSE: "close",
        V134.FS_FLUSH: "flush",
        V134.KEY_TARGET: "key_orig",
        V134.VID_APPLY_VA: "noop_va",
        V134.AE_NIGHT_VA: "noop_ae",
        V134.ERASE_VA: "noop_er",
        V134.REDRAW_VA: "noop_rd",
        V134.VIS_REAP_VA: "noop_vr",
        V134.LIVEND_VA: "noop_ln",
    }
    for addr, kind in stubs.items():
        if kind != "dcache":
            uc.mem_write(addr, thumb_bx)

    uc.mem_write(V134.STATE_VA + V134.V2.S_MAGIC, struct.pack("<I", V134.STATE_MAGIC))
    uc.mem_write(V134.STATE_VA + V134.V2.S_OPEN, struct.pack("<I", 1))
    uc.mem_write(V134.STATE_VA + V134.S_FT_CONT_B, bytes([3, 3, 3, 3, 0]))
    uc.mem_write(V134.CAMINFO_NVRAM_VA, struct.pack("<III", 1234, 5678, 90))

    st = {
        "dcache_calls": [], "tick": 5000000, "card_present": 1,
        "fs_calls": [], "files": {}, "cur_buf": bytearray(), "cur_path": "", "handle": 0x42,
        "noop_hits": [],
    }

    def hook(uc_: Uc, addr: int, size: int, _ud) -> None:
        kind = stubs.get(addr)
        if not kind:
            return
        if kind == "dcache":
            st["dcache_calls"].append((uc_.reg_read(UC_ARM_REG_R0), uc_.reg_read(UC_ARM_REG_R1)))
            for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R12):
                uc_.reg_write(r, 0xD0C00000)
        elif kind == "tick":
            uc_.reg_write(UC_ARM_REG_R0, st["tick"])
        elif kind == "card":
            uc_.reg_write(UC_ARM_REG_R0, st["card_present"])
        elif kind == "parse":
            p_addr, out_a, out_b = uc_.reg_read(UC_ARM_REG_R0), uc_.reg_read(UC_ARM_REG_R1), uc_.reg_read(UC_ARM_REG_R2)
            raw_p = bytes(uc_.mem_read(p_addr, 32)).split(b"\x00", 1)[0].decode("ascii")
            st["cur_path"] = raw_p
            st["fs_calls"].append(("parse", raw_p))
            uc_.mem_write(out_a, struct.pack("<I", 1))
            uc_.mem_write(out_b, struct.pack("<I", 2))
            uc_.reg_write(UC_ARM_REG_R0, 0)
        elif kind == "open":
            st["cur_buf"] = bytearray()
            st["fs_calls"].append(("open", st["cur_path"]))
            uc_.mem_write(uc_.reg_read(UC_ARM_REG_R1), struct.pack("<I", st["handle"]))
            uc_.reg_write(UC_ARM_REG_R0, 0)
        elif kind == "write":
            buf_va, ln, w_ptr = uc_.reg_read(UC_ARM_REG_R1), uc_.reg_read(UC_ARM_REG_R2), uc_.reg_read(UC_ARM_REG_R3)
            sp = uc_.reg_read(UC_ARM_REG_SP)
            a5, a6 = struct.unpack("<II", uc_.mem_read(sp, 8))
            assert a5 == 0 and a6 == 0 and buf_va == V134.LOWBUF and buf_va < 0x10000000 and 0 < ln <= V134.GYRO_CHUNK_SZ
            st["cur_buf"].extend(uc_.mem_read(buf_va, ln))
            st["fs_calls"].append(("write", buf_va, ln))
            uc_.mem_write(w_ptr, struct.pack("<I", ln))
            uc_.reg_write(UC_ARM_REG_R0, 0)
        elif kind == "close":
            st["files"][st["cur_path"]] = bytes(st["cur_buf"])
            st["fs_calls"].append(("close", len(st["cur_buf"])))
            uc_.reg_write(UC_ARM_REG_R0, 0)
        elif kind == "flush":
            st["fs_calls"].append(("flush",))
            uc_.reg_write(UC_ARM_REG_R0, 0)
        elif kind.startswith("noop_") or kind == "key_orig":
            st["noop_hits"].append(kind)
            uc_.reg_write(UC_ARM_REG_R0, 0)

    uc.hook_add(UC_HOOK_CODE, hook)
    return uc, st


def _call_arm(uc: Uc, va: int, args: tuple[int, ...] = ()) -> int:
    saved = {r: 0x22220000 + i for i, r in enumerate([
        UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
        UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11,
    ])}
    for r, v in saved.items():
        uc.reg_write(r, v)
    for r, v in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), args):
        uc.reg_write(r, v)
    uc.reg_write(UC_ARM_REG_R12, 0xCAFEBABE)
    uc.reg_write(UC_ARM_REG_SP, SP_INIT)
    uc.reg_write(UC_ARM_REG_LR, STOP_VA | 1)
    uc.emu_start(va | 1, STOP_VA)
    for r, v in saved.items():
        assert uc.reg_read(r) == v, f"AAPCS clobber on reg {r} in {va:#x}"
    assert uc.reg_read(UC_ARM_REG_SP) == SP_INIT, f"SP leak in {va:#x}"
    return uc.reg_read(UC_ARM_REG_R0)


def run_film_apply_e2e(img: bytes, font: bytes, prog: bytes, meta: dict) -> None:
    uc, st = _make_full_emu(img, font, prog, meta)
    fam_stock = prog[V134.PS_FAM_LINK_VA - 0x04000000 : V134.PS_FAM_LINK_VA - 0x04000000 + V134.PS_FAM_BYTES]
    desc_stock = prog[V134.PS_DESC_LINK_VA - 0x04000000 : V134.PS_DESC_LINK_VA - 0x04000000 + V134.PS_DESC_BYTES]

    # 1) Neutral restore (3,3,3,3,0) + verify PS_DIRTY_SET UNTOUCHED and PS_DIRTY_REQ |= 1!
    uc.mem_write(V134.PS_FAM_RT_VA, b"\xAA" * V134.PS_FAM_BYTES)
    uc.mem_write(V134.PS_DESC_RT_VA, b"\x55" * V134.PS_DESC_BYTES)
    uc.mem_write(V134.PS_DIRTY_SET_VA, struct.pack("<H", 0x0002))
    uc.mem_write(V134.PS_DIRTY_REQ_VA, struct.pack("<H", 0x0004))
    _call_arm(uc, V134.FILM_APPLY_VA)
    assert bytes(uc.mem_read(V134.PS_FAM_RT_VA, V134.PS_FAM_BYTES)) == fam_stock
    assert bytes(uc.mem_read(V134.PS_DESC_RT_VA, V134.PS_DESC_BYTES)) == desc_stock
    assert struct.unpack("<H", uc.mem_read(V134.PS_DIRTY_SET_VA, 2))[0] == 0x0002, "PS_DIRTY_SET must NOT be touched!"
    assert struct.unpack("<H", uc.mem_read(V134.PS_DIRTY_REQ_VA, 2))[0] == 0x0005
    assert len(st["dcache_calls"]) == 3
    # Verify pre_fam0 snapshot captured the pre-edit 0xAA bytes!
    assert bytes(uc.mem_read(V134.DB_STAGE_VA + 0x040, V134.PS_FAM_SIZE)) == b"\xAA" * V134.PS_FAM_SIZE
    assert struct.unpack("<I", uc.mem_read(V134.DBG_BSS_VA + V134.DB_DIRTY_PRE, 4))[0] == 0x00040002
    assert struct.unpack("<I", uc.mem_read(V134.DBG_BSS_VA + V134.DB_DIRTY_POST, 4))[0] == 0x00050002

    # 2) Non-neutral: Contrast +3 (6), Hi -2 (1), Shad +2 (5), Sat +30% (6), HSL 2 (复古青橙)
    for off, val in ((V134.S_FT_CONT_B, 6), (V134.S_FT_HI_B, 1), (V134.S_FT_SHAD_B, 5),
                     (V134.S_FT_SAT_B, 6), (V134.S_FT_HSL_B, 2)):
        uc.mem_write(V134.STATE_VA + off, bytes([val]))
    _call_arm(uc, V134.FILM_APPLY_VA)
    flip1 = struct.unpack("<I", uc.mem_read(V134.FILM_TAB_VA + V134.FT_FLIP_OFF, 4))[0]
    exp_fam, _, uniq, exp_recs = _py_expected_ps_v134(prog, 6, 1, 5, 6, 2)
    got_fam = bytes(uc.mem_read(V134.PS_FAM_RT_VA, V134.PS_FAM_BYTES))
    assert got_fam == exp_fam, "PS_FAM_RT_VA mismatch vs Python reference!"
    # Explicitly assert families 0..4 changed and 5..10 UNTOUCHED factory ROM!
    assert got_fam[:5 * V134.PS_FAM_SIZE] != fam_stock[:5 * V134.PS_FAM_SIZE]
    assert got_fam[5 * V134.PS_FAM_SIZE:] == fam_stock[5 * V134.PS_FAM_SIZE:], "Families 5..10 must stay factory ROM!"

    # Verify ALL 43 tone records bit-exact AND rec[0] (sum_y=29568) preserves full dynamic range (no 16384 clip!)
    slot_base_rt = V134.PS_CBUF_VA + flip1 * (V134.PS_REC_COUNT * V134.PS_REC_SLOT_SZ)
    for idx in range(V134.PS_REC_COUNT):
        got_rec = bytes(uc.mem_read(slot_base_rt + idx * V134.PS_REC_SLOT_SZ, 42))
        assert got_rec == exp_recs[idx], f"Tone rec {idx} mismatch:\n  got={got_rec.hex()}\n  exp={exp_recs[idx].hex()}"
    rec0_sum_y = sum(uc.mem_read(slot_base_rt + 14, 28)) << 5
    assert rec0_sum_y >= 29400, f"rec[0] clipped! sum_y={rec0_sum_y} (expected ~29568)"

    # Verify pre_fam0 snapshot was NOT overwritten on 2nd apply
    assert bytes(uc.mem_read(V134.DB_STAGE_VA + 0x040, V134.PS_FAM_SIZE)) == b"\xAA" * V134.PS_FAM_SIZE
    assert struct.unpack("<I", uc.mem_read(V134.DBG_BSS_VA + V134.DB_APPLY_CNT, 4))[0] == 2

    # 3) Neutral restore returns 100% byte-exact factory ROM!
    for off, val in ((V134.S_FT_CONT_B, 3), (V134.S_FT_HI_B, 3), (V134.S_FT_SHAD_B, 3),
                     (V134.S_FT_SAT_B, 3), (V134.S_FT_HSL_B, 0)):
        uc.mem_write(V134.STATE_VA + off, bytes([val]))
    _call_arm(uc, V134.FILM_APPLY_VA)
    assert bytes(uc.mem_read(V134.PS_FAM_RT_VA, V134.PS_FAM_BYTES)) == fam_stock
    assert bytes(uc.mem_read(V134.PS_DESC_RT_VA, V134.PS_DESC_BYTES)) == desc_stock

    print(f"Gate V13.4-FILM-APPLY-E2E: PASS (fam 0..4 edited, 5..10 ROM, PS_DIRTY_SET untouched, "
          f"43/43 scaled tone recs bit-exact, rec[0] sum_y={rec0_sum_y}/29568)")


def run_dbg_dump_e2e(img: bytes, font: bytes, prog: bytes, meta: dict) -> None:
    uc, st = _make_full_emu(img, font, prog, meta)
    fam_stock = prog[V134.PS_FAM_LINK_VA - 0x04000000 : V134.PS_FAM_LINK_VA - 0x04000000 + V134.PS_FAM_BYTES]
    desc_stock = prog[V134.PS_DESC_LINK_VA - 0x04000000 : V134.PS_DESC_LINK_VA - 0x04000000 + V134.PS_DESC_BYTES]

    # Seed realistic live state (CAM_MODE, LUT, BIS block, fa/fb, ps_ovr_flag)
    uc.mem_write(V134.CAM_MODE_VA, struct.pack("<I", 1))
    uc.mem_write(V134.STATE_VA + V134.V2.S_LUT_ON, struct.pack("<I", 1))
    uc.mem_write(V134.STATE_VA + V134.V2.S_FILM, struct.pack("<I", 0))
    uc.mem_write(V134.STATE_VA + V134.V2.S_STRENGTH, struct.pack("<I", 10))
    uc.mem_write(V134.STATE_VA + V134.V2.S_LAST_FLAGS, struct.pack("<I", 7))
    uc.mem_write(V134.PS_OVR_FLAG_VA, bytes([0x01]))
    uc.mem_write(V134.BIS_PTR_BASE_VA + 0x54, struct.pack("<III", 0x11112222, 0x7C015000, 0x07009999))
    uc.mem_write(V134.BIS_FLAG_A_VA + 0x02, struct.pack("<H", 0x0400))
    uc.mem_write(V134.BIS_FLAG_B_VA + 0x24, struct.pack("<H", 0xABCD))

    # 1) Never writes while recording (REC_STATE != 0)
    uc.mem_write(V134.REC_STATE_VA, struct.pack("<I", 6))
    _call_arm(uc, V134.DBG_DUMP_VA)
    assert "A:\\G95DBG.BIN" not in st["files"]

    # 2) Boot idle snapshot writes immediately on first idle call!
    uc.mem_write(V134.REC_STATE_VA, struct.pack("<I", 0))
    _call_arm(uc, V134.DBG_DUMP_VA)
    b1 = st["files"]["A:\\G95DBG.BIN"]
    assert len(b1) == V134.DBG_TOTAL_SZ
    assert b1[:4] == b"DBG1"
    ver, app_cnt, pre_v, cam_m, rec_s, lon, film, strg, lflg = struct.unpack_from("<9I", b1, 4)
    assert (ver, app_cnt, pre_v, cam_m, rec_s, lon, film, strg, lflg) == (1, 0, 1, 1, 0, 1, 0, 10, 7)
    assert b1[0x3C] == 1                                          # ps_ovr_flag
    assert b1[0x040 : 0x040 + V134.PS_FAM_SIZE] == fam_stock[:V134.PS_FAM_SIZE]
    assert b1[0x2C0 : 0x2C0 + 48] == desc_stock[:48]
    fa, fb, p54, p58, p5c, fcnt = struct.unpack_from("<HHIIII", b1, 0x3C0)
    assert (fa, fb, p54, p58, p5c, fcnt) == (0x0400, 0xABCD, 0x11112222, 0x7C015000, 0x07009999, 5)
    assert struct.unpack_from("<I", b1, 0x3E4)[0] == 1            # dump_cnt = 1

    # 3) Apply HSL 2, verify 4-tick debounce before overwrite, and verify pre_fam0 preserved vs post_fam0 changed!
    uc.mem_write(V134.STATE_VA + V134.S_FT_HSL_B, bytes([2]))
    _call_arm(uc, V134.FILM_APPLY_VA)
    for _ in range(V134.DBG_WAIT_TICKS):
        _call_arm(uc, V134.DBG_DUMP_VA)
        assert struct.unpack_from("<I", st["files"]["A:\\G95DBG.BIN"], 0x3E4)[0] == 1
    _call_arm(uc, V134.DBG_DUMP_VA)
    b2 = st["files"]["A:\\G95DBG.BIN"]
    assert struct.unpack_from("<I", b2, 0x08)[0] == 1             # apply_cnt = 1
    assert struct.unpack_from("<I", b2, 0x3E4)[0] == 2            # dump_cnt = 2
    assert list(b2[0x28:0x2D]) == [3, 3, 3, 3, 2]
    assert b2[0x040 : 0x040 + V134.PS_FAM_SIZE] == fam_stock[:V134.PS_FAM_SIZE]
    assert b2[0x180 : 0x180 + V134.PS_FAM_SIZE] != fam_stock[:V134.PS_FAM_SIZE]
    # Live BIS block at +0x380 matches offset +0x14/+0x18/+0x1C inside 0x05EC5EA8+0x40..+0x7F
    assert struct.unpack_from("<III", b2, 0x380 + 0x14) == (0x11112222, 0x7C015000, 0x07009999)

    print("Gate V13.4-DBG-DUMP-E2E: PASS (REC guard + boot snap + 4-tick debounce + post-apply DBG1 1,024 B LOWBUF)")


def run_key_nav_e2e(img: bytes, font: bytes, prog: bytes, meta: dict) -> None:
    uc, st = _make_full_emu(img, font, prog, meta)
    fam_stock = prog[V134.PS_FAM_LINK_VA - 0x04000000 : V134.PS_FAM_LINK_VA - 0x04000000 + V134.PS_FAM_BYTES]
    desc_stock = prog[V134.PS_DESC_LINK_VA - 0x04000000 : V134.PS_DESC_LINK_VA - 0x04000000 + V134.PS_DESC_BYTES]

    def press(bit: int) -> None:
        uc.mem_write(V134.KEY_STATE, struct.pack("<I", bit))
        _call_arm(uc, V134.KEY_STUB_VA)
        uc.mem_write(V134.KEY_STATE, struct.pack("<I", 0))
        _call_arm(uc, V134.KEY_STUB_VA)

    uc.mem_write(V134.STATE_VA + V134.V2.S_FLAGS, struct.pack("<I", 1))
    uc.mem_write(V134.STATE_VA + V134.V2.S_PAGE, struct.pack("<I", 1))
    uc.mem_write(V134.STATE_VA + V134.V2.S_ROW, struct.pack("<I", 5))
    press(0x10)
    assert struct.unpack("<I", uc.mem_read(V134.STATE_VA + V134.V2.S_PAGE, 4))[0] == 9

    press(0x10)
    assert uc.mem_read(V134.STATE_VA + V134.S_SP_ID_B, 1)[0] == 8
    for _ in range(3): press(0x08)
    press(0x10)
    assert uc.mem_read(V134.STATE_VA + V134.S_FT_CONT_B, 1)[0] == 6
    assert (struct.unpack("<I", uc.mem_read(V134.PS_DESC_RT_VA + 4, 4))[0] >> 24) == 0x04

    for _ in range(4): press(0x08)
    press(0x10)
    assert uc.mem_read(V134.STATE_VA + V134.S_SP_ID_B, 1)[0] == 12
    press(0x08); press(0x08); press(0x10)
    assert uc.mem_read(V134.STATE_VA + V134.S_FT_HSL_B, 1)[0] == 2
    got_fam = bytes(uc.mem_read(V134.PS_FAM_RT_VA, V134.PS_FAM_BYTES))
    assert got_fam[:5 * V134.PS_FAM_SIZE] != fam_stock[:5 * V134.PS_FAM_SIZE]
    assert got_fam[5 * V134.PS_FAM_SIZE:] == fam_stock[5 * V134.PS_FAM_SIZE:]

    press(0x08); press(0x10)
    assert struct.unpack("<I", uc.mem_read(V134.STATE_VA + V134.V2.S_PAGE, 4))[0] == 7
    uc.mem_write(V134.STATE_VA + V134.V2.S_PAGE, struct.pack("<I", 9))
    press(0x01)
    assert struct.unpack("<I", uc.mem_read(V134.STATE_VA + V134.V2.S_PAGE, 4))[0] == 1
    assert struct.unpack("<I", uc.mem_read(V134.STATE_VA + V134.V2.S_ROW, 4))[0] == 5

    uc.mem_write(V134.STATE_VA + V134.V2.S_PAGE, struct.pack("<I", 5))
    uc.mem_write(V134.STATE_VA + V134.V2.S_ROW, struct.pack("<I", 2))
    press(0x10)
    assert list(uc.mem_read(V134.STATE_VA + V134.S_FT_CONT_B, 5)) == [3, 3, 3, 3, 0]
    assert bytes(uc.mem_read(V134.PS_FAM_RT_VA, V134.PS_FAM_BYTES)) == fam_stock
    assert bytes(uc.mem_read(V134.PS_DESC_RT_VA, V134.PS_DESC_BYTES)) == desc_stock
    print("Gate V13.4-KEY-NAV: PASS (P1R5->P9->SP8(+3)->SP12(HSL2)->Save->LEFT->ResetAll ROM restore)")


def run_gyro_e2e(img: bytes, font: bytes, prog: bytes, meta: dict) -> None:
    font_va = int(meta["font"]["va"], 16)
    tag_va = int(meta["font"]["tag_va"], 16)

    # 1) Fail-closed NVF2
    uc, st = _make_full_emu(img, font, prog, meta)
    uc.mem_write(tag_va, b"BAD!")
    uc.mem_write(V134.REC_STATE_VA, struct.pack("<I", 6))
    assert _call_arm(uc, V134.GYRO_TICK_VA) == 50

    # 2) Still shutter pulse (16 ticks < 100) MUST be rejected, buffer cleared to 0xFF, state back to IDLE!
    uc, st = _make_full_emu(img, font, prog, meta)
    uc.mem_write(V134.REC_STATE_VA, struct.pack("<I", 1))
    for _ in range(16):
        assert _call_arm(uc, V134.GYRO_TICK_VA) == 10
        st["tick"] = (st["tick"] - 18524) & 0xFFFFFFFF
    uc.mem_write(V134.REC_STATE_VA, struct.pack("<I", 0))
    assert _call_arm(uc, V134.GYRO_TICK_VA) == 50
    assert struct.unpack("<I", uc.mem_read(V134.GYRO_BSS_VA + V134.GB_ACTIVE, 4))[0] == 0
    assert all(b == 0xFF for b in uc.mem_read(V134.PAD_LO_VA, font_va - V134.PAD_LO_VA))

    # 3) Unfiltered raw_ptr58 (0x7C015000, outside guard!) + raw_ptr5c logged WITHOUT dereferencing!
    uc.mem_write(V134.BIS_PTR_BASE_VA + 0x58, struct.pack("<I", 0x7C015000))
    uc.mem_write(V134.BIS_PTR_BASE_VA + 0x5C, struct.pack("<I", 0x7C020000))
    uc.mem_write(V134.REC_STATE_VA, struct.pack("<I", 6))
    for _ in range(105):
        assert _call_arm(uc, V134.GYRO_TICK_VA) == 10
        st["tick"] = (st["tick"] - 18524) & 0xFFFFFFFF
    uc.mem_write(V134.REC_STATE_VA, struct.pack("<I", 0))
    for _ in range(11):
        _call_arm(uc, V134.GYRO_TICK_VA)
    raw_blob = st["files"]["A:\\G95GYRO.BIN"]
    with tempfile.TemporaryDirectory() as td:
        pbin = os.path.join(td, "G95GYRO.BIN")
        open(pbin, "wb").write(raw_blob)
        p = GP.parse_gyro_bin(pbin)
        assert p["ver"] == 2 and p["bis_ptr0"] == 0 and p["raw_ptr58"] == 0x7C015000 and p["raw_ptr5c"] == 0x7C020000
        assert p["full"][0]["ptr"] == 0x7C015000 and len(p["full"]) == 64 and len(p["cmp"]) == 41

    # 4) Valid pointer capture (64 full + 45 compact) + down-counter + LOWBUF flush + .gcsv export
    uc, st = _make_full_emu(img, font, prog, meta)
    bis_mock = 0x07001000
    uc.mem_write(V134.BIS_PTR_BASE_VA + 0x58, struct.pack("<I", bis_mock))
    uc.mem_write(V134.BIS_PTR_BASE_VA + 0x5C, struct.pack("<I", 0x07008000))
    uc.mem_write(V134.BIS_FLAG_A_VA + 0x02, struct.pack("<H", 0x0400))
    uc.mem_write(V134.BIS_FLAG_B_VA + 0x24, struct.pack("<H", 0x1000))
    uc.mem_write(V134.REC_STATE_VA, struct.pack("<I", 6))
    for i in range(109):
        uc.mem_write(bis_mock + 0x6F4, struct.pack("<48i", *[i * 1000 + k for k in range(48)]))
        uc.mem_write(bis_mock + 0x7B4, struct.pack("<48i", *[-(i * 1000 + k * 2) for k in range(48)]))
        uc.mem_write(bis_mock + 0x874, struct.pack("<3i", 100 + i, -200 - i, 300 + i))
        uc.mem_write(bis_mock + 0x434, struct.pack("<3i", 11 + i, 22 + i, 33 + i))
        assert _call_arm(uc, V134.GYRO_TICK_VA) == 10
        st["tick"] = (st["tick"] - 18524) & 0xFFFFFFFF
    uc.mem_write(V134.REC_STATE_VA, struct.pack("<I", 0))
    for _ in range(11):
        _call_arm(uc, V134.GYRO_TICK_VA)
    blob = st["files"]["A:\\G95GYRO.BIN"]
    assert len(blob) == 64 + 64 * 432 + 45 * 40
    assert all(b == 0xFF for b in uc.mem_read(V134.PAD_LO_VA, font_va - V134.PAD_LO_VA))
    with tempfile.TemporaryDirectory() as td:
        pbin = os.path.join(td, "G95GYRO.BIN")
        pgcsv = os.path.join(td, "out.gcsv")
        open(pbin, "wb").write(blob)
        parsed = GP.parse_gyro_bin(pbin)
        assert parsed["ver"] == 2 and parsed["raw_ptr58"] == bis_mock and parsed["raw_ptr5c"] == 0x07008000
        assert parsed["cmp"][44]["rt874"] == (208, -308, 408)
        GP.export_gcsv(parsed, pgcsv, "rt874", 0.001, 1.0 / 1687500.0)
    print(f"Gate V13.4-GYRO-E2E: PASS (16-tick still rejected, GYP1 v2 raw_ptr58/5c, {len(blob):,} B LOWBUF + .gcsv)")


def _save_fb(uc: Uc, name: str) -> str:
    raw = bytes(uc.mem_read(FB_VA, V134.VIEW_H * STRIDE))
    img_arr = bytearray(V134.VIEW_W * V134.VIEW_H * 4)
    for y in range(V134.VIEW_H):
        row = raw[y * STRIDE : y * STRIDE + V134.VIEW_W * 4]
        for x in range(V134.VIEW_W):
            px = struct.unpack_from("<I", row, x * 4)[0]
            o = (y * V134.VIEW_W + x) * 4
            img_arr[o + 0] = (px >> 24) & 0xFF
            img_arr[o + 1] = (px >> 16) & 0xFF
            img_arr[o + 2] = (px >> 8) & 0xFF
            img_arr[o + 3] = 255
    os.makedirs(WYS_DIR, exist_ok=True)
    out = os.path.join(WYS_DIR, name)
    Image.frombytes("RGBA", (V134.VIEW_W, V134.VIEW_H), bytes(img_arr)).save(out)
    return out


def run_wysiwyg(img: bytes, font: bytes, prog: bytes, meta: dict) -> None:
    uc, _ = _make_full_emu(img, font, prog, meta)
    uc.mem_write(V134.STATE_VA + V134.V2.S_LUT_ON, struct.pack("<I", 1))
    uc.mem_write(V134.STATE_VA + V134.V2.S_FILM, struct.pack("<I", 3))
    uc.mem_write(V134.STATE_VA + V134.V2.S_STRENGTH, struct.pack("<I", 10))
    shots = [
        ("page1_film.png",          1, 5, 0, 0, 0, (3, 3, 3, 3, 0)),
        ("page9_finetune.png",      9, 4, 0, 0, 0, (6, 1, 5, 6, 2)),
        ("subpicker12_hsl.png",     8, 4, 12, 2, 0, (6, 1, 5, 6, 2)),
        ("page5_about.png",         5, 4, 0, 0, 0, (3, 3, 3, 3, 0)),
    ]
    paths = []
    for fname, pg, rw, sp_id, sp_sel, sp_scr, ft in shots:
        uc.mem_write(FB_VA, b"\x00" * (V134.VIEW_H * STRIDE))
        uc.mem_write(V134.STATE_VA + V134.V2.S_PAGE, struct.pack("<I", pg))
        uc.mem_write(V134.STATE_VA + V134.V2.S_ROW, struct.pack("<I", rw))
        uc.mem_write(V134.STATE_VA + V134.S_SP_ID_B, bytes([sp_id, sp_sel, sp_scr]))
        uc.mem_write(V134.STATE_VA + V134.S_FT_CONT_B, bytes(ft))
        _call_arm(uc, V134.DRAW_VA, (FB_VA, STRIDE, 1))
        paths.append(_save_fb(uc, fname))
    print(f"Gate V13.4-WYSIWYG: PASS ({len(paths)} PNGs rendered -> {WYS_DIR})")


def main() -> None:
    meta = json.load(open(META_PATH, encoding="utf-8"))
    img = open(IMG_PATH, "rb").read()
    font = open(FONT_PATH, "rb").read()
    prog = open(PROG_PATH, "rb").read()
    run_preflight(meta, img, font, prog)
    run_isa_audit(img, meta)
    run_film_apply_e2e(img, font, prog, meta)
    run_dbg_dump_e2e(img, font, prog, meta)
    run_key_nav_e2e(img, font, prog, meta)
    run_gyro_e2e(img, font, prog, meta)
    run_wysiwyg(img, font, prog, meta)
    print("\nALL NOVA v13.4-zh VERIFICATION GATES PASS")


if __name__ == "__main__":
    main()
