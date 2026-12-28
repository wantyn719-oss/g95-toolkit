#!/usr/bin/env python3
"""Write the official MC381.upd rescue package to the camera SD card.

Why this exists: g95_sdcard.py writes in 1 MiB chunks; this card's exFAT
volume rejects that first chunk with EINVAL (a 64 KiB chunk write works).
This script is rescue-only: it writes the signed official package, verifies
its SHA-256, and removes only root *.bin/*.upd test images.

Usage:
  python g95_rescue_card.py                 # dry run, shows the card
  python g95_rescue_card.py --confirm       # write MC381.upd
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import os
import string
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(BASE, "firmware/official/MC381.upd")
EXPECT = "b9a1511d72765dcd7c31f964802a99b8e8e2d86ff6a333762af46b541d8f572c"
SYSTEM_MARKERS = frozenset({
    "$Recycle.Bin", "$RECYCLE.BIN", "Windows", "Users", "Program Files",
    "Program Files (x86)", "ProgramData", "Documents and Settings",
    "Recovery", "PerfLogs", "DumpStack.log",
    "hiberfil.sys", "pagefile.sys", "swapfile.sys",
})


def drive_type(root: str) -> int:
    return ctypes.windll.kernel32.GetDriveTypeW(root)


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def find_cards() -> list[str]:
    out = []
    for letter in string.ascii_uppercase:
        root = f"{letter}:/"
        if drive_type(root) != 2:
            continue
        try:
            names = set(os.listdir(root))
        except OSError:
            continue
        if names & SYSTEM_MARKERS:
            continue
        if "DCIM" in names or "PRIVATE" in names:
            out.append(root)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--confirm", action="store_true")
    ap.add_argument("--card", help="explicit drive root, e.g. F:/")
    a = ap.parse_args()
    cards = [a.card] if a.card else find_cards()
    if len(cards) != 1:
        raise SystemExit(f"expected exactly one camera card, found {cards}")
    root = cards[0]
    if not root.endswith("/"):
        root += "/"
    src_sha = sha256(SRC)
    print(f"card   : {root}")
    print(f"contents: {sorted(os.listdir(root))}")
    print(f"source : {SRC} ({os.path.getsize(SRC):,} B)")
    print(f"sha256 : {src_sha}")
    if src_sha != EXPECT:
        raise SystemExit("rescue source SHA mismatch; refusing")
    if not a.confirm:
        print("\nDRY RUN - pass --confirm to write MC381.upd")
        return
    for n in list(os.listdir(root)):
        if n.lower().endswith((".bin", ".upd")):
            os.remove(root + n)
            print("removed", n)
    tmp = root + "MC381.upd.NEW"
    with open(SRC, "rb") as f, open(tmp, "wb") as g:
        while True:
            c = f.read(64 * 1024)          # 64 KiB: the card's working size
            if not c:
                break
            g.write(c)
        g.flush()
        os.fsync(g.fileno())
    if sha256(tmp) != EXPECT:
        os.remove(tmp)
        raise SystemExit("written copy SHA mismatch; card NOT usable")
    os.replace(tmp, root + "MC381.upd")
    print(f"\nwrote {root}MC381.upd  ({os.path.getsize(root + 'MC381.upd'):,} B)")
    print(f"sha256 : {sha256(root + 'MC381.upd')}")
    print("Rescue: card in camera -> power off -> Playback -> confirm -> wait.")
    print("Fallback: drive dial self-timer + hold DISP+AF/AE LOCK at power-on.")


if __name__ == "__main__":
    main()
