#!/usr/bin/env python3
"""Full Shift-Left Audit + Exact 1-Press/0-Repeat/1-Release Short-Press MENU Replay Gate for G95 NOVA v9.8."""
from __future__ import annotations

import os
import struct
import subprocess
import sys
import zlib

from capstone import CS_ARCH_ARM, CS_MODE_THUMB, Cs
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
import g95_nova_v9_8_zh_build as V98                              # noqa: E402

STOP_PC = 0x847F8000
FB_A = 0x19D5C800
FB_B = 0x19A5C800
SURF_REC = 0x07F9F760
LUT_SEC_VA = 0x07556000
TCB_MOCK = 0x0623D000

ALLOWED_EXT_THUMB_BRANCHES = {
    V98.LUT_ORIG_RT, V98.FUNNEL_CONT, V98.KEY_TARGET, V98.TOUCH_TARGET,
    V98.FS_OPEN, V98.FS_CLOSE, V98.FS_READ, V98.FS_WRITE,
    V98.FS_PARSE, V98.FS_FLUSH, V98.EGL_WAIT_CLIENT,
}


def audit_binary_isa(blob: bytes) -> None:
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    bad = []
    for ins in md.disasm(blob[0x20:V98.DATA_OFF], V98.PLUGIN_LOAD + 0x20):
        if ins.mnemonic in ("bl", "b.w") and ins.op_str.startswith("#"):
            tgt = int(ins.op_str[1:], 16)
            if not (V98.PLUGIN_LOAD <= tgt < V98.PLUGIN_LOAD + V98.DATA_OFF):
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
    uc.mem_write(V98.PLUGIN_LOAD, blob)
    uc.mem_write(V98.KEY_SITE, struct.pack("<I", V98.KEY_ORIG))
    uc.mem_write(V98.FUNNEL_SITE, struct.pack("<I", V98.FUNNEL_ORIG))
    uc.mem_write(V98.LIVE_HOOK, struct.pack("<I", V98.LIVE_ORIG))
    uc.mem_write(V98.STILL_HOOK, struct.pack("<I", V98.STILL_ORIG))
    uc.mem_write(V98.VIS_SITE, struct.pack("<I", V98.VIS_ORIG))
    uc.mem_write(V98.TOUCH_SITE, struct.pack("<I", V98.TOUCH_ORIG))
    uc.mem_write(V98.REC_LIMIT_SITE, struct.pack("<H", V98.REC_LIMIT_ORIG))
    uc.mem_write(V60.BR_CLAMP_SITE, struct.pack("<H", V60.BR_CLAMP_ORIG))

    for va, link, n in (
        (V98.Q23_ROW_VA,   0x045EE730, 0x3C),
        (V98.CAP_ASP_SITE, 0x041B59E2, 2),
        (V98.CAP_WIN_SITE, 0x041B5A64, 2),
        (V98.ENC_RES_SITE, 0x04360B80, 2),
        (V98.C4K_TBL1_VA,  0x0450313C, 0x40),
        (V98.C4K_TBL2_VA,  0x04504F24, 0x40),
    ):
        uc.mem_write(va, prog[link - 0x04000000:link - 0x04000000 + n])

    uc.mem_write(V98.AE_ENTRY_VA, struct.pack("<HHHHI", 0x0600, 0x0100, 0x0500, 0x0000, V98.AE_SELF_PTR))
    uc.mem_write(V98.AE_FLASH1_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0100))
    uc.mem_write(V98.AE_FLASH2_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0300))
    uc.mem_write(V98.MTX_STATE_VA, struct.pack("<I", 2))
    uc.mem_write(V98.MENU_ON_VA, struct.pack("<I", 0))
    uc.mem_write(V98.CAMINFO_NVRAM_VA, struct.pack("<III", 428, 14286, 17))
    uc.mem_write(V98.REC_STATE_VA, struct.pack("<I", 0))
    uc.mem_write(V98.CAM_MODE_VA, struct.pack("<I", 1))
    uc.mem_write(V98.SCREEN_CTX + 0x2C, struct.pack("<I", SURF_REC))
    uc.mem_write(SURF_REC, struct.pack("<IIHHHHII", 0, 0x097AA200, 1024, 768, 4096, 1, FB_A, FB_B))
    uc.mem_write(V98.DCACHE_CLEAN, struct.pack("<I", 0xE12FFF1E))
    uc.mem_write(V98.DCACHE_CLEAN_INV, struct.pack("<I", 0xE12FFF1E))

    vfs = V50S.StreamVirtualFS()
    vfs.install(uc)
    meta = {
        "dly_calls": 0, "stop_after_dly": 1, "card_present": 1,
        "ks_w0": 0, "ks_w1": 0, "ks_w2": 0, "ks_w3": 0,
        "bank1_dial": 0, "dial0": 0, "dial1": 0, "dial2": 0,
    }

    def hook(u: Uc, addr: int, size: int, _ud) -> None:
        if addr in (V98.DCACHE_CLEAN, V98.DCACHE_CLEAN_INV):
            return
        if addr == V98.HELPER_VA:
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == V98.KEY_TARGET:
            u.mem_write(V98.KEY_STATE, struct.pack("<IIII", meta["ks_w0"], meta["ks_w1"], meta["ks_w2"], meta["ks_w3"]))
            b1 = meta["bank1_dial"]
            u.mem_write(V98.KEY_STATE + 0x10, struct.pack("<IIII", b1, b1, b1, b1))
            u.mem_write(V98.KEY_STATE + 0x30, struct.pack("<I", 0x00000100))
            u.mem_write(V98.KEY_STATE + 0x3C, struct.pack("<Bbbbbbb", 0x10, meta["dial0"], 0, meta["dial1"], meta["dial2"], 1, 2))
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == V98.TOUCH_TARGET:
            u.reg_write(UC_ARM_REG_R0, 1)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr in (V98.EGL_WAIT_CLIENT, V98.LOCK13_ACQ, V98.LOCK13_REL, V98.VIS_APPLY):
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == V98.CARD_PRESENT_FN:
            u.reg_write(UC_ARM_REG_R0, meta["card_present"])
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == V98.ACRE_TSK:
            u.mem_write(V98.TASK_PTR_ARR, struct.pack("<I", TCB_MOCK))
            u.mem_write(TCB_MOCK, struct.pack("<I", V98.THRD_MAGIC))
            u.mem_write(TCB_MOCK + 0xD8, struct.pack("<I", V98.BG_TASK_VA | 1))
            u.reg_write(UC_ARM_REG_R0, 1)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == V98.DLY_TSK:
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
    print("=== G95 NOVA v9.8 SHIFT-LEFT & EXACT 1-PRESS MENU REPLAY GATE ===")
    subprocess.run([
        sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
        os.path.join(BASE, "g95-tools/g95_nova_v9_8_zh_build.py"),
        os.path.join(BASE, "g95-tools/g95_nova_v9_8_zh_verify.py"),
    ], check=True)
    blob = open(V98.OUT, "rb").read()
    prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    assert len(blob) == V98.PLUGIN_SIZE
    tmp = bytearray(blob)
    tmp[0x14:0x18] = b"\x00\x00\x00\x00"
    assert struct.unpack_from("<I", blob, 0x14)[0] == (zlib.crc32(tmp) & 0xFFFFFFFF)
    audit_binary_isa(blob)
    print("[PASS] Gate 1: Address lint + Header/CRC + Binary ISA")

    uc, vfs, meta = make_sim(blob, prog)
    run_fn(uc, V98.INST_VA, max_ins=500000)

    # ---- Gate 2: EXACT 1-Press / 0-Repeat / 1-Release Short-Press MENU Replay ----
    # Step A: Hold MENU (0x10) for 3 scans (< HOLD_SCANS), verify camera sees 0x00 on all 4 words
    for s in range(3):
        meta["ks_w0"] = 0x10
        meta["ks_w1"] = 0x10 if s == 0 else 0
        meta["ks_w2"], meta["ks_w3"] = 0, 0
        run_fn(uc, V98.KEY_STUB_VA)
        w0, w1, w2, w3 = struct.unpack("<IIII", uc.mem_read(V98.KEY_STATE, 16))
        assert (w0, w1, w2, w3) == (0, 0, 0, 0), f"MENU leaked during hold scan {s}: {(w0, w1, w2, w3)}"

    # Step B: Release MENU -> triggers 3-scan clean replay!
    # Release scan itself is Scan 1 (r2=3): MUST emit raw=0x10, PRESS=0x10, repeat=0, release=0!
    meta["ks_w0"], meta["ks_w1"], meta["ks_w2"], meta["ks_w3"] = 0, 0, 0, 0x10
    run_fn(uc, V98.KEY_STUB_VA)
    s1 = struct.unpack("<IIII", uc.mem_read(V98.KEY_STATE, 16))
    assert s1 == (0x10, 0x10, 0, 0), f"Replay Scan 1 wrong: got {[hex(x) for x in s1]}, want [0x10, 0x10, 0, 0]"

    # Scan 2 (r2=2): MUST emit raw=0x10, press=0, repeat=0, release=0!
    meta["ks_w3"] = 0
    run_fn(uc, V98.KEY_STUB_VA)
    s2 = struct.unpack("<IIII", uc.mem_read(V98.KEY_STATE, 16))
    assert s2 == (0x10, 0, 0, 0), f"Replay Scan 2 wrong: got {[hex(x) for x in s2]}, want [0x10, 0, 0, 0]"

    # Scan 3 (r2=1): MUST emit raw=0, press=0, repeat=0, RELEASE=0x10!
    run_fn(uc, V98.KEY_STUB_VA)
    s3 = struct.unpack("<IIII", uc.mem_read(V98.KEY_STATE, 16))
    assert s3 == (0, 0, 0, 0x10), f"Replay Scan 3 wrong: got {[hex(x) for x in s3]}, want [0, 0, 0, 0x10]"

    # Scan 4 (done): MUST emit (0, 0, 0, 0)!
    run_fn(uc, V98.KEY_STUB_VA)
    s4 = struct.unpack("<IIII", uc.mem_read(V98.KEY_STATE, 16))
    assert s4 == (0, 0, 0, 0), f"Replay Scan 4 wrong: got {[hex(x) for x in s4]}, want [0, 0, 0, 0]"
    print("[PASS] Gate 2: Short-Press MENU Replay — EXACTLY 1 PRESS (scan 1), 0 REPEAT, 1 RELEASE (scan 3), 0 after!")

    # ---- Gate 3: Bank-1 Dial Mute + Touch + C4K Regression ----
    uc.mem_write(V98.STATE_VA + V2.S_SW30, struct.pack("<I", 0x00000100 & V98.SW30_MASK))
    uc.mem_write(V98.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    meta["ks_w0"], meta["ks_w1"], meta["ks_w2"], meta["ks_w3"] = 0, 0, 0, 0
    meta["bank1_dial"] = 0x00001055
    meta["dial0"], meta["dial1"], meta["dial2"] = 3, -2, 5
    run_fn(uc, V98.KEY_STUB_VA)
    assert struct.unpack("<IIII", uc.mem_read(V98.KEY_STATE + 0x10, 16)) == (0x1000, 0x1000, 0x1000, 0x1000)
    assert run_fn(uc, V98.TOUCH_HOOK_VA, r0=0x06250000, r1=1) == 0
    print("[PASS] Gate 3: Bank-1 Dial Mute + Touchscreen Mute regression PASS")
    print("\n=== ALL SHIFT-LEFT GATES PASS FOR G95 NOVA v9.8 ===")


if __name__ == "__main__":
    main()
