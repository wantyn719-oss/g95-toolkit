#!/usr/bin/env python3
"""Static audit of the G95 LUT selector plugin before it is written to a card.

This is the regression check for the 2026-12-10 Keystone bug: absolute `bl`
immediates were resolved before branch relaxation, so calls landed 2/4/8 bytes
past the FS/LOG/SYNC entries. The audit re-derives every external BL target
from the final bytes and requires an exact entry match.

It also replicates the loader's G95P checks:
  magic 'G95P', version 1, header 0x20, file_size == len, entry 0x20,
  load_addr 0x847D0000, api 1, flags bit0 = 1, and the CRC32 of the whole
  file with the CRC field zeroed (the loader generates the same table at
  0x847C1000).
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
import g95_addr as A                                              # noqa: E402
import g95_lut_selector_build as B                               # noqa: E402

PLUGIN = B.OUT
REPORT = B.REPORT

PLUGIN_LOAD = A.PLUGIN_LOAD_RT
INST_OFF, INST_END = 0x020, 0x3C0
LOG_OFF, LOG_END = 0x3C0, 0x460
SYNC_OFF, SYNC_END = 0x460, 0x4E0
TRAMP_OFF, TRAMP_END = 0x4E0, 0x520
STUB_OFF, STUB_END = 0x520, 0x5A0
PATH_OFF = 0x5A0

FS_PARSE = A.program_link_to_runtime(0x0437F534)
FS_OPEN = A.program_link_to_runtime(0x042E8268)
FS_READ = A.program_link_to_runtime(0x042E8490)
FS_WRITE = A.program_link_to_runtime(0x042E8552)
FS_CLOSE = A.program_link_to_runtime(0x042E839E)
FS_FLUSH = A.program_link_to_runtime(0x043C285E)
SYNC_VA = PLUGIN_LOAD + SYNC_OFF
LOG_VA = PLUGIN_LOAD + LOG_OFF
HOOK_VA = A.program_link_to_runtime(0x041DC506)
ORIG_RT = A.program_link_to_runtime(0x041DBB78)

MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)


def bls(code: bytes, base: int) -> list[tuple[int, int]]:
    return [(i.address, int(i.op_str.lstrip("#"), 16))
            for i in MD.disasm(code, base) if i.mnemonic == "bl"]


def main() -> None:
    blob = open(PLUGIN, "rb").read()
    magic, ver, hsize, fsize, entry, load, crc, api, flags = \
        struct.unpack_from("<4sHHIIIIII", blob, 0)
    assert magic == b"G95P", magic
    assert ver == 1 and hsize == 0x20, (ver, hsize)
    assert fsize == len(blob), (fsize, len(blob))
    assert entry == 0x20, hex(entry)
    assert load == PLUGIN_LOAD, (hex(load), hex(PLUGIN_LOAD))
    assert api == 1 and flags & 1, (api, flags)

    zeroed = bytearray(blob)
    struct.pack_into("<I", zeroed, 0x14, 0)
    table_crc = zlib.crc32(bytes(zeroed)) & 0xFFFFFFFF
    assert table_crc == crc, (hex(table_crc), hex(crc))
    sha = hashlib.sha256(blob).hexdigest()
    print(f"G95P header OK: size={fsize:#x} entry={entry:#x} "
          f"crc={crc:#010x} sha={sha}")

    report = json.load(open(REPORT, encoding="utf-8"))
    assert report["sha256"] == sha, "report is stale"
    assert report["new_bl"] == "64f3fbf4", report["new_bl"]
    assert report["hook_va"] == f"{HOOK_VA:#x}", report["hook_va"]

    inst = blob[INST_OFF:INST_OFF + report["installer_len"]]
    inst_base = PLUGIN_LOAD + INST_OFF
    inst_ext = [t for _, t in bls(inst, inst_base)
                if not (inst_base <= t < inst_base + len(inst))]
    assert inst_ext == [FS_PARSE, FS_OPEN, FS_READ, FS_CLOSE, SYNC_VA, LOG_VA], \
        [hex(t) for t in inst_ext]
    inst_local = [t for _, t in bls(inst, inst_base)
                  if inst_base <= t < inst_base + len(inst)]
    assert len(inst_local) == 12, len(inst_local)
    assert len(set(inst_local)) == 1, [hex(t) for t in sorted(set(inst_local))]
    first = list(MD.disasm(blob[inst_local[0] - PLUGIN_LOAD:], inst_local[0]))
    assert first and first[0].mnemonic == "cmp" and first[0].op_str == "r1, #0xa", \
        first[0].mnemonic + " " + first[0].op_str if first else "no code"
    print(f"installer BLs OK: {len(inst_ext)} external exact entries, "
          f"{len(inst_local)} local -> {inst_local[0]:#x}")

    logfn = blob[LOG_OFF:LOG_OFF + report["log_len"]]
    log_base = PLUGIN_LOAD + LOG_OFF
    log_ext = [t for _, t in bls(logfn, log_base)
               if not (log_base <= t < log_base + len(logfn))]
    assert log_ext == [FS_PARSE, FS_OPEN, FS_WRITE, FS_CLOSE, FS_FLUSH], \
        [hex(t) for t in log_ext]
    print(f"log BLs OK: {len(log_ext)} exact entries")

    tramp = blob[TRAMP_OFF:TRAMP_END]
    # the trampoline is copied to the loader bridge page, not run in place
    tramp_va = A.LOADER_BRIDGE_RT + 0xF00
    ops = [(i.mnemonic, i.op_str) for i in MD.disasm(tramp, tramp_va)]
    assert any(m == "blx" and o in ("r12", "ip") for m, o in ops), ops
    assert any(m == "b.w" and o == f"#{ORIG_RT:#x}" for m, o in ops), ops
    print(f"trampoline OK: blx r12 then b.w {ORIG_RT:#x}")

    stub = blob[STUB_OFF:STUB_OFF + report["stub_len"]]
    stub_va = PLUGIN_LOAD + STUB_OFF
    st = [(i.mnemonic, i.op_str) for i in MD.disasm(stub, stub_va)]
    assert ("mov", "r4, r0") in st, st[:4]
    assert ("movs", f"r1, #{report['flags']}") in st and ("strb", "r1, [r4, #4]") in st, st
    assert ("movs", "r1, #7") in st and ("str", "r1, [r4, #8]") in st, st
    assert ("movw", "r3, #1") in st and ("movt", "r3, #0x4c00") in st, st
    assert ("movw", "r3, #0x5800") in st and ("movt", "r3, #0x4c33") in st, st
    print(f"stub OK: flags={report['flags']} mode=7 NOVA signature constants")

    lut = blob[PATH_OFF:PATH_OFF + 14]
    log = blob[PATH_OFF + 14:PATH_OFF + 14 + 14]
    assert lut == b"A:\\G95LUT.BIN\x00", lut
    assert log == b"A:\\G95LOG.TXT\x00", log
    print("paths OK: A:\\G95LUT.BIN, A:\\G95LOG.TXT")

    print("LUT SELECTOR STATIC AUDIT PASS")


if __name__ == "__main__":
    main()
