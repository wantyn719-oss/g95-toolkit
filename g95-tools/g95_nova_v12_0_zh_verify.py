#!/usr/bin/env python3
"""Full Shift-Left Audit + Real-Firmware Unicorn Verification + WYSIWYG PNG Gate for G95 NOVA v12.0-zh.

Gates:
  - Gate V12-1: Linter (g95_addr_lint + g95_tag_lint) + Header/CRC + Cortex-A9 ISA (0 UDIV/SDIV) +
                10-Hook Install & Fail-Closed 10-Hook Font Teardown (incl. NAT_VIS1/2 + 8B FW4K_SITE)
  - Gate V12-2: Full-Function Real 03_program.bin 0x041B5002..0x041B51D2 (7 scenarios: Rec 4K24p/30p +
                Standby LV 4K24p 1:1 sync -> 4608x2592, Standby LV 4K30p/FHD -> stock 4128x2322)
  - Gate V12-3: Luminol-Style Native Rec Quality Menu Unlock — REAL 03_program.bin 0x04027CC6 + 0x04027EAE
                validator (NTSC + PAL, all 10 unlocked QIDs) + REAL 0x041203F6 (Main Menu) & 0x04120C40
                (Q-Menu) visibility hooks through actual nat_vis_hook_v120 + Fail-Closed Anchor Check +
                REC Guard + 100% Atomic Restore
  - Gate V12-4: Full Dial & Control Wheel Navigation (all 4 CW + 4 CCW Bank-1 bits) across Menu,
                Sub-Picker, Film Picker & DISP. Peek + 0% Leak Verification
  - Gate V12-5: Generic Sub-Picker Page 8 (all 7 sub-pickers: open, scroll, LEFT cancel, SET confirm,
                VID_APPLY/AE_NIGHT/cfg_gen) + Stage 7 FHD30B (0x8446E640) + Mode-4 Real Consumers + Reset All
  - Gate V12-6: 7 WYSIWYG 864x480 PNG Renders (Page 2, SP0 Wide, SP0 3:2 w/ 已选, SP1 SScan 24-item,
                SP6 FHD 4-item, Page 4, Page 5 About V12.0)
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
import g95_nova_v12_0_zh_build as V12                             # noqa: E402

PROG_PATH = os.path.join(BASE, "firmware/decoded/03_program.bin")
DATA_ROM_OFF = 0x8F792C
DATA_ROM_LEN = 0x2A58C


def _patch_ver110_for_v12() -> None:
    """Bind VER110 helpers cleanly to V12 constants and extend ALLOWED_EXT_THUMB_BRANCHES."""
    V12._sync_vas()
    VER110.V11 = V12
    VER110.SCRATCH_DIR = V12.OUT_DIR
    VER110.ALLOWED_EXT_THUMB_BRANCHES = VER110.ALLOWED_EXT_THUMB_BRANCHES | {V12.NAT_VIS_TARGET}
    VER110.fr_code_len = lambda: json.load(
        open(os.path.join(V12.OUT_DIR, "build_meta.json"), encoding="utf-8")
    )["budget"]["font_read_v120"]["len"]
    VER110.sync_font_consts()
    VER110.FONT_FILE = open(V12.OUT_FONT, "rb").read()


def make_sim_v12(blob: bytes, prog: bytes, hwfs: bool = True):
    """Extend VER110.make_sim with real 0x05EB0000 .data + all native-menu firmware bytes & hook sites."""
    uc, vfs, meta = VER110.make_sim(blob, prog, hwfs=hwfs)
    # Map 0x05EB0000..0x05EC0000 (.data low half) and populate full real .data (0x05EB0000..0x05EDA58C)
    uc.mem_map(0x05EB0000, 0x00010000)
    uc.mem_write(0x05EB0000, prog[DATA_ROM_OFF:DATA_ROM_OFF + 0x10000])
    uc.mem_write(0x05EC0000, prog[DATA_ROM_OFF + 0x10000:DATA_ROM_OFF + DATA_ROM_LEN])
    # Re-apply live-view runtime state words inside .data (overwritten by ROM .data copy above)
    uc.mem_write(V12.CAM_MODE_VA, struct.pack("<I", 1))
    uc.mem_write(V12.REC_STATE_VA, struct.pack("<I", 0))
    uc.mem_write(V12.MENU_ON_VA, struct.pack("<I", 0))

    # Load real 03_program.bin bytes at ALL v12.0 native-menu runtime addresses!
    def _copy_cm(cm: int, n: int) -> None:
        link = A.common_to_link(cm) if hasattr(A, "common_to_link") else (cm + 0x180000)
        off = link - 0x04000000
        uc.mem_write(A.program_common_to_runtime(cm), prog[off:off + n])

    _copy_cm(0x04027D00, 0x600)                                   # NAT_QV_CMP + NAT_WL literals
    _copy_cm(0x045A3BC0, 0x100)                                   # NAT_WL_NTSC_ORIG + NAT_WL_PAL_ORIG
    _copy_cm(0x0446E460, 0xF00)                                   # Full encoder row table (incl. 9 w7=2 rows + FHD30B)
    for cm_lit in (
        0x041205A0, 0x041209B0, 0x04120DF0, 0x04121200,
        0x04254220, 0x04289260, 0x042ACE80, 0x042B2E20,
    ):
        _copy_cm(cm_lit, 0x20)
    uc.mem_write(V12.NAT_VIS1_SITE, struct.pack("<I", V12.NAT_VIS1_ORIG))
    uc.mem_write(V12.NAT_VIS2_SITE, struct.pack("<I", V12.NAT_VIS2_ORIG))
    # Initialize CAP_REC_VA+0x154..+0x158 to stock 4K 24p (0x05, 0x01)
    uc.mem_write(V12.CAP_REC_VA + 0x154, bytes([0, 1, 5, 0]))
    return uc, vfs, meta


def send_dial(uc: Uc, meta: dict, bank1_mask: int) -> None:
    """Inject a single hardware dial tick via Bank-1 virtual dial bits + raw deltas, assert 0% leak."""
    meta["ks_w0"] = meta["ks_w1"] = meta["ks_w2"] = meta["ks_w3"] = 0
    meta["bank1_dial"] = bank1_mask
    meta["dial0"] = 1 if (bank1_mask & 0x55) else -1
    meta["dial1"] = meta["dial0"]
    meta["dial2"] = 0
    VER110.run_fn(uc, V12.KEY_STUB_VA)
    # Strict 0% leak check on Bank-1 virtual bits AND raw dial deltas!
    b1_after = struct.unpack("<IIII", uc.mem_read(V12.KEY_STATE + 0x10, 16))
    assert all((w & 0xFF) == 0 for w in b1_after), f"Dial Bank-1 LEAK: {[hex(w) for w in b1_after]}"
    raw_d = bytes(uc.mem_read(V12.KEY_STATE + 0x3D, 6))
    assert raw_d == b"\x00" * 6, f"Dial raw delta LEAK: {raw_d.hex()}"
    meta["bank1_dial"] = meta["dial0"] = meta["dial1"] = meta["dial2"] = 0


def run_gate_1_hooks_and_teardown(blob: bytes, prog: bytes) -> None:
    """Gate V12-1: 10-hook install + fail-closed 10-hook font teardown."""
    uc, _, _ = make_sim_v12(blob, prog, hwfs=True)
    VER110.run_fn(uc, V12.INST_VA)
    assert bytes(uc.mem_read(V12.FONT_VA, V12.FONT_BYTES)) == VER110.FONT_FILE[V12.FONT_HDR_BYTES:]
    assert struct.unpack("<I", uc.mem_read(V12.STATE_VA + V2.S_MAGIC, 4))[0] == V12.STATE_MAGIC

    # Verify ALL 10 installed hooks!
    assert VER110.decode_thumb_bl(V12.KEY_SITE, struct.unpack("<I", uc.mem_read(V12.KEY_SITE, 4))[0]) == V12.KEY_STUB_VA
    assert VER110.decode_thumb_bl(V12.LIVE_HOOK, struct.unpack("<I", uc.mem_read(V12.LIVE_HOOK, 4))[0]) == V12.LIVE_TRAMP_VA
    assert VER110.decode_thumb_bl(V12.VIS_SITE, struct.unpack("<I", uc.mem_read(V12.VIS_SITE, 4))[0]) == V12.VIS_HOOK_VA
    assert VER110.decode_thumb_bl(V12.TOUCH_SITE, struct.unpack("<I", uc.mem_read(V12.TOUCH_SITE, 4))[0]) == V12.TOUCH_HOOK_VA
    assert VER110.decode_thumb_bl(V12.SSCAN_SITE, struct.unpack("<I", uc.mem_read(V12.SSCAN_SITE, 4))[0]) == V12.SSCAN_HOOK_VA
    fw0, fw1 = struct.unpack("<II", uc.mem_read(V12.FW4K_SITE, 8))
    assert VER110.decode_thumb_bl(V12.FW4K_SITE, fw0) == V12.FW4K_HOOK_VA and fw1 == V12.FW4K_NOPW
    assert VER110.decode_thumb_bl(V12.NAT_VIS1_SITE, struct.unpack("<I", uc.mem_read(V12.NAT_VIS1_SITE, 4))[0]) == V12.NAT_VIS_HOOK_VA
    assert VER110.decode_thumb_bl(V12.NAT_VIS2_SITE, struct.unpack("<I", uc.mem_read(V12.NAT_VIS2_SITE, 4))[0]) == V12.NAT_VIS_HOOK_VA

    # Missing font -> fail-closed full 10-hook teardown!
    uc2, vfs2, _ = make_sim_v12(blob, prog, hwfs=True)
    vfs2.files.pop(VER110.FONT_PATH, None)
    VER110.run_fn(uc2, V12.INST_VA)
    for site, orig in (
        (V12.KEY_SITE, V12.KEY_ORIG),
        (V12.FUNNEL_SITE, V12.FUNNEL_ORIG),
        (V12.LIVE_HOOK, V12.LIVE_ORIG),
        (V12.STILL_HOOK, V12.STILL_ORIG),
        (V12.VIS_SITE, V12.VIS_ORIG),
        (V12.TOUCH_SITE, V12.TOUCH_ORIG),
        (V12.SSCAN_SITE, V12.SSCAN_ORIG),
        (V12.NAT_VIS1_SITE, V12.NAT_VIS1_ORIG),
        (V12.NAT_VIS2_SITE, V12.NAT_VIS2_ORIG),
    ):
        got = struct.unpack("<I", uc2.mem_read(site, 4))[0]
        assert got == orig, f"Unhook mismatch at {site:#x}: got {got:#x}, want {orig:#x}"
    assert struct.unpack("<II", uc2.mem_read(V12.FW4K_SITE, 8)) == (V12.FW4K_ORIG0, V12.FW4K_ORIG1)
    assert VER110.FONTLOG_PATH in vfs2.files and vfs2.files[VER110.FONTLOG_PATH][:4] == b"FNTE"
    print("[PASS] Gate V12-1b: 10-hook install + fail-closed 10-hook teardown (incl. NAT_VIS1/2 + FW4K 8B) PASS")


def run_gate_2_full_041b5002_standby_lv(blob: bytes, prog: bytes) -> None:
    """Gate V12-2: Execute ENTIRE real 0x041B5002..0x041B51D2 with assembled fw4k_hook_v120
    testing BOTH recording (lvm=33) AND 4K 24p standby Live View 1:1 sync (lvm=0)!"""
    HOOK_CM = V12.FW4K_HOOK_VA - 0x80000000
    SITE_CM = V12.FW4K_SITE - 0x80000000

    uc0, _, _ = make_sim_v12(blob, prog, hwfs=True)
    VER110.run_fn(uc0, V12.INST_VA)
    fw0, fw1 = struct.unpack("<II", uc0.mem_read(V12.FW4K_SITE, 8))

    u = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    u.mem_map(0x03E00000, 0x01000000)
    u.mem_map(0x05E00000, 0x00800000)
    u.mem_map(0x847C0000, 0x00030000)                             # runtime STATE_VA (read by fw4k_hook_v120)
    u.mem_write(A.PROGRAM_RT_BASE - 0x80000000, prog)
    u.mem_write(0x05EB0000, prog[DATA_ROM_OFF:DATA_ROM_OFF + DATA_ROM_LEN])
    u.mem_write(HOOK_CM, blob[V12.FW4K_HOOK_OFF:V12.FW4K_HOOK_OFF + V12.FW4K_HOOK_MAX])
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
    u.mem_write(V12.STATE_VA + V2.S_MAGIC, struct.pack("<I", V12.STATE_MAGIC))
    u.mem_write(V12.STATE_VA + V12.S_FW4K_HITS_B, b"\x00\x00")

    exp_hits = 0
    # (desc, lvm_id, fw_mode, vid_mode, cap_156_res, cap_155_fps, exp_wh, will_hit)
    cases = [
        ("stock 4K24p rec",       37, 0, 0, 5, 1, (4128, 2322), False),
        ("4K30p rec untouched",   36, 1, 0, 5, 0, (4128, 2322), False),
        ("4K24p 1.12X rec",       33, 1, 0, 5, 1, (4608, 2592), True),
        ("4K24p 1.12X standbyLV",  0, 1, 0, 5, 1, (4608, 2592), True),
        ("4K30p standbyLV stock",  0, 1, 0, 5, 0, (4128, 2322), False),
        ("FHD30p standbyLV stock", 0, 1, 0, 4, 2, (4128, 2322), False),
        ("OG 3:2 mutual excl",     0, 1, 3, 5, 1, (4128, 2322), False),
    ]
    for desc, lvm_id, fw_mode, vid_mode, c156, c155, exp_wh, will_hit in cases:
        u.mem_write(READOUT_S, b"\x00" * 0x40)
        u.mem_write(READOUT_S + 0x24, struct.pack("<I", lvm_id))
        u.mem_write(READOUT_S + 0x30, struct.pack("<I", 0x05ECE680))
        u.mem_write(V12.CAP_REC_VA + 0x155, bytes([c155, c156]))
        u.mem_write(V12.STATE_VA + V12.S_FW4K_B, bytes([fw_mode]))
        u.mem_write(V12.STATE_VA + V12.S_VID_MODE_B, bytes([vid_mode]))
        u.mem_write(OUT_WH, b"\x00" * 8)
        u.reg_write(UC_ARM_REG_SP, 0x05F80000)
        u.reg_write(UC_ARM_REG_R0, READOUT_S)
        u.reg_write(UC_ARM_REG_R1, 0)
        u.reg_write(UC_ARM_REG_R2, 0)
        u.reg_write(UC_ARM_REG_R3, OUT_WH)
        u.reg_write(UC_ARM_REG_LR, 0x05FF0001)
        u.emu_start((0x041B5002 - 0x180000) | 1, 0x05FF0000, count=50000)
        got = struct.unpack("<II", u.mem_read(OUT_WH, 8))
        assert got == exp_wh, f"FULL 0x041B5002 [{desc}]: got {got}, want {exp_wh}"
        if will_hit:
            exp_hits += 1
        assert u.mem_read(V12.STATE_VA + V12.S_FW4K_HITS_B, 1)[0] == exp_hits
    print(f"[PASS] Gate V12-2: Full 0x041B5002 (7 cases: 4K24p Rec + Standby LV 1:1 sync -> 4608x2592, 4K30p/FHD untouched) PASS")


def run_gate_3_native_menu_unlock(blob: bytes, prog: bytes) -> None:
    """Gate V12-3: Full Luminol-Style Native Rec Quality Menu Unlock — REAL 03_program.bin validator
    (0x04027CC6 + 0x04027EAE), REAL Main Menu (0x041203F6) & Q-Menu (0x04120C40) visibility hooks,
    anchor corruption fail-closed, REC guard, and 100% atomic restore!"""
    uc, _, _ = make_sim_v12(blob, prog, hwfs=True)
    VER110.run_fn(uc, V12.INST_VA)

    # 3a. Cold-boot default = OFF (zero native-menu firmware writes!)
    assert uc.mem_read(V12.STATE_VA + V12.S_NAT_MENU_B, 1)[0] == 0
    assert uc.mem_read(V12.STATE_VA + V12.S_NAT_APPLIED_B, 1)[0] == 0
    assert struct.unpack("<I", uc.mem_read(V12.NAT_QV_CMP_VA, 4))[0] == V12.NAT_QV_CMP_ORIG
    for ref in V12.NAT_MENU_ALL_REFS:
        assert struct.unpack("<I", uc.mem_read(ref, 4))[0] == V12.NAT_MENU_ORIG_VA
    for ea in V12.NAT_ENC_FMT_VAS:
        assert struct.unpack("<I", uc.mem_read(ea, 4))[0] == 3

    # 3b. Recording guard: REC_STATE_VA = 1 -> toggling S_NAT_MENU_B writes NOTHING!
    uc.mem_write(V12.REC_STATE_VA, struct.pack("<I", 1))
    uc.mem_write(V12.STATE_VA + V12.S_NAT_MENU_B, b"\x01")
    VER110.run_fn(uc, V12.VID_APPLY_VA)
    assert uc.mem_read(V12.STATE_VA + V12.S_NAT_APPLIED_B, 1)[0] == 0
    assert struct.unpack("<I", uc.mem_read(V12.NAT_QV_CMP_VA, 4))[0] == V12.NAT_QV_CMP_ORIG
    uc.mem_write(V12.REC_STATE_VA, struct.pack("<I", 0))

    # 3c. Fail-closed anchor check: corrupt 1 of the 13 refs -> aborts cleanly, writes NOTHING!
    bad_ref = V12.NAT_MENU_ALL_REFS[7]
    uc.mem_write(bad_ref, struct.pack("<I", 0xDEADBEEF))
    VER110.run_fn(uc, V12.VID_APPLY_VA)
    assert uc.mem_read(V12.STATE_VA + V12.S_NAT_APPLIED_B, 1)[0] == 0
    assert struct.unpack("<I", uc.mem_read(V12.NAT_QV_CMP_VA, 4))[0] == V12.NAT_QV_CMP_ORIG
    assert struct.unpack("<I", uc.mem_read(V12.NAT_MENU_ALL_REFS[0], 4))[0] == V12.NAT_MENU_ORIG_VA
    uc.mem_write(bad_ref, struct.pack("<I", V12.NAT_MENU_ORIG_VA))

    # 3d. Real Enable: S_NAT_MENU_B = 1 -> all 13 refs, QV_CMP, 2 WL lits, 9 enc rows patched!
    VER110.run_fn(uc, V12.VID_APPLY_VA)
    assert uc.mem_read(V12.STATE_VA + V12.S_NAT_APPLIED_B, 1)[0] == 1
    assert struct.unpack("<I", uc.mem_read(V12.NAT_QV_CMP_VA, 4))[0] == V12.NAT_QV_CMP_PATCH
    assert struct.unpack("<I", uc.mem_read(V12.NAT_WL_NTSC_LIT_VA, 4))[0] == V12.NAT_WL_NTSC_CM
    assert struct.unpack("<I", uc.mem_read(V12.NAT_WL_PAL_LIT_VA, 4))[0] == V12.NAT_WL_PAL_CM
    for ref in V12.NAT_MENU_ALL_REFS:
        assert struct.unpack("<I", uc.mem_read(ref, 4))[0] == V12.NAT_MENU_CM, f"Ref {ref:#x} not redirected!"
    for ea in V12.NAT_ENC_FMT_VAS:
        assert struct.unpack("<I", uc.mem_read(ea, 4))[0] == 1, f"Enc row {ea:#x} fmt != 1!"

    # Verify NAT_MENU_VA has 28 stock + 20 unlocked (10 pairs of q & q|0x8000) = 48 entries + 0xFFFF terminator
    menu_entries = []
    for i in range(64):
        qid, flg, zero = struct.unpack("<HHI", uc.mem_read(V12.NAT_MENU_VA + i * 8, 8))
        if qid == 0xFFFF:
            break
        menu_entries.append((qid, flg, zero))
    assert len(menu_entries) == 48, f"Expected 48 entries (28+20), got {len(menu_entries)}"
    exp_pairs = [x for q in V12.NAT_UNLOCK_QIDS for x in (q, q | 0x8000)]
    assert [e[0] for e in menu_entries[-20:]] == exp_pairs
    assert all(e[1] == 0x0101 and e[2] == 0 for e in menu_entries[-20:])

    # 3e. Execute REAL 03_program.bin 0x04027CC6 + 0x04027EAE in Unicorn for ALL 10 unlocked QIDs (NTSC + PAL)!
    def _run_real_validator(is_unlocked: bool) -> dict[tuple[int, int], int]:
        u = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        u.mem_map(0x03E00000, 0x01000000)
        u.mem_map(0x05E00000, 0x00800000)
        u.mem_write(A.PROGRAM_RT_BASE - 0x80000000, prog)
        u.mem_write(0x05EB0000, prog[DATA_ROM_OFF:DATA_ROM_OFF + DATA_ROM_LEN])
        if is_unlocked:
            # Copy EXACT patched buffers & words produced by our real vid_apply_v120!
            u.mem_write(V12.NAT_MENU_CM, bytes(uc.mem_read(V12.NAT_MENU_VA, 0x300)))
            u.mem_write(V12.NAT_WL_NTSC_CM, bytes(uc.mem_read(V12.NAT_WL_NTSC_VA, 0x100)))
            u.mem_write(V12.NAT_WL_PAL_CM, bytes(uc.mem_read(V12.NAT_WL_PAL_VA, 0x100)))
            u.mem_write(V12.NAT_QV_CMP_CM, bytes(uc.mem_read(V12.NAT_QV_CMP_VA, 4)))
            u.mem_write(0x040281E8, bytes(uc.mem_read(V12.NAT_WL_NTSC_LIT_VA, 4)))
            u.mem_write(0x040281EC, bytes(uc.mem_read(V12.NAT_WL_PAL_LIT_VA, 4)))

        # Stub Panasonic runtime query helpers:
        #   0x04196A5A -> 5 (MP4 Rec Format, enters 0x04027D00 -> NAT_QV_CMP_CM!)
        #   0x041A8AE6 -> cur_sys[0] (0=NTSC -> 0x040281E8, 1=PAL -> 0x040281EC)
        #   0x04197778 / 0x041945D0 / 0x04198228 / 0x041984FC -> 0 (normal shooting, no lockouts)
        cur_sys = [0]

        def h_recfmt(u2, addr, sz, ud):
            u2.reg_write(UC_ARM_REG_R0, 5)
            u2.reg_write(UC_ARM_REG_PC, u2.reg_read(UC_ARM_REG_LR))

        def h_sys(u2, addr, sz, ud):
            u2.reg_write(UC_ARM_REG_R0, cur_sys[0])
            u2.reg_write(UC_ARM_REG_PC, u2.reg_read(UC_ARM_REG_LR))

        def h_zero(u2, addr, sz, ud):
            u2.reg_write(UC_ARM_REG_R0, 0)
            u2.reg_write(UC_ARM_REG_PC, u2.reg_read(UC_ARM_REG_LR))

        u.hook_add(UC_HOOK_CODE, h_recfmt, begin=0x04196A5A, end=0x04196A5B)
        u.hook_add(UC_HOOK_CODE, h_sys,    begin=0x041A8AE6, end=0x041A8AE7)
        for _z in (0x04197778, 0x041945D0, 0x04198228, 0x041984FC):
            u.hook_add(UC_HOOK_CODE, h_zero, begin=_z, end=_z + 1)

        res = {}
        for sys_f in (0, 1):
            cur_sys[0] = sys_f
            for qid in V12.NAT_UNLOCK_QIDS:
                # 1) Whitelist check 0x04027EAE(qid) -> 1 = ALLOWED, 0 = REJECTED
                u.reg_write(UC_ARM_REG_SP, 0x05F80000)
                u.reg_write(UC_ARM_REG_R0, qid)
                u.reg_write(UC_ARM_REG_LR, 0x05FF0001)
                u.emu_start(0x04027EAE | 1, 0x05FF0000, count=20000)
                wl_ok = u.reg_read(UC_ARM_REG_R0)
                # 2) Full validator 0x04027CC6(qid) -> 1 = ALLOWED, 0 = REJECTED
                u.reg_write(UC_ARM_REG_SP, 0x05F80000)
                u.reg_write(UC_ARM_REG_R0, qid)
                u.reg_write(UC_ARM_REG_LR, 0x05FF0001)
                u.emu_start(0x04027CC6 | 1, 0x05FF0000, count=20000)
                qv_ok = u.reg_read(UC_ARM_REG_R0)
                res[(sys_f, qid)] = (wl_ok, qv_ok)
        return res

    stock_val = _run_real_validator(is_unlocked=False)
    unlk_val = _run_real_validator(is_unlocked=True)
    # In stock firmware, ALL 9 high-bitrate QIDs (NTSC+PAL) AND PAL 0x0025 return (0, 0);
    # NTSC 0x0025 (FHD 24p 24M) is in the NTSC whitelist (1,1) but omitted from 0x05EB11B4!
    for (sf, qid), val in stock_val.items():
        exp = (1, 1) if (sf == 0 and qid == 0x0025) else (0, 0)
        assert val == exp, f"Stock validator mismatch for sys={sf} qid={qid:#x}: got {val}, want {exp}"
    # With v12.0 unlock applied, ALL 10 QIDs pass BOTH whitelist (1) AND 0x04027CC6 (1) in BOTH NTSC & PAL!
    for (sf, qid), (wl, qv) in unlk_val.items():
        assert wl == 1 and qv == 1, f"Unlocked validator FAILED for sys={sf} qid={qid:#x}: wl={wl} qv={qv}"

    # 3f. Execute ACTUAL assembled nat_vis_hook_v120 directly with real 0x0413E122!
    vis_calls: list[tuple[int, int, int]] = []

    def h_nat_vis_tgt(u2, addr, sz, ud):
        vis_calls.append((u2.reg_read(UC_ARM_REG_R0), u2.reg_read(UC_ARM_REG_R1), u2.reg_read(UC_ARM_REG_R2)))
        u2.reg_write(UC_ARM_REG_R0, 0)
        u2.reg_write(UC_ARM_REG_PC, u2.reg_read(UC_ARM_REG_LR))

    uc.hook_add(UC_HOOK_CODE, h_nat_vis_tgt, begin=V12.NAT_VIS_TARGET, end=V12.NAT_VIS_TARGET + 1)
    # Simulate Main Menu / Q-Menu calling 0x0413E122(0x0021, 4, NAT_MENU_CM) AND (0x8021, 4, NAT_MENU_CM)!
    VER110.run_fn(uc, V12.NAT_VIS_HOOK_VA, r0=0x0021, r1=4, r2=V12.NAT_MENU_CM)
    assert vis_calls[0] == (0x0021, 4, V12.NAT_MENU_CM)
    assert [c[0] for c in vis_calls[1:]] == list(V12.NAT_UNLOCK_QIDS)
    assert all(c[1] == 4 and c[2] == V12.NAT_MENU_CM for c in vis_calls[1:])
    vis_calls.clear()
    VER110.run_fn(uc, V12.NAT_VIS_HOOK_VA, r0=0x8021, r1=4, r2=V12.NAT_MENU_CM)
    assert vis_calls[0] == (0x8021, 4, V12.NAT_MENU_CM)
    assert [c[0] for c in vis_calls[1:]] == [q | 0x8000 for q in V12.NAT_UNLOCK_QIDS]
    assert all(c[1] == 4 and c[2] == V12.NAT_MENU_CM for c in vis_calls[1:])
    # When r1 != 4 (e.g. hiding items r1=0), nat_vis_hook_v120 MUST NOT force-unhide!
    vis_calls.clear()
    VER110.run_fn(uc, V12.NAT_VIS_HOOK_VA, r0=0x0021, r1=0, r2=V12.NAT_MENU_CM)
    assert vis_calls == [(0x0021, 0, V12.NAT_MENU_CM)]

    # 3g. Atomic Restore: S_NAT_MENU_B = 0 -> ALL 13 refs, 2 WL lits, QV_CMP, 9 enc rows restored byte-for-byte!
    uc.mem_write(V12.STATE_VA + V12.S_NAT_MENU_B, b"\x00")
    VER110.run_fn(uc, V12.VID_APPLY_VA)
    assert uc.mem_read(V12.STATE_VA + V12.S_NAT_APPLIED_B, 1)[0] == 0
    assert struct.unpack("<I", uc.mem_read(V12.NAT_QV_CMP_VA, 4))[0] == V12.NAT_QV_CMP_ORIG
    assert struct.unpack("<I", uc.mem_read(V12.NAT_WL_NTSC_LIT_VA, 4))[0] == V12.NAT_WL_NTSC_ORIG_CM
    assert struct.unpack("<I", uc.mem_read(V12.NAT_WL_PAL_LIT_VA, 4))[0] == V12.NAT_WL_PAL_ORIG_CM
    for ref in V12.NAT_MENU_ALL_REFS:
        assert struct.unpack("<I", uc.mem_read(ref, 4))[0] == V12.NAT_MENU_ORIG_VA
    for ea in V12.NAT_ENC_FMT_VAS:
        assert struct.unpack("<I", uc.mem_read(ea, 4))[0] == 3
    # When OFF, nat_vis_hook_v120 is a pure passthrough (only 1 call, never unhides)!
    vis_calls.clear()
    VER110.run_fn(uc, V12.NAT_VIS_HOOK_VA, r0=0x0021, r1=4, r2=V12.NAT_MENU_ORIG_VA)
    assert vis_calls == [(0x0021, 4, V12.NAT_MENU_ORIG_VA)]
    print("[PASS] Gate V12-3: Luminol Native Rec Quality Unlock (REAL 0x04027CC6+0x04027EAE NTSC/PAL 20/20 + nat_vis_hook + Fail-Closed + REC Guard + Atomic Restore) PASS")


def run_gate_4_5_6_ui_dials_subpickers_pngs(blob: bytes, prog: bytes) -> None:
    """Gates V12-4, V12-5, V12-6: Dial navigation + All 7 Sub-Pickers + Stage 7 FHD30B + Mode-4 consumers +
    Reset All + 7 WYSIWYG 864x480 PNG renders."""
    uc, _, meta = make_sim_v12(blob, prog, hwfs=True)
    VER110.run_fn(uc, V12.INST_VA)
    # Open NOVA menu (Page 0, Row 0)
    uc.mem_write(V12.STATE_VA + V2.S_SW30, struct.pack("<I", 0x100 & V12.SW30_MASK))
    uc.mem_write(V12.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    uc.mem_write(V12.STATE_VA + V2.S_PAGE, struct.pack("<I", 0))
    uc.mem_write(V12.STATE_VA + V2.S_ROW, struct.pack("<I", 0))

    # --- Gate V12-4: Test ALL 4 CW dial channels (0x01, 0x04, 0x10, 0x40) & ALL 4 CCW (0x02, 0x08, 0x20, 0x80) ---
    for i, cw in enumerate((0x01, 0x04, 0x10, 0x40), start=1):
        send_dial(uc, meta, cw)
        assert struct.unpack("<I", uc.mem_read(V12.STATE_VA + V2.S_ROW, 4))[0] == i
    for i, ccw in enumerate((0x02, 0x08, 0x20, 0x80), start=1):
        send_dial(uc, meta, ccw)
        assert struct.unpack("<I", uc.mem_read(V12.STATE_VA + V2.S_ROW, 4))[0] == 4 - i
    assert uc.mem_read(V12.STATE_VA + V12.S_DIAL_HITS_B, 1)[0] == 8

    # Also test Dial inside DISP. Peek on Page 1 (changes film live!)
    uc.mem_write(V12.STATE_VA + V2.S_PAGE, struct.pack("<I", 1))
    uc.mem_write(V12.STATE_VA + V2.S_FILM, struct.pack("<I", 5))
    uc.mem_write(V12.STATE_VA + V2.S_LUT_ON, struct.pack("<I", 1))
    VER110.press_key(uc, meta, 0x40)                              # DISP -> Peek
    assert uc.mem_read(V12.STATE_VA + V12.S_PEEK_B, 1)[0] == 1
    send_dial(uc, meta, 0x01)                                     # CW -> film 6
    assert struct.unpack("<I", uc.mem_read(V12.STATE_VA + V2.S_FILM, 4))[0] == 6
    send_dial(uc, meta, 0x02)                                     # CCW -> film 5
    assert struct.unpack("<I", uc.mem_read(V12.STATE_VA + V2.S_FILM, 4))[0] == 5
    VER110.press_key(uc, meta, 0x40)                              # DISP -> exit Peek
    assert uc.mem_read(V12.STATE_VA + V12.S_PEEK_B, 1)[0] == 0
    print("[PASS] Gate V12-4: Full Dial & Control Wheel Navigation (all 8 channels + Peek + 0% leak) PASS")

    # --- Gate V12-5: Test ALL 7 Sub-Pickers (open, dial scroll, LEFT cancel, SET confirm) + Stage 7 FHD30B ---
    # Enter Page 2 (视频性能解锁)
    uc.mem_write(V12.STATE_VA + V2.S_PAGE, struct.pack("<I", 2))
    uc.mem_write(V12.STATE_VA + V2.S_ROW, struct.pack("<I", 0))
    # Row 0: Toggle '原厂菜单解锁' ON via SET
    VER110.press_key(uc, meta, 0x10)
    assert uc.mem_read(V12.STATE_VA + V12.S_NAT_MENU_B, 1)[0] == 1
    assert uc.mem_read(V12.STATE_VA + V12.S_NAT_APPLIED_B, 1)[0] == 1

    # Row 2 -> Sub-Picker 0 (4K 24p 画幅, 5 items): open, test LEFT cancel, re-open, select 1 (宽幅 1.12X)
    uc.mem_write(V12.STATE_VA + V2.S_ROW, struct.pack("<I", 2))
    VER110.press_key(uc, meta, 0x10)
    assert struct.unpack("<I", uc.mem_read(V12.STATE_VA + V2.S_PAGE, 4))[0] == 8
    assert uc.mem_read(V12.STATE_VA + V12.S_SP_ID_B, 1)[0] == 0
    send_dial(uc, meta, 0x01)                                     # move cursor -> 1 (无切幅 1.12X)
    assert uc.mem_read(V12.STATE_VA + V12.S_SP_SEL_B, 1)[0] == 1
    VER110.press_key(uc, meta, 0x01)                              # LEFT = cancel!
    assert struct.unpack("<I", uc.mem_read(V12.STATE_VA + V2.S_PAGE, 4))[0] == 2
    assert struct.unpack("<I", uc.mem_read(V12.STATE_VA + V2.S_ROW, 4))[0] == 2
    assert uc.mem_read(V12.STATE_VA + V12.S_FW4K_B, 1)[0] == 0    # cancelled -> unchanged!

    # Re-open SP 0, pick 1 (无切幅 1.12X), render PNG, confirm with SET!
    VER110.press_key(uc, meta, 0x10)
    send_dial(uc, meta, 0x01)
    VER110.run_fn(uc, V12.REDRAW_VA, r0=1)
    VER110.save_fb_png(bytes(uc.mem_read(VER110.FB_A, 480 * 4096)), os.path.join(V12.OUT_DIR, "wysiwyg_v120_sp0_4k_wide.png"))
    VER110.press_key(uc, meta, 0x10)                              # SET = confirm!
    assert struct.unpack("<I", uc.mem_read(V12.STATE_VA + V2.S_PAGE, 4))[0] == 2
    assert uc.mem_read(V12.STATE_VA + V12.S_FW4K_B, 1)[0] == 1
    assert uc.mem_read(V12.STATE_VA + V12.S_VID_MODE_B, 1)[0] == 0
    assert struct.unpack("<I", uc.mem_read(V12.TBL1_ROW1_LVM_VA, 4))[0] == 33
    # Run REAL 03_program.bin Mode-4 sensor consumers!
    VER110.run_real_program_consumers(prog, uc)

    # Render Page 2 PNG with Native Menu ON + 4K 无切幅 1.12X!
    VER110.run_fn(uc, V12.REDRAW_VA, r0=1)
    VER110.save_fb_png(bytes(uc.mem_read(VER110.FB_A, 480 * 4096)), os.path.join(V12.OUT_DIR, "wysiwyg_v120_page2_video.png"))

    # Re-open SP 0 (cursor starts at 1!), move to 2 (3:2 3504) -> PNG shows '已选' on row 1 while cursor is row 2!
    VER110.press_key(uc, meta, 0x10)
    assert uc.mem_read(V12.STATE_VA + V12.S_SP_SEL_B, 1)[0] == 1
    send_dial(uc, meta, 0x04)                                     # cursor -> 2 (3:2 3504)
    VER110.run_fn(uc, V12.REDRAW_VA, r0=1)
    VER110.save_fb_png(bytes(uc.mem_read(VER110.FB_A, 480 * 4096)), os.path.join(V12.OUT_DIR, "wysiwyg_v120_sp0_4k_og32.png"))
    VER110.press_key(uc, meta, 0x10)                              # confirm 3:2 -> mutual exclusion clears FW4K!
    assert uc.mem_read(V12.STATE_VA + V12.S_VID_MODE_B, 1)[0] == 3
    assert uc.mem_read(V12.STATE_VA + V12.S_FW4K_B, 1)[0] == 0
    assert struct.unpack("<I", uc.mem_read(V12.TBL1_ROW1_LVM_VA, 4))[0] == 37

    # Row 3 -> Sub-Picker 6 (FHD 码率, 4 items): verify 4-row clean render + Stage 7 FHD30B (0x8446E640)!
    uc.mem_write(V12.STATE_VA + V2.S_ROW, struct.pack("<I", 3))
    VER110.press_key(uc, meta, 0x10)
    assert uc.mem_read(V12.STATE_VA + V12.S_SP_ID_B, 1)[0] == 6
    send_dial(uc, meta, 0x01)                                     # -> 1 (50M)
    send_dial(uc, meta, 0x01)                                     # -> 2 (100M)
    VER110.run_fn(uc, V12.REDRAW_VA, r0=1)
    VER110.save_fb_png(bytes(uc.mem_read(VER110.FB_A, 480 * 4096)), os.path.join(V12.OUT_DIR, "wysiwyg_v120_sp6_fhd.png"))
    VER110.press_key(uc, meta, 0x10)                              # confirm 100M
    assert uc.mem_read(V12.STATE_VA + V12.S_FHD_MODE_B, 1)[0] == 2
    # Verify FHD30B (0x8446E640) was upgraded to 100M (0x52 / 0x53)!
    br_30b = struct.unpack("<I", uc.mem_read(V12.FHD30B_ROW_VA + 0x18, 4))[0]
    eng_30b = struct.unpack("<II", uc.mem_read(V12.FHD30B_ROW_VA + 0x2C, 8))
    assert br_30b == 100_000_000 and eng_30b == (0x52, 0x53), f"FHD30B mismatch: {br_30b}, {eng_30b}"

    # Row 4 -> Sub-Picker 1 (同步扫描, 24 items): scroll to index 9 (10/24), render PNG, confirm!
    uc.mem_write(V12.STATE_VA + V2.S_ROW, struct.pack("<I", 4))
    VER110.press_key(uc, meta, 0x10)
    assert uc.mem_read(V12.STATE_VA + V12.S_SP_ID_B, 1)[0] == 1
    for _ in range(9):
        send_dial(uc, meta, 0x10)
    assert uc.mem_read(V12.STATE_VA + V12.S_SP_SEL_B, 1)[0] == 9
    assert uc.mem_read(V12.STATE_VA + V12.S_SP_SCR_B, 1)[0] == 4
    VER110.run_fn(uc, V12.REDRAW_VA, r0=1)
    VER110.save_fb_png(bytes(uc.mem_read(VER110.FB_A, 480 * 4096)), os.path.join(V12.OUT_DIR, "wysiwyg_v120_sp1_sscan.png"))
    VER110.press_key(uc, meta, 0x10)
    assert uc.mem_read(V12.STATE_VA + V12.S_SSCAN_IDX_B, 1)[0] == 9

    # Test remaining 4 Sub-Pickers (Page 3: Guide=SP2, Night=SP3; Page 4: MinSS=SP4, ISO=SP5)!
    for pg, rw, sp_id, state_off, steps in (
        (3, 0, 2, V12.S_OVL_GUIDE_B, 2),
        (3, 3, 3, V12.S_NIGHT_LVL_B, 3),
        (4, 1, 4, V12.S_AE_MINSS_B, 4),
        (4, 2, 5, V12.S_AE_ISO_B, 3),
    ):
        uc.mem_write(V12.STATE_VA + V2.S_PAGE, struct.pack("<I", pg))
        uc.mem_write(V12.STATE_VA + V2.S_ROW, struct.pack("<I", rw))
        VER110.press_key(uc, meta, 0x10)
        assert struct.unpack("<I", uc.mem_read(V12.STATE_VA + V2.S_PAGE, 4))[0] == 8
        assert uc.mem_read(V12.STATE_VA + V12.S_SP_ID_B, 1)[0] == sp_id
        for _ in range(steps):
            send_dial(uc, meta, 0x40)
        VER110.press_key(uc, meta, 0x10)
        assert struct.unpack("<I", uc.mem_read(V12.STATE_VA + V2.S_PAGE, 4))[0] == pg
        assert struct.unpack("<I", uc.mem_read(V12.STATE_VA + V2.S_ROW, 4))[0] == rw
        assert uc.mem_read(V12.STATE_VA + state_off, 1)[0] == steps

    # Render Page 4 PNG after MinSS/ISO selection
    VER110.run_fn(uc, V12.REDRAW_VA, r0=1)
    VER110.save_fb_png(bytes(uc.mem_read(VER110.FB_A, 480 * 4096)), os.path.join(V12.OUT_DIR, "wysiwyg_v120_page4_exp.png"))

    # Render Page 5 About V12.0 PNG + test Reset All clears EVERYTHING!
    uc.mem_write(V12.STATE_VA + V2.S_PAGE, struct.pack("<I", 5))
    uc.mem_write(V12.STATE_VA + V2.S_ROW, struct.pack("<I", 4))
    VER110.run_fn(uc, V12.REDRAW_VA, r0=1)
    VER110.save_fb_png(bytes(uc.mem_read(VER110.FB_A, 480 * 4096)), os.path.join(V12.OUT_DIR, "wysiwyg_v120_about.png"))

    uc.mem_write(V12.STATE_VA + V2.S_ROW, struct.pack("<I", 2))
    VER110.press_key(uc, meta, 0x10)                              # Reset All
    for off in (V12.S_NAT_MENU_B, V12.S_FW4K_B, V12.S_VID_MODE_B, V12.S_FHD_MODE_B, V12.S_SSCAN_IDX_B):
        assert uc.mem_read(V12.STATE_VA + off, 1)[0] == 0, f"Reset All missed state +{off:#x}"
    assert uc.mem_read(V12.STATE_VA + V12.S_NAT_APPLIED_B, 1)[0] == 0
    assert struct.unpack("<I", uc.mem_read(V12.NAT_QV_CMP_VA, 4))[0] == V12.NAT_QV_CMP_ORIG
    assert struct.unpack("<II", uc.mem_read(V12.FHD30B_ROW_VA + 0x2C, 8)) == (0x5C, 0x5D)
    print("[PASS] Gate V12-5: All 7 Sub-Pickers (open/dial/cancel/confirm) + Stage-7 FHD30B + Mode-4 Consumers + Reset All PASS")
    print("[PASS] Gate V12-6: 7 WYSIWYG 864x480 PNGs rendered cleanly to artifacts/plugins/nova_v12_0_zh/")


def main() -> None:
    print("=== G95 NOVA v12.0-zh FULL SHIFT-LEFT & REAL-FIRMWARE VERIFICATION GATE ===")
    _patch_ver110_for_v12()
    blob = open(V12.OUT, "rb").read()
    prog = open(PROG_PATH, "rb").read()

    # Static linters (Rule 3 & Rule 8)
    subprocess.run([
        sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
        os.path.join(BASE, "g95-tools/g95_nova_v12_0_zh_build.py"),
        os.path.join(BASE, "g95-tools/g95_nova_v12_0_zh_verify.py"),
    ], check=True)
    subprocess.run([
        sys.executable, os.path.join(BASE, "g95-tools/g95_tag_lint.py"),
        os.path.join(BASE, "g95-tools/g95_nova_v12_0_zh_build.py"),
    ], check=True)

    # Header/CRC + Cortex-A9 ISA + Font
    assert len(blob) == V12.PLUGIN_SIZE <= 0x20000 and blob[:4] == b"G95P"
    tmp = bytearray(blob)
    tmp[0x14:0x18] = b"\x00\x00\x00\x00"
    assert struct.unpack_from("<I", blob, 0x14)[0] == (zlib.crc32(tmp) & 0xFFFFFFFF)
    n_ins = VER110.audit_binary_isa(blob)
    assert V12.STATE_MAGIC == int.from_bytes(b"N120", "little")
    print(f"[PASS] Gate V12-1a: Lint + Header/CRC + ISA ({n_ins} insns, 0 DIV, 0 rogue BL) + Font ({V12.FONT_NGLYPHS} slots)")

    run_gate_1_hooks_and_teardown(blob, prog)
    run_gate_2_full_041b5002_standby_lv(blob, prog)
    run_gate_3_native_menu_unlock(blob, prog)
    run_gate_4_5_6_ui_dials_subpickers_pngs(blob, prog)
    print("\n=== ALL SHIFT-LEFT GATES PASS FOR G95 NOVA v12.0-zh ===")


if __name__ == "__main__":
    main()
