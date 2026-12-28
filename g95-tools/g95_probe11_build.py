#!/usr/bin/env python3
"""Build probe v11 — stage 35a: built-in payload jump test (no SD access).

PURPOSE
  Validate, in isolation, the two things a real loader depends on that have
  never run in hook context:
    1. a multi-stage jump: hook -> loader -> built-in payload -> original callee
    2. the firmware's own full cache-refresh wrapper (0x43C285E) being callable
       from the RTOS message handler without hanging

  The payload is BUILT INTO the image (flash), so no FS work is needed: the
  bytes are loaded at boot and are present in RAM before the hook fires. That
  keeps this stage free of the still-unverified fs_open/fs_read paths (open
  items O1/O2) and isolates O3 (cache flush in hook context).

FLOW
  hook       program offset 0x0F9060: bl 0x04270C02 -> bl loader
  loader     program offset 0x940000, CPU VA 0x047C0000
              push {r0-r3,lr}
              write MAGIC1 (0x47393550) to 0x847C0100   ; loader ran
              bl  0x0424285E                            ; cache refresh wrapper
              pop  {r0-r3,lr}
              jump to payload 0x847C0801
  payload    program offset 0x940800, CPU VA 0x047C0800
              push {r0-r3,lr}
              write MAGIC2 (0x47393551) to 0x847C0104   ; payload ran
              pop  {r0-r3,lr}
              jump to 0x840F0C03                        ; original callee, Thumb
  result     camera behaves normally; MAGIC1+MAGIC2 readable in service mode

ADDRESSES (see 阶段34: CPU VA = file_offset + 0x03E80000; physical = +0x83E80000)
  hook      file 0x0F9060 -> CPU VA 0x040F9060
  loader    file 0x940000 -> CPU VA 0x047C0000, physical 0x847C0000
  payload   file 0x940800 -> CPU VA 0x047C0800, physical 0x847C0800
  magic1    0x847C0100 (physical, identity in the high region)
  magic2    0x847C0104
  flush     0x43C285E file -> CPU VA 0x0424285E
  callee    0x04270C02 file -> CPU VA 0x040F0C02, physical 0x840F0C02

  The hook bl is encoded between LINKED addresses (0x040F9060 -> 0x04940000);
  the relative offset is invariant under the 0x180000 base shift, which 阶段34
  proved with the probe10 LR evidence.

CHANGES vs official V1.2 (everything else byte-identical)
  file 0x0F9060 : bl 0x04270C02 -> bl loader
  file 0x940000 : loader (assembled by keystone, capstone-verified)
  file 0x940800 : payload
  body version 0x0122 -> 0x0100, shell version -> 0x0130 (via g95_build_base)

REVERT
  official MC381.upd via channel 4 (dial self-timer + DISP+AF/AE LOCK), proven
  three times. Battery pull also drops any RAM state.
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
PROG = os.path.join(BASE, "firmware/decoded/03_program.bin")        # pristine official
OUT_DIR = os.path.join(BASE, "archive/probes/probe11")
PATCHED_PROG = os.path.join(OUT_DIR, "program_patched.bin")
OUT_IMG = os.path.join(OUT_DIR, "G95__V13.bin")
OUT_REPORT = os.path.join(OUT_DIR, "probe11_report.json")

LINK = 0x04000000
CPU_BASE = 0x03E80000           # true CPU execution base (阶段34)
PHYS_BASE = 0x83E80000

HOOK_VA = 0x040F9060
HOOK_OFF = HOOK_VA - LINK       # 0x0F9060
HOOK_STOCK = bytes.fromhex("77f1cffd")      # bl 0x04270C02
CALLEE_VA = 0x04270C02

LOADER_OFF = 0x940000
LOADER_CPU = CPU_BASE + LOADER_OFF          # 0x047C0000
LOADER_PHYS = PHYS_BASE + LOADER_OFF        # 0x847C0000
PAYLOAD_OFF = 0x940800
PAYLOAD_CPU = CPU_BASE + PAYLOAD_OFF        # 0x047C0800
PAYLOAD_PHYS = PHYS_BASE + PAYLOAD_OFF      # 0x847C0800

MAGIC1_SLOT = 0x847C0100
MAGIC2_SLOT = 0x847C0104
MAGIC1 = 0x47393550
MAGIC2 = 0x47393551

FLUSH_VA = 0x043C285E
FLUSH_CPU = CPU_BASE + (FLUSH_VA - LINK)    # 0x0424285E
CALLEE_PHYS = PHYS_BASE + (CALLEE_VA - LINK)  # 0x840F0C02

BODY_VER_OFF = 0xE0000
BODY_VER_STOCK = (0x0122, 0x0122)
SHELL_VER = 0x0130
BODY_VER = 0x0100

LOADER_SIZE = 0x60
PAYLOAD_SIZE = 0x40

LOADER_SRC = [
    "push {r0, r1, r2, r3, lr}",
    "movw r0, #0x3550",          # MAGIC1 low
    "movt r0, #0x4739",          # MAGIC1 high
    "movw r1, #0x0100",          # slot low
    "movt r1, #0x847C",          # slot high
    "str r0, [r1]",
    "bl #0x0424285E",            # cache refresh wrapper (CPU VA)
    "pop {r0, r1, r2, r3, lr}",
    "movw r12, #0x0801",         # payload low | Thumb
    "movt r12, #0x847C",         # payload high
    "bx r12",
]

PAYLOAD_SRC = [
    "push {r0, r1, r2, r3, lr}",
    "movw r0, #0x3551",          # MAGIC2 low
    "movt r0, #0x4739",
    "movw r1, #0x0104",          # slot low
    "movt r1, #0x847C",
    "str r0, [r1]",
    "pop {r0, r1, r2, r3, lr}",
    "movw r12, #0x0C03",         # callee low | Thumb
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
    out = code + bytes(size - len(code))

    import re as _re

    def norm(s: str) -> str:
        """Compare meaning: capstone prints `ip` for r12, `pop.w` for pop, and
        drops leading zeros in immediates; canonicalise all of those."""
        t = s.replace(" ", "").lower()
        t = t.replace("pop.w", "pop").replace("push.w", "push")
        t = t.replace("ip", "r12")
        def _num(mo):
            if mo.group(1) is not None:
                return f"#{int(mo.group(1), 16):x}"
            return f"#{int(mo.group(2)):x}"
        t = _re.sub(r"#0x([0-9a-f]+)|#(\d+)", _num, t)
        return t

    got = {norm(f"{i.mnemonic} {i.op_str}") for i in md.disasm(code, cpu_va)}
    missing = [ln for ln in src if norm(ln) not in got]
    if missing:
        raise SystemExit(f"{label} round-trip failed: {missing}; got {sorted(got)}")
    return out


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    prog = open(PROG, "rb").read()

    # ---- fail closed ---------------------------------------------------
    if prog[HOOK_OFF:HOOK_OFF + 4] != HOOK_STOCK:
        raise SystemExit(f"hook site mismatch: {prog[HOOK_OFF:HOOK_OFF+4].hex()}")
    for off, size, what in ((LOADER_OFF, LOADER_SIZE, "loader"),
                            (PAYLOAD_OFF, PAYLOAD_SIZE, "payload")):
        if prog[off:off + size] != b"\xff" * size:
            raise SystemExit(f"{what} window at {off:#x} is not blank 0xFF")
    if struct.unpack_from("<HH", prog, BODY_VER_OFF) != BODY_VER_STOCK:
        raise SystemExit("body version not stock")
    # sanity: the flush function must be the expected wrapper bytes
    if prog[FLUSH_VA - LINK:FLUSH_VA - LINK + 2] != bytes.fromhex("38b5"):
        raise SystemExit("flush wrapper prologue changed")

    loader = assemble(LOADER_SRC, LOADER_CPU, LOADER_SIZE, "loader")
    payload = assemble(PAYLOAD_SRC, PAYLOAD_CPU, PAYLOAD_SIZE, "payload")
    bl = encode_bl(HOOK_VA, LINK + LOADER_OFF)     # linked math, invariant offset
    if encode_bl(HOOK_VA + (CPU_BASE - LINK), LOADER_CPU) != bl:
        raise SystemExit("bl differs in CPU space; address model broken")

    patched = bytearray(prog)
    patched[HOOK_OFF:HOOK_OFF + 4] = bl
    patched[LOADER_OFF:LOADER_OFF + LOADER_SIZE] = loader
    patched[PAYLOAD_OFF:PAYLOAD_OFF + PAYLOAD_SIZE] = payload
    with open(PATCHED_PROG, "wb") as f:
        f.write(patched)

    print(f"hook    {HOOK_VA:#x}: {HOOK_STOCK.hex()} -> {bl.hex()} (bl loader)")
    print(f"loader  file {LOADER_OFF:#x} cpu {LOADER_CPU:#x} phys {LOADER_PHYS:#x}")
    print(f"payload file {PAYLOAD_OFF:#x} cpu {PAYLOAD_CPU:#x} phys {PAYLOAD_PHYS:#x}")
    print(f"flush   file {FLUSH_VA:#x} cpu {FLUSH_CPU:#x}")

    cmd = [sys.executable, os.path.join(BASE, "g95-tools/g95_build_base.py"),
           "--build", "--program", PATCHED_PROG,
           "--shell-version", hex(SHELL_VER), "--body-version", hex(BODY_VER),
           "--out", OUT_IMG, "--report", OUT_REPORT]
    print("running builder ...")
    subprocess.run(cmd, check=True)

    # ---- independent verification of the BUILT image -------------------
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
        "body_ver": plain[BODY_VER_OFF:BODY_VER_OFF + 4] ==
                    struct.pack("<HH", BODY_VER, BODY_VER),
        "flush_untouched": plain[FLUSH_VA - LINK:FLUSH_VA - LINK + 2] ==
                           bytes.fromhex("38b5"),
    }
    print(json.dumps(checks, indent=2))
    print("image:", OUT_IMG, len(img), "bytes",
          hashlib.sha256(img).hexdigest()[:16])
    if not all(checks.values()):
        raise SystemExit("probe11 verification FAILED")
    print("probe11 OK - built offline, NOT flashed")


if __name__ == "__main__":
    main()
