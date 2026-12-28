#!/usr/bin/env python3
"""B2 key-drop probe: drop Playback at the UI key-event ring call site.

The site is link 0x042D11C8 -> runtime 0x841511C8, the BL to the shared-event
ring writer link 0x04332762 -> runtime 0x841B2762, inside the key-event
consumer 0x042D114E (UI task, not key-scan). The
trampoline reads ks word3; if Playback (0x20) is down it increments a drop
counter and returns without calling the ring writer. Other keys tail-branch
to the original writer. No ks writes, no display/LUT hooks.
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

OUT_DIR = os.environ.get("G95_KEY_DROP_OUTDIR",
                         os.path.join(BASE, "archive/experiments/key_drop"))
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "key_drop_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT
HDR = 0x20
INST_OFF = 0x020
INST_MAX = 0x300
LOG_OFF = 0x340
LOG_MAX = 0xB0
SYNC_OFF = 0x400
SYNC_MAX = 0x100
TRAMP_OFF = 0x500
TRAMP_MAX = 0x40
PATH_OFF = 0x600
HELPER_OFF = 0x680
PLUGIN_SIZE = 0x700

INST_VA = PLUGIN_LOAD + INST_OFF
LOG_VA = PLUGIN_LOAD + LOG_OFF
SYNC_VA = PLUGIN_LOAD + SYNC_OFF
TRAMP_VA = PLUGIN_LOAD + TRAMP_OFF
HELPER_VA = PLUGIN_LOAD + HELPER_OFF

RING_SITE = A.program_link_to_runtime(0x042D11C8)   # 0x841511C8
RING_ORIG = 0xFACBF061                  # bl 0x04332762
RING_TARGET = A.program_link_to_runtime(0x04332762) # 0x841B2762
KEY_STATE = 0x06258348

STATE_VA = 0x847C0D00
STATE_MAGIC = 0x504F5244                # 'DROP'
STATE_BYTES = 0x80
LOWBUF = 0x0639A140
PATH_ACT = b"A:" + bytes([92]) + b"G95DROP.BIN" + bytes([0])

S_MAGIC = 0x00
S_SITE = 0x04
S_INSTALL = 0x08
S_DROPS = 0x0C
S_SEEN = 0x10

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
        "push {r0-r5, lr}",
        *S.mm("r4", KEY_STATE),
        "ldr r4, [r4, #0xc]",            # ks word3
        "tst r4, #0x20",                 # Playback
        "beq call_orig",
        *S.mm("r4", STATE_VA),
        "ldr r5, [r4, #%d]" % S_DROPS,
        "adds r5, #1",
        "str r5, [r4, #%d]" % S_DROPS,
        "pop {r0-r5, lr}",
        "bx lr",
        "call_orig:",
        "pop {r0-r5, lr}",
        f"b.w #{RING_TARGET:#x}",
    ]
    return S.assemble(src, TRAMP_VA, "key drop tramp")


def build_sync() -> bytes:
    src = ["push {r4-r7, lr}"]
    for addr, size in ((PLUGIN_LOAD, PLUGIN_SIZE),
                       (RING_SITE & ~0x3F, 0x80),
                       (STATE_VA, STATE_BYTES)):
        src += [*S.mm("r0", addr), *S.mm("r1", size),
                *S.mm("r12", DCACHE_CLEAN), "blx r12"]
    src += [*S.mm("r12", HELPER_VA), "blx r12", "pop {r4-r7, pc}"]
    return S.assemble(src, SYNC_VA, "key drop sync")


def build_installer(new_bl: int) -> bytes:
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
        # Ring call-site hook.
        *S.mm("r4", RING_SITE), "ldr r8, [r4]",
        *S.mm("r5", STATE_VA), "str r8, [r5, #%d]" % S_SITE,
        "movs r7, #0",
        *S.mm("r1", RING_ORIG), "cmp r8, r1", "bne ring_done",
        *S.mm("r1", new_bl), "str r1, [r4]", "orr r7, r7, #1",
        "ring_done:",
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
        S.assemble(src, INST_VA, "key drop installer"), INST_VA,
        [LOG_VA, SYNC_VA])


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    assert STATE_VA == 0x847C0D00
    assert STATE_VA + STATE_BYTES <= 0x847C0E00
    new_bl = struct.unpack(
        "<I", S.assemble([f"bl #{TRAMP_VA:#x}"], RING_SITE,
                         "ring hook"))[0]
    tramp = build_tramp()
    logfn = P.build_log()
    sync = build_sync()
    helper = P.build_helper()
    inst = build_installer(new_bl)
    assert len(tramp) <= TRAMP_MAX
    assert len(logfn) <= LOG_MAX and len(sync) <= SYNC_MAX
    assert len(helper) <= 0x40 and len(inst) <= INST_MAX

    blob = bytearray(PLUGIN_SIZE)
    blob[INST_OFF:INST_OFF + len(inst)] = inst
    blob[LOG_OFF:LOG_OFF + len(logfn)] = logfn
    blob[SYNC_OFF:SYNC_OFF + len(sync)] = sync
    blob[TRAMP_OFF:TRAMP_OFF + len(tramp)] = tramp
    blob[PATH_OFF:PATH_OFF + len(PATH_ACT)] = PATH_ACT
    blob[HELPER_OFF:HELPER_OFF + len(helper)] = helper
    assert INST_OFF + len(inst) <= LOG_OFF
    assert LOG_OFF + len(logfn) <= SYNC_OFF
    assert SYNC_OFF + len(sync) <= TRAMP_OFF
    assert TRAMP_OFF + len(tramp) <= PATH_OFF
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
        "ring_site": hex(RING_SITE), "ring_orig": hex(RING_ORIG),
        "ring_target": hex(RING_TARGET), "new_bl": hex(new_bl),
        "tramp": hex(TRAMP_VA), "key_state": hex(KEY_STATE),
        "state_va": hex(STATE_VA), "state_magic": hex(STATE_MAGIC),
        "path": PATH_ACT.decode("latin1"),
        "installer_len": len(inst), "log_len": len(logfn),
        "sync_len": len(sync), "tramp_len": len(tramp),
    }
    open(REPORT, "w", encoding="utf-8").write(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    print("built", OUT)


if __name__ == "__main__":
    main()
