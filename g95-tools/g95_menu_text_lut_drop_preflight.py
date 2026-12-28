#!/usr/bin/env python3
"""Firmware-correspondence preflight for the key-consumption build (rule 10).

Re-checks everything from the real firmware:
  * the key-event consumer prologue 0x042D114E and its packing code
  * the call site 0x042D11C8 word 0xFACBF061 -> bl 0x04332762 and the
    continuation 0x042D11CC
  * the ring writer prologue at 0x04332762
  * the key-scan, funnel and LUT site words (unchanged from the verified base)
  * eglWaitClient resolved from the EGL export table by name
  * the image differs from the hardware-run d-pad build 43a7ef68 only in
    installer / sync / key stub / the new trampoline
  * the trampoline calls the writer once and never touches ks
  * the sim passes with the expected drop/navigation behaviour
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
import g95_menu_text_lut_drop_build as B                          # noqa: E402

PROGRAM = os.path.join(BASE, "firmware/decoded/03_program.bin")
POSTBOOT = os.path.join(BASE, "firmware/decoded/05_postboot1.bin")
SNAP = os.path.join(BASE, "archive/snapshots/"
                    "2026-12-14_43a7ef68_menu_text_lut_dpad")
FROZEN_SHA = "43a7ef68547b9c82720224532277041c9891a279b77529394fff67e2848b7d4a"
REPORT = os.path.join(BASE,
                      "research/preflight/menu_text_lut_drop_2026-12-14.json")
MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
CHECKS = []
L = B.L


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

    # 1. key-event consumer and its call site
    check("consumer_prologue",
          word(prog, 0x04000000, 0x042D114E) == 0x41F0E92D,
          hex(word(prog, 0x04000000, 0x042D114E)))
    site_link = A.runtime_to_program_link(B.DROP_SITE)
    check("drop_site_word", word(prog, 0x04000000, site_link) ==
          B.DROP_ORIG_WORD, hex(word(prog, 0x04000000, site_link)))
    off = site_link - 0x04000000
    dis = list(MD.disasm(prog[off - 0x18:off + 4], site_link - 0x18))
    tail = [(i.mnemonic + " " + i.op_str) for i in dis]
    check("packing_present",
          any(x.startswith("orr") and "r2, r0, r1, lsl #16" in x
              for x in tail)
          and any(x.startswith("orr") and "r1, r0, r1, lsl #16" in x
                  for x in tail)
          and any(x == "movw r0, #0x100" for x in tail), tail[-6:])
    last = list(MD.disasm(prog[off:off + 8], site_link))
    check("site_is_bl_writer",
          len(last) >= 1 and last[0].mnemonic == "bl"
          and "0x4332762" in last[0].op_str, tail[-1])
    nxt = list(MD.disasm(prog[off + 4:off + 8], site_link + 4))[0]
    check("continuation", "sp, #0x44" in nxt.op_str,
          nxt.mnemonic + " " + nxt.op_str)
    check("writer_prologue",
          word(prog, 0x04000000, 0x04332762) == 0x4C61B5F0,
          hex(word(prog, 0x04000000, 0x04332762)))

    # 2. unchanged hook sites in the real firmware
    ks_link = A.runtime_to_program_link(B.T.KEYSCAN_SITE)
    check("keyscan_orig", word(prog, 0x04000000, ks_link) == B.T.KEYSCAN_ORIG,
          hex(word(prog, 0x04000000, ks_link)))
    fn_link = A.runtime_to_postboot_common(B.T.FUNNEL_SITE)
    check("funnel_orig", word(post, 0x047F0000, fn_link) == B.T.FUNNEL_ORIG,
          hex(word(post, 0x047F0000, fn_link)))
    for name, site, orig in (("live", L.LIVE_HOOK, L.LIVE_ORIG_WORD),
                             ("still", L.STILL_HOOK, L.STILL_ORIG_WORD)):
        link = A.runtime_to_program_link(site)
        got = word(prog, 0x04000000, link)
        check(f"{name}_orig", got == orig, hex(got))

    # 3. eglWaitClient by name from the export table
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
    check("plugin_calls_it", L.EGL_WAIT_CLIENT == 0x8490F872,
          hex(L.EGL_WAIT_CLIENT))

    # 4. only the documented spans differ from the hardware-run d-pad image
    frozen = open(os.path.join(SNAP, "G95LDR.BIN"), "rb").read()
    check("frozen_sha", hashlib.sha256(frozen).hexdigest() == FROZEN_SHA,
          hashlib.sha256(frozen).hexdigest())
    allowed = [(L.INST_OFF, L.INST_OFF + L.INST_MAX),
               (L.SYNC_OFF, L.SYNC_OFF + L.SYNC_MAX),
               (L.STUB_OFF, L.STUB_OFF + L.STUB_MAX),
               (B.DROP_TRAMP_OFF, B.DROP_TRAMP_OFF + B.DROP_TRAMP_MAX),
               (0x14, 0x18)]                       # header CRC
    diff = [i for i in range(len(blob)) if blob[i] != frozen[i]]
    outside = [i for i in diff
               if not any(a <= i < b for a, b in allowed)]
    check("only_documented_spans", not outside,
          {"diff": len(diff), "outside": [hex(i) for i in outside[:8]]})

    # 5. trampoline shape + no ks reference
    tramp = blob[B.DROP_TRAMP_OFF:B.DROP_TRAMP_OFF + B.DROP_TRAMP_MAX]
    tt = [(i.mnemonic + " " + i.op_str) for i in MD.disasm(
        tramp, B.DROP_TRAMP_VA)]
    calls = [x for x in tt if x.startswith("bl ")]
    check("tramp_one_call", len(calls) == 1 and
          f"{B.DROP_WRITER:#x}" in calls[0], calls)
    check("tramp_no_ks", struct.pack("<I", B.T.KEY_STATE) not in tramp,
          "no 0x06258348 literal")
    check("tramp_mask", any(x.startswith("bic") and "r1, r1, r5" in x
                            for x in tt), tt)

    # 6. sim
    sim = subprocess.run([sys.executable,
                          os.path.join(BASE, "g95-tools",
                                       "g95_menu_text_lut_drop_sim.py")],
                         capture_output=True, text=True, timeout=180)
    out = sim.stdout + sim.stderr
    check("sim_pass", sim.returncode == 0 and
          "MENU TEXT LUT DROP SIM PASS" in out, out[-300:])
    check("sim_drop", "menu open -> left/right/up/down/SET hidden" in out,
          out[-600:])
    check("sim_latch", "one-shot latch hides the closing press" in out,
          out[-600:])
    check("sim_nav", "SET closes -> latch=1; release scan -> latch=0" in out,
          out[-600:])

    rep2 = {"date": "2026-12-14", "plugin": L.OUT, "sha256": sha,
            "size": len(blob), "checks": CHECKS, "pass": True,
            "notes": "rule 10: consumer/site/writer verified from the real "
                     "firmware; only installer, sync, key stub, trampoline "
                     "and header CRC differ from the hardware-run 43a7ef68"}
    open(REPORT, "w", encoding="utf-8").write(json.dumps(rep2, indent=2))
    print(f"PREFLIGHT PASS: {len(CHECKS)} checks; report {REPORT}")


if __name__ == "__main__":
    main()
