#!/usr/bin/env python3
"""Selector v2: add the still-JPEG LUT commit hook to the working selector.

Static finding: the live path calls the LUT commit at 0x041DC506 (BL), while
the still/JPEG path calls the same function at 0x041DC99E with a tail branch
(`b.w`). The existing selector hook only covers the live BL. This build keeps
the selector installer/stub and adds:

  * a force-refresh of the site1 trampoline (old multi-look trampolines may
    still be present),
  * a second hook at 0x8405C99E -> trampoline 0x847C0F40 -> same LUT stub.

No 5-slot writes, no fixed-offset block writes.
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

OUT_DIR = os.environ.get("G95_SEL2_OUTDIR",
                         os.path.join(BASE, "archive/experiments/lut_selector2"))
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "lut_selector2_report.json")

PLUGIN_LOAD = S.PLUGIN_LOAD
HDR = S.HDR
STILL_TRAMP_OFF = 0x600
STILL_TRAMP_MAX = 0x40
STILL_INST_OFF = 0x640
STILL_INST_MAX = 0x120
STILL_SYNC_OFF = 0x760
STILL_SYNC_MAX = 0xA0
WRAP_OFF = 0x800
WRAP_MAX = 0x80
PLUGIN_SIZE = 0x900

STILL_TRAMP_VA = 0x847C0F40
STILL_INST_VA = PLUGIN_LOAD + STILL_INST_OFF
STILL_SYNC_VA = PLUGIN_LOAD + STILL_SYNC_OFF
WRAP_VA = PLUGIN_LOAD + WRAP_OFF
STILL_HOOK_VA = A.program_link_to_runtime(0x041DC99E)   # 0x8405C99E
STILL_HOOK_ORIG = 0xB8EBF7FF


def build_still_tramp() -> bytes:
    src = [
        "push {r0-r3, lr}",
        *S.mm("r12", S.STUB_VA + 1),
        "blx r12",
        "pop {r0-r3, lr}",
        f"b.w #{S.ORIG_RT:#x}",
    ]
    return S.assemble(src, STILL_TRAMP_VA, "still trampoline")


def build_still_install(sel_bl_word: int, still_bl_word: int) -> bytes:
    src = [
        "push {r4-r7, lr}",
        "sub sp, #4",
        # Force-refresh the live site1 trampoline as well: an old multi-look
        # trampoline may point at the wrong stub.
        *S.mm("r4", S.HOOK_VA),
        "ldr r0, [r4]",
        *S.mm("r1", S.HOOK_ORIG),
        "cmp r0, r1",
        "beq site1_copy",
        *S.mm("r1", sel_bl_word),
        "cmp r0, r1",
        "beq site1_copy",
        "b still_hook",
        "site1_copy:",
        *S.mm("r5", S.TRAMP_VA),
        *S.mm("r6", PLUGIN_LOAD + S.TRAMP_OFF),
        "movs r0, #5",
        "site1_loop:",
        "ldr r1, [r6], #4",
        "str r1, [r5], #4",
        "subs r0, #1",
        "bne site1_loop",
        *S.mm("r4", S.HOOK_VA),
        *S.mm("r1", sel_bl_word),
        "str r1, [r4]",
        "still_hook:",
        # Install the still/JPEG hook at 0x8405C99E.
        *S.mm("r4", STILL_HOOK_VA),
        "ldr r0, [r4]",
        *S.mm("r1", STILL_HOOK_ORIG),
        "cmp r0, r1",
        "beq still_copy",
        *S.mm("r1", still_bl_word),
        "cmp r0, r1",
        "beq still_done",
        "b still_done",
        "still_copy:",
        *S.mm("r5", STILL_TRAMP_VA),
        *S.mm("r6", PLUGIN_LOAD + STILL_TRAMP_OFF),
        "movs r0, #5",
        "still_loop:",
        "ldr r1, [r6], #4",
        "str r1, [r5], #4",
        "subs r0, #1",
        "bne still_loop",
        *S.mm("r4", STILL_HOOK_VA),
        *S.mm("r1", still_bl_word),
        "str r1, [r4]",
        "still_done:",
        f"bl #{STILL_SYNC_VA:#x}",
        "add sp, #4",
        "pop {r4-r7, pc}",
    ]
    return S.assemble(src, STILL_INST_VA, "still installer")


def build_still_sync() -> bytes:
    src = [
        "push {r4-r7, lr}",
        *S.mm("r0", PLUGIN_LOAD), *S.mm("r1", PLUGIN_SIZE),
        *S.mm("r12", S.DCACHE_CLEAN), "blx r12",
        *S.mm("r0", S.TRAMP_VA), "movs r1, #0x40",
        *S.mm("r12", S.DCACHE_CLEAN), "blx r12",
        *S.mm("r0", S.HOOK_VA & ~0x3F), "movs r1, #0x80",
        *S.mm("r12", S.DCACHE_CLEAN), "blx r12",
        *S.mm("r0", STILL_TRAMP_VA), "movs r1, #0x40",
        *S.mm("r12", S.DCACHE_CLEAN), "blx r12",
        *S.mm("r0", STILL_HOOK_VA & ~0x3F), "movs r1, #0x80",
        *S.mm("r12", S.DCACHE_CLEAN), "blx r12",
        *S.mm("r12", S.HELPER_VA), "blx r12",
        "pop {r4-r7, pc}",
    ]
    return S.assemble(src, STILL_SYNC_VA, "still sync")


def build_wrapper() -> bytes:
    src = [
        "push {r4-r7, lr}",
        "sub sp, #4",
        f"bl #{S.INST_VA:#x}",
        f"bl #{STILL_INST_VA:#x}",
        "add sp, #4",
        "pop {r4-r7, pc}",
    ]
    return S.assemble(src, WRAP_VA, "still wrapper")


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)

    sel_bl = S.assemble([f"bl #{S.TRAMP_VA:#x}"], S.HOOK_VA, "site1 bl")
    still_bl = S.assemble([f"b.w #{STILL_TRAMP_VA:#x}"], STILL_HOOK_VA,
                          "still branch")
    assert len(sel_bl) == 4 and len(still_bl) == 4
    sel_bl_word = struct.unpack("<I", sel_bl)[0]
    still_bl_word = struct.unpack("<I", still_bl)[0]

    sel_tramp = S.build_tramp()
    stub = S.build_stub()
    still_tramp = build_still_tramp()
    still_inst = S.fix_external_bls(
        build_still_install(sel_bl_word, still_bl_word), STILL_INST_VA,
        [STILL_SYNC_VA])
    still_sync = build_still_sync()
    wrap = S.fix_external_bls(build_wrapper(), WRAP_VA,
                              [S.INST_VA, STILL_INST_VA])

    inst = S.fix_external_bls(
        S.build_installer(sel_bl_word), S.INST_VA,
        [S.FS_PARSE, S.FS_OPEN, S.FS_READ, S.FS_CLOSE, S.SYNC_VA, S.LOG_VA])
    logfn = S.fix_external_bls(
        S.build_log(), S.LOG_VA,
        [S.FS_PARSE, S.FS_OPEN, S.FS_WRITE, S.FS_CLOSE, S.FS_FLUSH])
    sync = S.build_sync()
    helper = S.build_helper()

    assert len(still_tramp) <= STILL_TRAMP_MAX, hex(len(still_tramp))
    assert len(still_inst) <= STILL_INST_MAX, hex(len(still_inst))
    assert len(still_sync) <= STILL_SYNC_MAX, hex(len(still_sync))
    assert len(wrap) <= WRAP_MAX, hex(len(wrap))
    assert len(inst) <= S.INST_MAX, hex(len(inst))
    assert len(logfn) <= S.LOG_MAX, hex(len(logfn))
    assert len(sync) <= S.SYNC_MAX, hex(len(sync))
    assert len(helper) <= 0x20, hex(len(helper))

    blob = bytearray(PLUGIN_SIZE)
    blob[S.INST_OFF:S.INST_OFF + len(inst)] = inst
    blob[S.LOG_OFF:S.LOG_OFF + len(logfn)] = logfn
    blob[S.SYNC_OFF:S.SYNC_OFF + len(sync)] = sync
    blob[S.TRAMP_OFF:S.TRAMP_OFF + len(sel_tramp)] = sel_tramp
    blob[S.STUB_OFF:S.STUB_OFF + len(stub)] = stub
    blob[S.PATH_OFF:S.PATH_OFF + len(S.PATH_LUT)] = S.PATH_LUT
    off = S.PATH_OFF + len(S.PATH_LUT)
    blob[off:off + len(S.PATH_LOG)] = S.PATH_LOG
    blob[S.HELPER_OFF:S.HELPER_OFF + len(helper)] = helper
    blob[STILL_TRAMP_OFF:STILL_TRAMP_OFF + len(still_tramp)] = still_tramp
    blob[STILL_INST_OFF:STILL_INST_OFF + len(still_inst)] = still_inst
    blob[STILL_SYNC_OFF:STILL_SYNC_OFF + len(still_sync)] = still_sync
    blob[WRAP_OFF:WRAP_OFF + len(wrap)] = wrap

    assert S.INST_OFF + len(inst) <= S.LOG_OFF
    assert S.LOG_OFF + len(logfn) <= S.SYNC_OFF
    assert S.SYNC_OFF + len(sync) <= S.TRAMP_OFF
    assert S.TRAMP_OFF + len(sel_tramp) <= S.STUB_OFF
    assert S.STUB_OFF + len(stub) <= S.PATH_OFF
    assert S.PATH_OFF + len(S.PATH_LUT) + len(S.PATH_LOG) <= S.HELPER_OFF
    assert S.HELPER_OFF + len(helper) <= STILL_TRAMP_OFF
    assert STILL_TRAMP_OFF + len(still_tramp) <= STILL_INST_OFF
    assert STILL_INST_OFF + len(still_inst) <= STILL_SYNC_OFF
    assert STILL_SYNC_OFF + len(still_sync) <= WRAP_OFF
    assert WRAP_OFF + len(wrap) <= PLUGIN_SIZE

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
        "site1_hook_va": hex(S.HOOK_VA),
        "site1_hook_orig": hex(S.HOOK_ORIG),
        "site1_new_bl": sel_bl.hex(), "site1_bl_word": hex(sel_bl_word),
        "still_hook_va": hex(STILL_HOOK_VA),
        "still_hook_orig": hex(STILL_HOOK_ORIG),
        "still_new_bl": still_bl.hex(), "still_bl_word": hex(still_bl_word),
        "still_tramp_va": hex(STILL_TRAMP_VA),
        "stub_va": hex(S.STUB_VA), "orig_func": hex(S.ORIG_RT),
        "lengths": {"inst": len(inst), "log": len(logfn),
                    "sync": len(sync), "sel_tramp": len(sel_tramp),
                    "stub": len(stub), "still_tramp": len(still_tramp),
                    "still_inst": len(still_inst), "still_sync": len(still_sync),
                    "wrap": len(wrap), "helper": len(helper)},
        "layout": {"inst": hex(S.INST_OFF), "log": hex(S.LOG_OFF),
                   "sync": hex(S.SYNC_OFF), "tramp": hex(S.TRAMP_OFF),
                   "stub": hex(S.STUB_OFF), "paths": hex(S.PATH_OFF),
                   "helper": hex(S.HELPER_OFF),
                   "still_tramp": hex(STILL_TRAMP_OFF),
                   "still_inst": hex(STILL_INST_OFF),
                   "still_sync": hex(STILL_SYNC_OFF),
                   "wrap": hex(WRAP_OFF)},
        "paths": [S.PATH_LUT.decode("latin1"), S.PATH_LOG.decode("latin1")],
    }
    open(REPORT, "w", encoding="utf-8").write(json.dumps(rep, indent=2))
    print(json.dumps(rep, indent=2))
    print("built", OUT)


if __name__ == "__main__":
    main()
