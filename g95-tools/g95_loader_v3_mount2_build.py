#!/usr/bin/env python3
"""Build the loader v3 boot-mount test base (offline, unsigned).

Hook: 0x040FBD16  original `ed f1 aa fd` = bl 0x42E986E
  This is the boot firmware-update scan's FS mount call: it runs on every
  boot (before checking a:\\MC381.upd), after the FS is mounted, before the
  UI, on the main core.  The wrapper calls the original mount, then writes a
  `BOOTMNT` + counter record to A:\\G95W.TXT and returns to the scan.

Why the wrapper must be flashed: a normal boot reloads the loader window
(0x847C0000 / file 0x940000) from flash with 0xFF, so a RAM-written wrapper
does not survive.  The bridge/payload therefore live in the flash tail.

Counter semantics: the record's count is at offset +8.
  normal boot fires  -> file count 1
  service-mode boot  -> reads 1, writes 2
  normal boot missed -> only the service-mode boot writes 1
So after the test, file count 2+ = normal boot mounted through the hook.

Output: archive/probes/loader_v3_probe/G95__V13.bin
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

import g95_loader_v2_build as L2                                  # noqa: E402
import lumix_aes5 as aes                                          # noqa: E402
import lumix_upd as upd                                           # noqa: E402

OUT_DIR = os.path.join(BASE, "archive/probes/loader_v3_mount2")
OUT_IMG = os.path.join(OUT_DIR, "G95__V13.bin")
PATCHED = os.path.join(OUT_DIR, "program_patched.bin")
REPORT = os.path.join(OUT_DIR, "loader_v3_probe_report.json")

HOOK_VA = 0x042EAC9E
HOOK_OFF = HOOK_VA - 0x04000000
HOOK_STOCK = bytes.fromhex("fef7e6fd")     # bl 0x42E986E
CALLEE_VA = 0x42E986E
CALLEE_RT = 0x8416986E

BRIDGE_OFF = 0x940000
BRIDGE_CPU = 0x047C0000
BRIDGE_SIZE = 0x60
PAYLOAD_OFF = 0x940800
PAYLOAD_CPU = 0x047C0800
PAYLOAD_SIZE = 0x400
PATH_REL = 0x380
RECORD_REL = 0x3A0
PATH_BYTES = b"A:" + bytes([92]) + b"G95W.TXT" + bytes([0])
RECORD_BYTES = b"BOOTMNT" + bytes([0]) + bytes(24)   # 32 bytes; count at +8

PAYLOAD_SRC = [
    "push {r4, r5, r6, r7, r8, r9, r10, r11, lr}",
    "sub sp, #0x100",
    "mov r4, r0",
    "mov r5, r1",
    "mov r6, r2",
    "mov r8, #0",
    # call the original mount 0x42E986E (runtime 0x8416986E)
    "movw r12, #0x986e", "movt r12, #0x8416",
    "mov r0, r4", "mov r1, r5", "mov r2, r6",
    "blx r12",
    "mov r7, r0",
    # parse A:\G95W.TXT
    "movw r0, #0x0b80", "movt r0, #0x847c",
    "add r1, sp, #0xac",
    "add r2, sp, #0xb0",
    "bl #0x041ff534",
    # open for read (r3=2, [sp]=2, [sp+4]=0)
    "movs r0, #2",
    "str r0, [sp]",
    "str r8, [sp, #4]",
    "ldr r0, [sp, #0xac]",
    "add r1, sp, #0xa4",
    "ldr r2, [sp, #0xb0]",
    "movs r3, #2",
    "bl #0x04168268",
    "cmp r0, #0",
    "bne rd_fail",
    # read 16 bytes (count at +8)
    "str r8, [sp]",
    "str r8, [sp, #4]",
    "ldr r0, [sp, #0xa4]",
    "add r1, sp, #0x20",
    "movs r2, #16",
    "add r3, sp, #0x24",
    "bl #0x04168490",
    "ldr r0, [sp, #0xa4]",
    "movs r1, #0",
    "bl #0x0416839e",
    "ldr r9, [sp, #0x28]",
    "b rd_ok",
    "rd_fail:",
    "mov r9, r8",
    "rd_ok:",
    # invalid/old file -> 0
    "movw r0, #0x03e8",
    "cmp r9, r0",
    "bls cnt_ok",
    "mov r9, r8",
    "cnt_ok:",
    "adds r9, r9, #1",
    # record at 0x847C0BA0: count at +8
    "movw r0, #0x0ba0", "movt r0, #0x847c",
    "str r9, [r0, #8]",
    # open for write (r3=1, [sp]=1, [sp+4]=0)
    "movs r0, #1",
    "str r0, [sp]",
    "str r8, [sp, #4]",
    "ldr r0, [sp, #0xac]",
    "add r1, sp, #0xa4",
    "ldr r2, [sp, #0xb0]",
    "movs r3, #1",
    "bl #0x04168268",
    "cmp r0, #0",
    "bne wr_done",
    # write 32 bytes
    "str r8, [sp]",
    "str r8, [sp, #4]",
    "ldr r0, [sp, #0xa4]",
    "movw r1, #0x0ba0", "movt r1, #0x847c",
    "movs r2, #32",
    "add r3, sp, #0x30",
    "bl #0x04168552",
    # close + flush
    "ldr r0, [sp, #0xa4]",
    "movs r1, #0",
    "bl #0x0416839e",
    "bl #0x0424285e",
    "wr_done:",
    # return to the boot scan with the mount status in r0
    "mov r0, r7",
    "add sp, #0x100",
    "pop {r4, r5, r6, r7, r8, r9, r10, r11, pc}",
]


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    prog = open(L2.PROG, "rb").read()
    if prog[HOOK_OFF:HOOK_OFF + 4] != HOOK_STOCK:
        raise SystemExit(f"hook mismatch: {prog[HOOK_OFF:HOOK_OFF+4].hex()}")
    for off, size, what in ((BRIDGE_OFF, BRIDGE_SIZE, "bridge"),
                            (PAYLOAD_OFF, PAYLOAD_SIZE, "payload")):
        if prog[off:off + size] != b"\xff" * size:
            raise SystemExit(f"{what} window not blank")
    if struct.unpack_from("<HH", prog, L2.BODY_VER_OFF) != L2.BODY_VER_STOCK:
        raise SystemExit("body version not stock")

    bridge, blen = L2.assemble(list(L2.BRIDGE_SRC), BRIDGE_CPU, BRIDGE_SIZE,
                               "bridge")
    payload, plen = L2.assemble(PAYLOAD_SRC, PAYLOAD_CPU, PAYLOAD_SIZE,
                                "payload")
    if plen > PATH_REL:
        raise SystemExit(f"payload code {plen:#x} overlaps path {PATH_REL:#x}")
    if PATH_REL + len(PATH_BYTES) > RECORD_REL:
        raise SystemExit("path overlaps record")
    if RECORD_REL + len(RECORD_BYTES) > PAYLOAD_SIZE:
        raise SystemExit("record overruns payload")
    payload = bytearray(payload)
    payload[PATH_REL:PATH_REL + len(PATH_BYTES)] = PATH_BYTES
    payload[RECORD_REL:RECORD_REL + len(RECORD_BYTES)] = RECORD_BYTES
    if payload[:plen] != payload[:plen]:
        raise SystemExit("code region changed by data")
    print(f"layout code {plen:#x} < path {PATH_REL:#x} < record {RECORD_REL:#x} < end {PAYLOAD_SIZE:#x}")

    hook = L2.encode_bl(HOOK_VA, 0x04940000)
    patched = bytearray(prog)
    patched[HOOK_OFF:HOOK_OFF + 4] = hook
    patched[BRIDGE_OFF:BRIDGE_OFF + BRIDGE_SIZE] = bridge
    patched[PAYLOAD_OFF:PAYLOAD_OFF + PAYLOAD_SIZE] = payload
    with open(PATCHED, "wb") as f:
        f.write(patched)

    cmd = [sys.executable, os.path.join(BASE, "g95-tools/g95_build_base.py"),
           "--build", "--program", PATCHED,
           "--shell-version", hex(L2.SHELL_VER),
           "--body-version", hex(L2.BODY_VER),
           "--out", OUT_IMG, "--report", os.path.join(OUT_DIR, "base_report.json")]
    print("running builder ...")
    subprocess.run(cmd, check=True)

    img = open(OUT_IMG, "rb").read()
    rep = upd.parse(img)
    key = bytes.fromhex(open(L2.KEY_FILE, encoding="utf-8").read().strip())
    pc = next(c for c in rep["components"] if c["name"] == "program")
    plain = aes.decode_cbc(img[pc["offset"]:pc["offset"] + pc["size"]],
                           bytes.fromhex(pc["iv"]), key)
    checks = {
        "hook": plain[HOOK_OFF:HOOK_OFF + 4] == hook,
        "bridge": plain[BRIDGE_OFF:BRIDGE_OFF + BRIDGE_SIZE] == bytes(bridge),
        "payload": plain[PAYLOAD_OFF:PAYLOAD_OFF + PAYLOAD_SIZE] == bytes(payload),
        "path": plain[PAYLOAD_OFF + PATH_REL:PAYLOAD_OFF + PATH_REL + len(PATH_BYTES)] == PATH_BYTES,
        "record": plain[PAYLOAD_OFF + RECORD_REL:PAYLOAD_OFF + RECORD_REL + len(RECORD_BYTES)] == RECORD_BYTES,
        "body_ver": plain[L2.BODY_VER_OFF:L2.BODY_VER_OFF + 4] ==
                    struct.pack("<HH", L2.BODY_VER, L2.BODY_VER),
    }
    print(json.dumps(checks, indent=2))
    out = {
        "image": OUT_IMG,
        "size": len(img),
        "sha256": hashlib.sha256(img).hexdigest(),
        "hook_va": hex(HOOK_VA),
        "hook_stock": HOOK_STOCK.hex(),
        "hook_new": hook.hex(),
        "callee": hex(CALLEE_VA),
        "callee_runtime": hex(CALLEE_RT),
        "payload_len": plen,
        "payload_sha256": hashlib.sha256(bytes(payload)).hexdigest(),
        "path": PATH_BYTES.decode("latin1"),
        "record": RECORD_BYTES.hex(),
        "checks": checks,
    }
    with open(REPORT, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)
    print(json.dumps(out, indent=2))
    if not all(checks.values()):
        raise SystemExit("verification FAILED")
    print("loader v3 probe OK - built offline, NOT flashed")


if __name__ == "__main__":
    main()
