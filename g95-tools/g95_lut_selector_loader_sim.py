#!/usr/bin/env python3
"""Full-chain Unicorn check: active base payload (68eb2f0a) + selector plugin.

Unlike g95_lut_selector_sim.py (which starts at the plugin entry), this test
starts at the real normal-mode payload at 0x847C0800, extracted by decrypting
the active base image. The payload therefore performs its own:
  * UI-first call to 0x841F3850
  * A: handle check at 0x05EC78C4
  * FS parse/open/getsize/read of A:\\G95LDR.BIN
  * runtime CRC32 table generation at 0x847C1000
  * G95P header checks, chunked copy to 0x847D0000, CRC check, guard set
  * BLX into the selector plugin

The selector then does its real work (G95LUT.BIN parse/read/CRC, table copy,
site1 hook install, trampoline copy, cache sync, G95LOG.TXT write). Finally
the trampoline is run with r0=bank3 and the active section is checked.

FS is modelled by Python hooks; the payload/plugin code is the real decrypted
code. The only patches are Unicorn instruction-decode workarounds and the
cache helpers (ARM bx lr), exactly as in the existing sims.
"""
from __future__ import annotations

import hashlib
import os
import struct
import sys
import zlib

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_PROT_ALL, UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R3, UC_ARM_REG_LR, UC_ARM_REG_SP,
                               UC_ARM_REG_PC)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_lut_selector_build as B                               # noqa: E402
import g95_lut_select as S                                       # noqa: E402
import lumix_aes5 as aes                                         # noqa: E402
import lumix_upd as upd                                          # noqa: E402

ACTIVE_BASE = os.path.join(BASE, "artifacts/base/postboot1_probe/G95__V13.bin")
KEY = os.path.join(BASE, "g95-tools/g95_key.txt")
PLUGIN = B.OUT
PAYLOAD_VA = 0x847C0800
PAYLOAD_FILE_OFF = 0x940800
GUARD = 0x847C0E00
MAGIC3 = 0x847C0108
UI_CALLEE = 0x841F3850
A_HANDLE = 0x05EC78C4
LOWBUF = B.LOWBUF
PATH_PLUGIN = b"A:\\G95LDR.BIN\x00"
PATH_LOG = B.PATH_LOG.rstrip(b"\x00").decode("latin1")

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
ACTIVE = 0x075549B8 + 3 * 0x210C + 0x14E4
SECTION = 0x075549B8 + 0x14E4
ORIG_MAGIC = 0x90000104
R0_SENT = 0x90000108
R123_SENT = 0x9000010C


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
    return B.assemble_arm("bx lr", addr, "arm bx lr")


def load_active_payload() -> tuple[bytes, bytes]:
    base = open(ACTIVE_BASE, "rb").read()
    rep = upd.parse(base)
    key = bytes.fromhex(open(KEY, encoding="utf-8").read().strip())
    c = next(x for x in rep["components"] if x["name"] == "program")
    plain = aes.decode_cbc(base[c["offset"]:c["offset"] + c["size"]],
                           bytes.fromhex(c["iv"]), key)
    payload = plain[PAYLOAD_FILE_OFF:PAYLOAD_FILE_OFF + 0x400]
    assert payload[0x380:0x380 + len(PATH_PLUGIN)] == PATH_PLUGIN, \
        payload[0x380:0x380 + 0x20]
    return payload, plain


def make_uc(payload: bytes, plugin: bytes, lut: bytes):
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    for base, size in ((0x84000000, 0x100000), (0x84100000, 0x100000),
                       (0x84200000, 0x100000), (0x84340000, 0x10000),
                       (0x847C0000, 0x30000), (0x07550000, 0x10000),
                       (0x06390000, 0x10000), (0x05EC0000, 0x10000),
                       (0x90000000, 0x1000)):
        uc.mem_map(base, size, UC_PROT_ALL)
    uc.mem_write(PAYLOAD_VA, payload)
    uc.mem_write(A_HANDLE, struct.pack("<I", 1))
    uc.mem_write(GUARD, b"\x00\x00\x00\x00")

    # Unicorn rejects movw ip,#0x3851; replace the UI call with a literal load.
    patch = B.assemble(["ldr r3, [pc, #0x368]", "blx r3", "nop", "nop", "nop"],
                       PAYLOAD_VA + 6, "ui patch")
    assert len(patch) == 10, patch.hex()
    uc.mem_write(PAYLOAD_VA + 6, patch)
    uc.mem_write(PAYLOAD_VA + 0x370, struct.pack("<I", UI_CALLEE | 1))
    uc.mem_write(UI_CALLEE, B.assemble(["movw r0, #0x1234", "bx lr"], UI_CALLEE,
                                       "ui callee"))

    # ARM cache helpers: model as bx lr (the CP15 ops are irrelevant here).
    for addr in (DCACHE, DCACHE_CLEAN, ICACHE):
        uc.mem_write(addr, arm_bx_lr(addr))

    # site1 hook: stock bytes; original function records r0-r3 and a magic.
    uc.mem_write(B.HOOK_VA, struct.pack("<I", B.HOOK_ORIG))
    uc.mem_write(B.ORIG_RT, B.assemble([
        "push {r4, lr}",
        *B.mm("r4", R0_SENT), "str r0, [r4]",
        *B.mm("r4", R123_SENT),
        "str r0, [r4]", "str r1, [r4, #4]", "str r2, [r4, #8]", "str r3, [r4, #12]",
        *B.mm("r4", ORIG_MAGIC), "movs r3, #0x5a", "str r3, [r4]",
        "pop {r4, lr}", "bx lr",
    ], B.ORIG_RT, "orig"))

    # bank0 sentinel and active bank3
    uc.mem_write(SECTION, b"\xaa" * 0xB78)
    uc.mem_write(ACTIVE, b"\xaa" * 0xB78)
    uc.mem_write(ACTIVE, bytes([3, 0, 0, 0]))

    state = {"files": {}, "handles": {}, "cur": "", "log": bytearray()}
    state["files"] = {"A:\\G95LDR.BIN": plugin, "A:\\G95LUT.BIN": lut}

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
    # check; patch the helper at the plugin entry, before the installer runs.
    def plugin_entry(uc, addr, size, _):
        uc.mem_write(B.HELPER_VA, arm_bx_lr(B.HELPER_VA))
    uc.hook_add(UC_HOOK_CODE, plugin_entry,
                begin=B.PLUGIN_LOAD, end=B.PLUGIN_LOAD)
    return uc, state


def run_payload(uc):
    uc.reg_write(UC_ARM_REG_LR, SENT1)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.reg_write(UC_ARM_REG_R0, 0x79)
    uc.reg_write(UC_ARM_REG_R1, 0x90000100)
    uc.reg_write(UC_ARM_REG_R2, 0)
    try:
        uc.emu_start(PAYLOAD_VA | 1, SENT1, timeout=20_000_000, count=5_000_000)
    except Exception as e:
        print("EMU ERROR", e, "PC", hex(uc.reg_read(UC_ARM_REG_PC)),
              "LR", hex(uc.reg_read(UC_ARM_REG_LR)),
              "SP", hex(uc.reg_read(UC_ARM_REG_SP)))
        raise


def run_tramp(uc):
    uc.reg_write(UC_ARM_REG_LR, SENT2)
    uc.reg_write(UC_ARM_REG_R0, ACTIVE)
    uc.reg_write(UC_ARM_REG_R1, 0x11111111)
    uc.reg_write(UC_ARM_REG_R2, 0x22222222)
    uc.reg_write(UC_ARM_REG_R3, 0x33333333)
    uc.reg_write(UC_ARM_REG_SP, STACK)
    uc.emu_start(B.TRAMP_VA | 1, SENT2, timeout=5_000_000, count=500_000)


def main() -> None:
    payload, plain = load_active_payload()
    print(f"active payload {len(payload)} bytes sha {hashlib.sha256(payload).hexdigest()}")
    plugin = open(PLUGIN, "rb").read()
    recs = S.load_pack(S.NOVALUTS)
    S.build(recs, 122, None, False)
    lut = open(S.OUT, "rb").read()
    assert len(plugin) == 0x600 and len(lut) == 0xB84

    uc, st = make_uc(payload, plugin, lut)
    run_payload(uc)
    r0 = uc.reg_read(UC_ARM_REG_R0)
    sp = uc.reg_read(UC_ARM_REG_SP)
    guard = struct.unpack("<I", bytes(uc.mem_read(GUARD, 4)))[0]
    hook = bytes(uc.mem_read(B.HOOK_VA, 4))
    tbl = bytes(uc.mem_read(B.LUT_VA, 2916))
    log = bytes(st["log"])
    print(f"payload: r0={r0:#x} sp={sp:#x} guard={guard:#x} hook={hook.hex()} "
          f"log={len(log)} bytes")
    print("log:", log.decode("latin1").replace("\n", " | "))
    assert r0 == 0x1234, hex(r0)
    assert sp == STACK, hex(sp)
    assert guard == 0x600D0001, hex(guard)
    assert hook == B.assemble([f"bl #{B.TRAMP_VA:#x}"], B.HOOK_VA, "hook")
    assert tbl == lut[0x20:], "selector table copy mismatch"

    hdr = lut[:0x20].hex().upper()
    text = log.decode("latin1")
    assert text.startswith("G95SEL1\n"), text[:32]
    assert f"HDR:{hdr}\n" in text, text
    assert "\nST:A5\n" in text, text
    assert "\nS:007A\n" in text, text
    assert "\nRD:0B84\n" in text, text
    assert struct.unpack("<I", bytes(uc.mem_read(B.MAGIC_SLOT, 4)))[0] == B.MAGIC
    assert struct.unpack("<I", bytes(uc.mem_read(B.STATUS_SLOT, 4)))[0] == 0xA5
    assert struct.unpack("<I", bytes(uc.mem_read(B.IDX_SLOT, 4)))[0] == 0x7A
    assert struct.unpack("<I", bytes(uc.mem_read(B.CRC_SLOT, 4)))[0] == 0xB9886F33

    run_tramp(uc)
    active = bytes(uc.mem_read(ACTIVE, 0xB78))
    bank0 = bytes(uc.mem_read(SECTION, 0xB78))
    assert active[0xC:0xC + 2916] == lut[0x20:], "active section table mismatch"
    assert active[4] == B.LUT_FLAGS and struct.unpack_from("<I", active, 8)[0] == 7
    assert active[0xB70:0xB78].hex() == "0100004c0058334c", active[0xB70:0xB78].hex()
    assert bank0 == b"\xaa" * 0xB78, "bank0 modified"
    assert struct.unpack("<I", bytes(uc.mem_read(R0_SENT, 4)))[0] == ACTIVE
    assert struct.unpack("<IIII", bytes(uc.mem_read(R123_SENT, 16))) == (
        ACTIVE, 0x11111111, 0x22222222, 0x33333333)
    assert struct.unpack("<I", bytes(uc.mem_read(ORIG_MAGIC, 4)))[0] == 0x5A
    assert struct.unpack("<I", bytes(uc.mem_read(B.COUNT_SLOT, 4)))[0] == 1
    assert bytes(uc.mem_read(B.UNIT_SLOT, 1))[0] == 3
    print("FULL CHAIN (loader + selector + trampoline) SIM PASS")


if __name__ == "__main__":
    main()
