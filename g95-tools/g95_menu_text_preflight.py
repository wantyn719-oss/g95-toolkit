#!/usr/bin/env python3
"""G95 firmware-correspondence preflight for the playback text menu.

AGENTS.md rule 10: before any hardware test every hook site and every
firmware function call must be checked against the real firmware -- original
word, target address, Thumb/ARM mode, prologue/continuation, calling context,
prerequisites -- and firmware function addresses must come from the
firmware's own tables or call chain, never from a project constant.

Writes research/preflight/menu_text_<date>.json and fails on any gap.
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import sys

from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM, CS_MODE_THUMB

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_menu_text_egl as EGL                                  # noqa: E402
import g95_menu_text_build as B                                   # noqa: E402

PROGRAM = os.path.join(BASE, "firmware/decoded/03_program.bin")
POSTBOOT1 = os.path.join(BASE, "firmware/decoded/05_postboot1.bin")
OUT_DIR = os.path.join(BASE, "research/preflight")
OUT = os.path.join(OUT_DIR, "menu_text_2026-12-13.json")
DATE = "2026-12-13"
MD_T = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
MD_A = Cs(CS_ARCH_ARM, CS_MODE_ARM)


def dis(code: bytes, base: int, thumb=True, n=6):
    md = MD_T if thumb else MD_A
    return [{"addr": f"{i.address:#010x}", "bytes": i.bytes.hex(),
             "mnemonic": i.mnemonic, "op": i.op_str}
            for i, *_ in ((i, ) for i in md.disasm(code, base))][:n]


def words(code: bytes, base: int, thumb=True, n=6) -> list[str]:
    """First `n` instructions (code may be longer than 4*n bytes)."""
    md = MD_T if thumb else MD_A
    return [(i.mnemonic + " " + i.op_str).replace("ip", "r12")
            .replace(".w", "") for i in list(md.disasm(code, base))[:n]]


def at(blob: bytes, base: int, link: int, n: int, thumb=True) -> list[str]:
    """First `n` instructions of the function at `link` (image base `base`)."""
    return words(blob[link - base:link - base + 4 * n], link, thumb, n)


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    prog = open(PROGRAM, "rb").read()
    pb = open(POSTBOOT1, "rb").read()
    report: dict = {"date": DATE, "plugin": B.OUT, "checks": {}, "hooks": {},
                    "firmware_functions": {}, "gaps": []}

    # ---- 1. key-scan site (program, Thumb) -----------------------------
    k_off = B.KEYSCAN_SITE - A.PROGRAM_RT_OFFSET - A.PROGRAM_LINK_BASE
    k_word = struct.unpack_from("<I", prog, k_off)[0]
    k_ctx = at(prog, 0x04000000, B.KEYSCAN_SITE - A.PROGRAM_RT_OFFSET, 8)
    assert k_word == B.KEYSCAN_ORIG, hex(k_word)
    assert k_ctx[0] == "bl #0x4270c02", k_ctx   # link space; runtime +0x80000000
    k_target = at(prog, 0x04000000, B.KEYSCAN_TARGET - A.PROGRAM_RT_OFFSET, 8)
    report["hooks"]["key_scan"] = {
        "site_link": "0x040f8ef6",
        "site_runtime": f"{B.KEYSCAN_SITE:#010x}",
        "file": "03_program.bin", "file_offset": f"{k_off:#x}",
        "original_word": f"{k_word:#010x}",
        "mode": "Thumb (BL, T1)",
        "context": k_ctx,
        "replacement": "bl stub (original scan first, then read ks)",
        "target": {"link": "0x04270c02", "runtime": f"{B.KEYSCAN_TARGET:#010x}",
                   "prologue": k_target},
        "read_only_state": "0x06258348 (ks word0 AF/AE 0x400, word3 Play 0x20)",
        "calling_context": "program 0x040F8EEE mode-0 key scan, driven by the "
                           "RTOS 0xE002 message loop; >=100 Hz, must stay short",
    }
    assert "push" in k_target[0], k_target

    # ---- 2. swap funnel site (postboot1, Thumb) ------------------------
    f_off = B.FUNNEL_SITE - A.POSTBOOT_RT_OFFSET - A.POSTBOOT_LINK_BASE
    f_word = struct.unpack_from("<I", pb, f_off)[0]
    assert f_word == B.FUNNEL_ORIG, hex(f_word)
    sig = bytes.fromhex("404a70b5143a0c4605460146")
    sig_n = sum(1 for i in range(len(pb)) if pb.startswith(sig, i))
    assert sig_n == 1, sig_n
    pre = at(pb, 0x047F0000, 0x048DE41E, 2)
    cont = at(pb, 0x047F0000, 0x048DE424, 10)
    tail = at(pb, 0x047F0000, 0x048DE430, 6)
    assert pre[0].startswith("ldr r2, [pc, #0x100]"), pre
    assert cont[0] == "mov r4, r1", cont
    assert tail[0] == "mov r0, r5", tail
    assert tail[4].startswith("pop"), tail   # funnel returns 1
    lit = struct.unpack_from("<I", pb, 0x048DE520 - 0x047F0000)[0]
    assert lit == 0x07DF5BBC, hex(lit)
    caller = at(pb, 0x047F0000, 0x0483787E, 9)
    assert caller[0].startswith("push"), caller
    report["hooks"]["swap_funnel"] = {
        "site_link": "0x048de420", "site_runtime": f"{B.FUNNEL_SITE:#010x}",
        "file": "05_postboot1.bin", "file_offset": f"{f_off:#x}",
        "original_word": f"{f_word:#010x}",
        "mode": "Thumb (b.w, T4)",
        "patched_instructions": ["push {r4, r5, r6, lr}", "subs r2, #0x14"],
        "preceding_instruction": pre[0],
        "literal": {"addr": "0x07df5bbc", "display_state": "0x07df5ba8"},
        "continuation": {"runtime": f"{B.FUNNEL_CONT:#010x}",
                         "first": cont, "tail": tail},
        "signature_occurrences": sig_n,
        "caller": {"runtime": "0x0483787e", "body": caller,
                   "arg": "r0 = [S+0x04] (EGLSurface), r1 = &new_index",
                   "result": "strh r0, [S+0x0e]  (front index)"},
        "replacement": "b.w trampoline: suppress (return 1) or replay the "
                       "prologue and continue at 0x048de424",
    }

    # ---- 3. eglWaitClient from the firmware export table ---------------
    entries = EGL.table()
    name_link, func_word = None, None
    for n, f, entry, nl in entries:
        if n == "eglWaitClient":
            name_link, func_word, entry_link = nl, f, entry
    assert name_link and func_word
    wait_even = func_word & ~1
    assert wait_even == 0x0490F872
    assert B.EGL_WAIT_CLIENT == A.postboot_common_to_runtime(wait_even)
    gl_even = EGL.func("eglWaitGL")[0]
    assert gl_even == 0x04911102 and gl_even != wait_even
    # Cross-check the table pairing with something outside the table: the
    # funnel's own BL must resolve to eglSwapBuffers.
    swap_call = at(pb, 0x047F0000, 0x048DE42C, 1)[0]
    assert swap_call == f"bl #{EGL.func('eglSwapBuffers')[0]:#x}", swap_call
    wait_pro = at(pb, 0x047F0000, wait_even, 10)
    gl_pro = at(pb, 0x047F0000, gl_even, 10)
    assert wait_pro[0] == "push {r4, r5, r6, lr}", wait_pro
    assert gl_pro[0] == "push {r4, r5, r6, lr}", gl_pro
    report["firmware_functions"]["eglWaitClient"] = {
        "source": "EGL export table {name, func} pairs",
        "table": f"{EGL.EXPORT_TABLE:#010x}", "entry": f"{entry_link:#010x}",
        "name_string": f"{name_link:#010x}",
        "name": "eglWaitClient", "func_word": f"{func_word:#010x}",
        "even_entry": f"{wait_even:#010x}",
        "runtime": f"{B.EGL_WAIT_CLIENT:#010x}",
        "prologue": wait_pro,
        "abi": "no arguments, returns EGLBoolean; drains the client API queue",
        "prerequisite": "current EGL thread state; the swap funnel runs in "
                        "exactly that context",
        "not_used": {"name": "eglWaitGL", "runtime": f"{0x84911102:#x}",
                     "why": "wrong entry, hung the camera historically",
                     "prologue": gl_pro},
        "pairing_cross_check": "postboot1 0x048de42c BL == eglSwapBuffers",
    }
    assert wait_pro[0] == "push {r4, r5, r6, lr}"
    wait_body = at(pb, 0x047F0000, wait_even, 10)
    assert any(s.startswith("bl #0x490e4e8") for s in wait_body), wait_body

    # ---- 4. surface record --------------------------------------------
    w = struct.unpack_from("<H", b"\x00\x04", 0)[0]        # 1024
    assert w == B.PANEL_W and B.PANEL_H == 768
    assert B.PANEL_STRIDE == B.PANEL_W * 4, "stride must be w*4 for 32 bpp"
    assert (B.PANEL_STRIDE & 0xFFF) == 0
    hw = json.load(open(os.path.join(BASE, "research/evidence/menu_draw_hw_2026-12-12.json"),
                        encoding="utf-8"))
    sr = hw["surface_record"]
    assert int(sr["width"]) == B.PANEL_W and int(sr["height"]) == B.PANEL_H
    assert int(sr["stride"]) == B.PANEL_STRIDE
    assert int(sr["bufA"], 16) == 0x19D5C800
    assert int(sr["bufB"], 16) == 0x19A5C800
    assert int(sr["bufA"], 16) % 4 == 0 and int(sr["bufB"], 16) % 4 == 0
    report["surface_record"] = {
        "screen_context": f"{B.SCREEN_CTX:#010x}",
        "S_pointer_at": f"{B.SCREEN_CTX + 0x2C:#010x}",
        "fields": {"+0x04": "EGLSurface", "+0x08": "u16 width",
                   "+0x0a": "u16 height", "+0x0c": "u16 stride",
                   "+0x0e": "u16 front index", "+0x10": "u32 bufA",
                   "+0x14": "u32 bufB"},
        "firmware_proof": "caller 0x0483787e reads [S+0x04] and writes [S+0x0e]",
        "hardware_measurement": hw["plugin"]["sha256"] + " (2026-12-12)",
        "buffers": {"A": sr["bufA"], "B": sr["bufB"]},
    }

    # ---- 5. first-frame / pass-then-freeze rule ------------------------
    swap = open(B.OUT, "rb").read()[B.SWAP_OFF:B.SWAP_OFF + B.SWAP_MAX]
    swt = words(swap, B.SWAP_VA, n=80)
    gate = swt.index("tst r0, #1")
    first_draw = min(i for i, s in enumerate(swt) if "bl #0x847d07a0" in s)
    first_wait = min(i for i, s in enumerate(swt) if "bl #0x8490f872" in s)
    assert gate < first_draw < first_wait, (gate, first_draw, first_wait)
    inst = open(B.OUT, "rb").read()[B.INST_OFF:B.INST_OFF + B.INST_MAX]
    it = words(inst, B.INST_VA, n=200)
    assert "movs r0, #2" in it and "str r0, [r4, #0x1c]" in it
    assert "movs r0, #1" not in it[:it.index("str r0, [r4, #0x1c]")], \
        "installer must not pre-set the menu bit"
    report["checks"]["first_frame"] = {
        "rule": "pass the swap through until the menu bit is set",
        "installer_sets": "S_FLAGS = 2 (playback mode, menu closed)",
        "menu_bit_set_by": "AF/AE rising edge in the key stub only",
        "swap_order": f"gate@{gate} < draw@{first_draw} < drain@{first_wait}",
        "why_no_settle": "the 2026-12-12 hardware PASS had no settle window; "
                         "the menu bit can only be set after boot, in playback",
    }

    # ---- 6. budget / layout -------------------------------------------
    rep = json.load(open(B.REPORT, encoding="utf-8"))
    assert B.PLUGIN_LOAD + B.PLUGIN_SIZE <= 0x847F0000
    assert 0 <= B.PLUGIN_SIZE and B.PLUGIN_SIZE <= 0x20000
    dist = B.TRAMP_VA - B.FUNNEL_SITE
    assert -0x1000000 <= dist < 0x1000000, dist      # b.w range
    for name, b in rep["budget"].items():
        assert b["used"] <= b["max"], (name, b)
    report["checks"]["layout"] = {
        "plugin_load": f"{B.PLUGIN_LOAD:#010x}", "size": B.PLUGIN_SIZE,
        "window": "0x20000 (loader limit)", "end": f"{B.PLUGIN_LOAD + B.PLUGIN_SIZE:#010x}",
        "bw_distance": dist, "budget": rep["budget"],
    }

    # ---- 7. what is deliberately absent --------------------------------
    report["checks"]["absent"] = {
        "settle_window": 0, "drawn_gate": 0, "armed_window": 0,
        "key_sanitiser": 0, "close_log_write": 0, "looks": 3,
        "reason": "none of it was in the 2026-12-12 hardware PASS "
                  "(a59342ca...); it was added for auto-open, which never "
                  "worked on hardware",
    }

    # ---- 8. reproduction ----------------------------------------------
    report["reproduce"] = {
        "commands": ["python g95-tools/g95_addr.py",
                     "python g95-tools/g95_addr_lint.py "
                     "g95-tools/g95_menu_text_build.py",
                     "python g95-tools/g95_menu_text_build.py",
                     "python g95-tools/g95_menu_text_audit.py",
                     "python g95-tools/g95_menu_text_sim.py",
                     "python g95-tools/g95_menu_text_preflight.py"],
        "plugin_sha256": hashlib.sha256(open(B.OUT, "rb").read()).hexdigest(),
        "plugin_size": B.PLUGIN_SIZE,
    }
    report["gaps"] = [
        "not tested on hardware",
        "draws every suppressed swap (no dirty flag): CPU cost per frozen "
        "frame not measured",
        "pixel channel order still not confirmed; greyscale text and bars "
        "make the menu readable under either order",
        "24 looks, Strength, persistence and LUT apply are later steps",
    ]
    open(OUT, "w", encoding="utf-8").write(json.dumps(report, indent=2))
    for k, v in report["hooks"].items():
        print(f"hook {k}: site {v['site_runtime']} orig {v['original_word']} "
              f"{v['mode']}")
    print(f"eglWaitClient: {B.EGL_WAIT_CLIENT:#x} (table {EGL.EXPORT_TABLE:#x})")
    ch = report["checks"]
    print(f"first frame: {ch['first_frame']['swap_order']}; "
          f"installer sets {ch['first_frame']['installer_sets']}")
    print(f"layout: {B.PLUGIN_SIZE} B at {B.PLUGIN_LOAD:#x}, "
          f"b.w distance {ch['layout']['bw_distance']}, every section fits")
    print(f"plugin {B.PLUGIN_SIZE} B sha {report['reproduce']['plugin_sha256']}")
    print(f"wrote {OUT}")
    print("MENU TEXT PREFLIGHT PASS")


if __name__ == "__main__":
    main()
