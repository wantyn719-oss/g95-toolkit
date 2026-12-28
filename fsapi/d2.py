from common import *
for name, va, n, mode in [
    ("0x43291f4 (init?)", 0x43291f4, 0x40, "thumb"),
    ("0x432905c (lock?)", 0x432905c, 0x40, "thumb"),
    ("0x432915c (unlock?)", 0x432915c, 0x40, "thumb"),
    ("0x411c7b4 (drive idx?)", 0x411c7b4, 0x60, "thumb"),
    ("0x411c3c0 (low open A)", 0x411c3c0, 0x80, "thumb"),
    ("0x411c2cc (low open B)", 0x411c2cc, 0x80, "thumb"),
    ("0x411d500", 0x411d500, 0x40, "thumb"),
    ("0x411d548", 0x411d548, 0x40, "thumb"),
    ("0x411d5de", 0x411d5de, 0x40, "thumb"),
    ("0x4265fce", 0x4265fce, 0x40, "thumb"),
]:
    print("="*70); print(name)
    dump(va, n, mode)
