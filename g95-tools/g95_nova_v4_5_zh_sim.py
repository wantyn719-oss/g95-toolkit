#!/usr/bin/env python3
"""Rule 14 High-Fidelity Unicorn Regression Suite + WYSIWYG PNG Render for G95 NOVA v4.5 ZH."""
from __future__ import annotations

import os
import struct
import sys
import zlib

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import unicorn as U                                               # noqa: E402
import unicorn.arm_const as C                                       # noqa: E402
import g95_addr as A                                              # noqa: E402
import g95_nova_v1_sim as V1S                                     # noqa: E402
import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v2_sim as V2S                                     # noqa: E402
import g95_nova_v4_5_zh_build as B                                # noqa: E402

KEY_CHANGE_LINK = 0x0426FAB8
KEY_CHANGE_RT = A.program_link_to_runtime(KEY_CHANGE_LINK)
MEMCMP_LINK = 0x04385DE8
MEMCMP_RT = A.program_link_to_runtime(MEMCMP_LINK)
PREVIEW_PNG = os.path.join(B.OUT_DIR, "preview_home_v45.png")


def r32(mu, addr: int) -> int:
    return struct.unpack("<I", mu.mem_read(addr, 4))[0]


def dump_viewport_png(mu, fb_va: int, path: str) -> None:
    def chunk(tag: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)

    scanlines = bytearray()
    for y in range(B.VIEW_H):
        row = mu.mem_read(fb_va + y * B.PANEL_STRIDE, B.VIEW_W * 4)
        scanlines.append(0)
        for x in range(B.VIEW_W):
            px = struct.unpack_from("<I", row, x * 4)[0]
            scanlines.extend(((px >> 24) & 0xFF, (px >> 16) & 0xFF, (px >> 8) & 0xFF))
    ihdr = struct.pack(">IIBBBBB", B.VIEW_W, B.VIEW_H, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(scanlines), 6)) + chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)


def setup_emu(img: bytes, prog: bytes, pb2: bytes, vfs: V1S.VirtualFS):
    mu = V2S.make_emu(img, prog, pb2, vfs)
    for pg in sorted({B.LOCK13_ACQ & ~0xFFF, B.LOCK13_REL & ~0xFFF, B.VIS_SITE & ~0xFFF,
                      B.VIS_APPLY & ~0xFFF, B.EGL_WAIT_CLIENT & ~0xFFF,
                      KEY_CHANGE_RT & ~0xFFF, MEMCMP_RT & ~0xFFF}):
        try:
            mu.mem_map(pg, 0x1000)
        except U.UcError:
            pass
    mu.mem_write(B.VIS_SITE, prog[0x041CFC5E - 0x04000000:0x041CFC5E - 0x04000000 + 4])
    mu.mem_write(KEY_CHANGE_RT, prog[KEY_CHANGE_LINK - 0x04000000:KEY_CHANGE_LINK - 0x04000000 + 0x50])
    mu.mem_write(MEMCMP_RT, bytes([0x00, 0x20, 0x70, 0x47]))
    for addr in (B.LOCK13_ACQ, B.LOCK13_REL, B.VIS_REAPPLY, B.VIS_APPLY, B.EGL_WAIT_CLIENT):
        mu.mem_write(addr, bytes([0x70, 0x47]))
    return mu


def main() -> None:
    B._sync_vas()
    V2.OUT = B.OUT
    V2.REPORT = B.REPORT

    img = open(B.OUT, "rb").read()
    prog = open(V2S.PROG, "rb").read()
    pb2 = open(V2S.PB2, "rb").read()
    vfs = V1S.VirtualFS()
    mu = setup_emu(img, prog, pb2, vfs)
    V2S.run_inst(mu)

    prev_ks_va = V2.KEY_STATE + 0x100
    mu.mem_write(prev_ks_va, b"\x00" * 0x54)
    sleep_resets = [0]

    def run_real_key_change() -> int:
        sp0 = 0x06C28000
        mu.reg_write(C.UC_ARM_REG_SP, sp0)
        mu.reg_write(C.UC_ARM_REG_R0, prev_ks_va)
        mu.reg_write(C.UC_ARM_REG_R1, V2.KEY_STATE)
        mu.reg_write(C.UC_ARM_REG_LR, V2S.SENTINEL | 1)
        mu.emu_start(KEY_CHANGE_RT | 1, V2S.SENTINEL)
        changed = mu.reg_read(C.UC_ARM_REG_R0)
        if changed:
            if r32(mu, prev_ks_va + 0x20) != r32(mu, V2.KEY_STATE + 0x20):
                sleep_resets[0] += 1
            mu.mem_write(prev_ks_va, bytes(mu.mem_read(V2.KEY_STATE, 0x54)))
        return changed

    def scan_tick(held: int, sw30: int = 0x00000101) -> tuple[int, int]:
        ks = V2.KEY_STATE
        def on_b(uc, addr, size, ud):
            uc.mem_write(ks, struct.pack("<IIII", held, held, 0, 0))
            uc.mem_write(ks + 0x20, struct.pack("<IIII", 0, 0, 0, 0))
            uc.mem_write(ks + 0x30, struct.pack("<I", sw30))
        mu.mem_write(V2.KEY_TARGET, bytes([0x70, 0x47]))
        hk = mu.hook_add(U.UC_HOOK_CODE, on_b, begin=V2.KEY_TARGET, end=V2.KEY_TARGET + 1)
        sp0 = 0x06C28000
        mu.reg_write(C.UC_ARM_REG_SP, sp0)
        mu.reg_write(C.UC_ARM_REG_R0, ks)
        mu.reg_write(C.UC_ARM_REG_LR, V2S.SENTINEL | 1)
        mu.emu_start(B.KEY_STUB_VA | 1, V2S.SENTINEL)
        mu.hook_del(hk)
        assert mu.reg_read(C.UC_ARM_REG_SP) == sp0
        ipc = run_real_key_change()
        return r32(mu, ks + 0x00), ipc

    def tap(key: int) -> None:
        scan_tick(key)
        scan_tick(0)

    # 1. Open NOVA -> dump WYSIWYG 864x480 PNG + verify Row 0 ("我的预设") text stays tightly inside X=44..180!
    for _ in range(49):
        scan_tick(0x10)
    k0, ipc_open = scan_tick(0x10)
    assert k0 == 0 and ipc_open == 1 and sleep_resets[0] == 1
    scan_tick(0)
    assert r32(mu, prev_ks_va + 0x20) == 0

    dump_viewport_png(mu, V2S.BUFA, PREVIEW_PNG)
    # Row 0 ("我的预设", 4 Chinese chars ~96px wide starting at X=44) must have NO bright pixels in X=200..490!
    y_r0 = 64 + 22
    mid_row0 = struct.unpack("<" + "I" * 290, mu.mem_read(V2S.BUFA + y_r0 * 4096 + 200 * 4, 290 * 4))
    assert all(px == 0x1E1E24FF for px in mid_row0), "Garbled/stretched text detected on Row 0!"

    # 2. Idle scans -> 0 IPC, 0 sleep resets
    before_idle = sleep_resets[0]
    for _ in range(10):
        k0, ipc_idle = scan_tick(0)
        assert k0 == 0 and ipc_idle == 0
    assert sleep_resets[0] == before_idle

    # 3. Repeated keypresses -> every press resets sleep timer; Page 4 Row 5 clear; Half-Shutter exit
    for _ in range(4):
        b = sleep_resets[0]
        k0, ipc_p = scan_tick(0x08)
        assert k0 == 0 and ipc_p == 1 and sleep_resets[0] == b + 1
        scan_tick(0)
    tap(0x02)
    assert r32(mu, V2.STATE_VA + V2.S_PAGE) == 4
    y_r5 = 64 + 5 * 59 + 20
    row5_sample = struct.unpack("<" + "I" * 520, mu.mem_read(V2S.BUFA + y_r5 * 4096 + 24 * 4, 520 * 4))
    assert all(px == 0x0B0B0EFF for px in row5_sample), "Row 5 residue detected!"

    k0, _ = scan_tick(0x100)
    assert r32(mu, V2.STATE_VA + V2.S_FLAGS) & 0x61 == 0
    assert k0 & 0x100 == 0x100
    assert r32(mu, prev_ks_va + 0x20) == 0

    print(f"SIM PASS (v4.5): Crisp WYSIWYG text ({PREVIEW_PNG}) + Keepalive ({sleep_resets[0]} resets, 0 idle IPC) + Half-Shutter!")


if __name__ == "__main__":
    main()
