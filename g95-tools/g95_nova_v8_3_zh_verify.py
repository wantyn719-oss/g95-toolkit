#!/usr/bin/env python3
"""Full Audit + Unicorn Open Gate 4:3 & Cinema 4K Regression + 2-Page WYSIWYG Visual Gate for G95 NOVA v8.3."""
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
import g95_nova_v8_3_zh_build as V83                              # noqa: E402

STOP_PC = 0x847F8000
FB_A = 0x19D5C800
FB_B = 0x19A5C800
SURF_REC = 0x07F9F760
TCB_MOCK = 0x0623D000


def make_sim(blob: bytes):
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    for base, size in (
        (0x03EB0000, 0x00010000),
        (0x04000000, 0x00100000),
        (0x05EC0000, 0x00010000),
        (0x06000000, 0x00400000),
        (0x07F80000, 0x00080000),
        (0x08030000, 0x00010000),
        (0x19A00000, 0x00800000),
        (A.PROGRAM_RT_BASE, 0x00B00000),
        (0x84C30000, 0x00010000),
    ):
        uc.mem_map(base, size)
    uc.mem_write(V83.PLUGIN_LOAD, blob)
    uc.mem_write(V83.KEY_SITE, struct.pack("<I", V83.KEY_ORIG))
    uc.mem_write(V83.FUNNEL_SITE, struct.pack("<I", V83.FUNNEL_ORIG))
    uc.mem_write(V83.LIVE_HOOK, struct.pack("<I", V83.LIVE_ORIG))
    uc.mem_write(V83.STILL_HOOK, struct.pack("<I", V83.STILL_ORIG))
    uc.mem_write(V83.VIS_SITE, struct.pack("<I", V83.VIS_ORIG))
    uc.mem_write(V83.REC_LIMIT_SITE, struct.pack("<H", V83.REC_LIMIT_ORIG))
    uc.mem_write(V83.VID_QID_SITE, struct.pack("<H", V83.VID_QID_ORIG))
    uc.mem_write(V60.BR_CLAMP_SITE, struct.pack("<H", V60.BR_CLAMP_ORIG))
    uc.mem_write(V83.AE_ENTRY_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0500))
    uc.mem_write(V83.AE_FLASH1_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0100))
    uc.mem_write(V83.AE_FLASH2_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0300))
    uc.mem_write(V83.MTX_STATE_VA, struct.pack("<I", 2))
    uc.mem_write(V83.CAMINFO_NVRAM_VA, struct.pack("<III", 428, 14286, 17))
    uc.mem_write(V83.REC_STATE_VA, struct.pack("<I", 0))
    uc.mem_write(V83.SCREEN_CTX + 0x2C, struct.pack("<I", SURF_REC))
    uc.mem_write(SURF_REC, struct.pack("<IIHHHHII", 0, 0x097AA200, 1024, 768, 4096, 0, FB_A, FB_B))

    vfs = V50S.StreamVirtualFS()
    vfs.install(uc)
    meta = {"acre_calls": 0, "dly_calls": 0, "stop_after_dly": 1, "card_present": 1}

    def hook(u: Uc, addr: int, size: int, _ud) -> None:
        if addr in (V83.DCACHE_CLEAN, V83.HELPER_VA, V83.EGL_WAIT_CLIENT,
                    V83.LOCK13_ACQ, V83.LOCK13_REL, V83.VIS_REAP_VA, V83.VIS_REAPPLY,
                    V83.KEY_TARGET, V83.LUT_ORIG_RT, V83.SYNC_VA):
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == (V83.ACRE_TSK & ~1):
            meta["acre_calls"] += 1
            ctsk = struct.unpack("<6I", u.mem_read(u.reg_read(UC_ARM_REG_R0), 24))
            tid = 77
            u.mem_write(V83.TASK_PTR_ARR + (tid - 1) * 4, struct.pack("<I", TCB_MOCK))
            u.mem_write(TCB_MOCK, struct.pack("<I", V83.THRD_MAGIC))
            u.mem_write(TCB_MOCK + 0xD8, struct.pack("<I", ctsk[2]))
            u.reg_write(UC_ARM_REG_R0, tid)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif addr == (V83.DLY_TSK & ~1):
            meta["dly_calls"] += 1
            if meta["dly_calls"] > meta["stop_after_dly"]:
                u.emu_stop()
                return
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif addr == (V83.CARD_PRESENT_FN & ~1):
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
    uc.mem_write(V83.KEY_STATE, struct.pack("<I", key_bit))
    call(uc, V83.KEY_STUB_VA)
    uc.mem_write(V83.KEY_STATE, struct.pack("<I", 0))
    call(uc, V83.KEY_STUB_VA)


def main() -> None:
    r = subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
                        "g95-tools/g95_nova_v8_3_zh_build.py", "g95-tools/g95_nova_v8_3_zh_verify.py"],
                       cwd=BASE, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr

    blob = open(V83.OUT, "rb").read()
    magic, ver, sz, entry, load, crc_stored, _, _ = struct.unpack_from("<4sIIIIIII", blob, 0)
    assert magic == b"G95P" and ver == 0x00200001 and entry == 0x20 and sz == len(blob) == V83.PLUGIN_SIZE
    assert load + sz <= 0x847F0000
    z = bytearray(blob)
    struct.pack_into("<I", z, 0x14, 0)
    assert (zlib.crc32(z) & 0xFFFFFFFF) == crc_stored
    h1, h2 = struct.unpack_from("<HH", blob, V83.BG_TASK_OFF)
    assert (h1, h2) == (0xE92D, 0x41F0)

    uc, vfs, meta = make_sim(blob)
    call(uc, V83.INST_VA)
    assert meta["acre_calls"] == 1
    assert struct.unpack("<H", uc.mem_read(V60.BR_CLAMP_SITE, 2))[0] == V60.BR_CLAMP_ORIG
    assert struct.unpack("<H", uc.mem_read(V83.VID_QID_SITE, 2))[0] == V83.VID_QID_ORIG

    # 1. Open Gate 4:3 ON (Page 2 Row 2) -> 0x841F0D8A becomes 0x207E ('QS3' 3328x2496)
    uc.mem_write(V83.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    uc.mem_write(V83.STATE_VA + V2.S_PAGE, struct.pack("<I", 2))
    uc.mem_write(V83.STATE_VA + V2.S_ROW, struct.pack("<I", 2))
    press_key(uc, 0x02)
    assert uc.mem_read(V83.STATE_VA + V83.S_VID_MODE_B, 1)[0] == 1
    assert struct.unpack("<H", uc.mem_read(V83.VID_QID_SITE, 2))[0] == V83.VID_QID_OG43
    call(uc, V83.REDRAW_VA, 1)
    V70S.write_png(os.path.join(V83.OUT_DIR, "preview_vid_og_v83.png"),
                   bytes(uc.mem_read(FB_B, V83.VIEW_H * 4096)), V83.VIEW_W, V83.VIEW_H, 4096)

    # 2. Hidden Cinema 4K ON (Page 2 Row 3) -> mutually exclusive! 0x841F0D8A becomes 0x2080 ('424' 4096x2160)
    uc.mem_write(V83.STATE_VA + V2.S_ROW, struct.pack("<I", 3))
    press_key(uc, 0x02)
    assert uc.mem_read(V83.STATE_VA + V83.S_VID_MODE_B, 1)[0] == 2
    assert struct.unpack("<H", uc.mem_read(V83.VID_QID_SITE, 2))[0] == V83.VID_QID_C4K
    call(uc, V83.REDRAW_VA, 1)
    V70S.write_png(os.path.join(V83.OUT_DIR, "preview_vid_c4k_v83.png"),
                   bytes(uc.mem_read(FB_B, V83.VIEW_H * 4096)), V83.VIEW_W, V83.VIEW_H, 4096)

    # 3. Toggle OFF -> restores 0x2079 byte-exact!
    press_key(uc, 0x02)
    assert uc.mem_read(V83.STATE_VA + V83.S_VID_MODE_B, 1)[0] == 0
    assert struct.unpack("<H", uc.mem_read(V83.VID_QID_SITE, 2))[0] == V83.VID_QID_ORIG

    # 4. Recording Guard: while REC_STATE_VA == 5, VID_APPLY_VA MUST NOT patch 0x841F0D8A!
    uc.mem_write(V83.REC_STATE_VA, struct.pack("<I", 5))
    uc.mem_write(V83.STATE_VA + V83.S_VID_MODE_B, bytes([2]))
    call(uc, V83.VID_APPLY_VA)
    assert struct.unpack("<H", uc.mem_read(V83.VID_QID_SITE, 2))[0] == V83.VID_QID_ORIG, "Must not patch QID while recording!"

    # 5. Fail-Closed Guard: unexpected instruction (0xDEAD) -> MUST NOT overwrite!
    uc.mem_write(V83.REC_STATE_VA, struct.pack("<I", 0))
    uc.mem_write(V83.VID_QID_SITE, struct.pack("<H", 0xDEAD))
    call(uc, V83.VID_APPLY_VA)
    assert struct.unpack("<H", uc.mem_read(V83.VID_QID_SITE, 2))[0] == 0xDEAD, "Must fail-closed on unexpected bytes!"

    print("NOVA v8.3 ZH VERIFY ALL PASS (lint + audit + Open Gate 4:3 + Cinema 4K + rec/fail-closed guards + 2 PNGs)")


if __name__ == "__main__":
    main()
