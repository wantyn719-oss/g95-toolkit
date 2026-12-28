#!/usr/bin/env python3
"""Preflight for the MENU-key build (rule 10).

  * key-scan / funnel / live / still site words from the real firmware
  * the two restored sites (dispatcher 0x842DAF82, ring filter 0x841511C8)
    are at their original words
  * eglWaitClient by name
  * only installer / sync / stub / CRC differ from 43a7ef68
  * sim passes (MENU toggle, up/down, dead keys)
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
import g95_menu_text_lut_menukey2_build as B                        # noqa: E402

PROGRAM = os.path.join(BASE, "firmware/decoded/03_program.bin")
POSTBOOT = os.path.join(BASE, "firmware/decoded/05_postboot1.bin")
SNAP = os.path.join(BASE, "archive/snapshots/"
                    "2026-12-14_43a7ef68_menu_text_lut_dpad")
FROZEN_SHA = "43a7ef68547b9c82720224532277041c9891a279b77529394fff67e2848b7d4a"
REPORT = os.path.join(
    BASE, "research/preflight/menu_text_lut_menukey2_2026-12-14.json")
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

    ks_link = A.runtime_to_program_link(D.T.KEYSCAN_SITE)
    check("keyscan_orig", word(prog, 0x04000000, ks_link) == D.T.KEYSCAN_ORIG,
          hex(word(prog, 0x04000000, ks_link)))
    fn_link = A.runtime_to_postboot_common(D.T.FUNNEL_SITE)
    check("funnel_orig", word(post, 0x047F0000, fn_link) == D.T.FUNNEL_ORIG,
          hex(word(post, 0x047F0000, fn_link)))
    for name, site, orig in (("live", L.LIVE_HOOK, L.LIVE_ORIG_WORD),
                             ("still", L.STILL_HOOK, L.STILL_ORIG_WORD)):
        link = A.runtime_to_program_link(site)
        check(f"{name}_orig", word(prog, 0x04000000, link) == orig,
              hex(word(prog, 0x04000000, link)))
    ev_link = A.runtime_to_program_link(L.EVENT_HOOK)
    check("event_orig", word(prog, 0x04000000, ev_link) == L.EVENT_ORIG_WORD,
          hex(word(prog, 0x04000000, ev_link)))
    drop_link = A.runtime_to_program_link(D.DROP_SITE)
    check("drop_orig", word(prog, 0x04000000, drop_link) == D.DROP_ORIG_WORD,
          hex(word(prog, 0x04000000, drop_link)))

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

    frozen = open(os.path.join(SNAP, "G95LDR.BIN"), "rb").read()
    check("frozen_sha", hashlib.sha256(frozen).hexdigest() == FROZEN_SHA,
          hashlib.sha256(frozen).hexdigest())
    allowed = [(L.INST_OFF, L.INST_OFF + L.INST_MAX),
               (L.SYNC_OFF, L.SYNC_OFF + L.SYNC_MAX),
               (L.STUB_OFF, L.STUB_OFF + L.STUB_MAX),
               (0x14, 0x18)]
    diff = [i for i in range(len(blob)) if blob[i] != frozen[i]]
    outside = [i for i in diff if not any(a <= i < b for a, b in allowed)]
    check("only_registered_spans", not outside,
          [hex(i) for i in outside[:8]])
    check("no_trampoline", blob[0xF00:0xFC0] == b"\0" * 0xC0, "0xF00 zero")

    sim = subprocess.run([sys.executable,
                          os.path.join(BASE, "g95-tools",
                                       "g95_menu_text_lut_menukey2_sim.py")],
                         capture_output=True, text=True, timeout=180)
    out = sim.stdout + sim.stderr
    check("sim_pass", sim.returncode == 0 and
          "MENU KEY RIGHT-CLOSE SIM PASS" in out, out[-300:])
    check("sim_menu_toggle", "MENU: opens our menu" in out, out[-600:])
    check("sim_dead_keys", "Left/SET/AF-AE do nothing" in out,
          out[-600:])
    check("sim_close", "MENU again: closes, guard cleared" in out,
          out[-600:])
    check("sim_right", "Right: closes, guard cleared" in out, out[-600:])

    rep2 = {"date": "2026-12-14", "plugin": L.OUT, "sha256": sha,
            "size": len(blob), "checks": CHECKS, "pass": True,
            "design": "MENU toggles our menu; the stock menu captures the "
                      "d-pad (user observation 2026-12-14); left/right/SET/"
                      "AF-AE are inactive; leaving playback closes",
            "restored": "dispatcher 0x842DAF82 and ring filter 0x841511C8 "
                        "are back to their original words"}
    open(REPORT, "w", encoding="utf-8").write(json.dumps(rep2, indent=2))
    print(f"PREFLIGHT PASS: {len(CHECKS)} checks; report {REPORT}")


if __name__ == "__main__":
    main()
