#!/usr/bin/env python3
"""G95 NOVA v2 — Full 6-section NOVA menu architecture + Film & Color (24 Fuji LUTs,
real-time Strength 10-100%, Contrast -2..+2, AUTO/FULL/CHROMA) + Video Hardware Unlock
(4K 125/150/200 Mbps all 8 3840x2160 encoder entries + 29:59 limit removal, fail-closed
& reversible) + Overlays/Expo reserved pages + Tools (Reset All, A:\\G95CFG.BIN persistence).

New file (AGENTS rule 13: never overwrite verified builders/snapshots).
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
import g95_lut_compose as COMP                                    # noqa: E402
import g95_lut_select as LSEL                                     # noqa: E402
import g95_lut_selector_build as S                                # noqa: E402
import g95_menu_text_egl as EGL                                   # noqa: E402
import g95_nova_v1_build as V1                                    # noqa: E402

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v2")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "nova_v2_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT

# ---- Hardware-verified firmware sites (all derived via g95_addr) ----
KEY_SITE = V1.KEY_SITE
KEY_ORIG = V1.KEY_ORIG
KEY_TARGET = V1.KEY_TARGET
KEY_STATE = V1.KEY_STATE
MUTE_MASK = V1.MUTE_MASK

FUNNEL_SITE = V1.FUNNEL_SITE
FUNNEL_ORIG = V1.FUNNEL_ORIG
FUNNEL_CONT = V1.FUNNEL_CONT
SCREEN_CTX = V1.SCREEN_CTX
EGL_WAIT_CLIENT = V1.EGL_WAIT_CLIENT

LIVE_HOOK = V1.LIVE_HOOK
LIVE_ORIG = V1.LIVE_ORIG
LIVE_STALE = V1.LIVE_STALE
STILL_HOOK = V1.STILL_HOOK
STILL_ORIG = V1.STILL_ORIG
STILL_STALE = V1.STILL_STALE
LUT_ORIG_RT = V1.LUT_ORIG_RT

UI_HOOK = V1.UI_HOOK
UI_ORIG = V1.UI_ORIG
UI_STALE = V1.UI_STALE
EVENT_HOOK = V1.EVENT_HOOK
EVENT_ORIG = V1.EVENT_ORIG
EVENT_STALE = V1.EVENT_STALE

# Video hardware unlock sites (verified in g95-video-format-survey.md & 03_program/06_postboot2)
ENC_4K_LINKS = (
    0x04503218, 0x0450328C, 0x045036A0, 0x045038E4,  # mode=3 (3840x2160 100M)
    0x04505000, 0x04505074, 0x04505488, 0x045056CC,  # mode=11 (3840x2160 100M)
)
ENC_4K_RTS = tuple(A.program_link_to_runtime(x) for x in ENC_4K_LINKS)
REC_LIMIT_SITE = A.postboot_common_to_runtime(0x04C35A8C)  # u16: 0xD301 (blo) -> 0xE001 (b)
REC_LIMIT_ORIG = 0xD301
REC_LIMIT_PATCH = 0xE001

FS_PARSE = V1.FS_PARSE
FS_OPEN = V1.FS_OPEN
FS_READ = V1.FS_READ
FS_WRITE = V1.FS_WRITE
FS_CLOSE = V1.FS_CLOSE
FS_FLUSH = V1.FS_FLUSH
DCACHE_CLEAN = V1.DCACHE_CLEAN

LOWBUF = V1.LOWBUF
GUARD_VA = V1.GUARD_VA
STATE_VA = V1.STATE_VA
STATE_MAGIC = 0x4E4F5632                       # 'NOV2'
CFG_MAGIC = 0x43353932                         # '295C' (v2 config)
CFG_XOR = 0xA55A5AA5
STATE_BYTES = 0xB0                             # 0x847C0D00..0x847C0DB0 < 0x847C0E00

# State layout (all u32)
S_MAGIC = 0x00
S_OPEN = 0x04
S_CLOSE = 0x08
S_FLAGS = 0x0C       # bit0=open, bit1=in_playback, bit2=wait_release, bit3=cfg_dirty
S_PAGE = 0x10        # 0=HOME, 1=FILM, 2=VIDEO, 3=OVERLAY, 4=EXPO, 5=TOOLS, 6=FILM_PICKER
S_ROW = 0x14         # 0..5 on HOME, 0..4 on subpages
S_SCROLL = 0x18      # 0..19 on FILM_PICKER
S_LUT_ON = 0x1C      # 0/1
S_FILM = 0x20        # 0..23
S_STRENGTH = 0x24    # 1..10 (10%..100%)
S_FMODE = 0x28       # 0=AUTO, 1=FULL(7), 2=CHROMA(5)
S_CONTRAST = 0x2C    # 0..4 -> (-2, -1, 0, +1, +2), default 2 (0)
S_VID_RATE = 0x30    # 0=STOCK(100M), 1=125M, 2=150M, 3=200M
S_VID_UNLIM = 0x34   # 0=STOCK(29:59), 1=UNLIM
S_LUT_VER = 0x38
S_APPLIED_VER = 0x3C
S_SERIAL = 0x40
S_DIRTY = 0x44
S_STOCKED = 0x48
S_PREV_KEY = 0x4C
S_PREV_PLAY = 0x50
S_SW30 = 0x54
S_MUTED = 0x58
S_SCANS = 0x5C
S_DRAWS = 0x60
S_CFG_LOADED = 0x64
S_CFG_SAVED = 0x68
S_KEY_SITE = 0x6C
S_KEY_INST = 0x70
S_FB_SITE = 0x74
S_FB_INST = 0x78
S_LIVE_SITE = 0x7C
S_LIVE_INST = 0x80
S_STILL_SITE = 0x84
S_STILL_INST = 0x88
S_VID_APPLIED = 0x8C # count of encoder entries patched
S_LIM_APPLIED = 0x90 # 1 if 29:59 site verified & patched
S_LAST_FLAGS = 0x94
S_LAST_UNIT = 0x98
S_S = 0x9C
S_BUFB = 0xA0

# ---- Plugin binary layout (total file 0x146C4 = 83,652 B <= 128 KiB) ----
INST_OFF, INST_MAX = 0x0020, 0x03E0
FS_WRITE_OFF, FS_WRITE_MAX = 0x0400, 0x00C0
CFG_READ_OFF, CFG_READ_MAX = 0x04C0, 0x00E0
SYNC_OFF, SYNC_MAX = 0x05A0, 0x0120
HELPER_OFF, HELPER_MAX = 0x06C0, 0x0020
PATHS_OFF, PATHS_MAX = 0x06E0, 0x0040
TRAMP_OFF, TRAMP_MAX = 0x0720, 0x0040
SWAP_OFF, SWAP_MAX = 0x0760, 0x0120
TEXT_OFF, TEXT_MAX = 0x0880, 0x0120
DRAW_OFF, DRAW_MAX = 0x09A0, 0x0620
REDRAW_OFF, REDRAW_MAX = 0x0FC0, 0x0120
ERASE_OFF, ERASE_MAX = 0x10E0, 0x0120
VID_APPLY_OFF, VID_APPLY_MAX = 0x1200, 0x0180
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = 0x1380, 0x0030
STILL_TRAMP_OFF, STILL_TRAMP_MAX = 0x13B0, 0x0030
LUT_STUB_OFF, LUT_STUB_MAX = 0x13E0, 0x0320
KEY_STUB_OFF, KEY_STUB_MAX = 0x1700, 0x0600
FONT_OFF, FONT_MAX = 0x1D00, 0x0200
DATA_OFF, DATA_MAX = 0x1F00, 0x0B00
ID_LUT_OFF = 0x2A00
TABLE_BYTES = 2916
FILM_COUNT = 24
FILMS_OFF = ID_LUT_OFF + TABLE_BYTES           # 0x3564
PLUGIN_SIZE = FILMS_OFF + FILM_COUNT * TABLE_BYTES  # 0x146C4 (83,652 B)

WORK_LUT_VA = PLUGIN_LOAD + 0x15000            # 0x847E5000 (2916 B)
STOCK_BUF_VA = PLUGIN_LOAD + 0x16000           # 0x847E6000 (2 * 0xB78 = 5872 B)
SECTION_BYTES = 0xB78
SECTION_WORDS = SECTION_BYTES // 4

# VAs
INST_VA = PLUGIN_LOAD + INST_OFF
FS_WRITE_VA = PLUGIN_LOAD + FS_WRITE_OFF
CFG_READ_VA = PLUGIN_LOAD + CFG_READ_OFF
SYNC_VA = PLUGIN_LOAD + SYNC_OFF
HELPER_VA = PLUGIN_LOAD + HELPER_OFF
PATH_LOG_VA = PLUGIN_LOAD + PATHS_OFF
PATH_CFG_VA = PLUGIN_LOAD + PATHS_OFF + 0x18
TRAMP_VA = PLUGIN_LOAD + TRAMP_OFF
SWAP_VA = PLUGIN_LOAD + SWAP_OFF
TEXT_VA = PLUGIN_LOAD + TEXT_OFF
DRAW_VA = PLUGIN_LOAD + DRAW_OFF
REDRAW_VA = PLUGIN_LOAD + REDRAW_OFF
ERASE_VA = PLUGIN_LOAD + ERASE_OFF
VID_APPLY_VA = PLUGIN_LOAD + VID_APPLY_OFF
LIVE_TRAMP_VA = PLUGIN_LOAD + LIVE_TRAMP_OFF
STILL_TRAMP_VA = PLUGIN_LOAD + STILL_TRAMP_OFF
LUT_STUB_VA = PLUGIN_LOAD + LUT_STUB_OFF
KEY_STUB_VA = PLUGIN_LOAD + KEY_STUB_OFF
FONT_VA = PLUGIN_LOAD + FONT_OFF
DATA_VA = PLUGIN_LOAD + DATA_OFF
ID_LUT_VA = PLUGIN_LOAD + ID_LUT_OFF
FILMS_VA = PLUGIN_LOAD + FILMS_OFF

# Screen geometry (640x480 box centered on 1024x768, fits 6 rows cleanly!)
PANEL_W, PANEL_H, PANEL_STRIDE = 1024, 768, 4096
BOX_X, BOX_Y, BOX_W, BOX_H = 192, 144, 640, 480
BORDER = 4
HDR_Y, HDR_H = 148, 48
ROW_X, ROW_Y0, ROW_W, ROW_H, ROW_DY = 216, 206, 592, 50, 58
MARK_X, MARK_W = 216, 6
TEXT_X, VAL_X = 236, 430
FOOTER_X, FOOTER_Y = 216, 590
BOX_BYTE_OFF = BOX_Y * PANEL_STRIDE
BOX_BYTE_LEN = BOX_H * PANEL_STRIDE

COL_BG = 0x101420FF
COL_HDR = 0x1A2B4CFF
COL_WHITE = 0xFFFFFFFF
COL_BAR = 0x202430FF
COL_BAR_SEL = 0x385888FF


def build_data_section() -> tuple[bytes, dict[str, int]]:
    buf = bytearray()
    sym: dict[str, int] = {}

    def add_str(key: str, text: str) -> int:
        va = DATA_VA + len(buf)
        sym[key] = va
        buf.extend(text.encode("ascii") + b"\x00")
        return va

    def align4() -> None:
        while len(buf) & 3:
            buf.append(0)

    # Page titles (pages 0..6)
    hdr_keys = [
        ("hdr0", "G95 NOVA V2  [HOME]"),
        ("hdr1", "1. FILM & COLOR"),
        ("hdr2", "2. VIDEO UNLOCK"),
        ("hdr3", "3. OVERLAYS"),
        ("hdr4", "4. EXPO & FOCUS"),
        ("hdr5", "5. TOOLS & SYS"),
        ("hdr6", "FILM LOOK  (24)"),
    ]
    for k, s in hdr_keys:
        add_str(k, s)

    add_str("ftr_home", "U/D:SELECT  R:OPEN  AFAE:EXIT")
    add_str("ftr_sub",  "U/D:ROW  L/R:SET  L:BACK  AFAE:EXIT")
    add_str("ftr_pick", "U/D:FILM  R:+5  L:BACK  AFAE:EXIT")

    # Home rows (6)
    home_rows = [
        ("h0", "1. FILM & COLOR      >"),
        ("h1", "2. VIDEO UNLOCK      >"),
        ("h2", "3. OVERLAYS          >"),
        ("h3", "4. EXPO & FOCUS      >"),
        ("h4", "5. TOOLS & SYS       >"),
        ("h5", "6. EXIT MENU"),
    ]
    for k, s in home_rows:
        add_str(k, s)

    # Page 1: Film & Color (5)
    for k, s in [("f0", "LUT     :"), ("f1", "FILM    :"), ("f2", "STRENGTH:"),
                 ("f3", "CONTRAST:"), ("f4", "MODE    :")]:
        add_str(k, s)

    # Page 2: Video Unlock (5)
    for k, s in [("v0", "4K RATE :"), ("v1", "29:59   :"),
                 ("v2", "OPENGATE: SOON (3328X2496)"),
                 ("v3", "HIDDEN Q: SOON (FHD 200M)"),
                 ("v4", "SYNCHRO : SOON (0.1HZ)")]:
        add_str(k, s)

    # Page 3: Overlays (5)
    for k, s in [("o0", "GUIDE   : SOON (2.39/16:9)"),
                 ("o1", "SAFE    : SOON (90%/80%)"),
                 ("o2", "REC RED : SOON"),
                 ("o3", "NIGHT   : SOON (RED UI)"),
                 ("o4", "BACK    <")]:
        add_str(k, s)

    # Page 4: Expo & Focus (5)
    for k, s in [("e0", "M COMP  : SOON"),
                 ("e1", "MIN SHTR: SOON"),
                 ("e2", "ISO LIM : SOON"),
                 ("e3", "AF SCOPE: SOON"),
                 ("e4", "NOVA FN : SOON")]:
        add_str(k, s)

    # Page 5: Tools & Sys (5)
    for k, s in [("t0", "CONFIG  : AUTO (G95CFG)"),
                 ("t1", "RESET   : PRESS RIGHT"),
                 ("t2", "SHUTTER : SOON"),
                 ("t3", "WEBCAM  : SOON (1080P)"),
                 ("t4", "ABOUT   : G95 V1.2 NOVA2")]:
        add_str(k, s)

    # Value strings
    add_str("off", "OFF")
    add_str("on", "ON")
    for k, s in [("m0", "AUTO"), ("m1", "FULL"), ("m2", "CHROMA")]:
        add_str(k, s)
    for k, s in [("c0", "-2"), ("c1", "-1"), ("c2", "0"), ("c3", "+1"), ("c4", "+2")]:
        add_str(k, s)
    for k, s in [("r0", "STOCK 100M"), ("r1", "125 MBPS"), ("r2", "150 MBPS"), ("r3", "200 MBPS")]:
        add_str(k, s)
    add_str("lim0", "STOCK")
    add_str("lim1", "UNLIMITED")

    str_vas = [add_str(f"str_{k}", f"{k * 10}%") for k in range(11)]
    film_vas = [add_str(f"film_{i}", name) for i, (name, _, _) in enumerate(V1.FILMS)]

    align4()

    def add_ptrs(name: str, vas: list[int]) -> None:
        sym[name] = DATA_VA + len(buf)
        for va in vas:
            buf.extend(struct.pack("<I", va))

    add_ptrs("hdr_ptrs", [sym[k] for k, _ in hdr_keys])
    add_ptrs("home_ptrs", [sym[k] for k, _ in home_rows])
    add_ptrs("film_row_ptrs", [sym[f"f{i}"] for i in range(5)])
    add_ptrs("vid_row_ptrs", [sym[f"v{i}"] for i in range(5)])
    add_ptrs("ovl_row_ptrs", [sym[f"o{i}"] for i in range(5)])
    add_ptrs("exp_row_ptrs", [sym[f"e{i}"] for i in range(5)])
    add_ptrs("tls_row_ptrs", [sym[f"t{i}"] for i in range(5)])
    add_ptrs("mode_ptrs", [sym["m0"], sym["m1"], sym["m2"]])
    add_ptrs("con_ptrs", [sym[f"c{i}"] for i in range(5)])
    add_ptrs("rate_ptrs", [sym[f"r{i}"] for i in range(4)])
    add_ptrs("str_ptrs", str_vas)
    add_ptrs("film_ptrs", film_vas)

    # 8 runtime addresses of 3840x2160 100M encoder entries
    sym["enc_4k_addrs"] = DATA_VA + len(buf)
    for rt in ENC_4K_RTS:
        buf.extend(struct.pack("<I", rt))

    # 4 bitrate presets: (target, max)
    sym["rate_vals"] = DATA_VA + len(buf)
    for tgt, mx in ((100_000_000, 96_000_000),
                    (125_000_000, 120_000_000),
                    (150_000_000, 144_000_000),
                    (200_000_000, 192_000_000)):
        buf.extend(struct.pack("<II", tgt, mx))

    sym["film_flags"] = DATA_VA + len(buf)
    for _, _, fl in V1.FILMS:
        buf.append(fl)
    align4()

    assert len(buf) <= DATA_MAX, (len(buf), DATA_MAX)
    return bytes(buf), sym


def build_vid_apply(sym: dict[str, int]) -> bytes:
    """Apply S_VID_RATE (all 8 3840x2160 encoder entries, fail-closed on w==3840 & h==2160)
    and S_VID_UNLIM (postboot2 0x84C35A8C u16 0xD301 <-> 0xE001, fail-closed)."""
    src = [
        "push {r0-r10, lr}",
        *S.mm("r5", STATE_VA),
        # ---- 1. 4K Bitrate table (8 entries) ----
        "ldr r0, [r5, #%d]" % S_VID_RATE,
        "cmp r0, #4", "blo vr_ok", "movs r0, #0",
        "vr_ok:",
        *S.mm("r1", sym["rate_vals"]),
        "lsls r0, r0, #3", "add r1, r1, r0",
        "ldr r6, [r1, #0]",                # target bitrate
        "ldr r7, [r1, #4]",                # max bitrate
        *S.mm("r4", sym["enc_4k_addrs"]),
        "movs r8, #8",
        "movs r9, #0",                     # applied count
        "enc_lp:",
        "ldr r3, [r4], #4",                # entry runtime addr
        # Fail-closed guard: verify +0x1C == 3840 and +0x20 == 2160
        "ldr r0, [r3, #0x1c]", *S.mm("r1", 3840), "cmp r0, r1", "bne enc_next",
        "ldr r0, [r3, #0x20]", *S.mm("r1", 2160), "cmp r0, r1", "bne enc_next",
        "str r6, [r3, #0x14]",
        "str r7, [r3, #0x44]",
        "bic r0, r3, #0x3f", "movs r1, #0x80",
        *S.mm("r12", DCACHE_CLEAN), "blx r12",
        "adds r9, #1",
        "enc_next:",
        "subs r8, #1", "bne enc_lp",
        *S.mm("r0", S_VID_APPLIED), "str r9, [r5, r0]",
        # ---- 2. 29:59 recording limit (postboot2 0x84C35A8C) ----
        *S.mm("r4", REC_LIMIT_SITE),
        "ldrh r0, [r4]",
        *S.mm("r1", REC_LIMIT_ORIG), "cmp r0, r1", "beq lim_valid",
        *S.mm("r2", REC_LIMIT_PATCH), "cmp r0, r2", "bne lim_skip",
        "lim_valid:",
        "ldr r3, [r5, #%d]" % S_VID_UNLIM,
        "cmp r3, #0", "bne lim_on",
        "strh r1, [r4]", "b lim_flush",
        "lim_on:",
        *S.mm("r2", REC_LIMIT_PATCH), "strh r2, [r4]",
        "lim_flush:",
        "bic r0, r4, #0x3f", "movs r1, #0x80",
        *S.mm("r12", DCACHE_CLEAN), "blx r12",
        *S.mm("r12", HELPER_VA), "blx r12",
        "movs r0, #1", *S.mm("r1", S_LIM_APPLIED), "str r0, [r5, r1]",
        "b vid_done",
        "lim_skip:",
        "movs r0, #0", *S.mm("r1", S_LIM_APPLIED), "str r0, [r5, r1]",
        "vid_done:",
        "pop {r0-r10, pc}",
    ]
    return S.assemble(src, VID_APPLY_VA, "vid_apply")


def build_fs_write() -> bytes:
    src = [
        "push {r4-r7, lr}", "sub sp, #0x40",
        "mov r7, r0", "mov r6, r1", "mov r5, r2",
        "mov r0, r5", "add r1, sp, #0x2c", "add r2, sp, #0x30",
        f"bl #{FS_PARSE:#x}",
        "movs r0, #1", "str r0, [sp]", "movs r0, #0", "str r0, [sp, #4]",
        "ldr r0, [sp, #0x2c]", "add r1, sp, #0x24", "ldr r2, [sp, #0x30]", "movs r3, #1",
        f"bl #{FS_OPEN:#x}", "cmp r0, #0", "bne fw_done",
        "movs r0, #0", "str r0, [sp]", "str r0, [sp, #4]",
        "ldr r0, [sp, #0x24]", "mov r1, r7", "mov r2, r6", "add r3, sp, #0x20",
        f"bl #{FS_WRITE:#x}",
        "ldr r0, [sp, #0x24]", "movs r1, #0", f"bl #{FS_CLOSE:#x}",
        f"bl #{FS_FLUSH:#x}",
        "fw_done:", "add sp, #0x40", "pop {r4-r7, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, FS_WRITE_VA, "fs_write"),
        FS_WRITE_VA, [FS_PARSE, FS_OPEN, FS_WRITE, FS_CLOSE, FS_FLUSH])


def build_cfg_read() -> bytes:
    """Read 20 B A:\\G95CFG.BIN into LOWBUF: {magic, p0, p1, xor, ver}."""
    src = [
        "push {r4-r7, lr}", "sub sp, #0x40",
        *S.mm("r0", PATH_CFG_VA), "add r1, sp, #0x20", "add r2, sp, #0x24",
        f"bl #{FS_PARSE:#x}", "cmp r0, #0", "bne cr_fail",
        "movs r0, #2", "str r0, [sp]", "movs r0, #0", "str r0, [sp, #4]",
        "ldr r0, [sp, #0x20]", "add r1, sp, #0x08", "ldr r2, [sp, #0x24]", "movs r3, #2",
        f"bl #{FS_OPEN:#x}", "cmp r0, #0", "bne cr_fail",
        "movs r0, #0", "str r0, [sp]", "str r0, [sp, #4]",
        "ldr r0, [sp, #0x08]", *S.mm("r1", LOWBUF), "movs r2, #20", "add r3, sp, #0x0c",
        f"bl #{FS_READ:#x}", "mov r4, r0",
        "ldr r0, [sp, #0x08]", "movs r1, #0", f"bl #{FS_CLOSE:#x}",
        "cmp r4, #0", "bne cr_fail",
        "ldr r0, [sp, #0x0c]", "cmp r0, #20", "bne cr_fail",
        *S.mm("r4", LOWBUF),
        "ldr r0, [r4, #0]", *S.mm("r1", CFG_MAGIC), "cmp r0, r1", "bne cr_fail",
        "ldr r0, [r4, #4]", "ldr r1, [r4, #8]", "eor r0, r0, r1",
        *S.mm("r2", CFG_XOR), "eor r0, r0, r2",
        "ldr r1, [r4, #12]", "cmp r0, r1", "bne cr_fail",
        "movs r0, #1", "b cr_done",
        "cr_fail:", "movs r0, #0",
        "cr_done:", "add sp, #0x40", "pop {r4-r7, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, CFG_READ_VA, "cfg_read"),
        CFG_READ_VA, [FS_PARSE, FS_OPEN, FS_READ, FS_CLOSE])


def build_helper() -> bytes:
    return S.assemble_arm("""
        mov r0, #0
        mcr p15, 0, r0, c7, c1, 0
        mcr p15, 0, r0, c7, c1, 6
        mcr p15, 0, r0, c7, c10, 4
        mcr p15, 0, r0, c7, c5, 4
        bx lr
    """, HELPER_VA, "icache helper")


def build_sync() -> bytes:
    src = ["push {r4-r7, lr}"]
    for addr, size in ((PLUGIN_LOAD, PLUGIN_SIZE),
                       (KEY_SITE & ~0x3F, 0x80), (FUNNEL_SITE & ~0x3F, 0x80),
                       (LIVE_HOOK & ~0x3F, 0x80), (STILL_HOOK & ~0x3F, 0x80),
                       (UI_HOOK & ~0x3F, 0x80), (EVENT_HOOK & ~0x3F, 0x80),
                       (STATE_VA, STATE_BYTES)):
        src += [*S.mm("r0", addr), *S.mm("r1", size), *S.mm("r12", DCACHE_CLEAN), "blx r12"]
    src += [*S.mm("r12", HELPER_VA), "blx r12", "pop {r4-r7, pc}"]
    return S.assemble(src, SYNC_VA, "sync")


def build_tramp() -> bytes:
    src = [
        "push {r0-r3, lr}", f"bl #{SWAP_VA:#x}", "cmp r0, #0", "beq tr_pass",
        "pop {r0-r3, lr}", "movs r0, #1", "bx lr",
        "tr_pass:", "pop {r0-r3, lr}", "push {r4, r5, r6, lr}", "subs r2, #0x14",
        f"b.w #{FUNNEL_CONT:#x}",
    ]
    return S.fix_external_bls(S.assemble(src, TRAMP_VA, "swap tramp"), TRAMP_VA, [SWAP_VA])


def _val_surf(fail: str) -> list[str]:
    return [
        *S.mm("r7", SCREEN_CTX), "ldr r7, [r7, #0x2c]",
        *S.mm("r0", 0x04000000), "cmp r7, r0", f"blo {fail}",
        *S.mm("r0", 0x08000000), "cmp r7, r0", f"bhs {fail}",
        "tst r7, #3", f"bne {fail}",
        "ldrh r0, [r7, #0x08]", *S.mm("r1", PANEL_W), "cmp r0, r1", f"bne {fail}",
        "ldrh r0, [r7, #0x0a]", *S.mm("r1", PANEL_H), "cmp r0, r1", f"bne {fail}",
        "ldrh r9, [r7, #0x0c]", *S.mm("r1", PANEL_STRIDE), "cmp r9, r1", f"bne {fail}",
        "ldr r10, [r7, #0x10]", "cmp r10, #0", f"beq {fail}", "tst r10, #3", f"bne {fail}",
        "ldr r11, [r7, #0x14]", "cmp r11, #0", f"beq {fail}", "tst r11, #3", f"bne {fail}",
    ]


def build_swap() -> bytes:
    src = [
        "push {r4-r11, lr}", "mov r5, r1", *S.mm("r6", STATE_VA),
        "ldr r0, [r6, #%d]" % S_FLAGS, "tst r0, #1", "beq sw_no",
        *_val_surf("sw_no"),
        *S.mm("r0", S_S), "str r7, [r6, r0]",
        *S.mm("r0", S_BUFB), "str r11, [r6, r0]",
        "ldrh r8, [r7, #0x0e]",
        "mov r0, r10", "mov r1, r9", f"bl #{DRAW_VA:#x}",
        "mov r0, r11", "mov r1, r9", f"bl #{DRAW_VA:#x}",
        "strh r8, [r5]", f"bl #{EGL_WAIT_CLIENT:#x}",
        "ldr r0, [r6, #%d]" % S_DRAWS, "adds r0, #1", "str r0, [r6, #%d]" % S_DRAWS,
        "movs r0, #1", "pop {r4-r11, pc}",
        "sw_no:", "movs r0, #0", "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(S.assemble(src, SWAP_VA, "swap"),
                              SWAP_VA, [DRAW_VA, DRAW_VA, EGL_WAIT_CLIENT])


def build_text() -> bytes:
    src = [
        "push {r4-r11, lr}",
        "mov r5, r0", "mov r6, r1", "mov r4, r2", "mov r8, r3",
        *S.mm("r9", FONT_VA), "movs r10, #0", "subs r10, #1",
        "tx_c:", "ldrb r0, [r4], #1", "cmp r0, #0", "beq tx_done",
        "cmp r0, #0x20", "bhs tx_h", "movs r0, #0x20",
        "tx_h:", "cmp r0, #0x5f", "bls tx_l", "movs r0, #0x20",
        "tx_l:", "subs r0, #0x20", "movs r1, #7", "mul r0, r1", "add r7, r9, r0",
        "mov r11, r5", "movs r14, #7",
        "tx_r:", "ldrb r12, [r7], #1", "mov r1, r8",
        "tx_dy:", "lsls r2, r12, #24", "mov r3, r11", "movs r0, #5",
        "tx_dx:", "lsls r2, r2, #1", "bcc tx_sk",
        "push {r0, r1}", "mov r1, r8",
        "tx_px:", "str r10, [r3], #4", "subs r1, #1", "bne tx_px",
        "pop {r0, r1}", "b tx_nc",
        "tx_sk:", "add r3, r3, r8, lsl #2",
        "tx_nc:", "subs r0, #1", "bne tx_dx",
        "add r11, r11, r6", "subs r1, #1", "bne tx_dy",
        "subs r14, #1", "bne tx_r",
        "movs r0, #24", "mul r0, r8", "add r5, r5, r0", "b tx_c",
        "tx_done:", "pop {r4-r11, pc}",
    ]
    return S.assemble(src, TEXT_VA, "text")


def build_draw(sym: dict[str, int]) -> bytes:
    """Data-driven 7-page NOVA v2 renderer: r0=buf, r1=stride."""
    n = [0]

    def rect(x: int, y: int, w: int, h: int, col: int) -> list[str]:
        n[0] += 1
        k = n[0]
        return [
            *S.mm("r0", y), "mul r0, r10", *S.mm("r1", x * 4),
            "add r0, r0, r1", "add r5, r9, r0",
            *S.mm("r4", col), *S.mm("r7", h),
            f"rr{k}:", *S.mm("r6", w), "mov r0, r5",
            f"rc{k}:", "str r4, [r0], #4", "subs r6, #1", f"bne rc{k}",
            "add r5, r5, r10", "subs r7, #1", f"bne rr{k}",
        ]

    def band(lbl: str, w: int) -> list[str]:
        return [
            f"{lbl}:", *S.mm("r6", w), "mov r0, r5",
            f"{lbl}c:", "str r4, [r0], #4", "subs r6, #1", f"bne {lbl}c",
            "add r5, r5, r10", "subs r7, #1", f"bne {lbl}",
        ]

    src = ["push {r4-r11, lr}", "mov r9, r0", "mov r10, r1", *S.mm("r11", STATE_VA)]
    src += rect(BOX_X, BOX_Y, BOX_W, BOX_H, COL_BG)
    src += rect(BOX_X + BORDER, HDR_Y, BOX_W - 2 * BORDER, HDR_H, COL_HDR)
    src += rect(BOX_X, BOX_Y, BOX_W, BORDER, COL_WHITE)
    src += rect(BOX_X, BOX_Y + BOX_H - BORDER, BOX_W, BORDER, COL_WHITE)
    src += rect(BOX_X, BOX_Y, BORDER, BOX_H, COL_WHITE)
    src += rect(BOX_X + BOX_W - BORDER, BOX_Y, BORDER, BOX_H, COL_WHITE)

    # Header from hdr_ptrs[S_PAGE]
    src += [
        "ldr r0, [r11, #%d]" % S_PAGE, *S.mm("r2", sym["hdr_ptrs"]),
        "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        *S.mm("r0", HDR_Y + 13), "mul r0, r10",
        *S.mm("r1", TEXT_X * 4), "add r0, r0, r1", "add r0, r9, r0",
        "mov r1, r10", "movs r3, #3", f"bl #{TEXT_VA:#x}",
        # Footer
        "ldr r0, [r11, #%d]" % S_PAGE,
        "cmp r0, #0", "beq ft_0", "cmp r0, #6", "beq ft_6",
        *S.mm("r2", sym["ftr_sub"]), "b ft_go",
        "ft_0:", *S.mm("r2", sym["ftr_home"]), "b ft_go",
        "ft_6:", *S.mm("r2", sym["ftr_pick"]),
        "ft_go:",
        *S.mm("r0", FOOTER_Y), "mul r0, r10",
        *S.mm("r1", FOOTER_X * 4), "add r0, r0, r1", "add r0, r9, r0",
        "mov r1, r10", "movs r3, #2", f"bl #{TEXT_VA:#x}",
        # Row loop: 6 rows on page 0 (HOME), 5 rows on pages 1..6
        "movs r8, #0",
        "rlp:",
        "ldr r0, [r11, #%d]" % S_PAGE,
        "cmp r0, #6", "beq sel_p6",
        "ldr r1, [r11, #%d]" % S_ROW, "cmp r8, r1", "b sel_c",
        "sel_p6:",
        "ldr r0, [r11, #%d]" % S_SCROLL, "add r0, r0, r8",
        "ldr r1, [r11, #%d]" % S_FILM, "cmp r0, r1",
        "sel_c:",
        "bne bu", *S.mm("r4", COL_BAR_SEL), "b bd",
        "bu:", *S.mm("r4", COL_BAR),
        "bd:",
        "mov r0, r8", "movs r1, #%d" % ROW_DY, "mul r0, r1",
        "adds r0, #%d" % ROW_Y0, "mul r0, r10",
        *S.mm("r1", ROW_X * 4), "add r0, r0, r1", "add r5, r9, r0",
        *S.mm("r7", ROW_H),
    ]
    src += band("db", ROW_W)
    src += [
        "ldr r0, [r11, #%d]" % S_PAGE,
        "cmp r0, #6", "beq mk6",
        "ldr r1, [r11, #%d]" % S_ROW, "cmp r8, r1", "bne rtxt", "b mkg",
        "mk6:",
        "ldr r0, [r11, #%d]" % S_SCROLL, "add r0, r0, r8",
        "ldr r1, [r11, #%d]" % S_FILM, "cmp r0, r1", "bne rtxt",
        "mkg:",
        "mov r0, r8", "movs r1, #%d" % ROW_DY, "mul r0, r1",
        "adds r0, #%d" % ROW_Y0, "mul r0, r10",
        *S.mm("r1", MARK_X * 4), "add r0, r0, r1", "add r5, r9, r0",
        *S.mm("r4", COL_WHITE), *S.mm("r7", ROW_H),
    ]
    src += band("dm", MARK_W)
    src += [
        "rtxt:",
        "mov r0, r8", "movs r1, #%d" % ROW_DY, "mul r0, r1",
        "adds r0, #%d" % (ROW_Y0 + 14), "mul r0, r10", "mov r6, r0",
        "ldr r0, [r11, #%d]" % S_PAGE,
        "cmp r0, #0", "beq lp0",
        "cmp r0, #1", "beq lp1",
        "cmp r0, #2", "beq lp2",
        "cmp r0, #3", "beq lp3",
        "cmp r0, #4", "beq lp4",
        "cmp r0, #5", "beq lp5",
        # Page 6: 24-film picker
        "ldr r0, [r11, #%d]" % S_SCROLL, "add r0, r0, r8",
        *S.mm("r2", sym["film_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        "b draw_lbl_only",
        "lp0:", *S.mm("r2", sym["home_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]", "b draw_lbl_only",
        "lp3:", *S.mm("r2", sym["ovl_row_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]", "b draw_lbl_only",
        "lp4:", *S.mm("r2", sym["exp_row_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]", "b draw_lbl_only",
        "lp5:", *S.mm("r2", sym["tls_row_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]", "b draw_lbl_only",
        # Page 1: Film & Color (label + dynamic value)
        "lp1:",
        *S.mm("r2", sym["film_row_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]",
        *S.mm("r1", TEXT_X * 4), "add r0, r6, r1", "add r0, r9, r0",
        "mov r1, r10", "movs r3, #3", f"bl #{TEXT_VA:#x}",
        "cmp r8, #0", "beq v1_0", "cmp r8, #1", "beq v1_1",
        "cmp r8, #2", "beq v1_2", "cmp r8, #3", "beq v1_3",
        "ldr r0, [r11, #%d]" % S_FMODE, *S.mm("r2", sym["mode_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b draw_val",
        "v1_0:", "ldr r0, [r11, #%d]" % S_LUT_ON, "cmp r0, #0", "bne v1_on",
        *S.mm("r2", sym["off"]), "b draw_val",
        "v1_on:", *S.mm("r2", sym["on"]), "b draw_val",
        "v1_1:", "ldr r0, [r11, #%d]" % S_FILM, *S.mm("r2", sym["film_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b draw_val",
        "v1_2:", "ldr r0, [r11, #%d]" % S_STRENGTH, *S.mm("r2", sym["str_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b draw_val",
        "v1_3:", "ldr r0, [r11, #%d]" % S_CONTRAST, *S.mm("r2", sym["con_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b draw_val",
        # Page 2: Video Unlock (label + dynamic value for rows 0..1)
        "lp2:",
        *S.mm("r2", sym["vid_row_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]",
        *S.mm("r1", TEXT_X * 4), "add r0, r6, r1", "add r0, r9, r0",
        "mov r1, r10", "movs r3, #3", f"bl #{TEXT_VA:#x}",
        "cmp r8, #0", "beq v2_0", "cmp r8, #1", "beq v2_1", "b nr",
        "v2_0:", "ldr r0, [r11, #%d]" % S_VID_RATE, *S.mm("r2", sym["rate_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b draw_val",
        "v2_1:", "ldr r0, [r11, #%d]" % S_VID_UNLIM, "cmp r0, #0", "bne v2_un",
        *S.mm("r2", sym["lim0"]), "b draw_val",
        "v2_un:", *S.mm("r2", sym["lim1"]), "b draw_val",
        "draw_lbl_only:",
        *S.mm("r1", TEXT_X * 4), "add r0, r6, r1", "add r0, r9, r0",
        "mov r1, r10", "movs r3, #3", f"bl #{TEXT_VA:#x}", "b nr",
        "draw_val:",
        *S.mm("r1", VAL_X * 4), "add r0, r6, r1", "add r0, r9, r0",
        "mov r1, r10", "movs r3, #3", f"bl #{TEXT_VA:#x}",
        "nr:",
        "adds r8, #1",
        "ldr r0, [r11, #%d]" % S_PAGE,
        "cmp r0, #0", "bne lim5",
        "cmp r8, #6", "blt rlp", "b dr_done",
        "lim5:", "cmp r8, #5", "blt rlp",
        "dr_done:", "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, DRAW_VA, "draw_v2"),
        DRAW_VA, [TEXT_VA] * 6)


def build_redraw_now() -> bytes:
    src = [
        "push {r0-r11, lr}", *_val_surf("rd_done"), *S.mm("r6", STATE_VA),
        "mov r0, r10", "mov r1, r9", f"bl #{DRAW_VA:#x}",
        *S.mm("r0", BOX_BYTE_OFF), "add r0, r10, r0", *S.mm("r1", BOX_BYTE_LEN), *S.mm("r12", DCACHE_CLEAN), "blx r12",
        "mov r0, r11", "mov r1, r9", f"bl #{DRAW_VA:#x}",
        *S.mm("r0", BOX_BYTE_OFF), "add r0, r11, r0", *S.mm("r1", BOX_BYTE_LEN), *S.mm("r12", DCACHE_CLEAN), "blx r12",
        "ldr r0, [r6, #%d]" % S_DRAWS, "adds r0, #1", "str r0, [r6, #%d]" % S_DRAWS,
        "rd_done:", "pop {r0-r11, pc}",
    ]
    return S.fix_external_bls(S.assemble(src, REDRAW_VA, "redraw"), REDRAW_VA, [DRAW_VA, DRAW_VA])


def build_erase_now() -> bytes:
    def clr(reg: str, tag: str) -> list[str]:
        return [
            *S.mm("r0", BOX_BYTE_OFF + BOX_X * 4), f"add r5, {reg}, r0",
            "movs r4, #0", *S.mm("r7", BOX_H),
            f"er_{tag}:", *S.mm("r6", BOX_W), "mov r0, r5",
            f"ec_{tag}:", "str r4, [r0], #4", "subs r6, #1", f"bne ec_{tag}",
            "add r5, r5, r9", "subs r7, #1", f"bne er_{tag}",
            *S.mm("r0", BOX_BYTE_OFF), f"add r0, {reg}, r0",
            *S.mm("r1", BOX_BYTE_LEN), *S.mm("r12", DCACHE_CLEAN), "blx r12",
        ]
    src = ["push {r0-r11, lr}", *_val_surf("er_done"), *clr("r10", "a"), *clr("r11", "b"),
           "er_done:", "pop {r0-r11, pc}"]
    return S.assemble(src, ERASE_VA, "erase")


def build_lut_tramp(va: int, name: str) -> bytes:
    return S.assemble([
        "push {r0-r3, lr}", *S.mm("r12", LUT_STUB_VA + 1), "blx r12",
        "pop {r0-r3, lr}", f"b.w #{LUT_ORIG_RT:#x}",
    ], va, name)


def build_lut_stub(sym: dict[str, int]) -> bytes:
    """Shared live/still LUT stub with real-time Strength (10-100%) + Contrast (-2..+2)
    on the Y channel!"""
    src = [
        "push {r0-r11, lr}", "mov r4, r0", *S.mm("r5", STATE_VA),
        "ldr r0, [r5, #%d]" % S_MAGIC, *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "bne l_done",
        "ldr r6, [r4]", "cmp r6, #2", "bhs l_done",
        *S.mm("r0", S_LAST_UNIT), "str r6, [r5, r0]",
        "movs r7, #1", "lsls r7, r7, r6",
        "ldr r0, [r5, #%d]" % S_STOCKED, "tst r0, r7", "bne st_ok",
        "orr r0, r0, r7", "str r0, [r5, #%d]" % S_STOCKED,
        *S.mm("r1", SECTION_BYTES), "mul r1, r6", *S.mm("r2", STOCK_BUF_VA), "add r2, r2, r1",
        "mov r0, r4", "movw r3, #%d" % SECTION_WORDS,
        "cp_st:", "ldr r1, [r0], #4", "str r1, [r2], #4", "subs r3, #1", "bne cp_st",
        "st_ok:",
        "ldr r0, [r5, #%d]" % S_LUT_ON, "cmp r0, #0", "beq l_off",
        "ldr r0, [r5, #%d]" % S_LUT_VER, "ldr r1, [r5, #%d]" % S_APPLIED_VER,
        "cmp r0, r1", "beq wk_ok",
        "str r0, [r5, #%d]" % S_APPLIED_VER,
        "ldr r0, [r5, #%d]" % S_SERIAL, "adds r0, #1", "str r0, [r5, #%d]" % S_SERIAL,
        "movs r0, #3", "str r0, [r5, #%d]" % S_DIRTY,
        "ldr r0, [r5, #%d]" % S_FILM, "movw r1, #%d" % TABLE_BYTES, "mul r0, r1",
        *S.mm("r8", FILMS_VA), "add r8, r8, r0",
        *S.mm("r9", WORK_LUT_VA),
        "ldr r10, [r5, #%d]" % S_STRENGTH,
        *S.mm("r11", ID_LUT_VA),
        "movs r12, #10", "sub r12, r12, r10",
        "movw r3, #729",
        "bl_lp:",
        "ldr r0, [r11], #4", "ldr r1, [r8], #4",
        # Y channel blend
        "and r2, r0, #0x3f", "mul r2, r12",
        "and r14, r1, #0x3f", "mla r2, r14, r10, r2",
        "adds r2, #5", "movw r14, #0xcccd", "mul r2, r14", "lsrs r2, r2, #19",
        # Contrast (-2..+2 => S_CONTRAST 0..4, neutral=2): y' = clamp(y + (y-32)*(c-2)/8, 0, 63)
        "push {r0, r1}",
        "ldr r0, [r5, #%d]" % S_CONTRAST, "subs r0, #2", "beq con_ok",
        "subs r1, r2, #32", "mul r1, r0", "asrs r1, r1, #3", "adds r2, r2, r1",
        "cmp r2, #0", "bge con_hi", "movs r2, #0", "b con_ok",
        "con_hi:", "cmp r2, #63", "ble con_ok", "movs r2, #63",
        "con_ok:",
        "pop {r0, r1}",
        "push {r2}",
        # Cr channel blend
        "ubfx r2, r0, #16, #6", "mul r2, r12",
        "ubfx r14, r1, #16, #6", "mla r2, r14, r10, r2",
        "adds r2, #5", "movw r14, #0xcccd", "mul r2, r14", "lsrs r2, r2, #19",
        "lsls r2, r2, #16", "pop {r14}", "orr r2, r2, r14", "push {r2}",
        # Cb channel blend
        "ubfx r2, r0, #22, #6", "mul r2, r12",
        "ubfx r14, r1, #22, #6", "mla r2, r14, r10, r2",
        "adds r2, #5", "movw r14, #0xcccd", "mul r2, r14", "lsrs r2, r2, #19",
        "lsls r2, r2, #22", "pop {r14}", "orr r2, r2, r14",
        "str r2, [r9], #4",
        "subs r3, #1", "bne bl_lp",
        "wk_ok:",
        "ldr r0, [r5, #%d]" % S_FMODE,
        "cmp r0, #1", "beq fl7", "cmp r0, #2", "beq fl5",
        "ldr r1, [r5, #%d]" % S_FILM, *S.mm("r2", sym["film_flags"]), "ldrb r0, [r2, r1]", "b flok",
        "fl7:", "movs r0, #7", "b flok",
        "fl5:", "movs r0, #5",
        "flok:",
        *S.mm("r1", S_LAST_FLAGS), "str r0, [r5, r1]",
        "strh r0, [r4, #4]", "movs r0, #0", "strh r0, [r4, #6]", "movs r0, #7", "str r0, [r4, #8]",
        *S.mm("r1", WORK_LUT_VA), "add r0, r4, #0xc", "movw r2, #729",
        "ap_lp:", "ldr r3, [r1], #4", "str r3, [r0], #4", "subs r2, #1", "bne ap_lp",
        "ldr r0, [r5, #%d]" % S_SERIAL,
        *S.mm("r1", 0x00FFFFFF), "and r2, r0, r1", *S.mm("r1", 0x4C000000), "orr r2, r2, r1",
        "str r2, [r4, #0xb70]",
        "lsrs r2, r0, #24", *S.mm("r1", 0x4C335800), "orr r2, r2, r1",
        "str r2, [r4, #0xb74]",
        "ldr r0, [r5, #%d]" % S_DIRTY, "orr r0, r0, r7", "str r0, [r5, #%d]" % S_DIRTY,
        "b l_done",
        "l_off:",
        "ldr r0, [r5, #%d]" % S_DIRTY, "tst r0, r7", "beq l_done",
        "bic r0, r0, r7", "str r0, [r5, #%d]" % S_DIRTY,
        *S.mm("r1", SECTION_BYTES), "mul r1, r6", *S.mm("r2", STOCK_BUF_VA), "add r2, r2, r1",
        "mov r0, r4", "movw r3, #%d" % SECTION_WORDS,
        "rs_lp:", "ldr r1, [r2], #4", "str r1, [r0], #4", "subs r3, #1", "bne rs_lp",
        "l_done:", "pop {r0-r11, pc}",
    ]
    return S.assemble(src, LUT_STUB_VA, "nova v2 lut stub")


def build_key_stub() -> bytes:
    """Upstream MUTEKEY=2 hook + 7-page NOVA v2 menu + instant draw/erase + video apply."""
    src = [
        "push {r0-r6, lr}",
        f"bl #{KEY_TARGET:#x}",
        *S.mm("r3", STATE_VA),
        "ldr r0, [r3, #%d]" % S_MAGIC, *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "bne ks_done",
        "ldr r0, [r3, #%d]" % S_SCANS, "adds r0, #1", "str r0, [r3, #%d]" % S_SCANS,
        *S.mm("r4", KEY_STATE),
        "ldr r0, [r4]", "ldr r6, [r3, #%d]" % S_PREV_KEY, "str r0, [r3, #%d]" % S_PREV_KEY,
        "ldr r2, [r4, #0xc]", "ldr r5, [r3, #%d]" % S_PREV_PLAY, "str r2, [r3, #%d]" % S_PREV_PLAY,
        # Playback toggle / exit
        "tst r2, #0x20", "beq p_ok", "tst r5, #0x20", "bne p_ok",
        "ldr r1, [r3, #%d]" % S_FLAGS, "eor r1, r1, #2", "str r1, [r3, #%d]" % S_FLAGS,
        "tst r1, #2", "bne p_ok", "tst r1, #1", "beq p_ok",
        "bic r1, r1, #1", "orr r1, r1, #4", "str r1, [r3, #%d]" % S_FLAGS,
        "ldr r5, [r3, #%d]" % S_CLOSE, "adds r5, #1", "str r5, [r3, #%d]" % S_CLOSE,
        *S.mm("r5", GUARD_VA), "movs r2, #0", "str r2, [r5]",
        f"bl #{ERASE_VA:#x}",
        "p_ok:",
        # Power switch / mode dial safety
        "ldr r1, [r3, #%d]" % S_FLAGS, "tst r1, #1", "beq sw_ok",
        "ldr r2, [r4, #0x30]", "ldr r5, [r3, #%d]" % S_SW30, "cmp r2, r5", "beq sw_ok",
        "bic r1, r1, #5", "str r1, [r3, #%d]" % S_FLAGS,
        "ldr r2, [r3, #%d]" % S_CLOSE, "adds r2, #1", "str r2, [r3, #%d]" % S_CLOSE,
        *S.mm("r5", GUARD_VA), "movs r2, #0", "str r2, [r5]",
        f"bl #{ERASE_VA:#x}", "b ks_done",
        "sw_ok:",
        "bic r5, r0, r6",
        "ldr r1, [r3, #%d]" % S_FLAGS, "tst r1, #1", "bne is_open",
        # Closed: AF/AE in playback opens HOME
        "tst r5, #0x400", "beq chk_mute", "tst r1, #2", "beq chk_mute",
        "orr r1, r1, #1", "str r1, [r3, #%d]" % S_FLAGS,
        "ldr r2, [r4, #0x30]", "str r2, [r3, #%d]" % S_SW30,
        "ldr r2, [r3, #%d]" % S_OPEN, "adds r2, #1", "str r2, [r3, #%d]" % S_OPEN,
        f"bl #{REDRAW_VA:#x}", "b chk_mute",
        # Open: AF/AE or MENU closes from any page
        "is_open:",
        *S.mm("r2", 0x410), "tst r5, r2", "bne do_close",
        "ldr r1, [r3, #%d]" % S_PAGE,
        "cmp r1, #0", "beq k_home",
        "cmp r1, #1", "beq k_film",
        "cmp r1, #2", "beq k_vid",
        "cmp r1, #5", "beq k_tls",
        "cmp r1, #6", "beq k_pick",
        # Pages 3 & 4 (Overlays / Expo): Up/Down move, Left returns HOME
        "tst r5, #0x1", "bne go_home",
        "b move_5",
        # ---- HOME (Page 0, 6 rows) ----
        "k_home:",
        "tst r5, #0x4", "beq kh_dn",
        "ldr r2, [r3, #%d]" % S_ROW, "subs r2, #1", "bge kh_rok", "movs r2, #5",
        "kh_rok:", "str r2, [r3, #%d]" % S_ROW, "b do_rd",
        "kh_dn:",
        "tst r5, #0x8", "beq kh_lr",
        "ldr r2, [r3, #%d]" % S_ROW, "adds r2, #1", "cmp r2, #6", "blo kh_rok", "movs r2, #0", "b kh_rok",
        "kh_lr:",
        "tst r5, #0x1", "bne do_close",    # Left on HOME closes menu
        "tst r5, #0x2", "beq chk_mute",    # Right enters section (or exits on row 5)
        "ldr r2, [r3, #%d]" % S_ROW, "cmp r2, #5", "beq do_close",
        "adds r2, #1", "str r2, [r3, #%d]" % S_PAGE,
        "movs r2, #0", "str r2, [r3, #%d]" % S_ROW, "b do_rd",
        # ---- Shared Up/Down for 5-row subpages ----
        "move_5:",
        "tst r5, #0x4", "beq m5_dn",
        "ldr r2, [r3, #%d]" % S_ROW, "subs r2, #1", "bge m5_ok", "movs r2, #4",
        "m5_ok:", "str r2, [r3, #%d]" % S_ROW, "b do_rd",
        "m5_dn:",
        "tst r5, #0x8", "beq chk_mute",
        "ldr r2, [r3, #%d]" % S_ROW, "adds r2, #1", "cmp r2, #5", "blo m5_ok", "movs r2, #0", "b m5_ok",
        # ---- PAGE 1: FILM & COLOR ----
        "k_film:",
        "tst r5, #0xc", "bne move_5",
        "tst r5, #0x3", "beq chk_mute",
        "ldr r2, [r3, #%d]" % S_ROW,
        "cmp r2, #0", "beq f_lut", "cmp r2, #1", "beq f_film",
        "cmp r2, #2", "beq f_str", "cmp r2, #3", "beq f_con",
        # Row 4: Mode (0..2)
        "ldr r2, [r3, #%d]" % S_FMODE,
        "tst r5, #0x2", "bne fm_i", "subs r2, #1", "bge fm_ok", "movs r2, #2", "b fm_ok",
        "fm_i:", "adds r2, #1", "cmp r2, #3", "blo fm_ok", "movs r2, #0",
        "fm_ok:", "str r2, [r3, #%d]" % S_FMODE, "b dirty_lut",
        "f_lut:",
        "ldr r2, [r3, #%d]" % S_LUT_ON, "eor r2, r2, #1", "str r2, [r3, #%d]" % S_LUT_ON, "b dirty_lut",
        "f_film:",
        "tst r5, #0x1", "bne go_home",     # Left on FILM row goes back to HOME!
        "movs r2, #6", "str r2, [r3, #%d]" % S_PAGE, "b sync_sc",
        "f_str:",
        "ldr r2, [r3, #%d]" % S_STRENGTH,
        "tst r5, #0x2", "bne fs_i", "subs r2, #1", "cmp r2, #1", "bge fs_ok", "movs r2, #10", "b fs_ok",
        "fs_i:", "adds r2, #1", "cmp r2, #10", "ble fs_ok", "movs r2, #1",
        "fs_ok:", "str r2, [r3, #%d]" % S_STRENGTH, "b dirty_lut",
        "f_con:",
        "ldr r2, [r3, #%d]" % S_CONTRAST,
        "tst r5, #0x2", "bne fc_i", "subs r2, #1", "bge fc_ok", "movs r2, #4", "b fc_ok",
        "fc_i:", "adds r2, #1", "cmp r2, #5", "blo fc_ok", "movs r2, #0",
        "fc_ok:", "str r2, [r3, #%d]" % S_CONTRAST, "b dirty_lut",
        # ---- PAGE 2: VIDEO UNLOCK ----
        "k_vid:",
        "tst r5, #0xc", "bne move_5",
        "tst r5, #0x3", "beq chk_mute",
        "ldr r2, [r3, #%d]" % S_ROW,
        "cmp r2, #0", "beq v_rate", "cmp r2, #1", "beq v_lim",
        "tst r5, #0x1", "bne go_home", "b chk_mute",
        "v_rate:",
        "ldr r2, [r3, #%d]" % S_VID_RATE,
        "tst r5, #0x2", "bne vr_i", "subs r2, #1", "bge vr_ok2", "movs r2, #3", "b vr_ok2",
        "vr_i:", "adds r2, #1", "cmp r2, #4", "blo vr_ok2", "movs r2, #0",
        "vr_ok2:", "str r2, [r3, #%d]" % S_VID_RATE, "b apply_vid",
        "v_lim:",
        "ldr r2, [r3, #%d]" % S_VID_UNLIM, "eor r2, r2, #1", "str r2, [r3, #%d]" % S_VID_UNLIM,
        "apply_vid:",
        f"bl #{VID_APPLY_VA:#x}",
        "ldr r1, [r3, #%d]" % S_FLAGS, "orr r1, r1, #8", "str r1, [r3, #%d]" % S_FLAGS,
        "b do_rd",
        # ---- PAGE 5: TOOLS ----
        "k_tls:",
        "tst r5, #0xc", "bne move_5",
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x2", "beq chk_mute",
        "ldr r2, [r3, #%d]" % S_ROW, "cmp r2, #1", "bne chk_mute",
        # Row 1: RESET ALL -> restore all defaults + reapply stock video
        "movs r2, #0",
        "str r2, [r3, #%d]" % S_LUT_ON, "str r2, [r3, #%d]" % S_FILM,
        "str r2, [r3, #%d]" % S_FMODE, "str r2, [r3, #%d]" % S_VID_RATE,
        "str r2, [r3, #%d]" % S_VID_UNLIM,
        "movs r2, #10", "str r2, [r3, #%d]" % S_STRENGTH,
        "movs r2, #2", "str r2, [r3, #%d]" % S_CONTRAST,
        f"bl #{VID_APPLY_VA:#x}",
        "b dirty_lut",
        # ---- PAGE 6: 24-FILM PICKER ----
        "k_pick:",
        "tst r5, #0x1", "beq kp_up",
        "movs r2, #1", "str r2, [r3, #%d]" % S_PAGE, "b do_rd",
        "kp_up:",
        "tst r5, #0x4", "beq kp_dn",
        "ldr r2, [r3, #%d]" % S_FILM, "subs r2, #1", "bge kp_set", "movs r2, #23", "b kp_set",
        "kp_dn:",
        "tst r5, #0x8", "beq kp_pg",
        "ldr r2, [r3, #%d]" % S_FILM, "adds r2, #1", "cmp r2, #24", "blo kp_set", "movs r2, #0", "b kp_set",
        "kp_pg:",
        "tst r5, #0x2", "beq chk_mute",
        "ldr r2, [r3, #%d]" % S_FILM, "adds r2, #5", "cmp r2, #24", "blo kp_set", "subs r2, #24",
        "kp_set:",
        "str r2, [r3, #%d]" % S_FILM,
        "movs r2, #1", "str r2, [r3, #%d]" % S_LUT_ON,
        "sync_sc:",
        "ldr r2, [r3, #%d]" % S_FILM, "ldr r1, [r3, #%d]" % S_SCROLL,
        "cmp r2, r1", "bge sc_h", "mov r1, r2", "b sc_s",
        "sc_h:", "adds r5, r1, #4", "cmp r2, r5", "ble sc_s", "subs r1, r2, #4",
        "sc_s:", "str r1, [r3, #%d]" % S_SCROLL,
        "dirty_lut:",
        "ldr r2, [r3, #%d]" % S_LUT_VER, "adds r2, #1", "str r2, [r3, #%d]" % S_LUT_VER,
        "ldr r1, [r3, #%d]" % S_FLAGS, "orr r1, r1, #8", "str r1, [r3, #%d]" % S_FLAGS,
        "do_rd:", f"bl #{REDRAW_VA:#x}", "b chk_mute",
        "go_home:",
        "movs r2, #0", "str r2, [r3, #%d]" % S_PAGE, "str r2, [r3, #%d]" % S_ROW, "b do_rd",
        "do_close:",
        "ldr r1, [r3, #%d]" % S_FLAGS, "bic r1, r1, #1", "orr r1, r1, #4", "str r1, [r3, #%d]" % S_FLAGS,
        "ldr r2, [r3, #%d]" % S_CLOSE, "adds r2, #1", "str r2, [r3, #%d]" % S_CLOSE,
        *S.mm("r5", GUARD_VA), "movs r2, #0", "str r2, [r5]",
        f"bl #{ERASE_VA:#x}",
        # ---- MUTEKEY=2 selective clear of d-pad 0x0F ----
        "chk_mute:",
        "ldr r1, [r3, #%d]" % S_FLAGS, "tst r1, #5", "beq ks_done",
        "tst r1, #1", "bne do_mt", "tst r0, #%d" % MUTE_MASK, "bne do_mt",
        "bic r1, r1, #4", "str r1, [r3, #%d]" % S_FLAGS, "b ks_done",
        "do_mt:",
        "mrs r5, cpsr", "cpsid i", "movs r1, #4",
        "mt_lp:", "ldr r2, [r4]", "bic r2, r2, #%d" % MUTE_MASK, "str r2, [r4], #4",
        "subs r1, #1", "bne mt_lp", "msr cpsr_c, r5",
        "ldr r2, [r3, #%d]" % S_MUTED, "adds r2, #1", "str r2, [r3, #%d]" % S_MUTED,
        "ks_done:", "pop {r0-r6, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, KEY_STUB_VA, "nova v2 key stub"),
        KEY_STUB_VA,
        [KEY_TARGET, ERASE_VA, ERASE_VA, REDRAW_VA, VID_APPLY_VA, VID_APPLY_VA, REDRAW_VA, ERASE_VA])


def build_installer(new_key: int, new_fb: int, new_live: int, new_still: int) -> bytes:
    src = [
        "push {r4-r11, lr}", "sub sp, #0x20",
        # Restore stale old hooks
        *S.mm("r4", LIVE_HOOK), "ldr r0, [r4]", *S.mm("r1", LIVE_STALE), "cmp r0, r1", "bne rs1",
        *S.mm("r1", LIVE_ORIG), "str r1, [r4]",
        "rs1:", *S.mm("r4", STILL_HOOK), "ldr r0, [r4]", *S.mm("r1", STILL_STALE), "cmp r0, r1", "bne rs2",
        *S.mm("r1", STILL_ORIG), "str r1, [r4]",
        "rs2:", *S.mm("r4", UI_HOOK), "ldr r0, [r4]",
        *S.mm("r1", UI_STALE[0]), "cmp r0, r1", "beq rs2h", *S.mm("r1", UI_STALE[1]), "cmp r0, r1", "bne rs3",
        "rs2h:", *S.mm("r1", UI_ORIG), "str r1, [r4]",
        "rs3:", *S.mm("r4", EVENT_HOOK), "ldr r0, [r4]",
        *S.mm("r1", EVENT_STALE[0]), "cmp r0, r1", "beq rs3h", *S.mm("r1", EVENT_STALE[1]), "cmp r0, r1", "bne stc",
        "rs3h:", *S.mm("r1", EVENT_ORIG), "str r1, [r4]",
        # State init vs reload save
        "stc:", *S.mm("r5", STATE_VA),
        "ldr r0, [r5, #%d]" % S_MAGIC, *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "beq st_rel",
        "str r1, [r5]", "add r4, r5, #4", "movs r0, #0", "movs r1, #%d" % (STATE_BYTES // 4 - 1),
        "zl:", "str r0, [r4], #4", "subs r1, #1", "bne zl",
        "movs r0, #2", "str r0, [r5, #%d]" % S_FLAGS,
        "movs r0, #10", "str r0, [r5, #%d]" % S_STRENGTH,
        "movs r0, #2", "str r0, [r5, #%d]" % S_CONTRAST,
        "movs r0, #1", "str r0, [r5, #%d]" % S_LUT_VER,
        f"bl #{CFG_READ_VA:#x}", "cmp r0, #0", "beq st_go",
        # Restore p0 (lut_on, film, strength, fmode) and p1 (contrast, vid_rate, vid_unlim)
        *S.mm("r4", LOWBUF), "ldr r0, [r4, #4]",
        "and r1, r0, #1", "str r1, [r5, #%d]" % S_LUT_ON,
        "ubfx r1, r0, #8, #8", "cmp r1, #24", "bhs cf1", "str r1, [r5, #%d]" % S_FILM,
        "cf1:", "ubfx r1, r0, #16, #8", "cmp r1, #1", "blo cf2", "cmp r1, #10", "bhi cf2",
        "str r1, [r5, #%d]" % S_STRENGTH,
        "cf2:", "ubfx r1, r0, #24, #8", "cmp r1, #3", "bhs cf3", "str r1, [r5, #%d]" % S_FMODE,
        "cf3:", "ldr r0, [r4, #8]",
        "and r1, r0, #0xff", "cmp r1, #5", "bhs cf4", "str r1, [r5, #%d]" % S_CONTRAST,
        "cf4:", "ubfx r1, r0, #8, #8", "cmp r1, #4", "bhs cf5", "str r1, [r5, #%d]" % S_VID_RATE,
        "cf5:", "ubfx r1, r0, #16, #8", "and r1, r1, #1", "str r1, [r5, #%d]" % S_VID_UNLIM,
        "movs r1, #1", "str r1, [r5, #%d]" % S_CFG_LOADED,
        # Re-apply saved video unlock settings on boot!
        f"bl #{VID_APPLY_VA:#x}",
        "b st_go",
        "st_rel:",
        "ldr r1, [r5, #%d]" % S_FLAGS, "tst r1, #8", "beq st_go",
        "bic r1, r1, #8", "str r1, [r5, #%d]" % S_FLAGS,
        "ldr r0, [r5, #%d]" % S_LUT_ON,
        "ldr r1, [r5, #%d]" % S_FILM, "orr r0, r0, r1, lsl #8",
        "ldr r1, [r5, #%d]" % S_STRENGTH, "orr r0, r0, r1, lsl #16",
        "ldr r1, [r5, #%d]" % S_FMODE, "orr r0, r0, r1, lsl #24",
        "ldr r2, [r5, #%d]" % S_CONTRAST,
        "ldr r1, [r5, #%d]" % S_VID_RATE, "orr r2, r2, r1, lsl #8",
        "ldr r1, [r5, #%d]" % S_VID_UNLIM, "orr r2, r2, r1, lsl #16",
        *S.mm("r4", LOWBUF),
        *S.mm("r1", CFG_MAGIC), "str r1, [r4, #0]",
        "str r0, [r4, #4]", "str r2, [r4, #8]",
        "eor r0, r0, r2", *S.mm("r1", CFG_XOR), "eor r0, r0, r1", "str r0, [r4, #12]",
        "movs r0, #2", "str r0, [r4, #16]",
        "mov r0, r4", "movs r1, #20", *S.mm("r2", PATH_CFG_VA),
        f"bl #{FS_WRITE_VA:#x}",
        "ldr r0, [r5, #%d]" % S_CFG_SAVED, "adds r0, #1", "str r0, [r5, #%d]" % S_CFG_SAVED,
        "st_go:",
        "ldr r0, [r5, #%d]" % S_SERIAL, "adds r0, #1", "str r0, [r5, #%d]" % S_SERIAL,
        # Install 4 hooks
        *S.mm("r4", KEY_SITE), "ldr r8, [r4]", "str r8, [r5, #%d]" % S_KEY_SITE, "movs r7, #0",
        *S.mm("r1", KEY_ORIG), "cmp r8, r1", "bne h1", *S.mm("r1", new_key), "str r1, [r4]", "movs r7, #1",
        "h1:", "str r7, [r5, #%d]" % S_KEY_INST,
        *S.mm("r4", FUNNEL_SITE), "ldr r8, [r4]", "str r8, [r5, #%d]" % S_FB_SITE, "movs r7, #0",
        *S.mm("r1", FUNNEL_ORIG), "cmp r8, r1", "bne h2", *S.mm("r1", new_fb), "str r1, [r4]", "movs r7, #1",
        "h2:", "str r7, [r5, #%d]" % S_FB_INST,
        *S.mm("r4", LIVE_HOOK), "ldr r8, [r4]", "str r8, [r5, #%d]" % S_LIVE_SITE, "movs r7, #0",
        *S.mm("r1", LIVE_ORIG), "cmp r8, r1", "bne h3", *S.mm("r1", new_live), "str r1, [r4]", "movs r7, #1",
        "h3:", "str r7, [r5, #%d]" % S_LIVE_INST,
        *S.mm("r4", STILL_HOOK), "ldr r8, [r4]", "str r8, [r5, #%d]" % S_STILL_SITE, "movs r7, #0",
        *S.mm("r1", STILL_ORIG), "cmp r8, r1", "bne h4", *S.mm("r1", new_still), "str r1, [r4]", "movs r7, #1",
        "h4:", "str r7, [r5, #%d]" % S_STILL_INST,
        # Write state log + sync
        *S.mm("r4", LOWBUF), "mov r6, r5", "mov r7, r4", "movs r0, #%d" % (STATE_BYTES // 4),
        "cl:", "ldr r1, [r6], #4", "str r1, [r7], #4", "subs r0, #1", "bne cl",
        "mov r0, r4", "movs r1, #%d" % STATE_BYTES, *S.mm("r2", PATH_LOG_VA),
        f"bl #{FS_WRITE_VA:#x}", f"bl #{SYNC_VA:#x}",
        "add sp, #0x20", "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, INST_VA, "nova v2 installer"),
        INST_VA, [CFG_READ_VA, VID_APPLY_VA, FS_WRITE_VA, FS_WRITE_VA, SYNC_VA])


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    assert PLUGIN_LOAD + PLUGIN_SIZE <= WORK_LUT_VA
    assert WORK_LUT_VA + TABLE_BYTES <= STOCK_BUF_VA
    assert STOCK_BUF_VA + 2 * SECTION_BYTES <= 0x847F0000
    assert STATE_VA + STATE_BYTES <= GUARD_VA

    new_key = struct.unpack("<I", S.assemble([f"bl #{KEY_STUB_VA:#x}"], KEY_SITE, "k"))[0]
    new_fb = struct.unpack("<I", S.assemble([f"b.w #{TRAMP_VA:#x}"], FUNNEL_SITE, "f"))[0]
    new_live = struct.unpack("<I", S.assemble([f"bl #{LIVE_TRAMP_VA:#x}"], LIVE_HOOK, "l"))[0]
    new_still = struct.unpack("<I", S.assemble([f"b.w #{STILL_TRAMP_VA:#x}"], STILL_HOOK, "s"))[0]

    font = V1.build_font()
    data_sec, sym = build_data_section()
    parts = [
        ("installer", build_installer(new_key, new_fb, new_live, new_still), INST_OFF, INST_MAX),
        ("fs_write", build_fs_write(), FS_WRITE_OFF, FS_WRITE_MAX),
        ("cfg_read", build_cfg_read(), CFG_READ_OFF, CFG_READ_MAX),
        ("sync", build_sync(), SYNC_OFF, SYNC_MAX),
        ("helper", build_helper(), HELPER_OFF, HELPER_MAX),
        ("tramp", build_tramp(), TRAMP_OFF, TRAMP_MAX),
        ("swap", build_swap(), SWAP_OFF, SWAP_MAX),
        ("text", build_text(), TEXT_OFF, TEXT_MAX),
        ("draw", build_draw(sym), DRAW_OFF, DRAW_MAX),
        ("redraw", build_redraw_now(), REDRAW_OFF, REDRAW_MAX),
        ("erase", build_erase_now(), ERASE_OFF, ERASE_MAX),
        ("vid_apply", build_vid_apply(sym), VID_APPLY_OFF, VID_APPLY_MAX),
        ("live_tramp", build_lut_tramp(LIVE_TRAMP_VA, "lt"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", build_lut_tramp(STILL_TRAMP_VA, "st"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub", build_lut_stub(sym), LUT_STUB_OFF, LUT_STUB_MAX),
        ("key_stub", build_key_stub(), KEY_STUB_OFF, KEY_STUB_MAX),
        ("font", font, FONT_OFF, FONT_MAX),
        ("data", data_sec, DATA_OFF, DATA_MAX),
    ]
    budget = {}
    blob = bytearray(PLUGIN_SIZE)
    for name, code, off, maxn in parts:
        assert len(code) <= maxn, (name, len(code), maxn)
        blob[off:off + len(code)] = code
        budget[name] = {"off": hex(off), "len": len(code), "max": maxn, "free": maxn - len(code)}

    blob[PATHS_OFF:PATHS_OFF + len(V1.PATH_LOG)] = V1.PATH_LOG
    blob[PATHS_OFF + 0x18:PATHS_OFF + 0x18 + len(V1.PATH_CFG)] = V1.PATH_CFG

    blob[ID_LUT_OFF:ID_LUT_OFF + TABLE_BYTES] = LSEL.pack_logical(COMP.identity())
    recs = LSEL.load_pack(V1.NOVALUTS)
    for i, (_, idx, _) in enumerate(V1.FILMS):
        off = FILMS_OFF + i * TABLE_BYTES
        blob[off:off + TABLE_BYTES] = LSEL.pack_logical(recs[idx][2])

    struct.pack_into("<4sIIIIIII", blob, 0,
                     b"G95P", 0x00200001, PLUGIN_SIZE, 0x20, PLUGIN_LOAD, 0, 1, 1)
    crc = zlib.crc32(blob) & 0xFFFFFFFF
    struct.pack_into("<I", blob, 0x14, crc)

    with open(OUT, "wb") as f:
        f.write(blob)
    sha = hashlib.sha256(blob).hexdigest()

    rep = {
        "plugin": OUT, "size": PLUGIN_SIZE, "sha256": sha, "crc32": f"{crc:08x}",
        "hooks": {
            "key": {"site": hex(KEY_SITE), "orig": hex(KEY_ORIG), "new": hex(new_key), "stub": hex(KEY_STUB_VA)},
            "funnel": {"site": hex(FUNNEL_SITE), "orig": hex(FUNNEL_ORIG), "new": hex(new_fb), "tramp": hex(TRAMP_VA)},
            "live": {"site": hex(LIVE_HOOK), "orig": hex(LIVE_ORIG), "new": hex(new_live), "tramp": hex(LIVE_TRAMP_VA)},
            "still": {"site": hex(STILL_HOOK), "orig": hex(STILL_ORIG), "new": hex(new_still), "tramp": hex(STILL_TRAMP_VA)},
        },
        "video_unlock": {
            "enc_4k_entries": [hex(x) for x in ENC_4K_RTS],
            "rec_limit_site": hex(REC_LIMIT_SITE),
        },
        "budget": budget,
    }
    with open(REPORT, "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=2)
    print(f"BUILT NOVA v2: {OUT} ({PLUGIN_SIZE} B) sha256={sha}")
    for k, v in budget.items():
        print(f"  {k:<12}: {v['len']:4d} / {v['max']:4d} B (free {v['free']})")


if __name__ == "__main__":
    main()
