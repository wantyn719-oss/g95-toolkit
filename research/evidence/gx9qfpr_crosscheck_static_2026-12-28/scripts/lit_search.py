# Read-only: search G95 firmware components for 32-bit literals (lit-pool words)
# and their Thumb-2 movw/movt immediate encodings. No firmware is modified.
import struct, sys, os

def movw_movt(v):
    # movw rd, #imm16 : 0xF240 | (i<<10) | imm4 , 0x0000 | (imm3<<12) | rd<<8 | imm8
    imm16 = v & 0xFFFF
    i = (imm16 >> 11) & 1; imm4 = (imm16 >> 12) & 0xF; imm3 = (imm16 >> 8) & 7; imm8 = imm16 & 0xFF
    hw1 = 0xF240 | (i << 10) | imm4
    pats = []
    for rd in range(16):
        hw2 = (imm3 << 12) | (rd << 8) | imm8
        pats.append(struct.pack('<HH', hw1, hw2))
    return pats

def search(path, base, v):
    d = open(path, 'rb').read()
    out = []
    w = struct.pack('<I', v)
    i = d.find(w)
    while i != -1 and len(out) < 12:
        out.append(('lit', base + i)); i = d.find(w, i + 1)
    for p in movw_movt(v & 0xFFFF):
        i = d.find(p)
        n = 0
        while i != -1 and n < 4 and len(out) < 24:
            out.append(('movw', base + i)); n += 1; i = d.find(p, i + 1)
    return out

if __name__ == '__main__':
    path, base, consts = sys.argv[1], int(sys.argv[2], 16), [int(x, 16) for x in sys.argv[3:]]
    print('file', os.path.basename(path), 'size', os.path.getsize(path))
    for v in consts:
        r = search(path, base, v)
        lits = [hex(a) for k, a in r if k == 'lit']
        mv = [hex(a) for k, a in r if k == 'movw']
        print('  0x%08X  lit=%d %s  movw=%d %s' % (v, len(lits), ' '.join(lits[:8]), len(mv), ' '.join(mv[:6])))
