#!/usr/bin/env python3
"""Full Shift-Left Verification + Strict AAPCS Poison Gate + Bank-0 Control Wheel Gate + Preflight for NOVA v12.1-zh.

Upgrades v12.0 verification with TWO permanent hardware-lesson gates:
  1. STRICT AAPCS CALLER-SAVED POISON on EVERY call to DCACHE_CLEAN (0x8434AF3C), DCACHE_CLEAN_INV,
     and HELPER_VA: clobbers r0, r1, r2, r3 (=2, matching real 0x044CAF58), and r12!
     (Proven to immediately crash v12.0 with UC_ERR_WRITE_UNMAPPED; proves v12.1 Stage 1..9 + restore
      + Reset All have ZERO caller-saved register leaks across cache flushes!)
  2. BANK-0 CONTROL WHEEL GATE (0x04000000 CW / 0x08000000 CCW in KEY_STATE+0x00..+0x0C):
     verifies Control Wheel moves NOVA Home, Page 2, Sub-Picker, and DISP. Peek AND verifies 0% leak
     across ALL 4 Bank-0 words (+0x00..+0x0C), ALL 4 Bank-1 words (+0x10..+0x1C), and +0x3D..+0x42!
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
import sys
import zlib

from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
    UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R12,
)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v11_0_zh_verify as VER110                         # noqa: E402
import g95_nova_v12_0_zh_verify as VER120                         # noqa: E402
import g95_nova_v12_1_zh_build as V121                            # noqa: E402

PROG_PATH = VER120.PROG_PATH
REPORT_PATH = os.path.join(BASE, "research/preflight/nova_v12_1_zh_2026-12-20.json")


def install_aapcs_poison(uc) -> dict:
    """Poison caller-saved registers r0-r3, r12 on EVERY DCACHE_CLEAN / DCACHE_CLEAN_INV / HELPER_VA call!"""
    stats = {"dcache_calls": 0, "helper_calls": 0}

    def h_poison(u, addr, sz, ud):
        if addr in (V121.DCACHE_CLEAN, V121.DCACHE_CLEAN_INV):
            stats["dcache_calls"] += 1
        else:
            stats["helper_calls"] += 1
        u.reg_write(UC_ARM_REG_R0, 0xDEAD0000)
        u.reg_write(UC_ARM_REG_R1, 0xDEAD0001)
        u.reg_write(UC_ARM_REG_R2, 0xDEAD0002)
        u.reg_write(UC_ARM_REG_R3, 0x00000002)                    # exact value left by real 0x044CAF58!
        u.reg_write(UC_ARM_REG_R12, 0xDEAD000C)

    for fn in (V121.DCACHE_CLEAN, V121.DCACHE_CLEAN_INV, V121.HELPER_VA):
        uc.hook_add(UC_HOOK_CODE, h_poison, begin=fn, end=fn + 1)
    return stats


def send_bank0_wheel(uc, meta: dict, bit_mask: int) -> None:
    """Inject a real G95 Bank-0 Control Wheel tick (0x04000000 CW / 0x08000000 CCW) into all 4 Bank-0 words
    and assert 0% leak across Bank-0, Bank-1, and raw delta bytes!"""
    meta["ks_w0"] = meta["ks_w1"] = meta["ks_w2"] = meta["ks_w3"] = bit_mask
    meta["bank1_dial"] = 0
    meta["dial0"] = 1 if bit_mask == V121.DIAL_B0_CW else -1
    meta["dial1"] = meta["dial2"] = 0
    VER110.run_fn(uc, V121.KEY_STUB_VA)
    b0_after = struct.unpack("<IIII", uc.mem_read(V121.KEY_STATE, 16))
    assert all((w & 0x0C000000) == 0 for w in b0_after), f"Bank-0 dial LEAK: {[hex(w) for w in b0_after]}"
    b1_after = struct.unpack("<IIII", uc.mem_read(V121.KEY_STATE + 0x10, 16))
    assert all((w & 0xFF) == 0 for w in b1_after), f"Bank-1 dial LEAK: {[hex(w) for w in b1_after]}"
    raw_d = bytes(uc.mem_read(V121.KEY_STATE + 0x3D, 6))
    assert raw_d == b"\x00" * 6, f"Raw dial delta LEAK: {raw_d.hex()}"
    meta["ks_w0"] = meta["ks_w1"] = meta["ks_w2"] = meta["ks_w3"] = 0
    meta["dial0"] = 0


def run_preflight_v121(blob: bytes, prog: bytes) -> None:
    font = open(V121.OUT_FONT, "rb").read()
    meta = json.load(open(os.path.join(V121.OUT_DIR, "build_meta.json"), encoding="utf-8"))
    checks = []

    def chk(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "pass": bool(ok), "detail": detail})
        if not ok:
            raise AssertionError(f"PREFLIGHT FAIL [{name}]: {detail}")

    def read_prog_rt(rt_va: int) -> int:
        if 0x05EB0000 <= rt_va < 0x05EDA58C:
            off = VER120.DATA_ROM_OFF + (rt_va - 0x05EB0000)
        else:
            off = A.runtime_to_program_link(rt_va) - 0x04000000
        return struct.unpack_from("<I", prog, off)[0]

    for cmd_name, cmd in (
        ("g95_addr_self_test", [sys.executable, os.path.join(BASE, "g95-tools/g95_addr.py")]),
        ("g95_addr_lint", [
            sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
            os.path.join(BASE, "g95-tools/g95_nova_v12_1_zh_build.py"),
            os.path.join(BASE, "g95-tools/g95_nova_v12_1_zh_verify.py"),
        ]),
        ("g95_tag_lint", [
            sys.executable, os.path.join(BASE, "g95-tools/g95_tag_lint.py"),
            os.path.join(BASE, "g95-tools/g95_nova_v12_1_zh_build.py"),
        ]),
    ):
        r = subprocess.run(cmd, capture_output=True, text=True)
        chk(cmd_name, r.returncode == 0, (r.stdout + r.stderr).strip().splitlines()[-1])

    tmp = bytearray(blob)
    tmp[0x14:0x18] = b"\x00\x00\x00\x00"
    chk("plugin_crc32", blob[:4] == b"G95P" and len(blob) == V121.PLUGIN_SIZE and
        struct.unpack_from("<I", blob, 0x14)[0] == (zlib.crc32(tmp) & 0xFFFFFFFF), f"{len(blob)} B")
    f_pay = font[V121.FONT_HDR_BYTES:]
    chk("font_crc32", font[:4] == b"G95F" and
        struct.unpack_from("<I", font, 16)[0] == (zlib.crc32(f_pay) & 0xFFFFFFFF), f"{len(font)} B")
    chk("mute_mask_bank0", V121.MUTE_MASK == 0x0C00045F, hex(V121.MUTE_MASK))
    for label, rt_va, exp in (
        ("KEY_ORIG", V121.KEY_SITE, V121.KEY_ORIG),
        ("FW4K_ORIG0", V121.FW4K_SITE, V121.FW4K_ORIG0),
        ("FW4K_ORIG1", V121.FW4K_SITE + 4, V121.FW4K_ORIG1),
        ("NAT_VIS1", V121.NAT_VIS1_SITE, V121.NAT_VIS1_ORIG),
        ("NAT_VIS2", V121.NAT_VIS2_SITE, V121.NAT_VIS2_ORIG),
        ("NAT_QV_CMP", V121.NAT_QV_CMP_VA, V121.NAT_QV_CMP_ORIG),
        ("NAT_WL_NTSC", V121.NAT_WL_NTSC_LIT_VA, V121.NAT_WL_NTSC_ORIG_CM),
        ("NAT_WL_PAL", V121.NAT_WL_PAL_LIT_VA, V121.NAT_WL_PAL_ORIG_CM),
        ("FHD30B_TAG", V121.FHD30B_ROW_VA + 0x34, V121.FHD30B_TAG_U32),
    ):
        got = read_prog_rt(rt_va)
        chk(f"anchor_{label}", got == exp, f"{got:#010x}")
    for i, ref in enumerate(V121.NAT_MENU_ALL_REFS):
        chk(f"nat_ref_{i}", read_prog_rt(ref) == V121.NAT_MENU_ORIG_VA, f"@{ref:#x}")
    for i, enc in enumerate(V121.NAT_ENC_FMT_VAS):
        chk(f"nat_enc_{i}", read_prog_rt(enc) == 3, f"@{enc:#x}")
    pad_off = A.runtime_to_program_link(V121.NAT_MENU_VA) - 0x04000000
    chk("nat_pad_ff", prog[pad_off:pad_off + 0x500] == b"\xFF" * 0x500, "0x500 B == 0xFF")
    chk("glyph_card", meta["glyphs"] <= 254 and meta["max_card_px"] <= 240,
        f"glyphs={meta['glyphs']}/254, max_card={meta['max_card_px']}/240px")

    os.makedirs(os.path.dirname(REPORT_PATH), exist_ok=True)
    rep = {
        "version": "NOVA v12.1-zh",
        "date": "2026-12-20",
        "plugin_sha256": hashlib.sha256(blob).hexdigest(),
        "font_sha256": hashlib.sha256(font).hexdigest(),
        "state_magic": "N121",
        "mute_mask": f"{V121.MUTE_MASK:#010x}",
        "total_checks": len(checks),
        "passed": sum(1 for c in checks if c["pass"]),
        "verdict": "PASS",
        "checks": checks,
    }
    open(REPORT_PATH, "w", encoding="utf-8").write(json.dumps(rep, indent=2, ensure_ascii=False) + "\n")
    print(f"[PASS] Preflight v12.1: {rep['passed']}/{rep['total_checks']} checks -> {REPORT_PATH}")


def main() -> None:
    print("=== G95 NOVA v12.1-zh SHIFT-LEFT + STRICT AAPCS POISON + BANK-0 WHEEL GATE ===")
    V121._sync_vas()
    VER120.V12 = V121
    VER120._patch_ver110_for_v12()
    # Wrap VER120.make_sim_v12 so EVERY simulator instance permanently poisons r0-r3/r12 on DCACHE_CLEAN!
    orig_make_sim = VER120.make_sim_v12
    poison_totals = {"dcache": 0, "helper": 0}

    def make_sim_poisoned(blob: bytes, prog: bytes, hwfs: bool = True):
        uc, vfs, meta = orig_make_sim(blob, prog, hwfs=hwfs)
        st = install_aapcs_poison(uc)
        meta["_poison"] = st
        return uc, vfs, meta

    VER120.make_sim_v12 = make_sim_poisoned
    blob = open(V121.OUT, "rb").read()
    prog = open(PROG_PATH, "rb").read()

    run_preflight_v121(blob, prog)
    n_ins = VER110.audit_binary_isa(blob)
    assert V121.STATE_MAGIC == int.from_bytes(b"N121", "little")
    print(f"[PASS] Gate V12.1-1a: ISA ({n_ins} insns, 0 DIV, 0 rogue BL) + State Magic N121")

    # Run ALL v12.0 gates under STRICT AAPCS POISON!
    VER120.run_gate_1_hooks_and_teardown(blob, prog)
    VER120.run_gate_2_full_041b5002_standby_lv(blob, prog)
    VER120.run_gate_3_native_menu_unlock(blob, prog)
    VER120.run_gate_4_5_6_ui_dials_subpickers_pngs(blob, prog)

    # Dedicated Gate V12.1-BANK0: Rear Control Wheel (0x04000000 CW / 0x08000000 CCW) + 0% Leak + AAPCS count!
    uc, _, meta = make_sim_poisoned(blob, prog, hwfs=True)
    VER110.run_fn(uc, V121.INST_VA)
    uc.mem_write(V121.STATE_VA + V2.S_SW30, struct.pack("<I", 0x100 & V121.SW30_MASK))
    uc.mem_write(V121.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))
    uc.mem_write(V121.STATE_VA + V2.S_PAGE, struct.pack("<I", 0))
    uc.mem_write(V121.STATE_VA + V2.S_ROW, struct.pack("<I", 0))

    # Home: 3 CW wheel clicks -> row 3, 2 CCW clicks -> row 1
    for exp_r in (1, 2, 3):
        send_bank0_wheel(uc, meta, V121.DIAL_B0_CW)
        assert struct.unpack("<I", uc.mem_read(V121.STATE_VA + V2.S_ROW, 4))[0] == exp_r
    for exp_r in (2, 1):
        send_bank0_wheel(uc, meta, V121.DIAL_B0_CCW)
        assert struct.unpack("<I", uc.mem_read(V121.STATE_VA + V2.S_ROW, 4))[0] == exp_r

    # Page 2 -> Toggle Native Menu ON -> OFF -> ON under AAPCS poison!
    uc.mem_write(V121.STATE_VA + V2.S_PAGE, struct.pack("<I", 2))
    uc.mem_write(V121.STATE_VA + V2.S_ROW, struct.pack("<I", 0))
    VER110.press_key(uc, meta, 0x10)
    assert uc.mem_read(V121.STATE_VA + V121.S_NAT_APPLIED_B, 1)[0] == 1
    VER110.press_key(uc, meta, 0x10)
    assert uc.mem_read(V121.STATE_VA + V121.S_NAT_APPLIED_B, 1)[0] == 0
    VER110.press_key(uc, meta, 0x10)
    assert uc.mem_read(V121.STATE_VA + V121.S_NAT_APPLIED_B, 1)[0] == 1
    assert meta["_poison"]["dcache_calls"] >= 50, meta["_poison"]

    # Sub-Picker 0: Bank-0 Control Wheel scrolls 0 -> 1 -> 2 -> 1 cleanly!
    uc.mem_write(V121.STATE_VA + V2.S_ROW, struct.pack("<I", 2))
    VER110.press_key(uc, meta, 0x10)
    assert struct.unpack("<I", uc.mem_read(V121.STATE_VA + V2.S_PAGE, 4))[0] == 8
    send_bank0_wheel(uc, meta, V121.DIAL_B0_CW)
    assert uc.mem_read(V121.STATE_VA + V121.S_SP_SEL_B, 1)[0] == 1
    send_bank0_wheel(uc, meta, V121.DIAL_B0_CW)
    assert uc.mem_read(V121.STATE_VA + V121.S_SP_SEL_B, 1)[0] == 2
    send_bank0_wheel(uc, meta, V121.DIAL_B0_CCW)
    assert uc.mem_read(V121.STATE_VA + V121.S_SP_SEL_B, 1)[0] == 1
    VER110.press_key(uc, meta, 0x10)                              # confirm 1.12X!
    assert uc.mem_read(V121.STATE_VA + V121.S_FW4K_B, 1)[0] == 1

    # DISP. Peek: Bank-0 Control Wheel switches films live with 0% leak!
    uc.mem_write(V121.STATE_VA + V2.S_PAGE, struct.pack("<I", 1))
    uc.mem_write(V121.STATE_VA + V2.S_FILM, struct.pack("<I", 10))
    uc.mem_write(V121.STATE_VA + V2.S_LUT_ON, struct.pack("<I", 1))
    VER110.press_key(uc, meta, 0x40)
    send_bank0_wheel(uc, meta, V121.DIAL_B0_CW)
    assert struct.unpack("<I", uc.mem_read(V121.STATE_VA + V2.S_FILM, 4))[0] == 11
    send_bank0_wheel(uc, meta, V121.DIAL_B0_CCW)
    assert struct.unpack("<I", uc.mem_read(V121.STATE_VA + V2.S_FILM, 4))[0] == 10
    print(f"[PASS] Gate V12.1-BANK0+POISON: Rear Control Wheel (0x04000000/0x08000000) 0% leak + "
          f"{meta['_poison']['dcache_calls']} poisoned DCACHE_CLEAN calls survived with 0 crashes!")
    print("\n=== ALL SHIFT-LEFT + AAPCS POISON GATES PASS FOR G95 NOVA v12.1-zh ===")


if __name__ == "__main__":
    main()
