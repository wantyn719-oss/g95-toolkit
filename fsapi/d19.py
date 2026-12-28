from common import *
from lit import resolve
# The 18-entry (0x12) table at 0x411C7E0: entries {u32 a, u32 b}
# 0x411C7E6 -> lit 0x411C874 = 0x06154D40  (runtime 0x85FD4D40)
# That is a RAM table. But 0x411C7B4 uses 0x411C86C = 0x05EC78AC (RT 0x85D478AC)
print("drive/handle table bases (runtime RAM):")
for a in [0x411c7b8,0x411c7e6,0x411d514,0x411d5e4,0x411d504]:
    L,v=resolve(a); print("  0x%08X -> lit 0x%08X = 0x%08X  (RT 0x%08X)"%(a,L,v,rt(v)))
print()
print("0x411C7B4 = find index of handle in 2-entry table at [0x05EC78AC+0x18]")
print("   -> table base 0x05EC78AC + 0x18 = 0x05EC78C4 (RT 0x85D478C4), 2 entries (idx 0,1)")
print("   -> compare r0 against each; store index to *r1; return 0 if found, 0xB001 if not")
print()
print("0x411D142 = drive idx -> drive handle")
L,v=resolve(0x411d14c)
print("  0x411D14C -> lit 0x%08X = 0x%08X (RT 0x%08X); +0x30, idx*4, must be nonzero"%(L,v,rt(v)))
print("  => table base 0x%08X + 0x30 = 0x%08X (RT 0x%08X), 2 entries"%(v, v+0x30, rt(v+0x30)))
print()
print("0x411D166 = resolve drive idx -> then 0x411CB78 (prepare/unlock)")
print("="*70); print("0x411CB78"); dump(0x411CB78,0x40)
print("="*70); print("0x411D436 / 0x411D47C"); dump(0x411D436,0x48)
