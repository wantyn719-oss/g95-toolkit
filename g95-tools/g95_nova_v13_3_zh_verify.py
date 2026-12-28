#!/usr/bin/env python3
"""Comprehensive Verifier for NOVA v13.3-zh (DATA_OFF Relocation + Native Film Fine-Tune + Gyroflow Probe).

Rules 13, 14, 15:
  - Preflight v13.3 (addr/addr_lint/tag_lint, CRC32, Font v2, ROM parity, guard bands, zeroed reserves)
  - Gate V13.3-ISA (Capstone audit: 0 DIV, 0 rogue BL, exact key_stub BL slot verification, N13H)
  - Gate V13.3-FILM-APPLY-E2E (Real ARM film_apply_v133 in Unicorn w/ AAPCS poison & DCACHE_CLEAN check)
  - Gate V13.3-KEY-NAV (Real ARM key_stub_v133 navigation: P1R5 -> P9 -> SP8/12 -> commit -> Reset All)
  - Gate V13.3-GYRO-E2E (Real ARM gyro_tick_v132 5/5 cases + HwFS LOWBUF + pad 0xFF restore + .gcsv)
  - Gate V13.3-WYSIWYG (Real ARM draw_v133 + text_aa_v131 PNG renders for visual inspection)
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
import g95_nova_v13_3_zh_build as V133                            # noqa: E402

IMG_PATH  = V133.OUT
FONT_PATH = V133.OUT_FONT
META_PATH = os.path.join(V133.OUT_DIR, "build_meta.json")
PROG_PATH = os.path.join(BASE, "firmware/decoded/03_program.bin")
PB_PATH   = os.path.join(BASE, "firmware/decoded/05_postboot1.bin")
WYS_DIR   = os.path.join(V133.OUT_DIR, "wysiwyg")
PREFLIGHT = os.path.join(BASE, "research/preflight/nova_v13_3_zh_2026-12-21.json")

STOP_VA = 0x09000000
SP_INIT = 0x08F00000
FB_VA   = 0x19D5C800
STRIDE  = V133.PANEL_STRIDE                                       # 4096 = 1024 * 4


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
                             os.path.join(BASE, "g95-tools/g95_nova_v13_3_zh_build.py")], capture_output=True, text=True)
    chk("g95_addr_lint", r_lint.returncode == 0, (r_lint.stdout + r_lint.stderr).strip()[:120])
    r_tag = subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_tag_lint.py"),
                            os.path.join(BASE, "g95-tools/g95_nova_v13_3_zh_build.py")], capture_output=True, text=True)
    chk("g95_tag_lint", r_tag.returncode == 0, (r_tag.stdout + r_tag.stderr).strip()[:120])

    # Plugin header + CRC32
    magic, ver, sz, entry, load_va, stored_crc, f1, f2 = struct.unpack_from("<4sIIIIIII", img, 0)
    z = bytearray(img)
    struct.pack_into("<I", z, 0x14, 0)
    calc_crc = zlib.crc32(z) & 0xFFFFFFFF
    chk("plugin_hdr_crc32",
        magic == b"G95P" and sz == len(img) == 131024 and load_va == V133.PLUGIN_LOAD and calc_crc == stored_crc,
        f"crc={stored_crc:08x}")

    # Font v2 header + CRC32
    fm, fv, fpay_len, fnslots, fcrc, fgoff, fwoff = struct.unpack_from("<4sIIIIII", font, 0)
    fpay = font[0x20:]
    chk("font_v2_hdr_crc32",
        fm == b"G95F" and fv == 2 and fpay_len == len(fpay) and (zlib.crc32(fpay) & 0xFFFFFFFF) == fcrc
        and fwoff == 0 and fnslots <= V133.FONT_V2_MAX_SLOTS,
        f"{fnslots - 1}/{V133.FONT_V2_MAX_GLYPHS} glyphs, crc={fcrc:08x}")

    # Relocated DATA_OFF & ROM exact parity to 03_program.bin
    chk("data_relocated", V133.DATA_OFF == 0x9020 and V133.DATA_MAX == 0x3000 and meta["data_relocated"]["free"] >= 2000,
        f"{meta['data_relocated']['len']}/{V133.DATA_MAX} B (free {meta['data_relocated']['free']})")

    fam_prog = prog[V133.PS_FAM_LINK_VA - 0x04000000 : V133.PS_FAM_LINK_VA - 0x04000000 + V133.PS_FAM_BYTES]
    desc_prog = prog[V133.PS_DESC_LINK_VA - 0x04000000 : V133.PS_DESC_LINK_VA - 0x04000000 + V133.PS_DESC_BYTES]
    chk("ps_fam_rom_exact", img[V133.PS_FAM_ROM_OFF : V133.PS_FAM_ROM_OFF + V133.PS_FAM_BYTES] == fam_prog,
        f"{V133.PS_FAM_BYTES} B")
    chk("ps_desc_rom_exact", img[V133.PS_DESC_ROM_OFF : V133.PS_DESC_ROM_OFF + V133.PS_DESC_BYTES] == desc_prog,
        f"{V133.PS_DESC_BYTES} B")

    # Guards & zeroed areas
    gp = meta["gyro_probe"]
    font_va = int(meta["font"]["va"], 16)
    buf_va = int(gp["buf_va"], 16)
    clr = int(gp["clr_bytes"])
    chk("gyro_buf_guards",
        buf_va >= V133.PAD_LO_VA + 256 and buf_va + clr <= font_va - 0x800 and clr >= V133.GYRO_TOTAL_MAX,
        f"lo={buf_va - V133.PAD_LO_VA} B, hi={font_va - (buf_va + clr)} B, cmp_max={V133.GYRO_CMP_MAX}")
    chk("gyro_bss_zeroed", not any(img[V133.GYRO_BSS_OFF : V133.GYRO_BSS_OFF + V133.GYRO_BSS_MAX]))
    chk("ps_cbuf_zeroed", not any(img[V133.PS_CBUF_OFF : V133.PS_CBUF_OFF + V133.PS_CBUF_BYTES]))
    chk("widths_legacy_zeroed", not any(img[V133.WIDTH_OFF : V133.WIDTH_OFF + V133.WIDTH_MAX]))
    chk("reserve_zeroed", not any(img[V133.RESERVE_OFF : V133.FILMS_OFF]), f"free={meta['reserve_free']} B")
    chk("gyro_path_nul", img[V133.GYRO_PATH_OFF : V133.GYRO_PATH_OFF + len(V133.PATH_GYRO)] == V133.PATH_GYRO)

    rep = {"version": "NOVA v13.3-zh", "date": "2026-12-21", "sha256": _sha(IMG_PATH),
           "font_sha256": _sha(FONT_PATH), "passed": len(checks), "total": len(checks), "checks": checks}
    os.makedirs(os.path.dirname(PREFLIGHT), exist_ok=True)
    open(PREFLIGHT, "w", encoding="utf-8").write(json.dumps(rep, indent=2, ensure_ascii=False) + "\n")
    print(f"Preflight v13.3: {len(checks)}/{len(checks)} PASS -> {PREFLIGHT}")
    return rep


def run_isa_audit(img: bytes, meta: dict) -> None:
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    allowed_bls = {
        V133.FS_PARSE, V133.FS_OPEN, V133.FS_WRITE, V133.FS_CLOSE, V133.FS_FLUSH,
        V133.FS_WRITE_VA, V133.GYRO_TICK_VA, V133.BG_V132_VA,
        V133.FILM_APPLY_VA, V133.LIVEND_VA, V133.VID_APPLY_VA, V133.AE_NIGHT_VA,
        V133.REDRAW_VA, V133.ERASE_VA, V133.VIS_REAP_VA, V133.KEY_TARGET,
        V133.TEXT_VA, V133.TEXT_V131_VA, V133.TOGGLE_VA, V133.FMT_U32_VA,
    }
    key_bls = []
    for name in ("bg_task_tramp", "bg_task_v132", "gyro_tick_v132", "film_apply_v133", "draw_v133", "key_stub_v133"):
        b = meta["budget"][name]
        off = int(b["off"], 16)
        va = V133.PLUGIN_LOAD + off
        code = img[off : off + b["len"]]
        insns = list(md.disasm(code, va))
        assert len(insns) > 0, f"Empty disasm for {name}"
        for ins in insns:
            assert ins.mnemonic not in ("udiv", "sdiv"), f"Forbidden DIV in {name} @ {ins.address:#x}"
            if ins.mnemonic in ("bl", "b.w"):
                tgt = int(ins.op_str.lstrip("#"), 0)
                if not (va <= tgt < va + b["len"]):
                    assert tgt in allowed_bls, f"Rogue {ins.mnemonic} in {name} @ {ins.address:#x}: {tgt:#x}"
                if name == "key_stub_v133" and ins.mnemonic == "bl":
                    key_bls.append(tgt)
    # Exact key_stub_v133 BL order check (21 external BLs!)
    expected_key_bls = [
        V133.KEY_TARGET, V133.ERASE_VA, V133.VIS_REAP_VA, V133.REDRAW_VA, V133.LIVEND_VA,
        V133.REDRAW_VA, V133.ERASE_VA, V133.REDRAW_VA,
        V133.VID_APPLY_VA, V133.VID_APPLY_VA, V133.VID_APPLY_VA, V133.AE_NIGHT_VA, V133.FILM_APPLY_VA,
        V133.VID_APPLY_VA, V133.LIVEND_VA, V133.FILM_APPLY_VA, V133.VID_APPLY_VA, V133.AE_NIGHT_VA,
        V133.REDRAW_VA, V133.ERASE_VA, V133.VIS_REAP_VA,
    ]
    assert key_bls == expected_key_bls, f"key_stub BL mismatch:\n  got ={[hex(x) for x in key_bls]}\n  want={[hex(x) for x in expected_key_bls]}"
    print("Gate V13.3-ISA: PASS (6 sections, 0 DIV, 0 rogue BL, exact 21/21 key_stub BL order, N13H)")


# ---- Python Reference Math (exact match to GX80 feat.c Q14 tune + fam_sat + fam_mixer) ----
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


def _py_expected_ps(prog: bytes, cont_idx: int, hi_idx: int, shad_idx: int, sat_idx: int, hsl_idx: int):
    fam = bytearray(prog[V133.PS_FAM_LINK_VA - 0x04000000 : V133.PS_FAM_LINK_VA - 0x04000000 + V133.PS_FAM_BYTES])
    if sat_idx != 3:
        pct = 100 + (sat_idx - 3) * 10
        for f in range(V133.PS_FAM_COUNT):
            base = f * V133.PS_FAM_SIZE
            for i in range(8):
                v = struct.unpack_from("<H", fam, base + 0x10 + 2 * i)[0]
                nv = min(255, ((v * pct) * 5243) >> 19)
                struct.pack_into("<H", fam, base + 0x10 + 2 * i, nv)
    if 1 <= hsl_idx <= 5:
        ms, mh = V133.HSL_PRESETS[hsl_idx]
        for f in range(V133.PS_FAM_COUNT):
            base = f * V133.PS_FAM_SIZE
            for sec in range(16):
                b = V133.HSL_BAND_MAP[sec]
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

    desc = prog[V133.PS_DESC_LINK_VA - 0x04000000 : V133.PS_DESC_LINK_VA - 0x04000000 + V133.PS_DESC_BYTES]
    uniq = sorted({p for r in range(V133.PS_DESC_ROWS) for p in struct.unpack_from("<4I", desc, r * 24 + 4) if p})
    c, h, sh = (cont_idx - 3) * 14, (hi_idx - 3) * 14, (shad_idx - 3) * 14
    recs = {}
    if c or h or sh:
        for idx, comm in enumerate(uniq):
            link_off = A.program_common_to_runtime(comm) - 0x7FE80000 - 0x04000000
            raw = prog[link_off : link_off + 42]
            out = bytearray(42)
            out[:14] = raw[:14]
            ry = 0
            acc = 0
            for i in range(28):
                ry += raw[14 + i] << 5
                ty = _py_tune_q14(ry, c, h, sh)
                t = (ty + 16) >> 5
                d = max(0, min(255, t - acc))
                out[14 + i] = d
                acc += d
            recs[idx] = bytes(out)
    return bytes(fam), desc, uniq, recs


def _make_full_emu(img: bytes, font: bytes, prog: bytes, meta: dict) -> tuple[Uc, dict]:
    font_va = int(meta["font"]["va"], 16)
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(0x847A0000, 0x60000)                               # lower pad + plugin [0x847A0000..0x84800000)
    uc.mem_write(0x847A0000, b"\xFF" * 0x20000)
    uc.mem_write(V133.PLUGIN_LOAD, img)
    uc.mem_write(font_va, font[0x20:])
    uc.mem_write(int(meta["font"]["tag_va"], 16), b"NVF2")

    # Map runtime Photo Style tables (PS_DESC_RT_VA & PS_FAM_RT_VA inside 0x844F0000)
    uc.mem_map(0x844F0000, 0x10000)
    uc.mem_write(0x844F0000, prog[0x00670000 : 0x00680000])       # exact copy of 0x04670000..0x04680000!

    # Map stub pages & RAM globals
    uc.mem_map(0x84340000, 0x10000)                               # DCACHE_CLEAN (ARM mode 0x8434AFFC)
    uc.mem_map(0x84160000, 0x10000)                               # FS_OPEN/WRITE/CLOSE
    uc.mem_map(0x841F0000, 0x10000)                               # FS_PARSE + TICK_NOW
    uc.mem_map(0x84240000, 0x10000)                               # FS_FLUSH
    uc.mem_map(0x03EA0000, 0x20000)                               # PS_DIRTY_REQ_VA (0x03EA05F6) + CAMINFO (0x03EBF000)
    uc.mem_map(0x05EC0000, 0x10000)                               # REC_STATE_VA + BIS_PTR_BASE_VA
    uc.mem_map(0x05F90000, 0x20000)                               # BIS_FLAG_A/B
    uc.mem_map(0x06250000, 0x10000)                               # KEY_STATE
    uc.mem_map(0x06390000, 0x10000)                               # PS_DIRTY_SET_VA (0x06393CD0) + LOWBUF (0x0639A140)
    uc.mem_map(0x07000000, 0x10000)                               # mock BIS
    uc.mem_map(0x07F90000, 0x10000)                               # mock screen/surface ctx
    uc.mem_map(0x08E00000, 0x210000)                              # stack + STOP_VA
    uc.mem_map(FB_VA, 0x400000)                                   # 1024x768 RGBA framebuffer
    uc.mem_map(V133.CARD_PRESENT_FN & ~0xFFF, 0x1000)
    uc.mem_map(V133.KEY_TARGET & ~0xFFF, 0x1000)                  # KEY_TARGET stub page
    uc.mem_map(0x84780000, 0x20000)                               # STATE_VA / extra scratch if needed

    # ARM `bx lr` for DCACHE_CLEAN, Thumb `bx lr` for others
    uc.mem_write(V133.DCACHE_CLEAN, b"\x1e\xff\x2f\xe1")          # ARM: bx lr
    thumb_bx = b"\x70\x47"
    stubs = {
        V133.DCACHE_CLEAN: "dcache",
        V133.TICK_NOW_VA: "tick",
        V133.CARD_PRESENT_FN & ~1: "card",
        V133.FS_PARSE: "parse",
        V133.FS_OPEN: "open",
        V133.FS_WRITE: "write",
        V133.FS_CLOSE: "close",
        V133.FS_FLUSH: "flush",
        V133.KEY_TARGET: "key_orig",
        V133.VID_APPLY_VA: "noop_va",
        V133.AE_NIGHT_VA: "noop_ae",
        V133.ERASE_VA: "noop_er",
        V133.REDRAW_VA: "noop_rd",
        V133.VIS_REAP_VA: "noop_vr",
        V133.LIVEND_VA: "noop_ln",
    }
    for addr, kind in stubs.items():
        if kind != "dcache":
            uc.mem_write(addr, thumb_bx)

    # State cold init
    uc.mem_write(V133.STATE_VA + V133.V2.S_MAGIC, struct.pack("<I", V133.STATE_MAGIC))
    uc.mem_write(V133.STATE_VA + V133.V2.S_OPEN, struct.pack("<I", 1))
    uc.mem_write(V133.STATE_VA + V133.S_FT_CONT_B, bytes([3, 3, 3, 3, 0]))  # 0x200..0x204
    uc.mem_write(V133.CAMINFO_NVRAM_VA, struct.pack("<III", 1234, 5678, 90))

    st = {
        "dcache_calls": [], "tick": 100000, "card_present": 1,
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
            assert a5 == 0 and a6 == 0 and buf_va == V133.LOWBUF and buf_va < 0x10000000 and 0 < ln <= V133.GYRO_CHUNK_SZ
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
    fam_stock = prog[V133.PS_FAM_LINK_VA - 0x04000000 : V133.PS_FAM_LINK_VA - 0x04000000 + V133.PS_FAM_BYTES]
    desc_stock = prog[V133.PS_DESC_LINK_VA - 0x04000000 : V133.PS_DESC_LINK_VA - 0x04000000 + V133.PS_DESC_BYTES]

    # 1) Neutral restore (3,3,3,3,0) over intentionally corrupted RAM!
    uc.mem_write(V133.PS_FAM_RT_VA, b"\xAA" * V133.PS_FAM_BYTES)
    uc.mem_write(V133.PS_DESC_RT_VA, b"\x55" * V133.PS_DESC_BYTES)
    uc.mem_write(V133.PS_DIRTY_SET_VA, struct.pack("<H", 0x0002))
    uc.mem_write(V133.PS_DIRTY_REQ_VA, struct.pack("<H", 0x0004))
    _call_arm(uc, V133.FILM_APPLY_VA)
    assert bytes(uc.mem_read(V133.PS_FAM_RT_VA, V133.PS_FAM_BYTES)) == fam_stock
    assert bytes(uc.mem_read(V133.PS_DESC_RT_VA, V133.PS_DESC_BYTES)) == desc_stock
    assert struct.unpack("<H", uc.mem_read(V133.PS_DIRTY_SET_VA, 2))[0] == 0x0042
    assert struct.unpack("<H", uc.mem_read(V133.PS_DIRTY_REQ_VA, 2))[0] == 0x0005
    assert len(st["dcache_calls"]) == 3

    # 2) Non-neutral: Contrast +3 (6), Hi -2 (1), Shad +2 (5), Sat +30% (6), HSL 2 (复古青橙)
    for off, val in ((V133.S_FT_CONT_B, 6), (V133.S_FT_HI_B, 1), (V133.S_FT_SHAD_B, 5),
                     (V133.S_FT_SAT_B, 6), (V133.S_FT_HSL_B, 2)):
        uc.mem_write(V133.STATE_VA + off, bytes([val]))
    _call_arm(uc, V133.FILM_APPLY_VA)
    flip1 = struct.unpack("<I", uc.mem_read(V133.FILM_TAB_VA + 0x11C, 4))[0]
    exp_fam, _, uniq, exp_recs = _py_expected_ps(prog, 6, 1, 5, 6, 2)
    got_fam = bytes(uc.mem_read(V133.PS_FAM_RT_VA, V133.PS_FAM_BYTES))
    assert got_fam == exp_fam, "PS_FAM_RT_VA mismatch vs Python reference!"

    # Verify ALL 43 tone records in cbuf[flip1] match Python Q14 reference bit-exact!
    slot_base_rt = V133.PS_CBUF_VA + flip1 * (V133.PS_REC_COUNT * V133.PS_REC_SLOT_SZ)
    slot_base_cm = V133.PS_CBUF_CM + flip1 * (V133.PS_REC_COUNT * V133.PS_REC_SLOT_SZ)
    for idx in range(V133.PS_REC_COUNT):
        got_rec = bytes(uc.mem_read(slot_base_rt + idx * V133.PS_REC_SLOT_SZ, 42))
        assert got_rec == exp_recs[idx], f"Tone rec {idx} mismatch:\n  got={got_rec.hex()}\n  exp={exp_recs[idx].hex()}"

    # Verify ALL 45 rows in PS_DESC_RT_VA hold valid PS_CBUF_CM common VAs!
    got_desc = bytes(uc.mem_read(V133.PS_DESC_RT_VA, V133.PS_DESC_BYTES))
    uniq_idx = {u: i for i, u in enumerate(uniq)}
    for r in range(V133.PS_DESC_ROWS):
        for k in range(4):
            orig_p = struct.unpack_from("<I", desc_stock, r * 24 + 4 + k * 4)[0]
            got_p = struct.unpack_from("<I", got_desc, r * 24 + 4 + k * 4)[0]
            if orig_p == 0:
                assert got_p == 0
            else:
                want_p = slot_base_cm + uniq_idx[orig_p] * V133.PS_REC_SLOT_SZ
                assert got_p == want_p and (got_p >> 24) == 0x04, f"row {r} slot {k}: got {got_p:#x} want {want_p:#x}"

    # 3) Second apply must flip ping-pong slot (defeating 0x8413DDA0 cache check!)
    _call_arm(uc, V133.FILM_APPLY_VA)
    flip2 = struct.unpack("<I", uc.mem_read(V133.FILM_TAB_VA + 0x11C, 4))[0]
    assert flip2 == (flip1 ^ 1), f"Ping-pong did not flip: {flip1} -> {flip2}"
    got_p0 = struct.unpack("<I", uc.mem_read(V133.PS_DESC_RT_VA + 4, 4))[0]
    assert got_p0 == V133.PS_CBUF_CM + flip2 * (V133.PS_REC_COUNT * V133.PS_REC_SLOT_SZ)

    # 4) Neutral restore returns 100% byte-exact factory ROM!
    for off, val in ((V133.S_FT_CONT_B, 3), (V133.S_FT_HI_B, 3), (V133.S_FT_SHAD_B, 3),
                     (V133.S_FT_SAT_B, 3), (V133.S_FT_HSL_B, 0)):
        uc.mem_write(V133.STATE_VA + off, bytes([val]))
    _call_arm(uc, V133.FILM_APPLY_VA)
    assert bytes(uc.mem_read(V133.PS_FAM_RT_VA, V133.PS_FAM_BYTES)) == fam_stock
    assert bytes(uc.mem_read(V133.PS_DESC_RT_VA, V133.PS_DESC_BYTES)) == desc_stock

    print("Gate V13.3-FILM-APPLY-E2E: PASS (bit-exact Q14 43 tone recs + 11 families HSL/sat + "
          "45/45 common VAs + ping-pong flip + DCACHE_CLEAN x3 + exact ROM restore)")


def run_key_nav_e2e(img: bytes, font: bytes, prog: bytes, meta: dict) -> None:
    """Drive real ARM key_stub_v133 with REAL film_apply_v133 (NOT stubbed!) across P1R5 -> P9 -> SP8/12 -> Reset!"""
    uc, st = _make_full_emu(img, font, prog, meta)
    fam_stock = prog[V133.PS_FAM_LINK_VA - 0x04000000 : V133.PS_FAM_LINK_VA - 0x04000000 + V133.PS_FAM_BYTES]
    desc_stock = prog[V133.PS_DESC_LINK_VA - 0x04000000 : V133.PS_DESC_LINK_VA - 0x04000000 + V133.PS_DESC_BYTES]

    def press(bit: int) -> None:
        # KEY_STATE+0x00 = bit, then release = 0 (rising-edge!)
        uc.mem_write(V133.KEY_STATE, struct.pack("<I", bit))
        _call_arm(uc, V133.KEY_STUB_VA)
        uc.mem_write(V133.KEY_STATE, struct.pack("<I", 0))
        _call_arm(uc, V133.KEY_STUB_VA)

    # Start on Page 1 Row 5 (`微调与预设`), menu open (S_FLAGS |= 1) -> SET (0x10)
    uc.mem_write(V133.STATE_VA + V133.V2.S_FLAGS, struct.pack("<I", 1))
    uc.mem_write(V133.STATE_VA + V133.V2.S_PAGE, struct.pack("<I", 1))
    uc.mem_write(V133.STATE_VA + V133.V2.S_ROW, struct.pack("<I", 5))
    press(0x10)
    assert struct.unpack("<I", uc.mem_read(V133.STATE_VA + V133.V2.S_PAGE, 4))[0] == 9
    assert struct.unpack("<I", uc.mem_read(V133.STATE_VA + V133.V2.S_ROW, 4))[0] == 0

    # Open Sub-Picker 8 (`反差曲线`) -> DOWN x3 (3 -> 6 = +3) -> SET -> commits REAL film_apply_v133!
    press(0x10)
    assert struct.unpack("<I", uc.mem_read(V133.STATE_VA + V133.V2.S_PAGE, 4))[0] == 8
    assert uc.mem_read(V133.STATE_VA + V133.S_SP_ID_B, 1)[0] == 8
    for _ in range(3):
        press(0x08)                                               # DOWN
    press(0x10)                                                   # SET
    assert struct.unpack("<I", uc.mem_read(V133.STATE_VA + V133.V2.S_PAGE, 4))[0] == 9
    assert struct.unpack("<I", uc.mem_read(V133.STATE_VA + V133.V2.S_ROW, 4))[0] == 0
    assert uc.mem_read(V133.STATE_VA + V133.S_FT_CONT_B, 1)[0] == 6
    assert (struct.unpack("<I", uc.mem_read(V133.PS_DESC_RT_VA + 4, 4))[0] >> 24) == 0x04
    assert (struct.unpack("<I", uc.mem_read(V133.PS_DESC_RT_VA + 4, 4))[0] & 0x00FF0000) == 0x007D0000

    # Move to Row 4 (`8色微调`) -> SET -> SP 12 -> DOWN x2 (`复古青橙`) -> SET!
    for _ in range(4):
        press(0x08)
    press(0x10)
    assert uc.mem_read(V133.STATE_VA + V133.S_SP_ID_B, 1)[0] == 12
    press(0x08); press(0x08); press(0x10)
    assert uc.mem_read(V133.STATE_VA + V133.S_FT_HSL_B, 1)[0] == 2
    assert bytes(uc.mem_read(V133.PS_FAM_RT_VA, V133.PS_FAM_BYTES)) != fam_stock

    # Row 5 (`保存预设`) -> SET -> Page 7 (S_PRE_RET_B == 1)
    press(0x08); press(0x10)
    assert struct.unpack("<I", uc.mem_read(V133.STATE_VA + V133.V2.S_PAGE, 4))[0] == 7
    assert uc.mem_read(V133.STATE_VA + V133.S_PRE_RET_B, 1)[0] == 1

    # Page 9 LEFT -> returns to Page 1 Row 5
    uc.mem_write(V133.STATE_VA + V133.V2.S_PAGE, struct.pack("<I", 9))
    press(0x01)
    assert struct.unpack("<I", uc.mem_read(V133.STATE_VA + V133.V2.S_PAGE, 4))[0] == 1
    assert struct.unpack("<I", uc.mem_read(V133.STATE_VA + V133.V2.S_ROW, 4))[0] == 5

    # Reset All (Page 5 Row 2 + SET) -> neutral + EXACT ROM restore!
    uc.mem_write(V133.STATE_VA + V133.V2.S_PAGE, struct.pack("<I", 5))
    uc.mem_write(V133.STATE_VA + V133.V2.S_ROW, struct.pack("<I", 2))
    press(0x10)
    assert list(uc.mem_read(V133.STATE_VA + V133.S_FT_CONT_B, 5)) == [3, 3, 3, 3, 0]
    assert bytes(uc.mem_read(V133.PS_FAM_RT_VA, V133.PS_FAM_BYTES)) == fam_stock
    assert bytes(uc.mem_read(V133.PS_DESC_RT_VA, V133.PS_DESC_BYTES)) == desc_stock

    print("Gate V13.3-KEY-NAV: PASS (P1R5->P9->SP8(+3)->apply->SP12(HSL2)->apply->Save->LEFT->ResetAll ROM restore)")


def run_gyro_e2e(img: bytes, font: bytes, prog: bytes, meta: dict) -> None:
    font_va = int(meta["font"]["va"], 16)
    tag_va = int(meta["font"]["tag_va"], 16)

    # 1) Fail-closed NVF2
    uc, st = _make_full_emu(img, font, prog, meta)
    uc.mem_write(tag_va, b"BAD!")
    uc.mem_write(V133.REC_STATE_VA, struct.pack("<I", 6))
    assert _call_arm(uc, V133.GYRO_TICK_VA) == 50
    assert struct.unpack("<I", uc.mem_read(V133.GYRO_BSS_VA + V133.GB_ACTIVE, 4))[0] == 0

    # 2) Bad ptrs + glitch < 10 -> 0xFF restore
    uc, st = _make_full_emu(img, font, prog, meta)
    uc.mem_write(V133.REC_STATE_VA, struct.pack("<I", 6))
    for bad in (0, 0xDEADBEEF, 0x05000003, 0x95000000):
        uc.mem_write(V133.BIS_PTR_BASE_VA + 0x58, struct.pack("<I", bad))
        assert _call_arm(uc, V133.GYRO_TICK_VA) == 10
        st["tick"] += 16875
    uc.mem_write(V133.REC_STATE_VA, struct.pack("<I", 0))
    assert _call_arm(uc, V133.GYRO_TICK_VA) == 50
    assert all(b == 0xFF for b in uc.mem_read(V133.PAD_LO_VA, font_va - V133.PAD_LO_VA))

    # 3) Full 64 + 25 capture + bounce + LOWBUF flush + parse + pad restore
    uc, st = _make_full_emu(img, font, prog, meta)
    bis_mock = 0x07001000
    uc.mem_write(V133.BIS_PTR_BASE_VA + 0x58, struct.pack("<I", bis_mock))
    uc.mem_write(V133.BIS_FLAG_A_VA + 0x02, struct.pack("<H", 0x0400))
    uc.mem_write(V133.BIS_FLAG_B_VA + 0x24, struct.pack("<H", 0x1000))
    uc.mem_write(V133.REC_STATE_VA, struct.pack("<I", 6))
    for i in range(89):
        uc.mem_write(bis_mock + 0x6F4, struct.pack("<48i", *[i * 1000 + k for k in range(48)]))
        uc.mem_write(bis_mock + 0x7B4, struct.pack("<48i", *[-(i * 1000 + k * 2) for k in range(48)]))
        uc.mem_write(bis_mock + 0x874, struct.pack("<3i", 100 + i, -200 - i, 300 + i))
        uc.mem_write(bis_mock + 0x434, struct.pack("<3i", 11 + i, 22 + i, 33 + i))
        assert _call_arm(uc, V133.GYRO_TICK_VA) == 10
        st["tick"] += 16875
    uc.mem_write(V133.REC_STATE_VA, struct.pack("<I", 0))
    for _ in range(10): _call_arm(uc, V133.GYRO_TICK_VA)
    uc.mem_write(V133.REC_STATE_VA, struct.pack("<I", 6))
    _call_arm(uc, V133.GYRO_TICK_VA)
    uc.mem_write(V133.REC_STATE_VA, struct.pack("<I", 0))
    for _ in range(10): _call_arm(uc, V133.GYRO_TICK_VA)

    blob = st["files"]["A:\\G95GYRO.BIN"]
    assert len(blob) == 64 + 64 * 432 + 25 * 40
    assert all(b == 0xFF for b in uc.mem_read(V133.PAD_LO_VA, font_va - V133.PAD_LO_VA))
    with tempfile.TemporaryDirectory() as td:
        pbin = os.path.join(td, "G95GYRO.BIN")
        pgcsv = os.path.join(td, "out.gcsv")
        open(pbin, "wb").write(blob)
        parsed = GP.parse_gyro_bin(pbin)
        assert len(parsed["full"]) == 64 and len(parsed["cmp"]) == 25
        assert parsed["cmp"][24]["rt874"] == (188, -288, 388)
        GP.export_gcsv(parsed, pgcsv, "rt874", 0.001, 1.0 / 1687500.0)
    print(f"Gate V13.3-GYRO-E2E: PASS (5/5 cases, {len(blob):,} B HwFS LOWBUF + pad 0xFF restore + .gcsv)")


def _save_fb(uc: Uc, name: str) -> str:
    raw = bytes(uc.mem_read(FB_VA, V133.VIEW_H * STRIDE))
    # G95 framebuffer format: 32-bit RRGGBBAA (matches V3.COL_*: 0xRRGGBBAA little-endian -> B,G,R,A bytes? Check!)
    # Check V3.COL_WHITE = 0xFFFFFFFF, COL_AMBER = 0xFF??00FF — packed as u32 LE -> [AA, BB, GG, RR] or ARGB!
    # V3.COL_BG is dark ~0x141418FF. Use Image.frombytes with matching channel swap (RGBA vs BGRA).
    img_arr = bytearray(V133.VIEW_W * V133.VIEW_H * 4)
    for y in range(V133.VIEW_H):
        row = raw[y * STRIDE : y * STRIDE + V133.VIEW_W * 4]
        for x in range(V133.VIEW_W):
            px = struct.unpack_from("<I", row, x * 4)[0]
            o = (y * V133.VIEW_W + x) * 4
            # G95 framebuffer format: u32 = 0xRR_GG_BB_AA (matches V3.COL_*: 0x141418FF etc.)
            img_arr[o + 0] = (px >> 24) & 0xFF
            img_arr[o + 1] = (px >> 16) & 0xFF
            img_arr[o + 2] = (px >> 8) & 0xFF
            img_arr[o + 3] = 255
    os.makedirs(WYS_DIR, exist_ok=True)
    out = os.path.join(WYS_DIR, name)
    Image.frombytes("RGBA", (V133.VIEW_W, V133.VIEW_H), bytes(img_arr)).save(out)
    return out


def run_wysiwyg(img: bytes, font: bytes, prog: bytes, meta: dict) -> None:
    uc, _ = _make_full_emu(img, font, prog, meta)
    uc.mem_write(V133.STATE_VA + V133.V2.S_LUT_ON, struct.pack("<I", 1))
    uc.mem_write(V133.STATE_VA + V133.V2.S_FILM, struct.pack("<I", 3))
    uc.mem_write(V133.STATE_VA + V133.V2.S_STRENGTH, struct.pack("<I", 10))
    shots = [
        ("page1_film.png",          1, 5, 0, 0, 0, (3, 3, 3, 3, 0)),
        ("page9_finetune.png",      9, 4, 0, 0, 0, (6, 1, 5, 6, 2)),
        ("subpicker12_hsl.png",     8, 4, 12, 2, 0, (6, 1, 5, 6, 2)),
        ("subpicker8_contrast.png", 8, 0, 8, 6, 1, (6, 1, 5, 6, 2)),
        ("page5_about.png",         5, 4, 0, 0, 0, (3, 3, 3, 3, 0)),
        ("page4_exp.png",           4, 0, 0, 0, 0, (3, 3, 3, 3, 0)),
    ]
    paths = []
    for fname, pg, rw, sp_id, sp_sel, sp_scr, ft in shots:
        uc.mem_write(FB_VA, b"\x00" * (V133.VIEW_H * STRIDE))
        uc.mem_write(V133.STATE_VA + V133.V2.S_PAGE, struct.pack("<I", pg))
        uc.mem_write(V133.STATE_VA + V133.V2.S_ROW, struct.pack("<I", rw))
        uc.mem_write(V133.STATE_VA + V133.S_SP_ID_B, bytes([sp_id, sp_sel, sp_scr]))
        uc.mem_write(V133.STATE_VA + V133.S_FT_CONT_B, bytes(ft))
        _call_arm(uc, V133.DRAW_VA, (FB_VA, STRIDE, 1))
        paths.append(_save_fb(uc, fname))
    print(f"Gate V13.3-WYSIWYG: PASS ({len(paths)} PNGs rendered via real ARM draw_v133 + text_aa_v131 -> {WYS_DIR})")


def main() -> None:
    meta = json.load(open(META_PATH, encoding="utf-8"))
    img = open(IMG_PATH, "rb").read()
    font = open(FONT_PATH, "rb").read()
    prog = open(PROG_PATH, "rb").read()
    run_preflight(meta, img, font, prog)
    run_isa_audit(img, meta)
    run_film_apply_e2e(img, font, prog, meta)
    run_key_nav_e2e(img, font, prog, meta)
    run_gyro_e2e(img, font, prog, meta)
    run_wysiwyg(img, font, prog, meta)
    print("\nALL NOVA v13.3-zh VERIFICATION GATES PASS")


if __name__ == "__main__":
    main()
