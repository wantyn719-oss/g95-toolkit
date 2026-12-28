#!/usr/bin/env python3
"""Full Audit + Unicorn Hardware Regression + 3-Page WYSIWYG Visual Gate for G95 NOVA v8.0."""
from __future__ import annotations

import os
import struct
import subprocess
import sys
import zlib

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP,
)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v5_0_zh_sim as V50S                               # noqa: E402
import g95_nova_v6_0_zh_build as V60                              # noqa: E402
import g95_nova_v7_0_zh_sim as V70S                               # noqa: E402
import g95_nova_v8_0_zh_build as V80                              # noqa: E402

STOP_PC = 0x847F8000
FB_A = 0x19D5C800
FB_B = 0x19A5C800
SURF_REC = 0x07F9F760
TCB_MOCK = 0x0623D000


def make_sim(blob: bytes):
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    for base, size in (
        (0x04000000, 0x00100000),
        (0x05EC0000, 0x00010000),                                 # G95 MTX_STATE / MTX_TABLE_A / MTX_TABLE_B
        (0x06000000, 0x00400000),
        (0x07F80000, 0x00080000),
        (0x19A00000, 0x00800000),
        (A.PROGRAM_RT_BASE, 0x00B00000),
        (0x84C30000, 0x00010000),
    ):
        uc.mem_map(base, size)
    uc.mem_write(V80.PLUGIN_LOAD, blob)
    uc.mem_write(V80.KEY_SITE, struct.pack("<I", V80.KEY_ORIG))
    uc.mem_write(V80.FUNNEL_SITE, struct.pack("<I", V80.FUNNEL_ORIG))
    uc.mem_write(V80.LIVE_HOOK, struct.pack("<I", V80.LIVE_ORIG))
    uc.mem_write(V80.STILL_HOOK, struct.pack("<I", V80.STILL_ORIG))
    uc.mem_write(V80.VIS_SITE, struct.pack("<I", V80.VIS_ORIG))
    uc.mem_write(V80.REC_LIMIT_SITE, struct.pack("<H", V80.REC_LIMIT_ORIG))
    uc.mem_write(V60.BR_CLAMP_SITE, struct.pack("<H", V60.BR_CLAMP_ORIG))
    # Seed stock AE entries & stock MTX tables
    uc.mem_write(V80.AE_ENTRY_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0500))
    uc.mem_write(V80.AE_FLASH1_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0100))
    uc.mem_write(V80.AE_FLASH2_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0300))
    uc.mem_write(V80.MTX_STATE_VA, struct.pack("<I", 2))
    orig_mtx = b"".join(struct.pack("<I", 0xA5000000 + i) for i in range(132))
    uc.mem_write(V80.MTX_TABLE_A_VA, orig_mtx)
    uc.mem_write(V80.SCREEN_CTX + 0x2C, struct.pack("<I", SURF_REC))
    uc.mem_write(SURF_REC, struct.pack("<IIHHHHII", 0, 0x097AA200, 1024, 768, 4096, 0, FB_A, FB_B))

    vfs = V50S.StreamVirtualFS()
    vfs.install(uc)
    meta = {"acre_calls": 0, "dly_calls": 0, "stop_after_dly": 1, "card_present": 1, "orig_mtx": orig_mtx}

    def hook(u: Uc, addr: int, size: int, _ud) -> None:
        if addr in (V80.DCACHE_CLEAN, V80.HELPER_VA, V80.EGL_WAIT_CLIENT,
                    V80.LOCK13_ACQ, V80.LOCK13_REL, V80.VIS_REAP_VA, V80.VIS_REAPPLY,
                    V80.KEY_TARGET, V80.LUT_ORIG_RT):
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == (V80.ACRE_TSK & ~1):
            meta["acre_calls"] += 1
            ctsk = struct.unpack("<6I", u.mem_read(u.reg_read(UC_ARM_REG_R0), 24))
            tid = 77
            u.mem_write(V80.TASK_PTR_ARR + (tid - 1) * 4, struct.pack("<I", TCB_MOCK))
            u.mem_write(TCB_MOCK, struct.pack("<I", V80.THRD_MAGIC))
            u.mem_write(TCB_MOCK + 0xD8, struct.pack("<I", ctsk[2]))
            u.reg_write(UC_ARM_REG_R0, tid)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif addr == (V80.DLY_TSK & ~1):
            meta["dly_calls"] += 1
            if meta["dly_calls"] > meta["stop_after_dly"]:
                u.emu_stop()
                return
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif addr == (V80.CARD_PRESENT_FN & ~1):
            u.reg_write(UC_ARM_REG_R0, meta["card_present"])
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, hook)
    return uc, vfs, meta


def call(uc: Uc, fn: int, r0: int = 0, sp: int = 0x847C9E00, expect_stop: bool = True) -> int:
    uc.reg_write(UC_ARM_REG_SP, sp)
    uc.reg_write(UC_ARM_REG_R0, r0)
    uc.reg_write(UC_ARM_REG_LR, STOP_PC | 1)
    uc.emu_start(fn | 1, STOP_PC, count=30000000)
    if expect_stop:
        assert uc.reg_read(UC_ARM_REG_PC) == STOP_PC, f"Truncated execution at {hex(uc.reg_read(UC_ARM_REG_PC))}!"
    return uc.reg_read(UC_ARM_REG_R0)


def press_key(uc: Uc, key_bit: int) -> None:
    uc.mem_write(V80.KEY_STATE, struct.pack("<I", key_bit))
    call(uc, V80.KEY_STUB_VA)
    uc.mem_write(V80.KEY_STATE, struct.pack("<I", 0))
    call(uc, V80.KEY_STUB_VA)


def main() -> None:
    # 1. Lint
    r = subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
                        "g95-tools/g95_nova_v8_0_zh_build.py", "g95-tools/g95_nova_v8_0_zh_verify.py"],
                       cwd=BASE, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr

    # 2. Binary Contract Audit
    blob = open(V80.OUT, "rb").read()
    magic, ver, sz, entry, load, crc_stored, _, _ = struct.unpack_from("<4sIIIIIII", blob, 0)
    assert magic == b"G95P" and ver == 0x00200001 and entry == 0x20 and sz == len(blob) == V80.PLUGIN_SIZE
    assert load + sz <= 0x847F0000
    z = bytearray(blob)
    struct.pack_into("<I", z, 0x14, 0)
    assert (zlib.crc32(z) & 0xFFFFFFFF) == crc_stored
    h1, h2 = struct.unpack_from("<HH", blob, V80.BG_TASK_OFF)
    assert (h1, h2) == (0xE92D, 0x41F0), f"BG task prologue not 8-byte aligned: {hex(h1)} {hex(h2)}"

    # 3. Unicorn Hardware Regression
    uc, vfs, meta = make_sim(blob)
    call(uc, V80.INST_VA)
    assert meta["acre_calls"] == 1
    assert struct.unpack("<H", uc.mem_read(V60.BR_CLAMP_SITE, 2))[0] == V60.BR_CLAMP_ORIG
    assert bytes(uc.mem_read(V80.MTX_TABLE_A_VA, 528)) == meta["orig_mtx"], "Stock MTX must be untouched when Night OFF!"

    # Render PNG 1: Clean Home page (BG_SESSION_DIRTY_VA == 0 -> bottom-right MUST be blank!)
    uc.mem_write(V80.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    uc.mem_write(V80.STATE_VA + V2.S_PAGE, struct.pack("<I", 0))
    uc.mem_write(V80.STATE_VA + V2.S_ROW, struct.pack("<I", 0))
    call(uc, V80.REDRAW_VA, 1)
    V70S.write_png(os.path.join(V80.OUT_DIR, "preview_home_clean_v80.png"),
                   bytes(uc.mem_read(FB_B, V80.VIEW_H * 4096)), V80.VIEW_W, V80.VIEW_H, 4096)

    KEY_RIGHT = 0x02

    # 3a. Night Red Screen ON -> verify MTX_TABLE_A & B -> OFF -> verify byte-exact restore!
    uc.mem_write(V80.STATE_VA + V2.S_PAGE, struct.pack("<I", 3))
    uc.mem_write(V80.STATE_VA + V2.S_ROW, struct.pack("<I", 3))
    for _ in range(3):
        press_key(uc, KEY_RIGHT)                                  # level 3 -> inc = 10 (0x000A000A)
    assert uc.mem_read(V80.STATE_VA + V80.S_NIGHT_LVL_B, 1)[0] == 3
    assert struct.unpack("<I", uc.mem_read(V80.NIGHT_SAVED_VA, 4))[0] == 1
    assert struct.unpack("<I", uc.mem_read(V80.MTX_STATE_VA, 4))[0] == 0
    for tbl in (V80.MTX_TABLE_A_VA, V80.MTX_TABLE_B_VA):
        r_en0, r_en1, r_s0, r_s1 = struct.unpack("<4I", uc.mem_read(tbl, 16))
        r_inc0, r_inc1 = struct.unpack("<2I", uc.mem_read(tbl + 3 * 8, 8))
        g_inc0, g_inc1 = struct.unpack("<2I", uc.mem_read(tbl + 14 * 8, 8))
        b_inc0, b_inc1 = struct.unpack("<2I", uc.mem_read(tbl + 25 * 8, 8))
        assert (r_en0, r_en1, r_s0, r_s1) == (1, 1, 0x44444444, 0x44444444)
        assert (r_inc0, r_inc1) == (0x000A000A, 0x000A000A)
        assert (g_inc0, g_inc1, b_inc0, b_inc1) == (0, 0, 0, 0)
    # Cycle 3 more times -> back to 0 (OFF) -> verify byte-exact restore!
    for _ in range(3):
        press_key(uc, KEY_RIGHT)
    assert uc.mem_read(V80.STATE_VA + V80.S_NIGHT_LVL_B, 1)[0] == 0
    assert bytes(uc.mem_read(V80.MTX_TABLE_A_VA, 528)) == meta["orig_mtx"], "Night OFF must restore stock MTX byte-exact!"
    # Set to level 2 ('红屏 2档', inc=6) for PNG 2 & persistence!
    for _ in range(2):
        press_key(uc, KEY_RIGHT)
    assert uc.mem_read(V80.STATE_VA + V80.S_NIGHT_LVL_B, 1)[0] == 2
    call(uc, V80.REDRAW_VA, 1)
    V70S.write_png(os.path.join(V80.OUT_DIR, "preview_ovl_night_v80.png"),
                   bytes(uc.mem_read(FB_B, V80.VIEW_H * 4096)), V80.VIEW_W, V80.VIEW_H, 4096)

    # 3b. Min Shutter (1/125s = 0x0700) + Auto-ISO Limits (100-6400 = 0x0000 / 0x0600)
    uc.mem_write(V80.STATE_VA + V2.S_PAGE, struct.pack("<I", 4))
    uc.mem_write(V80.STATE_VA + V2.S_ROW, struct.pack("<I", 1))
    for _ in range(4):
        press_key(uc, KEY_RIGHT)                                  # idx 4 = 1/125s (0x0700)
    uc.mem_write(V80.STATE_VA + V2.S_ROW, struct.pack("<I", 2))
    for _ in range(3):
        press_key(uc, KEY_RIGHT)                                  # idx 3 = 100-6400 (0x0000, 0x0600)
    tv, lo, hi = struct.unpack("<HHH", uc.mem_read(V80.AE_ENTRY_VA, 6))
    assert (tv, lo, hi) == (0x0700, 0x0000, 0x0600), f"AE_ENTRY mismatch: {hex(tv)} {hex(lo)} {hex(hi)}"
    assert struct.unpack("<H", uc.mem_read(V80.AE_FLASH1_VA, 2))[0] == 0x0700
    assert struct.unpack("<H", uc.mem_read(V80.AE_FLASH2_VA, 2))[0] == 0x0700

    # 3c. Background Auto-Save EVEN AFTER MENU CLOSED + Cold-Boot Restore!
    uc.mem_write(V80.STATE_VA + V2.S_FLAGS, struct.pack("<I", 0))  # Menu CLOSED!
    scans = struct.unpack("<I", uc.mem_read(V80.STATE_VA + V2.S_SCANS, 4))[0]
    uc.mem_write(V80.STATE_VA + V2.S_SCANS, struct.pack("<I", scans + 50))
    cur_gen = struct.unpack("<I", uc.mem_read(V80.BG_CFG_GEN_VA, 4))[0]
    meta["dly_calls"] = 0
    call(uc, V80.BG_TASK_VA, expect_stop=False)
    assert struct.unpack("<I", uc.mem_read(V80.BG_SAVED_GEN_VA, 4))[0] == cur_gen, "BG task must finish save after menu closed!"
    cfg_bytes = vfs.files["A:\\G95CFG.BIN"]
    assert len(cfg_bytes) == 120

    # Render PNG 3: Page 4 ('曝光与对焦') showing 1/125s + 100-6400 + gray '已自动保存'!
    uc.mem_write(V80.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    call(uc, V80.REDRAW_VA, 1)
    V70S.write_png(os.path.join(V80.OUT_DIR, "preview_exp_ae_v80.png"),
                   bytes(uc.mem_read(FB_B, V80.VIEW_H * 4096)), V80.VIEW_W, V80.VIEW_H, 4096)

    # Cold-boot restore into fresh uc2 -> verify Night Red + Min Shutter + ISO Limits restored & applied!
    uc2, vfs2, _ = make_sim(blob)
    vfs2.files["A:\\G95CFG.BIN"] = cfg_bytes
    call(uc2, V80.INST_VA)
    assert uc2.mem_read(V80.STATE_VA + V80.S_NIGHT_LVL_B, 1)[0] == 2
    assert uc2.mem_read(V80.STATE_VA + V80.S_AE_MINSS_B, 1)[0] == 4
    assert uc2.mem_read(V80.STATE_VA + V80.S_AE_ISO_B, 1)[0] == 3
    assert struct.unpack("<HHH", uc2.mem_read(V80.AE_ENTRY_VA, 6)) == (0x0700, 0x0000, 0x0600)
    assert struct.unpack("<I", uc2.mem_read(V80.MTX_TABLE_B_VA + 3 * 8, 4))[0] == 0x00060006

    print("NOVA v8.0 ZH VERIFY ALL PASS (lint + audit + Night Red MTX + AE MinSS/ISO + silent closed-menu auto-save + 3 PNGs)")


if __name__ == "__main__":
    main()
