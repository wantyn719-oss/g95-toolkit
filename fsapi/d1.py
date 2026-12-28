from common import *
import sys
# dump each target
for name, va, n in [("fs_open? 0x42E9238", 0x42E9238, 0x17A),
                    ("fs_close? 0x42E93B2", 0x42E93B2, 0x40),
                    ("paramcheck 0x42E7A7C", 0x42E7A7C, 0x40)]:
    print("="*70); print(name)
    dump(va, n)
