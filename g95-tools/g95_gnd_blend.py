#!/usr/bin/env python3
"""G95 GND — reference implementation of the gradient (graduated ND) blend.

This is the PC-side reference for the in-camera blend planned for the
`StcCodecControllerEncStl` input path (see
research/stages/GND_2026-12-22_correction.md).

Data model (verified statically, see the stage doc):
  * STC_BuffInfo:  +0x04 = Size, +0x08 = Buf (RAM address), +0x20 = flag
  * YC component info: {Addr, Size, Width}  (Height = Size / Width)
  * stride is NOT transmitted (reserve message carries only two geometry words)
    -> planes are tightly packed, stride == width.

Blend model:
  out = bright * m(y) + dark * (1 - m(y))   (no level normalisation)
  m(y) = 1 below the boundary (keep the bright frame),
         0 above it (use the dark frame),
         smooth ramp in the transition band (soft / medium / hard).

Usage:
  python g95-tools/g95_gnd_blend.py            # run self-test
  python g95-tools/g95_gnd_blend.py --demo     # write a demo PGM pair
"""
from __future__ import annotations

import argparse
import math
import os
import sys

GND_STOPS = {"GND2": 1, "GND4": 2, "GND8": 3}
# transition band height in percent of the image (soft / medium / hard)
TRANSITION_PCT = {"soft": 40.0, "medium": 20.0, "hard": 6.0}


def ramp(y: int, height: int, boundary: float, transition_pct: float) -> float:
    """Return the weight of the BRIGHT frame at row y in [0.0, 1.0].

    boundary: 0.0 = top of frame, 1.0 = bottom.
    Above the transition band -> 0 (use dark frame); below -> 1 (use bright).
    """
    if height <= 0:
        raise ValueError("height must be > 0")
    b = boundary * height
    half = max(1.0, transition_pct / 100.0 * height / 2.0)
    lo = b - half
    hi = b + half
    if y <= lo:
        return 0.0
    if y >= hi:
        return 1.0
    return (y - lo) / (hi - lo)


def blend_plane(bright: bytes, dark: bytes, width: int, height: int,
                boundary: float, transition: str, stops: int) -> bytes:
    """Blend one 8-bit plane. `dark` is the same scene, `stops` EV darker."""
    if width <= 0 or height <= 0:
        raise ValueError("bad geometry")
    if len(bright) != width * height or len(dark) != width * height:
        raise ValueError("plane size %d/%d != w*h %d"
                         % (len(bright), len(dark), width * height))
    if stops < 0 or stops > 3:
        raise ValueError("stops out of range")
    pct = TRANSITION_PCT[transition]
    out = bytearray(width * height)
    for y in range(height):
        m = ramp(y, height, boundary, pct)   # 1.0 = bright frame, 0.0 = dark frame
        base = y * width
        if m == 0.0:
            out[base:base + width] = dark[base:base + width]
        elif m == 1.0:
            out[base:base + width] = bright[base:base + width]
        else:
            inv = 1.0 - m
            for x in range(width):
                i = base + x
                out[i] = int(bright[i] * m + dark[i] * inv + 0.5)
    return bytes(out)


def _selftest() -> int:
    ok = True

    def check(name, cond, extra=""):
        nonlocal ok
        print(("PASS " if cond else "FAIL ") + name + (("  " + extra) if extra else ""))
        if not cond:
            ok = False

    # 1) ramp shape
    h = 100
    for tr in ("soft", "medium", "hard"):
        pct = TRANSITION_PCT[tr]
        half = pct / 2.0
        lo = 50 - half
        hi = 50 + half
        check("%s: above band -> 0" % tr, ramp(int(lo) - 1, h, 0.5, pct) == 0.0)
        check("%s: below band -> 1" % tr, ramp(int(hi) + 1, h, 0.5, pct) == 1.0)
        mid = ramp(h // 2, h, 0.5, pct)
        check("%s: centre ~0.5" % tr, abs(mid - 0.5) < 0.02, "got %.3f" % mid)
    # hard (6%) is narrower than soft (40%)
    check("hard band narrower than soft",
          TRANSITION_PCT["hard"] < TRANSITION_PCT["soft"])

    # 2) flat planes: bright=200, dark=50. Top uses DARK frame, bottom uses BRIGHT.
    w, hh = 8, 8
    bright = bytes([200]) * (w * hh)
    dark = bytes([50]) * (w * hh)
    out_top = blend_plane(bright, dark, w, hh, 0.5, "hard", 1)
    check("top rows take the dark frame", out_top[0] == 50, "got %d" % out_top[0])
    check("bottom rows take the bright frame", out_top[-1] == 200, "got %d" % out_top[-1])

    # 3) centre row of a wide band is a cross-fade between the two frames
    mid_rows = blend_plane(bright, dark, w, hh, 0.5, "soft", 2)
    mid = mid_rows[(hh // 2) * w]
    check("centre row is a cross-fade", 50 < mid < 200, "got %d" % mid)

    # 4) boundary above the frame -> all bright; below -> all dark
    top_all = blend_plane(bright, dark, w, hh, -1.0, "medium", 1)
    check("boundary above frame -> all bright", set(top_all) == {200})
    bot_all = blend_plane(bright, dark, w, hh, 2.0, "medium", 1)
    check("boundary below frame -> all dark", set(bot_all) == {50})

    # 5) no-op when bright and dark are identical scenes and GND is OFF-like
    same = blend_plane(bright, bright, w, hh, 0.5, "soft", 0)
    check("identical planes stay identical", set(same) == {200})

    # 6) geometry guard
    try:
        blend_plane(bytes(10), bytes(10), 3, 3, 0.5, "soft", 1)
        check("size guard", False)
    except ValueError:
        check("size guard", True)

    print("\nSELFTEST %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


def _demo(outdir: str) -> int:
    w, h = 64, 48
    # synthetic scene: sky 200, ground 120; dark frame is 2 EV darker
    bright = bytearray(w * h)
    dark = bytearray(w * h)
    for y in range(h):
        for x in range(w):
            sky = y < h // 2
            bright[y * w + x] = 200 if sky else 120
            dark[y * w + x] = (200 if sky else 120) // 4
    out = blend_plane(bytes(bright), bytes(dark), w, h, 0.5, "medium", 2)
    os.makedirs(outdir, exist_ok=True)
    for name, data in (("bright", bright), ("dark", dark), ("gnd", out)):
        with open(os.path.join(outdir, "demo_%s.pgm" % name), "wb") as f:
            f.write(b"P5\n%d %d\n255\n" % (w, h) + bytes(data))
    print("wrote %s/demo_{bright,dark,gnd}.pgm" % outdir)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--outdir", default="archive/experiments/gnd_demo")
    a = ap.parse_args()
    return _demo(a.outdir) if a.demo else _selftest()


if __name__ == "__main__":
    sys.exit(main())
