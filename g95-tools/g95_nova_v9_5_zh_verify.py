#!/usr/bin/env python3
"""Full Shift-Left Audit + 3-Phase Playback LUT Auto-Bypass (CAM_MODE_VA=0x05EC82E8) Gate for v9.5."""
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
import g95_nova_v9_5_zh_build as V95                              # noqa: E402

STOP_PC = 0x847F8000
FB_A = 0x19D5C800
FB_B = 0x19A5C800
SURF_REC = 0x07F9F760
OUT_IDX_VA = 0x847C9D00
LUT_SEC_VA = 0x07556000
TCB_MOCK = 0x0623D000

ALLOWED_EXT_THUMB_BRANCHES = {
    V95.LUT_ORIG_RT, V95.FUNNEL_CONT, V95.KEY_TARGET,
    V95.FS_OPEN, V95.FS_CLOSE, V95.FS_READ, V95.FS_WRITE,
    V95.FS_PARSE, V95.FS_FLUSH, V95.EGL_WAIT_CLIENT,
}


def audit_binary_isa(blob: bytes) -> None:
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    bad = []
    for ins in md.disasm(blob[0x20:V95.DATA_OFF], V95.PLUGIN_LOAD + 0x20):
        if ins.mnemonic in ("bl", "b.w") and ins.op_str.startswith("#"):
            tgt = int(ins.op_str[1:], 16)
            if not (V95.PLUGIN_LOAD <= tgt < V95.PLUGIN_LOAD + V95.DATA_OFF):
                if tgt not in ALLOWED_EXT_THUMB_BRANCHES:
                    bad.append((hex(ins.address), ins.mnemonic, hex(tgt)))
    assert not bad, f"FORBIDDEN external Thumb branch: {bad}"


def make_sim(blob: bytes, prog: bytes):
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    for base, size in (
        (0x03EB0000, 0x00010000),
        (0x04000000, 0x00100000),
        (0x05EC0000, 0x00020000),                                 # CAM_MODE_VA 0x05EC82E8 + REC_STATE_VA 0x05ECAD00
        (0x06000000, 0x00400000),
        (0x07550000, 0x00010000),                                 # Mock LUT section buffer
        (0x07F80000, 0x00080000),
        (0x19A00000, 0x00800000),
        (A.PROGRAM_RT_BASE, 0x00B00000),
        (0x84C30000, 0x00010000),
    ):
        uc.mem_map(base, size)
    uc.mem_write(V95.PLUGIN_LOAD, blob)
    uc.mem_write(V95.KEY_SITE, struct.pack("<I", V95.KEY_ORIG))
    uc.mem_write(V95.FUNNEL_SITE, struct.pack("<I", V95.FUNNEL_ORIG))
    uc.mem_write(V95.LIVE_HOOK, struct.pack("<I", V95.LIVE_ORIG))
    uc.mem_write(V95.STILL_HOOK, struct.pack("<I", V95.STILL_ORIG))
    uc.mem_write(V95.VIS_SITE, struct.pack("<I", V95.VIS_ORIG))
    uc.mem_write(V95.REC_LIMIT_SITE, struct.pack("<H", V95.REC_LIMIT_ORIG))
    uc.mem_write(V60.BR_CLAMP_SITE, struct.pack("<H", V60.BR_CLAMP_ORIG))

    for va, link, n in (
        (V95.Q23_ROW_VA,   0x045EE730, 0x3C),
        (V95.CAP_ASP_SITE, 0x041B59E2, 2),
        (V95.CAP_WIN_SITE, 0x041B5A64, 2),
        (V95.ENC_RES_SITE, 0x04360B80, 2),
    ):
        uc.mem_write(va, prog[link - 0x04000000:link - 0x04000000 + n])

    uc.mem_write(V95.AE_ENTRY_VA, struct.pack("<HHHHI", 0x0600, 0x0100, 0x0500, 0x0000, V95.AE_SELF_PTR))
    uc.mem_write(V95.AE_FLASH1_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0100))
    uc.mem_write(V95.AE_FLASH2_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0300))
    uc.mem_write(V95.MTX_STATE_VA, struct.pack("<I", 2))
    uc.mem_write(V95.MENU_ON_VA, struct.pack("<I", 0))
    uc.mem_write(V95.CAMINFO_NVRAM_VA, struct.pack("<III", 428, 14286, 17))
    uc.mem_write(V95.REC_STATE_VA, struct.pack("<I", 0))
    uc.mem_write(V95.CAM_MODE_VA, struct.pack("<I", 1))           # Shooting mode
    uc.mem_write(V95.SCREEN_CTX + 0x2C, struct.pack("<I", SURF_REC))
    uc.mem_write(SURF_REC, struct.pack("<IIHHHHII", 0, 0x097AA200, 1024, 768, 4096, 1, FB_A, FB_B))

    uc.mem_write(V95.DCACHE_CLEAN, struct.pack("<I", 0xE12FFF1E))
    uc.mem_write(V95.DCACHE_CLEAN_INV, struct.pack("<I", 0xE12FFF1E))

    vfs = V50S.StreamVirtualFS()
    vfs.install(uc)
    meta = {
        "acre_calls": 0, "dly_calls": 0, "stop_after_dly": 1, "card_present": 1,
        "dcache_arm_calls": 0, "dcache_inv_arm_calls": 0, "helper_arm_calls": 0,
    }

    def hook(u: Uc, addr: int, size: int, _ud) -> None:
        t_bit = (u.reg_read(UC_ARM_REG_CPSR) >> 5) & 1
        if addr == V95.DCACHE_CLEAN:
            assert t_bit == 0
            meta["dcache_arm_calls"] += 1
            return
        if addr == V95.DCACHE_CLEAN_INV:
            assert t_bit == 0
            meta["dcache_inv_arm_calls"] += 1
            return
        if addr == V95.HELPER_VA:
            assert t_bit == 0
            meta["helper_arm_calls"] += 1
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr in (V95.EGL_WAIT_CLIENT, V95.LOCK13_ACQ, V95.LOCK13_REL, V95.VIS_REAP_VA,
                    V95.VIS_REAPPLY, V95.KEY_TARGET, V95.LUT_ORIG_RT):
            assert t_bit == 1
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == (V95.ACRE_TSK & ~1):
            assert t_bit == 1
            meta["acre_calls"] += 1
            ctsk = struct.unpack("<6I", u.mem_read(u.reg_read(UC_ARM_REG_R0), 24))
            tid = 77
            u.mem_write(V95.TASK_PTR_ARR + (tid - 1) * 4, struct.pack("<I", TCB_MOCK))
            u.mem_write(TCB_MOCK, struct.pack("<I", V95.THRD_MAGIC))
            u.mem_write(TCB_MOCK + 0xD8, struct.pack("<I", ctsk[2]))
            u.reg_write(UC_ARM_REG_R0, tid)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif addr == (V95.DLY_TSK & ~1):
            assert t_bit == 1
            meta["dly_calls"] += 1
            if meta["dly_calls"] > meta["stop_after_dly"]:
                u.emu_stop()
                return
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif addr == (V95.CARD_PRESENT_FN & ~1):
            assert t_bit == 1
            u.reg_write(UC_ARM_REG_R0, meta["card_present"])
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, hook)
    return uc, vfs, meta


def call(uc: Uc, fn: int, r0: int = 0, r1: int = 0, sp: int = 0x847C9E00) -> int:
    uc.reg_write(UC_ARM_REG_SP, sp)
    uc.reg_write(UC_ARM_REG_R0, r0)
    uc.reg_write(UC_ARM_REG_R1, r1)
    uc.reg_write(UC_ARM_REG_LR, STOP_PC | 1)
    uc.emu_start(fn | 1, STOP_PC, count=30000000)
    assert uc.reg_read(UC_ARM_REG_PC) == STOP_PC
    return uc.reg_read(UC_ARM_REG_R0)


def main() -> None:
    r = subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
                        "g95-tools/g95_nova_v9_5_zh_build.py", "g95-tools/g95_nova_v9_5_zh_verify.py"],
                       cwd=BASE, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr

    V85V.audit_state_zero_overlap()

    blob = open(V95.OUT, "rb").read()
    prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    assert blob[:4] == b"G95P" and len(blob) == V95.PLUGIN_SIZE
    hdr_crc = struct.unpack_from("<I", blob, 0x14)[0]
    tmp = bytearray(blob)
    struct.pack_into("<I", tmp, 0x14, 0)
    assert (zlib.crc32(tmp) & 0xFFFFFFFF) == hdr_crc
    audit_binary_isa(blob)

    uc, vfs, meta = make_sim(blob, prog)
    call(uc, V95.INST_VA)
    assert struct.unpack("<I", uc.mem_read(V95.STATE_VA, 4))[0] == V95.STATE_MAGIC

    # Prepare mock stock LUT section (unit 0, unique marker 0x11223344 in table)
    stock_sec = bytearray(V95.SECTION_BYTES)
    struct.pack_into("<IHHII", stock_sec, 0, 0, 5, 0, 1, 0x11223344)
    for i in range(1, 729):
        struct.pack_into("<I", stock_sec, 0xC + i * 4, 0x00112233 ^ i)
    uc.mem_write(LUT_SEC_VA, bytes(stock_sec))

    # Enable B&W Acros (film idx 4, strength 10, LUT_ON = 1, LUT_VER = 1)
    uc.mem_write(V95.STATE_VA + V2.S_LUT_ON, struct.pack("<I", 1))
    uc.mem_write(V95.STATE_VA + V2.S_FILM, struct.pack("<I", 4))
    uc.mem_write(V95.STATE_VA + V2.S_STRENGTH, struct.pack("<I", 10))
    uc.mem_write(V95.STATE_VA + V2.S_LUT_VER, struct.pack("<I", 1))

    # Phase 1: SHOOTING MODE (CAM_MODE_VA == 1) -> MUST apply Acros B&W LUT!
    uc.mem_write(V95.CAM_MODE_VA, struct.pack("<I", 1))
    call(uc, V95.LIVE_TRAMP_VA, LUT_SEC_VA)
    applied_sec = bytes(uc.mem_read(LUT_SEC_VA, V95.SECTION_BYTES))
    assert applied_sec != bytes(stock_sec), "Phase 1 failed: LUT was not applied in Shooting Mode!"
    assert struct.unpack_from("<I", applied_sec, 8)[0] == 7

    # Phase 2: PLAYBACK MODE (CAM_MODE_VA == 2) with S_LUT_ON STILL 1 -> MUST restore exact stock LUT!
    uc.mem_write(V95.CAM_MODE_VA, struct.pack("<I", 2))
    call(uc, V95.LIVE_TRAMP_VA, LUT_SEC_VA)
    pb_sec = bytes(uc.mem_read(LUT_SEC_VA, V95.SECTION_BYTES))
    assert pb_sec == bytes(stock_sec), "Phase 2 failed: Playback did NOT restore exact stock LUT!"

    # Phase 3: RETURN TO SHOOTING MODE (CAM_MODE_VA == 1) -> MUST immediately re-apply Acros B&W LUT!
    uc.mem_write(V95.CAM_MODE_VA, struct.pack("<I", 1))
    call(uc, V95.LIVE_TRAMP_VA, LUT_SEC_VA)
    resumed_sec = bytes(uc.mem_read(LUT_SEC_VA, V95.SECTION_BYTES))
    assert resumed_sec == applied_sec, "Phase 3 failed: Returning to Shooting Mode did not re-apply LUT!"

    # WYSIWYG PNG Visual Gate (Tools -> "NOVA V9.5")
    uc.mem_write(V95.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    assert call(uc, V95.SWAP_VA, 0, OUT_IDX_VA) == 1
    uc.mem_write(V95.STATE_VA + V2.S_PAGE, struct.pack("<I", 5))
    uc.mem_write(V95.STATE_VA + V2.S_ROW, struct.pack("<I", 4))
    call(uc, V95.REDRAW_VA, 1)
    png_path = os.path.join(V95.OUT_DIR, "preview_tools_v95.png")
    V70S.write_png(png_path, bytes(uc.mem_read(FB_B, V95.VIEW_H * 4096)), V95.VIEW_W, V95.VIEW_H, 4096)
    assert os.path.getsize(png_path) > 5000

    print(f"ALL G95 NOVA v9.5 GATES PASS! (ISA=OK, 3-Phase Shoot->Playback->Shoot LUT Bypass=PASS, PNG={png_path})")


if __name__ == "__main__":
    main()
