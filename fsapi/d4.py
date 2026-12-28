from common import *
# scan the FS method table region 0x42E7A00..0x42E9F00 for function prologues
start=0x42E7A00; end=0x42E9F00
md=md_thumb()
# find push instructions (function entries) by byte patterns
import re
pats = {
 "push1": bytes.fromhex("b5"),          # push {r4,lr} = b510 ; generic
}
# better: brute force disasm looking for prologue at even addresses
code = rd(start, end-start)
hits=[]
for a in range(start, end, 2):
    ins = list(md.disasm(rd(a,4), a))
    if not ins: continue
    i=ins[0]
    if i.mnemonic=="push" and ("lr" in i.op_str):
        hits.append((a, i.mnemonic, i.op_str))
print("prologue candidates in 0x%X..0x%X: %d" % (start,end,len(hits)))
for a,m,o in hits:
    print("0x%08X  %s %s   RT 0x%08X" % (a,m,o,rt(a)))
