#!/usr/bin/env python3
"""Key-consumption layer on top of the d-pad build (new file, rule 13).

Base: g95_menu_text_lut_dpad_build.py (43a7ef68, hardware run 2026-12-14:
Up/Down move the selection, but the stock playback UI reacts to the same
keys -- Left pops the Wi-Fi send prompt, Up/Down stall for seconds).

Root cause (measured, see research/map/g95-key-bits.md 2026-12-12):
the key-event consumer 0x042D114E copies the 0x54 B key state and, at
0x042D11C8, calls the shared-event ring writer 0x04332762 with
r1 = word1 | (word0 << 16).  Downstream the stock UI sees the same keys.

Fix (prior-art: prior-art-g85-nova.md 2.7 -- consume at the UI/event layer,
never touch ks): hook that call site and clear word0/1 bits 0x2F
(left/right/up/down/SET) before the writer runs, but only while our menu
is open or on the press that closes it (one-shot latch).  ks is untouched.

Everything else (display half, LUT layer, installer, tables) comes from
the verified base; the audit asserts the untouched spans byte-identical.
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
import g95_menu_text_lut_dpad_build as D                          # noqa: E402

L = D.L
T = D.T
S = L.S

OUT_DIR = os.path.join(BASE, "archive/experiments/menu_text_lut_drop")
L.OUT_DIR = OUT_DIR
L.OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
L.REPORT = os.path.join(OUT_DIR, "menu_text_lut_drop_report.json")

# ---- key-event consumer -> ring writer call site --------------------
DROP_SITE = A.program_link_to_runtime(0x042D11C8)      # 0x841511C8
DROP_ORIG_WORD = 0xFACBF061                            # bl 0x04332762
DROP_WRITER = A.program_link_to_runtime(0x04332762)    # 0x841B2762
DROP_TRAMP_OFF = 0xF00                 # free: LUT_STUB ends at 0xF00
DROP_TRAMP_MAX = 0x40
DROP_TRAMP_VA = L.PLUGIN_LOAD + DROP_TRAMP_OFF

# state: two fields appended (0x88 free after S_UNIT 0x84)
STATE_BYTES = 0x90
S_DROP = 0x88          # one-shot latch: hide the press that closed the menu
S_DINST = 0x8C         # 1 = drop hook installed from the original word
L.STATE_BYTES = STATE_BYTES
L.S_DROP = S_DROP
L.S_DINST = S_DINST


def build_stub() -> bytes:
    """Key half: d-pad navigation + drop latch (base: 43a7ef68 stub)."""
    src = [
        "push {r0-r7, lr}",
        f"bl #{T.KEYSCAN_TARGET:#x}",        # NOVA: original scan first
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
        "ldr r0, [r4]",                      # word0: d-pad/AF-AE/SET
        "ldr r6, [r3, #%d]" % L.S_PREV_AF,
        "str r0, [r3, #%d]" % L.S_PREV_AF,
        "ldr r2, [r4, #0xc]",                # word3: Playback
        "ldr r7, [r3, #%d]" % L.S_PREV_PLAY,
        "str r2, [r3, #%d]" % L.S_PREV_PLAY,
        "str r2, [r3, #%d]" % L.S_W3,
        # ---- drop latch clears when no d-pad/SET key is down -----------
        "tst r0, #0x2f",
        "bne latch_keep",
        "movs r1, #0",
        "str r1, [r3, #%d]" % S_DROP,
        "latch_keep:",
        # ---- Playback rising edge: toggle playback bit, close on leave ---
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
        "b play_done",
        "play_done:",
        # ---- menu closed: AF/AE rising edge in playback opens it ---------
        "ldr r1, [r3, #%d]" % L.S_FLAGS,
        "tst r1, #1",
        "bne menu_open",
        "tst r0, #0x400",
        "beq ks_done",
        "tst r6, #0x400",
        "bne ks_done",
        "tst r1, #2",
        "beq ks_done",
        "orr r1, r1, #1",
        "str r1, [r3, #%d]" % L.S_FLAGS,
        "ldr r0, [r3, #%d]" % L.S_OPEN,
        "adds r0, #1",
        "str r0, [r3, #%d]" % L.S_OPEN,
        "movs r0, #0",
        "str r0, [r3, #%d]" % L.S_SEL,
        "b ks_done",
        # ---- menu open: d-pad navigation --------------------------------
        "menu_open:",
        # Up (0x4): sel = (sel + 2) % 3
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
        # Down (0x8): sel = (sel + 1) % 3
        "dpad_down:",
        "tst r0, #0x8",
        "beq dpad_close",
        "tst r6, #0x8",
        "bne dpad_close",
        "ldr r1, [r3, #%d]" % L.S_SEL,
        "adds r1, #1",
        "cmp r1, #3",
        "blo down_ok",
        "movs r1, #0",
        "down_ok:",
        "str r1, [r3, #%d]" % L.S_SEL,
        "b sel_step",
        "sel_step:",
        "ldr r0, [r3, #%d]" % L.S_DPOS,
        "adds r0, #1",
        "str r0, [r3, #%d]" % L.S_DPOS,
        "b ks_done",
        # SET (0x20) or Left (0x01): close
        "dpad_close:",
        "tst r0, #0x20",
        "beq try_left",
        "tst r6, #0x20",
        "bne ks_done",
        "b do_close",
        "try_left:",
        "tst r0, #0x1",
        "beq ks_done",
        "tst r6, #0x1",
        "bne ks_done",
        "do_close:",
        "ldr r1, [r3, #%d]" % L.S_FLAGS,
        "bic r1, r1, #1",
        "str r1, [r3, #%d]" % L.S_FLAGS,
        "movs r1, #1",                       # hide the closing press too
        "str r1, [r3, #%d]" % S_DROP,
        "ldr r0, [r3, #%d]" % L.S_CLOSE,
        "adds r0, #1",
        "str r0, [r3, #%d]" % L.S_CLOSE,
        "ldr r0, [r3, #%d]" % L.S_DNEG,     # SET/Left close counter
        "adds r0, #1",
        "str r0, [r3, #%d]" % L.S_DNEG,
        *S.mm("r5", L.GUARD_VA),
        "movs r0, #0",
        "str r0, [r5]",
        "ks_done:",
        "pop {r0-r7, lr}",
        "bx lr",
    ]
    return S.fix_external_bls(
        S.assemble(src, L.STUB_VA, "menu text d-pad drop stub"),
        L.STUB_VA, [T.KEYSCAN_TARGET])


def build_drop_tramp() -> bytes:
    """Filter d-pad/SET out of the key event published to the stock UI.

    Entry: the BL at 0x042D11C8 (LR = 0x042D11CC).  r0 = 0x100, r1 =
    word1 | (word0 << 16), r2/r3 as the caller set them.  We clear
    0x002F002F only while the menu is open (flags bit0) or the one-shot
    latch is set, then call the original writer.  ks is never touched.
    """
    src = [
        "push {r4, r5, r6, lr}",
        *S.mm("r4", L.STATE_VA),
        "ldr r5, [r4]",
        *S.mm("r6", L.STATE_MAGIC),
        "cmp r5, r6",
        "bne drop_call",
        "ldr r5, [r4, #%d]" % L.S_FLAGS,
        "tst r5, #1",
        "bne drop_apply",
        "ldr r5, [r4, #%d]" % S_DROP,
        "cbz r5, drop_call",
        "drop_apply:",
        "movs r5, #0x2f",
        "movt r5, #0x2f",
        "bic r1, r1, r5",
        "drop_call:",
        "pop {r4, r5, r6, lr}",
        f"bl #{DROP_WRITER:#x}",
        "bx lr",
    ]
    code = S.assemble(src, DROP_TRAMP_VA, "drop tramp")
    return S.fix_external_bls(code, DROP_TRAMP_VA, [DROP_WRITER])


def build_sync() -> bytes:
    """Cache sync: base pages + the key-event consumer page + state."""
    src = ["push {r4-r7, lr}"]
    for addr, size in ((L.PLUGIN_LOAD, L.PLUGIN_SIZE),
                       (L.KEYSCAN_SITE & ~0x3F, 0x80),
                       (L.FUNNEL_SITE & ~0x3F, 0x80),
                       (L.EVENT_HOOK & ~0x3F, 0x80),
                       (L.LIVE_HOOK & ~0x3F, 0x80),
                       (L.STILL_HOOK & ~0x3F, 0x80),
                       (L.UI_HOOK & ~0x3F, 0x80),
                       (DROP_SITE & ~0x3F, 0x80),
                       (L.STATE_VA, L.STATE_BYTES)):
        src += [*S.mm("r0", addr), *S.mm("r1", size),
                *S.mm("r12", T.DCACHE_CLEAN), "blx r12"]
    src += [*S.mm("r12", L.HELPER_VA), "blx r12", "pop {r4-r7, pc}"]
    return S.assemble(src, L.SYNC_VA, "menu text lut drop sync")


def build_installer(new_key_bl: int, new_funnel_bw: int,
                    new_live_bl: int, new_still_bw: int) -> bytes:
    new_drop_bl = struct.unpack(
        "<I", S.assemble([f"bl #{DROP_TRAMP_VA:#x}"], DROP_SITE,
                         "drop hook"))[0]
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
        # ---- live LUT hook: original is a BL, so the patch is a BL -------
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
        # ---- still LUT hook: original is b.w (tail branch), NEVER a BL ---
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
        # ---- key-event drop hook (UI/event layer, ks untouched) ----------
        *S.mm("r4", DROP_SITE), "ldr r8, [r4]",
        "movs r10, #0",
        *S.mm("r1", DROP_ORIG_WORD), "cmp r8, r1", "beq drop_patch",
        *S.mm("r1", new_drop_bl), "cmp r8, r1", "bne drop_done",
        "drop_patch:",
        *S.mm("r1", new_drop_bl), "str r1, [r4]",
        "movs r10, #1",
        "drop_done:",
        "str r10, [r5, #%d]" % S_DINST,
        # ---- diagnostics + log ------------------------------------------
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
        S.assemble(src, L.INST_VA, "menu text lut drop installer"),
        L.INST_VA, [L.LOG_VA, L.SYNC_VA])


T.build_stub = build_stub
L.build_installer = build_installer
L.build_sync = build_sync


def main() -> None:
    L.main()
    # Add our trampoline to the image L.main wrote, then fix the CRC and
    # the report.  Nothing else is rewritten.
    blob = bytearray(open(L.OUT, "rb").read())
    tramp = build_drop_tramp()
    assert len(tramp) <= DROP_TRAMP_MAX, (len(tramp), DROP_TRAMP_MAX)
    blob[DROP_TRAMP_OFF:DROP_TRAMP_OFF + len(tramp)] = tramp
    struct.pack_into("<I", blob, 0x14, 0)
    crc = S.crc32_bitwise(bytes(blob))
    assert crc == (zlib.crc32(bytes(blob)) & 0xFFFFFFFF)
    struct.pack_into("<I", blob, 0x14, crc)
    open(L.OUT, "wb").write(bytes(blob))

    rep = json.load(open(L.REPORT, encoding="utf-8"))
    rep["sha256"] = __import__("hashlib").sha256(bytes(blob)).hexdigest()
    rep["size"] = len(blob)
    rep["base_snapshot"] = "archive/snapshots/2026-12-14_43a7ef68_menu_text_lut_dpad"
    rep["drop"] = {
        "site": hex(DROP_SITE), "orig_word": hex(DROP_ORIG_WORD),
        "orig_instr": "bl 0x841b2762", "writer": hex(DROP_WRITER),
        "tramp": hex(DROP_TRAMP_VA), "tramp_len": len(tramp),
        "mask": "0x002F002F (word0/1 left/right/up/down/SET)",
        "when": "flags.bit0 (menu open) or S_DROP latch",
        "latch": "set by the key stub on the closing press; cleared on "
                 "the first scan with no 0x2F bits down",
        "ks": "never written",
    }
    rep["state_bytes"] = L.STATE_BYTES
    rep.setdefault("state_fields_appended", {}).update(
        {"0x88": "S_DROP", "0x8C": "S_DINST"})
    rep["sync_pages"] = "base + 0x841511C8 page"
    open(L.REPORT, "w", encoding="utf-8").write(json.dumps(rep, indent=2))
    print(f"drop build: {L.OUT} sha={rep['sha256']} "
          f"size={len(blob)} tramp={len(tramp)}B")


if __name__ == "__main__":
    main()
