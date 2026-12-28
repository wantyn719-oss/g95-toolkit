from common import *
import struct
print("=== scan image for error-code table: 8-byte recs {u16 code, u32 ptr-in-image} ===")
hits=[]
n=len(IMG)
for o in range(0, n-8, 4):
    code = struct.unpack_from("<H", IMG, o)[0]
    if not (0xA000 <= code <= 0xD000): continue
    ptr = struct.unpack_from("<I", IMG, o+4)[0]
    if not (0x04000000 <= ptr < 0x04000000+n): continue
    # require next record also valid
    c2 = struct.unpack_from("<H", IMG, o+8)[0]
    p2 = struct.unpack_from("<I", IMG, o+12)[0]
    if not (0xA000 <= c2 <= 0xD000 and 0x04000000 <= p2 < 0x04000000+n): continue
    hits.append(o)
print("candidate table starts:", [hex(0x04000000+h) for h in hits[:40]], "total", len(hits))
