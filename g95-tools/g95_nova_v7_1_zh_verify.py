#!/usr/bin/env python3
"""Full Audit + Unicorn Hardware Regression + Preflight for G95 NOVA v7.1 ZH (Rule 14 + Rule 15)."""
from __future__ import annotations

import os
import struct
import subprocess
import sys
import zlib

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP,
)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v5_0_zh_sim as V50S                               # noqa: E402
import g95_nova_v6_0_zh_build as V60                              # noqa: E402
import g95_nova_v7_0_zh_sim as V70S                               # noqa: E402
import g95_nova_v7_1_zh_build as V71                              # noqa: E402

STOP_PC = 0x847F8000
FB_A = 0x19D5C800
FB_B = 0x19A5C800
SURF_REC = 0x07F9F760
TCB_MOCK = 0x0623D000


def main() -> None:
    # 1. Lint
    r = subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
                        "g95-tools/g95_nova_v7_1_zh_build.py", "g95-tools/g95_nova_v7_1_zh_verify.py"],
                       cwd=BASE, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr

    # 2. Binary Contract Audit
    blob = open(V71.OUT, "rb").read()
    magic, ver, sz, entry, load, crc_stored, _, _ = struct.unpack_from("<4sIIIIIII", blob, 0)
    assert magic == b"G95P" and sz == len(blob) == V71.PLUGIN_SIZE and load == V71.PLUGIN_LOAD
    z = bytearray(blob); struct.pack_into("<I", z, 0x14, 0)
    assert (zlib.crc32(z) & 0xFFFFFFFF) == crc_stored

    # Verify CARD_PRESENT_FN prologue in real 03_program.bin
    prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    cp_hw = struct.unpack_from("<H", prog, A.runtime_to_program_link(V71.CARD_PRESENT_FN & ~1) - A.PROGRAM_LINK_BASE)[0]
    assert cp_hw == 0x4601, hex(cp_hw)  # mov r1, r0

    # 3. Unicorn Sim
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
    uc.mem_write(V71.PLUGIN_LOAD, blob)
    uc.mem_write(V71.KEY_SITE, struct.pack("<I", V71.KEY_ORIG))
    uc.mem_write(V71.FUNNEL_SITE, struct.pack("<I", V71.FUNNEL_ORIG))
    uc.mem_write(V71.LIVE_HOOK, struct.pack("<I", V71.LIVE_ORIG))
    uc.mem_write(V71.STILL_HOOK, struct.pack("<I", V71.STILL_ORIG))
    uc.mem_write(V71.VIS_SITE, struct.pack("<I", V71.VIS_ORIG))
    uc.mem_write(V71.REC_LIMIT_SITE, struct.pack("<H", V71.REC_LIMIT_ORIG))
    uc.mem_write(V60.BR_CLAMP_SITE, struct.pack("<H", V60.BR_CLAMP_ORIG))
    uc.mem_write(V71.SCREEN_CTX + 0x2C, struct.pack("<I", SURF_REC))
    uc.mem_write(SURF_REC, struct.pack("<IIHHHHII", 0, 0x097AA200, 1024, 768, 4096, 0, FB_A, FB_B))

    vfs = V50S.StreamVirtualFS()
    vfs.install(uc)
    meta = {"acre_calls": 0, "dly_calls": 0, "stop_after_dly": 1, "card_present": 0, "bg_called_redraw": False, "in_bg": False}

    def hook(u: Uc, addr: int, size: int, _ud) -> None:
        if addr == V71.REDRAW_VA and meta["in_bg"]:
            meta["bg_called_redraw"] = True
        if addr in (V71.DCACHE_CLEAN, V71.HELPER_VA, V71.EGL_WAIT_CLIENT,
                    V71.LOCK13_ACQ, V71.LOCK13_REL, V71.VIS_REAPPLY, V71.KEY_TARGET, V71.LUT_ORIG_RT):
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == (V71.ACRE_TSK & ~1):
            meta["acre_calls"] += 1
            ctsk = struct.unpack("<6I", u.mem_read(u.reg_read(UC_ARM_REG_R0), 24))
            tid = 77
            u.mem_write(V71.TASK_PTR_ARR + (tid - 1) * 4, struct.pack("<I", TCB_MOCK))
            u.mem_write(TCB_MOCK, struct.pack("<I", V71.THRD_MAGIC))
            u.mem_write(TCB_MOCK + 0xD8, struct.pack("<I", ctsk[2]))
            u.reg_write(UC_ARM_REG_R0, tid)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif addr == (V71.DLY_TSK & ~1):
            meta["dly_calls"] += 1
            if meta["dly_calls"] > meta["stop_after_dly"]:
                u.emu_stop()
                return
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif addr == (V71.CARD_PRESENT_FN & ~1):
            u.reg_write(UC_ARM_REG_R0, meta["card_present"])
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, hook)

    def call(fn: int, r0: int = 0, sp: int = 0x847C9E00) -> int:
        uc.reg_write(UC_ARM_REG_SP, sp)
        uc.reg_write(UC_ARM_REG_R0, r0)
        uc.reg_write(UC_ARM_REG_LR, STOP_PC | 1)
        uc.emu_start(fn | 1, STOP_PC, count=5000000)
        return uc.reg_read(UC_ARM_REG_R0)

    # Boot & verify S_BG_TID recorded in STATE_VA
    call(V71.INST_VA)
    assert meta["acre_calls"] == 1
    assert struct.unpack("<I", uc.mem_read(V71.STATE_VA + V71.S_BG_TID, 4))[0] == 77
    assert struct.unpack("<H", uc.mem_read(V60.BR_CLAMP_SITE, 2))[0] == V60.BR_CLAMP_ORIG

    # Open menu & mark dirty + debounced
    uc.mem_write(V71.STATE_VA + V2.S_LUT_ON, struct.pack("<I", 1))
    uc.mem_write(V71.STATE_VA + V2.S_FILM, struct.pack("<I", 2))
    uc.mem_write(V71.STATE_VA + V2.S_STRENGTH, struct.pack("<I", 7))
    uc.mem_write(V71.STATE_VA + V71.S_LUT2_FILM_B, bytes([4]))
    uc.mem_write(V71.STATE_VA + V71.S_LUT2_STR_B, bytes([4]))
    uc.mem_write(V71.STATE_VA + V2.S_PAGE, struct.pack("<I", 1))
    uc.mem_write(V71.STATE_VA + V2.S_ROW, struct.pack("<I", 3))
    uc.mem_write(V71.STATE_VA + V2.S_FLAGS, struct.pack("<I", 0x09))
    uc.mem_write(V71.STATE_VA + V2.S_SCANS, struct.pack("<I", 200))
    uc.mem_write(V71.BG_LAST_KEY_VA, struct.pack("<I", 150))

    # Card absent -> ZERO write
    meta["card_present"] = 0; meta["dly_calls"] = 0; meta["in_bg"] = True
    call(V71.BG_TASK_VA)
    meta["in_bg"] = False
    assert "A:\\G95CFG.BIN" not in vfs.files
    assert struct.unpack("<I", uc.mem_read(V71.STATE_VA + V71.S_BG_TICKS, 4))[0] == 1

    # Card present -> auto-saves 68 B G95CFG.BIN, NEVER calls REDRAW_VA, sets S_FLAGS |= 0x80!
    meta["card_present"] = 1; meta["dly_calls"] = 0; meta["in_bg"] = True
    call(V71.BG_TASK_VA)
    meta["in_bg"] = False
    assert not meta["bg_called_redraw"], "bg_task_v71 must NEVER touch framebuffer!"
    assert "A:\\G95CFG.BIN" in vfs.files and len(vfs.files["A:\\G95CFG.BIN"]) == 68
    fl = struct.unpack("<I", uc.mem_read(V71.STATE_VA + V2.S_FLAGS, 4))[0]
    assert (fl & 8) == 0 and (fl & 0x80) == 0x80, hex(fl)
    assert struct.unpack("<I", uc.mem_read(V71.STATE_VA + V71.S_BG_SAVES, 4))[0] == 1

    # Single-threaded key_stub_v71 consumes 0x80 and redraws '已自动保存' cleanly!
    call(V71.KEY_STUB_VA)
    fl2 = struct.unpack("<I", uc.mem_read(V71.STATE_VA + V2.S_FLAGS, 4))[0]
    assert (fl2 & 0x80) == 0, "key_stub_v71 did not consume 0x80 refresh flag!"
    V70S.write_png(os.path.join(V71.OUT_DIR, "preview_v71.png"),
                   bytes(uc.mem_read(FB_B, V71.VIEW_H * 4096)), V71.VIEW_W, V71.VIEW_H, 4096)

    # Close menu via K_HALF (0x100) -> BOTH bufA and bufB 100% transparent (ZERO leftover menu!)
    uc.mem_write(V71.KEY_STATE, struct.pack("<I", 0x100))
    call(V71.KEY_STUB_VA)
    assert all(b == 0 for b in uc.mem_read(FB_A, V71.VIEW_H * 4096)), "Leftover pixels in FB_A after close!"
    assert all(b == 0 for b in uc.mem_read(FB_B, V71.VIEW_H * 4096)), "Leftover pixels in FB_B after close!"

    print("NOVA v7.1 ZH VERIFY ALL PASS (lint + audit + HW card-detect auto-save + single-thread redraw + zero-residue close)")


if __name__ == "__main__":
    main()
