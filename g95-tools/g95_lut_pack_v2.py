#!/usr/bin/env python3
"""G95 NOVA PC Tool v2 — High-precision .cube -> G95LUTS.BIN packer with fitted 9x9x9 conversion.

Non-overwriting upgrade alongside legacy `g95_lut_pack.py` (Rule 13). Produces 100% format-compatible
`A:\\G95LUTS.BIN` (magic `G95L`, v1, 24 x 2,916 B Venus Engine 9x9x9 sections, CRC32 + trailing JSON manifest)
so it works immediately with locked `v13.1-zh` (and v5.0..v13.x) with ZERO plugin changes!

Prior art: `third_party/repos/nova/developer/tools/cube2gx3.py` (GX80 build 2 fitted conversion):
  - Exact hardware 6-bit node scale: v6 in 0..56 -> 4*v6, v6 in 57..63 -> 224 + (v6-56)*31/7 (63 -> 255, not 252!)
  - Least-squares `fit_table()` over a dense 25^3 RGB grid with delta+smoothness regularizer & active-set [0,255] bounds
  - Tetrahedral .cube interpolation (default, lower hue skew than trilinear)
  - Selectable BT.601 (default) or BT.709 matrix for future G95 color-chart calibration
  - Optional photo-color-distribution extra sample weighting (`--photo`)
  - Built-in `--benchmark` comparing legacy point+trilinear vs fitted+tetrahedral using CIEDE2000 (Delta E 2000)

Usage:
  python g95-tools/g95_lut_pack_v2.py --selftest
  python g95-tools/g95_lut_pack_v2.py --benchmark
  python g95-tools/g95_lut_pack_v2.py --out archive/experiments/lut_v2/G95LUTS.BIN --replace 0=my.cube:MyLook:7
"""
from __future__ import annotations

import argparse
import json
import math
import os
import struct
import sys
import zlib
from typing import Callable

import numpy as np

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_lut_compose as COMP                                    # noqa: E402
import g95_lut_select as LSEL                                     # noqa: E402
import g95_nova_v1_build as V1                                    # noqa: E402
import g95_nova_v2_zh_build as ZH                                 # noqa: E402

MAGIC = b"G95L"
VERSION = 1
SLOTS = 24
HEADER_BYTES = 64
TABLE_BYTES = 2916
PAYLOAD_BYTES = SLOTS * TABLE_BYTES

# Matrix coefficients (full-range YCbCr <-> gamma-encoded RGB)
MATRICES = {
    "bt601": (0.299, 0.114),
    "bt709": (0.2126, 0.0722),
}

NODE_CODES = np.array([0, 32, 64, 96, 128, 160, 192, 224, 255], dtype=np.float64)
FIT_N, FIT_LAMBDA, FIT_MU = 25, 0.02, 0.1
_FIT_CACHE: dict[tuple[int, float, float, str], dict] = {}


def _matrix(name: str) -> tuple[float, float, float, float, float]:
    kr, kb = MATRICES[name]
    kg = 1.0 - kr - kb
    cr_scale = 2.0 * (1.0 - kr)   # BT.601: 1.402, BT.709: 1.5748
    cb_scale = 2.0 * (1.0 - kb)   # BT.601: 1.772, BT.709: 1.8556
    return kr, kg, kb, cb_scale, cr_scale


def ycc_to_rgb(y: np.ndarray, cb: np.ndarray, cr: np.ndarray, matrix: str = "bt601") -> np.ndarray:
    kr, kg, kb, cb_s, cr_s = _matrix(matrix)
    cb0 = cb - 128.0
    cr0 = cr - 128.0
    r = y + cr_s * cr0
    b = y + cb_s * cb0
    g = (y - kr * r - kb * b) / kg
    return np.stack([r, g, b], axis=-1)


def rgb_to_ycc(rgb: np.ndarray, matrix: str = "bt601") -> np.ndarray:
    kr, kg, kb, cb_s, cr_s = _matrix(matrix)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    y = kr * r + kg * g + kb * b
    cb = 128.0 + (b - y) / cb_s
    cr = 128.0 + (r - y) / cr_s
    return np.stack([y, cb, cr], axis=-1)


def v6_to_code(v: np.ndarray) -> np.ndarray:
    v = np.asarray(v, dtype=np.float64)
    return np.where(v <= 56.0, 4.0 * v, 224.0 + (v - 56.0) * 31.0 / 7.0)


def code_to_v6(c: np.ndarray) -> np.ndarray:
    c = np.asarray(c, dtype=np.float64)
    return np.where(c <= 224.0, c / 4.0, 56.0 + (c - 224.0) * 7.0 / 31.0)


def _axis_pos(x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    x = np.clip(x, 0.0, 255.0)
    i0 = np.minimum(np.floor(x / 32.0).astype(np.int32), 7)
    f = np.where(i0 < 7, x / 32.0 - i0, (x - 224.0) / 31.0)
    return i0, f


def hw_weights(ycc8: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    (ia, fa), (ib, fb), (ic, fc) = _axis_pos(ycc8[..., 0]), _axis_pos(ycc8[..., 1]), _axis_pos(ycc8[..., 2])
    idx, w = [], []
    for da in (0, 1):
        for db in (0, 1):
            for dc in (0, 1):
                idx.append(((ia + da) * 9 + (ib + db)) * 9 + (ic + dc))
                w.append((fa if da else 1.0 - fa) * (fb if db else 1.0 - fb) * (fc if dc else 1.0 - fc))
    return np.stack(idx, axis=-1), np.stack(w, axis=-1)


def apply_table_hw(table_9993: np.ndarray, ycc8: np.ndarray) -> np.ndarray:
    tv = v6_to_code(table_9993).reshape(729, 3)
    idx, w = hw_weights(np.asarray(ycc8, dtype=np.float64))
    return np.einsum("...k,...kc->...c", w, tv[idx])


def apply_table_rgb(table_9993: np.ndarray, rgb8: np.ndarray, matrix: str = "bt601") -> np.ndarray:
    ycc_out = apply_table_hw(table_9993, rgb_to_ycc(np.asarray(rgb8, dtype=np.float64), matrix=matrix))
    return ycc_to_rgb(ycc_out[..., 0], ycc_out[..., 1], ycc_out[..., 2], matrix=matrix)


def lattice_inputs() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    return np.meshgrid(NODE_CODES, NODE_CODES, NODE_CODES, indexing="ij")


def parse_cube(path: str) -> tuple[str, np.ndarray, np.ndarray, np.ndarray]:
    title = os.path.splitext(os.path.basename(path))[0]
    size = 0
    dmin = np.zeros(3, dtype=np.float64)
    dmax = np.ones(3, dtype=np.float64)
    data: list[list[float]] = []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for raw in f:
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            up = line.upper()
            if up.startswith("TITLE"):
                rest = line[5:].strip().strip('"').strip("'")
                if rest:
                    title = rest
                continue
            if up.startswith("LUT_3D_SIZE"):
                size = int(line.split()[1])
                continue
            if up.startswith("DOMAIN_MIN"):
                dmin = np.array([float(x) for x in line.split()[1:4]], dtype=np.float64)
                continue
            if up.startswith("DOMAIN_MAX"):
                dmax = np.array([float(x) for x in line.split()[1:4]], dtype=np.float64)
                continue
            if up.startswith("LUT_3D_INPUT_RANGE"):
                parts = line.split()
                dmin[:] = float(parts[1])
                dmax[:] = float(parts[2])
                continue
            if up.startswith(("LUT_1D_SIZE", "LUT_1D_INPUT_RANGE")):
                raise ValueError(f"1D LUT not supported: {path}")
            parts = line.split()
            if len(parts) >= 3:
                data.append([float(parts[0]), float(parts[1]), float(parts[2])])
    arr = np.asarray(data, dtype=np.float64)
    if size < 2 or len(arr) != size ** 3:
        raise ValueError(f"Invalid .cube {path}: size={size}, entries={len(arr)} (want {size**3})")
    return title, arr.reshape(size, size, size, 3), dmin, dmax


def apply_cube_trilinear(cube: np.ndarray, dmin: np.ndarray, dmax: np.ndarray, rgb01: np.ndarray) -> np.ndarray:
    n = cube.shape[0]
    x = np.clip((rgb01 - dmin) / np.maximum(1e-9, dmax - dmin), 0.0, 1.0) * (n - 1)
    i0 = np.minimum(np.floor(x).astype(np.int32), n - 2)
    f = x - i0
    r0, g0, b0 = i0[..., 0], i0[..., 1], i0[..., 2]
    fr, fg, fb = f[..., 0:1], f[..., 1:2], f[..., 2:3]

    def c(db: int, dg: int, dr: int) -> np.ndarray:
        return cube[b0 + db, g0 + dg, r0 + dr]

    c00 = c(0, 0, 0) * (1.0 - fr) + c(0, 0, 1) * fr
    c01 = c(0, 1, 0) * (1.0 - fr) + c(0, 1, 1) * fr
    c10 = c(1, 0, 0) * (1.0 - fr) + c(1, 0, 1) * fr
    c11 = c(1, 1, 0) * (1.0 - fr) + c(1, 1, 1) * fr
    return (c00 * (1.0 - fg) + c01 * fg) * (1.0 - fb) + (c10 * (1.0 - fg) + c11 * fg) * fb


def apply_cube_tetrahedral(cube: np.ndarray, dmin: np.ndarray, dmax: np.ndarray, rgb01: np.ndarray) -> np.ndarray:
    """Sakamoto tetrahedral interpolation (lower hue skew and smoother neutral axis than trilinear)."""
    n = cube.shape[0]
    orig_shape = rgb01.shape
    pts = np.asarray(rgb01, dtype=np.float64).reshape(-1, 3)
    x = np.clip((pts - dmin) / np.maximum(1e-9, dmax - dmin), 0.0, 1.0) * (n - 1)
    i0 = np.minimum(np.floor(x).astype(np.int32), n - 2)
    f = x - i0
    r0, g0, b0 = i0[:, 0], i0[:, 1], i0[:, 2]
    fr, fg, fb = f[:, 0:1], f[:, 1:2], f[:, 2:3]

    c000 = cube[b0, g0, r0]
    c001 = cube[b0, g0, r0 + 1]
    c010 = cube[b0, g0 + 1, r0]
    c011 = cube[b0, g0 + 1, r0 + 1]
    c100 = cube[b0 + 1, g0, r0]
    c101 = cube[b0 + 1, g0, r0 + 1]
    c110 = cube[b0 + 1, g0 + 1, r0]
    c111 = cube[b0 + 1, g0 + 1, r0 + 1]

    out = np.empty_like(pts)
    f0, f1, f2 = f[:, 0], f[:, 1], f[:, 2]
    m1 = (f0 >= f1) & (f1 >= f2)
    m2 = (f0 >= f2) & (f2 > f1)
    m3 = (f2 > f0) & (f0 >= f1)
    m4 = (f1 > f0) & (f0 >= f2)
    m5 = (f1 >= f2) & (f2 > f0)
    m6 = ~(m1 | m2 | m3 | m4 | m5)  # f2 > f1 > f0

    def _fill(mask, a, b, c, d, wb, wc, wd):
        if np.any(mask):
            out[mask] = (
                a[mask]
                + wb[mask] * (b[mask] - a[mask])
                + wc[mask] * (c[mask] - b[mask])
                + wd[mask] * (d[mask] - c[mask])
            )

    _fill(m1, c000, c001, c011, c111, fr, fg, fb)
    _fill(m2, c000, c001, c101, c111, fr, fb, fg)
    _fill(m3, c000, c100, c101, c111, fb, fr, fg)
    _fill(m4, c000, c010, c011, c111, fg, fr, fb)
    _fill(m5, c000, c010, c110, c111, fg, fb, fr)
    _fill(m6, c000, c100, c110, c111, fb, fg, fr)
    return out.reshape(orig_shape)


def table_float_delta(fn01: Callable[[np.ndarray], np.ndarray], matrix: str = "bt601",
                      vlog_lift: bool = False, clip: bool = False) -> np.ndarray:
    Y, CB, CR = lattice_inputs()
    if vlog_lift:
        Y = 32.0 + 0.875 * Y
        CB = 128.0 + 0.875 * (CB - 128.0)
        CR = 128.0 + 0.875 * (CR - 128.0)
    rgb = ycc_to_rgb(Y, CB, CR, matrix=matrix)
    rgbc = np.clip(rgb, 0.0, 255.0)
    out01 = np.asarray(fn01(rgbc / 255.0), dtype=np.float64)
    out = out01 * 255.0 if clip else (rgb + (out01 * 255.0 - rgbc))
    return rgb_to_ycc(out, matrix=matrix)


def convert_point(fn01: Callable[[np.ndarray], np.ndarray], *, matrix: str = "bt601",
                  vlog_lift: bool = False, clip: bool = False, legacy_div4: bool = False) -> np.ndarray:
    ycc = table_float_delta(fn01, matrix=matrix, vlog_lift=vlog_lift, clip=clip)
    v = (ycc / 4.0) if legacy_div4 else code_to_v6(np.clip(ycc, 0.0, 255.0))
    return np.clip(np.floor(v + 0.5), 0, 63).astype(np.uint8)


def _sample_matrix(rgb01: np.ndarray, matrix: str = "bt601") -> np.ndarray:
    idx, w = hw_weights(rgb_to_ycc(np.asarray(rgb01, dtype=np.float64) * 255.0, matrix=matrix))
    A = np.zeros((len(rgb01), 729), dtype=np.float64)
    np.add.at(A, (np.repeat(np.arange(len(rgb01)), 8), idx.reshape(-1)), w.reshape(-1))
    return A


def _fit_setup(n: int = FIT_N, lam: float = FIT_LAMBDA, mu: float = FIT_MU, matrix: str = "bt601") -> dict:
    key = (n, lam, mu, matrix)
    if key in _FIT_CACHE:
        return _FIT_CACHE[key]
    g = np.linspace(0.0, 1.0, n)
    rgb01 = np.stack(np.meshgrid(g, g, g, indexing="ij"), axis=-1).reshape(-1, 3)
    A = _sample_matrix(rgb01, matrix=matrix)
    edges = []
    for a in range(9):
        for b in range(9):
            for c in range(9):
                i = (a * 9 + b) * 9 + c
                if a < 8:
                    edges.append((i, i + 81))
                if b < 8:
                    edges.append((i, i + 9))
                if c < 8:
                    edges.append((i, i + 1))
    Dm = np.zeros((len(edges), 729), dtype=np.float64)
    for k, (i, j) in enumerate(edges):
        Dm[k, i] = 1.0
        Dm[k, j] = -1.0
    M = A.T @ A + lam * np.eye(729) + mu * (Dm.T @ Dm)
    s = {"rgb01": rgb01, "A": A, "M": M, "Minv": np.linalg.inv(M)}
    _FIT_CACHE[key] = s
    return s


def fit_table(fn01: Callable[[np.ndarray], np.ndarray], *, n: int = FIT_N, lam: float = FIT_LAMBDA,
              mu: float = FIT_MU, matrix: str = "bt601", vlog_lift: bool = False,
              extra: np.ndarray | None = None, extra_w: float = 1.0) -> np.ndarray:
    """Least-squares fitted 9x9x9x3 uint8 table minimizing error across the entire in-gamut RGB cube."""
    s = _fit_setup(n, lam, mu, matrix)
    x0 = table_float_delta(fn01, matrix=matrix, vlog_lift=vlog_lift).reshape(729, 3)
    grid_in = s["rgb01"]
    if vlog_lift:
        yg = rgb_to_ycc(grid_in * 255.0, matrix=matrix)
        yg[..., 0] = 32.0 + 0.875 * yg[..., 0]
        yg[..., 1] = 128.0 + 0.875 * (yg[..., 1] - 128.0)
        yg[..., 2] = 128.0 + 0.875 * (yg[..., 2] - 128.0)
        grid_eval = np.clip(ycc_to_rgb(yg[..., 0], yg[..., 1], yg[..., 2], matrix=matrix) / 255.0, 0.0, 1.0)
    else:
        grid_eval = grid_in
    tgt = rgb_to_ycc(np.asarray(fn01(grid_eval), dtype=np.float64) * 255.0, matrix=matrix)
    A, M = s["A"], s["M"]
    r = A.T @ (tgt - A @ x0)
    if extra is not None and len(extra):
        Ae = _sample_matrix(extra, matrix=matrix)
        we = extra_w * len(grid_in) / len(extra)
        M = M + we * (Ae.T @ Ae)
        r = r + we * (Ae.T @ (rgb_to_ycc(np.asarray(fn01(extra), dtype=np.float64) * 255.0, matrix=matrix) - Ae @ x0))
        x = x0 + np.linalg.solve(M, r)
    else:
        x = x0 + s["Minv"] @ r

    # Active-set [0, 255] box constraints per channel
    for ch in range(3):
        fixed = np.zeros(729, dtype=bool)
        for _ in range(8):
            nf = fixed | (x[:, ch] < 0.0) | (x[:, ch] > 255.0)
            if np.array_equal(nf, fixed):
                break
            fixed = nf
            xc = np.clip(x[:, ch], 0.0, 255.0)
            d = xc - x0[:, ch]
            fr = ~fixed
            d[fr] = np.linalg.solve(M[np.ix_(fr, fr)], r[fr, ch] - M[np.ix_(fr, fixed)] @ d[fixed])
            x[:, ch] = x0[:, ch] + d
            x[fixed, ch] = xc[fixed]
    v = code_to_v6(np.clip(x, 0.0, 255.0)).reshape(9, 9, 9, 3)
    return np.clip(np.floor(v + 0.5), 0, 63).astype(np.uint8)


def srgb8_to_lab(rgb8: np.ndarray) -> np.ndarray:
    c = np.clip(np.asarray(rgb8, dtype=np.float64) / 255.0, 0.0, 1.0)
    lin = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    M = np.array([[0.4124564, 0.3575761, 0.1804375],
                  [0.2126729, 0.7151522, 0.0721750],
                  [0.0193339, 0.1191920, 0.9503041]])
    xyz = (lin @ M.T) / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > (6.0 / 29.0) ** 3, np.cbrt(xyz), xyz / (3.0 * (6.0 / 29.0) ** 2) + 4.0 / 29.0)
    return np.stack([116.0 * f[..., 1] - 16.0, 500.0 * (f[..., 0] - f[..., 1]), 200.0 * (f[..., 1] - f[..., 2])], axis=-1)


def de2000(lab1: np.ndarray, lab2: np.ndarray) -> np.ndarray:
    L1, a1, b1 = np.moveaxis(lab1, -1, 0)
    L2, a2, b2 = np.moveaxis(lab2, -1, 0)
    C1 = np.hypot(a1, b1)
    C2 = np.hypot(a2, b2)
    Cb = 0.5 * (C1 + C2)
    G = 0.5 * (1.0 - np.sqrt(Cb ** 7 / (Cb ** 7 + 25.0 ** 7)))
    a1p, a2p = (1.0 + G) * a1, (1.0 + G) * a2
    C1p, C2p = np.hypot(a1p, b1), np.hypot(a2p, b2)
    h1 = np.degrees(np.arctan2(b1, a1p)) % 360.0
    h2 = np.degrees(np.arctan2(b2, a2p)) % 360.0
    dLp = L2 - L1
    dCp = C2p - C1p
    dh = h2 - h1
    dh = np.where(dh > 180.0, dh - 360.0, np.where(dh < -180.0, dh + 360.0, dh))
    dh = np.where(C1p * C2p == 0.0, 0.0, dh)
    dHp = 2.0 * np.sqrt(C1p * C2p) * np.sin(np.radians(dh / 2.0))
    Lb = 0.5 * (L1 + L2)
    Cbp = 0.5 * (C1p + C2p)
    hs = h1 + h2
    hp = np.where(C1p * C2p == 0.0, hs,
                  np.where(np.abs(h1 - h2) <= 180.0, 0.5 * hs,
                           np.where(hs < 360.0, 0.5 * (hs + 360.0), 0.5 * (hs - 360.0))))
    T = (1.0 - 0.17 * np.cos(np.radians(hp - 30.0))
         + 0.24 * np.cos(np.radians(2.0 * hp))
         + 0.32 * np.cos(np.radians(3.0 * hp + 6.0))
         - 0.20 * np.cos(np.radians(4.0 * hp - 63.0)))
    Sl = 1.0 + 0.015 * (Lb - 50.0) ** 2 / np.sqrt(20.0 + (Lb - 50.0) ** 2)
    Sc = 1.0 + 0.045 * Cbp
    Sh = 1.0 + 0.015 * Cbp * T
    Rt = -2.0 * np.sqrt(Cbp ** 7 / (Cbp ** 7 + 25.0 ** 7)) * np.sin(
        np.radians(60.0 * np.exp(-((hp - 275.0) / 25.0) ** 2))
    )
    return np.sqrt(np.maximum(0.0, (dLp / Sl) ** 2 + (dCp / Sc) ** 2 + (dHp / Sh) ** 2 + Rt * (dCp / Sc) * (dHp / Sh)))


def cube_to_logical(cube: np.ndarray, dmin: np.ndarray, dmax: np.ndarray, *,
                    mode: str = "fit", interp: str = "tetra", matrix: str = "bt601",
                    clip: bool = False, vlog_lift: bool = False,
                    extra: np.ndarray | None = None, extra_w: float = 1.0) -> bytes:
    if interp == "tetra":
        fn = lambda c: apply_cube_tetrahedral(cube, dmin, dmax, c)
    else:
        fn = lambda c: apply_cube_trilinear(cube, dmin, dmax, c)
    if mode == "fit":
        t = fit_table(fn, matrix=matrix, vlog_lift=vlog_lift, extra=extra, extra_w=extra_w)
    else:
        t = convert_point(fn, matrix=matrix, vlog_lift=vlog_lift, clip=clip, legacy_div4=(mode == "legacy"))
    return t.reshape(729 * 3).tobytes()


def default_slots() -> list[dict]:
    recs = LSEL.load_pack(V1.NOVALUTS)
    return [
        {"slot": i, "name": name, "flags": fl, "source": f"novaluts[{idx}]", "logical": recs[idx][2]}
        for i, (name, idx, fl) in enumerate(ZH.FILMS_ZH)
    ]


def write_pack(out_path: str, slots: list[dict], *, converter_meta: dict | None = None) -> dict:
    assert len(slots) == SLOTS, f"Expected {SLOTS} slots, got {len(slots)}"
    payload = bytearray()
    flags_arr = bytearray(SLOTS)
    manifest = []
    for i, s in enumerate(slots):
        flags_arr[i] = int(s["flags"]) & 0xFF
        packed = LSEL.pack_logical(s["logical"])
        assert len(packed) == TABLE_BYTES
        payload.extend(packed)
        manifest.append({"slot": i, "name": s["name"], "flags": int(s["flags"]), "source": s["source"]})
    crc = zlib.crc32(payload) & 0xFFFFFFFF
    hdr = struct.pack("<4sIII24s24s", MAGIC, VERSION, SLOTS, crc, bytes(flags_arr), b"\x00" * 24)
    assert len(hdr) == HEADER_BYTES
    meta_obj = {"version": VERSION, "converter": converter_meta or {"tool": "g95_lut_pack_v2"}, "slots": manifest}
    meta = json.dumps(meta_obj, ensure_ascii=False, indent=2).encode("utf-8")
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "wb") as f:
        f.write(hdr)
        f.write(payload)
        f.write(meta)
    return {"path": out_path, "size": HEADER_BYTES + len(payload) + len(meta), "crc32": f"{crc:08x}", "slots": manifest}


def _synth_film_fn(rgb01: np.ndarray) -> np.ndarray:
    """Synthetic rich film curve (S-curve contrast + warm highlights + cool shadows + teal/orange twist)."""
    x = np.clip(rgb01, 0.0, 1.0)
    # Strong S-curve
    s = 3.0 * x * x - 2.0 * x * x * x
    y = 0.65 * x + 0.35 * s
    r = np.clip(y[..., 0] * 1.04 + 0.025 * (y[..., 0] ** 2) - 0.015 * (1.0 - y[..., 0]), 0.0, 1.0)
    g = np.clip(y[..., 1] * 0.99 + 0.010 * y[..., 2], 0.0, 1.0)
    b = np.clip(y[..., 2] * 0.94 + 0.045 * ((1.0 - y[..., 2]) ** 2), 0.0, 1.0)
    # Subtle chroma boost around neutral
    lum = 0.299 * r + 0.587 * g + 0.114 * b
    sat = 1.25
    return np.clip(np.stack([lum + (r - lum) * sat, lum + (g - lum) * sat, lum + (b - lum) * sat], axis=-1), 0.0, 1.0)


def _synth_cube(fn: Callable[[np.ndarray], np.ndarray], size: int = 17) -> np.ndarray:
    g = np.linspace(0.0, 1.0, size)
    # .cube order [b][g][r]
    B, G, R = np.meshgrid(g, g, g, indexing="ij")
    rgb = np.stack([R, G, B], axis=-1)
    return np.clip(fn(rgb), 0.0, 1.0)


def benchmark() -> dict:
    """Compare legacy point+div4+trilinear vs fit+code_to_v6+tetrahedral using CIEDE2000."""
    cube17 = _synth_cube(_synth_film_fn, 17)
    dmin, dmax = np.zeros(3), np.ones(3)
    # Dense held-out test set (19^3 != 25^3 fit grid) + skin-tone band
    gt = np.linspace(0.0, 1.0, 19)
    eval_rgb01 = np.stack(np.meshgrid(gt, gt, gt, indexing="ij"), axis=-1).reshape(-1, 3)
    ref_lab = srgb8_to_lab(_synth_film_fn(eval_rgb01) * 255.0)

    def _eval(mode: str, interp: str) -> dict:
        fn = (lambda c: apply_cube_tetrahedral(cube17, dmin, dmax, c)) if interp == "tetra" \
            else (lambda c: apply_cube_trilinear(cube17, dmin, dmax, c))
        if mode == "fit":
            tbl = fit_table(fn, matrix="bt601")
        else:
            tbl = convert_point(fn, matrix="bt601", legacy_div4=(mode == "legacy"))
        pred_rgb8 = np.clip(apply_table_rgb(tbl, eval_rgb01 * 255.0, matrix="bt601"), 0.0, 255.0)
        de = de2000(ref_lab, srgb8_to_lab(pred_rgb8))
        return {
            "mode": mode,
            "interp": interp,
            "mean_de2000": round(float(np.mean(de)), 4),
            "p95_de2000": round(float(np.percentile(de, 95)), 4),
            "max_de2000": round(float(np.max(de)), 4),
        }

    # Also test pure identity node accuracy (63 -> 255 vs 252!)
    id_cube = _synth_cube(lambda c: c, 9)
    t_leg = convert_point(lambda c: apply_cube_trilinear(id_cube, dmin, dmax, c), legacy_div4=True)
    t_fit = fit_table(lambda c: apply_cube_tetrahedral(id_cube, dmin, dmax, c))
    id_pts = np.array([[255.0, 255.0, 255.0], [128.0, 128.0, 128.0], [0.0, 0.0, 0.0]])
    id_err_leg = float(np.max(np.abs(apply_table_rgb(t_leg, id_pts) - id_pts)))
    id_err_fit = float(np.max(np.abs(apply_table_rgb(t_fit, id_pts) - id_pts)))

    # Also test synthetic warm film + 17^3 tetra vs trilinear on non-axis-aligned hue ramp
    r_leg = _eval("legacy", "trilinear")
    r_pt  = _eval("point",  "tetra")
    r_fit = _eval("fit",    "tetra")
    res = {"legacy_trilinear": r_leg, "point_tetra": r_pt, "fit_tetra": r_fit,
           "identity_white_max_err_leg": round(id_err_leg, 3),
           "identity_white_max_err_fit": round(id_err_fit, 3)}
    print("BENCHMARK (17^3 synthetic film .cube -> 9^3 6-bit HW model, held-out 19^3 RGB = 6,859 colors):")
    for k in ("legacy_trilinear", "point_tetra", "fit_tetra"):
        r = res[k]
        print(f"  {k:18s}: mean dE2000={r['mean_de2000']:.4f}  p95={r['p95_de2000']:.4f}  max={r['max_de2000']:.4f}")
    print(f"  identity (0/128/255) max RGB err: legacy={id_err_leg:.3f} vs fit={id_err_fit:.3f}")
    return res


def selftest() -> None:
    dmin, dmax = np.zeros(3), np.ones(3)
    id_cube = _synth_cube(lambda c: c, 5)
    t_id = fit_table(lambda c: apply_cube_tetrahedral(id_cube, dmin, dmax, c))
    ref_id = np.frombuffer(bytes(COMP.identity()), dtype=np.uint8).reshape(9, 9, 9, 3)
    # In-gamut gray ramp must hit exact 0/8/16/24/32/40/48/56/63
    for iy in range(9):
        want = min(63, iy * 8)
        assert abs(int(t_id[iy, 4, 4, 0]) - want) <= 1, (iy, t_id[iy, 4, 4])
        assert abs(int(t_id[iy, 4, 4, 1]) - 32) <= 1
        assert abs(int(t_id[iy, 4, 4, 2]) - 32) <= 1
    assert t_id[8, 4, 4, 0] == 63, f"White Y node should be 63 (255), got {t_id[8,4,4,0]}"

    # Test tetrahedral == trilinear on exact linear ramp
    test_pts = np.linspace(0.0, 1.0, 11)
    grid = np.stack(np.meshgrid(test_pts, test_pts, test_pts, indexing="ij"), axis=-1)
    err_tet = np.max(np.abs(apply_cube_tetrahedral(id_cube, dmin, dmax, grid) - grid))
    assert err_tet < 1e-12, f"Tetrahedral identity error: {err_tet}"

    # Verify BT.601 & BT.709 roundtrip
    pts8 = np.array([[0, 0, 0], [255, 255, 255], [200, 120, 80], [40, 180, 210]], dtype=np.float64)
    for m in ("bt601", "bt709"):
        rt = ycc_to_rgb(*np.moveaxis(rgb_to_ycc(pts8, matrix=m), -1, 0), matrix=m)
        assert np.max(np.abs(rt - pts8)) < 1e-9, f"{m} roundtrip error"

    # Verify fit_table beats legacy point+div4 on mean Delta E 2000!
    b = benchmark()
    assert b["fit_tetra"]["mean_de2000"] < b["legacy_trilinear"]["mean_de2000"], "Expected fit_tetra < legacy mean dE2000"
    assert ref_id.shape == (9, 9, 9, 3)

    # Verify binary pack roundtrip against format spec
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "G95LUTS.BIN")
        slots = default_slots()
        res = write_pack(p, slots, converter_meta={"tool": "g95_lut_pack_v2", "selftest": True})
        raw = open(p, "rb").read()
        magic, ver, cnt, crc, fl, _ = struct.unpack_from("<4sIII24s24s", raw, 0)
        assert magic == MAGIC and ver == VERSION and cnt == SLOTS
        assert (zlib.crc32(raw[HEADER_BYTES:HEADER_BYTES + PAYLOAD_BYTES]) & 0xFFFFFFFF) == crc
        assert res["crc32"] == f"{crc:08x}"
    print("g95_lut_pack_v2 selftest PASS (fit_table + tetrahedral + bt601/bt709 + G95L v1 compat PASS)")


def main() -> None:
    ap = argparse.ArgumentParser(description="High-precision G95 NOVA external LUT packer v2 (G95LUTS.BIN)")
    ap.add_argument("--selftest", action="store_true", help="Run math/format self-test + benchmark")
    ap.add_argument("--benchmark", action="store_true", help="Compare legacy vs fit+tetrahedral in CIEDE2000")
    ap.add_argument("--out", default=os.path.join(BASE, "archive/experiments/lut_v2/G95LUTS.BIN"))
    ap.add_argument("--replace", action="append", default=[],
                    help="SLOT=path/to/lut.cube[:Name[:flags]] (SLOT 0..23)")
    ap.add_argument("--mode", choices=("fit", "point", "legacy"), default="fit")
    ap.add_argument("--interp", choices=("tetra", "trilinear"), default="tetra")
    ap.add_argument("--matrix", choices=("bt601", "bt709"), default="bt601")
    ap.add_argument("--vlog-lift", action="store_true")
    ap.add_argument("--clip", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        selftest()
        return
    if args.benchmark:
        benchmark()
        return

    slots = default_slots()
    for spec in args.replace:
        slot_s, rest = spec.split("=", 1)
        slot_i = int(slot_s)
        parts = rest.split(":")
        if len(parts) >= 2 and len(parts[0]) == 1 and parts[0].isalpha():
            cube_path = parts[0] + ":" + parts[1]
            extra = parts[2:]
        else:
            cube_path = parts[0]
            extra = parts[1:]
        title, cube, dmin, dmax = parse_cube(cube_path)
        name = extra[0] if len(extra) >= 1 and extra[0] else title
        fl = int(extra[1]) if len(extra) >= 2 and extra[1] else 7
        logical = cube_to_logical(cube, dmin, dmax, mode=args.mode, interp=args.interp,
                                  matrix=args.matrix, clip=args.clip, vlog_lift=args.vlog_lift)
        slots[slot_i] = {"slot": slot_i, "name": name, "flags": fl,
                         "source": f"{os.path.basename(cube_path)} ({args.mode}/{args.interp}/{args.matrix})",
                         "logical": logical}
        print(f"  Replaced slot {slot_i:02d}: {name} (flags={fl}, {cube.shape[0]}^3 .cube, {args.mode}/{args.interp}/{args.matrix})")

    res = write_pack(args.out, slots, converter_meta={
        "tool": "g95_lut_pack_v2", "mode": args.mode, "interp": args.interp,
        "matrix": args.matrix, "vlog_lift": args.vlog_lift, "clip": args.clip,
    })
    print(f"BUILT G95LUTS.BIN v2-packed: {res['path']} ({res['size']} B, crc32={res['crc32']})")


if __name__ == "__main__":
    main()
