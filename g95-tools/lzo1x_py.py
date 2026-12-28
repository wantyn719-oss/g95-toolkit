#!/usr/bin/env python3
"""Minimal LZO1X decompressor (pure Python, safe bounds).

Ported from Linux lib/lzo/lzo1x_decompress_safe.c (state machine, not the
simplified variant). Used only to read G95 rootfs1 squashfs LZO offline.
Raises ValueError on malformed input; never writes past the output.
"""
from __future__ import annotations

_LAST = b""


def decompress(src: bytes, out_len: int | None = None, trace=None) -> bytes:
    ip = 0
    n = len(src)
    out = bytearray()
    state = 0

    def tr(kind: str, pos: int, tok: int) -> None:
        if trace is not None:
            trace.append((kind, pos, tok, len(out)))

    def need(k: int = 1) -> None:
        if ip + k > n:
            raise ValueError(f"LZO truncated at {ip:#x}, need {k}")

    def lit(count: int) -> None:
        nonlocal ip
        if count < 0 or ip + count > n:
            raise ValueError(f"LZO literal overrun at {ip:#x} ({count})")
        out.extend(src[ip:ip + count])
        ip += count

    def match(pos: int, count: int) -> None:
        if pos < 0 or pos >= len(out):
            global _LAST
            _LAST = bytes(out)
            raise ValueError(f"LZO bad match {pos} at out {len(out)}")
        for _ in range(count):
            out.append(out[pos])
            pos += 1

    def match_next(next_count: int) -> None:
        nonlocal state
        state = next_count
        lit(next_count)

    if n < 3:
        raise ValueError("LZO input too short")

    bitstream_version = 0
    if n >= 5 and src[0] == 17:
        bitstream_version = src[1]
        ip = 2

    if ip < n and src[ip] > 17:
        t = src[ip] - 17
        ip += 1
        if t < 4:
            match_next(t)
        else:
            lit(t)
            state = 4

    while True:
        need(1)
        t = src[ip]
        ip += 1
        tr("token", ip - 1, t)

        if t < 16:
            if state == 0:
                if t == 0:
                    count = 0
                    while True:
                        need(1)
                        if src[ip] != 0:
                            break
                        count += 255
                        ip += 1
                    t += count + 15 + src[ip]
                    ip += 1
                t += 3
                lit(t)
                state = 4
                continue
            elif state != 4:
                next_count = t & 3
                need(1)
                pos = len(out) - 1 - (t >> 2) - (src[ip] << 2)
                ip += 1
                match(pos, 2)
                match_next(next_count)
                continue
            else:
                next_count = t & 3
                need(1)
                pos = len(out) - (1 + 0x800) - (t >> 2) - (src[ip] << 2)
                ip += 1
                match(pos, 3)
                match_next(next_count)
                continue

        elif t >= 64:
            next_count = t & 3
            need(1)
            pos = len(out) - 1 - ((t >> 2) & 7) - (src[ip] << 3)
            ip += 1
            match(pos, (t >> 5) + 1)
            match_next(next_count)
            continue

        elif t >= 32:
            t = (t & 31) + 2
            if t == 2:
                count = 0
                while True:
                    need(1)
                    if src[ip] != 0:
                        break
                    count += 255
                    ip += 1
                t += count + 31 + src[ip]
                ip += 1
            need(2)
            next_count = src[ip] | (src[ip + 1] << 8)
            ip += 2
            pos = len(out) - 1 - (next_count >> 2)
            match(pos, t)
            match_next(next_count & 3)
            continue

        else:  # 16 <= t < 32
            need(2)
            next_count = src[ip] | (src[ip + 1] << 8)
            pos = len(out) - ((t & 8) << 11)
            t = (t & 7) + 2
            if t == 2:
                count = 0
                while True:
                    need(1)
                    if src[ip] != 0:
                        break
                    count += 255
                    ip += 1
                t += count + 7 + src[ip]
                ip += 1
                need(2)
                next_count = src[ip] | (src[ip + 1] << 8)
            ip += 2
            pos -= next_count >> 2
            next_count &= 3
            if pos == len(out):
                break
            pos -= 0x4000
            match(pos, t)
            match_next(next_count)
            continue

    if out_len is not None and len(out) != out_len:
        raise ValueError(f"LZO output {len(out)} != expected {out_len}")
    return bytes(out)
