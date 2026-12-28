from common import *
for name,va,n in [
  ("caller 0x43C1192 (open+close+read site)", 0x43C1140, 0x180),
  ("caller 0x4492554 (open site)", 0x4492510, 0x160),
]:
    print("="*70); print(name); dump(va,n)
