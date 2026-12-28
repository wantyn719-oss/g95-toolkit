#!/usr/bin/env python3
"""Full Audit + Unicorn 3x Consecutive Auto-Save + Concurrent Race + Overlay Persistence + 4-Page WYSIWYG Gate for v7.2."""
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
import g95_nova_v7_2_zh_build as V72                              # noqa: E402

STOP_PC = 0x847F8000
FB_A = 0x19D5C800
FB_B = 0x19A5C800
SURF_REC = 0x07F9F760
TCB_MOCK = 0x0623D000


def make_sim(blob: bytes):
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
    uc.mem_write(V72.PLUGIN_LOAD, blob)
    uc.mem_write(V72.KEY_SITE, struct.pack("<I", V72.KEY_ORIG))
    uc.mem_write(V72.FUNNEL_SITE, struct.pack("<I", V72.FUNNEL_ORIG))
    uc.mem_write(V72.LIVE_HOOK, struct.pack("<I", V72.LIVE_ORIG))
    uc.mem_write(V72.STILL_HOOK, struct.pack("<I", V72.STILL_ORIG))
    uc.mem_write(V72.VIS_SITE, struct.pack("<I", V72.VIS_ORIG))
    uc.mem_write(V72.REC_LIMIT_SITE, struct.pack("<H", V72.REC_LIMIT_ORIG))
    uc.mem_write(V60.BR_CLAMP_SITE, struct.pack("<H", V60.BR_CLAMP_ORIG))
    uc.mem_write(V72.SCREEN_CTX + 0x2C, struct.pack("<I", SURF_REC))
    uc.mem_write(SURF_REC, struct.pack("<IIHHHHII", 0, 0x097AA200, 1024, 768, 4096, 0, FB_A, FB_B))

    vfs = V50S.StreamVirtualFS()
    vfs.install(uc)
    meta = {"acre_calls": 0, "dly_calls": 0, "stop_after_dly": 1, "card_present": 1, "inject_race_on_write": False}

    def hook(u: Uc, addr: int, size: int, _ud) -> None:
        if addr in (V72.DCACHE_CLEAN, V72.HELPER_VA, V72.EGL_WAIT_CLIENT,
                    V72.LOCK13_ACQ, V72.LOCK13_REL, V72.VIS_REAPPLY, V72.KEY_TARGET, V72.LUT_ORIG_RT):
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == V72.FS_WRITE_VA and meta["inject_race_on_write"]:
            # Simulate concurrent user keypress bumping BG_CFG_GEN_VA mid-FS_WRITE!
            meta["inject_race_on_write"] = False
            g = struct.unpack("<I", u.mem_read(V72.BG_CFG_GEN_VA, 4))[0]
            u.mem_write(V72.BG_CFG_GEN_VA, struct.pack("<I", g + 1))
            u.mem_write(V72.STATE_VA + V2.S_STRENGTH, struct.pack("<I", 6))
        if addr == (V72.ACRE_TSK & ~1):
            meta["acre_calls"] += 1
            ctsk = struct.unpack("<6I", u.mem_read(u.reg_read(UC_ARM_REG_R0), 24))
            tid = 77
            u.mem_write(V72.TASK_PTR_ARR + (tid - 1) * 4, struct.pack("<I", TCB_MOCK))
            u.mem_write(TCB_MOCK, struct.pack("<I", V72.THRD_MAGIC))
            u.mem_write(TCB_MOCK + 0xD8, struct.pack("<I", ctsk[2]))
            u.reg_write(UC_ARM_REG_R0, tid)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif addr == (V72.DLY_TSK & ~1):
            meta["dly_calls"] += 1
            if meta["dly_calls"] > meta["stop_after_dly"]:
                u.emu_stop()
                return
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif addr == (V72.CARD_PRESENT_FN & ~1):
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


def main() -> None:
    # 1. Lint
    r = subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
                        "g95-tools/g95_nova_v7_2_zh_build.py", "g95-tools/g95_nova_v7_2_zh_verify.py"],
                       cwd=BASE, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr

    # 2. Binary Contract Audit
    blob = open(V72.OUT, "rb").read()
    magic, ver, sz, entry, load, crc_stored, _, _ = struct.unpack_from("<4sIIIIIII", blob, 0)
    assert magic == b"G95P" and sz == len(blob) == V72.PLUGIN_SIZE and load + sz <= 0x847F0000
    z = bytearray(blob); struct.pack_into("<I", z, 0x14, 0)
    assert (zlib.crc32(z) & 0xFFFFFFFF) == crc_stored
    # Verify 8-byte aligned push.w {r4-r8, lr} at BG_TASK_OFF (0xE92D 0x41F0)
    h1, h2 = struct.unpack_from("<HH", blob, V72.BG_TASK_OFF)
    assert (h1, h2) == (0xE92D, 0x41F0), f"BG task prologue not 8-byte aligned: {hex(h1)} {hex(h2)}"

    # 3. Unicorn 3x Consecutive Auto-Save + Concurrent Modification + Overlay Persistence
    uc, vfs, meta = make_sim(blob)
    call(uc, V72.INST_VA)
    assert meta["acre_calls"] == 1
    assert struct.unpack("<H", uc.mem_read(V60.BR_CLAMP_SITE, 2))[0] == V60.BR_CLAMP_ORIG

    # Open menu & simulate Save #1: Velvia 50 (80%) + Acros 100 (50%) + Preset 1
    uc.mem_write(V72.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    uc.mem_write(V72.STATE_VA + V2.S_LUT_ON, struct.pack("<I", 1))
    uc.mem_write(V72.STATE_VA + V2.S_FILM, struct.pack("<I", 0))
    uc.mem_write(V72.STATE_VA + V2.S_STRENGTH, struct.pack("<I", 8))
    uc.mem_write(V72.STATE_VA + V72.S_LUT2_FILM_B, bytes([4]))      # Acros 100
    uc.mem_write(V72.STATE_VA + V72.S_LUT2_STR_B, bytes([5]))       # 50%
    uc.mem_write(V72.STATE_VA + V2.S_VID_UNLIM, struct.pack("<I", 1))
    uc.mem_write(V72.STATE_VA + V72.S_PRESETS,
                 struct.pack("<II", 1 | (0 << 8) | (8 << 16) | (4 << 24), 5 | (1 << 16) | 0x01000000))
    uc.mem_write(V72.STATE_VA + V2.S_SCANS, struct.pack("<I", 100))
    uc.mem_write(V72.BG_LAST_KEY_VA, struct.pack("<I", 50))
    uc.mem_write(V72.BG_CFG_GEN_VA, struct.pack("<I", 1))
    meta["dly_calls"] = 0
    call(uc, V72.BG_TASK_VA, expect_stop=False)
    assert struct.unpack("<I", uc.mem_read(V72.BG_SAVED_GEN_VA, 4))[0] == 1
    assert struct.unpack("<I", uc.mem_read(V72.STATE_VA + V72.S_BG_SAVES, 4))[0] == 1

    # Save #2 WITH concurrent race (injects Mod #3 -> gen=3 mid-FS_WRITE!) + Overlays (2.39:1 + Safe Frame)
    uc.mem_write(V72.STATE_VA + V72.S_OVL_GUIDE_B, bytes([1]))      # 2.39:1
    uc.mem_write(V72.STATE_VA + V72.S_OVL_SAFE_B, bytes([1]))       # 90% Safe Frame
    uc.mem_write(V72.BG_CFG_GEN_VA, struct.pack("<I", 2))
    meta["inject_race_on_write"] = True
    meta["dly_calls"] = 0
    call(uc, V72.BG_TASK_VA, expect_stop=False)
    assert struct.unpack("<I", uc.mem_read(V72.BG_SAVED_GEN_VA, 4))[0] == 2
    assert struct.unpack("<I", uc.mem_read(V72.BG_CFG_GEN_VA, 4))[0] == 3  # concurrent mod captured!

    # Next tick automatically saves Mod #3 (S_STRENGTH = 6)!
    meta["dly_calls"] = 0
    call(uc, V72.BG_TASK_VA, expect_stop=False)
    assert struct.unpack("<I", uc.mem_read(V72.BG_SAVED_GEN_VA, 4))[0] == 3
    assert struct.unpack("<I", uc.mem_read(V72.STATE_VA + V72.S_BG_SAVES, 4))[0] == 3

    # Verify cold boot restores ALL settings including Overlays & Mod #3 strength=6!
    cfg_bytes = vfs.files["A:\\G95CFG.BIN"]
    uc2, vfs2, _ = make_sim(blob)
    vfs2.files["A:\\G95CFG.BIN"] = cfg_bytes
    call(uc2, V72.INST_VA)
    assert struct.unpack("<I", uc2.mem_read(V72.STATE_VA + V2.S_STRENGTH, 4))[0] == 6
    assert uc2.mem_read(V72.STATE_VA + V72.S_OVL_GUIDE_B, 1)[0] == 1
    assert uc2.mem_read(V72.STATE_VA + V72.S_OVL_SAFE_B, 1)[0] == 1
    assert uc2.mem_read(V72.STATE_VA + V72.S_LUT2_FILM_B, 1)[0] == 4
    assert uc2.mem_read(V72.STATE_VA + V72.S_LUT2_STR_B, 1)[0] == 5

    # 4. Render 4 Key WYSIWYG PNGs for Rule 15.4 Visual Gate
    def snap(page: int, row: int, pre_ret: int, fn: str, film: int | None = None) -> None:
        uc.mem_write(V72.STATE_VA + V2.S_PAGE, struct.pack("<I", page))
        uc.mem_write(V72.STATE_VA + V2.S_ROW, struct.pack("<I", row))
        uc.mem_write(V72.STATE_VA + V72.S_PRE_RET_B, bytes([pre_ret]))
        if film is not None:
            uc.mem_write(V72.STATE_VA + V2.S_FILM, struct.pack("<I", film))
            uc.mem_write(V72.STATE_VA + V2.S_SCROLL, struct.pack("<I", max(0, film - 2)))
        call(uc, V72.REDRAW_VA, 1)
        V70S.write_png(os.path.join(V72.OUT_DIR, fn),
                       bytes(uc.mem_read(FB_B, V72.VIEW_H * 4096)), V72.VIEW_W, V72.VIEW_H, 4096)

    snap(7, 0, 0, "preview_preset_occ_v72.png")       # Page 7: Occupied Preset 1 full details!
    snap(7, 1, 1, "preview_preset_empty_v72.png")     # Page 7: Empty Preset 2 in Save mode!
    snap(6, 0, 0, "preview_film24_v72.png", film=3)   # Page 6: 24-Film Style Card (Cl.Neg)!
    snap(1, 3, 0, "preview_film_stack_v72.png", film=0)  # Page 1: Dual-LUT + top bar '+叠' badge!

    print("NOVA v7.2 ZH VERIFY ALL PASS (lint + audit + 3x consecutive & concurrent auto-save + overlay persistence + 4 PNGs)")


if __name__ == "__main__":
    main()
