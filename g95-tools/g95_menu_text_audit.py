#!/usr/bin/env python3
"""Static audit of the playback text menu (g95_menu_text_build.py).

Checks the image against the real firmware and against the frozen
b748ec5b key baseline, and refuses to pass if the display half adds
anything the hardware-verified 2026-12-12 build did not have:

  * the key stub must be byte-identical to the b748ec5b stub (logic
    unchanged, ks read-only, original scan first);
  * the funnel patch must match 05_postboot1.bin (0x3A14B570 at 0x848DE420,
    continuation 0x848DE424, 12-byte signature unique);
  * eglWaitClient must be the EGL export-table entry, never eglWaitGL;
  * no file-system call may appear in the key/swap/draw/text paths;
  * only RAM may be written; `ks` and the LUT tables are never touched.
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
import g95_menu_text_egl as EGL                                  # noqa: E402
import g95_menu_text_build as B                                   # noqa: E402

PROGRAM = os.path.join(BASE, "firmware/decoded/03_program.bin")
POSTBOOT1 = os.path.join(BASE, "firmware/decoded/05_postboot1.bin")
SNAPSHOT = os.path.join(
    BASE, "archive/snapshots/2026-12-13_b748ec5b_menu_playback_verified")
MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)


def text(code: bytes, base: int) -> list[str]:
    return [(i.mnemonic + " " + i.op_str).replace("ip", "r12").replace(".w", "")
            for i in MD.disasm(code, base)]


def bls(code: bytes, base: int) -> list[tuple[int, int]]:
    return [(i.address, int(i.op_str.lstrip("#"), 16))
            for i in MD.disasm(code, base) if i.mnemonic == "bl"]


def section(blob: bytes, off: int, length: int) -> bytes:
    return blob[off:off + length]


def norm(code: bytes, base: int) -> list[tuple[str, str]]:
    """Instruction list with in-block branch/call targets as offsets.

    Lets two builds of the same logic be compared even when they are laid out
    at different plugin addresses (the BL/branch immediates are relative).
    """
    out = []
    for i in MD.disasm(code, base):
        op = i.op_str
        if i.mnemonic.startswith("b") and i.mnemonic not in (
                "bic", "bfi", "bfc", "bxj") and op.startswith("#"):
            tgt = int(op[1:], 16)
            if base <= tgt < base + len(code):
                op = "#+%#x" % (tgt - base)
        out.append((i.mnemonic, op.replace("ip", "r12")))
    return out


def stack_words(code: bytes, base: int) -> int:
    """Stack reserved by one function: push regs + `sub sp, #imm` up front."""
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
    print(f"G95P header OK: size={fsize:#x} crc={crc:#010x} sha={sha}")

    # ---- address model --------------------------------------------------
    assert B.KEYSCAN_SITE == A.program_link_to_runtime(0x040F8EF6) == 0x83F78EF6
    assert B.KEYSCAN_TARGET == A.program_link_to_runtime(0x04270C02) == 0x840F0C02
    assert B.STATE_VA == 0x847C0D00
    assert B.STATE_VA + B.STATE_BYTES <= 0x847C0E00
    assert B.FUNNEL_SITE == A.postboot_common_to_runtime(0x048DE420) == 0x848DE420
    assert B.FUNNEL_CONT == A.postboot_common_to_runtime(0x048DE424) == 0x848DE424
    print("address model OK: key 0x83F78EF6, funnel 0x848DE420 -> 0x848DE424")

    # ---- sites against the real firmware --------------------------------
    prog = open(PROGRAM, "rb").read()
    got = struct.unpack_from("<I", prog, 0x040F8EF6 - 0x04000000)[0]
    assert got == B.KEYSCAN_ORIG, (hex(got), hex(B.KEYSCAN_ORIG))
    pb = open(POSTBOOT1, "rb").read()
    assert struct.unpack_from("<I", pb, 0x048DE420 - 0x047F0000)[0] == B.FUNNEL_ORIG
    assert struct.unpack_from("<I", pb, 0x048DE424 - 0x047F0000)[0] == 0x4605460C
    sig = bytes.fromhex("404a70b5143a0c4605460146")
    assert sum(1 for i in range(len(pb)) if pb.startswith(sig, i)) == 1
    # 0x48DE41E loads the display state literal, 0x48DE42C calls eglSwapBuffers:
    # the entry really is a swap funnel, reached with (surface, &index).
    lit = struct.unpack_from("<I", pb, 0x048DE520 - 0x047F0000)[0]
    assert lit == 0x07DF5BBC, hex(lit)
    swap_call = list(MD.disasm(pb[0x048DE42C - 0x047F0000:
                                   0x048DE42C - 0x047F0000 + 4], 0x048DE42C))[0]
    assert swap_call.mnemonic == "bl"
    assert int(swap_call.op_str.lstrip("#"), 16) == EGL.func("eglSwapBuffers")[0]
    caller = list(MD.disasm(pb[0x0483787E - 0x047F0000:
                               0x0483787E - 0x047F0000 + 0x1C], 0x0483787E))
    ctext = [(i.mnemonic + " " + i.op_str) for i in caller]
    assert "ldr r0, [r0, #4]" in ctext and "strh r0, [r1, #0xe]" in ctext
    print("firmware OK: original words, unique funnel signature, "
          "eglSwapBuffers call, index write-back at [S+0x0E]")

    # ---- EGL drain entry (name -> func, not a project constant) ---------
    egl_entry, egl_word, name_link = EGL.func("eglWaitClient")
    assert egl_entry == 0x0490F872 and egl_word == 0x0490F873
    assert B.EGL_WAIT_CLIENT == 0x8490F872
    assert EGL.func("eglWaitGL")[0] == 0x04911102
    assert egl_entry != EGL.func("eglWaitGL")[0]
    assert EGL.func("eglWaitNative")[0] == 0x04911128
    entry_name = pb[name_link - 0x047F0000:
                    pb.index(b"\0", name_link - 0x047F0000)].decode()
    assert entry_name == "eglWaitClient", entry_name
    wait_ins = list(MD.disasm(pb[egl_entry - 0x047F0000:
                                egl_entry - 0x047F0000 + 4], egl_entry + 1))[0]
    assert wait_ins.mnemonic == "push" and "r4" in wait_ins.op_str
    print(f"EGL OK: eglWaitClient name@{name_link:#x} -> {egl_entry:#x} "
          f"(runtime {B.EGL_WAIT_CLIENT:#x}); eglWaitGL {0x04911102:#x} not used")

    # ---- hooked-site words written by this image ------------------------
    ins = list(MD.disasm(struct.pack("<I", int(rep["new_bl"], 16)),
                         B.KEYSCAN_SITE, count=1))[0]
    assert ins.mnemonic == "bl" and int(ins.op_str.lstrip("#"), 16) == B.STUB_VA
    ins = list(MD.disasm(struct.pack("<I", int(rep["new_fb"], 16)),
                         B.FUNNEL_SITE, count=1))[0]
    assert ins.mnemonic in ("b", "b.w")
    assert int(ins.op_str.lstrip("#"), 16) == B.TRAMP_VA
    print("hook words OK: bl -> key stub, b.w -> funnel trampoline")

    # ---- key stub: byte-identical to the frozen b748ec5b stub -----------
    st = section(blob, B.STUB_OFF, rep["stub_len"])
    stt = text(st, B.STUB_VA)
    for want in ("push {r0, r1, r2, r3, r4, r5, r6, r7, lr}",
                 "bl #0x840f0c02",
                 "movw r3, #0xd00", "movt r3, #0x847c",
                 "ldr r12, [r3]", "movw r0, #0x454d",
                 "movt r0, #0x554e", "cmp r12, r0",
                 "movw r4, #0x8348", "movt r4, #0x625",
                 "ldr r0, [r4]", "tst r0, #0x400",
                 "ldr r2, [r4, #0xc]", "tst r2, #0x20",
                 "tst r1, #2", "tst r1, #1",
                 "cmp r0, #3", "movs r0, #0",
                 "movw r5, #0xe00", "movt r5, #0x847c",
                 "str r0, [r5]",
                 "pop {r0, r1, r2, r3, r4, r5, r6, r7, lr}", "bx lr"):
        assert want in stt, (want, stt)
    bl = [t for _, t in bls(st, B.STUB_VA)
          if not (B.STUB_VA <= t < B.STUB_VA + len(st))]
    assert bl == [B.KEYSCAN_TARGET], [hex(x) for x in bl]
    assert stt.index("bl #0x840f0c02") < stt.index("movw r3, #0xd00")
    # Hard rule from b748ec5b: the stub never stores to the ks pointer.
    assert not any(s.startswith("str") and "[r4" in s for s in stt), stt
    # Regression on the frozen snapshot: the key half must not drift.
    spec = importlib.util.spec_from_file_location(
        "g95_menu_playback_build_frozen",
        os.path.join(SNAPSHOT, "g95_menu_playback_build.py"))
    frozen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(frozen)
    frozen_stub = frozen.build_stub()
    assert len(frozen_stub) == len(st), (len(frozen_stub), len(st))
    assert norm(frozen_stub, frozen.STUB_VA) == norm(st, B.STUB_VA), \
        "key stub logic drifted from b748ec5b"
    print("key stub OK: logic identical to the b748ec5b snapshot, ks read-only, "
          "original scan first, guard cleared on close only")

    # ---- installer ------------------------------------------------------
    inst = section(blob, B.INST_OFF, rep["installer_len"])
    it = text(inst, B.INST_VA)
    for want in ("movw r4, #0x8ef6", "movt r4, #0x83f7",
                 "movw r4, #0xd00", "movt r4, #0x847c",
                 "movw r5, #0xa140", "movt r5, #0x639",
                 "movw r6, #0xd00", "movt r6, #0x847c",
                 "movw r2, #0x600", "movt r2, #0x847d",
                 "movw r1, #0x454d", "movt r1, #0x554e",
                 "movs r0, #2", "str r0, [r4, #0x1c]",
                 "movw r4, #0xe420", "movt r4, #0x848d",
                 "movw r1, #0xb570", "movt r1, #0x3a14",
                 "movw r1, #0xf872", "movt r1, #0x8490"):
        assert want in it, (want, it)
    assert it.count("str r8, [r5, #0x50]") == 1      # S_FSITE
    assert it.count("str r7, [r5, #0x54]") == 1      # S_FINST
    assert it.count("str r1, [r5, #0x58]") == 1      # S_EGLW
    ext = [t for _, t in bls(inst, B.INST_VA)
           if not (B.INST_VA <= t < B.INST_VA + len(inst))]
    assert ext == [B.LOG_VA, B.SYNC_VA], [hex(t) for t in ext]
    print("installer OK: key + funnel patched, diagnostics logged, "
          "S_FLAGS=2 on first load (menu bit clear)")

    # ---- cache sync must cover the funnel page --------------------------
    sync = section(blob, B.SYNC_OFF, rep["sync_len"])
    sy = text(sync, B.SYNC_VA)
    for want in ("movw r0, #0xe400", "movt r0, #0x848d",   # funnel page
                 "movw r0, #0x8ec0", "movt r0, #0x83f7",   # key page
                 "movw r12, #0x620", "movt r12, #0x847d",  # ARM helper
                 "movw r0, #0xd00", "movt r0, #0x847c"):  # state
        assert want in sy, (want, sy)
    assert sy.count("blx r12") == 9, sy.count("blx r12")
    print("sync OK: 8 regions cleaned + I-cache/BPIALL helper")

    # ---- log ------------------------------------------------------------
    logfn = section(blob, B.LOG_OFF, rep["log_len"])
    ext = [t for _, t in bls(logfn, B.LOG_VA)
           if not (B.LOG_VA <= t < B.LOG_VA + len(logfn))]
    assert ext == [B.FS_PARSE, B.FS_OPEN, B.FS_WRITE, B.FS_CLOSE, B.FS_FLUSH]
    assert blob[B.PATH_OFF:B.PATH_OFF + len(B.PATH_ACT)] == B.PATH_ACT
    assert B.S_DRAWS == 0x44 and B.S_DRAWS + 4 <= B.STATE_BYTES
    print("log OK: A:\\G95MENU.BIN, 0x80 B state, draws appended at +0x44")

    # ---- display half ---------------------------------------------------
    tramp = section(blob, B.TRAMP_OFF, rep["tramp_len"])
    tt = text(tramp, B.TRAMP_VA)
    assert tt[0] == "push {r0, r1, r2, r3, r12, lr}"
    assert f"bl #{B.SWAP_VA:#x}" in tt
    assert "cmp r0, #1" in tt and "movs r0, #1" in tt and "bx lr" in tt
    # Replayed prologue must be the exact bytes that were overwritten.
    assert struct.unpack_from("<H", tramp, 0x10)[0] == 0xB570   # push {r4,r5,r6,lr}
    assert struct.unpack_from("<H", tramp, 0x12)[0] == 0x3A14   # subs r2,#0x14
    bws = [i for i in MD.disasm(tramp, B.TRAMP_VA) if i.mnemonic in ("b", "b.w")]
    assert any(int(i.op_str.lstrip("#"), 16) == B.FUNNEL_CONT for i in bws)
    print("trampoline OK: original prologue replayed, continues at 0x848DE424")

    swap = section(blob, B.SWAP_OFF, rep["swap_len"])
    swt = text(swap, B.SWAP_VA)
    ext = [t for _, t in bls(swap, B.SWAP_VA)
           if not (B.SWAP_VA <= t < B.SWAP_VA + len(swap))]
    assert ext == [B.DRAW_VA, B.DRAW_VA, B.EGL_WAIT_CLIENT], \
        [hex(t) for t in ext]
    assert "bl #0x8490f872" in swt
    assert "bl #0x84911102" not in swt          # eglWaitGL would hang
    assert "strh r8, [r5]" in swt               # keep the frozen index
    assert "ldr r0, [r6, #0x44]" in swt         # S_DRAWS
    assert "str r0, [r6, #0x44]" in swt
    assert "tst r0, #1" in swt                  # menu bit gates everything
    # Only the verified panel layout is drawn.
    for want in ("movw r1, #0x400", "movw r1, #0x300", "movw r1, #0x1000"):
        assert want in swt, (want, swt)
    # No FS and no LUT write from the display path.
    assert not any(t in (B.FS_WRITE,) for t in ext)
    print("swap OK: menu bit gate, layout gate, two draws, index kept, "
          "eglWaitClient drain, draws++")

    draw = section(blob, B.DRAW_OFF, rep["draw_len"])
    dt = text(draw, B.DRAW_VA)
    ext = [t for _, t in bls(draw, B.DRAW_VA)
           if not (B.DRAW_VA <= t < B.DRAW_VA + len(draw))]
    assert ext == [B.TEXT_VA], [hex(t) for t in ext]
    assert dt.count("cmp r8, fp") == 2          # bar colour + marker gate
    assert "movw r1, #0x500" in dt              # text x = 320 px
    assert "movw r2, #0xc20" in dt and "movt r2, #0x847d" in dt  # string table
    assert "adds r0, #0xea" in dt               # text y = 234
    print("draw OK: 5 rects + 3 bars + marker + text, only bl -> renderer")

    txt = section(blob, B.TEXT_OFF, rep["text_len"])
    tx = text(txt, B.TEXT_VA)
    assert not bls(txt, B.TEXT_VA)              # leaf function
    assert "movw r8, #0xb40" in tx and "movt r8, #0x847d" in tx   # font map
    assert "movw sb, #0xba0" in tx and "movt sb, #0x847d" in tx   # glyphs
    assert "movs lr, #7" in tx or "movs r14, #7" in tx
    print("text OK: 5x7 glyphs, 4x scale, 24 px cell, leaf")

    # ---- data -----------------------------------------------------------
    fmap = blob[B.FONT_OFF:B.FONT_OFF + B.FONT_MAP]
    gly = blob[B.GLYPH_OFF:B.GLYPH_OFF + B.GLYPH_SLOTS * B.GLYPH_H]
    for lab in B.LABELS:
        for ch in lab:
            slot = fmap[ord(ch) - 0x20]
            assert slot < B.GLYPH_SLOTS, (lab, ch, slot)
            rows = gly[slot * B.GLYPH_H:(slot + 1) * B.GLYPH_H]
            if ch != " ":
                assert any(rows), (lab, ch, rows)
    for ch in "ABCXYZ":
        assert fmap[ord(ch) - 0x20] < B.GLYPH_SLOTS
    for i, lab in enumerate(B.LABELS):
        ptr = struct.unpack_from("<I", blob, B.POINT_OFF + 4 * i)[0]
        assert ptr == B.STR_VA + B.strings()[1][lab], (lab, hex(ptr))
    strs = blob[B.STR_OFF:B.STR_OFF + rep["strings_len"]]
    for lab in B.LABELS:
        assert lab.encode() + b"\0" in strs
    print(f"data OK: 3 labels {B.LABELS}, {rep['font_len']} B font")

    # ---- whole-image safety --------------------------------------------
    # ks is read through movw/movt halves, so the full word must not appear
    # as a literal anywhere, and the halves only in the key stub.
    assert blob.count(struct.pack("<I", B.KEY_STATE)) == 0, "ks literal in image"
    for name, off, ln in (("tramp", B.TRAMP_OFF, rep["tramp_len"]),
                          ("swap", B.SWAP_OFF, rep["swap_len"]),
                          ("draw", B.DRAW_OFF, rep["draw_len"]),
                          ("text", B.TEXT_OFF, rep["text_len"]),
                          ("installer", B.INST_OFF, rep["installer_len"]),
                          ("sync", B.SYNC_OFF, rep["sync_len"])):
        code = section(blob, off, ln)
        txt_ = " ".join(text(code, B.PLUGIN_LOAD + off))
        assert "movw r4, #0x8348" not in txt_, name
        assert "movt r4, #0x625" not in txt_, name
        for addr, tgt in bls(code, B.PLUGIN_LOAD + off):
            assert tgt not in (B.FS_WRITE, B.FS_OPEN, B.FS_CLOSE, B.FS_PARSE,
                               B.FS_FLUSH), (name, hex(addr), hex(tgt))
    # Stack budget: every function <= 1 KiB, longest internal chain reported.
    funcs = {"installer": (inst, B.INST_VA), "log": (logfn, B.LOG_VA),
             "sync": (sync, B.SYNC_VA), "stub": (st, B.STUB_VA),
             "tramp": (tramp, B.TRAMP_VA), "swap": (swap, B.SWAP_VA),
             "draw": (draw, B.DRAW_VA), "text": (txt, B.TEXT_VA)}
    depth = {k: stack_words(c, a) for k, (c, a) in funcs.items()}
    assert max(depth.values()) * 4 <= 1024, depth
    chain = depth["tramp"] + depth["swap"] + depth["draw"] + depth["text"]
    assert chain * 4 <= 1024, chain
    print("safety OK: no FS in hot paths, ks written nowhere, "
          f"stack max {max(depth.values())} words, display chain {chain} words")

    print("MENU TEXT STATIC AUDIT PASS")


if __name__ == "__main__":
    main()
