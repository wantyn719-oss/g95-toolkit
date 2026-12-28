#!/usr/bin/env python3
"""Build the G95 LUT selector + Playback-toggle plugin.

Same LUT selector installer as v1 (A:\\G95LUT.BIN -> site1 hook), plus a
second postboot1 UI hook at 0x847F0034. The UI hook watches the Playback
parameter event 0x6D101 and flips a RAM flag. The site1 stub reads that flag:

  flag=1  -> write the packed Velvia/custom table (current selector behaviour)
  flag=0  -> restore the stock LUT section captured on the first hook call

The stock section is captured once (0xB78 bytes) before the first custom
write, so OFF returns to the camera's own LUT rather than leaving the custom
table behind. The UI hot path only writes RAM: no FS, no code patching.

First 0x6D101 after install is treated as the load Playback and forces ON
(no visible toggle); later Playback presses alternate OFF/ON.

Layout (plugin load 0x847D0000, 128 KiB window):
  0x020 selector installer (reused from g95_lut_selector_build)
  0x3C0 selector log
  0x460 selector sync
  0x4E0 selector trampoline -> stub at 0x847D0600
  0x5A0 A:\\G95LUT.BIN / A:\\G95LOG.TXT
  0x5E0 cache helper
  0x600 toggle stub (stock save/restore + custom write)
  0x7E0 UI event trampoline (0x847F0034 -> toggle flag)
  0x840 entry wrapper: selector installer + UI hook install + state init
  0x940 cache sync for the UI hook / site1 trampoline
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

OUT_DIR = os.environ.get("G95_TOG_OUTDIR",
                         os.path.join(BASE, "archive/experiments/lut_toggle"))
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "lut_toggle_report.json")

PLUGIN_LOAD = S.PLUGIN_LOAD
HDR = S.HDR
INST_OFF = S.INST_OFF
LOG_OFF = S.LOG_OFF
SYNC_OFF = S.SYNC_OFF
TRAMP_OFF = S.TRAMP_OFF
PATH_OFF = S.PATH_OFF
HELPER_OFF = S.HELPER_OFF

STUB_OFF = 0x600
STUB_MAX = 0x1E0
EVT_TRAMP_OFF = 0x7E0
EVT_TRAMP_MAX = 0x60
WRAP_OFF = 0x840
WRAP_MAX = 0x100
EVT_SYNC_OFF = 0x940
EVT_SYNC_MAX = 0xA0
PLUGIN_SIZE = 0x1000

INST_VA = PLUGIN_LOAD + INST_OFF
LOG_VA = PLUGIN_LOAD + LOG_OFF
SYNC_VA = PLUGIN_LOAD + SYNC_OFF
STUB_VA = PLUGIN_LOAD + STUB_OFF
EVT_TRAMP_VA = S.TRAMP_VA + 0x80                   # 0x847C0F80
WRAP_VA = PLUGIN_LOAD + WRAP_OFF
EVT_SYNC_VA = PLUGIN_LOAD + EVT_SYNC_OFF

STOCK_VA = 0x847D4000
TG_FLAG = 0x847C0D98
TG_INIT = 0x847C0D9C
TG_SAVED = 0x847C0E04
TG_MAGIC = 0x847C0E0C
# TOG1 for the flags=5 build, TOG2 for flags=7: a plugin swap must invalidate
# the previous FLAG/INIT/SAVED/STOCK state instead of inheriting it.
TG_MAGIC_VAL = 0x31474F54 if S.LUT_FLAGS == 5 else 0x32474F54
TG_TRIGGER = 0x6D101

EVT_HOOK_VA = 0x847F0034
EVT_HOOK_ORIG = 0x22149905
STOCK_BYTES = 0xB78
STOCK_WORDS = STOCK_BYTES // 4                     # 0x2DE


def build_sel_tramp() -> bytes:
    src = [
        "push {r0-r3, lr}",
        *S.mm("r12", STUB_VA + 1),
        "blx r12",
        "pop {r0-r3, lr}",
        f"b.w #{S.ORIG_RT:#x}",
    ]
    return S.assemble(src, S.TRAMP_VA, "toggle selector trampoline")


def build_stub() -> bytes:
    src = [
        "push {r0-r7, lr}",
        "mov r4, r0",
        *S.mm("r5", TG_SAVED),
        "ldr r0, [r5]",
        "cmp r0, #0",
        "bne tg_check_flag",
        # First call: capture the camera's own LUT section before overwriting.
        *S.mm("r6", STOCK_VA),
        "mov r0, r4",
        "mov r1, r6",
        "movw r2, #0x02de",
        "tg_save:",
        "ldr r3, [r0], #4",
        "str r3, [r1], #4",
        "subs r2, #1",
        "bne tg_save",
        "movs r0, #1",
        "str r0, [r5]",
        "b tg_apply",
        "tg_check_flag:",
        *S.mm("r5", TG_FLAG),
        "ldr r0, [r5]",
        "cmp r0, #0",
        "bne tg_apply",
        # OFF: put the stock section back, then let the original commit run.
        *S.mm("r6", STOCK_VA),
        "mov r0, r4",
        "mov r1, r6",
        "movw r2, #0x02de",
        "tg_restore:",
        "ldr r3, [r1], #4",
        "str r3, [r0], #4",
        "subs r2, #1",
        "bne tg_restore",
        "b tg_done",
        "tg_apply:",
        "movs r1, #%d" % S.LUT_FLAGS,
        "strb r1, [r4, #4]",
        "movs r1, #0",
        "strh r1, [r4, #6]",
        "movs r1, #7",
        "str r1, [r4, #8]",
        *S.mm("r1", S.LUT_VA),
        "adds r0, r4, #0xc",
        "movw r2, #729",
        "tg_copy:",
        "ldr r3, [r1], #4",
        "str r3, [r0], #4",
        "subs r2, #1",
        "bne tg_copy",
        "movw r3, #0x0001",
        "movt r3, #0x4c00",
        "str r3, [r0]",
        "movw r3, #0x5800",
        "movt r3, #0x4c33",
        "str r3, [r0, #4]",
        *S.mm("r5", S.COUNT_SLOT),
        "ldr r6, [r5]",
        "adds r6, #1",
        "str r6, [r5]",
        "ldrb r6, [r4]",
        *S.mm("r7", S.UNIT_SLOT),
        "strb r6, [r7]",
        "tg_done:",
        "pop {r0-r7, pc}",
    ]
    return S.assemble(src, STUB_VA, "toggle stub")


def build_evt_tramp() -> bytes:
    src = [
        # Entered via BL from 0x847F0034; caller sp+0x14 = event pointer.
        "push {r0, r3, lr}",
        "ldr r1, [sp, #0x20]",
        "cbz r1, tg_evt_done",
        "ldr r2, [r1, #8]",                  # event type
        *S.mm("r0", TG_TRIGGER),
        "cmp r2, r0",
        "bne tg_evt_done",
        *S.mm("r3", TG_INIT),
        "ldr r0, [r3]",
        "cmp r0, #0",
        "bne tg_evt_toggle",
        "movs r0, #1",
        "str r0, [r3]",                      # first event: init done
        *S.mm("r3", TG_FLAG),
        "movs r0, #1",
        "str r0, [r3]",                      # force LUT ON
        "b tg_evt_done",
        "tg_evt_toggle:",
        *S.mm("r3", TG_FLAG),
        "ldr r0, [r3]",
        "eors r0, r0, #1",
        "str r0, [r3]",
        "tg_evt_done:",
        "ldr r1, [sp, #0x20]",               # restore caller r1/r2
        "movs r2, #0x14",
        "pop {r0, r3, pc}",                  # returns to 0x47F0038
    ]
    return S.assemble(src, EVT_TRAMP_VA, "toggle event trampoline")


def build_wrap(evt_bl_word: int) -> bytes:
    src = [
        "push {r4-r11, lr}",
        f"bl #{INST_VA:#x}",                 # selector installer
        # First load after power-up: LUT ON, event skip not yet consumed.
        *S.mm("r4", TG_MAGIC),
        "ldr r0, [r4]",
        *S.mm("r1", TG_MAGIC_VAL),
        "cmp r0, r1",
        "beq tg_have_state",
        "str r1, [r4]",
        *S.mm("r4", TG_FLAG),
        "movs r0, #1",
        "str r0, [r4]",
        *S.mm("r4", TG_INIT),
        "movs r0, #0",
        "str r0, [r4]",
        *S.mm("r4", TG_SAVED),
        "str r0, [r4]",
        "tg_have_state:",
        # Install the UI hook only from its stock word; never overwrite an
        # unknown hook left by another diagnostic plugin.
        *S.mm("r4", EVT_HOOK_VA),
        "ldr r0, [r4]",
        *S.mm("r1", EVT_HOOK_ORIG),
        "cmp r0, r1",
        "beq tg_evt_install",
        *S.mm("r1", evt_bl_word),
        "cmp r0, r1",
        "beq tg_evt_done",
        "b tg_evt_done",
        "tg_evt_install:",
        *S.mm("r5", EVT_TRAMP_VA),
        *S.mm("r6", PLUGIN_LOAD + EVT_TRAMP_OFF),
        "movs r0, #0x18",                    # 0x60 bytes / 4
        "tg_evt_copy:",
        "ldr r1, [r6], #4",
        "str r1, [r5], #4",
        "subs r0, #1",
        "bne tg_evt_copy",
        *S.mm("r4", EVT_HOOK_VA),
        *S.mm("r1", evt_bl_word),
        "str r1, [r4]",
        "tg_evt_done:",
        f"bl #{EVT_SYNC_VA:#x}",
        "pop {r4-r11, pc}",
    ]
    return S.assemble(src, WRAP_VA, "toggle wrapper")


def build_evt_sync() -> bytes:
    src = [
        "push {r4-r7, lr}",
        *S.mm("r0", PLUGIN_LOAD), *S.mm("r1", PLUGIN_SIZE),
        *S.mm("r12", S.DCACHE_CLEAN), "blx r12",
        *S.mm("r0", S.TRAMP_VA), "movs r1, #0x40",
        *S.mm("r12", S.DCACHE_CLEAN), "blx r12",
        *S.mm("r0", S.HOOK_VA & ~0x3F), "movs r1, #0x80",
        *S.mm("r12", S.DCACHE_CLEAN), "blx r12",
        *S.mm("r0", EVT_TRAMP_VA), "movs r1, #0x60",
        *S.mm("r12", S.DCACHE_CLEAN), "blx r12",
        *S.mm("r0", EVT_HOOK_VA & ~0x3F), "movs r1, #0x80",
        *S.mm("r12", S.DCACHE_CLEAN), "blx r12",
        *S.mm("r12", S.HELPER_VA), "blx r12",
        "pop {r4-r7, pc}",
    ]
    return S.assemble(src, EVT_SYNC_VA, "toggle sync")


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)

    sel_bl = S.assemble([f"bl #{S.TRAMP_VA:#x}"], S.HOOK_VA, "site1 hook bl")
    evt_bl = S.assemble([f"bl #{EVT_TRAMP_VA:#x}"], EVT_HOOK_VA, "ui hook bl")
    assert len(sel_bl) == 4 and len(evt_bl) == 4
    sel_bl_word = struct.unpack("<I", sel_bl)[0]
    evt_bl_word = struct.unpack("<I", evt_bl)[0]

    sel_tramp = build_sel_tramp()
    stub = build_stub()
    evt_tramp = build_evt_tramp()
    wrap = S.fix_external_bls(build_wrap(evt_bl_word), WRAP_VA,
                              [INST_VA, EVT_SYNC_VA])
    evt_sync = build_evt_sync()

    sel_inst = S.fix_external_bls(
        S.build_installer(sel_bl_word), INST_VA,
        [S.FS_PARSE, S.FS_OPEN, S.FS_READ, S.FS_CLOSE, SYNC_VA, LOG_VA])
    sel_log = S.fix_external_bls(
        S.build_log(), LOG_VA,
        [S.FS_PARSE, S.FS_OPEN, S.FS_WRITE, S.FS_CLOSE, S.FS_FLUSH])
    sel_sync = S.build_sync()
    helper = S.build_helper()

    assert len(sel_tramp) <= 0x14, hex(len(sel_tramp))
    assert len(stub) <= STUB_MAX, hex(len(stub))
    assert len(evt_tramp) <= EVT_TRAMP_MAX, hex(len(evt_tramp))
    assert len(wrap) <= WRAP_MAX, hex(len(wrap))
    assert len(evt_sync) <= EVT_SYNC_MAX, hex(len(evt_sync))
    assert len(sel_inst) <= S.INST_MAX, hex(len(sel_inst))
    assert len(sel_log) <= S.LOG_MAX, hex(len(sel_log))
    assert len(sel_sync) <= S.SYNC_MAX, hex(len(sel_sync))
    assert len(helper) <= 0x20, hex(len(helper))

    blob = bytearray(PLUGIN_SIZE)
    blob[INST_OFF:INST_OFF + len(sel_inst)] = sel_inst
    blob[LOG_OFF:LOG_OFF + len(sel_log)] = sel_log
    blob[SYNC_OFF:SYNC_OFF + len(sel_sync)] = sel_sync
    blob[TRAMP_OFF:TRAMP_OFF + len(sel_tramp)] = sel_tramp
    blob[PATH_OFF:PATH_OFF + len(S.PATH_LUT)] = S.PATH_LUT
    off = PATH_OFF + len(S.PATH_LUT)
    blob[off:off + len(S.PATH_LOG)] = S.PATH_LOG
    blob[HELPER_OFF:HELPER_OFF + len(helper)] = helper
    blob[STUB_OFF:STUB_OFF + len(stub)] = stub
    blob[EVT_TRAMP_OFF:EVT_TRAMP_OFF + len(evt_tramp)] = evt_tramp
    blob[WRAP_OFF:WRAP_OFF + len(wrap)] = wrap
    blob[EVT_SYNC_OFF:EVT_SYNC_OFF + len(evt_sync)] = evt_sync

    assert INST_OFF + len(sel_inst) <= LOG_OFF
    assert LOG_OFF + len(sel_log) <= SYNC_OFF
    assert SYNC_OFF + len(sel_sync) <= TRAMP_OFF
    assert TRAMP_OFF + len(sel_tramp) <= PATH_OFF
    assert PATH_OFF + len(S.PATH_LUT) + len(S.PATH_LOG) <= HELPER_OFF
    assert HELPER_OFF + len(helper) <= STUB_OFF
    assert STUB_OFF + len(stub) <= EVT_TRAMP_OFF
    assert EVT_TRAMP_OFF + len(evt_tramp) <= WRAP_OFF
    assert WRAP_OFF + len(wrap) <= EVT_SYNC_OFF
    assert EVT_SYNC_OFF + len(evt_sync) <= PLUGIN_SIZE

    hdr = bytearray(HDR)
    hdr[0:4] = b"G95P"
    struct.pack_into("<HHIIIIII", hdr, 4, 1, HDR, PLUGIN_SIZE, WRAP_OFF,
                     PLUGIN_LOAD, 0, 1, 1)
    blob[0:HDR] = hdr
    crc = S.crc32_bitwise(bytes(blob))
    assert crc == (zlib.crc32(bytes(blob)) & 0xFFFFFFFF)
    struct.pack_into("<I", blob, 0x14, crc)
    check = bytearray(blob)
    struct.pack_into("<I", check, 0x14, 0)
    assert S.crc32_bitwise(bytes(check)) == crc
    open(OUT, "wb").write(bytes(blob))

    rep = {
        "plugin": OUT, "size": PLUGIN_SIZE,
        "sha256": hashlib.sha256(bytes(blob)).hexdigest(),
        "entry": hex(WRAP_OFF),
        "flags": S.LUT_FLAGS,
        "site1_hook_va": hex(S.HOOK_VA),
        "site1_hook_orig": hex(S.HOOK_ORIG),
        "site1_new_bl": sel_bl.hex(), "site1_bl_word": hex(sel_bl_word),
        "ui_hook_va": hex(EVT_HOOK_VA), "ui_hook_orig": hex(EVT_HOOK_ORIG),
        "ui_new_bl": evt_bl.hex(), "ui_bl_word": hex(evt_bl_word),
        "trigger_type": hex(TG_TRIGGER),
        "slots": {"flag": hex(TG_FLAG), "init": hex(TG_INIT),
                  "saved": hex(TG_SAVED), "magic": hex(TG_MAGIC),
                  "magic_value": hex(TG_MAGIC_VAL)},
        "stock_va": hex(STOCK_VA), "stock_bytes": hex(STOCK_BYTES),
        "selector_tramp_va": hex(S.TRAMP_VA),
        "ui_tramp_va": hex(EVT_TRAMP_VA),
        "wrap_va": hex(WRAP_VA), "evt_sync_va": hex(EVT_SYNC_VA),
        "lengths": {"selector_inst": len(sel_inst), "selector_log": len(sel_log),
                    "selector_sync": len(sel_sync), "selector_tramp": len(sel_tramp),
                    "stub": len(stub), "ui_tramp": len(evt_tramp),
                    "wrap": len(wrap), "ui_sync": len(evt_sync),
                    "helper": len(helper)},
        "layout": {"inst": hex(INST_OFF), "log": hex(LOG_OFF),
                   "sync": hex(SYNC_OFF), "tramp": hex(TRAMP_OFF),
                   "paths": hex(PATH_OFF), "helper": hex(HELPER_OFF),
                   "stub": hex(STUB_OFF), "ui_tramp": hex(EVT_TRAMP_OFF),
                   "wrap": hex(WRAP_OFF), "ui_sync": hex(EVT_SYNC_OFF)},
        "paths": [S.PATH_LUT.decode("latin1"), S.PATH_LOG.decode("latin1")],
    }
    open(REPORT, "w", encoding="utf-8").write(json.dumps(rep, indent=2))
    print(json.dumps(rep, indent=2))
    print("built", OUT)


if __name__ == "__main__":
    main()
