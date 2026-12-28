#!/usr/bin/env python3
"""G95 gyro source comparison — rt440 (IBIS actuator) vs p494 (candidate gyro).

Offline only. Parses a GYP1 v3 log and reports, per channel:
  * robust spike fraction (|v - median| > 8 * MAD)
  * clipping fraction (|v| >= 22000)
  * smoothness (median |2nd difference| / std)
  * 3x3 correlation matrix vs rt440
Then exports candidate Gyroflow .gcsv files with the CORRECT tscale
(5.93e-7 s per tick) for p494, -p494 and the best axis permutation.

Usage:
  python g95-tools/g95_gyro_p494_analyze.py <G95GYRO.BIN> [--outdir DIR]
"""
from __future__ import annotations

import argparse
import glob
import math
import os
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import importlib.util

_spec = importlib.util.spec_from_file_location(
    "gp", os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       "g95_gyro_probe_parse.py"))
gp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gp)

TSCALE = 0.000000593          # seconds per tick (1.6875 MHz down-counter)
AXES = ("x", "y", "z")


def median(xs):
    return statistics.median(xs)


def mad(xs):
    m = median(xs)
    return median([abs(x - m) for x in xs])


def robust_stats(vals):
    m = median(vals)
    md = mad(vals) or 1
    spikes = sum(1 for v in vals if abs(v - m) > 8 * md)
    clip = sum(1 for v in vals if abs(v) >= 22000)
    d2 = [abs(vals[i + 1] - 2 * vals[i] + vals[i - 1])
          for i in range(1, len(vals) - 1)]
    sd = statistics.pstdev(vals) or 1
    smooth = (median(d2) if d2 else 0) / sd
    return {"median": m, "mad": md, "spike": spikes / max(1, len(vals)),
            "clip": clip / max(1, len(vals)), "smooth": smooth,
            "min": min(vals), "max": max(vals), "std": sd}


def corr(a, b):
    n = min(len(a), len(b))
    if n < 2:
        return 0.0
    a, b = a[:n], b[:n]
    ma, mb = sum(a) / n, sum(b) / n
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((y - mb) ** 2 for y in b)
    if va == 0 or vb == 0:
        return 0.0
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / math.sqrt(va * vb)


def write_gcsv(path, times, triples, perm=(0, 1, 2), sign=(1, 1, 1), gscale=0.005):
    with open(path, "w", encoding="ascii", newline="\n") as fp:
        fp.write("GYROFLOW IMU LOG\nversion,1.3\nid,panasonic_dc_g95_probe_p494\n"
                 "orientation,XYZ\n")
        fp.write(f"tscale,{TSCALE:.9f}\ngscale,{gscale:.9f}\nt,gx,gy,gz\n")
        for t, v in zip(times, triples):
            fp.write("%d,%d,%d,%d\n" % (t, v[perm[0]] * sign[0],
                                        v[perm[1]] * sign[1],
                                        v[perm[2]] * sign[2]))
    print("  wrote", path, "(%d samples)" % len(times))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("log", nargs="?", default=None)
    ap.add_argument("--outdir", default=os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "archive", "experiments", "gyro_candidates"))
    args = ap.parse_args()
    log = args.log or sorted(glob.glob("firmware/dumps/hwlogs/G95GYRO*.BIN"),
                             key=os.path.getmtime)[-1]
    d = gp.parse_gyro_bin(log)
    cmp_recs = d["cmp"]
    t0 = d["start_tick"]
    times = [(t0 - r["tick"]) & 0xFFFFFFFF for r in cmp_recs]
    cols = {k: [[r[k][i] for r in cmp_recs] for i in range(3)]
            for k in ("rt434", "rt440", "p494")}
    print("log:", log, "compact samples:", len(cmp_recs))
    for k in ("rt434", "rt440", "p494"):
        print("==", k)
        for i in range(3):
            s = robust_stats(cols[k][i])
            print("  %s: range %d..%d std=%.0f spike=%.1f%% clip=%.1f%% smooth=%.3f"
                  % (AXES[i], s["min"], s["max"], s["std"],
                     s["spike"] * 100, s["clip"] * 100, s["smooth"]))
    print("== 3x3 correlation p494(row) vs rt440(col)")
    for i in range(3):
        print("  p494 %s: %s" % (AXES[i], [
            round(corr(cols["p494"][i], cols["rt440"][j]), 3) for j in range(3)]))
    os.makedirs(args.outdir, exist_ok=True)
    print("== candidates")
    write_gcsv(os.path.join(args.outdir, "p494.gcsv"), times, 
               list(zip(*cols["p494"])))
    write_gcsv(os.path.join(args.outdir, "p494_neg.gcsv"), times,
               list(zip(*cols["p494"])), sign=(-1, -1, -1))
    write_gcsv(os.path.join(args.outdir, "p494_xzy.gcsv"), times,
               list(zip(*cols["p494"])), perm=(0, 2, 1))
    write_gcsv(os.path.join(args.outdir, "rt440_ref.gcsv"), times,
               list(zip(*cols["rt440"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
