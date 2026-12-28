from common import *
start=0x42E7A00; end=0x42E9F60
md=md_thumb()
hits=[]
for a in range(start, end, 2):
    ins = list(md.disasm(rd(a,4), a))
    if not ins: continue
    i=ins[0]
    if i.mnemonic in ("push","push.w") and ("lr" in i.op_str):
        hits.append((a, i.mnemonic, i.op_str))
print("prologue candidates in 0x%X..0x%X: %d" % (start,end,len(hits)))
for a,m,o in hits:
    print("0x%08X  %-7s %-70s RT 0x%08X" % (a,m,o,rt(a)))
