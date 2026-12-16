from pathlib import Path
from capstone import *
import sys
base=Path(__file__).resolve().parents[4]/'固件交付'/'DualDeck-T5'
code=bytes(0x5000)+next(base.glob('*.vsb')).read_bytes()[256:]
panel=next(base.glob('*.bin')).read_bytes()[0x8b000:][:5864]
def dis(a,b):
    s=code[a:b] if a<0x10000 else panel[a-0x20004370:b-0x20004370]
    for i in Cs(CS_ARCH_ARM, CS_MODE_THUMB|CS_MODE_MCLASS).disasm(s,a):
        print(f'{i.address:04x} {i.mnemonic:<8s} {i.op_str}')
if __name__=='__main__':
    for arg in sys.argv[1:]:
        dis(*[int(p,16) for p in arg.split('-')])
