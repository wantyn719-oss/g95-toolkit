from common import *
import struct
print("=== ERROR TABLE (0x4290806 lookup) ===")
print("table base literal at 0x4290856 (from ldr r2,[pc,#0x4c] @0x4290806)")
base = 0x4290856
# 0x22 entries x 8 bytes
for i in range(0x22):
    a = base + i*8
    code = rdu16(a)
    ptr  = rdu32(a+4)
    # try read string at ptr
    s=""
    if 0x04000000 <= ptr < 0x04970000:
        o=off(ptr); e=IMG.find(b"\0", o)
        s = IMG[o:e].decode("latin1","replace")
    print("  [%2d] 0x%08X  code=0x%04X  strptr=0x%08X  RT=0x%08X  %r" % (i, a, code, ptr, rt(ptr), s))
