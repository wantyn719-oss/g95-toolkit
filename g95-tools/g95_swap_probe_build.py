#!/usr/bin/env python3
"""Read-only G95 swap-funnel probe (GX9 hookdraw technique, no suppression).

GX9's display takeover hooks the EGL swap funnel, freezes the exchange and
draws into the scanout buffer.  G95's playback funnel has the *same* 12-byte
signature at postboot1 0x048DE41E (runtime 0x848DE41E):
    40 4a 70 b5 14 3a 0c 46 05 46 01 46
This probe patches the 4 bytes at 0x848DE420 (push+subs), reads the surface
record S = [0x07F9F810+0x2C] on the first swap, logs it, and always lets the
original funnel run.  It does not freeze the swap and does not draw.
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

OUT_DIR = os.environ.get("G95_SWAP_PROBE_OUTDIR",
                         os.path.join(BASE, "archive/experiments/swap_probe"))
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "swap_probe_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT
HDR = 0x20
INST_OFF = 0x020
INST_MAX = 0x220
LOG_OFF = 0x240
LOG_MAX = 0xB0
SYNC_OFF = 0x300
SYNC_MAX = 0x100
PATH_OFF = 0x400
TRAMP_OFF = 0x440
TRAMP_MAX = 0x40
PROBE_OFF = 0x480
PROBE_MAX = 0x140
HELPER_OFF = 0x5C0
PLUGIN_SIZE = 0x600

INST_VA = PLUGIN_LOAD + INST_OFF
LOG_VA = PLUGIN_LOAD + LOG_OFF
SYNC_VA = PLUGIN_LOAD + SYNC_OFF
TRAMP_VA = PLUGIN_LOAD + TRAMP_OFF
PROBE_VA = PLUGIN_LOAD + PROBE_OFF
HELPER_VA = PLUGIN_LOAD + HELPER_OFF

FUNNEL_SITE = A.postboot_common_to_runtime(0x048DE420)   # 0x848DE420
FUNNEL_ORIG = 0x3A14B570                                  # 70 b5 14 3a
FUNNEL_CONT = A.postboot_common_to_runtime(0x048DE424)    # 0x848DE424
SCREEN_CTX = 0x07F9F810
SURF_REC_OFF = 0x2C

STATE_VA = 0x847C0D00
STATE_MAGIC = 0x31505753                                  # 'SWP1'
STATE_BYTES = 0x80
GUARD_VA = 0x847C0E00
LOWBUF = 0x0639A140
PATH_ACT = b"A:" + bytes([92]) + b"G95SWAP.BIN" + bytes([0])

S_MAGIC = 0x00
S_CALLS = 0x04
S_CTX = 0x08
S_S = 0x0C
S_SURF = 0x10
S_IDXP = 0x14
S_IDX = 0x18
S_W = 0x1C
S_H = 0x20
S_STRIDE = 0x24
S_BUFA = 0x28
S_BUFB = 0x2C
S_RAW = 0x30       # 0x18 bytes -> 0x48
S_SITE = 0x48
S_INSTALL = 0x4C
S_WHY = 0x50

FS_PARSE = A.program_link_to_runtime(0x0437F534)
FS_OPEN = A.program_link_to_runtime(0x042E8268)
FS_WRITE = A.program_link_to_runtime(0x042E8552)
FS_CLOSE = A.program_link_to_runtime(0x042E839E)
FS_FLUSH = A.program_link_to_runtime(0x043C285E)
DCACHE_CLEAN = A.program_link_to_runtime(0x044CAFFC)


def build_probe() -> bytes:
    src = [
        "push {r4-r11, lr}",
        "mov r8, r0",                      # surface
        "mov r9, r1",                      # idxp
        *S.mm("r3", STATE_VA),
        "ldr r0, [r3, #%d]" % S_CALLS,
        "adds r0, #1",
        "str r0, [r3, #%d]" % S_CALLS,
        "cmp r0, #1",
        "bne probe_done",
        *S.mm("r0", SCREEN_CTX),
        "ldr r1, [r0, #%d]" % SURF_REC_OFF,
        "str r0, [r3, #%d]" % S_CTX,
        "str r1, [r3, #%d]" % S_S,
        *S.mm("r2", 0x04000000),
        "cmp r1, r2",
        "blo probe_bad",
        *S.mm("r2", 0x08000000),
        "cmp r1, r2",
        "bhs probe_bad",
        "tst r1, #3",
        "bne probe_bad",
        "mov r6, r1",
        "add r7, r3, #%d" % S_RAW,
        "movs r2, #6",
        "cp_raw:",
        "ldr r0, [r6], #4",
        "str r0, [r7], #4",
        "subs r2, #1",
        "bne cp_raw",
        "str r8, [r3, #%d]" % S_SURF,
        "ldrh r0, [r1, #8]",
        "str r0, [r3, #%d]" % S_W,
        "ldrh r0, [r1, #0xa]",
        "str r0, [r3, #%d]" % S_H,
        "ldrh r0, [r1, #0xc]",
        "str r0, [r3, #%d]" % S_STRIDE,
        "ldrh r0, [r1, #0xe]",
        "str r0, [r3, #%d]" % S_IDX,
        "ldr r0, [r1, #0x10]",
        "str r0, [r3, #%d]" % S_BUFA,
        "ldr r0, [r1, #0x14]",
        "str r0, [r3, #%d]" % S_BUFB,
        "str r9, [r3, #%d]" % S_IDXP,
        "ldrh r0, [r9]",
        "str r0, [r3, #%d]" % S_WHY,
        *S.mm("r0", GUARD_VA),
        "movs r1, #0",
        "str r1, [r0]",
        "b probe_done",
        "probe_bad:",
        "movs r0, #1",
        "str r0, [r3, #%d]" % S_WHY,
        "probe_done:",
        "movs r0, #0",
        "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, PROBE_VA, "swap probe"), PROBE_VA, [])


def build_tramp(new_b_blob: bytes) -> bytes:
    # new_b_blob is unused here; the site patch is assembled in the installer.
    src = [
        "push {r0-r3, r12, lr}",
        f"bl #{PROBE_VA:#x}",
        "pop {r0-r3, r12, lr}",
        "push {r4, r5, r6, lr}",
        "subs r2, #0x14",
        f"b.w #{FUNNEL_CONT:#x}",
    ]
    return S.fix_external_bls(
        S.assemble(src, TRAMP_VA, "swap trampoline"), TRAMP_VA, [PROBE_VA])


def build_log() -> bytes:
    src = [
        "push {r4-r7, lr}",
        "sub sp, #0x40",
        "mov r7, r0",
        "mov r6, r1",
        "mov r5, r2",
        "mov r0, r5",
        "add r1, sp, #0x2c",
        "add r2, sp, #0x30",
        f"bl #{FS_PARSE:#x}",
        "movs r0, #1",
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
        S.assemble(src, LOG_VA, "swap log"), LOG_VA,
        [FS_PARSE, FS_OPEN, FS_WRITE, FS_CLOSE, FS_FLUSH])


def build_sync() -> bytes:
    src = ["push {r4-r7, lr}"]
    for addr, size in ((PLUGIN_LOAD, PLUGIN_SIZE),
                       (FUNNEL_SITE & ~0x3F, 0x80),
                       (STATE_VA, STATE_BYTES)):
        src += [*S.mm("r0", addr), *S.mm("r1", size),
                *S.mm("r12", DCACHE_CLEAN), "blx r12"]
    src += [*S.mm("r12", HELPER_VA), "blx r12", "pop {r4-r7, pc}"]
    return S.assemble(src, SYNC_VA, "swap sync")


def build_helper() -> bytes:
    src = """
        mov r0, #0
        mcr p15, 0, r0, c7, c1, 0
        mcr p15, 0, r0, c7, c1, 6
        mcr p15, 0, r0, c7, c10, 4
        mcr p15, 0, r0, c7, c5, 4
        bx lr
    """
    return S.assemble_arm(src, HELPER_VA, "swap helper")


def build_installer(new_b: int) -> bytes:
    src = [
        "push {r4-r11, lr}",
        "sub sp, #0x20",
        *S.mm("r4", STATE_VA),
        "ldr r0, [r4]",
        *S.mm("r1", STATE_MAGIC),
        "cmp r0, r1",
        "beq state_ok",
        "str r1, [r4]",
        "mov r5, r4",
        "adds r5, #4",
        "movs r0, #0",
        "movs r1, #31",
        "clear_state:",
        "str r0, [r5], #4",
        "subs r1, #1",
        "bne clear_state",
        "state_ok:",
        *S.mm("r4", FUNNEL_SITE),
        "ldr r8, [r4]",
        *S.mm("r5", STATE_VA),
        "str r8, [r5, #%d]" % S_SITE,
        "movs r7, #0",
        *S.mm("r1", FUNNEL_ORIG),
        "cmp r8, r1",
        "bne site_done",
        *S.mm("r1", new_b),
        "str r1, [r4]",
        "orr r7, r7, #1",
        "site_done:",
        *S.mm("r5", STATE_VA),
        "str r7, [r5, #%d]" % S_INSTALL,
        *S.mm("r5", LOWBUF),
        *S.mm("r6", STATE_VA),
        "mov r7, r5",
        "movw r0, #%d" % (STATE_BYTES // 4),
        "copy_state:",
        "ldr r1, [r6], #4",
        "str r1, [r7], #4",
        "subs r0, #1",
        "bne copy_state",
        "mov r0, r5",
        "movw r1, #%d" % STATE_BYTES,
        *S.mm("r2", PLUGIN_LOAD + PATH_OFF),
        f"bl #{LOG_VA:#x}",
        f"bl #{SYNC_VA:#x}",
        "add sp, #0x20",
        "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, INST_VA, "swap installer"), INST_VA,
        [LOG_VA, SYNC_VA])


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    assert FUNNEL_SITE == 0x848DE420
    assert FUNNEL_CONT == 0x848DE424
    new_b = struct.unpack(
        "<I", S.assemble([f"b.w #{TRAMP_VA:#x}"], FUNNEL_SITE, "funnel b.w"))[0]
    tramp = build_tramp(b"")
    probe = build_probe()
    logfn = build_log()
    sync = build_sync()
    helper = build_helper()
    inst = build_installer(new_b)
    assert len(tramp) <= TRAMP_MAX and len(probe) <= PROBE_MAX
    assert len(logfn) <= LOG_MAX and len(sync) <= SYNC_MAX
    assert len(inst) <= INST_MAX

    blob = bytearray(PLUGIN_SIZE)
    blob[INST_OFF:INST_OFF + len(inst)] = inst
    blob[LOG_OFF:LOG_OFF + len(logfn)] = logfn
    blob[SYNC_OFF:SYNC_OFF + len(sync)] = sync
    blob[PATH_OFF:PATH_OFF + len(PATH_ACT)] = PATH_ACT
    blob[TRAMP_OFF:TRAMP_OFF + len(tramp)] = tramp
    blob[PROBE_OFF:PROBE_OFF + len(probe)] = probe
    blob[HELPER_OFF:HELPER_OFF + len(helper)] = helper
    assert INST_OFF + len(inst) <= LOG_OFF
    assert LOG_OFF + len(logfn) <= SYNC_OFF
    assert SYNC_OFF + len(sync) <= PATH_OFF
    assert PATH_OFF + len(PATH_ACT) <= TRAMP_OFF
    assert TRAMP_OFF + len(tramp) <= PROBE_OFF
    assert PROBE_OFF + len(probe) <= HELPER_OFF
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
        "funnel_site": hex(FUNNEL_SITE), "funnel_orig": hex(FUNNEL_ORIG),
        "funnel_cont": hex(FUNNEL_CONT),
        "tramp": hex(TRAMP_VA), "probe": hex(PROBE_VA),
        "state_va": hex(STATE_VA), "screen_ctx": hex(SCREEN_CTX),
        "path": PATH_ACT.decode("latin1"),
        "installer_len": len(inst), "log_len": len(logfn),
        "sync_len": len(sync), "tramp_len": len(tramp),
        "probe_len": len(probe), "new_b": hex(new_b),
    }
    open(REPORT, "w", encoding="utf-8").write(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    print("built", OUT)


if __name__ == "__main__":
    main()
