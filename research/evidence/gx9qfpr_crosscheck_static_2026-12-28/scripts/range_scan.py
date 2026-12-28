# Read-only: list 4-byte little-endian words in [lo,hi] found in a firmware file with counts.
import sys, struct, collections
path = sys.argv[1]; lo = int(sys.argv[2], 16); hi = int(sys.argv[3], 16); BASE = int(sys.argv[4], 16)
d = open(path, 'rb').read()
c = collections.defaultdict(list)
for off in range(0, len(d) - 3, 4):
    v = struct.unpack_from('<I', d, off)[0]
    if lo <= v <= hi:
        c[v].append(BASE + off)
for v in sorted(c):
    print('0x%08X  x%d  %s' % (v, len(c[v]), ' '.join(hex(a) for a in c[v][:6])))
