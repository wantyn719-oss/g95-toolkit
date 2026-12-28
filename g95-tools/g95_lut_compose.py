#!/usr/bin/env python3
"""Python port of NOVA's lutc.c maths (software table composition).

Ported from third_party/repos/nova/developer/src/lutc.c (GX80). It is a *software*
model: the 9x9x9 table has 6-bit outputs and 8-bit input codes with lattice
nodes at 0,32,...,224,255 (the last cell is 31 codes wide). The G95 hardware's
input lattice/axis mapping is NOT assumed here; Strength (a per-node linear
blend toward identity) is safe, while replaying compose() on the hardware
still needs the G95 lattice confirmed.

Self-test: strength 0 == identity, strength 100 == table, compose(identity,
table) == table, and compose(table, identity) is within 1 LSB of the table
(the same tolerance as NOVA's test/lut/compose_check.py).
"""
from __future__ import annotations

import random


def identity() -> bytearray:
    out = bytearray(9 * 9 * 9 * 3)
    i = 0
    for iy in range(9):
        for ib in range(9):
            for ir in range(9):
                out[i] = min(iy * 8, 63)
                out[i + 1] = min(ib * 8, 63)
                out[i + 2] = min(ir * 8, 63)
                i += 3
    return out


def _cell(q8: int) -> tuple[int, int]:
    if q8 <= 0:
        return 0, 0
    if q8 >= 255 << 8:
        return 7, 256
    if q8 >= 224 << 8:
        f2 = (q8 - (224 << 8)) // 31
        return 7, 256 if f2 > 256 else f2
    return q8 >> 13, (q8 & ((32 << 8) - 1)) >> 5


def sample(t: bytes | bytearray, yq8: int, cbq8: int, crq8: int) -> list[int]:
    fy = fb = fr = 0
    ky, fy = _cell(yq8)
    kb, fb = _cell(cbq8)
    kr, fr = _cell(crq8)
    out = [0, 0, 0]
    for c in range(3):
        acc = 0
        for a in range(2):
            for b in range(2):
                for d in range(2):
                    w = (fy if a else 256 - fy) * (fb if b else 256 - fb) * (fr if d else 256 - fr)
                    if w:
                        acc += w * t[(((ky + a) * 9 + kb + b) * 9 + kr + d) * 3 + c]
        out[c] = (acc + (1 << 15)) >> 16
    return out


def code_q8(v: int) -> int:
    return v << 10 if v <= 56 else (224 << 8) + (v - 56) * 31 * 256 // 7


def q8_code(q8v: int) -> int:
    c = (q8v * 4 + 128) >> 8 if q8v <= 56 << 8 else \
        224 + ((q8v - (56 << 8)) * 31 // 7 + 128) // 256
    return 0 if c < 0 else 255 if c > 255 else c


def _div100(v: int) -> int:
    # C integer division truncates toward zero
    return v // 100 if v >= 0 else -((-v) // 100)


def compose(a: bytes | bytearray, b: bytes | bytearray) -> bytes:
    out = bytearray(2187)
    for i in range(729):
        e = a[3 * i:3 * i + 3]
        o = sample(b, code_q8(e[0]), code_q8(e[1]), code_q8(e[2]))
        for c in range(3):
            v = (o[c] + 128) >> 8
            out[3 * i + c] = 0 if v < 0 else 63 if v > 63 else v
    return bytes(out)


def blend(base: bytes | bytearray, src: bytes | bytearray, s: int) -> bytes:
    s = 0 if s < 0 else 100 if s > 100 else s
    out = bytearray(2187)
    for i in range(2187):
        t, v = base[i], base[i] * 100 + (src[i] - base[i]) * s
        v = _div100(v + (50 if v >= 0 else -50))
        out[i] = 0 if v < 0 else 63 if v > 63 else v
    return bytes(out)


def strength(src: bytes | bytearray, s: int) -> bytes:
    s = 0 if s < 0 else 100 if s > 100 else s
    out = bytearray(2187)
    i = 0
    for iy in range(9):
        for ib in range(9):
            for ir in range(9):
                ident = (min(iy * 8, 63), min(ib * 8, 63), min(ir * 8, 63))
                for c in range(3):
                    t = ident[c]
                    v = t * 100 + (src[i + c] - t) * s
                    v = _div100(v + (50 if v >= 0 else -50))
                    out[i + c] = 0 if v < 0 else 63 if v > 63 else v
                i += 3
    return bytes(out)


def apply_ycc(t: bytes | bytearray, y: int, cb: int, cr: int) -> tuple[int, int, int]:
    o = sample(t, y << 8, cb << 8, cr << 8)
    return q8_code(o[0]), q8_code(o[1]), q8_code(o[2])


def _test() -> None:
    idt = bytes(identity())
    rnd = random.Random(1234)
    tab = bytes(rnd.randrange(64) for _ in range(2187))
    assert strength(tab, 0) == idt, "strength 0 != identity"
    assert strength(tab, 100) == tab, "strength 100 != table"
    assert compose(idt, tab) == tab, "compose(identity, table) != table"
    ci = compose(tab, idt)
    diffs = [abs(ci[i] - tab[i]) for i in range(2187)]
    assert max(diffs) <= 1, max(diffs)
    print(f"compose/strength identity laws OK: strength 0/100 exact, "
          f"compose(id,t) exact, compose(t,id) max diff {max(diffs)}")
    print("LUT COMPOSE SELF-TEST PASS")


if __name__ == "__main__":
    _test()
