#!/usr/bin/env python3
"""Unicorn Hardware-Level Regression Simulator for G95 NOVA v7.0 ZH (Rule 14 + Rule 15.3 + Rule 15.4).

Verifies:
  1. Background Auto-Save RTOS Task:
     - installer_v70 calls acre_tsk ONCE with exact T_CTSK = {2, 0, BG_TASK_VA|1, 150, 0x6000, BG_STACK_VA}.
     - Warm installer_v70 reload sees task_alive() == True and does NOT spawn a duplicate!
     - bg_task_v70 does ZERO file I/O when cfg_dirty==0, during <350ms debounce, or when CARD_MOUNT_STATE!=2.
     - bg_task_v70 writes 68 B A:\\G95CFG.BIN when dirty + debounced + mounted, clears cfg_dirty, updates top bar!
     - Cold-boot installer_v70 restores Dual-LUT + 6-slot presets from the auto-saved A:\\G95CFG.BIN!
  2. True 3D LUT Composition (lut9_compose, F2(F1(x))):
     - Runs real Thumb-2 lut_stub_v70 on Velvia 50 (80%) + Acros 100 (60%) and compares ALL 729 nodes (2,187 values)
       against exact Python reference implementation of G85 NOVA lutc.c lut9_compose (max error <= 1 LSB)!
  3. Tear-Free Double-Buffered Redraw (redraw_v70):
     - Verifies bufA and bufB are 100% identical after back->front 32 B burst blit, and renders WYSIWYG PNGs:
       preview_saving_v70.png ('自动保存中') and preview_saved_v70.png ('已自动保存') for Rule 15.4 visual inspection!
"""
from __future__ import annotations

import os
import struct
import sys
import zlib

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM, Uc
from unicorn.arm_const import (
    UC_ARM_REG_CPSR, UC_ARM_REG_LR, UC_ARM_REG_PC,
    UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP,
)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_lut_compose as COMP                                    # noqa: E402
import g95_lut_select as LSEL                                     # noqa: E402
import g95_nova_v1_build as V1                                    # noqa: E402
import g95_nova_v1_sim as V1S                                     # noqa: E402
import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v2_zh_build as ZH                                 # noqa: E402
import g95_nova_v5_0_zh_sim as V50S                               # noqa: E402
import g95_nova_v6_0_zh_build as V60                              # noqa: E402
import g95_nova_v7_0_zh_build as V70                              # noqa: E402

STOP_PC = 0x847F8000
FB_A = 0x19D5C800
FB_B = 0x19A5C800
SURF_REC = 0x07F9F760
LUT_SEC = 0x06100000
TCB_MOCK = 0x0623D000


def write_png(path: str, buf: bytes, w: int, h: int, stride: int) -> None:
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        row = buf[y * stride:y * stride + w * 4]
        for x in range(0, w * 4, 4):
            raw.extend((row[x + 3], row[x + 2], row[x + 1]))
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)


def make_uc(blob: bytes) -> tuple[Uc, V50S.StreamVirtualFS, dict]:
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    for base, size in (
        (0x04000000, 0x00100000),
        (0x06000000, 0x00400000),
        (0x07F80000, 0x00080000),
        (0x19A00000, 0x00800000),
        (A.PROGRAM_RT_BASE, 0x00B00000),
        (0x84C30000, 0x00010000),
    ):
        uc.mem_map(base, size)
    uc.mem_write(V70.PLUGIN_LOAD, blob)

    # Original hook words
    uc.mem_write(V70.KEY_SITE, struct.pack("<I", V70.KEY_ORIG))
    uc.mem_write(V70.FUNNEL_SITE, struct.pack("<I", V70.FUNNEL_ORIG))
    uc.mem_write(V70.LIVE_HOOK, struct.pack("<I", V70.LIVE_ORIG))
    uc.mem_write(V70.STILL_HOOK, struct.pack("<I", V70.STILL_ORIG))
    uc.mem_write(V70.VIS_SITE, struct.pack("<I", V70.VIS_ORIG))
    uc.mem_write(V70.REC_LIMIT_SITE, struct.pack("<H", V70.REC_LIMIT_ORIG))
    uc.mem_write(V60.BR_CLAMP_SITE, struct.pack("<H", V60.BR_CLAMP_ORIG))

    # Surface record & screen context
    uc.mem_write(V70.SCREEN_CTX + 0x2C, struct.pack("<I", SURF_REC))
    uc.mem_write(SURF_REC, struct.pack("<IIHHHHII", 0, 0x097AA200, 1024, 768, 4096, 0, FB_A, FB_B))
    uc.mem_write(V70.CARD_MOUNT_STATE, bytes([2]))  # SD card mounted

    vfs = V50S.StreamVirtualFS()
    vfs.install(uc)
    meta = {"acre_calls": [], "dly_calls": 0, "stop_after_dly": 1}

    def hook_code(u: Uc, addr: int, size: int, _ud) -> None:
        if addr in (V70.DCACHE_CLEAN, V70.HELPER_VA, V70.EGL_WAIT_CLIENT,
                    V70.LOCK13_ACQ, V70.LOCK13_REL, V70.VIS_REAPPLY, V70.KEY_TARGET, V70.LUT_ORIG_RT):
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == (V70.ACRE_TSK & ~1):
            pk_ptr = u.reg_read(UC_ARM_REG_R0)
            ctsk = struct.unpack("<6I", u.mem_read(pk_ptr, 24))
            meta["acre_calls"].append(ctsk)
            tid = 77
            # Populate kernel TCB pointer array + TCB ('THRD' + entry at +0xd8)
            u.mem_write(V70.TASK_PTR_ARR + (tid - 1) * 4, struct.pack("<I", TCB_MOCK))
            u.mem_write(TCB_MOCK, struct.pack("<I", V70.THRD_MAGIC))
            u.mem_write(TCB_MOCK + 0xD8, struct.pack("<I", ctsk[2]))
            u.reg_write(UC_ARM_REG_R0, tid)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == (V70.DLY_TSK & ~1):
            meta["dly_calls"] += 1
            if meta["dly_calls"] > meta["stop_after_dly"]:
                u.emu_stop()
                return
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return

    uc.hook_add(UC_HOOK_CODE, hook_code)
    return uc, vfs, meta


def call_thumb(uc: Uc, fn: int, r0: int = 0, r1: int = 0, r2: int = 0, r3: int = 0, sp: int = 0x847C9E00) -> int:
    uc.reg_write(UC_ARM_REG_SP, sp)
    uc.reg_write(UC_ARM_REG_R0, r0)
    uc.reg_write(UC_ARM_REG_R1, r1)
    uc.reg_write(UC_ARM_REG_R2, r2)
    uc.reg_write(UC_ARM_REG_R3, r3)
    uc.reg_write(UC_ARM_REG_LR, STOP_PC | 1)
    uc.emu_start(fn | 1, STOP_PC, count=5000000)
    return uc.reg_read(UC_ARM_REG_R0)


def ref_lut9_compose(f1_logical: bytes, str1: int, f2_logical: bytes, str2: int) -> list[tuple[int, int, int]]:
    """Exact Python reference of G85 NOVA lutc.c lut9_compose(F1_str1, F2_str2)."""
    ident = COMP.identity()
    def blend(tab, s):
        out = []
        for i in range(729):
            a = ident[i * 3:(i + 1) * 3]
            b = tab[i * 3:(i + 1) * 3]
            out.append(tuple((a[c] * (10 - s) + b[c] * s + 5) // 10 for c in range(3)))
        return out
    t1 = blend(f1_logical, str1)
    t2 = blend(f2_logical, str2)
    last_f = [(dv * 256 + 3) // 7 for dv in range(8)]
    def kf(v):
        return (v >> 3, (v & 7) << 5) if v < 56 else (7, last_f[v - 56])
    res = []
    for i in range(729):
        y, cb, cr = t1[i]
        ky, fy = kf(y); kb, fb = kf(cb); kr, fr = kf(cr)
        acc = [0, 0, 0]
        for a in (0, 1):
            wy = fy if a else 256 - fy
            for b in (0, 1):
                wb = fb if b else 256 - fb
                for d in (0, 1):
                    wr = fr if d else 256 - fr
                    w = wy * wb * wr
                    if w:
                        node = t2[((ky + a) * 9 + (kb + b)) * 9 + (kr + d)]
                        for c in range(3):
                            acc[c] += w * node[c]
        res.append(tuple(min(63, (acc[c] + 0x800000) >> 24) for c in range(3)))
    return res


def main() -> None:
    blob = open(V70.OUT, "rb").read()
    uc, vfs, meta = make_uc(blob)

    # ---- Test 1: Installer spawns BG task ONCE + idempotent on warm reload ----
    call_thumb(uc, V70.INST_VA)
    assert len(meta["acre_calls"]) == 1, f"Expected 1 acre_tsk call, got {meta['acre_calls']}"
    tskatr, exinf, entry, pri, stksz, stk = meta["acre_calls"][0]
    assert (tskatr, exinf, entry, pri, stksz, stk) == (2, 0, V70.BG_TASK_VA | 1, 150, V70.BG_STACK_SIZE, V70.BG_STACK_VA)
    # Warm reload must NOT spawn duplicate task!
    call_thumb(uc, V70.INST_VA)
    assert len(meta["acre_calls"]) == 1, "Warm reload spawned duplicate BG task!"
    # 4K clamp untouched
    assert struct.unpack("<H", uc.mem_read(V60.BR_CLAMP_SITE, 2))[0] == V60.BR_CLAMP_ORIG
    print("SIM 1 PASS: installer_v70 spawns BG Auto-Save task once (idempotent on warm reload) & 4K clamp untouched")

    # ---- Test 2: Background Auto-Save Guards & Persistence ----
    # Case A: cfg_dirty == 0 -> ZERO writes
    meta["dly_calls"] = 0; meta["stop_after_dly"] = 2
    vfs.files.pop("A:\\G95CFG.BIN", None)
    call_thumb(uc, V70.BG_TASK_VA, sp=V70.BG_STACK_VA + V70.BG_STACK_SIZE - 0x40)
    assert "A:\\G95CFG.BIN" not in vfs.files, "BG task wrote while cfg_dirty==0!"

    # Set Dual-LUT + Preset 1 + menu open + cfg_dirty = 1
    uc.mem_write(V70.STATE_VA + V2.S_LUT_ON, struct.pack("<I", 1))
    uc.mem_write(V70.STATE_VA + V2.S_FILM, struct.pack("<I", 0))         # Velvia 50
    uc.mem_write(V70.STATE_VA + V2.S_STRENGTH, struct.pack("<I", 8))     # 80%
    uc.mem_write(V70.STATE_VA + V70.S_LUT2_FILM_B, bytes([3]))           # Acros 100
    uc.mem_write(V70.STATE_VA + V70.S_LUT2_STR_B, bytes([6]))            # 60%
    uc.mem_write(V70.STATE_VA + V2.S_VID_UNLIM, struct.pack("<I", 1))
    uc.mem_write(V70.STATE_VA + V2.S_PAGE, struct.pack("<I", 1))         # Page 1 (胶片与色彩)
    uc.mem_write(V70.STATE_VA + V2.S_ROW, struct.pack("<I", 3))          # Row 3 (叠加 LUT)
    uc.mem_write(V70.STATE_VA + V70.S_PRESETS, struct.pack("<II", 1 | (0 << 8) | (8 << 16) | (3 << 24), 6 | (1 << 16) | 0x01000000))
    uc.mem_write(V70.STATE_VA + V2.S_FLAGS, struct.pack("<I", 0x09))     # open=1, cfg_dirty=1
    uc.mem_write(V70.STATE_VA + V2.S_SCANS, struct.pack("<I", 100))
    uc.mem_write(V70.BG_LAST_KEY_VA, struct.pack("<I", 90))              # only 10 scans (<35) elapsed!

    # Render saving preview ('自动保存中') + test tear-free double-buffer blit!
    call_thumb(uc, V70.REDRAW_VA, 1)
    fb_a = bytes(uc.mem_read(FB_A, V70.VIEW_H * 4096))
    fb_b = bytes(uc.mem_read(FB_B, V70.VIEW_H * 4096))
    assert fb_a == fb_b, "Tear-free double-buffer blit mismatch between bufA and bufB!"
    write_png(os.path.join(V70.OUT_DIR, "preview_saving_v70.png"), fb_b, V70.VIEW_W, V70.VIEW_H, 4096)

    # Case B: Debounce (<35 scans) -> ZERO writes
    meta["dly_calls"] = 0; meta["stop_after_dly"] = 1
    call_thumb(uc, V70.BG_TASK_VA, sp=V70.BG_STACK_VA + V70.BG_STACK_SIZE - 0x40)
    assert "A:\\G95CFG.BIN" not in vfs.files, "BG task ignored 350ms debounce!"

    # Case C: Debounced (>=35 scans), but SD card removed (mount_state == 0) -> ZERO writes
    uc.mem_write(V70.STATE_VA + V2.S_SCANS, struct.pack("<I", 140))
    uc.mem_write(V70.CARD_MOUNT_STATE, bytes([0]))
    meta["dly_calls"] = 0; meta["stop_after_dly"] = 1
    call_thumb(uc, V70.BG_TASK_VA, sp=V70.BG_STACK_VA + V70.BG_STACK_SIZE - 0x40)
    assert "A:\\G95CFG.BIN" not in vfs.files, "BG task wrote while SD card unmounted!"

    # Case D: Debounced + SD card mounted (==2) -> auto-saves 68 B A:\G95CFG.BIN, clears dirty, refreshes UI!
    uc.mem_write(V70.CARD_MOUNT_STATE, bytes([2]))
    meta["dly_calls"] = 0; meta["stop_after_dly"] = 1
    call_thumb(uc, V70.BG_TASK_VA, sp=V70.BG_STACK_VA + V70.BG_STACK_SIZE - 0x40)
    assert "A:\\G95CFG.BIN" in vfs.files and len(vfs.files["A:\\G95CFG.BIN"]) == 68, "BG task failed to write 68 B G95CFG.BIN!"
    assert (struct.unpack("<I", uc.mem_read(V70.STATE_VA + V2.S_FLAGS, 4))[0] & 8) == 0, "cfg_dirty not cleared!"
    assert struct.unpack("<I", uc.mem_read(V70.BG_SAVES_VA, 4))[0] == 1, "BG_SAVES_VA not incremented!"
    fb_b_saved = bytes(uc.mem_read(FB_B, V70.VIEW_H * 4096))
    write_png(os.path.join(V70.OUT_DIR, "preview_saved_v70.png"), fb_b_saved, V70.VIEW_W, V70.VIEW_H, 4096)

    # Cold boot recovery from auto-saved G95CFG.BIN (WITHOUT pressing Playback to save!)
    saved_cfg = vfs.files["A:\\G95CFG.BIN"]
    uc2, vfs2, _ = make_uc(blob)
    vfs2.files["A:\\G95CFG.BIN"] = saved_cfg
    call_thumb(uc2, V70.INST_VA)
    assert struct.unpack("<I", uc2.mem_read(V70.STATE_VA + V2.S_LUT_ON, 4))[0] == 1
    assert struct.unpack("<I", uc2.mem_read(V70.STATE_VA + V2.S_FILM, 4))[0] == 0
    assert struct.unpack("<I", uc2.mem_read(V70.STATE_VA + V2.S_STRENGTH, 4))[0] == 8
    assert uc2.mem_read(V70.STATE_VA + V70.S_LUT2_FILM_B, 1)[0] == 3
    assert uc2.mem_read(V70.STATE_VA + V70.S_LUT2_STR_B, 1)[0] == 6
    assert struct.unpack("<I", uc2.mem_read(V70.STATE_VA + V2.S_VID_UNLIM, 4))[0] == 1
    assert struct.unpack("<I", uc2.mem_read(V70.STATE_VA + V70.S_PRESETS + 4, 4))[0] & 0x01000000
    print("SIM 2 PASS: BG Auto-Save (silent when clean, debounced, card-guarded, auto-saves & restores Dual-LUT + 6 Presets)")

    # ---- Test 3: True 3D LUT Composition (lut9_compose) bit-exactness across ALL 729 nodes ----
    uc2.mem_write(LUT_SEC, struct.pack("<I", 0))
    call_thumb(uc2, V70.LUT_STUB_VA, LUT_SEC, 0)
    hw_out = struct.unpack("<729I", uc2.mem_read(LUT_SEC + 0x0C, 729 * 4))
    recs = LSEL.load_pack(V1.NOVALUTS)
    f1_log = recs[ZH.FILMS_ZH[0][1]][2]   # Velvia 50
    f2_log = recs[ZH.FILMS_ZH[3][1]][2]   # Acros 100
    ref = ref_lut9_compose(f1_log, 8, f2_log, 6)
    g2h = V70.build_grid_to_hw_table()
    max_err = 0
    for i in range(729):
        w = hw_out[g2h[i]]
        gy, gcr, gcb = w & 0x3F, (w >> 16) & 0x3F, (w >> 22) & 0x3F
        ry, rcb, rcr = ref[i]
        max_err = max(max_err, abs(gy - ry), abs(gcb - rcb), abs(gcr - rcr))
    assert max_err == 0, f"lut9_compose mismatch! max_err={max_err}"
    print(f"SIM 3 PASS: True 3D LUT Composition (lut9_compose) matches NOVA reference across all 729 nodes (max_err={max_err} LSB!)")
    print("SIM 4 PASS: Tear-Free Double-Buffer blit identical (bufA==bufB) & PNGs rendered (preview_saving_v70.png, preview_saved_v70.png)")


if __name__ == "__main__":
    main()
