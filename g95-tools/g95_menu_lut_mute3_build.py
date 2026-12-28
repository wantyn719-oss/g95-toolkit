#!/usr/bin/env python3
"""G95 playback text menu + LUT + MUTEKEY=2 + instant framebuffer redraw/erase + power-off safety.

New file (AGENTS rule 13: never overwrite verified builders/snapshots).
Base: g95_menu_text_lut_build.py (hardware PASS 92e8ad7a, 2026-12-13) +
      g95_menu_lut_mute2_build.py (hardware verified 2026-12-14: MUTEKEY=2 at
      0x04270C3E cleanly swallowed d-pad so Right/Left never leaked to playback).

Why mute3 fixes all three issues seen on 8d7e3d53 hardware test:
  1. Up/Down lag: once MUTEKEY=2 hid d-pad from playback UI, playback UI stopped
     calling swap (0x848DE420), so the screen only redrew seconds later.
     -> Fix: call redraw_now() directly on Open/Up/Down (draws to bufA/bufB +
        DCACHE_CLEAN on the box region -> instant <2 ms visual update).
  2. Left needed 2 presses to disappear: 1st Left closed S_FLAGS bit0 cleanly,
     but left the painted box frozen in the framebuffer until a 2nd Left leaked
     to playback UI and forced a swap.
     -> Fix: call erase_now() directly on Close (writes 0x00000000 transparent
        RGBA to the 512x288 box on bufA/bufB + DCACHE_CLEAN -> vanishes
        instantly on the 1st Left / AF-AE / MENU / Playback press).
  3. Power switch OFF while menu open stuck on screen: swap suppression stayed
     active across power-switch change.
     -> Fix: snapshot [ks+0x30] (hardware switch word) on open; if [ks+0x30]
        changes while menu is open (e.g. power switch OFF or mode dial),
        immediately close menu, erase_now(), and release swap.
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
import g95_menu_text_build as T                                   # noqa: E402
import g95_menu_text_lut_build as L                               # noqa: E402

MUTE2_LINK = 0x04270C3E
MUTE2_TARGET_LINK = 0x0426FCE4
MUTE2_SITE = A.program_link_to_runtime(MUTE2_LINK)
MUTE2_TARGET = A.program_link_to_runtime(MUTE2_TARGET_LINK)
MUTE2_ORIG = 0xF851F7FF            # bl 0x0426FCE4
MUTE2_MASK = 0x0F                  # Left(1)|Right(2)|Up(4)|Down(8)

# Place mute3 stub + redraw_now + erase_now in free plugin space 0x1000..0x1800
MUTE3_STUB_OFF = 0x1000
MUTE3_STUB_MAX = 0x280
REDRAW_OFF = 0x1280
REDRAW_MAX = 0x140
ERASE_OFF = 0x13C0
ERASE_MAX = 0x140

MUTE3_STUB_VA = L.PLUGIN_LOAD + MUTE3_STUB_OFF
REDRAW_VA = L.PLUGIN_LOAD + REDRAW_OFF
ERASE_VA = L.PLUGIN_LOAD + ERASE_OFF

BOX_BYTE_OFF = T.BOX_Y * T.PANEL_STRIDE
BOX_BYTE_LEN = T.BOX_H * T.PANEL_STRIDE

OUT_DIR = os.path.join(BASE, "archive/experiments/menu_lut_mute3")
L.OUT_DIR = OUT_DIR
L.OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
L.REPORT = os.path.join(OUT_DIR, "menu_lut_mute3_report.json")
L.L.NOVALUTS = os.path.join(BASE, "third_party/repos/nova_dl/extracted/NOVALUTS.BIN")

# Point key hook at 0x04270C3E -> MUTE3_STUB_VA
T.KEYSCAN_SITE = MUTE2_SITE
T.KEYSCAN_ORIG = MUTE2_ORIG
T.KEYSCAN_TARGET = MUTE2_TARGET
L.KEYSCAN_SITE = MUTE2_SITE
L.KEYSCAN_ORIG = MUTE2_ORIG
L.STUB_VA = MUTE3_STUB_VA


def _validate_surface_asm(fail_label: str) -> list[str]:
    """Load surface record S into r7, stride into r9, bufA into r10, bufB into r11."""
    return [
        *L.S.mm("r7", T.SCREEN_CTX),
        "ldr r7, [r7, #0x2c]",
        *L.S.mm("r0", 0x04000000), "cmp r7, r0", f"blo {fail_label}",
        *L.S.mm("r0", 0x08000000), "cmp r7, r0", f"bhs {fail_label}",
        "tst r7, #3", f"bne {fail_label}",
        "ldrh r0, [r7, #0x08]", *L.S.mm("r1", T.PANEL_W), "cmp r0, r1", f"bne {fail_label}",
        "ldrh r0, [r7, #0x0a]", *L.S.mm("r1", T.PANEL_H), "cmp r0, r1", f"bne {fail_label}",
        "ldrh r9, [r7, #0x0c]", *L.S.mm("r1", T.PANEL_STRIDE), "cmp r9, r1", f"bne {fail_label}",
        "ldr r10, [r7, #0x10]",
        "cmp r10, #0", f"beq {fail_label}",
        "tst r10, #3", f"bne {fail_label}",
        "ldr r11, [r7, #0x14]",
        "cmp r11, #0", f"beq {fail_label}",
        "tst r11, #3", f"bne {fail_label}",
    ]


def build_redraw_now() -> bytes:
    """Immediately draw menu to bufA & bufB and clean D-cache for the box span."""
    src = [
        "push {r0-r11, lr}",
        *_validate_surface_asm("rd_done"),
        *L.S.mm("r6", L.STATE_VA),
        "str r11, [r6, #%d]" % L.S_BUFB,
        # Draw bufA + DCACHE_CLEAN
        "mov r0, r10",
        "mov r1, r9",
        "ldr r2, [r6, #%d]" % L.S_SEL,
        f"bl #{L.DRAW_VA:#x}",
        *L.S.mm("r0", BOX_BYTE_OFF),
        "add r0, r10, r0",
        *L.S.mm("r1", BOX_BYTE_LEN),
        *L.S.mm("r12", T.DCACHE_CLEAN),
        "blx r12",
        # Draw bufB + DCACHE_CLEAN
        "mov r0, r11",
        "mov r1, r9",
        "ldr r2, [r6, #%d]" % L.S_SEL,
        f"bl #{L.DRAW_VA:#x}",
        *L.S.mm("r0", BOX_BYTE_OFF),
        "add r0, r11, r0",
        *L.S.mm("r1", BOX_BYTE_LEN),
        *L.S.mm("r12", T.DCACHE_CLEAN),
        "blx r12",
        # Bump draw counter
        "ldr r0, [r6, #%d]" % L.S_DRAWS,
        "adds r0, #1",
        "str r0, [r6, #%d]" % L.S_DRAWS,
        "rd_done:",
        "pop {r0-r11, pc}",
    ]
    return L.S.fix_external_bls(
        L.S.assemble(src, REDRAW_VA, "redraw_now"),
        REDRAW_VA, [L.DRAW_VA, L.DRAW_VA])


def build_erase_now() -> bytes:
    """Immediately clear the 512x288 menu box to 0x00000000 (transparent) on bufA & bufB."""
    def clear_one(buf_reg: str, tag: str) -> list[str]:
        return [
            *L.S.mm("r0", BOX_BYTE_OFF + T.BOX_X * 4),
            f"add r5, {buf_reg}, r0",
            "movs r4, #0",
            *L.S.mm("r7", T.BOX_H),
            f"er_row_{tag}:",
            *L.S.mm("r6", T.BOX_W),
            "mov r0, r5",
            f"er_col_{tag}:",
            "str r4, [r0], #4",
            "subs r6, #1",
            f"bne er_col_{tag}",
            "add r5, r5, r9",
            "subs r7, #1",
            f"bne er_row_{tag}",
            *L.S.mm("r0", BOX_BYTE_OFF),
            f"add r0, {buf_reg}, r0",
            *L.S.mm("r1", BOX_BYTE_LEN),
            *L.S.mm("r12", T.DCACHE_CLEAN),
            "blx r12",
        ]

    src = [
        "push {r0-r11, lr}",
        *_validate_surface_asm("er_done"),
        *clear_one("r10", "a"),
        *clear_one("r11", "b"),
        "er_done:",
        "pop {r0-r11, pc}",
    ]
    return L.S.assemble(src, ERASE_VA, "erase_now")


def build_mute3_stub() -> bytes:
    """Upstream MUTEKEY=2 hook + instant redraw/erase + power-switch safety."""
    src = [
        "push {r0-r6, lr}",                  # 32 B -> SP 8-byte aligned
        f"bl #{MUTE2_TARGET:#x}",            # original 0x0426FCE4 FIRST
        *L.S.mm("r3", L.STATE_VA),
        "ldr r0, [r3, #%d]" % L.S_HITS,
        "adds r0, #1",
        "str r0, [r3, #%d]" % L.S_HITS,
        "ldr r12, [r3]",
        "str r12, [r3, #%d]" % L.S_SEEN,
        *L.S.mm("r0", L.STATE_MAGIC),
        "cmp r12, r0",
        "bne ks_done",
        "ldr r0, [r3, #%d]" % L.S_SCANS,
        "adds r0, #1",
        "str r0, [r3, #%d]" % L.S_SCANS,
        # ---- snapshot raw bank 0 held (word0) and released (word3) ------
        *L.S.mm("r4", T.KEY_STATE),
        "ldr r0, [r4]",                      # raw bank 0 held
        "ldr r6, [r3, #%d]" % L.S_PREV_AF,
        "str r0, [r3, #%d]" % L.S_PREV_AF,
        "ldr r2, [r4, #0xc]",                # bank 0 released (Playback 0x20)
        "ldr r5, [r3, #%d]" % L.S_PREV_PLAY,
        "str r2, [r3, #%d]" % L.S_PREV_PLAY,
        "str r2, [r3, #%d]" % L.S_W3,
        # ---- Playback toggle / exit -------------------------------------
        "tst r2, #0x20",
        "beq play_done",
        "tst r5, #0x20",
        "bne play_done",
        "ldr r1, [r3, #%d]" % L.S_FLAGS,
        "eor r1, r1, #2",
        "str r1, [r3, #%d]" % L.S_FLAGS,
        "tst r1, #2",
        "bne play_done",
        "tst r1, #1",
        "beq play_done",
        "bic r1, r1, #1",
        "orr r1, r1, #4",
        "str r1, [r3, #%d]" % L.S_FLAGS,
        "ldr r5, [r3, #%d]" % L.S_CLOSE,
        "adds r5, #1",
        "str r5, [r3, #%d]" % L.S_CLOSE,
        *L.S.mm("r5", L.GUARD_VA),
        "movs r2, #0",
        "str r2, [r5]",
        f"bl #{ERASE_VA:#x}",
        "play_done:",
        # ---- power-switch / mode-dial safety while menu is open ---------
        "ldr r1, [r3, #%d]" % L.S_FLAGS,
        "tst r1, #1",
        "beq not_open_sw",
        "ldr r2, [r4, #0x30]",               # hardware switch word
        "ldr r5, [r3, #%d]" % L.S_LASTDIAL,
        "cmp r2, r5",
        "beq not_open_sw",
        # Switch changed (e.g. power OFF or mode dial) -> immediate close+erase
        "bic r1, r1, #5",                    # clear open + wait_release
        "str r1, [r3, #%d]" % L.S_FLAGS,
        "ldr r2, [r3, #%d]" % L.S_CLOSE,
        "adds r2, #1",
        "str r2, [r3, #%d]" % L.S_CLOSE,
        *L.S.mm("r5", L.GUARD_VA),
        "movs r2, #0",
        "str r2, [r5]",
        f"bl #{ERASE_VA:#x}",
        "b ks_done",
        "not_open_sw:",
        # ---- menu state machine (r5 = rising edges raw & ~prev) ---------
        "bic r5, r0, r6",
        "ldr r1, [r3, #%d]" % L.S_FLAGS,
        "tst r1, #1",
        "bne menu_open",
        # closed: AF/AE rising edge in playback opens + immediate redraw
        "tst r5, #0x400",
        "beq check_mute",
        "tst r1, #2",
        "beq check_mute",
        "orr r1, r1, #1",
        "str r1, [r3, #%d]" % L.S_FLAGS,
        "ldr r2, [r4, #0x30]",
        "str r2, [r3, #%d]" % L.S_LASTDIAL,  # snapshot hardware switches
        "ldr r2, [r3, #%d]" % L.S_OPEN,
        "adds r2, #1",
        "str r2, [r3, #%d]" % L.S_OPEN,
        f"bl #{REDRAW_VA:#x}",
        "b check_mute",
        # open: Up(4), Down(8) -> instant redraw; Left(1)|AF-AE(0x400)|MENU(0x10) -> instant erase+close
        "menu_open:",
        "tst r5, #0x4",
        "beq dpad_down",
        "ldr r2, [r3, #%d]" % L.S_SEL,
        "subs r2, #1",
        "bge up_ok",
        "movs r2, #2",
        "up_ok:",
        "str r2, [r3, #%d]" % L.S_SEL,
        "b sel_step",
        "dpad_down:",
        "tst r5, #0x8",
        "beq dpad_close",
        "ldr r2, [r3, #%d]" % L.S_SEL,
        "adds r2, #1",
        "cmp r2, #3",
        "blo down_ok",
        "movs r2, #0",
        "down_ok:",
        "str r2, [r3, #%d]" % L.S_SEL,
        "sel_step:",
        "ldr r2, [r3, #%d]" % L.S_DPOS,
        "adds r2, #1",
        "str r2, [r3, #%d]" % L.S_DPOS,
        f"bl #{REDRAW_VA:#x}",
        "b check_mute",
        "dpad_close:",
        *L.S.mm("r2", 0x411),                # Left(0x1) | MENU(0x10) | AF/AE(0x400)
        "tst r5, r2",
        "beq check_mute",
        "bic r1, r1, #1",
        "orr r1, r1, #4",                    # wait_release
        "str r1, [r3, #%d]" % L.S_FLAGS,
        "ldr r2, [r3, #%d]" % L.S_CLOSE,
        "adds r2, #1",
        "str r2, [r3, #%d]" % L.S_CLOSE,
        "ldr r2, [r3, #%d]" % L.S_DNEG,
        "adds r2, #1",
        "str r2, [r3, #%d]" % L.S_DNEG,
        *L.S.mm("r5", L.GUARD_VA),
        "movs r2, #0",
        "str r2, [r5]",
        f"bl #{ERASE_VA:#x}",
        # ---- MUTEKEY=2: IRQ-locked clear of d-pad 0x0F in ks[0..3] -------
        "check_mute:",
        "ldr r1, [r3, #%d]" % L.S_FLAGS,
        "tst r1, #5",
        "beq ks_done",
        "tst r1, #1",
        "bne do_mute",
        "tst r0, #%d" % MUTE2_MASK,
        "bne do_mute",
        "bic r1, r1, #4",
        "str r1, [r3, #%d]" % L.S_FLAGS,
        "b ks_done",
        "do_mute:",
        "mrs r5, cpsr",
        "cpsid i",
        "movs r1, #4",
        "mute_loop:",
        "ldr r2, [r4]",
        "bic r2, r2, #%d" % MUTE2_MASK,
        "str r2, [r4], #4",
        "subs r1, #1",
        "bne mute_loop",
        "msr cpsr_c, r5",
        "ldr r2, [r3, #%d]" % L.S_HOLD,
        "adds r2, #1",
        "str r2, [r3, #%d]" % L.S_HOLD,
        "ks_done:",
        "pop {r0-r6, pc}",
    ]
    return L.S.fix_external_bls(
        L.S.assemble(src, MUTE3_STUB_VA, "menu lut mute3 stub"),
        MUTE3_STUB_VA,
        [MUTE2_TARGET, ERASE_VA, ERASE_VA, REDRAW_VA, REDRAW_VA, ERASE_VA])


def main() -> None:
    L.main()
    blob = bytearray(open(L.OUT, "rb").read())
    stub_code = build_mute3_stub()
    rd_code = build_redraw_now()
    er_code = build_erase_now()
    assert len(stub_code) <= MUTE3_STUB_MAX, len(stub_code)
    assert len(rd_code) <= REDRAW_MAX, len(rd_code)
    assert len(er_code) <= ERASE_MAX, len(er_code)
    blob[MUTE3_STUB_OFF:MUTE3_STUB_OFF + len(stub_code)] = stub_code
    blob[REDRAW_OFF:REDRAW_OFF + len(rd_code)] = rd_code
    blob[ERASE_OFF:ERASE_OFF + len(er_code)] = er_code
    # Recompute G95P header CRC32 (offset 0x14, over whole file with 0x14..0x18 zeroed)
    blob[0x14:0x18] = b"\x00\x00\x00\x00"
    crc = zlib.crc32(blob) & 0xFFFFFFFF
    struct.pack_into("<I", blob, 0x14, crc)
    with open(L.OUT, "wb") as f:
        f.write(blob)
    sha = hashlib.sha256(blob).hexdigest()
    rep = json.loads(open(L.REPORT, "r", encoding="utf-8").read())
    rep["sha256"] = sha
    rep["mute3"] = {
        "stub": {"va": hex(MUTE3_STUB_VA), "len": len(stub_code), "max": MUTE3_STUB_MAX},
        "redraw_now": {"va": hex(REDRAW_VA), "len": len(rd_code), "max": REDRAW_MAX},
        "erase_now": {"va": hex(ERASE_VA), "len": len(er_code), "max": ERASE_MAX},
    }
    with open(L.REPORT, "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=2)
    print(f"FINAL mute3: {L.OUT} sha256={sha} stub={len(stub_code)}B redraw={len(rd_code)}B erase={len(er_code)}B")


if __name__ == "__main__":
    main()
