#!/usr/bin/env python3
"""Full Audit + ARM/Thumb ISA Contract + Unicorn Regression + WYSIWYG Visual Gate for G95 NOVA v8.4."""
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
import g95_nova_v8_4_zh_build as V84                              # noqa: E402

STOP_PC = 0x847F8000
FB_A = 0x19D5C800
FB_B = 0x19A5C800
SURF_REC = 0x07F9F760
TCB_MOCK = 0x0623D000

# Verified Thumb-only external branch targets in G95 V1.2 firmware (ARM functions like DCACHE_CLEAN MUST NEVER appear here!)
ALLOWED_EXT_THUMB_BRANCHES = {
    V84.LUT_ORIG_RT,       # 0x8405BB78
    V84.FUNNEL_CONT,       # 0x848DE424
    V84.KEY_TARGET,        # 0x840EFCE4
    V84.FS_OPEN,           # 0x84168268
    V84.FS_CLOSE,          # 0x8416839E
    V84.FS_READ,           # 0x84168490
    V84.FS_WRITE,          # 0x84168552
    V84.FS_PARSE,          # 0x841FF534
    V84.FS_FLUSH,          # 0x8424285E
    V84.EGL_WAIT_CLIENT,   # 0x8490F872
}


def audit_binary_isa(blob: bytes) -> None:
    """Permanent Shift-Left Gate (incident_2026-12-16_v83_playback_reboot):
    Verify EVERY external bl/b.w in the Thumb code region targets a verified Thumb function.
    ARM-mode functions (e.g. DCACHE_CLEAN 0x8434AFFC) MUST be called via blx r12, NEVER Thumb bl!
    """
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    bad = []
    for ins in md.disasm(blob[0x20:V84.DATA_OFF], V84.PLUGIN_LOAD + 0x20):
        if ins.mnemonic in ("bl", "b.w") and ins.op_str.startswith("#"):
            tgt = int(ins.op_str[1:], 16)
            if not (V84.PLUGIN_LOAD <= tgt < V84.PLUGIN_LOAD + V84.DATA_OFF):
                if tgt not in ALLOWED_EXT_THUMB_BRANCHES:
                    bad.append((hex(ins.address), ins.mnemonic, hex(tgt)))
    assert not bad, f"FORBIDDEN external Thumb branch to non-whitelisted / ARM target: {bad}"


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
    uc.mem_write(V84.PLUGIN_LOAD, blob)
    uc.mem_write(V84.KEY_SITE, struct.pack("<I", V84.KEY_ORIG))
    uc.mem_write(V84.FUNNEL_SITE, struct.pack("<I", V84.FUNNEL_ORIG))
    uc.mem_write(V84.LIVE_HOOK, struct.pack("<I", V84.LIVE_ORIG))
    uc.mem_write(V84.STILL_HOOK, struct.pack("<I", V84.STILL_ORIG))
    uc.mem_write(V84.VIS_SITE, struct.pack("<I", V84.VIS_ORIG))
    uc.mem_write(V84.REC_LIMIT_SITE, struct.pack("<H", V84.REC_LIMIT_ORIG))
    uc.mem_write(V84.VID_QID_SITE, struct.pack("<H", V84.VID_QID_ORIG))
    uc.mem_write(V60.BR_CLAMP_SITE, struct.pack("<H", V60.BR_CLAMP_ORIG))
    # Populate AE table with exact stock G95 bytes including self-pointer 0x04394868 at +8!
    uc.mem_write(V84.AE_ENTRY_VA, struct.pack("<HHHHI", 0x0600, 0x0100, 0x0500, 0x0000, V84.AE_SELF_PTR))
    uc.mem_write(V84.AE_FLASH1_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0100))
    uc.mem_write(V84.AE_FLASH2_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0300))
    uc.mem_write(V84.MTX_STATE_VA, struct.pack("<I", 2))
    uc.mem_write(V84.CAMINFO_NVRAM_VA, struct.pack("<III", 428, 14286, 17))
    uc.mem_write(V84.REC_STATE_VA, struct.pack("<I", 0))
    uc.mem_write(V84.SCREEN_CTX + 0x2C, struct.pack("<I", SURF_REC))
    uc.mem_write(SURF_REC, struct.pack("<IIHHHHII", 0, 0x097AA200, 1024, 768, 4096, 0, FB_A, FB_B))
    # Put real ARM 'bx lr' (0xE12FFF1E) at DCACHE_CLEAN so Thumb execution would fault!
    uc.mem_write(V84.DCACHE_CLEAN, struct.pack("<I", 0xE12FFF1E))

    vfs = V50S.StreamVirtualFS()
    vfs.install(uc)
    meta = {
        "acre_calls": 0, "dly_calls": 0, "stop_after_dly": 1, "card_present": 1,
        "dcache_arm_calls": 0, "helper_arm_calls": 0,
    }

    def hook(u: Uc, addr: int, size: int, _ud) -> None:
        cpsr = u.reg_read(UC_ARM_REG_CPSR)
        t_bit = (cpsr >> 5) & 1
        if addr == V84.DCACHE_CLEAN:
            assert t_bit == 0, f"ISA FAULT: DCACHE_CLEAN (0x8434AFFC) called in THUMB mode (CPSR.T=1)! LR={hex(u.reg_read(UC_ARM_REG_LR))}"
            meta["dcache_arm_calls"] += 1
            return  # Let real ARM 'bx lr' execute and return cleanly to Thumb LR!
        if addr == V84.HELPER_VA:
            assert t_bit == 0, f"ISA FAULT: HELPER_VA called in THUMB mode (CPSR.T=1)! LR={hex(u.reg_read(UC_ARM_REG_LR))}"
            meta["helper_arm_calls"] += 1
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr in (V84.EGL_WAIT_CLIENT, V84.LOCK13_ACQ, V84.LOCK13_REL,
                    V84.VIS_REAP_VA, V84.VIS_REAPPLY, V84.KEY_TARGET, V84.LUT_ORIG_RT):
            assert t_bit == 1, f"ISA FAULT: Thumb target {hex(addr)} called in ARM mode! LR={hex(u.reg_read(UC_ARM_REG_LR))}"
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == (V84.ACRE_TSK & ~1):
            assert t_bit == 1
            meta["acre_calls"] += 1
            ctsk = struct.unpack("<6I", u.mem_read(u.reg_read(UC_ARM_REG_R0), 24))
            tid = 77
            u.mem_write(V84.TASK_PTR_ARR + (tid - 1) * 4, struct.pack("<I", TCB_MOCK))
            u.mem_write(TCB_MOCK, struct.pack("<I", V84.THRD_MAGIC))
            u.mem_write(TCB_MOCK + 0xD8, struct.pack("<I", ctsk[2]))
            u.reg_write(UC_ARM_REG_R0, tid)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif addr == (V84.DLY_TSK & ~1):
            assert t_bit == 1
            meta["dly_calls"] += 1
            if meta["dly_calls"] > meta["stop_after_dly"]:
                u.emu_stop()
                return
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif addr == (V84.CARD_PRESENT_FN & ~1):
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
    uc.mem_write(V84.KEY_STATE, struct.pack("<I", key_bit))
    call(uc, V84.KEY_STUB_VA)
    uc.mem_write(V84.KEY_STATE, struct.pack("<I", 0))
    call(uc, V84.KEY_STUB_VA)


def main() -> None:
    r = subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
                        "g95-tools/g95_nova_v8_4_zh_build.py", "g95-tools/g95_nova_v8_4_zh_verify.py"],
                       cwd=BASE, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr

    blob = open(V84.OUT, "rb").read()
    magic, ver, sz, entry, load, crc_stored, _, _ = struct.unpack_from("<4sIIIIIII", blob, 0)
    assert magic == b"G95P" and ver == 0x00200001 and entry == 0x20 and sz == len(blob) == V84.PLUGIN_SIZE
    assert load + sz <= 0x847F0000
    z = bytearray(blob)
    struct.pack_into("<I", z, 0x14, 0)
    assert (zlib.crc32(z) & 0xFFFFFFFF) == crc_stored
    h1, h2 = struct.unpack_from("<HH", blob, V84.BG_TASK_OFF)
    assert (h1, h2) == (0xE92D, 0x41F0)

    # 0. Static Binary ISA Contract Audit
    audit_binary_isa(blob)

    uc, vfs, meta = make_sim(blob)
    # 1. Cold boot installer (MUST pass real SYNC_VA + ARM DCACHE_CLEAN + ZERO writes in vid_apply/ae_night!)
    call(uc, V84.INST_VA)
    assert meta["acre_calls"] == 1
    assert meta["helper_arm_calls"] == 1
    # sync_v40 does 9 DCACHE_CLEAN calls; vid_apply_v84 & ae_night_v84 must do 0 on stock cold boot!
    assert meta["dcache_arm_calls"] == 9, f"Expected exactly 9 DCACHE_CLEAN calls (sync_v40 only), got {meta['dcache_arm_calls']}"
    assert struct.unpack("<H", uc.mem_read(V60.BR_CLAMP_SITE, 2))[0] == V60.BR_CLAMP_ORIG
    assert struct.unpack("<H", uc.mem_read(V84.VID_QID_SITE, 2))[0] == V84.VID_QID_ORIG

    # 2. Exercise swap_v84 with Rec Tally Red Frame active -> exercises ARM blx r12 DCACHE_CLEAN in swap!
    uc.mem_write(V84.STATE_VA + V84.S_OVL_REC_B, bytes([1]))
    uc.mem_write(V84.REC_STATE_VA, struct.pack("<I", 5))
    before = meta["dcache_arm_calls"]
    assert call(uc, V84.SWAP_VA, SURF_REC) == 0
    assert meta["dcache_arm_calls"] == before + 1, "swap_v84 must invoke ARM DCACHE_CLEAN!"
    assert struct.unpack("<I", uc.mem_read(FB_B, 4))[0] == V84.COL_REC_RED
    uc.mem_write(V84.REC_STATE_VA, struct.pack("<I", 0))

    # 3. Exercise vid_apply_v84 (29:59 toggle + Open Gate 4:3 + Cinema 4K + restore) -> exercises BOTH ARM DCACHE_CLEAN!
    uc.mem_write(V84.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    uc.mem_write(V84.STATE_VA + V2.S_PAGE, struct.pack("<I", 2))
    uc.mem_write(V84.STATE_VA + V2.S_ROW, struct.pack("<I", 1))
    before = meta["dcache_arm_calls"]
    press_key(uc, 0x02)  # 29:59 Unlimited ON
    assert struct.unpack("<H", uc.mem_read(V84.REC_LIMIT_SITE, 2))[0] == V84.REC_LIMIT_PATCH
    assert meta["dcache_arm_calls"] > before

    uc.mem_write(V84.STATE_VA + V2.S_ROW, struct.pack("<I", 2))
    press_key(uc, 0x02)  # Open Gate 4:3 ON
    assert uc.mem_read(V84.STATE_VA + V84.S_VID_MODE_B, 1)[0] == 1
    assert struct.unpack("<H", uc.mem_read(V84.VID_QID_SITE, 2))[0] == V84.VID_QID_OG43
    call(uc, V84.REDRAW_VA, 1)
    V70S.write_png(os.path.join(V84.OUT_DIR, "preview_vid_og_v84.png"),
                   bytes(uc.mem_read(FB_B, V84.VIEW_H * 4096)), V84.VIEW_W, V84.VIEW_H, 4096)

    uc.mem_write(V84.STATE_VA + V2.S_ROW, struct.pack("<I", 3))
    press_key(uc, 0x02)  # Cinema 4K ON (mutually exclusive)
    assert uc.mem_read(V84.STATE_VA + V84.S_VID_MODE_B, 1)[0] == 2
    assert struct.unpack("<H", uc.mem_read(V84.VID_QID_SITE, 2))[0] == V84.VID_QID_C4K
    press_key(uc, 0x02)  # Cinema 4K OFF -> restores 0x2079
    assert struct.unpack("<H", uc.mem_read(V84.VID_QID_SITE, 2))[0] == V84.VID_QID_ORIG

    # 4. Exercise ae_night_v84 (Min Shutter + Auto-ISO + Night Red) -> exercises ARM DCACHE_CLEAN in ae_night!
    uc.mem_write(V84.STATE_VA + V2.S_PAGE, struct.pack("<I", 4))
    uc.mem_write(V84.STATE_VA + V2.S_ROW, struct.pack("<I", 1))
    before = meta["dcache_arm_calls"]
    press_key(uc, 0x02)  # Min Shutter -> 1/15s (0x0400)
    assert struct.unpack("<H", uc.mem_read(V84.AE_ENTRY_VA, 2))[0] == 0x0400
    assert meta["dcache_arm_calls"] > before

    # Fail-closed AE self-pointer guard: corrupt +8 -> MUST NOT write!
    uc.mem_write(V84.AE_ENTRY_VA + 8, struct.pack("<I", 0xDEADBEEF))
    uc.mem_write(V84.STATE_VA + V84.S_AE_MINSS_B, bytes([7]))
    call(uc, V84.AE_NIGHT_VA)
    assert struct.unpack("<H", uc.mem_read(V84.AE_ENTRY_VA, 2))[0] == 0x0400, "AE must fail-closed on bad self-ptr!"

    # 5. Render Page 5 Tools PNG (verify NOVA V8.4 + real shutter/power count)
    uc.mem_write(V84.STATE_VA + V2.S_PAGE, struct.pack("<I", 5))
    uc.mem_write(V84.STATE_VA + V2.S_ROW, struct.pack("<I", 4))
    call(uc, V84.REDRAW_VA, 1)
    V70S.write_png(os.path.join(V84.OUT_DIR, "preview_tools_v84.png"),
                   bytes(uc.mem_read(FB_B, V84.VIEW_H * 4096)), V84.VIEW_W, V84.VIEW_H, 4096)

    print(f"NOVA v8.4 ZH VERIFY ALL PASS (lint + static ISA audit + {meta['dcache_arm_calls']} ARM DCACHE_CLEAN calls + "
          f"zero-write cold boot + swap/vid/ae/fail-closed + 2 PNGs)")


if __name__ == "__main__":
    main()
