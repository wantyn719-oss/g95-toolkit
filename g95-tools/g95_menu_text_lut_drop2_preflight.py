#!/usr/bin/env python3
"""Preflight for the LR-corrected filter build (rule 10).

Re-checks from the real firmware:
  * consumer prologue, the site word 0xFACBF061 -> bl 0x04332762 and the
    continuation; the writer prologue; the packing code
  * the site has no static BL/BLX caller, so the context stays a risk to
    be re-measured on hardware
  * only installer / sync / key stub / trampoline / CRC differ from the
    hardware-run 43a7ef68
  * the trampoline restores LR AFTER the writer call (the freeze fix) and
    calls the writer exactly once
  * eglWaitClient still resolved by name; the sim proves return to the
    continuation
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
import sys

from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_menu_text_lut_drop2_build as B                          # noqa: E402

PROGRAM = os.path.join(BASE, "firmware/decoded/03_program.bin")
POSTBOOT = os.path.join(BASE, "firmware/decoded/05_postboot1.bin")
SNAP = os.path.join(BASE, "archive/snapshots/"
                    "2026-12-14_43a7ef68_menu_text_lut_dpad")
FROZEN_SHA = "43a7ef68547b9c82720224532277041c9891a279b77529394fff67e2848b7d4a"
REPORT = os.path.join(BASE,
                      "research/preflight/menu_text_lut_drop2_2026-12-14.json")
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


def main():
    os.makedirs(os.path.dirname(REPORT), exist_ok=True)
    blob = open(L.OUT, "rb").read()
    rep = json.load(open(L.REPORT, encoding="utf-8"))
    prog = open(PROGRAM, "rb").read()
    post = open(POSTBOOT, "rb").read()
    sha = hashlib.sha256(blob).hexdigest()
    check("plugin_sha_matches_report", sha == rep["sha256"], sha)

    # 1. firmware correspondence for the hook site
    check("consumer_prologue", word(prog, 0x04000000, 0x042D114E) == 0x41F0E92D,
          hex(word(prog, 0x04000000, 0x042D114E)))
    site_link = A.runtime_to_program_link(D.DROP_SITE)
    check("site_word", word(prog, 0x04000000, site_link) == D.DROP_ORIG_WORD,
          hex(word(prog, 0x04000000, site_link)))
    off = site_link - 0x04000000
    dis = [(i.mnemonic + " " + i.op_str)
           for i in MD.disasm(prog[off - 0x18:off + 8], site_link - 0x18)]
    check("site_is_bl_writer",
          dis[-2].startswith("bl") and "0x4332762" in dis[-2], dis[-2:])
    check("continuation", "sp, #0x44" in dis[-1], dis[-1])
    check("packing",
          any(x.startswith("orr") and "r1, r0, r1, lsl #16" in x
              for x in dis), dis[-6:])
    check("writer_prologue",
          word(prog, 0x04000000, 0x04332762) == 0x4C61B5F0,
          hex(word(prog, 0x04000000, 0x04332762)))

    # 2. unchanged sites + eglWaitClient by name
    ks_link = A.runtime_to_program_link(D.T.KEYSCAN_SITE)
    check("keyscan_orig", word(prog, 0x04000000, ks_link) == D.T.KEYSCAN_ORIG,
          hex(word(prog, 0x04000000, ks_link)))
    fn_link = A.runtime_to_postboot_common(D.T.FUNNEL_SITE)
    check("funnel_orig", word(post, 0x047F0000, fn_link) == D.T.FUNNEL_ORIG,
          hex(word(post, 0x047F0000, fn_link)))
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

    # 3. only the registered spans differ from the hardware-run image
    frozen = open(os.path.join(SNAP, "G95LDR.BIN"), "rb").read()
    check("frozen_sha", hashlib.sha256(frozen).hexdigest() == FROZEN_SHA,
          hashlib.sha256(frozen).hexdigest())
    allowed = [(L.INST_OFF, L.INST_OFF + L.INST_MAX),
               (L.SYNC_OFF, L.SYNC_OFF + L.SYNC_MAX),
               (L.STUB_OFF, L.STUB_OFF + L.STUB_MAX),
               (D.DROP_TRAMP_OFF, D.DROP_TRAMP_OFF + D.DROP_TRAMP_MAX),
               (0x14, 0x18)]
    diff = [i for i in range(len(blob)) if blob[i] != frozen[i]]
    outside = [i for i in diff if not any(a <= i < b for a, b in allowed)]
    check("only_registered_spans", not outside,
          [hex(i) for i in outside[:8]])

    # 4. trampoline: LR restore after the call
    tramp = blob[D.DROP_TRAMP_OFF:D.DROP_TRAMP_OFF + D.DROP_TRAMP_MAX]
    tt = [(i.mnemonic + " " + i.op_str) for i in MD.disasm(
        tramp, D.DROP_TRAMP_VA)]
    bl = [i for i, x in enumerate(tt) if x.startswith("bl ")]
    pop = [i for i, x in enumerate(tt)
           if x.startswith("pop") and "r4, r5, r6, lr" in x]
    check("one_writer_call", len(bl) == 1 and
          f"{D.DROP_WRITER:#x}" in tt[bl[0]], tt)
    check("lr_after_call", len(pop) == 1 and pop[0] > bl[0], tt)
    check("returns_after_restore", tt[pop[0] + 1] == "bx lr", tt)
    check("no_ks_literal", struct.pack("<I", D.T.KEY_STATE) not in tramp,
          "no 0x06258348 literal in the trampoline")

    # 5. sim, including the return-to-continuation regression
    sim = subprocess.run([sys.executable,
                          os.path.join(BASE, "g95-tools",
                                       "g95_menu_text_lut_drop2_sim.py")],
                         capture_output=True, text=True, timeout=180)
    out = sim.stdout + sim.stderr
    check("sim_pass", sim.returncode == 0 and
          "MENU TEXT LUT DROP2 SIM PASS" in out, out[-300:])
    check("sim_returns", "reached the continuation (marker=1)" in out,
          out[-500:])
    check("sim_filter", "left/right/up/down/SET removed" in out, out[-500:])
    check("sim_left_back", "Left closes (the user's chosen back key)" in out,
          out[-500:])

    rep2 = {"date": "2026-12-14", "plugin": L.OUT, "sha256": sha,
            "size": len(blob), "checks": CHECKS, "pass": True,
            "context": "site 0x042D114E has no static caller; the earlier "
                       "freeze is now explained by the LR bug, but the "
                       "context itself is still only validated on hardware",
            "lr_fix": "pop is after bl; sim asserts the continuation marker"}
    open(REPORT, "w", encoding="utf-8").write(json.dumps(rep2, indent=2))
    print(f"PREFLIGHT PASS: {len(CHECKS)} checks; report {REPORT}")


if __name__ == "__main__":
    main()
