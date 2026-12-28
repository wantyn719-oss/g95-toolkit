# Read-only: look for byte-pattern homologues of gx9-nova's Open Gate "Approach A" sites in G95 program.
import re, sys
BASE = 0x04000000
d = open(sys.argv[1], 'rb').read()
pats = {
  'cam_id pair  cmp r7,#0x2d / cmp r7,#0x0b (GX9 0x041AE94E/52)': rb'\x2d\x27....\x0b\x27',
  'isp pred     cmp r0,#0x34 / cmp r0,#0x13 (GX9 0x041AEC4C/52)': rb'\x34\x28....\x13\x28',
  'engine_mode  u32 32, u32 33 adjacent (GX9 0x04445F3C/40)':      rb'\x20\x00\x00\x00\x21\x00\x00\x00',
  'movie key    u32 8 then 8 B gap then 32,33 (GX9 0x04445F30)':   rb'\x08\x00\x00\x00....\x20\x00\x00\x00\x21\x00\x00\x00',
  'capture win  cbz r0,#0xE0 (GX9 0x0402F70C)':                   rb'\x80\xb3',
}
for name, p in pats.items():
    hits = [BASE + m.start() for m in re.finditer(p, d, flags=re.S)]
    hits = [h for h in hits if h % 2 == 0]
    print('%-66s %4d hits  %s' % (name, len(hits), ' '.join(hex(h) for h in hits[:10])))
