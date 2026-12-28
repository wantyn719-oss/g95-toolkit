from common import *
import struct
# ARM-mode region per task: 0x44CAF00..0x44CB180
print("=== ARM region 0x44CAF00..0x44CB180 (all instructions) ===")
md=md_arm()
for i in md.disasm(rd(0x44CAF00, 0x44CB180-0x44CAF00), 0x44CAF00):
    print(fmt(i))
