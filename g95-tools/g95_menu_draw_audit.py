#!/usr/bin/env python3
"""Audit the 24-look playback menu plugin (font/strings + scrolling window)."""
from __future__ import annotations

import hashlib
import json
import os
import re
import struct
import sys
import zlib
from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "g95-tools"))
import g95_menu_draw_build as B                                  # noqa: E402
import g95_addr as A                                             # noqa: E402
import g95_lut_select as L                                       # noqa: E402

MD = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
FORBIDDEN = (B.LOG_VA, B.SYNC_VA, B.FS_PARSE, B.FS_OPEN, B.FS_WRITE,
             B.FS_CLOSE, B.FS_FLUSH)


def text(code, base):
    return [(i.mnemonic + " " + i.op_str).replace("ip", "r12")
            for i in MD.disasm(code, base)]


def bls(code, base):
    return [(i.address, int(i.op_str.lstrip("#"), 16))
            for i in MD.disasm(code, base) if i.mnemonic == "bl"]


def forbidden_refs(code, base):
    """Every reference to an FS/cache/log entry in a real instruction stream.

    Checks BL targets, movw/movt *pairs* (resolved per register, so an unrelated
    `movt #0x847d` in the same 64 KiB page is not a false hit), immediate
    operands, pc-relative literal pools of the region itself and every 4-byte
    word of the region.  Used on the key-scan-context code (close reporter, key
    stub, swap), where FS work hangs the camera.
    """
    hits = []
    movw = {}
    for ins in MD.disasm(code, base):
        if ins.mnemonic == "bl":
            tgt = int(ins.op_str.lstrip("#"), 16)
            if tgt in FORBIDDEN:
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
                    if val in FORBIDDEN:
                        hits.append((hex(ins.address), "movw/movt", hex(val)))
            continue
        for v in re.findall(r"#(-?0x[0-9a-f]+|-?\d+)", ins.op_str):
            val = int(v, 0) & 0xFFFFFFFF
            if val in FORBIDDEN:
                hits.append((hex(ins.address), ins.mnemonic, hex(val)))
        if ins.mnemonic.startswith("ldr") and "[pc," in ins.op_str:
            imm = int(re.search(r"#(0x[0-9a-f]+)", ins.op_str).group(1), 16)
            pool = ((ins.address + 4) & ~3) + imm
            off = pool - base
            if 0 <= off <= len(code) - 4:
                w = struct.unpack_from("<I", code, off)[0]
                if w in FORBIDDEN:
                    hits.append((hex(ins.address), "pool", hex(w)))
    for off in range(0, len(code) - 3, 4):
        if (base + off) % 4:
            continue
        w = struct.unpack_from("<I", code, off)[0]
        if w in FORBIDDEN:
            hits.append((hex(base + off), "word", hex(w)))
    return hits


def main():
    blob = open(B.OUT, "rb").read()
    magic, ver, hsize, fsize, entry, load, crc, api, flags = \
        struct.unpack_from("<4sHHIIIIII", blob, 0)
    assert magic == b"G95P" and ver == 1 and hsize == 0x20
    assert fsize == len(blob) == B.PLUGIN_SIZE and entry == 0x20
    assert load == B.PLUGIN_LOAD and api == 1 and flags & 1
    assert len(blob) <= B.STOCK_OFF, hex(len(blob))
    zeroed = bytearray(blob)
    struct.pack_into("<I", zeroed, 0x14, 0)
    assert (zlib.crc32(bytes(zeroed)) & 0xFFFFFFFF) == crc
    rep = json.load(open(B.REPORT, encoding="utf-8"))
    sha = hashlib.sha256(blob).hexdigest()
    assert rep["sha256"] == sha
    print(f"G95P header OK: size={fsize:#x} crc={crc:#010x} sha={sha}")

    assert B.FUNNEL_SITE == 0x848DE420 and B.FUNNEL_CONT == 0x848DE424
    assert B.FUNNEL_ORIG == 0x3A14B570 and B.SCREEN_CTX == 0x07F9F810
    new_fb = int(rep["new_fb"], 16)
    ins = list(MD.disasm(struct.pack("<I", new_fb), B.FUNNEL_SITE, count=1))[0]
    assert ins.mnemonic in ("b", "b.w") and \
        int(ins.op_str.lstrip("#"), 16) == B.TRAMP_VA
    print("funnel patch OK: b.w -> trampoline")

    tr = blob[B.TRAMP_OFF:B.TRAMP_OFF + 0x40]
    tt = text(tr, B.TRAMP_VA)
    for want in ("push.w {r0, r1, r2, r3, r12, lr}",
                 f"bl #{B.SWAP_VA:#x}", "cmp r0, #1",
                 "pop.w {r0, r1, r2, r3, r12, lr}",
                 "push {r4, r5, r6, lr}", "subs r2, #0x14",
                 "b.w #0x848de424", "movs r0, #1", "bx lr"):
        assert want in tt, (want, tt)
    assert any(x.startswith("beq") for x in tt), tt
    print("trampoline OK: suppress -> return 1; else replay prologue")

    sw = blob[B.SWAP_OFF:B.SWAP_OFF + 0x100]
    st = text(sw, B.SWAP_VA)
    for want in ("movw r6, #0xd00", "movt r6, #0x847c",
                 "ldr r0, [r6, #0x78]", "cmp r0, #0x3c",
                 "str r0, [r6, #0x78]",
                 "ldr r0, [r6, #0x7c]", "str r0, [r6, #0x7c]",
                 "ldr r0, [r6, #0x1c]", "tst.w r0, #1",
                 "movw r7, #0xf810", "movt r7, #0x7f9",
                 "ldr r7, [r7, #0x2c]",
                 "ldrh.w r8, [r7, #0xe]", "ldrh.w sb, [r7, #0xc]",
                 "ldr.w sl, [r7, #0x14]", "ldr.w sl, [r7, #0x10]",
                 "ldr r0, [r6, #0x44]", f"bl #{B.DRAW_VA:#x}",
                 "ldr r2, [r6, #0xc]", "ldr.w r3, [r6, #0x84]",
                 "strh.w r8, [r5]", "bl #0x8490f872", "movs r0, #1"):
        assert want in st, (want, st)
    assert st.count(f"bl #{B.DRAW_VA:#x}") == 2, st
    assert any("#0x4b0" in x for x in st), st
    assert any(x.startswith("cbz r0") for x in st), st
    print("swap OK: 60-frame settle, EGL drain, hold cap, draws both buffers")

    dr = blob[B.DRAW_OFF:B.DRAW_OFF + 0x1C0]
    dt = text(dr, B.DRAW_VA)
    for want in ("mov sb, r0", "mov sl, r1", "mov fp, r2", "mov r8, r3",
                 "movw r4, #0x20ff", "movt r4, #0x1010",
                 "movw r1, #0x30ff", "movt r1, #0x3030",
                 "movw r1, #0x80ff", "movt r1, #0x2040",
                 "cmp r2, fp",
                 "lsls r6, r2, #4",
                 "movw r4, #0x1240", "movt r4, #0x847d",
                 "ldr r4, [r6]",
                 "movw r2, #0x140",
                 "movw r5, #0x1520", "movt r5, #0x847d",
                 "movw r12, #0xf01", "movt r12, #0x847d", "blx r12",
                 "cmp r7, #3",
                 "pop.w {r4, r5, r6, r7, r8, sb, sl, fp, pc}"):
        assert want in dt, (want, dt)
    print("draw OK: box/border/3 rows, look-table entry, font map, text call")

    tx = blob[B.TEXT_OFF:B.TEXT_OFF + 0xA0]
    xt = text(tx, B.TEXT_VA)
    for want in ("push.w {r4, r5, r6, r7, r8, sb, sl, fp, lr}",
                 "ldrb r0, [r4], #1", "cmp r0, #0x61", "subs r0, #0x20",
                 "cmp r0, #0x7f", "ldrb r6, [r7, r0]",
                 "movs r1, #7", "mul r6, r6, r1",
                 "movw r1, #0x1580", "movt r1, #0x847d",
                 "ldrb r12, [r6], #1",
                 "lsls.w r8, r8, #0x18",
                 "lsls.w r8, r8, #1", "str.w fp, [r0]",
                 "str.w fp, [r0, #0xc]", "adds r0, #0x10",
                 "adds.w sb, sb, #0x60", "b #0x847d0f1c",
                 "pop.w {r4, r5, r6, r7, r8, sb, sl, fp, pc}"):
        assert want in xt, (want, xt)
    assert any(x.startswith("blo") for x in xt), xt
    assert not bls(tx, B.TEXT_VA), "text renderer must stay a leaf"
    print("text OK: 1-bit glyph rows -> 4x4 32-bit blocks, transparent skip")

    # Font data: 96-byte map over 0x20..0x7f, 47 glyph slots x 7 bytes.
    fmap = blob[B.FONT_OFF:B.FONT_OFF + B.FONT_MAP_BYTES]
    glyphs = blob[B.GLYPH_OFF:B.GLYPH_OFF + B.GLYPH_BYTES]
    assert len(fmap) == 96 and len(glyphs) == len(B.GLYPH_SLOTS) * 7
    for ch in "A0-./:+(),%?":
        slot = fmap[ord(ch) - 0x20]
        assert slot == B.GLYPH_INDEX[ch], (ch, slot)
        assert glyphs[slot * 7:(slot + 1) * 7] == B.glyph_bytes(ch), ch
    assert fmap[ord(" ") - 0x20] == B.BLANK_SLOT
    assert glyphs[0:7] == b"\0" * 7
    for t in B.LOOK_TEXTS:
        for ch in t:
            assert fmap[ord(ch) - 0x20] != B.BLANK_SLOT or ch == " ", (t, ch)
    print("font OK: 96-byte ASCII map + 47 glyphs, every label char mapped")

    # Look table: 25 entries, strings, packed tables, flags.
    assert blob[B.LOOKTAB_OFF:B.LOOKTAB_OFF + B.LOOK_COUNT * B.LOOK_ENT] == \
        B.build_looktab()
    recs = L.load_pack(L.NOVALUTS)
    for i in range(B.LOOK_COUNT):
        str_ptr, table_ptr, flags, reserved = struct.unpack_from(
            "<IIII", blob, B.LOOKTAB_OFF + i * B.LOOK_ENT)
        assert str_ptr == B.look_string_va(i), (i, hex(str_ptr))
        assert reserved == 0
        end = blob.find(b"\0", B.STRING_OFF + (str_ptr - B.STRING_VA))
        got = blob[B.STRING_OFF + (str_ptr - B.STRING_VA):end].decode("ascii")
        assert got == B.LOOK_TEXTS[i], (i, got, B.LOOK_TEXTS[i])
        assert flags == B.LOOK_FLAGS[i], (i, flags)
        if i == 0:
            assert table_ptr == 0
        else:
            assert table_ptr == B.look_table_va(i), (i, hex(table_ptr))
            name, idx = B.ML.LOOKS[i - 1]
            packed = L.pack_logical(recs[idx][2])
            off = B.TABLE_OFF + (i - 1) * B.TABLE_BYTES
            assert blob[off:off + B.TABLE_BYTES] == packed, name
    assert B.LOOK_FLAGS[1] == 5 and B.LOOK_FLAGS[2] == 7
    print("look table OK: LUT OFF + 24 looks, strings, tables, flags")

    inst = blob[B.INST_OFF:B.INST_OFF + rep["installer_len"]]
    it = text(inst, B.INST_VA)
    for want in ("movw r4, #0x8ef6", "movt r4, #0x83f7",
                 "movw r4, #0xe420", "movt r4, #0x848d",
                 "movw r1, #0xb570", "movt r1, #0x3a14",
                 "str r1, [r4]", "movs.w sb, #1",
                 # Body clear = offsets 0x04..S_SWAPS-1: 34 words.  The loop
                 # must not reach the diagnostic tail (S_SWAPS .. S_DMAGIC-1).
                 "movs r1, #0x22",
                 # Tail init is its own magic-guarded block: 20 words.
                 "ldr.w r0, [r4, #0xdc]", "str.w r1, [r4, #0xdc]",
                 "movs r1, #0x14",
                 "ldr.w r0, [r4, #0x80]", "str.w r0, [r4, #0x80]",
                 "lsls.w sb, sb, #4",
                 "movw r1, #0x1240", "movt r1, #0x847d",
                 "ldr.w r1, [sb, #4]", "ldr.w r2, [sb, #8]"):
        assert want in it, (want, it)
    assert "cmp sb, #1" not in it, "no per-look branch in the installer"
    # The body loop count and the tail loop count are derived from the layout,
    # not typed in: 0x04..0x8B and 0x8C..0xDB.
    assert B.S_SWAPS // 4 - 1 == 0x22, hex(B.S_SWAPS)
    assert (B.S_DMAGIC - B.S_SWAPS) // 4 == 0x14, hex(B.S_DMAGIC)
    # The sync runs before the log now, so the file carries the verified words.
    ext = [t for _, t in bls(inst, B.INST_VA)
           if not (B.INST_VA <= t < B.INST_VA + len(inst))]
    assert ext == [B.SYNC_VA, B.LOG_VA], [hex(t) for t in ext]
    for want in ("movw r5, #0xc506", "movt r5, #0x8405",
                 "movw r5, #0xc99e", "movt r5, #0x8405",
                 "movw r1, #0xf364", "movt r1, #0xf4fb",
                 "movw r1, #0xf364", "movt r1, #0xb2cf",
                 "movw r5, #0xf00", "movt r5, #0x847c",
                 "movw r5, #0xf40", "movt r5, #0x847c",
                 "movw r4, #0x114e", "movt r4, #0x8415",
                 "movw r1, #0xf27f", "movt r1, #0xb7d7",
                 "str r0, [r4, #0x78]"):
        assert want in it, (want, it)
    print("installer OK: stale-hook restore, look-table init, hooks, log+sync")

    # Load-release window (2026-12-13 incident): the installer must seed the
    # previous key state from the live ks and arm the window before it installs
    # the key hook; our own hook words count as installed on a reload.
    assert B.STATE_BYTES == 0xE0 and B.S_ARMED == 0x88, hex(B.S_ARMED)
    assert B.S_ARMED + 4 <= B.STATE_BYTES
    assert B.S_SWAPS == 0x8C and B.S_CREASON == 0xB0
    assert B.S_LOGKIND == 0xB4 and B.S_CLOSELOG == 0xB8 and B.S_RELARM == 0xBC
    # 2026-12-13b verification fields: pre-write reads keep S_*SITE, the two
    # read-backs land in S_*SW / S_*MEM, S_INSTALL/S_*INST follow S_*MEM, and
    # the one-shot reload flag sits in the preserved diagnostic tail.
    assert B.S_KSW == 0xC0 and B.S_KMEM == 0xC4 and B.S_FSW == 0xC8
    assert B.S_FMEM == 0xCC and B.S_CSW == 0xD0 and B.S_CMEM == 0xD4
    assert B.S_RELOG == 0xD8
    assert B.S_DMAGIC == 0xDC and B.S_DMAGIC + 4 == B.STATE_BYTES
    assert B.S_RELARM + 4 <= B.STATE_BYTES
    assert B.STATE_VA + B.STATE_BYTES <= B.GUARD_VA
    assert B.SCRATCH >= B.STATE_VA + B.STATE_BYTES
    assert B.SCRATCH + 0x54 <= B.LOOKTAB_VA
    # Default first load must not auto-open the menu: bit1 only, the AF/AE
    # rising edge is the hardware-verified open path.  G95_MENU_AUTO_OPEN=1 is
    # the explicit, never-verified switch back to the old S_FLAGS=3 preset.
    assert rep["auto_open"] == B.AUTO_OPEN
    open_ins = "movs r0, #3" if rep["auto_open"] else "movs r0, #2"
    closed_ins = "movs r0, #2" if rep["auto_open"] else "movs r0, #3"
    for want in ("movw r6, #0x8348", "movt r6, #0x625",
                 "ldr r0, [r6]", "ldr r1, [r6, #0xc]",
                 "str r0, [r4, #0x3c]", "str r1, [r4, #0x40]",
                 "str.w r0, [r4, #0x88]",
                 open_ins, "str r0, [r4, #0x1c]",
                 "movs r1, #0x22",
                 "movw r0, #0x38", "movw r1, #0xe0"):
        assert want in it, (want, it)
    assert closed_ins not in it, "auto-open build switch mismatch"
    arm_at = it.index("str.w r0, [r4, #0x88]")
    hook_at = it.index("movw r4, #0x8ef6")
    assert arm_at < hook_at, (arm_at, hook_at)
    # The installer accepts its own key hook and consumer hook on a reload, so
    # S_INSTALL / S_CINST read 1 instead of 0 (incident secondary issue).
    assert it.count("movw r1, #0xf057") >= 2 and it.count("movt r1, #0xdbe3") >= 2, it
    assert it.count("movw r1, #0xf27f") >= 2 and it.count("movt r1, #0xb7d7") >= 2, it
    # The words accepted above are exactly the ones the incident logged.  If a
    # layout change moves the stub/consumer, keep the old word in the accepted
    # list (stale-hook class) and update this expectation deliberately.
    assert rep["new_bl"] == "0xdbe3f057", rep["new_bl"]
    assert rep["new_cons"] == "0xb7d7f27f", rep["new_cons"]
    print("installer OK: load window armed before the hook, own hook words accepted")

    # 2026-12-13 diagnostics: the pre-reload settle is kept; the close reporter
    # only marks S_CLOSELOG, and the installer names the payload it writes
    # (kind 2) instead of skipping the log, so the snapshot reaches the card.
    for want in ("ldr r0, [r4, #0x78]", "str.w r0, [r4, #0x90]",
                 "ldr.w r0, [r4, #0xb8]", "movs r1, #2",
                 "str.w r1, [r4, #0xb4]"):
        assert want in it, (want, it)
    pre = it.index("str.w r0, [r4, #0x90]")
    reset = it.index("str r0, [r4, #0x78]")
    assert pre < reset, (pre, reset)
    kind_load = it.index("ldr.w r0, [r4, #0xb8]")
    kind_store = it.index("str.w r1, [r4, #0xb4]")
    log_at = it.index(f"bl #{B.LOG_VA:#x}")
    sync_at = it.index(f"bl #{B.SYNC_VA:#x}")
    # 2026-12-13b: sync first, then the read-back verification, then the log, so
    # the file states what the site words really are instead of what the patch
    # branch did.  This is a strengthening of the old order (log before sync).
    assert sync_at < kind_load < kind_store < log_at, \
        (sync_at, kind_load, kind_store, log_at)
    assert it.count(f"bl #{B.SYNC_VA:#x}") == 1
    # The log is unconditional: only the kind differs, there is no branch from
    # the kind selection over the write.
    assert not any(x.startswith(("cbz", "cbnz")) for x in it[kind_load:log_at]), \
        it[kind_load:log_at]
    assert it.count(f"bl #{B.LOG_VA:#x}") == 1
    print("installer OK: presettle kept, close snapshot logged (kind 2)")

    # 2026-12-13b: the three hook sites are verified after the cache sync.
    # 1) all three pre-write reads land in S_*SITE (already asserted above),
    # 2) the post-sync reads land in S_*SW,
    # 3) the firmware's full D-cache clean+invalidate runs,
    # 4) the reads after it land in S_*MEM and are compared with our words,
    # 5) S_INSTALL/S_FINST/S_CINST are stored from that comparison.
    for want in ("str.w r0, [r5, #0xc0]", "str.w r0, [r5, #0xc8]",
                 "str.w r0, [r5, #0xd0]",
                 "str.w r0, [r5, #0xc4]", "str.w r0, [r5, #0xcc]",
                 "str.w r0, [r5, #0xd4]",
                 "str r0, [r5, #0x30]", "str r0, [r5, #0x5c]",
                 "str r0, [r5, #0x74]"):
        assert want in it, (want, it)
    for off in (B.S_KSW, B.S_FSW, B.S_CSW, B.S_KMEM, B.S_FMEM, B.S_CMEM):
        # Every read-back store is a 32-bit store to a word offset derived from
        # the layout, not a typed constant.
        assert f"[r5, #{off:#04x}]" in " ".join(it), (hex(off), it)
    flush_at = it.index(f"blx r12")
    assert it.count("blx r12") == 1, it
    assert it.index(f"movw r12, #{B.DCACHE_FLUSH & 0xFFFF:#06x}") < flush_at, it
    assert it.index("str.w r0, [r5, #0xc0]") < flush_at < \
        it.index("str.w r0, [r5, #0xc4]"), it
    assert flush_at < it.index("str r0, [r5, #0x30]"), it
    # The three verified flags are set by a compare against our own words, and
    # each compare follows the corresponding S_*MEM read.
    for mem, inst_off, word in (
            (B.S_KMEM, B.S_INSTALL, rep["new_bl"]),
            (B.S_FMEM, B.S_FINST, rep["new_fb"]),
            (B.S_CMEM, B.S_CINST, rep["new_cons"])):
        m_at = it.index(f"str.w r0, [r5, #{mem:#04x}]")
        w_at = it.index(f"movw r1, #{int(word, 16) & 0xFFFF:#06x}", m_at)
        assert m_at < w_at, (hex(mem), m_at, w_at)
        assert w_at < it.index(f"str r0, [r5, #{inst_off:#04x}]", w_at), hex(inst_off)
    # The verification is what the log carries: every S_*MEM store is before the
    # log call.
    assert it.index("str.w r0, [r5, #0xd4]") < log_at, it
    print("installer OK: hook sites verified after sync (pre/post/memory reads)")

    # Swap entry counter: independent of the settle field, before the settle
    # compare, so S_SWAPS proves the funnel ran even when S_SETTLE stays 0.
    sw_all = text(blob[B.SWAP_OFF:B.SWAP_OFF + 0xE0], B.SWAP_VA)
    assert "ldr.w r0, [r6, #0x8c]" in sw_all and "str.w r0, [r6, #0x8c]" in sw_all
    assert sw_all.index("str.w r0, [r6, #0x8c]") < sw_all.index("ldr r0, [r6, #0x78]")
    assert sw_all.index("ldr r0, [r6, #0x78]") < sw_all.index("cmp r0, #0x3c")
    assert "movs r0, #3" in sw_all and "str.w r0, [r6, #0xb0]" in sw_all
    print("swap OK: S_SWAPS entry counter before settle, hold cap reason 3")

    # Close reporter: RAM-only.  It runs in the key-scan context, where any FS
    # or cache work hangs the camera (incident_2026-12-10_engine_from_keyloop_
    # hang), so it must be a leaf with no FS/target reference at all; the
    # installer writes the state afterwards.
    cl_blob = blob[B.CLOSE_OFF:B.CLOSE_OFF + 0xA0]
    cl = text(cl_blob, B.CLOSE_VA)
    for want in ("push {r4, lr}", "mov r4, r0", "movw r3, #0xd00",
                 "movt r3, #0x847c",
                 "ldr r0, [r3, #0x3c]", "str.w r0, [r3, #0x94]",
                 "ldr r0, [r3, #0x20]", "str.w r0, [r3, #0x98]",
                 "ldr r0, [r3, #0x78]", "str.w r0, [r3, #0x9c]",
                 "ldr r0, [r3, #0x1c]", "str.w r0, [r3, #0xa0]",
                 "ldr.w r0, [r3, #0x88]", "str.w r0, [r3, #0xa4]",
                 "ldr r0, [r3, #0x7c]", "str.w r0, [r3, #0xa8]",
                 "ldr r0, [r3, #0x44]", "str.w r0, [r3, #0xac]",
                 "str.w r4, [r3, #0xb0]",
                 "str r0, [r3, #8]", "cmp r4, #2",
                 "movs r0, #2", "str.w r0, [r3, #0xb4]",
                 "movs r0, #1", "str.w r0, [r3, #0xb8]",
                 "movw r5, #0xe00", "movt r5, #0x847c",
                 "movs r0, #0", "str r0, [r5]", "pop {r4, pc}"):
        assert want in cl, (want, cl)
    assert cl.index("str.w r0, [r3, #0xa0]") < cl.index("bic r0, r0, #1")
    assert cl.index("str.w r4, [r3, #0xb0]") < cl.index("str.w r0, [r3, #0xb8]")
    assert cl.index("bic r0, r0, #1") < cl.index("str.w r0, [r3, #0xb8]")
    # The guard clear is the last store: no copy, no log call after it.
    assert cl.index("str.w r0, [r3, #0xb8]") < cl.index("movw r5, #0xe00")
    assert cl.index("movw r5, #0xe00") < cl.index("pop {r4, pc}")
    assert cl.index("pop {r4, pc}") == cl.index("movw r5, #0xe00") + 4, cl[-8:]
    # Strong form of the key-scan rule: the close code is a leaf and no
    # instruction, immediate or literal of the region points at the FS, log or
    # cache helpers.  Scanned from the built bytes, not from the build source.
    assert not bls(cl_blob, B.CLOSE_VA), "close reporter must be a leaf"
    hits = forbidden_refs(cl_blob, B.CLOSE_VA)
    assert not hits, hits
    assert B.DRAW_OFF + len(B.build_draw()) <= B.CLOSE_OFF < B.TEXT_OFF
    print("close OK: RAM-only snapshot, no FS/cache call, guard clear last")

    # The same rule covers the other two key-scan-context regions: the stub that
    # calls the close reporter and the swap path.  None of them may call the FS,
    # log or cache helpers (scanned with the exact code lengths, so the scan
    # cannot run into the next function's bytes).
    for name, off, va, length in (
            ("key stub", B.STUB_OFF, B.STUB_VA, len(B.build_stub())),
            ("swap", B.SWAP_OFF, B.SWAP_VA, len(B.build_swap()))):
        hits = forbidden_refs(blob[off:off + length], va)
        assert not hits, (name, hits)
    print("key-scan context OK: stub and swap reach no FS/cache/log target")

    ls = blob[B.LUT_STUB_OFF:B.LUT_STUB_OFF + 0xA0]
    lt = text(ls, B.LUT_STUB_VA)
    for want in ("push {r0, r1, r2, r3, r4, r5, r6, r7, lr}",
                 "movw r5, #0xd00", "movt r5, #0x847c",
                 "ldr r6, [r5, #0x68]", "movw r2, #0x2de",
                 "ldr r1, [r5, #0x60]",
                 "strb r2, [r4, #4]", "strh r2, [r4, #6]",
                 "str r2, [r4, #8]", "movw r2, #0x2d9",
                 "ldr r3, [r1], #4", "str r3, [r0], #4",
                 "ldr.w r6, [r5, #0x80]",
                 "movw r2, #0xffff", "movt r2, #0xff",
                 "movt r2, #0x4c00", "movt r2, #0x4c33",
                 "lsrs r3, r6, #0x18"):
        assert want in lt, (want, lt)
    assert any(x.startswith("cbnz r6") for x in lt), lt
    assert any(x.startswith("cbz r1") for x in lt), lt
    print("LUT stub OK: stock save/restore, flags/mode/729 words, serial sig")

    kstub = text(blob[B.STUB_OFF:B.STUB_OFF + 0x1D0], B.STUB_VA)
    for want in ("ldr.w r2, [r3, #0x80]", "str.w r2, [r3, #0x80]",
                 "cmp r1, #0x19",
                 "ldr.w r2, [r3, #0x84]", "str.w r2, [r3, #0x84]",
                 "lsls r0, r0, #4",
                 "movw r1, #0x1240", "movt r1, #0x847d",
                 "ldr r1, [r0, #4]", "ldr r2, [r0, #8]",
                 "str r1, [r3, #0x60]", "str r2, [r3, #0x6c]"):
        assert want in kstub, (want, kstub)
    print("key stub OK: 25 items, window scroll, serial, data-driven look")

    # Load-release window: while S_ARMED is set the stub only refreshes prev;
    # no Playback toggle, no AF/AE open, no close until every mapped key is up.
    for want in ("ldr.w r1, [r3, #0x88]", "movw r5, #0x40c",
                 "movw r5, #0x20", "str.w r1, [r3, #0x88]"):
        assert want in kstub, (want, kstub)
    armed_at = kstub.index("ldr.w r1, [r3, #0x88]")
    toggle_at = kstub.index("eor r1, r1, #2")
    open_at = kstub.index("tst.w r0, #0x400")
    assert armed_at < toggle_at and armed_at < open_at, (armed_at, toggle_at, open_at)
    assert sum("#0x88" in x for x in kstub) == 2, kstub
    assert len(blob[B.STUB_OFF:B.STUB_OFF + 0x1D0]) == 0x1D0
    print("key stub OK: load window skips toggle/open/close while armed")

    # The key stub reaches the close reporter twice with the two reason codes
    # and records S_SWAPS when the load window disarms.
    assert kstub.count(f"bl #{B.CLOSE_VA:#x}") == 2, kstub
    assert "movs r0, #1" in kstub and "movs r0, #2" in kstub
    assert kstub.index("movs r0, #1") < kstub.index(f"bl #{B.CLOSE_VA:#x}")
    assert "ldr.w r1, [r3, #0x8c]" in kstub
    assert "str.w r1, [r3, #0xbc]" in kstub
    assert kstub.index("str.w r1, [r3, #0xbc]") < kstub.index("str.w r1, [r3, #0x88]")
    # 2026-12-13b one-shot verification reload: after the window disarms, the
    # stub asks for exactly one reload (S_RELOG guard + one guard clear).  It
    # is RAM-only, which is why the forbidden-target scan above still passes.
    for want in ("ldr.w r1, [r3, #0xd8]", "str.w r1, [r3, #0xd8]",
                 "movw r1, #0xe00", "movt r1, #0x847c", "str r0, [r1]"):
        assert want in kstub, (want, kstub)
    disarm_at = kstub.index("str.w r1, [r3, #0x88]")
    relog_load = kstub.index("ldr.w r1, [r3, #0xd8]")
    assert disarm_at < relog_load < kstub.index("str r0, [r1]"), \
        (disarm_at, relog_load)
    assert kstub.count("str r0, [r1]") == 1, kstub
    assert sum("[r3, #0xd8]" in x for x in kstub) == 2, kstub
    print("key stub OK: two close call sites (reasons 1/2), armed-release snapshot")
    print("key stub OK: one-shot verification reload after the window disarms")

    # Cache helpers: the plugin must use the firmware's own raw functions (the
    # loader's), and the constants must come from the resolver, not from a typed
    # literal.  The firmware bytes are read from program.bin.
    assert B.DCACHE_FLUSH == A.program_link_to_runtime(0x044CAF3C)
    assert B.ICACHE_INV == A.program_link_to_runtime(0x044CB110)
    fn = open(os.path.join(BASE, "firmware/decoded/03_program.bin"), "rb").read()
    assert fn[0x044CAF3C - 0x04000000:0x044CAF3C - 0x04000000 + 4] == \
        bytes.fromhex("f0432de9")          # push {r4-r8, sb, lr} (ARM)
    assert fn[0x044CB110 - 0x04000000:0x044CB110 - 0x04000000 + 4] == \
        bytes.fromhex("04e02de5")          # str lr, [sp, #-4]! (ARM)
    sy = text(blob[B.SYNC_OFF:B.SYNC_OFF + rep["sync_len"]], B.SYNC_VA)
    # Tail of the sync: the project helper, then the firmware's raw icache
    # invalidate, then the return.  Checked positionally so the per-region
    # DCACHE_CLEAN calls ahead of it cannot satisfy the check by accident.
    tail = ["movw r12, #0x940", "movt r12, #0x847d", "blx r12",
            f"movw r12, #{B.ICACHE_INV & 0xFFFF:#06x}",
            f"movt r12, #{B.ICACHE_INV >> 16:#06x}", "blx r12",
            "pop {r4, r5, r6, r7, pc}"]
    assert sy[-len(tail):] == tail, (sy[-len(tail):], tail)
    assert sy.count("blx r12") >= len(tail) - 4, sy[-12:]
    print("cache OK: firmware raw dcache/icache helpers used, addresses resolved")

    for base in (B.LIVE_TRAMP_VA, B.STILL_TRAMP_VA):
        off = B.LIVE_TRAMP_OFF if base == B.LIVE_TRAMP_VA else B.STILL_TRAMP_OFF
        tt2 = text(blob[off:off + 0x20], base)
        for want in ("push {r0, r1, r2, r3, lr}", "blx r12",
                     "pop.w {r0, r1, r2, r3, lr}", "b.w #0x8405bb78"):
            assert want in tt2, (want, tt2)
    print("LUT trampolines OK: stub + b.w to the original commit")

    cs = blob[B.CONSUMER_OFF:B.CONSUMER_OFF + 0x80]
    ct = text(cs, B.CONSUMER_VA)
    for want in ("push {r0, r1, r2, r3, lr}",
                 "movw r3, #0xd00", "movt r3, #0x847c",
                 "ldr r3, [r3, #0x1c]", "tst.w r3, #1",
                 "ldr r3, [r3, #0x7c]",
                 "movw r0, #0x11c0", "movt r0, #0x847d",
                 "movs r2, #0x15", "movw r2, #0x2f",
                 "bic.w r1, r1, r2", "str r1, [r0]",
                 "mov r12, r0", "pop.w {r0, r1, r2, r3, lr}",
                 "mov r0, r12", "push.w {r4, r5, r6, r7, r8, lr}",
                 "b.w #0x84151152"):
        assert want in ct, (want, ct)
    assert any(x.startswith("cbz r3") for x in ct), ct
    # The consumer scratch must not overlap the persistent state.
    assert B.SCRATCH >= B.STATE_VA + B.STATE_BYTES, hex(B.SCRATCH)
    assert B.SCRATCH + 0x54 <= B.LOOKTAB_VA, hex(B.SCRATCH)
    print("consumer OK: strips 0x2f from the copy; scratch clear of state")

    logfn = blob[B.LOG_OFF:B.LOG_OFF + rep["log_len"]]
    ext = [t for _, t in bls(logfn, B.LOG_VA)
           if not (B.LOG_VA <= t < B.LOG_VA + len(logfn))]
    assert ext == [B.FS_PARSE, B.FS_OPEN, B.FS_WRITE, B.FS_CLOSE, B.FS_FLUSH]
    assert blob[B.PATH_OFF:B.PATH_OFF + len(B.PATH_ACT)] == B.PATH_ACT
    print("log/path OK: A:\\G95DRAW.BIN")

    budget = rep["budget"]
    assert budget["plugin_size"] == len(blob)
    assert budget["font_total_bytes"] == B.FONT_MAP_BYTES + B.GLYPH_BYTES
    assert budget["string_table_bytes"] == B.STRING_BYTES
    assert budget["lut_tables_bytes"] == B.TABLE_COUNT * B.TABLE_BYTES
    assert budget["plugin_size"] <= B.STOCK_OFF
    print("budget OK: font+strings+looktab+tables within the plugin window")
    print("MENU DRAW STATIC AUDIT PASS")


if __name__ == "__main__":
    main()
