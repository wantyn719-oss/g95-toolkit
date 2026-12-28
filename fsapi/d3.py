from common import *
for name, va, n in [
    ("0x437F5B0 file-exists", 0x437F5B0, 0x120),
    ("0x42E93F2 fs_read?", 0x42E93F2, 0x120),
]:
    print("="*70); print(name)
    dump(va, n)
