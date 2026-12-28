from common import *
import re
def resolve(a):
    """resolve ldr rX,[pc,#imm] at address a -> literal address and value"""
    md=md_thumb()
    for i in md.disasm(rd(a,4),a):
        if i.mnemonic.startswith("ldr") and "pc" in i.op_str:
            m=re.search(r"#(0x[0-9a-fA-F]+|\d+)", i.op_str)
            imm=int(m.group(1),16) if m.group(1).startswith("0x") else int(m.group(1))
            pc=(a+4)&~3
            L=pc+imm
            return L, rdu32(L)
    return None,None

if __name__=="__main__":
    import sys
    for s in sys.argv[1:]:
        a=int(s,16); L,v=resolve(a)
        if L is None: print("0x%08X: not a pc-relative ldr"%a); continue
        print("0x%08X -> lit@0x%08X = 0x%08X   RT 0x%08X"%(a,L,v,rt(v)))
