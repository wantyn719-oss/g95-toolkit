#!/usr/bin/env python3
"""Read-only display probe: dump G95 plane/UI tables to A:\\G95DSP.BIN.

The plugin installs no hooks. The loader runs its entry once on the first
Playback; the entry copies fixed RAM structures into a low buffer and writes
them with the proven FS path. This answers, on real hardware:

  - UI display state 0x07E67C84 (EGL display/surface, DMP surface pointer)
  - DMP surface descriptor (0x38 B) if the pointer is sane
  - OSD/GFX plane table 0x07F9F920 (buf0/buf1/w/h/stride, 8 entries)
  - visibility shadow 0x05F91084 (0x40 B)
  - visibility records 0x05F910C0 (0x80 B)
  - visibility applier bytes 0x05EC52E4 (0x40 B)

No writes outside the probe buffer; no camera settings; no display changes.
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import sys
import zlib

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_lut_selector_build as S                                # noqa: E402

OUT_DIR = os.environ.get("G95_DISPLAY_PROBE_OUTDIR",
                         os.path.join(BASE, "archive/experiments/display_probe"))
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "display_probe_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT
HDR = 0x20
INST_OFF = 0x020
INST_MAX = 0x220
LOG_OFF = 0x240
LOG_MAX = 0xB0
PATH_OFF = 0x300
PLUGIN_SIZE = 0x380

INST_VA = PLUGIN_LOAD + INST_OFF
LOG_VA = PLUGIN_LOAD + LOG_OFF

BUF = 0x0639A140
BUF_SIZE = 0x380
PATH_ACT = b"A:" + bytes([92]) + b"G95DSP.BIN" + bytes([0])

UI_STATE = 0x07E67C84
UI_LEN = 0x30
PLANE_TBL = 0x07F9F920
PLANE_LEN = 0xA0
SHADOW = 0x05F91084
SHADOW_LEN = 0x40
RECORDS = 0x05F910C0
RECORDS_LEN = 0x80
VIS = 0x05EC52E4
VIS_LEN = 0x40
DMP_LEN = 0x38

# Active graphics plane from the 2026-12-12 probe:
# record 0x05F910C0: addr 0x80030000, 720x240, 32 bpp, stride/64 = 0x2D.
GFX_BASE = 0xD0030000          # uncached CPU alias; bus address 0x80030000
GFX_W = 720
GFX_H = 240
GFX_BPP = 32
GFX_STRIDE = 2880
GFX_SIZE = 0xA8C00
TEST_X = 328
TEST_Y = 88
TEST_W = 64
TEST_H = 64
TEST_ADDR = GFX_BASE + TEST_Y * GFX_STRIDE + TEST_X * 4

FS_PARSE = A.program_link_to_runtime(0x0437F534)
FS_OPEN = A.program_link_to_runtime(0x042E8268)
FS_WRITE = A.program_link_to_runtime(0x042E8552)
FS_CLOSE = A.program_link_to_runtime(0x042E839E)
FS_FLUSH = A.program_link_to_runtime(0x043C285E)
DCACHE_CLEAN = A.program_link_to_runtime(0x044CAFFC)


def copy_block(dst: int, src: int, words: int, label: str) -> list[str]:
    """Emit a simple word copy; dst advances in r4, src in r5."""
    return [
        *S.mm("r5", src),
        "movs r6, #%d" % words,
        label + ":",
        "ldr r0, [r5], #4",
        "str r0, [r4], #4",
        "subs r6, #1",
        "bne " + label,
    ]


def zero_block(words: int, label: str) -> list[str]:
    return [
        "movs r0, #0",
        "movs r6, #%d" % words,
        label + ":",
        "str r0, [r4], #4",
        "subs r6, #1",
        "bne " + label,
    ]


def build_installer() -> bytes:
    src = [
        "push {r4-r11, lr}",
        "sub sp, #0x10",
        *S.mm("r4", BUF),
        # Header: magic, version, UI-state address, UI length.
        *S.mm("r0", 0x31505344),          # 'DSP1'
        "str r0, [r4], #4",
        "movs r0, #1",
        "str r0, [r4], #4",
        *S.mm("r0", UI_STATE),
        "str r0, [r4], #4",
        "movs r0, #%d" % UI_LEN,
        "str r0, [r4], #4",
        # UI state copy.
        *copy_block(BUF, UI_STATE, UI_LEN // 4, "cp_ui"),
        # DMP surface pointer at UI_STATE+0x1C.
        *S.mm("r5", UI_STATE),
        "ldr r0, [r5, #0x1c]",
        "str r0, [r4], #4",
        *S.mm("r1", 0x04000000),
        "cmp r0, r1",
        "blo dmp_bad",
        *S.mm("r1", 0x08000000),
        "cmp r0, r1",
        "bhs dmp_bad",
        "tst r0, #3",
        "bne dmp_bad",
        "movs r1, #%d" % DMP_LEN,
        "str r1, [r4], #4",
        "mov r5, r0",
        "movs r6, #%d" % (DMP_LEN // 4),
        "cp_dmp:",
        "ldr r0, [r5], #4",
        "str r0, [r4], #4",
        "subs r6, #1",
        "bne cp_dmp",
        "b dmp_done",
        "dmp_bad:",
        "movs r1, #0",
        "str r1, [r4], #4",
        *zero_block(DMP_LEN // 4, "z_dmp"),
        "dmp_done:",
        # Plane table address + length + copy.
        *S.mm("r0", PLANE_TBL),
        "str r0, [r4], #4",
        "movs r0, #%d" % PLANE_LEN,
        "str r0, [r4], #4",
        *copy_block(BUF, PLANE_TBL, PLANE_LEN // 4, "cp_plane"),
        # Visibility shadow.
        *S.mm("r0", SHADOW),
        "str r0, [r4], #4",
        "movs r0, #%d" % SHADOW_LEN,
        "str r0, [r4], #4",
        *copy_block(BUF, SHADOW, SHADOW_LEN // 4, "cp_shadow"),
        # Visibility records.
        *S.mm("r0", RECORDS),
        "str r0, [r4], #4",
        "movs r0, #%d" % RECORDS_LEN,
        "str r0, [r4], #4",
        *copy_block(BUF, RECORDS, RECORDS_LEN // 4, "cp_rec"),
        # Visibility applier bytes.
        *S.mm("r0", VIS),
        "str r0, [r4], #4",
        "movs r0, #%d" % VIS_LEN,
        "str r0, [r4], #4",
        *copy_block(BUF, VIS, VIS_LEN // 4, "cp_vis"),
        # GFX plane test metadata + one 64-pixel row of original pixels.
        *S.mm("r0", GFX_BASE), "str r0, [r4], #4",
        "movw r0, #%d" % GFX_STRIDE, "str r0, [r4], #4",
        "movw r0, #%d" % GFX_W, "str r0, [r4], #4",
        "movs r0, #%d" % GFX_H, "str r0, [r4], #4",
        "movs r0, #%d" % GFX_BPP, "str r0, [r4], #4",
        "movw r0, #%d" % TEST_X, "str r0, [r4], #4",
        "movs r0, #%d" % TEST_Y, "str r0, [r4], #4",
        "movs r0, #%d" % TEST_W, "str r0, [r4], #4",
        "movs r0, #%d" % TEST_H, "str r0, [r4], #4",
        *copy_block(BUF, TEST_ADDR, TEST_W, "cp_gfx_sample"),
        # Flush the probe buffer, then write the file.
        *S.mm("r0", BUF),
        *S.mm("r1", BUF_SIZE),
        *S.mm("r12", DCACHE_CLEAN),
        "blx r12",
        *S.mm("r0", BUF),
        "movw r1, #%d" % BUF_SIZE,
        *S.mm("r2", PLUGIN_LOAD + PATH_OFF),
        f"bl #{LOG_VA:#x}",
        # Visible test: white 64x64 block in the GFX plane, then clean.
        *S.mm("r0", TEST_ADDR),
        *S.mm("r1", 0xFFFFFFFF),
        "movs r2, #%d" % TEST_H,
        "movw r7, #%d" % GFX_STRIDE,
        "draw_row:",
        "mov r3, r0",
        "movs r6, #%d" % TEST_W,
        "draw_col:",
        "str r1, [r3], #4",
        "subs r6, #1",
        "bne draw_col",
        "add r0, r0, r7",
        "subs r2, #1",
        "bne draw_row",
        "add sp, #0x10",
        "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, INST_VA, "display probe installer"), INST_VA,
        [LOG_VA])


def build_log() -> bytes:
    src = [
        "push {r4-r7, lr}",
        "sub sp, #0x40",
        "mov r7, r0",
        "mov r6, r1",
        "mov r5, r2",
        "mov r0, r5",
        "add r1, sp, #0x2c",
        "add r2, sp, #0x30",
        f"bl #{FS_PARSE:#x}",
        "movs r0, #1",
        "str r0, [sp]",
        "movs r0, #0",
        "str r0, [sp, #4]",
        "ldr r0, [sp, #0x2c]",
        "add r1, sp, #0x24",
        "ldr r2, [sp, #0x30]",
        "movs r3, #1",
        f"bl #{FS_OPEN:#x}",
        "cmp r0, #0",
        "bne log_done",
        "movs r0, #0",
        "str r0, [sp]",
        "str r0, [sp, #4]",
        "ldr r0, [sp, #0x24]",
        "mov r1, r7",
        "mov r2, r6",
        "add r3, sp, #0x20",
        f"bl #{FS_WRITE:#x}",
        "ldr r0, [sp, #0x24]",
        "movs r1, #0",
        f"bl #{FS_CLOSE:#x}",
        f"bl #{FS_FLUSH:#x}",
        "log_done:",
        "add sp, #0x40",
        "pop {r4-r7, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, LOG_VA, "display probe log"), LOG_VA,
        [FS_PARSE, FS_OPEN, FS_WRITE, FS_CLOSE, FS_FLUSH])


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    inst = build_installer()
    logfn = build_log()
    assert len(inst) <= INST_MAX and len(logfn) <= LOG_MAX

    blob = bytearray(PLUGIN_SIZE)
    blob[INST_OFF:INST_OFF + len(inst)] = inst
    blob[LOG_OFF:LOG_OFF + len(logfn)] = logfn
    blob[PATH_OFF:PATH_OFF + len(PATH_ACT)] = PATH_ACT
    assert INST_OFF + len(inst) <= LOG_OFF
    assert LOG_OFF + len(logfn) <= PATH_OFF
    assert PATH_OFF + len(PATH_ACT) <= PLUGIN_SIZE

    hdr = bytearray(HDR)
    hdr[0:4] = b"G95P"
    struct.pack_into("<HHIIIIII", hdr, 4, 1, HDR, PLUGIN_SIZE, HDR,
                     PLUGIN_LOAD, 0, 1, 1)
    blob[0:HDR] = hdr
    crc = S.crc32_bitwise(bytes(blob))
    assert crc == (zlib.crc32(bytes(blob)) & 0xFFFFFFFF)
    struct.pack_into("<I", blob, 0x14, crc)
    check = bytearray(blob)
    struct.pack_into("<I", check, 0x14, 0)
    assert S.crc32_bitwise(bytes(check)) == crc
    open(OUT, "wb").write(bytes(blob))

    report = {
        "plugin": OUT, "size": PLUGIN_SIZE,
        "sha256": hashlib.sha256(bytes(blob)).hexdigest(),
        "installer_len": len(inst), "log_len": len(logfn),
        "buffer": hex(BUF), "buffer_size": BUF_SIZE,
        "path": PATH_ACT.decode("latin1"),
        "sources": {
            "ui_state": hex(UI_STATE), "ui_len": UI_LEN,
            "dmp_len": DMP_LEN,
            "plane_table": hex(PLANE_TBL), "plane_len": PLANE_LEN,
            "shadow": hex(SHADOW), "shadow_len": SHADOW_LEN,
            "records": hex(RECORDS), "records_len": RECORDS_LEN,
            "vis": hex(VIS), "vis_len": VIS_LEN,
        },
    }
    open(REPORT, "w", encoding="utf-8").write(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    print("built", OUT)


if __name__ == "__main__":
    main()
