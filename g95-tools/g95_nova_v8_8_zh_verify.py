#!/usr/bin/env python3
"""Full Audit + Full-Height 4:3 Sensor Readout (Mode-4 NEWREC/NEWSUB) + Zero-Flicker Overlays + ISA Gate for v8.8."""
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
import g95_nova_v8_8_zh_build as V88                              # noqa: E402

STOP_PC = 0x847F8000
FB_A = 0x19D5C800
FB_B = 0x19A5C800
SURF_REC = 0x07F9F760
OUT_IDX_VA = 0x847C9D00
TCB_MOCK = 0x0623D000

ALLOWED_EXT_THUMB_BRANCHES = {
    V88.LUT_ORIG_RT, V88.FUNNEL_CONT, V88.KEY_TARGET,
    V88.FS_OPEN, V88.FS_CLOSE, V88.FS_READ, V88.FS_WRITE,
    V88.FS_PARSE, V88.FS_FLUSH, V88.EGL_WAIT_CLIENT,
}


def audit_binary_isa(blob: bytes) -> None:
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    bad = []
    for ins in md.disasm(blob[0x20:V88.DATA_OFF], V88.PLUGIN_LOAD + 0x20):
        if ins.mnemonic in ("bl", "b.w") and ins.op_str.startswith("#"):
            tgt = int(ins.op_str[1:], 16)
            if not (V88.PLUGIN_LOAD <= tgt < V88.PLUGIN_LOAD + V88.DATA_OFF):
                if tgt not in ALLOWED_EXT_THUMB_BRANCHES:
                    bad.append((hex(ins.address), ins.mnemonic, hex(tgt)))
    assert not bad, f"FORBIDDEN external Thumb branch: {bad}"


def make_sim(blob: bytes, prog: bytes):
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
    uc.mem_write(V88.PLUGIN_LOAD, blob)
    uc.mem_write(V88.KEY_SITE, struct.pack("<I", V88.KEY_ORIG))
    uc.mem_write(V88.FUNNEL_SITE, struct.pack("<I", V88.FUNNEL_ORIG))
    uc.mem_write(V88.LIVE_HOOK, struct.pack("<I", V88.LIVE_ORIG))
    uc.mem_write(V88.STILL_HOOK, struct.pack("<I", V88.STILL_ORIG))
    uc.mem_write(V88.VIS_SITE, struct.pack("<I", V88.VIS_ORIG))
    uc.mem_write(V88.REC_LIMIT_SITE, struct.pack("<H", V88.REC_LIMIT_ORIG))
    uc.mem_write(V88.CAP_WIN_SITE, struct.pack("<H", V88.CAP_WIN_STOCK))
    uc.mem_write(V60.BR_CLAMP_SITE, struct.pack("<H", V60.BR_CLAMP_ORIG))

    # Load REAL G95 V1.2 bytes from 03_program.bin for Q23, LVM[12], TIMING_ROW_B23, REC_4_2997, SUB_4_2997, SUB_B_2398!
    for va, link, n in (
        (V88.Q23_ROW_VA,      0x045EE730, 0x3C),
        (V88.LVM_MODE_12_VA,  0x0484545C, 4),
        (V88.LVM_DRVID_12_VA, 0x04845804, 4),
        (V88.TIMING_ROW_B23,  0x0484AFE0, 12),
        (V88.REC_4_2997_VA,   0x048495F4, 0x3C),
        (V88.SUB_4_2997_VA,   0x0484934C, 0x154),
        (V88.SUB_B_2398_VA,   0x0484AD30, 0x154),
    ):
        uc.mem_write(va, prog[link - 0x04000000:link - 0x04000000 + n])

    uc.mem_write(V88.AE_ENTRY_VA, struct.pack("<HHHHI", 0x0600, 0x0100, 0x0500, 0x0000, V88.AE_SELF_PTR))
    uc.mem_write(V88.AE_FLASH1_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0100))
    uc.mem_write(V88.AE_FLASH2_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0300))
    uc.mem_write(V88.MTX_STATE_VA, struct.pack("<I", 2))
    uc.mem_write(V88.MENU_ON_VA, struct.pack("<I", 0))
    uc.mem_write(V88.CAMINFO_NVRAM_VA, struct.pack("<III", 428, 14286, 17))
    uc.mem_write(V88.REC_STATE_VA, struct.pack("<I", 0))
    uc.mem_write(V88.SCREEN_CTX + 0x2C, struct.pack("<I", SURF_REC))
    uc.mem_write(SURF_REC, struct.pack("<IIHHHHII", 0, 0x097AA200, 1024, 768, 4096, 1, FB_A, FB_B))
    uc.mem_write(V88.DCACHE_CLEAN, struct.pack("<I", 0xE12FFF1E))

    vfs = V50S.StreamVirtualFS()
    vfs.install(uc)
    meta = {
        "acre_calls": 0, "dly_calls": 0, "stop_after_dly": 1, "card_present": 1,
        "dcache_arm_calls": 0, "helper_arm_calls": 0, "egl_wait_calls": 0,
    }

    def hook(u: Uc, addr: int, size: int, _ud) -> None:
        t_bit = (u.reg_read(UC_ARM_REG_CPSR) >> 5) & 1
        if addr == V88.DCACHE_CLEAN:
            assert t_bit == 0, f"ISA FAULT: DCACHE_CLEAN called in THUMB mode!"
            meta["dcache_arm_calls"] += 1
            return
        if addr == V88.HELPER_VA:
            assert t_bit == 0
            meta["helper_arm_calls"] += 1
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == V88.EGL_WAIT_CLIENT:
            assert t_bit == 1
            meta["egl_wait_calls"] += 1
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr in (V88.LOCK13_ACQ, V88.LOCK13_REL, V88.VIS_REAP_VA, V88.VIS_REAPPLY,
                    V88.KEY_TARGET, V88.LUT_ORIG_RT):
            assert t_bit == 1
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == (V88.ACRE_TSK & ~1):
            assert t_bit == 1
            meta["acre_calls"] += 1
            ctsk = struct.unpack("<6I", u.mem_read(u.reg_read(UC_ARM_REG_R0), 24))
            tid = 77
            u.mem_write(V88.TASK_PTR_ARR + (tid - 1) * 4, struct.pack("<I", TCB_MOCK))
            u.mem_write(TCB_MOCK, struct.pack("<I", V88.THRD_MAGIC))
            u.mem_write(TCB_MOCK + 0xD8, struct.pack("<I", ctsk[2]))
            u.reg_write(UC_ARM_REG_R0, tid)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif addr == (V88.DLY_TSK & ~1):
            assert t_bit == 1
            meta["dly_calls"] += 1
            if meta["dly_calls"] > meta["stop_after_dly"]:
                u.emu_stop()
                return
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif addr == (V88.CARD_PRESENT_FN & ~1):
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
    uc.mem_write(V88.KEY_STATE, struct.pack("<I", key_bit))
    call(uc, V88.KEY_STUB_VA)
    uc.mem_write(V88.KEY_STATE, struct.pack("<I", 0))
    call(uc, V88.KEY_STUB_VA)


def main() -> None:
    r = subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
                        "g95-tools/g95_nova_v8_8_zh_build.py", "g95-tools/g95_nova_v8_8_zh_verify.py"],
                       cwd=BASE, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr

    V85V.audit_state_zero_overlap()

    blob = open(V88.OUT, "rb").read()
    prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    magic, ver, sz, entry, load, crc_stored, _, _ = struct.unpack_from("<4sIIIIIII", blob, 0)
    assert magic == b"G95P" and ver == 0x00200001 and entry == 0x20 and sz == len(blob) == V88.PLUGIN_SIZE
    assert load + sz <= 0x847F0000
    z = bytearray(blob)
    struct.pack_into("<I", z, 0x14, 0)
    assert (zlib.crc32(z) & 0xFFFFFFFF) == crc_stored
    audit_binary_isa(blob)

    uc, vfs, meta = make_sim(blob, prog)
    call(uc, V88.INST_VA)
    assert meta["acre_calls"] == 1 and meta["helper_arm_calls"] == 1 and meta["dcache_arm_calls"] == 9
    assert struct.unpack("<I", uc.mem_read(V88.LVM_MODE_12_VA, 4))[0] == 0x0B

    # 1. Zero-flicker Safe Frame draws when MENU_ON_VA == 0, auto-hides when MENU_ON_VA == 1!
    uc.mem_write(V88.STATE_VA + V88.S_OVL_SAFE_B, bytes([1]))
    egl_b, dc_b = meta["egl_wait_calls"], meta["dcache_arm_calls"]
    assert call(uc, V88.SWAP_VA, 0xDEADBEEF, OUT_IDX_VA) == 0
    assert meta["egl_wait_calls"] == egl_b + 1 and meta["dcache_arm_calls"] == dc_b + 1
    assert struct.unpack("<I", uc.mem_read(FB_A + 24 * 4096 + 43 * 4, 4))[0] == 0xF5A623AA
    uc.mem_write(V88.MENU_ON_VA, struct.pack("<I", 1))
    egl_b, dc_b = meta["egl_wait_calls"], meta["dcache_arm_calls"]
    assert call(uc, V88.SWAP_VA, 0xDEADBEEF, OUT_IDX_VA) == 0
    assert meta["egl_wait_calls"] == egl_b and meta["dcache_arm_calls"] == dc_b
    uc.mem_write(V88.MENU_ON_VA, struct.pack("<I", 0))

    # 2. Open Gate 4:3 ON -> FULL-HEIGHT MODE-4 SENSOR READOUT + NEWREC/NEWSUB BYTE-EXACT CHECK!
    uc.mem_write(V88.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    uc.mem_write(V88.STATE_VA + V2.S_PAGE, struct.pack("<I", 2))
    uc.mem_write(V88.STATE_VA + V2.S_ROW, struct.pack("<I", 2))
    press_key(uc, 0x02)
    assert struct.unpack("<I", uc.mem_read(V88.LVM_MODE_12_VA, 4))[0] == 0x04
    assert struct.unpack("<I", uc.mem_read(V88.LVM_DRVID_12_VA, 4))[0] == 0x40000024
    assert struct.unpack("<III", uc.mem_read(V88.TIMING_ROW_B23, 12)) == (0x04, 2398, V88.NEWREC_CM)
    nr = bytes(uc.mem_read(V88.NEWREC_VA, 0x3C))
    assert struct.unpack_from("<HHH", nr, 8) == (826, 861, 4090)
    assert struct.unpack_from("<I", nr, 0x1C)[0] == V88.NEWSUB_CM
    ns = bytes(uc.mem_read(V88.NEWSUB_VA, 0x154))
    sub4_orig = prog[0x0484934C - 0x04000000:0x0484934C - 0x04000000 + 0x154]
    subb_orig = prog[0x0484AD30 - 0x04000000:0x0484AD30 - 0x04000000 + 0x154]
    rate_set = set(V88.RATE_OFFS)
    for off in range(0, 0x154, 2):
        got = struct.unpack_from("<H", ns, off)[0]
        want = struct.unpack_from("<H", subb_orig if off in rate_set else sub4_orig, off)[0]
        assert got == want, f"NEWSUB mismatch at +{hex(off)}: got {got}, want {want}"

    # 3. Open Gate 4:3 OFF -> BYTE-EXACT RESTORE!
    press_key(uc, 0x02)
    assert struct.unpack("<I", uc.mem_read(V88.LVM_MODE_12_VA, 4))[0] == 0x0B
    assert struct.unpack("<I", uc.mem_read(V88.LVM_DRVID_12_VA, 4))[0] == 0x4000000C
    assert struct.unpack("<III", uc.mem_read(V88.TIMING_ROW_B23, 12)) == (0x0B, 2398, V88.REC_B_2398_CM)
    assert struct.unpack("<H", uc.mem_read(V88.CAP_WIN_SITE, 2))[0] == V88.CAP_WIN_STOCK

    # 4. Render Page 5 Tools PNG (verify NOVA V8.8)
    uc.mem_write(V88.STATE_VA + V2.S_PAGE, struct.pack("<I", 5))
    uc.mem_write(V88.STATE_VA + V2.S_ROW, struct.pack("<I", 4))
    call(uc, V88.REDRAW_VA, 1)
    V70S.write_png(os.path.join(V88.OUT_DIR, "preview_tools_v88.png"),
                   bytes(uc.mem_read(FB_B, V88.VIEW_H * 4096)), V88.VIEW_W, V88.VIEW_H, 4096)

    print(f"NOVA v8.8 ZH VERIFY ALL PASS (lint + zero-overlap + ISA + EGL overlays + "
          f"Mode-4 4:3 Full-Height Sensor NEWREC/NEWSUB byte-exact + {meta['dcache_arm_calls']} ARM DCACHE_CLEAN + 1 PNG)")


if __name__ == "__main__":
    main()
