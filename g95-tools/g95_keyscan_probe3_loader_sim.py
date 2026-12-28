#!/usr/bin/env python3
"""Full-chain Unicorn check: real payload + menu_on entry probe."""
from __future__ import annotations

import hashlib
import json
import os
import struct
import sys

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_PROT_ALL, UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R3, UC_ARM_REG_LR, UC_ARM_REG_SP,
                               UC_ARM_REG_PC)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_keyscan_probe3_build as B                             # noqa: E402
import lumix_aes5 as aes                                         # noqa: E402
import lumix_upd as upd                                          # noqa: E402

ACTIVE_BASE = os.path.join(BASE, "artifacts/base/postboot1_probe/G95__V13.bin")
KEY = os.path.join(BASE, "g95-tools/g95_key.txt")
PLUGIN = B.OUT
PAYLOAD_VA = 0x847C0800
PAYLOAD_FILE_OFF = 0x940800
GUARD = 0x847C0E00
UI_CALLEE = 0x841F3850
A_HANDLE = 0x05EC78C4
PATH_PLUGIN = b"A:\\G95LDR.BIN\x00"
PATH_ACT = B.PATH_ACT.rstrip(b"\x00").decode("latin1")

FS_PARSE = A.program_link_to_runtime(0x0437F534)
FS_OPEN = A.program_link_to_runtime(0x042E8268)
FS_GETSIZE = A.program_link_to_runtime(0x042E93F2)
FS_READ = A.program_link_to_runtime(0x042E8490)
FS_WRITE = A.program_link_to_runtime(0x042E8552)
FS_CLOSE = A.program_link_to_runtime(0x042E839E)
FS_FLUSH = A.program_link_to_runtime(0x043C285E)
DCACHE = A.program_link_to_runtime(0x044CAF3C)
DCACHE_CLEAN = A.program_link_to_runtime(0x044CAFFC)
ICACHE = A.program_link_to_runtime(0x044CB110)

SENT1 = 0x90000010
SENT2 = 0x90000020
STACK = 0x90000800
REP = json.load(open(B.REPORT, encoding="utf-8"))
NEW_BL = int(REP["new_bl"], 16)


def cstr(uc, addr):
    out = bytearray()
    for _ in range(64):
        b = uc.mem_read(addr, 1)[0]
        if b == 0:
            break
        out.append(b)
        addr += 1
    return out.decode("latin1")


def ret(uc):
    uc.reg_write(UC_ARM_REG_PC, (uc.reg_read(UC_ARM_REG_LR) | 1))


def arm_bx_lr(addr):
    return B.S.assemble_arm("bx lr", addr, "arm bx lr")


def load_active_payload():
    base = open(ACTIVE_BASE, "rb").read()
    rep = upd.parse(base)
    key = bytes.fromhex(open(KEY, encoding="utf-8").read().strip())
    c = next(x for x in rep["components"] if x["name"] == "program")
    plain = aes.decode_cbc(base[c["offset"]:c["offset"] + c["size"]],
                           bytes.fromhex(c["iv"]), key)
    payload = plain[PAYLOAD_FILE_OFF:PAYLOAD_FILE_OFF + 0x400]
    assert payload[0x380:0x380 + len(PATH_PLUGIN)] == PATH_PLUGIN
    return payload


def make_uc(payload, plugin):
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((0x83F00000, 0x100000), (0x84000000, 0x100000), (0x84100000, 0x100000),
                       (0x84200000, 0x200000),
                       (0x847C0000, 0x30000), (0x847F0000, 0x10000),
                       (0x06250000, 0x10000), (0x06390000, 0x10000),
                       (0x05EC0000, 0x10000), (0x90000000, 0x1000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    uc.mem_write(PAYLOAD_VA, payload)
    uc.mem_write(A_HANDLE, struct.pack("<I", 1))
    uc.mem_write(GUARD, b"\x00\x00\x00\x00")
    for addr, word in ((B.KEYSCAN_SITE, B.KEYSCAN_ORIG),
                       (B.EVENT_HOOK, B.EVENT_OLD_WORDS[1]),
                       (B.LIVE_HOOK, B.LIVE_STALE_WORD),
                       (B.STILL_HOOK, B.STILL_STALE_WORD),
                       (B.UI_HOOK, B.UI_STALE_WORDS[0])):
        uc.mem_write(addr, struct.pack("<I", word))
    uc.mem_write(B.KEYSCAN_TARGET, b"\x70\x47")
    uc.mem_write(B.KEY_STATE, struct.pack("<IIII", 0x11111111, 0x22222222,
                                          0x33333333, 0x44444444))
    uc.mem_write(B.KEY_STATE_PREV, struct.pack("<IIII", 0xAAAA0001, 0xBBBB0002,
                                               0xCCCC0003, 0xDDDD0004))

    patch = B.S.assemble(["ldr r3, [pc, #0x368]", "blx r3", "nop", "nop", "nop"],
                         PAYLOAD_VA + 6, "ui patch")
    uc.mem_write(PAYLOAD_VA + 6, patch)
    uc.mem_write(PAYLOAD_VA + 0x370, struct.pack("<I", UI_CALLEE | 1))
    uc.mem_write(UI_CALLEE, B.S.assemble(["movw r0, #0x1234", "bx lr"],
                                         UI_CALLEE, "ui callee"))
    for addr in (DCACHE, DCACHE_CLEAN, ICACHE):
        uc.mem_write(addr, arm_bx_lr(addr))

    state = {"files": {"A:\\G95LDR.BIN": plugin}, "handles": {}, "cur": "",
             "log": bytearray()}

    def fs_parse(uc, addr, size, _):
        state["cur"] = cstr(uc, uc.reg_read(UC_ARM_REG_R0))
        uc.mem_write(uc.reg_read(UC_ARM_REG_R1), b"\0\0\0\0")
        uc.mem_write(uc.reg_read(UC_ARM_REG_R2), b"\0\0\0\0")
        uc.reg_write(UC_ARM_REG_R0, 0)
        ret(uc)

    def fs_open(uc, addr, size, _):
        mode = uc.reg_read(UC_ARM_REG_R3)
        path = state["cur"]
        if mode == 2 and path in state["files"]:
            h = len(state["handles"]) + 1
            state["handles"][h] = {"path": path, "pos": 0, "log": False}
            uc.mem_write(uc.reg_read(UC_ARM_REG_R1), struct.pack("<I", h))
            uc.reg_write(UC_ARM_REG_R0, 0)
        elif mode == 1 and path == PATH_ACT:
            h = len(state["handles"]) + 1
            state["handles"][h] = {"path": path, "pos": 0, "log": True}
            state["log"] = bytearray()
            uc.mem_write(uc.reg_read(UC_ARM_REG_R1), struct.pack("<I", h))
            uc.reg_write(UC_ARM_REG_R0, 0)
        else:
            uc.reg_write(UC_ARM_REG_R0, 1)
        ret(uc)

    def fs_getsize(uc, addr, size, _):
        h = uc.reg_read(UC_ARM_REG_R0)
        ent = state["handles"].get(h)
        n = len(state["files"][ent["path"]]) if ent and not ent["log"] else 0
        uc.mem_write(uc.reg_read(UC_ARM_REG_R1), struct.pack("<II", n, 0))
        uc.reg_write(UC_ARM_REG_R0, 0)
        ret(uc)

    def fs_read(uc, addr, size, _):
        h = uc.reg_read(UC_ARM_REG_R0)
        ent = state["handles"].get(h)
        if not ent or ent["log"]:
            uc.reg_write(UC_ARM_REG_R0, 1)
            ret(uc)
            return
        data = state["files"][ent["path"]]
        n = min(uc.reg_read(UC_ARM_REG_R2), len(data) - ent["pos"])
        uc.mem_write(uc.reg_read(UC_ARM_REG_R1), data[ent["pos"]:ent["pos"] + n])
        uc.mem_write(uc.reg_read(UC_ARM_REG_R3), struct.pack("<I", n))
        ent["pos"] += n
        uc.reg_write(UC_ARM_REG_R0, 0)
        ret(uc)

    def fs_write(uc, addr, size, _):
        h = uc.reg_read(UC_ARM_REG_R0)
        ent = state["handles"].get(h)
        n = uc.reg_read(UC_ARM_REG_R2)
        if not ent or not ent["log"]:
            uc.reg_write(UC_ARM_REG_R0, 1)
            ret(uc)
            return
        state["log"] += bytes(uc.mem_read(uc.reg_read(UC_ARM_REG_R1), n))
        uc.mem_write(uc.reg_read(UC_ARM_REG_R3), struct.pack("<I", n))
        uc.reg_write(UC_ARM_REG_R0, 0)
        ret(uc)

    def fs_ok(uc, addr, size, _):
        uc.reg_write(UC_ARM_REG_R0, 0)
        ret(uc)

    for addr, fn in ((FS_PARSE, fs_parse), (FS_OPEN, fs_open),
                     (FS_GETSIZE, fs_getsize), (FS_READ, fs_read),
                     (FS_WRITE, fs_write), (FS_CLOSE, fs_ok),
                     (FS_FLUSH, fs_ok)):
        uc.hook_add(UC_HOOK_CODE, fn, begin=addr, end=addr)

    def plugin_entry(uc, addr, size, _):
        uc.mem_write(B.HELPER_VA, arm_bx_lr(B.HELPER_VA))
    uc.hook_add(UC_HOOK_CODE, plugin_entry, begin=B.INST_VA, end=B.INST_VA)
    return uc, state


def run_payload(uc):
    uc.reg_write(UC_ARM_REG_LR, SENT1)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_R0, 0x79)
    uc.reg_write(UC_ARM_REG_R1, 0x90000100)
    uc.reg_write(UC_ARM_REG_R2, 0)
    uc.emu_start(PAYLOAD_VA | 1, SENT1, timeout=20_000_000, count=5_000_000)


def run_stub(uc, r0, r1):
    uc.reg_write(UC_ARM_REG_LR, SENT2 | 1)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_R0, r0)
    uc.reg_write(UC_ARM_REG_R1, r1)
    uc.reg_write(UC_ARM_REG_R2, 0x22222222)
    uc.reg_write(UC_ARM_REG_R3, 0x33333333)
    uc.emu_start(B.STUB_VA | 1, SENT2, timeout=5_000_000, count=500_000)


def word(uc, addr):
    return struct.unpack("<I", bytes(uc.mem_read(addr, 4)))[0]


def ring(uc):
    return bytes(uc.mem_read(B.RING_VA, B.RING_BYTES))


def main():
    payload = load_active_payload()
    print(f"active payload {len(payload)} bytes sha {hashlib.sha256(payload).hexdigest()}")
    plugin = open(PLUGIN, "rb").read()
    assert len(plugin) == B.PLUGIN_SIZE
    uc, st = make_uc(payload, plugin)
    run_payload(uc)
    assert word(uc, GUARD) == 0x600D0001
    assert word(uc, B.KEYSCAN_SITE) == NEW_BL, hex(word(uc, B.KEYSCAN_SITE))
    assert word(uc, B.EVENT_HOOK) == B.EVENT_ORIG_WORD
    assert word(uc, B.LIVE_HOOK) == B.LIVE_ORIG_WORD
    assert word(uc, B.STILL_HOOK) == B.STILL_ORIG_WORD
    assert word(uc, B.UI_HOOK) == B.UI_ORIG_WORD
    assert st["log"] == ring(uc)
    hdr = struct.unpack_from("<IIII", st["log"], 0)
    assert hdr == (B.RING_MAGIC, 1, 0, 0), hdr
    print("payload #1: entry patched, header status=1, no capture")

    # idle scan: state zero -> no capture
    uc.mem_write(B.KEY_STATE, bytes(16))
    uc.mem_write(B.KEY_STATE_PREV, bytes(16))
    run_stub(uc, 0, 0)
    hdr = struct.unpack("<IIII", bytes(uc.mem_read(B.RING_VA, 16)))
    assert hdr == (B.RING_MAGIC, 1, 1, 0), hdr
    # first key: capture new+previous
    uc.mem_write(B.KEY_STATE, struct.pack("<IIII", 0x11111111, 0x22222222,
                                          0x33333333, 0x44444444))
    uc.mem_write(B.KEY_STATE_PREV, struct.pack("<IIII", 0xAAAA0001, 0xBBBB0002,
                                               0xCCCC0003, 0xDDDD0004))
    run_stub(uc, 0, 0)
    assert word(uc, GUARD) == 0
    hdr = struct.unpack("<IIII", bytes(uc.mem_read(B.RING_VA, 16)))
    assert hdr == (B.RING_MAGIC, 1, 2, 1), hdr
    run_payload(uc)
    assert st["log"] == ring(uc)
    recs = [struct.unpack_from("<II", st["log"], 0x10 + i * 8) for i in range(8)]
    wants = [(0x200, 0x11111111), (0x201, 0x22222222),
             (0x202, 0x33333333), (0x203, 0x44444444),
             (0x204, 0xAAAA0001), (0x205, 0xBBBB0002),
             (0x206, 0xCCCC0003), (0x207, 0xDDDD0004)]
    for i, w in enumerate(wants):
        assert recs[i] == w, (i, recs[i], w)
    print("payload #2: first key state latched and flushed, 112-byte log")
    print("MENU-STATE PROBE FULL-CHAIN SIM PASS")


if __name__ == "__main__":
    main()
