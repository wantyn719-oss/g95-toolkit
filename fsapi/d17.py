from common import *
import struct
# find vtable: pointer tables containing 0x4290xxx / 0x428Fxxx addresses
targets = [0x4290156,0x42901C8,0x42901E0,0x4290148,0x42901BA,0x42901EE,0x42900200,0x4290021A,0x4290022C,0x4290026E,0x4290027C,0x4290028A,0x429002A6,0x4290132,0x4290108,0x42900BC,0x42900F6,0x4290000,0x429007A0,0x429007B6,0x429006F2,0x42900710,0x42900724,0x42900756,0x42900608,0x429005D2,0x42900680,0x429004C2,0x42900466,0x4290063A,0x42900648,0x42900656,0x42900634]
tset=set(t|1 for t in targets)
n=len(IMG)
hits={}
for o in range(0, n-4, 4):
    v=struct.unpack_from("<I",IMG,o)[0]
    if v in tset:
        hits.setdefault(o, v)
# group consecutive
ks=sorted(hits)
groups=[]
cur=[ks[0]]
for k in ks[1:]:
    if k-cur[-1]<=4: cur.append(k)
    else: groups.append(cur); cur=[k]
groups.append(cur)
print("pointer groups referencing 0x4290xxx wrappers:")
for g in groups:
    if len(g)>=3:
        print("  base 0x%08X (RT 0x%08X) count=%d"%(0x04000000+g[0], rt(0x04000000+g[0]), len(g)))
        for k in g: print("     0x%08X: 0x%08X"%(0x04000000+k, hits[k]))
