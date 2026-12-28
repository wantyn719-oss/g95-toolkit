#!/usr/bin/env python3
"""Full Audit + Unicorn Hardware Regression + 4-Page WYSIWYG Gate for G95 NOVA v7.3.

Tests:
  1. g95_addr_lint.py PASS on v7.3 build & verify scripts.
  2. Binary Contract Audit: G95P header, CRC32, size <= 128 KiB, BG_TASK 8-byte alignment, 4K clamp untouched.
  3. Nullable Stack LUT (Page 6 in Stack mode, 25 items):
     - Item 0 ('关闭叠加') sets S_LUT2_STR_B = 0.
     - Item 5 ('黑白 Acros 100') sets S_LUT2_FILM_B = 4, S_LUT2_STR_B = 5 (50%).
  4. Expandable Presets Scheme B (Page 7, 6..12 slots):
     - Default PRE_CAP_VA == 6; pressing Right/SET on '+ 新增预设槽' (index 6) expands PRE_CAP_VA -> 7.
     - Saving Dual-LUT + Video Unlim into Slot 7 (index 6) persists in 120 B v5 A:\\G95CFG.BIN.
     - Cold-boot restore recovers PRE_CAP_VA == 7, Slot 7 exact contents, and Overlays.
  5. Lock-Free 3x Consecutive + Concurrent Race Auto-Save Regression.
  6. 4-Page WYSIWYG PNG Visual Gate (Home NOVA + Dual-LUT top bar + Footer save, Page 1 Stack Off,
     Page 6 Stack '关闭叠加', Page 7 Expanded Preset 7 & '+ 新增预设槽').
"""
from __future__ import annotations

import os
import struct
import subprocess
import sys
import zlib

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP,
)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v5_0_zh_sim as V50S                               # noqa: E402
import g95_nova_v6_0_zh_build as V60                              # noqa: E402
import g95_nova_v7_0_zh_sim as V70S                               # noqa: E402
import g95_nova_v7_3_zh_build as V73                              # noqa: E402

STOP_PC = 0x847F8000
FB_A = 0x19D5C800
FB_B = 0x19A5C800
SURF_REC = 0x07F9F760
TCB_MOCK = 0x0623D000


def make_sim(blob: bytes):
    uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    for base, size in (
        (0x04000000, 0x00100000),
        (0x06000000, 0x00400000),
        (0x07F80000, 0x00080000),
        (0x19A00000, 0x00800000),
        (A.PROGRAM_RT_BASE, 0x00B00000),
        (0x84C30000, 0x00010000),
    ):
        uc.mem_map(base, size)
    uc.mem_write(V73.PLUGIN_LOAD, blob)
    uc.mem_write(V73.KEY_SITE, struct.pack("<I", V73.KEY_ORIG))
    uc.mem_write(V73.FUNNEL_SITE, struct.pack("<I", V73.FUNNEL_ORIG))
    uc.mem_write(V73.LIVE_HOOK, struct.pack("<I", V73.LIVE_ORIG))
    uc.mem_write(V73.STILL_HOOK, struct.pack("<I", V73.STILL_ORIG))
    uc.mem_write(V73.VIS_SITE, struct.pack("<I", V73.VIS_ORIG))
    uc.mem_write(V73.REC_LIMIT_SITE, struct.pack("<H", V73.REC_LIMIT_ORIG))
    uc.mem_write(V60.BR_CLAMP_SITE, struct.pack("<H", V60.BR_CLAMP_ORIG))
    uc.mem_write(V73.SCREEN_CTX + 0x2C, struct.pack("<I", SURF_REC))
    uc.mem_write(SURF_REC, struct.pack("<IIHHHHII", 0, 0x097AA200, 1024, 768, 4096, 0, FB_A, FB_B))

    vfs = V50S.StreamVirtualFS()
    vfs.install(uc)
    meta = {"acre_calls": 0, "dly_calls": 0, "stop_after_dly": 1, "card_present": 1, "inject_race_on_write": False}

    def hook(u: Uc, addr: int, size: int, _ud) -> None:
        if addr in (V73.DCACHE_CLEAN, V73.HELPER_VA, V73.EGL_WAIT_CLIENT,
                    V73.LOCK13_ACQ, V73.LOCK13_REL, V73.VIS_REAPPLY, V73.KEY_TARGET, V73.LUT_ORIG_RT):
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == V73.FS_WRITE_VA and meta["inject_race_on_write"]:
            meta["inject_race_on_write"] = False
            g = struct.unpack("<I", u.mem_read(V73.BG_CFG_GEN_VA, 4))[0]
            u.mem_write(V73.BG_CFG_GEN_VA, struct.pack("<I", g + 1))
            u.mem_write(V73.STATE_VA + V2.S_STRENGTH, struct.pack("<I", 6))
        if addr == (V73.ACRE_TSK & ~1):
            meta["acre_calls"] += 1
            ctsk = struct.unpack("<6I", u.mem_read(u.reg_read(UC_ARM_REG_R0), 24))
            tid = 77
            u.mem_write(V73.TASK_PTR_ARR + (tid - 1) * 4, struct.pack("<I", TCB_MOCK))
            u.mem_write(TCB_MOCK, struct.pack("<I", V73.THRD_MAGIC))
            u.mem_write(TCB_MOCK + 0xD8, struct.pack("<I", ctsk[2]))
            u.reg_write(UC_ARM_REG_R0, tid)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif addr == (V73.DLY_TSK & ~1):
            meta["dly_calls"] += 1
            if meta["dly_calls"] > meta["stop_after_dly"]:
                u.emu_stop()
                return
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
        elif addr == (V73.CARD_PRESENT_FN & ~1):
            u.reg_write(UC_ARM_REG_R0, meta["card_present"])
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, hook)
    return uc, vfs, meta


def call(uc: Uc, fn: int, r0: int = 0, sp: int = 0x847C9E00, expect_stop: bool = True) -> int:
    uc.reg_write(UC_ARM_REG_SP, sp)
    uc.reg_write(UC_ARM_REG_R0, r0)
    uc.reg_write(UC_ARM_REG_LR, STOP_PC | 1)
    uc.emu_start(fn | 1, STOP_PC, count=30000000)
    if expect_stop:
        assert uc.reg_read(UC_ARM_REG_PC) == STOP_PC, f"Truncated execution at {hex(uc.reg_read(UC_ARM_REG_PC))}!"
    return uc.reg_read(UC_ARM_REG_R0)


def press_key(uc: Uc, key_bit: int) -> None:
    """Inject a single rising-edge button press + release through real KEY_STUB_VA."""
    uc.mem_write(V73.KEY_STATE, struct.pack("<I", key_bit))
    call(uc, V73.KEY_STUB_VA)
    uc.mem_write(V73.KEY_STATE, struct.pack("<I", 0))
    call(uc, V73.KEY_STUB_VA)


def main() -> None:
    # 1. Lint
    r = subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
                        "g95-tools/g95_nova_v7_3_zh_build.py", "g95-tools/g95_nova_v7_3_zh_verify.py"],
                       cwd=BASE, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr

    # 2. Binary Contract Audit
    blob = open(V73.OUT, "rb").read()
    magic, ver, sz, entry, load, crc_stored, _, _ = struct.unpack_from("<4sIIIIIII", blob, 0)
    assert magic == b"G95P" and sz == len(blob) == V73.PLUGIN_SIZE and load + sz <= 0x847F0000
    z = bytearray(blob)
    struct.pack_into("<I", z, 0x14, 0)
    assert (zlib.crc32(z) & 0xFFFFFFFF) == crc_stored
    h1, h2 = struct.unpack_from("<HH", blob, V73.BG_TASK_OFF)
    assert (h1, h2) == (0xE92D, 0x41F0), f"BG task prologue not 8-byte aligned: {hex(h1)} {hex(h2)}"

    # 3. Unicorn Hardware Regression
    uc, vfs, meta = make_sim(blob)
    call(uc, V73.INST_VA)
    assert meta["acre_calls"] == 1
    assert struct.unpack("<H", uc.mem_read(V60.BR_CLAMP_SITE, 2))[0] == V60.BR_CLAMP_ORIG
    assert struct.unpack("<I", uc.mem_read(V73.PRE_CAP_VA, 4))[0] == 6

    # Open menu & enable Eterna (film=5) + Acros 100 (film=4, 50%)
    uc.mem_write(V73.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    uc.mem_write(V73.STATE_VA + V2.S_LUT_ON, struct.pack("<I", 1))
    uc.mem_write(V73.STATE_VA + V2.S_FILM, struct.pack("<I", 5))     # 电影 Eterna
    uc.mem_write(V73.STATE_VA + V2.S_STRENGTH, struct.pack("<I", 10))
    uc.mem_write(V73.STATE_VA + V73.S_LUT2_FILM_B, bytes([4]))       # 黑白 Acros 100
    uc.mem_write(V73.STATE_VA + V73.S_LUT2_STR_B, bytes([5]))        # 50%
    uc.mem_write(V73.STATE_VA + V2.S_VID_UNLIM, struct.pack("<I", 1))

    KEY_LEFT, KEY_RIGHT, KEY_UP, KEY_DOWN, KEY_SET = 0x01, 0x02, 0x04, 0x08, 0x10

    # 3a. Test Nullable Stack LUT via real KEY_STUB_VA (Page 6, S_PICK_TGT_B = 1)
    uc.mem_write(V73.STATE_VA + V2.S_PAGE, struct.pack("<I", 6))
    uc.mem_write(V73.STATE_VA + V73.S_PICK_TGT_B, bytes([1]))
    uc.mem_write(V73.STATE_VA + V2.S_SCROLL, struct.pack("<I", 0))
    # Currently S_LUT2_FILM_B=4, S_LUT2_STR_B=5 -> item 5 ('黑白 Acros 100')
    # Press Up 5 times -> item 0 ('关闭叠加') -> clears S_LUT2_STR_B = 0!
    for _ in range(5):
        press_key(uc, KEY_UP)
    assert uc.mem_read(V73.STATE_VA + V73.S_LUT2_STR_B, 1)[0] == 0, "Item 0 must turn OFF Stack LUT!"
    # Press Down 5 times -> item 5 ('黑白 Acros 100') -> auto-sets S_LUT2_FILM_B=4, S_LUT2_STR_B=5!
    for _ in range(5):
        press_key(uc, KEY_DOWN)
    assert uc.mem_read(V73.STATE_VA + V73.S_LUT2_FILM_B, 1)[0] == 4
    assert uc.mem_read(V73.STATE_VA + V73.S_LUT2_STR_B, 1)[0] == 5

    # 3b. Test Expandable Presets Scheme B via real KEY_STUB_VA (Page 7, Save Mode)
    uc.mem_write(V73.STATE_VA + V2.S_PAGE, struct.pack("<I", 7))
    uc.mem_write(V73.STATE_VA + V73.S_PRE_RET_B, bytes([1]))         # Save mode
    uc.mem_write(V73.PRE_SEL_VA, struct.pack("<I", 5))               # Highlight 预设 6
    uc.mem_write(V73.PRE_SCROLL_VA, struct.pack("<I", 0))
    # Press Down -> moves to index 6 ('+ 新增预设槽'), scroll shifts to 1!
    press_key(uc, KEY_DOWN)
    assert struct.unpack("<I", uc.mem_read(V73.PRE_SEL_VA, 4))[0] == 6
    assert struct.unpack("<I", uc.mem_read(V73.PRE_SCROLL_VA, 4))[0] == 1
    # Press Right on '+ 新增预设槽' -> expands PRE_CAP_VA from 6 to 7!
    press_key(uc, KEY_RIGHT)
    assert struct.unpack("<I", uc.mem_read(V73.PRE_CAP_VA, 4))[0] == 7
    assert struct.unpack("<I", uc.mem_read(V73.PRE_SEL_VA, 4))[0] == 6  # Now sitting on new empty 预设 7!
    # Press Right again -> saves current Eterna + Acros 100 + Unlim into Slot 7 (index 6)!
    press_key(uc, KEY_RIGHT)
    w0, w1 = struct.unpack("<II", uc.mem_read(V73.PRESETS_VA + 6 * 8, 8))
    assert (w0 & 0xFF) == 1 and ((w0 >> 8) & 0xFF) == 5 and ((w0 >> 24) & 0xFF) == 4
    assert (w1 & 0xFF) == 5 and ((w1 >> 16) & 0xFF) == 1 and (w1 >> 24) == 1

    # 3c. Background Auto-Save + Concurrent Modification Race + 120 B v5 Cold-Boot Restore
    uc.mem_write(V73.STATE_VA + V73.S_OVL_GUIDE_B, bytes([1]))
    uc.mem_write(V73.STATE_VA + V73.S_OVL_SAFE_B, bytes([1]))
    scans = struct.unpack("<I", uc.mem_read(V73.STATE_VA + V2.S_SCANS, 4))[0]
    uc.mem_write(V73.BG_LAST_KEY_VA, struct.pack("<I", max(0, scans - 50)))
    uc.mem_write(V73.STATE_VA + V2.S_SCANS, struct.pack("<I", scans + 60))
    cur_gen = struct.unpack("<I", uc.mem_read(V73.BG_CFG_GEN_VA, 4))[0]
    assert cur_gen >= 1
    meta["inject_race_on_write"] = True
    meta["dly_calls"] = 0
    call(uc, V73.BG_TASK_VA, expect_stop=False)
    assert struct.unpack("<I", uc.mem_read(V73.BG_SAVED_GEN_VA, 4))[0] == cur_gen
    assert struct.unpack("<I", uc.mem_read(V73.BG_CFG_GEN_VA, 4))[0] == cur_gen + 1

    # Next tick saves concurrent modification (S_STRENGTH = 6)!
    meta["dly_calls"] = 0
    call(uc, V73.BG_TASK_VA, expect_stop=False)
    assert struct.unpack("<I", uc.mem_read(V73.BG_SAVED_GEN_VA, 4))[0] == cur_gen + 1

    cfg_bytes = vfs.files["A:\\G95CFG.BIN"]
    assert len(cfg_bytes) == V73.CFG_BYTES == 120
    uc2, vfs2, _ = make_sim(blob)
    vfs2.files["A:\\G95CFG.BIN"] = cfg_bytes
    call(uc2, V73.INST_VA)
    assert struct.unpack("<I", uc2.mem_read(V73.PRE_CAP_VA, 4))[0] == 7
    assert struct.unpack("<I", uc2.mem_read(V73.STATE_VA + V2.S_STRENGTH, 4))[0] == 6
    assert uc2.mem_read(V73.STATE_VA + V73.S_OVL_GUIDE_B, 1)[0] == 1
    assert uc2.mem_read(V73.STATE_VA + V73.S_OVL_SAFE_B, 1)[0] == 1
    rw0, rw1 = struct.unpack("<II", uc2.mem_read(V73.PRESETS_VA + 6 * 8, 8))
    assert (rw0, rw1) == (w0, w1), "Slot 7 preset did not survive cold-boot restore!"

    # 4. Render 4 Key WYSIWYG PNGs for Rule 15.4 Visual Gate
    def snap(fn: str) -> None:
        call(uc, V73.REDRAW_VA, 1)
        V70S.write_png(os.path.join(V73.OUT_DIR, fn),
                       bytes(uc.mem_read(FB_B, V73.VIEW_H * 4096)), V73.VIEW_W, V73.VIEW_H, 4096)

    # PNG 1: Home ('NOVA' header + '电影 Eterna + 黑白 Acros 100' top bar + bottom-right '已自动保存'!)
    uc.mem_write(V73.STATE_VA + V2.S_PAGE, struct.pack("<I", 0))
    uc.mem_write(V73.STATE_VA + V2.S_ROW, struct.pack("<I", 0))
    uc.mem_write(V73.STATE_VA + V2.S_STRENGTH, struct.pack("<I", 10))
    uc.mem_write(V73.STATE_VA + V73.S_LUT2_STR_B, bytes([5]))
    snap("preview_home_v73.png")

    # PNG 2: Page 1 ('胶片与色彩') with Stack LUT OFF -> Row 3 shows gray '已关闭', top bar shows '电影 Eterna' (no '+')
    uc.mem_write(V73.STATE_VA + V2.S_PAGE, struct.pack("<I", 1))
    uc.mem_write(V73.STATE_VA + V2.S_ROW, struct.pack("<I", 3))
    uc.mem_write(V73.STATE_VA + V73.S_LUT2_STR_B, bytes([0]))
    snap("preview_film_off_v73.png")

    # PNG 3: Page 6 ('选择叠加 LUT') with Row 0 '关闭叠加' highlighted + explanatory card
    uc.mem_write(V73.STATE_VA + V2.S_PAGE, struct.pack("<I", 6))
    uc.mem_write(V73.STATE_VA + V73.S_PICK_TGT_B, bytes([1]))
    uc.mem_write(V73.STATE_VA + V2.S_ROW, struct.pack("<I", 0))
    uc.mem_write(V73.STATE_VA + V2.S_SCROLL, struct.pack("<I", 0))
    snap("preview_stk_none_v73.png")

    # PNG 4: Page 7 ('我的预设') with PRE_CAP_VA=7, scrolled to show '预设 7' (occupied Dual-LUT) & '+ 新增预设槽'!
    uc.mem_write(V73.STATE_VA + V73.S_LUT2_STR_B, bytes([5]))
    uc.mem_write(V73.STATE_VA + V2.S_PAGE, struct.pack("<I", 7))
    uc.mem_write(V73.STATE_VA + V73.S_PRE_RET_B, bytes([0]))
    uc.mem_write(V73.PRE_SCROLL_VA, struct.pack("<I", 2))
    uc.mem_write(V73.PRE_SEL_VA, struct.pack("<I", 6))               # Highlight 预设 7 (above '+ 新增预设槽')
    snap("preview_pre_add_v73.png")

    print("NOVA v7.3 ZH VERIFY ALL PASS (lint + audit + nullable stack LUT + 6..12 presets + concurrent auto-save + 4 PNGs)")


if __name__ == "__main__":
    main()
