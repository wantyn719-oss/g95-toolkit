#!/usr/bin/env python3
"""Static audit of the G95 LUT selector + Playback-toggle plugin.

Checks the G95P header/CRC, the reused selector installer/log, the new site1
trampoline target (stub at 0x847D0600), the stock save/restore stub, the UI
event trampoline (0x6D101 -> flag), and the entry wrapper's two external BLs.
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import sys
import zlib

from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_lut_toggle_build as B                                  # noqa: E402

MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)


def insns(code: bytes, base: int):
    return [(i.mnemonic.replace(".w", ""), i.op_str)
            for i in MD.disasm(code, base)]


def bls(code: bytes, base: int):
    return [(i.address, int(i.op_str.lstrip("#"), 16))
            for i in MD.disasm(code, base) if i.mnemonic == "bl"]


def main() -> None:
    blob = open(B.OUT, "rb").read()
    magic, ver, hsize, fsize, entry, load, crc, api, flags = \
        struct.unpack_from("<4sHHIIIIII", blob, 0)
    assert magic == b"G95P", magic
    assert ver == 1 and hsize == 0x20, (ver, hsize)
    assert fsize == len(blob), (fsize, len(blob))
    assert entry == B.WRAP_OFF, hex(entry)
    assert entry % 2 == 0 and 0x20 <= entry < fsize
    assert load == B.PLUGIN_LOAD, (hex(load), hex(B.PLUGIN_LOAD))
    assert api == 1 and flags & 1, (api, flags)

    zeroed = bytearray(blob)
    struct.pack_into("<I", zeroed, 0x14, 0)
    table_crc = zlib.crc32(bytes(zeroed)) & 0xFFFFFFFF
    assert table_crc == crc, (hex(table_crc), hex(crc))
    sha = hashlib.sha256(blob).hexdigest()
    print(f"G95P header OK: size={fsize:#x} entry={entry:#x} "
          f"crc={crc:#010x} sha={sha}")

    rep = json.load(open(B.REPORT, encoding="utf-8"))
    assert rep["sha256"] == sha, "report is stale"
    assert rep["entry"] == hex(B.WRAP_OFF), rep["entry"]
    assert rep["ui_hook_va"] == hex(B.EVT_HOOK_VA), rep["ui_hook_va"]
    assert rep["trigger_type"] == hex(B.TG_TRIGGER), rep["trigger_type"]

    # ---- reused selector installer ----
    inst = blob[B.INST_OFF:B.INST_OFF + rep["lengths"]["selector_inst"]]
    ib = B.PLUGIN_LOAD + B.INST_OFF
    ext = [t for _, t in bls(inst, ib) if not (ib <= t < ib + len(inst))]
    want = [B.S.FS_PARSE, B.S.FS_OPEN, B.S.FS_READ, B.S.FS_CLOSE,
            B.SYNC_VA, B.LOG_VA]
    assert ext == want, [hex(t) for t in ext]
    local = [t for _, t in bls(inst, ib) if ib <= t < ib + len(inst)]
    assert len(local) == 12 and len(set(local)) == 1, [hex(t) for t in local]
    first = list(MD.disasm(blob[local[0] - B.PLUGIN_LOAD:], local[0]))
    assert first and first[0].mnemonic == "cmp" and first[0].op_str == "r1, #0xa"
    print(f"selector installer BLs OK: {len(ext)} external, "
          f"{len(local)} local -> {local[0]:#x}")

    logfn = blob[B.LOG_OFF:B.LOG_OFF + rep["lengths"]["selector_log"]]
    lb = B.PLUGIN_LOAD + B.LOG_OFF
    lext = [t for _, t in bls(logfn, lb) if not (lb <= t < lb + len(logfn))]
    assert lext == [B.S.FS_PARSE, B.S.FS_OPEN, B.S.FS_WRITE,
                    B.S.FS_CLOSE, B.S.FS_FLUSH], [hex(t) for t in lext]
    print(f"selector log BLs OK: {len(lext)} exact entries")

    # ---- selector trampoline: must call the new stub and the original ----
    tramp = blob[B.TRAMP_OFF:B.TRAMP_OFF + rep["lengths"]["selector_tramp"]]
    tt = insns(tramp, B.S.TRAMP_VA)
    assert ("movw", "ip, #0x601") in tt, tt
    assert ("movt", "ip, #0x847d") in tt, tt
    assert ("blx", "ip") in tt, tt
    assert ("b.w", f"#0x{B.S.ORIG_RT:#x}".replace("0x0x", "0x")) in tt or \
           any(m == "b" and o == f"#{B.S.ORIG_RT:#x}" for m, o in tt), tt
    print(f"selector trampoline OK: -> stub {B.STUB_VA:#x}, "
          f"then {B.S.ORIG_RT:#x}")

    # ---- toggle stub: stock save/restore + custom write ----
    stub = blob[B.STUB_OFF:B.STUB_OFF + rep["lengths"]["stub"]]
    st = insns(stub, B.STUB_VA)
    for need in (("mov", "r4, r0"),
                 ("movw", "r2, #0x2de"),
                 ("ldr", "r3, [r0], #4"), ("str", "r3, [r1], #4"),
                 ("ldr", "r3, [r1], #4"), ("str", "r3, [r0], #4"),
                 ("movs", f"r1, #{B.S.LUT_FLAGS}"),
                 ("strb", "r1, [r4, #4]"),
                 ("movs", "r1, #7"), ("str", "r1, [r4, #8]"),
                 ("movw", "r3, #1"), ("movt", "r3, #0x4c00"),
                 ("movw", "r3, #0x5800"), ("movt", "r3, #0x4c33")):
        assert need in st, (need, st)
    assert sum(1 for m, o in st if m == "movw" and o == "r2, #0x2de") == 2, st
    print(f"stub OK: 0x{B.STOCK_BYTES:x} stock save/restore + "
          f"flags={B.S.LUT_FLAGS} mode=7")

    # ---- UI event trampoline ----
    evt = blob[B.EVT_TRAMP_OFF:
               B.EVT_TRAMP_OFF + rep["lengths"]["ui_tramp"]]
    et = insns(evt, B.EVT_TRAMP_VA)
    for need in (("ldr", "r2, [r1, #8]"),
                 ("movw", "r0, #0xd101"), ("movt", "r0, #6"),
                 ("eors", "r0, r0, #1"),
                 ("ldr", "r1, [sp, #0x20]"),
                 ("movs", "r2, #0x14"),
                 ("pop", "{r0, r3, pc}")):
        assert need in et, (need, et)
    print(f"UI trampoline OK: type {B.TG_TRIGGER:#x} -> INIT/FLAG toggle")

    # ---- entry wrapper ----
    wrap = blob[B.WRAP_OFF:B.WRAP_OFF + rep["lengths"]["wrap"]]
    wb = B.WRAP_VA
    wext = [t for _, t in bls(wrap, wb) if not (wb <= t < wb + len(wrap))]
    assert wext == [B.INST_VA, B.EVT_SYNC_VA], [hex(t) for t in wext]
    wt = insns(wrap, wb)
    for need in (("movw", f"r1, #{B.TG_MAGIC_VAL & 0xFFFF:#x}"),
                 ("movt", f"r1, #{B.TG_MAGIC_VAL >> 16:#x}"),
                 ("movw", "r1, #0x9905"), ("movt", "r1, #0x2214"),
                 ("movs", "r0, #0x18")):
        assert need in wt, (need, wt)
    print(f"wrapper OK: selector BL + UI hook BL + state init "
          f"({len(wext)} external BLs)")

    # ---- UI/cache sync ----
    sync = blob[B.EVT_SYNC_OFF:
                B.EVT_SYNC_OFF + rep["lengths"]["ui_sync"]]
    sy = insns(sync, B.EVT_SYNC_VA)
    assert sum(1 for m, o in sy if m == "blx" and o == "ip") == 6, sy
    assert sy.count(("movw", "ip, #0xaffc")) == 5, sy
    assert ("movw", "ip, #0x5e0") in sy, sy
    print("UI sync OK: plugin + both trampolines + both hooks + helper")

    # ---- literal paths ----
    p = B.PATH_OFF
    assert blob[p:p + len(B.S.PATH_LUT)] == B.S.PATH_LUT
    q = p + len(B.S.PATH_LUT)
    assert blob[q:q + len(B.S.PATH_LOG)] == B.S.PATH_LOG
    print("paths OK: A:\\G95LUT.BIN, A:\\G95LOG.TXT")

    # ---- layout ----
    layout = rep["layout"]
    ends = [
        (B.INST_OFF, B.INST_OFF + rep["lengths"]["selector_inst"], B.LOG_OFF),
        (B.LOG_OFF, B.LOG_OFF + rep["lengths"]["selector_log"], B.SYNC_OFF),
        (B.SYNC_OFF, B.SYNC_OFF + rep["lengths"]["selector_sync"], B.TRAMP_OFF),
        (B.TRAMP_OFF, B.TRAMP_OFF + rep["lengths"]["selector_tramp"], B.PATH_OFF),
        (B.PATH_OFF, q + len(B.S.PATH_LOG), B.HELPER_OFF),
        (B.HELPER_OFF, B.HELPER_OFF + rep["lengths"]["helper"], B.STUB_OFF),
        (B.STUB_OFF, B.STUB_OFF + rep["lengths"]["stub"], B.EVT_TRAMP_OFF),
        (B.EVT_TRAMP_OFF, B.EVT_TRAMP_OFF + rep["lengths"]["ui_tramp"],
         B.WRAP_OFF),
        (B.WRAP_OFF, B.WRAP_OFF + rep["lengths"]["wrap"], B.EVT_SYNC_OFF),
        (B.EVT_SYNC_OFF, B.EVT_SYNC_OFF + rep["lengths"]["ui_sync"],
         B.PLUGIN_SIZE),
    ]
    for start, end, limit in ends:
        assert start < end <= limit, (hex(start), hex(end), hex(limit))
    assert layout["stub"] == "0x600" and layout["wrap"] == "0x840", layout
    print("layout OK: no overlaps, entry wrapper at 0x840")
    print("LUT TOGGLE STATIC AUDIT PASS")


if __name__ == "__main__":
    main()
