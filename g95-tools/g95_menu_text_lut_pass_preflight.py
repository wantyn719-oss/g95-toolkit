#!/usr/bin/env python3
"""Preflight for the pass-through probe (rule 10).

Records, from the real firmware and the real image:
  * the consumer prologue and the site word 0xFACBF061 -> bl 0x04332762
  * that the site has NO static BL/BLX caller in the program (context
    unknown -- this is exactly why the probe exists)
  * that the probe differs from the withdrawn 2f093629 only in the
    trampoline slot and the CRC
  * that the trampoline performs no memory access and forwards the call
  * that eglWaitClient is still resolved by name
  * that the sim passes
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
import sys

import numpy as np
from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_menu_text_lut_pass_build as B                           # noqa: E402

PROGRAM = os.path.join(BASE, "firmware/decoded/03_program.bin")
POSTBOOT = os.path.join(BASE, "firmware/decoded/05_postboot1.bin")
DROP_SNAP = os.path.join(BASE,
                         "archive/snapshots/2026-12-14_2f093629_menu_lut_drop")
DROP_SHA = "2f0936292c165021ce2af7bad8e07062c32d8ec27e2e51c5dc97714b4c221b54"
REPORT = os.path.join(BASE,
                      "research/preflight/menu_text_lut_pass_2026-12-14.json")
MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
CHECKS = []
L = B.L
D = B.D


def check(name, ok, detail):
    CHECKS.append({"name": name, "pass": bool(ok), "detail": detail})
    if not ok:
        raise AssertionError(f"{name}: {detail}")


def word(data, base, link):
    return struct.unpack_from("<I", data, link - base)[0]


def callers_of(prog, target):
    hw = np.frombuffer(prog, dtype="<u2")
    n = len(hw) - 1
    hw1 = hw[:-1].astype(np.uint32)
    hw2 = hw[1:].astype(np.uint32)
    idx = np.arange(n, dtype=np.uint32)
    mask = (((hw1 & 0xF800) == 0xF000) & ((hw2 & 0xD000) == 0xD000)) | \
           (((hw1 & 0xF800) == 0xF000) & ((hw2 & 0xD000) == 0xC000))
    i = idx[mask]
    S = (hw1[i] >> 10) & 1
    imm10 = hw1[i] & 0x3FF
    J1 = (hw2[i] >> 13) & 1
    J2 = (hw2[i] >> 11) & 1
    imm11 = hw2[i] & 0x7FF
    I1 = 1 - (J1 ^ S)
    I2 = 1 - (J2 ^ S)
    imm = ((S << 24) | (I1 << 23) | (I2 << 22) |
           (imm10 << 12) | (imm11 << 1)).astype(np.int64)
    imm = np.where(imm & (1 << 24), imm - (1 << 25), imm)
    addr = 0x04000000 + i.astype(np.int64)
    tgt = (addr + 4 + imm) & 0xFFFFFFFF
    return [hex(int(x)) for x in addr[tgt == target]]


def main():
    os.makedirs(os.path.dirname(REPORT), exist_ok=True)
    blob = open(L.OUT, "rb").read()
    rep = json.load(open(L.REPORT, encoding="utf-8"))
    prog = open(PROGRAM, "rb").read()
    post = open(POSTBOOT, "rb").read()
    sha = hashlib.sha256(blob).hexdigest()
    check("plugin_sha_matches_report", sha == rep["sha256"], sha)

    # 1. firmware correspondence
    check("consumer_prologue", word(prog, 0x04000000, 0x042D114E) == 0x41F0E92D,
          hex(word(prog, 0x04000000, 0x042D114E)))
    site_link = A.runtime_to_program_link(D.DROP_SITE)
    check("site_word", word(prog, 0x04000000, site_link) == D.DROP_ORIG_WORD,
          hex(word(prog, 0x04000000, site_link)))
    check("writer_prologue", word(prog, 0x04000000, 0x04332762) == 0x4C61B5F0,
          hex(word(prog, 0x04000000, 0x04332762)))
    callers = callers_of(prog, 0x042D114E)
    check("context_is_unknown", callers == [], callers)

    # 2. the installer's patched word must land on the trampoline
    inst = blob[L.INST_OFF:L.INST_OFF + L.INST_MAX]
    it = [(i.mnemonic + " " + i.op_str) for i in MD.disasm(inst, L.INST_VA)]
    lo = 0  # recompute via the builder for exactness
    new_drop_bl = struct.unpack(
        "<I", L.S.assemble([f"bl #{D.DROP_TRAMP_VA:#x}"], D.DROP_SITE,
                           "x"))[0]
    check("installer_has_word_lo",
          f"movw r1, #{new_drop_bl & 0xFFFF:#x}" in it,
          hex(new_drop_bl & 0xFFFF))
    check("installer_has_word_hi",
          f"movt r1, #{new_drop_bl >> 16:#x}" in it, hex(new_drop_bl >> 16))

    # 3. only the trampoline + CRC differ from the withdrawn image
    old = open(os.path.join(DROP_SNAP, "G95LDR.BIN"), "rb").read()
    check("old_sha", hashlib.sha256(old).hexdigest() == DROP_SHA,
          hashlib.sha256(old).hexdigest())
    diff = [i for i in range(len(blob)) if blob[i] != old[i]]
    outside = [i for i in diff
               if not (D.DROP_TRAMP_OFF <= i < D.DROP_TRAMP_OFF +
                       D.DROP_TRAMP_MAX) and not (0x14 <= i < 0x18)]
    check("one_variable", not outside, [hex(i) for i in outside[:8]])

    # 4. trampoline shape
    tramp = blob[D.DROP_TRAMP_OFF:D.DROP_TRAMP_OFF + D.DROP_TRAMP_MAX]
    tt = [(i.mnemonic + " " + i.op_str) for i in MD.disasm(
        tramp, D.DROP_TRAMP_VA)]
    check("tramp_no_memory",
          not any(x.startswith(("ldr", "str", "movw", "movt"))
                  for x in tt), tt)
    calls = [x for x in tt if x.startswith("bl ")]
    check("tramp_one_call", len(calls) == 1 and
          f"{D.DROP_WRITER:#x}" in calls[0], calls)

    # 5. eglWaitClient still resolved by name
    table = 0x04BCB7A4
    found = None
    for i in range(0, 0x300, 8):
        nva, fva = struct.unpack_from("<II", post, table - 0x047F0000 + i)
        if nva == 0:
            break
        end = post.find(bytes([0]), nva - 0x047F0000)
        name = post[nva - 0x047F0000:end].decode("latin1")
        if name == "eglWaitClient":
            found = fva
            break
    check("egl_wait_by_name", found == 0x0490F873,
          hex(found) if found else "missing")

    # 6. sim
    sim = subprocess.run([sys.executable,
                          os.path.join(BASE, "g95-tools",
                                       "g95_menu_text_lut_pass_sim.py")],
                         capture_output=True, text=True, timeout=180)
    out = sim.stdout + sim.stderr
    check("sim_pass", sim.returncode == 0 and
          "MENU TEXT LUT PASS-THROUGH SIM PASS" in out, out[-300:])
    check("sim_forward", "writer saw r0..r3 unchanged" in out, out[-400:])

    rep2 = {"date": "2026-12-14", "plugin": L.OUT, "sha256": sha,
            "size": len(blob), "checks": CHECKS, "pass": True,
            "purpose": "one-session pass-through probe: is the key-event "
                       "hook site safe at all? no memory access, no filtering",
            "context": "site 0x042D114E has no static BL/BLX caller; context "
                       "unknown; this probe exists to test it",
            "vs_2f093629": "only the trampoline slot and the header CRC differ"}
    open(REPORT, "w", encoding="utf-8").write(json.dumps(rep2, indent=2))
    print(f"PREFLIGHT PASS: {len(CHECKS)} checks; report {REPORT}")


if __name__ == "__main__":
    main()
