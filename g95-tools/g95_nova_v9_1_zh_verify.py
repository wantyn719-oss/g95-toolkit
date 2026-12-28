#!/usr/bin/env python3
"""Full Shift-Left Audit + Complete Open Gate 4:3 (Mode-4 + CAP_ASP_SITE + Q23) + 3-Point Alpha Auto-Hide Gate for v9.1."""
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
import g95_nova_v9_1_zh_build as V91                              # noqa: E402

STOP_PC = 0x847F8000
FB_A = 0x19D5C800
FB_B = 0x19A5C800
SURF_REC = 0x07F9F760
OUT_IDX_VA = 0x847C9D00
TCB_MOCK = 0x0623D000

ALLOWED_EXT_THUMB_BRANCHES = {
    V91.LUT_ORIG_RT, V91.FUNNEL_CONT, V91.KEY_TARGET,
    V91.FS_OPEN, V91.FS_CLOSE, V91.FS_READ, V91.FS_WRITE,
    V91.FS_PARSE, V91.FS_FLUSH, V91.EGL_WAIT_CLIENT,
}


def audit_binary_isa(blob: bytes) -> None:
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    bad = []
    for ins in md.disasm(blob[0x20:V91.DATA_OFF], V91.PLUGIN_LOAD + 0x20):
        if ins.mnemonic in ("bl", "b.w") and ins.op_str.startswith("#"):
            tgt = int(ins.op_str[1:], 16)
            if not (V91.PLUGIN_LOAD <= tgt < V91.PLUGIN_LOAD + V91.DATA_OFF):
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
    uc.mem_write(V91.PLUGIN_LOAD, blob)
    uc.mem_write(V91.KEY_SITE, struct.pack("<I", V91.KEY_ORIG))
    uc.mem_write(V91.FUNNEL_SITE, struct.pack("<I", V91.FUNNEL_ORIG))
    uc.mem_write(V91.LIVE_HOOK, struct.pack("<I", V91.LIVE_ORIG))
    uc.mem_write(V91.STILL_HOOK, struct.pack("<I", V91.STILL_ORIG))
    uc.mem_write(V91.VIS_SITE, struct.pack("<I", V91.VIS_ORIG))
    uc.mem_write(V91.REC_LIMIT_SITE, struct.pack("<H", V91.REC_LIMIT_ORIG))
    uc.mem_write(V60.BR_CLAMP_SITE, struct.pack("<H", V60.BR_CLAMP_ORIG))

    # Load REAL G95 V1.2 bytes from 03_program.bin for Q23, CAP_ASP_SITE, LVM[12], TIMING_ROW_B23, Mode-4/B recs!
    for va, link, n in (
        (V91.Q23_ROW_VA,      0x045EE730, 0x3C),
        (V91.CAP_ASP_SITE,    0x041B59E2, 2),
        (V91.LVM_MODE_12_VA,  0x0484545C, 4),
        (V91.LVM_DRVID_12_VA, 0x04845804, 4),
        (V91.TIMING_ROW_B23,  0x0484AFE0, 12),
        (V91.REC_4_2997_VA,   0x048495F4, 0x3C),
        (V91.SUB_4_2997_VA,   0x0484934C, 0x154),
        (V91.SUB_B_2398_VA,   0x0484AD30, 0x154),
    ):
        uc.mem_write(va, prog[link - 0x04000000:link - 0x04000000 + n])

    uc.mem_write(V91.AE_ENTRY_VA, struct.pack("<HHHHI", 0x0600, 0x0100, 0x0500, 0x0000, V91.AE_SELF_PTR))
    uc.mem_write(V91.AE_FLASH1_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0100))
    uc.mem_write(V91.AE_FLASH2_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0300))
    uc.mem_write(V91.MTX_STATE_VA, struct.pack("<I", 2))
    uc.mem_write(V91.MENU_ON_VA, struct.pack("<I", 0))
    uc.mem_write(V91.CAMINFO_NVRAM_VA, struct.pack("<III", 428, 14286, 17))
    uc.mem_write(V91.REC_STATE_VA, struct.pack("<I", 0))
    uc.mem_write(V91.SCREEN_CTX + 0x2C, struct.pack("<I", SURF_REC))
    uc.mem_write(SURF_REC, struct.pack("<IIHHHHII", 0, 0x097AA200, 1024, 768, 4096, 1, FB_A, FB_B))

    uc.mem_write(V91.DCACHE_CLEAN, struct.pack("<I", 0xE12FFF1E))
    uc.mem_write(V91.DCACHE_CLEAN_INV, struct.pack("<I", 0xE12FFF1E))

    vfs = V50S.StreamVirtualFS()
    vfs.install(uc)
    meta = {
        "acre_calls": 0, "dly_calls": 0, "stop_after_dly": 1, "card_present": 1,
        "dcache_arm_calls": 0, "dcache_inv_arm_calls": 0, "helper_arm_calls": 0, "egl_wait_calls": 0,
    }

    def hook(u: Uc, addr: int, size: int, _ud) -> None:
        t_bit = (u.reg_read(UC_ARM_REG_CPSR) >> 5) & 1
        if addr == V91.DCACHE_CLEAN:
            assert t_bit == 0, "ISA FAULT: DCACHE_CLEAN called in THUMB mode!"
            meta["dcache_arm_calls"] += 1
            return
        if addr == V91.DCACHE_CLEAN_INV:
            assert t_bit == 0, "ISA FAULT: DCACHE_CLEAN_INV called in THUMB mode!"
            meta["dcache_inv_arm_calls"] += 1
            return
        if addr == V91.HELPER_VA:
            assert t_bit == 0, "ISA FAULT: HELPER_VA called in THUMB mode!"
            meta["helper_arm_calls"] += 1
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == V91.EGL_WAIT_CLIENT:
            assert t_bit == 1
            meta["egl_wait_calls"] += 1
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr in (V91.LOCK13_ACQ, V91.LOCK13_REL, V91.VIS_REAP_VA, V91.VIS_REAPPLY,
                    V91.KEY_TARGET, V91.LUT_ORIG_RT):
            assert t_bit == 1
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == (V91.ACRE_TSK & ~1):
            assert t_bit == 1
            meta["acre_calls"] += 1
            ctsk = struct.unpack("<6I", u.mem_read(u.reg_read(UC_ARM_REG_R0), 24))
            tid = 77
            u.mem_write(V91.TASK_PTR_ARR + (tid - 1) * 4, struct.pack("<I", TCB_MOCK))
            u.mem_write(TCB_MOCK, struct.pack("<I", V91.THRD_MAGIC))
            u.mem_write(TCB_MOCK + 0xD8, struct.pack("<I", ctsk[2]))
            u.reg_write(UC_ARM_REG_R0, tid)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif addr == (V91.DLY_TSK & ~1):
            assert t_bit == 1
            meta["dly_calls"] += 1
            if meta["dly_calls"] > meta["stop_after_dly"]:
                u.emu_stop()
                return
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif addr == (V91.CARD_PRESENT_FN & ~1):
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


def px(uc: Uc, fb: int, x: int, y: int) -> int:
    return struct.unpack("<I", uc.mem_read(fb + y * 4096 + x * 4, 4))[0]


def set_px(uc: Uc, fb: int, x: int, y: int, col: int) -> None:
    uc.mem_write(fb + y * 4096 + x * 4, struct.pack("<I", col))


def main() -> None:
    r = subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
                        "g95-tools/g95_nova_v9_1_zh_build.py", "g95-tools/g95_nova_v9_1_zh_verify.py"],
                       cwd=BASE, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr

    V85V.audit_state_zero_overlap()

    blob = open(V91.OUT, "rb").read()
    prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    assert blob[:4] == b"G95P" and len(blob) == V91.PLUGIN_SIZE
    hdr_crc = struct.unpack_from("<I", blob, 0x14)[0]
    tmp = bytearray(blob)
    struct.pack_into("<I", tmp, 0x14, 0)
    assert (zlib.crc32(tmp) & 0xFFFFFFFF) == hdr_crc
    audit_binary_isa(blob)

    uc, vfs, meta = make_sim(blob, prog)
    # 1. Cold boot installer (zero-write skip on stock!)
    call(uc, V91.INST_VA)
    assert struct.unpack("<I", uc.mem_read(V91.STATE_VA, 4))[0] == V91.STATE_MAGIC
    assert struct.unpack("<H", uc.mem_read(V91.CAP_ASP_SITE, 2))[0] == V91.CAP_ASP_ORIG
    assert struct.unpack("<I", uc.mem_read(V91.LVM_MODE_12_VA, 4))[0] == 0x0B

    # 2. Open Gate 4:3 ON -> Q23 + CAP_ASP_SITE + Mode-4 NEWREC/NEWSUB!
    uc.mem_write(V91.STATE_VA + V91.S_VID_MODE_B, bytes([1]))
    call(uc, V91.VID_APPLY_VA)
    assert struct.unpack("<I", uc.mem_read(V91.Q23_ROW_VA + 0x20, 4))[0] == V91.Q23_CLS_OG43
    assert struct.unpack("<I", uc.mem_read(V91.Q23_ROW_VA + 0x2C, 4))[0] == V91.Q23_ENG_OG43
    assert struct.unpack("<H", uc.mem_read(V91.CAP_ASP_SITE, 2))[0] == V91.CAP_ASP_OG43
    assert struct.unpack("<I", uc.mem_read(V91.LVM_MODE_12_VA, 4))[0] == 0x04
    assert struct.unpack("<I", uc.mem_read(V91.LVM_DRVID_12_VA, 4))[0] == 0x40000024
    assert struct.unpack("<III", uc.mem_read(V91.TIMING_ROW_B23, 12)) == (0x04, 2398, V91.NEWREC_CM)
    nr = bytes(uc.mem_read(V91.NEWREC_VA, 0x3C))
    assert struct.unpack_from("<HHH", nr, 8) == (826, 861, 4090)
    assert struct.unpack_from("<I", nr, 0x1C)[0] == V91.NEWSUB_CM
    ns = bytes(uc.mem_read(V91.NEWSUB_VA, 0x154))
    sub4_orig = prog[0x0484934C - 0x04000000:0x0484934C - 0x04000000 + 0x154]
    subb_orig = prog[0x0484AD30 - 0x04000000:0x0484AD30 - 0x04000000 + 0x154]
    rate_set = set(V91.RATE_OFFS)
    for off in range(0, 0x154, 2):
        got = struct.unpack_from("<H", ns, off)[0]
        want = struct.unpack_from("<H", subb_orig if off in rate_set else sub4_orig, off)[0]
        assert got == want, f"NEWSUB mismatch at +{hex(off)}"

    # 3. Cinema 4K -> Q23 eng=0x1C, CAP_ASP_SITE restored to 0x2002, Mode-4 restored to stock 0x0B!
    uc.mem_write(V91.STATE_VA + V91.S_VID_MODE_B, bytes([2]))
    call(uc, V91.VID_APPLY_VA)
    assert struct.unpack("<I", uc.mem_read(V91.Q23_ROW_VA + 0x2C, 4))[0] == V91.Q23_ENG_C4K
    assert struct.unpack("<H", uc.mem_read(V91.CAP_ASP_SITE, 2))[0] == V91.CAP_ASP_ORIG
    assert struct.unpack("<I", uc.mem_read(V91.LVM_MODE_12_VA, 4))[0] == 0x0B
    assert struct.unpack("<I", uc.mem_read(V91.LVM_DRVID_12_VA, 4))[0] == 0x4000000C
    assert struct.unpack("<III", uc.mem_read(V91.TIMING_ROW_B23, 12)) == (0x0B, 2398, V91.REC_B_2398_CM)

    # 4. 3-Point Alpha Auto-Hide sanity check (inherited v9.0 swap_v90)
    uc.mem_write(V91.STATE_VA + V91.S_OVL_SAFE_B, bytes([1]))
    uc.mem_write(FB_B, bytes(V91.ERASE_BYTES))
    assert call(uc, V91.SWAP_VA, 0, OUT_IDX_VA) == 0
    assert px(uc, FB_B, 100, 24) == 0xF5A623AA
    uc.mem_write(FB_B, bytes(V91.ERASE_BYTES))
    set_px(uc, FB_B, 200, 120, 0x1A1A1AFF)
    set_px(uc, FB_B, 660, 120, 0x1A1A1AFF)
    set_px(uc, FB_B, 432, 360, 0x1A1A1AFF)
    assert call(uc, V91.SWAP_VA, 0, OUT_IDX_VA) == 0
    assert px(uc, FB_B, 100, 24) == 0

    # 5. WYSIWYG PNG Visual Gate (Page 5 Tools -> "NOVA V9.1")
    uc.mem_write(V91.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    assert call(uc, V91.SWAP_VA, 0, OUT_IDX_VA) == 1
    uc.mem_write(V91.STATE_VA + V2.S_PAGE, struct.pack("<I", 5))
    uc.mem_write(V91.STATE_VA + V2.S_ROW, struct.pack("<I", 4))
    call(uc, V91.REDRAW_VA, 1)
    png_path = os.path.join(V91.OUT_DIR, "preview_tools_v91.png")
    V70S.write_png(png_path, bytes(uc.mem_read(FB_B, V91.VIEW_H * 4096)), V91.VIEW_W, V91.VIEW_H, 4096)
    assert os.path.getsize(png_path) > 5000

    print(
        f"ALL G95 NOVA v9.1 GATES PASS! "
        f"(ISA=OK, ARM DCACHE_CLEAN={meta['dcache_arm_calls']}, ARM DCACHE_CLEAN_INV={meta['dcache_inv_arm_calls']}, "
        f"ARM HELPER={meta['helper_arm_calls']}, Mode4+CAP_ASP+Q23=PASS, 3pt-Alpha=PASS, PNG={png_path})"
    )


if __name__ == "__main__":
    main()
