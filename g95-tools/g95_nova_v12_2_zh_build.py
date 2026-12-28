#!/usr/bin/env python3
"""G95 NOVA v12.2-zh — AAC Audio Fix + Empty Page 4 Fix + 4K 30p/25p/24p Full 1.12X Wide Readout.

Built strictly non-overwriting over locked v12.1-zh (Rule 13: r12 / v11.0 / v11.1 / v12.0 / v12.1 untouched):
  1. Unlocked FHD Audio Codec Fix (`w7` in `.data` 0x05EC88EC: `2 (LPCM) <-> 1 (AAC)`):
     - Flips all 9 unlocked high-bitrate MP4 FHD QIDs (`0x63, 0x50, 0x62, 0x65, 0x53, 0x64, 0x69, 0x56, 0x68`)
       from `w7=2` (LPCM) to `w7=1` (AAC), fixing BOTH the real audio muxer (`0x041F1754` -> `0 = AAC`) AND
       Panasonic's on-screen Rec Quality audio description (`0x040D5B8C` / `0x04194826` -> standard MP4+AAC).
     - Fail-closed anchor check across all 9 `.data` words (`2` or `1`) BEFORE any write; 100% atomic restore
       (`1 -> 2`) when toggled OFF or Reset All, using callee-saved `r8` across every `DCACHE_CLEAN` call.
  2. Eliminate Empty Page 4 in Native「动态影像 -> 录制质量」Menu:
     - Root-caused directly in Panasonic's menu engine: `0x041203F6` sets placeholder entries `0x8075` & `0x8076`
       to `state=5`, which `0x0413E2FA` (page counter) COUNTS (+2 phantom slots -> 15+2=17 -> 4 pages on NTSC!)
       while `0x0413EA24`/`0x0413EA8E` (item renderer) SKIPS -> empty Page 4!
     - Fix: `nat_cm:` skips `0x8075` & `0x8076` when building our RAM menu table `NAT_MENU_VA` (`0x847C2C00`),
       leaving stock `0x05EB11B4` 100% untouched. Result: `0x0413E2FA == 0x0413E0DA` (`15` = 3 full pages on NTSC,
       `19` = 4 non-empty pages on PAL/Dual) — ZERO empty trailing page!
  3. Extend Wide `1.12X` (`4608x2592`) Readout + 1:1 Standby LV Sync to ALL 4K Frame Rates (`30p / 25p / 24p`):
     - Wires factory ROM Mode-4 (`5280x3044`) slots `LVM[31]` (29.97p) and `LVM[32]` (25.00p) directly into the
       4 verified 4K 30p/25p rows (`TBL21/TBL1_4K30_LVM_VA`: `35 <-> 31`; `TBL21/TBL1_4K25_LVM_VA`: `36 <-> 32`)
       alongside hardware-proven 4K 24p (`37 <-> 33`) with fail-closed anchor checks and reverse-order restore.
     - Widens `fw4k_hook_v122` to accept `r12 in {31, 32, 33}` (Rec/CV-LV for 4K 30p/25p/24p) AND Standby LV
       (`r12 == 0` & `[CAP_REC_VA+0x156] == 5` for ALL 4K MP4 frame rates), keeping FHD (Mode 5, 1.000x full width)
       and photo untouched.
  4. Preserves v12.1 Bank-0 + Bank-1 Control Wheel / Dial navigation (`MUTE_MASK = 0x0C00045F`, 0% leak) &
     all 7 unified Sub-Pickers; `STATE_MAGIC = 'N122'`, `about_v = 'NOVA V12.2'`.
"""
from __future__ import annotations

import hashlib
import inspect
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
import g95_nova_v3_4_zh_build as V34                              # noqa: E402
import g95_nova_v3_5_zh_build as V35                              # noqa: E402
import g95_nova_v4_0_zh_build as V40                              # noqa: E402
import g95_nova_v4_1_zh_build as V41                              # noqa: E402
import g95_nova_v4_2_zh_build as V42                              # noqa: E402
import g95_nova_v5_0_zh_build as V50                              # noqa: E402
import g95_nova_v6_0_zh_build as V60                              # noqa: E402
import g95_nova_v6_1_zh_build as V61                              # noqa: E402
import g95_nova_v7_0_zh_build as V70                              # noqa: E402
import g95_nova_v7_3_zh_build as V73                              # noqa: E402
import g95_nova_v8_0_zh_build as V80                              # noqa: E402
import g95_nova_v8_1_zh_build as V81                              # noqa: E402
import g95_nova_v8_2_zh_build as V82                              # noqa: E402
import g95_nova_v8_3_zh_build as V83                              # noqa: E402
import g95_nova_v8_4_zh_build as V84                              # noqa: E402
import g95_nova_v8_5_zh_build as V85                              # noqa: E402
import g95_nova_v8_6_zh_build as V86                              # noqa: E402
import g95_nova_v8_7_zh_build as V87                              # noqa: E402
import g95_nova_v8_8_zh_build as V88                              # noqa: E402
import g95_nova_v8_9_zh_build as V89                              # noqa: E402
import g95_nova_v9_0_zh_build as V90                              # noqa: E402
import g95_nova_v9_1_zh_build as V91                              # noqa: E402
import g95_nova_v9_2_zh_build as V92                              # noqa: E402
import g95_nova_v9_3_zh_build as V93                              # noqa: E402
import g95_nova_v9_4_zh_build as V94                              # noqa: E402
import g95_nova_v9_5_zh_build as V95                              # noqa: E402
import g95_nova_v9_6_zh_build as V96                              # noqa: E402
import g95_nova_v9_7_zh_build as V97                              # noqa: E402
import g95_nova_v9_8_zh_build as V98                              # noqa: E402
import g95_nova_v9_9_zh_build as V99                              # noqa: E402
import g95_nova_v10_0_zh_build_r12 as R12                         # noqa: E402
import g95_nova_v11_0_zh_build as V110                            # noqa: E402
import g95_nova_v11_1_zh_build as V111                            # noqa: E402
import g95_nova_v12_0_zh_build as V120                            # noqa: E402
import g95_nova_v12_1_zh_build as V121                            # noqa: E402
import g95_pad_ref_scan as PADS                                   # noqa: E402

# Re-export verified firmware constants from V121 (layout & v12.2 constants defined fresh below!)
for _k, _v in vars(V121).items():
    if not _k.startswith("__") and _k not in ("main", "OUT_DIR", "OUT", "OUT_FONT"):
        globals()[_k] = _v

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v12_2_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
OUT_FONT = os.path.join(OUT_DIR, "G95FONT.BIN")

STATE_MAGIC = int.from_bytes(b"N122", "little")                   # 'N122' clean cold reload over v12.1!
DIAL_B0_CW  = V121.DIAL_B0_CW                                     # 0x04000000
DIAL_B0_CCW = V121.DIAL_B0_CCW                                    # 0x08000000
MUTE_MASK   = V121.MUTE_MASK                                      # 0x0C00045F (buttons + Bank-0 control wheel!)

# ---- v12.2 New Verified Firmware Anchors (ALL derived via g95_addr!) ----
# 1. 9 unlocked FHD QIDs `w7` (+0x1C in .data 0x05EC88EC): 2 (LPCM) <-> 1 (AAC)
#    (`0x0025` FHD 24p 24M already has w7=1 AAC in stock ROM!)
NAT_QID_W7_VAS = (
    0x05EC9448,  # 0x0063: MP4 FHD 60p/50p  50M IPB   (w6=1, stock w7=2)
    0x05EC9178,  # 0x0050: MP4 FHD 60p/50p 100M IPB   (w6=1, stock w7=2)
    0x05EC9420,  # 0x0062: MP4 FHD 60p/50p 200M ALL-I (w6=0, stock w7=2)
    0x05EC9498,  # 0x0065: MP4 FHD 30p/25p  50M IPB   (w6=1, stock w7=2)
    0x05EC91F0,  # 0x0053: MP4 FHD 30p/25p 100M IPB   (w6=1, stock w7=2)
    0x05EC9470,  # 0x0064: MP4 FHD 30p/25p 200M ALL-I (w6=0, stock w7=2)
    0x05EC94E8,  # 0x0069: MP4 FHD 24p      50M IPB   (w6=1, stock w7=2)
    0x05EC9268,  # 0x0056: MP4 FHD 24p     100M IPB   (w6=1, stock w7=2)
    0x05EC94C0,  # 0x0068: MP4 FHD 24p     200M ALL-I (w6=0, stock w7=2)
)

# 2. 4K 30p & 4K 25p Table[21]/Table[1] LVM rows -> factory ROM Mode-4 LVM[31] (29.97p) & LVM[32] (25.00p)!
TBL21_4K30_LVM_VA = A.program_link_to_runtime(0x04844F10)         # 0x846C4F10: 35 (Mode 11) <-> 31 (Mode 4 29.97p)
TBL1_4K30_LVM_VA  = A.program_link_to_runtime(0x04845064)         # 0x846C5064: 35 (Mode 11) <-> 31 (Mode 4 29.97p)
TBL21_4K25_LVM_VA = A.program_link_to_runtime(0x04844F88)         # 0x846C4F88: 36 (Mode 11) <-> 32 (Mode 4 25.00p)
TBL1_4K25_LVM_VA  = A.program_link_to_runtime(0x04845190)         # 0x846C5190: 36 (Mode 11) <-> 32 (Mode 4 25.00p)

# ---- v12.2 SSOT Section Layout (VID_APPLY_MAX expanded 0x0B80 -> 0x0E80 for 4K 30/25p + 9x w7 AAC!) ----
_cur = 0x0020


def _alloc(sz: int) -> tuple[int, int]:
    global _cur
    off = _cur
    _cur += sz
    return off, sz


INST_OFF, INST_MAX             = _alloc(0x0500)                   # 1,280 B
FS_WRITE_OFF, FS_WRITE_MAX     = _alloc(0x0060)                   # 96 B
CFG_READ_OFF, CFG_READ_MAX     = _alloc(0x0070)                   # 112 B
SYNC_OFF, SYNC_MAX             = _alloc(0x01C0)                   # 448 B
HELPER_OFF, HELPER_MAX         = _alloc(0x0020)                   # 32 B
PATHS_OFF, PATHS_MAX           = _alloc(0x0040)                   # 64 B
TRAMP_OFF, TRAMP_MAX           = _alloc(0x0028)                   # 40 B
SWAP_OFF, SWAP_MAX             = _alloc(0x04E0)                   # 1,248 B
TEXT_OFF, TEXT_MAX             = _alloc(0x0090)                   # 144 B
TOGGLE_OFF, TOGGLE_MAX         = _alloc(0x0070)                   # 112 B
FMT_U32_OFF, FMT_U32_MAX       = _alloc(0x0060)                   # 96 B
DRAW_OFF, DRAW_MAX             = _alloc(0x2100)                   # 8,448 B
BG_TASK_OFF, BG_TASK_MAX       = _alloc(0x0180)                   # 384 B
REDRAW_OFF, REDRAW_MAX         = _alloc(0x00D0)                   # 208 B
ERASE_OFF, ERASE_MAX           = _alloc(0x00E0)                   # 224 B
VID_APPLY_OFF, VID_APPLY_MAX   = _alloc(0x0E80)                   # 3,712 B (+4K 30/25p + 9x w7 AAC + skip 0x8075/76!)
TOUCH_HOOK_OFF, TOUCH_HOOK_MAX = _alloc(0x0030)                   # 48 B
SSCAN_HOOK_OFF, SSCAN_HOOK_MAX = _alloc(0x00B0)                   # 176 B
FW4K_HOOK_OFF, FW4K_HOOK_MAX   = _alloc(0x00E0)                   # 224 B (4K 30/25/24p Rec + ALL 4K Standby LV!)
NAT_VIS_OFF, NAT_VIS_MAX       = _alloc(0x0080)                   # 128 B
IDGEN_OFF, IDGEN_MAX           = _alloc(0x0070)                   # 112 B
AE_NIGHT_OFF, AE_NIGHT_MAX     = _alloc(0x01B0)                   # 432 B
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = _alloc(0x0018)                   # 24 B
STILL_TRAMP_OFF, STILL_TRAMP_MAX = _alloc(0x0018)                 # 24 B
LUT_STUB_OFF, LUT_STUB_MAX     = _alloc(0x0460)                   # 1,120 B
KEY_STUB_OFF, KEY_STUB_MAX     = _alloc(0x0F80)                   # 3,968 B
VIS_HOOK_OFF, VIS_HOOK_MAX     = _alloc(0x0050)                   # 80 B
VIS_REAP_OFF, VIS_REAP_MAX     = _alloc(0x0040)                   # 64 B
LUT_READ_OFF, LUT_READ_MAX     = _alloc(0x0160)                   # 352 B
WIDTH_OFF, WIDTH_MAX           = _alloc(0x0100)                   # 256 B
DATA_OFF, DATA_MAX             = _alloc(0x2200)                   # 8,704 B
FONT_READ_OFF, FONT_READ_MAX   = _alloc(0x0600)                   # 1,536 B
FONT_CODE_MAX = 0x0540
FONT_OFF = FONT_READ_OFF
FONT_MAX = 0x8F80
TABLE_BYTES, FILM_COUNT, SECTION_BYTES = R12.TABLE_BYTES, R12.FILM_COUNT, R12.SECTION_BYTES
FILMS_OFF = 0x20000 - FILM_COUNT * TABLE_BYTES - 0x30
assert _cur <= FILMS_OFF, f"Code+Data overflows FILMS_OFF: {_cur:#x} > {FILMS_OFF:#x}"
RESERVE_OFF = _cur
RESERVE_MAX = FILMS_OFF - RESERVE_OFF
PLUGIN_SIZE = FILMS_OFF + FILM_COUNT * TABLE_BYTES

INST_VA        = PLUGIN_LOAD + INST_OFF
FS_WRITE_VA    = PLUGIN_LOAD + FS_WRITE_OFF
CFG_READ_VA    = PLUGIN_LOAD + CFG_READ_OFF
SYNC_VA        = PLUGIN_LOAD + SYNC_OFF
HELPER_VA      = PLUGIN_LOAD + HELPER_OFF
PATHS_VA       = PLUGIN_LOAD + PATHS_OFF
PATH_LOG_VA    = PATHS_VA
PATH_CFG_VA    = PATHS_VA + 0x18
PATH_LUTS_VA   = PATHS_VA + 0x30
TRAMP_VA       = PLUGIN_LOAD + TRAMP_OFF
SWAP_VA        = PLUGIN_LOAD + SWAP_OFF
TEXT_VA        = PLUGIN_LOAD + TEXT_OFF
TOGGLE_VA      = PLUGIN_LOAD + TOGGLE_OFF
FMT_U32_VA     = PLUGIN_LOAD + FMT_U32_OFF
DRAW_VA        = PLUGIN_LOAD + DRAW_OFF
BG_TASK_VA     = PLUGIN_LOAD + BG_TASK_OFF
REDRAW_VA      = PLUGIN_LOAD + REDRAW_OFF
ERASE_VA       = PLUGIN_LOAD + ERASE_OFF
VID_APPLY_VA   = PLUGIN_LOAD + VID_APPLY_OFF
TOUCH_HOOK_VA  = PLUGIN_LOAD + TOUCH_HOOK_OFF
SSCAN_HOOK_VA  = PLUGIN_LOAD + SSCAN_HOOK_OFF
FW4K_HOOK_VA   = PLUGIN_LOAD + FW4K_HOOK_OFF
NAT_VIS_HOOK_VA = PLUGIN_LOAD + NAT_VIS_OFF
IDGEN_VA       = PLUGIN_LOAD + IDGEN_OFF
AE_NIGHT_VA    = PLUGIN_LOAD + AE_NIGHT_OFF
LIVE_TRAMP_VA  = PLUGIN_LOAD + LIVE_TRAMP_OFF
STILL_TRAMP_VA = PLUGIN_LOAD + STILL_TRAMP_OFF
LUT_STUB_VA    = PLUGIN_LOAD + LUT_STUB_OFF
KEY_STUB_VA    = PLUGIN_LOAD + KEY_STUB_OFF
VIS_HOOK_VA    = PLUGIN_LOAD + VIS_HOOK_OFF
VIS_REAP_VA    = PLUGIN_LOAD + VIS_REAP_OFF
LUT_READ_VA    = PLUGIN_LOAD + LUT_READ_OFF
WIDTH_VA       = PLUGIN_LOAD + WIDTH_OFF
DATA_VA        = PLUGIN_LOAD + DATA_OFF
FONT_READ_VA   = PLUGIN_LOAD + FONT_READ_OFF
UNHOOK_OFF_IN_BLOCK = 0x0400
UNHOOK_MAX     = FONT_CODE_MAX - UNHOOK_OFF_IN_BLOCK
FONT_UNHOOK_VA = FONT_READ_VA + UNHOOK_OFF_IN_BLOCK
PATH_FONT_VA   = FONT_READ_VA + 0x0540
PATH_FONTLOG_VA = FONT_READ_VA + 0x0550
FILMS_VA       = PLUGIN_LOAD + FILMS_OFF

# ---- v12.2 Strings (100% existing glyphs -> stays <= 254 glyphs & all cards <= 240 px!) ----
V122_STRINGS: dict[str, str] = {
    **V121.V121_STRINGS,
    "about_v": "NOVA V12.2",
    "ht4_0":   "NOVA V12.2",
    "v2":      "4K 画幅",
    "hh2_1":   "4K 画幅/无切幅",
    "hv0_1":   "加FHD 24-60p AAC",
    "vm5h0_0": "原厂 4K 16:9",
    "vm5h1_0": "4K 30/25/24p 1.12X",
    "vm5h1_1": "4608X2592 大画幅",
    "vm5h1_2": "待机与录制1:1同步",
}
# Re-bind V120_STRINGS alias in our module namespace so build_v120_strings_and_font picks up V122_STRINGS!
V120_STRINGS = V122_STRINGS
V121_STRINGS = V122_STRINGS


def _exec_with_v122(fn):
    """Re-execute a V120/V121 builder function bound to v12.2's freshly allocated section VAs & strings."""
    ns = dict(vars(V120))
    ns.update(globals())
    exec(inspect.getsource(fn), ns)
    return ns[fn.__name__]


def build_fw4k_hook_v122() -> bytes:
    """8th Hook at FW4K_SITE (0x041B51EA: movw r2,#0x1020; movw r1,#0x0912): widens 4128x2322 -> 4608x2592 (1.12X) for:
      - Recording / CV-LV: `[orig_r0+0x24] in {31 (4K 30p), 32 (4K 25p), 33 (4K 24p)}`
      - Standby Live View: `[orig_r0+0x24] == 0` AND `[CAP_REC_VA+0x156] == 5` (ALL 4K MP4: 30p/25p/24p!)
    Preserves r0/r4-r11/lr and exact APSR (`cmp r5, #6`) for 0x041B51F2."""
    src = [
        "movw r2, #0x1020",                                       # exact stock 4128 px
        "movw r1, #0x0912",                                       # exact stock 2322 px
        "ldr r12, [sp, #0x2c]",                                   # orig r0 saved by 0x041B5002 prologue
        "cmp r12, #0", "beq fw_ret",
        "ldr.w r12, [r12, #0x24]",                                # exact LVM ID
        *S.mm("r3", STATE_VA),
        "push {r0, r1}",
        "ldr r0, [r3, #%d]" % V2.S_MAGIC,
        *S.mm("r1", STATE_MAGIC),
        "cmp r0, r1",
        "pop {r0, r1}",
        "bne fw_ret",
        "strb r12, [r3, #%d]" % S_FW4K_LAST_LVM,                  # telemetry
        "ldrb r3, [r3, #%d]" % S_VID_MODE_B,
        "cmp r3, #0", "bne fw_ret",                               # mutually exclusive with 3:2 / 4:3 / C4K
        *S.mm("r3", STATE_VA),
        "ldrb r3, [r3, #%d]" % S_FW4K_B,
        "cmp r3, #1", "bne fw_ret",                               # ONLY 1.12X (4608x2592)!
        # Match ALL 3 Mode-4 4K frame rates: 31 (30p), 32 (25p), 33 (24p)!
        "cmp r12, #31", "beq fw_go",
        "cmp r12, #32", "beq fw_go",
        "cmp r12, #33", "beq fw_go",
        # Match Standby 60p LV for ALL 4K MP4 (CAP_REC_VA+0x156 == 5; FHD=4, photo untouched!)
        "cmp r12, #0", "bne fw_ret",
        "push {r0}",
        *S.mm("r3", CAP_REC_VA),
        "ldrb.w r0, [r3, #0x156]", "cmp r0, #5", "bne fw_pop_ret",
        "pop {r0}",
        "fw_go:",
        "push {r0}",
        *S.mm("r3", STATE_VA),
        "ldrb r0, [r3, #%d]" % S_FW4K_HITS_B,
        "cmp r0, #255", "bhs fw_nocnt",
        "adds r0, #1",
        "strb r0, [r3, #%d]" % S_FW4K_HITS_B,
        "fw_nocnt:",
        "pop {r0}",
        "movw r2, #0x1200",                                       # 4608 px (exact Venus 9 clean limit)
        "movw r1, #0x0a20",                                       # 2592 px (16:9, 286.4 Mpx/s)
        "b fw_ret",
        "fw_pop_ret:",
        "pop {r0}",
        "fw_ret:",
        "cmp r5, #6",                                             # exact APSR restore for 0x041B51F2: beq
        "bx lr",
    ]
    return S.assemble(src, FW4K_HOOK_VA, "fw4k_hook_v122")


def build_vid_apply_v122() -> bytes:
    """v12.2 9-Stage Fail-Closed Video Apply:
      - Stage 8 upgraded: widens ALL 4K frame rates (`4K 30p`: 35<->31, `4K 25p`: 36<->32, `4K 24p`: 37<->33)
        with fail-closed anchor checks on all 6 table slots & reverse-order atomic restore!
      - Stage 9 upgraded:
        * Skips phantom `state=5` entries `0x8075` & `0x8076` when building `NAT_MENU_VA` -> ZERO empty Page 4!
        * Flips all 9 unlocked FHD QIDs `w7` (`+0x1C` in `.data` 0x05EC88EC) `2 (LPCM) <-> 1 (AAC)` with
          fail-closed anchor checks & atomic restore!
        * ALL loops across `DCACHE_CLEAN` (`blx r6`) strictly use callee-saved `r8` (0 caller-saved leaks!).
    """
    src_text = inspect.getsource(V110.build_vid_apply_v110)

    # 0. Upgrade push/pop to save callee-saved r8 (used across all Stage-9 DCACHE_CLEAN loops)
    assert src_text.count('"push {r3-r7, lr}",') == 1
    assert src_text.count('"pop {r3-r7, pc}",') == 1
    src_text = src_text.replace('"push {r3-r7, lr}",', '"push {r3-r8, lr}",', 1)

    # 1. Insert FHD30B row right after FHD30 in Stage 7 (identical to v12.0/v12.1)
    old_s7 = '*_emit_fhd_row("fhd30", FHD30_ROW_VA, FHD30_TAG_U32, FHD30_PROFILES, "fhd24_stage"),'
    new_s7 = (
        '*_emit_fhd_row("fhd30",  FHD30_ROW_VA,  FHD30_TAG_U32, FHD30_PROFILES,  "fhd30b_stage"),\n'
        '        "fhd30b_stage:",\n'
        '        *_emit_fhd_row("fhd30b", FHD30B_ROW_VA, FHD30B_TAG_U32, FHD30B_PROFILES, "fhd24_stage"),'
    )
    assert old_s7 in src_text
    src_text = src_text.replace(old_s7, new_s7, 1)

    # 2. Replace entire Stage 8 (`fw4k_stage:` .. `vid_done:`) with upgraded Stage 8 (4K 30/25/24p) + Stage 9 (AAC + no Page 4)!
    s8_start = '        # ---- 8. Mode-4 4K Uncropped Readout (atomic LVM 33 + dead Row 6 + 11-off NEWSUB!) ----'
    s8_end = '        "rate11_tbl:",\n        ".hword " + ", ".join(hex(x) for x in RATE11_OFFS),'
    i0 = src_text.index(s8_start)
    i1 = src_text.index(s8_end) + len(s8_end)

    stage8_and_9 = '''        # ---- 8. Mode-4 4K 1.12X Wide Readout: 4K 30p (35<->31) + 4K 25p (36<->32) + 4K 24p (37<->33) ----
        "fw4k_stage:",
        # Fail-closed anchor checks on ALL 6 4K table slots BEFORE any write!
        *S.mm("r4", TBL1_ROW1_LVM_VA), "ldr r0, [r4]",
        "cmp r0, #37", "beq fw_a1", "cmp r0, #33", "bne nat_stage",
        "fw_a1:",
        *S.mm("r1", TBL21_ROW1_LVM_VA), "ldr r1, [r1]",
        "cmp r1, #37", "beq fw_a2", "cmp r1, #33", "bne nat_stage",
        "fw_a2:",
        *S.mm("r1", TBL1_4K30_LVM_VA), "ldr r1, [r1]",
        "cmp r1, #35", "beq fw_a3", "cmp r1, #31", "bne nat_stage",
        "fw_a3:",
        *S.mm("r1", TBL21_4K30_LVM_VA), "ldr r1, [r1]",
        "cmp r1, #35", "beq fw_a4", "cmp r1, #31", "bne nat_stage",
        "fw_a4:",
        *S.mm("r1", TBL1_4K25_LVM_VA), "ldr r1, [r1]",
        "cmp r1, #36", "beq fw_a5", "cmp r1, #32", "bne nat_stage",
        "fw_a5:",
        *S.mm("r1", TBL21_4K25_LVM_VA), "ldr r1, [r1]",
        "cmp r1, #36", "beq fw_tbl_ok", "cmp r1, #32", "bne nat_stage",
        "fw_tbl_ok:",
        # Want Mode-4 1.12X ONLY when S_VID_MODE_B == 0 AND S_FW4K_B != 0
        "ldrb r2, [r5, #%d]" % S_VID_MODE_B,
        "cmp r2, #0", "bne fw_want_off",
        "ldrb r3, [r5, #%d]" % S_FW4K_B,
        "cmp r3, #0", "bne fw_want_on",

        "fw_want_off:",
        # Zero-write skip ONLY if ALL 3 frame rates (24p=37, 30p=35, 25p=36) are already stock!
        "cmp r0, #37", "bne fw_do_off",
        *S.mm("r1", TBL1_4K30_LVM_VA), "ldr r1, [r1]", "cmp r1, #35", "bne fw_do_off",
        *S.mm("r1", TBL1_4K25_LVM_VA), "ldr r1, [r1]", "cmp r1, #36", "beq nat_stage",
        "fw_do_off:",
        # Reverse-order atomic restore: ALL 6 table rows FIRST -> Timing Row 6 -> LVM[33]
        "movs r1, #37",
        *S.mm("r2", TBL1_ROW1_LVM_VA),  "str r1, [r2]",
        *S.mm("r2", TBL21_ROW1_LVM_VA), "str r1, [r2]",
        "movs r1, #35",
        *S.mm("r2", TBL1_4K30_LVM_VA),  "str r1, [r2]",
        *S.mm("r2", TBL21_4K30_LVM_VA), "str r1, [r2]",
        "movs r1, #36",
        *S.mm("r2", TBL1_4K25_LVM_VA),  "str r1, [r2]",
        *S.mm("r2", TBL21_4K25_LVM_VA), "str r1, [r2]",
        *S.mm("r0", TBL1_ROW1_LVM_VA  & ~0x3F), "movs r1, #0x40", "blx r6",
        *S.mm("r0", TBL21_ROW1_LVM_VA & ~0x3F), "movs r1, #0x40", "blx r6",
        *S.mm("r0", TBL1_4K30_LVM_VA  & ~0x3F), "movs r1, #0x40", "blx r6",
        *S.mm("r0", TBL21_4K30_LVM_VA & ~0x3F), "movs r1, #0x40", "blx r6",
        *S.mm("r0", TBL1_4K25_LVM_VA  & ~0x3F), "movs r1, #0x40", "blx r6",
        *S.mm("r0", TBL21_4K25_LVM_VA & ~0x3F), "movs r1, #0x40", "blx r6",
        # Restore Timing Row 6 -> {9, 3996, REC_9_3996_CM}
        *S.mm("r4", TIMING_ROW6_VA),
        "movs r1, #9", "str r1, [r4, #0]",
        *S.mm("r1", 3996), "str r1, [r4, #4]",
        *S.mm("r1", REC_9_3996_CM), "str r1, [r4, #8]",
        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",
        # Restore empty LVM slot 33 -> 0xFFFF across all 5 tables
        *S.mm("r1", 0xFFFF),
        *S.mm("r2", LVM33_MODE_VA),   "str r1, [r2]",
        *S.mm("r2", LVM33_FPS_VA),    "strh r1, [r2]",
        *S.mm("r2", LVM33_FPS100_VA), "strh r1, [r2]",
        *S.mm("r2", LVM33_AUX_VA),    "str r1, [r2]",
        *S.mm("r2", LVM33_DRV_VA),    "str r1, [r2]",
        "b fw_fl_lvm",

        "fw_want_on:",
        # Zero-write skip ONLY if ALL 3 frame rates (24p=33, 30p=31, 25p=32) are already active!
        "cmp r0, #33", "bne fw_do_on",
        *S.mm("r1", TBL1_4K30_LVM_VA), "ldr r1, [r1]", "cmp r1, #31", "bne fw_do_on",
        *S.mm("r1", TBL1_4K25_LVM_VA), "ldr r1, [r1]", "cmp r1, #32", "beq nat_stage",
        "fw_do_on:",
        # Fail-closed check: LVM33_MODE must be 0xFFFF (or 4) and Timing Row 6 must be 9 (or 4)
        *S.mm("r2", LVM33_MODE_VA), "ldr r0, [r2]",
        *S.mm("r1", 0xFFFF), "cmp r0, r1", "beq fw_m33_ok",
        "cmp r0, #4", "bne nat_stage",
        "fw_m33_ok:",
        *S.mm("r2", TIMING_ROW6_VA), "ldr r0, [r2]",
        "cmp r0, #9", "beq fw_r6_ok",
        "cmp r0, #4", "bne nat_stage",
        "fw_r6_ok:",
        # Step A: Build NEWREC (0x3C B = 15 words) from REC_4_2997
        *S.mm("r0", REC_4_2997_VA), *S.mm("r1", NEWREC_VA), "movs r2, #15",
        "cp_nr:", "ldr r3, [r0], #4", "str r3, [r1], #4", "subs r2, #1", "bne cp_nr",
        *S.mm("r1", NEWREC_VA),
        *S.mm("r2", 826), "strh r2, [r1, #8]",
        *S.mm("r2", 861), "strh r2, [r1, #10]",
        *S.mm("r2", 4090), "strh r2, [r1, #12]",
        *S.mm("r2", NEWSUB_CM), "str r2, [r1, #0x1c]",
        # Step B: Build NEWSUB (0x154 B = 85 words) from SUB_4_2997 + ONLY 11 RATE11_OFFS
        *S.mm("r0", SUB_4_2997_VA), *S.mm("r1", NEWSUB_VA), "movs r2, #85",
        "cp_ns:", "ldr r3, [r0], #4", "str r3, [r1], #4", "subs r2, #1", "bne cp_ns",
        *S.mm("r0", SUB_B_2398_VA), *S.mm("r1", NEWSUB_VA),
        "adr.w r7, rate11_tbl", "movs r2, #11",
        "cp_rt:",
        "ldrh r3, [r7], #2",
        "ldrh r12, [r0, r3]",
        "strh r12, [r1, r3]",
        "subs r2, #1", "bne cp_rt",
        *S.mm("r0", NEWREC_VA), *S.mm("r1", 0x1C0), "blx r6",
        # Step C: Populate empty LVM slot 33 across all 5 tables (for 4K 24p; 30p/25p use factory LVM 31/32!)
        *S.mm("r2", LVM33_MODE_VA),   "movs r1, #4", "str r1, [r2]",
        *S.mm("r2", LVM33_FPS_VA),    "movs r1, #24", "strh r1, [r2]",
        *S.mm("r2", LVM33_FPS100_VA), *S.mm("r1", 2398), "strh r1, [r2]",
        *S.mm("r2", LVM33_AUX_VA),    "movs r1, #3", "str r1, [r2]",
        *S.mm("r2", LVM33_DRV_VA),    *S.mm("r1", 0x40000024), "str r1, [r2]",
        # Step D: Write dead Timing Row 6 -> {4, 2398, NEWREC_CM}
        *S.mm("r2", TIMING_ROW6_VA),
        "movs r1, #4", "str r1, [r2, #0]",
        *S.mm("r1", 2398), "str r1, [r2, #4]",
        *S.mm("r1", NEWREC_CM), "str r1, [r2, #8]",
        *S.mm("r0", TIMING_ROW6_VA & ~0x3F), "movs r1, #0x40", "blx r6",
        # Clean all 5 LVM[33] lines BEFORE flipping ANY 4K table slot!
        *S.mm("r0", LVM33_MODE_VA & ~0x3F),   "movs r1, #0x40", "blx r6",
        *S.mm("r0", LVM33_FPS_VA & ~0x3F),    "movs r1, #0x40", "blx r6",
        *S.mm("r0", LVM33_FPS100_VA & ~0x3F), "movs r1, #0x40", "blx r6",
        *S.mm("r0", LVM33_AUX_VA & ~0x3F),    "movs r1, #0x40", "blx r6",
        *S.mm("r0", LVM33_DRV_VA & ~0x3F),    "movs r1, #0x40", "blx r6",
        # Step E (LAST): Flip ALL 6 4K table slots (24p: 37->33, 30p: 35->31, 25p: 36->32) + clean D-cache!
        "movs r1, #33",
        *S.mm("r2", TBL1_ROW1_LVM_VA),  "str r1, [r2]",
        *S.mm("r2", TBL21_ROW1_LVM_VA), "str r1, [r2]",
        "movs r1, #31",
        *S.mm("r2", TBL1_4K30_LVM_VA),  "str r1, [r2]",
        *S.mm("r2", TBL21_4K30_LVM_VA), "str r1, [r2]",
        "movs r1, #32",
        *S.mm("r2", TBL1_4K25_LVM_VA),  "str r1, [r2]",
        *S.mm("r2", TBL21_4K25_LVM_VA), "str r1, [r2]",
        *S.mm("r0", TBL1_ROW1_LVM_VA  & ~0x3F), "movs r1, #0x40", "blx r6",
        *S.mm("r0", TBL21_ROW1_LVM_VA & ~0x3F), "movs r1, #0x40", "blx r6",
        *S.mm("r0", TBL1_4K30_LVM_VA  & ~0x3F), "movs r1, #0x40", "blx r6",
        *S.mm("r0", TBL21_4K30_LVM_VA & ~0x3F), "movs r1, #0x40", "blx r6",
        *S.mm("r0", TBL1_4K25_LVM_VA  & ~0x3F), "movs r1, #0x40", "blx r6",
        *S.mm("r0", TBL21_4K25_LVM_VA & ~0x3F), "movs r1, #0x40", "blx r6",
        "b nat_stage",

        "fw_fl_lvm:",
        *S.mm("r0", LVM33_MODE_VA & ~0x3F),   "movs r1, #0x40", "blx r6",
        *S.mm("r0", LVM33_FPS_VA & ~0x3F),    "movs r1, #0x40", "blx r6",
        *S.mm("r0", LVM33_FPS100_VA & ~0x3F), "movs r1, #0x40", "blx r6",
        *S.mm("r0", LVM33_AUX_VA & ~0x3F),    "movs r1, #0x40", "blx r6",
        *S.mm("r0", LVM33_DRV_VA & ~0x3F),    "movs r1, #0x40", "blx r6",

        # ---- 9. Luminol-Style Native Rec Quality Menu Unlock (v12.2: +AAC w7 +Skip 0x8075/0x8076!) ----
        "nat_stage:",
        # Fail-closed anchor checks: QV_CMP + 2 WL literals + 13 menu refs + 9 enc fmt + 9 QID w7!
        *S.mm("r4", NAT_QV_CMP_VA), "ldr r0, [r4]",
        *S.mm("r1", NAT_QV_CMP_ORIG), "cmp r0, r1", "beq nat_a1",
        *S.mm("r2", NAT_QV_CMP_PATCH), "cmp r0, r2", "bne nat_abort",
        "nat_a1:",
        *S.mm("r4", NAT_WL_NTSC_LIT_VA), "ldr r0, [r4]",
        *S.mm("r1", NAT_WL_NTSC_ORIG_CM), "cmp r0, r1", "beq nat_a2",
        *S.mm("r2", NAT_WL_NTSC_CM), "cmp r0, r2", "bne nat_abort",
        "nat_a2:",
        *S.mm("r4", NAT_WL_PAL_LIT_VA), "ldr r0, [r4]",
        *S.mm("r1", NAT_WL_PAL_ORIG_CM), "cmp r0, r1", "beq nat_a3",
        *S.mm("r2", NAT_WL_PAL_CM), "cmp r0, r2", "bne nat_abort",
        "nat_a3:",
        "adr.w r7, nat_refs_tbl", "mov.w r8, #%d" % len(NAT_MENU_ALL_REFS),
        *S.mm("r1", NAT_MENU_ORIG_VA), *S.mm("r2", NAT_MENU_CM),
        "nat_al:",
        "ldr r4, [r7], #4", "ldr r0, [r4]",
        "cmp r0, r1", "beq nat_an",
        "cmp r0, r2", "bne nat_abort",
        "nat_an:", "subs.w r8, r8, #1", "bne nat_al",
        # Check 9 encoder fmt anchors (3 or 1)
        "adr.w r7, nat_enc_tbl", "mov.w r8, #%d" % len(NAT_ENC_FMT_VAS),
        "nat_el:",
        "ldr r4, [r7], #4", "ldr r0, [r4]",
        "cmp r0, #3", "beq nat_en",
        "cmp r0, #1", "bne nat_abort",
        "nat_en:", "subs.w r8, r8, #1", "bne nat_el",
        # Check 9 QID w7 audio codec anchors (2=LPCM or 1=AAC)
        "adr.w r7, nat_w7_tbl", "mov.w r8, #%d" % len(NAT_QID_W7_VAS),
        "nat_w7l:",
        "ldr r4, [r7], #4", "ldr r0, [r4]",
        "cmp r0, #2", "beq nat_w7n",
        "cmp r0, #1", "bne nat_abort",
        "nat_w7n:", "subs.w r8, r8, #1", "bne nat_w7l",

        # Branch on S_NAT_MENU_B
        "ldrb r3, [r5, #%d]" % S_NAT_MENU_B,
        "cmp r3, #0", "bne nat_want_on",

        # ---- Restore stock (zero-write skip if QV_CMP already stock AND S_NAT_APPLIED_B == 0) ----
        *S.mm("r4", NAT_QV_CMP_VA), "ldr r0, [r4]",
        *S.mm("r1", NAT_QV_CMP_ORIG), "cmp r0, r1", "bne nat_do_off",
        "ldrb r0, [r5, #%d]" % S_NAT_APPLIED_B, "cmp r0, #0", "beq vid_done",
        "nat_do_off:",
        # 1. Restore all 13 menu ptrs -> NAT_MENU_ORIG_VA (0x05EB11B4)
        "adr.w r7, nat_refs_tbl", "mov.w r8, #%d" % len(NAT_MENU_ALL_REFS),
        "nat_r0:", "ldr r4, [r7], #4", *S.mm("r1", NAT_MENU_ORIG_VA), "str r1, [r4]",
        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",
        "subs.w r8, r8, #1", "bne nat_r0",
        # 2. Restore NTSC/PAL WL literals + QV_CMP
        *S.mm("r4", NAT_WL_NTSC_LIT_VA), *S.mm("r1", NAT_WL_NTSC_ORIG_CM), "str r1, [r4]",
        *S.mm("r1", NAT_WL_PAL_ORIG_CM), "str r1, [r4, #4]",
        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",
        *S.mm("r4", NAT_QV_CMP_VA), *S.mm("r1", NAT_QV_CMP_ORIG), "str r1, [r4]",
        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",
        # 3. Restore 9 encoder rows fmt -> 3
        "adr.w r7, nat_enc_tbl", "mov.w r8, #%d" % len(NAT_ENC_FMT_VAS),
        "nat_re:", "ldr r4, [r7], #4", "movs r1, #3", "str r1, [r4]",
        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",
        "subs.w r8, r8, #1", "bne nat_re",
        # 4. Restore 9 QID w7 audio codec words -> 2 (stock LPCM)
        "adr.w r7, nat_w7_tbl", "mov.w r8, #%d" % len(NAT_QID_W7_VAS),
        "nat_rw7:", "ldr r4, [r7], #4", "movs r1, #2", "str r1, [r4]",
        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",
        "subs.w r8, r8, #1", "bne nat_rw7",
        *S.mm("r12", HELPER_VA), "blx r12",
        "movs r0, #0", "strb r0, [r5, #%d]" % S_NAT_APPLIED_B,
        "b vid_done",

        # ---- Enable Native Rec Quality Menu Unlock ----
        "nat_want_on:",
        "ldrb r0, [r5, #%d]" % S_NAT_APPLIED_B, "cmp r0, #1", "beq vid_done",
        # Step A: Copy stock menu table (0x05EB11B4 until 0xFFFF) into NAT_MENU_VA,
        #         SKIPPING phantom state=5 placeholders 0x8075 & 0x8076 (eliminates empty Page 4!)
        *S.mm("r0", NAT_MENU_ORIG_VA), *S.mm("r1", NAT_MENU_VA), "movw r2, #0xffff",
        "nat_cm:", "ldrh r3, [r0]", "cmp r3, r2", "beq nat_cm_ap",
        "movw r4, #0x8075", "cmp r3, r4", "beq nat_cm_sk",
        "movw r4, #0x8076", "cmp r3, r4", "beq nat_cm_sk",
        "ldr r3, [r0], #4", "str r3, [r1], #4",
        "ldr r3, [r0], #4", "str r3, [r1], #4",
        "b nat_cm",
        "nat_cm_sk:", "adds r0, #8", "b nat_cm",
        "nat_cm_ap:",
        "adr.w r7, nat_qids_tbl", "movs r3, #%d" % len(NAT_UNLOCK_QIDS),
        "movw r2, #0x0101", "movs r4, #0",
        "nat_am:",
        "ldrh r0, [r7], #2",
        "strh r0, [r1]", "strh r2, [r1, #2]", "str r4, [r1, #4]", "adds r1, #8",
        "orr r0, r0, #0x8000",
        "strh r0, [r1]", "strh r2, [r1, #2]", "str r4, [r1, #4]", "adds r1, #8",
        "subs r3, #1", "bne nat_am",
        "movw r2, #0xffff", "strh r2, [r1]", "strh r4, [r1, #2]", "str r4, [r1, #4]",

        # Step B: Copy stock NTSC whitelist -> NAT_WL_NTSC_VA + append 20 u16s
        *S.mm("r0", NAT_WL_NTSC_ORIG_RT), *S.mm("r1", NAT_WL_NTSC_VA), "movw r2, #0xffff",
        "nat_wn:", "ldrh r3, [r0], #2", "cmp r3, r2", "beq nat_wn_ap",
        "strh r3, [r1], #2", "b nat_wn",
        "nat_wn_ap:",
        "adr.w r7, nat_qids_tbl", "movs r3, #%d" % len(NAT_UNLOCK_QIDS),
        "nat_anl:", "ldrh r0, [r7], #2", "strh r0, [r1], #2",
        "orr r0, r0, #0x8000", "strh r0, [r1], #2", "subs r3, #1", "bne nat_anl",
        "strh r2, [r1]",

        # Step C: Copy stock PAL whitelist -> NAT_WL_PAL_VA + append 20 u16s
        *S.mm("r0", NAT_WL_PAL_ORIG_RT), *S.mm("r1", NAT_WL_PAL_VA), "movw r2, #0xffff",
        "nat_wp:", "ldrh r3, [r0], #2", "cmp r3, r2", "beq nat_wp_ap",
        "strh r3, [r1], #2", "b nat_wp",
        "nat_wp_ap:",
        "adr.w r7, nat_qids_tbl", "movs r3, #%d" % len(NAT_UNLOCK_QIDS),
        "nat_apl:", "ldrh r0, [r7], #2", "strh r0, [r1], #2",
        "orr r0, r0, #0x8000", "strh r0, [r1], #2", "subs r3, #1", "bne nat_apl",
        "strh r2, [r1]",

        # Clean D-cache for all 3 new RAM tables BEFORE publishing any pointer!
        *S.mm("r0", NAT_MENU_VA), *S.mm("r1", 0x500), "blx r6",

        # Step D: Flip 9 encoder rows fmt 3 -> 1 AND 9 QID w7 words 2 -> 1 (standard MP4+AAC!)
        "adr.w r7, nat_enc_tbl", "mov.w r8, #%d" % len(NAT_ENC_FMT_VAS),
        "nat_we:", "ldr r4, [r7], #4", "movs r1, #1", "str r1, [r4]",
        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",
        "subs.w r8, r8, #1", "bne nat_we",

        "adr.w r7, nat_w7_tbl", "mov.w r8, #%d" % len(NAT_QID_W7_VAS),
        "nat_ww7:", "ldr r4, [r7], #4", "movs r1, #1", "str r1, [r4]",
        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",
        "subs.w r8, r8, #1", "bne nat_ww7",

        # Step E: Patch QV_CMP -> NOP, NTSC/PAL WL literals -> NAT_WL_*_CM, all 13 menu ptrs -> NAT_MENU_CM
        *S.mm("r4", NAT_QV_CMP_VA), *S.mm("r1", NAT_QV_CMP_PATCH), "str r1, [r4]",
        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",
        *S.mm("r4", NAT_WL_NTSC_LIT_VA), *S.mm("r1", NAT_WL_NTSC_CM), "str r1, [r4]",
        *S.mm("r1", NAT_WL_PAL_CM), "str r1, [r4, #4]",
        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",
        "adr.w r7, nat_refs_tbl", "mov.w r8, #%d" % len(NAT_MENU_ALL_REFS),
        "nat_w0:", "ldr r4, [r7], #4", *S.mm("r1", NAT_MENU_CM), "str r1, [r4]",
        "bic r0, r4, #0x3f", "movs r1, #0x40", "blx r6",
        "subs.w r8, r8, #1", "bne nat_w0",
        *S.mm("r12", HELPER_VA), "blx r12",
        "movs r0, #1", "strb r0, [r5, #%d]" % S_NAT_APPLIED_B,
        "b vid_done",

        "nat_abort:",
        "movs r0, #0", "strb r0, [r5, #%d]" % S_NAT_APPLIED_B,
        "vid_done:",
        "pop {r3-r8, pc}",
        ".balign 4",
        "rate11_tbl:",
        ".hword " + ", ".join(hex(x) for x in RATE11_OFFS),
        ".balign 4",
        "nat_qids_tbl:",
        ".hword " + ", ".join(hex(q) for q in NAT_UNLOCK_QIDS),
        ".balign 4",
        "nat_refs_tbl:",
        ".word " + ", ".join(hex(a) for a in NAT_MENU_ALL_REFS),
        "nat_enc_tbl:",
        ".word " + ", ".join(hex(a) for a in NAT_ENC_FMT_VAS),
        "nat_w7_tbl:",
        ".word " + ", ".join(hex(a) for a in NAT_QID_W7_VAS),'''

    src_text = src_text[:i0] + stage8_and_9 + src_text[i1:]

    ns = dict(vars(V120))
    ns.update(globals())
    ns["_emit_fhd_row"] = V110._emit_fhd_row
    exec(src_text, ns)
    return ns["build_vid_apply_v110"]()


def build_key_stub_v122(sym: dict[str, int]) -> bytes:
    """v12.2 Key Handler: identical to v12.1 (Bank-0 + Bank-1 dials, 0% leak), bound to v12.2 VAs!"""
    fn_k121 = _exec_with_v122(V121.build_key_stub_v121)
    return fn_k121(sym)


def _sync_vas() -> None:
    """Propagate v12.2 freshly allocated section VAs & constants into all inherited builder modules."""
    V111._sync_vas()
    for name in (
        "PLUGIN_LOAD", "PLUGIN_SIZE", "INST_VA", "FS_WRITE_VA", "CFG_READ_VA",
        "SYNC_VA", "HELPER_VA", "PATHS_VA", "PATH_LOG_VA", "PATH_CFG_VA", "PATH_LUTS_VA",
        "TRAMP_VA", "SWAP_VA", "TEXT_VA",
        "TOGGLE_VA", "FMT_U32_VA", "DRAW_VA", "BG_TASK_VA", "REDRAW_VA",
        "ERASE_VA", "VID_APPLY_VA", "TOUCH_HOOK_VA", "SSCAN_HOOK_VA",
        "FW4K_HOOK_VA", "NAT_VIS_HOOK_VA", "IDGEN_VA", "AE_NIGHT_VA",
        "LIVE_TRAMP_VA", "STILL_TRAMP_VA", "LUT_STUB_VA", "KEY_STUB_VA",
        "VIS_HOOK_VA", "VIS_REAP_VA", "LUT_READ_VA", "WIDTH_VA", "DATA_VA",
        "FONT_READ_VA", "FONT_UNHOOK_VA", "PATH_FONT_VA", "PATH_FONTLOG_VA",
        "FILMS_VA", "FONT_VA", "FONT_TAG_VA", "ID_LUT_VA", "WORK_LUT_VA", "STOCK_BUF_VA",
        "STATE_VA", "STATE_MAGIC", "STATE_BYTES", "CFG_MAGIC", "DATA_MAX", "FONT_MAX",
        "MUTE_MASK", "DIAL_B0_CW", "DIAL_B0_CCW", "HOLD_SCANS", "SW30_MASK",
        "BG_CTSK_VA", "BG_TASK_ID_VA", "BG_SAVES_VA", "BG_LAST_KEY_VA",
        "BG_CFG_GEN_VA", "BG_SAVED_GEN_VA", "BG_UI_REQ_GEN_VA", "BG_UI_SEEN_GEN_VA",
        "BG_SESSION_DIRTY_VA", "REC_STATE_VA", "CAM_MODE_VA",
        "S_OVL_REC_B", "S_VID_MODE_B",
        "S_FHD_MODE_B", "S_SSCAN_IDX_B", "S_PEEK_B", "S_LUT_TAB_B", "S_FW4K_B",
        "S_NAT_MENU_B", "S_SP_ID_B", "S_SP_SEL_B", "S_SP_SCR_B",
        "S_SP_RET_PG", "S_SP_RET_RW", "S_NAT_APPLIED_B", "S_DIAL_HITS_B",
        "FONT_BYTES", "FONT_NGLYPHS", "FONT_CRC32", "FONT_FILE_BYTES",
        "NAT_QID_W7_VAS", "TBL21_4K30_LVM_VA", "TBL1_4K30_LVM_VA",
        "TBL21_4K25_LVM_VA", "TBL1_4K25_LVM_VA",
    ):
        for mod in (
            V2, V3, V31, V34, V35, V40, V41, V42, V50, V60, V61, V70, V73, V80, V81, V82,
            V83, V84, V85, V86, V87, V88, V89, V90, V91, V92, V93, V94, V95, V96, V97, V98,
            V99, R12, V110, V111, V120, V121,
        ):
            if hasattr(mod, name):
                setattr(mod, name, globals()[name])


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    _sync_vas()
    assert PLUGIN_LOAD + PLUGIN_SIZE <= 0x847F0000, f"Plugin overflows 128 KiB: {PLUGIN_SIZE}"

    new_key   = struct.unpack("<I", S.assemble([f"bl #{KEY_STUB_VA:#x}"],     KEY_SITE,      "k"))[0]
    new_fb    = struct.unpack("<I", S.assemble([f"b.w #{TRAMP_VA:#x}"],       FUNNEL_SITE,   "f"))[0]
    new_live  = struct.unpack("<I", S.assemble([f"bl #{LIVE_TRAMP_VA:#x}"],   LIVE_HOOK,     "l"))[0]
    new_still = struct.unpack("<I", S.assemble([f"b.w #{STILL_TRAMP_VA:#x}"], STILL_HOOK,    "s"))[0]
    new_vis   = struct.unpack("<I", S.assemble([f"bl #{VIS_HOOK_VA:#x}"],     VIS_SITE,      "v"))[0]
    new_touch = struct.unpack("<I", S.assemble([f"bl #{TOUCH_HOOK_VA:#x}"],   TOUCH_SITE,    "t"))[0]
    new_sscan = struct.unpack("<I", S.assemble([f"bl #{SSCAN_HOOK_VA:#x}"],   SSCAN_SITE,    "ss"))[0]
    new_fw4k  = struct.unpack("<I", S.assemble([f"bl #{FW4K_HOOK_VA:#x}"],    FW4K_SITE,     "fw"))[0]
    new_nat1  = struct.unpack("<I", S.assemble([f"bl #{NAT_VIS_HOOK_VA:#x}"], NAT_VIS1_SITE, "nv1"))[0]
    new_nat2  = struct.unpack("<I", S.assemble([f"bl #{NAT_VIS_HOOK_VA:#x}"], NAT_VIS2_SITE, "nv2"))[0]

    widths, font_bytes, data_sec, sym, n_glyphs, seen, rs = _exec_with_v122(V120.build_v120_strings_and_font)()
    global FONT_BYTES, FONT_NGLYPHS, FONT_CRC32, FONT_FILE_BYTES
    font_bytes = font_bytes[:(n_glyphs + 1) * 144]
    FONT_NGLYPHS, FONT_BYTES = len(font_bytes) // 144, len(font_bytes)
    assert FONT_BYTES == (n_glyphs + 1) * 144 and FONT_NGLYPHS == n_glyphs + 1 and FONT_BYTES + 0x10 <= FONT_MAX
    assert n_glyphs <= 254, f"Glyph budget exceeded: {n_glyphs} > 254"
    FONT_CRC32 = zlib.crc32(font_bytes) & 0xFFFFFFFF
    font_file = R12.build_font_file_v110(font_bytes)
    FONT_FILE_BYTES = len(font_file)
    _sync_vas()

    # Static binary contract assertions against decoded 03_program.bin (v12.0 + v12.2 new anchors!)
    _prog = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    _data_off = 0x8F792C
    assert PADS.pad_start(_prog) == PAD_FILE_OFF
    assert all(b == 0xFF for b in _prog[PAD_FILE_OFF:A.PROGRAM_TAIL_FILE_OFF])
    assert struct.unpack_from("<2I", _prog, FW4K_SITE_LINK - A.PROGRAM_LINK_BASE) == (FW4K_ORIG0, FW4K_ORIG1)
    assert struct.unpack_from("<I", _prog, NAT_VIS1_CM - 0x03E80000)[0] == NAT_VIS1_ORIG
    assert struct.unpack_from("<I", _prog, NAT_VIS2_CM - 0x03E80000)[0] == NAT_VIS2_ORIG
    assert struct.unpack_from("<I", _prog, NAT_QV_CMP_CM - 0x03E80000)[0] == NAT_QV_CMP_ORIG
    assert struct.unpack_from("<I", _prog, 0x040281E8 - 0x03E80000)[0] == NAT_WL_NTSC_ORIG_CM
    assert struct.unpack_from("<I", _prog, 0x040281EC - 0x03E80000)[0] == NAT_WL_PAL_ORIG_CM
    for c_rt in NAT_MENU_CODE_LITS:
        c_cm = A.runtime_to_program_common(c_rt)
        assert struct.unpack_from("<I", _prog, c_cm - 0x03E80000)[0] == NAT_MENU_ORIG_VA
    for e_rt in NAT_ENC_FMT_VAS:
        e_cm = A.runtime_to_program_common(e_rt)
        assert struct.unpack_from("<I", _prog, e_cm - 0x03E80000)[0] == 3
    for w7_va in NAT_QID_W7_VAS:
        assert struct.unpack_from("<I", _prog, _data_off + (w7_va - 0x05EB0000))[0] == 2
    for lvm_rt, exp_lvm in (
        (TBL21_4K30_LVM_VA, 35), (TBL1_4K30_LVM_VA, 35),
        (TBL21_4K25_LVM_VA, 36), (TBL1_4K25_LVM_VA, 36),
        (TBL21_ROW1_LVM_VA, 37), (TBL1_ROW1_LVM_VA, 37),
    ):
        assert struct.unpack_from("<I", _prog, A.runtime_to_program_link(lvm_rt) - A.PROGRAM_LINK_BASE)[0] == exp_lvm
    assert struct.unpack_from("<I", _prog, FHD30B_ROW_LINK + 0x34 - A.PROGRAM_LINK_BASE)[0] == FHD30_TAG_U32

    # Exact pixel-width audit on all right-hand card lines (<= 240 px) & footers (<= 676 px)
    def px_w(txt: str) -> int:
        return sum(widths[seen[ch]] for ch in txt)

    max_card_px, max_card_k = 0, ""
    for k, v in rs.items():
        if k.startswith(("hh", "hf", "hv", "ho", "he", "ht", "f24_", "vm5h")) and k[-2:] in ("_0", "_1", "_2"):
            w = px_w(v)
            if w > max_card_px:
                max_card_px, max_card_k = w, f"{k}={v!r}"
            assert w <= 240, f"Right-card line overflow ({w} > 240 px): {k}={v!r}"
    for fk in ("ftr_home", "ftr_sub", "ftr_pick", "ftr_pre", "ftr_pres", "ftr_sp"):
        assert px_w(rs[fk]) <= 676, f"Footer overlaps autosave ({px_w(rs[fk])} > 676 px): {fk}={rs[fk]!r}"
    for pk in ("pk_ftr_ss", "pk_ftr_sub", "pk_hint_lut"):
        assert px_w(rs[pk]) <= 816, f"Peek footer overflow ({px_w(rs[pk])} > 816 px): {pk}={rs[pk]!r}"

    build_inst     = _exec_with_v122(V120.build_installer_v120)
    build_sync     = _exec_with_v122(V120.build_sync_v120)
    build_draw     = _exec_with_v122(V120.build_draw_v120)
    build_bg_task  = _exec_with_v122(V120.build_bg_task_v120)
    build_sscan    = _exec_with_v122(V120.build_sscan_hook_v120)
    build_nat_vis  = _exec_with_v122(V120.build_nat_vis_hook_v120)
    build_idgen    = _exec_with_v122(V120.build_idgen_v120)
    build_lut_read = _exec_with_v122(V120.build_lut_pack_read_v120)
    build_font_rd  = _exec_with_v122(V120.build_font_read_v120)
    build_font_uh  = _exec_with_v122(V120.build_font_unhook_v120)
    build_font_blk = lambda: build_font_rd().ljust(UNHOOK_OFF_IN_BLOCK, b"\x00") + build_font_uh()

    parts = [
        ("installer_v122", build_inst(new_key, new_fb, new_live, new_still, new_vis, new_touch, new_sscan, new_fw4k, new_nat1, new_nat2), INST_OFF, INST_MAX),
        ("fs_write",       V2.build_fs_write(),                 FS_WRITE_OFF,    FS_WRITE_MAX),
        ("cfg_read_v122",  V73.build_cfg_read_v73(),            CFG_READ_OFF,    CFG_READ_MAX),
        ("sync_v122",      build_sync(),                        SYNC_OFF,        SYNC_MAX),
        ("helper",         V2.build_helper(),                   HELPER_OFF,      HELPER_MAX),
        ("tramp",          V2.build_tramp(),                    TRAMP_OFF,       TRAMP_MAX),
        ("swap_v96",       V96.build_swap_v96(),                SWAP_OFF,        SWAP_MAX),
        ("text_aa_v73",    V73.build_text_aa_v73(),             TEXT_OFF,        TEXT_MAX),
        ("toggle",         V31.build_toggle_pill_30(),          TOGGLE_OFF,      TOGGLE_MAX),
        ("fmt_u32_v81",    V81.build_fmt_u32_v81(sym),          FMT_U32_OFF,     FMT_U32_MAX),
        ("draw_v122",      build_draw(sym),                     DRAW_OFF,        DRAW_MAX),
        ("bg_task_v122",   build_bg_task(),                     BG_TASK_OFF,     BG_TASK_MAX),
        ("redraw_v42",     V42.build_redraw_v42(),              REDRAW_OFF,      REDRAW_MAX),
        ("erase",          V31.build_erase_v31(),               ERASE_OFF,       ERASE_MAX),
        ("vid_apply_v122", build_vid_apply_v122(),              VID_APPLY_OFF,   VID_APPLY_MAX),
        ("touch_hook_v96", V96.build_touch_hook_v96(),          TOUCH_HOOK_OFF,  TOUCH_HOOK_MAX),
        ("sscan_hook_v122", build_sscan(sym),                   SSCAN_HOOK_OFF,  SSCAN_HOOK_MAX),
        ("fw4k_hook_v122", build_fw4k_hook_v122(),              FW4K_HOOK_OFF,   FW4K_HOOK_MAX),
        ("nat_vis_v122",   build_nat_vis(),                     NAT_VIS_OFF,     NAT_VIS_MAX),
        ("idgen_v122",     build_idgen(sym),                    IDGEN_OFF,       IDGEN_MAX),
        ("ae_night_v84",   V84.build_ae_night_apply_v84(sym),   AE_NIGHT_OFF,    AE_NIGHT_MAX),
        ("live_tramp",     V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt122"),  LIVE_TRAMP_OFF,  LIVE_TRAMP_MAX),
        ("still_tramp",    V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st122"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub_v97",   V97.build_lut_stub_v97(sym),         LUT_STUB_OFF,    LUT_STUB_MAX),
        ("key_stub_v122",  build_key_stub_v122(sym),            KEY_STUB_OFF,    KEY_STUB_MAX),
        ("vis_hook",       V35.build_vis_hook_v35(),            VIS_HOOK_OFF,    VIS_HOOK_MAX),
        ("vis_reap",       V41.build_vis_reapply_v41(),         VIS_REAP_OFF,    VIS_REAP_MAX),
        ("lut_read",       build_lut_read(sym),                 LUT_READ_OFF,    LUT_READ_MAX),
        ("widths",         widths,                              WIDTH_OFF,       WIDTH_MAX),
        ("data",           data_sec,                            DATA_OFF,        DATA_MAX),
        ("font_read_v122", build_font_blk(),                    FONT_READ_OFF,   FONT_READ_MAX),
    ]

    img = bytearray(PLUGIN_SIZE)
    budget = {}
    over = [(n, len(c), m) for n, c, _, m in parts if len(c) > m]
    if over:
        for n, c, _, m in parts:
            print(f"  {n:16s}: {len(c):5d} / {m:5d} (free {m - len(c):5d})")
        raise AssertionError(f"Section overflow: {over}")
    for name, code, off, maxn in parts:
        img[off:off + len(code)] = code
        budget[name] = {"off": hex(off), "len": len(code), "max": maxn, "free": maxn - len(code)}

    img[PATHS_OFF:PATHS_OFF + len(V110.V1.PATH_LOG)] = V110.V1.PATH_LOG
    img[PATHS_OFF + 0x18:PATHS_OFF + 0x18 + len(V110.V1.PATH_CFG)] = V110.V1.PATH_CFG
    img[PATHS_OFF + 0x30:PATHS_OFF + 0x30 + len(PATH_LUTS)] = PATH_LUTS
    assert budget["font_read_v122"]["len"] <= FONT_CODE_MAX
    img[PATH_FONT_VA - PLUGIN_LOAD:PATH_FONT_VA - PLUGIN_LOAD + len(PATH_FONT)] = PATH_FONT
    img[PATH_FONTLOG_VA - PLUGIN_LOAD:PATH_FONTLOG_VA - PLUGIN_LOAD + len(PATH_FONTLOG)] = PATH_FONTLOG
    assert not any(img[RESERVE_OFF:FILMS_OFF]), "v12.2 reserve must stay zero"

    recs = V110.LSEL.load_pack(V110.V1.NOVALUTS)
    for i, (_, idx, _) in enumerate(V110.ZH.FILMS_ZH):
        off = FILMS_OFF + i * TABLE_BYTES
        img[off:off + TABLE_BYTES] = V110.LSEL.pack_logical(recs[idx][2])

    struct.pack_into("<4sIIIIIII", img, 0, b"G95P", 0x00200001, PLUGIN_SIZE, 0x20, PLUGIN_LOAD, 0, 1, 1)
    struct.pack_into("<I", img, 0x14, zlib.crc32(img) & 0xFFFFFFFF)
    blob = bytes(img)
    sha = hashlib.sha256(blob).hexdigest()
    fsha = hashlib.sha256(font_file).hexdigest()
    with open(OUT, "wb") as fp:
        fp.write(blob)
    with open(OUT_FONT, "wb") as fp:
        fp.write(font_file)

    meta = {
        "version": "NOVA v12.2-zh", "path": OUT, "size": len(blob), "free_128k": 0x20000 - len(blob),
        "free_for_new_code": RESERVE_MAX + sum(b["free"] for k, b in budget.items() if k != "widths"),
        "font": {
            "path": OUT_FONT, "size": len(font_file), "sha256": fsha,
            "payload_bytes": FONT_BYTES, "payload_crc32": f"{FONT_CRC32:08x}",
            "va": hex(FONT_VA), "slot_bytes": FONT_SLOT_BYTES,
            "pad_lo_va": hex(PAD_LO_VA), "pad_hi_va": hex(PAD_HI_VA), "sd_path": "A:\\G95FONT.BIN",
        },
        "sha256": sha, "plugin_load": hex(PLUGIN_LOAD), "state_va": hex(STATE_VA),
        "state_magic": "N122", "id_lut_va": hex(ID_LUT_VA),
        "fw4k_site": hex(FW4K_SITE), "fw4k_hook_va": hex(FW4K_HOOK_VA),
        "nat_vis1_site": hex(NAT_VIS1_SITE), "nat_vis2_site": hex(NAT_VIS2_SITE),
        "nat_vis_hook_va": hex(NAT_VIS_HOOK_VA), "nat_menu_va": hex(NAT_MENU_VA),
        "nat_wl_ntsc_va": hex(NAT_WL_NTSC_VA), "nat_wl_pal_va": hex(NAT_WL_PAL_VA),
        "nat_qid_w7_vas": [hex(a) for a in NAT_QID_W7_VAS],
        "4k_lvm_vas": {
            "tbl21_4k30": hex(TBL21_4K30_LVM_VA), "tbl1_4k30": hex(TBL1_4K30_LVM_VA),
            "tbl21_4k25": hex(TBL21_4K25_LVM_VA), "tbl1_4k25": hex(TBL1_4K25_LVM_VA),
            "tbl21_4k24": hex(TBL21_ROW1_LVM_VA), "tbl1_4k24": hex(TBL1_ROW1_LVM_VA),
        },
        "newrec_va": hex(NEWREC_VA), "newsub_va": hex(NEWSUB_VA),
        "m60_row_va": hex(M60_ROW_VA), "fhd30_row_va": hex(FHD30_ROW_VA),
        "fhd30b_row_va": hex(FHD30B_ROW_VA), "fhd24_row_va": hex(FHD24_ROW_VA),
        "sscan_site": hex(SSCAN_SITE), "sscan_target": hex(SSCAN_TARGET), "cap_rec_va": hex(CAP_REC_VA),
        "glyphs": n_glyphs, "max_card_px": max_card_px, "max_card_key": max_card_k, "budget": budget,
    }
    with open(os.path.join(OUT_DIR, "build_meta.json"), "w", encoding="utf-8") as fp:
        json.dump(meta, fp, indent=2, ensure_ascii=False)
    print(f"BUILT NOVA v12.2-zh: {OUT} ({len(blob)} B, sha256={sha[:12]}...)")
    print(f"  G95FONT.BIN: {OUT_FONT} ({len(font_file)} B, glyphs={n_glyphs}/254, sha256={fsha[:12]}...)")
    print(f"  max_card={max_card_px}/240px ({max_card_k})  reserve={RESERVE_MAX:,} B")
    for k in ("installer_v122", "sync_v122", "draw_v122", "vid_apply_v122",
              "fw4k_hook_v122", "nat_vis_v122", "key_stub_v122", "data", "font_read_v122"):
        b = budget[k]
        print(f"  {k:16s}: {b['len']:5d}/{b['max']:5d} (free {b['free']:5d})")


if __name__ == "__main__":
    main()
