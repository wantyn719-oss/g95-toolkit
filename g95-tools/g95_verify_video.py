#!/usr/bin/env python3
"""G95 NOVA v5.0 PC Tool — Zero-Dependency MP4/MOV Video Spec & Bitrate Analyzer.

Parses ISO-BMFF atoms (moov/trak/mdia/mdhd/stsd/stsz/stts) in pure Python to measure:
  - Codec FourCC (avc1/hvc1), H.264 profile & level
  - Exact resolution (width x height), frame count, duration (s), average fps
  - Actual average bitrate (Mbps) and 1-second peak bitrate (Mbps)
  - Dropped-frame / timestamp irregularity check

Works out of the box with ZERO external dependencies (no ffprobe required).
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import struct
from typing import Iterator

CONTAINERS = {b"moov", b"trak", b"mdia", b"minf", b"stbl", b"edts", b"udta"}


def iter_atoms(buf: bytes, start: int, end: int) -> Iterator[tuple[bytes, int, int]]:
    pos = start
    while pos + 8 <= end:
        size, typ = struct.unpack_from(">I4s", buf, pos)
        hdr = 8
        if size == 1:
            if pos + 16 > end:
                break
            size = struct.unpack_from(">Q", buf, pos + 8)[0]
            hdr = 16
        elif size == 0:
            size = end - pos
        if size < hdr or pos + size > end:
            break
        yield typ, pos + hdr, pos + size
        pos += size


def parse_video_track(buf: bytes, start: int, end: int) -> dict | None:
    timescale = 0
    duration_units = 0
    handler = b""
    codec = ""
    width = height = 0
    avc_profile = avc_level = None
    sample_sizes: list[int] = []
    stts_entries: list[tuple[int, int]] = []

    def walk(s: int, e: int) -> None:
        nonlocal timescale, duration_units, handler, codec, width, height, avc_profile, avc_level
        for typ, cs, ce in iter_atoms(buf, s, e):
            if typ in CONTAINERS:
                walk(cs, ce)
            elif typ == b"mdhd":
                ver = buf[cs]
                if ver == 0 and cs + 20 <= ce:
                    timescale, duration_units = struct.unpack_from(">II", buf, cs + 12)
                elif ver == 1 and cs + 32 <= ce:
                    timescale = struct.unpack_from(">I", buf, cs + 20)[0]
                    duration_units = struct.unpack_from(">Q", buf, cs + 24)[0]
            elif typ == b"hdlr" and cs + 12 <= ce:
                handler = buf[cs + 8:cs + 12]
            elif typ == b"stsd" and cs + 16 <= ce:
                # First sample entry
                esize, etyp = struct.unpack_from(">I4s", buf, cs + 8)
                codec = etyp.decode("ascii", errors="replace")
                if cs + 8 + 36 <= ce:
                    width, height = struct.unpack_from(">HH", buf, cs + 8 + 32)
                # Look for avcC inside entry
                for sub_t, sub_s, sub_e in iter_atoms(buf, cs + 8 + 86, min(ce, cs + 8 + esize)):
                    if sub_t == b"avcC" and sub_s + 4 <= sub_e:
                        avc_profile = buf[sub_s + 1]
                        avc_level = buf[sub_s + 3]
            elif typ == b"stsz" and cs + 12 <= ce:
                fixed, cnt = struct.unpack_from(">II", buf, cs + 4)
                if fixed:
                    sample_sizes.extend([fixed] * cnt)
                else:
                    for i in range(cnt):
                        if cs + 12 + i * 4 + 4 <= ce:
                            sample_sizes.append(struct.unpack_from(">I", buf, cs + 12 + i * 4)[0])
            elif typ == b"stts" and cs + 8 <= ce:
                cnt = struct.unpack_from(">I", buf, cs + 4)[0]
                for i in range(cnt):
                    if cs + 8 + i * 8 + 8 <= ce:
                        stts_entries.append(struct.unpack_from(">II", buf, cs + 8 + i * 8))

    walk(start, end)
    if handler != b"vide" or not sample_sizes or not timescale:
        return None

    dur_s = duration_units / timescale
    n_frames = len(sample_sizes)
    fps = n_frames / dur_s if dur_s > 0 else 0.0
    total_bits = sum(sample_sizes) * 8
    avg_mbps = (total_bits / dur_s) / 1_000_000.0 if dur_s > 0 else 0.0

    # Compute 1-second sliding window peak bitrate
    win = max(1, int(round(fps)))
    peak_bits = 0
    if len(sample_sizes) >= win:
        cur = sum(sample_sizes[:win])
        peak_bits = cur * 8
        for i in range(win, len(sample_sizes)):
            cur += sample_sizes[i] - sample_sizes[i - win]
            if cur * 8 > peak_bits:
                peak_bits = cur * 8
    else:
        peak_bits = total_bits
    peak_mbps = (peak_bits / (win / fps)) / 1_000_000.0 if fps > 0 else avg_mbps

    irregular_deltas = len(stts_entries) > 2
    return {
        "codec": codec,
        "avc_profile": avc_profile,
        "avc_level": (avc_level / 10.0) if avc_level else None,
        "resolution": f"{width}x{height}",
        "width": width,
        "height": height,
        "frames": n_frames,
        "duration_s": round(dur_s, 2),
        "fps": round(fps, 3),
        "avg_mbps": round(avg_mbps, 2),
        "peak_1s_mbps": round(peak_mbps, 2),
        "irregular_timing": irregular_deltas,
    }


def analyze_mp4(path: str) -> dict:
    # Read file (only need moov; for huge files seek top-level atoms without loading mdat!)
    fsize = os.path.getsize(path)
    moov_bytes = None
    with open(path, "rb") as f:
        pos = 0
        while pos + 8 <= fsize:
            f.seek(pos)
            hdr = f.read(8)
            if len(hdr) < 8:
                break
            size, typ = struct.unpack(">I4s", hdr)
            hlen = 8
            if size == 1:
                size = struct.unpack(">Q", f.read(8))[0]
                hlen = 16
            elif size == 0:
                size = fsize - pos
            if typ == b"moov":
                f.seek(pos)
                moov_bytes = f.read(size)
                break
            if size < hlen:
                break
            pos += size
    if not moov_bytes:
        return {"file": os.path.basename(path), "error": "moov atom not found"}
    for typ, cs, ce in iter_atoms(moov_bytes, 0, len(moov_bytes)):
        if typ == b"moov":
            for t2, s2, e2 in iter_atoms(moov_bytes, cs, ce):
                if t2 == b"trak":
                    info = parse_video_track(moov_bytes, s2, e2)
                    if info:
                        info["file"] = os.path.basename(path)
                        info["file_mb"] = round(fsize / (1024 * 1024), 2)
                        return info
    return {"file": os.path.basename(path), "error": "no video track found"}


def selftest() -> None:
    # Build a tiny synthetic MP4 moov in memory: 3840x2160, 30 fps, 60 frames @ 150 Mbps
    def atom(t: bytes, body: bytes) -> bytes:
        return struct.pack(">I4s", 8 + len(body), t) + body

    mdhd = struct.pack(">IIIIII", 0, 0, 0, 30000, 60000, 0)
    hdlr = b"\x00" * 8 + b"vide" + b"\x00" * 12
    avcc = atom(b"avcC", bytes([1, 100, 0, 51]))
    entry_body = b"\x00" * 24 + struct.pack(">HH", 3840, 2160) + b"\x00" * 50 + avcc
    stsd = struct.pack(">II", 0, 1) + atom(b"avc1", entry_body)
    frame_bytes = int(150_000_000 / 8 / 30)  # 625,000 B/frame
    stsz = struct.pack(">III", 0, frame_bytes, 60)
    stts = struct.pack(">IIII", 0, 1, 60, 1000)
    stbl = atom(b"stbl", atom(b"stsd", stsd) + atom(b"stsz", stsz) + atom(b"stts", stts))
    moov = atom(b"moov", atom(b"trak", atom(b"mdia", atom(b"mdhd", mdhd) + atom(b"hdlr", hdlr) + atom(b"minf", stbl))))
    info = parse_video_track(moov, 16, len(moov))
    assert info and info["width"] == 3840 and info["height"] == 2160
    assert abs(info["avg_mbps"] - 150.0) < 0.1 and info["avc_level"] == 5.1
    print(f"g95_verify_video selftest PASS ({info['resolution']} {info['fps']}fps {info['avg_mbps']} Mbps)")


def main() -> None:
    ap = argparse.ArgumentParser(description="Analyze G95 MP4/MOV video specs & actual bitrate")
    ap.add_argument("paths", nargs="*", help="MP4/MOV files or directories (e.g. E:\\DCIM)")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--json", dest="json_out", help="Optional JSON report path")
    args = ap.parse_args()

    if args.selftest:
        selftest()
        return
    files = []
    for p in args.paths:
        if os.path.isdir(p):
            for ext in ("*.MP4", "*.mp4", "*.MOV", "*.mov"):
                files.extend(glob.glob(os.path.join(p, "**", ext), recursive=True))
        else:
            files.append(p)
    files = sorted(set(files))
    results = [analyze_mp4(f) for f in files]
    for r in results:
        if "error" in r:
            print(f"[ERR] {r['file']}: {r['error']}")
        else:
            print(f"[OK]  {r['file']:16s} {r['resolution']:10s} {r['fps']:6.2f}fps  "
                  f"{r['duration_s']:6.2f}s  avg={r['avg_mbps']:6.2f} Mbps  "
                  f"peak1s={r['peak_1s_mbps']:6.2f} Mbps  {r['codec']} L{r['avc_level']}")
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(results, f, indent=2, ensure_ascii=False)


if __name__ == "__main__":
    main()
