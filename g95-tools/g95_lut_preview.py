#!/usr/bin/env python3
"""Offline preview: apply NOVALUTS film tables to a camera JPEG.

This is for choosing a look without one camera boot per film. It converts the
JPEG to full-range BT.601 YCbCr, samples the 9x9x9 logical NOVA table with
trilinear interpolation (Y, Cb, Cr axes; stored tuple is Y, Cr, Cb), converts
back to RGB and builds a labelled contact sheet.

It is an approximation: the camera's image-engine LUT stage sees its own
YCbCr and may differ slightly. The hardware-confirmed selector remains the
ground truth; use this to shortlist, then confirm one film on the camera.
"""
from __future__ import annotations

import argparse
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_lut_select as S                                        # noqa: E402

OUT_DIR = os.path.join(BASE, "archive/analysis_tmp/lut_preview")
TILE_W, TILE_H = 700, 525
FONT = None
for f in (r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\segoeui.ttf"):
    if os.path.exists(f):
        FONT = f
        break


def rgb_to_ycbcr(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    a = rgb.astype(np.float32)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    y = 0.299 * r + 0.587 * g + 0.114 * b
    cb = 128.0 - 0.168736 * r - 0.331264 * g + 0.5 * b
    cr = 128.0 + 0.5 * r - 0.418688 * g - 0.081312 * b
    return y, cb, cr


def ycbcr_to_rgb(y, cb, cr) -> np.ndarray:
    r = y + 1.402 * (cr - 128.0)
    g = y - 0.344136 * (cb - 128.0) - 0.714136 * (cr - 128.0)
    b = y + 1.772 * (cb - 128.0)
    return np.clip(np.stack([r, g, b], axis=-1), 0, 255).astype(np.uint8)


def axes(table: bytes) -> np.ndarray:
    """(iy=Y, icb=Cb, icr=Cr, value=(Y,Cr,Cb)), 6-bit outputs.

    NOVA's lut3d_pack masks every component with 0x3f; the logical records can
    contain 8-bit values, so the preview must use the same low six bits.
    """
    a = np.frombuffer(table, dtype=np.uint8).reshape(9, 9, 9, 3)
    return a & 0x3F


def sample(lut: np.ndarray, y6, cb6, cr6) -> np.ndarray:
    yp, cbp, crp = y6 / 8.0, cb6 / 8.0, cr6 / 8.0
    y0 = np.clip(np.floor(yp).astype(np.int32), 0, 7)
    cb0 = np.clip(np.floor(cbp).astype(np.int32), 0, 7)
    cr0 = np.clip(np.floor(crp).astype(np.int32), 0, 7)
    y1, cb1, cr1 = y0 + 1, cb0 + 1, cr0 + 1
    fy, fb, fr = (yp - y0)[..., None], (cbp - cb0)[..., None], (crp - cr0)[..., None]
    out = np.zeros(y6.shape + (3,), dtype=np.float32)
    for yi, wy in ((y0, 1 - fy), (y1, fy)):
        for cbi, wb in ((cb0, 1 - fb), (cb1, fb)):
            for cri, wr in ((cr0, 1 - fr), (cr1, fr)):
                out += lut[yi, cbi, cri, :] * (wy * wb * wr)
    return out


def apply(rgb: np.ndarray, table: bytes) -> np.ndarray:
    y, cb, cr = rgb_to_ycbcr(rgb)
    # 8-bit -> 6-bit (0..63); the lattice nodes are 0,8,...,56,63.
    y6 = np.clip(y / 255.0 * 63.0, 0, 63)
    cb6 = np.clip(cb / 255.0 * 63.0, 0, 63)
    cr6 = np.clip(cr / 255.0 * 63.0, 0, 63)
    o = sample(axes(table), y6, cb6, cr6)
    # stored tuple is (Y, Cb, Cr); lut3d_pack turns it into a=Y, bc=Cr|(Cb<<6)
    oy, ocb, ocr = o[..., 0], o[..., 1], o[..., 2]
    y8 = oy / 63.0 * 255.0
    cr8 = ocr / 63.0 * 255.0
    cb8 = ocb / 63.0 * 255.0
    return ycbcr_to_rgb(y8, cb8, cr8)


def stats(rgb: np.ndarray) -> tuple[float, float]:
    a = rgb.astype(np.float32)
    mx, mn = a.max(axis=2), a.min(axis=2)
    sat = np.where(mx > 0, (mx - mn) / mx, 0.0)
    rg = a[..., 0] - a[..., 1]
    yb = 0.5 * (a[..., 0] + a[..., 1]) - a[..., 2]
    colorful = (np.sqrt(rg.std() ** 2 + yb.std() ** 2)
                + 0.3 * np.sqrt(rg.mean() ** 2 + yb.mean() ** 2))
    return float(sat.mean()), float(colorful)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stock", required=True)
    ap.add_argument("--outdir", default=OUT_DIR)
    args = ap.parse_args()
    os.makedirs(args.outdir, exist_ok=True)

    recs = S.load_pack(S.NOVALUTS)
    by_name = {r[0]: i for i, r in enumerate(recs)}
    picks = [("Stock (no LUT)", None)]
    for want in ("Identity (test)", "Fuji Velvia 50", "Fuji Velvia 100 Gen",
                 "Superia 200 X-Pro", "Kodak E100GX", "Kodak E100VS",
                 "Classic Neg", "Fuji Acros 100"):
        if want in by_name:
            picks.append((want, by_name[want]))

    im = Image.open(args.stock)
    im = ImageOps_exif(im).convert("RGB")
    im.thumbnail((TILE_W, TILE_H), Image.Resampling.LANCZOS)
    rgb = np.asarray(im)
    print(f"stock {im.size}, {len(picks)} tiles")

    rows = (len(picks) + 2) // 3
    sheet = Image.new("RGB", (TILE_W * 3, TILE_H * rows), (20, 20, 20))
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.truetype(FONT, 22) if FONT else ImageFont.load_default()

    for n, (name, idx) in enumerate(picks):
        out = rgb if idx is None else apply(rgb, recs[idx][2])
        tile = Image.fromarray(out, "RGB")
        x, y = (n % 3) * TILE_W, (n // 3) * TILE_H
        sheet.paste(tile, (x, y))
        s, c = stats(out)
        label = f"{name}" if idx is None else f"{idx:3d} {name}  [g{recs[idx][1]}]"
        draw.rectangle([x, y, x + TILE_W, y + 30], fill=(0, 0, 0))
        draw.text((x + 6, y + 4), f"{label}  sat={s:.3f} col={c:.1f}",
                  fill=(255, 255, 255), font=font)
        if idx is not None:
            Image.fromarray(out, "RGB").save(
                os.path.join(args.outdir, f"preview_{idx:03d}.jpg"), quality=92)
        print(f"{label:45s} sat={s:.4f} colorful={c:.2f}")

    sp = os.path.join(args.outdir, "contact_sheet.jpg")
    sheet.save(sp, quality=90)
    print("wrote", sp)


def ImageOps_exif(im: Image.Image) -> Image.Image:
    from PIL import ImageOps
    return ImageOps.exif_transpose(im)


if __name__ == "__main__":
    main()
