#!/usr/bin/env python3
"""Preflight gate for the 24-look G95 menu/LUT plugin (2026-12-12 rule).

Checks the build against the actual firmware bytes, function modes and the
first-frame sequence.  A build is not allowed on hardware unless this prints
PREFLIGHT PASS and writes the JSON report.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import struct
import subprocess
import sys

from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_menu_draw_build as B                                   # noqa: E402
import g95_lut_select as L                                        # noqa: E402

PROGRAM = os.path.join(BASE, "firmware/decoded/03_program.bin")
POSTBOOT = os.path.join(BASE, "firmware/decoded/05_postboot1.bin")
PREFLIGHT = os.path.join(BASE, "research/preflight")
REPORT = os.path.join(PREFLIGHT, "menu_draw_24look_2026-12-13d.json")
MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)

CHECKS = []


def check(name, ok, detail):
    if any(c["name"] == name for c in CHECKS):
        raise AssertionError(f"duplicate check name: {name}")
    CHECKS.append({"name": name, "pass": bool(ok), "detail": detail})
    if not ok:
        raise AssertionError(f"{name}: {detail}")


def word(data, base, link):
    return struct.unpack_from("<I", data, link - base)[0]


def dis(code, base):
    return [(i.address, i.mnemonic, i.op_str) for i in MD.disasm(code, base)]


def forbidden_refs(code, base, forbidden):
    """Real-instruction scan for FS/cache/log entry references in a region.

    Covers BL targets, movw/movt *pairs* (resolved per register, so an unrelated
    `movt #0x847d` in the same 64 KiB page is not a false hit), immediate
    operands, pc-relative literal pools inside the region and any 32-bit word of
    the region.  The close reporter runs in the key-scan context, where such a
    call hangs the camera; the check must read the built bytes, not the build
    source.
    """
    hits = []
    movw = {}
    for ins in MD.disasm(code, base):
        if ins.mnemonic == "bl":
            tgt = int(ins.op_str.lstrip("#"), 16)
            if tgt in forbidden:
                hits.append((hex(ins.address), "bl", hex(tgt)))
        if ins.mnemonic in ("bl", "b", "b.w", "blx", "bx", "cbz", "cbnz"):
            continue
        if ins.mnemonic in ("movw", "movt"):
            m = re.match(r"([^,]+),\s*#(0x[0-9a-f]+)", ins.op_str)
            if m:
                reg, imm = m.group(1), int(m.group(2), 16)
                if ins.mnemonic == "movw":
                    movw[reg] = imm
                else:
                    val = (imm << 16) | movw.pop(reg, 0)
                    if val in forbidden:
                        hits.append((hex(ins.address), "movw/movt", hex(val)))
            continue
        for v in re.findall(r"#(-?0x[0-9a-f]+|-?\d+)", ins.op_str):
            val = int(v, 0) & 0xFFFFFFFF
            if val in forbidden:
                hits.append((hex(ins.address), ins.mnemonic, hex(val)))
        if ins.mnemonic.startswith("ldr") and "[pc," in ins.op_str:
            imm = int(re.search(r"#(0x[0-9a-f]+)", ins.op_str).group(1), 16)
            off = (((ins.address + 4) & ~3) + imm) - base
            if 0 <= off <= len(code) - 4:
                w = struct.unpack_from("<I", code, off)[0]
                if w in forbidden:
                    hits.append((hex(ins.address), "pool", hex(w)))
    for off in range(0, len(code) - 3, 4):
        if (base + off) % 4:
            continue
        w = struct.unpack_from("<I", code, off)[0]
        if w in forbidden:
            hits.append((hex(base + off), "word", hex(w)))
    return hits


def main():
    os.makedirs(PREFLIGHT, exist_ok=True)
    blob = open(B.OUT, "rb").read()
    rep = json.load(open(B.REPORT, encoding="utf-8"))
    sha = hashlib.sha256(blob).hexdigest()
    prog = open(PROGRAM, "rb").read()
    post = open(POSTBOOT, "rb").read()
    check("plugin_sha_matches_report", sha == rep["sha256"], sha)

    # 0. plugin window: the menu tables + font + strings must fit below the
    # stock-LUT shadow copy, which itself sits below the 128 KiB window end.
    check("plugin_size_window", len(blob) == B.PLUGIN_SIZE and len(blob) <= B.STOCK_OFF,
          {"size": hex(len(blob)), "stock_off": hex(B.STOCK_OFF)})
    check("plugin_header_size", struct.unpack_from("<I", blob, 8)[0] == len(blob),
          hex(struct.unpack_from("<I", blob, 8)[0]))

    # 1. hook sites: original words in the actual firmware
    ks_link = A.runtime_to_program_link(B.KEYSCAN_SITE)
    check("keyscan_orig", word(prog, 0x04000000, ks_link) == B.KEYSCAN_ORIG,
          hex(word(prog, 0x04000000, ks_link)))
    fn_link = A.runtime_to_postboot_common(B.FUNNEL_SITE)
    check("funnel_orig", word(post, 0x047F0000, fn_link) == B.FUNNEL_ORIG,
          hex(word(post, 0x047F0000, fn_link)))
    co_link = A.runtime_to_program_link(B.CONSUMER_HOOK)
    check("consumer_orig", word(prog, 0x04000000, co_link) == B.CONSUMER_ORIG,
          hex(word(prog, 0x04000000, co_link)))
    check("live_orig", word(prog, 0x04000000, A.runtime_to_program_link(B.LIVE_HOOK)) == B.LIVE_ORIG,
          hex(word(prog, 0x04000000, A.runtime_to_program_link(B.LIVE_HOOK))))
    check("still_orig", word(prog, 0x04000000, A.runtime_to_program_link(B.STILL_HOOK)) == B.STILL_ORIG,
          hex(word(prog, 0x04000000, A.runtime_to_program_link(B.STILL_HOOK))))

    # 2. EGL wait entry: real bytes and Thumb mode
    egl_link = A.runtime_to_postboot_common(B.EGL_WAIT_CLIENT)
    egl_bytes = post[egl_link - 0x047F0000:egl_link - 0x047F0000 + 4]
    check("egl_wait_thumb_prologue", egl_bytes[:2] == b"\x70\xb5", egl_bytes.hex())
    check("egl_wait_link", egl_link == 0x0490F872, hex(egl_link))
    # export table: eglWaitClient must point at 0x0490F873, not eglWaitGL
    table = 0x04BCB7A4
    found = None
    for i in range(0, 0x200, 8):
        nva, fva = struct.unpack_from("<II", post, table - 0x047F0000 + i)
        if nva == 0:
            break
        end = post.find(bytes([0]), nva - 0x047F0000)
        name = post[nva - 0x047F0000:end].decode("latin1")
        if name == "eglWaitClient":
            found = fva
            break
    check("egl_wait_export_name", found == 0x0490F873, hex(found) if found else "missing")

    # 3. patch words point at the expected entries
    def target(w, site):
        i = list(MD.disasm(struct.pack("<I", w), site, count=1))[0]
        return int(i.op_str.lstrip("#"), 16)

    check("keyscan_patch_target", target(int(rep["new_bl"], 16), B.KEYSCAN_SITE) == B.STUB_VA,
          rep["new_bl"])
    check("funnel_patch_target", target(int(rep["new_fb"], 16), B.FUNNEL_SITE) == B.TRAMP_VA,
          rep["new_fb"])
    check("consumer_patch_target", target(int(rep["new_cons"], 16), B.CONSUMER_HOOK) == B.CONSUMER_VA,
          rep["new_cons"])
    check("live_patch_target", target(int(rep["live_bl"], 16), B.LIVE_HOOK) == B.LIVE_TRAMP_VA,
          rep["live_bl"])
    check("still_patch_target", target(int(rep["still_bw"], 16), B.STILL_HOOK) == B.STILL_TRAMP_VA,
          rep["still_bw"])

    # 4. entry prologues / modes
    ks = blob[B.STUB_OFF:B.STUB_OFF + 8]
    check("key_stub_prologue", ks[:2] == bytes.fromhex("ffb5"), ks.hex())
    sw = blob[B.SWAP_OFF:B.SWAP_OFF + 0x100]
    st = dis(sw, B.SWAP_VA)
    check("swap_thumb_prologue", st[0][1] == "push.w", st[0])
    check("settle_counter", any("0x78" in o for _, _, o in st), st[:8])
    check("drawn_gate", any("0x7c" in o for _, _, o in st), st)
    check("settle_cmp_60", any(m == "cmp" and "#0x3c" in o for _, m, o in st),
          st[:10])
    # settle pass-through must come before the menu flag check (0x1c)
    li = next(i for i, (_, _, o) in enumerate(st) if "0x1c" in o)
    ei = next(i for i, (_, m, o) in enumerate(st) if m == "bl" and "0x8490f872" in o)
    check("egl_after_settle", ei > li, {"flags_idx": li, "egl_idx": ei})
    check("hold_cap", any("#0x4b0" in o for _, _, o in st), st)
    check("swap_window_passed", any("#0x84" in o for _, _, o in st), st)
    # 2026-12-13 diagnostics: a swap-entry counter, independent of the settle
    # field and never reset by the installer, plus the hold-cap reason.
    swap_i = next(i for i, (_, _, o) in enumerate(st) if "#0x8c" in o)
    settle_i = next(i for i, (_, _, o) in enumerate(st) if "#0x78" in o)
    check("swap_entry_counter", swap_i < settle_i and
          any(m.startswith("str") and "#0x8c" in o for _, m, o in st),
          {"swaps": swap_i, "settle": settle_i})
    check("swap_hold_reason",
          any("#0xb0" in o for _, _, o in st) and
          any(m == "movs" and o == "r0, #3" for _, m, o in st), st[-12:])

    # 5. menu data: LUT OFF + 24 looks, string labels, 24 packed tables
    looktab = blob[B.LOOKTAB_OFF:B.LOOKTAB_OFF + B.LOOK_COUNT * B.LOOK_ENT]
    recs = L.load_pack(L.NOVALUTS)
    ok_entries = 0
    for i in range(B.LOOK_COUNT):
        str_ptr, table_ptr, flags, reserved = struct.unpack_from("<IIII", looktab, i * B.LOOK_ENT)
        if str_ptr != B.look_string_va(i) or flags != B.LOOK_FLAGS[i] or reserved:
            break
        off = B.STRING_OFF + (str_ptr - B.STRING_VA)
        end = blob.find(b"\0", off)
        if blob[off:end].decode("ascii") != B.LOOK_TEXTS[i]:
            break
        if i == 0:
            if table_ptr != 0:
                break
        else:
            name, idx = B.ML.LOOKS[i - 1]
            if table_ptr != B.look_table_va(i):
                break
            toff = B.TABLE_OFF + (i - 1) * B.TABLE_BYTES
            if blob[toff:toff + B.TABLE_BYTES] != L.pack_logical(recs[idx][2]):
                break
        ok_entries += 1
    check("look_table_25_entries", ok_entries == B.LOOK_COUNT,
          {"ok": ok_entries, "count": B.LOOK_COUNT})
    check("look_off_is_stock", struct.unpack_from("<II", looktab, 0)[:2] ==
          (B.look_string_va(0), 0), looktab[:16].hex())
    check("look_flags_acros_velvia", B.LOOK_FLAGS[1] == 5 and B.LOOK_FLAGS[2] == 7,
          [B.LOOK_FLAGS[1], B.LOOK_FLAGS[2]])

    # 6. font: 1-bit ASCII map + glyphs, scale-4 renderer is a leaf
    fmap = blob[B.FONT_OFF:B.FONT_OFF + B.FONT_MAP_BYTES]
    check("font_map_size", len(fmap) == 96, hex(len(fmap)))
    check("font_map_uppercase",
          fmap[ord("A") - 0x20] == B.GLYPH_INDEX["A"] and
          fmap[ord("0") - 0x20] == B.GLYPH_INDEX["0"] and
          fmap[ord("-") - 0x20] == B.GLYPH_INDEX["-"], fmap.hex()[:32])
    check("font_glyphs_size", B.GLYPH_BYTES == len(B.GLYPH_SLOTS) * 7,
          hex(B.GLYPH_BYTES))
    tx = dis(blob[B.TEXT_OFF:B.TEXT_OFF + 0xA0], B.TEXT_VA)
    check("text_leaf", not any(m == "bl" for _, m, _ in tx), tx[-4:])
    check("text_bit_expand",
          any(m.startswith("lsls") and "#0x18" in o for _, m, o in tx) and
          any(m.startswith("lsls") and "#1" in o for _, m, o in tx), tx[30:44])
    check("text_stride_96", any(m == "adds.w" and "#0x60" in o for _, m, o in tx), tx[-4:])
    dr = dis(blob[B.DRAW_OFF:B.DRAW_OFF + 0x1C0], B.DRAW_VA)
    check("draw_look_entry", any(m.startswith("lsls") and "#4" in o for _, m, o in dr) and
          any("0x1240" in o for _, _, o in dr), dr[80:96])
    check("draw_three_rows",
          any(m == "cmp" and "#3" in o for _, m, o in dr) and
          any(m == "blt" for _, m, _ in dr) and
          any(m == "adds" and "#0xea" in o for _, m, o in dr), dr[-20:])

    # 7. consumer sanitizer entry; scratch must not overlap the state
    co = blob[B.CONSUMER_OFF:B.CONSUMER_OFF + 0x80]
    check("consumer_prologue", co[:2] == bytes.fromhex("0fb5"), co.hex())
    check("consumer_drawn", any("0x7c" in o for _, _, o in dis(co, B.CONSUMER_VA)),
          dis(co, B.CONSUMER_VA))
    check("consumer_scratch", any("0x11c0" in o for _, _, o in dis(co, B.CONSUMER_VA)),
          dis(co, B.CONSUMER_VA))
    check("scratch_clear_of_state", B.SCRATCH >= B.STATE_VA + B.STATE_BYTES and
          B.SCRATCH + 0x54 <= B.LOOKTAB_VA, hex(B.SCRATCH))

    # 8. LUT signature: firmware reads sec+0xB70; plugin must advance a serial
    commit = dis(prog[0x041DBA66 - 0x04000000:0x041DBA66 - 0x04000000 + 0x80],
                 0x041DBA66)
    check("firmware_lut_signature_read",
          any("0xb70" in o for _, _, o in commit) and
          any(m == "bl" and "0x437f20c" in o for _, m, o in commit),
          [(hex(a), m, o) for a, m, o in commit][:20])
    lut = dis(blob[B.LUT_STUB_OFF:B.LUT_STUB_OFF + 0xA0], B.LUT_STUB_VA)
    check("lut_serial_state",
          any(m.startswith("ldr") and "0x80" in o for _, m, o in lut), lut[:20])
    check("lut_serial_magic",
          any("0x4c00" in o for _, _, o in lut) and
          any("0x4c33" in o for _, _, o in lut), lut[-12:])
    check("lut_serial_mask",
          any(m.startswith("and") for _, m, _ in lut), lut[-12:])
    kinst = dis(blob[B.INST_OFF:B.INST_OFF + rep["installer_len"]], B.INST_VA)
    check("serial_installer_inc",
          any(m.startswith("ldr") and "0x80" in o for _, m, o in kinst) and
          any(m.startswith("str") and "0x80" in o for _, m, o in kinst), kinst[-40:])
    kstub = dis(blob[B.STUB_OFF:B.STUB_OFF + 0x1D0], B.STUB_VA)
    check("serial_key_inc",
          any(m.startswith("ldr") and "0x80" in o for _, m, o in kstub) and
          any(m.startswith("str") and "0x80" in o for _, m, o in kstub), kstub[-30:])
    check("key_stub_25_items", any(m == "cmp" and "#0x19" in o for _, m, o in kstub),
          kstub[:60])
    check("key_stub_window", any("0x84" in o for _, _, o in kstub), kstub[:80])

    # 9. Load-release window (2026-12-13 incident): the key state the
    # installer/stub read must come from the firmware itself, not from our
    # constant, and the masking must be in place before any edge is looked at.
    # The key scan builds ks as pool[0x04270FB4] + 0x54:
    ks_pool = word(prog, 0x04000000, 0x04270FB4)
    check("key_state_pool_plus_0x54", ks_pool + 0x54 == B.KEY_STATE,
          {"pool": hex(ks_pool), "key_state": hex(B.KEY_STATE)})
    ks_copy = dis(prog[0x04270C28 - 0x04000000:0x04270C32 - 0x04000000], 0x04270C28)
    check("key_struct_copy_0x54",
          any(m == "movs" and o == "r2, #0x54" for _, m, o in ks_copy) and
          any(m == "adds" and o == "r1, #0x54" for _, m, o in ks_copy), ks_copy)
    check("key_words_inside_struct", 0x00 + 4 <= 0x54 and 0x0C + 4 <= 0x54,
          {"word0": 0x00, "word3": 0x0C, "struct": 0x54})
    # The same address exists once as a firmware literal and firmware code
    # pc-loads it (state builder region); both are independent of our build.
    lit = []
    i = prog.find(struct.pack("<I", B.KEY_STATE))
    while i >= 0:
        lit.append(i + 0x04000000)
        i = prog.find(struct.pack("<I", B.KEY_STATE), i + 1)
    check("key_state_literal_unique", lit == [0x0426F880], [hex(a) for a in lit])
    refs = []
    for a in range(0x0426F880 - 0x1000, 0x0426F880, 2):
        w = struct.unpack_from("<H", prog, a - 0x04000000)[0]
        if (w & 0xF800) == 0x4800 and ((a + 4) & ~3) + (w & 0xFF) * 4 == 0x0426F880:
            refs.append(a)
    check("key_state_literal_referenced", len(refs) >= 1, [hex(a) for a in refs])

    # State layout: the armed window and the 2026-12-13 diagnostic fields must
    # fit before the guard, the consumer scratch, the look table and the stock
    # LUT shadow copy.
    check("state_armed_layout",
          B.S_ARMED == 0x88 and B.STATE_BYTES == 0xE0 and
          B.S_SWAPS == 0x8C and B.S_PRESETTLE == 0x90 and
          B.S_CREASON == 0xB0 and B.S_LOGKIND == 0xB4 and
          B.S_CLOSELOG == 0xB8 and B.S_RELARM == 0xBC and
          B.S_DMAGIC == 0xDC and B.S_DMAGIC + 4 == B.STATE_BYTES and
          B.S_RELARM + 4 <= B.STATE_BYTES and
          B.STATE_VA + B.STATE_BYTES <= B.GUARD_VA and
          B.STATE_VA + B.STATE_BYTES <= B.SCRATCH and
          B.STATE_VA + B.STATE_BYTES <= B.LOOKTAB_VA and
          B.STATE_VA + B.STATE_BYTES <= B.STOCK_BUF,
          {"armed": hex(B.S_ARMED), "swaps": hex(B.S_SWAPS),
           "state_bytes": hex(B.STATE_BYTES), "diag_magic": hex(B.S_DMAGIC),
           "guard": hex(B.GUARD_VA), "scratch": hex(B.SCRATCH),
           "looktab": hex(B.LOOKTAB_VA), "stock": hex(B.STOCK_BUF)})
    # 2026-12-13b verification layout: pre-write reads stay in S_*SITE, the two
    # read-backs go to S_*SW / S_*MEM inside the preserved tail, and the
    # one-shot reload flag precedes the tail magic.
    check("state_verify_layout",
          B.S_KSW == 0xC0 and B.S_KMEM == 0xC4 and B.S_FSW == 0xC8 and
          B.S_FMEM == 0xCC and B.S_CSW == 0xD0 and B.S_CMEM == 0xD4 and
          B.S_RELOG == 0xD8 and B.S_RELOG + 4 <= B.S_DMAGIC and
          B.S_SWAPS < B.S_KSW and B.S_RELOG + 4 <= B.STATE_BYTES and
          rep["verify_fields"]["kmem"] == hex(B.S_KMEM) and
          rep["verify_fields"]["relog"] == hex(B.S_RELOG) and
          rep["verify_reload"] == B.VERIFY_RELOAD,
          rep["verify_fields"])
    inst = dis(blob[B.INST_OFF:B.INST_OFF + rep["installer_len"]], B.INST_VA)
    flat = [m + " " + o for _, m, o in inst]
    check("installer_seeds_prev",
          "ldr r0, [r6]" in flat and "ldr r1, [r6, #0xc]" in flat and
          "str r0, [r4, #0x3c]" in flat and "str r1, [r4, #0x40]" in flat,
          flat[60:80])
    check("installer_arms_before_hook",
          flat.index("str.w r0, [r4, #0x88]") < flat.index("movw r4, #0x8ef6"),
          {"armed": flat.index("str.w r0, [r4, #0x88]"),
           "hook_site": flat.index("movw r4, #0x8ef6")})
    armed_i = next(i for i, (_, m, o) in enumerate(kstub)
                   if m.startswith("ldr") and "#0x88" in o)
    edge_i = next(i for i, (_, m, o) in enumerate(kstub) if m == "eor" and "r1, #2" in o)
    open_i = next(i for i, (_, m, o) in enumerate(kstub)
                  if m.startswith("tst") and "#0x400" in o)
    check("stub_armed_before_edges", armed_i < edge_i and armed_i < open_i,
          {"armed": armed_i, "playback_toggle": edge_i, "afae_open": open_i})
    check("stub_release_masks",
          any(m == "movw" and o == "r5, #0x40c" for _, m, o in kstub) and
          any(m == "movw" and o == "r5, #0x20" for _, m, o in kstub) and
          B.KEY_MASK0 == 0x40C and B.KEY_MASK3 == 0x20,
          {"mask0": hex(B.KEY_MASK0), "mask3": hex(B.KEY_MASK3)})

    # 8b. 2026-12-13 diagnostics, verified against the built image and the
    # firmware-derived key words.
    # Default first load: playback mode only; the menu bit comes from AF/AE.
    # G95_MENU_AUTO_OPEN=1 is the explicit switch back to the old preset.
    auto = rep["auto_open"]
    open_ins = "movs r0, #3" if auto else "movs r0, #2"
    closed_ins = "movs r0, #2" if auto else "movs r0, #3"
    check("installer_auto_open_switch",
          open_ins in flat and closed_ins not in flat and
          "str r0, [r4, #0x1c]" in flat,
          {"auto_open": auto, "expect": open_ins})
    check("installer_presettle",
          "ldr r0, [r4, #0x78]" in flat and "str.w r0, [r4, #0x90]" in flat and
          flat.index("str.w r0, [r4, #0x90]") < flat.index("str r0, [r4, #0x78]"),
          flat[:40])
    # The installer is the only writer: it logs on every install and names the
    # payload with S_LOGKIND (2 = state holds a close snapshot).  There is no
    # branch from the kind selection over the write.
    kind_load = flat.index("ldr.w r0, [r4, #0xb8]")
    kind_store = flat.index("str.w r1, [r4, #0xb4]")
    log_at = flat.index(f"bl #{B.LOG_VA:#x}")
    sync_at = flat.index(f"bl #{B.SYNC_VA:#x}")
    check("installer_close_log_kind",
          "movs r1, #2" in flat and
          sync_at < kind_load < kind_store < log_at and
          not any(x.startswith(("cbz", "cbnz")) for x in flat[kind_load:log_at]) and
          flat.count(f"bl #{B.LOG_VA:#x}") == 1,
          {"kind_load": kind_load, "kind_store": kind_store,
           "log": log_at, "sync": sync_at})
    check("installer_state_words",
          "movs r1, #0x22" in flat and "movw r0, #0x38" in flat and
          "movw r1, #0xe0" in flat,
          [x for x in flat if "0x22" in x or "0x38" in x or "0xe0" in x])
    # Body clear stops at the diagnostic tail (0x04..S_SWAPS-1 = 34 words);
    # the tail is one own-magic block (0x8C..S_DMAGIC-1 = 20 words) and is
    # kept across a reload.
    check("installer_body_clear_stops_at_tail",
          B.S_SWAPS // 4 - 1 == 0x22 and B.S_SWAPS == 0x8C,
          {"words": hex(B.S_SWAPS // 4 - 1), "tail_start": hex(B.S_SWAPS)})
    check("installer_tail_magic",
          "ldr.w r0, [r4, #0xdc]" in flat and "str.w r1, [r4, #0xdc]" in flat and
          "movs r1, #0x14" in flat and
          (B.S_DMAGIC - B.S_SWAPS) // 4 == 0x14 and
          flat.index("ldr.w r0, [r4, #0xdc]") < flat.index("str.w r1, [r4, #0xdc]"),
          {"diag_magic": hex(B.TAIL_MAGIC),
           "tail_words": hex((B.S_DMAGIC - B.S_SWAPS) // 4)})

    # 8c. 2026-12-13b: "reported installed" must mean "the site word is ours".
    # The installer reads all three sites back after the sync, drops the D-cache
    # with the firmware's own raw helper, reads again and derives
    # S_INSTALL/S_FINST/S_CINST from that memory view.
    sw_stores = [flat.index(f"str.w r0, [r5, #{off:#04x}]")
                 for off in (B.S_KSW, B.S_FSW, B.S_CSW)]
    mem_stores = [flat.index(f"str.w r0, [r5, #{off:#04x}]")
                  for off in (B.S_KMEM, B.S_FMEM, B.S_CMEM)]
    check("installer_verify_after_sync",
          all(i > sync_at for i in sw_stores) and
          all(i > sync_at for i in mem_stores) and
          max(mem_stores) < log_at,
          {"sync": sync_at, "sw": sw_stores, "mem": mem_stores, "log": log_at})
    flush_ops = [i for i, (_, m, o) in enumerate(inst) if m == "blx"]
    check("installer_flush_between_views",
          len(flush_ops) == 1 and
          "movw ip, #0x{:x}".format(B.DCACHE_FLUSH & 0xFFFF) in flat and
          "movt ip, #0x{:x}".format(B.DCACHE_FLUSH >> 16) in flat and
          max(sw_stores) < flush_ops[0] < min(mem_stores),
          {"flush": flush_ops, "sw": sw_stores, "mem": mem_stores})
    flags_ok = True
    detail = {}
    for mem, inst_off, hook_word in ((B.S_KMEM, B.S_INSTALL, rep["new_bl"]),
                                     (B.S_FMEM, B.S_FINST, rep["new_fb"]),
                                     (B.S_CMEM, B.S_CINST, rep["new_cons"])):
        m_at = flat.index(f"str.w r0, [r5, #{mem:#04x}]")
        want = "movw r1, #0x{:x}".format(int(hook_word, 16) & 0xFFFF)
        w_at = flat.index(want, m_at)
        s_at = flat.index(f"str r0, [r5, #{inst_off:#04x}]", w_at)
        detail[hex(inst_off)] = (m_at, w_at, s_at)
        flags_ok = flags_ok and m_at < w_at < s_at and "cmp r0, r1" in flat[w_at:s_at]
    check("installer_verify_flags_from_readback",
          flags_ok and B.S_INSTALL == 0x30 and B.S_FINST == 0x5C and
          B.S_CINST == 0x74, detail)
    # The cache helpers are the firmware's own raw functions: the constants come
    # from the resolver and their entries are checked against program.bin.
    dc_off = A.runtime_to_program_link(B.DCACHE_FLUSH) - 0x04000000
    ic_off = A.runtime_to_program_link(B.ICACHE_INV) - 0x04000000
    check("installer_firmware_cache_helpers",
          B.DCACHE_FLUSH == A.program_link_to_runtime(0x044CAF3C) and
          B.ICACHE_INV == A.program_link_to_runtime(0x044CB110) and
          prog[dc_off:dc_off + 4] == bytes.fromhex("f0432de9") and
          prog[ic_off:ic_off + 4] == bytes.fromhex("04e02de5"),
          {"dcache": hex(B.DCACHE_FLUSH), "dcache_prologue": prog[dc_off:dc_off + 4].hex(),
           "icache": hex(B.ICACHE_INV), "icache_prologue": prog[ic_off:ic_off + 4].hex()})
    sync_all = dis(blob[B.SYNC_OFF:B.SYNC_OFF + rep["sync_len"]], B.SYNC_VA)
    flat_sync = [m + " " + o for _, m, o in sync_all]
    check("sync_uses_firmware_icache",
          flat_sync[-7:] == [
              "movw ip, #0x{:x}".format(B.HELPER_VA & 0xFFFF),
              "movt ip, #0x{:x}".format(B.HELPER_VA >> 16), "blx ip",
              "movw ip, #0x{:x}".format(B.ICACHE_INV & 0xFFFF),
              "movt ip, #0x{:x}".format(B.ICACHE_INV >> 16), "blx ip",
              "pop {r4, r5, r6, r7, pc}"],
          flat_sync[-8:])
    check("stub_close_sites",
          [m + " " + o for _, m, o in kstub].count(f"bl #{B.CLOSE_VA:#x}") == 2 and
          "movs r0, #1" in [m + " " + o for _, m, o in kstub] and
          "movs r0, #2" in [m + " " + o for _, m, o in kstub],
          {"close_calls": [m + " " + o for _, m, o in kstub].count(f"bl #{B.CLOSE_VA:#x}")})
    check("stub_armed_release_snapshot",
          "ldr.w r1, [r3, #0x8c]" in [m + " " + o for _, m, o in kstub] and
          "str.w r1, [r3, #0xbc]" in [m + " " + o for _, m, o in kstub],
          kstub[-10:])
    # 2026-12-13b: the disarm scan asks for exactly one reload (S_RELOG guard +
    # one guard store).  This is the only way a log can exist that was written
    # after a key scan ran, i.e. that proves the patched site executes.
    flat_ks0 = [m + " " + o for _, m, o in kstub]
    disarm = flat_ks0.index("str.w r1, [r3, #0x88]")
    relog = flat_ks0.index("ldr.w r1, [r3, #0xd8]")
    guard_store = [i for i, x in enumerate(flat_ks0) if x == "str r0, [r1]"]
    check("stub_verify_reload",
          B.S_RELOG == 0xD8 and disarm < relog < min(guard_store) and
          "cbnz r1, #{:08x}".format(B.STUB_VA) not in flat_ks0 and
          flat_ks0.count("str r0, [r1]") == 1 and
          "movw r1, #0x{:x}".format(B.GUARD_VA & 0xFFFF) in flat_ks0 and
          "str.w r1, [r3, #0xd8]" in flat_ks0 and
          (flat_ks0.index("str.w r1, [r3, #0xd8]") < min(guard_store)),
          {"disarm": disarm, "relog": relog, "guard_store": guard_store})

    # Close reporter: it runs in the key-scan context, so the rule is absolute
    # -- no FS/log/cache call and no such target anywhere in the region.  The
    # forbidden set is first anchored in the real log body: LOG_VA is the FS
    # writer, and its callees are read from the image, not from the build.
    log_region = blob[B.LOG_OFF:B.LOG_OFF + rep["log_len"]]
    log_bls = [int(o.lstrip("#"), 16) for _, m, o in dis(log_region, B.LOG_VA)
               if m == "bl" and
               not (B.LOG_VA <= int(o.lstrip("#"), 16) < B.LOG_VA + rep["log_len"])]
    check("close_forbidden_set_is_the_fs_writer",
          log_bls == [B.FS_PARSE, B.FS_OPEN, B.FS_WRITE, B.FS_CLOSE, B.FS_FLUSH],
          [hex(t) for t in log_bls])
    forbidden = set(log_bls) | {B.LOG_VA, B.SYNC_VA}

    check("close_region_layout",
          B.DRAW_OFF < B.CLOSE_OFF < B.TEXT_OFF and
          B.CLOSE_OFF + 0xA0 <= B.TEXT_OFF and
          blob[B.CLOSE_OFF:B.CLOSE_OFF + 2] == bytes.fromhex("10b5"),
          {"close": hex(B.CLOSE_OFF), "text": hex(B.TEXT_OFF)})
    cl_blob = blob[B.CLOSE_OFF:B.CLOSE_OFF + 0xA0]
    cl = dis(cl_blob, B.CLOSE_VA)
    flat_cl = [m + " " + o for _, m, o in cl]
    # One named check per assertion (the 2026-12-13b build registered the same
    # name 20 times, so "108 checks" held only 89 distinct names).
    close_wants = [
        ("prologue", "push {r4, lr}"),
        ("reason_reg", "mov r4, r0"),
        ("state_movw", "movw r3, #0xd00"),
        ("state_movt", "movt r3, #0x847c"),
        ("cw0_load", "ldr r0, [r3, #0x3c]"),
        ("cw0_store", "str.w r0, [r3, #0x94]"),
        ("cw3_load", "ldr r0, [r3, #0x20]"),
        ("cw3_store", "str.w r0, [r3, #0x98]"),
        ("csettle_load", "ldr r0, [r3, #0x78]"),
        ("csettle_store", "str.w r0, [r3, #0x9c]"),
        ("cflags_load", "ldr r0, [r3, #0x1c]"),
        ("cflags_store", "str.w r0, [r3, #0xa0]"),
        ("carmed_load", "ldr.w r0, [r3, #0x88]"),
        ("carmed_store", "str.w r0, [r3, #0xa4]"),
        ("cdrawn_load", "ldr r0, [r3, #0x7c]"),
        ("cdrawn_store", "str.w r0, [r3, #0xa8]"),
        ("cdirty_load", "ldr r0, [r3, #0x44]"),
        ("cdirty_store", "str.w r0, [r3, #0xac]"),
        ("creason_store", "str.w r4, [r3, #0xb0]"),
        ("close_count", "str r0, [r3, #8]"),
        ("reason_cmp", "cmp r4, #2"),
        ("logkind", "str.w r0, [r3, #0xb4]"),
        ("closelog", "str.w r0, [r3, #0xb8]"),
        ("guard_movw", "movw r5, #0xe00"),
        ("guard_movt", "movt r5, #0x847c"),
        ("guard_clear", "movs r0, #0"),
        ("guard_store", "str r0, [r5]"),
        ("epilogue", "pop {r4, pc}"),
    ]
    for idx, (sem, want) in enumerate(close_wants, 1):
        check(f"close_code_{idx:02d}_{sem}", want in flat_cl,
              {"want": want, "code": flat_cl[:40]})
    check("close_snapshot_before_clear",
          flat_cl.index("str.w r0, [r3, #0xa0]") < flat_cl.index("bic r0, r0, #1") and
          flat_cl.index("str.w r0, [r3, #0xa0]") < flat_cl.index("str.w r0, [r3, #0xb8]"),
          flat_cl[:40])
    # The guard clear is the last store: no copy and no call after it.
    check("close_guard_is_last",
          flat_cl.index("str.w r0, [r3, #0xb8]") < flat_cl.index("movw r5, #0xe00") and
          flat_cl.index("pop {r4, pc}") == flat_cl.index("movw r5, #0xe00") + 4,
          flat_cl[-8:])
    check("close_no_branch_link",
          not [1 for _, m, _ in cl if m == "bl"],
          [m + " " + o for _, m, o in cl if m == "bl"])
    hits = forbidden_refs(cl_blob, B.CLOSE_VA, forbidden)
    check("close_no_fs_target", not hits, hits)
    # Same rule for the rest of the key-scan context (stub + swap), with the
    # exact code lengths so the scan stays inside each function.
    ctx_hits = []
    for name, off, va, length in (
            ("stub", B.STUB_OFF, B.STUB_VA, len(B.build_stub())),
            ("swap", B.SWAP_OFF, B.SWAP_VA, len(B.build_swap()))):
        ctx_hits += [(name,) + h for h in
                     forbidden_refs(blob[off:off + length], va, forbidden)]
    check("keyscan_context_no_fs_target", not ctx_hits, ctx_hits)
    check("close_log_source_low",
          B.LOWBUF < 0x10000000 and B.LOWBUF == 0x0639A140,
          {"lowbuf": hex(B.LOWBUF)})
    # Snapshot sources: word0 [ks+0x00] -> S_PREV_AF -> S_CW0, word3 [ks+0x0C]
    # -> S_W3 -> S_CW3.  KEY_STATE and the 0x54 struct are checked against
    # program.bin above, so these offsets do not prove themselves.
    flat_ks = [m + " " + o for _, m, o in kstub]
    check("close_snapshot_sources",
          "ldr r0, [r4]" in flat_ks and "str r0, [r3, #0x3c]" in flat_ks and
          "ldr r2, [r4, #0xc]" in flat_ks and "str r2, [r3, #0x20]" in flat_ks,
          flat_ks[:16])
    check("close_reason_two_paths",
          "cmp r4, #2" in flat_cl and "str.w r4, [r3, #0xb0]" in flat_cl and
          flat_ks.count(f"bl #{B.CLOSE_VA:#x}") == 2 and
          "movs r0, #1" in flat_ks and "movs r0, #2" in flat_ks,
          {"close_calls": flat_ks.count(f"bl #{B.CLOSE_VA:#x}")})

    # 10. first-frame simulation must prove 60 passes / no EGL, then freeze,
    # and the 24-look window/scroll/font draws.
    sim = subprocess.run([sys.executable, os.path.join(BASE, "g95-tools", "g95_menu_draw_sim.py")],
                         capture_output=True, text=True, timeout=180)
    out = sim.stdout + sim.stderr
    check("sim_pass", sim.returncode == 0 and "MENU DRAW SIM PASS" in out,
          out[-400:])
    check("sim_settle", "settle: 60 passes, no EGL; 61st suppresses and waits" in out,
          out[-600:])
    check("sim_hold", "swap hold: eglWaitClient each frame; cap releases the swap" in out,
          out[-600:])
    check("sim_serial",
          "serial signature 0x4C123456/0x4C335800" in out and
          "new signature serial" in out, out[-600:])
    check("sim_25_looks", "25 steps cover every look, serial monotonic" in out,
          out[-800:])
    check("sim_scroll", "scrolled window shows items 3..5" in out, out[-800:])
    check("sim_font_draw", "font-rendered strings" in out, out[-800:])
    check("sim_consumer_state", "state/serial untouched" in out, out[-800:])
    check("sim_load_window_incident",
          "load window control: unmasked load press closes the menu (incident)" in out,
          out[-900:])
    check("sim_load_window_playback",
          "load window: held Playback masked, menu stays open, next press closes" in out,
          out[-900:])
    check("sim_load_window_afae",
          "load window: AF/AE held at load cannot open, next press opens" in out,
          out[-900:])
    check("sim_swap_counter",
          "swap counter: entry count advances independently of settle" in out,
          out[-900:])
    check("sim_hold_reason", "swap hold: cap records reason 3" in out, out[-900:])
    check("sim_close_log_set",
          "close log: SET close snapshots keys/settle/flags in RAM only" in out,
          out[-900:])
    check("sim_close_log_playback",
          "close log: Playback close keeps DIRTY, records reason 1" in out,
          out[-900:])
    check("sim_installer_verify",
          "installer: plain install logs kind 1" in out and
          "installer: unpatched site reports install 0 from the read-back" in out,
          out[-900:])
    check("sim_verify_reload",
          "verify reload: disarming asks for one reload, never a second" in out,
          out[-900:])
    check("sim_auto_open_off",
          "auto-open off: stray SET at load cannot close" in out, out[-900:])
    check("sim_incident_set_close",
          "incident replay: SET-close signature CLOSE=1 DIRTY=0" in out, out[-900:])
    # The close path must not write the card; the installer does, and it names
    # the payload it writes.
    check("sim_installer_plain", "installer: plain install logs kind 1" in out,
          out[-900:])
    check("sim_installer_close",
          "installer: close snapshot logged from the UI context, kind 2" in out,
          out[-900:])
    check("sim_installer_tail_keep",
          "installer: body init keeps the diagnostic tail" in out, out[-900:])
    check("sim_installer_tail_init",
          "installer: foreign tail magic is zeroed" in out, out[-900:])

    names = [c["name"] for c in CHECKS]
    dupes = sorted({n for n in names if names.count(n) > 1})
    check("check_names_unique", not dupes, {"dupes": dupes, "total": len(names)})
    names = [c["name"] for c in CHECKS]
    distinct = sorted(set(names))

    report = {
        "date": "2026-12-13",
        "plugin": B.OUT, "sha256": sha, "size": len(blob),
        "checks": CHECKS,
        "checks_total": len(CHECKS),
        "checks_distinct": len(distinct),
        "sim_output_tail": out[-900:],
        "pass": True,
        "notes": "rule 10: hook bytes/mode/prologue/ABI + first-frame sequence; "
                 "look table/strings/font/24 tables and scroll window verified "
                 "against the built image; KEY_STATE and the 0x54 struct boundary "
                 "are derived from program.bin (literal pool 0x04270FB4 + 0x54, "
                 "unique literal 0x06258348, pc-load refs), not from the build's "
                 "own constants; the +0x00/+0x0C word offsets are the KSN3/KSN5 "
                 "hardware-probe facts and are only checked to lie inside that "
                 "struct; sim stub bx lr is only used for the call-frame test, "
                 "the EGL precondition is the settle window + real entry bytes. "
                 "2026-12-13b: the close reporter is RAM-only (the FS/log targets "
                 "it must not reach are read from the image's own log body) and "
                 "the installer writes the state, naming a close snapshot with "
                 "S_LOGKIND=2; the diagnostic tail (S_SWAPS..S_DMAGIC) is one "
                 "own-magic block that survives reloads; the first load presets "
                 "playback mode only (auto-open is a build switch, default off; "
                 "report field auto_open=false).",
    }
    open(REPORT, "w", encoding="utf-8").write(json.dumps(report, indent=2))
    print(f"PREFLIGHT PASS: {len(CHECKS)} checks, {len(distinct)} distinct names; "
          f"report {REPORT}")


if __name__ == "__main__":
    main()
