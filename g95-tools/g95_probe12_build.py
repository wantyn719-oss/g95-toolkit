#!/usr/bin/env python3
"""Build probe v12 — stage 35b-1a: FS chain check via the firmware's own helper.

PURPOSE
  Validate that OUR code can drive the file system: parse a path, open it,
  close it — using the firmware's own self-contained helper `0x437F5B0`
  (the same function the update engine uses to test `a:\\%s.upd`). It takes one
  argument (r0 = path pointer) and returns 1 if the file exists, 0 if not.

  Calling that helper instead of hand-assembling fs_open's 12-argument call is
  deliberate: fs_open's argument block and its r3/stack arguments are still
  unverified (OPEN items O1/O2). This stage isolates "can our payload run FS
  code at all" from "did we guess fs_open's arguments right".

FLOW
  hook       file 0x0F9060 -> bl loader
  loader     file 0x940000 (same as probe11):
               push {r0-r3,lr}
               write MAGIC1 0x47393550 -> 0x847C0100
               bl 0x0424285E (cache refresh wrapper)
               pop {r0-r3,lr}
               jump to payload 0x847C0801
  payload    file 0x940800:
               push {r0-r3,lr}
               write MAGIC3 0x47393552 -> 0x847C0108   (payload reached)
               r0 = path pointer 0x847C0900 ("A:\\G95T.TXT")
               bl 0x041FF5B0                            (exists helper, CPU VA)
               store r0 -> 0x847C010C                  (1 = exists / 0 = no)
               pop {r0-r3,lr}
               jump to original callee 0x840F0C03
  data       file 0x940900: "A:\\G95T.TXT\\0"

READ-BACK
  0x847C0100 = 0x47393550  loader ran
  0x847C0108 = 0x47393552  payload ran
  0x847C010C = 1           parse+open+close worked (file exists on the card)
             = 0           file missing OR the FS chain failed

  Prepare the card with a file named G95T.TXT in the root (8.3 name). The
  writer script creates it alongside the firmware image.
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
OUT_DIR = os.path.join(BASE, "archive/probes/probe12")
PATCHED_PROG = os.path.join(OUT_DIR, "program_patched.bin")
OUT_IMG = os.path.join(OUT_DIR, "G95__V13.bin")
OUT_REPORT = os.path.join(OUT_DIR, "probe12_report.json")

LINK = 0x04000000
CPU_BASE = 0x03E80000
PHYS_BASE = 0x83E80000

HOOK_VA = 0x040F9060
HOOK_OFF = HOOK_VA - LINK
HOOK_STOCK = bytes.fromhex("77f1cffd")
CALLEE_VA = 0x04270C02

LOADER_OFF = 0x940000
LOADER_CPU = CPU_BASE + LOADER_OFF          # 0x047C0000
LOADER_SIZE = 0x60
PAYLOAD_OFF = 0x940800
PAYLOAD_CPU = CPU_BASE + PAYLOAD_OFF        # 0x047C0800
PAYLOAD_SIZE = 0x140                        # code at +0, string at +0x100
PATH_OFF = PAYLOAD_OFF + 0x100              # file 0x940900
PATH_PHYS = PHYS_BASE + PATH_OFF            # 0x847C0900

MAGIC1_SLOT = 0x847C0100
MAGIC3_SLOT = 0x847C0108
RESULT_SLOT = 0x847C010C
MAGIC1 = 0x47393550
MAGIC3 = 0x47393552

FLUSH_VA = 0x043C285E
FLUSH_CPU = CPU_BASE + (FLUSH_VA - LINK)    # 0x0424285E
EXISTS_VA = 0x0437F5B0
EXISTS_CPU = CPU_BASE + (EXISTS_VA - LINK)  # 0x041FF5B0
CALLEE_PHYS = PHYS_BASE + (CALLEE_VA - LINK)  # 0x840F0C02

PATH_BYTES = b"A:\\G95T.TXT\x00"

BODY_VER_OFF = 0xE0000
BODY_VER_STOCK = (0x0122, 0x0122)
SHELL_VER = 0x0130
BODY_VER = 0x0100

LOADER_SRC = [
    "push {r0, r1, r2, r3, lr}",
    "movw r0, #0x3550",
    "movt r0, #0x4739",
    "movw r1, #0x0100",
    "movt r1, #0x847C",
    "str r0, [r1]",
    "bl #0x0424285E",
    "pop {r0, r1, r2, r3, lr}",
    "movw r12, #0x0801",
    "movt r12, #0x847C",
    "bx r12",
]

PAYLOAD_SRC = [
    "push {r0, r1, r2, r3, lr}",
    "movw r0, #0x3552",          # MAGIC3
    "movt r0, #0x4739",
    "movw r1, #0x0108",
    "movt r1, #0x847C",
    "str r0, [r1]",
    "movw r0, #0x0900",          # path pointer
    "movt r0, #0x847C",
    "bl #0x041FF5B0",            # exists helper (CPU VA)
    "movw r1, #0x010C",
    "movt r1, #0x847C",
    "str r0, [r1]",
    "pop {r0, r1, r2, r3, lr}",
    "movw r12, #0x0C03",
    "movt r12, #0x840F",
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

    def norm(s: str) -> str:
        import re as _re
        t = s.replace(" ", "").lower()
        t = t.replace("pop.w", "pop").replace("push.w", "push").replace("ip", "r12")

        def _num(mo):
            if mo.group(1) is not None:
                return f"#{int(mo.group(1), 16):x}"
            return f"#{int(mo.group(2)):x}"
        return _re.sub(r"#0x([0-9a-f]+)|#(\d+)", _num, t)

    got = {norm(f"{i.mnemonic} {i.op_str}") for i in md.disasm(code, cpu_va)}
    missing = [ln for ln in src if norm(ln) not in got]
    if missing:
        raise SystemExit(f"{label} round-trip failed: {missing}; got {sorted(got)}")
    return bytes(out)


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    prog = open(PROG, "rb").read()

    if prog[HOOK_OFF:HOOK_OFF + 4] != HOOK_STOCK:
        raise SystemExit(f"hook mismatch: {prog[HOOK_OFF:HOOK_OFF+4].hex()}")
    if prog[LOADER_OFF:LOADER_OFF + LOADER_SIZE] != b"\xff" * LOADER_SIZE:
        raise SystemExit("loader window not blank")
    if prog[PAYLOAD_OFF:PAYLOAD_OFF + PAYLOAD_SIZE] != b"\xff" * PAYLOAD_SIZE:
        raise SystemExit("payload window not blank")
    if struct.unpack_from("<HH", prog, BODY_VER_OFF) != BODY_VER_STOCK:
        raise SystemExit("body version not stock")
    # helper must be the expected function
    if prog[EXISTS_VA - LINK:EXISTS_VA - LINK + 2] != bytes.fromhex("10b5"):
        raise SystemExit("exists helper prologue changed")

    loader = assemble(LOADER_SRC, LOADER_CPU, LOADER_SIZE, "loader")
    payload = bytearray(assemble(PAYLOAD_SRC, PAYLOAD_CPU, PAYLOAD_SIZE, "payload"))
    payload[0x100:0x100 + len(PATH_BYTES)] = PATH_BYTES
    payload = bytes(payload)
    if payload[0x100:0x100 + len(PATH_BYTES)] != PATH_BYTES:
        raise SystemExit("path string did not fit")

    bl = encode_bl(HOOK_VA, LINK + LOADER_OFF)
    patched = bytearray(prog)
    patched[HOOK_OFF:HOOK_OFF + 4] = bl
    patched[LOADER_OFF:LOADER_OFF + LOADER_SIZE] = loader
    patched[PAYLOAD_OFF:PAYLOAD_OFF + PAYLOAD_SIZE] = payload
    with open(PATCHED_PROG, "wb") as f:
        f.write(patched)

    print(f"hook    {HOOK_VA:#x} -> {bl.hex()}")
    print(f"loader  file {LOADER_OFF:#x} cpu {LOADER_CPU:#x}")
    print(f"payload file {PAYLOAD_OFF:#x} cpu {PAYLOAD_CPU:#x}")
    print(f"path    file {PATH_OFF:#x} phys {PATH_PHYS:#x} = {PATH_BYTES!r}")
    print(f"exists  file {EXISTS_VA:#x} cpu {EXISTS_CPU:#x}")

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
        "body_ver": plain[BODY_VER_OFF:BODY_VER_OFF + 4] ==
                    struct.pack("<HH", BODY_VER, BODY_VER),
        "exists_helper_untouched": plain[EXISTS_VA - LINK:EXISTS_VA - LINK + 2] ==
                                   bytes.fromhex("10b5"),
    }
    print(json.dumps(checks, indent=2))
    print("image:", OUT_IMG, len(img), "bytes",
          hashlib.sha256(img).hexdigest()[:16])
    if not all(checks.values()):
        raise SystemExit("probe12 verification FAILED")
    print("probe12 OK - built offline, NOT flashed")


if __name__ == "__main__":
    main()
