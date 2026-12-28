#!/usr/bin/env python3
"""Static audit of the G95 RAM snapshot plugin (before SD write).

Checks G95P header/CRC, installer BL targets, trampoline trigger/guard shape,
paths, and snapshot region table.
"""
from __future__ import annotations

import hashlib
import json
import struct
import sys
import zlib

from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE + "/g95-tools")
import g95_ram_snapshot_build as B                                 # noqa: E402

MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)


def bls(code: bytes, base: int):
    return [(i.address, int(i.op_str.lstrip("#"), 16))
            for i in MD.disasm(code, base) if i.mnemonic == "bl"]


def ops(code: bytes, base: int):
    return [" ".join((i.mnemonic, i.op_str)).replace(".w", "")
            for i in MD.disasm(code, base)]


def main() -> None:
    blob = open(B.OUT, "rb").read()
    magic, ver, hsize, fsize, entry, load, crc, api, flags = \
        struct.unpack_from("<4sHHIIIIII", blob, 0)
    assert magic == b"G95P"
    assert ver == 1 and hsize == 0x20
    assert fsize == len(blob)
    assert entry == 0x20 and load == B.PLUGIN_LOAD
    assert api == 1 and flags & 1
    zeroed = bytearray(blob)
    struct.pack_into("<I", zeroed, 0x14, 0)
    table_crc = zlib.crc32(bytes(zeroed)) & 0xFFFFFFFF
    assert table_crc == crc
    sha = hashlib.sha256(blob).hexdigest()
    print(f"G95P header OK: size={fsize:#x} crc={crc:#010x} sha={sha}")

    rep = json.load(open(B.REPORT, encoding="utf-8"))
    assert rep["sha256"] == sha

    inst = blob[B.INST_OFF:B.INST_OFF + rep["installer_len"]]
    ib = B.PLUGIN_LOAD + B.INST_OFF
    ext = [t for _, t in bls(inst, ib) if not (ib <= t < ib + len(inst))]
    want = [B.FS_PARSE, B.FS_OPEN, B.FS_WRITE, B.FS_WRITE,
            B.FS_CLOSE, B.FS_FLUSH, B.SYNC_VA]
    assert ext == want, [hex(t) for t in ext]
    it = ops(inst, ib)
    for need in ("movs r0, #3", "movs r0, #0x40",
                 "movs r2, #0x10000", "subs r7, r7, #1",
                 "subs fp, fp, r6", "add sl, r6"):
        assert need in it, (need, it[:20])
    print(f"installer BLs OK: {len(ext)} exact entries")

    tramp = blob[B.TRAMP_OFF:B.TRAMP_OFF + rep["tramp_len"]]
    tt = ops(tramp, B.TRAMP_VA)
    for need in ("push {r0, r3, lr}", "ldr r1, [sp, #0x20]",
                 "ldr r2, [r1, #8]", "str r0, [r3]",
                 "movs r2, #0x14", "pop {r0, r3, pc}"):
        assert need in tt, (need, tt)
    press_low = int(rep["press_type"], 16) & 0xFFFF
    assert any(f"movw r0, #{press_low:#x}" in x for x in tt), tt
    print("trampoline OK: press/release -> armed/req -> guard=0, r1/r2 restore")

    for i in range(B.PATH_COUNT):
        p = blob[B.PATH_OFF + i * B.PATH_STRIDE:
                 B.PATH_OFF + (i + 1) * B.PATH_STRIDE]
        assert p == B.PATHS[i * B.PATH_STRIDE:(i + 1) * B.PATH_STRIDE], p
    regs = struct.unpack_from("<6I", blob, B.REGION_OFF)
    assert regs == (B.R0_ADDR, B.R0_SIZE, B.R1_ADDR, B.R1_SIZE,
                    B.R2_ADDR, B.R2_SIZE), [hex(x) for x in regs]
    print("paths/regions OK: G95RAM0..3 + 3 snapshot regions")
    print("RAM SNAPSHOT STATIC AUDIT PASS")


if __name__ == "__main__":
    main()
