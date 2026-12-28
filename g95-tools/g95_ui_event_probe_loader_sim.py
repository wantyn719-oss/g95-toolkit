#!/usr/bin/env python3
"""Full-chain Unicorn check: real 68eb2f0a payload + UI-event diagnostic plugin.

Starts at the real normal-mode payload (0x847C0800), lets it do the UI-first
call, A: gate, FS read of A:\\G95LDR.BIN, CRC/G95P checks, copy and guard set,
then runs the real plugin installer. The hook is then called with fake events;
a second payload run must log the 72-byte ring to A:\\G95EVT.BIN.

No camera, no SD card.
"""
from __future__ import annotations

import hashlib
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
import g95_ui_event_probe_build as B                              # noqa: E402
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
PATH_EVT = B.PATH_EVT.rstrip(b"\x00").decode("latin1")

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
EVENT = 0x90000200
NEW_BL = B.S.assemble([f"bl #{B.TRAMP_VA:#x}"], B.HOOK_VA, "hook")


def cstr(uc, addr: int) -> str:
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


def arm_bx_lr(addr: int) -> bytes:
    return B.S.assemble_arm("bx lr", addr, "arm bx lr")


def load_active_payload() -> bytes:
    base = open(ACTIVE_BASE, "rb").read()
    rep = upd.parse(base)
    key = bytes.fromhex(open(KEY, encoding="utf-8").read().strip())
    c = next(x for x in rep["components"] if x["name"] == "program")
    plain = aes.decode_cbc(base[c["offset"]:c["offset"] + c["size"]],
                           bytes.fromhex(c["iv"]), key)
    payload = plain[PAYLOAD_FILE_OFF:PAYLOAD_FILE_OFF + 0x400]
    assert payload[0x380:0x380 + len(PATH_PLUGIN)] == PATH_PLUGIN
    return payload


def make_uc(payload: bytes, plugin: bytes):
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((0x84000000, 0x100000), (0x84100000, 0x100000),
                       (0x84200000, 0x100000), (0x84340000, 0x10000),
                       (0x847C0000, 0x30000), (0x847F0000, 0x10000),
                       (0x06390000, 0x10000),
                       (0x05EC0000, 0x10000), (0x90000000, 0x1000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    uc.mem_write(PAYLOAD_VA, payload)
    uc.mem_write(A_HANDLE, struct.pack("<I", 1))
    uc.mem_write(GUARD, b"\x00\x00\x00\x00")

    # Unicorn rejects movw ip,#0x3851; replace the UI call with a literal load.
    patch = B.S.assemble(["ldr r3, [pc, #0x368]", "blx r3", "nop", "nop", "nop"],
                         PAYLOAD_VA + 6, "ui patch")
    assert len(patch) == 10
    uc.mem_write(PAYLOAD_VA + 6, patch)
    uc.mem_write(PAYLOAD_VA + 0x370, struct.pack("<I", UI_CALLEE | 1))
    uc.mem_write(UI_CALLEE, B.S.assemble(["movw r0, #0x1234", "bx lr"],
                                         UI_CALLEE, "ui callee"))

    for addr in (DCACHE, DCACHE_CLEAN, ICACHE):
        uc.mem_write(addr, arm_bx_lr(addr))

    # Postboot1 hook point: stock bytes. The plugin patches it.
    uc.mem_write(B.HOOK_VA, struct.pack("<I", B.HOOK_ORIG_WORD))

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
        elif mode == 1 and path == PATH_EVT:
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

    # The loader copies the plugin (including its ARM helper) after its CRC
    # check; patch the helper when the installer entry is reached.
    def plugin_entry(uc, addr, size, _):
        uc.mem_write(B.HELPER_VA, arm_bx_lr(B.HELPER_VA))
    uc.hook_add(UC_HOOK_CODE, plugin_entry,
                begin=B.INST_VA, end=B.INST_VA)
    return uc, state


def run_payload(uc):
    uc.reg_write(UC_ARM_REG_LR, SENT1)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_R0, 0x79)
    uc.reg_write(UC_ARM_REG_R1, 0x90000100)
    uc.reg_write(UC_ARM_REG_R2, 0)
    uc.emu_start(PAYLOAD_VA | 1, SENT1, timeout=20_000_000, count=5_000_000)


def run_hook(uc, evt_type: int):
    uc.mem_write(EVENT + 8, struct.pack("<I", evt_type))
    uc.mem_write(STACK + 0x14, struct.pack("<I", EVENT))
    uc.reg_write(UC_ARM_REG_LR, SENT2 | 1)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_R0, 0x79)
    uc.reg_write(UC_ARM_REG_R1, 0x11111111)
    uc.reg_write(UC_ARM_REG_R2, 0x22222222)
    uc.reg_write(UC_ARM_REG_R3, 0x33333333)
    uc.emu_start(B.TRAMP_VA | 1, SENT2, timeout=5_000_000, count=500_000)
    return (uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1),
            uc.reg_read(UC_ARM_REG_R2), uc.reg_read(UC_ARM_REG_R3))


def ring(uc):
    raw = bytes(uc.mem_read(B.RING_VA, B.RING_BYTES))
    magic, count = struct.unpack_from("<II", raw, 0)
    evs = list(struct.unpack_from("<16I", raw, 8))[:count]
    return magic, count, evs, raw


def main() -> None:
    payload = load_active_payload()
    print(f"active payload {len(payload)} bytes sha {hashlib.sha256(payload).hexdigest()}")
    plugin = open(PLUGIN, "rb").read()
    assert len(plugin) == B.PLUGIN_SIZE

    uc, st = make_uc(payload, plugin)
    run_payload(uc)
    guard = struct.unpack("<I", bytes(uc.mem_read(GUARD, 4)))[0]
    hook = bytes(uc.mem_read(B.HOOK_VA, 4))
    magic, count, evs, raw = ring(uc)
    assert uc.reg_read(UC_ARM_REG_R0) == 0x1234
    assert uc.reg_read(UC_ARM_REG_SP) == STACK
    assert guard == 0x600D0001, hex(guard)
    assert hook == NEW_BL, hook.hex()
    assert magic == B.RING_MAGIC and count == 0 and evs == []
    assert st["log"] == b""
    print("payload #1: plugin loaded, ring init, hook installed, guard=1, no log")

    r = run_hook(uc, 0x6D106)
    assert r == (0x79, EVENT, 0x14, 0x33333333), [hex(x) for x in r]
    assert struct.unpack("<I", bytes(uc.mem_read(GUARD, 4)))[0] == 0
    magic, count, evs, raw = ring(uc)
    assert count == 1 and evs == [0x6D106], (count, evs)
    print("hook: type 0x6D106 appended, guard=0")

    run_payload(uc)
    assert uc.reg_read(UC_ARM_REG_R0) == 0x1234
    assert struct.unpack("<I", bytes(uc.mem_read(GUARD, 4)))[0] == 0x600D0001
    assert bytes(st["log"]) == raw, (len(st["log"]), len(raw))
    print(f"payload #2: {len(st['log'])}-byte A:\\G95EVT.BIN equals ring")

    r = run_hook(uc, 0x6D101)
    magic, count, evs, raw = ring(uc)
    assert count == 2 and evs == [0x6D106, 0x6D101], (count, evs)
    run_payload(uc)
    assert bytes(st["log"]) == raw
    assert struct.unpack("<I", bytes(uc.mem_read(GUARD, 4)))[0] == 0x600D0001
    print("payload #3: second event logged, log/ring match")

    print("UI EVENT PROBE FULL-CHAIN SIM PASS")


if __name__ == "__main__":
    main()
