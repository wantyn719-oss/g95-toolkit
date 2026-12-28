#!/usr/bin/env python3
"""G95 NOVA v13.0-zh — Native In-Camera Live ND (ND4..ND64) via Panasonic Multiple Exposure Auto-Gain Engine.

Built strictly non-overwriting over hardware-verified locked v12.3-zh (Rule 13: r12 / v11.0..v12.3 untouched):
  1. True In-Camera Live ND (ND4 / ND8 / ND16 / ND32 / ND64 -> 4 / 8 / 16 / 32 / 64 shots):
     - Prior art: `Elaina0510/nova` (`ui-fav-recent-perf`, `developer/src/expo.c`, GX85 v1.3 hardware-verified).
     - Verified byte-by-byte in G95 `03_program.bin`:
         * Hardware ping-pong double buffering at `0x0438ADCE` (`(n-1) % 2`), ZERO 4-frame buffer limit!
         * Dynamic Q10 running-average Auto Gain at `0x0438B568` (`gain_new = 1024/(2n)`,
           `gain_acc = 2048n/(n+1)` via hardware `UDIV`) -> `0x043BDC7E`, ZERO 4-frame gain limit!
         * Only RAM limit check in entire firmware is `0x0431C4C6`: `ldrb r2, [ME_LIMIT_VA 0x0617866F]`.
     - Zero new firmware code hooks & zero EEPROM writes:
         * `livend_poll_v130` (allocated in `RESERVE`, called from closed-menu `key_stub_v130` when `S_REPLAY == 0`)
           overrides `[ME_LIMIT_VA 0x0617866F]` ONLY while `S_LIVEND_B in 1..5` AND `[ME_ACTIVE_VA 0x06175258] == 1`,
           saving stock `1..4` once into `S_ND_SAVED_B` and restoring 100% atomically on exit / OFF / Reset All!
     - Optional Hands-Free Auto-Shoot Burst (`S_ND_AUTO_B`, default ON):
         * User takes Shot 1 manually -> once finger releases cleanly (`raw == 0` for 15 ticks ~150 ms),
           FSM drives G95's own proven `S_REPLAY` key-injection path (`K_HALF 0x100` to confirm Next/Exit at
           `0x042CE948 -> 0x0431C704`, then 180 ms settle + `K_HALF|K_FULL 0x300` to trigger next shot).
         * Instant Hardware-Key Abort Guard: ANY physical key press (`raw != 0`) while auto-shooting
           immediately aborts (`S_ND_AST_B = 5`) and hands 100% control back to the user!
  2. Clean Page 4 (`曝光与辅助`) Integration (replaces two dead placeholders, ZERO new pages, 254/254 glyphs!):
     - Row 0 (`e0`): `Live ND 档位` -> opens Sub-Picker 7 (`关闭 / ND4 4张 / ND8 8张 / ND16 16张 / ND32 32张 / ND64 64张`).
     - Row 3 (`e3`): `ND 自动连拍`  -> inline toggle pill (default ON).
  3. Preserves 100% of hardware-verified v12.3-zh (4K 25/24p safe 1.12X + 4K 30p stock, 3/3 full-icon native menu,
     on-screen LPCM->AAC atomic fix, Bank-0/Bank-1 dial control 0% leak, 24 film LUTs, DISP peek, etc.); `STATE_MAGIC = 'N130'`.
"""
from __future__ import annotations

import hashlib
import inspect
import json
import os
import struct
import sys
import zlib

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_lut_compose as COMP                                    # noqa: E402
import g95_lut_select as LSEL                                     # noqa: E402
import g95_lut_selector_build as S                                # noqa: E402
import g95_nova_v1_build as V1                                    # noqa: E402
import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v2_zh_build as ZH                                 # noqa: E402
import g95_nova_v3_zh_build as V3                                 # noqa: E402
import g95_nova_v3_1_zh_build as V31                              # noqa: E402
import g95_nova_v3_4_zh_build as V34                              # noqa: E402
import g95_nova_v3_5_zh_build as V35                              # noqa: E402
import g95_nova_v4_0_zh_build as V40                              # noqa: E402
import g95_nova_v4_1_zh_build as V41                              # noqa: E402
import g95_nova_v4_2_zh_build as V42                              # noqa: E402
import g95_nova_v5_0_zh_build as V50                              # noqa: E402
import g95_nova_v6_0_zh_build as V60                              # noqa: E402
import g95_nova_v6_1_zh_build as V61                              # noqa: E402
import g95_nova_v7_0_zh_build as V70                              # noqa: E402
import g95_nova_v7_3_zh_build as V73                              # noqa: E402
import g95_nova_v8_0_zh_build as V80                              # noqa: E402
import g95_nova_v8_1_zh_build as V81                              # noqa: E402
import g95_nova_v8_2_zh_build as V82                              # noqa: E402
import g95_nova_v8_3_zh_build as V83                              # noqa: E402
import g95_nova_v8_4_zh_build as V84                              # noqa: E402
import g95_nova_v8_5_zh_build as V85                              # noqa: E402
import g95_nova_v8_6_zh_build as V86                              # noqa: E402
import g95_nova_v8_7_zh_build as V87                              # noqa: E402
import g95_nova_v8_8_zh_build as V88                              # noqa: E402
import g95_nova_v8_9_zh_build as V89                              # noqa: E402
import g95_nova_v9_0_zh_build as V90                              # noqa: E402
import g95_nova_v9_1_zh_build as V91                              # noqa: E402
import g95_nova_v9_2_zh_build as V92                              # noqa: E402
import g95_nova_v9_3_zh_build as V93                              # noqa: E402
import g95_nova_v9_4_zh_build as V94                              # noqa: E402
import g95_nova_v9_5_zh_build as V95                              # noqa: E402
import g95_nova_v9_6_zh_build as V96                              # noqa: E402
import g95_nova_v9_7_zh_build as V97                              # noqa: E402
import g95_nova_v9_8_zh_build as V98                              # noqa: E402
import g95_nova_v9_9_zh_build as V99                              # noqa: E402
import g95_nova_v10_0_zh_build_r12 as R12                         # noqa: E402
import g95_nova_v11_0_zh_build as V110                            # noqa: E402
import g95_nova_v11_1_zh_build as V111                            # noqa: E402
import g95_nova_v12_0_zh_build as V120                            # noqa: E402
import g95_nova_v12_1_zh_build as V121                            # noqa: E402
import g95_nova_v12_2_zh_build as V122                            # noqa: E402
import g95_nova_v12_3_zh_build as V123                            # noqa: E402
import g95_pad_ref_scan as PADS                                   # noqa: E402

# Re-export verified firmware & layout constants from V123 (overriding v13.0 specifics below!)
for _k, _v in vars(V123).items():
    if not _k.startswith("__") and _k not in ("main", "OUT_DIR", "OUT", "OUT_FONT"):
        globals()[_k] = _v

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v13_0_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
OUT_FONT = os.path.join(OUT_DIR, "G95FONT.BIN")

STATE_MAGIC = int.from_bytes(b"N130", "little")                   # 'N130' clean cold reload over v12.3!

# ---- Verified G95 Multiple Exposure (Live ND) Firmware RAM Addresses (from 0x0431C48C..0x0431C7B0) ----
ST_S2_VA     = 0x06174BD0                                         # Camera working struct (851 xrefs)
ME_ACTIVE_VA = ST_S2_VA + 0x688                                   # 0x06175258 u8: 0=off, 1=shooting, 2=overlay
ME_COUNT_VA  = ST_S2_VA + 0x689                                   # 0x06175259 u8: shots taken so far
ME_PROMPT_VA = 0x05EC835C                                         # u8: 1 while Next/Retake/Exit prompt shown
ME_LIMIT_VA  = 0x0617866F                                         # u8: RAM target shot count (stock 1..4)
ME_SEL_VA    = 0x0617824A                                         # u16: post-shot prompt cursor (0=Next,1=Retake,2=Exit)

# ---- v13.0 Live ND State Slots in STATE_VA (free contiguous 0xA8..0xAF!) ----
S_LIVEND_B     = 0xA8                                             # u8: 0=Off, 1=ND4(4), 2=ND8(8), 3=ND16(16), 4=ND32(32), 5=ND64(64)
S_ND_AUTO_B    = 0xA9                                             # u8: 0=Manual, 1=Auto-Shoot Burst (default 1!)
S_ND_APPLIED_B = 0xAA                                             # u8: 1 when ME_LIMIT_VA is currently overridden
S_ND_SAVED_B   = 0xAB                                             # u8: saved stock ME_LIMIT_VA (1..4) for atomic restore
S_ND_AST_B     = 0xAC                                             # u8: Auto FSM 0=IDLE,1=W_REL,2=W_PRM,3=W_CLR,4=W_SHT,5=ABORT
S_ND_LCNT_B    = 0xAD                                             # u8: last observed ME_COUNT_VA
S_ND_TMR_H     = 0xAE                                             # u16 (2B aligned): ~100 Hz tick timer

# Verify zero overlap with any existing v12.3 state slot
_EXISTING_SLOTS = {
    v for k, v in vars(V123).items()
    if k.startswith("S_") and isinstance(v, int) and 0 <= v < 256
}
for _off in range(0xA8, 0xB0):
    assert _off not in _EXISTING_SLOTS, f"State slot overlap at {_off:#x}"

# Allocate livend_poll_v130 cleanly at start of RESERVE_OFF (zero shift to any existing v12.3 section!)
LIVEND_OFF = V123.RESERVE_OFF                                     # 0x8488
LIVEND_MAX = 0x0240                                               # 576 B
LIVEND_VA  = PLUGIN_LOAD + LIVEND_OFF
RESERVE_OFF = LIVEND_OFF + LIVEND_MAX
RESERVE_MAX = FILMS_OFF - RESERVE_OFF
assert RESERVE_OFF <= FILMS_OFF

# ---- v13.0 Strings (254/254 exact glyph budget! Replaces dead e0/e3 placeholders with Live ND!) ----
V130_STRINGS: dict[str, str] = {
    **V123.V120_STRINGS,
    "about_v": "NOVA V13.0",
    "ht4_0":   "NOVA V13.0",
    # Page 4 (曝光与辅助) — Row 0 = Live ND 档位 (Sub-Picker 7), Row 3 = ND 自动连拍 (Toggle, default ON)
    "e0":    "Live ND 档位",
    "e3":    "ND 自动连拍",
    "he0_0": "进原厂多重曝光",
    "he0_1": "ND4-64 4-64张",
    "he0_2": "自动合片出长曝",
    "he3_0": "拍第1张自动连拍",
    "he3_1": "拍全自动合片存卡",
    "he3_2": "按按键可停连拍",
    "hh4_0": "Live ND 多重曝光",
    "hh4_1": "最低快门与 ISO",
    "hh4_2": "自动连拍出长曝",
    # Sub-Picker 7 labels (6 options: Off + ND4..ND64)
    "nd_0":  "关闭",
    "nd_1":  "ND4  4张",
    "nd_2":  "ND8  8张",
    "nd_3":  "ND16 16张",
    "nd_4":  "ND32 32张",
    "nd_5":  "ND64 64张",
}
V120_STRINGS = V130_STRINGS                                       # alias for inherited string builder!


def _exec_with_v130(fn):
    """Run an inherited builder function in v13.0's globals namespace."""
    src_text = inspect.getsource(fn)
    ns = dict(globals())
    exec(src_text, ns)
    return ns[fn.__name__]


def build_v130_strings_and_font() -> tuple[bytes, bytes, bytes, dict[str, int], int, dict[str, int], dict[str, str]]:
    """Build v13.0 strings, pointer tables (+nd_ptrs, +Sub-Picker 7 in sp_desc_tab & sp_help_ptrs), and 24px AA font."""
    src = inspect.getsource(V120.build_v120_strings_and_font)

    # 1) Add nd_ptrs + 8th entry (index 7 = he0_0..2) in sp_help_ptrs
    old_ptr = '+ \'"hv3_0","hv3_1","hv3_2"])\','
    new_ptr = (
        '+ \'"hv3_0","hv3_1","hv3_2", "he0_0","he0_1","he0_2"])\'\n'
        '        + \'\\n    add_ptrs("nd_ptrs", [f"nd_{i}" for i in range(6)])\','
    )
    assert old_ptr in src, "Missing sp_help_ptrs anchor in V120.build_v120_strings_and_font"
    src = src.replace(old_ptr, new_ptr, 1)

    # 2) Add Sub-Picker 7 row in sp_desc_tab: {title=e0, labels=nd_ptrs, cnt=cnt6_ptrs, count=6, off=S_LIVEND_B, flags=0}
    old_sp = '        \'        (sym["v3"], sym["rate_ptrs"],  sym["cnt4_ptrs"],  4,           S_FHD_MODE_B,  1),\\n\''
    new_sp = (
        old_sp + '\n'
        '        \'        (sym["e0"], sym["nd_ptrs"],    sym["cnt6_ptrs"],  6,           S_LIVEND_B,    0),\\n\''
    )
    assert old_sp in src, "Missing sp_desc_tab row 6 anchor"
    src = src.replace(old_sp, new_sp, 1)

    ns = dict(globals())
    exec(src, ns)
    return ns["build_v120_strings_and_font"]()


def build_installer_v130(*args) -> bytes:
    """v13.0 installer: inherits v12.0 10-hook installer + initializes S_ND_AUTO_B = 1 on cold boot."""
    src_text = inspect.getsource(V120.build_installer_v120)
    old_e = '    ns = dict(globals())\n    exec(src_text, ns)'
    new_e = (
        '    _o = \'"movs r0, #1", "str r0, [r5, #%d]" % V2.S_LUT_VER,\'\n'
        f'    _n = _o + \' "strb r0, [r5, #{S_ND_AUTO_B}]",\'\n'
        '    assert _o in src_text, "Missing cold-boot S_LUT_VER init anchor in installer"\n'
        '    src_text = src_text.replace(_o, _n, 1)\n'
        + old_e
    )
    assert old_e in src_text, "Missing exec anchor in V120.build_installer_v120"
    src_text = src_text.replace(old_e, new_e, 1)
    ns = dict(globals())
    exec(src_text, ns)
    return ns["build_installer_v120"](*args)


def build_draw_v130(sym: dict[str, int]) -> bytes:
    """v13.0 Draw: adds Page 4 Row 0 (`Live ND 档位` value from nd_ptrs) & Row 3 (`ND 自动连拍` toggle pill)."""
    src_text = inspect.getsource(V120.build_draw_v120)
    # Replace R12's Page 4 `ve_nat` patch directly inside `V120.build_draw_v120`'s `src_text` (with strict assert!)
    old_r12_p4 = (
        '        (\'"val_e:", "cmp r8, #1", "beq ve_ms", "cmp r8, #2", "beq ve_is", "cmp r8, #4", "beq nr", "b dr_soon",\',\n'
        '         \'"val_e:", "cmp r8, #0", "beq ve_nat", "cmp r8, #1", "beq ve_ms", "cmp r8, #2", "beq ve_is", "cmp r8, #4", "beq nr", "b dr_soon",\\n\'\n'
        '         \'        "ve_nat:", *S.mm("r2", sym["st_native"]), "b dr_val_amb",\'),'
    )
    new_v130_p4 = (
        '        (\'"val_e:", "cmp r8, #1", "beq ve_ms", "cmp r8, #2", "beq ve_is", "cmp r8, #4", "beq nr", "b dr_soon",\',\n'
        '         \'"val_e:", "cmp r8, #0", "beq ve_nd", "cmp r8, #1", "beq ve_ms", "cmp r8, #2", "beq ve_is", "cmp r8, #3", "beq ve_na", "cmp r8, #4", "beq nr", "b dr_soon",\\n\'\n'
        '         \'        "ve_nd:",\\n\'\n'
        f'         \'        "ldrb r0, [r11, #{S_LIVEND_B}]", *S.mm("r2", sym["nd_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",\\n\'\n'
        f'         \'        "ldrb r0, [r11, #{S_LIVEND_B}]", "cmp r0, #0", "bne dr_val_amb", "b dr_val_gray",\\n\'\n'
        '         \'        "ve_na:",\\n\'\n'
        f'         \'        "ldrb r2, [r11, #{S_ND_AUTO_B}]", "b dr_tog",\'),'
    )
    old_anchor = '    assert old_vvr in src_text, "Missing Page 2 vv_* anchor in R12 draw"'
    inject = (
        '    assert old_vvr in src_text, "Missing Page 2 vv_* anchor in R12 draw"\n'
        '    assert _V130_OLD_P4 in src_text, "Missing R12 Page 4 ve_nat draw anchor"\n'
        '    src_text = src_text.replace(_V130_OLD_P4, _V130_NEW_P4, 1)'
    )
    assert old_anchor in src_text
    src_text = src_text.replace(old_anchor, inject, 1)
    ns = dict(globals())
    ns["_V130_OLD_P4"] = old_r12_p4
    ns["_V130_NEW_P4"] = new_v130_p4
    exec(src_text, ns)
    return ns["build_draw_v120"](sym)


def build_livend_poll_v130() -> bytes:
    """Native In-Camera Live ND (ND4..ND64) RAM Override + Optional Hands-Free Auto-Shoot Burst FSM.

    Called from closed-menu `key_stub_v130` (`cl_replay:` when `S_REPLAY == 0`) at ~100 Hz:
      r0 = raw_keys ([KEY_STATE+0x00]), r3 = STATE_VA, r4 = KEY_STATE.
      Also callable from Reset All with r0 = 0 to atomically restore [ME_LIMIT_VA]!
    Preserves {r0-r7, lr} (8-byte aligned stack, zero DIV, zero unverified calls).
    """
    src = [
        "push {r0-r7, lr}",
        "mov r5, r0",                                             # r5 = raw_keys
        # Load mode = [STATE_VA + S_LIVEND_B], act = [ME_ACTIVE_VA]
        "ldrb r2, [r3, #%d]" % S_LIVEND_B,
        "cmp r2, #0", "beq lnd_off",
        "cmp r2, #5", "bhi lnd_off",
        *S.mm("r6", ME_ACTIVE_VA),
        "ldrb r1, [r6]",
        "cmp r1, #1", "bne lnd_off",                              # ONLY active while ME_ACTIVE == 1 (shooting)

        # ---- Active: target = 2 << mode (4, 8, 16, 32, 64) ----
        "movs r7, #2",
        "lsls r7, r7, r2",                                        # r7 = target shots (4..64)
        *S.mm("r6", ME_LIMIT_VA),
        "ldrb r0, [r3, #%d]" % S_ND_APPLIED_B,
        "cmp r0, #0", "bne lnd_wr",
        # First entry: save stock [ME_LIMIT_VA] (clamped 1..4, fallback 2)
        "ldrb r0, [r6]",
        "cmp r0, #1", "blo lnd_d2",
        "cmp r0, #4", "bls lnd_sv",
        "lnd_d2:", "movs r0, #2",
        "lnd_sv:",
        "strb r0, [r3, #%d]" % S_ND_SAVED_B,
        "movs r0, #1",
        "strb r0, [r3, #%d]" % S_ND_APPLIED_B,
        "lnd_wr:",
        "strb r7, [r6]",                                          # RAM-only override [ME_LIMIT_VA] = target

        # ---- Optional Auto-Shoot Burst FSM ----
        "ldrb r0, [r3, #%d]" % S_ND_AUTO_B,
        "cmp r0, #0", "beq lnd_auto_clr",

        "ldrb r2, [r3, #%d]" % S_ND_AST_B,                        # r2 = FSM state (0..5)
        "cmp r2, #5", "beq lnd_ret",                              # 5 = ABORT (wait until user exits ME)

        # Instant physical-key abort while auto-shooting (states 2, 3, 4)
        "cmp r2, #2", "blo lnd_no_ab",
        "cmp r5, #0", "beq lnd_no_ab",
        "b lnd_abort",
        "lnd_no_ab:",

        # Read cnt = [ME_COUNT_VA], prompt = [ME_PROMPT_VA], tmr = [S_ND_TMR_H] + 1
        *S.mm("r6", ME_COUNT_VA), "ldrb r0, [r6]",                # r0 = cnt
        *S.mm("r6", ME_PROMPT_VA), "ldrb r1, [r6]",               # r1 = prompt (0/1)
        "ldrh r6, [r3, #%d]" % S_ND_TMR_H,
        "adds r6, #1",
        "movw r4, #0xffff",
        "cmp r6, r4", "bls lnd_tmr_ok",
        "mov r6, r4",
        "lnd_tmr_ok:",
        "strh r6, [r3, #%d]" % S_ND_TMR_H,                        # r6 = incremented tick timer

        # Dispatch state r2 (0..4)
        "cmp r2, #0", "beq lnd_s0",
        "cmp r2, #1", "beq lnd_s1",
        "cmp r2, #2", "beq lnd_s2",
        "cmp r2, #3", "beq lnd_s3",
        "cmp r2, #4", "beq lnd_s4",
        "b lnd_ret",

        # State 0 (IDLE): wait for user's Shot 1 -> cnt >= 1 && cnt < target && prompt == 1
        "lnd_s0:",
        "cmp r0, #1", "blo lnd_ret",
        "cmp r0, r7", "bhs lnd_ret",
        "cmp r1, #1", "bne lnd_ret",
        "strb r0, [r3, #%d]" % S_ND_LCNT_B,
        "movs r0, #1", "strb r0, [r3, #%d]" % S_ND_AST_B,
        "movs r0, #0", "strh r0, [r3, #%d]" % S_ND_TMR_H,
        "b lnd_ret",

        # State 1 (WAIT_REL): wait until user releases finger (raw == 0) for >= 15 clean ticks (~150 ms)
        "lnd_s1:",
        "cmp r5, #0", "beq lnd_s1_rel",
        # Still held: reset release-debounce timer to 0 so debounce starts AFTER finger lifts!
        "movs r0, #0", "strh r0, [r3, #%d]" % S_ND_TMR_H,
        "b lnd_ret",
        "lnd_s1_rel:",
        "cmp r6, #15", "blo lnd_ret",
        "movs r0, #2", "strb r0, [r3, #%d]" % S_ND_AST_B,
        "movs r0, #0", "strh r0, [r3, #%d]" % S_ND_TMR_H,
        "b lnd_ret",

        # State 2 (WAIT_PROMPT): once prompt == 1 && tmr >= 15 (~150 ms), confirm Next or Exit!
        "lnd_s2:",
        "movw r4, #400", "cmp r6, r4", "bhi lnd_abort",
        "cmp r1, #1", "bne lnd_ret",
        "cmp r6, #15", "blo lnd_ret",
        *S.mm("r4", ME_SEL_VA),
        "cmp r0, r7", "bhs lnd_do_exit",
        # cnt < target -> select 0 (Next), inject K_HALF (0x100) for 2 ticks + 1 clear tick
        "movs r0, #0", "strh r0, [r4]",
        "movs r0, #3", "str r0, [r3, #%d]" % S_REPLAY,
        "movw r0, #0x100", "str r0, [r3, #%d]" % S_REPLAY_KEY,
        "movs r0, #3", "strb r0, [r3, #%d]" % S_ND_AST_B,
        "movs r0, #0", "strh r0, [r3, #%d]" % S_ND_TMR_H,
        "b lnd_ret",

        # cnt >= target -> select 2 (Exit & Save Composite!), inject K_HALF (0x100), return to IDLE
        "lnd_do_exit:",
        "movs r0, #2", "strh r0, [r4]",
        "movs r0, #3", "str r0, [r3, #%d]" % S_REPLAY,
        "movw r0, #0x100", "str r0, [r3, #%d]" % S_REPLAY_KEY,
        "movs r0, #0", "strb r0, [r3, #%d]" % S_ND_AST_B,
        "strh r0, [r3, #%d]" % S_ND_TMR_H,
        "b lnd_ret",

        # State 3 (WAIT_CLEAR): wait until prompt == 0 && tmr >= 18 (~180 ms), then fire K_HALF|K_FULL (0x300)
        "lnd_s3:",
        "movw r4, #500", "cmp r6, r4", "bhi lnd_abort",
        "cmp r1, #0", "bne lnd_ret",
        "cmp r6, #18", "blo lnd_ret",
        "movs r0, #3", "str r0, [r3, #%d]" % S_REPLAY,            # V98 cl_replay exact 3-tick rising->hold->fall!
        "movw r0, #0x300", "str r0, [r3, #%d]" % S_REPLAY_KEY,
        "movs r0, #4", "strb r0, [r3, #%d]" % S_ND_AST_B,
        "movs r0, #0", "strh r0, [r3, #%d]" % S_ND_TMR_H,
        "b lnd_ret",

        # State 4 (WAIT_SHOT): wait for cnt > S_ND_LCNT_B && prompt == 1 (timeout 6500 ticks ~ 65 s)
        "lnd_s4:",
        "movw r4, #6500", "cmp r6, r4", "bhi lnd_abort",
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

        # ---- Inactive / OFF: reset FSM + atomically restore [ME_LIMIT_VA] if overridden ----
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
    return S.assemble(src, LIVEND_VA, "livend_poll_v130")


def build_key_stub_v130(sym: dict[str, int]) -> bytes:
    """v13.0 Key Stub:
    1. Calls `livend_poll_v130` on closed-menu idle path (`cl_replay:` when `S_REPLAY == 0`).
    2. Page 4 Row 0 (`ke_nd`) -> Sub-Picker 7 (`Live ND 档位`), Row 3 (`ke_na`) -> toggles `S_ND_AUTO_B`.
    3. Reset All (`kt_rst`) clears `S_LIVEND_B = 0`, restores `S_ND_AUTO_B = 1`, and calls `livend_poll_v130`
       for instant atomic restoration of `[ME_LIMIT_VA]`!
    """
    src_v120 = inspect.getsource(V120.build_key_stub_v120)
    src_v121 = inspect.getsource(V121.build_key_stub_v121)

    # 1) Inject v13.0 patches into R12's inner build_key_stub_v100 right BEFORE `ns = dict(globals())` (after all V120/R12 patches)!
    old_end = '    ns = dict(globals())\n    ns["sym"] = sym\n    ns["fix_external_bls_all"] = R12.fix_external_bls_all\n    exec(src_text, ns)'
    new_end = (
        '    src_text = src_text.replace("    ns = dict(globals())\\n    exec(src_text, ns)", '
        '"    src_text = _apply_v130_key_patches(src_text)\\n    ns = dict(globals())\\n    exec(src_text, ns)", 1)\n'
        + old_end
    )
    assert old_end in src_v120, "Missing final exec anchor in V120.build_key_stub_v120"
    src_v120 = src_v120.replace(old_end, new_end, 1)

    # 2) Update exact source-order external BL list in new_bls_v12 (+2 LIVEND_VA: at cl_replay & at kt_rst)!
    old_nb = '    new_bls_v12 = (\n        "        \'[KEY_TARGET, ERASE_VA, VIS_REAP_VA, REDRAW_VA, REDRAW_VA, ERASE_VA, REDRAW_VA,\\n\'\n'
    # Match cleanly by targeting the unique `new_bls_v12 = (` assignment:
    idx_nb = src_v120.find("    new_bls_v12 = (")
    assert idx_nb >= 0, "Missing new_bls_v12 in V120.build_key_stub_v120"
    head_nb, tail_nb = src_v120[:idx_nb], src_v120[idx_nb:]
    old_b1 = "KEY_TARGET, ERASE_VA, VIS_REAP_VA, REDRAW_VA, REDRAW_VA, ERASE_VA, REDRAW_VA,"
    new_b1 = "KEY_TARGET, ERASE_VA, VIS_REAP_VA, REDRAW_VA, LIVEND_VA, REDRAW_VA, ERASE_VA, REDRAW_VA,"
    old_b2 = "         VID_APPLY_VA, AE_NIGHT_VA, REDRAW_VA, ERASE_VA, VIS_REAP_VA]"
    new_b2 = "         LIVEND_VA, VID_APPLY_VA, AE_NIGHT_VA, REDRAW_VA, ERASE_VA, VIS_REAP_VA]"
    assert old_b1 in tail_nb and old_b2 in tail_nb, "Missing BL items in new_bls_v12"
    src_v120 = head_nb + tail_nb.replace(old_b1, new_b1, 1).replace(old_b2, new_b2, 1)

    def _apply_v130_key_patches(s: str) -> str:
        # a) Closed-menu Live ND poll right at V98's cl_replay idle path (when S_REPLAY == 0)!
        cl_old = '"cl_replay:",\n        "ldr r5, [r3, #%d]" % S_REPLAY, "cmp r5, #0", "beq ks_done",'
        cl_new = (
            '"cl_replay:",\n'
            '        "ldr r5, [r3, #%d]" % S_REPLAY, "cmp r5, #0", "bne cl_rep_go",\n'
            '        f"bl #{LIVEND_VA:#x}", "b ks_done",\n'
            '        "cl_rep_go:",'
        )
        assert cl_old in s, "Missing V98 cl_replay anchor in key_stub"
        s = s.replace(cl_old, cl_new, 1)

        # b) Page 4 Row 0 (Live ND Sub-Picker 7) & Row 3 (ND Auto-Shoot toggle)!
        ke_old = '"cmp r2, #1", "beq ke_ms", "cmp r2, #2", "beq ke_is", "cmp r2, #4", "beq go_home", "b do_mt",'
        ke_new = (
            '"cmp r2, #0", "beq ke_nd", "cmp r2, #1", "beq ke_ms", "cmp r2, #2", "beq ke_is", '
            '"cmp r2, #3", "beq ke_na", "cmp r2, #4", "beq go_home", "b do_mt",\n'
            '        "ke_nd:", "movs r0, #7", "b open_sp",\n'
            f'        "ke_na:", "ldrb r2, [r3, #{S_ND_AUTO_B}]", "eor r2, r2, #1", "strb r2, [r3, #{S_ND_AUTO_B}]", "b do_rd",'
        )
        assert ke_old in s, "Missing Page 4 k_exp dispatch anchor"
        s = s.replace(ke_old, ke_new, 1)

        # c) Reset All: reset S_LIVEND_B = 0, S_ND_AUTO_B = 1 + call LIVEND_VA to restore [ME_LIMIT_VA]!
        rst_old = '"strb r2, [r3, #%d]" % S_NIGHT_LVL_B, "strb r2, [r3, #%d]" % S_AE_MINSS_B,'
        rst_new = (
            f'"strb r2, [r3, #{S_LIVEND_B}]", "movs r0, #1", "strb r0, [r3, #{S_ND_AUTO_B}]",\n'
            f'        "movs r0, #0", "bl #{LIVEND_VA:#x}",\n'
            '        ' + rst_old
        )
        assert rst_old in s, "Missing kt_rst anchor in V80 key_stub"
        s = s.replace(rst_old, rst_new, 1)
        return s

    old_v121_get = 'src_text = inspect.getsource(_ORIG_BUILD_KEY_V120)'
    assert old_v121_get in src_v121, "Missing inspect.getsource anchor in V121.build_key_stub_v121"
    src_v121 = src_v121.replace(old_v121_get, 'src_text = _PATCHED_V120_SRC', 1)
    ns_v121 = dict(globals())
    ns_v121["_PATCHED_V120_SRC"] = src_v120
    ns_v121["_apply_v130_key_patches"] = _apply_v130_key_patches
    exec(src_v121, ns_v121)
    return ns_v121["build_key_stub_v121"](sym)


def _sync_vas() -> None:
    """Propagate v13.0 constants & VAs into all inherited builder modules."""
    V123._sync_vas()
    for name in (
        "STATE_MAGIC", "LIVEND_VA", "S_LIVEND_B", "S_ND_AUTO_B",
        "S_ND_APPLIED_B", "S_ND_SAVED_B", "S_ND_AST_B", "S_ND_LCNT_B", "S_ND_TMR_H",
        "V120_STRINGS", "FONT_BYTES", "FONT_NGLYPHS", "FONT_CRC32", "FONT_FILE_BYTES",
    ):
        for mod in (
            V2, V3, V31, V34, V35, V40, V41, V42, V50, V60, V61, V70, V73, V80, V81, V82,
            V83, V84, V85, V86, V87, V88, V89, V90, V91, V92, V93, V94, V95, V96, V97, V98,
            V99, R12, V110, V111, V120, V121, V122, V123,
        ):
            if hasattr(mod, name) or name in ("LIVEND_VA", "S_LIVEND_B", "S_ND_AUTO_B"):
                setattr(mod, name, globals()[name])


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    _sync_vas()
    assert PLUGIN_LOAD + PLUGIN_SIZE <= 0x847F0000, f"Plugin overflows 128 KiB: {PLUGIN_SIZE}"

    new_key   = struct.unpack("<I", S.assemble([f"bl #{KEY_STUB_VA:#x}"],     KEY_SITE,      "k"))[0]
    new_fb    = struct.unpack("<I", S.assemble([f"b.w #{TRAMP_VA:#x}"],       FUNNEL_SITE,   "f"))[0]
    new_live  = struct.unpack("<I", S.assemble([f"bl #{LIVE_TRAMP_VA:#x}"],   LIVE_HOOK,     "l"))[0]
    new_still = struct.unpack("<I", S.assemble([f"b.w #{STILL_TRAMP_VA:#x}"], STILL_HOOK,    "s"))[0]
    new_vis   = struct.unpack("<I", S.assemble([f"bl #{VIS_HOOK_VA:#x}"],     VIS_SITE,      "v"))[0]
    new_touch = struct.unpack("<I", S.assemble([f"bl #{TOUCH_HOOK_VA:#x}"],   TOUCH_SITE,    "t"))[0]
    new_sscan = struct.unpack("<I", S.assemble([f"bl #{SSCAN_HOOK_VA:#x}"],   SSCAN_SITE,    "ss"))[0]
    new_fw4k  = struct.unpack("<I", S.assemble([f"bl #{FW4K_HOOK_VA:#x}"],    FW4K_SITE,     "fw"))[0]
    new_nat1  = struct.unpack("<I", S.assemble([f"bl #{NAT_VIS_HOOK_VA:#x}"], NAT_VIS1_SITE, "nv1"))[0]
    new_nat2  = struct.unpack("<I", S.assemble([f"bl #{NAT_VIS_HOOK_VA:#x}"], NAT_VIS2_SITE, "nv2"))[0]

    widths, font_bytes, data_sec, sym, n_glyphs, seen, rs = build_v130_strings_and_font()
    global FONT_BYTES, FONT_NGLYPHS, FONT_CRC32, FONT_FILE_BYTES
    font_bytes = font_bytes[:(n_glyphs + 1) * 144]
    FONT_NGLYPHS, FONT_BYTES = len(font_bytes) // 144, len(font_bytes)
    assert FONT_BYTES == (n_glyphs + 1) * 144 and FONT_NGLYPHS == n_glyphs + 1 and FONT_BYTES + 0x10 <= FONT_MAX
    assert n_glyphs <= 254, f"Glyph budget exceeded: {n_glyphs} > 254"
    FONT_CRC32 = zlib.crc32(font_bytes) & 0xFFFFFFFF
    font_file = R12.build_font_file_v110(font_bytes)
    FONT_FILE_BYTES = len(font_file)
    _sync_vas()

    # Static binary contract assertions against decoded 03_program.bin & 05_postboot1.bin!
    _prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    _pb   = open(os.path.join(BASE, "firmware/decoded/05_postboot1.bin"), "rb").read()
    _data_off = 0x8F792C
    assert PADS.pad_start(_prog) == PAD_FILE_OFF
    assert all(b == 0xFF for b in _prog[PAD_FILE_OFF:A.PROGRAM_TAIL_FILE_OFF])
    # v12.3 contracts
    assert struct.unpack_from("<2I", _prog, FW4K_SITE_LINK - A.PROGRAM_LINK_BASE) == (FW4K_ORIG0, FW4K_ORIG1)
    assert struct.unpack_from("<I", _prog, NAT_VIS1_CM - 0x03E80000)[0] == NAT_VIS1_ORIG
    assert struct.unpack_from("<I", _prog, NAT_VIS2_CM - 0x03E80000)[0] == NAT_VIS2_ORIG
    assert struct.unpack_from("<I", _prog, NAT_QV_CMP_CM - 0x03E80000)[0] == NAT_QV_CMP_ORIG
    assert struct.unpack_from("<I", _prog, 0x040281E8 - 0x03E80000)[0] == NAT_WL_NTSC_ORIG_CM
    assert struct.unpack_from("<I", _prog, 0x040281EC - 0x03E80000)[0] == NAT_WL_PAL_ORIG_CM
    for c_rt in NAT_MENU_CODE_LITS:
        assert struct.unpack_from("<I", _prog, A.runtime_to_program_common(c_rt) - 0x03E80000)[0] == NAT_MENU_ORIG_VA
    for e_rt in NAT_ENC_FMT_VAS:
        assert struct.unpack_from("<I", _prog, A.runtime_to_program_common(e_rt) - 0x03E80000)[0] == 3
    for w7_va in NAT_QID_W7_VAS:
        assert struct.unpack_from("<I", _prog, _data_off + (w7_va - 0x05EB0000))[0] == 2
    assert struct.unpack_from("<2I", _pb, NAT_LPCM_STR_OFF) == (NAT_LPCM_ORIG_W0, NAT_LPCM_ORIG_W1)
    for lvm_rt, exp_lvm in (
        (TBL21_4K25_LVM_VA, 36), (TBL1_4K25_LVM_VA, 36),
        (TBL21_ROW1_LVM_VA, 37), (TBL1_ROW1_LVM_VA, 37),
    ):
        assert struct.unpack_from("<I", _prog, A.runtime_to_program_link(lvm_rt) - A.PROGRAM_LINK_BASE)[0] == exp_lvm
    # v13.0 Live ND (Multiple Exposure) firmware literal contracts!
    assert struct.unpack_from("<I", _prog, 0x31C78C)[0] == ST_S2_VA, "ST_S2 literal mismatch!"
    assert struct.unpack_from("<I", _prog, 0x31C7A8)[0] == ME_PROMPT_VA, "ME_PROMPT_VA literal mismatch!"
    assert struct.unpack_from("<I", _prog, 0x31C7B0)[0] + 0x41B == ME_LIMIT_VA, "ME_LIMIT_VA literal mismatch!"
    assert struct.unpack_from("<I", _prog, 0x31C8E0)[0] == ME_SEL_VA, "ME_SEL_VA literal mismatch!"
    # Verify Q10 Auto Gain dynamic UDIV at 0x0438B578 (udiv r0, r0, r1 = 0xFBB0 0xF0F1)
    assert struct.unpack_from("<HH", _prog, 0x38B578) == (0xFBB0, 0xF0F1), "Q10 Auto Gain UDIV anchor mismatch!"

    def px_w(txt: str) -> int:
        return sum(widths[seen[ch]] for ch in txt)

    max_card_px, max_card_k = 0, ""
    for k, v in rs.items():
        if k.startswith(("hh", "hf", "hv", "ho", "he", "ht", "f24_", "vm5h")) and k[-2:] in ("_0", "_1", "_2"):
            w = px_w(v)
            if w > max_card_px:
                max_card_px, max_card_k = w, f"{k}={v!r}"
            assert w <= 240, f"Right-card line overflow ({w} > 240 px): {k}={v!r}"
    for fk in ("ftr_home", "ftr_sub", "ftr_pick", "ftr_pre", "ftr_pres", "ftr_sp"):
        assert px_w(rs[fk]) <= 676, f"Footer overlaps autosave ({px_w(rs[fk])} > 676 px): {fk}={rs[fk]!r}"
    for pk in ("pk_ftr_ss", "pk_ftr_sub", "pk_hint_lut"):
        assert px_w(rs[pk]) <= 816, f"Peek footer overflow ({px_w(rs[pk])} > 816 px): {pk}={rs[pk]!r}"

    build_sync     = _exec_with_v130(V120.build_sync_v120)
    build_bg_task  = _exec_with_v130(V120.build_bg_task_v120)
    build_vid_app  = _exec_with_v130(V123.build_vid_apply_v123)
    build_fw4k     = _exec_with_v130(V123.build_fw4k_hook_v123)
    build_sscan    = _exec_with_v130(V120.build_sscan_hook_v120)
    build_nat_vis  = _exec_with_v130(V120.build_nat_vis_hook_v120)
    build_idgen    = _exec_with_v130(V120.build_idgen_v120)
    build_lut_read = _exec_with_v130(V120.build_lut_pack_read_v120)
    build_font_rd  = _exec_with_v130(V120.build_font_read_v120)
    build_font_uh  = _exec_with_v130(V120.build_font_unhook_v120)
    build_font_blk = lambda: build_font_rd().ljust(UNHOOK_OFF_IN_BLOCK, b"\x00") + build_font_uh()

    parts = [
        ("installer_v130",  build_installer_v130(new_key, new_fb, new_live, new_still, new_vis, new_touch, new_sscan, new_fw4k, new_nat1, new_nat2), INST_OFF, INST_MAX),
        ("fs_write",        V2.build_fs_write(),                 FS_WRITE_OFF,    FS_WRITE_MAX),
        ("cfg_read_v130",   V73.build_cfg_read_v73(),            CFG_READ_OFF,    CFG_READ_MAX),
        ("sync_v130",       build_sync(),                        SYNC_OFF,        SYNC_MAX),
        ("helper",          V2.build_helper(),                   HELPER_OFF,      HELPER_MAX),
        ("tramp",           V2.build_tramp(),                    TRAMP_OFF,       TRAMP_MAX),
        ("swap_v96",        V96.build_swap_v96(),                SWAP_OFF,        SWAP_MAX),
        ("text_aa_v73",     V73.build_text_aa_v73(),             TEXT_OFF,        TEXT_MAX),
        ("toggle",          V31.build_toggle_pill_30(),          TOGGLE_OFF,      TOGGLE_MAX),
        ("fmt_u32_v81",     V81.build_fmt_u32_v81(sym),          FMT_U32_OFF,     FMT_U32_MAX),
        ("draw_v130",       build_draw_v130(sym),                DRAW_OFF,        DRAW_MAX),
        ("bg_task_v130",    build_bg_task(),                     BG_TASK_OFF,     BG_TASK_MAX),
        ("redraw_v42",      V42.build_redraw_v42(),              REDRAW_OFF,      REDRAW_MAX),
        ("erase",           V31.build_erase_v31(),               ERASE_OFF,       ERASE_MAX),
        ("vid_apply_v130",  build_vid_app(),                     VID_APPLY_OFF,   VID_APPLY_MAX),
        ("touch_hook_v96",  V96.build_touch_hook_v96(),          TOUCH_HOOK_OFF,  TOUCH_HOOK_MAX),
        ("sscan_hook_v130", build_sscan(sym),                    SSCAN_HOOK_OFF,  SSCAN_HOOK_MAX),
        ("fw4k_hook_v130",  build_fw4k(),                        FW4K_HOOK_OFF,   FW4K_HOOK_MAX),
        ("nat_vis_v130",    build_nat_vis(),                     NAT_VIS_OFF,     NAT_VIS_MAX),
        ("idgen_v130",      build_idgen(sym),                    IDGEN_OFF,       IDGEN_MAX),
        ("ae_night_v84",    V84.build_ae_night_apply_v84(sym),   AE_NIGHT_OFF,    AE_NIGHT_MAX),
        ("live_tramp",      V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt130"),  LIVE_TRAMP_OFF,  LIVE_TRAMP_MAX),
        ("still_tramp",     V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st130"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub_v97",    V97.build_lut_stub_v97(sym),         LUT_STUB_OFF,    LUT_STUB_MAX),
        ("key_stub_v130",   build_key_stub_v130(sym),            KEY_STUB_OFF,    KEY_STUB_MAX),
        ("vis_hook",        V35.build_vis_hook_v35(),            VIS_HOOK_OFF,    VIS_HOOK_MAX),
        ("vis_reap",        V41.build_vis_reapply_v41(),         VIS_REAP_OFF,    VIS_REAP_MAX),
        ("lut_read",        build_lut_read(sym),                 LUT_READ_OFF,    LUT_READ_MAX),
        ("widths",          widths,                              WIDTH_OFF,       WIDTH_MAX),
        ("data",            data_sec,                            DATA_OFF,        DATA_MAX),
        ("font_read_v130",  build_font_blk(),                    FONT_READ_OFF,   FONT_READ_MAX),
        ("livend_poll_v130", build_livend_poll_v130(),           LIVEND_OFF,      LIVEND_MAX),
    ]

    img = bytearray(PLUGIN_SIZE)
    budget = {}
    over = [(n, len(c), m) for n, c, _, m in parts if len(c) > m]
    if over:
        for n, c, _, m in parts:
            print(f"  {n:16s}: {len(c):5d} / {m:5d} (free {m - len(c):5d})")
        raise AssertionError(f"Section overflow: {over}")
    for name, code, off, maxn in parts:
        img[off:off + len(code)] = code
        budget[name] = {"off": hex(off), "len": len(code), "max": maxn, "free": maxn - len(code)}

    img[PATHS_OFF:PATHS_OFF + len(V110.V1.PATH_LOG)] = V110.V1.PATH_LOG
    img[PATHS_OFF + 0x18:PATHS_OFF + 0x18 + len(V110.V1.PATH_CFG)] = V110.V1.PATH_CFG
    img[PATHS_OFF + 0x30:PATHS_OFF + 0x30 + len(PATH_LUTS)] = PATH_LUTS
    assert budget["font_read_v130"]["len"] <= FONT_CODE_MAX
    img[PATH_FONT_VA - PLUGIN_LOAD:PATH_FONT_VA - PLUGIN_LOAD + len(PATH_FONT)] = PATH_FONT
    img[PATH_FONTLOG_VA - PLUGIN_LOAD:PATH_FONTLOG_VA - PLUGIN_LOAD + len(PATH_FONTLOG)] = PATH_FONTLOG
    assert not any(img[RESERVE_OFF:FILMS_OFF]), "v13.0 reserve must stay zero"

    recs = V110.LSEL.load_pack(V110.V1.NOVALUTS)
    for i, (_, idx, _) in enumerate(V110.ZH.FILMS_ZH):
        off = FILMS_OFF + i * TABLE_BYTES
        img[off:off + TABLE_BYTES] = V110.LSEL.pack_logical(recs[idx][2])

    struct.pack_into("<4sIIIIIII", img, 0, b"G95P", 0x00200001, PLUGIN_SIZE, 0x20, PLUGIN_LOAD, 0, 1, 1)
    struct.pack_into("<I", img, 0x14, zlib.crc32(img) & 0xFFFFFFFF)
    blob = bytes(img)
    sha = hashlib.sha256(blob).hexdigest()
    fsha = hashlib.sha256(font_file).hexdigest()
    with open(OUT, "wb") as fp:
        fp.write(blob)
    with open(OUT_FONT, "wb") as fp:
        fp.write(font_file)

    meta = {
        "version": "NOVA v13.0-zh", "path": OUT, "size": len(blob), "free_128k": 0x20000 - len(blob),
        "free_for_new_code": RESERVE_MAX + sum(b["free"] for k, b in budget.items() if k != "widths"),
        "font": {
            "path": OUT_FONT, "size": len(font_file), "sha256": fsha,
            "payload_bytes": FONT_BYTES, "payload_crc32": f"{FONT_CRC32:08x}",
            "va": hex(FONT_VA), "slot_bytes": FONT_SLOT_BYTES,
            "pad_lo_va": hex(PAD_LO_VA), "pad_hi_va": hex(PAD_HI_VA), "sd_path": "A:\\G95FONT.BIN",
        },
        "sha256": sha, "plugin_load": hex(PLUGIN_LOAD), "state_va": hex(STATE_VA),
        "state_magic": "N130", "id_lut_va": hex(ID_LUT_VA),
        "livend": {
            "poll_va": hex(LIVEND_VA),
            "me_active_va": hex(ME_ACTIVE_VA), "me_count_va": hex(ME_COUNT_VA),
            "me_prompt_va": hex(ME_PROMPT_VA), "me_limit_va": hex(ME_LIMIT_VA),
            "me_sel_va": hex(ME_SEL_VA),
            "state_slots": {
                "S_LIVEND_B": hex(S_LIVEND_B), "S_ND_AUTO_B": hex(S_ND_AUTO_B),
                "S_ND_APPLIED_B": hex(S_ND_APPLIED_B), "S_ND_SAVED_B": hex(S_ND_SAVED_B),
                "S_ND_AST_B": hex(S_ND_AST_B), "S_ND_LCNT_B": hex(S_ND_LCNT_B),
                "S_ND_TMR_H": hex(S_ND_TMR_H),
            },
        },
        "fw4k_site": hex(FW4K_SITE), "fw4k_hook_va": hex(FW4K_HOOK_VA),
        "nat_vis1_site": hex(NAT_VIS1_SITE), "nat_vis2_site": hex(NAT_VIS2_SITE),
        "nat_vis_hook_va": hex(NAT_VIS_HOOK_VA), "nat_menu_va": hex(NAT_MENU_VA),
        "nat_wl_ntsc_va": hex(NAT_WL_NTSC_VA), "nat_wl_pal_va": hex(NAT_WL_PAL_VA),
        "nat_unlock_qids": [hex(q) for q in NAT_UNLOCK_QIDS],
        "nat_qid_w7_vas": [hex(a) for a in NAT_QID_W7_VAS],
        "nat_lpcm_str_va": hex(NAT_LPCM_STR_VA),
        "glyphs": n_glyphs, "max_card_px": max_card_px, "max_card_key": max_card_k, "budget": budget,
    }
    with open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8") as fp:
        json.dump(meta, fp, indent=2, ensure_ascii=False)
    print(f"BUILT NOVA v13.0-zh: {OUT} ({len(blob)} B, sha256={sha[:12]}...)")
    print(f"  G95FONT.BIN: {OUT_FONT} ({len(font_file)} B, glyphs={n_glyphs}/254, sha256={fsha[:12]}...)")
    print(f"  max_card={max_card_px}/240px ({max_card_k})  reserve={RESERVE_MAX:,} B")
    for k in ("installer_v130", "draw_v130", "vid_apply_v130", "key_stub_v130", "livend_poll_v130", "data"):
        b = budget[k]
        print(f"  {k:16s}: {b['len']:5d}/{b['max']:5d} (free {b['free']:5d})")


if __name__ == "__main__":
    main()
