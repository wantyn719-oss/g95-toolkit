#!/usr/bin/env python3
"""Build probe v13 — stage 35b-1b: read G95T.TXT and dump its bytes.

PURPOSE
  probe12 proved the FS chain works (the firmware's exists helper returned 1).
  This stage proves we can OPEN a file ourselves, READ its contents, and CLOSE
  it. The open sequence is copied instruction-for-instruction from the
  firmware's own helper 0x437F5B0 (parse_path -> param block -> fs_open), whose
  register/stack layout is hardware-proven. Between open and close we insert
  one fs_write/read call with the direction the probe10 capture showed
  (sync=0, mode_ptr=NULL, direction 0 = read).

FLOW
  hook     file 0x0F9060 -> bl loader
  loader   file 0x940000: MAGIC1 + cache flush + jump to payload
  payload  file 0x940800:
             push {r0-r3,r4,lr}; sub sp,#0xc0
             MAGIC3 0x47393552 -> 0x847C0108
             fs_parse_path("A:\G95T.TXT", &sp+0xac, &sp+0xb0)
             build the 0x14-byte param block exactly as 0x437F5B0 does
             fs_open(*(&sp+0xac), &param, &sp+0xa4, &sp+0x10,
                     [sp]=&sp+0xa8, [sp+4]=0, [sp+8]=&sp+0xc)
             -- open rc -> 0x847C0110
             read attempt 1: fs_write/read(file_handle=[sp+0xa4],
                             buf=0x847C0A00, len=32, out=&sp+0x20,
                             [sp]=0, [sp+4]=0)      ; direction 0 = read
             if that fails, read attempt 2 with r0 = drive handle [sp+0xac]
             -- read rc -> 0x847C0114
             -- which handle worked -> 0x847C0118 (1=file, 2=drive)
             -- bytes read -> 0x847C011C
             fs_close([sp+0xa4], [sp+0xc])
             restore, jump to original callee 0x840F0C03

DATA
  path   file 0x940980 = "A:\G95T.TXT\0"   (phys 0x847C0980)
  buffer file 0x940A00, 32 bytes           (phys 0x847C0A00)

READ-BACK
  0x847C0110  fs_open return code        (0 = ok)
  0x847C0114  fs_write/read return code  (0 = ok)
  0x847C0118  1 = file handle worked, 2 = drive handle worked
  0x847C011C  bytes actually read
  0x847C0A00  the file content, to compare against the 32-byte test file:
              "G95TEST0123456789ABCDEFGHIJKLMNO"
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
OUT_DIR = os.path.join(BASE, "archive/probes/probe14")
PATCHED_PROG = os.path.join(OUT_DIR, "program_patched.bin")
OUT_IMG = os.path.join(OUT_DIR, "G95__V13.bin")
OUT_REPORT = os.path.join(OUT_DIR, "probe14_report.json")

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
PAYLOAD_SIZE = 0x240
PATH_REL = 0x180
BUF_REL = 0x200
PATH_OFF = PAYLOAD_OFF + PATH_REL
PATH_PHYS = PHYS_BASE + PATH_OFF           # 0x847C0980
BUF_OFF = PAYLOAD_OFF + BUF_REL
BUF_PHYS = PHYS_BASE + BUF_OFF             # 0x847C0A00

MAGIC1_SLOT = 0x847C0100
MAGIC3_SLOT = 0x847C0108
OPEN_RC_SLOT = 0x847C0110
READ_RC_SLOT = 0x847C0114
HANDLE_SLOT = 0x847C0118
COUNT_SLOT = 0x847C011C
MAGIC1 = 0x47393550
MAGIC3 = 0x47393552

FLUSH_VA = 0x043C285E
FLUSH_CPU = CPU_BASE + (FLUSH_VA - LINK)
PARSE_VA = 0x0437F534
PARSE_CPU = CPU_BASE + (PARSE_VA - LINK)    # 0x041FF534
OPEN_VA = 0x042E9238
OPEN_CPU = CPU_BASE + (OPEN_VA - LINK)      # 0x04169238
RW_VA = 0x042E8490
RW_CPU = CPU_BASE + (RW_VA - LINK)          # 0x04168490
CLOSE_VA = 0x042E93B2
CLOSE_CPU = CPU_BASE + (CLOSE_VA - LINK)    # 0x041693B2
CALLEE_PHYS = PHYS_BASE + (CALLEE_VA - LINK)

PATH_BYTES = b"A:\\G95T.TXT\x00"
FILE_CONTENT = b"G95TEST0123456789ABCDEFGHIJKLMNO"   # 32 bytes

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
    # clear handles
    "str r4, [sp, #0xa4]",
    "str r4, [sp, #0xc]",
    # parse_path(path, &sp+0xac, &sp+0xb0)
    "movw r0, #0x0980", "movt r0, #0x847C",
    "add r1, sp, #0xac",
    "add r2, sp, #0xb0",
    "bl #0x041FF534",
    "movw r1, #0x0110", "movt r1, #0x847C",
    "str r0, [r1]",
    "cmp r0, #0",
    "blt fail_parse",
    # param block (copied from 0x437F5B0)
    "ldr r0, [sp, #0xb0]",
    "str r0, [sp, #0x90]",
    "movs r0, #3",
    "strh r0, [sp, #0x94]",
    "movs r0, #1",
    "strh r0, [sp, #0x96]",
    "str r4, [sp, #0x98]",
    "str r4, [sp, #0x9c]",
    "str r4, [sp, #0xa0]",
    # fs_open args
    "add r0, sp, #0xa8",
    "str r0, [sp]",
    "str r4, [sp, #4]",
    "add r0, sp, #0xc",
    "str r0, [sp, #8]",
    "add r3, sp, #0x10",
    "add r2, sp, #0xa4",
    "add r1, sp, #0x90",
    "ldr r0, [sp, #0xac]",
    "bl #0x04169238",
    "movw r1, #0x0110", "movt r1, #0x847C",
    "str r0, [r1]",
    "cmp r0, #0",
    "bne fail_parse",
    # dump the four candidate handles (probe14)
    "ldr r0, [sp, #0xa4]",
    "movw r1, #0x0120", "movt r1, #0x847C",
    "str r0, [r1]",
    "ldr r0, [sp, #0xa8]",
    "movw r1, #0x0124", "movt r1, #0x847C",
    "str r0, [r1]",
    "ldr r0, [sp, #0xac]",
    "movw r1, #0x0128", "movt r1, #0x847C",
    "str r0, [r1]",
    "ldr r0, [sp, #0xc]",
    "movw r1, #0x012C", "movt r1, #0x847C",
    "str r0, [r1]",
    # read attempt 1: file handle
    "str r4, [sp]",
    "str r4, [sp, #4]",
    "ldr r0, [sp, #0xa4]",
    "movw r1, #0x0A00", "movt r1, #0x847C",
    "movs r2, #32",
    "add r3, sp, #0x20",
    "bl #0x04168490",
    "movw r1, #0x0114", "movt r1, #0x847C",
    "str r0, [r1]",
    "movw r1, #0x0118", "movt r1, #0x847C",
    "movs r2, #1",
    "str r2, [r1]",
    "cmp r0, #0",
    "beq read_ok",
    # read attempt 2: drive handle
    "str r4, [sp]",
    "str r4, [sp, #4]",
    "ldr r0, [sp, #0xac]",
    "movw r1, #0x0A00", "movt r1, #0x847C",
    "movs r2, #32",
    "add r3, sp, #0x20",
    "bl #0x04168490",
    "movw r1, #0x0130", "movt r1, #0x847C",
    "str r0, [r1]",
    "movw r1, #0x0118", "movt r1, #0x847C",
    "movs r2, #2",
    "str r2, [r1]",
    "read_ok:",
    "ldr r0, [sp, #0x20]",
    "movw r1, #0x011C", "movt r1, #0x847C",
    "str r0, [r1]",
    "fail_parse:",
    # close
    "ldr r1, [sp, #0xc]",
    "ldr r0, [sp, #0xa4]",
    "bl #0x041693B2",
    # return to original callee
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
            if any(g.startswith(mn + "#") or g.startswith(mn + "0x") for g in got):
                continue
        missing.append(ln)
    if missing:
        raise SystemExit(f"{label} round-trip failed: {missing}; got {sorted(got)}")
    return bytes(out)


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
    for va, name in ((PARSE_VA, "fs_parse_path"), (OPEN_VA, "fs_open"),
                     (RW_VA, "fs_write/read"), (CLOSE_VA, "fs_close"),
                     (FLUSH_VA, "flush")):
        if prog[va - LINK:va - LINK + 2] == b"\xff\xff":
            raise SystemExit(f"{name} looks like padding at {va:#x}")

    loader = assemble(LOADER_SRC, LOADER_CPU, LOADER_SIZE, "loader")
    payload = bytearray(assemble(PAYLOAD_SRC, PAYLOAD_CPU, PAYLOAD_SIZE, "payload"))
    payload[PATH_REL:PATH_REL + len(PATH_BYTES)] = PATH_BYTES
    payload[BUF_REL:BUF_REL + 32] = bytes(32)
    payload = bytes(payload)

    bl = encode_bl(HOOK_VA, LINK + LOADER_OFF)
    patched = bytearray(prog)
    patched[HOOK_OFF:HOOK_OFF + 4] = bl
    patched[LOADER_OFF:LOADER_OFF + LOADER_SIZE] = loader
    patched[PAYLOAD_OFF:PAYLOAD_OFF + PAYLOAD_SIZE] = payload
    with open(PATCHED_PROG, "wb") as f:
        f.write(patched)

    print(f"hook    {HOOK_VA:#x} -> {bl.hex()}")
    print(f"loader  file {LOADER_OFF:#x} cpu {LOADER_CPU:#x}")
    print(f"payload file {PAYLOAD_OFF:#x} cpu {PAYLOAD_CPU:#x} ({len(LOADER_SRC)} src lines)")
    print(f"path    file {PATH_OFF:#x} phys {PATH_PHYS:#x} = {PATH_BYTES!r}")
    print(f"buffer  file {BUF_OFF:#x} phys {BUF_PHYS:#x} (32 B)")
    print(f"calls   parse {PARSE_CPU:#x} open {OPEN_CPU:#x} rw {RW_CPU:#x} close {CLOSE_CPU:#x}")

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
        raise SystemExit("probe14 verification FAILED")
    print("probe14 OK - built offline, NOT flashed")


if __name__ == "__main__":
    main()
