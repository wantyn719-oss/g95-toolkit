#!/usr/bin/env python3
"""G95 NOVA v13.0.1-zh — Live ND Realistic 2-Stage Shutter Press (S1 Half -> S1+S2 Full -> Release).

Fixes real-hardware UAT finding on v13.0-zh (`b5c242d5`):
  - v13.0-zh proved on real G95 hardware that `ME_ACTIVE_VA`, `ME_COUNT_VA`, `ME_PROMPT_VA`, `ME_SEL_VA`,
    and `K_HALF (0x100)` auto-confirming `Next` ALL work cleanly!
  - However, v13.0-zh fired `0x300` for only 20 ms (`S_REPLAY=3`) only 180 ms after `Next`, which is far too
    brief for G95's AFS autofocus (`0x043137e8`) and Venus 9 ME overlay re-arm (`0x04309300`/`0x0430c5c6`).
  - v13.0.1-zh upgrades `livend_poll_v1301` to drive an authentic 2-stage hardware shutter sequence directly
    into `KEY_STATE` (IRQ-masked):
      1. Finger-release debounce: 12 ticks (~240 ms) after Shot 1
      2. Prompt settle: 10 ticks (~200 ms) -> `K_HALF (0x100)` confirms `Next` (`[ME_SEL_VA]=0`) or `Exit` (`2`)
      3. Post-`Next` live-view settle: 25 ticks (~500 ms) so Venus 9 clears `0x04309300`/`0x0430c5c6`
      4. Realistic 2-Stage Shutter Press (State 4 `SHUTTER_PRESS`):
         - Tick 1: `K_HALF (0x100)` rising edge (`ks[0]|=0x100, ks[1]|=0x100`) -> starts AF/AE
         - Ticks 2..18 (~340 ms): hold `K_HALF (0x100)` (`ks[0]|=0x100`) -> AF locks cleanly
         - Tick 19: `K_FULL (0x200)` rising edge while holding `K_HALF` (`ks[0]|=0x300, ks[1]|=0x200`)
         - Ticks 20..40 (~420 ms): hold `K_HALF|K_FULL (0x300)` (`ks[0]|=0x300`); releases early if prompt appears
         - Tick 41: clean release (`ks[0]&=~0x300, ks[3]|=0x300`) -> State 6 (`WAIT_SHOT`, timeout ~64 s)
      5. Stuck-shutter-proof instant physical-key abort: pressing ANY physical button in states 2/3/4/6
         immediately releases `0x300` (if held) and enters State 5 (`ABORT`).
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import sys
import zlib

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_addr as A                                              # noqa: E402
import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v13_0_zh_build as V130                            # noqa: E402
from g95_nova_v13_0_zh_build import *                             # noqa: F401,F403,E402

OUT_DIR  = os.path.join(BASE, "artifacts/plugins/nova_v13_0_1_zh")
OUT      = os.path.join(OUT_DIR, "G95LDR.BIN")
OUT_FONT = os.path.join(OUT_DIR, "G95FONT.BIN")

STATE_MAGIC = int.from_bytes(b"N131", "little")
LIVEND_MAX  = 0x0340                                              # 832 B (plenty for 2-stage S1->S1+S2->Rel FSM)
RESERVE_OFF = LIVEND_OFF + LIVEND_MAX                             # 0x87C8 (26,152 B reserve free!)


_ORIG_V130_SF = V130.build_v130_strings_and_font


def build_v1301_strings_and_font():
    """Identical 254/254 glyph budget to v13.0-zh; bumps About label `NOVA V13.0` -> `NOVA V13.01`."""
    V130.V120_STRINGS["about_v"] = "NOVA V13.01"
    V130.V120_STRINGS["ht4_0"]   = "NOVA V13.01"
    return _ORIG_V130_SF()


def build_livend_poll_v1301() -> bytes:
    """Live ND RAM override + realistic 2-stage hardware shutter press FSM (S1 half -> S1+S2 full -> release).

    FSM states (`S_ND_AST_B`):
      0 = IDLE         : wait for Shot 1 (`cnt >= 1 && cnt < target && prompt == 1`)
      1 = WAIT_REL     : wait for finger off shutter (`raw == 0`) for 12 clean ticks (~240 ms)
      2 = WAIT_PROMPT  : once `prompt == 1 && tmr >= 10` (~200 ms), set `[ME_SEL_VA]=0` (Next) or `2` (Exit) + `K_HALF`
      3 = WAIT_CLEAR   : once `prompt == 0 && tmr >= 25` (~500 ms), enter State 4 (`SHUTTER_PRESS`)
      4 = SHUTTER_PRESS: authentic 2-stage press directly on `KEY_STATE` (IRQ-masked):
                           tmr==1       : `ks[0]|=0x100, ks[1]|=0x100` (S1 press -> AF start)
                           tmr=2..18    : `ks[0]|=0x100` (S1 hold ~340 ms -> AF lock)
                           tmr==19      : `ks[0]|=0x300, ks[1]|=0x200` (S2 press while S1 held -> capture!)
                           tmr=20..40   : `ks[0]|=0x300` (hold ~420 ms; early release if `prompt == 1`)
                           tmr==41      : `ks[0]&=~0x300, ks[3]|=0x300` (clean release -> State 6 `WAIT_SHOT`)
      5 = ABORT        : user pressed physical key or timeout; stays idle until user exits Multiple Exposure
      6 = WAIT_SHOT    : wait for `cnt > S_ND_LCNT_B && prompt == 1` (timeout 3200 ticks ~ 64 s) -> State 2
    """
    src = [
        "push {r0-r7, lr}",
        "mov r5, r0",                                             # r5 = raw physical keys from KEY_TARGET
        "ldrb r2, [r3, #%d]" % S_LIVEND_B,
        "cmp r2, #0", "beq lnd_off",
        "cmp r2, #5", "bhi lnd_off",
        *S.mm("r6", ME_ACTIVE_VA),
        "ldrb r1, [r6]",
        "cmp r1, #1", "bne lnd_off",

        # ---- Active: target = 2 << mode (4, 8, 16, 32, 64) ----
        "movs r7, #2",
        "lsls r7, r7, r2",
        *S.mm("r6", ME_LIMIT_VA),
        "ldrb r0, [r3, #%d]" % S_ND_APPLIED_B,
        "cmp r0, #0", "bne lnd_wr",
        "ldrb r0, [r6]",
        "cmp r0, #1", "blo lnd_d2",
        "cmp r0, #4", "bls lnd_sv",
        "lnd_d2:", "movs r0, #2",
        "lnd_sv:",
        "strb r0, [r3, #%d]" % S_ND_SAVED_B,
        "movs r0, #1", "strb r0, [r3, #%d]" % S_ND_APPLIED_B,
        "lnd_wr:",
        "strb r7, [r6]",

        # Auto-shoot enabled?
        "ldrb r0, [r3, #%d]" % S_ND_AUTO_B,
        "cmp r0, #0", "beq lnd_auto_clr",

        "ldrb r2, [r3, #%d]" % S_ND_AST_B,
        "cmp r2, #5", "beq lnd_ret",                              # 5 = ABORT

        # Instant physical-key abort in states 2, 3, 4, 6 (with stuck-shutter release if in state 4!)
        "cmp r2, #2", "blo lnd_no_ab",
        "cmp r5, #0", "beq lnd_no_ab",
        "cmp r2, #4", "bne lnd_abort",
        # Release synthetic 0x300 cleanly before aborting!
        *S.mm("r4", KEY_STATE),
        "mrs r6, cpsr", "cpsid i",
        "ldr r0, [r4, #0x00]", "bic r0, r0, #0x300", "str r0, [r4, #0x00]",
        "ldr r0, [r4, #0x04]", "bic r0, r0, #0x300", "str r0, [r4, #0x04]",
        "ldr r0, [r4, #0x0c]", "orr r0, r0, #0x300", "str r0, [r4, #0x0c]",
        "msr cpsr_c, r6",
        "b lnd_abort",
        "lnd_no_ab:",

        # Load cnt = [ME_COUNT_VA], prompt = [ME_PROMPT_VA], incremented tmr = [S_ND_TMR_H] + 1
        *S.mm("r6", ME_COUNT_VA), "ldrb r0, [r6]",                # r0 = cnt
        *S.mm("r6", ME_PROMPT_VA), "ldrb r1, [r6]",               # r1 = prompt (0/1)
        "ldrh r6, [r3, #%d]" % S_ND_TMR_H,
        "adds r6, #1",
        "movw r4, #0xffff",
        "cmp r6, r4", "bls lnd_tmr_ok",
        "mov r6, r4",
        "lnd_tmr_ok:",
        "strh r6, [r3, #%d]" % S_ND_TMR_H,

        # Dispatch state r2 (0, 1, 2, 3, 4, 6)
        "cmp r2, #0", "beq lnd_s0",
        "cmp r2, #1", "beq lnd_s1",
        "cmp r2, #2", "beq lnd_s2",
        "cmp r2, #3", "beq lnd_s3",
        "cmp r2, #4", "beq lnd_s4",
        "cmp r2, #6", "beq lnd_s6",
        "b lnd_ret",

        # State 0 (IDLE): wait for Shot 1 -> cnt >= 1 && cnt < target && prompt == 1
        "lnd_s0:",
        "cmp r0, #1", "blo lnd_ret",
        "cmp r0, r7", "bhs lnd_ret",
        "cmp r1, #1", "bne lnd_ret",
        "strb r0, [r3, #%d]" % S_ND_LCNT_B,
        "movs r0, #1", "strb r0, [r3, #%d]" % S_ND_AST_B,
        "movs r0, #0", "strh r0, [r3, #%d]" % S_ND_TMR_H,
        "b lnd_ret",

        # State 1 (WAIT_REL): 12 clean ticks (~240 ms) after finger lifts
        "lnd_s1:",
        "cmp r5, #0", "beq lnd_s1_rel",
        "movs r0, #0", "strh r0, [r3, #%d]" % S_ND_TMR_H,
        "b lnd_ret",
        "lnd_s1_rel:",
        "cmp r6, #12", "blo lnd_ret",
        "movs r0, #2", "strb r0, [r3, #%d]" % S_ND_AST_B,
        "movs r0, #0", "strh r0, [r3, #%d]" % S_ND_TMR_H,
        "b lnd_ret",

        # State 2 (WAIT_PROMPT): once prompt == 1 && tmr >= 10 (~200 ms), confirm Next or Exit via K_HALF (0x100)
        "lnd_s2:",
        "movw r4, #400", "cmp r6, r4", "bhi lnd_abort",
        "cmp r1, #1", "bne lnd_ret",
        "cmp r6, #10", "blo lnd_ret",
        *S.mm("r4", ME_SEL_VA),
        "cmp r0, r7", "bhs lnd_do_exit",
        "movs r0, #0", "strh r0, [r4]",                           # 0 = Next
        "movs r0, #3", "str r0, [r3, #%d]" % S_REPLAY,
        "movw r0, #0x100", "str r0, [r3, #%d]" % S_REPLAY_KEY,
        "movs r0, #3", "strb r0, [r3, #%d]" % S_ND_AST_B,
        "movs r0, #0", "strh r0, [r3, #%d]" % S_ND_TMR_H,
        "b lnd_ret",

        "lnd_do_exit:",
        "movs r0, #2", "strh r0, [r4]",                           # 2 = Exit & Save Composite
        "movs r0, #3", "str r0, [r3, #%d]" % S_REPLAY,
        "movw r0, #0x100", "str r0, [r3, #%d]" % S_REPLAY_KEY,
        "movs r0, #0", "strb r0, [r3, #%d]" % S_ND_AST_B,
        "strh r0, [r3, #%d]" % S_ND_TMR_H,
        "b lnd_ret",

        # State 3 (WAIT_CLEAR): wait until prompt == 0 && tmr >= 25 (~500 ms) -> State 4 (SHUTTER_PRESS)
        "lnd_s3:",
        "movw r4, #500", "cmp r6, r4", "bhi lnd_abort",
        "cmp r1, #0", "bne lnd_ret",
        "cmp r6, #25", "blo lnd_ret",
        "movs r0, #4", "strb r0, [r3, #%d]" % S_ND_AST_B,
        "movs r0, #0", "strh r0, [r3, #%d]" % S_ND_TMR_H,
        "b lnd_ret",

        # State 4 (SHUTTER_PRESS): authentic 2-stage S1 (ticks 1..18) -> S1+S2 (ticks 19..40) -> Release (tick 41)
        "lnd_s4:",
        *S.mm("r4", KEY_STATE),
        # Early release if camera already completed the shot (cnt > S_ND_LCNT_B || prompt == 1)!
        "cmp r1, #1", "beq lnd_s4_rel",
        "ldrb r2, [r3, #%d]" % S_ND_LCNT_B,
        "cmp r0, r2", "bhi lnd_s4_rel",
        "cmp r6, #41", "bhs lnd_s4_rel",
        "cmp r6, #1", "beq lnd_s4_s1_rise",
        "cmp r6, #19", "blo lnd_s4_s1_hold",
        "beq lnd_s4_s2_rise",

        # Ticks 20..40: hold S1+S2 (0x300)
        "mrs r5, cpsr", "cpsid i",
        "ldr r2, [r4, #0x00]", "orr r2, r2, #0x300", "str r2, [r4, #0x00]",
        "msr cpsr_c, r5",
        "b lnd_ret",

        # Tick 1: S1 (K_HALF 0x100) rising edge + level
        "lnd_s4_s1_rise:",
        "mrs r5, cpsr", "cpsid i",
        "ldr r2, [r4, #0x00]", "orr r2, r2, #0x100", "str r2, [r4, #0x00]",
        "ldr r2, [r4, #0x04]", "orr r2, r2, #0x100", "str r2, [r4, #0x04]",
        "msr cpsr_c, r5",
        "b lnd_ret",

        # Ticks 2..18: hold S1 (0x100) while AF locks
        "lnd_s4_s1_hold:",
        "mrs r5, cpsr", "cpsid i",
        "ldr r2, [r4, #0x00]", "orr r2, r2, #0x100", "str r2, [r4, #0x00]",
        "msr cpsr_c, r5",
        "b lnd_ret",

        # Tick 19: S2 (K_FULL 0x200) rising edge while S1 (0x100) stays held!
        "lnd_s4_s2_rise:",
        "mrs r5, cpsr", "cpsid i",
        "ldr r2, [r4, #0x00]", "orr r2, r2, #0x300", "str r2, [r4, #0x00]",
        "ldr r2, [r4, #0x04]", "orr r2, r2, #0x200", "str r2, [r4, #0x04]",
        "msr cpsr_c, r5",
        "b lnd_ret",

        # Tick 41 (or early shot complete): clean release of 0x300 -> State 6 (WAIT_SHOT)
        "lnd_s4_rel:",
        "mrs r5, cpsr", "cpsid i",
        "ldr r2, [r4, #0x00]", "bic r2, r2, #0x300", "str r2, [r4, #0x00]",
        "ldr r2, [r4, #0x04]", "bic r2, r2, #0x300", "str r2, [r4, #0x04]",
        "ldr r2, [r4, #0x0c]", "orr r2, r2, #0x300", "str r2, [r4, #0x0c]",
        "msr cpsr_c, r5",
        "movs r2, #6", "strb r2, [r3, #%d]" % S_ND_AST_B,
        "movs r2, #0", "strh r2, [r3, #%d]" % S_ND_TMR_H,
        "b lnd_ret",

        # State 6 (WAIT_SHOT): wait for cnt > S_ND_LCNT_B && prompt == 1 (timeout 3200 ticks ~ 64 s)
        "lnd_s6:",
        "movw r4, #3200", "cmp r6, r4", "bhi lnd_abort",
        "cmp r1, #1", "bne lnd_ret",
        "ldrb r4, [r3, #%d]" % S_ND_LCNT_B,
        "cmp r0, r4", "bls lnd_ret",
        "strb r0, [r3, #%d]" % S_ND_LCNT_B,
        "movs r0, #2", "strb r0, [r3, #%d]" % S_ND_AST_B,
        "movs r0, #0", "strh r0, [r3, #%d]" % S_ND_TMR_H,
        "b lnd_ret",

        "lnd_abort:",
        "movs r0, #5", "strb r0, [r3, #%d]" % S_ND_AST_B,
        "b lnd_ret",

        "lnd_auto_clr:",
        "movs r0, #0", "strb r0, [r3, #%d]" % S_ND_AST_B,
        "strh r0, [r3, #%d]" % S_ND_TMR_H,
        "b lnd_ret",

        # ---- Inactive / OFF: reset FSM + atomically restore [ME_LIMIT_VA] ----
        "lnd_off:",
        "movs r0, #0",
        "strb r0, [r3, #%d]" % S_ND_AST_B,
        "strh r0, [r3, #%d]" % S_ND_TMR_H,
        "ldrb r0, [r3, #%d]" % S_ND_APPLIED_B,
        "cmp r0, #0", "beq lnd_ret",
        "ldrb r0, [r3, #%d]" % S_ND_SAVED_B,
        "cmp r0, #1", "blo lnd_rd2",
        "cmp r0, #4", "bls lnd_rst",
        "lnd_rd2:", "movs r0, #2",
        "lnd_rst:",
        *S.mm("r6", ME_LIMIT_VA),
        "strb r0, [r6]",
        "movs r0, #0", "strb r0, [r3, #%d]" % S_ND_APPLIED_B,

        "lnd_ret:",
        "pop {r0-r7, pc}",
    ]
    return S.assemble(src, LIVEND_VA, "livend_poll_v1301")


def _sync_vas() -> None:
    V130._sync_vas()
    for name in ("STATE_MAGIC", "LIVEND_MAX", "RESERVE_OFF", "FONT_BYTES", "FONT_NGLYPHS", "FONT_CRC32", "FONT_FILE_BYTES"):
        for mod in (
            V2, V3, V31, V34, V35, V40, V41, V42, V50, V60, V61, V70, V73, V80, V81, V82,
            V83, V84, V85, V86, V87, V88, V89, V90, V91, V92, V93, V94, V95, V96, V97, V98,
            V99, R12, V110, V111, V120, V121, V122, V123, V130,
        ):
            if hasattr(mod, name):
                setattr(mod, name, globals()[name])


def main() -> None:
    V130.OUT_DIR = OUT_DIR
    V130.OUT = OUT
    V130.OUT_FONT = OUT_FONT
    V130.STATE_MAGIC = STATE_MAGIC
    V130.LIVEND_MAX = LIVEND_MAX
    V130.RESERVE_OFF = RESERVE_OFF
    V130.RESERVE_MAX = V130.V123.RESERVE_MAX - LIVEND_MAX
    V130.build_v130_strings_and_font = build_v1301_strings_and_font
    V130.build_livend_poll_v130 = build_livend_poll_v1301
    V130.main()
    meta_p = os.path.join(OUT_DIR, "build_meta.json")
    meta = json.load(open(meta_p, encoding="utf-8"))
    meta["version"] = "NOVA v13.0.1-zh"
    meta["state_magic"] = "N131"
    open(meta_p, "w", encoding="utf-8").write(json.dumps(meta, indent=2, ensure_ascii=False) + "\n")
    print(f"FINALIZED NOVA v13.0.1-zh (N131) -> {OUT}")


if __name__ == "__main__":
    main()
