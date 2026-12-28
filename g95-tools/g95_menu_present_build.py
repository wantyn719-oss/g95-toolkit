#!/usr/bin/env python3
"""B4a' menu prototype: present-hook tick with frame-based hold.

Hooks the UI present wrapper 0x848F1AD0 with a B.W (function entry; BL would
clobber LR). The trampoline saves the caller LR, calls tick, restores, replays
the original push.w and branches to 0x848F1AD4. The tick runs every frame:
reads ks word3 0x20 (Playback), counts frames, toggles the menu after
HOLD_FRAMES, and reads the rear-dial delta at ks+0x26/+0x2A. No ks writes.

The existing keyscan probe log/helper builders are reused; this plugin's
state/log path is A:\\G95MENU.BIN.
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
import g95_lut_selector_build as S                                # noqa: E402
import g95_menu_proto_build as P                                  # noqa: E402

OUT_DIR = os.environ.get("G95_MENU_PRESENT_OUTDIR",
                         os.path.join(BASE, "archive/experiments/menu_present"))
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "menu_present_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT
HDR = 0x20
INST_OFF = 0x020
INST_MAX = 0x300
LOG_OFF = 0x340
LOG_MAX = 0xB0
SYNC_OFF = 0x400
SYNC_MAX = 0x100
TRAMP_OFF = 0x500
TRAMP_MAX = 0x20
TICK_OFF = 0x540
TICK_MAX = 0x100
PATH_OFF = 0x640
HELPER_OFF = 0x680
PLUGIN_SIZE = 0x700

INST_VA = PLUGIN_LOAD + INST_OFF
LOG_VA = PLUGIN_LOAD + LOG_OFF
SYNC_VA = PLUGIN_LOAD + SYNC_OFF
TRAMP_VA = PLUGIN_LOAD + TRAMP_OFF
TICK_VA = PLUGIN_LOAD + TICK_OFF
HELPER_VA = PLUGIN_LOAD + HELPER_OFF

PRESENT_SITE = 0x848F1AD0
PRESENT_ORIG = 0x43F8E92D                  # push.w {r3,r4,r5,r6,r7,r8,sb,lr}
PRESENT_BACK = 0x848F1AD4
KEY_STATE = 0x06258348

STATE_VA = 0x847C0D00
STATE_MAGIC = 0x554E454D                   # 'MENU'
STATE_BYTES = 0x80
LOWBUF = 0x0639A140
GUARD_VA = 0x847C0E00
PATH_ACT = b"A:" + bytes([92]) + b"G95MENU.BIN" + bytes([0])

S_MAGIC = 0x00
S_OPEN = 0x04
S_CLOSE = 0x08
S_SEL = 0x0C
S_DPOS = 0x10
S_DNEG = 0x14
S_HOLD = 0x18
S_FLAGS = 0x1C       # bit0 menu_open, bit1 fired, bit2 one-shot flush
S_W3 = 0x20
S_SCANS = 0x24       # unused (kept for the shared parser)
S_LASTDIAL = 0x28
S_SITE = 0x2C
S_INSTALL = 0x30
S_HITS = 0x34        # tick entries
S_SEEN = 0x38        # magic seen by the tick
S_FRAMES = 0x3C
S_HELD = 0x40

HOLD_FRAMES = 15

FS_PARSE = P.FS_PARSE
FS_OPEN = P.FS_OPEN
FS_WRITE = P.FS_WRITE
FS_CLOSE = P.FS_CLOSE
FS_FLUSH = P.FS_FLUSH
DCACHE_CLEAN = P.DCACHE_CLEAN

LIVE_HOOK = P.LIVE_HOOK
LIVE_ORIG_WORD = P.LIVE_ORIG_WORD
LIVE_STALE_WORD = P.LIVE_STALE_WORD
STILL_HOOK = P.STILL_HOOK
STILL_ORIG_WORD = P.STILL_ORIG_WORD
STILL_STALE_WORD = P.STILL_STALE_WORD
UI_HOOK = P.UI_HOOK
UI_ORIG_WORD = P.UI_ORIG_WORD
UI_STALE_WORDS = P.UI_STALE_WORDS
EVENT_HOOK = P.EVENT_HOOK
EVENT_ORIG_WORD = P.EVENT_ORIG_WORD
EVENT_OLD_WORDS = P.EVENT_OLD_WORDS


def build_tramp() -> bytes:
    src = [
        "push {r0-r3, lr}",
        f"bl #{TICK_VA:#x}",
        "pop {r0-r3, lr}",
        "push.w {r3, r4, r5, r6, r7, r8, sb, lr}",
        f"b.w #{PRESENT_BACK:#x}",
    ]
    return S.fix_external_bls(S.assemble(src, TRAMP_VA, "present tramp"),
                              TRAMP_VA, [TICK_VA])


def build_tick() -> bytes:
    src = [
        "push {r0-r7, lr}",
        *S.mm("r3", STATE_VA),
        "ldr r0, [r3, #%d]" % S_HITS,
        "adds r0, #1",
        "str r0, [r3, #%d]" % S_HITS,
        "ldr r0, [r3, #%d]" % S_FRAMES,
        "adds r0, #1",
        "str r0, [r3, #%d]" % S_FRAMES,
        "ldr r12, [r3]",
        "str r12, [r3, #%d]" % S_SEEN,
        # One-shot diagnostic flush after 90 frames if no menu event.
        "cmp r0, #90",
        "bne no_flush",
        "ldr r1, [r3, #%d]" % S_FLAGS,
        "tst r1, #4",
        "bne no_flush",
        "orr r1, r1, #4",
        "str r1, [r3, #%d]" % S_FLAGS,
        *S.mm("r5", GUARD_VA),
        "movs r0, #0",
        "str r0, [r5]",
        "no_flush:",
        *S.mm("r0", STATE_MAGIC),
        "cmp r12, r0",
        "bne tick_done",
        *S.mm("r4", KEY_STATE),
        "ldr r0, [r4, #0xc]",
        "str r0, [r3, #%d]" % S_W3,
        "tst r0, #0x20",
        "beq tick_released",
        "ldr r0, [r3, #%d]" % S_HELD,
        "adds r0, #1",
        "str r0, [r3, #%d]" % S_HELD,
        "cmp r0, #%d" % HOLD_FRAMES,
        "bne tick_after",
        "ldr r1, [r3, #%d]" % S_FLAGS,
        "tst r1, #2",
        "bne tick_after",
        "orr r1, r1, #2",
        "tst r1, #1",
        "beq tick_open",
        "bic r1, r1, #1",
        "str r1, [r3, #%d]" % S_FLAGS,
        "ldr r0, [r3, #%d]" % S_CLOSE,
        "adds r0, #1",
        "str r0, [r3, #%d]" % S_CLOSE,
        "b tick_guard",
        "tick_open:",
        "orr r1, r1, #1",
        "str r1, [r3, #%d]" % S_FLAGS,
        "ldr r0, [r3, #%d]" % S_OPEN,
        "adds r0, #1",
        "str r0, [r3, #%d]" % S_OPEN,
        "tick_guard:",
        *S.mm("r5", GUARD_VA),
        "movs r0, #0",
        "str r0, [r5]",
        "b tick_after",
        "tick_released:",
        "movs r0, #0",
        "str r0, [r3, #%d]" % S_HELD,
        "ldr r1, [r3, #%d]" % S_FLAGS,
        "bic r1, r1, #2",
        "str r1, [r3, #%d]" % S_FLAGS,
        "tick_after:",
        "ldr r1, [r3, #%d]" % S_FLAGS,
        "tst r1, #1",
        "beq tick_done",
        "ldrsh r0, [r4, #0x26]",
        "ldrsh r1, [r4, #0x2a]",
        "add r0, r0, r1",
        "ldr r2, [r3, #%d]" % S_LASTDIAL,
        "str r0, [r3, #%d]" % S_LASTDIAL,
        "cmp r0, #0",
        "beq tick_done",
        "cmp r0, r2",
        "beq tick_done",
        "ldr r1, [r3, #%d]" % S_SEL,
        "cmp r0, #0",
        "ble tick_dneg",
        "adds r1, #1",
        "ldr r0, [r3, #%d]" % S_DPOS,
        "adds r0, #1",
        "str r0, [r3, #%d]" % S_DPOS,
        "b tick_clamp",
        "tick_dneg:",
        "subs r1, #1",
        "ldr r0, [r3, #%d]" % S_DNEG,
        "adds r0, #1",
        "str r0, [r3, #%d]" % S_DNEG,
        "tick_clamp:",
        "cmp r1, #0",
        "bge tick_hi",
        "movs r1, #0",
        "tick_hi:",
        "cmp r1, #2",
        "ble tick_store",
        "movs r1, #2",
        "tick_store:",
        "str r1, [r3, #%d]" % S_SEL,
        "tick_done:",
        "pop {r0-r7, lr}",
        "bx lr",
    ]
    return S.assemble(src, TICK_VA, "present tick")


def build_sync() -> bytes:
    src = ["push {r4-r7, lr}"]
    for addr, size in ((PLUGIN_LOAD, PLUGIN_SIZE),
                       (PRESENT_SITE & ~0x3F, 0x80),
                       (STATE_VA, STATE_BYTES)):
        src += [*S.mm("r0", addr), *S.mm("r1", size),
                *S.mm("r12", DCACHE_CLEAN), "blx r12"]
    src += [*S.mm("r12", HELPER_VA), "blx r12", "pop {r4-r7, pc}"]
    return S.assemble(src, SYNC_VA, "present sync")


def build_helper() -> bytes:
    return P.build_helper()


def build_log() -> bytes:
    return P.build_log()


def build_installer(new_b: int) -> bytes:
    src = [
        "push {r4-r11, lr}",
        "sub sp, #0x20",
        *S.mm("r4", LIVE_HOOK), "ldr r0, [r4]",
        *S.mm("r1", LIVE_STALE_WORD), "cmp r0, r1", "bne cl_live",
        *S.mm("r1", LIVE_ORIG_WORD), "str r1, [r4]",
        "cl_live:",
        *S.mm("r4", STILL_HOOK), "ldr r0, [r4]",
        *S.mm("r1", STILL_STALE_WORD), "cmp r0, r1", "bne cl_still",
        *S.mm("r1", STILL_ORIG_WORD), "str r1, [r4]",
        "cl_still:",
        *S.mm("r4", UI_HOOK), "ldr r0, [r4]",
        *S.mm("r1", UI_STALE_WORDS[0]), "cmp r0, r1", "beq cl_ui",
        *S.mm("r1", UI_STALE_WORDS[1]), "cmp r0, r1", "bne cl_ui_done",
        "cl_ui:", *S.mm("r1", UI_ORIG_WORD), "str r1, [r4]",
        "cl_ui_done:",
        *S.mm("r4", EVENT_HOOK), "ldr r0, [r4]",
        *S.mm("r1", EVENT_OLD_WORDS[0]), "cmp r0, r1", "beq cl_ev",
        *S.mm("r1", EVENT_OLD_WORDS[1]), "cmp r0, r1", "bne cl_ev_done",
        "cl_ev:", *S.mm("r1", EVENT_ORIG_WORD), "str r1, [r4]",
        "cl_ev_done:",
        # State init.
        *S.mm("r4", STATE_VA), "ldr r0, [r4]",
        *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "beq state_ok",
        "str r1, [r4]",
        "mov r5, r4", "adds r5, #4", "movs r0, #0", "movs r1, #31",
        "clear_state:",
        "str r0, [r5], #4", "subs r1, #1", "bne clear_state",
        "state_ok:",
        # Present hook (B.W at a function entry, preserves LR).
        *S.mm("r4", PRESENT_SITE), "ldr r8, [r4]",
        *S.mm("r5", STATE_VA), "str r8, [r5, #%d]" % S_SITE,
        "movs r7, #0",
        *S.mm("r1", PRESENT_ORIG), "cmp r8, r1", "bne present_done",
        *S.mm("r1", new_b), "str r1, [r4]", "orr r7, r7, #1",
        "present_done:",
        *S.mm("r5", STATE_VA), "str r7, [r5, #%d]" % S_INSTALL,
        # Log the persistent state.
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
        S.assemble(src, INST_VA, "present installer"), INST_VA,
        [LOG_VA, SYNC_VA])


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    assert STATE_VA == 0x847C0D00
    assert STATE_VA + STATE_BYTES <= 0x847C0E00
    new_b = struct.unpack(
        "<I", S.assemble([f"b.w #{TRAMP_VA:#x}"], PRESENT_SITE,
                         "present hook"))[0]
    tramp = build_tramp()
    tick = build_tick()
    logfn = build_log()
    sync = build_sync()
    helper = build_helper()
    inst = build_installer(new_b)
    assert len(tramp) <= TRAMP_MAX and len(tick) <= TICK_MAX
    assert len(logfn) <= LOG_MAX and len(sync) <= SYNC_MAX
    assert len(helper) <= 0x40 and len(inst) <= INST_MAX

    blob = bytearray(PLUGIN_SIZE)
    blob[INST_OFF:INST_OFF + len(inst)] = inst
    blob[LOG_OFF:LOG_OFF + len(logfn)] = logfn
    blob[SYNC_OFF:SYNC_OFF + len(sync)] = sync
    blob[TRAMP_OFF:TRAMP_OFF + len(tramp)] = tramp
    blob[TICK_OFF:TICK_OFF + len(tick)] = tick
    blob[PATH_OFF:PATH_OFF + len(PATH_ACT)] = PATH_ACT
    blob[HELPER_OFF:HELPER_OFF + len(helper)] = helper
    assert INST_OFF + len(inst) <= LOG_OFF
    assert LOG_OFF + len(logfn) <= SYNC_OFF
    assert SYNC_OFF + len(sync) <= TRAMP_OFF
    assert TRAMP_OFF + len(tramp) <= TICK_OFF
    assert TICK_OFF + len(tick) <= PATH_OFF
    assert PATH_OFF + len(PATH_ACT) <= HELPER_OFF
    assert HELPER_OFF + len(helper) <= PLUGIN_SIZE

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

    report = {
        "plugin": OUT, "size": PLUGIN_SIZE,
        "sha256": hashlib.sha256(bytes(blob)).hexdigest(),
        "present_site": hex(PRESENT_SITE), "present_orig": hex(PRESENT_ORIG),
        "present_back": hex(PRESENT_BACK), "new_b": hex(new_b),
        "tramp": hex(TRAMP_VA), "tick": hex(TICK_VA),
        "key_state": hex(KEY_STATE),
        "state_va": hex(STATE_VA), "state_magic": hex(STATE_MAGIC),
        "state_bytes": STATE_BYTES, "hold_frames": HOLD_FRAMES,
        "path": PATH_ACT.decode("latin1"),
        "installer_len": len(inst), "log_len": len(logfn),
        "sync_len": len(sync), "tramp_len": len(tramp), "tick_len": len(tick),
    }
    open(REPORT, "w", encoding="utf-8").write(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    print("built", OUT)


if __name__ == "__main__":
    main()
