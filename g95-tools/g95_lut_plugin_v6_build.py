#!/usr/bin/env python3
"""Build LUT plugin v6 (Classic Neg): hook the LUT-section commit, NOVA-style.

The v2 hook at 0x4227B2E (bank copy) never fired on live view/photo. The
image register-image builder calls the LUT commit 0x41DBB78 at 0x41DC506
with r0 = image + 0x14E4; hooking that BL lets the wrapper edit the LUT
section and tail-jump to the original commit (NOVA's "edit the register
image before the push" pattern).

  * every firmware target comes from g95_addr.py;
  * NOVA-style code patch: two halfword stores (2-byte aligned site),
    dcache_clean(hook & ~0x3f, 0x80), then ICIALLUIS/BPIALLIS + DSB/ISB
    (broadcast to all four cores);
  * A:\\G95LOG.TXT gets S1 (entry) and S2 (install done).

Layout (plugin at 0x847D0000):
  0x020 installer, 0x120 log, 0x220 trampoline copy (-> 0x847C0F00),
  0x260 edit stub, 0x300 LUT nodes, 0xE80 path/records, 0xF00 broadcast helper.
Output: archive/experiments/lut_film_classic_neg/G95LDR.BIN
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

OUT_DIR = os.path.join(BASE, "archive/experiments/lut_film_classic_neg")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "lut_plugin_v6_classic_neg_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT
HDR = 0x20
INST_OFF = 0x020
INST_MAX = 0x100
LOG_OFF = 0x120
LOG_MAX = 0x100
SYNC_OFF = 0x1A0
SYNC_MAX = 0x80
TRAMP_OFF = 0x220
TRAMP_MAX = 0x40
STUB_OFF = 0x260
STUB_MAX = 0x80
LUT_OFF = 0x300
LUT_NODES = 729
LUT_BYTES = LUT_NODES * 4
PATH_OFF = 0xE80
REC1_OFF = 0xEA0
REC2_OFF = 0xEB0
HELPER_OFF = 0xF00
PLUGIN_SIZE = 0xF20

TRAMP_VA = A.LOADER_BRIDGE_RT + 0xF00          # 0x847C0F00 (free gap)
INST_VA = PLUGIN_LOAD + INST_OFF
LOG_VA = PLUGIN_LOAD + LOG_OFF
SYNC_VA = PLUGIN_LOAD + SYNC_OFF
STUB_VA = PLUGIN_LOAD + STUB_OFF
LUT_VA = PLUGIN_LOAD + LUT_OFF
PATH_VA = PLUGIN_LOAD + PATH_OFF
REC1_VA = PLUGIN_LOAD + REC1_OFF
REC2_VA = PLUGIN_LOAD + REC2_OFF
HELPER_VA = PLUGIN_LOAD + HELPER_OFF

HOOK_VA = A.program_link_to_runtime(0x041DC506)   # 0x8405C506
HOOK_ORIG = 0xFB37F7FF                            # ff f7 37 fb = bl 0x41DBB78
ORIG_RT = A.program_link_to_runtime(0x041DBB78)   # 0x8405BB78 LUT commit
FS_PARSE = A.program_link_to_runtime(0x0437F534)
FS_OPEN = A.program_link_to_runtime(0x042E8268)
FS_WRITE = A.program_link_to_runtime(0x042E8552)
FS_CLOSE = A.program_link_to_runtime(0x042E839E)
FS_FLUSH = A.program_link_to_runtime(0x043C285E)
DCACHE = A.program_link_to_runtime(0x044CAF3C)
DCACHE_CLEAN = A.program_link_to_runtime(0x044CAFFC)   # dcache_clean(addr, len)
ICACHE = A.program_link_to_runtime(0x044CB110)
SECTION = 0x075549B8 + 0x14E4                     # 0x07555E9C

MAGIC_SLOT = 0x847C0D80
STATUS_SLOT = 0x847C0D84
COUNT_SLOT = 0x847C0D88
UNIT_SLOT = 0x847C0D8C
MAGIC = 0x54364C55                                # "UL6T"

PATH_BYTES = b"A:" + bytes([92]) + b"G95LOG.TXT" + bytes([0])
REC1 = b"LUT06 S1" + bytes(8)
REC2 = b"LUT06 S2" + bytes(8)
assert len(PATH_BYTES) <= REC1_OFF - PATH_OFF
assert len(REC1) == len(REC2) == 16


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


def crc32_bitwise(data: bytes) -> int:
    crc = 0xFFFFFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xEDB88320 if crc & 1 else crc >> 1
    return crc ^ 0xFFFFFFFF


NOVALUTS = os.path.join(BASE, "third_party/repos/nova_dl/extracted/NOVALUTS.BIN")
FILM_NAME = "Classic Neg"

def load_record(path: str, name: str):
    d = open(path, "rb").read()
    if d[:4] != b"NLUT":
        raise SystemExit("NOVALUTS magic mismatch")
    n, rs = struct.unpack_from("<HH", d, 4)
    for i in range(n):
        off = 8 + i * rs
        rec_name = d[off:off + 20].split(bytes([0]))[0].decode("ascii", "replace")
        if rec_name == name:
            return i, d[off + 24:off + 24 + 2187]
    raise SystemExit(f"film record not found: {name}")

RECORD_INDEX, RECORD_TABLE = load_record(NOVALUTS, FILM_NAME)

def pack_logical(lut: bytes) -> bytes:
    """NOVA lut3d_pack: logical (iy*9+icb)*9+icr table -> 8 sub-lattices."""
    if len(lut) != 2187:
        raise SystemExit(f"logical table must be 2187 bytes, got {len(lut)}")
    grp_order = (0, 4, 1, 2, 5, 6, 3, 7)
    packed = bytearray(LUT_BYTES)
    n = 0
    for d in range(8):
        pb, pc, pa = d & 1, (d >> 1) & 1, (d >> 2) & 1
        for g in range(8):
            want = grp_order[g]
            for i in range(pa, 9, 2):
                for k in range(pc, 9, 2):
                    for j in range(pb, 9, 2):
                        m = ((i == 8) << 2) | ((j == 8) << 1) | (k == 8)
                        if m != want:
                            continue
                        e = ((i * 9 + k) * 9 + j) * 3
                        a = lut[e] & 63
                        bc = (lut[e + 2] & 63) | ((lut[e + 1] & 63) << 6)
                        struct.pack_into("<HH", packed, 4 * n, a, bc)
                        n += 1
    assert n == 729, n
    return bytes(packed)

def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)

    # ---- trampoline (executes at TRAMP_VA) ----
    tramp_src = [
        # Entered via BL from 0x8405C506 with r0 = image + 0x14E4.
        # Edit the section, restore the caller's r0-r3, tail-jump to the
        # original LUT commit (transparent, same return address).
        "push {r0-r3, lr}",
        *mm("r12", STUB_VA + 1),
        "blx r12",
        "pop {r0-r3, lr}",
        f"b.w #{ORIG_RT:#x}",
    ]
    tramp = assemble(tramp_src, TRAMP_VA, "trampoline")
    assert len(tramp) <= TRAMP_MAX, hex(len(tramp))

    # ---- edit stub (executes at STUB_VA, called by the trampoline) ----
    stub_src = [
        "push {r0-r7, lr}",
        # r0 is the ACTIVE LUT section pointer (image + 0x14E4), passed by
        # the caller of the commit. Do NOT overwrite it with bank 0.
        "mov r4, r0",
        "movs r1, #5",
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
    stub = assemble(stub_src, STUB_VA, "stub")
    assert len(stub) <= STUB_MAX, hex(len(stub))

    # ---- log function (FS writes; only called from the UI-task installer) ----
    log_src = [
        "push {r4-r7, lr}",
        "sub sp, #0x40",
        "mov r7, r0",
        *mm("r0", PATH_VA),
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
        "movs r2, #16",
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
    logfn = assemble(log_src, LOG_VA, "log")
    assert len(logfn) <= LOG_MAX, hex(len(logfn))

    # ---- full cache sync (NOVA fwdisp cache_sync): clean the plugin image,
    # the trampoline copy and the hook line to PoU, then broadcast ICIALLUIS/
    # BPIALLIS. Without this the image core may fetch stale code/data. ----
    sync_src = [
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
    sync = assemble(sync_src, SYNC_VA, "sync")
    assert len(sync) <= SYNC_MAX, hex(len(sync))
    assert SYNC_OFF + len(sync) <= TRAMP_OFF

    # ---- ARM broadcast cache helper (executes at HELPER_VA, even=ARM) ----
    helper_src = """
        mov r0, #0
        mcr p15, 0, r0, c7, c1, 0
        mcr p15, 0, r0, c7, c1, 6
        mcr p15, 0, r0, c7, c10, 4
        mcr p15, 0, r0, c7, c5, 4
        bx lr
    """
    helper = assemble_arm(helper_src, HELPER_VA, "broadcast cache helper")
    assert len(helper) <= 0x20, hex(len(helper))

    # ---- installer (entry at PLUGIN_LOAD+0x20) ----
    new_bl = assemble([f"bl #{TRAMP_VA:#x}"], HOOK_VA, "hook bl")
    assert len(new_bl) == 4
    bl_word = struct.unpack("<I", new_bl)[0]
    inst_src = [
        "push {r4-r11, lr}",
        "sub sp, #4",
        *mm("r0", REC1_VA),
        f"bl #{LOG_VA:#x}",
        *mm("r0", HOOK_VA),
        "ldrh r1, [r0]",
        "ldrh r2, [r0, #2]",
        "orr r1, r1, r2, lsl #16",
        *mm("r2", HOOK_ORIG),
        "cmp r1, r2",
        "beq do_install",
        *mm("r2", bl_word),
        "cmp r1, r2",
        "beq already_installed",
        "b install_fail",
        "do_install:",
        *mm("r0", TRAMP_VA),
        *mm("r1", PLUGIN_LOAD + TRAMP_OFF),
        f"movs r2, #{(len(tramp) + 3) // 4:#x}",
        "copy_tramp:",
        "ldr r3, [r1], #4",
        "str r3, [r0], #4",
        "subs r2, #1",
        "bne copy_tramp",
        *mm("r0", HOOK_VA),
        *mm("r1", bl_word),
        # hook is 2-byte aligned: two halfword stores (NOVA's p_code_patch
        # avoids an unaligned 32-bit store when alignment faults may be on).
        "strh r1, [r0]",
        "lsrs r1, r1, #16",
        "strh r1, [r0, #2]",
        # NOVA-style full sync: plugin image + trampoline + hook line to PoU,
        # then ICIALLUIS/BPIALLIS broadcast to all four cores.
        f"bl #{SYNC_VA:#x}",
        *mm("r0", STATUS_SLOT),
        "movs r1, #0xa5",
        "str r1, [r0]",
        "b install_done",
        "already_installed:",
        *mm("r0", STATUS_SLOT),
        "movs r1, #0xa6",
        "str r1, [r0]",
        "b install_done",
        "install_fail:",
        *mm("r0", STATUS_SLOT),
        "movs r1, #0xee",
        "str r1, [r0]",
        "install_done:",
        *mm("r0", REC2_VA),
        f"bl #{LOG_VA:#x}",
        *mm("r0", MAGIC_SLOT),
        *mm("r1", MAGIC),
        "str r1, [r0]",
        "add sp, #4",
        "pop {r4-r11, pc}",
    ]
    inst = assemble(inst_src, INST_VA, "installer")
    assert len(inst) <= INST_MAX, hex(len(inst))

    # ---- assemble plugin image ----
    blob = bytearray(PLUGIN_SIZE)
    blob[INST_OFF:INST_OFF + len(inst)] = inst
    blob[LOG_OFF:LOG_OFF + len(logfn)] = logfn
    blob[SYNC_OFF:SYNC_OFF + len(sync)] = sync
    blob[TRAMP_OFF:TRAMP_OFF + len(tramp)] = tramp
    blob[STUB_OFF:STUB_OFF + len(stub)] = stub
    blob[LUT_OFF:LUT_OFF + LUT_BYTES] = pack_logical(RECORD_TABLE)
    blob[PATH_OFF:PATH_OFF + len(PATH_BYTES)] = PATH_BYTES
    blob[REC1_OFF:REC1_OFF + 16] = REC1
    blob[REC2_OFF:REC2_OFF + 16] = REC2
    blob[HELPER_OFF:HELPER_OFF + len(helper)] = helper
    assert HELPER_OFF + len(helper) <= PLUGIN_SIZE
    # code/data overlap checks
    assert INST_OFF + len(inst) <= LOG_OFF
    assert LOG_OFF + len(logfn) <= TRAMP_OFF
    assert TRAMP_OFF + len(tramp) <= STUB_OFF
    assert STUB_OFF + len(stub) <= LUT_OFF
    assert LUT_OFF + LUT_BYTES <= PATH_OFF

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
        "plugin": OUT,
        "size": PLUGIN_SIZE,
        "sha256": hashlib.sha256(bytes(blob)).hexdigest(),
        "film": FILM_NAME,
        "record_index": RECORD_INDEX,
        "table_sha256": hashlib.sha256(RECORD_TABLE).hexdigest(),
        "hook_va": hex(HOOK_VA),
        "hook_orig": hex(HOOK_ORIG),
        "new_bl": new_bl.hex(),
        "orig_func": hex(ORIG_RT),
        "tramp_va": hex(TRAMP_VA),
        "tramp_len": len(tramp),
        "stub_va": hex(STUB_VA),
        "stub_len": len(stub),
        "installer_len": len(inst),
        "log_len": len(logfn),
        "sync_va": hex(SYNC_VA), "sync_len": len(sync),
        "lut_va": hex(LUT_VA),
        "section": "active r0 (image+0x14E4)",
        "flags": 5,
        "mode": 7,
        "log_path": PATH_BYTES.rstrip(b"\0").decode("latin1"),
        "records": [REC1.decode("latin1"), REC2.decode("latin1")],
        "cache_clean": hex(DCACHE_CLEAN),
        "broadcast_helper": [hex(HELPER_VA), len(helper)],
    }
    open(REPORT, "w", encoding="utf-8").write(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    print("built", OUT)


if __name__ == "__main__":
    main()
