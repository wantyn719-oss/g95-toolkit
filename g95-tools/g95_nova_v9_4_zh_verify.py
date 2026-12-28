#!/usr/bin/env python3
"""Full Shift-Left Audit + True MP4 Rec Tally (0x05ECAD00) + 4-Stage Open Gate 4:3 + Multi-Page PNG Gate for v9.4."""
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
import g95_nova_v9_4_zh_build as V94                              # noqa: E402

STOP_PC = 0x847F8000
FB_A = 0x19D5C800
FB_B = 0x19A5C800
SURF_REC = 0x07F9F760
OUT_IDX_VA = 0x847C9D00
TCB_MOCK = 0x0623D000

ALLOWED_EXT_THUMB_BRANCHES = {
    V94.LUT_ORIG_RT, V94.FUNNEL_CONT, V94.KEY_TARGET,
    V94.FS_OPEN, V94.FS_CLOSE, V94.FS_READ, V94.FS_WRITE,
    V94.FS_PARSE, V94.FS_FLUSH, V94.EGL_WAIT_CLIENT,
}


def audit_binary_isa(blob: bytes) -> None:
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    bad = []
    for ins in md.disasm(blob[0x20:V94.DATA_OFF], V94.PLUGIN_LOAD + 0x20):
        if ins.mnemonic in ("bl", "b.w") and ins.op_str.startswith("#"):
            tgt = int(ins.op_str[1:], 16)
            if not (V94.PLUGIN_LOAD <= tgt < V94.PLUGIN_LOAD + V94.DATA_OFF):
                if tgt not in ALLOWED_EXT_THUMB_BRANCHES:
                    bad.append((hex(ins.address), ins.mnemonic, hex(tgt)))
    assert not bad, f"FORBIDDEN external Thumb branch: {bad}"


def make_sim(blob: bytes, prog: bytes):
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    for base, size in (
        (0x03EB0000, 0x00010000),
        (0x04000000, 0x00100000),
        (0x05EC0000, 0x00020000),                                 # Covers MENU_ON_VA & REC_STATE_VA 0x05ECAD00!
        (0x06000000, 0x00400000),
        (0x07F80000, 0x00080000),
        (0x19A00000, 0x00800000),
        (A.PROGRAM_RT_BASE, 0x00B00000),
        (0x84C30000, 0x00010000),
    ):
        uc.mem_map(base, size)
    uc.mem_write(V94.PLUGIN_LOAD, blob)
    uc.mem_write(V94.KEY_SITE, struct.pack("<I", V94.KEY_ORIG))
    uc.mem_write(V94.FUNNEL_SITE, struct.pack("<I", V94.FUNNEL_ORIG))
    uc.mem_write(V94.LIVE_HOOK, struct.pack("<I", V94.LIVE_ORIG))
    uc.mem_write(V94.STILL_HOOK, struct.pack("<I", V94.STILL_ORIG))
    uc.mem_write(V94.VIS_SITE, struct.pack("<I", V94.VIS_ORIG))
    uc.mem_write(V94.REC_LIMIT_SITE, struct.pack("<H", V94.REC_LIMIT_ORIG))
    uc.mem_write(V60.BR_CLAMP_SITE, struct.pack("<H", V60.BR_CLAMP_ORIG))

    for va, link, n in (
        (V94.Q23_ROW_VA,   0x045EE730, 0x3C),
        (V94.CAP_ASP_SITE, 0x041B59E2, 2),
        (V94.CAP_WIN_SITE, 0x041B5A64, 2),
        (V94.ENC_RES_SITE, 0x04360B80, 2),
    ):
        uc.mem_write(va, prog[link - 0x04000000:link - 0x04000000 + n])

    uc.mem_write(V94.AE_ENTRY_VA, struct.pack("<HHHHI", 0x0600, 0x0100, 0x0500, 0x0000, V94.AE_SELF_PTR))
    uc.mem_write(V94.AE_FLASH1_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0100))
    uc.mem_write(V94.AE_FLASH2_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0300))
    uc.mem_write(V94.MTX_STATE_VA, struct.pack("<I", 2))
    uc.mem_write(V94.MENU_ON_VA, struct.pack("<I", 0))
    uc.mem_write(V94.CAMINFO_NVRAM_VA, struct.pack("<III", 428, 14286, 17))
    uc.mem_write(V94.REC_STATE_VA, struct.pack("<I", 0))
    uc.mem_write(V94.SCREEN_CTX + 0x2C, struct.pack("<I", SURF_REC))
    uc.mem_write(SURF_REC, struct.pack("<IIHHHHII", 0, 0x097AA200, 1024, 768, 4096, 1, FB_A, FB_B))

    uc.mem_write(V94.DCACHE_CLEAN, struct.pack("<I", 0xE12FFF1E))
    uc.mem_write(V94.DCACHE_CLEAN_INV, struct.pack("<I", 0xE12FFF1E))

    vfs = V50S.StreamVirtualFS()
    vfs.install(uc)
    meta = {
        "acre_calls": 0, "dly_calls": 0, "stop_after_dly": 1, "card_present": 1,
        "dcache_arm_calls": 0, "dcache_inv_arm_calls": 0, "helper_arm_calls": 0, "egl_wait_calls": 0,
    }

    def hook(u: Uc, addr: int, size: int, _ud) -> None:
        t_bit = (u.reg_read(UC_ARM_REG_CPSR) >> 5) & 1
        if addr == V94.DCACHE_CLEAN:
            assert t_bit == 0
            meta["dcache_arm_calls"] += 1
            return
        if addr == V94.DCACHE_CLEAN_INV:
            assert t_bit == 0
            meta["dcache_inv_arm_calls"] += 1
            return
        if addr == V94.HELPER_VA:
            assert t_bit == 0
            meta["helper_arm_calls"] += 1
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == V94.EGL_WAIT_CLIENT:
            assert t_bit == 1
            meta["egl_wait_calls"] += 1
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr in (V94.LOCK13_ACQ, V94.LOCK13_REL, V94.VIS_REAP_VA, V94.VIS_REAPPLY,
                    V94.KEY_TARGET, V94.LUT_ORIG_RT):
            assert t_bit == 1
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == (V94.ACRE_TSK & ~1):
            assert t_bit == 1
            meta["acre_calls"] += 1
            ctsk = struct.unpack("<6I", u.mem_read(u.reg_read(UC_ARM_REG_R0), 24))
            tid = 77
            u.mem_write(V94.TASK_PTR_ARR + (tid - 1) * 4, struct.pack("<I", TCB_MOCK))
            u.mem_write(TCB_MOCK, struct.pack("<I", V94.THRD_MAGIC))
            u.mem_write(TCB_MOCK + 0xD8, struct.pack("<I", ctsk[2]))
            u.reg_write(UC_ARM_REG_R0, tid)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif addr == (V94.DLY_TSK & ~1):
            assert t_bit == 1
            meta["dly_calls"] += 1
            if meta["dly_calls"] > meta["stop_after_dly"]:
                u.emu_stop()
                return
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif addr == (V94.CARD_PRESENT_FN & ~1):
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
        assert uc.reg_read(UC_ARM_REG_PC) == STOP_PC
    return uc.reg_read(UC_ARM_REG_R0)


def px(uc: Uc, fb: int, x: int, y: int) -> int:
    return struct.unpack("<I", uc.mem_read(fb + y * 4096 + x * 4, 4))[0]


def set_px(uc: Uc, fb: int, x: int, y: int, col: int) -> None:
    uc.mem_write(fb + y * 4096 + x * 4, struct.pack("<I", col))


def main() -> None:
    r = subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
                        "g95-tools/g95_nova_v9_4_zh_build.py", "g95-tools/g95_nova_v9_4_zh_verify.py"],
                       cwd=BASE, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr

    V85V.audit_state_zero_overlap()

    blob = open(V94.OUT, "rb").read()
    prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    assert blob[:4] == b"G95P" and len(blob) == V94.PLUGIN_SIZE
    hdr_crc = struct.unpack_from("<I", blob, 0x14)[0]
    tmp = bytearray(blob)
    struct.pack_into("<I", tmp, 0x14, 0)
    assert (zlib.crc32(tmp) & 0xFFFFFFFF) == hdr_crc
    audit_binary_isa(blob)

    uc, vfs, meta = make_sim(blob, prog)
    # 1. Cold boot installer
    call(uc, V94.INST_VA)
    assert struct.unpack("<I", uc.mem_read(V94.STATE_VA, 4))[0] == V94.STATE_MAGIC

    # 2. Recording Guard on vid_apply_v94 ([0x05ECAD00] == 1 MUST block patching!)
    uc.mem_write(V94.REC_STATE_VA, struct.pack("<I", 1))
    uc.mem_write(V94.STATE_VA + V94.S_VID_MODE_B, bytes([1]))
    call(uc, V94.VID_APPLY_VA)
    assert struct.unpack("<H", uc.mem_read(V94.ENC_RES_SITE, 2))[0] == V94.ENC_RES_STOCK, "Rec guard failed!"
    uc.mem_write(V94.REC_STATE_VA, struct.pack("<I", 0))
    call(uc, V94.VID_APPLY_VA)
    assert struct.unpack("<H", uc.mem_read(V94.CAP_ASP_SITE, 2))[0] == V94.CAP_ASP_OG43
    assert struct.unpack("<H", uc.mem_read(V94.CAP_WIN_SITE, 2))[0] == V94.CAP_WIN_OG43
    assert struct.unpack("<H", uc.mem_read(V94.ENC_RES_SITE, 2))[0] == V94.ENC_RES_OG43

    # 3. True MP4 Rec Tally Red Frame ([0x05ECAD00] != 0 -> 4px bright red border 0xEB2828FF!)
    uc.mem_write(V94.STATE_VA + V94.S_OVL_REC_B, bytes([1]))
    uc.mem_write(FB_B, bytes(V94.ERASE_BYTES))
    uc.mem_write(V94.REC_STATE_VA, struct.pack("<I", 0))
    assert call(uc, V94.SWAP_VA, 0, OUT_IDX_VA) == 0
    assert px(uc, FB_B, 2, 2) == 0, "Red frame must be OFF when [0x05ECAD00]==0!"

    uc.mem_write(FB_B, bytes(V94.ERASE_BYTES))
    uc.mem_write(V94.REC_STATE_VA, struct.pack("<I", 1))
    assert call(uc, V94.SWAP_VA, 0, OUT_IDX_VA) == 0
    assert px(uc, FB_B, 2, 2) == V94.COL_REC_RED, "Red frame top-left missing when [0x05ECAD00]==1!"
    assert px(uc, FB_B, 862, 478) == V94.COL_REC_RED, "Red frame bottom-right missing!"

    # 3b. Auto-hide in stock MENU even when overlays enabled
    uc.mem_write(FB_B, bytes(V94.ERASE_BYTES))
    set_px(uc, FB_B, 200, 120, 0x1A1A1AFF)
    set_px(uc, FB_B, 660, 120, 0x1A1A1AFF)
    set_px(uc, FB_B, 432, 360, 0x1A1A1AFF)
    assert call(uc, V94.SWAP_VA, 0, OUT_IDX_VA) == 0
    assert px(uc, FB_B, 2, 2) == 0, "Overlays leaked into Stock MENU!"
    uc.mem_write(V94.REC_STATE_VA, struct.pack("<I", 0))

    # 4. Recording-Safe Auto-Save Guard on bg_task_v94 ([0x05ECAD00] == 1 MUST NOT write SD!)
    uc.mem_write(V94.BG_CFG_GEN_VA, struct.pack("<I", 5))
    uc.mem_write(V94.BG_SAVED_GEN_VA, struct.pack("<I", 4))
    uc.mem_write(V94.REC_STATE_VA, struct.pack("<I", 1))
    meta["dly_calls"] = 0
    meta["stop_after_dly"] = 2
    call(uc, V94.BG_TASK_VA, expect_stop=False)
    assert struct.unpack("<I", uc.mem_read(V94.BG_SAVED_GEN_VA, 4))[0] == 4, "BG_TASK wrote SD while recording!"
    uc.mem_write(V94.REC_STATE_VA, struct.pack("<I", 0))

    # 5. Multi-Page WYSIWYG PNG Visual Gate (Home/Video, Overlays/RecTally, Tools/About V9.4)
    uc.mem_write(V94.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    assert call(uc, V94.SWAP_VA, 0, OUT_IDX_VA) == 1
    for fname, page, row in (
        ("preview_home_v94.png", 0, 2),
        ("preview_ovl_v94.png", 3, 2),
        ("preview_tools_v94.png", 5, 4),
    ):
        uc.mem_write(V94.STATE_VA + V2.S_PAGE, struct.pack("<I", page))
        uc.mem_write(V94.STATE_VA + V2.S_ROW, struct.pack("<I", row))
        call(uc, V94.REDRAW_VA, 1)
        p = os.path.join(V94.OUT_DIR, fname)
        V70S.write_png(p, bytes(uc.mem_read(FB_B, V94.VIEW_H * 4096)), V94.VIEW_W, V94.VIEW_H, 4096)
        assert os.path.getsize(p) > 5000

    print(
        f"ALL G95 NOVA v9.4 GATES PASS! "
        f"(ISA=OK, True-RecTally 0x05ECAD00=PASS, RecSafe-AutoSave=PASS, 4-Stage-OG43=PASS, 3 PNGs OK)"
    )


if __name__ == "__main__":
    main()
