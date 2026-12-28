#!/usr/bin/env python3
"""Full Audit + STATE_VA Zero-Overlap + FUNNEL Swap ABI + ARM/Thumb ISA + Unicorn + PNG Gate for G95 NOVA v8.5."""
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
import g95_nova_v8_5_zh_build as V85                              # noqa: E402

STOP_PC = 0x847F8000
FB_A = 0x19D5C800
FB_B = 0x19A5C800
SURF_REC = 0x07F9F760
OUT_IDX_VA = 0x847C9D00
TCB_MOCK = 0x0623D000

ALLOWED_EXT_THUMB_BRANCHES = {
    V85.LUT_ORIG_RT, V85.FUNNEL_CONT, V85.KEY_TARGET,
    V85.FS_OPEN, V85.FS_CLOSE, V85.FS_READ, V85.FS_WRITE,
    V85.FS_PARSE, V85.FS_FLUSH, V85.EGL_WAIT_CLIENT,
}


def audit_state_zero_overlap() -> None:
    """Permanent Shift-Left Gate (incident_2026-12-16_v84_swap_regression):
    Assert zero byte overlap across all active STATE_VA word and byte fields!
    """
    word_fields = [
        ("S_MAGIC", V2.S_MAGIC), ("S_OPEN", V2.S_OPEN), ("S_CLOSE", V2.S_CLOSE), ("S_FLAGS", V2.S_FLAGS),
        ("S_PAGE", V2.S_PAGE), ("S_ROW", V2.S_ROW), ("S_SCROLL", V2.S_SCROLL), ("S_LUT_ON", V2.S_LUT_ON),
        ("S_FILM", V2.S_FILM), ("S_STRENGTH", V2.S_STRENGTH), ("S_FMODE", V2.S_FMODE), ("S_CONTRAST", V2.S_CONTRAST),
        ("S_VID_RATE", V2.S_VID_RATE), ("S_VID_UNLIM", V2.S_VID_UNLIM), ("S_LUT_VER", V2.S_LUT_VER),
        ("S_APPLIED_VER", V2.S_APPLIED_VER), ("S_SERIAL", V2.S_SERIAL), ("S_DIRTY", V2.S_DIRTY),
        ("S_STOCKED", V2.S_STOCKED), ("S_SW30", V2.S_SW30), ("S_MUTED", V2.S_MUTED), ("S_SCANS", V2.S_SCANS),
        ("S_DRAWS", V2.S_DRAWS), ("S_CFG_LOADED", V2.S_CFG_LOADED), ("S_CFG_SAVED", V2.S_CFG_SAVED),
        ("S_KEY_SITE", V2.S_KEY_SITE), ("S_KEY_INST", V2.S_KEY_INST), ("S_FB_SITE", V2.S_FB_SITE),
        ("S_FB_INST", V2.S_FB_INST), ("S_LIVE_SITE", V2.S_LIVE_SITE), ("S_LIVE_INST", V2.S_LIVE_INST),
        ("S_STILL_SITE", V2.S_STILL_SITE), ("S_STILL_INST", V2.S_STILL_INST), ("S_VID_APPLIED", V2.S_VID_APPLIED),
        ("S_LIM_APPLIED", V2.S_LIM_APPLIED), ("S_LAST_FLAGS", V2.S_LAST_FLAGS), ("S_LAST_UNIT", V2.S_LAST_UNIT),
        ("S_S", V2.S_S), ("S_BUFB", V2.S_BUFB), ("S_TRIG", V85.S_TRIG), ("S_HOLD", V85.S_HOLD),
        ("S_REPLAY", V85.S_REPLAY), ("S_REPLAY_KEY", V85.S_REPLAY_KEY), ("S_PREV_RAW", V85.S_PREV_RAW),
        ("S_VIS_HITS", V85.S_VIS_HITS), ("S_HOME_ROW", V85.S_HOME_ROW),
        ("S_BG_TID", V85.S_BG_TID), ("S_BG_TICKS", V85.S_BG_TICKS), ("S_BG_SAVES", V85.S_BG_SAVES),
    ]
    byte_fields = [
        ("S_LUT2_FILM_B", V85.S_LUT2_FILM_B), ("S_LUT2_STR_B", V85.S_LUT2_STR_B),
        ("S_PICK_TGT_B", V85.S_PICK_TGT_B), ("S_OVL_GUIDE_B", V85.S_OVL_GUIDE_B),
        ("S_OVL_SAFE_B", V85.S_OVL_SAFE_B), ("S_OVL_REC_B", V85.S_OVL_REC_B),
        ("S_VID_MODE_B", V85.S_VID_MODE_B), ("S_NIGHT_LVL_B", V85.S_NIGHT_LVL_B),
        ("S_AE_MINSS_B", V85.S_AE_MINSS_B), ("S_AE_ISO_B", V85.S_AE_ISO_B),
        ("S_PRE_RET_B", V85.S_PRE_RET_B), ("S_TEST_STEP_B", V85.S_TEST_STEP_B),
        ("S_TEST_TAKEN_B", V85.S_TEST_TAKEN_B), ("S_EXT_LUTS_B", V85.S_EXT_LUTS_B),
    ]
    owners: dict[int, str] = {}
    for name, off in word_fields:
        for b in range(off, off + 4):
            assert b not in owners, f"STATE_VA overlap at +{hex(b)}: {owners[b]} vs {name}"
            owners[b] = name
    for name, off in byte_fields:
        assert off not in owners, f"STATE_VA overlap at +{hex(off)}: {owners[off]} vs {name}"
        owners[off] = name


def audit_binary_isa(blob: bytes) -> None:
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    bad = []
    for ins in md.disasm(blob[0x20:V85.DATA_OFF], V85.PLUGIN_LOAD + 0x20):
        if ins.mnemonic in ("bl", "b.w") and ins.op_str.startswith("#"):
            tgt = int(ins.op_str[1:], 16)
            if not (V85.PLUGIN_LOAD <= tgt < V85.PLUGIN_LOAD + V85.DATA_OFF):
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
    uc.mem_write(V85.PLUGIN_LOAD, blob)
    uc.mem_write(V85.KEY_SITE, struct.pack("<I", V85.KEY_ORIG))
    uc.mem_write(V85.FUNNEL_SITE, struct.pack("<I", V85.FUNNEL_ORIG))
    uc.mem_write(V85.LIVE_HOOK, struct.pack("<I", V85.LIVE_ORIG))
    uc.mem_write(V85.STILL_HOOK, struct.pack("<I", V85.STILL_ORIG))
    uc.mem_write(V85.VIS_SITE, struct.pack("<I", V85.VIS_ORIG))
    uc.mem_write(V85.REC_LIMIT_SITE, struct.pack("<H", V85.REC_LIMIT_ORIG))
    uc.mem_write(V85.VID_QID_SITE, struct.pack("<H", V85.VID_QID_ORIG))
    uc.mem_write(V60.BR_CLAMP_SITE, struct.pack("<H", V60.BR_CLAMP_ORIG))
    uc.mem_write(V85.AE_ENTRY_VA, struct.pack("<HHHHI", 0x0600, 0x0100, 0x0500, 0x0000, V85.AE_SELF_PTR))
    uc.mem_write(V85.AE_FLASH1_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0100))
    uc.mem_write(V85.AE_FLASH2_VA, struct.pack("<HHH", 0x0600, 0x0100, 0x0300))
    uc.mem_write(V85.MTX_STATE_VA, struct.pack("<I", 2))
    uc.mem_write(V85.CAMINFO_NVRAM_VA, struct.pack("<III", 428, 14286, 17))
    uc.mem_write(V85.REC_STATE_VA, struct.pack("<I", 0))
    uc.mem_write(V85.SCREEN_CTX + 0x2C, struct.pack("<I", SURF_REC))
    # Set active buffer index (+0x0E) = 1 (bufB) to verify *r1 writeback AND active buffer selection!
    uc.mem_write(SURF_REC, struct.pack("<IIHHHHII", 0, 0x097AA200, 1024, 768, 4096, 1, FB_A, FB_B))
    uc.mem_write(V85.DCACHE_CLEAN, struct.pack("<I", 0xE12FFF1E))

    vfs = V50S.StreamVirtualFS()
    vfs.install(uc)
    meta = {
        "acre_calls": 0, "dly_calls": 0, "stop_after_dly": 1, "card_present": 1,
        "dcache_arm_calls": 0, "helper_arm_calls": 0, "egl_wait_calls": 0,
    }

    def hook(u: Uc, addr: int, size: int, _ud) -> None:
        t_bit = (u.reg_read(UC_ARM_REG_CPSR) >> 5) & 1
        if addr == V85.DCACHE_CLEAN:
            assert t_bit == 0, f"ISA FAULT: DCACHE_CLEAN called in THUMB mode! LR={hex(u.reg_read(UC_ARM_REG_LR))}"
            meta["dcache_arm_calls"] += 1
            return
        if addr == V85.HELPER_VA:
            assert t_bit == 0, f"ISA FAULT: HELPER_VA called in THUMB mode!"
            meta["helper_arm_calls"] += 1
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == V85.EGL_WAIT_CLIENT:
            assert t_bit == 1
            meta["egl_wait_calls"] += 1
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr in (V85.LOCK13_ACQ, V85.LOCK13_REL, V85.VIS_REAP_VA, V85.VIS_REAPPLY,
                    V85.KEY_TARGET, V85.LUT_ORIG_RT):
            assert t_bit == 1
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == (V85.ACRE_TSK & ~1):
            assert t_bit == 1
            meta["acre_calls"] += 1
            ctsk = struct.unpack("<6I", u.mem_read(u.reg_read(UC_ARM_REG_R0), 24))
            tid = 77
            u.mem_write(V85.TASK_PTR_ARR + (tid - 1) * 4, struct.pack("<I", TCB_MOCK))
            u.mem_write(TCB_MOCK, struct.pack("<I", V85.THRD_MAGIC))
            u.mem_write(TCB_MOCK + 0xD8, struct.pack("<I", ctsk[2]))
            u.reg_write(UC_ARM_REG_R0, tid)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif addr == (V85.DLY_TSK & ~1):
            assert t_bit == 1
            meta["dly_calls"] += 1
            if meta["dly_calls"] > meta["stop_after_dly"]:
                u.emu_stop()
                return
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif addr == (V85.CARD_PRESENT_FN & ~1):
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
    uc.mem_write(V85.KEY_STATE, struct.pack("<I", key_bit))
    call(uc, V85.KEY_STUB_VA)
    uc.mem_write(V85.KEY_STATE, struct.pack("<I", 0))
    call(uc, V85.KEY_STUB_VA)


def main() -> None:
    r = subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
                        "g95-tools/g95_nova_v8_5_zh_build.py", "g95-tools/g95_nova_v8_5_zh_verify.py"],
                       cwd=BASE, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr

    audit_state_zero_overlap()

    blob = open(V85.OUT, "rb").read()
    magic, ver, sz, entry, load, crc_stored, _, _ = struct.unpack_from("<4sIIIIIII", blob, 0)
    assert magic == b"G95P" and ver == 0x00200001 and entry == 0x20 and sz == len(blob) == V85.PLUGIN_SIZE
    assert load + sz <= 0x847F0000
    z = bytearray(blob)
    struct.pack_into("<I", z, 0x14, 0)
    assert (zlib.crc32(z) & 0xFFFFFFFF) == crc_stored
    audit_binary_isa(blob)

    uc, vfs, meta = make_sim(blob)
    call(uc, V85.INST_VA)
    assert meta["acre_calls"] == 1 and meta["helper_arm_calls"] == 1 and meta["dcache_arm_calls"] == 9

    # 1. Real Long-Press MENU (50 scans, simulating KEY_TARGET refreshing bit 0x10 each scan) -> menu MUST open and STAY open!
    for _ in range(V85.HOLD_SCANS):
        uc.mem_write(V85.KEY_STATE, struct.pack("<I", 0x10))
        call(uc, V85.KEY_STUB_VA)
    flags = struct.unpack("<I", uc.mem_read(V85.STATE_VA + V2.S_FLAGS, 4))[0]
    assert (flags & 1) == 1, "Menu failed to open after 50 MENU hold scans!"
    uc.mem_write(V85.KEY_STATE, struct.pack("<I", 0))
    for _ in range(10):
        call(uc, V85.KEY_STUB_VA)
    flags = struct.unpack("<I", uc.mem_read(V85.STATE_VA + V2.S_FLAGS, 4))[0]
    assert (flags & 1) == 1, "Menu closed unexpectedly while idle!"

    # 2. Real FUNNEL_SITE Swap ABI Contract Test (r0 = garbage 0xDEADBEEF, r1 = &out_idx)!
    uc.mem_write(OUT_IDX_VA, struct.pack("<I", 0x99999999))
    egl_before = meta["egl_wait_calls"]
    ret = call(uc, V85.SWAP_VA, 0xDEADBEEF, OUT_IDX_VA)
    assert ret == 1, f"swap_v85 must return 1 when menu open, got {ret}"
    assert meta["egl_wait_calls"] == egl_before + 1, "swap_v85 MUST call EGL_WAIT_CLIENT when menu open!"
    assert struct.unpack("<I", uc.mem_read(OUT_IDX_VA, 4))[0] == 1, "swap_v85 MUST write active idx to *r1!"

    # 3. Closed-menu Rec Tally ABI test (r0 = garbage 0xDEADBEEF -> MUST use [SCREEN_CTX+0x2C]!)
    uc.mem_write(V85.STATE_VA + V2.S_FLAGS, struct.pack("<I", 0))
    uc.mem_write(V85.STATE_VA + V85.S_OVL_REC_B, bytes([1]))
    uc.mem_write(V85.REC_STATE_VA, struct.pack("<I", 5))
    dc_before = meta["dcache_arm_calls"]
    ret = call(uc, V85.SWAP_VA, 0xDEADBEEF, OUT_IDX_VA)
    assert ret == 0
    assert meta["dcache_arm_calls"] == dc_before + 1
    assert struct.unpack("<I", uc.mem_read(FB_B, 4))[0] == V85.COL_REC_RED
    uc.mem_write(V85.REC_STATE_VA, struct.pack("<I", 0))

    # 4. Open Gate 4:3 + AE Min Shutter + Page 5 Tools PNG (verify NOVA V8.5)
    uc.mem_write(V85.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    uc.mem_write(V85.STATE_VA + V2.S_PAGE, struct.pack("<I", 2))
    uc.mem_write(V85.STATE_VA + V2.S_ROW, struct.pack("<I", 2))
    press_key(uc, 0x02)
    assert uc.mem_read(V85.STATE_VA + V85.S_VID_MODE_B, 1)[0] == 1
    assert uc.mem_read(V85.STATE_VA + V85.S_TEST_STEP_B, 1)[0] == 0, "S_VID_MODE_B must NOT corrupt S_TEST_STEP_B!"
    assert struct.unpack("<H", uc.mem_read(V85.VID_QID_SITE, 2))[0] == V85.VID_QID_OG43

    uc.mem_write(V85.STATE_VA + V2.S_PAGE, struct.pack("<I", 5))
    uc.mem_write(V85.STATE_VA + V2.S_ROW, struct.pack("<I", 4))
    call(uc, V85.REDRAW_VA, 1)
    V70S.write_png(os.path.join(V85.OUT_DIR, "preview_tools_v85.png"),
                   bytes(uc.mem_read(FB_B, V85.VIEW_H * 4096)), V85.VIEW_W, V85.VIEW_H, 4096)

    print(f"NOVA v8.5 ZH VERIFY ALL PASS (lint + zero-overlap STATE_VA + static ISA audit + "
          f"FUNNEL swap ABI + {meta['dcache_arm_calls']} ARM DCACHE_CLEAN + 1 PNG)")


if __name__ == "__main__":
    main()
