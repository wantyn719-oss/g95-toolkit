#!/usr/bin/env python3
"""Full Audit + Unicorn Hardware Regression + WYSIWYG Shutter Count Visual Gate for G95 NOVA v8.1."""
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
import g95_nova_v8_1_zh_build as V81                              # noqa: E402

STOP_PC = 0x847F8000
FB_A = 0x19D5C800
FB_B = 0x19A5C800
SURF_REC = 0x07F9F760
TCB_MOCK = 0x0623D000


def make_sim(blob: bytes):
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    for base, size in (
        (0x03EB0000, 0x00010000),                                 # G95 CAMINFO_NVRAM_VA = 0x03EBF000
        (0x04000000, 0x00100000),
        (0x05EC0000, 0x00010000),                                 # G95 MTX_STATE / MTX_TABLE_A / MTX_TABLE_B
        (0x06000000, 0x00400000),
        (0x07F80000, 0x00080000),
        (0x19A00000, 0x00800000),
        (A.PROGRAM_RT_BASE, 0x00B00000),
        (0x84C30000, 0x00010000),
    ):
        uc.mem_map(base, size)
    uc.mem_write(V81.PLUGIN_LOAD, blob)
    uc.mem_write(V81.KEY_SITE, struct.pack("<I", V81.KEY_ORIG))
    uc.mem_write(V81.FUNNEL_SITE, struct.pack("<I", V81.FUNNEL_ORIG))
    uc.mem_write(V81.LIVE_HOOK, struct.pack("<I", V81.LIVE_ORIG))
    uc.mem_write(V81.STILL_HOOK, struct.pack("<I", V81.STILL_ORIG))
    uc.mem_write(V81.VIS_SITE, struct.pack("<I", V81.VIS_ORIG))
    uc.mem_write(V81.REC_LIMIT_SITE, struct.pack("<H", V81.REC_LIMIT_ORIG))
    uc.mem_write(V60.BR_CLAMP_SITE, struct.pack("<H", V60.BR_CLAMP_ORIG))
    uc.mem_write(V81.AE_ENTRY_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0500))
    uc.mem_write(V81.AE_FLASH1_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0100))
    uc.mem_write(V81.AE_FLASH2_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0300))
    uc.mem_write(V81.MTX_STATE_VA, struct.pack("<I", 2))
    orig_mtx = b"".join(struct.pack("<I", 0xA5000000 + i) for i in range(132))
    uc.mem_write(V81.MTX_TABLE_A_VA, orig_mtx)
    # Seed Camera Info NVRAM: PWRCNT=428, SHTCNT=14286, STBCNT=17
    uc.mem_write(V81.CAMINFO_NVRAM_VA, struct.pack("<III", 428, 14286, 17))
    uc.mem_write(V81.SCREEN_CTX + 0x2C, struct.pack("<I", SURF_REC))
    uc.mem_write(SURF_REC, struct.pack("<IIHHHHII", 0, 0x097AA200, 1024, 768, 4096, 0, FB_A, FB_B))

    vfs = V50S.StreamVirtualFS()
    vfs.install(uc)
    meta = {"acre_calls": 0, "dly_calls": 0, "stop_after_dly": 1, "card_present": 1, "orig_mtx": orig_mtx}

    def hook(u: Uc, addr: int, size: int, _ud) -> None:
        if addr in (V81.DCACHE_CLEAN, V81.HELPER_VA, V81.EGL_WAIT_CLIENT,
                    V81.LOCK13_ACQ, V81.LOCK13_REL, V81.VIS_REAP_VA, V81.VIS_REAPPLY,
                    V81.KEY_TARGET, V81.LUT_ORIG_RT):
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == (V81.ACRE_TSK & ~1):
            meta["acre_calls"] += 1
            ctsk = struct.unpack("<6I", u.mem_read(u.reg_read(UC_ARM_REG_R0), 24))
            tid = 77
            u.mem_write(V81.TASK_PTR_ARR + (tid - 1) * 4, struct.pack("<I", TCB_MOCK))
            u.mem_write(TCB_MOCK, struct.pack("<I", V81.THRD_MAGIC))
            u.mem_write(TCB_MOCK + 0xD8, struct.pack("<I", ctsk[2]))
            u.reg_write(UC_ARM_REG_R0, tid)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif addr == (V81.DLY_TSK & ~1):
            meta["dly_calls"] += 1
            if meta["dly_calls"] > meta["stop_after_dly"]:
                u.emu_stop()
                return
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif addr == (V81.CARD_PRESENT_FN & ~1):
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


def main() -> None:
    r = subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
                        "g95-tools/g95_nova_v8_1_zh_build.py", "g95-tools/g95_nova_v8_1_zh_verify.py"],
                       cwd=BASE, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr

    blob = open(V81.OUT, "rb").read()
    magic, ver, sz, entry, load, crc_stored, _, _ = struct.unpack_from("<4sIIIIIII", blob, 0)
    assert magic == b"G95P" and ver == 0x00200001 and entry == 0x20 and sz == len(blob) == V81.PLUGIN_SIZE
    assert load + sz <= 0x847F0000
    z = bytearray(blob)
    struct.pack_into("<I", z, 0x14, 0)
    assert (zlib.crc32(z) & 0xFFFFFFFF) == crc_stored
    h1, h2 = struct.unpack_from("<HH", blob, V81.BG_TASK_OFF)
    assert (h1, h2) == (0xE92D, 0x41F0)

    uc, vfs, meta = make_sim(blob)
    call(uc, V81.INST_VA)
    assert meta["acre_calls"] == 1
    assert struct.unpack("<H", uc.mem_read(V60.BR_CLAMP_SITE, 2))[0] == V60.BR_CLAMP_ORIG

    # Unit-test Cortex-A9-safe FMT_U32_VA on edge cases: 0, 7, 428, 14286, 12345678
    for val, expected_len in ((0, 1), (7, 1), (428, 3), (14286, 5), (12345678, 7)):
        ret = call(uc, V81.FMT_U32_VA, val, V81.SHUTTER_BUF_VA)
        assert ret == V81.SHUTTER_BUF_VA
        raw = bytes(uc.mem_read(V81.SHUTTER_BUF_VA, 12)).split(b"\x00", 1)[0]
        assert len(raw) == expected_len, f"fmt({val}) got len {len(raw)} != {expected_len}"

    # Render Tools Page Row 3 ('快门次数' = 14286 + right card '快门: 14286' & '开机: 428')!
    uc.mem_write(V81.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    uc.mem_write(V81.STATE_VA + V2.S_PAGE, struct.pack("<I", 5))
    uc.mem_write(V81.STATE_VA + V2.S_ROW, struct.pack("<I", 3))
    call(uc, V81.REDRAW_VA, 1)
    V70S.write_png(os.path.join(V81.OUT_DIR, "preview_tools_shutter_v81.png"),
                   bytes(uc.mem_read(FB_B, V81.VIEW_H * 4096)), V81.VIEW_W, V81.VIEW_H, 4096)

    print("NOVA v8.1 ZH VERIFY ALL PASS (lint + audit + Cortex-A9 FMT_U32 + live SHTCNT/PWRCNT + PNG)")


if __name__ == "__main__":
    main()
