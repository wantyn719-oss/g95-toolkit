#!/usr/bin/env python3
"""Full Shift-Left Verification + Strict AAPCS Poison + Live ND FSM Gates for NOVA v13.0-zh.

Verifies ALL v13.0 Live ND (Multiple Exposure Hardware Q10 Engine) features + full v12.3 regression
under PERMANENT strict AAPCS `r0-r3, r12` poisoning:
  1. Preflight (`research/preflight/nova_v13_0_zh_2026-12-20.json`):
     - g95_addr, g95_addr_lint, g95_tag_lint, plugin/font CRC32, MUTE_MASK=0x0C00045F,
       all v12.3 anchors + all 4 G95 Multiple Exposure UI RAM literals + Q10 UDIV hardware anchor.
  2. Gate V13.0-ISA:
     - Full binary ISA audit + explicit Capstone audit of `livend_poll_v130` (0 DIV, 0 rogue BL, N130).
  3. Gate V13.0-INSTALL:
     - 10-hook install + cold-boot `S_LIVEND_B == 0, S_ND_AUTO_B == 1` + fail-closed teardown.
  4. Gate V13.0-LIVEND-FSM (Full Unicorn Cycle through `key_stub_v130` + `V98 cl_replay` + `livend_poll_v130`):
     - Inactive safety (0 writes when `ME_ACTIVE != 1`) + all 5 tiers `ND4..ND64` (`4,8,16,32,64`) + atomic restore.
     - Complete 4-shot Hands-Free Auto-Shoot burst (ARM -> finger release -> WAIT_PROMPT -> exact 3-tick `0x100` Next
       -> WAIT_CLEAR -> exact 3-tick `0x300` Shoot -> shots 2..4 -> final `[ME_SEL_VA]=2 Exit` + `0x100` -> IDLE).
     - Instant physical-key abort guard (`raw != 0` during states 2/3/4 -> ABORT, 0 further injections).
     - Manual mode (`S_ND_AUTO_B == 0`) overrides limit with 0 synthetic key injections.
     - Reset All (`kt_rst`) clears `S_LIVEND_B=0`, restores `S_ND_AUTO_B=1` & atomically restores `[ME_LIMIT_VA]`.
  5. Gate V13.0-REGRESS:
     - Full v12.3 `4K-SAFE` (`25/24p 1.12X`, `30p stock`) + `AAC+3PAGES` (`PAL 17==17`, `NTSC 13==13`, `"LPCM"<->"AAC"`).
  6. Gate V13.0-WYSIWYG:
     - Renders 3 updated 864x480 PNGs (`page4_exp`, `subpicker_nd`, `about`) for Rule 15 visual audit.
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
import sys
import zlib

from capstone import CS_ARCH_ARM, CS_MODE_THUMB, Cs
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R12,
)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v11_0_zh_verify as VER110                         # noqa: E402
import g95_nova_v12_0_zh_verify as VER120                         # noqa: E402
import g95_nova_v12_1_zh_verify as VER121                         # noqa: E402
import g95_nova_v12_3_zh_verify as VER123                         # noqa: E402
import g95_nova_v13_0_zh_build as V130                            # noqa: E402

PROG_PATH = VER120.PROG_PATH
PB_PATH = VER123.PB_PATH
DATA_ROM_OFF = VER120.DATA_ROM_OFF
DATA_ROM_LEN = VER120.DATA_ROM_LEN
REPORT_PATH = os.path.join(BASE, "research/preflight/nova_v13_0_zh_2026-12-20.json")


def install_aapcs_poison_v130(uc) -> dict:
    stats = {"dcache_calls": 0, "helper_calls": 0}

    def h_poison(u, addr, sz, ud):
        if addr in (V130.DCACHE_CLEAN, V130.DCACHE_CLEAN_INV):
            stats["dcache_calls"] += 1
        else:
            stats["helper_calls"] += 1
        u.reg_write(UC_ARM_REG_R0, 0xDEAD0000)
        u.reg_write(UC_ARM_REG_R1, 0xDEAD0001)
        u.reg_write(UC_ARM_REG_R2, 0xDEAD0002)
        u.reg_write(UC_ARM_REG_R3, 0x00000002)
        u.reg_write(UC_ARM_REG_R12, 0xDEAD000C)

    for fn in (V130.DCACHE_CLEAN, V130.DCACHE_CLEAN_INV, V130.HELPER_VA):
        uc.hook_add(UC_HOOK_CODE, h_poison, begin=fn, end=fn + 1)
    return stats


def run_preflight_v130(blob: bytes, prog: bytes, pb: bytes) -> None:
    font = open(V130.OUT_FONT, "rb").read()
    meta = json.load(open(os.path.join(V130.OUT_DIR, "build_meta.json"), encoding="utf-8"))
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

    def read_prog_link(link_va: int) -> int:
        return struct.unpack_from("<I", prog, link_va - A.PROGRAM_LINK_BASE)[0]

    for cmd_name, cmd in (
        ("g95_addr_self_test", [sys.executable, os.path.join(BASE, "g95-tools/g95_addr.py")]),
        ("g95_addr_lint", [
            sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
            os.path.join(BASE, "g95-tools/g95_nova_v13_0_zh_build.py"),
            os.path.join(BASE, "g95-tools/g95_nova_v13_0_zh_verify.py"),
        ]),
        ("g95_tag_lint", [
            sys.executable, os.path.join(BASE, "g95-tools/g95_tag_lint.py"),
            os.path.join(BASE, "g95-tools/g95_nova_v13_0_zh_build.py"),
        ]),
    ):
        r = subprocess.run(cmd, capture_output=True, text=True)
        chk(cmd_name, r.returncode == 0, (r.stdout + r.stderr).strip().splitlines()[-1])

    tmp = bytearray(blob)
    tmp[0x14:0x18] = b"\x00\x00\x00\x00"
    chk("plugin_crc32", blob[:4] == b"G95P" and len(blob) == V130.PLUGIN_SIZE and
        struct.unpack_from("<I", blob, 0x14)[0] == (zlib.crc32(tmp) & 0xFFFFFFFF), f"{len(blob)} B")
    f_pay = font[V130.FONT_HDR_BYTES:]
    chk("font_crc32", font[:4] == b"G95F" and
        struct.unpack_from("<I", font, 16)[0] == (zlib.crc32(f_pay) & 0xFFFFFFFF), f"{len(font)} B")
    chk("mute_mask_bank0", V130.MUTE_MASK == 0x0C00045F, hex(V130.MUTE_MASK))

    # v12.3 binary anchors
    for label, rt_va, exp in (
        ("KEY_ORIG", V130.KEY_SITE, V130.KEY_ORIG),
        ("FW4K_ORIG0", V130.FW4K_SITE, V130.FW4K_ORIG0),
        ("FW4K_ORIG1", V130.FW4K_SITE + 4, V130.FW4K_ORIG1),
        ("NAT_VIS1", V130.NAT_VIS1_SITE, V130.NAT_VIS1_ORIG),
        ("NAT_VIS2", V130.NAT_VIS2_SITE, V130.NAT_VIS2_ORIG),
        ("NAT_QV_CMP", V130.NAT_QV_CMP_VA, V130.NAT_QV_CMP_ORIG),
        ("NAT_WL_NTSC", V130.NAT_WL_NTSC_LIT_VA, V130.NAT_WL_NTSC_ORIG_CM),
        ("NAT_WL_PAL", V130.NAT_WL_PAL_LIT_VA, V130.NAT_WL_PAL_ORIG_CM),
        ("TBL21_4K25", V130.TBL21_4K25_LVM_VA, 36),
        ("TBL1_4K25",  V130.TBL1_4K25_LVM_VA,  36),
        ("TBL21_4K24", V130.TBL21_ROW1_LVM_VA, 37),
        ("TBL1_4K24",  V130.TBL1_ROW1_LVM_VA,  37),
    ):
        got = read_prog_rt(rt_va)
        chk(f"anchor_{label}", got == exp, f"{got:#010x}")

    lp_w0, lp_w1 = struct.unpack_from("<2I", pb, V130.NAT_LPCM_STR_OFF)
    chk("postboot_lpcm_anchor", (lp_w0, lp_w1) == (V130.NAT_LPCM_ORIG_W0, V130.NAT_LPCM_ORIG_W1),
        f"{lp_w0:#010x},{lp_w1:#010x}")

    # v13.0 Live ND Multiple Exposure firmware literals (link VAs in 03_program.bin)
    chk("me_lit_st_s2",  read_prog_link(0x0431C78C) == V130.ST_S2_VA, f"{read_prog_link(0x0431C78C):#010x}")
    chk("me_lit_prompt", read_prog_link(0x0431C7A8) == V130.ME_PROMPT_VA, f"{read_prog_link(0x0431C7A8):#010x}")
    chk("me_lit_limit",  read_prog_link(0x0431C7B0) + 0x41B == V130.ME_LIMIT_VA,
        f"{read_prog_link(0x0431C7B0) + 0x41B:#010x}")
    chk("me_lit_sel",    read_prog_link(0x0431C8E0) == V130.ME_SEL_VA, f"{read_prog_link(0x0431C8E0):#010x}")

    # Verify hardware Q10 Auto Gain UDIV instructions at 0x0438B56E..0x0438B58A in 03_program.bin
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    q10_insns = list(md.disasm(prog[0x0438B568 - A.PROGRAM_LINK_BASE : 0x0438B594 - A.PROGRAM_LINK_BASE], 0x0438B568))
    udiv_cnt = sum(1 for i in q10_insns if i.mnemonic == "udiv")
    chk("me_hw_q10_udiv", udiv_cnt == 2, f"udiv_count={udiv_cnt} at 0x0438B568..0x0438B594")

    # Budget & state checks
    chk("glyph_card", meta["glyphs"] <= 254 and meta["max_card_px"] <= 240,
        f"glyphs={meta['glyphs']}/254, max_card={meta['max_card_px']}/240px")
    chk("livend_budget", meta["budget"]["livend_poll_v130"]["len"] <= V130.LIVEND_MAX,
        f"{meta['budget']['livend_poll_v130']['len']}/{V130.LIVEND_MAX} B")
    chk("state_tmr_aligned", (V130.S_ND_TMR_H & 1) == 0 and V130.S_ND_TMR_H + 2 <= V130.STATE_BYTES,
        f"S_ND_TMR_H={V130.S_ND_TMR_H:#x}")

    os.makedirs(os.path.dirname(REPORT_PATH), exist_ok=True)
    rep = {
        "version": "NOVA v13.0-zh",
        "date": "2026-12-20",
        "plugin_sha256": hashlib.sha256(blob).hexdigest(),
        "font_sha256": hashlib.sha256(font).hexdigest(),
        "state_magic": "N130",
        "mute_mask": f"{V130.MUTE_MASK:#010x}",
        "total_checks": len(checks),
        "passed": sum(1 for c in checks if c["pass"]),
        "verdict": "PASS",
        "checks": checks,
    }
    open(REPORT_PATH, "w", encoding="utf-8").write(json.dumps(rep, indent=2, ensure_ascii=False) + "\n")
    print(f"[PASS] Preflight v13.0: {rep['passed']}/{rep['total_checks']} checks -> {REPORT_PATH}")


def audit_livend_isa(blob: bytes) -> int:
    meta = json.load(open(os.path.join(V130.OUT_DIR, "build_meta.json"), encoding="utf-8"))
    ln = meta["budget"]["livend_poll_v130"]["len"]
    code = blob[V130.LIVEND_OFF : V130.LIVEND_OFF + ln]
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    insns = list(md.disasm(code, V130.LIVEND_VA))
    assert sum(i.size for i in insns) == ln, "Incomplete disassembly of livend_poll_v130"
    for ins in insns:
        assert ins.mnemonic not in ("udiv", "sdiv", "bl", "blx"), f"Forbidden {ins.mnemonic} in livend_poll_v130 @ {ins.address:#x}"
    return len(insns)


def tick_ks(uc, meta: dict, raw_key: int = 0) -> tuple[int, int, int]:
    """Run one 10 ms key-scan tick through `KEY_STUB_VA` with simulated GPIO `raw_key`."""
    meta["ks_w0"], meta["ks_w1"], meta["ks_w2"], meta["ks_w3"] = raw_key, 0, 0, 0
    VER110.run_fn(uc, V130.KEY_STUB_VA)
    lvl, press, _, rel = struct.unpack("<IIII", uc.mem_read(V130.KEY_STATE, 16))
    return lvl, press, rel


def run_gate_v130_livend_fsm(blob: bytes, prog: bytes, make_sim_fn) -> None:
    """Gate V13.0-LIVEND-FSM: Full Unicorn cycle of Live ND override, 4-shot hands-free auto-shoot,
    instant hardware-key abort, manual mode, and Reset All atomic restoration!"""
    uc, _, meta = make_sim_fn(blob, prog, hwfs=True)
    VER110.run_fn(uc, V130.INST_VA)

    # Cold-boot defaults
    assert uc.mem_read(V130.STATE_VA + V130.S_LIVEND_B, 1)[0] == 0
    assert uc.mem_read(V130.STATE_VA + V130.S_ND_AUTO_B, 1)[0] == 1
    assert uc.mem_read(V130.STATE_VA + V130.S_ND_APPLIED_B, 1)[0] == 0

    # Seed stock Multiple Exposure RAM: inactive (0), shot limit = 3, count = 0, prompt = 0, sel = 0
    uc.mem_write(V130.ME_ACTIVE_VA, b"\x00")
    uc.mem_write(V130.ME_COUNT_VA, b"\x00")
    uc.mem_write(V130.ME_PROMPT_VA, b"\x00")
    uc.mem_write(V130.ME_LIMIT_VA, b"\x03")
    uc.mem_write(V130.ME_SEL_VA, struct.pack("<H", 0))

    # 1. Inactive safety + all 5 ND tiers (4, 8, 16, 32, 64) + atomic restore!
    for idx, want_shots in ((1, 4), (2, 8), (3, 16), (4, 32), (5, 64)):
        uc.mem_write(V130.STATE_VA + V130.S_LIVEND_B, bytes([idx]))
        uc.mem_write(V130.ME_ACTIVE_VA, b"\x00")
        tick_ks(uc, meta, 0)
        assert uc.mem_read(V130.ME_LIMIT_VA, 1)[0] == 3, f"Tier {idx}: touched ME_LIMIT while ME_ACTIVE==0!"
        assert uc.mem_read(V130.STATE_VA + V130.S_ND_APPLIED_B, 1)[0] == 0

        uc.mem_write(V130.ME_ACTIVE_VA, b"\x01")
        tick_ks(uc, meta, 0)
        assert uc.mem_read(V130.ME_LIMIT_VA, 1)[0] == want_shots, f"Tier {idx}: got limit {uc.mem_read(V130.ME_LIMIT_VA, 1)[0]}, want {want_shots}"
        assert uc.mem_read(V130.STATE_VA + V130.S_ND_APPLIED_B, 1)[0] == 1
        assert uc.mem_read(V130.STATE_VA + V130.S_ND_SAVED_B, 1)[0] == 3

        uc.mem_write(V130.ME_ACTIVE_VA, b"\x00")
        tick_ks(uc, meta, 0)
        assert uc.mem_read(V130.ME_LIMIT_VA, 1)[0] == 3, f"Tier {idx}: failed to restore ME_LIMIT to 3!"
        assert uc.mem_read(V130.STATE_VA + V130.S_ND_APPLIED_B, 1)[0] == 0

    # 2. Complete Hands-Free Auto-Shoot Burst: ND4 (4 shots) end-to-end!
    uc.mem_write(V130.STATE_VA + V130.S_LIVEND_B, b"\x01")   # ND4 = 4 shots
    uc.mem_write(V130.STATE_VA + V130.S_ND_AUTO_B, b"\x01")  # Auto-Shoot ON
    uc.mem_write(V130.ME_ACTIVE_VA, b"\x01")
    uc.mem_write(V130.ME_COUNT_VA, b"\x00")
    uc.mem_write(V130.ME_PROMPT_VA, b"\x00")
    tick_ks(uc, meta, 0)
    assert uc.mem_read(V130.ME_LIMIT_VA, 1)[0] == 4
    assert uc.mem_read(V130.STATE_VA + V130.S_ND_AST_B, 1)[0] == 0

    # User presses shutter for Shot 1 & holds finger briefly -> cnt=1, prompt=1 -> ARM (state 1)
    uc.mem_write(V130.ME_COUNT_VA, b"\x01")
    uc.mem_write(V130.ME_PROMPT_VA, b"\x01")
    for _ in range(10):
        tick_ks(uc, meta, 0x300)  # finger still on shutter!
        assert uc.mem_read(V130.STATE_VA + V130.S_ND_AST_B, 1)[0] == 1
        assert struct.unpack("<H", uc.mem_read(V130.STATE_VA + V130.S_ND_TMR_H, 2))[0] == 0

    # User releases finger -> 15 ticks (~150 ms) debounce -> WAIT_PROMPT (state 2)
    for _ in range(15):
        tick_ks(uc, meta, 0)
    assert uc.mem_read(V130.STATE_VA + V130.S_ND_AST_B, 1)[0] == 2

    # Auto-shoot loop for shots 2, 3, 4!
    for shot_completed in (1, 2, 3):
        # Set ME_SEL_VA to junk (1=Retake) to prove livend_poll_v130 forces it to 0 (Next)!
        uc.mem_write(V130.ME_SEL_VA, struct.pack("<H", 1))
        for _ in range(15):
            lvl, press, rel = tick_ks(uc, meta, 0)
            assert (lvl, press, rel) == (0, 0, 0)
        assert uc.mem_read(V130.STATE_VA + V130.S_ND_AST_B, 1)[0] == 3  # WAIT_CLEAR
        assert struct.unpack("<H", uc.mem_read(V130.ME_SEL_VA, 2))[0] == 0, "ME_SEL_VA not forced to 0 (Next)!"
        assert struct.unpack("<I", uc.mem_read(V130.STATE_VA + V130.S_REPLAY, 4))[0] == 3
        assert struct.unpack("<I", uc.mem_read(V130.STATE_VA + V130.S_REPLAY_KEY, 4))[0] == 0x100

        # Next 3 ticks: exact Panasonic rising -> hold -> falling waveform for K_HALF (0x100)
        assert tick_ks(uc, meta, 0) == (0x100, 0x100, 0)
        assert tick_ks(uc, meta, 0) == (0x100, 0, 0)
        assert tick_ks(uc, meta, 0) == (0, 0, 0x100)

        # Camera clears prompt -> 18 ticks (~180 ms) settle -> injects K_HALF|K_FULL (0x300)!
        uc.mem_write(V130.ME_PROMPT_VA, b"\x00")
        for _ in range(18):
            assert tick_ks(uc, meta, 0) == (0, 0, 0)
        assert uc.mem_read(V130.STATE_VA + V130.S_ND_AST_B, 1)[0] == 4  # WAIT_SHOT
        assert tick_ks(uc, meta, 0) == (0x300, 0x300, 0)
        assert tick_ks(uc, meta, 0) == (0x300, 0, 0)
        assert tick_ks(uc, meta, 0) == (0, 0, 0x300)

        # Camera takes next exposure (25 ticks later) -> cnt increments & prompt returns!
        for _ in range(25):
            assert tick_ks(uc, meta, 0) == (0, 0, 0)
        uc.mem_write(V130.ME_COUNT_VA, bytes([shot_completed + 1]))
        uc.mem_write(V130.ME_PROMPT_VA, b"\x01")
        tick_ks(uc, meta, 0)
        assert uc.mem_read(V130.STATE_VA + V130.S_ND_AST_B, 1)[0] == 2  # back to WAIT_PROMPT

    # Final Shot 4 reached (cnt == 4 == target): MUST select Exit (2) + inject K_HALF (0x100) + return to IDLE (0)!
    uc.mem_write(V130.ME_SEL_VA, struct.pack("<H", 0))
    for _ in range(15):
        assert tick_ks(uc, meta, 0) == (0, 0, 0)
    assert struct.unpack("<H", uc.mem_read(V130.ME_SEL_VA, 2))[0] == 2, "Final shot did NOT force ME_SEL_VA=2 (Exit)!"
    assert uc.mem_read(V130.STATE_VA + V130.S_ND_AST_B, 1)[0] == 0, "Final shot did NOT return to IDLE!"
    assert tick_ks(uc, meta, 0) == (0x100, 0x100, 0)
    assert tick_ks(uc, meta, 0) == (0x100, 0, 0)
    assert tick_ks(uc, meta, 0) == (0, 0, 0x100)

    # Camera saves & exits Multiple Exposure -> [ME_LIMIT_VA] restored to 3!
    uc.mem_write(V130.ME_ACTIVE_VA, b"\x00")
    uc.mem_write(V130.ME_PROMPT_VA, b"\x00")
    tick_ks(uc, meta, 0)
    assert uc.mem_read(V130.ME_LIMIT_VA, 1)[0] == 3

    # 3. Instant Hardware-Key Abort Guard (during states 2, 3, and 4!)
    for test_state, abort_key in ((2, 0x40), (3, 0x10), (4, 0x400)):
        uc.mem_write(V130.STATE_VA + V130.S_LIVEND_B, b"\x03")   # ND16
        uc.mem_write(V130.ME_ACTIVE_VA, b"\x01")
        uc.mem_write(V130.ME_COUNT_VA, b"\x01")
        uc.mem_write(V130.ME_PROMPT_VA, b"\x01" if test_state == 2 else b"\x00")
        uc.mem_write(V130.STATE_VA + V130.S_ND_AST_B, bytes([test_state]))
        uc.mem_write(V130.STATE_VA + V130.S_ND_TMR_H, struct.pack("<H", 5))
        tick_ks(uc, meta, abort_key)
        assert uc.mem_read(V130.STATE_VA + V130.S_ND_AST_B, 1)[0] == 5, f"Abort failed in state {test_state} key {abort_key:#x}!"
        for t_i in range(60):
            tick_ks(uc, meta, 0)
            rep = struct.unpack("<I", uc.mem_read(V130.STATE_VA + V130.S_REPLAY, 4))[0]
            rkey = struct.unpack("<I", uc.mem_read(V130.STATE_VA + V130.S_REPLAY_KEY, 4))[0]
            if rep:
                # Only short-press replay of the trigger key itself (0x10) is permitted, NEVER shutter/Next!
                assert rkey == abort_key and t_i < 4, f"Unexpected Live ND replay {rkey:#x} at tick {t_i}!"
        assert struct.unpack("<I", uc.mem_read(V130.STATE_VA + V130.S_REPLAY, 4))[0] == 0
        uc.mem_write(V130.ME_ACTIVE_VA, b"\x00")
        tick_ks(uc, meta, 0)
        assert uc.mem_read(V130.STATE_VA + V130.S_ND_AST_B, 1)[0] == 0
        assert uc.mem_read(V130.ME_LIMIT_VA, 1)[0] == 3

    # 4. Manual Mode (S_ND_AUTO_B == 0): overrides limit to 32, injects ZERO keys!
    uc.mem_write(V130.STATE_VA + V130.S_LIVEND_B, b"\x04")   # ND32
    uc.mem_write(V130.STATE_VA + V130.S_ND_AUTO_B, b"\x00")  # Manual
    uc.mem_write(V130.ME_ACTIVE_VA, b"\x01")
    uc.mem_write(V130.ME_COUNT_VA, b"\x01")
    uc.mem_write(V130.ME_PROMPT_VA, b"\x01")
    for _ in range(100):
        assert tick_ks(uc, meta, 0) == (0, 0, 0)
    assert uc.mem_read(V130.ME_LIMIT_VA, 1)[0] == 32
    assert uc.mem_read(V130.STATE_VA + V130.S_ND_AST_B, 1)[0] == 0

    # 5. Live ND OFF while active -> instant atomic restore to 3!
    uc.mem_write(V130.STATE_VA + V130.S_LIVEND_B, b"\x00")
    tick_ks(uc, meta, 0)
    assert uc.mem_read(V130.ME_LIMIT_VA, 1)[0] == 3
    assert uc.mem_read(V130.STATE_VA + V130.S_ND_APPLIED_B, 1)[0] == 0

    print("[PASS] Gate V13.0-LIVEND-FSM: all 5 tiers ND4..ND64 + full 4-shot hands-free burst "
          "(exact 3-tick 0x100/0x300 + final Exit) + instant key-abort + manual mode + atomic restore PASS")


def render_v130_pngs_and_reset(blob: bytes, prog: bytes, make_sim_fn) -> None:
    uc, _, meta = make_sim_fn(blob, prog, hwfs=True)
    VER110.run_fn(uc, V130.INST_VA)
    uc.mem_write(V130.ME_LIMIT_VA, b"\x03")
    uc.mem_write(V130.STATE_VA + V2.S_SW30, struct.pack("<I", 0x100 & V130.SW30_MASK))
    uc.mem_write(V130.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))

    def _save_png(fname: str) -> None:
        VER110.run_fn(uc, V130.REDRAW_VA, r0=1)
        VER110.save_fb_png(bytes(uc.mem_read(VER110.FB_A, 480 * 4096)), os.path.join(V130.OUT_DIR, fname))

    # Open Page 4 (曝光与辅助) Row 0 -> Open Sub-Picker 7 (Live ND 档位) -> Bank-0 Wheel x3 -> ND16 16张!
    uc.mem_write(V130.STATE_VA + V2.S_PAGE, struct.pack("<I", 4))
    uc.mem_write(V130.STATE_VA + V2.S_ROW, struct.pack("<I", 0))
    VER110.press_key(uc, meta, 0x10)  # open Sub-Picker 7
    assert uc.mem_read(V130.STATE_VA + V130.S_SP_ID_B, 1)[0] == 7
    for _ in range(3):
        VER121.send_bank0_wheel(uc, meta, V130.DIAL_B0_CW)
    assert uc.mem_read(V130.STATE_VA + V130.S_SP_SEL_B, 1)[0] == 3
    _save_png("wysiwyg_v130_subpicker_nd.png")

    # Confirm ND16 -> back to Page 4 -> render Page 4 showing ND16 + ND自动连拍 开!
    VER110.press_key(uc, meta, 0x10)
    assert uc.mem_read(V130.STATE_VA + V130.S_LIVEND_B, 1)[0] == 3
    _save_png("wysiwyg_v130_page4_exp.png")

    # Test Page 4 Row 3 toggle (ND 自动连拍: 1 -> 0)
    uc.mem_write(V130.STATE_VA + V2.S_ROW, struct.pack("<I", 3))
    VER110.press_key(uc, meta, 0x10)
    assert uc.mem_read(V130.STATE_VA + V130.S_ND_AUTO_B, 1)[0] == 0

    # Simulate active Multiple Exposure override (ME_LIMIT_VA -> 16) then Page 5 Row 4 About & Row 2 Reset All!
    uc.mem_write(V130.ME_ACTIVE_VA, b"\x01")
    uc.mem_write(V130.ME_LIMIT_VA, b"\x03")
    uc.mem_write(V130.STATE_VA + V2.S_FLAGS, struct.pack("<I", 0))
    tick_ks(uc, meta, 0)
    assert uc.mem_read(V130.ME_LIMIT_VA, 1)[0] == 16
    uc.mem_write(V130.STATE_VA + V2.S_FLAGS, struct.pack("<I", 1))

    uc.mem_write(V130.STATE_VA + V2.S_PAGE, struct.pack("<I", 5))
    uc.mem_write(V130.STATE_VA + V2.S_ROW, struct.pack("<I", 4))
    _save_png("wysiwyg_v130_about.png")

    # Reset All (Page 5 Row 2) -> clears Live ND, restores ND Auto=1, AND restores [ME_LIMIT_VA] = 3!
    uc.mem_write(V130.STATE_VA + V2.S_ROW, struct.pack("<I", 2))
    VER110.press_key(uc, meta, 0x10)
    assert uc.mem_read(V130.STATE_VA + V130.S_LIVEND_B, 1)[0] == 0
    assert uc.mem_read(V130.STATE_VA + V130.S_ND_AUTO_B, 1)[0] == 1
    assert uc.mem_read(V130.STATE_VA + V130.S_ND_APPLIED_B, 1)[0] == 0
    assert uc.mem_read(V130.ME_LIMIT_VA, 1)[0] == 3
    print(f"[PASS] Gate V13.0-WYSIWYG+RESET: 3 PNGs rendered + Bank-0 Wheel 0% leak + "
          f"Reset All restored ME_LIMIT=3 & ND_AUTO=1 ({meta['_poison']['dcache_calls']} poisoned DCACHE calls!)")


def main() -> None:
    print("=== G95 NOVA v13.0-zh FULL SHIFT-LEFT + LIVE ND FSM + STRICT AAPCS POISON VERIFICATION ===")
    V130._sync_vas()
    VER120.V12 = V130
    VER121.V121 = V130
    VER123.V123 = V130
    VER120._patch_ver110_for_v12()
    VER110.ALLOWED_EXT_THUMB_BRANCHES.add(V130.LIVEND_VA)
    VER110.fr_code_len = lambda: json.load(
        open(os.path.join(V130.OUT_DIR, "build_meta.json"), encoding="utf-8")
    )["budget"]["font_read_v130"]["len"]
    orig_make_sim = VER120.make_sim_v12
    pb = open(PB_PATH, "rb").read()

    def make_sim_poisoned(blob: bytes, prog: bytes, hwfs: bool = True):
        uc, vfs, meta = orig_make_sim(blob, prog, hwfs=hwfs)
        # Map Table[21] 4K 25p/30p rows, postboot1 LPCM string page, and G95 Multiple Exposure RAM pages!
        t21_rt = A.program_link_to_runtime(0x04844E00)
        uc.mem_write(t21_rt, prog[0x04844E00 - A.PROGRAM_LINK_BASE : 0x04845000 - A.PROGRAM_LINK_BASE])
        lp_page = V130.NAT_LPCM_STR_VA & ~0xFFF
        uc.mem_map(lp_page, 0x1000)
        pb_off = lp_page - A.POSTBOOT_RT_BASE
        uc.mem_write(lp_page, pb[pb_off : pb_off + 0x1000])
        # Zero-init ME UI RAM (0x06174000..0x06179000 is already inside orig_make_sim's RAM mapping)
        uc.mem_write(0x06174000, b"\x00" * 0x5000)
        meta["_poison"] = install_aapcs_poison_v130(uc)
        return uc, vfs, meta

    VER120.make_sim_v12 = make_sim_poisoned
    blob = open(V130.OUT, "rb").read()
    prog = open(PROG_PATH, "rb").read()

    run_preflight_v130(blob, prog, pb)
    n_ins = VER110.audit_binary_isa(blob)
    n_lnd = audit_livend_isa(blob)
    assert V130.STATE_MAGIC == int.from_bytes(b"N130", "little")
    print(f"[PASS] Gate V13.0-ISA: {n_ins} base insns + {n_lnd} livend_poll insns, 0 DIV, 0 rogue BL, State Magic N130")

    VER120.run_gate_1_hooks_and_teardown(blob, prog)
    run_gate_v130_livend_fsm(blob, prog, make_sim_poisoned)
    VER123.run_gate_v123_4k_safe(blob, prog, make_sim_poisoned)
    VER123.run_gate_v123_aac_and_3pages(blob, prog, make_sim_poisoned)
    render_v130_pngs_and_reset(blob, prog, make_sim_poisoned)
    print("\nALL NOVA v13.0-zh FULL SHIFT-LEFT + LIVE ND FSM + STRICT AAPCS POISON GATES PASSED!")


if __name__ == "__main__":
    main()
