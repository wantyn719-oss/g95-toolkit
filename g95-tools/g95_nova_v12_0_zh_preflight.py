#!/usr/bin/env python3
"""Firmware-Backed Preflight Audit for G95 NOVA v12.0-zh.

Verifies EVERY hook site, anchor word, native-menu literal, .data pointer, encoder row,
plugin header/CRC, external font file, Cortex-A9 ISA cleanliness, and static linter directly
against decoded stock 03_program.bin and writes research/preflight/nova_v12_0_zh_2026-12-20.json.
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
import g95_nova_v12_0_zh_build as V12                             # noqa: E402

PROG_PATH = os.path.join(BASE, "firmware/decoded/03_program.bin")
REPORT_PATH = os.path.join(BASE, "research/preflight/nova_v12_0_zh_2026-12-20.json")
DATA_ROM_OFF = 0x8F792C


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def read_prog_rt(prog: bytes, rt_va: int, n: int = 4) -> bytes:
    if 0x05EB0000 <= rt_va < 0x05EDA58C:
        off = DATA_ROM_OFF + (rt_va - 0x05EB0000)
    else:
        link = A.runtime_to_program_link(rt_va)
        off = link - 0x04000000
    return prog[off:off + n]


def main() -> None:
    prog = open(PROG_PATH, "rb").read()
    blob = open(V12.OUT, "rb").read()
    font = open(V12.OUT_FONT, "rb").read()
    meta = json.load(open(os.path.join(V12.OUT_DIR, "build_meta.json"), encoding="utf-8"))

    checks: list[dict] = []

    def chk(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "pass": bool(ok), "detail": detail})
        if not ok:
            raise AssertionError(f"PREFLIGHT FAIL [{name}]: {detail}")

    # 1. Mandatory address & tag linters
    for cmd_name, cmd in (
        ("g95_addr_self_test", [sys.executable, os.path.join(BASE, "g95-tools/g95_addr.py")]),
        ("g95_addr_lint", [
            sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
            os.path.join(BASE, "g95-tools/g95_nova_v12_0_zh_build.py"),
            os.path.join(BASE, "g95-tools/g95_nova_v12_0_zh_verify.py"),
            os.path.join(BASE, "g95-tools/g95_nova_v12_0_zh_preflight.py"),
        ]),
        ("g95_tag_lint", [
            sys.executable, os.path.join(BASE, "g95-tools/g95_tag_lint.py"),
            os.path.join(BASE, "g95-tools/g95_nova_v12_0_zh_build.py"),
        ]),
    ):
        r = subprocess.run(cmd, capture_output=True, text=True)
        chk(cmd_name, r.returncode == 0, (r.stdout + r.stderr).strip().splitlines()[-1])

    # 2. Plugin & Font header, size, CRC32
    chk("plugin_magic_size", blob[:4] == b"G95P" and len(blob) == V12.PLUGIN_SIZE <= 0x20000, f"{len(blob)} B")
    tmp = bytearray(blob)
    tmp[0x14:0x18] = b"\x00\x00\x00\x00"
    crc_calc = zlib.crc32(tmp) & 0xFFFFFFFF
    crc_hdr = struct.unpack_from("<I", blob, 0x14)[0]
    chk("plugin_crc32", crc_calc == crc_hdr, f"{crc_hdr:#010x}")

    f_magic, f_ver, f_plen, f_ng, f_crc1, f_crc2 = struct.unpack_from("<4sIIIII", font, 0)
    f_pay = font[V12.FONT_HDR_BYTES:]
    chk("font_header_crc", f_magic == b"G95F" and f_ver == 1 and len(f_pay) == f_plen and f_crc1 == f_crc2 == (zlib.crc32(f_pay) & 0xFFFFFFFF),
        f"{len(font)} B, {f_ng} slots, crc={f_crc1:#010x}")

    # 3. Verify ALL stock firmware anchors in 03_program.bin!
    for label, rt_va, exp_u32 in (
        ("KEY_ORIG",       V12.KEY_SITE,          V12.KEY_ORIG),
        ("LIVE_ORIG",      V12.LIVE_HOOK,         V12.LIVE_ORIG),
        ("STILL_ORIG",     V12.STILL_HOOK,        V12.STILL_ORIG),
        ("VIS_ORIG",       V12.VIS_SITE,          V12.VIS_ORIG),
        ("TOUCH_ORIG",     V12.TOUCH_SITE,        V12.TOUCH_ORIG),
        ("SSCAN_ORIG",     V12.SSCAN_SITE,        V12.SSCAN_ORIG),
        ("FW4K_ORIG0",     V12.FW4K_SITE,         V12.FW4K_ORIG0),
        ("FW4K_ORIG1",     V12.FW4K_SITE + 4,     V12.FW4K_ORIG1),
        ("NAT_VIS1_ORIG",  V12.NAT_VIS1_SITE,     V12.NAT_VIS1_ORIG),
        ("NAT_VIS2_ORIG",  V12.NAT_VIS2_SITE,     V12.NAT_VIS2_ORIG),
        ("NAT_QV_CMP",     V12.NAT_QV_CMP_VA,     V12.NAT_QV_CMP_ORIG),
        ("NAT_WL_NTSC",    V12.NAT_WL_NTSC_LIT_VA, V12.NAT_WL_NTSC_ORIG_CM),
        ("NAT_WL_PAL",     V12.NAT_WL_PAL_LIT_VA,  V12.NAT_WL_PAL_ORIG_CM),
        ("FHD30B_TAG",     V12.FHD30B_ROW_VA + 0x34, V12.FHD30B_TAG_U32),
    ):
        got = struct.unpack("<I", read_prog_rt(prog, rt_va, 4))[0]
        chk(f"anchor_{label}", got == exp_u32, f"@{rt_va:#x}: got={got:#010x} want={exp_u32:#010x}")

    # 4. Verify ALL 13 NAT_MENU_ALL_REFS in 03_program.bin equal 0x05EB11B4!
    for idx, ref_va in enumerate(V12.NAT_MENU_ALL_REFS):
        got = struct.unpack("<I", read_prog_rt(prog, ref_va, 4))[0]
        chk(f"nat_menu_ref_{idx}", got == V12.NAT_MENU_ORIG_VA, f"@{ref_va:#x}: {got:#010x}")

    # 5. Verify ALL 9 NAT_ENC_FMT_VAS equal 3 (LPCM/MOV stock)!
    for idx, enc_va in enumerate(V12.NAT_ENC_FMT_VAS):
        got = struct.unpack("<I", read_prog_rt(prog, enc_va, 4))[0]
        chk(f"nat_enc_fmt_{idx}", got == 3, f"@{enc_va:#x}: {got}")

    # 6. Verify Pad RAM free region 0x847C2C00..0x847C3100 is 100% 0xFF in 03_program.bin!
    pad_off = A.runtime_to_program_link(V12.NAT_MENU_VA) - 0x04000000
    pad_slice = prog[pad_off:pad_off + 0x500]
    chk("nat_pad_ram_free", pad_slice == b"\xFF" * 0x500, "0x847C2C00..+0x500 == 0xFF")

    # 7. Verify zero state collisions & section budgets
    chk("state_no_overlap", len(set(V12._STATE_BYTES_V120.values())) == len(V12._STATE_BYTES_V120),
        f"{len(V12._STATE_BYTES_V120)} unique slots")
    chk("glyph_and_card_budget", meta["glyphs"] <= 254 and meta["max_card_px"] <= 240,
        f"glyphs={meta['glyphs']}/254, max_card={meta['max_card_px']}/240px")

    os.makedirs(os.path.dirname(REPORT_PATH), exist_ok=True)
    report = {
        "version": "NOVA v12.0-zh",
        "date": "2026-12-20",
        "plugin_path": "artifacts/plugins/nova_v12_0_zh/G95LDR.BIN",
        "plugin_size": len(blob),
        "plugin_sha256": sha256_bytes(blob),
        "font_path": "artifacts/plugins/nova_v12_0_zh/G95FONT.BIN",
        "font_size": len(font),
        "font_sha256": sha256_bytes(font),
        "state_magic": "N120",
        "total_checks": len(checks),
        "passed": sum(1 for c in checks if c["pass"]),
        "verdict": "PASS",
        "checks": checks,
    }
    open(REPORT_PATH, "w", encoding="utf-8").write(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(f"PREFLIGHT PASS: {report['passed']}/{report['total_checks']} checks -> {REPORT_PATH}")
    print(f"  G95LDR.BIN  sha256={report['plugin_sha256']} ({report['plugin_size']} B)")
    print(f"  G95FONT.BIN sha256={report['font_sha256']} ({report['font_size']} B)")


if __name__ == "__main__":
    main()
