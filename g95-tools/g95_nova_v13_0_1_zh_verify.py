#!/usr/bin/env python3
"""Full Shift-Left Unicorn Verification for NOVA v13.0.1-zh (2-Stage Live ND Shutter Press + AAPCS Poison)."""
from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
import sys
import zlib

from capstone import CS_ARCH_ARM, CS_MODE_THUMB, Cs

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v11_0_zh_verify as VER110                         # noqa: E402
import g95_nova_v12_0_zh_verify as VER120                         # noqa: E402
import g95_nova_v12_1_zh_verify as VER121                         # noqa: E402
import g95_nova_v12_3_zh_verify as VER123                         # noqa: E402
import g95_nova_v13_0_zh_verify as VER130                         # noqa: E402
import g95_nova_v13_0_1_zh_build as V1301                         # noqa: E402

PROG_PATH = VER120.PROG_PATH
PB_PATH = VER123.PB_PATH
REPORT_PATH = os.path.join(BASE, "research/preflight/nova_v13_0_1_zh_2026-12-20.json")


def run_preflight_v1301(blob: bytes, prog: bytes, pb: bytes) -> None:
    font = open(V1301.OUT_FONT, "rb").read()
    meta = json.load(open(os.path.join(V1301.OUT_DIR, "build_meta.json"), encoding="utf-8"))
    checks = []

    def chk(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "pass": bool(ok), "detail": detail})
        if not ok:
            raise AssertionError(f"PREFLIGHT FAIL [{name}]: {detail}")

    for cmd_name, cmd in (
        ("g95_addr_self_test", [sys.executable, os.path.join(BASE, "g95-tools/g95_addr.py")]),
        ("g95_addr_lint", [
            sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
            os.path.join(BASE, "g95-tools/g95_nova_v13_0_1_zh_build.py"),
            os.path.join(BASE, "g95-tools/g95_nova_v13_0_1_zh_verify.py"),
        ]),
        ("g95_tag_lint", [
            sys.executable, os.path.join(BASE, "g95-tools/g95_tag_lint.py"),
            os.path.join(BASE, "g95-tools/g95_nova_v13_0_1_zh_build.py"),
        ]),
    ):
        r = subprocess.run(cmd, capture_output=True, text=True)
        chk(cmd_name, r.returncode == 0, (r.stdout + r.stderr).strip().splitlines()[-1])

    tmp = bytearray(blob)
    tmp[0x14:0x18] = b"\x00\x00\x00\x00"
    chk("plugin_crc32", blob[:4] == b"G95P" and len(blob) == V1301.PLUGIN_SIZE and
        struct.unpack_from("<I", blob, 0x14)[0] == (zlib.crc32(tmp) & 0xFFFFFFFF), f"{len(blob)} B")
    f_pay = font[V1301.FONT_HDR_BYTES:]
    chk("font_crc32", font[:4] == b"G95F" and
        struct.unpack_from("<I", font, 16)[0] == (zlib.crc32(f_pay) & 0xFFFFFFFF), f"{len(font)} B")
    chk("glyph_card", meta["glyphs"] <= 254 and meta["max_card_px"] <= 240,
        f"glyphs={meta['glyphs']}/254, max_card={meta['max_card_px']}/240px")
    chk("livend_budget", meta["budget"]["livend_poll_v130"]["len"] <= V1301.LIVEND_MAX,
        f"{meta['budget']['livend_poll_v130']['len']}/{V1301.LIVEND_MAX} B")
    chk("reserve_positive", meta["free_for_new_code"] > 20000, f"free={meta['free_for_new_code']} B")

    os.makedirs(os.path.dirname(REPORT_PATH), exist_ok=True)
    rep = {
        "version": "NOVA v13.0.1-zh",
        "date": "2026-12-20",
        "plugin_sha256": hashlib.sha256(blob).hexdigest(),
        "font_sha256": hashlib.sha256(font).hexdigest(),
        "state_magic": "N131",
        "total_checks": len(checks),
        "passed": sum(1 for c in checks if c["pass"]),
        "verdict": "PASS",
        "checks": checks,
    }
    open(REPORT_PATH, "w", encoding="utf-8").write(json.dumps(rep, indent=2, ensure_ascii=False) + "\n")
    print(f"[PASS] Preflight v13.0.1: {rep['passed']}/{rep['total_checks']} checks -> {REPORT_PATH}")


def run_gate_v1301_2stage_fsm(blob: bytes, prog: bytes, make_sim_fn) -> None:
    """Verify full 4-shot ND4 burst with authentic 2-stage S1 (ticks 1..18) -> S1+S2 (ticks 19..40) -> Release (41),
    early release when shot completes during S1+S2 hold, and stuck-shutter-proof instant physical-key abort!"""
    uc, _, meta = make_sim_fn(blob, prog, hwfs=True)
    VER110.run_fn(uc, V1301.INST_VA)
    assert uc.mem_read(V1301.STATE_VA + V1301.S_ND_AUTO_B, 1)[0] == 1

    uc.mem_write(V1301.ME_LIMIT_VA, b"\x03")
    uc.mem_write(V1301.ME_SEL_VA, struct.pack("<H", 0))

    # 1. Full 4-shot ND4 burst with exact 2-stage S1 -> S1+S2 -> Release verification!
    uc.mem_write(V1301.STATE_VA + V1301.S_LIVEND_B, b"\x01")  # ND4 = 4 shots
    uc.mem_write(V1301.ME_ACTIVE_VA, b"\x01")
    uc.mem_write(V1301.ME_COUNT_VA, b"\x01")
    uc.mem_write(V1301.ME_PROMPT_VA, b"\x01")

    # Shot 1 finger held -> WAIT_REL resets timer cleanly -> release 12 ticks -> WAIT_PROMPT (2)
    for _ in range(5):
        VER130.tick_ks(uc, meta, 0x300)
        assert uc.mem_read(V1301.STATE_VA + V1301.S_ND_AST_B, 1)[0] == 1
    for _ in range(12):
        VER130.tick_ks(uc, meta, 0)
    assert uc.mem_read(V1301.STATE_VA + V1301.S_ND_AST_B, 1)[0] == 2

    for shot_completed in (1, 2, 3):
        # 10 ticks -> confirm Next (ME_SEL=0, K_HALF 3-tick replay) -> State 3 (WAIT_CLEAR)
        for _ in range(10):
            assert VER130.tick_ks(uc, meta, 0) == (0, 0, 0)
        assert uc.mem_read(V1301.STATE_VA + V1301.S_ND_AST_B, 1)[0] == 3
        assert struct.unpack("<H", uc.mem_read(V1301.ME_SEL_VA, 2))[0] == 0
        assert VER130.tick_ks(uc, meta, 0) == (0x100, 0x100, 0)
        assert VER130.tick_ks(uc, meta, 0) == (0x100, 0, 0)
        assert VER130.tick_ks(uc, meta, 0) == (0, 0, 0x100)

        # Prompt clears -> 25 ticks (~500 ms) live-view settle -> State 4 (SHUTTER_PRESS)
        uc.mem_write(V1301.ME_PROMPT_VA, b"\x00")
        for _ in range(25):
            assert VER130.tick_ks(uc, meta, 0) == (0, 0, 0)
        assert uc.mem_read(V1301.STATE_VA + V1301.S_ND_AST_B, 1)[0] == 4

        # Tick 1: S1 rising edge (level=0x100, press=0x100, rel=0)
        assert VER130.tick_ks(uc, meta, 0) == (0x100, 0x100, 0)
        # Ticks 2..18: S1 hold (level=0x100, press=0, rel=0) -> AF locks!
        for _ in range(17):
            assert VER130.tick_ks(uc, meta, 0) == (0x100, 0, 0)
        # Tick 19: S2 rising edge while S1 stays held (level=0x300, press=0x200, rel=0)!
        assert VER130.tick_ks(uc, meta, 0) == (0x300, 0x200, 0)

        if shot_completed == 2:
            # Test EARLY RELEASE: camera finishes exposure at tick 25 -> immediate clean release!
            for _ in range(5):
                assert VER130.tick_ks(uc, meta, 0) == (0x300, 0, 0)
            uc.mem_write(V1301.ME_COUNT_VA, bytes([shot_completed + 1]))
            uc.mem_write(V1301.ME_PROMPT_VA, b"\x01")
            assert VER130.tick_ks(uc, meta, 0) == (0, 0, 0x300)
            assert uc.mem_read(V1301.STATE_VA + V1301.S_ND_AST_B, 1)[0] == 6
            # Next tick in State 6 sees cnt > lcnt && prompt == 1 -> State 2!
            VER130.tick_ks(uc, meta, 0)
            assert uc.mem_read(V1301.STATE_VA + V1301.S_ND_AST_B, 1)[0] == 2
        else:
            # Ticks 20..40: full S1+S2 hold (level=0x300, press=0, rel=0)
            for _ in range(21):
                assert VER130.tick_ks(uc, meta, 0) == (0x300, 0, 0)
            # Tick 41: clean release (level=0, press=0, rel=0x300) -> State 6 (WAIT_SHOT)
            assert VER130.tick_ks(uc, meta, 0) == (0, 0, 0x300)
            assert uc.mem_read(V1301.STATE_VA + V1301.S_ND_AST_B, 1)[0] == 6
            # Long exposure wait (50 ticks) -> shot completes -> State 2!
            for _ in range(50):
                assert VER130.tick_ks(uc, meta, 0) == (0, 0, 0)
            uc.mem_write(V1301.ME_COUNT_VA, bytes([shot_completed + 1]))
            uc.mem_write(V1301.ME_PROMPT_VA, b"\x01")
            VER130.tick_ks(uc, meta, 0)
            assert uc.mem_read(V1301.STATE_VA + V1301.S_ND_AST_B, 1)[0] == 2

    # Final Shot 4 -> Exit (ME_SEL=2) + K_HALF (0x100) -> IDLE (0) + atomic restore on exit!
    for _ in range(10):
        assert VER130.tick_ks(uc, meta, 0) == (0, 0, 0)
    assert struct.unpack("<H", uc.mem_read(V1301.ME_SEL_VA, 2))[0] == 2
    assert uc.mem_read(V1301.STATE_VA + V1301.S_ND_AST_B, 1)[0] == 0
    assert VER130.tick_ks(uc, meta, 0) == (0x100, 0x100, 0)
    assert VER130.tick_ks(uc, meta, 0) == (0x100, 0, 0)
    assert VER130.tick_ks(uc, meta, 0) == (0, 0, 0x100)

    # 2. Stuck-shutter-proof instant physical-key abort MID-PRESS (State 4 while S1+S2 held)!
    uc.mem_write(V1301.STATE_VA + V1301.S_ND_AST_B, b"\x04")
    uc.mem_write(V1301.STATE_VA + V1301.S_ND_TMR_H, struct.pack("<H", 25))
    uc.mem_write(V1301.ME_PROMPT_VA, b"\x00")
    lvl, press, rel = VER130.tick_ks(uc, meta, 0x40)  # user presses DISP!
    assert (lvl & 0x300) == 0 and (rel & 0x300) == 0x300, "Abort during State 4 did NOT release 0x300!"
    assert uc.mem_read(V1301.STATE_VA + V1301.S_ND_AST_B, 1)[0] == 5

    # Exit ME -> clean reset & atomic restore ME_LIMIT=3!
    uc.mem_write(V1301.ME_ACTIVE_VA, b"\x00")
    VER130.tick_ks(uc, meta, 0)
    assert uc.mem_read(V1301.STATE_VA + V1301.S_ND_AST_B, 1)[0] == 0
    assert uc.mem_read(V1301.ME_LIMIT_VA, 1)[0] == 3
    print("[PASS] Gate V13.0.1-2STAGE-FSM: authentic S1(1..18)->S1+S2(19..40)->Rel(41) + early-release + "
          "stuck-shutter-proof abort + final Exit + atomic restore PASS")


def main() -> None:
    print("=== G95 NOVA v13.0.1-zh FULL SHIFT-LEFT + 2-STAGE SHUTTER + STRICT AAPCS POISON VERIFICATION ===")
    V1301._sync_vas()
    VER120.V12 = V1301
    VER121.V121 = V1301
    VER123.V123 = V1301
    VER130.V130 = V1301
    VER120._patch_ver110_for_v12()
    VER110.ALLOWED_EXT_THUMB_BRANCHES.add(V1301.LIVEND_VA)
    VER110.fr_code_len = lambda: json.load(
        open(os.path.join(V1301.OUT_DIR, "build_meta.json"), encoding="utf-8")
    )["budget"]["font_read_v130"]["len"]
    orig_make_sim = VER120.make_sim_v12
    pb = open(PB_PATH, "rb").read()

    def make_sim_poisoned(blob: bytes, prog: bytes, hwfs: bool = True):
        uc, vfs, meta = orig_make_sim(blob, prog, hwfs=hwfs)
        t21_rt = A.program_link_to_runtime(0x04844E00)
        uc.mem_write(t21_rt, prog[0x04844E00 - A.PROGRAM_LINK_BASE : 0x04845000 - A.PROGRAM_LINK_BASE])
        lp_page = V1301.NAT_LPCM_STR_VA & ~0xFFF
        uc.mem_map(lp_page, 0x1000)
        pb_off = lp_page - A.POSTBOOT_RT_BASE
        uc.mem_write(lp_page, pb[pb_off : pb_off + 0x1000])
        uc.mem_write(0x06174000, b"\x00" * 0x5000)
        meta["_poison"] = VER130.install_aapcs_poison_v130(uc)
        return uc, vfs, meta

    VER120.make_sim_v12 = make_sim_poisoned
    blob = open(V1301.OUT, "rb").read()
    prog = open(PROG_PATH, "rb").read()

    run_preflight_v1301(blob, prog, pb)
    n_ins = VER110.audit_binary_isa(blob)
    n_lnd = VER130.audit_livend_isa(blob)
    assert V1301.STATE_MAGIC == int.from_bytes(b"N131", "little")
    print(f"[PASS] Gate V13.0.1-ISA: {n_ins} base + {n_lnd} livend_poll insns, 0 DIV, 0 rogue BL, State Magic N131")

    VER120.run_gate_1_hooks_and_teardown(blob, prog)
    run_gate_v1301_2stage_fsm(blob, prog, make_sim_poisoned)
    VER123.run_gate_v123_4k_safe(blob, prog, make_sim_poisoned)
    VER123.run_gate_v123_aac_and_3pages(blob, prog, make_sim_poisoned)
    VER130.render_v130_pngs_and_reset(blob, prog, make_sim_poisoned)
    print("\nALL NOVA v13.0.1-zh FULL SHIFT-LEFT + 2-STAGE SHUTTER + STRICT AAPCS POISON GATES PASSED!")


if __name__ == "__main__":
    main()
