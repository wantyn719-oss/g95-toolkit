#!/usr/bin/env python3
"""Stub v2: the v3 probe's transparent wrapper PLUS mandatory cache maintenance.

WHY v2
  All five RAM-hook tests that went black share one omission: we wrote new
  instructions into DRAM and never told the CPU. Luminol's engineering guide
  states it as rule #8:

      "Code patches ... invalidate the instruction caches of all four cores."
      "after rewriting code: DCCMVAC + DSB + ICIALLUIS + ISB"

  The G95 MMU map (research/evidence/mmu_map.json, extracted from 02_loader3.bin and
  verified live) shows 0x04000000..0x04FFFFFF and 0x80000000..0x8FFFFFFF are
  both Cached RWX aliases of the same physical RAM. So a RAM patch lands on the
  executed image, but a CPU whose I-cache still holds the old bytes (or whose
  D-cache holds the new bytes without them reaching memory) fetches garbage.
  That is a very good fit for "black screen, no reaction, battery pull fixes
  it".

WHAT v2 DOES
  save r0-r3,lr -> store magic -> cache maintenance -> restore -> tail-jump

  The cache maintenance is inline CP15, exactly the sequence Luminol's loader
  uses (loader/s5_devkit_loader.c:20-49):
      DCCMVAC   (mcr p15,0,Rd,c7,c10,1)  clean D-cache line by address
      DSB SY
      ICIALLUIS (mcr p15,0,Rd,c7,c1,0)   invalidate I-cache, broadcast all cores
      ICIALLU   (mcr p15,0,Rd,c7,c5,0)   invalidate I-cache, local
      BPIALL    (mcr p15,0,Rd,c7,c5,6)   invalidate branch predictor
      DSB SY
      ISB SY

  Cache lines are 64 B on this Cortex-A7 (Luminol: "Cortex-A7 L1 D-Cache line
  width 64 B"), so the clean range is rounded to 64 B. We clean the whole
  96-byte stub window plus the 64 B around the magic slot - tiny and bounded.

LAYOUT (96-byte window at VA 0x04940000 / service window 0x847C0000)
  0x00 push.w {r0-r3, lr}
  0x04 ldr   r0, [pc, #...]      -> magic literal
  0x08 ldr   r1, [pc, #...]      -> dest literal
  0x0C str   r0, [r1]            store the magic
  0x0E cache maintenance (DCCMVAC loop over 64 B lines)
  ...  DSB / ICIALLUIS / ICIALLU / BPIALL / DSB / ISB
  ...  pop.w {r0-r3, lr}
  ...  ldr.w pc, [pc, #...]      -> tail-jump literal (original callee | 1)
  ...  literal pool

The magic destination stays the VIRTUAL 0x04940100: Bank 0 low VA is an
identity map, so that is the real address the CPU writes, and the service-mode
window 0x847C0100 reads the same physical byte.
"""
from __future__ import annotations

import struct

STUB_VA = 0x04940000
MAGIC_VA = 0x04940100
MAGIC = 0x47393550
STUB_LEN = 0x60          # 96 bytes


def h16(v: int) -> bytes:
    return struct.pack("<H", v)


def h32(a: int, b: int) -> bytes:
    return struct.pack("<HH", a, b)


# --- CP15 encodings (ARMv7, 32-bit) -----------------------------------------
def mcr(op1: int, rd: int, crn: int, crm: int, op2: int) -> bytes:
    return struct.pack("<I", 0xEE000000 | (op1 << 21) | (rd << 12)
                       | (crn << 16) | (crm << 0) | (op2 << 5))


def dccmvac(rd: int) -> bytes:      # clean D-cache line by VA to PoC
    return mcr(0, rd, 7, 10, 1)


def icialluis(rd: int) -> bytes:    # invalidate I-cache, broadcast inner shareable
    return mcr(0, rd, 7, 1, 0)


def iciallu(rd: int) -> bytes:      # invalidate I-cache, local
    return mcr(0, rd, 7, 5, 0)


def bpiall(rd: int) -> bytes:       # invalidate branch predictor
    return mcr(0, rd, 7, 5, 6)


DSB_SY = struct.pack("<I", 0xF57FF04F)
ISB_SY = struct.pack("<I", 0xF57FF06F)


def build(jump: int, cache_base: int = STUB_VA, cache_len: int = STUB_LEN) -> bytes:
    """Return the 96-byte stub. `jump` is the original callee | 1 (Thumb)."""
    s = bytearray(STUB_LEN)
    o = 0

    def put(b: bytes) -> None:
        nonlocal o
        s[o:o + len(b)] = b
        o += len(b)

    put(h32(0xE92D, 0x400F))                 # push.w {r0-r3, lr}

    # literal pool addresses are fixed up at the end; emit placeholders now
    ldr_magic_at = o
    put(h16(0x4800))                         # ldr r0,[pc,#imm8]  (patched)
    ldr_dest_at = o
    put(h16(0x4900))                         # ldr r1,[pc,#imm8]  (patched)
    put(h16(0x6008))                         # str r0,[r1]

    # --- cache maintenance -------------------------------------------------
    put(h16(0x4800))                         # ldr r0,[pc,#imm8] -> cache base
    ldr_base_at = o - 2
    put(h16(0x4900))                         # ldr r1,[pc,#imm8] -> cache end
    ldr_end_at = o - 2
    loop_at = o
    put(dccmvac(0))                          # mcr p15,0,r0,c7,c10,1
    put(h16(0x3010))                         # adds r0, r0, #64
    put(h16(0x4288))                         # cmp  r0, r1
    put(struct.pack("<H", 0xD3F8 | 0))       # bcc loop (patched below)
    bcc_at = o - 2

    put(h16(0x2000))                         # movs r0, #0
    put(DSB_SY)
    put(icialluis(0))
    put(iciallu(0))
    put(bpiall(0))
    put(DSB_SY)
    put(ISB_SY)

    put(h32(0xE8BD, 0x400F))                 # pop.w {r0-r3, lr}
    ldr_pc_at = o
    put(h32(0xF8DF, 0xF000))                 # ldr.w pc,[pc,#imm]  (patched)

    # --- literal pool ------------------------------------------------------
    while o % 4:
        o += 1
    pool = o
    lit_magic = pool;      put(struct.pack("<I", MAGIC))
    lit_dest = pool + 4;   put(struct.pack("<I", MAGIC_VA))
    lit_base = pool + 8;   put(struct.pack("<I", cache_base & ~63))
    lit_end = pool + 12;   put(struct.pack("<I", (cache_base + cache_len + 63) & ~63))
    lit_jump = pool + 16;  put(struct.pack("<I", jump))
    assert o <= STUB_LEN, f"stub overflow: {o:#x} > {STUB_LEN:#x}"

    # --- fix up the pc-relative loads -------------------------------------
    def ldr_lit(insn_at: int, target_off: int, hw: int) -> int:
        """16-bit ldr rX,[pc,#imm8]. `target_off` is a byte offset INSIDE the
        stub, so both sides must be shifted by STUB_VA before subtracting."""
        pc = (STUB_VA + insn_at + 4) & ~3
        delta = (STUB_VA + target_off) - pc
        assert 0 <= delta < 1024 and delta % 4 == 0, f"literal out of range: {delta}"
        return hw | (delta // 4)

    s[ldr_magic_at:ldr_magic_at + 2] = h16(ldr_lit(ldr_magic_at, lit_magic, 0x4800))
    s[ldr_dest_at:ldr_dest_at + 2] = h16(ldr_lit(ldr_dest_at, lit_dest, 0x4900))
    s[ldr_base_at:ldr_base_at + 2] = h16(ldr_lit(ldr_base_at, lit_base, 0x4800))
    s[ldr_end_at:ldr_end_at + 2] = h16(ldr_lit(ldr_end_at, lit_end, 0x4900))

    # ldr.w pc,[pc,#imm12] : imm12 = (target - ((insn_at+4)&~3)) // 4
    pc = (STUB_VA + ldr_pc_at + 4) & ~3
    delta = (STUB_VA + lit_jump) - pc
    assert 0 <= delta < 4096, f"tail-jump literal out of range: {delta}"
    s[ldr_pc_at:ldr_pc_at + 4] = h32(0xF8DF, 0xF000 | (delta // 4))

    # bcc back to the DCCMVAC loop
    bcc_pc = STUB_VA + bcc_at + 4
    back = (STUB_VA + loop_at) - bcc_pc
    assert back < 0 and back >= -256, f"bcc out of range: {back}"
    s[bcc_at:bcc_at + 2] = h16(0xD3F8 | ((-back // 2) & 0xFF))

    return bytes(s)


if __name__ == "__main__":
    from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
    stub = build(0x04190975)
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB)
    print(f"stub len {len(stub):#x}")
    print("hex:", stub.hex(" "))
    print()
    for i in md.disasm(stub, STUB_VA):
        print(f"  {i.address:#010x}  {i.bytes.hex(' '):<24} {i.mnemonic:<10} {i.op_str}")
