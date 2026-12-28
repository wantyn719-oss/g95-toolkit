#!/usr/bin/env python3
"""Audit every call target in the postboot1 bridge/payload of a built image.

Why: three flashes failed on address-space mistakes (program link vs runtime
vs postboot1 common). This tool decrypts the program component, extracts the
bridge (file 0x940000) and payload (file 0x940800), and resolves:

  * bl <imm>        -> runtime = runtime_base + (imm - asm_address)
  * movw/movt reg + blx reg -> absolute runtime value

Every call target must be in ALLOWED_CALLS. Unknown absolute targets are
printed and fail the audit. Read-only; it never touches a camera or a card.

Usage:
  python g95_addr_audit.py artifacts/base/postboot1_probe/G95__V13.bin
"""
from __future__ import annotations

import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_addr as A                                               # noqa: E402
import lumix_aes5 as aes                                          # noqa: E402
import lumix_upd as upd                                           # noqa: E402
from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB                # noqa: E402

PROG_OFF = A.PROGRAM_TAIL_FILE_OFF
PAYLOAD_OFF = A.PAYLOAD_FILE_OFF
BRIDGE_RT = A.LOADER_BRIDGE_RT
BRIDGE_ASM = A.runtime_to_postboot_common(BRIDGE_RT)
PAYLOAD_RT = A.LOADER_PAYLOAD_RT
PAYLOAD_ASM = A.runtime_to_postboot_common(PAYLOAD_RT)
PB1_HOOK_OFF = 0x30
PB1_HOOK_VA = A.POSTBOOT_LINK_BASE + PB1_HOOK_OFF
PB1_RT = A.POSTBOOT_RT_BASE
BRIDGE_EXPECTED_RT = A.LOADER_BRIDGE_RT

# Runtime targets that are legitimate for this bridge/payload.
ALLOWED_CALLS = {
    0x841F3850: "UI callee (original postboot1 call)",
    0x841F3851: "UI callee | Thumb",
    0x847C0800: "loader payload entry",
    0x847C0801: "loader payload entry | Thumb",
    0x841FF534: "fs_parse_path",
    0x84168268: "fs_open",
    0x841693F2: "fs_getsize",
    0x84168490: "fs_read",
    0x84168552: "fs_write",
    0x8416839E: "fs_close",
    0x8424285E: "fs cache flush wrapper",
    0x8434AF3C: "raw ARM dcache clean+invalidate",
    0x8434B110: "raw ARM icache invalidate all",
}


def disasm(code: bytes, asm_base: int):
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    md.detail = True
    return list(md.disasm(code, asm_base))


def audit_block(code: bytes, asm_base: int, rt_base: int, name: str):
    ins = disasm(code, asm_base)
    regs: dict[int, int] = {}
    problems = []
    calls = []
    for i, x in enumerate(ins):
        try:
            ops = x.operands
        except Exception:
            continue
        if x.mnemonic in ("movw", "mov.w") and len(ops) == 2:
            try:
                regs[ops[0].reg] = ops[1].imm & 0xFFFF
            except Exception:
                pass
        elif x.mnemonic == "movt" and len(ops) == 2:
            try:
                regs[ops[0].reg] = (regs.get(ops[0].reg, 0) & 0xFFFF) | ((ops[1].imm & 0xFFFF) << 16)
            except Exception:
                pass
        elif x.mnemonic.startswith(("ldr", "mov")) and ops:
            # A load/overwrite invalidates the movw/movt tracking for the
            # destination register (e.g. the plugin entry comes from [sp]).
            try:
                regs.pop(ops[0].reg, None)
            except Exception:
                pass
        elif x.mnemonic == "bl" and ops and ops[0].type == 2:  # ARM_OP_IMM
            # The disassembler's imm is already absolute in the common space.
            tgt = A.program_common_to_runtime(ops[0].imm)
            ok = tgt in ALLOWED_CALLS
            calls.append((x.address, "bl", tgt, ok))
            if not ok:
                problems.append((x.address, "bl", tgt))
        elif x.mnemonic == "bx" and ops and ops[0].type == 1:  # ARM_OP_REG
            reg = ops[0].reg
            val = regs.get(reg)
            if val is not None:
                ok = val in ALLOWED_CALLS
                calls.append((x.address, f"bx r{reg}", val, ok))
                if not ok:
                    problems.append((x.address, f"bx r{reg}", val))
        elif x.mnemonic == "blx" and ops and ops[0].type == 1:  # ARM_OP_REG
            reg = ops[0].reg
            val = regs.get(reg)
            if val is None:
                continue
            ok = val in ALLOWED_CALLS
            calls.append((x.address, f"blx r{reg}", val, ok))
            if not ok:
                problems.append((x.address, f"blx r{reg}", val))
    print(f"--- {name}: {len(calls)} resolved calls ---")
    for a, kind, tgt, ok in calls:
        label = ALLOWED_CALLS.get(tgt, "UNKNOWN")
        print(f"  {a:08x}: {kind:8s} -> {tgt:#010x}  {'OK' if ok else 'FAIL'}  {label}")
    if problems:
        print(f"{name}: {len(problems)} DISALLOWED target(s)")
        for a, kind, tgt in problems:
            print(f"  {a:08x}: {kind} -> {tgt:#010x}")
        return False
    print(f"{name}: PASS")
    return True


def audit_hook(pb1: bytes) -> bool:
    """The postboot1 hook must land on the bridge at 0x847C0000."""
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    md.detail = True
    code = pb1[PB1_HOOK_OFF:PB1_HOOK_OFF + 4]
    ins = list(md.disasm(code, PB1_HOOK_VA))
    if not ins or ins[0].mnemonic != "bl":
        print(f"--- postboot1 hook: not a bl ({code.hex()}) -> FAIL ---")
        return False
    asm_tgt = ins[0].operands[0].imm & 0xFFFFFFFF
    # Single source of truth: postboot common -> runtime.
    rt_tgt = A.postboot_common_to_runtime(asm_tgt)
    ok = rt_tgt == BRIDGE_EXPECTED_RT
    print(f"--- postboot1 hook: bl {asm_tgt:#010x} -> runtime {rt_tgt:#010x} "
          f"{'OK' if ok else 'FAIL'} (expected {BRIDGE_EXPECTED_RT:#010x}) ---")
    return ok


def main() -> None:
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        BASE, "artifacts/base/postboot1_probe/G95__V13.bin")
    img = open(path, "rb").read()
    rep = upd.parse(img)
    key = bytes.fromhex(open(os.path.join(BASE, "g95-tools/g95_key.txt"),
                             encoding="utf-8").read().strip())
    c = next(x for x in rep["components"] if x["name"] == "program")
    plain = aes.decode_cbc(img[c["offset"]:c["offset"] + c["size"]],
                           bytes.fromhex(c["iv"]), key)
    bridge = plain[PROG_OFF:PROG_OFF + 0x60]
    payload = plain[PAYLOAD_OFF:PAYLOAD_OFF + 0x400]
    p1 = next(x for x in rep["components"] if x["name"] == "postboot1")
    pb1 = aes.decode_cbc(img[p1["offset"]:p1["offset"] + p1["size"]],
                         bytes.fromhex(p1["iv"]), key)
    ok0 = audit_hook(pb1)
    ok1 = audit_block(bridge, BRIDGE_ASM, BRIDGE_RT, "bridge")
    ok2 = audit_block(payload, PAYLOAD_ASM, PAYLOAD_RT, "payload")
    all_ok = ok0 and ok1 and ok2
    print("ADDRESS AUDIT", "PASS" if all_ok else "FAIL")
    sys.exit(0 if all_ok else 1)


if __name__ == "__main__":
    main()
