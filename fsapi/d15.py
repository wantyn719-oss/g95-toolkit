from common import *
# 0x411C538 - called from 0x42E839E with (idx, ptr, buf, 0) - file-table entry creator
print("="*70); print("0x411C538  (file table alloc / open-inner)")
dump(0x411C538, 0xB4)
