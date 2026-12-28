#!/usr/bin/env python3
"""Full Shift-Left Unicorn Verification for NOVA v13.0.2-zh WITH HARDWARE-FAITHFUL KEY_TARGET FALLING EDGES!

Key upgrade in simulator fidelity (Rule 14 Shift-Left):
  - `tick_ks_hw()` faithfully models real G95 `KEY_TARGET` (`0x0426FCE4`): before calling `KEY_STUB_VA`,
    it reads the previous `ks[0]` (`0x06258348`) left by our last tick and computes real hardware
    falling edges `ks[3] = prev_ks0 & ~raw_gpio` and rising edges `ks[1] = raw_gpio & ~prev_ks0`!
  - Under this hardware-faithful model, v13.0.1's missing `bic [r4,#0x0c], #0x300` bug would FAIL
    immediately on Tick 2; v13.0.2 proves 0% spurious `ks[1]/ks[2]/ks[3]` edges across a complete
    **8-shot ND8 burst**, plus smart retry when `CAP_BUSY_VA == 0`, long-exposure patience when
    `CAP_BUSY_VA == 1`, and stuck-shutter-proof instant physical-key abort!
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
import sys
import zlib

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_nova_v11_0_zh_verify as VER110                         # noqa: E402
import g95_nova_v12_0_zh_verify as VER120                         # noqa: E402
import g95_nova_v12_1_zh_verify as VER121                         # noqa: E402
import g95_nova_v12_3_zh_verify as VER123                         # noqa: E402
import g95_nova_v13_0_zh_verify as VER130                         # noqa: E402
import g95_nova_v13_0_2_zh_build as V1302                         # noqa: E402

PROG_PATH = VER120.PROG_PATH
PB_PATH = VER123.PB_PATH
REPORT_PATH = os.path.join(BASE, "research/preflight/nova_v13_0_2_zh_2026-12-21.json")


def tick_ks_hw(uc, meta: dict, raw_gpio: int = 0) -> tuple[int, int, int, int]:
    """Hardware-faithful `KEY_TARGET` (`0x0426FCE4`): computes real rising/falling edges against PREVIOUS `ks[0]`!"""
    prev_ks0 = struct.unpack("<I", uc.mem_read(V1302.KEY_STATE, 4))[0]
    rise = raw_gpio & ~prev_ks0
    fall = prev_ks0 & ~raw_gpio
    meta["ks_w0"], meta["ks_w1"], meta["ks_w2"], meta["ks_w3"] = raw_gpio, rise, 0, fall
    VER110.run_fn(uc, V1302.KEY_STUB_VA)
    return struct.unpack("<IIII", uc.mem_read(V1302.KEY_STATE, 16))


def run_preflight_v1302(blob: bytes) -> None:
    font = open(V1302.OUT_FONT, "rb").read()
    meta = json.load(open(os.path.join(V1302.OUT_DIR, "build_meta.json"), encoding="utf-8"))
    checks = []

    def chk(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "pass": bool(ok), "detail": detail})
        if not ok:
            raise AssertionError(f"PREFLIGHT FAIL [{name}]: {detail}")

    for cmd_name, cmd in (
        ("g95_addr_self_test", [sys.executable, os.path.join(BASE, "g95-tools/g95_addr.py")]),
        ("g95_addr_lint", [
            sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
            os.path.join(BASE, "g95-tools/g95_nova_v13_0_2_zh_build.py"),
            os.path.join(BASE, "g95-tools/g95_nova_v13_0_2_zh_verify.py"),
        ]),
        ("g95_tag_lint", [
            sys.executable, os.path.join(BASE, "g95-tools/g95_tag_lint.py"),
            os.path.join(BASE, "g95-tools/g95_nova_v13_0_2_zh_build.py"),
        ]),
    ):
        r = subprocess.run(cmd, capture_output=True, text=True)
        chk(cmd_name, r.returncode == 0, (r.stdout + r.stderr).strip().splitlines()[-1])

    tmp = bytearray(blob)
    tmp[0x14:0x18] = b"\x00\x00\x00\x00"
    chk("plugin_crc32", blob[:4] == b"G95P" and len(blob) == V1302.PLUGIN_SIZE and
        struct.unpack_from("<I", blob, 0x14)[0] == (zlib.crc32(tmp) & 0xFFFFFFFF), f"{len(blob)} B")
    f_pay = font[V1302.FONT_HDR_BYTES:]
    chk("font_crc32", font[:4] == b"G95F" and
        struct.unpack_from("<I", font, 16)[0] == (zlib.crc32(f_pay) & 0xFFFFFFFF), f"{len(font)} B")
    chk("glyph_card", meta["glyphs"] <= 254 and meta["max_card_px"] <= 240,
        f"glyphs={meta['glyphs']}/254, max_card={meta['max_card_px']}/240px")
    chk("livend_budget", meta["budget"]["livend_poll_v130"]["len"] <= V1302.LIVEND_MAX,
        f"{meta['budget']['livend_poll_v130']['len']}/{V1302.LIVEND_MAX} B")

    os.makedirs(os.path.dirname(REPORT_PATH), exist_ok=True)
    rep = {
        "version": "NOVA v13.0.2-zh",
        "date": "2026-12-21",
        "plugin_sha256": hashlib.sha256(blob).hexdigest(),
        "font_sha256": hashlib.sha256(font).hexdigest(),
        "state_magic": "N132",
        "total_checks": len(checks),
        "passed": sum(1 for c in checks if c["pass"]),
        "verdict": "PASS",
        "checks": checks,
    }
    open(REPORT_PATH, "w", encoding="utf-8").write(json.dumps(rep, indent=2, ensure_ascii=False) + "\n")
    print(f"[PASS] Preflight v13.0.2: {rep['passed']}/{rep['total_checks']} checks -> {REPORT_PATH}")


def run_gate_v1302_hw_faithful_nd8(blob: bytes, prog: bytes, make_sim_fn) -> None:
    """Complete 8-shot ND8 burst under HARDWARE-FAITHFUL `KEY_TARGET` (`ks[3] = prev_ks0 & ~raw_gpio`)!
    Tests:
      - 0% spurious `ks[3]` falling edges on ALL hold & S2-rise ticks across all 7 auto-shots (2..8)!
      - Shot 3: simulates camera dropping attempt 1 while idle (`CAP_BUSY_VA == 0`) -> verifies auto-retry (state 6->9->7)!
      - Shot 5: simulates a real 2.5 s long exposure (`CAP_BUSY_VA == 1`) -> verifies NO premature retry!
      - Shot 7: simulates early completion during S1+S2 hold -> immediate clean release!
      - Shot 8: final `[ME_SEL_VA]=2 (Exit)` + `K_HALF` -> IDLE -> exit ME restores `[ME_LIMIT_VA]=3`!
    """
    uc, _, meta = make_sim_fn(blob, prog, hwfs=True)
    VER110.run_fn(uc, V1302.INST_VA)
    uc.mem_write(V1302.ME_LIMIT_VA, b"\x03")
    uc.mem_write(V1302.CAP_BUSY_VA, b"\x00")
    uc.mem_write(V1302.KEY_STATE, b"\x00" * 16)

    # Enable ND8 (mode=2 -> 8 shots), Auto=ON, enter Multiple Exposure, take Shot 1!
    uc.mem_write(V1302.STATE_VA + V1302.S_LIVEND_B, b"\x02")
    uc.mem_write(V1302.ME_ACTIVE_VA, b"\x01")
    uc.mem_write(V1302.ME_COUNT_VA, b"\x01")
    uc.mem_write(V1302.ME_PROMPT_VA, b"\x01")
    for _ in range(4):
        tick_ks_hw(uc, meta, 0x300)
    assert uc.mem_read(V1302.ME_LIMIT_VA, 1)[0] == 8
    for _ in range(12):
        tick_ks_hw(uc, meta, 0)
    assert uc.mem_read(V1302.STATE_VA + V1302.S_ND_AST_B, 1)[0] == 2

    def _verify_clean_2stage_press(early_complete_cnt: int | None = None):
        assert tick_ks_hw(uc, meta, 0) == (0x100, 0x100, 0, 0), "Tick 1 S1 rise dirty!"
        for t in range(2, 16):
            # UNDER HW-FAITHFUL KEY_TARGET, prev_ks0=0x100 generates ks[3]=0x100 BEFORE our stub runs!
            # Our stub MUST wipe ks[3] back to 0 on EVERY SINGLE HOLD TICK!
            assert tick_ks_hw(uc, meta, 0) == (0x100, 0, 0, 0), f"Tick {t} S1 hold leaked ks[3]!"
        assert tick_ks_hw(uc, meta, 0) == (0x300, 0x200, 0, 0), "Tick 16 S2 rise leaked ks[3]!"
        if early_complete_cnt is not None:
            for t in range(17, 22):
                assert tick_ks_hw(uc, meta, 0) == (0x300, 0, 0, 0), f"Tick {t} S1+S2 hold leaked ks[3]!"
            uc.mem_write(V1302.ME_COUNT_VA, bytes([early_complete_cnt]))
            uc.mem_write(V1302.ME_PROMPT_VA, b"\x01")
            assert tick_ks_hw(uc, meta, 0) == (0, 0, 0, 0x300), "Early release dirty!"
            return
        for t in range(17, 36):
            assert tick_ks_hw(uc, meta, 0) == (0x300, 0, 0, 0), f"Tick {t} S1+S2 hold leaked ks[3]!"
        assert tick_ks_hw(uc, meta, 0) == (0, 0, 0, 0x300), "Tick 36 release dirty!"

    # Auto-shoot shots 2, 3, 4, 5, 6, 7, 8!
    for shot_completed in range(1, 8):
        next_shot = shot_completed + 1
        # Prompt settle (10 ticks) -> Next + 3-tick K_HALF
        for _ in range(10):
            assert tick_ks_hw(uc, meta, 0) == (0, 0, 0, 0)
        assert uc.mem_read(V1302.STATE_VA + V1302.S_ND_AST_B, 1)[0] == 3
        assert tick_ks_hw(uc, meta, 0) == (0x100, 0x100, 0, 0)
        assert tick_ks_hw(uc, meta, 0) == (0x100, 0, 0, 0)
        assert tick_ks_hw(uc, meta, 0) == (0, 0, 0, 0x100)

        # Prompt clears -> 25 ticks live-view settle -> State 4
        uc.mem_write(V1302.ME_PROMPT_VA, b"\x00")
        for _ in range(25):
            assert tick_ks_hw(uc, meta, 0) == (0, 0, 0, 0)
        assert uc.mem_read(V1302.STATE_VA + V1302.S_ND_AST_B, 1)[0] == 4

        if next_shot == 7:
            _verify_clean_2stage_press(early_complete_cnt=7)
            assert uc.mem_read(V1302.STATE_VA + V1302.S_ND_AST_B, 1)[0] == 6
            tick_ks_hw(uc, meta, 0)
            assert uc.mem_read(V1302.STATE_VA + V1302.S_ND_AST_B, 1)[0] == 2
        elif next_shot == 3:
            # Attempt 1 dropped while idle (CAP_BUSY_VA == 0) -> 90 ticks later auto-retries (State 9)!
            _verify_clean_2stage_press()
            assert uc.mem_read(V1302.STATE_VA + V1302.S_ND_AST_B, 1)[0] == 6
            for _ in range(90):
                assert tick_ks_hw(uc, meta, 0) == (0, 0, 0, 0)
            assert uc.mem_read(V1302.STATE_VA + V1302.S_ND_AST_B, 1)[0] == 9, "Auto-retry did NOT trigger!"
            _verify_clean_2stage_press()
            assert uc.mem_read(V1302.STATE_VA + V1302.S_ND_AST_B, 1)[0] == 7
            uc.mem_write(V1302.ME_COUNT_VA, b"\x03")
            uc.mem_write(V1302.ME_PROMPT_VA, b"\x01")
            tick_ks_hw(uc, meta, 0)
            assert uc.mem_read(V1302.STATE_VA + V1302.S_ND_AST_B, 1)[0] == 2
        elif next_shot == 5:
            # Long exposure (CAP_BUSY_VA == 1 for 130 ticks ~ 2.6 s) -> MUST NOT retry!
            _verify_clean_2stage_press()
            uc.mem_write(V1302.CAP_BUSY_VA, b"\x01")
            for _ in range(130):
                assert tick_ks_hw(uc, meta, 0) == (0, 0, 0, 0)
                assert uc.mem_read(V1302.STATE_VA + V1302.S_ND_AST_B, 1)[0] == 6
            uc.mem_write(V1302.CAP_BUSY_VA, b"\x00")
            uc.mem_write(V1302.ME_COUNT_VA, b"\x05")
            uc.mem_write(V1302.ME_PROMPT_VA, b"\x01")
            tick_ks_hw(uc, meta, 0)
            assert uc.mem_read(V1302.STATE_VA + V1302.S_ND_AST_B, 1)[0] == 2
        else:
            _verify_clean_2stage_press()
            for _ in range(20):
                assert tick_ks_hw(uc, meta, 0) == (0, 0, 0, 0)
            uc.mem_write(V1302.ME_COUNT_VA, bytes([next_shot]))
            uc.mem_write(V1302.ME_PROMPT_VA, b"\x01")
            tick_ks_hw(uc, meta, 0)
            assert uc.mem_read(V1302.STATE_VA + V1302.S_ND_AST_B, 1)[0] == 2

    # Final Shot 8 -> Exit (ME_SEL_VA=2) + K_HALF (0x100) -> IDLE (0) + Exit restores ME_LIMIT=3!
    for _ in range(10):
        assert tick_ks_hw(uc, meta, 0) == (0, 0, 0, 0)
    assert struct.unpack("<H", uc.mem_read(V1302.ME_SEL_VA, 2))[0] == 2
    assert uc.mem_read(V1302.STATE_VA + V1302.S_ND_AST_B, 1)[0] == 0
    assert tick_ks_hw(uc, meta, 0) == (0x100, 0x100, 0, 0)
    assert tick_ks_hw(uc, meta, 0) == (0x100, 0, 0, 0)
    assert tick_ks_hw(uc, meta, 0) == (0, 0, 0, 0x100)
    uc.mem_write(V1302.ME_ACTIVE_VA, b"\x00")
    tick_ks_hw(uc, meta, 0)
    assert uc.mem_read(V1302.ME_LIMIT_VA, 1)[0] == 3
    print("[PASS] Gate V13.0.2-HW-FAITHFUL-ND8: 8/8 full burst with 0% ks[3] leak + Shot 3 auto-retry + "
          "Shot 5 long-exposure patience + Shot 7 early-release + Shot 8 auto-Exit + atomic restore PASS")


def main() -> None:
    print("=== G95 NOVA v13.0.2-zh HARDWARE-FAITHFUL KEY_TARGET + 8-SHOT ND8 + AAPCS POISON VERIFICATION ===")
    V1302._sync_vas()
    VER120.V12 = V1302
    VER121.V121 = V1302
    VER123.V123 = V1302
    VER130.V130 = V1302
    VER120._patch_ver110_for_v12()
    VER110.ALLOWED_EXT_THUMB_BRANCHES.add(V1302.LIVEND_VA)
    VER110.fr_code_len = lambda: json.load(
        open(os.path.join(V1302.OUT_DIR, "build_meta.json"), encoding="utf-8")
    )["budget"]["font_read_v130"]["len"]
    orig_make_sim = VER120.make_sim_v12
    pb = open(PB_PATH, "rb").read()

    def make_sim_poisoned(blob: bytes, prog: bytes, hwfs: bool = True):
        uc, vfs, meta = orig_make_sim(blob, prog, hwfs=hwfs)
        t21_rt = A.program_link_to_runtime(0x04844E00)
        uc.mem_write(t21_rt, prog[0x04844E00 - A.PROGRAM_LINK_BASE : 0x04845000 - A.PROGRAM_LINK_BASE])
        lp_page = V1302.NAT_LPCM_STR_VA & ~0xFFF
        uc.mem_map(lp_page, 0x1000)
        pb_off = lp_page - A.POSTBOOT_RT_BASE
        uc.mem_write(lp_page, pb[pb_off : pb_off + 0x1000])
        uc.mem_write(0x06174000, b"\x00" * 0x5000)
        meta["_poison"] = VER130.install_aapcs_poison_v130(uc)
        return uc, vfs, meta

    VER120.make_sim_v12 = make_sim_poisoned
    blob = open(V1302.OUT, "rb").read()
    prog = open(PROG_PATH, "rb").read()

    run_preflight_v1302(blob)
    n_ins = VER110.audit_binary_isa(blob)
    n_lnd = VER130.audit_livend_isa(blob)
    assert V1302.STATE_MAGIC == int.from_bytes(b"N132", "little")
    print(f"[PASS] Gate V13.0.2-ISA: {n_ins} base + {n_lnd} livend_poll insns, 0 DIV, 0 rogue BL, State Magic N132")

    VER120.run_gate_1_hooks_and_teardown(blob, prog)
    run_gate_v1302_hw_faithful_nd8(blob, prog, make_sim_poisoned)
    VER123.run_gate_v123_4k_safe(blob, prog, make_sim_poisoned)
    VER123.run_gate_v123_aac_and_3pages(blob, prog, make_sim_poisoned)
    VER130.render_v130_pngs_and_reset(blob, prog, make_sim_poisoned)
    print("\nALL NOVA v13.0.2-zh FULL SHIFT-LEFT + HARDWARE-FAITHFUL ND8 + STRICT AAPCS POISON GATES PASSED!")


if __name__ == "__main__":
    main()
