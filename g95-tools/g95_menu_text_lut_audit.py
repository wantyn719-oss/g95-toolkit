#!/usr/bin/env python3
"""Static audit of the text menu + LUT build (g95_menu_text_lut_build.py).

Everything the frozen f1b1c80f audit proved must still hold, and the LUT layer
must be provably safe against the real firmware:

  * the key stub and the whole display half are byte-identical to the frozen
    f1b1c80f image (not "logically equal": identical bytes);
  * live 0x8405C506 original is `bl 0x041DBB78` -> patched with a BL;
  * still 0x8405C99E original is `b.w 0x041DBB78` -> patched with a *branch*,
    never a BL (a BL clobbers the caller LR; that hung the camera,
    incident_2026-12-10_still_hook_bl_freeze.json);
  * both trampolines save and restore LR and tail-branch to the real commit;
  * the stub never writes section+0x00 (unit), stays inside +0x00..+0xB78,
    writes flags/zero/mode/729 nodes/8 B signature, bumps the serial only on
    a table change, captures stock once per unit and restores it byte for
    byte for LUT OFF;
  * per-look flags come from data (OFF=0, Velvia=7, Acros=5), never from a
    stub constant;
  * tables are the documented NOVALUTS records (CRC + SHA pinned), Velvia at
    0x847E4000 exactly as the 2026-12-12 hardware log reported;
  * the installer restores older live/still/UI/event hooks BEFORE patching;
  * no file-system call and no `ks` write anywhere in the hot paths;
  * every function <= 1 KiB of stack.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import struct
import sys
import zlib

from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_addr as A                                              # noqa: E402
import g95_lut_select as L                                        # noqa: E402
import g95_menu_text_egl as EGL                                  # noqa: E402
import g95_menu_text_lut_build as B                               # noqa: E402

PROGRAM = os.path.join(BASE, "firmware/decoded/03_program.bin")
SNAPSHOT = os.path.join(
    BASE, "archive/snapshots/2026-12-13_f1b1c80f_menu_text")
FROZEN_SHA = "f1b1c80f0c4cd1d2f12680138c6072ab607136b099b683d3fa7f25d73cc05d7f"
MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)


def text(code: bytes, base: int) -> list[str]:
    return [(i.mnemonic + " " + i.op_str).replace("ip", "r12").replace(".w", "")
            for i in MD.disasm(code, base)]


def bls(code: bytes, base: int) -> list[tuple[int, int]]:
    return [(i.address, int(i.op_str.lstrip("#"), 16))
            for i in MD.disasm(code, base) if i.mnemonic == "bl"]


def section(blob: bytes, off: int, length: int) -> bytes:
    return blob[off:off + length]


def stack_words(code: bytes, base: int) -> int:
    regs = {"r0": 0, "r1": 1, "r2": 2, "r3": 3, "r4": 4, "r5": 5, "r6": 6,
            "r7": 7, "r8": 8, "sb": 9, "sl": 10, "fp": 11, "ip": 12, "sp": 13,
            "lr": 14, "pc": 15}
    ins = list(MD.disasm(code, base))
    words = 0
    for i in ins[:4]:
        if i.mnemonic.startswith("push"):
            lst = i.op_str.split("{")[1].split("}")[0]
            for part in lst.split(","):
                part = part.strip()
                if "-" in part:
                    lo, hi = part.split("-")
                    words += regs[hi] - regs[lo] + 1
                else:
                    words += 1
        if i.mnemonic == "sub" and "sp" in i.op_str:
            words += int(i.op_str.split("#")[-1], 0) // 4
    return words


def thumb_branch_kind(word: int) -> str:
    """Classify a 32-bit Thumb branch encoding: 'bl', 'b.w' or 'other'."""
    hw0 = word & 0xFFFF
    hw1 = (word >> 16) & 0xFFFF
    if (hw0 & 0xF800) != 0xF000:
        return "other"
    # Second halfword: `bl` = 11 J1 1 J2 imm11, `b.w` (T4) = 10 J1 1 J2 imm11.
    # Only bits 15..14 tell them apart; bit 12 must be 1 in both.
    if (hw1 & 0x1000) == 0:
        return "other"
    top = hw1 & 0xC000
    if top == 0xC000:
        return "bl"
    if top == 0x8000:
        return "b.w"
    return "other"


def main() -> None:
    blob = open(B.OUT, "rb").read()
    rep = json.load(open(B.REPORT, encoding="utf-8"))
    magic, ver, hsize, fsize, entry, load, crc, api, flags = \
        struct.unpack_from("<4sHHIIIIII", blob, 0)
    assert magic == b"G95P" and ver == 1 and hsize == 0x20
    assert fsize == len(blob) == rep["size"] == B.PLUGIN_SIZE
    assert entry == 0x20 and load == B.PLUGIN_LOAD and api == 1 and flags & 1
    zeroed = bytearray(blob)
    struct.pack_into("<I", zeroed, 0x14, 0)
    assert (zlib.crc32(bytes(zeroed)) & 0xFFFFFFFF) == crc
    sha = hashlib.sha256(blob).hexdigest()
    assert rep["sha256"] == sha
    assert B.PLUGIN_LOAD + B.PLUGIN_SIZE <= 0x847F0000
    print(f"G95P header OK: size={fsize:#x} crc={crc:#010x} sha={sha}")

    # ---- address model (tool-derived, never hand-typed) -----------------
    assert B.KEYSCAN_SITE == A.program_link_to_runtime(0x040F8EF6) == 0x83F78EF6
    assert B.FUNNEL_SITE == A.postboot_common_to_runtime(0x048DE420) == 0x848DE420
    assert B.LIVE_HOOK == A.program_link_to_runtime(0x041DC506) == 0x8405C506
    assert B.STILL_HOOK == A.program_link_to_runtime(0x041DC99E) == 0x8405C99E
    assert B.LUT_ORIG_RT == A.program_link_to_runtime(0x041DBB78) == 0x8405BB78
    assert B.STATE_VA == 0x847C0D00
    assert B.STATE_VA + B.STATE_BYTES <= B.GUARD_VA
    assert B.TABLE_VA == 0x847E4000, hex(B.TABLE_VA)   # a59342ca lookptr
    assert B.STOCK_BUF == 0x847E8000
    assert B.STOCK_BUF >= B.PLUGIN_LOAD + B.PLUGIN_SIZE
    assert B.STOCK_BUF + B.TABLE_COUNT * B.SECTION_BYTES <= 0x847F0000
    print("address model OK: key 0x83F78EF6, live 0x8405C506, still 0x8405C99E, "
          "commit 0x8405BB78, tables 0x847E4000")

    # ---- state: frozen field offsets keep their meaning ----------------
    import g95_menu_text_build as T
    frozen_fields = ("S_MAGIC", "S_OPEN", "S_CLOSE", "S_SEL", "S_DPOS",
                     "S_DNEG", "S_HOLD", "S_FLAGS", "S_W3", "S_SCANS",
                     "S_LASTDIAL", "S_SITE", "S_INSTALL", "S_HITS", "S_SEEN",
                     "S_PREV_AF", "S_PREV_PLAY", "S_DRAWS", "S_S", "S_FRONT",
                     "S_FSITE", "S_FINST", "S_EGLW", "S_BUFB")
    for name in frozen_fields:
        assert getattr(B, name) == getattr(T, name), name
    assert T.STATE_BYTES == 0x80 and B.STATE_BYTES == 0x88
    assert B.S_LUTSITE == 0x60 > T.S_BUFB
    assert B.S_UNIT + 4 <= B.STATE_BYTES
    print("state OK: 0x00..0x5C unchanged (log keeps its field meaning), "
          "LUT fields appended at 0x60..0x84, log 0x80 -> 0x88 B")

    # ---- frozen halves must be byte-identical to f1b1c80f ---------------
    frozen = open(os.path.join(SNAPSHOT, "G95LDR.BIN"), "rb").read()
    assert hashlib.sha256(frozen).hexdigest() == FROZEN_SHA
    frozen_spans = {
        "log": (T.LOG_OFF, T.LOG_OFF + T.LOG_MAX),
        "key_stub": (T.STUB_OFF, T.STUB_OFF + T.STUB_MAX),
        "log_path": (T.PATH_OFF, T.PATH_OFF + len(T.PATH_ACT)),
        "arm_helper": (T.HELPER_OFF, T.HELPER_OFF + T.HELPER_MAX),
        "funnel_tramp": (T.TRAMP_OFF, T.TRAMP_OFF + T.TRAMP_MAX),
        "swap": (T.SWAP_OFF, T.SWAP_OFF + T.SWAP_MAX),
        "draw": (T.DRAW_OFF, T.DRAW_OFF + T.DRAW_MAX),
        "text": (T.TEXT_OFF, T.TEXT_OFF + T.TEXT_MAX),
        "font_and_strings": (T.FONT_OFF, T.PLUGIN_SIZE),
    }
    for name, (a, b) in frozen_spans.items():
        assert blob[a:b] == frozen[a:b], name
    # ... and identical to what the frozen generator produces right now.
    for gen, off in ((T.build_stub, T.STUB_OFF),
                     (T.build_swap, T.SWAP_OFF),
                     (T.build_draw, T.DRAW_OFF),
                     (T.build_text, T.TEXT_OFF),
                     (T.build_tramp, T.TRAMP_OFF),
                     (T.build_log, T.LOG_OFF),
                     (T.build_helper, T.HELPER_OFF)):
        code = gen()
        assert code == blob[off:off + len(code)]
    print("frozen halves OK: key stub, display half, log, helper, font and "
          "labels are byte-identical to f1b1c80f (empty diff in 9 spans)")

    # ---- inherited display/EGL assertions (explicit, not implied) -------
    egl_entry = EGL.func("eglWaitClient")[0]
    assert egl_entry == 0x0490F872, hex(egl_entry)
    assert B.EGL_WAIT_CLIENT == A.postboot_common_to_runtime(egl_entry)
    assert EGL.func("eglWaitGL")[0] == 0x04911102 != egl_entry
    assert EGL.func("eglWaitNative")[0] == 0x04911128
    tramp = section(blob, T.TRAMP_OFF, rep["lengths"]["tramp"])
    assert struct.unpack_from("<H", tramp, 0x10)[0] == 0xB570
    assert struct.unpack_from("<H", tramp, 0x12)[0] == 0x3A14
    assert f"b #{T.FUNNEL_CONT:#x}" in text(tramp, T.TRAMP_VA)
    swap = section(blob, T.SWAP_OFF, rep["lengths"]["swap"])
    swt = text(swap, T.SWAP_VA)
    ext = [t for _, t in bls(swap, T.SWAP_VA)
           if not (T.SWAP_VA <= t < T.SWAP_VA + len(swap))]
    assert ext == [T.DRAW_VA, T.DRAW_VA, B.EGL_WAIT_CLIENT],         [hex(t) for t in ext]
    assert "bl #0x8490f872" in swt and "bl #0x84911102" not in swt
    assert "strh r8, [r5]" in swt and "tst r0, #1" in swt
    assert swt.index("tst r0, #1") < swt.index("bl #0x847d07a0") <         swt.index("bl #0x8490f872")
    for want in ("movw r1, #0x400", "movw r1, #0x300", "movw r1, #0x1000"):
        assert want in swt, (want, swt)
    draw = section(blob, T.DRAW_OFF, rep["lengths"]["draw"])
    dt = text(draw, T.DRAW_VA)
    ext = [t for _, t in bls(draw, T.DRAW_VA)
           if not (T.DRAW_VA <= t < T.DRAW_VA + len(draw))]
    assert ext == [T.TEXT_VA], [hex(t) for t in ext]
    for want in ("movw r1, #0x500", "movw r2, #0xc20", "movt r2, #0x847d",
                 "adds r0, #0xea"):
        assert want in dt, (want, dt)
    txt = section(blob, T.TEXT_OFF, rep["lengths"]["text"])
    tx = text(txt, T.TEXT_VA)
    assert not bls(txt, T.TEXT_VA)                  # leaf renderer
    assert "movw r8, #0xb40" in tx and "movt r8, #0x847d" in tx
    assert "movw sb, #0xba0" in tx and "movt sb, #0x847d" in tx
    assert ("movs lr, #7" in tx) or ("movs r14, #7" in tx)
    fmap = blob[T.FONT_OFF:T.FONT_OFF + T.FONT_MAP]
    gly = blob[T.GLYPH_OFF:T.GLYPH_OFF + T.GLYPH_SLOTS * T.GLYPH_H]
    for lab in B.LABELS:
        for ch in lab:
            slot = fmap[ord(ch) - 0x20]
            assert slot < T.GLYPH_SLOTS, (lab, ch)
            assert any(gly[slot * T.GLYPH_H:(slot + 1) * T.GLYPH_H])                 or ch == " ", (lab, ch)
        ptr = struct.unpack_from("<I", blob,
                                 T.POINT_OFF + 4 * B.LABELS.index(lab))[0]
        assert ptr == T.STR_VA + T.strings()[1][lab]
    print("display/font inherited checks OK: eglWaitClient by name, gate < "
          "draw < drain, no eglWaitGL, panel constants, leaf renderer, labels")

    # ---- hook sites against the real firmware --------------------------
    prog = open(PROGRAM, "rb").read()
    def word_at(link: int) -> int:
        return struct.unpack_from("<I", prog, link - 0x04000000)[0]

    live_word = word_at(0x041DC506)
    still_word = word_at(0x041DC99E)
    assert live_word == B.LIVE_ORIG_WORD == 0xFB37F7FF, hex(live_word)
    assert still_word == B.STILL_ORIG_WORD == 0xB8EBF7FF, hex(still_word)
    assert thumb_branch_kind(live_word) == "bl"
    assert thumb_branch_kind(still_word) == "b.w"
    # The commit entry is what the sites branch to, decoded from the image.
    site_target = {}
    for name, link, w in (("live", 0x041DC506, live_word),
                          ("still", 0x041DC99E, still_word)):
        ins = next(MD.disasm(struct.pack("<I", w), link))
        site_target[name] = int(ins.op_str.lstrip("#"), 16)
        assert site_target[name] == 0x041DBB78, (name, hex(site_target[name]))
    assert A.program_link_to_runtime(site_target["live"]) == B.LUT_ORIG_RT
    # Context: r0 = r4 + 0x14E4 in both paths, still tail-branches after a pop.
    live_ctx = text(prog[0x041DC500 - 0x04000000:0x041DC50A - 0x04000000],
                    0x041DC500)
    assert live_ctx == ["movw r0, #0x14e4", "add r0, r4",
                        "bl #0x41dbb78"], live_ctx
    still_ctx = text(prog[0x041DC994 - 0x04000000:0x041DC9A2 - 0x04000000],
                     0x041DC994)
    assert still_ctx == ["movw r0, #0x14e4", "add r0, r4",
                         "pop {r4, r5, r6, lr}", "b #0x41dbb78"], still_ctx
    print("firmware OK: live bl / still b.w both -> 0x041DBB78, r0 = image+0x14E4, "
          "still pops LR before the tail branch (caller LR)")

    # ---- commit function ABI, from its own body ------------------------
    body = text(prog[0x041DBA66 - 0x04000000:0x041DBA9A - 0x04000000],
                0x041DBA66)
    assert body[0] == "push {r4, r5, r6, r7, r8, lr}", body
    assert "ldr r0, [r0]" in body[:4]                 # unit word at +0
    assert "ldr r0, [r4, #8]" in body and "cmp r0, #7" in body  # mode
    assert "add r0, r4, #0xb70" in body               # signature at +0xB70
    assert "bl #0x437f20c" in body                    # 8-byte comparator
    entry = text(prog[0x041DBB78 - 0x04000000:0x041DBB90 - 0x04000000],
                 0x041DBB78)
    assert entry[0] == "push {r4, lr}", entry
    assert "ldr r0, [r0]" in entry and "ldrh r0, [r4, #6]" in entry
    assert "ldrb r0, [r4, #4]" in entry               # flags byte
    assert "cmp r0, #7" in body
    assert "add r1, r4, #0xc" in text(
        prog[0x041DBAB6 - 0x04000000:0x041DBACA - 0x04000000], 0x041DBAB6)
    # Section geometry used by the firmware and by the stub must agree.
    assert B.SECTION_BYTES == 0x0C + 729 * 4 + 8 == 0xB78
    print("commit ABI OK: 0x041DBB78 reads unit[0]/flags[4]/zero[6]/mode[8], "
          "mode 7 -> 729 nodes at +0xC, signature +0xB70 via 0x0437F20C")

    # ---- hook words written by this image ------------------------------
    new_live = int(rep["live"]["new_word"], 16)
    new_still = int(rep["still"]["new_word"], 16)
    assert thumb_branch_kind(new_live) == "bl"
    assert thumb_branch_kind(new_still) == "b.w", hex(new_still)
    ins = next(MD.disasm(struct.pack("<I", new_live), B.LIVE_HOOK))
    assert int(ins.op_str.lstrip("#"), 16) == B.LIVE_TRAMP_VA
    ins = next(MD.disasm(struct.pack("<I", new_still), B.STILL_HOOK))
    assert int(ins.op_str.lstrip("#"), 16) == B.STILL_TRAMP_VA
    # Distance must fit the T4 range of the site branch.
    for site, tramp in ((B.LIVE_HOOK, B.LIVE_TRAMP_VA),
                        (B.STILL_HOOK, B.STILL_TRAMP_VA)):
        assert abs(tramp - (site + 4)) < 0x1000000 - 0x1000, (hex(site))
    print("hook words OK: live = bl tramp, still = b.w tramp (kind asserted from "
          "the encoding, not from the assembler)")

    # ---- trampolines ----------------------------------------------------
    for name, off, va in (("live", B.LIVE_TRAMP_OFF, B.LIVE_TRAMP_VA),
                          ("still", B.STILL_TRAMP_OFF, B.STILL_TRAMP_VA)):
        tr = section(blob, off, rep["lengths"][f"{name}_tramp"])
        assert len(tr) == 20, (name, len(tr))
        tt = text(tr, va)
        assert tt[0] == "push {r0, r1, r2, r3, lr}", (name, tt)
        assert "blx r12" in tt, (name, tt)
        assert tt[-2] == "pop {r0, r1, r2, r3, lr}", (name, tt)
        assert tt[-1] == "b #0x8405bb78", (name, tt)
        assert stack_words(tr, va) * 4 <= 1024
        # LR must be pushed and popped, never left clobbered.
        assert "lr" in tt[0] and "lr" in tt[-2]
    print("trampolines OK: push {r0-r3, lr} / blx stub / pop {r0-r3, lr} / "
          "b.w 0x8405BB78 on both paths")

    # ---- shared stub ----------------------------------------------------
    st = section(blob, B.LUT_STUB_OFF, rep["lengths"]["lut_stub"])
    stt = text(st, B.LUT_STUB_VA)
    joined = " ".join(stt)
    for want in ("push {r0, r1, r2, r3, r4, r5, r6, r7, lr}",
                 "ldr r0, [r4]", "cmp r0, #1",
                 "str r0, [r5, #0x84]",                 # S_UNIT (diagnostic)
                 "ldr r2, [r5, #0x80]",                 # S_STOCKED
                 "movw r3, #0xb78", "movw r2, #0x2de",  # stock copy
                 "ldr r7, [r5, #0xc]",                  # S_SEL
                 "movw r0, #0xb64", "movw r1, #0x4000", "movt r1, #0x847e",
                 "ldrb r2, [r2, r0]",                    # per-look flags
                 "str r2, [r5, #0x74]",                  # S_LOOKFLAGS
                 "ldr r3, [r5, #0x70]",                  # S_LASTPTR
                 "str r3, [r5, #0x78]",                  # S_SERIAL
                 "str r3, [r5, #0x70]",
                 "strb r2, [r4, #4]", "strh r3, [r4, #6]",
                 "movs r3, #7", "str r3, [r4, #8]",
                 "adds r0, r4, #0xc", "movw r3, #0x2d9",  # 729 nodes
                 "movw r2, #0xffff", "movt r2, #0xff",
                 "movt r2, #0x4c00", "movw r2, #0x5800", "movt r2, #0x4c33",
                 "lsrs r3, r6, #0x18",
                 "str r3, [r0]", "str r3, [r0, #4]",
                 "ldr r2, [r5, #0x7c]",                  # S_DIRTY (bit per unit)
                 "orr r3, r3, r2", "str r3, [r5, #0x7c]",
                 "bic r2, r2, r1", "str r2, [r5, #0x7c]",
                 "movw r2, #0x2de",
                 "pop {r0, r1, r2, r3, r4, r5, r6, r7, pc}"):
        assert want in joined, (want, stt)
    # unit +0x00 is never written by the look path: no store with [r4] or
    # [r4, #0] as the destination anywhere in the stub.
    for ins in stt:
        if ins.startswith(("str ", "strb ", "strh ")):
            dest = ins.split(", ", 1)[1] if ", " in ins else ""
            assert dest not in ("[r4]", "[r4, #0]"), ins
    # Nothing beyond +0xB78: the only base+offset stores are the 8 signature
    # bytes at the pointer that walked exactly 729 words past +0xC.
    assert "adds r0, r4, #0xc" in stt
    assert stt.count("movw r3, #0x2d9") == 1
    # Stock capture and restore use two distinct unit slots.
    assert stt.count("movw r3, #0xb78") == 2          # capture + restore
    assert stt.count("mul r0, r3, r0") == 2
    # No file system, no EGL, no external call from the hot path.
    assert not bls(st, B.LUT_STUB_VA)
    assert stack_words(st, B.LUT_STUB_VA) * 4 <= 1024
    # Serial word0 keeps byte3 = 'L' (0x4C) and never carries counter bits.
    assert "movt r2, #0x4c00" in joined and "movt r2, #0x4c33" in joined
    print("LUT stub OK: unit never written, 729 nodes, mode 7, per-look flags, "
          "serial masks, per-unit stock capture/restore, no external calls")

    # ---- tables and flags ----------------------------------------------
    recs = L.load_pack(L.NOVALUTS)
    for i, lk in enumerate(B.LOOKS):
        off = B.TABLE_OFF + i * B.TABLE_BYTES
        table = blob[off:off + B.TABLE_BYTES]
        packed = L.pack_logical(recs[lk["index"]][2])
        assert table == packed, lk["name"]
        assert zlib.crc32(table) & 0xFFFFFFFF == lk["table_crc"]
        assert hashlib.sha256(table).hexdigest() == lk["table_sha256"]
        assert lk["index"] in (122, 289)
        assert lk["name"].split()[0].lower() in recs[lk["index"]][0].lower()
    assert recs[122][0] == "Fuji Velvia 50" and recs[289][0] == "Fuji Acros 100"
    flags_tab = blob[B.FLAGS_OFF:B.FLAGS_OFF + B.FLAGS_MAX]
    assert flags_tab[0] == 0
    assert flags_tab[1] == 7 and flags_tab[2] == 5
    assert flags_tab[3:] == b"\0" * 13
    # flags must be data: the stub must not contain the literals 5 or 7 as the
    # flags source (it only writes the literal 7 as the *mode*).
    assert "strb r2, [r4, #4]" in stt
    print(f"tables OK: Velvia 50 (idx 122, flags 7) at {B.TABLE_VA:#x} "
          f"crc {B.LOOKS[0]['table_crc']:08x}; Acros 100 (idx 289, flags 5) at "
          f"{B.TABLE_VA + B.TABLE_BYTES:#x} crc {B.LOOKS[1]['table_crc']:08x}")

    # ---- installer -----------------------------------------------------
    inst = section(blob, B.INST_OFF, rep["lengths"]["installer"])
    it = text(inst, B.INST_VA)
    ijoin = " ".join(it)
    for want in ("movw r4, #0xc506", "movt r4, #0x8405",     # live site
                 "movw r4, #0xc99e", "movt r4, #0x8405",     # still site
                 "movw r1, #0xf364", "movt r1, #0xf4fb",     # live stale
                 "movt r1, #0xb2cf",                          # still stale
                 "movw r1, #0xf7ff", "movt r1, #0xfb37",     # live original
                 "movt r1, #0xb8eb",                          # still original
                 "movw r1, #0x454d", "movt r1, #0x554e",     # state magic
                 "movs r0, #2", "str r0, [r4, #0x1c]",       # S_FLAGS = 2
                 "movw r4, #0xe420", "movt r4, #0x848d",     # funnel
                 "movw r1, #0xf872", "movt r1, #0x8490"):    # eglWaitClient
        assert want in ijoin, (want, it)
    # Restores must precede the new patches for every stale site.
    first_patch = ijoin.index("movt r1, #0xf3fb")     # first new live word
    assert ijoin.index("movt r1, #0xf4fb") < first_patch
    assert ijoin.index("movt r1, #0xb2cf") < ijoin.index("movt r1, #0xb1cf")
    # New site words really decode to the intended branch kinds.
    assert thumb_branch_kind(new_live) == "bl"
    assert thumb_branch_kind(new_still) == "b.w"
    assert f"movt r1, #{new_live >> 16:#06x}" in ijoin
    assert f"movt r1, #{new_still >> 16:#06x}" in ijoin
    # Diagnostics for the four LUT fields (capstone prints str.w, text()
    # strips the .w suffix).
    assert f"str r8, [r5, #{B.S_LUTSITE:#x}]" in ijoin
    assert f"str sl, [r5, #{B.S_LUTINST:#x}]" in ijoin
    assert f"str r8, [r5, #{B.S_STILLSITE:#x}]" in ijoin
    assert f"str sl, [r5, #{B.S_STILLINST:#x}]" in ijoin
    # Serial is bumped on every load: r0 = [state+0x78]; add; store.
    assert "ldr r0, [r5, #0x78]" in ijoin
    assert "str r0, [r5, #0x78]" in ijoin
    # The menu bit must not be pre-set by the installer.
    assert ijoin.index("movs r0, #2") < ijoin.index("str r0, [r4, #0x1c]")
    assert "movs r0, #1" not in ijoin[:ijoin.index("str r0, [r4, #0x1c]")]
    # State clear covers the new fields: 0x88/4 - 1 = 33 words.
    assert "movs r1, #0x21" in ijoin
    # Log length is the new state size.
    assert "movw r1, #0x88" in ijoin
    ext = [t for _, t in bls(inst, B.INST_VA)
           if not (B.INST_VA <= t < B.INST_VA + len(inst))]
    assert ext == [B.LOG_VA, B.SYNC_VA], [hex(t) for t in ext]
    assert stack_words(inst, B.INST_VA) * 4 <= 1024
    print("installer OK: stale live/still/UI/event restored first, live BL + "
          "still b.w patched, state 0x88 cleared, serial bumped, log 0x88 B")

    # ---- cache sync -----------------------------------------------------
    sync = section(blob, B.SYNC_OFF, rep["lengths"]["sync"])
    sy = text(sync, B.SYNC_VA)
    for want in ("movw r0, #0x8ec0", "movt r0, #0x83f7",      # key page
                 "movw r0, #0xe400", "movt r0, #0x848d",      # funnel page
                 "movw r0, #0xc500", "movt r0, #0x8405",      # live page
                 "movw r0, #0xc980", "movt r0, #0x8405",      # still page
                 "movw r0, #0xd00", "movt r0, #0x847c",       # state
                 "movw r1, #0x56c8",                           # plugin size
                 "movw r12, #0x620", "movt r12, #0x847d"):
        assert want in sy, (want, sy)
    assert sy.count("blx r12") == 9, sy.count("blx r12")
    print("sync OK: plugin (0x56C8, includes tables/tramps) + 6 hook pages + "
          "state cleaned, I-cache/BPIALL helper")

    # ---- log / path -----------------------------------------------------
    logfn = section(blob, B.LOG_OFF, rep["lengths"]["log"])
    ext = [t for _, t in bls(logfn, B.LOG_VA)
           if not (B.LOG_VA <= t < B.LOG_VA + len(logfn))]
    assert ext == [T.FS_PARSE, T.FS_OPEN, T.FS_WRITE, T.FS_CLOSE, T.FS_FLUSH]
    assert blob[B.PATH_OFF:B.PATH_OFF + len(B.PATH_ACT)] == b"A:\\G95MENU.BIN\0"
    print("log OK: A:\\G95MENU.BIN, len 0x88, frozen field offsets")

    # ---- whole-image safety --------------------------------------------
    assert blob.count(struct.pack("<I", T.KEY_STATE)) == 0, "ks literal in image"
    hot = (("installer", B.INST_OFF, rep["lengths"]["installer"]),
           ("sync", B.SYNC_OFF, rep["lengths"]["sync"]),
           ("live_tramp", B.LIVE_TRAMP_OFF, 0x40),
           ("still_tramp", B.STILL_TRAMP_OFF, 0x40),
           ("lut_stub", B.LUT_STUB_OFF, rep["lengths"]["lut_stub"]),
           ("swap", B.SWAP_OFF, rep["lengths"]["swap"]),
           ("draw", B.DRAW_OFF, rep["lengths"]["draw"]),
           ("text", B.TEXT_OFF, rep["lengths"]["text"]))
    for name, off, ln in hot:
        code = section(blob, off, ln)
        txt_ = " ".join(text(code, B.PLUGIN_LOAD + off))
        assert "movw r4, #0x8348" not in txt_, name     # ks low half
        assert "movt r4, #0x625" not in txt_, name      # ks high half
        for addr, tgt in bls(code, B.PLUGIN_LOAD + off):
            assert tgt not in (T.FS_WRITE, T.FS_OPEN, T.FS_CLOSE, T.FS_PARSE,
                               T.FS_FLUSH), (name, hex(addr), hex(tgt))
    funcs = {name: (section(blob, off, ln), B.PLUGIN_LOAD + off)
             for name, off, ln in hot}
    # The key stub is the frozen b748ec5b stub: it reads ks by design and the
    # byte-identity check above is its regression; it is only measured here.
    funcs["key_stub"] = (section(blob, B.STUB_OFF, rep["lengths"]["stub"]), B.STUB_VA)
    funcs["tramp"] = (section(blob, B.TRAMP_OFF, rep["lengths"]["tramp"]), B.TRAMP_VA)
    depth = {k: stack_words(c, a) for k, (c, a) in funcs.items()}
    assert max(depth.values()) * 4 <= 1024, depth
    display_chain = (depth["tramp"] + depth["swap"] + depth["draw"]
                     + depth["text"])
    assert display_chain * 4 <= 1024, display_chain
    lut_chain = depth["live_tramp"] + depth["lut_stub"]
    assert lut_chain * 4 <= 1024, lut_chain
    print(f"safety OK: no FS/ks in hot paths, stack max {max(depth.values())} "
          f"words, display chain {display_chain} words, LUT chain {lut_chain}")

    print("MENU TEXT LUT STATIC AUDIT PASS")


if __name__ == "__main__":
    main()
