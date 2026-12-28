#!/usr/bin/env python3
"""Full Shift-Left Audit + 3-Point OSD Alpha Menu Auto-Hide + Open Gate 4:3 Capture Window Fix + ISA Gate for v9.0."""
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
import g95_nova_v9_0_zh_build as V90                              # noqa: E402

STOP_PC = 0x847F8000
FB_A = 0x19D5C800
FB_B = 0x19A5C800
SURF_REC = 0x07F9F760
OUT_IDX_VA = 0x847C9D00
TCB_MOCK = 0x0623D000

ALLOWED_EXT_THUMB_BRANCHES = {
    V90.LUT_ORIG_RT, V90.FUNNEL_CONT, V90.KEY_TARGET,
    V90.FS_OPEN, V90.FS_CLOSE, V90.FS_READ, V90.FS_WRITE,
    V90.FS_PARSE, V90.FS_FLUSH, V90.EGL_WAIT_CLIENT,
}


def audit_binary_isa(blob: bytes) -> None:
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    bad = []
    for ins in md.disasm(blob[0x20:V90.DATA_OFF], V90.PLUGIN_LOAD + 0x20):
        if ins.mnemonic in ("bl", "b.w") and ins.op_str.startswith("#"):
            tgt = int(ins.op_str[1:], 16)
            if not (V90.PLUGIN_LOAD <= tgt < V90.PLUGIN_LOAD + V90.DATA_OFF):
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
    uc.mem_write(V90.PLUGIN_LOAD, blob)
    uc.mem_write(V90.KEY_SITE, struct.pack("<I", V90.KEY_ORIG))
    uc.mem_write(V90.FUNNEL_SITE, struct.pack("<I", V90.FUNNEL_ORIG))
    uc.mem_write(V90.LIVE_HOOK, struct.pack("<I", V90.LIVE_ORIG))
    uc.mem_write(V90.STILL_HOOK, struct.pack("<I", V90.STILL_ORIG))
    uc.mem_write(V90.VIS_SITE, struct.pack("<I", V90.VIS_ORIG))
    uc.mem_write(V90.REC_LIMIT_SITE, struct.pack("<H", V90.REC_LIMIT_ORIG))
    uc.mem_write(V60.BR_CLAMP_SITE, struct.pack("<H", V60.BR_CLAMP_ORIG))

    # Load REAL G95 V1.2 bytes from 03_program.bin for Q23_ROW_VA and CAP_ASP_SITE!
    for va, link, n in (
        (V90.Q23_ROW_VA,   0x045EE730, 0x3C),
        (V90.CAP_ASP_SITE, 0x041B59E2, 2),
    ):
        uc.mem_write(va, prog[link - 0x04000000:link - 0x04000000 + n])
    assert struct.unpack("<H", uc.mem_read(V90.CAP_ASP_SITE, 2))[0] == V90.CAP_ASP_ORIG

    uc.mem_write(V90.AE_ENTRY_VA, struct.pack("<HHHHI", 0x0600, 0x0100, 0x0500, 0x0000, V90.AE_SELF_PTR))
    uc.mem_write(V90.AE_FLASH1_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0100))
    uc.mem_write(V90.AE_FLASH2_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0300))
    uc.mem_write(V90.MTX_STATE_VA, struct.pack("<I", 2))
    uc.mem_write(V90.MENU_ON_VA, struct.pack("<I", 0))
    uc.mem_write(V90.CAMINFO_NVRAM_VA, struct.pack("<III", 428, 14286, 17))
    uc.mem_write(V90.REC_STATE_VA, struct.pack("<I", 0))
    uc.mem_write(V90.SCREEN_CTX + 0x2C, struct.pack("<I", SURF_REC))
    uc.mem_write(SURF_REC, struct.pack("<IIHHHHII", 0, 0x097AA200, 1024, 768, 4096, 1, FB_A, FB_B))

    # ARM bx lr stubs for ARM-mode cache routines (MUST be called with CPSR.T == 0!)
    uc.mem_write(V90.DCACHE_CLEAN, struct.pack("<I", 0xE12FFF1E))
    uc.mem_write(V90.DCACHE_CLEAN_INV, struct.pack("<I", 0xE12FFF1E))

    vfs = V50S.StreamVirtualFS()
    vfs.install(uc)
    meta = {
        "acre_calls": 0, "dly_calls": 0, "stop_after_dly": 1, "card_present": 1,
        "dcache_arm_calls": 0, "dcache_inv_arm_calls": 0, "helper_arm_calls": 0, "egl_wait_calls": 0,
    }

    def hook(u: Uc, addr: int, size: int, _ud) -> None:
        t_bit = (u.reg_read(UC_ARM_REG_CPSR) >> 5) & 1
        if addr == V90.DCACHE_CLEAN:
            assert t_bit == 0, "ISA FAULT: DCACHE_CLEAN called in THUMB mode!"
            meta["dcache_arm_calls"] += 1
            return
        if addr == V90.DCACHE_CLEAN_INV:
            assert t_bit == 0, "ISA FAULT: DCACHE_CLEAN_INV called in THUMB mode!"
            meta["dcache_inv_arm_calls"] += 1
            return
        if addr == V90.HELPER_VA:
            assert t_bit == 0, "ISA FAULT: HELPER_VA called in THUMB mode!"
            meta["helper_arm_calls"] += 1
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == V90.EGL_WAIT_CLIENT:
            assert t_bit == 1
            meta["egl_wait_calls"] += 1
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr in (V90.LOCK13_ACQ, V90.LOCK13_REL, V90.VIS_REAP_VA, V90.VIS_REAPPLY,
                    V90.KEY_TARGET, V90.LUT_ORIG_RT):
            assert t_bit == 1
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == (V90.ACRE_TSK & ~1):
            assert t_bit == 1
            meta["acre_calls"] += 1
            ctsk = struct.unpack("<6I", u.mem_read(u.reg_read(UC_ARM_REG_R0), 24))
            tid = 77
            u.mem_write(V90.TASK_PTR_ARR + (tid - 1) * 4, struct.pack("<I", TCB_MOCK))
            u.mem_write(TCB_MOCK, struct.pack("<I", V90.THRD_MAGIC))
            u.mem_write(TCB_MOCK + 0xD8, struct.pack("<I", ctsk[2]))
            u.reg_write(UC_ARM_REG_R0, tid)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif addr == (V90.DLY_TSK & ~1):
            assert t_bit == 1
            meta["dly_calls"] += 1
            if meta["dly_calls"] > meta["stop_after_dly"]:
                u.emu_stop()
                return
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif addr == (V90.CARD_PRESENT_FN & ~1):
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
                        "g95-tools/g95_nova_v9_0_zh_build.py", "g95-tools/g95_nova_v9_0_zh_verify.py"],
                       cwd=BASE, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr

    V85V.audit_state_zero_overlap()

    blob = open(V90.OUT, "rb").read()
    prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    assert blob[:4] == b"G95P" and len(blob) == V90.PLUGIN_SIZE
    hdr_crc = struct.unpack_from("<I", blob, 0x14)[0]
    tmp = bytearray(blob)
    struct.pack_into("<I", tmp, 0x14, 0)
    assert (zlib.crc32(tmp) & 0xFFFFFFFF) == hdr_crc, "G95P CRC32 mismatch!"
    audit_binary_isa(blob)

    uc, vfs, meta = make_sim(blob, prog)
    # 1. Cold boot installer (MUST NOT touch CAP_ASP_SITE or Q23 when S_VID_MODE_B == 0!)
    call(uc, V90.INST_VA)
    assert struct.unpack("<I", uc.mem_read(V90.STATE_VA, 4))[0] == V90.STATE_MAGIC
    assert struct.unpack("<H", uc.mem_read(V90.CAP_ASP_SITE, 2))[0] == V90.CAP_ASP_ORIG
    assert struct.unpack("<I", uc.mem_read(V90.Q23_ROW_VA + 0x2C, 4))[0] == V90.Q23_ENG_STOCK

    # 2. Test Open Gate 4:3 (S_VID_MODE_B == 1) -> Q23 eng=0x33 AND CAP_ASP_SITE=0x2000 + HELPER_VA!
    h_before = meta["helper_arm_calls"]
    uc.mem_write(V90.STATE_VA + V90.S_VID_MODE_B, bytes([1]))
    call(uc, V90.VID_APPLY_VA)
    assert struct.unpack("<I", uc.mem_read(V90.Q23_ROW_VA + 0x20, 4))[0] == V90.Q23_CLS_OG43
    assert struct.unpack("<I", uc.mem_read(V90.Q23_ROW_VA + 0x2C, 4))[0] == V90.Q23_ENG_OG43
    assert struct.unpack("<I", uc.mem_read(V90.Q23_ROW_VA + 0x30, 4))[0] == V90.Q23_ENG_OG43
    assert struct.unpack("<H", uc.mem_read(V90.CAP_ASP_SITE, 2))[0] == V90.CAP_ASP_OG43
    assert meta["helper_arm_calls"] == h_before + 1, "HELPER_VA SMP I-cache sync must run on CAP_ASP patch!"

    # Zero-write skip check on repeated call!
    h_before2 = meta["helper_arm_calls"]
    call(uc, V90.VID_APPLY_VA)
    assert meta["helper_arm_calls"] == h_before2, "Zero-write skip failed!"

    # 3. Test Cinema 4K (S_VID_MODE_B == 2) -> Q23 eng=0x1C AND CAP_ASP_SITE restored to 0x2002!
    uc.mem_write(V90.STATE_VA + V90.S_VID_MODE_B, bytes([2]))
    call(uc, V90.VID_APPLY_VA)
    assert struct.unpack("<I", uc.mem_read(V90.Q23_ROW_VA + 0x2C, 4))[0] == V90.Q23_ENG_C4K
    assert struct.unpack("<H", uc.mem_read(V90.CAP_ASP_SITE, 2))[0] == V90.CAP_ASP_ORIG
    assert meta["helper_arm_calls"] == h_before2 + 1

    # 4. Test Fail-Closed on CAP_ASP_SITE (corrupt bytes 0xDEAD untouched!)
    uc.mem_write(V90.CAP_ASP_SITE, struct.pack("<H", 0xDEAD))
    uc.mem_write(V90.STATE_VA + V90.S_VID_MODE_B, bytes([1]))
    call(uc, V90.VID_APPLY_VA)
    assert struct.unpack("<H", uc.mem_read(V90.CAP_ASP_SITE, 2))[0] == 0xDEAD, "Fail-closed violated!"
    uc.mem_write(V90.CAP_ASP_SITE, struct.pack("<H", V90.CAP_ASP_ORIG))
    uc.mem_write(V90.STATE_VA + V90.S_VID_MODE_B, bytes([0]))
    call(uc, V90.VID_APPLY_VA)

    # 5. Test 3-Point OSD Alpha Ownership Guard in swap_v90 (osd_back = FB_B when [s+0xe]==1)
    uc.mem_write(V90.STATE_VA + V90.S_OVL_GUIDE_B, bytes([3]))    # Rule of thirds
    uc.mem_write(V90.STATE_VA + V90.S_OVL_SAFE_B, bytes([1]))     # 90% Safe Frame

    # 5a. Plain Live View (all transparent 0x00000000): MUST draw on FB_B (osd_back) and leave FB_A clean!
    uc.mem_write(FB_A, bytes(V90.ERASE_BYTES))
    uc.mem_write(FB_B, bytes(V90.ERASE_BYTES))
    inv_before = meta["dcache_inv_arm_calls"]
    egl_before = meta["egl_wait_calls"]
    assert call(uc, V90.SWAP_VA, 0, OUT_IDX_VA) == 0
    assert meta["egl_wait_calls"] == egl_before + 1
    assert meta["dcache_inv_arm_calls"] == inv_before + 1         # Stopped at P1 (transparent!)
    assert px(uc, FB_B, 100, 160) == 0xFFFFFFCC, "Guide line missing on osd_back!"
    assert px(uc, FB_B, 100, 24) == 0xF5A623AA, "Safe Frame missing on osd_back!"
    assert px(uc, FB_A, 100, 160) == 0, "osd_front FB_A must NOT be touched!"

    # 5b. Live View with 1 partial icon at (200, 120) opaque, P2 (660, 120) transparent: MUST still draw!
    uc.mem_write(FB_B, bytes(V90.ERASE_BYTES))
    set_px(uc, FB_B, 200, 120, 0x202020FF)
    inv_before = meta["dcache_inv_arm_calls"]
    assert call(uc, V90.SWAP_VA, 0, OUT_IDX_VA) == 0
    assert meta["dcache_inv_arm_calls"] == inv_before + 2         # Checked P1 (opaque), then P2 (transparent!)
    assert px(uc, FB_B, 100, 24) == 0xF5A623AA, "Safe Frame must still draw if only 1 point is covered!"

    # 5c. Stock MENU opaque background (ALL 3 points opaque): MUST SKIP overlays completely!
    uc.mem_write(FB_B, bytes(V90.ERASE_BYTES))
    set_px(uc, FB_B, 200, 120, 0x1A1A1AFF)
    set_px(uc, FB_B, 660, 120, 0x1A1A1AFF)
    set_px(uc, FB_B, 432, 360, 0x1A1A1AFF)
    inv_before = meta["dcache_inv_arm_calls"]
    assert call(uc, V90.SWAP_VA, 0, OUT_IDX_VA) == 0
    assert meta["dcache_inv_arm_calls"] == inv_before + 3         # Checked all 3 points -> all opaque -> sw_no!
    assert px(uc, FB_B, 100, 160) == 0, "Guide leaked into Stock MENU!"
    assert px(uc, FB_B, 100, 24) == 0, "Safe Frame leaked into Stock MENU!"

    # 6. Menu OPEN + WYSIWYG Visual Gate PNG (Page 5 Tools -> "NOVA V9.0")
    uc.mem_write(V90.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    assert call(uc, V90.SWAP_VA, 0, OUT_IDX_VA) == 1
    assert struct.unpack("<I", uc.mem_read(OUT_IDX_VA, 4))[0] == 1
    uc.mem_write(V90.STATE_VA + V2.S_PAGE, struct.pack("<I", 5))
    uc.mem_write(V90.STATE_VA + V2.S_ROW, struct.pack("<I", 4))
    call(uc, V90.REDRAW_VA, 1)
    png_path = os.path.join(V90.OUT_DIR, "preview_tools_v90.png")
    V70S.write_png(png_path, bytes(uc.mem_read(FB_B, V90.VIEW_H * 4096)), V90.VIEW_W, V90.VIEW_H, 4096)
    assert os.path.getsize(png_path) > 5000

    print(
        f"ALL G95 NOVA v9.0 GATES PASS! "
        f"(ISA=OK, ARM DCACHE_CLEAN={meta['dcache_arm_calls']}, ARM DCACHE_CLEAN_INV={meta['dcache_inv_arm_calls']}, "
        f"ARM HELPER={meta['helper_arm_calls']}, 3pt-Alpha-AutoHide=PASS, CAP_ASP_SITE=PASS, PNG={png_path})"
    )


if __name__ == "__main__":
    main()
