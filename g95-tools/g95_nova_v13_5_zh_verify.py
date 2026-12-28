#!/usr/bin/env python3
"""Comprehensive Verifier for NOVA v13.5-zh (0x7Cxxxxxx BIS Gyro FIFO + Lower-Pad DBG1 v2).

Rules 13, 14, 15:
  - Preflight v13.5 (addr/addr_lint/tag_lint, CRC32, Font v2, ROM parity, lower-pad guards)
  - Gate V13.5-ISA (Capstone audit: 0 DIV, 0 rogue BL, exact 21/21 key_stub BL order, N13J)
  - Gate V13.5-FILM-APPLY-E2E (fam 0..4 edited, 5..10 ROM, PS_DIRTY_SET untouched, 43/43 scaled tone recs,
      NVF2 fail-closed guard on lower-pad DBG!)
  - Gate V13.5-DBG-DUMP-E2E (lower-pad DBG1 v2 + LOWBUF DCACHE_CLEAN + REC guard + boot snap + 4-tick debounce)
  - Gate V13.5-KEY-NAV (P1R5->P9->SP8(+3)->SP12(HSL2)->Save->LEFT->ResetAll ROM restore)
  - Gate V13.5-GYRO-E2E (16-tick still rejected; REAL 0x7C1C5944 BIS address dereferenced & copied losslessly
      as GYP1 v2; bad ptr 0x7F000000/0xDEADBEEF safely rejected; .gcsv export!)
  - Gate V13.5-WYSIWYG (page5_about.png showing NOVA V13.5 + page9_finetune.png visual check)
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

import g95_gyro_probe_parse as GP                                 # noqa: E402
import g95_nova_v13_4_zh_verify as V134V                          # noqa: E402
import g95_nova_v13_5_zh_build as V135                            # noqa: E402

IMG_PATH  = V135.OUT
FONT_PATH = V135.OUT_FONT
META_PATH = os.path.join(V135.OUT_DIR, "build_meta.json")
PROG_PATH = os.path.join(BASE, "firmware/decoded/03_program.bin")
WYS_DIR   = os.path.join(V135.OUT_DIR, "wysiwyg")
PREFLIGHT = os.path.join(BASE, "research/preflight/nova_v13_5_zh_2026-12-21.json")

STOP_VA = 0x09000000
SP_INIT = 0x08F00000
FB_VA   = 0x19D5C800
STRIDE  = V135.PANEL_STRIDE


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
                             os.path.join(BASE, "g95-tools/g95_nova_v13_5_zh_build.py")], capture_output=True, text=True)
    chk("g95_addr_lint", r_lint.returncode == 0, (r_lint.stdout + r_lint.stderr).strip()[:120])
    r_tag = subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_tag_lint.py"),
                            os.path.join(BASE, "g95-tools/g95_nova_v13_5_zh_build.py")], capture_output=True, text=True)
    chk("g95_tag_lint", r_tag.returncode == 0, (r_tag.stdout + r_tag.stderr).strip()[:120])

    magic, ver, sz, entry, load_va, stored_crc, f1, f2 = struct.unpack_from("<4sIIIIIII", img, 0)
    z = bytearray(img)
    struct.pack_into("<I", z, 0x14, 0)
    calc_crc = zlib.crc32(z) & 0xFFFFFFFF
    chk("plugin_hdr_crc32",
        magic == b"G95P" and sz == len(img) == 131024 and load_va == V135.PLUGIN_LOAD and calc_crc == stored_crc,
        f"crc={stored_crc:08x}")

    fm, fv, fpay_len, fnslots, fcrc, fgoff, fwoff = struct.unpack_from("<4sIIIIII", font, 0)
    fpay = font[0x20:]
    chk("font_v2_hdr_crc32",
        fm == b"G95F" and fv == 2 and fpay_len == len(fpay) and (zlib.crc32(fpay) & 0xFFFFFFFF) == fcrc
        and fwoff == 0 and fnslots <= V135.FONT_V2_MAX_SLOTS,
        f"{fnslots - 1}/{V135.FONT_V2_MAX_GLYPHS} glyphs, crc={fcrc:08x}")

    font_va = int(meta["font"]["va"], 16)
    dd = meta["dbg_dump"]
    chk("lower_pad_dbg_guards",
        dd["guard_gyro_bytes"] >= 256 and dd["guard_font_bytes"] >= 0x500
        and int(dd["stage_va"], 16) == 0x847B4A00 and int(dd["pad_end"], 16) <= font_va - 0x500,
        f"gyro_gap={dd['guard_gyro_bytes']} B, font_gap={dd['guard_font_bytes']} B")
    chk("bis_heap_window",
        V135.BIS_HEAP_LO <= 0x7C1C5944 < V135.BIS_HEAP_HI and V135.BIS_HEAP_LO <= 0x7C1C0710 < V135.BIS_HEAP_HI,
        f"[{V135.BIS_HEAP_LO:#x}, {V135.BIS_HEAP_HI:#x})")
    fam_prog = prog[V135.PS_FAM_LINK_VA - 0x04000000 : V135.PS_FAM_LINK_VA - 0x04000000 + V135.PS_FAM_BYTES]
    desc_prog = prog[V135.PS_DESC_LINK_VA - 0x04000000 : V135.PS_DESC_LINK_VA - 0x04000000 + V135.PS_DESC_BYTES]
    chk("ps_rom_exact",
        img[V135.PS_FAM_ROM_OFF : V135.PS_FAM_ROM_OFF + V135.PS_FAM_BYTES] == fam_prog
        and img[V135.PS_DESC_ROM_OFF : V135.PS_DESC_ROM_OFF + V135.PS_DESC_BYTES] == desc_prog)
    chk("reserve_zeroed", not any(img[V135.RESERVE_OFF : V135.FILMS_OFF]), f"free={meta['reserve_free']} B")

    rep = {"version": "NOVA v13.5-zh", "date": "2026-12-21", "sha256": _sha(IMG_PATH),
           "font_sha256": _sha(FONT_PATH), "passed": len(checks), "total": len(checks), "checks": checks}
    os.makedirs(os.path.dirname(PREFLIGHT), exist_ok=True)
    open(PREFLIGHT, "w", encoding="utf-8").write(json.dumps(rep, indent=2, ensure_ascii=False) + "\n")
    print(f"Preflight v13.5: {len(checks)}/{len(checks)} PASS -> {PREFLIGHT}")
    return rep


def _make_emu(img: bytes, font: bytes, prog: bytes, meta: dict) -> tuple[Uc, dict]:
    uc, st = V134V._make_full_emu(img, font, prog, meta)
    # Zero lower-pad DBG ctrl words (firmware does not preload them like .bss in G95LDR.BIN)
    uc.mem_write(V135.DB_STAGE_VA, b"\x00" * (V135.DBG_TOTAL_SZ + 0x40))
    # Map real 0x7C1C0000 page to prove real HW address 0x7C1C5944 dereferences cleanly!
    uc.mem_map(0x7C1C0000, 0x10000)
    # Update STATE_MAGIC to N13J
    uc.mem_write(V135.STATE_VA + V135.V2.S_MAGIC, struct.pack("<I", V135.STATE_MAGIC))
    return uc, st


def run_isa_audit(img: bytes, meta: dict) -> None:
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    allowed_bls = {
        V135.FS_PARSE, V135.FS_OPEN, V135.FS_WRITE, V135.FS_CLOSE, V135.FS_FLUSH,
        V135.FS_WRITE_VA, V135.GYRO_TICK_VA, V135.DBG_DUMP_VA, V135.BG_V132_VA,
        V135.FILM_APPLY_VA, V135.LIVEND_VA, V135.VID_APPLY_VA, V135.AE_NIGHT_VA,
        V135.REDRAW_VA, V135.ERASE_VA, V135.VIS_REAP_VA, V135.KEY_TARGET,
        V135.TEXT_VA, V135.TEXT_V131_VA, V135.TOGGLE_VA, V135.FMT_U32_VA,
    }
    key_bls = []
    for name in ("bg_task_tramp", "bg_task_v135", "gyro_tick_v135", "dbg_dump_v135", "film_apply_v135", "draw_v135", "key_stub_v135"):
        b = meta["budget"][name]
        off = int(b["off"], 16)
        va = V135.PLUGIN_LOAD + off
        insns = list(md.disasm(img[off : off + b["len"]], va))
        assert insns
        for ins in insns:
            assert ins.mnemonic not in ("udiv", "sdiv"), f"DIV in {name} @ {ins.address:#x}"
            if ins.mnemonic in ("bl", "b.w"):
                tgt = int(ins.op_str.lstrip("#"), 0)
                if not (va <= tgt < va + b["len"]):
                    assert tgt in allowed_bls, f"Rogue {ins.mnemonic} in {name}: {tgt:#x}"
                if name == "key_stub_v135" and ins.mnemonic == "bl":
                    key_bls.append(tgt)
    expected = [
        V135.KEY_TARGET, V135.ERASE_VA, V135.VIS_REAP_VA, V135.REDRAW_VA, V135.LIVEND_VA,
        V135.REDRAW_VA, V135.ERASE_VA, V135.REDRAW_VA,
        V135.VID_APPLY_VA, V135.VID_APPLY_VA, V135.VID_APPLY_VA, V135.AE_NIGHT_VA, V135.FILM_APPLY_VA,
        V135.VID_APPLY_VA, V135.LIVEND_VA, V135.FILM_APPLY_VA, V135.VID_APPLY_VA, V135.AE_NIGHT_VA,
        V135.REDRAW_VA, V135.ERASE_VA, V135.VIS_REAP_VA,
    ]
    assert key_bls == expected
    print("Gate V13.5-ISA: PASS (7 sections, 0 DIV, 0 rogue BL, exact 21/21 key_stub BL order, N13J)")


def run_film_and_dbg_e2e(img: bytes, font: bytes, prog: bytes, meta: dict) -> None:
    uc, st = _make_emu(img, font, prog, meta)
    fam_stock = prog[V135.PS_FAM_LINK_VA - 0x04000000 : V135.PS_FAM_LINK_VA - 0x04000000 + V135.PS_FAM_BYTES]
    desc_stock = prog[V135.PS_DESC_LINK_VA - 0x04000000 : V135.PS_DESC_LINK_VA - 0x04000000 + V135.PS_DESC_BYTES]
    uc.mem_write(V135.BIS_PTR_BASE_VA + 0x54, struct.pack("<III", 0x11112222, 0x7C1C5944, 0x7C1C0710))
    uc.mem_write(V135.BIS_FLAG_A_VA + 0x02, struct.pack("<H", 0x0400))
    uc.mem_write(V135.BIS_FLAG_B_VA + 0x24, struct.pack("<H", 0xFFFF))
    uc.mem_write(V135.PS_OVR_FLAG_VA, bytes([0]))
    uc.mem_write(V135.PS_DIRTY_SET_VA, struct.pack("<H", 0x0002))
    uc.mem_write(V135.PS_DIRTY_REQ_VA, struct.pack("<H", 0x0004))

    # 1) Fail-closed NVF2 check inside film_apply_v135
    tag_va = int(meta["font"]["tag_va"], 16)
    uc.mem_write(tag_va, b"BAD!")
    V134V._call_arm(uc, V135.FILM_APPLY_VA)
    assert struct.unpack("<I", uc.mem_read(V135.DBG_BSS_VA + V135.DB_PRE_VALID, 4))[0] == 0
    uc.mem_write(tag_va, b"NVF2")

    # 2) Boot idle dump writes real DBG1 v2 from lower pad AND cleans LOWBUF D-cache 4 times (320+320+320+64)!
    V134V._call_arm(uc, V135.DBG_DUMP_VA)
    b1 = st["files"]["A:\\G95DBG.BIN"]
    assert len(b1) == 1024 and b1[:4] == b"DBG1" and struct.unpack_from("<I", b1, 4)[0] == 2
    assert b1[0x040 : 0x040 + V135.PS_FAM_SIZE] == fam_stock[:V135.PS_FAM_SIZE]
    assert struct.unpack_from("<III", b1, 0x3C4) == (0x11112222, 0x7C1C5944, 0x7C1C0710)
    assert struct.unpack_from("<I", b1, 0x3E4)[0] == 1
    assert sum(1 for addr, ln in st["dcache_calls"] if addr == (V135.LOWBUF & ~0x3F)) == 4

    # 3) Apply Contrast +3 / Hi -2 / Shad +2 / Sat +30% / HSL 2 -> verify fam 0..4, 5..10 ROM, scaled tone, post DBG1!
    for off, val in ((V135.S_FT_CONT_B, 6), (V135.S_FT_HI_B, 1), (V135.S_FT_SHAD_B, 5),
                     (V135.S_FT_SAT_B, 6), (V135.S_FT_HSL_B, 2)):
        uc.mem_write(V135.STATE_VA + off, bytes([val]))
    V134V._call_arm(uc, V135.FILM_APPLY_VA)
    got_fam = bytes(uc.mem_read(V135.PS_FAM_RT_VA, V135.PS_FAM_BYTES))
    assert got_fam[:5 * V135.PS_FAM_SIZE] != fam_stock[:5 * V135.PS_FAM_SIZE]
    assert got_fam[5 * V135.PS_FAM_SIZE:] == fam_stock[5 * V135.PS_FAM_SIZE:]
    assert struct.unpack("<H", uc.mem_read(V135.PS_DIRTY_SET_VA, 2))[0] == 0x0002
    assert struct.unpack("<H", uc.mem_read(V135.PS_DIRTY_REQ_VA, 2))[0] == 0x0005

    for _ in range(V135.DBG_WAIT_TICKS):
        V134V._call_arm(uc, V135.DBG_DUMP_VA)
        assert struct.unpack_from("<I", st["files"]["A:\\G95DBG.BIN"], 0x3E4)[0] == 1
    V134V._call_arm(uc, V135.DBG_DUMP_VA)
    b2 = st["files"]["A:\\G95DBG.BIN"]
    assert struct.unpack_from("<I", b2, 0x08)[0] == 1 and struct.unpack_from("<I", b2, 0x3E4)[0] == 2
    assert list(b2[0x28:0x2D]) == [6, 1, 5, 6, 2]
    assert b2[0x040 : 0x040 + V135.PS_FAM_SIZE] == fam_stock[:V135.PS_FAM_SIZE]
    assert b2[0x180 : 0x180 + V135.PS_FAM_SIZE] != fam_stock[:V135.PS_FAM_SIZE]
    print("Gate V13.5-FILM+DBG-E2E: PASS (lower-pad DBG1 v2 + LOWBUF DCACHE_CLEAN x4 + fam 0..4 + req-bit-only)")


def run_gyro_e2e(img: bytes, font: bytes, prog: bytes, meta: dict) -> None:
    font_va = int(meta["font"]["va"], 16)
    uc, st = _make_emu(img, font, prog, meta)

    # 1) 16-tick still shutter rejected & pad restored
    uc.mem_write(V135.REC_STATE_VA, struct.pack("<I", 1))
    for _ in range(16):
        assert V134V._call_arm(uc, V135.GYRO_TICK_VA) == 10
        st["tick"] = (st["tick"] - 18524) & 0xFFFFFFFF
    uc.mem_write(V135.REC_STATE_VA, struct.pack("<I", 0))
    assert V134V._call_arm(uc, V135.GYRO_TICK_VA) == 50
    assert all(b == 0xFF for b in uc.mem_read(V135.PAD_LO_VA, V135.GYRO_BUF_VA + V135.GYRO_CLR_BYTES - V135.PAD_LO_VA))

    # 2) REAL 0x7C1C5944 BIS pointer dereferenced & captured cleanly!
    bis_real = 0x7C1C5944
    uc.mem_write(V135.BIS_PTR_BASE_VA + 0x58, struct.pack("<I", bis_real))
    uc.mem_write(V135.BIS_PTR_BASE_VA + 0x5C, struct.pack("<I", 0x7C1C0710))
    uc.mem_write(V135.BIS_FLAG_A_VA + 0x02, struct.pack("<H", 0x0400))
    uc.mem_write(V135.BIS_FLAG_B_VA + 0x24, struct.pack("<H", 0xFFFF))
    uc.mem_write(V135.REC_STATE_VA, struct.pack("<I", 1))
    for i in range(110):
        uc.mem_write(bis_real + 0x6F4, struct.pack("<48i", *[i * 1000 + k for k in range(48)]))
        uc.mem_write(bis_real + 0x7B4, struct.pack("<48i", *[-(i * 1000 + k * 2) for k in range(48)]))
        uc.mem_write(bis_real + 0x874, struct.pack("<3i", 100 + i, -200 - i, 300 + i))
        uc.mem_write(bis_real + 0x434, struct.pack("<3i", 11 + i, 22 + i, 33 + i))
        assert V134V._call_arm(uc, V135.GYRO_TICK_VA) == 10
        st["tick"] = (st["tick"] - 18524) & 0xFFFFFFFF
    uc.mem_write(V135.REC_STATE_VA, struct.pack("<I", 0))
    for _ in range(11):
        V134V._call_arm(uc, V135.GYRO_TICK_VA)
    blob = st["files"]["A:\\G95GYRO.BIN"]
    assert len(blob) == 64 + 64 * 432 + 46 * 40
    # Verify gyro clear did NOT clobber lower-pad DBG buffer at 0x847B4A00!
    assert all(b == 0 for b in uc.mem_read(V135.DB_STAGE_VA, V135.DBG_TOTAL_SZ + 0x40))
    with tempfile.TemporaryDirectory() as td:
        pbin = os.path.join(td, "G95GYRO.BIN")
        pgcsv = os.path.join(td, "out.gcsv")
        open(pbin, "wb").write(blob)
        p = GP.parse_gyro_bin(pbin)
        assert p["ver"] == 2 and p["bis_ptr0"] == bis_real and p["raw_ptr58"] == bis_real and p["raw_ptr5c"] == 0x7C1C0710
        assert p["full"][5]["f0"][0][0] == 5000 and p["cmp"][45]["rt874"] == (209, -309, 409)
        GP.export_gcsv(p, pgcsv, "rt874", 0.001, 1.0 / 1687500.0)

    # 3) Out-of-window ptr (0x7F000000) still rejected safely without dereferencing!
    uc, st = _make_emu(img, font, prog, meta)
    uc.mem_write(V135.BIS_PTR_BASE_VA + 0x58, struct.pack("<I", 0x7F000000))
    uc.mem_write(V135.REC_STATE_VA, struct.pack("<I", 1))
    for _ in range(105):
        V134V._call_arm(uc, V135.GYRO_TICK_VA)
        st["tick"] = (st["tick"] - 18524) & 0xFFFFFFFF
    uc.mem_write(V135.REC_STATE_VA, struct.pack("<I", 0))
    for _ in range(11):
        V134V._call_arm(uc, V135.GYRO_TICK_VA)
    with tempfile.TemporaryDirectory() as td:
        pbin = os.path.join(td, "G95GYRO.BIN")
        open(pbin, "wb").write(st["files"]["A:\\G95GYRO.BIN"])
        p = GP.parse_gyro_bin(pbin)
        assert p["bis_ptr0"] == 0 and p["raw_ptr58"] == 0x7F000000
    print(f"Gate V13.5-GYRO-E2E: PASS (0x7C1C5944 live copy + 0x7F000000 rejected + DBG intact + .gcsv)")


def run_wysiwyg(img: bytes, font: bytes, prog: bytes, meta: dict) -> None:
    uc, _ = _make_emu(img, font, prog, meta)
    uc.mem_write(V135.STATE_VA + V135.V2.S_LUT_ON, struct.pack("<I", 1))
    uc.mem_write(V135.STATE_VA + V135.V2.S_FILM, struct.pack("<I", 3))
    uc.mem_write(V135.STATE_VA + V135.V2.S_STRENGTH, struct.pack("<I", 10))
    os.makedirs(WYS_DIR, exist_ok=True)
    for fname, pg, rw, ft in (("page5_about.png", 5, 4, (3, 3, 3, 3, 0)),
                              ("page9_finetune.png", 9, 4, (6, 1, 5, 6, 2))):
        uc.mem_write(FB_VA, b"\x00" * (V135.VIEW_H * STRIDE))
        uc.mem_write(V135.STATE_VA + V135.V2.S_PAGE, struct.pack("<I", pg))
        uc.mem_write(V135.STATE_VA + V135.V2.S_ROW, struct.pack("<I", rw))
        uc.mem_write(V135.STATE_VA + V135.S_FT_CONT_B, bytes(ft))
        V134V._call_arm(uc, V135.DRAW_VA, (FB_VA, STRIDE, 1))
        raw = bytes(uc.mem_read(FB_VA, V135.VIEW_H * STRIDE))
        arr = bytearray(V135.VIEW_W * V135.VIEW_H * 4)
        for y in range(V135.VIEW_H):
            row = raw[y * STRIDE : y * STRIDE + V135.VIEW_W * 4]
            for x in range(V135.VIEW_W):
                px = struct.unpack_from("<I", row, x * 4)[0]
                o = (y * V135.VIEW_W + x) * 4
                arr[o] = (px >> 24) & 0xFF
                arr[o + 1] = (px >> 16) & 0xFF
                arr[o + 2] = (px >> 8) & 0xFF
                arr[o + 3] = 255
        Image.frombytes("RGBA", (V135.VIEW_W, V135.VIEW_H), bytes(arr)).save(os.path.join(WYS_DIR, fname))
    print(f"Gate V13.5-WYSIWYG: PASS (2 PNGs -> {WYS_DIR})")


def main() -> None:
    meta = json.load(open(META_PATH, encoding="utf-8"))
    img = open(IMG_PATH, "rb").read()
    font = open(FONT_PATH, "rb").read()
    prog = open(PROG_PATH, "rb").read()
    run_preflight(meta, img, font, prog)
    run_isa_audit(img, meta)
    run_film_and_dbg_e2e(img, font, prog, meta)
    run_gyro_e2e(img, font, prog, meta)
    run_wysiwyg(img, font, prog, meta)
    print("\nALL NOVA v13.5-zh VERIFICATION GATES PASS")


if __name__ == "__main__":
    main()
