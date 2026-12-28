from common import *
import struct
# walk backwards/forwards from 0x4513780 in 12-byte records
def rec(o):
    a,b,c = struct.unpack_from("<III", IMG, o)
    return a,b,c
# find start: scan back while plausible
start=0x4513780-0x04000000
def plausible(o):
    try: a,b,c=rec(o)
    except: return False
    if not (0x04000000 <= b < 0x04970000): return False
    if not (c==0 or 0x04000000 <= c < 0x04970000): return False
    if a & 0xFFFF0000 not in (0, 0x00010000): return False
    return True
while plausible(start-12): start-=12
end=0x4513780-0x04000000
while plausible(end+12): end+=12
print("table 0x%08X .. 0x%08X  (%d records)" % (0x04000000+start, 0x04000000+end, (end-start)//12+1))
recs=[]
for o in range(start, end+12, 12):
    a,b,c=rec(o)
    recs.append((0x04000000+o, a, b, c))
print()
for va,a,b,c in recs:
    flag = "F" if a & 0x10000 else " "
    print("0x%08X id=0x%04X%s p1=0x%08X p2=%s" % (va, a & 0xFFFF, flag, b, ("0x%08X"%c) if c else "-"))
