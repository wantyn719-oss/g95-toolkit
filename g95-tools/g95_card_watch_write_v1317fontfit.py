#!/usr/bin/env python3
"""Wait for the G95 SD card, then write the v13.17 full-descender font set.

runs only for a card whose current G95LDR.BIN is a known G95 build; every write
goes through g95_sdcard.py with --keep semantics.
"""
from __future__ import annotations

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
    "G95FONT.BIN": "53d6ffe37747fcfe7faffc6976ff490526c3bbaab5271ba277a713b3b192ba41",
    "G95LUTS.BIN": "10b1ad1b0939035573b12b4759bb8c40c5ff4a13fe8002fc22500f3db3c50a10",
    "G95NAMES.BIN": "b14993847b5b81db39429d05dfb55191da47845db8b13e613cc282a1f8512091",
}
KNOWN_OLD_LDR = {
    "22d0f073f7a3d2521f7e0357d99656028708daafb6fd472fff47a02886118eb3",
    "001217f0",
    "2a465e05",
}
SRC = {
    "G95LDR.BIN": os.path.join(ROOT, "g95-wizard/assets/G95LDR_NAMES.BIN"),
    "G95FONT.BIN": os.path.join(ROOT, "g95-wizard/assets/G95FONT_NAMES.BIN"),
    "G95LUTS.BIN": os.path.join(ROOT, "g95-wizard/out/v1317_fontfit_final/G95LUTS.BIN"),
    "G95NAMES.BIN": os.path.join(ROOT, "g95-wizard/out/v1317_fontfit_final/G95NAMES.BIN"),
}
LOG = os.path.join(ROOT, "research/evidence/card_write_2026-12-23_fontfit.json")
WAIT_SECONDS = 3600
STEP = 5


def log(msg: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} {msg}", flush=True)


def main() -> int:
    deadline = time.time() + WAIT_SECONDS
    while time.time() < deadline:
        for root, _info in SD.find_cards():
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
                   "note": "v13.17 full descender g/p/q/y/j + Agfa lowercase name"}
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
