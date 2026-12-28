#!/usr/bin/env python3
"""Full Shift-Left Audit + Full-Function Real-Firmware Unicorn Gate + WYSIWYG PNG Gate for NOVA v11.1-zh.

Adds the full-function 0x041B5002..0x041B51D2 Unicorn gate that would have caught the v11.0 `sl`
overwrite bug before hardware, plus telemetry verification (S_FW4K_HITS_B / S_FW4K_LAST_LVM).
"""
from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
import zlib

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
    UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP,
)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v11_0_zh_verify as VER110                         # noqa: E402
import g95_nova_v11_1_zh_build as V111                            # noqa: E402


def run_full_041b5002_gate(blob: bytes, prog: bytes) -> None:
    """Execute the ENTIRE real 03_program.bin 0x041B5002..0x041B51D2 function (incl. 0x041B50F6
    overwriting sl=0!) with the ACTUAL assembled fw4k_hook_v111 bytes from G95LDR.BIN!"""
    HOOK_CM = V111.FW4K_HOOK_VA - 0x80000000
    STATE_CM = V111.STATE_VA - 0x80000000
    SITE_CM = V111.FW4K_SITE - 0x80000000

    # Extract actual hook bytes from G95LDR.BIN and verify the installer-installed BL target!
    uc0, _, _ = VER110.make_sim(blob, prog, hwfs=True)
    VER110.run_fn(uc0, V111.INST_VA)
    fw0, fw1 = struct.unpack("<II", uc0.mem_read(V111.FW4K_SITE, 8))
    assert VER110.decode_thumb_bl(V111.FW4K_SITE, fw0) == V111.FW4K_HOOK_VA and fw1 == V111.FW4K_NOPW

    u = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    u.mem_map(0x03E00000, 0x01000000)                             # common 03_program + bridge
    u.mem_map(0x05E00000, 0x00800000)                             # .data + .bss + stack
    u.mem_map(0x847C0000, 0x00030000)                             # runtime STATE_VA + plugin VA (read by fw4k_hook_v111!)
    u.mem_write(A.PROGRAM_RT_BASE - 0x80000000, prog)
    u.mem_write(0x05EB0000, prog[0x8F792C:0x8F792C + 0x2A58C])
    # Place exact G95LDR.BIN hook bytes at common address (same relative BL offset as runtime!)
    u.mem_write(HOOK_CM, blob[V111.FW4K_HOOK_OFF:V111.FW4K_HOOK_OFF + V111.FW4K_HOOK_MAX])
    u.mem_write(SITE_CM, struct.pack("<II", fw0, fw1))

    stub_zero = {
        0x0434583a - 0x180000, 0x0434581e - 0x180000, 0x04303b38 - 0x180000,
        0x04304442 - 0x180000, 0x043042a8 - 0x180000, 0x04303dd6 - 0x180000,
        0x0434573c - 0x180000, 0x04345714 - 0x180000, 0x04303c1e - 0x180000,
        0x041e4b92 - 0x180000,
    }

    def h_stub(uc, addr, sz, ud):
        uc.reg_write(UC_ARM_REG_R0, 0)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    for fn in stub_zero:
        u.hook_add(UC_HOOK_CODE, h_stub, begin=fn, end=fn + 1)

    READOUT_S = 0x05F10000
    OUT_WH = 0x05F10100
    u.mem_write(V111.STATE_VA + V2.S_MAGIC, struct.pack("<I", V111.STATE_MAGIC))
    u.mem_write(V111.STATE_VA + V111.S_VID_MODE_B, b"\x00")
    u.mem_write(V111.STATE_VA + V111.S_FW4K_HITS_B, b"\x00\x00")

    exp_hits = 0
    for lvm_id, fw_mode, vid_mode, exp_wh, will_hit in (
        (37, 0, 0, (4128, 2322), False),
        (36, 3, 0, (4128, 2322), False),                          # 4K 30p LVM 36 untouched!
        (33, 0, 0, (4128, 2322), False),
        (33, 3, 1, (4128, 2322), False),                          # mutual exclusion with 4:3
        (33, 1, 0, (4608, 2592), True),                           # 1.12X 4608!
        (33, 2, 0, (4800, 2700), True),                           # 1.08X 4800!
        (33, 3, 0, (5184, 2920), True),                           # 1.00X 5184!
    ):
        u.mem_write(READOUT_S, b"\x00" * 0x40)
        u.mem_write(READOUT_S + 0x24, struct.pack("<I", lvm_id))
        u.mem_write(READOUT_S + 0x30, struct.pack("<I", 0x05ECE680))
        u.mem_write(V111.STATE_VA + V111.S_FW4K_B, bytes([fw_mode]))
        u.mem_write(V111.STATE_VA + V111.S_VID_MODE_B, bytes([vid_mode]))
        u.mem_write(OUT_WH, b"\x00" * 8)
        u.reg_write(UC_ARM_REG_SP, 0x05F80000)
        u.reg_write(UC_ARM_REG_R0, READOUT_S)
        u.reg_write(UC_ARM_REG_R1, 0)
        u.reg_write(UC_ARM_REG_R2, 0)                             # r5 != 6
        u.reg_write(UC_ARM_REG_R3, OUT_WH)
        u.reg_write(UC_ARM_REG_LR, 0x05FF0001)
        u.emu_start((0x041B5002 - 0x180000) | 1, 0x05FF0000, count=50000)
        got = struct.unpack("<II", u.mem_read(OUT_WH, 8))
        assert got == exp_wh, f"FULL 0x041B5002(lvm={lvm_id}, fw={fw_mode}, vm={vid_mode}): got {got}, want {exp_wh}"
        if will_hit:
            exp_hits += 1
        assert u.mem_read(V111.STATE_VA + V111.S_FW4K_LAST_LVM, 1)[0] == lvm_id
        assert u.mem_read(V111.STATE_VA + V111.S_FW4K_HITS_B, 1)[0] == exp_hits
    print(f"[PASS] Gate V11.1-FULL: Entire real 0x041B5002..0x041B51D2 (post-sl=0 overwrite!) -> 4608/4800/5184 + telemetry hits={exp_hits} PASS")


def main() -> None:
    print("=== G95 NOVA v11.1-zh FULL SHIFT-LEFT & WYSIWYG VERIFICATION GATE ===")
    V111._sync_vas()
    # Bind VER110 to V111 cleanly so all 15+ regression gates + 10 PNGs run against v11.1!
    VER110.V11 = V111
    VER110.SCRATCH_DIR = V111.OUT_DIR
    VER110.sync_font_consts()
    VER110.FONT_FILE = open(V111.OUT_FONT, "rb").read()
    blob = open(V111.OUT, "rb").read()
    prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()

    # Lint v11.1 scripts
    subprocess.run([
        sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
        os.path.join(BASE, "g95-tools/g95_nova_v11_1_zh_build.py"),
        os.path.join(BASE, "g95-tools/g95_nova_v11_1_zh_verify.py"),
    ], check=True)
    subprocess.run([
        sys.executable, os.path.join(BASE, "g95-tools/g95_tag_lint.py"),
        os.path.join(BASE, "g95-tools/g95_nova_v11_1_zh_build.py"),
    ], check=True)

    # Header/CRC + Binary ISA + Font
    assert len(blob) == V111.PLUGIN_SIZE <= 0x20000 and blob[:4] == b"G95P"
    tmp = bytearray(blob)
    tmp[0x14:0x18] = b"\x00\x00\x00\x00"
    assert struct.unpack_from("<I", blob, 0x14)[0] == (zlib.crc32(tmp) & 0xFFFFFFFF)
    n_ins = VER110.audit_binary_isa(blob)
    assert V111.STATE_MAGIC == int.from_bytes(b"N111", "little")
    print(f"[PASS] Gate 1: Lint + Header/CRC + ISA ({n_ins} insns, 0 DIV) + Font ({V111.FONT_NGLYPHS} slots)")

    # CRITICAL NEW GATE: Full-function real 0x041B5002..0x041B51D2 execution!
    run_full_041b5002_gate(blob, prog)

    # Full Installer + HwFS + 8-hook teardown + Mode-4 real consumers + FHD + 3:2 + Mutual Exclusion + Reset + PNGs
    uc, vfs, meta = VER110.make_sim(blob, prog, hwfs=True)
    VER110.run_fn(uc, V111.INST_VA)
    assert bytes(uc.mem_read(V111.FONT_VA, V111.FONT_BYTES)) == VER110.FONT_FILE[V111.FONT_HDR_BYTES:]
    assert struct.unpack("<I", uc.mem_read(V111.STATE_VA + V2.S_MAGIC, 4))[0] == V111.STATE_MAGIC
    # Mode-4 atomic enable + REAL 03_program.bin sensor consumers + restore
    uc.mem_write(V111.STATE_VA + V111.S_VID_MODE_B, b"\x00")
    uc.mem_write(V111.STATE_VA + V111.S_FW4K_B, b"\x01")
    VER110.run_fn(uc, V111.VID_APPLY_VA)
    VER110.run_real_program_consumers(prog, uc)
    uc.mem_write(V111.STATE_VA + V111.S_FW4K_B, b"\x00")
    VER110.run_fn(uc, V111.VID_APPLY_VA)
    assert struct.unpack("<I", uc.mem_read(V111.TBL1_ROW1_LVM_VA, 4))[0] == 37
    # Key-driven Page 2 + Reset + WYSIWYG PNGs (Video + About V11.1 + Peek)
    uc.mem_write(V111.STATE_VA + V2.S_SW30, struct.pack("<I", 0x100 & V111.SW30_MASK))
    uc.mem_write(V111.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    uc.mem_write(V111.STATE_VA + V2.S_PAGE, struct.pack("<I", 2))
    uc.mem_write(V111.STATE_VA + V2.S_ROW, struct.pack("<I", 0))
    VER110.press_key(uc, meta, 0x02)
    VER110.press_key(uc, meta, 0x02)
    VER110.run_fn(uc, V111.REDRAW_VA, r0=1)
    VER110.save_fb_png(bytes(uc.mem_read(VER110.FB_A, 480 * 4096)), os.path.join(V111.OUT_DIR, "wysiwyg_v111_video_fhd.png"))
    uc.mem_write(V111.STATE_VA + V2.S_ROW, struct.pack("<I", 3))
    VER110.press_key(uc, meta, 0x02)
    VER110.press_key(uc, meta, 0x02)
    VER110.press_key(uc, meta, 0x02)
    assert uc.mem_read(V111.STATE_VA + V111.S_FW4K_B, 1)[0] == 3
    assert struct.unpack("<I", uc.mem_read(V111.TBL1_ROW1_LVM_VA, 4))[0] == 33
    VER110.run_fn(uc, V111.REDRAW_VA, r0=1)
    VER110.save_fb_png(bytes(uc.mem_read(VER110.FB_A, 480 * 4096)), os.path.join(V111.OUT_DIR, "wysiwyg_v111_video_fw4k.png"))
    uc.mem_write(V111.STATE_VA + V2.S_PAGE, struct.pack("<I", 5))
    uc.mem_write(V111.STATE_VA + V2.S_ROW, struct.pack("<I", 4))
    VER110.run_fn(uc, V111.REDRAW_VA, r0=1)
    VER110.save_fb_png(bytes(uc.mem_read(VER110.FB_A, 480 * 4096)), os.path.join(V111.OUT_DIR, "wysiwyg_v111_about.png"))
    # Reset All clears S_FW4K_B & restores stock LVM 37
    uc.mem_write(V111.STATE_VA + V2.S_ROW, struct.pack("<I", 2))
    VER110.press_key(uc, meta, 0x10)
    assert uc.mem_read(V111.STATE_VA + V111.S_FW4K_B, 1)[0] == 0
    assert struct.unpack("<I", uc.mem_read(V111.TBL1_ROW1_LVM_VA, 4))[0] == 37
    print("[PASS] Gate V11.1-REG: HwFS Installer + Mode-4 real consumers + Mutual Exclusion + Reset All + 3 WYSIWYG PNGs")
    print("\n=== ALL SHIFT-LEFT GATES PASS FOR G95 NOVA v11.1-zh ===")


if __name__ == "__main__":
    main()
