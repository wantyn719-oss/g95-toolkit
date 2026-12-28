#!/usr/bin/env python3
"""Static audit of the two-path G95 24-in-1 Fuji look plugin.

Verifies the G95P header/CRC, both LUT commit hooks (live BL + still tail
BRANCH), the shared stub/apply path, the pointer table, and that all 24
embedded packed tables byte-match NOVA's NOVALUTS records.

Hard rules encoded here:
  * the still site 0x8405C99E must be replaced by b.w, never bl;
  * the plugin must not contain the 5-slot fixed addresses (card-error
    incident) and must not write stock/fixed-offset blocks;
  * the live and still trampolines must call the SAME stub.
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
import g95_lut_multilook_build as B                              # noqa: E402
import g95_lut_select as L                                       # noqa: E402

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
    assert fsize < 0x20000, hex(fsize)

    zeroed = bytearray(blob)
    struct.pack_into("<I", zeroed, 0x14, 0)
    table_crc = zlib.crc32(bytes(zeroed)) & 0xFFFFFFFF
    assert table_crc == crc, (hex(table_crc), hex(crc))
    sha = hashlib.sha256(blob).hexdigest()
    print(f"G95P header OK: size={fsize:#x} entry={entry:#x} "
          f"crc={crc:#010x} sha={sha}")

    rep = json.load(open(B.REPORT, encoding="utf-8"))
    assert rep["sha256"] == sha, "report is stale"
    assert rep["look_count"] == B.PTR_COUNT == len(B.LOOKS)
    assert rep["size"] == fsize
    assert rep["cycle"].startswith("1..24"), rep["cycle"]
    assert rep["still_hook_va"] == hex(B.STILL_HOOK_VA)
    assert rep["still_tramp_va"] == hex(B.STILL_TRAMP_VA)

    # ---- installer (site1 + UI hooks) ----
    inst = blob[B.INST_OFF:B.INST_OFF + rep["lengths"]["inst"]]
    ib = B.PLUGIN_LOAD + B.INST_OFF
    ext = [t for _, t in bls(inst, ib) if not (ib <= t < ib + len(inst))]
    assert ext == [B.SYNC_VA, B.LOG_VA], [hex(t) for t in ext]
    it = insns(inst, ib)
    assert ("movs", "r0, #9") in it and ("movs", "r0, #0x30") in it, it
    assert ("movw", "r4, #0xc506") in it and ("movt", "r4, #0x8405") in it, it
    stale = B.S.assemble([f"bl #{B.S.TRAMP_VA:#x}"], B.EVT_HOOK_VA,
                         "ui stale")
    stale_word = struct.unpack("<I", stale)[0]
    assert rep["ui_stale_bl_word"] == hex(stale_word), rep["ui_stale_bl_word"]
    assert ("movt", f"r1, #{stale_word >> 16:#x}") in it, it
    assert ("movs", "r1, #0x34") in it, it
    print(f"installer OK: {len(ext)} external BLs (sync/log), live+UI hooks, "
          f"stale diagnostic UI word recognized, 36-byte hook log")

    # ---- log ----
    logfn = blob[B.LOG_OFF:B.LOG_OFF + rep["lengths"]["log"]]
    lb = B.PLUGIN_LOAD + B.LOG_OFF
    lext = [t for _, t in bls(logfn, lb) if not (lb <= t < lb + len(logfn))]
    assert lext == [B.S.FS_PARSE, B.S.FS_OPEN, B.S.FS_WRITE,
                    B.S.FS_CLOSE, B.S.FS_FLUSH], [hex(t) for t in lext]
    print(f"log OK: {len(lext)} exact FS BLs")

    # ---- site1 trampoline ----
    tr = blob[B.SEL_TRAMP_OFF:B.SEL_TRAMP_OFF + rep["lengths"]["sel_tramp"]]
    tt = insns(tr, B.S.TRAMP_VA)
    assert ("movw", f"ip, #{(B.STUB_VA + 1) & 0xFFFF:#x}") in tt, tt
    assert ("movt", f"ip, #{(B.STUB_VA + 1) >> 16:#x}") in tt, tt
    assert ("blx", "ip") in tt, tt
    assert any(m == "b" and o == f"#{B.S.ORIG_RT:#x}" for m, o in tt), tt
    print(f"live trampoline OK: -> shared stub {B.STUB_VA:#x}, "
          f"then {B.S.ORIG_RT:#x}")

    # ---- still trampoline (same stub) ----
    stt = blob[B.STILL_TRAMP_OFF:
               B.STILL_TRAMP_OFF + rep["lengths"]["still_tramp"]]
    sti = insns(stt, B.STILL_TRAMP_VA)
    assert ("movw", f"ip, #{(B.STUB_VA + 1) & 0xFFFF:#x}") in sti, sti
    assert ("movt", f"ip, #{(B.STUB_VA + 1) >> 16:#x}") in sti, sti
    assert ("blx", "ip") in sti, sti
    assert any(m == "b" and o == f"#{B.S.ORIG_RT:#x}" for m, o in sti), sti
    print(f"still trampoline OK: {B.STILL_TRAMP_VA:#x} -> shared stub "
          f"{B.STUB_VA:#x} -> {B.S.ORIG_RT:#x}")

    # ---- UI hook: 0x6D101 advances the look; load event consumed ----
    ev = blob[B.EVT_TRAMP_OFF:B.EVT_TRAMP_OFF + rep["lengths"]["evt_tramp"]]
    et = insns(ev, B.EVT_TRAMP_VA)
    for need in (("ldr", "r1, [sp, #0x20]"),
                 ("movw", "r0, #0xd101"), ("movt", "r0, #6"),
                 ("movw", "r3, #0xd68"), ("movt", "r3, #0x847c"),
                 ("movw", "r3, #0xd64"), ("movt", "r3, #0x847c"),
                 ("adds", "r0, #1"), ("cmp", "r0, #0x18"),
                 ("movw", "r3, #0x1800"), ("movt", "r3, #0x847d"),
                 ("movw", "r3, #0xd70"), ("movt", "r3, #0x847c"),
                 ("movs", "r2, #0x14"),
                 ("pop", "{r0, r3, pc}")):
        assert need in et, (need, et)
    print(f"UI hook OK: 0x6D101 advances 1..24 -> 1; load event consumed, "
          f"{len(ev)} bytes")

    # ---- shared stub: apply ML_CUR only; the UI event advances ----
    stub = blob[B.STUB_OFF:B.STUB_OFF + rep["lengths"]["stub"]]
    st = insns(stub, B.STUB_VA)
    for need in (("mov", "r4, r0"),
                 ("movw", f"r5, #{(B.ML_SECTION & 0xFFFF):#x}"),
                 ("movt", f"r5, #{(B.ML_SECTION >> 16):#x}"),
                 ("str", "r4, [r5]"),
                 ("movw", f"r5, #{(B.ML_CUR & 0xFFFF):#x}"),
                 ("movt", f"r5, #{(B.ML_CUR >> 16):#x}"),
                 ("ldr", "r1, [r5]"),
                 ("blx", "ip"),
                 ("movw", f"r5, #{(B.ML_COUNT & 0xFFFF):#x}"),
                 ("movt", f"r5, #{(B.ML_COUNT >> 16):#x}"),
                 ("movw", f"r7, #{(B.ML_UNIT & 0xFFFF):#x}"),
                 ("movt", f"r7, #{(B.ML_UNIT >> 16):#x}"),
                 ("movw", f"r5, #{(B.ML_EVT_COUNT & 0xFFFF):#x}"),
                 ("movt", f"r5, #{(B.ML_EVT_COUNT >> 16):#x}")):
        assert need in st, (need, st)
    assert any(m == "cbz" and o.startswith("r1,") for m, o in st), st
    print("shared stub OK: applies ML_CUR on live+still; no per-frame advance")

    # ---- apply helper: active section only ----
    ap = blob[B.APPLY_OFF:B.APPLY_OFF + rep["lengths"]["apply"]]
    at = insns(ap, B.APPLY_VA)
    for need in (("mov", "r4, r0"),
                 ("movs", f"r2, #{B.LUT_FLAGS}"),
                 ("strb", "r2, [r4, #4]"),
                 ("movs", "r2, #7"), ("str", "r2, [r4, #8]"),
                 ("movw", "r2, #0x2d9"),
                 ("movw", "r3, #1"), ("movt", "r3, #0x4c00"),
                 ("movw", "r3, #0x5800"), ("movt", "r3, #0x4c33")):
        assert need in at, (need, at)
    assert not any(o == "r2, #0x2de" for m, o in at if m == "movw"), at
    assert not any(m == "movw" and o == "r2, #0xe3d" for m, o in at), at
    print(f"apply OK: flags={B.LUT_FLAGS} mode=7, active section only")

    # ---- wrapper: fresh load starts at look 1, both installers ----
    wrap = blob[B.WRAP_OFF:B.WRAP_OFF + rep["lengths"]["wrap"]]
    wb = B.WRAP_VA
    wext = [t for _, t in bls(wrap, wb) if not (wb <= t < wb + len(wrap))]
    assert wext == [B.STILL_INST_VA, B.INST_VA], [hex(t) for t in wext]
    wt = insns(wrap, wb)
    assert ("movw", f"r1, #{B.ML_MAGIC_VAL & 0xFFFF:#x}") in wt, wt
    assert ("movt", f"r1, #{B.ML_MAGIC_VAL >> 16:#x}") in wt, wt
    assert ("movw", "r5, #0x1800") in wt and ("movt", "r5, #0x847d") in wt, wt
    print("wrapper OK: fresh state index=1/cur=table[0] + both installers")

    # ---- still hook installer: BRANCH only ----
    si = blob[B.STILL_INST_OFF:
              B.STILL_INST_OFF + rep["lengths"]["still_inst"]]
    sib = B.STILL_INST_VA
    siext = [t for _, t in bls(si, sib) if not (sib <= t < sib + len(si))]
    assert siext == [B.STILL_SYNC_VA], [hex(t) for t in siext]
    sit = insns(si, sib)
    for need in (("movw", "r4, #0xc99e"), ("movt", "r4, #0x8405"),
                 ("movw", "r5, #0xf40"), ("movt", "r5, #0x847c"),
                 ("movs", "r0, #9")):
        assert need in sit, (need, sit)
    br = B.S.assemble([f"b.w #{B.STILL_TRAMP_VA:#x}"], B.STILL_HOOK_VA,
                      "still branch")
    br_word = struct.unpack("<I", br)[0]
    assert rep["still_branch_word"] == hex(br_word), rep["still_branch_word"]
    br_ins = list(MD.disasm(br, B.STILL_HOOK_VA))[0]
    assert br_ins.mnemonic in ("b", "b.w"), (br_ins.mnemonic, br_ins.op_str)
    assert br_ins.op_str == f"#{B.STILL_TRAMP_VA:#x}", \
        (br_ins.mnemonic, br_ins.op_str)
    assert ("movw", f"r1, #{br_word & 0xFFFF:#x}") in sit, sit
    assert ("movt", f"r1, #{br_word >> 16:#x}") in sit, sit
    # A BL to the same target shares the low half; it differs in the high
    # half (link bit). Reject the BL high half and require the branch word.
    bl_word = struct.unpack("<I", B.S.assemble(
        [f"bl #{B.STILL_TRAMP_VA:#x}"], B.STILL_HOOK_VA, "bl"))[0]
    assert bl_word != br_word
    assert bl_word >> 16 != br_word >> 16
    assert ("movt", f"r1, #{bl_word >> 16:#x}") not in sit, sit
    print(f"still installer OK: {br_ins.mnemonic} {br_ins.op_str} "
          f"(not BL), {len(siext)} sync BL")

    # ---- still sync: trampoline + hook page + helper ----
    ss = blob[B.STILL_SYNC_OFF:
              B.STILL_SYNC_OFF + rep["lengths"]["still_sync"]]
    sst = insns(ss, B.STILL_SYNC_VA)
    assert sum(1 for m, o in sst if m == "blx" and o == "ip") == 3, sst
    assert sst.count(("movw", "ip, #0xaffc")) == 2, sst
    assert ("movw", "ip, #0x1a80") in sst and ("movt", "ip, #0x847d") in sst, sst
    print("still sync OK: still trampoline + still hook page + helper")

    # ---- static firmware evidence ----
    prog = open(PROG, "rb").read()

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
    assert B.S.HOOK_VA == 0x8405C506 and B.S.HOOK_ORIG == 0xFB37F7FF
    print("firmware evidence OK: live BL and still tail branch both -> "
          "0x041DBB78")

    # ---- no 5-slot / stock fixed addresses anywhere ----
    for bad in (struct.pack("<I", 0x07556AC4),
                struct.pack("<I", 0x0755A3B8),
                struct.pack("<I", 0x847E5000),
                struct.pack("<I", 0x847E6000)):
        assert bad not in blob, f"plugin still contains {bad.hex()}"
    print("no 5-slot/stock fixed addresses in plugin")

    # ---- pointer table ----
    ptrs = struct.unpack_from("<%dI" % B.PTR_COUNT, blob, B.PTR_OFF)
    want = tuple(B.PLUGIN_LOAD + B.TABLE_OFF + i * B.TABLE_BYTES
                 for i in range(B.PTR_COUNT))
    assert ptrs == want, [hex(x) for x in ptrs]
    print(f"pointer table OK: {B.PTR_COUNT} entries at "
          f"{B.PLUGIN_LOAD+B.PTR_OFF:#x}")

    # ---- tables ----
    recs = L.load_pack(L.NOVALUTS)
    for i, (name, idx) in enumerate(B.LOOKS):
        off = B.TABLE_OFF + i * B.TABLE_BYTES
        got = blob[off:off + B.TABLE_BYTES]
        want_t = L.pack_logical(recs[idx][2])
        assert got == want_t, (i, name, idx)
        meta = rep["looks"][i]
        assert meta["name"] == name and meta["index"] == idx
        assert meta["crc32"] == f"{zlib.crc32(got) & 0xFFFFFFFF:08x}"
        assert meta["sha256"] == hashlib.sha256(got).hexdigest()
    print(f"tables OK: {B.PTR_COUNT} packed tables match NOVALUTS records")

    # ---- paths/log text/helper ----
    p = B.PATH_OFF
    assert blob[p:p + len(B.PATH_LUT)] == B.PATH_LUT
    q = p + len(B.PATH_LUT)
    assert blob[q:q + len(B.PATH_LOG)] == B.PATH_LOG
    assert blob[B.LOG_TEXT_OFF:B.LOG_TEXT_OFF + len(B.LOG_TEXT)] == B.LOG_TEXT
    assert len(blob[B.HELPER_OFF:B.HELPER_OFF + rep["lengths"]["helper"]]) == \
        rep["lengths"]["helper"]
    print("paths/log text/helper OK")

    # ---- layout ----
    ends = [
        (B.INST_OFF, B.INST_OFF + rep["lengths"]["inst"], B.LOG_OFF),
        (B.LOG_OFF, B.LOG_OFF + rep["lengths"]["log"], B.SYNC_OFF),
        (B.SYNC_OFF, B.SYNC_OFF + rep["lengths"]["sync"], B.SEL_TRAMP_OFF),
        (B.SEL_TRAMP_OFF, B.SEL_TRAMP_OFF + rep["lengths"]["sel_tramp"],
         B.EVT_TRAMP_OFF),
        (B.EVT_TRAMP_OFF, B.EVT_TRAMP_OFF + rep["lengths"]["evt_tramp"],
         B.APPLY_OFF),
        (B.APPLY_OFF, B.APPLY_OFF + rep["lengths"]["apply"], B.STUB_OFF),
        (B.STUB_OFF, B.STUB_OFF + rep["lengths"]["stub"], B.WRAP_OFF),
        (B.WRAP_OFF, B.WRAP_OFF + rep["lengths"]["wrap"],
         B.STILL_TRAMP_OFF),
        (B.STILL_TRAMP_OFF, B.STILL_TRAMP_OFF + rep["lengths"]["still_tramp"],
         B.STILL_INST_OFF),
        (B.STILL_INST_OFF, B.STILL_INST_OFF + rep["lengths"]["still_inst"],
         B.STILL_SYNC_OFF),
        (B.STILL_SYNC_OFF, B.STILL_SYNC_OFF + rep["lengths"]["still_sync"],
         B.PTR_OFF),
        (B.PTR_OFF, B.PTR_OFF + B.PTR_COUNT * 4, B.PATH_OFF),
        (B.PATH_OFF, q + len(B.PATH_LOG), B.LOG_TEXT_OFF),
        (B.LOG_TEXT_OFF, B.LOG_TEXT_OFF + len(B.LOG_TEXT), B.HELPER_OFF),
        (B.HELPER_OFF, B.HELPER_OFF + rep["lengths"]["helper"], B.TABLE_OFF),
        (B.TABLE_OFF, B.PLUGIN_SIZE, B.PLUGIN_SIZE),
    ]
    for start, end, limit in ends:
        assert start < end <= limit, (hex(start), hex(end), hex(limit))
    print("layout OK: no overlaps, 24 tables end at plugin size")
    print("LUT MULTILOOK V2 (LIVE+STILL) STATIC AUDIT PASS")


if __name__ == "__main__":
    main()
