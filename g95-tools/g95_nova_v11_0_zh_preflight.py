#!/usr/bin/env python3
"""Preflight Gate for G95 NOVA v11.0-zh (Rule 10 / Rule 12 / Rule 14 / Rule 15).

Verifies real decoded firmware components (03_program.bin / 05_postboot1.bin / 06_postboot2.bin),
built G95LDR.BIN + G95FONT.BIN binary contracts, all 8 hook sites (incl. 8B FW4K_SITE),
Mode-4 sensor tables (+0x2A=0x0180, dead Row 6, empty LVM 33), Open Gate 3:2 (eng 0x32),
Full-FPS FHD (M60/FHD30/FHD24), LOWBUF FS_READ enforcement, 8-hook teardown, blx CPU-state safety,
address/tag/pad lints, flash-base address audit, WYSIWYG PNGs, and the full Unicorn verify suite.
"""
from __future__ import annotations

import glob
import hashlib
import json
import os
import struct
import subprocess
import sys
import zlib

from capstone import CS_ARCH_ARM, CS_MODE_ARM, CS_MODE_THUMB, Cs

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_nova_v11_0_zh_build as V11                             # noqa: E402

EXPECTED_SHA = "9443c1ebc3a0898a2ffb159821d53a496fb754784efa2208a6f99f8c47c8a293"
EXPECTED_FONT_SHA = "ed545471897fb625672f80d95d844f67a1e3e2e06f92bd998d9c7dd19bec264c"
OUT_JSON = os.path.join(BASE, "research/preflight/nova_v11_0_zh_2026-12-20.json")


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

    V11._sync_vas()
    prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    pb1 = open(os.path.join(BASE, "firmware/decoded/05_postboot1.bin"), "rb").read()
    pb2 = open(os.path.join(BASE, "firmware/decoded/06_postboot2.bin"), "rb").read()
    blob = open(V11.OUT, "rb").read()
    font = open(V11.OUT_FONT, "rb").read()
    meta_doc = json.load(open(os.path.join(os.path.dirname(V11.OUT), "build_meta.json"), encoding="utf-8"))

    def prog_w32(rt: int) -> int:
        lk = A.runtime_to_program_link(rt)
        return struct.unpack_from("<I", prog, lk - A.PROGRAM_LINK_BASE)[0]

    def pb1_w32(rt: int) -> int:
        return struct.unpack_from("<I", pb1, rt - A.POSTBOOT_RT_BASE)[0]

    def pb2_w16(rt: int) -> int:
        return struct.unpack_from("<H", pb2, rt - 0x84C30000)[0]

    # 1. Deliverable integrity
    sha = hashlib.sha256(blob).hexdigest()
    fsha = hashlib.sha256(font).hexdigest()
    check("plugin_sha256", sha == EXPECTED_SHA, sha)
    check("plugin_size_le_128k", len(blob) == V11.PLUGIN_SIZE <= 0x20000, f"{len(blob)} B")
    tmp = bytearray(blob)
    tmp[0x14:0x18] = b"\x00\x00\x00\x00"
    check("g95p_header_crc32", blob[:4] == b"G95P" and struct.unpack_from("<I", blob, 0x14)[0] == (zlib.crc32(tmp) & 0xFFFFFFFF))
    check("font_sha256", fsha == EXPECTED_FONT_SHA, fsha)
    _fm = meta_doc["font"]
    _fb, _fc, _fs = _fm["payload_bytes"], int(_fm["payload_crc32"], 16), _fm["size"]
    check("font_file_format", font[:4] == b"G95F" and struct.unpack_from("<I", font, 4)[0] == 1
          and len(font) == _fs == V11.FONT_HDR_BYTES + _fb and struct.unpack_from("<I", font, 8)[0] == _fb
          and struct.unpack_from("<I", font, 12)[0] * 144 == _fb
          and struct.unpack_from("<I", font, 16)[0] == struct.unpack_from("<I", font, 20)[0] == _fc
          and _fc == (zlib.crc32(font[V11.FONT_HDR_BYTES:]) & 0xFFFFFFFF),
          f"{len(font)} B, {_fb // 144} slots, crc32 {_fc:08x}")
    check("font_slot_below_bridge", V11.FONT_VA == V11.PAD_HI_VA - V11.FONT_SLOT_BYTES
          and V11.PAD_HI_VA == A.LOADER_BRIDGE_RT
          and V11.FONT_VA + _fb <= V11.FONT_TAG_VA < V11.PAD_HI_VA,
          f"{V11.FONT_VA:#x}..{V11.FONT_VA + _fb:#x}")
    _ram = open(os.path.join(BASE, "firmware/program_full.bin"), "rb").read()
    check("pad_is_0xFF_in_real_camera_ram_dump",
          hashlib.sha256(_ram).hexdigest() == "0673c7a127d4a228446bc7764ccf8cb20fe2435f5c3a8433218479dc7d772ce9"
          and _ram[V11.PAD_FILE_OFF:] == prog[V11.PAD_FILE_OFF:] == b"\xff" * (len(prog) - V11.PAD_FILE_OFF))
    check("state_magic_nv11", V11.STATE_MAGIC == int.from_bytes(b"NV11", "little"), hex(V11.STATE_MAGIC))
    check("font_not_in_image_and_reserve_zero", font[V11.FONT_HDR_BYTES:] not in blob
          and not any(blob[V11.RESERVE_OFF:V11.FILMS_OFF]), f"reserve {V11.RESERVE_MAX} B zero")

    # 2. Binary contracts: LOWBUF FS_READ in font & LUT loaders, 8-hook teardown, blx CPU-state check
    _md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)

    def _fsread_buffers(off: int, ln: int, va: int) -> list:
        regs, calls = {}, []
        for i in _md.disasm(blob[off:off + ln], va):
            m, o = i.mnemonic, i.op_str.replace(" ", "").replace("ip", "r12")
            if m == "movw" and "," in o:
                r, v = o.split(",")
                regs[r] = int(v.lstrip("#"), 0)
            elif m == "movt" and "," in o and o.split(",")[0] in regs:
                r, v = o.split(",")
                regs[r] = (regs[r] & 0xFFFF) | (int(v.lstrip("#"), 0) << 16)
            elif m in ("mov", "movs", "mov.w") and "," in o:
                r, v = o.split(",")
                if v in regs:
                    regs[r] = regs[v]
                else:
                    regs.pop(r, None)
            elif m == "bl":
                if int(o.lstrip("#"), 16) == V11.FS_READ:
                    calls.append(regs.get("r1"))
                for r in ("r0", "r1", "r2", "r3", "r12"):
                    regs.pop(r, None)
        return calls

    _fbufs = _fsread_buffers(V11.FONT_READ_OFF, V11.UNHOOK_OFF_IN_BLOCK, V11.FONT_READ_VA)
    _lbufs = _fsread_buffers(V11.LUT_READ_OFF, V11.LUT_READ_MAX, V11.LUT_READ_VA)
    check("font_fsread_buffers_LOWBUF", _fbufs == [V11.LOWBUF, V11.LOWBUF], str([hex(x) for x in _fbufs if x]))
    check("lut_fsread_buffers_LOWBUF", _lbufs == [V11.LOWBUF, V11.LOWBUF], str([hex(x) for x in _lbufs if x]))

    # 8-hook (9 word stores) teardown contract
    _pairs, _stores, _blx, _last = [], 0, [], {}
    for i in _md.disasm(blob[V11.FONT_READ_OFF + V11.UNHOOK_OFF_IN_BLOCK:V11.FONT_READ_OFF + V11.FONT_CODE_MAX], V11.FONT_UNHOOK_VA):
        m, o = i.mnemonic, i.op_str.replace(" ", "").replace("ip", "r12")
        if m in ("movw", "movt") and o.startswith(("r1,", "r4,", "r12,")):
            r, v = o.split(",")
            if m == "movw":
                _last[r] = int(v.lstrip("#"), 0)
            elif r in _last:
                _pairs.append((r, _last[r] | (int(v.lstrip("#"), 0) << 16)))
                del _last[r]
        _stores += m == "str" and o == "r1,[r4]"
        if m == "blx":
            _blx.append(o)
    _want = []
    for _site, _orig in (
        (V11.KEY_SITE, V11.KEY_ORIG), (V11.FUNNEL_SITE, V11.FUNNEL_ORIG), (V11.LIVE_HOOK, V11.LIVE_ORIG),
        (V11.STILL_HOOK, V11.STILL_ORIG), (V11.VIS_SITE, V11.VIS_ORIG), (V11.TOUCH_SITE, V11.TOUCH_ORIG),
        (V11.SSCAN_SITE, V11.SSCAN_ORIG), (V11.FW4K_SITE, V11.FW4K_ORIG0), (V11.FW4K_SITE + 4, V11.FW4K_ORIG1),
    ):
        _want += [("r4", _site), ("r1", _orig)]
    _want.append(("r12", V11.SYNC_VA | 1))
    check("unhook_8_sites_9_words_in_binary", _pairs == _want and _stores == 9 and _blx == ["r12"],
          f"{_stores} stores, blx {_blx}")

    # blx CPU-state check
    def _looks_like_arm_code(rt: int) -> bool:
        if V11.PLUGIN_LOAD <= rt < V11.PLUGIN_LOAD + V11.PLUGIN_SIZE:
            data = blob[rt - V11.PLUGIN_LOAD:rt - V11.PLUGIN_LOAD + 8]
        else:
            lk = A.runtime_to_program_link(rt)
            data = prog[lk - A.PROGRAM_LINK_BASE:lk - A.PROGRAM_LINK_BASE + 8]
        hw = struct.unpack_from("<H", data)[0]
        if (hw & 0xFF00) in (0xB400, 0xB500, 0xB000):
            return False
        ins = list(Cs(CS_ARCH_ARM, CS_MODE_ARM).disasm(data, rt))
        return len(ins) >= 2 and ins[0].mnemonic in ("push", "stmdb", "mov", "mvn", "sub", "mcr")

    _bad, _n_blx = [], 0
    for _name, _b in meta_doc["budget"].items():
        if _name in ("widths", "data"):
            continue
        _off, _ln, _reg = int(_b["off"], 16), _b["len"], {}
        for i in _md.disasm(blob[_off:_off + _ln], V11.PLUGIN_LOAD + _off):
            m, o = i.mnemonic, i.op_str.replace(" ", "").replace("ip", "r12")
            if m in ("movw", "movt") and "," in o and o.split(",")[0] in ("r0", "r1", "r2", "r3", "r12"):
                r, v = o.split(",")
                v = int(v.lstrip("#"), 0)
                _reg[r] = v if m == "movw" else (_reg.get(r, 0) & 0xFFFF) | (v << 16)
            elif m == "blx" and o in _reg:
                _n_blx += 1
                if not (_reg[o] & 1) and not _looks_like_arm_code(_reg[o]):
                    _bad.append(f"{_name}@{i.address:#x} blx {o}->{_reg[o]:#x}")
    check("blx_register_targets_valid_cpu_state", not _bad, f"{_n_blx} indirect calls checked")

    # 3. Lints & Audits
    r_lint = subprocess.run([
        sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
        os.path.join(BASE, "g95-tools/g95_nova_v11_0_zh_build.py"),
        os.path.join(BASE, "g95-tools/g95_nova_v11_0_zh_verify.py"),
        os.path.join(BASE, "g95-tools/g95_nova_v11_0_zh_preflight.py"),
    ], cwd=BASE, capture_output=True, text=True)
    check("g95_addr_lint", r_lint.returncode == 0, (r_lint.stdout or r_lint.stderr).strip().splitlines()[-1])
    _chain = sorted(glob.glob(os.path.join(BASE, "g95-tools/g95_nova_*.py")))
    r_tag = subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_tag_lint.py"), *_chain],
                           cwd=BASE, capture_output=True, text=True)
    check("g95_tag_lint_chain", r_tag.returncode == 0 and "TAG LINT PASS" in r_tag.stdout,
          (r_tag.stdout or r_tag.stderr).strip().splitlines()[-1])
    r_pad = subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_pad_ref_scan.py")],
                           cwd=BASE, capture_output=True, text=True)
    check("g95_pad_ref_scan", r_pad.returncode == 0 and "NO CODE/DATA REFERENCE into the lower pad" in r_pad.stdout)
    r_aud = subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_addr_audit.py")],
                           cwd=BASE, capture_output=True, text=True)
    check("g95_addr_audit_flash_base", r_aud.returncode == 0 and "ADDRESS AUDIT PASS" in r_aud.stdout)

    # 4. All 8 hook sites & v11.0 video/sensor tables in real decoded firmware
    for nm, rt, orig in (
        ("KEY_SITE", V11.KEY_SITE, V11.KEY_ORIG),
        ("LIVE_HOOK", V11.LIVE_HOOK, V11.LIVE_ORIG),
        ("STILL_HOOK", V11.STILL_HOOK, V11.STILL_ORIG),
        ("VIS_SITE", V11.VIS_SITE, V11.VIS_ORIG),
        ("TOUCH_SITE", V11.TOUCH_SITE, V11.TOUCH_ORIG),
        ("SSCAN_SITE", V11.SSCAN_SITE, V11.SSCAN_ORIG),
        ("FW4K_SITE_w0", V11.FW4K_SITE, V11.FW4K_ORIG0),
        ("FW4K_SITE_w1", V11.FW4K_SITE + 4, V11.FW4K_ORIG1),
    ):
        check(f"{nm}_orig_03_program", prog_w32(rt) == orig, hex(prog_w32(rt)))
    check("FUNNEL_SITE_orig_05_postboot1", pb1_w32(V11.FUNNEL_SITE) == V11.FUNNEL_ORIG)
    check("REC_LIMIT_SITE_orig_06_postboot2", pb2_w16(V11.REC_LIMIT_SITE) == V11.REC_LIMIT_ORIG)

    # Mode-4 sensor tables contract
    check("TBL1_TBL21_row1_stock_37", prog_w32(V11.TBL1_ROW1_LVM_VA) == 37 and prog_w32(V11.TBL21_ROW1_LVM_VA) == 37)
    check("LVM33_empty_0xFFFF", prog_w32(V11.LVM33_MODE_VA) == 0xFFFF and prog_w32(V11.LVM33_DRV_VA) == 0xFFFF)
    r6_off = A.runtime_to_program_link(V11.TIMING_ROW6_VA) - A.PROGRAM_LINK_BASE
    check("TIMING_ROW6_dead_9_3996", struct.unpack_from("<3I", prog, r6_off) == (9, 3996, V11.REC_9_3996_CM))
    sub4_off = A.runtime_to_program_link(V11.SUB_4_2997_VA) - A.PROGRAM_LINK_BASE
    check("SUB_4_2997_plus0x2A_is_0x0180", struct.unpack_from("<H", prog, sub4_off + 0x2A)[0] == 0x0180)
    check("RATE11_OFFS_excludes_0x2A", 0x2A not in V11.RATE11_OFFS and len(V11.RATE11_OFFS) == 11)

    # Full-FPS FHD rows (M60 / FHD30 / FHD24) + Open Gate 3:2 encoder entry 0x04503954
    for nm, lk, tag, br0, e0, e1 in (
        ("M60_60p", V11.M60_ROW_LINK, b"M60\x00", 28_000_000, 0x44, 0x45),
        ("FHD30_30p", V11.FHD30_ROW_LINK, b"FHD\x00", 21_000_000, 0x5A, 0x5B),
        ("FHD24_24p", V11.FHD24_ROW_LINK, b"C24\x00", 21_000_000, 0x6B, 0x6B),
    ):
        off = lk - A.PROGRAM_LINK_BASE
        v = struct.unpack_from("<15I", prog, off)
        check(f"row_{nm}_stock", prog[off + 0x34:off + 0x38] == tag and v[1] == 1 and v[6] == br0 and v[11] == e0 and v[12] == e1)
    # 3:2 encoder entry 0x04503954: 3504x2336, 100M, fps_c=6 (23.976p)
    e32_off = 0x04503954 - A.PROGRAM_LINK_BASE
    w32, h32, fps32 = struct.unpack_from("<III", prog, e32_off + 0x20)
    br32 = struct.unpack_from("<I", prog, e32_off + 0x18)[0]
    check("enc_entry_3504x2336_100M", (w32, h32, br32, fps32) == (3504, 2336, 100_000_000, 6), f"{w32}x{h32} {br32 // 1_000_000}M fps_c={fps32}")

    # 5. STATE_VA uniqueness
    check("state_bytes_unique", len(set(V11._STATE_BYTES_V110.values())) == len(V11._STATE_BYTES_V110))
    check("state_bytes_in_range", all(0 <= v < V11.STATE_BYTES for v in V11._STATE_BYTES_V110.values()))

    # 6. Full Unicorn verify suite
    r_ver = subprocess.run([sys.executable, "-u", os.path.join(BASE, "g95-tools/g95_nova_v11_0_zh_verify.py")],
                           cwd=BASE, capture_output=True, text=True)
    tail = (r_ver.stdout or r_ver.stderr).strip().splitlines()[-1] if (r_ver.stdout or r_ver.stderr) else ""
    check("verify_v110_all_gates", r_ver.returncode == 0 and "ALL SHIFT-LEFT GATES PASS" in (r_ver.stdout or ""), tail)
    if r_ver.returncode == 0:
        with open(os.path.join(V11.OUT_DIR, "verify_output.txt"), "w", encoding="utf-8") as fp:
            fp.write(r_ver.stdout or "")

    # 7. WYSIWYG PNG deliverables (9 renders)
    for fn in (
        "wysiwyg_v110_home.png", "wysiwyg_v110_page1_film.png", "wysiwyg_v110_video_fhd200.png",
        "wysiwyg_v110_video_og32.png", "wysiwyg_v110_video_fw4k.png", "wysiwyg_v110_video_sscan.png",
        "wysiwyg_v110_page4_exp.png", "wysiwyg_v110_page5_about.png",
        "wysiwyg_v110_peek_single.png", "wysiwyg_v110_peek_dual.png",
    ):
        p = os.path.join(V11.OUT_DIR, fn)
        check(f"png_{fn}", os.path.isfile(p) and os.path.getsize(p) > 5000,
              str(os.path.getsize(p) if os.path.isfile(p) else 0))

    passed = sum(1 for c in checks if c["pass"])
    total = len(checks)
    report = {
        "date": "2026-12-20",
        "version": "NOVA v11.0-zh",
        "plugin": V11.OUT,
        "sha256": sha,
        "font": V11.OUT_FONT,
        "font_sha256": fsha,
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
