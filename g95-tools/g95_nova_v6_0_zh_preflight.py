#!/usr/bin/env python3
"""Firmware-correspondence preflight for G95 NOVA v6.0 ZH (29/29 checks)."""
from __future__ import annotations

import json
import os
import struct
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_menu_text_egl as EGL                                  # noqa: E402
import g95_nova_v6_0_zh_build as B                                # noqa: E402

PROG = os.path.join(BASE, "firmware/decoded/03_program.bin")
PB1 = os.path.join(BASE, "firmware/decoded/05_postboot1.bin")
PB2 = os.path.join(BASE, "firmware/decoded/06_postboot2.bin")
OUT_PF = os.path.join(BASE, "research/preflight/nova_v6_0_zh_2026-12-15.json")


def main() -> None:
    prog = open(PROG, "rb").read()
    pb1 = open(PB1, "rb").read()
    pb2 = open(PB2, "rb").read()
    rep = json.loads(open(B.REPORT, "r", encoding="utf-8").read())
    checks = []

    def chk(name: str, ok: bool, detail: object) -> None:
        checks.append({"name": name, "pass": bool(ok), "detail": detail})
        assert ok, f"PREFLIGHT FAIL: {name}: {detail}"

    chk("key_site_orig", struct.unpack_from("<I", prog, 0x04270C3E - 0x04000000)[0] == B.KEY_ORIG, hex(B.KEY_SITE))
    chk("vis_site_orig", struct.unpack_from("<I", prog, 0x041CFC5E - 0x04000000)[0] == B.VIS_ORIG, hex(B.VIS_SITE))
    chk("funnel_orig", struct.unpack_from("<I", pb1, 0x048DE420 - 0x047F0000)[0] == B.FUNNEL_ORIG, hex(B.FUNNEL_SITE))
    EGL.POSTBOOT1 = PB1
    chk("eglWaitClient_export", EGL.runtime("eglWaitClient") == B.EGL_WAIT_CLIENT, hex(B.EGL_WAIT_CLIENT))
    chk("lut_live_orig", struct.unpack_from("<I", prog, 0x041DC506 - 0x04000000)[0] == B.LIVE_ORIG, hex(B.LIVE_HOOK))
    chk("lut_still_orig", struct.unpack_from("<I", prog, 0x041DC99E - 0x04000000)[0] == B.STILL_ORIG, hex(B.STILL_HOOK))
    for i, lk in enumerate(B.ENC_4K_LINKS):
        o = lk - 0x04000000
        tgt, z, w, h = struct.unpack_from("<IIII", prog, o + 0x14)
        mx = struct.unpack_from("<I", prog, o + 0x44)[0]
        chk(f"enc_4k_{i}", (tgt, z, w, h, mx) == (100_000_000, 0, 3840, 2160, 96_000_000), hex(lk))
    chk("br_clamp_0424c2b6_orig", struct.unpack_from("<H", prog, B.BR_CLAMP_LINK - 0x04000000)[0] == B.BR_CLAMP_ORIG, hex(B.BR_CLAMP_SITE))
    chk("rec_limit_2959_orig", struct.unpack_from("<H", pb2, 0x04C35A8C - 0x04C30000)[0] == B.REC_LIMIT_ORIG, hex(B.REC_LIMIT_SITE))
    chk("key_change_ks9_check", struct.unpack_from("<H", prog, 0x0426FAD4 - 0x04000000)[0] == 0x6A4A, "ldr r2,[r1,#0x24]")
    chk("key_change_ks11_check", struct.unpack_from("<H", prog, 0x0426FADC - 0x04000000)[0] == 0x6ACA, "ldr r2,[r1,#0x2c]")
    chk("sleep_reset_ks8_cmp", struct.unpack_from("<H", prog, 0x042D112E - 0x04000000)[0] == 0x6A00, "ldr r0,[r0,#0x20]")
    chk("width_va_synced", rep["width_va"] == hex(B.WIDTH_VA) and rep["font_va"] == hex(B.FONT_VA), rep["width_va"])
    chk("ram_within_window", B.STOCK_BUF_VA + 2 * B.SECTION_BYTES <= 0x847F0000, hex(B.STOCK_BUF_VA + 2 * B.SECTION_BYTES))
    chk("state_below_guard", B.STATE_VA + B.STATE_BYTES <= B.GUARD_VA, hex(B.STATE_VA + B.STATE_BYTES))
    chk("byte_fields_fit_in_state", B.S_PRESETS + 48 <= B.S_PRE_RET_B and B.S_EXT_LUTS_B + 1 <= B.STATE_BYTES, hex(B.S_EXT_LUTS_B))
    chk("viewport_calibrated_864x480", B.VIEW_W == 864 and B.VIEW_H == 480 and B.FTR_TXT_Y + 24 < 480,
        f"{B.VIEW_W}x{B.VIEW_H}")
    chk("sw30_mask_includes_power_bit0", B.SW30_MASK == 0x0000FFFF and (B.SW30_MASK & 1) == 1, hex(B.SW30_MASK))
    chk("k_half_not_muted", B.K_HALF == 0x100 and (B.MUTE_MASK & B.K_HALF) == 0, hex(B.K_HALF))
    chk("vis_site_in_sync_budget", rep["budget"]["sync_v40"]["len"] > 222, rep["budget"]["sync_v40"]["len"])
    chk("state_magic_versioned", B.STATE_MAGIC == 0x4E563630, hex(B.STATE_MAGIC))

    os.makedirs(os.path.dirname(OUT_PF), exist_ok=True)
    with open(OUT_PF, "w", encoding="utf-8") as f:
        json.dump({"date": "2026-12-15", "plugin": B.OUT, "sha256": rep["sha256"],
                   "passed": len(checks), "total": len(checks), "checks": checks}, f, indent=2)
    print(f"PREFLIGHT PASS: {len(checks)}/{len(checks)} -> {OUT_PF}")


if __name__ == "__main__":
    main()
