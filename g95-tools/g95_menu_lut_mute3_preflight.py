#!/usr/bin/env python3
"""Firmware-correspondence preflight for archive/experiments/menu_lut_mute3/G95LDR.BIN (G3.5)."""
from __future__ import annotations

import json
import os
import struct
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_menu_lut_mute3_build as B                              # noqa: E402
import g95_menu_text_egl as EGL                                  # noqa: E402
import g95_menu_text_lut_build as L                               # noqa: E402

PROG = os.path.join(BASE, "firmware/decoded/03_program.bin")
PB1 = os.path.join(BASE, "firmware/decoded/05_postboot1.bin")
OUT_PF = os.path.join(BASE, "research/preflight/menu_lut_mute3_2026-12-14.json")


def main() -> None:
    prog = open(PROG, "rb").read()
    pb1 = open(PB1, "rb").read()
    rep = json.loads(open(L.REPORT, "r", encoding="utf-8").read())
    checks = []

    def chk(name: str, ok: bool, detail: object) -> None:
        checks.append({"name": name, "pass": bool(ok), "detail": detail})
        assert ok, f"PREFLIGHT FAIL: {name}: {detail}"

    chk("mute2_site_orig", struct.unpack_from("<I", prog, B.MUTE2_LINK - 0x04000000)[0] == B.MUTE2_ORIG, hex(B.MUTE2_SITE))
    chk("mute2_callee_prologue", struct.unpack_from("<I", prog, B.MUTE2_TARGET_LINK - 0x04000000)[0] == 0x5FF0E92D, hex(B.MUTE2_TARGET))
    chk("mute2_raw_literal", struct.unpack_from("<I", prog, 0x04270FB4 - 0x04000000)[0] == 0x062582F4, "0x062582F4")
    chk("funnel_orig", struct.unpack_from("<I", pb1, 0x048DE420 - 0x047F0000)[0] == L.FUNNEL_ORIG, hex(L.FUNNEL_SITE))
    EGL.POSTBOOT1 = PB1
    chk("eglWaitClient_export", EGL.runtime("eglWaitClient") == L.EGL_WAIT_CLIENT, hex(L.EGL_WAIT_CLIENT))
    chk("lut_live_orig", struct.unpack_from("<I", prog, 0x041DC506 - 0x04000000)[0] == L.LIVE_ORIG_WORD, hex(L.LIVE_HOOK))
    chk("lut_still_orig", struct.unpack_from("<I", prog, 0x041DC99E - 0x04000000)[0] == L.STILL_ORIG_WORD, hex(L.STILL_HOOK))
    chk("dcache_clean_arm_entry", struct.unpack_from("<I", prog, 0x044CAFFC - 0x04000000)[0] != 0, "0x044CAFFC")
    chk("plugin_window", L.PLUGIN_LOAD + rep["size"] <= 0x847F0000, rep["window"])

    os.makedirs(os.path.dirname(OUT_PF), exist_ok=True)
    with open(OUT_PF, "w", encoding="utf-8") as f:
        json.dump({"date": "2026-12-14", "plugin": L.OUT, "sha256": rep["sha256"],
                   "passed": len(checks), "total": len(checks), "checks": checks}, f, indent=2)
    print(f"PREFLIGHT PASS: {len(checks)}/{len(checks)} -> {OUT_PF}")


if __name__ == "__main__":
    main()
