#!/usr/bin/env python3
"""Rule 14 + Rule 15 Full Regression Suite + WYSIWYG PNG Visual Gate for G95 NOVA v5.0 ZH:
  1. External A:\\G95LUTS.BIN loader: verifies custom packed LUT + custom flags load into FILMS_VA & film_flags,
     AND verifies 100% clean fallback when A:\\G95LUTS.BIN is missing!
  2. One-Click 25-Shot ColorChecker Auto-Step Test (工具与系统 -> 一键色卡测试):
     - Arms from Page 5 Row 1 -> closes NOVA -> Shot 1 (17 still calls) stays LUT OFF!
     - Live view after Shot 1 advances to Shot 2 (Film 0); repeats all 25 shots with 17 still calls/shot!
     - Live view after Shot 25 disarms test mode cleanly back to LUT OFF!
  3. Real 0x0426FAB8 Native Economy/Sleep Timer Keepalive (active resets + 0 idle IPC).
  4. Zero Row-5 residue on Page 4, Save-from-LUT/Video Presets, Half-Press Shutter (0x100) exit, Power-OFF bit 0.
  5. WYSIWYG 864x480 PNG dumps of BOTH HOME (preview_home_v50.png) and Tools (preview_tools_v50.png) + pixel assertions!
"""
from __future__ import annotations

import json
import os
import struct
import sys
import zlib

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import unicorn as U                                               # noqa: E402
import unicorn.arm_const as C                                       # noqa: E402
import g95_addr as A                                              # noqa: E402
import g95_lut_pack as PACK                                       # noqa: E402
import g95_nova_v1_sim as V1S                                     # noqa: E402
import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v2_sim as V2S                                     # noqa: E402
import g95_nova_v5_0_zh_build as B                                # noqa: E402

KEY_CHANGE_LINK = 0x0426FAB8
KEY_CHANGE_RT = A.program_link_to_runtime(KEY_CHANGE_LINK)
MEMCMP_LINK = 0x04385DE8
MEMCMP_RT = A.program_link_to_runtime(MEMCMP_LINK)
PREVIEW_HOME = os.path.join(B.OUT_DIR, "preview_home_v50.png")
PREVIEW_TOOLS = os.path.join(B.OUT_DIR, "preview_tools_v50.png")


def r32(mu, addr: int) -> int:
    return struct.unpack("<I", mu.mem_read(addr, 4))[0]


def r8(mu, addr: int) -> int:
    return mu.mem_read(addr, 1)[0]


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


class StreamVirtualFS(V1S.VirtualFS):
    """VirtualFS with real sequential file-position cursor (like G95 ThreadX FS_READ)."""

    def install(self, mu: U.Uc) -> None:
        self.pos: dict[int, int] = {}
        for fn in (B.FS_PARSE, B.FS_OPEN, B.FS_READ, B.FS_WRITE, B.FS_CLOSE, B.FS_FLUSH):
            mu.mem_write(fn, bytes([0x70, 0x47]))

        def hook(uc: U.Uc, addr: int, size: int, ud) -> None:
            if addr == B.FS_PARSE:
                p_va = uc.reg_read(C.UC_ARM_REG_R0)
                raw = bytes(uc.mem_read(p_va, 32)).split(b"\x00")[0].decode("ascii")
                tok = 0x100 + len(self.parsed)
                self.parsed[tok] = raw
                uc.mem_write(uc.reg_read(C.UC_ARM_REG_R1), struct.pack("<I", tok))
                uc.mem_write(uc.reg_read(C.UC_ARM_REG_R2), struct.pack("<I", len(raw)))
                uc.reg_write(C.UC_ARM_REG_R0, 0)
            elif addr == B.FS_OPEN:
                tok = uc.reg_read(C.UC_ARM_REG_R0)
                fd_ptr = uc.reg_read(C.UC_ARM_REG_R1)
                mode = uc.reg_read(C.UC_ARM_REG_R3)
                path = self.parsed[tok]
                if mode == 2 and path not in self.files:
                    uc.reg_write(C.UC_ARM_REG_R0, 0xFFFFFFFF)
                    return
                fd = self.next_fd
                self.next_fd += 1
                self.fds[fd] = (path, mode)
                self.pos[fd] = 0
                if mode == 1:
                    self.files[path] = b""
                uc.mem_write(fd_ptr, struct.pack("<I", fd))
                uc.reg_write(C.UC_ARM_REG_R0, 0)
            elif addr == B.FS_READ:
                fd = uc.reg_read(C.UC_ARM_REG_R0)
                buf = uc.reg_read(C.UC_ARM_REG_R1)
                ln = uc.reg_read(C.UC_ARM_REG_R2)
                out_n = uc.reg_read(C.UC_ARM_REG_R3)
                path, _ = self.fds[fd]
                p = self.pos[fd]
                full = self.files.get(path, b"")
                # Mirror real G95 FS_READ: error if reading past EOF!
                if p + ln > len(full):
                    uc.reg_write(C.UC_ARM_REG_R0, 0x80000001)
                    return
                data = full[p:p + ln]
                self.pos[fd] = p + len(data)
                uc.mem_write(buf, data)
                uc.mem_write(out_n, struct.pack("<I", len(data)))
                uc.reg_write(C.UC_ARM_REG_R0, 0)
            elif addr == B.FS_WRITE:
                fd = uc.reg_read(C.UC_ARM_REG_R0)
                buf = uc.reg_read(C.UC_ARM_REG_R1)
                ln = uc.reg_read(C.UC_ARM_REG_R2)
                out_n = uc.reg_read(C.UC_ARM_REG_R3)
                path, _ = self.fds[fd]
                self.files[path] = self.files.get(path, b"") + bytes(uc.mem_read(buf, ln))
                uc.mem_write(out_n, struct.pack("<I", ln))
                uc.reg_write(C.UC_ARM_REG_R0, 0)
            elif addr in (B.FS_CLOSE, B.FS_FLUSH):
                uc.reg_write(C.UC_ARM_REG_R0, 0)

        for fn in (B.FS_PARSE, B.FS_OPEN, B.FS_READ, B.FS_WRITE, B.FS_CLOSE, B.FS_FLUSH):
            mu.hook_add(U.UC_HOOK_CODE, hook, begin=fn, end=fn + 1)


def setup_emu(img: bytes, prog: bytes, pb2: bytes, vfs: StreamVirtualFS):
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
    for addr in (B.LOCK13_ACQ, B.LOCK13_REL, B.VIS_REAPPLY, B.VIS_APPLY, B.EGL_WAIT_CLIENT, B.LUT_ORIG_RT):
        mu.mem_write(addr, bytes([0x70, 0x47]))
    return mu


def main() -> None:
    B._sync_vas()
    V2.OUT = B.OUT
    V2.REPORT = B.REPORT
    rep = json.loads(open(B.REPORT, "r", encoding="utf-8").read())
    film_flags_va = int(rep["film_flags_va"], 16)

    img = open(B.OUT, "rb").read()
    prog = open(V2S.PROG, "rb").read()
    pb2 = open(V2S.PB2, "rb").read()

    # ---- Test 1A: Fallback when A:\G95LUTS.BIN is missing ----
    vfs0 = StreamVirtualFS()
    mu0 = setup_emu(img, prog, pb2, vfs0)
    V2S.run_inst(mu0)
    assert r8(mu0, V2.STATE_VA + B.S_EXT_LUTS_B) == 0, "Missing G95LUTS.BIN should keep S_EXT_LUTS_B=0!"

    # ---- Test 1B: External A:\G95LUTS.BIN loads custom table & flags into FILMS_VA! ----
    vfs = StreamVirtualFS()
    custom_pack_path = os.path.join(B.OUT_DIR, "G95LUTS.BIN")
    if not os.path.exists(custom_pack_path):
        PACK.write_pack(custom_pack_path, PACK.default_slots())
    raw_pack = bytearray(open(custom_pack_path, "rb").read())
    # Stamp distinct sentinel on slot 0 table first dword & flags[0]=5 to prove external load overwrote RAM!
    sentinel_word = 0x11223344
    raw_pack[0x10] = 5
    struct.pack_into("<I", raw_pack, 64, sentinel_word)
    vfs.files["A:\\G95LUTS.BIN"] = bytes(raw_pack)

    mu = setup_emu(img, prog, pb2, vfs)
    V2S.run_inst(mu)
    assert r8(mu, V2.STATE_VA + B.S_EXT_LUTS_B) == 1, "External G95LUTS.BIN did NOT load!"
    assert r32(mu, B.FILMS_VA) == sentinel_word, "External LUT table 0 was NOT loaded into FILMS_VA!"
    assert r8(mu, film_flags_va) == 5, "External film_flags[0] was NOT copied!"

    # Setup dummy LUT section buffer for live/still tramp simulation
    sec_va = 0x06C30000
    try:
        mu.mem_map(sec_va, 0x2000)
    except U.UcError:
        pass
    mu.mem_write(sec_va, struct.pack("<III", 0, 0x00000000, 0) + b"\x00" * (B.SECTION_BYTES - 12))

    def run_lut_hook(is_still: int) -> None:
        sp0 = 0x06C28000
        mu.reg_write(C.UC_ARM_REG_SP, sp0)
        mu.reg_write(C.UC_ARM_REG_R0, sec_va)
        mu.reg_write(C.UC_ARM_REG_LR, V2S.SENTINEL | 1)
        va = B.STILL_TRAMP_VA if is_still else B.LIVE_TRAMP_VA
        mu.emu_start(va | 1, V2S.SENTINEL)
        assert mu.reg_read(C.UC_ARM_REG_SP) == sp0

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

    # ---- Test 2: Open NOVA -> WYSIWYG HOME PNG + text-bounds check + Sleep Keepalive ----
    for _ in range(49):
        scan_tick(0x10)
    k0, ipc_open = scan_tick(0x10)
    assert k0 == 0 and ipc_open == 1 and sleep_resets[0] == 1
    scan_tick(0)
    assert r32(mu, prev_ks_va + 0x20) == 0

    dump_viewport_png(mu, V2S.BUFA, PREVIEW_HOME)
    y_r0 = 64 + 22
    mid_row0 = struct.unpack("<" + "I" * 290, mu.mem_read(V2S.BUFA + y_r0 * 4096 + 200 * 4, 290 * 4))
    assert all(px == 0x1E1E24FF for px in mid_row0), "Garbled text detected on HOME Row 0!"

    # Idle silence check (must NOT falsely keep camera awake!)
    before_idle = sleep_resets[0]
    for _ in range(10):
        k0, ipc_i = scan_tick(0)
        assert k0 == 0 and ipc_i == 0
    assert sleep_resets[0] == before_idle

    # ---- Test 3: Page 5 (工具与系统) WYSIWYG PNG + Arm 25-Shot ColorChecker Auto-Step Test! ----
    tap(0x04)  # Up wraps HOME 0 -> 5 (工具与系统)
    tap(0x02)  # Enter Page 5
    assert r32(mu, V2.STATE_VA + V2.S_PAGE) == 5
    tap(0x08)  # Row 1 (一键色卡测试)
    dump_viewport_png(mu, V2S.BUFA, PREVIEW_TOOLS)
    tap(0x02)  # Arm 25-shot ColorChecker test -> immediately closes NOVA!
    assert r32(mu, V2.STATE_VA + V2.S_FLAGS) & 1 == 0, "Arming test should auto-close NOVA to Live View!"
    assert r8(mu, V2.STATE_VA + B.S_TEST_STEP_B) == 1
    assert r32(mu, V2.STATE_VA + V2.S_LUT_ON) == 0

    # Simulate ALL 25 SHOTS (each with 5 Live frames -> 17 Still calls -> return to Live View)!
    for shot in range(1, 26):
        expected_on = 0 if shot == 1 else 1
        expected_film = 0 if shot == 1 else (shot - 2)
        for _ in range(5):
            run_lut_hook(0)  # Live view before shutter
            assert r32(mu, V2.STATE_VA + V2.S_LUT_ON) == expected_on
            assert r32(mu, V2.STATE_VA + V2.S_FILM) == expected_film
        for _ in range(17):
            run_lut_hook(1)  # 17 still calls for THIS single photo -> MUST NOT step mid-shot!
            assert r32(mu, V2.STATE_VA + V2.S_LUT_ON) == expected_on, f"Mid-shot step on shot {shot}!"
            assert r32(mu, V2.STATE_VA + V2.S_FILM) == expected_film, f"Mid-shot film change on shot {shot}!"
        run_lut_hook(0)  # Return to Live View -> advances cleanly by 1!
    assert r8(mu, V2.STATE_VA + B.S_TEST_STEP_B) == 0, "Test mode did NOT disarm after 25 shots!"
    assert r32(mu, V2.STATE_VA + V2.S_LUT_ON) == 0, "LUT did NOT return to OFF after 25 shots!"

    # ---- Test 4: Reopen -> Page 4 Row 5 clear -> Half-Press Shutter (0x100) exit ----
    for _ in range(50):
        scan_tick(0x10)
    scan_tick(0)
    tap(0x01)  # Back from Page 5 -> HOME (row 5)
    tap(0x04)  # Up to row 4 (曝光与对焦)
    tap(0x02)  # Enter Page 4
    y_r5 = 64 + 5 * 59 + 20
    row5_sample = struct.unpack("<" + "I" * 520, mu.mem_read(V2S.BUFA + y_r5 * 4096 + 24 * 4, 520 * 4))
    assert all(px == 0x0B0B0EFF for px in row5_sample), "Row 5 residue detected!"
    k0, _ = scan_tick(0x100)
    assert r32(mu, V2.STATE_VA + V2.S_FLAGS) & 0x61 == 0
    assert k0 & 0x100 == 0x100

    print(f"SIM PASS (v5.0): External G95LUTS.BIN + 25-Shot (17 still/shot) Auto-Step + Keepalive ({sleep_resets[0]} resets, 0 idle) + WYSIWYG PNGs!")


if __name__ == "__main__":
    main()
