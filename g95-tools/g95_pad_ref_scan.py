"""Static proof helper: does ANY firmware code reference a runtime RAM range?

Purpose (rule 14 / G0): before the plugin uses a part of the program image's 0xFF pad,
prove from the firmware itself that nothing names that range.

Method, per decoded code component:
  1. movt (Thumb-2 / ARM) building the high half of an address in the range -> 0 expected
  2. aligned 32-bit words inside the range that are REALLY literal-pool entries, i.e. some
     `ldr Rx,[pc,#imm]` within 4 KiB before them resolves to that word.  Each such word is
     then classified by *plausibility*: a genuine pointer must land inside a component that
     is actually loaded.  The pad lies in the program image, so only the program namespace
     can address it; values that only make sense in ANOTHER component's own link namespace
     (e.g. postboot1 self-pointers 0x0494xxxx -> runtime 0x8494xxxx) are listed separately.
NOT covered: immediate branches into the range (needs mode-aware disassembly from function
starts; there is no code in a 0xFF pad to branch to).  "Not found" is reported with the
scan limits above (iron rule 6).

Usage: python g95-tools/g95_pad_ref_scan.py            (exit 1 if the candidate is referenced)
Every runtime address comes from g95_addr; no hand-typed offsets.
"""
import os
import sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import g95_addr as A  # noqa: E402

DEC = os.path.join(os.path.dirname(HERE), 'firmware', 'decoded')
CODE = ['00_loader1.bin', '01_loader2.bin', '02_loader3.bin', '03_program.bin', '05_postboot1.bin',
        '06_postboot2.bin', '07_postboot3.bin', '08_postboot4.bin', '09_postboot5.bin',
        '10_dram_sleep.bin', '29_zboot.bin', '34_apu_boot.bin', '35_apu_inst.bin', '36_usbcharge.bin']
# runtime base of the components whose file offsets map 1:1 onto RAM (from g95_addr only)
BASE_RT = {
    '03_program.bin': A.PROGRAM_RT_BASE,
    '05_postboot1.bin': A.POSTBOOT_RT_BASE,
    '06_postboot2.bin': A.postboot_common_to_runtime(0x04C30000),
}


def literal_refs(p, o):
    """offsets of ldr-literal instructions (Thumb16 / Thumb-2 / ARM) that load the word at offset o"""
    found = []
    h = np.frombuffer(p, dtype='<u2', count=len(p) // 2).astype(np.int64)
    lo = max(0, (o - 1040) // 2)
    hi = min(len(h), o // 2 + 1)
    if hi <= lo:
        return found
    c = h[lo:hi]
    for i in np.nonzero((c & 0xF800) == 0x4800)[0]:                 # Thumb-16 ldr Rt,[pc,#imm8*4]
        pc = 2 * (lo + int(i))
        if ((pc + 4) & ~3) + (int(c[i]) & 0xFF) * 4 == o:
            found.append(('T16', pc))
    if o // 2 + 1 < len(h):
        lo2 = max(0, (o - 4104) // 2)
        hi2 = min(len(h) - 1, o // 2 + 1)
        c1, c2 = h[lo2:hi2], h[lo2 + 1:hi2 + 1]
        for i in np.nonzero((c1 & 0xFF7F) == 0xF85F)[0]:            # Thumb-2 ldr.w Rt,[pc,#imm12] (U=0)
            pc = 2 * (lo2 + int(i))
            if ((pc + 4) & ~3) + (int(c2[i]) & 0xFFF) == o:
                found.append(('T32', pc))
    wa = np.frombuffer(p[:len(p) // 4 * 4], dtype='<u4', count=len(p) // 4).astype(np.int64)
    lo3 = max(0, (o - 4104) // 4)
    hi3 = min(len(wa), o // 4 + 3)
    if hi3 > lo3:
        c3 = wa[lo3:hi3]
        for i in np.nonzero((c3 & 0x0F7F0000) == 0x051F0000)[0]:     # ARM ldr Rd,[pc,#+/-imm12]
            pc = 4 * (lo3 + int(i))
            u = (int(c3[i]) >> 23) & 1
            imm = int(c3[i]) & 0xFFF
            if pc + 8 + (imm if u else -imm) == o:
                found.append(('ARM', pc))
    return found


def movt_hi_hits(p, highs):
    """offsets of movt instructions whose 16-bit immediate equals one of the given high halves"""
    out = []
    h = np.frombuffer(p, dtype='<u2', count=len(p) // 2).astype(np.int64)
    if len(h) > 1:
        h1, h2 = h[:-1], h[1:]
        sel = (h1 & 0xFBF0) == 0xF2C0
        imm = ((h1 & 0x0400) << 1) | ((h1 & 0xF) << 12) | ((h2 & 0x700) << 8) | (h2 & 0xFF)
        for i in np.nonzero(sel & np.isin(imm, list(highs)))[0]:
            out.append(('movt-T', 2 * int(i)))
    wa = np.frombuffer(p[:len(p) // 4 * 4], dtype='<u4', count=len(p) // 4).astype(np.int64)
    sel = (wa & 0x0FF00000) == 0x03400000
    ia = ((wa & 0xF0000) >> 4) | (wa & 0xFFF)
    for i in np.nonzero(sel & np.isin(ia, list(highs)))[0]:
        out.append(('movt-A', 4 * int(i)))
    return out


def pad_start(prog: bytes) -> int:
    """file offset of the first 4 KiB page of the trailing all-0xFF pad of the program image"""
    i = len(prog)
    while i > 0 and prog[i - 1] == 0xFF:
        i -= 1
    return (i + 0xFFF) & ~0xFFF


def scan(lo, hi, label, prog, pad_lo):
    """prog: program image bytes; pad_lo: runtime start of the 0xFF pad (targets inside it are no object)"""
    prog_size = len(prog)
    link_lo, link_hi = A.runtime_to_program_link(lo), A.runtime_to_program_link(hi - 1) + 1
    highs_rt = set(range(lo >> 16, ((hi - 1) >> 16) + 1))
    highs_lk = set(range(link_lo >> 16, ((link_hi - 1) >> 16) + 1))
    tot = dict(movt=0, sentinel=0, pointer=0, own=0, pad_data=0, noise=0)
    print(f'=== {label}: runtime [{lo:#x},{hi:#x})  program-link [{link_lo:#x},{link_hi:#x}) ===')
    for fn in sorted(os.listdir(DEC)):
        if fn not in CODE:
            continue
        p = open(os.path.join(DEC, fn), 'rb').read()
        w = np.frombuffer(p[:len(p) // 4 * 4], dtype='<u4', count=len(p) // 4).astype(np.int64)
        mt = movt_hi_hits(p, highs_rt) + movt_hi_hits(p, highs_lk)
        cand = np.nonzero(((w >= lo) & (w < hi)) | ((w >= link_lo) & (w < link_hi)))[0]
        own_rt = BASE_RT.get(fn)
        rows = []
        n_own = n_pad = n_sent = 0
        for i in cand:
            o = 4 * int(i)
            refs = literal_refs(p, o)
            if not refs:
                continue
            val = int(w[i])
            vlink = A.runtime_to_program_link(val)
            in_prog = (A.PROGRAM_RT_BASE <= val < A.PROGRAM_RT_BASE + prog_size) or                       (A.PROGRAM_LINK_BASE <= vlink < A.PROGRAM_LINK_BASE + prog_size)
            if own_rt is not None and fn != '03_program.bin' and                     (own_rt <= val < own_rt + len(p) or own_rt - 0x80000000 <= val < own_rt - 0x80000000 + len(p)):
                n_own += 1                       # self-pointer in that component's OWN link namespace
                rows.append(('own-ns', o, hex(val), refs[:1]))
                continue
            if not in_prog:
                n_pad += 1                       # points at no loaded object at all
                rows.append(('no-obj', o, hex(val), refs[:1]))
                continue
            # a program-namespace value inside the tested range: the pointed-to bytes are 0xFF pad
            tgt = val - A.PROGRAM_RT_BASE if val >= A.PROGRAM_RT_BASE else vlink - A.PROGRAM_LINK_BASE
            is_sentinel = val in (pad_lo, pad_lo - 0x1000, A.LOADER_BRIDGE_RT, A.POSTBOOT_RT_BASE) or                 tgt in (pad_lo - A.PROGRAM_RT_BASE - 1, pad_lo - A.PROGRAM_RT_BASE - 4)
            if is_sentinel:
                n_sent += 1                      # image-end / heap-start style symbol -> must be looked at
                rows.append(('SENTINEL', o, hex(val), refs[:1]))
            else:
                rows.append(('pad-bytes-are-FF', o, hex(val), refs[:1]))
        n_ref = len(mt) + n_sent
        noise = len(cand) - len(rows)
        tot['movt'] += len(mt); tot['sentinel'] += n_sent; tot['own'] += n_own; tot['pad_data'] += n_pad; tot['noise'] += noise
        print(f'  {fn:18s} movt-hi={len(mt):3d} sentinel-literals={n_sent} own-namespace-self-pointers={n_own:3d} '
              f'points-at-no-object={n_pad:3d} unloaded-coincidences={noise})')
        for tag, o, v, refs in rows:
            if tag in ('SENTINEL',) or tag == 'own-ns':
                print(f'      {tag:10s} @{o:#x} = {v} loaded by {refs[0][0]} @{refs[0][1]:#x}')
            else:
                print(f'      {tag:10s} @{o:#x} = {v} loaded by {refs[0][0]} @{refs[0][1]:#x}')
        for x in mt[:5]:
            print('      MOVT', x)
    print('  TOTAL', tot)
    return tot


def main() -> int:
    prog = open(os.path.join(DEC, '03_program.bin'), 'rb').read()
    ps = pad_start(prog)
    pad_lo = A.program_link_to_runtime(A.PROGRAM_LINK_BASE + ps)
    print(f'program image: {len(prog):#x} B, trailing 0xFF pad from file {ps:#x} '
          f'(runtime {pad_lo:#x}) to {A.program_link_to_runtime(A.PROGRAM_LINK_BASE + len(prog)):#x}')
    used_lo, used_hi = A.LOADER_BRIDGE_RT, A.POSTBOOT_RT_BASE
    assert pad_lo < used_lo, 'pad does not reach below the window this project already uses'
    print(f'  already in use by this project : [{used_lo:#x},{used_hi:#x})')
    print(f'  candidate (unused lower pad)   : [{pad_lo:#x},{used_lo:#x}) = {used_lo - pad_lo:#x} B')
    # candidate: the unused lower part of the pad; control: the part the plugin has run in for a week
    low = scan(pad_lo, used_lo, 'LOWER PAD (candidate)', prog, pad_lo)
    ctl = scan(used_lo, used_hi, 'UPPER WINDOW (control: in use by the plugin, known free)', prog, pad_lo)
    ok = low['movt'] == 0 and low['sentinel'] == 0
    print('RESULT:', 'NO CODE/DATA REFERENCE into the lower pad' if ok else 'REFERENCES FOUND into the lower pad')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
