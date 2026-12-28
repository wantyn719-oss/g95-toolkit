#!/usr/bin/env python3
"""Wait for the G95 SD card, then write the v13.16 per-LUT description set.

Only acts on a card whose existing G95LDR.BIN is one of the known G95 plugin
builds; never guesses. Uses g95_sdcard.py for every write (--keep semantics
implemented by cmd_write(keep=True)).

Writes:
  G95LDR.BIN  22d0f073…  (v13.16 names+desc)
  G95FONT.BIN 83e978d6…  (paired font)
  G95LUTS.BIN 326dffb4…  (mixed 24-slot pack, manifest metadata updated)
  G95NAMES.BIN 562611fd… (24 names + 24×3 per-LUT descriptions)

Exit codes: 0 written+verified, 2 timeout, 3 SHA mismatch.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import g95_sdcard as SD

EXPECT = {
    "G95LDR.BIN": "22d0f073f7a3d2521f7e0357d99656028708daafb6fd472fff47a02886118eb3",
    "G95FONT.BIN": "83e978d6342adfdd44529ab03e979472501a60da784dcc95cd464d1d295d6207",
    "G95LUTS.BIN": "314c60e3dc7328d44822fca039180021a87ac3235721ba9ab25203f6bed42f76",
    "G95NAMES.BIN": "562611fd67a452931e3ba9a0bc2cd04d19ef16db335a5aabdf93b8a429b3c6a2",
}
KNOWN_OLD_LDR = {
    "22d0f073f7a3d2521f7e0357d99656028708daafb6fd472fff47a02886118eb3",
    "001217f0",  # page-fix / prefix match below
    "2a465e05",  # v13.11 stable
}
SRC = {
    "G95LDR.BIN": os.path.join(ROOT, "g95-wizard/assets/G95LDR_NAMES.BIN"),
    "G95FONT.BIN": os.path.join(ROOT, "g95-wizard/assets/G95FONT_NAMES.BIN"),
    "G95LUTS.BIN": os.path.join(ROOT, "g95-wizard/out/v1316_desc_final/G95LUTS.BIN"),
    "G95NAMES.BIN": os.path.join(ROOT, "g95-wizard/out/v1316_desc_final/G95NAMES.BIN"),
}
LOG = os.path.join(ROOT, "research/evidence/card_write_2026-12-23_desc_final.json")
WAIT_SECONDS = 1800
STEP = 5


def log(msg: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} {msg}", flush=True)


def main() -> int:
    deadline = time.time() + WAIT_SECONDS
    while time.time() < deadline:
        cards = SD.find_cards()
        for root, info in cards:
            ldr = os.path.join(root, "G95LDR.BIN")
            if not os.path.isfile(ldr):
                continue
            old = SD.sha256(ldr)
            if not any(old == k or old.startswith(k) for k in KNOWN_OLD_LDR):
                log(f"skip {root}: G95LDR.BIN {old[:16]}… is not a known G95 build")
                continue
            log(f"found G95 card {root} (old LDR {old[:16]}…)")
            written = {}
            for name, src in SRC.items():
                if not os.path.isfile(src):
                    raise SystemExit(f"missing source: {src}")
                SD.cmd_write(src, name, True, root, True)
                written[name] = SD.sha256(os.path.join(root, name))
            ok = all(written[n] == EXPECT[n] for n in EXPECT)
            rec = {"date": time.strftime("%Y-%m-%d %H:%M:%S"), "card": root,
                   "old_ldr": old, "written": written, "expected": EXPECT,
                   "ok": ok,
                   "note": "v13.16 per-LUT descriptions (G95NAMES v2 + pack manifest)"}
            with open(LOG, "w", encoding="utf-8") as f:
                json.dump(rec, f, ensure_ascii=False, indent=2)
                f.write("\n")
            log(f"verified: {ok}; record {LOG}")
            return 0 if ok else 3
        time.sleep(STEP)
    log("timeout: no G95 card appeared")
    return 2


if __name__ == "__main__":
    sys.exit(main())
