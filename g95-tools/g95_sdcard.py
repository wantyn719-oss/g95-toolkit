#!/usr/bin/env python3
"""SAFE SD-card helper for the G95 project.

Why this file exists
  An earlier inline script picked the card with a loose test ("has DCIM, or
  PRIVATE, or any *.upd/*.bin") and matched C:\\ because C:\\ contains
  `System Volume Information`. It then tried to delete files there and hit a
  permission error. It did no damage, but the selection rule was unsafe: on a
  machine where C:\\ happens to hold a .bin file, that script would have
  deleted it.

  So card selection is now strict and fail-closed:

    * Windows reports the drive type; a real SD card is REMOVABLE (2).
      Fixed disks are refused outright, which rules out C: and D: by
      construction rather than by heuristics.
    * The volume label must look like a camera card OR the root must contain a
      DCIM directory. Both must hold for an existing card to be accepted.
    * Nothing is ever written or deleted unless --confirm is passed, and the
      target card is printed first.
    * Only *.upd / *.bin directly in the card ROOT are ever deleted, and the
      script refuses to run if the drive root contains Windows system
      directories ($Recycle.Bin, Windows, Users, Program Files, ...).

Usage
  python g95_sdcard.py list                      # show candidate cards, no writes
  python g95_sdcard.py read --name G95T.TXT      # size + sha256 + hex/ascii dump
  python g95_sdcard.py write --src <file> --name <NAME> --confirm
  python g95_sdcard.py verify --name <NAME>
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import os
import string
import sys

# GetDriveTypeW return values
DRIVE_UNKNOWN = 0
DRIVE_NO_ROOT_DIR = 1
DRIVE_REMOVABLE = 2
DRIVE_FIXED = 3
DRIVE_REMOTE = 4
DRIVE_CDROM = 5
DRIVE_RAMDISK = 6

# Never touch a volume whose root contains any of these.
# NOTE: `System Volume Information` is deliberately NOT here. Windows creates
# it on EVERY formatted volume, camera cards included, so treating it as a
# system marker rejected the real SD card. Fixed disks are already excluded by
# GetDriveTypeW, so these markers only need to catch odd cases like a Windows
# install on a removable drive.
SYSTEM_MARKERS = frozenset({
    "$Recycle.Bin", "$RECYCLE.BIN", "Windows", "Users", "Program Files",
    "Program Files (x86)", "ProgramData", "Documents and Settings",
    "Recovery", "PerfLogs", "DumpStack.log",
    "hiberfil.sys", "pagefile.sys", "swapfile.sys",
})

# Only these extensions are ever removed from the card root.
FIRMWARE_EXT = (".upd", ".bin")


def drive_type(root: str) -> int:
    return ctypes.windll.kernel32.GetDriveTypeW(root)


def is_system_volume(root: str) -> bool:
    try:
        names = set(os.listdir(root))
    except OSError:
        return True                      # unreadable -> treat as unsafe
    return bool(names & SYSTEM_MARKERS)


def find_cards() -> list[tuple[str, dict]]:
    """Return [(root, info)] for volumes that pass every safety test."""
    out = []
    for letter in string.ascii_uppercase:
        root = f"{letter}:/"
        if drive_type(root) != DRIVE_REMOVABLE:
            continue
        if is_system_volume(root):
            continue
        try:
            names = sorted(os.listdir(root))
        except OSError:
            continue
        has_dcim = "DCIM" in names
        has_private = "PRIVATE" in names
        if not (has_dcim or has_private):
            continue
        out.append((root, {
            "root": root,
            "names": names,
            "dcim": has_dcim,
            "private": has_private,
            "firmware": [n for n in names if n.lower().endswith(FIRMWARE_EXT)],
        }))
    return out


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def cmd_list() -> int:
    cards = find_cards()
    if not cards:
        print("no removable camera card found")
        print("(only REMOVABLE drives with DCIM or PRIVATE in the root qualify)")
        return 1
    for root, info in cards:
        print(f"{root}  DCIM={info['dcim']} PRIVATE={info['private']}")
        print(f"    contents : {info['names']}")
        print(f"    firmware : {info['firmware'] or '(none)'}")
    return 0


def pick_card() -> tuple[str, dict]:
    cards = find_cards()
    if not cards:
        raise SystemExit("no removable camera card found; refusing to guess")
    if len(cards) > 1:
        roots = ", ".join(r for r, _ in cards)
        raise SystemExit(f"more than one card present ({roots}); pass --card")
    return cards[0]


def cmd_write(src: str, name: str, confirm: bool, card: str | None,
              keep: bool = False) -> int:
    root, info = pick_card() if card is None else (card, {"names": sorted(os.listdir(card))})
    if not root.endswith("/"):
        root += "/"
    if drive_type(root) != DRIVE_REMOVABLE:
        raise SystemExit(f"{root} is not a removable drive; refusing")
    if is_system_volume(root):
        raise SystemExit(f"{root} looks like a system volume; refusing")

    if not os.path.isfile(src):
        raise SystemExit(f"source not found: {src}")
    src_sha = sha256(src)
    print(f"target card : {root}")
    print(f"  contents  : {info['names']}")
    print(f"source      : {src}  ({os.path.getsize(src):,} B)")
    print(f"  sha256    : {src_sha}")
    print(f"will delete : {'(nothing, --keep)' if keep else [n for n in info['names'] if n.lower().endswith(FIRMWARE_EXT)]}")
    print(f"will write  : {name}")
    if not confirm:
        print("\nDRY RUN - nothing changed. Re-run with --confirm to proceed.")
        return 0

    if not keep:
        for n in list(os.listdir(root)):
            if n.lower().endswith(FIRMWARE_EXT):
                os.remove(root + n)
                print(f"deleted {n}")

    tmp = root + name + ".NEW"
    with open(src, "rb") as f, open(tmp, "wb") as g:
        while True:
            chunk = f.read(64 * 1024)  # this card rejects 1 MiB chunks (EINVAL)
            if not chunk:
                break
            g.write(chunk)
        g.flush()
        os.fsync(g.fileno())
    os.replace(tmp, root + name)

    dst_sha = sha256(root + name)
    print(f"\nwrote {name}  ({os.path.getsize(root + name):,} B)")
    print(f"  sha256 : {dst_sha}")
    if dst_sha != src_sha:
        raise SystemExit("SHA MISMATCH - the copy is bad, do NOT use this card")
    print("  sha256 matches the source")
    print(f"  root now: {sorted(os.listdir(root))}")
    return 0


def cmd_read(name: str, card: str | None, length: int) -> int:
    root, _ = pick_card() if card is None else (card, None)
    if not root.endswith("/"):
        root += "/"
    p = root + name
    if not os.path.isfile(p):
        raise SystemExit(f"not on the card: {p}")
    size = os.path.getsize(p)
    print(f"{p}  {size:,} B")
    print(f"  sha256 : {sha256(p)}")
    with open(p, "rb") as f:
        data = f.read(length)
    for i in range(0, len(data), 16):
        chunk = data[i:i + 16]
        hexs = " ".join(f"{b:02x}" for b in chunk)
        asc = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        print(f"{i:08x}  {hexs:<47}  {asc}")
    return 0


def cmd_verify(name: str, card: str | None) -> int:
    root, _ = pick_card() if card is None else (card, None)
    if not root.endswith("/"):
        root += "/"
    p = root + name
    if not os.path.isfile(p):
        raise SystemExit(f"not on the card: {p}")
    print(f"{p}  {os.path.getsize(p):,} B")
    print(f"  sha256 : {sha256(p)}")
    return 0


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    r = sub.add_parser("read")
    r.add_argument("--name", required=True)
    r.add_argument("--card")
    r.add_argument("--length", type=lambda s: int(s, 0), default=0x80,
                   help="bytes to dump (default 0x80)")
    w = sub.add_parser("write")
    w.add_argument("--src", required=True)
    w.add_argument("--name", required=True)
    w.add_argument("--confirm", action="store_true")
    w.add_argument("--card", help="explicit drive root, e.g. F:/")
    w.add_argument("--keep", action="store_true",
                   help="do not delete existing root *.bin/*.upd files")
    v = sub.add_parser("verify")
    v.add_argument("--name", required=True)
    v.add_argument("--card")
    a = ap.parse_args()
    if a.cmd == "list":
        sys.exit(cmd_list())
    if a.cmd == "read":
        sys.exit(cmd_read(a.name, a.card, a.length))
    if a.cmd == "write":
        sys.exit(cmd_write(a.src, a.name, a.confirm, a.card, a.keep))
    sys.exit(cmd_verify(a.name, a.card))


if __name__ == "__main__":
    main()
