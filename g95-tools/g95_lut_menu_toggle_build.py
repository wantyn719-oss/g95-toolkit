#!/usr/bin/env python3
"""Build the MENU-intercepted LUT toggle.

Control-layer proof:
  key-scan call 0x83F78EF6 -> trampoline
    - call the original key scan (NOVA order)
    - read ks[0] = 0x06258348
    - MENU = bit 0x10 in ks[0]/ks[1]
    - rising edge: toggle TG_FLAG; clear 0x10 so the stock menu does not open
  site1 live/still stub (already hardware-proven) applies/restores the LUT
  from TG_FLAG.

No OSD yet. This proves MENU interception + stock-menu suppression + LUT
ON/OFF. The look list is the next layer.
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
import g95_lut_toggle_build as T                                  # noqa: E402

OUT_DIR = os.environ.get("G95_MENU_TOGGLE_OUTDIR",
                         os.path.join(BASE, "archive", "experiments", "lut_menu_toggle"))
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "lut_menu_toggle_report.json")

KEYSCAN_SITE = A.program_link_to_runtime(0x040F8EF6)
KEYSCAN_ORIG = 0xFE84F177
KEYSCAN_TARGET = A.program_link_to_runtime(0x04270C02)
KEY_TRAMP_VA = T.EVT_TRAMP_VA
KEY_TRAMP_OFF = T.EVT_TRAMP_OFF
MENU_BIT = 0x10

# Known stale hooks from the 24-in-1 / earlier probes.
LIVE_HOOK = A.program_link_to_runtime(0x041DC506)
LIVE_ORIG = 0xFB37F7FF
LIVE_STALE = 0xF4FBF364
STILL_HOOK = A.program_link_to_runtime(0x041DC99E)
STILL_ORIG = 0xB8EBF7FF
STILL_STALE = 0xB2CFF364
UI_HOOK = 0x847F0034
UI_ORIG = 0x22149905
UI_STALE = (0xFFA4F7D0, 0xFF64F7D0)
EVENT_HOOK = A.program_link_to_runtime(0x0445AF82)
EVENT_ORIG = 0xFC51F7FF
EVENT_STALE = (0xF28DF0F5, 0xF2BDF0F5)


def build_key_tramp() -> bytes:
    src = [
        "push {r4, lr}",
        "movs r0, #0",
        f"bl #{KEYSCAN_TARGET:#x}",          # NOVA: original scan first
        *S.mm("r4", 0x06258348),
        "ldr r0, [r4]",
        "tst r0, #0x%02x" % MENU_BIT,
        "beq key_release",
        *S.mm("r1", T.TG_INIT),              # reused as MENU_DOWN
        "ldr r2, [r1]",
        "cbnz r2, key_clear",
        # rising edge: toggle the LUT flag
        *S.mm("r2", T.TG_FLAG),
        "ldr r3, [r2]",
        "eors r3, r3, #1",
        "str r3, [r2]",
        "movs r2, #1",
        "str r2, [r1]",
        "key_clear:",
        # hide MENU from the stock UI
        "bic r0, r0, #0x%02x" % MENU_BIT,
        "str r0, [r4]",
        "ldr r1, [r4, #4]",
        "bic r1, r1, #0x%02x" % MENU_BIT,
        "str r1, [r4, #4]",
        "b key_done",
        "key_release:",
        *S.mm("r1", T.TG_INIT),
        "movs r2, #0",
        "str r2, [r1]",
        "key_done:",
        "pop {r4, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, KEY_TRAMP_VA, "menu key trampoline"),
        KEY_TRAMP_VA, [KEYSCAN_TARGET])


def build_wrap(key_bl_word: int) -> bytes:
    src = [
        "push {r4-r11, lr}",
        # Restore known stale hooks before the selector installer checks site1.
        *S.mm("r4", LIVE_HOOK), "ldr r0, [r4]",
        *S.mm("r1", LIVE_STALE), "cmp r0, r1", "bne mt_live",
        *S.mm("r1", LIVE_ORIG), "str r1, [r4]",
        "mt_live:",
        *S.mm("r4", STILL_HOOK), "ldr r0, [r4]",
        *S.mm("r1", STILL_STALE), "cmp r0, r1", "bne mt_still",
        *S.mm("r1", STILL_ORIG), "str r1, [r4]",
        "mt_still:",
        *S.mm("r4", UI_HOOK), "ldr r0, [r4]",
        *S.mm("r1", UI_STALE[0]), "cmp r0, r1", "beq mt_ui",
        *S.mm("r1", UI_STALE[1]), "cmp r0, r1", "bne mt_ui_done",
        "mt_ui:", *S.mm("r1", UI_ORIG), "str r1, [r4]",
        "mt_ui_done:",
        *S.mm("r4", EVENT_HOOK), "ldr r0, [r4]",
        *S.mm("r1", EVENT_STALE[0]), "cmp r0, r1", "beq mt_ev",
        *S.mm("r1", EVENT_STALE[1]), "cmp r0, r1", "bne mt_ev_done",
        "mt_ev:", *S.mm("r1", EVENT_ORIG), "str r1, [r4]",
        "mt_ev_done:",
        # Selector installer: site1 live/still + stock capture machinery.
        f"bl #{T.INST_VA:#x}",
        # First load after power-up: LUT OFF, MENU not held.
        *S.mm("r4", T.TG_MAGIC),
        "ldr r0, [r4]",
        *S.mm("r1", T.TG_MAGIC_VAL),
        "cmp r0, r1",
        "beq mt_have_state",
        "str r1, [r4]",
        *S.mm("r4", T.TG_FLAG), "movs r0, #0", "str r0, [r4]",
        *S.mm("r4", T.TG_INIT), "str r0, [r4]",
        *S.mm("r4", T.TG_SAVED), "str r0, [r4]",
        "mt_have_state:",
        # Install the key-scan hook.
        *S.mm("r4", KEYSCAN_SITE), "ldr r0, [r4]",
        *S.mm("r1", KEYSCAN_ORIG), "cmp r0, r1", "beq mt_key_install",
        *S.mm("r1", key_bl_word), "cmp r0, r1", "beq mt_key_sync",
        "b mt_key_done",
        "mt_key_install:",
        *S.mm("r5", KEY_TRAMP_VA),
        *S.mm("r6", PLUGIN_LOAD + KEY_TRAMP_OFF),
        "movs r0, #0x18",                    # 0x60 / 4
        "mt_key_copy:",
        "ldr r1, [r6], #4",
        "str r1, [r5], #4",
        "subs r0, #1",
        "bne mt_key_copy",
        *S.mm("r4", KEYSCAN_SITE),
        *S.mm("r1", key_bl_word),
        "str r1, [r4]",
        "mt_key_sync:",
        f"bl #{T.EVT_SYNC_VA:#x}",
        "mt_key_done:",
        "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, T.WRAP_VA, "menu toggle wrapper"), T.WRAP_VA,
        [T.INST_VA, T.EVT_SYNC_VA])


def build_key_sync() -> bytes:
    src = [
        "push {r4-r7, lr}",
        *S.mm("r0", PLUGIN_LOAD), *S.mm("r1", T.PLUGIN_SIZE),
        *S.mm("r12", S.DCACHE_CLEAN), "blx r12",
        *S.mm("r0", S.TRAMP_VA), "movs r1, #0x60",
        *S.mm("r12", S.DCACHE_CLEAN), "blx r12",
        *S.mm("r0", S.HOOK_VA & ~0x3F), "movs r1, #0x80",
        *S.mm("r12", S.DCACHE_CLEAN), "blx r12",
        *S.mm("r0", KEY_TRAMP_VA), "movs r1, #0x60",
        *S.mm("r12", S.DCACHE_CLEAN), "blx r12",
        *S.mm("r0", KEYSCAN_SITE & ~0x3F), "movs r1, #0x80",
        *S.mm("r12", S.DCACHE_CLEAN), "blx r12",
        *S.mm("r0", LIVE_HOOK & ~0x3F), "movs r1, #0x80",
        *S.mm("r12", S.DCACHE_CLEAN), "blx r12",
        *S.mm("r0", STILL_HOOK & ~0x3F), "movs r1, #0x80",
        *S.mm("r12", S.DCACHE_CLEAN), "blx r12",
        *S.mm("r0", UI_HOOK & ~0x3F), "movs r1, #0x80",
        *S.mm("r12", S.DCACHE_CLEAN), "blx r12",
        *S.mm("r0", EVENT_HOOK & ~0x3F), "movs r1, #0x80",
        *S.mm("r12", S.DCACHE_CLEAN), "blx r12",
        *S.mm("r12", S.HELPER_VA), "blx r12",
        "pop {r4-r7, pc}",
    ]
    return S.assemble(src, T.EVT_SYNC_VA, "menu toggle sync")


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    sel_bl = S.assemble([f"bl #{S.TRAMP_VA:#x}"], S.HOOK_VA, "site1 hook bl")
    key_bl = S.assemble([f"bl #{KEY_TRAMP_VA:#x}"], KEYSCAN_SITE, "key hook bl")
    assert len(sel_bl) == 4 and len(key_bl) == 4
    sel_bl_word = struct.unpack("<I", sel_bl)[0]
    key_bl_word = struct.unpack("<I", key_bl)[0]

    sel_tramp = T.build_sel_tramp()
    stub = T.build_stub()
    key_tramp = build_key_tramp()
    wrap = build_wrap(key_bl_word)
    key_sync = build_key_sync()
    sel_inst = S.fix_external_bls(
        S.build_installer(sel_bl_word), T.INST_VA,
        [S.FS_PARSE, S.FS_OPEN, S.FS_READ, S.FS_CLOSE, T.SYNC_VA, T.LOG_VA])
    sel_log = S.fix_external_bls(
        S.build_log(), T.LOG_VA,
        [S.FS_PARSE, S.FS_OPEN, S.FS_WRITE, S.FS_CLOSE, S.FS_FLUSH])
    sel_sync = S.build_sync()
    helper = S.build_helper()

    assert len(sel_tramp) <= 0x14 and len(stub) <= T.STUB_MAX
    assert len(key_tramp) <= T.EVT_TRAMP_MAX, hex(len(key_tramp))
    assert len(wrap) <= T.WRAP_MAX, hex(len(wrap))
    assert len(key_sync) <= T.EVT_SYNC_MAX, hex(len(key_sync))
    assert len(sel_inst) <= S.INST_MAX and len(sel_log) <= S.LOG_MAX
    assert len(sel_sync) <= S.SYNC_MAX and len(helper) <= 0x20

    blob = bytearray(T.PLUGIN_SIZE)
    blob[T.INST_OFF:T.INST_OFF + len(sel_inst)] = sel_inst
    blob[T.LOG_OFF:T.LOG_OFF + len(sel_log)] = sel_log
    blob[T.SYNC_OFF:T.SYNC_OFF + len(sel_sync)] = sel_sync
    blob[T.TRAMP_OFF:T.TRAMP_OFF + len(sel_tramp)] = sel_tramp
    blob[T.PATH_OFF:T.PATH_OFF + len(S.PATH_LUT)] = S.PATH_LUT
    off = T.PATH_OFF + len(S.PATH_LUT)
    blob[off:off + len(S.PATH_LOG)] = S.PATH_LOG
    blob[T.HELPER_OFF:T.HELPER_OFF + len(helper)] = helper
    blob[T.STUB_OFF:T.STUB_OFF + len(stub)] = stub
    blob[T.EVT_TRAMP_OFF:T.EVT_TRAMP_OFF + len(key_tramp)] = key_tramp
    blob[T.WRAP_OFF:T.WRAP_OFF + len(wrap)] = wrap
    blob[T.EVT_SYNC_OFF:T.EVT_SYNC_OFF + len(key_sync)] = key_sync

    assert T.INST_OFF + len(sel_inst) <= T.LOG_OFF
    assert T.LOG_OFF + len(sel_log) <= T.SYNC_OFF
    assert T.SYNC_OFF + len(sel_sync) <= T.TRAMP_OFF
    assert T.TRAMP_OFF + len(sel_tramp) <= T.PATH_OFF
    assert T.PATH_OFF + len(S.PATH_LUT) + len(S.PATH_LOG) <= T.HELPER_OFF
    assert T.HELPER_OFF + len(helper) <= T.STUB_OFF
    assert T.STUB_OFF + len(stub) <= T.EVT_TRAMP_OFF
    assert T.EVT_TRAMP_OFF + len(key_tramp) <= T.WRAP_OFF
    assert T.WRAP_OFF + len(wrap) <= T.EVT_SYNC_OFF
    assert T.EVT_SYNC_OFF + len(key_sync) <= T.PLUGIN_SIZE

    hdr = bytearray(T.HDR)
    hdr[0:4] = b"G95P"
    struct.pack_into("<HHIIIIII", hdr, 4, 1, T.HDR, T.PLUGIN_SIZE, T.WRAP_OFF,
                     T.PLUGIN_LOAD, 0, 1, 1)
    blob[0:T.HDR] = hdr
    crc = S.crc32_bitwise(bytes(blob))
    assert crc == (zlib.crc32(bytes(blob)) & 0xFFFFFFFF)
    struct.pack_into("<I", blob, 0x14, crc)
    check = bytearray(blob)
    struct.pack_into("<I", check, 0x14, 0)
    assert S.crc32_bitwise(bytes(check)) == crc
    open(OUT, "wb").write(bytes(blob))

    rep = {
        "plugin": OUT, "size": T.PLUGIN_SIZE,
        "sha256": hashlib.sha256(bytes(blob)).hexdigest(),
        "flags": S.LUT_FLAGS, "entry": hex(T.WRAP_OFF),
        "keyscan_site": hex(KEYSCAN_SITE), "keyscan_orig": hex(KEYSCAN_ORIG),
        "key_new_bl": key_bl.hex(), "key_bl_word": hex(key_bl_word),
        "menu_bit": hex(MENU_BIT),
        "site1_hook": hex(S.HOOK_VA), "site1_new_bl": sel_bl.hex(),
        "key_tramp": hex(KEY_TRAMP_VA), "wrap": hex(T.WRAP_VA),
        "sync": hex(T.EVT_SYNC_VA),
        "slots": {"flag": hex(T.TG_FLAG), "menu_down": hex(T.TG_INIT),
                  "saved": hex(T.TG_SAVED), "magic": hex(T.TG_MAGIC),
                  "magic_value": hex(T.TG_MAGIC_VAL)},
        "lengths": {"sel_inst": len(sel_inst), "sel_log": len(sel_log),
                    "sel_sync": len(sel_sync), "sel_tramp": len(sel_tramp),
                    "stub": len(stub), "key_tramp": len(key_tramp),
                    "wrap": len(wrap), "key_sync": len(key_sync),
                    "helper": len(helper)},
    }
    open(REPORT, "w", encoding="utf-8").write(json.dumps(rep, indent=2))
    print(json.dumps(rep, indent=2))
    print("built", OUT)


if __name__ == "__main__":
    main()
