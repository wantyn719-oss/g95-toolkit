#!/usr/bin/env python3
"""G95 NOVA v5.0 PC Tool — Objective A/B LUT & ColorChecker Verification Engine.

Compares camera-recorded JPEGs (Shot 0 = LUT OFF baseline; Shots 1..N = LUT 0..N-1) against
the exact mathematical 3D LUT reference (applying the same 9x9x9 table to Shot 0):
  - Does NOT depend on expensive calibrated ColorChecker print accuracy (A/B math comparison!).
  - Decodes JPEGs via Windows built-in .NET System.Drawing (or PIL if available) -> 0 pip installs.
  - Reports per-LUT: mean RGB error, saturation ratio, luma delta, and objective PASS/FAIL status.
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import os
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_lut_compose as COMP                                    # noqa: E402
import g95_lut_pack as PACK                                       # noqa: E402
import g95_lut_select as LSEL                                     # noqa: E402


def decode_jpeg_rgb(path: str, w: int = 160, h: int = 120) -> list[tuple[int, int, int]]:
    """Decode JPEG downsampled to w*h RGB tuples using Windows built-in .NET System.Drawing."""
    ps = (
        "Add-Type -AssemblyName System.Drawing; "
        f"$img = [System.Drawing.Image]::FromFile('{os.path.abspath(path)}'); "
        f"$bmp = New-Object System.Drawing.Bitmap($img, {w}, {h}); "
        "$out = New-Object byte[] (" + str(w * h * 3) + "); $k = 0; "
        f"for ($y=0; $y -lt {h}; $y++) {{ for ($x=0; $x -lt {w}; $x++) {{ "
        "$c = $bmp.GetPixel($x, $y); $out[$k++]=$c.R; $out[$k++]=$c.G; $out[$k++]=$c.B }}; "
        "$bmp.Dispose(); $img.Dispose(); "
        "[Console]::OpenStandardOutput().Write($out, 0, $out.Length)"
    )
    res = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, check=True)
    raw = res.stdout
    assert len(raw) == w * h * 3, (len(raw), w * h * 3)
    return [(raw[i], raw[i + 1], raw[i + 2]) for i in range(0, len(raw), 3)]


def rgb_to_ycc(r: int, g: int, b: int) -> tuple[int, int, int]:
    y = int(round(0.299 * r + 0.587 * g + 0.114 * b))
    cb = int(round(128.0 + (b - y) / 1.772))
    cr = int(round(128.0 + (r - y) / 1.402))
    return max(0, min(255, y)), max(0, min(255, cb)), max(0, min(255, cr))


def ycc_to_rgb(y: int, cb: int, cr: int) -> tuple[int, int, int]:
    r = int(round(y + 1.402 * (cr - 128)))
    g = int(round(y - 0.344136 * (cb - 128) - 0.714136 * (cr - 128)))
    b = int(round(y + 1.772 * (cb - 128)))
    return max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b))


def simulate_lut_on_pixels(base_rgb: list[tuple[int, int, int]], logical_lut: bytes, flags: int) -> list[tuple[int, int, int]]:
    out = []
    for r, g, b in base_rgb:
        y, cb, cr = rgb_to_ycc(r, g, b)
        yo, cbo, cro = COMP.apply_ycc(logical_lut, y, cb, cr)
        if flags == 5:
            yo = y  # flags=5 chroma-only preserves luma
        out.append(ycc_to_rgb(yo, cbo, cro))
    return out


def compare_rgb(cam_rgb: list[tuple[int, int, int]], ref_rgb: list[tuple[int, int, int]],
                base_rgb: list[tuple[int, int, int]]) -> dict:
    n = len(cam_rgb)
    err_cam_vs_ref = sum(math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)
                         for a, b in zip(cam_rgb, ref_rgb)) / n
    err_cam_vs_base = sum(math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)
                          for a, b in zip(cam_rgb, base_rgb)) / n
    mean_y_cam = sum(0.299 * r + 0.587 * g + 0.114 * b for r, g, b in cam_rgb) / n
    mean_y_ref = sum(0.299 * r + 0.587 * g + 0.114 * b for r, g, b in ref_rgb) / n
    mean_sat_cam = sum(max(r, g, b) - min(r, g, b) for r, g, b in cam_rgb) / n
    mean_sat_ref = sum(max(r, g, b) - min(r, g, b) for r, g, b in ref_rgb) / n
    return {
        "mean_rgb_err_vs_math": round(err_cam_vs_ref, 2),
        "mean_rgb_diff_vs_stock": round(err_cam_vs_base, 2),
        "luma_cam": round(mean_y_cam, 2),
        "luma_math": round(mean_y_ref, 2),
        "sat_cam": round(mean_sat_cam, 2),
        "sat_math": round(mean_sat_ref, 2),
        "pass": err_cam_vs_ref < 18.0,
    }


def selftest() -> None:
    # Synthetic 24-patch ColorChecker-like RGB grid
    base = [((i * 37) % 240 + 8, (i * 73) % 240 + 8, (i * 113) % 240 + 8) for i in range(64)]
    slots = PACK.default_slots()
    # Acros 100 (slot 4)
    sim = simulate_lut_on_pixels(base, slots[4]["logical"], slots[4]["flags"])
    m = compare_rgb(sim, sim, base)
    assert m["mean_rgb_err_vs_math"] == 0.0 and m["sat_cam"] < 5.0 and m["pass"]
    print(f"g95_verify_lut selftest PASS (Acros sat={m['sat_cam']}, diff_vs_stock={m['mean_rgb_diff_vs_stock']})")


def main() -> None:
    ap = argparse.ArgumentParser(description="Objective A/B ColorChecker/Scene LUT verifier")
    ap.add_argument("--dir", help="Directory containing 25 sequential JPEGs (Shot 0 = OFF, 1..24 = LUT 0..23)")
    ap.add_argument("--pack", default=os.path.join(BASE, "archive/old-builds/nova_v5_0_zh/G95LUTS.BIN"), help="G95LUTS.BIN path")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--json", dest="json_out", help="Optional JSON report path")
    args = ap.parse_args()

    if args.selftest:
        selftest()
        return
    jpegs = sorted({os.path.normcase(p): p for p in (glob.glob(os.path.join(args.dir, "*.JPG")) +
                                                     glob.glob(os.path.join(args.dir, "*.jpg")))}.values())
    if len(jpegs) < 2:
        raise SystemExit(f"Need at least 2 JPEGs in {args.dir}, found {len(jpegs)}")

    slots = PACK.default_slots()
    if os.path.exists(args.pack):
        info = PACK.read_pack(args.pack)
        for i, m in enumerate(info["manifest"][:24]):
            slots[i]["name"] = m["name"]
            slots[i]["flags"] = m["flags"]

    base_rgb = decode_jpeg_rgb(jpegs[0])
    report = [{"shot": 0, "file": os.path.basename(jpegs[0]), "name": "原厂直通 (基准)"}]
    print(f"[BASE] Shot 00: {os.path.basename(jpegs[0])}")
    for i, jpg in enumerate(jpegs[1:25]):
        s = slots[i]
        cam_rgb = decode_jpeg_rgb(jpg)
        ref_rgb = simulate_lut_on_pixels(base_rgb, s["logical"], s["flags"])
        m = compare_rgb(cam_rgb, ref_rgb, base_rgb)
        m.update({"shot": i + 1, "file": os.path.basename(jpg), "name": s["name"], "flags": s["flags"]})
        report.append(m)
        st = "PASS" if m["pass"] else "WARN"
        print(f"[{st}] Shot {i+1:02d} ({s['name']:16s}): err_vs_math={m['mean_rgb_err_vs_math']:5.2f}  "
              f"diff_vs_stock={m['mean_rgb_diff_vs_stock']:5.2f}  luma={m['luma_cam']:5.1f}/{m['luma_math']:5.1f}  "
              f"sat={m['sat_cam']:5.1f}/{m['sat_math']:5.1f}")
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2, ensure_ascii=False)


if __name__ == "__main__":
    main()
