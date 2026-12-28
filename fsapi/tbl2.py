from common import *
import struct
base=0x4513780-0x04000000
# records: (id u32, ptr u32, ptr2 u32)?  observed: 0x000100AB,0x04290565,0x04290657 ; 0x000000AC,0x0428332B,0
# so it is id, p1, p2
for i in range(-6, 60):
    o=base+i*12
    a,b,c=struct.unpack_from("<III",IMG,o)
    print("[%3d] 0x%08X  id=0x%08X  p1=0x%08X  p2=0x%08X"%(i,0x04000000+o,a,b,c))
