#!/usr/bin/env python3
"""Build probe v10: fs_write/read argument recorder hooked at CALL SITES.

WHY v10 (probe9 failed on hardware)
  probe9 replaced the FIRST instruction of fs_write/read (0x42E8490) with
  `bl recorder`. That destroys the caller's return address: the caller's `bl`
  sets LR, then our `bl` overwrites LR, so the function's saved LR points into
  itself. Every fs call returned into the middle of the function -> infinite
  loop -> camera freeze -> watchdog reset. The official update flow reads the
  card too, so the playback-key rescue was blocked as well; only channel-4
  blind flash recovered it.

  v10 uses the technique that already works on hardware (probe8): hook a CALL
  SITE, keep the callee untouched, and tail-jump into it with LR intact.

    call site:   bl 0x42E8490      ->   bl recorder
    recorder:    push {r0-r3, lr}       ; LR = site+4|1, the REAL return address
                 log r0..r3, [sp+0x14]=sync, [sp+0x18]=mode_ptr, [sp+0x10]=LR
                 pop  {r0-r3, lr}       ; restore args and the return address
                 b.w  0x84168490        ; enter fs_write/read exactly as before

  All 17 call sites share one recorder; the logged LR identifies which site
  fired. The callee's prologue is never modified.

STACK NOTE (the bug probe9 also had)
  The recorder is entered exactly like fs_write would be, so SP == caller SP.
  After pushing 5 registers (0x14) the caller's stack arguments sit at
  [sp+0x14] (sync) and [sp+0x18] (mode pointer). probe9 read +0x38/+0x3C,
  which belong to the callee's frame, not the caller's.

WHAT v10 CHANGES vs the probe8 image (its base)
  program offsets at the 17 call sites : bl 0x42E8490 -> bl recorder
  program offset 0x940400                : 0x80-byte recorder (keystone)
  program offset 0x940500                : 16 x 32-byte log + counter, zeroed
  probe8's hook at 0x0F9060 and stub at 0x940000 are preserved.

  Body version 0x0122 -> 0x0100 and shell version -> 0x0130 are applied by
  g95_build_base.py, same as every previous probe.

ADDRESSES (runtime = linked + 0x7FE80000)
  fs entry  0x042E8490 -> 0x84168490
  recorder  0x04940400 -> 0x847C0400
  log       0x04940500 -> 0x847C0500

READ-BACK
  Service mode reads the log at 0x847C0500: counter at +0x000, slots at
  +0x008 + i*32. Slot layout:
    +0x00 r0 drive_h   +0x04 r1 buf    +0x08 r2 len   +0x0C r3 out
    +0x10 sync         +0x14 mode_ptr  +0x18 site LR  +0x1C spare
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

OFFICIAL = os.path.join(BASE, "firmware/extracted/G95__V12.bin")
KEY_FILE = os.path.join(BASE, "g95-tools/g95_key.txt")
# Build on the probe8 image so its (hardware-proven harmless) hook survives.
PROG = os.path.join(BASE, "archive/probes/probe8/program_patched.bin")
OUT_DIR = os.path.join(BASE, "archive/probes/probe10")
PATCHED_PROG = os.path.join(OUT_DIR, "program_patched.bin")
OUT_IMG = os.path.join(OUT_DIR, "G95__V13.bin")
OUT_REPORT = os.path.join(OUT_DIR, "probe10_report.json")

LINK = 0x04000000
DELTA = 0x7FE80000

FS_VA = 0x042E8490
FS_OFF = FS_VA - LINK                     # 0x2E8490
FS_RT = FS_VA + DELTA                     # 0x84168490
FS_STOCK = bytes.fromhex("2de9f04f")      # push.w {r4..fp,lr}

REC_OFF = 0x940400
REC_LINKED = LINK + REC_OFF
REC_RT = REC_LINKED + DELTA               # 0x847C0400
REC_SIZE = 0x80

LOG_OFF = 0x940500
LOG_LINKED = LINK + LOG_OFF
LOG_RT = LOG_LINKED + DELTA               # 0x847C0500
SLOTS = 16
SLOT_SIZE = 32
LOG_SIZE = 8 + SLOTS * SLOT_SIZE          # 0x208

BODY_VER_OFF = 0xE0000
BODY_VER_STOCK = (0x0122, 0x0122)
SHELL_VER = 0x0130
BODY_VER = 0x0100

# All 17 call sites of fs_write/read in the G95 program image.
SITES = [
    0x0411DEF6, 0x041C021C, 0x041C0298, 0x041C02AC, 0x0428FA48,
    0x04290108, 0x042907AA, 0x043C12CA, 0x043C1512, 0x043EB1B6,
    0x0441FADA, 0x04492B0A, 0x04492C66, 0x04492CDE, 0x04492D14,
    0x0449309C, 0x044930FA,
]

RECORDER_SRC = [
    "push {r0, r1, r2, r3, lr}",
    "ldr r0, [pc, #LIT]",          # log base (patched after assembly)
    "ldr r1, [r0]",                # counter
    "adds r2, r1, #1",
    "str r2, [r0]",
    "ands r1, r1, #0xf",           # slot index
    "lsls r1, r1, #5",             # * 32
    "adds r0, r0, r1",
    "adds r0, r0, #8",             # skip counter
    "ldr r1, [sp, #0]",            # r0 drive_h
    "str r1, [r0, #0]",
    "ldr r1, [sp, #4]",            # r1 buf
    "str r1, [r0, #4]",
    "ldr r1, [sp, #8]",            # r2 len
    "str r1, [r0, #8]",
    "ldr r1, [sp, #0xc]",          # r3 out
    "str r1, [r0, #0xc]",
    "ldr r1, [sp, #0x14]",         # sync = caller[sp+0]
    "str r1, [r0, #0x10]",
    "ldr r1, [sp, #0x18]",         # mode ptr = caller[sp+4]
    "str r1, [r0, #0x14]",
    "ldr r1, [sp, #0x10]",         # LR = site+4|1
    "str r1, [r0, #0x18]",
    "pop {r0, r1, r2, r3, lr}",
    "b.w 0x84168490",              # tail into fs entry with LR intact
]


def h32(a: int, b: int) -> bytes:
    return struct.pack("<HH", a, b)


def decode_bl(d: bytes, off: int, va: int):
    hw1, hw2 = struct.unpack_from("<HH", d, off)
    if (hw1 & 0xF800) != 0xF000 or (hw2 & 0xD000) != 0xD000:
        return None
    s = (hw1 >> 10) & 1
    imm10 = hw1 & 0x3FF
    j1 = (hw2 >> 13) & 1
    j2 = (hw2 >> 11) & 1
    imm11 = hw2 & 0x7FF
    i1 = ~(j1 ^ s) & 1
    i2 = ~(j2 ^ s) & 1
    imm = (s << 24) | (i1 << 23) | (i2 << 22) | (imm10 << 12) | (imm11 << 1)
    if s:
        imm -= 1 << 25
    return va + 4 + imm


def encode_bl(src_va: int, dst_va: int) -> bytes:
    imm = dst_va - (src_va + 4)
    if imm % 2 or not -0x1000000 <= imm <= 0xFFFFFE:
        raise ValueError(f"BL out of range: {imm:#x}")
    v = imm & 0x1FFFFFF
    s, i1, i2 = (v >> 24) & 1, (v >> 23) & 1, (v >> 22) & 1
    imm10, imm11 = (v >> 12) & 0x3FF, (v >> 1) & 0x7FF
    j1, j2 = ((~i1) & 1) ^ s, ((~i2) & 1) ^ s
    return h32(0xF000 | (s << 10) | imm10,
               0xD000 | (j1 << 13) | (j2 << 11) | imm11)


def build_recorder() -> bytes:
    """Assemble with keystone, patch the literal and the tail branch, verify
    with a capstone round-trip."""
    from keystone import Ks, KS_ARCH_ARM, KS_MODE_THUMB
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB

    ks = Ks(KS_ARCH_ARM, KS_MODE_THUMB)
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)

    src = "\n".join(RECORDER_SRC).replace("#LIT", "#0").replace("#FS", "0")
    enc, _ = ks.asm(src, REC_RT)
    code = bytearray(enc)

    while len(code) % 4:
        code.append(0)
    lit_off = len(code)
    code += struct.pack("<I", LOG_RT)

    patched_lit = False
    for i in range(0, lit_off, 2):
        hw = struct.unpack_from("<H", code, i)[0]
        if (hw & 0xF800) == 0x4800:            # ldr r0,[pc,#imm8]
            pc = (REC_RT + i + 4) & ~3
            delta = (REC_RT + lit_off) - pc
            if not (0 <= delta < 1024 and delta % 4 == 0):
                raise SystemExit(f"LOG literal out of range: {delta}")
            struct.pack_into("<H", code, i, 0x4800 | (delta // 4))
            patched_lit = True
            break
    if not patched_lit:
        raise SystemExit("could not find ldr r0,[pc,#imm] to patch")

    if len(code) > REC_SIZE:
        raise SystemExit(f"recorder too large: {len(code):#x} > {REC_SIZE:#x}")
    out = bytes(code) + bytes(REC_SIZE - len(code))

    def norm(s: str) -> str:
        """Compare meaning, not spelling: capstone drops `,#0]`, folds
        `adds rX,rX,#n` to `adds rX,#n`, and prints pop.w where keystone used
        the 32-bit form."""
        t = s.replace(" ", "").replace("#0x", "#").lower()
        t = t.replace(",#0]", "]").replace("pop.w", "pop").replace("push.w", "push")
        for r in "01234567":
            t = t.replace(f"addsr{r},r{r},", f"addsr{r},")
            t = t.replace(f"subsr{r},r{r},", f"subsr{r},")
        return t

    got = {norm(f"{i.mnemonic} {i.op_str}") for i in md.disasm(out, REC_RT)}
    missing = []
    for ln in RECORDER_SRC:
        want = norm(ln.replace("#LIT", "#0"))
        if want in got:
            continue
        if want.startswith("ldrr0,[pc") and any(g.startswith("ldrr0,[pc") for g in got):
            continue
        if want.startswith("b.w") and any(g.startswith("b.w") for g in got):
            continue
        missing.append(ln)
    if missing:
        raise SystemExit(f"round-trip verification failed for: {missing}; got {sorted(got)}")
    return out


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    prog = open(PROG, "rb").read()

    # ---- fail closed ---------------------------------------------------
    if prog[FS_OFF:FS_OFF + 4] != FS_STOCK:
        raise SystemExit(f"fs entry is not stock: {prog[FS_OFF:FS_OFF+4].hex()}")
    if prog[0x0F9060:0x0F9064] != bytes.fromhex("46f0cedf"):
        raise SystemExit("base is not the probe8 image (hook at 0x0F9060 missing)")
    for off, size, what in ((REC_OFF, REC_SIZE, "recorder"),
                            (LOG_OFF, LOG_SIZE, "log")):
        if prog[off:off + size] != b"\xff" * size:
            raise SystemExit(f"{what} window at {off:#x} is not blank 0xFF")
    if struct.unpack_from("<HH", prog, BODY_VER_OFF) != BODY_VER_STOCK:
        raise SystemExit("body version not stock")

    site_offs = [s - LINK for s in SITES]
    for site, off in zip(SITES, site_offs):
        t = decode_bl(prog, off, site)
        if t != FS_VA:
            raise SystemExit(f"site {site:#x} is not a bl to fs entry "
                             f"(target {t if t is None else hex(t)})")

    rec = build_recorder()
    patched = bytearray(prog)
    new_bls = {}
    for site, off in zip(SITES, site_offs):
        bl = encode_bl(site, REC_LINKED)      # relative offset is the same in
                                              # linked and runtime space
        if encode_bl(site + DELTA, REC_RT) != bl:
            raise SystemExit(f"bl encoding differs for site {site:#x}")
        patched[off:off + 4] = bl
        new_bls[site] = bl.hex()
    patched[REC_OFF:REC_OFF + REC_SIZE] = rec
    patched[LOG_OFF:LOG_OFF + LOG_SIZE] = b"\x00" * LOG_SIZE
    with open(PATCHED_PROG, "wb") as f:
        f.write(patched)

    print(f"fs entry prog+{FS_OFF:#x}: {FS_STOCK.hex()} kept untouched")
    print(f"{len(SITES)} call sites -> bl {REC_RT:#x} (runtime)")
    for site in SITES:
        print(f"  {site:#010x}: {new_bls[site]}")
    print(f"recorder prog+{REC_OFF:#x}: {len(rec):#x} bytes, keystone + capstone")
    print(f"log      prog+{LOG_OFF:#x}: {LOG_SIZE:#x} bytes zeroed")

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
        "fs_entry_stock": plain[FS_OFF:FS_OFF + 4] == FS_STOCK,
        "recorder": plain[REC_OFF:REC_OFF + len(rec)] == rec,
        "log_zeroed": plain[LOG_OFF:LOG_OFF + LOG_SIZE] == b"\x00" * LOG_SIZE,
        "body_ver": plain[BODY_VER_OFF:BODY_VER_OFF + 4] ==
                    struct.pack("<HH", BODY_VER, BODY_VER),
        "probe8_kept": plain[0x0F9060:0x0F9064] == bytes.fromhex("46f0cedf"),
        "recorder_log_runtime": LOG_RT in {
            struct.unpack_from("<I", plain, REC_OFF + i)[0]
            for i in range(0, len(rec) - 4, 4)},
    }
    for site, off in zip(SITES, site_offs):
        checks[f"site_{site:#x}"] = plain[off:off + 4] == bytes.fromhex(new_bls[site])
        checks[f"site_{site:#x}_targets_rec"] = decode_bl(plain, off, site) == REC_LINKED

    print(json.dumps(checks, indent=2))
    print("image:", OUT_IMG, len(img), "bytes",
          hashlib.sha256(img).hexdigest()[:16])
    if not all(checks.values()):
        bad = [k for k, v in checks.items() if not v]
        raise SystemExit(f"probe10 verification FAILED: {bad}")
    print("probe10 OK - built offline, NOT flashed")


if __name__ == "__main__":
    main()
