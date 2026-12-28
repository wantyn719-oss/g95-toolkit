#!/usr/bin/env python3
"""Comprehensive Verifier for NOVA v13.8-zh (Scheme 1: Per-LUT Recipes + 7 HSL Presets + GYP1 v3 regression)."""
from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
import sys
import tempfile
import zlib
from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
from PIL import Image
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB
from unicorn.arm_const import (
    UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
    UC_ARM_REG_R12, UC_ARM_REG_SP,
)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_gyro_probe_parse as GP                                 # noqa: E402
import g95_nova_v13_4_zh_verify as V134V                          # noqa: E402
import g95_nova_v13_8_zh_build as V138                            # noqa: E402

IMG_PATH  = V138.OUT
FONT_PATH = V138.OUT_FONT
META_PATH = os.path.join(V138.OUT_DIR, "build_meta.json")
PROG_PATH = os.path.join(BASE, "firmware/decoded/03_program.bin")
PREFLIGHT = os.path.join(BASE, "research/preflight/nova_v13_8_zh_2026-12-21.json")
WYS_DIR   = os.path.join(V138.OUT_DIR, "wysiwyg")
FB_VA, STRIDE = 0x19D5C800, V138.PANEL_STRIDE


def _sha(p: str) -> str:
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def _make_v138_emu(img: bytes, font: bytes, prog: bytes, meta: dict) -> tuple[Uc, dict]:
    """Extend V134V._make_full_emu with full HwFS READ + WRITE + DCACHE_CLEAN_INV."""
    uc, st = V134V._make_full_emu(img, font, prog, meta)
    uc.mem_map(0x7C1C0000, 0x10000)
    # Replace open/read/write/close handling using a fresh higher-priority hook
    st["mode"] = 0
    st["open_ok"] = True
    st["read_pos"] = 0
    st["dcache_inv_calls"] = []
    st["written_bufs"] = []
    st["writes_during_rec"] = 0
    st["rec_state_ref"] = V138.REC_STATE_VA

    # ARM bx lr at DCACHE_CLEAN_INV, Thumb bx lr at FS_READ
    uc.mem_write(V138.DCACHE_CLEAN_INV, b"\x1e\xff\x2f\xe1")
    uc.mem_write(V138.FS_READ, b"\x70\x47")

    def fs_rw_hook(uc_: Uc, addr: int, _sz: int, _ud) -> None:
        if addr == V138.DCACHE_CLEAN_INV:
            st["dcache_inv_calls"].append((uc_.reg_read(UC_ARM_REG_R0), uc_.reg_read(UC_ARM_REG_R1)))
            for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R12):
                uc_.reg_write(r, 0xD0C10000)
        elif addr == V138.FS_OPEN:
            mode = uc_.reg_read(UC_ARM_REG_R3)
            st["mode"] = mode
            st["read_pos"] = 0
            if mode == 2:
                # Read open: fail if file missing!
                if st["cur_path"] not in st["files"]:
                    uc_.reg_write(UC_ARM_REG_R0, 0xE002)
                else:
                    uc_.mem_write(uc_.reg_read(UC_ARM_REG_R1), struct.pack("<I", st["handle"]))
                    uc_.reg_write(UC_ARM_REG_R0, 0)
            else:
                st["cur_buf"] = bytearray()
                uc_.mem_write(uc_.reg_read(UC_ARM_REG_R1), struct.pack("<I", st["handle"]))
                uc_.reg_write(UC_ARM_REG_R0, 0)
        elif addr == V138.FS_READ:
            buf_va = uc_.reg_read(UC_ARM_REG_R1)
            ln = uc_.reg_read(UC_ARM_REG_R2)
            out_n = uc_.reg_read(UC_ARM_REG_R3)
            sp = uc_.reg_read(UC_ARM_REG_SP)
            a5, a6 = struct.unpack("<II", uc_.mem_read(sp, 8))
            assert a5 == 0 and a6 == 0
            assert buf_va < 0x10000000, f"FS_READ high buffer forbidden! {buf_va:#x}"
            data = st["files"].get(st["cur_path"], b"")
            chunk = data[st["read_pos"] : st["read_pos"] + ln]
            st["read_pos"] += len(chunk)
            if chunk:
                uc_.mem_write(buf_va, chunk)
            uc_.mem_write(out_n, struct.pack("<I", len(chunk)))
            uc_.reg_write(UC_ARM_REG_R0, 0)
        elif addr == V138.FS_WRITE:
            rec_v = struct.unpack("<I", uc_.mem_read(st["rec_state_ref"], 4))[0]
            if rec_v != 0:
                st["writes_during_rec"] += 1
            st["written_bufs"].append((st["cur_path"], uc_.reg_read(UC_ARM_REG_R1), uc_.reg_read(UC_ARM_REG_R2)))
        elif addr == V138.FS_CLOSE:
            if st["mode"] == 1 and st["cur_path"]:
                st["files"][st["cur_path"]] = bytes(st["cur_buf"])
            uc_.reg_write(UC_ARM_REG_R0, 0)

    # Note: Unicorn runs hooks in LIFO/FIFO order; hook OPEN after V134V's hook so our return code wins!
    uc.hook_add(UC_HOOK_CODE, fs_rw_hook, begin=V138.DCACHE_CLEAN_INV, end=V138.DCACHE_CLEAN_INV)
    uc.hook_add(UC_HOOK_CODE, fs_rw_hook, begin=V138.FS_OPEN, end=V138.FS_OPEN)
    uc.hook_add(UC_HOOK_CODE, fs_rw_hook, begin=V138.FS_READ, end=V138.FS_READ)
    uc.hook_add(UC_HOOK_CODE, fs_rw_hook, begin=V138.FS_WRITE, end=V138.FS_WRITE)
    uc.hook_add(UC_HOOK_CODE, fs_rw_hook, begin=V138.FS_CLOSE, end=V138.FS_CLOSE)
    return uc, st


def _render(uc: Uc, out_png: str) -> None:
    uc.mem_write(FB_VA, b"\x00" * (V138.VIEW_H * STRIDE))
    V134V._call_arm(uc, V138.DRAW_VA, (FB_VA, STRIDE, 1))
    raw = bytes(uc.mem_read(FB_VA, V138.VIEW_H * STRIDE))
    arr = bytearray(V138.VIEW_W * V138.VIEW_H * 4)
    for y in range(V138.VIEW_H):
        row = raw[y * STRIDE : y * STRIDE + V138.VIEW_W * 4]
        for x in range(V138.VIEW_W):
            px = struct.unpack_from("<I", row, x * 4)[0]
            o = (y * V138.VIEW_W + x) * 4
            arr[o] = (px >> 24) & 0xFF
            arr[o + 1] = (px >> 16) & 0xFF
            arr[o + 2] = (px >> 8) & 0xFF
            arr[o + 3] = 255
    Image.frombytes("RGBA", (V138.VIEW_W, V138.VIEW_H), bytes(arr)).save(out_png)


def _read_ft(uc: Uc) -> tuple[int, ...]:
    return tuple(uc.mem_read(V138.STATE_VA + V138.S_FT_CONT_B, 5))


def _write_ft(uc: Uc, vals: tuple[int, ...]) -> None:
    uc.mem_write(V138.STATE_VA + V138.S_FT_CONT_B, bytes(vals))


def _read_slot(uc: Uc, slot: int) -> tuple[int, ...]:
    return tuple(uc.mem_read(V138.REC_BSS_VA + V138.RC_TAB + slot * 5, 5))


def main() -> None:
    meta = json.load(open(META_PATH, encoding="utf-8"))
    img, font, prog = open(IMG_PATH, "rb").read(), open(FONT_PATH, "rb").read(), open(PROG_PATH, "rb").read()
    checks = []

    def chk(n: str, ok: bool, d: str = "") -> None:
        checks.append({"name": n, "pass": bool(ok), "detail": d})
        print(f"  [{'PASS' if ok else 'FAIL'}] {n}" + (f" ({d})" if d else ""))
        if not ok:
            raise AssertionError(f"{n}: {d}")

    # ---- 1. Preflight 8/8 ----
    chk("g95_addr", subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_addr.py")], capture_output=True).returncode == 0)
    chk("g95_addr_lint", subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"), os.path.join(BASE, "g95-tools/g95_nova_v13_8_zh_build.py")], capture_output=True).returncode == 0)
    chk("g95_tag_lint", subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_tag_lint.py"), os.path.join(BASE, "g95-tools/g95_nova_v13_8_zh_build.py")], capture_output=True).returncode == 0)
    z = bytearray(img); struct.pack_into("<I", z, 0x14, 0)
    chk("plugin_hdr_crc32", img[:4] == b"G95P" and len(img) == 131024 and (zlib.crc32(z) & 0xFFFFFFFF) == struct.unpack_from("<I", img, 0x14)[0])
    chk("font_guard", meta["dbg_dump"]["font_guard_bytes"] >= 0x1000, f"{meta['dbg_dump']['font_guard_bytes']} B")
    chk("dirty_set_banned", meta["film_finetune"]["ps_dirty_set_written"] is False)
    chk("reserve_zeroed", not any(img[V138.RESERVE_OFF : V138.FILMS_OFF]), f"free={meta['reserve_free']} B")
    chk("rec_no_overlap", V138.STATE_VA + V138.S_FT_HSL_B < V138.REC_BSS_VA and V138.REC_BSS_VA + V138.REC_BSS_SZ < V138.ID_LUT_VA)
    open(PREFLIGHT, "w", encoding="utf-8").write(
        json.dumps({"version": "NOVA v13.8-zh", "sha256": _sha(IMG_PATH), "font_sha256": _sha(FONT_PATH),
                    "passed": len(checks), "total": len(checks), "checks": checks}, indent=2) + "\n"
    )
    print(f"Preflight v13.8: {len(checks)}/{len(checks)} PASS")

    # ---- 2. ISA & exact key_stub BL-order audit ----
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    allowed_bls = {
        V138.FS_PARSE, V138.FS_OPEN, V138.FS_READ, V138.FS_WRITE, V138.FS_CLOSE, V138.FS_FLUSH,
        V138.FS_WRITE_VA, V138.GYRO_TICK_VA, V138.DBG_DUMP_VA, V138.BG_V132_VA,
        V138.FILM_APPLY_VA, V138.LIVEND_VA, V138.VID_APPLY_VA, V138.AE_NIGHT_VA,
        V138.REDRAW_VA, V138.ERASE_VA, V138.VIS_REAP_VA, V138.KEY_TARGET,
        V138.TEXT_VA, V138.TEXT_V131_VA, V138.TOGGLE_VA, V138.FMT_U32_VA,
        V138.REC_SYNC_VA, V138.REC_SAVE_VA, V138.REC_RESET_VA, V138.REC_IO_VA,
    }
    key_bls = []
    audited = ("bg_task_v138", "gyro_tick_v137", "film_apply_v138", "dbg_dump_v138",
               "rec_sync_v138", "rec_save_v138", "rec_reset_v138", "rec_io_v138",
               "draw_v138", "key_stub_v138")
    for name in audited:
        b = meta["budget"][name]; off = int(b["off"], 16); va = V138.PLUGIN_LOAD + off
        for ins in md.disasm(img[off : off + b["len"]], va):
            assert ins.mnemonic not in ("udiv", "sdiv"), f"DIV in {name} @ {ins.address:#x}"
            if ins.mnemonic in ("bl", "b.w"):
                tgt = int(ins.op_str.lstrip("#"), 0)
                if not (va <= tgt < va + b["len"]):
                    assert tgt in allowed_bls, f"Rogue {ins.mnemonic} in {name} @ {ins.address:#x}: {tgt:#x}"
                if name == "key_stub_v138" and ins.mnemonic == "bl":
                    key_bls.append(tgt)
    want_key_bls = [
        V138.KEY_TARGET, V138.ERASE_VA, V138.VIS_REAP_VA, V138.REDRAW_VA,
        V138.LIVEND_VA, V138.REC_SYNC_VA,
        V138.REDRAW_VA, V138.ERASE_VA, V138.REDRAW_VA,
        V138.VID_APPLY_VA, V138.VID_APPLY_VA, V138.VID_APPLY_VA, V138.AE_NIGHT_VA,
        V138.REC_SAVE_VA,
        V138.VID_APPLY_VA, V138.LIVEND_VA,
        V138.REC_RESET_VA,
        V138.VID_APPLY_VA, V138.AE_NIGHT_VA,
        V138.REC_SYNC_VA, V138.REDRAW_VA, V138.ERASE_VA, V138.VIS_REAP_VA,
    ]
    assert key_bls == want_key_bls, f"key_stub BL mismatch:\n  got ={[hex(x) for x in key_bls]}\n  want={[hex(x) for x in want_key_bls]}"
    print(f"Gate V13.8-ISA: PASS ({len(audited)} sections, 0 DIV, 0 rogue BL, exact 23/23 key_stub BLs, N13M)")

    # ---- 3. Full Unicorn E2E Tests ----
    uc, st = _make_v138_emu(img, font, prog, meta)
    uc.mem_write(V138.STATE_VA + V138.V2.S_MAGIC, struct.pack("<I", V138.STATE_MAGIC))
    uc.mem_write(V138.REC_STATE_VA, struct.pack("<I", 0))
    uc.mem_write(V138.PS_DIRTY_SET_VA, struct.pack("<H", 0x0002))
    uc.mem_write(V138.PS_DIRTY_REQ_VA, struct.pack("<H", 0x0004))
    uc.mem_write(V138.STATE_VA + V138.S_PEEK_B, bytes([0]))
    rom_fam0 = bytes(uc.mem_read(V138.PS_FAM_RT_VA, V138.PS_FAM_SIZE))

    # T1: First boot (no G95REC.BIN on card) -> neutral, no stray file written!
    V134V._call_arm(uc, V138.REC_IO_VA)
    assert uc.mem_read(V138.REC_BSS_VA + V138.RC_LOADED, 1)[0] == 1
    assert struct.unpack("<I", uc.mem_read(V138.REC_BSS_VA + V138.RC_LOAD_OK, 4))[0] == 0
    assert "A:\\G95REC.BIN" not in st["files"]
    assert all(_read_slot(uc, s) == (3, 3, 3, 3, 0) for s in range(25))

    # T2: Independent Per-LUT Recipes (LUT 1 = 金橙翠绿 + high/shad/cont, LUT 2 = 复古青橙, Stock = neutral)
    uc.mem_write(V138.STATE_VA + V138.V2.S_LUT_ON, struct.pack("<I", 1))
    uc.mem_write(V138.STATE_VA + V138.V2.S_FILM, struct.pack("<I", 0))  # slot 1
    V134V._call_arm(uc, V138.REC_SYNC_VA)
    assert _read_ft(uc) == (3, 3, 3, 3, 0)
    _write_ft(uc, (4, 1, 5, 4, 6))                                    # 金橙翠绿!
    V134V._call_arm(uc, V138.REC_SAVE_VA)
    assert _read_slot(uc, 1) == (4, 1, 5, 4, 6)
    assert uc.mem_read(V138.REC_BSS_VA + V138.RC_DIRTY, 1)[0] == 1
    assert struct.unpack("<H", uc.mem_read(V138.PS_DIRTY_SET_VA, 2))[0] == 0x0002, "0x06393CD0 MUST stay untouched!"
    fam_g6 = bytes(uc.mem_read(V138.PS_FAM_RT_VA, V138.PS_FAM_SIZE))
    # Verify 金橙翠绿 (band 5 blue=-30%, band 0 red=+50%, band 3 green=+38%!)
    assert fam_g6[0x40] != rom_fam0[0x40] and fam_g6 != rom_fam0
    # Verify band 3 (sector 9 -> 0x40 + 9*2 = 0x52) increased vs ROM!
    assert fam_g6[0x52] > rom_fam0[0x52], f"Green band 3 must boost! got {fam_g6[0x52]} vs {rom_fam0[0x52]}"
    # Verify sector 0 (band 5 blue) dropped vs ROM!
    assert fam_g6[0x40] < rom_fam0[0x40], f"Blue band 5 must mute! got {fam_g6[0x40]} vs {rom_fam0[0x40]}"

    # Switch to LUT 2 (slot 2) -> auto-switches back to neutral & ROM!
    uc.mem_write(V138.STATE_VA + V138.V2.S_FILM, struct.pack("<I", 1))  # slot 2
    V134V._call_arm(uc, V138.REC_SYNC_VA)
    assert _read_ft(uc) == (3, 3, 3, 3, 0)
    assert bytes(uc.mem_read(V138.PS_FAM_RT_VA, V138.PS_FAM_SIZE)) == rom_fam0
    _write_ft(uc, (2, 3, 3, 2, 2))                                    # 复古青橙!
    V134V._call_arm(uc, V138.REC_SAVE_VA)
    assert _read_slot(uc, 2) == (2, 3, 3, 2, 2)

    # Switch to Stock (LUT OFF -> slot 0) -> neutral!
    uc.mem_write(V138.STATE_VA + V138.V2.S_LUT_ON, struct.pack("<I", 0))
    V134V._call_arm(uc, V138.REC_SYNC_VA)
    assert _read_ft(uc) == (3, 3, 3, 3, 0)

    # T3: DISP Peek Sandbox Isolation
    uc.mem_write(V138.STATE_VA + V138.S_PEEK_B, bytes([1]))
    uc.mem_write(V138.STATE_VA + V138.V2.S_LUT_ON, struct.pack("<I", 1))
    uc.mem_write(V138.STATE_VA + V138.V2.S_FILM, struct.pack("<I", 0))  # slot 1
    V134V._call_arm(uc, V138.REC_SYNC_VA)
    assert _read_ft(uc) == (4, 1, 5, 4, 6), "Peek must preview LUT 1's own recipe!"
    _write_ft(uc, (0, 0, 0, 0, 0))
    V134V._call_arm(uc, V138.REC_SAVE_VA)
    assert _read_slot(uc, 1) == (4, 1, 5, 4, 6), "Peek must NOT overwrite saved recipe!"
    uc.mem_write(V138.STATE_VA + V138.S_PEEK_B, bytes([0]))

    # T4: Recording guard + 200 ms debounce save + Cold-boot IEEE CRC-32 reload!
    uc.mem_write(V138.REC_STATE_VA, struct.pack("<I", 1))
    for _ in range(6):
        V134V._call_arm(uc, V138.REC_IO_VA)
    assert st["writes_during_rec"] == 0 and "A:\\G95REC.BIN" not in st["files"]

    uc.mem_write(V138.REC_STATE_VA, struct.pack("<I", 0))
    for _ in range(3):
        V134V._call_arm(uc, V138.REC_IO_VA)
    assert "A:\\G95REC.BIN" not in st["files"], "Must debounce 4 ticks!"
    V134V._call_arm(uc, V138.REC_IO_VA)
    rec_bin = st["files"]["A:\\G95REC.BIN"]
    assert len(rec_bin) == 148 and rec_bin[:4] == b"RCP1"
    calc_crc = zlib.crc32(rec_bin[:144]) & 0xFFFFFFFF
    got_crc = struct.unpack_from("<I", rec_bin, 144)[0]
    assert calc_crc == got_crc, f"CRC mismatch: {calc_crc:#x} vs {got_crc:#x}"
    assert uc.mem_read(V138.REC_BSS_VA + V138.RC_DIRTY, 1)[0] == 0
    assert struct.unpack("<I", uc.mem_read(V138.REC_BSS_VA + V138.RC_SAVE_CNT, 4))[0] == 1

    # Simulate battery pull (wipe REC_BSS_VA + S_FT_*)
    uc.mem_write(V138.REC_BSS_VA, b"\xFF" * V138.REC_BSS_SZ)
    _write_ft(uc, (3, 3, 3, 3, 0))
    V134V._call_arm(uc, V138.REC_IO_VA)
    assert struct.unpack("<I", uc.mem_read(V138.REC_BSS_VA + V138.RC_LOAD_OK, 4))[0] == 1
    assert _read_slot(uc, 0) == (3, 3, 3, 3, 0)
    assert _read_slot(uc, 1) == (4, 1, 5, 4, 6)
    assert _read_slot(uc, 2) == (2, 3, 3, 2, 2)
    uc.mem_write(V138.STATE_VA + V138.V2.S_LUT_ON, struct.pack("<I", 1))
    uc.mem_write(V138.STATE_VA + V138.V2.S_FILM, struct.pack("<I", 0))
    V134V._call_arm(uc, V138.REC_SYNC_VA)
    assert _read_ft(uc) == (4, 1, 5, 4, 6)

    # T5: Corrupt file fail-closed
    bad = bytearray(rec_bin); bad[25] ^= 0x55
    st["files"]["A:\\G95REC.BIN"] = bytes(bad)
    uc.mem_write(V138.REC_BSS_VA, b"\xFF" * V138.REC_BSS_SZ)
    V134V._call_arm(uc, V138.REC_IO_VA)
    assert struct.unpack("<I", uc.mem_read(V138.REC_BSS_VA + V138.RC_LOAD_OK, 4))[0] == 0
    assert all(_read_slot(uc, s) == (3, 3, 3, 3, 0) for s in range(25))

    # T6: Reset All neutralizes all 25 slots
    st["files"]["A:\\G95REC.BIN"] = rec_bin
    uc.mem_write(V138.REC_BSS_VA, b"\xFF" * V138.REC_BSS_SZ)
    V134V._call_arm(uc, V138.REC_IO_VA)
    assert _read_slot(uc, 1) == (4, 1, 5, 4, 6)
    V134V._call_arm(uc, V138.REC_RESET_VA)
    assert all(_read_slot(uc, s) == (3, 3, 3, 3, 0) for s in range(25))
    assert uc.mem_read(V138.REC_BSS_VA + V138.RC_DIRTY, 1)[0] == 1
    assert struct.unpack("<H", uc.mem_read(V138.PS_DIRTY_SET_VA, 2))[0] == 0x0002

    # T7: GYP1 v3 regression check
    bis = 0x7C1C5944
    uc.mem_write(V138.BIS_PTR_BASE_VA + 0x58, struct.pack("<I", bis))
    uc.mem_write(V138.REC_STATE_VA, struct.pack("<I", 1))
    for i in range(120):
        uc.mem_write(bis + 0x434, struct.pack("<3i", -1000 + i * 20, 2000 - i * 10, 0))
        uc.mem_write(bis + 0x440, struct.pack("<3i", -100 + i, 200 - i, -300 + i))
        uc.mem_write(bis + 0x494, struct.pack("<3i", 500 + i, -600 - i, 700 + i))
        assert V134V._call_arm(uc, V138.GYRO_TICK_VA) == 10
        st["tick"] = (st["tick"] - 18524) & 0xFFFFFFFF
    uc.mem_write(V138.REC_STATE_VA, struct.pack("<I", 0))
    for _ in range(11):
        V134V._call_arm(uc, V138.GYRO_TICK_VA)
    gblob = st["files"]["A:\\G95GYRO.BIN"]
    assert len(gblob) == 64 + 16 * 432 + 104 * 40
    with tempfile.TemporaryDirectory() as td:
        pb = os.path.join(td, "G95GYRO.BIN")
        open(pb, "wb").write(gblob)
        p = GP.parse_gyro_bin(pb)
        assert p["ver"] == 3 and len(p["full"]) == 16 and len(p["cmp"]) == 104
    print("Gate V13.8-E2E: PASS (T1..T7: Per-LUT + 金橙翠绿 + Peek sandbox + RCP1 148B CRC32 reload + Corrupt fail-closed + Reset All + GYP1 v3)")

    # ---- 4. WYSIWYG Visual Renders ----
    os.makedirs(WYS_DIR, exist_ok=True)
    uc.mem_write(V138.STATE_VA + V138.V2.S_LUT_ON, struct.pack("<I", 1))
    uc.mem_write(V138.STATE_VA + V138.V2.S_FILM, struct.pack("<I", 0))
    _write_ft(uc, (4, 1, 5, 4, 6))
    uc.mem_write(V138.STATE_VA + V138.V2.S_PAGE, struct.pack("<I", 1))
    uc.mem_write(V138.STATE_VA + V138.V2.S_ROW, struct.pack("<I", 5))
    _render(uc, os.path.join(WYS_DIR, "page1_film.png"))
    uc.mem_write(V138.STATE_VA + V138.V2.S_PAGE, struct.pack("<I", 5))
    uc.mem_write(V138.STATE_VA + V138.V2.S_ROW, struct.pack("<I", 4))
    _render(uc, os.path.join(WYS_DIR, "page5_about.png"))
    uc.mem_write(V138.STATE_VA + V138.V2.S_PAGE, struct.pack("<I", 9))
    uc.mem_write(V138.STATE_VA + V138.V2.S_ROW, struct.pack("<I", 4))
    _render(uc, os.path.join(WYS_DIR, "page9_finetune.png"))
    uc.mem_write(V138.STATE_VA + V138.V2.S_PAGE, struct.pack("<I", 8))
    uc.mem_write(V138.STATE_VA + V138.S_SP_ID_B, bytes([12]))
    uc.mem_write(V138.STATE_VA + V138.S_SP_SEL_B, bytes([6]))
    uc.mem_write(V138.STATE_VA + V138.S_SP_SCR_B, bytes([2]))
    _render(uc, os.path.join(WYS_DIR, "sp12_hsl.png"))
    print("WYSIWYG: rendered 4 PNGs in", WYS_DIR)
    print("ALL NOVA v13.8-zh VERIFICATION GATES PASS")


if __name__ == "__main__":
    main()
