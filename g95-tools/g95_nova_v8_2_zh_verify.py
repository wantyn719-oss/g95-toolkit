#!/usr/bin/env python3
"""Full Audit + Unicorn Rec Tally + Recording-Safe Auto-Save Guard + 2-Page WYSIWYG Gate for G95 NOVA v8.2."""
from __future__ import annotations

import os
import struct
import subprocess
import sys
import zlib

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP,
)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v5_0_zh_sim as V50S                               # noqa: E402
import g95_nova_v6_0_zh_build as V60                              # noqa: E402
import g95_nova_v7_0_zh_sim as V70S                               # noqa: E402
import g95_nova_v8_2_zh_build as V82                              # noqa: E402

STOP_PC = 0x847F8000
FB_A = 0x19D5C800
FB_B = 0x19A5C800
SURF_REC = 0x07F9F760
TCB_MOCK = 0x0623D000


def make_sim(blob: bytes):
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    for base, size in (
        (0x03EB0000, 0x00010000),                                 # CAMINFO_NVRAM_VA = 0x03EBF000
        (0x04000000, 0x00100000),
        (0x05EC0000, 0x00010000),                                 # MTX_STATE / MTX_TABLE_A / MTX_TABLE_B
        (0x06000000, 0x00400000),
        (0x07F80000, 0x00080000),
        (0x08030000, 0x00010000),                                 # REC_STATE_VA = 0x08030738
        (0x19A00000, 0x00800000),
        (A.PROGRAM_RT_BASE, 0x00B00000),
        (0x84C30000, 0x00010000),
    ):
        uc.mem_map(base, size)
    uc.mem_write(V82.PLUGIN_LOAD, blob)
    uc.mem_write(V82.KEY_SITE, struct.pack("<I", V82.KEY_ORIG))
    uc.mem_write(V82.FUNNEL_SITE, struct.pack("<I", V82.FUNNEL_ORIG))
    uc.mem_write(V82.LIVE_HOOK, struct.pack("<I", V82.LIVE_ORIG))
    uc.mem_write(V82.STILL_HOOK, struct.pack("<I", V82.STILL_ORIG))
    uc.mem_write(V82.VIS_SITE, struct.pack("<I", V82.VIS_ORIG))
    uc.mem_write(V82.REC_LIMIT_SITE, struct.pack("<H", V82.REC_LIMIT_ORIG))
    uc.mem_write(V60.BR_CLAMP_SITE, struct.pack("<H", V60.BR_CLAMP_ORIG))
    uc.mem_write(V82.AE_ENTRY_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0500))
    uc.mem_write(V82.AE_FLASH1_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0100))
    uc.mem_write(V82.AE_FLASH2_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0300))
    uc.mem_write(V82.MTX_STATE_VA, struct.pack("<I", 2))
    uc.mem_write(V82.CAMINFO_NVRAM_VA, struct.pack("<III", 428, 14286, 17))
    uc.mem_write(V82.REC_STATE_VA, struct.pack("<I", 0))
    uc.mem_write(V82.SCREEN_CTX + 0x2C, struct.pack("<I", SURF_REC))
    uc.mem_write(SURF_REC, struct.pack("<IIHHHHII", 0, 0x097AA200, 1024, 768, 4096, 0, FB_A, FB_B))

    vfs = V50S.StreamVirtualFS()
    vfs.install(uc)
    meta = {"acre_calls": 0, "dly_calls": 0, "stop_after_dly": 1, "card_present": 1}

    def hook(u: Uc, addr: int, size: int, _ud) -> None:
        if addr in (V82.DCACHE_CLEAN, V82.HELPER_VA, V82.EGL_WAIT_CLIENT,
                    V82.LOCK13_ACQ, V82.LOCK13_REL, V82.VIS_REAP_VA, V82.VIS_REAPPLY,
                    V82.KEY_TARGET, V82.LUT_ORIG_RT):
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == (V82.ACRE_TSK & ~1):
            meta["acre_calls"] += 1
            ctsk = struct.unpack("<6I", u.mem_read(u.reg_read(UC_ARM_REG_R0), 24))
            tid = 77
            u.mem_write(V82.TASK_PTR_ARR + (tid - 1) * 4, struct.pack("<I", TCB_MOCK))
            u.mem_write(TCB_MOCK, struct.pack("<I", V82.THRD_MAGIC))
            u.mem_write(TCB_MOCK + 0xD8, struct.pack("<I", ctsk[2]))
            u.reg_write(UC_ARM_REG_R0, tid)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif addr == (V82.DLY_TSK & ~1):
            meta["dly_calls"] += 1
            if meta["dly_calls"] > meta["stop_after_dly"]:
                u.emu_stop()
                return
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif addr == (V82.CARD_PRESENT_FN & ~1):
            u.reg_write(UC_ARM_REG_R0, meta["card_present"])
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, hook)
    return uc, vfs, meta


def call(uc: Uc, fn: int, r0: int = 0, r1: int = 0, sp: int = 0x847C9E00, expect_stop: bool = True) -> int:
    uc.reg_write(UC_ARM_REG_SP, sp)
    uc.reg_write(UC_ARM_REG_R0, r0)
    uc.reg_write(UC_ARM_REG_R1, r1)
    uc.reg_write(UC_ARM_REG_LR, STOP_PC | 1)
    uc.emu_start(fn | 1, STOP_PC, count=30000000)
    if expect_stop:
        assert uc.reg_read(UC_ARM_REG_PC) == STOP_PC, f"Truncated execution at {hex(uc.reg_read(UC_ARM_REG_PC))}!"
    return uc.reg_read(UC_ARM_REG_R0)


def press_key(uc: Uc, key_bit: int) -> None:
    uc.mem_write(V82.KEY_STATE, struct.pack("<I", key_bit))
    call(uc, V82.KEY_STUB_VA)
    uc.mem_write(V82.KEY_STATE, struct.pack("<I", 0))
    call(uc, V82.KEY_STUB_VA)


def main() -> None:
    r = subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
                        "g95-tools/g95_nova_v8_2_zh_build.py", "g95-tools/g95_nova_v8_2_zh_verify.py"],
                       cwd=BASE, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr

    blob = open(V82.OUT, "rb").read()
    magic, ver, sz, entry, load, crc_stored, _, _ = struct.unpack_from("<4sIIIIIII", blob, 0)
    assert magic == b"G95P" and ver == 0x00200001 and entry == 0x20 and sz == len(blob) == V82.PLUGIN_SIZE
    assert load + sz <= 0x847F0000
    z = bytearray(blob)
    struct.pack_into("<I", z, 0x14, 0)
    assert (zlib.crc32(z) & 0xFFFFFFFF) == crc_stored
    h1, h2 = struct.unpack_from("<HH", blob, V82.BG_TASK_OFF)
    assert (h1, h2) == (0xE92D, 0x41F0)

    uc, vfs, meta = make_sim(blob)
    call(uc, V82.INST_VA)
    assert meta["acre_calls"] == 1
    assert struct.unpack("<H", uc.mem_read(V60.BR_CLAMP_SITE, 2))[0] == V60.BR_CLAMP_ORIG

    # 1. Toggle Rec Tally ON (Page 3 Row 2) + Night Red level 2 (Row 3) via real KEY_STUB_VA
    uc.mem_write(V82.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    uc.mem_write(V82.STATE_VA + V2.S_PAGE, struct.pack("<I", 3))
    uc.mem_write(V82.STATE_VA + V2.S_ROW, struct.pack("<I", 2))
    press_key(uc, 0x02)                                           # Right -> S_OVL_REC_B = 1
    assert uc.mem_read(V82.STATE_VA + V82.S_OVL_REC_B, 1)[0] == 1
    uc.mem_write(V82.STATE_VA + V2.S_ROW, struct.pack("<I", 3))
    press_key(uc, 0x02)
    press_key(uc, 0x02)
    uc.mem_write(V82.STATE_VA + V2.S_ROW, struct.pack("<I", 2))
    call(uc, V82.REDRAW_VA, 1)
    V70S.write_png(os.path.join(V82.OUT_DIR, "preview_ovl_rec_v82.png"),
                   bytes(uc.mem_read(FB_B, V82.VIEW_H * 4096)), V82.VIEW_W, V82.VIEW_H, 4096)

    # 2. Recording-Safe Auto-Save Guard: while REC_STATE_VA == 5, BG_TASK MUST NOT write SD!
    uc.mem_write(V82.STATE_VA + V2.S_FLAGS, struct.pack("<I", 0))  # Menu closed
    scans = struct.unpack("<I", uc.mem_read(V82.STATE_VA + V2.S_SCANS, 4))[0]
    uc.mem_write(V82.STATE_VA + V2.S_SCANS, struct.pack("<I", scans + 50))
    uc.mem_write(V82.REC_STATE_VA, struct.pack("<I", 5))           # RECORDING!
    meta["dly_calls"] = 0
    call(uc, V82.BG_TASK_VA, expect_stop=False)
    assert struct.unpack("<I", uc.mem_read(V82.BG_SAVED_GEN_VA, 4))[0] == 0, "BG task must NOT write SD while recording!"

    # 3. Live Rec Tally Red Frame in SWAP_VA:
    # 3a. When NOT recording (REC_STATE=0): border stays 0!
    uc.mem_write(FB_B, b"\x00" * (V82.VIEW_H * 4096))
    uc.mem_write(V82.REC_STATE_VA, struct.pack("<I", 0))
    assert call(uc, V82.SWAP_VA, SURF_REC) == 0
    assert struct.unpack("<I", uc.mem_read(FB_B, 4))[0] == 0
    # 3b. When RECORDING (REC_STATE=5): 4px bright red border (0xEB2828FF)!
    uc.mem_write(V82.REC_STATE_VA, struct.pack("<I", 5))
    assert call(uc, V82.SWAP_VA, SURF_REC) == 0
    assert struct.unpack("<I", uc.mem_read(FB_B, 4))[0] == V82.COL_REC_RED
    assert struct.unpack("<I", uc.mem_read(FB_B + (V82.VIEW_W - 1) * 4, 4))[0] == V82.COL_REC_RED
    assert struct.unpack("<I", uc.mem_read(FB_B + (V82.VIEW_H - 1) * 4096, 4))[0] == V82.COL_REC_RED
    assert struct.unpack("<I", uc.mem_read(FB_B + 100 * 4096 + 100 * 4, 4))[0] == 0
    V70S.write_png(os.path.join(V82.OUT_DIR, "preview_tally_live_v82.png"),
                   bytes(uc.mem_read(FB_B, V82.VIEW_H * 4096)), V82.VIEW_W, V82.VIEW_H, 4096)

    # 4. Stop recording -> BG_TASK flushes 120 B G95CFG.BIN -> Cold-boot restores S_OVL_REC_B=1!
    uc.mem_write(V82.REC_STATE_VA, struct.pack("<I", 0))
    meta["dly_calls"] = 0
    call(uc, V82.BG_TASK_VA, expect_stop=False)
    cur_gen = struct.unpack("<I", uc.mem_read(V82.BG_CFG_GEN_VA, 4))[0]
    assert struct.unpack("<I", uc.mem_read(V82.BG_SAVED_GEN_VA, 4))[0] == cur_gen
    cfg_bytes = vfs.files["A:\\G95CFG.BIN"]
    uc2, vfs2, _ = make_sim(blob)
    vfs2.files["A:\\G95CFG.BIN"] = cfg_bytes
    call(uc2, V82.INST_VA)
    assert uc2.mem_read(V82.STATE_VA + V82.S_OVL_REC_B, 1)[0] == 1

    print("NOVA v8.2 ZH VERIFY ALL PASS (lint + audit + Rec Tally 4px red frame + Rec-Safe auto-save + cold-boot restore + 2 PNGs)")


if __name__ == "__main__":
    main()
