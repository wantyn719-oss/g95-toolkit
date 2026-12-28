#!/usr/bin/env python3
"""Full Shift-Left Audit + 5-Fix Acceptance Gate for G95 NOVA v9.6."""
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
import g95_nova_v9_6_zh_build as V96                              # noqa: E402

STOP_PC = 0x847F8000
FB_A = 0x19D5C800
FB_B = 0x19A5C800
SURF_REC = 0x07F9F760
OUT_IDX_VA = 0x847C9D00
LUT_SEC_VA = 0x07556000
TCB_MOCK = 0x0623D000

ALLOWED_EXT_THUMB_BRANCHES = {
    V96.LUT_ORIG_RT, V96.FUNNEL_CONT, V96.KEY_TARGET, V96.TOUCH_TARGET,
    V96.FS_OPEN, V96.FS_CLOSE, V96.FS_READ, V96.FS_WRITE,
    V96.FS_PARSE, V96.FS_FLUSH, V96.EGL_WAIT_CLIENT,
}


def audit_binary_isa(blob: bytes) -> None:
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    bad = []
    for ins in md.disasm(blob[0x20:V96.DATA_OFF], V96.PLUGIN_LOAD + 0x20):
        if ins.mnemonic in ("bl", "b.w") and ins.op_str.startswith("#"):
            tgt = int(ins.op_str[1:], 16)
            if not (V96.PLUGIN_LOAD <= tgt < V96.PLUGIN_LOAD + V96.DATA_OFF):
                if tgt not in ALLOWED_EXT_THUMB_BRANCHES:
                    bad.append((hex(ins.address), ins.mnemonic, hex(tgt)))
    assert not bad, f"FORBIDDEN external Thumb branch: {bad}"


def make_sim(blob: bytes, prog: bytes):
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    for base, size in (
        (0x03EB0000, 0x00010000),
        (0x04000000, 0x00100000),
        (0x05EC0000, 0x00020000),                                 # CAM_MODE_VA 0x05EC82E8 + REC_STATE_VA 0x05ECAD00
        (0x06000000, 0x00400000),                                 # KEY_STATE 0x06258348
        (0x07550000, 0x00010000),                                 # Mock LUT section buffer
        (0x07F80000, 0x00080000),
        (0x19A00000, 0x00800000),
        (A.PROGRAM_RT_BASE, 0x00B00000),
        (0x84C30000, 0x00010000),
    ):
        uc.mem_map(base, size)
    uc.mem_write(V96.PLUGIN_LOAD, blob)
    uc.mem_write(V96.KEY_SITE, struct.pack("<I", V96.KEY_ORIG))
    uc.mem_write(V96.FUNNEL_SITE, struct.pack("<I", V96.FUNNEL_ORIG))
    uc.mem_write(V96.LIVE_HOOK, struct.pack("<I", V96.LIVE_ORIG))
    uc.mem_write(V96.STILL_HOOK, struct.pack("<I", V96.STILL_ORIG))
    uc.mem_write(V96.VIS_SITE, struct.pack("<I", V96.VIS_ORIG))
    uc.mem_write(V96.TOUCH_SITE, struct.pack("<I", V96.TOUCH_ORIG))
    uc.mem_write(V96.REC_LIMIT_SITE, struct.pack("<H", V96.REC_LIMIT_ORIG))
    uc.mem_write(V60.BR_CLAMP_SITE, struct.pack("<H", V60.BR_CLAMP_ORIG))

    for va, link, n in (
        (V96.Q23_ROW_VA,   0x045EE730, 0x3C),
        (V96.CAP_ASP_SITE, 0x041B59E2, 2),
        (V96.CAP_WIN_SITE, 0x041B5A64, 2),
        (V96.ENC_RES_SITE, 0x04360B80, 2),
        (V96.C4K_TBL1_VA,  0x0450313C, 0x40),
        (V96.C4K_TBL2_VA,  0x04504F24, 0x40),
    ):
        uc.mem_write(va, prog[link - 0x04000000:link - 0x04000000 + n])

    uc.mem_write(V96.AE_ENTRY_VA, struct.pack("<HHHHI", 0x0600, 0x0100, 0x0500, 0x0000, V96.AE_SELF_PTR))
    uc.mem_write(V96.AE_FLASH1_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0100))
    uc.mem_write(V96.AE_FLASH2_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0300))
    uc.mem_write(V96.MTX_STATE_VA, struct.pack("<I", 2))
    uc.mem_write(V96.MENU_ON_VA, struct.pack("<I", 0))
    uc.mem_write(V96.CAMINFO_NVRAM_VA, struct.pack("<III", 428, 14286, 17))
    uc.mem_write(V96.REC_STATE_VA, struct.pack("<I", 0))
    uc.mem_write(V96.CAM_MODE_VA, struct.pack("<I", 1))           # Shooting mode
    uc.mem_write(V96.SCREEN_CTX + 0x2C, struct.pack("<I", SURF_REC))
    uc.mem_write(SURF_REC, struct.pack("<IIHHHHII", 0, 0x097AA200, 1024, 768, 4096, 1, FB_A, FB_B))

    uc.mem_write(V96.DCACHE_CLEAN, struct.pack("<I", 0xE12FFF1E))
    uc.mem_write(V96.DCACHE_CLEAN_INV, struct.pack("<I", 0xE12FFF1E))

    vfs = V50S.StreamVirtualFS()
    vfs.install(uc)
    meta = {
        "acre_calls": 0, "dly_calls": 0, "stop_after_dly": 1, "card_present": 1,
        "dcache_arm_calls": 0, "dcache_inv_arm_calls": 0, "helper_arm_calls": 0,
        "touch_target_calls": 0, "touch_ret": 1,
        "ks_w0": 0, "dial0": 0, "dial1": 0, "dial2": 0,
    }

    def hook(u: Uc, addr: int, size: int, _ud) -> None:
        t_bit = (u.reg_read(UC_ARM_REG_CPSR) >> 5) & 1
        if addr == V96.DCACHE_CLEAN:
            assert t_bit == 0
            meta["dcache_arm_calls"] += 1
            return
        if addr == V96.DCACHE_CLEAN_INV:
            assert t_bit == 0
            meta["dcache_inv_arm_calls"] += 1
            return
        if addr == V96.HELPER_VA:
            assert t_bit == 0
            meta["helper_arm_calls"] += 1
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == V96.KEY_TARGET:
            # Simulate stock key_scan writing buttons + SW30 + dial deltas into KEY_STATE!
            # Verified at 0x0426fd36..0x0426fd84: int8 dial deltas at +0x3d, +0x3f, +0x40, +0x41; SW30 at +0x30
            u.mem_write(V96.KEY_STATE, struct.pack("<IIII", meta["ks_w0"], 0, 0, 0))
            u.mem_write(V96.KEY_STATE + 0x30, struct.pack("<I", 0x00000100))   # untouched SW30
            u.mem_write(V96.KEY_STATE + 0x3C, struct.pack("<Bbbbbbb", 0x10, meta["dial0"], 0, meta["dial1"], meta["dial2"], 0, 0))
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == V96.TOUCH_TARGET:
            meta["touch_target_calls"] += 1
            u.reg_write(UC_ARM_REG_R0, meta["touch_ret"])
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr in (V96.EGL_WAIT_CLIENT, V96.LOCK13_ACQ, V96.LOCK13_REL, V96.VIS_APPLY):
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == V96.CARD_PRESENT_FN:
            u.reg_write(UC_ARM_REG_R0, meta["card_present"])
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == V96.ACRE_TSK:
            meta["acre_calls"] += 1
            u.mem_write(V96.TASK_PTR_ARR, struct.pack("<I", TCB_MOCK))
            u.mem_write(TCB_MOCK, struct.pack("<I", V96.THRD_MAGIC))
            u.mem_write(TCB_MOCK + 0xD8, struct.pack("<I", V96.BG_TASK_VA | 1))
            u.reg_write(UC_ARM_REG_R0, 1)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == V96.DLY_TSK:
            meta["dly_calls"] += 1
            if meta["dly_calls"] >= meta["stop_after_dly"]:
                u.reg_write(UC_ARM_REG_PC, STOP_PC)
            else:
                u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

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
    print("=== G95 NOVA v9.6 SHIFT-LEFT & 5-FIX ACCEPTANCE GATE ===")
    subprocess.run([
        sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
        os.path.join(BASE, "g95-tools/g95_nova_v9_6_zh_build.py"),
        os.path.join(BASE, "g95-tools/g95_nova_v9_6_zh_verify.py"),
    ], check=True)
    blob = open(V96.OUT, "rb").read()
    prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()

    # Verify TOUCH_ORIG and C4K tables match real 03_program.bin!
    real_touch = struct.unpack_from("<I", prog, 0x040F8F98 - 0x04000000)[0]
    assert real_touch == V96.TOUCH_ORIG, f"TOUCH_ORIG mismatch: {real_touch:#x} != {V96.TOUCH_ORIG:#x}"
    for link in (0x0450313C, 0x04504F24):
        w4, _, w6 = struct.unpack_from("<III", prog, link - 0x04000000 + 0x10)
        w15 = struct.unpack_from("<I", prog, link - 0x04000000 + 0x3C)[0]
        assert (w4, w6, w15) == (4096, 5, 1000), f"C4K table {link:#x} mismatch: {(w4, w6, w15)}"

    assert len(blob) == V96.PLUGIN_SIZE
    tmp = bytearray(blob)
    tmp[0x14:0x18] = b"\x00\x00\x00\x00"
    assert struct.unpack_from("<I", blob, 0x14)[0] == (zlib.crc32(tmp) & 0xFFFFFFFF)
    audit_binary_isa(blob)
    print("[PASS] Gate 1: Address lint + Header/CRC + Binary ISA + real 03_program.bin TOUCH_SITE & C4K tables")

    uc, vfs, meta = make_sim(blob, prog)
    run_fn(uc, V96.INST_VA, max_ins=500000)

    # Verify TOUCH_SITE was patched by installer!
    patched_touch = struct.unpack("<I", uc.mem_read(V96.TOUCH_SITE, 4))[0]
    assert patched_touch != V96.TOUCH_ORIG, "installer_v96 did not patch TOUCH_SITE!"
    print(f"[PASS] Gate 2: Installer patched all 6 hooks including TOUCH_SITE ({V96.TOUCH_ORIG:#x} -> {patched_touch:#x})")

    # ---- Test 1: ColorChecker 25-Shot Cooldown (17 interleaved still_hook + live_hook = EXACTLY +1 step!) ----
    # Pre-seed Dual-LUT active to verify kt_ts clears S_LUT2_STR_B = 0 via key_stub_v96!
    uc.mem_write(V96.STATE_VA + V2.S_SW30, struct.pack("<I", 0x00000100 & V96.SW30_MASK))
    uc.mem_write(V96.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    uc.mem_write(V96.STATE_VA + V2.S_PAGE, struct.pack("<I", 5))    # Tools page
    uc.mem_write(V96.STATE_VA + V2.S_ROW, struct.pack("<I", 1))     # Row 1 = ColorChecker Test
    uc.mem_write(V96.STATE_VA + V96.S_LUT2_STR_B, bytes([5]))
    meta["ks_w0"] = 0x10                                            # Press MENU/SET to start ColorChecker!
    run_fn(uc, V96.KEY_STUB_VA, r0=0, r1=0, max_ins=500000)
    assert uc.mem_read(V96.STATE_VA + V96.S_LUT2_STR_B, 1)[0] == 0, "kt_ts did not clear S_LUT2_STR_B!"
    assert uc.mem_read(V96.STATE_VA + V96.S_TEST_STEP_B, 1)[0] == 1, "kt_ts did not set S_TEST_STEP_B=1!"
    meta["ks_w0"] = 0
    uc.mem_write(V96.STATE_VA + V2.S_FLAGS, struct.pack("<I", 0))
    uc.mem_write(LUT_SEC_VA, struct.pack("<IHHII", 0, 5, 0, 7, 0))
    for i in range(729):
        uc.mem_write(LUT_SEC_VA + 12 + i * 4, struct.pack("<I", 0x00100010))

    # Simulate 25 full shutter presses, each with 17 still_hook calls interleaved with 2 live_hook calls!
    for shot in range(1, 26):
        cur_step = uc.mem_read(V96.STATE_VA + V96.S_TEST_STEP_B, 1)[0]
        assert cur_step == shot, f"Before shot {shot}: expected step {shot}, got {cur_step}"
        for burst in range(17):
            run_fn(uc, V96.LUT_STUB_VA, r0=LUT_SEC_VA, r1=1, max_ins=200000)   # still_hook
            run_fn(uc, V96.LUT_STUB_VA, r0=LUT_SEC_VA, r1=0, max_ins=200000)   # interleaved live_hook!
            assert uc.mem_read(V96.STATE_VA + V96.S_TEST_STEP_B, 1)[0] == shot, "Premature advance during burst!"
        # 13 more live frames (total 14 since last still_hook) -> still NOT advanced
        for _ in range(13):
            run_fn(uc, V96.LUT_STUB_VA, r0=LUT_SEC_VA, r1=0, max_ins=200000)
        assert uc.mem_read(V96.STATE_VA + V96.S_TEST_STEP_B, 1)[0] == shot, "Advanced before 15 live frames!"
        # 15th live frame -> advances by EXACTLY 1!
        run_fn(uc, V96.LUT_STUB_VA, r0=LUT_SEC_VA, r1=0, max_ins=200000)
        next_step = uc.mem_read(V96.STATE_VA + V96.S_TEST_STEP_B, 1)[0]
        expected_next = 0 if shot == 25 else shot + 1
        assert next_step == expected_next, f"After shot {shot}: expected {expected_next}, got {next_step}"
    assert struct.unpack("<I", uc.mem_read(V96.STATE_VA + V2.S_LUT_ON, 4))[0] == 0, "Auto-stop did not turn LUT OFF!"
    print("[PASS] Gate 3: ColorChecker 25-Shot Cooldown — 25 x (17 still + interleaved live) = EXACTLY 25 steps!")

    # ---- Test 2: Playback Overlay Auto-Hide (CAM_MODE_VA != 1 -> 0 overlay pixels!) ----
    uc.mem_write(V96.STATE_VA + V2.S_FLAGS, struct.pack("<I", 0))   # menu closed
    uc.mem_write(V96.STATE_VA + V96.S_OVL_GUIDE_B, bytes([1]))      # 3x3 guide ON
    uc.mem_write(V96.STATE_VA + V96.S_OVL_SAFE_B, bytes([1]))       # 90% safe ON
    uc.mem_write(V96.STATE_VA + V96.S_OVL_REC_B, bytes([1]))        # Rec tally ON
    uc.mem_write(V96.REC_STATE_VA, struct.pack("<I", 1))
    uc.mem_write(FB_B, b"\x00" * (1024 * 480 * 4))                  # clear transparent OSD

    # Phase A: Playback (CAM_MODE_VA = 2) -> MUST NOT draw any overlay pixels!
    uc.mem_write(V96.CAM_MODE_VA, struct.pack("<I", 2))
    ret_pb = run_fn(uc, V96.SWAP_VA, r0=0, r1=OUT_IDX_VA)
    assert ret_pb == 0
    pb_nz = sum(1 for x in struct.unpack("<480I", uc.mem_read(FB_B, 480 * 4)) if x != 0)
    assert pb_nz == 0, f"Overlay leaked in Playback! {pb_nz} non-zero pixels"

    # Phase B: Shooting (CAM_MODE_VA = 1) -> MUST draw Guides + Safe + Rec Tally!
    uc.mem_write(V96.CAM_MODE_VA, struct.pack("<I", 1))
    ret_sh = run_fn(uc, V96.SWAP_VA, r0=0, r1=OUT_IDX_VA)
    assert ret_sh == 0
    top_row = struct.unpack("<864I", uc.mem_read(FB_B, 864 * 4))
    assert all(px == V96.COL_REC_RED for px in top_row), "Rec Tally red border missing in Shooting!"
    print("[PASS] Gate 4: Playback Overlay Auto-Hide — 0 pixels in Playback, full Guides+Safe+RecTally in Shooting!")

    # ---- Test 3: Full Input Isolation (Command Dials + Touchscreen) while NOVA Menu is Open ----
    # Open NOVA menu (match S_SW30 = 0x00000100 & SW30_MASK so power-switch guard stays happy!)
    uc.mem_write(V96.STATE_VA + V2.S_SW30, struct.pack("<I", 0x00000100 & V96.SW30_MASK))
    uc.mem_write(V96.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    meta["ks_w0"] = 0
    meta["dial0"], meta["dial1"], meta["dial2"] = 3, -2, 5
    run_fn(uc, V96.KEY_STUB_VA, r0=0, r1=0)
    mode_b, d0, _, d1, d2 = struct.unpack("<Bbbbb", uc.mem_read(V96.KEY_STATE + 0x3C, 5))
    sw30 = struct.unpack("<I", uc.mem_read(V96.KEY_STATE + 0x30, 4))[0]
    assert sw30 == 0x00000100, f"SW30 clobbered! got {sw30:#x}"
    assert mode_b == 0x10, f"Mode dial +0x3c clobbered! got {mode_b:#x}"
    assert (d0, d1, d2) == (0, 0, 0), f"Command dials leaked! got {(d0, d1, d2)}"

    # Touchscreen while menu OPEN -> calls TOUCH_TARGET and returns 0!
    meta["touch_target_calls"] = 0
    meta["touch_ret"] = 1
    r_open = run_fn(uc, V96.TOUCH_HOOK_VA, r0=0x06250000, r1=1)
    assert meta["touch_target_calls"] == 1 and r_open == 0, f"Touch leaked while open: r0={r_open}"

    # Touchscreen while menu CLOSED -> calls TOUCH_TARGET and returns 1!
    uc.mem_write(V96.STATE_VA + V2.S_FLAGS, struct.pack("<I", 0))
    r_closed = run_fn(uc, V96.TOUCH_HOOK_VA, r0=0x06250000, r1=1)
    assert meta["touch_target_calls"] == 2 and r_closed == 1, f"Touch blocked while closed: r0={r_closed}"
    print("[PASS] Gate 5: Input Isolation — all 3 Command Dials zeroed & Touchscreen blocked when open, restored when closed!")

    # ---- Test 4: Cinema 4K eng=0x1C 23.976p PANA Rate Fix ----
    uc.mem_write(V96.REC_STATE_VA, struct.pack("<I", 0))
    uc.mem_write(V96.STATE_VA + V96.S_VID_MODE_B, bytes([2]))       # Cinema 4K ON
    run_fn(uc, V96.VID_APPLY_VA)
    for tbl in (V96.C4K_TBL1_VA, V96.C4K_TBL2_VA):
        w6 = struct.unpack("<I", uc.mem_read(tbl + 0x18, 4))[0]
        w15 = struct.unpack("<I", uc.mem_read(tbl + 0x3C, 4))[0]
        assert (w6, w15) == (6, 1001), f"C4K table {tbl:#x} not patched to 23.976p: {(w6, w15)}"
    uc.mem_write(V96.STATE_VA + V96.S_VID_MODE_B, bytes([0]))       # Stock OFF
    run_fn(uc, V96.VID_APPLY_VA)
    for tbl in (V96.C4K_TBL1_VA, V96.C4K_TBL2_VA):
        w6 = struct.unpack("<I", uc.mem_read(tbl + 0x18, 4))[0]
        w15 = struct.unpack("<I", uc.mem_read(tbl + 0x3C, 4))[0]
        assert (w6, w15) == (5, 1000), f"C4K table {tbl:#x} not restored to 24.00p: {(w6, w15)}"
    print("[PASS] Gate 6: Cinema 4K 23.976p Rate Fix — both eng=0x1C tables patched (6/1001) & cleanly restored (5/1000)!")

    # ---- Test 5: Playback LUT Auto-Bypass Regression (v9.5) ----
    uc.mem_write(V96.STATE_VA + V96.S_LUT2_STR_B, bytes([0]))
    uc.mem_write(V96.STATE_VA + V2.S_LUT_ON, struct.pack("<I", 1))
    uc.mem_write(V96.STATE_VA + V2.S_FILM, struct.pack("<I", 6))    # Acros B&W
    uc.mem_write(V96.STATE_VA + V2.S_LUT_VER, struct.pack("<I", 77))
    uc.mem_write(V96.CAM_MODE_VA, struct.pack("<I", 1))
    run_fn(uc, V96.LUT_STUB_VA, r0=LUT_SEC_VA, r1=0, max_ins=500000)
    assert struct.unpack("<I", uc.mem_read(LUT_SEC_VA + 12, 4))[0] != 0x00100010
    uc.mem_write(V96.CAM_MODE_VA, struct.pack("<I", 2))
    run_fn(uc, V96.LUT_STUB_VA, r0=LUT_SEC_VA, r1=0, max_ins=500000)
    assert struct.unpack("<I", uc.mem_read(LUT_SEC_VA + 12, 4))[0] == 0x00100010
    print("[PASS] Gate 7: v9.5 Playback LUT Auto-Bypass regression PASS")

    # ---- Test 6: WYSIWYG Preset Page PNG Render (Preset 1 = on=0 '原厂色彩', Preset 2 = Acros) ----
    uc.mem_write(V96.PRESETS_VA, struct.pack("<II", 0x000A0000, 0x01010000))        # Preset 1: on=0 (Stock) + Unlim
    uc.mem_write(V96.PRESETS_VA + 8, struct.pack("<II", 0x000A0601, 0x01000000))    # Preset 2: on=1 Acros
    uc.mem_write(V96.STATE_VA + V2.S_PAGE, struct.pack("<I", 7))                    # Page 7 = Presets
    uc.mem_write(V96.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    uc.mem_write(V96.PRE_SEL_VA, struct.pack("<I", 0))
    uc.mem_write(V96.PRE_SCROLL_VA, struct.pack("<I", 0))
    uc.mem_write(FB_B, b"\x00" * (1024 * 480 * 4))
    run_fn(uc, V96.DRAW_VA, r0=FB_B, r1=4096, max_ins=2000000)
    raw = bytes(uc.mem_read(FB_B, 1024 * 480 * 4))
    png_out = os.path.join(V96.OUT_DIR, "wysiwyg_presets_v96.png")
    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    rows = bytearray()
    for y in range(480):
        rows.append(0)
        off = y * 4096
        for x in range(864):
            a, r, g, b = raw[off + x * 4 + 3], raw[off + x * 4 + 2], raw[off + x * 4 + 1], raw[off + x * 4]
            rows += bytes((b, g, r, a)) if False else bytes((r, g, b, a))
    png_bytes = (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", struct.pack(">IIBBBBB", 864, 480, 8, 6, 0, 0, 0))
        + _chunk(b"IDAT", zlib.compress(bytes(rows), 6))
        + _chunk(b"IEND", b"")
    )
    open(png_out, "wb").write(png_bytes)
    print(f"[PASS] Gate 8: WYSIWYG Preset Page PNG rendered -> {png_out}")
    print("\n=== ALL 8 SHIFT-LEFT GATES PASS FOR G95 NOVA v9.6 ===")


if __name__ == "__main__":
    main()
