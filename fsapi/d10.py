from common import *
for name, va, n in [
  ("0x42E839E  (18 callers)", 0x42E839E, 0xF2),
  ("0x42E8268  (18 callers)", 0x42E8268, 0x136),
  ("0x42E8490  (17 callers)", 0x42E8490, 0xC2),
]:
    print("="*70); print(name); dump(va,n)
