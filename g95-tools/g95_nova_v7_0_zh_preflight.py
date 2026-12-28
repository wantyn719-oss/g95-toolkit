#!/usr/bin/env python3
"""End-to-End Preflight Gate for G95 NOVA v7.0 ZH (Rule 14 + Rule 15)."""
from __future__ import annotations

import json
import os
import struct
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_nova_v7_0_zh_build as V70                              # noqa: E402

PY = sys.executable


def check(name: str, ok: bool, detail: str = "") -> bool:
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f" ({detail})" if detail else ""))
    return ok


def main() -> None:
    prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    pb1 = open(os.path.join(BASE, "firmware/decoded/05_postboot1.bin"), "rb").read()
    pb2 = open(os.path.join(BASE, "firmware/decoded/06_postboot2.bin"), "rb").read()
    rep = json.load(open(V70.REPORT, encoding="utf-8"))

    results = []
    # 1. Verify g95_addr_lint on v7.0 scripts
    r_lint = subprocess.run([PY, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
                             "g95-tools/g95_nova_v7_0_zh_build.py",
                             "g95-tools/g95_nova_v7_0_zh_audit.py",
                             "g95-tools/g95_nova_v7_0_zh_sim.py"],
                            cwd=BASE, capture_output=True, text=True)
    results.append(check("g95_addr_lint v7.0 scripts", r_lint.returncode == 0, r_lint.stdout.strip().splitlines()[-1] if r_lint.stdout else ""))

    # 2. Verify all 5 firmware hook original words in real decoded binaries
    def prog_w32(rt: int) -> int:
        lk = A.runtime_to_program_link(rt)
        return struct.unpack_from("<I", prog, lk - A.PROGRAM_LINK_BASE)[0]

    def pb1_w32(rt: int) -> int:
        return struct.unpack_from("<I", pb1, rt - A.POSTBOOT_RT_BASE)[0]

    def pb2_w16(rt: int) -> int:
        return struct.unpack_from("<H", pb2, rt - 0x84C30000)[0]

    results.append(check("KEY_SITE orig in 03_program.bin", prog_w32(V70.KEY_SITE) == V70.KEY_ORIG))
    results.append(check("LIVE_HOOK orig in 03_program.bin", prog_w32(V70.LIVE_HOOK) == V70.LIVE_ORIG))
    results.append(check("STILL_HOOK orig in 03_program.bin", prog_w32(V70.STILL_HOOK) == V70.STILL_ORIG))
    results.append(check("VIS_SITE orig in 03_program.bin", prog_w32(V70.VIS_SITE) == V70.VIS_ORIG))
    results.append(check("FUNNEL_SITE orig in 05_postboot1.bin", pb1_w32(V70.FUNNEL_SITE) == V70.FUNNEL_ORIG))
    results.append(check("REC_LIMIT_SITE orig in 06_postboot2.bin", pb2_w16(V70.REC_LIMIT_SITE) == V70.REC_LIMIT_ORIG))

    # 3. Verify G95 RTOS entry prologues in real 03_program.bin
    acre_hw = struct.unpack_from("<H", prog, A.runtime_to_program_link(V70.ACRE_TSK & ~1) - A.PROGRAM_LINK_BASE)[0]
    dly_hw = struct.unpack_from("<H", prog, A.runtime_to_program_link(V70.DLY_TSK & ~1) - A.PROGRAM_LINK_BASE)[0]
    results.append(check("ACRE_TSK push.w prologue in 03_program.bin", acre_hw == 0xE92D, hex(acre_hw)))
    results.append(check("DLY_TSK push.w prologue in 03_program.bin", dly_hw == 0xE92D, hex(dly_hw)))

    # 4. Run audit + sim
    r_aud = subprocess.run([PY, os.path.join(BASE, "g95-tools/g95_nova_v7_0_zh_audit.py")], cwd=BASE, capture_output=True, text=True)
    results.append(check("Binary Contract Audit", r_aud.returncode == 0, r_aud.stdout.strip()))
    r_sim = subprocess.run([PY, os.path.join(BASE, "g95-tools/g95_nova_v7_0_zh_sim.py")], cwd=BASE, capture_output=True, text=True)
    results.append(check("Unicorn Hardware Sim", r_sim.returncode == 0, r_sim.stdout.strip().splitlines()[-1] if r_sim.stdout else r_sim.stderr.strip()))

    # 5. Verify preview PNGs generated
    for fn in ("preview_saving_v70.png", "preview_saved_v70.png"):
        p = os.path.join(V70.OUT_DIR, fn)
        results.append(check(f"WYSIWYG PNG {fn}", os.path.isfile(p) and os.path.getsize(p) > 5000))

    passed = sum(results)
    total = len(results)
    print(f"\nPREFLIGHT RESULT: {passed}/{total} PASS")
    if passed != total:
        sys.exit(1)


if __name__ == "__main__":
    main()
