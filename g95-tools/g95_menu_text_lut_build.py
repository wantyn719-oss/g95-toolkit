#!/usr/bin/env python3
"""G95 playback text menu + LUT apply layer.

Start point: archive/snapshots/2026-12-13_f1b1c80f_menu_text/ (hardware PASS on
2026-12-13: three text rows, AF/AE moves the highlight, camera responsive,
camera firmware untouched).  That snapshot is frozen; this file is a NEW
builder and does not modify it.  The key half, the display half (funnel
trampoline, swap body, draw, text renderer, font, strings), the debug log and
the ARM cache helper are *imported* from g95_menu_text_build so they are the
same bytes, not a re-implementation:

    T.build_stub()  T.build_tramp()  T.build_swap()  T.build_draw()
    T.build_text()  T.font_map()  T.glyphs()  T.strings()  T.build_log()
    T.build_helper()

Added here (and only here):

  * live LUT commit hook 0x8405C506 (program link 0x041DC506, original `bl`
    0x841DBB78) -> trampoline -> shared stub -> b.w 0x841DBB78;
  * still/JPEG LUT commit hook 0x8405C99E (link 0x041DC99E, original `b.w`
    0x841DBB78, a *tail branch*: the hook word MUST be a branch, never a BL --
    a BL overwrites the caller LR and hung the camera, see
    incident_2026-12-10_still_hook_bl_freeze.json);
  * one shared stub for both paths: first call per unit captures the stock
    section (0xB78 B), LUT OFF restores it byte for byte, a look writes
    unit-untouched / flags / zero / mode=7 / 729 nodes / 8 B signature;
  * per-look flags table (data driven): OFF=0, Velvia 50=7, Acros 100=5 --
    the 2026-12-12 flags=5/7 split was measured with a *fixed* signature, so
    it must be re-verified on hardware after this serial fix (see report);
  * monotonic signature serial: bumped by the installer on every load and by
    the stub whenever the applied table changes; written as
    (serial & 0xFFFFFF) | 0x4C000000 and (serial >> 24) | 0x4C335800.  A
    constant signature freezes the saved JPEG on the first look of a session
    (research/evidence/lut_signature_gx9_finding_2026-12-12.json, prior-art-gx9.md 6.3);
  * installer restores the live/still/UI/event hooks of older plugins BEFORE
    patching (not restoring them caused a half-press freeze,
    incident_2026-12-11_state_ring_unmapped_freeze.json);
  * state/log grows from 0x80 to 0x88 B, appending LUT install status, live and
    still site words, current table pointer, flags, serial, dirty and stock
    bits.  Existing field offsets are unchanged; the log is still
     A:\\G95MENU.BIN.

prior-art:
  * research/map/prior-art-g85-nova.md 5.2/5.4: section
    unit/flags/zero/mode/729/signature, serial ++ on table change, hardware
    reloads only on signature or mode change, flags are not cached.
  * research/map/prior-art-gx9.md 6.3: byte 0..2 = serial[23:0] compared, byte 3
    = 'L' ignored, +4 = 0x5800|serial[31:24], +6 = 0x4c33; per-unit cache;
    constant signature freezes saved JPEG.
  * research/map/g95-lut-two-path-static.md: live BL + still tail branch to
    0x041DBB78; still hook must be b.w; trampolines save/restore LR.
  * research/evidence/lut_signature_gx9_finding_2026-12-12.json: G95 commit 0x041DBA66
    reads sec+0xB70, calls comparator 0x0437F20C; fixed signature bug.
  * research/evidence/acros_flags_finding_2026-12-12.json: per-look flags (Acros 5,
    Velvia 7); still needs re-verification after the serial fix.
  * research/evidence/menu_text_lut_hw_2026-12-12.json: a59342ca (not reproducible) had
    lookptr=0x847E4000 (Velvia) and lut_install=1 -- this build puts the
    Velvia table at exactly 0x847E4000 for traceability.

Deliberately NOT here: 24 looks, scrolling window, d-pad navigation, armed
window, settle window, key consumer that swallows keys, close-time log write.
The task is "3 rows + the selected look really applies".

Layout (plugin load 0x847D0000; f1b1c80f offsets kept for every reused
section, new sections appended after 0xD00):

  0x0020 installer (new)            0x02E0 log (frozen)
  0x03A0 sync (new size)            0x04C0 key stub (frozen)
  0x0600 log path                   0x0620 ARM cache helper (frozen)
  0x0640 swap trampoline (frozen)   0x0680 swap body (frozen)
  0x07A0 draw (frozen)              0x0A20 text (frozen)
  0x0B40 font map + glyphs          0x0C20 row string pointers
  0x0C40 strings
  0x0D00 live LUT trampoline        0x0D40 still LUT trampoline
  0x0D80 shared LUT stub
  0x3FF0 per-look flags table (16 B)
  0x14000 Velvia 50 table (0xB64) -> 0x847E4000, exactly the lookptr the
         2026-12-12 hardware log (a59342ca) reported
  0x14B64 Acros 100 table (0xB64)
  0x156C8 end of image

Stock buffers: 0x847E8000 + unit*0xB78 (unit 0 live / 1 still), inside the
128 KiB plugin window but outside the image, same address the previous
menu_draw build used.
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
import g95_lut_select as L                                        # noqa: E402
import g95_lut_selector_build as S                                # noqa: E402
import g95_menu_text_build as T                                   # noqa: E402

OUT_DIR = os.environ.get("G95_MENU_TEXT_LUT_OUTDIR",
                         os.path.join(BASE, "archive/experiments/menu_text_lut"))
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "menu_text_lut_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT
HDR = 0x20

# ---- frozen sections (offsets and limits from f1b1c80f) ----------------
INST_OFF = T.INST_OFF              # 0x020
INST_MAX = T.INST_MAX              # 0x2C0
LOG_OFF = T.LOG_OFF                # 0x2E0
LOG_MAX = T.LOG_MAX                # 0xC0
SYNC_OFF = T.SYNC_OFF              # 0x3A0
SYNC_MAX = T.SYNC_MAX              # 0x120
STUB_OFF = T.STUB_OFF              # 0x4C0
STUB_MAX = T.STUB_MAX              # 0x140
PATH_OFF = T.PATH_OFF              # 0x600
HELPER_OFF = T.HELPER_OFF          # 0x620
HELPER_MAX = T.HELPER_MAX          # 0x20
TRAMP_OFF = T.TRAMP_OFF            # 0x640
TRAMP_MAX = T.TRAMP_MAX            # 0x40
SWAP_OFF = T.SWAP_OFF              # 0x680
SWAP_MAX = T.SWAP_MAX              # 0x120
DRAW_OFF = T.DRAW_OFF              # 0x7A0
DRAW_MAX = T.DRAW_MAX              # 0x280
TEXT_OFF = T.TEXT_OFF              # 0xA20
TEXT_MAX = T.TEXT_MAX              # 0x120
FONT_OFF = T.FONT_OFF              # 0xB40
POINT_OFF = T.POINT_OFF            # 0xC20
STR_OFF = T.STR_OFF                # 0xC40
FROZEN_END = T.PLUGIN_SIZE         # 0xD00

# ---- new LUT sections ---------------------------------------------------
LIVE_TRAMP_OFF = 0xD00
LIVE_TRAMP_MAX = 0x40
STILL_TRAMP_OFF = 0xD40
STILL_TRAMP_MAX = 0x40
LUT_STUB_OFF = 0xD80
LUT_STUB_MAX = 0x180
FLAGS_OFF = 0x3FF0
FLAGS_MAX = 0x10
TABLE_OFF = 0x14000
TABLE_BYTES = 2916
TABLE_COUNT = 2
PLUGIN_SIZE = TABLE_OFF + TABLE_COUNT * TABLE_BYTES          # 0x156C8

INST_VA = PLUGIN_LOAD + INST_OFF
LOG_VA = PLUGIN_LOAD + LOG_OFF
SYNC_VA = PLUGIN_LOAD + SYNC_OFF
STUB_VA = PLUGIN_LOAD + STUB_OFF
HELPER_VA = PLUGIN_LOAD + HELPER_OFF
TRAMP_VA = PLUGIN_LOAD + TRAMP_OFF
SWAP_VA = PLUGIN_LOAD + SWAP_OFF
DRAW_VA = PLUGIN_LOAD + DRAW_OFF
TEXT_VA = PLUGIN_LOAD + TEXT_OFF
LIVE_TRAMP_VA = PLUGIN_LOAD + LIVE_TRAMP_OFF
STILL_TRAMP_VA = PLUGIN_LOAD + STILL_TRAMP_OFF
LUT_STUB_VA = PLUGIN_LOAD + LUT_STUB_OFF
FLAGS_VA = PLUGIN_LOAD + FLAGS_OFF
TABLE_VA = PLUGIN_LOAD + TABLE_OFF
STOCK_BUF = PLUGIN_LOAD + 0x18000                            # 0x847E8000
SECTION_BYTES = 0xB78
SECTION_WORDS = SECTION_BYTES // 4                           # 0x2DE

# ---- LUT hook sites (program, Thumb) -----------------------------------
LIVE_HOOK = T.LIVE_HOOK                     # 0x8405C506
LIVE_ORIG_WORD = T.LIVE_ORIG_WORD           # bl 0x841DBB78
LIVE_STALE_WORD = T.LIVE_STALE_WORD         # bl 0x847C0F00 (old 24-look)
STILL_HOOK = T.STILL_HOOK                   # 0x8405C99E
STILL_ORIG_WORD = T.STILL_ORIG_WORD         # b.w 0x841DBB78 (tail branch)
STILL_STALE_WORD = T.STILL_STALE_WORD       # b.w 0x847C0F40 (old 24-look)
UI_HOOK = T.UI_HOOK
UI_ORIG_WORD = T.UI_ORIG_WORD
UI_STALE_WORDS = T.UI_STALE_WORDS
EVENT_HOOK = T.EVENT_HOOK
EVENT_ORIG_WORD = T.EVENT_ORIG_WORD
EVENT_OLD_WORDS = T.EVENT_OLD_WORDS
LUT_ORIG_RT = A.program_link_to_runtime(0x041DBB78)          # 0x8405BB78

KEYSCAN_SITE = T.KEYSCAN_SITE
KEYSCAN_ORIG = T.KEYSCAN_ORIG
FUNNEL_SITE = T.FUNNEL_SITE
FUNNEL_ORIG = T.FUNNEL_ORIG
GUARD_VA = T.GUARD_VA
LOWBUF = T.LOWBUF
EGL_WAIT_CLIENT = T.EGL_WAIT_CLIENT
PATH_ACT = T.PATH_ACT

STATE_VA = T.STATE_VA
STATE_MAGIC = T.STATE_MAGIC
STATE_BYTES = 0x88
# frozen fields 0x00..0x5C keep their meaning (see g95_menu_text_build.py)
S_MAGIC = T.S_MAGIC
S_OPEN = T.S_OPEN
S_CLOSE = T.S_CLOSE
S_SEL = T.S_SEL
S_DPOS = T.S_DPOS
S_DNEG = T.S_DNEG
S_HOLD = T.S_HOLD
S_FLAGS = T.S_FLAGS
S_W3 = T.S_W3
S_SCANS = T.S_SCANS
S_LASTDIAL = T.S_LASTDIAL
S_SITE = T.S_SITE
S_INSTALL = T.S_INSTALL
S_HITS = T.S_HITS
S_SEEN = T.S_SEEN
S_PREV_AF = T.S_PREV_AF
S_PREV_PLAY = T.S_PREV_PLAY
S_DRAWS = T.S_DRAWS
S_S = T.S_S
S_FRONT = T.S_FRONT
S_FSITE = T.S_FSITE
S_FINST = T.S_FINST
S_EGLW = T.S_EGLW
S_BUFB = T.S_BUFB
# appended LUT fields
S_LUTSITE = 0x60        # live site word read before patching
S_LUTINST = 0x64        # 1 = live hook installed from the original word
S_STILLSITE = 0x68      # still site word read before patching
S_STILLINST = 0x6C      # 1 = still hook installed from the original word
S_LASTPTR = 0x70        # table pointer of the look last applied (0 = OFF)
S_LOOKFLAGS = 0x74      # flags of the look last applied
S_SERIAL = 0x78         # monotonic LUT signature serial
S_DIRTY = 0x7C          # bit per unit: a look is written in that section
S_STOCKED = 0x80        # bit0 unit0 stock captured, bit1 unit1
S_UNIT = 0x84           # unit word seen on the last stub call

# labels must be exactly the frozen menu rows (sel 0..2)
LABELS = T.LABELS
assert LABELS == ("LUT OFF", "VELVIA 50", "ACROS"), LABELS

# Per-look data.  Table index into NOVALUTS.BIN and the flags are data, not
# hard-coded stub constants: flags 7 = full Y+Cb+Cr, 5 = chroma only.
LOOKS = [
    {"name": "Velvia 50", "label": "VELVIA 50", "sel": 1, "index": 122,
     "flags": 7,
     "table_crc": 0xB9886F33,
     "table_sha256":
     "4872ef9fb408d714dd25bbf53c3983eef967d29e3f04051cce015da9bd70ee2c"},
    {"name": "Acros 100", "label": "ACROS", "sel": 2, "index": 289,
     "flags": 5,
     "table_crc": 0xC1F8C1CC,
     "table_sha256":
     "8060d4b424f7c779917ed9820a69e35999dd7b3aa2f37c6639c1f24b72bc7f92"},
]
assert len(LOOKS) == TABLE_COUNT and len(LOOKS) + 1 == T.ROWS
assert TABLE_VA == 0x847E4000, hex(TABLE_VA)   # == a59342ca lookptr
assert [lk["label"] for lk in LOOKS] == list(LABELS[1:])


def flags_table() -> bytes:
    """sel -> flags: OFF=0, then one entry per look (data driven)."""
    out = bytearray(FLAGS_MAX)
    for lk in LOOKS:
        out[lk["sel"]] = lk["flags"]
    assert out[0] == 0
    return bytes(out)


def load_tables() -> list[bytes]:
    recs = L.load_pack(L.NOVALUTS)
    tables = []
    for lk in LOOKS:
        if not 0 <= lk["index"] < len(recs):
            raise SystemExit(f"look {lk['name']}: index out of range")
        packed = L.pack_logical(recs[lk["index"]][2])
        assert len(packed) == TABLE_BYTES, (lk["name"], len(packed))
        crc = zlib.crc32(packed) & 0xFFFFFFFF
        sha = hashlib.sha256(packed).hexdigest()
        assert crc == lk["table_crc"], (lk["name"], hex(crc))
        assert sha == lk["table_sha256"], (lk["name"], sha)
        tables.append(packed)
    return tables


def build_live_tramp() -> bytes:
    """Entered by BL from 0x8405C506; r0 = active LUT section."""
    src = [
        "push {r0-r3, lr}",
        *S.mm("r12", LUT_STUB_VA + 1),
        "blx r12",
        "pop {r0-r3, lr}",
        f"b.w #{LUT_ORIG_RT:#x}",
    ]
    return S.assemble(src, LIVE_TRAMP_VA, "live LUT tramp")


def build_still_tramp() -> bytes:
    """Entered by b.w (tail branch) from 0x8405C99E; LR is the caller.

    Saves/restores LR: the harness must return to the *caller of* the function
    that tail-branched, never to the site+4.
    """
    src = [
        "push {r0-r3, lr}",
        *S.mm("r12", LUT_STUB_VA + 1),
        "blx r12",
        "pop {r0-r3, lr}",
        f"b.w #{LUT_ORIG_RT:#x}",
    ]
    return S.assemble(src, STILL_TRAMP_VA, "still LUT tramp")


def build_lut_stub() -> bytes:
    """Shared live/still stub.  r0 = active LUT section (image + 0x14E4).

    section: +0x00 unit (never written), +0x04 flags, +0x06 zero,
    +0x08 mode=7, +0x0C.. 729 nodes, +0xB70 8 B signature.  Nothing at
    +0xB78 or beyond is touched (builder-owned, lut3d.c:4-16).
    """
    src = [
        "push {r0-r7, lr}",
        "mov r4, r0",                      # section
        *S.mm("r5", STATE_VA),
        # ---- unit: 0 live, 1 still; anything else is treated as 0 -------
        "ldr r0, [r4]",
        "cmp r0, #1",
        "beq lut_unit_ok",
        "movs r0, #0",
        "lut_unit_ok:",
        "str r0, [r5, #%d]" % S_UNIT,
        # ---- capture the stock section once per unit --------------------
        "movs r1, #1",
        "lsls r1, r1, r0",
        "ldr r2, [r5, #%d]" % S_STOCKED,
        "tst r2, r1",
        "bne lut_have_stock",
        "movw r3, #%d" % SECTION_BYTES,
        "mul r0, r3",                      # unit * 0xB78
        *S.mm("r1", STOCK_BUF),
        "add r1, r1, r0",
        "mov r0, r4",
        "movw r2, #%d" % SECTION_WORDS,
        "lut_save:",
        "ldr r3, [r0], #4",
        "str r3, [r1], #4",
        "subs r2, #1",
        "bne lut_save",
        "ldr r0, [r5, #%d]" % S_UNIT,
        "movs r1, #1",
        "lsls r1, r1, r0",
        "ldr r2, [r5, #%d]" % S_STOCKED,
        "orr r2, r2, r1",
        "str r2, [r5, #%d]" % S_STOCKED,
        "lut_have_stock:",
        # ---- selection -> table pointer + flags -------------------------
        "ldr r7, [r5, #%d]" % S_SEL,
        "cmp r7, #0",
        "beq lut_off",
        "subs r7, #1",                     # table index (sel 1..2)
        "movw r0, #%d" % TABLE_BYTES,
        "mul r0, r7",
        *S.mm("r1", TABLE_VA),
        "add r1, r1, r0",                  # r1 = table pointer
        "adds r0, r7, #1",                 # sel again
        *S.mm("r2", FLAGS_VA),
        "ldrb r2, [r2, r0]",               # flags for this look
        "str r2, [r5, #%d]" % S_LOOKFLAGS,
        # serial only changes when the applied table changes; the hardware
        # re-uploads a unit only on a signature (or mode) change.
        "ldr r3, [r5, #%d]" % S_LASTPTR,
        "cmp r3, r1",
        "beq lut_same",
        "ldr r3, [r5, #%d]" % S_SERIAL,
        "adds r3, #1",
        "str r3, [r5, #%d]" % S_SERIAL,
        "str r1, [r5, #%d]" % S_LASTPTR,
        "lut_same:",
        # ---- apply: unit untouched, flags, zero, mode 7, 729 nodes ------
        "strb r2, [r4, #4]",
        "movs r3, #0",
        "strh r3, [r4, #6]",
        "movs r3, #7",
        "str r3, [r4, #8]",
        "adds r0, r4, #0xc",
        "movw r3, #729",
        "lut_copy:",
        "ldr r2, [r1], #4",
        "str r2, [r0], #4",
        "subs r3, #1",
        "bne lut_copy",
        # r0 == section + 0xB70 after the copy loop
        "ldr r6, [r5, #%d]" % S_SERIAL,
        "mov r3, r6",
        "movw r2, #0xffff",
        "movt r2, #0x00ff",
        "and r3, r3, r2",                  # serial[23:0]
        "movw r2, #0x0000",
        "movt r2, #0x4c00",                # byte3 = 'L'
        "orr r3, r3, r2",
        "str r3, [r0]",
        "lsrs r3, r6, #24",                # serial[31:24]
        "movw r2, #0x5800",
        "movt r2, #0x4c33",
        "orr r3, r3, r2",
        "str r3, [r0, #4]",
        # dirty bit for this unit (stock is per unit)
        "ldr r0, [r5, #%d]" % S_UNIT,
        "movs r2, #1",
        "lsls r2, r2, r0",
        "ldr r3, [r5, #%d]" % S_DIRTY,
        "orr r3, r3, r2",
        "str r3, [r5, #%d]" % S_DIRTY,
        "b lut_done",
        # ---- LUT OFF: restore the captured stock byte for byte ----------
        "lut_off:",
        "ldr r0, [r5, #%d]" % S_UNIT,
        "movs r1, #1",
        "lsls r1, r1, r0",
        "ldr r2, [r5, #%d]" % S_DIRTY,
        "tst r2, r1",
        "beq lut_done",
        "ldr r3, [r5, #%d]" % S_LASTPTR,
        "cmp r3, #0",
        "beq lut_off_bump_done",
        "ldr r3, [r5, #%d]" % S_SERIAL,
        "adds r3, #1",
        "str r3, [r5, #%d]" % S_SERIAL,
        "movs r3, #0",
        "str r3, [r5, #%d]" % S_LASTPTR,
        "lut_off_bump_done:",
        "ldr r0, [r5, #%d]" % S_UNIT,
        "movw r3, #%d" % SECTION_BYTES,
        "mul r0, r3",
        *S.mm("r1", STOCK_BUF),
        "add r1, r1, r0",
        "mov r0, r4",
        "movw r2, #%d" % SECTION_WORDS,
        "lut_restore:",
        "ldr r3, [r1], #4",
        "str r3, [r0], #4",
        "subs r2, #1",
        "bne lut_restore",
        # clear this unit's dirty bit only
        "ldr r0, [r5, #%d]" % S_UNIT,
        "movs r1, #1",
        "lsls r1, r1, r0",
        "ldr r2, [r5, #%d]" % S_DIRTY,
        "bic r2, r2, r1",
        "str r2, [r5, #%d]" % S_DIRTY,
        "lut_done:",
        "pop {r0-r7, pc}",
    ]
    return S.assemble(src, LUT_STUB_VA, "LUT apply stub")


def build_sync() -> bytes:
    """Cache sync: plugin (includes tables and trampolines), every patched
    page, state.  Same shape as the frozen sync, widened to PLUGIN_SIZE."""
    src = ["push {r4-r7, lr}"]
    for addr, size in ((PLUGIN_LOAD, PLUGIN_SIZE),
                       (KEYSCAN_SITE & ~0x3F, 0x80),
                       (FUNNEL_SITE & ~0x3F, 0x80),
                       (EVENT_HOOK & ~0x3F, 0x80),
                       (LIVE_HOOK & ~0x3F, 0x80),
                       (STILL_HOOK & ~0x3F, 0x80),
                       (UI_HOOK & ~0x3F, 0x80),
                       (STATE_VA, STATE_BYTES)):
        src += [*S.mm("r0", addr), *S.mm("r1", size),
                *S.mm("r12", T.DCACHE_CLEAN), "blx r12"]
    src += [*S.mm("r12", HELPER_VA), "blx r12", "pop {r4-r7, pc}"]
    return S.assemble(src, SYNC_VA, "menu text lut sync")


def build_installer(new_key_bl: int, new_funnel_bw: int,
                    new_live_bl: int, new_still_bw: int) -> bytes:
    src = [
        "push {r4-r11, lr}",
        "sub sp, #0x20",
        # ---- restore what older plugins left at the LUT/UI sites --------
        *S.mm("r4", LIVE_HOOK), "ldr r0, [r4]",
        *S.mm("r1", LIVE_STALE_WORD), "cmp r0, r1", "bne rest_still",
        *S.mm("r1", LIVE_ORIG_WORD), "str r1, [r4]",
        "rest_still:",
        *S.mm("r4", STILL_HOOK), "ldr r0, [r4]",
        *S.mm("r1", STILL_STALE_WORD), "cmp r0, r1", "bne rest_ui",
        *S.mm("r1", STILL_ORIG_WORD), "str r1, [r4]",
        "rest_ui:",
        *S.mm("r4", UI_HOOK), "ldr r0, [r4]",
        *S.mm("r1", UI_STALE_WORDS[0]), "cmp r0, r1", "beq rest_ui_hit",
        *S.mm("r1", UI_STALE_WORDS[1]), "cmp r0, r1", "bne rest_ui_done",
        "rest_ui_hit:", *S.mm("r1", UI_ORIG_WORD), "str r1, [r4]",
        "rest_ui_done:",
        *S.mm("r4", EVENT_HOOK), "ldr r0, [r4]",
        *S.mm("r1", EVENT_OLD_WORDS[0]), "cmp r0, r1", "beq rest_ev_hit",
        *S.mm("r1", EVENT_OLD_WORDS[1]), "cmp r0, r1", "bne rest_ev_done",
        "rest_ev_hit:", *S.mm("r1", EVENT_ORIG_WORD), "str r1, [r4]",
        "rest_ev_done:",
        # ---- state init: magic + zero the rest on the first load --------
        *S.mm("r4", STATE_VA), "ldr r0, [r4]",
        *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "beq state_ok",
        "str r1, [r4]",
        "mov r5, r4", "adds r5, #4", "movs r0, #0",
        "movs r1, #%d" % (STATE_BYTES // 4 - 1),
        "clear_state:",
        "str r0, [r5], #4", "subs r1, #1", "bne clear_state",
        # Menu bit stays clear until AF/AE in playback; serial starts at 0
        # and the unconditional bump below makes the first load serial 1.
        "movs r0, #2",
        "str r0, [r4, #%d]" % S_FLAGS,
        "state_ok:",
        *S.mm("r5", STATE_VA),
        "ldr r0, [r5, #%d]" % S_SERIAL,
        "adds r0, #1",
        "str r0, [r5, #%d]" % S_SERIAL,
        # ---- key-scan hook (frozen stub, read-only) ----------------------
        *S.mm("r4", KEYSCAN_SITE), "ldr r8, [r4]",
        "str r8, [r5, #%d]" % S_SITE,
        "movs r7, #0",
        *S.mm("r1", KEYSCAN_ORIG), "cmp r8, r1", "bne ks_done",
        *S.mm("r1", new_key_bl), "str r1, [r4]", "orr r7, r7, #1",
        "ks_done:",
        "str r7, [r5, #%d]" % S_INSTALL,
        # ---- swap-funnel hook (frozen display half) ----------------------
        *S.mm("r4", FUNNEL_SITE), "ldr r8, [r4]",
        "str r8, [r5, #%d]" % S_FSITE,
        "movs r7, #0",
        *S.mm("r1", FUNNEL_ORIG), "cmp r8, r1", "beq fb_patch",
        *S.mm("r1", new_funnel_bw), "cmp r8, r1", "bne fb_done",
        "fb_patch:",
        *S.mm("r1", new_funnel_bw), "str r1, [r4]",
        *S.mm("r1", FUNNEL_ORIG), "cmp r8, r1", "bne fb_done",
        "movs r7, #1",
        "fb_done:",
        "str r7, [r5, #%d]" % S_FINST,
        # ---- live LUT hook: original is a BL, so the patch is a BL -------
        *S.mm("r4", LIVE_HOOK), "ldr r8, [r4]",
        "str r8, [r5, #%d]" % S_LUTSITE,
        "movs r10, #0",
        *S.mm("r1", LIVE_ORIG_WORD), "cmp r8, r1", "beq lut_live_orig",
        *S.mm("r1", LIVE_STALE_WORD), "cmp r8, r1", "beq lut_live_stale",
        *S.mm("r1", new_live_bl), "cmp r8, r1", "bne lut_live_done",
        "b lut_live_patch",
        "lut_live_stale:",
        *S.mm("r1", LIVE_ORIG_WORD), "str r1, [r4]",
        "b lut_live_patch",
        "lut_live_orig:",
        "movs r10, #1",
        "lut_live_patch:",
        *S.mm("r1", new_live_bl), "str r1, [r4]",
        "lut_live_done:",
        "str r10, [r5, #%d]" % S_LUTINST,
        # ---- still LUT hook: original is b.w (tail branch), NEVER a BL ---
        *S.mm("r4", STILL_HOOK), "ldr r8, [r4]",
        "str r8, [r5, #%d]" % S_STILLSITE,
        "movs r10, #0",
        *S.mm("r1", STILL_ORIG_WORD), "cmp r8, r1", "beq lut_still_orig",
        *S.mm("r1", STILL_STALE_WORD), "cmp r8, r1", "beq lut_still_stale",
        *S.mm("r1", new_still_bw), "cmp r8, r1", "bne lut_still_done",
        "b lut_still_patch",
        "lut_still_stale:",
        *S.mm("r1", STILL_ORIG_WORD), "str r1, [r4]",
        "b lut_still_patch",
        "lut_still_orig:",
        "movs r10, #1",
        "lut_still_patch:",
        *S.mm("r1", new_still_bw), "str r1, [r4]",
        "lut_still_done:",
        "str r10, [r5, #%d]" % S_STILLINST,
        # ---- diagnostics + log ------------------------------------------
        *S.mm("r1", EGL_WAIT_CLIENT), "str r1, [r5, #%d]" % S_EGLW,
        *S.mm("r5", LOWBUF), *S.mm("r6", STATE_VA), "mov r7, r5",
        "movw r0, #%d" % (STATE_BYTES // 4),
        "copy_state:",
        "ldr r1, [r6], #4", "str r1, [r7], #4",
        "subs r0, #1", "bne copy_state",
        "mov r0, r5", "movw r1, #%d" % STATE_BYTES,
        *S.mm("r2", PLUGIN_LOAD + PATH_OFF),
        f"bl #{LOG_VA:#x}",
        f"bl #{SYNC_VA:#x}",
        "add sp, #0x20",
        "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, INST_VA, "menu text lut installer"), INST_VA,
        [LOG_VA, SYNC_VA])


def sections() -> dict[str, tuple[bytes, int, int]]:
    return {
        "installer": (b"", INST_OFF, INST_MAX),
        "log": (T.build_log(), LOG_OFF, LOG_MAX),
        "sync": (build_sync(), SYNC_OFF, SYNC_MAX),
        "stub": (T.build_stub(), STUB_OFF, STUB_MAX),
        "helper": (T.build_helper(), HELPER_OFF, HELPER_MAX),
        "tramp": (T.build_tramp(), TRAMP_OFF, TRAMP_MAX),
        "swap": (T.build_swap(), SWAP_OFF, SWAP_MAX),
        "draw": (T.build_draw(), DRAW_OFF, DRAW_MAX),
        "text": (T.build_text(), TEXT_OFF, TEXT_MAX),
        "font": (T.font_map() + T.glyphs(), FONT_OFF, POINT_OFF - FONT_OFF),
        "strings": (T.strings()[0], STR_OFF, FROZEN_END - STR_OFF),
        "live_tramp": (build_live_tramp(), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        "still_tramp": (build_still_tramp(), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        "lut_stub": (build_lut_stub(), LUT_STUB_OFF, LUT_STUB_MAX),
        "flags": (flags_table(), FLAGS_OFF, FLAGS_MAX),
    }


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    assert STATE_VA == 0x847C0D00
    assert STATE_VA + STATE_BYTES <= GUARD_VA
    assert STATE_BYTES % 4 == 0
    assert S_UNIT + 4 <= STATE_BYTES
    assert FROZEN_END <= LIVE_TRAMP_OFF
    assert LIVE_TRAMP_OFF + LIVE_TRAMP_MAX <= STILL_TRAMP_OFF
    assert STILL_TRAMP_OFF + STILL_TRAMP_MAX <= LUT_STUB_OFF
    assert LUT_STUB_OFF + LUT_STUB_MAX <= FLAGS_OFF
    assert FLAGS_OFF + FLAGS_MAX <= TABLE_OFF
    assert TABLE_OFF + TABLE_COUNT * TABLE_BYTES == PLUGIN_SIZE
    assert PLUGIN_LOAD + PLUGIN_SIZE <= 0x847F0000          # loader window
    assert STOCK_BUF >= PLUGIN_LOAD + PLUGIN_SIZE
    assert STOCK_BUF + TABLE_COUNT * SECTION_BYTES <= 0x847F0000
    assert SECTION_BYTES == 0x0C + 729 * 4 + 8
    assert PATH_OFF + len(PATH_ACT) <= HELPER_OFF

    new_key_bl = struct.unpack(
        "<I", S.assemble([f"bl #{STUB_VA:#x}"], KEYSCAN_SITE, "ks hook"))[0]
    new_funnel_bw = struct.unpack(
        "<I", S.assemble([f"b.w #{TRAMP_VA:#x}"], FUNNEL_SITE, "fb hook"))[0]
    new_live_bl = struct.unpack(
        "<I", S.assemble([f"bl #{LIVE_TRAMP_VA:#x}"], LIVE_HOOK,
                         "live hook"))[0]
    new_still_bw = struct.unpack(
        "<I", S.assemble([f"b.w #{STILL_TRAMP_VA:#x}"], STILL_HOOK,
                         "still hook"))[0]

    inst = build_installer(new_key_bl, new_funnel_bw, new_live_bl,
                           new_still_bw)
    logfn, sync = T.build_log(), build_sync()
    stub, helper = T.build_stub(), T.build_helper()
    tramp, swap = T.build_tramp(), T.build_swap()
    draw, text = T.build_draw(), T.build_text()
    fmap, gly = T.font_map(), T.glyphs()
    strs, offs = T.strings()
    live_t, still_t, lut_stub = (build_live_tramp(), build_still_tramp(),
                                 build_lut_stub())
    flags = flags_table()
    tables = load_tables()

    for name, code, maxn in (("installer", inst, INST_MAX),
                             ("log", logfn, LOG_MAX), ("sync", sync, SYNC_MAX),
                             ("stub", stub, STUB_MAX),
                             ("helper", helper, HELPER_MAX),
                             ("tramp", tramp, TRAMP_MAX),
                             ("swap", swap, SWAP_MAX), ("draw", draw, DRAW_MAX),
                             ("text", text, TEXT_MAX),
                             ("live_tramp", live_t, LIVE_TRAMP_MAX),
                             ("still_tramp", still_t, STILL_TRAMP_MAX),
                             ("lut_stub", lut_stub, LUT_STUB_MAX),
                             ("flags", flags, FLAGS_MAX)):
        assert len(code) <= maxn, (name, len(code), maxn)

    blob = bytearray(PLUGIN_SIZE)
    blob[INST_OFF:INST_OFF + len(inst)] = inst
    blob[LOG_OFF:LOG_OFF + len(logfn)] = logfn
    blob[SYNC_OFF:SYNC_OFF + len(sync)] = sync
    blob[STUB_OFF:STUB_OFF + len(stub)] = stub
    blob[PATH_OFF:PATH_OFF + len(PATH_ACT)] = PATH_ACT
    blob[HELPER_OFF:HELPER_OFF + len(helper)] = helper
    blob[TRAMP_OFF:TRAMP_OFF + len(tramp)] = tramp
    blob[SWAP_OFF:SWAP_OFF + len(swap)] = swap
    blob[DRAW_OFF:DRAW_OFF + len(draw)] = draw
    blob[TEXT_OFF:TEXT_OFF + len(text)] = text
    blob[FONT_OFF:FONT_OFF + len(fmap)] = fmap
    blob[T.GLYPH_OFF:T.GLYPH_OFF + len(gly)] = gly
    blob[STR_OFF:STR_OFF + len(strs)] = strs
    for i, lab in enumerate(LABELS):
        struct.pack_into("<I", blob, POINT_OFF + 4 * i, T.STR_VA + offs[lab])
    blob[LIVE_TRAMP_OFF:LIVE_TRAMP_OFF + len(live_t)] = live_t
    blob[STILL_TRAMP_OFF:STILL_TRAMP_OFF + len(still_t)] = still_t
    blob[LUT_STUB_OFF:LUT_STUB_OFF + len(lut_stub)] = lut_stub
    blob[FLAGS_OFF:FLAGS_OFF + len(flags)] = flags
    for i, table in enumerate(tables):
        o = TABLE_OFF + i * TABLE_BYTES
        blob[o:o + TABLE_BYTES] = table

    assert len(fmap) == T.FONT_MAP and len(gly) == T.GLYPH_SLOTS * T.GLYPH_H
    assert T.FONT_END <= POINT_OFF and POINT_OFF + 4 * len(LABELS) <= STR_OFF
    assert STR_OFF + len(strs) <= FROZEN_END
    assert INST_OFF + len(inst) <= LOG_OFF
    assert LOG_OFF + len(logfn) <= SYNC_OFF
    assert SYNC_OFF + len(sync) <= STUB_OFF
    assert STUB_OFF + len(stub) <= PATH_OFF
    assert HELPER_OFF + len(helper) <= TRAMP_OFF
    assert TRAMP_OFF + len(tramp) <= SWAP_OFF
    assert SWAP_OFF + len(swap) <= DRAW_OFF
    assert DRAW_OFF + len(draw) <= TEXT_OFF
    assert TEXT_OFF + len(text) <= FONT_OFF

    hdr = bytearray(HDR)
    hdr[0:4] = b"G95P"
    struct.pack_into("<HHIIIIII", hdr, 4, 1, HDR, PLUGIN_SIZE, HDR,
                     PLUGIN_LOAD, 0, 1, 1)
    blob[0:HDR] = hdr
    crc = S.crc32_bitwise(bytes(blob))
    assert crc == (zlib.crc32(bytes(blob)) & 0xFFFFFFFF)
    struct.pack_into("<I", blob, 0x14, crc)
    check = bytearray(blob)
    struct.pack_into("<I", check, 0x14, 0)
    assert S.crc32_bitwise(bytes(check)) == crc
    open(OUT, "wb").write(bytes(blob))

    sizes = {
        "installer": (len(inst), INST_OFF, INST_MAX),
        "log": (len(logfn), LOG_OFF, LOG_MAX),
        "sync": (len(sync), SYNC_OFF, SYNC_MAX),
        "stub": (len(stub), STUB_OFF, STUB_MAX),
        "helper": (len(helper), HELPER_OFF, HELPER_MAX),
        "tramp": (len(tramp), TRAMP_OFF, TRAMP_MAX),
        "swap": (len(swap), SWAP_OFF, SWAP_MAX),
        "draw": (len(draw), DRAW_OFF, DRAW_MAX),
        "text": (len(text), TEXT_OFF, TEXT_MAX),
        "font": (len(fmap) + len(gly), FONT_OFF, POINT_OFF - FONT_OFF),
        "strings": (len(strs), STR_OFF, FROZEN_END - STR_OFF),
        "live_tramp": (len(live_t), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        "still_tramp": (len(still_t), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        "lut_stub": (len(lut_stub), LUT_STUB_OFF, LUT_STUB_MAX),
        "flags": (len(flags), FLAGS_OFF, FLAGS_MAX),
        "tables": (TABLE_COUNT * TABLE_BYTES, TABLE_OFF,
                   PLUGIN_SIZE - TABLE_OFF),
    }
    report = {
        "plugin": OUT, "size": PLUGIN_SIZE,
        "sha256": hashlib.sha256(bytes(blob)).hexdigest(),
        "base": {
            "snapshot": "archive/snapshots/2026-12-13_f1b1c80f_menu_text",
            "sha256": "f1b1c80f0c4cd1d2f12680138c6072ab607136b099b683d3fa7f25d73cc05d7f",
            "reused_verbatim": ["key stub", "funnel trampoline", "swap body",
                                "draw", "text renderer", "font", "strings",
                                "log writer", "ARM cache helper"],
        },
        "keyscan_site": hex(KEYSCAN_SITE), "keyscan_orig": hex(KEYSCAN_ORIG),
        "new_bl": hex(new_key_bl), "stub": hex(STUB_VA),
        "funnel_site": hex(FUNNEL_SITE), "funnel_orig": hex(FUNNEL_ORIG),
        "new_fb": hex(new_funnel_bw),
        "live": {
            "site": hex(LIVE_HOOK), "orig_word": hex(LIVE_ORIG_WORD),
            "orig_instr": "bl 0x841dbb78", "stale_word": hex(LIVE_STALE_WORD),
            "new_word": hex(new_live_bl), "new_instr": f"bl {LIVE_TRAMP_VA:#x}",
            "tramp": hex(LIVE_TRAMP_VA), "target": hex(LUT_ORIG_RT),
        },
        "still": {
            "site": hex(STILL_HOOK), "orig_word": hex(STILL_ORIG_WORD),
            "orig_instr": "b.w 0x841dbb78",
            "stale_word": hex(STILL_STALE_WORD),
            "new_word": hex(new_still_bw),
            "new_instr": f"b.w {STILL_TRAMP_VA:#x}",
            "tramp": hex(STILL_TRAMP_VA), "target": hex(LUT_ORIG_RT),
            "rule": "tail branch: b.w only, LR saved/restored by the tramp",
        },
        "lut_stub": hex(LUT_STUB_VA), "lut_stub_len": len(lut_stub),
        "lut_orig": hex(LUT_ORIG_RT),
        "state_va": hex(STATE_VA), "state_magic": hex(STATE_MAGIC),
        "state_bytes": STATE_BYTES,
        "state_fields_appended": {
            "0x60": "S_LUTSITE", "0x64": "S_LUTINST",
            "0x68": "S_STILLSITE", "0x6C": "S_STILLINST",
            "0x70": "S_LASTPTR", "0x74": "S_LOOKFLAGS",
            "0x78": "S_SERIAL", "0x7C": "S_DIRTY", "0x80": "S_STOCKED",
            "0x84": "S_UNIT",
        },
        "section_layout": {
            "unit": "+0x00 (never written)",
            "flags": "+0x04", "zero": "+0x06", "mode": "+0x08 (7)",
            "nodes": "+0x0C (729 x u32)", "signature": "+0xB70 (8 B)",
            "bytes": SECTION_BYTES,
            "beyond": "+0xB78 builder-owned, written nowhere",
        },
        "serial": {
            "field": hex(S_SERIAL),
            "bump_on": ["every installer load", "stub: applied table change",
                        "stub: leaving a look (lastptr 0)"],
            "word0": "(serial & 0xFFFFFF) | 0x4C000000",
            "word1": "(serial >> 24) | 0x4C335800",
        },
        "flags": "data driven per look: OFF=0, Velvia 50=7, Acros 100=5",
        "flags_table": {lab: flags[i] for i, lab in enumerate(LABELS)},
        "tables": [
            {**{k: lk[k] for k in ("name", "label", "sel", "index",
                                   "flags")},
             "offset": hex(TABLE_OFF + i * TABLE_BYTES),
             "va": hex(TABLE_VA + i * TABLE_BYTES),
             "bytes": TABLE_BYTES,
             "crc32": f"{lk['table_crc']:08x}",
             "sha256": lk["table_sha256"]}
            for i, lk in enumerate(LOOKS)],
        "stock": {
            "buffer": hex(STOCK_BUF), "per_unit": hex(SECTION_BYTES),
            "units": TABLE_COUNT, "bytes": SECTION_BYTES,
            "capture": "first stub call per unit, before any look write",
            "restore": "LUT OFF (stub sees sel=0 and dirty=1)",
        },
        "labels": list(LABELS), "rows": T.ROWS,
        "budget": {k: {"used": v[0], "offset": hex(v[1]), "max": v[2],
                       "free": v[2] - v[0]} for k, v in sizes.items()},
        "lengths": {k: v[0] for k, v in sizes.items()},
        "window": {"load": hex(PLUGIN_LOAD), "size": PLUGIN_SIZE,
                   "end": hex(PLUGIN_LOAD + PLUGIN_SIZE),
                   "limit": "0x847F0000"},
    }
    open(REPORT, "w", encoding="utf-8").write(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    print("built", OUT)


if __name__ == "__main__":
    main()
