#!/usr/bin/env python3
"""Objective A/B comparison for two G95 JPEGs (stock vs LUT).

Usage:
  python g95-tools/g95_ab_compare.py --stock S.JPG --lut V.JPG

Outputs (default archive/analysis_tmp/ab_compare/):
  ab_report.json     metrics and deltas
  side_by_side.jpg   stock | LUT, same scale
  diff_heatmap.png   amplified absolute difference

The two frames must be the same scene/framing/exposure; the script warns if
the dimensions differ. Metrics are global (mean saturation, colorfulness,
luma spread, per-pixel difference); a side-by-side is produced because a
small global shift can still be obvious locally.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np
from PIL import Image, ImageOps

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_OUT = os.path.join(BASE, "archive/analysis_tmp/ab_compare")
MAX_SIDE = 1600


def load(path: str) -> Image.Image:
    im = Image.open(path)
    im = ImageOps.exif_transpose(im).convert("RGB")
    return im


def metrics(rgb: np.ndarray) -> dict:
    a = rgb.astype(np.float32)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    mx = a.max(axis=2)
    mn = a.min(axis=2)
    sat = np.where(mx > 0, (mx - mn) / mx, 0.0)
    luma = 0.299 * r + 0.587 * g + 0.114 * b
    rg = r - g
    yb = 0.5 * (r + g) - b
    colorfulness = (np.sqrt(rg.std() ** 2 + yb.std() ** 2)
                    + 0.3 * np.sqrt(rg.mean() ** 2 + yb.mean() ** 2))
    hist, _ = np.histogram(sat, bins=32, range=(0.0, 1.0))
    hist = hist.astype(np.float64) / max(1, hist.sum())
    return {
        "mean_rgb": [round(float(x), 3) for x in (r.mean(), g.mean(), b.mean())],
        "mean_saturation": round(float(sat.mean()), 6),
        "luma_mean": round(float(luma.mean()), 3),
        "luma_std": round(float(luma.std()), 3),
        "colorfulness": round(float(colorfulness), 3),
        "sat_hist": [round(float(x), 6) for x in hist],
    }


def mean_abs_diff(a: np.ndarray, b: np.ndarray) -> dict:
    d = np.abs(a.astype(np.float32) - b.astype(np.float32))
    return {
        "mean_rgb": [round(float(x), 3) for x in d.reshape(-1, 3).mean(axis=0)],
        "overall": round(float(d.mean()), 3),
        "rms": round(float(np.sqrt((d ** 2).mean())), 3),
        "pixels_over_8": round(float((d.max(axis=2) > 8).mean()), 6),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stock", required=True, help="JPEG taken before the loader hook")
    ap.add_argument("--lut", required=True, help="JPEG taken after the LUT hook is installed")
    ap.add_argument("--outdir", default=DEFAULT_OUT)
    args = ap.parse_args()

    stock_im, lut_im = load(args.stock), load(args.lut)
    if stock_im.size != lut_im.size:
        print(f"WARNING: sizes differ {stock_im.size} vs {lut_im.size}; "
              f"resizing LUT to stock size. Same-scene shots should match.")
        lut_im = lut_im.resize(stock_im.size, Image.Resampling.LANCZOS)

    w, h = stock_im.size
    scale = min(1.0, MAX_SIDE / max(w, h))
    if scale < 1.0:
        size = (max(1, int(w * scale)), max(1, int(h * scale)))
        stock_s = stock_im.resize(size, Image.Resampling.LANCZOS)
        lut_s = lut_im.resize(size, Image.Resampling.LANCZOS)
    else:
        stock_s, lut_s = stock_im, lut_im

    a = np.asarray(stock_s)
    b = np.asarray(lut_s)
    ms, ml = metrics(a), metrics(b)
    delta = {
        "mean_saturation": round(ml["mean_saturation"] - ms["mean_saturation"], 6),
        "colorfulness": round(ml["colorfulness"] - ms["colorfulness"], 3),
        "luma_mean": round(ml["luma_mean"] - ms["luma_mean"], 3),
        "luma_std": round(ml["luma_std"] - ms["luma_std"], 3),
        "sat_hist_l1": round(float(np.abs(np.array(ml["sat_hist"])
                                          - np.array(ms["sat_hist"])).sum()), 6),
    }
    mad = mean_abs_diff(a, b)

    # verdict is deliberately conservative: global metrics can miss local looks
    changed = (abs(delta["mean_saturation"]) >= 0.005
               or abs(delta["colorfulness"]) >= 1.0
               or mad["overall"] >= 2.0)
    verdict = ("MEASURABLE DIFFERENCE (LUT affects the JPEG)"
               if changed else
               "NO CLEAR GLOBAL DIFFERENCE (check side-by-side / local crop)")

    os.makedirs(args.outdir, exist_ok=True)
    report = {
        "stock": os.path.abspath(args.stock),
        "lut": os.path.abspath(args.lut),
        "analyzed_size": [stock_s.width, stock_s.height],
        "stock_metrics": ms,
        "lut_metrics": ml,
        "delta": delta,
        "pixel_diff": mad,
        "verdict": verdict,
    }
    rp = os.path.join(args.outdir, "ab_report.json")
    open(rp, "w", encoding="utf-8").write(json.dumps(report, indent=2))

    side = Image.new("RGB", (stock_s.width * 2 + 8, stock_s.height), (0, 0, 0))
    side.paste(stock_s, (0, 0))
    side.paste(lut_s, (stock_s.width + 8, 0))
    sp = os.path.join(args.outdir, "side_by_side.jpg")
    side.save(sp, quality=92)

    diff = np.abs(a.astype(np.int16) - b.astype(np.int16)).max(axis=2)
    diff = np.clip(diff * 4, 0, 255).astype(np.uint8)
    dp = os.path.join(args.outdir, "diff_heatmap.png")
    Image.fromarray(diff, mode="L").save(dp)

    print(json.dumps(report, indent=2))
    print("wrote", rp)
    print("wrote", sp)
    print("wrote", dp)


if __name__ == "__main__":
    main()
