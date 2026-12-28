#!/usr/bin/env python3
"""G95 NOVA v13.0.2-zh — Live ND Clean-Edge 2-Stage Shutter (Zero Spurious ks[3] Leaks) + Smart Auto-Retry.

Fixes real-hardware UAT finding on v13.0.1-zh (`293c6b28`):
  - v13.0.1-zh PROVED on real G95 hardware:
      1. 8-shot Live ND (`ND8`) breaks the stock 4-shot ceiling AND saves cleanly to SD card!
      2. 2-stage shutter (`S1 -> S1+S2`) automatically fired Shot 2!
  - Root cause of stopping after Shot 2:
      On hold ticks (ticks 2..18, 19, 20..40), `KEY_TARGET` (`0x0426FCE4`) saw `prev ks[0] = 0x100/0x300`
      transition to physical GPIO `0` and injected a spurious falling edge into `ks[3]` (`#0x0c`), which
      `livend_poll_v1301` forgot to clear! So Tick 19 (`S2 rise`) & Ticks 20..40 (`S1+S2 hold`) were
      simultaneously carrying `ks[3] = 0x100/0x300` (RELEASE), cancelling Shot 3!
  - v13.0.2-zh fixes BOTH:
      1. Clears `0x300` from ALL 4 words (`ks[0]`, `ks[1]`, `ks[2]`, `ks[3]`) on EVERY tick of `lnd_s4`
         BEFORE setting only the exact active bit(s) — 0% spurious `ks[3]` release edges!
      2. Smart auto-retry in `WAIT_SHOT` (states 6 -> 7 -> 8): if `tmr >= 90` (~1.8 s) and camera is NOT
         exposing (`[CAP_BUSY_VA 0x061751A0] == 0`) and `cnt` hasn't incremented, automatically retries
         `SHUTTER_PRESS` (up to 2 retries); during long exposures (`CAP_BUSY_VA != 0`), waits patiently up
         to ~64 s without interrupting!
"""
from __future__ import annotations

import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v13_0_zh_build as V130                            # noqa: E402
from g95_nova_v13_0_zh_build import *                             # noqa: F401,F403,E402

OUT_DIR  = os.path.join(BASE, "artifacts/plugins/nova_v13_0_2_zh")
OUT      = os.path.join(OUT_DIR, "G95LDR.BIN")
OUT_FONT = os.path.join(OUT_DIR, "G95FONT.BIN")

STATE_MAGIC = int.from_bytes(b"N132", "little")
LIVEND_MAX  = 0x03C0                                              # 960 B
RESERVE_OFF = LIVEND_OFF + LIVEND_MAX                             # 0x8848 (26,152 B reserve free!)
CAP_BUSY_VA = ST_S2_VA + 0x5D0                                    # 0x061751A0 (verified in 0x0430C5C6!)

_ORIG_V130_SF = V130.build_v130_strings_and_font


def build_v1302_strings_and_font():
    V130.V120_STRINGS["about_v"] = "NOVA V13.02"
    V130.V120_STRINGS["ht4_0"]   = "NOVA V13.02"
    return _ORIG_V130_SF()


def build_livend_poll_v1302() -> bytes:
    """Clean-Edge 2-Stage Shutter Press + Smart Retry (`CAP_BUSY_VA`-aware) Live ND FSM.

    States (`S_ND_AST_B`):
      0 = IDLE         : wait for Shot 1 (`cnt >= 1 && cnt < target && prompt == 1`)
      1 = WAIT_REL     : 12 clean ticks (~240 ms) after physical finger release
      2 = WAIT_PROMPT  : 10 ticks (~200 ms) -> `[ME_SEL_VA]=0` (Next) or `2` (Exit) + 3-tick `K_HALF (0x100)`
      3 = WAIT_CLEAR   : 25 ticks (~500 ms) after `prompt == 0` -> State 4 (`SHUTTER_PRESS`)
      4 = SHUTTER_PRESS: ALWAYS clears `0x300` from `ks[0..3]` first (zero spurious `KEY_TARGET` `ks[3]`!):
                           tmr==1     : `ks[0]|=0x100, ks[1]|=0x100` (S1 press -> AF start)
                           tmr=2..15  : `ks[0]|=0x100` (S1 hold ~280 ms -> AF lock)
                           tmr==16    : `ks[0]|=0x300, ks[1]|=0x200` (S2 press while S1 held!)
                           tmr=17..35 : `ks[0]|=0x300` (S1+S2 hold ~380 ms; early release if prompt==1)
                           tmr==36    : `ks[3]|=0x300` (clean 1-tick release -> State 6/7/8)
      5 = ABORT        : physical key pressed or max retries exceeded; resets on ME exit
      6, 7, 8 = WAIT_SHOT (attempt 1, 2, 3): waits for `cnt > lcnt && prompt == 1` (up to 64 s);
                         if `tmr >= 90` (~1.8 s) and `[CAP_BUSY_VA] == 0`, retries State 4 (for states 6 & 7)!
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

        # Instant physical-key abort in states 2, 3, 4, 6, 7, 8 (releases 0x300 cleanly if in state 4!)
        "cmp r2, #2", "blo lnd_no_ab",
        "cmp r5, #0", "beq lnd_no_ab",
        "cmp r2, #4", "bne lnd_abort",
        *S.mm("r4", KEY_STATE),
        "mrs r6, cpsr", "cpsid i",
        "ldr r0, [r4, #0x00]", "bic r0, r0, #0x300", "str r0, [r4, #0x00]",
        "ldr r0, [r4, #0x04]", "bic r0, r0, #0x300", "str r0, [r4, #0x04]",
        "ldr r0, [r4, #0x08]", "bic r0, r0, #0x300", "str r0, [r4, #0x08]",
        "ldr r0, [r4, #0x0c]", "orr r0, r0, #0x300", "str r0, [r4, #0x0c]",
        "msr cpsr_c, r6",
        "b lnd_abort",
        "lnd_no_ab:",

        # Load cnt = [ME_COUNT_VA], prompt = [ME_PROMPT_VA], tmr = [S_ND_TMR_H] + 1
        *S.mm("r6", ME_COUNT_VA), "ldrb r0, [r6]",                # r0 = cnt
        *S.mm("r6", ME_PROMPT_VA), "ldrb r1, [r6]",               # r1 = prompt (0/1)
        "ldrh r6, [r3, #%d]" % S_ND_TMR_H,
        "adds r6, #1",
        "movw r4, #0xffff",
        "cmp r6, r4", "bls lnd_tmr_ok",
        "mov r6, r4",
        "lnd_tmr_ok:",
        "strh r6, [r3, #%d]" % S_ND_TMR_H,

        # Dispatch state r2 (0, 1, 2, 3, 4, 6/7/8, 9/10 for retry-tagged SHUTTER_PRESS)
        # Note: states 4, 9, 10 are SHUTTER_PRESS attempt 1, 2, 3 -> release transitions to 6, 7, 8!
        "cmp r2, #0", "beq lnd_s0",
        "cmp r2, #1", "beq lnd_s1",
        "cmp r2, #2", "beq lnd_s2",
        "cmp r2, #3", "beq lnd_s3",
        "cmp r2, #4", "beq lnd_s4",
        "cmp r2, #9", "beq lnd_s4",
        "cmp r2, #10", "beq lnd_s4",
        "cmp r2, #6", "beq lnd_s6",
        "cmp r2, #7", "beq lnd_s6",
        "cmp r2, #8", "beq lnd_s6",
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

        # State 3 (WAIT_CLEAR): wait until prompt == 0 && tmr >= 25 (~500 ms) -> State 4 (SHUTTER_PRESS attempt 1)
        "lnd_s3:",
        "movw r4, #500", "cmp r6, r4", "bhi lnd_abort",
        "cmp r1, #0", "bne lnd_ret",
        "cmp r6, #25", "blo lnd_ret",
        "movs r0, #4", "strb r0, [r3, #%d]" % S_ND_AST_B,
        "movs r0, #0", "strh r0, [r3, #%d]" % S_ND_TMR_H,
        "b lnd_ret",

        # State 4/9/10 (SHUTTER_PRESS): ALWAYS clear 0x300 from ks[0..3] FIRST so KEY_TARGET never leaks ks[3]!
        "lnd_s4:",
        *S.mm("r4", KEY_STATE),
        "mrs r5, cpsr", "cpsid i",
        "ldr r7, [r4, #0x00]", "bic r7, r7, #0x300", "str r7, [r4, #0x00]",
        "ldr r7, [r4, #0x04]", "bic r7, r7, #0x300", "str r7, [r4, #0x04]",
        "ldr r7, [r4, #0x08]", "bic r7, r7, #0x300", "str r7, [r4, #0x08]",
        "ldr r7, [r4, #0x0c]", "bic r7, r7, #0x300", "str r7, [r4, #0x0c]",

        # Early release if camera already completed the shot (prompt == 1 || cnt > S_ND_LCNT_B)!
        "cmp r1, #1", "beq lnd_s4_rel",
        "ldrb r7, [r3, #%d]" % S_ND_LCNT_B,
        "cmp r0, r7", "bhi lnd_s4_rel",
        "cmp r6, #36", "bhs lnd_s4_rel",
        "cmp r6, #1", "beq lnd_s4_s1_rise",
        "cmp r6, #16", "blo lnd_s4_s1_hold",
        "beq lnd_s4_s2_rise",

        # Ticks 17..35: clean S1+S2 hold (ks[0]|=0x300, ks[1..3] 0x300 cleared!)
        "ldr r7, [r4, #0x00]", "orr r7, r7, #0x300", "str r7, [r4, #0x00]",
        "msr cpsr_c, r5",
        "b lnd_ret",

        # Tick 1: clean S1 rising edge (ks[0]|=0x100, ks[1]|=0x100, ks[2..3] cleared!)
        "lnd_s4_s1_rise:",
        "ldr r7, [r4, #0x00]", "orr r7, r7, #0x100", "str r7, [r4, #0x00]",
        "ldr r7, [r4, #0x04]", "orr r7, r7, #0x100", "str r7, [r4, #0x04]",
        "msr cpsr_c, r5",
        "b lnd_ret",

        # Ticks 2..15: clean S1 hold (ks[0]|=0x100, ks[1..3] cleared!)
        "lnd_s4_s1_hold:",
        "ldr r7, [r4, #0x00]", "orr r7, r7, #0x100", "str r7, [r4, #0x00]",
        "msr cpsr_c, r5",
        "b lnd_ret",

        # Tick 16: clean S2 rising edge while S1 stays held (ks[0]|=0x300, ks[1]|=0x200, ks[2..3] cleared!)
        "lnd_s4_s2_rise:",
        "ldr r7, [r4, #0x00]", "orr r7, r7, #0x300", "str r7, [r4, #0x00]",
        "ldr r7, [r4, #0x04]", "orr r7, r7, #0x200", "str r7, [r4, #0x04]",
        "msr cpsr_c, r5",
        "b lnd_ret",

        # Tick 36 (or early complete): clean 1-tick release (ks[3]|=0x300) -> State 6/7/8
        "lnd_s4_rel:",
        "ldr r7, [r4, #0x0c]", "orr r7, r7, #0x300", "str r7, [r4, #0x0c]",
        "msr cpsr_c, r5",
        "movs r7, #6",
        "cmp r2, #9", "bne lnd_r_chk10",
        "movs r7, #7", "b lnd_r_st",
        "lnd_r_chk10:",
        "cmp r2, #10", "bne lnd_r_st",
        "movs r7, #8",
        "lnd_r_st:",
        "strb r7, [r3, #%d]" % S_ND_AST_B,
        "movs r7, #0", "strh r7, [r3, #%d]" % S_ND_TMR_H,
        "b lnd_ret",

        # State 6/7/8 (WAIT_SHOT): wait for cnt > S_ND_LCNT_B && prompt == 1 (timeout 3200 ticks ~ 64 s)
        # If tmr >= 90 (~1.8 s) and camera is idle ([CAP_BUSY_VA] == 0), retry SHUTTER_PRESS (6->9, 7->10)!
        "lnd_s6:",
        "movw r4, #3200", "cmp r6, r4", "bhi lnd_abort",
        "cmp r1, #1", "bne lnd_s6_retry_chk",
        "ldrb r4, [r3, #%d]" % S_ND_LCNT_B,
        "cmp r0, r4", "bls lnd_ret",
        "strb r0, [r3, #%d]" % S_ND_LCNT_B,
        "movs r0, #2", "strb r0, [r3, #%d]" % S_ND_AST_B,
        "movs r0, #0", "strh r0, [r3, #%d]" % S_ND_TMR_H,
        "b lnd_ret",

        "lnd_s6_retry_chk:",
        "cmp r6, #90", "blo lnd_ret",
        "cmp r2, #8", "bhs lnd_ret",                              # already retried twice -> wait until timeout
        *S.mm("r4", CAP_BUSY_VA),
        "ldrb r4, [r4]",
        "cmp r4, #0", "bne lnd_ret",                              # real long exposure in progress -> wait!
        "movs r0, #9",
        "cmp r2, #6", "beq lnd_do_retry",
        "movs r0, #10",
        "lnd_do_retry:",
        "strb r0, [r3, #%d]" % S_ND_AST_B,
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
    return S.assemble(src, LIVEND_VA, "livend_poll_v1302")


def _sync_vas() -> None:
    V130._sync_vas()
    for name in ("STATE_MAGIC", "LIVEND_MAX", "RESERVE_OFF"):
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
    V130.build_v130_strings_and_font = build_v1302_strings_and_font
    V130.build_livend_poll_v130 = build_livend_poll_v1302
    V130.main()
    meta_p = os.path.join(OUT_DIR, "build_meta.json")
    meta = json.load(open(meta_p, encoding="utf-8"))
    meta["version"] = "NOVA v13.0.2-zh"
    meta["state_magic"] = "N132"
    open(meta_p, "w", encoding="utf-8").write(json.dumps(meta, indent=2, ensure_ascii=False) + "\n")
    print(f"FINALIZED NOVA v13.0.2-zh (N132) -> {OUT}")


if __name__ == "__main__":
    main()
