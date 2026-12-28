#!/usr/bin/env python3
"""G95 NOVA v7.3 — Clean 'NOVA' Header + Full Dual-LUT Top Bar + Footer Save Status + Nullable Stack LUT + Dynamic 6..12 Preset Slots.

Upgrades over v7.2 (AGENTS Rules 0, 13, 14, 15):
  1. Ultra-Clean Top Bar & Footer:
     - Home title shortened to 'NOVA' (no 'G95', no '主菜单').
     - Top bar displays full active color recipe directly with pixel-exact proportional spacing (via text_aa_v73
       returning ending dst ptr in r0): '原厂色彩', '<主胶片>', or '<主胶片> + <叠加LUT>'!
     - Auto-save status ('自动保存中' / '已自动保存') moved cleanly to bottom-right of the footer bar!
  2. Nullable Layer-2 Stack LUT (叠加 LUT):
     - Page 6 in Stack LUT mode (S_PICK_TGT_B == 1) now has 25 items: item 0 = '关闭叠加' (sets S_LUT2_STR_B = 0),
       items 1..24 = the 24 films!
     - Page 1 (胶片与色彩) Row 3 ('叠加 LUT') displays gray '已关闭' whenever S_LUT2_STR_B == 0.
  3. Expandable Preset Slots (Scheme B: 6..12 slots + '+ 新增预设槽'):
     - Starts with 6 slots (预设 1..6) + a bottom '+ 新增预设槽' action row.
     - Pressing Right/SET on '+ 新增预设槽' expands capacity by +1 (up to 12 slots, scrollable 6-row viewport)
       and auto-saves both capacity and all 12 slots to 120 B A:\\G95CFG.BIN!
  4. Retains Lock-Free Unlimited Auto-Save + True 3D LUT Composition (lut9_compose) + Safe 4K 100M + 29:59 Unlock
     + Dynamic Preset Inspector + All 24 Film Style Cards.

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
import g95_nova_v3_4_zh_build as V34                              # noqa: E402
import g95_nova_v3_5_zh_build as V35                              # noqa: E402
import g95_nova_v4_0_zh_build as V40                              # noqa: E402
import g95_nova_v4_1_zh_build as V41                              # noqa: E402
import g95_nova_v4_2_zh_build as V42                              # noqa: E402
import g95_nova_v4_3_zh_build as V43                              # noqa: E402
import g95_nova_v4_4_zh_build as V44                              # noqa: E402
import g95_nova_v5_0_zh_build as V50                              # noqa: E402
import g95_nova_v6_0_zh_build as V60                              # noqa: E402
import g95_nova_v6_1_zh_build as V61                              # noqa: E402
import g95_nova_v7_0_zh_build as V70                              # noqa: E402
import g95_nova_v7_1_zh_build as V71                              # noqa: E402
import g95_nova_v7_2_zh_build as V72                              # noqa: E402

OUT_DIR = os.path.join(BASE, "artifacts/plugins/nova_v7_3_zh")
OUT = os.path.join(OUT_DIR, "G95LDR.BIN")
REPORT = os.path.join(OUT_DIR, "nova_v7_3_zh_report.json")

PLUGIN_LOAD = A.PLUGIN_LOAD_RT

ACRE_TSK = V72.ACRE_TSK
DLY_TSK = V72.DLY_TSK
CARD_PRESENT_FN = V72.CARD_PRESENT_FN
TASK_PTR_ARR = V72.TASK_PTR_ARR
THRD_MAGIC = V72.THRD_MAGIC

# Expandable 12-slot preset store in verified free postboot1 RAM (0x847C3E00..0x847C3EFF)
PRESETS_VA = 0x847C3E00                                           # 12 slots x 8 B = 96 B (0x847C3E00..0x847C3E5F)
PRE_CAP_VA = 0x847C3E60                                           # u32 current preset slot count (6..12, default 6)
PRE_SCROLL_VA = 0x847C3E64                                        # u32 Page 7 scroll offset (0..6)
PRE_SEL_VA = 0x847C3E68                                           # u32 Page 7 absolute selected index (0..pre_cap)
MAX_PRESETS = 12
CFG_BYTES = 120                                                   # 20 B header + 4 B pre_cap + 96 B (12 presets)
CFG_VER = 5

BG_CTSK_VA = V72.BG_CTSK_VA
BG_TASK_ID_VA = V72.BG_TASK_ID_VA
BG_SAVES_VA = V72.BG_SAVES_VA
BG_LAST_KEY_VA = V72.BG_LAST_KEY_VA
BG_CFG_GEN_VA = V72.BG_CFG_GEN_VA
BG_SAVED_GEN_VA = V72.BG_SAVED_GEN_VA
BG_UI_REQ_GEN_VA = V72.BG_UI_REQ_GEN_VA
BG_UI_SEEN_GEN_VA = V72.BG_UI_SEEN_GEN_VA
BG_STACK_VA = V72.BG_STACK_VA
BG_STACK_SIZE = V72.BG_STACK_SIZE
WORK_LUT_VA = V72.WORK_LUT_VA
LUT2_TMP_VA = V72.LUT2_TMP_VA
STOCK_BUF_VA = V72.STOCK_BUF_VA

S_BG_TID, S_BG_TICKS, S_BG_SAVES = V72.S_BG_TID, V72.S_BG_TICKS, V72.S_BG_SAVES

KEY_SITE, KEY_ORIG, KEY_TARGET, KEY_STATE = (
    V72.KEY_SITE, V72.KEY_ORIG, V72.KEY_TARGET, V72.KEY_STATE)
MUTE_MASK, HOLD_SCANS, SW30_MASK, K_HALF, KA_BIT = (
    V72.MUTE_MASK, V72.HOLD_SCANS, V72.SW30_MASK, V72.K_HALF, V72.KA_BIT)
FUNNEL_SITE, FUNNEL_ORIG, FUNNEL_CONT, SCREEN_CTX, EGL_WAIT_CLIENT = (
    V72.FUNNEL_SITE, V72.FUNNEL_ORIG, V72.FUNNEL_CONT, V72.SCREEN_CTX, V72.EGL_WAIT_CLIENT)
LIVE_HOOK, LIVE_ORIG, LIVE_STALE = V72.LIVE_HOOK, V72.LIVE_ORIG, V72.LIVE_STALE
STILL_HOOK, STILL_ORIG, STILL_STALE, LUT_ORIG_RT = (
    V72.STILL_HOOK, V72.STILL_ORIG, V72.STILL_STALE, V72.LUT_ORIG_RT)
VIS_SITE, VIS_ORIG, VIS_APPLY, VIS_REAPPLY, LOCK13_ACQ, LOCK13_REL = (
    V72.VIS_SITE, V72.VIS_ORIG, V72.VIS_APPLY, V72.VIS_REAPPLY, V72.LOCK13_ACQ, V72.LOCK13_REL)
REC_LIMIT_SITE, REC_LIMIT_ORIG, REC_LIMIT_PATCH = (
    V72.REC_LIMIT_SITE, V72.REC_LIMIT_ORIG, V72.REC_LIMIT_PATCH)
FS_PARSE, FS_OPEN, FS_READ, FS_WRITE, FS_CLOSE, FS_FLUSH, DCACHE_CLEAN = (
    V72.FS_PARSE, V72.FS_OPEN, V72.FS_READ, V72.FS_WRITE, V72.FS_CLOSE, V72.FS_FLUSH, V72.DCACHE_CLEAN)
LOWBUF, GUARD_VA, STATE_VA = V72.LOWBUF, V72.GUARD_VA, V72.STATE_VA
STATE_MAGIC = 0x4E563733                                          # 'NV73'
CFG_MAGIC, CFG_XOR = V72.CFG_MAGIC, V72.CFG_XOR
STATE_BYTES = V72.STATE_BYTES
PATH_LUTS = V72.PATH_LUTS

S_TRIG, S_HOLD, S_REPLAY, S_REPLAY_KEY, S_PREV_RAW, S_VIS_HITS, S_HOME_ROW = (
    V72.S_TRIG, V72.S_HOLD, V72.S_REPLAY, V72.S_REPLAY_KEY, V72.S_PREV_RAW,
    V72.S_VIS_HITS, V72.S_HOME_ROW)
S_PRE_RET_B, S_TEST_STEP_B, S_TEST_TAKEN_B, S_EXT_LUTS_B = (
    V72.S_PRE_RET_B, V72.S_TEST_STEP_B, V72.S_TEST_TAKEN_B, V72.S_EXT_LUTS_B)
S_LUT2_FILM_B, S_LUT2_STR_B, S_PICK_TGT_B, S_OVL_GUIDE_B, S_OVL_SAFE_B = (
    V72.S_LUT2_FILM_B, V72.S_LUT2_STR_B, V72.S_PICK_TGT_B, V72.S_OVL_GUIDE_B, V72.S_OVL_SAFE_B)

# ---- v7.3 Section Layout (within 128 KiB: 0x847D0000..0x847EFFFF!) ----
INST_OFF, INST_MAX = 0x0020, 0x03E0
FS_WRITE_OFF, FS_WRITE_MAX = 0x0400, 0x00C0
CFG_READ_OFF, CFG_READ_MAX = 0x04C0, 0x00E0
SYNC_OFF, SYNC_MAX = 0x05A0, 0x0120
HELPER_OFF, HELPER_MAX = 0x06C0, 0x0020
PATHS_OFF, PATHS_MAX = 0x06E0, 0x0040
TRAMP_OFF, TRAMP_MAX = 0x0720, 0x0040
SWAP_OFF, SWAP_MAX = 0x0760, 0x0420
TEXT_OFF, TEXT_MAX = 0x0B80, 0x0160
TOGGLE_OFF, TOGGLE_MAX = 0x0CE0, 0x00C0
DRAW_OFF, DRAW_MAX = 0x0DA0, 0x1240                               # 4,672 B (dynamic top bar + 12-slot presets + 25-item stack picker!)
BG_TASK_OFF, BG_TASK_MAX = 0x1FE0, 0x0160
REDRAW_OFF, REDRAW_MAX = 0x2140, 0x00E0
ERASE_OFF, ERASE_MAX = 0x2220, 0x00E0
VID_APPLY_OFF, VID_APPLY_MAX = 0x2300, 0x00B0
LIVE_TRAMP_OFF, LIVE_TRAMP_MAX = 0x23B0, 0x0030
STILL_TRAMP_OFF, STILL_TRAMP_MAX = 0x23E0, 0x0030
LUT_STUB_OFF, LUT_STUB_MAX = 0x2410, 0x0580
KEY_STUB_OFF, KEY_STUB_MAX = 0x2990, 0x0880                       # 2,176 B (nullable stack LUT + expandable 6..12 presets!)
VIS_HOOK_OFF, VIS_HOOK_MAX = 0x3210, 0x0050
VIS_REAP_OFF, VIS_REAP_MAX = 0x3260, 0x0050
LUT_READ_OFF, LUT_READ_MAX = 0x32B0, 0x0120
WIDTH_OFF, WIDTH_MAX = 0x33D0, 0x0100
DATA_OFF, DATA_MAX = 0x34D0, 0x1EB0                               # 7,856 B
FONT_OFF, FONT_MAX = 0x5380, 0x8F80                               # up to 254 glyphs -> ends at 0xE300
ID_LUT_OFF = 0xE300
TABLE_BYTES, FILM_COUNT = V2.TABLE_BYTES, V2.FILM_COUNT
FILMS_OFF = ID_LUT_OFF + TABLE_BYTES
PLUGIN_SIZE = FILMS_OFF + FILM_COUNT * TABLE_BYTES                # 131,012 B <= 131,072 B (128 KiB!)
SECTION_BYTES = V2.SECTION_BYTES

INST_VA = PLUGIN_LOAD + INST_OFF
FS_WRITE_VA = PLUGIN_LOAD + FS_WRITE_OFF
CFG_READ_VA = PLUGIN_LOAD + CFG_READ_OFF
SYNC_VA = PLUGIN_LOAD + SYNC_OFF
HELPER_VA = PLUGIN_LOAD + HELPER_OFF
PATH_LOG_VA = PLUGIN_LOAD + PATHS_OFF
PATH_CFG_VA = PLUGIN_LOAD + PATHS_OFF + 0x18
PATH_LUTS_VA = PLUGIN_LOAD + PATHS_OFF + 0x30
TRAMP_VA = PLUGIN_LOAD + TRAMP_OFF
SWAP_VA = PLUGIN_LOAD + SWAP_OFF
TEXT_VA = PLUGIN_LOAD + TEXT_OFF
TOGGLE_VA = PLUGIN_LOAD + TOGGLE_OFF
DRAW_VA = PLUGIN_LOAD + DRAW_OFF
BG_TASK_VA = PLUGIN_LOAD + BG_TASK_OFF
REDRAW_VA = PLUGIN_LOAD + REDRAW_OFF
ERASE_VA = PLUGIN_LOAD + ERASE_OFF
VID_APPLY_VA = PLUGIN_LOAD + VID_APPLY_OFF
LIVE_TRAMP_VA = PLUGIN_LOAD + LIVE_TRAMP_OFF
STILL_TRAMP_VA = PLUGIN_LOAD + STILL_TRAMP_OFF
LUT_STUB_VA = PLUGIN_LOAD + LUT_STUB_OFF
KEY_STUB_VA = PLUGIN_LOAD + KEY_STUB_OFF
VIS_HOOK_VA = PLUGIN_LOAD + VIS_HOOK_OFF
VIS_REAP_VA = PLUGIN_LOAD + VIS_REAP_OFF
LUT_READ_VA = PLUGIN_LOAD + LUT_READ_OFF
WIDTH_VA = PLUGIN_LOAD + WIDTH_OFF
DATA_VA = PLUGIN_LOAD + DATA_OFF
FONT_VA = PLUGIN_LOAD + FONT_OFF
ID_LUT_VA = PLUGIN_LOAD + ID_LUT_OFF
FILMS_VA = PLUGIN_LOAD + FILMS_OFF
VIEW_W, VIEW_H, PANEL_STRIDE, ERASE_BYTES, FTR_TXT_Y = (
    V72.VIEW_W, V72.VIEW_H, V72.PANEL_STRIDE, V72.ERASE_BYTES, V72.FTR_TXT_Y)


def build_text_aa_v73() -> bytes:
    """Same proportional 24px AA renderer as V3, plus returns ending dst ptr in r0 for seamless inline chaining!"""
    src = [
        "push {r4-r11, lr}",
        "mov r5, r0", "mov r6, r1", "mov r4, r2", "mov r8, r3",
        *S.mm("r9", FONT_VA),
        "ta_ch:",
        "ldrb r0, [r4], #1",
        "cmp r0, #0", "beq ta_done",
        *S.mm("r1", WIDTH_VA), "ldrb r1, [r1, r0]",
        "push {r1}",
        "movs r1, #144", "mul r0, r1", "add r7, r9, r0",
        "mov r11, r5", "movs r14, #24",
        "ta_row:",
        "mov r3, r11", "movs r1, #6",
        "ta_b:",
        "ldrb r2, [r7], #1",
        "cmp r2, #0", "bne ta_px",
        "adds r3, #16", "b ta_nb",
        "ta_px:", "movs r0, #4",
        "ta_p:",
        "lsrs r12, r2, #6", "and r12, r12, #3",
        "cmp r12, #0", "beq ta_sk",
        "ldr r10, [r8, r12, lsl #2]", "str r10, [r3]",
        "ta_sk:",
        "adds r3, #4", "lsls r2, r2, #2", "subs r0, #1", "bne ta_p",
        "ta_nb:", "subs r1, #1", "bne ta_b",
        "add r11, r11, r6", "subs r14, #1", "bne ta_row",
        "pop {r0}", "add r5, r5, r0, lsl #2",
        "b ta_ch",
        "ta_done:",
        "mov r0, r5",                                             # return pixel-exact ending dst ptr!
        "pop {r4-r11, pc}",
    ]
    return S.assemble(src, TEXT_VA, "text_aa_v73")


def build_cfg_read_v73() -> bytes:
    """Read 120 B A:\\G95CFG.BIN into LOWBUF (header 20 B + pre_cap 4 B + 12 presets 96 B)."""
    src = [
        "push {r4-r7, lr}", "sub sp, #0x40",
        *S.mm("r0", PATH_CFG_VA), "add r1, sp, #0x20", "add r2, sp, #0x24",
        f"bl #{FS_PARSE:#x}", "cmp r0, #0", "bne cr_fail",
        "movs r0, #2", "str r0, [sp]", "movs r0, #0", "str r0, [sp, #4]",
        "ldr r0, [sp, #0x20]", "add r1, sp, #0x08", "ldr r2, [sp, #0x24]", "movs r3, #2",
        f"bl #{FS_OPEN:#x}", "cmp r0, #0", "bne cr_fail",
        "movs r0, #0", "str r0, [sp]", "str r0, [sp, #4]",
        "ldr r0, [sp, #0x08]", *S.mm("r1", LOWBUF), "movs r2, #%d" % CFG_BYTES, "add r3, sp, #0x0c",
        f"bl #{FS_READ:#x}", "mov r4, r0",
        "ldr r0, [sp, #0x08]", "movs r1, #0", f"bl #{FS_CLOSE:#x}",
        "cmp r4, #0", "bne cr_fail",
        "ldr r0, [sp, #0x0c]", "cmp r0, #%d" % CFG_BYTES, "bne cr_fail",
        "movs r0, #1", "b cr_end",
        "cr_fail:", "movs r0, #0",
        "cr_end:", "add sp, #0x40", "pop {r4-r7, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, CFG_READ_VA, "cfg_read_v73"),
        CFG_READ_VA, [FS_PARSE, FS_OPEN, FS_READ, FS_CLOSE])


def build_v73_strings_and_font() -> tuple[bytes, bytes, bytes, dict[str, int], int]:
    """v7.3 Strings: Clean 'NOVA' title + full Dual-LUT top bar + Footer save status + Nullable Stack LUT + 12 Presets."""
    raw_strings = {
        "hdr0": "NOVA",
        "hdr1": "胶片与色彩",
        "hdr2": "视频性能解锁",
        "hdr3": "构图与叠加层",
        "hdr4": "曝光与对焦",
        "hdr5": "工具与系统",
        "hdr6": "选择胶片",
        "hdr7": "我的预设",
        "hdr7_save": "保存预设",
        "hdr6_stk": "选择叠加 LUT",
        # Compact footers leaving X=700..840 clean for '自动保存中' / '已自动保存'!
        "ftr_home": "上下 选行  右/SET 进入  左/快门 关闭",
        "ftr_sub":  "上下 选行  右/SET 调节  左 返回  快门 关",
        "ftr_pick": "上下 切换  右/SET +6页  左 返回  快门 关",
        "ftr_pre":  "上下 查看  右/SET 启用  左 返回",
        "ftr_pres": "上下 选槽  右/SET 覆盖  左 返回",
        "h0": "我的预设", "h1": "胶片与色彩", "h2": "视频性能解锁",
        "h3": "构图与叠加层", "h4": "曝光与对焦", "h5": "工具与系统",
        "empty_slot": "未保存",
        "add_slot": "+ 新增预设槽",
        "stk_none": "关闭叠加",
        "f0": "胶片开关", "f1": "主胶片", "f2": "主强度", "f3": "叠加 LUT", "f4": "叠加强度", "f5": "保存预设",
        "v0": "4K 码率", "v1": "无限录制时长", "v2": "Open Gate 4:3", "v3": "隐藏画质", "v4": "同步扫描", "v5": "保存预设",
        "o0": "画幅参考线", "o1": "安全框", "o2": "录制红框", "o3": "夜间红屏", "o4": "< 返回主菜单",
        "e0": "M档曝光补偿", "e1": "最低快门限制", "e2": "ISO 上下限", "e3": "对焦点放大", "e4": "< 返回主菜单",
        "t0": "呼出快捷键", "t1": "一键色卡测试", "t2": "恢复原厂默认", "t3": "快门次数", "t4": "关于本机", "t5": "< 返回主菜单",
        "tr0": "长按 MENU", "tr1": "长按 DISP.", "tr2": "长按 AF/AE",
        # Top-bar & Footer status
        "top_off": "原厂色彩", "top_plus": " + ",
        "top_dirty": "自动保存中", "top_saved": "已自动保存",
        # Right Card Headers & Preset Inspector
        "hlp_hdr": "功能说明", "pre_hdr": "预设内容", "flm_hdr": "胶片风格",
        "pi_empty": "空槽位", "pi_e_l2": "在胶片或视频页", "pi_e_l3": "选保存预设保存",
        "pi_s_l2": "右/SET 保存此槽", "pi_s_l3": "自动存卡保存",
        "pi_add1": "新增 1 预设槽", "pi_add2": "上限 12 预设槽", "pi_add3": "右/SET 新增槽位",
        "pi_off": "胶片: 已关闭", "pi_mstr": "主强度:", "pi_l2off": "叠加: 已关闭",
        "pi_sstr": "叠加强度:", "pi_vu1": "录制: 无限制", "pi_vu0": "录制: 原厂 29:59",
        "pi_go_l": "右/SET 一键启用", "pi_go_s": "右/SET 覆盖此槽位",
        "stkn_0": "关闭第 2 层叠加", "stkn_1": "用第 1 层主胶片", "stkn_2": "下选胶片开启",
        "ab_ext": "外置 LUT 已加载", "ab_int": "内置 24 款胶片",
        "st_on": "已开启", "st_off": "已关闭", "soon": "待开发",
        "rst_go": "按右/SET重置", "about_v": "NOVA V7.3", "chev": ">",
        "g0": "已关闭", "g1": "2.39:1 电影", "g2": "4:5 画幅", "g3": "三分线",
        "sf0": "已关闭", "sf1": "90% 安全框",
        "r0": "安全 100M", "r1": "安全 100M", "r2": "安全 100M", "r3": "安全 100M",
        "lim0": "原厂 29:59", "lim1": "无限制",
        # ---- Page 0: HOME Help ----
        "hh0_0": "查看与一键启用", "hh0_1": "上限 12 预设槽", "hh0_2": "进入查预设内容",
        "hh1_0": "胶片与 3D 叠加", "hh1_1": "2 层 LUT 叠加", "hh1_2": "取景与视频开启",
        "hh2_0": "安全 100M 4K 与", "hh2_1": "解 29:59 录制时限", "hh2_2": "安全录制防卡",
        "hh3_0": "取景电影画幅线与", "hh3_1": "90% 安全框参考", "hh3_2": "取景参考显示",
        "hh4_0": "M档补偿/快门/ISO", "hh4_1": "对焦放大功能", "hh4_2": "待开发后续开启",
        "hh5_0": "呼出快捷键/色卡", "hh5_1": "一键测试与重置", "hh5_2": "查看外置 LUT",
        # ---- Page 1: Film & Color ----
        "hf0_0": "取景与 4K 视频", "hf0_1": "开启用当前胶片", "hf0_2": "关闭回原厂色彩",
        "hf1_0": "第 1 层主胶片", "hf1_1": "主色彩与反差", "hf1_2": "用卡上外置 LUT",
        "hf2_0": "调节主胶片强度", "hf2_1": "100% 全部风格", "hf2_2": "50%-80% 自然柔和",
        "hf3_0": "第 2 层 3D 叠加", "hf3_1": "选关闭或叠 LUT", "hf3_2": "柔和主色+风格层",
        "hf4_0": "调节第 2 层强度", "hf4_1": "20%-50% 微调风格", "hf4_2": "0% 关闭第 2 层",
        "hf5_0": "保存预设槽", "hf5_1": "存主胶片/叠加与", "hf5_2": "录制时限自动存卡",
        # ---- Page 2: Video ----
        "hv0_0": "原厂安全 100M 4K", "hv0_1": "防高码率录制卡", "hv0_2": "高码率待开发",
        "hv1_0": "解 29:59 录制时限", "hv1_1": "无 29:59 限制", "hv1_2": "适合长视频录制",
        "hv2_0": "4:3 全画幅录制", "hv2_1": "无 4K 画幅限制", "hv2_2": "待开发后续开启",
        "hv3_0": "解锁隐藏高画质", "hv3_1": "隐藏画质设置", "hv3_2": "待开发后续开启",
        "hv4_0": "微调快门同步扫描", "hv4_1": "暗光微调快门", "hv4_2": "待开发后续开启",
        "hv5_0": "保存当前视频与", "hv5_1": "胶片叠加预设", "hv5_2": "自动存卡保存",
        # ---- Page 3: Overlays ----
        "ho0_0": "取景显示电影画幅", "ho0_1": "2.39:1/4:5/三分线", "ho0_2": "取景参考显示",
        "ho1_0": "取景显示 90% 框", "ho1_1": "安全构图参考线", "ho1_2": "取景参考显示",
        "ho2_0": "录制时显示红框", "ho2_1": "防未按录制键", "ho2_2": "待开发后续开启",
        "ho3_0": "夜间红屏显示", "ho3_1": "夜景暗光取景用", "ho3_2": "待开发后续开启",
        "ho4_0": "返回主菜单", "ho4_1": "按左键返回上级", "ho4_2": "按快门回取景",
        # ---- Page 4: Expo ----
        "he0_0": "M档自动 ISO 时", "he0_1": "调节曝光补偿", "he0_2": "待开发后续开启",
        "he1_0": "自动 ISO 下限制", "he1_1": "最低快门限制", "he1_2": "待开发后续开启",
        "he2_0": "自动 ISO 上下限", "he2_1": "上下限 ISO", "he2_2": "待开发后续开启",
        "he3_0": "对焦放大参考", "he3_1": "对焦放大参考", "he3_2": "待开发后续开启",
        "he4_0": "返回主菜单", "he4_1": "按左键返回上级", "he4_2": "按快门回取景",
        # ---- Page 5: Tools ----
        "ht0_0": "切换长按呼出键", "ht0_1": "长按 0.5s 开菜单", "ht0_2": "点按原厂功能",
        "ht1_0": "开启后自动回取景", "ht1_1": "M档拍 25 次色卡", "ht1_2": "自动切 24 款 LUT",
        "ht2_0": "重置胶片/叠加/", "ht2_1": "画幅线/时限与键", "ht2_2": "恢复原厂默认",
        "ht3_0": "查看快门次数", "ht3_1": "查本机快门次数", "ht3_2": "待开发后续开启",
        "ht4_0": "NOVA V7.3", "ht4_1": "后台自动存卡", "ht4_2": "无卡回原厂",
        "ht5_0": "返回主菜单", "ht5_1": "按左键返回上级", "ht5_2": "按快门回取景",
    }

    film24_help = [
        ("高饱和色彩",     "高反差风光感",   "适合风光与自然"),
        ("自然原色风格",   "色彩自然柔和",   "适合日常与主色"),
        ("低反差冷调感",   "柔和复古风格",   "适合街拍与日常"),
        ("复古青绿胶片感", "高反差复古风格", "适合街拍与微调"),
        ("经典黑白风格",   "暗部层次自然",   "适合黑白街拍"),
        ("低饱和电影感",   "柔和低反差好调", "适合视频与主色"),
        ("柔和人像低反差", "色彩柔和自然",   "适合人像与主色"),
        ("柔和负片色彩",   "暗部柔和人像好", "适合人像与日常"),
        ("日系柔和负片",   "低反差自然风格", "适合日系人像"),
        ("偏青绿日系胶片", "自然偏冷调感",   "适合日常与街拍"),
        ("暖调日系胶片",   "复古自然日常风", "适合风光与街拍"),
        ("高反差冷暖感",   "暗部偏青色彩",   "适合夜景与街拍"),
        ("高反差正片感",   "高饱和高反差",   "适合风光与日常"),
        ("复古暖调胶片感", "偏暖柔和自然",   "适合人像与日常"),
        ("自然暖调负片",   "柔和自然层次好", "适合人像与日常"),
        ("经典暖调人像色", "柔和自然好调",   "适合人像与日常"),
        ("暗光高饱和暖调", "暖调电影风格感", "适合夜景与暗光"),
        ("高饱和暖红风光", "高饱和高反差",   "适合风光与日常"),
        ("冷调高反差电影", "暗部偏青夜景好", "适合夜景与街拍"),
        ("柔和暗调胶片",   "低饱和复古风格", "适合街拍与视频"),
        ("冷调青绿电影感", "低饱和冷调风格", "适合视频与微调"),
        ("复古低反差暗调", "复古柔和胶片风", "适合街拍与日常"),
        ("高反差黑白风",   "高反差层次好",   "适合风光与街拍"),
        ("柔和复古暖调",   "低反差复古电影", "适合人像与日常"),
    ]
    for i, (l0, l1, l2) in enumerate(film24_help):
        raw_strings[f"f24_{i}_0"] = l0
        raw_strings[f"f24_{i}_1"] = l1
        raw_strings[f"f24_{i}_2"] = l2

    for i in range(MAX_PRESETS):
        raw_strings[f"p{i}"] = f"预设 {i + 1}"
    for k in range(11):
        raw_strings[f"str_{k}"] = f"{k * 10}%"
    for i, (name, _, _) in enumerate(ZH.FILMS_ZH):
        raw_strings[f"film_{i}"] = name
    for i in range(6):
        raw_strings[f"cnt6_{i}"] = f"{i + 1} / 6"
    for i in range(5):
        raw_strings[f"cnt5_{i}"] = f"{i + 1} / 5"
    for i in range(12):
        raw_strings[f"cnt12_{i}"] = f"{i + 1:02d} / 12"
    for i in range(25):
        raw_strings[f"cnt25_{i}"] = f"{i + 1:02d} / 25"
    for i in range(24):
        raw_strings[f"cnt24_{i}"] = f"{i + 1:02d} / 24"

    seen: dict[str, int] = {}
    chars: list[str] = []
    for text in raw_strings.values():
        for ch in text:
            if ch not in seen:
                seen[ch] = len(chars) + 1
                chars.append(ch)
    max_glyphs = FONT_MAX // 144 - 1
    assert len(chars) <= max_glyphs, f"Glyph budget exceeded: {len(chars)} > {max_glyphs}"

    V3.FONT_MAX = FONT_MAX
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

    add_ptrs("hdr_ptrs", [f"hdr{i}" for i in range(8)])
    add_ptrs("home_ptrs", [f"h{i}" for i in range(6)])
    add_ptrs("pre_row_ptrs", [f"p{i}" for i in range(MAX_PRESETS)] + ["add_slot"])
    add_ptrs("film_row_ptrs", [f"f{i}" for i in range(6)])
    add_ptrs("vid_row_ptrs", [f"v{i}" for i in range(6)])
    add_ptrs("ovl_row_ptrs", [f"o{i}" for i in range(5)])
    add_ptrs("exp_row_ptrs", [f"e{i}" for i in range(5)])
    add_ptrs("tls_row_ptrs", [f"t{i}" for i in range(6)])
    add_ptrs("trig_ptrs", ["tr0", "tr1", "tr2"])
    add_ptrs("guide_ptrs", ["g0", "g1", "g2", "g3"])
    add_ptrs("safe_ptrs", ["sf0", "sf1"])
    add_ptrs("rate_ptrs", [f"r{i}" for i in range(4)])
    add_ptrs("str_ptrs", [f"str_{k}" for k in range(11)])
    add_ptrs("film_ptrs", [f"film_{i}" for i in range(FILM_COUNT)])
    add_ptrs("stk_ptrs", ["stk_none"] + [f"film_{i}" for i in range(FILM_COUNT)])
    add_ptrs("cnt6_ptrs", [f"cnt6_{i}" for i in range(6)])
    add_ptrs("cnt5_ptrs", [f"cnt5_{i}" for i in range(5)])
    add_ptrs("cnt12_ptrs", [f"cnt12_{i}" for i in range(12)])
    add_ptrs("cnt24_ptrs", [f"cnt24_{i}" for i in range(24)])
    add_ptrs("cnt25_ptrs", [f"cnt25_{i}" for i in range(25)])

    def add_help_tab(name: str, prefix: str, rows: int) -> None:
        sym[name] = DATA_VA + len(buf)
        for r in range(rows):
            for ln in range(3):
                buf.extend(struct.pack("<I", sym[f"{prefix}{r}_{ln}"]))

    add_help_tab("hlp_home", "hh", 6)
    add_help_tab("hlp_film", "hf", 6)
    add_help_tab("hlp_vid", "hv", 6)
    add_help_tab("hlp_ovl", "ho", 5)
    add_help_tab("hlp_exp", "he", 5)
    add_help_tab("hlp_tls", "ht", 6)
    add_help_tab("hlp_f24", "f24_", 24)
    add_ptrs("hlp_stkn", ["stkn_0", "stkn_1", "stkn_2"])

    sym["film_flags"] = DATA_VA + len(buf)
    for _, _, fl in ZH.FILMS_ZH:
        buf.append(fl)
    while len(buf) & 3:
        buf.append(0)

    sym["last_cell_f"] = DATA_VA + len(buf)
    for dv in range(8):
        buf.extend(struct.pack("<H", (dv * 256 + 3) // 7))
    sym["grid_to_hw"] = DATA_VA + len(buf)
    for hw_idx in V70.build_grid_to_hw_table():
        buf.extend(struct.pack("<H", hw_idx))
    while len(buf) & 3:
        buf.append(0)

    assert len(buf) <= DATA_MAX, (len(buf), DATA_MAX)
    return widths, font_bytes, bytes(buf), sym, len(chars)


def build_draw_v73(sym: dict[str, int]) -> bytes:
    """v7.3 Renderer:
    - Top bar: 'NOVA' + pixel-exact '<主胶片> + <叠加LUT>' (zero abbreviations!)
    - Bottom-right footer: '自动保存中' (amber) / '已自动保存' (gray)
    - Page 1 Row 3 ('叠加 LUT'): shows gray '已关闭' when S_LUT2_STR_B == 0
    - Page 6 in Stack mode: 25 items (0 = '关闭叠加 (无)', 1..24 = 24 films)
    - Page 7 (我的预设 / 保存预设): scrollable 6..12 slots + '+ 新增预设槽' row + live Preset Inspector!
    """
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

    bl_targets: list[int] = []

    def call_text() -> str:
        bl_targets.append(TEXT_VA)
        return f"bl #{TEXT_VA:#x}"

    def draw_card_line(y: int, pal_key: str, x: int = V31.CARD_TX) -> list[str]:
        return [
            *S.mm("r0", y), "mul r0, r10", *S.mm("r1", x * 4),
            "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10",
            *S.mm("r3", sym[pal_key]), call_text(),
        ]

    src = ["push {r4-r11, lr}", "mov r9, r0", "mov r10, r1", "mov r8, r2", *S.mm("r11", STATE_VA)]
    src += ["cmp r8, #0", "beq skip_bg"]
    src += rect(0, 0, VIEW_W, VIEW_H, V3.COL_BG)
    src += ["skip_bg:"]
    src += rect(0, 0, VIEW_W, V31.HDR_LINE_Y, V3.COL_BG)
    src += rect(V31.HDR_ACC_X, V31.HDR_ACC_Y, V31.HDR_ACC_W, V31.HDR_ACC_H, V3.COL_AMBER)
    src += rect(24, V31.HDR_LINE_Y, 816, 1, V3.COL_LINE)
    src += rect(V31.CNT_BOX_X, V31.CNT_BOX_Y, V31.CNT_BOX_W, V31.CNT_BOX_H, V3.COL_SEL)
    src += rect(0, V31.FTR_LINE_Y, VIEW_W, VIEW_H - V31.FTR_LINE_Y, V3.COL_BG)
    src += rect(24, V31.FTR_LINE_Y, 816, 1, V3.COL_LINE)
    src += rect(V31.CARD_X, V31.CARD_Y, V31.CARD_W, V31.CARD_H, V3.COL_CARD)
    src += rect(V31.CARD_X, V31.CARD_Y, V31.CARD_W, 3, V3.COL_AMBER)
    src += rect(V31.SB_X, V31.SB_Y, V31.SB_W, V31.SB_H, V3.COL_SB_TRACK)

    # Scrollbar thumb
    src += [
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #6", "beq sb6",
        "cmp r0, #7", "beq sb7",
        "cmp r0, #3", "beq sb_5r", "cmp r0, #4", "beq sb_5r",
        "ldr r0, [r11, #%d]" % V2.S_ROW, "movs r1, #57", "mul r0, r1", "movs r7, #62", "b sb_g",
        "sb_5r:", "ldr r0, [r11, #%d]" % V2.S_ROW, "movs r1, #69", "mul r0, r1", "movs r7, #71", "b sb_g",
        "sb7:",
        *S.mm("r0", PRE_SEL_VA), "ldr r0, [r0]",
        "movs r1, #26", "mul r0, r1", "movs r7, #48", "b sb_g",
        "sb6:",
        "ldrb r1, [r11, #%d]" % S_PICK_TGT_B, "cmp r1, #0", "bne sb6_l2",
        "ldr r0, [r11, #%d]" % V2.S_FILM, "b sb6_go",
        "sb6_l2:",
        "ldrb r0, [r11, #%d]" % S_LUT2_STR_B, "cmp r0, #0", "beq sb6_go",
        "ldrb r0, [r11, #%d]" % S_LUT2_FILM_B, "adds r0, #1",
        "sb6_go:", "movs r1, #12", "mul r0, r1", "movs r7, #48",
        "sb_g:",
        "adds r0, #%d" % V31.SB_Y, "mul r0, r10", *S.mm("r1", V31.SB_X * 4),
        "add r0, r0, r1", "add r5, r9, r0", *S.mm("r4", V3.COL_SB_THUMB),
        *band("sbt", V31.SB_W),
    ]

    # 1. Header title ('NOVA' on Home)
    src += [
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #7", "beq hdr_p7",
        "cmp r0, #6", "beq hdr_p6",
        *S.mm("r2", sym["hdr_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b hdr_go",
        "hdr_p6:",
        "ldrb r1, [r11, #%d]" % S_PICK_TGT_B, "cmp r1, #0", "beq hdr_p6n",
        *S.mm("r2", sym["hdr6_stk"]), "b hdr_go",
        "hdr_p6n:", *S.mm("r2", sym["hdr6"]), "b hdr_go",
        "hdr_p7:",
        "ldrb r1, [r11, #%d]" % S_PRE_RET_B, "cmp r1, #0", "beq hdr_p7n",
        *S.mm("r2", sym["hdr7_save"]), "b hdr_go",
        "hdr_p7n:", *S.mm("r2", sym["hdr7"]),
        "hdr_go:",
        *S.mm("r0", V31.HDR_TXT_Y), "mul r0, r10", *S.mm("r1", V31.HDR_TXT_X * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_white_bg"]),
        call_text(),
    ]

    # 2. Top-Bar Center: Pixel-exact '<主胶片>' or '<主胶片> + <叠加LUT>' or '原厂色彩'!
    src += [
        *S.mm("r0", V31.HDR_TXT_Y), "mul r0, r10", *S.mm("r1", 216 * 4),
        "add r0, r0, r1", "add r0, r9, r0",
        "ldr r1, [r11, #%d]" % V2.S_LUT_ON, "cmp r1, #0", "beq top_is_off",
        "ldr r1, [r11, #%d]" % V2.S_FILM, *S.mm("r2", sym["film_ptrs"]),
        "lsls r1, r1, #2", "ldr r2, [r2, r1]",
        "mov r1, r10", *S.mm("r3", sym["pal_amber_bg"]), call_text(),  # r0 = exact end dst ptr!
        "ldrb r1, [r11, #%d]" % S_LUT2_STR_B, "cmp r1, #0", "beq top_done",
        # Chain ' + ' in gray, then Layer-2 film name in amber!
        "mov r1, r10", *S.mm("r2", sym["top_plus"]), *S.mm("r3", sym["pal_gray_bg"]), call_text(),
        "ldrb r1, [r11, #%d]" % S_LUT2_FILM_B, *S.mm("r2", sym["film_ptrs"]),
        "lsls r1, r1, #2", "ldr r2, [r2, r1]",
        "mov r1, r10", *S.mm("r3", sym["pal_amber_bg"]), call_text(),
        "b top_done",
        "top_is_off:",
        "mov r1, r10", *S.mm("r2", sym["top_off"]), *S.mm("r3", sym["pal_gray_bg"]), call_text(),
        "top_done:",
    ]

    # 3. Counter pill
    src += [
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #6", "beq cnt_p6",
        "cmp r0, #7", "beq cnt_p7",
        "cmp r0, #3", "beq cnt_5", "cmp r0, #4", "beq cnt_5",
        "ldr r0, [r11, #%d]" % V2.S_ROW, *S.mm("r2", sym["cnt6_ptrs"]), "b cnt_ld",
        "cnt_5:", "ldr r0, [r11, #%d]" % V2.S_ROW, *S.mm("r2", sym["cnt5_ptrs"]), "b cnt_ld",
        "cnt_p7:",
        *S.mm("r0", PRE_SEL_VA), "ldr r0, [r0]",
        "cmp r0, #11", "bls cnt7_ok", "movs r0, #11",
        "cnt7_ok:", *S.mm("r2", sym["cnt12_ptrs"]), "b cnt_ld",
        "cnt_p6:",
        "ldrb r1, [r11, #%d]" % S_PICK_TGT_B, "cmp r1, #0", "bne cnt_25",
        "ldr r0, [r11, #%d]" % V2.S_FILM, *S.mm("r2", sym["cnt24_ptrs"]), "b cnt_ld",
        "cnt_25:",
        "ldrb r0, [r11, #%d]" % S_LUT2_STR_B, "cmp r0, #0", "beq cnt_25z",
        "ldrb r0, [r11, #%d]" % S_LUT2_FILM_B, "adds r0, #1",
        "cnt_25z:", *S.mm("r2", sym["cnt25_ptrs"]),
        "cnt_ld:", "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        *S.mm("r0", V31.HDR_TXT_Y), "mul r0, r10", *S.mm("r1", V31.CNT_TXT_X * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_amber_sel"]),
        call_text(),
    ]

    # 4. Footer Left (Key Hints) + Footer Right (Auto-Save Status: '自动保存中' / '已自动保存'!)
    src += [
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #0", "beq ftr_h", "cmp r0, #6", "beq ftr_p", "cmp r0, #7", "beq ftr_pr",
        *S.mm("r2", sym["ftr_sub"]), "b ftr_g",
        "ftr_h:", *S.mm("r2", sym["ftr_home"]), "b ftr_g",
        "ftr_p:", *S.mm("r2", sym["ftr_pick"]), "b ftr_g",
        "ftr_pr:",
        "ldrb r0, [r11, #%d]" % S_PRE_RET_B, "cmp r0, #0", "bne ftr_prs",
        *S.mm("r2", sym["ftr_pre"]), "b ftr_g",
        "ftr_prs:", *S.mm("r2", sym["ftr_pres"]),
        "ftr_g:",
        *S.mm("r0", V31.FTR_TXT_Y), "mul r0, r10", *S.mm("r1", V31.FTR_TXT_X * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", *S.mm("r3", sym["pal_gray_bg"]),
        call_text(),
        # Footer Right: Auto-Save status at X=716
        *S.mm("r0", BG_CFG_GEN_VA), "ldr r0, [r0]",
        *S.mm("r1", BG_SAVED_GEN_VA), "ldr r1, [r1]",
        "cmp r0, r1", "bne ftr_is_dirty",
        *S.mm("r2", sym["top_saved"]), *S.mm("r3", sym["pal_gray_bg"]), "b ftr_s_dr",
        "ftr_is_dirty:",
        *S.mm("r2", sym["top_dirty"]), *S.mm("r3", sym["pal_amber_bg"]),
        "ftr_s_dr:",
        *S.mm("r0", V31.FTR_TXT_Y), "mul r0, r10", *S.mm("r1", 716 * 4),
        "add r0, r0, r1", "add r0, r9, r0", "mov r1, r10", call_text(),
    ]

    # 5. Right Card: Dynamic Contextual Panel
    src += [
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #7", "beq rc_preset",
        "cmp r0, #6", "beq rc_film24",
        *S.mm("r2", sym["hlp_hdr"]), *draw_card_line(V31.CARD_Y + 18, "pal_amber_crd"),
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "ldr r1, [r11, #%d]" % V2.S_ROW,
        "movs r2, #12", "mul r1, r1, r2",
        "cmp r0, #0", "beq hp_0",
        "cmp r0, #1", "beq hp_1",
        "cmp r0, #2", "beq hp_2",
        "cmp r0, #3", "beq hp_3",
        "cmp r0, #4", "beq hp_4",
        *S.mm("r7", sym["hlp_tls"]), "add r7, r7, r1", "b hp_draw",
        "hp_0:", *S.mm("r7", sym["hlp_home"]), "add r7, r7, r1", "b hp_draw",
        "hp_1:", *S.mm("r7", sym["hlp_film"]), "add r7, r7, r1", "b hp_draw",
        "hp_2:", *S.mm("r7", sym["hlp_vid"]), "add r7, r7, r1", "b hp_draw",
        "hp_3:", *S.mm("r7", sym["hlp_ovl"]), "add r7, r7, r1", "b hp_draw",
        "hp_4:", *S.mm("r7", sym["hlp_exp"]), "add r7, r7, r1", "b hp_draw",
        # Page 6: 24-Film Style Card (or '关闭叠加' card when item 0 in Stack mode!)
        "rc_film24:",
        *S.mm("r2", sym["flm_hdr"]), *draw_card_line(V31.CARD_Y + 18, "pal_amber_crd"),
        "ldrb r0, [r11, #%d]" % S_PICK_TGT_B, "cmp r0, #0", "bne f24_l2",
        "ldr r1, [r11, #%d]" % V2.S_FILM, "b f24_go",
        "f24_l2:",
        "ldrb r0, [r11, #%d]" % S_LUT2_STR_B, "cmp r0, #0", "bne f24_l2v",
        *S.mm("r7", sym["hlp_stkn"]), "b hp_draw",
        "f24_l2v:", "ldrb r1, [r11, #%d]" % S_LUT2_FILM_B,
        "f24_go:", "movs r2, #12", "mul r1, r1, r2",
        *S.mm("r7", sym["hlp_f24"]), "add r7, r7, r1",
        "hp_draw:",
        "ldr r2, [r7, #0]", *draw_card_line(V31.CARD_Y + 72, "pal_white_crd"),
        "ldr r2, [r7, #4]", *draw_card_line(V31.CARD_Y + 114, "pal_white_crd"),
        "ldr r2, [r7, #8]", *draw_card_line(V31.CARD_Y + 156, "pal_gray_crd"),
        "ldr r0, [r11, #%d]" % V2.S_PAGE, "cmp r0, #5", "bne rc_done",
        "ldr r0, [r11, #%d]" % V2.S_ROW, "cmp r0, #4", "bne rc_done",
        "ldrb r0, [r11, #%d]" % S_EXT_LUTS_B, "cmp r0, #0", "beq ab_is_int",
        *S.mm("r2", sym["ab_ext"]), *draw_card_line(V31.CARD_Y + 210, "pal_amber_crd"), "b rc_done",
        "ab_is_int:",
        *S.mm("r2", sym["ab_int"]), *draw_card_line(V31.CARD_Y + 210, "pal_gray_crd"), "b rc_done",
        # Page 7: Dynamic Preset Inspector (or '+ 新增预设槽' help!)
        "rc_preset:",
        *S.mm("r2", sym["pre_hdr"]), *draw_card_line(V31.CARD_Y + 18, "pal_amber_crd"),
        *S.mm("r0", PRE_SEL_VA), "ldr r0, [r0]",
        *S.mm("r1", PRE_CAP_VA), "ldr r1, [r1]",
        "cmp r0, r1", "blo rc_pre_slot",
        # Highlighted '+ 新增预设槽'!
        *S.mm("r2", sym["pi_add1"]), *draw_card_line(V31.CARD_Y + 72, "pal_white_crd"),
        *S.mm("r2", sym["pi_add2"]), *draw_card_line(V31.CARD_Y + 114, "pal_gray_crd"),
        *S.mm("r2", sym["pi_add3"]), *draw_card_line(V31.CARD_Y + 162, "pal_amber_crd"),
        "b rc_done",
        "rc_pre_slot:",
        "lsls r0, r0, #3", *S.mm("r7", PRESETS_VA), "add r7, r7, r0",
        "ldr r1, [r7, #4]", "tst r1, #0x01000000", "bne rc_pre_occ",
        *S.mm("r2", sym["pi_empty"]), *draw_card_line(V31.CARD_Y + 72, "pal_gray_crd"),
        "ldrb r0, [r11, #%d]" % S_PRE_RET_B, "cmp r0, #0", "bne rc_pre_es",
        *S.mm("r2", sym["pi_e_l2"]), *draw_card_line(V31.CARD_Y + 118, "pal_white_crd"),
        *S.mm("r2", sym["pi_e_l3"]), *draw_card_line(V31.CARD_Y + 158, "pal_gray_crd"),
        "b rc_done",
        "rc_pre_es:",
        *S.mm("r2", sym["pi_s_l2"]), *draw_card_line(V31.CARD_Y + 118, "pal_amber_crd"),
        *S.mm("r2", sym["pi_s_l3"]), *draw_card_line(V31.CARD_Y + 158, "pal_gray_crd"),
        "b rc_done",
        "rc_pre_occ:",
        "ldr r0, [r7, #0]", "tst r0, #1", "beq rpo_off",
        "ubfx r1, r0, #8, #8", *S.mm("r2", sym["film_ptrs"]), "lsls r1, r1, #2", "ldr r2, [r2, r1]",
        *draw_card_line(V31.CARD_Y + 64, "pal_amber_crd"),
        *S.mm("r2", sym["pi_mstr"]), *draw_card_line(V31.CARD_Y + 100, "pal_gray_crd"),
        "ldr r0, [r7, #0]", "ubfx r1, r0, #16, #8",
        *S.mm("r2", sym["str_ptrs"]), "lsls r1, r1, #2", "ldr r2, [r2, r1]",
        *draw_card_line(V31.CARD_Y + 100, "pal_white_crd", V31.CARD_TX + 96),
        "b rpo_l2",
        "rpo_off:",
        *S.mm("r2", sym["pi_off"]), *draw_card_line(V31.CARD_Y + 64, "pal_gray_crd"),
        "rpo_l2:",
        "ldr r1, [r7, #4]", "ubfx r1, r1, #0, #8", "cmp r1, #0", "beq rpo_l2off",
        "ldr r0, [r7, #0]", "ubfx r1, r0, #24, #8",
        *S.mm("r2", sym["film_ptrs"]), "lsls r1, r1, #2", "ldr r2, [r2, r1]",
        *draw_card_line(V31.CARD_Y + 146, "pal_amber_crd"),
        *S.mm("r2", sym["pi_sstr"]), *draw_card_line(V31.CARD_Y + 182, "pal_gray_crd"),
        "ldr r1, [r7, #4]", "ubfx r1, r1, #0, #8",
        *S.mm("r2", sym["str_ptrs"]), "lsls r1, r1, #2", "ldr r2, [r2, r1]",
        *draw_card_line(V31.CARD_Y + 182, "pal_white_crd", V31.CARD_TX + 120),
        "b rpo_vid",
        "rpo_l2off:",
        *S.mm("r2", sym["pi_l2off"]), *draw_card_line(V31.CARD_Y + 146, "pal_gray_crd"),
        "rpo_vid:",
        "ldr r1, [r7, #4]", "ubfx r1, r1, #16, #8", "cmp r1, #0", "beq rpo_vu0",
        *S.mm("r2", sym["pi_vu1"]), *draw_card_line(V31.CARD_Y + 228, "pal_white_crd"), "b rpo_act",
        "rpo_vu0:",
        *S.mm("r2", sym["pi_vu0"]), *draw_card_line(V31.CARD_Y + 228, "pal_gray_crd"),
        "rpo_act:",
        "ldrb r0, [r11, #%d]" % S_PRE_RET_B, "cmp r0, #0", "bne rpo_as",
        *S.mm("r2", sym["pi_go_l"]), *draw_card_line(V31.CARD_Y + 276, "pal_amber_crd"), "b rc_done",
        "rpo_as:",
        *S.mm("r2", sym["pi_go_s"]), *draw_card_line(V31.CARD_Y + 276, "pal_amber_crd"),
        "rc_done:",
    ]

    # 6. Left list rows
    src += [
        "movs r8, #0",
        "rlp:",
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #6", "beq cs6",
        "cmp r0, #7", "beq cs7",
        "ldr r1, [r11, #%d]" % V2.S_ROW, "cmp r8, r1", "beq rs_sel", "b rs_bg",
        "cs7:",
        *S.mm("r1", PRE_SCROLL_VA), "ldr r1, [r1]", "add r1, r1, r8",
        *S.mm("r2", PRE_SEL_VA), "ldr r2, [r2]", "cmp r1, r2", "beq rs_sel", "b rs_bg",
        "cs6:",
        "ldr r1, [r11, #%d]" % V2.S_SCROLL, "add r1, r1, r8",
        "ldrb r2, [r11, #%d]" % S_PICK_TGT_B, "cmp r2, #0", "bne cs6_l2",
        "ldr r2, [r11, #%d]" % V2.S_FILM, "b cs6_cmp",
        "cs6_l2:",
        "ldrb r2, [r11, #%d]" % S_LUT2_STR_B, "cmp r2, #0", "beq cs6_cmp",
        "ldrb r2, [r11, #%d]" % S_LUT2_FILM_B, "adds r2, #1",
        "cs6_cmp:", "cmp r1, r2", "beq rs_sel",
        "rs_bg:", *S.mm("r4", V3.COL_BG), "b rbg_go",
        "rs_sel:", *S.mm("r4", V3.COL_SEL),
        "rbg_go:",
        "mov r0, r8", "movs r1, #%d" % V31.ROW_DY, "mul r0, r1", "adds r0, #%d" % V31.LIST_Y0,
        "mul r0, r10", *S.mm("r1", V31.LIST_X * 4), "add r0, r0, r1", "add r5, r9, r0",
        "movs r7, #%d" % V31.ROW_H,
        *band("rb", V31.LIST_W),
        *S.mm("r4", V3.COL_LINE), "movs r7, #1",
        *band("rl", V31.LIST_W),
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #6", "beq ac6",
        "cmp r0, #7", "beq ac7",
        "ldr r1, [r11, #%d]" % V2.S_ROW, "cmp r8, r1", "bne no_acc", "b do_acc",
        "ac7:",
        *S.mm("r1", PRE_SCROLL_VA), "ldr r1, [r1]", "add r1, r1, r8",
        *S.mm("r2", PRE_SEL_VA), "ldr r2, [r2]", "cmp r1, r2", "bne no_acc", "b do_acc",
        "ac6:",
        "ldr r1, [r11, #%d]" % V2.S_SCROLL, "add r1, r1, r8",
        "ldrb r2, [r11, #%d]" % S_PICK_TGT_B, "cmp r2, #0", "bne ac6_l2",
        "ldr r2, [r11, #%d]" % V2.S_FILM, "b ac6_cmp",
        "ac6_l2:",
        "ldrb r2, [r11, #%d]" % S_LUT2_STR_B, "cmp r2, #0", "beq ac6_cmp",
        "ldrb r2, [r11, #%d]" % S_LUT2_FILM_B, "adds r2, #1",
        "ac6_cmp:", "cmp r1, r2", "bne no_acc",
        "do_acc:",
        "mov r0, r8", "movs r1, #%d" % V31.ROW_DY, "mul r0, r1", "adds r0, #%d" % V31.LIST_Y0,
        "mul r0, r10", *S.mm("r1", V31.LIST_X * 4), "add r0, r0, r1", "add r5, r9, r0",
        *S.mm("r4", V3.COL_AMBER), "movs r7, #%d" % V31.ROW_H,
        *band("ra", V31.ACC_W),
        *S.mm("r3", sym["pal_white_sel"]), "b lbl_go",
        "no_acc:",
        *S.mm("r3", sym["pal_white_bg"]),
        "lbl_go:",
        "mov r0, r8", "movs r1, #%d" % V31.ROW_DY, "mul r0, r1", "adds r0, #%d" % (V31.LIST_Y0 + 16),
        "mul r6, r0, r10",
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #0", "beq s0", "cmp r0, #1", "beq s1", "cmp r0, #2", "beq s2",
        "cmp r0, #3", "beq s3", "cmp r0, #4", "beq s4", "cmp r0, #5", "beq s5",
        "cmp r0, #7", "beq s7",
        # Page 6 label: 24-item film_ptrs OR 25-item stk_ptrs!
        "ldr r1, [r11, #%d]" % V2.S_SCROLL, "add r1, r1, r8",
        "ldrb r2, [r11, #%d]" % S_PICK_TGT_B, "cmp r2, #0", "bne s6_stk",
        *S.mm("r2", sym["film_ptrs"]), "lsls r1, r1, #2", "ldr r2, [r2, r1]", "b dr_lbl",
        "s6_stk:",
        *S.mm("r2", sym["stk_ptrs"]), "lsls r1, r1, #2", "ldr r2, [r2, r1]", "b dr_lbl",
        "s0:", *S.mm("r2", sym["home_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]", "b dr_lbl",
        "s1:", *S.mm("r2", sym["film_row_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]", "b dr_lbl",
        "s2:", *S.mm("r2", sym["vid_row_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]", "b dr_lbl",
        "s3:", *S.mm("r2", sym["ovl_row_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]", "b dr_lbl",
        "s4:", *S.mm("r2", sym["exp_row_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]", "b dr_lbl",
        "s5:", *S.mm("r2", sym["tls_row_ptrs"]), "lsls r1, r8, #2", "ldr r2, [r2, r1]", "b dr_lbl",
        # Page 7 label: slot index = PRE_SCROLL_VA + r8; if == PRE_CAP_VA -> '+ 新增预设槽' (amber!)
        "s7:",
        *S.mm("r1", PRE_SCROLL_VA), "ldr r1, [r1]", "add r1, r1, r8",
        *S.mm("r2", PRE_CAP_VA), "ldr r2, [r2]",
        "cmp r1, r2", "blo s7_slot",
        *S.mm("r2", sym["add_slot"]),
        *S.mm("r1", PRE_SEL_VA), "ldr r1, [r1]", *S.mm("r0", PRE_SCROLL_VA), "ldr r0, [r0]",
        "add r0, r0, r8", "cmp r0, r1", "beq s7_as",
        *S.mm("r3", sym["pal_amber_bg"]), "b dr_lbl",
        "s7_as:", *S.mm("r3", sym["pal_amber_sel"]), "b dr_lbl",
        "s7_slot:",
        *S.mm("r2", sym["pre_row_ptrs"]), "lsls r1, r1, #2", "ldr r2, [r2, r1]",
        "dr_lbl:",
        *S.mm("r1", V31.TXT_X * 4), "add r0, r6, r1", "add r0, r9, r0",
        "mov r1, r10", call_text(),
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #0", "beq w_chev",
        "cmp r0, #1", "beq w_film",
        "cmp r0, #2", "beq w_vid",
        "cmp r0, #3", "beq w_ovl",
        "cmp r0, #5", "beq w_tls",
        "cmp r0, #6", "beq nr",
        "cmp r0, #7", "beq w_pre",
        "cmp r8, #4", "beq nr",
        *S.mm("r2", sym["soon"]), "b dr_val_gray",
        "w_chev:",
        *S.mm("r2", sym["chev"]),
        *S.mm("r1", V31.CHEV_X * 4), "add r0, r6, r1", "add r0, r9, r0",
        "mov r1, r10", *S.mm("r3", sym["pal_gray_bg"]), call_text(), "b nr",
        "w_pre:",
        *S.mm("r0", PRE_SCROLL_VA), "ldr r0, [r0]", "add r0, r0, r8",
        *S.mm("r1", PRE_CAP_VA), "ldr r1, [r1]", "cmp r0, r1", "bhs nr",  # no right-value on '+ 新增预设槽'
        "lsls r0, r0, #3", *S.mm("r1", PRESETS_VA), "add r1, r1, r0",
        "ldr r0, [r1, #4]", "tst r0, #0x01000000", "bne wp_occ",
        *S.mm("r2", sym["empty_slot"]), "b dr_val_gray",
        "wp_occ:",
        "ldr r2, [r1, #0]", "tst r2, #1", "beq wp_vid",
        "ubfx r0, r2, #8, #8", *S.mm("r2", sym["film_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "wp_vid:",
        *S.mm("r2", sym["r0"]), "b dr_val_gray",
        "w_film:",
        "cmp r8, #0", "beq wf_tog", "cmp r8, #1", "beq wf_f",
        "cmp r8, #2", "beq wf_s", "cmp r8, #3", "beq wf_l2", "cmp r8, #5", "beq w_chev",
        "ldrb r0, [r11, #%d]" % S_LUT2_STR_B, *S.mm("r2", sym["str_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        "ldrb r0, [r11, #%d]" % S_LUT2_STR_B, "cmp r0, #0", "beq dr_val_gray", "b dr_val_amb",
        "wf_tog:", "ldr r2, [r11, #%d]" % V2.S_LUT_ON, "b dr_tog",
        "wf_f:", "ldr r0, [r11, #%d]" % V2.S_FILM, *S.mm("r2", sym["film_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "wf_s:", "ldr r0, [r11, #%d]" % V2.S_STRENGTH, *S.mm("r2", sym["str_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        # Row 3 ('叠加 LUT'): show gray '已关闭' when S_LUT2_STR_B == 0!
        "wf_l2:",
        "ldrb r0, [r11, #%d]" % S_LUT2_STR_B, "cmp r0, #0", "bne wf_l2_on",
        *S.mm("r2", sym["st_off"]), "b dr_val_gray",
        "wf_l2_on:",
        "ldrb r0, [r11, #%d]" % S_LUT2_FILM_B, *S.mm("r2", sym["film_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "w_vid:",
        "cmp r8, #0", "beq wv_r", "cmp r8, #1", "beq wv_tog", "cmp r8, #5", "beq w_chev",
        *S.mm("r2", sym["soon"]), "b dr_val_gray",
        "wv_r:", *S.mm("r2", sym["r0"]), "b dr_val_gray",
        "wv_tog:", "ldr r2, [r11, #%d]" % V2.S_VID_UNLIM, "b dr_tog",
        "w_ovl:",
        "cmp r8, #0", "beq wo_g", "cmp r8, #1", "beq wo_s", "cmp r8, #4", "beq nr",
        *S.mm("r2", sym["soon"]), "b dr_val_gray",
        "wo_g:", "ldrb r0, [r11, #%d]" % S_OVL_GUIDE_B, *S.mm("r2", sym["guide_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        "ldrb r0, [r11, #%d]" % S_OVL_GUIDE_B, "cmp r0, #0", "beq dr_val_gray", "b dr_val_amb",
        "wo_s:", "ldrb r0, [r11, #%d]" % S_OVL_SAFE_B, *S.mm("r2", sym["safe_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]",
        "ldrb r0, [r11, #%d]" % S_OVL_SAFE_B, "cmp r0, #0", "beq dr_val_gray", "b dr_val_amb",
        "w_tls:",
        "cmp r8, #0", "beq wt0", "cmp r8, #1", "beq wt1", "cmp r8, #2", "beq wt2",
        "cmp r8, #4", "beq wt4", "cmp r8, #5", "beq nr",
        *S.mm("r2", sym["soon"]), "b dr_val_gray",
        "wt0:", "ldr r0, [r11, #%d]" % S_TRIG, *S.mm("r2", sym["trig_ptrs"]), "lsls r0, r0, #2", "ldr r2, [r2, r0]", "b dr_val_amb",
        "wt1:",
        "ldrb r0, [r11, #%d]" % S_TEST_STEP_B, "cmp r0, #0", "beq wt1_off",
        *S.mm("r2", sym["st_on"]), "b dr_val_amb",
        "wt1_off:", *S.mm("r2", sym["st_off"]), "b dr_val_gray",
        "wt2:", *S.mm("r2", sym["rst_go"]), "b dr_val_amb",
        "wt4:", *S.mm("r2", sym["about_v"]), "b dr_val_gray",
        "dr_tog:",
        "mov r0, r8", "movs r1, #%d" % V31.ROW_DY, "mul r0, r1",
        "adds r0, #%d" % (V31.LIST_Y0 + V31.TOG_Y_OFF), "mul r0, r10",
        *S.mm("r1", V31.TOG_X * 4), "add r0, r0, r1", "add r0, r9, r0",
        "mov r1, r10",
    ]
    bl_targets.append(TOGGLE_VA)
    src += [
        f"bl #{TOGGLE_VA:#x}", "b nr",
        "dr_val_amb:",
        "ldr r0, [r11, #%d]" % V2.S_PAGE, "cmp r0, #7", "beq dva_p7",
        "ldr r1, [r11, #%d]" % V2.S_ROW, "cmp r8, r1", "bne dva_bg", "b dva_sel",
        "dva_p7:",
        *S.mm("r0", PRE_SCROLL_VA), "ldr r0, [r0]", "add r0, r0, r8",
        *S.mm("r1", PRE_SEL_VA), "ldr r1, [r1]", "cmp r0, r1", "bne dva_bg",
        "dva_sel:", *S.mm("r3", sym["pal_amber_sel"]), "b dva_go",
        "dva_bg:", *S.mm("r3", sym["pal_amber_bg"]),
        "dva_go:",
        *S.mm("r1", V31.VAL_X * 4), "add r0, r6, r1", "add r0, r9, r0",
        "mov r1, r10", call_text(), "b nr",
        "dr_val_gray:",
        "ldr r0, [r11, #%d]" % V2.S_PAGE, "cmp r0, #7", "beq dvg_p7",
        "ldr r1, [r11, #%d]" % V2.S_ROW, "cmp r8, r1", "bne dvg_bg", "b dvg_sel",
        "dvg_p7:",
        *S.mm("r0", PRE_SCROLL_VA), "ldr r0, [r0]", "add r0, r0, r8",
        *S.mm("r1", PRE_SEL_VA), "ldr r1, [r1]", "cmp r0, r1", "bne dvg_bg",
        "dvg_sel:", *S.mm("r3", sym["pal_gray_sel"]), "b dvg_go",
        "dvg_bg:", *S.mm("r3", sym["pal_gray_bg"]),
        "dvg_go:",
        *S.mm("r1", V31.VAL_X * 4), "add r0, r6, r1", "add r0, r9, r0",
        "mov r1, r10", call_text(),
        "nr:",
        "adds r8, #1",
        "ldr r0, [r11, #%d]" % V2.S_PAGE,
        "cmp r0, #3", "beq lim5", "cmp r0, #4", "beq lim5",
        "cmp r8, #6", "blt rlp", "b dr_done",
        "lim5:", "cmp r8, #5", "blt rlp",
    ]
    src += rect(V31.LIST_X, V31.LIST_Y0 + 5 * V31.ROW_DY, V31.LIST_W, V31.ROW_H + 2, V3.COL_BG)
    src += ["dr_done:", "pop {r4-r11, pc}"]
    return S.fix_external_bls(S.assemble(src, DRAW_VA, "draw_v73"), DRAW_VA, bl_targets)


def build_installer_v73(new_key: int, new_fb: int, new_live: int, new_still: int, new_vis: int) -> bytes:
    """v7.3 Installer: initializes 12-slot PRESETS_VA + PRE_CAP_VA=6, restores 120 B v5 G95CFG.BIN."""
    src = [
        "push {r4-r11, lr}", "sub sp, #0x20",
        *S.mm("r5", STATE_VA),
        "ldr r0, [r5, #%d]" % V2.S_MAGIC, *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "beq warm",
        "mov r0, r5", "movs r1, #0", *S.mm("r2", STATE_BYTES),
        "zlp:", "str r1, [r0], #4", "subs r2, #4", "bne zlp",
        # Zero 12-slot preset store & default PRE_CAP_VA = 6
        *S.mm("r0", PRESETS_VA), "movs r1, #0", "movs r2, #96",
        "zpr:", "str r1, [r0], #4", "subs r2, #4", "bne zpr",
        *S.mm("r0", PRE_CAP_VA), "movs r1, #6", "str r1, [r0]",
        "movs r1, #0",
        *S.mm("r0", PRE_SCROLL_VA), "str r1, [r0]",
        *S.mm("r0", PRE_SEL_VA), "str r1, [r0]",
        *S.mm("r0", STATE_MAGIC), "str r0, [r5, #%d]" % V2.S_MAGIC,
        "movs r0, #10", "str r0, [r5, #%d]" % V2.S_STRENGTH,
        "movs r0, #1", "str r0, [r5, #%d]" % V2.S_LUT_VER,
        "movs r0, #0", "str r0, [r5, #%d]" % S_TRIG, "str r0, [r5, #%d]" % V2.S_VID_RATE,
        "strb r0, [r5, #%d]" % S_LUT2_FILM_B, "strb r0, [r5, #%d]" % S_LUT2_STR_B,
        "strb r0, [r5, #%d]" % S_OVL_GUIDE_B, "strb r0, [r5, #%d]" % S_OVL_SAFE_B,
        *S.mm("r1", BG_LAST_KEY_VA), "str r0, [r1]",
        *S.mm("r1", BG_CFG_GEN_VA), "str r0, [r1]",
        *S.mm("r1", BG_SAVED_GEN_VA), "str r0, [r1]",
        *S.mm("r1", BG_UI_REQ_GEN_VA), "str r0, [r1]",
        *S.mm("r1", BG_UI_SEEN_GEN_VA), "str r0, [r1]",
        f"bl #{LUT_READ_VA:#x}",
        f"bl #{CFG_READ_VA:#x}",
        "cmp r0, #0", "beq st_ap",
        *S.mm("r4", LOWBUF),
        "ldr r0, [r4, #0]", *S.mm("r1", CFG_MAGIC), "cmp r0, r1", "bne st_ap",
        "ldr r0, [r4, #4]", "ldr r2, [r4, #8]",
        "eor r1, r0, r2", *S.mm("r3", CFG_XOR), "eor r1, r1, r3",
        "ldr r3, [r4, #12]", "cmp r1, r3", "bne st_ap",
        "and r1, r0, #1", "str r1, [r5, #%d]" % V2.S_LUT_ON,
        "ubfx r1, r0, #8, #8", "cmp r1, #24", "bhs cf1", "str r1, [r5, #%d]" % V2.S_FILM,
        "cf1:",
        "ubfx r1, r0, #16, #8", "cmp r1, #1", "blo cf2", "cmp r1, #10", "bhi cf2",
        "str r1, [r5, #%d]" % V2.S_STRENGTH,
        "cf2:",
        "ubfx r1, r0, #24, #8", "cmp r1, #24", "bhs cf3", "strb r1, [r5, #%d]" % S_LUT2_FILM_B,
        "cf3:",
        "ubfx r1, r2, #0, #8", "cmp r1, #10", "bhi cf4", "strb r1, [r5, #%d]" % S_LUT2_STR_B,
        "cf4:",
        "ubfx r1, r2, #8, #4", "cmp r1, #4", "bhs cf4b", "strb r1, [r5, #%d]" % S_OVL_GUIDE_B,
        "cf4b:",
        "ubfx r1, r2, #12, #1", "strb r1, [r5, #%d]" % S_OVL_SAFE_B,
        "movs r1, #0", "str r1, [r5, #%d]" % V2.S_VID_RATE,
        "ubfx r1, r2, #16, #8", "and r1, r1, #1", "str r1, [r5, #%d]" % V2.S_VID_UNLIM,
        "ubfx r1, r2, #24, #8", "cmp r1, #3", "bhs cf5", "str r1, [r5, #%d]" % S_TRIG,
        "cf5:",
        "ldr r1, [r4, #16]", "cmp r1, #%d" % CFG_VER, "bne st_ap",
        "ldr r1, [r4, #20]", "cmp r1, #6", "blo cf6", "cmp r1, #12", "bhi cf6",
        *S.mm("r0", PRE_CAP_VA), "str r1, [r0]",
        "cf6:",
        "add r6, r4, #24", *S.mm("r7", PRESETS_VA), "movs r0, #24",
        "ld_pr:", "ldr r1, [r6], #4", "str r1, [r7], #4", "subs r0, #1", "bne ld_pr",
        "st_ap:",
        f"bl #{VID_APPLY_VA:#x}", "b st_go",
        "warm:",
        "st_go:",
        "ldr r0, [r5, #%d]" % V2.S_SERIAL, "adds r0, #1", "str r0, [r5, #%d]" % V2.S_SERIAL,
        *S.mm("r4", KEY_SITE), "ldr r8, [r4]", "str r8, [r5, #%d]" % V2.S_KEY_SITE, "movs r7, #0",
        *S.mm("r1", KEY_ORIG), "cmp r8, r1", "bne h1", *S.mm("r1", new_key), "str r1, [r4]", "movs r7, #1",
        "h1:", "str r7, [r5, #%d]" % V2.S_KEY_INST,
        *S.mm("r4", FUNNEL_SITE), "ldr r8, [r4]", "str r8, [r5, #%d]" % V2.S_FB_SITE, "movs r7, #0",
        *S.mm("r1", FUNNEL_ORIG), "cmp r8, r1", "bne h2", *S.mm("r1", new_fb), "str r1, [r4]", "movs r7, #1",
        "h2:", "str r7, [r5, #%d]" % V2.S_FB_INST,
        *S.mm("r4", LIVE_HOOK), "ldr r8, [r4]", "str r8, [r5, #%d]" % V2.S_LIVE_SITE, "movs r7, #0",
        *S.mm("r1", LIVE_ORIG), "cmp r8, r1", "bne h3", *S.mm("r1", new_live), "str r1, [r4]", "movs r7, #1",
        "h3:", "str r7, [r5, #%d]" % V2.S_LIVE_INST,
        *S.mm("r4", STILL_HOOK), "ldr r8, [r4]", "str r8, [r5, #%d]" % V2.S_STILL_SITE, "movs r7, #0",
        *S.mm("r1", STILL_ORIG), "cmp r8, r1", "bne h4", *S.mm("r1", new_still), "str r1, [r4]", "movs r7, #1",
        "h4:", "str r7, [r5, #%d]" % V2.S_STILL_INST,
        *S.mm("r4", VIS_SITE), "ldr r8, [r4]",
        *S.mm("r1", VIS_ORIG), "cmp r8, r1", "bne h5", *S.mm("r1", new_vis), "str r1, [r4]",
        "h5:",
        f"bl #{SYNC_VA:#x}",
        *S.mm("r6", BG_TASK_ID_VA),
        "ldr r0, [r6]",
        "cmp r0, #1", "blt bg_spawn",
        *S.mm("r1", 512), "cmp r0, r1", "bgt bg_spawn",
        "subs r0, #1",
        *S.mm("r1", TASK_PTR_ARR),
        "ldr.w r1, [r1, r0, lsl #2]",
        "cmp r1, #0", "beq bg_spawn",
        "ldr r2, [r1, #0]", *S.mm("r3", THRD_MAGIC), "cmp r2, r3", "bne bg_spawn",
        "ldr.w r2, [r1, #0xd8]", *S.mm("r3", BG_TASK_VA | 1), "cmp r2, r3", "beq bg_keep",
        "bg_spawn:",
        *S.mm("r0", BG_CTSK_VA),
        "movs r1, #2", "str r1, [r0, #0]",
        "movs r1, #0", "str r1, [r0, #4]",
        *S.mm("r1", BG_TASK_VA | 1), "str r1, [r0, #8]",
        "movs r1, #150", "str r1, [r0, #12]",
        *S.mm("r1", BG_STACK_SIZE), "str r1, [r0, #16]",
        *S.mm("r1", BG_STACK_VA), "str r1, [r0, #20]",
        *S.mm("r12", ACRE_TSK), "blx r12",
        "str r0, [r6]",
        "bg_keep:",
        "ldr r0, [r6]", "str r0, [r5, #%d]" % S_BG_TID,
        *S.mm("r4", LOWBUF), "mov r6, r5", "mov r7, r4", "movs r0, #%d" % (STATE_BYTES // 4),
        "cl:", "ldr r1, [r6], #4", "str r1, [r7], #4", "subs r0, #1", "bne cl",
        "mov r0, r4", "movs r1, #%d" % STATE_BYTES, *S.mm("r2", PATH_LOG_VA),
        f"bl #{FS_WRITE_VA:#x}",
        "add sp, #0x20", "pop {r4-r11, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, INST_VA, "installer_v73"), INST_VA,
        [LUT_READ_VA, CFG_READ_VA, VID_APPLY_VA, SYNC_VA, FS_WRITE_VA])


def build_bg_task_v73() -> bytes:
    """Lock-Free Background Auto-Save Task (v7.3): writes 120 B v5 G95CFG.BIN (with pre_cap + 12 presets)."""
    src = [
        "push {r4-r8, lr}",
        *S.mm("r5", STATE_VA),
        "bg_loop:",
        "movs r0, #250",
        *S.mm("r12", DLY_TSK), "blx r12",
        "ldr r0, [r5, #%d]" % V2.S_MAGIC, *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "bne bg_loop",
        "ldr r0, [r5, #%d]" % S_BG_TICKS, "adds r0, #1", "str r0, [r5, #%d]" % S_BG_TICKS,
        *S.mm("r0", BG_CFG_GEN_VA), "ldr r8, [r0]",
        *S.mm("r1", BG_SAVED_GEN_VA), "ldr r1, [r1]",
        "cmp r8, r1", "beq bg_loop",
        "ldr r1, [r5, #%d]" % V2.S_SCANS,
        *S.mm("r2", BG_LAST_KEY_VA), "ldr r2, [r2]",
        "subs r1, r1, r2", "cmp r1, #35", "blo bg_loop",
        "movs r0, #0", *S.mm("r12", CARD_PRESENT_FN), "blx r12",
        "cmp r0, #1", "bne bg_loop",
        "ldr r0, [r5, #%d]" % V2.S_LUT_ON,
        "ldr r1, [r5, #%d]" % V2.S_FILM, "orr r0, r0, r1, lsl #8",
        "ldr r1, [r5, #%d]" % V2.S_STRENGTH, "orr r0, r0, r1, lsl #16",
        "ldrb r1, [r5, #%d]" % S_LUT2_FILM_B, "orr r0, r0, r1, lsl #24",
        "ldrb r2, [r5, #%d]" % S_LUT2_STR_B,
        "ldrb r1, [r5, #%d]" % S_OVL_GUIDE_B, "orr r2, r2, r1, lsl #8",
        "ldrb r1, [r5, #%d]" % S_OVL_SAFE_B, "orr r2, r2, r1, lsl #12",
        "ldr r1, [r5, #%d]" % V2.S_VID_UNLIM, "orr r2, r2, r1, lsl #16",
        "ldr r1, [r5, #%d]" % S_TRIG, "orr r2, r2, r1, lsl #24",
        *S.mm("r4", LOWBUF),
        *S.mm("r1", CFG_MAGIC), "str r1, [r4, #0]",
        "str r0, [r4, #4]", "str r2, [r4, #8]",
        "eor r0, r0, r2", *S.mm("r1", CFG_XOR), "eor r0, r0, r1", "str r0, [r4, #12]",
        "movs r0, #%d" % CFG_VER, "str r0, [r4, #16]",
        *S.mm("r0", PRE_CAP_VA), "ldr r0, [r0]", "str r0, [r4, #20]",
        *S.mm("r6", PRESETS_VA), "add r7, r4, #24", "movs r0, #24",
        "bg_cp:", "ldr r1, [r6], #4", "str r1, [r7], #4", "subs r0, #1", "bne bg_cp",
        "mov r0, r4", "movs r1, #%d" % CFG_BYTES, *S.mm("r2", PATH_CFG_VA),
        f"bl #{FS_WRITE_VA:#x}",
        *S.mm("r0", BG_SAVED_GEN_VA), "str r8, [r0]",
        "ldr r0, [r5, #%d]" % V2.S_CFG_SAVED, "adds r0, #1", "str r0, [r5, #%d]" % V2.S_CFG_SAVED,
        "ldr r0, [r5, #%d]" % S_BG_SAVES, "adds r0, #1", "str r0, [r5, #%d]" % S_BG_SAVES,
        *S.mm("r0", BG_SAVES_VA), "ldr r1, [r0]", "adds r1, #1", "str r1, [r0]",
        *S.mm("r0", BG_UI_REQ_GEN_VA), "ldr r1, [r0]", "adds r1, #1", "str r1, [r0]",
        "b bg_loop",
    ]
    return S.fix_external_bls(S.assemble(src, BG_TASK_VA, "bg_task_v73"), BG_TASK_VA, [FS_WRITE_VA])


def build_key_stub_v73() -> bytes:
    """v7.3 Key Handler:
    - Page 6 in Stack mode (S_PICK_TGT_B == 1): 25 items (0 = 关闭叠加 -> S_LUT2_STR_B=0; 1..24 = Film 0..23)!
    - Page 7 (我的预设 / 保存预设): scrollable 6..12 slots + '+ 新增预设槽' row expands PRE_CAP_VA up to 12!
    """
    def bump_cfg_gen() -> list[str]:
        return [*S.mm("r6", BG_CFG_GEN_VA), "ldr r7, [r6]", "adds r7, #1", "str r7, [r6]"]

    src = [
        "push {r0-r7, lr}",
        f"bl #{KEY_TARGET:#x}",
        *S.mm("r3", STATE_VA),
        "ldr r0, [r3, #%d]" % V2.S_MAGIC, *S.mm("r1", STATE_MAGIC), "cmp r0, r1", "bne ks_done",
        "ldr r0, [r3, #%d]" % V2.S_SCANS, "adds r0, #1", "str r0, [r3, #%d]" % V2.S_SCANS,
        *S.mm("r4", KEY_STATE),
        "ldr r0, [r4, #0x00]",
        "ldr r2, [r3, #%d]" % S_PREV_RAW,
        "bic r5, r0, r2",
        "str r0, [r3, #%d]" % S_PREV_RAW,
        "ldr r1, [r3, #%d]" % V2.S_FLAGS,
        "tst r1, #1", "beq chk_pb_close",
        "ldr r2, [r4, #0x30]", *S.mm("r6", SW30_MASK), "and r2, r2, r6",
        "ldr r6, [r3, #%d]" % V2.S_SW30, "cmp r2, r6", "beq chk_pb_close",
        "bic r1, r1, #0x65", "str r1, [r3, #%d]" % V2.S_FLAGS,
        *S.mm("r6", GUARD_VA), "movs r2, #0", "str r2, [r6]",
        f"bl #{ERASE_VA:#x}", "b ks_done",
        "chk_pb_close:",
        "tst r5, #0x200", "beq chk_open",
        "tst r1, #1", "beq chk_open",
        "bic r1, r1, #0x65", "str r1, [r3, #%d]" % V2.S_FLAGS,
        *S.mm("r6", GUARD_VA), "movs r2, #0", "str r2, [r6]",
        f"bl #{ERASE_VA:#x}",
        f"bl #{VIS_REAP_VA:#x}", "b ks_done",
        "chk_open:",
        "tst r1, #1", "bne is_open",
        "tst r1, #4", "beq cl_trig",
        *S.mm("r2", MUTE_MASK), "tst r0, r2", "bne do_mt",
        "bic r1, r1, #4", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "cl_trig:",
        "ldr r2, [r3, #%d]" % S_TRIG,
        "cmp r2, #1", "beq tr_disp", "cmp r2, #2", "beq tr_afae",
        "movs r7, #0x10", "b tr_ok",
        "tr_disp:", "movs r7, #0x40", "b tr_ok",
        "tr_afae:", *S.mm("r7", 0x400),
        "tr_ok:",
        "tst r0, r7", "beq tr_rel",
        "mrs r6, cpsr", "cpsid i",
        "ldr r2, [r4, #0x00]", "bic r2, r2, r7", "str r2, [r4, #0x00]",
        "ldr r2, [r4, #0x04]", "bic r2, r2, r7", "str r2, [r4, #0x04]",
        "ldr r2, [r4, #0x08]", "bic r2, r2, r7", "str r2, [r4, #0x08]",
        "ldr r2, [r4, #0x0c]", "bic r2, r2, r7", "str r2, [r4, #0x0c]",
        "msr cpsr_c, r6",
        "tst r1, #0x10", "bne cl_replay",
        "ldr r2, [r3, #%d]" % S_HOLD, "adds r2, #1", "str r2, [r3, #%d]" % S_HOLD,
        "cmp r2, #%d" % HOLD_SCANS, "blt cl_replay",
        "movs r2, #0", "str r2, [r3, #%d]" % S_HOLD,
        "str r2, [r3, #%d]" % S_REPLAY,
        "orr r1, r1, #0x51", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "ldr r2, [r4, #0x30]", *S.mm("r6", SW30_MASK), "and r2, r2, r6",
        "str r2, [r3, #%d]" % V2.S_SW30,
        "ldr r2, [r3, #%d]" % V2.S_OPEN, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_OPEN,
        f"bl #{VIS_REAP_VA:#x}",
        "movs r0, #1", f"bl #{REDRAW_VA:#x}", "b do_mt",
        "tr_rel:",
        "tst r1, #0x10", "beq tr_chk_short",
        "bic r1, r1, #0x10", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "movs r2, #0", "str r2, [r3, #%d]" % S_HOLD,
        "mrs r6, cpsr", "cpsid i",
        "ldr r2, [r4, #0x0c]", "bic r2, r2, r7", "str r2, [r4, #0x0c]",
        "msr cpsr_c, r6", "b cl_replay",
        "tr_chk_short:",
        "ldr r2, [r3, #%d]" % S_HOLD, "cmp r2, #0", "beq cl_replay",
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
        "ldr r1, [r4, #0x00]", "orr r1, r1, r7", "str r1, [r4, #0x00]", "b rep_end",
        "rep_press:",
        "ldr r1, [r4, #0x00]", "orr r1, r1, r7", "str r1, [r4, #0x00]",
        "ldr r1, [r4, #0x04]", "orr r1, r1, r7", "str r1, [r4, #0x04]", "b rep_end",
        "rep_rel:",
        "ldr r1, [r4, #0x0c]", "orr r1, r1, r7", "str r1, [r4, #0x0c]",
        "rep_end:", "msr cpsr_c, r6", "b ks_done",
        # ==== OPEN ====
        "is_open:",
        "movs r2, #0", "str r2, [r3, #%d]" % S_HOLD, "str r2, [r3, #%d]" % S_REPLAY,
        *S.mm("r2", 0x500), "tst r5, r2", "bne do_close",
        "cmp r5, #0", "beq chk_bg_rd",
        "ldr r2, [r3, #%d]" % V2.S_FLAGS, "orr r2, r2, #0x40", "str r2, [r3, #%d]" % V2.S_FLAGS,
        "ldr r2, [r3, #%d]" % V2.S_SCANS, *S.mm("r6", BG_LAST_KEY_VA), "str r2, [r6]",
        "b io_disp",
        "chk_bg_rd:",
        *S.mm("r6", BG_UI_REQ_GEN_VA), "ldr r2, [r6]",
        *S.mm("r7", BG_UI_SEEN_GEN_VA), "ldr r1, [r7]",
        "cmp r2, r1", "beq do_mt",
        "str r2, [r7]", "b do_rd",
        "io_disp:",
        "ldr r1, [r3, #%d]" % V2.S_PAGE,
        "cmp r1, #0", "beq k_home",
        "cmp r1, #1", "beq k_film",
        "cmp r1, #2", "beq k_vid",
        "cmp r1, #3", "beq k_ovl",
        "cmp r1, #5", "beq k_tls",
        "cmp r1, #6", "beq k_pick",
        "cmp r1, #7", "beq k_pre",
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x12", "beq move_5",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "cmp r2, #4", "beq go_home", "b do_mt",
        "k_ovl:",
        "tst r5, #0xc", "bne move_5",
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x12", "beq do_mt",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #0", "beq ov_g", "cmp r2, #1", "beq ov_s", "cmp r2, #4", "beq go_home", "b do_mt",
        "ov_g:",
        "ldrb r2, [r3, #%d]" % S_OVL_GUIDE_B, "adds r2, #1", "cmp r2, #4", "blo ovg_ok", "movs r2, #0",
        "ovg_ok:", "strb r2, [r3, #%d]" % S_OVL_GUIDE_B, *bump_cfg_gen(), "b do_rd",
        "ov_s:",
        "ldrb r2, [r3, #%d]" % S_OVL_SAFE_B, "eor r2, r2, #1", "strb r2, [r3, #%d]" % S_OVL_SAFE_B,
        *bump_cfg_gen(), "b do_rd",
        "move_5:",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "tst r5, #0x4", "beq m5_dn", "subs r2, #1", "bge m5_st", "movs r2, #4", "b m5_st",
        "m5_dn:", "tst r5, #0x8", "beq do_mt", "adds r2, #1", "cmp r2, #5", "blo m5_st", "movs r2, #0",
        "m5_st:", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "k_home:",
        "tst r5, #0x1", "bne do_close",
        "tst r5, #0x12", "beq move_6",
        "ldr r2, [r3, #%d]" % V2.S_ROW, "str r2, [r3, #%d]" % S_HOME_ROW,
        "cmp r2, #0", "beq ent_pre",
        "str r2, [r3, #%d]" % V2.S_PAGE,
        "movs r2, #0", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "ent_pre:",
        "movs r2, #0", "strb r2, [r3, #%d]" % S_PRE_RET_B,
        "movs r2, #7", "str r2, [r3, #%d]" % V2.S_PAGE,
        "movs r2, #0", *S.mm("r6", PRE_SEL_VA), "str r2, [r6]",
        *S.mm("r6", PRE_SCROLL_VA), "str r2, [r6]", "b do_rd",
        # ==== Page 7: Scrollable 6..12 Preset Slots + '+ 新增预设槽' ====
        "k_pre:",
        "tst r5, #0xc", "bne kp_mv",
        "tst r5, #0x1", "beq kp_act",
        "ldrb r2, [r3, #%d]" % S_PRE_RET_B, "cmp r2, #0", "beq go_home",
        "str r2, [r3, #%d]" % V2.S_PAGE, "movs r2, #5", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "kp_mv:",
        # Total items = (pre_cap < 12) ? (pre_cap + 1) : 12
        *S.mm("r6", PRE_CAP_VA), "ldr r1, [r6]",
        "cmp r1, #12", "bhs kpm_n", "adds r1, #1",
        "kpm_n:",
        *S.mm("r6", PRE_SEL_VA), "ldr r2, [r6]",
        "tst r5, #0x4", "beq kpm_dn",
        "subs r2, #1", "bge kpm_st", "subs r2, r1, #1", "b kpm_st",
        "kpm_dn:",
        "adds r2, #1", "cmp r2, r1", "blo kpm_st", "movs r2, #0",
        "kpm_st:", "str r2, [r6]",
        # Sync PRE_SCROLL_VA so r2 is inside [scroll .. scroll+5]
        *S.mm("r6", PRE_SCROLL_VA), "ldr r1, [r6]",
        "cmp r2, r1", "bge kps_h", "mov r1, r2", "b kps_s",
        "kps_h:", "adds r0, r1, #5", "cmp r2, r0", "ble kps_s", "subs r1, r2, #5",
        "kps_s:", "str r1, [r6]", "b do_rd",
        "kp_act:",
        "tst r5, #0x12", "beq do_mt",
        *S.mm("r6", PRE_SEL_VA), "ldr r2, [r6]",
        *S.mm("r7", PRE_CAP_VA), "ldr r1, [r7]",
        "cmp r2, r1", "blo kp_slot",
        # Pressed Right/SET on '+ 新增预设槽': expand PRE_CAP_VA by +1 (max 12)!
        "cmp r1, #12", "bhs do_mt",
        "adds r1, #1", "str r1, [r7]",
        *bump_cfg_gen(), "b do_rd",
        "kp_slot:",
        "lsls r2, r2, #3", *S.mm("r6", PRESETS_VA), "add r6, r6, r2",
        "ldrb r2, [r3, #%d]" % S_PRE_RET_B, "cmp r2, #0", "bne kp_save",
        "ldr r1, [r6, #4]", "tst r1, #0x01000000", "beq do_mt",
        "ldr r0, [r6, #0]",
        "and r2, r0, #1", "str r2, [r3, #%d]" % V2.S_LUT_ON,
        "ubfx r2, r0, #8, #8", "str r2, [r3, #%d]" % V2.S_FILM,
        "ubfx r2, r0, #16, #8", "str r2, [r3, #%d]" % V2.S_STRENGTH,
        "ubfx r2, r0, #24, #8", "strb r2, [r3, #%d]" % S_LUT2_FILM_B,
        "ubfx r2, r1, #0, #8", "strb r2, [r3, #%d]" % S_LUT2_STR_B,
        "movs r2, #0", "str r2, [r3, #%d]" % V2.S_VID_RATE,
        "ubfx r2, r1, #16, #8", "str r2, [r3, #%d]" % V2.S_VID_UNLIM,
        f"bl #{VID_APPLY_VA:#x}", "b dirty_lut",
        "kp_save:",
        "ldr r0, [r3, #%d]" % V2.S_LUT_ON,
        "ldr r1, [r3, #%d]" % V2.S_FILM, "lsls r1, r1, #8", "orr r0, r0, r1",
        "ldr r1, [r3, #%d]" % V2.S_STRENGTH, "lsls r1, r1, #16", "orr r0, r0, r1",
        "ldrb r1, [r3, #%d]" % S_LUT2_FILM_B, "lsls r1, r1, #24", "orr r0, r0, r1",
        "str r0, [r6, #0]",
        "ldrb r0, [r3, #%d]" % S_LUT2_STR_B,
        "ldr r1, [r3, #%d]" % V2.S_VID_UNLIM, "lsls r1, r1, #16", "orr r0, r0, r1",
        "orr r0, r0, #0x01000000",
        "str r0, [r6, #4]",
        *bump_cfg_gen(),
        "ldrb r2, [r3, #%d]" % S_PRE_RET_B, "str r2, [r3, #%d]" % V2.S_PAGE,
        "movs r2, #5", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        # ==== Page 1: Film & Color ====
        "k_film:",
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x12", "beq move_6",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #0", "beq kf_tog", "cmp r2, #1", "beq kf_p1",
        "cmp r2, #2", "beq kf_str", "cmp r2, #3", "beq kf_p2", "cmp r2, #5", "beq kf_sav",
        "ldrb r2, [r3, #%d]" % S_LUT2_STR_B, "adds r2, #1", "cmp r2, #11", "blo kf2s", "movs r2, #0",
        "kf2s:", "strb r2, [r3, #%d]" % S_LUT2_STR_B, "b dirty_lut",
        "kf_sav:",
        "movs r2, #1", "strb r2, [r3, #%d]" % S_PRE_RET_B,
        "movs r2, #7", "str r2, [r3, #%d]" % V2.S_PAGE,
        "movs r2, #0", *S.mm("r6", PRE_SEL_VA), "str r2, [r6]",
        *S.mm("r6", PRE_SCROLL_VA), "str r2, [r6]", "b do_rd",
        "kf_tog:",
        "ldr r2, [r3, #%d]" % V2.S_LUT_ON, "eor r2, r2, #1", "str r2, [r3, #%d]" % V2.S_LUT_ON, "b dirty_lut",
        "kf_p1:",
        "movs r2, #0", "strb r2, [r3, #%d]" % S_PICK_TGT_B,
        "movs r2, #6", "str r2, [r3, #%d]" % V2.S_PAGE,
        "ldr r2, [r3, #%d]" % V2.S_FILM, "cmp r2, #18", "bls psc", "movs r2, #18", "b psc",
        "kf_p2:",
        "movs r2, #1", "strb r2, [r3, #%d]" % S_PICK_TGT_B,
        "movs r2, #6", "str r2, [r3, #%d]" % V2.S_PAGE,
        "ldrb r2, [r3, #%d]" % S_LUT2_STR_B, "cmp r2, #0", "beq psc",
        "ldrb r2, [r3, #%d]" % S_LUT2_FILM_B, "adds r2, #1",
        "cmp r2, #19", "bls psc", "movs r2, #19",
        "psc:", "str r2, [r3, #%d]" % V2.S_SCROLL, "b do_rd",
        "kf_str:",
        "ldr r2, [r3, #%d]" % V2.S_STRENGTH, "adds r2, #1", "cmp r2, #11", "blo kfs", "movs r2, #1",
        "kfs:", "str r2, [r3, #%d]" % V2.S_STRENGTH, "b dirty_lut",
        "k_vid:",
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x12", "beq move_6",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #1", "beq kv_lim", "cmp r2, #5", "beq kv_sav", "b do_mt",
        "kv_sav:",
        "movs r2, #2", "strb r2, [r3, #%d]" % S_PRE_RET_B,
        "movs r2, #7", "str r2, [r3, #%d]" % V2.S_PAGE,
        "movs r2, #0", *S.mm("r6", PRE_SEL_VA), "str r2, [r6]",
        *S.mm("r6", PRE_SCROLL_VA), "str r2, [r6]", "b do_rd",
        "kv_lim:",
        "ldr r2, [r3, #%d]" % V2.S_VID_UNLIM, "eor r2, r2, #1", "str r2, [r3, #%d]" % V2.S_VID_UNLIM,
        *bump_cfg_gen(), f"bl #{VID_APPLY_VA:#x}", "b do_rd",
        "k_tls:",
        "tst r5, #0x1", "bne go_home",
        "tst r5, #0x12", "beq move_6",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "cmp r2, #0", "beq kt_trig", "cmp r2, #1", "beq kt_test", "cmp r2, #2", "beq kt_rst",
        "cmp r2, #5", "beq go_home", "b do_mt",
        "kt_trig:",
        "ldr r2, [r3, #%d]" % S_TRIG, "adds r2, #1", "cmp r2, #3", "blo kt_tr_ok", "movs r2, #0",
        "kt_tr_ok:", "str r2, [r3, #%d]" % S_TRIG, *bump_cfg_gen(), "b do_rd",
        "kt_test:",
        "ldrb r2, [r3, #%d]" % S_TEST_STEP_B, "cmp r2, #0", "bne kt_toff",
        "movs r2, #1", "strb r2, [r3, #%d]" % S_TEST_STEP_B,
        "movs r2, #0", "strb r2, [r3, #%d]" % S_TEST_TAKEN_B,
        "strb r2, [r3, #%d]" % S_LUT2_STR_B,
        "str r2, [r3, #%d]" % V2.S_LUT_ON, "str r2, [r3, #%d]" % V2.S_FILM,
        "movs r2, #10", "str r2, [r3, #%d]" % V2.S_STRENGTH,
        "ldr r2, [r3, #%d]" % V2.S_LUT_VER, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_LUT_VER,
        "b do_close",
        "kt_toff:",
        "movs r2, #0", "strb r2, [r3, #%d]" % S_TEST_STEP_B, "strb r2, [r3, #%d]" % S_TEST_TAKEN_B,
        "b do_rd",
        "kt_rst:",
        "movs r2, #0", "str r2, [r3, #%d]" % V2.S_LUT_ON, "str r2, [r3, #%d]" % V2.S_FILM,
        "strb r2, [r3, #%d]" % S_LUT2_FILM_B, "strb r2, [r3, #%d]" % S_LUT2_STR_B,
        "strb r2, [r3, #%d]" % S_OVL_GUIDE_B, "strb r2, [r3, #%d]" % S_OVL_SAFE_B,
        "str r2, [r3, #%d]" % V2.S_VID_RATE, "str r2, [r3, #%d]" % V2.S_VID_UNLIM,
        "str r2, [r3, #%d]" % S_TRIG, "strb r2, [r3, #%d]" % S_TEST_STEP_B,
        "movs r2, #10", "str r2, [r3, #%d]" % V2.S_STRENGTH,
        f"bl #{VID_APPLY_VA:#x}", "b dirty_lut",
        "move_6:",
        "ldr r2, [r3, #%d]" % V2.S_ROW,
        "tst r5, #0x4", "beq m6_dn", "subs r2, #1", "bge m6_st", "movs r2, #5", "b m6_st",
        "m6_dn:", "tst r5, #0x8", "beq do_mt", "adds r2, #1", "cmp r2, #6", "blo m6_st", "movs r2, #0",
        "m6_st:", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        # ==== Page 6: 24-item Main Film Picker OR 25-item Nullable Stack LUT Picker! ====
        "k_pick:",
        "tst r5, #0x1", "beq kp_ld",
        "movs r2, #1", "str r2, [r3, #%d]" % V2.S_PAGE,
        "ldrb r1, [r3, #%d]" % S_PICK_TGT_B, "cmp r1, #0", "beq kp_r1", "movs r2, #3",
        "kp_r1:", "str r2, [r3, #%d]" % V2.S_ROW, "b do_rd",
        "kp_ld:",
        "ldrb r1, [r3, #%d]" % S_PICK_TGT_B, "cmp r1, #0", "bne kp_ld2",
        "ldr r2, [r3, #%d]" % V2.S_FILM, "movs r7, #24", "b kp_up",
        "kp_ld2:",
        "movs r7, #25",
        "ldrb r2, [r3, #%d]" % S_LUT2_STR_B, "cmp r2, #0", "beq kp_up",
        "ldrb r2, [r3, #%d]" % S_LUT2_FILM_B, "adds r2, #1",
        "kp_up:",
        "tst r5, #0x4", "beq kp_dn",
        "subs r2, #1", "bge kp_set", "subs r2, r7, #1", "b kp_set",
        "kp_dn:",
        "tst r5, #0x8", "beq kp_pg",
        "adds r2, #1", "cmp r2, r7", "blo kp_set", "movs r2, #0", "b kp_set",
        "kp_pg:",
        "tst r5, #0x12", "beq do_mt",
        "adds r2, #6", "cmp r2, r7", "blo kp_set", "subs r2, r2, r7",
        "kp_set:",
        "ldrb r1, [r3, #%d]" % S_PICK_TGT_B, "cmp r1, #0", "bne kp_st2",
        "str r2, [r3, #%d]" % V2.S_FILM,
        "movs r1, #1", "str r1, [r3, #%d]" % V2.S_LUT_ON, "b sync_sc",
        "kp_st2:",
        "cmp r2, #0", "bne kp_st2_on",
        # Item 0 = '关闭叠加 (无)': clear S_LUT2_STR_B = 0!
        "movs r1, #0", "strb r1, [r3, #%d]" % S_LUT2_STR_B, "b sync_sc",
        "kp_st2_on:",
        "subs r1, r2, #1", "strb r1, [r3, #%d]" % S_LUT2_FILM_B,
        "ldrb r1, [r3, #%d]" % S_LUT2_STR_B, "cmp r1, #0", "bne sync_sc",
        "movs r1, #5", "strb r1, [r3, #%d]" % S_LUT2_STR_B,
        "movs r1, #1", "str r1, [r3, #%d]" % V2.S_LUT_ON,
        "sync_sc:",
        "ldr r1, [r3, #%d]" % V2.S_SCROLL,
        "cmp r2, r1", "bge sc_h", "mov r1, r2", "b sc_s",
        "sc_h:", "adds r5, r1, #5", "cmp r2, r5", "ble sc_s", "subs r1, r2, #5",
        "sc_s:", "str r1, [r3, #%d]" % V2.S_SCROLL,
        "dirty_lut:",
        "ldr r2, [r3, #%d]" % V2.S_LUT_VER, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_LUT_VER,
        *bump_cfg_gen(),
        "do_rd:", "movs r0, #0", f"bl #{REDRAW_VA:#x}", "b do_mt",
        "go_home:",
        "movs r2, #0", "str r2, [r3, #%d]" % V2.S_PAGE,
        "ldr r2, [r3, #%d]" % S_HOME_ROW, "str r2, [r3, #%d]" % V2.S_ROW,
        "b do_rd",
        "do_close:",
        "ldr r1, [r3, #%d]" % V2.S_FLAGS, "bic r1, r1, #0x41", "orr r1, r1, #4", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "ldr r2, [r3, #%d]" % V2.S_CLOSE, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_CLOSE,
        *S.mm("r5", GUARD_VA), "movs r2, #0", "str r2, [r5]",
        f"bl #{ERASE_VA:#x}",
        f"bl #{VIS_REAP_VA:#x}",
        "do_mt:",
        "mrs r5, cpsr", "cpsid i", "movs r1, #4", *S.mm("r6", MUTE_MASK),
        "mt_lp:", "ldr r2, [r4]", "bic r2, r2, r6", "str r2, [r4], #4",
        "subs r1, #1", "bne mt_lp",
        "ldr r1, [r3, #%d]" % V2.S_FLAGS,
        "mov.w r6, #0x80000000",
        "tst r1, #0x40", "beq ka_chk_rel",
        "bic r1, r1, #0x40", "orr r1, r1, #0x20", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "ldr r2, [r4, #0x10]", "orr r2, r2, r6", "str r2, [r4, #0x10]",
        "ldr r2, [r4, #0x14]", "orr r2, r2, r6", "str r2, [r4, #0x14]",
        "b ka_end",
        "ka_chk_rel:",
        "tst r1, #0x20", "beq ka_end",
        "bic r1, r1, #0x20", "str r1, [r3, #%d]" % V2.S_FLAGS,
        "ldr r2, [r4, #0x10]", "bic r2, r2, r6", "str r2, [r4, #0x10]",
        "ldr r2, [r4, #0x1c]", "orr r2, r2, r6", "str r2, [r4, #0x1c]",
        "ka_end:",
        "msr cpsr_c, r5",
        "ldr r2, [r3, #%d]" % V2.S_MUTED, "adds r2, #1", "str r2, [r3, #%d]" % V2.S_MUTED,
        "ks_done:", "pop {r0-r7, pc}",
    ]
    return S.fix_external_bls(
        S.assemble(src, KEY_STUB_VA, "key_stub_v73"), KEY_STUB_VA,
        [KEY_TARGET, ERASE_VA, ERASE_VA, VIS_REAP_VA, VIS_REAP_VA, REDRAW_VA,
         VID_APPLY_VA, VID_APPLY_VA, VID_APPLY_VA, REDRAW_VA, ERASE_VA, VIS_REAP_VA])


def _sync_vas() -> None:
    V72._sync_vas()
    for name in ("INST_VA", "FS_WRITE_VA", "CFG_READ_VA", "SYNC_VA", "HELPER_VA",
                 "PATH_LOG_VA", "PATH_CFG_VA", "PATH_LUTS_VA", "TRAMP_VA", "SWAP_VA", "TEXT_VA",
                 "TOGGLE_VA", "DRAW_VA", "REDRAW_VA", "ERASE_VA", "VID_APPLY_VA",
                 "LIVE_TRAMP_VA", "STILL_TRAMP_VA", "LUT_STUB_VA", "KEY_STUB_VA",
                 "VIS_HOOK_VA", "VIS_REAP_VA", "LUT_READ_VA", "WIDTH_VA", "DATA_VA", "FONT_VA",
                 "ID_LUT_VA", "FILMS_VA", "WORK_LUT_VA", "STOCK_BUF_VA", "PLUGIN_SIZE",
                 "STATE_MAGIC", "STATE_BYTES", "CFG_MAGIC", "SW30_MASK", "DATA_MAX", "FONT_MAX"):
        for mod in (V2, V3, V31, V34, V35, V40, V41, V42, V43, V44, V50, V60, V61, V70, V71, V72):
            if hasattr(mod, name):
                setattr(mod, name, globals()[name])


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    _sync_vas()
    assert V3.WIDTH_VA == WIDTH_VA and V3.FONT_VA == FONT_VA
    assert PLUGIN_LOAD + PLUGIN_SIZE <= 0x847F0000

    new_key = struct.unpack("<I", S.assemble([f"bl #{KEY_STUB_VA:#x}"], KEY_SITE, "k"))[0]
    new_fb = struct.unpack("<I", S.assemble([f"b.w #{TRAMP_VA:#x}"], FUNNEL_SITE, "f"))[0]
    new_live = struct.unpack("<I", S.assemble([f"bl #{LIVE_TRAMP_VA:#x}"], LIVE_HOOK, "l"))[0]
    new_still = struct.unpack("<I", S.assemble([f"b.w #{STILL_TRAMP_VA:#x}"], STILL_HOOK, "s"))[0]
    new_vis = struct.unpack("<I", S.assemble([f"bl #{VIS_HOOK_VA:#x}"], VIS_SITE, "v"))[0]

    widths, font_bytes, data_sec, sym, n_glyphs = build_v73_strings_and_font()
    parts = [
        ("installer", build_installer_v73(new_key, new_fb, new_live, new_still, new_vis), INST_OFF, INST_MAX),
        ("fs_write", V2.build_fs_write(), FS_WRITE_OFF, FS_WRITE_MAX),
        ("cfg_read", build_cfg_read_v73(), CFG_READ_OFF, CFG_READ_MAX),
        ("sync_v40", V40.build_sync_v40(), SYNC_OFF, SYNC_MAX),
        ("helper", V2.build_helper(), HELPER_OFF, HELPER_MAX),
        ("tramp", V2.build_tramp(), TRAMP_OFF, TRAMP_MAX),
        ("swap_v60", V60.build_swap_v60(), SWAP_OFF, SWAP_MAX),
        ("text_aa", build_text_aa_v73(), TEXT_OFF, TEXT_MAX),
        ("toggle", V31.build_toggle_pill_30(), TOGGLE_OFF, TOGGLE_MAX),
        ("draw_v73", build_draw_v73(sym), DRAW_OFF, DRAW_MAX),
        ("bg_task_v73", build_bg_task_v73(), BG_TASK_OFF, BG_TASK_MAX),
        ("redraw_v42", V42.build_redraw_v42(), REDRAW_OFF, REDRAW_MAX),
        ("erase", V31.build_erase_v31(), ERASE_OFF, ERASE_MAX),
        ("vid_apply", V61.build_vid_apply_v61(), VID_APPLY_OFF, VID_APPLY_MAX),
        ("live_tramp", V50.build_lut_tramp_v50(LIVE_TRAMP_VA, 0, "lt73"), LIVE_TRAMP_OFF, LIVE_TRAMP_MAX),
        ("still_tramp", V50.build_lut_tramp_v50(STILL_TRAMP_VA, 1, "st73"), STILL_TRAMP_OFF, STILL_TRAMP_MAX),
        ("lut_stub", V70.build_lut_stub_v70(sym), LUT_STUB_OFF, LUT_STUB_MAX),
        ("key_stub", build_key_stub_v73(), KEY_STUB_OFF, KEY_STUB_MAX),
        ("vis_hook", V35.build_vis_hook_v35(), VIS_HOOK_OFF, VIS_HOOK_MAX),
        ("vis_reap", V41.build_vis_reapply_v41(), VIS_REAP_OFF, VIS_REAP_MAX),
        ("lut_read", V50.build_lut_pack_read_v50(sym), LUT_READ_OFF, LUT_READ_MAX),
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
    blob[PATHS_OFF + 0x30:PATHS_OFF + 0x30 + len(PATH_LUTS)] = PATH_LUTS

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
        "presets_va": hex(PRESETS_VA), "pre_cap_va": hex(PRE_CAP_VA), "cfg_bytes": CFG_BYTES,
        "width_va": hex(WIDTH_VA), "font_va": hex(FONT_VA),
        "films_va": hex(FILMS_VA), "film_flags_va": hex(sym["film_flags"]),
        "glyph_count": n_glyphs, "budget": budget,
    }
    with open(REPORT, "w", encoding="utf-8") as f:
        json.dump(rep, f, indent=2)
    print(f"BUILT NOVA v7.3 ZH (NOVA Header + Full Dual-LUT Top Bar + Footer Save + Nullable Stack LUT + 6..12 Presets): {OUT} ({PLUGIN_SIZE} B) glyphs={n_glyphs} sha256={sha}")


if __name__ == "__main__":
    main()
