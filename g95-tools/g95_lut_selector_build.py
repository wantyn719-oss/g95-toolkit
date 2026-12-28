#!/usr/bin/env python3
"""Build the G95 LUT selector plugin v1.

The plugin reads A:\\G95LUT.BIN (2948 B, produced by g95_lut_select.py),
verifies its header and table CRC32, copies the packed table to the active
LUT section through the site1 hook (NOVA lut3d flags 0x05 / mode 7), and
writes a structured log to A:\\G95LOG.TXT.

G95LUT.BIN layout:
  0x00 'LUT0'  0x04 u16 ver  0x06 u16 flags(bit0 off)  0x08 u16 idx
  0x0A u16 name_len  0x0C u32 table_crc32  0x10 name[16]
  0x20 2916-byte packed table (729 x {u16 a, u16 bc})

The log:
  G95SEL1
  HDR:<32-byte header hex>
  ST:<A5 installed / A6 already / EE site mismatch / E1 off / E2 error>
  S:<index hex>
  RD:<bytes read hex>

Offline test: g95_lut_selector_sim.py (Unicorn; real NOVALUTS-derived
G95LUT.BIN, FS hooks, bank3 active section, bank0 sentinel, r0-r3).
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

OUT_DIR = os.environ.get("G95_SEL_OUTDIR",
                         os.path.join(BASE, "archive/experiments/lut_selector"))
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "lut_selector_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT
LUT_FLAGS = int(os.environ.get("G95_SEL_FLAGS", "5"))
HDR = 0x20
INST_OFF = 0x020
INST_MAX = 0x3A0
LOG_OFF = 0x3C0
LOG_MAX = 0xA0
SYNC_OFF = 0x460
SYNC_MAX = 0x80
TRAMP_OFF = 0x4E0
TRAMP_MAX = 0x40
STUB_OFF = 0x520
STUB_MAX = 0x80
PATH_OFF = 0x5A0
HELPER_OFF = 0x5E0
PLUGIN_SIZE = 0x600

INST_VA = PLUGIN_LOAD + INST_OFF
LOG_VA = PLUGIN_LOAD + LOG_OFF
SYNC_VA = PLUGIN_LOAD + SYNC_OFF
STUB_VA = PLUGIN_LOAD + STUB_OFF
HELPER_VA = PLUGIN_LOAD + HELPER_OFF

LUT_VA = 0x847D1000
RBUF_VA = 0x847D2000
LOG_BUF = 0x847D3000
TRAMP_VA = A.LOADER_BRIDGE_RT + 0xF00          # 0x847C0F00

HOOK_VA = A.program_link_to_runtime(0x041DC506)   # 0x8405C506
HOOK_ORIG = 0xFB37F7FF
ORIG_RT = A.program_link_to_runtime(0x041DBB78)
FS_PARSE = A.program_link_to_runtime(0x0437F534)
FS_OPEN = A.program_link_to_runtime(0x042E8268)
FS_READ = A.program_link_to_runtime(0x042E8490)
FS_WRITE = A.program_link_to_runtime(0x042E8552)
FS_CLOSE = A.program_link_to_runtime(0x042E839E)
FS_FLUSH = A.program_link_to_runtime(0x043C285E)
DCACHE_CLEAN = A.program_link_to_runtime(0x044CAFFC)
DCACHE = A.program_link_to_runtime(0x044CAF3C)
ICACHE = A.program_link_to_runtime(0x044CB110)

LOWBUF = 0x0639A140
CRC_TABLE = 0x847C1000
MAGIC_SLOT = 0x847C0D80
STATUS_SLOT = 0x847C0D84
COUNT_SLOT = 0x847C0D88
UNIT_SLOT = 0x847C0D8C
IDX_SLOT = 0x847C0D90
CRC_SLOT = 0x847C0D94
MAGIC = 0x314C4553                                # "SEL1"
LUT_MAGIC = 0x3054554C                            # "LUT0"
G95LUT_SIZE = 2948
TABLE_BYTES = 2916
PATH_LUT = b"A:" + bytes([92]) + b"G95LUT.BIN" + bytes([0])
PATH_LOG = b"A:" + bytes([92]) + b"G95LOG.TXT" + bytes([0])


def mm(reg: str, value: int) -> list[str]:
    return [f"movw {reg}, #0x{value & 0xFFFF:04x}",
            f"movt {reg}, #0x{(value >> 16) & 0xFFFF:04x}"]


def assemble(src: list[str], addr: int, label: str) -> bytes:
    from keystone import Ks, KS_ARCH_ARM, KS_MODE_THUMB
    ks = Ks(KS_ARCH_ARM, KS_MODE_THUMB)
    enc, _ = ks.asm("\n".join(src), addr)
    if enc is None:
        raise SystemExit(f"{label} assembly failed")
    return bytes(enc)


def assemble_arm(src: str, addr: int, label: str) -> bytes:
    from keystone import Ks, KS_ARCH_ARM, KS_MODE_ARM
    ks = Ks(KS_ARCH_ARM, KS_MODE_ARM)
    enc, _ = ks.asm(src, addr)
    if enc is None:
        raise SystemExit(f"{label} assembly failed")
    return bytes(enc)


def decoded_bls(code: bytes, base: int) -> list[tuple[int, int]]:
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    return [(ins.address, int(ins.op_str.lstrip("#"), 16))
            for ins in md.disasm(code, base) if ins.mnemonic == "bl"]


def fix_external_bls(code: bytes, base: int, targets: list[int]) -> bytes:
    """Re-encode every BL that leaves this block at its final address.

    Keystone resolves `bl #<absolute>` before its branch-relaxation pass. If an
    earlier conditional branch is later widened, the BL moves but its immediate
    does not, so the call lands a few bytes past the callee entry (skipping the
    push/sub and corrupting the caller's stack). BLs to labels inside the block
    are symbol fixups and are already correct; only external calls are patched.
    """
    out = bytearray(code)
    ext = [addr for addr, t in decoded_bls(code, base)
           if not (base <= t < base + len(code))]
    assert len(ext) == len(targets), (hex(base), ext, targets)
    for addr, tgt in zip(ext, targets):
        enc = assemble([f"bl #{tgt:#x}"], addr, "bl fixup")
        assert len(enc) == 4
        out[addr - base:addr - base + 4] = enc
    got = [t for _, t in decoded_bls(bytes(out), base)
           if not (base <= t < base + len(code))]
    assert got == targets, (hex(base), got, targets)
    return bytes(out)


def crc32_bitwise(data: bytes) -> int:
    crc = 0xFFFFFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xEDB88320 if crc & 1 else crc >> 1
    return crc ^ 0xFFFFFFFF


def build_tramp() -> bytes:
    src = [
        # Entered via BL from the site1 hook; r0 = active LUT section.
        "push {r0-r3, lr}",
        *mm("r12", STUB_VA + 1),
        "blx r12",
        "pop {r0-r3, lr}",
        f"b.w #{ORIG_RT:#x}",
    ]
    return assemble(src, TRAMP_VA, "trampoline")


def build_stub() -> bytes:
    src = [
        "push {r0-r7, lr}",
        # r0 is the ACTIVE LUT section pointer (image + 0x14E4).
        "mov r4, r0",
        f"movs r1, #{LUT_FLAGS}",
        "strb r1, [r4, #4]",
        "movs r1, #0",
        "strh r1, [r4, #6]",
        "movs r1, #7",
        "str r1, [r4, #8]",
        *mm("r1", LUT_VA),
        "adds r0, r4, #0xc",
        "movw r2, #729",
        "copy_lut:",
        "ldr r3, [r1], #4",
        "str r3, [r0], #4",
        "subs r2, #1",
        "bne copy_lut",
        "movw r3, #0x0001",
        "movt r3, #0x4c00",
        "str r3, [r0]",
        "movw r3, #0x5800",
        "movt r3, #0x4c33",
        "str r3, [r0, #4]",
        *mm("r5", COUNT_SLOT),
        "ldr r6, [r5]",
        "adds r6, #1",
        "str r6, [r5]",
        "ldrb r6, [r4]",
        *mm("r7", UNIT_SLOT),
        "strb r6, [r7]",
        "pop {r0-r7, pc}",
    ]
    return assemble(src, STUB_VA, "stub")


def build_sync() -> bytes:
    src = [
        "push {r4-r7, lr}",
        *mm("r0", PLUGIN_LOAD), *mm("r1", PLUGIN_SIZE),
        *mm("r12", DCACHE_CLEAN), "blx r12",
        *mm("r0", TRAMP_VA), "movs r1, #0x40",
        *mm("r12", DCACHE_CLEAN), "blx r12",
        *mm("r0", HOOK_VA & ~0x3F), "movs r1, #0x80",
        *mm("r12", DCACHE_CLEAN), "blx r12",
        *mm("r12", HELPER_VA), "blx r12",
        "pop {r4-r7, pc}",
    ]
    return assemble(src, SYNC_VA, "sync")


def build_helper() -> bytes:
    src = """
        mov r0, #0
        mcr p15, 0, r0, c7, c1, 0
        mcr p15, 0, r0, c7, c1, 6
        mcr p15, 0, r0, c7, c10, 4
        mcr p15, 0, r0, c7, c5, 4
        bx lr
    """
    return assemble_arm(src, HELPER_VA, "helper")


def build_log() -> bytes:
    src = [
        "push {r4-r7, lr}",
        "sub sp, #0x40",
        "mov r7, r0",
        "mov r6, r1",
        *mm("r0", PLUGIN_LOAD + PATH_OFF + len(PATH_LUT)),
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
    return assemble(src, LOG_VA, "log")


def build_installer(bl_word: int) -> bytes:
    src = [
        "push {r4-r11, lr}",
        "sub sp, #0x54",
        # defaults: status=E2, idx=FFFF, total=0, crc=0
        "movs r0, #0xE2",
        "str r0, [sp, #0x14]",
        "movw r0, #0xFFFF",
        "str r0, [sp, #0x18]",
        "movs r0, #0",
        "str r0, [sp, #0x10]",
        "str r0, [sp, #0x1C]",
        # magic slot
        *mm("r0", MAGIC_SLOT),
        *mm("r1", MAGIC),
        "str r1, [r0]",
        # parse A:\G95LUT.BIN
        *mm("r0", PLUGIN_LOAD + PATH_OFF),
        "add r1, sp, #0x20",
        "add r2, sp, #0x24",
        f"bl #{FS_PARSE:#x}",
        "cmp r0, #0",
        "bne err",
        # open for read (mode 2)
        "movs r0, #2",
        "str r0, [sp]",
        "movs r0, #0",
        "str r0, [sp, #4]",
        "ldr r0, [sp, #0x20]",
        "add r1, sp, #0x08",
        "ldr r2, [sp, #0x24]",
        "movs r3, #2",
        f"bl #{FS_OPEN:#x}",
        "cmp r0, #0",
        "bne err",
        # read 2948 bytes in 0x148 chunks
        "read_loop:",
        "ldr r0, [sp, #0x10]",
        "movw r1, #0x0B84",
        "cmp r0, r1",
        "bhs read_done",
        "movs r0, #0",
        "str r0, [sp]",
        "str r0, [sp, #4]",
        "ldr r0, [sp, #0x08]",
        *mm("r1", LOWBUF),
        "movw r2, #0x0148",
        "add r3, sp, #0x0C",
        f"bl #{FS_READ:#x}",
        "cmp r0, #0",
        "bne err",
        "ldr r6, [sp, #0x0C]",
        "cmp r6, #0",
        "beq err",
        *mm("r4", LOWBUF),
        *mm("r5", RBUF_VA),
        "ldr r0, [sp, #0x10]",
        "add r5, r5, r0",
        "copy_loop:",
        "ldrb r0, [r4]",
        "strb r0, [r5]",
        "adds r4, #1",
        "adds r5, #1",
        "subs r6, #1",
        "bne copy_loop",
        "ldr r0, [sp, #0x10]",
        "ldr r1, [sp, #0x0C]",
        "add r0, r0, r1",
        "str r0, [sp, #0x10]",
        "b read_loop",
        "read_done:",
        "ldr r0, [sp, #0x08]",
        "movs r1, #0",
        f"bl #{FS_CLOSE:#x}",
        # header checks
        *mm("r4", RBUF_VA),
        "ldr r0, [r4]",
        *mm("r1", LUT_MAGIC),
        "cmp r0, r1",
        "bne err",
        "ldrh r0, [r4, #4]",
        "cmp r0, #1",
        "bne err",
        "ldrh r0, [r4, #0xA]",
        "cmp r0, #16",
        "bhi err",
        "ldrh r0, [r4, #8]",
        "str r0, [sp, #0x18]",
        "ldrh r0, [r4, #6]",
        "tst r0, #1",
        "bne off_path",
        "ldrh r0, [r4, #8]",
        "movw r1, #0xFFFF",
        "cmp r0, r1",
        "beq off_path",
        "ldr r0, [r4, #0xC]",
        "str r0, [sp, #0x1C]",
        # CRC32 of the 2916-byte table with the loader's table at 0x847C1000
        "movw r8, #0xFFFF",
        "movt r8, #0xFFFF",
        "add r9, r4, #0x20",
        "movw r10, #0x0B64",
        *mm("r11", CRC_TABLE),
        "crc_loop:",
        "ldrb r2, [r9]",
        "adds r9, #1",
        "eor r3, r8, r2",
        "uxtb r3, r3",
        "lsls r3, r3, #2",
        "ldr r3, [r11, r3]",
        "lsrs r8, r8, #8",
        "eor r8, r8, r3",
        "subs r10, #1",
        "bne crc_loop",
        "mvns r8, r8",
        "ldr r0, [sp, #0x1C]",
        "cmp r8, r0",
        "bne err",
        # copy table to LUT_VA
        "add r0, r4, #0x20",
        *mm("r1", LUT_VA),
        "movw r2, #729",
        "copy_table:",
        "ldr r3, [r0], #4",
        "str r3, [r1], #4",
        "subs r2, #1",
        "bne copy_table",
        # hook
        *mm("r0", HOOK_VA),
        "ldrh r1, [r0]",
        "ldrh r2, [r0, #2]",
        "orr r1, r1, r2, lsl #16",
        *mm("r2", HOOK_ORIG),
        "cmp r1, r2",
        "beq do_install",
        *mm("r2", bl_word),
        "cmp r1, r2",
        "beq already",
        "movs r0, #0xEE",
        "str r0, [sp, #0x14]",
        "b log_path",
        "already:",
        "movs r0, #0xA6",
        "str r0, [sp, #0x14]",
        "b log_path",
        "do_install:",
        *mm("r0", TRAMP_VA),
        *mm("r1", PLUGIN_LOAD + TRAMP_OFF),
        "movs r2, #5",
        "copy_tramp:",
        "ldr r3, [r1], #4",
        "str r3, [r0], #4",
        "subs r2, #1",
        "bne copy_tramp",
        *mm("r0", HOOK_VA),
        *mm("r1", bl_word),
        "strh r1, [r0]",
        "lsrs r1, r1, #16",
        "strh r1, [r0, #2]",
        f"bl #{SYNC_VA:#x}",
        "movs r0, #0xA5",
        "str r0, [sp, #0x14]",
        "b log_path",
        "off_path:",
        "movs r0, #0xE1",
        "str r0, [sp, #0x14]",
        "b log_path",
        "err:",
        "movs r0, #0xE2",
        "str r0, [sp, #0x14]",
        "log_path:",
        # log text
        *mm("r4", LOG_BUF),
        "movw r0, #0x3947",
        "movt r0, #0x5335",
        "str r0, [r4]",
        "movw r0, #0x4C45",
        "movt r0, #0x0A31",
        "str r0, [r4, #4]",
        "adds r4, #8",
        "movw r0, #0x4448",
        "movt r0, #0x3A52",
        "str r0, [r4]",
        "adds r4, #4",
        *mm("r5", RBUF_VA),
        "movs r6, #32",
        "hex_hdr_loop:",
        "ldrb r0, [r5]",
        "adds r5, #1",
        "movs r1, r0",
        "lsrs r1, r1, #4",
        "bl hex_nib",
        "strb r2, [r4]",
        "adds r4, #1",
        "movs r1, r0",
        "ands r1, r1, #0xF",
        "bl hex_nib",
        "strb r2, [r4]",
        "adds r4, #1",
        "subs r6, #1",
        "bne hex_hdr_loop",
        "movw r0, #0x530A",
        "movt r0, #0x3A54",
        "str r0, [r4]",
        "adds r4, #4",
        "ldrb r0, [sp, #0x14]",
        "movs r1, r0",
        "lsrs r1, r1, #4",
        "bl hex_nib",
        "strb r2, [r4]",
        "adds r4, #1",
        "ldrb r0, [sp, #0x14]",
        "movs r1, r0",
        "ands r1, r1, #0xF",
        "bl hex_nib",
        "strb r2, [r4]",
        "adds r4, #1",
        "movs r0, #0x0A",
        "strb r0, [r4]",
        "adds r4, #1",
        "movs r0, #0x53",
        "strb r0, [r4]",
        "adds r4, #1",
        "movs r0, #0x3A",
        "strb r0, [r4]",
        "adds r4, #1",
        "ldrh r0, [sp, #0x18]",
        "movs r1, r0",
        "lsrs r1, r1, #12",
        "bl hex_nib",
        "strb r2, [r4]",
        "adds r4, #1",
        "ldrh r0, [sp, #0x18]",
        "movs r1, r0",
        "lsrs r1, r1, #8",
        "ands r1, r1, #0xF",
        "bl hex_nib",
        "strb r2, [r4]",
        "adds r4, #1",
        "ldrh r0, [sp, #0x18]",
        "movs r1, r0",
        "lsrs r1, r1, #4",
        "ands r1, r1, #0xF",
        "bl hex_nib",
        "strb r2, [r4]",
        "adds r4, #1",
        "ldrh r0, [sp, #0x18]",
        "movs r1, r0",
        "ands r1, r1, #0xF",
        "bl hex_nib",
        "strb r2, [r4]",
        "adds r4, #1",
        "movw r0, #0x520A",
        "movt r0, #0x3A44",
        "str r0, [r4]",
        "adds r4, #4",
        "ldrh r0, [sp, #0x10]",
        "movs r1, r0",
        "lsrs r1, r1, #12",
        "bl hex_nib",
        "strb r2, [r4]",
        "adds r4, #1",
        "ldrh r0, [sp, #0x10]",
        "movs r1, r0",
        "lsrs r1, r1, #8",
        "ands r1, r1, #0xF",
        "bl hex_nib",
        "strb r2, [r4]",
        "adds r4, #1",
        "ldrh r0, [sp, #0x10]",
        "movs r1, r0",
        "lsrs r1, r1, #4",
        "ands r1, r1, #0xF",
        "bl hex_nib",
        "strb r2, [r4]",
        "adds r4, #1",
        "ldrh r0, [sp, #0x10]",
        "movs r1, r0",
        "ands r1, r1, #0xF",
        "bl hex_nib",
        "strb r2, [r4]",
        "adds r4, #1",
        "movs r0, #0x0A",
        "strb r0, [r4]",
        "adds r4, #1",
        *mm("r1", LOG_BUF),
        "subs r1, r4, r1",
        *mm("r0", LOG_BUF),
        f"bl #{LOG_VA:#x}",
        # RAM diagnostics
        *mm("r0", STATUS_SLOT),
        "ldr r1, [sp, #0x14]",
        "str r1, [r0]",
        *mm("r0", IDX_SLOT),
        "ldr r1, [sp, #0x18]",
        "str r1, [r0]",
        *mm("r0", CRC_SLOT),
        "ldr r1, [sp, #0x1C]",
        "str r1, [r0]",
        "add sp, #0x54",
        "pop {r4-r11, pc}",
        # nibble -> ASCII
        "hex_nib:",
        "cmp r1, #10",
        "blo hex_digit",
        "adds r1, #0x37",
        "b hex_out",
        "hex_digit:",
        "adds r1, #0x30",
        "hex_out:",
        "mov r2, r1",
        "bx lr",
    ]
    return assemble(src, INST_VA, "installer")


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    new_bl = assemble([f"bl #{TRAMP_VA:#x}"], HOOK_VA, "hook bl")
    assert len(new_bl) == 4
    bl_word = struct.unpack("<I", new_bl)[0]

    tramp = build_tramp()
    stub = build_stub()
    sync = build_sync()
    helper = build_helper()
    logfn = fix_external_bls(
        build_log(), LOG_VA,
        [FS_PARSE, FS_OPEN, FS_WRITE, FS_CLOSE, FS_FLUSH])
    inst = fix_external_bls(
        build_installer(bl_word), INST_VA,
        [FS_PARSE, FS_OPEN, FS_READ, FS_CLOSE, SYNC_VA, LOG_VA])

    assert len(tramp) <= TRAMP_MAX, hex(len(tramp))
    assert len(stub) <= STUB_MAX, hex(len(stub))
    assert len(sync) <= SYNC_MAX, hex(len(sync))
    assert len(helper) <= 0x20, hex(len(helper))
    assert len(logfn) <= LOG_MAX, hex(len(logfn))
    assert len(inst) <= INST_MAX, hex(len(inst))

    blob = bytearray(PLUGIN_SIZE)
    blob[INST_OFF:INST_OFF + len(inst)] = inst
    blob[LOG_OFF:LOG_OFF + len(logfn)] = logfn
    blob[SYNC_OFF:SYNC_OFF + len(sync)] = sync
    blob[TRAMP_OFF:TRAMP_OFF + len(tramp)] = tramp
    blob[STUB_OFF:STUB_OFF + len(stub)] = stub
    blob[PATH_OFF:PATH_OFF + len(PATH_LUT)] = PATH_LUT
    off = PATH_OFF + len(PATH_LUT)
    blob[off:off + len(PATH_LOG)] = PATH_LOG
    blob[HELPER_OFF:HELPER_OFF + len(helper)] = helper

    assert INST_OFF + len(inst) <= LOG_OFF
    assert LOG_OFF + len(logfn) <= SYNC_OFF
    assert SYNC_OFF + len(sync) <= TRAMP_OFF
    assert TRAMP_OFF + len(tramp) <= STUB_OFF
    assert STUB_OFF + len(stub) <= PATH_OFF
    assert PATH_OFF + len(PATH_LUT) + len(PATH_LOG) <= HELPER_OFF
    assert HELPER_OFF + len(helper) <= PLUGIN_SIZE

    hdr = bytearray(HDR)
    hdr[0:4] = b"G95P"
    struct.pack_into("<HHIIIIII", hdr, 4, 1, HDR, PLUGIN_SIZE, HDR,
                     PLUGIN_LOAD, 0, 1, 1)
    blob[0:HDR] = hdr
    crc = crc32_bitwise(bytes(blob))
    assert crc == (zlib.crc32(bytes(blob)) & 0xFFFFFFFF)
    struct.pack_into("<I", blob, 0x14, crc)
    check = bytearray(blob)
    struct.pack_into("<I", check, 0x14, 0)
    assert crc32_bitwise(bytes(check)) == crc
    open(OUT, "wb").write(bytes(blob))

    report = {
        "plugin": OUT, "size": PLUGIN_SIZE,
        "sha256": hashlib.sha256(bytes(blob)).hexdigest(),
        "flags": LUT_FLAGS,
        "hook_va": hex(HOOK_VA), "hook_orig": hex(HOOK_ORIG),
        "new_bl": new_bl.hex(), "orig_func": hex(ORIG_RT),
        "tramp_va": hex(TRAMP_VA), "stub_va": hex(STUB_VA),
        "lut_va": hex(LUT_VA), "rbuf_va": hex(RBUF_VA),
        "log_buf": hex(LOG_BUF), "lowbuf": hex(LOWBUF),
        "crc_table": hex(CRC_TABLE),
        "paths": [PATH_LUT.decode("latin1"), PATH_LOG.decode("latin1")],
        "installer_len": len(inst), "log_len": len(logfn),
        "stub_len": len(stub), "sync_len": len(sync),
        "layout": {"inst": hex(INST_OFF), "log": hex(LOG_OFF),
                   "sync": hex(SYNC_OFF), "tramp": hex(TRAMP_OFF),
                   "stub": hex(STUB_OFF), "paths": hex(PATH_OFF),
                   "helper": hex(HELPER_OFF)},
    }
    open(REPORT, "w", encoding="utf-8").write(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    print("built", OUT)


if __name__ == "__main__":
    main()
