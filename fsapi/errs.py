from common import *
import re, struct
# byte-pattern scan for movw rX,#imm16 (Thumb-2: 0xF240 0x0xxx) and movt
# movw encoding T3: 11110 i 10 0100 imm4 0 imm3 Rd imm8
# bytes: [0x40|imm4<<0] ... easier: use capstone over the FS region and also do a raw byte scan
md=md_thumb()
found={}
# raw byte scan over 0x42E7A00..0x42EB000 and 0x411C000..0x412B800
for lo,hi in [(0x42E7A00,0x42EB000),(0x411C000,0x411D800),(0x412B000,0x412BC00),(0x4149700,0x4149900),(0x4174E00,0x4174F00),(0x41C4600,0x41C4700),(0x41CA100,0x41CA200),(0x4190400,0x4190500)]:
    for a in range(lo,hi,2):
        w=struct.unpack_from("<H",IMG,off(a))[0]
        if (w & 0xF800) == 0xF000:  # first half of 32-bit thumb
            w2=struct.unpack_from("<H",IMG,off(a)+2)[0]
            if (w2 & 0x8000)==0 and (w & 0x0F00)==0x0000 and ((w>>10)&1)==0 and (w2 & 0x0F00) in (0,0x0100,0x0200,0x0300,0x0400,0x0500,0x0600,0x0700,0x0800,0x0900,0x0A00,0x0B00,0x0C00,0x0D00,0x0E00,0x0F00):
                pass
# simpler & reliable: capstone over region, collect movw/movt with 0xA000-0xCFFF
for lo,hi in [(0x42E7A00,0x42EB000),(0x411C000,0x411D800),(0x412B000,0x412BC00),(0x4149700,0x4149900),(0x4174E00,0x4174F00),(0x41C4600,0x41C4700),(0x41CA100,0x41CA200),(0x4190400,0x4190500),(0x4290000,0x4290900),(0x437F500,0x437F800)]:
    for i in md.disasm(rd(lo,hi-lo), lo):
        if i.mnemonic in ("movw","movt"):
            m=re.search(r"#(0x[0-9a-fA-F]+)", i.op_str)
            if m:
                v=int(m.group(1),16)
                if 0xA000 <= v <= 0xCFFF:
                    found.setdefault(v, []).append(i.address)
print("=== FS error codes (movw immediates in FS code regions) ===")
for v in sorted(found):
    locs=found[v]
    print("  0x%04X  (%d sites)  %s" % (v, len(locs), " ".join("0x%X"%x for x in locs[:6])))
