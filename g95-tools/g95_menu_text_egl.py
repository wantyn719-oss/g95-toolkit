#!/usr/bin/env python3
"""Resolve EGL entry points from the firmware's own export table.

Rule 10 (AGENTS.md 2.2) forbids taking a firmware function address from a
project constant: the address has to come from the firmware's name table and
the project constant is then checked *against* it.  postboot1 carries one:

    link 0x04BCB7BC, {char *name; void *func} pairs, 8 B each, terminated by a
    pair whose name word is 0.

The name is a NUL-terminated ASCII string in the same image.  Every entry is
checked here (name readable, starts with "egl", func word inside postboot1
code), so a shifted base or a changed layout fails loudly instead of producing
a plausible-looking wrong address.

The 2026-12-12 swap-hook note (research/map/g95-swap-hook-static.md sec. 4)
quoted eglWaitClient as 0x84911102.  That is eglWaitGL in this table; the
correct eglWaitClient is 0x8490F872 (name 0x04B5338A, func word 0x0490F873).
Calling eglWaitGL from the swap path is the drain bug that hung the camera, so
the resolver also reports the neighbours and the audit asserts they differ.
"""
from __future__ import annotations

import os
import struct

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POSTBOOT1 = os.path.join(BASE, "firmware/decoded/05_postboot1.bin")
POSTBOOT_LINK_BASE = 0x047F0000          # see g95_addr.POSTBOOT_LINK_BASE
POSTBOOT_RT_OFFSET = 0x80000000
EXPORT_TABLE = 0x04BCB7BC
MAX_ENTRIES = 128


def _load() -> bytes:
    with open(POSTBOOT1, "rb") as f:
        return f.read()


def table(image: bytes | None = None) -> list[tuple[str, int, int, int]]:
    """[(name, func_word, entry_link, name_link)] straight from the image."""
    d = _load() if image is None else image
    out: list[tuple[str, int, int, int]] = []
    for i in range(MAX_ENTRIES):
        entry = EXPORT_TABLE + i * 8
        off = entry - POSTBOOT_LINK_BASE
        name_link, func = struct.unpack_from("<II", d, off)
        if name_link == 0:
            assert func == 0, f"export table not terminated by a null pair: {func:#x}"
            break
        # The name must be a readable NUL-terminated ASCII string, and the
        # function word must be an address inside postboot1 (code or veneer).
        n_off = name_link - POSTBOOT_LINK_BASE
        assert 0 <= n_off < len(d), f"name pointer outside the image: {name_link:#x}"
        end = d.index(b"\0", n_off)
        name = d[n_off:end]
        assert name and all(0x20 <= c < 0x7F for c in name), \
            f"entry {i}: not a printable name: {name!r}"
        name = name.decode("ascii")
        assert name.startswith("egl"), f"entry {i}: unexpected name {name!r}"
        assert POSTBOOT_LINK_BASE <= (func & ~1) < 0x04F00000, \
            f"entry {i} ({name}): func outside postboot1: {func:#x}"
        out.append((name, func, entry, name_link))
    assert out, "empty EGL export table"
    names = [n for n, *_ in out]
    assert len(names) == len(set(names)), "duplicate names in the export table"
    return out


def func(name: str) -> tuple[int, int, int]:
    """(even Thumb entry, raw table word, name string link) for `name`."""
    for n, f, entry, name_link in table():
        if n == name:
            return f & ~1, f, name_link
    raise KeyError(name)


def runtime(name: str) -> int:
    entry, _, _ = func(name)
    return (entry + POSTBOOT_RT_OFFSET) & 0xFFFFFFFF


if __name__ == "__main__":
    rows = table()
    print(f"EGL export table @ {EXPORT_TABLE:#010x}: {len(rows)} entries")
    for n, f, entry, name_link in rows:
        star = " <== used" if n in ("eglWaitClient", "eglWaitGL") else ""
        print(f"  {entry:#010x}  {n:42s} name {name_link:#010x} "
              f"func {f:#010x} -> {f & ~1:#010x}{star}")
    print(f"eglWaitClient even entry {func('eglWaitClient')[0]:#010x} "
          f"runtime {runtime('eglWaitClient'):#010x}")
    print(f"eglWaitGL     even entry {func('eglWaitGL')[0]:#010x} "
          f"runtime {runtime('eglWaitGL'):#010x}")
    assert func("eglWaitClient")[0] != func("eglWaitGL")[0]
