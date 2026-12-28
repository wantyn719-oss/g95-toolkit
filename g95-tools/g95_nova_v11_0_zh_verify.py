#!/usr/bin/env python3
"""Full Shift-Left Audit + Real-Firmware Unicorn Verification + WYSIWYG PNG Gate for G95 NOVA v11.0-zh.

Covers 100% of r12 regression gates (HwFS low-buffer model, fail-closed 8-hook font matrix,
A:\\G95LUTS.BIN chunked load, bg_task REC guard, Synchro Scan real-firmware, DISP Peek + sandbox +
Playback mailbox mute + off-stack-strength no-op, LUT stub + Playback bypass) PLUS dedicated
v11.0 gates:
  - Gate V11-A: fw4k_hook_v110 (all states, mutual exclusion, [sl+0x24]==33, APSR cmp r5,#6,
                real 03_program.bin 0x041B51E8..0x041B51F8 + 0x041B5C04 centered crop rects)
  - Gate V11-B: vid_apply_v110 Mode 4 atomic NEWREC/NEWSUB (+0x2A=0x0180 preserved, 11 rate offs)
                + LVM[33] + dead Row 6 + real 03_program.bin 0x04364998 / 0x0436DE8A / 0x0436DF5A /
                0x0436DEE8 consumers + exact restore
  - Gate V11-C: Open Gate 3:2 (3504x2336) + 4:3 + C4K 4-stage + real 0x0427AC06(0x32) + mutual exclusion
  - Gate V11-D: Full-FPS FHD 60/30/24p (M60/FHD30/FHD24, w1=1, qid=0x6e untouched) + REC guard
  - Gate V11-E: 8-hook fail-closed teardown (incl. 8B FW4K_SITE) + Page 5 Reset All
  - Gate V11-F: 864x480 WYSIWYG PNG suite (Home, Page 1/2/4, 3:2, 4K Uncropped, Single/Dual Peek 12px gap)
"""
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
    UC_ARM_REG_CPSR, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
    UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6,
    UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11, UC_ARM_REG_SP,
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
import g95_nova_v10_0_zh_build_r10 as V10R                        # noqa: E402
import g95_nova_v11_0_zh_build as V11                             # noqa: E402
import g95_pad_ref_scan as PADS                                   # noqa: E402

STOP_PC = 0x847F8000
FB_A = 0x19D5C800
FB_B = 0x19A5C800
SURF_REC = 0x07F9F760
LUT_SEC_VA = 0x07556000
TCB_MOCK = 0x0623D000
TIMING_MOCK = 0x06240000
SCRATCH_DIR = os.path.join(BASE, "artifacts/plugins/nova_v11_0_zh")
R10_SNAPSHOT = os.path.join(BASE, "archive/snapshots/2026-12-19_5f4644c5_nova_v10_0_r10/G95LDR.BIN")
R10_SHA = "5f4644c55051c626af3b88ffa45015d3fc6f4ad90aba102ed57e3a903f81ee7d"
FONT_PATH = "A:\\G95FONT.BIN"
FONTLOG_PATH = "A:\\G95FONT.LOG"
FONT_FILE = b""
_MISSING = object()

ALLOWED_EXT_THUMB_BRANCHES = {
    V11.LUT_ORIG_RT, V11.FUNNEL_CONT, V11.KEY_TARGET, V11.TOUCH_TARGET,
    V11.SSCAN_TARGET, V11.FS_OPEN, V11.FS_CLOSE, V11.FS_READ, V11.FS_WRITE,
    V11.FS_PARSE, V11.FS_FLUSH, V11.EGL_WAIT_CLIENT,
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


def sync_font_consts() -> None:
    m = json.load(open(os.path.join(os.path.dirname(V11.OUT), "build_meta.json"), encoding="utf-8"))["font"]
    V11.FONT_BYTES, V11.FONT_CRC32 = m["payload_bytes"], int(m["payload_crc32"], 16)
    V11.FONT_NGLYPHS, V11.FONT_FILE_BYTES = m["payload_bytes"] // 144, m["size"]
    assert m["va"] == hex(V11.FONT_VA) and m["slot_bytes"] == V11.FONT_SLOT_BYTES
    assert V11.FONT_VA + V11.FONT_BYTES <= V11.FONT_TAG_VA < V11.PAD_HI_VA


def fr_code_len() -> int:
    meta = json.load(open(os.path.join(os.path.dirname(V11.OUT), "build_meta.json"), encoding="utf-8"))
    return meta["budget"]["font_read_v110"]["len"]


def plugin_internal(tgt: int) -> bool:
    if V11.PLUGIN_LOAD + 0x20 <= tgt < V11.PLUGIN_LOAD + V11.WIDTH_OFF:
        return True
    return V11.FONT_READ_VA <= tgt < V11.FONT_READ_VA + fr_code_len()


def audit_binary_isa(blob: bytes) -> int:
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    bad_br, bad_div, n_ins = [], [], 0
    for lo, hi in ((0x20, V11.WIDTH_OFF), (V11.FONT_READ_OFF, V11.FONT_READ_OFF + fr_code_len())):
        for ins in md.disasm(blob[lo:hi], V11.PLUGIN_LOAD + lo):
            n_ins += 1
            if V11.PATH_LOG_VA <= ins.address < V11.PATH_LOG_VA + V11.PATHS_MAX:
                continue
            if ins.mnemonic in ("udiv", "sdiv"):
                bad_div.append((hex(ins.address), ins.mnemonic, ins.op_str))
            if ins.mnemonic in ("bl", "b.w") and ins.op_str.startswith("#"):
                tgt = int(ins.op_str[1:], 16)
                if not plugin_internal(tgt) and tgt not in ALLOWED_EXT_THUMB_BRANCHES:
                    bad_br.append((hex(ins.address), ins.mnemonic, hex(tgt)))
    assert not bad_br, f"FORBIDDEN external Thumb branch: {bad_br}"
    assert not bad_div, f"FORBIDDEN Cortex-A9-unsafe DIV: {bad_div}"
    return n_ins


class HwFS(V50S.StreamVirtualFS):
    """Hardware-faithful FS_READ buffer-address model (link 0x04167DC2):
    buffers < 0x10000000 (or 0xC0000000..0xD0000000) copy synchronously; high VAs deliver 0 bytes."""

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
                    uc.mem_write(buf, data)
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
    # Copy exact real 03_program.bin bytes for ALL patched sites, tables, and real-firmware consumers!
    for link, n in (
        (0x045EE600, 0x180),                                      # FHD30 / qid=0x6e / FHD24 / M60 / Q23 rows
        (0x041B51D0, 0x60),                                       # FW4K_SITE context
        (0x041B59E0, 0x90),                                       # CAP_ASP_SITE + CAP_WIN_SITE
        (0x041B5C00, 0x100),                                      # 0x041B5C04 centered crop rect calc
        (0x04360B80, 0x10),                                       # ENC_RES_SITE
        (0x0450313C, 0x40),                                       # C4K_TBL1_VA
        (0x04504F24, 0x40),                                       # C4K_TBL2_VA
        (0x04216950, 0x20),                                       # shared pop epilogue
        (0x04216EA0, 0x420),                                      # SSCAN_TARGET 0x04216ECE + lit pool
        (0x04326000, 0x1000),                                     # __aeabi_uldivmod
        (0x04845000, 0x900),                                      # Table[1]/[21] + all 5 LVM tables (71 slots)
        (0x04849300, 0x350),                                      # SUB_4_2997 (0x0484934C) + REC_4_2997 (0x048495F4)
        (0x0484AD00, 0x380),                                      # SUB_B_2398 (0x0484AD30) + Timing Table (0x0484AF38..Row33)
    ):
        uc.mem_write(A.program_link_to_runtime(link), prog[link - 0x04000000:link - 0x04000000 + n])
    uc.mem_write(V11.PAD_LO_VA, prog[V11.PAD_FILE_OFF:A.PROGRAM_TAIL_FILE_OFF])
    uc.mem_write(V11.PLUGIN_LOAD, blob)

    # Stock hook words & postboot2 sites
    uc.mem_write(V11.KEY_SITE, struct.pack("<I", V11.KEY_ORIG))
    uc.mem_write(V11.FUNNEL_SITE, struct.pack("<I", V11.FUNNEL_ORIG))
    uc.mem_write(V11.LIVE_HOOK, struct.pack("<I", V11.LIVE_ORIG))
    uc.mem_write(V11.STILL_HOOK, struct.pack("<I", V11.STILL_ORIG))
    uc.mem_write(V11.VIS_SITE, struct.pack("<I", V11.VIS_ORIG))
    uc.mem_write(V11.TOUCH_SITE, struct.pack("<I", V11.TOUCH_ORIG))
    uc.mem_write(V11.SSCAN_SITE, struct.pack("<I", V11.SSCAN_ORIG))
    uc.mem_write(V11.FW4K_SITE, struct.pack("<II", V11.FW4K_ORIG0, V11.FW4K_ORIG1))
    uc.mem_write(V11.REC_LIMIT_SITE, struct.pack("<H", V11.REC_LIMIT_ORIG))
    uc.mem_write(V60.BR_CLAMP_SITE, struct.pack("<H", V60.BR_CLAMP_ORIG))

    uc.mem_write(V11.AE_ENTRY_VA, struct.pack("<HHHHI", 0x0600, 0x0100, 0x0500, 0x0000, V11.AE_SELF_PTR))
    uc.mem_write(V11.AE_FLASH1_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0100))
    uc.mem_write(V11.AE_FLASH2_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0300))
    uc.mem_write(V11.MTX_STATE_VA, struct.pack("<I", 2))
    uc.mem_write(V11.MENU_ON_VA, struct.pack("<I", 0))
    uc.mem_write(V11.CAMINFO_NVRAM_VA, struct.pack("<III", 428, 14286, 17))
    uc.mem_write(V11.REC_STATE_VA, struct.pack("<I", 0))
    uc.mem_write(V11.CAM_MODE_VA, struct.pack("<I", 1))
    uc.mem_write(V11.CAP_REC_VA, bytes([0x12, 1, 1, 0]))
    uc.mem_write(V11.SCREEN_CTX + 0x2C, struct.pack("<I", SURF_REC))
    uc.mem_write(SURF_REC, struct.pack("<IIHHHHII", 0, 0x097AA200, 1024, 768, 4096, 1, FB_A, FB_B))
    uc.mem_write(V11.DCACHE_CLEAN, struct.pack("<I", 0xE12FFF1E))
    uc.mem_write(V11.DCACHE_CLEAN_INV, struct.pack("<I", 0xE12FFF1E))

    vfs = HwFS() if hwfs else V50S.StreamVirtualFS()
    vfs.install(uc)
    if FONT_FILE:
        vfs.files[FONT_PATH] = FONT_FILE
    meta = {
        "dly_calls": 0, "stop_after_dly": 1, "card_present": 1,
        "ks_w0": 0, "ks_w1": 0, "ks_w2": 0, "ks_w3": 0,
        "sw30": 0x00000100,
        "bank1_dial": 0, "dial0": 0, "dial1": 0, "dial2": 0,
        "mirror": 0, "lut_orig_calls": 0,
    }

    def hook(u: Uc, addr: int, size: int, _ud) -> None:
        if addr in (V11.DCACHE_CLEAN, V11.DCACHE_CLEAN_INV):
            return
        if addr == V11.HELPER_VA:
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == V11.KEY_TARGET:
            u.mem_write(V11.KEY_STATE, struct.pack("<IIII", meta["ks_w0"], meta["ks_w1"], meta["ks_w2"], meta["ks_w3"]))
            b1 = meta["bank1_dial"]
            u.mem_write(V11.KEY_STATE + 0x10, struct.pack("<IIII", b1, b1, b1, b1))
            u.mem_write(V11.KEY_STATE + 0x30, struct.pack("<I", meta["sw30"]))
            u.mem_write(V11.KEY_STATE + 0x3C, struct.pack("<Bbbbbbb", 0x0D, meta["dial0"], 0, meta["dial1"], meta["dial2"], 1, 2))
            u.mem_write(V11.KEY_MIRROR_VA, struct.pack("<I", meta["mirror"]))
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == V11.TOUCH_TARGET:
            u.reg_write(UC_ARM_REG_R0, 1)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == V11.LUT_ORIG_RT:
            meta["lut_orig_calls"] += 1
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr in (V11.EGL_WAIT_CLIENT, V11.LOCK13_ACQ, V11.LOCK13_REL, V11.VIS_APPLY):
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == (V11.CARD_PRESENT_FN & ~1):
            u.reg_write(UC_ARM_REG_R0, meta["card_present"])
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == (V11.ACRE_TSK & ~1):
            u.mem_write(V11.TASK_PTR_ARR, struct.pack("<I", TCB_MOCK))
            u.mem_write(TCB_MOCK, struct.pack("<I", V11.THRD_MAGIC))
            u.mem_write(TCB_MOCK + 0xD8, struct.pack("<I", V11.BG_TASK_VA | 1))
            u.reg_write(UC_ARM_REG_R0, 1)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == (V11.DLY_TSK & ~1):
            meta["dly_calls"] += 1
            u.reg_write(UC_ARM_REG_PC, STOP_PC if meta["dly_calls"] >= meta["stop_after_dly"] else u.reg_read(UC_ARM_REG_LR))

    for _fn in (
        V11.HELPER_VA, V11.KEY_TARGET, V11.TOUCH_TARGET, V11.LUT_ORIG_RT,
        V11.EGL_WAIT_CLIENT, V11.LOCK13_ACQ, V11.LOCK13_REL, V11.VIS_APPLY,
        V11.CARD_PRESENT_FN & ~1, V11.ACRE_TSK & ~1, V11.DLY_TSK & ~1,
    ):
        uc.hook_add(UC_HOOK_CODE, hook, begin=_fn, end=_fn + 1)
    return uc, vfs, meta


def run_fn(uc: Uc, va: int, r0: int = 0, r1: int = 0, r2: int = 0, r3: int = 0,
           r4: int = 0, r5: int = 0, sl: int = 0, max_ins: int = 30_000_000) -> int:
    uc.reg_write(UC_ARM_REG_SP, 0x847F7000)
    uc.reg_write(UC_ARM_REG_R0, r0 & 0xFFFFFFFF)
    uc.reg_write(UC_ARM_REG_R1, r1 & 0xFFFFFFFF)
    uc.reg_write(UC_ARM_REG_R2, r2 & 0xFFFFFFFF)
    uc.reg_write(UC_ARM_REG_R3, r3 & 0xFFFFFFFF)
    uc.reg_write(UC_ARM_REG_R4, r4 & 0xFFFFFFFF)
    uc.reg_write(UC_ARM_REG_R5, r5 & 0xFFFFFFFF)
    uc.reg_write(UC_ARM_REG_R10, sl & 0xFFFFFFFF)
    uc.reg_write(UC_ARM_REG_LR, STOP_PC | 1)
    uc.emu_start(va | 1, STOP_PC, count=max_ins)
    return uc.reg_read(UC_ARM_REG_R0)


def press_key(uc: Uc, meta: dict, bit: int) -> None:
    meta["ks_w0"], meta["ks_w1"], meta["ks_w2"], meta["ks_w3"] = bit, bit, 0, 0
    run_fn(uc, V11.KEY_STUB_VA)
    meta["ks_w0"], meta["ks_w1"], meta["ks_w2"], meta["ks_w3"] = 0, 0, 0, bit
    run_fn(uc, V11.KEY_STUB_VA)
    meta["ks_w3"] = 0


def save_fb_png(raw: bytes, out_path: str, backdrop: bool = False) -> None:
    """Save 864x480 slice of 1024x768 OSD (LE [A, B, G, R]) as RGBA PNG."""
    w, h, stride = V11.VIEW_W, V11.VIEW_H, 4096
    rows = bytearray()
    for y in range(h):
        rows.append(0)
        off = y * stride
        by = (y * 180) // h
        for x in range(w):
            a, b, g, r = raw[off + x * 4:off + x * 4 + 4]
            if backdrop and a < 255:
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


def run_real_program_consumers(prog: bytes, uc_patched: Uc) -> None:
    """Execute REAL 03_program.bin sensor/encoder consumers directly on the RAM patched by vid_apply_v110!
    Uses 03_program.bin's native common-address view (0x03E80000..0x04800000), syncing the exact
    bytes written by vid_apply_v110 from uc_patched into the firmware image."""
    u = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    # 03_program.bin common view: code/data at 0x04000000 (program link base) AND common alias at 0x03E80000
    # Note: 0x04364998 / 0x0436DE8A / 0x0436DF5A / 0x0436DEE8 use common addresses for pointers inside tables
    # (0x046Cxxxx = link 0x0484xxxx, and 0x047C3800 = bridge NEWREC_VA 0x847C3800!).
    u.mem_map(0x03E00000, 0x01000000)                             # covers 0x03E80000..0x04DF0000 (common + link!)
    u.mem_map(0x05E00000, 0x00200000)                             # .data + scratch stack
    # Load program image at link base 0x04000000 (code executes at 0x04xxxxxx; table pointers are 0x046Cxxxx!)
    # Wait: in real G95 RAM, program executes at 0x03E80000+off (common) OR 0x83E80000+off (runtime).
    # Wait: code in 03_program.bin is linked at 0x04000000, while embedded table pointers inside 03_program.bin
    # are already relocated to common 0x03E80000 + off (so 0x046CAF38 = file off 0x84AF38, link 0x0484AF38)!
    # Map the whole 03_program.bin at common base 0x03E80000 (so 0x046Cxxxx = file 0x84xxxx!) AND copy code
    # needed at link base? Even better: execute at common VA (link - 0x180000) just like real hardware!
    u.mem_write(A.PROGRAM_RT_BASE - 0x80000000, prog)
    # Mirror patched bytes from uc_patched (runtime 0x83E80000+off -> common 0x03E80000+off, bridge 0x847Cxxxx -> 0x047Cxxxx)
    for rt_va, ln in (
        (V11.NEWREC_VA, 0x1C0),
        (V11.TIMING_ROW6_VA, 0x10),
        (V11.LVM33_MODE_VA, 4), (V11.LVM33_FPS_VA, 2), (V11.LVM33_FPS100_VA, 2),
        (V11.LVM33_AUX_VA, 4), (V11.LVM33_DRV_VA, 4),
        (V11.TBL1_ROW1_LVM_VA, 4), (V11.TBL21_ROW1_LVM_VA, 4),
    ):
        cm_va = rt_va - 0x80000000
        u.mem_write(cm_va, bytes(uc_patched.mem_read(rt_va, ln)))

    def call_prog(link_fn: int, r0=0, r1=0, r2=0, r3=0, arg4=None):
        cm_fn = link_fn - 0x180000
        sp = 0x05F80000
        if arg4 is not None:
            sp -= 8
            u.mem_write(sp, struct.pack("<I", arg4))
        u.reg_write(UC_ARM_REG_SP, sp)
        u.reg_write(UC_ARM_REG_R0, r0 & 0xFFFFFFFF)
        u.reg_write(UC_ARM_REG_R1, r1 & 0xFFFFFFFF)
        u.reg_write(UC_ARM_REG_R2, r2 & 0xFFFFFFFF)
        u.reg_write(UC_ARM_REG_R3, r3 & 0xFFFFFFFF)
        u.reg_write(UC_ARM_REG_LR, 0x05FF0001)
        u.emu_start(cm_fn | 1, 0x05FF0000, count=2_000_000)
        return u.reg_read(UC_ARM_REG_R0)

    # 1. Real 0x04364998(0x40000024) -> Mode 4 sensor state 0x1F!
    st = call_prog(0x04364998, 0x40000024)
    assert st == 0x1F, f"0x04364998(0x40000024) returned {st:#x}, want 0x1F"

    # 2. Real 0x0436DE8A(4, 2398, 0, &idx) -> rc=0, idx=6 (dead Row 6)!
    idx_out = 0x05F00000
    u.mem_write(idx_out, b"\xFF" * 16)
    rc = call_prog(0x0436DE8A, 4, 2398, 0, idx_out)
    idx = struct.unpack("<H", u.mem_read(idx_out, 2))[0]
    assert rc == 0 and idx == 6, f"0x0436DE8A(4, 2398): rc={rc}, idx={idx}"

    # 3. Real 0x0436DF5A(4, 2398, 0, &sub, 0) -> rc=0, sub == NEWSUB_CM (0x047C3840)!
    sub_out = 0x05F00100
    u.mem_write(sub_out, b"\x00" * 16)
    rc = call_prog(0x0436DF5A, 4, 2398, 0, sub_out, arg4=0)
    sub_ptr = struct.unpack("<I", u.mem_read(sub_out, 4))[0]
    assert rc == 0 and sub_ptr == V11.NEWSUB_CM, f"0x0436DF5A: rc={rc}, sub={sub_ptr:#x}"

    # 4. Real 0x0436DEE8(4, 2398, 0, out) -> rc=0, H=826 (+0x12), VD=4090 (+0x1C), L=861 (+0x38)!
    t_out = 0x05F00200
    u.mem_write(t_out, b"\x00" * 0x80)
    rc = call_prog(0x0436DEE8, 4, 2398, 0, t_out)
    h_val = struct.unpack("<H", u.mem_read(t_out + 0x12, 2))[0]
    vd_val = struct.unpack("<I", u.mem_read(t_out + 0x1C, 4))[0]
    l_val = struct.unpack("<H", u.mem_read(t_out + 0x38, 2))[0]
    assert rc == 0 and (h_val, l_val, vd_val) == (826, 861, 4090), (rc, h_val, l_val, vd_val)

    # 5. Real 0x041B5C04(r0={5280,3044,dw,dh,1,1}, r1=0, r2=out_rect) -> exact centered crop rects for all 3 tiers!
    in_s = 0x05F00300
    out_r = 0x05F00340
    for dw, dh, exp_rect in (
        (4608, 2592, (288, 648, 4608, 2592)),
        (4800, 2700, (192, 594, 4800, 2700)),
        (5184, 2920, (0, 484, 5184, 2920)),
    ):
        u.mem_write(in_s, struct.pack("<IIIIHH", 5280, 3044, dw, dh, 1, 1))
        u.mem_write(out_r, b"\x00" * 16)
        call_prog(0x041B5C04, in_s, 0, out_r)
        got_rect = struct.unpack("<4I", u.mem_read(out_r, 16))
        assert got_rect == exp_rect, f"0x041B5C04({dw}x{dh}): got {got_rect}, want {exp_rect}"

    # 6. Real 0x0427AC06(eng_id) switch lookup for 3:2 (0x32) + FHD30/24 50/100/200M!
    for eng_id, exp_w, exp_h, exp_br in (
        (0x32, 3504, 2336, 100_000_000),                          # Open Gate 3:2 23.976p 100M
        (0x54, 1920, 1088,  50_000_000),                          # FHD 30p 50M
        (0x52, 1920, 1088, 100_000_000),                          # FHD 30p 100M
        (0x4E, 1920, 1088, 200_000_000),                          # FHD 30p 200M ALL-I
        (0x69, 1920, 1088,  50_000_000),                          # FHD 24p 50M
        (0x68, 1920, 1088, 100_000_000),                          # FHD 24p 100M
        (0x66, 1920, 1088, 200_000_000),                          # FHD 24p 200M ALL-I
    ):
        ent = call_prog(0x0427AC06, eng_id)
        assert ent != 0, f"0x0427AC06({eng_id:#x}) returned NULL!"
        ew, eh = struct.unpack("<II", u.mem_read(ent + 0x20, 8))
        ebr = struct.unpack("<I", u.mem_read(ent + 0x18, 4))[0]
        assert (ew, eh, ebr) == (exp_w, exp_h, exp_br), f"eng {eng_id:#x} -> {(ew, eh, ebr)}, want {(exp_w, exp_h, exp_br)}"


def main() -> None:
    print("=== G95 NOVA v11.0-zh FULL SHIFT-LEFT & WYSIWYG VERIFICATION GATE ===")
    V11._sync_vas()
    global FONT_FILE
    sync_font_consts()

    # ---- Gate 1: Address lint + Tag lint + Header/CRC + Binary ISA + real 03_program.bin bytes ----
    subprocess.run([
        sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
        os.path.join(BASE, "g95-tools/g95_nova_v11_0_zh_build.py"),
        os.path.join(BASE, "g95-tools/g95_nova_v11_0_zh_verify.py"),
    ], check=True)
    subprocess.run([
        sys.executable, os.path.join(BASE, "g95-tools/g95_tag_lint.py"),
        os.path.join(BASE, "g95-tools/g95_nova_v11_0_zh_build.py"),
    ], check=True)

    assert len(set(V11._STATE_BYTES_V110.values())) == len(V11._STATE_BYTES_V110)
    assert all(0 <= v < V11.STATE_BYTES for v in V11._STATE_BYTES_V110.values())
    blob = open(V11.OUT, "rb").read()
    prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    assert len(blob) == V11.PLUGIN_SIZE <= 0x20000 and blob[:4] == b"G95P"
    tmp = bytearray(blob)
    tmp[0x14:0x18] = b"\x00\x00\x00\x00"
    assert struct.unpack_from("<I", blob, 0x14)[0] == (zlib.crc32(tmp) & 0xFFFFFFFF)
    n_ins = audit_binary_isa(blob)

    FONT_FILE = open(V11.OUT_FONT, "rb").read()
    assert len(FONT_FILE) == V11.FONT_HDR_BYTES + V11.FONT_BYTES == V11.FONT_FILE_BYTES
    _hdr = struct.unpack_from("<4sIIIII", FONT_FILE, 0)
    assert _hdr == (b"G95F", 1, V11.FONT_BYTES, V11.FONT_NGLYPHS, V11.FONT_CRC32, V11.FONT_CRC32), _hdr
    assert zlib.crc32(FONT_FILE[V11.FONT_HDR_BYTES:]) & 0xFFFFFFFF == V11.FONT_CRC32
    # Check last glyph slot is non-empty!
    _lastg = FONT_FILE[V11.FONT_HDR_BYTES + (V11.FONT_NGLYPHS - 1) * 144: V11.FONT_HDR_BYTES + V11.FONT_NGLYPHS * 144]
    assert any(_lastg), "last glyph slot empty!"
    assert FONT_FILE[V11.FONT_HDR_BYTES:] not in blob, "font leaked into plugin"
    assert not any(blob[V11.RESERVE_OFF:V11.FILMS_OFF]), "reserve not zero"
    assert PADS.pad_start(prog) == V11.PAD_FILE_OFF
    assert V11.STATE_MAGIC == int.from_bytes(b"NV11", "little")
    print(f"[PASS] Gate 1: Lint + Header/CRC + ISA ({n_ins} insns, 0 DIV) + Font ({V11.FONT_NGLYPHS} slots, {len(FONT_FILE)} B)")

    # ---- Gate 2: Cold/Warm Installer + Byte-Exact ID_LUT + ALL 8 Hooks (incl. 8B FW4K_SITE) ----
    uc, vfs, meta = make_sim(blob, prog, hwfs=True)
    run_fn(uc, V11.INST_VA)
    assert bytes(uc.mem_read(V11.FONT_VA, V11.FONT_BYTES)) == FONT_FILE[V11.FONT_HDR_BYTES:]
    assert struct.unpack("<II", uc.mem_read(V11.FONT_TAG_VA, 8)) == (V11.FONT_TAG_MAGIC, V11.FONT_CRC32)
    assert FONTLOG_PATH not in vfs.files
    expected_id = LSEL.pack_logical(COMP.identity())
    assert bytes(uc.mem_read(V11.ID_LUT_VA, V11.TABLE_BYTES)) == expected_id
    assert uc.mem_read(V11.STATE_VA + V11.S_FHD_MODE_B, 4) == b"\x00\x00\x00\x00"
    assert uc.mem_read(V11.STATE_VA + V11.S_FW4K_B, 1) == b"\x00"
    assert decode_thumb_bl(V11.KEY_SITE, struct.unpack("<I", uc.mem_read(V11.KEY_SITE, 4))[0]) == V11.KEY_STUB_VA
    assert decode_thumb_bl(V11.TOUCH_SITE, struct.unpack("<I", uc.mem_read(V11.TOUCH_SITE, 4))[0]) == V11.TOUCH_HOOK_VA
    assert decode_thumb_bl(V11.SSCAN_SITE, struct.unpack("<I", uc.mem_read(V11.SSCAN_SITE, 4))[0]) == V11.SSCAN_HOOK_VA
    fw0, fw1 = struct.unpack("<II", uc.mem_read(V11.FW4K_SITE, 8))
    assert decode_thumb_bl(V11.FW4K_SITE, fw0) == V11.FW4K_HOOK_VA and fw1 == V11.FW4K_NOPW, (hex(fw0), hex(fw1))
    # Cold boot zero-write check: Table[1][1], Row 6, LVM[33], M60, FHD30, FHD24 MUST remain stock!
    assert struct.unpack("<I", uc.mem_read(V11.TBL1_ROW1_LVM_VA, 4))[0] == 37
    assert struct.unpack("<I", uc.mem_read(V11.TBL21_ROW1_LVM_VA, 4))[0] == 37
    assert struct.unpack("<I", uc.mem_read(V11.LVM33_MODE_VA, 4))[0] == 0xFFFF
    # Warm reload clears S_PEEK_B and preserves hooks
    uc.mem_write(V11.STATE_VA + V11.S_PEEK_B, b"\x01")
    run_fn(uc, V11.INST_VA)
    assert uc.mem_read(V11.STATE_VA + V11.S_PEEK_B, 1) == b"\x00"
    assert struct.unpack("<II", uc.mem_read(V11.FW4K_SITE, 8)) == (fw0, fw1)
    print("[PASS] Gate 2: Cold/Warm Installer under HwFS + ID_LUT + all 8 hooks (incl. 8B FW4K_SITE) + zero-write cold boot")

    # ---- Gate 2b: Fail-Closed Font Matrix + 8-Hook Teardown (Gate V11-E part 1) ----
    _SITES = (
        (V11.KEY_SITE, V11.KEY_ORIG), (V11.FUNNEL_SITE, V11.FUNNEL_ORIG),
        (V11.LIVE_HOOK, V11.LIVE_ORIG), (V11.STILL_HOOK, V11.STILL_ORIG),
        (V11.VIS_SITE, V11.VIS_ORIG), (V11.TOUCH_SITE, V11.TOUCH_ORIG),
        (V11.SSCAN_SITE, V11.SSCAN_ORIG),
        (V11.FW4K_SITE, V11.FW4K_ORIG0), (V11.FW4K_SITE + 4, V11.FW4K_ORIG1),
    )
    _armed = {site: struct.unpack("<I", uc.mem_read(site, 4))[0] for site, _ in _SITES}
    assert all(w != o for (s, o), w in zip(_SITES, _armed.values()))

    u2, v2, _ = make_sim(blob, prog, hwfs=True)
    v2.files.pop(FONT_PATH, None)
    for site, word in _armed.items():
        u2.mem_write(site, struct.pack("<I", word))
    u2.mem_write(V11.STATE_VA + V2.S_MAGIC, struct.pack("<I", 0x4E564137))  # stale r12 magic
    _sync = [0]
    u2.hook_add(UC_HOOK_CODE, lambda u_, a_, s_, d_: _sync.__setitem__(0, _sync[0] + 1), begin=V11.HELPER_VA, end=V11.HELPER_VA + 1)
    run_fn(u2, V11.INST_VA)
    for site, orig in _SITES:
        assert struct.unpack("<I", u2.mem_read(site, 4))[0] == orig, f"teardown missed @{site:#x}"
    assert _sync[0] == 1, f"sync broadcast {_sync[0]}x"
    assert struct.unpack("<4sI", v2.files[FONTLOG_PATH][:8]) == (b"FNTE", 2)
    # Corrupt CRC -> refused
    bad = bytearray(FONT_FILE); bad[V11.FONT_HDR_BYTES + 4096] ^= 0xA5
    u3, v3, _ = make_sim(blob, prog, hwfs=True)
    v3.files[FONT_PATH] = bytes(bad)
    run_fn(u3, V11.INST_VA)
    for site, orig in _SITES:
        assert struct.unpack("<I", u3.mem_read(site, 4))[0] == orig
    assert struct.unpack("<4sI", v3.files[FONTLOG_PATH][:8]) == (b"FNTE", 5)
    print("[PASS] Gate 2b / V11-E(1): Fail-closed font matrix restores all 8 hooks (incl. 8B FW4K_SITE) + SMP sync")

    # ---- Gate Q & Gate L: HwFS reproduces r10 bug AND v11.0 loads A:\G95LUTS.BIN cleanly ----
    _CAMLOG = bytes.fromhex("464e54450500000015cfacf0474b9067" + "ffffffff" * 3 + "00000000")
    r10_img = open(R10_SNAPSHOT, "rb").read()
    assert hashlib.sha256(r10_img).hexdigest() == R10_SHA
    uq, vq, _ = make_sim(r10_img, prog, hwfs=True)
    vq.files[FONT_PATH] = open(os.path.join(os.path.dirname(R10_SNAPSHOT), "G95FONT.BIN"), "rb").read()
    run_fn(uq, V10R.INST_VA)
    assert vq.files.get(FONTLOG_PATH) == _CAMLOG

    _pk_path = os.path.join(SCRATCH_DIR, "_gate_l_pack.bin")
    V50S.PACK.write_pack(_pk_path, V50S.PACK.default_slots())
    _pk = bytearray(open(_pk_path, "rb").read())
    _pk[0x10] = 5
    struct.pack_into("<I", _pk, 64, 0x11223344)
    os.remove(_pk_path)
    ul, vl, _ = make_sim(blob, prog, hwfs=True)
    vl.files["A:\\G95LUTS.BIN"] = bytes(_pk)
    assert run_fn(ul, V11.LUT_READ_VA) == 1
    assert struct.unpack("<I", ul.mem_read(V11.FILMS_VA, 4))[0] == 0x11223344
    assert ul.mem_read(V11.STATE_VA + V11.S_EXT_LUTS_B, 1)[0] == 1
    print("[PASS] Gate Q + L: HwFS reproduces r10 bug byte-for-byte; v11.0 loads font & A:\\G95LUTS.BIN via LOWBUF")

    # ---- Gate V11-A: fw4k_hook_v110 + Real 03_program.bin 0x041B51E8..0x041B51F8 ----
    SL_MOCK = 0x06241000
    OUT_WH = 0x06241100
    uc.mem_write(SL_MOCK + 0x24, struct.pack("<I", 33))
    # Test direct hook call: magic mismatch, S_VID_MODE_B!=0, sl==0, [sl+0x24]==36 (4K 30p), tiers 0..3, reg preservation, APSR Z!
    for r5_val in (5, 6):
        for fw_mode, vid_mode, lvm_id, exp_w, exp_h in (
            (0, 0, 33, 4128, 2322),
            (1, 0, 33, 4608, 2592),
            (2, 0, 33, 4800, 2700),
            (3, 0, 33, 5184, 2920),
            (4, 0, 33, 4128, 2322),                               # out-of-range fail-closed
            (3, 1, 33, 4128, 2322),                               # mutual exclusion with 4:3
            (3, 2, 33, 4128, 2322),                               # mutual exclusion with C4K
            (3, 3, 33, 4128, 2322),                               # mutual exclusion with 3:2
            (3, 0, 36, 4128, 2322),                               # 4K 30p untouched!
            (3, 0, 37, 4128, 2322),                               # stock LVM 37 untouched!
        ):
            uc.mem_write(V11.STATE_VA + V11.S_FW4K_B, bytes([fw_mode]))
            uc.mem_write(V11.STATE_VA + V11.S_VID_MODE_B, bytes([vid_mode]))
            uc.mem_write(SL_MOCK + 0x24, struct.pack("<I", lvm_id))
            uc.reg_write(UC_ARM_REG_R6, 0xCAFE0006)
            uc.reg_write(UC_ARM_REG_R7, 0xCAFE0007)
            uc.reg_write(UC_ARM_REG_R8, 0xCAFE0008)
            uc.reg_write(UC_ARM_REG_R9, 0xCAFE0009)
            uc.reg_write(UC_ARM_REG_R11, 0xCAFE000B)
            r0_out = run_fn(uc, V11.FW4K_HOOK_VA, r0=0x12345678, r4=OUT_WH, r5=r5_val, sl=SL_MOCK)
            got_w = uc.reg_read(UC_ARM_REG_R2)
            got_h = uc.reg_read(UC_ARM_REG_R1)
            z_flag = (uc.reg_read(UC_ARM_REG_CPSR) >> 30) & 1
            assert (got_w, got_h) == (exp_w, exp_h), (fw_mode, vid_mode, lvm_id, got_w, got_h)
            assert r0_out == 0x12345678, "r0 clobbered!"
            assert uc.reg_read(UC_ARM_REG_R4) == OUT_WH and uc.reg_read(UC_ARM_REG_R5) == r5_val
            assert [uc.reg_read(r) for r in (UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R11)] == [
                0xCAFE0006, 0xCAFE0007, 0xCAFE0008, 0xCAFE0009, 0xCAFE000B]
            assert z_flag == (1 if r5_val == 6 else 0), f"APSR Z flag broken for r5={r5_val}: Z={z_flag}"
    # Also test sl == 0 -> stock 4128x2322 without faulting
    uc.mem_write(V11.STATE_VA + V11.S_FW4K_B, b"\x03")
    uc.mem_write(V11.STATE_VA + V11.S_VID_MODE_B, b"\x00")
    run_fn(uc, V11.FW4K_HOOK_VA, r0=0, r4=OUT_WH, r5=5, sl=0)
    assert (uc.reg_read(UC_ARM_REG_R2), uc.reg_read(UC_ARM_REG_R1)) == (4128, 2322)
    # Execute REAL patched site 0x041B51E8..0x041B51F8 (cmp r5,#6; bl fw4k_hook_v110; nop.w; beq +8; strd r2,r1,[r4])!
    uc.mem_write(SL_MOCK + 0x24, struct.pack("<I", 33))
    uc.mem_write(OUT_WH, b"\x00" * 8)
    uc.reg_write(UC_ARM_REG_SP, 0x847F7000)
    uc.reg_write(UC_ARM_REG_R4, OUT_WH)
    uc.reg_write(UC_ARM_REG_R5, 5)
    uc.reg_write(UC_ARM_REG_R10, SL_MOCK)
    uc.emu_start(A.program_link_to_runtime(0x041B51E8) | 1, A.program_link_to_runtime(0x041B51F8), count=1000)
    assert struct.unpack("<II", uc.mem_read(OUT_WH, 8)) == (5184, 2920)
    uc.mem_write(V11.STATE_VA + V11.S_FW4K_B, b"\x00")
    print("[PASS] Gate V11-A: fw4k_hook_v110 (all tiers, guards, ABI, APSR cmp r5,#6, real 0x041B51E8 site)")

    # ---- Gate V11-B: vid_apply_v110 Stage 8 Mode 4 + REAL 03_program.bin sensor consumers ----
    uc.mem_write(V11.STATE_VA + V11.S_VID_MODE_B, b"\x00")
    uc.mem_write(V11.STATE_VA + V11.S_FW4K_B, b"\x01")
    run_fn(uc, V11.VID_APPLY_VA)
    assert struct.unpack("<I", uc.mem_read(V11.TBL1_ROW1_LVM_VA, 4))[0] == 33
    assert struct.unpack("<I", uc.mem_read(V11.TBL21_ROW1_LVM_VA, 4))[0] == 33
    assert struct.unpack("<3I", uc.mem_read(V11.TIMING_ROW6_VA, 12)) == (4, 2398, V11.NEWREC_CM)
    assert struct.unpack("<I", uc.mem_read(V11.LVM33_MODE_VA, 4))[0] == 4
    assert struct.unpack("<H", uc.mem_read(V11.LVM33_FPS_VA, 2))[0] == 24
    assert struct.unpack("<H", uc.mem_read(V11.LVM33_FPS100_VA, 2))[0] == 2398
    assert struct.unpack("<I", uc.mem_read(V11.LVM33_AUX_VA, 4))[0] == 3
    assert struct.unpack("<I", uc.mem_read(V11.LVM33_DRV_VA, 4))[0] == 0x40000024
    # Verify NEWREC fields & CRITICAL NEWSUB +0x2A == 0x0180 preservation + all 11 RATE11_OFFS!
    nr = uc.mem_read(V11.NEWREC_VA, 0x3C)
    assert struct.unpack_from("<I", nr, 0)[0] == 0xFFF70000
    assert struct.unpack_from("<HHH", nr, 8) == (826, 861, 4090)
    assert struct.unpack_from("<I", nr, 0x1C)[0] == V11.NEWSUB_CM
    ns = uc.mem_read(V11.NEWSUB_VA, 0x154)
    sub4_orig = prog[0x0484934C - 0x04000000:0x0484934C - 0x04000000 + 0x154]
    subb_orig = prog[0x0484AD30 - 0x04000000:0x0484AD30 - 0x04000000 + 0x154]
    assert struct.unpack_from("<H", ns, 0x2A)[0] == 0x0180, "BUG: +0x2A clobbered!"
    for off in range(0, 0x154, 2):
        got_h = struct.unpack_from("<H", ns, off)[0]
        exp_h = struct.unpack_from("<H", subb_orig if off in V11.RATE11_OFFS else sub4_orig, off)[0]
        assert got_h == exp_h, f"NEWSUB mismatch at +{off:#x}: got {got_h:#x}, want {exp_h:#x}"
    # Execute REAL 03_program.bin consumers on the patched RAM!
    run_real_program_consumers(prog, uc)
    # Restore OFF -> exact original bytes!
    uc.mem_write(V11.STATE_VA + V11.S_FW4K_B, b"\x00")
    run_fn(uc, V11.VID_APPLY_VA)
    assert struct.unpack("<I", uc.mem_read(V11.TBL1_ROW1_LVM_VA, 4))[0] == 37
    assert struct.unpack("<I", uc.mem_read(V11.TBL21_ROW1_LVM_VA, 4))[0] == 37
    assert struct.unpack("<3I", uc.mem_read(V11.TIMING_ROW6_VA, 12)) == (9, 3996, V11.REC_9_3996_CM)
    assert struct.unpack("<I", uc.mem_read(V11.LVM33_MODE_VA, 4))[0] == 0xFFFF
    assert struct.unpack("<H", uc.mem_read(V11.LVM33_FPS_VA, 2))[0] == 0xFFFF
    assert struct.unpack("<H", uc.mem_read(V11.LVM33_FPS100_VA, 2))[0] == 0xFFFF
    assert struct.unpack("<I", uc.mem_read(V11.LVM33_AUX_VA, 4))[0] == 0xFFFF
    assert struct.unpack("<I", uc.mem_read(V11.LVM33_DRV_VA, 4))[0] == 0xFFFF
    print("[PASS] Gate V11-B: Mode-4 atomic NEWREC/NEWSUB (+0x2A=0x0180, 11 rate offs) + REAL 03_program.bin consumers + restore")

    # ---- Gate V11-C & V11-D: Full-FPS FHD (60/30/24p) + Open Gate 3:2/4:3/C4K + REC guard + Mutual Exclusion ----
    qid6e_va = A.program_link_to_runtime(0x045EE640)
    qid6e_orig = bytes(uc.mem_read(qid6e_va, 0x3C))
    for mode in range(4):
        uc.mem_write(V11.STATE_VA + V11.S_FHD_MODE_B, bytes([mode]))
        run_fn(uc, V11.VID_APPLY_VA)
        for row_va, profs, nm in (
            (V11.M60_ROW_VA, V11.M60_PROFILES, "M60"),
            (V11.FHD30_ROW_VA, V11.FHD30_PROFILES, "FHD30"),
            (V11.FHD24_ROW_VA, V11.FHD24_PROFILES, "FHD24"),
        ):
            row = struct.unpack("<15I", uc.mem_read(row_va, 0x3C))
            assert row[1] == 1, f"{nm} mode {mode}: w1 changed to {row[1]}"
            assert (row[6], row[7], row[11], row[12]) == profs[mode], f"{nm} mode {mode}: {(row[6], row[7], row[11], row[12])}"
        assert bytes(uc.mem_read(qid6e_va, 0x3C)) == qid6e_orig, "qid=0x6e (120p HSV) modified!"
    uc.mem_write(V11.STATE_VA + V11.S_FHD_MODE_B, b"\x00")
    run_fn(uc, V11.VID_APPLY_VA)
    # Test all 4 S_VID_MODE_B states (0=16:9, 1=4:3, 2=C4K, 3=3:2)!
    for vm, exp in (
        (1, (0x06, 0x33, 0x2000, 0xD1DD, 0x2405, 5, 1000)),       # 4:3 3328
        (2, (0x04, 0x1C, 0x2002, 0xD1F5, 0x2408, 6, 1001)),       # C4K 4096
        (3, (0x07, 0x32, 0x2001, 0xD1E3, 0x2404, 5, 1000)),       # 3:2 3504
        (0, (0x08, 0x31, 0x2002, 0xD1E9, 0x2403, 5, 1000)),       # Stock 16:9
    ):
        uc.mem_write(V11.STATE_VA + V11.S_VID_MODE_B, bytes([vm]))
        run_fn(uc, V11.VID_APPLY_VA)
        got = (
            struct.unpack("<I", uc.mem_read(V11.Q23_ROW_VA + 0x20, 4))[0],
            struct.unpack("<I", uc.mem_read(V11.Q23_ROW_VA + 0x2C, 4))[0],
            struct.unpack("<H", uc.mem_read(V11.CAP_ASP_SITE, 2))[0],
            struct.unpack("<H", uc.mem_read(V11.CAP_WIN_SITE, 2))[0],
            struct.unpack("<H", uc.mem_read(V11.ENC_RES_SITE, 2))[0],
            struct.unpack("<I", uc.mem_read(V11.C4K_TBL1_VA + 0x18, 4))[0],
            struct.unpack("<I", uc.mem_read(V11.C4K_TBL1_VA + 0x3C, 4))[0],
        )
        assert got == exp, f"S_VID_MODE_B={vm}: got {tuple(hex(x) for x in got)}, want {tuple(hex(x) for x in exp)}"
        assert struct.unpack("<I", uc.mem_read(V11.Q23_ROW_VA + 0x30, 4))[0] == exp[1]
    # Recording guard blocks Stages 2-8 (including FHD30/24, 3:2, Mode 4)!
    uc.mem_write(V11.REC_STATE_VA, struct.pack("<I", 1))
    uc.mem_write(V11.STATE_VA + V11.S_FHD_MODE_B, b"\x03")
    uc.mem_write(V11.STATE_VA + V11.S_VID_MODE_B, b"\x03")
    uc.mem_write(V11.STATE_VA + V11.S_FW4K_B, b"\x03")
    run_fn(uc, V11.VID_APPLY_VA)
    assert struct.unpack("<I", uc.mem_read(V11.M60_ROW_VA + 0x18, 4))[0] == 28_000_000
    assert struct.unpack("<I", uc.mem_read(V11.FHD30_ROW_VA + 0x18, 4))[0] == 21_000_000
    assert struct.unpack("<I", uc.mem_read(V11.FHD24_ROW_VA + 0x18, 4))[0] == 21_000_000
    assert struct.unpack("<I", uc.mem_read(V11.Q23_ROW_VA + 0x2C, 4))[0] == 0x31
    assert struct.unpack("<I", uc.mem_read(V11.TBL1_ROW1_LVM_VA, 4))[0] == 37
    uc.mem_write(V11.REC_STATE_VA, struct.pack("<I", 0))
    uc.mem_write(V11.STATE_VA + V11.S_FHD_MODE_B, b"\x00")
    uc.mem_write(V11.STATE_VA + V11.S_VID_MODE_B, b"\x00")
    uc.mem_write(V11.STATE_VA + V11.S_FW4K_B, b"\x00")
    print("[PASS] Gate V11-C/D: Full-FPS FHD (60/30/24p, qid=0x6e untouched) + Open Gate 3:2/4:3/C4K + REC guard")

    # ---- Gate 4: bg_task REC guard ----
    uc.mem_write(V11.BG_CFG_GEN_VA, struct.pack("<I", 5))
    uc.mem_write(V11.BG_SAVED_GEN_VA, struct.pack("<I", 4))
    uc.mem_write(V11.BG_LAST_KEY_VA, struct.pack("<I", 0))
    uc.mem_write(V11.STATE_VA + V2.S_SCANS, struct.pack("<I", 100))
    uc.mem_write(V11.REC_STATE_VA, struct.pack("<I", 1))
    meta["dly_calls"], meta["stop_after_dly"] = 0, 2
    run_fn(uc, V11.BG_TASK_VA)
    assert struct.unpack("<I", uc.mem_read(V11.BG_SAVED_GEN_VA, 4))[0] == 4
    uc.mem_write(V11.REC_STATE_VA, struct.pack("<I", 0))
    meta["dly_calls"], meta["stop_after_dly"] = 0, 2
    run_fn(uc, V11.BG_TASK_VA)
    assert struct.unpack("<I", uc.mem_read(V11.BG_SAVED_GEN_VA, 4))[0] == 5
    uc.mem_write(V11.BG_UI_REQ_GEN_VA, struct.pack("<I", 0))
    uc.mem_write(V11.BG_UI_SEEN_GEN_VA, struct.pack("<I", 0))
    print("[PASS] Gate 4: bg_task REC guard PASS")

    # ---- Gate 5: Synchro Scan real 03_program.bin ----
    tb = bytearray(0x40)
    struct.pack_into("<H", tb, 0x00, 825)
    struct.pack_into("<H", tb, 0x04, 3276)
    struct.pack_into("<H", tb, 0x0C, 2)
    struct.pack_into("<H", tb, 0x0E, 3274)
    struct.pack_into("<H", tb, 0x12, 1)
    struct.pack_into("<I", tb, 0x20, 81000)
    struct.pack_into("<H", tb, 0x30, 2)
    uc.mem_write(TIMING_MOCK, bytes(tb))
    idx_503 = [i for i, (lbl, _) in enumerate(V11.SSCAN_ENTRIES) if lbl == "1/50.3s"][0]
    uc.mem_write(V11.STATE_VA + V11.S_SSCAN_IDX_B, b"\x00")
    assert run_fn(uc, V11.SSCAN_HOOK_VA, r0=20_000_000, r1=TIMING_MOCK, r4=TIMING_MOCK, r5=1445) == 1963
    uc.mem_write(V11.STATE_VA + V11.S_SSCAN_IDX_B, bytes([idx_503]))
    uc.mem_write(V11.CAP_REC_VA, bytes([0x12, 1, 1, 0]))
    uc.mem_write(V11.CAM_MODE_VA, struct.pack("<I", 1))
    assert run_fn(uc, V11.SSCAN_HOOK_VA, r0=20_000_000, r1=TIMING_MOCK, r4=TIMING_MOCK, r5=1445) == 1951
    uc.mem_write(V11.STATE_VA + V11.S_SSCAN_IDX_B, b"\x00")
    print("[PASS] Gate 5: sscan_hook real 03_program.bin (1963 -> 1951 lines) PASS")

    # ---- Gate 6 + Key-Driven Mutual Exclusion + Reset All + Peek Sandbox + WYSIWYG PNG Suite ----
    uc.mem_write(V11.STATE_VA + V2.S_SW30, struct.pack("<I", 0x100 & V11.SW30_MASK))
    # Short-press MENU 3-scan waveform
    for s in range(3):
        meta["ks_w0"], meta["ks_w1"], meta["ks_w2"], meta["ks_w3"] = 0x10, (0x10 if s == 0 else 0), 0, 0
        run_fn(uc, V11.KEY_STUB_VA)
        assert struct.unpack("<IIII", uc.mem_read(V11.KEY_STATE, 16)) == (0, 0, 0, 0)
    meta["ks_w0"], meta["ks_w1"], meta["ks_w2"], meta["ks_w3"] = 0, 0, 0, 0x10
    run_fn(uc, V11.KEY_STUB_VA)
    assert struct.unpack("<IIII", uc.mem_read(V11.KEY_STATE, 16)) == (0x10, 0x10, 0, 0)
    meta["ks_w3"] = 0
    for exp in ((0x10, 0, 0, 0), (0, 0, 0, 0x10), (0, 0, 0, 0)):
        run_fn(uc, V11.KEY_STUB_VA)
        assert struct.unpack("<IIII", uc.mem_read(V11.KEY_STATE, 16)) == exp

    # Open Menu -> Page 0 Home PNG
    uc.mem_write(V11.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    uc.mem_write(V11.STATE_VA + V2.S_PAGE, struct.pack("<I", 0))
    uc.mem_write(V11.STATE_VA + V2.S_ROW, struct.pack("<I", 1))
    run_fn(uc, V11.REDRAW_VA, r0=1)
    save_fb_png(bytes(uc.mem_read(FB_A, 480 * 4096)), os.path.join(SCRATCH_DIR, "wysiwyg_v110_home.png"))

    # Page 2 Video: key-driven mutual exclusion between Row 2 (4K 画幅) and Row 3 (4K 无切幅)!
    uc.mem_write(V11.STATE_VA + V2.S_PAGE, struct.pack("<I", 2))
    uc.mem_write(V11.STATE_VA + V2.S_ROW, struct.pack("<I", 0))
    # Cycle Row 0 FHD -> 3 (200M ALL-I)
    for want in (1, 2, 3):
        press_key(uc, meta, 0x02)
        assert uc.mem_read(V11.STATE_VA + V11.S_FHD_MODE_B, 1)[0] == want
    assert struct.unpack("<I", uc.mem_read(V11.M60_ROW_VA + 0x18, 4))[0] == 200_000_000
    assert struct.unpack("<I", uc.mem_read(V11.FHD30_ROW_VA + 0x18, 4))[0] == 200_000_000
    assert struct.unpack("<I", uc.mem_read(V11.FHD24_ROW_VA + 0x18, 4))[0] == 200_000_000
    run_fn(uc, V11.REDRAW_VA, r0=1)
    save_fb_png(bytes(uc.mem_read(FB_A, 480 * 4096)), os.path.join(SCRATCH_DIR, "wysiwyg_v110_video_fhd200.png"))

    # Row 2 (4K 画幅): cycle 0 -> 1 (4:3) -> 2 (C4K) -> 3 (3:2)!
    uc.mem_write(V11.STATE_VA + V2.S_ROW, struct.pack("<I", 2))
    for want in (1, 2, 3):
        press_key(uc, meta, 0x02)
        assert uc.mem_read(V11.STATE_VA + V11.S_VID_MODE_B, 1)[0] == want
    assert struct.unpack("<H", uc.mem_read(V11.ENC_RES_SITE, 2))[0] == 0x2404
    run_fn(uc, V11.REDRAW_VA, r0=1)
    save_fb_png(bytes(uc.mem_read(FB_A, 480 * 4096)), os.path.join(SCRATCH_DIR, "wysiwyg_v110_video_og32.png"))

    # Now switch to Row 3 (4K 无切幅): press RIGHT -> S_FW4K_B=1, MUST auto-clear S_VID_MODE_B=0 & restore 16:9 + enable LVM 33!
    uc.mem_write(V11.STATE_VA + V2.S_ROW, struct.pack("<I", 3))
    press_key(uc, meta, 0x02)                                     # 0 -> 1 (1.12X 4608)
    assert uc.mem_read(V11.STATE_VA + V11.S_FW4K_B, 1)[0] == 1
    assert uc.mem_read(V11.STATE_VA + V11.S_VID_MODE_B, 1)[0] == 0, "Mutual exclusion failed: S_VID_MODE_B not cleared!"
    assert struct.unpack("<H", uc.mem_read(V11.ENC_RES_SITE, 2))[0] == 0x2403
    assert struct.unpack("<I", uc.mem_read(V11.TBL1_ROW1_LVM_VA, 4))[0] == 33
    press_key(uc, meta, 0x02)                                     # 1 -> 2 (1.08X 4800)
    press_key(uc, meta, 0x02)                                     # 2 -> 3 (1.00X 5184)
    assert uc.mem_read(V11.STATE_VA + V11.S_FW4K_B, 1)[0] == 3
    run_fn(uc, V11.REDRAW_VA, r0=1)
    save_fb_png(bytes(uc.mem_read(FB_A, 480 * 4096)), os.path.join(SCRATCH_DIR, "wysiwyg_v110_video_fw4k.png"))

    # Reverse mutual exclusion: press Row 2 RIGHT while S_FW4K_B==3 -> S_VID_MODE_B=1, S_FW4K_B=0, LVM restored to 37!
    uc.mem_write(V11.STATE_VA + V2.S_ROW, struct.pack("<I", 2))
    press_key(uc, meta, 0x02)
    assert uc.mem_read(V11.STATE_VA + V11.S_VID_MODE_B, 1)[0] == 1
    assert uc.mem_read(V11.STATE_VA + V11.S_FW4K_B, 1)[0] == 0, "Reverse mutual exclusion failed: S_FW4K_B not cleared!"
    assert struct.unpack("<I", uc.mem_read(V11.TBL1_ROW1_LVM_VA, 4))[0] == 37

    # Row 4 Synchro Scan PNG
    uc.mem_write(V11.STATE_VA + V2.S_ROW, struct.pack("<I", 4))
    uc.mem_write(V11.STATE_VA + V11.S_SSCAN_IDX_B, bytes([idx_503]))
    run_fn(uc, V11.REDRAW_VA, r0=1)
    save_fb_png(bytes(uc.mem_read(FB_A, 480 * 4096)), os.path.join(SCRATCH_DIR, "wysiwyg_v110_video_sscan.png"))

    # Page 5 Row 2 Reset All clears EVERYTHING (incl. S_FW4K_B!) and restores stock tables!
    uc.mem_write(V11.STATE_VA + V2.S_ROW, struct.pack("<I", 3))
    press_key(uc, meta, 0x02)                                     # re-enable FW4K=1 before reset
    assert uc.mem_read(V11.STATE_VA + V11.S_FW4K_B, 1)[0] == 1 and struct.unpack("<I", uc.mem_read(V11.TBL1_ROW1_LVM_VA, 4))[0] == 33
    uc.mem_write(V11.STATE_VA + V2.S_PAGE, struct.pack("<I", 5))
    uc.mem_write(V11.STATE_VA + V2.S_ROW, struct.pack("<I", 2))
    press_key(uc, meta, 0x10)
    assert uc.mem_read(V11.STATE_VA + V11.S_FW4K_B, 1)[0] == 0
    assert uc.mem_read(V11.STATE_VA + V11.S_VID_MODE_B, 1)[0] == 0
    assert uc.mem_read(V11.STATE_VA + V11.S_FHD_MODE_B, 1)[0] == 0
    assert uc.mem_read(V11.STATE_VA + V11.S_SSCAN_IDX_B, 1)[0] == 0
    assert struct.unpack("<I", uc.mem_read(V11.TBL1_ROW1_LVM_VA, 4))[0] == 37
    assert struct.unpack("<I", uc.mem_read(V11.M60_ROW_VA + 0x18, 4))[0] == 28_000_000
    assert struct.unpack("<I", uc.mem_read(V11.FHD30_ROW_VA + 0x18, 4))[0] == 21_000_000
    assert struct.unpack("<I", uc.mem_read(V11.FHD24_ROW_VA + 0x18, 4))[0] == 21_000_000

    # Peek Single + Dual + Dual-OFF PNGs (verify 12 px spacing polish + sandbox restore + Playback mute!)
    uc.mem_write(V11.STATE_VA + V2.S_PAGE, struct.pack("<I", 1))
    uc.mem_write(V11.STATE_VA + V2.S_ROW, struct.pack("<I", 1))
    uc.mem_write(V11.STATE_VA + V2.S_FILM, struct.pack("<I", 4))  # 柯达胶片 Portra 400 etc.
    uc.mem_write(V11.STATE_VA + V2.S_LUT_ON, struct.pack("<I", 1))
    uc.mem_write(V11.STATE_VA + V2.S_STRENGTH, struct.pack("<I", 8))
    uc.mem_write(V11.STATE_VA + V11.S_LUT2_FILM_B, bytes([2]))
    uc.mem_write(V11.STATE_VA + V11.S_LUT2_STR_B, bytes([5]))
    run_fn(uc, V11.REDRAW_VA, r0=1)
    save_fb_png(bytes(uc.mem_read(FB_A, 480 * 4096)), os.path.join(SCRATCH_DIR, "wysiwyg_v110_page1_film.png"))
    press_key(uc, meta, 0x40)                                     # DISP -> Peek Single Tab
    assert uc.mem_read(V11.STATE_VA + V11.S_PEEK_B, 1) == b"\x01"
    assert uc.mem_read(V11.STATE_VA + V11.S_FW4K_B, 1) == b"\x00", "DISP Peek clobbered S_FW4K_B!"
    assert bytes(uc.mem_read(FB_A, 408 * 4096)) == b"\x00" * (408 * 4096)
    save_fb_png(bytes(uc.mem_read(FB_A, 480 * 4096)), os.path.join(SCRATCH_DIR, "wysiwyg_v110_peek_single.png"), backdrop=True)
    press_key(uc, meta, 0x10)                                     # MENU -> Peek Dual Tab
    assert uc.mem_read(V11.STATE_VA + V11.S_LUT_TAB_B, 1) == b"\x01"
    save_fb_png(bytes(uc.mem_read(FB_A, 480 * 4096)), os.path.join(SCRATCH_DIR, "wysiwyg_v110_peek_dual.png"), backdrop=True)
    # Sandbox check: change film in Peek, exit with LEFT -> restored!
    press_key(uc, meta, 0x08)
    assert uc.mem_read(V11.STATE_VA + V11.S_LUT2_FILM_B, 1)[0] == 3
    press_key(uc, meta, 0x01)
    assert uc.mem_read(V11.STATE_VA + V11.S_PEEK_B, 1) == b"\x00"
    assert uc.mem_read(V11.STATE_VA + V11.S_LUT2_FILM_B, 1)[0] == 2
    # Playback mailbox mute while menu open
    uc.mem_write(V11.KEY_MIRROR_VA, struct.pack("<I", 0x200))
    meta["mirror"] = 0x221
    meta["ks_w0"], meta["ks_w1"], meta["ks_w2"], meta["ks_w3"] = 0, 0, 0, 0x20
    run_fn(uc, V11.KEY_STUB_VA)
    assert struct.unpack("<I", uc.mem_read(V11.KEY_MIRROR_VA, 4))[0] == 0x200
    meta["ks_w3"], meta["mirror"] = 0, 0
    # Page 1 Row 4 off-stack-strength no-op
    uc.mem_write(V11.STATE_VA + V2.S_ROW, struct.pack("<I", 4))
    uc.mem_write(V11.STATE_VA + V11.S_LUT2_STR_B, b"\x00")
    press_key(uc, meta, 0x02)
    assert uc.mem_read(V11.STATE_VA + V11.S_LUT2_STR_B, 1) == b"\x00"
    # Page 4 Exposure PNG (verify 5-row page does not fall into dr_peek)
    uc.mem_write(V11.STATE_VA + V2.S_PAGE, struct.pack("<I", 4))
    uc.mem_write(V11.STATE_VA + V2.S_ROW, struct.pack("<I", 0))
    run_fn(uc, V11.REDRAW_VA, r0=1)
    assert struct.unpack("<I", uc.mem_read(FB_A + 408 * 4096 + 100 * 4, 4))[0] != V3.COL_AMBER
    save_fb_png(bytes(uc.mem_read(FB_A, 480 * 4096)), os.path.join(SCRATCH_DIR, "wysiwyg_v110_page4_exp.png"))
    # Page 5 About PNG (shows NOVA V11.0!)
    uc.mem_write(V11.STATE_VA + V2.S_PAGE, struct.pack("<I", 5))
    uc.mem_write(V11.STATE_VA + V2.S_ROW, struct.pack("<I", 4))
    run_fn(uc, V11.REDRAW_VA, r0=1)
    save_fb_png(bytes(uc.mem_read(FB_A, 480 * 4096)), os.path.join(SCRATCH_DIR, "wysiwyg_v110_page5_about.png"))

    # ---- Gate 7: LUT stub + Playback bypass ----
    uc.mem_write(V11.STATE_VA + V2.S_LUT_ON, struct.pack("<I", 1))
    uc.mem_write(V11.STATE_VA + V2.S_FILM, struct.pack("<I", 5))
    uc.mem_write(V11.STATE_VA + V2.S_STRENGTH, struct.pack("<I", 5))
    uc.mem_write(V11.STATE_VA + V2.S_LUT_VER, struct.pack("<I", 99))
    uc.mem_write(V11.CAM_MODE_VA, struct.pack("<I", 1))
    uc.mem_write(LUT_SEC_VA, struct.pack("<III", 0, 5, 7) + expected_id)
    run_fn(uc, V11.LIVE_TRAMP_VA, r0=LUT_SEC_VA)
    assert meta["lut_orig_calls"] == 1 and bytes(uc.mem_read(LUT_SEC_VA + 12, V11.TABLE_BYTES)) != expected_id
    uc.mem_write(V11.CAM_MODE_VA, struct.pack("<I", 2))
    run_fn(uc, V11.LIVE_TRAMP_VA, r0=LUT_SEC_VA)
    assert bytes(uc.mem_read(LUT_SEC_VA + 12, V11.TABLE_BYTES)) == expected_id
    print("[PASS] Gate 6/7/V11-E(2)/V11-F: Mutual exclusion + Reset All + Peek (12px gap) + Sandbox + LUT stub + 10 WYSIWYG PNGs")
    print("\n=== ALL SHIFT-LEFT GATES PASS FOR G95 NOVA v11.0-zh ===")


if __name__ == "__main__":
    main()
