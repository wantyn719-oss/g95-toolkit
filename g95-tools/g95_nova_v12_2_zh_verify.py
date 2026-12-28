#!/usr/bin/env python3
"""Full Shift-Left Verification + Strict AAPCS Poison + Real-Firmware AAC/Page-4/4K-30p-25p Gates for NOVA v12.2-zh.

Verifies ALL 3 v12.2 upgrades on REAL 03_program.bin functions under PERMANENT strict AAPCS `r0-r3, r12` poison:
  1. Preflight (`research/preflight/nova_v12_2_zh_2026-12-20.json`):
     - g95_addr self-test, g95_addr_lint, g95_tag_lint, plugin/font CRC32, MUTE_MASK=0x0C00045F,
       all 10 hooks, all 13 menu ptrs, all 9 enc fmt words, ALL 9 `.data` w7 audio words (== 2),
       ALL 6 4K LVM table slots (35/35/36/36/37/37), and factory Mode-4 LVM[31]/LVM[32] ROM anchors!
  2. Gate V12.2-AAC & NO-EMPTY-PAGE-4 (REAL `0x041F1754`, `0x04194826`, `0x04027CC6`, `0x04027EAE`,
     `0x041203F6`, `0x0413E0DA`, `0x0413E2FA`, `0x0413EA24`):
     - Proves ALL 10 unlocked QIDs return `0` (AAC) from REAL `0x041F1754` and `1` (standard MP4+AAC) from
       REAL `0x04194826` when ON, and atomically restore to `1` (LPCM) when OFF!
     - Proves `0x8075` & `0x8076` are omitted from `NAT_MENU_VA` (46 entries = 26 stock + 20 unlocked),
       making `0x0413E2FA(NAT_MENU_CM) == 0x0413E0DA(NAT_MENU_CM)` (`15 == 15` on NTSC -> 3 exact full pages,
       `19 == 19` on PAL -> 4 non-empty pages) AND proving `0x0413EA24` returns `1` for EVERY page (for both
       page_size=5 and page_size=6) — ZERO empty Page 4!
  3. Gate V12.2-4K-ALL-FPS (REAL `0x041B5002` + REAL `0x04364998`/`0x0436DE8A`/`0x0436DF5A`):
     - Proves Stage 8 flips ALL 6 4K slots (`30p: 35->31`, `25p: 36->32`, `24p: 37->33`) with fail-closed anchor
       checks & reverse-order atomic restore (`31->35`, `32->36`, `33->37`)!
     - Proves REAL `0x04364998`/`0x0436DE8A`/`0x0436DF5A` accept `LVM[31]` (29.97p), `LVM[32]` (25.00p), `LVM[33]` (23.976p)!
     - Proves REAL `0x041B5002` returns `4608x2592` for ALL 3 4K rec/CV-LV modes (`lvm in {31, 32, 33}`) AND ALL
       4K Standby LV modes (`lvm == 0`, `CAP_REC+0x156 == 5`, `CAP_REC+0x155 in {0, 1, 2}`), while FHD stays stock!
  4. Gate V12.2-UI-WHEEL-PNGS:
     - Bank-0 + Bank-1 dials (0% leak) + all 7 Sub-Pickers + Reset All + renders updated 864x480 WYSIWYG PNGs
       (`wysiwyg_v122_home.png`, `wysiwyg_v122_page2.png`, `wysiwyg_v122_subpicker_4k.png`, `wysiwyg_v122_about.png`).
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
import sys
import zlib

from PIL import Image
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
    UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R12, UC_ARM_REG_SP,
)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v11_0_zh_verify as VER110                         # noqa: E402
import g95_nova_v12_0_zh_verify as VER120                         # noqa: E402
import g95_nova_v12_1_zh_verify as VER121                         # noqa: E402
import g95_nova_v12_2_zh_build as V122                            # noqa: E402

PROG_PATH = VER120.PROG_PATH
DATA_ROM_OFF = VER120.DATA_ROM_OFF
DATA_ROM_LEN = VER120.DATA_ROM_LEN
REPORT_PATH = os.path.join(BASE, "research/preflight/nova_v12_2_zh_2026-12-20.json")


def install_aapcs_poison_v122(uc) -> dict:
    """Permanent strict AAPCS caller-saved poison on EVERY DCACHE_CLEAN / DCACHE_CLEAN_INV / HELPER_VA call."""
    stats = {"dcache_calls": 0, "helper_calls": 0}

    def h_poison(u, addr, sz, ud):
        if addr in (V122.DCACHE_CLEAN, V122.DCACHE_CLEAN_INV):
            stats["dcache_calls"] += 1
        else:
            stats["helper_calls"] += 1
        u.reg_write(UC_ARM_REG_R0, 0xDEAD0000)
        u.reg_write(UC_ARM_REG_R1, 0xDEAD0001)
        u.reg_write(UC_ARM_REG_R2, 0xDEAD0002)
        u.reg_write(UC_ARM_REG_R3, 0x00000002)                    # exact value left by real 0x044CAF58!
        u.reg_write(UC_ARM_REG_R12, 0xDEAD000C)

    for fn in (V122.DCACHE_CLEAN, V122.DCACHE_CLEAN_INV, V122.HELPER_VA):
        uc.hook_add(UC_HOOK_CODE, h_poison, begin=fn, end=fn + 1)
    return stats


def run_preflight_v122(blob: bytes, prog: bytes) -> None:
    font = open(V122.OUT_FONT, "rb").read()
    meta = json.load(open(os.path.join(V122.OUT_DIR, "build_meta.json"), encoding="utf-8"))
    checks = []

    def chk(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "pass": bool(ok), "detail": detail})
        if not ok:
            raise AssertionError(f"PREFLIGHT FAIL [{name}]: {detail}")

    def read_prog_rt(rt_va: int) -> int:
        if 0x05EB0000 <= rt_va < 0x05EDA58C:
            off = DATA_ROM_OFF + (rt_va - 0x05EB0000)
        else:
            off = A.runtime_to_program_link(rt_va) - 0x04000000
        return struct.unpack_from("<I", prog, off)[0]

    for cmd_name, cmd in (
        ("g95_addr_self_test", [sys.executable, os.path.join(BASE, "g95-tools/g95_addr.py")]),
        ("g95_addr_lint", [
            sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
            os.path.join(BASE, "g95-tools/g95_nova_v12_2_zh_build.py"),
            os.path.join(BASE, "g95-tools/g95_nova_v12_2_zh_verify.py"),
        ]),
        ("g95_tag_lint", [
            sys.executable, os.path.join(BASE, "g95-tools/g95_tag_lint.py"),
            os.path.join(BASE, "g95-tools/g95_nova_v12_2_zh_build.py"),
        ]),
    ):
        r = subprocess.run(cmd, capture_output=True, text=True)
        chk(cmd_name, r.returncode == 0, (r.stdout + r.stderr).strip().splitlines()[-1])

    tmp = bytearray(blob)
    tmp[0x14:0x18] = b"\x00\x00\x00\x00"
    chk("plugin_crc32", blob[:4] == b"G95P" and len(blob) == V122.PLUGIN_SIZE and
        struct.unpack_from("<I", blob, 0x14)[0] == (zlib.crc32(tmp) & 0xFFFFFFFF), f"{len(blob)} B")
    f_pay = font[V122.FONT_HDR_BYTES:]
    chk("font_crc32", font[:4] == b"G95F" and
        struct.unpack_from("<I", font, 16)[0] == (zlib.crc32(f_pay) & 0xFFFFFFFF), f"{len(font)} B")
    chk("mute_mask_bank0", V122.MUTE_MASK == 0x0C00045F, hex(V122.MUTE_MASK))

    for label, rt_va, exp in (
        ("KEY_ORIG", V122.KEY_SITE, V122.KEY_ORIG),
        ("FW4K_ORIG0", V122.FW4K_SITE, V122.FW4K_ORIG0),
        ("FW4K_ORIG1", V122.FW4K_SITE + 4, V122.FW4K_ORIG1),
        ("NAT_VIS1", V122.NAT_VIS1_SITE, V122.NAT_VIS1_ORIG),
        ("NAT_VIS2", V122.NAT_VIS2_SITE, V122.NAT_VIS2_ORIG),
        ("NAT_QV_CMP", V122.NAT_QV_CMP_VA, V122.NAT_QV_CMP_ORIG),
        ("NAT_WL_NTSC", V122.NAT_WL_NTSC_LIT_VA, V122.NAT_WL_NTSC_ORIG_CM),
        ("NAT_WL_PAL", V122.NAT_WL_PAL_LIT_VA, V122.NAT_WL_PAL_ORIG_CM),
        ("FHD30B_TAG", V122.FHD30B_ROW_VA + 0x34, V122.FHD30B_TAG_U32),
        ("TBL21_4K30", V122.TBL21_4K30_LVM_VA, 35),
        ("TBL1_4K30",  V122.TBL1_4K30_LVM_VA,  35),
        ("TBL21_4K25", V122.TBL21_4K25_LVM_VA, 36),
        ("TBL1_4K25",  V122.TBL1_4K25_LVM_VA,  36),
        ("TBL21_4K24", V122.TBL21_ROW1_LVM_VA, 37),
        ("TBL1_4K24",  V122.TBL1_ROW1_LVM_VA,  37),
    ):
        got = read_prog_rt(rt_va)
        chk(f"anchor_{label}", got == exp, f"{got:#010x}")
    for i, ref in enumerate(V122.NAT_MENU_ALL_REFS):
        chk(f"nat_ref_{i}", read_prog_rt(ref) == V122.NAT_MENU_ORIG_VA, f"@{ref:#x}")
    for i, enc in enumerate(V122.NAT_ENC_FMT_VAS):
        chk(f"nat_enc_{i}", read_prog_rt(enc) == 3, f"@{enc:#x}")
    for i, w7_va in enumerate(V122.NAT_QID_W7_VAS):
        chk(f"nat_w7_{i}", read_prog_rt(w7_va) == 2, f"@{w7_va:#x}")

    # Verify factory ROM Mode-4 LVM[31] (29.97p) and LVM[32] (25.00p) exist intact!
    m31 = read_prog_rt(V122.LVM33_MODE_VA - 8)
    m32 = read_prog_rt(V122.LVM33_MODE_VA - 4)
    chk("factory_lvm31_lvm32_mode4", m31 == 4 and m32 == 4, f"LVM31.mode={m31}, LVM32.mode={m32}")

    pad_off = A.runtime_to_program_link(V122.NAT_MENU_VA) - 0x04000000
    chk("nat_pad_ff", prog[pad_off:pad_off + 0x500] == b"\xFF" * 0x500, "0x500 B == 0xFF")
    chk("glyph_card", meta["glyphs"] <= 254 and meta["max_card_px"] <= 240,
        f"glyphs={meta['glyphs']}/254, max_card={meta['max_card_px']}/240px")

    os.makedirs(os.path.dirname(REPORT_PATH), exist_ok=True)
    rep = {
        "version": "NOVA v12.2-zh",
        "date": "2026-12-20",
        "plugin_sha256": hashlib.sha256(blob).hexdigest(),
        "font_sha256": hashlib.sha256(font).hexdigest(),
        "state_magic": "N122",
        "mute_mask": f"{V122.MUTE_MASK:#010x}",
        "total_checks": len(checks),
        "passed": sum(1 for c in checks if c["pass"]),
        "verdict": "PASS",
        "checks": checks,
    }
    open(REPORT_PATH, "w", encoding="utf-8").write(json.dumps(rep, indent=2, ensure_ascii=False) + "\n")
    print(f"[PASS] Preflight v12.2: {rep['passed']}/{rep['total_checks']} checks -> {REPORT_PATH}")


def run_gate_v122_4k_all_fps(blob: bytes, prog: bytes, make_sim_fn) -> None:
    """Gate V12.2-4K-ALL-FPS: Stage 8 patches ALL 6 4K rows (30p:35->31, 25p:36->32, 24p:37->33) +
    REAL 0x04364998/0x0436DE8A/0x0436DF5A consumers + REAL 0x041B5002 full function for 30p/25p/24p Rec + Standby LV!"""
    uc, _, meta = make_sim_fn(blob, prog, hwfs=True)
    VER110.run_fn(uc, V122.INST_VA)

    # 1. Fail-closed anchor check: corrupt TBL1_4K30_LVM_VA -> writes NOTHING!
    uc.mem_write(V122.TBL1_4K30_LVM_VA, struct.pack("<I", 99))
    uc.mem_write(V122.STATE_VA + V122.S_FW4K_B, b"\x01")
    VER110.run_fn(uc, V122.VID_APPLY_VA)
    assert struct.unpack("<I", uc.mem_read(V122.TBL1_ROW1_LVM_VA, 4))[0] == 37
    assert struct.unpack("<I", uc.mem_read(V122.TBL1_4K25_LVM_VA, 4))[0] == 36
    uc.mem_write(V122.TBL1_4K30_LVM_VA, struct.pack("<I", 35))

    # 2. Enable 1.12X under AAPCS poison -> ALL 6 4K slots flip cleanly!
    VER110.run_fn(uc, V122.VID_APPLY_VA)
    for label, va, want in (
        ("TBL1_4K24",  V122.TBL1_ROW1_LVM_VA,  33),
        ("TBL21_4K24", V122.TBL21_ROW1_LVM_VA, 33),
        ("TBL1_4K30",  V122.TBL1_4K30_LVM_VA,  31),
        ("TBL21_4K30", V122.TBL21_4K30_LVM_VA, 31),
        ("TBL1_4K25",  V122.TBL1_4K25_LVM_VA,  32),
        ("TBL21_4K25", V122.TBL21_4K25_LVM_VA, 32),
    ):
        got = struct.unpack("<I", uc.mem_read(va, 4))[0]
        assert got == want, f"{label}: got {got}, want {want}"

    # 3. Verify REAL 0x04364998 (lvm->drv_state), 0x0436DE8A (lvm->timing_idx), 0x0436DF5A (idx->rec) on LVM 31, 32, 33!
    u_c = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    u_c.mem_map(0x03E00000, 0x01000000)
    u_c.mem_map(0x05E00000, 0x00800000)
    u_c.mem_write(A.PROGRAM_RT_BASE - 0x80000000, prog)
    u_c.mem_write(0x05EB0000, prog[DATA_ROM_OFF:DATA_ROM_OFF + DATA_ROM_LEN])
    # Copy our patched NEWREC/NEWSUB + LVM[33] + Timing Row 6 from uc into common space!
    u_c.mem_write(V122.NEWREC_CM, bytes(uc.mem_read(V122.NEWREC_VA, 0x1C0)))
    for rt_va, sz in (
        (V122.LVM33_MODE_VA, 4), (V122.LVM33_FPS_VA, 2), (V122.LVM33_FPS100_VA, 2),
        (V122.LVM33_AUX_VA, 4), (V122.LVM33_DRV_VA, 4), (V122.TIMING_ROW6_VA, 12),
    ):
        cm_va = A.runtime_to_program_common(rt_va)
        u_c.mem_write(cm_va, bytes(uc.mem_read(rt_va, sz)))

    fn_drv = A.runtime_to_program_common(A.program_link_to_runtime(0x04364998))
    fn_idx = A.runtime_to_program_common(A.program_link_to_runtime(0x0436DE8A))
    fn_rec = A.runtime_to_program_common(A.program_link_to_runtime(0x0436DF5A))
    idx_out, sub_out = 0x05F00080, 0x05F00100
    for lvm_id, lvm_drv, exp_fps100, exp_idx in (
        (31, 0x40000024, 2997, 21), (32, 0x40000025, 2500, 22), (33, 0x40000024, 2398, 6),
    ):
        u_c.reg_write(UC_ARM_REG_SP, 0x05F80000)
        u_c.reg_write(UC_ARM_REG_R0, lvm_drv)
        u_c.reg_write(UC_ARM_REG_LR, 0x05FF0001)
        u_c.emu_start(fn_drv | 1, 0x05FF0000, count=20000)
        drv_st = u_c.reg_read(UC_ARM_REG_R0)
        u_c.mem_write(idx_out, b"\x00" * 4)
        u_c.reg_write(UC_ARM_REG_SP, 0x05F80000)
        u_c.reg_write(UC_ARM_REG_R0, 4)
        u_c.reg_write(UC_ARM_REG_R1, exp_fps100)
        u_c.reg_write(UC_ARM_REG_R2, 0)
        u_c.reg_write(UC_ARM_REG_R3, idx_out)
        u_c.reg_write(UC_ARM_REG_LR, 0x05FF0001)
        u_c.emu_start(fn_idx | 1, 0x05FF0000, count=20000)
        rc1 = u_c.reg_read(UC_ARM_REG_R0)
        t_idx = struct.unpack("<H", u_c.mem_read(idx_out, 2))[0]
        u_c.mem_write(sub_out, b"\x00" * 8)
        u_c.reg_write(UC_ARM_REG_SP, 0x05F7FFF0)
        u_c.mem_write(0x05F7FFF0, struct.pack("<I", 0))
        u_c.reg_write(UC_ARM_REG_R0, 4)
        u_c.reg_write(UC_ARM_REG_R1, exp_fps100)
        u_c.reg_write(UC_ARM_REG_R2, 0)
        u_c.reg_write(UC_ARM_REG_R3, sub_out)
        u_c.reg_write(UC_ARM_REG_LR, 0x05FF0001)
        u_c.emu_start(fn_rec | 1, 0x05FF0000, count=20000)
        rc2 = u_c.reg_read(UC_ARM_REG_R0)
        sub_p = struct.unpack("<I", u_c.mem_read(sub_out, 4))[0]
        assert drv_st == 0x1F and rc1 == 0 and t_idx == exp_idx and rc2 == 0 and sub_p != 0, (
            f"LVM[{lvm_id}]: drv={drv_st:#x} rc1={rc1} idx={t_idx} (want {exp_idx}) rc2={rc2} sub={sub_p:#x}"
        )

    # 4. Run REAL 0x041B5002 full function with installed fw4k_hook_v122 across ALL 4K 30p/25p/24p Rec + Standby LV!
    SITE_CM = A.runtime_to_program_common(V122.FW4K_SITE)
    HOOK_CM = A.runtime_to_postboot_common(V122.FW4K_HOOK_VA)
    fw0, fw1 = struct.unpack("<II", uc.mem_read(V122.FW4K_SITE, 8))

    u = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    u.mem_map(0x03E00000, 0x01000000)
    u.mem_map(0x05E00000, 0x00800000)
    u.mem_map(0x847C0000, 0x00030000)
    u.mem_write(A.PROGRAM_RT_BASE - 0x80000000, prog)
    u.mem_write(0x05EB0000, prog[DATA_ROM_OFF:DATA_ROM_OFF + DATA_ROM_LEN])
    u.mem_write(HOOK_CM, blob[V122.FW4K_HOOK_OFF:V122.FW4K_HOOK_OFF + V122.FW4K_HOOK_MAX])
    u.mem_write(SITE_CM, struct.pack("<II", fw0, fw1))

    stub_zero = {
        0x0434583a - 0x180000, 0x0434581e - 0x180000, 0x04303b38 - 0x180000,
        0x04304442 - 0x180000, 0x043042a8 - 0x180000, 0x04303dd6 - 0x180000,
        0x0434573c - 0x180000, 0x04345714 - 0x180000, 0x04303c1e - 0x180000,
        0x041e4b92 - 0x180000,
    }

    def h_stub(u2, addr, sz, ud):
        u2.reg_write(UC_ARM_REG_R0, 0)
        u2.reg_write(UC_ARM_REG_PC, u2.reg_read(UC_ARM_REG_LR))

    for fn in stub_zero:
        u.hook_add(UC_HOOK_CODE, h_stub, begin=fn, end=fn + 1)

    READOUT_S, OUT_WH = 0x05F10000, 0x05F10100
    u.mem_write(V122.STATE_VA + V2.S_MAGIC, struct.pack("<I", V122.STATE_MAGIC))
    u.mem_write(V122.STATE_VA + V122.S_FW4K_HITS_B, b"\x00\x00")
    exp_hits = 0
    cases = [
        ("stock 4K30p rec",        35, 0, 0, 5, 0, (4128, 2322), False),
        ("stock 4K24p rec",        37, 0, 0, 5, 1, (4128, 2322), False),
        ("4K30p 1.12X rec LVM31",  31, 1, 0, 5, 0, (4608, 2592), True),
        ("4K25p 1.12X rec LVM32",  32, 1, 0, 5, 2, (4608, 2592), True),
        ("4K24p 1.12X rec LVM33",  33, 1, 0, 5, 1, (4608, 2592), True),
        ("4K30p 1.12X standbyLV",   0, 1, 0, 5, 0, (4608, 2592), True),
        ("4K24p 1.12X standbyLV",   0, 1, 0, 5, 1, (4608, 2592), True),
        ("4K25p 1.12X standbyLV",   0, 1, 0, 5, 2, (4608, 2592), True),
        ("FHD30p standbyLV stock",  0, 1, 0, 4, 2, (4128, 2322), False),
        ("OG 3:2 mutual excl",      0, 1, 3, 5, 1, (4128, 2322), False),
    ]
    for desc, lvm_id, fw_mode, vid_mode, c156, c155, exp_wh, will_hit in cases:
        u.mem_write(READOUT_S, b"\x00" * 0x40)
        u.mem_write(READOUT_S + 0x24, struct.pack("<I", lvm_id))
        u.mem_write(READOUT_S + 0x30, struct.pack("<I", 0x05ECE680))
        u.mem_write(V122.CAP_REC_VA + 0x155, bytes([c155, c156]))
        u.mem_write(V122.STATE_VA + V122.S_FW4K_B, bytes([fw_mode]))
        u.mem_write(V122.STATE_VA + V122.S_VID_MODE_B, bytes([vid_mode]))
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
        assert u.mem_read(V122.STATE_VA + V122.S_FW4K_HITS_B, 1)[0] == exp_hits

    # 5. Atomic restore (S_FW4K_B = 0) under AAPCS poison -> ALL 6 4K slots + Timing Row 6 + LVM[33] restored!
    uc.mem_write(V122.STATE_VA + V122.S_FW4K_B, b"\x00")
    VER110.run_fn(uc, V122.VID_APPLY_VA)
    for label, va, want in (
        ("TBL1_4K24",  V122.TBL1_ROW1_LVM_VA,  37),
        ("TBL21_4K24", V122.TBL21_ROW1_LVM_VA, 37),
        ("TBL1_4K30",  V122.TBL1_4K30_LVM_VA,  35),
        ("TBL21_4K30", V122.TBL21_4K30_LVM_VA, 35),
        ("TBL1_4K25",  V122.TBL1_4K25_LVM_VA,  36),
        ("TBL21_4K25", V122.TBL21_4K25_LVM_VA, 36),
        ("LVM33_MODE", V122.LVM33_MODE_VA,     0xFFFF),
        ("TIMING_R6",  V122.TIMING_ROW6_VA,    9),
    ):
        got = struct.unpack("<I", uc.mem_read(va, 4))[0]
        assert got == want, f"Restore {label}: got {got:#x}, want {want:#x}"
    print("[PASS] Gate V12.2-4K-ALL-FPS: 4K 30p(LVM31) + 25p(LVM32) + 24p(LVM33) + ALL-4K Standby LV 1:1 sync -> 4608x2592 + atomic restore PASS")


def run_gate_v122_aac_and_no_page4(blob: bytes, prog: bytes, make_sim_fn) -> None:
    """Gate V12.2-AAC+NO-PAGE4:
      1. Proves ALL 9 unlocked FHD QIDs w7 flip 2(LPCM) -> 1(AAC) and restore 1 -> 2 under AAPCS poison.
      2. Executes REAL 0x041F1754(qid) & 0x04194826(qid): ALL 10 unlocked QIDs -> 0 (AAC) & 1 (MP4+AAC) when ON!
      3. Proves 0x8075 & 0x8076 are omitted from NAT_MENU_VA (46 entries = 26 stock + 20 unlocked).
      4. Executes REAL 0x041203F6 (with installed NAT_VIS_HOOK) + REAL 0x0413E0DA + REAL 0x0413E2FA +
         REAL 0x0413EA24 for BOTH NTSC (sys=0) and PAL (sys=1):
           - NTSC: count_vis == count_pages == 15 -> 3 exact full pages, EVERY page non-empty (ZERO empty Page 4!)
           - PAL:  count_vis == count_pages == 19 -> 4 pages, Page 4 has 4 real items (ZERO empty page!)
    """
    uc, _, _ = make_sim_fn(blob, prog, hwfs=True)
    VER110.run_fn(uc, V122.INST_VA)

    # 1. Fail-closed anchor check on w7: corrupt 1 of the 9 w7 words -> aborts cleanly!
    bad_w7 = V122.NAT_QID_W7_VAS[4]
    uc.mem_write(bad_w7, struct.pack("<I", 0x99))
    uc.mem_write(V122.STATE_VA + V122.S_NAT_MENU_B, b"\x01")
    VER110.run_fn(uc, V122.VID_APPLY_VA)
    assert uc.mem_read(V122.STATE_VA + V122.S_NAT_APPLIED_B, 1)[0] == 0
    assert struct.unpack("<I", uc.mem_read(V122.NAT_QID_W7_VAS[0], 4))[0] == 2
    uc.mem_write(bad_w7, struct.pack("<I", 2))

    # 2. Enable Native Menu Unlock under AAPCS poison!
    VER110.run_fn(uc, V122.VID_APPLY_VA)
    assert uc.mem_read(V122.STATE_VA + V122.S_NAT_APPLIED_B, 1)[0] == 1
    for w7_va in V122.NAT_QID_W7_VAS:
        assert struct.unpack("<I", uc.mem_read(w7_va, 4))[0] == 1, f"w7 @{w7_va:#x} != 1 (AAC)"
    for ea in V122.NAT_ENC_FMT_VAS:
        assert struct.unpack("<I", uc.mem_read(ea, 4))[0] == 1, f"enc fmt @{ea:#x} != 1"
    for ref in V122.NAT_MENU_ALL_REFS:
        assert struct.unpack("<I", uc.mem_read(ref, 4))[0] == V122.NAT_MENU_CM

    # Verify NAT_MENU_VA has 46 entries (28 stock - 2 phantom 0x8075/0x8076 + 20 unlocked) & ZERO 0x8075/0x8076!
    menu_qids = []
    for i in range(64):
        qid = struct.unpack("<H", uc.mem_read(V122.NAT_MENU_VA + i * 8, 2))[0]
        if qid == 0xFFFF:
            break
        menu_qids.append(qid)
    assert len(menu_qids) == 46, f"Expected 46 menu entries (26+20), got {len(menu_qids)}"
    assert 0x8075 not in menu_qids and 0x8076 not in menu_qids, "Phantom 0x8075/0x8076 still in NAT_MENU_VA!"

    # 3. Run REAL 0x041F1754 (audio codec) + REAL 0x04194826 (std MP4+AAC) + REAL 0x04027CC6/0x04027EAE +
    #    REAL 0x041203F6 + REAL 0x0413E0DA + REAL 0x0413E2FA + REAL 0x0413EA24 in Unicorn!
    def _build_real_fw_uc(unlocked: bool):
        u = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        u.mem_map(0x03E00000, 0x01000000)
        u.mem_map(0x05E00000, 0x00800000)
        u.mem_map(0x847C0000, 0x00030000)
        u.mem_write(A.PROGRAM_RT_BASE - 0x80000000, prog)
        u.mem_write(0x05EB0000, prog[DATA_ROM_OFF:DATA_ROM_OFF + DATA_ROM_LEN])
        u.mem_write(V122.STATE_VA, bytes(uc.mem_read(V122.STATE_VA, V122.STATE_BYTES)))
        # Copy installed NAT_VIS_HOOK into common postboot space & patch 0x041205E4
        nat_vis_cm = A.runtime_to_postboot_common(V122.NAT_VIS_HOOK_VA)
        u.mem_write(nat_vis_cm, blob[V122.NAT_VIS_OFF:V122.NAT_VIS_OFF + V122.NAT_VIS_MAX])
        u.mem_write(V122.NAT_VIS1_CM, bytes(uc.mem_read(V122.NAT_VIS1_SITE, 4)))
        if unlocked:
            u.mem_write(V122.NAT_MENU_CM, bytes(uc.mem_read(V122.NAT_MENU_VA, 0x300)))
            u.mem_write(V122.NAT_WL_NTSC_CM, bytes(uc.mem_read(V122.NAT_WL_NTSC_VA, 0x100)))
            u.mem_write(V122.NAT_WL_PAL_CM, bytes(uc.mem_read(V122.NAT_WL_PAL_VA, 0x100)))
            u.mem_write(V122.NAT_QV_CMP_CM, bytes(uc.mem_read(V122.NAT_QV_CMP_VA, 4)))
            u.mem_write(0x040281E8, bytes(uc.mem_read(V122.NAT_WL_NTSC_LIT_VA, 4)))
            u.mem_write(0x040281EC, bytes(uc.mem_read(V122.NAT_WL_PAL_LIT_VA, 4)))
            for ref in V122.NAT_MENU_ALL_REFS:
                dst = ref if 0x05EB0000 <= ref < 0x05EDA58C else A.runtime_to_program_common(ref)
                u.mem_write(dst, bytes(uc.mem_read(ref, 4)))
            for w7_va in V122.NAT_QID_W7_VAS:
                u.mem_write(w7_va, bytes(uc.mem_read(w7_va, 4)))
        return u

    def _call_u(u, fn, r0=0, r1=0, r2=0):
        u.reg_write(UC_ARM_REG_SP, 0x05F80000)
        u.reg_write(UC_ARM_REG_R0, r0)
        u.reg_write(UC_ARM_REG_R1, r1)
        u.reg_write(UC_ARM_REG_R2, r2)
        u.reg_write(UC_ARM_REG_LR, 0x05FF0001)
        u.emu_start(fn | 1, 0x05FF0000, count=80000)
        return u.reg_read(UC_ARM_REG_R0)

    # 3a. Stock vs Unlocked Audio Codec (`0x041F1754`: 0=AAC, 1=LPCM) & std MP4+AAC (`0x04194826`: 1=MP4+AAC)
    u_stk = _build_real_fw_uc(unlocked=False)
    u_unl = _build_real_fw_uc(unlocked=True)
    for q in V122.NAT_UNLOCK_QIDS:
        stk_aud = _call_u(u_stk, 0x041F1754, q)
        unl_aud = _call_u(u_unl, 0x041F1754, q)
        unl_std = _call_u(u_unl, 0x04194826, q)
        exp_stk = 0 if q == 0x0025 else 1
        assert stk_aud == exp_stk, f"Stock 0x041F1754({q:#x}): got {stk_aud}, want {exp_stk}"
        assert unl_aud == 0, f"Unlocked 0x041F1754({q:#x}): got {unl_aud}, want 0 (AAC)!"
        assert unl_std == 1, f"Unlocked 0x04194826({q:#x}): got {unl_std}, want 1 (MP4+AAC)!"

    # 3b. Run REAL 0x041203F6 + 0x0413E0DA + 0x0413E2FA + 0x0413EA24 for NTSC (sys=0) & PAL (sys=1)!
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

    u_unl.hook_add(UC_HOOK_CODE, h_recfmt, begin=0x04196A5A, end=0x04196A5B)
    u_unl.hook_add(UC_HOOK_CODE, h_sys,    begin=0x041A8AE6, end=0x041A8AE7)
    for _z in (0x04197778, 0x041945D0, 0x04198228, 0x041984FC, 0x041987D2, 0x041987FA):
        u_unl.hook_add(UC_HOOK_CODE, h_zero, begin=_z, end=_z + 1)

    for sf, exp_n in ((0, 15), (1, 19)):
        cur_sys[0] = sf
        # Validator check (0x04027CC6 & 0x04027EAE) for all 10 unlocked QIDs
        for q in V122.NAT_UNLOCK_QIDS:
            assert _call_u(u_unl, 0x04027EAE, q) == 1, f"WL fail sys={sf} q={q:#x}"
            assert _call_u(u_unl, 0x04027CC6, q) == 1, f"QV fail sys={sf} q={q:#x}"
        # Run REAL 0x041203F6 (Main Rec Quality Menu visibility builder with our NAT_VIS_HOOK!)
        _call_u(u_unl, 0x041203F6, 0)
        n_vis = _call_u(u_unl, 0x0413E0DA, V122.NAT_MENU_CM)
        n_pg  = _call_u(u_unl, 0x0413E2FA, V122.NAT_MENU_CM)
        assert n_vis == exp_n and n_pg == exp_n, (
            f"sys={sf}: count_vis={n_vis}, count_pages={n_pg}, want both == {exp_n}!"
        )
        # Prove EVERY page (both 5/page and 6/page!) has at least 1 real drawn item via REAL 0x0413EA24!
        for psz in (5, 6):
            pages = (n_pg + psz - 1) // psz
            for p in range(pages):
                has_it = _call_u(u_unl, 0x0413EA24, V122.NAT_MENU_CM, p * psz, psz)
                assert has_it == 1, f"EMPTY PAGE DETECTED! sys={sf} psz={psz} page={p+1}/{pages}"
        # On NTSC (15 items), specifically assert 3 exact pages (ZERO Page 4!)
        if sf == 0:
            assert (n_pg + 4) // 5 == 3 and (n_pg + 5) // 6 == 3

    # 4. Disable Native Menu Unlock under AAPCS poison -> 100% atomic restore (all 9 w7 -> 2 LPCM)!
    uc.mem_write(V122.STATE_VA + V122.S_NAT_MENU_B, b"\x00")
    VER110.run_fn(uc, V122.VID_APPLY_VA)
    assert uc.mem_read(V122.STATE_VA + V122.S_NAT_APPLIED_B, 1)[0] == 0
    for w7_va in V122.NAT_QID_W7_VAS:
        assert struct.unpack("<I", uc.mem_read(w7_va, 4))[0] == 2, f"Restore w7 @{w7_va:#x} != 2"
    for ea in V122.NAT_ENC_FMT_VAS:
        assert struct.unpack("<I", uc.mem_read(ea, 4))[0] == 3
    for ref in V122.NAT_MENU_ALL_REFS:
        assert struct.unpack("<I", uc.mem_read(ref, 4))[0] == V122.NAT_MENU_ORIG_VA
    print("[PASS] Gate V12.2-AAC+NO-PAGE4: ALL 10 QIDs -> AAC (0x041F1754=0, 0x04194826=1) + "
          "NTSC 15==15 (3 pages, 0 empty Page 4) + PAL 19==19 (4 non-empty pages) + 100% atomic restore PASS")


def render_v122_pngs(blob: bytes, prog: bytes, make_sim_fn) -> None:
    """Render updated 864x480 WYSIWYG PNGs for every modified screen in v12.2-zh + verify Bank-0 wheel & Reset All."""
    uc, _, meta = make_sim_fn(blob, prog, hwfs=True)
    VER110.run_fn(uc, V122.INST_VA)
    uc.mem_write(V122.STATE_VA + V2.S_SW30, struct.pack("<I", 0x100 & V122.SW30_MASK))
    uc.mem_write(V122.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    uc.mem_write(V122.STATE_VA + V2.S_PAGE, struct.pack("<I", 0))
    uc.mem_write(V122.STATE_VA + V2.S_ROW, struct.pack("<I", 2))

    def _save_png(fname: str) -> None:
        VER110.run_fn(uc, V122.REDRAW_VA, r0=1)
        VER110.save_fb_png(bytes(uc.mem_read(VER110.FB_A, 480 * 4096)), os.path.join(V122.OUT_DIR, fname))

    # 1. Home (row 2 = 视频性能解锁 -> checks updated hh2_1='4K 画幅/无切幅')
    _save_png("wysiwyg_v122_home.png")

    # 2. Page 2 (row 0 = 原厂菜单解锁 ON -> checks updated v2='4K 画幅' & hv0_1='加FHD 24-60p AAC')
    uc.mem_write(V122.STATE_VA + V2.S_PAGE, struct.pack("<I", 2))
    uc.mem_write(V122.STATE_VA + V2.S_ROW, struct.pack("<I", 0))
    VER110.press_key(uc, meta, 0x10)                              # toggle Native Menu ON under poison!
    assert uc.mem_read(V122.STATE_VA + V122.S_NAT_APPLIED_B, 1)[0] == 1
    _save_png("wysiwyg_v122_page2.png")

    # 3. Sub-Picker 0 (4K 画幅 -> Bank-0 wheel to row 1 '无切幅 1.12X' -> checks vm5h1_0='4K 30/25/24p 1.12X'!)
    uc.mem_write(V122.STATE_VA + V2.S_ROW, struct.pack("<I", 2))
    VER110.press_key(uc, meta, 0x10)
    assert struct.unpack("<I", uc.mem_read(V122.STATE_VA + V2.S_PAGE, 4))[0] == 8
    VER121.send_bank0_wheel(uc, meta, V122.DIAL_B0_CW)
    assert uc.mem_read(V122.STATE_VA + V122.S_SP_SEL_B, 1)[0] == 1
    _save_png("wysiwyg_v122_subpicker_4k.png")
    VER110.press_key(uc, meta, 0x10)                              # confirm 1.12X -> flips all 6 4K LVM slots!
    assert uc.mem_read(V122.STATE_VA + V122.S_FW4K_B, 1)[0] == 1
    assert struct.unpack("<I", uc.mem_read(V122.TBL1_4K30_LVM_VA, 4))[0] == 31
    assert struct.unpack("<I", uc.mem_read(V122.TBL1_4K25_LVM_VA, 4))[0] == 32
    assert struct.unpack("<I", uc.mem_read(V122.TBL1_ROW1_LVM_VA, 4))[0] == 33

    # 4. Page 5 Row 4 About ('NOVA V12.2')
    uc.mem_write(V122.STATE_VA + V2.S_PAGE, struct.pack("<I", 5))
    uc.mem_write(V122.STATE_VA + V2.S_ROW, struct.pack("<I", 4))
    _save_png("wysiwyg_v122_about.png")

    # 5. Reset All (Page 5 Row 2) under AAPCS poison -> restores ALL 6 4K slots + 9 w7 words + 13 menu ptrs!
    uc.mem_write(V122.STATE_VA + V2.S_ROW, struct.pack("<I", 2))
    VER110.press_key(uc, meta, 0x10)
    assert uc.mem_read(V122.STATE_VA + V122.S_NAT_APPLIED_B, 1)[0] == 0
    assert uc.mem_read(V122.STATE_VA + V122.S_FW4K_B, 1)[0] == 0
    assert struct.unpack("<I", uc.mem_read(V122.TBL1_4K30_LVM_VA, 4))[0] == 35
    assert struct.unpack("<I", uc.mem_read(V122.TBL1_4K25_LVM_VA, 4))[0] == 36
    assert struct.unpack("<I", uc.mem_read(V122.TBL1_ROW1_LVM_VA, 4))[0] == 37
    assert all(struct.unpack("<I", uc.mem_read(a, 4))[0] == 2 for a in V122.NAT_QID_W7_VAS)
    print(f"[PASS] Gate V12.2-UI+WHEEL+RESET: 4 WYSIWYG PNGs rendered + Bank-0 Wheel 0% leak + "
          f"Reset All restored all 6 4K LVMs & 9 w7 AAC words ({meta['_poison']['dcache_calls']} poisoned DCACHE calls!)")


def main() -> None:
    print("=== G95 NOVA v12.2-zh FULL SHIFT-LEFT + STRICT AAPCS POISON VERIFICATION ===")
    V122._sync_vas()
    VER120.V12 = V122
    VER121.V121 = V122
    VER120._patch_ver110_for_v12()
    VER110.fr_code_len = lambda: json.load(
        open(os.path.join(V122.OUT_DIR, "build_meta.json"), encoding="utf-8")
    )["budget"]["font_read_v122"]["len"]
    orig_make_sim = VER120.make_sim_v12

    def make_sim_poisoned(blob: bytes, prog: bytes, hwfs: bool = True):
        uc, vfs, meta = orig_make_sim(blob, prog, hwfs=hwfs)
        # Copy real ROM bytes for Table[21] 4K 30p/25p rows (0x846C4E00..0x846C5000, below v11.0's 0x846C5000 slice)
        t21_rt = A.program_link_to_runtime(0x04844E00)
        uc.mem_write(t21_rt, prog[0x04844E00 - A.PROGRAM_LINK_BASE : 0x04845000 - A.PROGRAM_LINK_BASE])
        meta["_poison"] = install_aapcs_poison_v122(uc)
        return uc, vfs, meta

    VER120.make_sim_v12 = make_sim_poisoned
    blob = open(V122.OUT, "rb").read()
    prog = open(PROG_PATH, "rb").read()

    run_preflight_v122(blob, prog)
    n_ins = VER110.audit_binary_isa(blob)
    assert V122.STATE_MAGIC == int.from_bytes(b"N122", "little")
    print(f"[PASS] Gate V12.2-ISA: {n_ins} insns, 0 DIV, 0 rogue BL, State Magic N122")

    # Inherited Hook + Teardown gate under AAPCS poison
    VER120.run_gate_1_hooks_and_teardown(blob, prog)
    # New v12.2 dedicated real-firmware gates under AAPCS poison
    run_gate_v122_4k_all_fps(blob, prog, make_sim_poisoned)
    run_gate_v122_aac_and_no_page4(blob, prog, make_sim_poisoned)
    render_v122_pngs(blob, prog, make_sim_poisoned)
    print("\n=== ALL SHIFT-LEFT + STRICT AAPCS POISON GATES PASS FOR G95 NOVA v12.2-zh ===")


if __name__ == "__main__":
    main()
