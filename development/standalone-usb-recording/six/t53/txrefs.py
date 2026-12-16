from build53 import *
from capstone import *
from struct import pack
v=next((HOME/'staging/DualDeck-T5.3').glob('*.vsb')).read_bytes()
cpu=Cs(CS_ARCH_ARM,CS_MODE_MCLASS|CS_MODE_THUMB)
for i in range(256,len(v)-4,2):
    if v[i+1]&248!=240:continue
    x=next(cpu.disasm(v[i:i+4],i+0x4f00),None)
    if x and x.mnemonic in ('bl','b.w','blx') and x.op_str in ('#0xc91c','#0xc74e','#0xc7a2'):
        print(hex(x.address),x.op_str,' '.join('{} {}'.format(y.mnemonic,y.op_str) for y in cpu.disasm(v[i-10:i],x.address-10)))
for a in (0xc91c,0xc74e,0xc7a2):
    print('literal pointer',hex(a),v.count(pack('<I',a+1)))
