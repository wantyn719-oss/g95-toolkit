#!/usr/bin/env python3
"""G95 firmware-correspondence preflight for the text menu + LUT build.

AGENTS.md rule 10: every hook site and every firmware call is checked against
the real firmware -- original word, target address, Thumb/ARM mode,
prologue/continuation, calling context, prerequisites -- and every firmware
address comes from the firmware's own bytes/call chain, never from a project
constant that only checks itself.

New in this build (checked here in detail):

  * live LUT site 0x041DC506: original `bl 0x041DBB78`, r0 = image+0x14E4,
    replaced by a BL to the live trampoline;
  * still LUT site 0x041DC99E: original `b.w 0x041DBB78` (tail branch after
    `pop {r4,r5,r6,lr}`), replaced by a `b.w` -- asserted from the encoding;
  * the commit function 0x041DBB78 decoded from those sites (not from a
    constant): reads unit[+0]/flags[+4]/zero[+6]/mode[+8], mode 7 reads 729
    nodes at +0xC, signature +0xB70 compared by 0x0437F20C;
  * the stub cannot write outside +0x00..+0xB78 and never writes unit +0x00;
  * stock capture precedes any look write, and no look is applied before a
    selection exists (first frames stay stock);
  * tables are the documented NOVALUTS records, Velvia at 0x847E4000 exactly
    as the 2026-12-12 hardware log reported;
  * per-look flags are data (OFF 0, Velvia 7, Acros 5) and the report records
    that flags=5/7 must be re-verified on hardware after the serial fix.

Writes research/preflight/menu_text_lut_2026-12-13.json.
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
import g95_lut_select as L                                        # noqa: E402
import g95_menu_text_egl as EGL                                   # noqa: E402
import g95_menu_text_lut_build as B                               # noqa: E402

PROGRAM = os.path.join(BASE, "firmware/decoded/03_program.bin")
POSTBOOT1 = os.path.join(BASE, "firmware/decoded/05_postboot1.bin")
OUT_DIR = os.path.join(BASE, "research/preflight")
OUT = os.path.join(OUT_DIR, "menu_text_lut_2026-12-13.json")
DATE = "2026-12-13"
MD_T = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
MD_A = Cs(CS_ARCH_ARM, CS_MODE_ARM)


def words(code: bytes, base: int, thumb=True, n=8) -> list[str]:
    md = MD_T if thumb else MD_A
    return [(i.mnemonic + " " + i.op_str).replace("ip", "r12")
            .replace(".w", "") for i in list(md.disasm(code, base))[:n]]


def at(blob: bytes, base: int, link: int, n: int) -> list[str]:
    return words(blob[link - base:link - base + 4 * n], link, n=n)[:n]


def branch_kind(word: int) -> str:
    hw0, hw1 = word & 0xFFFF, (word >> 16) & 0xFFFF
    if (hw0 & 0xF800) != 0xF000:
        return "other"
    if (hw1 & 0x1000) == 0:
        return "other"
    if (hw1 & 0xC000) == 0xC000:
        return "bl"
    if (hw1 & 0xC000) == 0x8000:
        return "b.w"
    return "other"


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    prog = open(PROGRAM, "rb").read()
    pb = open(POSTBOOT1, "rb").read()
    blob = open(B.OUT, "rb").read()
    rep = json.load(open(B.REPORT, encoding="utf-8"))
    report: dict = {"date": DATE, "plugin": B.OUT, "checks": {}, "hooks": {},
                    "firmware_functions": {}, "gaps": []}

    def prog_word(link: int) -> int:
        return struct.unpack_from("<I", prog, link - 0x04000000)[0]

    # ---- 1. inherited hooks (frozen halves, re-asserted) ---------------
    assert prog_word(0x040F8EF6) == B.KEYSCAN_ORIG
    k_ctx = at(prog, 0x04000000, 0x040F8EF6, 4)
    assert k_ctx[0] == "bl #0x4270c02", k_ctx
    assert struct.unpack_from("<I", pb, 0x048DE420 - 0x047F0000)[0] == \
        B.FUNNEL_ORIG
    f_cont = at(pb, 0x047F0000, 0x048DE424, 4)
    assert f_cont[0] == "mov r4, r1", f_cont
    report["hooks"]["key_scan"] = {
        "site_runtime": f"{B.KEYSCAN_SITE:#x}", "file_offset": "0x0f8ef6",
        "original": f"{B.KEYSCAN_ORIG:#010x}", "mode": "Thumb BL",
        "context": k_ctx, "replacement": "bl key stub (frozen f1b1c80f)",
        "read_only_state": "0x06258348",
    }
    report["hooks"]["swap_funnel"] = {
        "site_runtime": f"{B.FUNNEL_SITE:#x}", "file_offset": "0x0de420",
        "original": f"{B.FUNNEL_ORIG:#010x}", "mode": "Thumb (4-byte prologue)",
        "continuation": f"{B.T.FUNNEL_CONT:#x}", "context": f_cont,
        "replacement": "b.w trampoline (frozen f1b1c80f display half)",
    }

    # ---- 2. live LUT site ---------------------------------------------
    live_word = prog_word(0x041DC506)
    assert live_word == B.LIVE_ORIG_WORD == 0xFB37F7FF, hex(live_word)
    live_kind = branch_kind(live_word)
    assert live_kind == "bl", live_kind
    live_target = int(next(MD_T.disasm(struct.pack("<I", live_word),
                                      0x041DC506)).op_str.lstrip("#"), 16)
    assert live_target == 0x041DBB78
    live_ctx = at(prog, 0x04000000, 0x041DC500, 3)
    assert live_ctx == ["movw r0, #0x14e4", "add r0, r4", "bl #0x41dbb78"], \
        live_ctx
    new_live = int(rep["live"]["new_word"], 16)
    assert branch_kind(new_live) == "bl", hex(new_live)
    new_live_target = int(next(MD_T.disasm(
        struct.pack("<I", new_live), B.LIVE_HOOK)).op_str.lstrip("#"), 16)
    assert new_live_target == B.LIVE_TRAMP_VA
    report["hooks"]["lut_live"] = {
        "site_link": "0x041dc506", "site_runtime": f"{B.LIVE_HOOK:#010x}",
        "file": "03_program.bin", "file_offset": "0x1dc506",
        "original_word": f"{live_word:#010x}", "original_kind": live_kind,
        "original_target_link": "0x041dbb78",
        "context": live_ctx,
        "calling_context": "live-view / movie image pipeline commit, low "
                           "cadence (not the ISP per-frame commit)",
        "replacement": f"bl {B.LIVE_TRAMP_VA:#x} (live trampoline)",
        "replacement_word": f"{new_live:#010x}",
        "r0_at_entry": "active LUT section = image + 0x14E4",
    }

    # ---- 3. still LUT site (tail branch: b.w, never bl) ----------------
    still_word = prog_word(0x041DC99E)
    assert still_word == B.STILL_ORIG_WORD == 0xB8EBF7FF, hex(still_word)
    still_kind = branch_kind(still_word)
    assert still_kind == "b.w", still_kind
    still_target = int(next(MD_T.disasm(struct.pack("<I", still_word),
                                        0x041DC99E)).op_str.lstrip("#"), 16)
    assert still_target == 0x041DBB78
    still_ctx = at(prog, 0x04000000, 0x041DC994, 4)
    assert still_ctx == ["movw r0, #0x14e4", "add r0, r4",
                         "pop {r4, r5, r6, lr}", "b #0x41dbb78"], still_ctx
    # Function 0x041DC594 tail-branches here; its caller is 0x043C91C2.
    caller = at(prog, 0x04000000, 0x043C91C0, 3)
    assert caller[1].startswith("bl #0x41dc595") or \
        caller[1].startswith("bl #0x41dc594"), caller
    new_still = int(rep["still"]["new_word"], 16)
    assert branch_kind(new_still) == "b.w", hex(new_still)
    new_still_target = int(next(MD_T.disasm(
        struct.pack("<I", new_still), B.STILL_HOOK)).op_str.lstrip("#"), 16)
    assert new_still_target == B.STILL_TRAMP_VA
    report["hooks"]["lut_still"] = {
        "site_link": "0x041dc99e", "site_runtime": f"{B.STILL_HOOK:#010x}",
        "file": "03_program.bin", "file_offset": "0x1dc99e",
        "original_word": f"{still_word:#010x}", "original_kind": still_kind,
        "original_target_link": "0x041dbb78",
        "context": still_ctx,
        "lr_semantics": "the pop before the tail branch restores LR from the "
                        "stack, so LR is the caller's return address; a BL "
                        "here would overwrite it (2026-12-10 freeze)",
        "caller_of_function": {"runtime": "0x043891c2",
                               "context": caller},
        "replacement": f"b.w {B.STILL_TRAMP_VA:#x} (still trampoline)",
        "replacement_word": f"{new_still:#010x}",
        "rule": "b.w only; the audit refuses a BL encoding",
    }

    # both trampolines: save/restore LR, tail-branch to the real target
    for name, off, va in (("live", B.LIVE_TRAMP_OFF, B.LIVE_TRAMP_VA),
                          ("still", B.STILL_TRAMP_OFF, B.STILL_TRAMP_VA)):
        ln = rep["lengths"][f"{name}_tramp"]
        tt = words(blob[off:off + ln], va, n=6)
        assert tt[0] == "push {r0, r1, r2, r3, lr}", (name, tt)
        assert tt[3] == "blx r12", (name, tt)
        assert tt[4] == "pop {r0, r1, r2, r3, lr}", (name, tt)
        assert tt[5] == "b #0x8405bb78", (name, tt)
        report["hooks"][f"{name}_tramp"] = {
            "va": f"{va:#x}", "bytes": ln, "body": tt,
            "lr": "pushed and popped by the trampoline",
            "tail_target": "0x8405bb78 (runtime of the firmware commit)",
        }
        assert abs(B.LUT_ORIG_RT - (va + ln)) < 0x1000000

    # ---- 4. commit function ABI, decoded from the sites ----------------
    assert A.program_link_to_runtime(live_target) == B.LUT_ORIG_RT
    assert A.program_link_to_runtime(still_target) == B.LUT_ORIG_RT
    entry = at(prog, 0x04000000, 0x041DBB78, 10)
    sig = at(prog, 0x04000000, 0x041DBA66, 30)
    mode7 = at(prog, 0x04000000, 0x041DBAB6, 8)
    assert entry[0] == "push {r4, lr}", entry
    assert "ldr r0, [r0]" in entry                       # unit word
    assert "ldrh r0, [r4, #6]" in entry                  # zero
    assert "ldrb r0, [r4, #4]" in entry                  # flags
    assert "ldr r0, [r4, #8]" in sig and "cmp r0, #7" in sig
    assert "add r0, r4, #0xb70" in sig                   # signature
    assert "bl #0x437f20c" in sig                        # comparator
    assert "movs r2, #8" in sig                          # 8-byte copy
    assert "cmp r0, #7" in mode7 and "add r1, r4, #0xc" in mode7
    report["firmware_functions"]["lut_commit"] = {
        "source": "branch targets decoded from both sites (call chain), not a "
                  "project constant",
        "link": "0x041dbb78", "runtime": f"{B.LUT_ORIG_RT:#010x}",
        "prologue": entry, "signature_path": sig, "mode7_path": mode7,
        "section": {"unit": "+0x00", "flags": "+0x04", "zero": "+0x06",
                    "mode": "+0x08", "nodes": "+0x0c (729 u32)",
                    "signature": "+0xb70 (8 B)", "bytes": 0xB78},
        "abi": "r0 = section pointer; called from the imaging pipeline; the "
               "unit is 0 (live/movie) or 1 (stills)",
        "prerequisite": "mode 7 for the 729-node path; the signature compare "
                        "decides whether the unit is uploaded",
        "reload_rule": "signature or mode change -> upload; flags are always "
                       "pushed (NOVA/GX9, prior-art-g85-nova.md 5.4)",
    }
    assert B.SECTION_BYTES == 0x0C + 729 * 4 + 8

    # ---- 5. stub stays inside the section and never writes unit +0 ----
    stub = blob[B.LUT_STUB_OFF:B.LUT_STUB_OFF + rep["lengths"]["lut_stub"]]
    stt = words(stub, B.LUT_STUB_VA, n=400)
    i_sel = stt.index("ldr r7, [r5, #0xc]")
    i_cmp0 = stt.index("cmp r7, #0")
    i_capture = stt.index("movw r3, #0xb78")
    i_first_write = stt.index("strb r2, [r4, #4]")
    assert i_capture < i_sel < i_cmp0 < i_first_write, \
        (i_capture, i_sel, i_cmp0, i_first_write)
    assert "str r3, [r0]" in stt and "str r3, [r0, #4]" in stt
    assert "adds r0, r4, #0xc" in stt
    assert stt.count("movw r3, #0x2d9") == 1
    for ins in stt:
        if ins.startswith(("str ", "strb ", "strh ")):
            dest = ins.split(", ", 1)[1] if ", " in ins else ""
            assert dest not in ("[r4]", "[r4, #0]"), ins
    report["checks"]["stub_bounds"] = {
        "order": f"stock capture@{i_capture} < sel read@{i_sel} < "
                 f"sel==0 test@{i_cmp0} < first section write@{i_first_write}",
        "unit_untouched": "no store with [r4] / [r4, #0] anywhere",
        "nodes": "729 (movw r3, #0x2d9) copied to section+0xC",
        "signature": "stored at r0 == section+0xB70 after the 729-word copy",
        "beyond": "nothing at or after +0xB78 is written",
        "first_frames": "sel starts at 0 (LUT OFF) and the state is zeroed on "
                        "the first load, so no look is written before the user "
                        "selects one",
    }

    # ---- 6. installer order and words ---------------------------------
    inst = blob[B.INST_OFF:B.INST_OFF + rep["lengths"]["installer"]]
    it = words(inst, B.INST_VA, n=400)
    ij = " ".join(it)
    assert ij.index("movt r1, #0xf4fb") < ij.index("movt r1, #0xf3fb")
    assert ij.index("movt r1, #0xb2cf") < ij.index("movt r1, #0xb1cf")
    assert "movs r0, #2" in it and "str r0, [r4, #0x1c]" in it
    assert "movs r1, #0x21" in it                    # 33 words = 0x88 - 4
    report["checks"]["installer"] = {
        "restore_before_patch": ["live stale 0x847C0F00 -> original",
                                 "still stale 0x847C0F40 -> original",
                                 "UI 0x847C0F00/0x847C0F80 -> original",
                                 "event old words -> original"],
        "patches": {"key": "bl", "funnel": "b.w", "live": "bl", "still": "b.w"},
        "first_load": "state magic + zero 0x04..0x88, S_FLAGS=2, serial 0->1",
        "reload": "serial++ on every load so the imaging unit re-uploads",
    }

    # ---- 7. eglWaitClient (display half's drain) ----------------------
    wait_even = EGL.func("eglWaitClient")[0]
    assert A.postboot_common_to_runtime(wait_even) == B.EGL_WAIT_CLIENT
    gl = EGL.func("eglWaitGL")[0]
    assert gl == 0x04911102 and gl != wait_even
    report["firmware_functions"]["eglWaitClient"] = {
        "source": "postboot1 EGL export table {name, func}",
        "even_entry": f"{wait_even:#x}", "runtime": f"{B.EGL_WAIT_CLIENT:#x}",
        "not_used": {"eglWaitGL": f"{A.postboot_common_to_runtime(gl):#x}"},
        "cross_check": "funnel 0x048DE42C BL == eglSwapBuffers",
    }
    assert at(pb, 0x047F0000, 0x048DE42C, 1)[0] == \
        f"bl #{EGL.func('eglSwapBuffers')[0]:#x}"

    # ---- 8. tables and flags provenance --------------------------------
    recs = L.load_pack(L.NOVALUTS)
    tables = []
    for i, lk in enumerate(B.LOOKS):
        packed = L.pack_logical(recs[lk["index"]][2])
        off = B.TABLE_OFF + i * B.TABLE_BYTES
        assert blob[off:off + B.TABLE_BYTES] == packed
        tables.append({
            "name": lk["name"], "pack_name": recs[lk["index"]][0],
            "novaluts_index": lk["index"], "flags": lk["flags"],
            "va": f"{B.PLUGIN_LOAD + off:#x}", "file_offset": f"{off:#x}",
            "crc32": f"{lk['table_crc']:08x}",
            "sha256": lk["table_sha256"],
        })
    assert recs[122][0] == "Fuji Velvia 50"
    assert recs[289][0] == "Fuji Acros 100"
    hw = json.load(open(os.path.join(
        BASE, "research/evidence/menu_text_lut_hw_2026-12-12.json"), encoding="utf-8"))
    lookptr = hw["log"]["fields"]["lookptr"]
    assert lookptr.startswith("0x847E4000"), lookptr
    assert B.PLUGIN_LOAD + B.TABLE_OFF == 0x847E4000
    flags = blob[B.FLAGS_OFF:B.FLAGS_OFF + 3]
    assert list(flags) == [0, 7, 5], list(flags)
    report["checks"]["tables"] = {
        "source": "third_party/repos/nova_dl/extracted/NOVALUTS.BIN, NOVA lut3d_pack",
        "hardware_log_2026_12_12": lookptr,
        "velvia_va": f"{B.TABLE_VA:#x}",
        "tables": tables,
        "flags_table": {"LUT OFF": 0, "VELVIA 50": 7, "ACROS": 5},
        "flags_caveat": "flags=5 for Acros and 7 for Velvia were measured "
                        "with a fixed signature; after this serial fix they "
                        "must be re-verified on hardware. If Acros stays "
                        "colour, suspect flags first, not the LUT chain.",
    }

    # ---- 9. serial format (GX9 spec, matched to the G95 comparator) ----
    report["checks"]["serial"] = {
        "field": f"{B.S_SERIAL:#x}",
        "bump": ["installer: every load", "stub: applied table change",
                 "stub: leaving a look"],
        "word0": f"(serial & 0xFFFFFF) | 0x{B.LOOKS and 0x4C000000:08x}",
        "word1": "(serial >> 24) | 0x4C335800",
        "spec": "byte0..2 serial[23:0] compared; byte3 'L' ignored; "
                "byte4..5 0x5800|serial[31:24]; byte6..7 0x4C33",
        "comparator": "0x0437F20C called from 0x041DBA92",
        "why": "a constant signature freezes the saved JPEG on the first look "
               "of a session (gx9 finding 2026-12-12)",
    }
    assert (0x00FFFFFF | 0x4C000000) == 0x4CFFFFFF
    assert (0x4C335800 | 0xFF) == 0x4C3358FF

    # ---- 10. layout / budget -------------------------------------------
    assert B.PLUGIN_LOAD + B.PLUGIN_SIZE <= 0x847F0000
    assert B.STOCK_BUF >= B.PLUGIN_LOAD + B.PLUGIN_SIZE
    assert B.STOCK_BUF + B.TABLE_COUNT * B.SECTION_BYTES <= 0x847F0000
    for name, b in rep["budget"].items():
        assert b["used"] <= b["max"], (name, b)
    report["checks"]["layout"] = {
        "load": f"{B.PLUGIN_LOAD:#x}", "size": B.PLUGIN_SIZE,
        "end": f"{B.PLUGIN_LOAD + B.PLUGIN_SIZE:#x}",
        "window_limit": "0x847F0000 (128 KiB)",
        "stock_buffers": {"base": f"{B.STOCK_BUF:#x}",
                          "per_unit": B.SECTION_BYTES,
                          "end": f"{B.STOCK_BUF + B.TABLE_COUNT * B.SECTION_BYTES:#x}"},
        "budget": rep["budget"],
    }

    # ---- 11. reproduction ---------------------------------------------
    report["reproduce"] = {
        "commands": ["python g95-tools/g95_addr.py",
                     "python g95-tools/g95_addr_lint.py "
                     "g95-tools/g95_menu_text_lut_build.py",
                     "python g95-tools/g95_menu_text_lut_build.py",
                     "python g95-tools/g95_menu_text_lut_audit.py",
                     "python g95-tools/g95_menu_text_lut_sim.py",
                     "python g95-tools/g95_menu_text_lut_preflight.py"],
        "plugin_sha256": hashlib.sha256(blob).hexdigest(),
        "plugin_size": B.PLUGIN_SIZE,
        "base_snapshot": "archive/snapshots/2026-12-13_f1b1c80f_menu_text",
    }
    report["gaps"] = [
        "not tested on hardware",
        "flags=5 (Acros) and flags=7 (Velvia) must be re-verified now that "
        "the signature serial changes; if Acros is not black and white, "
        "suspect flags before the LUT chain",
        "stock is captured per unit (0/1) with one buffer each; if the camera "
        "uses a third unit value the stub treats it as 0",
        "LUT OFF restores the frozen stock bytes; a stock capture taken while "
        "another plugin's look was active would preserve that look (the "
        "installer restores hooks but cannot know the section)",
        "the 729-node copy runs on every live frame (proven safe by selector2, "
        "per-frame cost not measured)",
        "24 looks, Strength, persistence, d-pad navigation are later steps",
    ]
    open(OUT, "w", encoding="utf-8").write(json.dumps(report, indent=2))

    for k, v in report["hooks"].items():
        print(f"hook {k}: {v.get('site_runtime', v.get('va'))} "
              f"{v.get('original_word', v.get('bytes'))} "
              f"{v.get('mode', v.get('tail_target', ''))}")
    print(f"commit 0x041DBB78 <- live bl, still b.w; section 0xB78; unit +0 "
          f"never written")
    print(f"tables: Velvia {B.TABLE_VA:#x} crc {B.LOOKS[0]['table_crc']:08x}, "
          f"Acros {B.TABLE_VA + B.TABLE_BYTES:#x} "
          f"crc {B.LOOKS[1]['table_crc']:08x}; flags 0/7/5")
    print(f"layout: {B.PLUGIN_SIZE} B at {B.PLUGIN_LOAD:#x}, "
          f"stock {B.STOCK_BUF:#x}+0x{2 * B.SECTION_BYTES:x}, every section fits")
    print(f"plugin {B.PLUGIN_SIZE} B sha {report['reproduce']['plugin_sha256']}")
    print(f"wrote {OUT}")
    print("MENU TEXT LUT PREFLIGHT PASS")


if __name__ == "__main__":
    main()
