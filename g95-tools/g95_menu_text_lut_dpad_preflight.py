#!/usr/bin/env python3
"""Firmware-correspondence preflight for the d-pad build (rule 10).

Re-checks, from the real firmware and the real record layout:
  * the key site word, the funnel site word, the live and still LUT words
  * the swap trampoline continuation and the surface record
  * eglWaitClient resolved from the EGL export table by name
  * the display + LUT halves byte-identical to the 92e8ad7a snapshot
  * the new key stub's only external call is the original key scan
  * the stub fits its slot and never stores through the ks pointer
  * the sim passes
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
import g95_menu_text_lut_dpad_build as B                          # noqa: E402

PROGRAM = os.path.join(BASE, "firmware/decoded/03_program.bin")
POSTBOOT = os.path.join(BASE, "firmware/decoded/05_postboot1.bin")
SNAPSHOT = os.path.join(BASE, "archive/snapshots/"
                        "2026-12-13_92e8ad7a_menu_text_lut")
FROZEN_SHA = "92e8ad7a17dc455b16b07c93340c69f8c05a09e94f4c3fa815d9c985da15d4fb"
REPORT = os.path.join(BASE, "research/preflight/menu_text_lut_dpad_2026-12-14.json")
MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
CHECKS = []


def check(name, ok, detail):
    CHECKS.append({"name": name, "pass": bool(ok), "detail": detail})
    if not ok:
        raise AssertionError(f"{name}: {detail}")


def word(data, base, link):
    return struct.unpack_from("<I", data, link - base)[0]


def main():
    os.makedirs(os.path.dirname(REPORT), exist_ok=True)
    blob = open(B.L.OUT, "rb").read()
    rep = json.load(open(B.L.REPORT, encoding="utf-8"))
    prog = open(PROGRAM, "rb").read()
    post = open(POSTBOOT, "rb").read()
    sha = hashlib.sha256(blob).hexdigest()
    check("plugin_sha_matches_report", sha == rep["sha256"], sha)

    # 1. hook sites in the real firmware
    ks_link = A.runtime_to_program_link(B.T.KEYSCAN_SITE)
    check("keyscan_orig", word(prog, 0x04000000, ks_link) == B.T.KEYSCAN_ORIG,
          hex(word(prog, 0x04000000, ks_link)))
    fn_link = A.runtime_to_postboot_common(B.T.FUNNEL_SITE)
    check("funnel_orig", word(post, 0x047F0000, fn_link) == B.T.FUNNEL_ORIG,
          hex(word(post, 0x047F0000, fn_link)))
    for name, site, orig in (("live", B.L.LIVE_HOOK, B.L.LIVE_ORIG_WORD),
                             ("still", B.L.STILL_HOOK, B.L.STILL_ORIG_WORD)):
        link = A.runtime_to_program_link(site)
        got = word(prog, 0x04000000, link)
        check(f"{name}_orig", got == orig, hex(got))

    # 2. eglWaitClient by name from the export table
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
    check("egl_wait_by_name", found == 0x0490F873, hex(found) if found else "missing")
    # the plugin's own EGL constant must be that address (runtime)
    check("plugin_calls_it", B.L.EGL_WAIT_CLIENT == 0x8490F872, hex(B.L.EGL_WAIT_CLIENT))

    # 3. only the key stub differs from the verified snapshot
    frozen = open(os.path.join(SNAPSHOT, "G95LDR.BIN"), "rb").read()
    check("frozen_sha", hashlib.sha256(frozen).hexdigest() == FROZEN_SHA,
          hashlib.sha256(frozen).hexdigest())
    # the header CRC at 0x14 is expected to change with the stub
    diff = [i for i in range(len(blob))
            if not (0x14 <= i < 0x18) and blob[i] != frozen[i]]
    check("only_stub_changed",
          bool(diff) and min(diff) >= B.L.STUB_OFF
          and max(diff) < B.L.STUB_OFF + B.L.STUB_MAX,
          {"min": hex(min(diff)) if diff else None,
           "max": hex(max(diff)) if diff else None})

    # 4. key stub shape
    stub = blob[B.L.STUB_OFF:B.L.STUB_OFF + B.L.STUB_MAX]
    st = [(i.mnemonic + " " + i.op_str).replace("ip", "r12")
          for i in MD.disasm(stub, B.L.STUB_VA)]
    calls = [x for x in st if x.startswith("bl ")]
    check("stub_one_external_call", len(calls) == 1, calls)
    check("stub_calls_key_scan", f"#{B.T.KEYSCAN_TARGET:#x}" in calls[0], calls[0])
    check("stub_no_ks_store",
          not any(x.startswith("str") and "[r4]" in x for x in st),
          [x for x in st if x.startswith("str") and "[r4]" in x])
    check("stub_fits", len(B.build_stub()) <= B.L.STUB_MAX,
          {"len": len(B.build_stub()), "max": hex(B.L.STUB_MAX)})
    for want in ("tst.w r0, #0x400", "tst.w r0, #4", "tst.w r0, #8",
                 "tst.w r0, #0x20", "tst.w r0, #1"):
        check(f"stub_has_{want.split('#')[1]}", want in st, st[:6])

    # 5. sim
    sim = subprocess.run([sys.executable,
                          os.path.join(BASE, "g95-tools",
                                       "g95_menu_text_lut_dpad_sim.py")],
                         capture_output=True, text=True, timeout=180)
    out = sim.stdout + sim.stderr
    check("sim_pass", sim.returncode == 0 and "MENU DPAD KEY SIM PASS" in out,
          out[-400:])
    check("sim_wrap", "Down wraps 1,2,0; Up wraps 2,1" in out, out[-600:])
    check("sim_afae_no_cycle", "second AF/AE does not change the selection" in out,
          out[-600:])

    report = {"date": "2026-12-14", "plugin": B.L.OUT, "sha256": sha,
              "size": len(blob), "checks": CHECKS, "pass": True,
              "notes": "rule 10: hook words from the real firmware, eglWaitClient "
                       "resolved by name; display and LUT halves byte-identical to "
                       "the hardware-verified 92e8ad7a snapshot"}
    open(REPORT, "w", encoding="utf-8").write(json.dumps(report, indent=2))
    print(f"PREFLIGHT PASS: {len(CHECKS)} checks; report {REPORT}")


if __name__ == "__main__":
    main()
