"""Read-only check: does a camera look (plugin LUT / film style) change the RAW sensor data?

Takes one photo shot as RAW+JPEG and reports, without modifying anything:
  1. the JPEG preview streams embedded in the RW2 (offset, length, size, mean RGB);
  2. the camera JPEG mean RGB;
  3. sensor (CFA) channel means and the spread of local red-minus-blue across the frame;
  4. a daylight-white-balanced demosaic of the RAW, written as PNG when --out-png is given.

Reading: a look that is baked into the development path tints the JPEG and the embedded
preview, but the CFA keeps full colour: local blocks are both redder and bluer than the
global average, and the demosaic shows natural colours.  A truly monochrome sensor
capture would give red == blue in every block.

    python rw2_look_check.py <photo.RW2> <photo.JPG> [--out-png out.png]
"""
import hashlib
import json
import struct
import sys

import numpy as np
import rawpy
from PIL import Image


def sha256(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def mean_rgb(img):
    a = np.asarray(img.convert("RGB"), dtype=np.float64)
    return [round(float(x), 1) for x in a.reshape(-1, 3).mean(axis=0)]


def embedded_jpegs(data, min_len=200_000):
    out, pos = [], 0
    while True:
        s = data.find(b"\xff\xd8\xff", pos)
        if s < 0:
            return out
        e = data.find(b"\xff\xd9", s + 3)
        if e > 0 and e + 2 - s >= min_len:
            try:
                im = Image.open(__import__("io").BytesIO(data[s:e + 2]))
                im.load()
                out.append({"offset": f"0x{ s:X}", "length": e + 2 - s,
                            "size": list(im.size), "mean_rgb": mean_rgb(im)})
            except Exception as ex:  # not a decodable stream
                out.append({"offset": f"0x{ s:X}", "length": e + 2 - s, "error": str(ex)})
            pos = e + 2
        else:
            pos = s + 3


def main():
    rw2, jpg = sys.argv[1], sys.argv[2]
    out_png = sys.argv[sys.argv.index("--out-png") + 1] if "--out-png" in sys.argv else None
    res = {"rw2": {"file": rw2.split("/")[-1].split("\\")[-1], "sha256": sha256(rw2)},
           "jpg": {"file": jpg.split("/")[-1].split("\\")[-1], "sha256": sha256(jpg)}}

    data = open(rw2, "rb").read()
    res["rw2"]["size"] = len(data)
    res["rw2"]["embedded_jpegs"] = embedded_jpegs(data)
    im = Image.open(jpg)
    res["jpg"]["size"] = list(im.size)
    res["jpg"]["mean_rgb"] = mean_rgb(im)

    with rawpy.imread(rw2) as d:
        raw = np.asarray(d.raw_image, dtype=np.float64)
        pattern = np.asarray(d.raw_pattern)
        black = np.asarray(d.black_level_per_channel, dtype=np.float64).reshape(-1)
        res["raw"] = {"raw_image": list(raw.shape), "cfa_pattern_rows": ["".join("RGBG"[i] for i in row) for row in pattern.tolist()],
                      "black_level": black.tolist()}
        m = 16                                   # skip the border
        raw = raw[m:-m, m:-m]
        rows, cols = np.indices(raw.shape)
        chans = {}
        for name, code in (("R", 0), ("G", 1), ("G", 3), ("B", 2)):
            mask = pattern[rows % 2, cols % 2] == code
            chans.setdefault("RGBG"[code] if code != 3 else "G2", raw[mask])
        blk_level = float(np.median(black)) if black.size else 0.0
        g = np.concatenate([chans["G"], chans["G2"]])
        means = {"R": float(chans["R"].mean()) - blk_level,
                 "G": float(g.mean()) - blk_level,
                 "B": float(chans["B"].mean()) - blk_level}
        res["raw"]["cfa_means_dn_minus_black"] = {k: round(v, 1) for k, v in means.items()}
        res["raw"]["r_over_b"] = round(means["R"] / means["B"], 3)

        # Local red-minus-blue on a 16x16 grid: colour detail must vary in sign.
        rb = (pattern[rows % 2, cols % 2] == 0).astype(np.float64) * (raw - blk_level)
        bb = (pattern[rows % 2, cols % 2] == 2).astype(np.float64) * (raw - blk_level)
        rn = (pattern[rows % 2, cols % 2] == 0).astype(np.float64)
        bn = (pattern[rows % 2, cols % 2] == 2).astype(np.float64)
        H, W = (raw.shape[0] // 16) * 16, (raw.shape[1] // 16) * 16

        def blocks(a):
            return a[:H, :W].reshape(H // 16, 16, W // 16, 16).sum(axis=(1, 3))

        rmean = blocks(rb) / np.maximum(blocks(rn), 1)
        bmean = blocks(bb) / np.maximum(blocks(bn), 1)
        diff = rmean - bmean
        res["raw"]["block16_r_minus_b"] = {
            "blocks": int(diff.size), "std_dn": round(float(diff.std()), 1),
            "p05_dn": round(float(np.percentile(diff, 5)), 1),
            "p95_dn": round(float(np.percentile(diff, 95)), 1),
            "blocks_redder_than_+20dn": int((diff > 20).sum()),
            "blocks_bluer_than_-20dn": int((diff < -20).sum())}

        # Demosaic with plain daylight white balance: neutral colours come back neutral.
        rgb = d.postprocess(use_camera_wb=False, use_auto_wb=False, user_flip=0,
                            no_auto_bright=True, output_bps=16)[:, :, :3]
        res["demosaic_daylight_wb"] = {"size": [int(rgb.shape[1]), int(rgb.shape[0])],
                                       "mean_rgb_16bit": [int(x) for x in rgb.reshape(-1, 3).mean(axis=0)]}
        if out_png:
            Image.fromarray((rgb >> 8).astype(np.uint8)).save(out_png)
            res["demosaic_daylight_wb"]["png"] = out_png
            res["demosaic_daylight_wb"]["png_sha256"] = sha256(out_png)
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
