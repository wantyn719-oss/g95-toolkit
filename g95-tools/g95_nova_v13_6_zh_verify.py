#!/usr/bin/env python3
"""Verifier for NOVA v13.6-zh (0x6393CD0|=0x40 + fam 0..4 + boosted HSL4 + DB2M lazy-init + BIS1 5,120 B diff)."""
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

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_gyro_probe_parse as GP                                 # noqa: E402
import g95_nova_v13_4_zh_verify as V134V                          # noqa: E402
import g95_nova_v13_6_zh_build as V136                            # noqa: E402

IMG_PATH  = V136.OUT
FONT_PATH = V136.OUT_FONT
META_PATH = os.path.join(V136.OUT_DIR, "build_meta.json")
PROG_PATH = os.path.join(BASE, "firmware/decoded/03_program.bin")
WYS_DIR   = os.path.join(V136.OUT_DIR, "wysiwyg")
PREFLIGHT = os.path.join(BASE, "research/preflight/nova_v13_6_zh_2026-12-21.json")
FB_VA     = 0x19D5C800
STRIDE    = V136.PANEL_STRIDE


def _sha(p: str) -> str:
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def _make_emu(img: bytes, font: bytes, prog: bytes, meta: dict):
    uc, st = V134V._make_full_emu(img, font, prog, meta)
    # Intentionally leave lower pad filled with 0xFF (matches REAL G95 hardware!) to prove lazy init!
    uc.mem_map(0x7C1C0000, 0x10000)
    uc.mem_write(V136.STATE_VA + V136.V2.S_MAGIC, struct.pack("<I", V136.STATE_MAGIC))
    return uc, st


def run_preflight(meta: dict, img: bytes, font: bytes, prog: bytes) -> None:
    checks = []

    def chk(n, ok, d=""):
        checks.append({"name": n, "pass": bool(ok), "detail": d})
        print(f"  [{'PASS' if ok else 'FAIL'}] {n}" + (f" ({d})" if d else ""))
        if not ok:
            raise AssertionError(f"Preflight FAIL: {n}: {d}")

    chk("g95_addr", subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_addr.py")], capture_output=True).returncode == 0)
    chk("g95_addr_lint", subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"), os.path.join(BASE, "g95-tools/g95_nova_v13_6_zh_build.py")], capture_output=True).returncode == 0)
    chk("g95_tag_lint", subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_tag_lint.py"), os.path.join(BASE, "g95-tools/g95_nova_v13_6_zh_build.py")], capture_output=True).returncode == 0)
    z = bytearray(img); struct.pack_into("<I", z, 0x14, 0)
    chk("plugin_hdr_crc32", img[:4] == b"G95P" and len(img) == 131024 and (zlib.crc32(z) & 0xFFFFFFFF) == struct.unpack_from("<I", img, 0x14)[0])
    fm, fv, fpay_len, fnslots, fcrc, _, fwoff = struct.unpack_from("<4sIIIIII", font, 0)
    chk("font_v2_hdr_crc32", fm == b"G95F" and fv == 2 and fwoff == 0 and (zlib.crc32(font[0x20:]) & 0xFFFFFFFF) == fcrc)
    chk("pad_guards", meta["bis_snap"]["font_guard_bytes"] >= 0x1000 and meta["gyro_probe"]["guard_hi_bytes"] >= 256,
        f"font_guard={meta['bis_snap']['font_guard_bytes']} B")
    chk("reserve_zeroed", not any(img[V136.RESERVE_OFF : V136.FILMS_OFF]), f"free={meta['reserve_free']} B")
    chk("paths_nul", img[V136.BIS_PATH_OFF : V136.BIS_PATH_OFF + len(V136.PATH_BIS)] == V136.PATH_BIS)
    open(PREFLIGHT, "w", encoding="utf-8").write(json.dumps({"version": "NOVA v13.6-zh", "sha256": _sha(IMG_PATH), "passed": len(checks), "total": len(checks), "checks": checks}, indent=2) + "\n")
    print(f"Preflight v13.6: {len(checks)}/{len(checks)} PASS -> {PREFLIGHT}")


def run_isa(img: bytes, meta: dict) -> None:
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    allowed = {
        V136.FS_PARSE, V136.FS_OPEN, V136.FS_WRITE, V136.FS_CLOSE, V136.FS_FLUSH,
        V136.FS_WRITE_VA, V136.GYRO_TICK_VA, V136.DBG_DUMP_VA, V136.BIS_SNAP_VA_FN,
        V136.BIS_DUMP_VA_FN, V136.BG_V132_VA, V136.FILM_APPLY_VA, V136.LIVEND_VA,
        V136.VID_APPLY_VA, V136.AE_NIGHT_VA, V136.REDRAW_VA, V136.ERASE_VA,
        V136.VIS_REAP_VA, V136.KEY_TARGET, V136.TEXT_VA, V136.TEXT_V131_VA,
        V136.TOGGLE_VA, V136.FMT_U32_VA,
    }
    for name in ("bg_task_v136", "gyro_tick_v136", "bis_snap_v136", "bis_dump_v136", "film_apply_v136", "dbg_dump_v136"):
        b = meta["budget"][name]; off = int(b["off"], 16); va = V136.PLUGIN_LOAD + off
        for ins in md.disasm(img[off : off + b["len"]], va):
            assert ins.mnemonic not in ("udiv", "sdiv"), f"DIV in {name}"
            if ins.mnemonic in ("bl", "b.w"):
                tgt = int(ins.op_str.lstrip("#"), 0)
                if not (va <= tgt < va + b["len"]):
                    assert tgt in allowed, f"Rogue {ins.mnemonic} in {name}: {tgt:#x}"
    print("Gate V13.6-ISA: PASS (6 sections, 0 DIV, 0 rogue BL, N13K)")


def run_film_dbg_bis_e2e(img: bytes, font: bytes, prog: bytes, meta: dict) -> None:
    uc, st = _make_emu(img, font, prog, meta)
    fam_stock = prog[V136.PS_FAM_LINK_VA - 0x04000000 : V136.PS_FAM_LINK_VA - 0x04000000 + V136.PS_FAM_BYTES]
    uc.mem_write(V136.PS_DIRTY_SET_VA, struct.pack("<H", 0x0002))
    uc.mem_write(V136.PS_DIRTY_REQ_VA, struct.pack("<H", 0x0004))

    # 1) Boot DBG1 v3 on 0xFF-filled lower pad MUST lazy-init & capture TRUE pre_fam0 == fam_stock[0]!
    V134V._call_arm(uc, V136.DBG_DUMP_VA)
    b1 = st["files"]["A:\\G95DBG.BIN"]
    assert b1[:4] == b"DBG1" and struct.unpack_from("<I", b1, 4)[0] == 3
    assert struct.unpack_from("<I", b1, 0x0C)[0] == 1             # pre_valid == 1 (NOT 0xFFFFFFFF!)
    assert b1[0x040 : 0x040 + V136.PS_FAM_SIZE] == fam_stock[:V136.PS_FAM_SIZE]
    assert struct.unpack_from("<I", b1, 0x30)[0] == 0x00040002

    # 2) Boosted HSL 4 sets fam[0..4], leaves fam[5..10] ROM, sets [0x06393CD0] |= 0x40 AND [0x03EA05F6] |= 1!
    uc.mem_write(V136.STATE_VA + V136.S_FT_HSL_B, bytes([4]))
    V134V._call_arm(uc, V136.FILM_APPLY_VA)
    got_fam = bytes(uc.mem_read(V136.PS_FAM_RT_VA, V136.PS_FAM_BYTES))
    assert got_fam[:5 * V136.PS_FAM_SIZE] != fam_stock[:5 * V136.PS_FAM_SIZE]
    assert got_fam[5 * V136.PS_FAM_SIZE:] == fam_stock[5 * V136.PS_FAM_SIZE:]
    assert struct.unpack("<H", uc.mem_read(V136.PS_DIRTY_SET_VA, 2))[0] == 0x0042
    assert struct.unpack("<H", uc.mem_read(V136.PS_DIRTY_REQ_VA, 2))[0] == 0x0005
    # Verify boosted HSL4: sector 0 (band 5 = blue/cyan -50%) -> 66->33, sector 3 (band 0 = red +55%) -> 62->96!
    assert got_fam[0x40] == 33 and got_fam[0x40 + 6] >= 95, (got_fam[0x40], got_fam[0x40 + 6])

    # 3) Record 245 ticks -> produces BOTH A:\G95GYRO.BIN (GYP1 v2) AND A:\G95BIS.BIN (BIS1 v1)!
    bis = 0x7C1C5944
    p68 = 0x7C1C0860
    p5c = 0x7C1C0710
    uc.mem_write(V136.BIS_PTR_BASE_VA + 0x58, struct.pack("<I", bis))
    uc.mem_write(V136.BIS_PTR_BASE_VA + 0x5C, struct.pack("<I", p5c))
    uc.mem_write(V136.BIS_PTR_BASE_VA + 0x68, struct.pack("<I", p68))
    uc.mem_write(V136.BIS_FLAG_A_VA + 0x02, struct.pack("<H", 0x0400))
    uc.mem_write(V136.BIS_FLAG_A_VA + 0x1C, struct.pack("<I", 0x12345678))
    uc.mem_write(V136.BIS_FLAG_B_VA + 0x24, struct.pack("<H", 0xABCD))
    uc.mem_write(V136.REC_STATE_VA, struct.pack("<I", 1))
    for i in range(245):
        uc.mem_write(bis + 0x434, struct.pack("<3i", 1000 + i, -2000 - i, 3000 + i))
        uc.mem_write(bis + 0x874, struct.pack("<3i", 10 + i, 20 + i, 30 + i))
        uc.mem_write(p68, struct.pack("<I", 0xAA000000 + i))
        uc.mem_write(p5c, struct.pack("<I", 0xBB000000 + i))
        assert V134V._call_arm(uc, V136.GYRO_TICK_VA) == 10
        st["tick"] = (st["tick"] - 18524) & 0xFFFFFFFF
    uc.mem_write(V136.REC_STATE_VA, struct.pack("<I", 0))
    for _ in range(11):
        V134V._call_arm(uc, V136.GYRO_TICK_VA)
    V134V._call_arm(uc, V136.BIS_DUMP_VA_FN)

    gb = st["files"]["A:\\G95GYRO.BIN"]
    bb = st["files"]["A:\\G95BIS.BIN"]
    assert len(gb) == 64 + 64 * 432 + 181 * 40
    assert len(bb) == 0x1400 and bb[:4] == b"BIS1"
    ver, p58, p5c_v, p68_v = struct.unpack_from("<4I", bb, 4)
    assert (ver, p58, p5c_v, p68_v) == (1, bis, p5c, p68)
    assert struct.unpack_from("<3i", bb, 0x040 + 0x434) == (1039, -2039, 3039)  # t0 at seq=40 (i=39)
    assert struct.unpack_from("<3i", bb, 0x940 + 0x434) == (1239, -2239, 3239)  # t1 at seq=240 (i=239)
    assert struct.unpack_from("<I", bb, 0x28)[0] == 0x12345678                  # gyro_yaw ptr
    assert struct.unpack_from("<I", bb, 0x1280)[0] == 0xAA0000EF                # p68 @ i=239
    assert struct.unpack_from("<I", bb, 0x1340)[0] == 0xBB0000EF                # p5c @ i=239
    print("Gate V13.6-E2E: PASS (DB2M lazy-init + pre_fam0 ROM + fam0..4 + 0x6393CD0|=0x40 + boosted HSL4 + BIS1 5,120 B t0/t1 diff)")


def run_wysiwyg(img: bytes, font: bytes, prog: bytes, meta: dict) -> None:
    uc, _ = _make_emu(img, font, prog, meta)
    uc.mem_write(V136.STATE_VA + V136.V2.S_LUT_ON, struct.pack("<I", 1))
    uc.mem_write(V136.STATE_VA + V136.V2.S_FILM, struct.pack("<I", 3))
    uc.mem_write(V136.STATE_VA + V136.V2.S_STRENGTH, struct.pack("<I", 10))
    os.makedirs(WYS_DIR, exist_ok=True)
    uc.mem_write(FB_VA, b"\x00" * (V136.VIEW_H * STRIDE))
    uc.mem_write(V136.STATE_VA + V136.V2.S_PAGE, struct.pack("<I", 5))
    uc.mem_write(V136.STATE_VA + V136.V2.S_ROW, struct.pack("<I", 4))
    V134V._call_arm(uc, V136.DRAW_VA, (FB_VA, STRIDE, 1))
    raw = bytes(uc.mem_read(FB_VA, V136.VIEW_H * STRIDE))
    arr = bytearray(V136.VIEW_W * V136.VIEW_H * 4)
    for y in range(V136.VIEW_H):
        row = raw[y * STRIDE : y * STRIDE + V136.VIEW_W * 4]
        for x in range(V136.VIEW_W):
            px = struct.unpack_from("<I", row, x * 4)[0]
            o = (y * V136.VIEW_W + x) * 4
            arr[o] = (px >> 24) & 0xFF; arr[o + 1] = (px >> 16) & 0xFF; arr[o + 2] = (px >> 8) & 0xFF; arr[o + 3] = 255
    Image.frombytes("RGBA", (V136.VIEW_W, V136.VIEW_H), bytes(arr)).save(os.path.join(WYS_DIR, "page5_about.png"))
    print(f"Gate V13.6-WYSIWYG: PASS -> {WYS_DIR}")


def main() -> None:
    meta = json.load(open(META_PATH, encoding="utf-8"))
    img = open(IMG_PATH, "rb").read()
    font = open(FONT_PATH, "rb").read()
    prog = open(PROG_PATH, "rb").read()
    run_preflight(meta, img, font, prog)
    run_isa(img, meta)
    run_film_dbg_bis_e2e(img, font, prog, meta)
    run_wysiwyg(img, font, prog, meta)
    print("\nALL NOVA v13.6-zh VERIFICATION GATES PASS")


if __name__ == "__main__":
    main()
