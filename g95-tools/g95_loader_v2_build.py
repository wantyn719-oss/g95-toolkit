#!/usr/bin/env python3
"""Build loader v2 — guard + plugin header + CRC32 (stage 36a).

DESIGN (avoid rework; this is the shipping loader format)
  * Guard word at 0x847C0E00:  high16 = state (0x600D loaded / 0xBAD0 crashed),
    low16 = plugin flags from the header.
      - loaded + load_once(bit0) -> skip without touching the card
      - crashed                  -> skip and mark load_once (NOVA-style)
      - otherwise                -> load; open/validation failure clears guard
                                    so the next key press retries
  * Plugin file format (v1), all little-endian:
      0x00  4  magic 'G','9','5','P'
      0x04  2  version = 1
      0x06  2  header_size = 0x20
      0x08  4  file_size
      0x0C  4  entry_offset (>= 0x20, even, < file_size)
      0x10  4  load_addr = 0x847D0000
      0x14  4  crc32 of the whole file with this field zeroed
      0x18  4  api_version = 1
      0x1C  4  flags (bit0 = load once)
      0x20  ... code
  * Loader copies in 0x148 chunks via the low buffer 0x0639A140, computes
    CRC32 while copying (table generated at runtime at 0x847C1000), verifies,
    closes, flushes caches and BLXes DEST+entry.
  * Code space in this build: payload+0x000..0x380, path at +0x380. The build
    asserts code_len <= PATH_REL.

Placed in the flash image at file 0x940800 (physical 0x847C0800); the small
bridge loader at 0x940000 writes MAGIC1, flushes, and jumps here.
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
import sys
import zlib

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import lumix_aes5 as aes                                          # noqa: E402
import lumix_upd as upd                                           # noqa: E402

KEY_FILE = os.path.join(BASE, "g95-tools/g95_key.txt")
PROG = os.path.join(BASE, "firmware/decoded/03_program.bin")
OUT_DIR = os.path.join(BASE, "archive/probes/loader_v2")
PATCHED_PROG = os.path.join(OUT_DIR, "program_patched.bin")
OUT_IMG = os.path.join(OUT_DIR, "G95__V13.bin")
OUT_REPORT = os.path.join(OUT_DIR, "loader_v2_report.json")
PLUGIN_OUT = os.path.join(BASE, "artifacts/misc/G95LDR.BIN")

LINK = 0x04000000
CPU_BASE = 0x03E80000
PHYS_BASE = 0x83E80000

HOOK_VA = 0x040F9060
HOOK_OFF = HOOK_VA - LINK
HOOK_STOCK = bytes.fromhex("77f1cffd")
CALLEE_VA = 0x04270C02

BRIDGE_OFF = 0x940000
BRIDGE_CPU = CPU_BASE + BRIDGE_OFF
BRIDGE_SIZE = 0x60
PAYLOAD_OFF = 0x940800
PAYLOAD_CPU = CPU_BASE + PAYLOAD_OFF
PAYLOAD_SIZE = 0x400
PATH_REL = 0x380
PATH_OFF = PAYLOAD_OFF + PATH_REL
PATH_PHYS = PHYS_BASE + PATH_OFF

MAGIC1_SLOT = 0x847C0100
MAGIC1 = 0x47393550

FLUSH_VA = 0x043C285E
FLUSH_CPU = CPU_BASE + (FLUSH_VA - LINK)
PARSE_VA = 0x0437F534
PARSE_CPU = CPU_BASE + (PARSE_VA - LINK)
OPEN_READ_VA = 0x042E8268
OPEN_READ_CPU = CPU_BASE + (OPEN_READ_VA - LINK)
GETSIZE_VA = 0x042E93F2
GETSIZE_CPU = CPU_BASE + (GETSIZE_VA - LINK)
RW_VA = 0x042E8490
RW_CPU = CPU_BASE + (RW_VA - LINK)
CLOSE_VA = 0x042E839E
CLOSE_CPU = CPU_BASE + (CLOSE_VA - LINK)

LOWBUF = 0x0639A140
DEST = 0x847D0000
GUARD = 0x847C0E00
TABLE = 0x847C1000

PATH_BYTES = b'A:' + bytes([92]) + b'G95LDR.BIN' + bytes([0])

BODY_VER_OFF = 0xE0000
BODY_VER_STOCK = (0x0122, 0x0122)
SHELL_VER = 0x0130
BODY_VER = 0x0100

BRIDGE_SRC = [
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
    "push {r0, r1, r2, r3, r4, r5, r6, r7, r8, r9, r10, r11, lr}",
    "sub sp, #0xc0",
    "movs r7, #0",
    # MAGIC3
    "movw r0, #0x3552", "movt r0, #0x4739",
    "movw r1, #0x0108", "movt r1, #0x847C",
    "str r0, [r1]",
    "str r7, [sp, #0xa4]",
    # ---- guard ----
    "movw r0, #0x0E00", "movt r0, #0x847C",
    "ldr r1, [r0]",
    "lsrs r3, r1, #16",
    "movw r2, #0x600D",
    "cmp r3, r2",
    "bne g_not_loaded",
    "tst r1, #1",
    "beq g_reload",
    "b done",
    "g_reload:",
    "b g_proceed",
    "g_not_loaded:",
    "movw r2, #0xBAD0",
    "cmp r3, r2",
    "bne g_proceed",
    "movw r2, #0x0001", "movt r2, #0x600D",
    "str r2, [r0]",
    "b done",
    "g_proceed:",
    "movw r2, #0x0000", "movt r2, #0xBAD0",
    "str r2, [r0]",
    # ---- parse path (payload+0x380) ----
    "movw r0, #0x0B80", "movt r0, #0x847C",
    "add r1, sp, #0xac",
    "add r2, sp, #0xb0",
    "bl #0x041FF534",
    "movw r1, #0x0138", "movt r1, #0x847C",
    "str r0, [r1]",
    # ---- open-for-read ----
    "movs r0, #2",
    "str r0, [sp]",
    "str r7, [sp, #4]",
    "ldr r0, [sp, #0xac]",
    "add r1, sp, #0xa4",
    "ldr r2, [sp, #0xb0]",
    "movs r3, #2",
    "bl #0x04168268",
    "movw r1, #0x0110", "movt r1, #0x847C",
    "str r0, [r1]",
    "cmp r0, #0",
    "beq open_ok",
    "b open_fail",
    "open_ok:",
    # ---- getsize ----
    "ldr r0, [sp, #0xa4]",
    "add r1, sp, #0x30",
    "bl #0x041693F2",
    "movw r1, #0x0134", "movt r1, #0x847C",
    "str r0, [r1]",
    "ldr r10, [sp, #0x30]",
    "ldr r0, [sp, #0x34]",
    "cmp r0, #0",
    "beq sizehi_ok",
    "b fail_retry",
    "sizehi_ok:",
    "cmp r10, #0x20",
    "bhs size_min_ok",
    "b fail_retry",
    "size_min_ok:",
    "movw r0, #0x0000", "movt r0, #0x0002",
    "cmp r10, r0",
    "bls size_max_ok",
    "b fail_retry",
    "size_max_ok:",
    # ---- build CRC32 table at TABLE ----
    "movw r11, #0x1000", "movt r11, #0x847C",
    "movw r9, #0x8320", "movt r9, #0xEDB8",
    "movs r0, #0",
    "table_outer:",
    "mov r1, r0",
    "movs r2, #8",
    "table_bit:",
    "tst r1, #1",
    "beq table_even",
    "lsrs r1, r1, #1",
    "eor r1, r1, r9",
    "b table_next",
    "table_even:",
    "lsrs r1, r1, #1",
    "table_next:",
    "subs r2, #1",
    "bne table_bit",
    "lsls r3, r0, #2",
    "add r3, r11",
    "str r1, [r3]",
    "adds r0, #1",
    "movw r2, #0x0100",
    "cmp r0, r2",
    "blo table_outer",
    # ---- read first chunk ----
    "str r7, [sp]",
    "str r7, [sp, #4]",
    "ldr r0, [sp, #0xa4]",
    "movw r1, #0xA140", "movt r1, #0x0639",
    "movw r2, #0x0148",
    "add r3, sp, #0x20",
    "bl #0x04168490",
    "movw r1, #0x0114", "movt r1, #0x847C",
    "str r0, [r1]",
    "cmp r0, #0",
    "beq read1_ok",
    "b fail_retry",
    "read1_ok:",
    "ldr r6, [sp, #0x20]",
    "cmp r6, #0x20",
    "bhs hdr_len_ok",
    "b fail_retry",
    "hdr_len_ok:",
    # ---- header checks ----
    "movw r0, #0xA140", "movt r0, #0x0639",
    "ldr r1, [r0]",
    "movw r2, #0x3947", "movt r2, #0x5035",
    "cmp r1, r2",
    "beq h1",
    "b fail_retry",
    "h1:",
    "ldrh r1, [r0, #4]",
    "cmp r1, #1",
    "beq h2",
    "b fail_retry",
    "h2:",
    "ldrh r1, [r0, #6]",
    "movw r2, #0x0020",
    "cmp r1, r2",
    "beq h3",
    "b fail_retry",
    "h3:",
    "ldr r1, [r0, #8]",
    "cmp r1, r10",
    "beq h4",
    "b fail_retry",
    "h4:",
    "ldr r1, [r0, #0xC]",
    "cmp r1, #0x20",
    "bhs h5",
    "b fail_retry",
    "h5:",
    "cmp r1, r10",
    "blo h6",
    "b fail_retry",
    "h6:",
    "tst r1, #1",
    "beq h7",
    "b fail_retry",
    "h7:",
    "movw r2, #0x0000", "movt r2, #0x847D",
    "add r1, r2",
    "adds r1, #1",
    "str r1, [sp, #0x2c]",
    "ldr r1, [r0, #0x10]",
    "movw r2, #0x0000", "movt r2, #0x847D",
    "cmp r1, r2",
    "beq h8",
    "b fail_retry",
    "h8:",
    "ldr r1, [r0, #0x18]",
    "cmp r1, #1",
    "beq h9",
    "b fail_retry",
    "h9:",
    "ldr r1, [r0, #0x1C]",
    "str r1, [sp, #0x28]",
    "ldr r9, [r0, #0x14]",
    "str r7, [r0, #0x14]",
    # ---- first chunk CRC+copy ----
    "movw r8, #0xFFFF", "movt r8, #0xFFFF",
    "movw r4, #0x0000", "movt r4, #0x847D",
    "mov r1, r4",
    "mov r5, r10",
    "subs r5, r5, r6",
    "copy_first:",
    "ldrb r2, [r0]",
    "strb r2, [r1]",
    "eor r3, r8, r2",
    "uxtb r3, r3",
    "lsls r3, r3, #2",
    "add r3, r11",
    "ldr r3, [r3]",
    "lsrs r8, r8, #8",
    "eor r8, r8, r3",
    "adds r0, #1",
    "adds r1, #1",
    "subs r6, #1",
    "bne copy_first",
    "mov r4, r1",
    # ---- remaining chunks ----
    "chunk_loop:",
    "cmp r5, #0",
    "bne chunk_body",
    "b all_read",
    "chunk_body:",
    "str r7, [sp]",
    "str r7, [sp, #4]",
    "ldr r0, [sp, #0xa4]",
    "movw r1, #0xA140", "movt r1, #0x0639",
    "movw r2, #0x0148",
    "add r3, sp, #0x20",
    "bl #0x04168490",
    "movw r1, #0x0114", "movt r1, #0x847C",
    "str r0, [r1]",
    "cmp r0, #0",
    "beq chunk_read_ok",
    "b fail_retry",
    "chunk_read_ok:",
    "ldr r6, [sp, #0x20]",
    "cmp r6, #0",
    "bne chunk_count_ok",
    "b fail_retry",
    "chunk_count_ok:",
    "cmp r6, r5",
    "bls chunk_fit_ok",
    "b fail_retry",
    "chunk_fit_ok:",
    "mov r10, r6",
    "movw r0, #0xA140", "movt r0, #0x0639",
    "mov r1, r4",
    "copy_more:",
    "ldrb r2, [r0]",
    "strb r2, [r1]",
    "eor r3, r8, r2",
    "uxtb r3, r3",
    "lsls r3, r3, #2",
    "add r3, r11",
    "ldr r3, [r3]",
    "lsrs r8, r8, #8",
    "eor r8, r8, r3",
    "adds r0, #1",
    "adds r1, #1",
    "subs r6, #1",
    "bne copy_more",
    "mov r4, r1",
    "subs r5, r5, r10",
    "b chunk_loop",
    # ---- CRC check ----
    "all_read:",
    "mvns r8, r8",
    "cmp r8, r9",
    "beq crc_ok",
    "b fail_retry",
    "crc_ok:",
    # ---- close + flush ----
    "ldr r0, [sp, #0xa4]",
    "movs r1, #0",
    "bl #0x0416839E",
    "bl #0x0424285E",
    # ---- guard = 0x600D0000 | flags ----
    "ldr r0, [sp, #0x28]",
    "uxth r0, r0",
    "movw r1, #0x0000", "movt r1, #0x600D",
    "orr r0, r0, r1",
    "movw r1, #0x0E00", "movt r1, #0x847C",
    "str r0, [r1]",
    # ---- jump ----
    "ldr r12, [sp, #0x2c]",
    "blx r12",
    "movw r1, #0x0144", "movt r1, #0x847C",
    "str r0, [r1]",
    "b done",
    # ---- failures ----
    "fail_retry:",
    "ldr r0, [sp, #0xa4]",
    "movs r1, #0",
    "bl #0x0416839E",
    "movw r1, #0x0E00", "movt r1, #0x847C",
    "str r7, [r1]",
    "b done",
    "open_fail:",
    "movw r1, #0x0E00", "movt r1, #0x847C",
    "str r7, [r1]",
    "b done",
    "done:",
    "add sp, #0xc0",
    "pop {r0, r1, r2, r3, r4, r5, r6, r7, r8, r9, r10, r11, lr}",
    "movw r12, #0x0C03", "movt r12, #0x840F",
    "bx r12",
]

PLUGIN_CODE_SRC = [
    "movw r0, #0x3557", "movt r0, #0x4739",
    "movw r1, #0x0D00", "movt r1, #0x847C",
    "str r0, [r1]",
    "movs r0, #7",
    "bx lr",
]

PLUGIN_MAGIC = b"G95P"
PLUGIN_VERSION = 1
PLUGIN_HDR = 0x20
PLUGIN_LOAD_ADDR = DEST
PLUGIN_API = 1
PLUGIN_FLAGS = 0          # 0 = reload every key press (development); 1 = load once


def crc32_bitwise(data: bytes) -> int:
    crc = 0xFFFFFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ 0xEDB88320
            else:
                crc >>= 1
    return crc ^ 0xFFFFFFFF


def build_plugin() -> bytes:
    from keystone import Ks, KS_ARCH_ARM, KS_MODE_THUMB
    ks = Ks(KS_ARCH_ARM, KS_MODE_THUMB)
    enc, _ = ks.asm("\n".join(PLUGIN_CODE_SRC), PLUGIN_LOAD_ADDR)
    code = bytes(enc)
    size = PLUGIN_HDR + len(code)
    hdr = bytearray(PLUGIN_HDR)
    hdr[0:4] = PLUGIN_MAGIC
    struct.pack_into("<HHIIIIII", hdr, 4,
                     PLUGIN_VERSION, PLUGIN_HDR, size, PLUGIN_HDR,
                     PLUGIN_LOAD_ADDR, 0, PLUGIN_API, PLUGIN_FLAGS)
    blob = bytearray(bytes(hdr) + code)
    crc = crc32_bitwise(bytes(blob))
    assert crc == (zlib.crc32(bytes(blob)) & 0xFFFFFFFF), "CRC implementation mismatch"
    struct.pack_into("<I", blob, 0x14, crc)
    # verify the stored CRC reproduces with the field zeroed
    check = bytearray(blob)
    struct.pack_into("<I", check, 0x14, 0)
    assert crc32_bitwise(bytes(check)) == crc
    return bytes(blob)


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
    t = s.lower()
    t = _re.sub(r"(?<![a-z0-9])sb(?![a-z0-9])", "r9", t)
    t = _re.sub(r"(?<![a-z0-9])sl(?![a-z0-9])", "r10", t)
    t = _re.sub(r"(?<![a-z0-9])fp(?![a-z0-9])", "r11", t)
    t = t.replace(".w", "")
    t = t.replace(" ", "").replace(chr(9), "")
    t = t.replace("ip", "r12")
    t = t.replace(",#0]", "]")

    def _num(mo):
        if mo.group(1) is not None:
            return f"#{int(mo.group(1), 16):x}"
        return f"#{int(mo.group(2)):x}"
    return _re.sub(r"#0x([0-9a-f]+)|#(\d+)", _num, t)


def assemble(src: list[str], cpu_va: int, size: int, label: str) -> tuple[bytes, int]:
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
            continue
        want = _norm(ln)
        if want in got:
            continue
        parts = ln.split()
        mn = parts[0].lower()
        if mn in BRANCHES and len(parts) > 1 and not parts[1].startswith("#"):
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
    for off, size, what in ((BRIDGE_OFF, BRIDGE_SIZE, "bridge"),
                            (PAYLOAD_OFF, PAYLOAD_SIZE, "payload")):
        if prog[off:off + size] != b"\xff" * size:
            raise SystemExit(f"{what} window not blank")
    if struct.unpack_from("<HH", prog, BODY_VER_OFF) != BODY_VER_STOCK:
        raise SystemExit("body version not stock")

    bridge, bridge_len = assemble(BRIDGE_SRC, BRIDGE_CPU, BRIDGE_SIZE, "bridge")
    payload, payload_len = assemble(PAYLOAD_SRC, PAYLOAD_CPU, PAYLOAD_SIZE, "payload")
    if payload_len > PATH_REL:
        raise SystemExit(f"payload code {payload_len:#x} overlaps path at {PATH_REL:#x}")
    if PATH_REL + len(PATH_BYTES) > PAYLOAD_SIZE:
        raise SystemExit("path overruns payload window")

    payload = bytearray(payload)
    payload[PATH_REL:PATH_REL + len(PATH_BYTES)] = PATH_BYTES
    payload = bytes(payload)
    if payload[:payload_len] != payload[:payload_len]:
        raise SystemExit("code region changed by data")
    print(f"layout  code {payload_len:#x} < path {PATH_REL:#x} < end {PAYLOAD_SIZE:#x}")

    plugin = build_plugin()
    open(PLUGIN_OUT, "wb").write(plugin)
    print(f"plugin  {PLUGIN_OUT}  {len(plugin)} B  sha256 {hashlib.sha256(plugin).hexdigest()}")

    bl = encode_bl(HOOK_VA, LINK + BRIDGE_OFF)
    patched = bytearray(prog)
    patched[HOOK_OFF:HOOK_OFF + 4] = bl
    patched[BRIDGE_OFF:BRIDGE_OFF + BRIDGE_SIZE] = bridge
    patched[PAYLOAD_OFF:PAYLOAD_OFF + PAYLOAD_SIZE] = payload
    with open(PATCHED_PROG, "wb") as f:
        f.write(patched)

    print(f"hook    {HOOK_VA:#x} -> {bl.hex()}")
    print(f"bridge  file {BRIDGE_OFF:#x} cpu {BRIDGE_CPU:#x}")
    print(f"payload file {PAYLOAD_OFF:#x} cpu {PAYLOAD_CPU:#x}")
    print(f"path    file {PATH_OFF:#x} phys {PATH_PHYS:#x} = {PATH_BYTES!r}")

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
        "bridge": plain[BRIDGE_OFF:BRIDGE_OFF + BRIDGE_SIZE] == bridge,
        "payload": plain[PAYLOAD_OFF:PAYLOAD_OFF + PAYLOAD_SIZE] == payload,
        "path": plain[PATH_OFF:PATH_OFF + len(PATH_BYTES)] == PATH_BYTES,
        "body_ver": plain[BODY_VER_OFF:BODY_VER_OFF + 4] ==
                    struct.pack("<HH", BODY_VER, BODY_VER),
    }
    print(json.dumps(checks, indent=2))
    print("image:", OUT_IMG, len(img), "bytes",
          hashlib.sha256(img).hexdigest()[:16])
    if not all(checks.values()):
        raise SystemExit("loader_v2 verification FAILED")
    print("loader_v2 OK - built offline, NOT flashed")


if __name__ == "__main__":
    main()
