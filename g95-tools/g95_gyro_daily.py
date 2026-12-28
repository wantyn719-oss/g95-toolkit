#!/usr/bin/env python3
"""G95 daily gyro check — one command after a shoot.

Reads A:\\G95GYRO.BIN (GYP1 v3), prints:
  * header + sample counts
  * per-axis stats for rt440 (old) and p494 (candidate gyro)
  * four equal time-slice stats (for the 5s still / 5s pan / 5s tilt / 5s walk plan)
  * exports p494 + p494_neg Gyroflow .gcsv with the correct tscale

Usage:
  python g95-tools/g95_gyro_daily.py [F:/G95GYRO.BIN] [--outdir DIR] [--gscale 0.005]
"""
from __future__ import annotations

import argparse
import importlib.util
import math
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location(
    "gp", os.path.join(HERE, "g95_gyro_probe_parse.py"))
gp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gp)

TSCALE = 0.000000593          # seconds per tick


def stats(vals):
    if not vals:
        return (0, 0, 0.0)
    m = statistics.median(vals)
    md = statistics.median([abs(v - m) for v in vals]) or 1
    spikes = sum(1 for v in vals if abs(v - m) > 8 * md) / len(vals)
    return (min(vals), max(vals), statistics.pstdev(vals), spikes)


def write_gcsv(path, rows, sign=1, gscale=0.005):
    with open(path, "w", encoding="ascii", newline="\n") as fp:
        fp.write("GYROFLOW IMU LOG\nversion,1.3\n"
                 "id,panasonic_dc_g95_p494\norientation,XYZ\n")
        fp.write("tscale,%.9f\ngscale,%.9f\nt,gx,gy,gz\n" % (TSCALE, gscale))
        for t, v in rows:
            fp.write("%d,%d,%d,%d\n" % (t, v[0] * sign, v[1] * sign, v[2] * sign))
    print("  wrote", path, "(%d samples)" % len(rows))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("log", nargs="?", default="F:/G95GYRO.BIN")
    ap.add_argument("--outdir", default=os.path.join(
        os.path.dirname(HERE), "archive", "experiments", "gyro_daily"))
    ap.add_argument("--gscale", type=float, default=0.005)
    args = ap.parse_args()
    if not os.path.exists(args.log):
        print("not found:", args.log)
        return 2
    d = gp.parse_gyro_bin(args.log)
    t0 = d["start_tick"]
    cmp_r = d["cmp"]
    total_t = ((t0 - d["stop_tick"]) & 0xFFFFFFFF) * TSCALE
    print("log      :", args.log)
    print("duration : %.2f s   compact samples=%d (%.1f Hz)"
          % (total_t, len(cmp_r), len(cmp_r) / max(total_t, 1e-9)))
    print("ptr0     : 0x%08X  raw_ptr58=0x%08X" % (d["bis_ptr0"], d["raw_ptr58"]))
    times = [((t0 - r["tick"]) & 0xFFFFFFFF) * TSCALE for r in cmp_r]
    for src in ("rt440", "p494"):
        print("==", src)
        for i, ax in enumerate("xyz"):
            vals = [r[src][i] for r in cmp_r]
            mn, mx, sd, sp = stats(vals)
            print("  %s: %8d..%8d  std=%7.0f  spike=%5.1f%%"
                  % (ax, mn, mx, sd, sp * 100))
    # four equal segments (still / pan / tilt / walk)
    n = len(cmp_r)
    print("== segments (4 equal slices)")
    for s in range(4):
        lo, hi = s * n // 4, (s + 1) * n // 4
        sl = cmp_r[lo:hi]
        print("  seg%d  %.1f-%.1f s" % (s + 1, times[lo], times[min(hi, n - 1)]))
        for src in ("rt440", "p494"):
            vals = [sl[k][src] for k in range(len(sl))]
            axes = []
            for i in range(3):
                col = [v[i] for v in vals]
                axes.append("%d..%d" % (min(col), max(col)))
            print("    %-5s %s" % (src, "  ".join(axes)))
    os.makedirs(args.outdir, exist_ok=True)
    rows = [(int(t / TSCALE), r["p494"]) for t, r in zip(times, cmp_r)]
    write_gcsv(os.path.join(args.outdir, "p494.gcsv"), rows, 1, args.gscale)
    write_gcsv(os.path.join(args.outdir, "p494_neg.gcsv"), rows, -1, args.gscale)
    print("\nNext: drag p494.gcsv / p494_neg.gcsv into Gyroflow with the same clip.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
