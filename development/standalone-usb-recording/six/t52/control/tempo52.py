from pathlib import Path
from struct import pack_into
from inspect_spi_dump import factory_word_sum
from check_recording import assemble
HERE=Path(__file__).resolve().parent
T51=next((HERE.parents[3]/'固件交付/DualDeck-T5.1').glob('*.vsb')).read_bytes()
def patch(v):
    code=assemble(HERE/'tempo52.S')
    out=bytearray(v)
    for a,z in [(0xa440,0xa4da),(0xa7f8,0xa814),(0xdc10,0xdc18),(0xe164,0xe190),(0xe1b4,0xe1c2)]:
        s=slice(a-0x4f00,z-0x4f00)
        assert v[s]==T51[s],hex(a)
        region=code[a-0xa3cc:z-0xa3cc]
        assert len(region)==z-a
        out[s]=region
    pack_into('<H',out,270,0)
    pack_into('<H',out,270,-factory_word_sum(out[256:])&65535)
    return bytes(out)
if __name__=='__main__':
    v=patch(T51)
    from capstone import *
    for i in Cs(CS_ARCH_ARM,CS_MODE_MCLASS|CS_MODE_THUMB).disasm(v[0xdc10-0x4f00:0xdc18-0x4f00],0xdc10):
        print(hex(i.address),i.mnemonic,i.op_str)
