#!/usr/bin/env python3
"""Build the G95 UI-action + physical-state diagnostic plugin (read-only).

Purpose
-------
Map the camera's own UI action event IDs and the 0x54B physical-state payload
without guessing. The plugin installs three call-site hooks:

  0x842DAF82  bl 0x842DA828   UI action dispatcher call
                             r0 = event id, r1 = arg (event 0x44 = menu open)
  0x84070CB2  bl 0x840EFA7A   physical-state event sender (call site 1)
  0x84171204  bl 0x840EFA7A   physical-state event sender (call site 2)

Each hook logs to a fixed RAM ring and clears the loader guard so the base
loader reloads the plugin on the next UI iteration. The installer copies the
ring to A:\\G95ACT.BIN and keeps the hooks. The hot path never calls FS and
never writes camera UI/LUT state.

Ring layout (also the log file layout, little endian):
  0x000 'ACT1'            0x004 event_count     0x008 state_count
  0x00C total_count
  0x010 events[64]        {u32 event_id, u32 arg}
  0x210 states[8]         {u32 seq, u8 state[0x54]}
  end 0x4D0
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

OUT_DIR = os.environ.get("G95_ACT_OUTDIR",
                         os.path.join(BASE, "archive/experiments/ui_action_probe"))
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "ui_action_probe_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT
HDR = 0x20
INST_OFF = 0x020
INST_MAX = 0x300
LOG_OFF = 0x340
LOG_MAX = 0xB0
SYNC_OFF = 0x400
SYNC_MAX = 0x100
EVENT_OFF = 0x500
EVENT_MAX = 0x90
STATE_OFF = 0x5A0
STATE_MAX = 0x120
PATH_OFF = 0x6C0
HELPER_OFF = 0x700
PLUGIN_SIZE = 0x780

INST_VA = PLUGIN_LOAD + INST_OFF
LOG_VA = PLUGIN_LOAD + LOG_OFF
SYNC_VA = PLUGIN_LOAD + SYNC_OFF
EVENT_VA = PLUGIN_LOAD + EVENT_OFF
STATE_VA = PLUGIN_LOAD + STATE_OFF
HELPER_VA = PLUGIN_LOAD + HELPER_OFF

EVENT_HOOK = A.program_link_to_runtime(0x0445AF82)
EVENT_TARGET = A.program_link_to_runtime(0x0445A828)
EVENT_ORIG_WORD = 0xFC51F7FF
EVENT_OLD_WORDS = (0xF28DF0F5,)          # prior probe stub at 0x847D04A0
STATE_HOOK1 = A.program_link_to_runtime(0x04270CB2)
STATE_ORIG1_WORD = 0xFEE2F7FE
STATE_OLD1_WORDS = (0xF445F2DF,)         # prior probe stub at 0x847D0540
STATE_HOOK2 = A.program_link_to_runtime(0x04271204)
STATE_ORIG2_WORD = 0xFC39F7FE
STATE_OLD2_WORDS = (0xF19CF2DF,)
STATE_TARGET = A.program_link_to_runtime(0x0426FA7A)

LIVE_HOOK = A.program_link_to_runtime(0x041DC506)
LIVE_ORIG_WORD = 0xFB37F7FF
LIVE_STALE_WORD = 0xF4FBF364
STILL_HOOK = A.program_link_to_runtime(0x041DC99E)
STILL_ORIG_WORD = 0xB8EBF7FF
STILL_STALE_WORD = 0xB2CFF364
UI_HOOK = 0x847F0034
UI_ORIG_WORD = 0x22149905
UI_STALE_WORDS = (0xFFA4F7D0, 0xFF64F7D0)
# Selector LOG_BUF page: proven writable by the hardware-tested selector plugin.
RING_VA = 0x847D3000
RING_MAGIC = 0x31544341                    # 'ACT1'
EVENT_MAX_COUNT = 64
STATE_MAX_COUNT = 16
STATE_BYTES = 0x54
STATE_REC = 4 + STATE_BYTES
RING_EXPECTED = 0x10 + EVENT_MAX_COUNT * 8 + STATE_MAX_COUNT * STATE_REC
RING_WRITE_BYTES = 0x10 + EVENT_MAX_COUNT * 8 + STATE_MAX_COUNT * STATE_REC
GUARD_VA = 0x847C0E00
LOWBUF = 0x0639A140
PATH_ACT = b"A:" + bytes([92]) + b"G95ACT.BIN" + bytes([0])

FS_PARSE = A.program_link_to_runtime(0x0437F534)
FS_OPEN = A.program_link_to_runtime(0x042E8268)
FS_WRITE = A.program_link_to_runtime(0x042E8552)
FS_CLOSE = A.program_link_to_runtime(0x042E839E)
FS_FLUSH = A.program_link_to_runtime(0x043C285E)
DCACHE_CLEAN = A.program_link_to_runtime(0x044CAFFC)


def build_event_stub() -> bytes:
    src = [
        # Entered via BL from 0x842DAF82. Preserve r0/r1 for the original.
        "push {r0-r3, r4, lr}",
        *S.mm("r3", RING_VA),
        "ldr r12, [r3]",
        *S.mm("r0", RING_MAGIC),
        "cmp r12, r0",
        "bne ev_done",
        "ldr r0, [r3, #4]",                  # event count
        "cmp r0, #%d" % EVENT_MAX_COUNT,
        "bhs ev_done",
        "add r12, r3, #0x10",
        "add r12, r12, r0, lsl #3",
        "ldr r1, [sp]",                      # saved event id
        "str r1, [r12]",
        "ldr r1, [sp, #4]",                  # saved arg
        "str r1, [r12, #4]",
        "adds r0, #1",
        "str r0, [r3, #4]",
        "ldr r1, [r3, #0xc]",
        "adds r1, #1",
        "str r1, [r3, #0xc]",
        # request one loader reload/log on the next UI iteration
        *S.mm("r3", GUARD_VA),
        "movs r0, #0",
        "str r0, [r3]",
        "ev_done:",
        "pop {r0-r3, r4, lr}",
        f"bl #{EVENT_TARGET:#x}",
        "bx lr",
    ]
    return S.fix_external_bls(
        S.assemble(src, EVENT_VA, "event stub"), EVENT_VA, [EVENT_TARGET])


def build_state_stub() -> bytes:
    src = [
        # Entered via BL from a call site of 0x840EFA7A. r0 = state pointer.
        "push {r0-r3, r4, lr}",
        *S.mm("r3", RING_VA),
        "ldr r12, [r3]",
        *S.mm("r0", RING_MAGIC),
        "cmp r12, r0",
        "bne st_done",
        "ldr r0, [r3, #8]",                  # state count
        "cmp r0, #%d" % STATE_MAX_COUNT,
        "bhs st_done",
        "movw r4, #%d" % STATE_REC,
        "mul r12, r0, r4",                   # r12 = count * record size
        "movw r4, #0x210",
        "add r4, r4, r3",                    # r4 = ring + 0x210
        "add r12, r12, r4",                  # r12 = state slot
        "str r0, [r12]",                     # seq
        "ldr r0, [sp]",                      # state pointer
        "add r12, #4",
        "movs r4, #%d" % (STATE_BYTES // 4),
        "st_copy:",
        "ldr r1, [r0], #4",
        "str r1, [r12], #4",
        "subs r4, #1",
        "bne st_copy",
        "ldr r0, [r3, #8]",
        "adds r0, #1",
        "str r0, [r3, #8]",
        "ldr r1, [r3, #0xc]",
        "adds r1, #1",
        "str r1, [r3, #0xc]",
        *S.mm("r3", GUARD_VA),
        "movs r0, #0",
        "str r0, [r3]",
        "st_done:",
        "pop {r0-r3, r4, lr}",
        f"bl #{STATE_TARGET:#x}",
        "bx lr",
    ]
    return S.fix_external_bls(
        S.assemble(src, STATE_VA, "state stub"), STATE_VA, [STATE_TARGET])


def build_log() -> bytes:
    src = [
        "push {r4-r7, lr}",
        "sub sp, #0x40",
        "mov r7, r0",                        # source
        "mov r6, r1",                        # length
        *S.mm("r0", PLUGIN_LOAD + PATH_OFF),
        "add r1, sp, #0x2c",
        "add r2, sp, #0x30",
        f"bl #{FS_PARSE:#x}",
        "movs r0, #1",                       # write mode
        "str r0, [sp]",
        "movs r0, #0",
        "str r0, [sp, #4]",
        "ldr r0, [sp, #0x2c]",
        "add r1, sp, #0x24",
        "ldr r2, [sp, #0x30]",
        "movs r3, #1",
        f"bl #{FS_OPEN:#x}",
        "cmp r0, #0",
        "bne log_done",
        "movs r0, #0",
        "str r0, [sp]",
        "str r0, [sp, #4]",
        "ldr r0, [sp, #0x24]",
        "mov r1, r7",
        "mov r2, r6",
        "add r3, sp, #0x20",
        f"bl #{FS_WRITE:#x}",
        "ldr r0, [sp, #0x24]",
        "movs r1, #0",
        f"bl #{FS_CLOSE:#x}",
        f"bl #{FS_FLUSH:#x}",
        "log_done:",
        "add sp, #0x40",
        "pop {r4-r7, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, LOG_VA, "event log"), LOG_VA,
        [FS_PARSE, FS_OPEN, FS_WRITE, FS_CLOSE, FS_FLUSH])


def build_sync() -> bytes:
    src = [
        "push {r4-r7, lr}",
        *S.mm("r0", PLUGIN_LOAD), *S.mm("r1", PLUGIN_SIZE),
        *S.mm("r12", DCACHE_CLEAN), "blx r12",
        *S.mm("r0", EVENT_HOOK & ~0x3F), "movs r1, #0x80",
        *S.mm("r12", DCACHE_CLEAN), "blx r12",
        *S.mm("r0", STATE_HOOK1 & ~0x3F), "movs r1, #0x80",
        *S.mm("r12", DCACHE_CLEAN), "blx r12",
        *S.mm("r0", STATE_HOOK2 & ~0x3F), "movs r1, #0x80",
        *S.mm("r12", DCACHE_CLEAN), "blx r12",
        *S.mm("r0", LIVE_HOOK & ~0x3F), "movs r1, #0x80",
        *S.mm("r12", DCACHE_CLEAN), "blx r12",
        *S.mm("r0", STILL_HOOK & ~0x3F), "movs r1, #0x80",
        *S.mm("r12", DCACHE_CLEAN), "blx r12",
        *S.mm("r0", UI_HOOK & ~0x3F), "movs r1, #0x80",
        *S.mm("r12", DCACHE_CLEAN), "blx r12",
        *S.mm("r0", RING_VA), *S.mm("r1", RING_WRITE_BYTES),
        *S.mm("r12", DCACHE_CLEAN), "blx r12",
        *S.mm("r12", HELPER_VA), "blx r12",
        "pop {r4-r7, pc}",
    ]
    return S.assemble(src, SYNC_VA, "event sync")


def build_helper() -> bytes:
    src = """
        mov r0, #0
        mcr p15, 0, r0, c7, c1, 0
        mcr p15, 0, r0, c7, c1, 6
        mcr p15, 0, r0, c7, c10, 4
        mcr p15, 0, r0, c7, c5, 4
        bx lr
    """
    return S.assemble_arm(src, HELPER_VA, "event helper")


def build_installer(new_event_bl: int, new_state1_bl: int,
                    new_state2_bl: int) -> bytes:
    src = [
        "push {r4-r11, lr}",
        "sub sp, #0x20",
        *S.mm("r4", RING_VA),
        "ldr r0, [r4]",
        *S.mm("r1", RING_MAGIC),
        "cmp r0, r1",
        "beq have_ring",
        # first load: initialize the ring, no log yet
        "str r1, [r4]",
        "movs r0, #0",
        "str r0, [r4, #4]",
        "str r0, [r4, #8]",
        "str r0, [r4, #0xc]",
        "b install",
        "have_ring:",
        # Flush only when there is something to write.
        "ldr r0, [r4, #0xc]",
        "cbz r0, install",
        *S.mm("r5", LOWBUF),
        "mov r6, r4",
        "mov r7, r5",
        "movw r0, #%d" % (RING_WRITE_BYTES // 4),
        "copy_ring:",
        "ldr r1, [r6], #4",
        "str r1, [r7], #4",
        "subs r0, #1",
        "bne copy_ring",
        "mov r0, r5",
        "movw r1, #%d" % RING_WRITE_BYTES,
        f"bl #{LOG_VA:#x}",
        "install:",
        # Restore stale LUT/UI hooks left by the 24-in-1 or diagnostic plugins.
        # The new plugin image may overwrite the old stub code, so these MUST
        # be put back before live view/photo/UI runs.
        *S.mm("r4", LIVE_HOOK),
        "ldr r0, [r4]",
        *S.mm("r1", LIVE_STALE_WORD),
        "cmp r0, r1",
        "bne clean_live_done",
        *S.mm("r1", LIVE_ORIG_WORD),
        "str r1, [r4]",
        "clean_live_done:",
        *S.mm("r4", STILL_HOOK),
        "ldr r0, [r4]",
        *S.mm("r1", STILL_STALE_WORD),
        "cmp r0, r1",
        "bne clean_still_done",
        *S.mm("r1", STILL_ORIG_WORD),
        "str r1, [r4]",
        "clean_still_done:",
        *S.mm("r4", UI_HOOK),
        "ldr r0, [r4]",
        *S.mm("r1", UI_STALE_WORDS[0]),
        "cmp r0, r1",
        "beq clean_ui",
        *S.mm("r1", UI_STALE_WORDS[1]),
        "cmp r0, r1",
        "bne clean_ui_done",
        "clean_ui:",
        *S.mm("r1", UI_ORIG_WORD),
        "str r1, [r4]",
        "clean_ui_done:",
        # event hook: original -> new, or already new -> keep
        *S.mm("r4", EVENT_HOOK),
        "ldr r0, [r4]",
        *S.mm("r1", EVENT_ORIG_WORD),
        "cmp r0, r1",
        "beq patch_event",
        *S.mm("r1", EVENT_OLD_WORDS[0]),
        "cmp r0, r1",
        "beq patch_event",
        *S.mm("r1", new_event_bl),
        "cmp r0, r1",
        "beq patch_state1",
        "b done",
        "patch_event:",
        *S.mm("r1", new_event_bl),
        "str r1, [r4]",
        "patch_state1:",
        # state hook 1
        *S.mm("r4", STATE_HOOK1),
        "ldr r0, [r4]",
        *S.mm("r1", STATE_ORIG1_WORD),
        "cmp r0, r1",
        "beq do_state1",
        *S.mm("r1", STATE_OLD1_WORDS[0]),
        "cmp r0, r1",
        "beq do_state1",
        *S.mm("r1", new_state1_bl),
        "cmp r0, r1",
        "beq patch_state2",
        "b done",
        "do_state1:",
        *S.mm("r1", new_state1_bl),
        "str r1, [r4]",
        "patch_state2:",
        # state hook 2
        *S.mm("r4", STATE_HOOK2),
        "ldr r0, [r4]",
        *S.mm("r1", STATE_ORIG2_WORD),
        "cmp r0, r1",
        "beq do_state2",
        *S.mm("r1", STATE_OLD2_WORDS[0]),
        "cmp r0, r1",
        "beq do_state2",
        *S.mm("r1", new_state2_bl),
        "cmp r0, r1",
        "beq sync",
        "b done",
        "do_state2:",
        *S.mm("r1", new_state2_bl),
        "str r1, [r4]",
        "sync:",
        f"bl #{SYNC_VA:#x}",
        "done:",
        "add sp, #0x20",
        "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, INST_VA, "event installer"), INST_VA, [LOG_VA, SYNC_VA])


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    # Ring must be inside the 0x847D3000 page proven by the selector LOG_BUF,
    # and must not collide with the toggle stock buffer at 0x847D4000.
    assert RING_VA == 0x847D3000, hex(RING_VA)
    assert RING_VA + RING_WRITE_BYTES <= 0x847D4000,         (hex(RING_VA), hex(RING_WRITE_BYTES))
    new_event = S.assemble([f"bl #{EVENT_VA:#x}"], EVENT_HOOK, "event hook")
    new_state1 = S.assemble([f"bl #{STATE_VA:#x}"], STATE_HOOK1, "state hook 1")
    new_state2 = S.assemble([f"bl #{STATE_VA:#x}"], STATE_HOOK2, "state hook 2")
    assert len(new_event) == 4 and len(new_state1) == 4 and len(new_state2) == 4
    new_event_bl = struct.unpack("<I", new_event)[0]
    new_state1_bl = struct.unpack("<I", new_state1)[0]
    new_state2_bl = struct.unpack("<I", new_state2)[0]

    event = build_event_stub()
    state = build_state_stub()
    logfn = build_log()
    sync = build_sync()
    helper = build_helper()
    inst = build_installer(new_event_bl, new_state1_bl, new_state2_bl)

    assert len(event) <= EVENT_MAX, hex(len(event))
    assert len(state) <= STATE_MAX, hex(len(state))
    assert len(logfn) <= LOG_MAX, hex(len(logfn))
    assert len(sync) <= SYNC_MAX, hex(len(sync))
    assert len(helper) <= 0x40, hex(len(helper))
    assert len(inst) <= INST_MAX, hex(len(inst))

    blob = bytearray(PLUGIN_SIZE)
    blob[INST_OFF:INST_OFF + len(inst)] = inst
    blob[LOG_OFF:LOG_OFF + len(logfn)] = logfn
    blob[SYNC_OFF:SYNC_OFF + len(sync)] = sync
    blob[EVENT_OFF:EVENT_OFF + len(event)] = event
    blob[STATE_OFF:STATE_OFF + len(state)] = state
    blob[PATH_OFF:PATH_OFF + len(PATH_ACT)] = PATH_ACT
    blob[HELPER_OFF:HELPER_OFF + len(helper)] = helper

    assert INST_OFF + len(inst) <= LOG_OFF
    assert LOG_OFF + len(logfn) <= SYNC_OFF
    assert SYNC_OFF + len(sync) <= EVENT_OFF
    assert EVENT_OFF + len(event) <= STATE_OFF
    assert STATE_OFF + len(state) <= PATH_OFF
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
        "event_hook": hex(EVENT_HOOK), "event_target": hex(EVENT_TARGET),
        "event_orig": hex(EVENT_ORIG_WORD), "event_old": [hex(x) for x in EVENT_OLD_WORDS],
        "event_new_bl": hex(new_event_bl),
        "state_hook1": hex(STATE_HOOK1), "state_orig1": hex(STATE_ORIG1_WORD),
        "state_old1": [hex(x) for x in STATE_OLD1_WORDS],
        "state_hook2": hex(STATE_HOOK2), "state_orig2": hex(STATE_ORIG2_WORD),
        "state_old2": [hex(x) for x in STATE_OLD2_WORDS],
        "state_new_bl1": hex(new_state1_bl),
        "state_new_bl2": hex(new_state2_bl),
        "state_target": hex(STATE_TARGET),
        "live_hook": hex(LIVE_HOOK), "live_orig": hex(LIVE_ORIG_WORD),
        "live_stale": hex(LIVE_STALE_WORD),
        "still_hook": hex(STILL_HOOK), "still_orig": hex(STILL_ORIG_WORD),
        "still_stale": hex(STILL_STALE_WORD),
        "ui_hook": hex(UI_HOOK), "ui_orig": hex(UI_ORIG_WORD),
        "ui_stale": [hex(x) for x in UI_STALE_WORDS],
        "ring_va": hex(RING_VA), "ring_magic": hex(RING_MAGIC),
        "ring_bytes": RING_WRITE_BYTES, "ring_expected": RING_EXPECTED,
        "path": PATH_ACT.decode("latin1"),
        "installer_len": len(inst), "log_len": len(logfn),
        "sync_len": len(sync), "event_len": len(event),
        "state_len": len(state),
        "layout": {"inst": hex(INST_OFF), "log": hex(LOG_OFF),
                   "sync": hex(SYNC_OFF), "event": hex(EVENT_OFF),
                   "state": hex(STATE_OFF), "path": hex(PATH_OFF),
                   "helper": hex(HELPER_OFF)},
    }
    open(REPORT, "w", encoding="utf-8").write(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    print("built", OUT)


if __name__ == "__main__":
    main()
