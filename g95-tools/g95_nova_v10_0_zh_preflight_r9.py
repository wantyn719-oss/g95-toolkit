#!/usr/bin/env python3
"""Preflight Gate for G95 NOVA v10.0-r4 (Rule 10 / Rule 12 / Rule 14 / Rule 15).

Reads real decoded firmware components (03_program.bin / 05_postboot1.bin / 06_postboot2.bin)
and the built plugin to verify every hook site, target, native video row, state-byte map,
deliverable hash, and the full offline verification suite.
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
import sys
import zlib

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_nova_v10_0_zh_build_r9 as V10                          # noqa: E402

EXPECTED_SHA = "52d9426ecba3deff601dbece10186afeb168bf7d9a6d276f315bef3e5d598137"
OUT_JSON = os.path.join(BASE, "research/preflight/nova_v10_0_zh_r9_2026-12-18.json")


def thumb_bl_target(site: int, word: int) -> int:
    h1, h2 = word & 0xFFFF, (word >> 16) & 0xFFFF
    assert (h1 & 0xF800) == 0xF000 and (h2 & 0xD000) == 0xD000, f"Not Thumb BL: {word:#x}"
    s = (h1 >> 10) & 1
    j1, j2 = (h2 >> 13) & 1, (h2 >> 11) & 1
    i1, i2 = ~(j1 ^ s) & 1, ~(j2 ^ s) & 1
    imm = (s << 24) | (i1 << 23) | (i2 << 22) | ((h1 & 0x3FF) << 12) | ((h2 & 0x7FF) << 1)
    if s:
        imm -= 1 << 25
    return site + 4 + imm


def main() -> None:
    checks: list[dict] = []

    def check(name: str, ok: bool, detail: str = "") -> bool:
        checks.append({"name": name, "pass": bool(ok), "detail": detail})
        print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f" ({detail})" if detail else ""))
        return ok

    V10._sync_vas()
    prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    pb1 = open(os.path.join(BASE, "firmware/decoded/05_postboot1.bin"), "rb").read()
    pb2 = open(os.path.join(BASE, "firmware/decoded/06_postboot2.bin"), "rb").read()
    blob = open(V10.OUT, "rb").read()

    def prog_w32(rt: int) -> int:
        lk = A.runtime_to_program_link(rt)
        return struct.unpack_from("<I", prog, lk - A.PROGRAM_LINK_BASE)[0]

    def pb1_w32(rt: int) -> int:
        return struct.unpack_from("<I", pb1, rt - A.POSTBOOT_RT_BASE)[0]

    def pb2_w16(rt: int) -> int:
        return struct.unpack_from("<H", pb2, rt - 0x84C30000)[0]

    # 1. Deliverable integrity
    sha = hashlib.sha256(blob).hexdigest()
    check("plugin_sha256", sha == EXPECTED_SHA, sha)
    check("plugin_size_le_128k", len(blob) == V10.PLUGIN_SIZE <= 0x20000, f"{len(blob)} B")
    tmp = bytearray(blob)
    tmp[0x14:0x18] = b"\x00\x00\x00\x00"
    check("g95p_header_crc32", blob[:4] == b"G95P" and struct.unpack_from("<I", blob, 0x14)[0] == (zlib.crc32(tmp) & 0xFFFFFFFF))

    # 2. Address lint
    r_lint = subprocess.run(
        [sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
         os.path.join(BASE, "g95-tools/g95_nova_v10_0_zh_build_r9.py"),
         os.path.join(BASE, "g95-tools/g95_nova_v10_0_zh_verify_r9.py"),
         os.path.join(BASE, "g95-tools/g95_nova_v10_0_zh_preflight_r9.py")],
        cwd=BASE, capture_output=True, text=True)
    check("g95_addr_lint", r_lint.returncode == 0, (r_lint.stdout or r_lint.stderr).strip().splitlines()[-1] if (r_lint.stdout or r_lint.stderr) else "")

    # 3. All hook sites in real decoded firmware
    check("KEY_SITE orig (03_program)", prog_w32(V10.KEY_SITE) == V10.KEY_ORIG, hex(prog_w32(V10.KEY_SITE)))
    check("LIVE_HOOK orig (03_program)", prog_w32(V10.LIVE_HOOK) == V10.LIVE_ORIG, hex(prog_w32(V10.LIVE_HOOK)))
    check("STILL_HOOK orig (03_program)", prog_w32(V10.STILL_HOOK) == V10.STILL_ORIG, hex(prog_w32(V10.STILL_HOOK)))
    check("VIS_SITE orig (03_program)", prog_w32(V10.VIS_SITE) == V10.VIS_ORIG, hex(prog_w32(V10.VIS_SITE)))
    check("TOUCH_SITE orig (03_program)", prog_w32(V10.TOUCH_SITE) == V10.TOUCH_ORIG, hex(prog_w32(V10.TOUCH_SITE)))
    check("SSCAN_SITE orig (03_program)", prog_w32(V10.SSCAN_SITE) == V10.SSCAN_ORIG, hex(prog_w32(V10.SSCAN_SITE)))
    sscan_tgt = thumb_bl_target(V10.SSCAN_SITE_LINK, V10.SSCAN_ORIG)
    check("SSCAN_SITE BL->0x04216ECE", sscan_tgt == V10.SSCAN_TARGET_LINK, hex(sscan_tgt))
    check("FUNNEL_SITE orig (05_postboot1)", pb1_w32(V10.FUNNEL_SITE) == V10.FUNNEL_ORIG, hex(pb1_w32(V10.FUNNEL_SITE)))
    check("REC_LIMIT_SITE orig (06_postboot2)", pb2_w16(V10.REC_LIMIT_SITE) == V10.REC_LIMIT_ORIG, hex(pb2_w16(V10.REC_LIMIT_SITE)))

    # 3b. r9 shared key-mailbox provenance: FCE4 literal 0x03EA9000 (link 0x04270200) and
    #     str.w r0,[r2,#0x210] @ link 0x04270080; stub mirrors 0x03EA9210 from/to this address.
    def prog_w16(link: int) -> int:
        return struct.unpack_from("<H", prog, link - A.PROGRAM_LINK_BASE)[0]

    check("r9_KEY_MAILBOX_VA_constant", V10.KEY_MAILBOX_VA == 0x03EA9000 and V10.KEY_MIRROR_VA == 0x03EA9210,
          f"mailbox={V10.KEY_MAILBOX_VA:#x} mirror={V10.KEY_MIRROR_VA:#x}")
    check("r9_FCE4_literal_0x03EA9000", struct.unpack_from("<I", prog, 0x04270200 - A.PROGRAM_LINK_BASE)[0] == 0x03EA9000,
          hex(struct.unpack_from("<I", prog, 0x04270200 - A.PROGRAM_LINK_BASE)[0]))
    check("r9_FCE4_str_0x208", prog[0x04270070 - A.PROGRAM_LINK_BASE:0x04270074 - A.PROGRAM_LINK_BASE] == bytes.fromhex("c2f80802"))
    check("r9_FCE4_str_0x210", prog[0x04270080 - A.PROGRAM_LINK_BASE:0x04270084 - A.PROGRAM_LINK_BASE] == bytes.fromhex("c2f81002"))
    check("r9_FCE4_str_0x20c", prog[0x04270136 - A.PROGRAM_LINK_BASE:0x0427013a - A.PROGRAM_LINK_BASE] == bytes.fromhex("c2f80c02"))

    # 4. Native M60 row + native AA/AG/AM rows in real 03_program.bin
    m60 = V10.M60_ROW_LINK - A.PROGRAM_LINK_BASE
    m60v = struct.unpack_from("<15I", prog, m60)
    check("M60 row tag/w1/stock", prog[m60 + 0x34:m60 + 0x38] == b"M60\x00" and m60v[1] == 1 and m60v[6] == 28_000_000 and m60v[7] == 0 and m60v[11] == 0x44 and m60v[12] == 0x45,
          f"w1={m60v[1]} br={m60v[6]} e0={m60v[11]:#x} e1={m60v[12]:#x}")
    native = {
        0x045EEFA0: (50_000_000, 0, 0x40, 0x41),
        0x045EEF64: (100_000_000, 0, 0x3E, 0x3F),
        0x045EEF28: (200_000_000, 1, 0x3C, 0x3D),
    }
    for link, (br, w7, e0, e1) in native.items():
        off = link - A.PROGRAM_LINK_BASE
        v = struct.unpack_from("<15I", prog, off)
        ok = v[6] == br and v[7] == w7 and v[11] == e0 and v[12] == e1
        check(f"native_row_{br // 1_000_000}M", ok, f"tag={prog[off+0x34:off+0x38]!r} br={v[6]} w7={v[7]} e0={v[11]:#x} e1={v[12]:#x}")
    for name, (br, w7, e0, e1) in zip(("M60_PROFILE_50M", "M60_PROFILE_100M", "M60_PROFILE_200M"), ((50_000_000, 0, 0x40, 0x41), (100_000_000, 0, 0x3E, 0x3F), (200_000_000, 1, 0x3C, 0x3D))):
        pass
    check("M60_PROFILES_match_builder", V10.M60_PROFILES == (
        (28_000_000, 0, 0x44, 0x45), (50_000_000, 0, 0x40, 0x41),
        (100_000_000, 0, 0x3E, 0x3F), (200_000_000, 1, 0x3C, 0x3D)), str(V10.M60_PROFILES))

    # 5. RTOS entry prologues
    for nm, rt in (("ACRE_TSK", V10.ACRE_TSK), ("DLY_TSK", V10.DLY_TSK)):
        lk = A.runtime_to_program_link(rt & ~1)
        hw = struct.unpack_from("<H", prog, lk - A.PROGRAM_LINK_BASE)[0]
        check(f"{nm}_prologue", hw == 0xE92D, hex(hw))

    # 6. STATE_VA byte overlap audit
    state_bytes = {
        "S_FHD_MODE_B": V10.S_FHD_MODE_B, "S_SSCAN_IDX_B": V10.S_SSCAN_IDX_B, "S_PEEK_B": V10.S_PEEK_B,
        "S_LUT_TAB_B": V10.S_LUT_TAB_B,
        "S_PK_ORIG_ON": V10.S_PK_ORIG_ON, "S_PK_ORIG_FILM": V10.S_PK_ORIG_FILM,
        "S_PK_ORIG_STR": V10.S_PK_ORIG_STR, "S_PK_ORIG_L2": V10.S_PK_ORIG_L2,
        "S_PK_MB_SAVE": V10.S_PK_MB_SAVE,
        "S_OVL_REC_B": V10.S_OVL_REC_B, "S_VID_MODE_B": V10.S_VID_MODE_B,
        "S_NIGHT_LVL_B": V10.S_NIGHT_LVL_B, "S_AE_MINSS_B": V10.S_AE_MINSS_B, "S_AE_ISO_B": V10.S_AE_ISO_B,
    }
    check("state_bytes_unique", len(set(state_bytes.values())) == len(state_bytes), str(state_bytes))
    check("state_bytes_in_range", all(0 <= v < V10.STATE_BYTES for v in state_bytes.values()), f"STATE_BYTES={V10.STATE_BYTES}")

    # 7. WYSIWYG PNG deliverables
    for fn in ("wysiwyg_v100_video_fhd.png", "wysiwyg_v100_video_sscan.png",
               "wysiwyg_v100_exp_mec.png", "wysiwyg_v100_peek_lut.png", "wysiwyg_v100_peek_sscan.png",
               "wysiwyg_v100_peek_page1.png", "wysiwyg_v100_peek_dual.png", "wysiwyg_v100_peek_dual_off.png", "wysiwyg_v100_peek_stock.png",
               "wysiwyg_v100_peek_page1_initial.png", "wysiwyg_v100_peek_home.png"):
        p = os.path.join(V10.OUT_DIR, fn)
        check(f"png_{fn}", os.path.isfile(p) and os.path.getsize(p) > 5000, str(os.path.getsize(p) if os.path.isfile(p) else 0))

    # 8. Full offline verification suite
    r_ver = subprocess.run([sys.executable, "-u", os.path.join(BASE, "g95-tools/g95_nova_v10_0_zh_verify_r9.py")],
                           cwd=BASE, capture_output=True, text=True)
    tail = (r_ver.stdout or r_ver.stderr).strip().splitlines()[-1] if (r_ver.stdout or r_ver.stderr) else ""
    check("verify_r9_all_gates", r_ver.returncode == 0 and "ALL SHIFT-LEFT GATES PASS" in (r_ver.stdout or ""), tail)
    if r_ver.returncode == 0:
        with open(os.path.join(V10.OUT_DIR, "verify_output.txt"), "w", encoding="utf-8") as fp:
            fp.write(r_ver.stdout or "")

    passed = sum(1 for c in checks if c["pass"])
    total = len(checks)
    report = {
        "date": "2026-12-18",
        "plugin": V10.OUT,
        "sha256": sha,
        "passed": passed,
        "total": total,
        "hardware_test_status": "pending (offline gates + WYSIWYG only; not yet written to SD / not yet tested on camera)",
        "checks": checks,
    }
    os.makedirs(os.path.dirname(OUT_JSON), exist_ok=True)
    with open(OUT_JSON, "w", encoding="utf-8") as fp:
        json.dump(report, fp, indent=2, ensure_ascii=False)
    print(f"\nPREFLIGHT RESULT: {passed}/{total} PASS -> {OUT_JSON}")
    if passed != total:
        sys.exit(1)


if __name__ == "__main__":
    main()
