#!/usr/bin/env python3
"""Verifier for NOVA v13.7-zh (0x06393CD0 BANNED + boosted HSL4 + GYP1 v3 16+1650 signed gyro + .gcsv export)."""
from __future__ import annotations

import hashlib, json, os, struct, subprocess, sys, tempfile, zlib
from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
from PIL import Image

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_gyro_probe_parse as GP                                 # noqa: E402
import g95_nova_v13_4_zh_verify as V134V                          # noqa: E402
import g95_nova_v13_7_zh_build as V137                            # noqa: E402

IMG_PATH  = V137.OUT
FONT_PATH = V137.OUT_FONT
META_PATH = os.path.join(V137.OUT_DIR, "build_meta.json")
PROG_PATH = os.path.join(BASE, "firmware/decoded/03_program.bin")
PREFLIGHT = os.path.join(BASE, "research/preflight/nova_v13_7_zh_2026-12-21.json")
WYS_DIR   = os.path.join(V137.OUT_DIR, "wysiwyg")
FB_VA, STRIDE = 0x19D5C800, V137.PANEL_STRIDE


def _sha(p): return hashlib.sha256(open(p, "rb").read()).hexdigest()


def main() -> None:
    meta = json.load(open(META_PATH, encoding="utf-8"))
    img, font, prog = open(IMG_PATH, "rb").read(), open(FONT_PATH, "rb").read(), open(PROG_PATH, "rb").read()
    checks = []
    def chk(n, ok, d=""):
        checks.append({"name": n, "pass": bool(ok), "detail": d})
        print(f"  [{'PASS' if ok else 'FAIL'}] {n}" + (f" ({d})" if d else ""))
        if not ok: raise AssertionError(f"{n}: {d}")
    chk("g95_addr", subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_addr.py")], capture_output=True).returncode == 0)
    chk("g95_addr_lint", subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"), os.path.join(BASE, "g95-tools/g95_nova_v13_7_zh_build.py")], capture_output=True).returncode == 0)
    chk("g95_tag_lint", subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_tag_lint.py"), os.path.join(BASE, "g95-tools/g95_nova_v13_7_zh_build.py")], capture_output=True).returncode == 0)
    z = bytearray(img); struct.pack_into("<I", z, 0x14, 0)
    chk("plugin_hdr_crc32", img[:4] == b"G95P" and len(img) == 131024 and (zlib.crc32(z) & 0xFFFFFFFF) == struct.unpack_from("<I", img, 0x14)[0])
    chk("font_guard", meta["dbg_dump"]["font_guard_bytes"] >= 0x1000, f"{meta['dbg_dump']['font_guard_bytes']} B")
    chk("dirty_set_banned", meta["film_finetune"]["ps_dirty_set_written"] is False)
    chk("reserve_zeroed", not any(img[V137.RESERVE_OFF : V137.FILMS_OFF]))
    open(PREFLIGHT, "w", encoding="utf-8").write(json.dumps({"version": "NOVA v13.7-zh", "sha256": _sha(IMG_PATH), "passed": len(checks), "total": len(checks), "checks": checks}, indent=2) + "\n")
    print(f"Preflight v13.7: {len(checks)}/{len(checks)} PASS")

    # ISA audit
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    for name in ("bg_task_v137", "gyro_tick_v137", "film_apply_v137", "dbg_dump_v137"):
        b = meta["budget"][name]; off = int(b["off"], 16); va = V137.PLUGIN_LOAD + off
        for ins in md.disasm(img[off : off + b["len"]], va):
            assert ins.mnemonic not in ("udiv", "sdiv")
    print("Gate V13.7-ISA: PASS (0 DIV, N13L)")

    # E2E: film_apply_v137 leaves 0x06393CD0 untouched + boosted HSL4 + GYP1 v3 16+44 signed gyro + .gcsv!
    uc, st = V134V._make_full_emu(img, font, prog, meta)
    uc.mem_map(0x7C1C0000, 0x10000)
    uc.mem_write(V137.STATE_VA + V137.V2.S_MAGIC, struct.pack("<I", V137.STATE_MAGIC))
    uc.mem_write(V137.PS_DIRTY_SET_VA, struct.pack("<H", 0x0002))
    uc.mem_write(V137.PS_DIRTY_REQ_VA, struct.pack("<H", 0x0004))
    uc.mem_write(V137.STATE_VA + V137.S_FT_HSL_B, bytes([4]))
    V134V._call_arm(uc, V137.FILM_APPLY_VA)
    assert struct.unpack("<H", uc.mem_read(V137.PS_DIRTY_SET_VA, 2))[0] == 0x0002, "0x06393CD0 MUST stay untouched!"
    assert struct.unpack("<H", uc.mem_read(V137.PS_DIRTY_REQ_VA, 2))[0] == 0x0005
    got_fam = bytes(uc.mem_read(V137.PS_FAM_RT_VA, V137.PS_FAM_BYTES))
    assert got_fam[0x40] == 33 and got_fam[0x46] >= 95

    bis = 0x7C1C5944
    uc.mem_write(V137.BIS_PTR_BASE_VA + 0x58, struct.pack("<I", bis))
    uc.mem_write(V137.REC_STATE_VA, struct.pack("<I", 1))
    for i in range(120):
        uc.mem_write(bis + 0x434, struct.pack("<3i", -1000 + i * 20, 2000 - i * 10, 0))
        uc.mem_write(bis + 0x440, struct.pack("<3i", -100 + i, 200 - i, -300 + i))
        uc.mem_write(bis + 0x494, struct.pack("<3i", 500 + i, -600 - i, 700 + i))
        assert V134V._call_arm(uc, V137.GYRO_TICK_VA) == 10
        st["tick"] = (st["tick"] - 18524) & 0xFFFFFFFF
    uc.mem_write(V137.REC_STATE_VA, struct.pack("<I", 0))
    for _ in range(11): V134V._call_arm(uc, V137.GYRO_TICK_VA)
    blob = st["files"]["A:\\G95GYRO.BIN"]
    assert len(blob) == 64 + 16 * 432 + 104 * 40
    with tempfile.TemporaryDirectory() as td:
        pb = os.path.join(td, "G95GYRO.BIN"); pg = os.path.join(td, "out.gcsv")
        open(pb, "wb").write(blob)
        p = GP.parse_gyro_bin(pb)
        assert p["ver"] == 3 and len(p["full"]) == 16 and len(p["cmp"]) == 104
        assert p["cmp"][103]["rt434"] == (-1000 + 119 * 20, 2000 - 119 * 10, 0)
        assert p["cmp"][103]["rt440"] == (-100 + 119, 200 - 119, -300 + 119)
        assert p["cmp"][103]["p494"] == (500 + 119, -600 - 119, 700 + 119)
        GP.export_gcsv(p, pg, "rt434_448", 0.01, 1.0 / 1687500.0)
        assert "GYROFLOW IMU LOG" in open(pg).read()
    print(f"Gate V13.7-E2E: PASS (0x06393CD0 untouched + boosted HSL4 + GYP1 v3 {len(blob):,} B + .gcsv)")

    os.makedirs(WYS_DIR, exist_ok=True)
    uc.mem_write(FB_VA, b"\x00" * (V137.VIEW_H * STRIDE))
    uc.mem_write(V137.STATE_VA + V137.V2.S_PAGE, struct.pack("<I", 5))
    uc.mem_write(V137.STATE_VA + V137.V2.S_ROW, struct.pack("<I", 4))
    V134V._call_arm(uc, V137.DRAW_VA, (FB_VA, STRIDE, 1))
    raw = bytes(uc.mem_read(FB_VA, V137.VIEW_H * STRIDE))
    arr = bytearray(V137.VIEW_W * V137.VIEW_H * 4)
    for y in range(V137.VIEW_H):
        row = raw[y * STRIDE : y * STRIDE + V137.VIEW_W * 4]
        for x in range(V137.VIEW_W):
            px = struct.unpack_from("<I", row, x * 4)[0]; o = (y * V137.VIEW_W + x) * 4
            arr[o] = (px >> 24) & 0xFF; arr[o + 1] = (px >> 16) & 0xFF; arr[o + 2] = (px >> 8) & 0xFF; arr[o + 3] = 255
    Image.frombytes("RGBA", (V137.VIEW_W, V137.VIEW_H), bytes(arr)).save(os.path.join(WYS_DIR, "page5_about.png"))
    print("ALL NOVA v13.7-zh VERIFICATION GATES PASS")


if __name__ == "__main__":
    main()
