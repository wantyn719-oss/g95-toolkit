import sys, os
from capstone import *
from capstone.arm import *

FW = r"C:/g95/firmware/decoded/03_program.bin"
BASE = 0x04000000
RTOFF = 0x7FE80000

with open(FW, "rb") as f:
    IMG = f.read()
print("# image size 0x%X (%d)" % (len(IMG), len(IMG)), file=sys.stderr)

def off(va): return va - BASE
def rt(va): return va + RTOFF
def va(o): return o + BASE
def rd(va, n):
    o = off(va); return IMG[o:o+n]
def rdu32(va):
    import struct; return struct.unpack_from("<I", IMG, off(va))[0]
def rdu16(va):
    import struct; return struct.unpack_from("<H", IMG, off(va))[0]

_md_thumb = None
_md_arm = None
def md_thumb():
    global _md_thumb
    if _md_thumb is None:
        m = Cs(CS_ARCH_ARM, CS_MODE_THUMB); m.detail = True; _md_thumb = m
    return _md_thumb
def md_arm():
    global _md_arm
    if _md_arm is None:
        m = Cs(CS_ARCH_ARM, CS_MODE_ARM); m.detail = True; _md_arm = m
    return _md_arm

def dis(va, n=0x100, mode="thumb", stop_ret=False):
    m = md_thumb() if mode=="thumb" else md_arm()
    code = rd(va, n)
    out = []
    for i in m.disasm(code, va):
        out.append(i)
        if stop_ret and i.mnemonic in ("bx","pop") and "pc" in i.op_str:
            break
    return out

def fmt(ins, show_rt=False):
    s = "0x%08X  %-8s %s" % (ins.address, ins.mnemonic, ins.op_str)
    if show_rt: s += "    ; RT 0x%08X" % rt(ins.address)
    return s

def dump(va, n=0x100, mode="thumb"):
    for i in dis(va, n, mode):
        print(fmt(i))
