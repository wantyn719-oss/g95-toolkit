#!/usr/bin/env python3
"""Full-chain Unicorn check: active base payload (68eb2f0a) + toggle plugin.

Starts at the real normal-mode payload at 0x847C0800, so the loader performs
its UI-first call, A: handle check, FS parse/open/getsize/read of
A:\\G95LDR.BIN, CRC, chunked copy, G95P header checks, guard set, and BLX into
the plugin's entry wrapper (0x847D0840, not 0x847D0020).

Then checks the selector install (A5), the UI hook install, the toggle state,
and runs the real site1 trampoline and UI event trampoline through ON/OFF/ON.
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
import g95_lut_toggle_build as B                                  # noqa: E402
import lumix_aes5 as aes                                         # noqa: E402
import lumix_upd as upd                                          # noqa: E402

ACTIVE_BASE = os.path.join(BASE, "artifacts/base/postboot1_probe/G95__V13.bin")
KEY = os.path.join(BASE, "g95-tools/g95_key.txt")
PLUGIN = B.OUT
LUT_PATH = os.path.join(BASE, "archive/experiments/lut_select/G95LUT.BIN")
LUT_SHA = "6bee52f24e83462c6634ebef96d465ac567f30d549138fd25e2743c4bb2e3969"

PAYLOAD_VA = 0x847C0800
PAYLOAD_FILE_OFF = 0x940800
GUARD = 0x847C0E00
UI_CALLEE = 0x841F3850
A_HANDLE = 0x05EC78C4
PATH_PLUGIN = b"A:\\G95LDR.BIN\x00"
PATH_LOG = B.S.PATH_LOG.rstrip(b"\x00").decode("latin1")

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
EVENT = 0x90000200
STACK = 0x90000800
ACTIVE = 0x075549B8 + 3 * 0x210C + 0x14E4
SECTION = 0x075549B8 + 0x14E4
ORIG_MAGIC = 0x90000104
R0_SENT = 0x90000108
R123_SENT = 0x9000010C

SEL_BL = B.S.assemble([f"bl #{B.S.TRAMP_VA:#x}"], B.S.HOOK_VA, "site1")
EVT_BL = B.S.assemble([f"bl #{B.EVT_TRAMP_VA:#x}"], B.EVT_HOOK_VA, "ui")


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
    assert payload[0x380:0x380 + len(PATH_PLUGIN)] == PATH_PLUGIN, \
        payload[0x380:0x380 + 0x20]
    return payload


def stock_pattern() -> bytes:
    b = bytearray(((i * 37 + 11) & 0xFF) ^ ((i >> 7) & 0xFF)
                  for i in range(B.STOCK_BYTES))
    b[0:4] = bytes([3, 0, 0, 0])
    return bytes(b)


def make_uc(payload: bytes, plugin: bytes, lut: bytes):
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((0x84000000, 0x100000), (0x84100000, 0x100000),
                       (0x84200000, 0x100000), (0x84340000, 0x10000),
                       (0x847C0000, 0x30000), (0x847F0000, 0x10000),
                       (0x07550000, 0x10000),
                       (0x06390000, 0x10000), (0x05EC0000, 0x10000),
                       (0x90000000, 0x1000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    uc.mem_write(PAYLOAD_VA, payload)
    uc.mem_write(A_HANDLE, struct.pack("<I", 1))
    uc.mem_write(GUARD, b"\x00\x00\x00\x00")

    # Unicorn rejects movw ip,#0x3851; replace the UI call with a literal load.
    patch = B.S.assemble(
        ["ldr r3, [pc, #0x368]", "blx r3", "nop", "nop", "nop"],
        PAYLOAD_VA + 6, "ui patch")
    assert len(patch) == 10, patch.hex()
    uc.mem_write(PAYLOAD_VA + 6, patch)
    uc.mem_write(PAYLOAD_VA + 0x370, struct.pack("<I", UI_CALLEE | 1))
    uc.mem_write(UI_CALLEE, B.S.assemble(["movw r0, #0x1234", "bx lr"],
                                         UI_CALLEE, "ui callee"))

    for addr in (DCACHE, DCACHE_CLEAN, ICACHE):
        uc.mem_write(addr, arm_bx_lr(addr))

    uc.mem_write(B.S.HOOK_VA, struct.pack("<I", B.S.HOOK_ORIG))
    uc.mem_write(B.EVT_HOOK_VA, struct.pack("<I", B.EVT_HOOK_ORIG))
    uc.mem_write(B.S.ORIG_RT, B.S.assemble([
        "push {r4, lr}",
        *B.S.mm("r4", R0_SENT), "str r0, [r4]",
        *B.S.mm("r4", R123_SENT),
        "str r0, [r4]", "str r1, [r4, #4]",
        "str r2, [r4, #8]", "str r3, [r4, #12]",
        *B.S.mm("r4", ORIG_MAGIC), "movs r3, #0x5a", "str r3, [r4]",
        "pop {r4, lr}", "bx lr",
    ], B.S.ORIG_RT, "orig"))

    uc.mem_write(SECTION, b"\xaa" * B.STOCK_BYTES)
    uc.mem_write(ACTIVE, stock_pattern())
    uc.mem_write(SENT1, b"\x00\xbf\x00\xbf")
    uc.mem_write(SENT2, b"\x00\xbf\x00\xbf")

    state = {"files": {"A:\\G95LDR.BIN": plugin, "A:\\G95LUT.BIN": lut},
             "handles": {}, "cur": "", "log": bytearray()}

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
        elif mode == 1 and path == PATH_LOG:
            h = len(state["handles"]) + 1
            state["handles"][h] = {"path": path, "pos": 0, "log": True}
            state["log"] = bytearray()
            uc.mem_write(uc.reg_read(UC_ARM_REG_R1), struct.pack("<I", h))
            uc.reg_write(UC_ARM_REG_R0, 0)
        else:
            uc.reg_write(UC_ARM_REG_R0, 1)
        ret(uc)

    def fs_getsize(uc, addr, size, _):
        ent = state["handles"].get(uc.reg_read(UC_ARM_REG_R0))
        n = len(state["files"][ent["path"]]) if ent and not ent["log"] else 0
        uc.mem_write(uc.reg_read(UC_ARM_REG_R1), struct.pack("<II", n, 0))
        uc.reg_write(UC_ARM_REG_R0, 0)
        ret(uc)

    def fs_read(uc, addr, size, _):
        ent = state["handles"].get(uc.reg_read(UC_ARM_REG_R0))
        if not ent or ent["log"]:
            uc.reg_write(UC_ARM_REG_R0, 1)
            ret(uc)
            return
        data = state["files"][ent["path"]]
        n = min(uc.reg_read(UC_ARM_REG_R2), len(data) - ent["pos"])
        uc.mem_write(uc.reg_read(UC_ARM_REG_R1),
                     data[ent["pos"]:ent["pos"] + n])
        uc.mem_write(uc.reg_read(UC_ARM_REG_R3), struct.pack("<I", n))
        ent["pos"] += n
        uc.reg_write(UC_ARM_REG_R0, 0)
        ret(uc)

    def fs_write(uc, addr, size, _):
        ent = state["handles"].get(uc.reg_read(UC_ARM_REG_R0))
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

    # The loader copies the plugin, then BLXes the wrapper. Patch the plugin's
    # ARM cache helper before the wrapper runs.
    def wrap_entry(uc, addr, size, _):
        uc.mem_write(B.S.HELPER_VA, arm_bx_lr(B.S.HELPER_VA))
    uc.hook_add(UC_HOOK_CODE, wrap_entry, begin=B.WRAP_VA, end=B.WRAP_VA)
    return uc, state


def run_payload(uc):
    uc.reg_write(UC_ARM_REG_LR, SENT1)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_R0, 0x79)
    uc.reg_write(UC_ARM_REG_R1, 0x90000100)
    uc.reg_write(UC_ARM_REG_R2, 0)
    try:
        uc.emu_start(PAYLOAD_VA | 1, SENT1, timeout=30_000_000,
                     count=8_000_000)
    except Exception as e:
        print("EMU ERROR", e, "PC", hex(uc.reg_read(UC_ARM_REG_PC)),
              "LR", hex(uc.reg_read(UC_ARM_REG_LR)),
              "SP", hex(uc.reg_read(UC_ARM_REG_SP)))
        raise


def run_site1(uc):
    uc.reg_write(UC_ARM_REG_LR, SENT2)
    uc.reg_write(UC_ARM_REG_R0, ACTIVE)
    uc.reg_write(UC_ARM_REG_R1, 0x11111111)
    uc.reg_write(UC_ARM_REG_R2, 0x22222222)
    uc.reg_write(UC_ARM_REG_R3, 0x33333333)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.emu_start(B.S.TRAMP_VA | 1, SENT2, timeout=5_000_000, count=500_000)


def run_event(uc, evt_type: int):
    uc.mem_write(EVENT + 8, struct.pack("<I", evt_type))
    uc.mem_write(STACK + 0x14, struct.pack("<I", EVENT))
    uc.reg_write(UC_ARM_REG_LR, SENT2)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_R0, 0x79)
    uc.reg_write(UC_ARM_REG_R1, 0x11111111)
    uc.reg_write(UC_ARM_REG_R2, 0x22222222)
    uc.reg_write(UC_ARM_REG_R3, 0x33333333)
    uc.emu_start(B.EVT_TRAMP_VA | 1, SENT2, timeout=5_000_000, count=500_000)
    return (uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1),
            uc.reg_read(UC_ARM_REG_R2), uc.reg_read(UC_ARM_REG_R3))


def slot(uc, addr: int):
    return struct.unpack("<I", bytes(uc.mem_read(addr, 4)))[0]


def main() -> None:
    payload = load_active_payload()
    print(f"active payload {len(payload)} bytes sha "
          f"{hashlib.sha256(payload).hexdigest()}")
    plugin = open(PLUGIN, "rb").read()
    lut = open(LUT_PATH, "rb").read()
    assert len(plugin) == B.PLUGIN_SIZE and len(lut) == 2948
    assert hashlib.sha256(lut).hexdigest() == LUT_SHA

    uc, st = make_uc(payload, plugin, lut)
    run_payload(uc)
    guard = slot(uc, GUARD)
    site = bytes(uc.mem_read(B.S.HOOK_VA, 4))
    evt = bytes(uc.mem_read(B.EVT_HOOK_VA, 4))
    log = bytes(st["log"])
    print(f"payload: guard={guard:#x} site1={site.hex()} ui={evt.hex()} "
          f"log={len(log)} bytes")
    print("log:", log.decode("latin1").replace("\n", " | "))

    assert guard == 0x600D0001, hex(guard)
    assert site == SEL_BL, site.hex()
    assert evt == EVT_BL, evt.hex()
    assert b"ST:A5\n" in log and b"S:007A\n" in log and b"RD:0B84\n" in log, log
    assert slot(uc, B.S.STATUS_SLOT) == 0xA5
    assert slot(uc, B.S.IDX_SLOT) == 0x7A
    assert slot(uc, B.S.CRC_SLOT) == 0xB9886F33
    assert slot(uc, B.TG_MAGIC) == B.TG_MAGIC_VAL
    assert slot(uc, B.TG_FLAG) == 1
    assert slot(uc, B.TG_INIT) == 0
    assert slot(uc, B.TG_SAVED) == 0
    print("loader -> wrapper: A5, both hooks installed, FLAG=1 INIT=0 SAVED=0")

    initial = bytes(uc.mem_read(ACTIVE, B.STOCK_BYTES))
    run_site1(uc)
    assert slot(uc, B.TG_SAVED) == 1
    assert bytes(uc.mem_read(B.STOCK_VA, B.STOCK_BYTES)) == initial
    active = bytes(uc.mem_read(ACTIVE, B.STOCK_BYTES))
    assert active[0xC:0xC + 2916] == lut[0x20:]
    assert active[4] == B.S.LUT_FLAGS and struct.unpack_from("<I", active, 8)[0] == 7
    assert active[0xB70:0xB78].hex() == "0100004c0058334c"
    assert bytes(uc.mem_read(SECTION, B.STOCK_BYTES)) == b"\xaa" * B.STOCK_BYTES
    assert slot(uc, ORIG_MAGIC) == 0x5A
    print("site1 ON: stock captured, Velvia written, bank0 untouched")

    r = run_event(uc, B.TG_TRIGGER)
    assert r == (0x79, EVENT, 0x14, 0x33333333), [hex(x) for x in r]
    assert slot(uc, B.TG_INIT) == 1 and slot(uc, B.TG_FLAG) == 1
    run_event(uc, B.TG_TRIGGER)
    assert slot(uc, B.TG_FLAG) == 0
    run_site1(uc)
    assert bytes(uc.mem_read(ACTIVE, B.STOCK_BYTES)) == initial
    assert slot(uc, B.S.COUNT_SLOT) == 1
    print("UI: first trigger keeps ON, second toggles OFF, stock restored")

    run_event(uc, B.TG_TRIGGER)
    assert slot(uc, B.TG_FLAG) == 1
    run_site1(uc)
    active = bytes(uc.mem_read(ACTIVE, B.STOCK_BYTES))
    assert active[0xC:0xC + 2916] == lut[0x20:]
    assert slot(uc, B.S.COUNT_SLOT) == 2
    print("UI third trigger: ON again, Velvia written, count=2")
    print("FULL CHAIN (loader + toggle plugin) SIM PASS")


if __name__ == "__main__":
    main()
