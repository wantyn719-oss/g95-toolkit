#!/usr/bin/env python3
"""Menu opened by the stock MENU key, so the stock menu captures d-pad.

Evidence from the 4f62289d session (2026-12-14):
  * the UI action dispatcher never fired (ring count 0), so playback keys
    are not dispatched there -- that layer is dead;
  * but with the stock menu open the user reports d-pad is smooth, i.e.
    the stock menu captures the keys and our key stub still sees them.

Design:
  * MENU (word0 bit 0x10, measured) toggles our menu on/off.  The stock
    menu opens/closes with the same presses and keeps d-pad away from the
    playback soft buttons.
  * Up/Down move the selection while open; Left/Right/SET/AF-AE do
    nothing (no stock soft-key bindings, no accidental close).
  * Playback leaving playback closes our menu.
  * The dead dispatcher hook and the old ring filter are restored to the
    stock words; nothing is hooked at either site.
"""
from __future__ import annotations

import json
import os
import struct
import sys
import zlib

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_menu_text_lut_drop2_build as D2                        # noqa: E402

D = D2.D
L = D2.L
S = L.S
T = D.T

OUT_DIR = os.path.join(BASE, "archive/experiments/menu_text_lut_menukey")
L.OUT_DIR = OUT_DIR
L.OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
L.REPORT = os.path.join(OUT_DIR, "menu_text_lut_menukey_report.json")

STATE_BYTES = 0x98
S_EVSITE = 0x90
S_EVINST = 0x94
L.STATE_BYTES = STATE_BYTES
L.S_EVSITE = S_EVSITE
L.S_EVINST = S_EVINST

OLD_DROP_BL = 0xF69AF27F        # 2f093629/22d1f37d ring-filter hook
OLD_SWALLOW_BL = 0xF7BDF0F5     # 4f62289d dispatcher hook


def build_stub() -> bytes:
    """MENU toggles our menu; Up/Down select; nothing else acts."""
    src = [
        "push {r0-r7, lr}",
        f"bl #{T.KEYSCAN_TARGET:#x}",
        *S.mm("r3", L.STATE_VA),
        "ldr r0, [r3, #%d]" % L.S_HITS,
        "adds r0, #1",
        "str r0, [r3, #%d]" % L.S_HITS,
        "ldr r12, [r3]",
        "str r12, [r3, #%d]" % L.S_SEEN,
        *S.mm("r0", L.STATE_MAGIC),
        "cmp r12, r0",
        "bne ks_done",
        "ldr r0, [r3, #%d]" % L.S_SCANS,
        "adds r0, #1",
        "str r0, [r3, #%d]" % L.S_SCANS,
        # ---- snapshot both key words -----------------------------------
        *S.mm("r4", T.KEY_STATE),
        "ldr r0, [r4]",
        "ldr r6, [r3, #%d]" % L.S_PREV_AF,
        "str r0, [r3, #%d]" % L.S_PREV_AF,
        "ldr r2, [r4, #0xc]",
        "ldr r7, [r3, #%d]" % L.S_PREV_PLAY,
        "str r2, [r3, #%d]" % L.S_PREV_PLAY,
        "str r2, [r3, #%d]" % L.S_W3,
        # ---- MENU rising edge: toggle our menu -------------------------
        "tst r0, #0x10",
        "beq no_menu_key",
        "tst r6, #0x10",
        "bne no_menu_key",
        "ldr r1, [r3, #%d]" % L.S_FLAGS,
        "eor r1, r1, #1",
        "str r1, [r3, #%d]" % L.S_FLAGS,
        "tst r1, #1",
        "beq menu_key_close",
        "ldr r0, [r3, #%d]" % L.S_OPEN,
        "adds r0, #1",
        "str r0, [r3, #%d]" % L.S_OPEN,
        "movs r0, #0",
        "str r0, [r3, #%d]" % L.S_SEL,
        "b ks_done",
        "menu_key_close:",
        "ldr r0, [r3, #%d]" % L.S_CLOSE,
        "adds r0, #1",
        "str r0, [r3, #%d]" % L.S_CLOSE,
        *S.mm("r5", L.GUARD_VA),
        "movs r0, #0",
        "str r0, [r5]",
        "b ks_done",
        # ---- leaving playback closes our menu --------------------------
        "no_menu_key:",
        "tst r2, #0x20",
        "beq play_done",
        "tst r7, #0x20",
        "bne play_done",
        "ldr r1, [r3, #%d]" % L.S_FLAGS,
        "eor r1, r1, #2",
        "str r1, [r3, #%d]" % L.S_FLAGS,
        "tst r1, #2",
        "bne play_done",
        "tst r1, #1",
        "beq play_done",
        "bic r1, r1, #1",
        "str r1, [r3, #%d]" % L.S_FLAGS,
        "ldr r0, [r3, #%d]" % L.S_CLOSE,
        "adds r0, #1",
        "str r0, [r3, #%d]" % L.S_CLOSE,
        *S.mm("r5", L.GUARD_VA),
        "movs r0, #0",
        "str r0, [r5]",
        "play_done:",
        # ---- open: Up (0x4) / Down (0x8) ------------------------------
        "ldr r1, [r3, #%d]" % L.S_FLAGS,
        "tst r1, #1",
        "beq ks_done",
        "tst r0, #0x4",
        "beq dpad_down",
        "tst r6, #0x4",
        "bne dpad_down",
        "ldr r1, [r3, #%d]" % L.S_SEL,
        "subs r1, #1",
        "bge up_ok",
        "movs r1, #2",
        "up_ok:",
        "str r1, [r3, #%d]" % L.S_SEL,
        "b sel_step",
        "dpad_down:",
        "tst r0, #0x8",
        "beq ks_done",
        "tst r6, #0x8",
        "bne ks_done",
        "ldr r1, [r3, #%d]" % L.S_SEL,
        "adds r1, #1",
        "cmp r1, #3",
        "blo down_ok",
        "movs r1, #0",
        "down_ok:",
        "str r1, [r3, #%d]" % L.S_SEL,
        "sel_step:",
        "ldr r0, [r3, #%d]" % L.S_DPOS,
        "adds r0, #1",
        "str r0, [r3, #%d]" % L.S_DPOS,
        "ks_done:",
        "pop {r0-r7, lr}",
        "bx lr",
    ]
    return S.fix_external_bls(
        S.assemble(src, L.STUB_VA, "menu key stub"),
        L.STUB_VA, [T.KEYSCAN_TARGET])


def build_installer(new_key_bl: int, new_funnel_bw: int,
                    new_live_bl: int, new_still_bw: int) -> bytes:
    src = [
        "push {r4-r11, lr}",
        "sub sp, #0x20",
        # ---- restore what older plugins left at the LUT/UI sites --------
        *S.mm("r4", L.LIVE_HOOK), "ldr r0, [r4]",
        *S.mm("r1", L.LIVE_STALE_WORD), "cmp r0, r1", "bne rest_still",
        *S.mm("r1", L.LIVE_ORIG_WORD), "str r1, [r4]",
        "rest_still:",
        *S.mm("r4", L.STILL_HOOK), "ldr r0, [r4]",
        *S.mm("r1", L.STILL_STALE_WORD), "cmp r0, r1", "bne rest_ui",
        *S.mm("r1", L.STILL_ORIG_WORD), "str r1, [r4]",
        "rest_ui:",
        *S.mm("r4", L.UI_HOOK), "ldr r0, [r4]",
        *S.mm("r1", L.UI_STALE_WORDS[0]), "cmp r0, r1", "beq rest_ui_hit",
        *S.mm("r1", L.UI_STALE_WORDS[1]), "cmp r0, r1", "bne rest_ui_done",
        "rest_ui_hit:", *S.mm("r1", L.UI_ORIG_WORD), "str r1, [r4]",
        "rest_ui_done:",
        *S.mm("r4", L.EVENT_HOOK), "ldr r0, [r4]",
        *S.mm("r1", L.EVENT_OLD_WORDS[0]), "cmp r0, r1", "beq rest_ev_hit",
        *S.mm("r1", L.EVENT_OLD_WORDS[1]), "cmp r0, r1", "beq rest_ev_hit",
        *S.mm("r1", OLD_SWALLOW_BL), "cmp r0, r1", "bne rest_ev_done",
        "rest_ev_hit:", *S.mm("r1", L.EVENT_ORIG_WORD), "str r1, [r4]",
        "rest_ev_done:",
        # ---- old ring filter site: restore if the last build patched it --
        *S.mm("r4", D.DROP_SITE), "ldr r0, [r4]",
        *S.mm("r1", OLD_DROP_BL), "cmp r0, r1", "bne rest_drop_done",
        *S.mm("r1", D.DROP_ORIG_WORD), "str r1, [r4]",
        "rest_drop_done:",
        # ---- state init --------------------------------------------------
        *S.mm("r4", L.STATE_VA), "ldr r0, [r4]",
        *S.mm("r1", L.STATE_MAGIC), "cmp r0, r1", "beq state_ok",
        "str r1, [r4]",
        "mov r5, r4", "adds r5, #4", "movs r0, #0",
        "movs r1, #%d" % (L.STATE_BYTES // 4 - 1),
        "clear_state:",
        "str r0, [r5], #4", "subs r1, #1", "bne clear_state",
        "movs r0, #2",
        "str r0, [r4, #%d]" % L.S_FLAGS,
        "state_ok:",
        *S.mm("r5", L.STATE_VA),
        "ldr r0, [r5, #%d]" % L.S_SERIAL,
        "adds r0, #1",
        "str r0, [r5, #%d]" % L.S_SERIAL,
        # ---- key-scan hook ------------------------------------------------
        *S.mm("r4", L.KEYSCAN_SITE), "ldr r8, [r4]",
        "str r8, [r5, #%d]" % L.S_SITE,
        "movs r7, #0",
        *S.mm("r1", L.KEYSCAN_ORIG), "cmp r8, r1", "bne ks_done",
        *S.mm("r1", new_key_bl), "str r1, [r4]", "orr r7, r7, #1",
        "ks_done:",
        "str r7, [r5, #%d]" % L.S_INSTALL,
        # ---- swap-funnel hook ----------------------------------------------
        *S.mm("r4", L.FUNNEL_SITE), "ldr r8, [r4]",
        "str r8, [r5, #%d]" % L.S_FSITE,
        "movs r7, #0",
        *S.mm("r1", L.FUNNEL_ORIG), "cmp r8, r1", "beq fb_patch",
        *S.mm("r1", new_funnel_bw), "cmp r8, r1", "bne fb_done",
        "fb_patch:",
        *S.mm("r1", new_funnel_bw), "str r1, [r4]",
        *S.mm("r1", L.FUNNEL_ORIG), "cmp r8, r1", "bne fb_done",
        "movs r7, #1",
        "fb_done:",
        "str r7, [r5, #%d]" % L.S_FINST,
        # ---- live LUT hook --------------------------------------------------
        *S.mm("r4", L.LIVE_HOOK), "ldr r8, [r4]",
        "str r8, [r5, #%d]" % L.S_LUTSITE,
        "movs r10, #0",
        *S.mm("r1", L.LIVE_ORIG_WORD), "cmp r8, r1", "beq lut_live_orig",
        *S.mm("r1", L.LIVE_STALE_WORD), "cmp r8, r1", "beq lut_live_stale",
        *S.mm("r1", new_live_bl), "cmp r8, r1", "bne lut_live_done",
        "b lut_live_patch",
        "lut_live_stale:",
        *S.mm("r1", L.LIVE_ORIG_WORD), "str r1, [r4]",
        "b lut_live_patch",
        "lut_live_orig:",
        "movs r10, #1",
        "lut_live_patch:",
        *S.mm("r1", new_live_bl), "str r1, [r4]",
        "lut_live_done:",
        "str r10, [r5, #%d]" % L.S_LUTINST,
        # ---- still LUT hook --------------------------------------------------
        *S.mm("r4", L.STILL_HOOK), "ldr r8, [r4]",
        "str r8, [r5, #%d]" % L.S_STILLSITE,
        "movs r10, #0",
        *S.mm("r1", L.STILL_ORIG_WORD), "cmp r8, r1", "beq lut_still_orig",
        *S.mm("r1", L.STILL_STALE_WORD), "cmp r8, r1", "beq lut_still_stale",
        *S.mm("r1", new_still_bw), "cmp r8, r1", "bne lut_still_done",
        "b lut_still_patch",
        "lut_still_stale:",
        *S.mm("r1", L.STILL_ORIG_WORD), "str r1, [r4]",
        "b lut_still_patch",
        "lut_still_orig:",
        "movs r10, #1",
        "lut_still_patch:",
        *S.mm("r1", new_still_bw), "str r1, [r4]",
        "lut_still_done:",
        "str r10, [r5, #%d]" % L.S_STILLINST,
        # ---- diagnostics + log ------------------------------------------------
        *S.mm("r1", L.EGL_WAIT_CLIENT), "str r1, [r5, #%d]" % L.S_EGLW,
        *S.mm("r5", L.LOWBUF), *S.mm("r6", L.STATE_VA), "mov r7, r5",
        "movw r0, #%d" % (L.STATE_BYTES // 4),
        "copy_state:",
        "ldr r1, [r6], #4", "str r1, [r7], #4",
        "subs r0, #1", "bne copy_state",
        "mov r0, r5", "movw r1, #%d" % L.STATE_BYTES,
        *S.mm("r2", L.PLUGIN_LOAD + L.PATH_OFF),
        f"bl #{L.LOG_VA:#x}",
        f"bl #{L.SYNC_VA:#x}",
        "add sp, #0x20",
        "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, L.INST_VA, "menu key installer"),
        L.INST_VA, [L.LOG_VA, L.SYNC_VA])


T.build_stub = build_stub
L.build_installer = build_installer


def main() -> None:
    L.main()
    rep = json.load(open(L.REPORT, encoding="utf-8"))
    rep["mode"] = "MENU key toggles the menu; the stock menu captures d-pad"
    rep["trigger"] = {"key": "MENU word0 0x10 (measured)",
                      "open": "rising edge, menu closed",
                      "close": "rising edge again, or leaving playback",
                      "confirm_live": "selection applies as it moves"}
    rep["inactive_keys"] = "Left/Right/SET/AF-AE do nothing in the menu"
    rep["restored"] = {"dispatcher": "0x842DAF82 -> original",
                       "old_ring_filter": "0x841511C8 -> original"}
    open(L.REPORT, "w", encoding="utf-8").write(json.dumps(rep, indent=2))
    print(f"menukey build: {L.OUT} sha={rep['sha256']}")


if __name__ == "__main__":
    main()
