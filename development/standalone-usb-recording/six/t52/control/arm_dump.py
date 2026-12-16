from capstone import *
from candidate52 import T51
import sys
cs=Cs(CS_ARCH_ARM,CS_MODE_THUMB|CS_MODE_MCLASS)
vsb=next(T51.glob('*.vsb')).read_bytes()
def dump(a,b):
 for ins in cs.disasm(vsb[a-0x4f00:b-0x4f00],a):
    print(f"{ins.address:x} {ins.mnemonic} {ins.op_str}")
for x in sys.argv[1:]:dump(*[int(k,16) for k in x.split('-')])
