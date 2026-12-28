#!/usr/bin/env python3
"""Verifier for NOVA v13.2-zh (Minimal Read-Only Gyroflow Probe) — Rule 14 + Rule 15."""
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
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
    UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
    UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11, UC_ARM_REG_R12,
    UC_ARM_REG_SP,
)

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))

import g95_addr as A                                              # noqa: E402
import g95_gyro_probe_parse as GP                                 # noqa: E402
import g95_nova_v13_2_zh_build as V132                            # noqa: E402

IMG_PATH   = os.path.join(BASE, "artifacts/plugins/nova_v13_2_zh/G95LDR.BIN")
FONT_PATH  = os.path.join(BASE, "artifacts/plugins/nova_v13_2_zh/G95FONT.BIN")
META_PATH  = os.path.join(BASE, "artifacts/plugins/nova_v13_2_zh/build_meta.json")
V131_FONT  = os.path.join(BASE, "artifacts/plugins/nova_v13_1_zh/G95FONT.BIN")
PREFLIGHT  = os.path.join(BASE, "research/preflight/nova_v13_2_zh_2026-12-21.json")

STOP_VA = 0x09000000
SP_INIT = 0x08F00000


def _sha(p: str) -> str:
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def run_preflight(meta: dict, img: bytes, font: bytes) -> dict:
    checks = []

    def chk(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "pass": bool(ok), "detail": detail})
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" ({detail})" if detail else ""))
        if not ok:
            raise AssertionError(f"Preflight FAIL: {name}: {detail}")

    # 1. g95_addr, g95_addr_lint, g95_tag_lint
    r_addr = subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_addr.py")], capture_output=True, text=True)
    chk("g95_addr", r_addr.returncode == 0, "self-test PASS")
    r_lint = subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_addr_lint.py"),
                             os.path.join(BASE, "g95-tools/g95_nova_v13_2_zh_build.py")], capture_output=True, text=True)
    chk("g95_addr_lint", r_lint.returncode == 0, (r_lint.stdout + r_lint.stderr).strip()[:120])
    r_tag = subprocess.run([sys.executable, os.path.join(BASE, "g95-tools/g95_tag_lint.py"),
                            os.path.join(BASE, "g95-tools/g95_nova_v13_2_zh_build.py")], capture_output=True, text=True)
    chk("g95_tag_lint", r_tag.returncode == 0, (r_tag.stdout + r_tag.stderr).strip()[:120])

    # 2. Plugin header & CRC32
    magic, ver, sz, entry, load_va, stored_crc, f1, f2 = struct.unpack_from("<4sIIIIIII", img, 0)
    z = bytearray(img)
    struct.pack_into("<I", z, 0x14, 0)
    calc_crc = zlib.crc32(z) & 0xFFFFFFFF
    chk("plugin_hdr_crc32", magic == b"G95P" and sz == len(img) == 131024 and load_va == V132.PLUGIN_LOAD and calc_crc == stored_crc,
        f"crc={stored_crc:08x}")

    # 3. Font v2 byte-parity with hardware-verified v13.1-zh!
    fsha = _sha(FONT_PATH)
    v131_fsha = _sha(V131_FONT)
    chk("font_v2_parity_v131", fsha == v131_fsha, f"sha={fsha[:12]}...")

    # 4. Buffer guard bands & untouched reserved regions
    gp = meta["gyro_probe"]
    font_va = int(meta["font"]["va"], 16)
    buf_va = int(gp["buf_va"], 16)
    clr = int(gp["clr_bytes"])
    chk("gyro_buf_guards",
        buf_va >= V132.PAD_LO_VA + 256 and buf_va + clr <= font_va - 0x700 and clr >= gp["total_max_bytes"],
        f"lo={buf_va - V132.PAD_LO_VA} B, hi={font_va - (buf_va + clr)} B, clr={clr}")
    chk("gyro_bss_zeroed", not any(img[V132.GYRO_BSS_OFF:V132.GYRO_BSS_OFF + V132.GYRO_BSS_MAX]))
    chk("widths_legacy_zeroed", not any(img[V132.WIDTH_OFF:V132.WIDTH_OFF + V132.WIDTH_MAX]))
    chk("reserve_zeroed", not any(img[V132.RESERVE_OFF:V132.FILMS_OFF]), f"free={meta['reserve_free']} B")
    chk("gyro_path_nul", img[V132.GYRO_PATH_OFF:V132.GYRO_PATH_OFF + len(V132.PATH_GYRO)] == V132.PATH_GYRO)

    report = {"version": "NOVA v13.2-zh", "date": "2026-12-21", "sha256": _sha(IMG_PATH),
              "font_sha256": fsha, "passed": len(checks), "total": len(checks), "checks": checks}
    os.makedirs(os.path.dirname(PREFLIGHT), exist_ok=True)
    with open(PREFLIGHT, "w", encoding="utf-8") as fp:
        json.dump(report, fp, indent=2, ensure_ascii=False)
    print(f"Preflight v13.2: {len(checks)}/{len(checks)} PASS -> {PREFLIGHT}")
    return report


def run_isa_audit(img: bytes, meta: dict) -> None:
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    md.detail = False
    allowed_bls = {V132.FS_PARSE, V132.FS_OPEN, V132.FS_WRITE, V132.FS_CLOSE, V132.FS_FLUSH,
                   V132.FS_WRITE_VA, V132.GYRO_TICK_VA}
    for name in ("bg_task_tramp", "bg_task_v132", "gyro_tick_v132"):
        b = meta["budget"][name]
        off = int(b["off"], 16)
        va = V132.PLUGIN_LOAD + off
        code = img[off:off + b["len"]]
        insns = list(md.disasm(code, va))
        assert len(insns) > 0
        for ins in insns:
            assert ins.mnemonic not in ("udiv", "sdiv"), f"Forbidden DIV in {name} @ {ins.address:#x}"
            if ins.mnemonic in ("bl", "b.w"):
                tgt = int(ins.op_str.lstrip("#"), 0)
                if not (va <= tgt < va + b["len"]):
                    assert tgt in allowed_bls or tgt == V132.BG_V132_VA, f"Rogue {ins.mnemonic} in {name}: {tgt:#x}"
    # Confirm bg_task_tramp is exact 4-byte `b.w bg_task_v132`
    t_ins = list(md.disasm(img[V132.BG_TASK_OFF:V132.BG_TASK_OFF + 4], V132.BG_TASK_VA))
    assert len(t_ins) == 1 and t_ins[0].mnemonic == "b.w" and int(t_ins[0].op_str.lstrip("#"), 0) == V132.BG_V132_VA
    print("Gate V13.2-ISA: PASS (bg_task_tramp + bg_task_v132 + gyro_tick_v132: 0 DIV, 0 rogue BL, N13G)")


def _make_emu(img: bytes, font_va: int) -> tuple[Uc, dict]:
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    # Map plugin/pad [0x847A0000, 0x84800000)
    uc.mem_map(0x847A0000, 0x60000)
    uc.mem_write(0x847A0000, b"\xFF" * 0x20000)                 # lower pad initialized to 0xFF!
    uc.mem_write(V132.PLUGIN_LOAD, img)
    # Map firmware stub page + RAM regions
    uc.mem_map(0x84160000, 0x10000)                             # FS_OPEN/WRITE/CLOSE
    uc.mem_map(0x841F0000, 0x10000)                             # FS_PARSE + TICK_NOW
    uc.mem_map(0x84240000, 0x10000)                             # FS_FLUSH
    uc.mem_map(0x05EC0000, 0x10000)                             # REC_STATE_VA + BIS_PTR_BASE_VA
    uc.mem_map(0x05F90000, 0x20000)                             # BIS_FLAG_A_VA + BIS_FLAG_B_VA
    uc.mem_map(0x06390000, 0x10000)                             # LOWBUF (0x0639A140)
    uc.mem_map(0x07000000, 0x10000)                             # mock BIS struct
    uc.mem_map(0x08E00000, 0x210000)                            # stack + STOP_VA
    # Stub hook targets (bx lr)
    stub_bx = b"\x70\x47"
    fake_fns = {
        V132.TICK_NOW_VA: "tick",
        V132.CARD_PRESENT_FN & ~1: "card",
        V132.FS_PARSE: "parse",
        V132.FS_OPEN: "open",
        V132.FS_WRITE: "write",
        V132.FS_CLOSE: "close",
        V132.FS_FLUSH: "flush",
    }
    uc.mem_map(V132.CARD_PRESENT_FN & ~0xFFF, 0x1000)
    for addr in fake_fns:
        uc.mem_write(addr, stub_bx)

    # Set STATE_MAGIC = N13G
    uc.mem_write(V132.STATE_VA + 0x00, struct.pack("<I", V132.STATE_MAGIC))
    # Place valid 'NVF2' tag at FONT_TAG_VA
    meta = json.load(open(META_PATH, encoding="utf-8"))
    uc.mem_write(int(meta["font"]["tag_va"], 16), b"NVF2")

    st = {
        "tick": 100000,
        "card_present": 1,
        "fs_calls": [],
        "files": {},
        "cur_buf": bytearray(),
        "cur_path": "",
        "handle": 0x42,
        "open_count": 0,
    }

    def hook(uc_: Uc, addr: int, size: int, _ud) -> None:
        kind = fake_fns.get(addr)
        if not kind:
            return
        if kind == "tick":
            uc_.reg_write(UC_ARM_REG_R0, st["tick"])
            # AAPCS clobber r1-r3, r12
            for r in (UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R12):
                uc_.reg_write(r, 0xA5A50000)
        elif kind == "card":
            uc_.reg_write(UC_ARM_REG_R0, st["card_present"])
        elif kind == "parse":
            p_addr = uc_.reg_read(UC_ARM_REG_R0)
            out_a = uc_.reg_read(UC_ARM_REG_R1)
            out_b = uc_.reg_read(UC_ARM_REG_R2)
            raw_p = bytes(uc_.mem_read(p_addr, 32)).split(b"\x00", 1)[0].decode("ascii")
            st["cur_path"] = raw_p
            st["fs_calls"].append(("parse", raw_p))
            uc_.mem_write(out_a, struct.pack("<I", 1))
            uc_.mem_write(out_b, struct.pack("<I", 2))
            uc_.reg_write(UC_ARM_REG_R0, 0)
        elif kind == "open":
            h_ptr = uc_.reg_read(UC_ARM_REG_R1)
            st["open_count"] += 1
            st["cur_buf"] = bytearray()
            st["fs_calls"].append(("open", st["cur_path"]))
            uc_.mem_write(h_ptr, struct.pack("<I", st["handle"]))
            uc_.reg_write(UC_ARM_REG_R0, 0)
        elif kind == "write":
            h = uc_.reg_read(UC_ARM_REG_R0)
            buf_va = uc_.reg_read(UC_ARM_REG_R1)
            ln = uc_.reg_read(UC_ARM_REG_R2)
            w_ptr = uc_.reg_read(UC_ARM_REG_R3)
            sp = uc_.reg_read(UC_ARM_REG_SP)
            a5, a6 = struct.unpack("<II", uc_.mem_read(sp, 8))
            assert h == st["handle"]
            assert a5 == 0 and a6 == 0, f"Unexpected FS_WRITE arg5/arg6: {a5}, {a6}"
            assert buf_va < 0x10000000, f"HwFS VIOLATION: FS_WRITE buffer >= 0x10000000: {buf_va:#x}"
            assert buf_va == V132.LOWBUF, f"Expected LOWBUF {V132.LOWBUF:#x}, got {buf_va:#x}"
            assert 0 < ln <= V132.GYRO_CHUNK_SZ, f"Chunk too large: {ln}"
            chunk = bytes(uc_.mem_read(buf_va, ln))
            st["cur_buf"].extend(chunk)
            st["fs_calls"].append(("write", buf_va, ln))
            uc_.mem_write(w_ptr, struct.pack("<I", ln))
            uc_.reg_write(UC_ARM_REG_R0, 0)
        elif kind == "close":
            st["files"][st["cur_path"]] = bytes(st["cur_buf"])
            st["fs_calls"].append(("close", len(st["cur_buf"])))
            uc_.reg_write(UC_ARM_REG_R0, 0)
        elif kind == "flush":
            st["fs_calls"].append(("flush",))
            uc_.reg_write(UC_ARM_REG_R0, 0)

    uc.hook_add(UC_HOOK_CODE, hook)
    return uc, st


def call_tick(uc: Uc) -> int:
    # Poison caller-saved + verify callee-saved preserved!
    saved = {r: 0x11110000 + i for i, r in enumerate([
        UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7,
        UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11,
    ])}
    for r, v in saved.items():
        uc.reg_write(r, v)
    for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R12):
        uc.reg_write(r, 0xCAFEBABE)
    uc.reg_write(UC_ARM_REG_SP, SP_INIT)
    uc.reg_write(UC_ARM_REG_LR, STOP_VA | 1)
    uc.emu_start(V132.GYRO_TICK_VA | 1, STOP_VA)
    for r, v in saved.items():
        assert uc.reg_read(r) == v, f"AAPCS clobber on reg {r}"
    assert uc.reg_read(UC_ARM_REG_SP) == SP_INIT, "SP leak!"
    return uc.reg_read(UC_ARM_REG_R0)


def run_gyro_e2e(img: bytes, meta: dict) -> None:
    font_va = int(meta["font"]["va"], 16)
    tag_va = int(meta["font"]["tag_va"], 16)
    buf_va = V132.GYRO_BUF_VA
    clr = V132.GYRO_CLR_BYTES

    # Case 1: Fail-closed when NVF2 missing
    uc, st = _make_emu(img, font_va)
    uc.mem_write(tag_va, b"BAD!")
    uc.mem_write(V132.REC_STATE_VA, struct.pack("<I", 5))
    assert call_tick(uc) == 50
    assert struct.unpack("<I", uc.mem_read(V132.GYRO_BSS_VA + V132.GB_ACTIVE, 4))[0] == 0
    assert all(b == 0xFF for b in uc.mem_read(V132.PAD_LO_VA, font_va - V132.PAD_LO_VA))

    # Case 2: Bad/NULL bis_ptr must NOT crash and writes zeros
    uc, st = _make_emu(img, font_va)
    uc.mem_write(V132.REC_STATE_VA, struct.pack("<I", 6))
    for bad in (0x00000000, 0xDEADBEEF, 0x05000003, 0x95000000):
        uc.mem_write(V132.BIS_PTR_BASE_VA + 0x58, struct.pack("<I", bad))
        assert call_tick(uc) == 10
        st["tick"] += 16875
    rec0 = uc.mem_read(buf_va + 64, 432)
    assert struct.unpack_from("<I", rec0, 0x08)[0] == 0
    assert not any(rec0[0x10:0x1A8])

    # Case 3: Short glitch (< 10 ticks) -> clears pad to 0xFF, 0 FS calls
    uc.mem_write(V132.REC_STATE_VA, struct.pack("<I", 0))
    assert call_tick(uc) == 50
    assert struct.unpack("<I", uc.mem_read(V132.GYRO_BSS_VA + V132.GB_ACTIVE, 4))[0] == 0
    assert len(st["fs_calls"]) == 0
    assert all(b == 0xFF for b in uc.mem_read(V132.PAD_LO_VA, font_va - V132.PAD_LO_VA))

    # Case 4: Full 2-phase capture (64 full + 25 compact) + bounce during settle + HwFS LOWBUF flush + pad restore
    uc, st = _make_emu(img, font_va)
    bis_mock = 0x07001000
    uc.mem_write(V132.BIS_PTR_BASE_VA + 0x58, struct.pack("<I", bis_mock))
    uc.mem_write(V132.BIS_FLAG_A_VA + 0x02, struct.pack("<H", 0x0400))
    uc.mem_write(V132.BIS_FLAG_B_VA + 0x24, struct.pack("<H", 0x1000))
    uc.mem_write(V132.REC_STATE_VA, struct.pack("<I", 6))

    for i in range(89):
        # Update mock BIS FIFO with deterministic unique values per tick i
        f0 = struct.pack("<48i", *[i * 1000 + k for k in range(48)])
        f1 = struct.pack("<48i", *[-(i * 1000 + k * 2) for k in range(48)])
        rt874 = struct.pack("<3i", 100 + i, -200 - i, 300 + i)
        rt434 = struct.pack("<3i", 11 + i, 22 + i, 33 + i)
        uc.mem_write(bis_mock + 0x6F4, f0)
        uc.mem_write(bis_mock + 0x7B4, f1)
        uc.mem_write(bis_mock + 0x874, rt874)
        uc.mem_write(bis_mock + 0x434, rt434)
        assert call_tick(uc) == 10
        st["tick"] += 16875

    # Stop recording
    uc.mem_write(V132.REC_STATE_VA, struct.pack("<I", 0))
    assert call_tick(uc) == 50
    assert struct.unpack("<I", uc.mem_read(V132.GYRO_BSS_VA + V132.GB_ACTIVE, 4))[0] == 2

    # 9 settle ticks, then bounce REC=6 once (must pause & reset settle!), then 10 clean settle ticks
    for _ in range(9):
        assert call_tick(uc) == 50
    assert len(st["fs_calls"]) == 0
    uc.mem_write(V132.REC_STATE_VA, struct.pack("<I", 6))
    assert call_tick(uc) == 50
    assert len(st["fs_calls"]) == 0
    uc.mem_write(V132.REC_STATE_VA, struct.pack("<I", 0))
    for _ in range(9):
        assert call_tick(uc) == 50
    assert len(st["fs_calls"]) == 0
    assert call_tick(uc) == 50  # 10th tick -> FLUSH!

    assert "A:\\G95GYRO.BIN" in st["files"], "A:\\G95GYRO.BIN was not written!"
    blob = st["files"]["A:\\G95GYRO.BIN"]
    want_len = 64 + 64 * 432 + 25 * 40
    assert len(blob) == want_len, (len(blob), want_len)
    assert struct.unpack("<I", uc.mem_read(V132.GYRO_BSS_VA + V132.GB_ACTIVE, 4))[0] == 3
    # Lower pad MUST be 100% restored to 0xFF!
    assert all(b == 0xFF for b in uc.mem_read(V132.PAD_LO_VA, font_va - V132.PAD_LO_VA)), "Lower pad not restored to 0xFF!"

    # Parse through g95_gyro_probe_parse.py and assert exact values!
    with tempfile.TemporaryDirectory() as td:
        pbin = os.path.join(td, "G95GYRO.BIN")
        pgcsv = os.path.join(td, "out.gcsv")
        open(pbin, "wb").write(blob)
        parsed = GP.parse_gyro_bin(pbin)
        assert len(parsed["full"]) == 64 and len(parsed["cmp"]) == 25
        assert parsed["bis_ptr0"] == bis_mock and parsed["rec0"] == 6
        assert parsed["full"][0]["fa"] == 0x0400 and parsed["full"][0]["fb"] == 0x1000
        assert parsed["full"][63]["f0"][0] == tuple(63 * 1000 + k for k in range(16))
        assert parsed["full"][63]["f1"][2] == tuple(-(63 * 1000 + (32 + k) * 2) for k in range(16))
        assert parsed["full"][63]["rt874"] == (163, -263, 363)
        assert parsed["full"][63]["rt434"] == (74, 85, 96)
        assert parsed["cmp"][0]["f0_last"] == (64 * 1000 + 15, 64 * 1000 + 31, 64 * 1000 + 47)
        assert parsed["cmp"][24]["rt874"] == (188, -288, 388)
        GP.export_gcsv(parsed, pgcsv, "rt874", 0.001, 1.0 / 1687500.0)
        lines = open(pgcsv, encoding="ascii").read().strip().splitlines()
        assert len(lines) == 7 + 89 and lines[0] == "GYROFLOW IMU LOG"

    # Second clip after GB_ACTIVE==3 must be ignored (no overwrite!)
    n_calls = len(st["fs_calls"])
    uc.mem_write(V132.REC_STATE_VA, struct.pack("<I", 6))
    assert call_tick(uc) == 50
    assert len(st["fs_calls"]) == n_calls

    print(f"Gate V13.2-GYRO-CAPTURE-E2E: PASS (5/5 cases: NVF2 fail-closed, bad ptrs, glitch<10, "
          f"64+25 HwFS LOWBUF {want_len:,} B + exact parse/gcsv + pad 0xFF restore, single-shot)")


def main() -> None:
    meta = json.load(open(META_PATH, encoding="utf-8"))
    img = open(IMG_PATH, "rb").read()
    font = open(FONT_PATH, "rb").read()
    run_preflight(meta, img, font)
    run_isa_audit(img, meta)
    run_gyro_e2e(img, meta)
    print("\nALL NOVA v13.2-zh VERIFICATION GATES PASS")


if __name__ == "__main__":
    main()
