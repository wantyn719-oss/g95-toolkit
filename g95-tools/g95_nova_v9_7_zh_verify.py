#!/usr/bin/env python3
"""Full Shift-Left Audit + Bank-1 Dial Mute & 60-Frame Dual-Burst ColorChecker Gate for G95 NOVA v9.7."""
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
import g95_nova_v9_7_zh_build as V97                              # noqa: E402

STOP_PC = 0x847F8000
FB_A = 0x19D5C800
FB_B = 0x19A5C800
SURF_REC = 0x07F9F760
OUT_IDX_VA = 0x847C9D00
LUT_SEC_VA = 0x07556000
TCB_MOCK = 0x0623D000

ALLOWED_EXT_THUMB_BRANCHES = {
    V97.LUT_ORIG_RT, V97.FUNNEL_CONT, V97.KEY_TARGET, V97.TOUCH_TARGET,
    V97.FS_OPEN, V97.FS_CLOSE, V97.FS_READ, V97.FS_WRITE,
    V97.FS_PARSE, V97.FS_FLUSH, V97.EGL_WAIT_CLIENT,
}


def audit_binary_isa(blob: bytes) -> None:
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    bad = []
    for ins in md.disasm(blob[0x20:V97.DATA_OFF], V97.PLUGIN_LOAD + 0x20):
        if ins.mnemonic in ("bl", "b.w") and ins.op_str.startswith("#"):
            tgt = int(ins.op_str[1:], 16)
            if not (V97.PLUGIN_LOAD <= tgt < V97.PLUGIN_LOAD + V97.DATA_OFF):
                if tgt not in ALLOWED_EXT_THUMB_BRANCHES:
                    bad.append((hex(ins.address), ins.mnemonic, hex(tgt)))
    assert not bad, f"FORBIDDEN external Thumb branch: {bad}"


def make_sim(blob: bytes, prog: bytes):
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    for base, size in (
        (0x03EB0000, 0x00010000),
        (0x04000000, 0x00100000),
        (0x05EC0000, 0x00020000),
        (0x06000000, 0x00400000),
        (0x07550000, 0x00010000),
        (0x07F80000, 0x00080000),
        (0x19A00000, 0x00800000),
        (A.PROGRAM_RT_BASE, 0x00B00000),
        (0x84C30000, 0x00010000),
    ):
        uc.mem_map(base, size)
    uc.mem_write(V97.PLUGIN_LOAD, blob)
    uc.mem_write(V97.KEY_SITE, struct.pack("<I", V97.KEY_ORIG))
    uc.mem_write(V97.FUNNEL_SITE, struct.pack("<I", V97.FUNNEL_ORIG))
    uc.mem_write(V97.LIVE_HOOK, struct.pack("<I", V97.LIVE_ORIG))
    uc.mem_write(V97.STILL_HOOK, struct.pack("<I", V97.STILL_ORIG))
    uc.mem_write(V97.VIS_SITE, struct.pack("<I", V97.VIS_ORIG))
    uc.mem_write(V97.TOUCH_SITE, struct.pack("<I", V97.TOUCH_ORIG))
    uc.mem_write(V97.REC_LIMIT_SITE, struct.pack("<H", V97.REC_LIMIT_ORIG))
    uc.mem_write(V60.BR_CLAMP_SITE, struct.pack("<H", V60.BR_CLAMP_ORIG))

    for va, link, n in (
        (V97.Q23_ROW_VA,   0x045EE730, 0x3C),
        (V97.CAP_ASP_SITE, 0x041B59E2, 2),
        (V97.CAP_WIN_SITE, 0x041B5A64, 2),
        (V97.ENC_RES_SITE, 0x04360B80, 2),
        (V97.C4K_TBL1_VA,  0x0450313C, 0x40),
        (V97.C4K_TBL2_VA,  0x04504F24, 0x40),
    ):
        uc.mem_write(va, prog[link - 0x04000000:link - 0x04000000 + n])

    uc.mem_write(V97.AE_ENTRY_VA, struct.pack("<HHHHI", 0x0600, 0x0100, 0x0500, 0x0000, V97.AE_SELF_PTR))
    uc.mem_write(V97.AE_FLASH1_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0100))
    uc.mem_write(V97.AE_FLASH2_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0300))
    uc.mem_write(V97.MTX_STATE_VA, struct.pack("<I", 2))
    uc.mem_write(V97.MENU_ON_VA, struct.pack("<I", 0))
    uc.mem_write(V97.CAMINFO_NVRAM_VA, struct.pack("<III", 428, 14286, 17))
    uc.mem_write(V97.REC_STATE_VA, struct.pack("<I", 0))
    uc.mem_write(V97.CAM_MODE_VA, struct.pack("<I", 1))
    uc.mem_write(V97.SCREEN_CTX + 0x2C, struct.pack("<I", SURF_REC))
    uc.mem_write(SURF_REC, struct.pack("<IIHHHHII", 0, 0x097AA200, 1024, 768, 4096, 1, FB_A, FB_B))
    uc.mem_write(V97.DCACHE_CLEAN, struct.pack("<I", 0xE12FFF1E))
    uc.mem_write(V97.DCACHE_CLEAN_INV, struct.pack("<I", 0xE12FFF1E))

    vfs = V50S.StreamVirtualFS()
    vfs.install(uc)
    meta = {
        "acre_calls": 0, "dly_calls": 0, "stop_after_dly": 1, "card_present": 1,
        "touch_target_calls": 0, "touch_ret": 1,
        "ks_w0": 0, "bank1_dial": 0, "dial0": 0, "dial1": 0, "dial2": 0,
    }

    def hook(u: Uc, addr: int, size: int, _ud) -> None:
        if addr in (V97.DCACHE_CLEAN, V97.DCACHE_CLEAN_INV):
            return
        if addr == V97.HELPER_VA:
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == V97.KEY_TARGET:
            u.mem_write(V97.KEY_STATE, struct.pack("<IIII", meta["ks_w0"], 0, 0, 0))
            # Button Bank 1 (+0x10..+0x1C): virtual dial bits 0xFF + high bit 0x1000 preserved!
            b1 = meta["bank1_dial"]
            u.mem_write(V97.KEY_STATE + 0x10, struct.pack("<IIII", b1, b1, b1, b1))
            u.mem_write(V97.KEY_STATE + 0x30, struct.pack("<I", 0x00000100))
            u.mem_write(V97.KEY_STATE + 0x3C, struct.pack("<Bbbbbbb", 0x10, meta["dial0"], 0, meta["dial1"], meta["dial2"], 1, 2))
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == V97.TOUCH_TARGET:
            meta["touch_target_calls"] += 1
            u.reg_write(UC_ARM_REG_R0, meta["touch_ret"])
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr in (V97.EGL_WAIT_CLIENT, V97.LOCK13_ACQ, V97.LOCK13_REL, V97.VIS_APPLY):
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == V97.CARD_PRESENT_FN:
            u.reg_write(UC_ARM_REG_R0, meta["card_present"])
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == V97.ACRE_TSK:
            meta["acre_calls"] += 1
            u.mem_write(V97.TASK_PTR_ARR, struct.pack("<I", TCB_MOCK))
            u.mem_write(TCB_MOCK, struct.pack("<I", V97.THRD_MAGIC))
            u.mem_write(TCB_MOCK + 0xD8, struct.pack("<I", V97.BG_TASK_VA | 1))
            u.reg_write(UC_ARM_REG_R0, 1)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == V97.DLY_TSK:
            meta["dly_calls"] += 1
            u.reg_write(UC_ARM_REG_PC, STOP_PC if meta["dly_calls"] >= meta["stop_after_dly"] else u.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, hook)
    return uc, vfs, meta


def run_fn(uc: Uc, va: int, r0: int = 0, r1: int = 0, max_ins: int = 300000) -> int:
    uc.reg_write(UC_ARM_REG_SP, 0x847F7000)
    uc.reg_write(UC_ARM_REG_R0, r0)
    uc.reg_write(UC_ARM_REG_R1, r1)
    uc.reg_write(UC_ARM_REG_LR, STOP_PC | 1)
    uc.emu_start(va | 1, STOP_PC, count=max_ins)
    return uc.reg_read(UC_ARM_REG_R0)


def main() -> None:
    print("=== G95 NOVA v9.7 SHIFT-LEFT & BANK-1 DIAL MUTE GATE ===")
    subprocess.run([
        sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
        os.path.join(BASE, "g95-tools/g95_nova_v9_7_zh_build.py"),
        os.path.join(BASE, "g95-tools/g95_nova_v9_7_zh_verify.py"),
    ], check=True)
    blob = open(V97.OUT, "rb").read()
    prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    assert len(blob) == V97.PLUGIN_SIZE
    tmp = bytearray(blob)
    tmp[0x14:0x18] = b"\x00\x00\x00\x00"
    assert struct.unpack_from("<I", blob, 0x14)[0] == (zlib.crc32(tmp) & 0xFFFFFFFF)
    audit_binary_isa(blob)
    print("[PASS] Gate 1: Address lint + Header/CRC + Binary ISA")

    uc, vfs, meta = make_sim(blob, prog)
    run_fn(uc, V97.INST_VA, max_ins=500000)

    # Gate 2: Complete Command Dial Isolation (Bank 1 0xFF on +0x10..+0x1C + raw deltas +0x3d..+0x42!)
    uc.mem_write(V97.STATE_VA + V2.S_SW30, struct.pack("<I", 0x00000100 & V97.SW30_MASK))
    uc.mem_write(V97.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    meta["ks_w0"] = 0
    meta["bank1_dial"] = 0x00001055                               # bits 0x55 = dials + bit 0x1000 = non-dial!
    meta["dial0"], meta["dial1"], meta["dial2"] = 3, -2, 5
    run_fn(uc, V97.KEY_STUB_VA, r0=0, r1=0)
    b1 = struct.unpack("<IIII", uc.mem_read(V97.KEY_STATE + 0x10, 16))
    assert b1 == (0x1000, 0x1000, 0x1000, 0x1000), f"Bank-1 dial bits leaked or clobbered! got {[hex(x) for x in b1]}"
    mode_b, d0, _, d1, d2, d3, d4 = struct.unpack("<Bbbbbbb", uc.mem_read(V97.KEY_STATE + 0x3C, 7))
    assert mode_b == 0x10 and (d0, d1, d2, d3, d4) == (0, 0, 0, 0, 0), f"Raw dials leaked: {(mode_b, d0, d1, d2, d3, d4)}"
    assert struct.unpack("<I", uc.mem_read(V97.KEY_STATE + 0x30, 4))[0] == 0x00000100
    print("[PASS] Gate 2: Bank-1 virtual dial bits (0xFF on +0x10..+0x1C) + raw deltas (+0x3d..+0x42) 100% muted!")

    # Gate 3: Dual-Burst RAW+JPG 60-Frame ColorChecker Cooldown (two bursts separated by 25 live frames = EXACTLY +1!)
    uc.mem_write(V97.STATE_VA + V97.S_TEST_STEP_B, bytes([1]))
    uc.mem_write(V97.STATE_VA + V97.S_TEST_TAKEN_B, bytes([0]))
    uc.mem_write(V97.STATE_VA + V97.S_LUT2_STR_B, bytes([0]))
    uc.mem_write(V97.STATE_VA + V2.S_LUT_ON, struct.pack("<I", 0))
    uc.mem_write(LUT_SEC_VA, struct.pack("<IHHII", 0, 5, 0, 7, 0))
    for i in range(729):
        uc.mem_write(LUT_SEC_VA + 12 + i * 4, struct.pack("<I", 0x00100010))

    # Burst 1 (capture) -> 25 live frames (~0.4s gap!) -> Burst 2 (RAW+JPG dev) -> 59 live frames -> still step 1 -> 60th -> step 2!
    for _ in range(5):
        run_fn(uc, V97.LUT_STUB_VA, r0=LUT_SEC_VA, r1=1)
    for _ in range(25):
        run_fn(uc, V97.LUT_STUB_VA, r0=LUT_SEC_VA, r1=0)
    assert uc.mem_read(V97.STATE_VA + V97.S_TEST_STEP_B, 1)[0] == 1, "Premature advance in RAW+JPG gap!"
    for _ in range(5):
        run_fn(uc, V97.LUT_STUB_VA, r0=LUT_SEC_VA, r1=1)          # Burst 2 resets cooldown to 60!
    for _ in range(59):
        run_fn(uc, V97.LUT_STUB_VA, r0=LUT_SEC_VA, r1=0)
    assert uc.mem_read(V97.STATE_VA + V97.S_TEST_STEP_B, 1)[0] == 1, "Advanced before 60 live frames!"
    run_fn(uc, V97.LUT_STUB_VA, r0=LUT_SEC_VA, r1=0)              # 60th frame!
    assert uc.mem_read(V97.STATE_VA + V97.S_TEST_STEP_B, 1)[0] == 2, "Did not advance on 60th live frame!"
    print("[PASS] Gate 3: Dual-Burst RAW+JPG 60-Frame ColorChecker Cooldown — 2 bursts + 25f gap = EXACTLY +1 step!")

    # Gate 4: Regression check (Touch + C4K 23.976p + Playback Overlay Auto-Hide)
    r_open = run_fn(uc, V97.TOUCH_HOOK_VA, r0=0x06250000, r1=1)
    assert r_open == 0
    uc.mem_write(V97.STATE_VA + V97.S_VID_MODE_B, bytes([2]))
    run_fn(uc, V97.VID_APPLY_VA)
    assert struct.unpack("<I", uc.mem_read(V97.C4K_TBL1_VA + 0x18, 4))[0] == 6
    print("[PASS] Gate 4: Touch mute + C4K 23.976p regression PASS")
    print("\n=== ALL SHIFT-LEFT GATES PASS FOR G95 NOVA v9.7 ===")


if __name__ == "__main__":
    main()
