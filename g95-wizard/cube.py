#!/usr/bin/env python3
"""Self-contained .cube -> G95 9x9x9 logical table (copied from g95_lut_pack_v2).

Only NumPy is required. Kept separate from the Nova builder chain so the
desktop EXE does not need keystone/capstone or the firmware builders.
"""
from __future__ import annotations

import math
import os
import struct

import numpy as np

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


