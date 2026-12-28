#!/usr/bin/env python3
"""Full Shift-Left Verification + Strict AAPCS Poison + Real-Firmware Gates for NOVA v12.3-zh.

Verifies ALL 3 v12.3 practical-release upgrades under PERMANENT strict AAPCS `r0-r3, r12` poison:
  1. Preflight (`research/preflight/nova_v12_3_zh_2026-12-20.json`):
     - g95_addr, g95_addr_lint, g95_tag_lint, plugin/font CRC32, MUTE_MASK=0x0C00045F,
       all 10 hooks, 13 menu ptrs, 7 enc fmt words, 7 `.data` w7 words, postboot1 UTF-16LE "LPCM" anchor,
       4K 25p/24p LVM anchors (36/36/37/37), factory Mode-4 LVM[32].
  2. Gate V12.3-4K-SAFE (REAL `0x041B5002` + REAL `0x04364998`/`0x0436DE8A`/`0x0436DF5A`):
     - Proves `1.12X` patches ONLY `4K 25p (36->32)` & `4K 24p (37->33)`, leaving `4K 30p (35)` 100% untouched!
     - Proves REAL `0x041B5002` widens `4K 25p` (`lvm=32`, Standby `c155=3`) & `4K 24p` (`lvm=33`, Standby `c155=1`)
       to `4608x2592`, while `4K 30p` (`lvm=35`, Standby `c155=4`) & FHD stay 100% stock `4128x2322`!
  3. Gate V12.3-AAC+3PAGES (REAL `0x041F1754`, `0x04194826`, `0x04027CC6`, `0x04027EAE`, `0x041203F6`,
     `0x0413E0DA`, `0x0413E2FA`, `0x0413EA24`):
     - Proves fail-closed anchor on postboot1 `"LPCM"` (`0x84A36258`), patches `"LPCM\\0" -> "AAC\\0"` when ON,
       atomically restores `"LPCM\\0"` when OFF!
     - Proves icon-less `0x0056` & `0x0068` and phantom `0x8075` & `0x8076` are ALL absent (`42` menu entries),
       yielding **EXACTLY 3/3 clean pages** on PAL/Dual (`17==17`, 6+6+5) AND NTSC (`13==13`, 6+6+1) — ZERO Page 4!
  4. Gate V12.3-UI+WHEEL+RESET:
     - Bank-0 Control Wheel 0% leak + renders updated 864x480 WYSIWYG PNGs + Reset All restores EVERYTHING!
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
import sys
import zlib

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
import g95_nova_v12_3_zh_build as V123                            # noqa: E402

PROG_PATH = VER120.PROG_PATH
PB_PATH = os.path.join(BASE, "firmware/decoded/05_postboot1.bin")
DATA_ROM_OFF = VER120.DATA_ROM_OFF
DATA_ROM_LEN = VER120.DATA_ROM_LEN
REPORT_PATH = os.path.join(BASE, "research/preflight/nova_v12_3_zh_2026-12-20.json")


def install_aapcs_poison_v123(uc) -> dict:
    stats = {"dcache_calls": 0, "helper_calls": 0}

    def h_poison(u, addr, sz, ud):
        if addr in (V123.DCACHE_CLEAN, V123.DCACHE_CLEAN_INV):
            stats["dcache_calls"] += 1
        else:
            stats["helper_calls"] += 1
        u.reg_write(UC_ARM_REG_R0, 0xDEAD0000)
        u.reg_write(UC_ARM_REG_R1, 0xDEAD0001)
        u.reg_write(UC_ARM_REG_R2, 0xDEAD0002)
        u.reg_write(UC_ARM_REG_R3, 0x00000002)
        u.reg_write(UC_ARM_REG_R12, 0xDEAD000C)

    for fn in (V123.DCACHE_CLEAN, V123.DCACHE_CLEAN_INV, V123.HELPER_VA):
        uc.hook_add(UC_HOOK_CODE, h_poison, begin=fn, end=fn + 1)
    return stats


def run_preflight_v123(blob: bytes, prog: bytes, pb: bytes) -> None:
    font = open(V123.OUT_FONT, "rb").read()
    meta = json.load(open(os.path.join(V123.OUT_DIR, "build_meta.json"), encoding="utf-8"))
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
            os.path.join(BASE, "g95-tools/g95_nova_v12_3_zh_build.py"),
            os.path.join(BASE, "g95-tools/g95_nova_v12_3_zh_verify.py"),
        ]),
        ("g95_tag_lint", [
            sys.executable, os.path.join(BASE, "g95-tools/g95_tag_lint.py"),
            os.path.join(BASE, "g95-tools/g95_nova_v12_3_zh_build.py"),
        ]),
    ):
        r = subprocess.run(cmd, capture_output=True, text=True)
        chk(cmd_name, r.returncode == 0, (r.stdout + r.stderr).strip().splitlines()[-1])

    tmp = bytearray(blob)
    tmp[0x14:0x18] = b"\x00\x00\x00\x00"
    chk("plugin_crc32", blob[:4] == b"G95P" and len(blob) == V123.PLUGIN_SIZE and
        struct.unpack_from("<I", blob, 0x14)[0] == (zlib.crc32(tmp) & 0xFFFFFFFF), f"{len(blob)} B")
    f_pay = font[V123.FONT_HDR_BYTES:]
    chk("font_crc32", font[:4] == b"G95F" and
        struct.unpack_from("<I", font, 16)[0] == (zlib.crc32(f_pay) & 0xFFFFFFFF), f"{len(font)} B")
    chk("mute_mask_bank0", V123.MUTE_MASK == 0x0C00045F, hex(V123.MUTE_MASK))

    for label, rt_va, exp in (
        ("KEY_ORIG", V123.KEY_SITE, V123.KEY_ORIG),
        ("FW4K_ORIG0", V123.FW4K_SITE, V123.FW4K_ORIG0),
        ("FW4K_ORIG1", V123.FW4K_SITE + 4, V123.FW4K_ORIG1),
        ("NAT_VIS1", V123.NAT_VIS1_SITE, V123.NAT_VIS1_ORIG),
        ("NAT_VIS2", V123.NAT_VIS2_SITE, V123.NAT_VIS2_ORIG),
        ("NAT_QV_CMP", V123.NAT_QV_CMP_VA, V123.NAT_QV_CMP_ORIG),
        ("NAT_WL_NTSC", V123.NAT_WL_NTSC_LIT_VA, V123.NAT_WL_NTSC_ORIG_CM),
        ("NAT_WL_PAL", V123.NAT_WL_PAL_LIT_VA, V123.NAT_WL_PAL_ORIG_CM),
        ("FHD30B_TAG", V123.FHD30B_ROW_VA + 0x34, V123.FHD30B_TAG_U32),
        ("TBL21_4K25", V123.TBL21_4K25_LVM_VA, 36),
        ("TBL1_4K25",  V123.TBL1_4K25_LVM_VA,  36),
        ("TBL21_4K24", V123.TBL21_ROW1_LVM_VA, 37),
        ("TBL1_4K24",  V123.TBL1_ROW1_LVM_VA,  37),
    ):
        got = read_prog_rt(rt_va)
        chk(f"anchor_{label}", got == exp, f"{got:#010x}")
    for i, ref in enumerate(V123.NAT_MENU_ALL_REFS):
        chk(f"nat_ref_{i}", read_prog_rt(ref) == V123.NAT_MENU_ORIG_VA, f"@{ref:#x}")
    for i, enc in enumerate(V123.NAT_ENC_FMT_VAS):
        chk(f"nat_enc_{i}", read_prog_rt(enc) == 3, f"@{enc:#x}")
    for i, w7_va in enumerate(V123.NAT_QID_W7_VAS):
        chk(f"nat_w7_{i}", read_prog_rt(w7_va) == 2, f"@{w7_va:#x}")
    lp_w0, lp_w1 = struct.unpack_from("<2I", pb, V123.NAT_LPCM_STR_OFF)
    chk("postboot_lpcm_anchor", (lp_w0, lp_w1) == (V123.NAT_LPCM_ORIG_W0, V123.NAT_LPCM_ORIG_W1),
        f"{lp_w0:#010x},{lp_w1:#010x}")
    m32 = read_prog_rt(V123.LVM33_MODE_VA - 4)
    chk("factory_lvm32_mode4", m32 == 4, f"LVM32.mode={m32}")
    chk("iconless_qids_dropped", 0x0056 not in V123.NAT_UNLOCK_QIDS and 0x0068 not in V123.NAT_UNLOCK_QIDS,
        f"n_qids={len(V123.NAT_UNLOCK_QIDS)}")
    chk("glyph_card", meta["glyphs"] <= 254 and meta["max_card_px"] <= 240,
        f"glyphs={meta['glyphs']}/254, max_card={meta['max_card_px']}/240px")

    os.makedirs(os.path.dirname(REPORT_PATH), exist_ok=True)
    rep = {
        "version": "NOVA v12.3-zh",
        "date": "2026-12-20",
        "plugin_sha256": hashlib.sha256(blob).hexdigest(),
        "font_sha256": hashlib.sha256(font).hexdigest(),
        "state_magic": "N123",
        "mute_mask": f"{V123.MUTE_MASK:#010x}",
        "total_checks": len(checks),
        "passed": sum(1 for c in checks if c["pass"]),
        "verdict": "PASS",
        "checks": checks,
    }
    open(REPORT_PATH, "w", encoding="utf-8").write(json.dumps(rep, indent=2, ensure_ascii=False) + "\n")
    print(f"[PASS] Preflight v12.3: {rep['passed']}/{rep['total_checks']} checks -> {REPORT_PATH}")


def run_gate_v123_4k_safe(blob: bytes, prog: bytes, make_sim_fn) -> None:
    """Gate V12.3-4K-SAFE: 4K 25p (LVM 32) + 4K 24p (LVM 33) ONLY -> 4608x2592; 4K 30p (LVM 35, fps_c=4) 100% stock!"""
    uc, _, _ = make_sim_fn(blob, prog, hwfs=True)
    VER110.run_fn(uc, V123.INST_VA)

    # Enable 1.12X under AAPCS poison -> ONLY 24p & 25p flip; 4K 30p MUST STAY 35!
    uc.mem_write(V123.STATE_VA + V123.S_FW4K_B, b"\x01")
    VER110.run_fn(uc, V123.VID_APPLY_VA)
    for label, va, want in (
        ("TBL1_4K24",  V123.TBL1_ROW1_LVM_VA,  33),
        ("TBL21_4K24", V123.TBL21_ROW1_LVM_VA, 33),
        ("TBL1_4K25",  V123.TBL1_4K25_LVM_VA,  32),
        ("TBL21_4K25", V123.TBL21_4K25_LVM_VA, 32),
        ("TBL1_4K30_UNTOUCHED",  V123.TBL1_4K30_LVM_VA,  35),
        ("TBL21_4K30_UNTOUCHED", V123.TBL21_4K30_LVM_VA, 35),
    ):
        got = struct.unpack("<I", uc.mem_read(va, 4))[0]
        assert got == want, f"{label}: got {got}, want {want}"

    # Verify REAL 0x041B5002 with installed fw4k_hook_v123!
    SITE_CM = A.runtime_to_program_common(V123.FW4K_SITE)
    HOOK_CM = A.runtime_to_postboot_common(V123.FW4K_HOOK_VA)
    fw0, fw1 = struct.unpack("<II", uc.mem_read(V123.FW4K_SITE, 8))

    u = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    u.mem_map(0x03E00000, 0x01000000)
    u.mem_map(0x05E00000, 0x00800000)
    u.mem_map(0x847C0000, 0x00030000)
    u.mem_write(A.PROGRAM_RT_BASE - 0x80000000, prog)
    u.mem_write(0x05EB0000, prog[DATA_ROM_OFF:DATA_ROM_OFF + DATA_ROM_LEN])
    u.mem_write(HOOK_CM, blob[V123.FW4K_HOOK_OFF:V123.FW4K_HOOK_OFF + V123.FW4K_HOOK_MAX])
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
    u.mem_write(V123.STATE_VA + V2.S_MAGIC, struct.pack("<I", V123.STATE_MAGIC))
    u.mem_write(V123.STATE_VA + V123.S_FW4K_HITS_B, b"\x00\x00")
    exp_hits = 0
    # Real fps_c values verified from 0x05EC88EC: 24p=1, 25p=3, 30p=4!
    cases = [
        ("4K30p rec STOCK LVM35",   35, 1, 0, 5, 4, (4128, 2322), False),
        ("4K30p standbyLV STOCK",    0, 1, 0, 5, 4, (4128, 2322), False),
        ("4K25p 1.12X rec LVM32",   32, 1, 0, 5, 3, (4608, 2592), True),
        ("4K24p 1.12X rec LVM33",   33, 1, 0, 5, 1, (4608, 2592), True),
        ("4K25p 1.12X standbyLV",    0, 1, 0, 5, 3, (4608, 2592), True),
        ("4K24p 1.12X standbyLV",    0, 1, 0, 5, 1, (4608, 2592), True),
        ("FHD30p standbyLV STOCK",   0, 1, 0, 4, 4, (4128, 2322), False),
        ("OG 3:2 mutual excl",       0, 1, 3, 5, 1, (4128, 2322), False),
    ]
    for desc, lvm_id, fw_mode, vid_mode, c156, c155, exp_wh, will_hit in cases:
        u.mem_write(READOUT_S, b"\x00" * 0x40)
        u.mem_write(READOUT_S + 0x24, struct.pack("<I", lvm_id))
        u.mem_write(READOUT_S + 0x30, struct.pack("<I", 0x05ECE680))
        u.mem_write(V123.CAP_REC_VA + 0x155, bytes([c155, c156]))
        u.mem_write(V123.STATE_VA + V123.S_FW4K_B, bytes([fw_mode]))
        u.mem_write(V123.STATE_VA + V123.S_VID_MODE_B, bytes([vid_mode]))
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
        assert u.mem_read(V123.STATE_VA + V123.S_FW4K_HITS_B, 1)[0] == exp_hits

    # Restore OFF -> 24p/25p/Timing Row 6/LVM[33] all restored!
    uc.mem_write(V123.STATE_VA + V123.S_FW4K_B, b"\x00")
    VER110.run_fn(uc, V123.VID_APPLY_VA)
    for va, want in (
        (V123.TBL1_ROW1_LVM_VA, 37), (V123.TBL21_ROW1_LVM_VA, 37),
        (V123.TBL1_4K25_LVM_VA, 36), (V123.TBL21_4K25_LVM_VA, 36),
        (V123.LVM33_MODE_VA, 0xFFFF), (V123.TIMING_ROW6_VA, 9),
    ):
        assert struct.unpack("<I", uc.mem_read(va, 4))[0] == want
    print("[PASS] Gate V12.3-4K-SAFE: 4K 25p(LVM32, c155=3) + 24p(LVM33, c155=1) -> 4608x2592; 4K 30p(LVM35, c155=4) 100% stock PASS")


def run_gate_v123_aac_and_3pages(blob: bytes, prog: bytes, make_sim_fn) -> None:
    """Gate V12.3-AAC+3PAGES: 8 full-icon QIDs -> PAL 17==17 (3/3 clean pages!), NTSC 13==13 (3/3 clean pages!),
    REAL 0x041F1754=0 (AAC) + REAL 0x04194826=1 (MP4+AAC) + on-screen UTF-16LE "LPCM" <-> "AAC" + atomic restore!"""
    uc, _, _ = make_sim_fn(blob, prog, hwfs=True)
    VER110.run_fn(uc, V123.INST_VA)

    # 1. Fail-closed anchor check on postboot1 "LPCM" string: corrupt it -> Stage 9 aborts cleanly!
    uc.mem_write(V123.NAT_LPCM_STR_VA, struct.pack("<2I", 0xDEADBEEF, 0xCAFEBABE))
    uc.mem_write(V123.STATE_VA + V123.S_NAT_MENU_B, b"\x01")
    VER110.run_fn(uc, V123.VID_APPLY_VA)
    assert uc.mem_read(V123.STATE_VA + V123.S_NAT_APPLIED_B, 1)[0] == 0
    assert struct.unpack("<I", uc.mem_read(V123.NAT_QID_W7_VAS[0], 4))[0] == 2
    uc.mem_write(V123.NAT_LPCM_STR_VA, struct.pack("<2I", V123.NAT_LPCM_ORIG_W0, V123.NAT_LPCM_ORIG_W1))

    # 2. Enable Native Menu Unlock under AAPCS poison!
    VER110.run_fn(uc, V123.VID_APPLY_VA)
    assert uc.mem_read(V123.STATE_VA + V123.S_NAT_APPLIED_B, 1)[0] == 1
    assert struct.unpack("<2I", uc.mem_read(V123.NAT_LPCM_STR_VA, 8)) == (
        V123.NAT_LPCM_PATCH_W0, V123.NAT_LPCM_PATCH_W1
    ), "On-screen LPCM string not patched to UTF-16LE 'AAC\\0'!"
    assert bytes(uc.mem_read(V123.NAT_LPCM_STR_VA, 8)).decode("utf-16-le") == "AAC\x00"
    for w7_va in V123.NAT_QID_W7_VAS:
        assert struct.unpack("<I", uc.mem_read(w7_va, 4))[0] == 1
    for ea in V123.NAT_ENC_FMT_VAS:
        assert struct.unpack("<I", uc.mem_read(ea, 4))[0] == 1

    # Verify NAT_MENU_VA has 42 entries (26 stock + 16 unlocked) & ZERO 0x0056/0x0068/0x8075/0x8076!
    menu_qids = []
    for i in range(64):
        qid = struct.unpack("<H", uc.mem_read(V123.NAT_MENU_VA + i * 8, 2))[0]
        if qid == 0xFFFF:
            break
        menu_qids.append(qid)
    assert len(menu_qids) == 42, f"Expected 42 menu entries (26+16), got {len(menu_qids)}"
    for forbidden in (0x0056, 0x0068, 0x8075, 0x8076):
        assert forbidden not in menu_qids, f"Forbidden QID {forbidden:#x} found in NAT_MENU_VA!"

    # 3. Execute REAL firmware audio, validator, menu builder & pagination functions!
    u = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    u.mem_map(0x03E00000, 0x01000000)
    u.mem_map(0x05E00000, 0x00800000)
    u.mem_map(0x847C0000, 0x00030000)
    u.mem_write(A.PROGRAM_RT_BASE - 0x80000000, prog)
    u.mem_write(0x05EB0000, prog[DATA_ROM_OFF:DATA_ROM_OFF + DATA_ROM_LEN])
    u.mem_write(V123.STATE_VA, bytes(uc.mem_read(V123.STATE_VA, V123.STATE_BYTES)))
    nat_vis_cm = A.runtime_to_postboot_common(V123.NAT_VIS_HOOK_VA)
    u.mem_write(nat_vis_cm, blob[V123.NAT_VIS_OFF:V123.NAT_VIS_OFF + V123.NAT_VIS_MAX])
    u.mem_write(V123.NAT_VIS1_CM, bytes(uc.mem_read(V123.NAT_VIS1_SITE, 4)))
    u.mem_write(V123.NAT_MENU_CM, bytes(uc.mem_read(V123.NAT_MENU_VA, 0x300)))
    u.mem_write(V123.NAT_WL_NTSC_CM, bytes(uc.mem_read(V123.NAT_WL_NTSC_VA, 0x100)))
    u.mem_write(V123.NAT_WL_PAL_CM, bytes(uc.mem_read(V123.NAT_WL_PAL_VA, 0x100)))
    u.mem_write(V123.NAT_QV_CMP_CM, bytes(uc.mem_read(V123.NAT_QV_CMP_VA, 4)))
    u.mem_write(0x040281E8, bytes(uc.mem_read(V123.NAT_WL_NTSC_LIT_VA, 4)))
    u.mem_write(0x040281EC, bytes(uc.mem_read(V123.NAT_WL_PAL_LIT_VA, 4)))
    for ref in V123.NAT_MENU_ALL_REFS:
        dst = ref if 0x05EB0000 <= ref < 0x05EDA58C else A.runtime_to_program_common(ref)
        u.mem_write(dst, bytes(uc.mem_read(ref, 4)))
    for w7_va in V123.NAT_QID_W7_VAS:
        u.mem_write(w7_va, bytes(uc.mem_read(w7_va, 4)))

    cur_sys = [0]

    def h_recfmt(u2, a, s, d): u2.reg_write(UC_ARM_REG_R0, 5); u2.reg_write(UC_ARM_REG_PC, u2.reg_read(UC_ARM_REG_LR))
    def h_sys(u2, a, s, d):    u2.reg_write(UC_ARM_REG_R0, cur_sys[0]); u2.reg_write(UC_ARM_REG_PC, u2.reg_read(UC_ARM_REG_LR))
    def h_zero(u2, a, s, d):   u2.reg_write(UC_ARM_REG_R0, 0); u2.reg_write(UC_ARM_REG_PC, u2.reg_read(UC_ARM_REG_LR))

    u.hook_add(UC_HOOK_CODE, h_recfmt, begin=0x04196A5A, end=0x04196A5B)
    u.hook_add(UC_HOOK_CODE, h_sys,    begin=0x041A8AE6, end=0x041A8AE7)
    for _z in (0x04197778, 0x041945D0, 0x04198228, 0x041984FC, 0x041987D2, 0x041987FA):
        u.hook_add(UC_HOOK_CODE, h_zero, begin=_z, end=_z + 1)

    def _call_u(fn, r0=0, r1=0, r2=0):
        u.reg_write(UC_ARM_REG_SP, 0x05F80000)
        u.reg_write(UC_ARM_REG_R0, r0)
        u.reg_write(UC_ARM_REG_R1, r1)
        u.reg_write(UC_ARM_REG_R2, r2)
        u.reg_write(UC_ARM_REG_LR, 0x05FF0001)
        u.emu_start(fn | 1, 0x05FF0000, count=80000)
        return u.reg_read(UC_ARM_REG_R0)

    for q in V123.NAT_UNLOCK_QIDS:
        assert _call_u(0x041F1754, q) == 0, f"0x041F1754({q:#x}) != 0 (AAC)"
        assert _call_u(0x04194826, q) == 1, f"0x04194826({q:#x}) != 1 (MP4+AAC)"

    for sf, exp_n in ((0, 13), (1, 17)):
        cur_sys[0] = sf
        for q in V123.NAT_UNLOCK_QIDS:
            assert _call_u(0x04027EAE, q) == 1 and _call_u(0x04027CC6, q) == 1
        _call_u(0x041203F6, 0)
        n_vis = _call_u(0x0413E0DA, V123.NAT_MENU_CM)
        n_pg  = _call_u(0x0413E2FA, V123.NAT_MENU_CM)
        assert n_vis == exp_n and n_pg == exp_n, f"sys={sf}: vis={n_vis}, pg={n_pg}, want {exp_n}"
        # With 6 items/page (verified on user's camera!): BOTH PAL (17) AND NTSC (13) are EXACTLY 3/3 pages!
        pages6 = (n_pg + 5) // 6
        assert pages6 == 3, f"sys={sf}: expected 3/3 pages (6/page), got {pages6}"
        for p in range(pages6):
            assert _call_u(0x0413EA24, V123.NAT_MENU_CM, p * 6, 6) == 1

    # 4. Atomic restore OFF under AAPCS poison!
    uc.mem_write(V123.STATE_VA + V123.S_NAT_MENU_B, b"\x00")
    VER110.run_fn(uc, V123.VID_APPLY_VA)
    assert uc.mem_read(V123.STATE_VA + V123.S_NAT_APPLIED_B, 1)[0] == 0
    assert struct.unpack("<2I", uc.mem_read(V123.NAT_LPCM_STR_VA, 8)) == (
        V123.NAT_LPCM_ORIG_W0, V123.NAT_LPCM_ORIG_W1
    ), "On-screen LPCM string NOT restored!"
    assert bytes(uc.mem_read(V123.NAT_LPCM_STR_VA, 8)).decode("utf-16-le") == "LPCM"
    assert all(struct.unpack("<I", uc.mem_read(a, 4))[0] == 2 for a in V123.NAT_QID_W7_VAS)
    assert all(struct.unpack("<I", uc.mem_read(a, 4))[0] == 3 for a in V123.NAT_ENC_FMT_VAS)
    assert all(struct.unpack("<I", uc.mem_read(a, 4))[0] == V123.NAT_MENU_ORIG_VA for a in V123.NAT_MENU_ALL_REFS)
    print("[PASS] Gate V12.3-AAC+3PAGES: 8 full-icon QIDs -> PAL 17==17 (3/3 pages!), NTSC 13==13 (3/3 pages!) + "
          "AAC audio + on-screen 'LPCM'->'AAC' + 100% atomic restore PASS")


def render_v123_pngs(blob: bytes, prog: bytes, make_sim_fn) -> None:
    uc, _, meta = make_sim_fn(blob, prog, hwfs=True)
    VER110.run_fn(uc, V123.INST_VA)
    uc.mem_write(V123.STATE_VA + V2.S_SW30, struct.pack("<I", 0x100 & V123.SW30_MASK))
    uc.mem_write(V123.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))

    def _save_png(fname: str) -> None:
        VER110.run_fn(uc, V123.REDRAW_VA, r0=1)
        VER110.save_fb_png(bytes(uc.mem_read(VER110.FB_A, 480 * 4096)), os.path.join(V123.OUT_DIR, fname))

    # Page 2 -> Enable Native Menu ON -> Sub-Picker 0 (4K 画幅 -> row 1 '无切幅 1.12X' showing '4K 25/24p 1.12X')!
    uc.mem_write(V123.STATE_VA + V2.S_PAGE, struct.pack("<I", 2))
    uc.mem_write(V123.STATE_VA + V2.S_ROW, struct.pack("<I", 0))
    VER110.press_key(uc, meta, 0x10)
    assert uc.mem_read(V123.STATE_VA + V123.S_NAT_APPLIED_B, 1)[0] == 1
    assert bytes(uc.mem_read(V123.NAT_LPCM_STR_VA, 8)).decode("utf-16-le") == "AAC\x00"

    uc.mem_write(V123.STATE_VA + V2.S_ROW, struct.pack("<I", 2))
    VER110.press_key(uc, meta, 0x10)
    VER121.send_bank0_wheel(uc, meta, V123.DIAL_B0_CW)
    assert uc.mem_read(V123.STATE_VA + V123.S_SP_SEL_B, 1)[0] == 1
    _save_png("wysiwyg_v123_subpicker_4k.png")
    VER110.press_key(uc, meta, 0x10)                              # confirm 1.12X -> flips 25p & 24p ONLY!
    assert struct.unpack("<I", uc.mem_read(V123.TBL1_4K25_LVM_VA, 4))[0] == 32
    assert struct.unpack("<I", uc.mem_read(V123.TBL1_ROW1_LVM_VA, 4))[0] == 33
    assert struct.unpack("<I", uc.mem_read(V123.TBL1_4K30_LVM_VA, 4))[0] == 35

    # Page 5 Row 4 About ('NOVA V12.3')
    uc.mem_write(V123.STATE_VA + V2.S_PAGE, struct.pack("<I", 5))
    uc.mem_write(V123.STATE_VA + V2.S_ROW, struct.pack("<I", 4))
    _save_png("wysiwyg_v123_about.png")

    # Reset All (Page 5 Row 2) -> restores 4K 25p/24p + 7 w7 + on-screen 'LPCM' + 13 menu ptrs!
    uc.mem_write(V123.STATE_VA + V2.S_ROW, struct.pack("<I", 2))
    VER110.press_key(uc, meta, 0x10)
    assert uc.mem_read(V123.STATE_VA + V123.S_NAT_APPLIED_B, 1)[0] == 0
    assert uc.mem_read(V123.STATE_VA + V123.S_FW4K_B, 1)[0] == 0
    assert struct.unpack("<I", uc.mem_read(V123.TBL1_4K25_LVM_VA, 4))[0] == 36
    assert struct.unpack("<I", uc.mem_read(V123.TBL1_ROW1_LVM_VA, 4))[0] == 37
    assert bytes(uc.mem_read(V123.NAT_LPCM_STR_VA, 8)).decode("utf-16-le") == "LPCM"
    print(f"[PASS] Gate V12.3-UI+WHEEL+RESET: 2 updated WYSIWYG PNGs rendered + Bank-0 Wheel 0% leak + "
          f"Reset All restored 4K 25/24p & on-screen 'LPCM' ({meta['_poison']['dcache_calls']} poisoned DCACHE calls!)")


def main() -> None:
    print("=== G95 NOVA v12.3-zh FULL SHIFT-LEFT + STRICT AAPCS POISON VERIFICATION ===")
    V123._sync_vas()
    VER120.V12 = V123
    VER121.V121 = V123
    VER120._patch_ver110_for_v12()
    VER110.fr_code_len = lambda: json.load(
        open(os.path.join(V123.OUT_DIR, "build_meta.json"), encoding="utf-8")
    )["budget"]["font_read_v123"]["len"]
    orig_make_sim = VER120.make_sim_v12
    pb = open(PB_PATH, "rb").read()

    def make_sim_poisoned(blob: bytes, prog: bytes, hwfs: bool = True):
        uc, vfs, meta = orig_make_sim(blob, prog, hwfs=hwfs)
        # Map Table[21] 4K 25p/30p rows (0x846C4E00..0x846C5000) & postboot1 LPCM string page (0x84A36000)
        t21_rt = A.program_link_to_runtime(0x04844E00)
        uc.mem_write(t21_rt, prog[0x04844E00 - A.PROGRAM_LINK_BASE : 0x04845000 - A.PROGRAM_LINK_BASE])
        lp_page = V123.NAT_LPCM_STR_VA & ~0xFFF
        uc.mem_map(lp_page, 0x1000)
        pb_off = (lp_page - A.POSTBOOT_RT_BASE)
        uc.mem_write(lp_page, pb[pb_off : pb_off + 0x1000])
        meta["_poison"] = install_aapcs_poison_v123(uc)
        return uc, vfs, meta

    VER120.make_sim_v12 = make_sim_poisoned
    blob = open(V123.OUT, "rb").read()
    prog = open(PROG_PATH, "rb").read()

    run_preflight_v123(blob, prog, pb)
    n_ins = VER110.audit_binary_isa(blob)
    assert V123.STATE_MAGIC == int.from_bytes(b"N123", "little")
    print(f"[PASS] Gate V12.3-ISA: {n_ins} insns, 0 DIV, 0 rogue BL, State Magic N123")

    VER120.run_gate_1_hooks_and_teardown(blob, prog)
    run_gate_v123_4k_safe(blob, prog, make_sim_poisoned)
    run_gate_v123_aac_and_3pages(blob, prog, make_sim_poisoned)
    render_v123_pngs(blob, prog, make_sim_poisoned)
    print("\n=== ALL SHIFT-LEFT + STRICT AAPCS POISON GATES PASS FOR G95 NOVA v12.3-zh ===")


if __name__ == "__main__":
    main()
