#!/usr/bin/env python3
"""Full Shift-Left Audit + Real-Firmware Unicorn Verification + WYSIWYG PNG Gate for G95 NOVA v10.0 r12.
r11 adds the hardware-faithful FS_READ buffer-address model (high-VA buffers deliver nothing) and the
Gate Q (r10 reproduces the camera G95FONT.LOG byte-for-byte / r11 loads) and Gate L (A:\\G95LUTS.BIN)."""
from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
import sys
import zlib

from capstone import CS_ARCH_ARM, CS_MODE_THUMB, Cs
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
    UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8,
    UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11, UC_ARM_REG_SP,
)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_lut_compose as COMP                                    # noqa: E402
import g95_lut_select as LSEL                                     # noqa: E402
import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v3_zh_build as V3                                 # noqa: E402
import g95_nova_v5_0_zh_sim as V50S                               # noqa: E402
import g95_nova_v6_0_zh_build as V60                              # noqa: E402
import g95_nova_v10_0_zh_build_r12 as V10                         # noqa: E402
import g95_nova_v10_0_zh_build_r10 as V10R                        # noqa: E402  (locked r10, reproduced in Gate Q/L)
import g95_nova_v10_0_zh_build_r9 as V9                           # noqa: E402  (locked r9, for the differential audit)
import g95_pad_ref_scan as PADS                                  # noqa: E402

STOP_PC = 0x847F8000
FB_A = 0x19D5C800
FB_B = 0x19A5C800
SURF_REC = 0x07F9F760
LUT_SEC_VA = 0x07556000
TCB_MOCK = 0x0623D000
TIMING_MOCK = 0x06240000

SCRATCH_DIR = os.path.join(BASE, "artifacts/plugins/nova_v10_0_zh_r12")
# locked r9 deliverable (AGENTS rule 13 snapshot): the reference for every "unchanged" assertion below
R9_DIR = os.path.join(BASE, "archive/snapshots/2026-12-18_52d9426e_nova_v10_0_zh")
R9_SHA = "52d9426ecba3deff601dbece10186afeb168bf7d9a6d276f315bef3e5d598137"
R10_SNAPSHOT = os.path.join(BASE, "archive/snapshots/2026-12-19_5f4644c5_nova_v10_0_r10/G95LDR.BIN")
R10_SHA = "5f4644c55051c626af3b88ffa45015d3fc6f4ad90aba102ed57e3a903f81ee7d"
FONT_PATH = "A:\\G95FONT.BIN"
FONTLOG_PATH = "A:\\G95FONT.LOG"
FONT_FILE = b""                                     # the real G95FONT.BIN bytes; set in main()
_MISSING = object()

ALLOWED_EXT_THUMB_BRANCHES = {
    V10.LUT_ORIG_RT, V10.FUNNEL_CONT, V10.KEY_TARGET, V10.TOUCH_TARGET,
    V10.SSCAN_TARGET, V10.FS_OPEN, V10.FS_CLOSE, V10.FS_READ, V10.FS_WRITE,
    V10.FS_PARSE, V10.FS_FLUSH, V10.EGL_WAIT_CLIENT,
}


def decode_thumb_bl(site_va: int, word: int) -> int:
    h1, h2 = word & 0xFFFF, (word >> 16) & 0xFFFF
    assert (h1 & 0xF800) == 0xF000 and (h2 & 0xD000) == 0xD000, f"Not BL: {word:#x}"
    s = (h1 >> 10) & 1
    j1, j2 = (h2 >> 13) & 1, (h2 >> 11) & 1
    i1, i2 = ~(j1 ^ s) & 1, ~(j2 ^ s) & 1
    imm = (s << 24) | (i1 << 23) | (i2 << 22) | ((h1 & 0x3FF) << 12) | ((h2 & 0x7FF) << 1)
    if s:
        imm -= 1 << 25
    return site_va + 4 + imm


def fr_code_len() -> int:
    """length of the r10 font loader code (the rest of its block is zero padding + two path strings)"""
    meta = json.load(open(os.path.join(os.path.dirname(V10.OUT), "build_meta.json"), encoding="utf-8"))
    return meta["budget"]["font_read_v110"]["len"]


def plugin_internal(tgt: int) -> bool:
    """target inside plugin code: the original window or the r10 font loader block"""
    if V10.PLUGIN_LOAD + 0x20 <= tgt < V10.PLUGIN_LOAD + V10.WIDTH_OFF:
        return True
    if V10.PLUGIN_LOAD + V10.LUT_READ2_OFF <= tgt < V10.PLUGIN_LOAD + V10.LUT_READ2_OFF + V10.LUT_READ2_MAX:
        return True
    return V10.FONT_READ_VA <= tgt < V10.FONT_READ_VA + fr_code_len()


def audit_binary_isa(blob: bytes) -> int:
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    bad_br = []
    bad_div = []
    n_ins = 0
    for lo, hi in ((0x20, V10.WIDTH_OFF), (V10.FONT_READ_OFF, V10.FONT_READ_OFF + fr_code_len()),
                   (V10.LUT_READ2_OFF, V10.LUT_READ2_OFF + V10.LUT_READ2_MAX)):
        for ins in md.disasm(blob[lo:hi], V10.PLUGIN_LOAD + lo):
            n_ins += 1
            # Skip PATHS data table
            if V10.PATH_LOG_VA <= ins.address < V10.PATH_LOG_VA + V10.PATHS_MAX:
                continue
            if ins.mnemonic in ("udiv", "sdiv"):
                bad_div.append((hex(ins.address), ins.mnemonic, ins.op_str))
            if ins.mnemonic in ("bl", "b.w") and ins.op_str.startswith("#"):
                tgt = int(ins.op_str[1:], 16)
                if not plugin_internal(tgt):
                    if tgt not in ALLOWED_EXT_THUMB_BRANCHES:
                        bad_br.append((hex(ins.address), ins.mnemonic, hex(tgt)))
    assert not bad_br, f"FORBIDDEN external Thumb branch: {bad_br}"
    assert not bad_div, f"FORBIDDEN Cortex-A9-unsafe DIV: {bad_div}"
    return n_ins


def audit_r9_equivalence(blob: bytes) -> dict:
    """Rule 15.2 / 15.3 binary contract audit against the LOCKED r9 image.
    Every block that r10 did not intend to change must be the r9 code, instruction for instruction, except
      (a) STATE_MAGIC 'NVA6' -> 'NVA7'      (b) FONT_VA: in-image block -> lower-pad slot
    installer / key stub / font loader carry intended new code and are covered by the behaviour gates.
    Data (header fields, paths, widths, strings, film tables) is compared byte for byte."""
    r9 = open(os.path.join(R9_DIR, "G95LDR.BIN"), "rb").read()
    assert hashlib.sha256(r9).hexdigest() == R9_SHA, "locked r9 image changed"
    mb = json.load(open(os.path.join(os.path.dirname(V10.OUT), "build_meta.json"), encoding="utf-8"))["budget"]
    m9 = json.load(open(os.path.join(R9_DIR, "build_meta.json"), encoding="utf-8"))["budget"]
    assert set(mb) == (set(m9) - {"font"}) | {"font_read_v110"}, sorted(set(mb) ^ set(m9))
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    changed = {"installer_v100", "key_stub_v100", "font_read_v110", "draw_v100"}    # r12: unified LUT-tab Peek
    moved = {"lut_read"}
    raw = {"widths", "data"}
    n_magic = n_font = n_blocks = 0
    font_users = []
    for name, b in mb.items():
        off, ln = int(b["off"], 16), b["len"]
        if name == "font_read_v110":
            assert off == int(m9["font"]["off"], 16) and ln <= V10.FONT_CODE_MAX, "loader must sit where the font block was"
            continue                                   # new block: behaviour-gated
        if name in moved:
            # r11: the chunked LUT pack loader moved into the reserve; the old 0xF0 slot must be zero
            assert off == V10.LUT_READ2_OFF and ln <= V10.LUT_READ2_MAX, "lut_read not at its r11 reserve slot"
            assert not any(blob[int(m9[name]["off"], 16):int(m9[name]["off"], 16) + m9[name]["max"]]), "old lut_read slot not zero"
            continue
        if name in changed:
            assert off == int(m9[name]["off"], 16), f"{name}: r10 moved a block"
            continue                                   # intended new code: same place, behaviour-gated
        assert (off, ln) == (int(m9[name]["off"], 16), m9[name]["len"]), f"{name}: r10 moved/resized a block"
        if name in raw:
            assert blob[off:off + ln] == r9[off:off + ln], f"{name}: data block differs from r9"
            continue
        a = list(md.disasm(r9[off:off + ln], V10.PLUGIN_LOAD + off))
        c = list(md.disasm(blob[off:off + ln], V10.PLUGIN_LOAD + off))
        assert len(a) == len(c) and sum(i.size for i in a) == ln and sum(i.size for i in c) == ln, f"{name}: decode"
        i = 0
        while i < len(a):
            ia, ic = a[i], c[i]
            same = (ia.mnemonic, ia.op_str) == (ic.mnemonic, ic.op_str)
            if not same and ia.mnemonic == ic.mnemonic == "movw" and ia.op_str.endswith("#0x4136") \
                    and ic.op_str == ia.op_str[:-6] + "0x4137":
                n_magic += 1                                   # (a) STATE_MAGIC
            elif not same and i + 1 < len(a) and ia.mnemonic == "movw" and a[i + 1].mnemonic == "movt" \
                    and ia.op_str.endswith("#0x5ef0") and a[i + 1].op_str.endswith("#0x847d") \
                    and ic.mnemonic == "movw" and ic.op_str == ia.op_str[:-6] + "0x7000" \
                    and c[i + 1].mnemonic == "movt" and c[i + 1].op_str == a[i + 1].op_str[:-6] + "0x847b":
                reg = ia.op_str.split(",")[0]
                assert a[i + 1].op_str.startswith(reg + ",") and c[i + 1].op_str.startswith(reg + ","), (name, "font pair")
                n_font += 1                                   # (b) FONT_VA
                if name not in font_users:
                    font_users.append(name)
                i += 2
                continue
            else:
                assert same, f"{name}: unexpected code change @{ia.address:#x}: {ia.mnemonic} {ia.op_str} -> {ic.mnemonic} {ic.op_str}"
            i += 1
        n_blocks += 1
    assert n_magic >= 2 and n_font >= 1, (n_magic, n_font)
    assert blob[:0x14] == r9[:0x14], "G95P header fields changed"
    assert blob[V10.WIDTH_OFF:V10.FONT_READ_OFF] == r9[V10.WIDTH_OFF:V10.FONT_READ_OFF], "widths/data changed"
    assert blob[V10.FILMS_OFF:V10.PLUGIN_SIZE] == r9[V10.FILMS_OFF:], "film tables changed"
    assert len(blob) == len(r9) == V10.PLUGIN_SIZE
    assert not any(blob[V10.RESERVE_OFF:V10.FILMS_OFF]), "r10 reserve is not zero"
    assert FONT_FILE[V10.FONT_HDR_BYTES:] not in blob, "font payload still inside the plugin image"
    return {"blocks": n_blocks, "magic_refs": n_magic, "font_refs": n_font, "font_users": font_users}


def sync_font_consts() -> None:
    """r10: the builder fills the FONT_* globals only while building; take them from its build_meta.json so the
    checks below describe the files that were actually produced, not in-memory defaults."""
    m = json.load(open(os.path.join(os.path.dirname(V10.OUT), "build_meta.json"), encoding="utf-8"))["font"]
    V10.FONT_BYTES, V10.FONT_CRC32 = m["payload_bytes"], int(m["payload_crc32"], 16)
    V10.FONT_NGLYPHS, V10.FONT_FILE_BYTES = m["payload_bytes"] // 144, m["size"]      # r12: slot count = payload/144
    assert m["va"] == hex(V10.FONT_VA) and m["slot_bytes"] == V10.FONT_SLOT_BYTES
    assert V10.FONT_VA + V10.FONT_BYTES <= V10.FONT_TAG_VA < V10.PAD_HI_VA


class HwFS(V50S.StreamVirtualFS):
    """StreamVirtualFS + the G95 firmware FS_READ buffer-address rule (link 0x04167DC2, probe18/19):
    a buffer in [0x10000000, 0xC0000000) or >= 0xD0000000 takes the 'media driver' path, which on the real
    camera returns success with the full count but delivers NO bytes.  Buffers < 0x10000000 (and the
    0xC0000000..0xD0000000 cached alias) are copied synchronously (bounce buffer path)."""

    def install(self, mu) -> None:
        self.pos = {}
        for fn in (V50S.B.FS_PARSE, V50S.B.FS_OPEN, V50S.B.FS_READ, V50S.B.FS_WRITE, V50S.B.FS_CLOSE, V50S.B.FS_FLUSH):
            mu.mem_write(fn, bytes([0x70, 0x47]))

        def hook(uc, addr: int, size: int, ud) -> None:
            if addr == V50S.B.FS_PARSE:
                p_va = uc.reg_read(V50S.C.UC_ARM_REG_R0)
                raw = bytes(uc.mem_read(p_va, 32)).split(b"\x00")[0].decode("ascii")
                tok = 0x100 + len(self.parsed)
                self.parsed[tok] = raw
                uc.mem_write(uc.reg_read(V50S.C.UC_ARM_REG_R1), struct.pack("<I", tok))
                uc.mem_write(uc.reg_read(V50S.C.UC_ARM_REG_R2), struct.pack("<I", len(raw)))
                uc.reg_write(V50S.C.UC_ARM_REG_R0, 0)
            elif addr == V50S.B.FS_OPEN:
                tok = uc.reg_read(V50S.C.UC_ARM_REG_R0)
                fd_ptr = uc.reg_read(V50S.C.UC_ARM_REG_R1)
                mode = uc.reg_read(V50S.C.UC_ARM_REG_R3)
                path = self.parsed[tok]
                if mode == 2 and path not in self.files:
                    uc.reg_write(V50S.C.UC_ARM_REG_R0, 0xFFFFFFFF)
                    return
                fd = self.next_fd
                self.next_fd += 1
                self.fds[fd] = (path, mode)
                self.pos[fd] = 0
                if mode == 1:
                    self.files[path] = b""
                uc.mem_write(fd_ptr, struct.pack("<I", fd))
                uc.reg_write(V50S.C.UC_ARM_REG_R0, 0)
            elif addr == V50S.B.FS_READ:
                fd = uc.reg_read(V50S.C.UC_ARM_REG_R0)
                buf = uc.reg_read(V50S.C.UC_ARM_REG_R1)
                ln = uc.reg_read(V50S.C.UC_ARM_REG_R2)
                out_n = uc.reg_read(V50S.C.UC_ARM_REG_R3)
                path, _ = self.fds[fd]
                p = self.pos[fd]
                full = self.files.get(path, b"")
                if p + ln > len(full):
                    uc.reg_write(V50S.C.UC_ARM_REG_R0, 0x80000001)
                    return
                data = full[p:p + ln]
                self.pos[fd] = p + len(data)
                if (buf < 0x10000000) or (0xC0000000 <= buf < 0xD0000000):
                    uc.mem_write(buf, data)               # bounce-buffer path: synchronous CPU copy
                # else: media-driver path -> success + count, NO bytes delivered (hardware behaviour)
                uc.mem_write(out_n, struct.pack("<I", len(data)))
                uc.reg_write(V50S.C.UC_ARM_REG_R0, 0)
            elif addr == V50S.B.FS_WRITE:
                fd = uc.reg_read(V50S.C.UC_ARM_REG_R0)
                buf = uc.reg_read(V50S.C.UC_ARM_REG_R1)
                ln = uc.reg_read(V50S.C.UC_ARM_REG_R2)
                out_n = uc.reg_read(V50S.C.UC_ARM_REG_R3)
                path, _ = self.fds[fd]
                self.files[path] = self.files.get(path, b"") + bytes(uc.mem_read(buf, ln))
                uc.mem_write(out_n, struct.pack("<I", ln))
                uc.reg_write(V50S.C.UC_ARM_REG_R0, 0)
            elif addr in (V50S.B.FS_CLOSE, V50S.B.FS_FLUSH):
                uc.reg_write(V50S.C.UC_ARM_REG_R0, 0)

        for fn in (V50S.B.FS_PARSE, V50S.B.FS_OPEN, V50S.B.FS_READ, V50S.B.FS_WRITE, V50S.B.FS_CLOSE, V50S.B.FS_FLUSH):
            mu.hook_add(V50S.U.UC_HOOK_CODE, hook, begin=fn, end=fn + 1)


def make_sim(blob: bytes, prog: bytes, hwfs: bool = False):
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    for base, size in (
        (0x03EA0000, 0x00010000),
        (0x03EB0000, 0x00010000),
        (0x04000000, 0x00100000),
        (0x05EC0000, 0x00020000),
        (0x06000000, 0x00400000),
        (0x07550000, 0x00010000),
        (0x07F80000, 0x00080000),
        (0x19A00000, 0x00800000),
        (A.PROGRAM_RT_BASE, 0x00B00000),
        (0x84C30000, 0x00010000),
    ):
        uc.mem_map(base, size)
    # Copy exact real 03_program.bin bytes for patched sites, tables, and SSCAN_TARGET + __aeabi_uldivmod
    for link, n in (
        (0x045EE730, 0x3C),                                       # Q23 row
        (V10.M60_ROW_LINK, 0x3C),                                 # M60 row
        (0x041B59E2, 2),                                          # CAP_ASP_SITE
        (0x041B5A64, 2),                                          # CAP_WIN_SITE
        (0x04360B80, 2),                                          # ENC_RES_SITE
        (0x0450313C, 0x40),                                       # C4K_TBL1_VA
        (0x04504F24, 0x40),                                       # C4K_TBL2_VA
        (0x04216950, 0x20),                                       # 0x0421695c shared pop epilogue
        (0x04216EA0, 0x420),                                      # 0x04216ea4, 0x04216ece, 0x04216f92 + lit pool
        (0x04326000, 0x1000),                                     # __aeabi_uldivmod (0x04326794) + tail helpers
    ):
        uc.mem_write(A.program_link_to_runtime(link), prog[link - 0x04000000:link - 0x04000000 + n])
    # r10: mirror the real boot state of the lower pad - the program image's 0xFF bytes as loaded
    uc.mem_write(V10.PAD_LO_VA, prog[V10.PAD_FILE_OFF:A.PROGRAM_TAIL_FILE_OFF])
    uc.mem_write(V10.PLUGIN_LOAD, blob)
    # Ensure stock hook words & postboot2 sites are present
    uc.mem_write(V10.KEY_SITE, struct.pack("<I", V10.KEY_ORIG))
    uc.mem_write(V10.FUNNEL_SITE, struct.pack("<I", V10.FUNNEL_ORIG))
    uc.mem_write(V10.LIVE_HOOK, struct.pack("<I", V10.LIVE_ORIG))
    uc.mem_write(V10.STILL_HOOK, struct.pack("<I", V10.STILL_ORIG))
    uc.mem_write(V10.VIS_SITE, struct.pack("<I", V10.VIS_ORIG))
    uc.mem_write(V10.TOUCH_SITE, struct.pack("<I", V10.TOUCH_ORIG))
    uc.mem_write(V10.SSCAN_SITE, struct.pack("<I", V10.SSCAN_ORIG))
    uc.mem_write(V10.REC_LIMIT_SITE, struct.pack("<H", V10.REC_LIMIT_ORIG))
    uc.mem_write(V60.BR_CLAMP_SITE, struct.pack("<H", V60.BR_CLAMP_ORIG))

    uc.mem_write(V10.AE_ENTRY_VA, struct.pack("<HHHHI", 0x0600, 0x0100, 0x0500, 0x0000, V10.AE_SELF_PTR))
    uc.mem_write(V10.AE_FLASH1_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0100))
    uc.mem_write(V10.AE_FLASH2_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0300))
    uc.mem_write(V10.MTX_STATE_VA, struct.pack("<I", 2))
    uc.mem_write(V10.MENU_ON_VA, struct.pack("<I", 0))
    uc.mem_write(V10.CAMINFO_NVRAM_VA, struct.pack("<III", 428, 14286, 17))
    uc.mem_write(V10.REC_STATE_VA, struct.pack("<I", 0))
    uc.mem_write(V10.CAM_MODE_VA, struct.pack("<I", 1))
    uc.mem_write(V10.CAP_REC_VA, bytes([0x12, 1, 1, 0]))
    uc.mem_write(V10.SCREEN_CTX + 0x2C, struct.pack("<I", SURF_REC))
    uc.mem_write(SURF_REC, struct.pack("<IIHHHHII", 0, 0x097AA200, 1024, 768, 4096, 1, FB_A, FB_B))
    uc.mem_write(V10.DCACHE_CLEAN, struct.pack("<I", 0xE12FFF1E))
    uc.mem_write(V10.DCACHE_CLEAN_INV, struct.pack("<I", 0xE12FFF1E))

    vfs = HwFS() if hwfs else V50S.StreamVirtualFS()
    vfs.install(uc)
    if FONT_FILE:
        vfs.files[FONT_PATH] = FONT_FILE                  # r10: G95FONT.BIN on the virtual SD card
    meta = {
        "dly_calls": 0, "stop_after_dly": 1, "card_present": 1,
        "ks_w0": 0, "ks_w1": 0, "ks_w2": 0, "ks_w3": 0,
        "sw30": 0x00000100,
        "bank1_dial": 0, "dial0": 0, "dial1": 0, "dial2": 0,
        "mirror": 0,
        "lut_orig_calls": 0,
    }

    def hook(u: Uc, addr: int, size: int, _ud) -> None:
        if addr in (V10.DCACHE_CLEAN, V10.DCACHE_CLEAN_INV):
            return
        if addr == V10.HELPER_VA:
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == V10.KEY_TARGET:
            u.mem_write(V10.KEY_STATE, struct.pack("<IIII", meta["ks_w0"], meta["ks_w1"], meta["ks_w2"], meta["ks_w3"]))
            b1 = meta["bank1_dial"]
            u.mem_write(V10.KEY_STATE + 0x10, struct.pack("<IIII", b1, b1, b1, b1))
            u.mem_write(V10.KEY_STATE + 0x30, struct.pack("<I", meta["sw30"]))
            u.mem_write(V10.KEY_STATE + 0x3C, struct.pack("<Bbbbbbb", 0x0D, meta["dial0"], 0, meta["dial1"], meta["dial2"], 1, 2))
            # r9: emulate real FCE4 writing raw button words into the shared mailbox @0x03EA9210
            u.mem_write(V10.KEY_MIRROR_VA, struct.pack("<I", meta["mirror"]))
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == V10.TOUCH_TARGET:
            u.reg_write(UC_ARM_REG_R0, 1)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == V10.LUT_ORIG_RT:
            meta["lut_orig_calls"] += 1
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr in (V10.EGL_WAIT_CLIENT, V10.LOCK13_ACQ, V10.LOCK13_REL, V10.VIS_APPLY):
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == (V10.CARD_PRESENT_FN & ~1):
            u.reg_write(UC_ARM_REG_R0, meta["card_present"])
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == (V10.ACRE_TSK & ~1):
            u.mem_write(V10.TASK_PTR_ARR, struct.pack("<I", TCB_MOCK))
            u.mem_write(TCB_MOCK, struct.pack("<I", V10.THRD_MAGIC))
            u.mem_write(TCB_MOCK + 0xD8, struct.pack("<I", V10.BG_TASK_VA | 1))
            u.reg_write(UC_ARM_REG_R0, 1)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == (V10.DLY_TSK & ~1):
            meta["dly_calls"] += 1
            u.reg_write(UC_ARM_REG_PC, STOP_PC if meta["dly_calls"] >= meta["stop_after_dly"] else u.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, hook)
    return uc, vfs, meta


def run_fn(uc: Uc, va: int, r0: int = 0, r1: int = 0, r4: int = 0, r5: int = 0, max_ins: int = 30_000_000) -> int:
    uc.reg_write(UC_ARM_REG_SP, 0x847F7000)
    uc.reg_write(UC_ARM_REG_R0, r0 & 0xFFFFFFFF)
    uc.reg_write(UC_ARM_REG_R1, r1 & 0xFFFFFFFF)
    uc.reg_write(UC_ARM_REG_R4, r4 & 0xFFFFFFFF)
    uc.reg_write(UC_ARM_REG_R5, r5 & 0xFFFFFFFF)
    uc.reg_write(UC_ARM_REG_LR, STOP_PC | 1)
    uc.emu_start(va | 1, STOP_PC, count=max_ins)
    return uc.reg_read(UC_ARM_REG_R0)


def press_key(uc: Uc, meta: dict, bit: int) -> None:
    meta["ks_w0"], meta["ks_w1"], meta["ks_w2"], meta["ks_w3"] = bit, bit, 0, 0
    run_fn(uc, V10.KEY_STUB_VA)
    meta["ks_w0"], meta["ks_w1"], meta["ks_w2"], meta["ks_w3"] = 0, 0, 0, bit
    run_fn(uc, V10.KEY_STUB_VA)
    meta["ks_w3"] = 0


def save_fb_png(raw: bytes, out_path: str, backdrop: bool = False) -> None:
    """Save 864x480 slice of 1024x768 OSD (LE memory [A, B, G, R] = 0xRRGGBBAA) as RGBA PNG."""
    w, h, stride = V10.VIEW_W, V10.VIEW_H, 4096
    rows = bytearray()
    for y in range(h):
        rows.append(0)
        off = y * stride
        # Optional synthetic live-view gradient + grid behind transparent OSD pixels
        by = (y * 180) // h
        for x in range(w):
            a, b, g, r = raw[off + x * 4:off + x * 4 + 4]
            if backdrop and a < 255:
                # Warm sunset-to-teal sample scene to make 85% live-view transparency obvious
                br = 45 + (x * 165) // w
                bg = 85 + (140 - by // 2)
                bb = 150 - (x * 75) // w + by // 4
                if (x % 96 == 0) or (y % 96 == 0):
                    br, bg, bb = min(br + 28, 255), min(bg + 28, 255), min(bb + 28, 255)
                ia = 255 - a
                r = (r * a + br * ia) // 255
                g = (g * a + bg * ia) // 255
                b = (b * a + bb * ia) // 255
                a = 255
            rows.extend((r, g, b, a))

    def chunk(tag: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(rows), 6)) + chunk(b"IEND", b"")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "wb") as fp:
        fp.write(png)


def main() -> None:
    print("=== G95 NOVA v10.0 FULL SHIFT-LEFT & WYSIWYG VERIFICATION GATE ===")
    V10._sync_vas()
    global FONT_FILE
    sync_font_consts()

    # ---- Gate 1: Address lint + Header/CRC + Binary ISA + real 03_program.bin bytes ----
    subprocess.run([
        sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
        os.path.join(BASE, "g95-tools/g95_nova_v10_0_zh_build_r10.py"),
        os.path.join(BASE, "g95-tools/g95_nova_v10_0_zh_verify_r10.py"),
    ], check=True)
    # Rule 15: STATE_VA byte-level overlap audit (v10.0-r9)
    state_bytes = {
        "S_FHD_MODE_B": V10.S_FHD_MODE_B, "S_SSCAN_IDX_B": V10.S_SSCAN_IDX_B, "S_PEEK_B": V10.S_PEEK_B,
        "S_LUT_TAB_B": V10.S_LUT_TAB_B,
        "S_PK_ORIG_ON": V10.S_PK_ORIG_ON, "S_PK_ORIG_FILM": V10.S_PK_ORIG_FILM,
        "S_PK_ORIG_STR": V10.S_PK_ORIG_STR, "S_PK_ORIG_L2": V10.S_PK_ORIG_L2,
        "S_PK_MB_SAVE": V10.S_PK_MB_SAVE,
        "S_OVL_REC_B": V10.S_OVL_REC_B, "S_VID_MODE_B": V10.S_VID_MODE_B,
        "S_NIGHT_LVL_B": V10.S_NIGHT_LVL_B, "S_AE_MINSS_B": V10.S_AE_MINSS_B, "S_AE_ISO_B": V10.S_AE_ISO_B,
    }
    assert len(set(state_bytes.values())) == len(state_bytes), f"STATE_VA byte overlap: {state_bytes}"
    assert all(0 <= v < V10.STATE_BYTES for v in state_bytes.values()), state_bytes
    blob = open(V10.OUT, "rb").read()
    prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    assert len(blob) == V10.PLUGIN_SIZE <= 0x20000
    assert blob[:4] == b"G95P"
    tmp = bytearray(blob)
    tmp[0x14:0x18] = b"\x00\x00\x00\x00"
    assert struct.unpack_from("<I", blob, 0x14)[0] == (zlib.crc32(tmp) & 0xFFFFFFFF)
    audit_binary_isa(blob)

    def p_u32(link: int) -> int:
        return struct.unpack_from("<I", prog, link - 0x04000000)[0]

    assert p_u32(V10.SSCAN_SITE_LINK) == V10.SSCAN_ORIG, hex(p_u32(V10.SSCAN_SITE_LINK))
    assert decode_thumb_bl(V10.SSCAN_SITE_LINK, V10.SSCAN_ORIG) == V10.SSCAN_TARGET_LINK
    assert p_u32(V10.M60_ROW_LINK + 0x04) == 1                    # w1=1 consumer MP4+AAC
    assert p_u32(V10.M60_ROW_LINK + 0x18) == 28_000_000
    assert p_u32(V10.M60_ROW_LINK + 0x1C) == 0
    assert p_u32(V10.M60_ROW_LINK + 0x2C) == 0x44
    assert p_u32(V10.M60_ROW_LINK + 0x30) == 0x45
    assert p_u32(V10.M60_ROW_LINK + 0x34) == V10.M60_TAG_U32
    # r9 provenance: real FCE4 writes raw keys to shared mailbox 0x03EA9210 (literal @0x04270200, str @0x04270070/80/136)
    assert V10.KEY_MAILBOX_VA == 0x03EA9000 and V10.KEY_MIRROR_VA == 0x03EA9210
    assert p_u32(0x04270200) == V10.KEY_MAILBOX_VA
    assert prog[0x04270070 - 0x04000000:0x04270074 - 0x04000000] == bytes.fromhex("c2f80802")
    assert prog[0x04270080 - 0x04000000:0x04270084 - 0x04000000] == bytes.fromhex("c2f81002")
    # Binary contract audit (Rule 15.2): stub must embed the 0x03EA9210 movw/movt pair at least twice
    # (snapshot before KEY_TARGET + restore after), and one state mailbox slot in STATE_VA.
    _md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    _stub = blob[V10.KEY_STUB_OFF:V10.KEY_STUB_OFF + V10.KEY_STUB_MAX]
    _ins = list(_md.disasm(_stub, V10.KEY_STUB_VA))
    assert sum(1 for i in _ins if i.mnemonic == "movw" and i.op_str.endswith("#0x9210")) >= 2, "stub missing r9 mirror movw"
    assert sum(1 for i in _ins if i.mnemonic == "movt" and i.op_str.endswith("#0x3ea")) >= 2, "stub missing r9 mirror movt"
    assert V10.STATE_VA + V10.S_PK_MB_SAVE + 4 <= V10.GUARD_VA
    # ---- r10 contract: external font in the unused lower half of the image's 0xFF pad ----
    assert V10.PAD_HI_VA == A.LOADER_BRIDGE_RT and V10.FONT_VA == V10.PAD_HI_VA - V10.FONT_SLOT_BYTES
    assert V10.PAD_LO_VA == A.program_link_to_runtime(A.PROGRAM_LINK_BASE + V10.PAD_FILE_OFF)
    assert V10.FONT_VA + V10.FONT_SLOT_BYTES == V10.PLUGIN_LOAD - 0x10000 and V10.PAD_LO_VA < V10.FONT_VA
    assert V10.FONT_TAG_VA >= V10.FONT_VA + V10.FONT_BYTES and V10.FONT_TAG_VA + 0x10 <= V10.PAD_HI_VA
    assert all(b == 0xFF for b in prog[V10.PAD_FILE_OFF:A.PROGRAM_TAIL_FILE_OFF]), "pad is not 0xFF in the image"
    assert not all(b == 0xFF for b in prog[V10.PAD_FILE_OFF - 0x1000:V10.PAD_FILE_OFF]), "pad start not exact"
    assert PADS.pad_start(prog) == V10.PAD_FILE_OFF
    assert V10.STATE_MAGIC == 0x4E564137
    _scan = subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_pad_ref_scan.py")],
                           capture_output=True, text=True)
    assert _scan.returncode == 0 and "NO CODE/DATA REFERENCE into the lower pad" in _scan.stdout, _scan.stdout[-600:]
    # the SD font file = 32 B header + the byte-exact font of the locked r9 image
    FONT_FILE = open(V10.OUT_FONT, "rb").read()
    assert len(FONT_FILE) == V10.FONT_HDR_BYTES + V10.FONT_BYTES == V10.FONT_FILE_BYTES
    _hdr = struct.unpack_from("<4sIIIII", FONT_FILE, 0)
    assert _hdr == (b"G95F", 1, V10.FONT_BYTES, V10.FONT_NGLYPHS, V10.FONT_CRC32, V10.FONT_CRC32), _hdr
    assert zlib.crc32(FONT_FILE[V10.FONT_HDR_BYTES:]) & 0xFFFFFFFF == V10.FONT_CRC32
    # r12: the last glyph slot (id 254 = 'j') must be inside the payload (r10/r11 cut it off)
    _lastg = FONT_FILE[V10.FONT_HDR_BYTES + 254 * 144: V10.FONT_HDR_BYTES + 255 * 144]
    assert V10.FONT_BYTES == 255 * 144 and any(_lastg), "last glyph slot missing/empty (font truncated before id 254)"
    _r9img = open(os.path.join(R9_DIR, "G95LDR.BIN"), "rb").read()
    assert FONT_FILE[V10.FONT_HDR_BYTES:] == _r9img[V9.FONT_OFF:V9.FONT_OFF + V10.FONT_BYTES], "font differs from the locked r9 font"
    _eq = audit_r9_equivalence(blob)
    print("[PASS] Gate 1: Address lint + Header/CRC + Binary ISA (0 DIV) + real 03_program.bin bytes + r9 mailbox contract")
    print(f"[PASS] Gate 1b (r10): pad unreferenced by any firmware code; {len(FONT_FILE)} B G95FONT.BIN == locked r9 font; "
          f"{_eq['blocks']} blocks identical to r9 except {_eq['magic_refs']}x state magic + "
          f"{_eq['font_refs']}x font address (in {_eq['font_users']})")

    # ---- Gate 2: Cold/Warm Installer + Byte-Exact ID_LUT + 7 Hooks ----
    uc, vfs, meta = make_sim(blob, prog)
    run_fn(uc, V10.INST_VA)
    # r10: the font was read from the virtual SD card straight into the lower-pad slot and tagged
    assert bytes(uc.mem_read(V10.FONT_VA, V10.FONT_BYTES)) == FONT_FILE[V10.FONT_HDR_BYTES:], "font not loaded"
    assert struct.unpack("<II", uc.mem_read(V10.FONT_TAG_VA, 8)) == (V10.FONT_TAG_MAGIC, V10.FONT_CRC32)
    assert bytes(uc.mem_read(V10.PAD_LO_VA, V10.FONT_VA - V10.PAD_LO_VA)) == b"\xff" * (V10.FONT_VA - V10.PAD_LO_VA)
    _rest = bytes(uc.mem_read(V10.FONT_VA + V10.FONT_BYTES, V10.PAD_HI_VA - V10.FONT_VA - V10.FONT_BYTES))
    _pre = V10.FONT_TAG_VA - (V10.FONT_VA + V10.FONT_BYTES)
    _post = V10.PAD_HI_VA - (V10.FONT_TAG_VA + 8)
    assert _rest[:_pre] == b"\xff" * _pre and _rest[len(_rest) - _post:] == b"\xff" * _post, "slot touched outside font+tag"
    assert FONTLOG_PATH not in vfs.files, "diagnostic written on a good load"
    assert FONT_PATH in vfs.parsed.values()
    expected_id = LSEL.pack_logical(COMP.identity())
    got_id = bytes(uc.mem_read(V10.ID_LUT_VA, V10.TABLE_BYTES))
    assert got_id == expected_id, "Runtime-generated ID_LUT_VA does not match pack_logical(identity())!"
    assert uc.mem_read(V10.STATE_VA + V10.S_FHD_MODE_B, 4) == b"\x00\x00\x00\x00"
    sscan_word = struct.unpack("<I", uc.mem_read(V10.SSCAN_SITE, 4))[0]
    assert decode_thumb_bl(V10.SSCAN_SITE, sscan_word) == V10.SSCAN_HOOK_VA
    touch_word = struct.unpack("<I", uc.mem_read(V10.TOUCH_SITE, 4))[0]
    assert decode_thumb_bl(V10.TOUCH_SITE, touch_word) == V10.TOUCH_HOOK_VA
    key_word = struct.unpack("<I", uc.mem_read(V10.KEY_SITE, 4))[0]
    assert decode_thumb_bl(V10.KEY_SITE, key_word) == V10.KEY_STUB_VA
    # Warm reload clears S_PEEK_B and preserves hooks
    uc.mem_write(V10.STATE_VA + V10.S_PEEK_B, b"\x01")
    run_fn(uc, V10.INST_VA)
    assert uc.mem_read(V10.STATE_VA + V10.S_PEEK_B, 1) == b"\x00"
    assert struct.unpack("<I", uc.mem_read(V10.SSCAN_SITE, 4))[0] == sscan_word
    print("[PASS] Gate 2: Installer cold/warm + byte-exact ID_LUT (2916 B) + all 7 hooks verified")

    # ---- Gate 2b (r10): fail-closed font matrix - a bad font must leave the camera 100% stock ----
    _SITES = ((V10.KEY_SITE, V10.KEY_ORIG), (V10.FUNNEL_SITE, V10.FUNNEL_ORIG),
              (V10.LIVE_HOOK, V10.LIVE_ORIG), (V10.STILL_HOOK, V10.STILL_ORIG),
              (V10.VIS_SITE, V10.VIS_ORIG), (V10.TOUCH_SITE, V10.TOUCH_ORIG), (V10.SSCAN_SITE, V10.SSCAN_ORIG))

    def fresh(font=_MISSING, pad_patch=None, arm=None):
        u2, v2, m2 = make_sim(blob, prog)
        if font is _MISSING:
            v2.files.pop(FONT_PATH, None)
        else:
            v2.files[FONT_PATH] = font
        if pad_patch is not None:
            u2.mem_write(pad_patch[0], struct.pack("<I", pad_patch[1]))
        if arm is not None:                                     # hooks an older plugin left armed + its state
            for site, word in arm.items():
                u2.mem_write(site, struct.pack("<I", word))
            u2.mem_write(V10.STATE_VA + V2.S_MAGIC, struct.pack("<I", 0x4E564136))
        n0 = len(v2.parsed)
        # Run the REAL installer exactly as the camera does. (Without this line every case below passed `stock()`
        # trivially, because nothing had run at all - caught by the diagnostic record being absent.)
        run_fn(u2, V10.INST_VA)
        return u2, v2, n0

    def stock(u2):
        for site, orig in _SITES:
            assert struct.unpack("<I", u2.mem_read(site, 4))[0] == orig, f"hook installed despite font failure @{site:#x}"
        assert struct.unpack("<I", u2.mem_read(V10.STATE_VA + V2.S_MAGIC, 4))[0] != V10.STATE_MAGIC, "state initialised"

    def rec(v2, reason, addr=None, word=None):
        raw = v2.files[FONTLOG_PATH]
        assert len(raw) == 32, len(raw)
        magic, rs, a, w, p_lo, p_below, tag, z = struct.unpack("<4sIIIIIII", raw)
        assert (magic, rs) == (b"FNTE", reason), (magic, rs, hex(a), hex(w))
        if addr is not None:
            assert a == addr, (hex(a), hex(addr))
        if word is not None:                                   # None = "any value" (e.g. the computed CRC of a corrupt file)
            assert w == word, (hex(w), hex(word))
        return a, w

    good = FONT_FILE
    # 1 missing file
    u2, v2, _ = fresh(); stock(u2); rec(v2, 2)
    # 2 truncated payload (FS_READ past EOF)
    u2, v2, _ = fresh(good[:-100]); stock(u2); rec(v2, 4)
    # 3 one flipped payload byte -> CRC mismatch; the log carries the computed CRC
    bad = bytearray(good); bad[V10.FONT_HDR_BYTES + 5000] ^= 0x5A
    u2, v2, _ = fresh(bytes(bad)); stock(u2); _a, _w = rec(v2, 5, V10.FONT_CRC32); assert _w not in (V10.FONT_CRC32, 0)
    # 4/5/6 wrong magic / version / glyph count
    for pos, val in ((0, b"G95X"), (4, 2), (12, V10.FONT_NGLYPHS - 1)):
        bad = bytearray(good)
        bad[pos:pos + 4] = val if isinstance(val, bytes) else struct.pack("<I", val)
        u2, v2, _ = fresh(bytes(bad)); stock(u2); rec(v2, 3)
    # 7 lower pad is NOT the untouched image pad at its very start: refused before any SD access
    u2, v2, n0 = fresh(good, (V10.PAD_LO_VA, 0x12345678)); stock(u2)
    rec(v2, 1, V10.PAD_LO_VA, 0x12345678); assert FONT_PATH not in list(v2.parsed.values())[n0:]
    # 8 ... and right below the slot
    u2, v2, n0 = fresh(good, (V10.FONT_VA - 4, 0x00000001)); stock(u2)
    rec(v2, 1, V10.FONT_VA - 4, 1); assert FONT_PATH not in list(v2.parsed.values())[n0:]
    # 9 a refused load is retried: clean pad + file present -> the next run installs normally
    u2.mem_write(V10.PAD_LO_VA, b"\xff" * (V10.FONT_VA - V10.PAD_LO_VA)); v2.files[FONT_PATH] = good
    run_fn(u2, V10.INST_VA)
    assert decode_thumb_bl(V10.KEY_SITE, struct.unpack("<I", u2.mem_read(V10.KEY_SITE, 4))[0]) == V10.KEY_STUB_VA
    assert bytes(u2.mem_read(V10.FONT_VA, V10.FONT_BYTES)) == good[V10.FONT_HDR_BYTES:]
    assert struct.unpack("<I", u2.mem_read(V10.STATE_VA + V2.S_MAGIC, 4))[0] == V10.STATE_MAGIC
    # 10 stale r9 state ('NVA6', nothing in the font slot): the warm-swap-without-battery-pull case must go COLD
    u2, v2, _ = fresh(); v2.files[FONT_PATH] = good
    u2.mem_write(V10.STATE_VA + V2.S_MAGIC, struct.pack("<I", 0x4E564136))
    u2.mem_write(V10.STATE_VA + V2.S_LUT_ON, struct.pack("<I", 1))
    u2.mem_write(V10.KEY_SITE, struct.pack("<I", V10.KEY_ORIG))
    run_fn(u2, V10.INST_VA)
    assert struct.unpack("<I", u2.mem_read(V10.STATE_VA + V2.S_MAGIC, 4))[0] == V10.STATE_MAGIC
    assert struct.unpack("<I", u2.mem_read(V10.STATE_VA + V2.S_LUT_ON, 4))[0] == 0      # cold defaults, no cfg file
    assert bytes(u2.mem_read(V10.FONT_VA, V10.FONT_BYTES)) == good[V10.FONT_HDR_BYTES:]
    assert decode_thumb_bl(V10.KEY_SITE, struct.unpack("<I", u2.mem_read(V10.KEY_SITE, 4))[0]) == V10.KEY_STUB_VA
    # 11 warm re-run never re-reads the font (only the state log is written)
    n_parsed = len(vfs.parsed); run_fn(uc, V10.INST_VA)
    assert len(vfs.parsed) == n_parsed + 1 and FONT_PATH not in list(vfs.parsed.values())[n_parsed:]
    assert bytes(uc.mem_read(V10.FONT_VA, V10.FONT_BYTES)) == good[V10.FONT_HDR_BYTES:]
    # 12 font_read is AAPCS-clean: r4-r11 preserved, r0 = 1
    uc3, vfs3, _ = make_sim(blob, prog)
    _regs = (UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8,
             UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11)
    for k, rg in enumerate(_regs):
        uc3.reg_write(rg, 0x11110000 + k)
    uc3.reg_write(UC_ARM_REG_SP, 0x847F7000); uc3.reg_write(UC_ARM_REG_LR, STOP_PC | 1)
    uc3.emu_start(V10.FONT_READ_VA | 1, STOP_PC, count=50_000_000)
    assert uc3.reg_read(UC_ARM_REG_R0) == 1
    assert [uc3.reg_read(rg) for rg in _regs] == [0x11110000 + k for k in range(8)]
    assert uc3.reg_read(UC_ARM_REG_SP) == 0x847F7000
    # 13 warm swap WITHOUT a power cycle and NO font file: the older plugin's hooks are still armed (same block
    #    addresses as r10) and its 'NVA6' state is in RAM.  The refused cold run must take every hook down and
    #    broadcast the cache sync (the SMP ICIALLUIS/BPIALLIS helper), and must not touch the old state.
    _armed = {site: struct.unpack("<I", uc.mem_read(site, 4))[0] for site, _ in _SITES}
    assert all(w != o for (s, o), w in zip(_SITES, _armed.values())), "reference sim has no armed hooks to copy"
    u2, v2, _ = make_sim(blob, prog)
    v2.files.pop(FONT_PATH, None)
    for site, word in _armed.items():
        u2.mem_write(site, struct.pack("<I", word))
    u2.mem_write(V10.STATE_VA + V2.S_MAGIC, struct.pack("<I", 0x4E564136))
    u2.mem_write(V10.STATE_VA + V2.S_LUT_ON, struct.pack("<I", 1))
    _sync = [0]
    u2.hook_add(UC_HOOK_CODE, lambda u_, a_, s_, d_: _sync.__setitem__(0, _sync[0] + 1), begin=V10.HELPER_VA, end=V10.HELPER_VA + 1)
    n0 = len(v2.parsed)
    run_fn(u2, V10.INST_VA)
    stock(u2)
    rec(v2, 2)
    assert _sync[0] == 1, f"cache sync broadcast {_sync[0]}x after taking the hooks down (want exactly 1)"
    assert struct.unpack("<I", u2.mem_read(V10.STATE_VA + V2.S_MAGIC, 4))[0] == 0x4E564136, "old plugin state modified"
    assert struct.unpack("<I", u2.mem_read(V10.STATE_VA + V2.S_LUT_ON, 4))[0] == 1, "old plugin state modified"
    assert bytes(u2.mem_read(V10.FONT_VA, 64)) == b"\xff" * 64, "font slot written without a verified font"
    # ...and the same armed hooks WITH the font file: normal cold install over them (no teardown in between)
    u2.mem_write(V10.PAD_LO_VA, b"\xff" * (V10.FONT_VA - V10.PAD_LO_VA)); v2.files[FONT_PATH] = good
    _sync[0] = 0
    run_fn(u2, V10.INST_VA)
    assert all(struct.unpack("<I", u2.mem_read(site, 4))[0] == w for site, w in _armed.items()), "hooks not re-armed"
    assert struct.unpack("<I", u2.mem_read(V10.STATE_VA + V2.S_MAGIC, 4))[0] == V10.STATE_MAGIC
    assert bytes(u2.mem_read(V10.FONT_VA, V10.FONT_BYTES)) == good[V10.FONT_HDR_BYTES:]
    assert _sync[0] == 1, "install path must broadcast the sync exactly once"
    print("[PASS] Gate 2b (r10): font fail-closed matrix (missing/short/CRC/header x3/pad x2 -> nothing installed, "
          "reason logged; retry OK; r9 warm swap goes cold; armed hooks taken down on failure; warm run skips the "
          "read; AAPCS clean)")

    # ---- Gate Q (r11): hardware-faithful FS_READ model ----
    # The camera log of the failed r10 boot (F:/G95FONT.LOG, 32 B, sha 23ad28a5...) must be reproduced BYTE FOR
    # BYTE by the r10 image under the address rule; the r11 image must load the font with the same model.
    _CAMLOG = bytes.fromhex("464e54450500000015cfacf0474b9067" + "ffffffff" * 3 + "00000000")
    r10_img = open(R10_SNAPSHOT, "rb").read()
    assert hashlib.sha256(r10_img).hexdigest() == R10_SHA
    uq, vq, _mq = make_sim(r10_img, prog, hwfs=True)
    vq.files[FONT_PATH] = open(os.path.join(os.path.dirname(R10_SNAPSHOT), "G95FONT.BIN"), "rb").read()
    run_fn(uq, V10R.INST_VA)
    for site, orig in _SITES:
        assert struct.unpack("<I", uq.mem_read(site, 4))[0] == orig, f"r10 under hardware FS model installed a hook @{site:#x}"
    assert vq.files.get(FONTLOG_PATH) == _CAMLOG, vq.files.get(FONTLOG_PATH, b"").hex()
    assert struct.unpack("<I", uq.mem_read(V10.STATE_VA + V2.S_MAGIC, 4))[0] != V10.STATE_MAGIC
    assert bytes(uq.mem_read(V10.FONT_VA, 64)) == b"\xff" * 64
    u11, v11, _m11 = make_sim(blob, prog, hwfs=True)
    run_fn(u11, V10.INST_VA)
    assert bytes(u11.mem_read(V10.FONT_VA, V10.FONT_BYTES)) == FONT_FILE[V10.FONT_HDR_BYTES:]
    assert struct.unpack("<II", u11.mem_read(V10.FONT_TAG_VA, 8)) == (V10.FONT_TAG_MAGIC, V10.FONT_CRC32)
    assert decode_thumb_bl(V10.KEY_SITE, struct.unpack("<I", u11.mem_read(V10.KEY_SITE, 4))[0]) == V10.KEY_STUB_VA
    assert struct.unpack("<I", u11.mem_read(V10.STATE_VA + V2.S_MAGIC, 4))[0] == V10.STATE_MAGIC
    assert FONTLOG_PATH not in v11.files
    print("[PASS] Gate Q (r11): hardware FS model reproduces the camera G95FONT.LOG byte-for-byte on r10 (no hooks); "
          "r11 loads the font, arms hooks, writes no diagnostic")

    # ---- Gate L (r11): external LUT pack (A:\\G95LUTS.BIN) under the hardware FS model ----
    _pk_path = os.path.join(SCRATCH_DIR, "_gate_l_pack.bin")
    V50S.PACK.write_pack(_pk_path, V50S.PACK.default_slots())
    _pk = bytearray(open(_pk_path, "rb").read())
    assert len(_pk) >= 64 + 24 * 2916, len(_pk)                  # 64 B header + 69,984 B tables + JSON manifest tail
    _SENT = 0x11223344
    _pk[0x10] = 5                                           # custom flag byte 0
    struct.pack_into("<I", _pk, 64, _SENT)                  # sentinel in table 0, dword 0
    _packb = bytes(_pk)
    os.remove(_pk_path)
    # film_flags address decoded from the final .BIN (the lut loader loads it into r7 via movw/movt)
    film_flags_va = None
    _lo = None
    for i in Cs(CS_ARCH_ARM, CS_MODE_THUMB).disasm(blob[V10.LUT_READ2_OFF:V10.LUT_READ2_OFF + V10.LUT_READ2_MAX], V10.LUT_READ_VA):
        if i.mnemonic == "movw" and i.op_str.startswith("r7,"):
            _lo = int(i.op_str.split("#")[1], 16)
        elif i.mnemonic == "movt" and i.op_str.startswith("r7,") and _lo is not None:
            film_flags_va = _lo | (int(i.op_str.split("#")[1], 16) << 16)
            break
    assert film_flags_va is not None and V10.DATA_VA <= film_flags_va < V10.DATA_VA + V10.DATA_MAX, hex(film_flags_va or 0)
    ul, vl, _ml = make_sim(blob, prog, hwfs=True)
    vl.files["A:\\G95LUTS.BIN"] = _packb
    rc = run_fn(ul, V10.LUT_READ_VA)
    assert rc == 1, rc
    assert struct.unpack("<I", ul.mem_read(V10.FILMS_VA, 4))[0] == _SENT, "r11 did not deliver the pack tables"
    assert ul.mem_read(film_flags_va, 1)[0] == 5, "r11 did not copy the pack flags"
    assert ul.mem_read(V10.STATE_VA + V10.S_EXT_LUTS_B, 1)[0] == 1
    # r10's old straight read reports success (count matches) but never delivers the tables -> latent bug shown
    ul0, vl0, _ml0 = make_sim(r10_img, prog, hwfs=True)
    vl0.files["A:\\G95LUTS.BIN"] = _packb
    rc0 = run_fn(ul0, V10R.LUT_READ_VA)
    assert rc0 == 1 and struct.unpack("<I", ul0.mem_read(V10.FILMS_VA, 4))[0] != _SENT, "r10 must NOT deliver under the hardware model"
    assert ul0.mem_read(V10.STATE_VA + V10.S_EXT_LUTS_B, 1)[0] == 1   # ...and still claims loaded (why it went unnoticed)
    # missing pack -> clean fallback (r0=0, no flag, tables untouched)
    ul2, vl2, _ml2 = make_sim(blob, prog, hwfs=True)
    rc2 = run_fn(ul2, V10.LUT_READ_VA)
    assert rc2 == 0 and ul2.mem_read(V10.STATE_VA + V10.S_EXT_LUTS_B, 1)[0] == 0
    assert struct.unpack("<I", ul2.mem_read(V10.FILMS_VA, 4))[0] != _SENT
    print("[PASS] Gate L (r11): A:\\G95LUTS.BIN chunked load under the hardware FS model (r11 delivers sentinel + flags; "
          "r10 silently delivers nothing; missing pack falls back cleanly)")

    # ---- Gate 3: vid_apply_v100 (M60 FHD 28/50/100/200M + C4K + REC guard) ----
    for mode, (br, w7, e0, e1) in enumerate(V10.M60_PROFILES):
        uc.mem_write(V10.STATE_VA + V10.S_FHD_MODE_B, bytes([mode]))
        run_fn(uc, V10.VID_APPLY_VA)
        row = struct.unpack("<15I", uc.mem_read(V10.M60_ROW_VA, 0x3C))
        assert row[1] == 1, f"mode {mode}: w1 changed from 1 to {row[1]}"
        assert (row[6], row[7], row[11], row[12]) == (br, w7, e0, e1), f"mode {mode}: got {(row[6], row[7], row[11], row[12])}"
    # Restore stock 0
    uc.mem_write(V10.STATE_VA + V10.S_FHD_MODE_B, b"\x00")
    run_fn(uc, V10.VID_APPLY_VA)
    # Recording guard refusal (REC_STATE_VA = 1)
    uc.mem_write(V10.REC_STATE_VA, struct.pack("<I", 1))
    uc.mem_write(V10.STATE_VA + V10.S_FHD_MODE_B, b"\x03")
    run_fn(uc, V10.VID_APPLY_VA)
    assert struct.unpack("<I", uc.mem_read(V10.M60_ROW_VA + 0x18, 4))[0] == 28_000_000
    # C4K + FHD 100M coexistence & restore
    uc.mem_write(V10.REC_STATE_VA, struct.pack("<I", 0))
    uc.mem_write(V10.STATE_VA + V10.S_VID_MODE_B, b"\x02")
    uc.mem_write(V10.STATE_VA + V10.S_FHD_MODE_B, b"\x02")
    run_fn(uc, V10.VID_APPLY_VA)
    assert struct.unpack("<I", uc.mem_read(V10.C4K_TBL1_VA + 0x18, 4))[0] == 6
    assert struct.unpack("<I", uc.mem_read(V10.C4K_TBL1_VA + 0x3C, 4))[0] == 1001
    assert struct.unpack("<I", uc.mem_read(V10.C4K_TBL2_VA + 0x18, 4))[0] == 6
    assert struct.unpack("<I", uc.mem_read(V10.C4K_TBL2_VA + 0x3C, 4))[0] == 1001
    assert struct.unpack("<I", uc.mem_read(V10.M60_ROW_VA + 0x18, 4))[0] == 100_000_000
    uc.mem_write(V10.STATE_VA + V10.S_VID_MODE_B, b"\x00")
    uc.mem_write(V10.STATE_VA + V10.S_FHD_MODE_B, b"\x00")
    run_fn(uc, V10.VID_APPLY_VA)
    assert struct.unpack("<I", uc.mem_read(V10.C4K_TBL1_VA + 0x18, 4))[0] == 5
    assert struct.unpack("<I", uc.mem_read(V10.M60_ROW_VA + 0x18, 4))[0] == 28_000_000
    print("[PASS] Gate 3: vid_apply_v100 M60 28/50/100/200M (w1=1 preserved) + C4K + REC guard PASS")

    # ---- Gate 4: bg_task_v100 true REC_STATE_VA != 0 SD guard ----
    uc.mem_write(V10.BG_CFG_GEN_VA, struct.pack("<I", 5))
    uc.mem_write(V10.BG_SAVED_GEN_VA, struct.pack("<I", 4))
    uc.mem_write(V10.BG_LAST_KEY_VA, struct.pack("<I", 0))
    uc.mem_write(V10.STATE_VA + V2.S_SCANS, struct.pack("<I", 100))
    uc.mem_write(V10.REC_STATE_VA, struct.pack("<I", 1))
    meta["dly_calls"], meta["stop_after_dly"] = 0, 2
    run_fn(uc, V10.BG_TASK_VA)
    assert struct.unpack("<I", uc.mem_read(V10.BG_SAVED_GEN_VA, 4))[0] == 4, "bg_task wrote SD during recording!"
    uc.mem_write(V10.REC_STATE_VA, struct.pack("<I", 0))
    meta["dly_calls"], meta["stop_after_dly"] = 0, 2
    run_fn(uc, V10.BG_TASK_VA)
    assert struct.unpack("<I", uc.mem_read(V10.BG_SAVED_GEN_VA, 4))[0] == 5, "bg_task failed to save when idle!"
    # bg_task increments BG_UI_REQ_GEN_VA; real key-scan consumes it once via io_bg redraw.
    # Normalize test state so Gate 6 key presses exercise key handling, not the queued UI refresh.
    assert struct.unpack("<I", uc.mem_read(V10.BG_UI_REQ_GEN_VA, 4))[0] == 1
    assert struct.unpack("<I", uc.mem_read(V10.BG_UI_SEEN_GEN_VA, 4))[0] == 0
    uc.mem_write(V10.BG_UI_REQ_GEN_VA, struct.pack("<I", 0))
    uc.mem_write(V10.BG_UI_SEEN_GEN_VA, struct.pack("<I", 0))
    print("[PASS] Gate 4: bg_task_v100 pauses SD save when [REC_STATE_VA]=1 and saves when 0")

    # ---- Gate 5: sscan_hook_v100 against REAL 03_program.bin 0x04216ECE ----
    def write_timing(vd: int) -> None:
        tb = bytearray(0x40)
        struct.pack_into("<H", tb, 0x00, 825)
        struct.pack_into("<H", tb, 0x04, vd)
        struct.pack_into("<H", tb, 0x0C, 2)
        struct.pack_into("<H", tb, 0x0E, vd - 2)
        struct.pack_into("<H", tb, 0x10, 0)
        struct.pack_into("<H", tb, 0x12, 1)
        struct.pack_into("<I", tb, 0x20, 81000)
        struct.pack_into("<H", tb, 0x30, 2)
        uc.mem_write(TIMING_MOCK, bytes(tb))

    write_timing(3276)                                            # 4K 29.97p
    idx_503 = [i for i, (lbl, _) in enumerate(V10.SSCAN_ENTRIES) if lbl == "1/50.3s"][0]
    idx_500 = [i for i, (lbl, _) in enumerate(V10.SSCAN_ENTRIES) if lbl == "1/50.0s"][0]
    # OFF -> passthrough 20,000,000 ns -> 1963 lines
    uc.mem_write(V10.STATE_VA + V10.S_SSCAN_IDX_B, b"\x00")
    assert run_fn(uc, V10.SSCAN_HOOK_VA, r0=20_000_000, r1=TIMING_MOCK, r4=TIMING_MOCK, r5=1445) == 1963
    # ON (1/50.3s), guarded bypass cases
    uc.mem_write(V10.STATE_VA + V10.S_SSCAN_IDX_B, bytes([idx_503]))
    for cap, cam_m, tv, label in (
        (bytes([0x0B, 1, 1, 0]), 1, 1445, "CV-P"),
        (bytes([0x10, 1, 1, 0]), 1, 1445, "CV-A"),
        (bytes([0x12, 1, 0, 0]), 1, 1445, "Stills-M"),
        (bytes([0x11, 1, 0, 0]), 1, 1445, "Stills-S"),
        (bytes([0x12, 1, 1, 0]), 2, 1445, "Playback"),
        (bytes([0x12, 1, 1, 0]), 1, 0xB00, "FastTv>=0xA00"),
    ):
        uc.mem_write(V10.CAP_REC_VA, cap)
        uc.mem_write(V10.CAM_MODE_VA, struct.pack("<I", cam_m))
        got = run_fn(uc, V10.SSCAN_HOOK_VA, r0=20_000_000, r1=TIMING_MOCK, r4=TIMING_MOCK, r5=tv)
        assert got == 1963, f"sscan leaked in {label}: got {got}, want 1963"
    # Active in Creative Video S & M
    uc.mem_write(V10.CAM_MODE_VA, struct.pack("<I", 1))
    for cap, label in ((bytes([0x11, 1, 1, 0]), "CV-S"), (bytes([0x12, 1, 1, 0]), "CV-M")):
        uc.mem_write(V10.CAP_REC_VA, cap)
        got = run_fn(uc, V10.SSCAN_HOOK_VA, r0=20_000_000, r1=TIMING_MOCK, r4=TIMING_MOCK, r5=1445)
        assert got == 1951, f"sscan failed in {label}: got {got}, want 1951"
        assert uc.reg_read(UC_ARM_REG_R4) == TIMING_MOCK
        assert uc.reg_read(UC_ARM_REG_R5) == 1445
    # 1-frame clamp in 60p (VD=1636 -> max 1634)
    write_timing(1636)
    uc.mem_write(V10.STATE_VA + V10.S_SSCAN_IDX_B, bytes([idx_500]))
    assert run_fn(uc, V10.SSCAN_HOOK_VA, r0=16_000_000, r1=TIMING_MOCK, r4=TIMING_MOCK, r5=1445) == 1634
    uc.mem_write(V10.STATE_VA + V10.S_SSCAN_IDX_B, b"\x00")
    print("[PASS] Gate 5: sscan_hook_v100 real 03_program.bin (1963->1951 lines, CV-S/M only, 1-frame clamp)")

    # ---- Gate 6: DISP. Peek + Stock DISP Passthrough + 1-Press MENU Replay + Dial/Touch Mute ----
    # 6a. Menu CLOSED: DISP. (0x40) passes straight through untouched!
    meta["ks_w0"], meta["ks_w1"], meta["ks_w2"], meta["ks_w3"] = 0x40, 0x40, 0, 0
    run_fn(uc, V10.KEY_STUB_VA)
    assert struct.unpack("<IIII", uc.mem_read(V10.KEY_STATE, 16)) == (0x40, 0x40, 0, 0)
    meta["ks_w0"], meta["ks_w1"], meta["ks_w2"], meta["ks_w3"] = 0, 0, 0, 0x40
    run_fn(uc, V10.KEY_STUB_VA)
    meta["ks_w3"] = 0
    # 6b. Short-press MENU exact 3-scan waveform
    for s in range(3):
        meta["ks_w0"], meta["ks_w1"], meta["ks_w2"], meta["ks_w3"] = 0x10, (0x10 if s == 0 else 0), 0, 0
        run_fn(uc, V10.KEY_STUB_VA)
        assert struct.unpack("<IIII", uc.mem_read(V10.KEY_STATE, 16)) == (0, 0, 0, 0)
    meta["ks_w0"], meta["ks_w1"], meta["ks_w2"], meta["ks_w3"] = 0, 0, 0, 0x10
    run_fn(uc, V10.KEY_STUB_VA)
    assert struct.unpack("<IIII", uc.mem_read(V10.KEY_STATE, 16)) == (0x10, 0x10, 0, 0)
    meta["ks_w3"] = 0
    run_fn(uc, V10.KEY_STUB_VA)
    assert struct.unpack("<IIII", uc.mem_read(V10.KEY_STATE, 16)) == (0x10, 0, 0, 0)
    run_fn(uc, V10.KEY_STUB_VA)
    assert struct.unpack("<IIII", uc.mem_read(V10.KEY_STATE, 16)) == (0, 0, 0, 0x10)
    run_fn(uc, V10.KEY_STUB_VA)
    assert struct.unpack("<IIII", uc.mem_read(V10.KEY_STATE, 16)) == (0, 0, 0, 0)

    # 6c. Open menu on Page 6 (Film picker), verify Bank-1 dial & touch mute + DISP. completely swallowed!
    uc.mem_write(V10.STATE_VA + V2.S_SW30, struct.pack("<I", 0x00000100 & V10.SW30_MASK))
    uc.mem_write(V10.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    uc.mem_write(V10.STATE_VA + V2.S_PAGE, struct.pack("<I", 6))
    uc.mem_write(V10.STATE_VA + V2.S_FILM, struct.pack("<I", 0))
    uc.mem_write(V10.STATE_VA + V2.S_LUT_ON, struct.pack("<I", 1))
    uc.mem_write(V10.STATE_VA + V2.S_STRENGTH, struct.pack("<I", 10))
    uc.mem_write(V10.STATE_VA + V10.S_PICK_TGT_B, b"\x00")
    uc.mem_write(V10.STATE_VA + V10.S_LUT_TAB_B, b"\x00")
    run_fn(uc, V10.REDRAW_VA, r0=1)
    assert struct.unpack("<I", uc.mem_read(FB_A, 4))[0] == V3.COL_BG
    # Press DISP. (0x40) with Bank-1 dial & raw dial noise simultaneously!
    meta["ks_w0"], meta["ks_w1"], meta["ks_w2"], meta["ks_w3"] = 0x40, 0x40, 0, 0
    meta["bank1_dial"], meta["dial0"], meta["dial1"], meta["dial2"] = 0x00001055, 3, -2, 5
    run_fn(uc, V10.KEY_STUB_VA)
    assert struct.unpack("<IIII", uc.mem_read(V10.KEY_STATE, 16)) == (0, 0, 0, 0), "DISP. leaked to camera!"
    assert struct.unpack("<IIII", uc.mem_read(V10.KEY_STATE + 0x10, 16)) == (0x1000, 0x1000, 0x1000, 0x1000)
    assert run_fn(uc, V10.TOUCH_HOOK_VA, r0=0x06250000, r1=1) == 0
    assert uc.mem_read(V10.STATE_VA + V10.S_PEEK_B, 1) == b"\x01"
    meta["bank1_dial"], meta["dial0"], meta["dial1"], meta["dial2"] = 0, 0, 0, 0
    meta["ks_w0"], meta["ks_w1"], meta["ks_w2"], meta["ks_w3"] = 0, 0, 0, 0x40
    run_fn(uc, V10.KEY_STUB_VA)
    meta["ks_w3"] = 0
    # Verify y=0..407 100% transparent in BOTH FB_A and FB_B!
    zero_408 = b"\x00" * (408 * 4096)
    assert bytes(uc.mem_read(FB_A, 408 * 4096)) == zero_408, "FB_A top 408 rows not transparent in Peek!"
    assert bytes(uc.mem_read(FB_B, 408 * 4096)) == zero_408, "FB_B top 408 rows not transparent in Peek!"
    assert struct.unpack("<I", uc.mem_read(FB_A + 408 * 4096, 4))[0] == V3.COL_AMBER
    # Press DOWN inside Peek -> switches film 0 -> 1 live, top stays transparent!
    ver0 = struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_LUT_VER, 4))[0]
    press_key(uc, meta, 0x08)
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_FILM, 4))[0] == 1
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_LUT_ON, 4))[0] == 1
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_LUT_VER, 4))[0] == ver0 + 1
    assert bytes(uc.mem_read(FB_A, 408 * 4096)) == zero_408
    # Save WYSIWYG PNG #4: Peek LUT picker!
    save_fb_png(bytes(uc.mem_read(FB_A, 480 * 4096)), os.path.join(SCRATCH_DIR, "wysiwyg_v100_peek_lut.png"), backdrop=True)
    # Press LEFT inside Peek -> exits Peek, stays on Page 6, restores opaque menu!
    press_key(uc, meta, 0x01)
    assert uc.mem_read(V10.STATE_VA + V10.S_PEEK_B, 1) == b"\x00"
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_PAGE, 4))[0] == 6
    assert struct.unpack("<I", uc.mem_read(FB_A, 4))[0] == V3.COL_BG
    # 6c2. Page 1 LUT preview (r6): two tabs inside DISP preview (单 LUT / 双 LUT)
    uc.mem_write(V10.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    uc.mem_write(V10.STATE_VA + V2.S_PAGE, struct.pack("<I", 1))
    uc.mem_write(V10.STATE_VA + V2.S_ROW, struct.pack("<I", 1))
    uc.mem_write(V10.STATE_VA + V2.S_FILM, struct.pack("<I", 4))
    uc.mem_write(V10.STATE_VA + V2.S_LUT_ON, struct.pack("<I", 1))
    uc.mem_write(V10.STATE_VA + V2.S_STRENGTH, struct.pack("<I", 8))
    uc.mem_write(V10.STATE_VA + V10.S_LUT_TAB_B, b"\x00")
    run_fn(uc, V10.REDRAW_VA, r0=1)
    press_key(uc, meta, 0x40)                                     # DISP -> enter Peek (Row1 -> single tab)
    assert uc.mem_read(V10.STATE_VA + V10.S_PEEK_B, 1) == b"\x01"
    assert uc.mem_read(V10.STATE_VA + V10.S_LUT_TAB_B, 1) == b"\x00"
    save_fb_png(bytes(uc.mem_read(FB_A, 480 * 4096)), os.path.join(SCRATCH_DIR, "wysiwyg_v100_peek_page1_initial.png"), backdrop=True)
    ver1 = struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_LUT_VER, 4))[0]
    press_key(uc, meta, 0x08)                                     # DOWN -> film 5, row/page unchanged
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_FILM, 4))[0] == 5
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_LUT_ON, 4))[0] == 1
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_ROW, 4))[0] == 1
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_PAGE, 4))[0] == 1
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_LUT_VER, 4))[0] == ver1 + 1
    press_key(uc, meta, 0x04)                                     # UP -> film 4
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_FILM, 4))[0] == 4
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_ROW, 4))[0] == 1
    # Single ring includes 原厂色彩: film0 ON UP -> off; off UP -> film23 ON; film23 DOWN -> off; off DOWN -> film0 ON
    uc.mem_write(V10.STATE_VA + V2.S_FILM, struct.pack("<I", 0))
    press_key(uc, meta, 0x04)
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_LUT_ON, 4))[0] == 0
    press_key(uc, meta, 0x04)
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_LUT_ON, 4))[0] == 1
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_FILM, 4))[0] == 23
    press_key(uc, meta, 0x08)
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_LUT_ON, 4))[0] == 0
    press_key(uc, meta, 0x08)
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_LUT_ON, 4))[0] == 1
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_FILM, 4))[0] == 0
    # RIGHT adjusts main strength 10% step cycle (10 -> 1 wrap)
    uc.mem_write(V10.STATE_VA + V2.S_STRENGTH, struct.pack("<I", 10))
    press_key(uc, meta, 0x02)
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_STRENGTH, 4))[0] == 1
    uc.mem_write(V10.STATE_VA + V2.S_STRENGTH, struct.pack("<I", 5))
    press_key(uc, meta, 0x02)
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_STRENGTH, 4))[0] == 6
    assert uc.mem_read(V10.STATE_VA + V10.S_PEEK_B, 1) == b"\x01"
    # WYSIWYG: single tab (film 4 strength 8)
    uc.mem_write(V10.STATE_VA + V2.S_FILM, struct.pack("<I", 4))
    uc.mem_write(V10.STATE_VA + V2.S_STRENGTH, struct.pack("<I", 8))
    uc.mem_write(V10.STATE_VA + V2.S_LUT_ON, struct.pack("<I", 1))
    run_fn(uc, V10.REDRAW_VA, r0=0)
    save_fb_png(bytes(uc.mem_read(FB_A, 480 * 4096)), os.path.join(SCRATCH_DIR, "wysiwyg_v100_peek_page1.png"), backdrop=True)
    # MENU toggles tab 0 -> 1; switching to dual while LUT off auto-enables main LUT
    uc.mem_write(V10.STATE_VA + V2.S_LUT_ON, struct.pack("<I", 0))
    press_key(uc, meta, 0x10)
    assert uc.mem_read(V10.STATE_VA + V10.S_LUT_TAB_B, 1) == b"\x01"
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_LUT_ON, 4))[0] == 1
    assert uc.mem_read(V10.STATE_VA + V10.S_PEEK_B, 1) == b"\x01"
    # dual tab: UP/DOWN cycles 关闭叠加 <-> 24 stack films; selecting from off -> 50%
    uc.mem_write(V10.STATE_VA + V10.S_LUT2_STR_B, b"\x00")
    uc.mem_write(V10.STATE_VA + V10.S_LUT2_FILM_B, b"\x00")
    press_key(uc, meta, 0x08)                                     # off DOWN -> film 0, 50%
    assert uc.mem_read(V10.STATE_VA + V10.S_LUT2_FILM_B, 1)[0] == 0
    assert uc.mem_read(V10.STATE_VA + V10.S_LUT2_STR_B, 1)[0] == 5
    press_key(uc, meta, 0x08)                                     # -> film 1
    assert uc.mem_read(V10.STATE_VA + V10.S_LUT2_FILM_B, 1)[0] == 1
    press_key(uc, meta, 0x04)                                     # UP -> film 0
    assert uc.mem_read(V10.STATE_VA + V10.S_LUT2_FILM_B, 1)[0] == 0
    press_key(uc, meta, 0x04)                                     # UP -> off
    assert uc.mem_read(V10.STATE_VA + V10.S_LUT2_STR_B, 1)[0] == 0
    press_key(uc, meta, 0x04)                                     # UP from off -> film 23, 50%
    assert uc.mem_read(V10.STATE_VA + V10.S_LUT2_FILM_B, 1)[0] == 23
    assert uc.mem_read(V10.STATE_VA + V10.S_LUT2_STR_B, 1)[0] == 5
    # r9 regression (bug 1): stack OFF + RIGHT must be a strict no-op (no auto Velvia / 10%)
    uc.mem_write(V10.STATE_VA + V10.S_LUT2_FILM_B, bytes([0]))
    uc.mem_write(V10.STATE_VA + V10.S_LUT2_STR_B, b"\x00")
    uc.mem_write(V10.STATE_VA + V2.S_LUT_ON, struct.pack("<I", 1))
    ver_off = struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_LUT_VER, 4))[0]
    for _ in range(3):
        press_key(uc, meta, 0x02)
        assert uc.mem_read(V10.STATE_VA + V10.S_LUT2_STR_B, 1) == b"\x00"
        assert uc.mem_read(V10.STATE_VA + V10.S_LUT2_FILM_B, 1) == b"\x00"
        assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_LUT_VER, 4))[0] == ver_off
    # DOWN from off selects film0 @ 50% and turns stack ON; RIGHT then 50% -> 60%
    press_key(uc, meta, 0x08)
    assert uc.mem_read(V10.STATE_VA + V10.S_LUT2_FILM_B, 1) == b"\x00"
    assert uc.mem_read(V10.STATE_VA + V10.S_LUT2_STR_B, 1) == bytes([5])
    press_key(uc, meta, 0x02)
    assert uc.mem_read(V10.STATE_VA + V10.S_LUT2_STR_B, 1) == bytes([6])
    # dual RIGHT cycles stack strength 10 -> 0 (关闭叠加), film unchanged; RIGHT at 0 = no-op
    uc.mem_write(V10.STATE_VA + V10.S_LUT2_FILM_B, bytes([2]))
    uc.mem_write(V10.STATE_VA + V10.S_LUT2_STR_B, bytes([10]))
    ver_w = struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_LUT_VER, 4))[0]
    press_key(uc, meta, 0x02)
    assert uc.mem_read(V10.STATE_VA + V10.S_LUT2_STR_B, 1) == b"\x00"
    assert uc.mem_read(V10.STATE_VA + V10.S_LUT2_FILM_B, 1) == bytes([2])
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_LUT_VER, 4))[0] == ver_w + 1
    press_key(uc, meta, 0x02)
    assert uc.mem_read(V10.STATE_VA + V10.S_LUT2_STR_B, 1) == b"\x00"
    assert uc.mem_read(V10.STATE_VA + V10.S_LUT2_FILM_B, 1) == bytes([2])
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_LUT_VER, 4))[0] == ver_w + 1
    # WYSIWYG: dual tab stack OFF renders 叠:关闭叠加 (no phantom film/percent)
    uc.mem_write(V10.STATE_VA + V2.S_FILM, struct.pack("<I", 4))
    uc.mem_write(V10.STATE_VA + V2.S_STRENGTH, struct.pack("<I", 8))
    uc.mem_write(V10.STATE_VA + V2.S_LUT_ON, struct.pack("<I", 1))
    uc.mem_write(V10.STATE_VA + V10.S_LUT2_FILM_B, bytes([0]))
    uc.mem_write(V10.STATE_VA + V10.S_LUT2_STR_B, b"\x00")
    run_fn(uc, V10.REDRAW_VA, r0=0)
    save_fb_png(bytes(uc.mem_read(FB_A, 480 * 4096)), os.path.join(SCRATCH_DIR, "wysiwyg_v100_peek_dual_off.png"), backdrop=True)
    # WYSIWYG: dual tab (main film4 80% + stack film2 50%)
    uc.mem_write(V10.STATE_VA + V2.S_FILM, struct.pack("<I", 4))
    uc.mem_write(V10.STATE_VA + V2.S_STRENGTH, struct.pack("<I", 8))
    uc.mem_write(V10.STATE_VA + V2.S_LUT_ON, struct.pack("<I", 1))
    uc.mem_write(V10.STATE_VA + V10.S_LUT2_FILM_B, bytes([2]))
    uc.mem_write(V10.STATE_VA + V10.S_LUT2_STR_B, bytes([5]))
    run_fn(uc, V10.REDRAW_VA, r0=0)
    save_fb_png(bytes(uc.mem_read(FB_A, 480 * 4096)), os.path.join(SCRATCH_DIR, "wysiwyg_v100_peek_dual.png"), backdrop=True)
    # MENU toggles back to single
    press_key(uc, meta, 0x10)
    assert uc.mem_read(V10.STATE_VA + V10.S_LUT_TAB_B, 1) == b"\x00"
    # LEFT exits Peek back to Page 1; row unchanged
    press_key(uc, meta, 0x01)
    assert uc.mem_read(V10.STATE_VA + V10.S_PEEK_B, 1) == b"\x00"
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_PAGE, 4))[0] == 1
    # Page1 Row3 (叠加 LUT) enters Peek on DUAL tab by default
    uc.mem_write(V10.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    uc.mem_write(V10.STATE_VA + V2.S_PAGE, struct.pack("<I", 1))
    uc.mem_write(V10.STATE_VA + V2.S_ROW, struct.pack("<I", 3))
    press_key(uc, meta, 0x40)
    assert uc.mem_read(V10.STATE_VA + V10.S_PEEK_B, 1) == b"\x01"
    assert uc.mem_read(V10.STATE_VA + V10.S_LUT_TAB_B, 1) == b"\x01"
    # WYSIWYG: stock state in single tab (原厂色彩)
    press_key(uc, meta, 0x10)                                     # dual -> single
    uc.mem_write(V10.STATE_VA + V2.S_LUT_ON, struct.pack("<I", 0))
    run_fn(uc, V10.REDRAW_VA, r0=0)
    save_fb_png(bytes(uc.mem_read(FB_A, 480 * 4096)), os.path.join(SCRATCH_DIR, "wysiwyg_v100_peek_stock.png"), backdrop=True)
    press_key(uc, meta, 0x01)
    assert uc.mem_read(V10.STATE_VA + V10.S_PEEK_B, 1) == b"\x00"
    # Own simulator: this gate bumps the auto-save generation, and that must not leak into the shared run
    # below (the renders byte-compared with the locked r9 files in Gate 8b come from the shared run).
    ub, vfs_b, metab = make_sim(blob, prog)
    run_fn(ub, V10.INST_VA)
    # 6c2b. r10 (bug3, hardware r9): NORMAL menu, Page 1 Row 4 '叠加强度' - OFF + RIGHT/SET is a strict no-op.
    #       r9 fixed only the Peek dual tab; the base k_film Row 4 still stepped 0 -> 10 % with the default film.
    ub.mem_write(V10.STATE_VA + V2.S_SW30, struct.pack("<I", 0x00000100 & V10.SW30_MASK))
    ub.mem_write(V10.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    ub.mem_write(V10.STATE_VA + V2.S_PAGE, struct.pack("<I", 1))
    ub.mem_write(V10.STATE_VA + V2.S_ROW, struct.pack("<I", 4))
    ub.mem_write(V10.STATE_VA + V10.S_PEEK_B, b"\x00")
    ub.mem_write(V10.STATE_VA + V10.S_LUT2_STR_B, b"\x00")
    ub.mem_write(V10.STATE_VA + V10.S_LUT2_FILM_B, b"\x00")
    ub.mem_write(V10.STATE_VA + V2.S_LUT_ON, struct.pack("<I", 1))
    run_fn(ub, V10.REDRAW_VA, r0=1)
    _ver = struct.unpack("<I", ub.mem_read(V10.STATE_VA + V2.S_LUT_VER, 4))[0]
    _gen = struct.unpack("<I", ub.mem_read(V10.BG_CFG_GEN_VA, 4))[0]
    for _key in (0x02, 0x02, 0x02, 0x10, 0x02):                   # RIGHT x3, SET, RIGHT - all no-ops
        press_key(ub, metab, _key)
        assert ub.mem_read(V10.STATE_VA + V10.S_LUT2_STR_B, 1) == b"\x00"
        assert ub.mem_read(V10.STATE_VA + V10.S_LUT2_FILM_B, 1) == b"\x00"
        assert struct.unpack("<I", ub.mem_read(V10.STATE_VA + V2.S_LUT_VER, 4))[0] == _ver
        assert struct.unpack("<I", ub.mem_read(V10.BG_CFG_GEN_VA, 4))[0] == _gen
        assert struct.unpack("<I", ub.mem_read(V10.STATE_VA + V2.S_LUT_ON, 4))[0] == 1
    # a previously chosen stack film is not touched by RIGHT while OFF
    ub.mem_write(V10.STATE_VA + V10.S_LUT2_FILM_B, bytes([7]))
    press_key(ub, metab, 0x02)
    assert (ub.mem_read(V10.STATE_VA + V10.S_LUT2_FILM_B, 1)[0], ub.mem_read(V10.STATE_VA + V10.S_LUT2_STR_B, 1)[0]) == (7, 0)
    # ON: RIGHT still steps +10 % and marks dirty (auto-save + LUT_VER); 100 % -> OFF keeps the film
    ub.mem_write(V10.STATE_VA + V10.S_LUT2_FILM_B, bytes([3]))
    ub.mem_write(V10.STATE_VA + V10.S_LUT2_STR_B, bytes([1]))
    _ver = struct.unpack("<I", ub.mem_read(V10.STATE_VA + V2.S_LUT_VER, 4))[0]
    _gen = struct.unpack("<I", ub.mem_read(V10.BG_CFG_GEN_VA, 4))[0]
    for _want in (2, 3):
        press_key(ub, metab, 0x02)
        assert ub.mem_read(V10.STATE_VA + V10.S_LUT2_STR_B, 1)[0] == _want
    ub.mem_write(V10.STATE_VA + V10.S_LUT2_STR_B, bytes([10]))
    press_key(ub, metab, 0x02)
    assert (ub.mem_read(V10.STATE_VA + V10.S_LUT2_FILM_B, 1)[0], ub.mem_read(V10.STATE_VA + V10.S_LUT2_STR_B, 1)[0]) == (3, 0)
    assert struct.unpack("<I", ub.mem_read(V10.STATE_VA + V2.S_LUT_VER, 4))[0] == _ver + 3
    assert struct.unpack("<I", ub.mem_read(V10.BG_CFG_GEN_VA, 4))[0] == _gen + 3
    print("[PASS] Gate 6c2b (r10, bug3): normal menu Page 1 Row 4 - OFF + RIGHT/SET no-op; ON steps; 100 % -> OFF")
    # WYSIWYG #12: normal menu Page 1 Row 4 after five RIGHT/SET presses from OFF - '叠加 LUT 已关闭' and
    # '叠加强度 0%' (the value text r9 prints for strength 0), i.e. no Velvia 10 % sneaked in.
    ub.mem_write(V10.STATE_VA + V10.S_LUT2_FILM_B, bytes([0]))
    ub.mem_write(V10.STATE_VA + V2.S_ROW, struct.pack("<I", 4))
    run_fn(ub, V10.REDRAW_VA, r0=1)
    save_fb_png(bytes(ub.mem_read(FB_A, 480 * 4096)), os.path.join(SCRATCH_DIR, "wysiwyg_v100_p1_row4_stack_off.png"))
    # 6c3. Playback inside menu: swallowed (menu stays open, word3 bit 0x20 cleared, shared mailbox restored);
    #      non-Playback scan leaves mailbox untouched; menu closed: stock pass-through (word3 + mailbox intact).
    uc.mem_write(V10.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    uc.mem_write(V10.STATE_VA + V2.S_PAGE, struct.pack("<I", 1))
    # non-Playback scan while menu open: FCE4 mailbox write stays visible
    uc.mem_write(V10.KEY_MIRROR_VA, struct.pack("<I", 0x200))
    meta["mirror"] = 0x222
    meta["ks_w0"], meta["ks_w1"], meta["ks_w2"], meta["ks_w3"] = 0, 0, 0, 0
    run_fn(uc, V10.KEY_STUB_VA)
    assert struct.unpack("<I", uc.mem_read(V10.KEY_MIRROR_VA, 4))[0] == 0x222
    # Playback press while menu open: word3 cleared + mailbox restored to pre-scan 0x200
    uc.mem_write(V10.KEY_MIRROR_VA, struct.pack("<I", 0x200))
    meta["mirror"] = 0x221
    meta["ks_w0"], meta["ks_w1"], meta["ks_w2"], meta["ks_w3"] = 0, 0, 0, 0x20
    run_fn(uc, V10.KEY_STUB_VA)
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_FLAGS, 4))[0] & 1 == 1
    assert struct.unpack("<I", uc.mem_read(V10.KEY_STATE + 0x0C, 4))[0] == 0, "Playback leaked in menu!"
    assert struct.unpack("<I", uc.mem_read(V10.KEY_MIRROR_VA, 4))[0] == 0x200, "Playback leaked via shared mailbox!"
    # held second scan: restored again
    meta["mirror"] = 0x221
    run_fn(uc, V10.KEY_STUB_VA)
    assert struct.unpack("<I", uc.mem_read(V10.KEY_MIRROR_VA, 4))[0] == 0x200
    # release scan inside menu: no Playback bit -> normal write kept
    meta["ks_w3"] = 0
    meta["mirror"] = 0x200
    run_fn(uc, V10.KEY_STUB_VA)
    assert struct.unpack("<I", uc.mem_read(V10.KEY_MIRROR_VA, 4))[0] == 0x200
    # menu CLOSED: Playback passes straight through (word3 + mailbox intact for stock)
    uc.mem_write(V10.STATE_VA + V2.S_FLAGS, struct.pack("<I", 0))
    uc.mem_write(V10.KEY_MIRROR_VA, struct.pack("<I", 0x100))
    meta["mirror"] = 0x120
    meta["ks_w0"], meta["ks_w1"], meta["ks_w2"], meta["ks_w3"] = 0, 0, 0, 0x20
    run_fn(uc, V10.KEY_STUB_VA)
    assert struct.unpack("<I", uc.mem_read(V10.KEY_STATE + 0x0C, 4))[0] == 0x20
    assert struct.unpack("<I", uc.mem_read(V10.KEY_MIRROR_VA, 4))[0] == 0x120
    meta["ks_w3"] = 0
    meta["mirror"] = 0
    # 6c4. Non-live-view guard: CAM_MODE_VA != 1 refuses to enter Peek
    uc.mem_write(V10.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    uc.mem_write(V10.STATE_VA + V2.S_PAGE, struct.pack("<I", 1))
    uc.mem_write(V10.STATE_VA + V2.S_ROW, struct.pack("<I", 1))
    uc.mem_write(V10.STATE_VA + V10.S_PEEK_B, b"\x00")
    uc.mem_write(V10.CAM_MODE_VA, struct.pack("<I", 2))
    press_key(uc, meta, 0x40)
    assert uc.mem_read(V10.STATE_VA + V10.S_PEEK_B, 1) == b"\x00", "Peek entered outside live view!"
    uc.mem_write(V10.CAM_MODE_VA, struct.pack("<I", 1))
    press_key(uc, meta, 0x40)
    assert uc.mem_read(V10.STATE_VA + V10.S_PEEK_B, 1) == b"\x01"
    press_key(uc, meta, 0x01)
    assert uc.mem_read(V10.STATE_VA + V10.S_PEEK_B, 1) == b"\x00"
    # 6c5. Home (Page 0) DISP must IMMEDIATELY enter two-tab LUT preview (r7 fix)
    uc.mem_write(V10.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    uc.mem_write(V10.STATE_VA + V2.S_PAGE, struct.pack("<I", 0))
    uc.mem_write(V10.STATE_VA + V2.S_ROW, struct.pack("<I", 1))
    uc.mem_write(V10.STATE_VA + V2.S_FILM, struct.pack("<I", 2))
    uc.mem_write(V10.STATE_VA + V2.S_LUT_ON, struct.pack("<I", 1))
    uc.mem_write(V10.STATE_VA + V2.S_STRENGTH, struct.pack("<I", 8))
    uc.mem_write(V10.STATE_VA + V10.S_LUT_TAB_B, b"\x01")
    run_fn(uc, V10.REDRAW_VA, r0=1)
    press_key(uc, meta, 0x40)                                     # DISP on Home -> LUT preview, default single tab
    assert uc.mem_read(V10.STATE_VA + V10.S_PEEK_B, 1) == b"\x01"
    assert uc.mem_read(V10.STATE_VA + V10.S_LUT_TAB_B, 1) == b"\x00"
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_PAGE, 4))[0] == 0
    save_fb_png(bytes(uc.mem_read(FB_A, 480 * 4096)), os.path.join(SCRATCH_DIR, "wysiwyg_v100_peek_home.png"), backdrop=True)
    press_key(uc, meta, 0x08)                                     # DOWN -> film 2 -> 3, page/row unchanged
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_FILM, 4))[0] == 3
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_ROW, 4))[0] == 1
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_PAGE, 4))[0] == 0
    press_key(uc, meta, 0x10)                                     # MENU -> dual tab
    assert uc.mem_read(V10.STATE_VA + V10.S_LUT_TAB_B, 1) == b"\x01"
    press_key(uc, meta, 0x01)
    assert uc.mem_read(V10.STATE_VA + V10.S_PEEK_B, 1) == b"\x00"
    # 6d (r12). Peek is ALWAYS the single/dual LUT tab page - also from Page 2 Row 4 (Synchro Scan) and
    # Page 5 (Tools): DISP enters with the single tab, DOWN/UP change the film (LUT tab logic), the page's
    # own value (Synchro Scan index) is NOT touched inside Peek any more.
    _o_save = (struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_LUT_ON, 4))[0],
               struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_FILM, 4))[0],
               struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_STRENGTH, 4))[0],
               bytes(uc.mem_read(V10.STATE_VA + V10.S_LUT2_FILM_B, 2)))
    uc.mem_write(V10.STATE_VA + V2.S_PAGE, struct.pack("<I", 2))
    uc.mem_write(V10.STATE_VA + V2.S_ROW, struct.pack("<I", 4))
    uc.mem_write(V10.STATE_VA + V2.S_LUT_ON, struct.pack("<I", 1))
    uc.mem_write(V10.STATE_VA + V2.S_FILM, struct.pack("<I", 5))
    uc.mem_write(V10.STATE_VA + V10.S_SSCAN_IDX_B, bytes([idx_503]))
    uc.mem_write(V10.STATE_VA + V10.S_LUT_TAB_B, b"\x01")
    press_key(uc, meta, 0x40)                                     # enter Peek from Page 2 Row 4
    assert uc.mem_read(V10.STATE_VA + V10.S_PEEK_B, 1) == b"\x01"
    assert uc.mem_read(V10.STATE_VA + V10.S_LUT_TAB_B, 1) == b"\x00"      # single tab by default
    press_key(uc, meta, 0x08)                                     # DOWN -> film 5 -> 6, sscan idx untouched
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_FILM, 4))[0] == 6
    assert uc.mem_read(V10.STATE_VA + V10.S_SSCAN_IDX_B, 1)[0] == idx_503
    run_fn(uc, V10.REDRAW_VA, r0=0)
    save_fb_png(bytes(uc.mem_read(FB_A, 480 * 4096)), os.path.join(SCRATCH_DIR, "wysiwyg_v100_peek_page2row4.png"), backdrop=True)
    press_key(uc, meta, 0x01)                                     # LEFT exits Peek
    assert uc.mem_read(V10.STATE_VA + V10.S_PEEK_B, 1) == b"\x00"
    # 6d2 (r12, user report): Page 5 '工具与系统' + DISP enters the single/dual LUT tab page DIRECTLY
    uc.mem_write(V10.STATE_VA + V2.S_PAGE, struct.pack("<I", 5))
    uc.mem_write(V10.STATE_VA + V2.S_ROW, struct.pack("<I", 0))
    uc.mem_write(V10.STATE_VA + V10.S_LUT_TAB_B, b"\x01")
    press_key(uc, meta, 0x40)
    assert uc.mem_read(V10.STATE_VA + V10.S_PEEK_B, 1) == b"\x01"
    assert uc.mem_read(V10.STATE_VA + V10.S_LUT_TAB_B, 1) == b"\x00"
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_PAGE, 4))[0] == 5
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_ROW, 4))[0] == 0
    run_fn(uc, V10.REDRAW_VA, r0=0)
    save_fb_png(bytes(uc.mem_read(FB_A, 480 * 4096)), os.path.join(SCRATCH_DIR, "wysiwyg_v100_peek_page5.png"), backdrop=True)
    press_key(uc, meta, 0x10)                                     # MENU toggles to dual tab
    assert uc.mem_read(V10.STATE_VA + V10.S_LUT_TAB_B, 1) == b"\x01"
    press_key(uc, meta, 0x10)                                     # ...and back to single
    assert uc.mem_read(V10.STATE_VA + V10.S_LUT_TAB_B, 1) == b"\x00"
    assert uc.mem_read(V10.STATE_VA + V10.S_PEEK_B, 1) == b"\x01"
    # do not leak the test LUT state into later screenshots: restore what we found AND the Peek backup
    uc.mem_write(V10.STATE_VA + V2.S_LUT_ON, struct.pack("<I", _o_save[0]))
    uc.mem_write(V10.STATE_VA + V2.S_FILM, struct.pack("<I", _o_save[1]))
    uc.mem_write(V10.STATE_VA + V2.S_STRENGTH, struct.pack("<I", _o_save[2]))
    uc.mem_write(V10.STATE_VA + V10.S_LUT2_FILM_B, _o_save[3])
    uc.mem_write(V10.STATE_VA + V10.S_PK_ORIG_ON, struct.pack("<I", _o_save[0]))
    uc.mem_write(V10.STATE_VA + V10.S_PK_ORIG_FILM, struct.pack("<I", _o_save[1]))
    uc.mem_write(V10.STATE_VA + V10.S_PK_ORIG_STR, struct.pack("<I", _o_save[2]))
    uc.mem_write(V10.STATE_VA + V10.S_PK_ORIG_L2, _o_save[3])
    # 6e. Half-shutter (0x100) from Peek closes menu & clears S_PEEK_B & erases all 480 rows
    press_key(uc, meta, 0x100)
    assert (struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_FLAGS, 4))[0] & 1) == 0
    assert uc.mem_read(V10.STATE_VA + V10.S_PEEK_B, 1) == b"\x00"
    assert bytes(uc.mem_read(FB_A, 480 * 4096)) == b"\x00" * (480 * 4096)
    # 6f. SW30 power-off from Peek clears menu & S_PEEK_B
    uc.mem_write(V10.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    uc.mem_write(V10.STATE_VA + V10.S_PEEK_B, b"\x01")
    meta["sw30"] = 0x00000000
    run_fn(uc, V10.KEY_STUB_VA)
    assert (struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_FLAGS, 4))[0] & 1) == 0
    assert uc.mem_read(V10.STATE_VA + V10.S_PEEK_B, 1) == b"\x00"
    meta["sw30"] = 0x00000100
    # 6g. Key-driven FHD bitrate cycle (Page 2 Row 0) + Reset All (Page 5 Row 2)
    uc.mem_write(V10.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    uc.mem_write(V10.STATE_VA + V2.S_PAGE, struct.pack("<I", 2))
    uc.mem_write(V10.STATE_VA + V2.S_ROW, struct.pack("<I", 0))
    press_key(uc, meta, 0x02)                                     # 0 -> 1 (50M)
    press_key(uc, meta, 0x02)                                     # 1 -> 2 (100M)
    assert uc.mem_read(V10.STATE_VA + V10.S_FHD_MODE_B, 1)[0] == 2
    assert struct.unpack("<I", uc.mem_read(V10.M60_ROW_VA + 0x18, 4))[0] == 100_000_000
    # Render WYSIWYG PNG #1 & #2 & #3 before reset!
    uc.mem_write(V10.STATE_VA + V10.S_SSCAN_IDX_B, bytes([idx_503]))
    run_fn(uc, V10.REDRAW_VA, r0=1)
    save_fb_png(bytes(uc.mem_read(FB_A, 480 * 4096)), os.path.join(SCRATCH_DIR, "wysiwyg_v100_video_fhd.png"))
    uc.mem_write(V10.STATE_VA + V2.S_ROW, struct.pack("<I", 4))
    run_fn(uc, V10.REDRAW_VA, r0=0)
    save_fb_png(bytes(uc.mem_read(FB_A, 480 * 4096)), os.path.join(SCRATCH_DIR, "wysiwyg_v100_video_sscan.png"))
    uc.mem_write(V10.STATE_VA + V2.S_PAGE, struct.pack("<I", 4))
    uc.mem_write(V10.STATE_VA + V2.S_ROW, struct.pack("<I", 0))
    run_fn(uc, V10.REDRAW_VA, r0=1)
    # Regression (v10.0-r4): 5-row Page 4 must NOT fall through into dr_peek bottom bar!
    _px408 = struct.unpack("<I", uc.mem_read(FB_A + 408 * 4096 + 100 * 4, 4))[0]
    assert _px408 != V3.COL_AMBER, "Page 4 normal menu fell through into dr_peek amber bar!"
    save_fb_png(bytes(uc.mem_read(FB_A, 480 * 4096)), os.path.join(SCRATCH_DIR, "wysiwyg_v100_exp_mec.png"))
    # Regression (v10.0-r3): Rec Tally toggle (Page 3 Row 2) must NOT clobber video/Peek state bytes!
    uc.mem_write(V10.STATE_VA + V10.S_SSCAN_IDX_B, bytes([idx_503]))
    uc.mem_write(V10.STATE_VA + V2.S_PAGE, struct.pack("<I", 3))
    uc.mem_write(V10.STATE_VA + V2.S_ROW, struct.pack("<I", 2))
    press_key(uc, meta, 0x12)
    assert uc.mem_read(V10.STATE_VA + V10.S_OVL_REC_B, 1) == b"\x01"
    assert uc.mem_read(V10.STATE_VA + V10.S_FHD_MODE_B, 1) == b"\x02"
    assert uc.mem_read(V10.STATE_VA + V10.S_SSCAN_IDX_B, 1) == bytes([idx_503])
    assert uc.mem_read(V10.STATE_VA + V10.S_PEEK_B, 1) == b"\x00"
    assert uc.mem_read(V10.STATE_VA + V10.S_VID_MODE_B, 1) == b"\x00"
    assert struct.unpack("<I", uc.mem_read(V10.M60_ROW_VA + 0x18, 4))[0] == 100_000_000
    # Reset All on Page 5 Row 2
    uc.mem_write(V10.STATE_VA + V2.S_PAGE, struct.pack("<I", 5))
    uc.mem_write(V10.STATE_VA + V2.S_ROW, struct.pack("<I", 2))
    press_key(uc, meta, 0x10)
    assert uc.mem_read(V10.STATE_VA + V10.S_VID_MODE_B, 4) == b"\x00\x00\x00\x00"
    assert struct.unpack("<I", uc.mem_read(V10.M60_ROW_VA + 0x18, 4))[0] == 28_000_000
    print("[PASS] Gate 6: DISP. Peek + stock DISP passthrough + 3-scan MENU + dial/touch mute + reset PASS")

    # ---- Gate 7: lut_stub_v97 with relocated ID_LUT_VA ----
    # Call live_tramp with r0=0 (unit 0), stock section at LUT_SEC_VA (valid header + 729 entries)
    uc.mem_write(V10.STATE_VA + V2.S_LUT_ON, struct.pack("<I", 1))
    uc.mem_write(V10.STATE_VA + V2.S_FILM, struct.pack("<I", 5))
    uc.mem_write(V10.STATE_VA + V2.S_STRENGTH, struct.pack("<I", 5))
    uc.mem_write(V10.STATE_VA + V2.S_LUT_VER, struct.pack("<I", 99))
    uc.mem_write(V10.CAM_MODE_VA, struct.pack("<I", 1))
    uc.mem_write(LUT_SEC_VA, struct.pack("<III", 0, 5, 7) + expected_id)
    run_fn(uc, V10.LIVE_TRAMP_VA, r0=LUT_SEC_VA)
    assert meta["lut_orig_calls"] == 1
    out_lut = bytes(uc.mem_read(LUT_SEC_VA + 12, V10.TABLE_BYTES))
    assert out_lut != expected_id, "lut_stub failed to apply Film 5 @ 50% using relocated ID_LUT_VA!"
    # Playback auto-bypass restores stock
    uc.mem_write(V10.CAM_MODE_VA, struct.pack("<I", 2))
    run_fn(uc, V10.LIVE_TRAMP_VA, r0=LUT_SEC_VA)
    assert bytes(uc.mem_read(LUT_SEC_VA + 12, V10.TABLE_BYTES)) == expected_id
    print("[PASS] Gate 7: lut_stub_v97 + relocated ID_LUT_VA + Playback bypass PASS")
    # ---- Gate 7.5: r8 preview sandbox — temporary preview changes restore on exit ----
    assert uc.mem_read(V10.STATE_VA + V10.S_PEEK_B, 1) == bytes([0])
    uc.mem_write(V10.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    uc.mem_write(V10.STATE_VA + V2.S_PAGE, struct.pack("<I", 1))
    uc.mem_write(V10.STATE_VA + V2.S_ROW, struct.pack("<I", 1))
    uc.mem_write(V10.STATE_VA + V2.S_FILM, struct.pack("<I", 4))
    uc.mem_write(V10.STATE_VA + V2.S_LUT_ON, struct.pack("<I", 1))
    uc.mem_write(V10.STATE_VA + V2.S_STRENGTH, struct.pack("<I", 8))
    uc.mem_write(V10.STATE_VA + V10.S_LUT2_FILM_B, bytes([1]))
    uc.mem_write(V10.STATE_VA + V10.S_LUT2_STR_B, bytes([5]))
    uc.mem_write(V10.STATE_VA + V10.S_LUT_TAB_B, bytes([0]))
    uc.mem_write(V10.STATE_VA + V2.S_SW30, struct.pack("<I", 0x100))
    uc.mem_write(V10.BG_CFG_GEN_VA, struct.pack("<I", 10))
    uc.mem_write(V10.BG_SAVED_GEN_VA, struct.pack("<I", 10))
    uc.mem_write(V10.BG_UI_REQ_GEN_VA, struct.pack("<I", 0))
    uc.mem_write(V10.BG_UI_SEEN_GEN_VA, struct.pack("<I", 0))
    meta["sw30"] = 0x100
    uc.mem_write(V10.CAM_MODE_VA, struct.pack("<I", 1))
    run_fn(uc, V10.REDRAW_VA, r0=1)
    press_key(uc, meta, 0x40)                                     # DISP enter Peek on Page 1
    assert uc.mem_read(V10.STATE_VA + V10.S_PEEK_B, 1) == bytes([1])
    # modify single film & strength: state changes visible live, but cfg gen NOT bumped
    press_key(uc, meta, 0x08)                                     # film 4 -> 5
    press_key(uc, meta, 0x02)                                     # strength 8 -> 9
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_FILM, 4))[0] == 5
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_STRENGTH, 4))[0] == 9
    assert struct.unpack("<I", uc.mem_read(V10.BG_CFG_GEN_VA, 4))[0] == 10, "preview change bumped cfg gen!"
    ver_before = struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_LUT_VER, 4))[0]
    # switch to dual tab & modify stack film/strength
    press_key(uc, meta, 0x10)
    assert uc.mem_read(V10.STATE_VA + V10.S_LUT_TAB_B, 1) == bytes([1])
    press_key(uc, meta, 0x08)                                     # stack film 1 -> 2
    press_key(uc, meta, 0x02)                                     # stack strength 5 -> 6
    assert uc.mem_read(V10.STATE_VA + V10.S_LUT2_FILM_B, 1)[0] == 2
    assert uc.mem_read(V10.STATE_VA + V10.S_LUT2_STR_B, 1)[0] == 6
    assert struct.unpack("<I", uc.mem_read(V10.BG_CFG_GEN_VA, 4))[0] == 10
    # background auto-save must skip entirely while Peek active
    uc.mem_write(V10.BG_CFG_GEN_VA, struct.pack("<I", 11))
    uc.mem_write(V10.STATE_VA + V2.S_SCANS, struct.pack("<I", 100))
    uc.mem_write(V10.BG_LAST_KEY_VA, struct.pack("<I", 0))
    uc.mem_write(V10.REC_STATE_VA, struct.pack("<I", 0))
    meta["dly_calls"], meta["stop_after_dly"] = 0, 2
    run_fn(uc, V10.BG_TASK_VA)
    assert struct.unpack("<I", uc.mem_read(V10.BG_SAVED_GEN_VA, 4))[0] == 10, "bg_task saved during Peek!"
    # exit Peek via LEFT -> restore ALL original values, no cfg gen bump from exit itself
    press_key(uc, meta, 0x01)
    assert uc.mem_read(V10.STATE_VA + V10.S_PEEK_B, 1) == bytes([0])
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_FILM, 4))[0] == 4
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_LUT_ON, 4))[0] == 1
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_STRENGTH, 4))[0] == 8
    assert uc.mem_read(V10.STATE_VA + V10.S_LUT2_FILM_B, 1)[0] == 1
    assert uc.mem_read(V10.STATE_VA + V10.S_LUT2_STR_B, 1)[0] == 5
    assert struct.unpack("<I", uc.mem_read(V10.BG_CFG_GEN_VA, 4))[0] == 11
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_LUT_VER, 4))[0] > ver_before
    # DISP toggle-off exit also restores
    uc.mem_write(V10.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    press_key(uc, meta, 0x40)
    press_key(uc, meta, 0x08)
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_FILM, 4))[0] == 5
    press_key(uc, meta, 0x40)
    assert uc.mem_read(V10.STATE_VA + V10.S_PEEK_B, 1) == bytes([0])
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_FILM, 4))[0] == 4
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_STRENGTH, 4))[0] == 8
    # half-shutter from Peek restores before closing menu
    press_key(uc, meta, 0x40)
    press_key(uc, meta, 0x08)
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_FILM, 4))[0] == 5
    press_key(uc, meta, 0x100)
    assert (struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_FLAGS, 4))[0] & 1) == 0
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_FILM, 4))[0] == 4
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_STRENGTH, 4))[0] == 8
    assert uc.mem_read(V10.STATE_VA + V10.S_LUT2_FILM_B, 1)[0] == 1
    assert uc.mem_read(V10.STATE_VA + V10.S_LUT2_STR_B, 1)[0] == 5
    # SW30 power-off from Peek restores before clearing
    uc.mem_write(V10.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    uc.mem_write(V10.STATE_VA + V2.S_PAGE, struct.pack("<I", 1))
    uc.mem_write(V10.STATE_VA + V2.S_ROW, struct.pack("<I", 1))
    uc.mem_write(V10.STATE_VA + V2.S_FILM, struct.pack("<I", 4))
    uc.mem_write(V10.STATE_VA + V2.S_LUT_ON, struct.pack("<I", 1))
    uc.mem_write(V10.STATE_VA + V2.S_STRENGTH, struct.pack("<I", 8))
    uc.mem_write(V10.STATE_VA + V10.S_LUT2_FILM_B, bytes([1]))
    uc.mem_write(V10.STATE_VA + V10.S_LUT2_STR_B, bytes([5]))
    uc.mem_write(V10.STATE_VA + V2.S_SW30, struct.pack("<I", 0x100))
    uc.mem_write(V10.BG_CFG_GEN_VA, struct.pack("<I", 10))
    uc.mem_write(V10.BG_SAVED_GEN_VA, struct.pack("<I", 10))
    meta["sw30"] = 0x100
    run_fn(uc, V10.REDRAW_VA, r0=1)
    press_key(uc, meta, 0x40)
    press_key(uc, meta, 0x08)
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_FILM, 4))[0] == 5
    meta["sw30"] = 0x0
    run_fn(uc, V10.KEY_STUB_VA)
    meta["sw30"] = 0x100
    assert (struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_FLAGS, 4))[0] & 1) == 0
    assert uc.mem_read(V10.STATE_VA + V10.S_PEEK_B, 1) == bytes([0])
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_FILM, 4))[0] == 4
    assert struct.unpack("<I", uc.mem_read(V10.STATE_VA + V2.S_STRENGTH, 4))[0] == 8
    print("[PASS] Gate 7.5: preview sandbox restores settings on exit/half/SW30; bg save skipped in Peek")
    # ---- Gate 8b (r10): moving the font must not change one pixel - byte-compare with the locked r9 renders
    _pngs = sorted(f for f in os.listdir(SCRATCH_DIR) if f.endswith(".png"))
    _same = []
    for _f in _pngs:
        _old = os.path.join(R9_DIR, _f)
        if os.path.exists(_old):
            assert open(os.path.join(SCRATCH_DIR, _f), "rb").read() == open(_old, "rb").read(), f"pixel change vs locked r9: {_f}"
            _same.append(_f)
    assert len(_same) >= 10, _same
    print(f"[PASS] Gate 8b (r11): {len(_same)} WYSIWYG PNGs byte-identical to the locked r9 renders")
    print(f"[PASS] Gate 8: {len(_pngs)} WYSIWYG PNG renders saved to", SCRATCH_DIR)
    print("\n=== ALL SHIFT-LEFT GATES PASS FOR G95 NOVA v10.0 r12 ===")


if __name__ == "__main__":
    main()
