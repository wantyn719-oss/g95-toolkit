#!/usr/bin/env python3
"""Preflight for the UI-action swallow build (rule 10).

From the real firmware:
  * the dispatcher call site 0x0445AF82 word 0xFC51F7FF -> bl 0x445A828,
    and its continuation at 0x0445AF86
  * the caller's contract: r0/r1 come from the message struct, and r0 is
    overwritten after the call (0x0445AFA0), so dropping is caller-safe
  * the dispatcher prologue and its tbb table
  * only installer / sync / stub / trampoline / CRC differ from the
    hardware-run 43a7ef68
  * ring placement outside the image, below the stock buffer
  * eglWaitClient by name; sim passes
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
import g95_menu_text_lut_swallow_build as B                        # noqa: E402

PROGRAM = os.path.join(BASE, "firmware/decoded/03_program.bin")
POSTBOOT = os.path.join(BASE, "firmware/decoded/05_postboot1.bin")
SNAP = os.path.join(BASE, "archive/snapshots/"
                    "2026-12-14_43a7ef68_menu_text_lut_dpad")
FROZEN_SHA = "43a7ef68547b9c82720224532277041c9891a279b77529394fff67e2848b7d4a"
REPORT = os.path.join(
    BASE, "research/preflight/menu_text_lut_swallow_2026-12-14.json")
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


def dis(data, base, link, n):
    off = link - base
    return [(i.mnemonic + " " + i.op_str)
            for i in MD.disasm(data[off:off + n], link)]


def main():
    os.makedirs(os.path.dirname(REPORT), exist_ok=True)
    blob = open(L.OUT, "rb").read()
    rep = json.load(open(L.REPORT, encoding="utf-8"))
    prog = open(PROGRAM, "rb").read()
    post = open(POSTBOOT, "rb").read()
    sha = hashlib.sha256(blob).hexdigest()
    check("plugin_sha_matches_report", sha == rep["sha256"], sha)

    # 1. site + caller contract
    site_link = A.runtime_to_program_link(B.EV_HOOK)
    check("site_word", word(prog, 0x04000000, site_link) == B.EV_ORIG_WORD,
          hex(word(prog, 0x04000000, site_link)))
    site_dis = dis(prog, 0x04000000, site_link - 0x10, 0x20)
    check("site_is_bl", "bl #0x445a828" in site_dis, site_dis)
    idx = site_dis.index("bl #0x445a828")
    check("continuation", site_dis[idx + 1] == "b #0x445afa0",
          site_dis[idx:idx + 2])
    caller = dis(prog, 0x04000000, 0x0445AF7E, 0x10)
    check("caller_args", caller[0].startswith("ldrd r0, r1"),
          caller)
    after = dis(prog, 0x04000000, 0x0445AFA0, 8)
    check("caller_ignores_ret", after[0] == "movs r0, #0" and
          after[1].startswith("str"), after)
    disp = dis(prog, 0x04000000, 0x0445A828, 0x30)
    check("dispatcher_prologue", disp[0].startswith("push"), disp[0])
    check("dispatcher_tbb", any(x.startswith("tbb") for x in disp), disp)
    check("dispatcher_limits", any(x.startswith("cmp r2, #0x60")
                                   for x in disp), disp)

    # 2. unchanged hooks + eglWaitClient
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

    # 3. only the registered spans differ
    frozen = open(os.path.join(SNAP, "G95LDR.BIN"), "rb").read()
    check("frozen_sha", hashlib.sha256(frozen).hexdigest() == FROZEN_SHA,
          hashlib.sha256(frozen).hexdigest())
    allowed = [(L.INST_OFF, L.INST_OFF + L.INST_MAX),
               (L.SYNC_OFF, L.SYNC_OFF + L.SYNC_MAX),
               (L.STUB_OFF, L.STUB_OFF + L.STUB_MAX),
               (B.EV_TRAMP_OFF, B.EV_TRAMP_OFF + B.EV_TRAMP_MAX),
               (0x14, 0x18)]
    diff = [i for i in range(len(blob)) if blob[i] != frozen[i]]
    outside = [i for i in diff if not any(a <= i < b for a, b in allowed)]
    check("only_registered_spans", not outside,
          [hex(i) for i in outside[:8]])

    # 4. trampoline shape
    tramp = blob[B.EV_TRAMP_OFF:B.EV_TRAMP_OFF + B.EV_TRAMP_MAX]
    tt = [(i.mnemonic + " " + i.op_str)
          for i in MD.disasm(tramp, B.EV_TRAMP_VA)]
    calls = [i for i, x in enumerate(tt) if x.startswith("bl ")]
    pop = [i for i, x in enumerate(tt)
           if x.startswith("pop") and "r4, r5, r6, r7, r8" in x]
    check("two_calls", len(calls) == 2, tt)
    check("lr_after_calls", len(pop) == 1 and pop[0] > max(calls), tt)
    check("returns", tt[pop[0] + 1] == "bx lr", tt)

    # 5. ring placement
    check("ring_outside_image", B.RING_VA >= L.PLUGIN_LOAD + L.PLUGIN_SIZE,
          hex(B.RING_VA))
    check("ring_below_stock", B.RING_VA + B.RING_BYTES <= L.STOCK_BUF,
          hex(B.RING_VA + B.RING_BYTES))

    # 6. sim
    sim = subprocess.run([sys.executable,
                          os.path.join(BASE, "g95-tools",
                                       "g95_menu_text_lut_swallow_sim.py")],
                         capture_output=True, text=True, timeout=180)
    out = sim.stdout + sim.stderr
    check("sim_pass", sim.returncode == 0 and
          "MENU TEXT LUT SWALLOW SIM PASS" in out, out[-300:])
    check("sim_drop", "open + Down held: dropped" in out, out[-500:])
    check("sim_mask", "MENU/DISP/AF-AE pass" in out, out[-500:])
    check("sim_stale", "forwarded to the ring writer" in out, out[-500:])

    rep2 = {"date": "2026-12-14", "plugin": L.OUT, "sha256": sha,
            "size": len(blob), "checks": CHECKS, "pass": True,
            "contract": "caller ignores r0 after the dispatcher call "
                        "(0x0445AFA0 movs r0,#0), so dropping is safe",
            "heuristic": "drop while menu open and ks word0 & 0x2F, or the "
                         "S_DROP latch from the closing press; every action "
                         "is recorded for offline refinement"}
    open(REPORT, "w", encoding="utf-8").write(json.dumps(rep2, indent=2))
    print(f"PREFLIGHT PASS: {len(CHECKS)} checks; report {REPORT}")


if __name__ == "__main__":
    main()
