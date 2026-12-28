#!/usr/bin/env python3
"""Parse & analyze G95 `A:\\G95GYRO.BIN` (GYP1 v1) captured by NOVA v13.2-zh Gyroflow probe.

Outputs:
  - Header summary (rec_state, bis_ptr0, sample counts, elapsed ticks vs estimated wall-clock ms)
  - Phase 1 FIFO overlap analysis (`ptr+0x6F4` and `ptr+0x7B4`, 3x16xi32):
      distinguishes fresh 1600 Hz blocks vs sliding windows vs static/frozen buffers
  - Phase 2 axis stats (min/max/std for fifo0_last, fifo1_last, rt874) to reveal Pitch/Yaw/Roll axes & scale
  - Optional `--gcsv out.gcsv --tscale <ms_per_tick> --gscale <deg_per_s_per_lsb>` draft Gyroflow CSV export!

Usage:
  python g95-tools/g95_gyro_probe_parse.py F:/G95GYRO.BIN
  python g95-tools/g95_gyro_probe_parse.py F:/G95GYRO.BIN --gcsv clip.gcsv --source rt874 --gscale 0.001
"""
from __future__ import annotations

import argparse
import math
import struct
import sys


def _stats(vals: list[int]) -> tuple[int, int, float, float]:
    n = len(vals)
    if not n:
        return 0, 0, 0.0, 0.0
    mean = sum(vals) / n
    var = sum((v - mean) ** 2 for v in vals) / n
    return min(vals), max(vals), mean, math.sqrt(var)


def parse_gyro_bin(path: str) -> dict:
    raw = open(path, "rb").read()
    if len(raw) < 64:
        raise ValueError(f"File too small: {len(raw)} B")
    hdr = struct.unpack_from("<4sIIIIIIIIIIIIIII", raw, 0)
    magic, ver, full_n, full_sz, cmp_n, cmp_sz, start_tk, stop_tk, ptr0, rec0, max_full, max_cmp, dly_f, dly_c, rsv0, rsv1 = hdr
    if magic != b"GYP1" or ver not in (1, 2, 3) or full_sz != 432 or cmp_sz != 40:
        raise ValueError(f"Bad GYP1 header: magic={magic!r} ver={ver} full_sz={full_sz} cmp_sz={cmp_sz}")
    want_sz = 64 + full_n * full_sz + cmp_n * cmp_sz
    if len(raw) < want_sz:
        raise ValueError(f"Truncated GYP1: got {len(raw)} B, want {want_sz} B")

    full_recs = []
    off = 64
    for _ in range(full_n):
        tk, rec, ptr, fa, fb = struct.unpack_from("<IIIHH", raw, off)
        f0 = struct.unpack_from("<48i", raw, off + 0x10)
        f1 = struct.unpack_from("<48i", raw, off + 0xD0)
        rt874 = struct.unpack_from("<3i", raw, off + 0x190)
        rt434 = struct.unpack_from("<3i", raw, off + 0x19C)
        seq, _ = struct.unpack_from("<II", raw, off + 0x1A8)
        full_recs.append({
            "tick": tk, "rec": rec, "ptr": ptr, "fa": fa, "fb": fb,
            "f0": [f0[0:16], f0[16:32], f0[32:48]],
            "f1": [f1[0:16], f1[16:32], f1[32:48]],
            "rt874": rt874, "rt434": rt434, "seq": seq,
        })
        off += full_sz

    cmp_recs = []
    for _ in range(cmp_n):
        tk, *vals = struct.unpack_from("<I9i", raw, off)
        if ver == 3:
            cmp_recs.append({
                "tick": tk,
                "rt434": tuple(vals[0:3]),
                "rt440": tuple(vals[3:6]),
                "p494": tuple(vals[6:9]),
            })
        else:
            cmp_recs.append({
                "tick": tk,
                "f0_last": tuple(vals[0:3]),
                "f1_last": tuple(vals[3:6]),
                "rt874": tuple(vals[6:9]),
            })
        off += cmp_sz

    return {
        "ver": ver,
        "file_bytes": len(raw),
        "rec0": rec0,
        "bis_ptr0": ptr0,
        "raw_ptr58": rsv0,
        "raw_ptr5c": rsv1,
        "start_tick": start_tk,
        "stop_tick": stop_tk,
        "dly_full_ms": dly_f,
        "dly_cmp_ms": dly_c,
        "full": full_recs,
        "cmp": cmp_recs,
    }


def _best_shift_overlap(prev: tuple[int, ...], curr: tuple[int, ...]) -> tuple[int, int]:
    """Return (shift_k, matched_elems) where curr[0..m-1] == prev[k..k+m-1]."""
    best_k, best_m = -1, 0
    for k in range(len(prev)):
        m = 0
        for i in range(len(curr) - k):
            if curr[i] == prev[k + i]:
                m += 1
            else:
                break
        if m > best_m:
            best_k, best_m = k, m
    return best_k, best_m


def _tick_delta(prev_tk: int, curr_tk: int) -> int:
    """G95 TICK_NOW (0x0437863E) is a ~1.6875 MHz (54 MHz / 32) DOWN-counter."""
    return (prev_tk - curr_tk) & 0xFFFFFFFF


def analyze(data: dict) -> None:
    full, cmp_r = data["full"], data["cmp"]
    dt_total = _tick_delta(data["start_tick"], data["stop_tick"])
    print(f"G95GYRO.BIN (GYP1 v{data['ver']}): {data['file_bytes']:,} B")
    print(f"  rec0={data['rec0']:#x}  bis_ptr0={data['bis_ptr0']:#010x}  raw_ptr58={data['raw_ptr58']:#010x}  raw_ptr5c={data['raw_ptr5c']:#010x}")
    print(f"  full_n={len(full)}  cmp_n={len(cmp_r)}")
    print(f"  tick start={data['start_tick']}  stop={data['stop_tick']}  delta_ticks={dt_total} (~{dt_total / 1687.5:.1f} ms)")

    if len(full) >= 2:
        dts = [_tick_delta(full[i - 1]["tick"], full[i]["tick"]) for i in range(1, len(full))]
        med_dt = sorted(dts)[len(dts) // 2]
        print(f"  Phase 1 dt_ticks: min={min(dts)} med={med_dt} max={max(dts)} (dly={data['dly_full_ms']} ms)")
        print(f"    -> fw formula ((dt/54)<<5)/1000 gives ~{((med_dt // 54) << 5) / 1000.0:.3f} ms/poll")
        uniq_f0 = sum(1 for i in range(1, len(full)) if full[i]["f0"] != full[i - 1]["f0"])
        uniq_f1 = sum(1 for i in range(1, len(full)) if full[i]["f1"] != full[i - 1]["f1"])
        uniq_rt = sum(1 for i in range(1, len(full)) if full[i]["rt874"] != full[i - 1]["rt874"])
        ov0 = [_best_shift_overlap(full[i - 1]["f0"][0], full[i]["f0"][0]) for i in range(1, min(16, len(full)))]
        print(f"  Phase 1 changes/{len(full)-1}: f0={uniq_f0} f1={uniq_f1} rt874={uniq_rt}")
        print(f"  Phase 1 f0[axis0] shift/overlap (first {len(ov0)}): {ov0}")
        print(f"  Phase 1 sample[0] flags: fa={full[0]['fa']:#06x} fb={full[0]['fb']:#06x} ptr={full[0]['ptr']:#010x}")
        for name in ("f0", "f1"):
            for ax in range(3):
                vals = [v for r in full for v in r[name][ax]]
                mn, mx, mu, sd = _stats(vals)
                print(f"    {name}[{ax}]: min={mn:10d} max={mx:10d} mean={mu:10.1f} std={sd:8.1f}")
        for name in ("rt874", "rt434"):
            for ax in range(3):
                vals = [r[name][ax] for r in full]
                mn, mx, mu, sd = _stats(vals)
                print(f"    {name}[{ax}]: min={mn:10d} max={mx:10d} mean={mu:10.1f} std={sd:8.1f}")

    if cmp_r:
        print(f"  Phase 2 ({len(cmp_r)} compact samples):")
        keys = ("rt434", "rt440", "p494") if data["ver"] == 3 else ("f0_last", "f1_last", "rt874")
        for src in keys:
            for ax in range(3):
                vals = [r[src][ax] for r in cmp_r]
                mn, mx, mu, sd = _stats(vals)
                print(f"    {src}[{ax}]: min={mn:10d} max={mx:10d} mean={mu:10.1f} std={sd:8.1f}")


def export_gcsv(data: dict, out_path: str, source: str, gscale: float, tscale_s: float, despike: float = 0.0) -> None:
    rows = []
    t0 = data["start_tick"]
    if source not in ("rt440", "p494"):
        for r in data["full"]:
            dt = _tick_delta(t0, r["tick"])
            if source == "f0_last":
                gx, gy, gz = r["f0"][0][-1], r["f0"][1][-1], r["f0"][2][-1]
            elif source == "f1_last":
                gx, gy, gz = r["f1"][0][-1], r["f1"][1][-1], r["f1"][2][-1]
            elif source == "rt434_448":
                gx, gy, gz = r["rt434"][0], r["rt434"][1], 0
            else:
                gx, gy, gz = r[source]
            rows.append([dt, gx, gy, gz])
    for r in data["cmp"]:
        dt = _tick_delta(t0, r["tick"])
        if source == "rt434_448":
            gx, gy, gz = r["rt434"][0], r["rt434"][1], r["rt440"][2]
        else:
            gx, gy, gz = r[source]
        rows.append([dt, gx, gy, gz])
    n_sp = 0
    if despike > 0 and rows:
        for ax in (1, 2, 3):
            good = [i for i, row in enumerate(rows) if abs(row[ax]) < despike]
            if not good:
                continue
            for i in range(len(rows)):
                if abs(rows[i][ax]) >= despike:
                    n_sp += 1
                    lo = max((g for g in good if g < i), default=good[0])
                    hi = min((g for g in good if g > i), default=good[-1])
                    if lo == hi:
                        rows[i][ax] = rows[lo][ax]
                    else:
                        t = (i - lo) / (hi - lo)
                        rows[i][ax] = int(round(rows[lo][ax] * (1.0 - t) + rows[hi][ax] * t))
    with open(out_path, "w", encoding="ascii", newline="\n") as fp:
        fp.write("GYROFLOW IMU LOG\n")
        fp.write("version,1.3\n")
        fp.write("id,panasonic_dc_g95_probe\n")
        fp.write("orientation,XYZ\n")
        fp.write(f"tscale,{tscale_s:.9f}\n")
        fp.write(f"gscale,{gscale:.9f}\n")
        fp.write("t,gx,gy,gz\n")
        for dt, gx, gy, gz in rows:
            fp.write(f"{dt},{gx},{gy},{gz}\n")
    print(f"WROTE draft Gyroflow CSV: {out_path} ({len(rows)} samples, source={source}, despiked={n_sp})")


def main() -> None:
    ap = argparse.ArgumentParser(description="Analyze G95GYRO.BIN (GYP1 v1/v2/v3) from NOVA v13.2-v13.9")
    ap.add_argument("gyro_bin")
    ap.add_argument("--gcsv", help="Optional draft Gyroflow .gcsv output path")
    ap.add_argument("--source", choices=("f0_last", "f1_last", "rt874", "rt434", "rt440", "p494", "rt434_448"), default="rt440")
    ap.add_argument("--gscale", type=float, default=0.001, help="deg/s per raw LSB (calibrate after HW test)")
    ap.add_argument("--tscale", type=float, default=1.0 / 1687500.0, help="seconds per tick (calibrate after HW test)")
    ap.add_argument("--despike", type=float, default=0.0, help="If >0, linearly interpolate |axis| >= threshold slew spikes")
    args = ap.parse_args()
    data = parse_gyro_bin(args.gyro_bin)
    analyze(data)
    if args.gcsv:
        export_gcsv(data, args.gcsv, args.source, args.gscale, args.tscale, args.despike)


if __name__ == "__main__":
    main()
