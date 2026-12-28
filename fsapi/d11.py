from common import *
for name, va, n in [
  ("0x411C810  handle->index", 0x411C810, 0x40),
  ("0x42E8F40  (9 callers)", 0x42E8F40, 0x6E),
  ("0x42E8FAE", 0x42E8FAE, 0x9E),
  ("0x42E8552  (11 callers)", 0x42E8552, 0x120),
]:
    print("="*70); print(name); dump(va,n)
