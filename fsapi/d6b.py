from common import *
import struct
# ldr r2,[pc,#0x4c] at 0x4290806 -> PC = 0x4290806+4 = 0x429080A, align4 = 0x4290808
lit = 0x4290808 + 0x4c
print("literal addr 0x%08X value 0x%08X" % (lit, rdu32(lit)))
tb = rdu32(lit)
print("table base = 0x%08X  (RT 0x%08X)" % (tb, rt(tb)))
if not (0x04000000 <= tb < 0x04970000):
    print("table not in image; checking runtime form")
    if 0x83E80000 <= tb < 0x83E80000+len(IMG):
        print("runtime ptr -> offset 0x%X" % (tb-0x83E80000))
    raise SystemExit
for i in range(0x22):
    a = tb + i*8
    code = rdu16(a)
    ptr  = rdu32(a+4)
    s=""
    if 0x04000000 <= ptr < 0x04970000:
        o=off(ptr); e=IMG.find(b"\0", o)
        s = IMG[o:e].decode("latin1","replace")
    print("  [%2d] @0x%08X code=0x%04X  val=0x%08X  %r" % (i, a, code, ptr, s))
