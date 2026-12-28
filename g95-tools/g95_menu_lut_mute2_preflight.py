#!/usr/bin/env python3
"""Firmware-correspondence preflight for archive/experiments/menu_lut_mute2/G95LDR.BIN (G3.5)."""
from __future__ import annotations

import json
import os
import struct
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_addr as A                                              # noqa: E402
import g95_menu_lut_mute2_build as B                              # noqa: E402
import g95_menu_text_egl as EGL                                  # noqa: E402
import g95_menu_text_lut_build as L                               # noqa: E402

PROG = os.path.join(BASE, "firmware/decoded/03_program.bin")
PB1 = os.path.join(BASE, "firmware/decoded/05_postboot1.bin")
OUT_PF = os.path.join(BASE, "research/preflight/menu_lut_mute2_2026-12-14.json")


def count_callers(prog: bytes, target_link: int) -> list[str]:
    hits = []
    for off in range(0, len(prog) - 4, 2):
        h1, h2 = struct.unpack_from("<HH", prog, off)
        if (h1 >> 11) == 0x1E and (h2 >> 14) in (2, 3) and ((h2 >> 12) & 1) == 1:
            s = (h1 >> 10) & 1
            i10 = h1 & 0x3FF
            j1 = (h2 >> 13) & 1
            j2 = (h2 >> 11) & 1
            i11 = h2 & 0x7FF
            i1 = (~(j1 ^ s)) & 1
            i2 = (~(j2 ^ s)) & 1
            disp = (s << 24) | (i1 << 23) | (i2 << 22) | (i10 << 12) | (i11 << 1)
            if s:
                disp |= 0xFE000000
            if ((0x04000000 + off + 4 + disp) & 0xFFFFFFFF) == target_link:
                hits.append(hex(0x04000000 + off))
    return hits


def main() -> None:
    prog = open(PROG, "rb").read()
    pb1 = open(PB1, "rb").read()
    rep = json.loads(open(L.REPORT, "r", encoding="utf-8").read())

    checks = []

    def chk(name: str, ok: bool, detail: object) -> None:
        checks.append({"name": name, "pass": bool(ok), "detail": detail})
        assert ok, f"PREFLIGHT FAIL: {name}: {detail}"

    # 1. Upstream key-record builder call site (GX9 MUTEKEY=2 equivalent)
    callers = count_callers(prog, B.MUTE2_TARGET_LINK)
    chk("mute2_unique_caller", callers == [hex(B.MUTE2_LINK)], callers)
    orig_w = struct.unpack_from("<I", prog, B.MUTE2_LINK - 0x04000000)[0]
    chk("mute2_site_orig_word", orig_w == B.MUTE2_ORIG, hex(orig_w))
    lit_w = struct.unpack_from("<I", prog, 0x04270FB4 - 0x04000000)[0]
    chk("mute2_raw_literal", lit_w == 0x062582F4, hex(lit_w))
    add_w = struct.unpack_from("<I", prog, 0x04270C3A - 0x04000000)[0]
    chk("mute2_ks_add54", add_w == 0x0054F101, hex(add_w))
    cal_w = struct.unpack_from("<I", prog, B.MUTE2_TARGET_LINK - 0x04000000)[0]
    chk("mute2_callee_prologue", cal_w == 0x5FF0E92D, hex(cal_w))
    cmp_w = struct.unpack_from("<I", prog, 0x04270CA8 - 0x04000000)[0]
    chk("mute2_compare_bl", cmp_w == 0xFF06F7FE, hex(cmp_w))
    pub_w = struct.unpack_from("<I", prog, 0x04270CB2 - 0x04000000)[0]
    chk("mute2_publisher_bl", pub_w == 0xFEE2F7FE, hex(pub_w))
    chk("mute2_mask_nav_only", B.MUTE2_MASK == 0x0F, hex(B.MUTE2_MASK))

    # 2. Display swap funnel + EGL export table
    fb_w = struct.unpack_from("<I", pb1, 0x048DE420 - 0x047F0000)[0]
    chk("funnel_orig_word", fb_w == L.FUNNEL_ORIG, hex(fb_w))
    EGL.POSTBOOT1 = PB1
    egl_rt = EGL.runtime("eglWaitClient")
    chk("eglWaitClient_export_table",
        egl_rt == L.EGL_WAIT_CLIENT, hex(egl_rt))

    # 3. LUT live & still hooks + signature comparator
    live_w = struct.unpack_from("<I", prog, 0x041DC506 - 0x04000000)[0]
    chk("lut_live_orig_word", live_w == L.LIVE_ORIG_WORD, hex(live_w))
    still_w = struct.unpack_from("<I", prog, 0x041DC99E - 0x04000000)[0]
    chk("lut_still_orig_word", still_w == L.STILL_ORIG_WORD, hex(still_w))
    # 0x041DBA66 reads +0xB70
    sig_w = struct.unpack_from("<I", prog, 0x041DBA66 - 0x04000000)[0]
    chk("lut_sig_commit_word", sig_w != 0, hex(sig_w))

    # 4. Plugin window & determinism
    chk("plugin_within_window",
        L.PLUGIN_LOAD + rep["size"] <= 0x847F0000, rep["window"])

    os.makedirs(os.path.dirname(OUT_PF), exist_ok=True)
    out = {
        "date": "2026-12-14",
        "plugin": L.OUT,
        "sha256": rep["sha256"],
        "passed": len(checks),
        "total": len(checks),
        "checks": checks,
    }
    with open(OUT_PF, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)
    print(f"PREFLIGHT PASS: {len(checks)}/{len(checks)} -> {OUT_PF}")


if __name__ == "__main__":
    main()
