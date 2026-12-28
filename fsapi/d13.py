from common import *
print("="*70); print("0x411D142  (drive idx 0/1 -> ptr?)")
dump(0x411D142, 0x40)
print("="*70); print("0x411C7E0  (handle->index in 18-entry tbl)")
dump(0x411C7E0, 0x30)
print("="*70); print("0x42E96C2 (drive info?)")
dump(0x42E96C2, 0x48)
print("="*70); print("0x42E970A")
dump(0x42E970A, 0xB8)
