#!/usr/bin/env python3
"""Build probe v20 — stage 35b-1e: read through the updater's own low buffer.

WHY
  probe18/19 (hardware) proved open/getsize/read/close all return 0 with the
  right size and count, but the bytes never showed up at the high test buffer
  0x847C0A00 — even after the full cache refresh. The SD card's G95T.TXT was
  then verified on a PC: it really contains "G95TEST0123..." (32 B, sha256
  24d0df53...). So the file and the call sequence are fine; the DELIVERY to
  that buffer is not.

  Static evidence (0x4167DC2): the FS read primitive branches on the buffer
  address.
    * buffer < 0x10000000 and 8-byte aligned -> read into a bounce buffer,
      then synchronous CPU memcpy to the caller's buffer (0x4328F64)
    * buffer >= 0x10000000 -> hand the caller buffer directly to the media
      driver (DMA path)
  Our test buffer was in the DMA path. The firmware's own update engine reads
  its .upd header into a LOW global buffer at 0x0639A140 (literal at
  0x43C12C4 -> 0x43C1554). So use exactly that buffer, then copy the bytes out
  with ordinary CPU loads/stores.

FLOW
  payload file 0x940800:
    parse_path -> &sp+0xac (drive), &sp+0xb0 (rel)
    dump drive, rel, and the 2 registry words at 0x05EC78C4/8
    open-for-read(r0 = [sp+0xac], &sp+0xa4, rel, 2, [sp]=2, [sp+4]=0)
    if rc==0: fs_getsize(handle,&sp+0x28) -> dump 64-bit size
              fs_write/read(handle, 0x0639A140, 32, &sp+0x20, 0, 0)
              copy 32 B 0x0639A140 -> 0x847C0A40
              magic4 0x47393553 -> 0x847C0144 (copy completed)
              close 0x42E839E(handle, 0)
              cache refresh 0x43C285E
    return to original callee 0x840F0C03

READ-BACK
  0x847C0110  open-for-read rc          (0 = ok)
  0x847C0114  fs_write/read rc         (0 = ok)
  0x847C011C  bytes read
  0x847C0124  parse drive out
  0x847C0128  parse rel out
  0x847C012C  registry[0] @ 0x05EC78C4
  0x847C0130  registry[1] @ 0x05EC78C8
  0x847C0134  fs_getsize rc
  0x847C0138  parse rc
  0x847C013C  close rc
  0x847C0144  magic4 0x47393553 = copy loop ran
  0x847C0150  file size (lo)
  0x847C0154  file size (hi)
  0x847C0A40  32 bytes adjudicated to the content ("G95TEST0123...")
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import lumix_aes5 as aes                                          # noqa: E402
import lumix_upd as upd                                           # noqa: E402

KEY_FILE = os.path.join(BASE, "g95-tools/g95_key.txt")
PROG = os.path.join(BASE, "firmware/decoded/03_program.bin")
OUT_DIR = os.path.join(BASE, "archive/probes/probe22")
PATCHED_PROG = os.path.join(OUT_DIR, "program_patched.bin")
OUT_IMG = os.path.join(OUT_DIR, "G95__V13.bin")
OUT_REPORT = os.path.join(OUT_DIR, "probe22_report.json")

LINK = 0x04000000
CPU_BASE = 0x03E80000
PHYS_BASE = 0x83E80000

HOOK_VA = 0x040F9060
HOOK_OFF = HOOK_VA - LINK
HOOK_STOCK = bytes.fromhex("77f1cffd")
CALLEE_VA = 0x04270C02

LOADER_OFF = 0x940000
LOADER_CPU = CPU_BASE + LOADER_OFF
LOADER_SIZE = 0x60
PAYLOAD_OFF = 0x940800
PAYLOAD_CPU = CPU_BASE + PAYLOAD_OFF
PAYLOAD_SIZE = 0x300
PATH_REL = 0x200
BUF_REL = 0x240
PATH_OFF = PAYLOAD_OFF + PATH_REL
PATH_PHYS = PHYS_BASE + PATH_OFF           # 0x847C0980
BUF_OFF = PAYLOAD_OFF + BUF_REL
BUF_PHYS = PHYS_BASE + BUF_OFF             # 0x847C0A00

MAGIC1_SLOT = 0x847C0100
MAGIC3_SLOT = 0x847C0108
OPEN_RC_SLOT = 0x847C0110
READ_RC_SLOT = 0x847C0114
COUNT_SLOT = 0x847C011C
MAGIC1 = 0x47393550
MAGIC3 = 0x47393552

FLUSH_VA = 0x043C285E
FLUSH_CPU = CPU_BASE + (FLUSH_VA - LINK)
PARSE_VA = 0x0437F534
PARSE_CPU = CPU_BASE + (PARSE_VA - LINK)    # 0x041FF534
OPEN_READ_VA = 0x042E8268
OPEN_READ_CPU = CPU_BASE + (OPEN_READ_VA - LINK)   # 0x04168268
GETSIZE_VA = 0x042E93F2
GETSIZE_CPU = CPU_BASE + (GETSIZE_VA - LINK)       # 0x041693F2
RW_VA = 0x042E8490
RW_CPU = CPU_BASE + (RW_VA - LINK)          # 0x04168490
CLOSE_VA = 0x042E839E
CLOSE_CPU = CPU_BASE + (CLOSE_VA - LINK)    # 0x0416839E
CALLEE_PHYS = PHYS_BASE + (CALLEE_VA - LINK)

PATH_BYTES = b'A:' + bytes([92]) + b'G95__V13.bin' + bytes([0])
REGISTRY_VA = 0x05EC78C4

BODY_VER_OFF = 0xE0000
BODY_VER_STOCK = (0x0122, 0x0122)
SHELL_VER = 0x0130
BODY_VER = 0x0100

LOADER_SRC = [
    "push {r0, r1, r2, r3, lr}",
    "movw r0, #0x3550", "movt r0, #0x4739",
    "movw r1, #0x0100", "movt r1, #0x847C",
    "str r0, [r1]",
    "bl #0x0424285E",
    "pop {r0, r1, r2, r3, lr}",
    "movw r12, #0x0801", "movt r12, #0x847C",
    "bx r12",
]

PAYLOAD_SRC = [
    "push {r0, r1, r2, r3, r4, lr}",
    "sub sp, #0xc0",
    "movs r4, #0",
    # MAGIC3
    "movw r0, #0x3552", "movt r0, #0x4739",
    "movw r1, #0x0108", "movt r1, #0x847C",
    "str r0, [r1]",
    "str r4, [sp, #0xa4]",
    "str r4, [sp, #0x20]",
    "str r4, [sp, #0x24]",
    "str r4, [sp, #0x28]",
    # parse_path("A:\G95__V13.bin", &sp+0xac, &sp+0xb0)
    "movw r0, #0x0A00", "movt r0, #0x847C",
    "add r1, sp, #0xac",
    "add r2, sp, #0xb0",
    "bl #0x041FF534",
    "movw r1, #0x0138", "movt r1, #0x847C",
    "str r0, [r1]",
    "ldr r0, [sp, #0xac]",
    "movw r1, #0x0124", "movt r1, #0x847C",
    "str r0, [r1]",
    "ldr r0, [sp, #0xb0]",
    "movw r1, #0x0128", "movt r1, #0x847C",
    "str r0, [r1]",
    # open-for-read
    "movs r0, #2",
    "str r0, [sp]",
    "str r4, [sp, #4]",
    "ldr r0, [sp, #0xac]",
    "add r1, sp, #0xa4",
    "ldr r2, [sp, #0xb0]",
    "movs r3, #2",
    "bl #0x04168268",
    "movw r1, #0x0110", "movt r1, #0x847C",
    "str r0, [r1]",
    "cmp r0, #0",
    "beq open_ok",
    "b done",
    "open_ok:",
    # fs_getsize(handle, &sp+0x30)
    "ldr r0, [sp, #0xa4]",
    "add r1, sp, #0x30",
    "bl #0x041693F2",
    "movw r1, #0x0134", "movt r1, #0x847C",
    "str r0, [r1]",
    "ldr r0, [sp, #0x30]",
    "movw r1, #0x0150", "movt r1, #0x847C",
    "str r0, [r1]",
    "ldr r0, [sp, #0x34]",
    "movw r1, #0x0154", "movt r1, #0x847C",
    "str r0, [r1]",
    # read1: 0x20 -> 0x0639A140
    "str r4, [sp]",
    "str r4, [sp, #4]",
    "ldr r0, [sp, #0xa4]",
    "movw r1, #0xA140", "movt r1, #0x0639",
    "movs r2, #0x20",
    "add r3, sp, #0x20",
    "bl #0x04168490",
    "movw r1, #0x0114", "movt r1, #0x847C",
    "str r0, [r1]",
    "ldr r0, [sp, #0x20]",
    "movw r1, #0x0118", "movt r1, #0x847C",
    "str r0, [r1]",
    "movw r0, #0xA140", "movt r0, #0x0639",
    "movw r1, #0x0C00", "movt r1, #0x847C",
    "movs r2, #8",
    "copy1:",
    "ldr r3, [r0]",
    "str r3, [r1]",
    "adds r0, #4",
    "adds r1, #4",
    "subs r2, #1",
    "bne copy1",
    # read2: 0x20 -> 0x0639A160
    "str r4, [sp]",
    "str r4, [sp, #4]",
    "ldr r0, [sp, #0xa4]",
    "movw r1, #0xA160", "movt r1, #0x0639",
    "movs r2, #0x20",
    "add r3, sp, #0x24",
    "bl #0x04168490",
    "movw r1, #0x011C", "movt r1, #0x847C",
    "str r0, [r1]",
    "ldr r0, [sp, #0x24]",
    "movw r1, #0x0120", "movt r1, #0x847C",
    "str r0, [r1]",
    "movw r0, #0xA160", "movt r0, #0x0639",
    "movw r1, #0x0C40", "movt r1, #0x847C",
    "movs r2, #8",
    "copy2:",
    "ldr r3, [r0]",
    "str r3, [r1]",
    "adds r0, #4",
    "adds r1, #4",
    "subs r2, #1",
    "bne copy2",
    # read3: 0x148 -> 0x0639A140
    "str r4, [sp]",
    "str r4, [sp, #4]",
    "ldr r0, [sp, #0xa4]",
    "movw r1, #0xA140", "movt r1, #0x0639",
    "movw r2, #0x0148",
    "add r3, sp, #0x28",
    "bl #0x04168490",
    "movw r1, #0x012C", "movt r1, #0x847C",
    "str r0, [r1]",
    "ldr r0, [sp, #0x28]",
    "movw r1, #0x0130", "movt r1, #0x847C",
    "str r0, [r1]",
    "movw r0, #0xA140", "movt r0, #0x0639",
    "movw r1, #0x0C80", "movt r1, #0x847C",
    "movs r2, #8",
    "copy3:",
    "ldr r3, [r0]",
    "str r3, [r1]",
    "adds r0, #4",
    "adds r1, #4",
    "subs r2, #1",
    "bne copy3",
    # magic4: all copies ran
    "movw r0, #0x3555", "movt r0, #0x4739",
    "movw r1, #0x0158", "movt r1, #0x847C",
    "str r0, [r1]",
    # close
    "ldr r0, [sp, #0xa4]",
    "movs r1, #0",
    "bl #0x0416839E",
    "movw r1, #0x013C", "movt r1, #0x847C",
    "str r0, [r1]",
    # cache refresh
    "bl #0x0424285E",
    "done:",
    "add sp, #0xc0",
    "pop {r0, r1, r2, r3, r4, lr}",
    "movw r12, #0x0C03", "movt r12, #0x840F",
    "bx r12",
]


def encode_bl(src_va: int, dst_va: int) -> bytes:
    imm = dst_va - (src_va + 4)
    if imm % 2 or not -0x1000000 <= imm <= 0xFFFFFE:
        raise ValueError(f"BL out of range: {imm:#x}")
    v = imm & 0x1FFFFFF
    s, i1, i2 = (v >> 24) & 1, (v >> 23) & 1, (v >> 22) & 1
    imm10, imm11 = (v >> 12) & 0x3FF, (v >> 1) & 0x7FF
    j1, j2 = ((~i1) & 1) ^ s, ((~i2) & 1) ^ s
    return struct.pack("<HH", 0xF000 | (s << 10) | imm10,
                       0xD000 | (j1 << 13) | (j2 << 11) | imm11)


def _norm(s: str) -> str:
    import re as _re
    t = s.replace(" ", "").lower()
    t = t.replace("pop.w", "pop").replace("push.w", "push").replace("strh.w", "strh").replace("ip", "r12")
    t = t.replace(",#0]", "]")

    def _num(mo):
        if mo.group(1) is not None:
            return f"#{int(mo.group(1), 16):x}"
        return f"#{int(mo.group(2)):x}"
    return _re.sub(r"#0x([0-9a-f]+)|#(\d+)", _num, t)


def assemble(src: list[str], cpu_va: int, size: int, label: str) -> bytes:
    from keystone import Ks, KS_ARCH_ARM, KS_MODE_THUMB
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB

    ks = Ks(KS_ARCH_ARM, KS_MODE_THUMB)
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    enc, _ = ks.asm("\n".join(src), cpu_va)
    code = bytes(enc)
    if len(code) > size:
        raise SystemExit(f"{label} too large: {len(code):#x} > {size:#x}")
    out = bytearray(size)
    out[:len(code)] = code

    got = {_norm(f"{i.mnemonic} {i.op_str}") for i in md.disasm(code, cpu_va)}
    BRANCHES = {"b", "bl", "bx", "beq", "bne", "blt", "bgt", "ble", "bge",
                "bhi", "bls", "bhs", "blo", "bcs", "bcc", "bmi", "bpl",
                "bvs", "bvc", "cbz", "cbnz"}
    missing = []
    for ln in src:
        if ln.strip().endswith(":"):
            continue                      # label definition, not an instruction
        want = _norm(ln)
        if want in got:
            continue
        parts = ln.split()
        mn = parts[0].lower()
        if mn in BRANCHES and len(parts) > 1 and not parts[1].startswith("#"):
            # a label operand resolves to a numeric target in disassembly
            if any(g.startswith(mn + "#") or g.startswith(mn + "0x")
                   or g.startswith(mn + "r") or g.startswith(mn + "0") for g in got):
                continue
        missing.append(ln)
    if missing:
        raise SystemExit(f"{label} round-trip failed: {missing}; got {sorted(got)}")
    return bytes(out), len(code)


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    prog = open(PROG, "rb").read()

    if prog[HOOK_OFF:HOOK_OFF + 4] != HOOK_STOCK:
        raise SystemExit(f"hook mismatch: {prog[HOOK_OFF:HOOK_OFF+4].hex()}")
    for off, size, what in ((LOADER_OFF, LOADER_SIZE, "loader"),
                            (PAYLOAD_OFF, PAYLOAD_SIZE, "payload")):
        if prog[off:off + size] != b"\xff" * size:
            raise SystemExit(f"{what} window not blank")
    if struct.unpack_from("<HH", prog, BODY_VER_OFF) != BODY_VER_STOCK:
        raise SystemExit("body version not stock")
    for va, name in ((PARSE_VA, "fs_parse_path"), (OPEN_READ_VA, "open-for-read"),
                     (GETSIZE_VA, "fs_getsize"), (RW_VA, "fs_write/read"),
                     (CLOSE_VA, "close"), (FLUSH_VA, "flush")):
        if prog[va - LINK:va - LINK + 2] == b"\xff\xff":
            raise SystemExit(f"{name} looks like padding at {va:#x}")

    loader, loader_len = assemble(LOADER_SRC, LOADER_CPU, LOADER_SIZE, "loader")
    payload, payload_len = assemble(PAYLOAD_SRC, PAYLOAD_CPU, PAYLOAD_SIZE, "payload")
    if loader_len > LOADER_SIZE:
        raise SystemExit("loader code overruns its window")
    if payload_len > PATH_REL:
        raise SystemExit(f"payload code {payload_len:#x} overlaps data at {PATH_REL:#x}")
    if PATH_REL + len(PATH_BYTES) > BUF_REL:
        raise SystemExit("path overlaps buffer")
    if BUF_REL + 32 > PAYLOAD_SIZE:
        raise SystemExit("buffer overruns payload window")
    code_region = payload[:payload_len]
    payload = bytearray(payload)
    payload[PATH_REL:PATH_REL + len(PATH_BYTES)] = PATH_BYTES
    payload[BUF_REL:BUF_REL + 32] = bytes(32)
    payload = bytes(payload)
    if payload[:payload_len] != code_region:
        raise SystemExit("payload code region was modified by data")
    print(f"layout  code {payload_len:#x} < path {PATH_REL:#x} < buf {BUF_REL:#x} < end {PAYLOAD_SIZE:#x}")

    bl = encode_bl(HOOK_VA, LINK + LOADER_OFF)
    patched = bytearray(prog)
    patched[HOOK_OFF:HOOK_OFF + 4] = bl
    patched[LOADER_OFF:LOADER_OFF + LOADER_SIZE] = loader
    patched[PAYLOAD_OFF:PAYLOAD_OFF + PAYLOAD_SIZE] = payload
    with open(PATCHED_PROG, "wb") as f:
        f.write(patched)

    print(f"hook    {HOOK_VA:#x} -> {bl.hex()}")
    print(f"loader  file {LOADER_OFF:#x} cpu {LOADER_CPU:#x}")
    print(f"payload file {PAYLOAD_OFF:#x} cpu {PAYLOAD_CPU:#x} ({len(PAYLOAD_SRC)} src lines)")
    print(f"path    file {PATH_OFF:#x} phys {PATH_PHYS:#x} = {PATH_BYTES!r}")
    print(f"buffer  file {BUF_OFF:#x} phys {BUF_PHYS:#x} (32 B)")
    print(f"calls   parse {PARSE_CPU:#x} openread {OPEN_READ_CPU:#x} "
          f"getsize {GETSIZE_CPU:#x} rw {RW_CPU:#x} close {CLOSE_CPU:#x}")

    cmd = [sys.executable, os.path.join(BASE, "g95-tools/g95_build_base.py"),
           "--build", "--program", PATCHED_PROG,
           "--shell-version", hex(SHELL_VER), "--body-version", hex(BODY_VER),
           "--out", OUT_IMG, "--report", OUT_REPORT]
    print("running builder ...")
    subprocess.run(cmd, check=True)

    img = open(OUT_IMG, "rb").read()
    rep = upd.parse(img)
    key = bytes.fromhex(open(KEY_FILE, encoding="utf-8").read().strip())
    pc = next(c for c in rep["components"] if c["name"] == "program")
    plain = aes.decode_cbc(img[pc["offset"]:pc["offset"] + pc["size"]],
                           bytes.fromhex(pc["iv"]), key)
    checks = {
        "hook_bl": plain[HOOK_OFF:HOOK_OFF + 4] == bl,
        "loader": plain[LOADER_OFF:LOADER_OFF + LOADER_SIZE] == loader,
        "payload": plain[PAYLOAD_OFF:PAYLOAD_OFF + PAYLOAD_SIZE] == payload,
        "path": plain[PATH_OFF:PATH_OFF + len(PATH_BYTES)] == PATH_BYTES,
        "buffer_zero": plain[BUF_OFF:BUF_OFF + 32] == bytes(32),
        "body_ver": plain[BODY_VER_OFF:BODY_VER_OFF + 4] ==
                    struct.pack("<HH", BODY_VER, BODY_VER),
    }
    print(json.dumps(checks, indent=2))
    print("image:", OUT_IMG, len(img), "bytes",
          hashlib.sha256(img).hexdigest()[:16])
    if not all(checks.values()):
        raise SystemExit("probe22 verification FAILED")
    print("probe22 OK - built offline, NOT flashed")


if __name__ == "__main__":
    main()
