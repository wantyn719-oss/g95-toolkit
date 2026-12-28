#!/usr/bin/env python3
"""Static + static-evidence audit of selector v2 (live + still hooks).

Verifies the plugin and the firmware bytes that justify the second hook:
  0x041DC506  bl  0x041DBB78   (live)
  0x041DC99E  b.w 0x041DBB78   (still/JPEG tail call)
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
import g95_lut_selector2_build as B                              # noqa: E402
import g95_lut_selector_build as S                               # noqa: E402

PROG = os.path.join(BASE, "firmware/decoded/03_program.bin")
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
    assert fsize == len(blob) == B.PLUGIN_SIZE, (fsize, len(blob))
    assert entry == B.WRAP_OFF and entry % 2 == 0 and 0x20 <= entry < fsize
    assert load == B.PLUGIN_LOAD, (hex(load), hex(B.PLUGIN_LOAD))
    assert api == 1 and flags & 1, (api, flags)
    zeroed = bytearray(blob)
    struct.pack_into("<I", zeroed, 0x14, 0)
    assert (zlib.crc32(bytes(zeroed)) & 0xFFFFFFFF) == crc
    sha = hashlib.sha256(blob).hexdigest()
    print(f"G95P header OK: size={fsize:#x} entry={entry:#x} "
          f"crc={crc:#010x} sha={sha}")

    rep = json.load(open(B.REPORT, encoding="utf-8"))
    assert rep["sha256"] == sha, "report is stale"
    assert rep["entry"] == hex(B.WRAP_OFF)

    # ---- selector parts ----
    inst = blob[S.INST_OFF:S.INST_OFF + rep["lengths"]["inst"]]
    ib = S.PLUGIN_LOAD + S.INST_OFF
    ext = [t for _, t in bls(inst, ib) if not (ib <= t < ib + len(inst))]
    assert ext == [S.FS_PARSE, S.FS_OPEN, S.FS_READ, S.FS_CLOSE,
                   S.SYNC_VA, S.LOG_VA], [hex(t) for t in ext]
    print(f"selector installer OK: {len(ext)} external BLs")

    logfn = blob[S.LOG_OFF:S.LOG_OFF + rep["lengths"]["log"]]
    lb = S.PLUGIN_LOAD + S.LOG_OFF
    lext = [t for _, t in bls(logfn, lb) if not (lb <= t < lb + len(logfn))]
    assert lext == [S.FS_PARSE, S.FS_OPEN, S.FS_WRITE,
                    S.FS_CLOSE, S.FS_FLUSH], [hex(t) for t in lext]
    print(f"selector log OK: {len(lext)} FS BLs")

    # ---- live trampoline + stub ----
    tr = blob[S.TRAMP_OFF:S.TRAMP_OFF + rep["lengths"]["sel_tramp"]]
    tt = insns(tr, S.TRAMP_VA)
    assert ("movw", f"ip, #{(S.STUB_VA + 1) & 0xFFFF:#x}") in tt, tt
    assert ("blx", "ip") in tt, tt
    assert any(m == "b" and o == f"#{S.ORIG_RT:#x}" for m, o in tt), tt
    stub = blob[S.STUB_OFF:S.STUB_OFF + rep["lengths"]["stub"]]
    st = insns(stub, S.STUB_VA)
    for need in (("mov", "r4, r0"), ("movs", f"r1, #{S.LUT_FLAGS}"),
                 ("strb", "r1, [r4, #4]"), ("movs", "r1, #7"),
                 ("str", "r1, [r4, #8]"), ("movw", "r2, #0x2d9")):
        assert need in st, (need, st)
    print("live trampoline/stub OK: active section only")

    # ---- still trampoline ----
    stt = blob[B.STILL_TRAMP_OFF:
               B.STILL_TRAMP_OFF + rep["lengths"]["still_tramp"]]
    sti = insns(stt, B.STILL_TRAMP_VA)
    assert ("movw", f"ip, #{(S.STUB_VA + 1) & 0xFFFF:#x}") in sti, sti
    assert ("blx", "ip") in sti, sti
    assert any(m == "b" and o == f"#{S.ORIG_RT:#x}" for m, o in sti), sti
    print(f"still trampoline OK: {B.STILL_TRAMP_VA:#x} -> same stub -> "
          f"{S.ORIG_RT:#x}")

    # ---- still installer ----
    si = blob[B.STILL_INST_OFF:
              B.STILL_INST_OFF + rep["lengths"]["still_inst"]]
    sib = B.STILL_INST_VA
    siext = [t for _, t in bls(si, sib) if not (sib <= t < sib + len(si))]
    assert siext == [B.STILL_SYNC_VA], [hex(t) for t in siext]
    sit = insns(si, sib)
    for need in (("movw", "r4, #0xc506"), ("movt", "r4, #0x8405"),
                 ("movw", "r5, #0xf00"), ("movt", "r5, #0x847c"),
                 ("movw", "r4, #0xc99e"), ("movt", "r4, #0x8405"),
                 ("movw", "r5, #0xf40"), ("movt", "r5, #0x847c"),
                 ("movs", "r0, #5")):
        assert need in sit, (need, sit)
    # The still hook must be a BRANCH, not a BL: the original instruction is a
    # tail branch and LR holds the caller's return address.
    br = S.assemble([f"b.w #{B.STILL_TRAMP_VA:#x}"], B.STILL_HOOK_VA,
                    "still branch")
    br_word = struct.unpack("<I", br)[0]
    assert rep["still_bl_word"] == hex(br_word), rep["still_bl_word"]
    br_ins = list(MD.disasm(br, B.STILL_HOOK_VA))[0]
    assert br_ins.mnemonic in ("b", "b.w"), (br_ins.mnemonic, br_ins.op_str)
    assert br_ins.op_str == f"#{B.STILL_TRAMP_VA:#x}", \
        (br_ins.mnemonic, br_ins.op_str)
    assert ("movw", f"r1, #{br_word & 0xFFFF:#x}") in sit, sit
    assert ("movt", f"r1, #{br_word >> 16:#x}") in sit, sit
    print(f"still installer OK: site1 refresh + still BRANCH "
          f"({br_ins.mnemonic} {br_ins.op_str}), {len(siext)} sync BL")

    # ---- wrapper ----
    wr = blob[B.WRAP_OFF:B.WRAP_OFF + rep["lengths"]["wrap"]]
    wb = B.WRAP_VA
    wext = [t for _, t in bls(wr, wb) if not (wb <= t < wb + len(wr))]
    assert wext == [S.INST_VA, B.STILL_INST_VA], [hex(t) for t in wext]
    print(f"wrapper OK: selector installer + still installer")

    # ---- still sync ----
    ss = blob[B.STILL_SYNC_OFF:
              B.STILL_SYNC_OFF + rep["lengths"]["still_sync"]]
    ssb = B.STILL_SYNC_VA
    sst = insns(ss, ssb)
    assert sum(1 for m, o in sst if m == "blx" and o == "ip") == 6, sst
    assert sst.count(("movw", "ip, #0xaffc")) == 5, sst
    assert ("movw", "ip, #0x5e0") in sst, sst
    print("still sync OK: plugin + both trampolines + both hook pages + helper")

    # ---- static firmware evidence ----
    prog = open(PROG, "rb").read()
    def word(va):
        return prog[va - S.A.PROGRAM_LINK] if False else None
    # program link base is 0x04000000
    def raw(va, n=4):
        off = va - 0x04000000
        return prog[off:off + n]
    assert raw(0x041DC506) == bytes.fromhex("fff737fb"), raw(0x041DC506).hex()
    assert raw(0x041DC99E) == bytes.fromhex("fff7ebb8"), raw(0x041DC99E).hex()
    live = list(MD.disasm(raw(0x041DC506), 0x041DC506))[0]
    still = list(MD.disasm(raw(0x041DC99E), 0x041DC99E))[0]
    assert live.mnemonic == "bl" and live.op_str == "#0x41dbb78", \
        (live.mnemonic, live.op_str)
    assert still.mnemonic in ("b", "b.w") and still.op_str == "#0x41dbb78", \
        (still.mnemonic, still.op_str)
    assert B.STILL_HOOK_VA == 0x8405C99E and B.STILL_HOOK_ORIG == 0xB8EBF7FF
    assert S.HOOK_VA == 0x8405C506 and S.HOOK_ORIG == 0xFB37F7FF
    print("firmware evidence OK: live BL and still tail branch both -> "
          "0x041DBB78")

    # no 5-slot constants in the plugin
    for bad in (struct.pack("<I", 0x07556AC4), struct.pack("<I", 0x0755A3B8)):
        assert bad not in blob, "plugin still contains a 5-slot address"
    print("no 5-slot fixed addresses in plugin")

    # layout
    ends = [
        (S.INST_OFF, S.INST_OFF + rep["lengths"]["inst"], S.LOG_OFF),
        (S.LOG_OFF, S.LOG_OFF + rep["lengths"]["log"], S.SYNC_OFF),
        (S.SYNC_OFF, S.SYNC_OFF + rep["lengths"]["sync"], S.TRAMP_OFF),
        (S.TRAMP_OFF, S.TRAMP_OFF + rep["lengths"]["sel_tramp"], S.STUB_OFF),
        (S.STUB_OFF, S.STUB_OFF + rep["lengths"]["stub"], S.PATH_OFF),
        (S.PATH_OFF, S.PATH_OFF + len(S.PATH_LUT) + len(S.PATH_LOG),
         S.HELPER_OFF),
        (S.HELPER_OFF, S.HELPER_OFF + rep["lengths"]["helper"],
         B.STILL_TRAMP_OFF),
        (B.STILL_TRAMP_OFF, B.STILL_TRAMP_OFF + rep["lengths"]["still_tramp"],
         B.STILL_INST_OFF),
        (B.STILL_INST_OFF, B.STILL_INST_OFF + rep["lengths"]["still_inst"],
         B.STILL_SYNC_OFF),
        (B.STILL_SYNC_OFF, B.STILL_SYNC_OFF + rep["lengths"]["still_sync"],
         B.WRAP_OFF),
        (B.WRAP_OFF, B.WRAP_OFF + rep["lengths"]["wrap"], B.PLUGIN_SIZE),
    ]
    for start, end, limit in ends:
        assert start < end <= limit, (hex(start), hex(end), hex(limit))
    print("layout OK")
    print("SELECTOR V2 STATIC AUDIT PASS")


if __name__ == "__main__":
    main()
