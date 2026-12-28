#!/usr/bin/env python3
"""Full Audit + Half-Shutter + Playable Q23 OpenGate/C4K + Back-Buffer Rec Tally + ISA/ABI Gate for G95 NOVA v8.6."""
from __future__ import annotations

import os
import struct
import subprocess
import sys
import zlib

from capstone import CS_ARCH_ARM, CS_MODE_THUMB, Cs
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM, Uc
from unicorn.arm_const import (
    UC_ARM_REG_CPSR, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP,
)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v5_0_zh_sim as V50S                               # noqa: E402
import g95_nova_v6_0_zh_build as V60                              # noqa: E402
import g95_nova_v7_0_zh_sim as V70S                               # noqa: E402
import g95_nova_v8_5_zh_verify as V85V                            # noqa: E402
import g95_nova_v8_6_zh_build as V86                              # noqa: E402

STOP_PC = 0x847F8000
FB_A = 0x19D5C800
FB_B = 0x19A5C800
SURF_REC = 0x07F9F760
OUT_IDX_VA = 0x847C9D00
TCB_MOCK = 0x0623D000

ALLOWED_EXT_THUMB_BRANCHES = {
    V86.LUT_ORIG_RT, V86.FUNNEL_CONT, V86.KEY_TARGET,
    V86.FS_OPEN, V86.FS_CLOSE, V86.FS_READ, V86.FS_WRITE,
    V86.FS_PARSE, V86.FS_FLUSH, V86.EGL_WAIT_CLIENT,
}


def audit_binary_isa(blob: bytes) -> None:
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    bad = []
    for ins in md.disasm(blob[0x20:V86.DATA_OFF], V86.PLUGIN_LOAD + 0x20):
        if ins.mnemonic in ("bl", "b.w") and ins.op_str.startswith("#"):
            tgt = int(ins.op_str[1:], 16)
            if not (V86.PLUGIN_LOAD <= tgt < V86.PLUGIN_LOAD + V86.DATA_OFF):
                if tgt not in ALLOWED_EXT_THUMB_BRANCHES:
                    bad.append((hex(ins.address), ins.mnemonic, hex(tgt)))
    assert not bad, f"FORBIDDEN external Thumb branch: {bad}"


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
    uc.mem_write(V86.PLUGIN_LOAD, blob)
    uc.mem_write(V86.KEY_SITE, struct.pack("<I", V86.KEY_ORIG))
    uc.mem_write(V86.FUNNEL_SITE, struct.pack("<I", V86.FUNNEL_ORIG))
    uc.mem_write(V86.LIVE_HOOK, struct.pack("<I", V86.LIVE_ORIG))
    uc.mem_write(V86.STILL_HOOK, struct.pack("<I", V86.STILL_ORIG))
    uc.mem_write(V86.VIS_SITE, struct.pack("<I", V86.VIS_ORIG))
    uc.mem_write(V86.REC_LIMIT_SITE, struct.pack("<H", V86.REC_LIMIT_ORIG))
    uc.mem_write(V60.BR_CLAMP_SITE, struct.pack("<H", V60.BR_CLAMP_ORIG))
    # Populate exact stock Q23 row (0x8446E730) from 03_program.bin!
    q23_stock = bytes.fromhex(
        "79000000010000000000000007000000000000000000000000e1f50500000000"
        "0800000001000000000000003100000031000000513233001b000000"
    )
    uc.mem_write(V86.Q23_ROW_VA, q23_stock)
    uc.mem_write(V86.AE_ENTRY_VA, struct.pack("<HHHHI", 0x0600, 0x0100, 0x0500, 0x0000, V86.AE_SELF_PTR))
    uc.mem_write(V86.AE_FLASH1_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0100))
    uc.mem_write(V86.AE_FLASH2_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0300))
    uc.mem_write(V86.MTX_STATE_VA, struct.pack("<I", 2))
    uc.mem_write(V86.CAMINFO_NVRAM_VA, struct.pack("<III", 428, 14286, 17))
    uc.mem_write(V86.REC_STATE_VA, struct.pack("<I", 0))
    uc.mem_write(V86.SCREEN_CTX + 0x2C, struct.pack("<I", SURF_REC))
    # Front buffer = 1 (FB_B) -> incoming back buffer MUST be FB_A!
    uc.mem_write(SURF_REC, struct.pack("<IIHHHHII", 0, 0x097AA200, 1024, 768, 4096, 1, FB_A, FB_B))
    uc.mem_write(V86.DCACHE_CLEAN, struct.pack("<I", 0xE12FFF1E))

    vfs = V50S.StreamVirtualFS()
    vfs.install(uc)
    meta = {
        "acre_calls": 0, "dly_calls": 0, "stop_after_dly": 1, "card_present": 1,
        "dcache_arm_calls": 0, "helper_arm_calls": 0, "egl_wait_calls": 0,
    }

    def hook(u: Uc, addr: int, size: int, _ud) -> None:
        t_bit = (u.reg_read(UC_ARM_REG_CPSR) >> 5) & 1
        if addr == V86.DCACHE_CLEAN:
            assert t_bit == 0, f"ISA FAULT: DCACHE_CLEAN called in THUMB mode! LR={hex(u.reg_read(UC_ARM_REG_LR))}"
            meta["dcache_arm_calls"] += 1
            return
        if addr == V86.HELPER_VA:
            assert t_bit == 0
            meta["helper_arm_calls"] += 1
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == V86.EGL_WAIT_CLIENT:
            assert t_bit == 1
            meta["egl_wait_calls"] += 1
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr in (V86.LOCK13_ACQ, V86.LOCK13_REL, V86.VIS_REAP_VA, V86.VIS_REAPPLY,
                    V86.KEY_TARGET, V86.LUT_ORIG_RT):
            assert t_bit == 1
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == (V86.ACRE_TSK & ~1):
            assert t_bit == 1
            meta["acre_calls"] += 1
            ctsk = struct.unpack("<6I", u.mem_read(u.reg_read(UC_ARM_REG_R0), 24))
            tid = 77
            u.mem_write(V86.TASK_PTR_ARR + (tid - 1) * 4, struct.pack("<I", TCB_MOCK))
            u.mem_write(TCB_MOCK, struct.pack("<I", V86.THRD_MAGIC))
            u.mem_write(TCB_MOCK + 0xD8, struct.pack("<I", ctsk[2]))
            u.reg_write(UC_ARM_REG_R0, tid)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif addr == (V86.DLY_TSK & ~1):
            assert t_bit == 1
            meta["dly_calls"] += 1
            if meta["dly_calls"] > meta["stop_after_dly"]:
                u.emu_stop()
                return
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif addr == (V86.CARD_PRESENT_FN & ~1):
            assert t_bit == 1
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
    uc.mem_write(V86.KEY_STATE, struct.pack("<I", key_bit))
    call(uc, V86.KEY_STUB_VA)
    uc.mem_write(V86.KEY_STATE, struct.pack("<I", 0))
    call(uc, V86.KEY_STUB_VA)


def main() -> None:
    r = subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
                        "g95-tools/g95_nova_v8_6_zh_build.py", "g95-tools/g95_nova_v8_6_zh_verify.py"],
                       cwd=BASE, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr

    V85V.audit_state_zero_overlap()

    blob = open(V86.OUT, "rb").read()
    magic, ver, sz, entry, load, crc_stored, _, _ = struct.unpack_from("<4sIIIIIII", blob, 0)
    assert magic == b"G95P" and ver == 0x00200001 and entry == 0x20 and sz == len(blob) == V86.PLUGIN_SIZE
    assert load + sz <= 0x847F0000
    z = bytearray(blob)
    struct.pack_into("<I", z, 0x14, 0)
    assert (zlib.crc32(z) & 0xFFFFFFFF) == crc_stored
    audit_binary_isa(blob)

    uc, vfs, meta = make_sim(blob)
    call(uc, V86.INST_VA)
    assert meta["acre_calls"] == 1 and meta["helper_arm_calls"] == 1 and meta["dcache_arm_calls"] == 9

    # 1. Long-press MENU opens menu, then HALF-SHUTTER (0x100) closes menu immediately!
    for _ in range(V86.HOLD_SCANS):
        uc.mem_write(V86.KEY_STATE, struct.pack("<I", 0x10))
        call(uc, V86.KEY_STUB_VA)
    assert (struct.unpack("<I", uc.mem_read(V86.STATE_VA + V2.S_FLAGS, 4))[0] & 1) == 1
    uc.mem_write(V86.KEY_STATE, struct.pack("<I", 0))
    call(uc, V86.KEY_STUB_VA)
    # Press Half-Shutter (0x100) -> MUST close menu!
    press_key(uc, 0x100)
    assert (struct.unpack("<I", uc.mem_read(V86.STATE_VA + V2.S_FLAGS, 4))[0] & 1) == 0, "Half-shutter MUST close menu!"

    # 2. Back-buffer Rec Tally test (front=1 -> FB_B; incoming back buffer MUST be FB_A!)
    uc.mem_write(V86.STATE_VA + V86.S_OVL_REC_B, bytes([1]))
    uc.mem_write(V86.REC_STATE_VA, struct.pack("<I", 5))
    assert call(uc, V86.SWAP_VA, 0xDEADBEEF, OUT_IDX_VA) == 0
    assert struct.unpack("<I", uc.mem_read(FB_A, 4))[0] == V86.COL_REC_RED, "Rec Tally MUST draw on incoming back buffer FB_A!"
    uc.mem_write(V86.REC_STATE_VA, struct.pack("<I", 0))

    # 3. Playable Q23 RAM Row Patch (Open Gate 4:3 -> 0x33, Cinema 4K -> 0x1C, Stock -> 0x31)
    uc.mem_write(V86.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    uc.mem_write(V86.STATE_VA + V2.S_PAGE, struct.pack("<I", 2))
    uc.mem_write(V86.STATE_VA + V2.S_ROW, struct.pack("<I", 2))
    press_key(uc, 0x02)  # Open Gate 4:3 ON
    assert struct.unpack("<I", uc.mem_read(V86.Q23_ROW_VA + 0x20, 4))[0] == V86.Q23_CLS_OG43
    assert struct.unpack("<II", uc.mem_read(V86.Q23_ROW_VA + 0x2C, 8)) == (V86.Q23_ENG_OG43, V86.Q23_ENG_OG43)
    assert struct.unpack("<I", uc.mem_read(V86.Q23_ROW_VA + 0x34, 4))[0] == V86.Q23_TAG_U32

    uc.mem_write(V86.STATE_VA + V2.S_ROW, struct.pack("<I", 3))
    press_key(uc, 0x02)  # Cinema 4K ON
    assert struct.unpack("<I", uc.mem_read(V86.Q23_ROW_VA + 0x20, 4))[0] == V86.Q23_CLS_C4K
    assert struct.unpack("<II", uc.mem_read(V86.Q23_ROW_VA + 0x2C, 8)) == (V86.Q23_ENG_C4K, V86.Q23_ENG_C4K)
    assert struct.unpack("<I", uc.mem_read(V86.Q23_ROW_VA + 0x34, 4))[0] == V86.Q23_TAG_U32

    press_key(uc, 0x02)  # OFF -> restores stock 0x08 / 0x31
    assert struct.unpack("<I", uc.mem_read(V86.Q23_ROW_VA + 0x20, 4))[0] == V86.Q23_CLS_STOCK
    assert struct.unpack("<II", uc.mem_read(V86.Q23_ROW_VA + 0x2C, 8)) == (V86.Q23_ENG_STOCK, V86.Q23_ENG_STOCK)

    # Recording guard
    uc.mem_write(V86.REC_STATE_VA, struct.pack("<I", 5))
    uc.mem_write(V86.STATE_VA + V86.S_VID_MODE_B, bytes([2]))
    call(uc, V86.VID_APPLY_VA)
    assert struct.unpack("<I", uc.mem_read(V86.Q23_ROW_VA + 0x2C, 4))[0] == V86.Q23_ENG_STOCK

    # Render Page 5 Tools PNG (verify NOVA V8.6)
    uc.mem_write(V86.STATE_VA + V2.S_PAGE, struct.pack("<I", 5))
    uc.mem_write(V86.STATE_VA + V2.S_ROW, struct.pack("<I", 4))
    call(uc, V86.REDRAW_VA, 1)
    V70S.write_png(os.path.join(V86.OUT_DIR, "preview_tools_v86.png"),
                   bytes(uc.mem_read(FB_B, V86.VIEW_H * 4096)), V86.VIEW_W, V86.VIEW_H, 4096)

    print(f"NOVA v8.6 ZH VERIFY ALL PASS (lint + zero-overlap + ISA + half-shutter close + "
          f"backbuf Rec Tally + playable Q23 OpenGate/C4K + {meta['dcache_arm_calls']} ARM DCACHE_CLEAN + 1 PNG)")


if __name__ == "__main__":
    main()
