#!/usr/bin/env python3
"""Swallow stock UI actions while our menu is open (new file, rule 13).

Why: 22d1f37d proved the ring-event filter at 0x042D11C8 is the wrong
layer -- that event carries word0/1/word2 only (no word3), and the stock
playback UI still switched photos and popped Wi-Fi.  Static analysis found
no direct caller of the UI's key reader (all indirect), but the camera's
own UI action dispatcher is a single, verified entry:

    0x0445AF82: ldr r0,[r7,#4] ; bl 0x445A828   (r0 = event id, r1 = arg)
    after the call the caller ignores r0 (sets it to 0), so dropping an
    action is safe from the caller's point of view.

This build hooks that call site and:
  * records every action (id, arg, ks word0, ks word3) into a 64-entry
    ring at 0x847E6000 (outside the plugin image, survives a reload);
  * drops the action when the menu is open and a d-pad/SET bit is down,
    or when the one-shot latch from the closing press is set;
  * forwards everything else unchanged (LR restored after the call);
  * if called with r0 >= 0x60 (a stale old drop-hook call from
    0x042D11C8), forwards to the ring writer instead of the dispatcher.

The installer writes state + ring to A:\\G95MENU.BIN on the next load, so
one session tells us the actual id/key mapping even if the drop heuristic
is incomplete.
"""
from __future__ import annotations

import json
import os
import struct
import sys
import zlib

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_addr as A                                              # noqa: E402
import g95_menu_text_lut_drop2_build as D2                        # noqa: E402

D = D2.D          # the drop builder module (constants)
L = D2.L
S = L.S
T = D.T

OUT_DIR = os.path.join(BASE, "archive/experiments/menu_text_lut_swallow")
L.OUT_DIR = OUT_DIR
L.OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
L.REPORT = os.path.join(OUT_DIR, "menu_text_lut_swallow_report.json")

EV_HOOK = L.EVENT_HOOK                     # 0x842DAF82
EV_ORIG_WORD = L.EVENT_ORIG_WORD           # 0xFC51F7FF
EV_DISPATCH = A.program_link_to_runtime(0x0445A828)   # 0x842DA828
EV_TRAMP_OFF = 0xF00
EV_TRAMP_MAX = 0xC0
EV_TRAMP_VA = L.PLUGIN_LOAD + EV_TRAMP_OFF

RING_VA = 0x847E6000                       # free: plugin ends 0x847E56C8
RING_MAGIC = 0x35544341                    # 'ACT5'
RING_ENTRIES = 64
RING_ENTRY = 16
RING_BYTES = 16 + RING_ENTRIES * RING_ENTRY

STATE_BYTES = 0x98
S_EVSITE = 0x90
S_EVINST = 0x94
L.STATE_BYTES = STATE_BYTES
L.S_EVSITE = S_EVSITE
L.S_EVINST = S_EVINST

OLD_DROP_BL = 0xF69AF27F                   # the 2f093629/22d1f37d hook word


def build_event_tramp() -> bytes:
    src = [
        "push {r4-r10, lr}",
        "cmp r0, #0x60",
        "bhs ev_ring",
        # ---- record ----------------------------------------------------
        *S.mm("r4", L.STATE_VA),
        "ldr r5, [r4]",
        *S.mm("r6", L.STATE_MAGIC),
        "cmp r5, r6",
        "bne ev_call",
        *S.mm("r7", RING_VA),
        "ldr r8, [r7, #4]",
        "cmp r8, #%d" % RING_ENTRIES,
        "bhs ev_decide",
        "add r9, r7, #16",
        "mov r6, r8, lsl #4",
        "add r9, r9, r6",
        "str r0, [r9]",
        "str r1, [r9, #4]",
        *S.mm("r10", T.KEY_STATE),
        "ldr r6, [r10]",
        "str r6, [r9, #8]",
        "ldr r6, [r10, #0xc]",
        "str r6, [r9, #12]",
        "adds r8, #1",
        "str r8, [r7, #4]",
        # ---- drop decision ---------------------------------------------
        "ev_decide:",
        "ldr r5, [r4, #%d]" % L.S_FLAGS,
        "tst r5, #1",
        "beq ev_latch",
        *S.mm("r10", T.KEY_STATE),
        "ldr r6, [r10]",
        "tst r6, #0x2f",
        "bne ev_drop",
        "b ev_call",
        "ev_latch:",
        "ldr r5, [r4, #%d]" % D.S_DROP,
        "cbz r5, ev_call",
        "movs r6, #0",
        "str r6, [r4, #%d]" % D.S_DROP,
        "ev_drop:",
        "movs r0, #0",
        "b ev_ret",
        # ---- forward ---------------------------------------------------
        "ev_call:",
        f"bl #{EV_DISPATCH:#x}",
        "b ev_ret",
        "ev_ring:",
        f"bl #{D.DROP_WRITER:#x}",
        "ev_ret:",
        "pop {r4-r10, lr}",
        "bx lr",
    ]
    code = S.assemble(src, EV_TRAMP_VA, "event swallow tramp")
    return S.fix_external_bls(code, EV_TRAMP_VA,
                              [EV_DISPATCH, D.DROP_WRITER])


def build_sync() -> bytes:
    """Base pages + event dispatcher page + state."""
    src = ["push {r4-r7, lr}"]
    for addr, size in ((L.PLUGIN_LOAD, L.PLUGIN_SIZE),
                       (L.KEYSCAN_SITE & ~0x3F, 0x80),
                       (L.FUNNEL_SITE & ~0x3F, 0x80),
                       (EV_HOOK & ~0x3F, 0x80),
                       (L.LIVE_HOOK & ~0x3F, 0x80),
                       (L.STILL_HOOK & ~0x3F, 0x80),
                       (L.UI_HOOK & ~0x3F, 0x80),
                       (L.STATE_VA, L.STATE_BYTES)):
        src += [*S.mm("r0", addr), *S.mm("r1", size),
                *S.mm("r12", T.DCACHE_CLEAN), "blx r12"]
    src += [*S.mm("r12", L.HELPER_VA), "blx r12", "pop {r4-r7, pc}"]
    return S.assemble(src, L.SYNC_VA, "menu text lut swallow sync")


def build_installer(new_key_bl: int, new_funnel_bw: int,
                    new_live_bl: int, new_still_bw: int) -> bytes:
    new_ev_bl = struct.unpack(
        "<I", S.assemble([f"bl #{EV_TRAMP_VA:#x}"], EV_HOOK, "ev hook"))[0]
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
        *S.mm("r1", L.EVENT_OLD_WORDS[1]), "cmp r0, r1", "bne rest_ev_done",
        "rest_ev_hit:", *S.mm("r1", L.EVENT_ORIG_WORD), "str r1, [r4]",
        "rest_ev_done:",
        # ---- state init: magic + zero the rest on the first load --------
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
        # ---- key-scan hook (read-only stub) -----------------------------
        *S.mm("r4", L.KEYSCAN_SITE), "ldr r8, [r4]",
        "str r8, [r5, #%d]" % L.S_SITE,
        "movs r7, #0",
        *S.mm("r1", L.KEYSCAN_ORIG), "cmp r8, r1", "bne ks_done",
        *S.mm("r1", new_key_bl), "str r1, [r4]", "orr r7, r7, #1",
        "ks_done:",
        "str r7, [r5, #%d]" % L.S_INSTALL,
        # ---- swap-funnel hook (frozen display half) ----------------------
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
        # ---- live LUT hook ----------------------------------------------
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
        # ---- still LUT hook ----------------------------------------------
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
        # ---- UI action dispatcher hook -----------------------------------
        *S.mm("r9", new_ev_bl),
        *S.mm("r4", EV_HOOK), "ldr r8, [r4]",
        "str r8, [r5, #%d]" % S_EVSITE,
        "movs r10, #0",
        *S.mm("r1", EV_ORIG_WORD), "cmp r8, r1", "beq ev_patch",
        "mov r1, r9", "cmp r8, r1", "bne ev_done",
        "ev_patch:",
        "mov r1, r9", "str r1, [r4]",
        "movs r10, #1",
        "ev_done:",
        "str r10, [r5, #%d]" % S_EVINST,
        # ---- diagnostics + log (state + action ring) ---------------------
        *S.mm("r1", L.EGL_WAIT_CLIENT), "str r1, [r5, #%d]" % L.S_EGLW,
        *S.mm("r5", L.LOWBUF), *S.mm("r6", L.STATE_VA), "mov r7, r5",
        "movw r0, #%d" % (L.STATE_BYTES // 4),
        "copy_state:",
        "ldr r1, [r6], #4", "str r1, [r7], #4",
        "subs r0, #1", "bne copy_state",
        *S.mm("r7", L.LOWBUF + L.STATE_BYTES), *S.mm("r6", RING_VA),
        "movw r0, #%d" % (RING_BYTES // 4),
        "copy_ring:",
        "ldr r1, [r6], #4", "str r1, [r7], #4",
        "subs r0, #1", "bne copy_ring",
        # reset the ring after the copy; magic always valid from now on
        *S.mm("r6", RING_VA), "movs r0, #0", "str r0, [r6, #4]",
        *S.mm("r0", RING_MAGIC), "str r0, [r6]",
        "mov r0, r5", "movw r1, #%d" % (L.STATE_BYTES + RING_BYTES),
        *S.mm("r2", L.PLUGIN_LOAD + L.PATH_OFF),
        f"bl #{L.LOG_VA:#x}",
        f"bl #{L.SYNC_VA:#x}",
        "add sp, #0x20",
        "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, L.INST_VA, "menu text lut swallow installer"),
        L.INST_VA, [L.LOG_VA, L.SYNC_VA])


L.build_installer = build_installer
L.build_sync = build_sync


def main() -> None:
    L.main()
    blob = bytearray(open(L.OUT, "rb").read())
    tramp = build_event_tramp()
    assert len(tramp) <= EV_TRAMP_MAX, (len(tramp), EV_TRAMP_MAX)
    blob[EV_TRAMP_OFF:EV_TRAMP_OFF + len(tramp)] = tramp
    struct.pack_into("<I", blob, 0x14, 0)
    crc = S.crc32_bitwise(bytes(blob))
    assert crc == (zlib.crc32(bytes(blob)) & 0xFFFFFFFF)
    struct.pack_into("<I", blob, 0x14, crc)
    open(L.OUT, "wb").write(bytes(blob))

    rep = json.load(open(L.REPORT, encoding="utf-8"))
    rep["sha256"] = __import__("hashlib").sha256(bytes(blob)).hexdigest()
    rep["mode"] = "UI action swallow + action recorder"
    rep["event_hook"] = {
        "site": hex(EV_HOOK), "orig_word": hex(EV_ORIG_WORD),
        "orig_instr": "bl 0x445a828", "dispatch": hex(EV_DISPATCH),
        "tramp": hex(EV_TRAMP_VA), "tramp_len": len(tramp),
        "drop": "menu open (flags bit0) and ks word0 & 0x2F, or S_DROP latch",
        "ring": {"va": hex(RING_VA), "magic": hex(RING_MAGIC),
                 "entries": RING_ENTRIES, "entry_bytes": RING_ENTRY,
                 "fields": ["id", "arg", "ks_word0", "ks_word3"]},
        "stale_ring_hook": "r0 >= 0x60 is forwarded to the ring writer",
    }
    rep["state_bytes"] = L.STATE_BYTES
    rep.setdefault("state_fields_appended", {}).update(
        {"0x88": "S_DROP", "0x8C": "S_DINST",
         "0x90": "S_EVSITE", "0x94": "S_EVINST"})
    open(L.REPORT, "w", encoding="utf-8").write(json.dumps(rep, indent=2))
    print(f"swallow build: {L.OUT} sha={rep['sha256']} "
          f"tramp={len(tramp)}B")


if __name__ == "__main__":
    main()
