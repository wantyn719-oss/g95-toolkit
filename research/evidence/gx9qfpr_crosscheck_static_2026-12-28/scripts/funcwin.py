# Read-only: disassemble the G95 Thumb function that precedes a literal-pool address.
# usage: funcwin.py <bin> <link_hex_pool> [maxback_hex]
import sys, struct
from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB, CS_MODE_LITTLE_ENDIAN
path = sys.argv[1]; pool = int(sys.argv[2], 16); maxback = int(sys.argv[3], 16) if len(sys.argv) > 3 else 0x800
BASE = 0x04000000
d = open(path, 'rb').read()
md = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_LITTLE_ENDIAN)
def hw(a): return struct.unpack_from('<H', d, a - BASE)[0]
def is_push(a):
    v = hw(a)
    if (v & 0xFF00) == 0xB500: return True            # push {..,lr}
    if v == 0xE92D:
        v2 = hw(a + 2); return (v2 & 0xFF00) != 0 or (v2 & 0x4000) != 0 or True
    return False
def clean(start, end):
    code = d[start - BASE:end - BASE]
    last = start; ok = True
    for ins in md.disasm(code, start):
        last = ins.address + ins.size
        if ins.mnemonic in ('undefined', 'unpredictable'): ok = False
    return ok and last == end, last
best = None
a = pool - 2
while a > pool - maxback:
    if is_push(a):
        ok, last = clean(a, pool)
        if ok: best = a; break
    a -= 2
if best is None:
    print('no clean prologue found within', hex(maxback)); sys.exit(0)
print('func start %08X .. pool %08X (%d B)' % (best, pool, pool - best))
code = d[best - BASE:pool - BASE]
for ins in md.disasm(code, best):
    extra = ''
    if ins.mnemonic.startswith('ldr') and '[pc' in ins.op_str:
        # resolve literal
        try:
            imm = int(ins.op_str.split('#')[-1].rstrip(']'), 0) if '#' in ins.op_str else 0
            pc = (ins.address + 4) & ~3
            lit = struct.unpack_from('<I', d, pc + imm - BASE)[0]
            extra = '   ; =0x%08X' % lit
        except Exception as e: pass
    print('%08X  %-10s %-8s %s%s' % (ins.address, ins.bytes.hex(), ins.mnemonic, ins.op_str, extra))
# show pool words
print('; pool words:')
for k in range(0, 0x40, 4):
    v = struct.unpack_from('<I', d, pool + k - BASE)[0]
    print(';   +%02X: 0x%08X' % (k, v))
