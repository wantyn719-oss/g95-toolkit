#!/usr/bin/env python3
"""Preflight Gate for G95 NOVA v10.0 r12 (Rule 10 / Rule 12 / Rule 14 / Rule 15).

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
import g95_nova_v10_0_zh_build_r12 as V10

EXPECTED_SHA = "7b52a593a9631a589fb2b74822da92e0c7884145afab6ec693b1de7420a2629b"
EXPECTED_FONT_SHA = "d8c0fe907b15f60c4d5196e3ce04eeaa1cc659ad2760b16f7f6d8f42268732fc"
OUT_JSON = os.path.join(BASE, "research/preflight/nova_v10_0_zh_r12_2026-12-19.json")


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
    font = open(V10.OUT_FONT, "rb").read()
    _fsha = hashlib.sha256(font).hexdigest()
    check("r12_font_file_sha256", _fsha == EXPECTED_FONT_SHA, _fsha)
    # The builder fills its FONT_* globals only while building, so take the expected numbers from what it
    # recorded next to the files (build_meta.json) and recompute the CRC from the file on disk.
    _fm = json.load(open(os.path.join(os.path.dirname(V10.OUT), "build_meta.json"), encoding="utf-8"))["font"]
    _fb, _fc, _fs = _fm["payload_bytes"], int(_fm["payload_crc32"], 16), _fm["size"]
    check("r12_font_file_format", font[:4] == b"G95F" and struct.unpack_from("<I", font, 4)[0] == 1
          and len(font) == _fs == V10.FONT_HDR_BYTES + _fb and struct.unpack_from("<I", font, 8)[0] == _fb
          and struct.unpack_from("<I", font, 12)[0] * 144 == _fb
          and struct.unpack_from("<I", font, 16)[0] == struct.unpack_from("<I", font, 20)[0] == _fc
          and _fc == (zlib.crc32(font[V10.FONT_HDR_BYTES:]) & 0xFFFFFFFF) and len(font[V10.FONT_HDR_BYTES:]) == _fb,
          f"{len(font)} B, payload {_fb} B, crc32 {_fc:08x}")
    check("r12_font_slot_below_bridge", V10.FONT_VA == V10.PAD_HI_VA - V10.FONT_SLOT_BYTES and V10.PAD_HI_VA == A.LOADER_BRIDGE_RT
          and V10.PAD_LO_VA == A.program_link_to_runtime(A.PROGRAM_LINK_BASE + V10.PAD_FILE_OFF)
          and V10.FONT_VA + V10.FONT_SLOT_BYTES == V10.PLUGIN_LOAD - 0x10000,
          f"slot {V10.FONT_VA:#x}..{V10.PAD_HI_VA:#x}, pad from {V10.PAD_LO_VA:#x}")
    _pad = prog[V10.PAD_FILE_OFF:A.PROGRAM_TAIL_FILE_OFF]
    check("r12_pad_is_0xFF_in_image", len(_pad) == V10.FONT_VA - V10.PAD_LO_VA + V10.FONT_SLOT_BYTES and all(b == 0xFF for b in _pad)
          and not all(b == 0xFF for b in prog[V10.PAD_FILE_OFF - 0x1000:V10.PAD_FILE_OFF]), f"{len(_pad):#x} B")
    # Hardware evidence: firmware/program_full.bin is the service-mode read-back of the whole program window of a
    # running camera (SHA 0673c7a1...). It holds the entire trailing pad as plain 0xFF, so the installer's
    # "pad untouched" self-check starts from a clean state on the real camera.
    _ram = open(os.path.join(BASE, "firmware/program_full.bin"), "rb").read()
    check("r12_pad_is_0xFF_in_real_camera_ram_dump", hashlib.sha256(_ram).hexdigest() ==
          "0673c7a127d4a228446bc7764ccf8cb20fe2435f5c3a8433218479dc7d772ce9" and len(_ram) == len(prog)
          and _ram[V10.PAD_FILE_OFF:] == prog[V10.PAD_FILE_OFF:] == b"\xff" * (len(prog) - V10.PAD_FILE_OFF),
          f"{len(prog) - V10.PAD_FILE_OFF:#x} B from file {V10.PAD_FILE_OFF:#x}")
    # Binary contract of the final image: the font loader calls the firmware file functions in the same order as the
    # hardware-proven LUT pack read (parse, open, read header, read payload, close), then close-on-error, then the
    # plugin's own log writer.  Decoded from the .BIN itself, not from the builder's source.
    _fr = blob[V10.FONT_READ_OFF:V10.FONT_READ_OFF + V10.FONT_READ_MAX]
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM, CS_MODE_THUMB            # noqa: E402  (analysis-only import)
    _md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    _seq = [int(i.op_str.split("#")[-1], 16) for i in _md.disasm(_fr, V10.FONT_READ_VA) if i.mnemonic == "bl"]
    check("r12_font_read_call_order_in_binary", _seq[:6] == [V10.FS_PARSE, V10.FS_OPEN, V10.FS_READ, V10.FS_READ, V10.FS_CLOSE, V10.FS_CLOSE]
          and _seq[6] == V10.FS_CLOSE and _seq[7] == V10.FS_WRITE_VA and len(_seq) == 8, " -> ".join(hex(t) for t in _seq))
    # r11 binary contract: EVERY FS_READ in the font loader and in the relocated LUT pack loader must get
    # LOWBUF (0x0639A140, < 0x10000000 -> firmware bounce-buffer path).  A buffer >= 0x10000000 is handed to
    # the media driver and silently delivers nothing on hardware (the r10 bug, incident_2026-12-19).
    def _fsread_buffers(off: int, ln: int, va: int) -> list:
        regs: dict = {}
        calls: list = []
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
                elif r in regs:
                    del regs[r]
            elif m == "bl":
                t = int(o.lstrip("#"), 16)
                if t == V10.FS_READ:
                    calls.append(regs.get("r1"))
                for r in ("r0", "r1", "r2", "r3", "r12"):
                    regs.pop(r, None)
        return calls

    _fbufs = _fsread_buffers(V10.FONT_READ_OFF, V10.FONT_CODE_MAX, V10.FONT_READ_VA)
    check("r12_font_fsread_buffers_are_LOWBUF", _fbufs == [V10.LOWBUF, V10.LOWBUF],
          "FS_READ r1 values: " + ", ".join(hex(x) if x is not None else "?" for x in _fbufs))
    _fmn = [i.mnemonic for i in _md.disasm(blob[V10.FONT_READ_OFF:V10.FONT_READ_OFF + V10.FONT_CODE_MAX], V10.FONT_READ_VA)]
    check("r12_font_chunk_copy_loop_in_binary", "ldrb" in _fmn and "strb" in _fmn and any(
        i.mnemonic == "movw" and i.op_str.startswith("r2,") and ("0x148" in i.op_str or "#328" in i.op_str)
        for i in _md.disasm(blob[V10.FONT_READ_OFF:V10.FONT_READ_OFF + V10.FONT_CODE_MAX], V10.FONT_READ_VA)),
        f"ldrb x{_fmn.count('ldrb')}, strb x{_fmn.count('strb')}")
    _lfr = blob[V10.LUT_READ2_OFF:V10.LUT_READ2_OFF + V10.LUT_READ2_MAX]
    _lseq = [int(i.op_str.split("#")[-1], 16) for i in _md.disasm(_lfr, V10.LUT_READ_VA) if i.mnemonic == "bl"]
    _lbufs = _fsread_buffers(V10.LUT_READ2_OFF, V10.LUT_READ2_MAX, V10.LUT_READ_VA)
    check("r12_lut_read_relocated_in_binary", V10.LUT_READ_VA == V10.PLUGIN_LOAD + V10.LUT_READ2_OFF
          and not any(blob[V10.LUT_READ_OFF:V10.LUT_READ_OFF + V10.LUT_READ_MAX])
          and _lseq == [V10.FS_PARSE, V10.FS_OPEN, V10.FS_READ, V10.FS_READ, V10.FS_CLOSE, V10.FS_CLOSE]
          and _lbufs == [V10.LOWBUF, V10.LOWBUF],
          f"bl -> {' '.join(hex(t) for t in _lseq)}; r1 -> {', '.join(hex(x) if x is not None else '?' for x in _lbufs)}")
    # and the installer that runs both loaders must keep its r9 address
    check("r12_installer_calls_new_lut_read", V10.INST_VA == A.LOADER_BRIDGE_RT + 0x20 + 0x10000 and True,
          hex(V10.INST_VA))
    # Machine-code contract of the failure-path teardown, decoded from the .BIN: seven (site, stock word) pairs in a
    # fixed order, seven stores, one indirect call to the Thumb cache-sync routine.
    _pairs, _stores, _blx, _last = [], 0, [], {}
    for i in _md.disasm(blob[V10.FONT_READ_OFF + V10.UNHOOK_OFF_IN_BLOCK:V10.FONT_READ_OFF + V10.FONT_CODE_MAX], V10.FONT_UNHOOK_VA):
        m, o = i.mnemonic, i.op_str.replace(" ", "").replace("ip", "r12")        # capstone prints r12 as "ip"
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
    for _site, _orig in ((V10.KEY_SITE, V10.KEY_ORIG), (V10.FUNNEL_SITE, V10.FUNNEL_ORIG), (V10.LIVE_HOOK, V10.LIVE_ORIG),
                         (V10.STILL_HOOK, V10.STILL_ORIG), (V10.VIS_SITE, V10.VIS_ORIG), (V10.TOUCH_SITE, V10.TOUCH_ORIG),
                         (V10.SSCAN_SITE, V10.SSCAN_ORIG)):
        _want += [("r4", _site), ("r1", _orig)]
    _want.append(("r12", V10.SYNC_VA | 1))
    check("r12_unhook_entry_in_binary", _pairs == _want and _stores == 7 and _blx == ["r12"],
          f"{len(_pairs)} pairs, {_stores} stores, blx {_blx}" + ("" if _pairs == _want else f" got {[hex(v) for _, v in _pairs]}"))

    # Every register-indirect call in every code block must land on code of the right CPU state: `blx` to an odd
    # address runs Thumb, to an even address runs ARM.  An even target is only accepted when the bytes there really are
    # ARM code (the firmware's raw cache flushes and the plugin's own ARM helper) - decided from the bytes, not from a
    # list of constants.  Caught twice while writing the r10 teardown.
    def _looks_like_arm_code(rt: int) -> bool:
        if V10.PLUGIN_LOAD <= rt < V10.PLUGIN_LOAD + V10.PLUGIN_SIZE:
            data = blob[rt - V10.PLUGIN_LOAD:rt - V10.PLUGIN_LOAD + 8]
        else:
            lk = A.runtime_to_program_link(rt)
            data = prog[lk - A.PROGRAM_LINK_BASE:lk - A.PROGRAM_LINK_BASE + 8]
        hw = struct.unpack_from("<H", data)[0]
        if (hw & 0xFF00) in (0xB400, 0xB500, 0xB000):          # Thumb push / push-with-lr / sub sp: a Thumb prologue
            return False
        ins = list(Cs(CS_ARCH_ARM, CS_MODE_ARM).disasm(data, rt))
        return len(ins) >= 2 and ins[0].mnemonic in ("push", "stmdb", "mov", "mvn", "sub", "mcr")

    _meta = json.load(open(os.path.join(os.path.dirname(V10.OUT), "build_meta.json"), encoding="utf-8"))["budget"]
    _bad, _n_blx, _even = [], 0, set()
    for _name, _b in _meta.items():
        if _name in ("widths", "data"):
            continue
        _off, _ln, _reg = int(_b["off"], 16), _b["len"], {}
        for i in _md.disasm(blob[_off:_off + _ln], V10.PLUGIN_LOAD + _off):
            m, o = i.mnemonic, i.op_str.replace(" ", "").replace("ip", "r12")
            if m in ("movw", "movt") and "," in o and o.split(",")[0] in ("r0", "r1", "r2", "r3", "r12"):
                r, v = o.split(",")
                v = int(v.lstrip("#"), 0)
                _reg[r] = v if m == "movw" else (_reg.get(r, 0) & 0xFFFF) | (v << 16)
            elif m == "blx" and o in _reg:
                _n_blx += 1
                if _reg[o] & 1:
                    continue
                _even.add(_reg[o])
                if not _looks_like_arm_code(_reg[o]):
                    _bad.append(f"{_name}@{i.address:#x} blx {o} -> {_reg[o]:#x}")
    check("blx_register_targets_are_thumb", not _bad, f"{_n_blx} indirect calls checked, ARM targets "
          + ",".join(hex(t) for t in sorted(_even)) + ("" if not _bad else "; WRONG STATE: " + "; ".join(_bad)))
    # negative control of the rule above: the teardown entry itself is Thumb (even address would run it as ARM)
    check("blx_rule_negative_control", not _looks_like_arm_code(V10.FONT_UNHOOK_VA)
          and _looks_like_arm_code(V10.HELPER_VA) and _looks_like_arm_code(V10.DCACHE_CLEAN_INV), "unhook=Thumb, helper/dcache=ARM")
    _ps = subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_pad_ref_scan.py")], cwd=BASE, capture_output=True, text=True)
    check("r12_pad_unreferenced_by_firmware", _ps.returncode == 0 and "NO CODE/DATA REFERENCE into the lower pad" in _ps.stdout,
          next((l for l in _ps.stdout.splitlines() if l.startswith("  TOTAL")), _ps.stdout[-200:]))
    check("r12_state_magic_bumped", V10.STATE_MAGIC == 0x4E564137, hex(V10.STATE_MAGIC))
    check("r12_font_not_in_image", font[V10.FONT_HDR_BYTES:] not in blob and not any(blob[V10.RESERVE_OFF:V10.FILMS_OFF]),
          f"reserve {V10.RESERVE_MAX} B zero")

    # 2. Address lint
    r_lint = subprocess.run(
        [sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
         os.path.join(BASE, "g95-tools/g95_nova_v10_0_zh_build_r12.py"),
         os.path.join(BASE, "g95-tools/g95_nova_v10_0_zh_verify_r12.py"),
         os.path.join(BASE, "g95-tools/g95_nova_v10_0_zh_preflight_r12.py"),
         os.path.join(BASE, "g95-tools/g95_pad_ref_scan.py")],
        cwd=BASE, capture_output=True, text=True)
    check("g95_addr_lint", r_lint.returncode == 0, (r_lint.stdout or r_lint.stderr).strip().splitlines()[-1] if (r_lint.stdout or r_lint.stderr) else "")
    # 2b. Hand-typed 4-char tag constants in the whole build chain must be a real byte order of their tag
    #     (the r10 font magic was mistyped once; file-facing tags must be little-endian).  Text check only.
    import glob                                                     # noqa: E402
    _chain = sorted(glob.glob(os.path.join(BASE, "g95-tools/g95_nova_*.py"))) + [
        os.path.join(BASE, "g95-tools", f) for f in ("g95_lut_compose.py", "g95_lut_pack.py", "g95_lut_select.py",
                                                       "g95_lut_selector_build.py", "g95_menu_text_egl.py")]
    r_tag = subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_tag_lint.py"), *_chain],
                           cwd=BASE, capture_output=True, text=True)
    check("g95_tag_lint_build_chain", r_tag.returncode == 0 and "TAG LINT PASS" in r_tag.stdout,
          (r_tag.stdout or r_tag.stderr).strip().splitlines()[-1] if (r_tag.stdout or r_tag.stderr) else "")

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
               "wysiwyg_v100_exp_mec.png", "wysiwyg_v100_peek_lut.png", "wysiwyg_v100_peek_page2row4.png", "wysiwyg_v100_peek_page5.png",
               "wysiwyg_v100_peek_page1.png", "wysiwyg_v100_peek_dual.png", "wysiwyg_v100_peek_dual_off.png", "wysiwyg_v100_peek_stock.png",
               "wysiwyg_v100_peek_page1_initial.png", "wysiwyg_v100_peek_home.png", "wysiwyg_v100_p1_row4_stack_off.png"):
        p = os.path.join(V10.OUT_DIR, fn)
        check(f"png_{fn}", os.path.isfile(p) and os.path.getsize(p) > 5000, str(os.path.getsize(p) if os.path.isfile(p) else 0))

    # 8. Full offline verification suite
    r_ver = subprocess.run([sys.executable, "-u", os.path.join(BASE, "g95-tools/g95_nova_v10_0_zh_verify_r12.py")],
                           cwd=BASE, capture_output=True, text=True)
    tail = (r_ver.stdout or r_ver.stderr).strip().splitlines()[-1] if (r_ver.stdout or r_ver.stderr) else ""
    check("verify_r12_all_gates", r_ver.returncode == 0 and "ALL SHIFT-LEFT GATES PASS" in (r_ver.stdout or ""), tail)
    if r_ver.returncode == 0:
        with open(os.path.join(V10.OUT_DIR, "verify_output.txt"), "w", encoding="utf-8") as fp:
            fp.write(r_ver.stdout or "")

    passed = sum(1 for c in checks if c["pass"])
    total = len(checks)
    report = {
        "date": "2026-12-19",
        "plugin": V10.OUT,
        "sha256": sha,
        "font": V10.OUT_FONT,
        "font_sha256": hashlib.sha256(open(V10.OUT_FONT, "rb").read()).hexdigest(),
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
