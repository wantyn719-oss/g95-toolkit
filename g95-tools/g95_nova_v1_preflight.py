#!/usr/bin/env python3
"""Firmware-correspondence preflight for artifacts/plugins/nova_v1/G95LDR.BIN (G3.5)."""
from __future__ import annotations

import json
import os
import struct
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_menu_text_egl as EGL                                  # noqa: E402
import g95_nova_v1_build as B                                     # noqa: E402

PROG = os.path.join(BASE, "firmware/decoded/03_program.bin")
PB1 = os.path.join(BASE, "firmware/decoded/05_postboot1.bin")
OUT_PF = os.path.join(BASE, "research/preflight/nova_v1_2026-12-14.json")


def main() -> None:
    prog = open(PROG, "rb").read()
    pb1 = open(PB1, "rb").read()
    rep = json.loads(open(B.REPORT, "r", encoding="utf-8").read())
    checks = []

    def chk(name: str, ok: bool, detail: object) -> None:
        checks.append({"name": name, "pass": bool(ok), "detail": detail})
        assert ok, f"PREFLIGHT FAIL: {name}: {detail}"

    chk("key_site_orig", struct.unpack_from("<I", prog, 0x04270C3E - 0x04000000)[0] == B.KEY_ORIG, hex(B.KEY_SITE))
    chk("key_callee_prologue", struct.unpack_from("<I", prog, 0x0426FCE4 - 0x04000000)[0] == 0x5FF0E92D, hex(B.KEY_TARGET))
    chk("funnel_orig", struct.unpack_from("<I", pb1, 0x048DE420 - 0x047F0000)[0] == B.FUNNEL_ORIG, hex(B.FUNNEL_SITE))
    EGL.POSTBOOT1 = PB1
    chk("eglWaitClient_export", EGL.runtime("eglWaitClient") == B.EGL_WAIT_CLIENT, hex(B.EGL_WAIT_CLIENT))
    chk("lut_live_orig", struct.unpack_from("<I", prog, 0x041DC506 - 0x04000000)[0] == B.LIVE_ORIG, hex(B.LIVE_HOOK))
    chk("lut_still_orig", struct.unpack_from("<I", prog, 0x041DC99E - 0x04000000)[0] == B.STILL_ORIG, hex(B.STILL_HOOK))
    chk("fs_open_exists", struct.unpack_from("<I", prog, 0x042E8268 - 0x04000000)[0] != 0, hex(B.FS_OPEN))
    chk("fs_read_exists", struct.unpack_from("<I", prog, 0x042E8490 - 0x04000000)[0] != 0, hex(B.FS_READ))
    chk("fs_write_exists", struct.unpack_from("<I", prog, 0x042E8552 - 0x04000000)[0] != 0, hex(B.FS_WRITE))
    chk("dcache_clean_exists", struct.unpack_from("<I", prog, 0x044CAFFC - 0x04000000)[0] != 0, hex(B.DCACHE_CLEAN))
    chk("ram_within_window", B.STOCK_BUF_VA + 2 * B.SECTION_BYTES <= 0x847F0000, rep["window"])
    chk("state_below_guard", B.STATE_VA + B.STATE_BYTES <= B.GUARD_VA, hex(B.STATE_VA + B.STATE_BYTES))

    os.makedirs(os.path.dirname(OUT_PF), exist_ok=True)
    with open(OUT_PF, "w", encoding="utf-8") as f:
        json.dump({"date": "2026-12-14", "plugin": B.OUT, "sha256": rep["sha256"],
                   "passed": len(checks), "total": len(checks), "checks": checks}, f, indent=2)
    print(f"PREFLIGHT PASS: {len(checks)}/{len(checks)} -> {OUT_PF}")


if __name__ == "__main__":
    main()
