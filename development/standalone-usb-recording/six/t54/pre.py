import build53,integrated
from t5.storage import spi
from t5.panel import link
from capstone import *
v=next((build53.T51.parent/'DualDeck-T5.3').glob('*.vsb')).read_bytes()
for a,b in [(0xa566,0xa588),(0xf21c,0xf288),(0xe328,0xe33a),(0x6cfc,0x6d12)]:
 for i in Cs(CS_ARCH_ARM,CS_MODE_MCLASS|CS_MODE_THUMB).disasm(v[a-0x4f00:b-0x4f00],a):print(hex(i.address),i.mnemonic,i.op_str)
print(hex(link.CODE),hex(integrated.PROG))
print(len(integrated.build_probe(bytearray(spi.layout.OLD))))
print(integrated.extract_region(spi.layout.OLD,2,0xadee8c,8).hex())
