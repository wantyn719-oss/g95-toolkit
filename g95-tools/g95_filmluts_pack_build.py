#!/usr/bin/env python3
"""Build the curated 24-slot Film-Luts pack (`G95LUTS_FILMLUTS.BIN`).

Inputs are the 24 `.cube` files downloaded from:
  https://github.com/YahiaAngelo/Film-Luts  (MIT)
Kept in `archive/experiments/film_luts_work/` for reproducibility.

Output:
  g95-wizard/assets/G95LUTS_FILMLUTS.BIN
  g95-wizard/assets/FILMLUTS_PACK_REPORT.json
"""
from __future__ import annotations

import hashlib
import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-wizard"))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import cube as CB
import luts

WORK = os.path.join(BASE, "archive", "experiments", "film_luts_work")
OUT = os.path.join(BASE, "g95-wizard", "assets", "G95LUTS_FILMLUTS.BIN")
REPORT = os.path.join(BASE, "g95-wizard", "assets", "FILMLUTS_PACK_REPORT.json")

# Names must match g95_nova_v13_14_zh_filmluts_build.FILMLUTS_NAMES exactly.
ITEMS = [
    ("Kodak 2383", "print_kodak_2383_constlclip.cube", 7),
    ("Kodak 2393", "print_kodak_2393_constlclip.cube", 7),
    ("Fuji 3510", "print_fuji_3510_constlclip.cube", 7),
    ("Fuji 3513", "print_fuji_3513_constlclip.cube", 7),
    ("Portra 160", "negative_new_kodak_portra_160.cube", 7),
    ("Portra 400", "negative_new_kodak_portra_400.cube", 7),
    ("Portra 800", "negative_new_kodak_portra_800.cube", 7),
    ("Ektar 100", "negative_color_kodak_ektar_100.cube", 7),
    ("Elite Color 200", "negative_color_kodak_elite_color_200.cube", 7),
    ("Agfa Vista 200", "negative_color_agfa_vista_200.cube", 7),
    ("Agfa Ultra 100", "negative_color_agfa_ultra_color_100.cube", 7),
    ("Lomo Redscale", "negative_color_lomography_redscale_100.cube", 7),
    ("Kodachrome 25", "colorslide_kodak_kodachrome_25.cube", 7),
    ("Kodachrome 64", "colorslide_kodak_kodachrome_64.cube", 7),
    ("Kodachrome 200", "colorslide_kodak_kodachrome_200.cube", 7),
    ("Ektachrome 100VS", "colorslide_kodak_ektachrome_100_vs.cube", 7),
    ("Elite Chrome 200", "colorslide_kodak_elite_chrome_200.cube", 7),
    ("Agfa Precisa 100", "colorslide_agfa_precisa_100.cube", 7),
    ("Polaroid 669", "colorslide_polaroid_669.cube", 7),
    ("Polaroid 690", "colorslide_polaroid_690.cube", 7),
    ("Ilford HP5 400", "bw_ilford_hp_5_plus_400.cube", 5),
    ("Ilford Delta 3200", "bw_ilford_delta_3200.cube", 5),
    ("Kodak Tri-X 400", "bw_kodak_tri-x_400.cube", 5),
    ("Kodak T-Max 100", "bw_kodak_t-max_100.cube", 5),
]
assert len(ITEMS) == 24


def sha256(path: str) -> str:
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def main() -> None:
    slots = []
    report = {
        "source": "https://github.com/YahiaAngelo/Film-Luts",
        "license": "MIT",
        "pack": OUT,
        "items": [],
    }
    for i, (name, fn, flags) in enumerate(ITEMS):
        path = os.path.join(WORK, fn)
        if not os.path.isfile(path):
            raise FileNotFoundError(path)
        title, arr, dmin, dmax = CB.parse_cube(path)
        logical = CB.cube_to_logical(arr, dmin, dmax, mode="fit", interp="tetra",
                                     matrix="bt601")
        slots.append({"slot": i, "name": name, "flags": flags,
                      "logical": logical, "source": fn})
        report["items"].append({
            "slot": i, "name": name, "flags": flags, "file": fn,
            "source_sha256": sha256(path), "title": title,
            "domain": [list(map(float, dmin)), list(map(float, dmax))], "cube_points": int(arr.shape[0]),
            "logical_bytes": len(logical),
        })
        print(f"{i:02d} {name:20s} {fn}  cube={int(arr.shape[0])}^3  "
              f"domain={dmin}..{dmax}")

    rep = luts.write_pack(OUT, slots)
    chk = luts.read_pack(OUT)
    assert len(chk["slots"]) == 24
    assert chk["crc32"] == rep["crc32"]
    assert [s["name"] for s in chk["slots"]] == [x[0] for x in ITEMS]
    report["output"] = {
        "path": OUT, "size": rep["size"], "crc32": rep["crc32"],
        "sha256": sha256(OUT),
    }
    with open(REPORT, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"PACK {OUT}  {rep['size']} B  CRC {rep['crc32']}  "
          f"SHA {report['output']['sha256']}")
    print(f"REPORT {REPORT}")


if __name__ == "__main__":
    main()
