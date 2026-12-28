#!/usr/bin/env python3
"""G95 NOVA v3.4 — Hardware Overlay Hiding (VIS_SITE) + Rock-Solid S_PREV_RAW Debounce.

Fixes all 3 real-hardware findings from v3.3 (d264b40a):
  1. Hardware Overlay Superimposition (Histogram / Level Gauge / Center Marker / Grid / Peaking):
     - Hooks G95 VIS_SITE (link 0x041CFC5E: bl 0x0432A9B2, exact match to NOVA disp.c VIS_SITE).
     - While NOVA menu is open, zeroes v[4] (Plane A), v[5] (Plane B), v[6] (Plane C) before
       tail-calling VIS_APPLY, hiding ALL live-view hardware overlays cleanly while keeping
       our UI plane and picture intact.
     - Calls LOCK13_ACQ(0x13) -> VIS_REAPPLY(out, 0, 1) -> LOCK13_REL(0x13) for out=0,1 on
       both menu Open (hides immediately) and menu Close (restores all stock overlays instantly).
  2. Multi-Jump Key Bug (1 press jumping multiple rows):
     - Root cause: muting ks[0] caused firmware's ks[1] edge bit to re-fire every 10 ms scan!
     - Fix: maintain our own S_PREV_RAW (0xC0) exactly like NOVA fw.c:206 and compute
       pressed = raw & ~S_PREV_RAW. 1 physical press = strictly 1 action!
  3. Instant Exit from Any Page:
     - Left always goes back 1 level cleanly (HOME -> close).
     - AF/AE LOCK (or Playback) closes immediately from ANY deep page in 1 press.
     - Footer hints clearly show both Left=Back and AF-AE=Close.

New file (AGENTS rule 13: never overwrite previous builders/snapshots).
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
import g95_nova_v1_build as V1                                    # noqa: E402
import g95_nova_v2_build as V2                                    # noqa: E402
import g95_nova_v2_zh_build as ZH                                 # noqa: E402
import g95_nova_v3_zh_build as V3                                 # noqa: E402
import g95_nova_v3_1_zh_build as V31                              # noqa: E402
import g95_nova_v3_3_zh_build as V33                              # noqa: E402

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v3_4_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "nova_v3_4_zh_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT

# ---- Verified firmware addresses ----
KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = (
    V2.KEY_SITE, V2.KEY_ORIG, V2.KEY_TARGET, V2.KEY_STATE)
MUTE_MASK = 0x45F                              # d-pad 0x0F + MENU/SET 0x10 + DISP 0x40 + AF/AE 0x400
HOLD_SCANS = 50                                # ~0.50 s at 100 Hz
FUNNEL_SITE, FUNNEL_ORIG, FUNNEL_CONT, SCREEN_CTX, EGL_WAIT_CLIENT = (
    V2.FUNNEL_SITE, V2.FUNNEL_ORIG, V2.FUNNEL_CONT, V2.SCREEN_CTX, V2.EGL_WAIT_CLIENT)
LIVE_HOOK, LIVE_ORIG, LIVE_STALE = V2.LIVE_HOOK, V2.LIVE_ORIG, V2.LIVE_STALE
STILL_HOOK, STILL_ORIG, STILL_STALE, LUT_ORIG_RT = (
    V2.STILL_HOOK, V2.STILL_ORIG, V2.STILL_STALE, V2.LUT_ORIG_RT)
UI_HOOK, UI_ORIG, UI_STALE = V2.UI_HOOK, V2.UI_ORIG, V2.UI_STALE
EVENT_HOOK, EVENT_ORIG, EVENT_STALE = V2.EVENT_HOOK, V2.EVENT_ORIG, V2.EVENT_STALE

# Verified G95 Hardware Visibility Applier (exact match to NOVA disp.c)
VIS_SITE = A.program_link_to_runtime(0x041CFC5E)       # orig: bl 0x0432A9B2 (0xFEA8F15A)
VIS_ORIG = 0xFEA8F15A
VIS_APPLY = A.program_link_to_runtime(0x0432A9B2)      # hardware visibility applier(u32 *v)
VIS_REAPPLY = A.program_link_to_runtime(0x041CFB8A)    # (out, mask=0, force=1)
LOCK13_ACQ = A.program_link_to_runtime(0x041CFB50)     # (0x13, &ctx)
LOCK13_REL = A.program_link_to_runtime(0x041CFFBC)     # (0x13, &ctx)

ENC_4K_LINKS, ENC_4K_RTS = V2.ENC_4K_LINKS, V2.ENC_4K_RTS
REC_LIMIT_SITE, REC_LIMIT_ORIG, REC_LIMIT_PATCH = (
    V2.REC_LIMIT_SITE, V2.REC_LIMIT_ORIG, V2.REC_LIMIT_PATCH)
FS_PARSE, FS_OPEN, FS_READ, FS_WRITE, FS_CLOSE, FS_FLUSH, DCACHE_CLEAN = (
    V2.FS_PARSE, V2.FS_OPEN, V2.FS_READ, V2.FS_WRITE, V2.FS_CLOSE, V2.FS_FLUSH, V2.DCACHE_CLEAN)
LOWBUF, GUARD_VA, STATE_VA = V2.LOWBUF, V2.GUARD_VA, V2.STATE_VA
STATE_MAGIC = 0x4E4F5638                       # 'NOV8' (clean init for v3.4)
CFG_MAGIC, CFG_XOR = V2.CFG_MAGIC, V2.CFG_XOR
STATE_BYTES = 0xC8                             # 0x847C0D00..0x847C0DC8 < GUARD_VA (0x847C0E00)

S_TRIG = 0xB0                                  # 0=MENU(0x10), 1=DISP(0x40), 2=AF/AE(0x400)
S_HOLD = 0xB4
S_REPLAY = 0xB8
S_REPLAY_KEY = 0xBC
S_PREV_RAW = 0xC0                              # NOVA-style physical prev_raw for rock-solid edge detect!
S_VIS_HITS = 0xC4                              # diagnostic counter: vis_hook calls while open

# ---- Binary layout (reuse v3.1 envelope, carve VIS_HOOK & VIS_REAPPLY from spare INST/KEY space) ----
INST_OFF, INST_MAX = 0x0020, 0x03E0
FS_WRITE_OFF, FS_WRITE_MAX = 0x0400, 0x00C0
CFG_READ_OFF, CFG_READ_MAX = 0x04C0, 0x00E0
SYNC_OFF, SYNC_MAX = 0x05A0, 0x0120
HELPER_OFF, HELPER_MAX = 0x06C0, 0x0020
PATHS_OFF, PATHS_MAX = 0x06E0, 0x0040
TRAMP_OFF, TRAMP_MAX = 0x0720, 0x0040
SWAP_OFF, SWAP_MAX = 0x0760, 0x0120
TEXT_OFF, TEXT_MAX = 0x0880, 0x0160
TOGGLE_OFF, TOGGLE_MAX = 0x09E0, 0x00C0
DRAW_OFF, DRAW_MAX = 0x0AA0, 0x0C60
REDRAW_OFF, REDRAW_MAX = 0x1700, 0x0120
ERASE_OFF, ERASE_MAX = 0x1820, 0x0100
VID_APPLY_OFF, VID_APPLY_MAX = 0x1920, 0x0180
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = 0x1AA0, 0x0030
STILL_TRAMP_OFF, STILL_TRAMP_MAX = 0x1AD0, 0x0030
LUT_STUB_OFF, LUT_STUB_MAX = 0x1B00, 0x0320
KEY_STUB_OFF, KEY_STUB_MAX = 0x1E20, 0x0520    # 1312 B (v3.3 used ~960 B)
VIS_HOOK_OFF, VIS_HOOK_MAX = 0x2340, 0x0060    # 96 B hardware overlay mask hook
VIS_REAP_OFF, VIS_REAP_MAX = 0x23A0, 0x0060    # 96 B vis_reapply_both() helper
WIDTH_OFF, WIDTH_MAX = 0x2400, 0x0100
DATA_OFF, DATA_MAX = 0x2500, 0x0F00
FONT_OFF, FONT_MAX = 0x3400, 0x7200
ID_LUT_OFF, TABLE_BYTES, FILM_COUNT, FILMS_OFF, PLUGIN_SIZE = (
    V31.ID_LUT_OFF, V31.TABLE_BYTES, V31.FILM_COUNT, V31.FILMS_OFF, V31.PLUGIN_SIZE)
WORK_LUT_VA, STOCK_BUF_VA, SECTION_BYTES = V31.WORK_LUT_VA, V31.STOCK_BUF_VA, V31.SECTION_BYTES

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
TOGGLE_VA = PLUGIN_LOAD + TOGGLE_OFF
DRAW_VA = PLUGIN_LOAD + DRAW_OFF
REDRAW_VA = PLUGIN_LOAD + REDRAW_OFF
ERASE_VA = PLUGIN_LOAD + ERASE_OFF
VID_APPLY_VA = PLUGIN_LOAD + VID_APPLY_OFF
LIVE_TRAMP_VA = PLUGIN_LOAD + LIVE_TRAMP_OFF
STILL_TRAMP_VA = PLUGIN_LOAD + STILL_TRAMP_OFF
LUT_STUB_VA = PLUGIN_LOAD + LUT_STUB_OFF
KEY_STUB_VA = PLUGIN_LOAD + KEY_STUB_OFF
VIS_HOOK_VA = PLUGIN_LOAD + VIS_HOOK_OFF
VIS_REAP_VA = PLUGIN_LOAD + VIS_REAP_OFF
WIDTH_VA = PLUGIN_LOAD + WIDTH_OFF
DATA_VA = PLUGIN_LOAD + DATA_OFF
FONT_VA = PLUGIN_LOAD + FONT_OFF
ID_LUT_VA = PLUGIN_LOAD + ID_LUT_OFF
FILMS_VA = PLUGIN_LOAD + FILMS_OFF

VIEW_W, VIEW_H, PANEL_STRIDE, ERASE_BYTES = V31.VIEW_W, V31.VIEW_H, V31.PANEL_STRIDE, V31.ERASE_BYTES
FTR_TXT_Y = V31.FTR_TXT_Y


def build_vis_hook() -> bytes:
    """Hardware visibility applier hook at VIS_SITE (0x041CFC5E):
       r0 = u32 v[11]. While NOVA menu is open (S_FLAGS & 1) and v[0]<=1 and v[1]!=0,
       zero v[4] (Plane A: Histogram/Level/Center), v[5] (Plane B: Grid), v[6] (Plane C: Peaking/AF).
       Then tail-call original VIS_APPLY (0x0432A9B2).
    """
    src = [
        "push {r1-r3}",
        *S.mm("r1", STATE_VA),
        "ldr r2, [r1, #%d]" % V2.S_MAGIC, *S.mm("r3", STATE_MAGIC), "cmp r2, r3", "bne vh_go",
        "ldr r2, [r1, #%d]" % V2.S_FLAGS, "tst r2, #1", "beq vh_go",
        "ldr r2, [r0, #0x00]", "cmp r2, #1", "bhi vh_go",
        "ldr r2, [r0, #0x04]", "cmp r2, #0", "beq vh_go",
        "movs r2, #0",
        "str r2, [r0, #0x10]",            # Plane A = 0 (Histogram / Level Gauge / Center Marker)
        "str r2, [r0, #0x14]",            # Plane B = 0 (Grid / Overlay)
        "str r2, [r0, #0x18]",            # Plane C = 0 (Peaking / AF / Focus)
        "ldr r2, [r1, #%d]" % S_VIS_HITS, "adds r2, #1", "str r2, [r1, #%d]" % S_VIS_HITS,
        "vh_go:",
        "pop {r1-r3}",
        *S.mm("r12", VIS_APPLY | 1),
        "bx r12",
    ]
    return S.assemble(src, VIS_HOOK_VA, "vis_hook")


def build_vis_reapply() -> bytes:
    """Re-apply cached visibility for out=0 (LCD) and out=1 (EVF) under spinlock 0x13."""
    src = [
        "push {r0-r4, lr}",
        "sub sp, #8",
        "movs r4, #0",
        "vr_lp:",
        "movs r0, #0", "str r0, [sp]",
        "movs r0, #0x13", "mov r1, sp", *S.mm("r12", LOCK13_ACQ | 1), "blx r12",
        "mov r0, r4", "movs r1, #0", "movs r2, #1", *S.mm("r12", VIS_REAPPLY | 1), "blx r12",
        "movs r0, #0x13", "mov r1, sp", *S.mm("r12", LOCK13_REL | 1), "blx r12",
        "adds r4, #1", "cmp r4, #2", "blo vr_lp",
        "add sp, #8",
        "pop {r0-r4, pc}",
    ]
    return S.assemble(src, VIS_REAP_VA, "vis_reapply")


def build_installer_v34(new_key: int, new_fb: int, new_live: int, new_still: int, new_vis: int) -> bytes:
    """Extend V2 installer to also patch VIS_SITE (0x041CFC5E -> bl VIS_HOOK_VA) fail-closed."""
    # Build V2 installer, then append VIS_SITE patch cleanly before its final SYNC + log + return?
    # Cleaner & zero-fragility: emit the 5-hook installer directly reusing V2's exact helper calls!
    def patch_hook(site: int, orig: int, new: int, tag: str) -> list[str]:
        return [
            *S.mm("r0", site), "ldr r1, [r0]",
            *S.mm("r2", orig), "cmp r1, r2", f"beq ok_{tag}",
            *S.mm("r2", new), "cmp r1, r2", f"beq sk_{tag}",
            f"b sk_{tag}",
            f"ok_{tag}:", *S.mm("r2", new), "str r2, [r0]",
            f"bl #{SYNC_VA:#x}",
            f"sk_{tag}:",
        ]

    # Reuse V2.build_installer for the 4 hooks + state init + cfg load + log,
    # and prepend a tiny fail-closed VIS_SITE patch right at INST_VA?
    # Even simpler: write a standalone clean installer that calls VIS_SITE patch right after V2's 4 hooks!
    base_inst = V2.build_installer(new_key, new_fb, new_live, new_still)
    # Locate the final `pop {r4-r11, pc}` (last 4 bytes of V2 installer: 0xbd 0xe8 0xf0 0x8f -> e8bd 8ff0 in Thumb2)
    assert base_inst[-4:] == bytes([0xbd, 0xe8, 0xf0, 0x8f]), base_inst[-8:].hex()
    tail_va = INST_VA + len(base_inst) - 4
    vis_patch_src = [
        *S.mm("r0", VIS_SITE), "ldr r1, [r0]",
        *S.mm("r2", VIS_ORIG), "cmp r1, r2", "beq vp_do",
        *S.mm("r2", new_vis), "cmp r1, r2", "beq vp_done",
        "b vp_done",
        "vp_do:", *S.mm("r2", new_vis), "str r2, [r0]",
        f"bl #{SYNC_VA:#x}",
        "vp_done:",
        "pop {r4-r11, pc}",
    ]
    vis_patch = S.fix_external_bls(S.assemble(vis_patch_src, tail_va, "inst_vis_tail"), tail_va, [SYNC_VA])
    return base_inst[:-4] + vis_patch


def build_v34_strings_and_font() -> tuple[bytes, bytes, bytes, dict[str, int], int]:
    """Update footer hints to clearly show both Left=Back and AF-AE=Instant Close."""
    raw_strings = {
        "hdr0": "G95 NOVA 主菜单",
        "hdr1": "胶片与色彩",
        "hdr2": "视频性能解锁",
        "hdr3": "构图与叠加层",
        "hdr4": "曝光与对焦",
        "hdr5": "工具与系统",
        "hdr6": "选择胶片",
        "ftr_home": "上下 选择   右/SET 进入   左/AF-AE 关闭",
        "ftr_sub":  "上下 选行   右/SET 调节   左 返回   AF-AE 关闭",
        "ftr_pick": "上下 切换   右/SET +6页   左 返回   AF-AE 关闭",
        "h0": "胶片与色彩",
        "h1": "视频性能解锁",
        "h2": "构图与叠加层",
        "h3": "曝光与对焦",
        "h4": "工具与系统",
        "h5": "关闭菜单",
        "f0": "胶片开关",
        "f1": "选择胶片",
        "f2": "胶片强度",
        "f3": "对比度",
        "f4": "色彩模式",
        "f5": "< 返回主菜单",
        "v0": "4K 码率",
        "v1": "无限录制时长",
        "v2": "Open Gate 4:3",
        "v3": "隐藏画质",
        "v4": "同步扫描",
        "v5": "< 返回主菜单",
        "o0": "画幅参考线",
        "o1": "安全框",
        "o2": "录制红框",
        "o3": "夜间红屏",
        "o4": "< 返回主菜单",
        "e0": "M档曝光补偿",
        "e1": "最低快门限制",
        "e2": "ISO 上下限",
        "e3": "对焦点放大",
        "e4": "< 返回主菜单",
        "t0": "呼出快捷键",
        "t1": "自动记忆配置",
        "t2": "恢复原厂默认",
        "t3": "快门次数",
        "t4": "关于本机",
        "t5": "< 返回主菜单",
        "tr0": "长按 MENU",
        "tr1": "长按 DISP.",
        "tr2": "长按 AF/AE",
        "st_hdr": "实时状态",
        "st_lut": "胶片模拟",
        "st_str": "强度 / 对比",
        "st_4k":  "4K 码率",
        "st_lim": "录制时限",
        "st_on":  "已开启",
        "st_off": "已关闭",
        "soon":   "待开发",
        "auto_ok": "已开启",
        "rst_go": "按右/SET重置",
        "about_v": "G95 V1.2",
        "chev": ">",
        "m0": "自动", "m1": "全通道", "m2": "仅色度",
        "c0": "-2", "c1": "-1", "c2": "0", "c3": "+1", "c4": "+2",
        "r0": "原厂 100M", "r1": "125 Mbps", "r2": "150 Mbps", "r3": "200 Mbps",
        "lim0": "原厂 29:59", "lim1": "无限制",
    }
    for k in range(11):
        raw_strings[f"str_{k}"] = f"{k * 10}%"
    for i, (name, _, _) in enumerate(ZH.FILMS_ZH):
        raw_strings[f"film_{i}"] = name
    for i in range(6):
        raw_strings[f"cnt6_{i}"] = f"{i + 1} / 6"
    for i in range(5):
        raw_strings[f"cnt5_{i}"] = f"{i + 1} / 5"
    for i in range(24):
        raw_strings[f"cnt24_{i}"] = f"{i + 1:02d} / 24"

    seen: dict[str, int] = {}
    chars: list[str] = []
    for text in raw_strings.values():
        for ch in text:
            if ch not in seen:
                seen[ch] = len(chars) + 1
                chars.append(ch)

    widths, font_bytes = V3.render_yahei_24_aa(chars)

    buf = bytearray()
    sym: dict[str, int] = {}
    for k, text in raw_strings.items():
        sym[k] = DATA_VA + len(buf)
        buf.extend(bytes(seen[ch] for ch in text) + b"\x00")
    while len(buf) & 3:
        buf.append(0)

    for pname, bg, fg in (
        ("pal_white_bg",  V3.COL_BG,   V3.COL_WHITE),
        ("pal_white_sel", V3.COL_SEL,  V3.COL_WHITE),
        ("pal_white_crd", V3.COL_CARD, V3.COL_WHITE),
        ("pal_amber_bg",  V3.COL_BG,   V3.COL_AMBER),
        ("pal_amber_sel", V3.COL_SEL,  V3.COL_AMBER),
        ("pal_amber_crd", V3.COL_CARD, V3.COL_AMBER),
        ("pal_gray_bg",   V3.COL_BG,   0x8E8E96FF),
        ("pal_gray_sel",  V3.COL_SEL,  0xB0B0BAFF),
        ("pal_gray_crd",  V3.COL_CARD, 0x8E8E96FF),
    ):
        sym[pname] = DATA_VA + len(buf)
        buf.extend(V3._make_pal(bg, fg))

    def add_ptrs(name: str, keys: list[str]) -> None:
        sym[name] = DATA_VA + len(buf)
        for k in keys:
            buf.extend(struct.pack("<I", sym[k]))

    add_ptrs("hdr_ptrs", [f"hdr{i}" for i in range(7)])
    add_ptrs("home_ptrs", [f"h{i}" for i in range(6)])
    add_ptrs("film_row_ptrs", [f"f{i}" for i in range(6)])
    add_ptrs("vid_row_ptrs", [f"v{i}" for i in range(6)])
    add_ptrs("ovl_row_ptrs", [f"o{i}" for i in range(5)])
    add_ptrs("exp_row_ptrs", [f"e{i}" for i in range(5)])
    add_ptrs("tls_row_ptrs", [f"t{i}" for i in range(6)])
    add_ptrs("trig_ptrs", ["tr0", "tr1", "tr2"])
    add_ptrs("mode_ptrs", ["m0", "m1", "m2"])
    add_ptrs("con_ptrs", [f"c{i}" for i in range(5)])
    add_ptrs("rate_ptrs", [f"r{i}" for i in range(4)])
    add_ptrs("str_ptrs", [f"str_{k}" for k in range(11)])
    add_ptrs("film_ptrs", [f"film_{i}" for i in range(FILM_COUNT)])
    add_ptrs("cnt6_ptrs", [f"cnt6_{i}" for i in range(6)])
    add_ptrs("cnt5_ptrs", [f"cnt5_{i}" for i in range(5)])
    add_ptrs("cnt24_ptrs", [f"cnt24_{i}" for i in range(24)])

    sym["enc_4k_addrs"] = DATA_VA + len(buf)
    for rt in ENC_4K_RTS:
        buf.extend(struct.pack("<I", rt))

    sym["rate_vals"] = DATA_VA + len(buf)
    for tgt, mx in ((100_000_000, 96_000_000),
                    (125_000_000, 120_000_000),
                    (150_000_000, 144_000_000),
                    (200_000_000, 192_000_000)):
        buf.extend(struct.pack("<II", tgt, mx))

    sym["film_flags"] = DATA_VA + len(buf)
    for _, _, fl in ZH.FILMS_ZH:
        buf.append(fl)
    while len(buf) & 3:
        buf.append(0)

    assert len(buf) <= DATA_MAX, (len(buf), DATA_MAX)
    return widths, font_bytes, bytes(buf), sym, len(chars)


def build_key_stub_v34() -> bytes:
    """NOVA-grade Key Handler:
       - Uses OUR OWN S_PREV_RAW rising-edge detector (r5 = r0 & ~prev_raw) -> 1 press = strictly 1 action!
       - Calls VIS_REAP_VA on menu Open (hides all hardware overlays) AND Close (restores all overlays)!
       - Non-destructive Long-Press Trigger (50 scans) + 6-scan Short-Press Replay to stock!
       - Native Panasonic controls: Left = always Back (HOME -> Close), Right/SET = Enter/Cycle,
         AF/AE LOCK (or Playback) = Instant Close from ANY page!
    """
    src = [
        "push {r0-r7, lr}",
        f"bl #{KEY_TARGET:#x}",
        *S.mm("r3", STATE_VA),
        "ldr r0, [r3, #%d]" % V2.S_MAGIC, *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "bne ks_done",
        "ldr r0, [r3, #%d]" % V2.S_SCANS, "adds r0, #1", "str r0, [r3, #%d]" % V2.S_SCANS,
        *S.mm("r4", KEY_STATE),
        "ldr r0, [r4, #0x00]",                    # r0 = true physical held keys
        # ---- NOVA-style S_PREV_RAW rising edge detector: r5 = r0 & ~prev_raw ----
        "ldr r2, [r3, #%d]" % S_PREV_RAW,
        "bic r5, r0, r2",                         # r5 = TRUE single-scan rising edge!
        "str r0, [r3, #%d]" % S_PREV_RAW,         # update prev_raw BEFORE any muting!
        "ldr r1, [r3, #%d]" % V2.S_FLAGS,
        # Hardware switch / power-off monitor ([ks+0x30])
        "tst r1, #1", "beq chk_pb_close",
        "ldr r2, [r4, #0x30]", "ldr r6, [r3, #%d]" % V2.S_SW30, "cmp r2, r6", "beq chk_pb_close",
        "bic r1, r1, #5", "str r1, [r3, #%d]" % V2.S_FLAGS,
        *S.mm("r6", GUARD_VA), "movs r2, #0", "str r2, [r6]",
        f"bl #{ERASE_VA:#x}",
        f"bl #{VIS_REAP_VA:#x}", "b ks_done",
        # Playback closes menu if currently open
        "chk_pb_close:",
        "tst r5, #0x200", "beq chk_open",
        "tst r1, #1", "beq chk_open",
        "bic r1, r1, #5", "str r1, [r3, #%d]" % V2.S_FLAGS,
        *S.mm("r6", GUARD_VA), "movs r2, #0", "str r2, [r6]",
        f"bl #{ERASE_VA:#x}",
        f"bl #{VIS_REAP_VA:#x}", "b ks_done",
        # ---- OPEN vs CLOSED ----
        "chk_open:",
        "tst r1, #1", "bne is_open",
        # ==== CLOSED: wait_release guard first ====
        "tst r1, #4", "beq cl_trig",
        *S.mm("r2", MUTE_MASK), "tst r0, r2", "bne do_mt",
        "bic r1, r1, #4", "str r1, [r3, #%d]" % V2.S_FLAGS,
        # ==== CLOSED: Resolve current trigger key ck into r7 ====
        "cl_trig:",
        "ldr r2, [r3, #%d]" % S_TRIG,
        "cmp r2, #1", "beq tr_disp", "cmp r2, #2", "beq tr_afae",
        "movs r7, #0x10", "b tr_ok",
        "tr_disp:", "movs r7, #0x40", "b tr_ok",
        "tr_afae:", *S.mm("r7", 0x400),
        "tr_ok:",
        "tst r0, r7", "beq tr_rel",
        # Trigger key HELD: hide ck from stock while measuring hold
        "mrs r6, cpsr", "cpsid i",
        "ldr r2, [r4, #0x00]", "bic r2, r2, r7", "str r2, [r4, #0x00]",
        "ldr r2, [r4, #0x04]", "bic r2, r2, r7", "str r2, [r4, #0x04]",
        "ldr r2, [r4, #0x08]", "bic r2, r2, r7", "str r2, [r4, #0x08]",
        "ldr r2, [r4, #0x0c]", "bic r2, r2, r7", "str r2, [r4, #0x0c]",
        "msr cpsr_c, r6",
        "tst r1, #0x10", "bne cl_replay",
        "ldr r2, [r3, #%d]" % S_HOLD, "adds r2, #1", "str r2, [r3, #%d]" % S_HOLD,
        "cmp r2, #%d" % HOLD_SCANS, "blt cl_replay",
        # Hold reached 0.50 s -> OPEN NOVA + HIDE HARDWARE OVERLAYS!
        "movs r2, #0", "str r2, [r3, #%d]" % S_HOLD,
        "str r2, [r3, #%d]" % S_REPLAY,
        "orr r1, r1, #0x11", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "ldr r2, [r4, #0x30]", "str r2, [r3, #%d]" % V2.S_SW30,
        "ldr r2, [r3, #%d]" % V2.S_OPEN, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_OPEN,
        f"bl #{VIS_REAP_VA:#x}",
        f"bl #{REDRAW_VA:#x}", "b do_mt",
        # Trigger key RELEASED
        "tr_rel:",
        "tst r1, #0x10", "beq tr_chk_short",
        "bic r1, r1, #0x10", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "movs r2, #0", "str r2, [r3, #%d]" % S_HOLD,
        "mrs r6, cpsr", "cpsid i",
        "ldr r2, [r4, #0x0c]", "bic r2, r2, r7", "str r2, [r4, #0x0c]",
        "msr cpsr_c, r6",
        "b cl_replay",
        "tr_chk_short:",
        "ldr r2, [r3, #%d]" % S_HOLD, "cmp r2, #0", "beq cl_replay",
        # SHORT PRESS -> start 6-scan clean press/hold/release replay to stock!
        "movs r2, #0", "str r2, [r3, #%d]" % S_HOLD,
        "movs r2, #6", "str r2, [r3, #%d]" % S_REPLAY,
        "str r7, [r3, #%d]" % S_REPLAY_KEY,
        "mrs r6, cpsr", "cpsid i",
        "ldr r2, [r4, #0x0c]", "bic r2, r2, r7", "str r2, [r4, #0x0c]",
        "msr cpsr_c, r6",
        "cl_replay:",
        "ldr r2, [r3, #%d]" % S_REPLAY, "cmp r2, #0", "beq ks_done",
        "ldr r7, [r3, #%d]" % S_REPLAY_KEY,
        "subs r6, r2, #1", "str r6, [r3, #%d]" % S_REPLAY,
        "mrs r6, cpsr", "cpsid i",
        "cmp r2, #6", "beq rep_press",
        "cmp r2, #1", "beq rep_rel",
        "ldr r1, [r4, #0x00]", "orr r1, r1, r7", "str r1, [r4, #0x00]",
        "b rep_end",
        "rep_press:",
        "ldr r1, [r4, #0x00]", "orr r1, r1, r7", "str r1, [r4, #0x00]",
        "ldr r1, [r4, #0x04]", "orr r1, r1, r7", "str r1, [r4, #0x04]",
        "b rep_end",
        "rep_rel:",
        "ldr r1, [r4, #0x0c]", "orr r1, r1, r7", "str r1, [r4, #0x0c]",
        "rep_end:",
        "msr cpsr_c, r6", "b ks_done",

        # ==== OPEN: Rock-Solid Native Panasonic Controls (using r5 = S_PREV_RAW rising edge!) ====
        "is_open:",
        "movs r2, #0", "str r2, [r3, #%d]" % S_HOLD, "str r2, [r3, #%d]" % S_REPLAY,
        # AF/AE LOCK (0x400) immediately closes from ANY page!
        *S.mm("r2", 0x400), "tst r5, r2", "bne do_close",
        "ldr r1, [r3, #%d]" % V2.S_PAGE,
        "cmp r1, #0", "beq k_home",
        "cmp r1, #1", "beq k_film",
        "cmp r1, #2", "beq k_vid",
        "cmp r1, #5", "beq k_tls",
        "cmp r1, #6", "beq k_pick",
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x12", "beq move_5",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "cmp r2, #4", "beq go_home", "b do_mt",
        "k_home:",
        "tst r5, #0xc", "bne move_6",
        "tst r5, #0x1", "bne do_close",
        "tst r5, #0x12", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "cmp r2, #5", "beq do_close",
        "adds r2, #1", "str r2, [r3, #%d]" % V2.S_PAGE,
        "movs r2, #0", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "move_6:",
        "tst r5, #0x4", "beq m6_dn",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "subs r2, #1", "bge m6_ok", "movs r2, #5",
        "m6_ok:", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "m6_dn:",
        "tst r5, #0x8", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "adds r2, #1", "cmp r2, #6", "blo m6_ok", "movs r2, #0", "b m6_ok",
        "move_5:",
        "tst r5, #0x4", "beq m5_dn",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "subs r2, #1", "bge m5_ok", "movs r2, #4",
        "m5_ok:", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "m5_dn:",
        "tst r5, #0x8", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "adds r2, #1", "cmp r2, #5", "blo m5_ok", "movs r2, #0", "b m5_ok",
        "k_film:",
        "tst r5, #0xc", "bne move_6",
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x12", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #0", "beq f_lut", "cmp r2, #1", "beq f_film",
        "cmp r2, #2", "beq f_str", "cmp r2, #3", "beq f_con",
        "cmp r2, #5", "beq go_home",
        "ldr r2, [r3, #%d]" % V2.S_FMODE,
        "adds r2, #1", "cmp r2, #3", "blo fm_ok", "movs r2, #0",
        "fm_ok:", "str r2, [r3, #%d]" % V2.S_FMODE, "b dirty_lut",
        "f_lut:",
        "ldr r2, [r3, #%d]" % V2.S_LUT_ON, "eor r2, r2, #1", "str r2, [r3, #%d]" % V2.S_LUT_ON, "b dirty_lut",
        "f_film:",
        "movs r2, #6", "str r2, [r3, #%d]" % V2.S_PAGE, "b sync_sc",
        "f_str:",
        "ldr r2, [r3, #%d]" % V2.S_STRENGTH,
        "subs r2, #1", "cmp r2, #1", "bge fs_ok", "movs r2, #10",
        "fs_ok:", "str r2, [r3, #%d]" % V2.S_STRENGTH, "b dirty_lut",
        "f_con:",
        "ldr r2, [r3, #%d]" % V2.S_CONTRAST,
        "adds r2, #1", "cmp r2, #5", "blo fc_ok", "movs r2, #0",
        "fc_ok:", "str r2, [r3, #%d]" % V2.S_CONTRAST, "b dirty_lut",
        "k_vid:",
        "tst r5, #0xc", "bne move_6",
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x12", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #0", "beq v_rate", "cmp r2, #1", "beq v_lim",
        "cmp r2, #5", "beq go_home", "b do_mt",
        "v_rate:",
        "ldr r2, [r3, #%d]" % V2.S_VID_RATE,
        "adds r2, #1", "cmp r2, #4", "blo vr_ok2", "movs r2, #0",
        "vr_ok2:", "str r2, [r3, #%d]" % V2.S_VID_RATE, "b apply_vid",
        "v_lim:",
        "ldr r2, [r3, #%d]" % V2.S_VID_UNLIM, "eor r2, r2, #1", "str r2, [r3, #%d]" % V2.S_VID_UNLIM,
        "apply_vid:",
        f"bl #{VID_APPLY_VA:#x}",
        "ldr r1, [r3, #%d]" % V2.S_FLAGS, "orr r1, r1, #8", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "b do_rd",
        "k_tls:",
        "tst r5, #0xc", "bne move_6",
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x12", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #0", "beq t_trig",
        "cmp r2, #5", "beq go_home",
        "cmp r2, #2", "bne do_mt",
        "movs r2, #0",
        "str r2, [r3, #%d]" % V2.S_LUT_ON, "str r2, [r3, #%d]" % V2.S_FILM,
        "str r2, [r3, #%d]" % V2.S_FMODE, "str r2, [r3, #%d]" % V2.S_VID_RATE,
        "str r2, [r3, #%d]" % V2.S_VID_UNLIM, "str r2, [r3, #%d]" % S_TRIG,
        "movs r2, #10", "str r2, [r3, #%d]" % V2.S_STRENGTH,
        "movs r2, #2", "str r2, [r3, #%d]" % V2.S_CONTRAST,
        f"bl #{VID_APPLY_VA:#x}", "b dirty_lut",
        "t_trig:",
        "ldr r2, [r3, #%d]" % S_TRIG, "adds r2, #1", "cmp r2, #3", "blo tt_ok", "movs r2, #0",
        "tt_ok:", "str r2, [r3, #%d]" % S_TRIG, "b do_rd",
        "k_pick:",
        "tst r5, #0x1", "beq kp_up",
        "movs r2, #1", "str r2, [r3, #%d]" % V2.S_PAGE,
        "str r2, [r3, #%d]" % V2.S_ROW,
        "b do_rd",
        "kp_up:",
        "tst r5, #0x4", "beq kp_dn",
        "ldr r2, [r3, #%d]" % V2.S_FILM, "subs r2, #1", "bge kp_set", "movs r2, #23", "b kp_set",
        "kp_dn:",
        "tst r5, #0x8", "beq kp_pg",
        "ldr r2, [r3, #%d]" % V2.S_FILM, "adds r2, #1", "cmp r2, #24", "blo kp_set", "movs r2, #0", "b kp_set",
        "kp_pg:",
        "tst r5, #0x12", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_FILM, "adds r2, #6", "cmp r2, #24", "blo kp_set", "subs r2, #24",
        "kp_set:",
        "str r2, [r3, #%d]" % V2.S_FILM,
        "movs r2, #1", "str r2, [r3, #%d]" % V2.S_LUT_ON,
        "sync_sc:",
        "ldr r2, [r3, #%d]" % V2.S_FILM, "ldr r1, [r3, #%d]" % V2.S_SCROLL,
        "cmp r2, r1", "bge sc_h", "mov r1, r2", "b sc_s",
        "sc_h:", "adds r5, r1, #5", "cmp r2, r5", "ble sc_s", "subs r1, r2, #5",
        "sc_s:", "str r1, [r3, #%d]" % V2.S_SCROLL,
        "dirty_lut:",
        "ldr r2, [r3, #%d]" % V2.S_LUT_VER, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_LUT_VER,
        "ldr r1, [r3, #%d]" % V2.S_FLAGS, "orr r1, r1, #8", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "do_rd:", f"bl #{REDRAW_VA:#x}", "b do_mt",
        "go_home:",
        "movs r2, #0", "str r2, [r3, #%d]" % V2.S_PAGE, "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "do_close:",
        "ldr r1, [r3, #%d]" % V2.S_FLAGS, "bic r1, r1, #1", "orr r1, r1, #4", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "ldr r2, [r3, #%d]" % V2.S_CLOSE, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_CLOSE,
        *S.mm("r5", GUARD_VA), "movs r2, #0", "str r2, [r5]",
        f"bl #{ERASE_VA:#x}",
        f"bl #{VIS_REAP_VA:#x}",
        # ---- MUTEKEY=2: IRQ-locked clear of 0x45F ----
        "do_mt:",
        "mrs r5, cpsr", "cpsid i", "movs r1, #4", *S.mm("r6", MUTE_MASK),
        "mt_lp:", "ldr r2, [r4]", "bic r2, r2, r6", "str r2, [r4], #4",
        "subs r1, #1", "bne mt_lp", "msr cpsr_c, r5",
        "ldr r2, [r3, #%d]" % V2.S_MUTED, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_MUTED,
        "ks_done:", "pop {r0-r7, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, KEY_STUB_VA, "nova v3.4 key stub"),
        KEY_STUB_VA,
        [KEY_TARGET, ERASE_VA, VIS_REAP_VA, ERASE_VA, VIS_REAP_VA,
         VIS_REAP_VA, REDRAW_VA, VID_APPLY_VA, VID_APPLY_VA, REDRAW_VA,
         ERASE_VA, VIS_REAP_VA])


def _sync_vas() -> None:
    V33._sync_vas()
    V2.STATE_MAGIC = STATE_MAGIC
    V2.STATE_BYTES = STATE_BYTES
    V33.STATE_MAGIC = STATE_MAGIC


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    _sync_vas()
    assert PLUGIN_LOAD + PLUGIN_SIZE <= WORK_LUT_VA
    assert WORK_LUT_VA + TABLE_BYTES <= STOCK_BUF_VA
    assert STOCK_BUF_VA + 2 * SECTION_BYTES <= 0x847F0000
    assert STATE_VA + STATE_BYTES <= GUARD_VA

    new_key = struct.unpack("<I", S.assemble([f"bl #{KEY_STUB_VA:#x}"], KEY_SITE, "k"))[0]
    new_fb = struct.unpack("<I", S.assemble([f"b.w #{TRAMP_VA:#x}"], FUNNEL_SITE, "f"))[0]
    new_live = struct.unpack("<I", S.assemble([f"bl #{LIVE_TRAMP_VA:#x}"], LIVE_HOOK, "l"))[0]
    new_still = struct.unpack("<I", S.assemble([f"b.w #{STILL_TRAMP_VA:#x}"], STILL_HOOK, "s"))[0]
    new_vis = struct.unpack("<I", S.assemble([f"bl #{VIS_HOOK_VA:#x}"], VIS_SITE, "v"))[0]

    widths, font_bytes, data_sec, sym, n_glyphs = build_v34_strings_and_font()
    parts = [
        ("installer", build_installer_v34(new_key, new_fb, new_live, new_still, new_vis), INST_OFF, INST_MAX),
        ("fs_write", V2.build_fs_write(), FS_WRITE_OFF, FS_WRITE_MAX),
        ("cfg_read", V2.build_cfg_read(), CFG_READ_OFF, CFG_READ_MAX),
        ("sync", V2.build_sync(), SYNC_OFF, SYNC_MAX),
        ("helper", V2.build_helper(), HELPER_OFF, HELPER_MAX),
        ("tramp", V2.build_tramp(), TRAMP_OFF, TRAMP_MAX),
        ("swap", V2.build_swap(), SWAP_OFF, SWAP_MAX),
        ("text_aa", V3.build_text_aa(), TEXT_OFF, TEXT_MAX),
        ("toggle", V31.build_toggle_pill_30(), TOGGLE_OFF, TOGGLE_MAX),
        ("draw_v33", V33.build_draw_v33(sym), DRAW_OFF, DRAW_MAX),
        ("redraw", V31.build_redraw_v31(), REDRAW_OFF, REDRAW_MAX),
        ("erase", V31.build_erase_v31(), ERASE_OFF, ERASE_MAX),
        ("vid_apply", V2.build_vid_apply(sym), VID_APPLY_OFF, VID_APPLY_MAX),
        ("live_tramp", V2.build_lut_tramp(LIVE_TRAMP_VA, "lt"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V2.build_lut_tramp(STILL_TRAMP_VA, "st"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub", V2.build_lut_stub(sym), LUT_STUB_OFF, LUT_STUB_MAX),
        ("key_stub", build_key_stub_v34(), KEY_STUB_OFF, KEY_STUB_MAX),
        ("vis_hook", build_vis_hook(), VIS_HOOK_OFF, VIS_HOOK_MAX),
        ("vis_reap", build_vis_reapply(), VIS_REAP_OFF, VIS_REAP_MAX),
        ("widths", widths, WIDTH_OFF, WIDTH_MAX),
        ("data", data_sec, DATA_OFF, DATA_MAX),
        ("font_aa", font_bytes, FONT_OFF, FONT_MAX),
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
    for i, (_, idx, _) in enumerate(ZH.FILMS_ZH):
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
        "viewport": [VIEW_W, VIEW_H], "mute_mask": hex(MUTE_MASK),
        "hold_scans": HOLD_SCANS, "glyph_count": n_glyphs,
        "hooks": {
            "key": {"site": hex(KEY_SITE), "orig": hex(KEY_ORIG), "new": hex(new_key), "stub": hex(KEY_STUB_VA)},
            "funnel": {"site": hex(FUNNEL_SITE), "orig": hex(FUNNEL_ORIG), "new": hex(new_fb), "tramp": hex(TRAMP_VA)},
            "live": {"site": hex(LIVE_HOOK), "orig": hex(LIVE_ORIG), "new": hex(new_live), "tramp": hex(LIVE_TRAMP_VA)},
            "still": {"site": hex(STILL_HOOK), "orig": hex(STILL_ORIG), "new": hex(new_still), "tramp": hex(STILL_TRAMP_VA)},
            "vis": {"site": hex(VIS_SITE), "orig": hex(VIS_ORIG), "new": hex(new_vis), "stub": hex(VIS_HOOK_VA)},
        },
        "budget": budget,
    }
    with open(REPORT, "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=2)
    print(f"BUILT NOVA v3.4 ZH (VIS_SITE + S_PREV_RAW): {OUT} ({PLUGIN_SIZE} B) glyphs={n_glyphs} sha256={sha}")


if __name__ == "__main__":
    main()
