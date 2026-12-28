#!/usr/bin/env python3
"""G95 GND probe v6b — patch the still-input site and capture the frame pointer.

Hardware-proven prerequisites (2026-12-22, probe v6c):
  * the program CAN read postboot2 0x84E7B414 (words E5940068/E596201C);
  * the key-scan hook at 0x83F78EF6 runs (3 scans recorded);
  * the next-mount flush works (guard cleared by the stub, installer rewrote
    the record with `mounts=2`).

v6b adds the one missing measurement:
  * installer (card mount): ring init -> write marker file -> byte-checked
    patch of 0x84E7B414 with `ldr pc,[pc,#-4]; <arm stub>` -> key-scan hook
    -> cache clean/broadcast -> write final file;
  * ARM stub (postboot2 context): on every still-encode entry, record
    [r6+0x1C] and [r6+0xC], and copy 64 bytes at that pointer when it looks
    like cacheable RAM (0x04000000..0x0FFFFFFF), then resume at 0x84E7B41C;
  * key-scan stub: clears the loader guard once hits>0 so the next mount
    flushes the record.

Safety: the postboot2 write is byte-checked; a power cycle restores the
original instructions.  The pre-patch file is written before the write, so a
freeze at the patch still leaves evidence.

Usage:  python g95-tools/g95_gnd_probe4_build.py
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import sys
import zlib

from keystone import Ks, KS_ARCH_ARM, KS_MODE_ARM

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_lut_selector_build as S                                # noqa: E402

OUTDIR = os.path.join(ROOT, "archive", "experiments", "gnd_probe4")
OUT = os.path.join(OUTDIR, "G95LDR.BIN")
REPORT = os.path.join(OUTDIR, "gnd_probe4_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT          # 0x847D0000
HDR = 0x20
INST_OFF = 0x020
LOG_OFF = 0x200
KSTUB_OFF = 0x300
SYNC_OFF = 0x380
HELPER_OFF = 0x420
PSTUB_OFF = 0x500
PATH_OFF = 0x680
PLUGIN_SIZE = 0x800

INST_VA = PLUGIN_LOAD + INST_OFF
LOG_VA = PLUGIN_LOAD + LOG_OFF
KSTUB_VA = PLUGIN_LOAD + KSTUB_OFF
SYNC_VA = PLUGIN_LOAD + SYNC_OFF
HELPER_VA = PLUGIN_LOAD + HELPER_OFF
PSTUB_VA = PLUGIN_LOAD + PSTUB_OFF
PATH_VA = PLUGIN_LOAD + PATH_OFF

RING_VA = 0x847E0000
RING_BYTES = 128
MAGIC = 0x34504E47                      # 'GNP4'
GUARD_VA = PLUGIN_LOAD - 0xF200         # 0x847C0E00

KEYSCAN_SITE = A.program_link_to_runtime(0x040F8EF6)   # 0x83F78EF6
KEYSCAN_ORIG = 0xFE84F177
KEYSCAN_TARGET = A.program_link_to_runtime(0x04270C02)

PROBE_SITE = A.postboot_common_to_runtime(0x04E7B414)  # 0x84E7B414
PROBE_PAGE = PROBE_SITE & ~0xFFF
RESUME = PROBE_SITE + 8
SITE_W0 = 0xE5940068
SITE_W1 = 0xE596201C
TRAMP0 = 0xE51FF004                     # ldr pc,[pc,#-4]

FS_PARSE, FS_OPEN = S.FS_PARSE, S.FS_OPEN
FS_WRITE, FS_CLOSE, FS_FLUSH = S.FS_WRITE, S.FS_CLOSE, S.FS_FLUSH
DCACHE_CLEAN = A.program_link_to_runtime(0x044CAFFC)
LOWBUF = S.LOWBUF
PATH = b"A:\\GNDPROBE.BIN\x00"

PSTUB_ASM = f"""
    ldr r0, [r4, #0x68]
    ldr r2, [r6, #0x1c]
    ldr r3, [r6, #0x0c]
    ldr r12, ={RING_VA}
    ldr r0, [r12, #12]
    add r0, r0, #1
    str r0, [r12, #12]
    str r2, [r12, #0x20]
    str r3, [r12, #0x24]
    ldr r0, ={GUARD_VA}
    mov r1, #0
    str r1, [r0]
    ldr r0, =0x0FFFFFFF
    cmp r2, r0
    bhi probe_done
    cmp r2, #0x04000000
    blo probe_done
    mov r0, #0
probe_copy:
    cmp r0, #64
    bhs probe_done
    ldrb r3, [r2, r0]
    add r1, r12, r0
    strb r3, [r1, #0x30]
    add r0, r0, #1
    b probe_copy
probe_done:
    ldr r0, [r4, #0x68]
    ldr r2, [r6, #0x1c]
    ldr pc, ={RESUME}
"""


def build_pstub() -> bytes:
    enc, _ = Ks(KS_ARCH_ARM, KS_MODE_ARM).asm(PSTUB_ASM)
    return bytes(enc)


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
        "bne g4l_done",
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
        "g4l_done:",
        "add sp, #0x40",
        "pop {r4-r7, pc}",
    ]
    return S.fix_external_bls(S.assemble(src, LOG_VA, "g4log"), LOG_VA,
                              [FS_PARSE, FS_OPEN, FS_WRITE, FS_CLOSE, FS_FLUSH])


def build_kstub() -> bytes:
    src = [
        "push {r0-r7, lr}",
        f"bl #{KEYSCAN_TARGET:#x}",
        *S.mm("r3", RING_VA),
        "ldr r0, [r3, #8]",
        "adds r0, r0, #1",
        "str r0, [r3, #8]",               # scans++
        *S.mm("r3", GUARD_VA),
        "movs r0, #0",
        "str r0, [r3]",                   # always: next mount flushes
        "g4s_done:",
        "pop {r0-r7, lr}",
        "bx lr",
    ]
    return S.fix_external_bls(S.assemble(src, KSTUB_VA, "g4kstub"), KSTUB_VA,
                              [KEYSCAN_TARGET])


def build_sync() -> bytes:
    src = ["push {r4-r7, lr}"]
    for addr, size in ((PLUGIN_LOAD, PLUGIN_SIZE),
                       (KEYSCAN_SITE & ~0x3F, 0x80),
                       (PROBE_PAGE, 0x1000),
                       (RING_VA, RING_BYTES)):
        src += [*S.mm("r0", addr), *S.mm("r1", size),
                *S.mm("r12", DCACHE_CLEAN), "blx r12"]
    src += [*S.mm("r12", HELPER_VA), "blx r12", "pop {r4-r7, pc}"]
    return S.assemble(src, SYNC_VA, "g4sync")


def build_helper() -> bytes:
    src = """
        mov r0, #0
        mcr p15, 0, r0, c7, c1, 0
        mcr p15, 0, r0, c7, c1, 6
        mcr p15, 0, r0, c7, c10, 4
        mcr p15, 0, r0, c7, c5, 4
        bx lr
    """
    return S.assemble_arm(src, HELPER_VA, "g4helper")


def build_inst(new_bl: int) -> bytes:
    src = [
        "push {r4-r11, lr}",
        "sub sp, #0x20",
        *S.mm("r4", RING_VA),
        "ldr r0, [r4]",
        *S.mm("r1", MAGIC),
        "cmp r0, r1",
        "beq g4i_have",
        "str r1, [r4]",
        "movs r0, #0",
        "str r0, [r4, #4]",
        "str r0, [r4, #8]",
        "str r0, [r4, #12]",
        "str r0, [r4, #16]",
        "str r0, [r4, #20]",
        "str r0, [r4, #24]",
        "str r0, [r4, #28]",
        "str r0, [r4, #32]",
        "str r0, [r4, #36]",
        "str r0, [r4, #40]",
        "str r0, [r4, #44]",
        "g4i_have:",
        "ldr r0, [r4, #4]",
        "adds r0, r0, #1",
        "str r0, [r4, #4]",               # installer_runs++
        *S.mm("r4", RING_VA), *S.mm("r5", LOWBUF),
        "mov r6, r4", "mov r7, r5", "movs r0, #32",
        "g4i_copy1:",
        "ldr r1, [r6], #4", "str r1, [r7], #4",
        "subs r0, r0, #1", "bne g4i_copy1",
        "mov r0, r5", f"movs r1, #{RING_BYTES}",
        *S.mm("r2", PATH_VA), f"bl #{LOG_VA:#x}",        # PRE-patch evidence
        # ---- byte-checked patch of the still-input site ----
        *S.mm("r0", PROBE_SITE),
        "ldr r1, [r0]",
        *S.mm("r3", RING_VA),
        "str r1, [r3, #20]",
        *S.mm("r2", SITE_W0),
        "cmp r1, r2",
        "bne g4i_patch_skip",
        "ldr r1, [r0, #4]",
        "str r1, [r3, #24]",
        *S.mm("r2", SITE_W1),
        "cmp r1, r2",
        "bne g4i_patch_skip",
        *S.mm("r1", TRAMP0),
        "str r1, [r0]",
        *S.mm("r1", PSTUB_VA),
        "str r1, [r0, #4]",
        *S.mm("r3", RING_VA),
        "movs r1, #1",
        "str r1, [r3, #16]",              # patch_state = 1
        "ldr r1, [r3, #28]",
        "orr r1, r1, #2",
        "str r1, [r3, #28]",              # flags |= 2
        "g4i_patch_skip:",
        # ---- key-scan hook ----
        *S.mm("r4", KEYSCAN_SITE),
        "ldr r0, [r4]",
        *S.mm("r3", RING_VA),
        "str r0, [r3, #40]",              # hook_orig read-back
        *S.mm("r1", KEYSCAN_ORIG),
        "cmp r0, r1",
        "bne g4i_hook_skip",
        *S.mm("r1", new_bl),
        "str r1, [r4]",
        *S.mm("r3", RING_VA),
        "ldr r1, [r3, #28]",
        "orr r1, r1, #1",
        "str r1, [r3, #28]",              # flags |= 1
        "g4i_hook_skip:",
        f"bl #{SYNC_VA:#x}",
        # ---- final file (post-patch/hook) ----
        *S.mm("r4", RING_VA), *S.mm("r5", LOWBUF),
        "mov r6, r4", "mov r7, r5", "movs r0, #32",
        "g4i_copy2:",
        "ldr r1, [r6], #4", "str r1, [r7], #4",
        "subs r0, r0, #1", "bne g4i_copy2",
        "mov r0, r5", f"movs r1, #{RING_BYTES}",
        *S.mm("r2", PATH_VA), f"bl #{LOG_VA:#x}",
        "add sp, #0x20",
        "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(S.assemble(src, INST_VA, "g4inst"), INST_VA,
                              [LOG_VA, SYNC_VA, LOG_VA])


def main() -> int:
    os.makedirs(OUTDIR, exist_ok=True)
    new_bl = struct.unpack("<I", S.assemble([f"bl #{KSTUB_VA:#x}"],
                                            KEYSCAN_SITE, "g4 hook"))[0]
    logfn = build_log()
    kstub = build_kstub()
    sync = build_sync()
    helper = build_helper()
    pstub = build_pstub()
    inst = build_inst(new_bl)

    blob = bytearray(PLUGIN_SIZE)
    blob[INST_OFF:INST_OFF + len(inst)] = inst
    blob[LOG_OFF:LOG_OFF + len(logfn)] = logfn
    blob[KSTUB_OFF:KSTUB_OFF + len(kstub)] = kstub
    blob[SYNC_OFF:SYNC_OFF + len(sync)] = sync
    blob[HELPER_OFF:HELPER_OFF + len(helper)] = helper
    blob[PSTUB_OFF:PSTUB_OFF + len(pstub)] = pstub
    blob[PATH_OFF:PATH_OFF + len(PATH)] = PATH

    assert INST_OFF + len(inst) <= LOG_OFF, "inst overlaps log"
    assert LOG_OFF + len(logfn) <= KSTUB_OFF, "log overlaps kstub"
    assert KSTUB_OFF + len(kstub) <= SYNC_OFF, "kstub overlaps sync"
    assert SYNC_OFF + len(sync) <= HELPER_OFF, "sync overlaps helper"
    assert HELPER_OFF + len(helper) <= PSTUB_OFF, "helper overlaps pstub"
    assert PSTUB_OFF + len(pstub) <= PATH_OFF, "pstub overlaps path"
    assert PATH_OFF + len(PATH) <= PLUGIN_SIZE, "path overflows"

    hdr = bytearray(HDR)
    hdr[0:4] = b"G95P"
    struct.pack_into("<HHIIIIII", hdr, 4, 1, HDR, PLUGIN_SIZE, HDR,
                     PLUGIN_LOAD, 0, 1, 1)
    blob[0:HDR] = hdr
    crc = S.crc32_bitwise(bytes(blob))
    assert crc == (zlib.crc32(bytes(blob)) & 0xFFFFFFFF)
    struct.pack_into("<I", blob, 0x14, crc)
    open(OUT, "wb").write(bytes(blob))

    report = {
        "plugin": OUT,
        "size": PLUGIN_SIZE,
        "sha256": hashlib.sha256(bytes(blob)).hexdigest(),
        "inst_len": len(inst), "log_len": len(logfn), "kstub_len": len(kstub),
        "sync_len": len(sync), "helper_len": len(helper),
        "pstub_len": len(pstub),
        "ring_va": hex(RING_VA), "magic": hex(MAGIC),
        "keyscan_site": hex(KEYSCAN_SITE), "keyscan_orig": hex(KEYSCAN_ORIG),
        "probe_site": hex(PROBE_SITE), "resume": hex(RESUME),
        "site_expect": [hex(SITE_W0), hex(SITE_W1)],
        "pstub_va": hex(PSTUB_VA),
        "note": "write probe: byte-checked patch + pointer capture, flush on next mount",
    }
    with open(REPORT, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=1)
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
